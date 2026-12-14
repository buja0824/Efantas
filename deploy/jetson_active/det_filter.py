"""
Detection post-processing — group box suppression (2026-09-26)

When cars are bunched together, the open-vocabulary detector (OWLv2) wraps several of them in one box and outputs it as one vehicle (a night street test: 7 of 17 white-sedan alarms).
Judging attributes (color · car type) on that box gives a match even if only one white car is inside, and the reported position is inaccurate.

Rule: a box that **contains 2 or more other boxes** of the same target type is treated as a group and dropped.
  'contains' = at least inside (default 70%) of the area of the small box lies within the big box, and the small box is at most max_ratio (default 60%) of the area of the big box.
The individual boxes inside stay, so no target is lost. A group with at most 1 individual box detected inside cannot be caught by this rule.
No dependencies. Test: python3 det_filter.py
"""
from __future__ import annotations


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inter(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _iou(a, b) -> float:
    i = _inter(a, b)
    return i / max(_area(a) + _area(b) - i, 1e-9)


def _union_cover(container, members, grid: int = 24) -> float:
    """The fraction of container covered by members (grid sampling — an approximation without dependencies)."""
    x1, y1, x2, y2 = container
    if x2 <= x1 or y2 <= y1:
        return 0.0
    hit = 0
    for gy in range(grid):
        py = y1 + (gy + 0.5) * (y2 - y1) / grid
        for gx in range(grid):
            px = x1 + (gx + 0.5) * (x2 - x1) / grid
            if any(m[0] <= px <= m[2] and m[1] <= py <= m[3] for m in members):
                hit += 1
    return hit / float(grid * grid)


def suppress_group_boxes(dets: list, inside: float = 0.7, min_ratio: float = 0.12, max_ratio: float = 0.6,
                         min_members: int = 2, max_member_iou: float = 0.3, min_cover: float = 0.5) -> tuple[list, list]:
    """Returns (detections to keep, group boxes dropped). dets: [{"bbox": [x1,y1,x2,y2], "type": ..., ...}]
    Group = boxes of the same type at **individual-target size** (min_ratio~max_ratio of the area of the big box) lie inside it by at least inside, among them
    at least min_members barely overlap each other (IoU < max_member_iou), and those boxes cover at least min_cover of the big box.
    OWLv2 sometimes outputs parts such as wheels or windows of a single car as separate small boxes — the ratio lower bound and the cover condition exclude that case
    (verified on 149 frames of a street recording: the first rule without these conditions also dropped normal single-car boxes)."""
    drop = set()
    for i, d in enumerate(dets):
        A = _area(d["bbox"])
        if A <= 0:
            continue
        mem = []
        for j, e in enumerate(dets):
            if i == j or e.get("type") != d.get("type"):
                continue
            a = _area(e["bbox"])
            if not (min_ratio * A <= a <= max_ratio * A):
                continue
            if _inter(d["bbox"], e["bbox"]) >= inside * a and all(_iou(e["bbox"], m) < max_member_iou for m in mem):
                mem.append(e["bbox"])
        if len(mem) >= min_members and _union_cover(d["bbox"], mem) >= min_cover:
            drop.add(i)
    return [d for i, d in enumerate(dets) if i not in drop], [d for i, d in enumerate(dets) if i in drop]


if __name__ == "__main__":
    V = lambda b: {"bbox": b, "type": "vehicle"}
    grp, c1, c2, far = V([0, 0, 400, 200]), V([10, 20, 150, 180]), V([200, 30, 380, 190]), V([600, 0, 700, 100])
    keep, dropped = suppress_group_boxes([grp, c1, c2, far])
    assert dropped == [grp] and keep == [c1, c2, far]                         # only the box containing two cars is dropped
    keep, dropped = suppress_group_boxes([grp, c1, far])
    assert dropped == [] and len(keep) == 3                                   # containing only one car, it is kept (it may be an individual box)
    p1, p2 = {"bbox": [20, 20, 60, 180], "type": "person"}, {"bbox": [220, 20, 260, 180], "type": "person"}
    keep, dropped = suppress_group_boxes([grp, p1, p2])
    assert dropped == [] and len(keep) == 3                                   # other types (people in the car) are not counted
    big, near = V([0, 0, 400, 200]), V([0, 0, 380, 190])
    keep, dropped = suppress_group_boxes([big, near, V([10, 10, 370, 185])])
    assert dropped == []                                                      # an overlap of nearly the same size (duplicate box) is not a group (ratio limit)
    car, wheel1, wheel2, window = V([100, 100, 400, 300]), V([120, 250, 170, 300]), V([330, 250, 380, 300]), V([150, 110, 350, 180])
    keep, dropped = suppress_group_boxes([car, wheel1, wheel2, window])
    assert dropped == []                                                      # part boxes inside a single car (wheels, windows) are not a group
    print("✓ det_filter self-test passed")
