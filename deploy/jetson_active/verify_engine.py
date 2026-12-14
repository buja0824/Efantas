"""
TRT engine equivalence · latency check (the device verification step of the deploy pipeline) — for single and multiple outputs

Feeds the reference saved at export (<onnx>_ref.npz: x=input, other keys=PyTorch outputs) into the engine and prints the per-output cosine similarity and
latency (ms) as one JSON line. Outputs are matched by partial name match (ref keys 'ref'/'logits'/'boxes' ↔ engine tensor names),
otherwise by shape.

  python3 verify_engine.py --engine clip_b16_img_fp16.engine --ref clip_b16_img_ref.npz
  python3 verify_engine.py --engine rtdetr_v2_r18_fp16.engine --ref rtdetr_v2_r18_ref.npz
"""
import argparse
import json
import sys
import time

import numpy as np
import texts


class _MultiRunner:
    """TRT runner with 1 input and N outputs (shares the same CUDA context as clip_matcher._TrtRunner)"""

    def __init__(self, engine_path):
        import pycuda.driver as cuda
        import tensorrt as trt
        from rtdetr_detector import _ensure_cuda_ctx, _load_plugins, TRT_LOGGER
        self._cuda, self._trt = cuda, trt
        self._ctx = _ensure_cuda_ctx()
        _load_plugins()
        with open(engine_path, "rb") as f:
            self.engine = trt.Runtime(TRT_LOGGER).deserialize_cuda_engine(f.read())
        if self.engine is None:
            raise RuntimeError(texts.t("verify_engine.deserialize_failed", engine_path=engine_path))
        self.context = self.engine.create_execution_context()
        self.stream = cuda.Stream()
        self.inp, self.inputs, self.outs = None, [], []
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            shape = tuple(self.engine.get_tensor_shape(name))
            is_in = self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT
            if any(d == -1 for d in shape):             # dynamic axis (batch or the OWL query count): buffers at the profile maximum
                if is_in:
                    mx = tuple(self.engine.get_tensor_profile_shape(name, 0)[2])
                else:
                    qmax = max(self.engine.get_tensor_profile_shape(nm, 0)[2][-2] for nm in self._dyn_inputs()) if self._dyn_inputs() else 1
                    mx = tuple(qmax if d == -1 else d for d in shape)
                shape = mx
            dtype = trt.nptype(self.engine.get_tensor_dtype(name))
            host = cuda.pagelocked_empty(int(np.prod(shape)), dtype)
            dev = cuda.mem_alloc(host.nbytes)
            self.context.set_tensor_address(name, int(dev))
            rec = (name, host, dev, shape)
            if is_in:
                self.inputs.append(rec)
                if self.inp is None:
                    self.inp = rec
            else:
                self.outs.append(rec)
        self.input_names = [r[0] for r in self.inputs]

    def _dyn_inputs(self):
        return [self.engine.get_tensor_name(i) for i in range(self.engine.num_io_tensors)
                if self.engine.get_tensor_mode(self.engine.get_tensor_name(i)) == self._trt.TensorIOMode.INPUT
                and any(d == -1 for d in self.engine.get_tensor_shape(self.engine.get_tensor_name(i)))]

    def run(self, x):
        """x: an array (one input) or {input name: array} (multiple inputs; key 'x' goes to the first input). Dynamic axes are set from the array shape."""
        cuda = self._cuda
        feeds = dict(x) if isinstance(x, dict) else {self.inp[0]: x}
        if "x" in feeds:
            feeds[self.inp[0]] = feeds.pop("x")
        self._ctx.push()
        try:
            for name, host, dev, shape in self.inputs:
                arr = np.asarray(feeds[name])
                if tuple(arr.shape) != tuple(self.engine.get_tensor_shape(name)):
                    self.context.set_input_shape(name, tuple(arr.shape))
                flat = arr.ravel().astype(host.dtype); host[:flat.size] = flat
                cuda.memcpy_htod_async(dev, host, self.stream)
            self.context.execute_async_v3(self.stream.handle)
            for _, h, d, _ in self.outs:
                cuda.memcpy_dtoh_async(h, d, self.stream)
            self.stream.synchronize()
            out = {}
            for n, h, _, s in self.outs:
                shape = tuple(self.context.get_tensor_shape(n))
                out[n] = h[:int(np.prod(shape))].reshape(shape).copy()
            return out
        finally:
            self._ctx.pop()


def _decode(logits, boxes, th):
    """RT-DETR output → list of (class, conf, cxcywh) (same rule as the runner postprocess)"""
    sc = 1.0 / (1.0 + np.exp(-np.clip(logits[0], -50, 50)))
    cid = sc.argmax(1); conf = sc[np.arange(len(sc)), cid]; m = conf >= th
    return [(int(c), float(p), b) for c, p, b in zip(cid[m], conf[m], boxes[0][m])]


def _iou(a, b):
    ax1, ay1, ax2, ay2 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx1, by1, bx2, by2 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw, ih = max(0, min(ax2, bx2) - max(ax1, bx1)), max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


def det_agreement(ref_l, ref_b, out_l, out_b, th=0.4, iou_th=0.6):
    """For the DETR family the top-k query order changes in fp16, so tensor cosine is meaningless — measure the agreement rate on detections (class + IoU)"""
    R, O = _decode(ref_l, ref_b, th), _decode(out_l, out_b, th)
    used, matched, dconf = set(), 0, []
    for c, p, b in R:
        best, bj = 0.0, None
        for j, (c2, p2, b2) in enumerate(O):
            if j in used or c2 != c:
                continue
            v = _iou(b, b2)
            if v > best:
                best, bj = v, j
        if bj is not None and best >= iou_th:
            used.add(bj); matched += 1; dconf.append(abs(p - O[bj][1]))
    denom = max(len(R), len(O), 1)
    return {"ref_dets": len(R), "engine_dets": len(O), "matched": matched, "agreement": round(matched / denom, 4),
            "mean_conf_diff": round(float(np.mean(dconf)), 4) if dconf else None}


def _cos(a, b):
    a, b = a.reshape(-1).astype(np.float64), b.reshape(-1).astype(np.float64)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def smoke(engine: str, image: str, classes: list[str], input_hw, normalize: bool, iters: int, conf: float = 0.5) -> dict:
    """Device smoke check for engines without reference outputs (local TAO training, etc.: plugin ops, so no PC onnxruntime reference is possible):
    checks load · inference · detection output · latency on a real-photo input. Not a proof of equivalence, only evidence that 'it works'."""
    import cv2
    from rtdetr_detector import RTDETRDetector
    det = RTDETRDetector(engine, input_hw=tuple(input_hw), conf_thresh=conf, classes=classes, normalize=normalize)
    img = cv2.imread(image)
    if img is None:
        return {"ok": False, "error": texts.t("verify_engine.no_image", image=image)}
    dets = det.detect(img)
    for _ in range(3):
        det.detect(img)
    t0 = time.perf_counter()
    for _ in range(iters):
        det.detect(img)
    ms = (time.perf_counter() - t0) / iters * 1000
    by_cls = {}
    for d in dets:
        by_cls[d["class_name"]] = by_cls.get(d["class_name"], 0) + 1
    return {"ok": len(dets) > 0, "mode": "smoke", "detections": len(dets), "by_class": by_cls,
            "max_conf": round(max((d["confidence"] for d in dets), default=0.0), 3), "latency_ms": round(ms, 2),
            "in_shape": [1, 3, *input_hw], "engine": engine, "image": image, "criterion": texts.t("verify_engine.criterion_smoke")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--ref", default=None, help="reference npz (without it, --smoke is required)")
    ap.add_argument("--smoke", default=None, metavar="IMAGE", help="real photo for the smoke check (engines without a reference)")
    ap.add_argument("--classes", default=None, help="smoke: class list (comma-separated)")
    ap.add_argument("--input-hw", default="640,640", help="smoke: input h,w")
    ap.add_argument("--normalize", action="store_true", help="smoke: ImageNet normalization (TAO engines)")
    ap.add_argument("--iters", type=int, default=50)
    ap.add_argument("--min-cosine", type=float, default=0.99)
    ap.add_argument("--min-det-agreement", type=float, default=0.9, help="detector: minimum detection agreement with the reference")
    a = ap.parse_args()
    if a.smoke:
        hw = [int(x) for x in a.input_hw.split(",")]
        res = smoke(a.engine, a.smoke, (a.classes or "").split(","), hw, a.normalize, a.iters)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(0 if res.get("ok") else 1)
    if not a.ref:
        ap.error("--ref or --smoke is required")
    r = _MultiRunner(a.engine)
    d = np.load(a.ref)
    feeds = {"x": d["x"], **{k: d[k] for k in d.files if k in r.input_names}}   # multiple inputs (OWL: query_embeds) by name
    x = feeds
    refs = {k: d[k] for k in d.files if k != "x" and k not in r.input_names}
    outs = r.run(x)
    # match by partial name, then by shape
    pairs, used = {}, set()
    for rk, rv in refs.items():
        hit = next((n for n in outs if n not in used and (rk in n or n in rk or (rk == "ref"))), None)
        if hit is None or outs[hit].shape != rv.shape:
            hit = next((n for n in outs if n not in used and outs[n].shape == rv.shape), None)
        if hit is None:
            print(json.dumps({"ok": False, "error": texts.t("verify_engine.no_matching_output", rk=rk, shape=rv.shape)
                                                    + str({n: list(v.shape) for n, v in outs.items()})}))
            sys.exit(2)
        used.add(hit); pairs[rk] = hit
    cos = {rk: round(_cos(outs[n], refs[rk]), 5) for rk, n in pairs.items()}
    for _ in range(5):
        r.run(x)
    t0 = time.perf_counter()
    for _ in range(a.iters):
        r.run(x)
    ms = (time.perf_counter() - t0) / a.iters * 1000
    worst = min(cos.values())
    res = {"ok": worst >= a.min_cosine, "cosine": worst, "cosine_by_output": cos, "latency_ms": round(ms, 2),
           "outputs": {n: list(v.shape) for n, v in outs.items()}, "in_shape": list(r.inp[3]), "engine": a.engine}
    if "logits" in pairs and "boxes" in pairs:      # detectors: the agreement rate of detections is the criterion
        # threshold adaptation: open-vocabulary detectors with low reference scores (max 0.3~0.4) like OWL give 0 detections at 0.5 → half the reference max probability (floor 0.1)
        ref_max = float(1.0 / (1.0 + np.exp(-refs["logits"])).max())
        th = 0.5 if ref_max >= 0.6 else max(0.1, round(ref_max * 0.5, 3))
        det = det_agreement(refs["logits"], refs["boxes"], outs[pairs["logits"]], outs[pairs["boxes"]], th=th) if "th" in det_agreement.__code__.co_varnames else det_agreement(refs["logits"], refs["boxes"], outs[pairs["logits"]], outs[pairs["boxes"]])
        det["threshold"] = th
        res["detections"] = det
        res["ok"] = det["agreement"] >= a.min_det_agreement and det["ref_dets"] > 0
        res["criterion"] = texts.t("verify_engine.criterion_agreement", minimum=a.min_det_agreement)
    print(json.dumps(res))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
