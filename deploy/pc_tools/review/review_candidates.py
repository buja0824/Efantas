"""review_candidates.py — picks candidates to inspect among unreviewed proposals of the review page and makes an id list (input for review_shot.py).
  python3 review_candidates.py SID --mode pedestrian|rider|near [--n 12] [--skip done.txt ...] [--out batch.txt]
Modes:
  pedestrian  share of frames the geometry rule saw as 'riding' < 0.1, 3 or more crops. Tallest first → screen edges (sidewalk · corners) first
  rider       geometry share ≥ 0.3, 5 or more crops, most frames first (almost certainly riders — quick to judge)
  near        ones with candidates beside a vehicle (pairs) first, geometry share < 0.3, 3 or more crops (to add pedestrian near episodes)
  reported    people for whom a near report (events) actually went out — most reports first. Start here to remove 'unlabeled reports' in replay evaluation (includes single-crop ones)
              Only **reports in the original trace** are covered. Reports newly produced by a replay with a changed policy are not here → use `--from-replay`.
  --from-replay REPORT.json …   collect the union of reports of the replay evaluation report(s) and pick those people.
              To complete a policy comparison, the review targets must be fixed to the union of reports of the compared policies.
              With `--replay-only-unlabeled`, only the unlabeled reports among them. With `--include-partial`, also the remaining segments of partly labeled proposals.
Already labeled proposals · partly labeled remainder proposals are excluded. So are those in the --skip files (whitespace-separated ids).
"""
import argparse, json, pathlib, sys
import requests

BASE = "http://127.0.0.1:8790"; DS, VER = "riding", "v1"
ap = argparse.ArgumentParser()
ap.add_argument("sid"); ap.add_argument("--mode", choices=["pedestrian", "rider", "near", "reported"], default="pedestrian")
ap.add_argument("--n", type=int, default=12); ap.add_argument("--skip", nargs="*", default=[]); ap.add_argument("--out", default=None)
ap.add_argument("--min-crops", type=int, default=None); ap.add_argument("--min-h", type=float, default=0)
ap.add_argument("--from-replay", nargs="*", default=None, metavar="REPORT.json", help="target the union of reports in the replay evaluation report(s)")
ap.add_argument("--replay-only-unlabeled", action="store_true", help="with --from-replay, only the unlabeled reports")
ap.add_argument("--include-partial", action="store_true", help="also add the remaining segments of partly labeled proposals as candidates")
ap.add_argument("--feedback", default=None, metavar="feedback/<session>.jsonl",
                help="move the tracks marked in user feedback to the front. Feedback is **not a label but a hint** for what to look at first")
a = ap.parse_args()
d = requests.get(f"{BASE}/api/review/session/{DS}/{VER}/{a.sid}", timeout=900).json()
W = ((d.get("session") or {}).get("frame_size") or [1280, 720])[0] or 1280
skip = set()
for f in a.skip:
    skip |= set(open(f, encoding="utf-8").read().split())
def ratio(p): return p["riding_geo"] / max(p["frames"], 1)
def xc(p):
    b = p.get("bbox_mid") or p.get("bbox_first"); return (b[0] + b[2]) / 2 / W if b else 0.5
pr = [p for p in d["proposals"] if (a.include_partial or not p.get("partially_labeled")) and p["id"] not in skip and p["h_max"] >= a.min_h]
if a.from_replay:
    # replay reports (processed_seq, p, v) → linked to the review proposals that contain that track · seq.
    keys, srcs = {}, {}
    for f in a.from_replay:
        rep = json.loads(open(f, encoding="utf-8").read())
        for part in ("geometry", "candidate"):
            for e in ((rep.get(part) or {}).get("per_event") or []):
                if a.replay_only_unlabeled and e.get("category") != "unlabeled_person":
                    continue
                k = (e["processed_seq"], e["p"], e["v"])
                keys[k] = e
                srcs.setdefault(k, []).append(f"{pathlib.Path(f).name}:{part}")
    hit, miss = {}, []
    for k, e in keys.items():
        seq, trk = k[0], k[1]
        # the proposal that contains the same track and covers that seq (otherwise a proposal with just the same track)
        cand = [q for q in pr if trk in q["tracks"] and q["start_seq"] <= seq <= q["end_seq"]] or [q for q in pr if trk in q["tracks"]]
        if cand:
            hit.setdefault(cand[0]["id"], set()).add(k)
        else:
            miss.append(k)
    c = [q for q in pr if q["id"] in hit]
    c.sort(key=lambda q: (-len(hit[q["id"]]), -len(q["crops"])))
    print(f"replay reports: {len(keys)} keys → {len(c)} review proposals · {len(miss)} unlinked"
          f"{' (unlabeled reports only)' if a.replay_only_unlabeled else ''}", file=sys.stderr)
    if miss:
        print(f"  unlinked keys (no unreviewed proposal holds the track): {sorted(miss)[:12]}{' …' if len(miss) > 12 else ''}", file=sys.stderr)
elif a.mode == "pedestrian":
    mc = a.min_crops or 3
    c = [p for p in pr if len(p["crops"]) >= mc and ratio(p) < 0.1]
    c.sort(key=lambda p: (-(xc(p) < 0.22 or xc(p) > 0.78), -p["h_max"], -len(p["crops"])))
elif a.mode == "rider":
    mc = a.min_crops or 5
    c = [p for p in pr if len(p["crops"]) >= mc and ratio(p) >= 0.3]
    c.sort(key=lambda p: (-p["frames"], -len(p["crops"])))
elif a.mode == "reported":                                   # people for whom a near report actually went out — first priority for removing 'unlabeled reports' of the frame replay evaluation (v3_replay_eval)
    mc = a.min_crops or 1
    c = [p for p in pr if p["events"] and len(p["crops"]) >= mc]
    c.sort(key=lambda p: (-len(p["events"]), -len(p["crops"])))
else:
    mc = a.min_crops or 3
    c = [p for p in pr if len(p["crops"]) >= mc and ratio(p) < 0.3 and p["pairs"]]
    c.sort(key=lambda p: (-sum(q["near"] for q in p["pairs"]), -len(p["crops"])))
if a.feedback:
    fb = [json.loads(l) for l in open(a.feedback, encoding="utf-8") if l.strip()]
    flag = {t for r in fb for t in ((r.get("origin") or {}).get("tracks") or [])}
    fp = {t for r in fb if r.get("verdict") == "false_positive" for t in ((r.get("origin") or {}).get("tracks") or [])}
    c.sort(key=lambda q: (-(len(set(q["tracks"]) & fp)), -(len(set(q["tracks"]) & flag))))   # ones marked as false positives first
    n_hit = sum(1 for q in c if set(q["tracks"]) & flag)
    print(f"feedback: {len(fb)} entries ({len(fp)} tracks marked false positive) → {n_hit} candidates moved to the front", file=sys.stderr)
print(f"{len(c)} candidates (mode {'from-replay' if a.from_replay else a.mode}) — first {a.n}", file=sys.stderr)
for p in c[:a.n]:
    print(f"{p['id']} tracks {len(p['tracks'])} {p['start_pts']:.1f}-{p['end_pts']:.1f}s frames {p['frames']} geo {p['riding_geo']} h {p['h_max']} crops {len(p['crops'])} pairs {len(p['pairs'])} xc {xc(p):.2f}", file=sys.stderr)
ids = " ".join(p["id"] for p in c[:a.n])
if a.out:
    open(a.out, "w", encoding="utf-8").write(ids)
print(ids)
