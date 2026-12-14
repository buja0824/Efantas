"""test_cross_origin.py — checks that another site open in the browser cannot call this server.
  python3 deploy/ops_web/test_cross_origin.py
Calls go through FastAPI TestClient in the same process — no port is opened, and no network, GPU or LLM is used (sample mode).
Blocked: mutating requests from another origin (Origin · Sec-Fetch-Site), /api lookups from another site, a non-loopback Host (DNS rebinding).
Left alone: requests from same-origin pages, callers without Origin · Sec-Fetch-* (app · MCP · device · tools), bodies without Content-Type or with text/plain.
"""
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
home = Path(tempfile.mkdtemp(prefix="efantas_xorigin_test_"))
os.environ["EFANTAS_HOME"] = str(home); (home / "ops").mkdir(parents=True, exist_ok=True); (home / "logs").mkdir(exist_ok=True)
os.environ.setdefault("EFANTAS_NO_ENV_FILES", "1")      # real env files (with keys) are not read
sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pc_tools"))

_real_run, _popen = subprocess.run, subprocess.Popen
def _blocked(args):
    cmd = args if isinstance(args, (list, tuple)) else [str(args)]
    if any(str(c).split("/")[-1] in ("ssh", "scp", "curl") for c in cmd[:1]):
        raise AssertionError(f"outside call in a test: {cmd[:3]}")
def guard(args, *a, **k):
    _blocked(args)
    return _real_run(args, *a, **k)
class _GuardPopen(_popen):
    def __init__(self, args, *a, **k):
        _blocked(args)
        super().__init__(args, *a, **k)
subprocess.run = guard
subprocess.Popen = _GuardPopen

import server  # noqa: E402
server.build_config(sys.argv[1:])
from fastapi.testclient import TestClient  # noqa: E402

fails = []
def check(cond, msg, extra=""):
    if not cond:
        fails.append(msg)
    print(("  ok   " if cond else "  FAIL ") + msg + (f"  [{str(extra)[:300]}]" if extra != "" and not cond else ""))

HANGUL = re.compile(KO["<module>.1"])
PREVIEW = "/api/search/preview"                 # empty body → 400 request_empty (no side effects)
V1 = "/api/v1/tasks"                            # malformed body → 400 (no side effects)


def code_of(r):
    j = r.json()
    e = j.get("error")
    return e.get("code") if isinstance(e, dict) else j.get("code")


with TestClient(server.app) as c:
    # same origin (pages the server serves · the server tools window of the app) and non-browser callers pass as before
    for hd, what in (({}, KO["<module>.2"]), ({"Origin": "http://testserver"}, KO["<module>.3"]),
                     ({"Sec-Fetch-Site": "same-origin"}, "Sec-Fetch-Site same-origin"), ({"Sec-Fetch-Site": "none"}, KO["<module>.4"]),
                     ({"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}, KO["<module>.5"])):
        r = c.post(PREVIEW, json={}, headers=hd)
        check(r.status_code == 400 and code_of(r) == "request_empty", f"handled as is: {what}", (r.status_code, r.text[:200]))
    r = c.post(PREVIEW, content=b"{}", headers={"Content-Type": "text/plain"})
    check(r.status_code == 400 and code_of(r) == "request_empty", "Content-Type is not looked at (text/plain body · no Origin — old callers keep working)", (r.status_code, r.text[:200]))
    # mutating requests from another origin are refused (including browser simple requests)
    for hd, what in (({"Origin": "http://evil.example"}, KO["<module>.8"]), ({"Origin": "null"}, KO["<module>.9"]),
                     ({"Origin": "http://testserver:8080"}, KO["<module>.10"]), ({"Origin": "https://testserver"}, KO["<module>.11"]),
                     ({"Sec-Fetch-Site": "cross-site"}, KO["<module>.12"]), ({"Sec-Fetch-Site": "same-site"}, KO["<module>.13"]),
                     ({"Origin": "http://evil.example", "Content-Type": "text/plain"}, KO["<module>.14"])):
        r = c.post(PREVIEW, content=b'{"request": "x"}', headers=hd)
        check(r.status_code == 403 and code_of(r) == "cross_origin_rejected", f"refused: {what}", (r.status_code, r.text[:200]))
    for method in ("put", "patch", "delete"):
        r = getattr(c, method)("/api/llm/routing", headers={"Origin": "http://evil.example"})
        check(r.status_code == 403 and code_of(r) == "cross_origin_rejected", f"refused: {method.upper()} from another origin", (r.status_code, r.text[:200]))
    # face_safe of target crops (for external tools): only accepted values (anything else is 400) · accepted values reach the endpoint (a missing run is 404)
    r = c.get("/api/v1/runs/run_none/objects/o1/crop.jpg?face_safe=bogus")
    check(r.status_code == 400 and code_of(r) == "bad_request", "crop face_safe: an unknown value is 400", (r.status_code, r.text[:200]))
    r = c.get("/api/v1/runs/run_none/objects/o1/crop.jpg?face_safe=identity")
    check(r.status_code == 404 and code_of(r) == "run_not_found", "crop face_safe=identity: a run that does not exist is 404", (r.status_code, r.text[:200]))
    server._tasks().store.put_run({"run_id": "run_crop_x", "state": "succeeded", "plan_id": "plan_crop_none", "plan_revision": 1})   # a run whose plan cannot be read — treated as identification
    for q in ("?face_safe=identity", "?face_safe=outbound", "?face_safe=1", "?face_safe=app", ""):   # accepted values reach the endpoint (crops are served blurred — here there is no target, so 404)
        r = c.get("/api/v1/runs/run_crop_x/objects/o1/crop.jpg" + q)
        check(r.status_code == 404 and code_of(r) == "object_not_found", f"{KO['<module>.20']}{q or KO['<module>.21']}{KO['<module>.22']}", (r.status_code, r.text[:200]))
    for q in ("?face_safe=original", "?face_safe=none"):                       # modes asking for the original are not accepted over HTTP
        for path in ("/api/v1/runs/run_crop_x/objects/o1/crop.jpg", "/api/v1/evidence/run_crop_x.e1"):
            r = c.get(path + q)
            check(r.status_code == 400 and code_of(r) == "bad_request", f"{path.split('/')[3]} {q}: 400", (r.status_code, r.text[:200]))
    # alarm pictures of the old live search: follow the app-screen face blur (app_general, on by default) — the blurred copy lives outside the original folder; without the model, 409 (the original is not given instead)
    import cv2
    import numpy as np
    thumb = server.EVENT_DIR / "424242.jpg"
    cv2.imwrite(str(thumb), np.full((60, 80, 3), 200, np.uint8))
    class _Eng:
        def detect(self, img, sides=(1280,), score_min=0.6, upscale=False):
            return [{"bbox": [10, 10, 30, 30], "px": 20}]
        def blur(self, img, faces, keep=()):
            for f in faces:
                x1, y1, x2, y2 = f["bbox"]
                img[y1:y2, x1:x2] = 0
            return len(faces)
    svc = server._tasks()
    svc._blur_engine = _Eng()
    r = c.get("/api/events/424242/thumb.jpg")
    got = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR) if r.status_code == 200 else None
    check(r.status_code == 200 and r.headers.get("x-efantas-face-blur") == "all" and got is not None and int(got[20, 20, 0]) < 40 and int(got[50, 70, 0]) > 150,
          "alarm picture: a face-blurred copy by default", (r.status_code, dict(r.headers)))
    check(sorted(p.name for p in server.EVENT_DIR.glob("424242*")) == ["424242.jpg"], "alarm picture: no copy is added to the original folder", sorted(p.name for p in server.EVENT_DIR.iterdir()))
    old_pol = svc.face_blur_policy
    svc.face_blur_policy = lambda: {**old_pol(), "app_general": False}
    r = c.get("/api/events/424242/thumb.jpg")
    check(r.status_code == 200 and r.headers.get("x-efantas-face-blur") == "none" and r.content == thumb.read_bytes(), "alarm picture: the original when blur is turned off in the settings", (r.status_code, dict(r.headers)))
    check(server._calib_face_blur_block() is not None, "auto calibration: no alarm picture is sent while blur for outgoing pictures is on")
    svc.face_blur_policy = lambda: {**old_pol(), "app_general": False}                 # app screen off, outbound blurred — URLs handed out by MCP (face_safe=outbound) are blurred
    r = c.get("/api/events/424242/thumb.jpg?face_safe=outbound")
    check(r.status_code == 200 and r.headers.get("x-efantas-face-blur") == "all" and r.headers.get("x-efantas-face-blur-rule") == "out_general",
          "alarm picture: the rule for pictures that go out (face_safe=outbound)", (r.status_code, dict(r.headers)))
    r = c.get("/api/events/424242/thumb.jpg?face_safe=original")
    check(r.status_code == 400, "alarm picture: a value asking for the original is 400", (r.status_code, r.text[:200]))
    off = server.OFFLINE_DIR / "job_fb"
    off.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(off / "m0001.jpg"), np.full((60, 80, 3), 200, np.uint8))
    svc.face_blur_policy = old_pol
    r = c.get("/api/offline/job_fb/m0001.jpg")
    check(r.status_code == 200 and r.headers.get("x-efantas-face-blur") == "all", "recording analysis picture: a face-blurred copy by default", (r.status_code, dict(r.headers)))
    import review_api
    rv = home / "review_sess"
    (rv / "crops").mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(rv / "crops" / "c1.jpg"), np.full((60, 80, 3), 200, np.uint8))
    _old_sd = review_api._sess_dir
    review_api._sess_dir = lambda ds, ver, sid: rv
    try:
        r = c.get("/api/review/file/ds/v1/s1/crops/c1.jpg")
        check(r.status_code == 200 and r.headers.get("x-efantas-face-blur") == "all" and r.headers.get("cache-control") == "no-store",
              "review picture: a face-blurred copy by default", (r.status_code, dict(r.headers)))
    finally:
        review_api._sess_dir = _old_sd
    _prev_search = server.STATE.get("search")
    server.STATE["search"] = {"generation": 77, "query_id": "q_fb", "status": "running", "spec_full": {}, "request": "x", "llm": {}}
    try:
        server._calib_run(77, "manual")                                                # a manually started calibration is also blocked before it fetches alarm pictures
        check(server.CALIB.get(77, {}).get("status") == "skipped" and server.CALIB.get(77, {}).get("why") == server._calib_face_blur_block(),
              "auto calibration: even when started by hand it is skipped while blur is on (for that reason)", server.CALIB.get(77))
    finally:
        server.STATE["search"] = _prev_search
    svc.face_blur_policy = lambda: {**old_pol(), "out_general": False}
    check(server._calib_face_blur_block() is None, "auto calibration: not blocked once that blur is off")
    svc.face_blur_policy = old_pol
    cv2.imwrite(str(thumb), np.full((60, 80, 3), 190, np.uint8))                      # the picture changed — blurred anew (409 without the model)
    svc._blur_engine = None
    from tasks import identity as _idn
    _old_fe = _idn.FaceEngine
    def _no_models(*a, **k):
        raise _idn.IdentityError("model_artifact_missing", KO["_no_models.1"], 409)
    _idn.FaceEngine = _no_models
    try:
        r = c.get("/api/events/424242/thumb.jpg")
        check(r.status_code == 409 and r.json().get("code") == "face_safe_unavailable" and r.json().get("original_returned") is False,
              "alarm picture: 409 without the face detection model — the original is not given instead", (r.status_code, r.text[:200]))
    finally:
        _idn.FaceEngine = _old_fe
    r = c.post(V1, json={}, headers={"Origin": "http://evil.example"})
    check(r.status_code == 403 and r.json()["error"]["code"] == "cross_origin_rejected" and r.json()["api_version"] and r.json()["error"]["retryable"] is False
          and HANGUL.search(r.json()["error"]["message"]), "common task API: the v1 error shape · Korean (no header)", r.text[:300])
    r = c.post(V1, json={}, headers={"Origin": "http://evil.example", "Accept-Language": "en"})
    check(r.status_code == 403 and not HANGUL.search(r.text) and r.headers.get("content-language") == "en", "common task API: English for an English request", r.text[:300])
    r = c.post(V1, json={}, headers={"Origin": "http://testserver"})
    check(r.status_code != 403, "common task API: the same origin goes on as is (to the body check)", (r.status_code, r.text[:200]))
    # lookups: /api lookups from another site are refused; static files and same-site lookups pass as before
    r = c.get("/api/v1/capabilities", headers={"Sec-Fetch-Site": "cross-site"})
    check(r.status_code == 403 and code_of(r) == "cross_origin_rejected", "refused: an /api read from another site", (r.status_code, r.text[:200]))
    for hd in ({}, {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "same-origin"}):
        r = c.get("/api/v1/capabilities", headers=hd)
        check(r.status_code == 200, f"{KO['<module>.38']}{hd or KO['<module>.39']}", (r.status_code, r.text[:200]))
    r = c.get("/static/desktop/index.html", headers={"Sec-Fetch-Site": "cross-site"})
    check(r.status_code != 403, "static files are not blocked when another site loads them (they hold nothing to read)", r.status_code)
    for path in ("/api/state", "/api/monitor/frame.jpg", "/api/events"):                       # /api lookups and pictures outside v1 too
        r = c.get(path, headers={"Sec-Fetch-Site": "cross-site"})
        check(r.status_code == 403 and code_of(r) == "cross_origin_rejected", f"refused: a read of {path} from another site", (r.status_code, r.text[:200]))
    # framing (clickjacking attacks): every response carries the blocking header · frame requests from another site are refused
    r = c.get("/")
    check(r.headers.get("x-frame-options") == "DENY" and "frame-ancestors 'none'" in (r.headers.get("content-security-policy") or ""),
          "page responses carry X-Frame-Options DENY · CSP frame-ancestors 'none'", dict(r.headers))
    r = c.get("/api/v1/capabilities")
    check(r.headers.get("x-frame-options") == "DENY", "API responses carry X-Frame-Options too", dict(r.headers))
    for site in ("cross-site", "same-site", "same-origin", ""):                                   # not framed even from the same origin (same policy as X-Frame-Options: DENY)
        for dest in ("iframe", "embed", "object"):
            hd = {"Sec-Fetch-Dest": dest, **({"Sec-Fetch-Site": site} if site else {})}
            r = c.get("/", headers=hd)
            check(r.status_code == 403 and code_of(r) == "cross_origin_rejected", f"{KO['<module>.45']}{dest}{KO['<module>.46']}{site or KO['<module>.47']})", (r.status_code, r.text[:200]))
    r = c.get("/", headers={"Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "same-origin"})
    check(r.status_code == 200, "opening a page directly (document) goes on as is — the app's server tools window opens it this way", r.status_code)
    r = c.post("/api/v1/tasks", json={}, headers={"Origin": "http://evil.example"})
    check(r.headers.get("vary") == "Accept-Language" and r.headers.get("cache-control") == "no-store", "v1 refusal responses: Vary · Cache-Control", dict(r.headers))

# DNS rebinding: a request from this machine (loopback) whose Host is not a loopback name is refused
for base, ok in (("http://127.0.0.1:8790", True), ("http://localhost:8790", True), ("http://[::1]:8790", True), ("http://127.0.0.1:18790", True),
                 ("http://evil.example:8790", False), ("http://evil.example", False), ("http://192.0.2.10:8790", False)):
    with TestClient(server.app, base_url=base, client=("127.0.0.1", 50000)) as c:
        r = c.get("/api/v1/capabilities")
        if ok:
            check(r.status_code == 200, f"Host {base} as is", (r.status_code, r.text[:200]))
        else:
            check(r.status_code == 403 and code_of(r) == "host_not_allowed", f"Host {base} refused (DNS rebinding)", (r.status_code, r.text[:200]))
with TestClient(server.app, base_url="http://127.0.0.1:18790", client=("127.0.0.1", 50000)) as c:     # another port through an SSH tunnel — a same-origin request from that page
    r = c.post(PREVIEW, json={}, headers={"Origin": "http://127.0.0.1:18790"})
    check(r.status_code == 400 and code_of(r) == "request_empty", "a same-origin request on the tunnel port goes on as is", (r.status_code, r.text[:200]))
    r = c.post(PREVIEW, json={}, headers={"Origin": "http://127.0.0.1:8790"})
    check(r.status_code == 403, "an Origin different from Host (a page on another port) is refused", (r.status_code, r.text[:200]))

# X-Forwarded-For: even on a uvicorn stack built with the real run settings (UVICORN_OPTS) the request address does not change — it cannot slip past the loopback Host check
import uvicorn  # noqa: E402
check(server.UVICORN_OPTS.get("proxy_headers") is False, "uvicorn run settings: proxy_headers=False", server.UVICORN_OPTS)
_cfg = uvicorn.Config(server.app, host="127.0.0.1", port=8799, **server.UVICORN_OPTS)
_cfg.load()
for xff, what in (({"X-Forwarded-For": "203.0.113.5"}, "X-Forwarded-For"), ({}, KO["<module>.55"])):
    with TestClient(_cfg.loaded_app, base_url="http://evil.example:8790", client=("127.0.0.1", 50000)) as c:
        r = c.get("/api/v1/capabilities", headers=xff)
        check(r.status_code == 403 and code_of(r) == "host_not_allowed", f"real stack: rebinding Host + {what} → refused", (r.status_code, r.text[:200]))
_bad = uvicorn.Config(server.app, host="127.0.0.1", port=8799, log_level="warning", proxy_headers=True)   # control: with it on, it does slip past (checks that the test really catches that path)
_bad.load()
with TestClient(_bad.loaded_app, base_url="http://evil.example:8790", client=("127.0.0.1", 50000)) as c:
    r = c.get("/api/v1/capabilities", headers={"X-Forwarded-For": "203.0.113.5"})
    check(r.status_code != 403, "control: with proxy_headers=True, X-Forwarded-For gets around it (this test watches that path)", r.status_code)

# remote mode (0.0.0.0): device callbacks only from the device address and without browser headers — refused if Origin · Sec-Fetch-Site is present
_h0, _ips0 = server.CFG.host, set(server.DEVICE_IPS)
try:
    server.CFG.host = "0.0.0.0"; server.DEVICE_IPS.clear(); server.DEVICE_IPS.add("192.0.2.5")
    with TestClient(server.app, base_url="http://192.0.2.2:8790", client=("192.0.2.5", 40001)) as dev:
        body = {"camera": "cam1", "state": "lost", "run_id": "nope"}
        r = dev.post("/monitor/input", json=body)
        check(r.status_code != 403, "remote mode: a device callback (no browser headers) goes on as is", (r.status_code, r.text[:200]))
        for hd in ({"Origin": "http://192.0.2.2:8790"}, {"Sec-Fetch-Site": "same-origin"}, {"Origin": "http://evil.example:8790"}):
            r = dev.post("/monitor/input", json=body, headers=hd)
            check(r.status_code == 403 and code_of(r) == "cross_origin_rejected", f"remote mode: a device callback with browser headers is refused {hd}", (r.status_code, r.text[:200]))
finally:
    server.CFG.host = _h0; server.DEVICE_IPS.clear(); server.DEVICE_IPS.update(_ips0)

# refusal log: control characters in a path sent by an attacker are escaped and the length is truncated
import contextlib  # noqa: E402
import io  # noqa: E402
_out = io.StringIO()
with contextlib.redirect_stdout(_out), TestClient(server.app) as c:
    c.post("/api/x%1B%5B2J%1B%5D0%3Bspoofed%07" + "y" * 400, json={}, headers={"Origin": "http://log-test.evil.example"})
_log = _out.getvalue()
check(chr(27) not in _log and chr(7) not in _log and (chr(92) + "x1b") in _log and len(_log) < 700,
      "refusal log: control characters escaped · length limited", _log[:300])
check(server._ACCESS_WARNED is not server._XORIGIN_WARNED, "the count limit of cross-origin refusal logs is separate from that of device access refusal logs")

print(f"RESULT: {'PASS' if not fails else 'FAIL'} (cross-origin: {len(fails)} failed)")
sys.exit(1 if fails else 0)
