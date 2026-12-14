"""
Operations log store (corresponds to the Log / ChatLog / LLM↔CV Log / LLM Log folders of the CV Model Library in the diagram)

  ~/efantas_events/logs/
    llm_cv.jsonl      LLM ↔ CV decision log: query compile (backend · fallback · retries), model choice (candidates · reasons), deploy · verification, layer add/remove
    chat.jsonl        operator ↔ LLM chat (question · answer · evidence count · backend · latency)
    edge_alerts.jsonl edge sLLM internal inference log (synced copy of Jetson ~/safety_alerts.jsonl: judgment JSON · sLLM sentence · latency)
  ~/efantas_events/ops/events.jsonl   match events + upper-LLM reports (written by ops_web)

Every line is {"ts": "...", "kind": "...", ...}. Reflected live on the web SSE through the on_write callback.
"""
from __future__ import annotations

import os
import json
import math
import subprocess
import time
from pathlib import Path

from tasks import i18n, langdata

LOG_DIR = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "logs"
EVENTS_FILE = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "ops" / "events.jsonl"
FILES = {"llm_cv": LOG_DIR / "llm_cv.jsonl", "chat": LOG_DIR / "chat.jsonl", "edge": LOG_DIR / "edge_alerts.jsonl",
         "events": EVENTS_FILE}
on_write = None          # callable(store: str, entry: dict) — ops_web hooks the SSE broadcast in here


def log(store: str, kind: str, **fields) -> dict:
    """Write one line. store: llm_cv | chat. A failure does not kill the caller."""
    entry = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, **fields}
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with FILES[store].open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        if on_write:
            on_write(store, entry)
    except Exception as e:      # logging is an auxiliary feature
        print(i18n.t("oplog.log.write_failed", store=str(store), kind=str(kind), etype=str(type(e).__name__), error=str(e)))
    return entry


def _finite(x):
    """A log row without NaN or Infinity (a device-synced line can hold them; every response refuses them)."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


def read(store: str, limit: int = 200, camera: str | None = None, q: str | None = None,
         kind: str | None = None) -> list[dict]:
    """Recent entries (newest first). Reads from the tail of the file, so large logs are fast too."""
    p = FILES.get(store)
    if not p or not p.exists():
        return []
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if not isinstance(e, dict):                            # a device-synced line can be any JSON
            continue
        e = _finite(e)
        if camera and str(e.get("camera")) != camera:
            continue
        if kind and e.get("kind") != kind:
            continue
        if q and q.lower() not in ln.lower():
            continue
        out.append(e)
        if len(out) >= limit:
            break
    return out


def sync_edge(host: str, jetson_log: str = "~/safety_alerts.jsonl", n: int = 3000) -> int:
    """Sync the edge sLLM log (ssh tail → replace edge_alerts.jsonl). Returns: line count.
    The PC local runtime (host local/localhost/pc-local) reads this PC's file without ssh ('ssh local' failed)."""
    if host in ("local", "localhost", "pc-local"):
        from pathlib import Path as _P
        p = _P(jetson_log).expanduser()
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-n:] if p.is_file() else []
        text = "\n".join(lines) + ("\n" if lines else "")
    else:
        r = subprocess.run(["ssh", "-o", "ConnectTimeout=8", host, f"tail -n {n} {jetson_log} 2>/dev/null"],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise RuntimeError(i18n.t("oplog.sync_edge.ssh_failed", error=str(r.stderr.strip()[:200])))
        text = r.stdout
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    FILES["edge"].write_text(text, encoding="utf-8")
    return len([ln for ln in text.splitlines() if ln.strip()])


# ── context for chat ─────────────────────────────────────────────────────────
TEXTS = langdata.load("ko" if i18n.DEFAULT == i18n.KO else "en", "oplog")["texts"]   # in the server's language: the Korean byte for byte, the English measured (tasks/lang/en/oplog.json)


def _summ(store: str, e: dict) -> str:
    ts = e.get("ts") or e.get("timestamp") or e.get("received_at") or ""
    if store == "events":
        attrs_in = e.get("attributes") if isinstance(e.get("attributes"), dict) else {}   # device-written: any JSON type
        attrs = ", ".join(f"{k}={v.get('label')}({v.get('prob')})" for k, v in attrs_in.items() if isinstance(v, dict))
        rep = str(e.get("report") or "").replace("\n", " ")[:160]
        return f"{TEXTS['event line: tag']}{ts}] cam={e.get('camera')} query={e.get('query_id')} score={e.get('score')}{TEXTS['event line: attributes']}{attrs}{TEXTS['event line: report']}{rep}"
    if store == "edge":
        llm = e.get("llm") if isinstance(e.get("llm"), dict) else {}
        return f"{TEXTS['edge line: tag']}{ts}] kind={e.get('kind')} cam={e.get('camera')} sLLM: {llm.get('alert_text') or ''} (sev={llm.get('severity')}, {e.get('latency')})"
    if store == "llm_cv":
        core = {k: v for k, v in e.items() if k not in ("ts", "kind")}
        return f"[LLM↔CV {ts}] {e.get('kind')}: " + json.dumps(core, ensure_ascii=False)[:220]
    if store == "chat":
        return f"{TEXTS['chat line: tag']}{ts}] Q: {e.get('question', '')[:80]} / A: {e.get('answer', '')[:120]}"
    return json.dumps(e, ensure_ascii=False)[:200]


def build_context(stores: list[str], per_store: int = 40, max_chars: int = 6000,
                  camera: str | None = None) -> tuple[str, int]:
    """Compress the recent entries of the chosen stores into LLM context. (string, number used)"""
    lines, n = [], 0
    for st in stores:
        for e in reversed(read(st, per_store, camera=camera)):   # chronological
            lines.append(_summ(st, e)); n += 1
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[-max_chars:]
    return text, n
