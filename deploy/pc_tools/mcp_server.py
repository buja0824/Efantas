"""
Efantas MCP server (3 read tools, PC proxy) — LLM clients (Claude Code etc.) read the operations web API as tools.
  get_status()                      search state · active chain · device metrics (RAM/GPU/power · sLLM · runner)
  query_logs(store, ...)            query a log store (events / edge / llm_cv / chat) — filters: camera, q (text), kind, limit
  get_stats(minutes)                stats for the last N minutes: match event counts (per camera · query), average FPS/GPU/power, time of the last event
All read-only — writes (starting a search · swapping models) are the separate write tools. The operations web must be running (default http://127.0.0.1:8790).
Common task API v1 (same run IDs as the app): task_capabilities · register_image · register_video · submit_task · make_plan · start_run ·
  get_run(wait_s) · list_runs · get_run_evidence · cancel_run — photo analysis without tickets (audit-logged), refused when EFANTAS_MCP_WRITE=off.

  Run (stdio):  python mcp_server.py            # change the address with EFANTAS_OPS_URL
  Claude Code registration example: claude mcp add efantas -- <python> /…/deploy/pc_tools/mcp_server.py
"""
from __future__ import annotations
import json
import os
import threading
import time
from collections import Counter

import requests


_LANG_LATE = False                                    # started as a program while its server did not answer: asked again after the server's answers
_LANG_RETRY_S = 30.0                                  # a late ask that got no answer (a slow or busy server) is not repeated sooner
_LANG_NEXT = 0.0                                      # time.monotonic() before which no late ask is made
_LANG_ASKING = threading.Lock()                       # one late ask at a time: tools running at once do not all wait on it


def _ask_server_language() -> tuple:
    """(answered, language): the server's /api/v1/languages default (ko or en, else None). answered is False when no answer came (2 s) or
    the server said it is not ready (502, 503, 504) — asked again later; any other answer (an error, a page that is not JSON, another
    program on the port, a reply that went wrong such as a redirect loop) is an answer without a language."""
    try:
        r = requests.get(os.environ.get("EFANTAS_OPS_URL", "http://127.0.0.1:8790").rstrip("/") + "/api/v1/languages", timeout=2)
    except (requests.ConnectionError, requests.Timeout):   # not running yet, or too slow: no answer
        return False, None
    except Exception:                                 # noqa: BLE001 — anything else: settled, without a language
        return True, None
    if getattr(r, "status_code", None) in (502, 503, 504):
        return False, None
    try:
        data = r.json().get("data") if r.ok else None
        lang = data.get("default") if isinstance(data, dict) else None
    except Exception:                                 # noqa: BLE001 — not JSON, or not a server of ours: an answer without a language
        return True, None
    return True, (lang if lang in ("ko", "en") else None)


def _adopt_server_language():
    """MCP's own texts (refusals, notes, summaries) in the language of the server it serves: the app starts this process with its
    own environment, which may name another language than the one the server was set up in. Asked once when it starts as a program (2 s);
    with EFANTAS_LANG already set, or a server that answers without a language, tasks.i18n's own rule decides. A server that does not
    answer yet (the app may start both at once) is asked again at its first answer to a tool (_settle_language); until then the rule decides."""
    global _LANG_LATE
    if os.environ.get("EFANTAS_LANG"):
        return
    answered, lang = _ask_server_language()
    if lang:
        os.environ["EFANTAS_LANG"] = lang
    _LANG_LATE = not answered


def _settle_language():
    """Called after each answer from the server: a program whose server did not answer at its start asks once more now and speaks that
    language from then on (tasks.i18n reads DEFAULT at each call). A late ask that gets no answer waits _LANG_RETRY_S before the next, so a
    slow languages endpoint does not slow every tool down. Nothing to do otherwise."""
    global _LANG_LATE, _LANG_NEXT
    if not _LANG_LATE or time.monotonic() < _LANG_NEXT or not _LANG_ASKING.acquire(blocking=False):
        return
    try:
        if not _LANG_LATE or time.monotonic() < _LANG_NEXT:   # settled, or put off, by the ask that just ended
            return
        answered, lang = _ask_server_language()
        if not answered:
            _LANG_NEXT = time.monotonic() + _LANG_RETRY_S
            return
        if lang:
            os.environ["EFANTAS_LANG"] = lang
            i18n.DEFAULT = lang
        _LANG_LATE = False
    finally:
        _LANG_ASKING.release()


if __name__ == "__main__":                            # only as the MCP program — importing this module (tests, tools) asks nothing
    _adopt_server_language()
from tasks import i18n  # noqa: E402 — standard-library-only sentence machinery (deploy/pc_tools/tasks); this script's folder is on sys.path
try:                                              # supports both mcp 2.x (FastMCP renamed to MCPServer) and 1.x
    from mcp.server.mcpserver import MCPServer as _Server
    from mcp.server.mcpserver import Image as _Image
except ImportError:                               # pragma: no cover
    from mcp.server.fastmcp import FastMCP as _Server
    from mcp.server.fastmcp import Image as _Image

OPS = os.environ.get("EFANTAS_OPS_URL", "http://127.0.0.1:8790").rstrip("/")
mcp = _Server("efantas", instructions="Efantas video-analysis platform tools: operation status and logs, the common task API (photo and video analysis: task_capabilities → register_image → "
                                     "submit_task → make_plan → start_run → get_run; for a video, get_run_timeline gives the appearance spans), and write tools under the policy. "
                                     "When readiness is not ready, pass the reasons on as they are.")


_HOME = str(Path.home()) if "Path" in dir() else __import__("pathlib").Path.home().as_posix()
_SECRET_KEYS = ("api_key", "apikey", "token", "secret", "password", "authorization")


def _scrub(x, depth: int = 0):
    """Clean up a response: remove secret-value keys, home paths become ~, depth limit. The meaning of values is not changed."""
    if depth > 12:
        return "…"
    if isinstance(x, dict):
        return {k: _scrub(v, depth + 1) for k, v in x.items() if not any(sk in str(k).lower() for sk in _SECRET_KEYS)}
    if isinstance(x, list):
        return [_scrub(v, depth + 1) for v in x]
    if isinstance(x, str) and _HOME and x.startswith(_HOME):
        return "~" + x[len(_HOME):]
    return x


def _get(path: str, **params) -> dict:
    """GET on the operations web. **A 4xx is the server's answer** — return the body (error · reason) as-is. E.g. when no query is deployed,
    /api/search/capability says "no query is deployed" with a 409; turning that into an exception leaves the LLM
    seeing only a 'tool error' without knowing why. 5xx · connection failures are exceptions."""
    r = requests.get(OPS + path, params={k: v for k, v in params.items() if v not in (None, "")}, timeout=20)
    _settle_language()
    if 400 <= r.status_code < 500:
        try:
            d = r.json()
        except ValueError:
            d = {"error": r.text[:300]}
        return _scrub({**d, "http_status": r.status_code})
    r.raise_for_status()
    return _scrub(r.json())


@mcp.tool()
def get_summary(max_chars: int = 4000) -> dict:
    """**Summary view** — sized to read in one go: observation time · server instance_id · search (generation · query · run ID · state) ·
    chain name · whether the device is online · jobs in progress · command state counts. No secret values · absolute paths. For details use get_status/get_device_config/get_tasks."""
    st = _get("/api/state"); rt = _get("/api/runtime"); h = _get("/api/health")
    s = st.get("search") or {}
    out = {"observed_at": rt.get("observed_at"), "server": {"instance_id": (rt.get("server") or {}).get("instance_id"), "code": h.get("code"),
                                                          "uptime_s": h.get("uptime_s"), "mode": (rt.get("server") or {}).get("mode")},
           "search": {"generation": st.get("search_generation"), "status": s.get("status"), "query_id": s.get("query_id"),
                      "request": (s.get("request") or "")[:120], "run_id": (h.get("runner") or {}).get("run_id") or (rt.get("runtime") or {}).get("run_id"),
                      "note": (s.get("note") or "")[:200] or None},
           "chain": rt.get("chain"), "device": {"status": (rt.get("runtime") or {}).get("status"), "host": (rt.get("runtime") or {}).get("host"),
                                                "agent_age_s": (rt.get("runtime") or {}).get("agent_age_s")},
           "job": h.get("job"), "commands": (h.get("commands") or {}).get("states"), "truncated": False}
    txt = json.dumps(out, ensure_ascii=False)
    if len(txt) > max_chars:
        out["chain"] = None; out["truncated"] = True
    return out


@mcp.tool()
def get_status() -> dict:
    """Current search state (query · state · channels · deploy time), active CV chain (layers · models · engines · ON/OFF · Base), device metrics (RAM/GPU/CPU/power/temperature · sLLM · runner), jobs in progress."""
    st = _get("/api/state")
    dev = _get("/api/device")
    chain = [{k: L.get(k) for k in ("name", "type", "when", "model", "engine", "enabled", "base", "target_types", "tier")} for L in dev["chain"]["chain"]]
    d = dev.get("device") or {}
    return {"search": st.get("search"), "backend": st.get("backend"), "edge": st.get("edge"), "source": st.get("source"),
            "chain": chain, "manifest_synced": dev.get("manifest_synced"),
            "device": {k: d.get(k) for k in ("device", "ram_used_mb", "ram_total_mb", "gpu_pct", "cpu_pct", "power_w", "temp_gpu", "sllm", "runner")},
            "job": dev.get("job"), "edge_sync": st.get("edge_sync"), "events_in_memory": len(st.get("events") or [])}


@mcp.tool()
def query_logs(store: str = "events", limit: int = 50, camera: str | None = None, q: str | None = None, kind: str | None = None) -> dict:
    """Query logs. store: events (match events + upper-LLM reports) | edge (edge sLLM reports) | llm_cv (compile · model choice · deploy · fallback decisions) | chat (chat).
    Filter by camera ID with camera, by contained text with q, by entry kind with kind. Newest first, limit ≤ 1000."""
    d = _get("/api/logs", store=store, limit=min(max(int(limit), 1), 1000), camera=camera, q=q, kind=kind)
    rows = d.get("rows", [])
    if store == "events":                        # summarize, leaving out large fields (snapshot paths etc.)
        rows = [{k: v for k, v in e.items() if k not in ("snapshot", "thumbnail_jpeg_b64", "raw")} for e in rows]
    return _outbound_urls({"store": store, "count": len(rows), "rows": rows})   # alarm picture URLs (thumb_url) also follow the outbound-picture rule


@mcp.tool()
def get_stats(minutes: int = 60) -> dict:
    """Stats for the last N minutes: match event counts (per camera · per query · per relation), number of completed upper-LLM reports, device averages (FPS · GPU · power, last 10 minutes of history), time of the last event."""
    since = time.time() - int(minutes) * 60
    ev = _get("/api/logs", store="events", limit=1000).get("rows", [])
    def ts(e):
        try:
            return time.mktime(time.strptime((e.get("ts") or e.get("timestamp") or "")[:19], "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            return 0.0
    recent = [e for e in ev if ts(e) >= since and e.get("event") == "query_match"]
    mon = _get("/api/monitor")
    hist = [h for h in (mon.get("history") or []) if isinstance(h, dict)]
    def avg(key):
        vals = [h[key] for h in hist if isinstance(h.get(key), (int, float))]
        return round(sum(vals) / len(vals), 2) if vals else None
    pipe = mon.get("pipeline") or {}
    return {"window_min": int(minutes), "matches": len(recent),
            "by_camera": dict(Counter(e.get("camera") for e in recent)),
            "by_query": dict(Counter(e.get("query_id") for e in recent)),
            "by_relation": dict(Counter((e.get("relation") or {}).get("type") for e in recent if e.get("relation"))),
            "reports_done": sum(1 for e in recent if e.get("report")),
            "last_event": max((e.get("ts") or e.get("timestamp") or "" for e in recent), default=None),
            "device_avg_10min": {"gpu_pct": avg("gpu_pct"), "power_w": avg("power_w"), "cpu_pct": avg("cpu_pct"), "samples": len(hist)},
            "pipeline_now": {k: pipe.get(k) for k in ("fps", "ms_a", "ms_clip", "detected", "persons", "matches_total", "query_id") if k in pipe},
            "offline_analyses": len(_get("/api/offline").get("results") or [])}


# ──────────────────── write tools + confirmation · permission policy ────────────────────
# policy EFANTAS_MCP_WRITE = off | confirm (default) | on
#   off     — all write tools are refused (read-only server)
#   confirm — a write tool call only creates a 'reservation ticket'. The LLM shows the plan to the user, then executes it with confirm(ticket) (within 120 s).
#   on      — executes immediately (for automation · demos). Every execution is recorded in ~/efantas_events/logs/mcp_audit.jsonl.
import secrets
from pathlib import Path
try:
    from mcp.types import ToolAnnotations
    try:                                          # mcp 2.x: snake_case fields
        _WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False)
        _READ = ToolAnnotations(read_only_hint=True)
    except Exception:                             # mcp 1.x: camelCase
        _WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False)
        _READ = ToolAnnotations(readOnlyHint=True)
except Exception:                                 # pragma: no cover
    _WRITE = _READ = None

POLICY = os.environ.get("EFANTAS_MCP_WRITE", "confirm").lower()
AUDIT = Path.home() / "efantas_events" / "logs" / "mcp_audit.jsonl"
_pending: dict[str, dict] = {}


def _audit(**fields):
    try:
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        with open(AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **fields}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _post(path: str, body: dict) -> dict:
    r = requests.post(OPS + path, json=body, timeout=60)
    _settle_language()
    try:
        d = r.json()
    except ValueError:
        d = {"raw": r.text[:300]}
    if not r.ok:
        raise RuntimeError(f"{path} → HTTP {r.status_code}: {d.get('error') or d}")
    return d


def _write(action: str, path: str, body: dict, summary: str) -> dict:
    """Execute or reserve according to the policy. The returned dict has status: executed | pending | denied"""
    if POLICY == "off":
        _audit(action=action, status="denied", summary=summary)
        return {"status": "denied", "message": i18n.t("mcp_server._write.write_off")}
    if POLICY == "confirm":
        for k, v in list(_pending.items()):        # clean up expired ones
            if time.time() - v["at"] > 120:
                _pending.pop(k, None)
        ticket = secrets.token_hex(3)
        _pending[ticket] = {"action": action, "path": path, "body": body, "summary": summary, "at": time.time()}
        _audit(action=action, status="pending", ticket=ticket, summary=summary)
        return {"status": "pending", "ticket": ticket, "summary": summary,
                "message": i18n.t("mcp_server._write.pending")}
    res = _post(path, body)
    _audit(action=action, status="executed", summary=summary, result=res)
    return {"status": "executed", "summary": summary, "result": res}


@mcp.tool(annotations=_WRITE)
def confirm(ticket: str) -> dict:
    """Execute a write operation reserved under the confirm policy. Pass the ticket returned by start_search/stop_search/set_layer/run_offline/set_edge_prompt/set_report_policy/set_aux_group."""
    t = _pending.pop(ticket, None)
    if not t:
        return {"status": "error", "message": i18n.t("mcp_server.confirm.no_ticket")}
    if time.time() - t["at"] > 120:
        return {"status": "error", "message": i18n.t("mcp_server.confirm.expired")}
    res = _post(t["path"], t["body"])
    _audit(action=t["action"], status="executed", ticket=ticket, summary=t["summary"], result=res)
    return {"status": "executed", "summary": t["summary"], "result": res}


@mcp.tool(annotations=_WRITE)
def start_search(request: str, source: str | None = None, max_persons: int | None = None, conf_a: float | None = None,
                 min_person_h: int | None = None, max_fps: float | None = None, idle_fps: float | None = None) -> dict:
    """Start a real-time edge search from a natural-language request (query compile → embedding → deploy → runner). source: camera number ('0') or a Jetson file path; comma-separated for multiple channels.
    A search already running is replaced. If the policy is confirm, only a ticket is returned."""
    body = {k: v for k, v in {"request": request, "source": source, "max_persons": max_persons, "conf_a": conf_a,
                              "min_person_h": min_person_h, "max_fps": max_fps, "idle_fps": idle_fps}.items() if v is not None}
    return _write("start_search", "/api/search", body, i18n.t("mcp_server.start_search.summary", request=str(request),
                                                              source=str(source or i18n.t("mcp_server.start_search.current_source"))))


@mcp.tool(annotations=_WRITE)
def stop_search() -> dict:
    """Stop the real-time search (ends the edge runner, clears autostart)."""
    return _write("stop_search", "/api/search/stop", {}, i18n.t("mcp_server.stop_search.summary"))


@mcp.tool(annotations=_WRITE)
def set_layer(name: str, enabled: bool | None = None, base: bool | None = None, target_types: str | None = None) -> dict:
    """Turn a chain layer ON/OFF · set it as Base · set its applicable target types (comma-separated: 'person,vehicle'; '' clears them). Base and the main matcher cannot be turned off. Takes effect when the runner restarts."""
    body = {"name": name}
    if enabled is not None:
        body["enabled"] = enabled
    if base:
        body["base"] = True
    if target_types is not None:
        body["target_types"] = target_types
    return _write("set_layer", "/api/device/layer", body, i18n.t("mcp_server.set_layer.summary", name=str(name), body=str(body)))


@mcp.tool(annotations=_WRITE)
def run_offline(request: str, source: str, max_persons: int | None = None, conf_a: float | None = None, min_person_h: int | None = None) -> dict:
    """Start an offline analysis job on recorded video (Jetson file path). A running real-time search is stopped. Results: query_logs(store='events', kind='offline_analysis') or the recorded-analysis page of the operations web."""
    body = {k: v for k, v in {"request": request, "source": source, "max_persons": max_persons, "conf_a": conf_a, "min_person_h": min_person_h}.items() if v is not None}
    return _write("run_offline", "/api/offline", body, i18n.t("mcp_server.run_offline.summary", request=str(request), source=str(source)))


@mcp.tool(annotations=_WRITE)
def set_edge_prompt(scene: str, report_style: str = "") -> dict:
    """Change only the edge sLLM prompt (scene description · report guidelines) of the active query and restart the runner (no recompile, about 5 s)."""
    return _write("set_edge_prompt", "/api/search/edge", {"scene": scene, "report_style": report_style},
                  i18n.t("mcp_server.set_edge_prompt.summary", scene=str(scene), report_style=str(report_style)))


@mcp.tool(annotations=_READ)
def get_promotion() -> dict:
    """Promotion stage of models · components (candidate → canary trial → promoted to production; demoted when rolled back).
    **Promotion is a human decision** — do not promote or demote anything yourself. Use this to report the state and its grounds to the user.
    `accepted_limits` are limits accepted when it passed — being promoted does not make those limits go away.
    Among `monitor_conditions`, those with `mechanical=false` cannot be computed live (they need ground truth)."""
    return _get("/api/promotion")


@mcp.tool(annotations=_READ)
def get_feedback(query_id: str | None = None) -> dict:
    """Aggregate of the true/false positive marks users left on reports.
    **These are not labels** — do not treat them as equivalent to reviewed ground truth, and do not use them as an accuracy metric either.
    They have three uses: seeing under which conditions it goes wrong · setting review priorities · adding evidence on which attribute group
    is weak (read together with weak_group from `get_capability`).
    Only entries with `linked_to_session` can later be confirmed by reviewing that segment."""
    return _outbound_urls(_get(f"/api/events/feedback?query_id={query_id}" if query_id else "/api/events/feedback"))


@mcp.tool(annotations=_READ)
def get_local_llm_options() -> dict:
    """Local LLMs that can run on this PC — specs (GPU · RAM · disk) · measured list (score on the 15 interpretation sentences · speed · GPU memory needed · license) ·
    fit verdict (gpu / gpu_shared / cpu / too_big) · whether installed · in use · recommendation. Use it to explain the options to a user who wants to work without an external LLM.
    **Installation is decided by the user in the app or the install script** (multi-GB download · LLM restart) — do not start an installation yourself.
    Scores were measured with this project's evaluation sentences on the device in `measured.device` — do not present them as a general performance ranking."""
    return _get("/api/llm/local")


@mcp.tool(annotations=_READ)
def get_device_config() -> dict:
    """What state the device configuration is in now — **requested configuration / actually applied configuration / previous configuration you can revert to**.
    'Applied' has two stages: whether the manifest reached the device (`applied.manifest_synced`) and
    whether the runner is up with that configuration (`applied.runner`). **Do not lump the two together as 'applied'** —
    a state where only the manifest changed and the runner still runs the old configuration really happens.
    `revertible` is the previous configuration that can be restored; the runner still needs a restart after reverting."""
    return _get("/api/device/config")


@mcp.tool(annotations=_READ)
def get_tasks() -> dict:
    """All work currently running, in **one shape** — deploy · offline execution slots and training jobs.
    state: idle | running | waiting_human | done | failed | cancelled.
    `waiting_human` means a person must do something (review · approval) for it to proceed — tell the user so.
    `kind=execution` is the execution slot that runs only one thing at a time, and `detail.runs` says what it runs."""
    return _get("/api/tasks")


@mcp.tool(annotations=_READ)
def get_capability(query_id: str | None = None) -> dict:
    """Capability check — how well the current chain can handle this request. Checks the deployed query (or the stored query of query_id)
    against the detector classes · measured matcher accuracy · relation limits, and reports tags.
    verdict: ok | degraded | cannot. Tags: missing_class / weak_group / no_evidence / relation_limit / aux_group.
    **Do not leave these limits out when reporting** — results filtered by low-accuracy conditions must not be stated as certain.
    If weak_group · no_evidence is present, that group is a candidate to strengthen with a training job (start_training_job)."""
    return _get(f"/api/search/capability?query_id={query_id}" if query_id else "/api/search/capability")


@mcp.tool(annotations=_READ)
def get_training_jobs(job_id: str | None = None) -> dict:
    """Training job status. Shows jobs with work left for a person (review · approval). With job_id, that job's full history."""
    return _get(f"/api/train/{job_id}") if job_id else _get("/api/train")


@mcp.tool(annotations=_WRITE)
def start_training_job(query: str, source_id: str, target_state: str = "riding", labels: int = 40, pairs: int = 30, collect_min: int = 25) -> dict:
    """Create a collect→review→train→candidate job. There is no automatic promotion — review and approval are done by a person. Target numbers are taken as arguments."""
    body = {"query": query, "source_id": source_id, "target_state": target_state, "labels": labels, "pairs": pairs, "collect_min": collect_min}
    return _write("start_training_job", "/api/train", body, i18n.t("mcp_server.start_training_job.summary", query=str(query), source_id=str(source_id),
                                                                     labels=str(labels), pairs=str(pairs)))


@mcp.tool(annotations=_WRITE)
def advance_training_job(job_id: str, approve_as: str | None = None) -> dict:
    """Move a training job to the next stage. If the review target is not met, it keeps waiting. approve_as is the approval record (only with the user's consent)."""
    body = {"approve_as": approve_as} if approve_as else {}
    return _write("advance_training_job", f"/api/train/{job_id}/advance", body, i18n.t("mcp_server.advance_training_job.summary", job_id=str(job_id))
                  + (i18n.t("mcp_server.advance_training_job.approve", approve_as=str(approve_as)) if approve_as else ""))


@mcp.tool(annotations=_READ)
def get_aux_group() -> dict:
    """State of the auxiliary group riding (auxiliary model for telling riders apart) — attached candidate · approver · whether the runner applies it (rollback switch)."""
    return _get("/api/search/aux")


@mcp.tool(annotations=_WRITE)
def set_aux_group(enabled: bool) -> dict:
    """Rollback switch for the auxiliary group riding. false = restart the runner geometry-only (--riding-aux off), true = apply it again. The query is not recompiled (about 5 s)."""
    return _write("set_aux_group", "/api/search/aux", {"enabled": bool(enabled)},
                  i18n.t("mcp_server.set_aux_group.summary", state=i18n.t("mcp_server.set_aux_group.applied") if enabled else i18n.t("mcp_server.set_aux_group.released")))


@mcp.tool(annotations=_READ)
def get_report_policy() -> dict:
    """The active query's report priority policy and the allowed keys · meanings · defaults. The report interval (cooldown_s) is fixed; within it, candidate pairs are sorted in priority order and only the first pair is reported."""
    return _get("/api/search/policy")


@mcp.tool(annotations=_WRITE)
def set_report_policy(priority: list[str], object_class_order: list[str] | None = None) -> dict:
    """Change only the report priority and restart the runner (no recompile). priority keys: state_margin (confidence that the target is in a reportable state) · recent_match (just matched) ·
    size (large and close) · track_age (tracked for long) · object_class_order (counterpart class order) · proximity (pair closer together). When the domain changes, only this order needs changing."""
    body = {"priority": list(priority), "object_class_order": list(object_class_order or [])}
    return _write("set_report_policy", "/api/search/policy", body, i18n.t("mcp_server.set_report_policy.summary", priority=str(body['priority']))
                  + (i18n.t("mcp_server.set_report_policy.class_order", order=str(body['object_class_order'])) if body["object_class_order"] else ""))


# ──────────────────── common task API v1 ────────────────────
# Calls the same /api/v1 as the app — run IDs · states · results are the same (runs started in the app are visible here, and runs started here can be stopped in the app).
# Permissions: reading (read) always. Photo analysis (analyze — register · task · plan · run · stop) does not change device state, so it runs without tickets but is audit-logged,
# and is refused when EFANTAS_MCP_WRITE=off. Live watching (watch) · settings changes (configure) · face-related features are not in these tools (the server requires confirmation in the app).
_ANALYZE = _WRITE


def _v1(method: str, path: str, body: dict | None = None, **params) -> dict:
    """Return the v1 envelope as-is (a 4xx is the server's answer too). 5xx · connection failures are exceptions."""
    r = requests.request(method, OPS + "/api/v1" + path, json=body, params={k: v for k, v in params.items() if v not in (None, "")}, timeout=60)
    _settle_language()
    try:
        d = r.json()
    except ValueError:
        d = {"error": {"code": "bad_response", "message": r.text[:300], "retryable": False}}
    if r.status_code >= 500:
        raise RuntimeError(f"/api/v1{path} → HTTP {r.status_code}: {d.get('error')}")
    return _scrub({**d, "http_status": r.status_code})


def _analyze_allowed(action: str, summary: str):
    if POLICY == "off":
        _audit(action=action, status="denied", summary=summary)
        return {"status": "denied", "message": i18n.t("mcp_server._analyze_allowed.analyze_off")}
    return None


@mcp.tool(annotations=_READ)
def task_capabilities() -> dict:
    """Capability list of the common task API: implemented blocks (BlockSpec) · detectors (concepts they can find · licenses) · devices · input kinds · supported actions.
    Read it before writing a TaskSpec — actions · conditions not listed here are rejected as unsupported at the planning stage (conditions are never silently dropped).
    The response's task_spec_guide has the match expression grammar and example specs (counting · license plate text · person attributes · color of an object outside the list)."""
    r = _v1("GET", "/capabilities")
    if isinstance(r, dict) and isinstance(r.get("data"), dict):
        r["task_spec_guide"] = TASK_SPEC_GUIDE
    return r


@mcp.tool(annotations=_ANALYZE)
def register_image(path: str) -> dict:
    """Register an image · video file on the server PC (absolute path) as an input → input_id (kind image|video). It is pinned at registration (if the original changes, the pre-run check blocks it).
    Videos support count (scope unique_tracks · appearances) · find · track, and conditions on the output target's own attributes · license plate text · selected target."""
    denied = _analyze_allowed("register_image", path)
    if denied:
        return denied
    _audit(action="register_image", status="executed", summary=path)
    return _v1("POST", "/inputs", {"path": path})


@mcp.tool(annotations=_ANALYZE)
def register_video(path: str) -> dict:
    """Register a video file on the server PC (absolute path) as an input → input_id (kind video). The same registration as register_image — kept separate so the name shows it is a video.
    Videos support count (scope unique_tracks · appearances) · find · track, and conditions on the output target's own attributes · license plate text. See appearance segments with get_run_timeline."""
    denied = _analyze_allowed("register_video", path)
    if denied:
        return denied
    _audit(action="register_video", status="executed", summary=path)
    r = _v1("POST", "/inputs", {"path": path})
    kind = ((r.get("data") or {}).get("input") or {}).get("kind") if isinstance(r, dict) else None
    if kind and kind != "video":                                       # a photo was given — it is registered, so just point that out
        r["note"] = i18n.t("mcp_server.register_video.not_video", kind=str(kind))
    return r


@mcp.tool(annotations=_ANALYZE)
def capture_frame(input_id: str, pts_s: float) -> dict:
    """Question-time capture: pin the scene at pts_s seconds of a registered video (input_id) as a photo input → new input_id (kind image; source holds the original video · frame number).
    "What is that vehicle?" flow: capture_frame → submit_task (find, concept vehicle or anything) → make_plan → start_run → look at the numbered box picture yourself with
    get_evidence_image and answer. Number = the trailing number of the object ID (car_3 → number 3). For "track number 3", use that run_id:object_id as the selected condition value."""
    denied = _analyze_allowed("capture_frame", f"{input_id}@{pts_s}")
    if denied:
        return denied
    _audit(action="capture_frame", status="executed", summary=f"{input_id}@{pts_s}")
    return _v1("POST", "/inputs", {"from_input": input_id, "pts_s": float(pts_s)})


@mcp.tool(annotations=_READ)
def search_models(concept: str, source: str = "hf", limit: int = 12) -> dict:
    """Search model sources for candidate detection models that find targets the registered detector (COCO) does not cover (installs nothing). concept is an English common noun (e.g. pothole).
    source: hf (Hugging Face, installable) · kaggle (search only) · roboflow (search only, when the server has an API key). Each candidate comes with its format · license · whether it can be used now, and why.
    Installation is chosen by the user in the app (it downloads from the internet) — this tool does not install. Installed target names are in model_library.installed of task_capabilities."""
    return _v1("GET", "/models/search", concept=concept, source=source, limit=limit)


@mcp.tool(annotations=_READ)
def get_quick_answer_quote(input_id: str, text: str) -> dict:
    """Quote for an 'external LLM quick answer': what would be sent and what it would cost if the input (photo · video · session) and the question were sent as-is to the external LLM registered on the server.
    Sends nothing. Such an answer has no evidence such as boxes · segments — if evidence is needed, use the submit_task path. Show the quote to the user and let them choose."""
    return _v1("POST", "/quick_answers/quote", {"input_id": input_id, "text": text})


@mcp.tool(annotations=_ANALYZE)
def start_quick_answer(input_id: str, text: str, expected_quote_id: str, consent_external_send: bool = False, command_id: str | None = None) -> dict:
    """Start an 'external LLM quick answer'. Call it with consent_external_send=true **only when the user has seen the quote and agreed to the external send**.
    expected_quote_id is the number of the quote shown to the user via get_quick_answer_quote (if it changed: 409 quote_changed — show it again).
    Read the result with get_quick_answer. When relaying the answer, also say that 'it is the external LLM's answer and has no evidence'."""
    denied = _analyze_allowed("start_quick_answer", f"{input_id} {text[:60]}")
    if denied:
        return denied
    cmd = command_id or f"mcp_qa_{secrets.token_hex(6)}"
    _audit(action="start_quick_answer", status="executed", summary=f"{input_id} consent={bool(consent_external_send)} ({cmd})")
    return _v1("POST", "/quick_answers", {"input_id": input_id, "text": text, "expected_quote_id": expected_quote_id, "command_id": cmd,
                                           "consent": {"external_send": bool(consent_external_send)}})


@mcp.tool(annotations=_READ)
def get_quick_answer(quick_answer_id: str, wait_s: float = 0) -> dict:
    """Quick answer record (state · answer · tokens used · cost). With wait_s, waits up to that many seconds for it to finish (max 60)."""
    end = time.time() + max(0.0, min(float(wait_s), 60.0))
    while True:
        d = _v1("GET", f"/quick_answers/{quick_answer_id}")
        st = ((d.get("data") or {}).get("quick_answer") or {}).get("state")
        if st != "running" or time.time() >= end or d.get("error"):
            return d
        time.sleep(0.5)


@mcp.tool(annotations=_READ)
def list_sessions() -> dict:
    """List of open camera · screen sessions (state active · stalled, input_id, kind · target name, buffer length). Sessions are turned on only by the user in the app —
    they cannot be started with this tool. If there is no session, ask the user to turn one on in the app."""
    return _v1("GET", "/sessions")


@mcp.tool(annotations=_ANALYZE)
def capture_session_frame(session_id: str, seconds_ago: float = 0.0, clip_s: float | None = None) -> dict:
    """Pin the 'question-time' scene of an open session as an input. By default one photo (seconds_ago seconds ago, within the buffer) → new input_id (kind image).
    With clip_s, the last that many seconds become a video input (for counting or following a scene that just went by). After that: submit_task → make_plan → start_run."""
    denied = _analyze_allowed("capture_session_frame", f"{session_id} ago={seconds_ago} clip={clip_s}")
    if denied:
        return denied
    _audit(action="capture_session_frame", status="executed", summary=f"{session_id} ago={seconds_ago} clip={clip_s}")
    body = {"from_session": session_id, **({"clip_s": float(clip_s)} if clip_s else {"seconds_ago": float(seconds_ago)})}
    return _v1("POST", "/inputs", body)


@mcp.tool(annotations=_READ)
def get_evidence_image(evidence_id: str, max_side: int = 1280):
    """Return one evidence image as a picture (the scene with boxes · numbers drawn; for video, the target's representative scene). Use it when the calling LLM looks at it itself to answer "what is this?".
    If the long side exceeds max_side (320~2048), it is scaled down. Do not invent anything that is not in the picture; read the numbers together with the result entries (get_run).
    People's faces come according to the user's 'outbound pictures' face-blur setting (default: a picture with all faces blurred). If a blurred picture cannot be provided, it is an error — the original is not given instead.
    Blurring can be turned off only by the user in the app — do not ask for unblurred pictures; if needed, tell the user about that setting."""
    import io
    r = requests.get(f"{OPS}/api/v1/evidence/{evidence_id}", params={"face_safe": "outbound"}, timeout=60)   # per the outbound-picture face-blur setting — if it must blur and cannot, an error (the original is not given)
    _settle_language()
    if r.status_code == 409:
        try:
            return {"error": r.json().get("error")}
        except ValueError:
            return {"error": {"code": "face_safe_unavailable", "message": i18n.t("mcp_server.get_evidence_image.face_safe_unavailable"), "retryable": False}}
    if r.status_code != 200:
        return {"error": {"code": "evidence_not_found", "message": i18n.t("mcp_server.get_evidence_image.not_received", status=str(r.status_code)), "retryable": False}}
    data = r.content
    try:
        from PIL import Image as _PI
        im = _PI.open(io.BytesIO(data))
        side = max(320, min(int(max_side), 2048))
        if max(im.size) > side:
            im.thumbnail((side, side))
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="JPEG", quality=88)
            data = buf.getvalue()
    except Exception:                                                # noqa: BLE001 — if it cannot be scaled down, the received picture as-is
        pass
    return _Image(data=data, format="jpeg")


@mcp.tool(annotations=_ANALYZE)
def interpret_request(text: str, input_id: str, llm: str = "auto", selection: str | None = None, example: str | None = None,
                      identity: str | None = None, reply: str | None = None) -> dict:
    """The server's built-in LLM turns a natural-language request into a TaskSpec (3-2). 201: the stored task with an interpretation summary · assumptions; 200: a clarification question (clarification).
    If the clarification's reason is inexpressible_request, part of the request cannot be done now — relay the question to the user as-is and send the answer the user chose back as reply
    (text exactly as the original request, reply exactly as the text in clarification.options). clarification.origin server means the server asked (reason: unused_role ·
    interpretation_incomplete); model means the interpretation model asked. If interpretation.unexpressed · warnings of a 201 hold 'parts of the request the spec could not express', say that those parts were left out when relaying the result (if the same turn has an unexpressed_hints field, that part may have been captured in the plan's text conditions — target · operator · value —: have the user check that the conditions match the request).
    Clients that can write a TaskSpec directly get more accurate results with submit_task. Show the interpretation to the user and get confirmation before running.
    selection: the target the user chose ('<run_id>:<object_id>' or 'box:x1,y1,x2,y2@seconds') — give it when the request points at something, as in "track this" (input_id is a video).
    example: a reference picture ('<photo input_id>' or '<input_id>#x1,y1,x2,y2') — give it when the request points at a reference picture, as in "find the same character as in this picture" (register it first with register_image).
    identity: person_id of a reference person (from the list in get_identity_status) — give it when the request points at a registered person, as in "how many times does this person appear?". Refused when person identification is off."""
    denied = _analyze_allowed("interpret_request", text[:80])
    if denied:
        return denied
    _audit(action="interpret_request", status="executed", summary=text[:120])
    return _v1("POST", "/tasks", {"text": text, "input_id": input_id, "llm": llm, **({"selection": selection} if selection else {}),
                                  **({"example": example} if example else {}), **({"identity": identity} if identity else {}),
                                  **({"reply": reply} if reply else {})})


@mcp.tool(annotations=_READ)
def get_identity_status() -> dict:
    """State of real-person identification (faces): whether it is on · the live switch · retention period · decision criteria · anonymous IDs of registered reference persons (name tags · sources · face pictures are not given).
    Off by default, and **this tool cannot turn it on or register references** — the user agrees to the terms in the app settings, turns it on, and adds reference photos themselves.
    The feature that collects person photos from the internet (collect_enabled) is separately off too; turning it on · starting a collection · approving candidates is done only by the user in the app — do not offer to do it for them.
    Collected references are not used for live (camera · screen) identification by default (collected_realtime_enabled, separate consent). If refused, relay the reason as-is.
    If it is off, relay as-is: "Not available (policy) — the user can turn it on in the app settings". If it is on, use person_id as the condition value:
    {kind: attribute, attribute: 'identity', operator: equals, value: '<person_id>'} (person role, one person at a time).
    Results can be wrong — also pass on to the user the notice not to disadvantage anyone based on the result alone.
    person_phrases_enabled is a switch independent of person identification: whether to accept conditions that pick people with words not in the attribute list (free phrases about people). Off by default, and
    this too is turned on by the user agreeing to the terms in the app settings — this tool cannot turn it on. When it is off, such plans are refused with policy_person_phrase_disabled; relay the reason as-is.
    face_blur is the face-blur setting: per category, whether it blurs now (categories.*.blur — app_*: the app screen, out_*: outbound pictures, including the pictures these tools receive). Blurring is the default, and
    turning blurring off requires the user to agree to the terms in the app — this tool cannot turn it off."""
    return _v1("GET", "/identity", view="public")


@mcp.tool(annotations=_ANALYZE)
def submit_task(task_spec: dict, request: str | None = None) -> dict:
    """Register a TaskSpec (contracts/v0/task.schema.json). Format · semantic errors come back as 422 with their location.
    Fields without meaning are filled in when empty (recorded in the response's filled): spec_version, task_id (new ID), request (this tool's request argument, or a note meaning "direct MCP spec" in the server's language),
    output.evidence (["boxes"]). Conditions · roles · values are not touched.
    match expression: {"semantics":"strict","expr": expr} — expr = {"op":"condition","condition_id":..} | {"op":"all"|"any","args":[expr..]} | {"op":"not","arg":expr}
              | {"op":"at_least","k":integer,"args":[expr..]}. Without conditions, do not write match.
    Example: number of people in a photo = action "count", roles [{role_id:"person", concept:"person"}], conditions [], aggregate {kind:"count", of:"person", scope:"frame"},
    output {kind:"answer", evidence:["boxes"], role_id:"person"}, inputs [{input_id, kind:"image"}]. More examples: task_spec_guide of task_capabilities."""
    spec, filled = _fill_task(task_spec, request)
    denied = _analyze_allowed("submit_task", str(spec.get("task_id")))
    if denied:
        return denied
    _audit(action="submit_task", status="executed", summary=str(spec.get("task_id")))
    r = _v1("POST", "/tasks", {"task_spec": spec})
    if isinstance(r, dict):
        if filled:
            r["filled"] = filled
        errs = ((r.get("error") or {}).get("details") or {}).get("errors") or []
        if any(str(e.get("path", "")).startswith("/match") for e in errs if isinstance(e, dict)):
            r["hint"] = TASK_SPEC_GUIDE["match"]
    return r


def _fill_task(spec: dict, request: str | None) -> tuple[dict, list]:
    """Fill only required fields that carry no meaning — cuts down the three or four resubmissions a first-time LLM made over format."""
    out, filled = dict(spec or {}), []
    if not out.get("spec_version"):
        out["spec_version"] = "efantas.task/v0"; filled.append("spec_version")
    if not out.get("task_id"):
        out["task_id"] = f"mcp_t_{time.strftime('%Y%m%d%H%M%S')}_{os.urandom(3).hex()}"; filled.append("task_id")
    if not out.get("request"):
        out["request"] = (request or "").strip() or i18n.t("mcp_server._fill_task.direct_spec"); filled.append("request")
    if isinstance(out.get("output"), dict) and not out["output"].get("evidence"):
        out["output"] = {**out["output"], "evidence": ["boxes"]}; filled.append("output.evidence")
    return out, filled


TASK_SPEC_GUIDE = {
    "match": 'Required when there are conditions: {"semantics": "strict", "expr": expression}. expression = {"op":"condition","condition_id":"c1"} | {"op":"all","args":[expression,..]} | '
             '{"op":"any","args":[..]} | {"op":"not","arg":expression} | {"op":"at_least","k":2,"args":[..]}. E.g. {"semantics":"strict","expr":{"op":"all","args":'
             '[{"op":"condition","condition_id":"c1"},{"op":"condition","condition_id":"c2"}]}}',
    "rules": ["If the request has a part the spec cannot hold (capabilities.not_expressible: relations between two targets · areas · time conditions · comparisons · general text reading · scene questions · measurements · alerts …), "
              "do not quietly submit a spec without that part — tell the user what cannot be done and confirm whether to go on with the narrowed request. Say what was left out when you report the result too",
              "A role's concept is a detector concept (capabilities.models[].concepts) or a Korean alias. An object outside the list is an English common noun (open-vocabulary detection, e.g. tumbler)",
              "A license-plate text condition is kind text on a child role (parent_role_id = the car role), and the output is the car role",
              "Attribute names and values follow capabilities.attributes.targets. Do not widen words outside the vocabulary — if they describe the target's own appearance, posture or state, "
              "write them as an English name and a lowercase English phrase (capabilities.attributes.free_phrases, e.g. {attribute:'state', value:'dented'}). The run does not judge such conditions; "
              "it only returns candidates that need confirmation (get_run_confirmation). Such conditions about people are refused with policy_person_phrase_disabled while the settings switch (off by default) is off",
              "For count, aggregate is {kind:count, of:role, scope:frame} and output.role_id is that role. For a photo, output.kind is answer",
              "For a video, scope is unique_tracks (how many animals or people — the number of distinct targets linked by appearance) or appearances (how many times it appears — the sum of appearance spans). Attribute conditions apply only to the output target itself (majority over its observations)",
              "Words that narrow the kind, such as a dog breed or variety, go into concept as an English name (e.g. german shepherd) — only attributes such as color become conditions",
              "If the kind of target is unknown, concept 'anything' (everything the detector knows) — used to get numbered boxes in a captured photo (capture_frame)",
              "To follow only a selected target: a video input + action track + the condition {kind: attribute, attribute: 'selected', operator: equals, value: '<run_id>:<object_id>'} "
              "(an object found in a capture of that video, or a target of a run on that video). The same condition with count + scope appearances answers 'how many times does it come back?'",
              "For domains other than people (e.g. warehouse_demo worker helmets), use the group names and labels of capabilities.attributes.other_domains as they are (groups with two labels take true/false)",
              "For a target you cannot name (a character · a logo · a particular object), register a reference picture with register_image and use the condition {kind: attribute, attribute: 'example', operator: equals, "
              "value: '<reference picture input_id>'} (for a region only, '<input_id>#x1,y1,x2,y2'). The score is a similarity with no measured accuracy. People are not searched with this condition",
              "A specific real person only when person identification is on (get_identity_status) and the user has registered a reference photo in the app: on the person role, the condition {kind: attribute, "
              "attribute: 'identity', operator: equals, value: '<person_id>'}. When it is off, the plan is unsupported (policy_identity_disabled) — do not look for the person another way"],
    "examples": {
        "count_people": {"action": "count", "roles": [{"role_id": "person", "concept": "person"}], "conditions": [],
                         "aggregate": {"kind": "count", "of": "person", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}},
        "plate_contains": {"action": "find", "roles": [{"role_id": "car", "concept": "vehicle"}, {"role_id": "plate", "concept": "license plate", "parent_role_id": "car"}],
                           "conditions": [{"condition_id": "has_098", "role_id": "plate", "kind": "text", "operator": "contains", "value": "098"}],
                           "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "has_098"}},
                           "output": {"kind": "answer", "evidence": ["crop", "text"], "role_id": "car"}},
        "person_attributes": {"action": "find", "roles": [{"role_id": "person", "concept": "person"}],
                              "conditions": [{"condition_id": "beanie", "role_id": "person", "kind": "attribute", "attribute": "headwear.type", "operator": "equals", "value": "beanie"},
                                             {"condition_id": "leather", "role_id": "person", "kind": "attribute", "attribute": "outerwear.material", "operator": "equals", "value": "leather"}],
                              "match": {"semantics": "strict", "expr": {"op": "all", "args": [{"op": "condition", "condition_id": "beanie"}, {"op": "condition", "condition_id": "leather"}]}},
                              "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}},
        "object_color": {"action": "find", "roles": [{"role_id": "tumbler", "concept": "tumbler"}],
                         "conditions": [{"condition_id": "pink", "role_id": "tumbler", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "pink"}],
                         "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "pink"}},
                         "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "tumbler"}},
        "video_appearances": {"action": "count", "roles": [{"role_id": "dog", "concept": "german shepherd"}],
                              "conditions": [{"condition_id": "brown", "role_id": "dog", "kind": "attribute", "attribute": "color", "operator": "equals", "value": "brown"}],
                              "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "brown"}},
                              "aggregate": {"kind": "count", "of": "dog", "scope": "appearances"},
                              "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "dog"}},
        "track_selected": {"action": "track", "roles": [{"role_id": "target", "concept": "vehicle"}],
                           "conditions": [{"condition_id": "sel", "role_id": "target", "kind": "attribute", "attribute": "selected", "operator": "equals",
                                           "value": "<run_id of the capture run>:<object_id>"}],
                           "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "sel"}},
                           "output": {"kind": "events", "evidence": ["boxes"], "role_id": "target"}},
        "count_person_appearances": {"action": "count", "roles": [{"role_id": "person", "concept": "person"}],
                                     "conditions": [{"condition_id": "who", "role_id": "person", "kind": "attribute", "attribute": "identity", "operator": "equals",
                                                     "value": "<person_id>"}],
                                     "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "who"}},
                                     "aggregate": {"kind": "count", "of": "person", "scope": "appearances"},
                                     "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}},
        "find_by_example": {"action": "find", "roles": [{"role_id": "target", "concept": "character"}],
                            "conditions": [{"condition_id": "ex", "role_id": "target", "kind": "attribute", "attribute": "example", "operator": "equals",
                                            "value": "<reference picture input_id>"}],
                            "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "ex"}},
                            "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "target"}}},
    "note": "The examples have no spec_version · task_id · request · inputs — submit_task fills the first three, and you put inputs in yourself as [{input_id, kind:'image'|'video'}]",
}


@mcp.tool(annotations=_ANALYZE)
def make_plan(task_id: str, plan_id: str | None = None) -> dict:
    """Build an execution plan (PlanSpec) and readiness state from a task. If it is not ready, show the reasons (reasons) and alternatives to the user as-is."""
    denied = _analyze_allowed("make_plan", task_id)
    if denied:
        return denied
    return _v1("POST", "/plans", {"task_id": task_id, **({"plan_id": plan_id} if plan_id else {})})


@mcp.tool(annotations=_ANALYZE)
def start_run(plan_id: str, expected_plan_revision: int, command_id: str | None = None) -> dict:
    """Run a ready plan → run_id. If command_id is omitted, 'mcp_<plan_id>_r<rev>' is used — resending the same call does not create a second run.
    To deliberately run the same plan again, give a new command_id."""
    cmd = command_id or f"mcp_{plan_id}_r{int(expected_plan_revision)}"
    denied = _analyze_allowed("start_run", f"{plan_id} r{expected_plan_revision}")
    if denied:
        return denied
    _audit(action="start_run", status="executed", summary=f"{plan_id} r{expected_plan_revision} ({cmd})")
    return _v1("POST", "/runs", {"plan_id": plan_id, "expected_plan_revision": int(expected_plan_revision), "command_id": cmd})


@mcp.tool(annotations=_READ)
def get_run(run_id: str, wait_s: float = 0) -> dict:
    """Run state · result (RunRecord). With wait_s, waits up to that many seconds for it to finish (max 60).
    Relay the result's count and summary as-is, and if quality.confirmed=false, also say 'no accuracy evidence'.
    If count's complete is false, that number is not the answer (not everything could be counted) — summary gives the reason. The reason code needs_confirmation means 'not judged because the words are not in the vocabulary,
    waiting for confirmation': relay only how many candidates there are and that confirmation is needed, and see the confirmation status with get_run_confirmation."""
    end = time.time() + max(0.0, min(float(wait_s), 60.0))
    while True:
        d = _v1("GET", f"/runs/{run_id}")
        st = ((d.get("data") or {}).get("run") or {}).get("state")
        if st in ("succeeded", "failed", "cancelled", "interrupted") or time.time() >= end or d.get("error"):
            return d
        time.sleep(0.5)


@mcp.tool(annotations=_READ)
def list_runs(state: str | None = None, limit: int = 20) -> dict:
    """List of recent runs (both those started by the app and by MCP)."""
    return _v1("GET", "/runs", state=state, limit=limit)


@mcp.tool(annotations=_READ)
def get_run_evidence(run_id: str) -> dict:
    """Evidence list of a run (EvidenceRef). url is an image address on the same server — same rule as get_evidence_image (face_safe=outbound: per the outbound-picture face-blur setting)."""
    d = _v1("GET", f"/runs/{run_id}/evidence")
    for e in (d.get("data") or {}).get("evidence") or []:
        e["uri"] = _outbound(e["uri"])                                   # so a picture less blurred than the setting does not go out even when fetched directly by address — both uri · url
        e["url"] = OPS + e["uri"]
    return d


@mcp.tool(annotations=_READ)
def get_run_timeline(run_id: str) -> dict:
    """Appearance segments of a video run: per target (tracks linked by appearance), segments (start · end seconds) · total visible time (visible_s) · evidence ID of the representative scene · condition judgment (match) ·
    whether it is counted in the aggregate (counted) · selected-target mark (selected), events (appeared · disappeared · reappeared), scene-cut times · whether black-and-white · processed range (processed).
    Use it to relay answers to "how many times does it appear?", "when did it disappear?" together with the segments. Not available for photo runs (404 timeline_not_available)."""
    return _v1("GET", f"/runs/{run_id}/timeline")


@mcp.tool(annotations=_READ)
def get_run_confirmation(run_id: str) -> dict:
    """Status of the 'conditions needing confirmation' of a finished run. Conditions written with words not in the attribute vocabulary (free phrases) are not judged by the run — they show up in the result as 'unknown (needs_confirmation)',
    and are settled only by confirming them with the method the user chose (a person directly · this PC's vision model · an external vision model). This tool only reads: the targets to confirm (in similarity order) · counts of yes/no/not yet confirmed ·
    the resulting current result (derived) · availability per method and the external model's quote. state "none" means the run has no such conditions.
    This PC's vision model (local_vlm in methods) does not send pictures out — if available is false, relay why_unavailable as-is
    (there are several possible reasons: there is no model that takes pictures, or its picture input file is missing · that model has already answered the remaining candidates · it is about people and the switch is off). Model confirmation is started in the app.
    A model's 'yes' is the model's answer: yes_precision in evidence was measured on other data and is not the accuracy for this photo.
    **Do not report candidates awaiting confirmation as a result count** — say "N candidates are waiting for confirmation". Human confirmation can be entered only in the app (not with this tool).
    Free phrases about people can be used only when the settings switch (off by default) is on — if it is off, the plan is refused with policy_person_phrase_disabled; relay that as-is.
    If the run failed with person_targets_in_object_plan, the found targets looked like people — tell the user the request must be made again with the target set to person (do not retry under a different name)."""
    return _outbound_urls(_v1("GET", f"/runs/{run_id}/confirmation"))   # crop URLs follow the same rule as evidence pictures (face_safe=outbound)


def _outbound(uri: str) -> str:
    """Append face_safe=outbound (per the outbound-picture face-blur setting) to a picture URL — an existing face_safe is replaced"""
    base, _, q = uri.partition("?")
    keep = [p for p in q.split("&") if p and not p.startswith("face_safe=")]
    return base + "?" + "&".join([*keep, "face_safe=outbound"])


def _outbound_urls(o):
    """Put the picture URLs in a response (crop_uri · thumb_url — at any depth, down into the improvement records) under the outbound-picture rule."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("crop_uri", "thumb_url") and isinstance(v, str) and v.startswith("/api/"):
                o[k] = _outbound(v)
            else:
                _outbound_urls(v)
    elif isinstance(o, list):
        for v in o:
            _outbound_urls(v)
    return o


@mcp.tool(annotations=_READ)
def get_improvements(run_id: str) -> dict:
    """Ways to improve the 'unknown' results of a finished run (the user's choice): targets (objects · conditions) · expected cost per method · whether data is sent outside · evidence (test records of the improvement approach). Runs nothing.
    Improvement costs time · tokens, so it is never done automatically — show the options to the user and let them choose."""
    return _outbound_urls(_v1("GET", f"/runs/{run_id}/improvements"))


@mcp.tool(annotations=_ANALYZE)
def start_improvement(run_id: str, option_id: str, expected_quote_id: str | None = None, consent_external_send: bool = False,
                      labels: list | None = None, command_id: str | None = None, expected_server_instance_id: str | None = None) -> dict:
    """Start the improvement the user chose. Call it **only when the user has explicitly chosen this method**.
    option_id: vlm_verify (send the crops of 'unknown' objects to an external VLM for confirmation — consent_external_send=true only when the user agreed to the external send) |
               user_review (collect the answers the user chose, labels=[{object_id, condition_id, answer: yes|no}], as correction material).
    expected_quote_id: the quote_id of that method shown to the user from get_improvements (provider · model · targets · expected cost). Required for vlm_verify —
    if it changed after the lookup you get 409 quote_changed; show the new quote to the user again.
    The original run result does not change — see the outcome in the improvement record (get_improvement). The same command_id means the same operation only if the request is the same (otherwise 409)."""
    denied = _analyze_allowed("start_improvement", f"{run_id} {option_id}")
    if denied:
        return denied
    _audit(action="start_improvement", status="executed", summary=f"{run_id} {option_id} consent={bool(consent_external_send)}")
    body = {"option_id": option_id, "command_id": command_id or f"mcp_imp_{run_id}_{option_id}_{expected_quote_id or 'noq'}"[:120]}
    if expected_quote_id:
        body["expected_quote_id"] = expected_quote_id
    if expected_server_instance_id:
        body["expected_server_instance_id"] = expected_server_instance_id
    if consent_external_send:
        body["consent"] = {"external_send": True}
    if labels:
        body["labels"] = labels
    return _outbound_urls(_v1("POST", f"/runs/{run_id}/improvements", body))


@mcp.tool(annotations=_READ)
def get_improvement(improvement_id: str) -> dict:
    """Improvement record: state · VLM answers (yes/no/unknown with reasons) · objects whose result changed (reviewed) · summary."""
    return _outbound_urls(_v1("GET", f"/improvements/{improvement_id}"))


@mcp.tool(annotations=_ANALYZE)
def cancel_run(run_id: str, command_id: str | None = None) -> dict:
    """Request that a run stop. Finished runs are left as they are. Until the stop is confirmed it is cancelling — do not say it has ended."""
    denied = _analyze_allowed("cancel_run", run_id)
    if denied:
        return denied
    _audit(action="cancel_run", status="executed", summary=run_id)
    return _v1("POST", f"/runs/{run_id}/cancel", {"command_id": command_id or f"mcp_cancel_{run_id}"})


@mcp.tool(annotations=_READ)
def get_policy() -> dict:
    """Write policy (off/confirm/on), pending tickets, and the audit log path."""
    return {"write_policy": POLICY, "pending": {k: {"summary": v["summary"], "age_s": round(time.time() - v["at"])} for k, v in _pending.items()},
            "audit_log": str(AUDIT)}


if __name__ == "__main__":
    mcp.run()
