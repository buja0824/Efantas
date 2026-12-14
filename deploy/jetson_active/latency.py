"""
Latency measurement — collecting · summarizing · saving frame processing latency

Before the refactoring, SafetyPipeline mixed 3 deques + _lat_snapshot +
_latency_report. The measurement responsibility is split out into this module.

Log field contract ("latency" in safety_alerts.jsonl — do not change):
  model_a_ms, model_b_ms, e2e_ms,
  avg_model_a_ms, avg_model_b_ms, avg_e2e_ms, fps_est
"""
import time
from collections import deque
from pathlib import Path
import texts


class FpsMeter:
    """FPS measurement in 1-second windows.

    Before the refactoring, the verbose output and the screen overlay shared the same counter,
    but only the overlay (_draw_fps) reset it, so with --no-display the verbose FPS
    was shown as a 'cumulative average' — a bug. Fixed by measuring in one place.
    """

    def __init__(self):
        self._count = 0
        self._t = time.monotonic()   # monotonic clock, unaffected by NTP time jumps
        self.value = 0.0             # FPS of the latest 1-second window

    def tick(self):
        self._count += 1
        now = time.monotonic()
        elapsed = now - self._t
        if elapsed >= 1.0:
            self.value = self._count / elapsed
            self._count = 0
            self._t = now


class LatencyTracker:
    """Per-model/E2E latency collection + snapshot for logs + session summary report"""

    def __init__(self, maxlen: int = 2000):
        self.a   = deque(maxlen=maxlen)   # Model A inference ms
        self.b   = deque(maxlen=maxlen)   # Model B inference ms (only frames where it ran)
        self.e2e = deque(maxlen=maxlen)   # total frame processing ms

    def record(self, ms_a: float, ms_b: float, ms_e2e: float):
        # 0 means 'that model did not run on this frame' — including it in the stats
        # would pollute the A average with 0.0 ms in Model B-only mode
        if ms_a > 0:
            self.a.append(ms_a)
        if ms_b > 0:
            self.b.append(ms_b)
        self.e2e.append(ms_e2e)

    @staticmethod
    def _avg(d) -> float | None:
        return round(sum(d) / len(d), 1) if d else None

    def snapshot(self, ms_a: float, ms_b: float, ms_e2e: float) -> dict:
        """Latency info for the log — current frame values + cumulative averages (keeps the field contract)"""
        avg_e2e = self._avg(self.e2e)
        return {
            "model_a_ms":     round(ms_a, 1),
            "model_b_ms":     round(ms_b, 1),
            "e2e_ms":         round(ms_e2e, 1),
            "avg_model_a_ms": self._avg(self.a),
            "avg_model_b_ms": self._avg(self.b),
            "avg_e2e_ms":     avg_e2e,
            "fps_est":        round(1000 / avg_e2e, 1) if avg_e2e else None,
        }

    def report_lines(self) -> list[str]:
        """Session summary (mean/p50/p95) — format shared by terminal · file"""
        def stat(name, data):
            if not data:
                return texts.t("latency.no_data", name=f"{name:<22}")
            s = sorted(data)
            p50 = s[len(s) // 2]
            p95 = s[min(int(len(s) * 0.95), len(s) - 1)]
            return (texts.t("latency.stat", name=f"{name:<22}", avg=f"{sum(s)/len(s):6.1f}", p50=f"{p50:6.1f}", p95=f"{p95:6.1f}", count=len(s)))

        lines = [texts.t("latency.title"),
                 stat("Model A (Person)", self.a),
                 stat("Model B (Safety)", self.b),
                 stat(texts.t("latency.e2e"), self.e2e)]
        if self.e2e:
            avg = sum(self.e2e) / len(self.e2e)
            lines.append(f"  {texts.t('latency.max_fps'):<22} {1000/max(avg, 1e-6):.1f}")
        return lines

    def save_report(self, path: Path) -> bool:
        """Append the session summary to a file (for performance reports)"""
        try:
            with path.open("a", encoding="utf-8") as f:
                f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] session end\n"
                        + "\n".join(self.report_lines()) + "\n")
            return True
        except OSError:
            return False


class LayerStats:
    """Per-layer call measurement — `layer_stats` of the monitor stats.

    On every call, `calls`·`ms_last`·`last_called_at` are updated immediately, while `calls_window`·`ms_avg_window` are fixed to the values of a window **when the window (window seconds)
    closes**. A window closes not only on calls but **also on publishing (public)** — so the old window of a layer whose calls stopped does not linger. All calls of the open window
    lie within [t0, t0+window) (a later call would have closed the window), so if the window age exceeds 2·window at publishing time,
    the call count of the 'last completed window' is 0.
    """

    def __init__(self, window: float = 2.0, clock=time.time):
        self.window, self._clock, self._st = float(window), clock, {}

    def _rotate(self, st: dict, now: float):
        span = now - st["_w_t0"]
        if span < self.window:
            return
        if span >= 2 * self.window or st["_w_calls"] == 0:
            st["calls_window"], st["ms_avg_window"] = 0, None
        else:
            st["calls_window"] = st["_w_calls"]
            st["ms_avg_window"] = round(st["_w_ms"] / st["_w_calls"], 1)
        st["window_closed_at"] = round(now, 3)
        st["_w_t0"], st["_w_calls"], st["_w_ms"] = now, 0, 0.0

    def record(self, name: str, ms: float):
        now = self._clock()
        st = self._st.setdefault(name, {"calls": 0, "ms_last": 0.0, "calls_window": 0, "ms_avg_window": None,
                                        "last_called_at": None, "window_closed_at": None,
                                        "_w_t0": now, "_w_calls": 0, "_w_ms": 0.0})
        self._rotate(st, now)                                    # close the window first — this call belongs to the new window
        st["calls"] += 1; st["ms_last"] = round(ms, 1); st["last_called_at"] = round(now, 3)
        st["_w_calls"] += 1; st["_w_ms"] += ms

    def public(self) -> dict:
        now = self._clock()
        out = {}
        for n, st in self._st.items():
            self._rotate(st, now)
            out[n] = {k: v for k, v in st.items() if not k.startswith("_")}
            out[n]["window_s"] = self.window
        return out
