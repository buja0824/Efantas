"""
Query compiler — natural-language request → LLM → query spec JSON → (make_query) embedding npz

The architecture's "LLM compiles the user request into a CV query" stage. Orchestrator (PC) side.
  1. Send the user's sentence to the LLM (external API first, local fallback) to generate the spec JSON
  2. Attributes that cannot be judged (height·age·name etc.) are split off as reference_only and the user is told
  3. Spec validation (region/label/target) — on failure, feed the errors back and regenerate (up to N times)
  4. make_query.build() builds the CLIP text embedding npz → the output to deploy to the edge

Usage:
  python compile_query.py 'a man with yellow hair in a red top, about 180 tall' --out query_req1   # (requests in Korean work the same way)
  python compile_query.py "..." --dry-run          # spec JSON only (embedding skipped)
  python compile_query.py "..." --local-only       # force the local sLLM
"""
import argparse
import json
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "jetson_active"))
from config import CHAT_LLM_TIMEOUT  # noqa: E402
from safety_chat import KIND_LOCAL, LABEL_LOCAL, LOCAL_BACKEND, _is_reasoning_model, backend_kind, select_backend  # noqa: E402
from tasks import i18n, langdata  # noqa: E402

DEFAULT_MODEL = "openai/clip-vit-base-patch32"   # fallback when there is no manifest


def active_model() -> str:
    """Text embedding model = the image encoder deployed to the edge (registry/deployments/<device>.json is the single source)"""
    try:
        from model_registry import active_matcher_model
        return active_matcher_model() or DEFAULT_MODEL
    except Exception:
        return DEFAULT_MODEL
MAX_RETRY = 2


class LlmUnreachable(SystemExit):
    """Could not connect to the LLM — on the command line it ends with that message (SystemExit), and the server also reports a stable code (reason_code) (so the app does not match sentences)."""
    reason_code = "llm_unreachable"

# vocabulary the edge matcher can judge — the LLM picks labels only from within it (prevents hallucination)
# split by target type (target_type): person (people, 3-region crops) / vehicle (vehicles, full-body crops). The runner picks trigger classes
# by the manifest's detector.targets[target_type] — the point where domains grow without changing core code.
VOCAB_PERSON = {
    # min_prob: per-group confidence floor (otherwise the spec's match_rule.min_prob=0.45). Colors have many labels, so borderline false positives are frequent —
    # CUHK 457-image sweep: top color 0.45→0.55 gives precision 0.71→0.76, recall 0.53→0.47. The real-footage false positive (red 0.49) is filtered out here.
    "top_color":   {"region": "upper", "template": "a photo of a person wearing a {} top", "min_prob": 0.55,
                    "labels": ["red", "green", "blue", "yellow", "black", "white", "orange", "gray", "pink", "purple", "brown"]},
    "bottom_color": {"region": "full", "template": "a photo of a person wearing {} pants", "min_prob": 0.55,
                    "labels": ["black", "blue", "white", "gray", "brown", "beige", "red", "green"]},
    "hair":        {"region": "head", "template": "a photo of a person with {} hair",
                    "labels": ["black", "brown", "blond", "gray", "red", "white"]},
    "gender":      {"region": "full", "template": "a photo of a {}",
                    "labels": ["man", "woman"]},
    "headwear":    {"region": "head", "template": "a photo of a person with {}",
                    "labels": ["a hat or cap", "a helmet", "no hat, bare head"]},
    "headwear_color": {"region": "head", "template": "a photo of a person wearing a {} hat",      # real footage: the request's "white hat" was dropped to reference-only
                    "labels": ["white", "black", "red", "blue", "yellow", "green", "gray", "brown", "pink"]},
    # PA-100K 1000 images: "a photo of a person {}" 76.8% → "a surveillance photo of a pedestrian {}" 82.3% (fewer glasses over-detections)
    "eyewear":     {"region": "head", "template": "a surveillance photo of a pedestrian {}",
                    "labels": ["wearing glasses", "not wearing glasses"]},
    "bag":         {"region": "full", "template": "a photo of a person {}",
                    "labels": ["carrying a backpack", "carrying a handbag", "carrying nothing"]},
    "outerwear":   {"region": "upper", "template": "a photo of a person wearing {}",
                    "labels": ["a jacket or coat", "a t-shirt", "a shirt", "a dress", "a hi-vis vest"]},
}
VOCAB_VEHICLE = {
    "color":       {"region": "full", "template": "a photo of a {} car",
                    "labels": ["white", "black", "silver", "gray", "red", "blue", "yellow", "green", "brown", "orange"]},
    "body_type":   {"region": "full", "template": "a photo of a {}",
                    "labels": ["SUV", "sedan", "hatchback", "van", "pickup truck", "truck", "bus", "motorcycle"]},
    "taxi":        {"region": "full", "template": "a photo of {}",
                    "labels": ["a taxi", "a regular car"]},
    "emergency":   {"region": "full", "template": "a photo of {}",
                    "labels": ["a police car", "an ambulance", "a fire truck", "a regular car"]},
}
VOCABS = {"person": VOCAB_PERSON, "vehicle": VOCAB_VEHICLE}
VOCAB = VOCAB_PERSON   # backward compatibility (tests·external references) — pinned to the default domain (city roads) values


def system_prompt(dom=None) -> str:
    """System prompt with the domain's vocabulary injected. For the default domain it is **identical character for character** to the existing string
    (because the first domain file copied the current vocabulary as-is — the self-check confirms this)."""
    d = _domain(dom); voc = vocabs_of(d)
    if list(voc) == ["person", "vehicle"] and voc["person"] == VOCAB_PERSON and voc["vehicle"] == VOCAB_VEHICLE:
        return SYSTEM_PROMPT                                   # city roads: the existing prompt as-is
    objs = [t for t in voc if target_kind(d, t) == "object"]
    lines = "\n".join(f"{t}: " + (json.dumps({k: v["labels"] for k, v in g.items()}, ensure_ascii=False) if t not in objs
                                    else "(object target — no attributes. Detection alone makes it the target. groups must be [] and match_rule.min_groups 0)")
                       for t, g in voc.items())
    rels = ", ".join(sorted((d.get("relations") or {}))) or "none"
    names = {t: ((d.get("targets") or {}).get(t) or {}).get("display_name", {}) for t in voc}
    return (SYSTEM_PROMPT.split("person: ")[0]
            + lines
            + f"\n\nThe target type (target_type) is one of {' or '.join(voc)}; when two are tied by a relation, use compound. "
            + "Target names (Korean): " + ", ".join(f"{t}={ (names[t] or {}).get('ko', t)}" for t in voc) + "."
            + ("\nTarget aliases (when these words appear, it is that target): " + "; ".join(
                f"{t}: {', '.join(((d.get('targets') or {}).get(t) or {}).get('aliases') or [])}" for t in voc
                if ((d.get('targets') or {}).get(t) or {}).get('aliases')) if any(((d.get('targets') or {}).get(t) or {}).get('aliases') for t in voc) else "")
            + ("\nFor a request that looks for an object target (" + ", ".join(objs) + "), target_type is that name and groups is []. The attribute choice of rules 1–4 does not apply." if objs else "")
            + f"\nPossible relations: {rels}"
            + SYSTEM_PROMPT.split("vehicle: ", 1)[-1].split("\n", 1)[-1] if "vehicle: " in SYSTEM_PROMPT else "")


def _domain(dom=None) -> dict:
    """Domain context. With None, the default domain is read, and if that fails it falls back to this file's global vocabulary.
    **Globals are not changed** — the domain flows as an argument (so concurrent compiles do not contaminate each other)."""
    if isinstance(dom, dict):
        return dom
    try:
        import domains
        return domains.load(dom or domains.DEFAULT_DOMAIN)
    except Exception as e:                                     # noqa: BLE001
        if dom:                                                # an explicitly chosen domain is not silently replaced
            raise
        print(i18n.t("compile_query._domain.builtin_fallback", etype=str(type(e).__name__), error=str(e)), file=sys.stderr)
        return {"domain": "builtin", "version": "0",
                "targets": {t: {"groups": v, "regions": {"full": 1.0, "upper": 0.55, "head": 0.35},
                                "detector_classes": []} for t, v in VOCABS.items()},
                "relations": {r: {} for r in RELATIONS}, "aux_groups": {}}


def vocabs_of(dom) -> dict:
    return {t: dict((v.get("groups") or {})) for t, v in ((dom or {}).get("targets") or {}).items()}

TEXTS = langdata.load("ko" if i18n.DEFAULT == i18n.KO else "en", "compile_query")["texts"]   # in the server's language: the Korean byte for byte, the English measured (tasks/lang/en/compile_query.json)
# The prompt's rules after the vocabularies, with their Korean examples, are Korean language data (tasks/lang/ko/compile_query.json, texts["system prompt: rules"]):
# kept verbatim, since LLM-facing wording changes only when measured.
SYSTEM_PROMPT = """You are the query compiler of a CCTV person-search system. You turn the user's natural-language description of someone's appearance
into a JSON spec that the edge camera's zero-shot attribute matcher can run.

The target type (target_type) is person or vehicle — decided by what the request is looking for.
Attribute groups that can be judged per target type, with their allowed labels (always choose only from that type's vocabulary):
person: """ + json.dumps({k: v["labels"] for k, v in VOCAB_PERSON.items()}, ensure_ascii=False) + """
vehicle: """ + json.dumps({k: v["labels"] for k, v in VOCAB_VEHICLE.items()}, ensure_ascii=False) + TEXTS["system prompt: rules"]

RELATIONS = ("inside", "near", "enter", "exit")
REPORT_PRIORITY_KEYS = ("state_margin", "recent_match", "size", "track_age", "object_class_order", "proximity")   # same list as jetson_active/relations.py
REPORT_POLICY_DEFAULT = {"priority": ["state_margin", "recent_match", "size", "track_age"], "object_class_order": []}


def _report_policy(spec: dict) -> dict:
    """Cleans up the report_policy the LLM gave — unknown keys are dropped, and if missing or broken, the default policy (when the domain changes, the LLM writes it again)"""
    rp = spec.get("report_policy") if isinstance(spec.get("report_policy"), dict) else {}
    pri = [k for k in (rp.get("priority") or []) if isinstance(k, str) and k in REPORT_PRIORITY_KEYS]
    order = [c for c in (rp.get("object_class_order") or []) if isinstance(c, str)][:8]
    return {"priority": pri or list(REPORT_POLICY_DEFAULT["priority"]), "object_class_order": order}

EDGE_DEFAULT = {"scene": TEXTS["edge default scene"], "report_style": ""}
EDGE_MAX = {"scene": 80, "report_style": 240}
# The default scene the device recognises. The device's texts stay Korean (deploy/jetson_active) and it treats only its Korean default sentence as
# "no site named"; any other scene goes into its alert input as a place. A server in another language writes its own default (EDGE_DEFAULT), so the
# query file sent to the device carries the device's sentence instead. A Korean server: the same sentence, unchanged.
DEVICE_SCENE = langdata.load("ko", "compile_query")["texts"]["edge default scene"]
SHIPPED_SCENES = frozenset(langdata.load(lang, "compile_query")["texts"]["edge default scene"] for lang in ("ko", "en"))   # a spec compiled
# while the server spoke another language keeps that language's default (a reinstall with --language, a migration)


def device_edge(edge):
    """The edge block as the device reads it (make_query.build's meta, the edge endpoint): a shipped default scene becomes the device's default
    sentence; anything else as it is. The spec the app shows keeps the server's own."""
    if isinstance(edge, dict) and edge.get("scene") in SHIPPED_SCENES and edge.get("scene") != DEVICE_SCENE:
        return {**edge, "scene": DEVICE_SCENE}
    return edge


def server_edge(edge):
    """The inverse, for a spec read back from the device's query file (attach_aux writes the query JSON from it, and the server restores the
    search from that JSON): the device's default sentence becomes the server's default scene. A Korean server: as it is."""
    if isinstance(edge, dict) and edge.get("scene") == DEVICE_SCENE and EDGE_DEFAULT["scene"] != DEVICE_SCENE:
        return {**edge, "scene": EDGE_DEFAULT["scene"]}
    return edge


def _edge_block(spec: dict) -> dict:
    """Cleans up the edge block the LLM gave — even if missing or broken (small local models), proceeds with neutral defaults"""
    e = spec.get("edge") if isinstance(spec.get("edge"), dict) else {}
    out = {}
    for k, default in EDGE_DEFAULT.items():
        v = e.get(k)
        v = v.strip() if isinstance(v, str) else default
        out[k] = (v or default)[:EDGE_MAX[k]]
    return out


# generation options **actually applied** to compile calls — the run manifest records these values as-is. The numbers are not kept anywhere else
GEN_OPTS = {"temperature": 0.2, "max_tokens": 600, "reasoning_max_completion_tokens": 2000, "response_format": "json_object"}


def _call(backend, messages: list, temperature: float | None = GEN_OPTS["temperature"], purpose: str = "query_compile") -> str:
    """One LLM call. Records the result (success·kind of failure) in llm_status — the basis for the app guiding 'what needs fixing'."""
    import llm_router
    import llm_status
    rb = llm_router.route(backend, purpose)                    # so the status record keeps the model actually called (per-purpose assignment)
    try:
        out = _call_raw(backend, messages, temperature, purpose)
    except Exception as e:                                     # noqa: BLE001  record it and re-raise as-is
        llm_status.record(purpose, rb, False, e)
        raise
    llm_status.record(purpose, rb, True)
    return out


def _call_raw(backend, messages: list, temperature: float | None = GEN_OPTS["temperature"], purpose: str = "query_compile") -> str:
    import llm_router
    model = llm_router.route(backend, purpose)[3]
    body = {"messages": messages, "response_format": {"type": "json_object"}}
    if _is_reasoning_model(model):
        body["max_completion_tokens"] = GEN_OPTS["reasoning_max_completion_tokens"]
    else:
        body["max_tokens"] = GEN_OPTS["max_tokens"]
        if temperature is not None:
            body["temperature"] = temperature
    # post_chat records the failure reason — "HTTPError" alone cannot tell insufficient balance (429) from context overflow (400)
    r, _ = llm_router.post_chat(backend, body, purpose, CHAT_LLM_TIMEOUT)
    return llm_router.json_text(r.json()["choices"][0]["message"]["content"])


def validate(spec: dict, dom=None) -> list[str]:
    """The list of spec errors (empty when valid)"""
    dom = _domain(dom); VOC = vocabs_of(dom)
    if spec.get("target_type") == "compound":
        return _validate_compound(spec, dom)
    errs = []
    if not isinstance(spec, dict):
        return [TEXTS["validate.1"]]
    groups = spec.get("groups")
    tt = spec.get("target_type") or next(iter(VOC), "person")
    if tt not in VOC:
        errs.append(f"target_type '{tt}{TEXTS['validate.2']}{list(VOC)}{TEXTS['validate.3']}{dom.get('domain')})"); return errs
    if not isinstance(groups, list):
        return [TEXTS["validate.4"]]
    qid = spec.get("query_id")
    if not isinstance(qid, str) or not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", qid) or qid in ("123456", "query_id", "example"):
        errs.append(f"query_id '{qid}{TEXTS['validate.5']}")
    if not groups:
        # requests without attributes ("find a person") run too — targets by detection alone, match_rule.min_groups 0.
        # the same path as kind=object (plates etc.). The preview advises via questions[] that "adding attributes narrows it down" (server _preview_questions).
        mr = spec.get("match_rule") or {}
        if mr.get("min_groups") not in (0, None):
            errs.append(TEXTS["validate.6"])
        return errs
    if target_kind(dom, tt) == "object" and groups:
        errs.append(f"{TEXTS['validate.7']}{tt}{TEXTS['validate.8']}"); return errs
    _validate_groups(groups, VOC[tt], errs)
    return errs


def target_kind(dom, tt: str) -> str:
    """The domain's target kind: attributed (judged by attributes) | object (targets by detection alone)."""
    return (((dom or {}).get("targets") or {}).get(tt) or {}).get("kind") or "attributed"


def _validate_groups(groups, vocab, errs, ctx=""):
    seen = set()
    for g in groups:
        name, target = g.get("name"), g.get("target")
        if name not in vocab:
            errs.append(f"{ctx}{TEXTS['_validate_groups.1']}{name}{TEXTS['_validate_groups.2']}{list(vocab)})"); continue
        if target not in vocab[name]["labels"]:
            errs.append(f"{ctx}{TEXTS['_validate_groups.3']}{name}{TEXTS['_validate_groups.4']}{target}{TEXTS['_validate_groups.5']}{vocab[name]['labels']}")
        if "negate" in g and not isinstance(g["negate"], bool):
            errs.append(f"{ctx}{TEXTS['_validate_groups.6']}{name}{TEXTS['_validate_groups.7']}")
        if name in seen:
            errs.append(f"{ctx}{TEXTS['_validate_groups.8']}{name}{TEXTS['_validate_groups.9']}")
        seen.add(name)


def _validate_compound(spec: dict, dom=None) -> list[str]:
    dom = _domain(dom); VOC = vocabs_of(dom)
    rels = list((dom.get("relations") or {})) or list(RELATIONS)
    errs = []
    qid = spec.get("query_id")                   # it names the npz and reaches the runner's --query: letters, digits, '_', '.', '-' only (the default 'query' when absent)
    if qid is not None and (not isinstance(qid, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}", qid)):
        errs.append(f"query_id '{qid}{TEXTS['validate.5']}")
    targets = spec.get("targets")
    if not isinstance(targets, list) or len(targets) < 2:
        return [TEXTS["_validate_compound.1"]]
    types = [t.get("type") for t in targets]
    if any(t not in VOC for t in types) or len(set(types)) != len(types):
        return [f"{TEXTS['_validate_compound.2']}{list(VOC)}{TEXTS['_validate_compound.3']}{types}"]
    for t in targets:
        if not t.get("groups"):                  # a target without attribute conditions (e.g. "a pedestrian next to a vehicle") — judged by relations alone
            t["groups"] = []; continue
        _validate_groups(t["groups"], VOC[t["type"]], errs, ctx=f"[{t['type']}] ")
    rel = spec.get("relation") or {}
    if rel.get("type") not in rels:
        errs.append(f"{TEXTS['_validate_compound.4']}{rels}{TEXTS['_validate_compound.5']}{rel.get('type')!r}")
    else:                                        # if the domain names the relation's subject·object, check that it matches the target set
        r = (dom.get("relations") or {}).get(rel["type"]) or {}
        need = {r.get("subject"), r.get("object")} - {None}
        if need and not need <= set(types):
            errs.append(f"{TEXTS['_validate_compound.6']}{rel['type']}{TEXTS['_validate_compound.7']}{sorted(need)}{TEXTS['_validate_compound.8']}{types}")
    return errs


def rule_min_groups(n_groups: int) -> int:
    """Match rule arithmetic is enforced in code rather than left to the LLM (small models get it wrong, like 3/3)"""
    if n_groups == 0:
        return 0                                  # targets without conditions always match (compound query)
    if n_groups <= 1:
        return 1
    if n_groups <= 3:
        return 2
    return n_groups - 1


def _full_groups(groups, tt, dom=None):
    vocab = vocabs_of(_domain(dom))[tt]
    out = []
    for g in groups:
        v = vocab[g["name"]]
        out.append({"name": g["name"], "type": tt, "region": v["region"], "template": v["template"],
                    "labels": list(v["labels"]), "target": g["target"], **({"negate": True} if g.get("negate") is True else {}),
                    **({"min_prob": float(v["min_prob"])} if v.get("min_prob") else {})})
    return out


def expand(spec: dict, dom=None) -> dict:
    """The abbreviated spec the LLM made → the full spec make_query reads (fills in region/template/labels).
    compound: fills groups·rules for each of targets[], and flattens groups for edge matcher compatibility (group names do not overlap across types).

    The domain identifier and an **execution snapshot** are put in together — so that editing the PC's domain JSON later
    does not change the meaning of already compiled queries. Existing fields·array keys are left as they are."""
    dom = _domain(dom)
    try:
        import domains
        snap = domains.runtime_snapshot(dom) if dom.get("domain") != "builtin" else None
    except Exception:                                          # noqa: BLE001
        snap = None
    dom_meta = ({"domain": dom.get("domain"), "domain_version": str(dom.get("version") or ""),
                 "domain_runtime": snap} if snap else {})
    tt = spec.get("target_type", "person")
    if tt == "compound":
        targets, flat = [], []
        for t in spec["targets"]:
            fg = _full_groups(t["groups"], t["type"], dom)
            targets.append({"type": t["type"], "groups": fg,
                            "match_rule": {"min_groups": rule_min_groups(len(fg)),
                                           "min_prob": float((t.get("match_rule") or {}).get("min_prob", 0.45))}})
            flat += fg
        assert len({g["name"] for g in flat}) == len(flat), i18n.t("compile_query.expand.compound_name_clash")
        rel = spec.get("relation") or {}
        return {
            "query_id": spec.get("query_id") or "query", "target_type": "compound",
            "description": spec.get("description", ""), "model": active_model(),
            "targets": targets, "groups": flat,
            "relation": {"type": rel.get("type", "near"), "description": rel.get("description", ""),
                         "window_s": float(rel.get("window_s", 5.0))},
            "match_rule": {"min_groups": 1, "min_prob": 0.45},
            "reference_only": spec.get("reference_only", []), "note": spec.get("note", ""),
            "edge": _edge_block(spec), "report_policy": _report_policy(spec), "request": spec.get("_request", ""),
            **dom_meta,
        }
    full_groups = _full_groups(spec["groups"], tt, dom)
    return {
        "query_id": spec.get("query_id") or "query",
        "target_type": tt,
        "description": spec.get("description", ""),
        "model": active_model(),
        "groups": full_groups,
        "match_rule": {"min_groups": rule_min_groups(len(full_groups)),
                       "min_prob": float(spec.get("match_rule", {}).get("min_prob", 0.45))},
        "reference_only": spec.get("reference_only", []),
        "note": spec.get("note", ""),
        "edge": _edge_block(spec),
        "request": spec.get("_request", ""),
        **dom_meta,
    }


def _oplog(kind: str, **fields):
    try:
        import oplog
        oplog.log("llm_cv", kind, **fields)
    except Exception:
        pass


def compile_request(text: str, local_only: bool = False, verbose: bool = True, domain=None, backend=None) -> dict:
    """The domain flows as an argument — globals are not changed, so concurrent compiles do not contaminate each other.
    Given backend, it compiles over that connection (the profile the server pinned per purpose). Otherwise automatic selection.
    The result spec's `llm_used` keeps the connection actually used (label·model·whether it fell back) — the run manifest records it."""
    dom = _domain(domain)
    backend = backend or select_backend(local_only)
    fallback = False
    if verbose:
        print(i18n.t("compile_query.compile_request.backend", backend=str(backend[0])) + (f" ({backend[3]})" if backend[3] else "")
              + i18n.t("compile_query.compile_request.domain", domain=str(dom.get('domain')), version=str(dom.get('version'))))
    messages = [{"role": "system", "content": system_prompt(dom)},
                {"role": "user", "content": text}]
    last_err = None
    gap_retried = False
    for attempt in range(1, MAX_RETRY + 2):
        try:
            raw = _call(backend, messages)
        except requests.RequestException as e:
            # external API failure → one local sLLM fallback; if local also fails, exit with a clear message
            if backend_kind(backend) != KIND_LOCAL:
                print(i18n.t("compile_query.compile_request.fallback", etype=str(type(e).__name__), error=str(str(e)[:160])))
                _oplog("fallback", stage="compile", error=f"{type(e).__name__}: {str(e)[:160]}", request=text[:120])
                last_err = f"{TEXTS['compile_request.1']}{type(e).__name__}: {str(e)[:120]}"
                backend = LOCAL_BACKEND
                fallback = True
                continue
            raise LlmUnreachable(f"{TEXTS['compile_request.2']}{type(e).__name__}: {str(e)[:160]}"
                             + (f" / {last_err}" if last_err else "") + TEXTS["compile_request.3"])
        try:
            spec = json.loads(raw)
        except json.JSONDecodeError as e:
            spec, errs = None, [f"{TEXTS['compile_request.4']}{e}"]
        else:
            errs = validate(spec, dom)
        gaps = coverage_gaps(text, spec, dom) if not errs else []
        if gaps and not gap_retried and attempt <= MAX_RETRY:
            # a condition in the request was left out — ask back once only. If it is still missing, do not fail but leave a warning (the word check is a wide net, so it does not block)
            gap_retried = True
            if verbose:
                print(i18n.t("compile_query.compile_request.retry_gaps", attempt=str(attempt), gaps=str(gaps)))
            _oplog("coverage_retry", request=text[:200], gaps=gaps, model=backend[3])
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": "These words of the request are missing from the query: " + ", ".join(f"'{g['keyword']}'(group {g['group']})" for g in gaps)
                          + ". If the vocabulary has a matching label, put it into groups; if it cannot be judged, put the original words into reference_only. Output only the JSON again."}]
            continue
        if not errs:
            spec["_request"] = text
            full = expand(spec, dom)
            full["llm_used"] = {"label": backend[0], "model": backend[3], "fallback": fallback}
            if gaps:
                full["coverage_warnings"] = gaps
            _oplog("compile", request=text[:200], backend=backend[0], model=backend[3], attempt=attempt,
                   query_id=full["query_id"], target_type=full["target_type"],
                   groups={g["name"]: g["target"] for g in full["groups"]}, relation=full.get("relation"),
                   reference_only=full.get("reference_only"),
                   edge=full.get("edge"), text_model=full.get("model"), domain=full.get("domain"))
            return full
        last_err = errs
        if verbose:
            print(i18n.t("compile_query.compile_request.retry_errors", attempt=str(attempt), errors=str(errs)))
        # feed the errors back and regenerate
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": "Fix these errors and output only the JSON again: " + "; ".join(errs)}]
    raise RuntimeError(i18n.t("compile_query.compile_request.failed", backend=str(backend[0]), error=str(last_err)))


def coverage_gaps(text: str, spec: dict, dom=None) -> list[dict]:
    """If the request contains a domain group's request_keywords but the query lacks that group, it is an omission (measured the local LLM dropping the gender of 'a woman wearing glasses'
    and the taxi condition of 'taxi', both asked in Korean). Only groups of the query's target type are checked. If the word is in reference_only·note, it was acknowledged as undecidable.
    Compound queries (compound) are not checked."""
    d = _domain(dom)
    tt = spec.get("target_type")
    if tt == "compound" or not isinstance(spec.get("groups"), list):
        return []
    groups = (((d.get("targets") or {}).get(tt) or {}).get("groups") or {})
    have = {g.get("name") for g in spec["groups"] if isinstance(g, dict)}
    ack = " ".join(str(x) for x in (spec.get("reference_only") or [])) + " " + str(spec.get("note") or "")
    low = text.lower()
    out = []
    for gname, g in groups.items():
        if gname in have:
            continue
        hit = next((k for k in g.get("request_keywords") or [] if k.lower() in low), None)
        if hit and hit.lower() not in ack.lower():
            out.append({"keyword": hit, "group": gname})
    return out


def summarize(spec: dict) -> str:
    # the spec in a few lines for people — the server keeps it in the shared search state, so the lines are the source text whatever the request language
    lines =[i18n.source_text(i18n.Msg("compile_query.summarize.query", description=str(spec['description']), query_id=str(spec['query_id'])))]
    if spec.get("target_type") == "compound":
        for t in spec["targets"]:
            lines.append(f"  [{t['type']}] " + ", ".join(f"{g['name']}{'≠' if g.get('negate') else '='}{g['target']}" for g in t["groups"])
                         + i18n.source_text(i18n.Msg("compile_query.summarize.target_rule", min_groups=str(t['match_rule']['min_groups']), groups=len(t['groups']))))
        r = spec.get("relation", {})
        lines.append(i18n.source_text(i18n.Msg("compile_query.summarize.relation", relation=str(r.get('type')), description=str(r.get('description', '')))))
    else:
        for g in spec["groups"]:
            lines.append(i18n.source_text(i18n.Msg("compile_query.summarize.group", name=f"{g['name']:<12}", op=('≠' if g.get('negate') else '='),
                                                   target=str(g['target']), region=str(g['region'])))
                         + (i18n.source_text(i18n.Msg("compile_query.summarize.negated")) if g.get("negate") else ""))
        lines.append(i18n.source_text(i18n.Msg("compile_query.summarize.rule", min_groups=str(spec['match_rule']['min_groups']), groups=len(spec['groups']),
                                               min_prob=str(spec['match_rule']['min_prob']))))
    if spec.get("reference_only"):
        lines.append(i18n.source_text(i18n.Msg("compile_query.summarize.reference_only", items=', '.join(spec['reference_only']))))
        if spec.get("note"):
            lines.append(f"    → {spec['note']}")
    e = spec.get("edge") or {}
    if e:
        lines.append(i18n.source_text(i18n.Msg("compile_query.summarize.edge_prompt", scene=str(e.get('scene', ''))))
                     + (i18n.source_text(i18n.Msg("compile_query.summarize.report_style", style=str(e['report_style']))) if e.get("report_style") else ""))
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("text", help="Appearance description request in natural language")
    ap.add_argument("--out", default=None, help="Output file prefix (default: query_<query_id>)")
    ap.add_argument("--dry-run", action="store_true", help="Generate the spec JSON only (skip embeddings)")
    ap.add_argument("--local-only", action="store_true")
    args = ap.parse_args()

    spec = compile_request(args.text, local_only=args.local_only)
    print(summarize(spec))
    stem = args.out or f"query_{spec['query_id']}"
    Path(f"{stem}.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(i18n.t("compile_query.top.spec_saved", stem=str(stem)))
    if not args.dry_run:
        import numpy as np
        from make_query import build
        np.savez(f"{stem}.npz", **build(spec))
        print(i18n.t("compile_query.top.embeddings_saved", stem=str(stem)))
