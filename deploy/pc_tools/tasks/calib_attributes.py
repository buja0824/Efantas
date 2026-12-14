#!/usr/bin/env python3
"""Measuring attribute verdict thresholds (2-5, 2026-10-08) — runs attribute datasets with ground truth through the same path as attribute.clip (domain groups · TRT B/16 · ViT-L override · head gate),
measures the precision of "true" · "false" verdicts per threshold, and builds a per-label verdict threshold table.

  # 1) draw samples — a Python with pandas · pyarrow (the server venv does not have them). Research datasets: used only on this PC and not redistributed
  python3 calib_attributes.py --export /tmp/pa100k --dataset pa100k --n 1000
  python3 calib_attributes.py --export /tmp/cuhk --dataset cuhk --n 1000
  python3 calib_attributes.py --export /tmp/cars --dataset cars --n 600
  # 2) measure — server venv (TRT engines · ViT-L)
  ~/.efantas/venv/bin/python calib_attributes.py --samples /tmp/pa100k --out calibration/pa100k.json
  # 3) threshold table — merge the measurement results
  ~/.efantas/venv/bin/python calib_attributes.py --table calibration/pa100k.json calibration/cuhk.json calibration/cars.json

Table rule: picks the lowest threshold reaching the target precision (default 0.85) (with at least 10 verdicts). A label has one of three states:
  measured    enough samples (20+ positives) · a threshold beats the target → true/false by that threshold
  unreliable  enough samples but no threshold reaches the target → attribute.clip gives that verdict as unknown (attribute_unreliable)
  unmeasured  too few samples → judged by the default rule (the domain's min_prob), recording that there is no evidence
Group totals (precision with labels pooled) are inflated by majority labels, so they are not used as label thresholds (kept only for reference).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "jetson_active"))
from tasks import i18n  # noqa: E402  (a command-line tool — prints and records in the source language)

THRESHOLDS = [0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95]
TARGET_PRECISION = 0.85
MIN_CALLS = 10
TABLE = HERE / "calibration" / "attribute_thresholds.json"


def export_samples(dataset: str, n: int, seed: int, out: Path):
    import eval_attributes as E
    fn = {"pa100k": E.adapter_pa100k_hf, "cuhk": E.adapter_cuhk_hf, "cars": E.adapter_stanford_cars_hf,
          "pa100k_hat": E.adapter_pa100k_hat_hf, "cuhk_wear": E.adapter_cuhk_wear_hf}[dataset]
    rows = fn(n, seed)
    out.mkdir(parents=True, exist_ok=True)
    meta = []
    for i, (data, labels) in enumerate(rows):
        f = f"{i:05d}.jpg"
        (out / f).write_bytes(data if isinstance(data, (bytes, bytearray)) else Path(data).read_bytes())
        meta.append({"file": f, "labels": labels})
    target = "vehicle" if dataset == "cars" else "person"
    (out / "labels.json").write_text(json.dumps({"dataset": dataset, "target": target, "seed": seed, "rows": meta}, ensure_ascii=False), encoding="utf-8")
    print(f"{dataset}: {len(meta)} images → {out}")


def measure(samples: Path, out: Path | None):
    import cv2
    import numpy as np
    import domains
    import make_query
    from clip_matcher import ClipMatcher
    from tasks import device
    from tasks.worker import _TorchClipRunner

    meta = json.loads((samples / "labels.json").read_text(encoding="utf-8"))
    target = meta["target"]
    dom = domains.load("urban_street")["targets"][target]
    present = sorted({g for r in meta["rows"] for g in r["labels"]} & set(dom["groups"]))
    mt, vf = device.matcher(), device.verifier()
    groups = [{"name": g, "region": dom["groups"][g]["region"], "template": dom["groups"][g]["template"], "labels": dom["groups"][g]["labels"],
               "target": dom["groups"][g]["labels"][0]} for g in present]
    spec = {"query_id": "calib", "model": mt["hf_id"], "target_type": target, "groups": groups, "match_rule": {"min_groups": 1, "min_prob": 0.5},
            "domain_runtime": {"targets": {target: {"regions": dom.get("regions") or {}}}}}
    use_v = [g for g in present if g in vf["groups"]]
    vprefix = re.sub(r"[^A-Za-z0-9._-]+", "__", vf["hf_id"]) + "__"
    arrays = make_query.build(spec, extra_models=[(vprefix, vf["hf_id"])] if use_v else [], detector_owl="")
    npz = Path(tempfile.mkdtemp(prefix="calib_")) / "q.npz"
    np.savez(npz, **arrays)
    cm_b = ClipMatcher(mt["engine_path"], str(npz))
    cm_l = ClipMatcher(None, str(npz), runner=_TorchClipRunner(vf["hf_id"]), prefix=vprefix) if use_v else None
    recs, t0 = [], time.time()
    for r in meta["rows"]:
        img = cv2.imread(str(samples / r["file"]), cv2.IMREAD_COLOR)
        if img is None:
            continue
        h, w = img.shape[:2]
        pad = max(4, int(0.08 * h))                                   # person image = the whole box → a top margin avoids the 'head out of frame' rule
        frame = cv2.copyMakeBorder(img, pad, 0, 0, 0, cv2.BORDER_CONSTANT, value=(127, 127, 127))
        box = [0, pad, w, pad + h]
        rb = cm_b.match(frame, box, target)
        rl = cm_l.match(frame, box, target) if cm_l else None
        pred = {}
        for g in present:
            res = rl if (rl is not None and g in vf["groups"]) else rb
            gr = (res.get("groups") or {}).get(g)
            pred[g] = None if gr is None else [gr["label"], gr["prob"]]
        recs.append({"gt": r["labels"], "pred": pred})
    result = {"dataset": meta["dataset"], "target": target, "n": len(recs), "seed": meta.get("seed"), "date": time.strftime("%Y-%m-%d"),
              "path": i18n.t("calib_attributes.measure.path_engine") + (i18n.t("calib_attributes.measure.path_override", groups=','.join(use_v)) if use_v else "")
              + i18n.t("calib_attributes.measure.path_head_gate"),
              "seconds": round(time.time() - t0, 1), "groups": {}}
    for g in present:
        labels = dom["groups"][g]["labels"]
        rows_g = [r for r in recs if g in r["gt"]]
        per = {}
        for lb in labels + ["__pooled__"]:
            res = []
            for t in THRESHOLDS:
                tp = fp = nok = nbad = unk = 0
                for r in rows_g:
                    p = r["pred"][g]
                    gt = r["gt"][g]
                    neg = gt.startswith("!")                         # '!X' = we only know the truth is not X (e.g. wears a hat but the type is unknown) — used only for X's statistics
                    if neg and lb != gt[1:]:
                        continue
                    if p is None or p[1] < t:
                        unk += 1
                        continue
                    if lb == "__pooled__":                           # group total: is the top label the truth
                        if neg:
                            continue
                        tp += p[0] == gt
                        fp += p[0] != gt
                        continue
                    if p[0] == lb:
                        tp += (not neg) and gt == lb
                        fp += neg or gt != lb
                    else:
                        nok += neg or gt != lb
                        nbad += (not neg) and gt == lb
                res.append({"t": t, "true_calls": tp + fp, "precision_true": round(tp / (tp + fp), 3) if tp + fp else None,
                            "false_calls": nok + nbad, "precision_false": round(nok / (nok + nbad), 3) if nok + nbad else None,
                            "unknown_rate": round(unk / max(len(rows_g), 1), 3)})
            per[lb] = {"positives": sum(1 for r in rows_g if r["gt"][g] == lb) if lb != "__pooled__" else len(rows_g), "by_threshold": res}
        result["groups"][g] = {"n": len(rows_g), "labels": per}
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for g, v in result["groups"].items():
        pooled = v["labels"]["__pooled__"]["by_threshold"]
        print(f"{target}/{g}: n={v['n']} · pooled precision " + " ".join(f"{r['t']}:{r['precision_true']}" for r in pooled if r["t"] in (0.5, 0.6, 0.7, 0.8, 0.9)))
    print(f"({result['n']} images, {result['seconds']}s)")


def _pick(rows, key, calls_key):
    for r in rows:                                                    # thresholds in ascending order — the lowest one that beats the target
        if r[key] is not None and r[calls_key] >= MIN_CALLS and r[key] >= TARGET_PRECISION:
            return r["t"], r[key], r[calls_key]
    return None, None, None


def build_table(files: list):
    table = {"target_precision": TARGET_PRECISION, "min_calls": MIN_CALLS, "date": time.strftime("%Y-%m-%d"), "sources": [], "targets": {}}
    for f in files:
        m = json.loads(Path(f).read_text(encoding="utf-8"))
        table["sources"].append({"dataset": m["dataset"], "n": m["n"], "path": m["path"], "date": m["date"]})
        tgt = table["targets"].setdefault(m["target"], {})
        for g, v in m["groups"].items():
            pooled = v["labels"]["__pooled__"]["by_threshold"]
            pt, pp, pc = _pick(pooled, "precision_true", "true_calls")
            entry = {"dataset": m["dataset"], "n": v["n"], "pooled": {"true_min_prob": pt, "precision": pp, "calls": pc}, "labels": {}}
            for lb, lv in v["labels"].items():
                if lb == "__pooled__":
                    continue
                tt, tp_, tc = _pick(lv["by_threshold"], "precision_true", "true_calls")
                ft, fp_, fc = _pick(lv["by_threshold"], "precision_false", "false_calls")
                best_t = max((r["precision_true"] for r in lv["by_threshold"] if r["precision_true"] is not None and r["true_calls"] >= MIN_CALLS), default=None)
                best_f = max((r["precision_false"] for r in lv["by_threshold"] if r["precision_false"] is not None and r["false_calls"] >= MIN_CALLS), default=None)
                small = lv["positives"] < 20
                entry["labels"][lb] = {"positives": lv["positives"],
                                       "true": {"state": "unmeasured" if small else ("measured" if tt is not None else "unreliable"),
                                                "min_prob": None if small else tt, "precision": None if small else tp_, "best_precision": best_t},
                                       "false": {"state": "measured" if ft is not None else ("unmeasured" if small else "unreliable"),
                                                 "min_prob": ft, "precision": fp_, "best_precision": best_f}}
            entry["labels"] = {lb: {**v, "dataset": m["dataset"], "n": v_n} for lb, v in entry["labels"].items() for v_n in [v["n"] if "n" in v else entry["n"]]}
            if g in tgt:                                              # another dataset also measured the same group — per label, the one with more positives (stronger evidence)
                old = tgt[g]
                for lb, v in entry["labels"].items():
                    if lb not in old["labels"] or v["positives"] > old["labels"][lb]["positives"]:
                        old["labels"][lb] = v
                old["dataset"] = "+".join(sorted(set(old["dataset"].split("+")) | {m["dataset"]}))
                continue
            tgt[g] = entry
    TABLE.parent.mkdir(parents=True, exist_ok=True)
    TABLE.write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for t, gs in table["targets"].items():
        for g, e in gs.items():
            print(f"{t}/{g} ({e['dataset']} n={e['n']}): " + "; ".join(
                i18n.t("calib_attributes.build_table.label_line", label=str(lb), positives=str(v['positives']), true_state=str(v['true']['state']),
                       true_min=str(v['true']['min_prob']), true_precision=str(v['true']['precision']), false_state=str(v['false']['state']),
                       false_min=str(v['false']['min_prob']), false_precision=str(v['false']['precision']))
                for lb, v in e["labels"].items()))
    print(f"→ {TABLE}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export")
    ap.add_argument("--dataset", choices=["pa100k", "cuhk", "cars", "pa100k_hat", "cuhk_wear"], default="pa100k")
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--samples")
    ap.add_argument("--out")
    ap.add_argument("--table", nargs="+")
    a = ap.parse_args()
    if a.export:
        return export_samples(a.dataset, a.n, a.seed, Path(a.export))
    if a.samples:
        return measure(Path(a.samples), Path(a.out) if a.out else None)
    if a.table:
        return build_table(a.table)
    ap.error("give one of --export / --samples / --table")


if __name__ == "__main__":
    main()
