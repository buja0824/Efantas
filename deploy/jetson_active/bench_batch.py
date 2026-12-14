"""
CLIP engine batch latency microbench (for validating dynamic-batch engines)

  python3 bench_batch.py --engine flavour__CLIP-ViT-B-16-DataComp.XL-s13B-b90K_fp16.engine --batches 1,3,6,15
Prints the total latency for batch n and the latency per crop. 3 regions × 5 new judgments = 15 is the practical maximum.
"""
import argparse
import json
import time

import numpy as np

from clip_matcher import _TrtRunner


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True)
    ap.add_argument("--batches", default="1,3,6,15")
    ap.add_argument("--iters", type=int, default=30)
    a = ap.parse_args()
    r = _TrtRunner(a.engine)
    rows = []
    for n in [int(x) for x in a.batches.split(",")]:
        if n > r.max_batch:
            continue
        x = np.random.rand(n, 3, 224, 224).astype(np.float32)
        for _ in range(5):
            r.run(x)
        t0 = time.perf_counter()
        for _ in range(a.iters):
            r.run(x)
        ms = (time.perf_counter() - t0) / a.iters * 1000
        rows.append({"batch": n, "ms": round(ms, 2), "ms_per_crop": round(ms / n, 2)})
    print(json.dumps({"engine": a.engine, "max_batch": r.max_batch, "dynamic": r.dynamic, "rows": rows}))


if __name__ == "__main__":
    main()
