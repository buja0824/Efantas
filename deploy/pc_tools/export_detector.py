"""
HF RT-DETR (v1/v2) detector → ONNX (export adapter, family="rtdetr")

Exports transformers RTDetr(V2)ForObjectDetection with input 1x3x640x640 float32 (0–1, RGB) → logits[1,Q,C] + pred_boxes[1,Q,4]
(cxcywh, normalized to 0–1). The output tensor names contain 'logits' / 'boxes', so the edge's RTDETRDetector
post-processes them with the same code as TAO engines (sigmoid → argmax → threshold). Verified on the device with a reference (_ref.npz: x, logits, boxes).

  python export_detector.py PekingU/rtdetr_v2_r18vd rtdetr_v2_r18_coco.onnx
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from transformers import AutoConfig, AutoModelForObjectDetection

from tasks import i18n


class Det(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, x):
        out = self.m(pixel_values=x)
        return out.logits, out.pred_boxes


class DetU8(torch.nn.Module):
    """uint8 NHWC input (RGB, a frame only resized to 640) — /255 · NCHW conversion inside the graph (removes 8.7 ms of the edge CPU's 12 ms, measured 2026-09-06).
    TRT: a Cast must come right after the uint8 network input (permute after it)."""

    def __init__(self, m):
        super().__init__()
        self.det = Det(m)

    def forward(self, pixels_u8):
        x = pixels_u8.to(torch.float32).permute(0, 3, 1, 2) / 255.0
        return self.det(x)


class NonDeterministicWeights(RuntimeError):
    """A model loaded twice gives different class scores for the same input — meaning some weights were not loaded and got randomly initialized.
    Measured 2026-09-16: two RT-DETR **v2** fine-tunes on HF (merve, justjuu) behaved like this on transformers 5.0 (0 missing keys reported). The boxes are the same and only the scores are random, so
    the export/TRT comparison (ONNX vs TRT) does not catch it. Deploying such a model makes detection scores meaningless."""


def determinism_check(hf_id: str, size: int = 640) -> dict:
    """Loads the model twice and compares the logits for the same input. Returns {ok, corr, max_diff}. Uses a real image if available, otherwise fixed-seed random numbers."""
    torch.manual_seed(0)
    ref_img = Path(__file__).resolve().parent / "assets" / "ref_street.jpg"
    if ref_img.exists():
        from PIL import Image
        im8 = np.asarray(Image.open(ref_img).convert("RGB").resize((size, size), Image.BILINEAR), dtype=np.uint8)
        x = torch.from_numpy(np.ascontiguousarray((im8.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]))
    else:
        x = torch.rand(1, 3, size, size)
    outs = []
    for _ in range(2):
        mm = AutoModelForObjectDetection.from_pretrained(hf_id, dtype=torch.float32).eval()
        with torch.no_grad():
            outs.append(mm(pixel_values=x).logits[0].numpy().ravel())
        del mm
    a, b = outs
    corr = float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else (1.0 if np.allclose(a, b) else 0.0)
    md = float(np.abs(a - b).max())
    return {"ok": bool(md < 1e-3 or corr > 0.999), "corr": round(corr, 4), "max_diff": round(md, 4)}


def export(hf_id: str, out: Path, u8: bool = False, skip_determinism: bool = False) -> dict:
    cfg = AutoConfig.from_pretrained(hf_id)
    if not skip_determinism:
        d = determinism_check(hf_id)
        if not d["ok"]:
            raise NonDeterministicWeights(i18n.t("export_detector.export.nondeterministic", hf_id=str(hf_id), corr=str(d['corr']), max_diff=str(d['max_diff'])))
    m = AutoModelForObjectDetection.from_pretrained(hf_id, dtype=torch.float32).eval()
    det = DetU8(m).eval() if u8 else Det(m)
    size = 640
    # the reference must be computed before export — torch.onnx.export(dynamo=False) changes the RT-DETR module state
    # and later forward passes differ (measured 2026-09-04: 10 vs 33 detections for the same input). ONNX/TRT match the pre-export state.
    # the reference input is a real image — on random noise the DETR family's top-k query selection wobbles, so a random reference cannot judge equivalence.
    ref_img = Path(__file__).resolve().parent / "assets" / "ref_street.jpg"
    if ref_img.exists():
        from PIL import Image   # importing cv2 after torch clashes with conda's libtiff/libjpeg — the reference only needs an array, so PIL
        im8 = np.asarray(Image.open(ref_img).convert("RGB").resize((size, size), Image.BILINEAR), dtype=np.uint8)
        xr = torch.from_numpy(im8[None].copy()) if u8 else torch.from_numpy(np.ascontiguousarray((im8.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]))
    else:
        torch.manual_seed(0)
        xr = torch.randint(0, 255, (1, size, size, 3), dtype=torch.uint8) if u8 else torch.rand(1, 3, size, size)
    with torch.no_grad():
        lg, bx = det(xr)
    np.savez(str(out).replace(".onnx", "_ref.npz"), x=xr.numpy(), logits=lg.numpy(), boxes=bx.numpy())
    x = xr.clone()
    in_name = "pixels_u8" if u8 else "pixel_values"
    torch.onnx.export(det, x, str(out), input_names=[in_name], output_names=["logits", "pred_boxes"],
                      opset_version=17, dynamo=False, do_constant_folding=True)
    import onnx
    onnx.checker.check_model(onnx.load(str(out)))
    id2label = getattr(cfg, "id2label", {}) or {}
    classes = [id2label[k] for k in sorted(id2label, key=int)] if id2label else []
    meta = {
        "hf_id": hf_id, "family": "rtdetr", "task": "object-detection",
        "input": ({"shape": [1, size, size, 3], "dtype": "uint8", "layout": "NHWC_RGB", "preprocess": "rtdetr_hf_u8"}
                  if u8 else {"shape": [1, 3, size, size], "dtype": "float32", "preprocess": "rtdetr_hf"}),
        "preprocess_note": i18n.t("export_detector.export.preprocess_note") + (i18n.t("export_detector.export.preprocess_u8") if u8 else i18n.t("export_detector.export.preprocess_cpu")),
        "output": {"logits": list(lg.shape), "pred_boxes": list(bx.shape), "box_format": "cxcywh_normalized"},
        "classes": classes, "num_queries": int(lg.shape[1]),
        "params_m": round(sum(p.numel() for p in m.parameters()) / 1e6, 1),
        "onnx_sha256": hashlib.sha256(out.read_bytes()).hexdigest(), "opset": 17, "export_dtype": "float32",
        "ref_input": "assets/ref_street.jpg" if ref_img.exists() else "random", "ref_max_prob": float(torch.sigmoid(lg).max()),
        "determinism": (d if not skip_determinism else {"ok": None, "note": "skipped"}),
    }
    Path(str(out).replace(".onnx", ".meta.json")).write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("hf_id"); ap.add_argument("out")
    ap.add_argument("--u8", action="store_true", help="uint8 NHWC (RGB) input — /255·NCHW inside the graph (removes the edge CPU preprocessing)")
    a = ap.parse_args()
    meta = export(a.hf_id, Path(a.out), u8=a.u8)
    print(f"✓ {a.hf_id} → {a.out}  ({meta['params_m']}M params, {len(meta['classes'])} classes, Q={meta['num_queries']})")
