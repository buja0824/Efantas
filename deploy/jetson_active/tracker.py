"""
IoU tracker + verdict cache (the part that turns search_inference's per-frame verdict cap into 'per-track verdicts')

Each frame, detection bboxes are attached to existing tracks by IoU (greedy); unattached detections become new tracks, and tracks unseen for TTL frames
are dropped. Each track holds its last attribute verdict (result) and the frames elapsed since that verdict — each frame the runner newly judges at most N,
in the order "tracks with no verdict yet → tracks past the re-judgment interval", and uses the cache as-is for the rest.
The same person is not fed to CLIP again every frame, so every target on screen gets a label while CLIP calls go down.

No dependencies (not even numpy). Test: python3 tracker.py
"""
from __future__ import annotations


def iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    iw = max(0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    if inter <= 0:
        return 0.0
    return inter / ((ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter)


class Track:
    __slots__ = ("id", "det", "last_seen", "born", "result", "judged_at", "n_judged", "reported", "last_matched", "best", "hist",
                 "riding_model", "riding_p", "riding_at", "state_margin", "aux")   # auxiliary group riding: model verdict True/False/None(abstain), p(riding), verdict frame, confidence for report priority

    def __init__(self, tid: int, det: dict, frame: int):
        self.id, self.det, self.last_seen, self.born = tid, det, frame, frame
        self.result = None        # last attribute verdict (clip_matcher.match result)
        self.judged_at = -1       # frame of the last verdict
        self.n_judged = 0
        self.reported = False     # whether a report has been issued for this track (prevents repeat reports of the same person)
        self.last_matched = -1    # frame of the last 'match' verdict (relation verdicts: kept even if the last verdict overlapping a vehicle wavers)
        self.best = None          # highest-scoring match verdict (for reports)
        self.hist = []            # matched history of recent verdicts (multi-view confirmation: offline, 2 of the last 3 must match to report)
        self.riding_model, self.riding_p, self.riding_at, self.state_margin = None, None, -1, 1.0
        self.aux = None          # auxiliary group verdicts {name: {model, p, at}} — riding is also written to the fields above

    def mark(self, result: dict, frame: int):
        """Records a verdict. On a match, updates last_matched/best."""
        self.result, self.judged_at, self.n_judged = result, frame, self.n_judged + 1
        self.hist = (self.hist + [bool(result.get("matched"))])[-5:]
        if result.get("matched"):
            self.last_matched = frame
            if self.best is None or result.get("score", 0) >= self.best.get("score", 0):
                self.best = result                              # of several views, the highest-scoring verdict is used in the report

    def confirmed(self, n: int = 1, k: int = 3) -> bool:
        """At least n matches among the last k verdicts (with n=1 only this verdict matters)"""
        if n <= 1:
            return bool(self.result and self.result.get("matched"))
        return sum(self.hist[-k:]) >= n

    def recently_matched(self, frame: int, window: int) -> bool:
        """Is it a match now, or was there a match verdict within the last window frames."""
        return bool(self.result and self.result.get("matched")) or (0 <= self.last_matched and frame - self.last_matched <= window)

    @property
    def bbox(self):
        return self.det["bbox"]

    def area(self) -> int:
        x1, y1, x2, y2 = self.bbox
        return max(0, x2 - x1) * max(0, y2 - y1)


class IouTracker:
    def __init__(self, iou_thresh: float = 0.5, ttl: int = 15):
        self.iou_thresh, self.ttl = iou_thresh, ttl
        self.tracks: list[Track] = []
        self.dropped: list[Track] = []
        self._next, self.frame = 1, 0

    def update(self, dets: list[dict]) -> list[Track]:
        """Updates tracks from the detection list. Returns: only the tracks seen this frame (linked to a detection)."""
        self.frame += 1
        pairs = []
        for ti, t in enumerate(self.tracks):
            for di, d in enumerate(dets):
                if t.det.get("type") != d.get("type"):    # compound query: rider (person) and motorbike (vehicle) boxes are different tracks even with high IoU (2026-09-06 real-footage bug)
                    continue
                v = iou(t.bbox, d["bbox"])
                if v >= self.iou_thresh:
                    pairs.append((v, ti, di))
        pairs.sort(reverse=True)
        used_t, used_d, seen = set(), set(), []
        for v, ti, di in pairs:                       # greedy: pairs with the largest IoU first
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti); used_d.add(di)
            t = self.tracks[ti]
            t.det, t.last_seen = dets[di], self.frame
            seen.append(t)
        for di, d in enumerate(dets):
            if di not in used_d:
                t = Track(self._next, d, self.frame); self._next += 1
                self.tracks.append(t); seen.append(t)
        self.dropped = [t for t in self.tracks if self.frame - t.last_seen > self.ttl]   # tracks that disappeared this frame (for boarding verdicts)
        self.tracks = [t for t in self.tracks if self.frame - t.last_seen <= self.ttl]
        return seen

    def pick_for_judgment(self, seen: list[Track], max_n: int, rejudge_every: int) -> list[Track]:
        """Tracks to judge anew: those without a verdict (largest first) → those past the re-judgment interval (oldest first). At most max_n."""
        fresh = sorted([t for t in seen if t.result is None], key=lambda t: -t.area())
        stale = sorted([t for t in seen if t.result is not None and self.frame - t.judged_at >= rejudge_every],
                       key=lambda t: t.judged_at)
        return (fresh + stale)[:max_n]

    def stats(self) -> dict:
        return {"tracks": len(self.tracks), "next_id": self._next}


def report_candidates(tracks: list, confirm_n: int = 1, by_score: bool = True) -> list:
    """Report candidate tracks: those with a match verdict, not yet reported, that passed multi-view confirmation (confirm_n).
    With by_score, highest score first (best verdict first) — with several candidates at the same time, the surest ones are reported first (2026-09-26)."""
    c = [t for t in tracks if t.result is not None and t.result.get("matched") and not t.reported and t.confirmed(confirm_n)]
    if by_score:
        c.sort(key=lambda t: -float((t.best or t.result).get("score") or 0.0))
    return c


if __name__ == "__main__":
    tr = IouTracker(0.5, ttl=3)
    a = {"bbox": [0, 0, 100, 200]}; b = {"bbox": [500, 0, 600, 200]}
    s1 = tr.update([a, b]); assert [t.id for t in s1] == [1, 2]
    a2 = {"bbox": [10, 5, 110, 205]}                         # moved slightly → same track
    s2 = tr.update([a2]); assert [t.id for t in s2] == [1] and s2[0].bbox == a2["bbox"]
    pick = tr.pick_for_judgment(s2, 3, 30); assert [t.id for t in pick] == [1]
    s2[0].mark({"matched": False}, tr.frame)
    assert tr.pick_for_judgment(s2, 3, 30) == []             # just judged → not due for re-judgment
    # different types are different tracks even when overlapping (rider ∧ motorbike — the bug in 9/6 Vietnam road footage where a person track inherited a vehicle verdict)
    tr2 = IouTracker(0.5, ttl=3)
    v = {"bbox": [0, 100, 100, 300], "type": "vehicle"}
    sv = tr2.update([v]); sv[0].mark({"matched": True, "groups": {"body_type": {}}}, tr2.frame)
    r = {"bbox": [5, 95, 105, 305], "type": "person"}       # almost the same box, but a person
    sr = tr2.update([r, v])
    by = {t.det["type"]: t for t in sr}
    assert by["vehicle"].id == 1 and by["person"].id == 2 and by["person"].result is None
    for _ in range(3):
        tr.update([a2])
    assert len(tr.tracks) == 1                               # track 2 removed for exceeding TTL
    for _ in range(30):
        tr.update([a2])
    assert [t.id for t in tr.pick_for_judgment(tr.update([a2]), 3, 30)] == [1]   # re-judgment interval reached
    c = {"bbox": [300, 300, 400, 500]}
    seen = tr.update([a2, c]); pick = tr.pick_for_judgment(seen, 1, 30)
    assert pick[0].result is None and pick[0].bbox == c["bbox"]                 # a new track comes before re-judgment
    t = tr.tracks[0]; t.mark({"matched": True, "score": 0.8}, tr.frame); t.mark({"matched": False}, tr.frame + 10)
    assert t.recently_matched(tr.frame + 20, 30) and not t.recently_matched(tr.frame + 50, 30) and t.best["score"] == 0.8
    t2 = Track(9, {"bbox": [0, 0, 10, 10]}, 0)
    t2.mark({"matched": True, "score": 0.6}, 1); assert t2.confirmed(1) and not t2.confirmed(2)
    t2.mark({"matched": False, "score": 0.2}, 2); t2.mark({"matched": True, "score": 0.9}, 3)
    assert t2.confirmed(2) and t2.best["score"] == 0.9 and t2.hist == [True, False, True]   # 2 of the last 3 + highest-score report
    # report candidates (2026-09-26): by score, reported tracks excluded, tracks that waited remain candidates in the next frame
    tr3 = IouTracker(0.5, ttl=5)
    ta, tb, tc = tr3.update([{"bbox": [0, 0, 50, 100]}, {"bbox": [200, 0, 250, 100]}, {"bbox": [400, 0, 450, 100]}])
    ta.mark({"matched": True, "score": 0.7}, tr3.frame); tb.mark({"matched": True, "score": 0.9}, tr3.frame)
    tc.mark({"matched": False, "score": 0.3}, tr3.frame)
    assert [t.id for t in report_candidates([ta, tb, tc])] == [tb.id, ta.id]            # the higher-scoring B first, the non-matching C excluded
    tb.reported = True
    seen3 = tr3.update([{"bbox": [1, 0, 51, 100]}, {"bbox": [201, 0, 251, 100]}])      # next frame: A is not re-judged (cache)
    assert tr3.pick_for_judgment(seen3, 3, 30) == [] and [t.id for t in report_candidates(seen3)] == [ta.id]   # still a candidate
    # interval simulation: the 15-second channel approach cannot report a real target within 15 seconds after one false positive, the track approach (3 seconds) can
    def simulate(gap, events):
        last, out = float("-inf"), []
        for t_now, cands in events:
            if cands and t_now - last >= gap:
                last = t_now; out.append(cands[0])
        return out
    ev = [(0.0, ["false_truck"]), (2.0, ["taxi1"]), (4.0, ["taxi1"]), (8.0, ["taxi2"]), (20.0, ["taxi3"])]
    assert simulate(15.0, ev) == ["false_truck", "taxi3"] and simulate(3.0, ev) == ["false_truck", "taxi1", "taxi2", "taxi3"]
    print("✓ tracker self-test passed")
