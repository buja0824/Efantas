"""
OWL-ViT (open-vocabulary detector) TRT engine bench — measures the Jetson latency and FPS of "one query-condition detection" on the same device as our chain.
Engine input: pixel_values [1,3,768,768] fp16 + query_embeds [1,Q,512] fp16 (Q dynamic, profile max 4~16) → logits [1,576,Q], boxes.

  python3 bench_owl.py --engine owlvit_b32_fp16.engine --ref owlvit_b32_ref.npz --video testvids/cars.mp4 --frames 100
"""
import argparse
import json
import time

import cv2
import numpy as np

MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


class OwlRunner:
    def __init__(self, engine_path):
        import pycuda.driver as cuda
        import tensorrt as trt
        from rtdetr_detector import _ensure_cuda_ctx, _load_plugins, TRT_LOGGER
        self.cuda, self.trt = cuda, trt
        self.ctx = _ensure_cuda_ctx(); _load_plugins()
        self.engine = trt.Runtime(TRT_LOGGER).deserialize_cuda_engine(open(engine_path, "rb").read())
        self.context = self.engine.create_execution_context()
        self.stream = cuda.Stream()
        self.io = {}
        for i in range(self.engine.num_io_tensors):
            n = self.engine.get_tensor_name(i)
            sh = list(self.engine.get_tensor_shape(n))
            if self.engine.get_tensor_mode(n) == trt.TensorIOMode.INPUT:
                mx = list(self.engine.get_tensor_profile_shape(n, 0)[2]) if any(d == -1 for d in sh) else sh
            else:
                mx = [self.engine.get_tensor_profile_shape("query_embeds", 0)[2][1] if d == -1 else d for d in sh]
            dtype = trt.nptype(self.engine.get_tensor_dtype(n))
            host = cuda.pagelocked_empty(int(np.prod(mx)), dtype); dev = cuda.mem_alloc(host.nbytes)
            self.context.set_tensor_address(n, int(dev))
            self.io[n] = (host, dev, mx, dtype, self.engine.get_tensor_mode(n) == trt.TensorIOMode.INPUT)
        self.size = int(self.io["pixel_values"][2][2])       # 768 (OWL-ViT) / 960 (OWLv2)

    def run(self, x, q):
        cuda = self.cuda
        self.ctx.push()
        try:
            self.context.set_input_shape("query_embeds", tuple(q.shape))
            for n, arr in (("pixel_values", x), ("query_embeds", q)):
                host, dev, _, dtype, _ = self.io[n]
                flat = arr.astype(dtype).ravel(); host[:flat.size] = flat
                cuda.memcpy_htod_async(dev, host, self.stream)
            self.context.execute_async_v3(self.stream.handle)
            outs = {}
            for n, (host, dev, mx, dtype, is_in) in self.io.items():
                if is_in:
                    continue
                cuda.memcpy_dtoh_async(host, dev, self.stream)
            self.stream.synchronize()
            Q = q.shape[1]
            for n, (host, dev, mx, dtype, is_in) in self.io.items():
                if is_in:
                    continue
                shape = tuple(self.context.get_tensor_shape(n))
                outs[n] = host[:int(np.prod(shape))].reshape(shape).astype(np.float32).copy()
            return outs
        finally:
            self.ctx.pop()


def preprocess(frame_bgr, size=768):
    im = cv2.resize(frame_bgr, (size, size), interpolation=cv2.INTER_LINEAR)
    im = cv2.cvtColor(im, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    im = (im - MEAN) / STD
    return np.ascontiguousarray(im.transpose(2, 0, 1)[None])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True); ap.add_argument("--ref", required=True)
    ap.add_argument("--video", default=None); ap.add_argument("--frames", type=int, default=100)
    ap.add_argument("--thresh", type=float, default=0.1)
    a = ap.parse_args()
    r = OwlRunner(a.engine); d = np.load(a.ref)
    q_all = d["query_embeds"]
    # 1) reference equivalence (5 queries)
    o = r.run(d["x"], q_all)
    cos = lambda x, y: float(x.reshape(-1) @ y.reshape(-1) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
    res = {"engine": a.engine, "input": r.size, "ref_cos": {"logits": round(cos(o["logits"], d["logits"]), 5), "boxes": round(cos(o["pred_boxes"], d["boxes"]), 5)}}
    # 2) latency: 1 / 3 / 5 queries
    for Q in (1, 3, 5):
        q = q_all[:, :Q]
        for _ in range(3): r.run(d["x"], q)
        t0 = time.perf_counter(); n = 20
        for _ in range(n): r.run(d["x"], q)
        res[f"ms_Q{Q}"] = round((time.perf_counter() - t0) / n * 1000, 2)
    # 3) video frame processing FPS (including preprocessing, 3 queries: person / hat / white SUV)
    if a.video:
        cap = cv2.VideoCapture(a.video); q = q_all[:, [0, 1, 4]]
        t0 = time.perf_counter(); n = 0; dets = 0
        while n < a.frames:
            ok, f = cap.read()
            if not ok: break
            o = r.run(preprocess(f, r.size), q)
            sc = 1 / (1 + np.exp(-o["logits"][0]))
            dets += int((sc.max(axis=1) >= a.thresh).sum()); n += 1
        el = time.perf_counter() - t0
        res["video"] = {"frames": n, "fps": round(n / el, 1), "ms_per_frame": round(el / n * 1000, 1), "dets_per_frame": round(dets / max(n, 1), 1), "thresh": a.thresh}
    print(json.dumps(res))


if __name__ == "__main__":
    main()
