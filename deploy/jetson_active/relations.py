"""
relations.py — 2D spatial relation geometry for compound queries (pure Python, no dependencies).

Split out so that the functions search_inference.py uses at run time and those trace_replay.py uses for offline replay are **the same code**,
so that replay reproduces the live reports. Changing a formula here applies to both live and replay at once.

  spatial(pb, vb, frame_w) → (inside, near)
  riding(pb, vehicles, frame_w) → whether a person is 'riding' some vehicle (inside, or a rider on a two-wheeler)
"""
import texts

TWO_WHEELERS = {"motorbike", "motorcycle", "bicycle", "scooter", "moped"}

# ── report priority policy (keep the cooldown, report candidate pairs sorted by priority) ──
# the keys are domain-independent tracking-state features. Which keys to use in which order is written by the LLM into report_policy of the query spec (compile_query),
# and changed during operation via /api/search/policy · MCP set_report_policy. Live (search_inference) and replay (trace_replay) use the same function.
REPORT_PRIORITY_KEYS = {
    "state_margin": texts.t("relations.priority.state_margin"),
    "recent_match": texts.t("relations.priority.recent_match"),
    "size": texts.t("relations.priority.size"),
    "track_age": texts.t("relations.priority.track_age"),
    "object_class_order": texts.t("relations.priority.object_class_order"),
    "proximity": texts.t("relations.priority.proximity"),
}
DEFAULT_REPORT_POLICY = {"priority": ["state_margin", "recent_match", "size", "track_age"], "object_class_order": []}
LEGACY_REPORT_POLICY = {"priority": [], "object_class_order": []}       # no sorting = discovery order (replay compatibility for old sessions without a policy)


def h_gap(pb, vb) -> float:
    """Horizontal gap between two boxes (0 if they overlap)"""
    return max(vb[0] - pb[2], pb[0] - vb[2], 0)


def normalize_policy(policy) -> dict:
    """Drops unknown keys and formats and returns the standard shape. None gives the default policy."""
    if not isinstance(policy, dict):
        return dict(DEFAULT_REPORT_POLICY)
    pri = [k for k in (policy.get("priority") or []) if isinstance(k, str) and k in REPORT_PRIORITY_KEYS]
    order = [c for c in (policy.get("object_class_order") or []) if isinstance(c, str)]
    return {"priority": pri, "object_class_order": order}


def rank_candidates(cands: list, policy: dict | None) -> list:
    """Sorts report candidates lexicographically by the priority keys of the policy (stable sort — discovery order is kept when all keys are equal).
    cands elements: {"subject": {"bbox", "matched" (matched in this frame), "age" (tracked frames), "state_margin" (0~1)},
                     "object": {"bbox", "class"}, "gap": horizontal gap (optional)}  — other keys are kept as is."""
    pol = normalize_policy(policy) if policy is not None else LEGACY_REPORT_POLICY
    keys, order = pol["priority"], pol["object_class_order"]
    if not keys:
        return list(cands)
    def feat(c):
        s, o = c["subject"], c["object"]; out = []
        for k in keys:
            if k == "state_margin": out.append(-float(s.get("state_margin", 0.0)))
            elif k == "recent_match": out.append(0 if s.get("matched") else 1)
            elif k == "size": out.append(-float(s["bbox"][3] - s["bbox"][1]))
            elif k == "track_age": out.append(-int(s.get("age", 0)))
            elif k == "object_class_order": cls = o.get("class"); out.append(order.index(cls) if cls in order else len(order))
            elif k == "proximity": out.append(float(c["gap"]) if c.get("gap") is not None else h_gap(s["bbox"], o["bbox"]))
        return tuple(out)
    return sorted(cands, key=feat)


def spatial(pb, vb, frame_w: int = 0):
    """Relation between person box pb and vehicle box vb. inside: the person center is inside the vehicle box (expanded 10%) — or, as with two-wheelers, the upper body of the rider
    sticks out above the vehicle box (horizontal center inside the vehicle + vertical overlap ≥ 30% of the person height). near: horizontal gap ≤ 0.5 × vehicle width,
    vertical overlap, same ground (the feet of the person within the lower range of the vehicle), close-up shots excluded (vehicle width ≥ 60% of the frame), full containment excluded."""
    px = (pb[0] + pb[2]) / 2; py = (pb[1] + pb[3]) / 2
    vw = max(vb[2] - vb[0], 1); vh = max(vb[3] - vb[1], 1)
    x_in = (vb[0] - 0.1 * vw) <= px <= (vb[2] + 0.1 * vw)
    ph = max(pb[3] - pb[1], 1)
    v_overlap = min(pb[3], vb[3]) - max(pb[1], vb[1])
    inside = x_in and ((vb[1] - 0.1 * vh) <= py <= (vb[3] + 0.1 * vh) or v_overlap >= 0.3 * ph)
    gap = max(vb[0] - pb[2], pb[0] - vb[2], 0)                     # horizontal gap (0 if overlapping)
    vert = v_overlap
    close_up = frame_w > 0 and vw >= 0.6 * frame_w
    same_ground = (vb[1] + 0.3 * vh) <= pb[3] <= (vb[3] + 0.15 * vh)
    contained = pb[0] >= vb[0] - 0.02 * vw and pb[2] <= vb[2] + 0.02 * vw and pb[1] >= vb[1] - 0.02 * vh and pb[3] <= vb[3] + 0.02 * vh
    near = gap <= 0.5 * vw and vert > 0 and same_ground and not close_up and not contained
    return inside, near


def riding(pb, vehicles, frame_w: int = 0, two_wheelers=None) -> bool:
    """vehicles: [(bbox, class_name), ...] — every visible vehicle, judged or not. 'Riding' if inside, or if the horizontal
    center of the person lies within the width of a two-wheeler and the bottom of the person touches the top edge of the two-wheeler (seen on road footage: riders are not pedestrians).

    `two_wheelers`: the set of two-wheeler classes the domain defines (`aux_groups.riding.params.two_wheelers` of the query snapshot).
    None means the module default — keeps the behavior of old queries without a snapshot."""
    tw = set(two_wheelers) if two_wheelers else TWO_WHEELERS
    px = (pb[0] + pb[2]) / 2; ph = max(pb[3] - pb[1], 1)
    for vb, cls in vehicles:
        inside, _ = spatial(pb, vb, frame_w)
        if inside:
            return True
        if cls in tw:
            vw = max(vb[2] - vb[0], 1)
            if (vb[0] - 0.15 * vw) <= px <= (vb[2] + 0.15 * vw) and pb[1] < vb[1] <= pb[3] + 0.1 * ph:
                return True
    return False


if __name__ == "__main__":
    assert riding([490, 172, 525, 215], [([488, 210, 535, 255], "motorbike")], 640) is True      # a rider on their own motorbike
    assert riding([180, 180, 200, 220], [([0, 175, 165, 260], "car")], 640) is False              # a pedestrian next to a car
    assert riding([60, 190, 80, 230], [([50, 200, 95, 240], "motorbike")], 640) is True            # a rider in the next lane (inside)
    # the domain can define the two-wheeler list — not in the list means not 'riding'
    assert riding([490, 172, 525, 215], [([488, 210, 535, 255], "motorbike")], 640, two_wheelers=["bicycle"]) is False
    assert riding([490, 172, 525, 215], [([488, 210, 535, 255], "e_scooter")], 640, two_wheelers=["e_scooter"]) is True
    assert riding([490, 172, 525, 215], [([488, 210, 535, 255], "motorbike")], 640, two_wheelers=None) is True   # old behavior
    assert riding([300, 100, 320, 150], [([100, 160, 200, 200], "motorbike")], 640) is False       # a two-wheeler far away
    i, n = spatial([180, 180, 200, 220], [0, 175, 165, 260], 640)
    assert (i, n) == (False, True)                                                                  # next to a car = near
    # report priority: the default policy is state_margin > recent_match > size > track_age; no policy (LEGACY) is discovery order
    c1 = {"subject": {"bbox": [0, 0, 10, 40], "matched": False, "age": 50, "state_margin": 1.0}, "object": {"bbox": [12, 0, 40, 40], "class": "car"}}
    c2 = {"subject": {"bbox": [0, 0, 10, 80], "matched": True, "age": 5, "state_margin": 1.0}, "object": {"bbox": [12, 0, 40, 80], "class": "bus"}}
    c3 = {"subject": {"bbox": [0, 0, 10, 90], "matched": True, "age": 5, "state_margin": 0.2}, "object": {"bbox": [12, 0, 40, 80], "class": "truck"}}
    assert [c["object"]["class"] for c in rank_candidates([c1, c2, c3], DEFAULT_REPORT_POLICY)] == ["bus", "car", "truck"]
    assert [c["object"]["class"] for c in rank_candidates([c1, c2, c3], None)] == ["car", "bus", "truck"]
    assert [c["object"]["class"] for c in rank_candidates([c1, c2, c3], {"priority": ["object_class_order"], "object_class_order": ["truck", "bus"]})] == ["truck", "bus", "car"]
    assert normalize_policy({"priority": ["size", "bogus"], "object_class_order": ["car"]}) == {"priority": ["size"], "object_class_order": ["car"]}
    print("✓ relations self-test passed (geometry + report priority)")
