"""
CLIP-family image encoder → ONNX (export adapter for deployment, family="clip")

Exports the vision_model + visual_projection + L2 normalization of models loaded with transformers CLIPModel
(openai/clip-vit-*, laion/CLIP-ViT-* etc.) as a single graph.
Input 1x3x224x224 float32 (CLIP-normalized) or with --u8: 1x224x224x3 uint8 RGB (a crop only resized · center-cropped; normalization inside the graph).
Output a 1x<dim> L2-normalized embedding.
A reference for equivalence checks (random input · embedding) is saved alongside as <out>_ref.npz —
used on the Jetson to compare cosine similarity with the TRT fp16 engine output (measured 1.0000 on 2026-09-04).

Usage:
  python export_clip.py openai/clip-vit-base-patch16 clip_b16_img.onnx
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from transformers import CLIPModel


class ImgEnc(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.v, self.p = m.vision_model, m.visual_projection

    def forward(self, x):
        e = self.p(self.v(pixel_values=x).pooler_output)
        return torch.nn.functional.normalize(e, dim=-1)


CLIP_MEAN = [0.48145466, 0.4578275, 0.40821073]
CLIP_STD = [0.26862954, 0.26130258, 0.27577711]


class ImgEncU8(torch.nn.Module):
    """uint8 NHWC input (RGB, a crop only resized to 224 · center-cropped) — /255 · normalization · NCHW conversion inside the graph.
    The edge CPU only resizes (3 crops ≈1.5–3.4 ms) and hands float conversion · normalization · transpose (≈5.5 ms) to the GPU (measured 2026-09-05)."""

    def __init__(self, m):
        super().__init__()
        self.enc = ImgEnc(m)
        self.register_buffer("mean", torch.tensor(CLIP_MEAN).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(CLIP_STD).view(1, 3, 1, 1))

    def forward(self, pixels_u8):
        x = pixels_u8.to(torch.float32).permute(0, 3, 1, 2) / 255.0   # TRT: a Cast is required right after the uint8 input (permute comes after it)
        return self.enc((x - self.mean) / self.std)


def export(hf_id: str, out: Path, u8: bool = False) -> dict:
    # transformers 5 loads in the checkpoint dtype (bf16 etc.) and defaults attention to sdpa,
    # and both break torch.onnx.export(dynamo=False) ("ScalarType ComplexDouble", measured 2026-09-04).
    # pinned to fp32 + eager — TRT fuses MatMul/Softmax itself, so there is no performance loss.
    m = CLIPModel.from_pretrained(hf_id, dtype=torch.float32, attn_implementation="eager").eval()
    size = m.config.vision_config.image_size
    enc = ImgEncU8(m).eval() if u8 else ImgEnc(m)
    # the reference is computed before export (export can change module state — observed with RT-DETR)
    torch.manual_seed(0)
    if u8:
        # real-image reference: resize a street photo's short side to size → center crop → uint8 RGB HWC (same as the edge preprocessing)
        from PIL import Image
        ref_img = Path(__file__).resolve().parent / "assets" / "ref_street.jpg"
        im = Image.open(ref_img).convert("RGB") if ref_img.exists() else Image.effect_noise((size, size), 64).convert("RGB")
        w, h = im.size
        sc = size / min(w, h)
        im = im.resize((max(size, round(w * sc)), max(size, round(h * sc))), Image.BICUBIC)
        l, t = (im.size[0] - size) // 2, (im.size[1] - size) // 2
        xr = torch.from_numpy(np.asarray(im.crop((l, t, l + size, t + size)), dtype=np.uint8)).unsqueeze(0)
        in_name = "pixels_u8"
    else:
        xr = torch.randn(1, 3, size, size)
        in_name = "pixel_values"
    with torch.no_grad():
        ref = enc(xr).numpy()
    np.savez(str(out).replace(".onnx", "_ref.npz"), x=xr.numpy(), ref=ref)
    x = xr.clone()
    # dynamic batch axis — the edge encodes a target's 3 region crops and crops of several targets in one go (TRT profile 1–16)
    torch.onnx.export(enc, x, str(out), input_names=[in_name], output_names=["embedding"],
                      opset_version=17, dynamo=False, dynamic_axes={in_name: {0: "batch"}, "embedding": {0: "batch"}})
    import onnx
    onnx.checker.check_model(onnx.load(str(out)))
    meta = {
        "hf_id": hf_id, "family": "clip", "task": "image-embedding",
        "input": ({"shape": [1, size, size, 3], "dtype": "uint8", "layout": "NHWC_RGB", "preprocess": "clip_u8", "dynamic_batch": True}
                  if u8 else {"shape": [1, 3, size, size], "dtype": "float32", "preprocess": "clip", "dynamic_batch": True}),
        "output": {"shape": [1, int(ref.shape[1])], "l2norm": True},
        "params_m": round(sum(p.numel() for p in enc.parameters()) / 1e6, 1),
        "onnx_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
        "opset": 17, "export_dtype": "float32", "attn": "eager",
    }
    Path(str(out).replace(".onnx", ".meta.json")).write_text(json.dumps(meta, indent=2))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("hf_id")
    ap.add_argument("out")
    ap.add_argument("--u8", action="store_true", help="uint8 NHWC (RGB) input — /255·normalization·NCHW inside the graph (removes the edge CPU preprocessing)")
    a = ap.parse_args()
    meta = export(a.hf_id, Path(a.out), u8=a.u8)
    print(f"✓ {a.hf_id} → {a.out}  ({meta['params_m']}M params, dim {meta['output']['shape'][1]}, "
          f"{meta['input']['shape'][1 if a.u8 else 2]}px, input {meta['input']['dtype']})")
