"""
owl_detector.py — an OWLv2/OWL-ViT open-vocabulary detector **in the base detector (layer#1) slot**.

Why: to detect targets with no fine-tuned model on HF (fire·hard hats·potholes·plates …) **from sentences alone**, an open-vocabulary model
has to go in the detector slot. Unlike RT-DETR with its fixed class list, here **the query npz decides the classes**:
make_query embeds the pack targets' `prompts` (English sentences) with the OWL text tower and stores them as `detector_query_embeds [Q,512]` and
meta `detector_queries {prompts, types}`, and this adapter reads them and outputs `class_name = sentence`, `type = target type`.

Contract (same as RTDETRDetector): `.detect(frame) -> [{bbox, class_id, class_name, confidence}]`, `.classes`, `.draw(frame, dets)`.
Extra: `.cls_to_type` (sentence → target type) — the runner picks trigger classes with this instead of the manifest's `targets`.

Preprocessing·engine are the same as the re-verifier (owl_matcher): the frame is square-padded (gray) → S(960) → CLIP normalization. Boxes are cxcywh (0~1)
relative to the padded square, so they are mapped back with `side = max(h, w)`. Of the 3600 boxes, only those whose per-sentence sigmoid maximum is ≥ conf are kept,
then **NMS per target type** (removes duplicates where two sentences catch the same object), up to max_det.

Latency: OWLv2 B/16 960px takes ≈210ms per frame on the Orin Nano (4.4 fps, measured) — slower than RT-DETR r18 (30 fps).
It is the price of "any object, by sentence", and it runs within the runner's adaptive FPS.
"""
from __future__ import annotations
import json

import numpy as np
import cv2

from owl_matcher import _OwlRunner, owl_preprocess
import texts

_FONT = cv2.FONT_HERSHEY_SIMPLEX
DEFAULT_CONF = 0.15          # OWL sigmoid scores are distributed lower than RT-DETR's — real targets 0.3~0.6; the packs' min_conf sits on top
NMS_IOU = 0.5
MAX_DET = 50


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> list:
    """boxes [N,4] xyxy, scores [N] → indexes to keep (descending score)"""
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(x2 - x1, 0) * np.maximum(y2 - y1, 0)
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]; keep.append(int(i))
        if order.size == 1:
            break
        rest = order[1:]
        iw = np.maximum(0, np.minimum(x2[i], x2[rest]) - np.maximum(x1[i], x1[rest]))
        ih = np.maximum(0, np.minimum(y2[i], y2[rest]) - np.maximum(y1[i], y1[rest]))
        inter = iw * ih
        iou = inter / np.maximum(areas[i] + areas[rest] - inter, 1e-9)
        order = rest[iou < iou_thr]
    return keep


def load_detector_queries(query_npz: str) -> tuple[list, list, np.ndarray]:
    """Query npz → (sentences, target types, embeddings [Q,512]). If missing, an error with a clear reason — so it does not quietly become an empty detector."""
    z = np.load(query_npz)
    meta = json.loads(str(z["meta"])) if "meta" in z.files else {}
    dq = meta.get("detector_queries") or {}
    prompts, types = list(dq.get("prompts") or []), list(dq.get("types") or [])
    if "detector_query_embeds" not in z.files or not prompts or len(prompts) != len(types):
        raise SystemExit(texts.t("owl_detector.no_prompts"))
    emb = z["detector_query_embeds"].astype(np.float32)
    if emb.ndim != 2 or emb.shape[0] != len(prompts):
        raise SystemExit(texts.t("owl_detector.shape_mismatch", shape=emb.shape, count=len(prompts)))
    return prompts, types, emb


class OwlDetector:
    def __init__(self, engine_path: str, query_npz: str, conf_thresh: float = DEFAULT_CONF,
                 nms_iou: float = NMS_IOU, max_det: int = MAX_DET, runner=None):
        self.prompts, self.types, emb = load_detector_queries(query_npz)
        self.runner = runner or _OwlRunner(engine_path)
        self.size = int(getattr(self.runner, "size", 960))
        self.q = np.ascontiguousarray(emb[None])                   # [1,Q,512]
        self.classes = list(self.prompts)                          # class_id = sentence index
        self.cls_to_type = dict(zip(self.prompts, self.types))
        self.conf_thresh, self.nms_iou, self.max_det = float(conf_thresh), float(nms_iou), int(max_det)
        self.u8 = False

    def detect(self, frame: np.ndarray) -> list:
        h, w = frame.shape[:2]
        side = float(max(h, w, 1))
        logits, boxes = self.runner.run_boxes(owl_preprocess(frame, self.size), self.q)   # [N,Q], [N,4]
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -50.0, 50.0)))
        cls = probs.argmax(axis=1)
        conf = probs[np.arange(len(cls)), cls]
        m = conf >= self.conf_thresh
        if not m.any():
            return []
        cls, conf, bx = cls[m], conf[m], boxes[m]
        xyxy = np.stack([(bx[:, 0] - bx[:, 2] / 2) * side, (bx[:, 1] - bx[:, 3] / 2) * side,
                         (bx[:, 0] + bx[:, 2] / 2) * side, (bx[:, 1] + bx[:, 3] / 2) * side], axis=1)
        xyxy[:, [0, 2]] = np.clip(xyxy[:, [0, 2]], 0, w); xyxy[:, [1, 3]] = np.clip(xyxy[:, [1, 3]], 0, h)
        # NMS per target type: so two sentences of the same type ("a license plate"/"a number plate") do not output one object twice
        keep = []
        tkey = np.array([self.types[c] for c in cls])
        for t in np.unique(tkey):
            idx = np.nonzero(tkey == t)[0]
            keep += [int(idx[k]) for k in _nms(xyxy[idx], conf[idx], self.nms_iou)]
        keep.sort(key=lambda i: -conf[i])
        out = []
        for i in keep[:self.max_det]:
            x1, y1, x2, y2 = [int(round(v)) for v in xyxy[i]]
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            out.append({"bbox": [x1, y1, x2, y2], "class_id": int(cls[i]), "class_name": self.prompts[int(cls[i])],
                        "confidence": float(conf[i])})
        return out

    # ── drawing (same shape as RTDETRDetector) ──
    @staticmethod
    def _draw_box(frame, bbox, label, color):
        x1, y1, x2, y2 = bbox
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
        cv2.putText(frame, label, (x1, max(y1 - 6, 10)), _FONT, 0.6, color, 2)

    def draw(self, frame: np.ndarray, detections: list) -> np.ndarray:
        for d in detections:
            self._draw_box(frame, d["bbox"], f"{d['class_name']} {d['confidence']:.2f}", (0, 200, 255))
        return frame

    def draw_workers(self, frame: np.ndarray, workers: list) -> np.ndarray:
        for d in workers:
            self._draw_box(frame, d["bbox"], f"Worker {d['confidence']:.2f}", (0, 255, 0))
        return frame


def self_test() -> int:
    """Tests only the post-processing without an engine — box restoration·NMS·type mapping with a fake runner."""
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    import tempfile, os
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    td = tempfile.mkdtemp(prefix="owldet_")
    npz = os.path.join(td, "q.npz")
    meta = {"query_id": "t", "detector_queries": {"prompts": ["a license plate", "a number plate", "a person"], "types": ["plate", "plate", "person"]}}
    np.savez(npz, meta=np.array(json.dumps(meta)), detector_query_embeds=np.zeros((3, 512), np.float32))

    class Fake:
        size = 960
        def run_boxes(self, x, q):
            lg = np.full((4, 3), -9.0, np.float32)
            lg[0, 0] = 1.0; lg[1, 1] = 0.5; lg[2, 2] = 0.2; lg[3, 0] = -3.0      # 0·1 = the same plate (two sentences) → 1 after NMS, 3 is below conf
            bx = np.array([[0.5, 0.5, 0.2, 0.1], [0.51, 0.5, 0.2, 0.1], [0.2, 0.6, 0.1, 0.4], [0.8, 0.8, 0.1, 0.1]], np.float32)
            return lg, bx
    d = OwlDetector(KO["self_test.1"], npz, conf_thresh=0.15, runner=Fake())
    chk("sentence → type", d.cls_to_type, {"a license plate": "plate", "a number plate": "plate", "a person": "person"})
    frame = np.zeros((720, 1280, 3), np.uint8)
    dets = d.detect(frame)
    chk("detections after NMS (1 plate + 1 person)", len(dets), 2)
    chk("top-scoring sentence", dets[0]["class_name"], "a license plate")
    chk("box restored (padded square of 1280)", dets[0]["bbox"], [512, 576, 768, 704])
    chk("person box y clipped into the frame", dets[1]["bbox"][3] <= 720, True)
    try:
        np.savez(os.path.join(td, "bad.npz"), meta=np.array(json.dumps({"query_id": "t"})))
        OwlDetector(KO["self_test.7"], os.path.join(td, "bad.npz"), runner=Fake()); chk("npz without sentences rejected", KO["self_test.9"], KO["self_test.10"])
    except SystemExit as e:
        chk("npz without sentences rejected", KO["self_test.12"] in str(e), True)
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    texts.LANG = "ko"            # the self test reads the Korean wording of its inputs (fixtures/ko), whatever the device speaks
    raise SystemExit(self_test())
