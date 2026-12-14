"""model_adapters.py — model family → adapter.

**Why**: if the runner constructs `RTDETRDetector`·`ClipMatcher`·`OwlMatcher` directly, the pipeline code has to change
every time a new model family is supported. The boundary moves here so that one line in this table plus a factory is enough.
**Swapping models within a supported family takes only card · manifest changes; only a new family needs a new adapter.**

  from model_adapters import make_detector, make_matcher, family_of, unsupported_reason

Contract
- `family_of(layer)`  : layer metadata → family. Tries `family`, then a guess from `preprocess`. None if unknown
- `make_detector(layer, engine_path, conf_thresh, query_npz=None)` → `.detect(frame) -> [{bbox, class_name, score, …}]`
  (for open-vocabulary families the detection prompts in query_npz are the classes — `.cls_to_type` maps prompt → target type)
- `make_matcher(layer, engine_path, query_npz, prefix)` → the ClipMatcher contract (`.runner`·`.u8`·`.size`·verdict methods)
- `unsupported_reason(layer, role)` : if unsupported, **what is needed** in one line. Screens · capability judgment use it as is

TRT is imported only inside the factories — the table must be readable and checkable on the PC (the self-check runs that way).
"""
from __future__ import annotations
import texts

# guess table for old manifests that only have a preprocess name. New deployments write layer.family.
FAMILY_BY_PREPROCESS = {
    "rtdetr_hf": "rtdetr", "rtdetr_hf_u8": "rtdetr", "tao": "rtdetr",
    "clip": "clip", "clip_u8": "clip",
    "owlvit": "owlvit",
}

# family → what it can do.
#   detect     detector (runs as a layer)
#   attribute  attribute verdict · re-verifier (runs as a layer)
#   aux        auxiliary verdict component — **does not run as a layer.** Attached to the query npz, it runs on top of the matcher embeddings
ROLES = ("detect", "attribute", "aux")


def _rtdetr(layer: dict, engine_path: str, conf_thresh: float):
    from rtdetr_detector import RTDETRDetector
    hw = tuple(layer.get("input_hw") or (640, 640))
    return RTDETRDetector(engine_path, input_hw=hw, conf_thresh=conf_thresh,
                          classes=layer.get("classes"), normalize=bool(layer.get("normalize", False)))


def _clip(layer: dict, engine_path: str, query_npz: str, prefix: str = ""):
    from clip_matcher import ClipMatcher
    return ClipMatcher(engine_path, query_npz, prefix=prefix)


def _owl(layer: dict, engine_path: str, query_npz: str, prefix: str = ""):
    from owl_matcher import OwlMatcher                       # the open-vocabulary detector as a re-verifier
    return OwlMatcher(engine_path, query_npz, prefix=prefix)


def _owl_detect(layer: dict, engine_path: str, conf_thresh: float, query_npz: str):
    """The open-vocabulary detector in the default detector slot. The threshold is the lower of the layer metadata (conf_thresh, default 0.15) and the CLI —
    OWL scores are distributed lower than RT-DETR, so using the 0.5 for people as is would miss targets. Per-target lower bounds are added by the pack min_conf in the runner."""
    from owl_detector import OwlDetector, DEFAULT_CONF
    thr = min(float(conf_thresh), float(layer.get("conf_thresh") or DEFAULT_CONF))
    return OwlDetector(engine_path, query_npz, conf_thresh=thr, nms_iou=float(layer.get("nms_iou") or 0.5))


# ── adapter table — supporting a new family = one line here + a factory ──────────────────────────────────────────
ADAPTERS = {
    "rtdetr": {"role": "detect", "build": _rtdetr, "needs": ("engine", "classes"),
               "note": texts.t("model_adapters.note_rtdetr")},
    "clip":   {"role": "attribute", "build": _clip, "needs": ("engine",),
               "note": texts.t("model_adapters.note_clip")},
    "owlvit": {"roles": ("attribute", "detect"), "role": "attribute", "build": _owl, "build_by_role": {"attribute": _owl, "detect": _owl_detect},
               "needs": ("engine",), "open_vocab": True,
               "note": texts.t("model_adapters.note_owlvit")},
    # a trained cosine head — neither engine nor layer. attach_aux attaches it to the query npz as W[2,512]
    # and the runner runs it on top of the matcher embeddings. So it has no build, and using it in a layer slot is rejected as a role mismatch.
    "cosine_head": {"role": "aux", "build": None, "needs": ("head_file",),
                    "note": texts.t("model_adapters.note_cosine_head")},
}


def family_of(layer: dict) -> str | None:
    """Determine the family from layer metadata. An explicit `family` comes first, otherwise it is guessed from `preprocess`."""
    f = (layer or {}).get("family")
    if f:
        return str(f)
    return FAMILY_BY_PREPROCESS.get((layer or {}).get("preprocess") or "")


def roles_of(a: dict) -> tuple:
    """Slots the adapter can fill. `roles` if present, otherwise the single `role` (owlvit also fills the detector slot)"""
    return tuple(a.get("roles") or ((a["role"],) if a.get("role") else ()))


def adapter_for(layer: dict, role: str | None = None) -> dict | None:
    a = ADAPTERS.get(family_of(layer) or "")
    if a and role and role not in roles_of(a):
        return None
    return a


def supported(role: str | None = None) -> dict:
    """List of supported families — used when screens · capability judgment show 'what can be attached'."""
    return {f: {k: v for k, v in a.items() if k not in ("build", "build_by_role")} for f, a in ADAPTERS.items() if not role or role in roles_of(a)}


def unsupported_reason(layer: dict, role: str) -> str | None:
    """None if supported, otherwise **what is needed** in one line. The point is to never fail silently."""
    fam = family_of(layer)
    if not fam:
        return (texts.t("model_adapters.unknown_family", preprocess=f"{layer.get('preprocess')!r}"))
    a = ADAPTERS.get(fam)
    if not a:
        return (texts.t("model_adapters.no_adapter", fam=fam, supported=', '.join(sorted(ADAPTERS))))
    if role not in roles_of(a):
        return texts.t("model_adapters.wrong_role", fam=fam, roles='/'.join(roles_of(a)), role=role)
    miss = [k for k in (a.get("needs_by_role") or {}).get(role, a["needs"]) if not layer.get(k)]
    if miss:
        return texts.t("model_adapters.missing_fields", fam=fam, missing=', '.join(miss))
    return None


def _builder(a: dict, role: str):
    return (a.get("build_by_role") or {}).get(role) or a.get("build")


def make_detector(layer: dict, engine_path: str, conf_thresh: float, query_npz: str | None = None):
    """Detector. The open-vocabulary family (owlvit) keeps its classes in the query npz, so query_npz is required — fixed-class families ignore it."""
    why = unsupported_reason(layer, "detect")
    if why:
        raise SystemExit(texts.t("model_adapters.no_detector", why=why))
    a = ADAPTERS[family_of(layer)]
    if a.get("open_vocab"):
        if not query_npz:
            raise SystemExit(texts.t("model_adapters.owl_needs_npz", family=family_of(layer)))
        return _builder(a, "detect")(layer, engine_path, conf_thresh, query_npz)
    return _builder(a, "detect")(layer, engine_path, conf_thresh)


def make_matcher(layer: dict, engine_path: str, query_npz: str, prefix: str = ""):
    why = unsupported_reason(layer, "attribute")
    if why:
        raise SystemExit(texts.t("model_adapters.no_matcher", why=why))
    return _builder(ADAPTERS[family_of(layer)], "attribute")(layer, engine_path, query_npz, prefix)


def layer_role(name: str, layer: dict) -> str:
    """Layer → role (detect|attribute). The `type` of the manifest comes first, otherwise by name (compatibility with old manifests)."""
    t = (layer or {}).get("type")
    if t:
        return str(t)
    return "detect" if (str(name).startswith("detector") or name == "person_detector") else "attribute"


def detect_layers(manifest: dict) -> list:
    """**All detector layers** to run, in chain order, as [(name, layer)].

    This breaks the assumption of a single detector slot — the problem where deploying a plate model dropped people · vehicles.
    Only detect layers that have an engine and are enabled. The old alias `person_detector` is ignored when `detector` exists."""
    layers = (manifest or {}).get("layers") or {}
    chain = (manifest or {}).get("chain") or list(layers)
    ordered = [(n, layers[n]) for n in chain if n in layers]
    ordered += [(n, L) for n, L in layers.items() if n not in chain]        # do not miss layers missing from the chain
    return [(n, L) for n, L in ordered
            if layer_role(n, L) == "detect" and (L or {}).get("engine") and (L or {}).get("enabled", True)
            and not (n == "person_detector" and "detector" in layers)]


def self_test():
    """A check that reads only the table — runs without TRT · engines."""
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want: ok = False; print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    chk("an explicit family wins", family_of({"family": "owlvit", "preprocess": "clip_u8"}), "owlvit")
    chk("guessed from preprocess", family_of({"preprocess": "rtdetr_hf_u8"}), "rtdetr")
    chk("clip_u8 → clip", family_of({"preprocess": "clip_u8"}), "clip")
    chk("None when unknown", family_of({"preprocess": KO["self_test.4"]}), None)
    chk("roles told apart", (adapter_for({"preprocess": "clip_u8"}, "detect"), adapter_for({"preprocess": "clip_u8"}, "attribute") is not None), (None, True))
    chk("supported list (detect)", sorted(supported("detect")), ["owlvit", "rtdetr"])
    chk("supported list (attribute)", sorted(supported("attribute")), ["clip", "owlvit"])
    chk("owlvit takes both roles", roles_of(ADAPTERS["owlvit"]), ("attribute", "detect"))
    chk("an open-vocabulary detector is valid without classes", unsupported_reason({"family": "owlvit", "engine": "e", "open_vocab": True}, "detect"), None)
    try:
        make_detector({"family": "owlvit", "engine": "e"}, "e", 0.5); chk("an open-vocabulary detector needs a query npz", KO["self_test.11"], KO["self_test.12"])
    except SystemExit as e:
        chk("an open-vocabulary detector needs a query npz", KO["self_test.14"] in str(e), True)
    # when unsupported, say 'what is needed'
    r = unsupported_reason({"preprocess": "yolo_v9"}, "detect")
    chk("reason for an unknown family", ("family" in (r or "")), True)
    r = unsupported_reason({"family": "dfine"}, "detect")
    chk("reason for a missing adapter", (KO["self_test.17"] in (r or "")), True)
    r = unsupported_reason({"family": "clip", "engine": "e"}, "detect")
    chk("reason for a role mismatch", (KO["self_test.19"] in (r or "")), True)
    r = unsupported_reason({"family": "rtdetr", "engine": "e"}, "detect")
    chk("reason for missing required fields", ("classes" in (r or "")), True)
    chk("None when fine", unsupported_reason({"family": "rtdetr", "engine": "e", "classes": ["person"]}, "detect"), None)
    # whether every layer of the real deploy manifest is covered by the table
    import json, pathlib
    m = pathlib.Path(__file__).resolve().parents[1] / "pc_tools" / "registry" / "deployments" / "jetson-orin-nano.json"
    if m.exists():
        layers = (json.loads(m.read_text(encoding="utf-8")).get("layers") or {})
        fams = {n: family_of(L) for n, L in layers.items() if (L or {}).get("type") != "llm"}   # edge_llm (sLLM) is not an adapter target
        chk("families of the deployed layers resolved", all(f in ADAPTERS for f in fams.values()), True)
        print(f"       {fams}")
    # collecting detector layers (two detectors running at once)
    m = {"layers": {"detector": {"engine": "a", "type": "detect"}, "detector2": {"engine": "b"},
                    "attribute_matcher": {"engine": "c"}, "verifier": {"engine": "d", "type": "attribute"}},
         "chain": ["detector", "detector2", "attribute_matcher", "verifier"]}
    chk("two detector layers collected", [n for n, _ in detect_layers(m)], ["detector", "detector2"])
    m2 = {"layers": {**m["layers"], "detector2": {"engine": "b", "enabled": False}}, "chain": m["chain"]}
    chk("a disabled detector is left out", [n for n, _ in detect_layers(m2)], ["detector"])
    m3 = {"layers": {"person_detector": {"engine": "a"}, "detector": {"engine": "b"}}}
    chk("the old alias is ignored when detector exists", [n for n, _ in detect_layers(m3)], ["detector"])
    chk("a layer without an engine is left out", detect_layers({"layers": {"detector": {"type": "detect"}}}), [])
    chk("role guessed from the name", (layer_role("detector2", {}), layer_role("verifier", {})), ("detect", "attribute"))
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    texts.LANG = "ko"            # the self test reads the Korean wording of its inputs (fixtures/ko), whatever the device speaks
    raise SystemExit(self_test())
