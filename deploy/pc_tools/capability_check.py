"""capability_check.py — request/capability assessment.

Compares a compiled query spec with the **currently deployed chain** and reports "how much of this request can be done" as tags.
It assesses but **does not block** — even when something is lacking, the request is served right away (zero-shot), the limits are written on screen and in reports,
and those tags become the basis for proposing a training job.

  python3 capability_check.py --spec query_spec_x.json [--device jetson-orin-nano] [--json]
  python3 capability_check.py --self-test

Tag kinds
  missing_class   the detector cannot output the class of the requested target / relation partner → no candidates are caught in the first place (the most severe)
  weak_group      the **measured** accuracy of an attribute group is low (benchmark results in registry/eval). Reported with the supporting numbers
  no_evidence     the group has never been measured with this matcher — it says plainly that it does not know
  model_limit     a limit written down in the deployed model card (`known_limits`) — always applies, regardless of the query
  relation_limit  known limits of a relation (monocular depth, condition dependence of geometric rules, etc.)
  aux_group       whether an auxiliary verdict component is attached or not (e.g. riding)

The purpose of this file is to never create unfounded confidence. Without measurements it says 'none' and does not invent estimates.
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

from tasks import i18n

HERE = Path(__file__).resolve().parent
REG = HERE / "registry"

# the line below which a group is called 'weak' — by measured accuracy. Basis: the PA-100K/CUHK 1000-image sweep in registry/eval.
# this value is not a product pass mark but the line that decides **whether to tell the user about a limit**.
WEAK = 0.70
VERY_WEAK = 0.60

# known limits per relation — only those that came out of measurements and reviews (nothing invented).
# Rendered once at import in the source language: check() puts them into tags kept in the shared search state.
RELATION_LIMITS = {
    "near": [
        (i18n.source_text(i18n.Msg("capability_check.relation_limit.near_depth.kind")),
         i18n.source_text(i18n.Msg("capability_check.relation_limit.near_depth.effect"))),
        (i18n.source_text(i18n.Msg("capability_check.relation_limit.near_conditions.kind")),
         i18n.source_text(i18n.Msg("capability_check.relation_limit.near_conditions.effect"))),
    ],
    "inside": [(i18n.source_text(i18n.Msg("capability_check.relation_limit.inside_occlusion.kind")),
                i18n.source_text(i18n.Msg("capability_check.relation_limit.inside_occlusion.effect")))],
    "enter": [(i18n.source_text(i18n.Msg("capability_check.relation_limit.tracking.kind")),
               i18n.source_text(i18n.Msg("capability_check.relation_limit.tracking.effect")))],
    "exit": [(i18n.source_text(i18n.Msg("capability_check.relation_limit.tracking.kind")),
              i18n.source_text(i18n.Msg("capability_check.relation_limit.tracking.effect")))],
}

# target type → detector classes is read **only from detector.targets in the manifest**.
# it is the very value the runner (search_inference) uses to pick trigger classes, so nothing here needs changing when domains are added.
# a hard-coded copy would make the two places drift apart on a domain switch.
TYPE_CLASSES_FALLBACK = {"person": ["person"], "vehicle": ["car", "truck", "bus", "motorbike", "motorcycle", "bicycle"]}


def type_classes(det: dict) -> dict:
    """Which classes the deployed detector uses for which target type — the manifest is the source of truth."""
    t = det.get("targets")
    return dict(t) if t else dict(TYPE_CLASSES_FALLBACK)


def detect_layers_of(dep: dict) -> list:
    """All detector layers in the deployment record [(name, layer)] — there may be more than one detector."""
    L = dep.get("layers") or {}
    names = [n for n in (dep.get("chain") or list(L)) if n in L]
    names += [n for n in L if n not in names]
    return [(n, L[n]) for n in names
            if (L[n].get("type") or ("detect" if str(n).startswith("detector") or n == "person_detector" else "attribute")) == "detect"
            and L[n].get("enabled", True) and not (n == "person_detector" and "detector" in L)]


class DeploymentMissing(RuntimeError):
    """The PC-side deployment record (registry/deployments/<device>.json) is missing — the installed copy ships without the records (make_release.sh).
    It used to be SystemExit, which slipped past the server's `except Exception` and turned the preview into a 500."""


def load_deployment(device: str | None) -> dict:
    device = device or os.environ.get("EFANTAS_DEVICE") or "jetson-orin-nano"
    f = REG / "deployments" / f"{device}.json"
    if not f.exists():
        raise DeploymentMissing(i18n.t("capability_check.load_deployment.missing", path=str(f)))
    return json.loads(f.read_text(encoding="utf-8"))


def group_evidence(matcher_hf_id: str | None) -> dict:
    """Collects per-group accuracies **measured with this matcher** from registry/eval. Numbers of another model are never used as evidence for this model."""
    out = {}
    for f in sorted(glob.glob(str(REG / "eval" / "*.json"))):
        if "preds" in Path(f).name:
            continue
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(d.get("groups"), dict):
            continue
        if matcher_hf_id and d.get("model") != matcher_hf_id:
            continue
        for g, v in d["groups"].items():
            acc = v.get("accuracy")
            if acc is None:
                continue
            prev = out.get(g)
            # if the same group was measured several times, the **lowest value** is used — a capability assessment must not be optimistic
            if prev is None or acc < prev["accuracy"]:
                out[g] = {"accuracy": round(float(acc), 4), "n": d.get("n"), "dataset": d.get("dataset"),
                          "date": d.get("date"), "source": Path(f).name,
                          "top_confusions": (v.get("top_confusions") or [])[:2]}
    return out


def _spec_groups(spec: dict) -> list:
    """Collects (target type, group name, target label) from the spec — both single and compound."""
    tt = spec.get("target_type") or "person"
    if tt == "compound":
        return [(t.get("type"), g.get("name"), g.get("target")) for t in (spec.get("targets") or []) for g in (t.get("groups") or [])]
    return [(tt, g.get("name"), g.get("target")) for g in (spec.get("groups") or [])]


def _spec_types(spec: dict) -> list:
    tt = spec.get("target_type") or "person"
    return [t.get("type") for t in (spec.get("targets") or [])] if tt == "compound" else [tt]


def check(spec: dict, device: str | None = None, weak: float = WEAK) -> dict:
    dep = load_deployment(device)
    layers = dep.get("layers") or {}
    dets = detect_layers_of(dep) or [("detector", layers.get("detector") or {})]
    det = dets[0][1]                                          # the representative (first) detector — for display and recording limits
    matcher = layers.get("attribute_matcher") or {}
    classes = set()
    for _n, _L in dets:
        classes |= set(_L.get("classes") or [])
    ev = group_evidence(matcher.get("hf_id"))
    tags, notes = [], []

    # ① missing_class — does the detector output the classes the target type requires
    # an open-vocabulary detector (the default OWLv2 detector) has no fixed classes: it detects each target with the pack sentences (prompts), so
    # any type gets a trigger — no missing_class is assigned; only which sentences it searches with is recorded
    open_vocab = any(L.get("open_vocab") for _n, L in dets)
    if open_vocab:
        rt = (spec.get("domain_runtime") or {}).get("targets") or {}
        for tt in _spec_types(spec):
            notes.append({"target_type": tt, "open_vocab": True, "prompts": list((rt.get(tt) or {}).get("prompts") or [])})
    tmap = {}
    if not open_vocab:
        for _n, _L in dets:                                   # with several detectors, the target type mappings are merged
            for _t, _cs in type_classes(_L).items():
                tmap.setdefault(_t, [])
                tmap[_t] += [c for c in _cs if c not in tmap[_t]]
    for tt in ([] if open_vocab else _spec_types(spec)):
        want = tmap.get(tt or "", [])
        if not want:                                          # a target type the manifest does not know = the domain definition does not match the deployment
            tags.append({"tag": "missing_class", "severity": "high", "target_type": tt,
                         "detail": i18n.source_text(i18n.Msg("capability_check.check.type_not_in_manifest", target_type=str(tt), available=str(sorted(tmap)))),
                         "effect": i18n.source_text(i18n.Msg("capability_check.check.type_not_in_manifest_effect")),
                         "evidence": {"detector": det.get("hf_id"), "manifest_targets": tmap}})
            continue
        have = [c for c in want if c in classes]
        if want and not have:
            tags.append({"tag": "missing_class", "severity": "high", "target_type": tt,
                         "detail": i18n.source_text(i18n.Msg("capability_check.check.no_class", target_type=str(tt), needed=str(want))),
                         "effect": i18n.source_text(i18n.Msg("capability_check.check.no_class_effect")),
                         "evidence": {"detector": det.get("hf_id"), "classes_checked": want}})
        elif want:
            notes.append({"target_type": tt, "detector_classes": have})

    # ② weak_group / no_evidence — has the requested attribute group been measured with this matcher, and if so, how well
    for tt, name, target in _spec_groups(spec):
        e = ev.get(name)
        if e is None:
            tags.append({"tag": "no_evidence", "severity": "medium", "group": name, "target_type": tt, "target": target,
                         "detail": i18n.source_text(i18n.Msg("capability_check.check.no_evidence", group=str(name), matcher=str(matcher.get('hf_id')))),
                         "effect": i18n.source_text(i18n.Msg("capability_check.check.no_evidence_effect")),
                         "evidence": None})
        elif e["accuracy"] < weak:
            sev = "high" if e["accuracy"] < VERY_WEAK else "medium"
            tags.append({"tag": "weak_group", "severity": sev, "group": name, "target_type": tt, "target": target,
                         "detail": i18n.source_text(i18n.Msg("capability_check.check.weak_group", group=str(name), accuracy=f"{e['accuracy']:.3f}", threshold=str(weak))),
                         "effect": i18n.source_text(i18n.Msg("capability_check.check.weak_group_effect")),
                         "evidence": e})

    # ③ model_limit — limits the deployed model cards wrote down themselves (known_limits)
    for name, lay in ([(i18n.source_text(i18n.Msg("capability_check.check.layer_detector_n", name=str(n))) if len(dets) > 1
                        else i18n.source_text(i18n.Msg("capability_check.check.layer_detector")), L) for n, L in dets]
                      + [(i18n.source_text(i18n.Msg("capability_check.check.layer_matcher")), matcher)]):
        for lim in (lay.get("known_limits") or []):
            tags.append({"tag": "model_limit", "severity": "medium", "layer": name,
                         "detail": f"{name}: {lim}", "effect": i18n.source_text(i18n.Msg("capability_check.check.model_limit_effect")),
                         "evidence": {"card_id": lay.get("card_id"), "hf_id": lay.get("hf_id")}})

    # ④ relation_limit — known limits of the relation
    rel = (spec.get("relation") or {}).get("type")
    for kind, text in RELATION_LIMITS.get(rel or "", []):
        tags.append({"tag": "relation_limit", "severity": "medium", "relation": rel,
                     "detail": f"{rel} — {kind}", "effect": text, "evidence": None})

    # ⑤ aux_group — is an auxiliary verdict component attached for this request
    aux = spec.get("aux_groups") or {}
    if rel == "near" and "person" in _spec_types(spec) + ([spec.get("target_type")] if spec.get("target_type") != "compound" else []):
        tags.append({"tag": "aux_group", "severity": "low", "group": "riding",
                     "detail": i18n.source_text(i18n.Msg("capability_check.check.aux_detail", state=i18n.Msg("capability_check.check.aux_attached") if aux.get('riding') else i18n.Msg("capability_check.check.aux_not_attached"))),
                     "effect": i18n.source_text(i18n.Msg("capability_check.check.aux_effect_attached"))
                               if aux.get("riding") else i18n.source_text(i18n.Msg("capability_check.check.aux_effect_geometry")),
                     "evidence": {"attached": bool(aux.get("riding"))}})

    order = {"high": 0, "medium": 1, "low": 2}
    tags.sort(key=lambda t: (order.get(t["severity"], 9), t["tag"]))
    high = [t for t in tags if t["severity"] == "high"]
    verdict = "cannot" if any(t["tag"] == "missing_class" for t in high) else ("degraded" if tags else "ok")
    return {"query_id": spec.get("query_id"), "device": device, "verdict": verdict,
            "chain": {"detector": det.get("hf_id"), "detectors": [L.get("hf_id") for _n, L in dets],
                      "attribute_matcher": matcher.get("hf_id")},
            "tags": tags, "checked": notes, "weak_threshold": weak,
            "evidence_groups": sorted(ev), "summary": summarize(spec, tags, verdict)}


def summarize(spec: dict, tags: list, verdict: str) -> str:
    """One paragraph for the user or the upper LLM to use as is. It does not overstate what can be done."""
    if verdict == "ok":
        return i18n.source_text(i18n.Msg("capability_check.summarize.ok"))
    parts = []
    miss = [t for t in tags if t["tag"] == "missing_class"]
    weak = [t for t in tags if t["tag"] == "weak_group"]
    none = [t for t in tags if t["tag"] == "no_evidence"]
    lim = [t for t in tags if t["tag"] == "relation_limit"]
    mod = [t for t in tags if t["tag"] == "model_limit"]
    if miss:
        parts.append(i18n.source_text(i18n.Msg("capability_check.summarize.cannot")) + "; ".join(t["detail"] for t in miss))
    if weak:
        parts.append(i18n.source_text(i18n.Msg("capability_check.summarize.weak")) + ", ".join(f"{t['group']} {t['evidence']['accuracy']:.2f}" for t in weak))
    if none:
        parts.append(i18n.source_text(i18n.Msg("capability_check.summarize.no_evidence")) + ", ".join(t["group"] for t in none))
    if mod:
        parts.append(i18n.source_text(i18n.Msg("capability_check.summarize.model_limits")) + "; ".join(t["detail"] for t in mod))
    if lim:
        parts.append(i18n.source_text(i18n.Msg("capability_check.summarize.relation_limits")) + "; ".join(t["detail"] for t in lim))
    return " / ".join(parts)


def self_test():
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    ok = True
    def chk(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print(f"  FAIL {name}: {got} != {want}")
        else:
            print(f"  ok   {name}: {got}")
    # ① measured and weak groups — bag 0.576, gender 0.696 are below the 0.70 line
    r = check({"query_id": "q1", "target_type": "person",
               "groups": [{"name": "bag", "target": "carrying a backpack"}, {"name": "gender", "target": "man"}]})
    w = {t["group"] for t in r["tags"] if t["tag"] == "weak_group"}
    chk("weak group detection", (w, r["verdict"]), ({"bag", "gender"}, "degraded"))
    sev = {t["group"]: t["severity"] for t in r["tags"] if t["tag"] == "weak_group"}
    chk("below 0.60 is high", sev.get("bag"), "high")
    # ② a never-measured group gets no_evidence, nothing invented
    r = check({"query_id": "q2", "target_type": "person", "groups": [{"name": "outerwear", "target": "a hi-vis vest"}]})
    chk("no evidence", [t["tag"] for t in r["tags"]], ["no_evidence"])
    # ③ relation limits only when there is a relation
    r = check({"query_id": "q3", "target_type": "compound", "relation": {"type": "near"},
               "targets": [{"type": "person", "groups": []}, {"type": "vehicle", "groups": []}]})
    chk("near limit", len([t for t in r["tags"] if t["tag"] == "relation_limit"]), 2)
    chk("no aux group notice", [t["evidence"]["attached"] for t in r["tags"] if t["tag"] == "aux_group"], [False])
    # ④ a target the detector cannot output gives cannot — checked with a type that has no classes
    # cannot if the manifest assigns classes to that type that the detector cannot output
    real = load_deployment("jetson-orin-nano")
    det = (real.get("layers") or {}).get("detector") or {}
    chk("target mapping comes from the manifest (fixed-class fixture)", type_classes({**det, "targets": {"person": ["person"]}}).get("person"), ["person"])
    saved_load = globals()["load_deployment"]
    # the fixture states a **fixed-class detector** explicitly — the meaning of this check must not change even if the real device has switched to an open-vocabulary detector (OWLv2)
    fixed_det = {k: v for k, v in det.items() if k != "open_vocab"}
    globals()["load_deployment"] = lambda dev: {"layers": {**real["layers"], "detector": {**fixed_det, "classes": ["person", "car"], "targets": {"vehicle": ["excavator"]}}}}
    try:
        r = check({"query_id": "q4", "target_type": "vehicle", "groups": []})
        chk("missing_class → cannot", (r["verdict"], [t["tag"] for t in r["tags"]]), ("cannot", ["missing_class"]))
        r = check({"query_id": "q5", "target_type": "person", "groups": []})
        chk("a type not in the manifest is cannot too", r["verdict"], "cannot")
        # two detectors: the target type mappings are merged — a query that was cannot with only one works with both
        globals()["load_deployment"] = lambda dev: {"chain": ["detector", "detector2"], "layers": {
            **real["layers"],
            "detector": {**fixed_det, "classes": ["person"], "targets": {"person": ["person"]}},
            "detector2": {"hf_id": "x/plate", "engine": "p.engine", "classes": ["license_plate"], "targets": {"plate": ["license_plate"]}}}}
        r = check({"query_id": "q6", "target_type": "compound", "targets": [{"type": "person", "groups": []}, {"type": "plate", "groups": []}]})
        chk("two detectors give both types", [t["tag"] for t in r["tags"] if t["tag"] == "missing_class"], [])
        chk("two detectors in the chain", r["chain"]["detectors"], [det.get("hf_id"), "x/plate"])
        r = check({"query_id": "q7", "target_type": "forklift", "groups": []})
        chk("a type neither gives is still cannot", r["verdict"], "cannot")
        # open-vocabulary detector (the default OWLv2 detector): no type is missing_class — it detects by sentences
        globals()["load_deployment"] = lambda dev: {"layers": {**real["layers"], "detector": {
            "hf_id": "google/owlv2-base-patch16-ensemble", "family": "owlvit", "open_vocab": True, "classes": [], "targets": {}}}}
        r = check({"query_id": "t", "target_type": "pothole", "groups": [],
                   "domain_runtime": {"targets": {"pothole": {"kind": "object", "prompts": ["a pothole"]}}}})
        chk("no missing_class with an open-vocabulary detector", [t["tag"] for t in r["tags"] if t["tag"] == "missing_class"], [])
        chk("open-vocabulary detector verdict", r["verdict"], "ok")
        chk("a sentence in the confirmation record", r["checked"][0].get("prompts"), ["a pothole"])
    finally:
        globals()["load_deployment"] = saved_load
    # ⑤ numbers measured with another model are not used as evidence for this model
    # limits written in the card are always in the report, regardless of the query (known_limits)
    real2 = load_deployment("jetson-orin-nano"); d2 = dict((real2.get("layers") or {}).get("detector") or {})
    d2["known_limits"] = [KO["self_test.14"]]
    saved2 = globals()["load_deployment"]
    globals()["load_deployment"] = lambda dev: {"layers": {**real2["layers"], "detector": d2}}
    try:
        r = check({"query_id": "q6", "target_type": "person", "groups": []})
        ml = [t for t in r["tags"] if t["tag"] == "model_limit"]
        chk("model limits as tags", (len(ml), ml[0]["severity"] if ml else None), (1, "medium"))
        chk("model limits in the summary too", KO["self_test.17"] in r["summary"], True)
    finally:
        globals()["load_deployment"] = saved2
    chk("matcher-only evidence", "top_color" in group_evidence("openai/clip-vit-base-patch32"), True)
    chk("a missing model has zero evidence", group_evidence("nonexistent/model"), {})
    print("self-test", "ok" if ok else "FAILED")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    if "--self-test" in sys.argv:
        return self_test()
    ap.add_argument("--spec", required=True, help="Compiled query spec JSON")
    ap.add_argument("--device", default=None, help="Default: EFANTAS_DEVICE or jetson-orin-nano")
    ap.add_argument("--weak", type=float, default=WEAK, help=f"Accuracy threshold for a weak group (default {WEAK})")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = check(json.loads(Path(a.spec).read_text(encoding="utf-8")), a.device, a.weak)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1)); return 0
    print(f"[{r['query_id']}] verdict {r['verdict']} · chain {r['chain']['detector']} + {r['chain']['attribute_matcher']}")
    for t in r["tags"]:
        e = t.get("evidence") or {}
        acc = f" ({e['accuracy']} · {e.get('dataset')} n={e.get('n')})" if e.get("accuracy") is not None else ""
        print(f"  [{t['severity']:<6}] {t['tag']:<14} {t['detail']}{acc}\n           → {t['effect']}")
    print("Summary:", r["summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
