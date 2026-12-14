#!/usr/bin/env python3
"""Local LLM runtime manager (sllm_runtime) · requests that go only to this PC (llm_router) · the confirm section of the image runtime (server.LocalVlm) — with a fake shell.

  ~/.efantas/venv/bin/python -m unittest test_sllm_runtime        (from deploy/pc_tools)

No real llama-server · network · ops server is used: a fake host receives and imitates the commands the manager sends to the shell (observe · check · start · stop).
Pins down these behaviours — a runtime in use is not stopped · stopping does not block other runtimes · stopping during startup ·
a leftover runtime is adopted only when the server that started it died · requests to this PC do not go through the proxy · the model name asked about is the model actually running.
"""
from __future__ import annotations
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
os.environ.setdefault("EFANTAS_LANG", "ko")   # these tests read a Korean server's texts (the server's language is fixed at import), whatever the shell's locale
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "jetson_active"))

import sllm_runtime as SL  # noqa: E402
from tasks import i18n  # noqa: E402


class _Clock:
    """The time module as a module under test sees it, with the wall clock stepped and the monotonic clock moved on
    (for example NTP correcting a hardware clock kept in local time, which can step it back by hours)."""

    def __init__(self, step: float = 0.0, advance: float = 0.0):
        self.step, self.advance = step, advance

    def time(self):
        return time.time() + self.step

    def monotonic(self):
        return time.monotonic() + self.advance

    def __getattr__(self, name):
        return getattr(time, name)


class FakeHost:
    """One process per port. Receives and imitates the shell commands the manager sends — (host, cmd, timeout) -> stdout"""

    def __init__(self):
        self.procs, self.kills, self.starts, self.next_pid = {}, [], [], 4000
        self.load_s = self.kill_s = 0.0
        self.on_observe = None

    def __call__(self, host, cmd, timeout):
        if cmd.startswith('echo "__H__'):
            port = int(re.search(r"127\.0\.0\.1:(\d+)/health", cmd).group(1))
            sp = re.search(r"__S__\$\(cat (\S+) 2>", cmd).group(1).strip("'")
            gp = re.search(r"__G__\$\(cat (\S+) 2>", cmd).group(1).strip("'")
            if self.on_observe:
                self.on_observe(port)
            p = self.procs.get(port)
            rd = lambda f: Path(f).read_text().replace("\n", "") if Path(f).is_file() else ""   # noqa: E731
            http = "000" if not p else ("200" if time.time() - p["started"] >= self.load_s else "503") if p["llama"] else "404"
            out = [f"__H__{http}", "__M__" + (json.dumps({"data": [{"id": os.path.basename(p["model"])}]}) if p and http == "200" else ""), f"__P__{p['pid'] if p else ''}"]
            if p:
                out.append(f"__C__{p['pid']} {p['cmd']}")
            return "\n".join(out + [f"__S__{rd(sp)}", f"__G__{rd(gp)}", "__A__0", "__R__64000 0 24000"])
        if "--check" in cmd:
            return json.dumps({"server_ok": True, "model_exists": True, "model_mb": 10, "n_gpu_layers": 0})
        if "setsid nohup bash" in cmd:
            cfg = json.loads(Path(re.search(r"EFANTAS_LLM_CONFIG=(\S+)", cmd).group(1).strip("'")).read_text())
            op = re.search(r"EFANTAS_SLLM_OWNER_PID=(\d+)", cmd)
            self.starts.append({"model": cfg["model"], "owner_pid": int(op.group(1)) if op else None})
            self.spawn(cfg, re.search(r"EFANTAS_SLLM_STATE=(\S+)", cmd).group(1).strip("'"), re.search(r"EFANTAS_SLLM_OWNER=(\S+)", cmd).group(1).strip("'"),
                       int(op.group(1)) if op else None)
            return "launched"
        if cmd.startswith("kill -INT"):
            pid = int(cmd.split()[2])
            self.kills.append(pid)
            time.sleep(self.kill_s)
            for port, p in list(self.procs.items()):
                if p["pid"] == pid:
                    del self.procs[port]
            m = re.search(r"rm -f (\S+);", cmd)
            if m:
                Path(m.group(1).strip("'")).unlink(missing_ok=True)
            return "stopped"
        if cmd.startswith("tail"):
            return KO["FakeHost.__call__.1"]
        raise AssertionError("unknown command: " + cmd[:160])

    def spawn(self, cfg, state_path, owner, owner_pid=None, llama=True):
        mm = cfg.get("mmproj") if cfg.get("mmproj") and Path(cfg["mmproj"]).is_file() else ""
        self.next_pid += 1
        if llama:
            Path(state_path).write_text(json.dumps({"pid": self.next_pid, "model": cfg["model"], "port": cfg["port"], "owner": owner, "mmproj": mm, "owner_pid": owner_pid}))
        self.procs[int(cfg["port"])] = {"pid": self.next_pid, "llama": llama, "model": cfg["model"], "started": time.time(),
                                        "cmd": (f"/x/llama-server --model {cfg['model']}" if llama else "python3 -m http.server")}
        return self.next_pid


def dead_pid() -> int:
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


class Manager(unittest.TestCase):
    """A manager with two runtimes (interpretation 8080 · image 8081)"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sllm_test_"))
        self.host = FakeHost()
        self.mgr = SL.Manager(self.host, "efantas:me")
        self._poll, SL.POLL_S = SL.POLL_S, 0.05
        rts = []
        for name, port, target, adopt in (("text", 8080, "request_server", False), ("vision", 8081, SL.VISION, True)):
            cfg, st = self.tmp / f"{name}.json", self.tmp / f"{name}_state.json"
            cfg.write_text(json.dumps({"model": f"/models/{name}.gguf", "port": port}))
            rts.append(SL.Runtime(f"pc:{port}", "local", str(self.tmp), str(self.tmp / "start.sh"), str(st), str(cfg), str(self.tmp / f"{name}.log"),
                                  env={"EFANTAS_LLM_CONFIG": str(cfg), "EFANTAS_SLLM_STATE": str(st)}, targets=(target,), port=port, adopt_orphans=adopt))
        self.mgr.configure(rts)
        self.V, self.T = "pc:8081", "pc:8080"

    def tearDown(self):
        SL.POLL_S = self._poll
        shutil.rmtree(self.tmp, ignore_errors=True)

    def up(self, target):
        return self.mgr.ensure_ready(target, "test", "on_demand", refresh=True)

    def test_a_prepare_failure_keeps_its_sentence_through_the_job(self):
        """When the prepare hook fails with a whole sentence (i18n.Msg), the error received by whoever waited on the preparation task still carries that sentence (the text stays original) — the confirmation task emits it in that request's language"""
        from tasks import i18n

        def hook():
            raise SL.SllmError("model_missing", i18n.Msg("confirm.local.no_vision_model"))
        self.mgr.runtimes[self.V].prepare_hook = hook
        with self.assertRaises(SL.SllmError) as cm:
            self.up(SL.VISION)
        e = cm.exception
        self.assertEqual((e.code, getattr(e.msg, "id", None), str(e)), ("model_missing", "confirm.local.no_vision_model", i18n.t("confirm.local.no_vision_model", "ko")))
        plain = SL.SllmError("start_failed", KO["Manager.test_a_prepare_failure_keeps_its_sentence_through_the_job.1"])                    # an error made from plain text has no sentence
        self.assertEqual((plain.msg, str(plain)), (None, KO["Manager.test_a_prepare_failure_keeps_its_sentence_through_the_job.2"]))

    def test_reap_keeps_a_runtime_taken_between_the_check_and_the_stop(self):
        self.up(SL.VISION)
        self.mgr.last_used[self.V] = time.monotonic() - 9999
        self.host.on_observe = lambda port: port == 8081 and "late" not in self.mgr.leases and self.mgr.acquire(SL.VISION, "late", "confirm")
        self.assertEqual(self.mgr.reap(lambda t: 3), [])                 # someone took it while we observed — not stopped
        self.assertEqual((self.host.kills, 8081 in self.host.procs), ([], True))
        self.host.on_observe = None
        self.mgr.release("late")
        self.mgr.last_used[self.V] = time.monotonic() - 9999
        self.assertEqual([r["runtime_id"] for r in self.mgr.reap(lambda t: 3)], [self.V])
        self.assertNotIn(8081, self.host.procs)

    def test_a_wall_clock_step_back_does_not_hold_off_the_idle_stop(self):
        # Idle time is measured on the monotonic clock: once a runtime has really been idle past its limit, it is stopped
        # even though the wall clock went back 9 hours in the meantime (on the wall clock it would look 9 hours younger).
        self.up(SL.VISION)
        self.mgr.acquire(SL.VISION, "me", "confirm")
        self.mgr.release("me")
        with mock.patch.object(SL, "time", _Clock(step=-9 * 3600, advance=200)):
            self.assertEqual([r["runtime_id"] for r in self.mgr.reap(lambda t: 3)], [self.V])

    def test_a_wall_clock_step_back_does_not_keep_an_old_observation(self):
        self.up(SL.VISION)
        first = self.mgr.observe(self.V)
        with mock.patch.object(SL, "time", _Clock(step=-9 * 3600, advance=SL.OBS_TTL_S + 1)):
            again = self.mgr.observe(self.V)
        self.assertNotEqual(again["ts"], first["ts"], "the cached observation expires after its time to live")

    def test_stop_if_unused_respects_other_holders_and_can_ignore_waiting_ones(self):
        self.up(SL.VISION)
        self.mgr.acquire(SL.VISION, "me", "confirm")
        self.mgr.acquire(SL.VISION, "other", "confirm", waiting=True)
        self.assertEqual(self.mgr.stop_if_unused(self.V, "me").get("in_use"), True)            # a waiting mark also blocks idle reclaim
        self.assertEqual(self.mgr.consumers(self.V)["count"], 2)
        self.mgr.entered("other")
        self.assertTrue(self.mgr.stop_if_unused(self.V, "me", count_waiting=False).get("in_use"))   # one whose turn has come is in use
        self.mgr.leases["other"]["waiting"] = True
        self.assertTrue(self.mgr.stop_if_unused(self.V, "me", count_waiting=False).get("stopped"))  # one that is only waiting does not block a 'restart'
        self.assertEqual(len(self.host.kills), 1)

    def test_a_stop_blocks_only_its_own_runtime(self):
        """Even if stopping takes a few seconds, requests and status queries for other runtimes do not wait. A request for the same runtime takes it only after it is fully stopped and starts it fresh"""
        self.up(SL.VISION)
        self.up("request_server")
        self.host.kill_s = 0.8
        took, pids = {}, {}
        t = threading.Thread(target=lambda: self.mgr.stop_if_unused(self.V))
        t.start()
        time.sleep(0.2)
        t0 = time.time(); self.mgr.acquire("request_server", "a", "compile"); self.mgr.consumers(self.T); self.mgr.observe(self.T); took["other"] = time.time() - t0
        t0 = time.time(); self.mgr.acquire(SL.VISION, "b", "confirm"); took["same"] = time.time() - t0
        pids["after"] = self.up(SL.VISION)["pid"]
        t.join()
        self.assertLess(took["other"], 0.2, took)
        self.assertGreater(took["same"], 0.4, took)
        self.assertEqual((len(self.host.kills), self.host.procs[8081]["pid"], pids["after"] != self.host.kills[0]), (1, pids["after"], True))

    def test_cancel_while_loading_returns_after_the_runtime_is_gone(self):
        self.host.load_s = 30.0
        flag = {"at": time.time() + 0.3}
        with self.assertRaises(SL.SllmError) as cm:
            self.mgr.ensure_ready(SL.VISION, "confirm", "on_demand", cancel=lambda: time.time() > flag["at"], refresh=True)
        self.assertEqual((cm.exception.code, 8081 in self.host.procs, len(self.host.kills), self.mgr.consumers(self.V)["count"]), ("cancelled", False, 1, 0))
        self.host.load_s = 0.0
        self.assertEqual(self.up(SL.VISION)["state"], "ready")           # the next request starts it cleanly from scratch
        with self.assertRaises(SL.SllmError) as cm:                      # without cancel, it times out as before
            self.host.procs.clear(); self.host.load_s = 30.0
            self.mgr.ensure_ready(SL.VISION, "confirm", "on_demand", timeout=0.4, refresh=True)
        self.assertEqual(cm.exception.code, "timeout")

    def test_leftovers_are_adopted_only_when_the_server_that_started_them_is_dead(self):
        cfg = {"model": "/models/vision.gguf", "port": 8081}
        st = str(self.tmp / "vision_state.json")
        for owner, owner_pid, want in (("efantas:me", None, True),                 # started by me
                                       ("efantas:gone", dead_pid(), True),         # the starting server died — adopted
                                       ("efantas:alive", os.getppid(), False),     # used by another live server on the same PC — not touched
                                       ("efantas:old-script", None, False),        # no pid in the record (old startup script) — unknown, so not stopped
                                       ("manual", dead_pid(), False)):             # started by a person by hand
            self.host.procs.clear()
            self.host.spawn(cfg, st, owner, owner_pid)
            o = self.mgr.observe(self.V, refresh=True)
            self.assertEqual((o["managed"], self.mgr.stoppable(o)), (True, want), owner)
            self.assertEqual(self.mgr.stop(self.V).get("stopped", False), want, owner)
        self.host.procs.clear()                                           # the interpretation runtime is not adopted (adopt_orphans is off)
        self.host.spawn({"model": "/models/text.gguf", "port": 8080}, str(self.tmp / "text_state.json"), "efantas:gone", dead_pid())
        self.assertFalse(self.mgr.stoppable(self.mgr.observe(self.T, refresh=True)))

    def test_start_records_the_server_pid_only_for_adopting_runtimes(self):
        self.up(SL.VISION)
        self.up("request_server")
        self.assertEqual([(os.path.basename(s["model"]), s["owner_pid"]) for s in self.host.starts], [("vision.gguf", os.getpid()), ("text.gguf", None)])

    def test_another_program_on_the_port_is_named_with_that_port(self):
        self.host.spawn({"model": "x", "port": 8081}, str(self.tmp / "vision_state.json"), "-", llama=False)
        o = self.mgr.observe(self.V, refresh=True)
        self.assertEqual((o["state"], o["error"]["code"], "8081" in o["error"]["message"], o["error"]["detail"]["port"]), ("unavailable", "port_in_use", True, 8081))
        with self.assertRaises(SL.SllmError) as cm:
            self.up(SL.VISION)
        self.assertEqual((cm.exception.code, self.host.starts), ("port_in_use", []))
        e = cm.exception                                                 # even through observation → preparation task → re-raise, the text stays original and the id and values survive
        self.assertEqual((str(e), e.public()["message"]), (KO["Manager.test_another_program_on_the_port_is_named_with_that_port.1"],) * 2)
        self.assertEqual(i18n.resolve(e.public(msgs=True), "en")["message"], "Another program is using port 8081. Close that program.")
        self.assertEqual(i18n.resolve(e.public(msgs=True)), e.public())
        o = self.mgr.observe(self.V, refresh=True)                       # the shapes of observations (/api/sllm/status) · preparation task records (/api/sllm/jobs) stay as in the original code — no message ids in them
        jv = self.mgr.job(e.detail["job_id"])
        self.assertEqual((sorted(o["error"]), sorted(jv["error"]), [k for k in list(o) + list(jv) if k.startswith("_")]),
                         (["action", "code", "detail", "message"], ["action", "code", "message"], []))
        self.assertEqual(sorted(jv), ["cancel_requested", "error", "finished_at", "job_id", "launched", "purpose", "requested_by", "result", "runtime_id",
                                      "stage_message", "started_at", "state", "subscribers", "targets"])       # exactly the original keys
        json.dumps(jv)
        from tasks import confirm                                        # the confirmation task's reason: Korean stays as in the original code (reason + the runtime's text), and English also gets the runtime's text (port number) appended
        msg, src = confirm._job_error(e, "local_vlm")
        self.assertEqual((msg.text("ko"), src), (i18n.t("confirm.local_start.port_in_use", "ko") + KO["Manager.test_another_program_on_the_port_is_named_with_that_port.2"], None))
        self.assertEqual(msg.text("en"), i18n.t("confirm.local_start.port_in_use", "en") + " (Another program is using port 8081. Close that program.)")

    def test_a_job_keeps_the_keys_it_was_created_with(self):
        """No keys are added to a preparation task's dict after creation — another thread iterates that dict inside the lock (_job_view). Adding a key without the lock makes the iterating side
        fail with 'dictionary changed size during iteration' (when another program uses the port · ssh failure)."""
        self.host.spawn({"model": "x", "port": 8081}, str(self.tmp / "vision_state.json"), "-", llama=False)
        gate = threading.Event()
        self.host.on_observe = lambda port: gate.wait(10)               # the preparation task waits at its first observation — meanwhile, snapshot the keys from creation time
        j, _ = self.mgr.prepare(SL.VISION, "test")
        keys0 = set(self.mgr.jobs[j["job_id"]])
        self.host.on_observe = None
        gate.set()
        self.assertTrue(self.mgr.jobs[j["job_id"]]["_event"].wait(10))
        self.assertEqual((self.mgr.job(j["job_id"])["state"], set(self.mgr.jobs[j["job_id"]])), ("failed", keys0))

    def test_shutdown_can_abort_a_start_in_progress(self):
        self.host.load_s = 30.0
        j, _ = self.mgr.prepare(SL.VISION, "confirm")
        self.mgr.prepare(SL.VISION, "confirm")                           # even with one more request waiting on the same preparation
        for _ in range(100):
            if 8081 in self.host.procs:
                break
            time.sleep(0.02)
        self.assertTrue(self.mgr.abort_prepare(self.V, wait_s=5))
        self.assertEqual((self.mgr.job(j["job_id"])["state"], 8081 in self.host.procs), ("cancelled", False))
        self.assertFalse(self.mgr.abort_prepare(self.V))


class LoopbackOnly(unittest.TestCase):
    """Requests to this PC's llama-server do not follow the proxy environment variables (they carry image crops) — real post_chat · real requests, only the sending point is fake"""

    def test_what_counts_as_this_pc(self):
        import llm_router
        for url, ok in (("http://127.0.0.1:8081/v1/chat/completions", True), ("http://localhost:8080/v1", True), ("http://[::1]:8081/v1", True), ("HTTP://127.0.0.1:8081/", True),
                        ("http://evil.example\\@127.0.0.1:8081/v1", False), ("http://user:pw@127.0.0.1:8081/v1", False), ("http://127.0.0.1.evil.example/", False),
                        ("https://127.0.0.1:8081/v1", False), ("http://192.0.2.7:8081/v1", False), ("http://127.0.0.1 /x", False), (None, False), ("", False)):
            self.assertEqual(llm_router.is_loopback_url(url), ok, url)

    def test_local_requests_ignore_every_proxy_variable(self):
        import requests
        from requests.adapters import HTTPAdapter
        from requests.utils import select_proxy
        import llm_router
        seen, old = [], (HTTPAdapter.send, llm_router.record_usage, {k: os.environ.get(k) for k in list(os.environ) if k.lower().endswith("_proxy") or k == "LLM_ROUTING"})

        def fake_send(adapter, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
            seen.append(select_proxy(request.url, proxies))
            r = requests.Response()
            r.status_code, r._content, r.request, r.url = 200, b'{"choices":[{"message":{"content":"{}"}}]}', request, request.url
            return r
        HTTPAdapter.send, llm_router.record_usage = fake_send, lambda *a, **k: None
        try:
            for k in list(os.environ):
                if k.lower().endswith("_proxy"):
                    del os.environ[k]
            os.environ["LLM_ROUTING"] = "off"
            body = {"messages": [{"role": "user", "content": "x"}]}
            for env in ({"HTTP_PROXY": "http://proxy.invalid:3128"}, {"ALL_PROXY": "http://proxy.invalid:3128"}, {"all_proxy": "socks5://127.0.0.1:1080"},
                        {"http_proxy": "http://proxy.invalid:3128", "all_proxy": "http://proxy.invalid:3128"}):
                os.environ.update(env)
                del seen[:]
                llm_router.post_chat((KO["LoopbackOnly.test_local_requests_ignore_every_proxy_variable.1"], "http://127.0.0.1:8081/v1/chat/completions", None, "m"), dict(body), "vlm_verify", 5)
                self.assertEqual(seen, [None], env)
                for k in env:
                    del os.environ[k]
            os.environ["HTTPS_PROXY"] = "http://proxy.invalid:3128"       # requests going outside follow the environment's proxy as before
            del seen[:]
            llm_router.post_chat((KO["LoopbackOnly.test_local_requests_ignore_every_proxy_variable.2"], "https://api.example.com/v1/chat/completions", "k_fake_value", "m"), dict(body), "vlm_verify", 5)
            self.assertEqual(seen, ["http://proxy.invalid:3128"])
        finally:
            HTTPAdapter.send, llm_router.record_usage = old[0], old[1]
            for k in list(os.environ):
                if k.lower().endswith("_proxy") or k == "LLM_ROUTING":
                    del os.environ[k]
            os.environ.update({k: v for k, v in old[2].items() if v is not None})


class VisionSession(unittest.TestCase):
    """The ops server's LocalVlm.session (the section where a confirmation task holds the image runtime) — imports the server module in sample mode and attaches a fake host (no web server is started)"""

    KEYS = ("EFANTAS_HOME", "EFANTAS_CONFIG_DIR", "EFANTAS_LLM_MODELS", "EFANTAS_LLAMA_SERVER", "EFANTAS_VISION_MODEL", "EFANTAS_VISION_PORT",
            "EFANTAS_EXTRA_MODELS")                                    # sample mode puts the registry inside the sample root (server._sample_registry) — restored to the previous value at the end

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="vision_sess_"))
        cls.env = {k: os.environ.get(k) for k in cls.KEYS}
        home = cls.tmp / "home"
        (home / "ops").mkdir(parents=True); (home / "logs").mkdir(); (cls.tmp / "config").mkdir()
        fake = cls.tmp / "llama-server"
        fake.write_text("#!/bin/sh\nexit 0\n"); fake.chmod(0o755)
        os.environ.update(EFANTAS_HOME=str(home), EFANTAS_CONFIG_DIR=str(cls.tmp / "config"), EFANTAS_LLM_MODELS=str(cls.tmp / "models"), EFANTAS_LLAMA_SERVER=str(fake))
        os.environ.pop("EFANTAS_VISION_MODEL", None); os.environ.pop("EFANTAS_VISION_PORT", None)
        argv, sys.argv = sys.argv, ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
        sys.path.insert(0, str(HERE.parent / "ops_web"))
        try:
            import server
            server.build_config(sys.argv[1:])
        finally:
            sys.argv = argv
        cls.server = server
        if not str(server._cfg_mod().CONFIG_DIR).startswith(str(cls.tmp)):
            raise unittest.SkipTest(KO["VisionSession.setUpClass.1"])
        server.CFG.no_edge = False                       # opened only so the image runtime gets configured — the shell is the fake host below (no real commands go out)
        server._sllm_setup()
        cls.host = FakeHost()
        server.SLLM.shell = cls.host
        cls.V = f"pc:{server.VISION_PORT}"
        cat = server.LLMH.load_catalog()
        cls.models = {}
        for mid in ("qwen3.5-9b", "gemma-4-12b"):        # as if the main file and the image input file were downloaded (small fake files + verification markers)
            m = server.LLMH.get_model(cat, mid)
            d = server.LLMH.models_dir() / mid
            d.mkdir(parents=True)
            for name, sha in [(p["name"], p["sha256"]) for p in m["parts"]] + [(m["mmproj"]["name"], m["mmproj"]["sha256"])]:
                (d / name).write_bytes(b"gguf"); (d / (name + ".sha256")).write_text(sha)
            cls.models[mid] = m

    @classmethod
    def tearDownClass(cls):
        cls.server.CFG.no_edge = True
        for k, v in cls.env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        s = self.server
        self.host.procs.clear(); del self.host.kills[:]; del self.host.starts[:]
        self.host.load_s = self.host.kill_s = 0.0
        with s.SLLM.lock:
            s.SLLM.leases.clear(); s.SLLM.obs.clear(); s.SLLM.stopping.clear()
        Path(s.SLLM.runtimes[self.V].state_path).unlink(missing_ok=True)
        os.environ.pop("EFANTAS_VISION_MODEL", None)
        self._poll, SL.POLL_S = SL.POLL_S, 0.05

    def tearDown(self):
        SL.POLL_S = self._poll
        self.assertFalse(self.server._VISION_LOCK.locked())
        self.assertIsNone(self.server._VISION_PIN["id"])

    def test_it_asks_the_model_that_is_really_running_and_never_stops_one_in_use(self):
        s, V = self.server, self.server.LocalVlm
        self.assertEqual((V.status()["available"], V.status()["model"]), (True, "qwen3.5-9b"))        # the one with the highest measured value
        a = V.session("confirm")
        b = a.__enter__()
        self.assertEqual((b[3], b[2], b[1], os.path.basename(self.host.starts[-1]["model"])),
                         ("qwen3.5-9b", None, f"http://127.0.0.1:{s.VISION_PORT}/v1/chat/completions", self.models["qwen3.5-9b"]["file"]))
        os.environ["EFANTAS_VISION_MODEL"] = "gemma-4-12b"                                              # the chosen model changed — but a is using it
        self.assertEqual(V.status()["model"], "gemma-4-12b")
        with V.session("confirm") as b2:
            self.assertEqual((b2[3], self.host.kills, len(self.host.starts)), ("qwen3.5-9b", [], 1))    # not stopped; asks under the name of the running model
        a.__exit__(None, None, None)
        with V.session("confirm") as b3:                                                               # nothing uses it — stop it and restart with the chosen model
            self.assertEqual((b3[3], len(self.host.kills), os.path.basename(self.host.starts[-1]["model"])), ("gemma-4-12b", 1, self.models["gemma-4-12b"]["file"]))
            self.assertEqual(self.host.starts[-1]["owner_pid"], os.getpid())
        self.assertEqual(s.SLLM.consumers(self.V)["count"], 0)

    def test_cancel_is_heard_while_waiting_for_another_start(self):
        s, V = self.server, self.server.LocalVlm
        got, flag = {}, {"cancel": False}
        self.assertTrue(s._VISION_LOCK.acquire(timeout=1))                                              # as if another confirmation were starting a model
        try:
            def run():
                try:
                    with V.session("confirm", cancel=lambda: flag["cancel"]):
                        got["entered"] = True
                except s.SL.SllmError as e:
                    got["code"] = e.code
            t = threading.Thread(target=run)
            t.start()
            time.sleep(0.3)
            self.assertEqual((got, s.SLLM.consumers(self.V)["count"], s.SLLM.leases and all(v["waiting"] for v in s.SLLM.leases.values())), ({}, 1, True))
            flag["cancel"] = True
            t.join(3)
            self.assertEqual((got, self.host.starts, s.SLLM.consumers(self.V)["count"]), ({"code": "cancelled"}, [], 0))   # gives up without loading the model
        finally:
            s._VISION_LOCK.release()

    def test_a_runtime_it_cannot_vouch_for_is_not_asked(self):
        s, V = self.server, self.server.LocalVlm
        rt = s.SLLM.runtimes[self.V]
        m = self.models["qwen3.5-9b"]
        cfg = {"model": str(s.LLMH.model_path(m)), "port": s.VISION_PORT}                                # started by a person by hand — without the image input file
        self.host.spawn(cfg, rt.state_path, "manual")
        with self.assertRaises(s.SL.SllmError) as cm:
            V.session("confirm").__enter__()
        self.assertEqual((cm.exception.code, self.host.kills, s.SLLM.consumers(self.V)["count"]), ("start_failed", [], 0))   # neither stops it nor asks
        self.host.procs.clear()
        self.host.spawn({**cfg, "mmproj": str(s.LLMH.mmproj_path(m))}, rt.state_path, "manual")          # started by hand, but a listed model + image input file — used under that name
        os.environ["EFANTAS_VISION_MODEL"] = "gemma-4-12b"
        with V.session("confirm") as b:
            self.assertEqual((b[3], self.host.kills, self.host.starts), ("qwen3.5-9b", [], []))
        self.host.procs.clear(); Path(rt.state_path).unlink()
        self.host.spawn(cfg, rt.state_path, "-", llama=False)                                           # another program is using that port
        with self.assertRaises(s.SL.SllmError) as cm:
            V.session("confirm").__enter__()
        self.assertEqual((cm.exception.code, str(s.VISION_PORT) in str(cm.exception)), ("port_in_use", True))

    def test_model_files_are_protected_while_in_use_and_freed_when_idle(self):
        s, V = self.server, self.server.LocalVlm
        m = self.models["qwen3.5-9b"]
        with V.session("confirm"):
            paths = s._vision_active_paths()
            self.assertTrue({str(s.LLMH.model_path(m)), str(s.LLMH.mmproj_path(m))} <= paths, paths)
            self.assertEqual(self.host.kills, [])
        self.assertIn(s.VISION_PORT, self.host.procs)                                                   # confirmation finished — it stays up waiting for idle reclaim
        self.assertEqual((s._vision_active_paths(), len(self.host.kills), s.VISION_PORT in self.host.procs), (set(), 1, False))   # when deleting, stop it first

    def test_a_wall_clock_step_back_leaves_the_uptime_and_idle_time_counting(self):
        import asyncio
        server = self.server
        with mock.patch.object(server, "time", _Clock(step=-9 * 3600)):
            health = asyncio.run(server.api_health())
            status = server._sllm_status()
        self.assertGreaterEqual(health["uptime_s"], 0)
        idle = [r["idle_for_s"] for r in status["runtimes"].values() if r["idle_for_s"] is not None]
        self.assertTrue(idle)
        self.assertTrue(all(value >= 0 for value in idle), idle)

    def test_the_port_setting_is_guarded(self):
        s = self.server
        try:
            for raw, want in (("abc", 8081), ("8080", 8081), ("70000", 8081), ("80", 8081), ("", 8081), (" 8082 ", 8082), ("9000", 9000)):
                os.environ["EFANTAS_VISION_PORT"] = raw
                self.assertEqual(s._vision_port(), want, raw)
        finally:
            os.environ.pop("EFANTAS_VISION_PORT", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
