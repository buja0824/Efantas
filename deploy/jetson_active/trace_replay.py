"""
trace_replay.py — **recomputes** relation reports from the trace.jsonl of a collection session and compares them with the original reports (events) — the report reproduction check.

  python3 trace_replay.py SESSION_DIR [--tol-frames 1] [--json OUT]

The replay uses only seen (track · bbox · class · last_matched) · rel.window · t_wall · session.params (cooldown · once per pair) from the trace, and treats events only as ground truth.
Geometry is computed with relations.py (the same code as live). Supported relations: inside / near (enter/exit need track disappearance history — marked unsupported).
Pass criteria: the same (person, vehicle, relation) pairs, order and count, with decision-time differences ≤ tol processed frames. Missing trace entries or broken references are failures.
"""
import argparse
import json
import sys
from pathlib import Path
import texts

sys.path.insert(0, str(Path(__file__).resolve().parent))
import relations  # noqa: E402


def load(session_dir: Path):
    sess = json.loads((session_dir / "session.json").read_text(encoding="utf-8"))
    lines = [json.loads(l) for l in (session_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    return sess, lines


def trace_model_override(sess: dict, fps: float):
    """Auxiliary-group live verification: reproduces the same combined verdict as live from the auxiliary verdicts recorded in the trace (riding_model/riding_at) and the aux settings of the session"""
    ag = ((sess.get("params") or {}).get("aux_groups") or {}).get("riding")
    if not ag:
        return None, None
    valid_frames = int(round(float(ag.get("valid_s", 5.0)) * fps)); policy = ag.get("policy", "geo_priority")
    def _valid(f, p):
        ra = p.get("riding_at", -1); return ra is not None and ra >= 0 and (f - ra) <= valid_frames
    def riding(f, p, geo):
        model = p.get("riding_model") if _valid(f, p) else None
        if policy == "model_only":
            return model if model is not None else geo
        return geo or (model is True)
    def margin(f, p):
        return float(1.0 - p["riding_p"]) if (_valid(f, p) and p.get("riding_p") is not None) else 1.0
    return riding, margin


def replay(sess: dict, lines: list, riding_override=None, policy=None, margin_fn=None, use_trace_model: bool = False) -> dict:
    """Given riding_override(frame_seq, person_track, geo_riding: bool) -> bool, the replay swaps in that 'riding' verdict
    (frame replay evaluation — injecting model verdicts). None means only the same geometric rule as live.
    policy: report priority policy (dict). None means session.params.report_policy, and if that is missing too, LEGACY (discovery order — compatibility with old sessions).
    margin_fn(frame_seq, person_track) -> 0~1 state_margin (1.0 if absent)."""
    rel = ((sess.get("query") or {}).get("relation") or {}).get("type")
    if policy is None:
        policy = (sess.get("params") or {}).get("report_policy")            # None is handled as LEGACY by rank_candidates
    tm_riding, tm_margin = (None, None)
    if use_trace_model:
        pts_ = [l.get("pts") for l in lines if l.get("pts") is not None]
        fps_ = len(lines) / max(pts_[-1] - pts_[0], 1e-6) if len(pts_) > 1 else 15.0
        tm_riding, tm_margin = trace_model_override(sess, fps_)
    if rel not in ("inside", "near"):
        return {"supported": False, "reason": texts.t("trace_replay.unsupported_relation", rel=f"{rel!r}")}
    _pr = sess.get("params") or {}
    # the same spacing as live (2026-09-26): new sessions use report_scope=track (once per pair · at least report_gap_s per channel), old sessions the channel cooldown
    cooldown = float(_pr.get("report_gap_s", 3.0)) if _pr.get("report_scope") == "track" else float(_pr.get("report_cooldown_s", 15.0))
    W = (sess.get("frame_size") or [0, 0])[0]
    reported, last_report_t = set(), float("-inf")
    events, gaps, prev_seq = [], 0, None
    for ln in lines:
        f = ln["processed_seq"]
        if prev_seq is not None and f != prev_seq + 1:
            gaps += 1
        prev_seq = f
        fw = (ln.get("frame_size") or [W, 0])[0]
        seen = ln.get("seen") or {}
        window = int((ln.get("rel") or {}).get("window") or 0)
        def recent(t):                                   # same as tracker.recently_matched: matched now or within the recent window
            lm = t.get("last_matched", -1)
            return bool(t.get("matched")) or (lm is not None and lm >= 0 and (f - lm) <= window)
        persons = [t for t in seen.get("persons", []) if recent(t)]
        vehicles = [t for t in seen.get("vehicles", []) if recent(t)]
        if rel == "near":
            allv = [(t["bbox"], t.get("class")) for t in seen.get("vehicles", [])]
            if tm_riding is not None:
                persons = [p for p in persons if not tm_riding(f, p, relations.riding(p["bbox"], allv, fw))]
            elif riding_override is None:
                persons = [p for p in persons if not relations.riding(p["bbox"], allv, fw)]
            else:
                persons = [p for p in persons if not riding_override(f, p["track"], relations.riding(p["bbox"], allv, fw))]
        pairs = []
        for p in persons:
            for v in vehicles:
                inside, near = relations.spatial(p["bbox"], v["bbox"], fw)
                if (rel == "inside" and inside) or (rel == "near" and near):
                    pairs.append((p, v))
        ranked = relations.rank_candidates(
            [{"subject": {"bbox": p["bbox"], "matched": p.get("last_matched") == f, "age": f - int(p.get("born", f)), "state_margin": float(tm_margin(f, p) if tm_margin else (margin_fn(f, p["track"]) if margin_fn else 1.0))},
              "object": {"bbox": v["bbox"], "class": v.get("class")}, "gap": relations.h_gap(p["bbox"], v["bbox"]), "pv": (p["track"], v["track"])}
             for p, v in pairs if (p["track"], v["track"]) not in reported], policy)
        cands = [c["pv"] for c in ranked]
        t_wall = float(ln.get("t_wall", 0.0))
        if cands and (t_wall - last_report_t) >= cooldown:
            last_report_t = t_wall
            reported.add(cands[0])
            events.append({"processed_seq": f, "p": cands[0][0], "v": cands[0][1], "rel": rel, "pts": ln.get("pts")})
    return {"supported": True, "events": events, "gaps": gaps, "frames": len(lines)}


def compare(lines: list, replayed: list, tol: int = 1) -> dict:
    orig = [{"processed_seq": ln["processed_seq"], "p": e.get("p"), "v": e.get("v"), "rel": e.get("rel")}
            for ln in lines for e in (ln.get("events") or []) if e.get("p") is not None]
    matched, missing, extra = [], [], list(replayed)
    for o in orig:
        hit = next((r for r in extra if r["p"] == o["p"] and r["v"] == o["v"] and abs(r["processed_seq"] - o["processed_seq"]) <= tol), None)
        if hit:
            matched.append((o, hit)); extra.remove(hit)
        else:
            missing.append(o)
    order_ok = [m[1]["processed_seq"] for m in matched] == sorted(m[1]["processed_seq"] for m in matched)
    return {"orig": len(orig), "replayed": len(replayed), "matched": len(matched), "missing": missing, "extra": extra,
            "order_ok": order_ok, "pass": not missing and not extra and order_ok}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("session_dir"); ap.add_argument("--tol-frames", type=int, default=1); ap.add_argument("--json", default=None)
    ap.add_argument("--policy", default=None, metavar="JSON", help="replay with a different report priority policy (simulation — FAIL against the original is expected)")
    ap.add_argument("--use-trace-model", action="store_true", help="replay combined with the auxiliary verdicts recorded in the trace (riding_model) — the report reproduction check for sessions with aux groups on (default for aux sessions)")
    a = ap.parse_args()
    sd = Path(a.session_dir); sess, lines = load(sd)
    use_tm = a.use_trace_model or bool(((sess.get("params") or {}).get("aux_groups") or {}).get("riding"))
    r = replay(sess, lines, policy=json.loads(a.policy) if a.policy else None, use_trace_model=use_tm)
    if not r["supported"]:
        print(texts.t("trace_replay.unsupported"), r["reason"]); return 2
    c = compare(lines, r["events"], a.tol_frames)
    out = {"session": sess.get("session_id"), "frames": r["frames"], "trace_gaps": r["gaps"], **c}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(texts.t("trace_replay.p2_title"), "PASS" if c["pass"] and r["gaps"] == 0 else "FAIL", texts.t("trace_replay.p2_counts", orig=c['orig'], replayed=c['replayed'], matched=c['matched'], gaps=r['gaps']))
    return 0 if c["pass"] and r["gaps"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
