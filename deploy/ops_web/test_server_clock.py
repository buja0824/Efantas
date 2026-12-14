"""test_server_clock.py — the server's cache ages, waits and rate windows after a wall-clock step.
  python3 deploy/ops_web/test_server_clock.py
A wall-clock step (for example NTP correcting a hardware clock kept in local time, 9 hours here) stretches ages measured on
the wall clock by as much: a two-minute cache is kept for 9 hours, an hourly cap holds its entries as long, and a runner that
has gone is not noticed. The server measures them on the monotonic clock, summary periods on the boot clock (which also goes
on through a suspend), and the times it shows stay wall-clock. Runs in one process in sample mode: no port is opened and no
device is used (each device or model call is replaced by a stub).
"""
import asyncio
import contextlib
import json
import os
import shutil
import sys
import tempfile
import time
import threading
import unittest
from collections import OrderedDict
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
HOME = Path(tempfile.mkdtemp(prefix="efantas_server_clock_test_"))
HOME_BEFORE = os.environ.get("EFANTAS_HOME")
os.environ["EFANTAS_HOME"] = str(HOME); (HOME / "ops").mkdir(parents=True, exist_ok=True); (HOME / "logs").mkdir(exist_ok=True)
os.environ.setdefault("EFANTAS_NO_ENV_FILES", "1")      # does not read the real env files (which hold keys)
ARGV = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pc_tools"))

argv, sys.argv = sys.argv, ARGV                          # the server reads its options at import; unittest reads the real ones
try:
    import server  # noqa: E402
    server.build_config(ARGV[1:])
finally:
    sys.argv = argv
import llm_status  # noqa: E402
import safety_chat  # noqa: E402

STEP = -9 * 3600.0
SLEPT = 3 * 86400.0                                      # the PC was suspended for three days since it booted: the boot clock is ahead of the monotonic one


class _Clock:
    """The time module as server.py sees it: the wall clock stepped, the monotonic clock moved on, and the boot clock
    (time.clock_gettime(CLOCK_BOOTTIME)) moved on as much plus the time asleep."""

    def __init__(self, step: float, advance: float, asleep: float = SLEPT):
        self.step, self.advance, self.asleep = step, advance, asleep

    def time(self):
        return time.time() + self.step

    def monotonic(self):
        return time.monotonic() + self.advance

    def clock_gettime(self, clock):
        return time.clock_gettime(clock) + self.advance + (self.asleep if clock == getattr(time, "CLOCK_BOOTTIME", None) else 0.0)

    def __getattr__(self, name):
        return getattr(time, name)


def later(seconds: float):
    """The wall clock stepped back 9 hours, and `seconds` really gone by."""
    return mock.patch.object(server, "time", _Clock(STEP, seconds))


def woke(seconds: float, slept: float = 0.0):
    """`seconds` really gone by while awake and `slept` more while suspended: the wall clock (stepped back 9 hours) and the boot
    clock show both, the monotonic clock only the time awake."""
    return mock.patch.object(server, "time", _Clock(STEP + seconds + slept, seconds, SLEPT + slept))


class _Req:
    """A request as the handlers read it."""

    def __init__(self, payload=None, body: bytes = b"", headers: dict | None = None):
        self._payload, self._body, self.headers = payload, body, headers or {}

    async def json(self):
        return self._payload

    async def body(self):
        return self._body


class _Stop(BaseException):
    """Ends the summary loop after one pass."""


def _restored(alive: str) -> dict:
    """Restores a search as a server start does (alive: '0' the runner is not back yet, '1' it is running) — at boot, before NTP steps the clock."""
    qd = Path(tempfile.mkdtemp(prefix="clock_q_", dir=HOME))
    (qd / "query_clock.json").write_text(json.dumps(dict(server.SAMPLE_SPEC, query_id="clock")), encoding="utf-8")
    auto = json.dumps({"runner_args": f"--query {qd}/query_clock.npz --source 0 --run-id run_clock", "since": "2026-12-14 09:00:00"})
    with mock.patch.object(server, "QUERY_DIR", qd), mock.patch.object(server, "_broadcast", lambda *a, **k: None), \
            mock.patch.object(server.orch, "ssh", lambda host, cmd, timeout=60: alive + "\n" + auto):
        server._restore_search()
    return server.STATE["search"]


def _one_summary_pass(seconds: float, slept: float = 0.0) -> list:
    """One pass of the periodic summary loop, `seconds` after now (and `slept` more asleep) with the wall clock stepped back: the
    generations it would summarize."""
    clock, made, sleeps = _Clock(STEP + slept, seconds, SLEPT + slept), [], []

    def sleep(_s):
        sleeps.append(_s)
        if len(sleeps) > 1:
            raise _Stop
    clock.sleep = sleep
    with mock.patch.object(server, "time", clock), mock.patch.object(server.CFG, "no_edge", False), \
            mock.patch.object(server, "_make_summary", lambda gen, reason="timer": made.append(gen)):
        try:
            server._summary_loop()
        except _Stop:
            pass
    return made


def _stop_stubs():
    """A stop without a device: no runner is left, and no idle-model cleanup thread."""
    return [mock.patch.object(server.orch, "stop_remote_search", lambda host: []), mock.patch.object(server, "_sllm_after_search_end", lambda *a, **k: None)]


MON_KEYS = ("frame", "frame_ts", "frame_mono", "pipeline", "identity", "device", "device_mono", "runtime", "runtime_pending", "_fps_t")


def _quiet():
    """Stubs for what an alarm would start besides the alarm itself (a report, the device log sync, calibration) and for the broadcasts."""
    return [mock.patch.object(server, "_make_report", lambda *a, **k: None), mock.patch.object(server, "_calib_maybe_start", lambda: None),
            mock.patch.object(server, "_schedule_edge_sync", lambda *a, **k: None), mock.patch.object(server, "_broadcast", lambda *a, **k: None)]


class _Summaries:
    """The model call of a summary replaced: records how many alarms each call got; raises when a failure is queued. When release is
    set to an Event, the first call waits for it."""

    def __init__(self):
        self.asked, self.down, self.entered, self.release = [], [], threading.Event(), None

    def chat_text(self, backend, messages, purpose, timeout=None, gen=None):
        self.asked.append(json.loads(messages[1]["content"])["n_alarms"])
        first = len(self.asked) == 1
        self.entered.set()
        if self.release is not None and first:
            self.release.wait(10)
        if self.down:
            raise RuntimeError(self.down.pop())
        return "summary"

    def patches(self):
        return [mock.patch.object(server.CFG, "no_edge", False), mock.patch.object(server, "_backend_for", lambda profile: ("external", "http://192.0.2.1", "k", "m")),
                mock.patch.object(server.llm_router, "chat_text", self.chat_text), mock.patch.object(server.llm_router, "route", lambda b, p: b),
                mock.patch.object(safety_chat, "backend_kind", lambda b: "external"), mock.patch.object(llm_status, "record", lambda *a, **k: None)]


def _span_s(rec: dict) -> float:
    """A summary's period in seconds, from the 'from' and 'to' it shows."""
    return float(time.mktime(time.strptime(rec["to"], "%Y-%m-%d %H:%M:%S")) - time.mktime(time.strptime(rec["from"], "%Y-%m-%d %H:%M:%S")))


def _alarm(query_id: str, uid: str) -> dict:
    return asyncio.run(server.receive_event(_Req({"query_id": query_id, "camera": "c", "score": 0.9, "event_uid": uid})))


def _gone_checks(seconds_and_runner: list) -> list:
    """Device reports at the given times (seconds after now, the wall clock stepped back), each with or without a runner: the generations judged gone."""
    gone = []
    with mock.patch.object(server, "_on_runner_gone", lambda gen, rid: gone.append(gen)), mock.patch.object(server, "_broadcast", lambda *a, **k: None):
        for seconds, runner in seconds_and_runner:
            n = len(gone)
            with later(seconds):
                asyncio.run(server.monitor_device(_Req({"device": "clock", "runner": runner})))
            if (server.STATE["search"] or {}).get("gone_check"):   # a check was started on a thread of its own — wait for it while the stub is in place
                for _ in range(250):
                    if len(gone) > n:
                        break
                    time.sleep(0.02)
    return gone


class ServerClock(unittest.TestCase):
    def setUp(self):
        clock = mock.patch.object(server, "time", _Clock(0.0, 0.0))   # all along: the boot clock is SLEPT ahead of the monotonic one, so a stamp on the wrong one shows
        clock.start()
        self.addCleanup(clock.stop)
        self.saved = {"search": server.STATE["search"], "events": list(server.STATE["events"]), "runner": dict(server.RUNNER),
                      "ev_seq": server._EV_SEQ[0], "uids": OrderedDict(server.EVENT_UIDS), "crashes": dict(server.CRASHES),
                      "mon": {k: server.MON.get(k) for k in MON_KEYS}, "fps_hist": list(server.MON["fps_hist"])}

    def tearDown(self):
        server.DEV.update({"remote": None, "at": 0.0, "mono": None, "error": None, "ok_at": None})
        server.LLM_PROBE.update({"at": 0.0, "local": None, "external": None}); server._LLM_PROBE_MONO[0] = None
        server.INPUTS.update({"at": None, "data": None, "error": None})
        server.RT.update({"info": None, "at": 0.0, "mono": None, "error": None, "probing": False})
        for table in (server.PREVIEWS, server.REPORT_TIMES, server.SUMMARY_BOOT, server.SUMMARY_UPTO, server.CALIB, server._SUMMARY_LOCKS):
            table.clear()
        server.SUMMARIES.clear()
        server.STATE["search"] = self.saved["search"]; server.STATE["events"][:] = self.saved["events"]
        server.RUNNER.clear(); server.RUNNER.update(self.saved["runner"])
        server._EV_SEQ[0] = self.saved["ev_seq"]
        server.EVENT_UIDS.clear(); server.EVENT_UIDS.update(self.saved["uids"])
        server.CRASHES.clear(); server.CRASHES.update(self.saved["crashes"])
        server.MON.update(self.saved["mon"]); server.MON["cams"].pop("clock_cam", None)
        server.MON["fps_hist"].clear(); server.MON["fps_hist"].extend(self.saved["fps_hist"])
        if server.SLLM is not None:
            server.SLLM.release("search")

    def test_the_device_list_is_read_again_after_two_minutes(self):
        calls = []

        def list_engines(host):
            calls.append(host)
            return {"engines": [], "manifest": None}
        with mock.patch.object(server.orch, "list_engines", list_engines):
            asyncio.run(server.api_device(refresh=1))
            with later(60):
                asyncio.run(server.api_device())
            self.assertEqual(len(calls), 1, "kept within its two minutes")
            with later(121):
                asyncio.run(server.api_device())
                shown = server.DEV["at"]
        self.assertEqual(len(calls), 2, "read again once two minutes have really gone by")
        self.assertAlmostEqual(shown, time.time() + STEP, delta=30, msg="the attempt time it shows is the wall clock")

    def test_a_cache_eviction_makes_the_device_list_read_again(self):
        calls = []
        with mock.patch.object(server.orch, "list_engines", lambda host: (calls.append(host), {"engines": [], "manifest": None})[1]), \
                mock.patch.object(server.orch, "evict_cache", lambda host: "evicted"):
            asyncio.run(server.api_device(refresh=1))
            with later(5):
                self.assertTrue(asyncio.run(server.api_control(_Req({"action": "cache_evict"})))["ok"])
                asyncio.run(server.api_device())
        self.assertEqual(len(calls), 2, "an evicted cache is read again at once")

    def test_the_llm_probe_is_repeated_after_its_time_to_live(self):
        calls = []

        def probe(timeout=1.0):
            calls.append(timeout)
            return {"at": time.time(), "checked_at": "", "local": {"listening": False, "ready": False}, "external": {"configured": False}}
        with mock.patch.object(server, "_probe_llm", probe), mock.patch.object(server.CFG, "no_edge", False):
            asyncio.run(server._llm_probe_cached())
            with later(1):
                asyncio.run(server._llm_probe_cached())
            self.assertEqual(len(calls), 1, "kept within its time to live")
            with later(server.LLM_PROBE_TTL + 1):
                asyncio.run(server._llm_probe_cached())
            self.assertEqual(len(calls), 2, "probed again once its time to live has really gone by")
            with mock.patch.object(safety_chat, "reload_llm_settings", lambda: None), \
                    mock.patch.object(server, "select_backend", lambda local_only=False: server.BACKEND):
                server._llm_apply_reload()
            asyncio.run(server._llm_probe_cached())
        self.assertEqual(len(calls), 3, "probed again at once after the settings are reloaded")

    def test_the_input_list_is_read_again_after_its_time_to_live(self):
        first = server._device_inputs(refresh=True)
        self.assertFalse(first["cached"])
        with later(30):
            kept = server._device_inputs()
        self.assertTrue(kept["cached"])
        self.assertAlmostEqual(kept["cache_age_s"], 30.0, delta=1.0)
        with later(server.INPUTS_TTL + 1):
            again = server._device_inputs()
        self.assertFalse(again["cached"], "read again once its time to live has really gone by")

    def test_a_preview_expires_after_its_time_to_live(self):
        token = server._preview_put({"clock": "step"})
        with later(60):
            self.assertIsNotNone(server._preview_get(token))
        with later(server.PREVIEW_TTL + 1):
            self.assertIsNone(server._preview_get(token), "expired once its time to live has really gone by")

    def test_the_hourly_report_cap_frees_up_an_hour_later(self):
        with mock.patch.object(server, "REPORT_MAX_PER_HOUR", 2), server._lock:
            self.assertEqual([server._report_allowed("clock-run")[0] for _ in range(3)], [True, True, False])
            with later(3601):
                self.assertEqual(server._report_allowed("clock-run"), (True, None), "the hour has really gone by")

    def test_frames_keep_their_rate_and_their_4hz_limit(self):
        sent = []
        stats = json.dumps({"camera": "clock_cam", "fps": 9.5})

        def frame():
            asyncio.run(server.monitor_frame(_Req(body=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg", "x-efantas-stats": stats})))
        server.MON["cams"].pop("clock_cam", None); server.MON["fps_hist"].clear(); server.MON["_fps_t"] = 0.0
        with mock.patch.object(server, "_frame_event", asyncio.Event()), \
                mock.patch.object(server, "_broadcast", lambda kind, payload: sent.append(kind)):
            frame()
            with later(0.5):
                frame()
            with later(0.6):
                frame()                                           # a tenth of a second later: held back by the 4 Hz limit
            with later(2.5):
                frame()
                shown = server.MON["fps_hist"][-1]["t"]
            with later(5):
                monitor = asyncio.run(server.api_monitor())
                home = asyncio.run(server.api_home())
        self.assertAlmostEqual(monitor["cams"]["clock_cam"]["frame_age"], 2.5, delta=1.0, msg="the frame's age counts real time")
        self.assertAlmostEqual(monitor["frame_age"], 2.5, delta=1.0)
        self.assertAlmostEqual(home["cams"]["clock_cam"]["frame_age"], 2.5, delta=1.0)
        cam = server.MON["cams"].pop("clock_cam")
        self.assertEqual(sent.count("monitor"), 3, "a frame a quarter second or more after the last sent one sends its numbers")
        self.assertEqual(len(server.MON["fps_hist"]), 2, "the FPS history takes a sample every two seconds")
        self.assertIsNotNone(cam.get("rx_fps"), "the receive rate is measured")
        self.assertAlmostEqual(shown, time.time() + STEP, delta=30, msg="the sample's time is the wall clock")

    def test_a_restored_search_notices_its_runner_gone_once_the_grace_is_over(self):
        s = _restored("0")                                    # restored at boot; the runner is not back yet
        self.assertEqual(s.get("message_code"), "runner_restart_pending")
        public = server._search_public()
        self.assertFalse([k for k in public if k.startswith("_")], "the monotonic stamps are not shown")
        self.assertGreater(public.get("grace_until") or 0, 0, "the grace end shown is the wall clock")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S - 5, None)]), [], "within the grace the runner may still come back")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S + 1, None)]), [s["generation"]], "noticed once the grace has really gone by")

    def test_a_crash_has_its_grace_and_a_runner_back_ends_it(self):
        s = _restored("1")
        with mock.patch.object(server.orch, "read_exit_marker", lambda host: None), mock.patch.object(server, "_broadcast", lambda *a, **k: None):
            server._on_runner_gone(s["generation"], "run_clock")      # gone without an exit mark: a crash, the supervisor gets its grace
        self.assertEqual(s.get("message_code"), "runner_crashed_recovering")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S - 5, None)]), [], "within the crash grace")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S - 4, "search_inference.py (cam1)")]), [])
        self.assertEqual((s.get("grace_until"), s.get("_grace_mono"), s.get("message_code")), (0, None, "runner_restarted"), "the runner is back: the grace ends")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S - 3, None)]), [s["generation"]], "gone again after coming back: judged at once")

    def test_a_crash_whose_runner_stays_away_is_noticed_once_its_grace_is_over(self):
        s = _restored("1")
        with mock.patch.object(server.orch, "read_exit_marker", lambda host: None), mock.patch.object(server, "_broadcast", lambda *a, **k: None):
            server._on_runner_gone(s["generation"], "run_clock")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S - 5, None)]), [], "within the crash grace")
        self.assertEqual(_gone_checks([(server.RUNNER_GRACE_S + 1, None)]), [s["generation"]], "the grace ends when its time has really gone by")

    def test_a_revived_runner_has_its_grace(self):
        s = _restored("1")
        with mock.patch.object(server.CFG, "no_edge", False), mock.patch.object(server.orch, "is_local", lambda host: True), \
                mock.patch.object(server.orch, "restart_from_autostart", lambda host: "started"), \
                mock.patch.object(server, "_local_agent_start", lambda: None), mock.patch.object(server, "_broadcast", lambda *a, **k: None):
            self.assertEqual(server._local_supervise_once(), "started")
        self.assertEqual(s.get("message_code"), "runner_revived")
        self.assertEqual(_gone_checks([(55, None)]), [], "within the minute given to a revived runner")
        self.assertEqual(_gone_checks([(61, None)]), [s["generation"]])

    def test_a_search_started_now_is_not_judged_gone_within_twenty_seconds(self):
        qd, before = Path(tempfile.mkdtemp(prefix="clock_q_", dir=HOME)), server.RUNNER.get("run_id")
        with mock.patch.object(server, "QUERY_DIR", qd), mock.patch.object(server, "_broadcast", lambda *a, **k: None):
            gen = server._start_search("clock")
            for _ in range(200):                              # until the sample deploy has started its run
                if (server.STATE["search"] or {}).get("status") == "running" and server.RUNNER.get("run_id") != before:
                    break
                time.sleep(0.05)
            time.sleep(0.2)                                   # (its last steps after that)
        s = server.STATE["search"]
        self.assertEqual(s.get("status"), "running")
        self.assertAlmostEqual(s.get("_floor_boot") or 0, server._boot_clock(), delta=30, msg="the summary period starts on the boot clock")
        took = time.monotonic() - s.get("_deployed_mono", time.monotonic())   # the seconds the deploy itself took to come back
        self.assertEqual(_gone_checks([(15 - took, None)]), [], "fifteen seconds after the deploy")
        self.assertEqual(_gone_checks([(21 - took, None)]), [gen], "twenty-one seconds after it")

    def test_a_real_deploy_starts_the_summary_period(self):
        qd = Path(tempfile.mkdtemp(prefix="clock_q_", dir=HOME))
        spec = dict(server.SAMPLE_SPEC, query_id="clock_real")
        with server._lock:
            gen = server._bump_generation("start")
            server.STATE["search"] = {"request": "clock", "status": "deploying", "query_id": None, "deployed_at": None, "generation": gen,
                                      "command_id": None, "request_context": {}}
        stubs = {"QUERY_DIR": qd, "SLLM": None, "build_embeddings": lambda spec: {"text": server.np.zeros(1)}, "_attach_aux": lambda npz, spec: None,
                 "_config_rev": lambda manifest: "rev", "_note_runner_start": lambda *a, **k: None, "_run_start": lambda *a, **k: None,
                 "_sllm_after_runner": lambda *a, **k: None, "_broadcast": lambda *a, **k: None}
        with contextlib.ExitStack() as stack:
            for name, value in stubs.items():
                stack.enter_context(mock.patch.object(server, name, value))
            stack.enter_context(mock.patch.object(server.CFG, "no_edge", False))
            stack.enter_context(mock.patch.object(server.R, "load_manifest", lambda device: {}))
            stack.enter_context(mock.patch.object(server.orch, "scp", lambda *a, **k: None))
            stack.enter_context(mock.patch.object(server.orch, "start_remote_channels", lambda *a, **k: ["cam0"]))
            server._deploy("clock", None, gen, None, {"approved_spec": spec})     # the device's path, its remote steps stubbed
        self.assertEqual(server.STATE["search"].get("status"), "running", server.STATE["search"].get("message"))
        every = float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60
        self.assertEqual(_one_summary_pass(60), [], "the first period runs from the deploy")
        self.assertEqual(_one_summary_pass(every + 1), [gen])

    def test_the_summary_period_and_its_alarms(self):
        ahead = int((time.time() - STEP) * 1000)              # an alarm stored while the clock was 9 hours ahead, restored at start
        server._EV_SEQ[0] = ahead
        server.STATE["events"].insert(0, {"id": ahead, "query_id": "clock", "camera": "c"})
        s = _restored("1")
        gen, every = s["generation"], float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60
        self.assertEqual(_one_summary_pass(60), [], "not yet a period")
        self.assertEqual(_one_summary_pass(every + 1), [gen], "a period has really gone by")
        asked, down = [], []

        def chat_text(backend, messages, purpose, timeout=None, gen=None):
            asked.append(json.loads(messages[1]["content"])["n_alarms"])
            if down:
                raise RuntimeError(down.pop())
            return "summary"
        with mock.patch.object(server, "_make_report", lambda *a, **k: None), mock.patch.object(server, "_calib_maybe_start", lambda: None), \
                mock.patch.object(server, "_schedule_edge_sync", lambda *a, **k: None), mock.patch.object(server, "_broadcast", lambda *a, **k: None), \
                mock.patch.object(server.CFG, "no_edge", False), mock.patch.object(server, "_backend_for", lambda profile: ("external", "http://192.0.2.1", "k", "m")), \
                mock.patch.object(server.llm_router, "chat_text", chat_text), mock.patch.object(server.llm_router, "route", lambda b, p: b), \
                mock.patch.object(safety_chat, "backend_kind", lambda b: "external"), mock.patch.object(llm_status, "record", lambda *a, **k: None):
            with later(60):
                for n in range(3):                                # alarms received after the step
                    asyncio.run(server.receive_event(_Req({"query_id": s["query_id"], "camera": "c", "score": 0.9, "event_uid": f"clock-{n}"})))
                first = server._make_summary(gen, "manual")
            with later(120):
                asyncio.run(server.receive_event(_Req({"query_id": s["query_id"], "camera": "c", "score": 0.9, "event_uid": "clock-3"})))
                down.append("the model is down")
                failed = server._make_summary(gen, "manual")
                second = server._make_summary(gen, "manual")
                none_new = server._make_summary(gen, "manual")
        self.assertEqual(asked, [3, 1, 1], "each summary takes in the alarms since the last one, not those from before the restore; a failed one is retried with its alarms")
        self.assertTrue(first and failed is None and second and none_new is None)
        span = [time.mktime(time.strptime(first[k], "%Y-%m-%d %H:%M:%S")) for k in ("from", "to")]
        self.assertAlmostEqual(span[1] - span[0], 60, delta=5, msg="the first period runs from the search's start, as the stepped clock reads it")

    def test_the_period_runs_from_the_last_summary_and_a_failure_is_retried_at_once(self):
        s = _restored("1")
        gen, every, model = s["generation"], float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60, _Summaries()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with later(every + 1):
                _alarm(s["query_id"], "clock-p1")
                self.assertTrue(server._make_summary(gen))
        self.assertEqual(_one_summary_pass(every + 60), [], "a period now runs from that summary")
        self.assertEqual(_one_summary_pass(2 * every + 2), [gen])
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with later(2 * every + 2):
                _alarm(s["query_id"], "clock-p2")
                model.down.append("the model is down")
                self.assertIsNone(server._make_summary(gen))
        self.assertEqual(_one_summary_pass(2 * every + 32), [gen], "a failed summary is tried again at the next pass")
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with later(2 * every + 32):
                again = server._make_summary(gen)
        span = [time.mktime(time.strptime(again[k], "%Y-%m-%d %H:%M:%S")) for k in ("from", "to")]
        self.assertAlmostEqual(span[1] - span[0], every + 31, delta=5, msg="a later period runs from the last summary made, not from the search's start")

    def test_a_runner_restart_does_not_move_the_summary_period(self):
        s = _restored("1")
        gen, every, model = s["generation"], float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60, _Summaries()
        s["_deployed_mono"] += 100                            # a restart 100 s in (a changed policy, edge prompt or aux mode) stamps the deploy again
        self.assertEqual(_one_summary_pass(every + 1), [gen], "the period still runs from the search's start")
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with later(every + 1):
                _alarm(s["query_id"], "clock-r1")
                first = server._make_summary(gen)
        span = [time.mktime(time.strptime(first[k], "%Y-%m-%d %H:%M:%S")) for k in ("from", "to")]
        self.assertAlmostEqual(span[1] - span[0], every + 1, delta=5, msg="and the first summary covers it from there")

    @unittest.skipUnless(hasattr(time, "CLOCK_BOOTTIME"), "needs a clock that goes on through a suspend")
    def test_a_summary_period_counts_the_time_asleep(self):
        s = _restored("1")
        gen, every, model = s["generation"], float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60, _Summaries()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with woke(60):
                _alarm(s["query_id"], "clock-z1")
                first = server._make_summary(gen)
        self.assertEqual(_one_summary_pass(90, slept=2 * every), [gen], "after a suspend longer than the period, the summary is due at once")
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with woke(90, slept=2 * every):
                _alarm(s["query_id"], "clock-z2")
                second = server._make_summary(gen)
        at = lambda rec, key: time.mktime(time.strptime(rec[key], "%Y-%m-%d %H:%M:%S"))   # noqa: E731
        self.assertAlmostEqual(at(second, "from"), at(first, "to"), delta=2, msg="the period after a suspend starts where the one before ended")
        self.assertAlmostEqual(at(second, "to") - at(second, "from"), 30 + 2 * every, delta=3, msg="and covers the time asleep")

    def test_two_summaries_at_once_take_each_alarm_once(self):
        s = _restored("1")
        gen, model = s["generation"], _Summaries()
        model.release = threading.Event()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            with later(60):
                _alarm(s["query_id"], "clock-c1"); _alarm(s["query_id"], "clock-c2")
            first = threading.Thread(target=server._make_summary, args=(gen,))
            first.start()
            self.assertTrue(model.entered.wait(10))           # the timer's summary waits for its model with alarms 1-2
            with later(61):
                _alarm(s["query_id"], "clock-c3")
            second = threading.Thread(target=server._make_summary, args=(gen, "manual"))
            second.start()
            time.sleep(0.3)                                   # a manual one asked meanwhile
            model.down.append("the model is down")            # the first fails and puts its alarms back
            model.release.set()
            first.join(10); second.join(10)
        self.assertEqual(model.asked, [2, 3], "the second waits for the first, then takes all three")

    def test_a_manual_summary_does_not_wait_out_one_being_made(self):
        s = _restored("1")
        gen, model = s["generation"], _Summaries()
        model.release = threading.Event()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            stack.enter_context(mock.patch.object(server, "SUMMARY_MANUAL_WAIT_S", 0.2))
            with later(60):
                _alarm(s["query_id"], "clock-m1")
            timer = threading.Thread(target=server._make_summary, args=(gen,))
            timer.start()
            self.assertTrue(model.entered.wait(10))           # the timer's summary waits for its model
            asked = time.monotonic()
            try:
                busy = asyncio.run(server.api_summary_now())
                waited = time.monotonic() - asked
            finally:
                model.release.set(); timer.join(10)
            none_new = asyncio.run(server.api_summary_now())
            with later(62):
                _alarm(s["query_id"], "clock-m2")
            after = asyncio.run(server.api_summary_now())
        self.assertGreaterEqual(waited, 0.19, "it waits its short while first")
        self.assertLess(waited, 5, "answered after its short wait, not after the model call being made")
        self.assertEqual((busy["ok"], busy.get("busy"), busy["summary"], busy["why"]),
                         (False, True, None, server._i18n.t("server.api_summary_now.why_busy")))
        self.assertEqual((none_new["ok"], none_new.get("busy")), (False, None), "once it is done a request runs: no alarms since that summary")
        self.assertEqual((after["ok"], after["summary"]["reason"], after["summary"]["n_events"]), (True, "manual", 1))
        self.assertEqual(model.asked, [1, 1], "the timer's summary, then the manual one; the busy answer called no model")
        self.assertFalse(server._summary_lock(gen).locked(), "the lock is free after a manual summary")

    def test_an_earlier_searchs_summary_does_not_hold_up_the_current_one(self):
        old = _restored("1")
        model = _Summaries()
        model.release = threading.Event()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            stack.enter_context(mock.patch.object(server, "SUMMARY_MANUAL_WAIT_S", 0.2))
            with later(60):
                _alarm(old["query_id"], "clock-g1")
            timer = threading.Thread(target=server._make_summary, args=(old["generation"],))
            timer.start()
            self.assertTrue(model.entered.wait(10))           # the earlier search's summary waits for its model
            try:
                with server._lock:
                    server._bump_generation("start")
                new = _restored("1")                          # a new search meanwhile, with an alarm of its own
                with later(61):
                    _alarm(new["query_id"], "clock-g2")
                answer = asyncio.run(server.api_summary_now())
            finally:
                model.release.set(); timer.join(10)
        self.assertNotEqual(new["generation"], old["generation"])
        self.assertTrue(answer["ok"], answer)
        self.assertEqual((answer["summary"]["generation"], answer["summary"]["n_events"]), (new["generation"], 1), "the current search's alarm")
        self.assertEqual(model.asked, [1, 1])

    def test_a_manual_summary_that_fails_after_taking_the_lock_frees_it(self):
        s = _restored("1")
        gen, model, failed = s["generation"], _Summaries(), []

        def broadcast(kind, data):
            if kind == "summary" and not failed:
                failed.append(kind)
                raise RuntimeError("the broadcast failed")
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches():
                stack.enter_context(p)
            stack.enter_context(mock.patch.object(server, "_broadcast", broadcast))
            with later(60):
                _alarm(s["query_id"], "clock-f1")
            with self.assertRaises(RuntimeError):
                server._manual_summary(gen)
            self.assertFalse(server._summary_lock(gen).locked(), "an error after the lock was taken does not keep it")
            with later(61):
                _alarm(s["query_id"], "clock-f2")
            self.assertTrue(server._make_summary(gen), "and the next summary runs")

    def test_summary_locks_are_kept_per_search_and_dropped_when_free(self):
        gen = _restored("1")["generation"]
        mine = server._summary_lock(gen)
        old = server._summary_lock(gen - 1)                   # a summary of an earlier search asks for its lock
        self.assertIsNot(old, mine)
        self.assertIs(server._summary_lock(gen), mine, "the current search's lock stays the one handed out, held or not")
        self.assertNotIn(gen - 1, server._SUMMARY_LOCKS, "an earlier search's free lock is dropped")
        old = server._summary_lock(gen - 1)
        with old:                                             # an earlier search's summary still being made
            server._summary_lock(gen)
            self.assertIs(server._SUMMARY_LOCKS.get(gen - 1), old, "a held lock is kept")

    def test_a_stopped_search_keeps_its_place_in_the_alarms(self):
        s = _restored("1")
        gen, every, model = s["generation"], float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60, _Summaries()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches() + _stop_stubs():
                stack.enter_context(p)
            with later(60):
                _alarm(s["query_id"], "clock-k1"); _alarm(s["query_id"], "clock-k2")
                self.assertTrue(server._make_summary(gen))
                self.assertTrue(asyncio.run(server.api_stop())["ok"])
            stopped = s["generation"]
            s["status"] = "running"                           # restarted in place, as a changed edge prompt or report policy does
            self.assertEqual(_one_summary_pass(every + 30), [], "the period runs from the last summary, not from the search's start")
            self.assertEqual(_one_summary_pass(every + 61), [stopped])
            with later(every + 61):
                none_new = asyncio.run(server.api_summary_now())
                _alarm(s["query_id"], "clock-k3")
                after = server._make_summary(stopped)
        self.assertNotEqual(stopped, gen, "a stop gives the search a new generation")
        self.assertEqual((none_new["ok"], none_new.get("busy")), (False, None), "a manual summary after the stop: nothing new since the last one")
        self.assertEqual(after and after["n_events"], 1, "only the alarm after the restart")
        self.assertEqual(model.asked, [2, 1])

    def test_a_summary_that_fails_after_a_stop_puts_back_the_place_the_stop_carried_over(self):
        s = _restored("1")
        gen, every, model = s["generation"], float(server._search_opt("summary_every_min", server.SUMMARY_EVERY_MIN)) * 60, _Summaries()
        model.release = threading.Event()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches() + _stop_stubs():
                stack.enter_context(p)
            with later(60):                                   # a minute in, so that summary's stamp is not the search's start
                _alarm(s["query_id"], "clock-u1"); _alarm(s["query_id"], "clock-u2")
                timer = threading.Thread(target=server._make_summary, args=(gen,))
                timer.start()
                self.assertTrue(model.entered.wait(10))       # the timer's summary waits for its model with both alarms
            try:
                self.assertTrue(asyncio.run(server.api_stop())["ok"])   # stopped meanwhile: the stop carries over the place that summary took
            finally:
                model.down.append("the model is down")        # and then that summary fails
                model.release.set(); timer.join(10)
            stopped = s["generation"]
            s["status"] = "running"                           # restarted in place
            self.assertEqual(_one_summary_pass(every - 10), [], "not due before a period from the search's start")
            self.assertEqual(_one_summary_pass(every + 1), [stopped], "due a period after the search's start, not after the failed summary")
            with later(90):
                again = server._make_summary(stopped, "manual")
        self.assertNotEqual(stopped, gen)
        self.assertEqual(again and again["n_events"], 2, "the stopped search's next summary takes the alarms the failed one put back")
        self.assertAlmostEqual(_span_s(again), 90, delta=3, msg="and its period runs from the search's start")
        self.assertEqual(model.asked, [2, 2])

    def _a_summary_from_before_the_stop(self, fails: bool):
        """A summary of the search waits for its model when the search is stopped; a manual and a timer summary of the stopped search
        are asked meanwhile; then the first one ends (fails or not). Returns what the stopped search's two summaries did."""
        s = _restored("1")
        gen, model = s["generation"], _Summaries()
        model.release = threading.Event()
        with contextlib.ExitStack() as stack:
            for p in _quiet() + model.patches() + _stop_stubs():
                stack.enter_context(p)
            stack.enter_context(mock.patch.object(server, "SUMMARY_MANUAL_WAIT_S", 0.2))
            with later(60):
                _alarm(s["query_id"], "clock-b1"); _alarm(s["query_id"], "clock-b2")
                first = threading.Thread(target=server._make_summary, args=(gen,))
                first.start()
                self.assertTrue(model.entered.wait(10))       # it waits for its model with alarms 1-2
            done = {}
            try:
                with later(61):
                    _alarm(s["query_id"], "clock-b3")
                    self.assertTrue(asyncio.run(server.api_stop())["ok"])
                    stopped = s["generation"]
                    manual = asyncio.run(server.api_summary_now())
                    timer = threading.Thread(target=lambda: done.update(rec=server._make_summary(stopped)))
                    timer.start()
                    time.sleep(0.3)
                    asked_meanwhile = list(model.asked)
            finally:
                if fails:
                    model.down.append("the model is down")
                model.release.set(); first.join(10)
            timer.join(10)
        self.assertNotEqual(stopped, gen)
        self.assertEqual((manual["ok"], manual.get("busy")), (False, True), "a manual summary of the stopped search says one is being made")
        self.assertEqual(asked_meanwhile, [2], "and the timer's waits for it: they take from the same place in the alarms")
        return done.get("rec"), model.asked

    def test_a_summary_of_the_stopped_search_waits_for_one_from_before_the_stop_that_fails(self):
        rec, asked = self._a_summary_from_before_the_stop(fails=True)
        self.assertEqual(rec and rec["n_events"], 3, "then it takes the alarms the failed one put back and the one after it")
        self.assertEqual(asked, [2, 3])

    def test_a_summary_of_the_stopped_search_waits_for_one_from_before_the_stop_that_is_made(self):
        rec, asked = self._a_summary_from_before_the_stop(fails=False)
        self.assertEqual(rec and rec["n_events"], 1, "then it takes only the alarm after that summary")
        self.assertEqual(asked, [2, 1])

    def test_new_alarm_ids_continue_after_the_restored_ones(self):
        ahead = int((time.time() - STEP) * 1000)              # alarms stored while the clock was 9 hours ahead
        lines = [{"id": ahead - 5, "query_id": "old"}, {"query_id": "without an id"}, {"id": True, "query_id": "a bool id"},
                 {"id": ahead, "query_id": "old", "event_uid": "clock-restored"}]
        server.EVENTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        server.EVENTS_FILE.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
        try:
            server._EV_SEQ[0] = 0
            server._restore_events()
        finally:
            server.EVENTS_FILE.unlink()
        self.assertEqual(server._EV_SEQ[0], ahead)
        with contextlib.ExitStack() as stack:
            for p in _quiet():
                stack.enter_context(p)
            self.assertGreater(_alarm("old", "clock-after-restart")["id"], ahead, "a new alarm comes after the restored ones")

    def test_a_server_start_restores_the_stored_alarms(self):
        calls, saved = [], (server.LOOP, server._frame_event, server.oplog.on_write)
        idle = ("_summary_loop", "_start_agent", "_sllm_reaper_loop", "_local_supervisor_loop", "_sllm_on_connect", "_edge_sync_loop",
                "_monitor_loop", "_restore_search", "_wf_load_all")

        async def serve():
            async with server._lifespan(server.app):
                calls.append("serving")
        try:
            with contextlib.ExitStack() as stack:
                for name in idle:                             # the start's threads and other restores do nothing here
                    stack.enter_context(mock.patch.object(server, name, lambda *a, **k: None))
                stack.enter_context(mock.patch.object(server, "_restore_events", lambda: (time.sleep(0.2), calls.append("restored"))))   # slow, so one run in the background would come after
                stack.enter_context(mock.patch.object(server.R, "seed_defaults", lambda: []))
                stack.enter_context(mock.patch.object(server.llm_router, "set_ledger_path", lambda path: None))
                stack.enter_context(mock.patch.object(server.llm_router, "load_ledger", lambda: None))
                asyncio.run(serve())
        finally:
            server.LOOP, server._frame_event, server.oplog.on_write = saved
        self.assertEqual(calls, ["restored", "serving"], "the stored alarms and the id seed are back before the server takes requests")

    def test_a_quiet_device_is_not_online_for_hours(self):
        with mock.patch.object(server, "_broadcast", lambda *a, **k: None):
            asyncio.run(server.monitor_device(_Req({"device": "clock", "temp_gpu": 41.0, "runner": None})))
        with mock.patch.object(server.CFG, "no_edge", False), mock.patch.object(server, "_runtime_probe", lambda: None):
            with later(10):
                online = asyncio.run(server.api_runtime())["runtime"]
                observed = server._observed_now()
                home = asyncio.run(server.api_home())
                config = asyncio.run(server.api_device_config())["applied"]
            with later(61):
                offline = asyncio.run(server.api_runtime())["runtime"]
            with later(121):
                unobserved = server._observed_now()
                unknown = asyncio.run(server.api_device_config())["applied"]
        self.assertEqual((online["status"], offline["status"]), ("online", "offline"), "online, then offline once a minute has really gone by")
        self.assertAlmostEqual(online["agent_age_s"], 10, delta=1)
        self.assertAlmostEqual(home["device_age"], 10, delta=1)
        self.assertEqual(observed.get("tj_c"), 41.0)
        self.assertNotIn("tj_c", unobserved, "an observation two minutes old is not shown as current")
        self.assertEqual((config["runner_state"], unknown["runner_state"]), ("stopped", "unknown"), "the configuration view's runner state ages the same way")

    def test_the_runtime_stats_count_real_time(self):
        server.RUNNER["run_id"] = "clock-run"
        server._run_write({"run_id": "clock-run", "status": "running"})
        self.addCleanup(server._run_path("clock-run").unlink, missing_ok=True)
        layers = [{"name": "detector", "load_state": "loaded"}]
        stats = {"camera": "clock_cam", "run_id": "clock-run", "layer_stats": {"detector": {"calls": 1, "calls_window": 1, "last_called_at": time.time()}}}
        with mock.patch.object(server, "_frame_event", asyncio.Event()), mock.patch.object(server, "_broadcast", lambda *a, **k: None):
            self.assertTrue(asyncio.run(server.monitor_runtime(_Req({"run_id": "clock-run", "layers": layers})))["current"])
            asyncio.run(server.monitor_frame(_Req(body=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg", "x-efantas-stats": json.dumps(stats)})))
        with later(5):
            fresh = server._runtime_view()
        with later(server.RUNTIME_TTL + 1):
            old = server._runtime_view()
        self.assertTrue(fresh["stats_fresh"])
        self.assertAlmostEqual(fresh["observed_age_s"], 5, delta=1)
        self.assertNotIn("_observed_mono", fresh)
        stored = server._run_read("clock-run")["runtime"]
        self.assertEqual([k for k in stored if k.startswith("_") or k == "observed_at"], [], "the run record keeps no clock stamps")
        self.assertFalse(old["stats_fresh"], "stats older than their time to live are not current")

    def test_calibration_waits_for_its_late_start(self):
        s = _restored("1")
        server.STATE["events"][:0] = [{"id": server._EV_SEQ[0] + 1 + n, "query_id": s["query_id"], "evidence": {"jpeg": "x"}}
                                      for n in range(server.CALIB_MIN_EVENTS_LATE)]
        with mock.patch.object(server.CFG, "no_edge", False), mock.patch.object(server, "_backend_for", lambda profile: None):
            with later(10):
                server._calib_maybe_start()
            self.assertNotIn(s["generation"], server.CALIB, "too few alarms, too early")
            with later(server.CALIB_LATE_S + 1):
                server._calib_maybe_start()
        self.assertEqual((server.CALIB.get(s["generation"]) or {}).get("status"), "skipped", "considered once its late start has really come")


def tearDownModule():
    shutil.rmtree(HOME, ignore_errors=True)
    if HOME_BEFORE is None:
        os.environ.pop("EFANTAS_HOME", None)
    else:
        os.environ["EFANTAS_HOME"] = HOME_BEFORE


if __name__ == "__main__":
    unittest.main()
