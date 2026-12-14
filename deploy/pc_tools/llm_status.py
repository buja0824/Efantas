"""llm_status.py — recent successes·failures of the server's LLM calls and the kind of failure.

So that the app can say exactly "what needs fixing", records per purpose the LLM call results the server **actually** experienced.
This differs from the settings declaration (`/api/llm/capabilities.profiles[].available`) — this is observation. Keys are never stored.

Failure kinds (kind):
  auth            401/403 — wrong key or no permission
  quota           429 + insufficient_quota/billing — balance·limit exhausted
  rate_limit      429 (other) — retry after a while
  model_not_found 404/model not accessible
  context_length  400 + context exceeded
  bad_request     400 (other)
  server          5xx — provider outage
  local_down      local sLLM (127.0.0.1) connection refused — llama-server is not running
  network         external connection failure (DNS·routing·firewall)
  timeout         timed out
  bad_response    the response is not the expected JSON shape
  other
"""
from __future__ import annotations

import copy
import re
import threading
import time
from urllib.parse import urlparse

_LOCK = threading.Lock()
STATE: dict = {"last_success": None, "last_failure": None, "by_purpose": {}}
LOOPBACK = ("127.0.0.1", "localhost", "::1")
_KEY_RE = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")


def scrub(text: str, key: str | None = None) -> str:
    s = str(text or "")
    if key and len(key) >= 8:
        s = s.replace(key, "<key>")
    return _KEY_RE.sub("<key>", s)


def classify(exc: BaseException | None = None, status: int | None = None, text: str = "", url: str | None = None) -> str:
    import requests
    low = (text or "").lower()
    host = (urlparse(url).hostname if url else None) or ""
    if isinstance(exc, requests.Timeout):
        return "timeout"
    if isinstance(exc, requests.ConnectionError) and status is None:
        return "local_down" if host in LOOPBACK else "network"
    if status is not None:
        if status in (401, 403):
            return "auth"
        if status == 429:
            return "quota" if ("insufficient_quota" in low or "billing" in low or "quota" in low) else "rate_limit"
        if status == 404:
            return "model_not_found"
        if status == 400:
            return "context_length" if ("context_length" in low or "maximum context" in low or "too many tokens" in low) else "bad_request"
        if status >= 500:
            return "server"
    if isinstance(exc, (ValueError, KeyError, IndexError, TypeError)):
        return "bad_response"
    return "other"


def _status_of(exc: BaseException | None):
    resp = getattr(exc, "response", None)
    return getattr(resp, "status_code", None)


def record(purpose: str, backend, ok: bool, exc: BaseException | None = None, text: str = "") -> dict:
    """Records the result of one call. backend = (label, url, key, model)."""
    label, url, key, model = (tuple(backend) + (None, None, None, None))[:4]
    status = _status_of(exc)
    import hashlib
    entry = {"purpose": purpose, "profile": "external" if key else "local", "label": label, "model": model,
             "url_host": (urlparse(url).hostname if url else None), "key_fp": hashlib.sha256(key.encode()).hexdigest()[:8] if key else None,
             "at": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": time.time()}
    if not ok:
        msg = text or (str(exc) if exc is not None else "")
        entry.update(kind=classify(exc, status, msg, url), http_status=status, message=scrub(msg, key)[:200],
                     exception=type(exc).__name__ if exc is not None else None)
    with _LOCK:
        slot = STATE["by_purpose"].setdefault(purpose, {"last_success": None, "last_failure": None})
        k = "last_success" if ok else "last_failure"
        slot[k] = entry; STATE[k] = entry
    return entry


def snapshot() -> dict:
    with _LOCK:
        return copy.deepcopy(STATE)


def reset() -> None:
    with _LOCK:
        STATE.update(last_success=None, last_failure=None, by_purpose={})
