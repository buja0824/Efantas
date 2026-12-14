"""
The OWLv2 / OWL-ViT open-vocabulary detector as an attribute layer (verifier) of the chain — the same interface as ClipMatcher.

Unlike the CLIP matcher, which picks a group label by the cosine of crop embedding ↔ label text embedding, OWL finds, inside the crop, the object boxes
matching each label prompt (image-side engine + query embedding input). Group verdict = best box score per label (sigmoid) → ratio normalization within the group → argmax.
9/5 PC evaluation: OWLv2 beats CLIP B/16 (70/58) and ViT-L (79/-) on some groups, with gender 84 / bag 65, so it is used as a verifier that overwrites only those groups.
Engine: pixel_values [1,3,S,S] fp16 + query_embeds [1,Q,512] fp16 (Q dynamic, profile max = fetch_deploy --max-batch) → logits [1,N,Q], pred_boxes.
'<slug>__<group>_emb' in the query npz holds label embeddings made by make_query with the OWL text tower (512-d, normalized).
"""
from __future__ import annotations
import numpy as np
import cv2

from clip_matcher import ClipMatcher, CLIP_MEAN, CLIP_STD


class _OwlRunner:
    """Two-input (pixel_values, query_embeds) TRT runner — shares the CUDA context with rtdetr_detector"""

    def __init__(self, engine_path: str):
        import pycuda.driver as cuda
        import tensorrt as trt
        from rtdetr_detector import _ensure_cuda_ctx, _load_plugins, load_engine, TRT_LOGGER
        self._cuda, self._trt = cuda, trt
        self._ctx = _ensure_cuda_ctx()
        _load_plugins()
        self.engine = load_engine(trt.Runtime(TRT_LOGGER), engine_path)
        self.context = self.engine.create_execution_context()
        self.stream = cuda.Stream()
        self.io = {}
        for i in range(self.engine.num_io_tensors):
            n = self.engine.get_tensor_name(i)
            sh = list(self.engine.get_tensor_shape(n))
            is_in = self.engine.get_tensor_mode(n) == trt.TensorIOMode.INPUT
            if is_in:
                mx = list(self.engine.get_tensor_profile_shape(n, 0)[2]) if any(d == -1 for d in sh) else sh
            else:
                qmax = self.engine.get_tensor_profile_shape("query_embeds", 0)[2][1]
                mx = [qmax if d == -1 else d for d in sh]
            dtype = trt.nptype(self.engine.get_tensor_dtype(n))
            host = cuda.pagelocked_empty(int(np.prod(mx)), dtype); dev = cuda.mem_alloc(host.nbytes)
            self.context.set_tensor_address(n, int(dev))
            self.io[n] = (host, dev, mx, dtype, is_in)
        self.size = int(self.io["pixel_values"][2][2])        # 768 (OWL-ViT) / 960 (OWLv2)
        self.q_max = int(self.io["query_embeds"][2][1])
        self.u8 = False                                        # always float input (normalization on the CPU)
        self.max_batch = 1

    def run(self, x: np.ndarray, q: np.ndarray) -> np.ndarray:
        """x [1,3,S,S] float, q [1,Q,512] → logits [N,Q] (before sigmoid). If Q exceeds the profile maximum, it runs in chunks."""
        if q.shape[1] > self.q_max:
            return np.concatenate([self.run(x, q[:, i:i + self.q_max]) for i in range(0, q.shape[1], self.q_max)], axis=1)
        return self._run(x, q, want_boxes=False)

    def run_boxes(self, x: np.ndarray, q: np.ndarray) -> tuple:
        """logits [N,Q] + pred_boxes [N,4] (cx,cy,w,h, 0~1 relative to the padded square) — for the open-vocabulary **detector** (owl_detector).
        Boxes do not depend on the query, so even when Q runs in chunks, the boxes of the first chunk are used."""
        if q.shape[1] > self.q_max:
            parts = [self._run(x, q[:, i:i + self.q_max], want_boxes=(i == 0)) for i in range(0, q.shape[1], self.q_max)]
            return np.concatenate([p[0] for p in parts], axis=1), parts[0][1]
        return self._run(x, q, want_boxes=True)

    def _run(self, x: np.ndarray, q: np.ndarray, want_boxes: bool):
        cuda = self._cuda
        self._ctx.push()
        try:
            self.context.set_input_shape("query_embeds", tuple(q.shape))
            for n, arr in (("pixel_values", x), ("query_embeds", q)):
                host, dev, _, dtype, _ = self.io[n]
                flat = np.ascontiguousarray(arr, dtype=dtype).ravel(); host[:flat.size] = flat
                cuda.memcpy_htod_async(dev, host, self.stream)
            self.context.execute_async_v3(self.stream.handle)
            host, dev, _, _, _ = self.io["logits"]
            cuda.memcpy_dtoh_async(host, dev, self.stream)
            if want_boxes:
                bhost, bdev, _, _, _ = self.io["pred_boxes"]
                cuda.memcpy_dtoh_async(bhost, bdev, self.stream)
            self.stream.synchronize()
            shape = tuple(self.context.get_tensor_shape("logits"))
            logits = host[:int(np.prod(shape))].reshape(shape)[0].astype(np.float32).copy()
            if not want_boxes:
                return logits
            bshape = tuple(self.context.get_tensor_shape("pred_boxes"))
            boxes = bhost[:int(np.prod(bshape))].reshape(bshape)[0].astype(np.float32).copy()
            return logits, boxes
        finally:
            self._ctx.pop()


def owl_preprocess(crop_bgr: np.ndarray, size: int) -> np.ndarray:
    """The OWLv2 processor way: square padding (gray 0.5) → resize to size → CLIP normalization → [1,3,S,S] float32"""
    h, w = crop_bgr.shape[:2]
    side = max(h, w, 1)
    canvas = np.full((side, side, 3), 128, np.uint8)
    canvas[:h, :w] = crop_bgr
    im = cv2.resize(canvas, (size, size), interpolation=cv2.INTER_LINEAR)
    im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    im = (im - CLIP_MEAN) / CLIP_STD
    return np.ascontiguousarray(im.transpose(2, 0, 1)[None])


class OwlMatcher(ClipMatcher):
    """Reuses the spec, group and rule handling of ClipMatcher as is; only the verdict is done the OWL way"""

    def __init__(self, engine_path: str | None, query_npz: str, runner=None, prefix: str = ""):
        super().__init__(None, query_npz, runner=runner or _OwlRunner(engine_path), prefix=prefix)
        self.size = int(getattr(self.runner, "size", 960))

    def _score_owl(self, logits: np.ndarray, groups: list, rule: dict, obj_type=None) -> dict:
        """logits [N, Q (labels of all groups, in order)] → verdict by the ratio of label scores per group (same as the eval_attributes owlvit backend)"""
        probs_all = 1.0 / (1.0 + np.exp(-logits))
        best = probs_all.max(axis=0)                         # best box score per label (query)
        result, hits, tp_sum, k0 = {}, 0, 0.0, 0
        for g in groups:
            n = len(g["labels"]); sc = best[k0:k0 + n]; k0 += n
            p = sc / max(float(sc.sum()), 1e-9)
            k = int(p.argmax()); ti = g["labels"].index(g["target"])
            min_prob = g.get("min_prob", rule["min_prob"])
            tp = (1.0 - float(p[ti])) if g.get("negate") else float(p[ti])   # negated condition: match if it is not the target (2026-09-26)
            hit = bool(k != ti and tp >= min_prob) if g.get("negate") else bool(k == ti and p[k] >= min_prob)
            hits += int(hit); tp_sum += tp
            result[g["name"]] = {"label": g["labels"][k], "prob": round(float(p[k]), 3), "target": g["target"],
                                 "target_prob": round(tp, 3), "hit": hit, "raw_score": round(float(sc[k]), 3),
                                 **({"negate": True} if g.get("negate") else {})}
        n = max(len(result), 1)
        return {"groups": result, "hits": hits, "matched": hits >= rule["min_groups"],
                "score": round(tp_sum / n, 3), **({"type": obj_type} if obj_type else {})}

    def match_many(self, frame: np.ndarray, bboxes: list, obj_types: list | None = None) -> list:
        types = obj_types or [None] * len(bboxes)
        out = []
        for bbox, t in zip(bboxes, types):
            groups = [g for g in self.groups_by_type.get(t, self.groups) if not g.get("gate")]   # gates are only for CLIP head crops — OWL uses full-body crops, so they are not used
            rule = self.rule_by_type.get(t, self.rule)
            if not groups:
                out.append({"groups": {}, "hits": 0, "matched": True, "score": 0.0, **({"type": t} if t else {})}); continue
            x1, y1, x2, y2 = [int(v) for v in bbox]
            crop = frame[max(y1, 0):max(y2, y1 + 8), max(x1, 0):max(x2, x1 + 8)]
            if crop.size == 0:
                out.append({"groups": {}, "hits": 0, "matched": False, "score": 0.0, **({"type": t} if t else {})}); continue
            q = np.concatenate([self.text_emb[g["name"]] for g in groups], axis=0)[None]     # [1,Q,512]
            logits = self.runner.run(owl_preprocess(crop, self.size), q)
            out.append(self._score_owl(logits, groups, rule, t))
        return out
