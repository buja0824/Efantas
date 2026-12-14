"""
v3_dataset.py — data generator for training and evaluation

  python3 v3_dataset.py --dataset ~/efantas_events/datasets/riding/v1 --out-version g5 [--test-sources taipei1] [--split-plan PLAN.json]
  python3 v3_dataset.py --self-test            # person-id and contract-check regression on synthetic data

Input: manifest.json (sessions · split), labels/*.jsonl, pairs/*.jsonl, sessions/*/{session.json, crops.jsonl, emb/*.npz, trace.jsonl}
Output: <dataset>/derived/<out-version>/
  rows.jsonl      training/evaluation rows — (dataset_version, session_id, track_id, processed_seq, variants[3]) + label · split · person · source · weight
  emb.npz         float32 [N,3,512] in rows order (raw_frame embeddings only; the round-trip _rt is not used)
  persons.jsonl   per person (confirmed label): include/exclude reason · crop count · split
  episodes.jsonl  relation ground truth (pairs) — joined with person labels, evaluation only (the time span of the pair itself is kept too)
  split_plan.json the round's split plan (session roles · validation windows · buffers · label hashes at plan time) — reading it back with --split-plan does not recompute the boundaries
  summary.json    counts of used/excluded/conflicting/missing/contract-violating items, label and manifest hashes, encoder · settings

Rules: only rider/not_riding are training candidates · excluded_crops are excluded from every variant · review_status=hold excluded · no status excluded as 'needs normalization' ·
identity_mixed excluded by default (--include-identity-mixed includes the rest minus the excluded crops) · multi_person excluded · unknown/invalid/out_of_scope excluded ·
transition excluded · occluded/low_res/context_insufficient kept when labeled (counts recorded) · only rows with complete references (items without a record in session integrity excluded) ·
two labels claiming the same (session, track, seq) are held as a conflict · test-session rows go only to test (fails if mixed into the training output) · a per-person crop cap (--cap) and weight 1/n.

Additional rules:
  Person id: (session_id, annotation_segment_id) — person_id = "<session>:<annotation_segment_id>". The same annotation id in different sessions does not get mixed.
  Contract checks: label time ↔ trace time (--pts-tol), crop (track, seq) ↔ trace seen, crop time ↔ trace time, JPEG header, embedding meta (engine sha · card · preprocessing · size) ↔ session encoder ↔ the dataset's expected encoder.
      Violations are excluded and recorded by reason. A person with no valid row gets included=False (no_valid_rows).
  Test sources: --test-sources names this round's test sources. A source that is test in the manifest but not in the list is set to 'exposed' (already exposed to candidate selection), and no rows or episodes are made for it.
  Fixed split plan: split_plan.json is written first (or read with --split-plan) and the generator uses its boundaries. Boundaries do not move by themselves when labels grow.
"""
import argparse
import hashlib
import json
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from tasks import i18n  # standard-library-only module (a CLI tool and a train_job subprocess: it speaks the source language)

VARIANTS = ["c0.2_0.3", "c0.3_0.5", "c0.5_0.8"]
TRAIN_LABELS = {"rider", "not_riding"}
ENC_KEYS = ("engine_sha256", "encoder_card", "preprocess", "image_size")


def _read_jsonl(p: Path) -> list:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else None


def load_session(sd: Path) -> dict:
    sess = json.loads((sd / "session.json").read_text(encoding="utf-8"))
    recs = {r["crop"]: r for r in _read_jsonl(sd / "crops.jsonl")}
    integ = sess.get("integrity") or {}
    bad_files = set(integ.get("files_without_record") or []) | set(integ.get("records_without_file") or [])
    seq_pts, riding_geo, near_geo, seen = {}, defaultdict(set), defaultdict(dict), {}   # seen[(seq, track)] = pts (people actually present in the trace)
    with open(sd / "trace.jsonl", encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            j = json.loads(ln); s_ = j["processed_seq"]; seq_pts[s_] = j.get("pts")
            for t in (j.get("seen") or {}).get("persons", []):
                seen[(s_, t["track"])] = j.get("pts")
            rel = j.get("rel") or {}
            for t in rel.get("riding_excluded") or []:
                riding_geo[s_].add(t)
            for c in rel.get("candidates") or []:
                near_geo[s_][(c["p"], c["v"])] = bool(c.get("near"))
    return {"sess": sess, "recs": recs, "bad_files": bad_files, "seq_pts": seq_pts, "riding_geo": riding_geo, "near_geo": near_geo, "seen": seen,
            "encoder": sess.get("encoder") or {}}


def _is_jpeg(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(2) == b"\xff\xd8"
    except OSError:
        return False


def plan_roles(man: dict, test_sources: list | None) -> dict:
    """Session → role. If the manifest split is test but the source is not in --test-sources, exposed (left out of this round's test)."""
    roles = {}
    tests_in_manifest = sorted({s["source_id"] for s in man["sessions"] if s["split"] == "test"})
    if test_sources is None:
        test_sources = tests_in_manifest
    for s in man["sessions"]:
        if s["split"] == "test":
            roles[s["session_id"]] = "test" if s["source_id"] in test_sources else "exposed"
        else:
            roles[s["session_id"]] = s["split"]
    return {"roles": roles, "test_sources": list(test_sources), "manifest_test_sources": tests_in_manifest}


def generate(ds: Path, out: Path, a) -> dict:
    man = json.loads((ds / "manifest.json").read_text(encoding="utf-8"))
    split_of = {s["session_id"]: s for s in man["sessions"]}
    counts, reasons, row_reasons = Counter(), Counter(), Counter()
    rows, persons, episodes, embs = [], [], [], []
    claims, conflicts = {}, set()                          # (session, track, seq) → person id (conflict detection)
    # ── split plan (fixed boundaries · test sources): read it or make a new one ──
    plan_path = Path(a.split_plan).expanduser() if a.split_plan else None
    if plan_path:
        plan = json.loads(plan_path.read_text(encoding="utf-8")); plan["loaded_from"] = str(plan_path)
        if a.test_sources:                                   # only the roles are new (e.g. kl1 test → moved to development). The windows from the plan are used as is
            rl = plan_roles(man, [s.strip() for s in a.test_sources.split(",")])
            plan["roles"], plan["test_sources"], plan["manifest_test_sources"] = rl["roles"], rl["test_sources"], rl["manifest_test_sources"]
            plan.setdefault("history", []).append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "roles_from": "manifest+--test-sources", "windows_from": str(plan_path)})
    else:
        rl = plan_roles(man, [s.strip() for s in a.test_sources.split(",")] if a.test_sources else None)
        plan = {"created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "roles": rl["roles"], "test_sources": rl["test_sources"], "manifest_test_sources": rl["manifest_test_sources"],
                "val_mode": a.val_mode, "val_frac": a.val_frac, "val_buffer_s": a.val_buffer_s, "windows": {},
                "labels_sha_at_plan": {p.stem: _sha(p) for p in sorted((ds / "labels").glob("*.jsonl"))},
                "same_source_sessions": {src: sorted(s["session_id"] for s in man["sessions"] if s["source_id"] == src)
                                         for src in {s["source_id"] for s in man["sessions"]} if sum(1 for s in man["sessions"] if s["source_id"] == src) > 1},
                "note": i18n.t("v3_dataset.generate.plan_note")}
    roles = plan["roles"]
    # the role of a session not in the plan (collected after the plan was made) is decided here and **recorded in the plan**.
    # building rows accepted it via roles.get(sid, manifest) while the test-source assertion looked up roles[sid] directly and raised KeyError,
    # and the assertion text (v3_dataset.generate.test_rows_in_training: test-session rows mixed into a training split) read like a data violation.
    # the rule is the same as plan_roles but more conservative: even if the manifest says test, a source not in the plan's test_sources is
    # exposed — this round's test set changes only when the plan is remade.
    absent = []
    for s_ in man["sessions"]:
        sid_ = s_["session_id"]
        if sid_ in roles:
            continue
        if s_["split"] == "test":
            roles[sid_] = "test" if s_["source_id"] in (plan.get("test_sources") or []) else "exposed"
            if roles[sid_] == "exposed":
                print(i18n.t("v3_dataset.generate.unplanned_test_session", session=str(sid_), source=str(s_['source_id'])), file=sys.stderr)
        else:
            roles[sid_] = s_["split"]
        absent.append({"session_id": sid_, "source_id": s_["source_id"], "manifest_split": s_["split"], "role": roles[sid_]})
    if absent and plan_path:
        plan.setdefault("history", []).append({"at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                               "roles_added_for_sessions_absent_from_plan": absent})
    if len(plan.get("test_sources") or []) > 1:
        print(i18n.t("v3_dataset.generate.several_test_sources", sources=str(plan['test_sources'])), file=sys.stderr)
    # ── the dataset's expected encoder (contract check) ──
    expected_enc = None
    for lf in sorted((ds / "labels").glob("*.jsonl")):
        sid = lf.stem
        if sid not in split_of:
            n = len(_read_jsonl(lf)); counts["labels_unregistered_session"] += n; reasons[f"unregistered:{sid}"] += n; continue
        sd = ds / "sessions" / sid
        if not (sd / "trace.jsonl").exists():
            continue
        S = load_session(sd); meta = split_of[sid]; source = meta["source_id"]; role = roles.get(sid, meta["split"]); split = role
        enc = S["encoder"]
        if a.encoder_sha:
            expected_enc = expected_enc or {"engine_sha256": a.encoder_sha}
        elif expected_enc is None and enc.get("engine_sha256"):
            expected_enc = {k: enc.get(k) for k in ENC_KEYS}
        enc_session_ok = bool(enc.get("engine_sha256")) and (expected_enc is None or enc.get("engine_sha256") == expected_enc.get("engine_sha256"))
        pts_all = [p for p in S["seq_pts"].values() if p is not None]
        t0, t1 = (min(pts_all), max(pts_all)) if pts_all else (0.0, 0.0)
        labels = _read_jsonl(lf); pairs = _read_jsonl(ds / "pairs" / f"{sid}.jsonl")
        val_lo, val_hi = None, None                          # validation time window [val_lo, val_hi] (train sessions only)
        if split == "train":
            if plan_path and sid in plan.get("windows", {}):
                w = plan["windows"][sid]["validation_window_pts"]; val_lo, val_hi = (w or [None, None])
            else:                                            # a new train session not in the plan (e.g. the moved kl1) gets its window decided now and recorded in the plan
                if a.val_mode == "time":
                    val_lo, val_hi = t1 - (t1 - t0) * a.val_frac, t1
                else:                                        # count: take the first val_frac of labeled training-candidate people in time order → up to the end time of the last of them is the validation window
                    cand_p = sorted([(L.get("start_pts"), L.get("end_pts")) for L in labels if L["label"] in TRAIN_LABELS and L.get("start_pts") is not None], key=lambda x: x[0])
                    nval = int(round(len(cand_p) * a.val_frac))
                    if nval >= 1:
                        val_lo, val_hi = t0, max(e for _, e in cand_p[:nval])
                plan.setdefault("windows", {})[sid] = {"source_id": source, "policy": meta.get("split_policy"), "pts_range": [t0, t1], "validation_window_pts": [val_lo, val_hi],
                                                       "buffer_s": a.val_buffer_s, "mode": a.val_mode, **({"added_at": time.strftime("%Y-%m-%d %H:%M:%S")} if plan_path else {})}
        buffer_s = plan.get("val_buffer_s", a.val_buffer_s)
        for L in labels:
            aid = L["annotation_segment_id"]; pid = f"{sid}:{aid}"; counts["labels"] += 1     # person id including the session
            tags = set(L.get("sub_tags") or []); tracks = [int(t) for t in L.get("tracker_ids") or []]
            lo, hi = L.get("start_seq"), L.get("end_seq")
            rec_person = {"person_id": pid, "annotation_segment_id": aid, "session_id": sid, "source_id": source, "label": L["label"], "tags": sorted(tags), "visibility": L.get("visibility"),
                          "tracks": tracks, "start_seq": lo, "end_seq": hi, "start_pts": L.get("start_pts"), "end_pts": L.get("end_pts"), "review_status": L.get("review_status"),
                          "reviewer": L.get("reviewer")}
            # ── per-person include/exclude ──
            excl = None
            if role == "exposed": excl = "exposed_source"
            elif role == "eval": excl = "eval_only"                # evaluation-only session — put into none of training, validation or test
            elif not enc_session_ok: excl = "encoder_session_mismatch"
            elif L.get("review_status") is None: excl = "schema_normalize_needed"
            elif L.get("review_status") == "hold": excl = "hold"
            elif L["label"] not in TRAIN_LABELS: excl = f"label:{L['label']}"
            elif "out_of_scope" in tags: excl = "out_of_scope"
            elif "multi_person" in tags: excl = "multi_person"
            elif "transition" in tags: excl = "transition"
            elif "identity_mixed" in tags and not a.include_identity_mixed: excl = "identity_mixed"
            elif lo is None or hi is None: excl = "no_seq_range"
            elif lo not in S["seq_pts"] or hi not in S["seq_pts"]: excl = "seq_not_in_trace"
            elif L.get("start_pts") is None or L.get("end_pts") is None: excl = "no_pts"
            elif (S["seq_pts"][lo] is not None and abs(S["seq_pts"][lo] - L["start_pts"]) > a.pts_tol) or (S["seq_pts"][hi] is not None and abs(S["seq_pts"][hi] - L["end_pts"]) > a.pts_tol):
                excl = "pts_mismatch"                        # contract check: the label time differs from the time of that seq in the trace
            # split assignment (train sessions split into train/validation by time; excluded if overlapping a buffer)
            row_split = split
            if excl is None and split == "train":
                sp, ep = L.get("start_pts"), L.get("end_pts")
                if val_lo is None: row_split = "train"
                elif sp >= val_lo - 1e-6 and ep <= val_hi - buffer_s: row_split = "validation"
                elif sp >= val_hi + buffer_s or ep <= val_lo - buffer_s: row_split = "train"
                else: excl = "split_buffer"
            for t_ in ("occluded", "low_res", "context_insufficient"):
                if t_ in tags: counts[f"tag_kept:{t_}"] += 1
            if excl:
                reasons[excl] += 1; rec_person.update({"included": False, "reason": excl, "split": row_split}); persons.append(rec_person); continue
            # ── row generation: records in tracker_ids ∩ [lo, hi], excluded crops · integrity exclusions · complete references · contract checks ──
            excluded = set(L.get("excluded_crops") or [])
            cand = [r for r in S["recs"].values() if r["track"] in tracks and lo <= r["processed_seq"] <= hi]
            n_excl_crop = sum(1 for r in cand if r["crop"] in excluded); cand = [r for r in cand if r["crop"] not in excluded]
            n_raw = len(cand); ok = []
            for r in cand:
                why = None
                if r["crop"] in S["bad_files"]: why = "integrity_excluded"
                elif not r.get("emb") or not (sd / r["emb"]).exists(): why = "emb_missing"
                elif not (sd / r["crop"]).exists(): why = "crop_missing"
                elif (r["processed_seq"], r["track"]) not in S["seen"]: why = "crop_not_in_trace"
                elif r.get("pts") is not None and S["seen"][(r["processed_seq"], r["track"])] is not None and abs(S["seen"][(r["processed_seq"], r["track"])] - r["pts"]) > a.pts_tol: why = "crop_pts_mismatch"
                elif not _is_jpeg(sd / r["crop"]): why = "crop_not_jpeg"
                if why:
                    row_reasons[why] += 1
                else:
                    ok.append(r)
            cand = ok
            # conflict: another person already claimed the same (session, track, seq)
            conf = [r for r in cand if claims.get((sid, r["track"], r["processed_seq"]), pid) != pid]
            if conf:
                conflicts.add(pid); conflicts.update(claims[(sid, r["track"], r["processed_seq"])] for r in conf)
            for r in cand:
                claims.setdefault((sid, r["track"], r["processed_seq"]), pid)
            cand.sort(key=lambda r: r["processed_seq"])
            if len(cand) > a.cap:
                cand = [cand[int(k * (len(cand) - 1) / (a.cap - 1))] for k in range(a.cap)]
            valid = []
            for r in cand:
                z = np.load(str(sd / r["emb"])); e = z["emb"].astype(np.float32); m = json.loads(str(z["meta"]))
                if e.shape != (3, 512) or m.get("source") != "raw_frame" or m.get("variants") != VARIANTS:
                    row_reasons["emb_contract"] += 1; continue
                if any(m.get(k) != enc.get(k) for k in ENC_KEYS) or (expected_enc and m.get("engine_sha256") != expected_enc.get("engine_sha256")):
                    row_reasons["encoder_row_mismatch"] += 1; continue      # contract check: the encoder in the embedding meta differs from what the session/dataset expects
                valid.append((r, e))
            if not valid:
                why = "no_crops" if n_raw == 0 else "no_valid_rows"      # no records at all vs records that all failed the contract checks
                reasons[why] += 1; rec_person.update({"included": False, "reason": why, "split": row_split, "excluded_crops": n_excl_crop}); persons.append(rec_person); continue
            w = 1.0 / len(valid)
            for r, e in valid:
                rows.append({"dataset_version": ds.name, "session_id": sid, "source_id": source, "track_id": r["track"], "processed_seq": r["processed_seq"], "pts": r.get("pts"),
                             "variants": VARIANTS, "crop": r["crop"], "emb": r["emb"], "person_id": pid, "annotation_segment_id": aid, "label": L["label"], "split": row_split, "weight": w,
                             "tags": sorted(tags), "visibility": L.get("visibility"),
                             "geo_riding": r["track"] in S["riding_geo"].get(r["processed_seq"], set())})
                embs.append(e)
            rec_person.update({"included": True, "split": row_split, "n_crops": len(valid), "excluded_crops": n_excl_crop}); persons.append(rec_person); counts["persons_included"] += 1
        # ── relation ground truth (evaluation only) — the time span of the pair itself is kept too (replay evaluation input) ──
        if role not in ("exposed", "eval"):
            lab_by = {L["annotation_segment_id"]: L for L in labels}
            for P_ in pairs:
                L = lab_by.get(P_.get("person_segment_id"))
                if not L:
                    reasons["episode_without_label"] += 1; continue
                episodes.append({"episode_id": f"{sid}:{P_['episode_id']}", "session_id": sid, "source_id": source, "split": split, "person_id": f"{sid}:{L['annotation_segment_id']}",
                                 "annotation_segment_id": L["annotation_segment_id"], "person_label": L["label"], "person_status": L.get("review_status"), "tracks": L.get("tracker_ids"),
                                 "vehicle_track": P_["vehicle_track"], "start_seq": L.get("start_seq"), "end_seq": L.get("end_seq"),
                                 "person_start_pts": L.get("start_pts"), "person_end_pts": L.get("end_pts"), "pair_start_pts": P_.get("start_pts"), "pair_end_pts": P_.get("end_pts"),
                                 "truth": P_["truth"], "manual": bool(P_.get("manual")), "reviewer": P_.get("reviewer"),
                                 "evidence_pts": P_.get("evidence_pts"), "span_pts": P_.get("span_pts"),
                                 "time_basis": "span" if P_.get("span_pts") else ("evidence" if P_.get("evidence_pts") else "person_range")})
        else:
            reasons["episodes_exposed_source"] += len(pairs)
    # conflict hold: remove the rows of the people involved
    if conflicts:
        rows = [r for r in rows if r["person_id"] not in conflicts]
        for p in persons:
            if p["person_id"] in conflicts and p.get("included"):
                p["included"] = False; p["reason"] = "conflict"; counts["persons_included"] -= 1; reasons["conflict"] += 1
    # the split of relation ground truth follows the assignment of the person (label), not the session split — so the validation relation evaluation is not empty. Looked up by the person id including the session
    p_split = {p["person_id"]: p.get("split") for p in persons}
    p_inc = {p["person_id"]: bool(p.get("included")) for p in persons}
    for e in episodes:
        e["split"] = p_split.get(e["person_id"], e["split"]); e["person_included"] = p_inc.get(e["person_id"], False)
    # fail if test rows get mixed into a training split (both rows and episodes)
    assert not any(r["split"] == "test" and roles[r["session_id"]] != "test" for r in rows)
    assert not any(roles[r["session_id"]] == "test" and r["split"] != "test" for r in rows), i18n.t("v3_dataset.generate.test_rows_in_training")
    assert not any(roles[e["session_id"]] == "test" and e["split"] != "test" for e in episodes), i18n.t("v3_dataset.generate.test_episodes_in_training")
    assert not any(e["split"] == "test" and roles[e["session_id"]] != "test" for e in episodes), i18n.t("v3_dataset.generate.training_episodes_in_test")
    embs_arr = np.stack(embs).astype(np.float32) if embs else np.zeros((0, 3, 512), np.float32)
    assert len(rows) == len(embs_arr), (len(rows), len(embs_arr))
    out.mkdir(parents=True, exist_ok=True)
    (out / "rows.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    np.savez(str(out / "emb.npz"), emb=embs_arr, variants=np.array(VARIANTS))
    (out / "persons.jsonl").write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in persons), encoding="utf-8")
    (out / "episodes.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in episodes), encoding="utf-8")
    (out / "split_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "split_ranges.json").write_text(json.dumps(plan.get("windows", {}), ensure_ascii=False, indent=1), encoding="utf-8")   # compatibility with the old name
    by_split = Counter((r["split"], r["label"]) for r in rows)
    persons_by = Counter((p["split"], p["label"]) for p in persons if p.get("included"))
    sources_by = {sp: sorted({p["source_id"] for p in persons if p.get("included") and p["split"] == sp}) for sp in ("train", "validation", "test")}
    summary = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "dataset": str(ds), "out_version": out.name,
               "config": {"val_frac": a.val_frac, "val_mode": a.val_mode, "val_buffer_s": a.val_buffer_s, "cap": a.cap, "include_identity_mixed": a.include_identity_mixed,
                          "pts_tol": a.pts_tol, "variants": VARIANTS, "train_labels": sorted(TRAIN_LABELS), "split_plan": plan.get("loaded_from") or "generated",
                          "test_sources": plan.get("test_sources"), "roles": roles},
               "inputs": {"manifest_sha": _sha(ds / "manifest.json"), "labels_sha": {p.stem: _sha(p) for p in sorted((ds / "labels").glob("*.jsonl"))}, "pairs_sha": {p.stem: _sha(p) for p in sorted((ds / "pairs").glob("*.jsonl"))}},
               "encoder": {"expected": expected_enc, "sessions": {sid: json.loads((ds / "sessions" / sid / "session.json").read_text(encoding="utf-8")).get("encoder") for sid in split_of if (ds / "sessions" / sid / "session.json").exists()}},
               "counts": {"labels": counts["labels"], "labels_unregistered_session": counts["labels_unregistered_session"], "persons_included": counts["persons_included"],
                          "rows": len(rows), "episodes": len(episodes), "conflicts": len(conflicts), "excluded_by_reason": dict(reasons), "rows_excluded_by_reason": dict(row_reasons),
                          "rows_by_split_label": {f"{k[0]}/{k[1]}": v for k, v in sorted(by_split.items())},
                          "persons_by_split_label": {f"{k[0]}/{k[1]}": v for k, v in sorted(persons_by.items())}, "sources_by_split": sources_by,
                          "tags_kept": {k.split(":")[1]: v for k, v in counts.items() if k.startswith("tag_kept:")}}}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


# ── synthetic data regression (person id · contract checks) ──────────────────────────────────────────────────────────────────────────────────────────
def _write_synth(root: Path):
    """Puts labels + pairs with the same annotation id 't1@1' into sessions A (train) and B (test), and mixes contract-violating rows/labels into B as well."""
    from PIL import Image
    enc = {"encoder_card": "hf:test", "engine": "test.engine", "engine_sha256": "abc123", "preprocess": "clip_u8", "image_size": 224}
    man = {"task": "riding", "split_policy": "within_source_development", "sessions": [
        {"session_id": "A", "source_id": "srcA", "split": "train", "split_policy": "within_source_development"},
        {"session_id": "B", "source_id": "srcB", "split": "test", "split_policy": "source_disjoint"},
        {"session_id": "C", "source_id": "srcC", "split": "test", "split_policy": "source_disjoint"}]}
    (root / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    for sid in ("A", "B", "C"):
        sd = root / "sessions" / sid; (sd / "crops").mkdir(parents=True); (sd / "emb").mkdir()
        (sd / "session.json").write_text(json.dumps({"session_id": sid, "encoder": enc}), encoding="utf-8")
        lines, recs = [], []
        for seq in range(1, 31):
            pts = seq / 10.0
            lines.append({"processed_seq": seq, "pts": pts, "seen": {"persons": [{"track": 1, "bbox": [0, 0, 10, 20]}] + ([{"track": 2, "bbox": [0, 0, 10, 20]}] if seq <= 5 else [])}, "rel": {}})
        (sd / "trace.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
        def crop(track, seq, sha=enc["engine_sha256"], pts=None):
            name = f"{track}_{seq}"; Image.new("RGB", (8, 8)).save(sd / "crops" / f"{name}.jpg", "JPEG")
            e = np.random.rand(3, 512).astype(np.float32); e /= np.linalg.norm(e, axis=1, keepdims=True)
            m = {**enc, "engine_sha256": sha, "variants": VARIANTS, "source": "raw_frame", "normalized": True}
            np.savez(str(sd / "emb" / f"{name}.npz"), emb=e.astype(np.float16), meta=json.dumps(m))
            recs.append({"track": track, "type": "person", "processed_seq": seq, "pts": pts if pts is not None else seq / 10.0, "crop": f"crops/{name}.jpg", "emb": f"emb/{name}.npz"})
        for seq in (2, 4, 6, 8):
            crop(1, seq)
        if sid == "B":
            crop(1, 10, sha="WRONG")                          # a row with an encoder mismatch
            crop(1, 12, pts=99.0)                             # a row with a crop time mismatch
            crop(9, 3)                                        # a crop of a track that is not in the trace
        (sd / "crops.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        labels = [{"annotation_segment_id": "t1@1", "tracker_ids": [1], "start_seq": 1, "end_seq": 30, "start_pts": 0.1, "end_pts": 3.0, "label": "rider" if sid != "A" else "not_riding",
                   "sub_tags": [], "visibility": "visible", "review_status": "ok", "reviewer": "user"}]
        if sid == "B":
            labels.append({"annotation_segment_id": "t9@3", "tracker_ids": [9], "start_seq": 3, "end_seq": 5, "start_pts": 0.3, "end_pts": 0.5, "label": "rider", "sub_tags": [], "visibility": "visible", "review_status": "ok"})
            labels.append({"annotation_segment_id": "t2@1", "tracker_ids": [2], "start_seq": 1, "end_seq": 5, "start_pts": 50.0, "end_pts": 55.0, "label": "rider", "sub_tags": [], "visibility": "visible", "review_status": "ok"})  # time mismatch
        (root / "labels").mkdir(exist_ok=True); (root / "pairs").mkdir(exist_ok=True)
        (root / "labels" / f"{sid}.jsonl").write_text("".join(json.dumps(l) + "\n" for l in labels), encoding="utf-8")
        (root / "pairs" / f"{sid}.jsonl").write_text(json.dumps({"episode_id": "t1@1-v5", "person_segment_id": "t1@1", "vehicle_track": 5, "start_pts": 0.5, "end_pts": 2.0, "truth": "near"}) + "\n", encoding="utf-8")


def self_test():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "ds"; root.mkdir(); _write_synth(root)
        a = argparse.Namespace(val_frac=0.0, val_mode="count", val_buffer_s=3.0, cap=8, include_identity_mixed=False, pts_tol=0.2, split_plan=None, test_sources="srcB", encoder_sha=None)
        s = generate(root, root / "derived" / "t", a)
        rows = _read_jsonl(root / "derived" / "t" / "rows.jsonl"); eps = _read_jsonl(root / "derived" / "t" / "episodes.jsonl"); ps = _read_jsonl(root / "derived" / "t" / "persons.jsonl")
        # person id: the same annotation id is independent per session — the split of rows and episodes follows the session role
        assert {r["person_id"] for r in rows} == {"A:t1@1", "B:t1@1"}, {r["person_id"] for r in rows}
        assert {(e["person_id"], e["split"]) for e in eps} == {("A:t1@1", "train"), ("B:t1@1", "test")}, eps
        assert all(e["person_included"] for e in eps)
        # test sources: test source C in the manifest is not in --test-sources, so exposed → no rows or episodes
        assert not any(r["session_id"] == "C" for r in rows) and not any(e["session_id"] == "C" for e in eps)
        assert next(p for p in ps if p["session_id"] == "C")["reason"] == "exposed_source"
        # contract checks: rows with encoder or crop-time mismatches excluded, a label on a track not in the trace has no valid row, label time mismatches excluded
        rr = s["counts"]["rows_excluded_by_reason"]; er = s["counts"]["excluded_by_reason"]
        assert rr.get("encoder_row_mismatch") == 1 and rr.get("crop_pts_mismatch") == 1 and rr.get("crop_not_in_trace") == 1, rr
        assert next(p for p in ps if p["person_id"] == "B:t9@3")["reason"] == "no_valid_rows"
        assert next(p for p in ps if p["person_id"] == "B:t2@1")["reason"] == "pts_mismatch", er
        assert sum(1 for r in rows if r["person_id"] == "B:t1@1") == 4
        # fixed split plan: reusing split_plan — same result
        s2 = generate(root, root / "derived" / "t2", argparse.Namespace(**{**vars(a), "split_plan": str(root / "derived" / "t" / "split_plan.json")}))
        assert s2["counts"]["rows"] == s["counts"]["rows"] and s2["config"]["split_plan"] != "generated"
        # sessions collected after the plan: train is accepted and recorded in the plan; test is not silently added as a new test
        import shutil
        for sid_ in ("D", "E"):
            shutil.copytree(root / "sessions" / "A", root / "sessions" / sid_)
            shutil.copy(root / "labels" / "A.jsonl", root / "labels" / f"{sid_}.jsonl"); shutil.copy(root / "pairs" / "A.jsonl", root / "pairs" / f"{sid_}.jsonl")
        man_ = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        shutil.copytree(root / "sessions" / "A", root / "sessions" / "F"); shutil.copy(root / "labels" / "A.jsonl", root / "labels" / "F.jsonl"); shutil.copy(root / "pairs" / "A.jsonl", root / "pairs" / "F.jsonl")
        man_["sessions"] += [{"session_id": "D", "source_id": "srcD", "split": "train", "split_policy": "within_source_development"},
                             {"session_id": "E", "source_id": "srcE", "split": "test", "split_policy": "source_disjoint"},
                             {"session_id": "F", "source_id": "srcF", "split": "eval", "split_policy": "source_disjoint"}]
        (root / "manifest.json").write_text(json.dumps(man_), encoding="utf-8")
        s3 = generate(root, root / "derived" / "t3", argparse.Namespace(**{**vars(a), "split_plan": str(root / "derived" / "t" / "split_plan.json"), "test_sources": None}))
        rows3 = _read_jsonl(root / "derived" / "t3" / "rows.jsonl"); plan3 = json.loads((root / "derived" / "t3" / "split_plan.json").read_text(encoding="utf-8"))
        assert any(r["session_id"] == "D" and r["split"] == "train" for r in rows3), "a train session not in the plan did not come in"
        assert plan3["roles"]["D"] == "train" and plan3["roles"]["E"] == "exposed", plan3["roles"]
        assert not any(r["session_id"] == "E" for r in rows3), "a test session not in the plan went into the new test"
        assert any("roles_added_for_sessions_absent_from_plan" in h for h in plan3.get("history", [])), "nothing was recorded in the plan"
        assert s3["counts"]["rows"] > s2["counts"]["rows"], (s3["counts"]["rows"], s2["counts"]["rows"])
        # an evaluation-only (eval) session goes into no training rows or episodes, and its reason stays eval_only
        ps3 = _read_jsonl(root / "derived" / "t3" / "persons.jsonl"); eps3 = _read_jsonl(root / "derived" / "t3" / "episodes.jsonl")
        assert not any(r["session_id"] == "F" for r in rows3) and not any(e["session_id"] == "F" for e in eps3), "an eval session went into the dataset"
        assert next(p for p in ps3 if p["session_id"] == "F")["reason"] == "eval_only", [p for p in ps3 if p["session_id"] == "F"]
        print("self-test ok:", json.dumps({"rows": s["counts"]["rows"], "persons": s["counts"]["persons_by_split_label"], "row_excl": rr, "person_excl": er}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(Path.home() / "efantas_events" / "datasets" / "riding" / "v1"))
    ap.add_argument("--out-version", default="g1")
    ap.add_argument("--val-frac", type=float, default=0.3, help="validation share per train session (count mode: by number of labeled people, time mode: by the later part of the session's time)")
    ap.add_argument("--val-mode", choices=["count", "time"], default="count", help="count = within a session, the earliest 30%% of labeled people in time order go to validation (labels are concentrated at the start of sessions), time = a share of the later time")
    ap.add_argument("--val-buffer-s", type=float, default=3.0, help="train/validation boundary buffer (seconds) — people who straddle it are excluded")
    ap.add_argument("--cap", type=int, default=8, help="crop cap per person (evenly spaced), weight 1/n")
    ap.add_argument("--include-identity-mixed", action="store_true")
    ap.add_argument("--pts-tol", type=float, default=0.2, help="allowed difference (seconds) between label/crop times and trace times (contract check)")
    ap.add_argument("--split-plan", default=None, help="fixed split plan file (split_plan.json of an earlier derivation) — when given, boundaries and roles are not recomputed")
    ap.add_argument("--test-sources", default=None, help="this round's test source ids (comma-separated) — a source that is test in the manifest but not listed here is excluded as exposed")
    ap.add_argument("--encoder-sha", default=None, help="expected engine sha256 — default: the first session's value")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test(); return
    ds = Path(a.dataset).expanduser(); out = ds / "derived" / a.out_version
    s = generate(ds, out, a)
    print(json.dumps(s["counts"], ensure_ascii=False, indent=1)); print("→", out)


if __name__ == "__main__":
    main()
