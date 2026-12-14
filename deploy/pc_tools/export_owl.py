"""
OWL-ViT open-vocabulary detector → ONNX (export adapter for the comparison experiment, family="owlvit")

The same split as NanoOWL: only the image side (vision encoder + class/box heads) is exported as a graph, and the text query embeddings are
precomputed on the PC and fed in as an input tensor. Input pixel_values [1,3,768,768] + query_embeds [1,Q,512] (normalized, Q dynamic)
→ logits [1,576,Q] (before sigmoid) + pred_boxes [1,576,4] (cxcywh 0~1). Run on the Jetson with our TRT pipeline to compare
the latency and FPS of "one query-conditioned detection" vs "detector + CLIP attribute chain" on the same device. No torch (CUDA) needed on the Jetson.

  python export_owl.py google/owlvit-base-patch32 models/owlvit_b32/owlvit_b32.onnx
  → also saves *_ref.npz (x, query_embeds, logits, boxes) (real-photo reference: assets/ref_street.jpg, queries "a person" etc.)
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from transformers import AutoProcessor, OwlViTForObjectDetection, Owlv2ForObjectDetection

REF_QUERIES = ["a person", "a person wearing a hat", "a person wearing glasses", "a car", "a white SUV"]


class OwlImageSide(torch.nn.Module):
    def __init__(self, m: OwlViTForObjectDetection):
        super().__init__()
        self.m = m

    def forward(self, pixel_values, query_embeds):
        # the image side of transformers OwlViT/Owlv2 ForObjectDetection.forward as is (without query_mask)
        out = self.m.image_embedder(pixel_values=pixel_values)
        feature_map = out[0]
        b, h, w, d = feature_map.shape
        image_feats = feature_map.reshape(b, h * w, d)
        pred_logits, _ = self.m.class_predictor(image_feats, query_embeds, None)
        pred_boxes = self.m.box_predictor(image_feats, feature_map)
        return pred_logits, pred_boxes


def text_embeds(m, proc, texts, dev="cpu"):
    t = proc(text=[texts], return_tensors="pt").to(dev)
    with torch.no_grad():
        core = getattr(m, "owlvit", None) or getattr(m, "owlv2")
        e = core.get_text_features(**{k: v[0] if v.dim() == 3 else v for k, v in t.items()})
        e = e.pooler_output if hasattr(e, "pooler_output") else e
    return torch.nn.functional.normalize(e, dim=-1)[None]       # [1,Q,512]


def export(hf_id: str, out: Path) -> dict:
    cls = Owlv2ForObjectDetection if "owlv2" in hf_id else OwlViTForObjectDetection
    m = cls.from_pretrained(hf_id, dtype=torch.float32, attn_implementation="eager").eval()
    proc = AutoProcessor.from_pretrained(hf_id)
    side = OwlImageSide(m)
    size = m.config.vision_config.image_size          # 768
    # reference: a real photo + 5 queries (computed before export)
    ref_img = Path(__file__).resolve().parent / "assets" / "ref_street.jpg"
    from PIL import Image
    im = Image.open(ref_img).convert("RGB") if ref_img.exists() else Image.new("RGB", (size, size))
    xr = proc(images=im, return_tensors="pt")["pixel_values"]
    q = text_embeds(m, proc, REF_QUERIES)
    with torch.no_grad():
        lg, bx = side(xr, q)
    np.savez(str(out).replace(".onnx", "_ref.npz"), x=xr.numpy(), query_embeds=q.numpy(), logits=lg.numpy(), boxes=bx.numpy())
    torch.onnx.export(side, (torch.rand(1, 3, size, size), torch.randn(1, 3, q.shape[-1])), str(out),
                      input_names=["pixel_values", "query_embeds"], output_names=["logits", "pred_boxes"],
                      opset_version=17, dynamo=False, do_constant_folding=True,
                      dynamic_axes={"query_embeds": {1: "queries"}, "logits": {2: "queries"}})
    import onnx
    onnx.checker.check_model(onnx.load(str(out)))
    meta = {"hf_id": hf_id, "family": "owlvit", "task": "open-vocab-detection", "variant": "owlv2" if "owlv2" in hf_id else "owlvit",
            "input": {"shape": [1, 3, size, size], "preprocess": "owlvit (resize 768, CLIP mean/std)", "query_embeds": [1, "Q", int(q.shape[-1])]},
            "output": {"logits": [1, int(lg.shape[1]), "Q"], "pred_boxes": [1, int(bx.shape[1]), 4]},
            "ref_queries": REF_QUERIES, "ref_max_prob": float(torch.sigmoid(lg).max()),
            "params_m": round(sum(p.numel() for p in side.parameters()) / 1e6, 1),
            "onnx_sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "opset": 17}
    Path(str(out).replace(".onnx", ".meta.json")).write_text(json.dumps(meta, indent=2))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("hf_id"); ap.add_argument("out")
    a = ap.parse_args()
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    meta = export(a.hf_id, out)
    print(f"✓ {a.hf_id} → {out}  ({meta['params_m']}M, {meta['input']['shape'][2]}px, ref max prob {meta['ref_max_prob']:.3f})")
