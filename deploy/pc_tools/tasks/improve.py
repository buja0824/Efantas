"""Improving 'unknown' results — an optional job run only when the user chooses it.

Principles
- Improvements that cost time · tokens are **never run automatically**. When a run result has 'unknown' items, only the available methods and their estimated cost · basis are shown.
- The original run result (run) is not changed. The improvement result is kept separately as an 'improvement record' (improvement) stating which method changed what.
- Methods that send images outside start only with explicit consent (consent.external_send=true) and **the quote the user saw (quote_id)**.
  Quote = provider · model · targets · estimated cost. If any of them changes between lookup and start, 409 quote_changed asks for confirmation again.
  The actual calls use the connection fixed at start (settings are not re-read during the run).
- How much each method is trusted is based on the improvement trial records (calibration/improvement_trials.json):
  the external VLM's 'yes' has high precision (measured 1.0) and its 'no' low (0.56) — only 'yes' is taken into account and applied as true; 'no' is not applied.

Methods
  vlm_verify   sends object crops of 'unknown' attribute conditions to the external VLM (the server's external LLM setting) for confirmation — token cost
  user_review  the user marks each object as right/wrong → collected as this server's calibration data — human time
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from . import contract, device, i18n
from .logic import UNKNOWN, evaluate_match

TRIALS = Path(__file__).resolve().parent / "calibration" / "improvement_trials.json"
IMPROVABLE = ("attribute_unreliable", "attribute_low_confidence")
USER_REVIEW_REMEASURE = 20
DEFAULT_PER_CALL = {"cost_usd": 0.0013, "seconds": 3.0}          # estimate when there is no basis (Gemini 3.6 Flash trial: 0.00121 $/call · 2.7 s/call)


class ImproveError(Exception):
    def __init__(self, code, message, status=400, details=None):
        self.msg, message = i18n.split(message)                    # text, or an id with values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _quote(obj) -> str:
    """Quote id = the full sha256 of the quote content (64 characters) — the app checks it as 64 hex characters"""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _trials() -> list:
    try:
        return json.loads(TRIALS.read_text(encoding="utf-8")).get("trials") or []
    except (OSError, ValueError):
        return []


def _attr_node(plan: dict):
    return next((n for n in plan["nodes"] if n["block"] in ("attribute.clip", "attribute.color")), None)


def _groups(node: dict) -> dict:
    from . import attributes
    return attributes.node_groups(node["params"])[0]


def claim_for(cond: dict, node: dict) -> str:
    """Turns the parts of a condition (group · label) into a VLM question sentence. Gate parts such as whether something is worn are dropped when another part already covers them."""
    from .vlm_verify import statement
    groups = _groups(node)
    pos = [pt for pt in cond["parts"] if not pt["negate"]]
    parts = pos or cond["parts"]
    out = []
    for pt in parts:
        g = groups.get(pt["group"]) or {}
        s = statement(g.get("template") or "a photo of a {}", pt["label"])
        out.append(("not: " + s) if pt["negate"] else s)
    claim = " and ".join(out)
    return ("NOT (" + claim + ")") if cond.get("operator") == "not_equals" else claim


def part_labels(parts: list, operator: str, answer: str) -> list:
    """The user's answer (right/wrong for the whole original condition) → answers per reference label.
    - For a not_equals condition the user answered 'is not …', so it is flipped toward the reference label.
    - If the condition is true, every part is determined (positive parts are true, negated parts mean that label is false).
    - If the condition is false, parts are determined only when there is one part. When an AND of several parts is false, we do not know which part is false → no label answers are made."""
    truth = (answer == "yes") != (operator == "not_equals")
    if truth:
        return [{"group": p["group"], "label": p["label"], "value": not p["negate"]} for p in parts]
    if len(parts) == 1:
        p = parts[0]
        return [{"group": p["group"], "label": p["label"], "value": p["negate"]}]
    return []


def unknown_targets(run: dict, plan: dict) -> list:
    """Improvement targets: (object, condition) pairs whose attribute condition is 'unknown' because of verdict reliability · insufficient confidence. Occlusion · missing region are excluded, since improving them leaves nothing to look at."""
    node = _attr_node(plan)
    if node is None:
        return []
    items = ((run.get("result") or {}).get("data") or {}).get("items") or []
    conds = {c["condition_id"]: c for c in node["params"]["conditions"]}
    dets = {it["object_ref"]["object_id"]: it for it in items if it["kind"] == "detection"}
    out = []
    for it in items:
        if it["kind"] == "attribute" and it.get("truth") == UNKNOWN and it.get("reason_code") in IMPROVABLE and it["condition_id"] in conds:
            oid = it["object_ref"]["object_id"]
            d = dets.get(oid) or {}
            out.append({"object_id": oid, "condition_id": it["condition_id"], "attribute": it.get("attribute"),
                        "value": conds[it["condition_id"]]["value"], "operator": conds[it["condition_id"]]["operator"],
                        "reason_code": it["reason_code"], "object_ref": it["object_ref"], "frame_ref": d.get("frame_ref"), "bbox": d.get("bbox"),
                        "crop_uri": f"/api/v1/runs/{run['run_id']}/objects/{oid}/crop.jpg" if d else None})
    return out


def _vlm_backend():
    import safety_chat as sc
    if not (sc.EXT_URL and sc.EXT_KEY):
        return None, i18n.Msg("improve.external.no_key")
    import llm_router
    if llm_router.provider_of(sc.EXT_URL) == "custom":
        return None, i18n.Msg("improve.external.custom_unverified")
    return (sc.LABEL_EXT, sc.EXT_URL, sc.EXT_KEY, sc.EXT_MODEL), None


def _trial_for(model: str | None):
    ts = [t for t in _trials() if t.get("direction") == "external_vlm" and (model is None or t.get("model") == model)]
    return ts[-1] if ts else None


def _key_fp(key: str | None) -> str | None:
    return hashlib.sha256(key.encode()).hexdigest()[:8] if key else None


def options(svc, run_id: str) -> dict:
    """Options of GET …/improvements — the sentences are rendered in the requested language."""
    return i18n.resolve(_options(svc, run_id))


def _options(svc, run_id: str) -> dict:
    """The inside of options — returns the sentences still as ids and values (i18n.Msg) (used to raise the reason a method is unavailable as an error, or to write the quote into the job record)."""
    run = svc.get_run(run_id)
    plan, _ = svc.store.get_plan(run["plan_id"], run["plan_revision"])
    base = {"run_id": run_id, "server_instance_id": svc.sid, "records": svc.list_improvements(run_id)}
    if run["state"] != "succeeded" or plan is None:
        return {**base, "targets": [], "options": [], "note": i18n.Msg("improve.run_not_succeeded")}
    targets = unknown_targets(run, plan)
    tkeys = [(t["object_id"], t["condition_id"]) for t in targets]
    n = len(targets)
    backend, why = _vlm_backend()
    model = backend[3] if backend else None
    tr = _trial_for(model)
    per = ({"cost_usd": tr["cost_usd"] / max(tr["calls"], 1), "seconds": tr["seconds"] / max(tr["calls"], 1)} if tr and tr.get("calls") else DEFAULT_PER_CALL)
    import llm_router
    est = {"calls": n, "cost_usd": round(per["cost_usd"] * n, 4), "seconds": round(per["seconds"] * n, 1),
           "basis": i18n.Msg("improve.estimate.trial" if tr else "improve.estimate.default")}
    blur = svc.face_blur_policy()["out_general"]                      # face blur for images sent outside (on by default) — included in the quote id
    fb_missing = blur and bool(backend) and n > 0 and not svc.face_blur_ready()
    vlm_quote = {"option_id": "vlm_verify", "provider": llm_router.provider_of(backend[1]) if backend else None, "model": model,
                 "url_host": (backend[1].split("/")[2] if backend else None), "key_fp": _key_fp(backend[2]) if backend else None,
                 "targets": tkeys, "estimate": {k: est[k] for k in ("calls", "cost_usd")}, "face_blur": blur}
    vlm = {"option_id": "vlm_verify", "title": i18n.Msg("improve.option.vlm_verify.title"), "available": bool(backend) and n > 0 and not fb_missing,
           "why_unavailable": None if backend and n and not fb_missing else (i18n.Msg("identity.face_blur.models_missing") if fb_missing else why or i18n.Msg("improve.no_unknowns")),
           "face_blur": {"applied": blur, "note": i18n.Msg("identity.face_blur.outbound_note" if blur else "identity.face_blur.outbound_off")},
           "consent_required": "external_send", "sends_external": True,
           "what_is_sent": i18n.Msg("improve.option.vlm_verify.what_is_sent"),
           "provider": vlm_quote["provider"], "provider_model": model, "estimate": est,
           "quote_id": _quote(vlm_quote), "quote": {k: vlm_quote[k] for k in ("provider", "model", "url_host", "estimate")} | {"targets": len(tkeys)},
           "effect": i18n.Msg("improve.option.vlm_verify.effect"),
           "evidence": ({k: tr.get(k) for k in ("date", "model", "label", "yes_precision", "yes_recall", "no_precision", "unsure_rate")} | {"samples": tr.get("samples")})
           if tr else None}
    user_quote = {"option_id": "user_review", "targets": tkeys}
    user = {"option_id": "user_review", "title": i18n.Msg("improve.option.user_review.title"), "available": n > 0,
            "why_unavailable": None if n else i18n.Msg("improve.no_unknowns"), "sends_external": False,
            "estimate": {"items": n, "user_minutes": round(n * 0.1, 1)}, "quote_id": _quote(user_quote),
            "effect": i18n.Msg("improve.option.user_review.effect", min_labels=str(USER_REVIEW_REMEASURE)),
            "collected": svc.user_label_counts(),
            "face_blur": {"applied": svc.face_blur_policy()["app_general"],   # crops that a person looks at directly also follow the app screen's blur — the head area may not be visible
                          "note": i18n.Msg("identity.face_blur.review_note" if svc.face_blur_policy()["app_general"] else "identity.face_blur.review_off")}}
    return {**base, "targets": targets, "options": [vlm, user],
            "policy": i18n.Msg("improve.policy")}


def fingerprint(run_id: str, body: dict) -> dict:
    """Normalized request for detecting a resend of the same command: method · consent · answer list · quote · expected server"""
    labels = sorted(((lb.get("object_id"), lb.get("condition_id"), lb.get("answer")) for lb in (body.get("labels") or []) if isinstance(lb, dict)),
                    key=lambda x: tuple(str(v) for v in x))
    return {"op": "improvement.start", "run_id": run_id, "option_id": body.get("option_id"),
            "consent_external_send": (body.get("consent") or {}).get("external_send") is True, "labels": labels,
            "expected_quote_id": body.get("expected_quote_id"), "sid": body.get("expected_server_instance_id")}


def start(svc, run_id: str, body: dict) -> dict:
    opt = body.get("option_id")
    info = _options(svc, run_id)
    o = next((x for x in info["options"] if x["option_id"] == opt), None)
    if o is None:
        raise ImproveError("unknown_option", i18n.Msg("improve.unknown_option", option_id=str(opt)))
    if not o["available"]:
        raise ImproveError("option_unavailable", o.get("why_unavailable") or i18n.Msg("improve.option_unavailable"), 409)
    if opt == "vlm_verify":
        if (body.get("consent") or {}).get("external_send") is not True:
            raise ImproveError("consent_required", i18n.Msg("improve.external_send_consent_required"), 400)
        if not body.get("expected_quote_id"):
            raise ImproveError("quote_required", i18n.Msg("improve.quote_required"), 400,
                               details={"quote_id": o["quote_id"], "quote": o["quote"]})
    if body.get("expected_quote_id") and body["expected_quote_id"] != o["quote_id"]:
        raise ImproveError("quote_changed", i18n.Msg("improve.quote_changed"), 409,
                           details={"quote_id": o["quote_id"], "quote": o.get("quote"), "estimate": o.get("estimate")})
    run = svc.get_run(run_id)
    plan, _ = svc.store.get_plan(run["plan_id"], run["plan_revision"])
    job = {"improvement_id": svc.store_new_improvement_id(), "run_id": run_id, "option_id": opt, "state": "running", "created_at": device.now(),
           "command_id": body.get("command_id"), "server_instance_id": svc.sid, "quote_id": o["quote_id"], "targets": info["targets"],
           **({"face_blur": (o.get("face_blur") or {}).get("applied") is True} if opt == "vlm_verify" else {})}
    if opt == "user_review":
        got = _user_review(svc, run, plan, info["targets"], body.get("labels") or [])
        side = got.pop(i18n.SIDE, None)                                 # ids of the rejection reasons · summary (positions are the same as job's top-level fields)
        job.update(got, state="succeeded", finished_at=device.now())
        if side:
            job.setdefault(i18n.SIDE, {}).update(side)
        svc.store_put_improvement(job)
        return job
    backend, why = _vlm_backend()                                       # pins the very connection the quote was confirmed with and hands it to the thread
    job.update(estimate=i18n.resolve_source(o["estimate"]), provider=o["provider"], provider_model=backend[3])     # as source text in the job record
    if isinstance((o.get("estimate") or {}).get("basis"), i18n.Msg):
        i18n.keep(job, "estimate.basis", o["estimate"]["basis"])        # ids and values in the side field — in the reading request's language
    svc.store_put_improvement(job)
    threading.Thread(target=_vlm_job, args=(svc, job, run, plan, backend), daemon=True).start()
    return job


def people_in(run: dict, frame_index: int, plan=None) -> list:
    """Person boxes of that frame from the run result (label person · roles that look for people in the plan) — when blurring crops sent outside, the head area of people whose face was not detected is masked"""
    from . import face_blur
    return face_blur.person_boxes(((run.get("result") or {}).get("data") or {}).get("items") or [], frame_index, face_blur.person_roles(plan))


def crop(img, bbox, margin=0.0):
    h, w = img.shape[:2]
    x1, y1, x2, y2 = bbox
    mx, my = int((x2 - x1) * margin), int((y2 - y1) * margin)
    return img[max(0, y1 - my):min(h, y2 + my), max(0, x1 - mx):min(w, x2 + mx)]


def run_image(svc, run: dict, frame_index: int = 0, verify: bool = False):
    """One frame of the run input → (BGR|None, input record|None). For a photo, that photo; for a video, the frame_index-th frame (the same numbering as when sampling).
    If the input record is missing or malformed (deleted by hand · broken meta.json · tampered run.json): (None, None); if the read image's size differs from registration (probe): (None, record) —
    the input was replaced by another image in the meantime. All callers (crops · answer collection · confirmation jobs) report this the same way as an unreadable image.
    verify: also compares the file's sha256 with registration — an input replaced with the same size also gives (None, record). Used by the costly confirmation · answer collection (crops check only the size — they are only displayed).
    A photo decodes exactly the bytes that were hashed; for a video the hash is remembered so large files are not re-hashed every time (contract.same_file — the gap between hashing and opening remains only for videos)."""
    import cv2
    inp = svc.store.get_input((run.get("input_ids") or [None])[0])
    if not (isinstance(inp, dict) and isinstance(inp.get("input_id"), str)
            and (inp.get("kind") in ("camera", "screen") or isinstance(inp.get("file"), str) and isinstance(inp.get("sha256"), str))):
        return None, None
    if inp.get("kind") in ("camera", "screen"):                      # live session input: there is no file. For a 'current frame' run, that run's original evidence (e0) is the frame
        e0 = svc.store.run_dir(run["run_id"]) / "evidence" / f"{run['run_id']}.e0.jpg"
        if not e0.is_file():                                          # a watching run keeps no frames — there is no image to look at again
            return None, {**inp, "sha256": None}
        return cv2.imread(str(e0), cv2.IMREAD_COLOR), {**inp, "sha256": contract.sha256_file(e0)}
    path = str(svc.store.input_dir(inp["input_id"]) / inp["file"])
    video = inp.get("kind") == "video"
    if verify and not video:                                          # photo: decode the very bytes that were read once and hashed
        data = contract.read_verified(path, inp["sha256"], inp.get("size_bytes"))
        if data is None:
            return None, inp                                          # a different file from registration (replaced with the same size) · unreadable
        import numpy as np
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    else:
        if verify and not contract.same_file(path, inp["sha256"]):
            return None, inp                                          # video: a different file from registration (modified in place)
        img = cv2.imread(path, cv2.IMREAD_COLOR) if not video else video_frame(path, int(frame_index))
    pr = inp.get("probe") if isinstance(inp.get("probe"), dict) else {}
    if img is not None and isinstance(pr.get("width"), int) and isinstance(pr.get("height"), int) and (img.shape[1], img.shape[0]) != (pr["width"], pr["height"]):
        return None, inp                                              # size differs from registration — the input was replaced by another image in the meantime (a smaller image with the same name · a hard-linked video)
    return img, inp


def video_frame(path: str, frame_index: int):
    """The frame_index-th frame of a video. Some formats seek inaccurately, so the position is checked, and on a mismatch it counts from the start (the same numbering as worker)."""
    import cv2
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ok, img = cap.read()
        if ok and int(round(cap.get(cv2.CAP_PROP_POS_FRAMES))) - 1 == frame_index:
            return img
        cap.release()
        cap = cv2.VideoCapture(path)
        for _ in range(frame_index):
            if not cap.grab():
                return None
        ok, img = cap.read()
        return img if ok else None
    finally:
        cap.release()


def _match_params(plan: dict, cond_ids: set) -> dict:
    """params of the verdict node that uses the condition being improved as a leaf. A plan may have two match.parent nodes (a plan that picks a parent by attribute and reads the text inside it) —
    picking the first one would compute with the other expression and fail (after paying for the external model)."""
    ms = [n["params"] for n in plan["nodes"] if n["block"] == "match.parent"]
    return next((m for m in ms if cond_ids & set(m.get("self_conditions") or [])), ms[0])


def _vlm_job(svc, job, run, plan, backend):
    from . import vlm_verify
    try:
        node = _attr_node(plan)
        conds = {c["condition_id"]: c for c in node["params"]["conditions"]}
        items = run["result"]["data"]["items"]
        dets = {it["object_ref"]["object_id"]: it for it in items if it["kind"] == "detection"}
        frames = {}
        answers, reasons = [], {}
        for t in job["targets"]:
            claim = claim_for(conds[t["condition_id"]], node)
            d = dets[t["object_id"]]
            fi = int(d["frame_ref"].get("frame_index", 0))
            try:
                if fi not in frames:
                    frames[fi] = [run_image(svc, run, fi, verify=True)[0], False]   # [frame, blurred?] — no costly confirmation is asked with a replaced input
                img = frames[fi][0]
                if img is None:
                    raise ImproveError("input_missing", i18n.Msg("improve.input_frame_unreadable"))
                if not frames[fi][1] and (job.get("face_blur") is True or svc.face_blur_policy()["out_general"]):   # checked on every send — even if blur is turned on while running
                    svc.outbound_blur(img, people_in(run, fi, plan), force=True)   # if blurring fails, it is not recorded as blurred — this target becomes an error, and an unblurred frame is never sent
                    frames[fi][1] = True
                a = vlm_verify.ask(backend, crop(img, d["bbox"], 0.1), claim)
            except Exception as e:                                      # noqa: BLE001  a single failure makes only that item 'unknown'
                a = {"answer": "error", "reason": f"{type(e).__name__}: {str(e)[:80]}", "model": backend[3]}
                reasons[len(answers)] = i18n.Msg("improve.answer_error", kind=type(e).__name__,
                                                 detail=i18n.clip(i18n.msg_of(e), 80) if i18n.msg_of(e) is not None else str(e)[:80])
            if a.get("reason_code") == "reply_not_json":                # the model gave a non-JSON answer — a sentence with the received text inserted
                reasons[len(answers)] = i18n.Msg("improve.reply_not_json", reply=str(a.get("reply") or ""))
            answers.append({"object_id": t["object_id"], "condition_id": t["condition_id"], "claim": claim, **a, "applied": a["answer"] == "yes"})
        job["answers"] = answers
        for i, m in reasons.items():                                    # the reason per answer — source text in place, the id in the side field
            i18n.keep(job, f"answers.{i}.reason", m)
        svc.store_put_improvement(job)                                  # the received answers (already paid for) are saved first — even if the recomputation afterwards fails, the answers remain
        mp = _match_params(plan, set(conds))
        match = mp["match"]
        yes = {(x["object_id"], x["condition_id"]) for x in answers if x["applied"]}
        reviewed = []
        for it in items:
            if it["kind"] != "predicate":
                continue
            oid = it["object_ref"]["object_id"]
            if (dets.get(oid) or {}).get("role_id") != mp["role_id"]:   # a target of another verdict expression (the text side of a plan that picks a parent by attribute and then reads text)
                continue
            leaf = {r["condition_id"]: ("true" if (oid, r["condition_id"]) in yes and r["value"] == UNKNOWN else r["value"]) for r in it["condition_results"]}
            v = evaluate_match(match, leaf)
            if v != it["value"]:
                reviewed.append({"object_id": oid, "original": it["value"], "reviewed": v, "changed_by": sorted(c for (o, c) in yes if o == oid)})
        job.update(state="succeeded", finished_at=device.now(), answers=answers, reviewed=reviewed, summary="")
        i18n.keep(job, "summary", i18n.Msg("improve.vlm_summary", n=str(len(answers)), yes=str(len(yes)), no=str(sum(a['answer'] == 'no' for a in answers)),
                                            unsure=str(sum(a['answer'] in ('unsure', 'error') for a in answers)), changed=str(len(reviewed)),
                                            to_true=str(sum(r['reviewed'] == 'true' for r in reviewed))))
    except Exception as e:                                              # noqa: BLE001
        job.update(state="failed", finished_at=device.now(), error={"code": getattr(e, "code", "internal_error"), "message": ""})
        i18n.keep(job, "error.message", i18n.clip(i18n.msg_of(e), 400) if i18n.msg_of(e) is not None else str(e)[:400])
    svc.store_put_improvement(job)


def _user_review(svc, run, plan, targets, labels) -> dict:
    """labels = [{object_id, condition_id, answer: yes|no}] — only those among this run's improvement targets are accepted. Collected as calibration data together with exact box crops.
    For the same input (sha256) · box · condition, only the last answer counts."""
    node = _attr_node(plan)
    conds = {c["condition_id"]: c for c in node["params"]["conditions"]}
    tmap = {(t["object_id"], t["condition_id"]): t for t in targets}
    frames = {}
    inp = svc.store.get_input((run.get("input_ids") or [None])[0])
    inp = inp if isinstance(inp, dict) else {}                        # if the input record is missing or malformed, each label is rejected below as 'could not read the frame' (run_image)
    if inp.get("kind") in ("camera", "screen"):                      # live 'current frame' run: the hash of that frame (e0) is used as the input hash
        inp = run_image(svc, run)[1]
    saved, rejected, whys = [], [], {}
    for lb in labels:
        key = (lb.get("object_id"), lb.get("condition_id")) if isinstance(lb, dict) else (None, None)
        if key not in tmap or lb.get("answer") not in ("yes", "no"):
            whys[len(rejected)] = i18n.Msg("improve.rejected.invalid_label")
            rejected.append({"label": lb, "why": "", "reason_code": "invalid_label"}); continue
        t, c = tmap[key], conds[key[1]]
        fi = int((t.get("frame_ref") or {}).get("frame_index", 0))
        if fi not in frames:
            frames[fi] = run_image(svc, run, fi, verify=True)[0]        # crops of a replaced input are not collected under the hash from registration
        img = frames[fi]
        if img is None or not crop(img, t["bbox"], 0.0).size:            # the box is outside the image (a tampered record — an input whose size changed is filtered first by run_image)
            whys[len(rejected)] = i18n.Msg("improve.input_frame_unreadable")
            rejected.append({"label": lb, "why": "", "reason_code": "input_missing"}); continue      # the same name as the error (ImproveError) with the same sentence
        dk = {"input_sha256": inp["sha256"], "bbox": t["bbox"], "target_type": node["params"]["target_type"],
              "object_noun": node["params"].get("object_noun"), "parts": c["parts"], "operator": c["operator"]}
        if inp.get("kind") == "video":                                   # for a video, the same box in a different frame is a different answer
            dk["frame_index"] = fi
        dom = node["params"].get("domain")
        dom = dom if dom and dom != "urban_street" else None              # outside the curated default domain, counted separately per domain (group names may overlap)
        if dom:
            dk["domain"] = dom
        dedup = _h(dk)
        saved.append(svc.add_user_label({"run_id": run["run_id"], "object_id": key[0], "condition_id": key[1], "answer": lb["answer"],
                                         "target_type": node["params"]["target_type"], "parts": c["parts"], "operator": c["operator"],
                                         "object_noun": node["params"].get("object_noun"), "input_sha256": inp["sha256"], "bbox": t["bbox"],
                                         **({"frame_index": fi} if inp.get("kind") == "video" else {}), **({"domain": dom} if dom else {}),
                                         "dedup_key": dedup, "part_labels": part_labels(c["parts"], c["operator"], lb["answer"]),
                                         "app_face_blur": svc.face_blur_policy()["app_general"]},    # whether the crop on the app screen was blurred when the answer was chosen (masked when re-measuring head-area answers)
                                        crop(img, t["bbox"], 0.0)))
    out = {"saved": len(saved), "rejected": rejected, "collected": svc.user_label_counts(), "summary": ""}
    for i, m in whys.items():                                           # rejection reasons — source text in place, the id in the side field (reason_code is the language-independent name of the reason)
        i18n.keep(out, f"rejected.{i}.why", m)
    i18n.keep(out, "summary", i18n.Msg("improve.user_review_summary", saved=str(len(saved)), min_labels=str(USER_REVIEW_REMEASURE)))
    return out
