"""
Orchestrator — the "LLM" box of the diagram. Closes the whole loop in one process.

  request (natural language) ─① compile_query─▶ spec+embedding ─② scp─▶ Jetson ─③ ssh remote run─▶ search_inference
        ▲                                                                                              │
        │ ⑥ feedback ("no, the person wearing a hat") → recompile · redeploy                  ④ Channel #2: HTTP POST (match event)
        │                                                                                              ▼
   user ◀─⑤ upper LLM (gpt-5.5 / local fallback) writes the final report for the user ◀── event receiver server (PC)

The event payload is domain-neutral ("query_match"), so this loop needs no changes when other instances such as vehicles attach.

Usage:
  python orchestrator.py "man in a fluorescent vest" --source workers_clip.mp4      # file source test
  python orchestrator.py "man with yellow hair and a red top" --source 0            # camera
  options: --jetson HOST  --pc-ip IP  --port 8765  --local-only  --cooldown 12
"""
import os
import argparse
import base64
import json
import re
import shlex
import queue
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "jetson_active"))
from config import CHAT_LLM_TIMEOUT  # noqa: E402
from safety_chat import KIND_LOCAL, LABEL_LOCAL, LOCAL_BACKEND, _is_reasoning_model, backend_kind, select_backend  # noqa: E402
import compile_query as cq  # noqa: E402
from make_query import build as build_embeddings  # noqa: E402
from tasks import i18n, langdata  # noqa: E402

# directory where the runner lives. Remote (Jetson) runs the commands via ssh; the PC local runtime (host = "local") runs the same commands via bash.
# path contract — do not mix the two variables:
#   EFANTAS_REMOTE_DIR  : runner directory on the **remote device** (resolved on the ssh target — '~' is the home of the device user). Default ~/projects/Efantas/jetson_alpha
#   EFANTAS_RUNTIME_DIR : local runtime of **this PC** (only with --jetson local). Default ~/.efantas/runtime — _apply_local_mode of the server changes it via set_runner_dir
# EFANTAS_RUNTIME_DIR used to be used for remote too — a PC-only path got into Jetson commands and input listing · device fact lookups failed.
REMOTE_DIR_DEFAULT = "~/projects/Efantas/jetson_alpha"
JETSON_DIR = os.environ.get("EFANTAS_REMOTE_DIR") or REMOTE_DIR_DEFAULT
RUNNER_DIR_SOURCE = "EFANTAS_REMOTE_DIR" if os.environ.get("EFANTAS_REMOTE_DIR") else "default"


def runner_dir_contract(host: str | None) -> dict:
    """The runner directory in use and where it came from — checked by the app · installer (/api/runtime, /api/health)."""
    local = is_local(host)
    warn = None
    if not local and os.environ.get("EFANTAS_RUNTIME_DIR"):
        warn = i18n.source_text(i18n.Msg("orchestrator.runner_dir_contract.remote_runtime_dir"))   # also kept in the run manifest — the source text, whatever the request language
    return {"dir": JETSON_DIR, "source": RUNNER_DIR_SOURCE, "where": "local" if local else "remote",
            "env": {"remote": "EFANTAS_REMOTE_DIR", "local": "EFANTAS_RUNTIME_DIR"}, "warning": warn}


def set_runner_dir(path: str, source: str) -> None:
    """Change the runner directory — including in modules that took it by value (JETSON_DIR·LLM_DIR of fetch_deploy, collect_pull)."""
    global JETSON_DIR, RUNNER_DIR_SOURCE
    JETSON_DIR, RUNNER_DIR_SOURCE = path, source
    for name in ("fetch_deploy", "collect_pull"):
        mod = sys.modules.get(name)
        if mod is not None:
            if hasattr(mod, "JETSON_DIR"):
                mod.JETSON_DIR = path
            if hasattr(mod, "LLM_DIR"):
                mod.LLM_DIR = f"{path}/llm"
LOCAL_HOSTS = ("local", "localhost", "pc-local")


def is_local(host: str | None) -> bool:
    """Is host this PC itself — then the same commands run via bash/cp instead of ssh/scp."""
    return (host or "").strip().lower() in LOCAL_HOSTS
PIDFILE = "/tmp/efantas_runner.pid"      # PID of the runner started this time — the auto-stop timer signals only this PID
TIMERFILE = "/tmp/efantas_stop_timer"    # marks that a scheduled auto-stop is pending (deleted when cleared)


def scope(host: str | None) -> dict:
    """Process patterns and PID · timer · log files of the runner · agent.
    A remote device has a single runtime, so it stays as is (global patterns, /tmp files). **The PC local runtime is scoped to its runtime folder** —
    with two local servers on the same PC (installed setup + efantas-ops), stopping · starting one killed the runner · agent of the other.
    Locally the runner is started by absolute path, and the patterns include that path (the bracket rule still applies — keeps the command line from matching itself)."""
    if is_local(host):
        d = str(Path(os.path.expanduser(JETSON_DIR)).resolve())
        return {"local": True, "dir": d, "pat": re.escape(d) + "/search_inferenc[e]\\.py", "exe": shlex.quote(f"{d}/search_inference.py"),
                "pid": f"{d}/.efantas_runner.pid", "timer": f"{d}/.efantas_stop_timer", "log": f"{d}/search.log",
                "agent_log": f"{d}/device_agent.log"}
    return {"local": False, "dir": JETSON_DIR, "pat": "search_inferenc[e]\\.py", "exe": "search_inference.py",
            "pid": PIDFILE, "timer": TIMERFILE, "log": "/tmp/search.log", "agent_log": "/tmp/device_agent.log"}


def runner_pattern(host: str | None) -> str:
    return scope(host)["pat"]


def runner_log(host: str | None) -> str:
    return scope(host)["log"]

# ── serializing run control ───────────────────────────
# **Anything that changes the run state of the device (stop · start · writing autostart) happens only inside this lock.**
# Why: the start function does three things, "stop everything → start → write the shared autostart", and if that is not atomic with the generation check of the caller,
# an old worker that woke up late stops the new runner started in between and launches its own.
# Why it is separate from the `_lock` of the server (public state): status lookups must not wait on ssh.
# Why an RLock: start calls stop_remote_search again inside the lock (stop_first).
RUN_LOCK = threading.RLock()


class StaleStart(RuntimeError):
    """After taking the run lock, it turned out to be an already superseded run — **nothing was done** (no stop · start · autostart at all).
    The caller can read this as 'my runner did not start' — there is nothing to clean up either."""


def new_run_id(tag: str | int | None = None) -> str:
    """A unique ID for one run. Embedded in the runner command line as `--run-id`, it records **whose runner it is**.

    The query file name (query_id) is not a run identifier — restarting the same request gives the same name,
    so the cleanup of an old worker would also stop the new runner. So a new one is made for each run."""
    return f"run{tag if tag is not None else int(time.time())}_{uuid.uuid4().hex[:8]}"
EVENT_DIR = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events"))
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]

TEXTS = langdata.load("ko" if i18n.DEFAULT == i18n.KO else "en", "orchestrator")["texts"]   # in the server's language: the Korean byte for byte, the English measured (tasks/lang/en/orchestrator.json)
# The report prompts ask for Korean reports and quote Korean words: they are Korean language data (tasks/lang/ko/orchestrator.json,
# kept verbatim — LLM-facing wording changes only when measured).
REPORT_PROMPT = TEXTS["report prompt"]


# ──────────────────── remote control (ssh/scp) ────────────────────
def local_env() -> dict:
    """Environment for shell commands of the PC local runtime: makes `python3` in the commands **the same Python environment as this server** (the venv with TensorRT·pycuda installed).
    Running as a service, that environment is already first in PATH, but a server started by hand (the --skip-service command the installer suggests) picked up the system Python,
    and the engine build failed with 'No module named tensorrt'."""
    env = dict(os.environ)
    bindir = str(Path(sys.executable).parent)
    parts = env.get("PATH", "").split(os.pathsep)
    if parts[0] != bindir:
        env["PATH"] = os.pathsep.join([bindir] + [x for x in parts if x and x != bindir])
    return env


def ssh(host: str, cmd: str, timeout: int = 60) -> str:
    # stdin=DEVNULL: keeps ssh from swallowing the parent stdin (user input pipe), which would make the feedback input() hit EOF
    if is_local(host):                                          # PC local runtime: the same shell command on this PC (bash expands ~)
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL, env=local_env())
        return (r.stdout + r.stderr).strip()
    r = subprocess.run(["ssh", *SSH_OPTS, host, cmd], capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    return (r.stdout + r.stderr).strip()


def scp(host: str, src: Path, dst: str):
    if is_local(host):
        import shutil
        d = Path(os.path.expanduser(dst))
        if dst.endswith("/") or d.is_dir():
            d = d / Path(src).name
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(d)); return
    subprocess.run(["scp", *SSH_OPTS, "-q", str(src), f"{host}:{dst}"], check=True, timeout=120,
                   stdin=subprocess.DEVNULL)


def pull_files(host: str, remote_paths: list, local_dir: Path, timeout: int = 120) -> list:
    """Fetch several device files into local_dir at once (calibration samples, etc.). Missing files are skipped. Returns: list of fetched local paths."""
    local_dir = Path(local_dir); local_dir.mkdir(parents=True, exist_ok=True)
    paths = [str(p) for p in remote_paths if p and re.fullmatch(r"[\w./~-]+", str(p))]     # goes into the command line — safe paths only
    if not paths:
        return []
    if is_local(host):
        import shutil
        out = []
        for p in paths:
            src = Path(os.path.expanduser(p))
            if src.is_file():
                shutil.copy2(str(src), str(local_dir / src.name)); out.append(local_dir / src.name)
        return out
    subprocess.run(["scp", *SSH_OPTS, "-q", *[f"{host}:{p}" for p in paths], str(local_dir) + "/"], check=False, timeout=timeout,
                   stdin=subprocess.DEVNULL, capture_output=True)
    return [local_dir / Path(p).name for p in paths if (local_dir / Path(p).name).is_file()]


SLLM_OWNER = "efantas"          # owner in the state file of start_llm_server.sh — the ops server changes it to efantas:<instance> (auto-shutdown authority)


def _sllm_up(host: str) -> bool:
    return "up" in ssh(host, "curl -sf -m 3 http://127.0.0.1:8080/health >/dev/null && echo up || echo down", timeout=20)


def ensure_sllm(host: str, wait_s: int = 150) -> bool:
    """Start the edge sLLM (for local report sentences) if it is not running. Launch and waiting are separated so ssh does not hang,
    and a failure is not fatal — the wake channel (Channel #2) works without the sLLM."""
    if _sllm_up(host):
        return True
    if is_local(host) and not (Path(os.path.expanduser(JETSON_DIR)) / "start_llm_server.sh").exists():
        print(i18n.t("orchestrator.ensure_sllm.no_local_sllm"))
        return False                                             # do not wait 150 seconds
    print(i18n.t("orchestrator.ensure_sllm.starting"))
    ssh(host, f"cd {JETSON_DIR} && (EFANTAS_SLLM_OWNER={shlex.quote(SLLM_OWNER)} setsid bash start_llm_server.sh > /tmp/llm_server.log 2>&1 < /dev/null &) ; echo launched",
        timeout=20)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(5)
        if _sllm_up(host):
            print(i18n.t("orchestrator.ensure_sllm.ready", seconds=f"{time.time()-t0:.0f}"))
            return True
    print(i18n.t("orchestrator.ensure_sllm.not_started"))
    return False


def start_remote_search(host: str, npz_name: str, source: str, wake_url: str, cooldown: float, clip_engine: str,
                        edge_save: str | None = None, monitor_url: str | None = None,
                        max_persons: int | None = None, camera_id: str | None = None, loop: bool = False,
                        stop_first: bool = True, conf_a: float | None = None, min_person_h: int | None = None,
                        max_fps: float | None = None, idle_fps: float | None = None, riding_aux: str | None = None,
                        collect: str | None = None, collect_segment: str | None = None, stop_after_s: int | None = None,
                        run_id: str | None = None, guard=None, source_kind: str | None = None, self_body: float | None = None):
    """Start one runner (one channel). With camera_id, events · monitor · log (/tmp/search_<id>.log) are kept separate.
    conf_a / min_person_h: detection confidence · minimum height (px) for attribute verdicts — small targets like riders needed 0.35/50.

    **Stop · start · autostart happen as one unit inside `RUN_LOCK`**. With `guard`, it is called
    **right after** taking the lock, and if it returns False, this exits with `StaleStart` having done nothing — if the caller checked outside the lock
    beforehand, there would be a window in which someone else starts in between. `run_id` marks the owner of this run and is embedded in the command line."""
    with RUN_LOCK:
        if guard is not None and not guard():
            raise StaleStart(i18n.source_text(i18n.Msg("orchestrator.start_remote_search.stale_start")))
        return _start_remote_search_locked(host, npz_name, source, wake_url, cooldown, clip_engine, edge_save, monitor_url,
                                           max_persons, camera_id, loop, stop_first, conf_a, min_person_h, max_fps, idle_fps,
                                           riding_aux, collect, collect_segment, stop_after_s, run_id or new_run_id(), source_kind, self_body)



_PLAIN_ARG = re.compile(r"[\w@%+=:,./~-]+")
_PLAIN_URL = re.compile(r"[\w@%+=:,./\[\]~-]+")      # brackets only inside a URL (an IPv6 host): in a file path they would glob


def _arg(v) -> str:
    """A value on the runner's start line: as it is when plain, quoted otherwise. The device watchdog restarts the runner from autostart.json's
    runner_args with plain word splitting and no quote removal, so a plain value must stay unquoted to reach it unchanged."""
    s = str(v)
    plain = _PLAIN_ARG.fullmatch(s) or ("://" in s and _PLAIN_URL.fullmatch(s))
    return s if plain and not s.startswith("~") and "=~" not in s else shlex.quote(s)   # a leading ~, or ~ after '=', would be expanded


def _say_language() -> str:
    """Before a runner starts, on the device: the language it speaks is the server's (lang/device-language, read by texts.t and texts.sh;
    its model still reads Korean, texts.p). Written at each start, so a device set up before the server's language changed follows it.
    Written to a file of its own beside it and moved into place, so a reader never sees half a word and a FIFO there is replaced, not
    waited on; where that cannot be done (lang/ not writable), a regular file is written in place. A copy without lang/ is left alone, and
    a failed write does not keep the runner from starting (it then speaks what it spoke)."""
    lang = i18n.DEFAULT if i18n.DEFAULT in ("ko", "en") else "ko"
    return ("( [ ! -d lang ] || { t=$(mktemp lang/.device-language.XXXXXX) && printf '%s\\n' " + lang + " > \"$t\" && chmod 644 \"$t\" && mv -fT \"$t\" lang/device-language"
            " || { rm -f \"$t\"; false; }; } || { [ -f lang/device-language ] && printf '%s\\n' " + lang + " > lang/device-language; }"
            " || true ) 2>/dev/null && ")


def _start_remote_search_locked(host, npz_name, source, wake_url, cooldown, clip_engine, edge_save, monitor_url,
                                max_persons, camera_id, loop, stop_first, conf_a, min_person_h, max_fps, idle_fps,
                                riding_aux, collect, collect_segment, stop_after_s, run_id, source_kind=None, self_body=None):
    """Call only while holding `RUN_LOCK` (for start_remote_search only)."""
    if stop_first:
        left = stop_remote_search(host)                        # autostart is rewritten below with the new arguments
        if left:
            # the caller keeps str(e) in status · run records, sometimes inside a request (asyncio.to_thread) — the source text
            raise RuntimeError(i18n.source_text(i18n.Msg("orchestrator._start_remote_search_locked.runner_not_stopped", pids=' '.join(left))))
    sc_ = scope(host)
    log = sc_["log"]                 # even with several channels there is one process → one log (a [cam] tag at the start of each line). For the local runtime, inside its folder
    PIDF, TIMERF = sc_["pid"], sc_["timer"]
    # (…&) subshell + nohup: prevents the background job from holding the ssh session with camera (v4l2) sources, which kept the call from returning
    cmd = (f"cd {JETSON_DIR} && {_say_language()}(setsid nohup python3 -u {sc_['exe']} --query {_arg(npz_name)} "
           f"{f'--clip {_arg(clip_engine)} ' if clip_engine else ''}--source {_arg(source)} --no-display --verbose "
           f"{f'--monitor-url {_arg(monitor_url)} ' if monitor_url else ''}"
           f"{f'--max-persons {int(max_persons)} ' if max_persons else ''}"
           f"{f'--camera-id {_arg(camera_id)} ' if camera_id else ''}{'--loop ' if loop else ''}"
           f"{f'--source-kind {_arg(source_kind)} ' if source_kind and source_kind != 'auto' else ''}"
           f"{f'--conf-a {float(conf_a)} ' if conf_a else ''}{f'--min-person-h {int(min_person_h)} ' if min_person_h else ''}"
           f"{f'--max-fps {float(max_fps)} ' if max_fps else ''}{f'--idle-fps {float(idle_fps)} ' if idle_fps else ''}"
           f"{f'--riding-aux {_arg(riding_aux)} ' if riding_aux else ''}"
           f"{f'--exclude-self-body {float(self_body)} ' if self_body else ''}"
           f"--run-id {_arg(run_id)} "
           f"{f'--latency-log bench/latency_{_arg(run_id)}.jsonl ' if os.environ.get('EFANTAS_LATENCY_LOG') == '1' else ''}"
           f"{f'--collect {_arg(collect)} ' if collect else ''}{f'--collect-segment {_arg(collect_segment)} ' if collect_segment else ''}"
           f"--report-cooldown {float(cooldown)} --wake-url {_arg(wake_url)}"
           + (f" --save {_arg(edge_save)}" if edge_save else "")
           + f" > {log} 2>&1 < /dev/null & echo $! > {PIDF}) ; sleep 1; echo started")
    if stop_after_s:
        # collection job: close the session with SIGINT after the set time (so the data is kept even if someone forgets to stop it).
        # pkill by name would also kill other runners started later → send only to the PID started this time.
        # a runner stopped by the timer **must not come back** — autostart is deleted too. Otherwise the cron watchdog
        # revives the runner every minute and keeps creating new collection sessions (this actually happened after a collection: one session per minute).
        cmd += (f' ; (setsid nohup bash -c \'P=$(cat {PIDF}); echo $P > {TIMERF}; sleep {int(stop_after_s)};'
                f' rm -f {JETSON_DIR}/autostart.json;'
                f' [ -d /proc/$P ] && grep -qa search_inference /proc/$P/cmdline && kill -INT $P; rm -f {TIMERF}\''
                f' > /dev/null 2>&1 < /dev/null &)')
    out = ssh(host, cmd)
    # record for automatic restart — the edge watchdog (ops/efantas_watchdog.sh) or the server supervisor of the PC local runtime restarts the runner with the same arguments after a reboot · abnormal exit
    m = re.search(r"search_inference\.py'? (.*?) > \S+ 2>&1", cmd, re.S)
    if m:
        write_autostart(host, m.group(1).strip(), monitor_url)
    return out


def restart_from_autostart(host: str) -> str:
    """Restart the runner with the arguments in autostart.json — does nothing if the runner is already running (server supervisor of the PC local runtime).
    On Jetson the watchdog (cron) does the same. Returns: started | running | no-autostart.
    **Checking and launching are split into separate commands** — if one shell command line contains both the runner file name and the pgrep pattern, pgrep counts that shell as the runner."""
    sc_ = scope(host)
    with RUN_LOCK:
        chk = ssh(host, f"cd {JETSON_DIR} && if [ ! -f autostart.json ]; then echo no-autostart; "
                        f"elif pgrep -f \"{sc_['pat']}\" >/dev/null; then echo running; "
                        f"elif [ -f .runner_exit.json ]; then echo clean-exit; else echo dead; fi", timeout=20).strip().splitlines()
        state = chk[-1] if chk else "unknown"
        if state != "dead":
            return state
        cmd = (f"cd {JETSON_DIR} && ARGS=$(python3 -c \"import json; print(json.load(open('autostart.json')).get('runner_args', ''))\" 2>/dev/null); "
               f"[ -n \"$ARGS\" ] || {{ echo no-autostart; exit 0; }}; "
               f"{_say_language()}eval \"(setsid nohup python3 -u {sc_['exe']} $ARGS > {sc_['log']} 2>&1 < /dev/null & echo \\$! > {sc_['pid']})\"; sleep 1; echo started")
        out = ssh(host, cmd, timeout=30).strip().splitlines()
        return out[-1] if out else "unknown"


def read_exit_marker(host: str) -> dict | None:
    """The normal-exit marker of the runner (.runner_exit.json: run_id·reason) — None if absent (abnormal exit or not finished yet)."""
    out = ssh(host, f"cat {JETSON_DIR}/.runner_exit.json 2>/dev/null", timeout=20).strip()
    try:
        return json.loads(out) if out else None
    except ValueError:
        return None


def clear_stop_timer(host: str) -> str:
    """Clear the scheduled auto-stop — so the old timer does not kill the new runner when a runner is stopped early and a new one started."""
    # brackets are required — without them the pattern is also in the command line of the remote shell running this command, and it kills itself (see stop_remote_search)
    sc_ = scope(host)
    return ssh(host, f"pkill -f 'ca[t] {sc_['pid']}' 2>/dev/null; rm -f {sc_['timer']}; echo cleared")


def write_autostart(host: str, runner_args: str, monitor_url: str | None):
    device_url = monitor_url.replace("/monitor/frame", "/monitor/device") if monitor_url else ""
    payload = json.dumps({"runner_args": runner_args, "device_url": device_url, "since": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False)
    try:
        ssh(host, f"cat > {JETSON_DIR}/autostart.json <<'EOF'\n{payload}\nEOF", timeout=20)
    except Exception as e:                      # non-fatal
        print(i18n.t("orchestrator.write_autostart.failed", error=str(e)))


def clear_autostart(host: str):
    try:
        ssh(host, f"rm -f {JETSON_DIR}/autostart.json", timeout=20)
    except Exception:
        pass


def classify_source(src: str, hint: str = "auto") -> str:
    """Input kind: camera | stream (live) | file. Same rule as the runner (search_inference.classify_source) — the server and the runner must give the same answer.
    For HTTP(S), a URL alone does not establish live: hint=live|file takes precedence, and auto treats only .mjpg/.mjpeg/.m3u8 or
    'live'/'stream' in the path · query as live. Other http is handled as a file (remote file playback)."""
    src = (src or "").strip(); hint = (hint or "auto").lower()
    if src.isdigit():
        return "camera"
    if src.startswith(("rtsp://", "rtp://")) or src.endswith(".sdp"):
        return "stream"
    if src.startswith(("http://", "https://")):
        if hint in ("live", "stream"):
            return "stream"
        if hint == "file":
            return "file"
        low = src.lower().split("#", 1)[0]
        path, _, query = low.partition("?")
        if path.endswith((".mjpg", ".mjpeg", ".m3u8")) or "live" in query or "/live" in path or "/stream" in path or "/screen/" in path:
            return "stream"
        return "file"
    return "file"


def parse_channels(source: str, source_kind: str = "auto") -> list[dict]:
    """'0' → [{id: cam1, source: '0'}], '0, testvids/cars.mp4' → two channels. IDs can be given, as in 'cam2=<file>'. loop applies to files only."""
    chans = []
    for i, tok in enumerate([t.strip() for t in str(source).split(",") if t.strip()], 1):
        cid, src = (tok.split("=", 1) if "=" in tok and not tok.startswith("/") else (f"cam{i}", tok))
        kind = classify_source(src.strip(), source_kind)
        chans.append({"id": cid.strip(), "source": src.strip(), "kind": kind, "loop": kind == "file"})
    return chans


def start_remote_channels(host: str, npz_name: str, channels: list[dict], wake_url: str, cooldown: float,
                          clip_engine: str | None, monitor_url: str | None, max_persons: int | None,
                          conf_a: float | None = None, min_person_h: int | None = None, max_fps: float | None = None,
                          idle_fps: float | None = None, riding_aux: str | None = None,
                          collect: str | None = None, collect_segment: str | None = None, stop_after_s: int | None = None,
                          run_id: str | None = None, guard=None, source_kind: str | None = None,
                          self_body: float | None = None) -> list[str]:
    """Several channels in **one runner process** (sharing the engine · CUDA context). One process per channel runs out of memory on the Nano 8GB
    from the 2nd one on (measured: ≈2.7 GB per process). The runner rewinds file sources."""
    src = ",".join(c["source"] for c in channels)
    ids = ",".join(c["id"] for c in channels)
    loop = any(c.get("loop") for c in channels)
    out = start_remote_search(host, npz_name, src, wake_url, cooldown, clip_engine, monitor_url=monitor_url,
                              max_persons=max_persons, camera_id=ids, loop=loop, stop_first=True,
                              conf_a=conf_a, min_person_h=min_person_h, max_fps=max_fps, idle_fps=idle_fps, riding_aux=riding_aux,
                              collect=collect, collect_segment=collect_segment, stop_after_s=stop_after_s,
                              run_id=run_id, guard=guard, source_kind=source_kind, self_body=self_body)
    return [f"{ids}:{out.strip()}"]


def ensure_agent(host: str, url: str) -> str:
    """Restart the device agent (device_agent.py: tegrastats → ops web).
    Stop and start are split into separate ssh calls — if one command contains both the pkill pattern and the literal 'device_agent.py',
    the remote shell kills itself."""
    stop_agent(host, url)
    return ssh(host, f"cd {JETSON_DIR} && (setsid nohup python3 -u device_agent.py --url {shlex.quote(url)} "
                     f"> {scope(host)['agent_log']} 2>&1 < /dev/null &) ; sleep 0.5; echo agent-started").strip()


def agent_pattern(host: str | None, url: str | None = None) -> str:
    """Agent pattern — the local runtime scopes it to its own server URL (so it does not kill the agent of another server on the same PC). Remote has one per device."""
    if is_local(host) and url:
        return "device_agen[t].py --url " + re.escape(url)
    return "device_agen[t].py"


def stop_agent(host: str, url: str | None = None) -> str:
    return ssh(host, f"pkill -f {shlex.quote(agent_pattern(host, url))} ; echo agent-stopped").strip()


def stop_sllm(host: str) -> str:
    """Stop the edge sLLM (by port — avoids pkill-pattern self-kill)"""
    return ssh(host, "fuser -k 8080/tcp >/dev/null 2>&1; sleep 1; echo sllm-stopped", timeout=20).strip()


def evict_cache(host: str) -> str:
    """Drop the page cache (without sudo; also done automatically at runner start) — prevents OOM during engine deserialization (NvMap error 12)"""
    return ssh(host, f"cd {JETSON_DIR} && python3 -c 'from rtdetr_detector import evict_page_cache as e; "
                     f"print(\"cache-evicted\", e(), \"files\")' 2>/dev/null | tail -1", timeout=60).strip()


def list_engines(host: str) -> dict:
    """List of engine files on the device + device manifest + free disk space (one ssh call). For the device control screen of the ops web."""
    out = ssh(host, f"cd {JETSON_DIR} && ls -lL --time-style=+%F_%H:%M *.engine llm/*.gguf 2>/dev/null; echo __MAN__; "
                    f"cat deploy_manifest.json 2>/dev/null; echo; echo __DISK__; df -Pm . | tail -1", timeout=30)
    eng_txt, _, rest = out.partition("__MAN__")
    man_txt, _, disk_txt = rest.partition("__DISK__")
    engines = []
    for line in eng_txt.splitlines():
        parts = line.split()
        if len(parts) >= 7 and (parts[-1].endswith(".engine") or parts[-1].endswith(".gguf")):
            # gguf files (edge sLLM, under llm/) go into the same list as engines, by file name only — because the restore check works by name
            engines.append({"name": os.path.basename(parts[-1]), "mb": round(int(parts[4]) / 1e6, 1), "date": parts[5].replace("_", " "),
                            **({"kind": "gguf"} if parts[-1].endswith(".gguf") else {})})
    try:
        manifest = json.loads(man_txt.strip()) if man_txt.strip() else None
    except json.JSONDecodeError:
        manifest = None
    disk = {}
    d = disk_txt.split()
    if len(d) >= 5:
        disk = {"avail_mb": int(d[3]), "used_pct": d[4]}
    return {"engines": engines, "manifest": manifest, "disk": disk, "at": time.strftime("%H:%M:%S")}


OFFLINE_REMOTE = "/tmp/efantas_offline"


def start_offline(host: str, npz_name: str, source: str, job_id: str, wake_url: str | None, max_persons: int | None,
                  conf_a: float | None = None, min_person_h: int | None = None) -> tuple[str, str]:
    """Start the offline analysis runner for recorded video (nohup). Returns: (remote result directory, log path). It cannot share the GPU with the live runner, so that is stopped first."""
    stop_remote_search(host)
    root = f"{scope(host)['dir']}/offline" if is_local(host) else OFFLINE_REMOTE   # for PC local, inside its runtime folder — so it does not collide with /tmp folders of other accounts
    out = f"{root}/{job_id}"
    log = f"{out}.log"
    cmd = (f"mkdir -p {root} && cd {JETSON_DIR} && {_say_language()}(setsid nohup python3 -u {scope(host)['exe']} --query {_arg(npz_name)} "
           f"--source {_arg(source)} --no-display --offline {out} "
           f"{f'--max-persons {int(max_persons)} ' if max_persons else ''}"
           f"{f'--conf-a {float(conf_a)} ' if conf_a else ''}{f'--min-person-h {int(min_person_h)} ' if min_person_h else ''}"
           f"{f'--wake-url {_arg(wake_url)} ' if wake_url else ''}"
           f"> {log} 2>&1 < /dev/null &) ; sleep 1; echo started")
    ssh(host, cmd, timeout=30)
    return out, log


def offline_progress(host: str, log: str) -> dict:
    """The last [offline] line of the progress log + whether the runner is alive"""
    out = ssh(host, f"grep '\\[offline\\]' {log} 2>/dev/null | tail -n 1; echo __ALIVE__$(pgrep -fc \"{runner_pattern(host)}\")", timeout=20)
    line, _, alive = out.rpartition("__ALIVE__")
    return {"line": line.strip().splitlines()[-1] if line.strip() else "", "alive": alive.strip() not in ("", "0")}


def fetch_offline(host: str, remote_dir: str, local_dir: Path) -> dict | None:
    """Fetch the result directory (summary.json, matches.jsonl, thumbnails) → summary dict"""
    local_dir.mkdir(parents=True, exist_ok=True)
    if is_local(host):
        import shutil
        shutil.copytree(os.path.expanduser(remote_dir), str(local_dir), dirs_exist_ok=True)
    else:
        subprocess.run(["scp", *SSH_OPTS, "-q", "-r", f"{host}:{remote_dir}/.", str(local_dir)], check=True, timeout=300,
                       stdin=subprocess.DEVNULL)
    sp = local_dir / "summary.json"
    return json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else None


OFFLINE_SUMMARY_PROMPT = TEXTS["offline summary prompt"]


def compose_offline_summary(backend, request: str, summary: dict) -> str:
    rows = [{k: m.get(k) for k in ("video_time", "camera", "position", "score", "score_kind", "attributes", "relation")} for m in summary.get("matches", [])]
    user = (f"[Request] {request}\n[Query] {summary.get('description')}\n[Video] " + json.dumps(summary.get("channels"), ensure_ascii=False)
            + f"\n[Matches: {summary.get('n_matches')}]\n" + json.dumps(rows[:40], ensure_ascii=False))
    return _chat(backend, [{"role": "system", "content": OFFLINE_SUMMARY_PROMPT}, {"role": "user", "content": user}], purpose="report")


def stop_remote_search(host: str, keep_autostart: bool = False, match: str | None = None) -> list[str]:
    """Stop the runner and **return the runner PIDs that remain** (empty list = confirmed stop). If the device's answer said nothing about its runners
    (it could not be reached), the list is marked `.unconfirmed` and holds one 'could not confirm' sentence instead of PIDs (Remaining).
    With `match` (e.g. the query npz name), **only runners started with that query** are stopped — so an old worker that started late cleans up only its own runner and leaves the new run alone.

    SIGINT → the runner cleans up and exits (closing the collection session · summary). Waits up to 20 seconds, then forces it if anything remains.
    The scheduled auto-stop timer is cleared too — otherwise it would stop the newly started runner when it expires.

    **Every pkill/pgrep pattern gets brackets.** The command line of the remote shell contains these pattern strings verbatim,
    so without brackets the command kills itself — and then none of the following SIGINT · wait · forced kill runs at all.
    In a real-device check the first pkill (`cat <pidfile>`) was missing its brackets and this actually happened:
    `stop_remote_search` returned after 0.6 seconds pretending success, while the runner kept running and only the auto-stop timer died."""
    with RUN_LOCK:                                   # stops are queued on the same path as starts
        return _stop_remote_search_locked(host, keep_autostart, match)


REMAINING_MARK = "EFANTAS_REMAINING:"     # machine marker the remote stop prints before the PIDs still alive — an ASCII token the parser below reads, not a sentence


class Remaining(list):
    """What a stop returns: the PIDs of the runners still alive. unconfirmed — the device's answer had no REMAINING_MARK (it could not be reached), so
    nothing is known about its runners; the list then holds the one 'could not confirm' sentence that run notes and status texts keep, not PIDs."""
    unconfirmed = False


def _stop_remote_search_locked(host: str, keep_autostart: bool, match: str | None) -> list[str]:
    sc_ = scope(host)
    pat = sc_["pat"] + (f".*{re.escape(match)}" if match else "")      # match also goes verbatim into the command line, so the bracket rule is kept by the preceding token
    timer = f"pkill -f 'ca[t] {sc_['pid']}' 2>/dev/null; rm -f {sc_['timer']} {sc_['pid']}; " if not match else ""
    # autostart.json is deleted **before killing**: deleting it with a second ssh after the runner died would let the per-minute tick of the watchdog in between
    # see "autostart present · no runner" and revive it (observed: restart right after the stop → failed soon because the decoder was not released, and the log was overwritten)
    auto = f"rm -f {JETSON_DIR}/autostart.json; " if (not keep_autostart and not match) else ""
    out = ssh(host, auto + timer
                    + f'pkill -INT -f "{pat}" 2>/dev/null; for i in $(seq 1 20); do pgrep -f "{pat}" >/dev/null || break; sleep 1; done; '
                    + f'pkill -KILL -f "{pat}" 2>/dev/null; for i in 1 2 3 4 5; do pgrep -f "{pat}" >/dev/null || break; sleep 1; done; '
                    + f'echo "{REMAINING_MARK}$(pgrep -f \"{pat}\" | tr \"\\n\" \" \")"')   # up to 5 seconds after KILL — so a process that is exiting (D state) is not wrongly reported as 'remaining'
    m = re.search(re.escape(REMAINING_MARK) + r"(.*)$", out, re.M)
    left = Remaining(m.group(1).split() if m else [i18n.source_text(i18n.Msg("orchestrator._stop_remote_search_locked.unknown"))])   # kept in run notes · status texts — the source text
    left.unconfirmed = m is None
    return left                                  # autostart was deleted at the start of the command above (a query-scoped stop does not touch autostart)


# ──────────────────── event receiver server (Channel #2) ────────────────────
class _Handler(BaseHTTPRequestHandler):
    events: "queue.Queue" = None

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        try:
            ev = json.loads(self.rfile.read(n))
            _Handler.events.put(ev)
            self.send_response(200)
        except json.JSONDecodeError:
            self.send_response(400)
        self.end_headers()

    def log_message(self, *a):   # suppress the default access log
        pass


def start_event_server(port: int) -> "queue.Queue":
    q = queue.Queue()
    _Handler.events = q
    srv = HTTPServer(("0.0.0.0", port), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return q


# ──────────────────── upper LLM report ────────────────────
# generation options **actually applied** to report · chat calls — the run manifest records these values
GEN_OPTS = {"temperature": 0.3, "max_tokens": 400, "reasoning_max_completion_tokens": 1500}


def _chat(backend, messages: list, purpose: str = "server_chat") -> str:
    """One LLM call (chat · report · synthesis). Goes through the per-purpose model assignment (llm_router) and records the result in llm_status."""
    import llm_router
    import llm_status
    rb = llm_router.route(backend, purpose)                    # so the status record keeps the model actually called
    try:
        out = _chat_raw(backend, messages, purpose)
    except Exception as e:                                     # noqa: BLE001
        llm_status.record(purpose, rb, False, e, text=_err_text(e))
        raise
    llm_status.record(purpose, rb, True)
    return out


def _err_text(e: BaseException) -> str:
    resp = getattr(e, "response", None)
    try:
        import llm_router
        body = llm_router.error_message(resp) if resp is not None else None    # Gemini uses the shape [{"error": ...}]
        body = None if body and body in str(e) else body
    except Exception:                                          # noqa: BLE001
        body = None
    return f"{e}" + (f" — {body}" if body else "")


def _chat_raw(backend, messages: list, purpose: str = "server_chat") -> str:
    import llm_router
    model = llm_router.route(backend, purpose)[3]
    body = {"messages": messages}
    if _is_reasoning_model(model):
        body["max_completion_tokens"] = GEN_OPTS["reasoning_max_completion_tokens"]
    else:
        body["max_tokens"] = GEN_OPTS["max_tokens"]
        body["temperature"] = GEN_OPTS["temperature"]
    r, _ = llm_router.post_chat(backend, body, purpose, CHAT_LLM_TIMEOUT)
    return (r.json()["choices"][0]["message"]["content"] or "").strip()


def _chat_stream(backend, messages: list, purpose: str = "server_chat"):
    """Streaming version of _chat — yields OpenAI-compatible SSE (delta) as text pieces. llama-server uses the same format."""
    import llm_router
    import llm_status
    rb = llm_router.route(backend, purpose)
    body = {"messages": messages}
    if _is_reasoning_model(rb[3]):
        body["max_completion_tokens"] = GEN_OPTS["reasoning_max_completion_tokens"]
    else:
        body["max_tokens"] = GEN_OPTS["max_tokens"]
        body["temperature"] = GEN_OPTS["temperature"]
    try:
        r, rb = llm_router.post_chat(backend, body, purpose, CHAT_LLM_TIMEOUT, stream=True)
    except Exception as e:                                     # noqa: BLE001
        llm_status.record(purpose, rb, False, e, text=_err_text(e))
        raise
    llm_status.record(purpose, rb, True)
    with r:
        for raw in r.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            data = raw[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
                if obj.get("usage") and not obj.get("choices"):        # the last piece from stream_options.include_usage
                    llm_router.record_usage(purpose, rb[3], obj["usage"])
                    continue
                delta = obj["choices"][0].get("delta") or {}
            except (json.JSONDecodeError, KeyError, IndexError, AttributeError):
                continue
            piece = delta.get("content")
            if piece:
                yield piece


def compose_report(backend, request: str, spec: dict, event: dict) -> str:
    return compose_report_result(backend, request, spec, event)[0]


def compose_report_result(backend, request: str, spec: dict, event: dict) -> tuple[str, bool]:
    """The report text and whether making it failed (the text then carries the raw event instead) — graders read the flag, not the text."""
    ev = {k: v for k, v in event.items() if k != "thumbnail_jpeg_b64"}
    user = json.dumps({"request": request,
                       "query": {"targets": {g["name"]: g["target"] for g in spec["groups"]},
                                 "reference_only": spec.get("reference_only", [])},
                       "event": ev}, ensure_ascii=False)
    try:
        return _chat(backend, [{"role": "system", "content": REPORT_PROMPT},
                               {"role": "user", "content": user}], purpose="report"), False
    except requests.RequestException as e:
        if backend_kind(backend) != KIND_LOCAL:
            print(i18n.t("orchestrator.compose_report_result.fallback", etype=str(type(e).__name__)))
            return compose_report_result(LOCAL_BACKEND, request, spec, event)
        # the report is kept in event records — the source text, whatever the request language
        return i18n.source_text(i18n.Msg("orchestrator.compose_report_result.failed", etype=str(type(e).__name__), event=str(json.dumps(ev, ensure_ascii=False)))), True


def save_evidence(event: dict) -> Path | None:
    b64 = event.get("thumbnail_jpeg_b64")
    if not b64:
        return None
    EVENT_DIR.mkdir(parents=True, exist_ok=True)
    p = EVENT_DIR / f"{event.get('query_id','q')}_{event.get('timestamp','').replace(':','').replace(' ','_')}.jpg"
    p.write_bytes(base64.b64decode(b64))
    return p


# ──────────────────── main loop ────────────────────
class Orchestrator:
    def __init__(self, a):
        self.a = a
        self.backend = select_backend(a.local_only)
        self.wake_url = f"http://{a.pc_ip}:{a.port}/event"
        self.events = start_event_server(a.port)
        self.request = a.request
        self.spec = None
        print(i18n.t("orchestrator.Orchestrator.banner_llm", llm=str(self.backend[0])) + (f"({self.backend[3]})" if self.backend[3] else "")
              + i18n.t("orchestrator.Orchestrator.banner_edge", edge=str(a.jetson), wake=str(self.wake_url)))

    def deploy(self, request: str):
        """① compile → ② deploy → ③ remote run"""
        print(i18n.t("orchestrator.Orchestrator.compiling", request=str(request)))
        self.spec = cq.compile_request(request, local_only=self.a.local_only, verbose=False)
        print(cq.summarize(self.spec))
        qdir = HERE / "queries"; qdir.mkdir(exist_ok=True)
        npz = qdir / f"query_{self.spec['query_id']}.npz"
        np.savez(npz, **build_embeddings(self.spec))
        (qdir / f"query_{self.spec['query_id']}.json").write_text(
            json.dumps(self.spec, ensure_ascii=False, indent=2), encoding="utf-8")
        scp(self.a.jetson, npz, f"{JETSON_DIR}/")
        ensure_sllm(self.a.jetson)
        edge_save = None
        if self.a.edge_save:   # a different file for each redeploy (query_id inserted)
            stem, ext = self.a.edge_save.rsplit(".", 1) if "." in self.a.edge_save else (self.a.edge_save, "mp4")
            edge_save = f"{stem}_{self.spec['query_id']}.{ext}"
        out = start_remote_search(self.a.jetson, npz.name, self.a.source, self.wake_url,
                                  self.a.cooldown, self.a.clip_engine, edge_save)
        print(i18n.t("orchestrator.Orchestrator.search_started", out=str(out)))

    def handle_event(self, ev: dict):
        ts, pos = ev.get("timestamp"), ev.get("position")
        attrs = " ".join(f"{k}={v['label']}({v['prob']:.2f}){'✓' if v.get('hit') else '✗'}"
                         for k, v in ev.get("attributes", {}).items())
        print(i18n.t("orchestrator.Orchestrator.match_event", ts=str(ts), device=str(ev.get('device')), camera=str(ev.get('camera')), position=str(pos),
                     score=str(ev.get('score')), attrs=str(attrs)))
        p = save_evidence(ev)
        if p:
            print(i18n.t("orchestrator.Orchestrator.evidence_saved", path=str(p)))
        t0 = time.time()
        report = compose_report(self.backend, self.request, self.spec, ev)
        print(i18n.t("orchestrator.Orchestrator.final_report", llm=str(self.backend[0]), seconds=f"{time.time()-t0:.1f}"))
        for line in report.splitlines():
            print(f"\033[1;36m│\033[0m {line}")
        print("\033[1;36m└" + "─" * 50 + "\033[0m")

    def feedback(self) -> bool:
        """⑥ user feedback. Returns: whether to continue"""
        try:
            ans = input(i18n.t("orchestrator.Orchestrator.feedback_prompt")).strip()
        except EOFError:
            return False
        if ans.lower() in ("q", "quit", "exit"):
            return False
        if ans:
            stop_remote_search(self.a.jetson)          # stop first so no wake from the old query arrives during recompilation
            while not self.events.empty():             # discard old events that already arrived
                self.events.get_nowait()
            self.request = f"{self.request}{TEXTS['change request marker']}{ans})"
            self.deploy(self.request)
        return True

    def run(self):
        try:
            self.deploy(self.request)
            while True:
                try:
                    ev = self.events.get(timeout=1.0)
                except queue.Empty:
                    continue
                if ev.get("query_id") != self.spec.get("query_id"):
                    print(i18n.t("orchestrator.Orchestrator.old_query_ignored", query_id=str(ev.get('query_id'))))
                    continue
                self.handle_event(ev)
                if not self.feedback():
                    break
        except KeyboardInterrupt:
            print(i18n.t("orchestrator.Orchestrator.quit_requested"))
        finally:
            stop_remote_search(self.a.jetson)
            print(i18n.t("orchestrator.Orchestrator.stopped"))


def _self_test() -> None:
    """Check that remote commands **do not kill themselves**. Runs without a device.

    `pkill -f <pattern>` matches the pattern against the whole command line. The command line of the remote shell running that command
    contains the pattern string verbatim, so if the pattern matches itself the shell dies on the first line
    and none of the following statements run — yet ssh returns as if it succeeded.
    In a real-device check, `stop_remote_search` never once stopped the runner for this reason.
    Hence the brackets (`ca[t]`, `search_inferenc[e]`). This check only verifies that the rule is followed."""
    global ssh
    seen: list[str] = []
    real_ssh = ssh
    ssh = lambda host, cmd, timeout=60: (seen.append(cmd), REMAINING_MARK)[1]          # noqa: E731
    try:
        stop_remote_search("h", keep_autostart=True)
        start_remote_search("h", "q.npz", "0", "http://x/event", 1.0, None, stop_first=False, stop_after_s=30)
        write_autostart("h", "--query q.npz", None); clear_autostart("h")
        stop_agent("h"); stop_sllm("h"); evict_cache("h"); clear_stop_timer("h")
    finally:
        ssh = real_ssh
    pat_re = re.compile(r"""(?:pkill|pgrep)\b[^|;&]*?-f\s+(['"])(.+?)\1""")
    checked = 0
    for cmd in seen:
        for m in pat_re.finditer(cmd):
            pat = m.group(2).replace('\\"', '"')          # restore quotes escaped inside the shell
            checked += 1
            assert re.search(pat, cmd) is None, (
                f"the pattern {pat!r} matches its own command line — the remote shell kills itself. Add brackets.\n  command: {cmd[:200]}")
    assert checked >= 4, f"too few patterns checked ({checked}) — were the commands not collected?"
    timer = next((c for c in seen if TIMERFILE in c and "sleep 30" in c), None)
    assert timer and f"rm -f {JETSON_DIR}/autostart.json" in timer.split("sleep 30", 1)[1], \
        "the auto-stop timer does not delete autostart — the watchdog revives the runner"
    # whether it really trips when the brackets are removed (so the check is not meaningless)
    bad = f"pkill -f 'cat {PIDFILE}' ; true"
    assert re.search(f"cat {re.escape(PIDFILE)}", bad) is not None, "reverse check failed — this check cannot catch the defect"

    # ── run ownership · serialization ────────────────────────────────
    seen2: list[str] = []
    real_ssh2 = ssh
    ssh = lambda host, cmd, timeout=60: (seen2.append(cmd), REMAINING_MARK)[1]          # noqa: E731
    try:
        # ① run_id goes into both the runner command line and the autostart arguments (a watchdog restart has the same owner)
        start_remote_search("h", "q.npz", "0", "http://x/event", 1.0, None, stop_first=False,
                            monitor_url="http://x/monitor/frame", run_id="runAAA_1111")
        launch = next(c for c in seen2 if "search_inference.py" in c and "/tmp/search.log" in c)
        assert "--run-id runAAA_1111" in launch, "the runner command line has no run-id — it cannot say whose runner it is"
        assert launch.startswith(f"cd {JETSON_DIR} && {_say_language()}(setsid nohup "), \
            "the runner starts without telling the device its language (lang/device-language)"
        auto = next((c for c in seen2 if "autostart.json" in c and "cat >" in c), None)
        assert auto and "--run-id runAAA_1111" in auto, "the autostart arguments have no run-id — the owner of a restarted runner is lost"
        mine = list(seen2)                              # … and so do a restart from autostart and an offline start
        seen2.clear()
        ssh = lambda host, cmd, timeout=60: (seen2.append(cmd), "dead" if "pgrep" in cmd else REMAINING_MARK)[1]          # noqa: E731
        restart_from_autostart("h")
        start_offline("h", "q.npz", "v.mp4", "job1", None, None)
        assert any(f'{_say_language()}eval "(setsid nohup ' in c for c in seen2), "a restart from autostart does not tell the device its language"
        assert any(f"&& {_say_language()}(setsid nohup " in c and "--offline" in c for c in seen2), "an offline start does not tell the device its language"
        ssh = lambda host, cmd, timeout=60: (seen2.append(cmd), REMAINING_MARK)[1]          # noqa: E731
        seen2[:] = mine
        # ② even with the same query name, different runs do not stop each other's runners (the same-query_id restart case)
        args_mine = re.search(r"python3 -u (search_inference\.py .*?) > /tmp/search\.log", launch, re.S).group(1)
        args_other = args_mine.replace("runAAA_1111", "runBBB_2222")
        seen2.clear()
        stop_remote_search("h", keep_autostart=True, match="runAAA_1111")
        pat = re.search(r'pkill -INT -f "([^"]+)"', seen2[0]).group(1)
        assert re.search(pat, args_mine) and not re.search(pat, args_other), \
            f"a run-scoped stop also stops other runners (pattern {pat})"
        # ③ if guard is False, **no remote command goes out at all** (no stop · start · autostart)
        seen2.clear()
        try:
            start_remote_search("h", "q.npz", "0", "http://x/event", 1.0, None, guard=lambda: False)
            raise AssertionError("started although the run was queued")
        except StaleStart:
            pass
        assert seen2 == [], f"a queued run sent remote commands: {seen2}"
        # ④ the lock is reentrant — start calls stop_first inside the lock
        with RUN_LOCK:
            assert RUN_LOCK.acquire(blocking=False), "RUN_LOCK is not reentrant — stop_first deadlocks"
            RUN_LOCK.release()
        assert new_run_id(3) != new_run_id(3), "run_id does not change between runs"
    finally:
        ssh = real_ssh2
    # ── the device language written before a start: the server's; a copy without lang/ is left alone; a failed write still starts ──
    import signal
    import stat
    import tempfile
    said = i18n.DEFAULT
    try:
        for server, word in (("en", "en"), ("ko", "ko"), ("fr", "ko")):
            i18n.DEFAULT = server
            other = b"ko\n" if word == "en" else b"en\n"
            with tempfile.TemporaryDirectory() as d:
                at = lambda case: Path(d) / case / "lang"                                         # noqa: E731
                ro = os.geteuid() != 0                                                            # root writes in a read-only folder all the same
                written = ("with", "fifo") + (("shut_file",) if ro else ())                       # moved into place, or written in place where lang/ is shut
                unwritable = ("dir",) + (("shut", "shut_fifo") if ro else ())                     # cannot be written: still starts, leaves nothing
                for case in written + unwritable:
                    at(case).mkdir(parents=True)
                (Path(d) / "without").mkdir()
                for case in ("fifo", "shut_fifo"):
                    if case in written + unwritable:
                        os.mkfifo(at(case) / "device-language")
                (at("dir") / "device-language").mkdir()
                if ro:
                    (at("shut_file") / "device-language").write_bytes(other)
                shut = [case for case in written + unwritable if case.startswith("shut")]
                for case in shut:
                    at(case).chmod(0o500)
                try:
                    def run(where):                                   # in a session of its own: a write that waits on a FIFO is stopped with all it started
                        p = subprocess.Popen(["bash", "-c", f"cd {shlex.quote(where)} && {_say_language()}echo started"],
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
                        try:
                            out, err = p.communicate(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(p.pid, signal.SIGKILL); p.communicate()
                            raise AssertionError(f"{where}: the start waited on the device language and was stopped after 10 s")
                        return subprocess.CompletedProcess(p.args, p.returncode, out, err)
                    tmp_left = lambda case: [f.name for f in at(case).iterdir() if f.name.startswith(".device-language")]   # noqa: E731
                    for case in written:
                        r = run(f"{d}/{case}")
                        assert r.stdout == "started\n" and (at(case) / "device-language").read_bytes() == f"{word}\n".encode() and not tmp_left(case), \
                            f"server {server}, {case}: the device was not told {word} ({r.stdout!r} {r.stderr!r} {tmp_left(case)})"
                        assert case == "shut_file" or (at(case) / "device-language").stat().st_mode & 0o777 == 0o644, f"{case}: not readable as a plain file"
                    for case in unwritable:
                        r = run(f"{d}/{case}")
                        lang_file = at(case) / "device-language"
                        assert r.stdout == "started\n" and r.stderr == "" and not tmp_left(case) and not lang_file.is_file() \
                            and not (case == "dir" and any(lang_file.iterdir())) and (case != "shut_fifo" or stat.S_ISFIFO(lang_file.stat().st_mode)), \
                            f"{case}: a failed write kept the runner from starting or left a file ({r.stdout!r} {r.stderr!r} {tmp_left(case)})"
                    r = run(f"{d}/without")
                    assert r.stdout == "started\n" and not (Path(d) / "without/lang").exists(), "a copy without lang/ was changed or not started"
                    r = run(f"{d}/missing")
                    assert "started" not in r.stdout, "the runner started outside its folder"
                finally:
                    for case in shut:
                        at(case).chmod(0o700)
    finally:
        i18n.DEFAULT = said
    print(f"self-test ok: {len(seen)} remote commands · all {checked} patterns self-kill safe · run ownership 4 items · device language 3 servers")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        _self_test(); sys.exit(0)
    ap = argparse.ArgumentParser()
    ap.add_argument("request", help="Search request in natural language")
    ap.add_argument("--jetson", default=os.environ.get("EFANTAS_JETSON", "local"), help="local or user@host (environment variable EFANTAS_JETSON)")
    ap.add_argument("--pc-ip", default=None, help="PC IP the edge device connects to (default: tailscale ip)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--source", default="0", help="Edge camera number / file path (on the Jetson)")
    ap.add_argument("--clip-engine", default=None, help="Passed to the runner as --clip only when given (default: the device's deploy_manifest.json)")
    ap.add_argument("--cooldown", type=float, default=15.0)
    ap.add_argument("--local-only", action="store_true")
    ap.add_argument("--edge-save", default=None, help="Path where the edge saves the bounding-box video (on the Jetson, for demos)")
    args = ap.parse_args()
    if not args.pc_ip:
        r = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        args.pc_ip = r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else None
        if not args.pc_ip:
            sys.exit(i18n.t("orchestrator.top.no_pc_ip"))
    Orchestrator(args).run()
