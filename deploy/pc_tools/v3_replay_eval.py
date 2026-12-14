"""
v3_replay_eval.py — frame-level relation report replay evaluation

  python3 v3_replay_eval.py --session-dir …/sessions/<sid> --candidate …/derived/g5/candidate_clip.json [--policy geo_priority|model_only] [--valid-s 5] [--tol-s 1.0] [--out report.json]
  python3 v3_replay_eval.py --session-dir … --candidate …/candidate_geometry.json      # geometry baseline only (checks that the original reports are reproduced)

What it does
  1. Replays trace.jsonl in time order and rebuilds the near reports with the same rules as live (relations.py geometry·recent-match window·cooldown·once per pair) (trace_replay.replay).
     First checks that the geometry-only replay equals the original events (the same comparison as the report reproduction check).
  2. Applies the candidate (CLIP sentences / cosine head) to **all person crops** of the session (crops.jsonl + emb) to build per-track verdict time series,
     and at frame f uses only the last verdict within valid_s seconds before f (no future crops·no majority over the whole person). If abstain or no verdict, falls back.
     Combine policy: geo_priority = if geometry says 'riding', it stays excluded as-is, and the model can only add exclusions · model_only = the model verdict if there is one, otherwise geometry.
  3. Matches the replayed reports one-to-one to the review labels·relation ground truth (pairs) by time·track·vehicle and aggregates.
     rider near false positives = number of reports falling in labeled rider spans (per minute of video) · ground-truth near pedestrian recall = share of truth-near pedestrian pairs with a matched report ·
     other reports (not_near pedestrians·unknown·not a person·unlabeled) are counted separately.
Output: JSON (geometry baseline and candidate side by side) + a table. The time spans of the review pairs use the values in the labels/pairs files as-is.
"""
import argparse
import bisect
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "jetson_active"))
import trace_replay  # noqa: E402
from v3_score import VARIANTS, decide, probs_from_W  # noqa: E402
from tasks import i18n  # noqa: E402  (standard-library-only module — a CLI tool and a train_job subprocess: it speaks the source language)


def _read_jsonl(p: Path) -> list:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def crop_decisions(sd: Path, cand: dict, cache: Path | None) -> dict:
    """track → [(seq, riding True/False/None, p_riding)] — applies the candidate to all person crops of the session (cacheable).
    p is kept even when abstaining — because the model_confident combination must look at the confidence."""
    if cache and cache.exists():
        z = json.loads(cache.read_text(encoding="utf-8"))
        if z.get("candidate_id") == cand["candidate_id"] and z.get("v") == 2:
            return {int(k): [tuple(x) for x in v] for k, v in z["tracks"].items()}
    recs = [r for r in _read_jsonl(sd / "crops.jsonl") if r.get("type", "person") == "person" and r.get("emb")]
    vi = VARIANTS.index(cand["variant"])
    if cand["kind"] == "clip":
        W = np.asarray(cand["text_emb"], np.float32)
    else:
        hp = Path(cand["inputs"]["derived"]) / cand["head_file"]; W = np.load(str(hp))["riding_emb"].astype(np.float32)
    E, keys = [], []
    for r in recs:
        p = sd / r["emb"]
        if not p.exists():
            continue
        z = np.load(str(p)); e = z["emb"].astype(np.float32)
        if e.shape != (3, 512):
            continue
        E.append(e[vi]); keys.append((r["track"], r["processed_seq"]))
    E = np.stack(E) if E else np.zeros((0, 512), np.float32)
    if len(E):
        P = probs_from_W(W, E); k, ab = decide(P, (E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-8)) @ W.T, cand["tau"], cand["delta"])
    else:
        P, k, ab = np.zeros((0, 2), np.float32), np.zeros(0, int), np.zeros(0, bool)
    by = defaultdict(list)
    for (t, s), kk, a_, pr in zip(keys, k, ab, P):
        by[t].append((int(s), None if a_ else bool(kk == 0), round(float(pr[0]), 4)))
    for t in by:
        by[t].sort()
    if cache:
        cache.write_text(json.dumps({"v": 2, "candidate_id": cand["candidate_id"], "session": sd.name, "n_crops": len(keys), "tracks": {str(t): v for t, v in by.items()}}), encoding="utf-8")
    return dict(by)


COMBINE_POLICIES = ("geo_priority", "model_only", "model_confident")


def make_override(decs: dict, valid_frames: int, policy: str, confident: float = 0.9):
    """Combine policy — geo_priority: geometry comes first and the model only adds 'riding' (exclusion).
    model_only: the model verdict if there is one, otherwise geometry.
    model_confident: overturns geometry only when the model is confident (p≥confident or p≤1−confident); if ambiguous, geometry."""
    if policy not in COMBINE_POLICIES:
        raise SystemExit(i18n.t("v3_replay_eval.make_override.unknown_policy", policy=str(policy), allowed=', '.join(COMBINE_POLICIES)))
    seqs = {t: [d[0] for d in v] for t, v in decs.items()}
    def riding(f: int, track: int, geo: bool) -> bool:
        model, pr = None, None
        ss = seqs.get(track)
        if ss:
            i = bisect.bisect_right(ss, f) - 1
            if i >= 0 and f - ss[i] <= valid_frames:
                d = decs[track][i]
                model = d[1]                                # True/False/None(abstain)
                pr = d[2] if len(d) > 2 else None           # p(riding)
        if policy == "geo_priority":
            return geo or (model is True)
        if policy == "model_only":
            return model if model is not None else geo
        if model is None or pr is None:                     # model_confident
            return geo
        return model if (pr >= confident or pr <= 1.0 - confident) else geo
    return riding


def _basis(P: dict) -> str:
    return "span" if P.get("span_pts") else ("evidence" if P.get("evidence_pts") else "person_range")


# time-boundary matching tiers — lower means stronger evidence.
# 0 exact seq containment · 1 exact PTS containment · 2 within tolerance (tol). tol is only a timestamp error margin,
# not a way to extend the duration of relations·labels, so it is used only when no exact span is found.
TIER_NAMES = ("exact_seq", "exact_pts", "tolerance")


def _label_tier(L: dict, pts: float, seq, tol: float):
    if seq is not None and L.get("start_seq") is not None and L.get("end_seq") is not None and L["start_seq"] <= seq <= L["end_seq"]:
        return 0
    if L["start_pts"] <= pts <= L["end_pts"]:
        return 1
    if L["start_pts"] - tol <= pts <= L["end_pts"] + tol:
        return 2
    return None


def _pair_tier(P: dict, pts: float, tol: float):
    """Keeps the pair's time basis (span > evidence > person range), but within each basis checks exact containment before tolerance.
    span is the duration the reviewer actually observed, so it is **not extended by tolerance** — outside it, that pair does not match this time."""
    if P.get("span_pts"):
        a, b = P["span_pts"]
        return 0 if a <= pts <= b else None
    if P.get("evidence_pts"):  # a single checked photo time — inherently a ±tol basis, so there is no exact containment
        return 1 if any(abs(pts - t) <= tol for t in P["evidence_pts"]) else None
    if P.get("start_pts") is None:
        return 3
    return 3 if P["start_pts"] <= pts <= P["end_pts"] else (4 if P["start_pts"] - tol <= pts <= P["end_pts"] + tol else None)


def _pick_pair(pairs_pv: list, pts: float, tol: float):
    """The single strongest-evidence pair among pairs of the same person·vehicle. Ties are fixed by episode_id order."""
    cand = [(t, P) for P in pairs_pv if (t := _pair_tier(P, pts, tol)) is not None]
    if not cand:
        return None
    best = min(t for t, _ in cand)
    return sorted((P for t, P in cand if t == best), key=lambda P: P["episode_id"])[0]


def match(events: list, labels: list, pairs: list, tol: float) -> dict:
    """Aggregates the matching of replayed reports ↔ review labels/pairs. Near recall is counted separately per pair time basis (span/evidence/person_range).

    Label selection looks only at the strongest tier, in the order exact seq containment → exact PTS containment → tolerance.
    If several labels remain in the same tier and their verdicts split, it is counted toward neither and disclosed as ambiguous_label."""
    good = lambda L: L.get("review_status") == "ok" and not ({"identity_mixed", "multi_person"} & set(L.get("sub_tags") or []))
    labs = [L for L in labels if L.get("start_pts") is not None and L.get("end_pts") is not None]
    def person_of(p, pts, seq):
        """Returns only the labels of the strongest tier → (tier, [labels…])."""
        hits = [(t, L) for L in labs if p in (L.get("tracker_ids") or []) and (t := _label_tier(L, pts, seq, tol)) is not None]
        if not hits:
            return None, []
        best = min(t for t, _ in hits)
        return best, [L for t, L in hits if t == best]
    cat = Counter(); per_event = []; tier_n = Counter(); outside_span = []
    pair_hits = defaultdict(list)
    lab_by = {L["annotation_segment_id"]: L for L in labels}
    for e in events:
        pts = e.get("pts"); seq = e.get("processed_seq")
        tier, hits = person_of(e["p"], pts, seq) if pts is not None else (None, [])
        if not hits:
            cat["unlabeled_person"] += 1; per_event.append({**e, "category": "unlabeled_person"}); continue
        tier_n[TIER_NAMES[tier]] += 1
        pairs_of = lambda h: [P for P in pairs if P["person_segment_id"] == h["annotation_segment_id"] and P["vehicle_track"] == e["v"]]
        if len(hits) > 1 and len({h["label"] for h in hits}) > 1:  # verdicts split within the same tier — counted toward neither
            cat["ambiguous_label"] += 1
            per_event.append({**e, "category": "ambiguous_label", "match_tier": TIER_NAMES[tier],
                              "candidates": [{"person": h["annotation_segment_id"], "label": h["label"]} for h in hits]})
            continue
        # if there is a pair matching that report's vehicle, prefer that person (only within the same tier)
        L = next((h for h in hits if pairs_of(h)), sorted(hits, key=lambda h: h["annotation_segment_id"])[0])
        pv = pairs_of(L)
        P = _pick_pair(pv, pts, tol)
        # when a ground-truth pair exists but the time is outside its observed span — counted separately from truly having no ground truth,
        # so the effect of the contract not to extend span by tol is not buried out of sight.
        outside = None
        if P is None and pv:
            gaps = [(min(abs(pts - a), abs(pts - b)), Q) for Q in pv if (sp := Q.get("span_pts")) for a, b in [sp]]
            if gaps:
                g, Q = min(gaps, key=lambda x: x[0])
                outside = {"pair": Q["episode_id"], "truth": Q["truth"], "span_pts": Q["span_pts"], "gap_s": round(g, 3)}
        if L["label"] == "rider":
            c = "rider_near_fp" if good(L) else "rider_tagged"
        elif L["label"] == "not_riding":
            if not good(L): c = "pedestrian_tagged"
            elif P is None: c = "pedestrian_pair_outside_span" if outside else "pedestrian_pair_unlabeled"
            else: c = {"near": "pedestrian_near_tp", "not_near": "pedestrian_near_fp", "unknown": "pedestrian_near_unknown"}[P["truth"]]
        else:
            c = f"person_{L['label']}"
        cat[c] += 1
        per_event.append({**e, "category": c, "person": L["annotation_segment_id"], "pair": P["episode_id"] if P else None,
                          "match_tier": TIER_NAMES[tier], **({"outside_span": outside} if outside else {})})
        if outside:
            outside_span.append({"person": L["annotation_segment_id"], "pts": pts, **outside})
        if P: pair_hits[P["episode_id"]].append(e["processed_seq"])
    ped_near = [P for P in pairs if P["truth"] == "near" and (lab_by.get(P["person_segment_id"]) or {}).get("label") == "not_riding" and good(lab_by[P["person_segment_id"]])]
    rider_labs = [L for L in labs if L["label"] == "rider" and good(L)]
    rider_minutes = sum(L["end_pts"] - L["start_pts"] for L in rider_labs) / 60.0
    by_basis = {}
    for b in ("span", "evidence", "person_range"):
        ps = [P for P in ped_near if _basis(P) == b]
        by_basis[b] = {"episodes": len(ps), "hit": sum(1 for P in ps if pair_hits.get(P["episode_id"]))}
    return {"events": len(events), "by_category": dict(cat), "rider_near_fp": cat["rider_near_fp"], "rider_labeled_persons": len(rider_labs), "rider_labeled_minutes": round(rider_minutes, 2),
            "rider_near_fp_per_rider_minute": round(cat["rider_near_fp"] / rider_minutes, 3) if rider_minutes else None,
            "pedestrian_near_episodes": len(ped_near), "pedestrian_near_hit": sum(1 for P in ped_near if pair_hits.get(P["episode_id"])),
            "pedestrian_near_recall": round(sum(1 for P in ped_near if pair_hits.get(P["episode_id"])) / max(len(ped_near), 1), 3),
            "pedestrian_near_by_time_basis": by_basis, "pedestrian_near_fp": cat["pedestrian_near_fp"],
            "match_tiers": dict(tier_n), "ambiguous_label": cat["ambiguous_label"],
            # a ground-truth pair exists but the report time is outside the observed span, so it was not counted as a hit — not added to the recall numerator, but not hidden either
            "near_outside_span": {"count": len(outside_span), "near_truth": sum(1 for x in outside_span if x["truth"] == "near"),
                                  "max_gap_s": round(max((x["gap_s"] for x in outside_span), default=0.0), 3), "items": outside_span},
            "per_event": per_event}


def self_test():
    """Time-boundary matching regression. Zero device·model calls."""
    def lab(sid, a, b, sa, sb, label, tracks=(7,)):
        return {"annotation_segment_id": sid, "tracker_ids": list(tracks), "start_pts": a, "end_pts": b,
                "start_seq": sa, "end_seq": sb, "label": label, "sub_tags": [], "review_status": "ok"}
    # the real shape of one track split in time into rider → unknown → not_riding (t7652)
    split = [lab("A", 747.72, 752.06, 18077, 18168, "rider"), lab("B", 752.16, 753.19, 18169, 18197, "unknown"),
             lab("C", 753.26, 762.72, 18198, 18429, "not_riding")]
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    # ① within tolerance it touches all three spans, but exact seq containment wins
    r = match([{"p": 7, "v": 0, "pts": 753.0, "processed_seq": 18192}], split, [], 1.0)
    chk("exact_seq first", (r["per_event"][0]["person"], r["per_event"][0]["match_tier"]), ("B", "exact_seq"))
    # ② a label without seq falls back to exact PTS containment
    nos = [{**L, "start_seq": None, "end_seq": None} for L in split]
    r = match([{"p": 7, "v": 0, "pts": 753.0, "processed_seq": 18192}], nos, [], 1.0)
    chk("exact_pts second", (r["per_event"][0]["person"], r["per_event"][0]["match_tier"]), ("B", "exact_pts"))
    # ③ only when it falls exactly into no span, tolerance
    r = match([{"p": 7, "v": 0, "pts": 752.11, "processed_seq": 99999}], nos, [], 1.0)
    chk("tolerance last", r["per_event"][0]["match_tier"], "tolerance")
    # ④ two labels with split verdicts in the same tier are counted toward neither
    dup = [lab("A", 10.0, 20.0, 100, 200, "rider"), lab("D", 10.0, 20.0, 100, 200, "not_riding", tracks=(7, 8))]
    r = match([{"p": 7, "v": 0, "pts": 15.0, "processed_seq": 150}], dup, [], 1.0)
    chk("ambiguous_label", (r["per_event"][0]["category"], r["rider_near_fp"]), ("ambiguous_label", 0))
    # ⑤ pairs go span exact containment > evidence > person range, and within the same basis exact containment comes before tolerance
    pv = [{"episode_id": "e_wide", "person_segment_id": "C", "vehicle_track": 0, "truth": "not_near", "start_pts": 753.26, "end_pts": 762.72},
          {"episode_id": "e_span", "person_segment_id": "C", "vehicle_track": 0, "truth": "near", "span_pts": [755.0, 756.0], "start_pts": 753.26, "end_pts": 762.72}]
    r = match([{"p": 7, "v": 0, "pts": 755.5, "processed_seq": 18300}], split, pv, 1.0)
    chk("pair span first", (r["per_event"][0]["pair"], r["per_event"][0]["category"]), ("e_span", "pedestrian_near_tp"))
    # ⑥ outside span, the wider basis — tolerance does not extend span
    r = match([{"p": 7, "v": 0, "pts": 760.0, "processed_seq": 18400}], split, pv, 1.0)
    chk("outside the span = the wide criterion", r["per_event"][0]["pair"], "e_wide")
    # ⑦ just outside span (within ±tol) does not leak into span either
    r = match([{"p": 7, "v": 0, "pts": 756.5, "processed_seq": 18310}], split, pv, 1.0)
    chk("span+tol is not span", (r["per_event"][0]["pair"], r["per_event"][0]["category"]), ("e_wide", "pedestrian_near_fp"))
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true", help="run only the time-boundary matching regression (no input needed)")
    if "--self-test" in sys.argv: return self_test()
    ap.add_argument("--session-dir", required=True); ap.add_argument("--candidate", required=True)
    ap.add_argument("--labels-dir", default=None, help="default: <session-dir>/../../labels and pairs")
    ap.add_argument("--policy", choices=list(COMBINE_POLICIES), default=None, help="combine policy. default: the candidate file's combine_policy")
    ap.add_argument("--confident", type=float, default=0.9, help="with model_confident, the confidence needed to overturn geometry (p≥this value or p≤1−this value)")
    ap.add_argument("--tau", type=float, default=None, help="override the candidate's abstain threshold τ (for τ sensitivity comparison)")
    ap.add_argument("--valid-s", type=float, default=None, help="how long a verdict stays valid (seconds) — default: the candidate file's valid_s")
    ap.add_argument("--tol-s", type=float, default=1.0); ap.add_argument("--out", default=None); ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--report-policy", default=None, metavar="JSON", help="replay with a different report priority policy — geometry and candidate both use this policy. default: the session's policy (discovery order if none)")
    a = ap.parse_args()
    sd = Path(a.session_dir).expanduser(); ds = sd.parent.parent
    cand = json.loads(Path(a.candidate).expanduser().read_text(encoding="utf-8"))
    policy = a.policy or cand.get("combine_policy", "geo_priority")
    if a.tau is not None:  # for τ sensitivity comparison — it does not change the pinned candidate; it applies only to this replay and is stated in the report
        cand = {**cand, "tau": a.tau, "candidate_id": f"{cand['candidate_id']}__tau{a.tau}"}
    valid_s = a.valid_s if a.valid_s is not None else cand.get("valid_s", 5.0)
    labels = _read_jsonl((Path(a.labels_dir) if a.labels_dir else ds / "labels") / f"{sd.name}.jsonl")
    pairs = _read_jsonl((Path(a.labels_dir).parent / "pairs" if a.labels_dir else ds / "pairs") / f"{sd.name}.jsonl")
    sess, lines = trace_replay.load(sd)
    pts = [l.get("pts") for l in lines if l.get("pts") is not None]; fps = len(lines) / max(pts[-1] - pts[0], 1e-6) if len(pts) > 1 else 15.0
    minutes = (pts[-1] - pts[0]) / 60.0 if len(pts) > 1 else 0.0
    # ① geometry baseline: check that the original reports are reproduced
    rp = json.loads(a.report_policy) if a.report_policy else None
    geo = trace_replay.replay(sess, lines, policy=rp)
    # sessions collected with the auxiliary group on already have model verdicts mixed into the original reports →
    # comparing a pure geometry replay with the original naturally diverges. Report reproduction is checked with the recorded model verdicts.
    aux_on = bool(((sess.get("params") or {}).get("aux_groups") or {}).get("riding"))
    cmp_ = trace_replay.compare(lines, (trace_replay.replay(sess, lines, policy=rp, use_trace_model=True) if aux_on else geo)["events"], 1)
    out = {"session": sd.name, "frames": len(lines), "fps": round(fps, 2), "minutes": round(minutes, 2), "candidate_id": cand["candidate_id"], "policy": policy, "valid_s": valid_s, "tol_s": a.tol_s,
           "combine": {"policy": policy, "confident": a.confident if policy == "model_confident" else None,
                       "tau_override": a.tau, "simulation": bool(a.tau is not None or a.policy)},
           "report_policy": rp or (sess.get("params") or {}).get("report_policy") or i18n.t("v3_replay_eval.main.legacy_policy"),
           "labels": len(labels), "pairs": len(pairs), "reproduces_original": {"basis": "trace_model" if aux_on else "geometry", "orig": cmp_["orig"], "replayed": cmp_["replayed"], "matched": cmp_["matched"], "pass": cmp_["pass"], "trace_gaps": geo["gaps"]},
           "geometry": match(geo["events"], labels, pairs, a.tol_s)}
    # ② replay with the candidate injected
    if cand["kind"] != "geometry":
        cache = None if a.no_cache else Path(cand["inputs"]["derived"]) / f"replay_cache_{sd.name}_{cand['candidate_id']}.json"
        t0 = time.time(); decs = crop_decisions(sd, cand, cache); n_dec = sum(len(v) for v in decs.values())
        ov = make_override(decs, int(round(valid_s * fps)), policy, a.confident)
        rep = trace_replay.replay(sess, lines, riding_override=ov, policy=rp)
        out["candidate"] = {**match(rep["events"], labels, pairs, a.tol_s), "crop_decisions": n_dec, "tracks_with_decisions": len(decs),
                            "abstain_crops": sum(1 for v in decs.values() for d in v if d[1] is None), "decision_time_s": round(time.time() - t0, 1)}
    outp = Path(a.out) if a.out else Path(cand["inputs"]["derived"]) / f"replay_{sd.name}_{cand['candidate_id']}_{policy}{'_c%g' % a.confident if policy == 'model_confident' else ''}{'_rp' if rp else ''}.json"
    outp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    g = out["geometry"]; print(i18n.t("v3_replay_eval.main.reproduction", session=str(sd.name),
                                      basis=i18n.Msg("v3_replay_eval.main.basis_trace_model") if aux_on else i18n.Msg("v3_replay_eval.main.basis_geometry"),
                                      matched=str(cmp_['matched']), orig=str(cmp_['orig']), passed=str(cmp_['pass']), minutes=f"{minutes:.1f}",
                                      labels=len(labels), pairs=len(pairs)))
    def line(name, m):
        bb = m["pedestrian_near_by_time_basis"]
        print(i18n.t("v3_replay_eval.main.metrics_line", name=f"{name:14s}", events=f"{m['events']:3d}", rider_fp=f"{m['rider_near_fp']:3d}",
                     per_min=str(m['rider_near_fp_per_rider_minute']), hit=str(m['pedestrian_near_hit']), episodes=str(m['pedestrian_near_episodes']),
                     recall=str(m['pedestrian_near_recall']), span_hit=str(bb['span']['hit']), span_eps=str(bb['span']['episodes']),
                     ev_hit=str(bb['evidence']['hit']), ev_eps=str(bb['evidence']['episodes']),
                     range_hit=str(bb['person_range']['hit']), range_eps=str(bb['person_range']['episodes']),
                     not_near=str(m['pedestrian_near_fp']), categories=str(m['by_category'])))
    line("geometry", g)
    if "candidate" in out:
        line(cand["candidate_id"][:14], out["candidate"])
    print("→", outp)


if __name__ == "__main__":
    main()
