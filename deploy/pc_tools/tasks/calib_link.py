#!/usr/bin/env python3
"""Appearance-linking measurement — measures "are two observations separated by a gap the same target" on tracking data with identity labels (2026-10-11).

Until now the linking criteria (color distribution · CLIP threshold) were set from 15 pairs rated by eye over 20 crops from a single video. Here, using the identity labels
of public tracking data (MOT format), thousands of same-target and different-target pairs are built, and each appearance model's separating power is measured on the same pairs. Target kinds (people · vehicles · animals) are not restricted.
The data is used only for measurement on this PC — it is not put into the repository or the public release.

  python calib_link.py pairs   --data <MOT root> --out <folder> [--seqs 6] [--per 300] [--gaps 1,3,10,30] [--min-h 64] [--classes 1|any] [--min-vis 0.4]
  python calib_link.py measure --pairs <folder> [<folder> ...] --models color clip_trt hf:facebook/dinov2-small ... --out result.json

MOT format: <root>/<video>/seqinfo.ini (frameRate·imDir·imExt), lines of <video>/gt/gt.txt = frame,id,x,y,w,h,conf,class,visibility, <video>/img1/000001.jpg

Building pairs
- Same target: the same identity is visible at both f and f+gap.
- Different target (hard): among the other identities visible at f+gap, the one closest to the position at f — the opponent that really confuses linking.
- Different target (easy): any other identity visible at f+gap.

Model names
- color                color distribution (the main criterion of current linking, same computation as worker._color_hist)
- clip_trt             the CLIP image engine current linking uses (the attribute matcher deployed on this PC)
- hf:<repo>[:pool]     a Hugging Face image model (safetensors only). pool = cls (default) · mean (mean of patches) · image (CLIP-style image features)
- onnx:<file>[:HxW[:preproc]]  an ONNX re-identification model (input NCHW). Default 256x128 · preprocessing rgbnorm (ImageNet normalization) | bgrnorm | rgbraw | bgrraw | rgb01

What is measured: AUC · EER · same-target recognition rate at 1% · 5% different-target false-match rate, per gap. Plus the precision and recall of the current rules (color · CLIP thresholds).
"""
from __future__ import annotations

import argparse
import configparser
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "jetson_active"))
from tasks import i18n  # noqa: E402  (a command-line tool — prints in the source language)


# ── Building pairs ──
def read_seq(seq: Path, classes, min_vis: float, min_h: int):
    ini = configparser.ConfigParser()
    ini.read(seq / "seqinfo.ini")
    s = ini["Sequence"] if ini.has_section("Sequence") else {}
    fps = float(s.get("frameRate", 30))
    img_dir, ext = seq / s.get("imDir", "img1"), s.get("imExt", ".jpg")
    by_frame = defaultdict(dict)                                         # frame → {id: (x, y, w, h)}
    for line in (seq / "gt" / "gt.txt").read_text().splitlines():
        p = line.replace(" ", "").split(",")
        if len(p) < 6:
            continue
        f, i = int(float(p[0])), int(float(p[1]))
        x, y, w, h = (float(v) for v in p[2:6])
        conf = float(p[6]) if len(p) > 6 else 1.0
        cls = int(float(p[7])) if len(p) > 7 else -1
        vis = float(p[8]) if len(p) > 8 else 1.0
        if conf == 0 or (classes is not None and cls not in classes) or (0 <= vis < min_vis) or h < min_h or w < min_h * 0.25:
            continue
        by_frame[f][i] = (x, y, w, h)
    return fps, img_dir, ext, by_frame


def make_pairs(a) -> int:
    rng = random.Random(a.seed)
    root, out = Path(a.data), Path(a.out)
    (out / "crops").mkdir(parents=True, exist_ok=True)
    classes = None if a.classes == "any" else {int(c) for c in a.classes.split(",")}
    gaps = [float(g) for g in a.gaps.split(",")]
    seqs = sorted(p for p in root.iterdir() if (p / "gt" / "gt.txt").is_file())
    if a.seqs:
        seqs = seqs[:a.seqs] if not a.shuffle else rng.sample(seqs, min(a.seqs, len(seqs)))
    pairs, crops = [], {}

    def crop(seq, img_dir, ext, f, i, box):
        key = f"{seq.name}_{f:06d}_{i}"
        if key in crops:
            return crops[key]
        im = cv2.imread(str(img_dir / f"{f:06d}{ext}"))
        if im is None:
            im = cv2.imread(str(img_dir / f"{f:08d}{ext}"))                # the number of digits differs between datasets
        if im is None:
            return None
        x, y, w, h = box
        x1, y1, x2, y2 = max(0, int(x)), max(0, int(y)), min(im.shape[1], int(x + w)), min(im.shape[0], int(y + h))
        if x2 - x1 < 8 or y2 - y1 < 8:
            return None
        name = f"crops/{key}.jpg"
        cv2.imwrite(str(out / name), im[y1:y2, x1:x2], [cv2.IMWRITE_JPEG_QUALITY, 92])
        crops[key] = name
        return name

    for seq in seqs:
        fps, img_dir, ext, bf = read_seq(seq, classes, a.min_vis, a.min_h)
        frames = sorted(bf)
        if not frames:
            continue
        made = 0
        for g in gaps:
            d = max(1, int(round(g * fps)))
            cand = [(f, i) for f in frames for i in bf[f] if (f + d) in bf and i in bf[f + d]]
            rng.shuffle(cand)
            for f, i in cand[:a.per]:
                others = [j for j in bf[f + d] if j != i]
                ca = crop(seq, img_dir, ext, f, i, bf[f][i])
                cp = crop(seq, img_dir, ext, f + d, i, bf[f + d][i])
                if not ca or not cp:
                    continue
                pairs.append({"seq": seq.name, "gap": g, "a": ca, "b": cp, "same": True, "hard": False})
                if others:
                    ax, ay = bf[f][i][0] + bf[f][i][2] / 2, bf[f][i][1] + bf[f][i][3] / 2
                    near = min(others, key=lambda j: (bf[f + d][j][0] + bf[f + d][j][2] / 2 - ax) ** 2 + (bf[f + d][j][1] + bf[f + d][j][3] / 2 - ay) ** 2)
                    for j, hard in ((near, True), (rng.choice(others), False)):
                        cn = crop(seq, img_dir, ext, f + d, j, bf[f + d][j])
                        if cn:
                            pairs.append({"seq": seq.name, "gap": g, "a": ca, "b": cn, "same": False, "hard": hard})
                made += 1
        print(f"{seq.name}: fps {fps:g} · frames {len(frames)} · anchor observations {made}", flush=True)
    (out / "pairs.json").write_text(json.dumps({"data": root.name, "classes": a.classes, "gaps": gaps, "min_h": a.min_h, "min_vis": a.min_vis, "pairs": pairs}, ensure_ascii=False), encoding="utf-8")
    n_same = sum(p["same"] for p in pairs)
    print(f"{len(pairs)} pairs (same target {n_same} · different target {len(pairs) - n_same}) · {len(crops)} crops → {out}")
    return 0


# ── Features ──
def color_feature(img):
    """Same computation as worker._color_hist: HSV color distribution of the center (excluding 25% at the edges)"""
    h, w = img.shape[:2]
    c = img[int(h * .25):max(h - int(h * .25), int(h * .25) + 2), int(w * .25):max(w - int(w * .25), int(w * .25) + 2)]
    hh = cv2.calcHist([cv2.cvtColor(c, cv2.COLOR_BGR2HSV)], [0, 1, 2], None, [12, 4, 8], [0, 180, 0, 256, 0, 256]).ravel()
    return (hh / (hh.sum() or 1.0)).astype(np.float32)


def embedder(name: str):
    """Model name → (list of crops → normalized feature matrix). Color distributions are not normalized (they are compared differently)."""
    if name == "color":
        return lambda imgs: np.stack([color_feature(i) for i in imgs]), "bhattacharyya"
    if name == "clip_trt":
        from clip_matcher import _TrtRunner, preprocess
        from tasks import device
        mt = device.matcher()
        if not mt or not mt.get("engine_exists"):
            raise SystemExit(i18n.t("calib_link.embedder.no_matcher_engine"))
        runner = _TrtRunner(mt["engine_path"] if "engine_path" in mt else mt["engine"])

        def run(imgs):
            out = []
            for k in range(0, len(imgs), runner.max_batch):
                blob = np.ascontiguousarray(np.stack([preprocess(i, runner.u8, runner.size)[0] for i in imgs[k:k + runner.max_batch]]))
                out.append(np.asarray(runner.run(blob), np.float32).copy())
            return _l2(np.concatenate(out))
        return run, "cosine"
    if name.startswith("hf:"):
        import torch
        from PIL import Image
        from transformers import AutoImageProcessor, AutoModel
        repo, _, pool = name[3:].partition(":")
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        proc = AutoImageProcessor.from_pretrained(repo)
        model = AutoModel.from_pretrained(repo, use_safetensors=True).to(dev).eval()
        pool = pool or ("image" if hasattr(model, "get_image_features") else "cls")

        def run(imgs):
            out = []
            with torch.inference_mode():
                for k in range(0, len(imgs), 64):
                    x = proc(images=[Image.fromarray(cv2.cvtColor(i, cv2.COLOR_BGR2RGB)) for i in imgs[k:k + 64]], return_tensors="pt").to(dev)
                    if pool == "image":
                        e = model.get_image_features(**x)
                        e = e if isinstance(e, torch.Tensor) else e.pooler_output
                    else:
                        o = model(**x)
                        h = o.last_hidden_state
                        e = h[:, 0] if pool == "cls" else h[:, 1:].mean(1) if pool == "mean" else torch.cat([h[:, 0], h[:, 1:].mean(1)], 1)
                    out.append(e.float().cpu().numpy())
            return _l2(np.concatenate(out))
        return run, "cosine"
    if name.startswith("onnx:"):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        parts = name[5:].split(":")
        path = parts[0]
        H, W = (int(v) for v in (parts[1] if len(parts) > 1 and parts[1] else "256x128").lower().split("x"))
        mode = parts[2] if len(parts) > 2 else "rgbnorm"                   # rgbnorm (ImageNet normalization) · bgrnorm · rgbraw (0~255) · bgrraw · rgb01
        opt = ort.SessionOptions()
        opt.log_severity_level = 3
        sess = ort.InferenceSession(path, opt, providers=[p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()])
        inp = sess.get_inputs()[0]
        fixed = inp.shape[0] if isinstance(inp.shape[0], int) else None      # models with a fixed batch size are run in chunks of that size (padded when short)
        step = fixed or 32
        mean, std = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)

        def prep(i):
            x = cv2.resize(i, (W, H), interpolation=cv2.INTER_LINEAR)
            if mode.startswith("rgb"):
                x = cv2.cvtColor(x, cv2.COLOR_BGR2RGB)
            x = x.astype(np.float32)
            if mode.endswith("norm"):
                m, sd = (mean, std) if mode.startswith("rgb") else (mean[::-1], std[::-1])
                x = (x / 255.0 - m) / sd
            elif mode.endswith("01"):
                x = x / 255.0
            return x.transpose(2, 0, 1)

        def run(imgs):
            out = []
            for k in range(0, len(imgs), step):
                x = np.stack([prep(i) for i in imgs[k:k + step]])
                n = len(x)
                if fixed and n < fixed:
                    x = np.concatenate([x, np.repeat(x[-1:], fixed - n, 0)])
                out.append(np.asarray(sess.run(None, {inp.name: x})[0], np.float32).reshape(len(x), -1)[:n])
            return _l2(np.concatenate(out))
        return run, "cosine"
    raise SystemExit(i18n.t("calib_link.embedder.unknown_model", name=str(name)))


def _l2(m):
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


# ── Metrics ──
def roc(pos, neg) -> dict:
    """Same-target scores · different-target scores → AUC · EER · recognition rate at 1% · 5% false-match rate and those thresholds"""
    pos, neg = np.sort(np.asarray(pos, np.float64)), np.sort(np.asarray(neg, np.float64))
    if not len(pos) or not len(neg):
        return {}
    lt, le = np.searchsorted(neg, pos, "left"), np.searchsorted(neg, pos, "right")
    auc = float((lt + 0.5 * (le - lt)).sum()) / (len(pos) * len(neg))        # probability that a same-target pair scores higher than a different-target pair (ties count half)
    out = {"auc": round(float(auc), 4), "n_same": int(len(pos)), "n_diff": int(len(neg)), "mean_same": round(float(pos.mean()), 4), "mean_diff": round(float(neg.mean()), 4)}
    for far in (0.01, 0.05):
        thr = float(neg[min(len(neg) - 1, int(np.ceil(len(neg) * (1 - far))))])    # threshold exceeded by only a far fraction of the different-target pairs
        out[f"tar_at_far{int(far * 100)}"] = round(float((pos > thr).mean()), 4)
        out[f"thr_at_far{int(far * 100)}"] = round(thr, 4)
    ths = np.unique(np.concatenate([pos, neg]))
    fa = 1.0 - np.searchsorted(neg, ths, "left") / len(neg)                  # share of different-target pairs at or above the threshold
    fr = np.searchsorted(pos, ths, "left") / len(pos)                        # share of same-target pairs below the threshold
    k = int(np.argmin(np.abs(fa - fr)))
    out["eer"], out["thr_eer"] = round(float((fa[k] + fr[k]) / 2), 4), round(float(ths[k]), 4)
    return out


def measure(a) -> int:
    pairs, base = [], {}
    for d in a.pairs:
        doc = json.loads((Path(d) / "pairs.json").read_text(encoding="utf-8"))
        for p in doc["pairs"]:
            pairs.append({**p, "a": str(Path(d) / p["a"]), "b": str(Path(d) / p["b"]), "data": doc["data"]})
        base[doc["data"]] = {k: doc[k] for k in ("classes", "gaps", "min_h", "min_vis")}
    files = sorted({p["a"] for p in pairs} | {p["b"] for p in pairs})
    imgs = [cv2.imread(f) for f in files]
    idx = {f: k for k, f in enumerate(files)}
    print(f"{len(pairs)} pairs · {len(files)} crops · data {sorted(base)}", flush=True)
    scores, timing, failed = {}, {}, {}
    keep = Path(a.out).with_suffix(".scores.npz")                          # keep the per-model scores — models already measured are skipped on a rerun
    if keep.is_file():
        old = np.load(keep, allow_pickle=False)
        if int(old["n_pairs"]) == len(pairs):
            scores = {k[2:]: old[k] for k in old.files if k.startswith("s:")}
            timing = json.loads(str(old["timing"]))
    for name in a.models:
        if name in scores:
            print(f"{name}: using the scores measured earlier", flush=True)
            continue
        try:                                                              # even if one model fails to open, measure the rest
            t0 = time.time()
            fn, how = embedder(name)
            t_load = time.time() - t0
            t0 = time.time()
            feats = fn(imgs)
            dt = time.time() - t0
        except Exception as e:                                            # noqa: BLE001
            failed[name] = f"{type(e).__name__}: {e}"[:300]
            print(f"{name}: failed — {failed[name]}", flush=True)
            continue
        if how == "bhattacharyya":
            s = np.array([float(np.sum(np.sqrt(feats[idx[p["a"]]] * feats[idx[p["b"]]]))) for p in pairs])
        else:
            s = np.array([float(feats[idx[p["a"]]] @ feats[idx[p["b"]]]) for p in pairs])
        scores[name] = s
        timing[name] = {"load_s": round(t_load, 1), "ms_per_crop": round(1000 * dt / len(imgs), 2), "dim": int(feats.shape[1])}
        print(f"{name}: dim {feats.shape[1]} · {timing[name]['ms_per_crop']} ms per crop", flush=True)
        del fn, feats
        np.savez(keep, n_pairs=len(pairs), timing=json.dumps(timing), **{"s:" + k: v for k, v in scores.items()})
    same = np.array([p["same"] for p in pairs]); hard = np.array([p["hard"] for p in pairs]); gap = np.array([p["gap"] for p in pairs]); data = np.array([p["data"] for p in pairs])
    result = {"pairs": len(pairs), "crops": len(files), "data": base, "timing": timing, "failed": failed, "models": {}}
    for name, s in scores.items():
        row = {"all_hard": roc(s[same], s[~same & hard]), "all_easy": roc(s[same], s[~same & ~hard]), "by_gap": {}, "by_data": {}}
        for g in sorted(set(gap)):
            row["by_gap"][f"{g:g}s"] = roc(s[same & (gap == g)], s[~same & hard & (gap == g)])
        for dname in sorted(set(data)):
            row["by_data"][dname] = roc(s[same & (data == dname)], s[~same & hard & (data == dname)])
        result["models"][name] = row
    if "color" in scores and "clip_trt" in scores:                          # current rules: long-gap criteria (color 0.75 · CLIP 0.75), short-gap criteria (color 0.65 · CLIP 0.7)
        for label, tc, te in (("rule_long(color>=0.75,clip>=0.75)", 0.75, 0.75), ("rule_short(color>=0.65,clip>=0.70)", 0.65, 0.70)):
            link = (scores["color"] >= tc) & (scores["clip_trt"] >= te)
            tp, fp, fn_ = int((link & same).sum()), int((link & ~same & hard).sum()), int((~link & same).sum())
            result[label] = {"precision_vs_hard": round(tp / max(1, tp + fp), 4), "recall": round(tp / max(1, tp + fn_), 4), "linked_same": tp, "linked_wrong": fp}
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{i18n.t('calib_link.measure.model_column'):<44}{'AUC':>7}{'EER':>7}{'1%':>7}{'5%':>7}   (against the hard different-target pairs · 1%·5% = share of same targets recognized at that false-match rate)")
    for name, row in result["models"].items():
        r = row["all_hard"]
        print(f"{name:<44}{r.get('auc', 0):>7.3f}{r.get('eer', 0):>7.3f}{r.get('tar_at_far1', 0):>7.3f}{r.get('tar_at_far5', 0):>7.3f}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pairs")
    p.add_argument("--data", required=True); p.add_argument("--out", required=True)
    p.add_argument("--seqs", type=int, default=0); p.add_argument("--shuffle", action="store_true")
    p.add_argument("--per", type=int, default=300, help="anchor observations per video and gap")
    p.add_argument("--gaps", default="1,3,10,30"); p.add_argument("--min-h", type=int, default=64)
    p.add_argument("--classes", default="1", help="MOT class numbers (1 = pedestrian) or any")
    p.add_argument("--min-vis", type=float, default=0.4); p.add_argument("--seed", type=int, default=7)
    m = sub.add_parser("measure")
    m.add_argument("--pairs", nargs="+", required=True); m.add_argument("--models", nargs="+", required=True); m.add_argument("--out", required=True)
    a = ap.parse_args()
    return make_pairs(a) if a.cmd == "pairs" else measure(a)


if __name__ == "__main__":
    sys.exit(main())
