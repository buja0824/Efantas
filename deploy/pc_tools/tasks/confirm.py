"""Confirmation of free-phrase conditions — conditions written with words not in the attribute vocabulary are not judged by the run. They are decided here.

Principles
- The original run result (run) is not changed (contract: a finished run is immutable, no new fields on the run object). Confirmations accumulate in a ledger next to the run
  (runs/<run_id>/confirmations.jsonl); on lookup the ledger is folded to compute 'yes · no · not yet confirmed' plus the derived judgments · derived aggregates.
- There are three kinds of confirmer, chosen by the user: a person directly (user) · this PC's vision model (local_vlm) · an external vision model (external_vlm).
  Who confirmed is recorded with every judgment — 'confirmed' is always stated together with 'by whom'.
- Human confirmations are accepted only from the app (the server endpoint requires loopback + the admin token). So an LLM attached to an external tool (MCP) cannot fabricate 'a person confirmed it'.
- An external model sends the target's picture crop outside — every request needs consent (consent.external_send=true) and the quote the user saw (expected_quote_id).
  Crops showing people can include faces. This PC's model and human confirmation send nothing outside.
- Only a model's 'yes' counts as yes (stating that the model confirmed it — the model's accuracy on free phrases has never been measured).
  A model's 'no' is not counted as no (in the only test, the precision of 'no' was 0.56) — only a reference mark 'the model thinks not' is kept.
- A human confirmation takes precedence over a model's answer. A person can change or withdraw an answer (the ledger keeps everything).
- Free phrases about people (plan about = person) accept confirmations only while the settings switch (off by default) is on — turning the switch off stops confirmations too.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import threading
import time
from pathlib import Path

from . import attributes, device, i18n
from .logic import TRUTHS, UNKNOWN, evaluate_match, t_not

BLOCK = "attribute.phrase"
METHODS = ("user", "local_vlm", "external_vlm")
LEDGER = "confirmations.jsonl"
JOB = "confirmation_job.json"
MAX_VERDICTS = 512                       # number of human confirmations accepted at once
LOCAL_PER_CALL_S = 0.5                     # default estimate of the time to ask this PC's model about one crop (a measured value is used if available)
LOCAL_START_S = 8.0                        # rough time to load the picture model onto the GPU
EXTERNAL_MAX = 200                       # cap on the number of targets sent to the external model at once (the quote states that number as-is)
DEFAULT_PER_CALL = {"cost_usd": 0.0013, "seconds": 3.0}   # estimate when there is no evidence — same values as improve.py (Gemini 3.6 Flash test)
_LOCK = threading.Lock()
_CANCEL: set = set()


class ConfirmError(Exception):
    def __init__(self, code, message, status=400, details=None):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


def phrase_node(plan: dict | None):
    return next((n for n in (plan or {}).get("nodes", []) if n["block"] == BLOCK), None)


def _ledger_path(svc, run_id: str) -> Path:
    return svc.store.run_dir(run_id) / LEDGER


def _read_ledger(svc, run_id: str) -> list:
    p = _ledger_path(svc, run_id)
    if not p.is_file():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(ln)
        except ValueError:
            continue
        if isinstance(row, dict):                                       # broken or hand-edited lines (JSON that is not an object) are discarded — so the lookup does not die entirely
            out.append(row)
    return out


def _append(svc, run_id: str, rows: list) -> None:
    if not rows:
        return
    with _LOCK:
        p = _ledger_path(svc, run_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")


def fold(rows: list) -> dict:
    """Ledger → current state per (object_id, condition_id) {"verdict": "true"|"false"|None, "by", "at", "model"?, "hint"?, "asked"?}.
    The person's last answer takes precedence (null withdraws). Without a human answer, a model's 'yes' is yes. A model's 'no' is not a judgment but a reference mark (hint).
    asked: what a model answered last (yes · no · unknown, for display) · asked_models: every model that has ever answered — used to avoid asking the same model the same thing again
    (an error is not an answer, so it can be asked again). Looking only at the last answer, alternating two models would ask the model that answered first again — for an external model, the picture goes out again and the cost is paid twice."""
    user, model, hint, asked, asked_models = {}, {}, {}, {}, {}
    for r in rows:
        k = (r.get("object_id"), r.get("condition_id"))
        if r.get("by") == "user":
            user[k] = r
        elif r.get("by") in ("local_vlm", "external_vlm"):
            if r.get("answer") in ("yes", "no", "unsure"):
                asked[k] = r
                if isinstance(r.get("model"), str) and r["model"] not in asked_models.setdefault(k, []):
                    asked_models[k].append(r["model"])
            if r.get("answer") == "yes":
                model[k] = r
            elif r.get("answer") == "no":
                hint[k] = r
    out = {}
    for k in set(user) | set(model) | set(hint) | set(asked):
        u = user.get(k)
        if u is not None and u.get("verdict") in ("true", "false"):
            out[k] = {"verdict": u["verdict"], "by": "user", "at": u.get("at")}
        elif k in model:
            m = model[k]
            out[k] = {"verdict": "true", "by": m["by"], "at": m.get("at"), "model": m.get("model")}
        else:
            out[k] = {"verdict": None, "by": None, "at": None}
        if k in hint and out[k]["by"] != "user":
            out[k]["hint"] = {"by": hint[k]["by"], "answer": "no", "model": hint[k].get("model")}
        if k in asked:
            out[k]["asked"] = {"by": asked[k]["by"], "answer": asked[k]["answer"], "model": asked[k].get("model")}
            out[k]["asked_models"] = list(asked_models.get(k) or [])
    return out


def _improved(svc, run_id: str) -> set:
    """(target, condition) pairs reflected as 'yes' by this run's 'unknown improvement' (external model confirmation) — if an in-vocabulary condition was confirmed there, it goes into the derived judgment here too.
    Otherwise some targets would never become yes even after finishing both flows (when the color was confirmed in improvement and the free phrase here)."""
    out = set()
    try:
        for p in svc._imp_dir().glob("imp_*.json"):
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(j, dict) and j.get("run_id") == run_id and j.get("state") == "succeeded":
                out |= {(a.get("object_id"), a.get("condition_id")) for a in j.get("answers") or [] if isinstance(a, dict) and a.get("applied")}
    except Exception:                                                   # noqa: BLE001  the confirmation status is produced even if the improvement records cannot be read
        pass
    return out


def _items(run: dict) -> list:
    return ((run.get("result") or {}).get("data") or {}).get("items") or []


def _match_for(plan: dict, free_ids: set) -> dict | None:
    """The judgment expression that uses free-phrase conditions as leaves — that of the match.parent node holding those conditions as self_conditions (a plan can have several match.parent nodes)"""
    for n in plan["nodes"]:
        if n["block"] == "match.parent" and free_ids & set(n["params"].get("self_conditions") or []):
            return n["params"]["match"]
    return None


def _leaf(cond: dict, verdict: str) -> str:
    """A confirmation answers whether the statement (claim) written in the plan is true → into the condition's value: inverted if the value was false (negate) or the operator is not_equals"""
    v = verdict
    if cond.get("negate"):
        v = t_not(v)
    return t_not(v) if cond.get("operator") == "not_equals" else v


def state(svc, run_id: str, with_methods: bool = True, limit=None) -> dict:
    """Body of GET /api/v1/runs/{run_id}/confirmation — what needs confirming, what has been confirmed, and therefore what the result is now.
    With limit, the external model's quote is computed for that many (from the front, in similarity order) — the job is started with that very quote number the user saw. Sentences are rendered in the requested language."""
    return i18n.resolve(_state(svc, run_id, with_methods, limit))


def _state(svc, run_id: str, with_methods: bool = True, limit=None) -> dict:
    """Inner part of state — returns the sentences kept as IDs with values (i18n.Msg). Use this inside this module: the ID travels along when raised as an error, and the original text can be written when saving."""
    run = svc.get_run(run_id)
    plan, _ = svc.store.get_plan(run["plan_id"], run["plan_revision"])
    node = phrase_node(plan)
    base = {"run_id": run_id, "server_instance_id": svc.sid}
    if node is None:
        return {**base, "state": "none", "note": i18n.Msg("confirm.state.no_phrase_conditions"), "conditions": [], "targets": [], "methods": []}
    conds = {c["condition_id"]: c for c in node["params"]["conditions"]}
    about = node["params"].get("about") or "object"
    cview = [{"condition_id": c["condition_id"], "attribute": c["attribute"], "operator": c["operator"], "value": c["value"],
              "text": c["text"], "claim": c["claim"], **({"negate": True} if c.get("negate") else {})} for c in conds.values()]
    if run["state"] != "succeeded":
        return {**base, "state": "none", "about": about, "conditions": cview, "targets": [], "methods": [], "note": i18n.Msg("confirm.state.run_not_succeeded")}
    items = _items(run)
    out_role = node["params"]["role_id"]
    dets = {it["object_ref"]["object_id"]: it for it in items if it["kind"] == "detection"}
    preds = {it["object_ref"]["object_id"]: it for it in items if it["kind"] == "predicate" and (dets.get(it["object_ref"]["object_id"]) or {}).get("role_id") == out_role}
    now = fold(_read_ledger(svc, run_id))
    match = _match_for(plan, set(conds))
    # derived judgment: recompute the expression with the confirmed leaves. Leaves without confirmation keep the run's value (free phrases: unknown)
    derived, decided = {}, set()
    improved = _improved(svc, run_id)
    n_improved, via = 0, set()
    for oid, p in preds.items():
        leaf = {r["condition_id"]: r["value"] for r in p["condition_results"]}
        for cid in leaf:
            if cid not in conds and leaf[cid] == UNKNOWN and (oid, cid) in improved:
                leaf[cid] = "true"                                      # a model confirmed an in-vocabulary condition in the 'unknown improvement'
                n_improved += 1
                via.add(oid)
        for cid in conds:
            v = (now.get((oid, cid)) or {}).get("verdict")
            if cid in leaf and v in ("true", "false"):
                leaf[cid] = _leaf(conds[cid], v)
        try:
            val = evaluate_match(match, leaf) if match else p["value"]
        except Exception:                                               # noqa: BLE001  if the expression cannot be recomputed, keep the run's value (do not make up a wrong value)
            val = p["value"]
        derived[oid] = val if val in TRUTHS else p["value"]
        if p["value"] != UNKNOWN:
            decided.add(oid)                                            # a target already decided at run time by other conditions — confirming the free phrase gives the same result
    # what to confirm: among the attribute entries of free-phrase conditions, those of targets whose judgment was unknown at run time
    targets, skipped = [], 0
    for it in items:
        if it["kind"] != "attribute" or it["condition_id"] not in conds or it.get("truth") != UNKNOWN:
            continue
        oid = it["object_ref"]["object_id"]
        if oid not in preds:
            continue
        if oid in decided:
            skipped += 1
            continue
        d, st = dets.get(oid) or {}, now.get((oid, it["condition_id"])) or {}
        targets.append({"object_id": oid, "condition_id": it["condition_id"], "similarity": it.get("score"),
                        "verdict": st.get("verdict"), "by": st.get("by"), "at": st.get("at"), **({"model": st["model"]} if st.get("model") else {}),
                        **({"hint": st["hint"]} if st.get("hint") else {}), **({"asked": st["asked"], "asked_models": st.get("asked_models") or []} if st.get("asked") else {}),
                        "object_ref": it["object_ref"], "frame_ref": d.get("frame_ref"), "bbox": d.get("bbox"),
                        "crop_uri": f"/api/v1/runs/{run_id}/objects/{oid}/crop.jpg" if d else None})
    targets.sort(key=lambda t: (t["condition_id"], -(t["similarity"] if isinstance(t["similarity"], (int, float)) else -2.0), t["object_id"]))
    order = {}
    for t in targets:                                                   # similarity order per condition (1 = most similar) — it only sets the order of confirmation
        order[t["condition_id"]] = order.get(t["condition_id"], 0) + 1
        t["order"] = order[t["condition_id"]]
    for t in targets:                                                   # settled: not yet confirmed, but the target's result is already decided by other confirmations (confirming would give the same)
        if t["verdict"] is None and derived.get(t["object_id"]) != UNKNOWN:
            t["settled"] = True
    n_true = sum(1 for t in targets if t["verdict"] == "true")
    n_false = sum(1 for t in targets if t["verdict"] == "false")
    pending = [t for t in targets if t["verdict"] is None and not t.get("settled")]
    n_settled = sum(1 for t in targets if t.get("settled"))
    by = {m: sum(1 for t in targets if t["by"] == m) for m in METHODS}
    still = len({t["object_id"] for t in pending})                      # number of targets whose result is still undecided because they are not yet confirmed
    dv = {v: sum(1 for x in derived.values() if x == v) for v in ("true", "false", "unknown")}
    cnt = next((i for i in items if i["kind"] == "count"), None)
    dcount = None
    if cnt is not None:
        if cnt.get("scope") in ("frame", "unique_tracks"):
            dcount = {"scope": cnt["scope"], "value": dv["true"], "complete": still == 0 and _only_waiting(svc, run_id, items)}
        else:                                                           # appearance counts need each target's number of appearance segments — not recounted here
            dcount = {"scope": cnt.get("scope"), "value": None, "complete": False, "note": i18n.Msg("confirm.count.appearances_not_recounted")}
    negated = [c for c in conds.values() if bool(c.get("negate")) != (c.get("operator") == "not_equals")]   # conditions that fail when the statement is true (negated)
    # the first part counts confirmations of the 'statement' (the plan's claim) — for a negated condition, the statement being true does not mean the condition holds, so writing just 'yes' would contradict the result that follows
    summary = i18n.sentences(
        i18n.Msg("confirm.summary.counts_settled" if n_settled else "confirm.summary.counts", targets=str(len(targets)), confirmed=str(n_true),
                 by_user=str(sum(1 for t in targets if t['verdict'] == 'true' and t['by'] == 'user')),
                 by_model=str(sum(1 for t in targets if t['verdict'] == 'true' and t['by'] != 'user')), denied=str(n_false), pending=str(len(pending)), settled=str(n_settled)),
        i18n.Msg("confirm.summary.result_pending" if still else "confirm.summary.result_complete", matched=str(dv['true']), not_matched=str(dv['false']), undecided=str(dv['unknown'])),
        i18n.Msg("confirm.summary.negated", conditions=" · ".join(f"{c['attribute']} = {c['value']}" for c in negated)) if negated else None,
        i18n.Msg("confirm.summary.undecided_other_conditions", undecided=str(dv['unknown'])) if dv["unknown"] and not still else None,
        i18n.Msg("confirm.summary.from_improvements", count=str(n_improved)) if n_improved else None,
        i18n.Msg("confirm.summary.model_caveat") if by["external_vlm"] or by["local_vlm"] or n_improved else None)
    out = {**base, "state": "pending" if still else "complete", "about": about, "conditions": cview, "targets": targets,
           "counts": {"targets": len(targets), "confirmed": n_true, "denied": n_false, "pending": len(pending), "settled": n_settled, "by": by,
                      "decided_without_confirmation": skipped, "from_improvements": n_improved},
           "derived": {"matched": dv["true"], "not_matched": dv["false"], "undecided": dv["unknown"],
                       "objects": [{"object_id": oid, "original": preds[oid]["value"], "value": v, **({"via_improvement": True} if oid in via else {})}
                                   for oid, v in derived.items() if v != preds[oid]["value"]],
                       **({"count": dcount} if dcount else {})},
           "summary": summary, "job": i18n.show(_job(svc, run_id)),
           "policy": i18n.Msg("confirm.policy")}
    if with_methods:
        out["methods"] = _methods(svc, run, node, pending, _limit(limit), plan["nodes"], negated=bool(negated))
    blocked = _policy(svc, node)
    if blocked:
        out["blocked"] = {"code": blocked[0], "message": blocked[1]}
    return out


def _only_waiting(svc, run_id: str, items: list) -> bool:
    """Whether 'waiting for confirmation' is the only reason the run's aggregate is incomplete. If a video stopped at a cap (did not finish its processing range), the aggregate is not complete even after confirmation."""
    cnt = next((i for i in items if i["kind"] == "count"), None)
    if cnt is None or cnt.get("complete"):
        return True
    tp = svc.store.run_dir(run_id) / "timeline.json"
    if not tp.is_file():
        return True                                                     # photo · current scene: no other reason that the aggregate could not finish
    try:
        return bool((json.loads(tp.read_text(encoding="utf-8")).get("processed") or {}).get("complete", True))
    except (OSError, ValueError):
        return False


def _limit(limit):
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        raise ConfirmError("bad_request", i18n.Msg("confirm.limit_invalid"), 400)
    return limit


def _policy(svc, node: dict):
    """For free phrases about people, check the settings switch → if off, (code, reason)"""
    if (node["params"].get("about") or "object") != "person":
        return None
    ok, why = svc.identity.active_person_phrases()
    return None if ok else why


def _backend():
    try:
        from . import improve
        return improve._vlm_backend()
    except Exception as e:                                               # noqa: BLE001  if the external LLM settings cannot be read, 'unavailable' (so the lookup does not break)
        return None, i18n.Msg("confirm.external.config_unreadable", error=type(e).__name__)


def _quote(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _asked_by(t: dict, model) -> bool:
    """Whether this model has already answered this candidate (yes · no · unknown)"""
    return bool(model) and model in (t.get("asked_models") or ([(t.get("asked") or {}).get("model")] if t.get("asked") else []))


def _external_plan(pending: list, limit, model=None) -> list:
    """Candidates to send to the external model — among those not yet confirmed, the ones this model has not answered yet, limit of them from the front in similarity order.
    Asking the same model about the same picture · same statement again gets the same answer at the cost paid again (candidates that got 'no' · 'unknown' are left to human confirmation or another model)."""
    fresh = [t for t in pending if not _asked_by(t, model)]
    n = EXTERNAL_MAX if limit is None else max(1, min(int(limit), EXTERNAL_MAX))
    return fresh[:n]                                                    # pending is laid out in similarity order per condition


def _local(svc) -> dict:
    """Whether this PC's vision model can be used — asks the hook the server handed over (svc.local_vlm). Without the hook (outside the server · tests) it cannot be used."""
    hook = getattr(svc, "local_vlm", None)
    if hook is None:
        return {"available": False, "why": i18n.Msg("confirm.local.server_only")}
    try:
        st = hook.status()
    except Exception as e:                                               # noqa: BLE001  so the lookup does not break even if the status cannot be read
        return {"available": False, "why": i18n.Msg("confirm.local.status_unreadable_error", error=type(e).__name__)}
    if not isinstance(st, dict):
        return {"available": False, "why": i18n.Msg("confirm.local.status_unreadable")}
    if st.get("available") and not (_is_local_backend(st.get("backend")) and isinstance(st.get("model"), str) and st["model"]):
        return {"available": False, "why": i18n.Msg("confirm.local.not_local_address")}
    return st


def _is_local_backend(backend) -> bool:
    """Whether the connection can serve as 'this PC's vision model' — (name, an address on this PC, no key, model name). This method hands over pictures with neither consent nor a quote:
    if the address is not this PC or a key is attached, the promise that 'nothing goes out' would break, so it is refused (whatever the server's hook provides, it is checked once more here)."""
    if not isinstance(backend, (tuple, list)) or len(backend) != 4 or backend[2] or not isinstance(backend[1], str) or not isinstance(backend[3], str) or not backend[3]:
        return False
    import llm_router
    return llm_router.is_loopback_url(backend[1])                       # checked with the same parser as when connecting (no gap for reading the address differently)


def methods(svc, run: dict, node: dict, pending: list, limit=None, plan_nodes=None, negated: bool = False, backend_why=None, local_status=None) -> list:
    """The three confirmation methods and whether each can be used now. For the external model, the quote (provider · model · number of targets · expected cost) comes with the quote number. Sentences are rendered in the requested language.
    backend_why: the external connection the caller already read (backend, reason) — passed so the sending goes through exactly the connection the quote was checked against at start.
    local_status: the status of this PC's vision model the caller already read — asks exactly the model seen at start."""
    return i18n.resolve(_methods(svc, run, node, pending, limit, plan_nodes, negated, backend_why, local_status))


def _methods(svc, run: dict, node: dict, pending: list, limit=None, plan_nodes=None, negated: bool = False, backend_why=None, local_status=None) -> list:
    """Inner part of methods — returns the sentences kept as IDs with values (i18n.Msg) (used to raise the reason something is unavailable as an error, or to write the quote into the job record)."""
    from . import improve
    import llm_router
    n = len(pending)
    person = (node["params"].get("about") or "object") == "person"
    blocked = _policy(svc, node)
    why_blocked = blocked[1] if blocked else None
    negated_note = i18n.Msg("confirm.negated_note") if negated else None
    user = {"method": "user", "title": i18n.Msg("confirm.method.user.title"), "available": n > 0 and not blocked,
            "why_unavailable": why_blocked or (None if n else i18n.Msg("confirm.no_candidates")), "sends_external": False, "requires": "admin_token",
            "estimate": {"items": n, "user_minutes": round(n * 0.1, 1)},
            "effect": i18n.sentences(i18n.Msg("confirm.method.user.effect"), negated_note)}
    identity_run = any(n["block"] == "identity.face" for n in plan_nodes or [])
    _pol = svc.face_blur_policy()                                       # candidate crops a person looks at directly follow the app screen's blurring too — the head area may not be visible
    if identity_run:                                                    # same rule as for crops: whichever of the run-time setting and the current setting blurs more · the searched target separately
        from . import face_blur
        _bo, _bt, _ = face_blur.crop_blur("app", "identity", _pol, svc._run_blur(run["run_id"]) if hasattr(svc, "_run_blur") else None)
        user["face_blur"] = {"applied": _bo or _bt, "note": i18n.Msg("identity.face_blur.review_note_identity" if _bo or _bt else "identity.face_blur.review_off")}
    else:
        user["face_blur"] = {"applied": _pol["app_general"], "note": i18n.Msg("identity.face_blur.review_note" if _pol["app_general"] else "identity.face_blur.review_off")}
    lv = local_status if local_status is not None else _local(svc)     # this PC's vision model: {available, why, model, title, measured, backend} — based on files only (the runtime is not started)
    if identity_run:
        lv = {"available": False, "why": i18n.Msg("confirm.identity_run_no_model")}
    lmodel = lv.get("model") if lv.get("available") else None
    lsend = _external_plan(pending, limit, lmodel) if lmodel else []
    lasked = sum(1 for t in pending if _asked_by(t, lmodel))
    meas = lv.get("measured") if isinstance(lv.get("measured"), dict) else None
    spi = (meas or {}).get("seconds_per_item")                          # if not a number (hand-edited list), use the default estimate — so the lookup does not die
    timed = isinstance(spi, (int, float)) and not isinstance(spi, bool) and 0 < spi < 600
    per_s = float(spi) if timed else LOCAL_PER_CALL_S
    local = {"method": "local_vlm", "title": i18n.Msg("confirm.method.local_vlm.title"), "available": bool(lmodel) and len(lsend) > 0 and not blocked,
             "why_unavailable": why_blocked or (None if lmodel and lsend else lv.get("why") or i18n.Msg("confirm.model_already_answered" if n else "confirm.no_candidates")),
             "already_asked": lasked, "sends_external": False,
             "what_is_sent": i18n.Msg("confirm.method.local_vlm.what_is_sent"),
             "provider": "local", "provider_model": lmodel, "model_title": lv.get("title"),
             "estimate": {"calls": len(lsend), "seconds": round(per_s * len(lsend) + (LOCAL_START_S if lsend else 0), 1),
                          "basis": i18n.Msg("confirm.estimate.local_measured" if timed else "confirm.estimate.local_default")},
             "targets": len(lsend), "pending": n, "max_targets": EXTERNAL_MAX,
             "effect": i18n.sentences(i18n.Msg("confirm.method.local_vlm.effect"), negated_note),
             "evidence": ({k: meas.get(k) for k in ("yes_precision", "yes_recall", "n", "date", "set")} if meas else None),
             "evidence_note": i18n.Msg("confirm.evidence.local_measured" if meas else "confirm.evidence.local_unmeasured")}
    backend, why = backend_why if backend_why is not None else _backend()
    if identity_run:                                                    # person crops from person-identification runs are not sent outside (same rule as the 'unknown improvement')
        backend, why = None, i18n.Msg("confirm.identity_run_no_external_model")
    model = backend[3] if backend else None
    send = _external_plan(pending, limit, model)
    asked = sum(1 for t in pending if _asked_by(t, model))             # candidates this model already answered but which are not decided (no · unknown)
    tr = improve._trial_for(model)
    per = ({"cost_usd": tr["cost_usd"] / max(tr["calls"], 1), "seconds": tr["seconds"] / max(tr["calls"], 1)} if tr and tr.get("calls") else DEFAULT_PER_CALL)
    est = {"calls": len(send), "cost_usd": round(per["cost_usd"] * len(send), 4), "seconds": round(per["seconds"] * len(send), 1),
           "basis": i18n.Msg("confirm.estimate.external_trial" if tr else "confirm.estimate.external_default")}
    blur = svc.face_blur_policy()["out_general"]                      # face blurring of outbound pictures (on by default) — included in the quote number. This PC's model does not blur
    fb_missing = blur and bool(backend) and len(send) > 0 and not svc.face_blur_ready()
    q = {"method": "external_vlm", "run_id": run["run_id"], "provider": llm_router.provider_of(backend[1]) if backend else None, "model": model,
         "url_host": (backend[1].split("/")[2] if backend else None), "key_fp": improve._key_fp(backend[2]) if backend else None,
         "targets": [[t["object_id"], t["condition_id"]] for t in send], "estimate": {k: est[k] for k in ("calls", "cost_usd")}, "face_blur": blur}
    ext = {"method": "external_vlm", "title": i18n.Msg("confirm.method.external_vlm.title"), "available": bool(backend) and len(send) > 0 and not blocked and not fb_missing,
           "why_unavailable": why_blocked or (None if backend and send and not fb_missing else i18n.Msg("identity.face_blur.models_missing") if fb_missing
                                              else why or i18n.Msg("confirm.model_already_answered" if n else "confirm.no_candidates")),
           "face_blur": {"applied": blur, "note": i18n.Msg("identity.face_blur.outbound_note" if blur else "identity.face_blur.outbound_off")},
           "already_asked": asked,
           "sends_external": True, "consent_required": "external_send",
           "what_is_sent": i18n.Msg("confirm.method.external_vlm.what_is_sent_person" if person else "confirm.method.external_vlm.what_is_sent"),
           "provider": q["provider"], "provider_model": model, "estimate": est, "targets": len(send), "pending": n, "max_targets": EXTERNAL_MAX,
           "quote_id": _quote(q), "quote": {k: q[k] for k in ("provider", "model", "url_host", "estimate")} | {"targets": len(send)},
           "effect": i18n.sentences(i18n.Msg("confirm.method.external_vlm.effect"), negated_note),
           "evidence": None, "evidence_note": i18n.Msg("confirm.evidence.external_unmeasured")}
    return [user, local, ext]


def apply_user(svc, run_id: str, body: dict) -> dict:
    """Human confirmation — {verdicts: [{object_id, condition_id, verdict: "true"|"false"|null}]}. Only accepts entries among this run's confirmation targets.
    (The server endpoint requires loopback + the admin token — this function assumes it only receives requests that passed that gate.)"""
    info = _state(svc, run_id, with_methods=False)
    if info["state"] == "none":
        raise ConfirmError("confirmation_not_applicable", info.get("note") or i18n.Msg("confirm.not_applicable"), 409)
    if info.get("blocked"):
        raise ConfirmError(info["blocked"]["code"], info["blocked"]["message"], 409)
    rows = body.get("verdicts")
    if not isinstance(rows, list) or not rows or len(rows) > MAX_VERDICTS:
        raise ConfirmError("bad_request", i18n.Msg("confirm.verdicts_invalid", max_verdicts=str(MAX_VERDICTS)), 400)
    known = {(t["object_id"], t["condition_id"]) for t in info["targets"]}
    at, add, bad, seen = device.now(), [], [], set()
    for i, r in enumerate(rows):
        ok = isinstance(r, dict) and isinstance(r.get("object_id"), str) and isinstance(r.get("condition_id"), str) and "verdict" in r
        k = (r["object_id"], r["condition_id"]) if ok else (None, None)
        v = r.get("verdict") if ok else "?"
        v = {True: "true", False: "false"}.get(v, v) if isinstance(v, bool) else v
        if not ok or k not in known or not (v is None or isinstance(v, str)) or v not in ("true", "false", None) or k in seen:
            # the original of rejected lines is not echoed back (only the index and IDs that are text) — echoing a line containing a value like NaN as-is would crash while building the response
            ids = {f: (r.get(f)[:64] if isinstance(r, dict) and isinstance(r.get(f), str) else None) for f in ("object_id", "condition_id")}
            bad.append({"index": i, **ids, "why": i18n.Msg("confirm.verdict_row_not_accepted")})
            continue
        seen.add(k)
        add.append({"at": at, "object_id": k[0], "condition_id": k[1], "verdict": v, "by": "user"})
    if bad and not add:
        raise ConfirmError("bad_request", i18n.Msg("confirm.no_verdict_accepted"), 400, details={"not_accepted": bad[:20]})
    _append(svc, run_id, add)
    return {"confirmation": state(svc, run_id), "accepted": len(add), "not_accepted": i18n.resolve(bad)}


def _job(svc, run_id: str):
    p = svc.store.run_dir(run_id) / JOB
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    except (OSError, ValueError):
        return None


def _put_job(svc, run_id: str, job: dict) -> None:
    p = svc.store.run_dir(run_id) / JOB
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def start_external(svc, run_id: str, body: dict) -> dict:
    """Start confirmation with the external vision model — consent and quote must match. Answers accumulate in the ledger as they arrive (answers received stay even if stopped midway)."""
    return start_model(svc, run_id, body, "external_vlm")


def start_model(svc, run_id: str, body: dict, method: str) -> dict:
    """Start confirmation with a model. external_vlm: picture crops go outside — consent (consent.external_send) and quote (expected_quote_id) must match.
    local_vlm: this PC's vision model — nothing goes out, so there is no consent · quote. The picture runtime is started inside the job (if it cannot start, the job closes as failed without asking about a single picture)."""
    info = _state(svc, run_id, with_methods=False)
    if info["state"] == "none":
        raise ConfirmError("confirmation_not_applicable", info.get("note") or i18n.Msg("confirm.not_applicable"), 409)
    if info.get("blocked"):
        raise ConfirmError(info["blocked"]["code"], info["blocked"]["message"], 409)
    run = svc.get_run(run_id)
    plan, _ = svc.store.get_plan(run["plan_id"], run["plan_revision"])
    node = phrase_node(plan)
    pending = [t for t in info["targets"] if t["verdict"] is None and not t.get("settled")]
    limit = _limit(body.get("limit"))
    cid = body.get("command_id")
    prev = _job(svc, run_id)
    if cid and prev and prev.get("command_id") == cid and prev.get("method", "external_vlm") == method and prev.get("state") != "running":
        return prev                                                     # the same command was sent again — return that job instead of sending anew (so the cost is not paid twice)
    external = method == "external_vlm"
    backend_why = _backend() if external else (None, None)              # read only once — send through exactly the connection the quote was checked against
    lv = None if external else _local(svc)                              # read only once — ask the model seen here
    m = next(x for x in _methods(svc, run, node, pending, limit, plan["nodes"], backend_why=backend_why if external else None, local_status=lv) if x["method"] == method)
    if not m["available"]:
        raise ConfirmError("method_unavailable", m.get("why_unavailable") or i18n.Msg("confirm.method_unavailable"), 409)
    if external:
        consent = body.get("consent")
        if not isinstance(consent, dict) or consent.get("external_send") is not True:
            raise ConfirmError("consent_required", i18n.Msg("confirm.external_send_consent_required"), 400)
        if not body.get("expected_quote_id"):
            raise ConfirmError("quote_required", i18n.Msg("confirm.quote_required"), 400,
                               details={"quote_id": m["quote_id"], "quote": m["quote"]})
        if body["expected_quote_id"] != m["quote_id"]:
            raise ConfirmError("quote_changed", i18n.Msg("confirm.quote_changed"), 409,
                               details={"quote_id": m["quote_id"], "quote": m["quote"], "estimate": m["estimate"]})
    with _LOCK:
        cur = _job(svc, run_id)
        if cur and cur.get("state") == "running":
            raise ConfirmError("confirmation_running", i18n.Msg("confirm.already_running"), 409, details={"job": i18n.show(cur)})
        backend = backend_why[0] if external else lv["backend"]         # pass exactly the checked connection · model to the thread (not read again)
        send = _external_plan(pending, limit, backend[3])
        job = {"job_id": "cfj_" + time.strftime("%Y%m%d%H%M%S", time.gmtime()) + "_" + hashlib.sha256(f"{run_id}{time.time()}".encode()).hexdigest()[:6],
               "run_id": run_id, "method": method, "state": "running", "created_at": device.now(), "command_id": body.get("command_id"),
               "server_instance_id": svc.sid, "quote_id": m.get("quote_id"), "provider": m["provider"], "provider_model": backend[3],
               "estimate": i18n.resolve_source(m["estimate"]),      # in the job record, as the original text
               "total": len(send), "done": 0, "yes": 0, "no": 0, "unsure": 0, "error": 0, "skipped": 0,
               **({"face_blur": (m.get("face_blur") or {}).get("applied") is True} if external else {})}
        if isinstance(job.get("estimate"), dict) and isinstance((m.get("estimate") or {}).get("basis"), i18n.Msg):
            i18n.keep(job, "estimate.basis", m["estimate"]["basis"])    # the ID and values go in a side field — rendered in that request's language when read
        _put_job(svc, run_id, job)
        _CANCEL.discard(run_id)
    if external and (node["params"].get("about") or "object") == "person":   # crops showing people go outside — recorded in the audit log (numbers only). Nothing goes out with this PC's model
        svc.identity.audit("person_phrase_external_confirmation", run_id=run_id, calls=len(send), provider=m["provider"], model=backend[3])
    conds = {c["condition_id"]: c for c in node["params"]["conditions"]}
    try:
        session = contextlib.nullcontext(backend) if external else svc.local_vlm.session("confirm", cancel=lambda: run_id in _CANCEL)
        threading.Thread(target=_external_job, args=(svc, run, job, send, conds, session, node, method), daemon=True).start()
    except Exception as e:                                              # noqa: BLE001  the session could not be built or the thread could not start — close it so it does not get stuck as 'running'
        why = i18n.msg_of(e) or str(e)                                  # if it is a sentence, keep it with its ID (the original in the record, the request's language when read)
        job.update(state="failed", finished_at=device.now(), error_detail={"code": getattr(e, "code", "internal_error"), "message": ""}, summary="")
        i18n.keep(job, "error_detail.message", i18n.clip(why, 400))
        i18n.keep(job, "summary", i18n.Msg("confirm.job.start_failed", error=i18n.clip(why, 160)))
        _put_job(svc, run_id, job)
    return job


def cancel(svc, run_id: str) -> dict:
    """Stop a running model confirmation — answers already received stay in the ledger"""
    cur = _job(svc, run_id)
    if not cur or cur.get("state") != "running":
        raise ConfirmError("confirmation_not_running", i18n.Msg("confirm.not_running"), 409)
    _CANCEL.add(run_id)
    return cur


RUNTIME_LOST_AFTER = 3                      # this PC's model: after this many connection failures in a row, treat the runtime as dead and stop (no error line piled up per candidate)


class _RuntimeLost(Exception):
    code = "runtime_lost"

    def __init__(self, msg):
        super().__init__(i18n.source_text(msg))
        self.msg = msg


def _ask_all(svc, run: dict, job: dict, send: list, conds: dict, backend, node: dict, method: str) -> None:
    """Ask about the candidates one by one and accumulate the answers in the ledger — stop · policy · 'decided in the meantime?' · 'has this model already answered?' are re-checked for each one"""
    from . import improve, vlm_verify
    run_id, frames, lost = run["run_id"], {}, []
    plan = svc._plan_of(run_id) if method == "external_vlm" and hasattr(svc, "_plan_of") else None   # person roles when sending outside (head positions)
    for t in send:
        if run_id in _CANCEL:
            job.update(state="cancelled")
            break
        blocked = _policy(svc, node)                                    # if it is about people, re-check the switch at every ask — turning it off mid-run stops right there
        if blocked:
            job.update(state="cancelled", stopped_by={"code": blocked[0], "message": ""})
            i18n.keep(job, "stopped_by.message", blocked[1])
            break
        try:                                                            # check again right before asking: if a person answered in the meantime or other confirmations decided the result, do not ask
            now = {(x["object_id"], x["condition_id"]): x for x in _state(svc, run_id, with_methods=False)["targets"]}
            cur = now.get((t["object_id"], t["condition_id"]))
            if cur is None or cur["verdict"] is not None or cur.get("settled") or _asked_by(cur, backend[3]):
                job["skipped"] += 1
                _put_job(svc, run_id, job)
                continue
        except Exception:                                               # noqa: BLE001  if the status cannot be re-read, ask as originally decided (within the consent · quote scope)
            pass
        fi = int((t.get("frame_ref") or {}).get("frame_index", 0))
        gone = False
        try:
            if fi not in frames:
                frames[fi] = [improve.run_image(svc, run, fi, verify=True)[0], False]   # [scene, blurred?] — do not ask for confirmation with a changed input
            img = frames[fi][0]
            if img is None or not t.get("bbox"):
                raise ConfirmError("input_missing", i18n.Msg("confirm.input_image_unreadable"))
            if method == "external_vlm" and not frames[fi][1] and (job.get("face_blur") is True or svc.face_blur_policy()["out_general"]):   # checked at every send
                svc.outbound_blur(img, improve.people_in(run, fi, plan), force=True)   # if blurring fails it is not marked as blurred — this candidate is an error; an unblurred scene is not sent
                frames[fi][1] = True
            a = vlm_verify.ask(backend, improve.crop(img, t["bbox"], 0.1), conds[t["condition_id"]]["claim"])
        except Exception as e:                                          # noqa: BLE001  one failure affects only that one — it stays not yet confirmed
            a = {"answer": "error", "reason": f"{type(e).__name__}: {str(e)[:80]}", "model": backend[3]}
            gone = method == "local_vlm" and type(e).__name__ in ("ConnectionError", "ConnectTimeout", "ReadTimeout", "Timeout", "ChunkedEncodingError")
        row = {"at": device.now(), "object_id": t["object_id"], "condition_id": t["condition_id"], "by": method,
               "answer": a["answer"], "verdict": "true" if a["answer"] == "yes" else None, "model": a.get("model") or backend[3],
               "reason": a.get("reason"), "job_id": job["job_id"]}
        if gone:                                                        # this PC's runtime cannot be reached — collect instead of writing lines. If it keeps failing in a row, the runtime is dead
            lost.append(row)
            if len(lost) >= RUNTIME_LOST_AFTER:
                raise _RuntimeLost(i18n.Msg("confirm.runtime_lost_with_reason", reason=str(a['reason']), count=str(len(lost))))
            continue
        _append(svc, run_id, lost + [row])                              # if it dropped once or twice and came back, record those as errors (they can be asked again)
        job["done"] += len(lost) + 1
        job["error"] += len(lost)
        lost = []
        job[a["answer"] if a["answer"] in ("yes", "no", "unsure") else "error"] += 1
        _put_job(svc, run_id, job)
    if lost and job["state"] == "running":                              # it dropped on the last one or two (for jobs ended by stop · policy, that reason takes precedence)
        raise _RuntimeLost(i18n.Msg("confirm.runtime_lost_last", count=str(len(lost))))


def _external_job(svc, run: dict, job: dict, send: list, conds: dict, session, node: dict, method: str = "external_vlm") -> None:
    """Model confirmation job (shared by external · this PC). session: the context that provides the connection while asking — for external, that connection as-is; for this PC, it starts the picture runtime, holds it, then releases it.
    If the runtime cannot start, it closes as failed without asking about a single picture (no error lines piled up in the ledger)."""
    run_id, started = run["run_id"], False
    try:
        if run_id in _CANCEL:                                           # a stop arrived before starting — do not load the model
            job.update(state="cancelled")
        else:
            with session as backend:
                if method == "local_vlm" and not _is_local_backend(backend):
                    raise ConfirmError("method_unavailable", i18n.Msg("confirm.local_vlm_not_local"))
                started = True
                job["provider_model"] = backend[3]                      # the model actually asked (provided by the session) — the same name as in the ledger lines
                _ask_all(svc, run, job, send, conds, backend, node, method)
        if job["state"] == "running":
            job["state"] = "succeeded"
    except Exception as e:                                              # noqa: BLE001
        d = getattr(e, "detail", None)
        if job["state"] == "cancelled" or (getattr(e, "code", None) == "cancelled" and run_id in _CANCEL):   # a stop arrived (even while starting the model) — not a failure
            job.update(state="cancelled")
        else:
            job.update(state="failed", error_detail={"code": getattr(e, "code", "internal_error"), "message": "",
                                                     **({"log_tail": str(d["log_tail"])[-600:]} if isinstance(d, dict) and d.get("log_tail") else {})})
            why, src = _job_error(e, method)
            i18n.keep(job, "error_detail.message", why, source=src)
    ext = method == "external_vlm"
    counts = (i18n.Msg("confirm.job.counts_skipped", who=i18n.Msg("confirm.job.who.external" if ext else "confirm.job.who.local"), done=str(job["done"]),
                       total=str(job["total"]), yes=str(job["yes"]), no=str(job["no"]), unsure=str(job["unsure"]), error=str(job["error"]),
                       skip=i18n.Msg("confirm.job.skip.external" if ext else "confirm.job.skip.local"), skipped=str(job["skipped"])) if job.get("skipped")
              else i18n.Msg("confirm.job.counts", who=i18n.Msg("confirm.job.who.external" if ext else "confirm.job.who.local"), done=str(job["done"]),
                            total=str(job["total"]), yes=str(job["yes"]), no=str(job["no"]), unsure=str(job["unsure"]), error=str(job["error"])))
    tail = tail_src = None
    if job["state"] == "failed":                                        # insert the failure reason cut to 200 characters (as in the original code): the kept original text for the original, the kept sentence for other languages
        first = method == "local_vlm" and not started
        tail = i18n.Msg("confirm.job.not_started" if first else "confirm.job.stopped_midway", message=i18n.clip(i18n.kept(job, "error_detail.message"), 200))
        tail_src = i18n.Msg("confirm.job.not_started" if first else "confirm.job.stopped_midway", message=str(i18n._cut(str(job["error_detail"]["message"]), 200, i18n.DEFAULT)))   # cut as the server's language cuts
    job.update(finished_at=device.now(), summary="")
    i18n.keep(job, "summary", i18n.sentences(counts, i18n.Msg("confirm.job.yes_only"), tail),
              source=i18n.sentences(counts, i18n.Msg("confirm.job.yes_only"), tail_src).text(i18n.DEFAULT))
    _CANCEL.discard(run_id)
    _put_job(svc, run_id, job)


# reasons the picture runtime could not start — sentences shown as-is on the confirmation screen (confirm.local_start.<code> — the runtime manager's default sentence points at the interpretation port and the external API)
_LOCAL_START_WHY = ("memory_insufficient", "port_in_use", "model_missing", "binary_missing", "start_failed", "timeout", "cancelled")


def _job_error(e: Exception, method: str) -> tuple:
    """Reason for a job failure → (sentence or text, text to record separately as the original | None). Cut to 400 characters (as in the original code).
    If the runtime manager's own appended text (own) is text without an ID, it is attached only to the original — so Korean does not get stuck onto the end of a sentence in another language (that text stays in the original record)."""
    code, own_msg = getattr(e, "code", None), i18n.msg_of(e)
    if method == "local_vlm" and code in _LOCAL_START_WHY:
        try:
            default = (e.public() or {}).get("action")                  # the runtime manager's default sentence — if that is all there is, do not append it
        except Exception:                                               # noqa: BLE001
            default = None
        own = str(e)[:200] if str(e) and str(e) not in (default, code) else ""
        if not own:
            return i18n.clip(i18n.Msg(f"confirm.local_start.{code}"), 400), None
        if own_msg is not None:
            return i18n.clip(i18n.Msg("confirm.local_start.with_own", why=i18n.Msg(f"confirm.local_start.{code}"), own=i18n.clip(own_msg, 200)), 400), None
        return (i18n.clip(i18n.Msg(f"confirm.local_start.{code}"), 400),
                i18n.Msg("confirm.local_start.with_own", why=i18n.Msg(f"confirm.local_start.{code}"), own=str(own)).text(i18n.DEFAULT)[:400])
    return (i18n.clip(own_msg, 400), None) if own_msg is not None else (str(e)[:400], None)


def recover(svc) -> int:
    """When the server comes back up — model confirmations cut off mid-run are closed as 'interrupted' (not resent automatically: cost). Answers received remain in the ledger."""
    n = 0
    runs = svc.store.root / "runs"
    for p in runs.glob(f"*/{JOB}") if runs.is_dir() else []:
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if j.get("state") == "running":
            j.update(state="interrupted", finished_at=device.now(), summary="")
            i18n.keep(j, "summary", i18n.Msg("confirm.job.interrupted", done=str(j.get('done', 0)), total=str(j.get('total', 0))))
            p.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
            n += 1
    return n
