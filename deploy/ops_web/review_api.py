"""
review_api.py — ops web review page: groups person tracks of collection sessions into segments, and a person attaches labels (rider / not_riding / unknown / invalid_detection) and
relation ground truth (pairs). Minimum features: context (keyframe strip) · editing segment start/end · merge proposals (adjacent in time + IoU, confirmed by a person) ·
split/cancel · person · vehicle segment ids · separate relation labels · save/resume · invalid_detection.

Identifiers: **a confirmed label defines its segment by its own tracks · time range, not by a proposal number.** The `annotation_segment_id` of a label is
fixed at save time as `t<earliest track>@<start seq>`, and proposals (`p0001…`) are attached only to tracks that have no label yet. Changing the merge thresholds does not move saved labels.

Data: ~/efantas_events/datasets/<task>/<version>/sessions/<session_id>/ (fetched by collect_pull.py)
Labels: labels/<session_id>.jsonl (overwritten by annotation_segment_id) · relation ground truth: pairs/<session_id>.jsonl (linked to labels by person_segment_id, deleted together when a label is deleted)
"""
import os
import json
import re
import time
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from tasks import i18n as _i18n  # server.py puts deploy/pc_tools on sys.path before importing this module

router = APIRouter()
FACE_BLUR = None          # function that serves an image per the face blur settings (p, face_safe) → response — set by server.py (served as is when absent)
ROOT = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "datasets"   # the sample root can be set with EFANTAS_HOME
_cache: dict = {}
PROPOSAL_DEFAULT = {"version": 1, "iou": 0.3, "gap_s": 1.0}      # v1 = the values used for the pilot (29 reviewed items). Candidates for comparison: iou 0.5 · gap 0.5 (not final)
COVERAGE_MIN = 0.9                                              # excluded from proposals when 90% or more of the frames of a track are covered by labels
UI_VERSION = "20261023a"                                          # screen script version — if it differs, the client suggests a reload


def _iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(ix2 - ix1, 0) * max(iy2 - iy1, 0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _sess_dir(ds: str, ver: str, sid: str) -> Path:
    if not all(isinstance(x, str) and re.fullmatch(r"[\w][\w.-]{0,120}", x) and ".." not in x for x in (ds, ver, sid)):
        raise FileNotFoundError(sid)                           # each part a plain name: the labels and pairs are written next to the session
    p = (ROOT / ds / ver / "sessions" / sid).resolve()
    if not p.is_relative_to(ROOT.resolve()) or not p.is_dir():
        raise FileNotFoundError(sid)
    return p


def _read_jsonl(p: Path) -> list:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def _write_jsonl(p: Path, rows: list):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _labels(sd: Path) -> dict:
    return {r["annotation_segment_id"]: r for r in _read_jsonl(sd.parent.parent / "labels" / f"{sd.name}.jsonl")}


def _pairs(sd: Path) -> dict:
    return {r["episode_id"]: r for r in _read_jsonl(sd.parent.parent / "pairs" / f"{sd.name}.jsonl")}


CONFIRMED_ID = re.compile(r"t-?\d+@-?\d+")    # the form stable_id writes; the review page puts the id into data-id


def stable_id(tracks: list, start_seq: int) -> str:
    return f"t{min(tracks)}@{int(start_seq)}"


# ── parsing raw session data (per-session cache, invalidated by trace mtime) ──
def parse(sd: Path) -> dict:
    key = str(sd); mt = (sd / "trace.jsonl").stat().st_mtime
    if key in _cache and _cache[key]["mtime"] == mt:
        return _cache[key]["data"]
    sess = json.loads((sd / "session.json").read_text(encoding="utf-8"))
    lines = _read_jsonl(sd / "trace.jsonl")
    tracks, vtracks, seq_pts = {}, {}, {}
    for ln in lines:
        f, pts = ln["processed_seq"], ln.get("pts")
        seq_pts[f] = pts
        rel = ln.get("rel") or {}
        riding_ex = set(rel.get("riding_excluded") or [])
        cand_by_p = {}
        for c in rel.get("candidates") or []:
            cand_by_p.setdefault(c["p"], []).append(c)
        for t in (ln.get("seen") or {}).get("persons", []):
            tr = tracks.setdefault(t["track"], {"id": t["track"], "seqs": [], "first_seq": f, "last_seq": f, "bbox_first": t["bbox"], "bbox_last": t["bbox"],
                                                 "boxes": {}, "matched": 0, "riding_geo": 0, "pairs": {}, "events": [], "h_max": 0})
            tr["seqs"].append(f); tr["last_seq"] = f; tr["bbox_last"] = t["bbox"]; tr["boxes"][f] = t["bbox"]
            tr["h_max"] = max(tr["h_max"], t["bbox"][3] - t["bbox"][1])
            tr["matched"] += 1 if t.get("matched") else 0
            if t["track"] in riding_ex:
                tr["riding_geo"] += 1
            for c in cand_by_p.get(t["track"], []):
                pc = tr["pairs"].setdefault(c["v"], {"v": c["v"], "near": 0, "inside": 0, "hit": 0, "first_seq": f, "last_seq": f})
                pc["near"] += 1 if c.get("near") else 0; pc["inside"] += 1 if c.get("inside") else 0; pc["hit"] += 1 if c.get("hit") else 0; pc["last_seq"] = f
        for t in (ln.get("seen") or {}).get("vehicles", []):
            vt = vtracks.setdefault(t["track"], {"id": t["track"], "class": t.get("class"), "first_seq": f, "last_seq": f, "bbox_mid": t["bbox"], "n": 0, "seqs": [], "boxes": {}})
            vt["last_seq"] = f; vt["n"] += 1; vt["seqs"].append(f); vt["boxes"][f] = t["bbox"]
            if vt["n"] % 7 == 0:
                vt["bbox_mid"] = t["bbox"]
        for e in ln.get("events") or []:
            if e.get("p") in tracks:
                tracks[e["p"]]["events"].append({"seq": f, "v": e.get("v"), "rel": e.get("rel")})
    crops_by_track, crop_seqs = {}, set()
    for r in _read_jsonl(sd / "crops.jsonl"):
        crops_by_track.setdefault(r["track"], []).append({"file": r["crop"], "seq": r["processed_seq"], "pts": r.get("pts"), "bbox_in_crop": r["bbox_in_crop"], "emb": r.get("emb"),
                                                          "track": r["track"], "ctx": r.get("context_bbox")})
        crop_seqs.add(r["processed_seq"])
    p0, p1 = lines[0].get("pts") if lines else None, lines[-1].get("pts") if lines else None
    fps = (len(lines) / (p1 - p0)) if (p0 is not None and p1 is not None and p1 > p0) else 15.0
    keyframes = []
    for kf in sorted((sd / "keyframes").glob("*.jpg"), key=lambda p: int(p.stem)):
        seq = int(kf.stem)
        keyframes.append({"seq": seq, "pts": seq_pts.get(seq), "file": f"keyframes/{kf.name}"})
    kf_set = {k["seq"] for k in keyframes}
    need = kf_set | crop_seqs                                # keyframes + frames where crops were cut (for marking other people · vehicles inside a crop)
    boxes_by_seq = {}
    for ln in lines:
        f = ln["processed_seq"]
        if f in need:
            boxes_by_seq[f] = {"persons": [{"track": t["track"], "bbox": t["bbox"]} for t in (ln.get("seen") or {}).get("persons", [])],
                               "vehicles": [{"track": t["track"], "bbox": t["bbox"], "class": t.get("class")} for t in (ln.get("seen") or {}).get("vehicles", [])]}
    for k in keyframes:
        k["boxes"] = boxes_by_seq.setdefault(k["seq"], {"persons": [], "vehicles": []})
    # when the track is alive but missing from seen because there is no detection in that frame (~15% of all) → interpolate from the boxes before and after and put it into the keyframe (marked interp).
    # so the reviewer sees the target in every image A~Z. Gaps longer than 3 seconds are not interpolated.
    kf_seqs = [k["seq"] for k in keyframes]
    _interpolate_keyframe_boxes(tracks, kf_seqs, boxes_by_seq, "persons", max_gap=int(fps * 3))
    _interpolate_keyframe_boxes(vtracks, kf_seqs, boxes_by_seq, "vehicles", max_gap=int(fps * 3))
    data = {"sess": sess, "tracks": tracks, "vtracks": vtracks, "seq_pts": seq_pts, "crops_by_track": crops_by_track, "fps": fps,
            "frames": len(lines), "keyframes": keyframes, "boxes_by_seq": boxes_by_seq}
    _cache[key] = {"mtime": mt, "data": data}
    return data


def _interpolate_keyframe_boxes(tracks: dict, kf_seqs: list, boxes_by_seq: dict, key: str, max_gap: int):
    import bisect
    for tr in tracks.values():
        seqs = tr["seqs"]
        if len(seqs) < 2:
            continue
        lo, hi = bisect.bisect_right(kf_seqs, tr["first_seq"]), bisect.bisect_left(kf_seqs, tr["last_seq"])
        for ks in kf_seqs[lo:hi]:
            if ks in tr["boxes"]:
                continue
            i = bisect.bisect_left(seqs, ks)
            if i <= 0 or i >= len(seqs):
                continue
            a, b = seqs[i - 1], seqs[i]
            if b - a > max_gap:
                continue
            w = (ks - a) / (b - a); ba, bb = tr["boxes"][a], tr["boxes"][b]
            box = [round(ba[j] + (bb[j] - ba[j]) * w, 1) for j in range(4)]
            ent = {"track": tr["id"], "bbox": box, "interp": True}
            if key == "vehicles":
                ent["class"] = tr.get("class")
            boxes_by_seq[ks][key].append(ent)


def _others_in_crop(P: dict, c: dict, track_ids: list) -> list:
    """Other people · vehicles captured in the crop frame → in crop coordinates (only those overlapping the crop area by 15% or more). So the reviewer sees 'who is who'."""
    bx, ctx = P["boxes_by_seq"].get(c["seq"]), c.get("ctx")
    if not bx or not ctx:
        return []
    out = []
    for kind, key in (("person", "persons"), ("vehicle", "vehicles")):
        for t in bx[key]:
            if kind == "person" and t["track"] == c["track"]:
                continue
            b = t["bbox"]
            ix0, iy0, ix1, iy1 = max(b[0], ctx[0]), max(b[1], ctx[1]), min(b[2], ctx[2]), min(b[3], ctx[3])
            area = (b[2] - b[0]) * (b[3] - b[1])
            if ix1 - ix0 < 4 or iy1 - iy0 < 4 or area <= 0 or (ix1 - ix0) * (iy1 - iy0) / area < 0.15:
                continue
            out.append({"type": kind, "track": t["track"], "class": t.get("class"), "mine": kind == "person" and t["track"] in track_ids,
                        "bbox": [round(ix0 - ctx[0], 1), round(iy0 - ctx[1], 1), round(ix1 - ctx[0], 1), round(iy1 - ctx[1], 1)]})
    return out


def _pick_crops(by_track: list, cap: int = 8) -> list:
    """Sample evenly per track — so in a merged segment a single track (one person) does not fill all of 1~n. At least 2 images per track (if available), the rest in proportion to image count."""
    total = sum(len(x) for x in by_track)
    if total <= cap:
        return [c for x in by_track for c in x]
    alloc = [min(2, len(x)) for x in by_track]
    if sum(alloc) > cap:                                   # with too many tracks, one image each from the front (in time order)
        alloc = [1 if i < cap else 0 for i in range(len(by_track))]
    rem = cap - sum(alloc)
    spare = [len(x) - a for x, a in zip(by_track, alloc)]
    if rem > 0 and sum(spare) > 0:
        share = [rem * sp / sum(spare) for sp in spare]
        add = [min(int(v), sp) for v, sp in zip(share, spare)]
        left = rem - sum(add)
        for i in sorted(range(len(add)), key=lambda i: -(share[i] - int(share[i]))):
            if left <= 0: break
            if add[i] < spare[i]:
                add[i] += 1; left -= 1
        alloc = [a + d for a, d in zip(alloc, add)]
    out = []
    for x, a in zip(by_track, alloc):
        if a <= 0: continue
        idx = [len(x) // 2] if a == 1 else [round(k * (len(x) - 1) / (a - 1)) for k in range(a)]
        out.extend(x[i] for i in sorted(set(idx)))
    return sorted(out, key=lambda c: c["seq"])


def _kf_for(P: dict, vid: int, lo: int, hi: int):
    """Keyframe where the box of vehicle vid is visible — inside the segment first, otherwise the nearest one (so the reviewer sees which box #id is)"""
    best = None
    for k in P["keyframes"]:
        seq = k["seq"]
        bx = next((v["bbox"] for v in P["boxes_by_seq"].get(seq, {}).get("vehicles", []) if v["track"] == vid), None)
        if bx is None:
            continue
        inside = lo <= seq <= hi
        dist = 0 if inside else min(abs(seq - lo), abs(seq - hi))
        if best is None or (inside, -dist) > (best[0], -best[1]):
            best = (inside, dist, seq, bx)
    return {"seq": best[2], "bbox": best[3], "in_range": best[0]} if best else None


def segment_from_tracks(P: dict, track_ids: list, seg_id: str, lo: int | None = None, hi: int | None = None) -> dict | None:
    """Build one segment from a track list (+ optional seq range) — proposals and confirmed labels use the same function."""
    ts = sorted([P["tracks"][t] for t in track_ids if t in P["tracks"]], key=lambda t: t["first_seq"])
    if not ts:
        return None
    seqs = sorted({s for t in ts for s in t["seqs"] if (lo is None or s >= lo) and (hi is None or s <= hi)})
    if not seqs:
        return None
    by_track = [sorted([c for c in P["crops_by_track"].get(t["id"], []) if seqs[0] <= c["seq"] <= seqs[-1]], key=lambda c: c["seq"]) for t in ts]
    crops = [dict(c, others=_others_in_crop(P, c, track_ids)) for c in _pick_crops([x for x in by_track if x], 8)]
    pairs = {}
    for t in ts:
        for v, pc in t["pairs"].items():
            if pc["last_seq"] < seqs[0] or pc["first_seq"] > seqs[-1]:
                continue
            q = pairs.setdefault(v, {"v": v, "class": P["vtracks"].get(v, {}).get("class"), "near": 0, "inside": 0, "hit": 0, "first_seq": pc["first_seq"], "last_seq": pc["last_seq"]})
            q["near"] += pc["near"]; q["inside"] += pc["inside"]; q["hit"] += pc["hit"]; q["last_seq"] = max(q["last_seq"], pc["last_seq"]); q["first_seq"] = min(q["first_seq"], pc["first_seq"])
    for q in pairs.values():
        q["kf"] = _kf_for(P, q["v"], q["first_seq"], q["last_seq"])
    mid = ts[len(ts) // 2]
    in_range = lambda s: seqs[0] <= s <= seqs[-1]
    pk = None
    for k in P["keyframes"]:
        if in_range(k["seq"]):
            bx = next((t["bbox"] for t in P["boxes_by_seq"].get(k["seq"], {}).get("persons", []) if t["track"] in track_ids), None)
            if bx is not None:
                pk = {"seq": k["seq"], "bbox": bx}; break
    return {"id": seg_id, "tracks": [t["id"] for t in ts], "start_seq": seqs[0], "end_seq": seqs[-1],
            "start_pts": P["seq_pts"].get(seqs[0]), "end_pts": P["seq_pts"].get(seqs[-1]), "frames": len(seqs),
            "bbox_first": ts[0]["boxes"].get(seqs[0], ts[0]["bbox_first"]), "bbox_last": ts[-1]["boxes"].get(seqs[-1], ts[-1]["bbox_last"]),
            "bbox_mid": mid["boxes"].get(mid["seqs"][len(mid["seqs"]) // 2]),
            "h_max": max(t["h_max"] for t in ts), "matched": sum(t["matched"] for t in ts),
            "riding_geo": sum(1 for t in ts for s in t["seqs"] if in_range(s)) and sum(t["riding_geo"] for t in ts),
            "pairs": sorted(pairs.values(), key=lambda q: -q["near"] - q["inside"]),
            "events": [e for t in ts for e in t["events"] if in_range(e["seq"])], "crops": crops, "merged": len(ts) > 1, "kf": pk}


def propose(P: dict, iou: float, gap_s: float, exclude: set) -> list:
    """Merge proposals: time gap ≤ gap_s & last/first box IoU ≥ iou (only a proposal; a person confirms). Tracks in exclude are left out."""
    order = sorted([t for t in P["tracks"].values() if t["id"] not in exclude], key=lambda t: t["first_seq"])
    parent = {t["id"]: t["id"] for t in order}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    ended, fps = [], P["fps"]
    for t in order:
        for a in ended:
            if 0 < t["first_seq"] - a["last_seq"] <= gap_s * fps and _iou(a["bbox_last"], t["bbox_first"]) >= iou:
                parent[find(t["id"])] = find(a["id"]); break
        ended.append(t)
        ended = [a for a in ended if t["first_seq"] - a["last_seq"] <= gap_s * fps * 2]
    groups = {}
    for t in order:
        groups.setdefault(find(t["id"]), []).append(t)
    out = []
    for root, ts in sorted(groups.items(), key=lambda kv: kv[1][0]["first_seq"]):
        ids = [t["id"] for t in ts]
        seg = segment_from_tracks(P, ids, f"p{min(ids)}@{ts[0]['first_seq']}")     # proposal ids are also fixed by track · start — so numbers do not shift on every save
        if seg:
            out.append(seg)
    return out


def build_view(sd: Path, iou: float | None = None, gap_s: float | None = None) -> dict:
    P = parse(sd)
    labels, pairs = _labels(sd), _pairs(sd)
    # confirmed labels → rebuild segments from their own tracks · time ranges (independent of proposal numbers)
    labeled, coverage = [], {}
    for lid, L in labels.items():
        seg = segment_from_tracks(P, L.get("tracker_ids") or [], lid, L.get("start_seq"), L.get("end_seq"))
        if seg is None:
            continue
        seg["label"] = L["label"]; seg["labeled"] = True
        labeled.append(seg)
        for t in seg["tracks"]:
            coverage[t] = coverage.get(t, 0) + seg["frames"] if len(seg["tracks"]) == 1 else coverage.get(t, 0) + len([s for s in P["tracks"][t]["seqs"] if seg["start_seq"] <= s <= seg["end_seq"]])
    # subtract the union of the label time ranges per track and propose **only the unreviewed remaining segments** — remainders at the front · back · middle alike, restored even after reconnecting.
    labeled_ranges = {}
    for L in labels.values():
        for t in L.get("tracker_ids") or []:
            if t in P["tracks"]:
                lo = L.get("start_seq") if L.get("start_seq") is not None else P["tracks"][t]["first_seq"]
                hi = L.get("end_seq") if L.get("end_seq") is not None else P["tracks"][t]["last_seq"]
                labeled_ranges.setdefault(t, []).append((lo, hi))
    residual_segs, fully = [], set()
    for t, rngs in labeled_ranges.items():
        seqs = P["tracks"][t]["seqs"]
        rest = [s_ for s_ in seqs if not any(lo <= s_ <= hi for lo, hi in rngs)]
        if not rest:
            fully.add(t); continue
        runs, cur = [], [rest[0], rest[0]]                  # group into contiguous runs (by processing sequence number)
        for s_ in rest[1:]:
            if s_ - cur[1] <= 3:
                cur[1] = s_
            else:
                runs.append(tuple(cur)); cur = [s_, s_]
        runs.append(tuple(cur))
        for lo, hi in runs:
            seg = segment_from_tracks(P, [t], f"p{t}@{lo}", lo, hi)
            if seg:
                seg["partially_labeled"] = True; seg["residual_of"] = [lid for lid, L in labels.items() if t in (L.get("tracker_ids") or [])]
                residual_segs.append(seg)
        fully.add(t)                                         # whole tracks are not proposed again (remainders only)
    params = {"version": PROPOSAL_DEFAULT["version"] if iou is None and gap_s is None else "custom",
              "iou": PROPOSAL_DEFAULT["iou"] if iou is None else iou, "gap_s": PROPOSAL_DEFAULT["gap_s"] if gap_s is None else gap_s}
    proposals = propose(P, params["iou"], params["gap_s"], fully) + residual_segs
    proposals.sort(key=lambda g: g["start_seq"])
    for seg in proposals:
        seg.setdefault("partially_labeled", False)
    sess = P["sess"]
    return {"session": {k: sess.get(k) for k in ("session_id", "camera", "source", "source_segment_id", "started_at", "ended_at", "query", "policy", "frame_size")},
            "fps": round(P["fps"], 2), "frames": P["frames"], "person_tracks": len(P["tracks"]), "proposal_params": params,
            "labeled": sorted(labeled, key=lambda s: s["start_seq"]), "proposals": proposals, "keyframes": P["keyframes"],
            "vehicle_tracks": {str(v["id"]): {"class": v["class"], "first_seq": v["first_seq"], "last_seq": v["last_seq"], "bbox_mid": v["bbox_mid"]} for v in P["vtracks"].values()},
            "labels": labels, "pairs": pairs}


# ── API ──
@router.get("/api/review/sessions")
async def review_sessions():
    out = []
    if ROOT.exists():
        for sj in sorted(ROOT.glob("*/*/sessions/*/session.json")):
            sd = sj.parent
            try:
                s = json.loads(sj.read_text(encoding="utf-8"))
            except Exception:
                continue
            man = sd.parent.parent / "manifest.json"
            split = None
            if man.exists():
                try:
                    split = next((x["split"] for x in json.loads(man.read_text(encoding="utf-8")).get("sessions", []) if x["session_id"] == sd.name), None)
                except Exception:
                    split = None
            labels = _labels(sd)
            out.append({"ds": sd.parent.parent.parent.name, "ver": sd.parent.parent.name, "sid": sd.name, "started_at": s.get("started_at"),
                        "ended_at": s.get("ended_at"), "segment": s.get("source_segment_id"), "query_id": (s.get("query") or {}).get("query_id"),
                        "saved": s.get("saved"), "split": split, "labeled": len(labels),
                        "needs_review": sum(1 for L in labels.values() if L.get("review_status") == "hold")})
    return {"sessions": out, "root": str(ROOT), "ui_version": UI_VERSION}


@router.get("/api/review/session/{ds}/{ver}/{sid}")
async def review_session(ds: str, ver: str, sid: str, iou: float | None = None, gap_s: float | None = None):
    try:
        sd = _sess_dir(ds, ver, sid)
    except FileNotFoundError:
        return JSONResponse({"error": _i18n.t("server.review_session.not_found")}, status_code=404)
    return build_view(sd, iou, gap_s)


@router.get("/api/review/segment/{ds}/{ver}/{sid}")
async def review_segment(ds: str, ver: str, sid: str, tracks: str, start_seq: int | None = None, end_seq: int | None = None):
    """Build one segment from an arbitrary track list (+ range) — for split · remaining segment · merge editing"""
    sd = _sess_dir(ds, ver, sid)
    ids = [int(x) for x in tracks.split(",") if x.strip()]
    seg = segment_from_tracks(parse(sd), ids, stable_id(ids, start_seq if start_seq is not None else min(parse(sd)["tracks"][i]["first_seq"] for i in ids if i in parse(sd)["tracks"])), start_seq, end_seq)
    return seg or JSONResponse({"error": _i18n.t("server.review_segment.not_found")}, status_code=404)


@router.get("/api/review/file/{ds}/{ver}/{sid}/{path:path}")
async def review_file(ds: str, ver: str, sid: str, path: str, face_safe: str | None = None):
    try:
        sd = _sess_dir(ds, ver, sid)
    except FileNotFoundError:
        return JSONResponse({"error": _i18n.t("server.review_file.session_not_found")}, status_code=404)
    p = (sd / path).resolve()
    if not p.is_relative_to(sd) or not p.is_file():
        return JSONResponse({"error": _i18n.t("server.review_file.not_found")}, status_code=404)
    if FACE_BLUR is not None and p.suffix.lower() in (".jpg", ".jpeg", ".png"):   # person crops · scenes — per the face blur settings (not cached, since the same URL becomes a different image when the setting changes)
        import asyncio
        return await asyncio.to_thread(FACE_BLUR, p, face_safe)
    return FileResponse(p, headers={"Cache-Control": "max-age=3600"})


@router.post("/api/review/label")
async def review_label(req: Request):
    body = await req.json()
    sd = _sess_dir(body["ds"], body["ver"], body["sid"])
    rows, prs = _labels(sd), _pairs(sd)
    seg = body["segment"]
    old_id = seg.get("annotation_segment_id")
    if body.get("delete"):
        rows.pop(old_id, None)
        removed = [k for k, p in prs.items() if p.get("person_segment_id") == old_id]
        for k in removed:
            prs.pop(k)                                       # cancelling a label → also delete the relation ground truth of that person
        _write_jsonl(sd.parent.parent / "labels" / f"{sd.name}.jsonl", list(rows.values()))
        _write_jsonl(sd.parent.parent / "pairs" / f"{sd.name}.jsonl", list(prs.values()))
        return {"ok": True, "labeled": len(rows), "pairs_removed": len(removed)}
    tracks = [int(t) for t in seg.get("tracker_ids") or []]
    if not tracks:
        return JSONResponse({"error": _i18n.t("server.review_label.no_tracks")}, status_code=400)
    if body.get("ui_version") and body["ui_version"] != UI_VERSION:
        return JSONResponse({"error": _i18n.t("server.review_label.stale_screen", screen=str(body['ui_version']), server=str(UI_VERSION))}, status_code=409)
    confirmed = bool(old_id) and isinstance(old_id, str) and CONFIRMED_ID.fullmatch(old_id) is not None   # t<track>@<seq> (stable_id) — any other 't…' is not a confirmed id
    new_id = old_id if confirmed else stable_id(tracks, seg.get("start_seq") or 0)
    legacy = next((k for k, r in rows.items() if r.get("legacy_id") == old_id), None) if old_id and not confirmed else None
    if legacy and legacy != new_id:                          # if a save with an old number points to an already migrated label, update that label (so it does not attach to another person)
        new_id = legacy
    # F1: reject if another confirmed label on the same track overlaps in time (prevents overwriting). Only an update that comes with a confirmed id (t…) may overwrite the same id
    is_update = bool(old_id) and (confirmed or legacy is not None)
    if not is_update and new_id in rows and not body.get("allow_overlap"):
        r0 = rows[new_id]
        return JSONResponse({"error": _i18n.t("server.review_label.label_exists", label_id=str(new_id), label=str(r0.get('label')), start=str(r0.get('start_seq')), end=str(r0.get('end_seq')))}, status_code=409)
    P = parse(sd); lo = seg.get("start_seq"); hi = seg.get("end_seq")
    for k, r in rows.items():
        if k == new_id:
            continue
        for t in set(tracks) & set(r.get("tracker_ids") or []):
            rlo = r.get("start_seq") if r.get("start_seq") is not None else P["tracks"].get(t, {}).get("first_seq", -1)
            rhi = r.get("end_seq") if r.get("end_seq") is not None else P["tracks"].get(t, {}).get("last_seq", -1)
            slo = lo if lo is not None else P["tracks"].get(t, {}).get("first_seq", -1); shi = hi if hi is not None else P["tracks"].get(t, {}).get("last_seq", -1)
            if not (shi < rlo or slo > rhi) and not body.get("allow_overlap"):
                return JSONResponse({"error": _i18n.t("server.review_label.overlap", track=str(t), start=str(rlo), end=str(rhi), label_id=str(k))}, status_code=409)
    prev = rows.get(new_id) or {}
    if new_id != old_id and old_id in rows:                  # old labels saved with a proposal number → migrated to the stable id (relation ground truth follows)
        prev = rows.pop(old_id)
        for p in prs.values():
            if p.get("person_segment_id") == old_id:
                p["person_segment_id"] = new_id; p["episode_id"] = f"{new_id}-v{p['vehicle_track']}"
        prs = {p["episode_id"]: p for p in prs.values()}
    keep = {k: prev[k] for k in ("legacy_id", "proposal_params") if prev.get(k) and not seg.get(k)}
    if not (seg.get("note") or "").strip() and prev.get("note"):
        keep["note"] = prev["note"]                          # so the review note is not lost by being overwritten with an empty note
    rows[new_id] = {**seg, **keep, "annotation_segment_id": new_id, "tracker_ids": tracks, "session_id": sd.name, "reviewer": body.get("reviewer") or "user",
                    "reviewed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "label_schema_version": "1",
                    "review_status": "hold" if ("identity_mixed" in (seg.get("sub_tags") or []) and not seg.get("excluded_crops")) else "ok"}
    _write_jsonl(sd.parent.parent / "labels" / f"{sd.name}.jsonl", list(rows.values()))
    _write_jsonl(sd.parent.parent / "pairs" / f"{sd.name}.jsonl", list(prs.values()))
    return {"ok": True, "labeled": len(rows), "annotation_segment_id": new_id, "review_status": rows[new_id]["review_status"]}


@router.post("/api/review/pair")
async def review_pair(req: Request):
    body = await req.json()
    sd = _sess_dir(body["ds"], body["ver"], body["sid"])
    rows = _pairs(sd)
    ep = body["episode"]
    if body.get("delete"):
        rows.pop(ep["episode_id"], None)
    else:
        rows[ep["episode_id"]] = {**ep, "session_id": sd.name, "reviewer": body.get("reviewer") or "user", "reviewed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _write_jsonl(sd.parent.parent / "pairs" / f"{sd.name}.jsonl", list(rows.values()))
    return {"ok": True, "episodes": len(rows)}


@router.post("/api/review/migrate_ids")
async def review_migrate_ids(req: Request):
    """Move labels saved with old proposal numbers (a0001…) to stable ids (t<track>@<seq>) — to preserve the 29 pilot items (one-off). Relation ground truth too."""
    body = await req.json()
    sd = _sess_dir(body["ds"], body["ver"], body["sid"])
    rows, prs = _labels(sd), _pairs(sd)
    moved = {}
    for lid, L in list(rows.items()):
        if lid.startswith("t") or not L.get("tracker_ids"):
            continue
        nid = stable_id([int(t) for t in L["tracker_ids"]], L.get("start_seq") or 0)
        rows.pop(lid); L = {**L, "annotation_segment_id": nid, "legacy_id": lid, "proposal_params": L.get("proposal_params") or PROPOSAL_DEFAULT}
        rows[nid] = L; moved[lid] = nid
    for p in list(prs.values()):
        if p.get("person_segment_id") in moved:
            p["person_segment_id"] = moved[p["person_segment_id"]]; p["episode_id"] = f"{p['person_segment_id']}-v{p['vehicle_track']}"
    prs = {p["episode_id"]: p for p in prs.values()}
    _write_jsonl(sd.parent.parent / "labels" / f"{sd.name}.jsonl", list(rows.values()))
    _write_jsonl(sd.parent.parent / "pairs" / f"{sd.name}.jsonl", list(prs.values()))
    return {"ok": True, "moved": moved, "labels": len(rows), "pairs": len(prs)}
