"""
Layer combination policy — how the verdict of a conditional extra layer (verifier etc.) is merged with the previous verdict (used by search_inference)

The `combine` block of a manifest layer:
  {"policy": "replace"}                                  overwrite everything with the new layer verdict (default, when there is no combine)
  {"policy": "groups", "groups_from_layer": ["gender"]}  overwrite only the groups where the new layer was more accurate in the quantitative evaluation (default setting 2026-09-05)
  {"policy": "avg", "weight": 0.5}                       per-group weighted average of probabilities (weight = share of the new layer). The label is the one with the larger weighted probability
  {"policy": "vote"}                                     per-group majority vote (meaningful with 3 or more layers; on a tie, the last (more accurate) layer)
Without `policy`, groups_from_layer present means groups, and neither present means replace (compatibility with old manifests).
hits/matched/score are recomputed from the combined groups according to the rule (min_groups/min_prob). No dependencies. Test: python3 combine_policy.py
"""
from __future__ import annotations
from collections import Counter

POLICIES = ("replace", "groups", "avg", "vote")


def policy_of(comb: dict | None) -> str:
    if not comb:
        return "replace"
    p = comb.get("policy")
    if p in POLICIES:
        return p
    return "groups" if comb.get("groups_from_layer") else "replace"


def describe(comb: dict | None) -> str:
    p = policy_of(comb)
    if p == "groups":
        return "groups " + ",".join(comb.get("groups_from_layer") or [])
    if p == "avg":
        return f"avg w={float((comb or {}).get('weight', 0.5)):.2f}"
    return p


def _hit(g: dict, label: str, tp: float, min_prob: float) -> bool:
    """Match of a combined group: normally label == target; for a negated condition (negate), label != target (target_prob is the probability of 'not')."""
    return bool((label != g["target"]) if g.get("negate") else (label == g["target"])) and tp >= min_prob


def _finish(groups: dict, rule: dict, obj_type=None) -> dict:
    hits = sum(1 for v in groups.values() if v["hit"])
    n = max(len(groups), 1)
    return {"groups": groups, "hits": hits, "matched": hits >= rule["min_groups"],
            "score": round(sum(v["target_prob"] for v in groups.values()) / n, 3),
            **({"type": obj_type} if obj_type else {})}


def combine(r_prev: dict, r_new: dict, comb: dict | None, rule: dict) -> dict:
    """r_prev: the combined verdict of the previous layer(s), r_new: the new layer verdict, rule: {"min_groups", "min_prob"} (per target type)"""
    p = policy_of(comb)
    obj_type = r_prev.get("type") or r_new.get("type")
    if p == "replace":
        return {**r_new, **({"type": obj_type} if obj_type else {})}
    groups = dict(r_prev["groups"])
    if p == "groups":
        for g in comb.get("groups_from_layer") or []:
            if g in r_new["groups"]:
                groups[g] = r_new["groups"][g]
        return _finish(groups, rule, obj_type)
    min_prob = rule["min_prob"]
    if p == "avg":
        w = min(max(float(comb.get("weight", 0.5)), 0.0), 1.0)
        for g, a in r_prev["groups"].items():
            b = r_new["groups"].get(g)
            if not b:
                continue
            tp = (1 - w) * a["target_prob"] + w * b["target_prob"]
            if a["label"] == b["label"]:
                label, prob = a["label"], (1 - w) * a["prob"] + w * b["prob"]
            else:                                          # if the labels disagree, the one with the larger weighted probability
                pa, pb = (1 - w) * a["prob"], w * b["prob"]
                label, prob = (a["label"], pa) if pa >= pb else (b["label"], pb)
            groups[g] = {**a, "label": label, "prob": round(prob, 3), "target_prob": round(tp, 3),
                         "hit": _hit(a, label, tp, min_prob)}
        return _finish(groups, rule, obj_type)
    # vote — appends the vote history (votes) of the previous combined result (a real majority vote with 3 or more layers)
    for g, a in r_prev["groups"].items():
        b = r_new["groups"].get(g)
        if not b:
            continue
        votes = list(a.get("votes") or [[a["label"], a["prob"], a["target_prob"]]]) + [[b["label"], b["prob"], b["target_prob"]]]
        counts = Counter(v[0] for v in votes)
        top = max(counts.values())
        cands = [lb for lb, c in counts.items() if c == top]
        label = b["label"] if b["label"] in cands else max(cands, key=lambda lb: max(v[1] for v in votes if v[0] == lb))
        tp = sum(v[2] for v in votes) / len(votes)
        prob = sum(v[1] for v in votes if v[0] == label) / max(1, sum(1 for v in votes if v[0] == label))
        groups[g] = {**a, "label": label, "prob": round(prob, 3), "target_prob": round(tp, 3),
                     "hit": _hit(a, label, tp, min_prob), "votes": votes}
    return _finish(groups, rule, obj_type)


if __name__ == "__main__":
    rule = {"min_groups": 2, "min_prob": 0.45}
    G = lambda label, prob, tp, target="man": {"label": label, "prob": prob, "target": target, "target_prob": tp, "hit": label == target and tp >= 0.45}
    prev = {"groups": {"gender": G("man", 0.60, 0.60), "headwear": G("a cap", 0.70, 0.70, "a cap")}, "hits": 2, "matched": True, "score": 0.65, "type": "person"}
    new = {"groups": {"gender": G("woman", 0.80, 0.20), "headwear": G("a cap", 0.90, 0.90, "a cap")}, "hits": 1, "matched": False, "score": 0.55}
    assert policy_of(None) == "replace" and policy_of({"groups_from_layer": ["gender"]}) == "groups" and policy_of({"policy": "avg"}) == "avg"
    r = combine(prev, new, None, rule); assert r["matched"] is False and r["type"] == "person"                        # replace: the new verdict as is
    r = combine(prev, new, {"groups_from_layer": ["headwear"]}, rule); assert r["matched"] and r["groups"]["gender"]["label"] == "man" and r["groups"]["headwear"]["prob"] == 0.90
    r = combine(prev, new, {"policy": "avg", "weight": 0.5}, rule)
    assert r["groups"]["gender"]["label"] == "woman" and r["groups"]["gender"]["target_prob"] == 0.40 and not r["groups"]["gender"]["hit"] and r["hits"] == 1 and not r["matched"]
    r = combine(prev, new, {"policy": "avg", "weight": 0.2}, rule)
    assert r["groups"]["gender"]["label"] == "man" and r["groups"]["gender"]["target_prob"] == 0.52 and r["matched"]   # a low new-layer weight keeps the previous one
    r = combine(prev, new, {"policy": "vote"}, rule)
    assert r["groups"]["gender"]["label"] == "woman" and len(r["groups"]["gender"]["votes"]) == 2                      # two-layer tie → the new layer
    third = {"groups": {"gender": G("man", 0.9, 0.9), "headwear": G("a cap", 0.9, 0.9, "a cap")}, "hits": 2, "matched": True, "score": 0.9}
    r3 = combine(r, third, {"policy": "vote"}, rule)
    assert r3["groups"]["gender"]["label"] == "man" and len(r3["groups"]["gender"]["votes"]) == 3 and r3["matched"]      # three-layer majority: man 2:1
    # negated condition (2026-09-26): match if it is 'not' a helmet — even if the two layers disagree on hat/bare head, a high target_prob (probability of not) means a match
    N = lambda label, prob, tp: {"label": label, "prob": prob, "target": "a helmet", "target_prob": tp, "negate": True, "hit": label != "a helmet" and tp >= 0.45}
    rn = combine({"groups": {"headwear": N("a hat or cap", 0.6, 0.8)}, "hits": 1, "matched": True, "score": 0.8},
                 {"groups": {"headwear": N("no hat, bare head", 0.7, 0.9)}, "hits": 1, "matched": True, "score": 0.9},
                 {"policy": "avg", "weight": 0.5}, {"min_groups": 1, "min_prob": 0.45})
    assert rn["matched"] and rn["groups"]["headwear"]["target_prob"] == 0.85
    rh = combine({"groups": {"headwear": N("a helmet", 0.8, 0.2)}, "hits": 0, "matched": False, "score": 0.2},
                 {"groups": {"headwear": N("a helmet", 0.9, 0.1)}, "hits": 0, "matched": False, "score": 0.1},
                 {"policy": "vote"}, {"min_groups": 1, "min_prob": 0.45})
    assert not rh["matched"]                                                                                           # a helmet means no match
    print("✓ combine_policy self-test passed:", describe({"groups_from_layer": ["gender"]}), "|", describe({"policy": "avg"}), "|", describe({"policy": "vote"}))
