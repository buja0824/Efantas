"""TaskSpec semantic checks → PlanSpec · readiness (plan generation, feasibility check).

contract checks the form against the Schema; here we check what the Schema cannot (contracts/v0/README §7):
reference existence · duplicates, aggregate.of/output.role_id agreement, the k cap of expressions, the graph (ports · types · cycles · disconnection · required inputs), params_schema, whether models are needed.

Readiness is reported honestly — operations this runner cannot do (string · attribute conditions, find/track, video) are never dropped to make it ready.
  unsupported          not possible in the current setup (no plan is made) + alternatives
  needs_setup          a plan is possible, but model executables · runtime are missing
  ready                ready to run (accuracy evidence separately in quality)
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict, deque

from . import attributes, blocks, contract, device, i18n, langdata
from .logic import expr_issue_pairs

_KO, _EN = langdata.load("ko", "planner"), langdata.load("en", "planner")   # word lists by language: tasks/lang/<language>/planner.json (examples: tasks/lang/ko/planner.md)


def _words(name: str) -> set:
    """One word list of this module with every language joined (a set — which file a word sits in does not matter)"""
    return {*_EN[name], *_KO[name]}


# target name → detector class: Korean names (the everyday Korean word for car covers SUV · truck · motorcycle too, so it maps to vehicle — the SUV in the
# reference photo is COCO truck), the Korean names of COCO objects · animals ('dog' written in Korean in a hand-written spec could not even go
# to the open vocabulary and was rejected; the interpretation LLM writes English, but this is for specs written directly via MCP · the app), the Korean
# names of the domain targets (warehouse_demo — forklift is outside COCO, so the open vocabulary with its English name) and English synonyms.
# Kept whole in the Korean file: its order mixes the two languages, and the order is kept (the interpreter lists the aliases in this order)
CONCEPT_ALIASES = dict(_KO["concept_aliases"])
PERSON_CONCEPT_NAMES = (*_EN["person_concept_names"], *_KO["person_concept_names"])   # target names taken as the class 'person' while no detector is prepared (English · Korean)
SCORE_MIN = 0.5
DEDUP_IOU = 0.5
OPEN_SCORE_MIN = 0.3            # OWLv2 text score (real targets 0.36~0.60, similar other objects 0.15~0.42 — checked by eye on 4 public photos). No measured basis yet


def issue(code: str, message: str, path: str | None = None, user=None) -> dict:
    """One check result. message is the current text (Korean — read by the fix-up feedback of the interpreter and by word parsers), user is the sentence shown to the user (Msg).
    user is kept in a hidden field (_user) — the path to the LLM (interpret.messages_for) drops hidden fields, and places that go out to the user switch to public_issue."""
    return {"code": code, "message": message, **({"path": path} if path else {}), **({"_user": user} if user is not None else {})}


def public_issue(x):
    """Copy of a check result that goes out to the user: hidden fields (starting with '_') removed, and message replaced by the user sentence if there is one,
    in every language — the Korean message of some checks is an instruction to the interpreter's fix-up loop (interpret coverage_gaps · value_gaps ·
    grounding_issues, and the service's feedback on the model's answer), not a sentence for the reader. For the planner's checks the message is the
    sentence's Korean already (test_i18n checks both)."""
    if not isinstance(x, dict):
        return x
    out = {k: v for k, v in x.items() if not str(k).startswith("_")}
    u = x.get("_user")
    if isinstance(u, i18n.Msg):
        out["message"] = u
    return out


def plain_issues(xs) -> list:
    """Source-text copy without hidden fields (for logs · exception text — so no repr of sentence objects slips in). Off a Korean server the message
    is the user sentence in the server's language (the message itself stays Korean by design — issue), so a log line is in one language."""
    def plain(x):
        out = {k: v for k, v in x.items() if not str(k).startswith("_")}
        if i18n.DEFAULT != i18n.KO and isinstance(x.get("_user"), i18n.Msg):
            out["message"] = x["_user"].text(i18n.DEFAULT)
        return out
    return [plain(x) if isinstance(x, dict) else x for x in (xs or [])]


def match_condition_ids(m) -> set:
    """Condition IDs the verdict expression (match) points to — for strict, the leaves of the expression tree; for the old form, condition_ids"""
    if not isinstance(m, dict):
        return set()
    if m.get("semantics") != "strict":
        return set(m.get("condition_ids") or [])
    out = set()

    def walk(e, depth=0):
        if not isinstance(e, dict) or depth > 32:
            return
        if e.get("op") == "condition":
            out.add(e.get("condition_id"))
        for a in e.get("args") or []:
            walk(a, depth + 1)
        if "arg" in e:
            walk(e["arg"], depth + 1)
    walk(m.get("expr"))
    return out


KO = langdata.load("ko", "planner")["texts"]   # Korean texts kept verbatim


def task_issues(task: dict, input_lookup) -> list[dict]:
    """Semantic check of a TaskSpec that passed the Schema. input_lookup(input_id) → registered input or None"""
    out = []
    roles = [r["role_id"] for r in task["roles"]]
    if len(set(roles)) != len(roles):
        out.append(issue("duplicate_role", KO["task_issues.1"], "/roles", i18n.Msg("issue.duplicate_role")))
    for i, r in enumerate(task["roles"]):
        p = r.get("parent_role_id")
        if p is not None and (p not in roles or p == r["role_id"]):
            out.append(issue("bad_parent_role", f"{KO['task_issues.2']}{p}", f"/roles/{i}/parent_role_id", i18n.Msg("issue.bad_parent_role", parent=str(p))))
    cids = [c["condition_id"] for c in task["conditions"]]
    if len(set(cids)) != len(cids):
        out.append(issue("duplicate_condition", KO["task_issues.3"], "/conditions", i18n.Msg("issue.duplicate_condition")))
    for i, c in enumerate(task["conditions"]):
        if c["role_id"] not in roles:
            out.append(issue("unknown_role", f"{KO['task_issues.4']}{c['role_id']}", f"/conditions/{i}/role_id", i18n.Msg("issue.condition_role_missing", role=str(c['role_id']))))
    m = task.get("match")
    if m:
        if m["semantics"] == "strict":
            out += [issue("bad_expression", s, "/match/expr", u) for s, u in expr_issue_pairs(m["expr"], set(cids))]
        else:
            bad = [c for c in m["condition_ids"] if c not in cids]
            if bad:
                out.append(issue("unknown_condition", f"{KO['task_issues.5']}{bad}", "/match/condition_ids", i18n.Msg("issue.unknown_conditions", conditions=str(bad))))
            if m["min_true"] > len(m["condition_ids"]):
                out.append(issue("bad_min_true", KO["task_issues.6"], "/match/min_true", i18n.Msg("issue.bad_min_true")))
    idle = [c for c in cids if c not in match_condition_ids(m)]
    if idle:                                                         # a condition missing from the expression is computed but not used in the verdict — a way for conditions to drop silently
        out.append(issue("unused_condition", f"{KO['task_issues.7']}{', '.join(idle)}{KO['task_issues.8']}", "/match",
                         i18n.Msg("issue.unused_condition", conditions=", ".join(idle))))
    agg = task.get("aggregate")
    if agg and agg["of"] not in roles:
        out.append(issue("unknown_role", f"{KO['task_issues.9']}{agg['of']}", "/aggregate/of", i18n.Msg("issue.aggregate_role_missing", role=str(agg['of']))))
    if task["output"]["role_id"] not in roles:
        out.append(issue("unknown_role", f"{KO['task_issues.10']}{task['output']['role_id']}", "/output/role_id", i18n.Msg("issue.output_role_missing", role=str(task['output']['role_id']))))
    if agg and agg["of"] != task["output"]["role_id"]:
        out.append(issue("output_role_mismatch", KO["task_issues.11"], "/output/role_id", i18n.Msg("issue.output_role_mismatch")))
    used = {task["output"]["role_id"], *((agg or {}).get("of") and [agg["of"]] or [])}
    parent = {r["role_id"]: r.get("parent_role_id") for r in task["roles"]}

    def chain(rid):                                                  # the role and its parents
        seen = []
        while rid and rid not in seen:
            seen.append(rid); rid = parent.get(rid)
        return seen
    core = set(used)
    for rid in list(used):                                           # the parent of a used role is also used
        used.update(chain(rid))
    for c in task["conditions"]:                                     # a condition uses its role only inside the output's family (the plate of a car) — on any other role it describes another target
        if core & set(chain(c["role_id"])):
            used.update(chain(c["role_id"]))
    for i, r in enumerate(task["roles"]):
        if r["role_id"] not in used:
            out.append(issue("unused_role", f"{KO['task_issues.12']}{r['role_id']}'({r['concept']}{KO['task_issues.13']}", f"/roles/{i}",
                             i18n.Msg("issue.unused_role", role_id=str(r['role_id']), concept=str(r['concept']))))
    for i, inp in enumerate(task["inputs"]):
        rec = input_lookup(inp["input_id"])
        if rec is None:
            out.append(issue("unknown_input", f"{KO['task_issues.14']}{inp['input_id']}", f"/inputs/{i}/input_id", i18n.Msg("issue.unknown_input", input_id=str(inp['input_id']))))
        elif rec["kind"] != inp["kind"]:
            out.append(issue("input_kind_mismatch", f"{KO['task_issues.15']}{rec['kind']}{KO['task_issues.16']}", f"/inputs/{i}/kind", i18n.Msg("issue.input_kind_mismatch", kind=str(rec['kind']))))
    return out


ANY_CONCEPTS = _words("any_concepts")
# when the target kind is unknown, as in "what is that?" — find all classes the registered detector knows and number them (capture at question time)


def concept_classes(concept: str, det: dict | None) -> list[str] | None:
    if not det:
        return None
    c = concept.strip().lower()
    if c in ANY_CONCEPTS:
        return list(det["classes"])
    c = CONCEPT_ALIASES.get(c, c)
    if c in det["targets"]:
        return list(det["targets"][c])
    return [c] if c in det["classes"] else None


def open_vocab_query(concept: str) -> str | None:
    """English name to feed open-vocabulary detection. Only English common nouns are accepted — Korean names are not translated here (the LLM of the interpretation step writes English)."""
    c = re.sub(r"\s+", " ", concept.strip().lower())
    c = re.sub(r"^(a|an|the) ", "", c)
    return c if re.fullmatch(r"[a-z][a-z \-]{0,40}", c) else None


def norm_text(t, case_sensitive: bool = False) -> str:
    """For text comparison: keep only letters · digits (drop spaces · symbols). If case-insensitive, upper-case — '12X 3456' == '12X3456' (a Korean number plate).
    Letters of any script are kept (kana · Cyrillic · Arabic, etc.). When only Hangul · Latin · digits were kept, a condition value in another script became an empty string
    and matched every text read. Full-width digits · Latin letters are normalized to half-width."""
    t = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(t or "")))
    return t if case_sensitive else t.upper()


STRUCTURAL = ("relation_not_supported", "text_output_not_supported")   # the template cannot read the structure of this spec — later checks (target · attribute) would rest on a misread structure, so they are not included


def _unread_parts(task: dict, roles: dict, out_role: dict, reading: bool = False) -> tuple[list, list]:
    """Spec fields the plan template does not read → (reason, alternatives). Making it ready while leaving them unread would silently narrow the request:
    output targets picked by a relation (output roles with a parent) · outputs that read text out of a video · remote execution · caps whose observance cannot be checked · text conditions with no text to compare.
    reading = whether this template accepts outputs that read text (the target is a text line or a vehicle plate) — only photos and the live 'current scene' accept it."""
    reasons, alts = [], []
    par = out_role.get("parent_role_id")
    textual = is_text_concept(out_role["concept"]) or is_plate_concept(out_role["concept"])
    if textual and not reading:
        reasons.append(_reason("text_output_not_supported", i18n.t("plan.reason.video_text_output"), capability="ocr.output"))
        alts.append(i18n.t("plan.alt.capture_or_plate_condition"))
    elif is_plate_concept(out_role["concept"]) and not par:
        reasons.append(_reason("text_output_not_supported", i18n.t("plan.reason.plate_output_needs_vehicle"),
                               capability="ocr.output"))
        alts.append(i18n.t("plan.alt.plate_parent_vehicle"))
    elif par and not textual:
        pc = (roles.get(par) or {}).get("concept", par)
        reasons.append(_reason("relation_not_supported", i18n.t("plan.reason.relation", parent=str(pc), concept=str(out_role['concept'])), capability="relation"))
        alts.append(i18n.t("plan.alt.drop_relation", concept=str(out_role['concept']), parent=str(pc)))
    cons = task.get("constraints") or {}
    if cons.get("execution") == "remote":
        reasons.append(_reason("execution_not_supported", i18n.t("plan.reason.remote_execution"), capability="remote"))
        alts.append(i18n.t("plan.alt.execution_local"))
    for key in ("max_memory_mb", "max_latency_ms"):
        if cons.get(key) is not None:
            reasons.append(_reason("constraint_not_supported", i18n.t("plan.reason.constraint_unverifiable", key=str(key), label=i18n.Msg(
                "plan.constraint.max_memory_mb" if key == "max_memory_mb" else "plan.constraint.max_latency_ms")), capability=f"constraint:{key}"))
            alts.append(i18n.t("plan.alt.drop_constraint", key=str(key)))
    for c in task["conditions"]:
        if c["kind"] == "text" and not norm_text(c.get("value")):
            reasons.append(_reason("value_not_supported", i18n.t("plan.reason.text_value_empty", condition_id=str(c['condition_id']), value=str(c.get('value'))),
                                   capability="text_predicate:value"))
    return reasons, alts


HINT_KIND = "maybe_in_text_condition"                    # kind of the unexpressed_hints field of the interpretation (interpret.unexpressed_hints) — 'containing 7' may have been captured by the text condition contains '7'


def _and_ids(e, depth: int = 0) -> list:
    """Condition IDs reached from the root through 'and' (all) only — nothing under not · or · at-least-N is included (conditions tied by 'and' beside them are included)"""
    if not isinstance(e, dict) or depth > 64:
        return []
    if e.get("op") == "condition":
        return [e["condition_id"]] if isinstance(e.get("condition_id"), str) else []
    if e.get("op") == "all" and isinstance(e.get("args"), list):
        return [c for a in e["args"] for c in _and_ids(a, depth + 1)]
    return []


def positive_condition_ids(m) -> set:
    """Condition IDs that must hold in the verdict expression (match, strict) — those reached from the root through 'and' only. For the old form, an empty set (such conditions are not said to be 'specified')"""
    return set(_and_ids(m.get("expr"))) if isinstance(m, dict) and m.get("semantics") == "strict" else set()


def text_condition_in_plan(plan: dict | None, hint) -> bool:
    """The text condition of the hint is in this plan as is (ID · operator · value), is reached from the root of the verdict expression through 'and' only, and came from the same task (task_sha256) —
    i.e. whether the plan · answer may say it is 'specified'. Otherwise (unknown kind · broken link · another task · a condition under not · or) the caller writes 'not captured', as before.
    Calling a condition under not 'specified' would make a result found opposite to the request read as if it matched the request."""
    if not isinstance(hint, dict) or hint.get("kind") != HINT_KIND or not isinstance(plan, dict):
        return False
    if not isinstance(hint.get("task_sha256"), str) or hint["task_sha256"] != plan.get("task_sha256"):
        return False
    nodes = [n for n in (plan.get("nodes") if isinstance(plan.get("nodes"), list) else []) if isinstance(n, dict) and isinstance(n.get("params"), dict)]
    if not any(n.get("block") == "match.parent" and hint.get("condition_id") in positive_condition_ids(n["params"].get("match")) for n in nodes):
        return False
    want = (hint.get("condition_id"), hint.get("operator"), hint.get("value"))
    return any(isinstance(c, dict) and (c.get("condition_id"), c.get("operator"), c.get("value")) == want
               for n in nodes if n.get("block") == "predicate.text" for c in (n["params"].get("conditions") or []))


def condition_items(rows) -> list:
    """(request part, hint) pairs as sentences "'part' → target operator 'value'" (joined with i18n.joined) — showing the condition value too lets the user see a mismatch like 'containing 17' ↔ '7' right away"""
    return [i18n.Msg("plan.condition_item", part=str(x), concept=str(h.get("concept")), operator=str(h.get("operator")), value=str(h.get("value"))) for x, h in rows]


def with_unexpressed(plan: dict, parts: list, side: dict | None = None, msgs: dict | None = None, hints: list | None = None) -> dict:
    """Write the request parts the interpretation could not fit into the spec at the very start of the quality notes of the plan — so readers of the result do not take it as 'the whole request was done'.
    side: the side slot filled by build — the IDs and values of the quality notes are updated too (resolved in the request language in responses). The parts not captured (words of the request) are values, so they are not translated.
    hints: unexpressed_hints of the interpretation (same order as parts) — parts whose text condition is in this plan as is are written separately, instead of 'not captured', as
    'may have been captured by a text condition of the plan — check that it matches', with condition · operator · value. Otherwise as before."""
    hs = list(hints) if isinstance(hints, list) else []
    rows = [(str(x).strip()[:200], hs[i] if i < len(hs) else None, i) for i, x in enumerate(parts or []) if str(x).strip()][:8]
    if not rows:
        return plan
    box = side.setdefault("messages", {}) if isinstance(side, dict) else {}
    q = dict(plan.get("quality") or {})
    out = {**plan, "quality": q}
    before = i18n.kept(out, "quality.scope", side=box)                 # the kept sentence (when the text at that place is unchanged) — otherwise the written text
    um = {int(k): m for k, m in ((k, i18n.stored(v)) for k, v in (msgs.items() if isinstance(msgs, dict) else ()) if str(k).isdigit()) if m is not None}
    held = [(x, h) for x, h, _ in rows if text_condition_in_plan(plan, h)]
    plain = [(x, i) for x, h, i in rows if not text_condition_in_plan(plan, h)]
    pieces = []
    if plain:
        xs = [x for x, _ in plain]
        other = (" / ".join(f"'{x}'" for x in _short_all(xs, 80)) if not um                       # other languages shorten long parts · parts the server composed (sentences of the note) in that language
                 else i18n.joined([i18n.joined(["'", um[i], "'"], "") if i in um else f"'{s}'" for (_, i), s in zip(plain, _short_all(xs, 80))], " / "))
        ko = " / ".join(f"'{x}'" for x in xs) if i18n.DEFAULT == i18n.KO else " / ".join(f"'{i18n.ko_text(um[i])}'" if i in um else f"'{x}'" for x, i in plain)   # a part the server composed: its Korean
        pieces += [i18n.Msg("plan.scope.unexpressed", parts=i18n.forms(ko, other)), " "]
    if held:
        pieces += [i18n.Msg("plan.scope.maybe_in_condition", items=i18n.joined(condition_items(held), " / ")), " "]
    scope = i18n.source_clip(i18n.joined([*pieces, before if isinstance(before, i18n.Msg) else str(q.get("scope") or "")], ""), 4000)
    i18n.keep(out, "quality.scope", scope, cut=SENTENCE_CAP, side=box, middle=True)
    contract.validate("plan", out)
    return out


def _cond_reason(condition_id, why, domain: str | None = None) -> str:
    """Reason prefixed with the condition ID. If the reason is a sentence (Msg) it is resolved in the requested language together; if it is text (a source without an ID) the original template is kept — so no Korean slips into the English template."""
    if not isinstance(why, i18n.Msg):
        return i18n.source_text(i18n.Msg("plan.reason.condition_problem", condition_id=str(condition_id), reason=str(why))) \
            + (i18n.source_text(i18n.Msg("planner._cond_reason.domain_suffix", domain=str(domain))) if domain else "")
    if domain:
        return i18n.t("plan.reason.condition_problem_in_domain", condition_id=str(condition_id), reason=why, domain=str(domain))
    return i18n.t("plan.reason.condition_problem", condition_id=str(condition_id), reason=why)


def _reason(code, message, node_id=None, capability=None):
    r = {"code": code, "message": message}
    if node_id:
        r["node_id"] = node_id
    if capability:
        r["required_capability"] = capability
    return r


def _no_detector_reason(node_id):
    """Explain why there is no detector according to the install stage. Without the runtime folder an install is needed; if installed but with no deploy record (the first state of a fresh install),
    the default detector must be prepared — do not tell someone who finished installing to 'install'."""
    if device.runtime_dir().is_dir():
        return _reason("detector_not_deployed", i18n.Msg("plan.need.detector_not_deployed"), node_id=node_id, capability="detect")
    return _reason("device_runtime_missing", i18n.Msg("plan.need.runtime_missing"), node_id=node_id, capability="detect")


PLATE_CONCEPTS = _words("plate_concepts")
PLATE_SCORE_MIN = 0.5
OCR_SCORE_MIN = 0.8
OCR_MIN_CHARS = 4
PLATE_QUALITY = {"confirmed": False, "basis": "probe",
                 "scope": i18n.Msg("plan.scope.plate_probe"),                   # isolated trial — the text lives in the language files (source text as is)
                 "metrics": {"ocr_7_samples": 60, "ocr_7_correct": 57, "ocr_7_unknown": 3, "ocr_7_wrong": 0, "non_plate_false_7": 0}}


TEXT_CONCEPTS = _words("text_concepts")
# names that make the text line itself the target — found by text localization (detect.text). "text on a sign" is a child role under the sign (parent), "text in the photo" is used without a parent
TEXT_SCORE_MIN = 0.5            # score threshold for text line locations (default of the localization model)
TEXT_MIN_CHARS = 1              # unlike plates (4 characters), single-character marks are read too
TEXT_NOTE = i18n.t("plan.scope.text_reading", lang="ko")        # scope note of text-reading plans (source text) — put into plans by ID (plan.scope.text_reading)


def is_text_concept(concept: str) -> bool:
    return str(concept or "").strip().lower() in TEXT_CONCEPTS


def is_plate_concept(concept: str) -> bool:
    return concept.strip().lower() in PLATE_CONCEPTS


PLAN_EDITS = {   # plan edit contract: keep the task intent (TaskSpec) and choose only how it runs. The server makes a new revision with the same checks
    "detector": {"values": ["coco", "open"]},
    "score_min": {"min": 0.1, "max": 0.9, "defaults": {"coco": 0.5, "open": 0.3, "hf": 0.5, "hf_onnx": 0.25}},
    "verifier": {"values": [True, False]},
    "duration_s": {"min": 5, "max": 600, "default": 20},
}


def plan_edits() -> dict:
    """The plan edit contract as published: PLAN_EDITS with the meaning of each item attached in the requested language. Value checks use PLAN_EDITS as is."""
    meaning = {"detector": i18n.t("plan.edit.detector"), "score_min": i18n.t("plan.edit.score_min"), "verifier": i18n.t("plan.edit.verifier"),
               "duration_s": i18n.t("plan.edit.duration_s")}
    return {k: {**v, "meaning": meaning[k]} for k, v in PLAN_EDITS.items()}
LIVE_DURATION_S = 20.0


SELECT_ATTRS = _words("select_attrs")
# selected-target condition: {"kind": "attribute", "attribute": "selected", "operator": "equals", "value": "<run_id>:<object_id>" | "box:x1,y1,x2,y2@seconds"}
# contract v0 has no 'selected target' field, so a reserved attribute-condition name is used (the intent stays in the TaskSpec).


EXAMPLE_ATTRS = _words("example_attrs")
# example similarity (CLIP image cosine): candidate · false threshold 0.45, true threshold 0.55, allowed gap to the most similar target in the same scene 0.15.
# set from 11 test images of 2 characters: Tux 0.58~0.71 · best in scenes without it 0.39; Android robot 0.80~0.90, while signs · other sculptures in the same scene scored 0.57~0.65.
EX_SIM_MIN, EX_TRUE_MIN, EX_MARGIN = 0.45, 0.55, 0.15
# example condition: {"kind": "attribute", "attribute": "example", "operator": "equals", "value": "<reference image input_id>[#x1,y1,x2,y2]"}
# finds a target unknown by name (characters, etc.) from one reference image. Contract v0 has no reference input field, so a reserved attribute-condition name is used.


def is_example(c: dict) -> bool:
    return c.get("kind") == "attribute" and re.sub(r"^.*[.]", "", str(c.get("attribute", "")).strip().lower()) in EXAMPLE_ATTRS


def _example_cond(conds, out_role, resolve_example, unsupported, alternatives):
    """Resolve one example condition into (condition, {input_id, sha256, bbox?}). (None, None) if absent."""
    cond, example = None, None
    for c in [c for c in conds if is_example(c)]:
        if c["role_id"] != out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.example_on_other_role", condition_id=str(c['condition_id'])), capability="detect.example"))
        elif attributes.is_person_target(CONCEPT_ALIASES.get(out_role["concept"].strip().lower(), out_role["concept"].strip().lower()), out_role["concept"]):
            unsupported.append(_reason("example_person_not_supported", i18n.t("plan.reason.example_person"),
                                       capability="identity"))
        elif cond is not None:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.example_one_only"), capability="detect.example:multi"))
        else:
            got = resolve_example(str(c["value"])) if resolve_example else {"error": ("example_not_supported", i18n.Msg("plan.reason.example_unresolvable_here"))}
            if got.get("error"):
                unsupported.append(_reason(got["error"][0], _cond_reason(c["condition_id"], got["error"][1]), capability="detect.example"))
                alternatives.append(i18n.t("plan.alt.example_value_format"))
            else:
                cond, example = c, got
    return cond, example


def _example_node(cond: dict, rid: str) -> dict:
    return {"node_id": "exa", "block": "attribute.example", "block_version": blocks.V, "model": dict(EXAMPLE_REF),
            "params": {"role_id": rid, "condition_id": cond["condition_id"], "attribute": cond["attribute"], "operator": cond["operator"],
                       "true_min": EX_TRUE_MIN, "false_max": EX_SIM_MIN, "margin": EX_MARGIN}}


def _ex_note():
    """Scope note (sentence) of a plan that searches by reference image — appended after the quality notes with one space"""
    return i18n.Msg("plan.scope.example", true_min=str(EX_TRUE_MIN), margin=str(EX_MARGIN))


IDENTITY_ATTRS = _words("identity_attrs")
FACE_KEEP = 8                    # video: number of face observations kept per target (one per second, sharpest first)
# person identification condition: {"kind": "attribute", "attribute": "identity", "operator": "equals", "value": "<person_id>"} — person roles only.
# must be turned on in the settings (off by default). If off, unsupported(policy_identity_disabled) — the planner does not secretly switch to another method.


def is_identity(c: dict) -> bool:
    return c.get("kind") == "attribute" and re.sub(r"^.*[.]", "", str(c.get("attribute", "")).strip().lower()) in IDENTITY_ATTRS


def _identity_cond(conds, out_role, resolve_identity, live, unsupported, alternatives):
    """Resolve one person identification condition into (condition, {person_id, references, models_ready}). (None, None) if absent."""
    cond, ident = None, None
    for c in [c for c in conds if is_identity(c)]:
        ck = out_role["concept"].strip().lower()
        if c["role_id"] != out_role["role_id"] or CONCEPT_ALIASES.get(ck, ck) != "person":
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.identity_on_other_role", condition_id=str(c['condition_id'])), capability="identity.face"))
        elif cond is not None:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.identity_one_only"), capability="identity.face:multi"))
        else:
            got = resolve_identity(str(c["value"]), live) if resolve_identity else {"error": ("policy_identity_disabled", i18n.Msg("plan.reason.identity_unsupported_here"))}
            if got.get("error"):
                unsupported.append(_reason(got["error"][0], _cond_reason(c["condition_id"], got["error"][1]), capability="identity.face"))
                alternatives.append(i18n.t("plan.alt.identity_turn_on" if got["error"][0].startswith("policy_") else "plan.alt.identity_value_format"))
            else:
                cond, ident = c, got
    return cond, ident


def _identity_node(cond: dict, rid: str, ident: dict) -> dict:
    from . import identity
    return {"node_id": "idf", "block": "identity.face", "block_version": blocks.V, "model": identity.model_ref("recognizer"),
            "params": {"role_id": rid, "condition_id": cond["condition_id"], "attribute": cond["attribute"], "operator": cond["operator"],
                       "person_id": ident["person_id"], "references": ident["references"], "true_min": identity.TRUE_MIN, "false_max": identity.FALSE_MAX,
                       "reference_rule": "centroid" if len(ident["references"]) >= 2 else "max",   # with several references, compare against the mean feature
                       "face_min_px": identity.FACE_MIN_PX, "terms_version": identity.TERMS_VERSION, "face_detector": identity.model_ref("detector")}}


def _excluded_note(ident: dict):
    """One line on why collected references were excluded (None if nothing was excluded) — collection off or on hold gives that reason, otherwise 'live identification with collected references'"""
    n = ident.get("collected_excluded")
    if not n:
        return None
    return i18n.Msg("plan.scope.collected_excluded_collect_off" if ident.get("excluded_by") == "collect_enabled" else "plan.scope.collected_excluded", count=str(n))


def _rate_text(m: dict, values: dict, key: str):
    """A measured identity rate as a sentence in the request language, from its values (calibration/identity_thresholds.json metrics_text_values);
    the English text of the file (metrics.<key>) as is when its values are missing or odd."""
    v = values.get(key) if isinstance(values, dict) else None
    whole = lambda x: isinstance(x, int) and not isinstance(x, bool) and x >= 0                                 # noqa: E731 — counts: whole numbers only
    share = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1                   # noqa: E731 — rates: finite, 0…1
    if isinstance(v, dict) and whole(v.get("count")) and whole(v.get("pairs")):
        if key == "far_at_true_min_text" and share(v.get("bound")):
            return i18n.Msg("plan.scope.identity_far", count=str(v["count"]), pairs=f"{v['pairs']:,}", bound=f"{v['bound']:.1%}")
        if key == "frr_at_true_min_text" and share(v.get("rate")):
            return i18n.Msg("plan.scope.identity_frr", count=str(v["count"]), pairs=f"{v['pairs']:,}", rate=f"{v['rate']:.1%}")
    return str(m.get(key))


def _identity_quality(q: dict) -> dict:
    from . import identity
    cal = identity.calibration()
    m = (cal.get("metrics") or {})
    vals = cal.get("metrics_text_values")
    note = i18n.joined([i18n.Msg("plan.scope.identity_method", true_min=str(identity.TRUE_MIN), false_max=str(identity.FALSE_MAX)), " ",
                        i18n.Msg("plan.scope.identity_measured", pairs=f"{m.get('pairs'):,}", true_min=str(identity.TRUE_MIN),
                                 far=_rate_text(m, vals, "far_at_true_min_text"), frr=_rate_text(m, vals, "frr_at_true_min_text"))
                        if m else i18n.Msg("plan.scope.identity_unmeasured"), " ",
                        i18n.Msg("plan.scope.identity_centroid"), " ", i18n.Msg("plan.scope.identity_data_limits")], "")
    # 'do not disadvantage anyone on the result alone' goes at the very start of the quality notes — at the end, the 4000-character cut would remove that sentence in long plans
    return {**q, "confirmed": False, "basis": "measured" if m else "none",
            "scope": i18n.source_clip(i18n.joined([i18n.Msg("plan.scope.identity_lead"), " ", q["scope"], " ", note], ""), 4000),
            **({"metrics": {**(q.get("metrics") or {}), **{f"identity_{k}": (_rate_text(m, vals, k) if isinstance(v, str) and k.endswith("_text") else v)
                                                           for k, v in m.items() if isinstance(v, (int, float, str, bool))}}} if m else {})}


def _identity_needs(ident: dict) -> list:
    return [] if ident.get("models_ready") else [_reason("model_artifact_missing", i18n.Msg("plan.need.face_models_missing"), node_id="idf", capability="identity.face")]


def _identity_licenses() -> list:
    from . import identity
    return identity.license_entries(msgs=True)


def is_selection(c: dict) -> bool:
    return c.get("kind") == "attribute" and re.sub(r"^.*[.]", "", str(c.get("attribute", "")).strip().lower()) in SELECT_ATTRS


def build(task: dict, task_sha256: str, input_rec: dict, plan_id: str, revision: int, overrides: dict | None = None,
          resolve_selection=None, resolve_example=None, resolve_identity=None, resolve_person_phrase=None, side: dict | None = None) -> tuple[dict | None, dict]:
    """→ (PlanSpec or None, readiness). For unsupported, no plan is made.
    side: a dict that receives what is kept beside the saved plan — messages (IDs and values of the sentences written in the plan · side fields of i18n.keep) · facts (facts outside the plan: excluded_references).
    The plan document keeps only the source (Korean) text (fingerprint unchanged). The reason of an unsaved plan (unsupported) is text in the request language, as now.
    Supported shapes (one image):
      A. count, no conditions                          → detect → dedup → count → output.answer
      B. find/count + string condition on a child role → detect → dedup → detect.within → ocr.text → predicate.text → match.parent
         (e.g. vehicles whose plate contains 7)        → (for count: objects.filter → count) → output.matches"""
    n_text = sum(1 for c in task["conditions"] if c["kind"] == "text")
    if n_text > MAX_NODE_CONDITIONS:                                # cap on text-condition blocks — exceeding it crashes the plan self-check (500). Return it as a reason instead
        return None, {"state": "unsupported", "alternatives": [],
                      "reasons": [_reason("condition_not_supported", i18n.t("plan.reason.too_many_conditions", what=i18n.Msg("plan.what.text_conditions"), max=str(MAX_NODE_CONDITIONS),
                                                                  given=str(n_text)), capability="predicate.text:too_many")]}
    det = device.detector()
    dev = device.local_device()
    live = input_rec["kind"] in ("camera", "screen")
    out_c = next((r["concept"] for r in task["roles"] if r["role_id"] == task["output"]["role_id"]), "")
    reads = (is_text_concept(out_c) or is_plate_concept(out_c)) and task["action"] in ("find", "count")       # requests that read text out read it from the current scene
    concept_of = {r["role_id"]: r["concept"] for r in task["roles"]}
    by_text = task["action"] == "find" and any(c["kind"] == "text" and is_text_concept(concept_of.get(c["role_id"], "")) for c in task["conditions"])
    # live "how many now" = one current scene, like a photo. Finding objects with text on them (not plates) also looks at the current scene — text lines are read from one scene only
    snapshot = live and (reads or by_text or (task["action"] == "count" and (task.get("aggregate") or {}).get("scope") == "frame"))
    if input_rec["kind"] == "video" or (live and not snapshot):   # video · live session: detection + tracking
        return _build_video(task, task_sha256, input_rec, plan_id, revision, det, dev, overrides or {}, resolve_selection, resolve_example, resolve_identity,
                            resolve_person_phrase, side=side)
    roles = {r["role_id"]: r for r in task["roles"]}
    agg = task.get("aggregate") or {}
    out_role = roles[task["output"]["role_id"]]
    conds = task["conditions"]
    unsupported, alternatives = [], []

    if task["action"] not in ("count", "find"):
        unsupported.append(_reason("action_not_supported", i18n.t("plan.reason.photo_action", action=str(task['action'])), capability=task["action"]))
    if task["output"]["kind"] != "answer":
        unsupported.append(_reason("output_kind_not_supported", i18n.t("plan.reason.photo_output_kind", kind=str(task['output']['kind'])),
                                   capability=f"output.{task['output']['kind']}"))
        alternatives.append(i18n.t("plan.alt.photo_output_answer"))
    if agg and agg["scope"] != "frame":
        unsupported.append(_reason("scope_not_supported", i18n.t("plan.reason.photo_count_scope", scope=str(agg['scope'])), capability=f"count:{agg['scope']}"))
    if input_rec["kind"] != "image" and not snapshot:
        unsupported.append(_reason("input_kind_not_supported", i18n.t("plan.reason.input_kind", kind=str(input_rec['kind'])),
                                   capability=f"source.{input_rec['kind']}"))
    more, alts = _unread_parts(task, roles, out_role, reading=True)
    unsupported += more
    alternatives += alts
    if any(u["code"] in STRUCTURAL for u in more):
        return None, {"state": "unsupported", "reasons": unsupported, "alternatives": alternatives}
    if (overrides or {}).get("duration_s") is not None:
        unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.duration_needs_watching_plan"),
                                   capability="source.session"))
    if is_text_concept(out_role["concept"]) or is_plate_concept(out_role["concept"]):     # outputs that read text out (text lines · text on signs · vehicle plates)
        return _build_reading(task, task_sha256, input_rec, plan_id, revision, det, dev, overrides or {}, snapshot, unsupported, alternatives, side=side)
    if snapshot and any(is_identity(c) for c in conds):                # person identification on one live scene is not enabled (face masking of evidence images was not verified on live scenes)
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.identity_live_snapshot"),
                                   capability="identity.face:snapshot"))
        conds = [c for c in conds if not is_identity(c)]
    if any(is_selection(c) for c in conds):
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.selected_needs_video"),
                                   capability="select.track"))
        alternatives.append(i18n.t("plan.alt.selected_source_video"))
        conds = [c for c in conds if not is_selection(c)]
    ex_cond, example = _example_cond(conds, out_role, resolve_example, unsupported, alternatives)   # search by reference image
    conds = [c for c in conds if not is_example(c)]
    id_cond, ident = _identity_cond(conds, out_role, resolve_identity, False, unsupported, alternatives)   # real-person identification (only when turned on in the settings)
    conds = [c for c in conds if not is_identity(c)]

    child = None
    self_attrs = []                                              # [(condition, part list)] — attributes of the output target itself
    ckey = CONCEPT_ALIASES.get(out_role["concept"].strip().lower(), out_role["concept"].strip().lower())
    ov = overrides or {}
    classes = concept_classes(out_role["concept"], det)
    open_q = open_vocab_query(ckey) if det is not None and classes is None else None       # to the English name of an alias, like the Korean word for forklift → forklift
    if ov.get("detector") == "open" and det is not None:            # the user chose the open vocabulary — aliases (the Korean 'person' → person) go to their English names
        c0 = out_role["concept"].strip().lower()
        open_q = open_vocab_query(CONCEPT_ALIASES.get(c0, c0))
        if open_q is None:
            unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.open_detector_needs_english", concept=str(out_role['concept'])), capability="detect.open"))
        classes = None
    elif ov.get("detector") == "coco":
        open_q = None
        if det is not None and classes is None:
            unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.coco_lacks_concept", concept=str(out_role['concept'])), capability="detect"))
    xd = _extra_detector(ckey, det, classes, ov)                  # a detection model registered (fetched) in the model library — used before the open vocabulary if present
    if xd:
        open_q = None
    if example:                                                     # with an example condition, search by the reference image, not by name
        classes, open_q, xd = None, None, None
    od = device.open_detector() if (open_q or example) else None
    noun = open_q or (classes[0] if classes else None) or open_vocab_query(ckey) or "object"   # the name for the object-color sentence template
    unknown = det is not None and classes is None and open_q is None and xd is None and not example
    sink = ([], []) if unknown else (unsupported, alternatives)   # if the target is unknown, the attribute vocabulary cannot be set either — attribute reasons based on 'object' would be wrong guidance, so they are not included
    free = []                                                     # attribute conditions outside the vocabulary = free phrases [(condition, sentence)] — candidate order only, no verdict; the confirmation step decides
    if not example:
        _person_concept_issue(open_q, out_role, unsupported, alternatives)
    person_like = _person_like(ckey, out_role["concept"], classes, open_q)
    choice, self_attrs = _choose_attrs(conds, out_role, roles, ckey, noun, *sink, free=free, person_like=person_like)
    target_type = choice["target_type"] if choice else (attributes.TARGET_OF_CONCEPT.get(ckey) or "object")
    person_like = person_like or any(ph.get("person_phrase") for _, ph in free)   # the phrase says 'what kind of person' (even if the target name is broad or an unknown word)
    phrase_policy = _person_phrase_policy(free, person_like, resolve_person_phrase, *sink)
    for c in conds:
        role = roles[c["role_id"]]
        if c["kind"] == "attribute":
            if c["role_id"] != out_role["role_id"]:
                unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.attribute_on_child_role", condition_id=str(c['condition_id'])),
                                           capability="attribute:nested"))
            continue
        elif c["role_id"] == out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.text_on_output_itself", condition_id=str(c['condition_id'])),
                                       capability="text_predicate:self"))
        elif role.get("parent_role_id") != out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.text_role_not_direct_child", condition_id=str(c['condition_id']), role_id=str(role['role_id'])),
                                       capability="text_predicate:nested"))
        elif not (is_plate_concept(role["concept"]) or is_text_concept(role["concept"])):
            unsupported.append(_reason("concept_not_detectable", i18n.t("plan.reason.child_text_plate_or_text_only", concept=str(role['concept'])),
                                       capability=f"detect.within:{role['concept']}"))
        elif child and child["role_id"] != role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.one_child_role_only"), capability="detect.within:multi"))
        else:
            child = role
    child_text = child is not None and is_text_concept(child["concept"])     # the child is not a plate but a text line (text on signs · screens · labels)

    if det is not None and classes is None and open_q is None and xd is None and not example and not ov.get("detector"):
        known = sorted(set(det["targets"]) | set(det["classes"]))
        unsupported.append(_reason("concept_not_detectable", i18n.t("plan.reason.concept_unknown_owlv2", concept=str(out_role['concept'])), capability=f"detect:{out_role['concept']}"))
        alternatives.append(i18n.t("plan.alt.detectable_targets", targets=", ".join(known[:40]) + (" …" if len(known) > 40 else "")))
        alternatives.append(i18n.t("plan.alt.english_name_owlv2"))
    if open_q and child is not None and not child_text:
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.plate_in_open_vocabulary"), capability="detect.within:open"))
    with_plate = child is not None and not unsupported               # text condition of the child (plate or text line)
    with_attr = bool(self_attrs) and not unsupported
    with_free = bool(free) and not unsupported                       # free-phrase condition — only ranked by CLIP similarity to the phrase (same matcher engine)
    pd = device.plate_detector() if with_plate and not child_text else None
    clip_attr = with_attr and target_type != "object"                # object color is a pixel rule (attribute.color) — no CLIP matcher needed
    with_ex = example is not None and not unsupported
    with_id = ident is not None and not unsupported
    mt = device.matcher() if (clip_attr or with_ex or with_free) else None
    licenses = (([_xlib().license_entry(xd, msgs=True)] if xd else [device.open_license(od, msgs=True)] if od else ([device.license_entry(det, msgs=True)] if det else []))
                + ([device.text_license(msgs=True)] if with_plate and child_text else [device.plate_license(pd, msgs=True), device.ocr_license(msgs=True)] if with_plate else [])
                + ([device.matcher_license(mt, msgs=True)] if (clip_attr or with_ex or with_free) and mt else [])
                + (_identity_licenses() if with_id else []))
    if det and (task.get("constraints") or {}).get("commercial_only"):
        bad = [l for l in licenses if l["commercial_use"] != "allowed"]
        if bad:
            unsupported.append(_reason("license_filter", i18n.t("plan.reason.license_filter", models=", ".join(f"{l['card_id']}({l['commercial_use']})" for l in bad)),
                                       capability="license"))
            alternatives.append(i18n.t("plan.alt.license_filter"))
    if unsupported:
        return None, {"state": "unsupported", "reasons": unsupported, "alternatives": alternatives}

    needs = []
    if det is None:
        needs.append(_no_detector_reason("det"))
        classes = ["person"] if out_role["concept"].strip().lower() in PERSON_CONCEPT_NAMES else [out_role["concept"]]
    elif xd is not None:
        if not _xlib().status(xd)["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.library_weights_missing", model=str(_xlib().display(xd))),
                                 node_id="det", capability="detect.hf"))
    elif od is not None:
        if not od["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.open_weights_missing", hf_id=str(od['hf_id'])),
                                 node_id="det", capability="detect.open"))
    elif not det["engine_exists"]:
        needs.append(_reason("model_artifact_missing", i18n.Msg("plan.need.detector_engine_missing", engine=str(det['engine'])),
                             node_id="det", capability="detect"))
    if clip_attr:
        needs += _matcher_needs(mt)
    elif with_free:
        needs += _matcher_needs(mt, "phr", "attribute.phrase")
    if with_ex and not (mt and mt["engine_exists"]):
        needs.append(_reason("model_artifact_missing", i18n.Msg("plan.need.example_engine_missing"), node_id="det", capability="detect.example"))
    if with_id:
        needs += _identity_needs(ident)
    if with_plate:
        if pd is not None and not pd["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.plate_weights_missing", hf_id=str(pd['hf_id'])),
                                 node_id="plate", capability="detect.within"))
        needs += _ocr_needs(text_lines=child_text)
    model = ((_xlib().model_ref(xd) if xd else device.open_model_ref(od) if od else device.model_ref(det)) if det
             else {"card_id": "unknown", "revision": "unknown", "runtime": "unknown"})
    rid = out_role["role_id"]
    det_node = ({"node_id": "det", "block": "detect.example", "block_version": blocks.V, "model": model,
                 "params": {"role_id": rid, "label": out_role["concept"].strip()[:64], "example": example, "sim_min": EX_SIM_MIN, "top_k": 30,
                            **({"sim_model": device.matcher_model_ref(mt)} if mt else {})}} if with_ex else
                {"node_id": "det", "block": "detect.hf", "block_version": blocks.V, "model": model,
                 "params": {"role_id": rid, "concepts": [_xlib().norm_concept(ckey)], "score_min": float(ov.get("score_min", xd["score_min"]))}} if xd else
                {"node_id": "det", "block": "detect.open", "block_version": blocks.V,
                 "params": {"role_id": rid, "queries": [open_q], "score_min": float(ov.get("score_min", OPEN_SCORE_MIN))}, "model": model} if od else
                {"node_id": "det", "block": "detect", "block_version": blocks.V,
                 "params": {"role_id": rid, "classes": classes, "score_min": float(ov.get("score_min", SCORE_MIN))}, "model": model})
    src_node = ({"node_id": "src", "block": "source.session_frame", "block_version": blocks.V,
                 "params": {"input_id": input_rec["input_id"], "session_id": input_rec["session_id"], "max_age_s": SNAPSHOT_MAX_AGE_S}} if snapshot
                else {"node_id": "src", "block": "source.image", "block_version": blocks.V, "params": {"input_id": input_rec["input_id"]}})
    nodes = [src_node,
             det_node,
             {"node_id": "dedup", "block": "objects.deduplicate", "block_version": blocks.V, "params": {"iou_threshold": DEDUP_IOU}}]
    edges = [_e("src", "frame", "det", "frame"), _e("det", "objects", "dedup", "objects")]
    if not (with_plate or with_attr or with_ex or with_id or with_free):
        nodes += [{"node_id": "cnt", "block": "aggregate.count", "block_version": blocks.V, "params": {"role_id": rid, "scope": "frame"}},
                  {"node_id": "out", "block": "output.answer", "block_version": blocks.V, "params": {}}]
        edges += [_e("dedup", "objects", "cnt", "objects"), _e("src", "frame", "cnt", "frame"), _e("cnt", "count", "out", "count"),
                  _e("dedup", "objects", "out", "objects"), _e("src", "frame", "out", "frame")]
        quality = {"confirmed": False, "basis": "none",
                   "scope": i18n.joined([i18n.Msg("plan.scope.photo_count", model=str(model['card_id']), score_min=str(det_node['params']['score_min']),
                                                  concept=str(out_role['concept'])),
                                         *([" ", i18n.Msg("plan.scope.photo_count_open_vocab", query=str(open_q))] if od else []),
                                         *([" ", _xnote(xd)] if xd else [])], "")}
    else:
        text_conds = [c for c in conds if c["kind"] == "text"]
        self_ids = ({c["condition_id"] for c, _ in self_attrs} | ({ex_cond["condition_id"]} if with_ex else set())
                    | ({id_cond["condition_id"]} if with_id else set()) | ({c["condition_id"] for c, _ in free} if with_free else set()))
        mparams = {"role_id": rid, "child_conditions": [c["condition_id"] for c in text_conds],
                   "self_conditions": [c["condition_id"] for c in task["conditions"] if c["condition_id"] in self_ids], "match": task["match"]}
        if with_plate:
            mparams["child_role_id"] = child["role_id"]
            mparams["child_kind"] = "text" if child_text else "plate"
            nodes += [{"node_id": "plate", "block": "detect.text", "block_version": blocks.V,
                       "params": {"role_id": child["role_id"], "parent_role_id": rid, "score_min": TEXT_SCORE_MIN}, "model": device.text_model_ref()} if child_text else
                      {"node_id": "plate", "block": "detect.within", "block_version": blocks.V,
                       "params": {"role_id": child["role_id"], "parent_role_id": rid, "score_min": PLATE_SCORE_MIN}, "model": device.plate_model_ref(pd)},
                      {"node_id": "ocr", "block": "ocr.text", "block_version": blocks.V,
                       "params": {"score_min": OCR_SCORE_MIN, "min_chars": TEXT_MIN_CHARS if child_text else OCR_MIN_CHARS},
                       "model": device.text_model_ref() if child_text else device.ocr_model_ref()},
                      {"node_id": "ptxt", "block": "predicate.text", "block_version": blocks.V,
                       "params": {"conditions": [{"condition_id": c["condition_id"], "operator": c["operator"], "value": c["value"],
                                                  "case_sensitive": bool(c.get("case_sensitive", False))} for c in text_conds],
                                  **({"join_by_parent": True} if child_text else {})}}]   # also checks phrases spanning several lines of one object ('OPEN' / '24 HOURS')
            edges += [_e("src", "frame", "plate", "frame"), _e("dedup", "objects", "plate", "parents"), _e("src", "frame", "ocr", "frame"),
                      _e("plate", "objects", "ocr", "objects"), _e("ocr", "texts", "ptxt", "texts"),
                      _e("plate", "objects", "match", "children"), _e("ptxt", "predicates", "match", "predicates")]
            if child_text:
                edges.append(_e("plate", "objects", "ptxt", "objects"))
        last = None                                                  # the last node that outputs attribute results (→ match·out)
        if with_attr:
            nodes.append(_attr_node(choice, self_attrs, rid, noun, ov, licenses, mt))
            edges += [_e("src", "frame", "attr", "frame"), _e("dedup", "objects", "attr", "objects")]
            last = "attr"
        if with_free:
            nodes.append(_phrase_node(free, rid, person_like, "person" if attributes.is_person_target(ckey, out_role["concept"]) else _free_noun(ckey, noun),
                                      mt, phrase_policy))
            edges += [_e("src", "frame", "phr", "frame"), _e("dedup", "objects", "phr", "objects")]
            if last:
                edges.append(_e(last, "attributes", "phr", "attributes"))
            last = "phr"
        if with_ex:
            nodes.append(_example_node(ex_cond, rid))
            edges.append(_e("dedup", "objects", "exa", "objects"))
            if last:
                edges.append(_e(last, "attributes", "exa", "attributes"))
            last = "exa"
        if with_id:
            nodes.append(_identity_node(id_cond, rid, ident))
            edges += [_e("src", "frame", "idf", "frame"), _e("dedup", "objects", "idf", "objects")]
            if last:
                edges.append(_e(last, "attributes", "idf", "attributes"))
            last = "idf"
        nodes.append({"node_id": "match", "block": "match.parent", "block_version": blocks.V, "params": mparams})
        edges.append(_e("dedup", "objects", "match", "objects"))
        if last:
            edges.append(_e(last, "attributes", "match", "attributes"))
        if task["action"] == "count":
            nodes += [{"node_id": "flt", "block": "objects.filter", "block_version": blocks.V, "params": {"keep": "true"}},
                      {"node_id": "cnt", "block": "aggregate.count", "block_version": blocks.V, "params": {"role_id": rid, "scope": "frame"}}]
            edges += [_e("dedup", "objects", "flt", "objects"), _e("match", "predicates", "flt", "predicates"),
                      _e("flt", "objects", "cnt", "objects"), _e("src", "frame", "cnt", "frame"), _e("cnt", "count", "out", "count")]
        nodes.append({"node_id": "out", "block": "output.matches", "block_version": blocks.V, "params": {}})
        edges += [_e("dedup", "objects", "out", "objects"), _e("match", "predicates", "out", "predicates"), _e("src", "frame", "out", "frame")]
        if with_plate:
            edges += [_e("plate", "objects", "out", "children"), _e("ocr", "texts", "out", "texts")]
        if last:
            edges.append(_e(last, "attributes", "out", "attributes"))
        quality = (_attr_quality(target_type, self_attrs, with_plate and not child_text, (choice or {}).get("domain"), nodes=nodes) if with_attr else PLATE_QUALITY if with_plate and not child_text
                   else {"confirmed": False, "basis": "none", "scope": i18n.Msg("plan.scope.unmeasured")})
        if child_text:
            quality = {**quality, "basis": "none", "scope": _then(quality["scope"], i18n.Msg("plan.scope.text_reading"))}
        if with_free:
            quality = _free_quality(quality, free)
        if with_ex:
            quality = {**quality, "basis": "none", "scope": _then(quality["scope"], _ex_note())}
        if with_id:
            quality = _identity_quality(quality)
            if _excluded_note(ident):
                quality = {**quality, "scope": _then(quality["scope"], _excluded_note(ident))}
        if od and open_q:
            quality = {**quality, "scope": _then(quality["scope"], i18n.Msg("plan.scope.open_vocab", query=str(open_q), score_min=str(OPEN_SCORE_MIN)))}
        if xd:
            quality = {**quality, "scope": _then(quality["scope"], _xnote(xd))}
    plan = {
        "spec_version": contract.SPEC_VERSION["plan"], "plan_id": plan_id, "plan_revision": revision,
        "task_id": task["task_id"], "task_sha256": task_sha256,
        "inputs": [{"input_id": input_rec["input_id"], "kind": input_rec["kind"], "session_id": input_rec["session_id"]} if snapshot
                   else {"input_id": input_rec["input_id"], "kind": "image", "sha256": input_rec["sha256"]}],
        "nodes": nodes, "edges": edges,
        "device": {"device_id": dev["device_id"], "execution": "local"},
        "readiness": {"state": "needs_setup", "reasons": needs, "alternatives": [i18n.Msg("plan.alt.prepare_models")]}
        if needs else {"state": "ready", "reasons": []},
        "quality": ({**quality, "scope": _snapshot_first(quality["scope"])} if snapshot else quality), "licenses": licenses,
    }
    plan = _keep_sentences(plan, side, ident if with_id else None)
    contract.validate("plan", plan)
    problems = graph_issues(plan)
    if problems:                                               # if a plan built here fails the semantic check, it is a bug — do not hide it
        raise ValueError(i18n.t("planner.build.self_check_failed", problems=str(plain_issues(problems))))
    return plan, plan["readiness"]


def _ocr_needs(text_lines: bool = False, node_id: str = "ocr") -> list:
    """Is what is needed to read text present on this PC → readiness reasons. text_lines = whether text line locations are also searched (for plates, the plate detector gives the location)"""
    needs = []
    ocr = device.ocr_models()
    if not ocr["package"]:
        needs.append(_reason("dependency_missing", i18n.Msg("plan.need.ocr_package_missing"), node_id=node_id, capability="ocr.text"))
    missing = [m["file"] for m in ocr["models"].values() if not m["sha256_ok"]]
    if text_lines:
        aux = device.ocr_aux()
        missing += [aux[k]["file"] for k in ("det", "cls") if not aux[k]["sha256_ok"]]
    if missing:
        needs.append(_reason("ocr_model_missing", i18n.Msg("plan.need.ocr_models_missing", files=", ".join(missing), dir=str(ocr['dir'])),
                             node_id=node_id, capability="ocr.text"))
    return needs


def _target_source(role: dict, det, node_id: str, ov: dict | None = None) -> dict:
    """Pick the detection node to find one role — registered detector (80 labels) → fetched detection model → open vocabulary (English name), in that order.
    → {"node", "needs", "licenses", "problems", "alternatives", "note"}. If none is found, concept_not_detectable in problems.
    (The same rule as picking the output target in the photo template, applied to one role — also used for roles that are not output targets, like the parent of text.)"""
    ov = ov or {}
    concept = role["concept"]
    ckey = CONCEPT_ALIASES.get(concept.strip().lower(), concept.strip().lower())
    classes = concept_classes(concept, det)
    open_q = open_vocab_query(ckey) if det is not None and classes is None else None
    problems, alts, needs = [], [], []
    if ov.get("detector") == "open" and det is not None:           # plan edit: same rule as the photo template (edit_not_possible if the chosen detector lacks that target)
        open_q, classes = open_vocab_query(ckey), None
        if open_q is None:
            problems.append(_reason("edit_not_possible", i18n.t("plan.reason.open_detector_needs_english", concept=str(concept)), capability="detect.open"))
    elif ov.get("detector") == "coco":
        open_q = None
        if det is not None and classes is None:
            problems.append(_reason("edit_not_possible", i18n.t("plan.reason.coco_lacks_concept", concept=str(concept)), capability="detect"))
    xd = _extra_detector(ckey, det, classes, ov)
    if xd:
        open_q = None
    _person_concept_issue(open_q, role, problems, alts)             # words describing a person cannot go into the target name even for the parent of text (same rule as for output targets)
    od = device.open_detector() if open_q else None
    if det is not None and classes is None and open_q is None and xd is None and not ov.get("detector"):
        problems.append(_reason("concept_not_detectable", i18n.t("plan.reason.concept_unknown_owlv2", concept=str(concept)),
                                capability=f"detect:{concept}"))
        alts.append(i18n.t("plan.alt.english_name_for_text_parent"))
    # the name for the attribute sentence template — not taken from the fallback class put in below when there is no detector (the target name as is). A Hangul name would crash the plan self-check (same order as the photo template)
    noun = open_q or (classes[0] if classes else None) or open_vocab_query(ckey) or "object"
    if det is None:
        needs.append(_no_detector_reason(node_id))
        classes = ["person"] if ckey in PERSON_CONCEPT_NAMES else [concept.strip()]
    elif xd is not None:
        if not _xlib().status(xd)["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.library_weights_missing", model=str(_xlib().display(xd))),
                                 node_id=node_id, capability="detect.hf"))
    elif od is not None:
        if not od["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.open_weights_missing", hf_id=str(od['hf_id'])),
                                 node_id=node_id, capability="detect.open"))
    elif not det["engine_exists"]:
        needs.append(_reason("model_artifact_missing", i18n.Msg("plan.need.detector_engine_missing", engine=str(det['engine'])), node_id=node_id, capability="detect"))
    model = ((_xlib().model_ref(xd) if xd else device.open_model_ref(od) if od else device.model_ref(det)) if det
             else {"card_id": "unknown", "revision": "unknown", "runtime": "unknown"})
    rid = role["role_id"]
    node = ({"node_id": node_id, "block": "detect.hf", "block_version": blocks.V, "model": model,
             "params": {"role_id": rid, "concepts": [_xlib().norm_concept(ckey)], "score_min": float(ov.get("score_min", xd["score_min"]))}} if xd else
            {"node_id": node_id, "block": "detect.open", "block_version": blocks.V, "model": model,
             "params": {"role_id": rid, "queries": [open_q], "score_min": float(ov.get("score_min", OPEN_SCORE_MIN))}} if od else
            {"node_id": node_id, "block": "detect", "block_version": blocks.V, "model": model,
             "params": {"role_id": rid, "classes": classes or [concept.strip()], "score_min": float(ov.get("score_min", SCORE_MIN))}})
    licenses = [_xlib().license_entry(xd, msgs=True)] if xd else [device.open_license(od, msgs=True)] if od else ([device.license_entry(det, msgs=True)] if det else [])
    note = (i18n.Msg("plan.scope.open_vocab_named", concept=str(concept), query=str(open_q), score_min=str(OPEN_SCORE_MIN)) if od
            else _xnote(xd) if xd else None)                         # appended after the quality notes with one space (None if absent)
    return {"node": node, "needs": needs, "licenses": licenses, "problems": problems, "alternatives": alts, "note": note, "ckey": ckey, "noun": noun}


def _conj_ids(expr) -> list | None:
    """If the expression is only an 'and' of conditions, those condition IDs; otherwise None (or · not · at-least-N mixed in)"""
    if not isinstance(expr, dict):
        return None
    if expr.get("op") == "condition":
        return [expr.get("condition_id")]
    if expr.get("op") == "all":
        out = []
        for a in expr.get("args") or []:
            got = _conj_ids(a)
            if got is None:
                return None
            out += got
        return out
    return None


def _build_reading(task, task_sha256, input_rec, plan_id, revision, det, dev, ov, snapshot, unsupported, alternatives, side=None) -> tuple[dict | None, dict]:
    """Plan that reads text out (photo · live 'current scene') — the output target is a text line or a vehicle plate.
      a. all text in the scene:        src → detect.text → ocr.text → [text conditions] → output
      b. text written on some target:  src → detect(parent) → dedup → [attribute conditions of the parent → filter] → detect.text(inside parent) → ocr.text → [text conditions] → output
      c. vehicle plate:                same as b, with the plate detector (detect.within) instead of text lines
    Conditions: text conditions of the output target (text) itself, attribute conditions of the parent. Using both together requires the expression to be 'and' only (filter the parent first, then look at the text inside it)."""
    roles = {r["role_id"]: r for r in task["roles"]}
    out_role = roles[task["output"]["role_id"]]
    parent = roles.get(out_role.get("parent_role_id")) if out_role.get("parent_role_id") else None
    plate = is_plate_concept(out_role["concept"])
    rid = out_role["role_id"]
    conds = task["conditions"]
    text_conds = [c for c in conds if c["kind"] == "text" and c["role_id"] == rid]
    special = [c for c in conds if is_identity(c) or is_selection(c) or is_example(c)]
    if special:                                                     # not a vocabulary attribute — passing it to attribute selection would give the wrong reason 'not in the vocabulary'
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.reading_special_conditions"), capability="read:condition"))
    par_attrs = [c for c in conds if c["kind"] == "attribute" and parent and c["role_id"] == parent["role_id"] and c not in special]
    if ov.get("detector") and parent is None:
        unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.reading_detector_edit"), capability="detect"))
    if ov.get("score_min") is not None and parent is None:
        unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.reading_score_edit"), capability="detect"))
    for c in conds:
        if c in text_conds or c in par_attrs or c in special:
            continue
        unsupported.append(_reason("condition_not_supported", i18n.t(
            "plan.reason.reading_condition_misplaced", condition_id=str(c["condition_id"]),
            where=i18n.Msg("plan.where.text_itself") if c["role_id"] == rid else i18n.Msg("plan.where.role", role_id=str(c["role_id"])),
            kind=i18n.Msg("plan.kind.attribute" if c["kind"] == "attribute" else "plan.kind.text")), capability="read:condition"))
    if parent is not None and parent.get("parent_role_id"):
        unsupported.append(_reason("relation_not_supported", i18n.t("plan.reason.reading_two_levels"), capability="relation"))
    if par_attrs and text_conds and _conj_ids((task.get("match") or {}).get("expr")) is None:
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.reading_or_not"), capability="read:match"))
    if task["action"] not in ("count", "find"):
        unsupported.append(_reason("action_not_supported", i18n.t("plan.reason.reading_action", action=str(task['action'])), capability=task["action"]))
    src = _target_source(parent, det, "det", ov) if parent is not None else None
    if src:
        unsupported += src["problems"]
        alternatives += src["alternatives"]
    choice, pattrs, mt = None, [], None
    if par_attrs and src and not src["problems"]:
        pfree = []
        choice, pattrs = _choose_attrs(par_attrs, parent, roles, src["ckey"], src["noun"], unsupported, alternatives, free=pfree)
        if pfree:                                                     # before confirmation it is unknown which target is right — the text of just that target cannot be read
            ids = ", ".join(f"'{c['condition_id']}'" for c, _ in pfree)
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.reading_free_phrase_parent", ids=str(ids)),
                                       capability="read:condition"))
            alternatives.append(i18n.t("plan.alt.reading_confirm_target_first"))
    target_type = choice["target_type"] if choice else ((attributes.TARGET_OF_CONCEPT.get(src["ckey"]) or "object") if src else "object")
    clip_attr = bool(pattrs) and target_type != "object"
    if clip_attr:
        mt = device.matcher()
    pd = device.plate_detector() if plate else None
    licenses = ((src["licenses"] if src else []) + ([device.plate_license(pd, msgs=True), device.ocr_license(msgs=True)] if plate else [device.text_license(msgs=True)])
                + ([device.matcher_license(mt, msgs=True)] if clip_attr and mt else []))
    if (task.get("constraints") or {}).get("commercial_only"):
        bad = [l for l in licenses if l["commercial_use"] != "allowed"]
        if bad:
            unsupported.append(_reason("license_filter", i18n.t("plan.reason.license_filter", models=", ".join(f"{l['card_id']}({l['commercial_use']})" for l in bad)), capability="license"))
    if unsupported:
        return None, {"state": "unsupported", "reasons": unsupported, "alternatives": alternatives}

    needs = (src["needs"] if src else []) + _ocr_needs(text_lines=not plate)
    if plate and not pd["weights_cached"]:
        needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.plate_weights_missing", hf_id=str(pd['hf_id'])), node_id="txt", capability="detect.within"))
    if clip_attr:
        needs += _matcher_needs(mt)
    src_node = ({"node_id": "src", "block": "source.session_frame", "block_version": blocks.V,
                 "params": {"input_id": input_rec["input_id"], "session_id": input_rec["session_id"], "max_age_s": SNAPSHOT_MAX_AGE_S}} if snapshot
                else {"node_id": "src", "block": "source.image", "block_version": blocks.V, "params": {"input_id": input_rec["input_id"]}})
    nodes, edges = [src_node], []
    feed = None                                                       # the (node, port) that outputs the parent objects to look for text in
    if parent is not None:
        nodes += [src["node"], {"node_id": "dedup", "block": "objects.deduplicate", "block_version": blocks.V, "params": {"iou_threshold": DEDUP_IOU}}]
        edges += [_e("src", "frame", "det", "frame"), _e("det", "objects", "dedup", "objects")]
        feed = ("dedup", "objects")
        if pattrs:                                                    # pick the parent by attributes first (the plate of a black car)
            sub = {"semantics": "strict", "expr": ({"op": "condition", "condition_id": pattrs[0][0]["condition_id"]} if len(pattrs) == 1 else
                                                    {"op": "all", "args": [{"op": "condition", "condition_id": c["condition_id"]} for c, _ in pattrs]})}
            if not text_conds:
                sub = task["match"]                                   # without text conditions, the request expression is the parent expression ('or' · 'not' kept as is)
            nodes += [_attr_node(choice, pattrs, parent["role_id"], src["noun"], ov, licenses, mt),
                      {"node_id": "pmatch", "block": "match.parent", "block_version": blocks.V,
                       "params": {"role_id": parent["role_id"], "child_conditions": [], "self_conditions": [c["condition_id"] for c, _ in pattrs], "match": sub}},
                      {"node_id": "pflt", "block": "objects.filter", "block_version": blocks.V, "params": {"keep": "true"}}]
            edges += [_e("src", "frame", "attr", "frame"), _e("dedup", "objects", "attr", "objects"), _e("dedup", "objects", "pmatch", "objects"),
                      _e("attr", "attributes", "pmatch", "attributes"), _e("dedup", "objects", "pflt", "objects"), _e("pmatch", "predicates", "pflt", "predicates")]
            feed = ("pflt", "objects")
    if plate:
        nodes.append({"node_id": "txt", "block": "detect.within", "block_version": blocks.V,
                      "params": {"role_id": rid, "parent_role_id": parent["role_id"], "score_min": PLATE_SCORE_MIN}, "model": device.plate_model_ref(pd)})
    else:
        nodes.append({"node_id": "txt", "block": "detect.text", "block_version": blocks.V, "model": device.text_model_ref(),
                      "params": {"role_id": rid, "score_min": TEXT_SCORE_MIN, **({"parent_role_id": parent["role_id"]} if parent else {})}})   # score_min of a plan edit is the threshold of target detection (det)
    edges.append(_e("src", "frame", "txt", "frame"))
    if feed:
        edges.append(_e(feed[0], feed[1], "txt", "parents"))
    nodes.append({"node_id": "ocr", "block": "ocr.text", "block_version": blocks.V,
                  "params": {"score_min": OCR_SCORE_MIN, "min_chars": OCR_MIN_CHARS if plate else TEXT_MIN_CHARS},
                  "model": device.ocr_model_ref() if plate else device.text_model_ref()})
    edges += [_e("src", "frame", "ocr", "frame"), _e("txt", "objects", "ocr", "objects")]
    if text_conds:
        expr = task["match"] if not pattrs else {"semantics": "strict", "expr": (
            {"op": "condition", "condition_id": text_conds[0]["condition_id"]} if len(text_conds) == 1 else
            {"op": "all", "args": [{"op": "condition", "condition_id": c["condition_id"]} for c in text_conds]})}
        nodes += [{"node_id": "ptxt", "block": "predicate.text", "block_version": blocks.V,
                   "params": {"conditions": [{"condition_id": c["condition_id"], "operator": c["operator"], "value": c["value"],
                                              "case_sensitive": bool(c.get("case_sensitive", False))} for c in text_conds]}},
                  {"node_id": "match", "block": "match.parent", "block_version": blocks.V,
                   "params": {"role_id": rid, "child_conditions": [], "self_text_conditions": [c["condition_id"] for c in text_conds], "match": expr}}]
        edges += [_e("ocr", "texts", "ptxt", "texts"), _e("txt", "objects", "match", "objects"), _e("ptxt", "predicates", "match", "predicates")]
        if task["action"] == "count":
            nodes += [{"node_id": "flt", "block": "objects.filter", "block_version": blocks.V, "params": {"keep": "true"}},
                      {"node_id": "cnt", "block": "aggregate.count", "block_version": blocks.V, "params": {"role_id": rid, "scope": "frame"}}]
            edges += [_e("txt", "objects", "flt", "objects"), _e("match", "predicates", "flt", "predicates"),
                      _e("flt", "objects", "cnt", "objects"), _e("src", "frame", "cnt", "frame"), _e("cnt", "count", "out", "count")]
        nodes.append({"node_id": "out", "block": "output.matches", "block_version": blocks.V, "params": {}})
        edges += [_e("txt", "objects", "out", "objects"), _e("match", "predicates", "out", "predicates"), _e("src", "frame", "out", "frame"), _e("ocr", "texts", "out", "texts")]
        pred_port = "parent_predicates"
    else:
        nodes += [{"node_id": "cnt", "block": "aggregate.count", "block_version": blocks.V, "params": {"role_id": rid, "scope": "frame"}},
                  {"node_id": "out", "block": "output.answer", "block_version": blocks.V, "params": {}}]
        edges += [_e("txt", "objects", "cnt", "objects"), _e("src", "frame", "cnt", "frame"), _e("cnt", "count", "out", "count"),
                  _e("txt", "objects", "out", "objects"), _e("src", "frame", "out", "frame"), _e("ocr", "texts", "out", "texts")]
        pred_port = "predicates"
    if feed:                                                          # also put the objects carrying the text into the result. If they were picked by attribute conditions, all objects before filtering with their verdicts —
        edges.append(_e("dedup", "objects", "out", "parents"))       # do not silently erase targets left out as no · unknown from the result
        if pattrs:
            edges += [_e("pmatch", "predicates", "out", pred_port), _e("attr", "attributes", "out", "attributes")]
    scope = [i18n.Msg("plan.scope.reading_plate" if plate else "plan.scope.text_reading")]
    if src and src["note"] is not None:
        scope += [" ", src["note"]]
    if pattrs:
        scope += [" ", i18n.Msg("plan.scope.reading_parent_attributes",
                                attributes=_attr_quality(target_type, pattrs, False, (choice or {}).get("domain"), nodes=nodes)["scope"])]
    quality = {"confirmed": False, "basis": "probe" if plate and not pattrs else "none",
               "scope": _snapshot_first(i18n.joined(scope, "")) if snapshot else i18n.source_clip(i18n.joined(scope, ""), 4000)}
    plan = {
        "spec_version": contract.SPEC_VERSION["plan"], "plan_id": plan_id, "plan_revision": revision,
        "task_id": task["task_id"], "task_sha256": task_sha256,
        "inputs": [{"input_id": input_rec["input_id"], "kind": input_rec["kind"], "session_id": input_rec["session_id"]} if snapshot
                   else {"input_id": input_rec["input_id"], "kind": "image", "sha256": input_rec["sha256"]}],
        "nodes": nodes, "edges": edges,
        "device": {"device_id": dev["device_id"], "execution": "local"},
        "readiness": {"state": "needs_setup", "reasons": needs, "alternatives": [i18n.Msg("plan.alt.prepare_models")]}
        if needs else {"state": "ready", "reasons": []},
        "quality": quality, "licenses": licenses,
    }
    plan = _keep_sentences(plan, side)
    contract.validate("plan", plan)
    problems = graph_issues(plan)
    if problems:
        raise ValueError(i18n.t("planner._build_reading.self_check_failed", problems=str(plain_issues(problems))))
    return plan, plan["readiness"]


SNAPSHOT_MAX_AGE_S = 3.0        # the live 'current scene': a frame older than this means the input has stopped — do not answer 'now' with that scene (same as the stall threshold of the session)


def _snapshot_first(scope):
    """'Current scene' plan for live input: write how 'now' is taken at the very start of the quality notes (plan.scope.snapshot) — cut to 4000 characters"""
    return i18n.source_clip(i18n.joined([i18n.Msg("plan.scope.snapshot"), " ", scope], ""), 4000)
VIDEO_SAMPLE_FPS = 5.0
VIDEO_MAX_SAMPLES = 3000
TRACK_IOU = 0.3
TRACK_MAX_GAP_S = 1.0
TRACK_MIN_FRAMES = 3
LINK = {"link_short_gap_s": 3.0, "link_max_gap_s": 30.0, "link_short_color": 0.65, "link_long_color": 0.75,
        "link_short_cos": 0.7, "link_long_cos": 0.75}   # appearance-linking defaults — set from 15 ground-truth pairs labelled by eye on 20 tracklets of a dog-walk video (not a measured basis)
REID_LINK = {"link_reid_cos": 0.5, "link_reid_min_h": 80}
# linking thresholds of the person re-identification model — measured on the public tracking data MOT17 (pedestrians, 7 videos).
# ① pairs: 6,833 same-person pairs · 6,830 pairs with the nearest other person (gaps 1·3·10·20 s). Cosine 0.5 or more: 81% of same-person pairs, 0.1% of other-person pairs.
# ② actual linking: linking with this rule 567 tracklets (456 people) cut from ground-truth tracks the way a tracker would gives 56 correct links · 38 wrong links. The total person-count error goes 111 (no linking) → 55.
#    looking at the wrong links by eye (22 adjacent cases), 14 were the same person — the ground truth gives a new ID to people who leave the frame and come back. Clearly different people: 1 case; 7 were too blurry to tell.
#    on the same tracklets the color · CLIP thresholds below (LINK) gave 38 correct links · 302 wrong links — those thresholds were set from a single dog-walk video.
# the text that puts this measurement into the quality notes of the plan is in the language files: plan.scope.reid_basis (basis of the re-identification thresholds) · plan.scope.clip_people_weak (color · CLIP thresholds are weak for people)
APPEARANCE_GAP_S = 2.0           # reappearing after a gap longer than this counts as a new appearance


def _build_video(task, task_sha256, input_rec, plan_id, revision, det, dev, ov, resolve_selection=None, resolve_example=None, resolve_identity=None,
                 resolve_person_phrase=None, side=None) -> tuple[dict | None, dict]:
    """Video: source.video → track.video (detection + IoU tracking + linking tracklets by appearance)
    → [attribute.clip|attribute.color (majority vote of observations per target)] → [select.track (selected target)] → match.parent → [objects.filter]
    → aggregate.count(unique_tracks|appearances) → output.answer|matches.
    Supported: count·find·track, attribute conditions of the output target itself, the selected-target (selected) condition. The output kinds answer·events·timeline attach
    appearance spans · events (GET …/timeline) to the same result data. Text conditions not yet — they are never dropped to make it ready."""
    roles = {r["role_id"]: r for r in task["roles"]}
    agg = task.get("aggregate") or {}
    out_role = roles[task["output"]["role_id"]]
    conds = task["conditions"]
    unsupported, alternatives = [], []
    if task["action"] not in ("count", "find", "track"):
        unsupported.append(_reason("action_not_supported", i18n.t("plan.reason.video_action", action=str(task['action'])), capability=f"video.{task['action']}"))
    more, alts = _unread_parts(task, roles, out_role)
    unsupported += more
    alternatives += alts
    if any(u["code"] in STRUCTURAL for u in more):
        return None, {"state": "unsupported", "reasons": unsupported, "alternatives": alternatives}
    child = None                                                      # text conditions: the child role right under the output target (plate) — same rule as the photo path
    text_conds = [c for c in conds if c["kind"] == "text"]
    for c in text_conds:
        role = roles[c["role_id"]]
        if c["role_id"] == out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.text_on_output_itself", condition_id=str(c['condition_id'])),
                                       capability="text_predicate:self"))
        elif role.get("parent_role_id") != out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.text_role_not_direct_child", condition_id=str(c['condition_id']), role_id=str(role['role_id'])),
                                       capability="text_predicate:nested"))
        elif not is_plate_concept(role["concept"]):
            unsupported.append(_reason("concept_not_detectable", i18n.t("plan.reason.video_child_text_plate_only", concept=str(role['concept'])),
                                       capability=f"detect.within:{role['concept']}"))
        elif child and child["role_id"] != role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.one_child_role_only"), capability="detect.within:multi"))
        else:
            child = role
    if task["action"] == "count" and agg.get("scope") not in ("unique_tracks", "appearances"):
        unsupported.append(_reason("scope_not_supported", i18n.t("plan.reason.video_count_scope", scope=str(agg.get('scope'))), capability=f"count:{agg.get('scope')}"))
        alternatives.append(i18n.t("plan.alt.video_count_scope"))
        if input_rec["kind"] in ("camera", "screen"):
            alternatives.append(i18n.t("plan.alt.live_count_now"))
    probe = input_rec.get("probe") or {}
    live = input_rec["kind"] in ("camera", "screen")                 # live session: instead of a file, follow the session buffer for the set duration
    if not probe.get("decodable"):
        unsupported.append(_reason("input_not_decodable", i18n.t("plan.reason.video_unreadable"), capability="source.video"))
    if ov.get("duration_s") is not None and not live:
        unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.duration_needs_live_input"), capability="source.session"))
    # ── selected-target (selected) condition: an object of an earlier run (capture · video run) or a box given directly → frame number · box in this video ──
    sel_conds = [c for c in conds if is_selection(c)]
    selection, sel_cond = None, None
    for c in sel_conds:
        if c["role_id"] != out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.selected_on_other_role", condition_id=str(c['condition_id'])), capability="select.track"))
        elif sel_cond is not None:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.selected_one_only"), capability="select.track:multi"))
        else:
            got = resolve_selection(str(c["value"])) if resolve_selection else {"error": ("selection_not_supported", i18n.Msg("plan.reason.selection_unresolvable_here"))}
            if got.get("error"):
                unsupported.append(_reason(got["error"][0], _cond_reason(c["condition_id"], got["error"][1]), capability="select.track"))
                alternatives.append(i18n.t("plan.alt.selected_value_format"))
            else:
                selection, sel_cond = got, c
    conds = [c for c in conds if not is_selection(c)]
    ex_cond, example = _example_cond(conds, out_role, resolve_example, unsupported, alternatives)   # search by reference image
    conds = [c for c in conds if not is_example(c)]
    id_cond, ident = _identity_cond(conds, out_role, resolve_identity, live, unsupported, alternatives)   # real-person identification
    conds = [c for c in conds if not is_identity(c)]
    ckey = CONCEPT_ALIASES.get(out_role["concept"].strip().lower(), out_role["concept"].strip().lower())
    classes = concept_classes(out_role["concept"], det)
    open_q = open_vocab_query(ckey) if det is not None and classes is None else None
    if example:
        classes, open_q = None, None
    if selection and det is not None and selection.get("label") and not example:       # add the label of the selected object to the detection targets (so that target is found again even if the role name is broad or different)
        lb = selection["label"]
        if lb in det["classes"]:
            classes = sorted(set(classes or []) | {lb}) if (classes is not None or open_q is None or ckey in ANY_CONCEPTS) else classes
            if classes is not None:
                open_q = None
        elif classes is None and open_vocab_query(lb):
            open_q = open_vocab_query(lb)
    if ov.get("detector") == "open" and det is not None:
        open_q, classes = open_vocab_query(ckey), None
        if open_q is None:
            unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.open_detector_needs_english", concept=str(out_role['concept'])), capability="detect.open"))
    elif ov.get("detector") == "coco":
        open_q = None
        if det is not None and classes is None:
            unsupported.append(_reason("edit_not_possible", i18n.t("plan.reason.coco_lacks_concept", concept=str(out_role['concept'])), capability="detect"))
    if det is not None and classes is None and open_q is None and not example and not ov.get("detector"):
        unsupported.append(_reason("concept_not_detectable", i18n.t("plan.reason.concept_unknown_english", concept=str(out_role['concept'])),
                                   capability=f"detect:{out_role['concept']}"))
        alternatives.append(i18n.t("plan.alt.english_name_for_video"))
    xd = None if example else _extra_detector(ckey, det, classes, ov)
    if xd:
        open_q = None
        unsupported[:] = [u for u in unsupported if u["code"] != "concept_not_detectable"]
    for c in conds:
        if c["kind"] == "attribute" and c["role_id"] != out_role["role_id"]:
            unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.attribute_on_child_role", condition_id=str(c['condition_id'])),
                                       capability="attribute:nested"))
    noun = open_q or (classes[0] if classes else None) or open_vocab_query(ckey) or "object"
    unknown = det is not None and classes is None and open_q is None and xd is None and not example
    sink = ([], []) if unknown else (unsupported, alternatives)   # if the target is unknown, the attribute vocabulary cannot be set either — attribute reasons based on 'object' would be wrong guidance, so they are not included
    free = []                                                     # attribute conditions outside the vocabulary = free phrases (same as the photo template)
    if not example:
        _person_concept_issue(open_q, out_role, unsupported, alternatives)
    person_like = _person_like(ckey, out_role["concept"], classes, open_q)
    choice, self_attrs = _choose_attrs(conds, out_role, roles, ckey, noun, *sink, free=free, person_like=person_like)
    target_type = choice["target_type"] if choice else (attributes.TARGET_OF_CONCEPT.get(ckey) or "object")
    person_like = person_like or any(ph.get("person_phrase") for _, ph in free)   # the phrase says 'what kind of person' (even if the target name is broad or an unknown word)
    phrase_policy = _person_phrase_policy(free, person_like, resolve_person_phrase, *sink)
    if free and live:                                             # a live watching run keeps no scenes — there are no images to confirm later
        ids = ", ".join(f"'{c['condition_id']}'" for c, _ in free)
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.free_phrase_live_watch", ids=str(ids)), capability="attribute.phrase:live"))
        alternatives.append(i18n.t("plan.alt.free_phrase_needs_kept_scene"))
    with_attr = bool(self_attrs) and not unsupported
    with_free = bool(free) and not unsupported
    od = device.open_detector() if (open_q or example) else None
    with_ex = example is not None and not unsupported
    with_id = ident is not None and not unsupported
    if (open_q or example) and child is not None:
        unsupported.append(_reason("condition_not_supported", i18n.t("plan.reason.plate_or_text_in_open_vocabulary"), capability="detect.within:open"))
    with_plate = child is not None and not unsupported
    pd = device.plate_detector() if with_plate else None
    clip_attr = with_attr and target_type != "object"                # object color is a pixel rule (attribute.color)
    mt = device.matcher()
    people = classes is not None and set(classes) == {"person"} and not with_ex    # only when the targets are people only — the person re-identification model is not used for other targets
    rd = device.reid_model() if people else None
    reid_ok = bool(rd and rd["ready"])
    link_ok = reid_ok or bool(mt and mt["engine_exists"])           # appearance linking: people use the re-identification model (if ready), others the same CLIP image engine as the attribute matcher — without it, no linking
    clip_link = link_ok and not reid_ok
    licenses = (([_xlib().license_entry(xd, msgs=True)] if xd else [device.open_license(od, msgs=True)] if od else ([device.license_entry(det, msgs=True)] if det else []))
                + ([device.matcher_license(mt, msgs=True)] if mt and (clip_attr or clip_link or with_free) else [])
                + ([device.reid_license(msgs=True)] if reid_ok else [])
                + ([device.plate_license(pd, msgs=True), device.ocr_license(msgs=True)] if with_plate else [])
                + (_identity_licenses() if with_id else []))
    if det and (task.get("constraints") or {}).get("commercial_only"):
        bad = [l for l in licenses if l["commercial_use"] != "allowed"]
        if bad:
            unsupported.append(_reason("license_filter", i18n.t("plan.reason.license_filter", models=", ".join(l["card_id"] for l in bad)), capability="license"))
    if unsupported:
        return None, {"state": "unsupported", "reasons": unsupported, "alternatives": alternatives}
    needs = []
    if det is None:
        needs.append(_no_detector_reason("trk"))
        if classes is None and not with_ex:                               # the plan shape stands even before the detector is prepared (same as the photo side) — rebuilding after preparation puts in the actual classes
            classes = ["person"] if ckey in PERSON_CONCEPT_NAMES else [out_role["concept"].strip()]
    elif xd is not None:
        if not _xlib().status(xd)["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.library_weights_missing_short", model=str(_xlib().display(xd))), node_id="trk", capability="detect.hf"))
    elif od is not None:
        if not od["weights_cached"]:
            needs.append(_reason("model_weights_missing", i18n.Msg("plan.need.open_weights_missing_short", hf_id=str(od['hf_id'])), node_id="trk", capability="detect.open"))
    elif not det["engine_exists"]:
        needs.append(_reason("model_artifact_missing", i18n.Msg("plan.need.detector_engine_missing_short", engine=str(det['engine'])), node_id="trk", capability="detect"))
    if clip_attr:
        needs += _matcher_needs(mt)
    elif with_free:
        needs += _matcher_needs(mt, "phr", "attribute.phrase")
    if with_plate:
        needs += _plate_needs(pd)
    if with_id:
        needs += _identity_needs(ident)
    if with_ex and not link_ok:
        needs.append(_reason("model_artifact_missing", i18n.Msg("plan.need.example_engine_missing"), node_id="trk", capability="detect.example"))
    model = ((_xlib().model_ref(xd) if xd else device.open_model_ref(od) if od else device.model_ref(det)) if det
             else {"card_id": "unknown", "revision": "unknown", "runtime": "unknown"})
    rid = out_role["role_id"]
    sfps = min(VIDEO_SAMPLE_FPS, float(probe.get("fps") or VIDEO_SAMPLE_FPS))
    tparams = {"role_id": rid, "detector": "example" if with_ex else "hf" if xd else "open" if od else "coco",
               "score_min": EX_SIM_MIN if with_ex else float(ov.get("score_min", xd["score_min"] if xd else OPEN_SCORE_MIN if od else SCORE_MIN)),
               "iou_min": TRACK_IOU, "max_gap_s": TRACK_MAX_GAP_S, "min_frames": TRACK_MIN_FRAMES,
               **({"example": example, "label": out_role["concept"].strip()[:64], "top_k": 30} if with_ex
                  else {"concepts": [_xlib().norm_concept(ckey)]} if xd else {"queries": [open_q]} if od else {"classes": classes}),
               **({"link": "appearance", "link_by": "person_reid", **REID_LINK, "link_short_gap_s": LINK["link_short_gap_s"], "link_max_gap_s": LINK["link_max_gap_s"],
                   "link_model": device.reid_model_ref()} if reid_ok
                  else {"link": "appearance", "link_by": "color_clip", **LINK, "link_model": device.matcher_model_ref(mt)} if link_ok else {"link": "none"}),
               "appearance_gap_s": APPEARANCE_GAP_S,
               **({"obs_max_side": 1280} if with_plate else {}),             # keep observation crops large so plates can be read
               **({"select": {"frame_index": selection["frame_index"], "bbox": selection["bbox"]}} if selection else {}),
               **({"faces": {"min_px": _identity_node(id_cond, rid, ident)["params"]["face_min_px"], "keep": FACE_KEEP}} if with_id else {})}
    scope = agg.get("scope") or "unique_tracks"
    with_sel = selection is not None
    dur_live = float(ov.get("duration_s", LIVE_DURATION_S))
    src_node = ({"node_id": "src", "block": "source.session", "block_version": blocks.V,
                 "params": {"input_id": input_rec["input_id"], "session_id": input_rec["session_id"], "duration_s": dur_live,
                            **({"from_seq": selection["frame_index"]} if selection else {})}} if live else
                {"node_id": "src", "block": "source.video", "block_version": blocks.V,
                 "params": {"input_id": input_rec["input_id"], "sample_fps": sfps, "max_samples": VIDEO_MAX_SAMPLES}})
    nodes = [src_node, {"node_id": "trk", "block": "track.video", "block_version": blocks.V, "params": tparams, "model": model}]
    edges = [_e("src", "frame", "trk", "frame")]
    if not (with_attr or with_sel or with_plate or with_ex or with_id or with_free):
        nodes += [{"node_id": "cnt", "block": "aggregate.count", "block_version": blocks.V, "params": {"role_id": rid, "scope": scope}},
                  {"node_id": "out", "block": "output.answer", "block_version": blocks.V, "params": {}}]
        edges += [_e("trk", "objects", "cnt", "objects"), _e("src", "frame", "cnt", "frame"), _e("cnt", "count", "out", "count"),
                  _e("trk", "objects", "out", "objects"), _e("src", "frame", "out", "frame")]
    else:
        last = None                                                   # the last node that outputs attribute results (→ match·out)
        if with_attr:
            nodes.append(_attr_node(choice, self_attrs, rid, noun, ov, licenses, mt))
            edges += [_e("src", "frame", "attr", "frame"), _e("trk", "objects", "attr", "objects")]
            last = "attr"
        if with_free:
            nodes.append(_phrase_node(free, rid, person_like, "person" if attributes.is_person_target(ckey, out_role["concept"]) else _free_noun(ckey, noun),
                                      mt, phrase_policy))
            edges += [_e("src", "frame", "phr", "frame"), _e("trk", "objects", "phr", "objects")]
            if last:
                edges.append(_e(last, "attributes", "phr", "attributes"))
            last = "phr"
        if with_sel:
            nodes.append({"node_id": "sel", "block": "select.track", "block_version": blocks.V, "model": dict(SELECTION_REF),
                          "params": {"role_id": rid, "condition_id": sel_cond["condition_id"], "attribute": sel_cond["attribute"],
                                     "operator": sel_cond["operator"], "selection": selection}})
            edges.append(_e("trk", "objects", "sel", "objects"))
            if last:
                edges.append(_e(last, "attributes", "sel", "attributes"))
            last = "sel"
        if with_ex:
            nodes.append(_example_node(ex_cond, rid))
            edges.append(_e("trk", "objects", "exa", "objects"))
            if last:
                edges.append(_e(last, "attributes", "exa", "attributes"))
            last = "exa"
        if with_id:
            nodes.append(_identity_node(id_cond, rid, ident))
            edges += [_e("src", "frame", "idf", "frame"), _e("trk", "objects", "idf", "objects")]
            if last:
                edges.append(_e(last, "attributes", "idf", "attributes"))
            last = "idf"
        order = [c["condition_id"] for c in task["conditions"] if c["condition_id"] in {x["condition_id"] for x, _ in self_attrs}
                 | ({x["condition_id"] for x, _ in free} if with_free else set())
                 | ({sel_cond["condition_id"]} if with_sel else set()) | ({ex_cond["condition_id"]} if with_ex else set())
                 | ({id_cond["condition_id"]} if with_id else set())]
        mparams = {"role_id": rid, "child_conditions": [c["condition_id"] for c in text_conds], "self_conditions": order, "match": task["match"]}
        if with_plate:                                                # per target, find and read the plate in the observations captured largest and reach a consensus
            mparams["child_role_id"] = child["role_id"]
            nodes += [{"node_id": "plate", "block": "detect.within", "block_version": blocks.V,
                       "params": {"role_id": child["role_id"], "parent_role_id": rid, "score_min": PLATE_SCORE_MIN}, "model": device.plate_model_ref(pd)},
                      {"node_id": "ocr", "block": "ocr.text", "block_version": blocks.V, "params": {"score_min": OCR_SCORE_MIN, "min_chars": OCR_MIN_CHARS},
                       "model": device.ocr_model_ref()},
                      {"node_id": "ptxt", "block": "predicate.text", "block_version": blocks.V,
                       "params": {"conditions": [{"condition_id": c["condition_id"], "operator": c["operator"], "value": c["value"],
                                                  "case_sensitive": bool(c.get("case_sensitive", False))} for c in text_conds]}}]
            edges += [_e("src", "frame", "plate", "frame"), _e("trk", "objects", "plate", "parents"), _e("src", "frame", "ocr", "frame"),
                      _e("plate", "objects", "ocr", "objects"), _e("ocr", "texts", "ptxt", "texts"),
                      _e("plate", "objects", "match", "children"), _e("ptxt", "predicates", "match", "predicates")]
        nodes.append({"node_id": "match", "block": "match.parent", "block_version": blocks.V, "params": mparams})
        edges.append(_e("trk", "objects", "match", "objects"))
        if last:
            edges.append(_e(last, "attributes", "match", "attributes"))
        if task["action"] == "count" or agg:
            nodes += [{"node_id": "flt", "block": "objects.filter", "block_version": blocks.V, "params": {"keep": "true"}},
                      {"node_id": "cnt", "block": "aggregate.count", "block_version": blocks.V,
                       "params": {"role_id": rid, "scope": scope, **({"same_identity": True, "appearance_gap_s": APPEARANCE_GAP_S}
                                                                     if with_id and id_cond["operator"] == "equals" and len(task["conditions"]) == 1 else {})}}]
            edges += [_e("trk", "objects", "flt", "objects"), _e("match", "predicates", "flt", "predicates"),
                      _e("flt", "objects", "cnt", "objects"), _e("src", "frame", "cnt", "frame"), _e("cnt", "count", "out", "count")]
        nodes.append({"node_id": "out", "block": "output.matches", "block_version": blocks.V, "params": {}})
        edges += [_e("trk", "objects", "out", "objects"), _e("match", "predicates", "out", "predicates"), _e("src", "frame", "out", "frame")]
        if last:
            edges.append(_e(last, "attributes", "out", "attributes"))
        if with_plate:
            edges += [_e("plate", "objects", "out", "children"), _e("ocr", "texts", "out", "texts")]
    dur = probe.get("duration_s")
    if scope not in ("unique_tracks", "appearances"):                # as in the original code, an unknown aggregation scope stops here (KeyError of that table)
        raise KeyError(scope)
    vnote = [i18n.Msg("plan.scope.video_tracking",
                      head=(i18n.Msg("plan.scope.video_head_live", name=i18n.forms(str(input_rec.get('name') or input_rec['kind']) if i18n.DEFAULT == i18n.KO
                                                                                      else i18n.ko_text(i18n.kept(input_rec, "name") if input_rec.get('name') else str(input_rec['kind'])),   # the Korean side is Korean on any server
                                                                                      i18n.kept(input_rec, "name") if input_rec.get('name') else str(input_rec['kind'])), seconds=f"{dur_live:g}", fps=f"{sfps:g}") if live
                            else i18n.Msg("plan.scope.video_head_file_duration", duration=str(dur), fps=f"{sfps:g}") if dur
                            else i18n.Msg("plan.scope.video_head_file", fps=f"{sfps:g}")),
                      model=str(model['card_id']), score_min=str(tparams['score_min']),
                      link=(i18n.Msg("plan.scope.video_link_reid", model=str(device.REID['card_id']), cosine=str(REID_LINK['link_reid_cos'])) if reid_ok
                            else i18n.Msg("plan.scope.video_link_appearance", color=str(LINK['link_long_color'])) if link_ok
                            else i18n.Msg("plan.scope.video_link_none")),
                      what=(i18n.Msg("plan.scope.video_what_unique_tracks") if scope == "unique_tracks"
                            else i18n.Msg("plan.scope.video_what_appearances", gap=f"{APPEARANCE_GAP_S:g}")),
                      min_frames=str(TRACK_MIN_FRAMES))]
    if reid_ok:
        vnote += [" ", i18n.Msg("plan.scope.reid_basis")]
    elif people and clip_link:
        vnote += [" ", i18n.Msg("plan.scope.clip_people_weak")]
    if xd:
        vnote += [" ", _xnote(xd)]
    if with_ex:
        vnote += [" ", _ex_note()]
    if with_sel:
        vnote += [" ", i18n.Msg("plan.scope.video_selection", seconds=f"{selection['pts_s']:.1f}", iou=str(SELECT_IOU))]
    if with_plate:
        vnote += [" ", i18n.Msg("plan.scope.video_plate")]
    if with_attr:
        q = _attr_quality(target_type, self_attrs, False, (choice or {}).get("domain"), nodes=nodes)
        quality = {**q, "scope": i18n.source_clip(i18n.joined(vnote + [" ", i18n.Msg("plan.scope.video_attributes_vote"), " ", q["scope"]], ""), 4000)}
    else:
        quality = {"confirmed": False, "basis": "none", "scope": i18n.joined(vnote + [" ", i18n.Msg("plan.scope.unmeasured")], "")}
    if with_free:
        quality = _free_quality(quality, free)
    if with_id:
        quality = _identity_quality({**quality, "scope": i18n.joined([quality["scope"], " ", i18n.Msg("plan.scope.video_faces", count=str(FACE_KEEP)),
                                                                      *([" ", _excluded_note(ident)] if _excluded_note(ident) else [])], "")})
    plan = {
        "spec_version": contract.SPEC_VERSION["plan"], "plan_id": plan_id, "plan_revision": revision,
        "task_id": task["task_id"], "task_sha256": task_sha256,
        "inputs": [{"input_id": input_rec["input_id"], "kind": input_rec["kind"], "session_id": input_rec["session_id"]} if live
                   else {"input_id": input_rec["input_id"], "kind": "video", "sha256": input_rec["sha256"]}],
        "nodes": nodes, "edges": edges,
        "device": {"device_id": dev["device_id"], "execution": "local"},
        "readiness": {"state": "needs_setup", "reasons": needs, "alternatives": [i18n.Msg("plan.alt.prepare_models")]}
        if needs else {"state": "ready", "reasons": []},
        "quality": quality, "licenses": licenses,
    }
    plan = _keep_sentences(plan, side, ident if with_id else None)
    contract.validate("plan", plan)
    problems = graph_issues(plan)
    if problems:
        raise ValueError(i18n.t("planner._build_video.self_check_failed", problems=str(plain_issues(problems))))
    return plan, plan["readiness"]


MAX_NODE_CONDITIONS = 16                                        # cap on params.conditions of attribute.clip · attribute.phrase (blocks.py)


def _choose_attrs(conds, out_role, roles, ckey, noun, unsupported, alternatives, free: list | None = None, person_like: bool = False):
    """Pick the domain that resolves the attribute conditions of the output target (attributes.choose_domain). → (choice, [(condition, part)]). If they cannot be resolved, reasons · alternatives are added.
    With free, conditions outside the vocabulary are not rejected but put into that list as 'free phrases' ([(condition, {text, claim, phrase, negate})]) — conditions that only rank candidates without a verdict
    and are settled by the confirmation step (attribute.phrase). Attributes that narrow the kind (breed, etc.) and non-English values are rejected as before."""
    attr_conds = [c for c in conds if c["kind"] == "attribute" and c["role_id"] == out_role["role_id"]]
    if not attr_conds:
        return None, []
    choice = attributes.choose_domain(ckey, attr_conds, role_ids=tuple(roles), noun=noun)
    person = attributes.is_person_target(ckey, out_role["concept"])
    kept = []
    elsewhere = set(choice.get("elsewhere") or [])                 # a condition that exists in another domain vocabulary — not downgraded to a free phrase (asking separately offers a way to judge it)
    for c, problem in choice["problems"]:
        if free is not None and c["condition_id"] not in elsewhere and not attributes.is_kind_attr(c["attribute"], roles):
            ph, why = attributes.free_phrase(person, "person" if person else _free_noun(ckey, noun), c["attribute"], c["value"])
            if ph:
                free.append((c, {**ph, "alt": problem.get("supported_values") or problem.get("supported")}))   # alt: the 'in-vocabulary options' to show when rejecting
                continue
            problem = why
        kept.append((c, problem))
    choice["problems"] = kept
    for is_free, n in ((True, len(free or [])), (False, len(choice["resolved"]))):
        if n > MAX_NODE_CONDITIONS:                                 # cap on the number of conditions one block accepts — exceeding it crashes the plan self-check (500). Return it as a reason instead
            unsupported.append(_reason("condition_not_supported", i18n.t(
                "plan.reason.too_many_conditions", what=i18n.Msg("plan.what.free_phrase_conditions" if is_free else "plan.what.attribute_conditions"),
                max=str(MAX_NODE_CONDITIONS), given=str(n)), capability="attribute:too_many"))
    for c, problem in choice["problems"]:
        domain = f"{choice['domain']}.{choice['target_type']}" if choice.get("domain") else None
        unsupported.append(_reason(problem["code"], _cond_reason(c["condition_id"], problem.get("msg") or problem["message"], domain), capability=f"attribute:{c['attribute']}"))
        alt = problem.get("supported_values") or problem.get("supported")
        if alt:
            alternatives.append(i18n.t("plan.alt.attribute_instead", attribute=str(c["attribute"]), options=", ".join(map(str, alt[:20]))))
    if choice["problems"] and len(choice.get("tried") or []) > 1:                   # conditions left unresolved per domain — rewritten in the requested language (tried was written in Korean)
        lg = i18n.language_with("plan.alt.domains_tried", "plan.alt.domain_failed_conditions")   # the pieces are resolved to text and inserted, so both sentences are kept in the same language
        alternatives.append(i18n.t("plan.alt.domains_tried", lang=lg, domains=", ".join(
            i18n.t("plan.alt.domain_failed_conditions", lang=lg, domain=str(d), attributes=", ".join(bad)) if bad else str(d) for d, bad in choice["tried_parts"])))
    kinds = [c for c, pr in choice["problems"] if pr["code"] == "attribute_not_supported" and attributes.is_kind_attr(c["attribute"], roles)]
    for c in kinds[:1]:                                            # dog breed · breed is not an attribute but a target name — search that kind directly with the open vocabulary
        q = open_vocab_query(str(c["value"]))
        if person or person_like:                                   # do not suggest giving a 'kind' of person as the target name — that path goes around the person switch
            alternatives.append(i18n.t("plan.alt.person_kind_as_condition", value=str(c['value'])))
            continue
        alternatives.append(i18n.t("plan.alt.kind_as_concept_example", value=str(c["value"]), query=str(q)) if q
                            else i18n.t("plan.alt.kind_as_concept", value=str(c["value"])))
    return choice, choice["resolved"]


PIXEL_COLOR_REF = {"card_id": "builtin:pixel-color", "revision": "hsv-1", "runtime": "opencv"}   # built-in rule (not a model) — model_ref of result items
SELECTION_REF = {"card_id": "builtin:selection", "revision": "iou-1", "runtime": "tracker"}       # selected-target verdict (box overlap)
EXAMPLE_REF = {"card_id": "builtin:example-similarity", "revision": "clip-1", "runtime": "threshold"}  # example-condition verdict (similarity thresholds)
SELECT_IOU = 0.3
OBJ_COLOR = {"present_min": 0.15, "absent_max": 0.05, "rule": "hsv-1"}   # object color (pixel ratio) thresholds — checked by eye on shepherd · poodle test videos (not a measured basis)


def _xlib():
    from . import model_library
    return model_library


def _extra_detector(ckey: str, det, classes, ov: dict):
    """For a target not in COCO, when the user did not pick a detector directly, look for a detection model registered in the model library"""
    if det is None or classes is not None or ov.get("detector") in ("open", "coco"):
        return None
    try:
        return _xlib().for_concept(ckey)
    except Exception:                                                # noqa: BLE001 — even if the registry list is broken, planning takes another path (open vocabulary)
        return None


def _xnote(xd: dict):
    """Scope note (sentence) of a plan that searches with a detection model registered in the model library — appended after the quality notes with one space"""
    pairs = [f"{str(k)[:40]}→{str(v)[:40]}" for k, v in (xd.get("label_map") or {}).items()]
    from . import model_library
    code = model_library.basis_code(xd)                               # the registry's basis → sentence (plan.scope.basis.*); a text it does not know is inserted as written
    basis = str(xd["label_map_basis"])[:120] if "label_map_basis" in xd else None
    return i18n.Msg("plan.scope.library_model", model=str(xd['card_id'])[:120],
                    license=str(xd["license"])[:40] if xd.get("license") else i18n.Msg("plan.scope.license_unknown"),
                    # some models have hundreds of classes — listing them all would exceed the character cap of the plan (8 + the count of the rest)
                    mapping=i18n.joined([", ".join(pairs[:8]), " ", i18n.Msg("plan.scope.more_classes", count=str(len(pairs) - 8))], "") if len(pairs) > 8
                    else ", ".join(pairs[:8]),
                    basis=(i18n.Msg(f"plan.scope.basis.{code}") if code is not None
                           else i18n.Msg("plan.scope.basis.registered") if basis is None else str(basis)))



def _negative_key_suffix() -> str:
    """The suffix a quality-metric key carries for a "not" condition. Saved keys and the app read it, so it stays as it was (tasks/lang/ko/legacy.json);
    the app is to read a structured side instead once the contract carries one."""
    return langdata.load("ko", "legacy")["metric_negative_suffix"]

def _plate_needs(pd) -> list:
    out = []
    if not pd["weights_cached"]:
        out.append(_reason("model_weights_missing", i18n.Msg("plan.need.plate_weights_missing", hf_id=str(pd['hf_id'])),
                           node_id="plate", capability="detect.within"))
    ocr = device.ocr_models()
    if not ocr["package"]:
        out.append(_reason("dependency_missing", i18n.Msg("plan.need.ocr_package_missing"), node_id="ocr", capability="ocr.text"))
    missing = [m["file"] for m in ocr["models"].values() if not m["sha256_ok"]]
    if missing:
        out.append(_reason("ocr_model_missing", i18n.Msg("plan.need.ocr_models_missing_short", files=", ".join(missing), dir=str(ocr['dir'])), node_id="ocr", capability="ocr.text"))
    return out


def _matcher_needs(mt, node_id: str = "attr", capability: str = "attribute.clip") -> list:
    if mt is None:
        return [_reason("model_missing", i18n.Msg("plan.need.matcher_not_deployed"), node_id=node_id, capability=capability)]
    out = []
    if not mt["engine_exists"]:
        out.append(_reason("model_artifact_missing", i18n.Msg("plan.need.matcher_engine_missing", engine=str(mt['engine'])), node_id=node_id, capability=capability))
    if not mt["text_model_cached"]:
        out.append(_reason("model_weights_missing", i18n.Msg("plan.need.matcher_text_files_missing", hf_id=str(mt['hf_id'])), node_id=node_id, capability=capability))
    return out


# ── attributes outside the vocabulary = free phrases ──
# the quality note for free-phrase conditions (they only rank, no verdict — with the measured basis) is plan.scope.free_phrase in the language files


_GENDER_WORD = {"man": "man", "men": "man", "male": "man", "gentleman": "man", "guy": "man", "woman": "woman", "women": "woman", "female": "woman", "lady": "woman"}
PLAIN_PERSON = ("person", "people", "persons", "human", "humans")    # words without a describing meaning — searching for 'person' with the open vocabulary (when the user switched the detector)


def plain_person_name(q: str) -> bool:
    """Is it a person name without a describing meaning — person and its aliases, target names of installed domains, and their plurals (pedestrians · workers).
    Such names are not rejected as 'words describing a person' (otherwise the singular would pass as just a person while only the plural is rejected)."""
    q = q.strip().lower()
    return any(f in PLAIN_PERSON or CONCEPT_ALIASES.get(f) == "person" or attributes.domain_target(f) for f in {q, q[:-1] if q.endswith("s") else q})


def _person_concept_issue(open_q, out_role: dict, unsupported: list, alternatives: list) -> None:
    """A request that gives words describing a person as the target name ('old woman', 'child') — passed as is to open-vocabulary detection, it would give counts without confirmation as if the detector had
    sorted people by those words, and would also skip the person free-phrase switch. The target is taken as person and the describing words as attribute conditions (the interpretation step translates it that way).
    Target names of installed domains (such as the Korean word for worker) are judged with that domain vocabulary, so they are kept."""
    if open_q and not plain_person_name(open_q) and attributes.person_noun_in(open_q):
        unsupported.append(_reason("person_description_in_concept",
                                   i18n.t("plan.reason.person_description_in_concept", concept=str(out_role['concept'])), capability="attribute.phrase:person"))
        g = _GENDER_WORD.get(open_q)
        if g:                                                       # a single gender word becomes an in-vocabulary condition (no switch needed)
            alternatives.append(i18n.t("plan.alt.person_gender_condition", gender=str(g)))
            return
        alternatives.append(i18n.t("plan.alt.person_description_condition", phrase=str(open_q)))


def _free_noun(ckey: str, noun: str) -> str:
    """Target name to put into the free phrase. A request that says 'anything' is object — using the first detection class name (person) would call every object a person."""
    return "object" if ckey in ANY_CONCEPTS else attributes.phrase_noun(ckey, noun)


def _person_like(ckey: str, concept: str, classes, open_q) -> bool:
    """Does the person switch for free phrases apply to this target — judged by **what will actually be searched**, not only by the target name (otherwise giving the name 'object'
    would slip past the switch even when person is among the detection classes). If person is among the detection classes (anything · the label of the selected target),
    or the name to search with the open vocabulary refers to a person or a body part of a person, it is a phrase about people."""
    q = open_q or ""
    return (attributes.is_person_target(ckey, concept) or "person" in (classes or []) or q in ANY_CONCEPTS      # also a plan edit that searches 'anything' with the open vocabulary
            or q in PLAIN_PERSON or attributes.person_noun_in(q) is not None or attributes.body_part_in(q) or attributes.body_part_in(ckey))


def _person_phrase_policy(free: list, person_like: bool, resolve_person_phrase, unsupported: list, alternatives: list) -> dict | None:
    """For a free-phrase condition about people, ask the settings switch (off by default). If off, reject with a policy reason. → {terms_version} when on, or None"""
    if not free or not person_like:
        return None
    got = resolve_person_phrase() if resolve_person_phrase else {"error": ("policy_person_phrase_disabled", i18n.Msg("plan.reason.person_phrases_off"))}
    if got.get("error"):
        ids = ", ".join(f"'{c['condition_id']}'" for c, _ in free)
        why = got["error"][1]                                        # a sentence (Msg) is resolved together in the requested language; text keeps the original template (so no Korean slips into the English template)
        unsupported.append(_reason(got["error"][0], i18n.t("plan.reason.condition_list_problem", ids=str(ids), reason=why) if isinstance(why, i18n.Msg)
                                   else i18n.source_text(i18n.Msg("plan.reason.condition_list_problem", ids=str(ids), reason=str(why))),
                                   capability="attribute.phrase:person"))
        alternatives.append(i18n.t("plan.alt.person_phrase_how"))
        for c, ph in free:                                           # in-vocabulary options usable now (without the switch)
            if ph.get("alt"):
                alternatives.append(i18n.t("plan.alt.attribute_instead_now", attribute=str(c["attribute"]), options=", ".join(map(str, ph["alt"][:20]))))
        return None
    return got


def _phrase_node(free: list, rid: str, person_like: bool, noun: str, mt, policy: dict | None) -> dict:
    """about: the value that decides the person switch · audit log · confirmation gate — person if what is searched includes people (even if the target name is broad). object_noun is the name used in the sentence."""
    mref = device.matcher_model_ref(mt) if mt else {"card_id": "unknown", "revision": "unknown", "runtime": "unknown"}
    return {"node_id": "phr", "block": "attribute.phrase", "block_version": blocks.V, "model": mref,
            "params": {"role_id": rid, "about": "person" if person_like else "object", "object_noun": noun,
                       "conditions": [{"condition_id": c["condition_id"], "attribute": c["attribute"], "operator": c["operator"], "value": c["value"],
                                       "text": ph["text"], "claim": ph["claim"], **({"negate": True} if ph.get("negate") else {})} for c, ph in free],
                       **({"terms_version": policy["terms_version"]} if policy else {})}}


def _free_quality(quality: dict, free: list) -> dict:
    return {**quality, "basis": "none",                               # names and values of conditions (words of the request) are not translated
            "scope": _then(quality["scope"], i18n.Msg("plan.scope.free_phrase", names=i18n.forms(_free_names(free, False), _free_names(free, True))))}


def _attr_node(choice: dict, self_attrs: list, rid: str, noun: str, ov: dict, licenses: list, mt) -> dict:
    """Attribute node (shared by photo · video): object color is attribute.color (pixel ratio), the rest attribute.clip (domain groups, CLIP)"""
    if choice["target_type"] == "object":
        return {"node_id": "attr", "block": "attribute.color", "block_version": blocks.V, "model": dict(PIXEL_COLOR_REF),
                "params": {"role_id": rid, "target_type": "object", "object_noun": noun, **OBJ_COLOR,
                           "conditions": [{"condition_id": c["condition_id"], "attribute": c["attribute"], "operator": c["operator"], "value": c["value"],
                                           "parts": parts} for c, parts in self_attrs]}}
    mref = device.matcher_model_ref(mt) if mt else {"card_id": "unknown", "revision": "unknown", "runtime": "unknown"}
    return {"node_id": "attr", "block": "attribute.clip", "block_version": blocks.V, "model": mref,
            "params": _attr_params(choice, self_attrs, rid, noun, ov, licenses)}


def _attr_params(choice: dict, self_attrs: list, rid: str, noun: str, ov: dict, licenses: list) -> dict:
    """attribute.clip parameters (shared by photo · video): chosen domain · revision, fingerprint of the approved configuration, calibration table (urban_street only), re-verifier (urban_street groups only)."""
    tt = choice["target_type"]
    used = sorted({pt["group"] for _, parts in self_attrs for pt in parts})
    pins = {"config_sha256": attributes.config_sha256(tt, choice["groups"], used, choice["regions"])}
    curated = choice.get("domain") == attributes.CURATED_DOMAIN
    cal_sha = attributes.calibration_sha256() if curated else None
    if cal_sha:
        pins["calibration_sha256"] = cal_sha
    p = {"role_id": rid, "target_type": tt, **({"object_noun": noun} if tt == "object" else {}),
         **({"domain": choice["domain"], "domain_version": choice["domain_version"]} if choice.get("domain") else {}), **pins,
         "conditions": [{"condition_id": c["condition_id"], "attribute": c["attribute"], "operator": c["operator"], "value": c["value"], "parts": parts}
                        for c, parts in self_attrs]}
    vf = device.verifier()
    vg = sorted(set(used) & set(vf["groups"])) if curated else []
    if vg and vf["cached"] and ov.get("verifier", True):           # only when there are groups the re-verifier handles — shown in the plan and licenses (the user can turn it off)
        p["verifier"] = {"card_id": vf["card_id"], "hf_id": vf["hf_id"], "revision": vf["revision"], "runtime": vf["runtime"], "groups": vg}
        licenses.append(device.verifier_license(vf, msgs=True))
    return p


def _attr_quality(target_type: str, self_attrs: list, with_plate: bool, domain: str | None = attributes.CURATED_DOMAIN, nodes: list | None = None) -> dict:
    """Turn the measured basis of attribute conditions (calibration/attribute_thresholds.json) into a quality label. The measurement is on a public attribute dataset (research use) and
    not the accuracy for this input → confirmed is false. basis is measured only when every part is measured.
    Thresholds of the groups the re-verifier (ViT-L) handles were measured **through the re-verifier path**. If this plan has no re-verifier (freshly installed and not yet prepared, or turned off by the user),
    those measurements do not belong to this plan — they are not presented as measured."""
    cal = attributes.calibration()
    metrics, notes, states = {}, [], []
    attr = next((n for n in (nodes or []) if n.get("block") == "attribute.clip"), None)
    rechecked = set(((attr or {}).get("params") or {}).get("verifier", {}).get("groups") or []) if nodes is not None else None
    off_path = set()
    for c, parts in self_attrs:
        for ev in attributes.evidence_for(target_type, parts, cal, domain=domain):
            key = f"{c['condition_id']}:{ev['group']}={ev['label']}{_negative_key_suffix() if ev['side'] == 'false' else ''}"
            if rechecked is not None and domain == attributes.CURATED_DOMAIN and ev["group"] in device.VERIFIER_GROUPS and ev["group"] not in rechecked \
                    and ev["state"] == "measured":
                states.append("unmeasured")
                metrics[key] = i18n.Msg("plan.metric.unmeasured_without_verifier")
                off_path.add(ev["group"])
                continue
            states.append(ev["state"])
            if ev["state"] == "measured":
                metrics[key] = ev["precision"]
            elif ev["state"] == "unreliable":
                metrics[key] = f"unreliable(best {ev['best_precision']})"
                notes.append(i18n.Msg("plan.scope.attr_unreliable_negative" if ev['side'] == 'false' else "plan.scope.attr_unreliable",
                                      label=str(ev['label']), dataset=str(ev['dataset'])))
            else:
                metrics[key] = "unmeasured"
    srcs = [i18n.Msg("plan.scope.source_images", dataset=str(s['dataset']), count=str(s['n'])) for s in cal.get("sources", [])]
    if target_type == "object":                                     # object color — pixel color ratio rule
        return {"confirmed": False, "basis": "none", "metrics": dict(list(metrics.items())[:32]),
                "scope": i18n.Msg("plan.scope.object_color", present=f"{OBJ_COLOR['present_min']:.0%}", absent=f"{OBJ_COLOR['absent_max']:.0%}")}
    if domain != attributes.CURATED_DOMAIN:                         # another domain — the calibration table was measured only with the urban_street sentence templates
        return {"confirmed": False, "basis": "none", "metrics": dict(list(metrics.items())[:32]),
                "scope": i18n.Msg("plan.scope.attributes_other_domain", domain=str(domain), target_type=str(target_type))}
    if off_path:
        notes.append(i18n.Msg("plan.scope.attr_off_path", groups="·".join(sorted(off_path))))
    scope = i18n.joined([i18n.Msg("plan.scope.attributes_measured", sources=i18n.joined(srcs, ", ") if srcs else i18n.Msg("plan.scope.no_sources"),
                                  target=str(cal.get('target_precision', 0.85))),
                         *([" ", i18n.joined([x for i, n in enumerate(notes) for x in ((i18n.forms(" · ", ". "), n) if i else (n,))], ""),
                            i18n.forms("", ".")] if notes else []),   # the notices have no trailing period — add one only for other languages and separate notices with periods too (the source keeps ' · ')
                         *([" ", i18n.Msg("plan.scope.attr_unmeasured_labels")] if "unmeasured" in states else []),
                         *([" ", i18n.Msg("plan.scope.attr_plate_basis")] if with_plate else [])], "")
    return {"confirmed": False, "basis": "measured" if states and all(s == "measured" for s in states) else "none", "scope": i18n.source_clip(scope, 4000),
            "metrics": dict(list(metrics.items())[:32])}


SENTENCE_CAP = 4096          # length cap of plan sentence fields in responses (maxLength of the contract). On a Korean server the Korean is not cut (if over, the contract check rejects it, as in the original code); a server in another language cuts its own text (keep) — only other languages are shortened to this length


def _short(s: str, n: int) -> str:
    """Long user values put into the quality notes of other languages (request parts not captured · free phrases) — shortened to n characters (the source includes everything).
    Other languages are usually longer and easily exceed 4096 characters, and when they do the middle is trimmed — so a few values do not push out the server notes around them.
    The start and the end are kept (so two values that differ only at the end do not look the same). Ellipses · periods at the cut are detached so they do not double up."""
    if len(s) <= n:
        return s
    tail = n // 4
    return s[:n - tail - 1].rstrip(" .…") + "…" + s[len(s) - tail:].lstrip(" .…")


def _free_names(free: list, short: bool) -> str:
    """List of 'name = value' of free-phrase conditions (words of the request — not translated). short: for other languages — shorten names to 40 · values to 60 characters, but do not shorten if that makes them equal"""
    pairs = [(str(c["attribute"]), str(c["value"])) for c, _ in free]
    if short:
        cut = [(_short(a, 40), _short(v, 60)) for a, v in pairs]
        pairs = cut if len(set(cut)) == len(set(pairs)) else pairs
    return " · ".join(f"'{a} = {v}'" for a, v in pairs)


def _short_all(items: list, n: int) -> list:
    """Several values through _short — if shortening makes some values equal, do not shorten (so different conditions · request parts do not look the same)"""
    out = [_short(x, n) for x in items]
    return out if len(set(out)) == len(set(items)) else list(items)


def _then(scope, sentence):
    """Append a sentence after the quality notes with one space and cut to 4000 characters (the same text as the original (scope + ' ' + sentence)[:4000]) — cut only in the source.
    Other languages are usually longer: cutting the end at every step would drop the caution sentence at the very end — that text has its middle trimmed where it goes out (keep middle)."""
    return i18n.source_clip(i18n.joined([scope, " ", sentence], ""), 4000)


SENTENCE_FIELDS = ("readiness", "quality.scope", "quality.metrics", "licenses")   # fields of a saved plan that may hold sentences (Msg) — a sentence in any other field is a bug


def _keep_sentences(plan: dict, side: dict | None, ident: dict | None = None) -> dict:
    """Sentences (Msg) in the plan → a new plan with the source (Korean) text written in (new containers are made so shared constants are not modified). IDs and values go to side["messages"] by place,
    facts outside the plan to side["facts"] (excluded_references — the number of unused internet-collected references, 0 without an identity condition · with exclusions, excluded_by — the switch that caused them)."""
    found = []

    def walk(o, path, plain):
        if isinstance(o, i18n.Msg):
            if not any(path == f or path.startswith(f + ".") for f in SENTENCE_FIELDS):
                raise ValueError(i18n.t("planner._keep_sentences.outside_fields", path=str(path), fields=str(SENTENCE_FIELDS)))
            if not plain:                                             # places whose key contains a dot (condition IDs, etc.) cannot be found again by path — only the source text is written
                return i18n.source_text(o)
            found.append((path, o))
            return o
        if isinstance(o, dict):
            return {k: walk(v, f"{path}.{k}" if path else str(k), plain and "." not in str(k)) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [walk(v, f"{path}.{i}", plain) for i, v in enumerate(o)]
        return o
    out = walk(plan, "", True)
    box = {}
    for path, m in found:
        n = len(i18n.source_text(m))                                  # on a Korean server a text over the cap is not cut — the contract check rejects it, as in the original code; another server
        i18n.keep(out, path, m, cut=SENTENCE_CAP if n <= SENTENCE_CAP or i18n.DEFAULT != i18n.KO else None, side=box, middle=path == "quality.scope")   # cuts its longer text (the end kept in the middle cut)
    if isinstance(side, dict):
        side["messages"] = box
        n = (ident or {}).get("collected_excluded")
        ok = isinstance(n, int) and not isinstance(n, bool) and n >= 0
        by = (ident or {}).get("excluded_by")
        side["facts"] = {"excluded_references": n if ok else 0,
                         **({"excluded_by": by} if ok and n and by in ("collect_enabled", "collected_realtime_enabled") else {})}
    return out


def _e(a, ap, b, bp):
    return {"from": {"node_id": a, "port": ap}, "to": {"node_id": b, "port": bp}}


def graph_issues(plan: dict) -> list[dict]:
    """Semantic check of the PlanSpec graph (items 1·2·3 of README §7). Called again right before running."""
    out = []
    nodes = {}
    for i, n in enumerate(plan["nodes"]):
        if n["node_id"] in nodes:
            out.append(issue("duplicate_node", i18n.ko_text(i18n.Msg("issue.duplicate_node", node_id=str(n['node_id']))), f"/nodes/{i}", i18n.Msg("issue.duplicate_node", node_id=str(n['node_id'])))); continue
        nodes[n["node_id"]] = n
        b = blocks.get(n["block"])
        if b is None or not b["implemented"]:
            out.append(issue("unknown_block", i18n.ko_text(i18n.Msg("issue.unknown_block", block=str(n['block']))), f"/nodes/{i}/block", i18n.Msg("issue.unknown_block", block=str(n['block'])))); continue
        if n["block_version"] != b["block_version"]:
            out.append(issue("block_version_mismatch", i18n.ko_text(i18n.Msg("issue.block_version_mismatch", block=str(n['block']), version=str(n['block_version']), registered=str(b['block_version']))), f"/nodes/{i}/block_version",
                             i18n.Msg("issue.block_version_mismatch", block=str(n['block']), version=str(n['block_version']), registered=str(b['block_version']))))
        for e in contract.params_errors(b["params_schema"], n["params"]):
            out.append(issue("bad_params", f"{n['node_id']}: {e['path']} {e['message']}", f"/nodes/{i}/params"))
        if b["model_required"] and "model" not in n:
            out.append(issue("model_missing", i18n.ko_text(i18n.Msg("issue.model_missing", node_id=str(n['node_id']))), f"/nodes/{i}", i18n.Msg("issue.model_missing", node_id=str(n['node_id']))))
        if not b["model_required"] and "model" in n:
            out.append(issue("model_unexpected", i18n.ko_text(i18n.Msg("issue.model_unexpected", node_id=str(n['node_id']))), f"/nodes/{i}/model", i18n.Msg("issue.model_unexpected", node_id=str(n['node_id']))))
    bound = {b["input_id"] for b in plan["inputs"]}
    for n in nodes.values():
        if n["block"].startswith("source.") and n["params"].get("input_id") not in bound:
            out.append(issue("unbound_input", i18n.ko_text(i18n.Msg("issue.unbound_input", node_id=str(n['node_id']), input_id=str(n['params'].get('input_id')))), None,
                             i18n.Msg("issue.unbound_input", node_id=str(n['node_id']), input_id=str(n['params'].get('input_id')))))
    seen_to, adj, indeg = set(), defaultdict(list), {k: 0 for k in nodes}
    for i, e in enumerate(plan["edges"]):
        a, b = nodes.get(e["from"]["node_id"]), nodes.get(e["to"]["node_id"])
        if a is None or b is None:
            out.append(issue("unknown_node", i18n.ko_text(i18n.Msg("issue.unknown_node")), f"/edges/{i}", i18n.Msg("issue.unknown_node"))); continue
        ba, bb = blocks.get(a["block"]), blocks.get(b["block"])
        if not ba or not bb:
            continue
        ta, tb = blocks.port_type(ba, e["from"]["port"], "out"), blocks.port_type(bb, e["to"]["port"], "in")
        if ta is None or tb is None:
            out.append(issue("unknown_port", f"{e['from']['node_id']}.{e['from']['port']} → {e['to']['node_id']}.{e['to']['port']}", f"/edges/{i}")); continue
        if ta != tb:
            out.append(issue("port_type_mismatch", f"{ta} → {tb}", f"/edges/{i}"))
        key = (e["to"]["node_id"], e["to"]["port"])
        if key in seen_to:
            out.append(issue("duplicate_input", i18n.ko_text(i18n.Msg("planner.graph_issues.duplicate_input", node_id=str(key[0]), port=str(key[1]))), f"/edges/{i}", i18n.Msg("issue.duplicate_input", port=f"{key[0]}.{key[1]}")))
        seen_to.add(key)
        adj[a["node_id"]].append(b["node_id"]); indeg[b["node_id"]] += 1
    for n in nodes.values():
        b = blocks.get(n["block"])
        for p in (b["inputs"] if b else []):
            if p["required"] and (n["node_id"], p["name"]) not in seen_to:
                out.append(issue("missing_input", i18n.ko_text(i18n.Msg("planner.graph_issues.missing_input", node_id=str(n['node_id']), port=str(p['name']))), None, i18n.Msg("issue.missing_input", port=f"{n['node_id']}.{p['name']}")))
    order, q, deg = [], deque(k for k, d in indeg.items() if d == 0), dict(indeg)
    while q:
        k = q.popleft(); order.append(k)
        for nb in adj[k]:
            deg[nb] -= 1
            if deg[nb] == 0:
                q.append(nb)
    if len(order) != len(nodes):
        out.append(issue("cycle", i18n.ko_text(i18n.Msg("issue.cycle")), None, i18n.Msg("issue.cycle")))
    outs = [k for k, n in nodes.items() if n["block"].startswith("output.")]
    if len(outs) != 1:
        out.append(issue("output_count", i18n.ko_text(i18n.Msg("issue.output_count", count=str(len(outs)))), None, i18n.Msg("issue.output_count", count=str(len(outs)))))
    else:
        rev = defaultdict(list)
        for a, bs in adj.items():
            for b in bs:
                rev[b].append(a)
        reach, q = {outs[0]}, deque([outs[0]])
        while q:
            for a in rev[q.popleft()]:
                if a not in reach:
                    reach.add(a); q.append(a)
        dangling = sorted(set(nodes) - reach)
        if dangling:
            out.append(issue("dangling_node", i18n.ko_text(i18n.Msg("issue.dangling_node", nodes=str(dangling))), None, i18n.Msg("issue.dangling_node", nodes=str(dangling))))
    return out


def topo_order(plan: dict) -> list[str]:
    adj, indeg = defaultdict(list), {n["node_id"]: 0 for n in plan["nodes"]}
    for e in plan["edges"]:
        adj[e["from"]["node_id"]].append(e["to"]["node_id"]); indeg[e["to"]["node_id"]] += 1
    q, order = deque(n["node_id"] for n in plan["nodes"] if indeg[n["node_id"]] == 0), []
    while q:
        k = q.popleft(); order.append(k)
        for nb in adj[k]:
            indeg[nb] -= 1
            if indeg[nb] == 0:
                q.append(nb)
    return order
