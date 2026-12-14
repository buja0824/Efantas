"""
LLM Alert Module — alert generation with the local sLLM (Gemma / llama-server) + JSONL logging

Roles:
  1. detection results → JSON payload enriched with position/distance (build_payload / build_activity_payload)
  2. call the local sLLM → generate a Korean alert sentence (background thread, in-flight guard)
  3. record to ~/safety_alerts.jsonl as kind=alert|activity

Architecture decision: alert generation must work offline too, so it uses the local sLLM only.
(The external API is used only by the chat feature in safety_chat.py)

Hybrid design — "one record, a view per consumer":
  The log record (payload) holds the full information (raw bboxes included) so that anyone — sLLM / external LLM / analysis tools — can read it,
  and the real-time sLLM prompt gets it with only LOG_ONLY_FIELDS removed
  (for CPU inference, token count = seconds of latency). A later extension that sends alerts to an
  external LLM only needs to change this view selection.

Public API (used by gstreamer_inference.py — do not change the signatures):
  build_payload, build_activity_payload, log_activity, trigger_async
"""
import json
import math
import threading
import subprocess
import os
import time
from collections import deque

import requests

from config import (
    ALERT_LLM_TIMEOUT,
    ALERT_MAX_TOKENS,
    LOCAL_LLM_URL,
    LOG_PATH,
    MAX_EVENTS_TO_LLM,
    TS_FMT,
)
from termui import alert_box, dim
import texts

# Class definitions go into the system prompt only once (repeating them per event wastes tokens).
# The prompt as the device's model reads it (texts.p: lang/ko.json prompt.alert, whatever the device's language). The Korean text is the one
# tuned on the device's 2B model, kept verbatim: an English prompt asking for Korean announcements measured worse there (vaguer alerts, more
# wrong worker counts).
SYSTEM_PROMPT = texts.p("prompt.alert")

# Keys kept only in the log and excluded from the real-time sLLM prompt (blacklist).
# Even as alert kinds (kind) grow, the payload's meaningful fields are included in the prompt automatically.
KIND_TITLES = {"alert": texts.t("title.alert"), "search": texts.t("title.search")}   # terminal box titles

LOG_ONLY_FIELDS = ("timestamp", "camera", "frame_size", "raw", "snapshot", "latency", "chain", "targets",
                   "query_id", "run_id", "origin")   # chain/targets/identifiers/origin: log only (the sLLM gets only attributes+relation+score — tokens = CPU seconds)

# Repeat detection: count alerts at the same position within this recent time (s)
REPEAT_WINDOW_S = 600.0
_recent_alerts: deque = deque(maxlen=50)   # (monotonic_time, primary_position)

# Cap on the raw detection list in the log (prevents an explosion of dozens of entries in low-threshold demos)
RAW_EVENTS_CAP = 30


# ──────────────────── bbox geometry helpers ────────────────────
def _frame_position(bbox: list, frame_w: int, frame_h: int) -> str:
    """Convert the bbox center to the name of one of the 9 screen regions"""
    cx = (bbox[0] + bbox[2]) / 2
    cy = (bbox[1] + bbox[3]) / 2
    col = ("left", "center", "right")[min(int(cx / frame_w * 3), 2)]
    row = ("top", "middle", "bottom")[min(int(cy / frame_h * 3), 2)]
    return texts.p(f"position.{col}_{row}")      # the model's wording of the region, as its prompt (the middle row is the column alone)


def _bbox_center(bbox: list) -> tuple:
    return ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)


def _nearest_worker(unsafe_bbox: list, workers: list) -> tuple:
    """Return (index, pixel distance) of the worker closest to the unsafe event"""
    if not workers:
        return (None, None)
    ux, uy = _bbox_center(unsafe_bbox)
    best_idx, best_dist = None, float("inf")
    for i, w in enumerate(workers):
        wx, wy = _bbox_center(w["bbox"])
        d = math.hypot(ux - wx, uy - wy)
        if d < best_dist:
            best_idx, best_dist = i, d
    return (best_idx, round(best_dist, 1))


# ──────────────────── payload construction ────────────────────
def _repeat_count(primary_position: str) -> int:
    """Number of alerts at the same position within the last REPEAT_WINDOW_S (including this one).
    A time-axis signal that lets the sLLM escalate to 'repeated hazard'."""
    now = time.monotonic()
    count = 1 + sum(1 for t, p in _recent_alerts
                    if now - t <= REPEAT_WINDOW_S and p == primary_position)
    _recent_alerts.append((now, primary_position))
    return count


def build_payload(unsafe_dets: list, workers: list,
                  frame_w: int, frame_h: int,
                  scene_info: dict) -> dict:
    """Turn detection results into one rich record (hybrid design).
    - keys other than LOG_ONLY_FIELDS: passed to the real-time sLLM prompt (minimal)
    - the rest (timestamp/camera/frame_size/raw): log only — for external LLM analysis · auditing"""
    workers_summary = [
        {"id": i + 1, "position": _frame_position(w["bbox"], frame_w, frame_h)}
        for i, w in enumerate(workers)
    ]

    # A lowered threshold catches dozens, so only the top N by confidence go to the LLM.
    top_dets = sorted(unsafe_dets, key=lambda d: d["confidence"],
                      reverse=True)[:MAX_EVENTS_TO_LLM]

    unsafe_events = []
    for d in top_dets:
        idx, dist = _nearest_worker(d["bbox"], workers)
        unsafe_events.append({
            "type":       d["class_name"],
            "confidence": round(d["confidence"], 2),
            "position":   _frame_position(d["bbox"], frame_w, frame_h),
            "near_worker": (idx + 1) if idx is not None else None,
            "dist_px":    dist,
        })

    primary_pos = unsafe_events[0]["position"] if unsafe_events else "?"

    return {
        # ── shared by prompt + log ──
        "location":     scene_info.get("location", ""),
        "worker_count": len(workers),
        "workers":      workers_summary,
        "unsafe_events": unsafe_events,
        "total_unsafe_count": len(unsafe_dets),   # keep the total count even though only the top N were sent
        "repeat_count": _repeat_count(primary_pos),   # repeat detection at the same position (10-minute window)
        # ── log only (for external LLM analysis · audit trail — excluded from the sLLM prompt) ──
        "timestamp":    time.strftime(TS_FMT),
        "camera":       scene_info.get("camera", ""),
        "frame_size":   [frame_w, frame_h],           # reference for interpreting raw bboxes
        "raw": {
            "workers": [{"bbox": w["bbox"], "confidence": round(w["confidence"], 3)}
                        for w in workers],
            "unsafe":  [{"type": d["class_name"], "bbox": d["bbox"],
                         "confidence": round(d["confidence"], 3)}
                        for d in sorted(unsafe_dets, key=lambda d: d["confidence"],
                                        reverse=True)[:RAW_EVENTS_CAP]],
        },
    }


def build_activity_payload(workers: list, detections: list,
                           frame_w: int, frame_h: int,
                           scene_info: dict) -> dict:
    """Informational activity snapshot — for recording ordinary, non-hazard detections (workers/safety gear etc.)."""
    # summarize by the highest confidence per class
    by_class: dict[str, float] = {}
    for d in detections:
        c = d["class_name"]
        by_class[c] = max(by_class.get(c, 0.0), float(d["confidence"]))

    return {
        "timestamp":    time.strftime(TS_FMT),
        "frame_size":   [frame_w, frame_h],
        "scene":        scene_info,
        "worker_count": len(workers),
        "workers":      [
            {"id": i + 1, "position": _frame_position(w["bbox"], frame_w, frame_h)}
            for i, w in enumerate(workers)
        ],
        "detections": [
            {"type": c, "confidence": round(v, 3)} for c, v in sorted(by_class.items())
        ],
    }


# ──────────────────── LLM call / logging ────────────────────
def _json_default(o):
    """Last line of defense so that numpy scalars (bool_/float32 etc.) mixed into the payload do not
    kill the alert thread through a serialization failure"""
    return o.item() if hasattr(o, "item") else str(o)


def _search_view(payload: dict) -> dict:
    """Compressed input for search reports: only what the sentence needs — request · position · attributes (label/hit/prob to 2 digits) · score · relation, and the site name if it is not the default."""
    v = {"query": payload.get("query"), "position": payload.get("position"),
         "attributes": {k: {"label": a.get("label"), "hit": a.get("hit"), "prob": round(float(a.get("prob") or 0), 2)}
                        for k, a in (payload.get("attributes") or {}).items()},
         "score": round(float(payload.get("score") or 0), 2)}
    if payload.get("relation"):
        v["relation"] = payload["relation"]
    if payload.get("location") and payload["location"] != texts.p("search.default_scene"):
        v["location"] = payload["location"]
    return v


def search_severity(payload: dict) -> str:
    """Set the severity of search reports in code — the small sLLM could not follow numeric criteria (A/B test: 19/25 high).
    Attribute requests: mean prob of the matched (hit) attributes ≥0.8 high, ≥0.6 medium, otherwise low. Detection requests (score_kind=detection): score ≥0.75 high, ≥0.5 medium."""
    attrs = payload.get("attributes") or {}
    if payload.get("score_kind") == "detection" or not attrs:
        s = float(payload.get("score") or 0)
        return "high" if s >= 0.75 else ("medium" if s >= 0.5 else "low")
    ps = [float(a.get("prob") or 0) for a in attrs.values() if a.get("hit")]
    m = sum(ps) / len(ps) if ps else 0.0
    return "high" if m >= 0.8 else ("medium" if m >= 0.6 else "low")


def _prompt_view(payload: dict) -> dict:
    """Extract only the meaningful fields to send to the real-time sLLM (tokens = seconds of CPU latency).
    Stops the waste of log-only fields such as the snapshot path · latency measurements · raw bboxes
    leaking into the prompt."""
    return {k: v for k, v in payload.items() if k not in LOG_ONLY_FIELDS}


def _call_llm(payload: dict, system_prompt: str = SYSTEM_PROMPT) -> dict | None:
    """Request to llama-server → returns a {"alert_text","severity"} dict. None on failure.

    If the model returns something that is not a dict, such as a JSON array/string, the later .get() would
    kill the thread and the alert log would be lost too, so the type is validated here as well."""
    body = {
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": (json.dumps(_search_view(payload), ensure_ascii=False, separators=(",", ":"), default=_json_default)
                                           if "query" in payload else
                                           json.dumps(_prompt_view(payload), ensure_ascii=False, default=_json_default))},
        ],
        "temperature":      0.3,
        "max_tokens":       ALERT_MAX_TOKENS,
        "response_format":  {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},   # turn thinking off — templates that do not use it ignore this
    }
    try:
        r = requests.post(LOCAL_LLM_URL, json=body, timeout=ALERT_LLM_TIMEOUT)
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            print(texts.t("alert.not_json_object", type=type(parsed).__name__))
            return None
        sev = parsed.get("severity") or (search_severity(payload) if "query" in payload else "?")   # the search prompt receives only the sentence
        return {"alert_text": str(parsed.get("alert_text", "?")),
                "severity":   str(sev)}
    except (requests.RequestException, KeyError, IndexError,
            TypeError, json.JSONDecodeError) as e:
        # guards against server error responses such as IndexError: choices=[] / TypeError: content=null —
        # if one leaks out here, the alert thread dies and the JSONL record is lost too
        print(f"[LLM ERROR] {type(e).__name__}: {e}")
        return None


# guards against concurrent appends from multiple threads (the inference loop's activity + the alert daemon thread)
_log_lock = threading.Lock()
ON_DONE = None      # callback (ms) attached by the runner — called each time a generation finishes. For layer instrumentation

# ── TTS (Piper, offline Korean) — turned on with the runner's --tts. Synthesizes the sLLM sentence and plays it through ALSA. The kss voice is CC BY-NC-SA (non-commercial) → demo use only ──
TTS = {"enabled": False, "model": os.path.expanduser("~/projects/Efantas/sLLM/tts/ko_KR-kss-medium.onnx"),
       "device": "default", "piper": os.path.expanduser("~/.local/bin/piper"), "min_severity": "low"}
_tts_lock = threading.Lock()
_SEV_RANK = {"low": 0, "medium": 1, "high": 2}


def speak(text: str, severity: str = "low") -> bool:
    """Synthesize one sentence (piper) → aplay. Does not wait for the previous playback to finish; skips on overlap (prevents backlog). Returns: whether it played"""
    if not TTS["enabled"] or not text or _SEV_RANK.get(severity, 0) < _SEV_RANK.get(TTS["min_severity"], 0):
        return False
    if not _tts_lock.acquire(blocking=False):
        print(dim(texts.t("alert.tts_busy")))
        return False
    try:
        t0 = time.time()
        wav = f"/tmp/efantas_tts_{int(t0)}.wav"
        r = subprocess.run([TTS["piper"], "--model", TTS["model"], "--output_file", wav], input=text.encode("utf-8"),
                           capture_output=True, timeout=60)
        if r.returncode != 0 or not os.path.exists(wav):
            print(texts.t("alert.tts_synth_failed", stderr=r.stderr.decode(errors='ignore')[-200:]))
            return False
        t1 = time.time()
        p = subprocess.run(["aplay", "-q", "-D", TTS["device"], wav], capture_output=True, timeout=120)
        try:
            os.remove(wav)
        except OSError:
            pass
        print(dim(texts.t("alert.tts_done", synth=f"{t1 - t0:.1f}", play=f"{time.time() - t1:.1f}", returncode=p.returncode, device=TTS['device'])))
        return p.returncode == 0
    except (subprocess.SubprocessError, OSError) as e:
        print(texts.t("alert.tts_error", error=e))
        return False
    finally:
        _tts_lock.release()


def _write_log(payload: dict, llm_response: dict | None, kind: str = "alert",
               skip_reason: str | None = None):
    """Append one JSONL line. kind: "alert" (hazard, LLM alert) | "activity" (informational snapshot)

    skip_reason: why the LLM was deliberately skipped (e.g. "llm_busy").
    So that post-hoc analysis can tell whether llm=null means 'server failure' or 'skipped while generating'."""
    entry = {"kind": kind, **payload, "llm": llm_response}
    if skip_reason:
        entry["skip_reason"] = skip_reason
    try:
        with _log_lock, LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=_json_default) + "\n")
    except (OSError, TypeError, ValueError) as e:
        print(f"[LOG ERROR] {e}")


def log_activity(payload: dict):
    """Record only an activity snapshot without calling the LLM (zero cost/latency)."""
    _write_log(payload, None, kind="activity")


def _process_alert(payload: dict, verbose_payload: bool = False,
                   system_prompt: str = SYSTEM_PROMPT, kind: str = "alert"):
    """Body of the background thread — LLM call + output + log.
    Whatever exception occurs, the final _write_log must always run."""
    t0 = time.time()
    try:
        llm_response = _call_llm(payload, system_prompt)
    except Exception as e:   # last line of defense for exceptions _call_llm did not catch
        print(f"[LLM ERROR] unexpected {type(e).__name__}: {e}")
        llm_response = None
    elapsed = time.time() - t0
    if llm_response is not None and ON_DONE is not None:     # the runner's layer instrumentation (edge_llm) — successful generations only (basis for execution_state)
        try:
            ON_DONE(elapsed * 1000.0)
        except Exception:                                      # noqa: BLE001  instrumentation does not block alerts
            pass

    if verbose_payload:
        print(f"\n[ALERT payload] {json.dumps(payload, ensure_ascii=False, indent=2)}")

    if llm_response:
        alert_box(llm_response.get("severity", "?"),
                  payload.get("timestamp", ""),
                  elapsed,
                  llm_response.get("alert_text", "?"),
                  title=KIND_TITLES.get(kind, kind))
    else:
        print(texts.t("alert.llm_failed", elapsed=f"{elapsed:.1f}"))

    _write_log(payload, llm_response, kind=kind)
    if llm_response and TTS["enabled"]:
        speak(llm_response.get("alert_text", ""), llm_response.get("severity", "low"))


# Prevent concurrent requests — the sLLM has one slot, so piled-up requests time out one after another.
_inflight = threading.Lock()


def _process_alert_guarded(payload: dict, verbose_payload: bool,
                           system_prompt: str = SYSTEM_PROMPT, kind: str = "alert"):
    """If a generation is already running, skip the LLM and record only the detection (prevents losing alerts)"""
    if not _inflight.acquire(blocking=False):
        print(dim(texts.t("alert.llm_busy")))
        _write_log(payload, None, kind=kind, skip_reason="llm_busy")
        return
    try:
        _process_alert(payload, verbose_payload, system_prompt, kind)
    finally:
        _inflight.release()


_last_thread: threading.Thread | None = None


def trigger_async(payload: dict, verbose_payload: bool = False,
                  system_prompt: str | None = None, kind: str = "alert"):
    """Call the LLM in a separate thread so the inference loop is not blocked.
    Given system_prompt/kind, other kinds of report besides safety alerts (e.g. kind="search") reuse
    the same in-flight guard · log · display path (the response schema must be the same)."""
    global _last_thread
    t = threading.Thread(target=_process_alert_guarded,
                         args=(payload, verbose_payload, system_prompt or SYSTEM_PROMPT, kind),
                         daemon=True)
    _last_thread = t
    t.start()


def wait_pending(timeout: float = 10.0):
    """Wait briefly for an alert thread that is generating (called when the pipeline shuts down).

    Being a daemon thread, it dies instantly when the process exits, and the JSONL record of the alert in progress
    at that moment is lost. If it does not finish within timeout, that one is given up
    (CPU sLLM generation takes ~12 s, so a full guarantee is impossible without sacrificing shutdown UX)."""
    t = _last_thread
    if t and t.is_alive():
        print(dim(texts.t("alert.wait_finish", timeout=f"{timeout:.0f}")))
        t.join(timeout)
