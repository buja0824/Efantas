"""llm_router.py — per-purpose model assignment for server LLM calls + usage · cost records.

Why: if request interpretation · alarm reports · chat · summary reports · correction all use the same top model (gpt-5.5), the cost of alarm reports in continuous search
comes to about $4 per hour per camera (from measured token counts). High-volume purposes with light judgment, such as alarm reports, go to a cheap model;
rare and important judgments such as request interpretation · periodic summaries · correction go to the top model.

Rules
  - Only **external profiles (connections with a key)** are affected. The local sLLM has a single model, so it is not changed.
  - "base" = the configured default model (LLM_API_MODEL). The default assignment uses cheap models only for OpenAI endpoints (other providers use different names).
  - How to change it (earlier wins): environment variable LLM_MODEL_<purpose> (e.g. LLM_MODEL_REPORT=gpt-6-luna) > <settings folder>/llm_routing.json > default assignment.
    With LLM_ROUTING=off, everything is base.
  - If the assigned model does not exist (404 · model_not_found) or the reasoning-effort argument is rejected, it falls back once and calls again (base / without the argument).
  - Keys · bodies are not recorded. Usage records only token counts and estimated cost (public price table).
"""
from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from tasks import i18n

# purpose descriptions — rendered once at import, always in the source language (this module is also imported lazily, possibly inside a request)
PURPOSES = {
    "query_compile": i18n.source_text(i18n.Msg("llm_router.top.purpose_query_compile")),
    "report": i18n.source_text(i18n.Msg("llm_router.top.purpose_report")),
    "server_chat": i18n.source_text(i18n.Msg("server.api_llm_capabilities.purpose_server_chat")),
    "summary": i18n.source_text(i18n.Msg("llm_router.top.purpose_summary")),
    "judge": i18n.source_text(i18n.Msg("llm_router.top.purpose_judge")),
    "calibration": i18n.source_text(i18n.Msg("llm_router.top.purpose_calibration")),
    "model_pick": i18n.source_text(i18n.Msg("llm_router.top.purpose_model_pick")),
    "task_spec": i18n.source_text(i18n.Msg("llm_router.top.purpose_task_spec")),
}
# default assignment — for OpenAI endpoints. Other purposes use base. gpt-5-mini, the earlier choice, was shut down on 2026-12-11;
# gpt-6-luna is the cheapest model on the compatibility list and was measured at its default reasoning effort
OPENAI_DEFAULTS = {"report": "gpt-6-luna", "server_chat": "gpt-6-luna"}
# reasoning effort per (purpose, model name prefix) — empty now: the cheap models it was for (gpt-5-mini · gpt-5-nano) were shut down,
# and gpt-6-luna keeps the provider default it was measured with. Top models keep the provider default too (allowed values differ per model)
EFFORT: dict = {}
# public prices (USD / 1M tokens: input, cached input (cache read), output), standard tier, short context, as of 2026-12-16:
# developers.openai.com/api/docs/pricing (above 272K input tokens the long-context rate is higher), aistudio.google.com/docs/pricing (paid standard;
# 3.6 · 3.8 Flash double on 2027-01-01), platform.claude.com/docs/en/about-claude/pricing (Haiku 5.5: prompts up to 100K).
# Cache writes have no column: OpenAI GPT-5.6 and later, and Gemini 4 from 2027-01-12, bill them at 1.25x input, so long prompts cost a little more.
# Retired names Google still answers are billed at their target's rates: gemini-2.5-pro → 3.8 Flash, gemini-2.5-flash → 3.5 Flash-Lite,
# gemini-4-argon → 4 Carbon (the pages do not say for gemini-3.5-flash · 3.7-flash, so their last listed prices stay).
# The OpenAI models shut down on 2026-12-11 (gpt-5 · gpt-5-mini · gpt-5-nano · gpt-5-pro · o3 · o3-pro) and gpt-4.1-nano are in SHUT_DOWN:
# no price, not even through a shorter prefix (gpt-4.1-nano is not billed as gpt-4.1).
# A dated or suffixed name (-preview, -2026-03-17) takes the price of its longest listed prefix.
SHUT_DOWN = ("gpt-5", "gpt-5-mini", "gpt-5-nano", "gpt-5-pro", "o3", "o3-pro", "gpt-4.1-nano")
PRICES = {"gpt-6.3-astra": (8.0, 0.40, 40.0), "gpt-6.2-astra": (8.0, 0.40, 40.0), "gpt-6.2-sol": (2.0, 0.10, 10.0), "gpt-6-astra": (10.0, 1.0, 50.0),
          "gpt-6.1-sol": (2.0, 0.10, 10.0), "gpt-6.1-terra": (1.0, 0.05, 5.0), "gpt-6-sol": (2.0, 0.20, 10.0), "gpt-6-luna": (0.10, 0.01, 0.50),
          "gpt-5.6": (5.0, 0.50, 30.0),                                                       # the gpt-5.6 alias routes to gpt-5.6-sol
          "gpt-5.6-sol": (5.0, 0.50, 30.0), "gpt-5.6-terra": (2.0, 0.20, 12.0), "gpt-5.6-luna": (0.20, 0.02, 1.20),
          "gpt-5.5": (5.0, 0.50, 30.0), "gpt-5.4": (2.50, 0.25, 15.0), "gpt-5.4-mini": (0.75, 0.075, 4.50), "gpt-5.4-nano": (0.20, 0.02, 1.25),
          "gpt-5.3-codex": (1.75, 0.175, 14.0), "gpt-5.2": (1.75, 0.175, 14.0), "gpt-5.1": (1.25, 0.125, 10.0), "chat-latest": (5.0, 0.50, 30.0),
          "gpt-5-search-api": (1.25, 0.125, 10.0),
          "gpt-4.1": (2.0, 0.50, 8.0), "gpt-4.1-mini": (0.40, 0.10, 1.60), "gpt-4o": (2.50, 1.25, 10.0), "gpt-4o-mini": (0.15, 0.075, 0.60),
          "gpt-5.5-pro": (30.0, 30.0, 180.0), "gpt-5.4-pro": (30.0, 30.0, 180.0), "gpt-5.2-pro": (21.0, 21.0, 168.0),   # pro models: no cached-input discount
          "gemini-4-carbon": (4.0, 0.20, 20.0), "gemini-4-neon": (3.0, 0.15, 15.0), "gemini-4-hydrogen": (1.50, 0.075, 7.50),
          "gemini-4-argon": (4.0, 0.20, 20.0),
          "gemini-3.8-flash": (0.75, 0.075, 3.75), "gemini-3.7-flash": (0.75, 0.075, 3.75), "gemini-3.6-flash": (0.75, 0.075, 3.75),
          "gemini-3.5-flash": (1.50, 0.15, 9.0), "gemini-3.5-flash-lite": (0.30, 0.03, 2.50), "gemini-3.1-flash-lite": (0.25, 0.025, 1.50),
          "gemini-3.1-pro": (2.0, 0.20, 12.0), "gemini-3-flash": (0.50, 0.05, 3.0), "gemini-2.5-flash": (0.30, 0.03, 2.50),
          "gemini-2.5-flash-lite": (0.10, 0.01, 0.40), "gemini-2.5-pro": (0.75, 0.075, 3.75),
          "claude-fable-5-2": (8.0, 0.20, 40.0), "claude-fable-5-1": (10.0, 0.25, 50.0), "claude-fable-5": (10.0, 1.0, 50.0),
          "claude-mythos-5-2": (8.0, 0.20, 40.0), "claude-mythos-5-1": (10.0, 0.25, 50.0), "claude-mythos-5": (10.0, 1.0, 50.0),
          "claude-opus-5-5": (4.0, 0.20, 20.0), "claude-opus-5": (5.0, 0.50, 25.0), "claude-opus-4": (5.0, 0.50, 25.0),
          "claude-sonnet-5-5": (2.0, 0.10, 10.0), "claude-sonnet-5": (2.0, 0.20, 10.0), "claude-sonnet-4-6": (3.0, 0.30, 15.0),
          "claude-haiku-5-5": (0.10, 0.01, 0.50), "claude-haiku-4-5": (1.0, 0.10, 5.0)}
# default reasoning effort per provider (by default Gemini 3.x Flash spends the generation limit on hidden thinking, so with a short limit the answer gets cut off).
# 'minimal' is rejected by 3.x Flash. If the environment variable LLM_REASONING_EFFORT is set, that value.
GEMINI_EFFORT = "low"
THINKING_MIN_TOKENS = 2048                 # minimum generation limit for thinking Gemini models (thinking tokens use the same limit — billed only for what is actually used)
FALLBACK_TTL_S = 600.0                      # for this long after the assigned model was reported missing, go straight to base

_LOCK = threading.Lock()
_LEDGER: dict = {"since": time.strftime("%Y-%m-%d %H:%M:%S"), "by": {}}
_LEDGER_PATH: list = [None]                 # set by the server via set_ledger_path (memory only if not set)
_DEAD: dict = {}                            # model → time it was confirmed missing


def _cfg():
    import config as c
    return c


def _host(url: str | None) -> str:
    return (urlparse(url).hostname or "") if url else ""


def is_loopback_url(url) -> bool:
    """Whether it is an http URL that goes only to this PC — checked with the parser requests actually uses to connect (urllib3). urllib and urllib3 read the host differently in URLs such as 'http://evil.example\\@127.0.0.1/'
    (the check passes as 127.0.0.1 while the connection goes elsewhere). URLs containing user info (@) · backslashes · spaces are refused."""
    if not isinstance(url, str) or any(c in url for c in "\\@ \t\r\n"):
        return False
    try:
        from urllib3.util import parse_url
        p = parse_url(url)
    except Exception:                                         # noqa: BLE001  a URL that cannot be parsed is not this PC's
        return False
    return (p.scheme or "").lower() == "http" and p.auth is None and (p.host or "").lower() in ("127.0.0.1", "localhost", "[::1]", "::1")


def routing_file() -> Path:
    return Path(_cfg().CONFIG_DIR) / "llm_routing.json"


def _file_table() -> dict:
    try:
        d = json.loads(routing_file().read_text(encoding="utf-8"))
        return {k: str(v) for k, v in d.items() if k in PURPOSES and isinstance(v, str) and v.strip()}
    except (OSError, ValueError):
        return {}


def _not_dearer(base: str | None, other: str) -> bool:
    """Whether base is not more expensive than other (both input · output prices). False if the prices are unknown — the default assignment stays.
    The default assignment (report → gpt-6-luna) is meant to cut cost when base is a top model. With a base no dearer than it, the assignment would not save anything."""
    pb, po = price_of(base), price_of(other)
    return bool(pb and po and pb[0] <= po[0] and pb[2] <= po[2])


def table(base_model: str | None = None, url: str | None = None) -> dict:
    """purpose → {model, source}. A model of 'base' resolves to base_model."""
    c = _cfg()
    url = url if url is not None else getattr(c, "EXT_URL", None)
    base_model = base_model if base_model is not None else getattr(c, "EXT_MODEL", None)
    off = (os.environ.get("LLM_ROUTING") or c.ENV.get("LLM_ROUTING") or "").lower() in ("off", "0", "false")
    ftab = _file_table()
    out = {}
    for p in PURPOSES:
        env = os.environ.get(f"LLM_MODEL_{p.upper()}") or c.ENV.get(f"LLM_MODEL_{p.upper()}")
        if off:
            m, src = "base", "LLM_ROUTING=off"
        elif env:
            m, src = env.strip(), f"env LLM_MODEL_{p.upper()}"
        elif p in ftab:
            m, src = ftab[p], str(routing_file())
        elif _host(url) == "api.openai.com" and p in OPENAI_DEFAULTS and not _not_dearer(base_model, OPENAI_DEFAULTS[p]):
            m, src = OPENAI_DEFAULTS[p], "default(openai)"
        else:
            m, src = "base", "default"
        out[p] = {"model": base_model if m == "base" else m, "configured": m, "source": src}
    return out


def route(backend, purpose: str):
    """(label, url, key, model) → the tuple with the model assigned to the purpose. Local (no key) · unknown purposes are left as-is."""
    label, url, key, model = (tuple(backend) + (None, None, None, None))[:4]
    if not key or purpose not in PURPOSES:
        return backend
    m = table(model, url)[purpose]["model"] or model
    dead = _DEAD.get(m)
    if m != model and dead and time.time() - dead < FALLBACK_TTL_S:
        m = model
    return (label, url, key, m)


def effort(purpose: str, model: str | None) -> str | None:
    if not model:
        return None
    for (p, prefix), v in EFFORT.items():
        if p == purpose and model.startswith(prefix):
            return v
    return None


def price_of(model: str | None):
    if not model:
        return None
    best = None
    for k, v in list(PRICES.items()) + [(k, None) for k in SHUT_DOWN]:
        if model.startswith(k) and (best is None or len(k) > len(best[0])):
            best = (k, v)
    return best[1] if best else None


def cost_usd(model: str | None, usage: dict | None) -> float | None:
    p = price_of(model)
    if not p or not usage:
        return None
    pin = int(usage.get("prompt_tokens") or 0); pout = int(usage.get("completion_tokens") or 0)
    tot = int(usage.get("total_tokens") or 0)
    pout = max(pout, tot - pin)                                # Gemini: hidden thinking tokens are not in completion, only in total — billed as output
    cached = int(((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
    return round(((pin - cached) * p[0] + cached * p[1] + pout * p[2]) / 1e6, 6)


def set_ledger_path(path) -> None:
    _LEDGER_PATH[0] = Path(path) if path else None


def _add(row: dict) -> None:
    """Add one record to the totals of its date · purpose · model (call inside the lock)."""
    slot = _LEDGER["by"].setdefault(str(row.get("at", ""))[:10] or "?", {}).setdefault(row.get("purpose") or "?", {}).setdefault(
        row.get("model") or "?", {"calls": 0, "in": 0, "cached": 0, "out": 0, "reasoning": 0, "cost_usd": 0.0, "unpriced_calls": 0})
    slot["calls"] += 1
    for k in ("in", "cached", "out", "reasoning"):
        slot[k] += int(row.get(k) or 0)
    if row.get("cost_usd") is None:
        slot["unpriced_calls"] += 1
    else:
        slot["cost_usd"] = round(slot["cost_usd"] + row["cost_usd"], 6)


def record_usage(purpose: str, model: str | None, usage: dict | None, ms: float | None = None) -> dict | None:
    if not usage:
        return None
    row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "purpose": purpose, "model": model,
           "in": int(usage.get("prompt_tokens") or 0), "cached": int(((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0),
           "out": max(int(usage.get("completion_tokens") or 0), int(usage.get("total_tokens") or 0) - int(usage.get("prompt_tokens") or 0)),
           "reasoning": int(((usage.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0),
           "cost_usd": cost_usd(model, usage), **({"ms": round(ms)} if ms is not None else {})}
    with _LOCK:
        _add(row)
        p = _LEDGER_PATH[0]
    if p is not None:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass
    return row


def load_ledger(days: int = 7) -> int:
    """At server startup, restore the totals of the last few days from the ledger file (so today's cost does not show as 0 after a restart). Returns: the number of records read."""
    p = _LEDGER_PATH[0]
    if p is None or not p.is_file():
        return 0
    cut = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    n = 0
    with _LOCK:
        _LEDGER["by"] = {}
        with p.open(encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and str(r.get("at", ""))[:10] >= cut:
                    _add(r); n += 1
    return n


def usage_snapshot() -> dict:
    with _LOCK:
        by = copy.deepcopy(_LEDGER["by"])
    today = time.strftime("%Y-%m-%d")
    tot = lambda d: round(sum(m.get("cost_usd") or 0 for p in d.values() for m in p.values()), 4)   # noqa: E731
    return {"since": _LEDGER["since"], "today": today, "today_cost_usd": tot(by.get(today, {})),
            "days": {d: {"cost_usd": tot(v), "by_purpose": v} for d, v in sorted(by.items())},
            "prices_per_1m": {k: {"in": v[0], "cached_in": v[1], "out": v[2]} for k, v in PRICES.items()},
            "note": i18n.t("llm_router.usage_snapshot.note")}


_REASONING = re.compile(r"(gpt-(?:[5-9]|\d{2,})(?![0-9])|o\d)")   # gpt-5 and later · the o series — not 'gpt-oss' (local) · gpt-4.x


def _is_reasoning(model: str | None) -> bool:
    """Whether it is an OpenAI-family model that takes max_completion_tokens and rejects max_tokens · temperature. Judged by the generation number in the name —
    checking only for 'gpt-5' would make gpt-6-luna fail every call with 400 ('max_tokens' is not supported)."""
    return bool(_REASONING.match((model or "").lower()))


def fit_reasoning(model: str | None, body: dict) -> dict:
    """Generation options fitted to reasoning OpenAI-family models (gpt-5 and later · the o series): max_tokens → max_completion_tokens (3× for hidden thinking, at least 1500), temperature dropped.
    Fitted here whatever form the caller built — the two paths that send pictures (confirmation · quick answer) build max_tokens directly,
    which reasoning models reject with 400. Bodies for other models are left as they are."""
    if not _is_reasoning(model):
        return body
    b = dict(body)
    if "max_tokens" in b:
        cap = max(int(b.pop("max_tokens")) * 3, 1500)
        b["max_completion_tokens"] = max(cap, int(b.get("max_completion_tokens") or 0))
    b.pop("temperature", None)
    b.pop("top_p", None)
    return b


def provider_of(url: str | None) -> str:
    h = _host(url or "")
    if "generativelanguage.googleapis.com" in h:
        return "gemini"
    if "anthropic.com" in h:
        return "anthropic"
    if "openai.com" in h:
        return "openai"
    return "custom"


def adapt_body(url: str | None, model: str | None, body: dict) -> dict:
    """Adjust for the differences between providers' OpenAI-compatible endpoints:
    - Gemini: without a reasoning effort, 3.x Flash spends the generation limit on hidden thinking and the answer gets cut off → default 'low', generation limit at least 2048
    - Anthropic: 5.x models reject temperature, and forced JSON accepts only json_schema (strict required) → drop temperature · json_object.
      5.x hidden thinking uses the generation limit → limit at least 2048; for Sonnet 5.5 thinking is turned off with thinking=between_tools
      (the prompt says to output JSON only, so Claude outputs clean JSON. The receiving side strips code fences — json_text)"""
    b = dict(body)
    prov = provider_of(url)
    if prov == "gemini":
        eff = os.environ.get("LLM_REASONING_EFFORT") or b.get("reasoning_effort") or GEMINI_EFFORT
        b["reasoning_effort"] = eff
        if eff != "none":
            if "max_completion_tokens" in b:
                b["max_tokens"] = int(b.pop("max_completion_tokens"))
            b["max_tokens"] = max(int(b.get("max_tokens") or 0), THINKING_MIN_TOKENS)
    elif prov == "anthropic":
        if (b.get("response_format") or {}).get("type") == "json_object":
            b.pop("response_format")
        five = re.match(r"claude-(opus|sonnet|haiku|fable|mythos)-5", str(model or ""))
        if five:
            b.pop("temperature", None); b.pop("top_p", None)
        if "max_completion_tokens" in b:
            b["max_tokens"] = int(b.pop("max_completion_tokens"))
        if five:                                              # with 5.x, hidden thinking uses the generation limit — Sonnet 5.5 reports came back empty at a 400 limit (measured)
            b["max_tokens"] = max(int(b.get("max_tokens") or 0), THINKING_MIN_TOKENS)
        if re.match(r"claude-sonnet-5-5(?![0-9])", str(model or "")) and "thinking" not in b:
            b["thinking"] = {"type": "between_tools"}         # Sonnet 5.5's 'thinking off' value (disabled is rejected; other models, Sonnet 5 too, reject between_tools)
        b.pop("stream_options", None)
    return b


def json_text(text: str) -> str:
    """Strip code fences · surrounding sentences from a response expected to be JSON (each external provider wraps it differently). If it is already plain JSON, as-is."""
    t = (text or "").strip()
    if t.startswith("{") and t.endswith("}"):
        return t
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        return m.group(1)
    i, j = t.find("{"), t.rfind("}")
    return t[i:j + 1] if 0 <= i < j else t


def error_message(r) -> str:
    """Message from an error response body — OpenAI · Anthropic give {"error": {...}}, the Gemini-compatible endpoint gives [{"error": {...}}]."""
    try:
        j = r.json()
    except ValueError:
        return r.text or ""
    if isinstance(j, list) and j:
        j = j[0]
    err = j.get("error") if isinstance(j, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or r.text)
    return str(err or r.text or "")


def post_chat(backend, body: dict, purpose: str, timeout: float, stream: bool = False):
    """chat-completions POST including assignment · reasoning effort · fallback · usage recording. Returns: (requests.Response, the backend actually used).
    body already holds messages and the generation options (model is set here). Failures are raised via raise_for_status."""
    import requests
    rb = route(backend, purpose)
    label, url, key, model = rb
    base = (tuple(backend) + (None,) * 4)[3]
    b = dict(body)
    if model:
        b["model"] = model
    if key:                                                   # external models only — the local llama-server body is left as-is
        b = fit_reasoning(model, b)
    eff = effort(purpose, model)
    if eff and "reasoning_effort" not in b:
        b["reasoning_effort"] = eff
    b = adapt_body(url, model, b)
    if not key:                                               # local llama-server: turn thinking off per request — with only the server's --reasoning-budget 0,
        ctk = dict(b.get("chat_template_kwargs") or {})       # Qwen3 dumps its English thinking process into the answer body (measured on b11499). Templates that do not use it ignore this
        ctk.setdefault("enable_thinking", False)
        b["chat_template_kwargs"] = ctk
    if stream:
        b["stream"] = True
        b.setdefault("stream_options", {"include_usage": True})
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
    t0 = time.time()
    # This PC's llama-server (connections without a key) is reached directly, bypassing proxies — on a PC that has proxy environment variables (HTTP_PROXY · HTTPS_PROXY · ALL_PROXY) and
    # no 127.0.0.1 in NO_PROXY, requests sends even requests to this PC's address through the proxy. Local confirmation carries picture crops:
    # 'nothing goes outside' must not depend on environment variables. Sent through a session that ignores the environment entirely (.netrc is not read either).
    local = not key and is_loopback_url(url)

    def send():
        if not local:
            return requests.post(url, json=b, headers=headers, timeout=timeout, stream=stream)
        with requests.Session() as s:
            s.trust_env = False
            return s.post(url, json=b, headers=headers, timeout=timeout, stream=stream)
    r = send()
    if r.status_code == 400 and "temperature" in b and "temperature" in (r.text or "").lower():
        b.pop("temperature", None)                            # this model rejects temperature — once more without the argument
        r = send()
    if r.status_code == 400 and "thinking" in b and "thinking" in (r.text or "").lower():
        b.pop("thinking", None)                               # this model rejects that thinking setting — once more without the argument
        r = send()
    if r.status_code == 400 and "reasoning_effort" in b and "reasoning" in (r.text or "").lower():
        b.pop("reasoning_effort", None)                       # this model rejects that effort value — once more without the argument
        r = send()
    if key and model and base and model != base and r.status_code in (400, 404) and "model" in (r.text or "").lower() and \
            ("not found" in r.text.lower() or "does not exist" in r.text.lower() or "model_not_found" in r.text.lower()):
        _DEAD[model] = time.time()                             # the assigned model does not exist — fall back to base and try once more
        b["model"] = base; b.pop("reasoning_effort", None)
        rb = (label, url, key, base)
        r = send()
    if not r.ok:
        raise requests.HTTPError(f"HTTP {r.status_code}: {error_message(r)[:200]}", response=r)
    if not stream:
        try:
            record_usage(purpose, rb[3] or (r.json().get("model")), r.json().get("usage"), (time.time() - t0) * 1000)
        except ValueError:
            pass
    return r, rb


def chat_text(backend, messages: list, purpose: str, timeout: float, gen: dict | None = None, json_mode: bool = False,
              schema: dict | None = None) -> str:
    """messages → response text. gen = {max_tokens, temperature, reasoning_max_completion_tokens} (conservative defaults if absent).
    Given schema, response_format=json_schema — llama-server uses it to constrain the generation grammar (prevents shape errors from small local models)."""
    gen = gen or {"temperature": 0.3, "max_tokens": 400, "reasoning_max_completion_tokens": 1500}
    model = route(backend, purpose)[3]
    body = {"messages": messages}
    if _is_reasoning(model):
        body["max_completion_tokens"] = gen.get("reasoning_max_completion_tokens", 1500)
    else:
        body["max_tokens"] = gen.get("max_tokens", 400)
        if gen.get("temperature") is not None:
            body["temperature"] = gen["temperature"]
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "response", "schema": schema, "strict": False}}
    elif json_mode:
        body["response_format"] = {"type": "json_object"}
    r, _ = post_chat(backend, body, purpose, timeout)
    text = (r.json()["choices"][0]["message"]["content"] or "").strip()
    return json_text(text) if (json_mode or schema is not None) else text


def self_test() -> bool:
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    ok = True

    def chk(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print(f"  FAIL {name}: {got!r} != {want!r}")
        else:
            print(f"  ok   {name}")
    ext = (KO["self_test.1"], "https://api.openai.com/v1/chat/completions", "sk-test", "gpt-5.5")
    loc = (KO["self_test.2"], "http://127.0.0.1:8080/v1/chat/completions", None, None)
    saved = {k: os.environ.pop(k, None) for k in list(os.environ) if k.startswith("LLM_MODEL_") or k == "LLM_ROUTING"}
    try:
        chk("report → luna", route(ext, "report")[3], "gpt-6-luna")
        chk("chat → luna", route(ext, "server_chat")[3], "gpt-6-luna")
        chk("request interpretation → base", route(ext, "query_compile")[3], "gpt-5.5")
        chk("a base no dearer than the assigned model keeps base", route(ext[:3] + ("gpt-6-luna-x",), "report")[3], "gpt-6-luna-x")
        chk("a base with an unknown price keeps the default assignment", route(ext[:3] + ("gpt-99-unknown",), "report")[3], "gpt-6-luna")
        chk("the default assignment names models that are priced", all(price_of(m) for m in OPENAI_DEFAULTS.values()), True)
        chk("max_completion_tokens for reasoning models", fit_reasoning("gpt-6-luna", {"max_tokens": 120, "temperature": 0, "messages": []}), {"max_completion_tokens": 1500, "messages": []})
        chk("a body already adjusted is left as is", fit_reasoning("gpt-5.5", {"max_completion_tokens": 8000}), {"max_completion_tokens": 8000})
        chk("another model's body is left as is", fit_reasoning("gemini-3.6-flash", {"max_tokens": 120, "temperature": 0}), {"max_tokens": 120, "temperature": 0})
        chk("reasoning names: gpt-6-luna · not gpt-oss", (_is_reasoning("gpt-6-luna"), _is_reasoning("gpt-oss-20b"), _is_reasoning("gpt-4.1-nano")), (True, False, False))
        chk("local is left as is", route(loc, "report"), loc)
        chk("another provider gets base", route(("x", "https://api.example.com/v1/chat/completions", "k", "m1"), "report")[3], "m1")
        os.environ["LLM_MODEL_REPORT"] = "gpt-6.1-terra"
        chk("the environment variable wins", route(ext, "report")[3], "gpt-6.1-terra")
        os.environ["LLM_ROUTING"] = "off"
        chk("off means base", route(ext, "report")[3], "gpt-5.5")
        os.environ.pop("LLM_ROUTING"); os.environ.pop("LLM_MODEL_REPORT")
        chk("reasoning effort: the cheap model keeps its measured default", effort("report", "gpt-6-luna"), None)
        chk("reasoning effort: not given to the top model", effort("query_compile", "gpt-5.5"), None)
        chk("cost 820/225 gpt-5.5", cost_usd("gpt-5.5", {"prompt_tokens": 820, "completion_tokens": 225}), 0.01085)
        chk("cost counts the cache", cost_usd("gpt-6-luna", {"prompt_tokens": 1000, "completion_tokens": 0, "prompt_tokens_details": {"cached_tokens": 1000}}), 0.00001)
        chk("a model name with a date gets the price too", price_of("gpt-5.4-mini-2026-03-17"), PRICES["gpt-5.4-mini"])
        chk("a shut-down model has no price, not a neighbour's", (price_of("gpt-5-mini"), price_of("o3"), price_of("gpt-4.1-nano-2025-04-14")), (None, None, None))
        chk("a live model under a shut-down prefix keeps its price", (price_of("gpt-5-search-api"), price_of("gpt-4.1-mini")), (PRICES["gpt-5-search-api"], PRICES["gpt-4.1-mini"]))
        chk("the gpt-5.6 alias gets Sol's price, not gpt-5's", price_of("gpt-5.6"), PRICES["gpt-5.6-sol"])
        chk("the newest models are priced", [price_of(m) is not None for m in ("gpt-6.3-astra", "gemini-4-hydrogen", "claude-fable-5-2")], [True] * 3)
        _DEAD["gpt-6-luna"] = time.time()
        chk("a model confirmed missing gets base for a while", route(ext, "report")[3], "gpt-5.5")
        _DEAD.clear()
        before = copy.deepcopy(_LEDGER["by"])
        record_usage("report", "gpt-6-luna", {"prompt_tokens": 820, "completion_tokens": 225})
        snap = usage_snapshot()
        chk("counted in the usage totals", snap["days"][snap["today"]]["by_purpose"]["report"]["gpt-6-luna"]["calls"] >= 1, True)
        _LEDGER["by"] = before
        gem = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        ant = "https://api.anthropic.com/v1/chat/completions"
        chk("provider detection", [provider_of(u) for u in (gem, ant, ext[1], loc[1])], ["gemini", "anthropic", "openai", "custom"])
        eff_env = os.environ.pop("LLM_REASONING_EFFORT", None)
        g = adapt_body(gem, "gemini-3.6-flash", {"max_completion_tokens": 300, "temperature": 0.2})
        chk("Gemini: reasoning low · output limit 2048 or more", (g.get("reasoning_effort"), g.get("max_tokens"), "max_completion_tokens" in g), ("low", 2048, False))
        g = adapt_body(gem, "gemini-3.6-flash", {"max_tokens": 300, "reasoning_effort": "none"})
        chk("Gemini: with none the limit is left as is", g.get("max_tokens"), 300)
        if eff_env is not None:
            os.environ["LLM_REASONING_EFFORT"] = eff_env
        a = adapt_body(ant, "claude-haiku-5-5", {"temperature": 0.2, "response_format": {"type": "json_object"}, "max_completion_tokens": 500})
        chk("Anthropic 5.x: temperature · json_object removed, limit 2048 or more", (sorted(a), a["max_tokens"]), (["max_tokens"], 2048))
        chk("Anthropic Sonnet 5.5: thinking off between_tools", adapt_body(ant, "claude-sonnet-5-5", {"max_tokens": 400}).get("thinking"), {"type": "between_tools"})
        chk("Anthropic Sonnet 5 · Fable 5.2: no between_tools (they reject it)",
            [adapt_body(ant, m, {"max_tokens": 400}).get("thinking") for m in ("claude-sonnet-5", "claude-sonnet-5-20260501", "claude-fable-5-2")], [None] * 3)
        chk("Anthropic 4.x: temperature kept", adapt_body(ant, "claude-sonnet-4-6", {"temperature": 0.2}).get("temperature"), 0.2)
        chk("OpenAI is not touched", adapt_body(ext[1], "gpt-5.5", {"temperature": 0.2}), {"temperature": 0.2})
        chk("JSON fence stripped", json_text('```json\n{"a": 1}\n```'), '{"a": 1}')
        _R = type("R", (), {"text": "", "json": lambda self: self._j})
        _r = _R(); _r._j = [{"error": {"code": 404, "message": "models/gemini-2.5-flash is not found"}}]
        chk("Gemini list-shaped error body", error_message(_r), "models/gemini-2.5-flash is not found")
        _r._j = {"error": {"message": "bad key"}}
        chk("OpenAI-shaped error body", error_message(_r), "bad key")
        chk("Gemini thinking tokens are priced as output", cost_usd("gemini-3.6-flash", {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1600}), 0.003)
    finally:
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v
    print("llm_router self_test:", "OK" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jetson_active"))
    raise SystemExit(0 if self_test() else 1)
