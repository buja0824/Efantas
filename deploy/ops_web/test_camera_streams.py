"""test_camera_streams.py — the analysis server hands its camera-node streams to the common task API's live sessions.
  python3 deploy/ops_web/test_camera_streams.py
In the same process with FastAPI TestClient — no port is opened, no device or network is used (search start and runner stop are replaced by stubs). Checks the wiring
(_tasks() registers the provider) and what the provider passes on: name · alive · the received .sdp (for the session helper only) · size · fps · start time · whether
device search receives it (read from the search's own inputs, as real paths) — never the device's user@host or remote folder. Also that device search refuses a stream a
live session holds however it is named — source_id, a raw .sdp path, the current setting, refine — and re-checks under the claim it shares with session starts
(one RTP port has one receiver).
"""
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
home = Path(tempfile.mkdtemp(prefix="efantas_streams_test_"))
os.environ["EFANTAS_HOME"] = str(home); (home / "ops").mkdir(parents=True, exist_ok=True); (home / "logs").mkdir(exist_ok=True)
os.environ.setdefault("EFANTAS_NO_ENV_FILES", "1")      # does not read the real env files (which hold keys)
sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pc_tools"))

import server  # noqa: E402
server.build_config(sys.argv[1:])
from fastapi.testclient import TestClient  # noqa: E402
from tasks import sessions  # noqa: E402

fails = []


def check(ok, name, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" — {got}"))
    if not ok:
        fails.append(name)


try:
    sdp = home / "streams" / "cam.sdp"
    sdp.parent.mkdir()
    sdp.write_text("v=0\n")
    server.STREAMS.clear()
    server.STREAMS["cam"] = {"name": "cam", "host": "tester@192.0.2.10", "device": "/dev/video0", "size": "640x480", "fps": 30, "port": 5004, "to": "192.0.2.1",
                             "sdp_path": str(sdp), "source_id": "stream:cam", "started_at": "2026-11-04 15:00:00", "alive": True, "remote_dir": "~/projects/streamdir"}
    rows = server._streams_for_sessions()
    check(rows == [{"name": "cam", "alive": True, "sdp_path": str(sdp), "size": "640x480", "fps": 30, "started_at": "2026-11-04 15:00:00", "in_use_by_search": False}],
          "the provider passes name · alive · .sdp · size · fps · start time — not user@host, the device or the remote folder", rows)
    keep = (server.STATE.get("search"), server.CFG.source)
    try:
        server.STATE["search"], server.CFG.source = {"status": "running"}, str(sdp)
        check(server._streams_for_sessions()[0]["in_use_by_search"] is True, "a stream device search receives is marked in use")
        server.STATE["search"] = {"status": "stopped"}
        check(server._streams_for_sessions()[0]["in_use_by_search"] is False, "a stopped search no longer holds it")
    finally:
        server.STATE["search"], server.CFG.source = keep
    svc = server._tasks()
    check(sessions._stream_provider is server._streams_for_sessions, "_tasks() registers the provider with the live sessions")
    with TestClient(server.app) as c:
        real_cameras = sessions.cameras                                # a host with a webcam lists its own /dev/video0 under camera devices — that is not a stream detail,
        sessions.cameras = lambda: [{"device": 0, "path": "/dev/video0", "name": "host webcam"}]   # so the check below reads the stream entries only (same result with or without one)
        try:
            r = c.get("/api/v1/sessions/sources", headers={"Accept-Language": "en"})
        finally:
            sessions.cameras = real_cameras
        text = r.text
        body = ((r.json().get("data") or r.json()) or {}) if r.status_code == 200 else {}
        items = (body.get("streams") or {}).get("items") if r.status_code == 200 else None
        check(r.status_code == 200 and [i.get("source_id") for i in items or []] == ["stream:cam"], "the stream is listed by its source_id", (r.status_code, text[:300]))
        streams = json.dumps(body.get("streams"), ensure_ascii=False)
        check(r.status_code == 200 and all(x not in streams for x in ("192.0.2.10", "tester@", str(sdp), "streamdir", "/dev/video0")),
              "no device address, .sdp path or remote folder in the stream entries", streams[:400])
        check(any(d.get("path") == "/dev/video0" for d in (body.get("camera") or {}).get("devices") or []),
              "the host's own camera is listed apart, under camera devices", json.dumps(body.get("camera"))[:300])
        caps = c.get("/api/v1/capabilities").json()
        caps = caps.get("data", caps)
        check((caps.get("sessions") or {}).get("camera_streams", {}).get("source") == {"device": "stream:<name>"}, "the capability list says camera streams are supported",
              json.dumps(caps.get("sessions"))[:300])
    keep = (server.STATE.get("search"), server.CFG.source, server.orch.JETSON_DIR)
    try:                                                               # what device search receives, read from the search itself and compared as real paths
        server.orch.JETSON_DIR = str(home)
        link = home / "rt_link"
        link.symlink_to(home, target_is_directory=True)
        server.CFG.source = "0"
        for st, what in (({"status": "running", "channels": [{"id": "cam1", "source": str(link / "streams" / "cam.sdp"), "kind": "file", "loop": False}]},
                          "a search restored after a restart, through a linked runtime folder"),
                         ({"status": "deploying", "request_context": {"options": {"source": str(sdp)}}}, "a search still deploying (source fixed at acceptance)"),
                         ({"status": "running", "channels": [{"id": "cam1", "source": "streams/cam.sdp", "kind": "file", "loop": False}]},
                          "a path relative to the runtime folder")):
            server.STATE["search"] = st
            check(server._streams_for_sessions()[0]["in_use_by_search"] is True, f"in use by search: {what}")
        server.STATE["search"] = {"status": "running", "channels": [{"id": "cam1", "source": "0", "kind": "camera", "loop": False}]}
        check(server._streams_for_sessions()[0]["in_use_by_search"] is False, "a search on another input does not hold the stream")
    finally:
        server.STATE["search"], server.CFG.source, server.orch.JETSON_DIR = keep
    import subprocess as _sp
    procs = []

    def fake_session(sid, helper="live", used=None, state="active"):
        """A session record on stream:cam as SessionManager.start puts it in — with a helper that is alive, already gone, or none (its stop is under way)"""
        own = home / "sessions" / sid                                    # its own buffer folder — a stop deletes it
        own.mkdir(parents=True, exist_ok=True)
        svc.sessions.recs[sid] = {"session_id": sid, "kind": "camera", "state": state, "source": {"device": "stream:cam"}, "label": "x", "fps": 5, "buffer_s": 5,
                                  "created_at": "x", "_t0": time.time(), "_used": time.time() if used is None else used, "_dir": str(own)}
        if helper in ("live", "gone"):
            p = _sp.Popen([sys.executable, "-c", "import time; time.sleep(120)" if helper == "live" else "pass"], start_new_session=True)
            if helper == "gone":
                p.wait(timeout=10)
            procs.append(p)
            svc.sessions.procs[sid] = p

    def drop(sid):
        svc.sessions.recs.pop(sid, None)
        p = svc.sessions.procs.pop(sid, None)
        if p is not None and p.poll() is None:
            p.kill()
    fake_session("sess_fake")
    started, stopped = [], []
    keep = (server.STATE.get("search"), server.CFG.source, server._start_search, server.orch.stop_remote_search, server._resolve_source_id, server.orch.JETSON_DIR)
    try:
        server.orch.JETSON_DIR = str(home)                                 # the runtime folder of these tests: <home>/streams/cam.sdp
        import threading as _th0
        held_lock = _th0.Event()

        def hold_manager_lock():                                           # a stop waiting for its helper holds the manager lock — device search must not wait for it
            with svc.sessions.lock:
                held_lock.set()
                time.sleep(2.0)
        _th0.Thread(target=hold_manager_lock, daemon=True).start()
        held_lock.wait(5)
        t0 = time.time()
        answer = server._stream_hold("stream:cam")
        check(answer == "held" and time.time() - t0 < 0.5, "a session holding the stream is seen without waiting for the session manager's lock", (answer, time.time() - t0))
        check(server._stream_held_by_session("stream:cam") is True and server._stream_held_by_session("stream:other") is False,
              "a live session holding the stream is seen by device search")
        server._start_search = lambda *a, **k: started.append(a) or 0      # nothing is deployed and nothing reaches a device even if a refusal were missing
        server.orch.stop_remote_search = lambda *a, **k: stopped.append(a)
        server._resolve_source_id = lambda sid: ((str(sdp), {"source_id": sid, "type": "stream", "name": "cam"}) if sid == "stream:cam" else (None, None))
        server.STATE["search"], server.CFG.source = None, "0"
        with TestClient(server.app) as c:                                  # every way of naming the stream is refused, before anything changes
            import threading as _th

            def post_soon(path, body, wait=5):                             # from a worker thread — a request that should not wait cannot hang the test either
                out = {}
                t = _th.Thread(target=lambda: out.update(r=c.post(path, json=body)), daemon=True)
                t.start()
                t.join(wait)
                return out.get("r")

            def refused(r):                                                # one shape everywhere: a sentence to show, the code in reason, not retryable
                j = r.json()
                return (r.status_code == 409 and j.get("reason") == "source_in_use" and j.get("stream") == "cam" and j.get("retryable") is False
                        and "cam" in str(j.get("error")) and j.get("error") != "source_in_use")

            def busy(r):
                return r is not None and r.status_code == 409 and r.json().get("reason") == "stream_busy" and r.json().get("retryable") is True
            for body, what in (({"request": KO["<module>.1"], "source_id": "stream:cam"}, "source_id"), ({"request": KO["<module>.2"], "source": str(sdp)}, "a raw .sdp path"),
                               ({"request": KO["<module>.3"]}, "no source — the current setting is the stream"), ({"request": KO["<module>.4"], "source": f"0, {sdp}"}, "the second of two channels"),
                               ({"request": KO["<module>.5"], "source": f"cam2={sdp}"}, "a named channel"), ({"request": KO["<module>.6"], "source": f"file://{sdp}"}, "a file URL"),
                               ({"request": KO["<module>.7"], "source": f"file:{sdp}"}, "file: with one slash"), ({"request": KO["<module>.8"], "source": "file:streams/cam.sdp"}, "a relative file: path"),
                               ({"request": KO["<module>.9"], "source": "file://" + str(sdp).lstrip("/")}, "file:// read as FFmpeg reads it (//path is /path)")):
                server.CFG.source = str(sdp) if "source" not in body and "source_id" not in body else "0"
                before = server.CFG.source
                r = c.post("/api/search", json=body)
                check(refused(r) and server.CFG.source == before and not started and not stopped,
                      f"device search on a stream a live session holds is refused: {what}", (r.status_code, r.text[:200], started, stopped))
            r = c.post("/api/search", json={"request": KO["<module>.10"], "source": str(sdp), "command_id": "cmd_stream_refused"})
            rec = c.get("/api/device/command/cmd_stream_refused").json()
            check(refused(r) and r.json().get("state") == "rejected" and (rec.get("state") or (rec.get("data") or {}).get("state")) == "rejected",
                  "a refusal with a command_id is recorded as rejected", (r.text[:200], str(rec)[:200]))
            server.STATE["search"], server.CFG.source = {"request": KO["<module>.11"], "status": "stopped", "generation": 1}, str(sdp)
            r = c.post("/api/search/refine", json={"feedback": KO["<module>.12"]})
            check(refused(r) and not started and not stopped,
                  "refine of an earlier stream search is refused too, before the old runner is stopped", (r.status_code, r.text[:200]))
            server.STATE["search"], server.CFG.source = None, "0"
            drop("sess_fake")
            fake_session("sess_stop", helper=None)                         # its stop is under way: wait a moment, not 'stop the session'
            r = c.post("/api/search", json={"request": KO["<module>.13"], "source": str(sdp)})
            check(busy(r) and r.json().get("stream") == "cam" and not started, "a session that is being stopped asks for a moment, retryable", (r.status_code, r.text[:200]))
            drop("sess_stop")
            fake_session("sess_old", used=time.time() - 400)               # past its idle stop: reaped in the background, a resend goes through
            lock_held, release = _th.Event(), _th.Event()

            def hold_while_searching():                                    # the reap waits for the manager lock — the search must not
                with svc.sessions.lock:
                    lock_held.set()
                    release.wait(10)
            _th.Thread(target=hold_while_searching, daemon=True).start()
            lock_held.wait(5)
            t0 = time.time()
            answers = [c.post("/api/search", json={"request": KO["<module>.14"], "source": str(sdp)}) for _ in range(5)]
            quick = time.time() - t0
            reapers = sum(1 for t in _th.enumerate() if t.name == "stream-reap")
            release.set()
            r = answers[0]
            check(all(busy(a) for a in answers) and quick < 1.0 and reapers == 1,
                  "with the manager lock busy, searches on an overdue session still answer at once, with one background reap", (round(quick, 2), reapers))
            deadline = time.time() + 10
            while time.time() < deadline and svc.sessions.recs.get("sess_old", {}).get("state") not in ("stopped", "failed"):
                time.sleep(0.1)
            again = c.post("/api/search", json={"request": KO["<module>.15"], "source": str(sdp)})
            check(busy(r) and svc.sessions.recs["sess_old"].get("stop_reason") == "idle" and again.status_code == 200 and len(started) == 1,
                  "a session past its idle stop is reaped in the background and the resend goes through",
                  (r.status_code, r.text[:150], svc.sessions.recs.get("sess_old", {}).get("state"), again.status_code, started))
            drop("sess_old")
            started.clear()
            fake_session("sess_dead", helper="gone")                       # its helper already exited: not held
            r = c.post("/api/search", json={"request": KO["<module>.16"], "source": str(sdp)})
            check(r.status_code == 200 and len(started) == 1, "a session whose helper is gone does not hold the stream", (r.status_code, r.text[:150]))
            drop("sess_dead")
            started.clear()
            server.STATE["search"], server.CFG.source = None, "0"
            from tasks import sessions as _ts                              # the re-check under the shared claim: the session appears after the first check
            _ts.STREAM_CLAIM.acquire()

            def session_arrives():
                fake_session("sess_late", state="starting")
                _ts.STREAM_CLAIM.release()
            timer = _th.Timer(0.2, session_arrives)
            timer.start()
            r = c.post("/api/search", json={"request": KO["<module>.17"], "source": str(sdp), "command_id": "cmd_stream_claim"})
            timer.join()
            check(r.status_code == 409 and r.json().get("reason") == "source_in_use" and not started and not stopped,
                  "a session that takes the stream while the search waits for the claim is seen by the re-check", (r.status_code, r.text[:300]))
            drop("sess_late")
            _ts.STREAM_CLAIM.acquire()                                     # a claim held past 1 s: the search and refine on a stream give up with a retryable 409
            try:
                t0 = time.time()
                r = post_soon("/api/search", {"request": KO["<module>.18"], "source": str(sdp)})
                waited = time.time() - t0
                server.STATE["search"], server.CFG.source = {"request": KO["<module>.19"], "status": "stopped", "generation": 1}, str(sdp)
                rr = post_soon("/api/search/refine", {"feedback": KO["<module>.20"]})
                server.STATE["search"], server.CFG.source = None, "0"
            finally:
                _ts.STREAM_CLAIM.release()
            check(busy(r) and waited < 3 and not started, "a search on a stream does not wait long for a busy claim", (r and r.status_code, r and r.text[:200], round(waited, 2)))
            check(busy(rr) and not stopped and not started, "refine on a stream does not wait long for a busy claim either, and stops nothing", (rr and rr.status_code, rr and rr.text[:200]))
            _ts.STREAM_CLAIM.acquire()                                     # a search on another input does not wait for the claim
            try:
                r = post_soon("/api/search", {"request": KO["<module>.21"], "source": "0"})
                check(r is not None and r.status_code == 200 and len(started) == 1,
                      "a device search on another input goes ahead while the claim is held", (r and r.text[:200], started))
            finally:
                _ts.STREAM_CLAIM.release()
            started.clear()
            server.STATE["search"], server.CFG.source = None, "0"           # a resend of a command that already ran gets its receipt, not a fresh refusal
            body = {"request": KO["<module>.22"], "source": str(sdp), "command_id": "cmd_stream_resend"}
            first = c.post("/api/search", json=body)
            server._cmd_finish("cmd_stream_resend", "done", True, result={"generation": 0})
            fake_session("sess_after")
            again = c.post("/api/search", json=body)
            check(first.status_code == 200 and again.status_code == 200 and len(started) == 1,
                  "a resent finished command gets its receipt even after a session took the stream", (first.status_code, again.status_code, again.text[:200], started))
        check((home / "streams" / "cam.sdp").is_file(), "the reaps and stops above deleted only their own buffer folders", sorted(p.name for p in home.iterdir()))
    finally:
        server.STATE["search"], server.CFG.source, server._start_search, server.orch.stop_remote_search, server._resolve_source_id, server.orch.JETSON_DIR = keep
        for sid in ("sess_fake", "sess_stop", "sess_old", "sess_dead", "sess_late", "sess_after"):
            drop(sid)
        for p in procs:
            if p.poll() is None:
                p.kill()
finally:
    shutil.rmtree(home, ignore_errors=True)

print("\nRESULT:", "FAIL — " + " / ".join(fails) if fails else "PASS (camera node stream connection)")
sys.stdout.flush()
os._exit(1 if fails else 0)                                    # does not wait for background threads the server started
