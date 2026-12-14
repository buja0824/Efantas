"""sllm_runtime.py — sLLM runtime preparation · observation · in-use marks · idle reclaim.

Two targets are distinguished. With the same host and port they share **one runtime** (same runtime_id).
  request_server   127.0.0.1:8080 on the request-interpretation server (the PC where the ops server runs) — when queries are interpreted with the local profile
  analysis_device  the analysis device's edge_llm (llama-server) — on-site report sentences for detection results
Besides these, vision (VISION) — the image runtime started briefly on this PC only to confirm image crops (another port, together with the projector). It is not in the policy targets (TARGETS):
  it is not something whose run mode is chosen, but something started when a confirmation task needs it and stopped when idle.

Runtime identity: start_llm_server.sh writes {pid, model, owner} to a state file (.sllm_runtime.json) at startup (it execs, so the pid is the same).
  managed = the pid of the llama-server listening on 8080 equals the pid in the state file. owner = efantas:<server instance> | watchdog | manual.
  **Automatic shutdown applies only to what this server started (owner is its own) or to a watchdog start when there is no search** — anything a person started by hand is never stopped.
Ready = /health 200 + the model in /v1/models equals the configured model (null when unknown). An open port alone does not mean ready.
Preparations for the same runtime are merged into one task (coalesce). Large model downloads, model swaps and switching to an external API are never hidden inside preparation.
"""
from __future__ import annotations

import json
import os
import shlex
import threading
import time
import uuid
from dataclasses import dataclass, field

from tasks import i18n, langdata  # the sentences of this module — the server and its tests import from deploy/pc_tools

TARGETS = ("request_server", "analysis_device")
VISION = "vision"
MODES = ("on_demand", "on_connect", "manual")
STATES = ("stopped", "checking", "starting", "loading", "ready", "failed", "unavailable")
READY_TIMEOUT_S = 300.0
POLL_S = 2.0
OBS_TTL_S = 8.0
START_GRACE_S = 12.0          # time to wait after the start command for the process to show up — start_failed beyond it
JOB_KEEP = 50

KO = langdata.load("ko", "sllm_runtime")["texts"]   # Korean texts kept verbatim
ACTIONS = {code: KO[f"action.{code}"] if i18n.DEFAULT == i18n.KO else i18n.t(f"sllm.action.{code}", lang=i18n.DEFAULT)   # the server's language
           for code in ("binary_missing", "model_missing", "memory_insufficient", "port_in_use", "start_failed", "timeout", "device_unreachable",
                        "manual_mode", "script_outdated", "cancelled")}


try:                                                                   # a second name for the same module, used by _said · SllmError.public — tasks.i18n is imported above anyway
    from tasks import i18n as _i18n
except Exception:                                                      # noqa: BLE001
    _i18n = None


def _said(source: str, msg):
    """Original text + a same-meaning sentence (id and values) → a sentence whose original is source verbatim and whose other languages render from msg (i18n.forms). Without the sentence machinery, the source text."""
    return _i18n.forms(source if _i18n.DEFAULT == _i18n.KO else msg.text(_i18n.KO), msg) if msg is not None else source   # the Korean side is Korean on any server


def _stored_msg(d):
    """The id and values of a sentence left on a preparation task → a sentence (tasks.i18n.Msg). None outside the server or if it cannot be resolved (the stored text is used)."""
    if not d:
        return None
    try:
        from tasks import i18n as _i18n
    except Exception:                                                  # noqa: BLE001
        return None
    return _i18n.stored(d)


class SllmError(Exception):
    def __init__(self, code: str, message="", detail: dict | None = None):
        msg = message if hasattr(message, "as_dict") else None          # a sentence (tasks.i18n.Msg) is carried with its id (.msg) — the text (str(e)) is the original (Korean)
        super().__init__((message.text(_i18n.DEFAULT if _i18n is not None else "ko") if msg is not None else message) or ACTIONS.get(code, code))   # the server's language
        self.code, self.detail, self.msg = code, detail or {}, msg

    def public(self, msgs: bool = False) -> dict:
        """The shape put in responses {code, message, action, detail?}. By default the original (Korean) text — preparation task records · /api/sllm responses · the comparing side (confirm._job_error) see it as is.
        msgs=True: message · action as sentences (tasks.i18n.Msg) — used only for v1 responses rendered in the requested language (the server's _v1_err renders details).
        Text without an id (exception text etc.) stays as is."""
        out = {"code": self.code, "message": str(self), "action": ACTIONS.get(self.code), **({"detail": self.detail} if self.detail else {})}
        if msgs and _i18n is not None:
            act = _said(ACTIONS[self.code], _i18n.Msg(f"sllm.action.{self.code}")) if self.code in ACTIONS else None
            if self.msg is not None:
                out["message"] = self.msg
            elif act is not None and str(self) == ACTIONS[self.code]:             # an error given only a code, without text — the default sentence is the text
                out["message"] = act
            if act is not None:
                out["action"] = act
        return out


def _q(path: str) -> str:
    """Shell quoting — '~/' becomes "$HOME/..." so that it expands on the remote side."""
    if path.startswith("~/"):
        return '"$HOME/' + path[2:].replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'
    return shlex.quote(path)


@dataclass
class Runtime:
    runtime_id: str
    host: str                       # the ops server's ssh target ("local" = this PC)
    workdir: str
    script: str                     # start_llm_server.sh (path on host)
    state_path: str
    config_path: str
    log_path: str
    autostart_path: str | None = None
    env: dict = field(default_factory=dict)
    targets: tuple = ()
    prepare_hook: object = None     # writes the config file before startup (PC runtime for the request server) — may raise SllmError
    port: int = 8080                # the port this runtime's llama-server listens on (must equal port in the config file)
    adopt_orphans: bool = False     # may also stop leftovers whose starting server died (owner is efantas:* and the identity record's owner_pid is not alive) — enabled only for runtimes on this PC


class Manager:
    def __init__(self, shell, owner: str, log=None, sample: bool = False):
        self.shell = shell          # (host, cmd, timeout) -> stdout
        self.owner = owner
        self.log = log or (lambda *a, **k: None)
        self.sample = sample
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)     # used to wait for a runtime being stopped (stopping) to be released
        self.stopping: set = set()
        self.runtimes: dict = {}
        self.target_rt: dict = {}
        self.jobs: dict = {}
        self.active_job: dict = {}
        self.leases: dict = {}
        self.last_used: dict = {}
        self.obs: dict = {}
        # Durations (idle time, waits, the observation cache) use the monotonic clock: a wall-clock step, such as NTP
        # correcting a hardware clock kept in local time, must not stretch or cut them.
        self.obs_at: dict = {}         # runtime_id → monotonic time of the cached observation
        self.started_mono = time.monotonic()
        self.sample_state: dict = {}
        self.sample_fail: dict = {}     # for tests: runtime_id → error code
        self.sample_delay = 0.15

    # ── Configuration ──
    def configure(self, runtimes: list) -> None:
        with self.lock:
            self.runtimes = {r.runtime_id: r for r in runtimes}
            self.target_rt = {t: r.runtime_id for r in runtimes for t in r.targets}

    def runtime_for(self, target: str) -> "Runtime":
        if target not in TARGETS and target != VISION:
            raise SllmError("bad_target", _said(i18n.source_text(i18n.Msg("sllm.bad_target", targets=", ".join(TARGETS))),
                                               _i18n and _i18n.Msg("sllm.bad_target", targets=", ".join(TARGETS))))
        rid = self.target_rt.get(target)
        if not rid:
            raise SllmError("unavailable", _said(i18n.source_text(i18n.Msg("sllm.runtime_not_configured", target=str(target))),
                                                _i18n and _i18n.Msg("sllm.runtime_not_configured", target=str(target))))
        return self.runtimes[rid]

    # ── Observation ──
    def _obs_cmd(self, rt: Runtime) -> str:
        auto = f"[ -f {_q(rt.autostart_path)} ] && echo 1 || echo 0" if rt.autostart_path else "echo 0"
        port = int(rt.port)
        return (f"echo \"__H__$(curl -s -m 2 -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{port}/health)\"; "
                f"echo \"__M__$(curl -s -m 2 http://127.0.0.1:{port}/v1/models 2>/dev/null | head -c 3000 | tr -d '\\n')\"; "
                f"P=$(fuser {port}/tcp 2>/dev/null | tr -s ' ' | sed 's/^ //'); echo \"__P__$P\"; "
                "for p in $P; do echo \"__C__$p $(tr '\\0' ' ' < /proc/$p/cmdline 2>/dev/null | head -c 400)\"; done; "
                f"echo \"__S__$(cat {_q(rt.state_path)} 2>/dev/null | tr -d '\\n')\"; "
                f"echo \"__G__$(cat {_q(rt.config_path)} 2>/dev/null | tr -d '\\n')\"; "
                f"echo \"__A__$({auto})\"; "
                "echo \"__R__$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo) "
                "$(ps -o rss= -C llama-server 2>/dev/null | awk '{s+=$1} END{print int(s/1024)}') "
                "$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -1)\"")

    @staticmethod
    def _parse(out: str) -> dict:
        v = {"H": "", "M": "", "P": "", "S": "", "G": "", "A": "0", "R": ""}
        cmd = {}
        for ln in out.splitlines():
            for k in v:
                if ln.startswith(f"__{k}__"):
                    v[k] = ln[len(k) + 4:].strip()
            if ln.startswith("__C__"):
                pid, _, c = ln[5:].partition(" ")
                if pid.isdigit():
                    cmd[int(pid)] = c
        pids = [int(x) for x in v["P"].split() if x.isdigit()]

        def _j(s):
            try:
                return json.loads(s) if s else None
            except ValueError:
                return None
        models, st, cfg = _j(v["M"]), _j(v["S"]), _j(v["G"])
        mem = v["R"].split()
        return {"http": v["H"], "models": models, "pids": pids, "cmd": cmd, "state_file": st if isinstance(st, dict) else None,
                "config": cfg if isinstance(cfg, dict) else None, "autostart": v["A"] == "1",
                "mem": {"avail_mb": int(mem[0]) if len(mem) > 0 and mem[0].isdigit() else None,
                        "llama_rss_mb": int(mem[1]) if len(mem) > 1 and mem[1].isdigit() else None,
                        "gpu_free_mb": int(mem[2]) if len(mem) > 2 and mem[2].isdigit() else None}}

    def observe(self, rid: str, refresh: bool = False) -> dict:
        return self._observe(rid, refresh)[0]

    def _observe(self, rid: str, refresh: bool = False) -> tuple:
        """Body of observe → (observation, the sentence of the error text | None). The sentence (id and values) is not put in the observation — observations go out as is in /api/sllm responses · records (unchanged shape).
        It is used only when a preparation task re-raises that error (_run). A preparation task's first observation goes through this function — when a test swaps in an observation, swap this too
        (if only observe is swapped, the preparation task does real observation · checks · startup through the shell)."""
        now, at = time.time(), time.monotonic()
        with self.lock:
            c = self.obs.get(rid)
            if c and not refresh and not self.sample and at - self.obs_at.get(rid, float("-inf")) < OBS_TTL_S:
                return dict(c), None
        rt = self.runtimes[rid]
        if self.sample:
            o = {"state": self.sample_state.get(rid, "stopped"), "model_id": "sample.gguf" if self.sample_state.get(rid) == "ready" else None,
                 "expected_model": "sample.gguf", "model_matches": True if self.sample_state.get(rid) == "ready" else None,
                 "managed": self.sample_state.get(rid) in ("starting", "loading", "ready"), "owner": self.owner if self.sample_state.get(rid) else None,
                 "pid": None, "listening": self.sample_state.get(rid) in ("loading", "ready"), "error": None, "mem": {}, "autostart": False,
                 "mmproj": None, "expected_mmproj": None, "started_model": None}
        else:
            try:
                raw = self._parse(self.shell(rt.host, self._obs_cmd(rt), 25))
            except Exception as e:                             # noqa: BLE001  ssh failure, etc.
                o = {"state": "unavailable", "error": SllmError("device_unreachable", f"{type(e).__name__}: {str(e)[:120]}").public(),
                     "model_id": None, "expected_model": None, "model_matches": None, "managed": False, "owner": None, "pid": None,
                     "listening": None, "mem": {}, "autostart": False, "mmproj": None, "expected_mmproj": None, "started_model": None}
            else:
                o = self._interpret(raw, int(rt.port))
        why = o.pop("_error_msg", None)
        o.update(runtime_id=rid, host=rt.host, targets=list(rt.targets), ts=now, observed_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        with self.lock:
            self.obs[rid] = o
            self.obs_at[rid] = at
        return dict(o), why

    def _interpret(self, r: dict, port: int = 8080) -> dict:
        llama = [p for p in r["pids"] if "llama-server" in r["cmd"].get(p, "")]
        st = r["state_file"] or {}
        managed = bool(llama) and st.get("pid") in llama
        owner = st.get("owner") if managed else ("unknown" if llama else None)
        model_id = None
        m = r["models"]
        if isinstance(m, dict):
            data = m.get("data") or m.get("models") or []
            if data and isinstance(data[0], dict):
                model_id = data[0].get("id") or data[0].get("model") or data[0].get("name")
        expected = (r["config"] or {}).get("model") or (st.get("model") if managed else None)
        base = lambda p: os.path.basename(str(p)) if p else None  # noqa: E731
        matches = (base(model_id) == base(expected)) if (model_id and expected) else None
        err, why = None, None
        if r["http"] == "200":
            state = "ready"
        elif r["http"] == "503":
            state = "loading"
        elif llama:
            state = "starting"
        elif r["pids"]:
            taken = SllmError("port_in_use", _said(i18n.source_text(i18n.Msg("sllm.port_taken", port=str(port))), _i18n and _i18n.Msg("sllm.port_taken", port=str(port))),
                              detail={"port": port, "pids": r["pids"], "cmd": [r["cmd"].get(p, "")[:80] for p in r["pids"]]})
            state, err, why = "unavailable", taken.public(), taken.msg      # the observation gets the original text (unchanged shape). The sentence is kept separately — attached when a preparation task re-raises it
        else:
            state = "stopped"
        return {"state": state, "model_id": model_id, "expected_model": expected, "model_matches": matches, "managed": managed,
                "owner": owner, "owner_pid": st.get("owner_pid") if managed else None, "pid": llama[0] if llama else None, "listening": r["http"] in ("200", "503"), "error": err,
                "mem": r["mem"], "autostart": r["autostart"],
                # image input: whether this process came up with the projector (the startup script writes it in the identity record — trusted only for a managed runtime) · the config for the next startup
                "mmproj": (st.get("mmproj") or None) if managed else None, "expected_mmproj": (r["config"] or {}).get("mmproj") or None,
                "started_model": (st.get("model") or None) if managed else None, **({"_error_msg": why} if why is not None else {})}   # the model path given when this process was started (identity record) — the config file may change afterwards

    def stoppable(self, o: dict) -> bool:
        """Permission for automatic shutdown. If the device has a search record (autostart.json), **it is not stopped no matter who started it** — so edge report sentences do not stop even when the server restarted and
        lost its in-use marks, or another server is running a search."""
        if not o.get("managed") or o.get("autostart"):
            return False
        if o.get("owner") in (self.owner, "watchdog"):
            return True
        # leftovers whose starting server died — adopted so a runtime that could not be stopped does not stay holding the GPU. If that server is alive (another server on the same PC), it is not touched:
        # looking only at the owner name would stop a runtime used by another live server. Without a pid in the record (old startup script) it is not adopted.
        rt = self.runtimes.get(o.get("runtime_id"))
        if rt is None or not rt.adopt_orphans or not str(o.get("owner") or "").startswith("efantas:"):
            return False
        return self._pid_dead(o.get("owner_pid"))

    @staticmethod
    def _pid_dead(pid) -> bool:
        """Is there no process with that pid on this PC — if unknown (not a number · cannot be seen), it is treated as alive (the side of not stopping)"""
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or pid == os.getpid():
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError:
            return False
        return False

    # ── In-use marks (lease) ──
    def _wait_not_stopping(self, rid: str, timeout: float = 60.0) -> None:
        """If that runtime is being stopped, waits until it is fully stopped (call with self.cond held) — so a runtime about to go down is not taken as 'ready'"""
        end = time.monotonic() + timeout
        while rid in self.stopping and time.monotonic() < end:
            self.cond.wait(0.5)

    def acquire(self, target: str, holder: str, purpose: str, waiting: bool = False) -> str:
        """Takes an in-use mark. waiting=True: still waiting for its turn (blocks idle reclaim, but does not block an earlier task that wants to change the runtime — released with entered)"""
        rid = self.runtime_for(target).runtime_id
        with self.cond:
            self._wait_not_stopping(rid)
            self.leases[holder] = {"runtime_id": rid, "target": target, "purpose": purpose, "since": time.time(), "waiting": bool(waiting)}
        return rid

    def entered(self, holder: str) -> None:
        with self.lock:
            if holder in self.leases:
                self.leases[holder]["waiting"] = False

    def release(self, holder: str) -> None:
        with self.lock:
            L = self.leases.pop(holder, None)
            if L:
                self.last_used[L["runtime_id"]] = time.monotonic()

    def consumers(self, rid: str) -> dict:
        with self.lock:
            ls = [dict(v, holder=k) for k, v in self.leases.items() if v["runtime_id"] == rid]
            jid = self.active_job.get(rid)
            waiting = self.jobs[jid]["subscribers"] if jid and jid in self.jobs else 0
        return {"count": len(ls) + waiting, "leases": [{"purpose": x["purpose"], "target": x["target"], "since": time.strftime("%H:%M:%S", time.localtime(x["since"]))} for x in ls],
                "preparing_subscribers": waiting}

    # ── Preparation ──
    def prepare(self, target: str, purpose: str = "", requested_by: str = "api") -> tuple:
        rt = self.runtime_for(target)
        rid = rt.runtime_id
        with self.cond:
            self._wait_not_stopping(rid)
            jid = self.active_job.get(rid)
            if jid and self.jobs.get(jid, {}).get("finished_at") is None:
                j = self.jobs[jid]
                j["subscribers"] += 1
                if target not in j["targets"]:
                    j["targets"].append(target)
                return self._job_view(j), True
            jid = f"sllm_{int(time.time())}_{uuid.uuid4().hex[:6]}"
            j = {"job_id": jid, "runtime_id": rid, "targets": [target], "purpose": purpose, "requested_by": requested_by,
                 "state": "checking", "stage_message": i18n.source_text(i18n.Msg("sllm_runtime.Manager.stage_initial")), "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "finished_at": None,
                 "error": None, "result": None, "subscribers": 1, "cancel_requested": False, "launched": False,
                 "_event": threading.Event(), "_error_msg": None}            # hidden fields from creation — adding keys later makes another thread iterating the dict fail
            self.jobs[jid] = j; self.active_job[rid] = jid
            done = [k for k, v in self.jobs.items() if v.get("finished_at")]
            for k in done[:-JOB_KEEP]:
                self.jobs.pop(k, None)
        threading.Thread(target=self._run, args=(jid,), daemon=True, name=f"sllm-{rid}").start()
        return self._job_view(j), False

    def _stage(self, j: dict, state: str, msg: str) -> None:
        with self.lock:
            j["state"], j["stage_message"] = state, msg
            if self.sample:
                self.sample_state[j["runtime_id"]] = state

    def _finish(self, j: dict, state: str, error: dict | None = None, result: dict | None = None) -> None:
        with self.lock:
            j.update(state=state, error=error, result=result, finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
            if self.active_job.get(j["runtime_id"]) == j["job_id"]:
                self.active_job.pop(j["runtime_id"], None)
            self.last_used[j["runtime_id"]] = time.monotonic()
            if self.sample and state != "ready":
                self.sample_state[j["runtime_id"]] = "stopped" if state == "cancelled" else "failed"
        j["_event"].set()
        self.log("sllm_prepare", job_id=j["job_id"], runtime_id=j["runtime_id"], state=state, code=(error or {}).get("code"),
                 reused=(result or {}).get("reused"))

    def _run(self, jid: str) -> None:
        j = self.jobs[jid]; rt = self.runtimes[j["runtime_id"]]
        try:
            if self.sample:
                return self._run_sample(j)
            o, why = self._observe(rt.runtime_id, refresh=True)
            if o["state"] == "ready":
                return self._finish(j, "ready", result={"reused": True, "model_id": o["model_id"], "model_matches": o["model_matches"],
                                                        "managed": o["managed"], "owner": o["owner"]})
            if o["state"] == "unavailable":
                with self.lock:                                 # the text's sentence (id and values) goes in the task's hidden field — task records · /api/sllm responses keep the original shape; attached when a waiter re-raises it
                    j["_error_msg"] = why
                raise SllmError(o["error"]["code"] if o.get("error") else "unavailable", (o.get("error") or {}).get("message", ""))
            if o["state"] not in ("loading", "starting"):       # if someone is already bringing it up, wait instead of starting
                self._stage(j, "checking", i18n.source_text(i18n.Msg("sllm_runtime.Manager.stage_checking")))
                if rt.prepare_hook:
                    rt.prepare_hook()
                chk = self._check(rt)
                if chk is not None:
                    if not chk.get("server_ok"):
                        raise SllmError("binary_missing", detail={"server": chk.get("server")})
                    if not chk.get("model_exists"):
                        raise SllmError("model_missing", detail={"model": chk.get("model")})
                    self._memory_check(chk, o.get("mem") or {})
                if j["cancel_requested"]:
                    raise SllmError("cancelled")
                self._stage(j, "starting", i18n.source_text(i18n.Msg("sllm_runtime.Manager.stage_starting")))
                self._start(rt)
                j["launched"] = True
            t0 = time.monotonic()
            while True:
                time.sleep(POLL_S)
                if j["cancel_requested"]:
                    if j["launched"]:
                        self.stop(rt.runtime_id, force_owned=True)
                    raise SllmError("cancelled")
                o = self.observe(rt.runtime_id, refresh=True)
                if o["state"] == "ready":
                    return self._finish(j, "ready", result={"reused": not j["launched"], "model_id": o["model_id"], "model_matches": o["model_matches"],
                                                            "managed": o["managed"], "owner": o["owner"], "seconds": round(time.monotonic() - t0, 1)})
                if o["state"] == "loading":
                    self._stage(j, "loading", i18n.source_text(i18n.Msg("sllm_runtime.Manager.stage_loading")))
                elif o["state"] == "starting":
                    self._stage(j, "starting", i18n.source_text(i18n.Msg("sllm_runtime.Manager.stage_waiting_port")))
                elif o["state"] == "unavailable" and o.get("error", {}).get("code") != "port_in_use":
                    raise SllmError(o["error"]["code"])
                elif o["state"] in ("stopped", "unavailable") and time.monotonic() - t0 > START_GRACE_S:
                    raise SllmError("start_failed", detail={"log_tail": self._log_tail(rt)})
                if time.monotonic() - t0 > READY_TIMEOUT_S:
                    if j["launched"]:
                        self.stop(rt.runtime_id, force_owned=True)
                    raise SllmError("timeout", detail={"log_tail": self._log_tail(rt), "seconds": READY_TIMEOUT_S})
        except SllmError as e:                                 # for a sentence (Msg), keep the id and values too — restored when a waiter re-raises it
            self._finish(j, "cancelled" if e.code == "cancelled" else "failed", error={**e.public(), **({"msg": e.msg.as_dict()} if e.msg is not None else {})})
        except Exception as e:                                 # noqa: BLE001
            self._finish(j, "failed", error=SllmError("start_failed", f"{type(e).__name__}: {str(e)[:160]}").public())

    def _run_sample(self, j: dict) -> None:
        rid = j["runtime_id"]
        if self.sample_state.get(rid) == "ready":
            return self._finish(j, "ready", result={"reused": True, "model_id": "sample.gguf", "model_matches": True, "managed": True, "owner": self.owner})
        for st, msg in (("checking", i18n.source_text(i18n.Msg("sllm_runtime.Manager.sample_checking"))), ("starting", i18n.source_text(i18n.Msg("sllm_runtime.Manager.sample_starting"))),
                        ("loading", i18n.source_text(i18n.Msg("sllm_runtime.Manager.sample_loading")))):
            if j["cancel_requested"]:
                return self._finish(j, "cancelled", error=SllmError("cancelled").public())
            self._stage(j, st, msg); time.sleep(self.sample_delay)
            if st == "checking" and rid in self.sample_fail:
                return self._finish(j, "failed", error=SllmError(self.sample_fail[rid]).public())
        if j["cancel_requested"]:
            return self._finish(j, "cancelled", error=SllmError("cancelled").public())
        j["launched"] = True
        with self.lock:
            self.sample_state[rid] = "ready"
            self.obs.pop(rid, None); self.obs_at.pop(rid, None)
        self._finish(j, "ready", result={"reused": False, "model_id": "sample.gguf", "model_matches": True, "managed": True, "owner": self.owner, "seconds": 0.0})

    def _check(self, rt: Runtime) -> dict | None:
        env = " ".join(f"{k}={_q(v)}" for k, v in rt.env.items())
        out = self.shell(rt.host, f"cd {_q(rt.workdir)} && if grep -q -- '--check' {_q(rt.script)} 2>/dev/null; then "
                                  f"{env} bash {_q(rt.script)} --check 2>/dev/null | tail -1; else echo __OUTDATED__; fi", 30).strip()
        if out.endswith("__OUTDATED__") or not out:
            self.log("sllm_check", runtime_id=rt.runtime_id, result="script_outdated")
            return None
        try:
            return json.loads(out.splitlines()[-1])
        except ValueError:
            return None

    @staticmethod
    def _memory_check(chk: dict, mem: dict) -> None:
        mb = (chk.get("model_mb") or 0)
        if not mb:
            return
        mb += chk.get("mmproj_mb") or 0                                 # the projector is loaded too
        gpu = (chk.get("n_gpu_layers") or 0) > 0
        need_ram = int(mb * (0.3 if gpu else 1.15) + 400)
        avail = mem.get("avail_mb")
        if avail is not None and avail < need_ram:
            raise SllmError("memory_insufficient", detail={"need_ram_mb": need_ram, "available_mb": avail, "model_mb": mb})
        if gpu and mem.get("gpu_free_mb") is not None and mem["gpu_free_mb"] < int(mb * 1.05 + 300):
            raise SllmError("memory_insufficient", detail={"need_gpu_mb": int(mb * 1.05 + 300), "gpu_free_mb": mem["gpu_free_mb"], "model_mb": mb})

    def _start(self, rt: Runtime) -> None:
        own = {"EFANTAS_SLLM_OWNER": self.owner, **({"EFANTAS_SLLM_OWNER_PID": str(os.getpid())} if rt.adopt_orphans else {})}   # only for runtimes on this PC: the pid of the starting server
        env = " ".join(f"{k}={_q(v)}" for k, v in {**rt.env, **own}.items())
        self.shell(rt.host, f"cd {_q(rt.workdir)} && ({env} setsid nohup bash {_q(rt.script)} > {_q(rt.log_path)} 2>&1 < /dev/null &) ; echo launched", 20)

    def _log_tail(self, rt: Runtime) -> str:
        try:
            return self.shell(rt.host, f"tail -n 6 {_q(rt.log_path)} 2>/dev/null", 15)[-600:]
        except Exception:                                      # noqa: BLE001
            return ""

    def stop_if_unused(self, rid: str, holder: str | None = None, count_waiting: bool = True) -> dict:
        """Stops only when nothing uses it (holder's own in-use mark is not counted). If another task takes it between seeing 'nothing uses it' and stopping, it would go down while in use —
        so while stopping, a 'stopping' mark is put on that runtime, and in-use marks (acquire) and preparation (prepare) wait for it to be released.
        The manager lock is not held while stopping (it takes seconds — holding it would stall other runtimes' requests and status queries for as long). Stop permission is the same as stop.
        count_waiting=False: in-use marks still waiting for their turn (waiting) are not counted — that task rechecks the runtime on its turn."""
        with self.cond:
            others = [k for k, v in self.leases.items() if v["runtime_id"] == rid and k != holder and (count_waiting or not v.get("waiting"))]
            if others or self.active_job.get(rid) or rid in self.stopping:
                return {"stopped": False, "in_use": True, "reason": i18n.source_text(i18n.Msg("sllm_runtime.Manager.in_use"))}
            self.stopping.add(rid)
        try:
            return self.stop(rid)
        finally:
            with self.cond:
                self.stopping.discard(rid)
                self.cond.notify_all()

    def abort_prepare(self, rid: str, wait_s: float = 8.0) -> bool:
        """If a preparation task for that runtime is running, makes it give up (even if requests are waiting) and waits for it to finish — used when shutting down the server. Returns: whether there was such a task"""
        with self.lock:
            j = self.jobs.get(self.active_job.get(rid) or "")
            if not j or j.get("finished_at"):
                return False
            j["cancel_requested"] = True
        j["_event"].wait(wait_s)
        return True

    def stop(self, rid: str, force_owned: bool = False) -> dict:
        """Stops only managed runtimes (its own · watchdog-owned with no search). force_owned=True is for stopping what this task started, on cancel or timeout."""
        if self.sample:
            with self.lock:
                self.sample_state[rid] = "stopped"
            return {"stopped": True}
        o = self.observe(rid, refresh=True)
        if not o.get("pid"):
            return {"stopped": False, "reason": i18n.source_text(i18n.Msg("sllm_runtime.Manager.not_running"))}
        if not (self.stoppable(o) or (force_owned and o.get("managed"))):
            return {"stopped": False, "reason": i18n.source_text(i18n.Msg("sllm_runtime.Manager.not_managed", owner=str(o.get('owner'))))}
        rt = self.runtimes[rid]; pid = int(o["pid"])
        self.shell(rt.host, f"kill -INT {pid} 2>/dev/null; for i in 1 2 3 4 5 6; do kill -0 {pid} 2>/dev/null || break; sleep 1; done; "
                            f"kill -0 {pid} 2>/dev/null && kill -KILL {pid}; rm -f {_q(rt.state_path)}; echo stopped", 20)
        self.observe(rid, refresh=True)
        self.log("sllm_stop", runtime_id=rid, pid=pid, owner=o.get("owner"))
        return {"stopped": True, "pid": pid}

    def ensure_ready(self, target: str, purpose: str, mode: str, timeout: float = READY_TIMEOUT_S + 30, cancel=None, refresh: bool = False) -> dict:
        """Called right before the work that needs it — waits until ready. With manual, passes only if already ready.
        cancel: a function polled while waiting — if true, cancels the preparation (stops only what this task started) and raises SllmError("cancelled"). refresh: do not use a stale observation."""
        rt = self.runtime_for(target)
        with self.cond:
            self._wait_not_stopping(rt.runtime_id)
        o = self.observe(rt.runtime_id, refresh=refresh)
        if o["state"] == "ready":
            return o
        if mode == "manual":
            raise SllmError("manual_mode", detail={"target": target, "state": o["state"]})
        j, _ = self.prepare(target, purpose, requested_by=purpose)
        ev = self.jobs[j["job_id"]]["_event"]
        t_end = time.monotonic() + timeout
        while not ev.wait(0.5 if cancel else max(0.0, t_end - time.monotonic())):
            if cancel and cancel():
                if self.cancel(j["job_id"]).get("cancelled"):
                    # wait until the preparation task has stopped what it was bringing up, then return — returning at once lets the next request see a runtime about to go down as 'ready', use it, and get cut off
                    # (confirmed with a real runtime: the confirm section right after the cancel took that runtime and it went down 2 s later)
                    ev.wait(POLL_S + 20)
                raise SllmError("cancelled", detail={"job_id": j["job_id"]})
            if time.monotonic() >= t_end:
                raise SllmError("timeout", detail={"job_id": j["job_id"]})
        jj = self.jobs[j["job_id"]]
        if jj["state"] != "ready":
            e = jj.get("error") or {}
            raise SllmError(e.get("code") or "start_failed", _stored_msg(e.get("msg")) or jj.get("_error_msg") or e.get("message") or "",
                            detail={"job_id": j["job_id"], **(e.get("detail") or {})})
        return self.observe(rt.runtime_id, refresh=True)

    def cancel(self, jid: str) -> dict:
        with self.lock:
            j = self.jobs.get(jid)
            if not j:
                raise SllmError("not_found", i18n.Msg("sllm_runtime.Manager.no_such_job"))
            if j.get("finished_at"):
                return {"job": self._job_view(j), "cancelled": False, "reason": i18n.t("sllm_runtime.Manager.already_finished")}
            if j["subscribers"] > 1:                           # other requests wait on the same preparation — the runtime continues
                j["subscribers"] -= 1
                return {"job": self._job_view(j), "cancelled": False, "cancelled_for_caller": True,
                        "reason": i18n.t("sllm_runtime.Manager.others_waiting")}
            j["cancel_requested"] = True
        return {"job": self._job_view(j), "cancelled": True, "note": i18n.t("sllm_runtime.Manager.cancel_note")}

    def job(self, jid: str) -> dict | None:
        with self.lock:
            j = self.jobs.get(jid)
            return self._job_view(j) if j else None

    @staticmethod
    def _job_view(j: dict) -> dict:
        return {k: v for k, v in j.items() if not k.startswith("_")}

    # ── Idle reclaim ──
    def reap(self, idle_minutes_for) -> list:
        """idle_minutes_for(target) -> minutes (0 = never stop). A shared runtime is kept if any of its targets is 0, otherwise the longest value."""
        stopped = []
        for rid, rt in list(self.runtimes.items()):
            if self.consumers(rid)["count"] > 0 or self.active_job.get(rid):
                continue
            mins = [idle_minutes_for(t) for t in rt.targets]
            if not mins or any(m == 0 for m in mins):
                continue
            limit = max(mins) * 60
            idle = time.monotonic() - self.last_used.get(rid, self.started_mono)
            if idle < limit:
                continue
            o = self.observe(rid, refresh=True)
            if o["state"] in ("ready", "loading", "starting") and self.stoppable(o):
                r = self.stop_if_unused(rid)                   # do not stop if someone took it while we observed
                if r.get("stopped"):
                    stopped.append({"runtime_id": rid, "idle_s": round(idle), "limit_s": limit})
        return stopped
