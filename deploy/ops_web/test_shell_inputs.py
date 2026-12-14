"""test_shell_inputs.py — values from requests and from the device that reach shell commands or the old ops pages.
  python3 deploy/ops_web/test_shell_inputs.py
In the same process with FastAPI TestClient — no port is opened and no device is used: ssh is replaced by a stub that records the commands, and the
upload job copies into a temporary folder. Checks that an upload's file name is reduced to a safe base name before it becomes part of device-side shell
commands, that the camera-node settings of a request are checked before they reach ssh and the device's shell (and nothing runs when one is wrong), that
an event keeps only the thumbnail address the server itself made, and that a match thumbnail named in an offline summary is a plain file name.
"""
import base64
import hashlib
import json
import time
import os
import re
import shlex
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KO = json.loads((HERE / "fixtures" / "ko" / (Path(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
home = Path(tempfile.mkdtemp(prefix="efantas_shell_inputs_test_"))
os.environ["EFANTAS_HOME"] = str(home); (home / "ops").mkdir(parents=True, exist_ok=True); (home / "logs").mkdir(exist_ok=True)
os.environ.setdefault("EFANTAS_NO_ENV_FILES", "1")      # does not read the real env files (which hold keys)
sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pc_tools"))

import server  # noqa: E402
server.build_config(sys.argv[1:])
from fastapi.testclient import TestClient  # noqa: E402

fails = []


def check(ok, name, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" — {got}"))
    if not ok:
        fails.append(name)


class Recorder:
    """Stands in for orchestrator.ssh: records each command and answers like the device would, without running anything."""

    def __init__(self):
        self.calls = []

    def __call__(self, host, cmd, timeout=None):
        self.calls.append((host, cmd))
        if "stream_camera.sh start" in cmd:
            return "started"
        if cmd.startswith("cat ") and cmd.endswith(".sdp"):
            return "v=0\nm=video 5004 RTP/AVP 96\n"
        if cmd.startswith("mkdir -p"):
            return "100000\n0"
        if cmd.startswith("sha256sum "):                               # the copied file's real checksum, so the job goes on to its last step
            path = os.path.expanduser(shlex.split(cmd.split(" 2>")[0])[1])
            return hashlib.sha256(Path(path).read_bytes()).hexdigest() if os.path.exists(path) else ""
        if cmd.startswith("readlink -f "):                             # the device answers with whole lines: the full path, then its home
            path = os.path.expanduser(shlex.split(cmd.split(";")[0])[2])
            return f"{os.path.realpath(path)}\n{os.path.expanduser('~')}\n"
        return ""


keep = (server.orch.ssh, server.orch.is_local, server.orch.JETSON_DIR, server.CFG.no_edge, server.CFG.jetson, server.threading.Thread)
try:
    # 1. the upload's file name
    for raw, want in (("x;touch PWNED;.mp4", "x_touch_PWNED_.mp4"), ("My video (1).mp4", "My_video__1_.mp4"), ("clip * 1.mp4", "clip___1.mp4"),
                      ("../../etc/x.mp4", "x.mp4"), ("D:\\clips\\b.mp4", "b.mp4"), ("-rf.mp4", "_rf.mp4"), (".hidden.mp4", "_hidden.mp4"),
                      ("$(id).mp4", "__id_.mp4"), ("a`id`.mp4", "a_id_.mp4"), ("", "upload.mp4"), (None, "upload.mp4")):
        got = server._safe_upload_name(raw)
        check(got == want, f"upload name {raw!r} → {want!r}", got)
    long = server._safe_upload_name("a" * 300 + ".mp4")
    check(len(long) == 120 and long.endswith(".mp4"), "a long name keeps its end (the extension) within 120 characters", (len(long), long[-8:]))
    check(server._sh_path("~/projects/x y/uploads") == "~/'projects/x y/uploads'" and server._sh_path("/a b") == "'/a b'"
          and server._sh_path("~/plain/path") == "~/plain/path", "device-side paths are quoted and a leading ~/ still expands")

    rec = Recorder()
    server.orch.ssh = rec
    jdir = home / "jetson dir"                                         # a space in the device folder: the commands must still see one path
    (jdir / "uploads").mkdir(parents=True)
    server.orch.JETSON_DIR, server.orch.is_local, server.CFG.no_edge, server.CFG.jetson = str(jdir), (lambda h: True), False, "local"

    class NoThread:                                                    # the job runs below in this thread, so the recorded commands can be read
        def __init__(self, target=None, args=(), **kw):
            self.target, self.args = target, args

        def start(self):
            pass
    server.threading.Thread = NoThread
    with TestClient(server.app) as c:
        r = c.post("/api/inputs/upload", files={"file": ("x;touch PWNED;.mp4", b"\x00" * 64, "video/mp4")})
    server.threading.Thread = keep[5]
    jid = (r.json() or {}).get("job_id")
    job = server.UPLOAD_JOBS.get(jid) or {}
    check(r.status_code == 202 and job.get("name") == "x_touch_PWNED_.mp4", "the upload endpoint keeps the safe name", (r.status_code, r.text[:200]))
    if jid:
        server._upload_run(jid)
        cmds = [cmd for _h, cmd in rec.calls]
        want_path = shlex.quote(str(jdir / "uploads" / job.get("remote_name", "?")))
        check(any(cmd.startswith(f"mkdir -p {shlex.quote(str(jdir / 'uploads'))};") for cmd in cmds) and any(want_path in cmd for cmd in cmds),
              "the upload's device-side commands quote the folder and the file", cmds[:3])
        check(not any(";touch" in cmd or "touch PWNED" in cmd for cmd in cmds), "no part of the original name runs as a command", cmds)
        copied = jdir / "uploads" / job.get("remote_name", "?")
        check(copied.is_file() and job.get("state") == "done", "the job copied the file and finished", (job.get("state"), job.get("error")))
        check(job.get("runner_input") == os.path.realpath(copied), "the runner input keeps the whole path, space included", job.get("runner_input"))

    # 2. the camera-node settings
    rec.calls.clear()
    base = {"host": "tester@192.0.2.10", "device": "/dev/video1", "size": "1280x720", "remote_dir": "~/projects/streamdir", "to": "192.0.2.1", "name": "cam"}
    for field, bad in (("host", "-oProxyCommand=touch PWNED@x"), ("host", "tester@192.0.2.10;id"), ("host", "tester"), ("device", "/dev/video0;touch PWNED"),
                       ("device", "video0"), ("size", "640x480;id"), ("remote_dir", "~/x;id"), ("remote_dir", "-x"), ("remote_dir", "a b"),
                       ("to", "192.0.2.1;id"), ("to", "-x"), ("to", 5)):
        try:
            server._stream_start({**base, field: bad})
            check(False, f"stream {field}={bad!r} is refused", "accepted")
        except ValueError as e:
            check(field in str(e) or field == "host", f"stream {field}={bad!r} is refused", str(e))
            check("PWNED" not in str(e) and ";" not in str(e), f"the refusal of {field} does not echo the value", str(e))
    check(rec.calls == [], "nothing runs on the device when a setting is refused", rec.calls)
    server.orch.is_local = lambda h: False
    st = server._stream_start(dict(base))
    start = [cmd for _h, cmd in rec.calls if "stream_camera.sh start" in cmd]
    check(start == ["bash ~/projects/streamdir/ops/stream_camera.sh start --to 192.0.2.1 --device /dev/video1 --size 1280x720 --fps 30 --port 5004"],
          "a valid stream starts with the same command as before", start)
    check(st.get("source_id") == "stream:cam" and st.get("device") == "/dev/video1", "the started stream keeps its settings", st)
    rec.calls.clear()
    server._stream_status("cam"); server._stream_stop("cam")
    check([cmd for _h, cmd in rec.calls] == ["bash ~/projects/streamdir/ops/stream_camera.sh status", "bash ~/projects/streamdir/ops/stream_camera.sh stop"],
          "status and stop use the checked folder", rec.calls)
    server.STREAMS.clear()

    # 2b. a bracketed IPv6 receiver works, a bare one gets its brackets; the device path stays under /dev
    rec.calls.clear()
    for to in ("[2001:db8::5]", "2001:db8::5"):
        server._stream_start({**base, "to": to, "name": "v6"})
        cmds = [cmd for _h, cmd in rec.calls if "stream_camera.sh start" in cmd]
        check(bool(cmds) and "--to '[2001:db8::5]'" in cmds[-1], f"stream to={to!r} reaches the device as [2001:db8::5]", cmds[-1:] if cmds else rec.calls)
        server.STREAMS.clear(); rec.calls.clear()
    try:
        server._stream_start({**base, "device": "/dev/../etc/x"})
        check(False, "a device path that climbs out of /dev is refused", "accepted")
    except ValueError:
        check(rec.calls == [], "a device path that climbs out of /dev is refused")

    # 3. an event's thumbnail address
    server.CFG.no_edge = True
    server.STATE["search"] = None                                      # no search: the event is stale and no report (LLM) is made
    with TestClient(server.app) as c:
        r1 = c.post("/event", json={"query_id": "q-x", "camera": "c1", "thumb_url": 'x" onerror="alert(1)'})
        e1 = dict(server.STATE["events"][0]) if server.STATE["events"] else {}
        r2 = c.post("/event", json={"query_id": "q-x", "camera": "c1", "thumb_url": "/elsewhere.jpg",
                                    "thumbnail_jpeg_b64": base64.b64encode(b"\xff\xd8\xff\xd9").decode()})
        e2 = dict(server.STATE["events"][0]) if server.STATE["events"] else {}
    check(r1.status_code == 200 and "thumb_url" not in e1, "a device's thumb_url is not kept", (r1.status_code, e1.get("thumb_url")))
    check(r2.status_code == 200 and e2.get("thumb_url") == f"/api/events/{e2.get('id')}/thumb.jpg", "only the server's own thumbnail address is kept",
          e2.get("thumb_url"))

    # 4. a match thumbnail named in an offline summary
    for thumb, want in (("frame_0001.jpg", "/api/offline/j1/frame_0001.jpg"), ('x" onerror="a.jpg', None), ("../x.jpg", None), (".hidden.jpg", None),
                        ("a/b.jpg", None), (None, None), (5, None)):
        got = server._offline_thumb_url("j1", thumb)
        check(got == want, f"offline thumbnail {thumb!r}", got)
    check(all(re.fullmatch(r"[A-Za-z0-9._-]+", server._safe_upload_name(x)) for x in ("ä.mp4", "名前.mp4", "a\nb.mp4", "a\x00b.mp4")),
          "names in other scripts or with control characters come out in the safe set")

    # 5. the training request's names (they become the runner's --query file and --collect-segment, a local folder and a remote scp path)
    with TestClient(server.app) as c:
        for body, what in (({"query": "q$(touch PWNED)", "source_id": "s"}, "query"), ({"query": "q", "source_id": "a;touch PWNED;b"}, "source_id"),
                           ({"query": "q`id`", "source_id": "s"}, "query"), ({"query": "q", "source_id": "a b"}, "source_id")):
            r = c.post("/api/train", json=body)
            check(r.status_code == 400 and what in r.text and "PWNED" not in r.text, f"training request with a bad {what} is refused", (r.status_code, r.text[:160]))
        r = c.post("/api/train", json={"query": 5, "source_id": "s"})
        check(r.status_code == 400, "a query that is not text is refused (no server error)", (r.status_code, r.text[:120]))
        for sess in ("../x", "a;b", "a/b", ".hidden"):
            r = c.post("/api/train/job_x/advance", json={"session": sess})
            check(r.status_code == 400 and "session" in r.text, f"advance with session {sess!r} is refused", (r.status_code, r.text[:120]))
        r = c.post("/api/train", json={"query": "pedestrian_near_vehicle", "source_id": "sample1", "labels": 1, "pairs": 0})
        check(r.status_code != 400, "a usual training request passes the checks", (r.status_code, r.text[:160]))
    import collect_pull
    try:
        collect_pull.pull("tester@192.0.2.10", "../../x", home / "ds")
        check(False, "collect_pull refuses a session name that leaves the dataset folder", "accepted")
    except SystemExit:
        check(not (home / "x").exists(), "collect_pull refuses a session name that leaves the dataset folder")

    # 6. the runner's command line quotes every value — on a fresh copy of the module (sample mode swaps start_offline for a stand-in)
    import importlib.util
    spec = importlib.util.spec_from_file_location("orchestrator_fresh", HERE.parent / "pc_tools" / "orchestrator.py")
    orch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(orch)
    calls = []

    def fake_ssh(host, cmd, timeout=None):
        calls.append(cmd)
        return "started"
    keep_orch = (orch.ssh, orch.stop_remote_search, orch.is_local)
    orch.ssh, orch.stop_remote_search, orch.is_local = fake_ssh, (lambda *a, **k: []), (lambda h: False)
    try:
        orch.start_offline("tester@192.0.2.10", "query_a;touch PWNED;b.npz", "0", "job1", "http://127.0.0.1:8799/event", None)
        orch._start_remote_search_locked("tester@192.0.2.10", "query_a;touch PWNED;b.npz", "0", "http://127.0.0.1:8799/event", 15.0, None, None, None,
                                         8, "cam1", False, False, 0.35, 50, None, None, None, "collect", "a;touch PWNED;b", None, "run1")
    finally:
        orch.ssh, orch.stop_remote_search, orch.is_local = keep_orch
    starts = [cmd for cmd in calls if "--query" in cmd]
    check(len(starts) >= 2 and all("--query 'query_a;touch PWNED;b.npz'" in cmd for cmd in starts), "the npz name reaches the runner as one quoted word", starts)
    check(any("--collect-segment 'a;touch PWNED;b'" in cmd for cmd in starts), "the collect segment reaches the runner as one quoted word", starts)
    check(not any(";touch PWNED;" in cmd.replace("'query_a;touch PWNED;b.npz'", "").replace("'a;touch PWNED;b'", "") for cmd in calls),
          "no value runs as a command", calls)

    # 7. the device-side smoke verification of a registered model
    import fetch_deploy
    cmd = fetch_deploy.smoke_verify_cmd("probe_fp16.engine", {"classes": ["person", "x'", ";touch PWNED;echo '"], "io_contract": {"input_hw": [64, 64]}})
    words = shlex.split(cmd)
    check(words[words.index("--classes") + 1] == "person,x',;touch PWNED;echo '", "class names stay one argument, apostrophes included", cmd)
    try:
        fetch_deploy.smoke_verify_cmd("e.engine", {"classes": ["a"], "io_contract": {"input_hw": ["64;id", 64]}})
        check(False, "an input size that is not a number is refused", "accepted")
    except ValueError:
        check(True, "an input size that is not a number is refused")

    # 8. a compound query's id may only hold letters, digits, '_', '.' and '-' (it names the npz and reaches the runner)
    import compile_query as cq
    compound = {"target_type": "compound", "targets": [{"type": "person", "groups": []}, {"type": "vehicle", "groups": []}], "relation": {"type": "near"}}
    bad = cq.validate({**compound, "query_id": "a;touch PWNED;b"})
    check(any("query_id 'a;touch PWNED;b" in e for e in bad), "a compound query_id with shell characters is an error the LLM must fix", bad)
    check(not any(e.startswith("query_id") for e in cq.validate({**compound, "query_id": "person_near_car"})), "a usual compound query_id passes")
    check(not any(e.startswith("query_id") for e in cq.validate(dict(compound))), "a compound spec without query_id keeps its default")
    check(not any(e.startswith("query_id") for e in cq.validate({**compound, "query_id": "t"})), "a short compound query_id still passes (the packs' self tests use one)")

    # 9. the review pages' folders and label ids
    import review_api
    keep_root = review_api.ROOT
    try:
        review_api.ROOT = home / "review_root"
        (home / "review_root").mkdir()
        (home / "review_root_x" / "v" / "sessions" / "s1").mkdir(parents=True)
        try:
            review_api._sess_dir("../review_root_x", "v", "s1")
            check(False, "a sibling folder whose name starts like the review root is refused", "accepted")
        except FileNotFoundError:
            check(True, "a sibling folder whose name starts like the review root is refused")
    finally:
        review_api.ROOT = keep_root
    check(review_api.CONFIRMED_ID.fullmatch(review_api.stable_id([3, 5], 12)) is not None, "the server's own label ids are confirmed ids")
    check(review_api.CONFIRMED_ID.fullmatch('t"><img src=x onerror=alert(1)>') is None and review_api.CONFIRMED_ID.fullmatch("t1@2x") is None,
          "any other 't…' is not taken as a confirmed label id")

    # 10. plain runner values stay unquoted for the device watchdog; Korean names keep working; edge LLM file names; feedback,
    #     home counts, runtime run ids, review folders and the verifier's skip list
    check(orch._arg("http://[fe80::1]:8790/event") == "http://[fe80::1]:8790/event" and orch._arg(KO["camera"]) == KO["camera"] and orch._arg("file:~/x.mp4") == "file:~/x.mp4",
          "plain runner values stay unquoted (the watchdog re-reads them with plain word splitting)")
    check(orch._arg("~/x") == "'~/x'" and orch._arg("a b") == "'a b'" and orch._arg("a;b") == "'a;b'", "a leading ~, a space or a shell character is quoted")
    with TestClient(server.app) as c:
        r = c.post("/api/train", json={"query": "q", "source_id": "s", "camera": "../../tmp/x"})
        check(r.status_code == 400 and "camera" in r.text, "a camera name that climbs folders is refused", (r.status_code, r.text[:120]))
        r = c.post("/api/train/job_x/advance", json={"session": ""})
        check(r.status_code != 400, "an empty session still means no session", (r.status_code, r.text[:120]))
    check(re.fullmatch(server._TRAIN_FORMS["camera"], KO["camera"]) is not None and re.fullmatch(server._TRAIN_FORMS["source_id"], KO["source"]) is not None
          and re.fullmatch(server._SESSION_FORM, KO["session"]) is not None, "Korean camera, source and session names pass")
    for name, ok in (("Qwen3-4B-Q4_K_M.gguf", True), ("Q4_K_M/model-00001-of-00002.gguf", True), ("model-$(touch PWNED).gguf", False),
                     ("../x.gguf", False), ("-x.gguf", False), ("a b.gguf", False), ("/abs.gguf", False), (None, False)):
        check(fetch_deploy._plain_file_name(name) is ok, f"edge LLM file name {name!r} → {ok}")
    server.CFG.no_edge = True
    server.STATE["search"] = None
    with TestClient(server.app) as c:
        r = c.post("/event", json={"query_id": "q-fb", "camera": "c1", "origin": {"session": "../../outside_fb"}})
        eid = (r.json() or {}).get("id")
        r2 = c.post(f"/api/events/{eid}/feedback", json={"verdict": "unsure"})
        check(r2.status_code == 200 and (server.FEEDBACK_DIR / "unlinked.jsonl").is_file()
              and not (server.FEEDBACK_DIR.parent / "outside_fb.jsonl").exists() and not (server.FEEDBACK_DIR.parent.parent / "outside_fb.jsonl").exists(),
              "a device-written session cannot name a feedback file outside its folder (it goes to unlinked)", (r2.status_code, r2.text[:160]))
        today = time.strftime("%Y-%m-%d")
        c.post("/event", json={"query_id": ["q"], "camera": {"a": 1}, "timestamp": f"{today} 10:00:00"})
        r3 = c.get("/api/home")
        check(r3.status_code == 200, "an event with list or object fields does not break /api/home", (r3.status_code, r3.text[:160]))
        rr = c.post("/monitor/runtime", json={"run_id": "../../outside_rt", "layers": []})   # a valid report (layers), so the run_id path really runs
        check(rr.status_code == 200 and not (server.RUNS_DIR.parent / "outside_rt.json").exists() and not (server.RUNS_DIR.parent.parent / "outside_rt.json").exists(),
              "a runtime report's run_id cannot name a file outside runs/", (rr.status_code, rr.text[:120]))
        rn = c.post("/event", content='{"query_id": "q-nan", "camera": NaN, "timestamp": "' + today + ' 10:00:01"}',
                    headers={"Content-Type": "application/json"})                 # a raw body: the server's JSON reader takes NaN
        r4 = c.get("/api/home")
        check(rn.status_code == 200 and r4.status_code == 200, "a NaN camera in today's events does not break /api/home", (rn.status_code, r4.status_code))
        r5 = c.post(f"/api/events/{eid}/feedback", json={"verdict": "unsure"})
        check(r5.status_code == 200 and r5.json().get("linked_to_session") is False, "a refused session is not reported as linked", r5.text[:200])
    for parts in (("..", "v", "s1"), (".", "v", "s1"), ("ds", "v", "../s1")):
        try:
            review_api._sess_dir(*parts)
            check(False, f"review folder parts {parts} are refused", "accepted")
        except FileNotFoundError:
            check(True, f"review folder parts {parts} are refused")
    # 11. run files only for plain run ids (device-written ids reach them through autostart.json and run files); log rows of any JSON type
    check(server._run_path("../../outside_w") is None and server._run_path("run1795_ab12cd34") == server.RUNS_DIR / "run1795_ab12cd34.json",
          "only a plain run id names a run file")
    server._run_write({"run_id": "../../outside_w", "status": "stopped"})
    check(not (server.RUNS_DIR.parent / "outside_w.json").exists() and not (server.RUNS_DIR.parent.parent / "outside_w.json").exists(),
          "a run record with a traversal run_id writes no file")
    import oplog
    edge_file = oplog.FILES["edge"]
    edge_file.parent.mkdir(parents=True, exist_ok=True)
    edge_file.write_text("null\n[1, 2]\n\"text\"\n" + json.dumps({"camera": "c1", "kind": "alert", "llm": "x", "attributes": [1]}) + "\n", encoding="utf-8")
    rows = oplog.read("edge", 50, camera="c1")
    check(len(rows) == 1 and isinstance(rows[0], dict), "log rows that are not objects are skipped", rows)
    check(isinstance(oplog._summ("edge", rows[0]), str), "a malformed llm block does not break the chat context")
    calls.clear()
    orch.ssh = fake_ssh
    try:
        orch._start_remote_search_locked("tester@192.0.2.10", "query_q.npz", "0", "http://127.0.0.1:8799/event", 15.0, None, None, None,
                                         8, KO["camera"], False, False, 0.35, 50, None, None, None, None, None, None, "run1")
    finally:
        orch.ssh = keep_orch[0]
    check(any(f"--camera-id {KO['camera']} " in cmd for cmd in calls), "a Korean camera name reaches the runner unquoted (the watchdog re-reads it as is)", calls[-1:])
    # 12. last review: brackets stay plain only inside a URL (in a file path bash would glob them); NaN from the legacy frame body and log rows
    check(orch._arg("testvids/clip[1].mp4") == "'testvids/clip[1].mp4'" and orch._arg("x=~/a.mp4") == "'x=~/a.mp4'"
          and orch._arg("http://[fe80::1]:8790/event") == "http://[fe80::1]:8790/event" and orch._arg(KO["camera"]) == KO["camera"],
          "a bracketed file path and '=~' are quoted; an IPv6 URL and a Korean name stay plain")
    with TestClient(server.app) as c:
        rf = c.post("/monitor/frame", content='{"camera": "cam1", "fps": NaN}', headers={"Content-Type": "application/json"})
        rm, rh = c.get("/api/monitor"), c.get("/api/home")
        check(rf.status_code == 200 and rm.status_code == 200 and rh.status_code == 200, "a NaN in a legacy JSON frame report breaks no page",
              (rf.status_code, rm.status_code, rh.status_code))
    edge_file.write_text('{"camera": "c1", "kind": "alert", "latency": NaN}\n', encoding="utf-8")
    rows = oplog.read("edge", 50, camera="c1")
    check(len(rows) == 1 and rows[0].get("latency") is None, "a log row's NaN becomes null", rows)
    import public_source as ps
    tree = home / "verify_tree"
    for rel in ("a.txt", ".venv-check/x.py", "sub/.venv-hidden/y.py"):
        (tree / rel).parent.mkdir(parents=True, exist_ok=True); (tree / rel).write_text("x", encoding="utf-8")
    present = ps._present(tree)
    check("a.txt" in present and "sub/.venv-hidden/y.py" in present and not any(x.startswith(".venv-check/") for x in present),
          "verify skips the guides' top-level .venv-* only; a nested one is reported", present)
finally:
    server.orch.ssh, server.orch.is_local, server.orch.JETSON_DIR, server.CFG.no_edge, server.CFG.jetson, server.threading.Thread = keep
    shutil.rmtree(home, ignore_errors=True)

print(f"\n{'FAIL' if fails else 'PASS'} — {len(fails)} failures")
sys.exit(1 if fails else 0)
