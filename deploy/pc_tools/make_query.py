"""
Query embedding generator (PC / orchestrator side)

In the architecture, the stage where "the LLM compiles the user request into a CV query". In the MVP a person
writes the spec JSON, and this script builds the label embeddings with the CLIP text encoder and
bundles them into query_<id>.npz that the edge reads. The edge does not need a text encoder.

Spec example (see query_spec_example.json):
  groups[]: name / region(full|upper|head) / template / labels[] / target
  match_rule: min_groups (number of attributes that must match) / min_prob (label probability floor)

Usage:
  python make_query.py --spec scenario1.json --out query_scenario1.npz
  (the spec's "model" must be the same CLIP variant as the edge engine — the embedding spaces differ)
"""
import argparse
import json

import numpy as np
import torch
from transformers import AutoModel, AutoProcessor

from tasks import i18n


def _feat(x):
    # transformers 5.x: get_text_features returns a ModelOutput
    return x.pooler_output if hasattr(x, "pooler_output") else x


def _slug(hf_id: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9._-]+", "__", hf_id)


DEFAULT_PROMPTS = {"person": ["a person"], "vehicle": ["a car", "a truck", "a bus", "a motorcycle"]}   # for old specs without a domain snapshot


def detector_prompts(spec: dict) -> tuple[list, list]:
    """The sentences and target types the open-vocabulary detector looks for in this query — targets[].prompts of the pack snapshot (if missing, derived from domains.target_prompts)."""
    types = [t["type"] for t in (spec.get("targets") or [])] if spec.get("target_type") == "compound" else [spec.get("target_type") or "person"]
    rt = (spec.get("domain_runtime") or {}).get("targets") or {}
    prompts, ptypes = [], []
    for tt in types:
        v = rt.get(tt) or {}
        pr = v.get("prompts")
        if not pr and v:
            try:
                from domains import target_prompts
                pr = target_prompts(v, tt)
            except Exception:                                # noqa: BLE001
                pr = []
        pr = pr or DEFAULT_PROMPTS.get(tt) or [f"a {tt.replace('_', ' ')}"]
        for x in pr:
            if x not in prompts:
                prompts.append(x); ptypes.append(tt)
    return prompts, ptypes


from query_gates import HEAD_GATE_HIDDEN, HEAD_GATE_MIN, HEAD_GATE_VISIBLE, add_head_gate  # noqa: E402,F401 — the head-visible gate (needs no model) lives in query_gates


def build(spec: dict, extra_models: list | None = None, detector_owl: str | None = None) -> dict:
    """Builds the query npz. Embeddings for the main matcher (spec["model"]) go in as '<group>_emb', and those for extra attribute layers in the chain (re-verifier etc.)
    as '<slug>__<group>_emb' in the same npz — the edge reads, per layer, only its own model's embeddings.
    extra_models: [(prefix, hf_id)]. If None, read from the chain of the deploy manifest.
    detector_owl: the HF ID if the base detector is open-vocabulary (OWLv2) — embeds the pack sentences and stores them as `detector_query_embeds [Q,512]` + meta
    `detector_queries {model, prompts, types}`. If None, read from the deploy manifest."""
    if extra_models is None:
        try:
            from model_registry import attribute_layers
            extra_models = [(f"{_slug(h)}__", h) for _, h in attribute_layers() if h != spec["model"]]
        except Exception:
            extra_models = []
    if detector_owl is None:
        try:
            from model_registry import open_vocab_detector
            detector_owl = open_vocab_detector()
        except Exception:                                    # noqa: BLE001
            detector_owl = None
    spec = add_head_gate(spec)
    arrays = {}
    loaded = {}
    for prefix, name in [("", spec["model"])] + list(extra_models):
        # transformers 5 loads in the checkpoint dtype (bf16 etc.) → cannot convert to numpy. Pinned to fp32 (same fix as export_clip)
        model = AutoModel.from_pretrained(name, dtype=torch.float32).eval()
        proc = AutoProcessor.from_pretrained(name)
        loaded[name] = (model, proc)
        is_owl = "owl" in name.lower()               # OWL-ViT/OWLv2: the processor takes text=[[...]] as a nested list, limited to 16 query tokens
        for g in spec["groups"]:
            prompts = [g["template"].format(lb) for lb in g["labels"]]
            if is_owl:
                t = proc(text=[prompts], return_tensors="pt")
                t = {k: (v[0] if v.dim() == 3 else v) for k, v in t.items() if k in ("input_ids", "attention_mask")}
            else:
                t = proc(text=prompts, return_tensors="pt", padding=True, truncation=True)
            with torch.no_grad():
                e = torch.nn.functional.normalize(_feat(model.get_text_features(**t)), dim=-1)
            arrays[f"{prefix}{g['name']}_emb"] = e.float().numpy().astype(np.float32)
            if not prefix:
                print(i18n.t("make_query.build.group_labels", name=f"{g['name']:<10}", n=len(g['labels'])) + (i18n.t("make_query.build.gate") if g.get("gate") else f"target={g['target']}"))
        if prefix and spec["groups"]:
            dim = arrays[prefix + spec["groups"][0]["name"] + "_emb"].shape[1]
            print(i18n.t("make_query.build.extra_layer", name=str(name), dim=str(dim)))
        elif not spec["groups"]:
            print(i18n.t("make_query.build.no_groups"))
    for name, ag in (spec.get("aux_groups") or {}).items():          # auxiliary groups: the approved candidate's text vectors are stored as-is (no recomputation — same as the offline evaluation)
        if ag.get("text_emb"):
            arrays[f"aux_{name}_emb"] = np.asarray(ag["text_emb"], np.float32)
    if detector_owl:                                                  # open-vocabulary base detector: pack sentences → embeddings from the same OWL text tower
        prompts, ptypes = detector_prompts(spec)
        if detector_owl in loaded:
            model, proc = loaded[detector_owl]
        else:
            model = AutoModel.from_pretrained(detector_owl, dtype=torch.float32).eval()
            proc = AutoProcessor.from_pretrained(detector_owl)
        t = proc(text=[prompts], return_tensors="pt")
        t = {k: (v[0] if v.dim() == 3 else v) for k, v in t.items() if k in ("input_ids", "attention_mask")}
        with torch.no_grad():
            e = torch.nn.functional.normalize(_feat(model.get_text_features(**t)), dim=-1)
        arrays["detector_query_embeds"] = e.float().numpy().astype(np.float32)          # [Q,512]
        spec = {**spec, "detector_queries": {"model": detector_owl, "prompts": prompts, "types": ptypes}}
        print(i18n.t("make_query.build.detector_prompts", model=str(detector_owl), n=len(prompts)) + "; ".join(f"{p}→{t}" for p, t in zip(prompts, ptypes)))
    spec = {**spec, "models": {"primary": spec["model"], "extra": [h for _, h in extra_models]}}
    if "edge" in spec:
        from compile_query import device_edge                         # the device's default scene sentence (compile_query.device_edge — no model needed)
        spec["edge"] = device_edge(spec["edge"])                      # the key keeps its place
    arrays["meta"] = np.array(json.dumps(spec, ensure_ascii=False))
    return arrays


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    import domains                                   # an example under scenarios/ (…/queries/*.json) is read with the words of the server's language
    spec = domains.read_json(args.spec)
    arrays = build(spec)
    np.savez(args.out, **arrays)
    print(f"✓ {args.out}  (model={spec['model']}, query_id={spec['query_id']})")
