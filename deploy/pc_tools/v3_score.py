"""
v3_score.py — candidate scoring (fixed-candidate protocol)

  selection (validation search):  python3 v3_score.py --derived …/derived/g5
      → report_validation.json, candidate_geometry.json · candidate_clip.json · candidate_head.json (fixed-candidate artifacts, approved_by=null), riding_head.npz
  approval record:                python3 v3_score.py --approve candidate_clip.json --approved-by "<approver> <date>"
  one-time test scoring:          python3 v3_score.py --derived …/derived/g5 --score-test --candidate candidate_clip.json
      → checks the candidate file's input hashes (rows/emb/episodes/split_plan) · scorer version · test source list · approval status, and applies only that candidate to test, with no search · retraining.
        Stops if report_test_<candidate_id>.json already exists (no overwriting).

Methods compared: ① geometric `_riding` (baseline) ② CLIP sentences (prompt sets × context crops × τ·δ) ③ cosine head (trained on train; candidates · τ·δ from validation).
Per-person aggregation: weighted average of crop verdicts → person label. abstain (τ·δ) is not dropped from the denominator but reported as coverage.
The relation numbers (relation_metrics) are a **proxy metric applying person classification to the reviewed pairs**. The actual report replay is done with v3_replay_eval.py.
- After selecting on validation, test is scored once, only with --score-test. Candidates are not changed after looking at test results.
"""
import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tasks import i18n  # noqa: E402  (standard-library-only module — a CLI tool and a train_job subprocess: it speaks the source language)

PROMPT_SETS = {
    "ps1": {"riding": ["a person riding a motorcycle or scooter"], "not_riding": ["a person walking or standing"]},
    "ps2": {"riding": ["a photo of a person riding a motorbike", "a rider on a scooter"], "not_riding": ["a photo of a pedestrian walking on the street", "a person standing on the sidewalk"]},
    "ps3": {"riding": ["a surveillance photo of a person sitting on a motorcycle", "a surveillance photo of a motorcyclist"], "not_riding": ["a surveillance photo of a pedestrian", "a surveillance photo of a person on foot"]},
}
SCALE = 100.0
MODEL_ID = "flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K"
VARIANTS = ["c0.2_0.3", "c0.3_0.5", "c0.5_0.8"]
INPUT_FILES = ("rows.jsonl", "emb.npz", "episodes.jsonl", "split_plan.json")


def _sha(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else None


def scorer_version() -> str:
    return _sha(Path(__file__))


def text_embeds(prompts_by_class: dict) -> np.ndarray:
    """Mean prompt embedding per class [2,512] (normalized) — the same format as the runner's text_emb"""
    import torch
    from transformers import AutoModel, AutoProcessor
    model = AutoModel.from_pretrained(MODEL_ID); proc = AutoProcessor.from_pretrained(MODEL_ID); model.eval()
    out = []
    with torch.no_grad():
        for cls in ("riding", "not_riding"):
            t = proc(text=prompts_by_class[cls], return_tensors="pt", padding=True)
            f = model.get_text_features(**t); f = f[0] if isinstance(f, (tuple, list)) else getattr(f, "pooler_output", f)
            e = torch.nn.functional.normalize(torch.as_tensor(f).float(), dim=-1).mean(0); e = e / e.norm()
            out.append(e.float().cpu().numpy().astype(np.float32))
    return np.stack(out)


def probs_from_W(W: np.ndarray, E: np.ndarray) -> np.ndarray:
    """Same as the runner's _score: softmax(100 · W_norm @ e_norm)"""
    Wn = W / np.maximum(np.linalg.norm(W, axis=1, keepdims=True), 1e-8); En = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-8)
    logits = SCALE * (En @ Wn.T); logits -= logits.max(1, keepdims=True); p = np.exp(logits); return p / p.sum(1, keepdims=True)


def train_cosine_head(E: np.ndarray, y: np.ndarray, w: np.ndarray, epochs: int = 300, lr: float = 0.05) -> np.ndarray:
    """Cosine head: W[2,512] with row normalization · no bias · fixed scale 100, weighted cross-entropy (gradient descent in numpy). Class-balanced weights."""
    rng = np.random.default_rng(0)
    W = rng.normal(0, 0.01, (2, E.shape[1])).astype(np.float32)
    for c in (0, 1):
        m = y == c
        if m.any():
            W[c] += E[m].mean(0)                            # initialized with the class prototypes
    En = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-8)
    cw = np.array([w[y == c].sum() for c in (0, 1)]); cw = cw.sum() / (2 * np.maximum(cw, 1e-8))
    ww = w * cw[y]; ww /= ww.sum()
    for _ in range(epochs):
        Wn = W / np.maximum(np.linalg.norm(W, axis=1, keepdims=True), 1e-8)
        logits = SCALE * (En @ Wn.T); logits -= logits.max(1, keepdims=True); p = np.exp(logits); p /= p.sum(1, keepdims=True)
        g = p.copy(); g[np.arange(len(y)), y] -= 1.0; g *= ww[:, None]
        dWn = SCALE * (g.T @ En)                            # [2,512]
        nrm = np.maximum(np.linalg.norm(W, axis=1, keepdims=True), 1e-8)
        dW = (dWn - (dWn * Wn).sum(1, keepdims=True) * Wn) / nrm
        W -= lr * dW
    return W / np.maximum(np.linalg.norm(W, axis=1, keepdims=True), 1e-8)


def decide(p: np.ndarray, sims: np.ndarray, tau: float, delta: float):
    """Per-row verdict: label (0=riding, 1=not_riding) or abstain — winner minus runner-up margin"""
    k = p.argmax(1); top = p.max(1); margin = np.abs(sims[:, 0] - sims[:, 1])
    abst = (top < tau) | (margin < delta)
    return k, abst


def apply_candidate(cand: dict, E3: np.ndarray, W: np.ndarray | None = None):
    """Applies a fixed candidate to embeddings [N,3,512] → (k, abstain). For the geometry candidate the caller uses geometry_rows."""
    vi = VARIANTS.index(cand["variant"]); Es = E3[:, vi, :]
    W = np.asarray(cand["text_emb"], np.float32) if cand["kind"] == "clip" else W
    return decide(probs_from_W(W, Es), (Es / np.maximum(np.linalg.norm(Es, axis=1, keepdims=True), 1e-8)) @ W.T, cand["tau"], cand["delta"])


def person_metrics(rows, k, abst, name):
    """Per-person aggregation: (weighted) average of crop verdicts → person label. abstain when a majority of crops abstain."""
    by = defaultdict(list)
    for i, r in enumerate(rows):
        by[r["person_id"]].append((k[i], abst[i], r["weight"], r["label"]))
    cm = Counter(); n_abst = 0; tot = 0
    for pid, items in by.items():
        truth = items[0][3]; tot += 1
        wa = sum(w for _, a_, w, _ in items if a_); wt = sum(w for _, _, w, _ in items)
        if wa > 0.5 * wt:
            n_abst += 1; cm[(truth, "abstain")] += 1; continue
        wr = sum(w for kk, a_, w, _ in items if not a_ and kk == 0); wn = sum(w for kk, a_, w, _ in items if not a_ and kk == 1)
        pred = "rider" if wr >= wn else "not_riding"; cm[(truth, pred)] += 1
    tp = cm[("rider", "rider")]; fp = cm[("not_riding", "rider")]; fn = cm[("rider", "not_riding")] + cm[("rider", "abstain")]
    tn = cm[("not_riding", "not_riding")]; fn_n = cm[("not_riding", "rider")] + cm[("not_riding", "abstain")]
    return {"method": name, "persons": tot, "coverage": round(1 - n_abst / max(tot, 1), 3), "abstain": n_abst,
            "rider_precision": round(tp / max(tp + fp, 1), 3), "rider_recall": round(tp / max(tp + fn, 1), 3),
            "not_riding_recall": round(tn / max(tn + fn_n, 1), 3), "accuracy_covered": round((tp + tn) / max(tot - n_abst, 1), 3),
            "confusion": {f"{t}->{p}": v for (t, p), v in sorted(cm.items())}}


def geometry_rows(rows):
    k = np.array([0 if r["geo_riding"] else 1 for r in rows]); return k, np.zeros(len(rows), bool)


def relation_metrics(episodes, rows, method_person_pred: dict, name: str):
    """**Proxy metric** (for the replay evaluation): applies person classification to the reviewed episodes — a person classified as 'not riding' counts as a near report. Not an actual report replay.
    rider near false positives = share of 'report' among episodes with person_label rider · pedestrian near recall = share of 'report' among episodes with truth near & person not_riding"""
    rider_ep = [e for e in episodes if e["person_label"] == "rider"]
    ped_near = [e for e in episodes if e["person_label"] == "not_riding" and e["truth"] == "near"]
    def reported(e):
        pred = method_person_pred.get(e["person_id"]); return pred == "not_riding"
    rfp = sum(1 for e in rider_ep if reported(e)); pr = sum(1 for e in ped_near if reported(e))
    return {"method": name, "proxy": True, "rider_episodes": len(rider_ep), "rider_near_fp": rfp, "rider_near_fp_rate": round(rfp / max(len(rider_ep), 1), 3),
            "pedestrian_near_episodes": len(ped_near), "pedestrian_near_reported": pr, "pedestrian_near_recall": round(pr / max(len(ped_near), 1), 3)}


def person_pred_map(rows, k, abst, fallback_geo=True):
    by = defaultdict(list)
    for i, r in enumerate(rows):
        by[r["person_id"]].append((k[i], abst[i], r["weight"], r["geo_riding"]))
    out = {}
    for pid, items in by.items():
        wa = sum(w for _, a_, w, _ in items if a_); wt = sum(w for _, _, w, _ in items)
        if wa > 0.5 * wt:
            if fallback_geo:
                g = sum(w for _, _, w, gr in items if gr); out[pid] = "rider" if g >= 0.5 * wt else "not_riding"
            continue
        wr = sum(w for kk, a_, w, _ in items if not a_ and kk == 0); wn = sum(w for kk, a_, w, _ in items if not a_ and kk == 1)
        out[pid] = "rider" if wr >= wn else "not_riding"
    return out


def load_derived(d: Path):
    rows = [json.loads(l) for l in (d / "rows.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    E = np.load(str(d / "emb.npz"))["emb"]
    episodes = [json.loads(l) for l in (d / "episodes.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    plan = json.loads((d / "split_plan.json").read_text(encoding="utf-8")) if (d / "split_plan.json").exists() else {}
    summ = json.loads((d / "summary.json").read_text(encoding="utf-8")) if (d / "summary.json").exists() else {}
    return rows, E, episodes, plan, summ


def input_hashes(d: Path) -> dict:
    return {f: _sha(d / f) for f in INPUT_FILES}


def make_candidate(kind: str, d: Path, plan: dict, summ: dict, sel: dict | None, extra: dict) -> dict:
    """Fixed-candidate artifact: candidate kind · prompts/text vectors · variant · τ/δ · combination policy · head weight reference · encoder · input hashes · scorer version · test source list."""
    if kind == "geometry": cid = "geometry"
    elif kind == "clip": cid = f"clip_{sel['prompt_set']}_{sel['variant']}_t{sel['tau']}_d{sel['delta']}"
    else: cid = f"head_{sel['variant']}_t{sel['tau']}_d{sel['delta']}"
    return {"candidate_id": cid, "kind": kind, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "selected_on": "validation",
            "variant": sel.get("variant") if sel else None, "tau": sel.get("tau") if sel else None, "delta": sel.get("delta") if sel else None,
            "combine_policy": "geo_priority", "valid_s": 5.0, "scale": SCALE, "encoder": (summ.get("encoder") or {}).get("expected"),
            "inputs": {"derived": str(d), **input_hashes(d), "test_sources": plan.get("test_sources"), "roles": plan.get("roles")},
            "scorer_version": scorer_version(), "selection_metrics": sel, "approved_by": None, **extra}


def select(d: Path, a):
    rows, E, episodes, plan, summ = load_derived(d)
    idx = {sp: [i for i, r in enumerate(rows) if r["split"] == sp] for sp in ("train", "validation", "test")}
    print({sp: len(v) for sp, v in idx.items()}, "| persons:", {sp: len({rows[i]["person_id"] for i in v}) for sp, v in idx.items()})
    report = {"derived": str(d), "scorer_version": scorer_version(), "inputs": input_hashes(d), "n_rows": {sp: len(v) for sp, v in idx.items()},
              "n_persons": {sp: len({rows[i]["person_id"] for i in v}) for sp, v in idx.items()},
              "episodes": {sp: sum(1 for e in episodes if e["split"] == sp) for sp in ("train", "validation", "test")}, "validation": {}}
    def subset(sp): return [rows[i] for i in idx[sp]], E[idx[sp]]
    vrows, vE = subset("validation")
    geo = person_metrics(vrows, *geometry_rows(vrows), "geometry(_riding)"); report["validation"]["geometry"] = geo
    text = {ps: text_embeds(PROMPT_SETS[ps]) for ps in PROMPT_SETS}
    taus = [float(x) for x in a.taus.split(",")]; deltas = [float(x) for x in a.deltas.split(",")]
    best_clip, clip_grid = None, []
    for ps, T in text.items():
        for vi, vn in enumerate(VARIANTS):
            Ev = vE[:, vi, :]; p = probs_from_W(T, Ev); sims = (Ev / np.linalg.norm(Ev, axis=1, keepdims=True)) @ T.T
            for tau in taus:
                for delta in deltas:
                    k, ab = decide(p, sims, tau, delta); m = person_metrics(vrows, k, ab, f"clip:{ps}:{vn}:τ{tau}:δ{delta}")
                    score = m["rider_recall"] * m["not_riding_recall"] * (0.5 + 0.5 * m["coverage"])      # product of the two recalls × coverage — a single score for selection
                    clip_grid.append({**m, "select_score": round(score, 4), "prompt_set": ps, "variant": vn, "tau": tau, "delta": delta})
                    if best_clip is None or score > best_clip["select_score"]:
                        best_clip = clip_grid[-1]
    if a.pin_clip:                                            # the CLIP setting the user specified becomes the fixed candidate (records that grid entry's validation numbers as is)
        ps_, vn_, tau_, delta_ = a.pin_clip.split(":"); pinned = next((c for c in clip_grid if c["prompt_set"] == ps_ and c["variant"] == vn_ and abs(c["tau"] - float(tau_)) < 1e-9 and abs(c["delta"] - float(delta_)) < 1e-9), None)
        if not pinned:
            raise SystemExit(i18n.t("v3_score.select.pin_not_in_grid", pin=str(a.pin_clip)))
        report["validation"]["clip_selected_by_score"] = best_clip; best_clip = {**pinned, "pinned_by_user": True}
    report["validation"]["clip_best"] = best_clip; report["validation"]["clip_grid_top"] = sorted(clip_grid, key=lambda x: -x["select_score"])[:8]
    trows, tE = subset("train"); best_head, heads = None, {}
    if trows:
        y = np.array([0 if r["label"] == "rider" else 1 for r in trows]); w = np.array([r["weight"] for r in trows])
        for vi, vn in enumerate(VARIANTS):
            W = train_cosine_head(tE[:, vi, :], y, w); heads[vn] = W
            Ev = vE[:, vi, :]; p = probs_from_W(W, Ev); sims = (Ev / np.linalg.norm(Ev, axis=1, keepdims=True)) @ W.T
            for tau in taus:
                for delta in deltas:
                    k, ab = decide(p, sims, tau, delta); m = person_metrics(vrows, k, ab, f"head:{vn}:τ{tau}:δ{delta}")
                    score = m["rider_recall"] * m["not_riding_recall"] * (0.5 + 0.5 * m["coverage"])
                    cand = {**m, "select_score": round(score, 4), "variant": vn, "tau": tau, "delta": delta}
                    if best_head is None or score > best_head["select_score"]:
                        best_head = cand
        report["validation"]["head_best"] = best_head
        report["train"] = {"rows": len(trows), "persons": len({r["person_id"] for r in trows}), "class_rows": dict(Counter(r["label"] for r in trows))}
    veps = [e for e in episodes if e["split"] == "validation" and e["person_id"] in {r["person_id"] for r in vrows}]
    rel = {"geometry": relation_metrics(veps, vrows, person_pred_map(vrows, *geometry_rows(vrows)), "geometry")}
    cands = {"geometry": make_candidate("geometry", d, plan, summ, None, {})}
    if best_clip:
        cc = {**best_clip}; T = text[best_clip["prompt_set"]]
        cands["clip"] = make_candidate("clip", d, plan, summ, cc, {"prompt_set": best_clip["prompt_set"], "prompts": PROMPT_SETS[best_clip["prompt_set"]], "text_model": MODEL_ID, "text_emb": T.tolist()})
        k, ab = apply_candidate(cands["clip"], vE); rel["clip_best"] = relation_metrics(veps, vrows, person_pred_map(vrows, k, ab), "clip_best")
    if best_head:
        W = heads[best_head["variant"]]; hp = d / "riding_head.npz"
        np.savez(str(hp), riding_emb=W.astype(np.float32), riding_labels=np.array(["riding", "not_riding"]),
                 meta=json.dumps({"variant": best_head["variant"], "tau": best_head["tau"], "delta": best_head["delta"], "scale": SCALE, "encoder": MODEL_ID, "trained_rows": len(trows)}))
        cands["head"] = make_candidate("head", d, plan, summ, best_head, {"head_file": hp.name, "head_sha": _sha(hp), "trained_rows": len(trows), "trained_persons": len({r["person_id"] for r in trows})})
        k, ab = apply_candidate(cands["head"], vE, W); rel["head_best"] = relation_metrics(veps, vrows, person_pred_map(vrows, k, ab), "head_best")
    report["validation"]["relations"] = rel
    for kind, c in cands.items():
        (d / f"candidate_{kind}.json").write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    outp = Path(a.out) if a.out else d / "report_validation.json"
    outp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("validation geometry:", geo); print("validation clip_best:", best_clip); print("validation head_best:", best_head); print("relations(proxy):", rel)
    print("→", outp, i18n.t("v3_score.select.outputs"), ", ".join(f"candidate_{k}.json" for k in cands), i18n.t("v3_score.select.approve_first"))


def score_test(d: Path, a):
    cand = json.loads(Path(a.candidate).expanduser().read_text(encoding="utf-8"))
    rows, E, episodes, plan, summ = load_derived(d)
    problems = []
    cur = input_hashes(d)
    for f in INPUT_FILES:
        if cand["inputs"].get(f) != cur.get(f):
            problems.append(i18n.t("v3_score.score_test.input_hash", file=str(f), cand=str(cand['inputs'].get(f)), cur=str(cur.get(f))))
    if cand.get("scorer_version") != scorer_version():
        problems.append(i18n.t("v3_score.score_test.scorer_version", cand=str(cand.get('scorer_version')), cur=str(scorer_version())))
    if cand["inputs"].get("test_sources") != plan.get("test_sources"):
        problems.append(i18n.t("v3_score.score_test.test_sources", cand=str(cand['inputs'].get('test_sources')), plan=str(plan.get('test_sources'))))
    if not cand.get("approved_by"):
        problems.append(i18n.t("v3_score.score_test.not_approved"))
    if cand.get("encoder") and (summ.get("encoder") or {}).get("expected") != cand["encoder"]:
        problems.append(i18n.t("v3_score.score_test.encoder"))
    outp = d / f"report_test_{cand['candidate_id']}.json"
    if outp.exists() and not a.out:
        problems.append(i18n.t("v3_score.score_test.exists", name=str(outp.name)))
    if problems:
        print(i18n.t("v3_score.score_test.stopped") + "\n  - ".join(problems)); sys.exit(2)
    srows = [r for r in rows if r["split"] == "test"]; sE = E[[i for i, r in enumerate(rows) if r["split"] == "test"]]
    teps = [e for e in episodes if e["split"] == "test" and e["person_id"] in {r["person_id"] for r in srows}]
    out_t = {"geometry": person_metrics(srows, *geometry_rows(srows), "geometry")}
    relt = {"geometry": relation_metrics(teps, srows, person_pred_map(srows, *geometry_rows(srows)), "geometry")}
    if cand["kind"] != "geometry":
        W = None
        if cand["kind"] == "head":
            hp = d / cand["head_file"]
            if _sha(hp) != cand.get("head_sha"):
                print(i18n.t("v3_score.score_test.head_hash")); sys.exit(2)
            W = np.load(str(hp))["riding_emb"].astype(np.float32)
        k, ab = apply_candidate(cand, sE, W)
        out_t[cand["candidate_id"]] = person_metrics(srows, k, ab, cand["candidate_id"]); relt[cand["candidate_id"]] = relation_metrics(teps, srows, person_pred_map(srows, k, ab), cand["candidate_id"])
    report = {"derived": str(d), "candidate": {k: v for k, v in cand.items() if k != "text_emb"}, "scorer_version": scorer_version(), "inputs": cur,
              "test_sources": plan.get("test_sources"), "n_persons": len({r["person_id"] for r in srows}), "n_rows": len(srows), "n_episodes": len(teps),
              "classification": out_t, "relations_proxy": relt, "scored_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "note": i18n.t("v3_score.score_test.note")}
    outp = Path(a.out) if a.out else outp
    outp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for k_, v in out_t.items(): print(i18n.t("v3_score.score_test.classification", key=str(k_), value=str(v)))
    for k_, v in relt.items(): print(i18n.t("v3_score.score_test.relations", key=str(k_), value=str(v)))
    print("→", outp)


def approve(path: str, who: str):
    p = Path(path).expanduser(); c = json.loads(p.read_text(encoding="utf-8"))
    if c.get("approved_by"):
        print(i18n.t("v3_score.approve.already"), c["approved_by"]); return
    c["approved_by"] = who; c["approved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    p.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8"); print(i18n.t("v3_score.approve.recorded"), p, "←", who)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--derived", default=str(Path.home() / "efantas_events" / "datasets" / "riding" / "v1" / "derived" / "g1"))
    ap.add_argument("--score-test", action="store_true"); ap.add_argument("--candidate", default=None); ap.add_argument("--out", default=None)
    ap.add_argument("--taus", default="0.5,0.6,0.7,0.8"); ap.add_argument("--deltas", default="0,0.01,0.02,0.03")
    ap.add_argument("--approve", default=None, help="record the approver in the candidate file (needs --approved-by)"); ap.add_argument("--approved-by", default=None)
    ap.add_argument("--pin-clip", default=None, metavar="PS:VARIANT:TAU:DELTA", help="pin a user-chosen CLIP setting as the candidate instead of the selection score (e.g. ps3:c0.5_0.8:0.5:0.0) — needs a decision record as evidence")
    a = ap.parse_args()
    if a.approve:
        if not a.approved_by:
            print(i18n.t("v3_score.main.approved_by_required")); sys.exit(2)
        approve(a.approve, a.approved_by); return
    d = Path(a.derived).expanduser()
    if a.score_test:
        if not a.candidate:
            print(i18n.t("v3_score.main.candidate_required")); sys.exit(2)
        score_test(d, a)
    else:
        select(d, a)


if __name__ == "__main__":
    main()
