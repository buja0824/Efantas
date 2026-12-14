"""
Efantas Ops Web — the server-side operations console (it started as the search/command page).

Wraps the functions of the orchestrator (pc_tools/orchestrator.py) as an API, unchanged:
  POST /api/search        natural-language request → compile → embed → scp → remote run on the edge (background, progress notices over SSE)
  POST /api/search/refine feedback → stop the old runner → recompile → redeploy
  POST /api/search/stop
  POST /event             Channel #2 — the edge POSTs match events here (immediate 200, report in the background)
  GET  /api/state         current query, status and event list
  GET  /api/stream        SSE (state / event / report updates)
  GET  /device            device control — device status, sLLM/runner/agent control, execution chain, engine list, model swap (fetch_deploy)
  GET  /api/device        chain (card grades, verified values) + device engine list, manifest sync status + job status (?refresh=1 re-queries over ssh)
  POST /api/device/control {action: sllm_start|sllm_stop|runner_stop|agent_restart|cache_evict}
  POST /api/device/deploy  {request|pick|card, layer, dry_run, rebuild} → background job (log stream over SSE kind=job)
  POST /api/device/remove_layer {name}
  POST /api/device/layer {name, enabled|base|target_types} — layer ON/OFF, Base assignment, applied types
  POST /api/search/edge   {scene, report_style} — changes only the edge sLLM prompt: refreshes the query npz, resends it, restarts the runner (no recompile)
  GET  /offline            recorded video analysis — request + file path → job (compile → edge --offline runner → collect results → LLM summary) → timeline
  POST /api/offline       {request, source} / GET /api/offline result list / GET /api/offline/{job}/{thumb}
  GET  /               home dashboard · GET /api/home aggregate (search, device, chain, today's stats, recent events, analyses)
  GET  /search          search/command
  GET  /api/events/{id}/thumb.jpg
  Logs·chat (/logs):
  GET  /api/logs?store=events|edge|llm_cv|chat&limit=&camera=&q=   recent entries per store (newest first)
  POST /api/logs/sync     sync the edge sLLM log (safety_alerts.jsonl) (automatic: 40 s after a wake, 25 s after a stop, every --edge-sync-s while the runner runs)
  POST /api/chat/stream   log-grounded chat streaming (SSE delta → done)
  POST /api/chat          {question, stores[], camera} → LLM answer grounded in the logs (recorded in chat.jsonl)
  Live monitor (/monitor):
  POST /monitor/frame     the edge runner (--monitor-url) POSTs bounding-box JPEG + FPS/latency at 2 Hz
  POST /monitor/device    the device agent (device_agent.py) POSTs tegrastats (RAM/CPU/GPU/temperature/power), sLLM and runner status
  GET  /api/monitor       current snapshot + last 10 minutes of history,  GET /api/monitor/stream.mjpg  MJPEG live

Usage:
  python deploy/ops_web/server.py --source 0            # http://127.0.0.1:8790
  Options: --jetson HOST --pc-ip IP --port 8790 --cooldown 15 --local-only
"""
import os
import argparse
import asyncio
import ipaddress
from contextlib import asynccontextmanager
import base64
import copy
from collections import Counter, OrderedDict, deque
import hashlib
import json
import math
import re
import shlex
import socket
import uuid
from urllib.parse import urlparse
import subprocess
import sys
import contextvars
import threading
import time
from pathlib import Path, PurePosixPath

import numpy as np
from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pc_tools"))
sys.path.insert(0, str(HERE.parent / "jetson_active"))
from tasks import i18n as _i18n  # noqa: E402  (standard-library-only module — emits the common task API's sentences in the requested language)
from tasks import langdata  # noqa: E402  (standard-library-only module — language data the code reads: tasks/lang/<language>/*.json)
import compile_query as cq  # noqa: E402
import capability_check  # noqa: E402
import promote as promo  # noqa: E402
import domains as domain_defs  # noqa: E402
import artifacts as ART  # noqa: E402  local model artifact store
import sllm_runtime as SL  # noqa: E402  sLLM runtime preparation and idle reclaim
import model_adapters  # noqa: E402
import orchestrator as orch  # noqa: E402  (ssh/scp/ensure_sllm/start_remote_search/stop_remote_search/compose_report)
from make_query import build as build_embeddings  # noqa: E402
from query_gates import add_head_gate  # noqa: E402  spec transforms that need no model — kept apart from make_query (torch)
from safety_chat import select_backend  # noqa: E402
import oplog  # noqa: E402
import llm_router  # noqa: E402  per-purpose model assignment and usage
import calibrate as calib_mod  # noqa: E402  search calibration — torch is imported only for verification

EVENT_DIR = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "ops"   # EFANTAS_HOME: data root for the sample environment (UI work)
EVENTS_FILE = EVENT_DIR / "events.jsonl"
QUERY_DIR = HERE.parent / "pc_tools" / "queries"

def _restore_events():
    """Restores the latest 50 past events at start. New event ids continue after the restored ones, even when the clock has gone back
    (the summaries pick their alarms by id)."""
    if not EVENTS_FILE.exists():
        return
    for ln in reversed(EVENTS_FILE.read_text(encoding="utf-8").splitlines()[-50:]):
        try:
            ev = _finite_json(json.loads(ln))                  # a line saved before the device JSON was cleaned at the door
            ev.pop("thumb_url", None)                          # only the server's own thumbnail address (a device's value saved by an older server is dropped)
            if (EVENT_DIR / f"{ev.get('id')}.jpg").exists():
                ev["thumb_url"] = f"/api/events/{ev['id']}/thumb.jpg"
            STATE["events"].append(ev)
            if type(ev.get("id")) is int:
                _EV_SEQ[0] = max(_EV_SEQ[0], ev["id"])
            if ev.get("event_uid"):
                EVENT_UIDS[ev["event_uid"]] = ev.get("id")
        except json.JSONDecodeError:
            continue


@asynccontextmanager
async def _lifespan(app):
    global LOOP
    LOOP = asyncio.get_running_loop()
    _restore_events()
    global _frame_event
    _frame_event = asyncio.Event()
    oplog.on_write = lambda store, entry: _broadcast("log", {"store": store, "entry": entry})
    llm_router.set_ledger_path(EVENT_DIR.parent / "llm_usage.jsonl")   # LLM usage and estimated cost — today's totals survive a restart
    llm_router.load_ledger()
    threading.Thread(target=_summary_loop, daemon=True, name="summary").start()   # periodic summary report
    threading.Thread(target=_start_agent, daemon=True).start()   # device agent (non-fatal)
    threading.Thread(target=_sllm_reaper_loop, daemon=True).start()  # sLLM idle reclaim
    if not CFG.no_edge and orch.is_local(CFG.jetson):
        threading.Thread(target=_local_supervisor_loop, daemon=True).start()   # PC local runtime supervisor
    threading.Thread(target=_sllm_on_connect, args=("startup",), daemon=True).start()   # prepare on_connect policy targets in advance
    threading.Thread(target=_edge_sync_loop, daemon=True).start()  # periodic edge sLLM log sync
    threading.Thread(target=_monitor_loop, daemon=True).start()    # post-promotion monitoring — does nothing when no card is promoted
    threading.Thread(target=_restore_search, daemon=True).start()  # on a web restart, recover the search running on the edge (9/6: events were treated as stale after a restart)
    try:
        got = R.seed_defaults()                                    # register only the missing default model cards (public models) — so a fresh install's model library is not empty
        if got:
            print(_i18n.t("server._lifespan.seeded_cards", n=str(len(got)), cards=", ".join(got)))
    except Exception as e:                                         # noqa: BLE001
        print(_i18n.t("server._lifespan.seed_failed", etype=str(type(e).__name__), error=str(e)))
    try:
        _wf_load_all()                                             # restore sequential-run records — ones that were in progress become interrupted
    except Exception as e:                                         # noqa: BLE001
        print(_i18n.t("server._lifespan.workflow_restore_failed", etype=str(type(e).__name__), error=str(e)))
    yield
    # Only this server uses the image runtime — if left behind it keeps holding GPU memory (the unit has KillMode=process, so separately started processes survive).
    # The interpretation and edge runtimes are left as they are (below — the search continues).
    try:
        rid = SLLM.target_rt.get(SL.VISION) if (SLLM is not None and not CFG.no_edge) else None
        if rid:
            SLLM.abort_prepare(rid)                            # if it is starting, make it give up — otherwise it comes up after we passed it as 'not running'
            SLLM.stop(rid)
    except Exception:                                          # noqa: BLE001  shut down even if it cannot be stopped — the idle reclaim of the next server stops it (adopt_orphans)
        pass
    # Server shutdown does not end the search (edge independence, resume after reboot): the runner and autostart.json stay, and the restarted server
    # recovers them with _restore_search. To end a search, use the app/API stop (POST /api/search/stop). Previously the runner was stopped here, so a PC reboot or service
    # restart meant the end of the search. The agent is stopped only for the local runtime or when the device has no search (during a search the device supervisor revives it anyway).
    if not CFG.no_edge:
        try:
            active = orch.ssh(CFG.jetson, f"[ -f {orch.JETSON_DIR}/autostart.json ] && echo 1 || echo 0", timeout=10).strip().endswith("1")
            if orch.is_local(CFG.jetson) or not active:
                orch.stop_agent(CFG.jetson, CFG.device_url)          # local runtime: only its own agent
        except Exception:                                      # noqa: BLE001
            pass


def _restore_search():
    """The edge runner keeps running even when the ops web restarts — find the query in autostart.json (runner arguments) and restore STATE so events and reports continue."""
    try:
        alive = orch.ssh(CFG.jetson, f"pgrep -fc \"{orch.runner_pattern(CFG.jetson)}\"; cat {orch.JETSON_DIR}/autostart.json 2>/dev/null", timeout=20)
        lines = alive.strip().splitlines()
        if len(lines) < 2:                                     # no autostart = no search
            return
        running = lines[0].strip() not in ("", "0")            # restore even if the runner is not there yet (right after a reboot or crash) — the supervisor revives it
        auto = json.loads("\n".join(lines[1:]))
        args = auto.get("runner_args", "")
        try:
            toks = shlex.split(args)
        except ValueError:
            toks = args.split()
        opt = lambda k: toks[toks.index(k) + 1] if k in toks and toks.index(k) + 1 < len(toks) else None  # noqa: E731
        if not opt("--query"):
            return
        qid = Path(opt("--query")).stem.replace("query_", "", 1)
        spec_p = QUERY_DIR / f"query_{qid}.json"
        if not spec_p.exists():
            print(_i18n.t("server._restore_search.no_spec", name=str(spec_p.name)))
            return
        spec = json.loads(spec_p.read_text(encoding="utf-8"))
        src = opt("--source"); run_id = opt("--run-id")
        run_id = run_id if isinstance(run_id, str) and _RUN_ID_FORM.fullmatch(run_id) else None   # from the device's autostart.json
        ctx = _read_request_context(spec["query_id"])       # the context written at start — None if absent (domain and options are not guessed)
        with _lock:
            if ctx and isinstance(ctx.get("generation"), int):
                SEARCH["generation"] = max(SEARCH["generation"], ctx["generation"])
            STATE["search"] = {
                "generation": SEARCH["generation"], "command_id": (ctx or {}).get("command_id"), "request_context": ctx,
                "domain": (ctx or {}).get("domain") or spec.get("domain"), "domain_version": (ctx or {}).get("domain_version") or spec.get("domain_version"),
                "request": spec.get("request") or spec.get("description", ""), "status": "running",
                "message": (_i18n.source_text(_i18n.Msg("server._restore_search.running", since=str(auto.get('since', '')))) if running else
                            _i18n.source_text(_i18n.Msg("server._restore_search.restart_pending",
                                                        who=_i18n.Msg("server.top.supervisor_server" if orch.is_local(CFG.jetson) else "server.top.supervisor_device")))),
                "message_code": "search_restored" if running else "runner_restart_pending",
                "message_params": {"since": str(auto.get("since", ""))} if running else {"supervisor": "server" if orch.is_local(CFG.jetson) else "device"},
                "grace_until": 0 if running else time.time() + RUNNER_GRACE_S,
                "_grace_mono": None if running else time.monotonic() + RUNNER_GRACE_S,   # the grace judged; grace_until is the one shown
                "query_id": spec["query_id"], "spec_full": spec,
                "summary": cq.summarize(spec),
                "targets": {(g["name"] if spec.get("target_type") != "compound" else f"{g['type'][:1]}:{g['name']}"): g["target"] for g in spec["groups"]},
                "relation": spec.get("relation"), "target_type": spec.get("target_type"), "rule": spec["match_rule"],
                "reference_only": spec.get("reference_only", []), "note": spec.get("note", ""), "description": spec["description"],
                "edge": spec.get("edge", {}), "deployed_at": auto.get("since"), "deployed_ts": time.time(),
                "_deployed_mono": time.monotonic(), "_ev_floor": _EV_SEQ[0], "_floor_boot": _boot_clock(),   # the first summary starts here, after the restored alarms
                "channels": orch.parse_channels(src) if src else None,
            }
            RUNNER.update({"run_id": run_id or RUNNER.get("run_id"), "query_id": spec["query_id"], "started_at": auto.get("since"),
                           "channels": orch.parse_channels(src) if src else RUNNER.get("channels")})
        _broadcast("state", {"search": _search_public()})
        if SLLM is not None:                                   # a recovered search also uses the analysis device's sLLM — without the in-use mark, idle reclaim could stop it mid-search
            SLLM.acquire("analysis_device", "search", "edge_alert")
        print(_i18n.t("server._restore_search.restored", query_id=str(spec['query_id']),
                      state=_i18n.Msg("server._restore_search.runner_running") if running else _i18n.Msg("server._restore_search.runner_restart_pending")))
    except Exception as e:
        print(_i18n.t("server._restore_search.skipped", etype=str(type(e).__name__), error=str(e)))


# Sample mode (--no-edge) stand-ins: the Korean words they look for in a request, the concept words of their mock task specs and the demo target
# text are language data (tasks/lang/ko/sample_mode.json; examples: tasks/lang/ko/sample_mode.md). What they say to people are sentences (server.top.sample_answer · server._sample_task_answer.*).
_SAMPLE_KO = langdata.load("ko", "sample_mode")
SAMPLE_TARGET = _SAMPLE_KO["sample_target"] if _i18n.DEFAULT == _i18n.KO else "red top"   # the demo target text of the fixed sample spec (a red top), in the server's language
SAMPLE_BARE_FIND_SUFFIX = _SAMPLE_KO["sample_bare_find_suffix"]      # the ending of a bare find request ("find <target>") — _sample_spec
SAMPLE_REQUEST_WORD = re.compile(_SAMPLE_KO["sample_request_word"])  # an optional particle + a find verb and the rest of the request, cut off to leave the target word — _sample_request_prepare
SAMPLE_COUNT_WORDS = tuple(_SAMPLE_KO["sample_count_words"])         # a request with one of these words asks for a count — _sample_task_answer
SAMPLE_PLATE_WORD = _SAMPLE_KO["sample_plate_word"]                  # a request with this word (license plate) is about plate text
SAMPLE_PLATE_TEXT = re.compile(_SAMPLE_KO["sample_plate_text"])      # the plate text the request names (group 1), followed by "contains"
SAMPLE_PERSON_WORD = _SAMPLE_KO["sample_person_word"]                # a request with this word (person) counts people
SAMPLE_CONCEPTS = (dict(_SAMPLE_KO["sample_concepts"]) if _i18n.DEFAULT == _i18n.KO       # role_id → the concept word of the mock task specs, in the server's language
                   else {"car": "vehicle", "plate": "license plate", "person": "person"})   # ('vehicle' as the planner reads the Korean word: car, truck and motorcycle)

SAMPLE_SPEC = {"query_id": "sample_red_top_person", "description": _i18n.t("server.top.sample_spec_description"), "target_type": "person",
               "groups": [{"name": "red_top", "target": SAMPLE_TARGET, "region": "upper", "prompts": ["a person wearing a red top"]}],
               "match_rule": {"min_groups": 1, "min_prob": 0.5}, "reference_only": [], "note": _i18n.t("server.top.sample_spec_note"), "edge": {},
               # the sample also gets aux groups so the screen can try attaching the group list (there are no real vectors)
               "aux_groups": {"riding": {"enabled": True, "group": "riding", "subject": "person", "candidate_id": "sample_clip",
                                         "source": "prompt", "variant": "c0.5_0.8", "tau": 0.5, "delta": 0.0,
                                         "combine_policy": "geo_priority", "valid_s": 5.0, "labels": ["riding", "not_riding"],
                                         "approved_by": _i18n.t("server.top.sample_placeholder"), "attached_at": _i18n.t("server.top.sample_placeholder")}}}
SAMPLE_ANSWER = _i18n.source_text(_i18n.Msg("server.top.sample_answer"))   # rendered once at import, in the source language (the sample stand-ins always answer in it)


def _sample_registry(home: str):
    """Sample mode keeps the extra-model registry inside the sample root — it neither reads nor changes the real registry (~/.efantas/models).
    The registry path follows EFANTAS_EXTRA_MODELS literally (model_library.reg_path — ~ is not expanded) and the storage folder onnx/ sits next to it —
    if the registry's folder or the onnx/ next to it reaches into the real model folder (~/.efantas/models) (same file · sibling name · link · EFANTAS_HOME=~/.efantas),
    do not start: registering or deleting in the sample would tidy the storage folder and delete the real copies."""
    real = [(Path.home() / ".efantas" / "models").resolve(), (Path.home() / ".efantas" / "models" / "onnx").resolve()]   # the storage folder may be a link to another disk
    reg = os.environ.get("EFANTAS_EXTRA_MODELS") or str(Path(home) / "models" / "extra_detectors.json")
    if any(p == r or r in p.parents for p in (Path(reg).resolve().parent, (Path(reg).parent / "onnx").resolve()) for r in real):
        raise SystemExit(_i18n.t("server._sample_registry.registry_inside_real_models"))
    os.environ["EFANTAS_EXTRA_MODELS"] = os.path.abspath(reg)          # as an absolute path (~ is not expanded) — an ONNX check running from another working folder sees the same file


def _disable_edge():
    """--no-edge sample mode: no ssh/scp/LLM goes out by any path.
    - stubs for the orchestrator's edge functions + the ssh/scp/ensure_sllm references fetch_deploy imported by name + oplog.sync_edge (direct ssh)
    - scheduled and periodic log sync off, the upper LLM (chat, reports, summaries) gives fixed sentences, offline-job stand-ins have the shape callers expect
    - execution APIs that change the device or registry (/api/device/deploy|layer|remove_layer, /api/logs/sync) are explicitly refused with 501"""
    def _noop(*a, **k): return ""
    orch.ssh = _noop; orch.scp = _noop
    orch.ensure_sllm = lambda *a, **k: True; orch.stop_sllm = lambda *a, **k: "sllm-skipped(no-edge)"
    orch.ensure_agent = lambda *a, **k: "agent-skipped(no-edge)"; orch.stop_agent = lambda *a, **k: "agent-skipped(no-edge)"
    orch.stop_remote_search = lambda *a, **k: None; orch.evict_cache = lambda *a, **k: "cache-skipped(no-edge)"
    orch.start_remote_search = lambda *a, **k: "started(no-edge)"; orch.start_remote_channels = lambda *a, **k: ["started(no-edge)"]
    orch.list_engines = lambda *a, **k: {}
    orch.start_offline = lambda *a, **k: ("/tmp/efantas_offline/no-edge", "/tmp/efantas_offline/no-edge.log")
    orch.offline_progress = lambda *a, **k: {"line": _i18n.source_text(_i18n.Msg("server._disable_edge.no_offline_analysis")), "alive": False}
    orch.fetch_offline = lambda *a, **k: {"n_matches": 0, "elapsed_s": 0.0, "speed_x": 0.0, "matches": [], "note": "no-edge"}
    orch.write_autostart = _noop; orch.clear_autostart = _noop
    orch._chat = lambda backend, messages, purpose="server_chat": SAMPLE_ANSWER
    def _stream(backend, messages, purpose="server_chat"):
        for w in SAMPLE_ANSWER.split(" "):
            yield w + " "
    orch._chat_stream = _stream
    orch.compose_report = lambda backend, request, spec, ev: SAMPLE_ANSWER
    orch.compose_offline_summary = lambda backend, request, summary: SAMPLE_ANSWER
    fd.ssh = _noop; fd.scp = _noop; fd.ensure_sllm = lambda *a, **k: True          # H1a: references imported by name
    oplog.sync_edge = lambda *a, **k: 0                                             # H1b: direct ssh
    CFG.edge_sync_s = 0                                                             # H1b: scheduled and periodic sync off
    print(_i18n.t("server._disable_edge.banner"), os.environ.get("EFANTAS_HOME"))


def _sample_blocked(what: str, msg=None):
    """msg: the same-meaning sentence (Msg) — given only by paths that negotiate the request language (local LLM helper). Without it, the Korean text."""
    return JSONResponse({"error": _i18n.text_of(msg) if msg is not None else _i18n.t("server._sample_blocked.not_supported", what=str(what))},
                        status_code=501)


def _start_agent():
    try:
        print(_i18n.t("server._start_agent.agent"), orch.ensure_agent(CFG.jetson, CFG.device_url))
    except Exception as e:
        print(_i18n.t("server._start_agent.agent_failed", etype=str(type(e).__name__), error=str(e)))
    if not CFG.no_edge:
        try:
            print(_i18n.t("server._start_agent.manifest"), _adopt_device_manifest(_i18n.source_text(_i18n.Msg("server._start_agent.adopt_reason"))))
        except Exception as e:                                 # noqa: BLE001
            print(_i18n.t("server._start_agent.manifest_failed", etype=str(type(e).__name__), error=str(e)))


app = FastAPI(title="Efantas Ops Web", lifespan=_lifespan)
app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
import review_api  # noqa: E402  (review: labeling collection sessions)
app.include_router(review_api.router)


@app.get("/review")
async def review_page():
    return FileResponse(HERE / "static" / "review.html")


UPLOAD_PATH_LIMITS = {"/api/models/artifacts/upload": lambda: ART.MAX_MB, "/api/inputs/upload": lambda: UPLOAD_MAX_MB}

# ── Access boundary ──────────────────────────────────────────────
# The control API has no authentication and "assumes loopback" (the app connects on this machine or through an SSH tunnel). Remote device mode binds to 0.0.0.0
# because the device must call back to the PC, but **non-loopback connections are accepted only on the 5 device callback paths, and only from device addresses**. Device addresses are the resolved --jetson host + the
# address the device reports for itself (hostname -I) + EFANTAS_TRUSTED_IPS. If no address is known at all (resolution failed), callbacks stay open with a warning — so the search does not stop silently.
DEVICE_CALLBACK_PATHS = ("/event", "/monitor/frame", "/monitor/runtime", "/monitor/input", "/monitor/device")
DEVICE_IPS: set = set()
_ACCESS_WARNED: set = set()


def _device_ips_seed():
    DEVICE_IPS.clear()
    DEVICE_IPS.update(ip.strip() for ip in (os.environ.get("EFANTAS_TRUSTED_IPS") or "").split(",") if ip.strip())
    if CFG.no_edge or orch.is_local(CFG.jetson):
        return
    host = CFG.jetson.rsplit("@", 1)[-1]
    try:
        for fam, _t, _p, _c, sa in socket.getaddrinfo(host, None):
            DEVICE_IPS.add(sa[0])
    except OSError:
        pass

    def _learn():                                              # also the device's other addresses (LAN, tailscale) — so callbacks over any path are accepted
        try:
            out = orch.ssh(CFG.jetson, "hostname -I", timeout=15)
            DEVICE_IPS.update(x for x in out.split() if x)
        except Exception:                                      # noqa: BLE001
            pass
    threading.Thread(target=_learn, daemon=True).start()


def _access_denied(request) -> JSONResponse | None:
    if CFG is None or CFG.host in LOOPBACK_HOSTS:
        return None                                            # a loopback bind is unreachable from outside
    client = request.client.host if request.client else None
    if client in LOOPBACK_HOSTS or (CFG.no_edge and client == "testclient"):
        return None
    path = request.url.path
    if request.method == "POST" and path in DEVICE_CALLBACK_PATHS:
        if not DEVICE_IPS:
            if "no_ips" not in _ACCESS_WARNED:
                _ACCESS_WARNED.add("no_ips"); print(_i18n.t("server._access_denied.no_device_ips"))
            return None
        if client in DEVICE_IPS:
            return None
    key = (client, path)
    if key not in _ACCESS_WARNED and len(_ACCESS_WARNED) < 200:
        _ACCESS_WARNED.add(key); print(_i18n.t("server._access_denied.refused_log", client=str(_esc(client, 60)), method=str(_esc(request.method, 10)), path=str(_esc(path, 200))))
    return JSONResponse({"error": _i18n.t("server._access_denied.loopback_only"),
                         "how": _i18n.t("server._access_denied.how_tunnel")}, status_code=403)


UNSAFE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
FRAME_DESTS = ("iframe", "frame", "embed", "object", "fencedframe")     # requests that embed into another page (Sec-Fetch-Dest)
_XORIGIN_WARNED: set = set()                                           # cross-origin rejection log (separate from the device-access rejection log — so one does not use up the other's limit)
_XORIGIN_SUPPRESSED = [0]


def _esc(s, n: int = 100) -> str:
    """Text for the log — truncates it and escapes control characters and non-ASCII (so a path or header sent by an attacker cannot manipulate the terminal)"""
    return str(s)[:n].encode("unicode_escape").decode("ascii")


# uvicorn run settings — proxy_headers=False: this server is not placed behind a reverse proxy. If on (the uvicorn default), an X-Forwarded-For
# coming from 127.0.0.1 changes the request address and slips past the loopback Host check and the non-loopback access limit (_access_denied)
UVICORN_OPTS = {"log_level": "warning", "timeout_graceful_shutdown": 5, "proxy_headers": False}


def _loopback_name(name: str) -> bool:
    """Whether it is a loopback name — localhost · 127.0.0.0/8 · ::1"""
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def _host_name(host: str) -> str:
    """The name part of the Host header (without port or brackets, lowercase) — [::1]:8790 → ::1"""
    h = host.strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else h
    return h.split(":", 1)[0] if h.count(":") == 1 else h


def _cross_site_denied(request: Request):
    """Keeps other sites open in a browser from calling this server. Non-browser callers (app · MCP · device · tools)
    send no Origin · Sec-Fetch-*, so they pass unchanged. The body's Content-Type is not checked (compatibility with old callers).
    · A request from this machine must carry a loopback name as Host — this blocks pointing another site's name at 127.0.0.1 (DNS rebinding) to read even the response
    · State-changing requests: if Origin is present it must be this server itself (http://<Host>); if absent, only when Sec-Fetch-Site is same-origin · none
    · /api reads coming from another site (Sec-Fetch-Site: cross-site) are not accepted either"""
    client = request.client.host if request.client else None
    host = request.headers.get("host")
    origin, site = request.headers.get("origin"), (request.headers.get("sec-fetch-site") or "").strip().lower()
    dest = (request.headers.get("sec-fetch-dest") or "").strip().lower()
    code = None
    if client in LOOPBACK_HOSTS and host is not None and not _loopback_name(_host_name(host)):
        code = "host_not_allowed"
    elif request.url.path in DEVICE_CALLBACK_PATHS and (origin is not None or site):
        code = "cross_origin_rejected"                                 # the device sends no Origin · Sec-Fetch-* — this is a device callback sent by a browser (rebinding in remote mode)
    elif dest in FRAME_DESTS:
        code = "cross_origin_rejected"                                 # putting this server's pages into a frame or embed (clickjacking) — not even from the same origin (same policy as X-Frame-Options: DENY)
    elif request.method in UNSAFE_METHODS:
        if origin is not None:
            if host is None or origin.strip().lower() != f"http://{host.strip().lower()}":
                code = "cross_origin_rejected"
        elif site and site not in ("same-origin", "none"):
            code = "cross_origin_rejected"
    elif site == "cross-site" and request.url.path.startswith("/api"):
        code = "cross_origin_rejected"
    if code is None:
        return None
    key = (code, (origin or host or "")[:100])
    if key not in _XORIGIN_WARNED and len(_XORIGIN_WARNED) < 200:
        _XORIGIN_WARNED.add(key)
        print(_i18n.t("server._cross_site_denied.refused_log", code=str(code), method=str(_esc(request.method, 10)), path=str(_esc(request.url.path, 200)),
                      origin=str(_esc(origin)), host=str(_esc(host)), site=str(_esc(site or '-', 30))))
    elif key not in _XORIGIN_WARNED:
        _XORIGIN_SUPPRESSED[0] += 1
        if _XORIGIN_SUPPRESSED[0] % 1000 == 1:
            print(_i18n.t("server._cross_site_denied.suppressed", n=str(_XORIGIN_SUPPRESSED[0])))
    msg = _i18n.Msg("request.host_not_allowed", host=str((host or "")[:100])) if code == "host_not_allowed" else _i18n.Msg("request.cross_origin_rejected")
    if request.url.path.startswith("/api/v1/"):                     # the common task API's error shape · requested language
        lang = _i18n.negotiate(request.headers.get("accept-language"))
        return JSONResponse({"api_version": API_V1, "server_instance_id": SERVER_INFO["instance_id"],
                             "error": {"code": code, "message": msg.text(lang), "retryable": False}}, status_code=403,
                            headers={"Content-Language": lang, "Vary": "Accept-Language", "Cache-Control": "no-store"})
    return JSONResponse({"error": msg.text(_i18n.DEFAULT), "code": code}, status_code=403)       # the server's language (no request language is known yet)


NEGOTIATED_PATHS = frozenset({"/api/llm/local", "/api/llm/local/install", "/api/llm/local/remove", "/api/device/job", "/api/device/job/cancel"})


def _negotiated(path: str) -> bool:
    """Paths that emit sentences in the requested language (Accept-Language) — the common task API (/api/v1/*) and the local LLM helper paths (helper · device job slot · its cancel · command log reads).
    The app's client sends the app language on these paths (without the header, Qt attaches the OS language). Without the header (installer · MCP), Korean.
    Kept narrow: browsers and QtWebEngine attach this header on their own, so the paths the old screens read (/api/device · /api/home · /api/offline · /api/tasks · streaming) stay in Korean as now."""
    return path.startswith("/api/v1/") or path in NEGOTIATED_PATHS or path.startswith("/api/device/command/")


@app.middleware("http")
async def _no_cache_static(request: Request, call_next):
    """Static files and pages are always revalidated — so UI fixes are not hidden by the browser cache.
    Upload paths are capped by Content-Length **before the body is received** — multipart is fully received into a temp file before it reaches the handler,
    so a limit check inside the handler alone cannot protect the disk."""
    from tasks import i18n as _i18n                                # the import further down makes _i18n local to this function — bind it before the upload refusals use it
    deny = _access_denied(request) or _cross_site_denied(request)
    if deny is not None:
        return deny
    lim = UPLOAD_PATH_LIMITS.get(request.url.path) if request.method == "POST" else None
    if lim is not None:
        cl = request.headers.get("content-length")
        if cl is None or not cl.isdigit():
            return JSONResponse({"error": _i18n.t("server._no_cache_static.upload_length_required")}, status_code=411)
        if int(cl) > (lim() + 2) * 1e6:
            return JSONResponse({"error": _i18n.t("server._no_cache_static.upload_too_large", limit_mb=str(lim()), got_mb=str(int(int(cl) / 1e6)))}, status_code=413)
    lang_tok = None
    if _negotiated(request.url.path):                              # common task API · local LLM helper paths: emit sentences in the requested language (fallback: English → Korean). Korean without the header
        from tasks import i18n as _i18n
        lang = _i18n.negotiate(request.headers.get("accept-language"))
        lang_tok = _i18n.use(lang)
    try:
        resp = await call_next(request)
    finally:
        if lang_tok is not None:
            _i18n.reset(lang_tok)
    if lang_tok is not None:
        resp.headers["Content-Language"] = lang
        vary = resp.headers.get("Vary")                            # the body at the same URL varies with Accept-Language — so caches in between do not mix them up
        if "accept-language" not in (vary or "").lower():
            resp.headers["Vary"] = f"{vary}, Accept-Language" if vary else "Accept-Language"
    resp.headers["X-Frame-Options"] = "DENY"                          # keep this server's pages out of other pages' frames (clickjacking)
    if "content-security-policy" not in resp.headers:
        resp.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    if request.url.path.startswith("/static") or request.url.path in ("/", "/search", "/monitor", "/logs", "/device", "/offline", "/review"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp
CFG = None                      # argparse result (set in main)
BACKEND = None                  # upper LLM backend (safety_chat.select_backend)
LOOP: asyncio.AbstractEventLoop | None = None
_subs: list[asyncio.Queue] = []
_lock = threading.Lock()
STATE = {"search": None, "events": []}   # events: newest first, thumbnails as files
SEARCH = {"generation": 0, "last_bump": None}   # +1 whenever the search state changes (start/stop). A worker leaves the state alone unless it is its own generation
MON = {"frame": None, "frame_ts": 0.0, "pipeline": None, "device": None,
       "frame_mono": None, "device_mono": None,   # time.monotonic() beside frame_ts and device.received_at — the ages are taken from these
       "history": deque(maxlen=300),       # device history: 300 entries at 2 s intervals = 10 minutes
       "cams": {},                          # camera ID → {frame, frame_ts, pipeline, rx_fps, frame_kb, _last_rx, _frame_mono, _rx_mono} (one runner per channel)
       "fps_hist": deque(maxlen=300), "_fps_t": 0.0}   # pipeline FPS history (2 s intervals, 10 minutes) — so the trend shows even on a freshly opened page (9/6 feedback)
_frame_event: asyncio.Event | None = None   # new-frame arrival signal (wakes the MJPEG stream)


# ──────────────────── SSE ────────────────────
def _broadcast(kind: str, payload: dict):
    """Worker thread → asyncio subscriber queues (thread-safe)"""
    msg = json.dumps({"kind": kind, **payload}, ensure_ascii=False)
    if LOOP is None:
        return
    for q in list(_subs):
        LOOP.call_soon_threadsafe(q.put_nowait, msg)


def _public_event(ev: dict) -> dict:
    return {k: v for k, v in ev.items() if k != "thumbnail_jpeg_b64"}


def _search_public() -> dict | None:
    s = STATE["search"]
    if not s:
        return None
    return {k: v for k, v in s.items() if k != "spec_full" and not k.startswith("_")}   # _: the server's own bookkeeping (monotonic stamps)


# ──────────────────── Deploy (background thread) ────────────────────
# Every search status sentence has a stable code (search.message_code), listed here with the status it is written with and the names of its values
# (search.message_params). The app reads the code, not the sentence, and can show the state in its own language; the sentence itself follows
# the server's source language. A code keeps its meaning and its status, and each value its name and meaning; codes and values may be added (an app shows
# a code it does not know as the sentence, and leaves out values it does not know). Values are numbers, ids, codes or lists of them, except these, which
# are text shown as they are: why · error · summary (the server's own sentences), input_lost.reason and a runner_ended.reason that is not one of its codes
# (the runner's own text), outputs (what the runner start printed), approved_by (the candidate's approval note), since (the start time the device wrote)
# and log (a path on the device).
SEARCH_MESSAGE_CODES = {
    # starting a search (_start_search · _deploy) — no runner yet
    "search_starting": ("deploying", ()),
    "sample_deploying": ("deploying", ()),     # sample mode: no compile, embedding or transfer
    "sample_running": ("running", ()),         # sample mode: no runner
    "query_compiling": ("deploying", ()),
    "approved_spec": ("deploying", ()),        # the interpretation approved at acceptance is used as it is
    "capability_limits": ("deploying", ("verdict", "summary")),   # verdict: the capability check's verdict (degraded, cannot, …)
    "embedding": ("deploying", ()),            # building embeddings and sending them to the edge
    "aux_attached": ("deploying", ("candidate", "approved_by")),   # approved_by: cut to 40 characters
    "runner_starting": ("deploying", ()),
    "search_running": ("running", ("channel_count", "outputs")),   # outputs: one entry, as one runner process serves all channels ("cam1,cam2:…")
    "search_failed": ("error", ("error_type", "error")),   # a runner from before may still be alive if it was the stop that failed
    "sllm_not_ready": ("deploying", ("code",)),   # code: the sLLM preparation error code. Not sent today: the edge sLLM is prepared after the runner starts, and a failure then is only logged
    # after a web restart, and the runner going and coming back
    "search_restored": ("running", ("since",)),
    "runner_restart_pending": ("running", ("supervisor",)),   # supervisor: "server" (this PC's server) | "device" — no runner until it revives one
    "runner_restarted": ("running", ()),
    "runner_revived": ("running", ()),         # the server's supervisor on this PC revived it
    "runner_crashed_recovering": ("running", ("supervisor", "count", "limit")),   # no runner until the supervisor revives it
    "runner_crashed_repeatedly": ("error", ("minutes", "count", "log")),
    "runner_ended": ("ended", ("reason",)),    # reason: eos | signal | input_lost, or what the runner wrote (null if nothing)
    "input_lost": ("ended", ("camera", "reason")),
    # stopping
    "search_stopped": ("stopped", ()),
    "stop_runners_left": ("error", ("runners",)),   # runners: the ids of the runner processes still alive
    "stop_unconfirmed": ("error", ()),         # the stop was sent, but the device's answer said nothing about its runners (it could not be reached)
    "search_stopped_confirmed": ("stopped", ()),   # the runner was confirmed gone at the second check after a stop
    "search_stopped_device_control": ("stopped", ()),   # this and the next two: the stop was sent; its result is not read
    "search_stopped_model_swap": ("stopped", ()),
    "search_stopped_offline": ("stopped", ()),   # stopped for an offline analysis job
    # calibration (applying or reverting restarts the runner)
    "calibration_applying": ("deploying", ()),
    "calibration_reverting": ("deploying", ()),
    "calibration_applied": ("running", ("change_count", "fp_before", "fp_after", "tp_before", "tp_after", "outputs")),   # fp_* · tp_*: counts on the judged alarms, or null
    "calibration_reverted": ("running", ("outputs",)),
    "calibration_failed": ("error", ("action", "error_type", "error")),   # action: apply | revert
    # restarting the runner for a changed setting: aux groups · report priority · edge prompt
    "aux_restarting": ("deploying", ("mode",)),   # mode: on | off
    "aux_restarted": ("running", ("mode", "outputs")),
    "aux_not_restarted": ("error", ("why",)),   # this and the other *_not_restarted: the runner from before keeps running with the old settings
    "aux_failed": ("error", ("error_type", "error")),
    "report_policy_applying": ("deploying", ()),
    "report_policy_applied": ("running", ("outputs",)),
    "report_policy_not_restarted": ("error", ("why",)),
    "report_policy_failed": ("error", ("error_type", "error")),
    "edge_prompt_applying": ("deploying", ()),
    "edge_prompt_applied": ("running", ("outputs",)),
    "edge_prompt_not_restarted": ("error", ("why",)),
    "edge_prompt_failed": ("error", ("error_type", "error")),
}


def _plain(v):
    """A value of message_params in a form JSON always carries, so that no value can make GET /api/state or the state event fail: text, whole numbers,
    true/false and null as they are, finite numbers as they are (others as text), a sentence (Msg) as its source-language text, lists and dicts of these,
    anything else as its str()."""
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(v) else str(v)
    if isinstance(v, _i18n.Msg):
        return _i18n.source_text(v)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    return str(v)


def _plain_params(params) -> dict:
    """message_params made plain (_plain) — a value that cannot be (too deeply nested, or a str() that raises) becomes its str(), or null; this never raises."""
    out = {}
    for k, v in dict(params or {}).items():
        try:
            key = str(k)
        except Exception:                                      # noqa: BLE001
            continue
        try:
            out[key] = _plain(v)
        except Exception:                                      # noqa: BLE001
            try:
                out[key] = str(v)
            except Exception:                                  # noqa: BLE001
                out[key] = None
    return out


def _search_msg(s: dict, message: str, code: str | None = None, params: dict | None = None, status: str | None = None):
    """Changes the search status sentence together with its stable code (message_code) and the code's values (message_params), and the status when given —
    see SEARCH_MESSAGE_CODES. Every place that changes the sentence or the status goes through this (so a stale code is never left behind). The values are
    made plain first, so the state is never left half written."""
    plain = _plain_params(params)
    if status is not None:
        s["status"] = status
    s["message"], s["message_code"], s["message_params"] = message, code, plain


def _set_status(status: str, message: str = "", gen: int | None = None, code: str | None = None, params: dict | None = None):
    """With gen, writes only when the search is of that generation — an old worker that finishes late does not overwrite the new search's state.
    code · params: the sentence's code and values (_search_msg)."""
    with _lock:
        if STATE["search"] is None or (gen is not None and STATE["search"].get("generation") != gen):
            return
        _search_msg(STATE["search"], message, code, params, status)
    _broadcast("state", {"search": _search_public()})


def _search_stale(gen: int) -> bool:
    with _lock:
        return STATE["search"] is None or STATE["search"].get("generation") != gen


def _bump_generation(kind: str) -> int:
    """Bumps the generation (start or stop). The caller must hold _lock."""
    SEARCH["generation"] += 1
    SEARCH["last_bump"] = kind
    return SEARCH["generation"]


def _cmd_finish_if_open(cid: str | None, state: str, saved, **kw):
    """Closes the record only if it is still in progress — so a worker that wakes late does not overwrite a record the stop already closed."""
    c = COMMANDS.get(cid) if cid else None
    if c and c["state"] == "in_progress":
        _cmd_finish(cid, state, saved, **kw)


def _request_context_path(query_id: str) -> Path:
    return QUERY_DIR / f"query_{query_id}.request.json"


def _read_request_context(query_id: str) -> dict | None:
    """The request context written at search start (request, domain, options, generation, command_id). None if absent — no guessing."""
    p = _request_context_path(query_id)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except Exception:                                          # noqa: BLE001
        return None


def _attach_aux(npz: Path, spec: dict, status=None) -> dict | None:
    """Auxiliary group: attaches the approved candidate (--aux-candidate) to the combined query npz as an aux group (no vector recomputation). Returns: the aux block or None
    status gets the sentence (Msg)."""
    if not CFG.aux_candidate or spec.get("target_type") != "compound":
        return None
    try:
        cand = attach_aux.load_candidate(CFG.aux_candidate)
        _, ag = attach_aux.attach_file(npz, cand)
        spec.setdefault("aux_groups", {})["riding"] = ag
        if status:
            status(_i18n.Msg("server._attach_aux.attached_status", candidate=str(ag['candidate_id']), approved_by=str(str(ag.get('approved_by'))[:40])))
        print(_i18n.t("server._attach_aux.attached_log", candidate=str(ag['candidate_id']), npz=str(npz.name)))
        return ag
    except Exception as e:                                   # if the candidate file is missing or unapproved, continue geometry-only (the deploy is not blocked)
        print(_i18n.t("server._attach_aux.skipped", etype=str(type(e).__name__), error=str(e)))
        return None


def _capability(spec: dict) -> dict | None:
    """Request/capability judgment — leaves limits as tags without blocking the deploy.
    The deploy continues even if it fails: refusing service for lack of a capability judgment would defeat the point of serving the request right away (zero-shot)."""
    try:
        return capability_check.check(spec, CFG.device)
    except (Exception, SystemExit) as e:                     # noqa: BLE001  SystemExit too — so the capability judgment does not turn the request into a 500
        print(_i18n.t("server._capability.skipped", etype=str(type(e).__name__), error=str(e)))
        return None


def _compile_push(request: str, status=None, domain: str | None = None) -> tuple[dict, Path]:
    """Request → spec → embedding npz → send to the edge. Shared by the live search (_deploy) and offline analysis jobs.
    With domain, compiles with that pack (the offline job's body.domain); otherwise the server's current domain."""
    if status: status(_i18n.Msg("server._compile_push.compiling"))
    spec = _compile(request, domain or getattr(CFG, "domain", None), _backend_for(None))
    if status: status(_i18n.Msg("server._compile_push.spec_ready", query_id=str(spec['query_id']), summary=str(cq.summarize(spec).splitlines()[0])))
    QUERY_DIR.mkdir(exist_ok=True)
    npz = QUERY_DIR / f"query_{spec['query_id']}.npz"
    np.savez(npz, **build_embeddings(spec))
    _attach_aux(npz, spec, status)
    (QUERY_DIR / f"query_{spec['query_id']}.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    orch.scp(CFG.jetson, npz, f"{orch.JETSON_DIR}/")
    return spec, npz


def _sample_spec(request: str, dom: dict | None) -> dict:
    """The fixed spec for sample mode. If a domain was chosen, it is **fitted to that domain's targets and groups** and kept with a snapshot
    — so the screen can check select → accept → current-query display without a device or model.
    The content is still mock data, and no LLM, embedding or device call is made."""
    spec = {**SAMPLE_SPEC, "request": request}
    if not dom:
        return spec
    tname, tdef = next(iter((dom.get("targets") or {}).items()), (None, None))
    gname, gdef = next(iter((tdef or {}).get("groups", {}).items()), (None, None))
    if tname and request.strip().endswith(SAMPLE_BARE_FIND_SUFFIX) and len(request.strip()) <= 8:      # a bare find request (e.g. the Korean for "find a person"; examples: tasks/lang/ko/sample_mode.md): mock spec for a request with no attributes
        return {**spec, "target_type": tname, "groups": [], "match_rule": {"min_groups": 0, "min_prob": 0.45},
                "description": _i18n.source_text(_i18n.Msg("server._sample_spec.no_attributes", target=str(domain_defs.display_name(tdef)))), "query_id": f"sample_{dom['domain']}_any",
                "domain": dom["domain"], "domain_version": str(dom.get("version") or ""), "domain_runtime": domain_defs.runtime_snapshot(dom)}
    if tname and gname:
        spec = {**spec, "target_type": tname,
                "description": _i18n.source_text(_i18n.Msg("server._sample_spec.example", target=str(domain_defs.display_name(tdef)), group=str(gname))),
                "query_id": f"sample_{dom['domain']}_{gname}",
                "groups": [{"name": gname, "target": (gdef.get("labels") or ["?"])[0],
                            "region": gdef.get("region", "full"), "prompts": [], "type": tname}]}
    try:
        spec["domain"] = dom["domain"]; spec["domain_version"] = str(dom.get("version") or "")
        spec["domain_runtime"] = domain_defs.runtime_snapshot(dom)
    except Exception:                                     # noqa: BLE001
        pass
    return spec


def _deploy(request: str, dom: dict | None = None, gen: int | None = None, cmd_id: str | None = None, ctx: dict | None = None):
    """Search worker. gen is this worker's generation — compared before and after status updates and the runner start; if another search started or this one was stopped, it stops right there.
    ctx is the request context (domain, options) fixed at acceptance — the worker runs with it, not with the global CFG."""
    st = lambda status, msg="", code=None, params=None: _set_status(status, msg, gen, code, params)   # noqa: E731
    ctx = dict(ctx or {})
    opts = dict(ctx.get("options") or {})
    o = lambda k: opts.get(k) if k in opts else getattr(CFG, k, None)   # noqa: E731  accepted options first, else the server default

    def why_stale():
        """Why this worker's search is no longer current, as a sentence (the same one the stop uses)."""
        return _i18n.Msg("server.api_stop.cancelled_by_stop") if SEARCH.get("last_bump") == "stop" else _i18n.Msg("server._deploy.superseded_by_new")

    def superseded(where) -> bool:
        """where: the step, as a sentence (Msg). The refusal is kept as a sentence, so the command record renders in the language of whoever reads it."""
        if gen is None or not _search_stale(gen):
            return False
        print(_i18n.t("server._deploy.superseded_log", gen=str(gen), where=where, why=why_stale()))
        _cmd_finish_if_open(cmd_id, "rejected", False, error=_i18n.Msg("server._deploy.stale_where", why=why_stale(), where=where), retryable=False, code=409)
        return True

    def finish_ok(spec: dict, channels=None):                  # only from its own request's values — does not read the current public state (it may be another generation's)
        _cmd_finish_if_open(cmd_id, "done", True, result={"generation": gen, "query_id": spec.get("query_id"), "status": "running",
                                                          "deployed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                          "channels": [c["id"] for c in (channels or [])] or None, "request_context": ctx})

    def write_context(spec: dict):
        try:
            _request_context_path(spec["query_id"]).write_text(
                json.dumps({**ctx, "query_id": spec["query_id"], "generation": gen, "command_id": cmd_id}, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:                                 # noqa: BLE001  a failed context write does not block the search — it shows up as None on restore
            print(_i18n.t("server._deploy.context_write_failed", etype=str(type(e).__name__), error=str(e)))

    try:
        if CFG.no_edge:                                   # sample mode: fixed spec, no compile, embedding or transfer
            spec = _sample_spec(request, dom)
            if superseded(_i18n.Msg("server._deploy.where_after_sample_compile")):
                return
            st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.sample_deploying")), code="sample_deploying")
            with _lock:
                STATE["search"].update({"request": request, "query_id": spec["query_id"], "spec_full": spec, "summary": cq.summarize(spec),
                                        "targets": {g["name"]: g["target"] for g in spec["groups"]}, "relation": None, "target_type": spec["target_type"],
                                        "rule": spec["match_rule"], "reference_only": [], "note": spec["note"], "description": spec["description"], "edge": {},
                                        "domain": spec.get("domain"), "domain_version": spec.get("domain_version"),
                                        "capability": _capability(spec),
                                        "channels": orch.parse_channels(o("source") or CFG.source), "deployed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "deployed_ts": time.time(),
                                        "_deployed_mono": time.monotonic(), "_ev_floor": _EV_SEQ[0], "_floor_boot": _boot_clock()})
            time.sleep(0.3)
            if superseded(_i18n.Msg("server._deploy.where_after_sample_wait")):
                return
            st("running", _i18n.source_text(_i18n.Msg("server._deploy.sample_running")), code="sample_running")
            rid = orch.new_run_id(gen)
            with _lock:
                RUNNER["run_id"] = rid
                _run_start(rid, spec, orch.parse_channels(o("source") or CFG.source), o("riding_aux"), gen, cmd_id, ctx, reason="sample")
            finish_ok(spec, orch.parse_channels(o("source") or CFG.source))
            return
        st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.compiling")), code="query_compiling")
        spec = ctx.pop("approved_spec", None) or _preview_get(ctx.get("preview_token"))   # the copy handed over at acceptance wins — no reinterpretation after expiry. Removed from the public context
        if spec is not None:
            st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.approved_spec")), code="approved_spec")
            spec = copy.deepcopy(spec)
        else:
            spec = _compile(request, dom, _backend_for((ctx.get("llm") or {}).get("query_compile")))
        if superseded(_i18n.Msg("server._deploy.where_after_compile")):                                  # a compile that finished late does not overwrite a new search
            return
        with _lock:
            STATE["search"].update({
                "request": request, "query_id": spec["query_id"], "spec_full": spec,
                "summary": cq.summarize(spec),
                "targets": {(g["name"] if spec.get("target_type") != "compound" else f"{g['type'][:1]}:{g['name']}"): g["target"] for g in spec["groups"]},
                "relation": spec.get("relation"), "target_type": spec.get("target_type"),
                "rule": spec["match_rule"], "reference_only": spec.get("reference_only", []),
                "note": spec.get("note", ""), "description": spec["description"],
                "edge": spec.get("edge", {}),
                "domain": spec.get("domain"), "domain_version": spec.get("domain_version"),
                "capability": _capability(spec),
                "llm": {**(ctx.get("llm") or {}), "query_compile_used": spec.get("llm_used")},   # including the connection actually used
            })
        cap = STATE["search"].get("capability") or {}
        if cap.get("tags"):                                   # serve right away even if lacking — but not silently
            st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.capability", verdict=str(cap['verdict']), summary=str(cap['summary'][:160]))),
               code="capability_limits", params={"verdict": cap["verdict"], "summary": str(cap["summary"][:160])})
        st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.embedding")), code="embedding")
        QUERY_DIR.mkdir(exist_ok=True)
        npz = QUERY_DIR / f"query_{spec['query_id']}.npz"
        np.savez(npz, **build_embeddings(spec))
        ag = _attach_aux(npz, spec)
        if ag:
            st("deploying", _i18n.source_text(_i18n.Msg("server._attach_aux.attached_status", candidate=str(ag['candidate_id']), approved_by=str(str(ag.get('approved_by'))[:40]))),
               code="aux_attached", params={"candidate": str(ag["candidate_id"]), "approved_by": str(ag.get("approved_by"))[:40]})
        with _lock:
            STATE["search"]["aux"] = _aux_public(ag)
        (QUERY_DIR / f"query_{spec['query_id']}.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        write_context(spec)                                    # so restart recovery does not guess the domain or options
        if superseded(_i18n.Msg("server._deploy.where_before_transfer")):
            return
        orch.scp(CFG.jetson, npz, f"{orch.JETSON_DIR}/")
        if SLLM is not None:                                   # only the in-use mark first — preparation (startup) comes after the runner loads its engines (_sllm_after_runner below)
            SLLM.acquire("analysis_device", "search", "edge_alert")
        if superseded(_i18n.Msg("server._deploy.where_before_runner_start")):                               # do not start a second runner
            return
        # do not run if the configuration or LLM profile at approval time differs from now — so it does not quietly run on an old approval after a model change
        _ap = ctx.get("approved") or {}
        _rev_now = _config_rev(R.load_manifest(fd.DEVICE))
        if _ap.get("config_rev") and _ap["config_rev"] != _rev_now:
            raise RuntimeError(_i18n.source_text(_i18n.Msg("server._deploy.config_changed", approved=str(_ap['config_rev']), now=str(_rev_now))))
        if _ap.get("llm_revision") and _ap["llm_revision"] != _llm_revision():
            raise RuntimeError(_i18n.source_text(_i18n.Msg("server._deploy.llm_profile_changed", approved=str(_ap['llm_revision']), now=str(_llm_revision()))))
        st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.starting_search")), code="runner_starting")
        channels = orch.parse_channels(o("source") or CFG.source, o("source_kind") or "auto")
        with _lock:
            if STATE["search"] is not None and STATE["search"].get("generation") == gen:
                STATE["search"]["channels"] = channels
        # Run ownership: make an ID that points only to this run and embed it in the runner command line. The query npz name
        # is not a run identifier — restarting the same request gives the same name, so the old worker's cleanup also killed the new runner.
        run_id = orch.new_run_id(gen)

        def stop_my_runner():                                  # only my run — never touch another's runner
            _run_end(run_id, "superseded")
            try:
                orch.stop_remote_search(CFG.jetson, True, run_id)
            except Exception as e:                             # noqa: BLE001
                print(_i18n.t("server._deploy.late_runner_cleanup_failed", gen=str(gen), run_id=str(run_id), etype=str(type(e).__name__), error=str(e)))

        try:
            # guard is called **inside the run lock** — if it turns out here that we were superseded, none of stop, start or autostart happens.
            # Checking in advance outside the lock leaves a window where someone else starts between the check and the start.
            outs = orch.start_remote_channels(CFG.jetson, npz.name, channels, CFG.wake_url, CFG.cooldown,
                                              CFG.clip_engine, CFG.monitor_url, o("max_persons"),
                                              conf_a=o("conf_a"), min_person_h=o("min_person_h"), max_fps=o("max_fps"),
                                              idle_fps=o("idle_fps"), riding_aux=o("riding_aux"), self_body=o("exclude_self_body"),
                                              run_id=run_id, guard=(None if gen is None else lambda: not _search_stale(gen)),
                                              source_kind=o("source_kind") or "auto")
        except Exception as e:                                 # noqa: BLE001
            # Check by name — if a review tool loads orchestrator a second time, the class objects differ and isinstance misses.
            # So as not to swallow it wrongly, anything that is not StaleStart is re-raised as-is to the common handling below (failed).
            if type(e).__name__ != "StaleStart":
                raise
            superseded(_i18n.Msg("server._deploy.where_before_runner_start_locked"))                    # nothing was started — nothing to clean up either
            return
        # if a stop or new search happened while starting, clean up **only my runner** and leave the state alone
        if gen is not None and _search_stale(gen):
            stop_my_runner()
            superseded(_i18n.Msg("server._deploy.where_after_runner_start"))
            return
        out = ", ".join(outs)
        with _lock:                                            # update state and RUNNER in one go inside the lock, after rechecking the generation
            if STATE["search"] is None or STATE["search"].get("generation") != gen:
                stale_after = True
            else:
                stale_after = False
                _note_runner_start(o("riding_aux"), spec.get("query_id"), channels, run_id)
                STATE["search"]["deployed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                STATE["search"]["deployed_ts"] = time.time()
                STATE["search"]["_deployed_mono"], STATE["search"]["_ev_floor"] = time.monotonic(), _EV_SEQ[0]
                STATE["search"]["_floor_boot"] = _boot_clock()
                _run_start(run_id, spec, channels, o("riding_aux"), gen, cmd_id, ctx)          # run manifest
        if stale_after:
            stop_my_runner()
            superseded(_i18n.Msg("server._deploy.where_before_state_update"))
            return
        st("running", _i18n.source_text(_i18n.Msg("server._deploy.running", n=str(len(channels)), out=str(out))),
           code="search_running", params={"channel_count": len(channels), "outputs": list(outs)})
        finish_ok(spec, channels)
        # Fixed startup order: load runner engines → start the sLLM. With the sLLM (GGUF 3GB mmap) loaded first, shared memory got fragmented
        # and deserializing the ViT-L re-verification engine (600MB) failed (seen in a long demo run). Prepare when the runner's startup report arrives — the search start does not wait for it.
        threading.Thread(target=_sllm_after_runner, args=(run_id, gen, st), daemon=True, name="sllm-after-runner").start()
    except (Exception, SystemExit) as e:   # a deploy failure is shown on screen with its reason — request, domain and options (request_context) stay in STATE
        # Catch SystemExit too: compile_query raises "LLM backend unreachable" as SystemExit — uncaught, the thread dies silently
        # and the search stays in 'deploying' forever (e.g. external API failure → no local fallback → SystemExit)
        st("error", f"{type(e).__name__}: {e}", code="search_failed", params={"error_type": type(e).__name__, "error": str(e)})
        _cmd_finish_if_open(cmd_id, "failed", False, error=f"{type(e).__name__}: {e}", retryable=True)


def _start_search(request: str, dom: dict | None = None, ctx: dict | None = None, cmd_id: str | None = None) -> int:
    """dom: the domain definition to use for this request (resolved at request time). Even if a later request changes the global setting,
    the domain of an earlier run does not change. ctx: request context (domain, options) — recorded before the worker, so it survives a failure. Returns: the generation."""
    ctx = {**(ctx or {}), "request": request, "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    with _lock:
        gen = _bump_generation("start")
        STATE["search"] = {"request": request, "status": "deploying", "message": _i18n.source_text(_i18n.Msg("server._start_search.starting")),
                           "message_code": "search_starting", "message_params": {},
                           "query_id": None, "deployed_at": None, "generation": gen, "command_id": cmd_id, "request_context": ctx}
    threading.Thread(target=_deploy, args=(request, dom, gen, cmd_id, ctx), daemon=True).start()
    return gen


# ──────────────────── Event handling ────────────────────
def _persist(ev: dict):
    EVENT_DIR.mkdir(parents=True, exist_ok=True)
    with EVENTS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(_public_event(ev), ensure_ascii=False) + "\n")


def _make_report(ev_id: int, ev: dict, request: str, spec: dict, backend=None):
    report = orch.compose_report(backend or BACKEND, request, spec, ev)
    with _lock:
        for e in STATE["events"]:
            if e["id"] == ev_id:
                e["report"], e["report_status"] = report, "done"
                break
    _persist({**ev, "report": report, "report_status": "done", "id": ev_id})
    _broadcast("report", {"id": ev_id, "report": report})
    _broadcast("log", {"store": "events", "entry": {**_public_event(ev), "report": report, "id": ev_id}})


def _stale(mono_at, ttl: float) -> bool:
    """True when a value stamped with time.monotonic() at mono_at (None: never) is more than ttl seconds old. Cache ages, waits and
    rate windows use the monotonic clock: a wall-clock step, such as NTP correcting a hardware clock kept in local time, would
    otherwise keep a cache for hours or stretch a wait. Times that are shown stay wall-clock (summary periods: _boot_clock).
    The monotonic clock stops while the PC is suspended: after a resume an age counts only the time awake."""
    return mono_at is None or time.monotonic() - mono_at > ttl


def _boot_clock() -> float:
    """Seconds on a clock that a wall-clock step does not move and that goes on while the PC is suspended (CLOCK_BOOTTIME where
    there is one, else the monotonic clock). Summary periods use it: the start of a period is shown, so after a suspend it must
    still meet the end of the summary before, and after a step it must not come out later than its end."""
    clock = getattr(time, "CLOCK_BOOTTIME", None)
    return time.clock_gettime(clock) if clock is not None else time.monotonic()


def _since(mono_at):
    """Seconds since mono_at, a time.monotonic() stamp (None: never, and then None)."""
    return None if mono_at is None else time.monotonic() - mono_at


EVENT_UIDS: "OrderedDict[str, int]" = OrderedDict()      # recent alert uid → event id (dedupe of resends)
_EV_SEQ = [0]
REPLAY_REPORTS: list = []                                  # creation times of upper reports for resent alerts — so LLM calls do not explode when alerts arrive in bulk
REPLAY_REPORT_MAX, REPLAY_REPORT_WINDOW_S = 10, 600.0      # up to 10 reports per 10 minutes; beyond that, record only (the device's report sentence is in the edge log)



def _finite_json(x):
    """JSON from the device with NaN or Infinity in it (the reader takes them) — they become None, since every response refuses them."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite_json(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite_json(v) for v in x]
    return x


@app.post("/event")
async def receive_event(req: Request):
    """Channel #2 wake — immediate 200 within the edge's 5-second timeout. Report generation runs in the background."""
    ev = _finite_json(await req.json())                   # device-written: NaN or Infinity would break every response that carries it
    if not isinstance(ev, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if ev.get("event") == "offline_done":                 # offline analysis done notice → the job thread collects the results
        OFFLINE["done"][ev.get("query_id")] = ev
        _job_line(_i18n.Msg("server.receive_event.offline_done", n=str(ev.get('n_matches')), seconds=str(ev.get('elapsed_s')), speed=str(ev.get('speed_x'))))
        return {"ok": True, "offline": True}
    uid = ev.get("event_uid") if isinstance(ev.get("event_uid"), str) else None
    with _lock:
        if uid and uid in EVENT_UIDS:                          # the same alert after a resend or a lost response — accepted only once
            return {"ok": True, "duplicate": True, "id": EVENT_UIDS[uid]}
        s = STATE["search"]
        stale = (not s) or (ev.get("query_id") != s.get("query_id"))
        ev_id = max(int(time.time() * 1000), _EV_SEQ[0] + 1); _EV_SEQ[0] = ev_id   # so ids do not collide even when a resend batch arrives in the same ms
        if uid:
            EVENT_UIDS[uid] = ev_id
            while len(EVENT_UIDS) > 5000:
                EVENT_UIDS.popitem(last=False)
        replayed = bool(ev.get("replayed"))
        if replayed:                                           # an alert kept on the device while cut off from the PC, arriving late
            ev["delivery"] = {"replayed": True, "queued_at": ev.get("queued_at"), "received_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                              "note": _i18n.source_text(_i18n.Msg("server.receive_event.replayed_note"))}
            now = time.monotonic()
            REPLAY_REPORTS[:] = [t for t in REPLAY_REPORTS if now - t < REPLAY_REPORT_WINDOW_S]
            report_ok = len(REPLAY_REPORTS) < REPLAY_REPORT_MAX
            if report_ok and not stale:
                REPLAY_REPORTS.append(now)
        run_src = "runner" if ev.get("run_id") else ("server" if RUNNER.get("run_id") else "none")   # for old runners the server fills in the current run
        ev = {**ev, "id": ev_id, "received_at": time.strftime("%H:%M:%S"),
              "run_id": ev.get("run_id") or RUNNER.get("run_id"), "run_id_source": run_src,
              "report": None, "report_status": "stale" if stale else "pending"}
        ev.pop("thumb_url", None)                              # only the address of a thumbnail saved here — a device's value went into the old pages' <img src>
        thumb = ev.pop("thumbnail_jpeg_b64", None)
        if thumb:
            EVENT_DIR.mkdir(parents=True, exist_ok=True)
            (EVENT_DIR / f"{ev_id}.jpg").write_bytes(base64.b64decode(thumb))
            ev["thumb_url"] = f"/api/events/{ev_id}/thumb.jpg"
        STATE["events"].insert(0, ev)
        del STATE["events"][200:]
        request, spec = (s or {}).get("request"), (s or {}).get("spec_full")
        report_backend = _backend_for(((s or {}).get("llm") or {}).get("report"))        # the report profile pinned to this run
        make_report = (not stale) and (not replayed or report_ok)
        if replayed and not make_report:
            ev["report_status"] = "stale" if stale else "replayed_no_report"
        capped = False
        if make_report:                                        # per-alarm upper report cap — beyond it only the edge report sentence remains
            allowed, why_not = _report_allowed(ev.get("run_id"))
            if not allowed:
                make_report, capped = False, True
                ev["report_status"] = why_not
    _broadcast("event", {"event": _public_event(ev)})
    if (replayed and not make_report) or capped:
        _persist(ev)                                           # alerts that get no report are still recorded
    if make_report:
        threading.Thread(target=_make_report, args=(ev_id, ev, request, spec, report_backend), daemon=True).start()
    if not stale and CFG.edge_sync_s:
        _schedule_edge_sync(40, "event")            # fetch the log after the edge sLLM sentence is written (≈13~20 s)
    if not stale:
        _calib_maybe_start()                        # start once when the calibration conditions are met
    return {"ok": True, "id": ev_id, "stale": stale}


# ──────────────────── Alarm report cap · periodic summary report · calibration ────────────────────
# Cost: the upper report made per alarm uses a low-cost model (llm_router assignment), and its count also has a per-run hourly cap. The summary report that looks at several alarms together
# uses the upper model once per period. Calibration: a VLM judges the early alarms of a search and an LLM proposes comparison labels and thresholds → rescored on the PC with the same judging code as the edge,
# and if it passes, the runner is restarted to apply it (calibrate.py). All of these can be turned off with search options.
REPORT_MAX_PER_HOUR = int(os.environ.get("EFANTAS_REPORT_MAX_PER_HOUR") or 120)
SUMMARY_EVERY_MIN = float(os.environ.get("EFANTAS_SUMMARY_EVERY_MIN") or 15)
SUMMARY_LOCAL_ROWS = 40                                    # number of recent alarms put into a local LLM summary — about 60 tokens per row, leaving 700 tokens for the answer within ctx 8192
CALIBRATE_MODE = (os.environ.get("EFANTAS_CALIBRATE") or "auto").lower()
CALIB_MIN_EVENTS, CALIB_MIN_EVENTS_LATE, CALIB_LATE_S, CALIB_MAX_SAMPLES = 10, 6, 300.0, 36
REPORT_TIMES: dict = {}                                    # run_id → report times in the last hour
SUMMARIES: deque = deque(maxlen=100)
SUMMARY_BOOT: dict = {}                                    # generation → _boot_clock() of the last summary — times the period and gives its start
SUMMARY_UPTO: dict = {}                                    # generation → id of the newest alarm the last summary took in
CALIB: dict = {}                                           # generation → calibration state (new_spec and orig_spec are not exposed)
SUMMARIES_FILE = EVENT_DIR / "summaries.jsonl"
CALIB_DIR = EVENT_DIR.parent / "calibration"
TEXTS = langdata.load("ko" if _i18n.DEFAULT == _i18n.KO else "en", "server")["texts"]   # in the server's language: the Korean byte for byte, the English measured (tasks/lang/en/server.json)
# The summary and chat prompts ask for Korean and quote Korean words: they are Korean language data (tasks/lang/ko/server.json, verbatim —
# LLM-facing wording changes only when measured).
SUMMARY_SYS = (TEXTS["summary prompt"])


def _search_opt(name: str, default=None):
    """The current search's accepted options (request_context.options) — defaults if absent."""
    o = (((STATE["search"] or {}).get("request_context") or {}).get("options") or {})
    v = o.get(name)
    return default if v is None else v


def _report_allowed(run_id: str | None) -> tuple:
    """Whether to make a per-alarm upper report (call inside the lock). Not made if the run's count in the last hour is at or over the cap. Returns (allowed, reason)."""
    try:
        cap = int(_search_opt("report_max_per_hour", REPORT_MAX_PER_HOUR))
    except (TypeError, ValueError):
        cap = REPORT_MAX_PER_HOUR
    if cap <= 0:
        return False, "off"
    if len(REPORT_TIMES) > 50:                                 # drop the records of finished runs
        for k in list(REPORT_TIMES)[:-20]:
            REPORT_TIMES.pop(k, None)
    q = REPORT_TIMES.setdefault(run_id or "?", deque())
    now = time.monotonic()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= cap:
        return False, "capped"
    q.append(now)
    return True, None


def _summary_rows(evs: list) -> list:
    rows = []
    for e in evs:
        rows.append({"t": e.get("received_at") or str(e.get("timestamp") or "")[-8:], "cam": e.get("camera"), "pos": e.get("position"),
                     "score": e.get("score"), "attrs": {k: f"{a.get('label')} {a.get('prob')}" for k, a in (e.get("attributes") or {}).items()},
                     "track": ((e.get("origin") or {}).get("tracks") or [None])[0],
                     **({"fb": (e.get("feedback") or {}).get("verdict")} if e.get("feedback") else {}),
                     **({"late": True} if (e.get("delivery") or {}).get("replayed") else {})})
    return rows


_SUMMARY_LOCKS: dict = {}                                  # generation -> the lock of that search's summaries (a stop hands it on, api_stop)
SUMMARY_MANUAL_WAIT_S = 5.0                                # a manual request waits this long for a summary being made, then says so (the model call can outlast the app's wait)


def _summary_lock(gen) -> threading.Lock:
    """One summary of a search at a time: the timer and a manual request would otherwise take the same alarms, or put back each other's.
    A stop gives the search a new generation with the same place in the alarms and the same lock (api_stop), so a summary of the stopped
    search waits for one still being made from before the stop. Summaries of different searches take different alarms, so an earlier
    search's summary still being made does not hold up the current one. Locks of other generations that nobody holds are dropped here
    (a summary of a generation that is no longer current does nothing)."""
    with _lock:
        current = (STATE["search"] or {}).get("generation")
        for g in [g for g, lock in _SUMMARY_LOCKS.items() if g not in (gen, current) and not lock.locked()]:
            del _SUMMARY_LOCKS[g]
        return _SUMMARY_LOCKS.setdefault(gen, threading.Lock())


def _make_summary(gen, reason: str = "timer") -> dict | None:
    """The upper model (purpose summary) judges together the alarms of this generation (search) since the last summary. Not called if there are no new alarms or no report connection.
    Local LLMs are used too (a 14B-class local model passed the summary compatibility test): prepare the request-server sLLM and hold its in-use mark,
    and put in only the latest SUMMARY_LOCAL_ROWS alarms to fit the context (8192). One summary of a search at a time: a second caller waits for the first."""
    with _summary_lock(gen):
        return _summary_once(gen, reason)


def _manual_summary(gen) -> tuple[bool, dict | None]:
    """A summary asked for by hand: (busy, record). It does not queue behind a summary of the same search being made, which can take
    minutes (preparing a local model, then the model call); after SUMMARY_MANUAL_WAIT_S it answers busy, and that summary is broadcast
    when done."""
    lock = _summary_lock(gen)
    if not lock.acquire(timeout=SUMMARY_MANUAL_WAIT_S):
        return True, None
    try:
        return False, _summary_once(gen, "manual")
    finally:
        lock.release()


def _summary_once(gen, reason: str) -> dict | None:
    import llm_status
    if CFG is None or CFG.no_edge:                             # sample mode does not call external LLMs
        return None
    with _lock:
        s = STATE["search"]
        if not s or s.get("generation") != gen:
            return None
        qid, request, rid = s.get("query_id"), s.get("request"), RUNNER.get("run_id")
        prev = SUMMARY_BOOT.get(gen), SUMMARY_UPTO.get(gen)
        upto = prev[1] if prev[1] is not None else (s.get("_ev_floor") or 0)
        # by event order, not by time: ids only grow (receive_event), so a wall-clock step does not leave alarms out
        evs = [e for e in STATE["events"] if e.get("query_id") == qid and (e.get("id") or 0) > upto]
        backend = _backend_for(((s.get("llm") or {}).get("report")))
        now, boot = time.time(), _boot_clock()
        start = prev[0] if prev[0] is not None else s.get("_floor_boot")    # the last summary, else the search's start
        # the period's start as the wall clock reads now, whatever it did in between: a step would otherwise make it later than the
        # end, and the boot clock goes on through a suspend, so the start still meets the end of the summary before
        since = now - (boot - start) if start is not None else min(now, s.get("deployed_ts") or now)
        SUMMARY_BOOT[gen] = boot
        took = max((e.get("id") or 0 for e in evs), default=None)
        if took is not None:
            SUMMARY_UPTO[gen] = took
    if not evs or not backend:
        return None
    import safety_chat as sc
    local = sc.backend_kind(backend) == sc.KIND_LOCAL or not backend[2]
    cap = SUMMARY_LOCAL_ROWS if local else 80
    evs = list(reversed(evs))                                  # oldest first
    fmt = lambda t: time.strftime("%H:%M:%S", time.localtime(t))   # noqa: E731
    user = json.dumps({"request": request, "period": {"from": fmt(since), "to": fmt(now)}, "n_alarms": len(evs),
                       "alarms": _summary_rows(evs[-cap:]), **({"omitted_older": len(evs) - cap} if len(evs) > cap else {})}, ensure_ascii=False)
    rb = llm_router.route(backend, "summary")
    holder = f"summary:{uuid.uuid4().hex[:8]}"
    use_sllm = local and SLLM is not None
    try:
        if use_sllm:                                           # same as query interpretation (_compile): prepare it, and protect it from idle reclaim while in use
            SLLM.acquire("request_server", holder, "summary")
            SLLM.ensure_ready("request_server", "summary", _sllm_policy()["request_server"]["mode"])
        text = llm_router.chat_text(backend, [{"role": "system", "content": SUMMARY_SYS}, {"role": "user", "content": user}], "summary",
                                    timeout=240, gen={"reasoning_max_completion_tokens": 4000, "max_tokens": 700, "temperature": 0.2})
    except Exception as e:                                     # noqa: BLE001  a summary failure is non-fatal — retried next period
        llm_status.record("summary", rb, False, e)
        with _lock:
            gens = [gen]
            if STATE["search"] is s and s.get("generation") != gen:   # stopped during the call: the stop carried this summary's place and lock
                gens.append(s.get("generation"))               # over, so nothing has moved that place since — it goes back there too
            for g in gens:
                for table, value in ((SUMMARY_BOOT, prev[0]), (SUMMARY_UPTO, prev[1])):
                    if value is None:
                        table.pop(g, None)
                    else:
                        table[g] = value
        print(_i18n.t("server._make_summary.failed", etype=str(type(e).__name__), error=str(str(e)[:160])))
        return None
    finally:
        if use_sllm:
            SLLM.release(holder)
    llm_status.record("summary", rb, True)
    model = rb[3]
    if local:                                                  # local has no model name in backend — the file name the running runtime reports
        try:
            lo = _local_llm_observed()
            model = lo.get("running") or lo.get("configured") or "local"
        except Exception:                                      # noqa: BLE001
            model = "local"
    rec = {"id": int(now * 1000), "generation": gen, "run_id": rid, "query_id": qid, "request": request, "reason": reason,
           "from": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since)), "to": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
           "n_events": len(evs), "text": text, "model": model, "profile": "local" if local else "external"}
    with _lock:
        SUMMARIES.appendleft(rec)
        if STATE["search"] and STATE["search"].get("generation") == gen:
            STATE["search"]["last_summary"] = {k: rec[k] for k in ("id", "to", "n_events", "text", "model")}
    try:
        EVENT_DIR.mkdir(parents=True, exist_ok=True)
        with SUMMARIES_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
    _broadcast("summary", rec)
    oplog.log("llm_cv", "search_summary", generation=gen, run_id=rid, n_events=len(evs), model=model, profile=rec["profile"], reason=reason)
    return rec


def _summary_loop():
    """Every 30 seconds: if the running search's summary period (summary_every_min, 0=off) has passed, one summary report."""
    while True:
        time.sleep(30)
        try:
            if CFG is None or CFG.no_edge:
                continue
            with _lock:
                s = STATE["search"]
                gen = (s or {}).get("generation")
                running = bool(s) and s.get("status") == "running"
                last = SUMMARY_BOOT.get(gen)
                start = last if last is not None else (s or {}).get("_floor_boot")   # the last summary, else the search's start
            if not running:
                continue
            every = float(_search_opt("summary_every_min", SUMMARY_EVERY_MIN) or 0)
            if every > 0 and (start is None or _boot_clock() - start >= every * 60):
                _make_summary(gen)
        except Exception as e:                                 # noqa: BLE001
            print(_i18n.t("server._summary_loop.error", etype=str(type(e).__name__), error=str(e)))


@app.get("/api/search/summaries")
async def api_summaries(limit: int = 20, all: int = 0):
    """Periodic summary reports (newest first). With all=1, past searches too (those from before a server restart come from summaries.jsonl)."""
    with _lock:
        gen = (STATE["search"] or {}).get("generation")
        rows = [r for r in SUMMARIES if all or r.get("generation") == gen][:max(1, min(100, limit))]
    return {"summaries": rows, "generation": gen, "every_min": _search_opt("summary_every_min", SUMMARY_EVERY_MIN),
            "model": llm_router.table().get("summary", {}).get("model"),
            "note": _i18n.t("server.api_summaries.note")}


@app.post("/api/search/summary")
async def api_summary_now():
    with _lock:
        s = STATE["search"]; gen = (s or {}).get("generation")
    if not s:
        return JSONResponse({"error": _i18n.t("server.api_summary_now.no_active_search")}, status_code=400)
    busy, rec = await asyncio.to_thread(_manual_summary, gen)
    if busy:
        return {"ok": False, "summary": None, "busy": True, "why": _i18n.t("server.api_summary_now.why_busy")}
    return {"ok": rec is not None, "summary": rec, **({} if rec else {"why": _i18n.t("server.api_summary_now.why_none")})}


def _calib_mode() -> str:
    m = str(_search_opt("calibrate", CALIBRATE_MODE) or "off").lower()
    return m if m in ("off", "propose", "auto") else "off"


def _calib_public(c: dict | None) -> dict | None:
    return {k: v for k, v in c.items() if k not in ("new_spec", "orig_spec")} if c else None


def _calib_set(gen, **kw) -> dict:
    with _lock:
        c = CALIB.setdefault(gen, {"generation": gen})
        msg = kw.pop("log", None)
        c.update(kw)
        if msg:
            c.setdefault("log", []).append(f"{time.strftime('%H:%M:%S')} {msg}")
            c["message"] = msg
        pub = _calib_public(c)
    _broadcast("calibration", pub)
    return pub


def _calib_face_blur_block() -> str | None:
    """No calibration while face blur on outgoing images (out_general, on by default — tasks/face_blur.py) is on → the blocking reason (text) or None.
    Sending blurred alarm images makes head-area conditions (hard hats etc.) unjudgeable and skews calibration — so instead of sending them blurred, nothing is sent. Blocks if the setting cannot be read."""
    try:
        blur = _tasks().face_blur_policy()["out_general"]
    except Exception:                                                   # noqa: BLE001
        blur = True
    return _i18n.source_text(_i18n.Msg("server._calib_face_blur_block.blocked")) if blur else None


def _calib_maybe_start() -> None:
    """Called on every received event. When the condition is met (10 alarms, or 6 after 5 minutes), starts calibration once per generation."""
    if CFG is None or CFG.no_edge:
        return
    with _lock:
        s = STATE["search"]
        if not s or s.get("status") != "running":
            return
        gen, qid = s.get("generation"), s.get("query_id")
        if gen in CALIB or _calib_mode() == "off":
            return
        spec = s.get("spec_full") or {}
        n = sum(1 for e in STATE["events"] if e.get("query_id") == qid and (e.get("evidence") or e.get("snapshot")))
        age = time.monotonic() - s["_deployed_mono"] if s.get("_deployed_mono") is not None else 0.0
        if n < CALIB_MIN_EVENTS and not (n >= CALIB_MIN_EVENTS_LATE and age >= CALIB_LATE_S):
            return
        backend = _backend_for(((s.get("llm") or {}).get("report")))
        if spec.get("target_type") == "compound" or not [g for g in spec.get("groups") or [] if not g.get("gate")]:
            CALIB[gen] = {"generation": gen, "status": "unsupported", "why": _i18n.source_text(_i18n.Msg("server._calib_maybe_start.unsupported"))}
            return
        if not backend or not backend[2]:
            CALIB[gen] = {"generation": gen, "status": "skipped", "why": _i18n.source_text(_i18n.Msg("server._calib_maybe_start.no_external_llm"))}
            return
        fb = _calib_face_blur_block()
        if fb:
            CALIB[gen] = {"generation": gen, "status": "skipped", "why": fb}
            return
        CALIB[gen] = {"generation": gen, "status": "starting", "mode": _calib_mode(), "reason": "auto", "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    threading.Thread(target=_calib_run, args=(gen, "auto"), daemon=True, name="calibration").start()


def _calib_samples(evs: list, work: Path) -> list:
    """Alarm → calibration sample. Prefers the clean target crop the edge left (evidence.crop); otherwise removes the text band from the snapshot and crops."""
    import cv2
    remote = [(e.get("evidence") or {}).get("crop") or e.get("snapshot") for e in evs]
    got = {p.name: p for p in orch.pull_files(CFG.jetson, [r for r in remote if r], work / "img")}
    out = []
    for e in evs:
        evd = e.get("evidence") or {}
        crop = box = None
        if evd.get("crop") and evd.get("box") and Path(evd["crop"]).name in got:
            crop, box = cv2.imread(str(got[Path(evd["crop"]).name])), evd["box"]
        elif e.get("snapshot") and Path(e["snapshot"]).name in got and (evd.get("bbox") or e.get("bbox")):
            img = cv2.imread(str(got[Path(e["snapshot"]).name])); bbox = evd.get("bbox") or e.get("bbox")
            if img is not None:
                crop, box = calib_mod.margin_crop(calib_mod.blank_label(img, bbox), bbox)
        if crop is None or box is None:
            continue
        out.append({"id": e["id"], "crop": crop, "box": [int(v) for v in box], "jpeg": calib_mod.vlm_jpeg(crop, box),
                    "type": e.get("type"), "score": e.get("score"), "attributes": e.get("attributes"), "feedback": e.get("feedback")})
    return out


def _calib_run(gen, reason: str = "auto") -> None:
    try:
        with _lock:
            s = STATE["search"]
            if not s or s.get("generation") != gen:
                return
            spec = copy.deepcopy(s.get("spec_full")); request, qid = s.get("request"), s.get("query_id")
            evs = [dict(e) for e in STATE["events"] if e.get("query_id") == qid][:CALIB_MAX_SAMPLES]
            backend = _backend_for(((s.get("llm") or {}).get("report")))
            opts = dict(((s.get("request_context") or {}).get("options") or {}))
        fb = _calib_face_blur_block()                                   # the same for manually started calibration (checked before fetching alarm images)
        if fb:
            _calib_set(gen, status="skipped", why=fb, log=_i18n.source_text(_i18n.Msg("server._calib_run.skipped_face_blur")))
            return
        _calib_set(gen, status="collecting", mode=_calib_mode(), reason=reason, n_events=len(evs), log=_i18n.source_text(_i18n.Msg("server._calib_run.started", n=str(len(evs)))))
        work = CALIB_DIR / f"{qid}_g{gen}_{time.strftime('%Y%m%d_%H%M%S')}"
        samples = _calib_samples(evs, work)
        if len(samples) < CALIB_MIN_EVENTS_LATE:
            _calib_set(gen, status="skipped", why=_i18n.source_text(_i18n.Msg("server._calib_run.too_few_samples", n=str(len(samples)))), log=_i18n.source_text(_i18n.Msg("server._calib_run.skipped_few_samples")))
            return
        _calib_set(gen, status="judging", n_samples=len(samples))
        res = calib_mod.run(backend, request, spec, samples, work, options=opts, log=lambda m: _calib_set(gen, log=m))
        rec = {k: v for k, v in res.items() if k != "new_spec"}
        work.mkdir(parents=True, exist_ok=True)
        (work / "result.json").write_text(json.dumps({**rec, "request": request, "query_id": qid, "generation": gen,
                                                      "new_spec": res.get("new_spec")}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        with _lock:
            c = CALIB.setdefault(gen, {"generation": gen})
            c.update(new_spec=res.get("new_spec"), orig_spec=spec)
        ver = res.get("verification") or {}
        _calib_set(gen, status=res["status"], why=res.get("why"), judged=res.get("judged"), changes=res.get("changes"),
                   option_changes=res.get("option_changes"), verification={k: v for k, v in ver.items() if k != "lost_tp"},
                   proposal_reason=(res.get("proposal") or {}).get("reason"), proposal_model=res.get("proposal_model"),
                   record=str(work / "result.json"), finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                   log=_i18n.source_text(_i18n.Msg("server._calib_run.judged", judged=str(res.get('judged')), why=str(res.get('why')))))
        oplog.log("llm_cv", "calibration", generation=gen, query_id=qid, status=res["status"], why=res.get("why"),
                  changes=res.get("changes"), judged=res.get("judged"), verification={k: v for k, v in ver.items() if k != "lost_tp"})
        if res["status"] == "proposed":
            if _calib_mode() == "auto" and ver.get("auto_ok"):
                ok, why = _calib_apply(gen, by="auto")
                if not ok:
                    _calib_set(gen, log=_i18n.source_text(_i18n.Msg("server._calib_run.auto_apply_failed", why=str(why))))
            else:
                _calib_set(gen, log=_i18n.source_text(_i18n.Msg("server._calib_run.proposed_only"))
                           + ("" if _calib_mode() != "auto" else
                              _i18n.source_text(_i18n.Msg("server._calib_run.auto_unmet_open")) + (_i18n.source_text(_i18n.Msg("server._calib_run.recall_uncheckable")) if not ver.get("recall_checkable")
                                                          else _i18n.source_text(_i18n.Msg("server._calib_run.would_lose_tp", n=str(len(ver.get('lost_tp') or []))))) + ")"))
    except Exception as e:                                     # noqa: BLE001  a calibration failure does not block the search
        _calib_set(gen, status="failed", why=f"{type(e).__name__}: {str(e)[:200]}", log=_i18n.source_text(_i18n.Msg("server._calib_run.failed")))


def _calib_apply(gen, by: str = "api", revert: bool = False) -> tuple:
    """Rebuilds the query npz with the calibrated spec (or the original spec) and restarts the runner — same generation, same query name (no recompile)."""
    with _lock:
        s = STATE["search"]; c = CALIB.get(gen)
        if not s or s.get("generation") != gen or not c:
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.no_record"))
        if s.get("status") != "running":
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.not_running", status=str(s.get('status'))))
        base = c.get("orig_spec") if revert else c.get("new_spec")
        if base is None:
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.no_spec"))
        if revert and not c.get("applied_at"):
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.nothing_applied"))
        spec_new = copy.deepcopy(base)
        opts = dict(((s.get("request_context") or {}).get("options") or {}))
        if revert:
            opts.update(c.get("options_before") or {})
        elif by != "auto":                                     # options (excluding one's own body, etc.) cannot be verified by rescoring — only when a person applies them
            opts.update(c.get("option_changes") or {})
        channels = s.get("channels") or orch.parse_channels(opts.get("source") or CFG.source, opts.get("source_kind") or "auto")
        changes = c.get("changes") or []
        opts_before = {k: ((s.get("request_context") or {}).get("options") or {}).get(k) for k in (c.get("option_changes") or {})} if by != "auto" else {}
    if JOB["running"]:
        return False, _i18n.source_text(_i18n.Msg("server._calib_apply.job_running", title=str(JOB['title'])))
    spec_new["calibration"] = None if revert else {"applied_at": time.strftime("%Y-%m-%d %H:%M:%S"), "by": by, "changes": changes}
    if revert:
        _set_status("deploying", _i18n.source_text(_i18n.Msg("server._calib_apply.reverting")) + _i18n.source_text(_i18n.Msg("server._calib_apply.restart_steps")), gen,
                    code="calibration_reverting")
    else:
        _set_status("deploying", _i18n.source_text(_i18n.Msg("server._calib_apply.applying")) + _i18n.source_text(_i18n.Msg("server._calib_apply.restart_steps")), gen,
                    code="calibration_applying")
    try:
        npz = QUERY_DIR / f"query_{spec_new['query_id']}.npz"
        np.savez(npz, **build_embeddings(spec_new))
        _attach_aux(npz, spec_new)
        why = query_detector_mismatch(npz)
        if why:
            raise RuntimeError(why)
        (QUERY_DIR / f"query_{spec_new['query_id']}.json").write_text(json.dumps(spec_new, ensure_ascii=False, indent=2), encoding="utf-8")
        orch.scp(CFG.jetson, npz, f"{orch.JETSON_DIR}/")
        if _search_stale(gen):
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.search_changed"))
        if SLLM is not None:                                   # fixed startup order (runner → sLLM): stop it briefly so loading the big engines is not blocked by sLLM memory fragments
            try:                                               # a normal stop is refused because this search is using it — stop it if this server manages the runtime (it is prepared again soon)
                r_ = SLLM.stop(SLLM.runtime_for("analysis_device").runtime_id, force_owned=True)
                oplog.log("llm_cv", "calibration_sllm_stop", **{k: v for k, v in (r_ or {}).items() if k in ("stopped", "reason", "pid")})
            except Exception as e:                             # noqa: BLE001
                print(_i18n.t("server._calib_apply.sllm_stop_failed", etype=str(type(e).__name__), error=str(e)))
        rid = orch.new_run_id(gen)
        outs = orch.start_remote_channels(CFG.jetson, npz.name, channels, CFG.wake_url, CFG.cooldown, CFG.clip_engine, CFG.monitor_url,
                                          opts.get("max_persons"), conf_a=opts.get("conf_a"), min_person_h=opts.get("min_person_h"),
                                          max_fps=opts.get("max_fps"), idle_fps=opts.get("idle_fps"), riding_aux=opts.get("riding_aux"),
                                          self_body=opts.get("exclude_self_body"), run_id=rid, guard=lambda: not _search_stale(gen),
                                          source_kind=opts.get("source_kind") or "auto")
    except Exception as e:                                     # noqa: BLE001
        if type(e).__name__ == "StaleStart":
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.search_changed"))
        _set_status("error", _i18n.source_text(_i18n.Msg("server._calib_apply.failed_status", action=_i18n.Msg("server._calib_apply.action_revert") if revert else _i18n.Msg("server._calib_apply.action_apply"), etype=str(type(e).__name__), error=str(e))), gen,
                    code="calibration_failed", params={"action": "revert" if revert else "apply", "error_type": type(e).__name__, "error": str(e)})
        return False, f"{type(e).__name__}: {e}"
    with _lock:
        s = STATE["search"]
        if not s or s.get("generation") != gen:
            return False, _i18n.source_text(_i18n.Msg("server._calib_apply.search_changed"))
        s["spec_full"] = spec_new
        s["summary"], s["rule"] = cq.summarize(spec_new), spec_new.get("match_rule")
        ctx = s.setdefault("request_context", {})
        ctx["options"] = opts
        _note_runner_start(opts.get("riding_aux"), spec_new.get("query_id"), channels, rid)
        c = CALIB[gen]
        if revert:
            c.update(status="reverted", reverted_at=time.strftime("%Y-%m-%d %H:%M:%S"), applied_run_id=None)
        else:
            c.update(status="applied", applied_at=time.strftime("%Y-%m-%d %H:%M:%S"), applied_by=by, applied_run_id=rid, options_before=opts_before)
        s["calibration"] = {"status": c["status"], "changes": changes, "at": c.get("reverted_at") if revert else c.get("applied_at")}
        _run_start(rid, spec_new, channels, opts.get("riding_aux"), gen, None, ctx,           # run manifest — inside the lock, like _deploy
                   reason="restart:calibration" + (":revert" if revert else ""))
    ver = (CALIB[gen].get("verification") or {})
    if revert:
        msg = _i18n.source_text(_i18n.Msg("server._calib_apply.running_reverted", outs=", ".join(outs)))
        _set_status("running", msg, gen, code="calibration_reverted", params={"outputs": list(outs)})
    else:
        cur_v, new_v = ver.get("current") or {}, ver.get("proposed") or {}
        msg = _i18n.source_text(_i18n.Msg("server._calib_apply.running_applied", n=str(len(changes)),
                                          fp_before=str(cur_v.get('fp')), fp_after=str(new_v.get('fp')),
                                          tp_before=str(cur_v.get('tp')), tp_after=str(new_v.get('tp')),
                                          outs=", ".join(outs)))
        _set_status("running", msg, gen, code="calibration_applied",
                    params={"change_count": len(changes), "fp_before": cur_v.get("fp"), "fp_after": new_v.get("fp"),
                            "tp_before": cur_v.get("tp"), "tp_after": new_v.get("tp"), "outputs": list(outs)})
    _calib_set(gen, log=(_i18n.source_text(_i18n.Msg("server._calib_apply.log_reverted")) if revert else _i18n.source_text(_i18n.Msg("server._calib_apply.log_applied", by=str(by))) + "; ".join(changes[:6])))
    oplog.log("llm_cv", "calibration_revert" if revert else "calibration_apply", generation=gen, run_id=rid, by=by, changes=changes)
    threading.Thread(target=_sllm_after_runner, args=(rid, gen, lambda st_, m, code=None, params=None: _set_status(st_, m, gen, code, params)),
                     daemon=True, name="sllm-after-calib").start()
    return True, msg


@app.get("/api/search/calibration")
async def api_calibration_get():
    with _lock:
        s = STATE["search"]; gen = (s or {}).get("generation")
        c = _calib_public(CALIB.get(gen))
    return {"generation": gen, "mode": _calib_mode() if s else None, "calibration": c,
            "trigger": {"min_events": CALIB_MIN_EVENTS, "or_after_s": CALIB_LATE_S, "with_min_events": CALIB_MIN_EVENTS_LATE, "max_samples": CALIB_MAX_SAMPLES},
            "rules": {"keep_tp_min": calib_mod.KEEP_TP_MIN, "min_tp_for_auto": calib_mod.MIN_TP_FOR_AUTO,
                      "knobs": [_i18n.t("server.api_calibration_get.knob_labels"), _i18n.t("server.api_calibration_get.knob_group_min_prob"),
                                _i18n.t("server.api_calibration_get.knob_rule"), _i18n.t("server.api_calibration_get.knob_self_body")],
                      "atom_rule": _i18n.t("server.api_calibration_get.atom_rule") % calib_mod.TP_DROP_MAX},
            "models": {k: llm_router.table().get(k, {}).get("model") for k in ("judge", "calibration")},
            "actions": "POST /api/search/calibration {action: run|apply|revert|off}",
            "note": _i18n.t("server.api_calibration_get.note") % CALIBRATE_MODE}


@app.post("/api/search/calibration")
async def api_calibration_post(req: Request):
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    act = str(body.get("action") or "")
    with _lock:
        s = STATE["search"]; gen = (s or {}).get("generation")
        c = CALIB.get(gen)
        running = bool(s) and s.get("status") == "running"
    if not s:
        return JSONResponse({"error": _i18n.t("server.api_calibration_post.no_active_search")}, status_code=400)
    if act == "run":
        if CFG.no_edge:
            return JSONResponse({"error": _i18n.t("server.api_calibration_post.sample_mode")}, status_code=409)
        if not running:
            return JSONResponse({"error": _i18n.t("server.api_calibration_post.not_running")}, status_code=409)
        if c and c.get("status") in ("starting", "collecting", "judging"):
            return JSONResponse({"error": _i18n.t("server.api_calibration_post.in_progress")}, status_code=409)
        with _lock:
            CALIB[gen] = {"generation": gen, "status": "starting", "mode": _calib_mode(), "reason": "manual", "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        threading.Thread(target=_calib_run, args=(gen, "manual"), daemon=True, name="calibration").start()
        return {"ok": True, "state": "started"}
    if act in ("apply", "revert"):
        if not c:
            return JSONResponse({"error": _i18n.t("server.api_calibration_post.no_record")}, status_code=404)
        if act == "apply" and c.get("status") not in ("proposed", "rejected"):
            return JSONResponse({"error": _i18n.t("server.api_calibration_post.no_proposal", status=str(c.get('status')))}, status_code=409)
        ok, msg = await asyncio.to_thread(_calib_apply, gen, "api", act == "revert")
        return {"ok": ok, "message": msg} if ok else JSONResponse({"error": msg}, status_code=409)
    if act == "off":
        with _lock:
            if not c or c.get("status") not in ("starting", "collecting", "judging"):
                CALIB[gen] = {**(c or {}), "generation": gen, "status": "off", "why": _i18n.source_text(_i18n.Msg("server.api_calibration_post.turned_off"))}
        return {"ok": True}
    return JSONResponse({"error": _i18n.t("server.api_calibration_post.bad_action")}, status_code=400)


# ──────────────────── API ────────────────────
@app.get("/")
async def home():
    """Home dashboard — search, device, today's stats, live view, recent events and analyses on one screen"""
    return FileResponse(HERE / "static" / "home.html")


@app.get("/search")
async def index():
    return FileResponse(HERE / "static" / "index.html")


def _countable(v):
    """A value for Counter: device-written fields can be any JSON type; lists and objects count by their text."""
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)                                          # NaN · Infinity: the response encoder refuses them
    return v if v is None or isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False, sort_keys=True)[:120]


@app.get("/api/home")
async def api_home():
    """One-call aggregate for the dashboard (no ssh — device cache and in-memory state only)"""
    today = time.strftime("%Y-%m-%d")
    with _lock:
        events = [_public_event(e) for e in STATE["events"]]
        search = _search_public()
        job = _job_public()
        offline = [{k: v for k, v in r.items() if k != "summary"} for r in OFFLINE["results"][:3]]
    todays = [e for e in events if str(e.get("timestamp") or "").startswith(today) and e.get("event", "query_match") == "query_match"]
    by_query = Counter(_countable(e.get("query_id")) for e in todays)   # device-written: any JSON type
    by_cam = Counter(_countable(e.get("camera")) for e in todays)
    try:
        chain = _chain_info()
    except Exception as e:                                # so a manifest problem does not kill the home page
        chain = {"chain": [], "chain_names": [], "error": f"{type(e).__name__}: {e}"}
    d = MON["device"] or {}
    dev_age = _since(MON.get("device_mono")) if MON["device"] else None
    cams = {cid: {"pipeline": c.get("pipeline"), "frame_age": round(age, 1) if (age := _since(c.get("_frame_mono"))) is not None else None}
            for cid, c in MON["cams"].items()}
    fps_last = (list(MON["fps_hist"])[-1]["fps"] if MON["fps_hist"] else None)
    return {"now": time.strftime("%Y-%m-%d %H:%M:%S"), "search": search, "job": job, "backend": BACKEND[0], "edge": CFG.jetson,
            "device": {k: d.get(k) for k in ("device", "ram_used_mb", "ram_total_mb", "gpu_pct", "cpu_pct", "power_w", "temp_gpu", "sllm", "runner", "received_at")},
            "device_age": round(dev_age, 1) if dev_age is not None else None,
            "chain": [{k: L.get(k) for k in ("name", "type", "when", "model", "enabled", "base", "target_types", "compat")} for L in chain.get("chain", [])],
            "manifest_synced": DEV.get("remote") is not None and DEV["remote"].get("manifest") is not None,
            "cams": cams, "fps_last": fps_last,
            "today": {"date": today, "matches": len(todays), "by_query": dict(by_query.most_common(5)), "by_camera": dict(by_cam),
                      "reports_done": sum(1 for e in todays if e.get("report"))},
            "recent_events": events[:6], "offline": offline,
            "edge_sync": {"last": _SYNC["last"], "lines": _SYNC["lines"], "error": _SYNC["error"]},
            "options": {"source": CFG.source, "max_persons": CFG.max_persons, "conf_a": CFG.conf_a, "min_person_h": CFG.min_person_h,
                        "max_fps": CFG.max_fps, "idle_fps": CFG.idle_fps}}


@app.get("/monitor")
async def monitor_page():
    return FileResponse(HERE / "static" / "monitor.html")


@app.get("/device")
async def device_page():
    return FileResponse(HERE / "static" / "device.html")


@app.get("/logs")
async def logs_page():
    return FileResponse(HERE / "static" / "logs.html")


# ──────────────────── Logs·chat ────────────────────
CHAT_PROMPT = TEXTS["chat prompt"]


@app.get("/api/logs")
async def api_logs(store: str = "events", limit: int = 100, camera: str | None = None, q: str | None = None,
                   kind: str | None = None):
    if store not in oplog.FILES:
        return JSONResponse({"error": _i18n.t("server.api_logs.bad_store", stores=str(list(oplog.FILES)))}, status_code=400)
    rows = oplog.read(store, min(max(limit, 1), 1000), camera=camera or None, q=q or None, kind=kind or None)
    if store == "events":
        for e in rows:
            e.pop("thumb_url", None)                           # the same as the live list: only the server's own address
            if e.get("id") and (EVENT_DIR / f"{e['id']}.jpg").exists():
                e["thumb_url"] = f"/api/events/{e['id']}/thumb.jpg"
    return {"store": store, "rows": rows, "count": len(rows)}


@app.post("/api/logs/sync")
async def api_logs_sync():
    if CFG.no_edge:
        return _sample_blocked(_i18n.t("server.api_logs_sync.what"))
    try:
        n = await asyncio.to_thread(oplog.sync_edge, CFG.jetson)
        return {"ok": True, "lines": n}
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"}, status_code=502)


@app.post("/api/chat")
async def api_chat(req: Request):
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    q = (body.get("question") or "").strip()
    if not q:
        return JSONResponse({"error": _i18n.t("server.api_chat.question_empty")}, status_code=400)
    stores = [s_ for s_ in (body.get("stores") or ["events", "edge", "llm_cv"]) if s_ in oplog.FILES]
    camera = body.get("camera") or None
    context, n = oplog.build_context(stores, per_store=int(body.get("per_store") or 40), camera=camera)
    messages = [{"role": "system", "content": CHAT_PROMPT},
                {"role": "user", "content": f"[Logs: {n}]\n{context or '(no logs)'}\n\n[Question] {q}"}]
    t0 = time.monotonic()
    try:
        answer = await asyncio.to_thread(orch._chat, BACKEND, messages)
        backend = BACKEND[0]
    except Exception as e:
        return JSONResponse({"error": _i18n.t("server.api_chat.llm_failed", etype=str(type(e).__name__), error=str(e))}, status_code=502)
    ms = round((time.monotonic() - t0) * 1000)
    entry = oplog.log("chat", "qa", question=q, answer=answer, backend=backend, context_entries=n,
                      stores=stores, camera=camera, ms=ms)
    return {"answer": answer, "backend": backend, "context_entries": n, "ms": ms, "ts": entry["ts"]}


@app.post("/api/chat/stream")
async def api_chat_stream(req: Request):
    """Streaming version of /api/chat — streams delta chunks over SSE and sends done (metadata) at the end. Recorded in the chat store on completion."""
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    q = (body.get("question") or "").strip()
    if not q:
        return JSONResponse({"error": _i18n.t("server.api_chat_stream.question_empty")}, status_code=400)
    stores = [s_ for s_ in (body.get("stores") or ["events", "edge", "llm_cv"]) if s_ in oplog.FILES]
    camera = body.get("camera") or None
    context, n = oplog.build_context(stores, per_store=int(body.get("per_store") or 40), camera=camera)
    messages = [{"role": "system", "content": CHAT_PROMPT},
                {"role": "user", "content": f"[Logs: {n}]\n{context or '(no logs)'}\n\n[Question] {q}"}]
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def producer():
        try:
            for piece in orch._chat_stream(BACKEND, messages):
                loop.call_soon_threadsafe(queue.put_nowait, ("delta", piece))
            loop.call_soon_threadsafe(queue.put_nowait, ("end", None))
        except Exception as e:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", f"{type(e).__name__}: {e}"))
    threading.Thread(target=producer, daemon=True).start()

    async def gen():
        t0, parts, first_ms = time.monotonic(), [], None
        while True:
            kind, val = await queue.get()
            if kind == "delta":
                if first_ms is None:
                    first_ms = round((time.monotonic() - t0) * 1000)
                parts.append(val)
                yield "data: " + json.dumps({"delta": val}, ensure_ascii=False) + "\n\n"
            elif kind == "error":
                yield "data: " + json.dumps({"error": _i18n.t("server.api_chat_stream.llm_failed", error=str(val))}, ensure_ascii=False) + "\n\n"
                return
            else:
                break
        answer = "".join(parts).strip()
        ms = round((time.monotonic() - t0) * 1000)
        entry = oplog.log("chat", "qa", question=q, answer=answer, backend=BACKEND[0], context_entries=n,
                          stores=stores, camera=camera, ms=ms, first_token_ms=first_ms, stream=True)
        yield "data: " + json.dumps({"done": True, "backend": BACKEND[0], "context_entries": n, "ms": ms,
                                     "first_token_ms": first_ms, "ts": entry["ts"]}, ensure_ascii=False) + "\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ──────────────────── Automatic edge log sync ────────────────────
_SYNC = {"timer": None, "last": 0.0, "mono": None, "lines": None, "error": None}   # last: wall clock, shown · mono: decides the period

# ── Post-promotion monitoring ────────────────────────────────────────────────────────────────
# Monitoring window: the first 7 days after promotion or 3 live sessions. The conditions are promote.MONITOR.
# **Only put in what can be observed** — filling missing values with 0 would be lying that things are "fine".
MONITOR_STATE = {"last": None, "at": None, "results": deque(maxlen=50), "window_days": 7.0}


def _observed_now() -> dict:
    """Only values **actually observed** on the device now. Without an observation the key is left out (= unknown)."""
    d = MON.get("device") or {}
    age = _since(MON.get("device_mono")) if d else None
    fresh = age is not None and age < 120
    obs = {}
    if fresh and d.get("temp_gpu") is not None:
        obs["tj_c"] = float(d["temp_gpu"])
    fps = [h["fps"] for h in list(MON["fps_hist"])[-15:] if h.get("fps")]      # median of the last 30 seconds
    if fps:
        obs["fps"] = sorted(fps)[len(fps) // 2]
    # oom: there is no observation path — not included. promote.monitor_check leaves it as 'unknown'.
    return obs


def _monitor_promoted(auto: str | None = None) -> dict:
    """Monitors cards promoted to production. The auto-demotion scope is an argument (the policy is not decided yet, so the default is the recommended value)."""
    auto = auto or getattr(CFG, "demote_auto", None) or "mechanical"
    out, acted = [], []
    for row in promo.listing():
        if row["stage"] != "promoted":
            continue
        card = R.load(row["card_id"]) or {}
        p = card.get("promotion") or {}
        # monitoring window — only for a set period after promotion. After that, monitoring stops and that fact is recorded.
        try:
            since = (time.time() - time.mktime(time.strptime(p.get("at") or "", "%Y-%m-%d %H:%M:%S"))) / 86400
        except ValueError:
            since = 0.0
        if since > MONITOR_STATE["window_days"]:
            out.append({"card_id": row["card_id"], "window_over": True, "days_since": round(since, 1),
                        "note": _i18n.source_text(_i18n.Msg("server._monitor_promoted.window_over", days=str(MONITOR_STATE['window_days'])))})
            continue
        obs = _observed_now()
        r = promo.monitor_check(card, obs, auto=auto)
        r = {**r, "card_id": row["card_id"], "observed": obs, "days_since": round(since, 1)}
        out.append(r)
        if r["action"] == "demote":
            why = "; ".join(f"{t['condition']} {t['observed']}≥{t['limit']}" for t in r["auto_demote"])
            try:
                promo.demote(row["card_id"], _i18n.source_text(_i18n.Msg("server._monitor_promoted.auto_demote_reason", why=str(why))), _i18n.source_text(_i18n.Msg("server._monitor_promoted.by_monitor")))
                acted.append({"card_id": row["card_id"], "reason": why})
                oplog.log("llm_cv", "auto_demote", card_id=row["card_id"], reason=why, observed=obs)
            except SystemExit as e:
                r["demote_error"] = str(e)
        elif r["action"] == "alert":
            oplog.log("llm_cv", "promotion_alert", card_id=row["card_id"],
                      tripped=[t["condition"] for t in r["tripped"]], observed=obs)
    MONITOR_STATE.update({"last": out, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    for r in out:
        MONITOR_STATE["results"].append({"at": MONITOR_STATE["at"], **{k: r.get(k) for k in ("card_id", "action", "tripped", "window_over")}})
    if acted:
        _broadcast("state", {"promotion_demoted": acted})
    return {"at": MONITOR_STATE["at"], "auto_mode": auto, "checked": len(out), "demoted": acted, "results": out}


def _monitor_loop():
    """Periodic run of promotion monitoring. Does nothing when no card is promoted."""
    while True:
        time.sleep(max(getattr(CFG, "monitor_s", 300) or 300, 60))
        try:
            if getattr(CFG, "no_edge", False) or not (getattr(CFG, "monitor_s", 300) or 0):
                continue
            _monitor_promoted()
        except Exception as e:                                 # noqa: BLE001
            print(_i18n.t("server._monitor_loop.failed", etype=str(type(e).__name__), error=str(e)))


def _edge_sync_now(reason: str):
    _SYNC["timer"] = None
    try:
        n = oplog.sync_edge(CFG.jetson)
        _SYNC.update({"last": time.time(), "mono": time.monotonic(), "lines": n, "error": None})
        _broadcast("log_sync", {"store": "edge", "lines": n, "reason": reason, "at": time.strftime("%H:%M:%S")})
    except Exception as e:
        _SYNC["error"] = f"{type(e).__name__}: {e}"


def _schedule_edge_sync(delay_s: float, reason: str):
    """Debounce: if a sync is already scheduled, leave it. After a wake, waits for the sLLM sentence (≈13~20 s) before fetching."""
    if _SYNC["timer"] is not None:
        return
    t = threading.Timer(delay_s, _edge_sync_now, args=(reason,))
    t.daemon = True
    _SYNC["timer"] = t
    t.start()


def _edge_sync_loop():
    """Periodic sync while the runner runs (CFG.edge_sync_s, 0 = off)"""
    while True:
        time.sleep(max(CFG.edge_sync_s, 30) if CFG.edge_sync_s else 3600)
        if not CFG.edge_sync_s:
            continue
        with _lock:
            running = bool(STATE["search"] and STATE["search"]["status"] == "running")
        if running and _stale(_SYNC["mono"], CFG.edge_sync_s - 5):
            _edge_sync_now("periodic")


# ──────────────────── Live monitor ────────────────────
@app.post("/monitor/frame")
async def monitor_frame(req: Request):
    """Runner → raw JPEG body + X-Efantas-Stats (JSON) header (legacy: JSON+base64 is accepted too).
    Frames go to MJPEG subscribers immediately; the numbers SSE is limited to 4 Hz."""
    now, mono = time.time(), time.monotonic()              # now: the times kept and shown; mono: the receive rate, the FPS sampling and the 4 Hz limit
    if req.headers.get("content-type", "").startswith("image/jpeg"):
        jpeg = await req.body()
        stats = _finite_json(json.loads(req.headers.get("x-efantas-stats") or "{}"))
    else:
        stats = _finite_json(await req.json())
        if not isinstance(stats, dict):
            return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
        b64 = stats.pop("jpeg_b64", None)
        jpeg = base64.b64decode(b64) if b64 else None
    cam = stats.get("camera") or "cam1"
    with _lock:
        C = MON["cams"].setdefault(cam, {"frame": None, "frame_ts": 0.0, "pipeline": None, "_last_sse": 0.0, "_seq": 0})
        if jpeg:
            C["frame"], C["frame_ts"], C["_frame_mono"] = jpeg, now, mono
            # Frame identity: stored with the frame **at receive time**. Attaching the 'current query' later
            # makes an old JPEG left right after a query switch look like the new query's. run_id·seq are the values the runner sent (legacy runners have none → seq is the server's sequence number).
            C["_seq"] += 1
            legacy = stats.get("run_id") is None
            C["identity"] = {"query_id": stats.get("query_id"), "run_id": stats.get("run_id"), "camera": cam,
                             "seq": int(stats["seq"]) if stats.get("seq") is not None else C["_seq"],
                             "received_at": now, "generation": SEARCH["generation"], "legacy_runner": legacy}
            # receive FPS (exponential moving average) + frame size — for checking image quality / real-time behavior
            dt = mono - C.get("_last_rx", mono)
            if 0 < dt < 5:
                inst = 1.0 / dt
                C["rx_fps"] = inst if C.get("rx_fps") is None else 0.8 * C["rx_fps"] + 0.2 * inst
            C["_last_rx"] = mono
            C["frame_kb"] = round(len(jpeg) / 1024)
        C["pipeline"] = {**stats, "camera": cam, "received_at": now, "rx_fps": round(C.get("rx_fps") or 0, 1),
                         "frame_kb": C.get("frame_kb")}
        C["_rx_mono"] = mono
        MON["frame"], MON["frame_ts"], MON["pipeline"] = C["frame"], C["frame_ts"], C["pipeline"]   # backward compatibility (default = last received)
        MON["frame_mono"] = C.get("_frame_mono")
        MON["identity"] = C.get("identity")
        if mono - MON["_fps_t"] >= 2.0:
            MON["_fps_t"] = mono
            MON["fps_hist"].append({"t": now, "cam": cam, "fps": stats.get("fps")})
        emit = mono - C.get("_last_sse", 0) >= 0.25
        if emit:
            C["_last_sse"] = mono
    _frame_event.set(); _frame_event.clear()
    if emit:
        _broadcast("monitor", {"pipeline": C["pipeline"]})
    return {"ok": True}


RUNTIME_TTL = 15.0       # observations older than this make the execution state unknown

RES_TRACK: dict = {}     # key(run_id | job:<kind>:<started>) → sample aggregate. Built from device agent samples (2 s)
RES_KEYS = ("ram_used_mb", "gpu_pct", "cpu_pct", "temp_gpu", "power_w")


def _res_begin(key: str, note: str | None = None):
    """Starts tracking — the baseline before the first sample is the current device sample (if any). **Does not take the lock**: _run_start calls it inside _lock
    (dict replace/lookup is atomic under the GIL, so a snapshot is enough)."""
    dev = MON.get("device") or {}
    base = {k: dev.get(k) for k in RES_KEYS if dev.get(k) is not None}
    RES_TRACK[key] = {"baseline": base, "n": 0, "sum": {}, "peak": {}, "min": {}, "started": time.monotonic(), "note": note,
                      "device": dev.get("device"), "stats_source": dev.get("stats_source")}


def _res_sample(body: dict):
    """Adds one device sample to every open tracking (a runner run and a deploy job can overlap). The caller holds _lock."""
    for t in RES_TRACK.values():
        t["n"] += 1
        if not t.get("device"):
            t["device"], t["stats_source"] = body.get("device"), body.get("stats_source")
        for k in RES_KEYS:
            v = body.get(k)
            try:
                v = float(v) if v is not None else None
            except (TypeError, ValueError):
                v = None
            if v is None or not math.isfinite(v):              # device-written: text 'NaN' or anything else that is not a number is skipped
                continue
            t["sum"][k] = t["sum"].get(k, 0.0) + float(v)
            t["peak"][k] = max(t["peak"].get(k, float("-inf")), float(v))
            t["min"][k] = min(t["min"].get(k, float("inf")), float(v))


def _res_end(key: str) -> dict | None:
    """Closes tracking and returns a summary. If there are no samples it says so too — nothing is made up. No lock (_run_end may be called inside _lock)."""
    t = RES_TRACK.pop(key, None)
    if not t:
        return None
    n = t["n"]
    out = {"samples": n, "seconds": round(time.monotonic() - t["started"], 1), "source": _i18n.source_text(_i18n.Msg("server._res_end.source", stats=str(t.get('stats_source') or '?'))),
           "device": t.get("device"), "baseline": t["baseline"] or None, "note": t.get("note")}
    if n:
        out["steady"] = {k: round(v / n, 1) for k, v in t["sum"].items()}          # interval mean — not a median
        out["peak"] = {k: round(v, 1) for k, v in t["peak"].items()}
        out["min"] = {k: round(v, 1) for k, v in t["min"].items()}
        if t["baseline"].get("ram_used_mb") is not None and "ram_used_mb" in t["peak"]:
            out["ram_delta_peak_mb"] = round(t["peak"]["ram_used_mb"] - t["baseline"]["ram_used_mb"], 1)
    else:
        out["steady"] = out["peak"] = out["min"] = None
        out["note"] = (out["note"] or "") + _i18n.source_text(_i18n.Msg("server._res_end.no_samples"))
    out["limits"] = _i18n.source_text(_i18n.Msg("server._res_end.limits"))
    return out


@app.post("/monitor/runtime")
async def monitor_runtime(req: Request):
    """The runner's one-time **startup report**: layers actually loaded, order, skip reasons, applied values, execution graph.
    Kept on the current run (MON.runtime) and saved as `runtime` in the run manifest of the same run_id. If run_id differs from the current run,
    it is kept only in the manifest and the current display is not changed (so a late report from an old run does not overwrite the new run)."""
    body = _finite_json(await req.json())
    if not isinstance(body, dict) or not isinstance(body.get("layers"), list):
        return JSONResponse({"error": _i18n.t("server.monitor_runtime.layers_required")}, status_code=400)
    rep = {**body, "observed_at": time.time(), "_observed_mono": time.monotonic(), "received_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    rid = body.get("run_id") if isinstance(body.get("run_id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", body["run_id"]) else None   # a file name under runs/: the same form /monitor/input takes
    stored = {k: v for k, v in rep.items() if k not in ("observed_at", "_observed_mono")}
    # current = **only when** run_id equals the active run the server knows ('no active run' is not a blanket approval —
    # an old report arriving late after a stop must not come back as current). Legacy reports without run_id are not taken as current.
    with _lock:
        active = RUNNER.get("run_id")
        current = bool(rid) and rid == active
        if current:
            MON["runtime"] = rep; MON["runtime_pending"] = None
    disposition = "current"
    if not current:
        m = _run_read(rid) if rid else None
        if m and m.get("status") == "running":
            # the narrow window before the server writes the runner start record (_note_runner_start) — hold it and promote it when the record arrives
            with _lock:
                MON["runtime_pending"] = rep
            disposition = "pending"
        elif m:
            # a late report from a finished run: kept only as history; the end/release facts are not reverted
            for L in stored.get("layers") or []:
                if L.get("load_state") == "loaded":
                    L["load_state"] = "unloaded"
            _run_set(rid, runtime_late={**stored, "note": _i18n.source_text(_i18n.Msg("server.monitor_runtime.late_note"))})
            _broadcast("monitor", {"runtime": _runtime_view()})
            return {"ok": True, "current": False, "saved_to_run": False, "disposition": "late", "layers": len(body["layers"])}
        else:
            disposition = "ignored"                            # unknown run — nowhere to store it either
    ident = {}
    if body.get("code_hash"):
        ident["runner_code_hash"] = body["code_hash"]
    if body.get("inputs"):
        ident["input_version"] = body["inputs"]
        ident["input_range"] = [{"camera": i.get("camera"), "range": i.get("range")} for i in body["inputs"]]
    saved = _run_set_if_running(rid, runtime=stored, **ident) if rid else False
    if saved and ident:
        with _runs_lock:                                       # remove filled items from unknown (the runner now reports its own code and inputs)
            m = _run_read(rid)
            if m:
                m["unknown"] = [u for u in (m.get("unknown") or []) if u not in ident]; _run_write(m)
    _broadcast("monitor", {"runtime": _runtime_view()})
    return {"ok": True, "current": current, "saved_to_run": saved, "disposition": disposition, "layers": len(body["layers"])}


def _runtime_view() -> dict | None:
    """Layer state of the current run = execution_state computed from the startup report (load_state) + recent monitor stats (layer_stats).
    running=called within the observation TTL · idle=loaded but not called within it (e.g. a when=matched re-verifier not called because nothing matched) ·
    skipped/failed=as in the startup report · unknown=no fresh stats. If there is no observation, it says so."""
    with _lock:
        rep = MON.get("runtime")
        if not rep:
            return None
        now = time.time()
        fresh = False; agg: dict = {}
        for C in MON["cams"].values():
            pl = C.get("pipeline") or {}
            # use only recent stats of the same run (matching run_id) as evidence — leftover camera stats from old runs and stats without an identifier are excluded
            pl_age = _since(C.get("_rx_mono"))
            if (pl.get("run_id") and pl.get("run_id") == rep.get("run_id")
                    and pl_age is not None and pl_age <= RUNTIME_TTL and isinstance(pl.get("layer_stats"), dict)):
                fresh = True
                for n, st in pl["layer_stats"].items():
                    a = agg.setdefault(n, {"calls": 0, "calls_window": 0, "ms_last": None, "ms_avg_window": None, "last_called_at": None})
                    a["calls"] += int(st.get("calls") or 0); a["calls_window"] += int(st.get("calls_window") or 0)
                    a["ms_last"] = st.get("ms_last"); a["ms_avg_window"] = st.get("ms_avg_window")
                    lc = st.get("last_called_at")
                    if lc and (a["last_called_at"] is None or lc > a["last_called_at"]):
                        a["last_called_at"] = lc
        layers = []
        for L in rep.get("layers") or []:
            ls = L.get("load_state")
            a = agg.get(L.get("name"))
            if ls in ("skipped", "failed", "unloaded"):
                ex = ls
            elif L.get("instrumented") is False:
                ex = "uninstrumented"                          # layers without call instrumentation (aux, relation) — not presumed idle
            elif not fresh:
                ex = "unknown"
            elif a and a.get("last_called_at") and now - a["last_called_at"] <= RUNTIME_TTL:
                ex = "running"
            else:
                ex = "idle"
            layers.append({**L, "execution_state": ex, "stats": a})
        seen = _since(rep.get("_observed_mono"))
        return {**{k: v for k, v in rep.items() if k not in ("layers", "_observed_mono")}, "layers": layers, "stats_fresh": fresh,
                "observed_age_s": round(seen, 1) if seen is not None else None, "ttl_s": RUNTIME_TTL}


INPUT_STATE: dict = {}   # (run_id, camera) → last input state report


@app.post("/monitor/input")
async def monitor_input(req: Request):
    """The runner's input state report: {run_id, camera, source, kind, state: reconnecting|reconnected|lost, reason, at}.
    For the current run it is kept in MON.runtime.inputs_state and in the run manifest's input_events. If the runner ends after lost, the end reason becomes 'input lost'."""
    body = _finite_json(await req.json())
    if not isinstance(body, dict) or not isinstance(body.get("camera"), str) or not body.get("camera") \
            or body.get("state") not in ("reconnecting", "reconnected", "lost", "receiving"):
        return JSONResponse({"error": _i18n.t("server.monitor_input.bad_body")}, status_code=400)
    rid = body.get("run_id") if isinstance(body.get("run_id"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", body["run_id"]) else None
    ev = {k: body.get(k) for k in ("camera", "source", "kind", "state", "reason", "at")}
    ev["received_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with _lock:
        for k in [k for k, v in INPUT_STATE.items() if time.monotonic() - v.get("ts", 0) > 3600]:   # prune old entries (so they do not pile up run after run)
            INPUT_STATE.pop(k, None)
        INPUT_STATE[(rid, body["camera"])] = {**ev, "ts": time.monotonic()}
        if MON.get("runtime") and MON["runtime"].get("run_id") == rid:
            MON["runtime"].setdefault("inputs_state", {})[body["camera"]] = ev
    with _runs_lock:
        m = _run_read(rid) if rid else None
        if m and m.get("status") == "running":
            evs = m.setdefault("input_events", []); evs.append(ev)
            if len(evs) > 200:                                 # so the manifest does not grow without bound even with long repeated reconnects
                del evs[:-200]
            _run_write(m)
    oplog.log("llm_cv", "input_state", run_id=rid, camera=ev["camera"], input_kind=ev.get("kind"), state=ev["state"], reason=ev.get("reason"))
    _broadcast("monitor", {"runtime": _runtime_view()})
    return {"ok": True, "current": bool(MON.get("runtime") and MON["runtime"].get("run_id") == rid)}


def _recent_input_loss(run_id: str | None, within_s: float = 180.0) -> dict | None:   # so the loss reason survives even if the runner's shutdown (join, wake wait) takes long
    for (rid, cam), st in list(INPUT_STATE.items()):
        if rid == run_id and st.get("state") == "lost" and time.monotonic() - st["ts"] <= within_s:
            return st
    return None


@app.post("/monitor/device")
async def monitor_device(req: Request):
    body = _finite_json(await req.json())
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    ended = back = False; gen_end = rid_end = None
    with _lock:
        MON["device"], MON["device_mono"] = {**body, "received_at": time.time()}, time.monotonic()
        MON["history"].append({k: body.get(k) for k in
                               ("ts", "gpu_pct", "cpu_pct", "ram_used_mb", "power_w", "temp_gpu", "temp_cpu")})
        _res_sample(body)                                      # run/job resource tracking
        # so the search does not stay "running" when the runner ended on its own (file EOS, error) — judged from 20 s after the deploy
        s_ = STATE["search"]
        if s_ and s_.get("status") == "running" and body.get("runner") is None:
            grace = s_.get("_grace_mono")
            if _stale(s_.get("_deployed_mono"), 20) and (grace is None or time.monotonic() > grace) and not s_.get("gone_check"):
                ended = True; gen_end = s_.get("generation"); rid_end = RUNNER.get("run_id")   # generation and run taken inside the lock — applies only to that search
                s_["gone_check"] = True                        # do not repeat until the judging thread finishes
        elif s_ and s_.get("status") == "running" and body.get("runner") is not None and s_.get("grace_until"):
            s_["grace_until"] = 0; s_["gone_check"] = False    # the runner is back (supervisor restart)
            s_["_grace_mono"] = None
            if s_.get("message_code") in ("runner_crashed_recovering", "runner_restart_pending"):   # only the waiting sentence gives way — a step's own outcome meanwhile (a calibration restart) stays
                _search_msg(s_, _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")
                back = True
    if ended:
        threading.Thread(target=_on_runner_gone, args=(gen_end, rid_end), daemon=True).start()
    if back:                                                   # the sentence and message_code changed — tell stream watchers too (previously the 'reviving' sentence stayed until the next state change)
        _broadcast("state", {"search": _search_public()})
    _broadcast("device", {"device": MON["device"]})
    return {"ok": True}


@app.get("/api/monitor")
async def api_monitor():
    with _lock:
        cams = {cid: {"pipeline": C["pipeline"], "frame_age": _since(C.get("_frame_mono")) if C["frame"] else None,
                      "identity": C.get("identity")}                                # frame identity — same values as the frame.jpg headers
                for cid, C in MON["cams"].items()}
        out = {"pipeline": MON["pipeline"], "device": MON["device"], "history": list(MON["history"]), "fps_history": list(MON["fps_hist"]),
               "frame_age": _since(MON.get("frame_mono")) if MON["frame"] else None, "frame_identity": MON.get("identity"),
               "cams": cams, "search": _search_public(), "edge": CFG.jetson}
    out["runtime"] = _runtime_view()                       # per-layer load/execution state — None without a startup report
    return out


def _cam_store(cam: str | None):
    """If cam is **given explicitly** but not in the received list, None — the global last frame is not substituted (
    when a channel vanished between the lookup and the frame request, another camera's video looked like that channel's). Omitting cam gives the last received, as before."""
    if cam:
        return MON["cams"].get(cam)
    return MON


FRAME_ID_HEADERS = (("query_id", "X-Efantas-Query-Id"), ("run_id", "X-Efantas-Run-Id"), ("camera", "X-Efantas-Camera"),
                    ("seq", "X-Efantas-Seq"), ("received_at", "X-Efantas-Received-At"), ("generation", "X-Efantas-Generation"))


def _frame_headers(ident: dict | None) -> dict:
    """Identity headers attached to frame responses. Items without a value **omit the header** rather than send an empty string — legacy runners are flagged with X-Efantas-Legacy-Runner."""
    h = {"Cache-Control": "no-store"}
    for k, name in FRAME_ID_HEADERS:
        v = (ident or {}).get(k)
        if v is not None:
            h[name] = str(v)
    if ident is None or ident.get("legacy_runner"):
        h["X-Efantas-Legacy-Runner"] = "1"
    return h


def _unregistered(cam: str):
    with _lock:
        cams = sorted(MON["cams"])
    return JSONResponse({"error": "unregistered camera", "camera": cam, "cams": cams,
                         "note": _i18n.t("server._unregistered.note")}, status_code=404)


@app.get("/api/monitor/frame.jpg")
async def monitor_jpg(cam: str | None = None):
    S_ = _cam_store(cam)
    if S_ is None:
        return _unregistered(cam)
    with _lock:
        f, ident = S_["frame"], dict(S_.get("identity") or {}) or None
    return Response(f, media_type="image/jpeg", headers=_frame_headers(ident)) if f \
        else JSONResponse({"error": "no frame", "camera": cam}, status_code=404)


@app.get("/api/monitor/stream.mjpg")
async def monitor_mjpg(cam: str | None = None):
    """MJPEG (multipart/x-mixed-replace) — sends only when a new frame arrives. Select the channel with ?cam=ID (default: last received).
    Each part carries the same identity headers as frame.jpg (X-Efantas-*) — so even inside the stream you can tell which run a frame belongs to."""
    if _cam_store(cam) is None:
        return _unregistered(cam)
    async def gen():
        last = 0.0
        while True:
            S_ = _cam_store(cam)
            if S_ is None:                                     # if the channel vanishes mid-stream, end instead of switching to another camera
                return
            with _lock:
                f, ts, ident = S_["frame"], S_["frame_ts"], dict(S_.get("identity") or {}) or None
            if f is not None and ts != last:
                last = ts
                extra = "".join(f"{k}: {v}\r\n" for k, v in _frame_headers(ident).items() if k != "Cache-Control")
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(f)).encode()
                       + b"\r\n" + extra.encode() + b"\r\n" + f + b"\r\n")
            try:
                await asyncio.wait_for(_frame_event.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                pass
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@app.get("/api/state")
async def get_state():
    with _lock:
        return {"search": _search_public(), "search_generation": SEARCH["generation"], "events": [_public_event(e) for e in STATE["events"]],
                "backend": BACKEND[0] + (f" ({BACKEND[3]})" if BACKEND[3] else ""),
                "edge": CFG.jetson, "source": CFG.source, "wake_url": CFG.wake_url,
                "max_persons": CFG.max_persons, "conf_a": CFG.conf_a, "min_person_h": CFG.min_person_h, "max_fps": CFG.max_fps, "idle_fps": CFG.idle_fps,
                "edge_sync": {"interval_s": CFG.edge_sync_s, "last": _SYNC["last"], "lines": _SYNC["lines"], "error": _SYNC["error"]}}


VERDICTS = ("true_positive", "false_positive", "unsure")
FEEDBACK_DIR = EVENT_DIR.parent / "feedback"   # jsonl per session. unlinked.jsonl when there is no collection session (under EFANTAS_HOME in sample mode)


@app.post("/api/events/{event_id}/feedback")
async def api_event_feedback(event_id: int, req: Request):
    """Was this report right — the user's judgment (data flywheel).

    **Feedback is not a label.** It is not used on the same footing as reviewed ground truth. What it does is
    ① accumulate under which conditions it is wrong ② set review priorities ③ add evidence on which attribute group is weak.
    Reports made while collection was on keep their session and track, leading later to review of that segment."""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    v = (b.get("verdict") or "").strip()
    if v not in VERDICTS:
        return JSONResponse({"error": _i18n.t("server.api_event_feedback.bad_verdict", verdicts=str(list(VERDICTS)))}, status_code=400)
    with _lock:
        ev = next((e for e in STATE["events"] if e.get("id") == event_id), None)
    if ev is None:
        return JSONResponse({"error": _i18n.t("server.api_event_feedback.no_event", event_id=str(event_id))}, status_code=404)
    groups = b.get("groups") or {}                     # {group: actual value the user saw} — optional
    if not isinstance(groups, dict) or any(not isinstance(x, str) for x in groups.values()):
        return JSONResponse({"error": _i18n.t("server.api_event_feedback.bad_groups")}, status_code=400)
    org = ev.get("origin") or {}
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "event_id": event_id, "verdict": v,
           "reason": (b.get("reason") or "").strip() or None, "groups": groups,
           "by": (b.get("by") or _i18n.source_text(_i18n.Msg("server.api_event_feedback.by_user"))).strip(),
           "query_id": ev.get("query_id"), "camera": ev.get("camera"),
           "attributes": ev.get("attributes"), "score": ev.get("score"),
           "relation": (ev.get("relation") or {}).get("type") if isinstance(ev.get("relation"), dict) else ev.get("relation"),
           "origin": {"session": org.get("session"), "tracks": org.get("tracks"),
                      "processed_seq": org.get("processed_seq"), "pts": org.get("pts")},
           "thumb_url": ev.get("thumb_url"), "snapshot": ev.get("snapshot"),
           "domain": (STATE["search"] or {}).get("domain")}
    sess = org.get("session")
    fname = sess if isinstance(sess, str) and re.fullmatch(_SESSION_FORM, sess) and ".." not in sess else "unlinked"   # device-written: a plain name only
    if fname == "unlinked":
        sess = None                                            # a refused session is not linked: the record, the log and the reply say so
        rec["origin"]["session"] = None
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    with open(FEEDBACK_DIR / f"{fname}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    oplog.log("llm_cv", "event_feedback", event_id=event_id, verdict=v, query_id=ev.get("query_id"),
              session=sess, tracks=org.get("tracks"), groups=groups)
    with _lock:
        ev["feedback"] = {"verdict": v, "at": rec["at"], "by": rec["by"], "reason": rec["reason"], "groups": groups}
    _broadcast("event", {"event": _public_event(ev)})
    return {"ok": True, "event_id": event_id, "verdict": v,
            "linked_to_session": bool(sess),
            "note": (_i18n.t("server.api_event_feedback.linked_note") % (sess, org.get("tracks")))
                    if sess else _i18n.t("server.api_event_feedback.unlinked_note"),
            "meaning": _i18n.t("server.api_event_feedback.meaning")}


@app.get("/api/events/feedback")
async def api_feedback_summary(query_id: str | None = None):
    """Summary of accumulated feedback — what was marked wrong and how often. An aggregate of **user marks**, not ground truth."""
    rows = []
    if FEEDBACK_DIR.exists():
        for f in sorted(FEEDBACK_DIR.glob("*.jsonl")):
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if query_id and r.get("query_id") != query_id:
                    continue
                rows.append(r)
    from collections import Counter
    by_v = Counter(r["verdict"] for r in rows)
    # which groups were pointed out in reports marked as false positives — evidence to read alongside the capability check's weak_group
    grp = Counter(g for r in rows if r["verdict"] == "false_positive" for g in (r.get("groups") or {}))
    linked = sum(1 for r in rows if (r.get("origin") or {}).get("session"))
    return {"total": len(rows), "by_verdict": dict(by_v), "linked_to_session": linked,
            "unlinked": len(rows) - linked,
            "corrected_groups": dict(grp),
            "sessions": sorted({(r.get("origin") or {}).get("session") for r in rows if (r.get("origin") or {}).get("session")}),
            "recent": rows[-20:][::-1],
            "meaning": _i18n.t("server.api_feedback_summary.meaning")}


@app.get("/api/promotion")
async def api_promotion():
    """Promotion stage status. candidate → canary (trial deployment) → promoted (promoted to production); demoted when rolled back.
    **Promotion is done by a person** — this query only shows the state."""
    return {"stages": list(promo.STAGES), "cards": promo.listing(),
            "monitor_conditions": promo.MONITOR,
            "monitor": {"at": MONITOR_STATE["at"], "last": MONITOR_STATE["last"],
                        "window_days": MONITOR_STATE["window_days"],
                        "auto_mode": getattr(CFG, "demote_auto", "mechanical"),
                        "period_s": getattr(CFG, "monitor_s", 300),
                        "recent": list(MONITOR_STATE["results"])[-10:][::-1],
                        "observable": sorted(_observed_now()),
                        "note": _i18n.t("server.api_promotion.monitor_note")},
            "note": _i18n.t("server.api_promotion.note")}


@app.post("/api/promotion/check")
async def api_promotion_check(req: Request):
    """Runs promotion monitoring once now (same path as the periodic run). `auto` sets the auto-demotion scope."""
    b = await req.json() if req.headers.get("content-type", "").startswith("application/json") else {}
    auto = b.get("auto") or getattr(CFG, "demote_auto", "mechanical")
    if auto not in ("mechanical", "all", "none"):
        return JSONResponse({"error": _i18n.t("server.api_promotion_check.bad_auto")}, status_code=400)
    return await asyncio.to_thread(_monitor_promoted, auto)


@app.get("/api/promotion/{card_id:path}")
async def api_promotion_card(card_id: str):
    """Read for the approval review: per card `revision`·`profile` (declared)·`gate_g1`·`gate_g2.conditions[*].evidence` (measured)·
    `condition_gap`·candidate source. Gives **only what the server recorded** — null when there is no record, and the app does not fill it in.
    An approval POST must send this `revision` as `expected_revision` so that it lands only on the reviewed card.
    `approval_contract="promotion-atomic-v1"` marks that the save function redoes that comparison inside the card lock."""
    card = R.load(card_id)
    if not card:
        return JSONResponse({"error": _i18n.t("server.api_promotion_card.no_card", card_id=str(card_id))}, status_code=404)
    return promo.review_view(card)


@app.post("/api/promotion/{card_id:path}")
async def api_promote(card_id: str, req: Request):
    """Raises (`to`) or lowers (`demote`) the stage. Refused without evidence and an approver.
    Same command contract as rollback: `command_id` (prevents duplicate execution) · `expected_revision` (the reviewed card is unchanged; the revision from `GET`).
    `profile` stays on the card as a declaration of supported scope — it is not a measurement.
    The revision comparison is done once here (fast refusal) and **once more by the save function, rereading inside the card lock** —
    so if the card changes between review and save, the approval does not land on an unreviewed candidate (`approval_contract`)."""
    if CFG.no_edge:
        return JSONResponse({"error": _i18n.t("server.api_promote.sample_mode")}, status_code=501)
    b = await req.json(); b["card_id"] = card_id
    cmd_id, early = _cmd_begin("promote", b)
    if early is not None:
        return early
    try:
        card0 = R.load(card_id)
        if not card0:
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_promote.no_card", card_id=str(card_id)), 404, retryable=False)
        now_rev = promo.card_revision(card0)
        if b.get("expected_revision") and b["expected_revision"] != now_rev:
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_promote.card_changed", seen=str(b['expected_revision']), now=str(now_rev)),
                               409, recheck=True)
        try:
            if b.get("demote"):
                card = await asyncio.to_thread(promo.demote, card_id, (b.get("reason") or "").strip(),
                                               (b.get("by") or "").strip() or _i18n.source_text(_i18n.Msg("server.api_promote.by_monitor")), expected_revision=b.get("expected_revision"))
            else:
                card = await asyncio.to_thread(promo.promote, card_id, b.get("to") or "", (b.get("by") or "").strip(),
                                               b.get("gate_g1"), b.get("gate_g2"), b.get("baseline"), (b.get("note") or ""),
                                               profile=b.get("profile"), expected_revision=b.get("expected_revision"))
        except promo.StaleCard as e:                           # revision differed on the reread inside the lock — not saved; query again
            return _cmd_reject(cmd_id, str(e), 409, recheck=True)
        except SystemExit as e:                                # gate/evidence lacking — the request must be fixed
            return _cmd_reject(cmd_id, str(e), 409, retryable=False)
        except Exception as e:                                 # noqa: BLE001
            return _cmd_failed(cmd_id, e, _i18n.t("server.api_promote.what_record"))
        p = card["promotion"]
        oplog.log("llm_cv", "promotion", card_id=card_id, stage=p["stage"], by=p["by"], command_id=cmd_id,
                  reason=p.get("demoted_reason"), accepted_limits=p.get("accepted_limits"))
        result = {"ok": True, "card_id": card_id, "stage": p["stage"], "by": p["by"], "at": p["at"],
                  "command_id": cmd_id, "command_tracked": bool(cmd_id), "revision_checked": bool(b.get("expected_revision")),
                  "saved_revision": promo.card_revision(card), "accepted_limits": p.get("accepted_limits") or [],
                  "note": _i18n.source_text(_i18n.Msg("server.api_promote.saved_note"))}
        _cmd_finish(cmd_id, "done", True, result=result)
        return result
    finally:
        _cmd_close_stray(cmd_id)


# ── New model card registration ─────────────────────────────────────────────────────────────────────────────────
# Two steps. `prepare` returns what was read from the source (HF) and the user's declarations **separately** and does not change the registry.
# `registration` saves with `command_id` + `prepare_token` — refused (recheck) if the source, existing cards or declarations changed after prepare.
# Registration = **a card inventory record**. It is separate from adapters, export, deploy, promotion and performance verification; `compat` comes along only as an advisory result.
REGISTRATION_SOURCES = ("hf", "local_artifact")   # local_artifact = an artifact completed via POST /api/models/artifacts/upload → complete. ngc comes later
DECLARED_KEYS = ("family", "task", "adapter", "license", "parent_card", "known_limits", "note", "classes", "io_contract")   # classes and io_contract mean something only for local_artifact
LOCAL_FAMILIES = {"rtdetr": "object-detection", "clip": "zero-shot-image-classification", "owlvit": "zero-shot-object-detection"}   # families accepted as ONNX artifacts (those with an execution adapter)
LOCAL_PREPROCESS = {"rtdetr": "rtdetr_hf", "clip": "clip", "owlvit": "owlvit"}


class RegistrationUnavailable(Exception):
    """The source cannot be queried on this server/mode (sample mode, unsupported source)."""


def _resolve_source(source: str, name: str, source_ref: str | None, body: dict | None = None) -> dict:
    """The card draft read from the source — the part that does not trust client input. Sample mode makes no external lookups (fixtures replace this function).
    local_artifact reads this PC's artifact header rather than doing an external lookup, so it works in sample mode too."""
    if source == "local_artifact":
        return _resolve_local_artifact(body or {})
    if CFG.no_edge:
        raise RegistrationUnavailable(_i18n.source_text(_i18n.Msg("server._resolve_source.sample_mode")))
    if source == "hf":
        return R.hf_card(name)                                 # source_ref (revision) is not used for the lookup yet, only kept in provenance
    raise RegistrationUnavailable(_i18n.source_text(_i18n.Msg("server._resolve_source.unsupported", source=str(source), supported=", ".join(REGISTRATION_SOURCES))))


def _roles_for_family(fam: str | None) -> list:
    if fam == "gguf":
        return ["edge_llm"]
    ad = R.runtime_adapters().get(fam or "") or {}
    roles = list(ad.get("roles") or ([ad["role"]] if ad.get("role") else []))
    slots = [k for k, L in fd.LAYERS.items() if fam in (CHAIN_RULES.get(k, {}).get("families") or L["families"])]
    return sorted(set(roles) | set(slots))


def _resolve_local_artifact(b: dict) -> dict:
    """Artifact (ONNX/GGUF) header + companion files + declarations → 'values the source decides'. Files are not executed.
    The family is decided by the **declaration** unless the artifact tells it (only via architectures when an HF config.json comes along) — origin stays declared."""
    aid = str(b.get("artifact_id") or "").strip()
    if not aid:
        raise ValueError(_i18n.source_text(_i18n.Msg("server._resolve_local_artifact.artifact_id_required")))
    m = ART.load(aid)
    if not m:
        raise ValueError(_i18n.source_text(_i18n.Msg("server._resolve_local_artifact.no_artifact", artifact_id=str(aid))))
    if m.get("state") != "complete":
        raise ValueError(_i18n.source_text(_i18n.Msg("server._resolve_local_artifact.not_complete", state=str(m.get('state')))))
    d_in = b.get("declared") if isinstance(b.get("declared"), dict) else {}
    insp = m.get("inspect") or {}; comp = insp.get("companions") or {}
    files = [{k: f.get(k) for k in ("name", "size", "sha256", "kind")} for f in m.get("files") or []]
    prim = next((f for f in m["files"] if f["name"] == m["primary"]), {})
    sha = prim.get("sha256")
    ppath = str(ART.primary_path(m))
    if m.get("kind") == "gguf":
        parts = insp.get("parts") or [m["primary"]]
        size = insp.get("size_mb")
        io = {"format": "gguf", "file": m["primary"], "files": [{"name": m["primary"], "size_mb": size, "parts": parts}],
              "runtime": "llama-server", "api": "openai-chat-completions", "port": 8080,
              "architecture": insp.get("architecture"), "context_length": insp.get("context_length")}
        return {"family": "gguf", "task": "text-generation", "license": None, "adapter": None, "classes": None, "io_contract": io,
                "metrics": {"weights_mb": size}, "export_supported": False, "known_issue": None,
                "provenance": {"artifact_id": aid, "sha256": sha, "files": files, "kind": "gguf", "inspect": {k: insp.get(k) for k in ("format", "version", "tensors", "architecture", "name", "file_type", "context_length", "block_count", "parts")}},
                "artifacts": {"gguf": ppath, "sha256": sha, "artifact_id": aid, "parts": parts},
                "local": {"roles": ["edge_llm"], "required_files": parts, "resources": m.get("resources"),
                          "dependencies": {"runtime": _i18n.t("server._resolve_local_artifact.runtime_device"), "gpu": _i18n.t("server._resolve_local_artifact.gpu_optional"), "verified": False,
                                           "note": _i18n.t("server._resolve_local_artifact.gguf_unchecked")},
                          "family_known": True}}
    i0 = (insp.get("inputs") or [{}])[0]
    shape = i0.get("shape") or []
    hw = None
    if len(shape) == 4 and all(isinstance(x, int) for x in shape):
        hw = [shape[1], shape[2]] if (i0.get("dtype") == "UINT8" and shape[-1] == 3) else [shape[2], shape[3]]
    arch = (comp.get("hf_config") or {}).get("architectures") or None
    fam_src = R.FAMILY_BY_ARCH.get(arch[0]) if arch else None    # the family a companion config.json tells — a source value if present
    fam = fam_src or ((d_in.get("family") or "").strip() or None)
    io_decl = d_in.get("io_contract") if isinstance(d_in.get("io_contract"), dict) else {}
    if io_decl.get("input_hw") is not None:
        v = io_decl["input_hw"]
        if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= 8192 for x in v)):
            raise ValueError(_i18n.source_text(_i18n.Msg("server._resolve_local_artifact.bad_input_hw", value=f"{v!r}")))
    if io_decl.get("preprocess") is not None and io_decl["preprocess"] not in ("rtdetr_hf", "rtdetr_hf_u8", "rtdetr_tao", "clip", "clip_u8", "owlvit"):
        raise ValueError(_i18n.source_text(_i18n.Msg("server._resolve_local_artifact.bad_preprocess", value=f"{io_decl['preprocess']!r}")))
    io = {"input_hw": (list(io_decl["input_hw"]) if io_decl.get("input_hw") is not None else hw),
          "preprocess": io_decl.get("preprocess") or LOCAL_PREPROCESS.get(fam or ""),
          "normalize": bool(io_decl.get("normalize", fam == "rtdetr")),
          "input": f"{i0.get('name')} {i0.get('dtype')} {shape}",
          "output": ", ".join(f"{o.get('name')}{o.get('shape')}" for o in (insp.get("outputs") or []))}
    if hw and fam in ("clip", "owlvit"):
        io["image_size"] = hw[0]
    classes = d_in.get("classes") if isinstance(d_in.get("classes"), list) and all(isinstance(x, str) for x in d_in["classes"]) else comp.get("classes")
    task = (d_in.get("task") or "").strip() or LOCAL_FAMILIES.get(fam or "")
    return {"family": fam_src, "task": task if fam_src else None, "license": None, "adapter": None, "classes": classes, "io_contract": io,
            "metrics": {"params_m": insp.get("params_m"), "weights_mb": insp.get("size_mb")}, "export_supported": False,
            "known_issue": R.known_issue_for(arch) if arch else None,
            "provenance": {"artifact_id": aid, "sha256": sha, "files": files, "kind": "onnx", "architectures": arch,
                           "inspect": {k: insp.get(k) for k in ("format", "ir_version", "opset", "producer", "inputs", "outputs", "custom_op_domains", "external_data", "nodes")}},
            "artifacts": {"onnx": ppath, "sha256": sha, "artifact_id": aid},
            "local": {"roles": _roles_for_family(fam), "required_files": [m["primary"]], "resources": m.get("resources"),
                      "dependencies": {"engine": _i18n.t("server._resolve_local_artifact.engine_on_device"), "gpu": _i18n.t("server._resolve_local_artifact.gpu_required"), "custom_ops": insp.get("custom_op_domains") or [],
                                       "verified": False, "note": _i18n.t("server._resolve_local_artifact.onnx_unchecked")},
                      "family_known": fam in LOCAL_FAMILIES, "family_options": sorted(LOCAL_FAMILIES), "effective_task": task,
                      "inferred": {"input_hw": hw, "classes_from": ("declared" if isinstance(d_in.get("classes"), list) else ("companion" if comp.get("classes") else None))}}}


TOKEN_EXCLUDE_PROVENANCE = ("fetched_at",)     # metadata that changes on every lookup — unrelated to the registration's meaning, so excluded from the token basis


def _token_candidate(card: dict) -> dict:
    """The card that forms the prepare token's basis — only the creation time (registered_at) and the source lookup time (provenance.fetched_at) are removed.
    Real source changes (last_modified·architectures·onnx_sha256 etc.), grade, adapter and limits stay in the basis."""
    c = {k: v for k, v in card.items() if k != "registered_at"}
    if isinstance(c.get("provenance"), dict):
        c["provenance"] = {k: v for k, v in c["provenance"].items() if k not in TOKEN_EXCLUDE_PROVENANCE}
    return c


def _registration_prepare(b: dict) -> dict:
    """Prepare response. ValueError = input error (400), RegistrationUnavailable = not possible on this server (501)."""
    import hashlib
    from model_test import check_card
    source = str(b.get("source") or "").strip(); name = str(b.get("name") or "").strip()
    if source not in REGISTRATION_SOURCES:
        raise ValueError(_i18n.source_text(_i18n.Msg("server._registration_prepare.bad_source", sources=", ".join(REGISTRATION_SOURCES), value=f"{source!r}")))
    if source == "local_artifact" and not name:                # without a name, the artifact name (without extension)
        _m = ART.load((b.get("artifact_id") or "").strip()) or {}
        name = Path(_m.get("name") or "").stem
    if source == "local_artifact":
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    if not name:
        raise ValueError(_i18n.source_text(_i18n.Msg("server._registration_prepare.name_empty")))
    d_in = b.get("declared") or {}
    if not isinstance(d_in, dict):
        raise ValueError(_i18n.source_text(_i18n.Msg("server._registration_prepare.declared_not_object")))
    declared = {k: d_in.get(k) for k in DECLARED_KEYS}
    if declared["known_limits"] is not None and not isinstance(declared["known_limits"], list):
        raise ValueError(_i18n.source_text(_i18n.Msg("server._registration_prepare.known_limits_not_list")))
    src = _resolve_source(source, name, b.get("source_ref"), b)  # what the source decides
    resolved = {k: src.get(k) for k in ("family", "task", "license", "adapter", "classes", "io_contract", "metrics", "export_supported", "known_issue")}
    resolved["provenance"] = src.get("provenance") or {}
    # effective values: a source value wins when present (card policy). Fill from the declaration only when absent — record where it came from in `origin`
    eff, origin = {}, {}
    for k in ("family", "task", "license", "adapter"):
        sv, dv = src.get(k), declared.get(k)
        if sv not in (None, "", []):
            eff[k], origin[k] = sv, "source"
        elif dv not in (None, "", []):
            eff[k], origin[k] = dv, "declared"
        else:
            eff[k], origin[k] = None, None
    conflicts = [{"field": k, "declared": declared[k], "resolved": src.get(k)}
                 for k in ("family", "task", "license") if declared.get(k) and src.get(k) and declared[k] != src[k]]
    limits = list(src.get("known_limits") or []) + [x.strip() for x in (declared["known_limits"] or []) if isinstance(x, str) and x.strip()]
    card = R.new_card(source=source, name=name, hf_id=src.get("hf_id"), license=eff["license"], family=eff["family"], task=eff["task"],
                      classes=src.get("classes"), io_contract=src.get("io_contract"), metrics=src.get("metrics"),
                      provenance={**resolved["provenance"], "source_ref": b.get("source_ref"), "declared": declared, "origin": origin},
                      note=declared.get("note") or "", parent_card=declared.get("parent_card") or None,
                      known_limits=limits, adapter=eff["adapter"])
    if src.get("artifacts"):                                   # local artifact: file references the deploy path reads (fetch_deploy's artifacts.onnx/gguf)
        card["artifacts"] = dict(src["artifacts"])
    existing = R.load(card["card_id"])
    dup_sha = (src.get("artifacts") or {}).get("sha256")
    duplicate_card = next((c["card_id"] for c in R.list_cards() if dup_sha and (c.get("artifacts") or {}).get("sha256") == dup_sha
                           and c["card_id"] != card["card_id"]), None) if dup_sha else None
    missing = []
    if source == "local_artifact" and eff["family"] not in LOCAL_FAMILIES and eff["family"] != "gguf":
        missing.append({"field": "family", "why": _i18n.source_text(_i18n.Msg("server._registration_prepare.family_required", options=str(sorted(LOCAL_FAMILIES)), value=f"{eff['family']!r}"))})
    if not eff["license"]:
        missing.append({"field": "license", "why": _i18n.source_text(_i18n.Msg("server._registration_prepare.no_license"))})
    if not eff["family"]:
        missing.append({"field": "family", "why": _i18n.source_text(_i18n.Msg("server._registration_prepare.no_family"))})
    if card.get("adapter") is None:
        missing.append({"field": "adapter", "why": _i18n.source_text(_i18n.Msg("server._registration_prepare.no_adapter", family=f"{eff['family']!r}"))})
    if (eff["task"] == "object-detection") and not card.get("classes"):
        missing.append({"field": "classes", "why": _i18n.source_text(_i18n.Msg("server._registration_prepare.no_classes"))})
    if declared.get("parent_card") and not R.load(declared["parent_card"]):
        missing.append({"field": "parent_card", "why": _i18n.source_text(_i18n.Msg("server._registration_prepare.no_parent", card=str(declared['parent_card'])))})
    compat = check_card(card)                                  # advisory result — separate from registration success
    parent = R.load(declared["parent_card"]) if declared.get("parent_card") else None
    basis = {"candidate": _token_candidate(card),                # the whole card to save (except creation/lookup times) — including grade, adapter and limits
             "source_ref": b.get("source_ref"),
             "parent": {"card_id": parent.get("card_id"), "license_tier": parent.get("license_tier"), "revision": promo.card_revision(parent)} if parent else declared.get("parent_card"),
             "existing": promo.card_revision(existing) if existing else None, "duplicate_card": duplicate_card}
    token = hashlib.sha256(json.dumps(basis, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
    return {"ok": True, "card_id": card["card_id"], "exists": bool(existing),
            "existing": ({"card_id": existing["card_id"], "license_tier": existing.get("license_tier"), "registered_at": existing.get("registered_at"),
                          "revision": promo.card_revision(existing)} if existing else None),
            "declared": declared, "resolved": resolved,
            "effective": {**eff, "origin": origin, "parent_card": card.get("parent_card"), "known_limits": card.get("known_limits"),
                          "license_tier": card["license_tier"], "export_supported": card["export_supported"]},
            "conflicts": conflicts, "missing": missing, "compat": compat, "candidate": card, "prepare_token": token,
            **({"local": src.get("local"), "duplicate_card": duplicate_card,
                "artifact": {"artifact_id": (src.get("artifacts") or {}).get("artifact_id"), "sha256": dup_sha, "files": (src.get("provenance") or {}).get("files")}} if source == "local_artifact" else {}),
            "note": _i18n.t("server._registration_prepare.note")}


# ── Local model artifact transfer and checks ─────────────────────────────────
# The app sends files to the server (PC) for storage. Returns artifact_id, hash, size and state instead of a path; only completed artifacts can be registered and deployed.
# Received files are not executed — header checks only. Transfer to the device is done by the registered card's deploy (existing path).
ART_LOCK = threading.Lock()
REG_SAVE_LOCK = threading.Lock()   # the duplicate (SHA) recheck right before saving a card is serialized globally


def _artifact_refs(m: dict) -> list:
    aid = m.get("artifact_id")
    return [c["card_id"] for c in R.list_cards() if (c.get("artifacts") or {}).get("artifact_id") == aid]


def _artifact_view(m: dict) -> dict:
    v = ART.public(m); v["referenced_by"] = _artifact_refs(m)
    v["how"] = {"add_file": "POST /api/models/artifacts/upload (multipart file, artifact_id)", "complete": f"POST /api/models/artifacts/{m['artifact_id']}/complete",
                "register": "POST /api/models/registration/prepare {source: local_artifact, artifact_id, declared}", "cancel": f"POST /api/models/artifacts/{m['artifact_id']}/cancel"}
    return v


@app.get("/api/models/artifacts")
async def api_artifacts_list():
    gone = await asyncio.to_thread(ART.gc)                     # clean up those left in receiving for over a day
    return {"capabilities": ART.capabilities(), "artifacts": [_artifact_view(m) for m in ART.list_all()], "gc_removed": gone,
            "note": _i18n.t("server.api_artifacts_list.note")}


@app.post("/api/models/artifacts/upload")
async def api_artifacts_upload(file: UploadFile = File(...), artifact_id: str | None = Form(None), name: str | None = Form(None),
                               sha256: str | None = Form(None), command_id: str | None = Form(None)):
    """Puts one file into an artifact. Without artifact_id, a new artifact is created (first file). Companion files and GGUF parts are uploaded to the same artifact one after another.
    The server computes SHA-256 and, if the client also sends sha256, compares them (mismatch 409 — file discarded). Over the limit 413. Unsupported format 400."""
    fname = ART.safe_name(os.path.basename(file.filename or ""))
    try:
        ART.classify_file(fname)
    except ART.ArtifactError as e:
        return JSONResponse({"error": str(e), "capabilities": ART.capabilities()}, status_code=400)

    def _begin():                                              # take the manifest lock only inside the thread (does not block the event loop)
        with ART_LOCK:
            if artifact_id:
                m = ART.load(artifact_id.strip())
                if not m:
                    return None, JSONResponse({"error": _i18n.t("server.api_artifacts_upload.no_artifact", artifact_id=str(artifact_id))}, status_code=404)
                if m.get("state") != "receiving":
                    return None, JSONResponse({"error": _i18n.t("server.api_artifacts_upload.not_receiving", state=str(m.get('state')))}, status_code=409)
            else:
                m = ART.create(name or fname)
            try:
                return (m, ART.FileWriter(m, fname)), None
            except ART.ArtifactError as e:
                return None, JSONResponse({"error": str(e), "artifact_id": m["artifact_id"]}, status_code=409)
    pair, err = await asyncio.to_thread(_begin)
    if err is not None:
        return err
    m, w = pair
    try:
        while True:
            chunk = await file.read(1 << 20)
            if not chunk:
                break
            await asyncio.to_thread(w.write, chunk)
        f = await asyncio.to_thread(w.finish, sha256)
    except ART.ArtifactError as e:
        code = 413 if getattr(e, "code", None) == ART.LIMIT_EXCEEDED else 409
        return JSONResponse({"error": str(e), "artifact_id": m["artifact_id"], "state": m["state"], "file_discarded": True}, status_code=code)
    except BaseException as e:                                 # leave no part files or handles even on client abort/cancel (CancelledError)
        w.abort()
        if not isinstance(e, Exception):
            raise
        return JSONResponse({"error": _i18n.t("server.api_artifacts_upload.aborted", etype=str(type(e).__name__), error=str(e))[:200], "artifact_id": m["artifact_id"], "file_discarded": True}, status_code=500)
    oplog.log("llm_cv", "artifact_file", artifact_id=m["artifact_id"], file=f["name"], size=f["size"], sha8=f["sha256"][:8], command_id=command_id)
    return {"ok": True, "file": f, **_artifact_view(m), "command_id": command_id,
            "note": _i18n.t("server.api_artifacts_upload.note")}


@app.get("/api/models/artifacts/{artifact_id}")
async def api_artifact_get(artifact_id: str):
    m = ART.load(artifact_id)
    if not m:
        return JSONResponse({"error": _i18n.t("server.api_artifact_get.no_artifact", artifact_id=str(artifact_id))}, status_code=404)
    return _artifact_view(m)


@app.post("/api/models/artifacts/{artifact_id}/complete")
async def api_artifact_complete(artifact_id: str):
    """Marks complete + header check (ONNX signature, GGUF metadata). On check failure state=failed (422) — the file stays but cannot be registered."""
    m = ART.load(artifact_id)
    if not m:
        return JSONResponse({"error": _i18n.t("server.api_artifact_complete.no_artifact", artifact_id=str(artifact_id))}, status_code=404)

    def _complete_locked():
        with ART_LOCK:                                         # lock only inside the thread — holding it across an await blocks the event loop
            return ART.complete(m)
    try:
        m = await asyncio.to_thread(_complete_locked)
    except ART.ArtifactError as e:
        return JSONResponse({"error": str(e), **_artifact_view(m)}, status_code=409)
    oplog.log("llm_cv", "artifact_complete", artifact_id=artifact_id, state=m["state"], artifact_kind=m.get("kind"), primary=m.get("primary"), duplicate_of=m.get("duplicate_of"))
    if m["state"] == "failed":
        return JSONResponse({"error": m.get("error"), **_artifact_view(m)}, status_code=422)
    return {"ok": True, **_artifact_view(m)}


@app.post("/api/models/artifacts/{artifact_id}/cancel")
@app.delete("/api/models/artifacts/{artifact_id}")
async def api_artifact_cancel(artifact_id: str):
    """Cancel/delete: deletes the files. An artifact referenced by a card is not deleted (409) — the card reads that file at deploy time."""
    def _cancel_locked():
        with ART_LOCK:
            m = ART.load(artifact_id)
            if not m:
                return None, JSONResponse({"error": _i18n.t("server.api_artifact_cancel.no_artifact", artifact_id=str(artifact_id))}, status_code=404)
            refs = _artifact_refs(m)
            if refs:
                return None, JSONResponse({"error": _i18n.t("server.api_artifact_cancel.referenced", refs=str(refs)), "referenced_by": refs}, status_code=409)
            ART.remove(m)
            return m, None
    m, err = await asyncio.to_thread(_cancel_locked)
    if err is not None:
        return err
    oplog.log("llm_cv", "artifact_cancel", artifact_id=artifact_id, prev_state=m.get("state"))
    return {"ok": True, "artifact_id": artifact_id, "state": "cancelled", "prev_state": m.get("state")}


@app.post("/api/models/registration/prepare")
async def api_model_registration_prepare(req: Request):
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    try:
        return await asyncio.to_thread(_registration_prepare, b)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except RegistrationUnavailable as e:
        return JSONResponse({"error": str(e), "unavailable": True}, status_code=501)
    except Exception as e:                                     # noqa: BLE001  (HF lookup failure, etc.)
        return JSONResponse({"error": _i18n.t("server.api_model_registration_prepare.lookup_failed", etype=str(type(e).__name__), error=str(e))}, status_code=502)


@app.post("/api/models/registration")
async def api_model_register(req: Request):
    """Saves a new card. `command_id` (prevents duplicate execution) + `prepare_token` (unchanged since prepare) + `on_exists` (reject|return_existing).
    Look up the result with the common `GET /api/device/command/{command_id}` (kind=register_model)."""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    cmd_id, early = _cmd_begin("register_model", b)
    if early is not None:
        return early
    try:
        if not (b.get("prepare_token") or "").strip():
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_model_register.no_prepare_token"), 400, retryable=False)
        try:
            prep = await asyncio.to_thread(_registration_prepare, b)
        except ValueError as e:
            return _cmd_reject(cmd_id, str(e), 400, retryable=False)
        except RegistrationUnavailable as e:
            return _cmd_reject(cmd_id, str(e), 501, retryable=False)
        except Exception as e:                                 # noqa: BLE001
            return _cmd_failed(cmd_id, e, _i18n.t("server.api_model_register.what_source_lookup"))
        if prep["prepare_token"] != b["prepare_token"].strip():
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_model_register.changed_since_prepare"), 409, recheck=True)
        card = prep["candidate"]; cid = card["card_id"]
        on_exists = (b.get("on_exists") or "reject").strip()
        if on_exists not in ("reject", "return_existing"):
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_model_register.bad_on_exists"), 400, retryable=False)
        if prep["exists"]:
            if on_exists == "return_existing":
                result = {"ok": True, "created": False, "card_id": cid, "existing": prep["existing"], "command_id": cmd_id,
                          "command_tracked": bool(cmd_id), "note": _i18n.source_text(_i18n.Msg("server.api_model_register.exists_note"))}
                _cmd_finish(cmd_id, "done", False, result=result)
                return result
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_model_register.card_exists", card_id=str(cid)), 409, retryable=False)
        if prep.get("duplicate_card"):                         # an artifact with the same content (SHA-256) is already registered under another name
            if on_exists == "return_existing":
                ex = R.load(prep["duplicate_card"]) or {}
                result = {"ok": True, "created": False, "card_id": prep["duplicate_card"], "duplicate_of": prep["duplicate_card"],
                          "existing": {"card_id": ex.get("card_id"), "license_tier": ex.get("license_tier"), "registered_at": ex.get("registered_at")},
                          "command_id": cmd_id, "command_tracked": bool(cmd_id), "note": _i18n.source_text(_i18n.Msg("server.api_model_register.duplicate_note"))}
                _cmd_finish(cmd_id, "done", False, result=result)
                return result
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_model_register.duplicate_card", card_id=str(prep['duplicate_card'])), 409, retryable=False)

        def _save():
            with REG_SAVE_LOCK, R.card_lock(cid):              # only one concurrent registration of the same card — and only one under another name with the same content (SHA)
                if R.load(cid):
                    raise FileExistsError(cid)
                sha = (card.get("artifacts") or {}).get("sha256")
                if sha and any((c.get("artifacts") or {}).get("sha256") == sha for c in R.list_cards()):
                    raise FileExistsError("duplicate:" + sha[:12])
                R.save(card)
        try:
            await asyncio.to_thread(_save)
        except FileExistsError:
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_model_register.appeared_before_save", card_id=str(cid)), 409, recheck=True)
        except Exception as e:                                 # noqa: BLE001
            return _cmd_failed(cmd_id, e, _i18n.t("server.api_model_register.what_card_save"))
        oplog.log("llm_cv", "model_register", card_id=cid, source=card["source"], family=card.get("family"),
                  tier=card["license_tier"], command_id=cmd_id)
        result = {"ok": True, "created": True, "card_id": cid, "license_tier": card["license_tier"], "registered_at": card["registered_at"],
                  "family": card.get("family"), "adapter": card.get("adapter"), "export_supported": card["export_supported"],
                  "compat_ok": bool((prep.get("compat") or {}).get("ok")), "missing": prep["missing"],
                  "card_revision": promo.card_revision(card), "command_id": cmd_id, "command_tracked": bool(cmd_id),
                  "meaning": _i18n.source_text(_i18n.Msg("server.api_model_register.meaning"))}
        _cmd_finish(cmd_id, "done", True, result=result)
        return result
    finally:
        _cmd_close_stray(cmd_id)


@app.get("/api/domains")
async def api_domains(lang: str = "ko"):
    """Domain list — for the app's domain picker and current-query display.
    Invalid definitions are not put in the valid list but reported separately as `invalid`. A failed lookup is not the same as 'a valid empty list'.
    Loading domains does not download or deploy models — comparing definitions with the actual chain is done by the capability check (`/api/search/capability`)."""
    try:
        good, bad = domain_defs.list_domains()
    except Exception as e:                                     # noqa: BLE001
        return JSONResponse({"error": _i18n.t("server.api_domains.list_failed", etype=str(type(e).__name__), error=str(e))}, status_code=500)
    cur = (STATE["search"] or {}).get("spec_full") or {}
    body = {"default_domain": domain_defs.DEFAULT_DOMAIN,
            "domains": [],
            "invalid": [], "user_dir": str(domain_defs.USER_DOMAIN_DIR),
            "register": {"method": "POST", "path": "/api/domains/register", "body": {"draft": _i18n.t("server.api_domains.draft_whole"), "draft_token": _i18n.t("server.api_domains.draft_token_optional"), "command_id": "…", "on_exists": "reject|replace"}},
            "current": {"query_id": cur.get("query_id"), "domain": cur.get("domain"),
                        "domain_version": cur.get("domain_version")},
            "note": _i18n.t("server.api_domains.note")}
    body["domains"], body["invalid"] = domain_defs.fit_list(    # summary + origin + the built-in packs' own words (source), within what the app reads
        [domain_defs.list_entry(d) for d in good], bad, room=domain_defs.APP_READ_MAX - domain_defs.sent_size(body),
        first=(domain_defs.DEFAULT_DOMAIN, cur.get("domain")))
    return JSONResponse(body)                                  # as measured: FastAPI's jsonable_encoder would drop keys starting with '_sa'


@app.get("/api/search/capability")
async def api_capability(query_id: str | None = None):
    """Capability judgment of the currently deployed query (or a saved query). Lets the screen and the upper LLM use the limits as they are."""
    if query_id:
        f = QUERY_DIR / f"query_{query_id}.json"
        if not f.exists():
            return JSONResponse({"error": _i18n.t("server.api_capability.no_spec", query_id=str(query_id))}, status_code=404)
        spec = json.loads(f.read_text(encoding="utf-8"))
    else:
        spec = (STATE["search"] or {}).get("spec_full")
        if not spec:
            return JSONResponse({"error": _i18n.t("server.api_capability.not_deployed")}, status_code=409)
    r = _capability(spec)
    return r or JSONResponse({"error": _i18n.t("server.api_capability.failed")}, status_code=500)


def _err_code(codes: bool, code: str) -> dict:
    """The decision code to put in an error body — only where the app has defined guidance per code for that endpoint (preview). Other endpoints' bodies are unchanged."""
    return {"code": code} if codes else {}


async def _json_object(req: Request, codes: bool = False):
    """Body of the endpoints that take a request sentence (preview · request prepare · search · workflow) → (dict, None) or (None, 400 JSON).
    Broken JSON · a non-object body · a non-string request give a 400 JSON, not a 500 text. With codes=True (preview), code bad_request is included."""
    try:
        body = await req.json()
    except (ValueError, UnicodeDecodeError):
        body = None
    if not isinstance(body, dict):
        return None, JSONResponse({"error": _i18n.t("request.body_needs_json_object"), **_err_code(codes, "bad_request")}, status_code=400)
    if not isinstance(body.get("request") or "", str):
        return None, JSONResponse({"error": _i18n.t("server._json_object.request_not_text"), **_err_code(codes, "bad_request")}, status_code=400)
    return body, None


def _resolve_domain(body: dict, codes: bool = False):
    """(dom_name, dom_obj, error response). Domain selection rules: neither given → the default domain; version only → refused;
    id only → resolved to the registered version; version mismatch → 409 — never silently substituted.
    codes=True (preview): errors in the domain field get code domain_invalid; a version mismatch gets domain_version_mismatch."""
    dom_name, dom_ver = (body.get("domain") or None), (body.get("domain_version") or None)
    if dom_name is not None and not isinstance(dom_name, str) or isinstance(dom_ver, (dict, list, bool)):
        return None, None, JSONResponse({"error": _i18n.t("server._resolve_domain.bad_types"), **_err_code(codes, "domain_invalid")}, status_code=400)
    if dom_ver and not dom_name:
        return None, None, JSONResponse({"error": _i18n.t("server._resolve_domain.version_without_domain"), **_err_code(codes, "domain_invalid")}, status_code=400)
    dom_obj = None
    if dom_name:
        try:
            dom_obj = domain_defs.load(dom_name)
        except domain_defs.DomainError as e:
            return None, None, JSONResponse({"error": str(e), **_err_code(codes, "domain_invalid")}, status_code=400)
        if dom_ver and str(dom_obj.get("version")) != str(dom_ver):
            return None, None, JSONResponse({"error": _i18n.t("server._resolve_domain.version_mismatch", domain=str(dom_name), registered=str(dom_obj.get('version')),
                                                              requested=str(dom_ver)), **_err_code(codes, "domain_version_mismatch")},
                                            status_code=409)
    return dom_name, dom_obj, None


# ── Preparing requests without a domain ──────────────────────────────────
# Prepares "requests outside the registered target list" with the server's query_compile profile: an existing domain/version suggestion or a new definition draft + targets/attributes + needed roles +
# candidate search conditions + simple questions. A new definition goes user confirmation → server schema check → registration (POST /api/domains/register) → the existing preview/approval flow.
# No domain is created and no model is downloaded here. The chat key is not sent to the server — only the server profile is used.
REQUEST_PREPARE_SYSTEM = ("""You are the 'request preparer' of a CCTV search platform. You receive the user's natural-language request and the list of registered domains, and answer with one JSON object only.
Decision rules:
1) If the request's target is expressed by the targets (name · aliases · display_name) of a registered domain, recommend that domain with decision="existing", domain={name, version}.
2) If the target is in no domain, make a new definition draft with decision="new". Do not change an existing domain; make it under a new name (lowercase letters · digits · underscores).
3) If it is unclear what to look for, give only questions with decision="unclear".
draft schema (a definition is data — no code, no import):
{"domain": "<slug>", "version": "1", "display_name": {"ko": "...", "en": "..."}, "description": "<one sentence in Korean>",
 "targets": {"<target_id>": {"display_name": {"ko","en"}, "kind": "object" | "attributed", "detector_classes": ["<detector class, lowercase English>"],
             "aliases": ["the words the request uses for this target"], "prompts": ["a photo of a <target in English>", ... up to 8, English sentences for the open-vocabulary detector"],
             "regions": {"full": 1.0}, "groups": {}}},
 "relations": {}}
- A target narrowed by attributes (color, clothes, …) is kind="attributed" with {"<group_id>": {"region": "full", "template": "a photo of a <target> that is {}", "labels": ["red", ...], "min_prob": 0.5}} in groups. Without attributes, kind="object", groups={}.
- Target ids · detector_classes · labels · prompts are lowercase English. display_name.ko is Korean.
Response JSON: {"decision": "existing|new|unclear", "domain": {"name": "...", "version": "..."} | null, "confidence": 0~1, "why": "one sentence in Korean",
 "draft": {...} | null, "attributes": [{"target": "...", "group": "...", "value": "..."}], "roles_needed": ["detector", "matcher", ...],
 "candidate_search": {"task": "object-detection" | "zero-shot-object-detection", "query": "HF search words (English)", "classes_needed": ["..."]} | null,
 "questions": [{"about": "...", "ask": "an easy question for the user, in Korean", "options": ["<choices in Korean>"]}]}"""
                          .replace("in Korean", "in Korean" if _i18n.DEFAULT == _i18n.KO else "in English"))   # the draft's description, reason and questions in the server's language


def _domains_for_prompt() -> list:
    good, _bad = domain_defs.list_domains()
    return [{"name": d["domain"], "version": str(d.get("version")), "display_name": d.get("display_name"),
             "targets": {t: {"display_name": v.get("display_name"), "aliases": v.get("aliases"), "detector_classes": v.get("detector_classes"),
                             "groups": {g: list((gv.get("labels") or []))[:12] for g, gv in (v.get("groups") or {}).items()}}
                         for t, v in (d.get("targets") or {}).items()},
             "relations": sorted(d.get("relations") or {})} for d in good]


def _draft_normalize(draft: dict) -> dict:
    """Fills gaps in the LLM draft with schema defaults — values that change the meaning (targets, classes, labels) are not touched."""
    said = "ko" if _i18n.DEFAULT == _i18n.KO else _i18n.DEFAULT   # the draft is written in the server's language (REQUEST_PREPARE_SYSTEM)

    def _dn(v, fallback: str) -> dict:                     # display_name: a string becomes the name in the server's language (a Korean server: the Korean name); for an object, only its string values
        if isinstance(v, dict):
            return {str(k): str(x) for k, x in v.items() if isinstance(x, str) and x.strip()} or {said: fallback}
        return {said: str(v).strip()} if isinstance(v, str) and v.strip() else {said: fallback}
    d = dict(draft or {})
    d["domain"] = re.sub(r"[^a-z0-9_]+", "_", str(d.get("domain") or "").strip().lower()).strip("_") or "custom_domain"
    d["version"] = str(d.get("version") or "1")
    d["display_name"] = _dn(d.get("display_name"), d["domain"]); d["description"] = str(d.get("description") or "")
    tg = {}
    for tid, t in (d.get("targets") if isinstance(d.get("targets"), dict) else {}).items():
        t = dict(t) if isinstance(t, dict) else {}
        tid2 = re.sub(r"[^a-z0-9_]+", "_", str(tid).strip().lower()).strip("_") or "target"
        groups = t.get("groups") if isinstance(t.get("groups"), dict) else {}
        t["kind"] = t.get("kind") or ("attributed" if groups else "object")
        if t["kind"] == "object":
            t["groups"] = {}
        else:
            g2 = {}
            for gname, g in groups.items():
                if not isinstance(g, dict):
                    continue
                g = dict(g)
                g["labels"] = [str(x).strip() for x in (g.get("labels") if isinstance(g.get("labels"), list) else []) if isinstance(x, str) and x.strip()]
                g.setdefault("region", "full"); g.setdefault("min_prob", 0.5)
                if "{}" not in str(g.get("template") or ""):
                    g["template"] = f"a photo of a {tid2} that is {{}}"
                g2[re.sub(r"[^a-z0-9_]+", "_", str(gname).strip().lower()).strip("_") or "group"] = g
            t["groups"] = g2
        t["regions"] = t.get("regions") if isinstance(t.get("regions"), dict) and t.get("regions") else {"full": 1.0}
        t["detector_classes"] = [str(c).strip().lower() for c in (t.get("detector_classes") if isinstance(t.get("detector_classes"), list) else []) if isinstance(c, str) and c.strip()]
        t["aliases"] = [str(a).strip() for a in (t.get("aliases") if isinstance(t.get("aliases"), list) else []) if isinstance(a, str) and a.strip()]
        pr = [str(x).strip() for x in (t.get("prompts") if isinstance(t.get("prompts"), list) else []) if isinstance(x, str) and x.strip()]
        t["prompts"] = (pr or [f"a photo of a {c}" for c in t["detector_classes"][:4]])[:domain_defs.MAX_PROMPTS]
        if not t["prompts"]:
            t.pop("prompts", None)
        t["display_name"] = _dn(t.get("display_name"), tid2)
        tg[tid2] = t
    d["targets"] = tg
    for key in ("relations", "aux_groups"):
        d[key] = d.get(key) if isinstance(d.get(key), dict) else {}
    if d.get("report") is not None and not isinstance(d.get("report"), dict):
        d.pop("report", None)
    return d


def _draft_support(draft: dict) -> dict:
    """Compares the draft's detector_classes with the currently deployed detectors (classes, open vocabulary) — the answer is 'what is missing', not 'runnable'."""
    try:
        dets = R.detect_layers(fd.DEVICE)
    except Exception:                                          # noqa: BLE001
        dets = []
    have = set(); open_vocab = False
    for _n, L in dets:
        have.update(c.lower() for c in (L.get("classes") or []))
        open_vocab = open_vocab or bool(L.get("open_vocab"))
    per = {}
    for tid, t in (draft.get("targets") or {}).items():
        want = [c.lower() for c in (t.get("detector_classes") or [])]
        per[tid] = {"detector_classes": want, "covered": [c for c in want if c in have], "missing": [c for c in want if c not in have],
                    "open_vocab_available": open_vocab, "prompts": t.get("prompts") or []}
    missing = sorted({c for v in per.values() for c in v["missing"]})
    roles = ["detector"] + (["matcher"] if any((t.get("groups") or {}) for t in (draft.get("targets") or {}).values()) else [])
    if draft.get("relations"):
        roles.append(_i18n.source_text(_i18n.Msg("server._draft_support.relations_role")))
    return {"targets": per, "deployed_classes": sorted(have), "open_vocab_detector": open_vocab, "roles_needed": roles,
            "ready": not missing or open_vocab,
            "candidate_search": ({"task": "object-detection", "query": " ".join(missing), "classes_needed": missing,
                                  "alt": _i18n.source_text(_i18n.Msg("server._draft_support.open_vocab_alt")),
                                  "how": _i18n.source_text(_i18n.Msg("server._draft_support.how"))} if missing else None)}


def _sample_request_prepare(text: str) -> dict:
    """Sample-mode stand-in: an existing suggestion via the registered domains' aliases, otherwise a draft with a single object target. No LLM call."""
    low = text.strip()
    best, hits = None, 0
    for d in _domains_for_prompt():
        n = 0
        for t in d["targets"].values():
            words = list(t.get("aliases") or []) + [v for v in ((t.get("display_name") or {}).values()) if isinstance(v, str)]
            n += sum(1 for w in words if w and w in low)
        if n > hits or (n == hits and n and d["name"] == domain_defs.DEFAULT_DOMAIN):
            best, hits = d, n
    if best and hits:
        return {"decision": "existing", "domain": {"name": best["name"], "version": best["version"]}, "confidence": 0.9,
                "why": _i18n.t("server._sample_request_prepare.alias_match"), "draft": None, "attributes": [], "roles_needed": ["detector", "matcher"],
                "candidate_search": None, "questions": []}
    word = re.sub(SAMPLE_REQUEST_WORD, "", low).strip().split()[-1:] or ["target"]     # the last word before the find verb (examples: tasks/lang/ko/sample_mode.md)
    ko = word[0]
    return {"decision": "new", "domain": None, "confidence": 0.5, "why": _i18n.t("server._sample_request_prepare.not_in_domains", word=str(ko)),
            "draft": {"domain": f"custom_{hashlib.sha1(ko.encode()).hexdigest()[:6]}", "version": "1", "display_name": {"ko": ko, "en": "custom target"},
                      "description": _i18n.t("server._sample_request_prepare.draft_description", request=str(low)), "targets": {"custom_target": {"display_name": {"ko": ko, "en": "custom target"}, "kind": "object",
                      "detector_classes": ["custom_target"], "aliases": [ko], "prompts": ["a photo of a custom target"], "regions": {"full": 1.0}, "groups": {}}}, "relations": {}},
            "attributes": [], "roles_needed": ["detector"], "candidate_search": {"task": "object-detection", "query": "custom target", "classes_needed": ["custom_target"]},
            "questions": [{"about": "custom_target", "ask": _i18n.t("server._sample_request_prepare.ask_english_name", word=str(ko)), "options": []}]}


def _llm_request_prepare(text: str, backend) -> dict:
    messages = [{"role": "system", "content": REQUEST_PREPARE_SYSTEM + "\n\nRegistered domains:\n" + json.dumps(_domains_for_prompt(), ensure_ascii=False)},
                {"role": "user", "content": text}]
    raw = cq._call(backend, messages)
    try:
        out = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(_i18n.t("server._llm_request_prepare.not_json", error=str(e))) from e
    if not isinstance(out, dict) or out.get("decision") not in ("existing", "new", "unclear"):
        raise RuntimeError(_i18n.t("server._llm_request_prepare.bad_shape", decision=str(out.get('decision') if isinstance(out, dict) else type(out).__name__)))
    return out


def _draft_token(draft: dict) -> str:
    return hashlib.sha256(json.dumps(draft, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


@app.post("/api/request/prepare")
async def api_request_prepare(req: Request):
    """Request preparation before a domain is chosen: an existing domain/version suggestion or a new definition draft (with schema check results) + targets/attributes + roles + candidate search conditions + questions.
    Changes no registry, domain or device. One LLM call (server query_compile profile)."""
    body, bad = await _json_object(req)
    if bad is not None:
        return bad
    text = (body.get("request") or "").strip()
    if not text:
        return JSONResponse({"error": _i18n.t("server.api_request_prepare.request_empty")}, status_code=400)
    llm_ctx, llm_err = _llm_context(body.get("llm"))
    if llm_err:
        return JSONResponse({"error": llm_err}, status_code=400)
    try:
        if CFG.no_edge:
            out = _sample_request_prepare(text)
        else:
            out = await asyncio.to_thread(_llm_request_prepare, text, _backend_for(llm_ctx["query_compile"]))
    except Exception as e:                                     # noqa: BLE001
        return JSONResponse({"error": _i18n.t("server.api_request_prepare.failed", error_type=str(type(e).__name__), error=str(e))[:300]}, status_code=502)
    try:
        return _request_prepare_shape(text, out, llm_ctx)
    except Exception as e:                                     # noqa: BLE001  the shape the LLM returned differs from the contract
        return JSONResponse({"error": _i18n.t("server.api_request_prepare.bad_result", error_type=str(type(e).__name__), error=str(e))[:300], "raw_decision": out.get("decision")}, status_code=502)


def _request_prepare_shape(text: str, out: dict, llm_ctx: dict | None):
    def _lst(v, of=(str, dict)):
        return [x for x in v if isinstance(x, of)] if isinstance(v, list) else []
    resp = {"ok": True, "request": text, "decision": out["decision"], "confidence": out.get("confidence"), "why": out.get("why"),
            "attributes": _lst(out.get("attributes"), (dict,)), "roles_needed": _lst(out.get("roles_needed"), (str,)),
            "candidate_search": out.get("candidate_search") if isinstance(out.get("candidate_search"), dict) else None,
            "questions": _lst(out.get("questions"), (dict,)),
            "llm_profiles": dict(llm_ctx or {}), "mode": "sample" if CFG.no_edge else "llm"}
    if out["decision"] == "existing":
        dom = out.get("domain") if isinstance(out.get("domain"), dict) else {}
        name = str(dom.get("name") or "")
        try:
            d = domain_defs.load(name)
        except domain_defs.DomainError as e:
            resp.update(decision="unclear", domain=None, questions=resp["questions"] + [{"about": "domain", "ask": _i18n.t("server._request_prepare_shape.domain_not_found", error=str(e))}])
            return resp
        if dom.get("version") and str(d.get("version")) != str(dom.get("version")):
            resp["note_version"] = _i18n.t("server._request_prepare_shape.version_note", suggested=str(dom.get('version')), registered=str(d.get('version')))
        resp.update(domain={"name": name, "version": str(d.get("version")), "origin": domain_defs.origin(name), "display_name": d.get("display_name")},
                    next={"preview": {"method": "POST", "path": "/api/search/preview", "body": {"request": text, "domain": name, "domain_version": str(d.get("version"))}}})
        return resp
    if out["decision"] == "new":
        draft = _draft_normalize(out.get("draft") if isinstance(out.get("draft"), dict) else {})
        errs = domain_defs.validate(draft)
        if domain_defs.origin(draft["domain"]):
            errs.append(_i18n.t("server._request_prepare_shape.name_taken", name=str(draft['domain'])))
        sup = _draft_support(draft)
        resp.update(domain=None, draft=draft, draft_errors=errs, draft_valid=not errs, draft_token=_draft_token(draft) if not errs else None,
                    support=sup, roles_needed=sup["roles_needed"], candidate_search=out.get("candidate_search") or sup["candidate_search"],
                    next={"register": {"method": "POST", "path": "/api/domains/register", "body": {"draft": _i18n.t("server._request_prepare_shape.body_draft"), "draft_token": _i18n.t("server._request_prepare_shape.body_token"), "command_id": "…"}},
                          "then": "POST /api/search/preview {request, domain: draft.domain, domain_version: draft.version}"},
                    note=_i18n.t("server._request_prepare_shape.draft_note"))
        return resp
    resp.update(domain=None, draft=None, next={"choose": _i18n.t("server._request_prepare_shape.choose")})
    return resp


@app.post("/api/domains/register")
async def api_domains_register(req: Request):
    """Registers a user domain: schema check → data root domains/<name>.json. A clash with a built-in name gives 409; an existing user definition is replaced only with on_exists=replace."""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    cmd_id, early = _cmd_begin("register_domain", b)
    if early is not None:
        return early
    try:
        return await _domains_register_body(b, cmd_id)
    finally:
        _cmd_close_stray(cmd_id)                               # even when leaving via an exception, do not leave it 'in progress'


async def _domains_register_body(b: dict, cmd_id: str | None):
    draft = b.get("draft")
    if not isinstance(draft, dict):
        return _cmd_reject(cmd_id, _i18n.Msg("server._domains_register_body.draft_not_object"), 400, retryable=False)
    try:
        draft = _draft_normalize(draft)
    except Exception as e:                                     # noqa: BLE001  a draft with mismatched types
        return _cmd_reject(cmd_id, _i18n.source_text(_i18n.Msg("server._domains_register_body.draft_shape", error_type=str(type(e).__name__), error=str(e)))[:200], 400, retryable=False)
    tok = (b.get("draft_token") or "").strip()
    if tok and tok != _draft_token(draft):
        return _cmd_reject(cmd_id, _i18n.Msg("server._domains_register_body.token_mismatch"), 409, recheck=True)
    errs = domain_defs.validate(draft)
    if errs:
        return _cmd_reject(cmd_id, _i18n.source_text(_i18n.Msg("server._domains_register_body.definition_errors")) + "; ".join(errs)[:400], 400, retryable=False)
    on_exists = (b.get("on_exists") or "reject").strip()
    if on_exists not in ("reject", "replace"):
        return _cmd_reject(cmd_id, _i18n.Msg("server._domains_register_body.on_exists"), 400, retryable=False)
    try:
        path = await asyncio.to_thread(domain_defs.save_user, draft, on_exists == "replace")
    except domain_defs.DomainError as e:
        return _cmd_reject(cmd_id, str(e), 409, retryable=False)
    except Exception as e:                                     # noqa: BLE001
        return _cmd_failed(cmd_id, e, _i18n.t("server._domains_register_body.what_save"))
    oplog.log("llm_cv", "domain_register", domain=draft["domain"], version=draft["version"], targets=sorted(draft["targets"]), command_id=cmd_id)
    result = {"ok": True, "created": True, "domain": draft["domain"], "version": draft["version"], "origin": "user", "path": str(path),
              "support": _draft_support(draft), "command_id": cmd_id, "command_tracked": bool(cmd_id),
              "next": {"preview": {"method": "POST", "path": "/api/search/preview", "body": {"request": _i18n.source_text(_i18n.Msg("server._domains_register_body.request_placeholder")), "domain": draft["domain"], "domain_version": draft["version"]}}}}
    _cmd_finish(cmd_id, "done", True, result=result)
    return result


@app.delete("/api/domains/{name}")
async def api_domains_delete(name: str):
    """Deletes user domains only. Built-in ones give 409."""
    if not domain_defs.NAME_RE.match(name or ""):
        return JSONResponse({"error": _i18n.t("server.api_domains_delete.bad_name")}, status_code=400)
    org = domain_defs.origin(name)
    if org is None:
        return JSONResponse({"error": _i18n.t("server.api_domains_delete.not_found", name=str(name))}, status_code=404)
    if org != "user":
        return JSONResponse({"error": _i18n.t("server.api_domains_delete.builtin", name=str(name))}, status_code=409)
    deleted = domain_defs.delete_user(name)
    oplog.log("llm_cv", "domain_delete", domain=name, deleted=deleted)
    return {"ok": True, "domain": name, "deleted": deleted}

# ── Sentence interpretation preview ──────────────────────────────────────────────────
# Shows how a sentence is interpreted with the current pack and chain **without changing it**. No deploy, transfer or device call. Only one LLM call (compile).
PREVIEWS: dict = {}                 # preview_token → {"spec", "at"} — running it as is uses the same spec without recompiling (the query name does not change)
PREVIEW_TTL = 1800.0


def _preview_put(spec: dict) -> str:
    tok = hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
    now = time.monotonic()
    with _lock:
        for k in [k for k, v in PREVIEWS.items() if now - v["at"] > PREVIEW_TTL]:
            PREVIEWS.pop(k, None)
        PREVIEWS[tok] = {"spec": spec, "at": now}
    return tok


def _preview_get(tok: str | None) -> dict | None:
    with _lock:
        v = PREVIEWS.get(tok or "")
        return v["spec"] if v and time.monotonic() - v["at"] <= PREVIEW_TTL else None


def _preview_questions(spec: dict, cap: dict | None, dom_obj: dict | None) -> tuple[list, list]:
    """(block reason, simple question). Questions come from the pack and the capability judgment — the LLM does not make them up."""
    blockers, questions = [], []
    for ro in (spec.get("reference_only") or []):
        questions.append({"about": ro, "ask": _i18n.t("server._preview_questions.reference_only", condition=str(ro))})
    for t in ((cap or {}).get("tags") or []):
        if t.get("tag") == "missing_class" and t.get("severity") == "high":
            blockers.append({"why": t.get("detail"), "fix": _i18n.t("server._preview_questions.fix_detector")})
        elif t.get("tag") in ("weak_group", "no_evidence"):
            questions.append({"about": t.get("group"), "ask": _i18n.t("server._preview_questions.weak_condition", group=str(t.get('group')), detail=str(t.get('detail')))})
    if (cap or {}).get("verdict") == "cannot" and not blockers:
        blockers.append({"why": (cap or {}).get("summary"), "fix": _i18n.t("server._preview_questions.fix_chain")})
    # target without attributes: it runs, but **every** detected target is reported — suggest narrowing attributes straight from the pack vocabulary
    tlist = ([(t.get("type"), t.get("groups") or []) for t in (spec.get("targets") or [])] if spec.get("target_type") == "compound"
             else [(spec.get("target_type"), spec.get("groups") or [])])
    for tt, groups in tlist:
        if groups or not tt or cq.target_kind(dom_obj, tt) == "object":
            continue
        voc = cq.vocabs_of(dom_obj).get(tt) or {}
        if not voc:
            continue
        questions.append({"about": tt, "kind": "no_attribute",
                          "ask": _i18n.t("server._preview_questions.no_attribute", target=str(tt)) + ", ".join(list(voc)[:8]),
                          "options": {g: list((v.get("labels") or []))[:12] for g, v in list(voc.items())[:8]},
                          "how": _i18n.t("server._preview_questions.no_attribute_how")})
    return blockers, questions


@app.post("/api/search/preview")
async def api_search_preview(req: Request):
    """Sentence → interpretation preview. Passing the response's preview_token to POST /api/search runs **exactly this spec, without recompiling**.
    Error bodies carry a decision code (the error text stays — the app picks its own guidance only when code and HTTP status both match):
    interpretation failure (5xx) llm_unreachable · interpretation_failed (502) · sllm_not_ready (503). Request · domain · profile (4xx) — each field has its own code:
    body (broken JSON · not an object · non-string request) bad_request · empty request request_empty · domain/domain_version field domain_invalid ·
    version mismatch domain_version_mismatch (409) · llm field llm_profile_invalid (400). A successful response has no top-level code."""
    body, bad = await _json_object(req, codes=True)
    if bad is not None:
        return bad
    text = (body.get("request") or "").strip()
    if not text:
        return JSONResponse({"error": _i18n.t("server.api_search_preview.request_empty"), "code": "request_empty"}, status_code=400)
    dom_name, dom_obj, err = _resolve_domain(body, codes=True)
    if err is not None:
        return err
    llm_ctx, llm_err = _llm_context(body.get("llm"))
    if llm_err:
        return JSONResponse({"error": llm_err, "code": "llm_profile_invalid"}, status_code=400)
    try:
        if CFG.no_edge:
            spec = _sample_spec(text, dom_obj)
        else:
            spec = await asyncio.to_thread(_compile, text, dom_obj, _backend_for(llm_ctx["query_compile"]))
    except SL.SllmError as e:                                  # preparing the request-interpretation sLLM failed — the request stays; retry after fixing it
        return JSONResponse({"error": _i18n.t("server.api_search_preview.sllm_not_ready", error=str(e)), "code": "sllm_not_ready", "sllm": e.public(), "retry": True,
                             "status": "GET /api/sllm/status"}, status_code=503)
    except SystemExit as e:                                    # code: a stable code for decisions (LLM connection failure llm_unreachable) — so the app does not match on sentences
        rc = getattr(e, "reason_code", None)
        return JSONResponse({"error": _i18n.t("server.api_search_preview.interpretation_failed", error=str(e)), "code": rc if isinstance(rc, str) else "interpretation_failed"}, status_code=502)
    except Exception as e:                                     # noqa: BLE001
        return JSONResponse({"error": _i18n.t("server.api_search_preview.interpretation_failed_type", error_type=str(type(e).__name__), error=str(e)), "code": "interpretation_failed"}, status_code=502)
    cap = _capability(spec)
    blockers, questions = _preview_questions(spec, cap, dom_obj)
    tok = _preview_put(spec)
    run_spec = add_head_gate(spec)                             # the groups the runner will actually run — the head-visible gate is attached at embedding time

    def _pub_groups(gs):                                       # a gate is not a judging group — included and marked with the gate field
        return [{"name": g.get("name"), "target": g.get("target"), "region": g.get("region"),
                 **({"negate": True} if g.get("negate") else {}),
                 **({"gate": {k: v for k, v in g["gate"].items() if k in ("kind", "min_prob")}} if g.get("gate") else {})} for g in (gs or [])]
    targets = ([{"type": t.get("type"), "groups": _pub_groups(t.get("groups"))} for t in (run_spec.get("targets") or [])]
               if spec.get("target_type") == "compound" else [{"type": spec.get("target_type"), "groups": _pub_groups(run_spec.get("groups"))}])
    return {"ok": True, "request": text, "domain": {"name": spec.get("domain") or dom_name, "version": spec.get("domain_version")},
            "interpretation": {"query_id": spec.get("query_id"), "description": spec.get("description"), "target_type": spec.get("target_type"),
                               "targets": targets, "relation": spec.get("relation"), "reference_only": spec.get("reference_only") or [],
                               "match_rule": spec.get("match_rule"), "note": spec.get("note"), "summary": cq.summarize(spec),
                               "coverage_warnings": spec.get("coverage_warnings") or []},      # the query has no condition for a word in the request (even after asking back once)
            "llm_used": spec.get("llm_used"), "capability": cap, "executable": not blockers, "blockers": blockers, "questions": questions,
            # approval bundle: the app sends these three back as POST /api/search's expected_revision / expected_llm_revision / preview_token
            "config_revision": _config_rev(R.load_manifest(fd.DEVICE)), "llm_revision": _llm_revision(), "llm_profiles": dict(llm_ctx or {}),
            "bind": {"expected_revision": _i18n.t("server.api_search_preview.bind_config_revision"), "expected_llm_revision": _i18n.t("server.api_search_preview.bind_llm_revision"),
                     "policy": _i18n.t("server.api_search_preview.bind_policy")},
            "models_needed": {"required_detector_classes": fd.required_targets_for_request(text),
                              "hint": _i18n.t("server.api_search_preview.models_hint")},
            "preview_token": tok, "preview_ttl_s": PREVIEW_TTL,
            "note": _i18n.t("server.api_search_preview.note")}


def _search_accept(body: dict):
    """All acceptance rules of POST /api/search. Workflows are accepted with the same rules. Returns: dict or JSONResponse."""
    text = (body.get("request") or "").strip()
    if not text:
        return JSONResponse({"error": _i18n.t("server._search_accept.request_empty")}, status_code=400)
    if JOB["running"]:
        return JSONResponse({"error": _i18n.t("server._search_accept.job_running", title=str(JOB['title']))}, status_code=409)
    dom_name, dom_obj, err = _resolve_domain(body)
    if err is not None:
        return err
    dom_ver = body.get("domain_version") or None
    # Options are **validated as local values first** and written to the shared config (CFG) only after passing the command resend and generation checks.
    opts: dict = {}
    if body.get("source") and body.get("source_id"):
        return JSONResponse({"error": _i18n.t("server._search_accept.source_and_id")}, status_code=400)
    _skind = str(body.get("source_kind") or "auto").lower()      # live/file hint for http(s) inputs — not decided from the URL alone
    if _skind not in ("auto", "live", "file"):
        return JSONResponse({"error": _i18n.t("server._search_accept.source_kind")}, status_code=400)
    if body.get("source_id"):                                  # stable input ID → the server resolves it to the runner input
        rin, item = _resolve_source_id(str(body["source_id"]))
        if rin is None:
            return JSONResponse({"error": "input_gone", "source_id": body["source_id"], "recheck": True,
                                 "note": _i18n.t("server._search_accept.input_gone_note")}, status_code=409)
        opts["source"] = rin
        _src_meta = {"source_id": body["source_id"], "source_name": item.get("name"), "source_type": item.get("type")}
        if item.get("type") in ("camera", "stream"):
            _skind = "live"
    elif body.get("source"):
        if not isinstance(body["source"], str) or not body["source"].strip():
            return JSONResponse({"error": _i18n.t("server._search_accept.source_type")}, status_code=400)
        opts["source"] = body["source"].strip()
        _src_meta = {}
    else:
        _src_meta = {}
    _src_meta["source_kind"] = _skind
    _src_meta["source_classified"] = [c["kind"] for c in orch.parse_channels(opts.get("source") or CFG.source, _skind)]
    if body.get("max_persons") is not None:      # cap on people judged for attributes per frame (1~10) — higher means lower FPS
        try:
            opts["max_persons"] = max(1, min(10, int(body["max_persons"])))
        except (TypeError, ValueError):
            return JSONResponse({"error": _i18n.t("server._search_accept.max_persons")}, status_code=400)
    try:                                          # advanced options: detection confidence (0.2~0.9), minimum height for attribute judgment (30~300px). Empty = runner defaults (0.5/80)
        for k, lo, hi, cast in (("conf_a", 0.2, 0.9, float), ("min_person_h", 30, 300, int), ("max_fps", 1.0, 30.0, float), ("idle_fps", 1.0, 30.0, float),
                                ("exclude_self_body", 0.01, 0.3, float)):   # exclusion ratio for the first-person camera wearer's body (off by default)
            if k in body:
                opts[k] = max(lo, min(hi, cast(body[k]))) if body.get(k) not in (None, "") else None
    except (TypeError, ValueError):
        return JSONResponse({"error": _i18n.t("server._search_accept.advanced_options")}, status_code=400)
    try:                                          # cost/calibration options: hourly cap on per-alarm upper reports (0=unused) · summary report period in minutes (0=off) · calibration mode
        for k, lo, hi, cast in (("report_max_per_hour", 0, 3600, int), ("summary_every_min", 0, 240, float)):
            if k in body:
                opts[k] = max(lo, min(hi, cast(body[k]))) if body.get(k) not in (None, "") else None
    except (TypeError, ValueError):
        return JSONResponse({"error": _i18n.t("server._search_accept.cost_options")}, status_code=400)
    if "calibrate" in body:
        if body["calibrate"] not in (None, "", "off", "propose", "auto"):
            return JSONResponse({"error": _i18n.t("server._search_accept.calibrate")}, status_code=400)
        opts["calibrate"] = body["calibrate"] or None
    # Search start contract: command_id identifies resends of the same request, and expected_generation checks whether another search
    # started or stopped in between. The record is closed when the worker reaches running (done) / error (failed) / aborted (rejected) — not closed here as stray.
    llm_ctx, llm_err = _llm_context(body.get("llm"))          # server LLM per-purpose profiles — fixed at acceptance
    if llm_err:
        return JSONResponse({"error": llm_err}, status_code=400)
    cmd_id, early = _cmd_begin("search_start", body)          # the fingerprint covers only the request body — it does not vary with others' CFG changes
    if early is not None:
        return early
    with _lock:
        cur_gen = SEARCH["generation"]
    if body.get("expected_generation") is not None and str(body["expected_generation"]) != str(cur_gen):
        return _cmd_reject(cmd_id, _i18n.Msg("server._search_accept.generation_changed", seen=str(body['expected_generation']), now=str(cur_gen)),
                           409, recheck=True)
    # ── Check all acceptance conditions **as local values first**: up to here neither the shared config nor the existing search is touched.
    #    A refusal (409) has zero side effects — the user must not see just a refusal and then find the previous search stopped.
    _pspec = None
    if body.get("preview_token"):                              # run the preview as is (no recompile → the query name and interpretation do not change)
        _pspec = _preview_get(body["preview_token"])
        if _pspec is None:
            return _cmd_reject(cmd_id, _i18n.Msg("server._search_accept.preview_token_gone"), 409, recheck=True)
    _man_now = R.load_manifest(fd.DEVICE)
    _rev_now, _llm_now = _config_rev(_man_now), _llm_revision()
    if body.get("expected_revision") and body["expected_revision"] != _rev_now:
        return _cmd_reject(cmd_id, _i18n.Msg("server._search_accept.config_changed", revision=str(body['expected_revision']), current=str(_rev_now)), 409, recheck=True)
    if body.get("expected_llm_revision") and body["expected_llm_revision"] != _llm_now:   # the LLM profile revision the user approved
        return _cmd_reject(cmd_id, _i18n.Msg("server._search_accept.llm_profile_changed", revision=str(body['expected_llm_revision']), current=str(_llm_now)), 409, recheck=True)
    approved = {"config_rev": body.get("expected_revision") or _rev_now, "llm_revision": body.get("expected_llm_revision") or _llm_now,
                "llm_profiles": dict(llm_ctx or {}), "domain_version": (str(dom_obj.get("version")) if dom_obj else None),
                "preview_token": body.get("preview_token"), "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "bound_by_client": {"config_rev": bool(body.get("expected_revision")), "llm_revision": bool(body.get("expected_llm_revision"))}}
    # ── Acceptance — only from here on is the shared config changed and the existing search replaced. A race between the generation check and acceptance is prevented by redoing the generation check inside the lock
    _named = _stream_names_in(opts.get("source") or CFG.source)       # the claim only when the search would receive a camera-node stream — others do not wait for it
    with _claimed(_named) as _go:                                     # one RTP port has one receiver: the check and the search taking the stream go in together
        _held, _how = _stream_conflict(opts.get("source") or CFG.source) if _named and _go else (None, None)
        if not _go or _how in ("stopping", "overdue"):
            return _cmd_reject(cmd_id, STREAM_BUSY, 409, retryable=True, reason="stream_busy", extra={"stream": _held} if _held else None)
        if _held:                                                      # after _cmd_begin: a resent finished command gets its receipt; the refusal is recorded
            return _cmd_reject(cmd_id, STREAM_IN_USE.format(name=_held), 409, retryable=False, reason="source_in_use", extra={"stream": _held})
        with _lock:
            if body.get("expected_generation") is not None and str(body["expected_generation"]) != str(SEARCH["generation"]):
                cur_gen = SEARCH["generation"]; late = True
            else:
                late = False
                CFG.domain = dom_name                             # used by the next compile (the running query does not change)
                for k, v in opts.items():
                    setattr(CFG, k, v)
                running = STATE["search"] and STATE["search"]["status"] in ("deploying", "running")
        if late:
            return _cmd_reject(cmd_id, _i18n.Msg("server._search_accept.generation_changed", seen=str(body['expected_generation']), now=str(cur_gen)),
                               409, recheck=True)
        if running:
            orch.stop_remote_search(CFG.jetson)
        ctx = {"domain": dom_name, "domain_version": approved["domain_version"],
               "options": {"source": CFG.source, "max_persons": CFG.max_persons, "conf_a": CFG.conf_a, "min_person_h": CFG.min_person_h,
                           "max_fps": CFG.max_fps, "idle_fps": CFG.idle_fps, "riding_aux": CFG.riding_aux,
                           "exclude_self_body": getattr(CFG, "exclude_self_body", None),
                           "report_max_per_hour": getattr(CFG, "report_max_per_hour", None), "summary_every_min": getattr(CFG, "summary_every_min", None),
                           "calibrate": getattr(CFG, "calibrate", None), **_src_meta},   # fixed to the values at acceptance — the worker runs with these
               "llm": llm_ctx, "approved": approved}
        if _pspec is not None:
            ctx["preview_token"] = body["preview_token"]
            ctx["approved_spec"] = copy.deepcopy(_pspec)          # a copy as of acceptance — no reinterpretation even if the token expires before the worker runs
        oplog.log("llm_cv", "search_start", request=text, source=CFG.source, max_persons=CFG.max_persons, command_id=cmd_id)
        gen = _start_search(text, dom_obj, ctx, cmd_id)
    return {"ok": True, "state": "accepted", "generation": gen, "command_id": cmd_id, "command_tracked": bool(cmd_id),
            "approved": approved,                             # what was fixed at acceptance — for receipt comparison. Items whose field was not given were fixed to the current value (bound_by_client)
            "note": _i18n.t("server._search_accept.accepted_note", command_id="{command_id}")}   # {command_id} is literal text in the note (the path pattern), not a value


@app.post("/api/search")
async def api_search(req: Request):
    body, bad = await _json_object(req)
    if bad is not None:
        return bad
    return _search_accept(body)


@app.post("/api/search/refine")
async def api_refine(req: Request):
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    fb = (body.get("feedback") or "").strip()
    with _lock:
        s = STATE["search"]
    if not s or not fb:
        return JSONResponse({"error": _i18n.t("server.api_refine.nothing_to_refine")}, status_code=400)
    _named = _stream_names_in(CFG.source)
    with _claimed(_named) as _go:                                     # the redeploy receives the current setting — not a stream a live session holds
        _held, _how = _stream_conflict(CFG.source) if _named and _go else (None, None)
        if not _go or _how in ("stopping", "overdue"):
            return JSONResponse({"error": STREAM_BUSY, "reason": "stream_busy", "retryable": True, **({"stream": _held} if _held else {})}, status_code=409)
        if _held:                                                      # the same shape as the search refusal
            return JSONResponse({"error": STREAM_IN_USE.format(name=_held), "reason": "source_in_use", "stream": _held, "retryable": False}, status_code=409)
        orch.stop_remote_search(CFG.jetson)          # prevent wakes from the old query during recompile
        oplog.log("llm_cv", "refine", request=s["request"], feedback=fb, query_id=s.get("query_id"))
        prev_dom = None                                        # a feedback redeploy **keeps the earlier request's domain**
        if (s or {}).get("domain"):
            try:
                prev_dom = domain_defs.load(s["domain"])
            except domain_defs.DomainError:
                prev_dom = None
        _start_search(f"{s['request']}{TEXTS['change request marker']}{fb})", prev_dom)
    return {"ok": True}


def _stop_recheck(prev_run: str | None, gen: int, cmd_id: str | None, delay: float = 6.0):
    """Second check when the runner was reported as remaining after a stop command. If the process that was shutting down is gone, close the run then and set the state to stopped —
    the first report (failed) is not erased: the command record stays; only the run manifest and the public state are brought in line with the facts."""
    time.sleep(delay)
    try:
        out = orch.ssh(CFG.jetson, f"pgrep -fc \"{orch.runner_pattern(CFG.jetson)}\"", timeout=20).strip()
    except Exception as e:                                     # noqa: BLE001
        _run_note(prev_run, kind="stop_recheck_error", error=f"{type(e).__name__}: {e}"); return
    if out in ("", "0"):
        _run_end(prev_run, _i18n.source_text(_i18n.Msg("server._stop_recheck.end_reason")))
        _sllm_after_search_end("stop_recheck")
        with _lock:
            same = STATE["search"] is not None and STATE["search"].get("generation") == gen
            if same:
                RUNNER.update({"aux_mode": None, "query_id": None, "started_at": None, "channels": None, "run_id": None})
        if same:
            _set_status("stopped", _i18n.source_text(_i18n.Msg("server._stop_recheck.stopped")), gen, code="search_stopped_confirmed")
    else:
        _run_note(prev_run, kind="stop_recheck_still_running", runners=out)


@app.post("/api/search/stop")
async def api_stop(req: Request = None):     # default = compatibility with callers that call it directly without a body (review tools). FastAPI injects the Request as usual
    """Stop also invalidates a worker in progress: it bumps the generation so an old worker still compiling or sending cannot start a runner or put the state back to running,
    and closes that worker's command record here as rejected (a worker that wakes late does not overwrite a closed record).

    Stop gets the same protection as start: with `command_id` in the body, a resend returns the same
    result, and with `expected_generation`, it is refused with 409 (recheck) if the search state changed in between. **The body is optional** —
    old callers (web button) keep working with an empty POST, and `command_tracked: false` shows that there is no tracking.

    Honest notice: if the runner remains, the record is closed as `failed`, not `done`. Sending a stop command is not the same as having actually stopped."""
    try:
        body = await req.json() if req is not None else {}
    except Exception:                                         # noqa: BLE001  empty-body POST (existing screen button)
        body = {}
    if not isinstance(body, dict):
        body = {}
    cmd_id, early = _cmd_begin("search_stop", body)
    if early is not None:
        return early
    with _lock:
        cur_gen = SEARCH["generation"]
    if body.get("expected_generation") is not None and str(body["expected_generation"]) != str(cur_gen):
        return _cmd_reject(cmd_id, _i18n.Msg("server.api_stop.generation_changed", seen=str(body['expected_generation']), now=str(cur_gen)), 409, recheck=True)
    with _lock:
        cur = STATE["search"]
        open_cmd = (cur or {}).get("command_id")
        qid = (cur or {}).get("query_id")
        if cur is not None:
            old = cur.get("generation")
            cur["generation"] = _bump_generation("stop")
            # The stopped search keeps its place in the alarms: a manual summary, or a restart in place (a changed edge prompt or
            # report policy), goes on from its last summary. It keeps its summary lock too: a summary of the old generation still
            # being made took from that same place, and the two would otherwise put back each other's.
            for table in (SUMMARY_BOOT, SUMMARY_UPTO, _SUMMARY_LOCKS):
                if old in table:
                    table[cur["generation"]] = table[old]
        gen = SEARCH["generation"]
    if open_cmd and open_cmd != cmd_id:
        _cmd_finish_if_open(open_cmd, "rejected", False, error=_i18n.Msg("server.api_stop.cancelled_by_stop"), retryable=False, code=409)
    left = orch.stop_remote_search(CFG.jetson) or []           # the sample-mode stub returns None
    ok = not left
    prev_run = RUNNER.get("run_id")
    if ok:
        _run_end(prev_run, "stopped by user")                  # the manifest records **actual results** only — not closed if the runner remains
        RUNNER.update({"aux_mode": None, "query_id": None, "started_at": None, "channels": None, "run_id": None})
        threading.Thread(target=_sllm_after_search_end, args=("stop", gen), daemon=True).start()   # idle sLLM cleanup (policy) — gen: this stop's generation (not busy even if the state is still running)
    else:
        _run_note(prev_run, kind="stop_failed", runners_left=left, command_id=cmd_id)
        threading.Thread(target=_stop_recheck, args=(prev_run, gen, cmd_id), daemon=True).start()   # check again a few seconds later — a runner that was shutting down is closed then
    oplog.log("llm_cv", "search_stop", query_id=qid, command_id=cmd_id, runners_left=left or None)
    if ok:
        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")
    elif getattr(left, "unconfirmed", False):                   # the device's answer said nothing about its runners — what the list holds is not runner ids
        _set_status("error", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code="stop_unconfirmed")
    else:
        _set_status("error", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code="stop_runners_left", params={"runners": list(left)})
    if CFG.edge_sync_s:
        _schedule_edge_sync(25, "stop")
    if ok:
        _cmd_finish_if_open(cmd_id, "done", True, result={"generation": gen, "stopped_query_id": qid, "runners_left": []})
    else:
        _cmd_finish_if_open(cmd_id, "failed", False, error=_i18n.Msg("server.api_stop.runners_left_after", runners=' '.join(left)), retryable=True)
    return {"ok": ok, "state": "stopped" if ok else "failed", "generation": gen, "stopped_query_id": qid,
            "runners_left": left, "command_id": cmd_id, "command_tracked": bool(cmd_id)}


def _face_blur_legacy(p: Path, media_type: str | None = None, mode: str | None = None):
    """Serves the old live search's alarm images · recorded-analysis images · review-screen images according to the app screen's face blur setting (app_general, on by default — tasks/face_blur.py).
    When on, a copy with the detected faces blurred (kept in the v1 store's face_blur_cache — no files are added to the original folder); when off, the original. Person boxes are not known, so only detected faces are blurred.
    If blurring is required but the face detection model is missing or blurring fails, 409 — the original is not served instead. If the setting cannot be read, blur.
    mode: None · app (app screen — app_general) · outbound (going out — out_general, URLs handed over by MCP) · strict (always blur)."""
    rule = {"outbound": "out_general", "strict": "strict"}.get(mode or "app", "app_general")
    try:
        svc = _tasks()
        blur = True if rule == "strict" else svc.face_blur_policy()[rule]
    except Exception:                                                   # noqa: BLE001
        svc, blur = None, True
    if not blur:
        return FileResponse(p, media_type=media_type, headers={"Cache-Control": "no-store", "X-Efantas-Face-Blur": "none", "X-Efantas-Face-Blur-Rule": rule})
    reason = "processing_failed"
    try:
        if svc is None:
            raise RuntimeError("tasks_unavailable")
        st = p.stat()
        cache = svc.store.root / "face_blur_cache"
        out = cache / f"{hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:32]}_{st.st_mtime_ns}_{st.st_size}.jpg"
        if not out.is_file():
            import cv2
            img = cv2.imread(str(p), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError("unreadable")
            try:
                svc._blur_img(img)
            except Exception as e:                                      # noqa: BLE001
                reason = "models_missing" if type(e).__name__ == "IdentityError" else reason
                raise
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
            if not ok:
                raise ValueError("encode_failed")
            cache.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(f"{out.name}.part{threading.get_ident()}")
            tmp.write_bytes(buf.tobytes())
            os.replace(tmp, out)
    except Exception:                                                   # noqa: BLE001 — no failure falls back to the original
        return JSONResponse({"error": _i18n.t("evidence.face_safe.models_missing" if reason == "models_missing" else "evidence.face_safe.copy_failed"),
                             "code": "face_safe_unavailable", "reason": reason, "original_returned": False}, status_code=409, headers={"Cache-Control": "no-store"})
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Efantas-Face-Blur": "all", "X-Efantas-Face-Blur-Rule": rule,
                                                               "X-Efantas-Face-Safe-Scope": "detected-faces; not a guarantee"})


def _face_blur_legacy_q(p: Path, face_safe: str | None, media_type: str | None = None):
    """Parses the old image paths' face_safe value (app · outbound (old name identity) · 1 (strict)) and passes it to _face_blur_legacy — unknown values give 400 (including values asking for the original)"""
    mode = _FACE_MODES.get(face_safe.lower() if isinstance(face_safe, str) else face_safe, "?")
    if mode == "?":
        return JSONResponse({"error": _i18n.t("evidence.face_safe_invalid"), "code": "bad_request"}, status_code=400)
    return _face_blur_legacy(p, media_type, mode)


review_api.FACE_BLUR = _face_blur_legacy_q                              # review-screen images follow the same rule (review_api does not know this server — it only receives the hook)


@app.get("/api/events/{ev_id}/thumb.jpg")
async def thumb(ev_id: int, face_safe: str | None = None):
    p = EVENT_DIR / f"{ev_id}.jpg"
    return await asyncio.to_thread(_face_blur_legacy_q, p, face_safe) if p.exists() else JSONResponse({"error": "no thumb"}, status_code=404)


@app.get("/api/stream")
async def stream():
    q: asyncio.Queue = asyncio.Queue()
    _subs.append(q)

    async def gen():
        try:
            yield "data: " + json.dumps({"kind": "hello"}) + "\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            _subs.remove(q)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ──────────────────── Device control · execution chain/engines · model swap (fetch_deploy) ────────────────────
import contextlib  # noqa: E402
import io  # noqa: E402
import fetch_deploy as fd  # noqa: E402
import attach_aux  # noqa: E402  (aux groups: attach approved candidates to the query npz)
import train_job  # noqa: E402  (training job state machine)
import model_registry as R  # noqa: E402

JOB = {"running": False, "kind": None, "title": "", "lines": [], "started": None, "finished": None,
       "result": None, "error": None, "command_id": None,
       # hidden fields (not sent in responses or streams): fields and lines hold the original (Korean) text, and the message ids and values live here — only GET /api/device/job renders them in the requested language.
       # _msgs = {slot path: {msg, src}} (title · error · progress.label · result.…), _line_msgs = entries at the same positions as lines (None for lines without an id). Present from creation and swapped inside _lock
       "_msgs": {}, "_line_msgs": []}
DEV = {"remote": None, "at": 0.0, "mono": None, "error": None, "ok_at": None}   # at=attempt time, ok_at=last success time   # device engine list / remote manifest cache (1 ssh, 2 minutes)


# ── Common task status envelope ───────────────────────────────────────────────────────────────
# Deploy/offline jobs (JOB, one at a time) and training jobs (file state machine, several, waiting on people) had different shapes.
# So the screen does not have to handle the two separately, the same envelope is **added on top** — existing fields stay, so the screens do not break.
TASK_STATES = ("idle", "running", "waiting_human", "done", "failed", "cancelled")


def _task(*, kind: str, id: str | None, title: str, state: str, started_at=None, finished_at=None,
          phase: str | None = None, human_wait: bool = False, error=None, result=None,
          cancellable: bool = False, detail: dict | None = None) -> dict:
    """The envelope that makes every task look the same. `detail` holds the per-kind original as is."""
    assert state in TASK_STATES, state
    return {"kind": kind, "id": id, "title": title, "state": state,
            "started_at": started_at, "finished_at": finished_at,
            "phase": phase, "human_wait": human_wait,
            "error": error, "result": result, "cancellable": cancellable,
            "detail": detail or {}}


def _job_task(j: dict | None = None, lines: list | None = None) -> dict:
    """JOB → common envelope. This is **an execution slot that runs one thing at a time**, not the job itself
    (a step of a training job also runs in this slot) — `kind="execution"`; what it runs is in `detail.runs`.
    j · lines: copies of the fields and lines rendered in the request language (GET /api/device/job) — JOB as is if absent."""
    j = JOB if j is None else j
    lines = j.get("lines") if lines is None else lines
    if j.get("running"):
        st = "running"
    elif j.get("error"):
        st = "failed"
    elif j.get("finished"):
        st = "done"
    else:
        st = "idle"
    last = (lines[-1]["msg"] if lines else None)
    return _task(kind="execution", id="execution", title=j.get("title") or "", state=st,
                 started_at=j.get("started"), finished_at=j.get("finished"),
                 phase=last, error=j.get("error"), result=j.get("result"),
                 cancellable=False,                       # the execution slot has no mid-run cancel path — do not pretend it does
                 detail={"runs": j.get("kind"), "n_lines": len(lines or [])})


def _train_task(j: dict) -> dict:
    """Training job → common envelope. Puts waiting-on-a-person and failure reasons in the same place on screen."""
    st = j.get("state")
    state = ("failed" if st == "failed" else "cancelled" if st == "cancelled"
             else "waiting_human" if st in train_job.HUMAN
             else "done" if st in getattr(train_job, "TERMINAL", ()) and st != "monitoring"
             else "running")
    f = j.get("failure") or {}
    return _task(kind="train", id=j.get("job_id"), title=_i18n.source_text(_i18n.Msg("server._train_task.title", query_id=str((j.get('spec') or {}).get('query_id', '')))).strip(),
                 state=state, started_at=j.get("created_at"), finished_at=None,
                 phase=st, human_wait=st in train_job.HUMAN,
                 error=(f.get("error") if f else None), result=(j.get("artifacts") or {}).get("gate_g1"),
                 cancellable=st not in getattr(train_job, "TERMINAL", ()),
                 detail={"rev": j.get("rev"), "failed_from": f.get("failed_from"), "retryable": f.get("retryable"),
                         "last": (j.get("history") or [{}])[-1],
                         "hold": (j.get("artifacts") or {}).get("hold"),               # current hold (A-2)
                         "hold_history": (j.get("artifacts") or {}).get("hold_history") or []})   # past hold/release grounds (including --yes)


def _job_public() -> dict:                                   # stage / cancel_requested / cancelled too · without the hidden fields (starting with _)
    return {**{k: v for k, v in JOB.items() if k != "lines" and not k.startswith("_")}, "n_lines": len(JOB["lines"]), "task": _job_task()}


def _side_entry(m, text):
    """Sentence (Msg) → hidden-field entry {msg: id and values, src: fingerprint of the text at that slot}. None for plain text — on read, only slots whose fingerprint matches are rendered in the requested language (i18n.show)."""
    return ({"msg": m.as_dict(), "src": _i18n.text_digest(text), **({} if _i18n.DEFAULT == _i18n.KO else {"lang": _i18n.DEFAULT})}   # the language it was written in, as keep() says
            if isinstance(m, _i18n.Msg) and isinstance(text, str) else None)


def _side_with(box, path: str, m, text) -> dict:
    """A new copy of the hidden fields — the path slot set to m's entry (for plain text the slot is removed: so an id left earlier does not override the new text). The field is swapped (so a copy taken outside the lock does not change)."""
    out = {k: v for k, v in (box or {}).items() if k != path}
    ent = _side_entry(m, text)
    if ent is not None:
        out[path] = ent
    return out


def _msg_paths(prefix: str, obj) -> dict:
    """For every sentence (Msg) in the data, 'slot path → hidden-field entry' (paths in i18n.show's form — dot-joined keys · list indexes). Anything under a key containing a dot cannot be addressed and is skipped (that slot stays original text)."""
    out, stack = {}, [(prefix, obj)]
    while stack:
        path, o = stack.pop()
        if isinstance(o, _i18n.Msg):
            out[path] = _side_entry(o, _i18n.source_text(o))
        elif isinstance(o, dict):
            stack.extend((f"{path}.{k}", v) for k, v in o.items() if isinstance(k, str) and k and "." not in k)
        elif isinstance(o, (list, tuple)):
            stack.extend((f"{path}.{i}", v) for i, v in enumerate(o))
    return out


def _side_result(box, res) -> dict:
    """Hidden fields of the job result — removes the previous result.… entries and adds one per sentence in this result (the result field holds a copy of the original text)."""
    out = {k: v for k, v in (box or {}).items() if k != "result" and not k.startswith("result.")}
    out.update(_msg_paths("result", res))
    return out


def _job_line(msg):
    """One job log line. For a sentence (Msg), the line gets the original (Korean) text and the id and values go in the hidden line at the same position (_line_msgs) — only GET /api/device/job renders it in the request language.
    Streams · old screens · the installer see the original text, as now."""
    m = msg if isinstance(msg, _i18n.Msg) else None
    line = {"t": time.strftime("%H:%M:%S"), "msg": (_i18n.source_text(m) if m is not None else str(msg)).rstrip()}
    if not line["msg"]:
        return
    ent = _side_entry(m, line["msg"])
    with _lock:
        if len(JOB["_line_msgs"]) != len(JOB["lines"]):             # if someone added lines separately (tests etc.), realign the positions — pair from the front like the reader (_job_shown); if short, leave the end empty
            JOB["_line_msgs"] = (JOB["_line_msgs"] + [None] * len(JOB["lines"]))[:len(JOB["lines"])]
        JOB["lines"].append(line)
        JOB["_line_msgs"].append(ent)
        del JOB["lines"][:-500]
        del JOB["_line_msgs"][:-500]
    _broadcast("job", {"job": _job_public(), "line": line})


def _line_shown(line: dict, ent) -> dict:
    """One job line → a copy in the request language. Only when the stored number still resolves and the line's text is unchanged since it was stored (fingerprint) — otherwise the line as is."""
    try:
        m = _i18n.stored(ent.get("msg")) if isinstance(ent, dict) else None
        if m is None or not isinstance(line.get("msg"), str) or ent.get("src") != _i18n.text_digest(line["msg"]):
            return line
        text = m.text().rstrip()
    except Exception:                                            # noqa: BLE001 — so one tampered entry does not break the whole response (that line stays original)
        return line
    return {**line, "msg": text} if text.strip() else line


def _job_shown(job: dict, lines: list, side: dict, line_side: list) -> dict:
    """The request-language copy for GET /api/device/job (called only when the language is not Korean). Fields and lines hold the original (Korean) and the ids and values are in the hidden fields —
    only slots with a matching fingerprint are changed, and job.task is rebuilt from the changed fields and lines. Slots that cannot be translated (text without an id · changed text · broken entries) stay original."""
    shown = [_line_shown(ln, line_side[i] if i < len(line_side) else None) for i, ln in enumerate(lines)]
    view = job
    if side:
        try:
            view = _i18n.show({**job, _i18n.SIDE: side})
        except Exception:                                        # noqa: BLE001 — e.g. a result that cannot round-trip through JSON: the field stays original
            view = job
    return {"job": {**view, "task": _job_task(view, shown)}, "lines": shown}


def _sub(m, mark: str = ""):
    """An indented job log line ('   …' · '   ⚠ …') — for a sentence, the sentence with the indent and mark prefixed (language files hold no indentation); for plain text, the text"""
    head = "   " + (f"{mark} " if mark else "")
    return _i18n.joined([head, m], "") if isinstance(m, _i18n.Msg) else head + str(m)


def _exc_msg(e):
    """The sentence carried by an error (.msg) — only when its original matches the error text (str(e)) character for character. Otherwise None (plain text — so the Korean in the job's last line and the receipt stays unchanged)."""
    m = _i18n.msg_of(e)
    return m if m is not None and _i18n.source_text(m) == str(e) else None


def _cancel_msgs(e) -> tuple:
    """Cancel at a stage boundary (fd.DeployCancelled) → (error sentence for the job field, error sentence for the receipt). Only when its text is the sentence fetch_deploy builds ("cancelled before the {stage} stage", in the server's language) character for character — otherwise None (plain text)."""
    stage = getattr(e, "stage", None)
    if not isinstance(stage, str):
        return None, None
    job_m, rec_m = _i18n.Msg("device_job.cancelled", stage=str(stage)), _i18n.Msg("device_job.cancelled_before", stage=str(stage))
    same = _i18n.source_text(rec_m) == str(e)
    return (job_m if same else None), (rec_m if same else None)


class _Tee(io.TextIOBase):
    """Sends the job thread's print to both the real stdout and the job log — fetch_deploy prints candidate lists and progress"""

    def __init__(self, real):
        self.real, self.buf = real, ""

    def write(self, s):
        self.real.write(s)
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            _job_line(line)
        return len(s)

    def flush(self):
        self.real.flush()


def _start_job(kind: str, title, target, *args, cmd_id: str | None = None) -> bool:
    """Runs a device job in the background. With `cmd_id`, **the command record is closed when the job ends** —
    long work answers `202 in_progress` at once and is tracked with the same result-lookup contract.
    title · the result the job returned · errors (.msg) are plain text or sentences (Msg) — the fields get the original (Korean) text, the id and values go in the hidden fields."""
    title_text = _i18n.source_text(title)
    with _lock:
        if JOB["running"]:
            return False
        JOB.update({"running": True, "kind": kind, "title": title_text, "lines": [], "result": None, "error": None,
                    "started": time.strftime("%Y-%m-%d %H:%M:%S"), "finished": None, "command_id": cmd_id,
                    "cancel_requested": False, "cancelled": False, "stage": None,    # cancellation is checked only at stage boundaries
                    "progress": None,                                                # download progress (local LLM install)
                    "_msgs": _side_with({}, "title", title, title_text), "_line_msgs": []})
    _broadcast("job", {"job": _job_public()})

    def run():
        exc = raw = err_m = None
        try:
            res = raw = target(*args)
            with _lock:
                JOB["result"] = _i18n.resolve_source(res) if _i18n.has_msg(res) else res
                JOB["_msgs"] = _side_result(JOB["_msgs"], res)
        except fd.DeployCancelled as e:          # cancellation seen at a stage boundary — partial outputs remain and nothing was recorded (card, manifest)
            exc = e
            err_m = _cancel_msgs(e)[0]
            text = _i18n.source_text(err_m) if err_m is not None else _i18n.source_text(_i18n.Msg("server._start_job.cancelled", error=str(e)))   # in Korean the same text either way
            with _lock:
                JOB["cancelled"], JOB["error"] = True, text
                JOB["_msgs"] = _side_with(JOB["_msgs"], "error", err_m, text)
        except SystemExit as e:                  # fetch_deploy raises gate refusals, no candidates, etc. as SystemExit
            exc = e
            text, err_m = str(e) or _i18n.source_text(_i18n.Msg("device_job.aborted")), _exc_msg(e) if str(e) else _i18n.Msg("device_job.aborted")
            with _lock:
                JOB["error"] = text
                JOB["_msgs"] = _side_with(JOB["_msgs"], "error", err_m, text)
        except Exception as e:
            exc = e
            m = _exc_msg(e)
            text, err_m = f"{type(e).__name__}: {e}", _i18n.joined([type(e).__name__, m], ": ") if m is not None else None
            with _lock:
                JOB["error"] = text
                JOB["_msgs"] = _side_with(JOB["_msgs"], "error", err_m, text)
        finally:
            with _lock:
                JOB["running"], JOB["finished"] = False, time.strftime("%Y-%m-%d %H:%M:%S")
                err, res = JOB["error"], JOB["result"]
            DEV["at"], DEV["mono"] = 0.0, None   # invalidate the engine list cache
            _job_line(_i18n.Msg("device_job.finished_ok") if not err else _i18n.Msg("device_job.finished_failed", error=err_m) if err_m is not None
                      else _i18n.source_text(_i18n.Msg("device_job.finished_failed", error=str(err))))          # error text without an id keeps the original (Korean) template (Korean text is not put into another language's template)
            oplog.log("llm_cv", "device_job_done", job_kind=kind, title=title_text, error=err, result=res,
                      command_id=cmd_id)
            if cmd_id:
                # A refusal before saving and 'unknown whether saved' are not merged. Transfer, manifest save, runner restart and
                # observed application are not lumped into one success either — success here means **save completed**.
                if exc is None:
                    _cmd_finish(cmd_id, "done", True,
                                result={"ok": True, "kind": kind, "command_id": cmd_id, "result": raw,
                                        "saved_revision": _config_rev(),
                                        "note": _i18n.Msg("server._start_job.saved_note")})
                elif isinstance(exc, fd.DeployCancelled):
                    _cmd_finish(cmd_id, "cancelled", False, error=_cancel_msgs(exc)[1] or str(exc), retryable=True,
                                result={"ok": False, "kind": kind, "command_id": cmd_id, "cancelled_at_stage": getattr(exc, "stage", None),
                                        "partial": getattr(exc, "partial", None),
                                        "note": _i18n.Msg("server._start_job.cancelled_note")})
                elif isinstance(exc, fd.StaleConfig):
                    _cmd_finish(cmd_id, "rejected", False, error=str(exc), retryable=True)
                elif isinstance(exc, SystemExit):
                    _cmd_finish(cmd_id, "rejected", False, error=err_m or str(exc) or _i18n.Msg("device_job.aborted"), retryable=False)
                else:
                    det = getattr(exc, "detail", None)              # structured failure (local LLM install: failed stage, whether the previous model was restored, the actually active model)
                    _cmd_finish(cmd_id, "failed", det.get("saved", "unknown") if isinstance(det, dict) else "unknown", error=err_m if err_m is not None else err, retryable=False,
                                result={"ok": False, "kind": kind, "command_id": cmd_id, **det} if isinstance(det, dict) else None)
            _broadcast("job", {"job": _job_public(), "done": True})
    # runs in an empty context — does not inherit the request's language (context variable), whatever the Python version: the text the job builds and the interpretation-check prompt are always the original (Korean)
    threading.Thread(target=contextvars.Context().run, args=(run,), daemon=True).start()
    return True


def _job_cancel_check(stage: str):
    """Called by fetch_deploy at every stage boundary. True if a cancel was requested (the deploy code exits via DeployCancelled).
    "commit" is special: inside the same lock it first checks for an already accepted cancel and enters commit **only if there is none** —
    cancel requests after entering are blocked by the API with 409. If there is one, stage stays at record and True is returned so nothing is recorded.
    Shared by deploy jobs and local LLM install jobs."""
    with _lock:
        want = bool(JOB.get("cancel_requested"))
        if stage == "commit":
            if not want:
                JOB["stage"] = "commit"
        else:
            JOB["stage"] = stage
    _broadcast("job", {"job": _job_public()})
    return want


def _deploy_job(body: dict) -> dict:
    layer = body.get("layer") or "matcher"
    if layer not in fd.LAYERS:
        raise SystemExit(_i18n.source_text(_i18n.Msg("server._deploy_job.no_layer", layer=str(layer))))
    dry = bool(body.get("dry_run"))
    if not dry and fd.LAYERS[layer].get("type") == "llm":
        _job_line(_i18n.Msg("server._deploy_job.edge_llm_keeps_runner"))
    elif not dry:                                # a TRT build needs free GPU memory (cannot coexist with the runner)
        orch.stop_remote_search(CFG.jetson)
        with _lock:
            had = bool(STATE["search"] and STATE["search"]["status"] in ("deploying", "running"))
        if had:
            _set_status("stopped", _i18n.source_text(_i18n.Msg("server._deploy_job.runner_stopped_for_swap")), code="search_stopped_model_swap")
        _job_line(_i18n.Msg("server._deploy_job.runner_stopped_for_build"))
    _rk = f"job:deploy:{time.time():.0f}"
    if not dry:
        _res_begin(_rk, note=f"deploy {layer}")                # device resources during build, transfer and verification
    _build_res = None
    _cancel_check = _job_cancel_check
    try:
        with contextlib.redirect_stdout(_Tee(sys.stdout)):
            res = fd.deploy(body.get("request") or None, pick_id=body.get("pick") or None, host=CFG.jetson,
                            local_only=CFG.local_only, dry_run=dry, layer=layer, card_id=body.get("card") or None,
                            rebuild=bool(body.get("rebuild")),
                            expected_revision=body.get("expected_revision"), cancel_check=_cancel_check)
    finally:
        if not dry:
            _build_res = _res_end(_rk)
    if _build_res and (res.get("card") or {}).get("card_id"):
        try:                                                   # record build-phase resources on the card — per device
            R.update_card(res["card"]["card_id"], lambda c: c.setdefault("verified", {}).setdefault(fd.DEVICE, {}).update(build_resources=_build_res))
        except Exception as e:                                 # noqa: BLE001
            _job_line(_i18n.Msg("server._deploy_job.build_resources_failed", error_type=str(type(e).__name__), error=str(e)))
    out = {"layer": layer, "hf_id": res["pick"]["hf_id"], "reason": res["pick"].get("reason"), "dry_run": dry,
           **({k: res.get(k) for k in ("file", "size_mb", "params", "memory") if k in res}),   # edge_llm: file, applied values, memory headroom
           **({"build_resources": _build_res} if _build_res else {}),
           "verified": res.get("verified"), "engine": str(res.get("engine") or "")}
    note = None
    if not dry and layer == "edge_llm":
        note = None                                            # the sLLM swap was already applied by restarting llama-server — runner and query unchanged
        _job_line(_i18n.Msg("server._deploy_job.edge_llm_applied", file=str(res.get('file')), tokens_per_s=str((res.get('verified') or {}).get('tokens_per_s'))))
    elif not dry and layer in ("matcher", "verifier"):
        note = _i18n.source_text(_i18n.Msg("server._deploy_job.attribute_model_changed"))
    elif not dry and layer == "detector":
        # A detector swap can also invalidate the query: an open-vocabulary detector searches with the **detection sentences** carried in the query.
        # Say so only when the current query really cannot run — asking for a recompile even on a same-family swap turns the notice into noise.
        with _lock:
            qid = (STATE["search"] or {}).get("query_id")
        if qid:
            why = query_detector_mismatch(QUERY_DIR / f"query_{qid}.npz")
            if why:
                note = _i18n.source_text(_i18n.Msg("server._deploy_job.detector_changed", why=str(why)))
    if note:
        with _lock:
            if STATE["search"]:
                STATE["search"]["note"] = note
        _broadcast("state", {"search": _search_public()})
        _job_line(note)
    return out


def _chain_info(man: dict | None = None) -> dict:
    """Chain summary. With `man`, computes from that read — so the configuration items in one response do not come from different reads.
    Without it, reads now (compatibility with old callers)."""
    man = man if man is not None else R.load_manifest(fd.DEVICE)
    rows = []
    for n in R.manifest_chain(man):
        L = man["layers"][n]
        card = (R.load(L["card_id"]) if L.get("card_id") else None) or \
               (R.load(R.card_id_for("hf", L["hf_id"])) if L.get("hf_id") else None) or {}
        ver = (card.get("verified") or {}).get(fd.DEVICE) or {}
        rows.append({"name": n, "type": R.layer_type(n, L), "when": L.get("when", "always"),
                     "model": L.get("hf_id") or L.get("card_id"), "card_id": L.get("card_id"), "engine": L.get("engine"),
                     "license": card.get("license"), "tier": card.get("license_tier"), "role": L.get("role"),
                     "input": L.get("input_hw") or L.get("image_size"), "targets": L.get("targets"),
                     "combine": L.get("combine"), "reason": L.get("reason"),
                     "enabled": R.layer_enabled(L), "base": n == R.base_layer(man), "target_types": L.get("target_types"),
                     "compat": ({k: (card["compat"] or {}).get(k) for k in ("ok", "warnings", "date")} if card.get("compat") else None),
                     "verified": {k: ver.get(k) for k in ("cosine", "det_agreement", "latency_ms", "date", "mode")
                                  if ver.get(k) is not None}})
    return {"device": man.get("device"), "updated_at": man.get("updated_at"), "chain": rows,
            "layers": man.get("layers", {}), "chain_names": R.manifest_chain(man),
            "history": (man.get("history") or [])[-5:]}


@app.get("/api/device/base_options")
async def api_base_options(refresh: int = 0):
    """**Base detector (layer#1) options**: the user chooses what to use as the base.
    Compares, on facts only, the registered cards that can take the detection slot — fixed classes or sentence detection, latency measured on this device,
    whether the engine already exists so it can be switched right away, which pack targets it can produce. The switch itself is done by the existing POST /api/device/deploy."""
    if not CFG.no_edge and (refresh or _stale(DEV["mono"], 120)):
        try:
            DEV["remote"] = await asyncio.to_thread(orch.list_engines, CFG.jetson)
            DEV["error"] = None; DEV["ok_at"] = time.time()
        except Exception as e:                                 # noqa: BLE001
            DEV["error"] = f"{type(e).__name__}: {e}"
        DEV["at"], DEV["mono"] = time.time(), time.monotonic()
    man = R.load_manifest(fd.DEVICE)
    layers = man.get("layers") or {}
    cur = {n: {"card_id": layers[n].get("card_id"), "hf_id": layers[n].get("hf_id"), "open_vocab": bool(layers[n].get("open_vocab"))}
           for n in ("detector", "detector2") if layers.get(n)}
    remote = DEV["remote"] or {}
    on_dev = {e["name"] for e in remote["engines"]} if isinstance(remote.get("engines"), list) and not CFG.no_edge else None
    adapters = R.runtime_adapters()
    opts = []
    for c in R.list_cards():
        ad = adapters.get(c.get("family") or "") or {}
        roles = tuple(ad.get("roles") or ((ad["role"],) if ad.get("role") else ()))
        if "detect" not in roles or (c.get("license_tier") or "") != "production":
            continue
        why = fd.defect_reason(c)
        open_vocab = bool(ad.get("open_vocab"))
        classes = c.get("classes") or []
        ver = (c.get("verified") or {}).get(fd.DEVICE) or {}
        lat = ver.get("latency_ms")
        fps = round(1000.0 / lat, 1) if lat else None
        eng = (c.get("engines") or {}).get(fd.ENGINE_KEY)
        has = None if on_dev is None else bool(eng and eng in on_dev)
        covers = [] if open_vocab else sorted(fd.targets_for_classes(classes))
        in_chain = [n for n, v in cur.items() if c["card_id"] == v.get("card_id") or (c.get("hf_id") and c.get("hf_id") == v.get("hf_id"))]
        rfps = ver.get("runner_fps")                            # value measured with the real runner (only if present) — closer to what users experience than the detector-only figure
        speed = (_i18n.t("server.api_base_options.speed", latency_ms=f"{lat:.0f}", fps=str(fps)) if lat else _i18n.t("server.api_base_options.speed_unmeasured")) + (_i18n.t("server.api_base_options.speed_runner", fps=str(rfps)) if rfps else "")
        tradeoff = (_i18n.t("server.api_base_options.tradeoff_open_vocab", speed=str(speed)) if open_vocab else
                    _i18n.t("server.api_base_options.tradeoff_fixed", classes=str(len(classes)), targets=str(covers or _i18n.t("server.api_base_options.no_targets")), speed=str(speed)))
        opts.append({"card_id": c["card_id"], "name": c.get("hf_id") or c.get("name"), "family": c.get("family"), "source": c.get("source"),
                     "open_vocab": open_vocab, "classes": len(classes), "covers_targets": (_i18n.t("server.api_base_options.covers_any") if open_vocab else covers),
                     "latency_ms": lat, "est_fps_detector_only": fps, "runner_fps_observed": rfps,
                     "runner_fps_note": ver.get("runner_fps_note"), "verified_on_device": bool(ver),
                     "engine": eng, "engine_on_device": has,
                     "switch_cost": (_i18n.t("server.api_base_options.switch_engine_present") if has else _i18n.t("server.api_base_options.switch_build_needed") if has is False
                                     else _i18n.t("server.api_base_options.switch_unknown")),
                     "selectable": why is None, "blocked_reason": why,
                     "in_chain_as": in_chain, "current_base": "detector" in in_chain, "tradeoff": tradeoff,
                     "switch": {"method": "POST", "path": "/api/device/deploy", "body": {"layer": "detector", "card": c["card_id"]}}})
    opts.sort(key=lambda o: (not o["current_base"], not o["selectable"], o["engine_on_device"] is not True, o["latency_ms"] or 1e9))
    return {"device": fd.DEVICE, "observed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "current": cur, "options": opts,
            "engines_observed": on_dev is not None, "device_error": DEV.get("error"),
            "note": _i18n.t("server.api_base_options.note"),
            "how": _i18n.t("server.api_base_options.how", id="{id}")}   # {id} is literal text in the hint (the path pattern), not a value


@app.get("/api/device")
async def api_device(refresh: int = 0):
    if refresh or _stale(DEV["mono"], 120):
        try:
            DEV["remote"] = await asyncio.to_thread(orch.list_engines, CFG.jetson)
            DEV["error"] = None; DEV["ok_at"] = time.time()
        except Exception as e:
            DEV["error"] = f"{type(e).__name__}: {e}"
        DEV["at"], DEV["mono"] = time.time(), time.monotonic()
    chain = _chain_info()
    remote = DEV["remote"] or {}
    rm = remote.get("manifest") or {}
    synced = bool(rm) and rm.get("layers") == chain["layers"] and R.manifest_chain(rm) == chain["chain_names"]
    with _lock:
        lines = list(JOB["lines"][-300:])
    return {"device": MON["device"], "chain": chain, "remote": remote, "remote_error": DEV["error"],
            "manifest_synced": synced, "job": _job_public(), "lines": lines, "search": _search_public(),
            "layers_available": {k: v["role"] for k, v in fd.LAYERS.items()},
            # which model families can be attached + which adapter each current layer runs on
            "adapters": {"supported": model_adapters.supported(),
                         "layers": {n: ({"family": "gguf", "unsupported": None, "kind": "llm", "runtime": "llama-server"} if (L.get("type") or "") == "llm"
                                        else {"family": model_adapters.family_of(L),
                                              "unsupported": model_adapters.unsupported_reason(
                                                  L, "detect" if (L.get("type") or "") == "detect" else "attribute")})
                                    for n, L in (chain.get("layers") or {}).items()}},
            # card summary: keeps the existing 7 fields + adapter·targets·known_limits.
            # for adapter, **field not provided (old server)** and **explicit null (no adapter found)** mean different things.
            "cards": [{"card_id": c["card_id"], "source": c["source"], "family": c.get("family"), "task": c.get("task"),
                       "tier": c.get("license_tier"), "license": c.get("license"),
                       "compat_ok": (c.get("compat") or {}).get("ok"),
                       "adapter": c.get("adapter"), "targets": c.get("targets"),
                       "known_limits": list(c.get("known_limits") or [])} for c in R.list_cards()],
            "cards_note": _i18n.t("server.api_device.cards_note"),
            "edge": CFG.jetson}


@app.get("/api/device/config")
async def api_device_config():
    """Configuration changes in one place: **requested configuration / actually applied configuration / previous configurations that can be restored**.
    'Applied' has two steps — ① is the manifest on the device (`manifest_synced`) ② is the runner up with that configuration (`runner`).
    The two are not lumped together. A state where only the manifest changed and the runner still runs the old configuration really happens."""
    man_now = R.load_manifest(fd.DEVICE)                       # every configuration item in this response comes from **this single read**
    chain = _chain_info(man_now)
    remote = DEV["remote"] or {}
    rm = remote.get("manifest") or {}
    synced = bool(rm) and rm.get("layers") == chain["layers"] and R.manifest_chain(rm) == chain["chain_names"]
    cur_q = (STATE["search"] or {}).get("query_id")
    runner_stale = bool(RUNNER["query_id"] and cur_q and RUNNER["query_id"] != cur_q)
    # configuration revision: hash of the manifest content. The same **content**, not the same file time, means the same configuration.
    cfg_rev = _config_rev(man_now)
    dev_rev = _config_rev(rm) if rm else None
    # runner state: use only what the device agent reported. Without an observation, **unknown rather than a guess**.
    dev_mon = MON.get("device") or {}
    dev_age = _since(MON.get("device_mono")) if dev_mon else None
    fresh = dev_age is not None and dev_age < 120
    runner_state = ("running" if dev_mon.get("runner") else "stopped") if fresh else "unknown"
    restart_needed = bool(runner_state == "running" and (runner_stale or (dev_rev and dev_rev != RUNNER.get("config_rev"))))
    return {
        "requested": {"chain": chain["chain_names"], "layers": {n: {"card_id": L.get("card_id"), "hf_id": L.get("hf_id"),
                                                                   "engine": L.get("engine"), "enabled": R.layer_enabled(L)}
                                                               for n, L in (chain["layers"] or {}).items()},
                      "query_id": cur_q, "aux_mode": CFG.riding_aux, "revision": cfg_rev,
                      "source": _i18n.t("server.api_device_config.requested_source")},
        "applied": {"manifest_on_device": (rm.get("chain") if rm else None),
                    "manifest_synced": synced, "revision": dev_rev,
                    # DEV.at is the **attempt** time, not the 'last successful apply time'. The three are given separately.
                    "device_query": {"error": DEV.get("error"),
                                     "attempted_at": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(DEV["at"])) if DEV["at"] else None),
                                     "succeeded_at": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(DEV["ok_at"])) if DEV.get("ok_at") else None),
                                     "stale": bool(DEV.get("error")) or not DEV.get("ok_at"),
                                     "note": _i18n.t("server.api_device_config.device_query_note")},
                    "runner_state": runner_state,          # running | stopped | unknown (no guessing without an observation)
                    "runner_state_observed_at": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(dev_mon["received_at"]))
                                                 if dev_mon.get("received_at") else None),
                    "restart_needed": restart_needed,
                    "runner": {"query_id": RUNNER["query_id"], "aux_mode": RUNNER["aux_mode"],
                               "started_at": RUNNER["started_at"], "channels": RUNNER["channels"], "generation": RUNNER["gen"],
                               "config_rev": RUNNER.get("config_rev")},
                    "runner_stale": runner_stale,
                    "source": _i18n.t("server.api_device_config.applied_source"),
                    "note": _i18n.t("server.api_device_config.applied_note")},
        # For each restore candidate, the **expected changes before saving** are computed from the same manifest read and attached. expected_revision is
        # that read's revision, so it is bound to the lookup time — if the revision or candidate token differs at run time, the server asks for a recheck.
        "revertible": [{**r, "expected_revision": cfg_rev} for r in fd.restorable(man_now, with_changes=True)],
        "in_sync": bool(synced and not runner_stale),
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": _i18n.t("server.api_device_config.note"),
    }


# command_id → processing record. **In progress, success, refusal and failure are all recorded**.
#   in_progress  received and not finished yet — a second request for the same command is blocked here
#   done         finished through saving (saved=True)
#   rejected     refused **before** saving (saved=False) — the device is unchanged
#   failed       an exception in the save path (saved="unknown") — the server cannot confirm whether it was saved
# Records live in process memory. If the server restarts or an old record is pushed out, that command becomes **unknown**,
# and lookups do not turn 'no record' into 'not executed'.
COMMANDS = {}
CMD_KEEP = 200                                             # number of finished records kept (in-progress ones are not counted)
CMD_STATE = {"started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "evicted": 0}
CMD_NOTE = _i18n.t("command.record_note")                   # rendered once at import, in the source language (Korean) — the notes that append it stay in that language


# per action, the body fields that decide 'is this the same command'
CMD_FIELDS = {
    "restore_layer": ("name", "candidate_token", "expected_revision"),
    "remove_layer": ("name", "expected_revision"),
    "set_layer": ("name", "enabled", "base", "target_types", "expected_revision"),
    "deploy": ("layer", "request", "pick", "card", "dry_run", "rebuild", "expected_revision", "expected_server_instance_id"),   # server identity is also part of the fingerprint and receipt
    "promote": ("card_id", "to", "demote", "by", "expected_revision", "profile", "gate_g1", "gate_g2",
                "baseline", "note", "reason"),                 # every field used in saving is part of the fingerprint
    "register_model": ("source", "name", "source_ref", "declared", "prepare_token", "on_exists", "artifact_id"),
    "search_start": ("request", "domain", "domain_version", "source", "source_id", "source_kind", "max_persons", "conf_a", "min_person_h", "max_fps", "idle_fps", "exclude_self_body",
                     "report_max_per_hour", "summary_every_min", "calibrate",                        # the report-cap, summary and calibration options are part of the fingerprint too
                     "expected_generation", "llm", "preview_token", "expected_revision", "expected_llm_revision"),
    "search_stop": ("expected_generation",),                   # stop also gets resend and generation protection
    "register_domain": ("draft", "draft_token", "on_exists"),
    "sllm_prepare": ("target", "purpose", "expected_policy_revision"),
    "local_llm_install": ("model", "apply", "check", "force", "vision", "expected_server_instance_id", "expected_target"),   # local LLM helper
    "local_llm_remove": ("model", "expected_server_instance_id", "expected_target"),
}


def _cmd_sig(kind: str, b: dict) -> str:
    """Command fingerprint = **action kind + device + the body fields that define that action**.
    The kind is included because, with the contract widened beyond rollback, the same command_id can be used for different actions —
    reusing each other's records then would answer 'done' for something never done."""
    import hashlib
    payload = {"kind": kind, "device": fd.DEVICE, **{k: b.get(k) for k in CMD_FIELDS[kind]}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:12]


def _cmd_begin(kind: str, b: dict):
    """Reserves the command **before the first await**. Returns `(command_id, response to return early or None)`.

    There must be no await between the check and the reservation so that two requests cannot both see the same 'unregistered' — hence it is synchronous.
    Without `command_id`, there is no reservation or record (compatibility with old callers). In that case the absence of duplicate protection
    is shown by `command_tracked: false` in the response — it does not silently pretend otherwise."""
    cid = (b.get("command_id") or "").strip() or None
    if not cid:
        return None, None
    prev = COMMANDS.get(cid)
    prev = dict(prev) if prev else None                          # a copy taken at once — so the record checked for in-progress and the receipt returned are from the same moment (resend of the same command, second check — no torn read)
    if prev:
        if prev["body_sig"] != _cmd_sig(kind, b):
            return cid, JSONResponse({"error": _i18n.t("command.same_id_other_command", command_id=str(cid)), "command_id": cid,
                                      "state": prev["state"], "kind": prev.get("kind")}, status_code=409)
        if prev["state"] == "in_progress":
            return cid, JSONResponse({**_cmd_view(cid, prev),
                                      "note": _i18n.text_of(_i18n.sentences(_i18n.Msg("command.in_progress_replay", path=f"GET /api/device/command/{cid}"),
                                                                            _i18n.Msg("command.record_note")))},
                                     status_code=202)
        # a finished command — the record as is, **with the same HTTP code as the first time**. Giving 200 to a resend of a refusal
        # could make the app read it as success.
        return cid, JSONResponse(_cmd_view(cid, prev), status_code=prev.get("code") or 200)
    COMMANDS[cid] = {"body_sig": _cmd_sig(kind, b), "kind": kind, "state": "in_progress", "saved": False,
                     "retryable": None, "result": None, "error": None, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                     # the lookup receipt carries 'which server received what' — exactly the fields used for the fingerprint
                     "server_instance_id": SERVER_INFO["instance_id"], "request": {k: b.get(k) for k in CMD_FIELDS[kind] if k in b},
                     "_msgs": {}}                                # hidden field: sentence ids and values inside error · result — the lookup (_cmd_view) renders them in the request language
    return cid, None


def _cmd_view(cid: str, c: dict) -> dict:
    """One record in response shape. If there is a result it is spread out; otherwise only the state is given.
    The record's text is the original (Korean) — if the requested language differs, a copy rendered from the hidden field (_msgs) numbers is spread out (only slots with matching fingerprints, all kinds).
    Text stored without an id (refusal reasons not yet translated for some kinds, etc.) stays original."""
    c = dict(c)                                                  # a copy taken at once — so fields are not read one by one while the job thread is finishing the record (_cmd_finish's update)
    side = c.get("_msgs")
    if side and _i18n.current() != _i18n.DEFAULT:
        try:
            c = {**c, **_i18n.show({"error": c.get("error"), "result": c.get("result"), _i18n.SIDE: side})}
        except Exception:                                        # noqa: BLE001 — a result that cannot round-trip through JSON: original as is
            pass
    v = {"command_id": cid, "kind": c.get("kind"), "state": c["state"], "saved": c["saved"], "known": True,
         "at": c["at"], "done_at": c.get("done_at"), "replayed": True, "note": _i18n.t("command.record_note"),
         "server_instance_id": c.get("server_instance_id"), "fingerprint": c.get("body_sig"), "request": c.get("request")}
    if c.get("result"):
        v = {**c["result"], **v}
    if c.get("error"):
        v["error"] = c["error"]
    if c.get("retryable") is not None:
        v["retryable"] = c["retryable"]
    return v


def _cmd_finish(cid: str | None, state: str, saved, result: dict | None = None, error=None,
                retryable: bool | None = None, code: int | None = None):
    """Moves an in-progress record to its end state and prunes only finished records, oldest first (in-progress ones are never pushed out).

    `retryable` is not derived from the state but set by the caller — even for the same `rejected`, 'the configuration changed, just
    check again' and 'the layer does not exist (resending gives the same)' must be handled differently by the app.
    Sentences (Msg) inside error · result are written as original (Korean) text, and the ids and values go in the record's hidden field (_msgs) — lookups render them in the requested language."""
    if not cid or cid not in COMMANDS:
        return
    if retryable is None:
        retryable = False if state in ("failed", "done") else None
    text = _i18n.source_text(error) if isinstance(error, _i18n.Msg) else error
    side = _side_with({}, "error", error, text)
    if result is not None and _i18n.has_msg(result):
        side.update(_msg_paths("result", result))
        result = _i18n.resolve_source(result)
    COMMANDS[cid].update({"state": state, "saved": saved, "result": result, "error": text,
                          "retryable": retryable, "code": code or (200 if state == "done" else 500),
                          "done_at": time.strftime("%Y-%m-%d %H:%M:%S"), "_msgs": side})
    fin = [k for k, v in list(COMMANDS.items()) if v["state"] != "in_progress"]      # on a copy — iterating while another thread adds or removes entries raises RuntimeError
    for k in fin[:-CMD_KEEP]:
        COMMANDS.pop(k, None); CMD_STATE["evicted"] += 1


@app.get("/api/device/command/{command_id}")
async def api_command_result(command_id: str):
    """Reads a command's processing record — for when the response was lost.
    With no record it is 404, but that means **'unknown'**, not 'not executed'."""
    c = COMMANDS.get(command_id)
    if not c:
        return JSONResponse({"command_id": command_id, "state": "unknown", "known": False, "saved": "unknown",
                             "retryable": False, "server_started_at": CMD_STATE["started_at"],
                             "evicted": CMD_STATE["evicted"],
                             "error": _i18n.t("command.no_record", command_id=str(command_id)),
                             "note": _i18n.t("command.record_note")}, status_code=404)
    return _cmd_view(command_id, c)


@app.post("/api/device/restore_layer")
async def api_restore_layer(req: Request):
    """Restores a layer to a previous configuration. Restores only after confirming that the device really has that engine.

    **A rollback restores more than the engine** — layer settings such as `enabled`·`when`·`combine` and the chain order
    go back to that state too. The response's `changes` tells what changes along with it."""
    if CFG.no_edge:
        return JSONResponse({"error": _i18n.t("server.api_restore_layer.sample_mode")}, status_code=501)
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    name = (b.get("name") or "").strip()
    if not name:
        return JSONResponse({"error": _i18n.t("server.api_restore_layer.name_required")}, status_code=400)
    cmd_id, early = _cmd_begin("restore_layer", b)              # reserve before the first await
    if early is not None:
        return early
    try:
        before = R.load_manifest(fd.DEVICE)
        # The engine check happens **at run time**. A failed lookup, an unchecked list and an empty list are all 'check failed'
        # and are refused before saving. This removes the path that skipped the check by passing the cache's empty value as None.
        try:
            remote = await asyncio.to_thread(orch.list_engines, CFG.jetson)
        except Exception as e:                                 # noqa: BLE001
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_restore_layer.engines_unreadable", error_type=str(type(e).__name__), error=str(e)), 503)
        raw = (remote or {}).get("engines")
        if raw is None:
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_restore_layer.engines_unchecked"), 503)
        eng = [e.get("name") or e for e in raw]
        if not eng:
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_restore_layer.no_engines"),
                               409, retryable=False)
        # The revision check and the save happen under **one lock** inside restore_layer. Passing a value read here in advance
        # for comparison would miss changes between the read and the save — current_revision is passed only for notification.
        try:
            man = await asyncio.to_thread(fd.restore_layer, name, CFG.jetson, eng,
                                          candidate_token=b.get("candidate_token"),
                                          expected_revision=b.get("expected_revision"),
                                          current_revision=_config_rev())
        except fd.StaleConfig as e:                            # the configuration or candidates changed — just check again
            return _cmd_reject(cmd_id, str(e), 409, recheck=True)
        except SystemExit as e:                                # the request is invalid — resending the same content gives the same result
            return _cmd_reject(cmd_id, str(e), 409, retryable=False)
        except Exception as e:                                 # noqa: BLE001 — cannot confirm whether it was saved
            return _cmd_failed(cmd_id, e, _i18n.t("server.api_restore_layer.what"))
        DEV["at"], DEV["mono"] = 0.0, None                     # recheck the device on the next lookup
        llm_applied = None
        if (man["layers"].get(name) or {}).get("type") == "llm":   # the sLLM is applied by restarting llama-server, not the runner — outside the lock, up to 3 minutes
            try:
                await asyncio.to_thread(fd.llm_apply_layer, CFG.jetson, man["layers"].get(name)); llm_applied = True
            except Exception as e:                             # noqa: BLE001
                llm_applied = _i18n.source_text(_i18n.Msg("server.api_restore_layer.llm_restart_failed", error_type=str(type(e).__name__), error=str(e)))
        oplog.log("llm_cv", "layer_restore", layer=name, chain=R.manifest_chain(man), command_id=cmd_id)
        _broadcast("state", {"chain": _chain_info()})
        result = {"ok": True, "layer": name, "chain": R.manifest_chain(man),
                  "command_id": cmd_id, "command_tracked": bool(cmd_id),
                  "revision_checked": bool(b.get("expected_revision")),
                  "saved_revision": _config_rev(man), "changes": _layer_changes(before, man, name),
                  "restart_needed": bool(RUNNER.get("started_at")) and llm_applied is None,
                  **({"llm_applied": llm_applied} if llm_applied is not None else {}),
                  "note": (_i18n.source_text(_i18n.Msg("server.api_restore_layer.llm_applied_note")) if llm_applied is True else
                           _i18n.source_text(_i18n.Msg("server.api_restore_layer.saved_note")))}
        _cmd_finish(cmd_id, "done", True, result=result)
        return result
    finally:
        _cmd_close_stray(cmd_id)


def _layer_changes(before: dict, after: dict, name: str) -> dict:
    """For the post-save report — the computation is fetch_deploy.layer_changes alone (the same one the pre-save preview uses)."""
    return fd.layer_changes(before, after, name)


def _expected_server_mismatch(b: dict):
    """Is the server the app checked the same one that received this request? If not, (reason, sentence, current value). The configuration revision alone is not enough —
    a newly started server (another install) can have the same configuration revision. The instance ID does not change within this process, so the check right before acceptance is the check at the change boundary."""
    sid = b.get("expected_server_instance_id")
    if sid is not None and sid != SERVER_INFO["instance_id"]:
        return "server_instance_mismatch", _i18n.Msg("command.app_checked_other_server"), {"server_instance_id": SERVER_INFO["instance_id"]}
    return None


def _cmd_reject(cmd_id: str | None, msg, code: int, recheck: bool = False, retryable: bool = True, reason: str | None = None,
                extra: dict | None = None):
    """Refusal **before** saving — the device is unchanged. The same command_id gets this refusal back unchanged.

    `recheck`/`retryable` distinguishes 'the configuration changed, so look it up again and check' (True) from
    'the request itself is invalid — resending the same content gives the same' (False).
    msg: plain text or a sentence (Msg) — the response in the requested language, the record as original text + hidden field."""
    _cmd_finish(cmd_id, "rejected", False, error=msg, retryable=retryable, code=code,
                result={"reason": reason, **(extra or {})} if (reason or extra) else None)
    body = {"error": _i18n.text_of(msg), "command_id": cmd_id, "state": "rejected", "saved": False, "retryable": retryable,
            **({"reason": reason} if reason else {}), **(extra or {})}
    if recheck:
        body["recheck"] = True
    return JSONResponse(body, status_code=code)


def _cmd_failed(cmd_id: str | None, e: Exception, what: str):
    """Exception in the save path — **the server cannot confirm whether it was saved**. An automatic resend could save twice."""
    msg = f"{type(e).__name__}: {e}"
    _cmd_finish(cmd_id, "failed", "unknown", error=msg, retryable=False, code=500)
    return JSONResponse({"error": msg, "command_id": cmd_id, "state": "failed", "saved": "unknown",
                         "retryable": False,
                         "note": _i18n.t("server._cmd_failed.save_unconfirmed", what=str(what)) + CMD_NOTE}, status_code=500)


def _cmd_close_stray(cmd_id: str | None):
    """Does not leave the record 'in progress' even when the handler exits via an exception or cancellation."""
    c = COMMANDS.get(cmd_id) if cmd_id else None
    if c and c["state"] == "in_progress":
        _cmd_finish(cmd_id, "failed", "unknown", error=_i18n.Msg("command.stopped_unfinished"), retryable=False)


@app.get("/api/device/job")
async def api_job():
    """Device job slot — in the requested language. Korean and header-less requests get the fields and lines as they are."""
    with _lock:
        job, lines, side, line_side = _job_public(), list(JOB["lines"]), dict(JOB["_msgs"]), list(JOB["_line_msgs"])
    if _i18n.current() == _i18n.DEFAULT:
        return {"job": job, "lines": lines}
    return _job_shown(job, lines, side, line_side)


@app.post("/api/device/control")
async def api_control(req: Request):
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    action = body.get("action")
    if JOB["running"] and action in ("sllm_start", "sllm_stop", "cache_evict"):
        return JSONResponse({"error": _i18n.t("server.api_control.job_running", title=str(JOB['title']))}, status_code=409)

    def work():
        h = CFG.jetson
        if action == "sllm_start":
            return _i18n.source_text(_i18n.Msg("server.api_control.sllm_ready")) if orch.ensure_sllm(h) else _i18n.source_text(_i18n.Msg("server.api_control.sllm_not_started"))
        if action == "sllm_stop":
            return orch.stop_sllm(h)
        if action == "runner_stop":
            orch.stop_remote_search(h)
            _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_control.search_stopped")), code="search_stopped_device_control")
            return _i18n.source_text(_i18n.Msg("server.api_control.runner_stopped"))
        if action == "agent_restart":
            return orch.ensure_agent(h, CFG.device_url)
        if action == "cache_evict":
            return orch.evict_cache(h) or "cache-evicted"
        raise ValueError(_i18n.t("server.api_control.unknown_action", action=str(action)))
    try:
        msg = await asyncio.to_thread(work)
    except Exception as e:
        return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)
    oplog.log("llm_cv", "device_control", action=action, result=msg)
    DEV["at"], DEV["mono"] = 0.0, None
    return {"ok": True, "message": msg}


@app.post("/api/device/job/cancel")
async def api_job_cancel(req: Request):
    """A cancel **request** for the device job (deploy) in progress. It is not killed at once — the job checks when it reaches the next stage boundary (download → transfer → build →
    verify → record) and ends as `cancelled`. Before recording (card, manifest) nothing changes; after recording it cannot be cancelled (done)."""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    cid = b.get("command_id")
    with _lock:
        running, job_cmd, stage = JOB["running"], JOB.get("command_id"), JOB.get("stage")
        if not running:
            return JSONResponse({"ok": False, "error": _i18n.t("device_job.none_running"), "cancellable": False}, status_code=409)
        if cid and job_cmd and cid != job_cmd:
            return JSONResponse({"ok": False, "error": _i18n.t("device_job.cancel_other_command", command_id=str(job_cmd)), "cancellable": False}, status_code=409)
        if stage == "commit":
            return JSONResponse({"ok": False, "error": _i18n.t("device_job.cancel_in_commit"), "cancellable": False}, status_code=409)
        JOB["cancel_requested"] = True
    oplog.log("llm_cv", "job_cancel_requested", command_id=job_cmd, stage=stage)
    return {"ok": True, "state": "cancel_requested", "command_id": job_cmd, "current_stage": stage,
            "note": _i18n.t("device_job.cancel_accepted", result="GET /api/device/command/{command_id}")}


@app.post("/api/device/deploy")
async def api_deploy(req: Request):
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if CFG.no_edge:
        return _sample_blocked(_i18n.t("server.api_deploy.sample_what"))
    if not (body.get("request") or body.get("pick") or body.get("card")):
        return JSONResponse({"error": _i18n.t("server.api_deploy.nothing_to_deploy")}, status_code=400)
    layer = body.get("layer") or "matcher"
    title = _i18n.source_text(_i18n.Msg("server.api_deploy.job_title", layer=str(layer))) + str(body.get("request") or body.get("pick") or body.get("card"))[:60]
    cmd_id, early = _cmd_begin("deploy", body)                 # comes after the first await, but there is no further await up to here
    if early is not None:
        return early
    bad = _expected_server_mismatch(body)                      # before starting the job — a prepare request pressed while looking at another server changes nothing
    if bad:
        return _cmd_reject(cmd_id, bad[1], 409, recheck=True, retryable=False, reason=bad[0], extra=bad[2])
    if not _start_job("deploy", title, _deploy_job, body, cmd_id=cmd_id):
        return _cmd_reject(cmd_id, _i18n.source_text(_i18n.Msg("device_job.other_running", title=str(JOB['title']))), 409, retryable=True)
    oplog.log("llm_cv", "deploy_request", command_id=cmd_id,
              **{k: body.get(k) for k in ("request", "layer", "pick", "card", "dry_run", "rebuild")})
    body_out = {"ok": True, "state": "in_progress", "saved": False, "kind": "deploy",
                "command_id": cmd_id, "command_tracked": bool(cmd_id),
                "revision_checked": bool(body.get("expected_revision")),
                "job": {"kind": "deploy", "title": title},
                "note": _i18n.t("server.api_deploy.accepted_head")
                        + (f"GET /api/device/command/{cmd_id}" if cmd_id else "GET /api/device/job")
                        + _i18n.t("server.api_deploy.accepted_tail") + CMD_NOTE}
    return JSONResponse(body_out, status_code=202)




@app.post("/api/device/remove_layer")
async def api_remove_layer(req: Request):
    """Removes a layer from the active configuration — **the engine file stays on the device** (the build is skipped when it is re-added).
    Uses the same command identification and configuration check contract as rollback."""
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if CFG.no_edge:
        return _sample_blocked(_i18n.t("server.api_remove_layer.sample_what"))
    name = (body.get("name") or "").strip()
    if not name:
        return JSONResponse({"error": _i18n.t("server.api_remove_layer.name_required")}, status_code=400)
    if JOB["running"]:
        return JSONResponse({"error": _i18n.t("server.api_remove_layer.job_running", title=str(JOB['title']))}, status_code=409)
    cmd_id, early = _cmd_begin("remove_layer", body)           # reserve before the first await
    if early is not None:
        return early
    try:
        before = R.load_manifest(fd.DEVICE)
        try:
            man = await asyncio.to_thread(fd.remove_layer, name, CFG.jetson,
                                          expected_revision=body.get("expected_revision"))
        except fd.StaleConfig as e:
            return _cmd_reject(cmd_id, str(e), 409, recheck=True)
        except SystemExit as e:
            return _cmd_reject(cmd_id, str(e), 400, retryable=False)
        except Exception as e:                                 # noqa: BLE001
            return _cmd_failed(cmd_id, e, _i18n.t("server.api_remove_layer.what"))
        DEV["at"], DEV["mono"] = 0.0, None
        if ((before.get("layers") or {}).get(name) or {}).get("type") == "llm":   # sLLM removed → restart with the script's default model (no sLLM if there is none)
            try:
                await asyncio.to_thread(fd.llm_apply_layer, CFG.jetson, None)
            except Exception as e:                             # noqa: BLE001
                oplog.log("llm_cv", "layer_remove_llm_restart_failed", layer=name, error=f"{type(e).__name__}: {e}")
        oplog.log("llm_cv", "layer_remove", layer=name, chain=man["chain"], command_id=cmd_id)
        _broadcast("state", {"chain": _chain_info()})
        result = {"ok": True, "chain": man["chain"], "layer": name,
                  "command_id": cmd_id, "command_tracked": bool(cmd_id),
                  "revision_checked": bool(body.get("expected_revision")),
                  "saved_revision": _config_rev(man), "changes": _layer_changes(before, man, name),
                  "restart_needed": bool(RUNNER.get("started_at")),
                  "message": _i18n.source_text(_i18n.Msg("server.api_remove_layer.message", name=str(name), chain=' → '.join(man['chain']))),
                  "note": _i18n.source_text(_i18n.Msg("server.api_remove_layer.saved_note"))}
        _cmd_finish(cmd_id, "done", True, result=result)
        return result
    finally:
        _cmd_close_stray(cmd_id)


@app.post("/api/device/layer")
async def api_layer_set(req: Request):
    """Layer ON/OFF · Base assignment · applied target types (fetch_deploy.set_layer) — takes effect when the runner restarts"""
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if CFG.no_edge:
        return _sample_blocked(_i18n.t("server.api_layer_set.what"))
    name = (body.get("name") or "").strip()
    if JOB["running"]:
        return JSONResponse({"error": _i18n.t("server.api_layer_set.job_running", title=str(JOB['title']))}, status_code=409)
    kw = {}
    if body.get("enabled") is not None:
        kw["enabled"] = bool(body["enabled"])
    if body.get("base"):
        kw["base"] = True
    if "target_types" in body:
        kw["target_types"] = [t.strip() for t in (body.get("target_types") or "").split(",")] if isinstance(body.get("target_types"), str) else (body.get("target_types") or [])
    cmd_id, early = _cmd_begin("set_layer", body)               # reserve before the first await
    if early is not None:
        return early
    try:
        before = R.load_manifest(fd.DEVICE)
        try:
            L = await asyncio.to_thread(fd.set_layer, name, CFG.jetson,
                                        expected_revision=body.get("expected_revision"), **kw)
        except fd.StaleConfig as e:
            return _cmd_reject(cmd_id, str(e), 409, recheck=True)
        except SystemExit as e:
            return _cmd_reject(cmd_id, str(e), 400, retryable=False)
        except Exception as e:                                 # noqa: BLE001
            return _cmd_failed(cmd_id, e, _i18n.t("server.api_layer_set.what"))
        DEV["at"], DEV["mono"] = 0.0, None
        oplog.log("llm_cv", "layer_set", name=name, command_id=cmd_id,
                  **{k: L.get(k) for k in ("enabled", "base", "target_types")})
        running = bool(STATE["search"] and STATE["search"]["status"] == "running")
        after = R.load_manifest(fd.DEVICE)
        result = {"ok": True, "layer": {k: L.get(k) for k in ("enabled", "base", "target_types")},
                  "command_id": cmd_id, "command_tracked": bool(cmd_id),
                  "revision_checked": bool(body.get("expected_revision")),
                  "saved_revision": _config_rev(after), "changes": _layer_changes(before, after, name),
                  "restart_needed": running,
                  "message": f"'{name}' enabled={L.get('enabled', True)} base={bool(L.get('base'))} types={L.get('target_types') or _i18n.source_text(_i18n.Msg('server.api_layer_set.all_types'))}"
                             + (_i18n.source_text(_i18n.Msg("server.api_layer_set.restart_note")) if running else ""),
                  "note": _i18n.source_text(_i18n.Msg("server.api_layer_set.saved_note"))}
        _cmd_finish(cmd_id, "done", True, result=result)
        return result
    finally:
        _cmd_close_stray(cmd_id)


RUNNER = {"gen": 0, "aux_mode": None, "query_id": None, "started_at": None, "channels": None,
          "run_id": None, "config_rev": None}   # settings the runner was actually started with (distinct from the requested settings CFG). config_rev = hash of the chain configuration at that time


def _config_rev(man: dict | None = None) -> str | None:
    """Revision of the chain configuration — hash of the manifest **content**. Even with different file times, the same content is the same configuration.
    Only `model_registry.config_revision` is used for the computation — if the checking side (worker) and the showing side (API)
    counted differently, the comparison would lose its meaning."""
    return R.config_revision(man, device=fd.DEVICE)


def query_detector_mismatch(npz: Path) -> str | None:
    """Can the query npz run with the **currently deployed detector**? If not, a human-readable reason; if so, None.

    Why: paths that restart the runner with an existing query (aux groups · report priority · edge prompt) do not recompile.
    If the detector changed to open vocabulary (OWLv2) in the meantime, the query has no detection sentences and the runner **dies right at start**.
    Block it here first and say what to do — rather than silently losing the runner."""
    owl = [L for _n, L in R.detect_layers(fd.DEVICE) if L.get("open_vocab")]
    if not owl:
        return None                                            # fixed-class detectors only: triggers come from the manifest targets
    det = owl[0]                                               # the query has only one detection-sentence array — only one open-vocabulary detector is used too
    try:
        z = np.load(npz)
        meta = json.loads(str(z["meta"])) if "meta" in z.files else {}
    except Exception as e:                                     # noqa: BLE001
        return _i18n.source_text(_i18n.Msg("server.query_detector_mismatch.unreadable", file=str(npz.name), error_type=str(type(e).__name__)))
    dq = meta.get("detector_queries") or {}
    if "detector_query_embeds" not in z.files or not dq.get("prompts"):
        return _i18n.source_text(_i18n.Msg("server.query_detector_mismatch.no_detection_sentences"))
    if dq.get("model") and det.get("hf_id") and dq["model"] != det["hf_id"]:
        return _i18n.source_text(_i18n.Msg("server.query_detector_mismatch.embedding_mismatch", query_model=str(dq['model']), detector=str(det['hf_id'])))
    return None


def _note_runner_start(mode: str | None, query_id: str | None, channels=None, run_id: str | None = None):
    """Called right after the runner actually starts — so the screen can show 'requested settings' and 'applied state' separately.
    run_id = this run's owner mark — runs stay distinct even when the same query is restarted."""
    if MON.get("runtime") and (MON["runtime"].get("run_id") != run_id):
        MON["runtime"] = None                                 # a new run started — so the old run's startup report does not show as current
    pend = MON.get("runtime_pending")
    if pend and pend.get("run_id") == run_id:
        MON["runtime"], MON["runtime_pending"] = pend, None   # promote a startup report that arrived before the start record
    RUNNER.update({"gen": RUNNER["gen"] + 1, "aux_mode": mode, "query_id": query_id, "run_id": run_id,
                   "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "channels": [c["id"] for c in (channels or [])] or None,
                   "config_rev": _config_rev()})            # which chain configuration it was started with (identifies the applied configuration)


def _candidate_status() -> dict:
    """Actual state of the --aux-candidate file (not only whether it is set, but existence and approval).
    error_code: a stable failure code — so the app does not match on exception text (which can contain file paths). null when nothing failed."""
    if not CFG.aux_candidate:
        return {"configured": False, "ok": False, "error": None, "error_code": None}
    try:
        c = attach_aux.load_candidate(CFG.aux_candidate)
        return {"configured": True, "ok": True, "error": None, "error_code": None, "candidate_id": c["candidate_id"], "approved_by": c.get("approved_by"), "kind": c.get("kind")}
    except Exception as e:
        return {"configured": True, "ok": False, "error": f"{type(e).__name__}: {e}", "error_code": _candidate_error_code(e)}


def _candidate_error_code(e: Exception) -> str:
    """candidate_file_not_found · candidate_permission_denied · candidate_unapproved · candidate_invalid · candidate_check_failed.
    Approval is told apart not from the exception text but by rereading the file without approval (right shape but no approval record → unapproved)."""
    if isinstance(e, FileNotFoundError):
        return "candidate_file_not_found"
    if isinstance(e, PermissionError):
        return "candidate_permission_denied"
    if isinstance(e, OSError) or not isinstance(e, (ValueError, TypeError, AttributeError, KeyError)):
        return "candidate_check_failed"                        # the path is a folder etc. — the file could not be checked
    try:                                                       # broken JSON or text (UnicodeDecodeError) arrives as ValueError, non-object JSON as AttributeError
        c = attach_aux.load_candidate(CFG.aux_candidate, allow_unapproved=True)
    except Exception:                                          # noqa: BLE001 — the shape itself is wrong
        return "candidate_invalid"
    ok_shape = isinstance(c, dict) and "candidate_id" in c                  # would it pass with just an approval (_candidate_status reads candidate_id)
    return "candidate_unapproved" if ok_shape and not c.get("approved_by") else "candidate_invalid"


def _aux_public(ag: dict | None) -> dict | None:
    if not ag:
        return None
    return {k: ag.get(k) for k in ("candidate_id", "variant", "tau", "delta", "combine_policy", "valid_s", "prompt_set", "approved_by", "attached_at")}


# ──────────────────── Training jobs ────────────────────────────────────────────────────────────────────────
class _JobArgs:                       # advance arguments for train_job (instead of a CLI namespace)
    def __init__(self, **kw):
        d = {"yes": False, "no_edge": CFG.no_edge, "session": None, "pulled": False, "approve_as": None, "retry": False, "force": False,
             "host": CFG.jetson, "wake_url": CFG.wake_url, "monitor_url": CFG.monitor_url, "riding_aux": CFG.riding_aux}
        d.update(kw)
        for k, v in d.items():
            setattr(self, k, v)


def _num(b: dict, key: str, cast, default, lo=None, hi=None):
    """An explicitly given value is kept as is — 0 is not replaced by the default.
    The second returned value is 'was it set by the request' (False means the server default)."""
    if key not in b or b[key] is None:
        return default, False
    try:
        v = cast(b[key])
    except (TypeError, ValueError):
        raise ValueError(_i18n.t("server._num.not_a_number", key=str(key), value=f"{b[key]!r}"))
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(_i18n.t("server._num.not_finite", key=str(key)))
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(_i18n.t("server._num.out_of_range", key=str(key), low=str(lo), high=str(hi), value=str(v)))
    return v, True


def _train_progress(j: dict) -> dict:
    """Review progress is recounted on read — so the remaining count updates even if only GET is repeated after saving labels"""
    if not (j.get("artifacts") or {}).get("session_id"):
        return {}
    try:
        p = train_job.review_progress(j)
    except (OSError, json.JSONDecodeError, KeyError):
        return {}
    t = ((j.get("spec") or {}).get("targets") or {})
    return {"computed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "unit": _i18n.t("server._train_progress.unit"),
            "labels": {"target": t.get("labels"), "current": p["confirmed"], "remaining": max((t.get("labels") or 0) - p["confirmed"], 0)},
            "pairs": {"target": t.get("pairs"), "current": p["pairs_near_pedestrian"], "remaining": max((t.get("pairs") or 0) - p["pairs_near_pedestrian"], 0)},
            "by_class": {"rider": p["rider"], "not_riding": p["not_riding"], "unknown": p["unknown"], "labels_total": p["labels_total"]}}


def _train_public(j: dict) -> dict:
    return {k: j.get(k) for k in ("job_id", "created_at", "state", "spec", "artifacts", "rev", "failure")} | {
        "last": (j.get("history") or [{}])[-1], "human_wait": j.get("state") in train_job.HUMAN,
        "review_progress": _train_progress(j), "task": _train_task(j)}


# ── Common API: queries about the server itself ───────────────────────────────────────
# Lets the app ask "what is this server and is it alive, with what code and configuration is it running, when did it last talk to the device".
# Reads only, no new ssh —
# device contact is reported as **the last success time left in the cache**, and if there is no observation, it says so.
def _git_sha() -> str | None:
    try:
        sha = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             timeout=5, stdin=subprocess.DEVNULL).stdout.strip() or None
    except Exception:                                          # noqa: BLE001
        sha = None
    if not sha:                                                # an install bundle (git archive) has no .git — the commit left by make_release.sh
        try:
            sha = (HERE.parent.parent / "RELEASE_COMMIT").read_text(encoding="utf-8").strip()[:12] or None
        except OSError:
            sha = None
    return sha


# started_mono: the uptime is measured on the monotonic clock, so a wall-clock step (for example NTP correcting a hardware clock
# kept in local time) does not make it negative or jump; started_at / started_ts stay the wall-clock start.
SERVER_INFO = {"started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "started_ts": time.time(), "started_mono": time.monotonic(),
               "code": _git_sha()}


def _instance_id() -> str:
    """The **immutable** ID of the server instance. Created once in the data root and the same across restarts —
    so the app does not mix up command records when another server comes up at the same address. If the file cannot be written, a value valid only for this process is used and **its name says so**."""
    p = EVENT_DIR.parent / "server_instance.json"
    try:
        if p.exists():
            v = (json.loads(p.read_text(encoding="utf-8")) or {}).get("instance_id")
            if v:
                return v
        import uuid
        v = uuid.uuid4().hex
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"instance_id": v, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}), encoding="utf-8")
        return v
    except Exception:                                          # noqa: BLE001
        return f"volatile-{int(SERVER_INFO['started_ts'])}"


SERVER_INFO["instance_id"] = _instance_id()

# ── Run manifest: one sheet per run_id each time a runner starts, closed when it ends ──────────────
RUNS_DIR = EVENT_DIR.parent / "runs"
_runs_lock = threading.Lock()
RUN_UNKNOWN = ["runner_code_hash", "input_version", "input_range"]     # filled in and removed from unknown when the startup report arrives. Stays unknown for legacy runners
LAYER_DECLARED_KEYS = ("when", "base", "enabled", "target_types", "preprocess", "input_hw", "image_size", "conf_thresh", "open_vocab",
                       "combine", "normalize", "embed_dim", "nms_iou")         # declared parameters of manifest layers


def _run_set(run_id: str | None, **fields):
    """Fills top-level fields of the run record (does not close it). E.g. a late startup report → runtime_late"""
    with _runs_lock:
        m = _run_read(run_id)
        if not m:
            return False
        m.update(fields); _run_write(m)
        return True


def _run_set_if_running(run_id: str | None, **fields):
    """Fills only runs that are running — so a late report does not overwrite a finished run's runtime with loaded."""
    with _runs_lock:
        m = _run_read(run_id)
        if not m or m.get("status") != "running":
            return False
        m.update(fields); _run_write(m)
        return True


_RUN_ID_FORM = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _run_path(run_id) -> Path | None:
    """The run file of a plain run id (orchestrator.new_run_id's form), None for any other — run ids also come from the device
    (autostart.json, runtime reports, a run file's own content) and must not name a file outside runs/."""
    return RUNS_DIR / f"{run_id}.json" if isinstance(run_id, str) and _RUN_ID_FORM.fullmatch(run_id) else None


def _run_read(run_id: str | None) -> dict | None:
    if not run_id:
        return None
    p = _run_path(run_id)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p is not None and p.exists() else None
    except (OSError, ValueError):
        return None


def _run_write(m: dict):
    p = _run_path(m.get("run_id"))
    if p is None:                                              # not a plain run id: no file is written
        return
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8"); tmp.replace(p)


# ── sLLM runtime preparation · policy · idle reclaim ────────────────────────────────
# Two targets: request_server (127.0.0.1:8080 on this server PC — local profile interpretation), analysis_device (the analysis device's edge_llm — on-site report sentences).
# In PC local mode both are the same runtime. Preparation happens right before the work that needs it (on_demand); with manual it is never started automatically.
# Searches and interpretation hold an "in use" mark (lease) on the runtime, and once all marks are released and the policy's idle_minutes pass, **only what this server started** is stopped.
SLLM: "SL.Manager | None" = None
SLLM_REAP_S = 20.0


def _server_identity() -> dict:
    return {"instance_id": SERVER_INFO["instance_id"], "source_root": str(HERE.parent.parent), "code": SERVER_INFO["code"],
            "started_at": SERVER_INFO["started_at"], "port": CFG.port if CFG else None}


def _sllm_policy_path() -> Path:
    return EVENT_DIR.parent / "sllm_policy.json"


def _sllm_default_policy() -> dict:
    """Server defaults — keeps the current behavior: on Jetson (unified memory) stop soon after a search (1 minute); on PC local keep it (0 = never stop).
    If EFANTAS_SLLM_IDLE=stop|keep is set, that (1 minute | 0). The request server is started when needed and stopped after 10 idle minutes."""
    env = (os.environ.get("EFANTAS_SLLM_IDLE") or "").lower()
    local = bool(CFG and (CFG.no_edge or orch.is_local(CFG.jetson)))
    dev_idle = 0 if env == "keep" else (1 if env == "stop" else (0 if local else 1))
    return {"request_server": {"mode": "on_demand", "idle_minutes": 10, "model_path": None},
            "analysis_device": {"mode": "on_demand", "idle_minutes": dev_idle}}


def _sllm_policy() -> dict:
    p = _sllm_default_policy()
    try:
        saved = json.loads(_sllm_policy_path().read_text(encoding="utf-8"))
        for t in SL.TARGETS:
            if isinstance(saved.get(t), dict):
                p[t].update({k: v for k, v in saved[t].items() if k in p[t]})
    except (OSError, ValueError):
        pass
    return p


def _sllm_policy_rev(p: dict | None = None) -> str:
    return hashlib.sha256(json.dumps(p or _sllm_policy(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _request_llm_model() -> tuple[str | None, list]:
    """The request-interpretation server's local LLM model → (path or None, places looked). PC local mode = the edge_llm layer (same :8080).
    Remote device mode = policy request_server.model_path → the PC copy of the edge_llm GGUF deployed to the analysis device (download cache · local artifact)."""
    if not CFG.no_edge and orch.is_local(CFG.jetson):
        p = (R.llm_layer(R.load_manifest(fd.DEVICE)) or {}).get("path")
        return (p if p and os.path.isfile(p) else None), [p]
    pol = _sllm_policy()["request_server"]
    model, looked = pol.get("model_path"), []
    if not model:
        L = R.llm_layer(R.load_manifest(fd.DEVICE))
        if L:
            card = R.load(L.get("card_id")) if L.get("card_id") else None
            cands = []
            if card and (card.get("artifacts") or {}).get("gguf"):
                cands.append(Path(card["artifacts"]["gguf"]))
            hf = L.get("hf_id") or (card or {}).get("hf_id")
            if hf and L.get("engine"):
                cands.append(fd.MODELS_DIR / hf.replace("/", "__") / L["engine"])
            looked = [str(c) for c in cands]
            model = next((str(c) for c in cands if c.is_file()), None)
    return (model if model and Path(model).is_file() else None), (looked or [pol.get("model_path")])


def _request_llm_config():
    """Writes the llama-server config for the request server (the PC in remote device mode) — right before startup (prepare_hook). The model comes from _request_llm_model. Nothing is downloaded."""
    import shutil
    model, looked = _request_llm_model()
    if not model:
        raise SL.SllmError("model_missing", detail={"looked": looked, "target": "request_server"})
    # ctx 8192: a task-spec interpretation retry (prompt 2.7k + answer 1.5k tokens) exceeds 4096 (measured) — same as the PC value in fd.llm_params_for_device
    ngl = LLMH.gpu_layers_for(model)                            # 0 if the local LLM helper decided 'CPU'
    cfg = {"model": str(model), "n_gpu_layers": ngl if ngl is not None else (99 if shutil.which("nvidia-smi") else 0), "ctx_size": 8192,
           "n_parallel": 1, "n_threads": 8, "port": 8080}
    rt = LLMH.installed_runtime()                               # the official build installed by the local LLM helper comes first (supports new model architectures)
    if rt:
        cfg["server"] = rt["server"]
    elif os.environ.get("EFANTAS_LLAMA_SERVER"):
        cfg["server"] = os.environ["EFANTAS_LLAMA_SERVER"]
    p = Path(_cfg_mod().CONFIG_DIR) / "request_llm.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp"); tmp.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8"); tmp.replace(p)


def _vision_port() -> int:
    """Port of the image runtime — EFANTAS_VISION_PORT (default 8081). Uses the default if it is not a number, out of range, or the interpretation port (8080):
    a non-number kept the server from starting, and with 8080 the runtime name (pc:8080) clashed with the interpretation runtime and overwrote its slot."""
    raw = (os.environ.get("EFANTAS_VISION_PORT") or "").strip()
    try:
        p = int(raw) if raw else 8081
    except ValueError:
        p = 0
    if not (1024 <= p <= 65535) or p == 8080:
        print(_i18n.t("server._vision_port.unusable", value=f"{raw[:20]!r}"))
        return 8081
    return p


VISION_PORT = _vision_port()
_VISION_LOCK = threading.Lock()                                    # starting or switching the image runtime happens one at a time
_VISION_PIN: dict = {"id": None}                                   # the model about to be started (chosen by the confirm section) — makes the config-writing hook use the same model
VISION_IDLE_MIN = 3                                                # the image runtime is stopped when unused this long after a confirmation ends (returns GPU memory)


def _vision_model() -> tuple:
    """The model that confirms image crops on this PC → (list entry or None, reason — a sentence (i18n.Msg)). Chosen among models with both the main file and the projector downloaded:
    EFANTAS_VISION_MODEL (an id from the list) if set, otherwise the one with the highest measured confirmation accuracy (never-measured ones last).
    Separate from the interpretation model — the best interpreter and the best image reader were different models (measured: interpretation Qwen3 14B, images Qwen3.5 9B)."""
    try:
        cat = LLMH.load_catalog()
        ready = LLMH.vision_models(cat)
        want = (os.environ.get("EFANTAS_VISION_MODEL") or "").strip()
        if want:
            m = next((x for x in ready if x["id"] == want), None)
            if m is None:
                return None, _i18n.Msg("confirm.local.chosen_model_not_ready", model=str(want))
            return m, None
        if ready:
            return ready[0], None
        can = [x for x in cat["models"] if x.get("mmproj")]
        have = [x["title"] for x in can if LLMH.is_installed(x)]
        return None, (_i18n.Msg("confirm.local.no_vision_model_need_file", titles=", ".join(have[:3])) if have
                      else _i18n.Msg("confirm.local.no_vision_model_example", title=str(can[0]['title'])) if can else _i18n.Msg("confirm.local.no_vision_model"))
    except Exception as e:                                      # noqa: BLE001  so the lookup does not break even if the list cannot be read
        return None, _i18n.Msg("confirm.local.catalog_unreadable", error=type(e).__name__)


def _vision_llm_config():
    """Writes the image runtime's config — right before startup (prepare_hook). The model is the one the confirm section chose (_VISION_PIN), otherwise _vision_model. Nothing is downloaded.
    Choosing again separately here could make the model the section saw and the model actually started diverge (if another model was downloaded in between) — so it takes the section's choice."""
    import shutil
    pin, why = _VISION_PIN.get("id"), None
    m = next((x for x in LLMH.vision_models(LLMH.load_catalog()) if x["id"] == pin), None) if pin else None
    if m is None:
        m, why = _vision_model()
    if m is None:
        raise SL.SllmError("model_missing", why or "", detail={"target": SL.VISION})   # runtime-side error — as a whole sentence (.msg). The text (str) is the original
    rt = LLMH.installed_runtime()
    cfg = {"model": str(LLMH.model_path(m)), "mmproj": str(LLMH.mmproj_path(m)), "n_gpu_layers": 99 if shutil.which("nvidia-smi") else 0,
           "ctx_size": 4096, "n_parallel": 1, "n_threads": 8, "port": VISION_PORT}
    if rt:
        cfg["server"] = rt["server"]
    elif os.environ.get("EFANTAS_LLAMA_SERVER"):
        cfg["server"] = os.environ["EFANTAS_LLAMA_SERVER"]
    p = Path(_cfg_mod().CONFIG_DIR) / "vision_llm.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp"); tmp.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8"); tmp.replace(p)


def _vision_running(o: dict, cat: dict | None = None):
    """Which model in the list is currently up on the image port → list entry or None. Answers only for one started by this server's startup script (its identity record matches)
    that also loaded the image input file — images are not given to a runtime when it is unknown what is running."""
    started, served, loaded = o.get("started_model"), o.get("model_id"), o.get("mmproj")
    if not o.get("managed") or not loaded or not (started or served):
        return None
    for m in (cat or LLMH.load_catalog())["models"]:
        mp = LLMH.mmproj_path(m)
        path = str(LLMH.model_path(m))
        if mp is None or os.path.realpath(str(loaded)) != os.path.realpath(str(mp)):
            continue
        if started and os.path.realpath(str(started)) != os.path.realpath(path):
            continue
        if served and os.path.basename(str(served)) != os.path.basename(path):
            continue
        return m
    return None


def _vision_active_paths() -> set:
    """Model files that image confirmation is using or about to use — checked by model deletion. One that is merely up, waiting for idle reclaim after a confirmation ended, is stopped first
    (otherwise it stays 'in use' for 3 minutes and cannot be deleted). While starting (the port is not open yet), the chosen model's files are included."""
    try:
        rid = SLLM.target_rt.get(SL.VISION) if SLLM is not None else None
        if not rid:
            return set()
        busy = SLLM.consumers(rid)["count"] > 0
        if not busy:
            SLLM.stop_if_unused(rid)                            # stops only if this server is allowed to stop it
        o = SLLM.observe(rid, refresh=True)
        if not busy and o.get("state") not in ("ready", "loading", "starting"):
            return set()
        paths = {str(p) for p in (o.get("started_model"), o.get("mmproj"), o.get("expected_model"), o.get("expected_mmproj")) if p}
        pin = _VISION_PIN.get("id")
        m = next((x for x in LLMH.load_catalog()["models"] if x["id"] == pin), None) if pin else None
        if m is not None:
            paths |= {str(LLMH.model_path(m))} | ({str(LLMH.mmproj_path(m))} if LLMH.mmproj_path(m) else set())
        return paths
    except Exception:                                          # noqa: BLE001
        return set()


class LocalVlm:
    """'This PC's vision model' handed to the task service — whether it can be used (status) and a way to hold the runtime during a confirmation task (session).
    status looks only at files (no lookup touches the runtime). session starts it when needed and releases the in-use mark at the end — stopping is left to idle reclaim.
    status's why is a sentence (i18n.Msg) — the confirmation status (confirm.state) renders it in the requested language."""

    @staticmethod
    def status() -> dict:
        if CFG is None or CFG.no_edge:
            return {"available": False, "why": _i18n.Msg("confirm.local.sample_mode")}
        if SLLM is None or SL.VISION not in SLLM.target_rt:
            return {"available": False, "why": _i18n.Msg("confirm.local.runtime_not_configured")}
        if not LLMH.installed_runtime() and not os.environ.get("EFANTAS_LLAMA_SERVER"):
            return {"available": False, "why": _i18n.Msg("confirm.local.llama_server_missing")}
        m, why = _vision_model()
        if m is None:
            return {"available": False, "why": why}
        return {"available": True, "why": None, "model": m["id"], "title": m["title"], "license": m.get("license"),
                "measured": LLMH.vision_measured_view(m.get("vision_measured")), "backend": (LOCAL_VISION_LABEL, f"http://127.0.0.1:{VISION_PORT}/v1/chat/completions", None, m["id"])}

    @staticmethod
    @contextlib.contextmanager
    def session(purpose: str = "confirm", cancel=None):
        """→ backend (under the name of the model actually running). If the runtime cannot be started, SL.SllmError(code) — the caller closes the task as failed (without having given a single image).
        cancel: a function polled while starting — if true, starting is abandoned. The model is chosen once here, the config-writing hook uses the same one, and after startup it checks what actually came up."""
        st = LocalVlm.status()
        if not st["available"]:
            raise SL.SllmError("unavailable", st["why"] or "")     # error of a background task — passed on as a whole sentence (.msg). The record gets the original + number
        rid = SLLM.target_rt[SL.VISION]
        holder = f"{purpose}:{uuid.uuid4().hex[:8]}"
        stopped = lambda: bool(cancel and cancel())              # noqa: E731
        SLLM.acquire(SL.VISION, holder, purpose, waiting=True)   # hold it first — so idle reclaim does not stop it. Until its turn comes it is 'waiting'
        try:
            while not _VISION_LOCK.acquire(timeout=0.5):         # another confirmation is starting a model — keep listening for a stop while waiting
                if stopped():
                    raise SL.SllmError("cancelled")
            try:
                if stopped():                                    # our turn came, but a stop was already received — do not load the model
                    raise SL.SllmError("cancelled")
                SLLM.entered(holder)
                cat = LLMH.load_catalog()
                want = next((x for x in LLMH.vision_models(cat) if x["id"] == st["model"]), None)
                if want is None:
                    raise SL.SllmError("model_missing", _i18n.Msg("confirm.local.chosen_model_gone"))
                _VISION_PIN["id"] = want["id"]
                try:
                    o = SLLM.ensure_ready(SL.VISION, purpose, "on_demand", cancel=cancel, refresh=True)
                    run = _vision_running(o, cat)
                    if run is None or run["id"] != want["id"]:
                        # It runs a different model or we do not know what it is. If nothing uses it and this server may stop it, stop it and restart with the chosen model.
                        # If another confirmation task is using it, do not stop it — if it is an image model from the list, ask with that model (the name is recorded as that model too); otherwise do not ask.
                        if SLLM.stop_if_unused(rid, holder, count_waiting=False).get("stopped"):
                            o = SLLM.ensure_ready(SL.VISION, purpose, "on_demand", cancel=cancel, refresh=True)
                            run = _vision_running(o, cat)
                    if run is None:
                        ours = bool(o.get("managed"))
                        raise SL.SllmError("start_failed" if ours else "port_in_use",
                                           _i18n.Msg("confirm.local.vision_port_not_ours" if ours else "confirm.local.vision_port_other_program", port=str(VISION_PORT)),
                                           detail={"port": VISION_PORT, "owner": o.get("owner"), "model_id": o.get("model_id")})
                finally:
                    _VISION_PIN["id"] = None
            finally:
                _VISION_LOCK.release()
            yield (LOCAL_VISION_LABEL, f"http://127.0.0.1:{VISION_PORT}/v1/chat/completions", None, run["id"])
        finally:
            SLLM.release(holder)


LOCAL_VISION_LABEL = TEXTS["local vision label"]                                 # llm_router treats keyless connections as local (thinking off, etc.)


def _sllm_setup():
    """Configures the runtimes once the runner path and local/remote mode are settled (build_config)."""
    global SLLM
    owner = f"efantas:{SERVER_INFO['instance_id']}"
    orch.SLLM_OWNER = owner                                     # ensure_sllm and edge_llm deploy restarts are recorded with the same owner too
    SLLM = SL.Manager(lambda h, cmd, t: orch.ssh(h, cmd, timeout=t), owner,
                      log=lambda kind, **kw: oplog.log("llm_cv", kind, **kw), sample=CFG.no_edge)
    if CFG.no_edge:
        SLLM.configure([SL.Runtime("sample-request:8080", "local", "/", "/", "/", "/", "/", targets=("request_server",)),
                        SL.Runtime("sample-device:8080", "local", "/", "/", "/", "/", "/", targets=("analysis_device",))])
        return
    local = orch.is_local(CFG.jetson)
    d = orch.JETSON_DIR
    dev = SL.Runtime("pc:8080" if local else f"{CFG.jetson.rsplit('@', 1)[-1]}:8080", CFG.jetson, d, f"{d}/start_llm_server.sh",
                     f"{d}/.sllm_runtime.json", f"{d}/edge_llm.json", f"{d}/llm_server.log" if local else "/tmp/llm_server.log",
                     autostart_path=f"{d}/autostart.json", targets=("analysis_device", "request_server") if local else ("analysis_device",))
    rts = [dev]
    if not local:
        cfgd = str(_cfg_mod().CONFIG_DIR); src = str(HERE.parent / "jetson_active")
        (EVENT_DIR.parent / "logs").mkdir(parents=True, exist_ok=True)
        rts.append(SL.Runtime("pc:8080", "local", src, f"{src}/start_llm_server.sh", f"{cfgd}/request_sllm_runtime.json",
                              f"{cfgd}/request_llm.json", str(EVENT_DIR.parent / "logs" / "request_sllm.log"),
                              env={"EFANTAS_LLM_CONFIG": f"{cfgd}/request_llm.json", "EFANTAS_SLLM_STATE": f"{cfgd}/request_sllm_runtime.json"},
                              targets=("request_server",), prepare_hook=_request_llm_config))
    cfgd = str(_cfg_mod().CONFIG_DIR); src = str(HERE.parent / "jetson_active")
    (EVENT_DIR.parent / "logs").mkdir(parents=True, exist_ok=True)
    # image runtime: started on this PC only when a confirmation task needs it (another port · with the projector · the repository's startup script as is — not the copy in the runtime folder)
    if VISION_PORT == CFG.port:
        print(_i18n.t("server._sllm_setup.same_port", port=str(VISION_PORT)))
    else:
        rts.append(SL.Runtime(f"pc:{VISION_PORT}", "local", src, f"{src}/start_llm_server.sh", f"{cfgd}/vision_sllm_runtime.json",
                              f"{cfgd}/vision_llm.json", str(EVENT_DIR.parent / "logs" / "vision_sllm.log"),
                              env={"EFANTAS_LLM_CONFIG": f"{cfgd}/vision_llm.json", "EFANTAS_SLLM_STATE": f"{cfgd}/vision_sllm_runtime.json"},
                              targets=(SL.VISION,), prepare_hook=_vision_llm_config, port=VISION_PORT, adopt_orphans=True))
    SLLM.configure(rts)


def _sllm_needed() -> dict:
    """Is the target in use now — request_server when some purpose is interpreted locally, analysis_device when there is a real device."""
    import safety_chat as sc
    d = _llm_defaults()
    used = [p for p in ("query_compile", "report", "server_chat") if d.get(p) == "local"
            or (d.get(p) == "external" and not (sc.EXT_URL and sc.EXT_KEY))]
    return {"request_server": {"needed": bool(used) and not CFG.no_edge, "used_by": used},
            "analysis_device": {"needed": not CFG.no_edge, "used_by": ["edge_alert"]}}


def _sllm_status(refresh: bool = False) -> dict:
    pol = _sllm_policy(); need = _sllm_needed()
    rts, tgt = {}, {}
    for rid in list(SLLM.runtimes):
        o = SLLM.observe(rid, refresh=refresh)
        job = SLLM.job(SLLM.active_job.get(rid)) if SLLM.active_job.get(rid) else None
        cons = SLLM.consumers(rid)
        rts[rid] = {**{k: o.get(k) for k in ("state", "model_id", "expected_model", "model_matches", "managed", "owner", "pid", "listening",
                                            "error", "observed_at", "host", "targets", "autostart", "mmproj", "expected_mmproj")},
                    "stoppable": SLLM.stoppable(o), "consumers": cons, "job": job,
                    "idle_for_s": None if cons["count"] else round(time.monotonic() - SLLM.last_used.get(rid, SLLM.started_mono))}   # not idle while in use · monotonic, as SLLM keeps it
    for t in SL.TARGETS:
        rid = SLLM.target_rt.get(t)
        tgt[t] = {"runtime_id": rid, "mode": pol[t]["mode"], "idle_minutes": pol[t]["idle_minutes"], **need[t],
                  "state": (rts.get(rid) or {}).get("state"), "ready": (rts.get(rid) or {}).get("state") == "ready"}
    return {"server": _server_identity(), "policy": pol, "policy_revision": _sllm_policy_rev(pol),
            "same_runtime": SLLM.target_rt.get("request_server") == SLLM.target_rt.get("analysis_device"),
            "targets": tgt, "runtimes": rts,
            "note": _i18n.t("server._sllm_status.note")}


def _compile(request: str, dom, backend, purpose: str = "query_compile") -> dict:
    """Query interpretation — with a local profile, prepares the request-server sLLM **right before interpretation** and holds the in-use mark during it.
    Interpreting through an external API does not touch the sLLM. A preparation failure is raised as SllmError(code·action), so the request is not lost and can be retried."""
    import safety_chat as sc
    use_local = (not CFG.no_edge) and bool(backend) and sc.backend_kind(backend) == sc.KIND_LOCAL and SLLM is not None
    holder = f"compile:{uuid.uuid4().hex[:8]}"
    if use_local:
        SLLM.acquire("request_server", holder, purpose)
    try:
        if use_local:
            SLLM.ensure_ready("request_server", purpose, _sllm_policy()["request_server"]["mode"])
        return cq.compile_request(request, local_only=CFG.local_only, verbose=False, domain=dom, backend=backend)
    finally:
        if use_local:
            SLLM.release(holder)


SLLM_AFTER_RUNNER_WAIT_S = 120.0


def _runner_reported(run_id: str) -> bool:
    with _lock:
        rt = MON.get("runtime") or MON.get("runtime_pending") or {}
    return rt.get("run_id") == run_id


def _sllm_after_runner(run_id: str, gen, st) -> None:
    """Prepares the analysis device's sLLM after the runner sends its startup report (engines loaded, pipeline started). Even if the report does not arrive within SLLM_AFTER_RUNNER_WAIT_S
    (legacy runners etc.), it still prepares — so the edge report sentences are not lost for good. If the search changed in the meantime, it does nothing."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < SLLM_AFTER_RUNNER_WAIT_S and not _runner_reported(run_id):
        if gen is not None and _search_stale(gen):
            return
        time.sleep(1.0)
    if gen is not None and _search_stale(gen):
        return
    oplog.log("llm_cv", "sllm_after_runner", run_id=run_id, waited_s=round(time.monotonic() - t0, 1), reported=_runner_reported(run_id))
    _sllm_for_search(lambda status, msg, code=None, params=None: None if status == "deploying" else st(status, msg, code, params))   # the state is already running — record only the preparation failure text


def _sllm_for_search(st) -> None:
    """Search start: marks the analysis device's sLLM as in use and prepares it per policy. Failure is non-fatal — it proceeds without edge sentences (same as the old ensure_sllm)."""
    if SLLM is None:
        return
    SLLM.acquire("analysis_device", "search", "edge_alert")
    mode = _sllm_policy()["analysis_device"]["mode"]
    try:
        SLLM.ensure_ready("analysis_device", "edge_alert", mode, timeout=200)
    except SL.SllmError as e:
        st("deploying", _i18n.source_text(_i18n.Msg("server._sllm_for_search.not_ready", code=str(e.code), action=str(SL.ACTIONS.get(e.code, '')))),
           code="sllm_not_ready", params={"code": e.code})
        oplog.log("llm_cv", "sllm_search_prepare", code=e.code, detail=e.detail)


def _sllm_reaper_loop():
    while True:
        time.sleep(SLLM_REAP_S)
        try:
            if SLLM is None:
                continue
            pol = _sllm_policy()
            for r in SLLM.reap(lambda t: VISION_IDLE_MIN if t == SL.VISION else int(pol[t]["idle_minutes"])):
                oplog.log("llm_cv", "sllm_idle_stop", where="reaper", **r)
        except Exception as e:                                 # noqa: BLE001  a reclaim failure is non-fatal
            print(_i18n.t("server._sllm_reaper_loop.failed", error_type=str(type(e).__name__), error=str(e)))


def _sllm_on_connect(where: str) -> list:
    """Prepares in advance only the targets with policy on_connect that are in use now (resource checks are done by the preparation step). Returns: the tasks started."""
    if SLLM is None or CFG.no_edge:
        return []
    pol, need, out = _sllm_policy(), _sllm_needed(), []
    for t in SL.TARGETS:
        if pol[t]["mode"] == "on_connect" and need[t]["needed"]:
            j, co = SLLM.prepare(t, f"on_connect:{where}", requested_by="on_connect")
            out.append({"target": t, "job_id": j["job_id"], "coalesced": co})
    return out


@app.get("/api/sllm/capabilities")
async def api_sllm_capabilities():
    """The sLLM preparation contract — targets, policy, state, cancellation, error codes. The policy applies **only to this server instance** (check with server)."""
    return {"targets": {"request_server": _i18n.t("server.api_sllm_capabilities.target_request_server"),
                        "analysis_device": _i18n.t("server.api_sllm_capabilities.target_analysis_device")},
            "modes": {"on_demand": _i18n.t("server.api_sllm_capabilities.mode_on_demand"), "on_connect": _i18n.t("server.api_sllm_capabilities.mode_on_connect"),
                      "manual": _i18n.t("server.api_sllm_capabilities.mode_manual")},
            "idle_minutes": {"min": 0, "max": 120, "zero": _i18n.t("server.api_sllm_capabilities.idle_zero"), "rule": _i18n.t("server.api_sllm_capabilities.idle_rule")},
            "states": list(SL.STATES), "error_codes": SL.ACTIONS, "cancel_supported": True, "coalesce": True,
            "readiness": _i18n.t("server.api_sllm_capabilities.readiness"),
            "api": {"status": "GET /api/sllm/status[?refresh=1]", "prepare": "POST /api/sllm/prepare {target, purpose?, command_id?, expected_policy_revision?}",
                    "job": "GET /api/sllm/jobs/{job_id}", "cancel": "POST /api/sllm/jobs/{job_id}/cancel",
                    "policy": "GET·PUT /api/sllm/policy {request_server?, analysis_device?, expected_revision?}"},
            "defaults": _sllm_default_policy(), "policy_revision": _sllm_policy_rev(), "server": _server_identity()}


@app.get("/api/sllm/status")
async def api_sllm_status(refresh: int = 0):
    return await asyncio.to_thread(_sllm_status, bool(refresh))


@app.post("/api/sllm/prepare")
async def api_sllm_prepare(req: Request):
    """Start preparation — an async task ID. If the same runtime is already being prepared, joins that task (coalesced). If already ready, ready right away.
    With command_id, a resend returns the same task (no duplicate startup). Explicit preparation works even in manual mode."""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    t = b.get("target")
    if t not in SL.TARGETS:
        return JSONResponse({"error": _i18n.t("server.api_sllm_prepare.bad_target", targets=', '.join(SL.TARGETS))}, status_code=400)
    cmd_id, early = _cmd_begin("sllm_prepare", b)
    if early is not None:
        return early
    try:
        if b.get("expected_policy_revision") and b["expected_policy_revision"] != _sllm_policy_rev():
            return _cmd_reject(cmd_id, _i18n.Msg("server.api_sllm_prepare.policy_changed"), 409, recheck=True)
        j, coalesced = SLLM.prepare(t, str(b.get("purpose") or "api")[:40], requested_by="api")
        result = {"ok": True, "job_id": j["job_id"], "runtime_id": j["runtime_id"], "state": j["state"], "coalesced": coalesced,
                  "subscribers": j["subscribers"], "command_id": cmd_id, "command_tracked": bool(cmd_id), "server": _server_identity(),
                  "how": {"progress": f"GET /api/sllm/jobs/{j['job_id']}", "cancel": f"POST /api/sllm/jobs/{j['job_id']}/cancel"}}
        _cmd_finish(cmd_id, "done", True, result=result)
        return JSONResponse(result, status_code=202)
    finally:
        _cmd_close_stray(cmd_id)


@app.get("/api/sllm/jobs/{job_id}")
async def api_sllm_job(job_id: str):
    j = SLLM.job(job_id) if SLLM else None
    return j if j else JSONResponse({"error": _i18n.t("server.api_sllm_job.not_found")}, status_code=404)


@app.post("/api/sllm/jobs/{job_id}/cancel")
async def api_sllm_job_cancel(job_id: str):
    """Cancel: if other requests wait on the same preparation, only this request drops out and preparation continues. Cleans up only processes this task started."""
    try:
        return SLLM.cancel(job_id)
    except SL.SllmError as e:
        return JSONResponse({"error": str(e)}, status_code=404)


@app.get("/api/sllm/policy")
async def api_sllm_policy():
    return {"policy": _sllm_policy(), "revision": _sllm_policy_rev(), "defaults": _sllm_default_policy(),
            "stored": _sllm_policy_path().is_file(), "server": _server_identity()}


@app.put("/api/sllm/policy")
async def api_sllm_policy_put(req: Request):
    """**Applies** the run mode and idle time (different from saving a preference). The app records the response's server·revision and checks them on reconnect."""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    cur = _sllm_policy(); prev = _sllm_policy_rev(cur)
    if b.get("expected_revision") and b["expected_revision"] != prev:
        return JSONResponse({"error": _i18n.t("server.api_sllm_policy_put.changed"), "revision": prev, "recheck": True}, status_code=409)
    new = json.loads(json.dumps(cur))
    for t in SL.TARGETS:
        v = b.get(t)
        if v is None:
            continue
        if not isinstance(v, dict):
            return JSONResponse({"error": _i18n.t("server.api_sllm_policy_put.not_object", target=str(t))}, status_code=400)
        if "mode" in v:
            if v["mode"] not in SL.MODES:
                return JSONResponse({"error": _i18n.t("server.api_sllm_policy_put.bad_mode", target=str(t), modes=', '.join(SL.MODES))}, status_code=400)
            new[t]["mode"] = v["mode"]
        if "idle_minutes" in v:
            m = v["idle_minutes"]
            if not isinstance(m, int) or isinstance(m, bool) or not 0 <= m <= 120:
                return JSONResponse({"error": _i18n.t("server.api_sllm_policy_put.bad_idle", target=str(t))}, status_code=400)
            new[t]["idle_minutes"] = m
        if t == "request_server" and "model_path" in v:
            mp = v["model_path"]
            if mp is not None and not (isinstance(mp, str) and mp.endswith(".gguf") and os.path.isabs(mp) and os.path.isfile(mp)):
                return JSONResponse({"error": _i18n.t("server.api_sllm_policy_put.bad_model_path")}, status_code=400)
            new[t]["model_path"] = mp
    _sllm_policy_write(new)
    kicked = await asyncio.to_thread(_sllm_on_connect, "policy")
    oplog.log("llm_cv", "sllm_policy", revision=_sllm_policy_rev(new), previous=prev, policy=new)
    return {"ok": True, "policy": new, "revision": _sllm_policy_rev(new), "previous_revision": prev, "server": _server_identity(),
            "applied_at": time.strftime("%Y-%m-%d %H:%M:%S"), "prepared": kicked,
            "note": _i18n.t("server.api_sllm_policy_put.note")}


def _sllm_policy_write(new: dict):
    p = _sllm_policy_path(); p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp"); tmp.write_text(json.dumps({**new, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False, indent=1),
                                                     encoding="utf-8"); tmp.replace(p)


# ---------------------------------------------------------------- Local LLM helper
# Choose, download and apply an LLM that runs on this PC, without an external LLM (keys, fees) (deploy/pc_tools/local_llm.py). Listing and recommendations use no network;
# downloads happen only on an install request. Applying: PC local mode = the edge_llm deploy path (verify, rollback), remote device mode = the model path of the request server policy.
import local_llm as LLMH  # noqa: E402


def _local_llm_active_path() -> str | None:
    """The GGUF this PC's local LLM uses now"""
    if CFG.no_edge:
        return None
    if orch.is_local(CFG.jetson):
        return (R.llm_layer(R.load_manifest(fd.DEVICE)) or {}).get("path")
    return _sllm_policy()["request_server"].get("model_path")


def _local_llm_link_dirs() -> list:
    """Hard-link locations to delete along with a model — the runtime LLM folder in PC local mode (deploy places hard links there)"""
    return [Path(os.path.expanduser(fd.LLM_DIR))] if (not CFG.no_edge and orch.is_local(CFG.jetson)) else []


def _local_llm_progress():
    """Download progress into the job state (JOB.progress) — broadcast once per second; notice sentences go to the job log"""
    last = {"t": 0.0}

    def say(stage, label="", done=0, total=None, rate_mb_s=None, eta_s=None, note=None):
        # label · note: plain text or a sentence (Msg — local_llm was called with msgs=True). Fields and lines get the original text; the id and values go in hidden fields
        if note:
            _job_line(_i18n.joined([label, note], ": ") if isinstance(label, _i18n.Msg) or isinstance(note, _i18n.Msg) else f"{label}: {note}")
            return
        now = time.monotonic()
        prog = {"stage": stage, "label": _i18n.source_text(label), "done_mb": round(done / 2**20), "total_mb": round(total / 2**20) if total else None,
                "pct": round(100 * done / total, 1) if total else None, "rate_mb_s": rate_mb_s, "eta_s": eta_s}
        with _lock:
            JOB["progress"] = prog
            JOB["_msgs"] = _side_with(JOB["_msgs"], "progress.label", label, prog["label"])
        if now - last["t"] >= 1.0 or (total and done >= total):
            last["t"] = now
            _broadcast("job", {"job": _job_public()})
    return say


def _local_llm_target() -> str:
    return "sample" if CFG.no_edge else ("pc_local" if orch.is_local(CFG.jetson) else "remote_device")


def _local_llm_observed() -> dict:
    """The local LLM actually in use now — the configured model (manifest, policy) and the model the running runtime reports are given separately (not assumed to be the same)"""
    conf, o = _local_llm_active_path(), {}
    rid = SLLM.target_rt.get("request_server") if SLLM else None
    if rid:
        try:
            o = SLLM.observe(rid, refresh=True)
        except Exception:                                        # noqa: BLE001
            o = {}
    return {"configured": os.path.basename(conf) if conf else None,
            "running": os.path.basename(str(o["model_id"])) if o.get("model_id") else None, "runtime_state": o.get("state")}


class _LocalLLMJobFailed(RuntimeError):
    """Install job failure — puts the failed stage, whether the previous model was restored, and the actually active model in the command receipt"""

    def __init__(self, msg, detail: dict):
        super().__init__(_i18n.source_text(msg))                 # the text is the original (Korean) — a sentence (Msg) goes to .msg (hidden fields of the job slot and receipt)
        self.detail, self.msg = detail, msg if isinstance(msg, _i18n.Msg) else None


class _MsgExit(SystemExit):
    """Refusal of an install job (SystemExit — the job slot and receipt become rejected). The text is the original (Korean); the id and values go to .msg."""

    def __init__(self, msg):
        super().__init__(_i18n.source_text(msg))
        self.msg = msg if isinstance(msg, _i18n.Msg) else None


_LLM_MUTEX = threading.Lock()           # install jobs and deletion block each other (same files, same runtime)


def _local_llm_expected_mismatch(b: dict):
    """Are the server and apply target the app checked the same as the server that received this? If not, (reason, sentence, current value). Neither changes within this process, so
    the check right before acceptance (job start in the same synchronous section) is the check at the change boundary."""
    sid = b.get("expected_server_instance_id")
    if sid is not None and sid != SERVER_INFO["instance_id"]:
        return "server_instance_mismatch", _i18n.Msg("command.app_checked_other_server"), {"server_instance_id": SERVER_INFO["instance_id"]}
    tgt = b.get("expected_target")
    if tgt is not None and tgt != _local_llm_target():
        return "target_mismatch", _i18n.Msg("local_llm.target_mismatch", checked=str(tgt), now=str(_local_llm_target())), {"target": _local_llm_target()}
    return None


def _switch_failed(msg) -> RuntimeError:
    """The request-interpretation server could not be switched: a plain RuntimeError as before (its type name is part of the job's failure text and of
    the receipt's error_code), its text the source text, and the sentence (Msg) on .msg, so the job line that reports it renders in the language of
    whoever reads the job (an English line no longer carries a Korean reason)."""
    e = RuntimeError(_i18n.source_text(msg))
    e.msg = msg
    return e


def _request_switch(model_path: str | None) -> dict:
    """Remote device mode: sets the request-interpretation server's (this PC's) local LLM to model_path (None = default interpretation). Writes the policy and config; if it is running, stops it (only if this server started it),
    prepares it again and then checks the actual model. Raises on failure."""
    pol = _sllm_policy()
    pol["request_server"]["model_path"] = model_path
    _sllm_policy_write(pol)
    _request_llm_config()                                        # rewrite the config file right away — writing it only right before startup makes the old model still running look 'ready'
    rid = SLLM.target_rt.get("request_server")
    o = SLLM.observe(rid, refresh=True) if rid else {}
    if o.get("pid"):
        st = SLLM.stop(rid)
        if not st.get("stopped"):
            raise _switch_failed(_i18n.Msg("server._request_switch.switch_failed", reason=str(st.get('reason'))))
    j, _ = SLLM.prepare("request_server", "local_llm_install", requested_by="local_llm")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 600:
        j = SLLM.job(j["job_id"]) or j
        if j.get("state") in ("ready", "failed", "cancelled"):
            break
        time.sleep(2)
    o = SLLM.observe(rid, refresh=True) if rid else {}
    if j.get("state") != "ready" or o.get("model_matches") is False:
        raise _switch_failed(_i18n.Msg("server._request_switch.prepare_failed", state=str(j.get('state')), error=str(j.get('error') or ''), model=str(o.get('model_id'))))
    return {"job_id": j.get("job_id"), "state": j.get("state"), "model_id": o.get("model_id")}


def _local_llm_fail_detail(stage: str, e: Exception, target: str) -> dict:
    """Failure receipt: at which stage, whether it went back to the previous model (True·False·not_needed·no_previous·unknown), and the model actually in use now."""
    restored = getattr(e, "restored_previous", None)
    jstage = JOB.get("stage")
    if stage in ("prepare", "runtime", "download") or (stage == "apply" and target == "pc_local" and restored is None
                                                       and jstage not in ("restart", "record", "commit")):
        restored = "not_needed"                                  # config and runtime not touched yet
    det = {"failed_stage": stage + (f":{e.stage}" if getattr(e, "stage", None) and stage == "apply" else ""),
           "restored_previous": "unknown" if restored is None else restored, "target": target,
           "active_model": _local_llm_observed(), "error_code": getattr(e, "code", None) or type(e).__name__,
           "server_instance_id": SERVER_INFO["instance_id"]}
    det["saved"] = False if det["restored_previous"] in (True, "not_needed", "no_previous") else "unknown"
    return det


def _local_llm_job(body: dict) -> dict:
    with _LLM_MUTEX:
        return _local_llm_job_locked(body)


def _local_llm_job_locked(body: dict) -> dict:
    cat = LLMH.load_catalog()
    hw = LLMH.hardware()
    target = _local_llm_target()
    with _lock:
        JOB["progress"] = None
        JOB["_msgs"] = _side_with(JOB["_msgs"], "progress.label", None, None)
    stage = "prepare"
    try:
        mid = body.get("model") or "auto"
        if mid == "auto":
            rec = LLMH.recommend(cat, hw, 0 if LLMH.installed_runtime() else 800, msgs=True)
            if not rec["id"]:
                raise _MsgExit(rec["why"])
            mid = rec["id"]
            _job_line(_i18n.Msg("local_llm.job.recommended", model=str(mid), why=rec["why"]))
        m = LLMH.get_model(cat, mid, msgs=True)
        rt = LLMH.runtime_for(cat, m)
        # vision: true — also download the image input file (projector). Not downloaded by default (turned on after the app shows its size and lets the user choose). Even if it fails, the text model's install still completes.
        want_vision = body.get("vision") is True and LLMH.mmproj_path(m) is not None
        f = LLMH.fit(m, hw, (0 if rt else 800) + (LLMH.mmproj_need_mb(m) if want_vision else 0), msgs=True)
        if f["verdict"] == "too_big" and not body.get("force"):
            raise _MsgExit(_i18n.Msg("local_llm.job.too_big", title=str(m["title"]), verdict=f["label"], vram_mb=str(f["need_vram_mb"]), ram_mb=str(f["need_ram_mb"])))
        if not f["disk_ok"]:
            raise _MsgExit(_i18n.Msg("local_llm.job.disk_short", disk_mb=str(f["disk_need_mb"])))
        _job_line(_i18n.Msg("local_llm.job.chosen", title=str(m["title"]), file=str(m["file"]), size_mb=str(m["size_mb"]), license=str(m["license"]),
                            verdict=f["label"], target=str(target)))
        cancel = lambda: bool(JOB.get("cancel_requested"))     # noqa: E731 — the download checks this for every chunk
        say = _local_llm_progress()
        if not rt:
            stage = "runtime"
            _job_cancel_check("runtime")
            v, why = LLMH.pick_variant(hw, cat, msgs=True)
            _job_line(_i18n.Msg("local_llm.job.runtime_install", tag=str(cat["runtime"]["tag"]), variant=str(v), why=why,
                                size_mb=str(cat["runtime"]["variants"][v]["size_mb"])))
            rt = LLMH.install_runtime(cat, hw=hw, progress=say, cancel=cancel, msgs=True)
            rt = {**rt, "source": "efantas"}
            if rt.get("warning"):
                _job_line(_sub(LLMH.runtime_warning(rt["warning"], msgs=True), "⚠"))
        else:
            _job_line(_i18n.Msg("local_llm.job.runtime_reused", build=str(rt.get("build")), source=str(rt.get("source"))))
        stage = "download"
        if _job_cancel_check("download"):
            raise fd.DeployCancelled("download", {"note": _i18n.Msg("local_llm.cancel.nothing_changed")})
        _job_line(_i18n.Msg("local_llm.job.download"))
        res = LLMH.install_model(cat, mid, progress=say, cancel=cancel, vision=want_vision, msgs=True)
        _job_line(_sub(_i18n.Msg("local_llm.job.verified", path=str(res["path"]))))
        if res.get("mmproj"):
            _job_line(_sub(_i18n.Msg("local_llm.job.mmproj_path", path=str(res["mmproj"]["path"]))))
        elif res.get("mmproj_error"):
            _job_line(_sub(_i18n.Msg("local_llm.job.mmproj_failed", code=str(res["mmproj_error"]["code"]), body="{model, vision: true, apply: false}"), "⚠"))
        out = {"model": mid, "title": m["title"], "license": m["license"], "installed": res, "target": target,
               "server_instance_id": SERVER_INFO["instance_id"],
               "runtime": {k: rt.get(k) for k in ("tag", "build", "variant", "source", "server")}}
        if body.get("apply") is False:
            return {**out, "applied": None, "active_model": _local_llm_observed()}
        stage = "apply"
        _job_line(_i18n.Msg("local_llm.job.apply"))
        if target == "pc_local":
            with contextlib.redirect_stdout(_Tee(sys.stdout)):
                dep = LLMH.apply_local(m, rt, host=CFG.jetson, cancel_check=_job_cancel_check, verdict=f["verdict"])
            out["applied"] = {"target": "pc_local", "verified": dep.get("verified"), "params": dep.get("params")}
        else:                                                   # remote device mode: set the request-interpretation server's (this PC's) local LLM to this model
            if _job_cancel_check("commit"):
                raise fd.DeployCancelled("record", {"note": _i18n.Msg("local_llm.cancel.model_kept")})
            prev = _sllm_policy()["request_server"].get("model_path")
            try:
                prep = _request_switch(res["path"])
            except Exception as e:                              # revert to the previous policy — report the result as it is
                _job_line(_i18n.Msg("server._local_llm_job_locked.apply_failed_reverting", error=_i18n.msg_of(e) or str(e)))
                try:
                    if prev is None and _request_llm_model()[0] is None:
                        pol = _sllm_policy(); pol["request_server"]["model_path"] = None; _sllm_policy_write(pol)
                        restored = "no_previous"
                    else:
                        _request_switch(prev)
                        restored = True
                except Exception as e2:                         # noqa: BLE001
                    _job_line(_i18n.Msg("server._local_llm_job_locked.restore_failed", error=_i18n.msg_of(e2) or str(e2)))
                    restored = False
                e.restored_previous = restored
                raise
            out["applied"] = {"target": "remote_device", "policy_revision": _sllm_policy_rev(), "model_id": prep.get("model_id"),
                              "prepare": {k: prep.get(k) for k in ("job_id", "state")}}
        stage = "check"
        if body.get("check", True):
            _job_line(_i18n.Msg("local_llm.job.check"))
            try:
                qc = LLMH.quick_check("http://127.0.0.1:8080/v1/chat/completions", mid, msgs=True)
                for r_ in qc["rows"]:                           # request sentences and verdict reasons (eval_interpret) are measurement data, so they are inserted as original
                    _job_line(_sub(_i18n.Msg("local_llm.job.check_pass", text=str(r_["text"]), seconds=str(r_["seconds"])) if r_["pass"]
                                   else _i18n.Msg("local_llm.job.check_fail", text=str(r_["text"]), seconds=str(r_["seconds"]),
                                                  why=r_["why"] if isinstance(r_["why"], _i18n.Msg) else str(r_["why"]))))
                _job_line(_sub(_i18n.Msg("local_llm.job.check_total", passed=str(qc["passed"]), total=str(qc["total"]))))
            except Exception as e:                              # noqa: BLE001  applying is done — a check failure is recorded in the result and the job succeeds
                qc = {"error": f"{type(e).__name__}: {e}"[:300], "passed": None, "total": len(LLMH.QUICK_CASES)}
                _job_line(_sub(_i18n.Msg("local_llm.job.check_error", error=str(qc["error"]))))
            out["quick_check"] = qc
        out["active_model"] = _local_llm_observed()
        oplog.log("llm_cv", "local_llm_install", model=mid, hf_id=m["hf_id"], revision=m["revision"], license=m["license"], target=target,
                  runtime=out["runtime"].get("build"), applied=(out.get("applied") or {}).get("target"),
                  quick_check=(out.get("quick_check") or {}).get("passed"))
        return out
    except LLMH.Cancelled as e:
        raise fd.DeployCancelled(e.stage, {"note": _i18n.Msg("local_llm.cancel.part_kept"), "restored_previous": "not_needed",
                                           "target": target, "active_model": _local_llm_observed()}) from e
    except fd.DeployCancelled as e:
        e.partial = {"restored_previous": "not_needed", **(e.partial or {}), "target": target, "active_model": _local_llm_observed()}
        raise
    except SystemExit:
        raise
    except LLMH.LocalLLMError as e:
        if e.code in ("unknown_model", "unsupported_platform", "unknown_variant", "gated", "in_use"):
            raise _MsgExit(_i18n.joined([e.msg, f"({e.code})"], " ") if e.msg is not None else f"{e} ({e.code})") from e
        raise _LocalLLMJobFailed(_i18n.joined([e.code, e.msg], ": ") if e.msg is not None else f"{e.code}: {e}", _local_llm_fail_detail(stage, e, target)) from e
    except Exception as e:
        raise _LocalLLMJobFailed(f"{type(e).__name__}: {e}", _local_llm_fail_detail(stage, e, target)) from e


@app.get("/api/llm/local")
async def api_llm_local():
    """Local LLM helper — this PC's specs, runtime, measured list (fits · installed · in use) and recommendation. Uses no network."""
    import safety_chat as sc
    ov = await asyncio.to_thread(LLMH.overview, None, None, _local_llm_active_path(), True)    # msgs=True — sentences come as ids and values and are rendered in the requested language below
    ov["mode"] = _local_llm_target()
    ov["external_llm_configured"] = bool(sc.EXT_URL and sc.EXT_KEY)
    ov["install_supported"] = not CFG.no_edge
    ov["how"] = {"install": _i18n.Msg("local_llm.how.install", call="POST /api/llm/local/install {model: <id>|'auto', command_id?, apply?: true, check?: true, "
                                                                  "vision?: false, expected_server_instance_id?, expected_target?: pc_local|remote_device} → 202",
                                      progress="GET /api/device/job(job.progress)", result="GET /api/device/command/{command_id}"),
                 "vision": _i18n.Msg("local_llm.how.vision", body="{model, vision: true, apply: false}"),
                 "cancel": _i18n.Msg("local_llm.how.cancel", call="POST /api/device/job/cancel {command_id}"),
                 "remove": _i18n.Msg("local_llm.how.remove", call="POST /api/llm/local/remove {model: <id>, command_id?, expected_server_instance_id?, expected_target?}"),
                 "use": _i18n.Msg("local_llm.how.use")}
    ov["server"] = _server_identity()
    return _i18n.resolve(ov)


@app.post("/api/llm/local/install")
async def api_llm_local_install(req: Request):
    """Local LLM install — runtime (if missing or outdated) → model download, SHA-256 check → apply → interpretation check. It takes long, so it only accepts with 202.
    409 if expected_server_instance_id·expected_target differ from now."""
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if CFG.no_edge:
        return _sample_blocked(_i18n.t("server.api_llm_local_install.sample_what"), _i18n.Msg("local_llm.sample_blocked.install"))
    mid = body.get("model") or "auto"
    if mid != "auto" and mid not in {m["id"] for m in LLMH.load_catalog()["models"]}:
        return JSONResponse({"error": _i18n.t("local_llm.unknown_model", model=str(mid)), "how": _i18n.t("local_llm.how.model_ids")}, status_code=400)
    cmd_id, early = _cmd_begin("local_llm_install", body)
    if early is not None:
        return early
    bad = _local_llm_expected_mismatch(body)
    if bad:
        return _cmd_reject(cmd_id, bad[1], 409, recheck=True, retryable=False, reason=bad[0], extra=bad[2])
    title = _i18n.Msg("local_llm.job.title", model=str(mid))
    if not _start_job("local_llm", title, _local_llm_job, body, cmd_id=cmd_id):
        return _cmd_reject(cmd_id, _job_running_msg(), 409, retryable=True, reason="job_running")
    return JSONResponse({"ok": True, "state": "in_progress", "kind": "local_llm", "command_id": cmd_id, "command_tracked": bool(cmd_id),
                         "target": _local_llm_target(), "server_instance_id": SERVER_INFO["instance_id"],
                         "job": {"kind": "local_llm", "title": _i18n.text_of(title)},
                         "note": _i18n.text_of(_i18n.sentences(_i18n.Msg("local_llm.install_accepted",
                                                                         result=f"GET /api/device/command/{cmd_id}" if cmd_id else "GET /api/device/job"),
                                                               _i18n.Msg("command.record_note")))},
                        status_code=202)


def _job_running_msg():
    """Refusal saying another job holds the slot — a sentence if that job's title has an id (the title in the requested language too), otherwise the original (Korean) text (a Korean title is not put into another language's template)"""
    with _lock:
        title = _i18n.kept(JOB, "title", side=JOB["_msgs"])
    return _i18n.Msg("device_job.other_running", title=title) if isinstance(title, _i18n.Msg) else _i18n.source_text(_i18n.Msg("device_job.other_running", title=str(title)))


@app.post("/api/llm/local/remove")
async def api_llm_local_remove(req: Request):
    """Deletes installed model files (reclaims disk). The model in use is not deleted. Hard links in the runtime folder are deleted too.
    Tracked by command_id (a resend with the same id gets the same result), and never runs at the same time as an install job."""
    b = await req.json()
    if not isinstance(b, dict) or not b.get("model"):
        return JSONResponse({"error": _i18n.t("local_llm.remove.body", body="{model: <id>}")}, status_code=400)
    if CFG.no_edge:
        return _sample_blocked(_i18n.t("server.api_llm_local_remove.sample_what"), _i18n.Msg("local_llm.sample_blocked.remove"))
    cmd_id, early = _cmd_begin("local_llm_remove", b)
    if early is not None:
        return early
    try:
        bad = _local_llm_expected_mismatch(b)
        if bad:
            return _cmd_reject(cmd_id, bad[1], 409, recheck=True, retryable=False, reason=bad[0], extra=bad[2])
        if not _LLM_MUTEX.acquire(blocking=False):
            return _cmd_reject(cmd_id, _i18n.Msg("local_llm.remove.while_installing"), 409, retryable=True, reason="job_running")
        try:
            def _remove():
                cat, vp = LLMH.load_catalog(), _vision_active_paths()
                m = next((x for x in cat["models"] if x["id"] == b["model"]), None)
                mine = {os.path.realpath(str(p)) for p in ((LLMH.model_path(m), LLMH.mmproj_path(m)) if m else ()) if p}
                if mine & {os.path.realpath(p) for p in vp}:
                    raise LLMH.LocalLLMError("in_use_vision", _i18n.Msg("local_llm.remove.in_use_vision", title=str(m["title"])))
                return LLMH.remove_model(cat, b["model"], {_local_llm_active_path()} | vp, _local_llm_link_dirs(), msgs=True)
            out = await asyncio.to_thread(_remove)
        except LLMH.LocalLLMError as e:
            return _cmd_reject(cmd_id, e.msg if e.msg is not None else str(e), 409 if e.code in ("in_use", "in_use_vision") else 404, retryable=e.code == "in_use_vision",
                               reason="in_use" if e.code == "in_use_vision" else e.code)
        finally:
            _LLM_MUTEX.release()
        result = {"ok": True, "kind": "local_llm_remove", "command_id": cmd_id, "command_tracked": bool(cmd_id), "target": _local_llm_target(),
                  "server_instance_id": SERVER_INFO["instance_id"], **out}
        _cmd_finish(cmd_id, "done", True, result=result)
        oplog.log("llm_cv", "local_llm_remove", command_id=cmd_id, **_i18n.resolve_source(out))     # the log gets the original (Korean) text — a sentence (Msg) is not passed as is
        return _i18n.resolve(result)
    finally:
        _cmd_close_stray(cmd_id)


def _sllm_idle_stop() -> bool:
    """Whether to stop the edge sLLM after a search ends. Default: Jetson (unified memory) = stop, PC local = keep (it doubles as the server compile fallback).
    Change with EFANTAS_SLLM_IDLE=stop|keep."""
    pol = (os.environ.get("EFANTAS_SLLM_IDLE") or "").lower()
    if pol in ("stop", "keep"):
        return pol == "stop"
    return not orch.is_local(CFG.jetson) and not CFG.no_edge


RUNNER_GRACE_S = 150.0          # time to wait for the supervisor to revive the runner after a crash or reboot (Jetson cron 1 minute + @reboot 40 s)
CRASH_LIMIT, CRASH_WINDOW_S = 3, 300.0
CRASHES: dict = {}
LOCAL_SUP_S = 20.0


def _on_runner_gone(gen, rid):
    """The runner is not visible — on a **normal exit** (the runner's .runner_exit.json marker · input lost), end the search and clear autostart.
    If it vanished without a marker it is an **abnormal exit**: keep autostart and let the supervisor (Jetson cron / PC server supervisor) revive it during the grace period.
    3 times within 5 minutes counts as repeated abnormal exits and it stops (previously anything was treated as 'ended' and autostart was deleted, which prevented revival)."""
    try:
        mark = orch.read_exit_marker(CFG.jetson)
    except Exception:                                          # noqa: BLE001
        mark = None
    lost = _recent_input_loss(rid)
    clean = bool(lost) or bool(mark and (not rid or not mark.get("run_id") or mark.get("run_id") == rid))
    if clean:
        if lost:                                               # the runner reported input loss and ended — distinguished from end of file / error
            _set_status("ended", _i18n.source_text(_i18n.Msg("server._on_runner_gone.input_lost", camera=str(lost.get('camera')), reason=str(lost.get('reason')))), gen,
                        code="input_lost", params={"camera": lost.get("camera"), "reason": lost.get("reason")})
            _run_end(rid, f"input lost: {lost.get('camera')} {lost.get('reason')}")
        else:
            _set_status("ended", _i18n.source_text(_i18n.Msg("server._on_runner_gone.ended_clean",   # an unknown reason code is shown as it is (None as 'None', as the f-string did)
                                                             why={"eos": _i18n.Msg("server._on_runner_gone.reason_eos"), "signal": _i18n.Msg("server._on_runner_gone.reason_signal"),
                                                                  "input_lost": _i18n.Msg("server._on_runner_gone.reason_input_lost")}.get(mark.get("reason")) or str(mark.get("reason")))), gen,
                        code="runner_ended", params={"reason": mark.get("reason")})
            _run_end(rid, f"runner exited ({mark.get('reason')})")
        _after_runner_exit(gen, rid)
        return
    now, mono = time.time(), time.monotonic()                 # the grace end below is kept on both: grace_until (shown) and _grace_mono (judged)
    hist = [t for t in CRASHES.get(rid, []) if mono - t < CRASH_WINDOW_S] + [mono]
    CRASHES[rid] = hist
    local = orch.is_local(CFG.jetson)
    oplog.log("llm_cv", "runner_crash", run_id=rid, count=len(hist), local=local)
    if len(hist) >= CRASH_LIMIT:
        _set_status("error", _i18n.source_text(_i18n.Msg("server._on_runner_gone.crashed_repeatedly", minutes=str(int(CRASH_WINDOW_S // 60)), count=str(len(hist)), log=str(orch.runner_log(CFG.jetson)))), gen,
                    code="runner_crashed_repeatedly", params={"minutes": int(CRASH_WINDOW_S // 60), "count": len(hist), "log": str(orch.runner_log(CFG.jetson))})
        _run_end(rid, "runner crashed repeatedly")
        _after_runner_exit(gen, rid)
        return
    with _lock:
        s = STATE["search"]
        if s and (gen is None or s.get("generation") == gen):
            s["grace_until"] = now + RUNNER_GRACE_S; s["gone_check"] = False
            s["_grace_mono"] = mono + RUNNER_GRACE_S
        if s and (gen is None or s.get("generation") == gen) and s.get("status") == "running":   # a step of this search that changed the state meanwhile (a calibration restart) keeps its own outcome
            _search_msg(s, _i18n.source_text(_i18n.Msg("server._on_runner_gone.crash_recovering",
                                                       who=_i18n.Msg("server.top.supervisor_this_pc" if local else "server.top.supervisor_device"),
                                                       n=str(len(hist)), limit=str(CRASH_LIMIT))),
                        code="runner_crashed_recovering", params={"supervisor": "server" if local else "device", "count": len(hist), "limit": CRASH_LIMIT})
    _broadcast("state", {"search": _search_public()})
    if local:
        threading.Thread(target=_local_supervise_once, daemon=True).start()


def _local_supervise_once() -> str:
    """One pass of the PC local runtime supervisor (the counterpart of Jetson's efantas_watchdog): if autostart exists but there is no runner, revive it with the same arguments;
    if a search is on but the analysis device sLLM is off, prepare it per policy; and look after the local agent. The server itself is revived by systemd (Restart=always)."""
    if CFG.no_edge or not orch.is_local(CFG.jetson):
        return "skip"
    r = orch.restart_from_autostart(CFG.jetson)
    if r == "started":
        oplog.log("llm_cv", "local_supervisor", action="runner_restarted")
        changed = False
        with _lock:
            s = STATE["search"]
            if s and s.get("status") == "running":
                s["grace_until"] = time.time() + 60
                s["_grace_mono"] = time.monotonic() + 60
                _search_msg(s, _i18n.source_text(_i18n.Msg("server._local_supervise_once.revived")), code="runner_revived")
                changed = True
        if changed:                                            # to stream watchers as well (message_code becomes runner_revived)
            _broadcast("state", {"search": _search_public()})
    if r == "running" and SLLM is not None and _sllm_policy()["analysis_device"]["mode"] != "manual" \
            and _runner_reported(RUNNER.get("run_id") or ""):           # only after the runner has loaded its engines (fixed startup order)
        o = SLLM.observe(SLLM.target_rt["analysis_device"], refresh=True)
        if o.get("state") == "stopped":
            SLLM.acquire("analysis_device", "search", "edge_alert")
            SLLM.prepare("analysis_device", "supervisor", requested_by="local_supervisor")
    _local_agent_start()
    return r


def _local_supervisor_loop():
    while True:
        time.sleep(LOCAL_SUP_S)
        try:
            _local_supervise_once()
        except Exception as e:                                 # noqa: BLE001  a supervision failure is non-fatal
            print(_i18n.t("server._local_supervisor_loop.failed", error_type=str(type(e).__name__), error=str(e)))


def _after_runner_exit(gen=None, run_id=None):
    """After the runner ended on its own (end of file · input lost · error): delete the device's autostart.json, then clean up the idle sLLM.
    Without deleting it, the device supervisor (efantas_watchdog, 1 minute) sees 'search in progress' and revives the sLLM — in a measurement it restarted 2 s after the idle stop.
    **Inside RUN_LOCK** it rechecks the generation and run id, and if a new search was accepted in between (e.g. a no-runner report arrived while a replacing search waited for the stop), it touches nothing
    — the new deploy manages its own stop and autostart and needs the sLLM too. RUN_LOCK is an RLock, so stop_remote_search may take it again."""
    with orch.RUN_LOCK:
        with _lock:
            cur = (STATE["search"] or {})
            stale = (gen is not None and cur.get("generation") != gen) or (run_id is not None and RUNNER.get("run_id") != run_id)
        if stale:
            oplog.log("llm_cv", "runner_exit_cleanup", skipped=_i18n.source_text(_i18n.Msg("server._after_runner_exit.skipped_new_search")), generation=cur.get("generation"), was=gen); return
        try:
            left = orch.stop_remote_search(CFG.jetson)         # the runner is already gone — the point is deleting autostart and clearing the auto-stop timer
            oplog.log("llm_cv", "runner_exit_cleanup", runners_left=list(left or []))
        except Exception as e:                                 # noqa: BLE001  non-fatal
            oplog.log("llm_cv", "runner_exit_cleanup", error=f"{type(e).__name__}: {e}"[:120])
    _sllm_after_search_end("runner_exited", gen)


def _sllm_after_search_end(where: str, gen: int | None = None):
    """Search end: only releases the analysis device sLLM's 'in use by search' mark. Stopping is done by idle reclaim per policy (idle_minutes).
    Previously it was stopped right here (Jetson). The current default policy also stops it on Jetson after 1 idle minute — not if a shared consumer (interpretation, another search) exists."""
    with _lock:
        cur = (STATE["search"] or {})
        busy = cur.get("status") in ("deploying", "running") and (gen is None or cur.get("generation") != gen)
    if busy:                                                   # a new search already holds the same mark ("search") — releasing it would remove that search's mark
        oplog.log("llm_cv", "sllm_released", where=where, skipped=_i18n.source_text(_i18n.Msg("server._sllm_after_search_end.skipped_new_search")), generation=cur.get("generation")); return
    if SLLM is not None:
        SLLM.release("search")
    oplog.log("llm_cv", "sllm_released", where=where)


def _runtime_mark_unloaded(run_id: str | None):
    """Turns that run's layers in the current display (MON.runtime) from loaded → unloaded. Every path where the end is confirmed goes through this."""
    if not run_id:
        return
    with _lock:
        for key in ("runtime", "runtime_pending"):
            rep = MON.get(key)
            if rep and rep.get("run_id") == run_id:
                for L in rep.get("layers") or []:
                    if L.get("load_state") == "loaded":
                        L["load_state"] = "unloaded"


def _run_end(run_id: str | None, reason: str, live: bool = True):
    """Closes the run — leaves it alone if already closed (the first end reason is the truth). The live load state is closed together with the manifest.
    live=False is for when **the caller holds _lock** (_run_start's 'replaced') — on that path the new run replaces the display right away."""
    if live:
        _runtime_mark_unloaded(run_id)                         # _lock is taken and released here — it does not overlap with _runs_lock below
    with _runs_lock:
        m = _run_read(run_id)
        if not m or m.get("status") != "running":
            return
        m.update({"status": "ended", "ended_at": time.strftime("%Y-%m-%d %H:%M:%S"), "end_reason": reason,
                  "artifacts": {**(m.get("artifacts") or {}),
                                "events": sum(1 for e in STATE["events"] if e.get("run_id") == run_id)}})
        for L in ((m.get("runtime") or {}).get("layers") or []):     # the runner ended, so the engines it loaded are unloaded too — unloaded, not unknown
            if L.get("load_state") == "loaded":
                L["load_state"] = "unloaded"
        m["resources"] = _res_end(run_id)                      # device resource summary for the run
        for r in (m.get("input_range") or []):                 # for live inputs the actual range = start~end time
            if r.get("range") == "live":
                r["range"] = f"live {m.get('started_at')} ~ {m['ended_at']}"
        _run_write(m)


def _run_note(run_id: str | None, **fields):
    """Appends a fact without closing the run (e.g. a failed stop attempt). Ignored for an unknown run."""
    with _runs_lock:
        m = _run_read(run_id)
        if not m:
            return
        m.setdefault("notes", []).append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), **fields})
        _run_write(m)


def _run_start(run_id: str, spec: dict, channels, mode, gen=None, cmd_id=None, ctx=None, reason: str = "start"):
    """New run manifest. If the previous run is still 'running', it is closed as 'replaced' (the start function's stop_first stops it)."""
    prev = RUNNER.get("run_id")
    if prev and prev != run_id:
        _run_end(prev, "replaced", live=False)                 # the caller is inside _lock — _note_runner_start switches the live display to the new run
    man = R.load_manifest(fd.DEVICE)
    ctx = ctx or {}
    m = {"run_id": run_id, "status": "running", "reason": reason, "generation": gen, "command_id": cmd_id,
         "query_id": spec.get("query_id"), "request": ctx.get("request") or spec.get("_request") or (STATE["search"] or {}).get("request"),
         "domain": spec.get("domain"), "domain_version": spec.get("domain_version"),
         "spec_sha256": hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16],
         "chain": [{"name": n, "hf_id": man["layers"][n].get("hf_id"), "card_id": man["layers"][n].get("card_id"),
                    "engine": man["layers"][n].get("engine"), "type": R.layer_type(n, man["layers"][n]),
                    "enabled": man["layers"][n].get("enabled", True),
                    # declared values = the manifest at startup as is. Applied values come separately in the runner startup report (runtime.layers[].applied)
                    "declared": {k: man["layers"][n].get(k) for k in LAYER_DECLARED_KEYS if k in man["layers"][n]},
                    "declared_classes": len(man["layers"][n].get("classes") or [])} for n in R.manifest_chain(man)],
         "config_rev": _config_rev(man), "source": (ctx.get("options") or {}).get("source") or CFG.source,
         "channels": [c["id"] for c in (channels or [])] if isinstance(channels, list) else channels,
         "options": ctx.get("options"), "aux_mode": mode,
         "llm": {**((ctx.get("llm") or {})), "query_compile_used": spec.get("llm_used"),
                 # the generation options actually applied — the code constants as is. Display tier applied, source code-constant
                 "generation": {"query_compile": dict(cq.GEN_OPTS), "report": dict(orch.GEN_OPTS), "server_chat": dict(orch.GEN_OPTS),
                                "source": "code-constant", "note": _i18n.source_text(_i18n.Msg("server._run_start.generation_note"))}},
         "runtime": None,                                     # filled when the runner startup report arrives — stays None otherwise
         "approved": ctx.get("approved"),                     # configuration, LLM profile and domain revisions fixed at acceptance — compared right before running
         "resources": None,                                   # the device sample summary (baseline/steady/peak) is added when the run ends
         "server": {"instance_id": SERVER_INFO["instance_id"], "code": SERVER_INFO["code"]},
         "runner": {"host": CFG.jetson, "dir": orch.JETSON_DIR, "dir_contract": orch.runner_dir_contract(CFG.jetson)},
         "artifacts": {"query_npz": f"query_{spec.get('query_id')}.npz", "query_json": f"query_{spec.get('query_id')}.json",
                       "request_json": f"query_{spec.get('query_id')}.request.json", "events": 0},
         "unknown": list(RUN_UNKNOWN),
         "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "ended_at": None, "end_reason": None}
    with _runs_lock:
        _run_write(m)
    _res_begin(run_id, note="runner")                    # start device sample tracking
    return m


# ── Server LLM connections per purpose ─────────────────────────────────────────────────
# Purposes: query_compile (natural language → query), report (upper CV report), server_chat (conversation) are each fixed to one of the PC's profiles.
# edge_alert is the device's offline sLLM — it cannot be changed (current principle). Keys and tokens are never put in any response.
LLM_PURPOSES = ("query_compile", "report", "server_chat", "edge_alert")


def _llm_profiles() -> dict:
    import safety_chat as sc
    from urllib.parse import urlparse
    ext_ok = bool(sc.EXT_URL and sc.EXT_KEY)
    return {"external": {"id": "external", "label": sc.LABEL_EXT, "provider": "openai-compatible", "protocol": "chat-completions",
                         "host": (urlparse(sc.EXT_URL).hostname if sc.EXT_URL else None), "model": sc.EXT_MODEL if ext_ok else None,
                         "available": ext_ok, "paid": True},
            "local": {"id": "local", "label": sc.LABEL_LOCAL, "provider": "llama-server", "protocol": "chat-completions",
                      "host": (urlparse(sc.LOCAL_LLM_URL).hostname if sc.LOCAL_LLM_URL else None), "model": None,
                      "available": True, "paid": False}}


def _backend_for(profile_id: str | None):
    """Profile ID → (label, url, key, model). The server default (BACKEND) if absent or unusable."""
    import safety_chat as sc
    if profile_id == "external" and sc.EXT_URL and sc.EXT_KEY:
        return (sc.LABEL_EXT, sc.EXT_URL, sc.EXT_KEY, sc.EXT_MODEL)
    if profile_id == "local":
        return sc.LOCAL_BACKEND
    return BACKEND


def _llm_defaults() -> dict:
    import safety_chat as sc
    cur = "external" if sc.backend_kind(BACKEND) == sc.KIND_EXTERNAL else ("sample" if CFG.no_edge else "local")
    return {"query_compile": cur, "report": cur, "server_chat": cur, "edge_alert": "device-sllm"}


def _llm_revision() -> str:
    import safety_chat as sc
    basis = {"profiles": {k: {kk: vv for kk, vv in v.items()} for k, v in _llm_profiles().items()}, "defaults": _llm_defaults(),
             "key_fp": _key_fp(sc.EXT_KEY),                   # a key change also changes the revision — a fingerprint, not the key value
             "routing": {k: v["model"] for k, v in llm_router.table(sc.EXT_MODEL, sc.EXT_URL).items()}}   # per-purpose model assignment
    return hashlib.sha256(json.dumps(basis, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _llm_context(body_llm) -> tuple[dict | None, str | None]:
    """Validates the request's llm choice into the values to fix in the acceptance context. (context, error)"""
    prof = _llm_profiles(); dflt = _llm_defaults()
    chosen = dict(dflt)
    if body_llm is not None:
        if not isinstance(body_llm, dict):
            return None, _i18n.t("server._llm_context.not_object")
        for k, v in body_llm.items():
            if not isinstance(v, str):
                return None, _i18n.t("server._llm_context.not_text", purpose=str(k))
            if k not in LLM_PURPOSES or k == "edge_alert":
                return None, _i18n.t("server._llm_context.fixed_purpose", purpose=str(k))
            if v not in prof:
                return None, _i18n.t("server._llm_context.no_profile", profile=str(v), profiles=str(sorted(prof)))
            if not prof[v]["available"]:
                return None, _i18n.t("server._llm_context.profile_unavailable", profile=str(v))
            chosen[k] = v
    return {**chosen, "revision": _llm_revision()}, None


# ── Server LLM status · key registration ──────────────────────────────
# Status: the configured declaration (profiles.available) and **observations** (the local sLLM's actual response, external connection, recent call results) are given separately. Keys are never included (fingerprint only).
# Registration: written to the per-user <config>/llm.env (0600) — every Efantas server reads it as the first file (config.env_candidates).
#       Authentication = loopback connection + <config>/admin.token (0600, readable only by the same OS user) in the X-Efantas-Token header. A remote app reads the same file over SSH.
LLM_PROBE: dict = {"at": 0.0, "local": None, "external": None}
_LLM_PROBE_MONO: list = [None]                             # monotonic time of the last probe (None: never) — decides the time to live
LLM_PROBE_TTL = 10.0
ADMIN_HEADER = "x-efantas-token"
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")


def _cfg_mod():
    import config as _c
    return _c


def _key_fp(key: str | None) -> str | None:
    return hashlib.sha256(key.encode()).hexdigest()[:8] if key else None


def _llm_config_setup():
    """Once at startup: sample mode is isolated to EFANTAS_HOME/config so it does not touch the user's config, and the admin token is created."""
    import safety_chat as sc
    if CFG.no_edge and not os.environ.get("EFANTAS_CONFIG_DIR"):
        sc.reload_llm_settings(Path(os.environ["EFANTAS_HOME"]).expanduser() / "config")
    try:
        _admin_token(create=True)
    except OSError as e:                                       # if the config folder is not writable, only key registration is blocked — the server still starts
        print(_i18n.t("server._llm_config_setup.no_admin_token", error=str(e)))


def _admin_token_path() -> Path:
    return Path(_cfg_mod().CONFIG_DIR) / "admin.token"


def _admin_token(create: bool = False) -> str | None:
    import secrets
    p = _admin_token_path()
    if p.is_file():
        return p.read_text(encoding="utf-8").strip() or None
    if not create:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    tok = secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    return tok


def _is_loopback(req: Request) -> bool:
    host = req.client.host if req.client else None
    return host in LOOPBACK_HOSTS


def _admin_check(req: Request):
    """Authentication for the key-registration family. Returns: None (passed) or JSONResponse."""
    import hmac
    if not _is_loopback(req):
        return JSONResponse({"error": _i18n.t("server._admin_check.loopback_only")}, status_code=403)
    want = _admin_token()
    got = (req.headers.get(ADMIN_HEADER) or "").strip()
    if not want:
        return JSONResponse({"error": _i18n.t("server._admin_check.no_token"), "token_file": str(_admin_token_path())}, status_code=503)
    if not got or not hmac.compare_digest(got, want):
        return JSONResponse({"error": _i18n.t("server._admin_check.token_required"), "header": "X-Efantas-Token", "token_file": str(_admin_token_path()),
                             "how": _i18n.t("server._admin_check.token_how")}, status_code=401)
    return None


def _probe_llm(timeout: float = 1.0) -> dict:
    """Local sLLM /health and the external API host's TCP 443 — authentication and balance are not checked (actual calls / the registration test cover that)."""
    import requests
    import safety_chat as sc
    c = _cfg_mod()
    local = {"url": c.LOCAL_LLM_URL, "health_url": c.LOCAL_LLM_HEALTH}
    try:
        r = requests.get(c.LOCAL_LLM_HEALTH, timeout=timeout)
        local.update(listening=True, ready=(r.status_code == 200), http_status=r.status_code)
    except requests.ConnectionError:
        local.update(listening=False, ready=False, reason=_i18n.source_text(_i18n.Msg("server._probe_llm.refused")) % c.LLM_PORT)
    except requests.Timeout:
        local.update(listening=None, ready=False, reason=_i18n.source_text(_i18n.Msg("server._probe_llm.timeout")))
    ext = {"configured": bool(sc.EXT_URL and sc.EXT_KEY)}
    host = urlparse(sc.EXT_URL).hostname if sc.EXT_URL else None
    if ext["configured"] and host:
        try:
            socket.create_connection((host, 443), timeout).close(); ext["reachable"] = True
        except OSError as e:
            ext.update(reachable=False, reason=f"{type(e).__name__}")
    else:
        ext["reachable"] = None
    return {"at": time.time(), "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"), "local": local, "external": ext}


async def _llm_probe_cached(refresh: bool = False) -> dict:
    if refresh or _stale(_LLM_PROBE_MONO[0], LLM_PROBE_TTL) or LLM_PROBE["local"] is None:
        if CFG.no_edge:
            LLM_PROBE.update(at=time.time(), checked_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                             local={"listening": None, "ready": None, "reason": _i18n.source_text(_i18n.Msg("server._llm_probe_cached.sample_mode"))},
                             external={"configured": False, "reachable": None})
        else:
            LLM_PROBE.update(await asyncio.to_thread(_probe_llm))
        _LLM_PROBE_MONO[0] = time.monotonic()
    return dict(LLM_PROBE)


def _llm_credentials_view() -> dict:
    import safety_chat as sc
    c = _cfg_mod()
    src = c.LLM_SOURCES or {}
    kfrom = ((src.get("key") or {}).get("from")) if src.get("key") else None
    kind = (lambda f: None if not f else ("environment" if f == "environment" else ("user_file" if f == str(c.USER_LLM_ENV) else "project_env")))
    env_override = [k for k in c.LLM_KEYS if os.environ.get(k)]
    return {"configured": bool(sc.EXT_URL and sc.EXT_KEY), "key_present": bool(sc.EXT_KEY), "key_fingerprint": _key_fp(sc.EXT_KEY),
            "url_host": urlparse(sc.EXT_URL).hostname if sc.EXT_URL else None, "model": sc.EXT_MODEL,
            "provider": getattr(c, "EXT_PROVIDER", None), "provider_selected_by": (src.get("provider") or None),
            # the configured provider (LLM_PROVIDER as written) and whether a non-default URL is used are given separately — provider is based on the actual host (openai·gemini·anthropic·custom)
            "provider_configured": (c.ENV.get("LLM_PROVIDER") or None),
            "custom_endpoint": bool(sc.EXT_URL) and sc.EXT_URL != (c.PROVIDERS.get(getattr(c, "EXT_PROVIDER", None)) or {}).get("url"),
            "source": {"key": ({"var": src["key"]["var"], "from": kfrom, "kind": kind(kfrom)} if src.get("key") else None),
                       "url": src.get("url"), "model": src.get("model")},
            "user_file": {"path": str(c.USER_LLM_ENV), "exists": c.USER_LLM_ENV.is_file()},
            "env_override": env_override,
            "note": (_i18n.t("server._llm_credentials_view.env_override_head") + ", ".join(env_override) + _i18n.t("server._llm_credentials_view.env_override_tail")) if env_override else None}


def _llm_status(probe: dict) -> dict:
    import safety_chat as sc
    import llm_status
    c = _cfg_mod()
    creds = _llm_credentials_view()
    snap = llm_status.snapshot()
    defaults = _llm_defaults()
    local_ok = (probe.get("local") or {}).get("ready")
    ext = probe.get("external") or {}
    fp = creds["key_fingerprint"]
    ls = snap.get("last_success")
    auth_verified = bool(ls and ls.get("profile") == "external" and ls.get("key_fp") == fp and fp)
    effective, hints = {}, []
    for purpose in ("query_compile", "report", "server_chat"):
        prof = defaults.get(purpose)
        if prof == "external":
            ready = bool(creds["configured"]) and ext.get("reachable") is not False
            why = _i18n.t("server._llm_status.external_key_set") + (_i18n.t("server._llm_status.external_verified") if auth_verified else _i18n.t("server._llm_status.external_unverified"))
        elif prof == "local":
            ready = bool(local_ok)
            why = _i18n.t("server._llm_status.local_head") + (_i18n.t("server._llm_status.local_responding") if local_ok else ((probe.get("local") or {}).get("reason") or _i18n.t("server._llm_status.local_unknown")))
        else:
            ready, why = True, _i18n.t("server._llm_status.sample_mode")
        effective[purpose] = {"profile": prof, "ready": ready, "why": why}
    if not creds["configured"] and defaults.get("query_compile") == "local" and not local_ok and not CFG.no_edge:
        hints.append({"kind": "no_llm", "do": _i18n.t("server._llm_status.hint_no_llm")})
    if creds["configured"] and BACKEND and sc.backend_kind(BACKEND) != sc.KIND_EXTERNAL and not CFG.no_edge:
        hints.append({"kind": "backend_stale", "do": _i18n.t("server._llm_status.hint_backend_stale")})
    # guidance covers only recent failures **that apply to the current settings** — a failed registration test (credential_test) of an unsaved candidate key is not a problem with the current key
    rel = [v.get("last_failure") for k, v in (snap.get("by_purpose") or {}).items() if v.get("last_failure")
           and (k != "credential_test" or v["last_failure"].get("key_fp") == fp)]
    lf = max(rel, key=lambda e: e["ts"]) if rel else None
    if lf and lf.get("profile") == "external" and lf.get("key_fp") and lf.get("key_fp") != fp:
        lf = None                                              # the key changed afterwards — a failure of the old key
    if lf and (not ls or lf["ts"] > ls["ts"]):
        advice = {"auth": _i18n.t("server._llm_status.advice_auth"), "quota": _i18n.t("server._llm_status.advice_quota"),
                  "rate_limit": _i18n.t("server._llm_status.advice_rate_limit"), "model_not_found": _i18n.t("server._llm_status.advice_model_not_found"),
                  "local_down": _i18n.t("server._llm_status.advice_local_down"), "network": _i18n.t("server._llm_status.advice_network"),
                  "timeout": _i18n.t("server._llm_status.advice_timeout"), "server": _i18n.t("server._llm_status.advice_server")}.get(lf.get("kind"))
        if advice:
            hints.append({"kind": lf.get("kind"), "do": advice, "at": lf.get("at"), "purpose": lf.get("purpose")})
    return {"observed_at": probe.get("checked_at"), "credentials": creds,
            "local": probe.get("local"), "external": {**ext, "auth_verified": auth_verified, "model": creds["model"], "url_host": creds["url_host"],
                                                      "provider": creds["provider"]},
            "backend_default": (BACKEND[0] if BACKEND else None), "defaults": defaults, "effective": effective,
            "last_success": ls, "last_failure": snap.get("last_failure"), "by_purpose": snap.get("by_purpose"),
            "config_files": [{"path": str(p), "exists": p.is_file(), "role": "user" if p == c.USER_LLM_ENV else "project"} for p in c.env_candidates()],
            "hints": hints,
            "note": _i18n.t("server._llm_status.note")}


def _llm_status_brief(st: dict) -> dict:
    """Summary included in capabilities — details such as source paths and variable names only in GET /api/llm/status."""
    lf = st.get("last_failure") or {}
    return {"observed_at": st.get("observed_at"), "effective": st.get("effective"),
            "local": {k: (st.get("local") or {}).get(k) for k in ("listening", "ready", "reason")},
            "external": {k: (st.get("external") or {}).get(k) for k in ("configured", "reachable", "auth_verified", "model", "url_host", "provider")},
            "last_failure": {k: lf.get(k) for k in ("purpose", "profile", "kind", "http_status", "at")} if lf else None,
            "hints": st.get("hints"), "details": "GET /api/llm/status"}


@app.get("/api/discovery/devices")
async def api_discovery_devices(req: Request, timeout: float = 2.5):
    """List of Efantas advertisements on the LAN (DNS-SD _efantas._tcp) — visible only if the device ran `ops/efantas_advertise.sh enable`.
    An advertisement only announces presence: connecting still goes through SSH authentication and the compatibility check (/api/runtime after connecting). Loopback requests only (it sends LAN multicast)."""
    if not _is_loopback(req) and not (CFG.no_edge and req.client and req.client.host == "testclient"):
        return JSONResponse({"error": _i18n.t("server.api_discovery_devices.loopback_only")}, status_code=403)
    import efantas_discover
    t = max(0.5, min(float(timeout), 8.0))
    try:
        devs = await asyncio.to_thread(efantas_discover.discover, t)
    except OSError as e:
        return JSONResponse({"error": _i18n.t("server.api_discovery_devices.mdns_failed", error_type=str(type(e).__name__), error=str(e))}, status_code=503)
    return {"service": efantas_discover.SERVICE, "contract_version": efantas_discover.CONTRACT_VERSION, "timeout_s": t, "devices": devs,
            "note": _i18n.t("server.api_discovery_devices.note")}


@app.get("/api/llm/status")
async def api_llm_status(refresh: int = 0):
    """Actual server LLM status — local sLLM response, whether external settings exist and their source (no keys), the profile that will actually be used, recent success/failure kinds, remediation guidance."""
    return _llm_status(await _llm_probe_cached(bool(refresh)))


def _llm_apply_reload() -> dict:
    """Rereads the settings + re-selects the server default backend (including the external host reachability check — call it from a thread)."""
    global BACKEND
    import safety_chat as sc
    sc.reload_llm_settings()
    if not CFG.no_edge:
        BACKEND = select_backend(CFG.local_only)
    LLM_PROBE["at"], _LLM_PROBE_MONO[0] = 0.0, None
    return {"backend": BACKEND[0] if BACKEND else None}


def _llm_provider_arg(b: dict) -> tuple:
    """The request's provider (None if absent = the existing LLM_API_* way). (canonical name, error)"""
    v = b.get("provider")
    if v is None:
        return None, None
    c = _cfg_mod()
    name = c.PROVIDER_NAMES.get(str(v).strip().lower(), str(v).strip().lower())
    if name not in c.PROVIDERS:
        return None, _i18n.t("server._llm_provider_arg.allowed", providers=', '.join(sorted(c.PROVIDERS)))
    return name, None


def _validate_llm_fields(b: dict, require_key: bool) -> tuple:
    """(value dict, error string). Checks only the key/URL/model format — actual authentication is checked by test.
    With provider (gemini|anthropic|openai), writes that provider's variables (GEMINI_API_KEY etc.) and sets LLM_PROVIDER.
    Without it, writes LLM_API_* as before and sets LLM_PROVIDER=openai (= use LLM_API_*) — so a setting switched to another provider does not hide the new key."""
    prov, err = _llm_provider_arg(b)
    if err:
        return None, err
    names = _cfg_mod().PROVIDER_VARS[prov or "openai"]
    out = {"LLM_PROVIDER": prov or "openai"}
    key = b.get("api_key")
    if key is not None or require_key:
        if not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{8,512}", key.strip()):
            return None, _i18n.t("server._validate_llm_fields.api_key_format")
        out[names["key"]] = key.strip()
    url = b.get("api_url")
    if url is not None:
        if not isinstance(url, str):
            return None, _i18n.t("server._validate_llm_fields.api_url_type")
        u = urlparse(url.strip())
        if u.scheme == "https" and u.hostname:
            pass
        elif u.scheme == "http" and (u.hostname or "") in LOOPBACK_HOSTS:
            pass
        else:
            return None, _i18n.t("server._validate_llm_fields.api_url_scheme")
        if not u.path or u.path == "/":
            return None, _i18n.t("server._validate_llm_fields.api_url_path")
        out[names["url"]] = url.strip()
    model = b.get("model")
    if model is not None:
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:/\-]{1,100}", model.strip()):
            return None, _i18n.t("server._validate_llm_fields.model_format")
        out[names["model"]] = model.strip()
    return out, None


def _llm_fields_target(vals: dict) -> tuple:
    """The (provider, URL, key) to test with the values about to be saved — values not given come from that provider's current settings."""
    c = _cfg_mod()
    prov = vals.get("LLM_PROVIDER") or "openai"
    names = c.PROVIDER_VARS[prov]
    if prov == "openai":
        cur_key = next((c.ENV.get(k) for k in c.KEY_ALIASES if c.ENV.get(k)), None)
        cur_url = c.ENV.get("LLM_API_URL") or c.DEFAULT_EXT_URL
    else:
        ps = c.provider_settings(prov)
        cur_key, cur_url = ps["key"], ps["url"]
    return prov, vals.get(names["url"]) or cur_url, vals.get(names["key"]) or cur_key or ""


def _write_user_llm_env(values: dict) -> Path:
    """Writes the per-user llm.env atomically (0600, folder 0700). Overlays the existing values — items not given are kept."""
    c = _cfg_mod()
    p = Path(c.USER_LLM_ENV)
    cur = c.read_env_file(p) if p.is_file() else {}
    cur.update(values)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(_i18n.source_text(_i18n.Msg("server._write_user_llm_env.header")))
        for k in c.LLM_KEYS:
            if cur.get(k):
                f.write(f"{k}={cur[k]}\n")
    os.replace(tmp, p)
    return p


def _llm_key_test(url: str, key: str, provider: str | None = None) -> dict:
    """Key check: GET <base>/models — checks authentication only, with no generation cost. unknown if the provider does not offer this path.
    For Anthropic the OpenAI-compatible URL accepts chat only, so the model listing uses its native way (x-api-key + anthropic-version).
    Gemini's OpenAI-compatible URL serves /models with Bearer."""
    import safety_chat as sc
    import requests
    import llm_status
    base = re.sub(r"/chat/completions/?$", "", url.rstrip("/"))
    backend = (sc.LABEL_EXT, url, key, None)
    prov = provider or llm_router.provider_of(url)
    headers = ({"x-api-key": key, "anthropic-version": "2023-06-01"} if prov == "anthropic" else {"Authorization": f"Bearer {key}"})
    try:
        r = requests.get(base + "/models", headers=headers, timeout=8)
    except requests.RequestException as e:
        llm_status.record("credential_test", backend, False, e)
        return {"ok": False, "kind": llm_status.classify(e, None, "", url), "error": type(e).__name__}
    if r.status_code == 200:
        llm_status.record("credential_test", backend, True)
        return {"ok": True, "http_status": 200, "provider": prov, "checked": _i18n.t("server._llm_key_test.checked")}
    if r.status_code == 404:
        return {"ok": None, "http_status": 404, "note": _i18n.t("server._llm_key_test.no_models_path")}
    err = requests.HTTPError(f"HTTP {r.status_code}", response=r)
    llm_status.record("credential_test", backend, False, err, text=r.text[:200])
    return {"ok": False, "http_status": r.status_code, "kind": llm_status.classify(err, r.status_code, r.text[:300], url)}


def _credentials_result(prev_rev: str, extra: dict | None = None) -> dict:
    return {"ok": True, "credentials": _llm_credentials_view(), "llm_revision": _llm_revision(), "previous_revision": prev_rev,
            "revision_changed": _llm_revision() != prev_rev, "backend": BACKEND[0] if BACKEND else None, **(extra or {}),
            "note": _i18n.t("server._credentials_result.note")}


@app.get("/api/llm/credentials")
async def api_llm_credentials(req: Request):
    """**Public summary** of the server LLM key (fingerprint, source, model, host). No key value. Loopback only."""
    if not _is_loopback(req):
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials.loopback_only")}, status_code=403)
    return {**_llm_credentials_view(), "llm_revision": _llm_revision(),
            "auth": {"header": "X-Efantas-Token", "token_file": str(_admin_token_path()), "loopback_only": True},
            "how": {"register": "PUT /api/llm/credentials {api_key, provider?: openai|gemini|anthropic, api_url?, model?, test?}",
                    "delete": "DELETE /api/llm/credentials",
                    "import": _i18n.t("server.api_llm_credentials.how_import"),
                    "reload": "POST /api/llm/reload"},
            "providers": {n: {"key_vars": list(v["keys"]), "model_vars": list(v["models"]), "default_model": v["default_model"],
                              "url": v["url"]} for n, v in _cfg_mod().PROVIDERS.items()}}


@app.put("/api/llm/credentials")
@app.post("/api/llm/credentials")
async def api_llm_credentials_put(req: Request):
    """Register or replace the key. url/model not given keep their existing values. With test=true, authentication is checked with GET /models (no generation cost)."""
    deny = _admin_check(req)
    if deny is not None:
        return deny
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    vals, err = _validate_llm_fields(b, require_key=not b.get("keep_key"))
    if err:
        return JSONResponse({"error": err}, status_code=400)
    prev = _llm_revision()
    test = None
    if b.get("test") and not CFG.no_edge:
        prov, t_url, t_key = _llm_fields_target(vals)
        test = await asyncio.to_thread(_llm_key_test, t_url, t_key, prov)
        if test.get("ok") is False and b.get("require_test_ok", True):
            return JSONResponse({"error": _i18n.t("server.api_llm_credentials_put.test_failed"), "test": test}, status_code=422)
    try:
        path = await asyncio.to_thread(_write_user_llm_env, vals)
        await asyncio.to_thread(_llm_apply_reload)
    except OSError as e:
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials_put.save_failed", error_type=str(type(e).__name__), error=str(e))}, status_code=500)
    oplog.log("llm_cv", "llm_credentials_set", key_fp=_key_fp(_llm_fields_target(vals)[2]), provider=vals.get("LLM_PROVIDER"),
              fields=sorted(vals), path=str(path), tested=bool(test))
    return _credentials_result(prev, {"saved": sorted(vals), "path": str(path), "test": test})


@app.delete("/api/llm/credentials")
async def api_llm_credentials_delete(req: Request):
    """Deletes the per-user key file. If a key remains in the source folder's .env or environment variables, that is used (the response's credentials.source says so)."""
    deny = _admin_check(req)
    if deny is not None:
        return deny
    prev = _llm_revision()
    p = Path(_cfg_mod().USER_LLM_ENV)
    existed = p.is_file()
    if existed:
        p.unlink()
    await asyncio.to_thread(_llm_apply_reload)
    oplog.log("llm_cv", "llm_credentials_delete", existed=existed)
    return _credentials_result(prev, {"deleted": existed})


@app.post("/api/llm/credentials/import")
async def api_llm_credentials_import(req: Request):
    """Moves only the LLM key, URL and model from a .env file on this machine (absolute path, under home, named .env or *.env) into the user file.
    E.g. so the installed server uses the key in the source folder's .env."""
    deny = _admin_check(req)
    if deny is not None:
        return deny
    b = await req.json()
    if not isinstance(b, dict) or not isinstance(b.get("path"), str):
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials_import.path_required")}, status_code=400)
    c = _cfg_mod()
    src = Path(b["path"]).expanduser()
    try:
        rs = src.resolve(strict=True)
    except (OSError, RuntimeError):
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials_import.file_not_found")}, status_code=404)
    if not src.is_absolute() or not rs.is_file() or not rs.is_relative_to(Path.home().resolve()) \
            or not (rs.name == ".env" or rs.name.endswith(".env")) or rs == Path(c.USER_LLM_ENV).resolve():
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials_import.env_under_home_only")}, status_code=400)
    prov, perr = _llm_provider_arg(b)
    if perr:
        return JSONResponse({"error": perr}, status_code=400)
    vals = c.read_env_file(rs)
    # read that provider's key/model variables **only when provider is given explicitly** — otherwise only the OpenAI-family variables, as before
    spec = c.PROVIDERS[prov or "openai"]
    key_var = next((k for k in spec["keys"] if vals.get(k)), None)
    if not key_var:
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials_import.no_key", names=', '.join(spec['keys']))}, status_code=422)
    body = {"api_key": vals[key_var]}
    if prov:
        body["provider"] = prov
    if vals.get(spec["url_var"]):
        body["api_url"] = vals[spec["url_var"]]
    model_var = next((k for k in spec["models"] if vals.get(k)), None)
    if model_var:
        body["model"] = vals[model_var]
    fields, err = _validate_llm_fields(body, require_key=True)
    if err:
        return JSONResponse({"error": _i18n.t("server.api_llm_credentials_import.bad_value", error=str(err))}, status_code=422)
    prev = _llm_revision()
    test = None
    if b.get("test") and not CFG.no_edge:
        t_prov, t_url, t_key = _llm_fields_target(fields)
        test = await asyncio.to_thread(_llm_key_test, t_url, t_key, t_prov)
        if test.get("ok") is False:
            return JSONResponse({"error": _i18n.t("server.api_llm_credentials_import.test_failed"), "test": test}, status_code=422)
    path = await asyncio.to_thread(_write_user_llm_env, fields)
    await asyncio.to_thread(_llm_apply_reload)
    oplog.log("llm_cv", "llm_credentials_import", key_fp=_key_fp(body["api_key"]), from_path=str(rs), var=key_var, provider=fields["LLM_PROVIDER"])
    return _credentials_result(prev, {"imported_from": str(rs), "key_var": key_var, "provider": fields["LLM_PROVIDER"], "saved": sorted(fields),
                                      "path": str(path), "test": test})


@app.get("/api/llm/usage")
async def api_llm_usage():
    """Server LLM usage and estimated cost — call counts and tokens per date, purpose and model. No keys or bodies."""
    return {**llm_router.usage_snapshot(), "routing": llm_router.table()}


MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,80}$")


@app.get("/api/llm/routing")
async def api_llm_routing():
    """Per-purpose model assignment. Applies only to external profiles — the local sLLM has a single model."""
    return {"routing": llm_router.table(), "purposes": llm_router.PURPOSES, "file": str(llm_router.routing_file()),
            "prices_per_1m": llm_router.usage_snapshot()["prices_per_1m"],
            "how": _i18n.t("server.api_llm_routing.how"), "revision": _llm_revision()}


@app.put("/api/llm/routing")
async def api_llm_routing_put(req: Request):
    """Changes the per-purpose model assignment — written to <config folder>/llm_routing.json (no keys). null returns that purpose to the default assignment.
    A change alters llm_revision — search requests approved earlier must be prepared again (so they do not quietly run on another model)."""
    bad = _admin_check(req)
    if bad is not None:
        return bad
    body = await req.json()
    if not isinstance(body, dict) or not body:
        return JSONResponse({"error": _i18n.t("server.api_llm_routing_put.body_shape")}, status_code=400)
    cur = llm_router._file_table()
    for k, v in body.items():
        if k not in llm_router.PURPOSES:
            return JSONResponse({"error": _i18n.t("server.api_llm_routing_put.unknown_purpose", purpose=str(k), allowed=str(sorted(llm_router.PURPOSES)))}, status_code=400)
        if v is None:
            cur.pop(k, None)
        elif isinstance(v, str) and (v == "base" or MODEL_NAME_RE.match(v)):
            cur[k] = v
        else:
            return JSONResponse({"error": _i18n.t("server.api_llm_routing_put.bad_model", purpose=str(k))}, status_code=400)
    f = llm_router.routing_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)
    oplog.log("llm_cv", "llm_routing_set", routing=cur)
    return {"ok": True, "routing": llm_router.table(), "revision": _llm_revision()}


@app.post("/api/llm/reload")
async def api_llm_reload(req: Request):
    """Rereads the config files and re-selects the server default backend (without a restart). Also for when the external connection check failed at startup and it got stuck on local."""
    deny = _admin_check(req)
    if deny is not None:
        return deny
    prev = _llm_revision()
    r = await asyncio.to_thread(_llm_apply_reload)
    return _credentials_result(prev, r)


# ── Execution device and server capability queries ────────────────────────────────────────────
RT = {"info": None, "at": 0.0, "mono": None, "error": None, "probing": False}
RT_TTL = 600.0


def _runtime_probe():
    """Reads the device type, OS, architecture, TensorRT and cameras with one ssh and caches them. Not called from the request path (background thread)."""
    with _lock:
        RT["probing"] = True
    try:
        out = orch.ssh(CFG.jetson, "uname -srm; echo __; head -1 /etc/nv_tegra_release 2>/dev/null; echo __; nproc; echo __; "
                                   "awk '/MemTotal/{print int($2/1024)}' /proc/meminfo; echo __; "
                                   "python3 -c 'import tensorrt as t;print(t.__version__)' 2>/dev/null; echo __; ls /dev/video* 2>/dev/null | tr '\n' ' '",
                       timeout=25)
        parts = [x.strip() for x in (out or "").split("__")]
        parts += [""] * (6 - len(parts))
        un = parts[0].split()
        info = {"os": un[0] if un else None, "kernel": un[1] if len(un) > 1 else None, "arch": un[2] if len(un) > 2 else None,
                "jetpack": parts[1] or None, "cpu": int(parts[2]) if parts[2].isdigit() else None,
                "ram_mb": int(parts[3]) if parts[3].isdigit() else None, "tensorrt": parts[4] or None,
                "cameras": parts[5].split() if parts[5] else []}
        # runnable facts: the result of running device_facts.py with the python3 that starts the runner — imports, GPU, driver, VRAM, RAM, disk
        facts, facts_err = None, None
        try:
            raw = orch.ssh(CFG.jetson, f"cd {orch.JETSON_DIR} && python3 device_facts.py 2>/dev/null | tail -1", timeout=40)
            facts = json.loads(raw.strip().splitlines()[-1]) if raw.strip() else None
            if facts is None:
                facts_err = _i18n.source_text(_i18n.Msg("server._runtime_probe.facts_missing"))
        except (ValueError, IndexError) as e:
            facts_err = _i18n.source_text(_i18n.Msg("server._runtime_probe.facts_unreadable", error_type=str(type(e).__name__)))
        except Exception as e:                                 # noqa: BLE001
            facts_err = f"{type(e).__name__}: {e}"
        info["facts"] = facts
        info["facts_error"] = facts_err
        if facts and facts.get("imports", {}).get("tensorrt", {}).get("version"):
            info["tensorrt"] = facts["imports"]["tensorrt"]["version"]   # the value from the runner's Python is more accurate
        with _lock:
            RT["info"], RT["error"] = info, None
    except Exception as e:                                     # noqa: BLE001
        with _lock:
            RT["error"] = f"{type(e).__name__}: {e}"
    finally:
        with _lock:
            RT["at"], RT["mono"], RT["probing"] = time.time(), time.monotonic(), False


@app.get("/api/health")
async def api_health():
    """Server identity, lifetime, configuration and device contact. Success (200) only means 'the server process responds',
    not that the device, runner or LLM is alive — read those separately from each item's observed values."""
    with _lock:
        search = (STATE["search"] or {}).get("status")
        job = {"running": JOB["running"], "kind": JOB["kind"], "title": JOB["title"], "command_id": JOB.get("command_id")}
    cmd_states = {}
    for c in list(COMMANDS.values()):                           # on a copy
        cmd_states[c["state"]] = cmd_states.get(c["state"], 0) + 1
    return {
        "ok": True, "service": "efantas-ops-web", "code": SERVER_INFO["code"], "instance_id": SERVER_INFO["instance_id"],
        "started_at": SERVER_INFO["started_at"], "uptime_s": round(time.monotonic() - SERVER_INFO["started_mono"], 1),
        "mode": "sample" if CFG.no_edge else "edge",
        # device calls in sample mode are stubs, so a 'contact success' is not real contact with a device — not reported
        "device": ({"host": None, "last_ok_at": None, "last_error": None, "note": _i18n.t("server.api_health.sample_no_device")} if CFG.no_edge else
                   {"host": CFG.jetson,
                    "last_ok_at": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(DEV["ok_at"])) if DEV.get("ok_at") else None),
                    "last_error": DEV.get("error"),
                    "note": _i18n.t("server.api_health.last_ok_note")}),
        "config": {"revision": _config_rev(), "domain": getattr(CFG, "domain", None), "source": CFG.source},
        "runner": {"query_id": RUNNER["query_id"], "started_at": RUNNER["started_at"], "config_rev": RUNNER.get("config_rev"),
                   "search_status": search},
        "job": job,
        "commands": {"states": cmd_states, "kept": CMD_KEEP, "evicted": CMD_STATE["evicted"], "since": CMD_STATE["started_at"]},
        "endpoints": {"state": "/api/state", "device": "/api/device", "device_config": "/api/device/config",
                      "command": "/api/device/command/{id}", "tasks": "/api/tasks"},
    }


@app.get("/api/runtime")
async def api_runtime():
    """Capabilities of the execution device and the server. The server instance_id is immutable; the state is stated as 'observed' —
    online (agent within 15 s) · offline (over 60 s or ssh failure) · unknown (no observation) · sample. The fact that there is no authentication now is stated as is."""
    with _lock:
        rt = {k: RT[k] for k in ("info", "at", "mono", "error", "probing")}
        dev = MON.get("device")
        age = _since(MON.get("device_mono")) if dev else None
    if not CFG.no_edge and _stale(rt["mono"], RT_TTL) and not rt["probing"]:
        threading.Thread(target=_runtime_probe, daemon=True).start()
    status = ("sample" if CFG.no_edge else "online" if (age is not None and age < 15) else
              "offline" if ((age is not None and age > 60) or rt["error"]) else "unknown")
    info = rt["info"] or {}
    man = R.load_manifest(fd.DEVICE)
    supported = {f: {k: v for k, v in a.items() if k not in ("build", "build_by_role")} for f, a in R.runtime_adapters().items()}
    return {"observed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "server": {"instance_id": SERVER_INFO["instance_id"], "code": SERVER_INFO["code"], "started_at": SERVER_INFO["started_at"],
                       "mode": "sample" if CFG.no_edge else "edge",
                       "auth": {"mode": "none", "transport": "http-loopback",
                                "note": _i18n.t("server.api_runtime.auth_note")}},
            "targets": {"current": fd.DEVICE, "changeable": sorted(p.stem for p in R.MANIFEST_DIR.glob("*.json")) if R.MANIFEST_DIR.exists() else [fd.DEVICE],
                        "switch": {"supported": False, "note": _i18n.t("server.api_runtime.switch_note")}},
            "runtime": {"id": fd.DEVICE, "host": None if CFG.no_edge else CFG.jetson,
                        "kind": "sample" if CFG.no_edge else ("jetson" if info.get("jetpack") else ("unknown" if not info else "linux")),
                        "os": info.get("os"), "arch": info.get("arch"), "kernel": info.get("kernel"), "jetpack": info.get("jetpack"),
                        "cpu": info.get("cpu"), "ram_mb": info.get("ram_mb"), "tensorrt": info.get("tensorrt"), "cameras": info.get("cameras"),
                        "status": status, "agent_age_s": round(age, 1) if age is not None else None,
                        "probe": {"at": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(rt["at"])) if rt["at"] else None),
                                  "error": rt["error"], "source": "ssh uname/nv_tegra_release/tensorrt + device_facts.py", "ttl_s": RT_TTL},
                        # runnable facts: the runner python's imports, GPU (name, compute capability, driver, VRAM), RAM, disk, capture backends, JetPack.
                        # null + facts_error if missing — the app treats it as unconfirmed (a failed lookup is not read as CPU-only)
                        "facts": info.get("facts"), "facts_error": info.get("facts_error"),
                        "accelerators": (["cuda", "tensorrt"] if info.get("tensorrt") else []),
                        "adapters": supported,
                        "supports": {"deploy": not CFG.no_edge, "search": True, "offline": not CFG.no_edge, "collect": not CFG.no_edge,
                                     "mobile_as_source": _i18n.t("server.api_runtime.mobile_as_source"),
                                     "mobile_as_runtime": False}},
            "chain": R.manifest_chain(man)}


def _edge_llm_info() -> dict:
    """The edge sLLM's declaration (manifest edge_llm) and observation (agent health, model path). Swapping uses the same deploy path as CV models.
    Without a layer in the manifest it is 'the script default (no swap history)' — the actual model is told by the observation (sllm_model)."""
    man = R.load_manifest(fd.DEVICE)
    L = R.llm_layer(man)
    with _lock:
        dev = MON.get("device") or {}
        observed = {"up": dev.get("sllm"), "model_path": dev.get("sllm_model"), "observed_at": dev.get("ts"),
                    "note": _i18n.t("server._edge_llm_info.observed_note")} if dev else None
    declared = ({k: L.get(k) for k in ("name", "card_id", "hf_id", "engine", "path", "port", "n_gpu_layers", "ctx_size", "n_parallel", "n_threads", "enabled")}
                if L else None)
    return {"changeable": not CFG.no_edge, "layer": "edge_llm", "declared": declared,
            "declared_source": "manifest" if L else _i18n.t("server._edge_llm_info.declared_script_default"),
            "observed": observed,
            "how": {"deploy": {"method": "POST", "path": "/api/device/deploy", "body": {"layer": "edge_llm", "card": _i18n.t("server._edge_llm_info.card_placeholder"), "command_id": "…"}},
                    "register": _i18n.t("server._edge_llm_info.how_register"),
                    "restore": _i18n.t("server._edge_llm_info.how_restore"),
                    "verify": _i18n.t("server._edge_llm_info.how_verify")},
            "generation": {"temperature": 0.3, "max_tokens": 100, "response_format": "json_object", "source": "code-constant (llm_alert)"},
            "limits": [_i18n.t("server._edge_llm_info.limit_ram"), _i18n.t("server._edge_llm_info.limit_jetson_cpu"), _i18n.t("server._edge_llm_info.limit_swap_gap")]}


# ── Chain composition capabilities · candidate validation ─────────────────────────────
# The app's block editor reads "what can be placed, and is this draft runnable" from the server table — slots, families, required, counts and conditions live in this one place.
# The notes and rules are sentences rendered once at import, in the source language (module level — there is no request language here).
CHAIN_RULES = {
    "detector":      {"required": True,  "kind": "detect",    "when": "always",  "families": ["rtdetr", "owlvit"], "note": _i18n.t("server.top.chain_detector_note")},
    "detector2":     {"required": False, "kind": "detect",    "when": "always",  "families": ["rtdetr", "owlvit"], "note": _i18n.t("server.top.chain_detector2_note")},
    "matcher":       {"required": True,  "kind": "attribute", "when": "always",  "families": ["clip"], "note": _i18n.t("server.top.chain_matcher_note")},
    "verifier":      {"required": False, "kind": "attribute", "when": "matched", "families": ["clip"], "note": _i18n.t("server.top.chain_verifier_note")},
    "owl_verifier":  {"required": False, "kind": "attribute", "when": "matched", "families": ["owlvit"], "target_types": ["person"], "note": _i18n.t("server.top.chain_owl_verifier_note")},
    "edge_llm":      {"required": False, "kind": "llm",       "when": None,      "families": ["gguf"], "note": _i18n.t("server.top.chain_edge_llm_note")},
}
CHAIN_GLOBAL_RULES = [_i18n.t("server.top.chain_rule_detect_max"),
                      _i18n.t("server.top.chain_rule_order"),
                      _i18n.t("server.top.chain_rule_no_free_edit"),
                      _i18n.t("server.top.chain_rule_recompile")]


def _chain_capabilities() -> dict:
    """Supported slots, roles, families, required, conditions, counts — the palette of the app editor."""
    slots = {}
    for k, L in fd.LAYERS.items():
        r = CHAIN_RULES.get(k, {})
        slots[k] = {"manifest_key": L["manifest_key"], "role": L["role"], "kind": r.get("kind") or L.get("type") or ("detect" if k.startswith("detector") else "attribute"),
                    "task": L["task"], "families": r.get("families") or sorted(L["families"]), "required": r.get("required", False),
                    "when": r.get("when", L.get("when")), "target_types": r.get("target_types"), "removable": not r.get("required", False),
                    "note": r.get("note")}
    return {"slots": slots, "order": ["detector", "detector2", "matcher", "verifier", "owl_verifier"], "aside": ["edge_llm"],
            "limits": {"detect_max": 2, "open_vocab_detect_max": 1}, "rules": CHAIN_GLOBAL_RULES,
            "conditions": {"always": _i18n.t("server._chain_capabilities.when_always"), "matched": _i18n.t("server._chain_capabilities.when_matched"), "not_matched": _i18n.t("server._chain_capabilities.when_not_matched")},
            "validate": {"method": "POST", "path": "/api/chain/validate", "body": {"layers": {"<slot>": {"card": "<card_id>", "enabled": True}}},
                         "note": _i18n.t("server._chain_capabilities.validate_note")},
            "device": fd.DEVICE, "revision": _config_rev(R.load_manifest(fd.DEVICE))}


def _chain_validate(body: dict) -> dict:
    """Validates a candidate composition (slot → card) — nothing is saved. All problems are collected and returned."""
    layers_in = body.get("layers") or {}
    if not isinstance(layers_in, dict):
        return {"ok": False, "problems": [{"slot": None, "why": _i18n.t("server._chain_validate.layers_shape")}], "plan": [], "chain": []}
    man = R.load_manifest(fd.DEVICE)
    cur = man.get("layers") or {}
    problems, warnings, plan, synth = [], [], [], {"device": fd.DEVICE, "layers": {}, "chain": man.get("chain")}
    n_detect = n_open = 0
    for slot, spec in layers_in.items():
        L = fd.LAYERS.get(slot); rule = CHAIN_RULES.get(slot, {})
        if not L:
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.unknown_slot", allowed=str(list(fd.LAYERS)))}); continue
        spec = spec if isinstance(spec, dict) else {"card": spec}
        cid = spec.get("card") or spec.get("card_id")
        enabled = spec.get("enabled", True)
        key = L["manifest_key"]
        if spec.get("remove"):
            if rule.get("required"):
                problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.required_not_removable")})
            else:
                plan.append({"op": "remove_layer", "slot": slot, "name": key, "api": "POST /api/device/remove_layer"})
            continue
        card = R.load(cid) if cid else None
        if cid and not card:
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.no_card", card=str(cid))}); continue
        if not card:                                           # a slot without a card — means keep the current one
            if key in cur:
                synth["layers"][key] = dict(cur[key])
                if not enabled and rule.get("required"):
                    problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.required_not_disabled")})
                elif enabled != R.layer_enabled(cur[key]):
                    plan.append({"op": "set_layer", "slot": slot, "name": key, "enabled": enabled, "api": "POST /api/device/layer"})
                    synth["layers"][key]["enabled"] = enabled
            elif rule.get("required"):
                problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.required_missing")})
            continue
        fams = rule.get("families") or sorted(L["families"])
        if card.get("family") not in fams:
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.family_mismatch", family=str(card.get('family')), families=str(fams))})
        if card.get("license_tier") == "blocked":
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.license_blocked", license=str(card.get('license')))})
        elif card.get("license_tier") == "test_only":
            warnings.append({"slot": slot, "why": _i18n.t("server._chain_validate.license_test_only")})
        if fd.defect_reason(card):
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.defective_card", reason=str(fd.defect_reason(card)))})
        if slot == "owl_verifier" and card.get("family") != "owlvit":
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.owl_verifier_family")})
        same = key in cur and (cur[key].get("card_id") == card["card_id"])
        entry = {**(cur.get(key) or {}), "card_id": card["card_id"], "hf_id": card.get("hf_id"), "family": card.get("family"),
                 "type": rule.get("kind") or L.get("type"), "enabled": enabled}
        if rule.get("kind") == "detect":
            entry["open_vocab"] = card.get("family") == "owlvit"
        synth["layers"][key] = entry
        eng_on_device = bool(cur.get(key, {}).get("engine")) and same
        plan.append({"op": "keep" if same else "deploy", "slot": slot, "name": key, "card": card["card_id"],
                     "api": None if same else "POST /api/device/deploy", "needs_build": (not same) and card.get("family") != "gguf",
                     "runner_restart": (not same) and card.get("family") != "gguf", "engine_on_device": eng_on_device})
    # slots of the current composition not mentioned in the candidate stay as they are
    for key, Lc in cur.items():
        if key not in synth["layers"] and not any(p.get("name") == key and p["op"] == "remove_layer" for p in plan):
            synth["layers"][key] = dict(Lc)
    for key, Lc in synth["layers"].items():
        if (Lc.get("type") or ("detect" if key.startswith("detector") else "")) == "detect" and R.layer_enabled(Lc):
            n_detect += 1; n_open += 1 if Lc.get("open_vocab") else 0
    for slot, rule in CHAIN_RULES.items():
        key = fd.LAYERS[slot]["manifest_key"]
        if rule.get("required") and (key not in synth["layers"] or not R.layer_enabled(synth["layers"][key])):
            problems.append({"slot": slot, "why": _i18n.t("server._chain_validate.required_empty")})
    if n_detect > 2:
        problems.append({"slot": "detector", "why": _i18n.t("server._chain_validate.too_many_detectors", count=str(n_detect))})
    if n_open > 1:
        problems.append({"slot": "detector", "why": _i18n.t("server._chain_validate.too_many_open_vocab", count=str(n_open))})
    if n_detect == 0:
        problems.append({"slot": "detector", "why": _i18n.t("server._chain_validate.no_detector_on")})
    chain = R.manifest_chain(synth) if not problems else []
    return {"ok": not problems, "problems": problems, "warnings": warnings, "plan": plan, "chain": chain,
            "revision": _config_rev(man), "device": fd.DEVICE,
            "note": _i18n.t("server._chain_validate.note")}


INPUTS = {"at": None, "data": None, "error": None}   # at: monotonic time of the last read (None: never)
INPUTS_TTL = 60.0


def _device_inputs(refresh: bool = False) -> dict:
    """Device input list: runs device_inputs.py in the runner directory and caches it for 60 s. Failure is reported as error."""
    with _lock:
        fresh = INPUTS["data"] is not None and not _stale(INPUTS["at"], INPUTS_TTL)
        if fresh and not refresh:
            return {**INPUTS["data"], "cached": True, "cache_age_s": round(time.monotonic() - INPUTS["at"], 1)}
    if CFG.no_edge:
        data = {"observed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "device": "sample", "inputs": [
            {"source_id": "file:~/sample.mp4", "type": "file", "name": "sample.mp4", "path": "/home/sample/sample.mp4", "runner_input": "/home/sample/sample.mp4",
             "size_mb": 1.0, "available": True}], "dirs_scanned": [], "note": _i18n.source_text(_i18n.Msg("server._device_inputs.sample_note"))}
    else:
        try:
            extra = os.environ.get("EFANTAS_INPUT_DIRS") or ""          # also pass the extra folders from the server settings to the device-side scan
            envp = f"EFANTAS_INPUT_DIRS='{extra}' " if extra else ""
            raw = orch.ssh(CFG.jetson, f"cd {orch.JETSON_DIR} && {envp}python3 device_inputs.py 2>/dev/null | tail -1", timeout=40)
            data = json.loads(raw.strip().splitlines()[-1])
        except Exception as e:                                 # noqa: BLE001
            with _lock:
                INPUTS["error"] = f"{type(e).__name__}: {e}"
            return {"observed_at": None, "device": fd.DEVICE, "inputs": [], "error": INPUTS["error"], "cached": False,
                    "note": _i18n.t("server._device_inputs.read_failed_note")}
    for i in (data.get("inputs") or []):                     # for stream inputs, fill available from the server's session state
        if i.get("type") == "stream":
            st = STREAMS.get(i.get("name"))
            i["available"] = bool(st and st.get("alive")) if st else None
            if st:
                i.update(host=st["host"], device=st["device"], started_at=st["started_at"])
    with _lock:
        INPUTS.update(at=time.monotonic(), data=data, error=None)
    return {**data, "cached": False, "cache_age_s": 0.0}


def _resolve_source_id(source_id: str) -> tuple[str | None, dict | None]:
    """source_id → (runner_input, entry). Rereads once if not in the cache. (None, None) if missing or unavailable."""
    for refresh in (False, True):
        for i in (_device_inputs(refresh=refresh).get("inputs") or []):
            if i.get("source_id") == source_id:
                return (i.get("runner_input") if i.get("available") else None), i
    return None, None


# ── PC file → analysis device transfer job ─────────────────────────────────────
UPLOAD_JOBS: dict = {}
UPLOAD_DIR = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "uploads_staging"
UPLOAD_MAX_MB = int(os.environ.get("EFANTAS_UPLOAD_MAX_MB") or 2048)
UPLOAD_KEEP = 50


def _upload_job_public(j: dict) -> dict:
    return {k: v for k, v in j.items() if not k.startswith("_")}


def _upload_run(jid: str):
    """Job body — stages: hashing → transferring → verifying → done. Cancellation at stage boundaries and by killing the process during transfer."""
    j = UPLOAD_JOBS[jid]
    src = Path(j["_local"])
    remote_dir = f"{orch.JETSON_DIR}/uploads"
    try:
        def stage(name):
            with _lock:
                j["state"] = name
                if j.get("cancel_requested"):
                    j["state"] = "cancelled"; return True
            return False
        if stage("hashing"):
            return
        h = hashlib.sha256()
        with open(src, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        sha8 = h.hexdigest()[:8]
        remote_name = f"{sha8}_{j['name']}"
        remote_path = f"{remote_dir}/{remote_name}"
        j.update(sha256=h.hexdigest(), remote_name=remote_name, remote_path=remote_path)
        # device free space · skip the transfer if it is the same file
        qdir, qpath = _sh_path(remote_dir), _sh_path(remote_path)
        info = orch.ssh(CFG.jetson, f"mkdir -p {qdir}; df -Pm {qdir} | awk 'NR==2{{print $4}}'; stat -c %s {qpath} 2>/dev/null || echo 0", timeout=20).split()
        free_mb = int(info[0]) if info and info[0].isdigit() else None
        have = int(info[1]) if len(info) > 1 and info[1].isdigit() else 0
        j["device_free_mb"] = free_mb
        if have == j["total"]:
            j["skipped_transfer"] = True
        else:
            if free_mb is not None and free_mb < j["total"] / 1e6 + 200:
                raise RuntimeError(_i18n.source_text(_i18n.Msg("server._upload_run.no_space", free_mb=str(free_mb), need_mb=str(int(j['total'] / 1e6) + 200))))
            if stage("transferring"):
                return
            if orch.is_local(CFG.jetson):
                import shutil
                shutil.copy2(str(src), os.path.expanduser(remote_path)); j["bytes"] = j["total"]
            else:
                proc = subprocess.Popen(["scp", *orch.SSH_OPTS, "-q", str(src), f"{CFG.jetson}:{remote_path}"], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                j["_proc"] = proc
                while proc.poll() is None:                     # progress: check the device-side file size every 2 s
                    time.sleep(2)
                    with _lock:
                        if j.get("cancel_requested"):
                            proc.kill(); j["state"] = "cancelled"
                            orch.ssh(CFG.jetson, f"rm -f {qpath}", timeout=20); return
                    try:
                        sz = orch.ssh(CFG.jetson, f"stat -c %s {qpath} 2>/dev/null || echo 0", timeout=15).strip()
                        j["bytes"] = int(sz) if sz.isdigit() else j.get("bytes", 0)
                    except Exception:                          # noqa: BLE001
                        pass
                if proc.returncode != 0:
                    raise RuntimeError(_i18n.source_text(_i18n.Msg("server._upload_run.scp_failed", error=str((proc.stderr.read() or '')[:160]))))
                j["bytes"] = j["total"]
        if stage("verifying"):
            return
        rs = orch.ssh(CFG.jetson, f"sha256sum {qpath} 2>/dev/null | cut -c1-64", timeout=180).strip()
        if rs != j["sha256"]:
            raise RuntimeError(_i18n.source_text(_i18n.Msg("server._upload_run.sha_mismatch", device=str(rs[:8]), local=str(j['sha256'][:8]))))
        home_rel = remote_path
        rp = [x.strip() for x in orch.ssh(CFG.jetson, f"readlink -f {qpath}; echo ~", timeout=20).splitlines() if x.strip()]   # whole lines: a folder name may hold a space
        if len(rp) >= 2 and PurePosixPath(rp[0]).is_relative_to(PurePosixPath(rp[1])):   # by path: /home/u2/… is not under /home/u
            home_rel = "~/" + PurePosixPath(rp[0]).relative_to(PurePosixPath(rp[1])).as_posix()
        j.update(state="done", source_id=f"file:{home_rel}", runner_input=(rp[0] if rp else remote_path), finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        with _lock:
            INPUTS["at"] = None                                # invalidate the input list cache — so the new file shows up right away
    except Exception as e:                                     # noqa: BLE001
        j.update(state="failed", error=f"{type(e).__name__}: {e}", finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    finally:
        try:
            src.unlink(missing_ok=True)                        # delete the PC temp copy (the original went to the device)
        except OSError:
            pass


_UPLOAD_NAME_BAD = re.compile(r"[^A-Za-z0-9._-]")


def _safe_upload_name(raw) -> str:
    """The base name of an uploaded file with only letters, digits, '.', '_' and '-' (anything else, and a leading '.' or '-', becomes '_').
    The name becomes part of device-side paths in shell commands, where a ';', a space, a '*' or a '(' ran, split, widened or broke them.
    The app already sends such a name; this holds for every caller."""
    name = _UPLOAD_NAME_BAD.sub("_", os.path.basename(str(raw or "").replace("\\", "/")))[-120:]   # the end is kept: the extension
    if name[:1] in (".", "-"):
        name = "_" + name[1:]
    return name or "upload.mp4"


def _sh_path(p) -> str:
    """A device-side path for a shell command: quoted, with a leading '~/' left outside the quotes so the shell still expands it."""
    p = str(p)
    return "~/" + shlex.quote(p[2:]) if p.startswith("~/") else shlex.quote(p)


@app.post("/api/inputs/upload")
async def api_inputs_upload(file: UploadFile = File(...), command_id: str | None = Form(None)):
    """A **job** that sends a video file from the PC to the analysis device. Selecting and actually delivering are kept apart: 202 {job_id} → when GET /api/inputs/jobs/{job_id}
    becomes done, a source_id exists, and from then on it can be used with POST /api/search {source_id}. If the same content (SHA-256) is already on the device, the transfer is skipped."""
    if CFG.no_edge:
        return JSONResponse({"error": _i18n.t("server.api_inputs_upload.sample_no_device")}, status_code=501)
    name = _safe_upload_name(file.filename or "upload.mp4")
    if not name.lower().endswith((".mp4", ".mov", ".avi", ".mkv", ".h264", ".ts", ".m4v", ".webm")):
        return JSONResponse({"error": _i18n.t("server.api_inputs_upload.video_only", name=str(name))}, status_code=400)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    jid = f"up_{int(time.time())}_{uuid.uuid4().hex[:6]}"          # not from the name: two names can reduce to the same safe name
    local = UPLOAD_DIR / f"{jid}_{name}"
    total = 0
    with open(local, "wb") as out:
        while True:
            chunk = await file.read(1 << 20)
            if not chunk:
                break
            total += len(chunk)
            if total > UPLOAD_MAX_MB * 1e6:
                out.close(); local.unlink(missing_ok=True)
                return JSONResponse({"error": _i18n.t("server.api_inputs_upload.too_large", limit_mb=str(UPLOAD_MAX_MB))}, status_code=413)
            out.write(chunk)
    j = {"job_id": jid, "name": name, "total": total, "bytes": 0, "state": "queued", "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
         "device": fd.DEVICE, "command_id": command_id, "cancel_requested": False, "_local": str(local)}
    with _lock:
        UPLOAD_JOBS[jid] = j
        done = [k for k, v in UPLOAD_JOBS.items() if v["state"] in ("done", "failed", "cancelled")]
        for k in done[:-UPLOAD_KEEP]:
            UPLOAD_JOBS.pop(k, None)
    threading.Thread(target=_upload_run, args=(jid,), daemon=True).start()
    return JSONResponse({"ok": True, "job_id": jid, "state": "queued", "total": total,
                         "how": {"status": f"GET /api/inputs/jobs/{jid}", "cancel": f"POST /api/inputs/jobs/{jid}/cancel"},
                         "note": _i18n.t("server.api_inputs_upload.note")}, status_code=202)


@app.get("/api/inputs/jobs/{job_id}")
async def api_inputs_job(job_id: str):
    j = UPLOAD_JOBS.get(job_id)
    if not j:
        return JSONResponse({"error": _i18n.t("server.api_inputs_job.not_found")}, status_code=404)
    return _upload_job_public(j)


@app.post("/api/inputs/jobs/{job_id}/cancel")
async def api_inputs_job_cancel(job_id: str):
    j = UPLOAD_JOBS.get(job_id)
    if not j:
        return JSONResponse({"error": _i18n.t("server.api_inputs_job_cancel.not_found")}, status_code=404)
    with _lock:
        if j["state"] in ("done", "failed", "cancelled"):
            return JSONResponse({"ok": False, "state": j["state"], "error": _i18n.t("server.api_inputs_job_cancel.already_finished")}, status_code=409)
        j["cancel_requested"] = True
    return {"ok": True, "job_id": job_id, "state": "cancel_requested", "note": _i18n.t("server.api_inputs_job_cancel.note")}


@app.get("/api/inputs/jobs")
async def api_inputs_jobs():
    return {"jobs": [_upload_job_public(j) for j in list(UPLOAD_JOBS.values())[-20:]]}


# ── Camera node: receive another device's camera over RTP and run inference on this runtime (e.g. Jetson = camera, PC = inference) ────────────────────
STREAMS: dict = {}
STREAM_REMOTE_DIR_DEFAULT = "~/projects/Efantas/jetson_alpha"


def _stream_sessions_public() -> list:
    return [{k: v for k, v in st.items() if not k.startswith("_")} for st in STREAMS.values()]


def _real(p) -> str:
    try:
        return os.path.realpath(os.path.expanduser(str(p)))
    except (OSError, ValueError):
        return str(p)


def _stream_named_by(src) -> str | None:
    """The camera-node stream a runner input names — its .sdp compared as a real path: a runtime folder reached through a link, a path relative to the runtime folder.
    None for other inputs (camera numbers · files · URLs)."""
    s = str(src or "").strip()
    if s[:5].lower() == "file:":                                       # file: as FFmpeg reads it — the rest is the path as written: no %xx decoding, no query or fragment
        s = s[5:]                                                      # (realpath below makes '//path' and '///path' one path)
    if not s or not (s.endswith(".sdp") or "/" in s):
        return None
    rt = Path(orch.JETSON_DIR).expanduser()
    cands = {_real(s)} | (set() if os.path.isabs(os.path.expanduser(s)) else {_real(rt / s)})
    for st in list(STREAMS.values()):
        if st.get("sdp_path") and _real(st["sdp_path"]) in cands:
            return st["name"]
    sdir = _real(rt / "streams")
    return next((os.path.basename(c)[:-4] for c in cands if c.endswith(".sdp") and os.path.dirname(c) == sdir), None)


def _search_inputs() -> list:
    """Runner inputs the device search receives now or is about to (deploying · running): its channels once known — also a search restored after a restart —, else the
    source fixed at its acceptance, else the current setting (refine). A snapshot without _lock, like _streams_for_sessions."""
    s = STATE.get("search") or {}
    if s.get("status") not in ("deploying", "running"):
        return []
    chans = s.get("channels")
    if isinstance(chans, list) and chans:
        return [str(c.get("source") or "") for c in chans if isinstance(c, dict)]
    src = ((s.get("request_context") or {}).get("options") or {}).get("source") or getattr(CFG, "source", "")
    return [c["source"] for c in orch.parse_channels(str(src or ""))]


def _streams_for_sessions() -> list:
    """Camera-node streams for the common task API's live sessions (tasks/sessions.py): the session helper opens the received .sdp.
    The device address and remote folder stay here; the .sdp path goes only into the helper's settings. Reads a snapshot without _lock (a plain Lock) — so a caller
    that already holds it cannot deadlock here. in_use_by_search: device search is receiving it now or is about to (one RTP port has one receiver)."""
    searched = {_stream_named_by(x) for x in _search_inputs()} - {None}
    return [{"name": st["name"], "alive": bool(st.get("alive")), "sdp_path": st.get("sdp_path"), "size": st.get("size"), "fps": st.get("fps"),
             "started_at": st.get("started_at"), "in_use_by_search": st["name"] in searched} for st in list(STREAMS.values())]


def _stream_names_in(source) -> list:
    """The camera-node streams a search source names, in channel order — every channel ('0, <.sdp>' · 'cam2=<.sdp>'), however the stream is named"""
    names = [_stream_named_by(c["source"]) for c in orch.parse_channels(str(source or ""))]
    return list(dict.fromkeys(n for n in names if n))


def _stream_conflict(source) -> tuple:
    """(stream name, how) for a camera-node stream a live session receives that this search source would receive too — however the search names it: source_id, a raw .sdp
    path, the current setting, refine. how: 'held' (refuse: stop the session first) · 'stopping' or 'overdue' (a moment: the stop is under way,
    or the session is past its idle stop or maximum age — it is reaped in the background now, so a resend goes through). One RTP port has one receiver."""
    busy = (None, None)
    for n in _stream_names_in(source):
        how = _stream_hold(f"stream:{n}")
        if how == "held":
            return n, how
        if how and busy[0] is None:
            busy = (n, how)
    if busy[1] == "overdue" and _TASKS is not None and _REAP_ONE.acquire(blocking=False):   # one background reap at a time
        def reap():
            try:
                _TASKS.sessions.list()                                 # list() reaps — off the event loop
            finally:
                _REAP_ONE.release()
        threading.Thread(target=reap, daemon=True, name="stream-reap").start()
    return busy


_REAP_ONE = threading.Lock()


STREAM_IN_USE = _i18n.t("server.top.stream_in_use", name="{name}")   # /api/search · refine — rendered once at import (source language); {name} stays a place for the callers' .format(name=…)


def _stream_claim():
    """Shared with the live sessions' start (tasks/sessions.STREAM_CLAIM): a search checks the sessions and takes the stream (status deploying with its source) under it,
    and a session checks the search and puts its record in under it — neither can slip in between the other's check and claim."""
    from tasks import sessions as _task_sessions
    return _task_sessions.STREAM_CLAIM


@contextlib.contextmanager
def _claimed(named):
    """The stream claim when a search would receive a camera-node stream (named), else nothing to wait for. Waited for at most 1 s — the search runs on the event loop,
    and a session start can hold the claim while it waits behind a stopping session. Yields whether it may go on."""
    if not named:
        yield True
        return
    lock = _stream_claim()
    got = lock.acquire(timeout=1.0)
    try:
        yield got
    finally:
        if got:
            lock.release()


STREAM_BUSY = _i18n.t("server.top.stream_busy")


def _stream_hold(source_id: str) -> str | None:
    """Who holds this camera-node stream among the live sessions of the common task API (SessionManager.hold_state) — device search then cannot bind its RTP port"""
    if _TASKS is None:
        return None
    try:
        return _TASKS.sessions.hold_state(source_id)                   # without the manager lock — this runs on the event loop
    except Exception:                                                  # noqa: BLE001 — unknown means not known to be held; the runner reports a missing first frame
        return None


def _stream_held_by_session(source_id: str) -> bool:
    return _stream_hold(source_id) is not None


def _streams_dir() -> Path:
    d = Path(orch.JETSON_DIR).expanduser() / "streams"        # where the .sdp opened by this (local) runtime's runner lives
    d.mkdir(parents=True, exist_ok=True)
    return d


_STREAM_FORMS = {"host": r"[A-Za-z0-9_][A-Za-z0-9._-]*@[A-Za-z0-9_.:%\[\]-]+", "device": r"/dev/(?!.*\.\.)[A-Za-z0-9_./-]+", "size": r"[0-9]{1,5}x[0-9]{1,5}",
                 "remote_dir": r"~?[A-Za-z0-9_./][A-Za-z0-9_./-]*", "to": r"\[[0-9A-Fa-f:.]+(%[A-Za-z0-9_.-]+)?\]|[A-Za-z0-9_.:%][A-Za-z0-9_.:%-]*"}


def _stream_field(field: str, value) -> str:
    """A camera-node setting from the request in its checked form — these go into ssh arguments and the device's shell command
    (a ';' in device ran a command there, a host starting with '-' became an ssh option)."""
    v = value.strip() if isinstance(value, str) else ""
    if not re.fullmatch(_STREAM_FORMS[field], v) or len(v) > 200:
        raise ValueError(_i18n.t("server._stream_start.host_format") if field == "host" else _i18n.t("server._stream_start.bad_field", field=str(field)))
    if field == "to" and ":" in v and not v.startswith("["):
        v = f"[{v}]"                                           # a bare IPv6 address: the device's rtp:// URL needs the brackets
    return v


def _stream_start(body: dict) -> dict:
    host = _stream_field("host", body.get("host") or "")
    name = re.sub(r"[^A-Za-z0-9_\-]", "_", str(body.get("name") or "cam"))[:32]
    device = _stream_field("device", body.get("device") or "/dev/video0")
    size, fps, port = _stream_field("size", body.get("size") or "640x480"), int(body.get("fps") or 30), int(body.get("port") or 5004)
    rdir = _stream_field("remote_dir", body.get("remote_dir") or STREAM_REMOTE_DIR_DEFAULT)
    to = _stream_field("to", body["to"]) if body.get("to") else None
    if not to:                                                 # how this PC looks from that device — the client address of the ssh connection is the answer
        conn = orch.ssh(host, "echo $SSH_CONNECTION", timeout=20).split()
        to = _stream_field("to", conn[0]) if conn else None
        if not to or orch.is_local(host):
            to = "127.0.0.1"
    for other in STREAMS.values():                             # two streams cannot be received on the same port
        if other.get("port") == port and other.get("name") != name and other.get("alive"):
            raise ValueError(_i18n.t("server._stream_start.port_in_use", port=str(port), name=str(other['name'])))
    out = orch.ssh(host, f"bash {_sh_path(rdir + '/ops/stream_camera.sh')} start --to {shlex.quote(to)} --device {shlex.quote(device)} --size {shlex.quote(size)} --fps {fps} --port {port}", timeout=40)
    if "started" not in out and "already" not in out:
        raise RuntimeError(_i18n.t("server._stream_start.start_failed", output=str(out[-240:])))
    sdp = orch.ssh(host, "cat /tmp/efantas_stream_cam.sdp", timeout=20)
    if "m=video" not in sdp:
        raise RuntimeError(_i18n.t("server._stream_start.no_sdp", output=str(sdp[-160:])))
    path = _streams_dir() / f"{name}.sdp"
    path.write_text(sdp.strip() + "\n", encoding="utf-8")
    st = {"name": name, "host": host, "device": device, "size": size, "fps": fps, "port": port, "to": to, "sdp_path": str(path),
          "source_id": f"stream:{name}", "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "alive": True, "remote_dir": rdir,
          "note": _i18n.source_text(_i18n.Msg("server._stream_start.note"))}
    with _lock:
        STREAMS[name] = st; INPUTS["at"] = None
    oplog.log("llm_cv", "stream_start", **{k: st[k] for k in ("name", "host", "device", "to", "port")})
    return st


def _stream_stop(name: str) -> dict:
    st = STREAMS.get(name)
    if not st:
        raise KeyError(name)
    out = orch.ssh(st["host"], f"bash {_sh_path(st['remote_dir'] + '/ops/stream_camera.sh')} stop", timeout=30)
    try:
        Path(st["sdp_path"]).unlink(missing_ok=True)
    except OSError:
        pass
    with _lock:
        st.update(alive=False, stopped_at=time.strftime("%Y-%m-%d %H:%M:%S"), stop_result=out[-120:]); INPUTS["at"] = None
    oplog.log("llm_cv", "stream_stop", name=name, host=st["host"])
    return st


def _stream_status(name: str) -> dict:
    st = STREAMS.get(name)
    if not st:
        raise KeyError(name)
    out = orch.ssh(st["host"], f"bash {_sh_path(st['remote_dir'] + '/ops/stream_camera.sh')} status", timeout=20)
    with _lock:
        st["alive"] = out.startswith("running"); st["status_raw"] = out[-120:]; st["checked_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return st


@app.post("/api/inputs/stream")
async def api_inputs_stream(req: Request):
    """Camera node session: receives another device's (user@ip) camera on this PC over RTP and runs inference on this runtime.
    body {action: start|stop|status, host, device?, size?, fps?, port?, name?, to?, remote_dir?} → start creates a stream:<name> input.
    The device needs ffmpeg and ops/stream_camera.sh (the install script puts them there). This PC does not have to be --jetson local (reception happens on this PC)."""
    if CFG.no_edge:
        return JSONResponse({"error": _i18n.t("server.api_inputs_stream.sample_no_runner")}, status_code=501)
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    action = b.get("action") or "status"
    try:
        if action == "start":
            st = await asyncio.to_thread(_stream_start, b)
            return {"ok": True, "state": "started", **{k: v for k, v in st.items() if not k.startswith("_")},
                    "how": {"use": f"POST /api/search {{source_id: \"{st['source_id']}\"}}", "stop": "POST /api/inputs/stream {action: stop, name}"}}
        if action == "stop":
            st = await asyncio.to_thread(_stream_stop, str(b.get("name") or "cam"))
            return {"ok": True, "state": "stopped", **{k: v for k, v in st.items() if not k.startswith("_")}}
        if action == "status":
            if b.get("name"):
                st = await asyncio.to_thread(_stream_status, str(b["name"]))
                return {"ok": True, **{k: v for k, v in st.items() if not k.startswith("_")}}
            return {"ok": True, "sessions": _stream_sessions_public()}
        return JSONResponse({"error": _i18n.t("server.api_inputs_stream.bad_action")}, status_code=400)
    except KeyError as e:
        return JSONResponse({"error": _i18n.t("server.api_inputs_stream.not_found", name=str(e))}, status_code=404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:                                     # noqa: BLE001
        return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=502)


@app.get("/api/inputs/stream")
async def api_inputs_stream_list():
    return {"sessions": _stream_sessions_public(), "note": _i18n.t("server.api_inputs_stream_list.note")}


@app.get("/api/device/inputs")
async def api_device_inputs(refresh: int = 0):
    """The analysis device's cameras and video files — with stable source_ids. Pass a source_id to POST /api/search and the server resolves it to runner_input."""
    d = await asyncio.to_thread(_device_inputs, bool(refresh))
    return {**d, "device_id": fd.DEVICE, "how": {"use": _i18n.t("server.api_device_inputs.how_use"),
                                               "gone": _i18n.t("server.api_device_inputs.how_gone")}, "ttl_s": INPUTS_TTL}


@app.get("/api/connection/descriptor")
async def api_connection_descriptor(method: str = "ssh", name: str | None = None):
    """The server issues a **connection file** for reaching this server. Exactly the app's `efantas-connection-v1` — no keys, passwords or permissions.
    method=ssh: an app on another PC connects to this PC through an SSH tunnel (the user registers the SSH key). method=direct: directly over http on the same LAN.
    It also gives what the server calls itself (server_id·runtime_id) and what it can do now (capabilities) — the app uses these to connect 'which server · which device'."""
    import getpass
    import socket as _sock
    host = CFG.pc_ip or "127.0.0.1"
    dev = "desktop" if orch.is_local(CFG.jetson) else ("other" if CFG.no_edge else "embedded")
    label = name or f"Efantas @ {_sock.gethostname()}"
    if method == "direct":
        conn = {"name": label, "method": "direct", "device": dev, "wording": "simple", "origin": f"http://{host}:{CFG.port}"}
    elif method == "ssh":
        conn = {"name": label, "method": "ssh", "device": dev, "wording": "simple", "ssh_host": host, "ssh_user": getpass.getuser(),
                "ssh_port": 22, "api_port": CFG.port}
    else:
        return JSONResponse({"error": _i18n.t("server.api_connection_descriptor.bad_method")}, status_code=400)
    return {"format": "efantas-connection-v1", "connection": conn,
            "server_id": SERVER_INFO.get("instance_id"), "runtime_id": fd.DEVICE, "device_kind": ("sample" if CFG.no_edge else ("local" if orch.is_local(CFG.jetson) else "remote")),
            "host_name": _sock.gethostname(), "observed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "capabilities": {"inputs": ["camera", "file", "rtsp", "rtp-sdp", "http-mjpeg"], "run": not CFG.no_edge, "deploy": not CFG.no_edge,
                             "source_kind": _i18n.t("server.api_connection_descriptor.source_kind"),
                             "pc_inference": orch.is_local(CFG.jetson), "auth": _i18n.t("server.api_connection_descriptor.auth"),
                             "local_artifacts": "POST /api/models/artifacts/upload → …/complete → POST /api/models/registration/prepare {source: local_artifact, artifact_id}",
                             "request_prepare": _i18n.t("server.api_connection_descriptor.request_prepare", request="{request}"),
                             "domains_register": _i18n.t("server.api_connection_descriptor.domains_register"),
                             "discovery": _i18n.t("server.api_connection_descriptor.discovery"),
                             "llm_credentials": _i18n.t("server.api_connection_descriptor.llm_credentials"),
                             "bind": CFG.host, "runner_dir": orch.runner_dir_contract(CFG.jetson)},
            "note": _i18n.t("server.api_connection_descriptor.note")}


@app.get("/api/chain/capabilities")
async def api_chain_capabilities():
    return _chain_capabilities()


@app.post("/api/chain/validate")
async def api_chain_validate(req: Request):
    return _chain_validate(await req.json())


@app.get("/api/llm/capabilities")
async def api_llm_capabilities():
    """Server LLM purposes, profiles and defaults. No keys or tokens. Separate from the app assistant's API connection."""
    return {"purposes": {"query_compile": _i18n.t("server.api_llm_capabilities.purpose_query_compile"), "report": _i18n.t("server.api_llm_capabilities.purpose_report"), "server_chat": _i18n.t("server.api_llm_capabilities.purpose_server_chat"),
                         "edge_alert": _i18n.t("server.api_llm_capabilities.purpose_edge_alert")},
            # purposes that follow the report profile and only get their model from the assignment — not mixed with purposes (the profile-selectable ones)
            "routed_purposes": {"summary": _i18n.t("server.api_llm_capabilities.routed_summary"), "judge": _i18n.t("server.api_llm_capabilities.routed_judge"), "calibration": _i18n.t("server.api_llm_capabilities.routed_calibration"),
                                "note": _i18n.t("server.api_llm_capabilities.routed_note")},
            "routing": llm_router.table(), "routing_api": _i18n.t("server.api_llm_capabilities.routing_api"),
            "profiles": _llm_profiles(), "defaults": _llm_defaults(),
            "edge_llm": _edge_llm_info(),
            "protocols_supported": ["chat-completions"], "unsupported": ["openai-responses", "anthropic-messages", "gemini"],
            "credential_ref": {"supported": True, "details": _i18n.t("server.api_llm_capabilities.credential_details"),
                               "paths": ["PUT /api/llm/credentials", "POST /api/llm/credentials/import", "DELETE /api/llm/credentials", "POST /api/llm/reload"],
                               "storage": _i18n.t("server.api_llm_capabilities.credential_storage"),
                               "revision": _i18n.t("server.api_llm_capabilities.credential_revision")},
            "status": _llm_status_brief(_llm_status(await _llm_probe_cached())),
            "binding": {"where": _i18n.t("server.api_llm_capabilities.binding_where"),
                        "fixed_at": _i18n.t("server.api_llm_capabilities.binding_fixed_at"),
                        "fallback": _i18n.t("server.api_llm_capabilities.binding_fallback")},
            "revision": _llm_revision()}


@app.get("/api/runs")
async def api_runs(limit: int = 20):
    """Run manifest list (newest first). run_id is the run identifier — query_id can change with every recompile."""
    rows = []
    if RUNS_DIR.exists():
        for p in sorted(RUNS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:max(1, min(200, limit))]:
            m = _run_read(p.stem)
            if m:
                rows.append({k: m.get(k) for k in ("run_id", "status", "generation", "query_id", "request", "domain", "started_at", "ended_at", "end_reason")})
    return {"runs": rows, "current": RUNNER.get("run_id")}


@app.get("/api/runs/{run_id}")
async def api_run(run_id: str):
    m = _run_read(run_id)
    return m if m else JSONResponse({"error": _i18n.t("server.api_run.not_found", run_id=str(run_id))}, status_code=404)


@app.get("/api/models/io")
async def api_model_io(card_id: str | None = None, hf_id: str | None = None):
    """Model connection metadata: adapter I/O, preprocessing and engine requirements, **machine-readable**. The status distinguishes 'verified / exported / declared only / unsupported / unknown'."""
    cid = card_id or (R.card_id_for("hf", hf_id) if hf_id else None)
    card = R.load(cid) if cid else None
    if not card:
        return JSONResponse({"error": _i18n.t("server.api_model_io.no_card", card=str(cid or hf_id))}, status_code=404)
    fam = card.get("family")
    ad = R.runtime_adapters().get(fam) or {}
    adapter = ({"family": fam, "roles": list(ad.get("roles") or ([ad["role"]] if ad.get("role") else [])), "needs": list(ad.get("needs") or []),
                "open_vocab": bool(ad.get("open_vocab")), "note": ad.get("note")} if ad else None)
    meta = None
    if card.get("hf_id"):
        for suffix in ("", "_u8"):
            mp = fd.MODELS_DIR / (R._slug(card["hf_id"]) + suffix) / (R._slug(card["hf_id"]) + suffix + ".meta.json")
            if mp.exists():
                try:
                    m = json.loads(mp.read_text(encoding="utf-8"))
                    meta = {k: m.get(k) for k in ("input", "output", "classes", "num_queries", "opset", "onnx_sha256", "determinism", "variant") if k in m}
                    meta["file"] = mp.name
                except ValueError:
                    meta = {"file": mp.name, "error": _i18n.t("server.api_model_io.meta_damaged")}
                break
    ver = (card.get("verified") or {}).get(fd.DEVICE)
    status = ("verified" if ver else "exported" if meta else "declared" if card.get("io_contract") else
              "unsupported" if adapter is None else "unknown")
    return {"card_id": card["card_id"], "hf_id": card.get("hf_id"), "family": fam, "status": status,
            "adapter": adapter, "io_contract": card.get("io_contract"), "export_meta": meta,
            "engines": card.get("engines") or {}, "verified": card.get("verified") or {},
            "note": _i18n.t("server.api_model_io.note")}


# ── Sequential run: the server continues the steps even if the app is closed, and after reconnecting it is read with the same workflow_id ──────
WORKFLOWS_DIR = EVENT_DIR.parent / "workflows"
WF: dict = {}
_wf_lock = threading.Lock()
WF_PHASES = ("preview", "capability", "search_start")


def _wf_save(w: dict):
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    p = WORKFLOWS_DIR / f"{w['workflow_id']}.json"; tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(w, ensure_ascii=False, indent=2, default=str), encoding="utf-8"); tmp.replace(p)


def _wf_load_all():
    """Restores from files on server restart. Ones that were in progress become 'interrupted' since their thread died — not silently left as running."""
    if not WORKFLOWS_DIR.exists():
        return
    for p in WORKFLOWS_DIR.glob("*.json"):
        try:
            w = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if w.get("status") in ("accepted", "running"):
            w["status"], w["message"] = "interrupted", _i18n.source_text(_i18n.Msg("server._wf_load_all.interrupted"))
            for ph in w.get("phases", []):
                if ph.get("state") in ("running", "pending"):
                    ph["state"] = "interrupted"
            _wf_save(w)
        WF[w["workflow_id"]] = w


def _wf_set(wid: str, **fields):
    with _wf_lock:
        w = WF[wid]; w.update(fields); w["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S"); _wf_save(w)
        return dict(w)


def _wf_phase(wid: str, pid: str, state: str, **fields):
    with _wf_lock:
        w = WF[wid]
        for ph in w["phases"]:
            if ph["id"] == pid:
                ph.update({"state": state, **fields})
                ph[("started_at" if state == "running" else "ended_at")] = time.strftime("%Y-%m-%d %H:%M:%S")
        w["current_phase"] = pid if state == "running" else w.get("current_phase")
        w["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S"); _wf_save(w)


def _wf_cancelled(wid: str) -> bool:
    with _wf_lock:
        return bool(WF[wid].get("cancel_requested"))


def _workflow_run(wid: str, body: dict):
    try:
        _wf_set(wid, status="running")
        # ① preview — sentence interpretation (1 LLM call). ③ uses the spec made here as is (no recompile)
        _wf_phase(wid, "preview", "running", message=_i18n.source_text(_i18n.Msg("server._workflow_run.interpreting")))
        dom_name, dom_obj, err = _resolve_domain(body)
        if err is not None:
            raise RuntimeError(json.loads(err.body).get("error"))
        llm_ctx, llm_err = _llm_context(body.get("llm"))
        if llm_err:
            raise RuntimeError(llm_err)
        spec = _sample_spec(body["request"], dom_obj) if CFG.no_edge else \
            _compile(body["request"], dom_obj, _backend_for(llm_ctx["query_compile"]))
        tok = _preview_put(spec)
        _wf_phase(wid, "preview", "done", message=_i18n.source_text(_i18n.Msg("server._workflow_run.interpreted")), result={"query_id": spec.get("query_id"), "description": spec.get("description"),
                                                                    "target_type": spec.get("target_type"), "llm_used": spec.get("llm_used"), "preview_token": tok})
        if _wf_cancelled(wid):
            _wf_phase(wid, "capability", "cancelled"); _wf_phase(wid, "search_start", "cancelled")
            _wf_set(wid, status="cancelled", message=_i18n.source_text(_i18n.Msg("server._workflow_run.cancelled_after_preview"))); return
        # ② capability — runnable/blocked
        _wf_phase(wid, "capability", "running", message=_i18n.source_text(_i18n.Msg("server._workflow_run.judging")))
        cap = _capability(spec)
        blockers, questions = _preview_questions(spec, cap, dom_obj)
        _wf_phase(wid, "capability", "done" if not blockers else "failed", message=(cap or {}).get("summary"),
                  result={"verdict": (cap or {}).get("verdict"), "blockers": blockers, "questions": questions})
        if blockers:
            _wf_phase(wid, "search_start", "cancelled")
            _wf_set(wid, status="blocked", message=_i18n.source_text(_i18n.Msg("server._workflow_run.blocked"))); return
        if _wf_cancelled(wid):
            _wf_phase(wid, "search_start", "cancelled"); _wf_set(wid, status="cancelled", message=_i18n.source_text(_i18n.Msg("server._workflow_run.cancelled_before_search"))); return
        # ③ search_start — the acceptance rules are the same as POST /api/search. The preview token makes it use the same spec
        _wf_phase(wid, "search_start", "running", message=_i18n.source_text(_i18n.Msg("server._workflow_run.submitting")))
        sb = {k: v for k, v in body.items() if k not in ("command_id", "expected_generation", "dry_run")}
        sb.update({"preview_token": tok, "command_id": f"wf-{wid}"})
        if body.get("expected_generation") is not None:
            sb["expected_generation"] = body["expected_generation"]
        res = _search_accept(sb)
        if not isinstance(res, dict):
            try:
                errj = json.loads(res.body)
            except Exception:                                  # noqa: BLE001
                errj = {"error": _i18n.source_text(_i18n.Msg("server._workflow_run.rejected"))}
            _wf_phase(wid, "search_start", "failed", message=errj.get("error"), result=errj)
            _wf_set(wid, status="failed", message=_i18n.source_text(_i18n.Msg("server._workflow_run.search_rejected", error=str(errj.get('error'))))); return
        gen = res.get("generation")
        _wf_set(wid, generation=gen, command_id=res.get("command_id"))
        deadline = time.monotonic() + 300
        final = None
        while time.monotonic() < deadline:
            with _lock:
                s_ = STATE["search"] or {}
                if s_.get("generation") != gen:
                    final = ("failed", _i18n.source_text(_i18n.Msg("server._workflow_run.superseded"))); break
                if s_.get("status") == "running":
                    final = ("done", _i18n.source_text(_i18n.Msg("server._workflow_run.search_running"))); break
                if s_.get("status") in ("error", "stopped", "ended"):
                    final = ("failed", s_.get("message")); break
            time.sleep(1.0)
        if final is None:
            final = ("failed", _i18n.source_text(_i18n.Msg("server._workflow_run.not_running_in_time")))
        _wf_phase(wid, "search_start", final[0], message=final[1], result={"generation": gen, "command_id": res.get("command_id"),
                                                                            "run_id": RUNNER.get("run_id") if final[0] == "done" else None})
        _wf_set(wid, status="completed" if final[0] == "done" else "failed", message=final[1],
                run_id=RUNNER.get("run_id") if final[0] == "done" else None)
    except Exception as e:                                     # noqa: BLE001
        with _wf_lock:
            w = WF.get(wid)
            if w:
                cur = w.get("current_phase")
                for ph in w["phases"]:
                    if ph["id"] == cur and ph["state"] == "running":
                        ph["state"] = "failed"; ph["message"] = f"{type(e).__name__}: {e}"
                w["status"], w["message"] = "failed", f"{type(e).__name__}: {e}"; _wf_save(w)


@app.post("/api/workflow")
async def api_workflow_start(req: Request):
    """The server runs one sentence → interpretation → capability judgment → search acceptance **in sequence**. Returns a workflow_id right on acceptance;
    it proceeds even if the app is closed, and is read again with GET /api/workflow/{id}. Per-step identifiers, command IDs and generations stay in the record.
    `cancel` stops follow-up steps that have not started yet; a search already running is stopped with POST /api/search/stop — the two meanings are not mixed."""
    body, bad = await _json_object(req)
    if bad is not None:
        return bad
    if not (body.get("request") or "").strip():
        return JSONResponse({"error": _i18n.t("server.api_workflow_start.request_empty")}, status_code=400)
    _, _, err = _resolve_domain(body)
    if err is not None:
        return err
    _, llm_err = _llm_context(body.get("llm"))
    if llm_err:
        return JSONResponse({"error": llm_err}, status_code=400)
    with _lock:
        running = [w for w in WF.values() if w.get("status") in ("accepted", "running")]
    if running:
        return JSONResponse({"error": _i18n.t("server.api_workflow_start.already_running", workflow_id=str(running[0]['workflow_id'])), "workflow_id": running[0]["workflow_id"]},
                            status_code=409)
    wid = time.strftime("%Y%m%d_%H%M%S") + "_" + hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:6]
    w = {"workflow_id": wid, "status": "accepted", "request": body["request"], "domain": body.get("domain"), "source": body.get("source"),
         "phases": [{"id": ph, "state": "pending", "message": None, "result": None, "started_at": None, "ended_at": None} for ph in WF_PHASES],
         "current_phase": None, "cancel_requested": False, "generation": None, "command_id": None, "run_id": None,
         "server_instance_id": SERVER_INFO["instance_id"], "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "updated_at": None, "message": _i18n.source_text(_i18n.Msg("server.api_workflow_start.accepted"))}
    with _wf_lock:
        WF[wid] = w; _wf_save(w)
    threading.Thread(target=_workflow_run, args=(wid, body), daemon=True).start()
    return JSONResponse({"ok": True, "state": "accepted", "workflow_id": wid, "phases": [ph["id"] for ph in w["phases"]],
                         "poll": f"/api/workflow/{wid}", "cancel": f"/api/workflow/{wid}/cancel"}, status_code=202)


@app.get("/api/workflow")
async def api_workflow_list(limit: int = 20):
    with _wf_lock:
        rows = sorted(WF.values(), key=lambda w: w.get("created_at") or "", reverse=True)[:max(1, min(200, limit))]
        return {"workflows": [{k: w.get(k) for k in ("workflow_id", "status", "current_phase", "request", "domain", "generation", "run_id", "created_at", "updated_at")} for w in rows]}


@app.get("/api/workflow/{wid}")
async def api_workflow_get(wid: str):
    with _wf_lock:
        w = WF.get(wid)
        return dict(w) if w else JSONResponse({"error": _i18n.t("server.api_workflow_get.not_found", workflow_id=str(wid))}, status_code=404)


@app.post("/api/workflow/{wid}/cancel")
async def api_workflow_cancel(wid: str):
    """Cancels only follow-up steps that have not started yet. If the search was already accepted and is running, it is not stopped here — that is /api/search/stop's job."""
    with _wf_lock:
        w = WF.get(wid)
        if not w:
            return JSONResponse({"error": _i18n.t("server.api_workflow_cancel.not_found", workflow_id=str(wid))}, status_code=404)
        if w["status"] in ("completed", "failed", "blocked", "cancelled", "interrupted"):
            return JSONResponse({"ok": False, "state": w["status"], "note": _i18n.t("server.api_workflow_cancel.already_finished")}, status_code=409)
        if w.get("current_phase") == "search_start":
            return JSONResponse({"ok": False, "state": w["status"], "note": _i18n.t("server.api_workflow_cancel.in_search_start")}, status_code=409)
        w["cancel_requested"] = True; w["message"] = _i18n.source_text(_i18n.Msg("server.api_workflow_cancel.cancel_requested")); _wf_save(w)
        return {"ok": True, "state": w["status"], "cancel_requested": True}


@app.get("/api/tasks")
async def api_tasks():
    """Every task in **the same shape** — deploy/offline (one at a time) and training jobs (several, waiting on people).
    So the screen does not have to handle different responses per kind."""
    tasks = [_job_task()]
    for p in sorted(train_job.JOBS.glob("*.json")) if train_job.JOBS.exists() else []:
        try:
            tasks.append(_train_task(json.loads(p.read_text(encoding="utf-8"))))
        except (json.JSONDecodeError, OSError):
            continue
    active = [t for t in tasks if t["state"] in ("running", "waiting_human")]
    return {"tasks": tasks[::-1], "active": active[::-1],
            "human_wait": [t for t in tasks if t["human_wait"]],
            "states": list(TASK_STATES),
            "note": _i18n.t("server.api_tasks.note")}


@app.get("/api/train")
async def api_train_list():
    """Training job list — for showing on the home page the jobs that still have work for a person (review, approval)"""
    jobs = []
    for p in sorted(train_job.JOBS.glob("*.json")) if train_job.JOBS.exists() else []:
        try:
            jobs.append(_train_public(json.loads(p.read_text(encoding="utf-8"))))
        except (json.JSONDecodeError, OSError):
            continue
    return {"jobs": jobs[::-1], "human_wait": [j for j in jobs if j["human_wait"]], "flow": train_job.FLOW, "jobs_dir": str(train_job.JOBS)}


@app.get("/api/train/{job_id}")
async def api_train_get(job_id: str):
    try:
        j = train_job.load(job_id)
        return j | {"review_progress": _train_progress(j), "human_wait": j.get("state") in train_job.HUMAN}
    except OSError:
        return JSONResponse({"error": _i18n.t("server.api_train_get.not_found", job_id=str(job_id))}, status_code=404)
    except json.JSONDecodeError:
        return JSONResponse({"error": _i18n.t("server.api_train_get.busy")}, status_code=503)


_TRAIN_FORMS = {"query": r"[\w][\w.-]{0,80}", "source_id": r"[\w][\w.:~/-]{0,160}", "camera": r"[\w][\w.-]{0,40}"}   # letters of any script, digits, a few symbols
_SESSION_FORM = r"[\w][\w.-]{0,120}"


@app.post("/api/train")
async def api_train_new(req: Request):
    """Creates a job. Trigger numbers (labels/pairs/gates) come from the request — the server does not pick them arbitrarily"""
    b = await req.json()
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if not isinstance(b.get("query"), str) or not b["query"].strip() or not isinstance(b.get("source_id"), str) or not b["source_id"].strip():
        return JSONResponse({"error": _i18n.t("server.api_train_new.query_required")}, status_code=400)
    for field, form in _TRAIN_FORMS.items():                   # the runner's --query file, --collect-segment and --camera-id, and the device's session folder
        if field == "camera" and b.get("camera") in (None, ""):
            continue
        if not isinstance(b.get(field), str) or not re.fullmatch(form, b[field].strip()):
            return JSONResponse({"error": _i18n.t("server.api_train_new.bad_field", field=str(field))}, status_code=400)
    try:
        nums = {k: _num(b, k, cast, d, lo, hi) for k, cast, d, lo, hi in
                (("collect_min", int, 25, 1, 24 * 60), ("labels", int, 40, 0, 100000), ("pairs", int, 30, 0, 100000),
                 ("relabel_step", int, 20, 1, 100000), ("gate_fp_drop", float, 0.5, 0.0, 1.0), ("gate_recall_drop", float, 5.0, 0.0, 100.0))}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    ns = argparse.Namespace(query=b["query"].strip(), target_state=b.get("target_state") or "riding", source_id=b["source_id"].strip(),
                            camera=(b.get("camera") or "cam1").strip(), split_plan=b.get("split_plan"), test_sources=b.get("test_sources"),
                            force=bool(b.get("force")), **{k: v for k, (v, _) in nums.items()})
    decided = {k: (_i18n.source_text(_i18n.Msg("server.api_train_new.source_request")) if src else _i18n.source_text(_i18n.Msg("server.api_train_new.source_default"))) for k, (_, src) in nums.items()}
    try:
        j = train_job.new_job(ns)
        j = train_job.update(j["job_id"], lambda job: (job["spec"].__setitem__("threshold_source", decided), job)[1])
    except SystemExit as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    oplog.log("llm_cv", "train_job_new", job_id=j["job_id"], **{k: ns.__dict__[k] for k in ("query", "source_id", "labels", "pairs")})
    return {"ok": True, "job": _train_public(j), "threshold_source": decided}


@app.post("/api/train/{job_id}/advance")
async def api_train_advance(job_id: str, req: Request):
    """Advances one step. Some steps take long (generation, training, evaluation), so it runs on the job thread"""
    b = await req.json() if req.headers.get("content-type", "").startswith("application/json") else {}
    if not isinstance(b, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    sess = b.get("session")
    if sess not in (None, "") and (not isinstance(sess, str) or not re.fullmatch(_SESSION_FORM, sess) or ".." in sess):
        return JSONResponse({"error": _i18n.t("server.api_train_new.bad_field", field=str("session"))}, status_code=400)   # a local folder and a remote scp path
    try:
        cur = train_job.load(job_id)
    except (OSError, json.JSONDecodeError):
        return JSONResponse({"error": _i18n.t("server.api_train_advance.not_found", job_id=str(job_id))}, status_code=404)
    if cur["state"] in ("cancelled", "failed") and not b.get("retry"):
        return JSONResponse({"error": _i18n.t("server.api_train_advance.cannot_advance", state=str(cur['state'])) + (_i18n.t("server.api_train_advance.retry_hint") if cur["state"] == "failed" else "")}, status_code=409)
    args = _JobArgs(yes=bool(b.get("yes")), session=b.get("session"), pulled=bool(b.get("pulled")), approve_as=b.get("approve_as"),
                    retry=bool(b.get("retry")), force=bool(b.get("force")))

    def work():
        j = train_job.advance(job_id, args)
        _broadcast("train", {"job": _train_public(j)})
        return {"job_id": job_id, "state": j["state"], "msg": j["history"][-1]["msg"]}
    if not _start_job("train", _i18n.Msg("server.api_train_advance.title", job_id=str(job_id), state=str(cur['state'])), work):
        return JSONResponse({"error": _i18n.t("device_job.other_running", title=str(JOB['title']))}, status_code=409)
    return {"ok": True, "from": cur["state"]}


@app.post("/api/train/{job_id}/cancel")
async def api_train_cancel(job_id: str):
    for _ in range(3):                                        # on a race with the running executor, reread and cancel
        try:
            j = train_job.note(train_job.load(job_id), _i18n.source_text(_i18n.Msg("server.api_train_cancel.cancelled_note")), "cancelled")
            break
        except (OSError, json.JSONDecodeError):
            return JSONResponse({"error": _i18n.t("server.api_train_cancel.not_found", job_id=str(job_id))}, status_code=404)
        except train_job.StaleJob:
            continue
    else:
        return JSONResponse({"error": _i18n.t("server.api_train_cancel.busy")}, status_code=503)
    oplog.log("llm_cv", "train_job_cancel", job_id=job_id)
    return {"ok": True, "job": _train_public(j)}


@app.get("/api/search/aux")
async def api_aux_get():
    """Aux groups: the candidates attached to the current query and whether the runner applies them (rollback switch state).
    There can be several groups, so a `groups` list is **added** — existing fields stay so screens and callers do not break."""
    with _lock:
        s = STATE["search"]; spec = s.get("spec_full") if s else None
    all_groups = (spec or {}).get("aux_groups") or {}
    ag = all_groups.get("riding")
    cs = _candidate_status()
    return {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "query_id": (spec or {}).get("query_id"), "search_status": (s or {}).get("status"),
            "generation": RUNNER["gen"],
            "candidate_file": CFG.aux_candidate, "candidate": cs, "configured": cs["configured"],   # configured = whether the path is set, candidate.ok = file and approval confirmed
            "attached": _aux_public(ag),                    # (existing contract kept) riding summary
            # list of **settings attached** to the query. Whether the runner actually loaded and applies them cannot be told from this list —
            # applied/in_sync and the device status tell that.
            "groups": {g: {"group": g, "subject": (b or {}).get("subject"),
                           "labels": (b or {}).get("labels"), "enabled": bool((b or {}).get("enabled", True)),
                           "candidate_id": (b or {}).get("candidate_id"), "source": (b or {}).get("source"),
                           "variant": (b or {}).get("variant"), "tau": (b or {}).get("tau"), "delta": (b or {}).get("delta"),
                           "combine_policy": (b or {}).get("combine_policy"), "valid_s": (b or {}).get("valid_s"),
                           "approved_by": (b or {}).get("approved_by"), "attached_at": (b or {}).get("attached_at"),
                           "used_for": (_i18n.t("server.api_aux_get.used_for_riding") if g == "riding" else None)}   # groups whose use is not decided yet are unconfirmed
                       for g, b in sorted(all_groups.items())},
            "groups_meaning": _i18n.t("server.api_aux_get.groups_meaning"),
            "control_scope": "all_groups",                  # POST's off turns off **all** groups, not just one
            "control_note": _i18n.t("server.api_aux_get.control_note"),
            "requested": {"runner_mode": CFG.riding_aux, "enabled": CFG.riding_aux != "off"},        # settings requested from the server
            "applied": {"runner_mode": RUNNER["aux_mode"], "query_id": RUNNER["query_id"], "started_at": RUNNER["started_at"], "channels": RUNNER["channels"]},   # settings the runner was actually started with
            "in_sync": RUNNER["aux_mode"] is not None and RUNNER["aux_mode"] == CFG.riding_aux and RUNNER["query_id"] == (spec or {}).get("query_id"),
            "runner_mode": CFG.riding_aux, "enabled": CFG.riding_aux != "off",                        # (old fields kept)
            "compound": bool(spec and spec.get("target_type") == "compound"),
            "note": _i18n.t("server.api_aux_get.note")}


@app.post("/api/search/aux")
async def api_aux_set(req: Request):
    """Aux group rollback switch: {"enabled": true|false} — restarts the runner with --riding-aux auto|off (no recompile or resend)"""
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if "enabled" not in body:
        return JSONResponse({"error": _i18n.t("server.api_aux_set.enabled_required")}, status_code=400)
    want = "auto" if body["enabled"] else "off"
    prev = CFG.riding_aux
    CFG.riding_aux = want
    with _lock:
        s = STATE["search"]
        running = bool(s and s["status"] in ("deploying", "running"))
        spec = s.get("spec_full") if s else None
    oplog.log("llm_cv", "riding_aux_switch", enabled=(want != "off"), prev=prev, query_id=(spec or {}).get("query_id"))
    if not running or CFG.no_edge:
        return {"ok": True, "runner_mode": want, "enabled": want != "off", "restarted": False,
                "message": _i18n.t("server.api_aux_set.next_search") + (_i18n.t("server.api_aux_set.sample_suffix") if CFG.no_edge else _i18n.t("server.api_aux_set.no_runner_suffix"))}
    if JOB["running"]:
        CFG.riding_aux = prev
        return JSONResponse({"error": _i18n.t("server.api_aux_set.device_job_running", title=str(JOB['title']))}, status_code=409)

    def work():
        try:
            _set_status("deploying", _i18n.source_text(_i18n.Msg("server.api_aux_set.restarting", mode=("ON" if want != "off" else _i18n.Msg("server.api_aux_set.mode_off")))),
                        code="aux_restarting", params={"mode": "on" if want != "off" else "off"})
            npz = QUERY_DIR / f"query_{spec['query_id']}.npz"
            channels = (STATE["search"] or {}).get("channels") or orch.parse_channels(CFG.source)
            why = query_detector_mismatch(npz)                 # if the detector changed, do not start with the old query
            if why:
                _set_status("error", _i18n.source_text(_i18n.Msg("server.api_aux_set.not_restarted", why=str(why))), code="aux_not_restarted", params={"why": str(why)}); return
            rid = orch.new_run_id()                            # a restart is a new run too — record the owner with a run ID
            outs = orch.start_remote_channels(CFG.jetson, npz.name, channels, CFG.wake_url, CFG.cooldown, CFG.clip_engine, CFG.monitor_url, CFG.max_persons,
                                              conf_a=CFG.conf_a, min_person_h=CFG.min_person_h, max_fps=CFG.max_fps, idle_fps=CFG.idle_fps, self_body=getattr(CFG, "exclude_self_body", None), riding_aux=want,
                                              run_id=rid)
            _note_runner_start(want, spec.get("query_id"), channels, rid)
            _run_start(rid, spec, channels, want, reason="restart:aux")
            with _lock:
                STATE["search"]["channels"] = channels
                STATE["search"]["deployed_at"], STATE["search"]["deployed_ts"] = time.strftime("%Y-%m-%d %H:%M:%S"), time.time()
                STATE["search"]["_deployed_mono"] = time.monotonic()
            _set_status("running", _i18n.source_text(_i18n.Msg("server.api_aux_set.restarted", mode=("ON" if want != "off" else _i18n.Msg("server.api_aux_set.mode_off_rollback")), outputs=', '.join(outs))),
                        code="aux_restarted", params={"mode": "on" if want != "off" else "off", "outputs": list(outs)})
        except Exception as e:
            _set_status("error", f"{type(e).__name__}: {e}", code="aux_failed", params={"error_type": type(e).__name__, "error": str(e)})
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "runner_mode": want, "enabled": want != "off", "restarted": True}


@app.get("/api/search/policy")
async def api_policy_get():
    """The report priority policy of the currently active query + allowed keys and their meaning (read by the LLM and the screen)"""
    import relations
    with _lock:
        s = STATE["search"]; spec = s.get("spec_full") if s else None
    return {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "generation": RUNNER["gen"], "search_status": (s or {}).get("status"),
            "active": bool(spec), "query_id": spec.get("query_id") if spec else None,
            "policy": (spec or {}).get("report_policy") or (relations.DEFAULT_REPORT_POLICY if spec and spec.get("target_type") == "compound" else None),
            "cooldown_s": CFG.cooldown, "keys": relations.REPORT_PRIORITY_KEYS, "default": relations.DEFAULT_REPORT_POLICY,
            "note": _i18n.t("server.api_policy_get.note")}


@app.post("/api/search/policy")
async def api_policy_set(req: Request):
    """Replaces only the report priority policy — updates the query npz's meta, resends it, restarts the runner (no recompile). body: {priority: [...], object_class_order: [...]}"""
    import relations
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    with _lock:
        s = STATE["search"]; spec = s.get("spec_full") if s else None
    if not spec:
        return JSONResponse({"error": _i18n.t("server.api_policy_set.no_active_query")}, status_code=400)
    if spec.get("target_type") != "compound":
        return JSONResponse({"error": _i18n.t("server.api_policy_set.compound_only")}, status_code=400)
    bad = [k for k in (body.get("priority") or []) if k not in relations.REPORT_PRIORITY_KEYS]
    if bad:
        return JSONResponse({"error": _i18n.t("server.api_policy_set.unknown_keys", keys=str(bad), allowed=str(list(relations.REPORT_PRIORITY_KEYS)))}, status_code=400)
    policy = relations.normalize_policy({"priority": body.get("priority") or [], "object_class_order": body.get("object_class_order") or []})
    if not policy["priority"]:
        return JSONResponse({"error": _i18n.t("server.api_policy_set.priority_empty")}, status_code=400)
    if JOB["running"]:
        return JSONResponse({"error": _i18n.t("server.api_policy_set.device_job_running", title=str(JOB['title']))}, status_code=409)
    if CFG.no_edge:                                       # sample mode: update the state only
        with _lock:
            spec["report_policy"] = policy
        oplog.log("llm_cv", "report_policy_edit", query_id=spec["query_id"], sample=True, **policy)
        return {"ok": True, "policy": policy, "sample": True}

    def work():
        try:
            _set_status("deploying", _i18n.source_text(_i18n.Msg("server.api_policy_set.applying")), code="report_policy_applying")
            spec["report_policy"] = policy
            npz = QUERY_DIR / f"query_{spec['query_id']}.npz"
            arrays = dict(np.load(npz)); meta = json.loads(str(arrays["meta"])); meta["report_policy"] = policy
            arrays["meta"] = np.array(json.dumps(meta, ensure_ascii=False)); np.savez(npz, **arrays)
            (QUERY_DIR / f"query_{spec['query_id']}.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            orch.scp(CFG.jetson, npz, f"{orch.JETSON_DIR}/")
            channels = s.get("channels") or orch.parse_channels(CFG.source)
            why = query_detector_mismatch(npz)
            if why:
                _set_status("error", _i18n.source_text(_i18n.Msg("server.api_policy_set.not_restarted", why=str(why))), code="report_policy_not_restarted", params={"why": str(why)}); return
            rid = orch.new_run_id()
            outs = orch.start_remote_channels(CFG.jetson, npz.name, channels, CFG.wake_url, CFG.cooldown, CFG.clip_engine, CFG.monitor_url, CFG.max_persons,
                                              conf_a=CFG.conf_a, min_person_h=CFG.min_person_h, max_fps=CFG.max_fps, idle_fps=CFG.idle_fps, self_body=getattr(CFG, "exclude_self_body", None), riding_aux=CFG.riding_aux,
                                              run_id=rid)
            _note_runner_start(CFG.riding_aux, spec.get("query_id"), channels, rid)
            _run_start(rid, spec, channels, CFG.riding_aux, reason="restart:edge_prompt")
            _run_start(rid, spec, channels, CFG.riding_aux, reason="restart:report_policy")
            with _lock:
                s["channels"] = channels; s["deployed_at"], s["deployed_ts"] = time.strftime("%Y-%m-%d %H:%M:%S"), time.time()
                s["_deployed_mono"] = time.monotonic()
            _set_status("running", _i18n.source_text(_i18n.Msg("server.api_policy_set.applied", outputs=', '.join(outs))), code="report_policy_applied", params={"outputs": list(outs)})
            oplog.log("llm_cv", "report_policy_edit", query_id=spec["query_id"], **policy)
        except Exception as e:
            _set_status("error", f"{type(e).__name__}: {e}", code="report_policy_failed", params={"error_type": type(e).__name__, "error": str(e)})
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "policy": policy}


@app.post("/api/search/edge")
async def api_edge(req: Request):
    """Replaces only the edge sLLM prompt (scene and report instructions) — embeddings unchanged; only the npz's meta is updated and resent, and the runner restarted"""
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    with _lock:
        s = STATE["search"]
        spec = s.get("spec_full") if s else None
    if not spec:
        return JSONResponse({"error": _i18n.t("server.api_edge.no_active_query")}, status_code=400)
    if JOB["running"]:
        return JSONResponse({"error": _i18n.t("server.api_edge.device_job_running", title=str(JOB['title']))}, status_code=409)
    edge = {"scene": (body.get("scene") or "").strip()[:cq.EDGE_MAX["scene"]] or cq.EDGE_DEFAULT["scene"],
            "report_style": (body.get("report_style") or "").strip()[:cq.EDGE_MAX["report_style"]]}

    def work():
        try:
            _set_status("deploying", _i18n.source_text(_i18n.Msg("server.api_edge.applying")), code="edge_prompt_applying")
            spec["edge"] = edge
            npz = QUERY_DIR / f"query_{spec['query_id']}.npz"
            arrays = dict(np.load(npz))
            meta = json.loads(str(arrays["meta"]))
            meta["edge"] = cq.device_edge(edge)                 # the device's default scene sentence (compile_query.device_edge); the app keeps the server's
            arrays["meta"] = np.array(json.dumps(meta, ensure_ascii=False))
            np.savez(npz, **arrays)
            (QUERY_DIR / f"query_{spec['query_id']}.json").write_text(
                json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            orch.scp(CFG.jetson, npz, f"{orch.JETSON_DIR}/")
            channels = s.get("channels") or orch.parse_channels(CFG.source)
            why = query_detector_mismatch(npz)
            if why:
                _set_status("error", _i18n.source_text(_i18n.Msg("server.api_edge.not_restarted", why=str(why))), code="edge_prompt_not_restarted", params={"why": str(why)}); return
            rid = orch.new_run_id()
            outs = orch.start_remote_channels(CFG.jetson, npz.name, channels, CFG.wake_url, CFG.cooldown,
                                              CFG.clip_engine, CFG.monitor_url, CFG.max_persons,
                                              conf_a=CFG.conf_a, min_person_h=CFG.min_person_h, max_fps=CFG.max_fps, idle_fps=CFG.idle_fps, self_body=getattr(CFG, "exclude_self_body", None), riding_aux=CFG.riding_aux,
                                              run_id=rid)
            _note_runner_start(CFG.riding_aux, spec.get("query_id"), channels, rid)
            with _lock:
                s["edge"], s["channels"] = edge, channels
                s["deployed_at"], s["deployed_ts"] = time.strftime("%Y-%m-%d %H:%M:%S"), time.time()
                s["_deployed_mono"] = time.monotonic()
            _set_status("running", _i18n.source_text(_i18n.Msg("server.api_edge.applied", outputs=', '.join(outs))), code="edge_prompt_applied", params={"outputs": list(outs)})
            oplog.log("llm_cv", "edge_prompt_edit", query_id=spec["query_id"], **edge)
        except Exception as e:
            _set_status("error", _i18n.source_text(_i18n.Msg("server.api_edge.failed", error_type=str(type(e).__name__), error=str(e))),
                        code="edge_prompt_failed", params={"error_type": type(e).__name__, "error": str(e)})
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True}


# ──────────────────── Offline analysis of recorded video ────────────────────
OFFLINE = {"done": {}, "results": []}          # results: recent analysis results (newest first), thumbnails as files
OFFLINE_DIR = EVENT_DIR / "offline"


def _offline_job(body: dict) -> dict:
    request, source = body["request"].strip(), body["source"].strip()
    job_id = time.strftime("%Y%m%d_%H%M%S")
    if CFG.no_edge:                                       # sample mode: return a finished mock result at the service boundary
        _job_line(_i18n.Msg("server._offline_job.sample"))
        result = {"job_id": job_id, "request": request, "source": source, "query_id": SAMPLE_SPEC["query_id"], "description": SAMPLE_SPEC["description"],
                  "summary": {"n_matches": 0, "elapsed_s": 0.0, "speed_x": 0.0, "matches": []}, "report": SAMPLE_ANSWER,
                  "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"), "matches": [], "sample": True}
        with _lock:
            OFFLINE["results"].insert(0, result); del OFFLINE["results"][20:]
        _broadcast("offline", {"result": {k: v for k, v in result.items() if k != "summary"}})
        return {"job_id": job_id, "n_matches": 0, "elapsed_s": 0.0, "speed_x": 0.0, "sample": True}
    spec, npz = _compile_push(request, status=_job_line, domain=body.get("domain") or None)
    OFFLINE["done"].pop(spec["query_id"], None)
    _job_line(_i18n.Msg("server._offline_job.runner_start", source=str(source)))
    with _lock:
        if STATE["search"] and STATE["search"]["status"] in ("deploying", "running"):
            _search_msg(STATE["search"], _i18n.source_text(_i18n.Msg("server._offline_job.search_stopped")), code="search_stopped_offline", status="stopped")
    _broadcast("state", {"search": _search_public()})
    remote_dir, log = orch.start_offline(CFG.jetson, npz.name, source, job_id, CFG.wake_url, CFG.max_persons,
                                         conf_a=body.get("conf_a") or CFG.conf_a, min_person_h=body.get("min_person_h") or CFG.min_person_h)
    t0, last = time.monotonic(), ""
    while True:
        time.sleep(4)
        pr = orch.offline_progress(CFG.jetson, log)
        if pr["line"] and pr["line"] != last:
            last = pr["line"]; _job_line(pr["line"])
        if spec["query_id"] in OFFLINE["done"] or not pr["alive"]:
            break
        if time.monotonic() - t0 > 3600:
            raise RuntimeError(_i18n.source_text(_i18n.Msg("server._offline_job.timeout")))
    local = OFFLINE_DIR / job_id
    _job_line(_i18n.Msg("server._offline_job.fetching"))
    summary = _finite_json(orch.fetch_offline(CFG.jetson, remote_dir, local))   # the device's summary.json
    if not summary:
        tail = orch.ssh(CFG.jetson, f"tail -n 5 {log}")
        raise RuntimeError(_i18n.source_text(_i18n.Msg("server._offline_job.no_result")) + tail.strip()[-400:])
    _job_line(_i18n.Msg("server._offline_job.summarizing", count=str(summary['n_matches'])))
    try:
        text = orch.compose_offline_summary(BACKEND, request, summary)
    except Exception as e:
        text = _i18n.source_text(_i18n.Msg("server._offline_job.summary_failed", error_type=str(type(e).__name__), error=str(e)))
    result = {"job_id": job_id, "request": request, "source": source, "query_id": spec["query_id"], "description": spec["description"],
              "summary": summary, "report": text, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "matches": [{**m, "thumb_url": _offline_thumb_url(job_id, m.get("thumb"))} for m in summary.get("matches", [])]}
    with _lock:
        OFFLINE["results"].insert(0, result)
        del OFFLINE["results"][20:]
    (local / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    oplog.log("events", "offline_analysis", request=request, source=source, query_id=spec["query_id"], n_matches=summary["n_matches"],
              elapsed_s=summary.get("elapsed_s"), speed_x=summary.get("speed_x"), report=text, job_id=job_id)
    _broadcast("offline", {"result": {k: v for k, v in result.items() if k != "summary"}})
    return {"job_id": job_id, "n_matches": summary["n_matches"], "elapsed_s": summary.get("elapsed_s"), "speed_x": summary.get("speed_x")}


@app.get("/offline")
async def offline_page():
    return FileResponse(HERE / "static" / "offline.html")


@app.get("/api/offline")
async def api_offline_list():
    with _lock:
        return {"results": [{k: v for k, v in r.items() if k != "summary"} for r in OFFLINE["results"]], "job": _job_public(),
                "lines": list(JOB["lines"][-200:]), "edge": CFG.jetson}


@app.post("/api/offline")
async def api_offline_start(req: Request):
    body = await req.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": _i18n.t("request.body_needs_json_object")}, status_code=400)
    if not (body.get("request") or "").strip() or not (body.get("source") or "").strip():
        return JSONResponse({"error": _i18n.t("server.api_offline_start.request_source_required")}, status_code=400)
    if body.get("domain"):                                   # offline jobs can choose a pack too (e.g. license plate / open-vocabulary tests) — otherwise the server's current domain
        try:
            domain_defs.load(body["domain"])
        except domain_defs.DomainError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
    title = _i18n.Msg("server.api_offline_start.title", source=str(body['source'].strip()[:40]), request=str(body['request'].strip()[:40]))
    if not _start_job("offline", title, _offline_job, body):
        return JSONResponse({"error": _i18n.t("device_job.other_running", title=str(JOB['title']))}, status_code=409)
    oplog.log("llm_cv", "offline_request", request=body["request"], source=body["source"])
    return {"ok": True}


def _offline_thumb_url(job_id: str, thumb) -> str | None:
    """The address of a match thumbnail named in the device's summary — a plain file name only (the old pages put it into <img src>)."""
    t = thumb if isinstance(thumb, str) else ""
    return f"/api/offline/{job_id}/{t}" if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,120}", t) else None


@app.get("/api/offline/{job_id}/{name}")
async def api_offline_thumb(job_id: str, name: str, face_safe: str | None = None):
    p = (OFFLINE_DIR / job_id / name).resolve()
    if not p.is_relative_to(OFFLINE_DIR.resolve()) or not p.exists() or p.suffix not in (".jpg", ".json", ".jsonl"):
        return Response(status_code=404)
    return await asyncio.to_thread(_face_blur_legacy_q, p, face_safe) if p.suffix == ".jpg" else FileResponse(p)


# ── Common task API v1 ──────────────────────────────────────────────────────────────────────────────────────
# Data formats are in contracts/v0, execution in deploy/pc_tools/tasks. MCP also goes through this HTTP and uses the same run IDs.
# Response envelope: success {"api_version","server_instance_id","data"} · failure {"api_version","server_instance_id","error":{code,message,retryable,details?}}
# server_instance_id is the server's fixed instance ID (the same across restarts, different if the data root changes).
API_V1 = "efantas.api/v0"
_TASKS = None
_TASKS_LOCK = threading.Lock()


def _tasks():
    global _TASKS
    with _TASKS_LOCK:
        if _TASKS is None:
            from tasks import sessions as _task_sessions
            from tasks.service import TaskService
            _task_sessions.set_stream_provider(_streams_for_sessions)   # camera-node streams become live-session camera inputs (stream:<name>)
            _TASKS = TaskService(root=EVENT_DIR.parent / "v1", server_instance_id=SERVER_INFO["instance_id"],
                                 interpreter=_task_interpreter, local_vlm=LocalVlm).start()
    return _TASKS


def _task_interpreter(messages: list, llm: str | None = None) -> dict:
    """3-2: natural language → TaskSpec JSON via an LLM (purpose task_spec — llm_router manages the model and usage). Sample mode uses fixed rules.
    llm = auto (default) | external | local. auto uses the external API first if there is one, and on exhausted credits or connection failure **falls back to the local sLLM and records that**.
    local, like the existing query interpretation (_compile), prepares the request-server sLLM right before interpretation and holds the in-use mark."""
    from tasks.service import ServiceError
    import safety_chat as sc
    choice = llm or "auto"
    allowed = ("auto",) if CFG.no_edge else INTERP_PROFILES
    if choice not in allowed:                                   # not ignored — even in sample mode
        raise ServiceError("llm_profile_not_supported", _i18n.Msg("interpret.llm_profile_not_supported", profile=str(choice), supported=str(', '.join(allowed))), 400,
                           details={"supported": list(allowed)})
    if CFG.no_edge:
        return {"text": _sample_task_answer(messages), "model": "sample-rules", "profile": "sample"}
    ext_ok = bool(sc.EXT_URL and sc.EXT_KEY)
    order = (["external", "local"] if ext_ok else ["local"]) if choice == "auto" else [choice]
    first = None
    for prof in order:
        try:
            out = _interpret_with(prof, messages)
        except ServiceError as e:
            if choice == "auto" and prof == "external" and e.code in ("llm_quota_exhausted", "llm_failed", "llm_unavailable"):
                first = e
                continue
            raise
        if first:
            out["fallback"] = {"from": "external", "reason": first.code, "message": first.text()}
        return out
    raise ServiceError("llm_unavailable", _i18n.Msg("interpret.no_llm_available"), 503)


def _sllm_failed(e) -> "_i18n.Msg":
    """Local sLLM preparation failure (SL.SllmError) → the v1 error sentence 'The local sLLM could not be prepared (code) — action'. The action is the runtime manager's default sentence (ACTIONS) — empty for an unknown code"""
    if e.code in SL.ACTIONS:
        return _i18n.Msg("sllm.prepare_failed", code=str(e.code), action=_i18n.forms(SL.KO[f"action.{e.code}"], _i18n.Msg(f"sllm.action.{e.code}")))   # the Korean side is Korean on any server
    return _i18n.Msg("sllm.prepare_failed_no_action", code=str(e.code))


def _interpret_with(profile: str, messages: list) -> dict:
    from tasks.service import ServiceError
    import safety_chat as sc
    backend = _backend_for(profile)
    if profile == "external" and (not backend or sc.backend_kind(backend) != sc.KIND_EXTERNAL):
        raise ServiceError("llm_unavailable", _i18n.Msg("interpret.no_external_llm"), 503)
    use_local = bool(backend) and sc.backend_kind(backend) == sc.KIND_LOCAL
    holder = f"task_spec:{uuid.uuid4().hex[:8]}"
    if use_local:
        if SLLM is None:
            raise ServiceError("local_llm_unavailable", _i18n.Msg("interpret.no_local_llm_manager"), 503)
        SLLM.acquire("request_server", holder, "task_spec")
    try:
        if use_local:
            try:
                SLLM.ensure_ready("request_server", "task_spec", _sllm_policy()["request_server"]["mode"])
            except SL.SllmError as e:
                raise ServiceError("local_llm_unavailable", _sllm_failed(e), 503,
                                   retryable=e.code in ("timeout", "start_failed", "memory_insufficient", "port_in_use"), details=e.public(msgs=True)) from e
        try:
            from tasks import interpret as _interp
            text = llm_router.chat_text(backend, messages, "task_spec", timeout=180,
                                        gen={"temperature": 0, "max_tokens": 1500, "reasoning_max_completion_tokens": 8000}, json_mode=True,
                                        schema=_interp.response_schema() if use_local else None)   # local binds the shape with a generation grammar
        except Exception as e:                                  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            if "429" in msg and any(k in msg.lower() for k in ("credit", "quota", "billing")):
                raise ServiceError("llm_quota_exhausted", _i18n.Msg("interpret.llm_quota_exhausted_use_local"),
                                   503, details={"provider_message": msg[:300]}) from e
            raise ServiceError("llm_failed", _i18n.Msg("interpret.llm_failed_profile", profile=str(profile), detail=str(msg)[:max(0, 487 - len(str(profile)))]), 502, retryable=True) from e
        model = llm_router.route(backend, "task_spec")[3]
        if use_local:
            rid = SLLM.target_rt.get("request_server")
            model = (SLLM.observe(rid) or {}).get("model_id") or "local-sllm"
        return {"text": text, "model": model, "profile": profile}
    finally:
        if use_local:
            SLLM.release(holder)


def _sample_task_answer(messages: list) -> str:
    """Sample mode (--no-edge): fixed rules only, no external LLM — person count · license plate text · anything else asks back.
    The words it looks for and the concept words it writes are language data (SAMPLE_COUNT_WORDS · SAMPLE_PLATE_WORD · SAMPLE_PLATE_TEXT · SAMPLE_PERSON_WORD · SAMPLE_CONCEPTS;
    examples: tasks/lang/ko/sample_mode.md)."""
    import re as _re
    req = next((l.split("Request:", 1)[1].strip() for l in messages[1]["content"].splitlines() if l.startswith("Request:")), "")
    count = any(w in req for w in SAMPLE_COUNT_WORDS)
    if SAMPLE_PLATE_WORD in req:
        m = _re.search(SAMPLE_PLATE_TEXT, req)
        val = m.group(1) if m else None
        if not val:
            return json.dumps({"kind": "clarify", "question": _i18n.source_text(_i18n.Msg("server._sample_task_answer.plate_question")), "options": []}, ensure_ascii=False)
        t = {"action": "count" if count else "find",
             "roles": [{"role_id": "car", "concept": SAMPLE_CONCEPTS["car"]}, {"role_id": "plate", "concept": SAMPLE_CONCEPTS["plate"], "parent_role_id": "car"}],
             "conditions": [{"condition_id": "plate_text", "role_id": "plate", "kind": "text", "operator": "contains", "value": val}],
             "match": {"semantics": "strict", "expr": {"op": "condition", "condition_id": "plate_text"}},
             "output": {"kind": "answer", "evidence": ["crop", "text"], "role_id": "car"}}
        if count:
            t["aggregate"] = {"kind": "count", "of": "car", "scope": "frame"}
        return json.dumps({"kind": "task", "task": t,
                           "summary": _i18n.source_text(_i18n.Msg("server._sample_task_answer.plate_summary", text=str(val),
                                                                  action=_i18n.Msg("server._sample_task_answer.counts") if count else _i18n.Msg("server._sample_task_answer.finds"))),
                           "assumptions": [_i18n.source_text(_i18n.Msg("server._sample_task_answer.car_assumption"))]}, ensure_ascii=False)
    if SAMPLE_PERSON_WORD in req:
        t = {"action": "count", "roles": [{"role_id": "person", "concept": SAMPLE_CONCEPTS["person"]}], "conditions": [],
             "aggregate": {"kind": "count", "of": "person", "scope": "frame"}, "output": {"kind": "answer", "evidence": ["boxes"], "role_id": "person"}}
        return json.dumps({"kind": "task", "task": t, "summary": _i18n.source_text(_i18n.Msg("server._sample_task_answer.person_summary")), "assumptions": []}, ensure_ascii=False)
    return json.dumps({"kind": "clarify", "question": _i18n.source_text(_i18n.Msg("server._sample_task_answer.what_question")),
                       "options": [_i18n.source_text(_i18n.Msg("server._sample_task_answer.option_person_count")),
                                   _i18n.source_text(_i18n.Msg("server._sample_task_answer.option_plate_car"))]}, ensure_ascii=False)


def _v1_ok(data, status: int = 200):
    return JSONResponse({"api_version": API_V1, "server_instance_id": SERVER_INFO["instance_id"], "data": data}, status_code=status)


def _v1_err(code: str, message: str, status: int, retryable: bool = False, details: dict | None = None):
    err = {"code": code, "message": message, "retryable": retryable, **({"details": _i18n.resolve(details)} if details else {})}   # sentences inside details in the requested language too
    return JSONResponse({"api_version": API_V1, "server_instance_id": SERVER_INFO["instance_id"], "error": err}, status_code=status)


def _cmd_status(out, default: int = 200):
    """HTTP status of a change request carrying a command ID: 202 while running in the background, otherwise the default. Returned as (data, status)."""
    if isinstance(out, tuple):
        out, default = out
    started = isinstance(out, dict) and (out.get("accepted") or (out.get("replayed") and (out.get("command") or {}).get("state") == "started"))
    return out, (202 if started else default)


def _service_error_class():
    """(tasks.service.ServiceError, None), or (None, a v1 503 response) when the task service cannot be loaded — for example a missing or broken
    language data file. Every /api/v1 handler that needs the service takes its error class from here, so a broken installation answers in the
    v1 error envelope instead of a bare 500."""
    try:
        from tasks.service import ServiceError
    except Exception as e:                                         # noqa: BLE001
        return None, _v1_err("service_unavailable", _i18n.t("server._v1_call.service_unavailable", error_type=type(e).__name__, error=str(e)), 503)
    return ServiceError, None


async def _v1_call(fn, status: int = 200):
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    try:
        data = await asyncio.to_thread(fn)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status, e.retryable, e.details)
    if isinstance(data, tuple):                                    # (data, status)
        data, status = data
    return _v1_ok(data, status)


async def _v1_body(req: Request) -> dict | None:
    try:
        b = await req.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return b if isinstance(b, dict) else None


@app.get("/api/v1/capabilities")
async def api_v1_capabilities():
    return await _v1_call(lambda: {**_tasks().capabilities(), "interpretation": _interp_capabilities(), "assistant": _assistant_capability()})


@app.get("/api/v1/languages")
async def api_v1_languages():
    """Languages of the server sentences — per language, who translated it (machine translation), whether it was reviewed, and how complete its sentences are"""
    return await _v1_call(lambda: _tasks().languages())


INTERP_PROFILES = ("auto", "local", "external")


def _clarification_capability() -> dict:
    """Declares support for clarification IDs and options — the app sends clarification_id · option_id only after seeing this. If absent or malformed, only the old reply."""
    from tasks import interpret as _interp
    from tasks.service import TaskService as _TS
    return {"version": 1, "choices": True, "request_fields": ["clarification_id", "option_id", "reply"], "ttl_s": _TS.CLARIFY_TTL_S,
            "reply_max_chars": _interp.REPLY_MAX, "follow_up_marker": _interp.FOLLOW_UP,
            "origin_values": ["server", "model"],              # values of the response's clarification.origin
            "reason_values": {"server": ["unused_role", "interpretation_incomplete"], "model": ["ambiguous_request", "inexpressible_request"]},   # values of clarification.reason (not readiness codes — even for the server's unused_role clarification the readiness code is the old inexpressible_request)
            "errors": ["clarification_id_required", "clarification_id_invalid", "option_id_invalid", "clarification_answer_required", "clarification_not_found",
                       "clarification_expired", "clarification_mismatch", "clarification_option_not_found", "reply_too_long"]}


def _interp_capabilities() -> dict:
    """Declares the natural-language interpretation profiles — the app reads this instead of indirectly guessing from the server version. An explicit unknown profile gives 400 llm_profile_not_supported."""
    import safety_chat as sc
    if CFG.no_edge:
        return {"profiles": ["auto"], "default": "auto", "sample": True, "available": {"auto": True},
                "fallback": {"auto": None}, "unsupported_profile_error": "llm_profile_not_supported",
                "generated_text_language": "source",            # the sample rules always write the original (Korean)
                "note": _i18n.t("interpret.capability.sample_note"), "clarification": _clarification_capability()}
    model, _ = _request_llm_model()
    return {"profiles": list(INTERP_PROFILES), "default": "auto",
            "available": {"external": bool(sc.EXT_URL and sc.EXT_KEY), "local": bool(model)},
            "fallback": {"auto": _i18n.t("interpret.capability.fallback_auto"),
                         "local": None, "external": None},
            "local_model": os.path.basename(model) if model else None, "unsupported_profile_error": "llm_profile_not_supported",
            "generated_text_language": "request",              # ask the LLM to write summary · assumptions · question · options in the request language (Accept-Language) — the model may not comply
            "note": _i18n.t("interpret.capability.note"), "clarification": _clarification_capability()}


# ── Local LLM path for assistant chat — checks, grammar and answer parsing are in tasks/assistant_chat.py ──
# Stateless: it does not store chat text (the log holds token counts, times, tool names), does not run tools, and does not fall back to an external API.
_ASSISTANT_SLOT = threading.Lock()                              # one assistant request at a time (the runtime has one slot). It queues with interpretation and reports inside llama-server


def _assistant_state() -> dict:
    """Configuration and observation of the local LLM the assistant chat will use — capabilities.assistant and POST /api/v1/assistant/messages look at the same thing"""
    if CFG.no_edge or SLLM is None:
        return {"sample": bool(CFG.no_edge), "manager": SLLM is not None}
    model, _ = _request_llm_model()
    rid = SLLM.target_rt.get("request_server")
    obs, job, ctx = {}, None, None
    if rid:
        try:
            obs = SLLM.observe(rid)
            job = SLLM.job(SLLM.active_job.get(rid)) if SLLM.active_job.get(rid) else None
        except Exception:                                        # noqa: BLE001  an observation failure is 'unknown' — passing an empty observation would advertise 'supported · starts on request'
            return {"unknown": True}
        try:                                                     # context length = the value in the config file the runtime reads (the request-server runtime is always this PC). Unknown (null) if absent
            ctx = int(json.loads(Path(SLLM.runtimes[rid].config_path).expanduser().read_text(encoding="utf-8")).get("ctx_size") or 0) or None
        except (OSError, ValueError, TypeError, AttributeError):
            ctx = None
    return {"sample": False, "manager": True, "model_path": model, "observed": obs, "job_state": (job or {}).get("state"),
            "mode": _sllm_policy()["request_server"]["mode"], "target": _local_llm_target(), "context_tokens": ctx,
            "shared_runtime": SLLM.target_rt.get("request_server") == SLLM.target_rt.get("analysis_device")}


def _assistant_capability() -> dict:
    from tasks import assistant_chat as AC
    try:
        return AC.capability(**_assistant_state())
    except Exception:                                            # noqa: BLE001  so this block does not kill the whole capabilities document — answer 'not supported (state_unknown)'
        return AC.capability(unknown=True)


def _assistant_generate(messages: list, schema, max_tokens: int, left: float, cancel, model: str) -> tuple:
    """One call to the local runtime → (body, finish_reason, usage). Same llm_router path as request interpretation (including thinking off), streamed and collected.
    A helper thread makes the call and this thread checks cancellation (cancel) and the deadline (left) every 0.2 s. Before the first token (queueing, prompt processing) the runtime connection cannot be cut,
    so it returns first without waiting and frees the assistant slot — so a request resent right after a cancel does not get 429 because of its own earlier request.
    The abandoned call is closed by the helper thread as soon as a response arrives (at the next token). Until then the runtime keeps processing that request (new requests queue inside the runtime)."""
    import requests
    import safety_chat as sc
    from tasks import assistant_chat as AC
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": AC.TEMPERATURE}
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "response", "schema": schema, "strict": False}}
    t0 = time.monotonic()
    left = max(float(left), 1.0)
    box, dropped = {}, threading.Event()

    def check():                                                # the helper thread calls this for every line
        if dropped.is_set():
            raise AC.Cancelled()

    def call():
        try:
            r, _ = llm_router.post_chat(sc.LOCAL_BACKEND, body, "assistant", left, stream=True)
            try:
                if not dropped.is_set():
                    box["out"] = AC.read_stream(r.iter_lines(), check)
            finally:
                r.close()
        except BaseException as e:                              # noqa: BLE001  whatever is raised in this thread is re-raised on the caller's side
            box["error"] = e

    th = threading.Thread(target=call, name="assistant-llm", daemon=True)
    th.start()
    while True:
        th.join(0.2)
        if not th.is_alive():
            break
        if cancel.is_set() or time.monotonic() - t0 > left:
            dropped.set()
            if cancel.is_set():
                raise AC.Cancelled()
            raise requests.Timeout("assistant deadline")
    if "error" in box:
        raise box["error"]
    text, finish, usage = box["out"]
    llm_router.record_usage("assistant", model, usage, (time.monotonic() - t0) * 1000)   # token counts only — no text is kept
    return text, finish, usage


def _assistant_wait_ready(mode: str, cancel) -> dict:
    """Waits until the local runtime is ready (up to prepare_wait_s) — checking for cancellation every 0.2 s even while waiting.
    If the app drops the connection, it returns Cancelled at once and releases the assistant slot and the in-use mark. The preparation itself does not stop (interpretation and reports share the same runtime)."""
    from tasks import assistant_chat as AC
    box = {}

    def wait():
        try:
            box["obs"] = SLLM.ensure_ready("request_server", "assistant", mode, timeout=AC.LIMITS["prepare_wait_s"])
        except BaseException as e:                              # noqa: BLE001  re-raised on the caller's side
            box["error"] = e
    th = threading.Thread(target=wait, name="assistant-prepare", daemon=True)
    th.start()
    while True:
        th.join(0.2)
        if not th.is_alive():
            break
        if cancel.is_set():
            raise AC.Cancelled()
    if "error" in box:
        raise box["error"]
    return box["obs"]


def _assistant_reply(body: dict, cancel) -> dict:
    """Body of POST /api/v1/assistant/messages (worker thread): server check → support → request check → in-use mark and preparation (up to 45 s) → local model → the answer, checked again.
    If preparation does not finish within 45 s, it returns 503 and the preparation continues in the background (it does not hold the request for minutes as request interpretation does)."""
    import requests
    from tasks.service import ServiceError
    from tasks import assistant_chat as AC
    t0, meta = time.monotonic(), None
    try:
        AC.check_instance(body, SERVER_INFO["instance_id"])
        try:
            st = _assistant_state()
        except Exception as e:                                  # noqa: BLE001  the state could not be read — just send again a bit later
            raise AC.AssistantError("local_llm_unavailable", _i18n.Msg("assistant.state_unknown_retry"), 503, retryable=True,
                                    details={"code": "state_unknown", "retry_after_s": AC.BUSY_RETRY_S}) from e
        if st.get("unknown"):                                   # the state could not be observed — just send again a bit later (the capability declaration says supported=false · state_unknown)
            raise AC.AssistantError("local_llm_unavailable", _i18n.Msg("assistant.state_unknown_retry"), 503, retryable=True,
                                    details={"code": "state_unknown", "retry_after_s": AC.BUSY_RETRY_S})
        cap = AC.capability(**st)
        if not cap["supported"]:
            raise AC.AssistantError("assistant_not_supported", AC.UNSUPPORTED[cap["reason"]], 501, details={"reason": cap["reason"]})
        rq = AC.parse_request(body, cap["limits"])
        meta = {"purpose": rq["purpose"], "request_id": rq["request_id"], "chars": rq["total_chars"], "messages": len(rq["messages"]),
                "tools_offered": [t["name"] for t in rq["tools"]], "outcome": "error"}
        if not _ASSISTANT_SLOT.acquire(blocking=False):
            raise AC.AssistantError("assistant_busy", _i18n.Msg("assistant.busy"), 429, retryable=True,
                                    details={"retry_after_s": AC.BUSY_RETRY_S})
        holder = f"assistant:{uuid.uuid4().hex[:8]}"
        try:
            try:
                SLLM.acquire("request_server", holder, "assistant")
                obs = _assistant_wait_ready(st["mode"], cancel)
            except SL.SllmError as e:
                job = SLLM.job((e.detail or {}).get("job_id") or "") if e.code == "timeout" else None
                if job and not job.get("finished_at"):          # still coming up — the preparation continues
                    raise AC.AssistantError("local_llm_unavailable", _i18n.Msg("assistant.local_llm_preparing"), 503, retryable=True,
                                            details={"code": "timeout", "message": _i18n.Msg("assistant.prepare_not_ready", seconds=str(AC.LIMITS['prepare_wait_s'])),
                                                     "action": _i18n.Msg("assistant.retry_later"), "state": job.get("state"), "retry_after_s": AC.PREPARE_RETRY_S,
                                                     "detail": {"job_id": job.get("job_id")}}) from e
                raise AC.AssistantError("local_llm_unavailable", _sllm_failed(e), 503,
                                        retryable=e.code in ("timeout", "start_failed", "memory_insufficient", "port_in_use"), details=e.public(msgs=True)) from e
            model = os.path.basename(str((obs or {}).get("model_id") or st.get("model_path") or "")) or "local-sllm"
            meta["model"] = model
            try:
                out = AC.reply(rq, lambda m, s, n, left: _assistant_generate(m, s, n, left, cancel, model), AC.LIMITS["timeout_s"],
                               clock=time.monotonic)
            except (AC.AssistantError, AC.Cancelled):
                raise
            except requests.Timeout as e:
                raise AC.upstream_error(None, "", timed_out=True) from e
            except Exception as e:                              # noqa: BLE001  connection failure, HTTP error, disconnect while streaming
                raise AC.upstream_error(getattr(getattr(e, "response", None), "status_code", None), f"{type(e).__name__}: {e}",
                                        context_tokens=cap["limits"]["context_tokens"]) from e
        finally:
            SLLM.release(holder)
            _ASSISTANT_SLOT.release()
        meta.update(outcome=out["stop_reason"], attempts=out["attempts"], tools_called=[b["name"] for b in out["content"] if b["type"] == "tool_use"],
                    **out["usage"])
        return {**out, "model": model, "ms": round((time.monotonic() - t0) * 1000), "request_id": rq["request_id"]}
    except AC.Cancelled:
        meta["outcome"] = "cancelled"
        raise ServiceError("assistant_cancelled", _i18n.Msg("assistant.cancelled"), 499) from None   # the app already disconnected — this response will not be delivered
    except AC.AssistantError as e:
        if meta is not None:
            meta["outcome"] = e.code
        raise ServiceError(e.code, e.msg or e.message, e.status, e.retryable, e.details) from e
    finally:
        if meta is not None:                                     # one line only for requests that passed the checks — no text
            oplog.log("llm_cv", "assistant_reply", **meta, ms=round((time.monotonic() - t0) * 1000))


@app.post("/api/v1/assistant/messages")
async def api_v1_assistant_messages(req: Request):
    """One assistant chat turn with the server's local LLM (stateless). The body has the Anthropic Messages shape:
    {expected_server_instance_id (required), request_id?, purpose?: chat|analysis, system?, messages[], tools?[{name, description, input_schema}],
     tool_choice?, max_output_tokens?} → data {role, content[text|tool_use], stop_reason, profile: local, model, tool_mode, usage, ms, request_id}.
    The server does not run tools — it only checks the call the model chose against that tool's input_schema and returns it as a tool_use block. Chat text is not stored.
    It does not fall back to an external API. Cancelling means the app drops this request's connection. Limits and state: assistant in GET /api/v1/capabilities."""
    from tasks import assistant_chat as AC
    cap = AC.LIMITS["request_bytes"]
    cl = req.headers.get("content-length")
    if not (cl and cl.isdigit()):                                # a body of unknown length is not accepted — its size would only be known after reading it all into memory (same rule as uploads)
        return _v1_err("length_required", _i18n.t("request.length_required"), 411)
    n = int(cl)
    if n <= cap:
        n = len(await req.body())
    if n > cap:
        return _v1_err("assistant_request_too_large", _i18n.t("assistant.request_too_large", bytes=str(n), max_bytes=str(cap)), 413,
                       details={"limit": "request_bytes", "max": cap, "actual": n})
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    cancel = threading.Event()
    work = asyncio.ensure_future(_v1_call(lambda: _assistant_reply(b, cancel)))
    # the body has been read in full, so the only message that can come next is a disconnect. req.is_disconnected() is not used — behind the http middleware it did not see disconnects (measured on Starlette 1.7.0)
    gone = asyncio.ensure_future(req.receive())
    try:
        await asyncio.wait({work, gone}, return_when=asyncio.FIRST_COMPLETED)
        if not work.done() and not gone.cancelled() and gone.exception() is None and gone.result().get("type") == "http.disconnect":
            cancel.set()                                        # the app dropped the request = cancel
        resp = await work
    except asyncio.CancelledError:
        cancel.set()
        raise
    finally:
        gone.cancel()
    if resp.status_code in (429, 503):
        after = (((json.loads(resp.body).get("error") or {}).get("details")) or {}).get("retry_after_s")
        if after:
            resp.headers["Retry-After"] = str(after)
    return resp


@app.post("/api/v1/inputs")
async def api_v1_inputs(req: Request):
    """Input registration: JSON {"path": absolute path on the server PC} · multipart file · {"from_input": video input_id, "pts_s"|"frame_index"} (capture at question time).
    Copied and pinned at registration (the same bytes even if the original changes later)."""
    ctype = req.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await req.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            return _v1_err("bad_request", _i18n.t("input.multipart_file_required"), 400)
        # do not read the whole file body here — the service moves it 8MB at a time and counts the size (video up to 512MB)
        return await _v1_call(lambda: ({"input": _tasks().register_upload_file(getattr(f, "filename", "") or "upload", f.file)}, 201))
    b = await _v1_body(req)
    if b and isinstance(b.get("from_session"), str):               # live session: a photo at question time or the last N seconds of video
        if b.get("clip_s") is not None:
            return await _v1_call(lambda: ({"input": _tasks().register_session_clip(b["from_session"], b["clip_s"])}, 201))
        return await _v1_call(lambda: ({"input": _tasks().register_session_capture(b["from_session"], b.get("seconds_ago"))}, 201))
    if b and isinstance(b.get("from_input"), str):                 # capture at question time: one moment of a video → photo input
        return await _v1_call(lambda: ({"input": _tasks().register_capture(b["from_input"], b.get("pts_s"), b.get("frame_index"))}, 201))
    if not b or not isinstance(b.get("path"), str):
        return _v1_err("bad_request", _i18n.t("input.register_body_required"), 400)
    return await _v1_call(lambda: ({"input": _tasks().register_path(b["path"])}, 201))


@app.get("/api/v1/models/search")
async def api_v1_model_search(concept: str = "", source: str | None = None, limit: int = 12):
    """Finds detection model candidates by target name (English) — format, license, whether usable now and why. Installs nothing."""
    return await _v1_call(lambda: _tasks().model_search(concept, source, limit))


@app.get("/api/v1/models/sources")
async def api_v1_model_sources():
    """Model search sources (Hugging Face · Roboflow Universe · Kaggle) and their readiness (those that need an account key)"""
    return await _v1_call(lambda: _tasks().model_sources())


@app.get("/api/v1/models/extra")
async def api_v1_models_extra():
    return await _v1_call(lambda: _tasks().extra_models())


@app.post("/api/v1/models/extra")
async def api_v1_models_extra_install(req: Request):
    """Downloads and registers one candidate: {card_id, concept, label_map?, score_min?, file?, labels?, expected_format?, consent: {download: true, <the notice's consent_key>?: bound acknowledgment}}. Only what the user chose.
    expected_format = the format of the search card the user saw ('onnx' | 'safetensors') — 409 format_changed if the current version's format differs (400 for any other value).
    An ONNX file on the server PC (exported by the user) uses {path, concept, label_map?, labels?, consent: {…}} — checked and registered without downloading.
    For models that need a license notice, the consent_required error's details.notice carries the notice text (text) · version (version) · target (target), and details.consent_key the name of the field to acknowledge —
    show it, get the acknowledgment, then resend with consent[that name] = {version, target, text_sha256: UTF-8 SHA-256 of details.notice.text} (if one install showed the notice twice, both as a list).
    The old form true is not accepted (capability list license_notice.ack.forms). The acknowledgment is bound to the notice's kind · version · target · shown text."""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().install_extra_model(b), 201))


@app.post("/api/v1/models/extra/remove")
async def api_v1_models_extra_remove(req: Request):
    b = await _v1_body(req) or {}
    return await _v1_call(lambda: _cmd_status(_tasks().remove_extra_model(b.get("card_id") or "", b)))


@app.get("/api/v1/setup")
async def api_v1_setup():
    """First setup: per feature bundle, what is ready and what must be downloaded (read-only — nothing is downloaded). What the first screen of a freshly installed PC looks at."""
    return await _v1_call(lambda: _tasks().setup_status(_interp_capabilities()))


@app.post("/api/v1/setup/prepare")
async def api_v1_setup_prepare(req: Request):
    """Downloads one built-in model: {item: open_detector|plate_detector|attribute_verifier, consent: {download: true}, command_id?, async?}. Only when the user chooses."""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().setup_prepare(b)))


@app.post("/api/v1/commands/{command_id}/cancel")
async def api_v1_command_cancel(command_id: str, req: Request):
    """Stops a running download: {expected_server_instance_id?} → 202 cancel_requested. GET /api/v1/commands/{id} reports the result as cancelled."""
    b = await _v1_body(req) or {}
    return await _v1_call(lambda: (_tasks().cancel_command(command_id, b), 202))


@app.get("/api/v1/commands/{command_id}")
async def api_v1_command(command_id: str):
    """Looks up the processing result by command ID: state started|succeeded|failed|interrupted, receipt (anonymous IDs, numbers), error.
    An app that missed the response checks here instead of resending the same request. interrupted means the server went down mid-run and the result is unknown — check the resource state directly."""
    return await _v1_call(lambda: _tasks().get_command(command_id))


@app.get("/api/v1/quick_answers/by-command/{command_id}")
async def api_v1_quick_by_command(command_id: str):
    """Finds a quick answer by command ID — an app that missed the response checks the result without resending (so it is not charged twice)."""
    return await _v1_call(lambda: _tasks().get_quick_answer_by_command(command_id))


# ── Real-person identification — off by default. Turning it on and registering references are done only by the user in the app (MCP has none of these tools). Safeguards: tasks/identity.py ──
def _identity_admin(req: Request, what=None):
    """Turning person identification on, its settings, reference registration, reference images, and 'a person confirmed it' verdicts are for this machine's user only: loopback + admin token (X-Efantas-Token, the same token as LLM key management).
    The MCP server does not send this token — an external LLM cannot turn it on, add references, or confirm while pretending to be a person. Returns: None (passed) or a v1 error response."""
    r = _admin_check(req)
    if r is None:
        return None
    code = {403: "loopback_only", 401: "admin_token_required"}.get(r.status_code, "admin_token_unavailable")
    return _v1_err(code, _i18n.t("admin.app_on_this_device_only", what=what or _i18n.Msg("admin.what.identity")), r.status_code,   # what: what was being attempted (a sentence — rendered in the same language)
                   details={"header": "X-Efantas-Token", "token_file": str(_admin_token_path())})


@app.get("/api/v1/identity")
async def api_v1_identity(req: Request, view: str | None = None):
    """Status: on/off, consent, retention period, models, reference persons. Labels and source notes are given only with the admin token (without it, or with view=public, anonymous IDs and numbers only)."""
    private = view != "public" and _identity_admin(req) is None
    return await _v1_call(lambda: {**_tasks().identity_status(private=private), "view": "private" if private else "public"})


@app.post("/api/v1/identity/settings")
async def api_v1_identity_settings(req: Request):
    """{enabled?, realtime_enabled?, collect_enabled?, collected_realtime_enabled?, person_phrases_enabled?, retention_days?, blur_target?,
    face_blur?: {app_others|app_target|app_general|out_identity|out_general: whether to blur},
    consent?: {identity|realtime|collect|collected_realtime|person_phrases|face_unblur|face_unblur_identity_out: true, terms_version, typed?}}.
    Face blur (tasks/face_blur.py): turning it off needs consent (none for app_target · face_unblur_identity_out + the confirmation phrase for out_identity · face_unblur for the rest); blurring again needs no consent.
    person_phrases_enabled (free-text conditions about people) is a switch independent of person identification — it can be turned on without turning on identification.
    Turning on requires consent to the terms version (internet collection and 'live identification with collected references' also require typing the confirmation phrase). Turning off deletes all references. The consent text to show is in GET /api/v1/identity/terms."""
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().identity_settings(b)))


@app.post("/api/v1/identity/models")
async def api_v1_identity_models(req: Request):
    """Downloads the face models (YuNet · SFace, about 39MB) from a pinned version and checks their hashes: {consent: {download: true}, only?: "detector"} —
    with only=detector, only the face detection model used for face blur (YuNet, MIT, about 0.2MB) is downloaded (face blur uses this model even with person identification off)."""
    b = await _v1_body(req) or {}
    return await _v1_call(lambda: _cmd_status(_tasks().identity_install_models(b)))


@app.get("/api/v1/identity/faces")
async def api_v1_identity_faces(req: Request, input_id: str = ""):
    """Face list of a photo (photo input) to use as a reference — if there are several people, the user picks one (face_index)."""
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    return await _v1_call(lambda: _tasks().identity_faces(input_id))


@app.post("/api/v1/identity/persons")
async def api_v1_identity_person_add(req: Request):
    """Registers a reference face: {input_id, source_note, label? (new person), person_id? (add to an existing person), face_index?}. Only the face crop and features are kept; the original is not copied."""
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().identity_add_reference(b)))


@app.post("/api/v1/identity/persons/{person_id}/remove")
async def api_v1_identity_person_remove(person_id: str, req: Request):
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    b = await _v1_body(req) or {}
    return await _v1_call(lambda: _cmd_status(_tasks().identity_remove_person(person_id, b)))


@app.get("/api/v1/identity/persons/{person_id}/references/{ref_id}.jpg")
async def api_v1_identity_reference(person_id: str, ref_id: str, req: Request):
    """A registered reference face crop (112×112) — for the user to check in the app. Not cached."""
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    try:
        p = await asyncio.to_thread(_tasks().identity_reference_file, person_id, ref_id)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/v1/identity/terms")
async def api_v1_identity_terms():
    """The consent text to show when turning on risky features (person identification · internet collection · live) and the terms version — the app sends consent only after showing this text as is."""
    return await _v1_call(lambda: _tasks().identity_terms())


# ── Internet person photo collection — off by default. Start, view, approve and discard are for this machine's user only (loopback + admin token). tasks/identity_collect.py ──
@app.get("/api/v1/identity/collect")
async def api_v1_identity_collect_info():
    """Collection status: whether it is on, search sources (readiness), sources left out and why, limits"""
    return await _v1_call(lambda: _tasks().identity_collect_info())


@app.post("/api/v1/identity/collections")
async def api_v1_identity_collection_start(req: Request):
    """Starts a collection (one person at a time): {query, providers?, urls?, person_id?} → 202 collection. The search query goes out to the chosen search services."""
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().identity_collection_start(b)))


@app.get("/api/v1/identity/collections")
async def api_v1_identity_collections(req: Request):
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    return await _v1_call(lambda: _tasks().identity_collections())


@app.get("/api/v1/identity/collections/{collection_id}")
async def api_v1_identity_collection(collection_id: str, req: Request):
    """Collection state and candidates (face boxes, number of mutually similar photos, sources). Candidates are not references yet."""
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    return await _v1_call(lambda: _tasks().identity_collection(collection_id))


@app.get("/api/v1/identity/collections/{collection_id}/candidates/{candidate_id}.jpg")
async def api_v1_identity_collection_thumb(collection_id: str, candidate_id: str, req: Request):
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    try:
        p = await asyncio.to_thread(_tasks().identity_collection_thumb, collection_id, candidate_id)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/v1/identity/collections/{collection_id}/confirm")
async def api_v1_identity_collection_confirm(collection_id: str, req: Request):
    """Only faces the user picked personally become references: {select: [{candidate_id, face_index?}], label? | person_id?}. The other candidates are deleted. There is no auto-approval or select-all."""
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().identity_collection_confirm(collection_id, b)))


@app.post("/api/v1/identity/collections/{collection_id}/discard")
async def api_v1_identity_collection_discard(collection_id: str, req: Request):
    denied = _identity_admin(req)
    if denied is not None:
        return denied
    b = await _v1_body(req) or {}
    return await _v1_call(lambda: _cmd_status(_tasks().identity_collection_discard(collection_id, b)))


@app.get("/api/v1/identity/audit")
async def api_v1_identity_audit(req: Request, limit: int | None = None):
    """Audit log (newest first) — cannot be turned off. Consent, settings changes, reference registration/deletion, collection, search start/end, retention-period deletion.
    Collection search queries (which may be people's names) and photo sources are given only with loopback + admin token. Otherwise a view without those fields (view: public)."""
    private = _identity_admin(req) is None
    return await _v1_call(lambda: _tasks().identity_audit(limit, private=private))


@app.post("/api/v1/quick_answers/quote")
async def api_v1_quick_quote(req: Request):
    """Quote for an external-LLM quick answer: {input_id, text} → whether available, provider, model, what is sent, expected tokens and cost, quote_id. Sends nothing."""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _tasks().quick_answer_quote(b.get("input_id") or "", b.get("text") or ""))


@app.post("/api/v1/quick_answers")
async def api_v1_quick_start(req: Request):
    """Starts an external-LLM quick answer (user's choice): {input_id, text, consent: {external_send: true}, expected_quote_id, command_id?, expected_server_instance_id?}"""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: ({"quick_answer": _tasks().start_quick_answer(b)}, 202))


@app.get("/api/v1/quick_answers/{quick_answer_id}")
async def api_v1_quick_get(quick_answer_id: str):
    return await _v1_call(lambda: {"quick_answer": _tasks().get_quick_answer(quick_answer_id)})


@app.get("/api/v1/inputs/{input_id}/quick_answers")
async def api_v1_quick_list(input_id: str):
    return await _v1_call(lambda: {"quick_answers": _tasks().list_quick_answers(input_id)})


@app.get("/api/v1/sessions/sources")
async def api_v1_session_sources():
    """What a session can capture: screen (monitor and window list, availability and reasons), camera devices, limits and retention"""
    return await _v1_call(lambda: _tasks().session_sources())


@app.post("/api/v1/sessions")
async def api_v1_session_start(req: Request):
    """Starts a camera/screen session: {kind: camera|screen, source: {...}, fps?, buffer_s?, consent: {capture: true}, expected_server_instance_id?}.
    Only when the user turns it on in the app — without consent, 400 consent_required."""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    return await _v1_call(lambda: _cmd_status(_tasks().start_session(b), 201))


@app.post("/api/v1/sessions/preview")
async def api_v1_session_preview(req: Request):
    """One screen preview, before starting a session, for choosing the area to capture: {source: {mode: full|window, …}, consent: {capture: true}, max_side?, select?}.
    Returns a JPEG (not stored), with coordinate info in the X-Efantas-Preview header (JSON) — screen_rect·preview_size·scale, plus region_rect when select is given.
    Only when the user requests it in the app (consent). Up to 6 times per minute — to keep watching, start a session."""
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    try:
        data, info = await asyncio.to_thread(_tasks().session_preview, b)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status, e.retryable, e.details)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Efantas-Preview": json.dumps(info)})


@app.get("/api/v1/sessions")
async def api_v1_sessions():
    return await _v1_call(lambda: _tasks().list_sessions())


@app.get("/api/v1/sessions/{session_id}")
async def api_v1_session(session_id: str):
    return await _v1_call(lambda: {"session": _tasks().get_session(session_id)})


@app.post("/api/v1/sessions/{session_id}/stop")
async def api_v1_session_stop(session_id: str, req: Request):
    b = await _v1_body(req) or {}
    return await _v1_call(lambda: _cmd_status(_tasks().stop_session(session_id, b)))


@app.post("/api/v1/sessions/{session_id}/frames")
async def api_v1_session_push(session_id: str, req: Request):
    """One frame captured by the app (body JPEG) — only for sessions started with source.from = 'app'. Header X-Efantas-Session-Token = the start response's ingest.token.
    → {accepted, seq, width, height} · frames arriving faster than the session fps get accepted: false (reason too_fast)"""
    from tasks import sessions as _sessions
    n = req.headers.get("content-length") or ""
    if n.isdigit() and int(n) > _sessions.APP_MAX_BYTES:
        return _v1_err("frame_too_large", _i18n.t("session.pushed_frame_too_large", bytes=str(n), max_bytes=str(_sessions.APP_MAX_BYTES)), 413)
    data = await req.body()
    token = req.headers.get("x-efantas-session-token")
    return await _v1_call(lambda: _tasks().push_session_frame(session_id, token, data))


@app.get("/api/v1/sessions/{session_id}/frame.jpg")
async def api_v1_session_frame(session_id: str, seconds_ago: float = 0.0):
    """Preview of a frame from the session buffer (not stored)"""
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    try:
        data = await asyncio.to_thread(_tasks().session_frame, session_id, seconds_ago)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status, e.retryable, e.details)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Efantas-Session": session_id})


@app.get("/api/v1/inputs/{input_id}")
async def api_v1_input(input_id: str):
    return await _v1_call(lambda: {"input": _tasks().get_input(input_id)})


@app.post("/api/v1/tasks")
async def api_v1_tasks(req: Request):
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    if "task_spec" not in b:
        if isinstance(b.get("text"), str):                       # 3-2: built-in LLM interpretation → 201 saved / 200 clarification / 422 interpretation failed
            return await _v1_call(lambda: _tasks().interpret(b["text"], b.get("input_id") or "", llm=b.get("llm"), selection=b.get("selection"),
                                                           example=b.get("example"), identity=b.get("identity"), reply=b.get("reply"),
                                                           clarification_id=b.get("clarification_id"), option_id=b.get("option_id")))
        return _v1_err("bad_request", _i18n.t("task.body_required"), 400)
    def run():
        out = _tasks().put_task(b["task_spec"])
        return out, (201 if out["created"] else 200)
    return await _v1_call(run)


@app.get("/api/v1/tasks/{task_id}")
async def api_v1_task(task_id: str):
    return await _v1_call(lambda: _tasks().get_task(task_id))


@app.post("/api/v1/plans")
async def api_v1_plans(req: Request):
    """{"task_id", "plan_id"?} → PlanSpec (+readiness). With plan_id, a new revision of the same plan. For an unsupported task, plan=null and readiness."""
    b = await _v1_body(req)
    if not b or not isinstance(b.get("task_id"), str):
        return _v1_err("bad_request", _i18n.t("plan.task_id_required"), 400)
    def run():
        out = _tasks().make_plan(b["task_id"], b.get("plan_id"), overrides=b.get("overrides"), expected_base_revision=b.get("expected_base_revision"),
                                 expected_server_instance_id=b.get("expected_server_instance_id"))
        return _tasks().shown_plan(out), (201 if out["plan"] else 200)          # server sentences written in the plan, in the request language (the stored plan and fingerprint stay original)
    return await _v1_call(run)


@app.get("/api/v1/plans/{plan_id}")
async def api_v1_plan(plan_id: str, revision: int | None = None):
    return await _v1_call(lambda: _tasks().shown_plan(_tasks().get_plan(plan_id, revision)))


@app.post("/api/v1/runs")
async def api_v1_runs(req: Request):
    """{"plan_id", "expected_plan_revision", "command_id", "expected_server_instance_id"?} → 202 new run / 200 resend of the same command"""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    def run():
        r, dup = _tasks().start_run(b.get("plan_id") or "", b.get("expected_plan_revision"), b.get("command_id") or "",
                                    b.get("expected_server_instance_id"))
        return {"run": _tasks().shown_run(r), "duplicate": dup}, (200 if dup else 202)
    return await _v1_call(run)


@app.get("/api/v1/runs")
async def api_v1_runs_list(state: str | None = None, limit: int = 50):
    def rows():                                              # labels: name tags for recognizing a run (request sentence, input) — included separately, outside the run object
        runs = _tasks().list_runs(state, limit)
        return {"runs": [_tasks().shown_run(r) for r in runs], "labels": _tasks().run_labels(runs)}   # server sentences such as failure reasons, in the request language
    return await _v1_call(rows)


@app.get("/api/v1/runs/{run_id}")
async def api_v1_run(run_id: str):
    return await _v1_call(lambda: {"run": _tasks().shown_run(_tasks().get_run(run_id))})


@app.get("/api/v1/runs/{run_id}/events")
async def api_v1_run_events(run_id: str, after: int = 0):
    def run():
        evs = _tasks().events(run_id, after)
        return {"events": evs, "last_seq": evs[-1]["seq"] if evs else after}
    return await _v1_call(run)


@app.get("/api/v1/runs/{run_id}/evidence")
async def api_v1_run_evidence(run_id: str, cursor: str | None = None, limit: int | None = None):
    """Evidence list. With limit (1~500) · cursor (the previous response's next_cursor), paged; without them, everything. total · next_cursor are always included."""
    return await _v1_call(lambda: _tasks().evidence_page(run_id, cursor, limit))


@app.get("/api/v1/runs/{run_id}/timeline")
async def api_v1_run_timeline(run_id: str):
    """Appearance intervals of a video run — per target (tracks linked by appearance): intervals, representative scene evidence, condition verdicts, whether counted in the aggregate (supplementary data outside the contract)"""
    return await _v1_call(lambda: _tasks().timeline(run_id))


@app.post("/api/v1/runs/{run_id}/cancel")
async def api_v1_run_cancel(run_id: str, req: Request):
    b = await _v1_body(req) or {}
    def run():
        r, dup = _tasks().cancel_run(run_id, b.get("command_id") or "", b.get("reason") or "user_requested",
                                     b.get("expected_server_instance_id"))
        return {"run": _tasks().shown_run(r), "duplicate": dup}, (200 if dup or r["state"] in ("succeeded", "failed", "cancelled", "interrupted") else 202)
    return await _v1_call(run)


@app.get("/api/v1/runs/{run_id}/improvements")
async def api_v1_run_improvements(run_id: str):
    """Ways to improve 'unknown' results (user's choice) — targets, expected cost, evidence. Runs nothing."""
    return await _v1_call(lambda: _tasks().improvement_options(run_id))


@app.post("/api/v1/runs/{run_id}/improvements")
async def api_v1_run_improve(run_id: str, req: Request):
    """Starts the improvement the user chose: {option_id: vlm_verify|user_review, command_id?, consent?: {external_send: true}, labels?: [...]}.
    vlm_verify requires consent to external sending. The original run result is not changed; a separate improvement record is created."""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_request", _i18n.t("request.body_not_object"), 400)
    return await _v1_call(lambda: ({"improvement": _tasks().start_improvement(run_id, b)}, 202))


@app.get("/api/v1/runs/{run_id}/confirmation")
async def api_v1_run_confirmation(run_id: str, limit: str | None = None):
    """Confirmation status of free-text conditions (words not in the attribute vocabulary) — targets to confirm (by similarity) · yes/no/not yet confirmed · the resulting current outcome · confirmation methods and the external model's quote.
    Runs nothing. For a run without such conditions, state: "none".
    ?limit=N: number of candidates to send to the external model (from the top, by similarity) — gives the quote and quote ID for that number (the ID matches only if it equals the POST's limit)."""
    n = None
    if limit is not None:                                             # for a non-integer, answer with a v1 error rather than FastAPI's 422
        if not re.fullmatch(r"\d{1,6}", limit.strip()):
            return _v1_err("bad_request", _i18n.t("confirm.limit_not_integer"), 400)
        n = int(limit)
    return await _v1_call(lambda: _tasks().confirmation(run_id, limit=n))


@app.post("/api/v1/runs/{run_id}/confirmation")
async def api_v1_run_confirm(run_id: str, req: Request):
    """Adds confirmations or starts them. The original run result is not changed; a separate confirmation ledger is kept — the result is recomputed with GET.
    {method: "user", verdicts: [{object_id, condition_id, verdict: "true"|"false"|null}]} — a person's confirmation. Requires **loopback + admin token (X-Efantas-Token)**
      (so an external tool's LLM cannot fabricate 'a person confirmed it'). null withdraws an answer.
    {method: "external_vlm", consent: {external_send: true}, expected_quote_id, limit?, command_id?} — confirm with an external vision model (the targets' image crops go out) → 202
    {method: "local_vlm", limit?, command_id?} — confirm with this PC's vision model (nothing goes out — no consent or quote) → 202.
      The image model is loaded onto this PC's GPU for a while. Whether it is usable: GET's methods[local_vlm].available · why_unavailable.
    {method: "cancel"} — stops the model confirmation in progress (answers already received are kept)."""
    b = await _v1_body(req)
    if b is None:
        return _v1_err("bad_json", _i18n.t("request.json_object_required"), 400)
    gate = False
    if b.get("method") == "user":
        denied = _identity_admin(req, _i18n.Msg("admin.what.confirmation"))
        if denied is not None:
            return denied
        gate = True
    return await _v1_call(lambda: _tasks().confirm(run_id, b, by_user_gate=gate))


_FACE_MODES = {None: None, "": None, "0": None, "false": None, "app": "app", "1": "strict", "true": "strict", "strict": "strict",
               "outbound": "outbound", "identity": "outbound"}                  # output mode (tasks/face_blur.py) — identity is the old name (outgoing images); original is not accepted


def _face_headers(info: dict) -> dict:
    """Face blur response headers: what was blurred (all · partial · none) · the chosen category · number blurred"""
    return {"X-Efantas-Face-Blur": str(info.get("face_blur")), "X-Efantas-Face-Blur-Rule": str(info.get("face_blur_rule")),
            **({"X-Efantas-Faces-Blurred": str(info["faces_blurred"])} if "faces_blurred" in info else {}),
            **({"X-Efantas-Heads-Blurred": str(info["heads_blurred"])} if "heads_blurred" in info else {}),
            **({"X-Efantas-Face-Safe-Scope": "detected-faces+person-heads; not a guarantee"} if info.get("face_blur") in ("all", "partial") else {})}


@app.get("/api/v1/runs/{run_id}/objects/{object_id}/crop.jpg")
async def api_v1_object_crop(run_id: str, object_id: str, face_safe: str | None = None):
    """A JPEG of one object of a run, cropped from the original input exactly at its box (no marks or margin) — preview of improvement targets · confirmation candidates.
    face_safe (output mode): omitted · app = per the app screen's face blur setting · outbound (old identity) = per the outgoing-image setting (for external tools) · 1 (strict) = a crop with all faces blurred.
    If blurring is needed, faces are found and blurred in the whole scene before cropping — without the face detection model, 409 face_safe_unavailable (the original is not served instead). Header: X-Efantas-Face-Blur (all · partial · none)."""
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    mode = _FACE_MODES.get(face_safe.lower() if isinstance(face_safe, str) else face_safe, "?")
    if mode == "?":
        return _v1_err("bad_request", _i18n.t("evidence.face_safe_invalid"), 400)
    try:
        data, info = await asyncio.to_thread(_tasks().object_crop, run_id, object_id, mode)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status, e.retryable, e.details)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Efantas-Run": run_id, "X-Efantas-Object": object_id,
                                                                    **_face_headers(info)})


@app.get("/api/v1/improvements/by-command/{command_id}")
async def api_v1_improvement_by_command(command_id: str):
    """Finds an improvement record by command ID — an app that missed the response checks the result without resending"""
    return await _v1_call(lambda: _tasks().get_improvement_by_command(command_id))


@app.get("/api/v1/improvements/{improvement_id}")
async def api_v1_improvement(improvement_id: str):
    return await _v1_call(lambda: {"improvement": _tasks().get_improvement(improvement_id)})


@app.get("/api/v1/evidence/{evidence_id}")
async def api_v1_evidence(evidence_id: str, face_safe: str | None = None):
    """One evidence image. face_safe (output mode — tasks/face_blur.py): omitted · app = per the app screen's face blur setting (default: for person identification runs, an image with non-target faces blurred;
    for other runs, an image with all faces blurred) · outbound (old name identity) = per the outgoing-image setting (for external tools — default: all faces blurred) ·
    1 (strict) = only a copy with all detected faces blurred. If a blurred copy is needed but missing and cannot be made, 409 face_safe_unavailable — the original is not served instead.
    The response headers report the blur (X-Efantas-Face-Blur: all · partial · none) · the chosen category · run · evidence · SHA-256 of the served file. Not cached, since the same URL serves a different image when the settings change."""
    ServiceError, unavailable = _service_error_class()
    if unavailable is not None:
        return unavailable
    mode = _FACE_MODES.get(face_safe.lower() if isinstance(face_safe, str) else face_safe, "?")
    if mode == "?":
        return _v1_err("bad_request", _i18n.t("evidence.face_safe_invalid"), 400)
    try:
        p, info = await asyncio.to_thread(_tasks().evidence_get, evidence_id, mode)
    except ServiceError as e:
        return _v1_err(e.code, e.text(), e.status, details=e.details)
    headers = {"Cache-Control": "no-store", "X-Efantas-Evidence-Id": info["evidence_id"], "X-Efantas-Run-Id": info["run_id"],
               "X-Efantas-Face-Safe": info["face_safe"], "X-Efantas-Face-Safe-Source": info["source"], "X-Efantas-Evidence-Sha256": info["sha256"],
               **_face_headers(info)}
    return FileResponse(p, media_type="image/jpeg", headers=headers)


def build_config(argv=None):
    """CLI → CFG/BACKEND (without uvicorn) — the sample-mode regression tests use it in the same process"""
    global CFG, BACKEND
    ap = argparse.ArgumentParser()
    ap.add_argument("--jetson", default=os.environ.get("EFANTAS_JETSON", "local"),
                    help="Execution device: local (this PC) or user@host (environment variable EFANTAS_JETSON)")
    ap.add_argument("--pc-ip", default=None)
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--host", default="auto",
                    help="Bind address. auto = 127.0.0.1 for local runtime/sample mode, 0.0.0.0 for remote devices (device callbacks — non-loopback clients can access callback routes only).")
    ap.add_argument("--source", default="0")
    ap.add_argument("--clip-engine", default=None, help="Pass --clip to the runner only when specified (default: device deploy_manifest.json)")
    ap.add_argument("--cooldown", type=float, default=15.0)
    ap.add_argument("--max-persons", type=int, default=5, help="Maximum people per frame for attribute judgment (runner --max-persons)")
    ap.add_argument("--local-only", action="store_true")
    ap.add_argument("--conf-a", type=float, default=None, help="Detection confidence (runner --conf-a, runner default 0.5)")
    ap.add_argument("--min-person-h", type=int, default=None, help="Minimum target height in px for attribute judgment (runner --min-person-h, default 80)")
    ap.add_argument("--max-fps", type=float, default=None, help="Low power: runner FPS limit (5 → power −46%%). Unlimited by default")
    ap.add_argument("--exclude-self-body", type=float, default=None, metavar="FRAC", help="First-person video: exclude large person boxes in the bottom FRAC (the wearer's body). Off by default")
    ap.add_argument("--idle-fps", type=float, default=None, help="Adaptive low power: limit FPS when no target is present, raise it for 10 seconds after detection. Off by default")
    ap.add_argument("--edge-sync-s", type=int, default=300, help="Edge sLLM log sync interval (seconds, while the runner is active) — also sync once 40 seconds after wake. 0=off")
    ap.add_argument("--aux-candidate", default=os.environ.get("EFANTAS_AUX_CANDIDATE"), metavar="candidate_clip.json",
                    help="Approved candidate file — attach auxiliary group riding to npz when deploying a combined query (or set EFANTAS_AUX_CANDIDATE)")
    ap.add_argument("--riding-aux", choices=["auto", "off"], default="auto", help="Runner auxiliary group mode (off = geometry-only rollback). Change at runtime with POST /api/search/aux")
    ap.add_argument("--monitor-s", type=int, default=300, help="Post-promotion monitoring interval (seconds). 0=off")
    ap.add_argument("--demote-auto", choices=["mechanical", "all", "none"], default="mechanical",
                    help="Automatic demotion scope — mechanical (recommended: FPS·tj·OOM only) | all | none. Configurable while the policy is not decided")
    ap.add_argument("--domain", default=None, help="Domain definition for query compilation (default: urban_street). Change at runtime with domain in POST /api/search")
    ap.add_argument("--device", default=os.environ.get("EFANTAS_DEVICE") or "jetson-orin-nano",
                    help="Deployment record for capability checks (registry/deployments/<name>.json). Default pc-local with --jetson local")
    ap.add_argument("--no-edge", action="store_true", help="Sample mode: skip Jetson control (ssh/scp/runner·sLLM·agent) and serve only the UI·API. Use with EFANTAS_HOME for UI development")
    CFG = ap.parse_args(argv)
    if orch.is_local(CFG.jetson) and not CFG.no_edge:
        _apply_local_mode()
    elif not CFG.no_edge and os.environ.get("EFANTAS_RUNTIME_DIR"):
        print(_i18n.t("server.build_config.remote_runtime_dir", host=str(CFG.jetson), runner_dir=str(orch.JETSON_DIR)))
    if CFG.no_edge:
        home = os.environ.get("EFANTAS_HOME")
        if not home or Path(home).expanduser().resolve() == (Path.home() / "efantas_events").resolve():
            raise SystemExit(_i18n.t("server.build_config.sample_home_required"))
        _sample_registry(home)
        _disable_edge()
    if not CFG.pc_ip:
        try:
            r = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            CFG.pc_ip = r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else "127.0.0.1"
        except (FileNotFoundError, OSError):
            CFG.pc_ip = "127.0.0.1"
    CFG.wake_url = f"http://{CFG.pc_ip}:{CFG.port}/event"
    CFG.monitor_url = f"http://{CFG.pc_ip}:{CFG.port}/monitor/frame"
    CFG.device_url = f"http://{CFG.pc_ip}:{CFG.port}/monitor/device"
    if CFG.host == "auto":                                      # local and sample have no reason to open to the LAN
        CFG.host = "127.0.0.1" if (CFG.no_edge or orch.is_local(CFG.jetson)) else "0.0.0.0"
    _device_ips_seed()
    _llm_config_setup()                                         # sample isolation · admin token
    _sllm_setup()                                               # sLLM runtime configuration
    BACKEND = ("sample", None, None, "no-edge") if CFG.no_edge else select_backend(CFG.local_only)   # the same 4-tuple shape as select_backend
    return CFG


def _adopt_device_manifest(reason: str) -> str:
    """If there is no deploy record on the PC side, fetches **the device's actual manifest** (deploy_manifest.json) and uses it as the record.
    Installed copies ship without the record (make_release.sh), so left alone, query compilation falls back to the default CLIP (B/32), mismatching the device matcher,
    and there is no capability judgment. If a record already exists, it is left alone. Returns: one line saying what was done."""
    dev = fd.DEVICE
    p = R.manifest_path(dev)
    if p.exists():
        return _i18n.t("server._adopt_device_manifest.exists")
    try:
        raw = orch.ssh(CFG.jetson, f"cat {orch.JETSON_DIR}/deploy_manifest.json 2>/dev/null", timeout=20).strip()
        man = json.loads(raw) if raw else None
    except Exception as e:                                     # noqa: BLE001
        return _i18n.t("server._adopt_device_manifest.read_failed", error_type=str(type(e).__name__))
    if not isinstance(man, dict) or not isinstance(man.get("layers"), dict) or not man["layers"]:
        return _i18n.t("server._adopt_device_manifest.none_on_device")
    man["device"] = dev
    man.setdefault("history", []).append({"adopted_from_device": True, "at": R.now_iso(), "reason": reason})
    with R.manifest_lock(dev):
        if not p.exists():
            R.save_manifest(man)
    oplog.log("llm_cv", "manifest_adopted", device=dev, layers=sorted(man["layers"]), reason=reason)
    return _i18n.t("server._adopt_device_manifest.adopted", layers=', '.join(sorted(man['layers'])))


def _apply_local_mode():
    """--jetson local: this PC is the analysis device itself (PC local runtime). ssh/scp become bash/cp, the device ID is pc-local,
    the runner directory is ~/.efantas/runtime, and the PC address the runner calls is 127.0.0.1. Values already given via environment variables are kept."""
    dev, rdir = fd.use_local_runtime()                           # device ID, engine key, runner directory (including fd.JETSON_DIR·LLM_DIR) — the same settings as tools that run without the server
    if CFG.device == "jetson-orin-nano" and dev != "jetson-orin-nano":
        CFG.device = dev
    if not CFG.pc_ip:
        CFG.pc_ip = "127.0.0.1"                                  # the runner and agent are on the same PC — no reason to look up the tailscale address
    rp = Path(rdir).expanduser()
    if not (rp / "search_inference.py").exists():
        print(_i18n.t("server._apply_local_mode.no_runner", path=str(rp)))
    print(_i18n.t("server._apply_local_mode.local_runtime", device=str(dev), runtime_dir=str(rdir)))


def _local_agent_start():
    """The device agent of the PC local runtime: on Jetson the watchdog (cron) starts it, but the PC has no watchdog, so the server starts it.
    If it is already running, it is left as is. Even on failure the server starts (the device state just shows as 'no observation')."""
    rp = Path(orch.JETSON_DIR).expanduser()
    if not (rp / "device_agent.py").exists():
        return
    if subprocess.run(["pgrep", "-f", orch.agent_pattern(CFG.jetson, CFG.device_url)], capture_output=True).returncode == 0:   # only the agent for its own URL
        return
    try:
        subprocess.Popen(["setsid", "nohup", sys.executable, "-u", "device_agent.py", "--url", CFG.device_url],
                         cwd=str(rp), stdout=open(orch.scope(CFG.jetson)["agent_log"], "ab"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True)
        print(_i18n.t("server._local_agent_start.started", url=str(CFG.device_url)))
    except OSError as e:
        print(_i18n.t("server._local_agent_start.failed", error=str(e)))


def main():
    build_config()
    # the processes this server starts (work processes, command-line tools, the search runner) write in its language whatever their own
    # environment or data root says — set before any of them starts (i18n._default_language reads EFANTAS_LANG first)
    _i18n.keep_language()                                        # first: written down for every process of this data root (before EFANTAS_LANG is set below)
    os.environ["EFANTAS_LANG"] = _i18n.DEFAULT
    print(_i18n.t("server.main.started", port=str(CFG.port), wake_url=str(CFG.wake_url), backend=str(BACKEND[0]), edge=str(CFG.jetson)))
    if orch.is_local(CFG.jetson) and not CFG.no_edge:
        _local_agent_start()
    import uvicorn
    print(_i18n.t("server.main.bind", host=str(CFG.host), port=str(CFG.port)) + (_i18n.t("server.main.bind_non_loopback") if CFG.host not in LOOPBACK_HOSTS else ""))
    # timeout_graceful_shutdown: while a client holds a never-ending response (/api/stream), uvicorn waits instead of moving on to the shutdown procedure (lifespan) —
    # and if systemd then kills it, the image runtime cannot be stopped. After 5 s the connections are cut and it moves on.
    uvicorn.run(app, host=CFG.host, port=CFG.port, **UVICORN_OPTS)


if __name__ == "__main__":
    main()
