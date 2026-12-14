"""Natural-language request → TaskSpec. The built-in LLM writes it, and the server decides whether to accept it through contract · semantic checks.

Principles (contracts/v0/README §2·§3):
- A TaskSpec is the request's intent, independent of any model. Conditions the current executor cannot handle (clothing attributes etc.) are written down **without dropping them** — whether they are supported is decided at the planning stage.
- If there is no target, or the request is ambiguous enough to change the result, ask back (clarify). Any other interpretation is surfaced as assumptions.
- An LLM's confirmation is not user consent — only the task spec is stored here; planning · running are done separately by the app · the user.
- On format · semantic errors, the error list is attached and the LLM rewrites once. If it is still wrong, reject (no fixing by guesswork).
"""
from __future__ import annotations

import json
import re

from . import attributes, contract, i18n, langdata, morph, planner

MAX_ATTEMPTS = 2
KO = langdata.load("ko", "interpret")["texts"]   # Korean texts kept verbatim
FOLLOW_UP = KO["follow-up marker"]            # the marker that appends the user's answer to a clarifying question after the request — the prompt (SYSTEM) sees this marker and accepts 'proceed without that part' (examples: tasks/lang/ko/interpret.md)
REPLY_MAX = 500                   # length limit of the appended answer (the old path silently truncates · the path that picks a choice by id rejects when over)


def norm_reply(reply, cut: bool = True) -> str:
    """Into the form for appending an answer — collapse whitespace, strip both ends, cut at the limit (same rule as with_reply)"""
    r = re.sub(r"\s+", " ", str(reply or "")).strip()
    return r[:REPLY_MAX] if cut else r


def with_reply(text: str, reply) -> str:
    """Request + answer to the clarifying question → one block to feed into interpretation. The marker is attached in one place only (here) — so clients do not have to build and append the string."""
    r = norm_reply(reply)
    return f"{text.strip()}\n{FOLLOW_UP}: {r}" if r else text.strip()


def _model_items(raw) -> list:
    """A list field produced by the model — lists · objects are iterated as is, as in the old version (an object yields its keys). A single string is that one item (the old version split it per character); an empty string · whitespace-only string · number · boolean gives nothing (the old version blew up on numbers)"""
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    return list(raw) if isinstance(raw, (list, dict)) else []


def clean_options(raw) -> list:
    """Choices of the model's clarifying question — same text as the old version (str() · up to eight). The id-bearing choices (choices) drop empty · duplicate ones there"""
    return [str(o) for o in _model_items(raw)][:8]


def clean_assumptions(raw) -> list:
    """The model's assumption list — same text as the old version (str() · 300 characters · ten items)"""
    return [str(a)[:300] for a in _model_items(raw)][:10]

# The prompt is in English; measured against the earlier Korean prompt with the same requests, prompt cache off, temperature 0
# (15 interpretation sentences + 39 language · object-name · relation · video requests + 4 background ones):
#   external gpt-6-luna (the operations setting): 15/15 for both prompts, visible text in the wrong language 0 for both — 8 of 25 rows differ only in names (vehicle · the Korean word for car, thermos cup · insulated tumbler)
#   local Qwen3-14B Q4_K_M: 14/15 for both; English better on 4 (asks back on 'a strange thing', English names for a German object and a dog breed, an English question in the English app),
#   worse on 2 ('bicycles or motorcycles' written as one role with two body_type conditions; the condition of 'parked' written only in match — the server's omission warning shows it),
#   both wrong on 2 ('fire extinguisher' read as fire hydrant — the Korean prompt did it in role_id and summary too; 'laptop stand'). The system part is ≈440 tokens shorter (4,863 for a photo).
#   (the Korean requests: tasks/lang/ko/interpret.md)
# Example requests and answers stay Korean — they are data; summary · assumptions · question · options default to Korean unless a 'Display language' line says otherwise.
# The interpreter's prompt — its rules with their Korean examples — is Korean language data (tasks/lang/ko/interpret.json, texts["system prompt"]),
# kept verbatim since LLM-facing wording changes only when measured. _RULE_WHEN and _EXAMPLES_AT below cut it by its own text.
SYSTEM = KO["system prompt"]


# Prompt rules included or dropped depending on the input kind · the given context. The full prompt nearly fills the local model's context (8192 tokens) — always including all of it
# leaves only about 400 tokens for the answer, and the JSON of a request with three conditions gets cut off (measured: prompt 7,789 tokens, 2 of 15 sentences failed). Dropping rules that do not apply wins the room back.
# (start of the rule, condition for including it) — the start must match exactly one rule in SYSTEM (a test checks this).
_LIVE = ("camera", "screen")
_RULE_WHEN = (
    ('- In a video, "when did it appear', lambda k, c: k != "image"),
    ("- If the input is a photo (image)", lambda k, c: k == "image"),
    ("- If the input is a video (video)", lambda k, c: k != "image"),
    ('- In a video, "track it', lambda k, c: k != "image"),
    ("- If the input is camera · screen (live)", lambda k, c: k in _LIVE),
    ("- If a 'selected target' is given", lambda k, c: "selection" in c),
    ("- If a 'reference image' is given", lambda k, c: "example" in c),
    ("- If a 'reference person' is given", lambda k, c: "identity" in c),
)
# short rules for context that was not given (only the 'not given, but …' part of the long rule)
_NOT_GIVEN = {
    "selection": KO["not given: selection"],
    "example": KO["not given: example"],
    "identity": (KO["not given: identity"]),
}
_EXAMPLES_AT = "\nExample 1) "


def system_for(input_kind: str, given=()) -> str:
    """A prompt with only the rules this request needs. given: names of the given context ("selection" · "example" · "identity").
    For an unknown input kind nothing is dropped (errs on the broad side)."""
    given = set(given)
    cut = SYSTEM.index(_EXAMPLES_AT)
    rules, examples = SYSTEM[:cut], SYSTEM[cut:]
    known = input_kind in ("image", "video", *_LIVE)
    kept = []
    for item in re.split(r"\n(?=- )", rules):
        when = next((w for head, w in _RULE_WHEN if item.startswith(head)), None)
        if when is None or when(input_kind if known else None, given) or (not known and not item.startswith("- If a '")):
            kept.append(item)
    kept += [text for name, text in _NOT_GIVEN.items() if name not in given]
    return "\n".join(kept) + examples


def _prompt_actions(actions) -> dict:
    """The capability list's actions → the form put into the prompt. The three description texts go in English (the prompt's language) whatever the request language — even though the capability list in responses
    goes out in the request language, the interpreter prompt stays exactly as measured (down to the byte). Other fields (scopes · condition_kinds …) are values and stay as is."""
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in (actions or {}).items()}
    for action, field, note in (("count", "video", i18n.t("capability.actions.count.video", lang="en")),
                                ("find", "video", i18n.t("capability.actions.find.video", lang="en")),
                                ("track", "note", i18n.t("capability.actions.track.note", lang="en"))):
        if isinstance(out.get(action), dict) and field in out[action]:
            out[action][field] = note
    return out


def _caps_text(caps: dict) -> str:
    concepts = set()
    for m in caps.get("models", []):
        concepts.update(m.get("concepts") or [])
    aliases = ", ".join(f"{k}→{v}" for k, v in planner.CONCEPT_ALIASES.items())
    vocab = ((caps.get("attributes") or {}).get("targets") or {})
    attrs = "; ".join(f"{t}: " + ", ".join(f"{a}({'/'.join(map(str, vs[:12]))})" for a, vs in d.items()) for t, d in vocab.items())
    other = []
    for dname, d in (((caps.get("attributes") or {}).get("other_domains")) or {}).items():
        for t, gs in (d.get("targets") or {}).items():
            names = "/".join(((d.get("aliases") or {}).get(t) or [t])[:4])
            other.append(f"{dname}.{t}({names}): " + ", ".join(f"{g}({'/'.join(map(str, ls[:8]))})" for g, ls in gs.items()))
    return (f"Reference — target names the detector knows now: {', '.join(sorted(concepts))}\n"
            f"Korean aliases: {aliases}\nSupported actions (for reference; the server decides): {json.dumps(_prompt_actions(caps.get('actions', {})), ensure_ascii=False)}\n"
            f"Use these attribute names where possible (values in lowercase English) — {attrs}\n"
            + (f"Other domain vocabularies (group name = attribute, label = value) — {'; '.join(other)}\n" if other else "")
            + "Attributes and values not in the list (material, pattern, shoes, posture, …) that are in the request are not dropped: write them with an English name and a lowercase English phrase (e.g. outerwear.material leather, bottom.type jeans).")


DISPLAY_LANGUAGES = {"en": "English", "ja": "Japanese (日本語)", "zh-Hans": "Simplified Chinese (简体中文)", "zh-Hant": "Traditional Chinese (繁體中文)",
                     "fr": "French (Français)", "es": "Spanish (Español)", "ru": "Russian (Русский)", "ar": "Arabic (العربية)"}


def display_language_hint(lang) -> str:
    """One line naming the language for the user-visible parts of the interpretation (summary · assumptions · question · options) — follows the request language (Accept-Language)
    (the language chosen in the app; not guessed from the language of the request sentence). For the source language (Korean) · headerless requests · unknown languages it is an empty string —
    the prompt for Korean requests stays identical down to the byte. The prompt (system) is at its length limit, so the line is appended to the end of the user message. Other fields are kept from changing because of the display language,
    but fields the prompt says to write in English (concept of an object outside the list · attribute values …) are stated to stay in English — saying only 'do not translate' clashes with that rule.
    This text was chosen with the local model (Qwen3-14B Q4_K_M): ten texts were put into the same requests (English · Korean · Japanese · German,
    up to 27) — with the prompt cache off, the same request got the same answer (the production server keeps the cache on, so its answers may differ). With this text: writing the concept of an object outside the list
    as another object's name happened 0 times (other texts gave fire extinguisher → fire hydrant · laptop stand → notebook — though with this text too, one request had
    'fire hydrants' in the summary), all four clarifying questions were in English, and the English summary repeated the request verbatim 1/8 (old text 0/8). No text got the remark on 'needs confirmation' candidates into the English
    summary. The differences are one or two requests each — if you change the text, measure again the same way (cache off) (concept outside the list · clarification language · Korean in visible text · repeated summary)."""
    name = DISPLAY_LANGUAGES.get(lang) if isinstance(lang, str) else None
    if not name:
        return ""
    return (f"\nDisplay language: {name} — write the user-visible summary · assumptions · question · options in {name} (keep the summary short like the examples; do not copy the request). "
            "Write the other fields (role_id · concept · attributes · values · text-condition values · request phrases copied into unexpressed) by the rules as they are — "
            "do not change them because of the display language (fields the rules say to write in English stay in English).")


def _for_llm(x):
    """The copy sent to the LLM — hidden fields (starting with '_': user-facing messages etc.) are removed, so they never change the bytes of the repair feedback."""
    if isinstance(x, dict):
        return {k: _for_llm(v) for k, v in x.items() if not str(k).startswith("_")}
    if isinstance(x, list):
        return [_for_llm(v) for v in x]
    return x


def messages_for(text: str, input_kind: str, caps: dict, feedback: list | None = None, previous: str | None = None,
                 selection: dict | None = None, example: str | None = None, identity: str | None = None, lang: str | None = None) -> list:
    sel = (f"\nSelected target: {selection['value']} (kind {selection.get('label') or 'unknown'}, chosen in the scene at {selection.get('pts_s', 0):.1f} s)" if selection else "")
    sel += f"\nReference image: {example}" if example else ""
    sel += f"\nReference person: {identity}" if identity else ""
    given = [n for n, v in (("selection", selection), ("example", example), ("identity", identity)) if v]
    msgs = [{"role": "system", "content": system_for(input_kind, given) + "\n" + _caps_text(caps)},
            {"role": "user", "content": f"Input kind: {input_kind}{sel}\nRequest: {text}{context_hint(text, lang)}{display_language_hint(lang)}"}]
    if feedback:
        msgs += [{"role": "assistant", "content": previous or ""},
                 {"role": "user", "content": "The JSON above failed validation. Fix the errors and output only one JSON object of the same form again:\n" + json.dumps(_for_llm(feedback), ensure_ascii=False)}]
    return msgs


EVIDENCE = ("frame", "boxes", "crop", "text")


def _drop_nulls(x):
    if isinstance(x, dict):
        return {k: _drop_nulls(v) for k, v in x.items() if v is not None}
    if isinstance(x, list):
        return [_drop_nulls(v) for v in x if v is not None]
    return x


def repair(t: dict) -> tuple[dict, list]:
    """Only shape repairs that do not change the meaning — returns what was fixed (nothing hidden).
    Removes null keys · an empty match when there are no conditions · disallowed evidence values. Conditions · roles · values are not touched."""
    notes = []
    t2 = _drop_nulls(t)
    if t2 != t:
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.null_keys")), i18n.Msg("interpret.repair.null_keys")))   # what was fixed: the Korean text verbatim · other languages a message
    stray = [k for k in ("summary", "assumptions", "kind", "question", "options") if k in t2]
    if stray:                                                   # fields of the outer envelope put inside task — the meaning stays, only the misplaced fields are removed
        for k in stray:
            t2.pop(k)
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.stray_fields", fields=str(stray))), i18n.Msg("interpret.repair.stray_fields", fields=str(stray))))
    if not t2.get("conditions") and "match" in t2:
        t2.pop("match")
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.match_removed")), i18n.Msg("interpret.repair.match_removed")))
    if t2.get("action") != "count" and "aggregate" in t2:
        t2.pop("aggregate")
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.aggregate_removed", action=str(t2.get('action')))), i18n.Msg("interpret.repair.aggregate_removed", action=str(t2.get('action')))))
    out = t2.get("output")
    if isinstance(out, dict) and isinstance(out.get("evidence"), list):
        ev = [e for e in out["evidence"] if e in EVIDENCE]
        if ev != out["evidence"]:
            notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.evidence_removed", values=str([e for e in out['evidence'] if e not in EVIDENCE]))),
                                    i18n.Msg("interpret.repair.evidence_removed", values=str([e for e in out['evidence'] if e not in EVIDENCE]))))
            out["evidence"] = ev or ["boxes"]
    return t2, notes


# Korean words · particles · endings · patterns of the rule-based checks below: tasks/lang/ko/interpret.json (keys = these names in lower case; examples: tasks/lang/ko/interpret.md).
# A list that mixes languages keeps each language's words in tasks/lang/<language>/interpret.json under the same key.
_KO = langdata.load("ko", "interpret")
_LISTS = ("ko", "en", "ja", "zh", "es", "fr", "ru", "ar")          # the languages of the mixed lists, in the order the lists were written


def _words(key: str, part: str | None = None, langs=_LISTS) -> list:
    """One mixed-language list: the part of each language (tasks/lang/<language>/interpret.json), joined in the order of langs — the order the list was written in"""
    out = []
    for lg in langs:
        got = langdata.load(lg, "interpret")[key]
        out += got if part is None else got[part]
    return out


# target words that carry a gender → gender value (the standard value in attributes). The target is a person and the gender is a condition — small models put the word for 'woman' into the target name
# (measured: Qwen3.5 9B gives concept 'woman' in Korean, Qwen3 14B · Gemini give person + gender condition). Words meaning a child (girl) are not included — the age meaning would be lost.
GENDERED_CONCEPTS = {
    **{w: "woman" for w in _words("gendered_concepts", "woman")},
    **{w: "man" for w in _words("gendered_concepts", "man")},
}


def _add_to_match(t: dict, added: list, others: bool) -> None:
    """Puts a condition added by a repair into the verdict expression. If there is an existing expression, it is joined with 'and'.
    If there is no expression but the LLM wrote other conditions (others), no expression is made up — building one from the added condition alone would pass the format check
    while the conditions the LLM wrote stay outside the expression (a 'gray van' loses gray). The missing-expression error is left to make the LLM rewrite."""
    new = [{"op": "condition", "condition_id": c} for c in added]
    m = t.get("match") if isinstance(t.get("match"), dict) else None
    old = (m or {}).get("expr")
    if isinstance(old, dict) and old.get("op") == "all" and isinstance(old.get("args"), list):
        expr = {"op": "all", "args": old["args"] + new}
    elif isinstance(old, dict):
        expr = {"op": "all", "args": [old] + new}
    elif others or m:
        return
    else:
        expr = new[0] if len(new) == 1 else {"op": "all", "args": new}
    t["match"] = {"semantics": "strict", "expr": expr}


def _movable_conds(t: dict):
    """The condition list (a copy) of a spec that a repair may add conditions to. Given only when conditions is missing or is a list of objects — any other form (a single object · a string · a list mixed with strings) gives None.
    Rewriting the list of such a spec while adding a condition would let the wrong form pass the format check as if fixed, and the conditions the LLM wrote there would silently vanish.
    Left untouched, the format check catches it and makes the LLM rewrite."""
    conds = t.get("conditions")
    if conds is None:
        return []
    return list(conds) if isinstance(conds, list) and all(isinstance(c, dict) for c in conds) else None


def _new_cid(base: str, used: set) -> str:
    """Makes up one condition name not used yet (base · base_2 · base_3 …) and adds it to used"""
    cid, n = base, 2
    while cid in used:
        cid, n = f"{base}_{n}", n + 1
    used.add(cid)
    return cid


def gender_roles(t: dict) -> tuple[dict, list]:
    """Moves a gender contained in a role name into a condition: {concept: <the word for woman>} → {concept: "person"} + gender equals woman. The meaning stays the same (returns what was moved).
    Without moving, it would look for a detection target called 'woman', so either no plan can be made or the measured gender-verdict path is not used."""
    roles = t.get("roles")
    if not isinstance(roles, list):
        return t, []
    notes, conds = [], _movable_conds(t)
    if conds is None:
        return t, []
    used = {c.get("condition_id") for c in conds if isinstance(c.get("condition_id"), str)}
    added = []
    for r in roles:
        if not isinstance(r, dict) or not isinstance(r.get("concept"), str) or r.get("parent_role_id"):
            continue
        g = GENDERED_CONCEPTS.get(r["concept"].strip().lower())
        if not g:
            continue
        word = r["concept"]
        r["concept"] = "person"
        has = any(c.get("role_id") == r.get("role_id") and re.sub(r"^.*[.]", "", str(c.get("attribute") or "").lower()) in ("gender", "sex") for c in conds)
        if not has:
            cid = _new_cid(f"{r.get('role_id')}_gender", used)
            conds.append({"condition_id": cid, "role_id": r.get("role_id"), "kind": "attribute", "attribute": "gender", "operator": "equals", "value": g})
            added.append(cid)
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.gender_moved", word=str(word), gender=str(g))), i18n.Msg("interpret.repair.gender_moved", word=str(word), gender=str(g))))
    if added:
        t["conditions"] = conds
        _add_to_match(t, added, others=len(conds) > len(added))
    return t, notes


PLATE_WORDS = tuple(_words("plate_words"))


def ungrounded_roles(t: dict, text: str) -> tuple[dict, list]:
    """Removes a **license plate** role that is not in the request, was added by the LLM, and is used nowhere — a small model added a plate role to 'find the white car' (Qwen3 14B,
    copying the prompt's plate example). Removed only when the meaning does not change: it appears nowhere in outputs · aggregation · conditions · parents of used roles, and the request sentence has no word pointing to a license plate.
    Targets other than license plates are not removed — the request may have called that target by another word (table · dining table); in that case the server asks back as 'a request about two targets together'.
    Examples: tasks/lang/ko/interpret.md"""
    roles = t.get("roles")
    if not isinstance(roles, list) or len(roles) < 2 or not all(isinstance(r, dict) and isinstance(r.get("role_id"), str) for r in roles):
        return t, []
    low = str(text or "").lower()
    if any(w in low for w in PLATE_WORDS):
        return t, []
    used = [(t.get("output") or {}).get("role_id") if isinstance(t.get("output"), dict) else None,
            (t.get("aggregate") or {}).get("of") if isinstance(t.get("aggregate"), dict) else None,
            *(c.get("role_id") for c in (t.get("conditions") if isinstance(t.get("conditions"), list) else []) if isinstance(c, dict))]
    parent = {r["role_id"]: r.get("parent_role_id") for r in roles if isinstance(r.get("parent_role_id"), str)}      # non-string names (wrong form) are reported by the format check — no crash here
    used = {x for x in used if isinstance(x, str)}
    for rid in list(used):
        seen = set()
        while parent.get(rid) and rid not in seen:
            seen.add(rid); rid = parent[rid]; used.add(rid)
    keep = [r for r in roles if r["role_id"] in used or str(r.get("concept") or "").strip().lower() not in planner.PLATE_CONCEPTS]
    if keep and len(keep) < len(roles):
        gone = [r.get("concept") for r in roles if r not in keep]
        t["roles"] = keep
        return t, [i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.role_dropped", concept=str(c))), i18n.Msg("interpret.repair.role_dropped", concept=str(c))) for c in gone]
    return t, []


# a vehicle type · use word given as the target name (van · sedan · SUV · taxi · police car …) → the target is a vehicle and the word is an attribute condition of the vehicle.
# Left as is, the detector does not know that name so no plan can be made (van), or it widens to all vehicles. Names the detector knows (bus · truck · motorcycle) are not touched.
_KIND_GROUPS = ("body_type", "taxi", "emergency")
# 'police' in a value position means a police car, but as a target name it means the police (people) — only words that are themselves vehicles are moved from the target name
_KIND_KEEP = set(_words("_kind_keep", langs=("ko", "en")))


def kind_roles(t: dict) -> tuple[dict, list]:
    """Moves a vehicle type · use contained in a role name into a condition: {concept: <the word for van>} → {concept: "vehicle"} + body_type = van. The meaning stays the same (returns what was moved).
    Does for the vehicle vocabulary what gender_roles does — it reads from the vocabulary table (attributes.VALUES), so new words in the table are picked up automatically."""
    roles = t.get("roles")
    if not isinstance(roles, list):
        return t, []
    conds = _movable_conds(t)
    if conds is None:
        return t, []
    used = {c.get("condition_id") for c in conds if isinstance(c.get("condition_id"), str)}
    notes, added = [], []
    for r in roles:
        if not isinstance(r, dict) or not isinstance(r.get("concept"), str) or r.get("parent_role_id"):
            continue
        w = attributes._norm(r["concept"])
        hit = next(((g, attributes.VALUES[g][w]) for g in _KIND_GROUPS if w in attributes.VALUES[g] and w not in _KIND_KEEP), None)
        if not hit:
            continue
        group, label = hit
        # the value is the word exactly as the request wrote it (if English) — shortening 'pickup truck' to 'pickup' makes the later omission check think the Korean word for truck was dropped
        en = w if w.isascii() else next(k for k in attributes.VALUES[group] if attributes.VALUES[group][k] == label and k.isascii())
        word, r["concept"] = r["concept"], "vehicle"
        has = any(c.get("role_id") == r.get("role_id") and c.get("kind") == "attribute" and attributes.VALUES[group].get(attributes._norm(c.get("value"))) == label for c in conds)
        if not has:
            cid = _new_cid(f"{r.get('role_id')}_{group}", used)
            conds.append({"condition_id": cid, "role_id": r.get("role_id"), "kind": "attribute", "attribute": group, "operator": "equals", "value": en})
            added.append(cid)
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.vehicle_kind_moved", word=str(word), group=str(group), value=str(en))),
                                i18n.Msg("interpret.repair.vehicle_kind_moved", word=str(word), group=str(group), value=str(en))))
    if added:
        t["conditions"] = conds
        _add_to_match(t, added, others=len(conds) > len(added))
    return t, notes


# a word meaning an age given as the target name (child · elderly) → the target is a person and the age is a condition. Left as is, the detector does not know that name and no plan can be made
# (measured: Qwen3 14B turned 'how many children?' into concept 'child' (in Korean) + age child). Values in English — the server does not translate.
AGE_CONCEPTS = {**{w: "child" for w in _KO["age_concepts"]["child"]}, **{w: "baby" for w in _KO["age_concepts"]["baby"]},
                **{w: "elderly" for w in _KO["age_concepts"]["elderly"]}}
AGE_GENDER = dict(_KO["age_gender"])        # words carrying both age and gender — both are moved


def age_roles(t: dict) -> tuple[dict, list]:
    """Moves an age contained in the target name into a condition: {concept: <the word for child>} → {concept: "person"} + age = child (if an age condition already exists, only the name is fixed). The meaning stays the same.
    Words that also carry a gender (grandmother · boy) move the gender condition too — moving only the age would widen 'grandmother' to 'an elderly person'.
    An age condition is not in the attribute list, so it becomes a free-text phrase about a person (if the switch is off, the plan is rejected for a policy reason) — it never silently counts all people."""
    roles = t.get("roles")
    if not isinstance(roles, list):
        return t, []
    conds = _movable_conds(t)
    if conds is None:
        return t, []
    used = {c.get("condition_id") for c in conds if isinstance(c.get("condition_id"), str)}
    notes, added = [], []
    for r in roles:
        if not isinstance(r, dict) or not isinstance(r.get("concept"), str) or not isinstance(r.get("role_id"), str) or r.get("parent_role_id"):
            continue
        key = r["concept"].strip().lower()
        age = AGE_CONCEPTS.get(key)
        if not age:
            continue
        word, r["concept"] = r["concept"], "person"
        moved = []
        for attr, names, value in (("age", ("age", "age_group"), age), ("gender", ("gender", "sex"), AGE_GENDER.get(key))):
            if not value or any(c.get("role_id") == r["role_id"] and re.sub(r"^.*[.]", "", str(c.get("attribute") or "").lower()) in names for c in conds):
                continue
            cid = _new_cid(f"{r['role_id']}_{attr}", used)
            conds.append({"condition_id": cid, "role_id": r["role_id"], "kind": "attribute", "attribute": attr, "operator": "equals", "value": value})
            added.append(cid)
            moved.append(f"{attr} = {value}")
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.meaning_moved", word=str(word), conditions=' · '.join(moved))),
                                i18n.Msg("interpret.repair.meaning_moved", word=str(word), conditions=", ".join(moved))) if moved
                     else i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.person_fixed", word=str(word))), i18n.Msg("interpret.repair.person_fixed", word=str(word))))
    if added:
        t["conditions"] = conds
        _add_to_match(t, added, others=len(conds) > len(added))
    return t, notes


# **Surfaces** (does not block) cases where the modifier right before a target was not captured in a condition. Measured: the local Qwen3 14B, on 'how many parked cars?' · 'how many people walking?',
# did not write the modifier as a condition and counted all cars · people (4 of 27 sentences). Examples in the prompt only fix the words in the examples — the server checks instead of leaving it to the model.
# **A check by word shape leaks both ways** (tested on 669 sentences: the first version put false warnings on 5 of 60 ordinary sentences — it took nouns ending in the final consonant n · adverbs · the ending -myeon (if) ·
# contracted pronouns for modifiers). So what it does is bounded to 'one warning': a miss is the same as before, and a wrong catch adds one more warning saying "that word was not reflected".
# The lists below were tuned on those sentences — new words will keep coming. When adding to a list, lean towards 'missing the modifier' (piled-up false warnings make people stop reading them).
# Korean requests only. Targets with even one condition are skipped (we cannot tell which word went into which condition). The Korean requests and words: tasks/lang/ko/interpret.md
_MOD_STOP = set(_KO["_mod_stop"])           # forms that do not narrow the target: there is · not there · seen · shown · filmed · passing · this kind · all · other · how many · each … (from 'appeared' on: words like 'there is · is seen · was filmed')
# words ending in the final consonant n that are not modifier forms — nouns for photos · time · amounts, adverbs, contracted pronouns, conjunctions, numerals
_MOD_NOT = set(_KO["_mod_not"])
_MOD_LINK = (0, 4, 6, 9, 14)                                        # final vowel of the preceding word a · eo · yeo · wa · wo (vowel numbers) — the preceding word of 'standing' · 'lying' · 'turned on' (with itneun)
_MOD_HERE = set(_KO["_mod_here"])           # 'shown in the photo' — says it is there, not what the target looks like
_MOD_QUANT = set(_KO["_mod_quant"])         # words that sit between a modifier and the target ('all parked cars')
_TOPIC_NOUNS = set(_KO["_topic_nouns"])
_NAME_FAMILY = ({"car", "vehicle"},)                                # targets called by the same word in a request (car · vehicle · automobile) — the name is found whichever one the LLM wrote
# what may follow a target name (particles (josa) · predicate endings (eomi)), as one regex alternation. Anything not listed here makes it a different word (book ≠ desk, car ≠ garage) — a missing particle errs on the side of missing
_NAME_TAIL = _KO["_name_tail"]
_WORD_START = "(?<![0-9A-Za-z\uac00-\ud7a3])"               # Hangul syllables (U+AC00–U+D7A3) — only at the start of a word: the particle after 'CCTV' and the counter after '1' are not taken as words (and long texts do not slow it down)
_HERE_GLUED = re.compile(_KO["_here_glued"])     # written without spaces: here-located · in-the-photo
# single forms the word-shape path compares with (same file)
_NOT_MOD_LAST = _KO["_not_mod_last"]        # last syllables that end a word in n without being a modifier form: only · just · if
_PARTICLE_ENDS = tuple(_KO["_particle_ends"])   # noun + particle endings that end in n (in · at · from · toward · than + topic)
_TOPIC_LAST = _KO["_topic_last"]            # the topic particles -eun · -neun as a last syllable
_PLURAL = _KO["_plural"]                    # the plural suffix -deul (a regex piece, inserted as is)
_BE_FORM = _KO["_be_form"]                  # itneun (that is there; also the auxiliary of '-eo itneun' · '-go itneun')
_AUX_LAST = _KO["_aux_last"]                # last syllables of the word before itneun in '-go itneun' · '-hae itneun' · '-dwae itneun'
_BE_FORMS = tuple(_KO["_be_forms"])         # itneun · eomneun (with · without)
_SUBJECT_LAST = _KO["_subject_last"]        # the subject particles -i · -ga as a last syllable
_NOT_SUBJECT = tuple(_KO["_not_subject"])   # words ending in those syllables that are not noun + subject particle: here · there · over there · where · between
_I_TOPIC = tuple(_KO["_i_topic"])           # 'I' + the topic particle (plain · humble · contracted)
_DEMONSTRATIVES = tuple(_KO["_demonstratives"])   # this · that · that (over there)
# what uncovered_modifiers compares a found word with (same file)
_COLOR_TAIL = _KO["_color_tail"]            # regex: the noun 'color' (+ the genitive particle) at the end of a word
_COLOR_WORD = _KO["_color_word"]            # the noun 'color'
_AGE_MODIFIERS = tuple(tuple(x) for x in _KO["_age_modifiers"])   # (modifier, age) pairs that say again the age already in the name: young + child · young + baby · old + elderly · aged + elderly


def _ends_n(w: str) -> bool:
    """Does a Hangul word end in a modifier form (parked · running · empty · open · big · wearing). Even if it ends in the final consonant n, a noun with a particle (the photo + topic · in the video + topic · only with the model),
    a connective form (if you look · or else), or a noun · adverb (photo · during · first) is not. Examples: tasks/lang/ko/interpret.md"""
    if not w or not ("\uac00" <= w[-1] <= "\ud7a3") or (ord(w[-1]) - 0xAC00) % 28 != 4:      # Hangul syllables (U+AC00–U+D7A3); final consonant 4 = n
        return False
    if w[-1] in _NOT_MOD_LAST or w in _MOD_NOT or w.endswith(_PARTICLE_ENDS):
        return False
    return not (w[-1] in _TOPIC_LAST and w[:-1] in _TOPIC_NOUNS)


def _shape_modifiers(text: str, names: set, nouns: set) -> list:
    """The word-shape path — when there is no morphological analyzer (Korean). Returns the modifiers before names as phrases. Examples: tasks/lang/ko/interpret.md"""
    tail = rf"(?=(?:{_PLURAL})?(?:{_NAME_TAIL})?(?![\uac00-\ud7a3]))"          # [...] = Hangul syllables (U+AC00–U+D7A3)
    out = []
    for name in sorted(names, key=len, reverse=True):
        after = tail if not name.isascii() else r"(?![A-Za-z0-9])" + tail
        # the modifier must be a Hangul word — English names (TV · SUV) are found too, but nothing is caught in English sentences
        for m in re.finditer(rf"(?:{_WORD_START}([\uac00-\ud7a3]+)\s+)?{_WORD_START}([\uac00-\ud7a3]+)\s+{re.escape(name)}{after}", text, re.I):    # Hangul syllables (U+AC00–U+D7A3)
            prev, w = m.group(1) or "", m.group(2)
            if w == _BE_FORM and prev and (ord(prev[-1]) - 0xAC00) % 28 == 0 and ((ord(prev[-1]) - 0xAC00) // 28) % 21 in _MOD_LINK:
                if prev in _MOD_HERE:
                    continue
                w = f"{prev} {w}"                                   # standing · lying · turned on
            elif w == _BE_FORM and len(prev) >= 2 and prev[-1] in _AUX_LAST:
                w = f"{prev} {w}"                                   # walking · stopped · parked
            elif w in _BE_FORMS and len(prev) >= 2 and prev[-1] in _SUBJECT_LAST and prev not in _NOT_SUBJECT:
                w = f"{prev} {w}"                                   # without a plate · with luggage
            elif w in _MOD_QUANT and _ends_n(prev) and prev not in _MOD_STOP and not (prev[-1] in _TOPIC_LAST and prev[:-1] in nouns) \
                    and prev not in _I_TOPIC:
                w = prev                                            # all parked cars · one fallen person
            elif not _ends_n(w) or w in _MOD_STOP:
                continue
            elif w in _I_TOPIC and not prev:
                continue                                            # 'I' + topic at the start of a sentence is the topic (the same forms in 'broken-down car' · 'bird flying in the sky' are still checked)
            elif w[-1] in _TOPIC_LAST and (w[:-1] in nouns or prev in _DEMONSTRATIVES):
                continue                                            # the dog is next to a person · this image, a car — particles attached to nouns
            elif _HERE_GLUED.fullmatch(w):
                continue                                            # written without spaces: here-located · in-the-photo · seen-on-screen
            if w not in out:
                out.append(w)
    return out


def _asked(text: str) -> str:
    """What the user first said in the request text (the answer to a clarifying question, appended after the FOLLOW_UP marker, is removed)"""
    return text.split(f"\n{FOLLOW_UP}:")[0] if isinstance(text, str) else ""


def _clean(p: str) -> str:
    """A phrase for a hint line · warning — on one line (runs of whitespace collapsed), quotes and control characters removed. A phrase spanning lines is not included (empty string)"""
    if "\n" in p or "\r" in p:
        return ""
    return re.sub(r"\s+", " ", re.sub(r'[\x00-\x1f"“”]', " ", p)).strip(" ,.，。")[:120]


def backdrop_spans(text: str) -> list:
    """Spans of the context part in the request text (what the user first said) [(start, end)] — Korean only. Not checked when the request exceeds the analysis limit (morph.MAX_TEXT):
    if the question part falls off at the cut end, even the target gets read as context."""
    text = _asked(text)
    if not text or len(text) > morph.MAX_TEXT:
        return []
    return [(s, e) for s, e in morph.capture_context(text)[:3] if _clean(text[s:e])]


def context_phrases(text: str) -> list:
    """Parts of the request text that say where · when the photo · video was taken (context) — picked out by the server (morph_ctx, Korean). Up to three, phrases up to 120 characters"""
    text = _asked(text)
    out = []
    for s, e in backdrop_spans(text):
        p = _clean(text[s:e])
        if p and p not in out:
            out.append(p)
    return out


def narrowing_phrases(text: str) -> list:
    """Words in the request text that narrow the target by a place · time inside the scene ('in front of the door' · 'during the first 10 seconds') — picked out by the server (morph_ctx, Korean). Up to three"""
    text = _asked(text)
    if not text or len(text) > morph.MAX_TEXT:
        return []
    return [w for w in (_clean(x) for x in morph.scene_narrowing(text, backdrop_spans(text))[:3]) if w]


def _only_inside(w: str, text: str, spans: list) -> bool:
    """Does phrase w appear in the request text 'only inside' the context spans. If the same word also appears outside the context (the 'big' of the truck in 'a big truck on the main-road CCTV', where 'main road' starts with the same word), it does not belong to the context.
    A phrase not found verbatim in the request (the model shortened it) is checked word by word: every word must be inside the context and none outside."""
    if not w or not spans:
        return False

    def where(piece):
        hits, p = [], text.find(piece)
        while p >= 0:
            hits.append(any(s <= p and p + len(piece) <= e for s, e in spans))
            p = text.find(piece, p + 1)
        return hits
    whole = where(w)
    if whole:
        return all(whole)
    words = [x for x in w.split() if x]
    return bool(words) and all((h := where(x)) and all(h) for x in words)


def context_hint(text: str, lang=None) -> str:
    """The 'Background:' (context) line attached to an interpretation request: words saying where · when it was taken are not used as conditions and are not asked about.
    A single rule line in the prompt was not followed by the local model (120 sentences written blind: clean handling of the 44 context-only sentences 27 → 20 — it wrote the context into 'uncaptured parts').
    So the server picks out that part and points it out per request. If the display language (lang) is not Korean, that assumption is not left to the model — the server writes it in the request language
    (assemble). Given a Korean template, the model copied that Korean sentence verbatim even in an English app, and when told to write in that language it also translated the quoted request phrase, so the server added a Korean
    assumption on top (checked with the local model). With only 'do not write it in assumptions either', the model translated the context into English and wrote it into unexpressed
    (2 of 5 — it becomes an 'uncaptured part' and reaches the result sentence) — so it is kept out of both fields (0 of 5). The line for Korean · headerless requests stays identical down to the byte."""
    if not isinstance(text, str):
        return ""
    ps = context_phrases(text)
    out = ""
    if ps:
        quoted = " · ".join(f'"{p}"' for p in ps)
        # saying only 'where · when it was taken' makes the model write 'treated as where · when it was taken' in the assumptions even for "it's a puppy photo" (what was photographed) — so it says it is about which photo · video it is
        # (the Korean of both, and the Korean assumption the line below asks for: tasks/lang/ko/interpret.md)
        name = DISPLAY_LANGUAGES.get(lang) if isinstance(lang, str) else None
        note = (f"{KO['context_hint.1']}" if not name else
                "write it in neither assumptions nor unexpressed — the server writes that assumption")
        out += (f"\nBackground: {quoted} — looks like words saying which photo or video this is (where · when · what was filmed) (the server picked them out). If so, do not use them as conditions, areas or times, "
                f"do not ask back because of them, and do not write them into unexpressed ({note}). Read the rest of the request by the usual rules — do not drop any target or condition.")
    # words narrowing by a place · time inside the scene are not context: such words are asked about as usual. Given only the context line, the local model read the whole request as 'do not ask back'
    # (120 sentences written blind: clarifications on the 20 sentences with both context and narrowing words 13 → 0). Not given when the user has already answered a clarifying question (the FOLLOW_UP marker) — then it proceeds without that part.
    ns = narrowing_phrases(text) if f"\n{FOLLOW_UP}:" not in text else []
    if ns:
        quoted = " · ".join(f'"{p}"' for p in ns)
        out += (f"\nWords narrowing by place or time: {quoted} — not background (the server picked them out). If they select targets by a place or time inside the scene, there is no field for them (①·②·③) — "
                f"then ask back with B (reason \"inexpressible\") by the rules, and do not make up conditions such as position or location. If they describe the target's own clothing or posture, write conditions as usual.")
    return out


def uncovered_modifiers(t: dict, text: str) -> list:
    """Modifiers right before a target name in the request that went into no condition (up to four). Checked only when that role has no condition at all
    (with conditions we cannot tell which word went where — words of the attribute vocabulary are checked separately by value_gaps). A spec of the wrong form gets an empty list — that is the format check's job.
    Korean requests are checked with the morphological analyzer (morph — Kiwi). If the analyzer is not installed, it falls back to the word-shape path (_shape_modifiers).
    English · Chinese · Russian · Japanese requests are checked with dependency parsing (morph_ud — spaCy). If that analyzer is not installed, they are not checked.
    For Korean it additionally checks words narrowing by a place · time inside the scene ('in front of the door' · 'during the first 10 seconds') — there is no field to write them in, so if interpretation silently drops them the result widens.
    Words in the part that says where · when the photo · video was taken (context) are not treated as modifiers. Examples: tasks/lang/ko/interpret.md"""
    roles = t.get("roles") if isinstance(t, dict) else None
    if not isinstance(roles, list) or not isinstance(text, str):
        return []
    conds = [c for c in (t.get("conditions") if isinstance(t.get("conditions"), list) else []) if isinstance(c, dict)]
    known = set(attributes.COLOR) | {k for tb in attributes.VALUES.values() for k in tb}
    nouns = {k for k in planner.CONCEPT_ALIASES if not k.isascii()} | {r["concept"].strip() for r in roles if isinstance(r, dict) and isinstance(r.get("concept"), str)}
    top = [r for r in roles if isinstance(r, dict) and isinstance(r.get("concept"), str) and not r.get("parent_role_id")]
    # only targets that go out in the answer (and their parents) are checked — if the model made one more role from another name in the request (shelf · sign), the modifiers of that name would also be reported as 'missing'
    asked = {x for x in ((t.get("output") or {}).get("role_id") if isinstance(t.get("output"), dict) else None,
                         (t.get("aggregate") or {}).get("of") if isinstance(t.get("aggregate"), dict) else None) if isinstance(x, str)}
    if asked:
        by_id = {r["role_id"]: r for r in roles if isinstance(r, dict) and isinstance(r.get("role_id"), str)}
        for rid in list(asked):
            for _ in range(4):
                rid = (by_id.get(rid) or {}).get("parent_role_id")
                if not isinstance(rid, str):
                    break
                asked.add(rid)
        if any(isinstance(r.get("role_id"), str) and r["role_id"] in asked for r in top):
            top = [r for r in top if isinstance(r.get("role_id"), str) and r["role_id"] in asked]
    text = _asked(text)                                   # the answer to a clarifying question (FOLLOW_UP: 'count all dogs') is not a modifier of the request
    lang = morph.lang_of(text)
    if lang is None and morph.has_hangul(text):
        lang = "ko"                                       # the language could not be determined but there is Hangul — check with the Korean analyzer (a Korean request mixed with many Latin-script words)
    by_morph = lang == "ko"
    ctx = backdrop_spans(text) if by_morph else []
    out = []
    for r in top:
        if any(c.get("role_id") == r.get("role_id") for c in conds):
            continue
        c = r["concept"].strip().lower()
        key = planner.CONCEPT_ALIASES.get(c, c)
        keys = {key}.union(*(fam for fam in _NAME_FAMILY if key in fam))
        names = {k.lower() for k, v in planner.CONCEPT_ALIASES.items() if v in keys} | ({c} if c else set())
        found = None
        if by_morph:
            try:
                found = morph.ko_noun_modifiers(text, names, single_target=len(top) == 1, context_nouns=_TOPIC_NOUNS, other_names=nouns)
            except Exception:                                       # noqa: BLE001 — an analyzer error must not kill interpretation. Falls back to the shape check
                found = None
        if found is None and lang in ("en", "zh", "ru", "ja"):
            extra = len(re.split(r"[\s-]+", c)) - 1 if c.isascii() else 0      # number of extra words in a multi-word English concept name ('police car')
            found = morph.other_noun_modifiers(lang, text, names | {r["concept"].strip().lower()}, single_target=len(top) == 1, extra_words=max(0, extra)) or []
        elif found is None:
            found = _shape_modifiers(text, names, nouns) if lang in ("ko", None) else []
        for w in found:
            if lang != "ko":
                w = _clean(w)
            if not w or _only_inside(w, text, ctx):
                continue                                            # a word only inside the context part (the 'taken' of 'it is a photo taken last week …'). If it also appears outside the context, it is the target's modifier
            first = w.split()[0]
            if w in known or first in known or re.sub(_COLOR_TAIL, "", w) in known or w.replace(_COLOR_WORD, "") in known:
                continue                                            # color · vocabulary words are checked by value_gaps
            if (w, AGE_CONCEPTS.get(c)) in _AGE_MODIFIERS:
                continue                                            # young child · aged elder — the same as the age in the name (age_roles moves it into a condition)
            if w not in out:
                out.append(w)
    if by_morph and top:
        # words narrowing by a place · time inside the scene: there is no field for them. If there is no free-text condition at all but the request has such words, they were dropped (with a free-text phrase they may be in it, so we cannot tell)
        free = [c for c in conds if c.get("kind") == "attribute" and isinstance(c.get("attribute"), str) and c["attribute"] not in attributes.VALUES
                and not c["attribute"].endswith("color") and c["attribute"] not in ("selected", "example", "identity", "gender", "age")]
        if not free:
            for w in ((_clean(x) for x in morph.scene_narrowing(text, ctx)) if len(text) <= morph.MAX_TEXT else ()):
                if not w or any(w in o for o in out):
                    continue
                out = [o for o in out if o not in w] + [w]             # 'standing in front of the sink' rather than 'standing' — the longer one tells what was dropped
    return out[:4]


def person_phrase_roles(t: dict) -> tuple[dict, list]:
    """A phrase describing a person given as the target name ("old woman" · "child" · "police officer") → the target is person, and the phrase moves into an attribute condition (description).
    The meaning stays the same. Without moving, no plan is made (person_description_in_concept) — running open-vocabulary detection with that phrase would produce counts without confirmation, as if the detector had singled people out by it,
    and would also bypass the free-text-about-people switch (off by default). The moved condition is a free-text phrase: if the switch is off, the plan is rejected for a policy reason;
    if on, candidates are narrowed down and wait for confirmation. Gender words (woman etc.) are handled by gender_roles, targets of installed domains (worker) by the domain vocabulary."""
    roles = t.get("roles")
    if not isinstance(roles, list):
        return t, []
    conds = _movable_conds(t)
    if conds is None:
        return t, []
    used = {c.get("condition_id") for c in conds if isinstance(c.get("condition_id"), str)}
    notes, added = [], []
    for r in roles:
        if not isinstance(r, dict) or not isinstance(r.get("concept"), str) or not isinstance(r.get("role_id"), str) or r.get("parent_role_id"):
            continue
        c = r["concept"].strip().lower()
        key = planner.CONCEPT_ALIASES.get(c, c)
        q = planner.open_vocab_query(key)
        if attributes.TARGET_OF_CONCEPT.get(key) or not q or planner.plain_person_name(q) or not attributes.person_noun_in(q):
            continue
        if any(planner.is_example(x) or planner.is_identity(x) or planner.is_selection(x) for x in conds if x.get("role_id") == r["role_id"]):
            continue                                               # roles found via a reference image · reference person · chosen target are not touched (they are found by those, not by name)
        word, r["concept"] = r["concept"], "person"
        cid = _new_cid(f"{r['role_id']}_description", used)
        conds.append({"condition_id": cid, "role_id": r["role_id"], "kind": "attribute", "attribute": "description", "operator": "equals", "value": q})
        added.append(cid)
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.person_phrase_moved", word=str(word), phrase=str(q))),
                                i18n.Msg("interpret.repair.person_phrase_moved", word=str(word), phrase=str(q))))
    if added:
        t["conditions"] = conds
        _add_to_match(t, added, others=len(conds) > len(added))
    return t, notes


def nested_text_roles(t: dict) -> tuple[dict, list, list, list]:
    """Reduces a request where the object bearing text in turn belongs to another target (cow → ear tag → text) to one level — the planner reads only one level (left as is, no plan can be made).
    Reduced only when the top target is used nowhere in conditions · outputs · aggregation · other roles. Returns: (task, repair record, uncaptured parts) —
    the dropped relation is surfaced as an 'uncaptured part' (never reduced silently). The prompt asks for the same thing, but the LLM sometimes does not follow it."""
    roles = t.get("roles")
    if not isinstance(roles, list) or len(roles) < 3 or not all(isinstance(r, dict) and isinstance(r.get("role_id"), str) for r in roles):
        return t, [], [], []
    by = {r["role_id"]: r for r in roles}
    used = {(t.get("output") or {}).get("role_id") if isinstance(t.get("output"), dict) else None,
            (t.get("aggregate") or {}).get("of") if isinstance(t.get("aggregate"), dict) else None,
            *(c.get("role_id") for c in (t.get("conditions") or []) if isinstance(c, dict))}
    notes, left, said = [], [], []
    for r in roles:
        mid = by.get(r.get("parent_role_id")) if planner.is_text_concept(str(r.get("concept") or "")) else None
        top = by.get(mid.get("parent_role_id")) if mid else None
        if not top or top is mid or top is r or top["role_id"] in used or top.get("parent_role_id"):
            continue
        if any(x.get("parent_role_id") == top["role_id"] for x in roles if x is not mid):
            continue
        mid.pop("parent_role_id", None)
        t["roles"] = roles = [x for x in roles if x is not top]
        notes.append(i18n.forms(i18n.ko_text(i18n.Msg("interpret.repair.nested_text", top=str(top.get('concept')), mid=str(mid.get('concept')))),
                                i18n.Msg("interpret.repair.nested_text", top=str(top.get('concept')), mid=str(mid.get('concept')))))
        part = i18n.source_text(i18n.Msg("interpret.unexpressed.nested_text", top=str(top.get('concept')), mid=str(mid.get('concept'))))          # a 'missing part' composed by the server — the source text goes into the list as is, the message separately (so it shows in the request language)
        left.append(part)
        said.append(i18n.Msg("interpret.unexpressed.nested_text", top=str(top.get('concept')), mid=str(mid.get('concept'))))   # same order as left
    return t, notes, left, said


def assemble(answer: dict, task_id: str, text: str, input_rec: dict) -> tuple[dict, list]:
    """The LLM's task part + fields set by the server → (TaskSpec, repair record). Server fields overwrite the LLM's values.
    Request parts dropped during repair are added to answer["unexpressed"] — the caller reads them with unexpressed_parts(answer) and puts them into warnings · quality descriptions."""
    for k in ("backdrop", "unexpressed_declared", "_unexpressed_msgs"):    # fields the server fills — values from the model are discarded (external path without a grammar)
        answer.pop(k, None)
    t = dict(answer.get("task") or {})
    for k in ("spec_version", "task_id", "request", "inputs"):
        t.pop(k, None)
    t, notes = repair(t)
    loose = uncovered_modifiers(t, text)                # checked before target names are moved — once a moved condition (gender · vehicle type · age) exists, it becomes a 'target with conditions' and is skipped
    t, moved = gender_roles(t)
    notes += moved
    t, moved = kind_roles(t)
    notes += moved
    t, moved = age_roles(t)
    notes += moved
    t, moved = person_phrase_roles(t)
    notes += moved
    t, dropped = ungrounded_roles(t, text)
    notes += dropped
    t, moved, left, left_msgs = nested_text_roles(t)
    notes += moved
    said = [str(x) for x in (answer.get("unexpressed") if isinstance(answer.get("unexpressed"), list) else []) if isinstance(x, str)]
    asked_text = _asked(text)
    names = [str(r.get("concept") or "").strip() for r in (t.get("roles") if isinstance(t.get("roles"), list) else []) if isinstance(r, dict)]
    spans = [(s, e) for s, e in backdrop_spans(text) if not any(n and n in asked_text[s:e] for n in names)]      # a part containing the name of a target is not treated as context ('how many cameras?')
    if spans:                                           # the part saying where · when it was taken is not an 'uncaptured part' — remove it from there and write in the assumptions how it was read
        kept = [x for x in said if not _only_inside(x.strip(), asked_text, spans)]      # only words 'only inside' the context spans are removed (if the same word is also outside the context, it stays)
        if len(kept) != len(said):
            said = kept
            answer["unexpressed"] = kept
        raw_a = answer.get("assumptions")                # also assumptions that came as a single string (the old version discarded them here) — objects are discarded as in the old version (Korean bytes)
        notes_ = [a for a in (raw_a if isinstance(raw_a, list) else [raw_a] if isinstance(raw_a, str) and raw_a.strip() else []) if isinstance(a, str)]
        seen = [re.sub(r"\s+", " ", re.sub(r'[\x00-\x1f"“”]', " ", a)) for a in notes_]      # recognized even if the model copied it exactly as written in the request (double spaces · with quotes) — the same cleanup as _clean
        for s, e in spans[:2]:
            b = _clean(asked_text[s:e])
            if b and not any(b in a for a in seen):
                notes_.append(i18n.t("interpret.backdrop_note", phrase=str(b)))      # in the request language (the Korean source text is kept verbatim)
                seen.append(b)                                  # only once even if the same context phrase is in the request twice
        answer["assumptions"] = notes_
        answer["backdrop"] = [asked_text[s:e] for s, e in spans]      # so the omission check does not count 'words only inside the context' as dropped (backdrop_parts)
    answer["unexpressed_declared"] = list(said)        # what the model declared itself (kept apart from what the server found and added — the omission check treats only these as 'declared')
    for w in loose:                                     # modifiers not captured in conditions — surfaced, not silently dropped
        if w in left or any(re.sub(r"\s+", "", w) in re.sub(r"\s+", "", x) for x in said):
            continue                                    # the model already declared that word (or a longer phrase containing it)
        short = [x for x in said if re.sub(r"\s+", "", x) in re.sub(r"\s+", "", w)]
        if short:                                       # the model declared only a fragment ('that is') — replaced with the one that shows what was dropped ('standing in front of the door')
            said = [x for x in said if x not in short]
        left.append(w)
    if left or len(said) != len(answer.get("unexpressed") if isinstance(answer.get("unexpressed"), list) else []):
        answer["unexpressed"] = said + left
    if left_msgs:                                       # messages for the parts the server composed — keyed by position within the answer's unexpressed (not looked up by text: so two parts made equal by cutting long names do not get mixed up)
        answer["_unexpressed_msgs"] = {len(said) + j: i18n.clip(m, 200) for j, m in enumerate(left_msgs)}   # other languages also up to 200 characters, as in unexpressed_parts
    return {"spec_version": contract.SPEC_VERSION["task"], "task_id": task_id, "request": text,
            "inputs": [{"input_id": input_rec["input_id"], "kind": input_rec["kind"]}], **t}, notes


def declared_parts(answer: dict) -> list:
    """Only the parts the model itself declared 'could not put into the spec' (modifiers · narrowing words the server found and added are excluded) — these alone are what the omission check treats as 'already declared words'.
    Passing the server-added phrases too would make the color · vocabulary words in them read as 'declared', turning off the rewrite request · clarification (e.g. 'wearing a red helmet')."""
    xs = answer.get("unexpressed_declared")
    if not isinstance(xs, list):
        return unexpressed_parts(answer)
    return [str(x).strip()[:200] for x in xs if isinstance(x, str) and x.strip()][:8]


def backdrop_parts(answer: dict) -> list:
    """Parts of the request treated as context (which photo · video it is) — left by assemble. Passed to the omission check:
    interpretation, as instructed, does not write the context into 'uncaptured parts', and if the omission check counted target words inside it (the 'bus' of 'how many people in the bus dashcam video?') as dropped,
    the context would trigger a clarification — exactly the clarification context_hint sets out to remove. Examples: tasks/lang/ko/interpret.md"""
    xs = answer.get("backdrop") if isinstance(answer, dict) else None
    return [x for x in xs if isinstance(x, str) and x.strip()][:3] if isinstance(xs, list) else []


def _only_in(w: str, req: str, parts) -> bool:
    """Word w appears in the request only inside parts (the context parts) — not if it appears once more outside the context ('the person next to the bus in the bus dashcam video'; examples: tasks/lang/ko/interpret.md)"""
    w, low = str(w).lower(), req.lower()
    return bool(parts) and bool(w) and 0 < low.count(w) <= sum(str(p).lower().count(w) for p in parts)


def unexpressed_parts(answer: dict) -> list:
    """Request parts the LLM wrote down as 'could not put into the spec' — strings only, short, up to eight"""
    xs = answer.get("unexpressed")
    return [str(x).strip()[:200] for x in (xs if isinstance(xs, list) else []) if isinstance(x, str) and x.strip()][:8]


def unexpressed_part_msgs(answer: dict) -> list:
    """In the same order · length as unexpressed_parts(answer) — the message (Msg) for a part the server composed, otherwise None. Paired by the positions assemble left (same filtering · same eight)."""
    xs = answer.get("unexpressed") if isinstance(answer, dict) else None
    pool = answer.get("_unexpressed_msgs") if isinstance(answer, dict) and isinstance(answer.get("_unexpressed_msgs"), dict) else {}
    return [pool.get(i) for i, x in enumerate(xs if isinstance(xs, list) else []) if isinstance(x, str) and x.strip()][:8]


def unexpressed_warnings(parts: list, msgs: list | None = None) -> list:
    """A warning per uncaptured part — a part that has a message in msgs (the message list in the same order as parts, unexpressed_part_msgs) is shown in that language for other languages (Korean keeps the source text as is)"""
    ms = list(msgs) if isinstance(msgs, list) else []
    ms += [None] * (len(parts) - len(ms))
    ko = lambda x, m: m.text(i18n.KO) if isinstance(m, i18n.Msg) and i18n.DEFAULT != i18n.KO else str(x)   # noqa: E731 — a part the server composed (m) is in the server's language: its Korean is m's
    return [planner.issue("request_part_not_expressed", i18n.Msg("issue.part_not_expressed", part=str(ko(x, m))).text(i18n.KO), "/request",   # the message is the user sentence's Korean; these go out only as warnings, not to the fix-up loop
                          i18n.Msg("issue.part_not_expressed", part=i18n.forms(ko(x, m), m) if isinstance(m, i18n.Msg) else str(x))) for x, m in zip(parts, ms)]


def unexpressed_hints(task: dict, parts: list, msgs: list | None = None) -> list:
    """In the same order · length as the uncaptured parts (parts) — None or a hint per slot. If a part contains a text condition value of the task verbatim (ignoring spaces · case),
    it may have been captured by that condition (the 'containing 7' of 'the car whose plate contains 7' ↔ plate contains '7'). This is picked by word shape, so it can be wrong
    ('containing 17' ↔ '7') — warnings · verdicts · conditions are not changed; the hint carries the condition's id · target · operator · value so the user can compare (examples: tasks/lang/ko/interpret.md).
    Only conditions reached from the root of the verdict expression through 'and' alone are considered — conditions under not · or · at-least-N may be the opposite of the request or optional.
    If two or more conditions match, or the part was composed by the server (a slot with a message in msgs), nothing is picked (None). The task fingerprint (task_sha256) is attached by the caller after storing."""
    pos = planner.positive_condition_ids(task.get("match"))
    conds = [c for c in (task.get("conditions") if isinstance(task.get("conditions"), list) else [])
             if isinstance(c, dict) and c.get("kind") == "text" and c.get("condition_id") in pos]
    concept = {r.get("role_id"): r.get("concept") for r in (task.get("roles") if isinstance(task.get("roles"), list) else []) if isinstance(r, dict)}
    squash = lambda s: re.sub(r"\s+", "", str(s)).casefold()      # noqa: E731
    ms = list(msgs) if isinstance(msgs, list) else []
    out = []
    for i, x in enumerate(parts if isinstance(parts, list) else []):
        hit = [c for c in conds if isinstance(c.get("value"), str) and squash(c["value"]) and isinstance(x, str) and squash(c["value"]) in squash(x)
               and isinstance(c.get("condition_id"), str) and isinstance(c.get("operator"), str) and isinstance(concept.get(c.get("role_id")), str)]
        if len(hit) != 1 or (i < len(ms) and ms[i] is not None):
            out.append(None)
            continue
        c = hit[0]
        out.append({"kind": planner.HINT_KIND, "condition_id": c["condition_id"], "role_id": c["role_id"], "concept": concept[c["role_id"]],
                    "operator": c["operator"], "value": c["value"]})
    return out


def check(task: dict, input_lookup) -> list:
    """Contract format + semantic check + request grounding check → error list (empty means pass)"""
    try:
        contract.validate("task", task)
    except contract.ContractError as e:
        return [{"kind": "schema", **x} for x in e.errors]
    return [{"kind": "semantic", **x} for x in planner.task_issues(task, input_lookup) + grounding_issues(task)]


SPECIFIC_CONCEPT_WORDS = {w: c for w, c in planner.CONCEPT_ALIASES.items() if len(w) >= 2 and c not in ("person", "vehicle") and not w.isascii()}
CONSTRAINT_WORDS = {key: tuple(_words("constraint_words", key, langs=("ko", "en"))) for key in _KO["constraint_words"]}   # constraint → words asking for it (the Korean and the English part, in that order)
_PLATE_CONCEPT_WORDS = dict(_KO["_plate_concept_words"])          # the Korean word for license plate → plate: checked by coverage_gaps together with SPECIFIC_CONCEPT_WORDS
# The messages of the omission checks below (coverage_gaps · value_gaps · grounding_issues) stay Korean in code: they are the repair feedback the LLM reads
# (prompt texts are changed only after measuring), and gap_words reads the request's word back from them (_GAP_WORD).


def _canon(concept: str) -> str:
    c = str(concept or "").strip().lower()
    return "plate" if c in planner.PLATE_CONCEPTS else planner.CONCEPT_ALIASES.get(c, c)


def coverage_gaps(task: dict, declared=(), backdrop=()) -> list:
    """Soft omission check (LLM interpretations only) — if a concrete target word in the request (bicycle · motorcycle · bus · truck · passenger car · license plate) is missing from the roles,
    or a constraint word like 'commercial' is present without a constraint, it counts as an omission. Ask back once; if it still remains, accept it but report it in interpretation.warnings
    (a word check is a wide net, so it does not block). Measured: Qwen3-14B widened 'bicycles or motorcycles' to 'vehicles' when counting.
    Words common inside other words, like the single-syllable Korean word for car (inside 'parking lot' · 'lane'), are not checked.
    declared = request parts the LLM declared 'could not put into the spec' — words in them were not silently dropped, so they do not count as omissions.
    backdrop = request parts treated as context (backdrop_parts) — words only inside them are not targets. Examples: tasks/lang/ko/interpret.md"""
    req = str(task.get("request") or "")
    low = req.lower()
    names = [str(r.get("concept") or "").strip().lower() for r in task.get("roles") or []]
    have = {_canon(n) for n in names}
    vals = _condition_values(task)                                # a word captured as a condition value ('wearing a backpack' → bag backpack) is not dropped even though it is not a target
    subsumed = _value_words(task)                                 # other words for the label a condition value points to (with a pickup truck condition, the Korean word for truck is captured too)
    phrases = _phrase_texts(task)                                 # words captured by free-text phrases (excluding in-vocabulary values and target prefixes of attribute names)
    out = []
    words = dict(SPECIFIC_CONCEPT_WORDS, **_PLATE_CONCEPT_WORDS)
    for w, c in words.items():
        inside = any(re.search(rf"(?<![a-z]){re.escape(c)}(?![a-z])", n) for n in names)     # the target is inside a role name (school bus ⊇ bus)
        inside = inside or any(re.search(rf"(?<![a-z]){re.escape(nm)}(?![a-z])", str(x)) for x in phrases for nm in (c, *_PHRASE_NAMES.get(c, ())))   # it is inside a condition's phrase ('riding a bicycle' ⊇ bicycle)
        if w in req and c not in have and not inside and w not in vals and c not in vals and w not in subsumed and c not in subsumed \
                and not any(w in part for part in declared) and not _only_in(w, req, backdrop):
            out.append(planner.issue("concept_not_covered", f"{KO['coverage_gaps.1']}{w}{KO['coverage_gaps.2']}",
                                     "/roles", i18n.Msg("issue.concept_not_covered", word=str(w))))
    cons = task.get("constraints") or {}
    for key, kws in CONSTRAINT_WORDS.items():
        hit = next((k for k in kws if k in low), None)
        if hit and cons.get(key) is not True:
            out.append(planner.issue("constraint_not_covered", f"{KO['coverage_gaps.3']}{hit}{KO['coverage_gaps.4']}{key}{KO['coverage_gaps.5']}", "/constraints",
                                     i18n.Msg("issue.constraint_not_covered", word=str(hit), key=str(key))))
    return out


GENERIC_ROLES = {"person", "people", "vehicle", "vehicles", "car", "animal", "plate", "text"} | planner.ANY_CONCEPTS


def blocking_gaps(task: dict, gaps: list) -> list:
    """Omissions to 'stop and ask' about — missing attribute values · colors · constraints, and a concrete target turned into a broad category (all roles are broad words like person · vehicle · any object).
    Other missing target words are only reported: words are searched as substrings, so answers that correctly translated a compound get caught too (the Korean words for
    wristwatch and paper airplane contain the words for clock and airplane; written as wristwatch · paper airplane, the shorter words look dropped). Blocking those as well would mark correct plans as 'could not capture that word'. Examples: tasks/lang/ko/interpret.md"""
    broad = all(_canon(r.get("concept")) in GENERIC_ROLES or str(r.get("concept") or "").strip().lower() in GENERIC_ROLES for r in task.get("roles") or [])
    return [g for g in gaps if g.get("code") != "concept_not_covered" or broad]


def _value_words(task: dict) -> set:
    """All words of the label an attribute condition's value points to, plus words of other labels contained in those words — a 'pickup truck' condition captures both the Korean words for pickup and for truck"""
    out = set()
    for v in _condition_values(task):
        for table in attributes.VALUES.values():
            if v not in table or v in _BOOL_VALUES:                 # true · false values resolve in every table — they do not count as capturing glasses · taxi
                continue
            syn = {k for k, lb in table.items() if lb == table[v] and len(k) >= 2}
            out |= syn
            for k, lb in table.items():                             # words of another label contained in this label's words (pickup truck ⊇ truck) → all words of that label
                if len(k) >= 3 and any(k in x and k != x for x in syn):
                    out |= {k2 for k2, lb2 in table.items() if lb2 == lb}
    return out


def _phrase_texts(task: dict) -> set:
    """Words captured by conditions as phrases — values of free-text conditions ('riding a bicycle') and, when the value is true · false, attribute names that start with an action · preposition ('riding a bicycle' = true).
    Casting wide hides omissions the check would otherwise catch. So these are excluded —
    ① vocabulary words inside values (police car · fire truck in 'a police car' · 'red fire truck': the car · truck inside them do not capture another target. The vocabulary side is handled by _value_words)
    ② attributes where the target word is merely a name ('car.color' · 'is_bus' · 'bus.present' — attribute names, not phrases)."""
    known = sorted({k for t in attributes.VALUES.values() for k in t if k.isascii() and " " in k}, key=len, reverse=True)   # only multi-word vocabulary values (police car · fire truck)
    out = set()
    for c in task.get("conditions") or []:
        if not isinstance(c, dict) or c.get("kind") != "attribute":
            continue
        v = c.get("value")
        val = attributes._norm(v)
        if isinstance(v, bool) or val in _BOOL_VALUES or val in _NONE_VALUES:
            words = [w for w in re.split(r"[._\s]+", attributes._norm(c.get("attribute"))) if w]
            if len(words) >= 2 and (words[0] in attributes._FREE_VERBS or words[0] in ("with", "without", "on", "in", "at", "near")):
                out.add(" ".join(words))                           # riding a bicycle = true · with an umbrella = true
        elif val and " " in val:                                   # what is left of a multi-word value after removing vocabulary words
            rest = val
            for k in known:
                rest = re.sub(rf"(?<![a-z]){re.escape(k)}(?![a-z])", " ", rest)
            if re.search(r"[a-z]{3,}", rest):
                out.add(re.sub(r"\s+", " ", rest).strip())
    return out


# words also looked for when searching phrases by a target's English name — with only the internal names (motorbike · tvmonitor), a phrase in natural English ('riding a motorcycle') would count as an omission
_PHRASE_NAMES = {"motorbike": ("motorcycle",), "tvmonitor": ("tv", "television"), "sofa": ("couch",), "aeroplane": ("airplane", "plane"),
                 "pottedplant": ("potted plant",), "diningtable": ("dining table",), "cell phone": ("phone", "smartphone", "mobile phone")}


def _condition_values(task: dict) -> set:
    """Values of attribute conditions (lowercase) — used to check whether a word was captured in a condition"""
    return {attributes._norm(c.get("value")) for c in task.get("conditions") or [] if isinstance(c, dict) and c.get("kind") == "attribute" and c.get("value") is not None}


# skipped by the value-word check: meaningless values (none · yes · no) and short words common inside other words that cause false hits (Korean syllables found inside the words for cleaning · capture · band;
# examples: tasks/lang/ko/interpret.md). The Korean and the English part of both sets are in tasks/lang/<language>/interpret.json
_NONE_VALUES = set(_words("_none_values", langs=("ko", "en")))
_BOOL_VALUES = {"true", "yes", "false", "no"}
_SKIP_VALUE_WORDS = _NONE_VALUES | set(_words("_skip_value_words", langs=("ko", "en")))
_GROUP_ATTR = {"headwear_style": "headwear", "headwear": "headwear", "outerwear": "outerwear", "outerwear_material": "outerwear", "eyewear": "eyewear",
               "bag": "bag", "gender": "gender", "body_type": "body_type", "taxi": "taxi", "emergency": "emergency"}


_GROUP_FIELD = {"headwear_style": "headwear.type", "headwear": "headwear.type", "outerwear": "outerwear.type", "outerwear_material": "outerwear.material"}   # group → attribute name to use in conditions (others use the group name as is)
_GENERIC_LABELS = {"headwear": "a hat or cap", "outerwear": "a jacket or coat"}   # broad words (hat · jacket) count as captured if there is another condition on that garment (color · material · type)


def _find_words(words, req: str, low: str) -> list:
    """Words present in the request — longer words are searched first and found spans are masked (the word for silver inside the word for black and the word for vest inside 'hi-vis vest' are not counted separately).
    English is matched at word boundaries, everything else as substrings. Examples: tasks/lang/ko/interpret.md"""
    found, text, ltext = [], req, low
    for w in sorted(set(words), key=lambda w: (-len(w), w)):
        if w.isascii():
            m = re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", ltext)
            span = m.span() if m else None
        else:
            i = text.find(w)
            span = (i, i + len(w)) if i >= 0 else None
        if span:
            found.append(w)
            text = text[:span[0]] + " " * (span[1] - span[0]) + text[span[1]:]
            ltext = ltext[:span[0]] + " " * (span[1] - span[0]) + ltext[span[1]:]
    return found


def value_gaps(task: dict, declared=(), backdrop=()) -> list:
    """Value-word check (LLM interpretations only) — if the request has a word from the attribute vocabulary (beanie · leather · glasses · backpack · helmet …) or a color word that went into no condition, it is an omission.
    Measured: on 'a person wearing a red beanie and a black leather jacket', Qwen3-14B dropped the type (beanie) and wrote only the color.
    Counted as captured when: a condition has a value that resolves to the same label of the same group · that group was asked as 'none' ('not wearing a hat') · a word with the same meaning is a condition's attribute name
    (helmet · vest of another domain) · it is a broad word (hat · jacket) and there is another condition on that garment · the word is a target name ('how many buses') · the LLM declared it 'could not put into the spec' (declared).
    Which garment a color is attached to is not checked (only whether the word is present). Words not in the word tables (rain boots etc.) are not seen by this check. Examples: tasks/lang/ko/interpret.md"""
    req = str(task.get("request") or "")
    low = req.lower()
    conds = [c for c in task.get("conditions") or [] if isinstance(c, dict) and c.get("kind") == "attribute" and c.get("value") is not None]
    vals = {attributes._norm(c["value"]) for c in conds}
    attrs = [attributes._norm(c.get("attribute")) for c in conds]
    roles = {str(r.get("concept") or "").strip().lower() for r in task.get("roles") or []} | {_canon(r.get("concept")) for r in task.get("roles") or []}
    said = lambda w: any(w in part for part in declared) or _only_in(w, req, backdrop)          # noqa: E731 — words only inside the context are not conditions
    out = []
    subsumed = _value_words(task)
    table_words = {w for t in attributes.VALUES.values() for w in t if w not in _SKIP_VALUE_WORDS and len(w) >= 2}
    in_req = set(_find_words(table_words, req, low))
    done = set()
    for group, table in attributes.VALUES.items():
        attr = _GROUP_ATTR.get(group, group)
        mine = lambda a: a == attr or a == group or a.startswith(attr + ".") or a.endswith("." + attr)   # noqa: E731  is this an attribute name pointing to this group
        # labels a condition value points to in this group. Values like true · false resolve only when the attribute name is this group — helmet = true must not count as capturing glasses · taxi
        have = {table[attributes._norm(c["value"])] for a, c in zip(attrs, conds)
                if attributes._norm(c["value"]) in table and (attributes._norm(c["value"]) not in _BOOL_VALUES or mine(a))}
        none = {table[w] for w in _NONE_VALUES if w in table}
        asked_none = any(attr in a and table.get(attributes._norm(c["value"])) in none for a, c in zip(attrs, conds))
        for word, label in table.items():
            if word not in in_req or (group, label) in done:
                continue
            syn = {k for k, lb in table.items() if lb == label and len(k) >= 2 and k not in _BOOL_VALUES}     # other words for the same label (the Korean word for police car = police car)
            named = bool(syn & roles) or planner.CONCEPT_ALIASES.get(word) in roles or any(k in r for r in roles for k in syn if len(k) >= 3)
            by_attr = any(k in a for a in attrs for k in syn if k.isascii() and len(k) >= 3)                    # the attribute name is that word (helmet: true)
            generic = _GENERIC_LABELS.get(attr) == label and any(a.startswith(attr) or f".{attr}" in a for a in attrs)
            in_value = any(k in v for v in vals for k in syn if len(k) >= 3)                                    # the word is inside a value phrase (straw hat, delivery bag)
            if label in have or asked_none or named or by_attr or generic or in_value or said(word) or word in subsumed:
                continue
            done.add((group, label))
            en = next((k for k in table if table[k] == label and k.isascii()), word)      # the English value pointing to that label (the first in the table)
            out.append(planner.issue("condition_not_covered", f'''{KO['value_gaps.1']}{word}{KO['value_gaps.2']}{_GROUP_FIELD.get(group, group)}", "value": "{en}{KO['value_gaps.3']}''',
                                     "/conditions", i18n.Msg("issue.condition_not_covered", word=str(word))))
    names = sorted(set(attributes.COLOR.values()))
    colors = {attributes._color(v) for v in vals} | {c for c in names if any(re.search(rf"(?<![a-z]){c}(?![a-z])", x) for x in (*vals, *roles))}
    for word in _find_words([*attributes.COLOR, *names], req, low):                                              # Korean color words + English color names
        color = attributes.COLOR.get(word, word)
        if len(word) < 2 or color in colors or said(word) or ("color", color) in done:
            continue
        done.add(("color", color))
        out.append(planner.issue("condition_not_covered", f"{KO['value_gaps.4']}{word}{KO['value_gaps.5']}{color}{KO['value_gaps.6']}", "/conditions",
                                 i18n.Msg("issue.color_not_covered", word=str(word), color=str(color))))
    return out


_GAP_WORD = _KO["_gap_word"]               # regex: the request's word quoted at the start of the omission messages above ("the request's '<word>' …")


def gap_words(gaps: list) -> list:
    """Only the request's words from the omission check results — used in the clarifying sentence and the 'uncaptured parts' list"""
    out = []
    for g in gaps:
        m = re.match(_GAP_WORD, str(g.get("message") or ""))
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def _norm(t) -> str:
    """The same rule as the run's text comparison (planner.norm_text) — strip spaces · symbols and uppercase (a plate number written with and without a space compares equal; examples: tasks/lang/ko/interpret.md)"""
    return planner.norm_text(t)


def grounding_issues(task: dict) -> list:
    """Only for tasks made by the LLM: a text condition value must appear verbatim in the request sentence (compared with the same normalization as the run's text comparison).
    Meaning changes such as a small model dropping the Hangul letter of a plate number (two digits · a Hangul letter · four digits → six digits; examples: tasks/lang/ko/interpret.md) are fixed through retry feedback (measured with the local model).
    Not applied to task specs submitted directly (API · MCP), since the request sentence may be just a description."""
    req = _norm(task.get("request"))
    return [planner.issue("text_value_not_in_request",
                          f"{KO['grounding_issues.1']}{c['value']}{KO['grounding_issues.2']}",
                          f"/conditions/{i}/value", i18n.Msg("issue.text_value_not_in_request", value=str(c['value'])))
            for i, c in enumerate(task.get("conditions") or [])
            if c.get("kind") == "text" and isinstance(c.get("value"), str) and _norm(c["value"]) and _norm(c["value"]) not in req]


def response_schema() -> dict:
    """JSON Schema of the LLM response envelope — for the local llama-server's generation grammar (constrains the format only; the server runs the contract · semantic checks separately).
    Starting from the original TaskSpec (contracts/v0/task.schema.json), the server-filled fields are removed and what a grammar cannot express (if/then · patterns · URN references) is
    loosened — so passing this Schema does not mean passing the contract."""
    import copy
    raw = copy.deepcopy(contract._load()[0]["task"])
    ident = {"type": "string", "minLength": 1, "maxLength": 64}

    def fix(x):
        if isinstance(x, dict):
            if "$ref" in x and x["$ref"].startswith("urn:"):
                name = x["$ref"].rsplit("/", 1)[-1]
                return dict(ident) if name == "id" else ({"type": "object", "properties": {"input_id": ident,
                                                          "kind": {"enum": ["image", "video", "camera", "screen"]}}, "required": ["input_id", "kind"]}
                                                         if name == "input_ref" else {"type": "string"})
            return {k: fix(v) for k, v in x.items() if k not in ("pattern", "allOf", "$id", "$schema", "title", "if", "then", "else")}
        if isinstance(x, list):
            return [fix(v) for v in x]
        return x
    t = fix(raw)
    for k in ("spec_version", "task_id", "request", "inputs"):
        t["properties"].pop(k, None)
    # match · aggregate are always required in the grammar — the original's 'match required when there are conditions, aggregate required for count' (if/then) cannot be expressed as a grammar.
    # the repair step removes match when there are no conditions and aggregate when it is not count (recorded in repairs)
    t["required"] = [k for k in t["required"] if k not in ("spec_version", "task_id", "request", "inputs")] + ["match", "aggregate"]
    defs = t.pop("$defs", {})
    return {"$defs": defs, "oneOf": [
        {"type": "object", "properties": {"kind": {"const": "task"}, "task": t, "summary": {"type": "string"},
                                          "assumptions": {"type": "array", "items": {"type": "string"}},
                                          "unexpressed": {"type": "array", "items": {"type": "string"}}},
         "required": ["kind", "task", "summary", "assumptions", "unexpressed"], "additionalProperties": False},
        {"type": "object", "properties": {"kind": {"const": "clarify"}, "reason": {"enum": ["ambiguous", "inexpressible"]}, "question": {"type": "string"},
                                          "options": {"type": "array", "items": {"type": "string"}}},
         "required": ["kind", "reason", "question", "options"], "additionalProperties": False}]}

