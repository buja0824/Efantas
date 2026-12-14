"""promote.py — promotion stage management: the three promotion stages in code.

  candidate → canary (trial deployment) → promoted (promoted to production)      ↘ demoted

  python3 promote.py --list
  python3 promote.py --card local_training:riding_head_… --to canary --by "user"
  python3 promote.py --card … --to promoted --by "user" --gate-g1 <replay report> --gate-g2 <live evidence>
  python3 promote.py --card … --demote --reason "FPS down 12%" --by "monitor"
  python3 promote.py --self-test

Principles
- **Promotion is done by a person** (numbers + one operator confirmation). Nothing is promoted without `--by`.
- **Nothing is promoted without evidence**: going to promoted requires the offline evaluation (gate_g1) to be `state=pass` and the live evidence (gate_g2) to exist.
  A gate at `insufficient` is not a pass — it means the data is insufficient, not that the candidate is bad.
- **The baseline at promotion time is pinned.** To say later that "it got worse", the values from then must exist.
- **Live has no ground truth.** Accuracy conditions cannot be computed live, so **only what can be measured mechanically
  is auto-demoted**, and accuracy only raises an alert (the recommended setting). Which to automate is an argument.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_registry as R  # noqa: E402
from tasks import i18n  # noqa: E402  (standard-library-only module)

# Language of the texts here: the server keeps promote's refusals (str(e)) in its command record and the reasons · monitor results in the card
# and in shared state, from inside the request (asyncio.to_thread copies the request's language). So they are the source text whatever
# language the request asks for; only review_view's explanation, which goes out in a response and nowhere else, follows the request.

STAGES = ("candidate", "canary", "promoted", "demoted")
UP = {"candidate": "canary", "canary": "promoted"}          # promotion goes up one stage at a time

# Approval save contract marker: when the review GET returns this value, it means the save function **rereads inside the same card lock,
# compares expected_revision, checks the gates, and saves**. For a server without the marker, the app locks approval submission.
APPROVAL_CONTRACT = "promotion-atomic-v1"


class StaleCard(Exception):
    """The reviewed card (expected_revision) differs from the current card — it must be queried and checked again. Nothing was saved."""

    def __init__(self, expected: str, now: str):
        super().__init__(i18n.source_text(i18n.Msg("server.api_promote.card_changed", seen=str(expected), now=str(now))))   # the server's own fast check uses the same sentence
        self.expected, self.now = expected, now


def _check_revision(card: dict, expected_revision: str | None) -> None:
    if expected_revision and expected_revision != card_revision(card):
        raise StaleCard(expected_revision, card_revision(card))

# Post-promotion monitoring conditions. mechanical=True means **computable live** — can be subject to auto-demotion.
# accuracy conditions cannot be computed because live has no ground truth → a person must collect data and re-evaluate.
MONITOR = {
    "fps_drop_pct":   {"mechanical": True,  "limit": 10.0, "desc": i18n.source_text(i18n.Msg("promote.top.monitor_fps_drop"))},
    "tj_c":           {"mechanical": True,  "limit": 85.0, "desc": i18n.source_text(i18n.Msg("promote.top.monitor_tj"))},
    "oom":            {"mechanical": True,  "limit": 1,    "desc": i18n.source_text(i18n.Msg("promote.top.monitor_oom"))},
    "rider_fp_ratio": {"mechanical": False, "limit": 2.0,  "desc": i18n.source_text(i18n.Msg("promote.top.monitor_rider_fp"))},
    "recall_drop_pp": {"mechanical": False, "limit": 10.0, "desc": i18n.source_text(i18n.Msg("promote.top.monitor_recall_drop"))},
}


def stage_of(card: dict) -> str:
    return ((card.get("promotion") or {}).get("stage")) or "candidate"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def check_gates(to: str, gate_g1: dict | None, gate_g2: dict | None, candidate_id: str | None = None) -> list:
    """Whether it can be promoted — a list of reasons it cannot. An empty list means it can.
    With `candidate_id`, it also checks that the evidence of the live conditions (gate_g2) **belongs to this candidate**."""
    why = []
    if to == "canary":
        if not gate_g1:
            why.append(i18n.source_text(i18n.Msg("promote.check_gates.no_g1")))
        elif gate_g1.get("state") == "insufficient":
            why.append(i18n.source_text(i18n.Msg("promote.check_gates.g1_insufficient"))
                       + "; ".join(gate_g1.get("reasons") or []))
        elif gate_g1.get("state") != "pass":
            why.append(i18n.source_text(i18n.Msg("promote.check_gates.g1_not_passed")) + "; ".join(gate_g1.get("reasons") or []))
    if to == "promoted":
        if not gate_g2:
            why.append(i18n.source_text(i18n.Msg("promote.check_gates.no_g2")))
        else:
            miss = [k for k in ("decision_match", "report_reproduce", "fps_drop_pct", "ram_drift_mb") if gate_g2.get(k) is None]
            if miss:
                why.append(i18n.source_text(i18n.Msg("promote.check_gates.g2_missing", missing=', '.join(miss))))
            why += _condition_gap(gate_g2.get("conditions"), candidate_id)
    return why


# The supported scope is declared as a profile, and within it **at least 2 conditions must be measured**,
# one of which must have different illumination, for promotion to production. Grounds: looking only at daytime (a daytime street video, 0.924) would have passed
# the nighttime geometry collapse (0.414), which was found because nighttime was measured — a single condition is a bar that misses this defect.
MIN_CONDITIONS, MIN_ILLUMINATIONS = 2, 2


def _condition_gap(conds, candidate_id: str | None = None) -> list:
    """Reasons the condition measurements required for promotion to production are lacking.
    `conds` = [{"name", "illumination", "evidence": {"kind", "id"|"sha", "candidate_id"?, "session"?, "at"?}}, ...].
    A name and an illumination string alone are not a measurement — **only conditions with evidence (id or sha) count.** If the evidence has a candidate id,
    it must equal this card's candidate ('the two strings day/night alone do not count as 2 measurements')."""
    raw = [c for c in (conds or []) if isinstance(c, dict) and c.get("name")]
    why = []
    conds = []
    for c in raw:
        ev = c.get("evidence") if isinstance(c.get("evidence"), dict) else None
        if not ev or not (ev.get("id") or ev.get("sha")):
            why.append(i18n.source_text(i18n.Msg("promote._condition_gap.no_evidence", name=str(c['name'])))); continue
        if candidate_id and ev.get("candidate_id") and ev["candidate_id"] != candidate_id:
            why.append(i18n.source_text(i18n.Msg("promote._condition_gap.other_candidate", name=str(c['name']), other=str(ev['candidate_id']),
                                                 candidate=str(candidate_id)))); continue
        conds.append(c)
    if len(conds) < MIN_CONDITIONS:
        why.append(i18n.source_text(i18n.Msg("promote._condition_gap.too_few", n=len(conds), need=str(MIN_CONDITIONS))))
        return why
    illum = {str(c.get("illumination") or "").strip().lower() for c in conds} - {""}
    if len(illum) < MIN_ILLUMINATIONS:
        why.append(i18n.source_text(i18n.Msg("promote._condition_gap.same_illumination", n=len(conds),
                                             illum=str(', '.join(sorted(illum)) or i18n.source_text(i18n.Msg("promote._condition_gap.unrecorded"))))))
    return why


def card_revision(card: dict) -> str:
    """Hash of the content the promotion review stands on — stage, evidence, profile, limits, candidate. When an approval request sends this value along,
    the approval does not land on a card that changed after the review (same principle as rollback's expected_revision)."""
    import hashlib
    basis = {"promotion": card.get("promotion"), "provenance": card.get("provenance"),
             "known_limits": card.get("known_limits"), "card_id": card.get("card_id")}
    return hashlib.sha256(json.dumps(basis, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def review_view(card: dict) -> dict:
    """What the approval review screen reads — only what the server recorded. Without a record it is null, not a default."""
    p = card.get("promotion") or {}
    g2 = p.get("gate_g2") or None
    cid = (card.get("provenance") or {}).get("candidate_id")
    conds = []
    for c in (g2 or {}).get("conditions") or []:
        if not isinstance(c, dict): continue
        ev = c.get("evidence") if isinstance(c.get("evidence"), dict) else None
        conds.append({"name": c.get("name"), "illumination": c.get("illumination"), "evidence": ev,
                      "evidence_ok": bool(ev and (ev.get("id") or ev.get("sha")) and (not ev.get("candidate_id") or ev.get("candidate_id") == cid))})
    return {"card_id": card.get("card_id"), "revision": card_revision(card),
            "approval_contract": APPROVAL_CONTRACT,             # marker that the approval save rereads inside the lock and compares the revision
            "stage": stage_of(card), "by": p.get("by"), "at": p.get("at"), "note": p.get("note"), "history": p.get("history") or [],
            "profile": p.get("profile"),                          # declaration of the supported scope — not a completed measurement
            "gate_g1": p.get("gate_g1"), "gate_g2": ({**g2, "conditions": conds} if g2 else None),
            "condition_gap": _condition_gap((g2 or {}).get("conditions"), cid) if g2 else None,
            "candidate": {k: (card.get("provenance") or {}).get(k) for k in ("candidate_id", "derived", "head_sha256", "test_sources", "scorer_version")},
            "known_limits": list(card.get("known_limits") or []), "accepted_limits": p.get("accepted_limits") or [],
            "note_contract": i18n.t("promote.review_view.note_contract")}


def promote(card_id: str, to: str, by: str, gate_g1: dict | None = None, gate_g2: dict | None = None,
            baseline: dict | None = None, note: str = "", profile: dict | None = None,
            expected_revision: str | None = None) -> dict:
    """Promotes one stage. A person must approve (`by`) and there must be evidence.
    With `expected_revision` (the revision from the review GET), it **rereads inside the card lock and compares**, raising `StaleCard` if they differ —
    so when the card changed between review and save, the approval does not land on an unreviewed candidate (APPROVAL_CONTRACT)."""
    if to not in ("canary", "promoted"):
        raise SystemExit(i18n.source_text(i18n.Msg("promote.promote.bad_stage", to=repr(to))))
    if not (by or "").strip():
        raise SystemExit(i18n.source_text(i18n.Msg("promote.promote.no_approver")))
    with R.card_lock(card_id):
        return _promote_locked(card_id, to, by, gate_g1, gate_g2, baseline, note, profile, expected_revision)


def _promote_locked(card_id, to, by, gate_g1, gate_g2, baseline, note, profile, expected_revision) -> dict:
    card = R.load(card_id)                                    # the read inside the lock — compare against this value and save onto this value
    if not card:
        raise SystemExit(i18n.source_text(i18n.Msg("promote._promote_locked.no_card", card_id=str(card_id))))
    _check_revision(card, expected_revision)
    cur = stage_of(card)
    if UP.get(cur) != to:
        raise SystemExit(i18n.source_text(i18n.Msg("promote._promote_locked.skip_stage", cur=str(cur),
                                                   next=str(UP.get(cur) or i18n.source_text(i18n.Msg("promote._promote_locked.no_next"))), to=str(to))))
    why = check_gates(to, gate_g1, gate_g2, candidate_id=(card.get("provenance") or {}).get("candidate_id"))
    if why:
        raise SystemExit(i18n.source_text(i18n.Msg("promote._promote_locked.blocked", to=str(to))) + "\n  - ".join(why))
    tier = R.gate(card, "deploy")
    if tier != "production" and to == "promoted":
        raise SystemExit(i18n.source_text(i18n.Msg("promote._promote_locked.not_production", tier=str(tier))))
    p = card.get("promotion") or {}
    hist = list(p.get("history") or [])
    hist.append({k: p.get(k) for k in ("stage", "at", "by")} | {"until": _now()})
    card["promotion"] = {
        "stage": to, "at": _now(), "by": by.strip(), "note": note,
        "profile": profile if profile is not None else p.get("profile"),   # declaration of the supported scope — not a measurement
        "gate_g1": gate_g1, "gate_g2": gate_g2,
        # baseline at promotion time — to say later that it 'got worse', the values from then must exist
        "baseline": baseline or {}, "monitor": {k: dict(v) for k, v in MONITOR.items()},
        "history": [h for h in hist if h.get("stage")],
        # limits accepted by the offline evaluation stay in the promotion record too (shown as 'known limits' at approval)
        "accepted_limits": list((gate_g1 or {}).get("disclosures") or []),
    }
    R.save(card)
    return card


def demote(card_id: str, reason: str, by: str, to: str = "canary", expected_revision: str | None = None) -> dict:
    """Demotes from production. Not demoted without a reason. Same card lock and revision comparison as promotion."""
    if not (reason or "").strip():
        raise SystemExit(i18n.source_text(i18n.Msg("promote.demote.no_reason")))
    with R.card_lock(card_id):
        return _demote_locked(card_id, reason, by, to, expected_revision)


def _demote_locked(card_id, reason, by, to, expected_revision) -> dict:
    card = R.load(card_id)
    if not card:
        raise SystemExit(i18n.source_text(i18n.Msg("promote._demote_locked.no_card", card_id=str(card_id))))
    _check_revision(card, expected_revision)
    p = card.get("promotion") or {}
    if stage_of(card) not in ("promoted", "canary"):
        raise SystemExit(i18n.source_text(i18n.Msg("promote._demote_locked.not_demotable", stage=str(stage_of(card)))))
    hist = list(p.get("history") or [])
    hist.append({k: p.get(k) for k in ("stage", "at", "by")} | {"until": _now(), "demoted_reason": reason})
    card["promotion"] = {**p, "stage": to, "at": _now(), "by": (by or i18n.source_text(i18n.Msg("server.api_promote.by_monitor"))).strip(),
                         "demoted_from": stage_of(card), "demoted_reason": reason,
                         "history": [h for h in hist if h.get("stage")]}
    R.save(card)
    return card


def monitor_check(card: dict, observed: dict, auto: str = "mechanical") -> dict:
    """Compares the baseline at promotion time with the current observations.

    `auto`: which conditions to use for **auto-demotion** — `mechanical` (recommended) · `all` · `none`.
    Accuracy conditions have no ground truth live, so **they are not judged unless observed values arrive** (unknown).
    """
    if auto not in ("mechanical", "all", "none"):
        raise SystemExit(i18n.t("promote.monitor_check.bad_auto", auto=repr(auto)))   # the server checks auto before calling — not kept anywhere
    p = card.get("promotion") or {}
    base = p.get("baseline") or {}
    obs = dict(observed)
    # build derived values first — with the baseline fps and the current fps, the drop rate can be computed
    if obs.get("fps_drop_pct") is None and base.get("fps") and obs.get("fps") is not None:
        obs["fps_drop_pct"] = (base["fps"] - obs["fps"]) / base["fps"] * 100
    tripped, unknown = [], []
    for k, spec in MONITOR.items():
        v = obs.get(k)
        if v is None:
            unknown.append({"condition": k, "why": i18n.source_text(i18n.Msg("promote.monitor_check.no_observation"))
                                                   + ("" if spec["mechanical"] else i18n.source_text(i18n.Msg("promote.monitor_check.no_live_truth")))})
            continue
        if float(v) >= float(spec["limit"]):
            tripped.append({"condition": k, "observed": round(float(v), 3), "limit": spec["limit"],
                            "mechanical": spec["mechanical"], "desc": spec["desc"]})
    auto_hit = [t for t in tripped if (auto == "all" or (auto == "mechanical" and t["mechanical"]))]
    alert_only = [t for t in tripped if t not in auto_hit]
    # 'no observation at all' differs from 'checked and no problem' — giving them the same value makes unknown read as fine
    observed_any = any(obs.get(k) is not None for k in MONITOR) or obs.get("fps") is not None
    return {"stage": stage_of(card), "tripped": tripped, "auto_demote": auto_hit, "alert_only": alert_only,
            "unknown": unknown, "auto_mode": auto, "baseline": base, "observed_any": observed_any,
            "action": ("demote" if auto_hit else ("alert" if tripped else ("ok" if observed_any else "unobserved"))),
            "note": i18n.source_text(i18n.Msg("promote.monitor_check.note"))}


def listing() -> list:
    out = []
    for c in R.list_cards():
        p = c.get("promotion") or {}
        out.append({"card_id": c["card_id"], "family": c.get("family"), "stage": stage_of(c),
                    "at": p.get("at"), "by": p.get("by"), "tier": c.get("license_tier"),
                    "accepted_limits": p.get("accepted_limits") or [],
                    "demoted_reason": p.get("demoted_reason")})
    return out


def self_test():
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    import tempfile
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    td = Path(tempfile.mkdtemp(prefix="promote_"))
    (td / "cards").mkdir()
    R.REG_DIR, R.CARDS_DIR = td, td / "cards"      # does not touch the real registry (save uses CARDS_DIR)
    card = R.new_card(source="local_training", name="t", license="efantas-proprietary",
                      family="cosine_head", task="aux-state-classification", adapter="cosine_head")
    R.save(card)
    cid = card["card_id"]
    EVAL_PASS = {"state": "pass", "ok": True, "reasons": [], "disclosures": [KO["self_test.1"]]}
    EVAL_INSUFFICIENT = {"state": "insufficient", "ok": None, "reasons": [KO["self_test.2"]]}
    LIVE = {"decision_match": 1.0, "report_reproduce": 1.0, "fps_drop_pct": 0.0, "ram_drift_mb": -16,
          "conditions": [{"name": "taipei_day", "illumination": "day", "evidence": {"kind": "live", "id": "live_taipei_2026-09-09", "candidate_id": "c1"}},
                         {"name": "seoul_night", "illumination": "night", "evidence": {"kind": "live", "sha": "abcd", "candidate_id": "c1"}}]}
    chk("supported scope: conditions without evidence are not counted", KO["self_test.4"] in "".join(_condition_gap([{"name": "a", "illumination": "day"}, {"name": "b", "illumination": "night"}])), True)
    chk("supported scope: another candidate's evidence is refused", KO["self_test.6"] in "".join(_condition_gap(LIVE["conditions"], candidate_id="c2")), True)
    chk("supported scope: passes with this candidate's evidence", _condition_gap(LIVE["conditions"], candidate_id="c1"), [])
    # supported scope: promotion to production requires 2+ conditions including one with different illumination
    chk("supported scope: no condition → refused", bool(_condition_gap(None)), True)
    chk("supported scope: two of the same lighting → refused", KO["self_test.10"] in "".join(_condition_gap([{"name": "a", "illumination": "day", "evidence": {"id": "e1"}},
                                                                          {"name": "b", "illumination": "day", "evidence": {"id": "e2"}}])), True)
    # revision is the hash of the content the promotion review stands on — it changes when the stage changes
    c0 = {"card_id": "x", "provenance": {"candidate_id": "c1"}, "promotion": {"stage": "candidate"}}
    c1 = {**c0, "promotion": {"stage": "canary"}}
    chk("card_revision changes with the promotion content", card_revision(c0) != card_revision(c1), True)
    rv = review_view({**c1, "promotion": {**c1["promotion"], "gate_g2": LIVE}})
    chk("review_view shows only recorded evidence and gives evidence_ok per condition", all(c["evidence_ok"] for c in rv["gate_g2"]["conditions"]) and rv["profile"] is None, True)
    chk("supported scope: day + night (with evidence) → passes", _condition_gap(LIVE["conditions"]), [])
    chk("supported scope: lighting missing from the profile is not a pass", bool(_condition_gap([{"name": "a"}, {"name": "b"}])), True)
    chk("candidate at first", stage_of(R.load(cid)), "candidate")
    for kw, msg in ((dict(to="promoted", by="u", gate_g1=EVAL_PASS, gate_g2=LIVE), KO["self_test.16"]),
                    (dict(to="canary", by="", gate_g1=EVAL_PASS), KO["self_test.17"]),
                    (dict(to="canary", by="u"), KO["self_test.18"]),
                    (dict(to="canary", by="u", gate_g1=EVAL_INSUFFICIENT), KO["self_test.19"])):
        try:
            promote(cid, **kw); chk(f"refused: {msg}", KO["self_test.21"], KO["self_test.22"])
        except SystemExit as e:
            chk(f"refused: {msg}", msg in str(e), True)
    promote(cid, "canary", KO["self_test.24"], gate_g1=EVAL_PASS, baseline={"fps": 30.0})
    chk("trial", stage_of(R.load(cid)), "canary")
    chk("the accepted limits are in the promotion record", R.load(cid)["promotion"]["accepted_limits"], [KO["self_test.27"]])
    try:
        promote(cid, "promoted", KO["self_test.28"], gate_g2={"decision_match": 1.0}); chk("missing live evidence refused", KO["self_test.30"], KO["self_test.31"])
    except SystemExit as e:
        chk("missing live evidence refused", KO["self_test.33"] in str(e), True)
    promote(cid, "promoted", KO["self_test.34"], gate_g2=LIVE, baseline={"fps": 30.0})
    c = R.load(cid)
    chk("production promotion", (stage_of(c), c["promotion"]["by"]), ("promoted", KO["self_test.36"]))
    chk("the previous stage is in the history", [h["stage"] for h in c["promotion"]["history"]], ["canary"])
    # monitoring — only mechanical conditions are automatic; accuracy is 'unknown' without observations
    m = monitor_check(c, {"fps": 26.0, "tj_c": 70.0, "oom": 0})
    chk("FPS down 13% → subject to auto demotion", [t["condition"] for t in m["auto_demote"]], ["fps_drop_pct"])
    chk("accuracy condition unknown", sorted(u["condition"] for u in m["unknown"]), ["recall_drop_pp", "rider_fp_ratio"])
    m2 = monitor_check(c, {"fps": 30.0, "tj_c": 70.0, "oom": 0, "rider_fp_ratio": 3.0})
    chk("accuracy over the limit only notifies", ([t["condition"] for t in m2["alert_only"]], m2["action"]), (["rider_fp_ratio"], "alert"))
    chk("with auto=all accuracy is automatic too", monitor_check(c, {"fps": 30.0, "rider_fp_ratio": 3.0}, auto="all")["action"], "demote")
    chk("with auto=none only a notice", monitor_check(c, {"fps": 26.0}, auto="none")["action"], "alert")
    # distinguish unknown from fine
    chk("unobserved when there is no observation", monitor_check(c, {})["action"], "unobserved")
    chk("ok when observed with no problem", monitor_check(c, {"fps": 30.0})["action"], "ok")
    try:
        demote(cid, "", KO["self_test.45"]); chk("demotion without a reason refused", KO["self_test.47"], KO["self_test.48"])
    except SystemExit as e:
        chk("demotion without a reason refused", KO["self_test.50"] in str(e), True)
    demote(cid, KO["self_test.51"], KO["self_test.52"])
    c = R.load(cid)
    chk("demotion", (stage_of(c), c["promotion"]["demoted_from"], c["promotion"]["demoted_reason"]),
        ("canary", "promoted", KO["self_test.54"]))
    # if the card changes between review and save, the approval does not land on an unreviewed candidate — reread inside the lock and revision comparison
    chk("review_view gives the approval contract mark", review_view(c)["approval_contract"], "promotion-atomic-v1")
    seen = card_revision(c)                                    # at review time
    other = R.load(cid); other["known_limits"] = [KO["self_test.56"]]; R.save(other)   # changed in the meantime (part of the revision basis)
    try:
        promote(cid, "promoted", KO["self_test.57"], gate_g2=LIVE, expected_revision=seen); chk("approval of a changed card refused (StaleCard)", KO["self_test.59"], KO["self_test.60"])
    except StaleCard as e:
        chk("approval of a changed card refused (StaleCard)", (e.expected == seen, stage_of(R.load(cid))), (True, "canary"))
    try:
        demote(cid, "x", KO["self_test.62"], expected_revision=seen); chk("demotion of a changed card refused too", KO["self_test.64"], KO["self_test.65"])
    except StaleCard:
        chk("demotion of a changed card refused too", True, True)
    chk("saved when the current revision is given", stage_of(promote(cid, "promoted", KO["self_test.68"], gate_g2=LIVE, expected_revision=card_revision(R.load(cid)))), "promoted")
    # even if a card read outside the lock overwrites it bypassing the save function (another path), save_merged keeps the promotion record, and update_card edits inside the lock
    stale = {**R.load(cid), "promotion": None, "compat": {"ok": True}}
    R.save_merged(stale)
    chk("save_merged keeps the promotion record", (stage_of(R.load(cid)), R.load(cid)["compat"]), ("promoted", {"ok": True}))
    R.update_card(cid, lambda k: k.update(note="u"))
    chk("update_card edits inside the lock", (R.load(cid)["note"], stage_of(R.load(cid))), ("u", "promoted"))
    # whether the lock really serializes — when two threads try to promote the same card at once, only one is saved and the other gets StaleCard
    import threading
    fresh = R.new_card(source="local_training", name="t2", license="efantas-proprietary", family="cosine_head", task="aux-state-classification", adapter="cosine_head")
    R.save(fresh); rv0 = card_revision(R.load(fresh["card_id"])); outcomes = []
    def _try():
        try:
            promote(fresh["card_id"], "canary", "u", gate_g1=EVAL_PASS, expected_revision=rv0); outcomes.append("saved")
        except StaleCard:
            outcomes.append("stale")
        except SystemExit:
            outcomes.append("rejected")
    ts = [threading.Thread(target=_try) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    chk("4 concurrent approvals → 1 saved · the rest StaleCard/refused", (outcomes.count("saved"), len(outcomes)), (1, 4))
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    if "--self-test" in sys.argv:
        return self_test()
    ap.add_argument("--list", action="store_true"); ap.add_argument("--card", default=None)
    ap.add_argument("--to", choices=["canary", "promoted"], default=None)
    ap.add_argument("--by", default=""); ap.add_argument("--note", default="")
    ap.add_argument("--gate-g1", default=None, help="replay evaluation report or gate_g1 JSON file")
    ap.add_argument("--gate-g2", default=None, help="live evidence JSON file")
    ap.add_argument("--baseline", default=None, help="baseline JSON file at promotion time (fps etc.)")
    ap.add_argument("--demote", action="store_true"); ap.add_argument("--reason", default="")
    ap.add_argument("--expected-revision", default=None, help="revision of the reviewed card — nothing is saved if it differs")
    a = ap.parse_args()
    if a.list or not a.card:
        for r in listing():
            print(f"{r['card_id']:52} {r['stage']:10} {r.get('at') or '':20} {r.get('by') or ''}"
                  + (f"  ↓ {r['demoted_reason']}" if r.get("demoted_reason") else "")
                  + (f"  ({len(r['accepted_limits'])} accepted limits)" if r["accepted_limits"] else ""))
        return 0
    rd = lambda p: json.loads(Path(p).expanduser().read_text(encoding="utf-8")) if p else None
    if a.demote:
        c = demote(a.card, a.reason, a.by or i18n.source_text(i18n.Msg("server.api_promote.by_monitor")), expected_revision=a.expected_revision)
    else:
        g1 = rd(a.gate_g1)
        g1 = (g1 or {}).get("gate_g1", g1) if isinstance(g1, dict) else g1
        c = promote(a.card, a.to, a.by, gate_g1=g1, gate_g2=rd(a.gate_g2), baseline=rd(a.baseline), note=a.note,
                    expected_revision=a.expected_revision)
    p = c["promotion"]
    print(f"✓ {a.card} → {p['stage']} ({p['by']}, {p['at']})")
    for w in (p.get("accepted_limits") or []):
        print(f"  accepted limit: {w}")
    if p["stage"] == "promoted":
        print("  monitoring started — the baseline is pinned. The conditions are in promote.MONITOR, the auto-demotion scope is monitor_check(auto=…)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
