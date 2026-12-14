"""
Safety Chat — conversational queries over the detection log

Reads ~/safety_alerts.jsonl, which the inference pipeline accumulates, bundles it as context,
sends the question to an LLM and answers in natural language.

Automatic backend choice:
  external LLM API (.env key + internet available) → used first
  otherwise → local llama-server
  Both use the OpenAI-compatible /chat/completions format, so the same code handles them.
  If the external API fails mid-session, it falls back to local and stays local for later questions.

.env example (loaded by config.py; the OPENAI_API_KEY/OPENAPI_KEY aliases are recognized too):
  LLM_API_URL=https://api.openai.com/v1/chat/completions
  LLM_API_KEY=sk-...
  LLM_API_MODEL=gpt-4o-mini

Usage:
  python3 safety_chat.py                  # chat over the last 30 entries
  python3 safety_chat.py --recent 50      # last 50 entries
  python3 safety_chat.py --minutes 60     # only records from the last 60 minutes
  python3 safety_chat.py --once "Anything unusual?"   # one question, then exit
  python3 safety_chat.py --stop-llm       # also stop llama-server on exit
  python3 safety_chat.py --local-only     # ignore the external API and use only local

During the chat, /recent [N]: immediately show the last N raw entries (no LLM).
On exit (exit/quit/q) it asks whether to turn off the local server (to reduce heat). With --stop-llm it exits without asking.
"""
import argparse
import datetime as dt
import json
import re
import socket
import subprocess
from collections import deque
from pathlib import Path
from urllib.parse import urlparse

import requests

from config import (
    CHAT_LLM_TIMEOUT,
    CHAT_MAX_TOKENS,
    EXT_KEY,
    EXT_MODEL,
    EXT_URL,
    LLM_PORT,
    LOCAL_CHAT_MAX_TOKENS,
    LOCAL_LLM_HEALTH,
    LOCAL_LLM_URL,
    LOCAL_MAX_CONTEXT_CHARS,
    LOG_PATH,
    MAX_CONTEXT_CHARS,
    TS_FMT,
)
from termui import BOLD_CYAN, BOLD_GREEN, BOLD_YELLOW, RESET, dim
import texts

LABEL_EXT   = texts.t("chat.label_external")
LABEL_LOCAL = texts.t("chat.label_local")
KIND_EXTERNAL, KIND_LOCAL = "external", "local"


def label_kind(label) -> str | None:
    """The kind behind a connection label — "external", "local" or None. Branches read the kind: the label is display text (it reaches screens and
    records and is to be translated). The kind codes themselves are accepted too, for connections that already carry them."""
    return KIND_LOCAL if label in (LABEL_LOCAL, KIND_LOCAL) else KIND_EXTERNAL if label in (LABEL_EXT, KIND_EXTERNAL) else None


def backend_kind(backend) -> str | None:
    """label_kind of a (label, url, key, model) connection"""
    return label_kind(backend[0]) if backend else None

REASONING_TOKEN_MULT = 4     # reasoning models count thinking tokens toward the limit too → headroom multiplier
HEALTH_TIMEOUT = 3.0
INTERNET_TIMEOUT = 2.0
RECENT_DEFAULT = 10          # default count for /recent

# The assistant's prompt keeps its original Korean text: prompt.chat of lang/ko.json, with the log title and the tags of the log lines
# (chat.log_title · chat.tag_*) filled in. An English prompt (prompt.chat of lang/en.json) was measured on the device's 2B model
# and not adopted: per-item facts were 4/6 with the Korean prompt and 3/6 with the English one, from one seed — not shown to be as good.
# The log header and the question line are part of the prompt, so they come from the language file too.
# What the model reads — the prompt, the log lines and the question — is in its prompts' language (texts.p: Korean, measured on the device's
# model) whatever the device's language; the console around it speaks the device's language (texts.t).
LOG_TITLE = texts.p("chat.log_title")
SYSTEM_PROMPT = texts.p("prompt.chat", title=LOG_TITLE, alert=texts.p("chat.tag_alert"), activity=texts.p("chat.tag_activity"))


# ──────────────────── backend selection ────────────────────
def _internet_ok(host: str, port: int = 443, timeout: float = INTERNET_TIMEOUT) -> bool:
    try:
        socket.create_connection((host, port), timeout).close()
        return True
    except OSError:
        return False


def select_backend(local_only: bool = False):
    """Returns (label, url, api_key, model). The external API first if available, otherwise local."""
    if not local_only and EXT_URL and EXT_KEY:
        host = urlparse(EXT_URL).hostname
        if host and _internet_ok(host):
            return (LABEL_EXT, EXT_URL, EXT_KEY, EXT_MODEL)
    return (LABEL_LOCAL, LOCAL_LLM_URL, None, None)


LOCAL_BACKEND = (LABEL_LOCAL, LOCAL_LLM_URL, None, None)


def reload_llm_settings(config_dir=None) -> dict:
    """Re-read the LLM settings from config and also update the EXT_* values this module imported — so select_backend sees the new values."""
    global EXT_KEY, EXT_URL, EXT_MODEL
    import config as _cfg
    r = _cfg.reload_llm(config_dir)
    EXT_KEY, EXT_URL, EXT_MODEL = r["EXT_KEY"], r["EXT_URL"], r["EXT_MODEL"]
    return r


def _speaker_name(backend) -> str:
    """Display name of the answerer — so it is clear which model is answering."""
    model = backend[3]
    if not model:                 # local sLLM
        return "Gemma"
    m = model.lower()
    if "gpt" in m:    return "GPT"
    if "claude" in m: return "Claude"
    if "gemini" in m: return "Gemini"
    if "llama" in m:  return "Llama"
    return model.split("/")[-1].split("-")[0].capitalize() or "LLM"


def _is_reasoning_model(model: str | None) -> bool:
    """gpt-5 and later / the o-series are reasoning models: they use max_completion_tokens and do not support temperature. Judged by the generation number (gpt-6-luna too)."""
    if not model:
        return False
    return bool(re.match(r"(gpt-(?:[5-9]|\d{2,})(?![0-9])|o\d)", model.lower()))


# ──────────────────── log reading / summary ────────────────────
def load_entries(recent: int, minutes: int | None) -> list[dict]:
    """Read and return recent entries from the log file (re-read on every call, so it is live)"""
    if recent <= 0 or not LOG_PATH.exists():
        return []   # recent<=0 means different things in the two branches (deque maxlen / slice), so unify it

    if minutes is None:
        # without a time filter, iterate keeping only the last N (memory O(recent))
        entries: deque = deque(maxlen=recent)
        with LOG_PATH.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return list(entries)

    cutoff = dt.datetime.now() - dt.timedelta(minutes=minutes)
    kept = []
    with LOG_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
                t = dt.datetime.strptime(e["timestamp"], TS_FMT)
            except (json.JSONDecodeError, KeyError, ValueError):
                continue
            if t >= cutoff:
                kept.append(e)
    return kept[-recent:]


def _summarize(entry: dict) -> str:
    """Compress one log entry into a one-line summary (saves tokens)"""
    ts = entry.get("timestamp", "?")
    wc = entry.get("worker_count", 0)

    lat = entry.get("latency") or {}
    lat_str = texts.p("chat.line_latency", e2e_ms=lat['e2e_ms']) if lat.get("e2e_ms") else ""

    # kind=activity : not a hazard, informational detection snapshot (no LLM involved)
    if entry.get("kind") == "activity":
        objs = ", ".join(f"{d.get('type','?')}(conf{d.get('confidence','?')})"
                         for d in entry.get("detections", [])) or texts.p("chat.no_objects")
        return texts.p("chat.line_activity", ts=ts, tag=texts.p("chat.tag_activity"), wc=wc, objs=objs, lat_str=lat_str)

    # kind=alert (or old-version records without kind) : hazard alert
    llm = entry.get("llm") or {}   # handles entries with "llm": null after an LLM failure/skip
    if llm:
        sev, alert = llm.get("severity", "?"), llm.get("alert_text", "")
    elif entry.get("skip_reason") == "llm_busy":
        sev, alert = "?", texts.p("chat.llm_busy_logged")
    else:
        sev, alert = "?", ""
    evs = []
    for ev in entry.get("unsafe_events", []):
        evs.append(f"{ev.get('type','?')}({ev.get('position','?')},"
                   f"conf{ev.get('confidence','?')})")
    ev_str = ", ".join(evs) if evs else texts.p("chat.no_events")
    snap = entry.get("snapshot")
    snap_str = texts.p("chat.line_evidence", name=Path(snap).name) if snap else ""
    return (texts.p("chat.line_alert", ts=ts, tag=texts.p("chat.tag_alert"), sev=sev, wc=wc, ev_str=ev_str, alert=alert, snap_str=snap_str, lat_str=lat_str))


def _build_context(entries: list[dict], max_chars: int) -> str:
    """Assemble the log into LLM context. Over budget, whole lines are dropped starting from the oldest
    (cutting by characters would let the first entry in broken and throw off the count shown)."""
    if not entries:
        return texts.p("chat.log_empty", title=LOG_TITLE)
    lines = [_summarize(e) for e in entries]

    kept: list[str] = []
    total = 0
    for ln in reversed(lines):            # fill within the budget starting from the newest
        if total + len(ln) + 1 > max_chars and kept:
            break
        kept.append(ln)
        total += len(ln) + 1
    kept.reverse()

    header = (texts.p("chat.log_header_part", title=LOG_TITLE, kept=len(kept), total=len(entries))
              if len(kept) < len(entries)
              else texts.p("chat.log_header_all", title=LOG_TITLE, total=len(entries)))
    return header + "\n" + "\n".join(kept)


# ──────────────────── LLM call ────────────────────
def ask_stream(context: str, question: str, backend) -> tuple[str, bool]:
    """Streaming request, tokens printed immediately. Returns (answer, success).
    No fallback here — local has a different context budget (ctx 1536), so
    the caller (answer) must rebuild the context with the local budget and retry."""
    label, url, key, model = backend
    body = {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": f"{context}\n\n" + texts.p("chat.question", question=question)},
        ],
        "stream": True,
    }
    if _is_reasoning_model(model):
        body["max_completion_tokens"] = CHAT_MAX_TOKENS * REASONING_TOKEN_MULT
    elif label_kind(label) == KIND_LOCAL:
        body["max_tokens"]  = LOCAL_CHAT_MAX_TOKENS   # keep within the ctx-size 1536 budget
        body["temperature"] = 0.3
        body["chat_template_kwargs"] = {"enable_thinking": False}   # turn thinking off — templates that do not use it ignore this
    else:
        body["max_tokens"]  = CHAT_MAX_TOKENS
        body["temperature"] = 0.3
    if model:
        body["model"] = model
    if label_kind(label) != KIND_LOCAL:
        try:                                    # PC: adjust for request differences of Gemini · Claude compatible endpoints. The device has no llm_router — left as-is
            import llm_router
            body = llm_router.adapt_body(url, model, body)
        except ImportError:
            pass
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    parts = []
    try:
        with requests.post(url, json=body, headers=headers,
                           timeout=CHAT_LLM_TIMEOUT, stream=True) as r:
            r.raise_for_status()
            # Without a charset on the SSE, requests decodes it as Latin-1 and Korean text gets garbled.
            # Receive bytes and decode UTF-8 per line (UTF-8 continuation bytes never contain \n).
            for raw_b in r.iter_lines():
                if not raw_b:
                    continue
                raw = raw_b.decode("utf-8", errors="replace")
                if not raw.startswith("data:"):
                    continue
                data = raw[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    delta = json.loads(data)["choices"][0]["delta"]
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue
                chunk = delta.get("content") or ""
                if chunk:
                    print(chunk, end="", flush=True)
                    parts.append(chunk)
        print()
        return "".join(parts), True
    except requests.RequestException as e:
        if label_kind(label) != KIND_LOCAL:
            print("\n" + dim(texts.t("chat.external_failed", error_type=type(e).__name__)))
        else:
            print(texts.t("chat.llm_failed", error_type=type(e).__name__, error=e))
        return "", False


# ──────────────────── chat behavior ────────────────────
def _context_budget(backend) -> int:
    """Context budget per backend — local is limited by the llama-server ctx-size (1536 tokens)"""
    return LOCAL_MAX_CONTEXT_CHARS if backend_kind(backend) == KIND_LOCAL else MAX_CONTEXT_CHARS


def answer(question: str, state: dict, recent: int, minutes: int | None):
    """Handle one question. If the external API fails, rebuild the context with the local budget,
    retry locally, and persist that fallback in state["backend"]."""
    bk = state["backend"]
    entries = load_entries(recent, minutes)   # re-read for every question (live)
    context = _build_context(entries, _context_budget(bk))
    rng = ""
    if entries:
        rng = f" | {entries[0].get('timestamp','?')} ~ {entries[-1].get('timestamp','?')}"
    print(texts.t("chat.analysis_target", bold_cyan=BOLD_CYAN, count=len(entries), rng=rng, reset=RESET, backend=dim('[' + bk[0] + ']')))
    print(f"{BOLD_GREEN}{_speaker_name(bk)}>{RESET} ", end="", flush=True)
    _, ok = ask_stream(context, question, bk)

    if not ok and backend_kind(bk) != KIND_LOCAL:
        # fallback: the context must be rebuilt with the local budget to stay within ctx 1536
        state["backend"] = LOCAL_BACKEND   # straight to local from the next question on
        print(dim(texts.t("chat.retry_local")))
        context = _build_context(entries, _context_budget(LOCAL_BACKEND))
        print(f"{BOLD_GREEN}{_speaker_name(LOCAL_BACKEND)}>{RESET} ", end="", flush=True)
        ask_stream(context, question, LOCAL_BACKEND)


def show_recent_raw(n: int):
    """Print the recent raw log immediately without the LLM (for live checks) — the lines as the model reads them (texts.p)"""
    entries = load_entries(n, None)
    if not entries:
        print(texts.t("chat.no_log", bold_cyan=BOLD_CYAN, reset=RESET))
        return
    print(texts.t("chat.recent_raw", bold_cyan=BOLD_CYAN, count=len(entries), reset=RESET))
    for e in entries:
        print("  " + _summarize(e))


def shutdown_llm_server():
    """Stop the llama-server on the port. fuser has no 'llama-server' string in its command line,
    so there is no self-kill risk when run remotely over SSH (pkill -f is risky)."""
    try:
        subprocess.run(["fuser", "-k", f"{LLM_PORT}/tcp"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=10)
        print(texts.t("chat.llm_stopped", port=LLM_PORT))
    except (subprocess.SubprocessError, FileNotFoundError) as e:
        print(texts.t("chat.llm_stop_failed", error=e, port=LLM_PORT))


def _handle_exit(stop_llm: bool):
    """Exit handling — with stop_llm, exit immediately; otherwise ask."""
    if stop_llm:
        shutdown_llm_server()
        return
    try:
        ans = input(texts.t("chat.ask_stop_llm")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        ans = "n"
    if ans in ("y", "yes"):
        shutdown_llm_server()


def repl(state: dict, recent: int, minutes: int | None):
    print("=" * 60)
    print(texts.t("chat.banner_title"))
    print(texts.t("chat.banner_recent", default=RECENT_DEFAULT))
    print(texts.t("chat.banner_exit"))
    print(texts.t("chat.banner_example"))
    print("=" * 60)
    while True:
        try:
            q = input(texts.t("chat.prompt_me", bold_yellow=BOLD_YELLOW, reset=RESET)).strip()
        except (EOFError, KeyboardInterrupt):
            print(texts.t("chat.bye_newline"))
            return
        if q.lower() in ("exit", "quit", "q"):
            print(texts.t("chat.bye"))
            return
        if not q:
            continue
        if q.lower().startswith("/recent"):
            parts = q.split()
            n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else RECENT_DEFAULT
            show_recent_raw(n)
            continue
        answer(q, state, recent, minutes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recent",  type=int, default=30, help="last N entries (default 30)")
    ap.add_argument("--minutes", type=int, default=None, help="only entries from the last M minutes")
    ap.add_argument("--once",    type=str, default=None, help="ask one question and exit")
    ap.add_argument("--stop-llm", action="store_true",
                    help="on exit, also stop llama-server without asking")
    ap.add_argument("--local-only", action="store_true",
                    help="ignore the external API and use only the local sLLM")
    args = ap.parse_args()

    backend = select_backend(args.local_only)
    label, _, _, model = backend
    print(dim(texts.t("chat.backend", label=label) + (f" ({model})" if model else "")))

    # with the local backend, check the server is alive
    if label_kind(label) == KIND_LOCAL:
        try:
            requests.get(LOCAL_LLM_HEALTH, timeout=HEALTH_TIMEOUT).raise_for_status()
        except requests.RequestException:
            print(texts.t("chat.no_local_server", port=LLM_PORT))
            return

    state = {"backend": backend}   # session state, updated on fallback

    if args.once:
        answer(args.once, state, args.recent, args.minutes)
        if args.stop_llm:
            shutdown_llm_server()
        return

    repl(state, args.recent, args.minutes)
    _handle_exit(args.stop_llm)


if __name__ == "__main__":
    main()
