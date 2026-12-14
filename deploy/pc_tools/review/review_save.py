"""review_save.py — saves reading results (JSON) through the review API. The reviewer field tells them apart from people (user) (default claude-fable-5.1).
Handles only unreviewed proposals — if one overlaps an existing confirmed label, the server rejects it with 409. With the "update" key, tracks can be merged into or corrected on an existing confirmed label (t…).
  python3 review_save.py SID decisions.json [--reviewer NAME]
decisions.json: [{"proposal": "p8452@39464", "tracks": [8452, 8453], "label": "rider", "tags": [], "vis": "visible",
                  "pairs": {"8436": "near", "8454": {"truth": "near", "evidence": [1366.2], "span": [1365.9, 1368.0]}}, "note": "..."}]
pairs values: a string (near|not_near|unknown) or {"truth", "evidence": [evidence photo times…], "span": [start, end]} — evidence is the moments checked, span is the duration as read (optional)
"""
import json, sys, requests
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # deploy/pc_tools — the tasks package (language data)
from tasks import i18n, langdata  # noqa: E402

BASE = "http://127.0.0.1:8790"; DS, VER = "riding", "v1"; REVIEWER = "claude-fable-5.1"   # reviewer mark — saved as reviewer in the label·pair rows
sid, path = sys.argv[1], sys.argv[2]
if "--reviewer" in sys.argv:
    REVIEWER = sys.argv[sys.argv.index("--reviewer") + 1]
decisions = json.load(open(path, encoding="utf-8"))
ui = requests.get(f"{BASE}/api/review/sessions", timeout=60).json()["ui_version"]
pp = {"version": "v1", "iou": 0.3, "gap_s": 1.0}
_session = None
KO = langdata.load("ko", "review_save")["texts"]   # Korean texts kept verbatim
for d in decisions:
    tracks = d["tracks"]
    if tracks == "all":                                       # all tracks of the proposal (when there are many fragment tracks)
        if _session is None:
            _session = requests.get(f"{BASE}/api/review/session/{DS}/{VER}/{sid}", timeout=600).json()
        tracks = next((p["tracks"] for p in _session["proposals"] if p["id"] == d["proposal"]), None)
        if not tracks:
            print(d["proposal"], "proposal not found"); continue
    seg = requests.get(f"{BASE}/api/review/segment/{DS}/{VER}/{sid}", params={"tracks": ",".join(map(str, tracks))}, timeout=300).json()
    if seg.get("error"):
        print(d.get("proposal") or d.get("update"), "segment lookup failed", seg); continue
    body = {"ds": DS, "ver": VER, "sid": sid, "ui_version": ui, "reviewer": REVIEWER, "segment": {
        "annotation_segment_id": d.get("update") or d["proposal"], "tracker_ids": tracks, "start_pts": seg["start_pts"], "end_pts": seg["end_pts"],
        "start_seq": seg["start_seq"], "end_seq": seg["end_seq"], "label": d["label"], "sub_tags": d.get("tags", []),
        "visibility": d.get("vis", "visible"), "reason": "", "note": f"[{('Claude' if REVIEWER.startswith('claude') else REVIEWER)}{KO['reviewer mark'] if i18n.DEFAULT == i18n.KO else ' review] '}" + d.get("note", ""), "evidence_pts": [],
        "excluded_crops": d.get("excluded", []), "proposal": {"id": d.get("proposal") or d.get("update"), "merged": len(tracks) > 1, "tracks": tracks}, "proposal_params": pp}}
    r = requests.post(f"{BASE}/api/review/label", json=body, timeout=300).json()
    if r.get("error"):
        print(d.get("proposal") or d.get("update"), "save rejected:", r["error"]); continue
    new_id = r["annotation_segment_id"]; saved = []
    present = {p["v"] for p in seg.get("pairs") or []}
    for v, val in (d.get("pairs") or {}).items():
        v = int(v)
        truth = val if isinstance(val, str) else val.get("truth")
        ep = {"episode_id": f"{new_id}-v{v}", "person_segment_id": new_id, "vehicle_track": v, "vehicle_segment_id": f"v{v}",
              "start_pts": seg["start_pts"], "end_pts": seg["end_pts"], "truth": truth, "reason": "", "manual": v not in present}
        if isinstance(val, dict):                             # evidence times·duration span: list of checked photo times / the actual relation span as read
            if val.get("evidence"): ep["evidence_pts"] = [float(x) for x in val["evidence"]]
            if val.get("span"): ep["span_pts"] = [float(val["span"][0]), float(val["span"][1])]
        rr = requests.post(f"{BASE}/api/review/pair", json={"ds": DS, "ver": VER, "sid": sid, "reviewer": REVIEWER, "episode": ep}, timeout=120).json()
        saved.append(f"#{v}={truth}{'(manual)' if v not in present else ''}{'' if rr.get('ok') else '!'}")
    print(f"{d.get('proposal') or d.get('update')} → {new_id} {d['label']} {seg['start_pts']:.1f}-{seg['end_pts']:.1f}s crops {len(seg.get('crops') or [])} | pairs {' '.join(saved) or '-'} | status {r.get('review_status')} | labels {r.get('labeled')}")
