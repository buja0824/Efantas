"""The parts of query spec conversion that need no model (2026-10-09) — split out of make_query (which imports torch·transformers at import time).
The operations server uses them for previews, and they let the server start even when the app test double imitates make_query."""
from __future__ import annotations


# head-visible gate (2026-09-26): head-region attributes (hats·helmets etc.) are judged only for targets whose head is visible.
# in first-person video, when the camera wearer's arms·gloves·legs were detected as a 'person', the top 35% crop was judged for hats and produced false positives (21 of 23 in act 1).
# the sentences were chosen with 300 PA-100K head images·28 act-1 alarms (IR_Benchmark_2026-09-25/fix_eval/head_gate_eval.json, candidate E @0.5:
# 94% of pedestrian heads pass, 16/23 act-1 false positives removed, 2/2 true positives kept). It is not a verdict group — it does not count toward matches·scores.
HEAD_GATE_VISIBLE = ["a person's head", "a person's head wearing a hood or a hat", "the head and shoulders of a person",
                     "a person's head wearing a helmet", "the back of a person's head and hood"]
HEAD_GATE_HIDDEN = ["a close-up of a hand or an arm", "a close-up of a gloved hand", "a close-up of legs, knees or feet",
                    "a close-up of shoes or boots", "a close-up of a tool", "the ground, concrete or grass"]
HEAD_GATE_MIN = 0.5


def add_head_gate(spec: dict) -> dict:
    """A copy of a query with head-region groups, with the gate group `_head_visible` added. Unchanged if spec["head_gate"] is False."""
    if spec.get("head_gate") is False or not any(g.get("region") == "head" for g in spec.get("groups") or []):
        return spec
    if any(g.get("gate") for g in spec["groups"]):
        return spec
    gate = {"name": "_head_visible", "region": "head", "template": "{}", "labels": HEAD_GATE_VISIBLE + HEAD_GATE_HIDDEN,
            "target": HEAD_GATE_VISIBLE[0], "gate": {"kind": "head_visible", "visible": HEAD_GATE_VISIBLE, "min_prob": HEAD_GATE_MIN}}
    out = {**spec, "groups": list(spec["groups"]) + [gate]}
    if spec.get("target_type") == "compound":                 # only to targets that have head groups
        out["targets"] = [({**t, "groups": list(t["groups"]) + [gate]} if any(g.get("region") == "head" for g in t.get("groups") or []) else t)
                          for t in spec.get("targets") or []]
    return out
