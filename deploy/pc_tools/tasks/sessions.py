"""Live camera·screen sessions.

- For each session, a capture helper process (session_capture.py) writes frames into a ring buffer in memory (/dev/shm). Nothing is written to disk.
- The server takes the 'question-time' frame or the last few seconds out of the buffer and registers them as input (stored only then), and the run process reads along the buffer.
- Sessions exist only when the user consented and turned them on in the app (the service checks consent). Unused sessions turn themselves off (idle·maximum time).
- The screen is captured as a screen rectangle on X11: whole (monitor)·window (follows the window ID)·region. Wayland needs the system portal and is not supported yet.
- **Sessions the app captures and sends** (source.from = "app"): without a helper process, JPEGs the app sends are written into the same ring buffer in the same shape.
  Capture·clips·runs only look at the buffer, so they work as-is. It does not depend on the server's OS (X11·V4L2), and even if the server is another PC, the screen·camera of the PC with the app can be used.
"""
from __future__ import annotations

import contextlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import device, i18n
from .i18n import Msg as M
from .store import new_id, valid_id

HELPER = Path(__file__).resolve().parent / "session_capture.py"
MAX_SESSIONS = 2
FPS_MIN, FPS_MAX, FPS_DEFAULT = 1.0, 10.0, 5.0
BUFFER_MIN, BUFFER_MAX, BUFFER_DEFAULT = 2.0, 60.0, 15.0
STALL_S = 3.0            # no new frame for this long means 'input cut off'
IDLE_STOP_S = 300.0      # turn off after this long unused by capture·clips·runs (held only while a job runs)
MAX_AGE_S = 3600.0       # maximum time for one session
MIN_SIDE = 64
APP_MAX_BYTES = 4 * 1024 * 1024     # cap on one frame sent by the app
APP_MAX_SIDE = 1920                 # frames with a long side larger than this are shrunk (same as the helper)
APP_SRC_MAX_SIDE = 8192             # images larger than this are not accepted
APP_GONE_S = 60.0                   # if the app sends no frame for this long, the session is turned off (the app closed)
STREAM_NAME = re.compile(r"[A-Za-z0-9_\-]{1,32}")   # camera-node stream names (the server makes them this way — ops_web _stream_start)
_stream_provider = None             # set by the analysis server: () → its camera-node streams [{name, alive, sdp_path, size, fps, started_at, in_use_by_search}]
STREAM_CLAIM = threading.Lock()     # one RTP port has one receiver: a session start (check the search · put its record in) and a device search start (check the sessions ·
                                    # take the stream) each hold it from their check to their claim, so neither slips in between


def set_stream_provider(fn):
    """The analysis server (ops_web) registers its camera-node streams here — another device pushes its camera to this PC over RTP and the server keeps the received .sdp.
    tasks/ does not import the server, so the server hands over a function."""
    global _stream_provider
    _stream_provider = fn


def streams() -> list:
    """Registered camera-node streams. The .sdp path stays inside the server — sources() and session records never send it out."""
    try:
        rows = list(_stream_provider() or []) if _stream_provider else []
    except Exception:                                                    # noqa: BLE001 — a broken provider means no streams, not a broken source list
        return []
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str) and STREAM_NAME.fullmatch(r["name"])]


class SessionError(Exception):
    """message is text or an id and values (i18n.Msg). If Msg, it is kept in .msg and .message is the source (Korean) — the response renders it in the requested language (service.ServiceError.text)."""
    def __init__(self, code: str, message, status: int = 400, retryable: bool = False, details: dict | None = None):
        self.msg = message if isinstance(message, M) else None
        text = self.msg.text(i18n.DEFAULT) if self.msg else str(message)
        super().__init__(text)
        self.code, self.message, self.status, self.retryable, self.details = code, text, status, retryable, details


def spool_root() -> Path:
    return Path(os.environ.get("EFANTAS_SESSION_SPOOL") or f"/dev/shm/efantas_sessions_{os.getuid()}")


def _run(cmd: list, timeout: float = 3.0) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


DISPLAY_VARS = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE")


def display_env() -> dict:
    """The environment for screen capture (DISPLAY·XAUTHORITY etc.). If the server process lacks it, reads it from the user systemd manager's **current** environment
    and puts it into this process's environment too (later screen previews·helper processes·xrandr share it). If the service starts before the desktop login right after boot,
    it starts without DISPLAY — once logged in, the desktop session puts the values into the user manager (measured 'screen capture unavailable' after a reboot).
    After logging out and logging back in on a different display number, the server must be restarted (values already set are not changed)."""
    env = {k: os.environ[k] for k in DISPLAY_VARS if os.environ.get(k)}
    if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
        return env
    for line in _run(["systemctl", "--user", "show-environment"]).splitlines():
        k, _, v = line.partition("=")
        if k in DISPLAY_VARS and v and k not in env:
            env[k] = v
            os.environ[k] = v
    return env


def display_name() -> str | None:
    return display_env().get("DISPLAY") or None


def _backend() -> tuple:
    """Can the screen be captured — X11 + DISPLAY + Pillow (xcb). Returns: (fact, sentence giving the reason it cannot | None)"""
    denv = display_env()
    stype = (denv.get("XDG_SESSION_TYPE") or "").lower()
    if stype == "wayland" or (denv.get("WAYLAND_DISPLAY") and not denv.get("DISPLAY")):
        return {"available": False, "type": "wayland"}, M("session.capture.wayland")
    if not display_name():
        return {"available": False, "type": stype or "unknown"}, M("session.capture.no_display")
    try:
        from PIL import features
        if not features.check_feature("xcb"):
            return {"available": False, "type": "x11"}, M("session.capture.no_xcb")
    except Exception as e:                                               # noqa: BLE001
        return {"available": False, "type": "x11"}, M("session.capture.pillow_unusable", error=type(e).__name__)
    return {"available": True, "type": "x11", "display": display_name()}, None


def backend() -> dict:
    """Can the screen be captured. If not, reason carries the reason in this request's language, and reason_code a language-independent name for the reason
    (wayland · no_display · no_xcb · pillow_unusable — the app compares names, not sentences: so it recognizes the same thing even when fetched again in another language)."""
    info, why = _backend()
    return {**info, "reason": why.text(), "reason_code": why.id.rsplit(".", 1)[-1]} if why else info


def monitors(display: str) -> list:
    out = []
    for ln in _run(["xrandr", "--display", display, "--listmonitors"]).splitlines():
        m = re.match(r"\s*(\d+):\s+\+(\*?)(\S+)\s+(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", ln)
        if m:
            out.append({"index": int(m.group(1)), "name": m.group(3), "primary": bool(m.group(2)), "rect": [int(m.group(6)), int(m.group(7)), int(m.group(4)), int(m.group(5))]})
    if not out:                                                          # without xrandr, one whole screen
        g = dict(re.findall(r"(Width|Height):\s+(\d+)", _run(["xwininfo", "-display", display, "-root"])))
        if g.get("Width"):
            out.append({"index": 0, "name": "screen", "primary": True, "rect": [0, 0, int(g["Width"]), int(g["Height"])]})
    return out


def windows(display: str, limit: int = 60) -> list:
    """List of normal windows (the window manager's _NET_CLIENT_LIST) — id·title·position. Titles are shown only on this PC's app screen."""
    ids = re.findall(r"0x[0-9a-fA-F]+", _run(["xprop", "-display", display, "-root", "_NET_CLIENT_LIST"]))
    out = []
    for wid in ids[:limit]:
        info = _run(["xwininfo", "-display", display, "-id", wid])
        g = {k: int(v) for k, v in re.findall(r"(Absolute upper-left X|Absolute upper-left Y|Width|Height):\s+(-?\d+)", info)}
        t = re.search(r'xwininfo: Window id: \S+ "(.*)"', info)
        if len(g) == 4 and g["Width"] >= MIN_SIDE and g["Height"] >= MIN_SIDE and "IsViewable" in info:
            out.append({"window_id": wid.lower(), "title": (t.group(1) if t else "")[:120],
                        "rect": [g["Absolute upper-left X"], g["Absolute upper-left Y"], g["Width"], g["Height"]]})
    return out


def is_capture_node(path: Path) -> bool | None:
    """Is /dev/videoN a camera that produces video. One webcam creates two nodes (video + metadata) — opening the metadata node gives no picture.
    Asks the device directly (VIDIOC_QUERYCAP). None if it cannot ask."""
    try:
        import fcntl
        import struct
        fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK)
        try:
            buf = bytearray(104)                                        # struct v4l2_capability
            fcntl.ioctl(fd, 0x80685600, buf)                            # VIDIOC_QUERYCAP
        finally:
            os.close(fd)
        caps, dev_caps = struct.unpack_from("<II", buf, 84)
        eff = dev_caps if caps & 0x80000000 else caps                   # V4L2_CAP_DEVICE_CAPS: capabilities of this node only
        return bool(eff & 0x00001001)                                   # VIDEO_CAPTURE | VIDEO_CAPTURE_MPLANE
    except (OSError, ImportError, struct.error):
        return None


def video_nodes() -> list:
    out = []
    for p in sorted(Path("/dev").glob("video*")):
        m = re.fullmatch(r"video(\d+)", p.name)
        if m:
            out.append((int(m.group(1)), p))
    return sorted(out)


def cameras() -> list:
    """Selectable cameras — only nodes that produce video. Nodes whose capabilities cannot be queried are included only if they are the device's first node (sysfs index 0)."""
    out = []
    for n, p in video_nodes():
        cap = is_capture_node(p)
        if cap is None:
            try:
                cap = Path(f"/sys/class/video4linux/{p.name}/index").read_text().strip() == "0"
            except OSError:
                cap = True
        if not cap:
            continue
        name = ""
        try:
            name = Path(f"/sys/class/video4linux/{p.name}/name").read_text().strip()
        except OSError:
            pass
        out.append({"device": n, "path": str(p), "name": name})
    return out


def app_ingest(sid: str | None = None, fps: float | None = None) -> dict:
    """How the app sends frames (shared by the advertisement·session start response)"""
    return {"method": "POST", "path": f"/api/v1/sessions/{sid or '{session_id}'}/frames", "content_type": "image/jpeg", "token_header": "X-Efantas-Session-Token",
            "max_bytes": APP_MAX_BYTES, "max_side": APP_MAX_SIDE, **({"max_fps": fps} if fps else {}),
            "note": M("session.ingest.note", stall_s=f"{STALL_S:g}", gone_s=f"{APP_GONE_S:g}")}


def sources() -> dict:
    """What can be captured as a session. The guidance sentences are ids and values (Msg) — rendered in the requested language where they go out (service.session_sources)."""
    b = backend()
    scr = {**b, "modes": ["full", "window", "region"]}
    if b["available"]:
        scr.update(monitors=monitors(b["display"]), windows=windows(b["display"]))
    live = [s for s in streams() if s.get("alive")]
    return {"screen": scr, "camera": {"available": bool(cameras()), "devices": cameras(), "also": M("session.sources.camera_also")},
            "streams": {"available": bool(live), "how": M("session.sources.streams_how"),
                        "items": [{"source_id": f"stream:{s['name']}", "name": s["name"], "size": s.get("size"), "fps": s.get("fps"), "started_at": s.get("started_at"),
                                   "in_use": bool(s.get("in_use_by_search"))} for s in live]},
            "app": {"available": True, "kinds": ["camera", "screen"], "how": M("session.sources.app_how"), "ingest": app_ingest(),
                    "note": M("session.sources.app_note")},
            "limits": {"max_sessions": MAX_SESSIONS, "fps": [FPS_MIN, FPS_MAX], "buffer_s": [BUFFER_MIN, BUFFER_MAX],
                       "idle_stop_s": IDLE_STOP_S, "max_age_s": MAX_AGE_S},
            "storage": M("session.sources.storage")}


def normalize(kind: str, source: dict) -> tuple[dict, "M"]:
    """The request's source → the source to pass to the helper and the display name (a sentence — id and values. Records get the source text, responses the text in the requested language). SessionError if wrong."""
    try:                                                                # values that cannot be recorded (unpaired JSON surrogates · NaN · infinity) are not let in — once such a value gets into the session · input records,
        json.dumps(source, ensure_ascii=False, allow_nan=False).encode("utf-8")   # all later session queries · list responses break
    except (TypeError, ValueError):
        raise SessionError("source_invalid", M("session.source_not_text"), 400) from None
    if isinstance(source, dict) and source.get("from") == "app":           # the app captures and sends — the server opens nothing
        if kind not in ("camera", "screen"):
            raise SessionError("source_invalid", M("session.kind_invalid"), 400)
        label = re.sub(r"[\x00-\x1f\x7f]", " ", str(source.get("label") or "")).strip()[:80]
        mode = source.get("mode") if kind == "screen" and source.get("mode") in ("full", "window", "region") else None
        name = (M("session.name.app_camera_labeled" if kind == "camera" else "session.name.app_screen_labeled", label=str(label)) if label
                else M("session.name.app_camera" if kind == "camera" else "session.name.app_screen"))
        return {"from": "app", **({"mode": mode} if mode else {}), **({"label": label} if label else {})}, name
    if kind == "camera":
        if "file" in source:                                            # for tests: a file at real-time speed
            p = Path(os.path.expanduser(str(source["file"])))
            if not p.is_file():
                raise SessionError("source_not_found", M("session.file_not_found"), 404)
            return {"file": str(p), "loop": bool(source.get("loop"))}, M("session.name.camera_file", file=str(p.name))
        dev = source.get("device", 0)
        if isinstance(dev, str) and dev.startswith("stream:"):               # a camera-node stream registered on this server (GET /api/v1/sessions/sources → streams.items)
            name = dev[len("stream:"):]
            if not STREAM_NAME.fullmatch(name):
                raise SessionError("source_invalid", M("session.stream_name_invalid"), 400)
            st = next((s for s in streams() if s["name"] == name), None)
            if st is None:
                raise SessionError("source_not_found", M("session.stream_not_found", name=str(name)), 404)
            sdp = st.get("sdp_path")
            if not st.get("alive") or not isinstance(sdp, str) or not Path(sdp).is_file():
                raise SessionError("source_unavailable", M("session.stream_stopped", name=str(name)), 409, retryable=True)
            if st.get("in_use_by_search"):                                   # device search receives it — one RTP port has one receiver
                raise SessionError("source_in_use", M("session.stream_in_use_search", name=str(name)), 409)
            return {"device": dev, "_sdp": sdp}, M("session.name.camera_stream", name=str(name))   # _sdp goes only to the helper's settings
        if isinstance(dev, str) and not (dev.isdigit() or dev.startswith(("/dev/video", "rtsp://", "http://", "https://"))):
            raise SessionError("source_invalid", M("session.camera_device_invalid"), 400)
        if (isinstance(dev, int) or str(dev).isdigit()) and not Path(f"/dev/video{int(dev)}").exists():
            raise SessionError("source_not_found", M("session.camera_not_found", device=f"/dev/video{int(dev)}"), 404)
        node = Path(f"/dev/video{int(dev)}") if isinstance(dev, int) or str(dev).isdigit() else Path(str(dev)) if str(dev).startswith("/dev/video") else None
        if node is not None and node.exists() and is_capture_node(node) is False:
            raise SessionError("source_invalid", M("session.camera_not_capture_node", device=str(node)), 400,
                               details={"cameras": cameras()})
        return {"device": dev}, M("session.name.camera_device", device=str(dev))
    if kind != "screen":
        raise SessionError("source_invalid", M("session.kind_invalid"), 400)
    b, why = _backend()
    if not b["available"]:                                             # the reason is passed as a whole sentence — rendered in the same language as the outer sentence
        raise SessionError("capture_backend_not_supported", M("session.capture_backend_not_supported", reason=why), 409)
    disp = b["display"]
    mons = monitors(disp)
    root = [min(m["rect"][0] for m in mons), min(m["rect"][1] for m in mons),
            max(m["rect"][0] + m["rect"][2] for m in mons), max(m["rect"][1] + m["rect"][3] for m in mons)] if mons else [0, 0, 0, 0]
    mode = source.get("mode")
    if mode == "full":
        want = source.get("monitor")
        if want == "all":
            return {"mode": "full", "display": disp, "rect": [root[0], root[1], root[2] - root[0], root[3] - root[1]]}, M("session.name.screen_all")
        m = next((m for m in mons if want in (m["name"], m["index"], str(m["index"]))), None) if want is not None else next((m for m in mons if m["primary"]), mons[0] if mons else None)
        if m is None:
            raise SessionError("source_not_found", M("session.monitor_not_found", monitor=str(want) if want is not None else "-"), 404)   # when there is no monitor at all — so the placeholder does not go out as-is
        return {"mode": "full", "display": disp, "rect": m["rect"]}, M("session.name.screen_monitor", monitor=str(m['name']))
    if mode == "window":
        wid = str(source.get("window_id") or "").lower()
        w = next((w for w in windows(disp) if w["window_id"] == wid or int(w["window_id"], 16) == _hex(wid)), None)
        if w is None:
            raise SessionError("source_not_found", M("session.window_not_found"), 404)
        return {"mode": "window", "display": disp, "window_id": w["window_id"]}, M("session.name.window", title=str(w['title'][:60] or w['window_id']))
    if mode == "region":
        r = source.get("rect")
        if not (isinstance(r, list) and len(r) == 4 and all(isinstance(v, int) for v in r)):
            raise SessionError("source_invalid", M("session.region_rect_required"), 400)
        x, y, w, h = r
        if w < MIN_SIDE or h < MIN_SIDE or x < root[0] or y < root[1] or x + w > root[2] or y + h > root[3]:
            raise SessionError("source_invalid", M("session.region_out_of_bounds", min_side=str(MIN_SIDE)), 400)
        return {"mode": "region", "display": disp, "rect": [x, y, w, h]}, M("session.name.region", w=str(w), h=str(h), x=str(x), y=str(y))
    raise SessionError("source_invalid", M("session.screen_mode_invalid"), 400)


PREVIEW_MAX_SIDE = 1280           # cap on the long side of the preview for picking a region
PREVIEW_PER_MIN = 6               # only this many previews per minute — so it does not become a way to keep looking at the screen without a session (recording indicator)
_preview_times: list = []


def preview(source: dict, max_side: int | None = None) -> tuple[bytes, dict]:
    """Gives one shrunken screen image before a session starts — so the user can pick the region to capture on that image. Not stored.
    → (JPEG, info). info: screen_rect [x, y, width, height] (the screen coordinates this image covers), preview_size [width, height], scale (preview pixels / screen pixels).
    Picking (px, py, pw, ph) on the preview gives the session's region rect [x + px/scale, y + py/scale, pw/scale, ph/scale] (region_from computes it)."""
    import cv2
    from . import session_capture
    src, label = normalize("screen", source)
    now = time.time()
    _preview_times[:] = [t for t in _preview_times if now - t < 60]
    if len(_preview_times) >= PREVIEW_PER_MIN:
        raise SessionError("preview_rate_limited", M("session.preview_rate_limited", per_min=str(PREVIEW_PER_MIN)), 429, retryable=True)
    _preview_times.append(now)
    try:
        scr = session_capture.Screen(src)
        img = scr.read()
    except Exception as e:                                               # noqa: BLE001
        raise SessionError("capture_failed", M("session.capture_failed", reason=type(e).__name__), 409, retryable=True) from e
    h, w = img.shape[:2]
    side = max(160, min(int(max_side or PREVIEW_MAX_SIDE), PREVIEW_MAX_SIDE))
    sc = min(1.0, side / max(h, w))
    small = img if sc == 1.0 else cv2.resize(img, (max(1, round(w * sc)), max(1, round(h * sc))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise SessionError("capture_failed", M("session.preview_failed"), 409, retryable=True)
    x, y = (int(scr.rect[0]), int(scr.rect[1])) if scr.rect else (0, 0)
    return buf.tobytes(), {"mode": src["mode"], "label": label, "screen_rect": [x, y, int(w), int(h)], "preview_size": [int(small.shape[1]), int(small.shape[0])],
                           "scale": round(small.shape[1] / w, 6), "stored": False,
                           "note": M("session.preview.note")}


def region_from(info: dict, px: float, py: float, pw: float, ph: float) -> list:
    """A rectangle in preview coordinates → the rect of a session region (screen coordinates, integers)"""
    x, y, w, h = info["screen_rect"]
    s = float(info["scale"])
    rx, ry = x + int(round(px / s)), y + int(round(py / s))
    rw, rh = int(round(pw / s)), int(round(ph / s))
    rx, ry = max(x, min(rx, x + w - 1)), max(y, min(ry, y + h - 1))
    return [rx, ry, max(1, min(rw, x + w - rx)), max(1, min(rh, y + h - ry))]


def _atomic(path: Path, data: bytes):
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _checked_jpeg(data: bytes) -> tuple[bytes, int, int, float]:
    """Checks a frame sent by the app: it is JPEG, decodes to the end, and its size is within range. If large, it is shrunk and re-encoded. → (JPEG, width, height, scale)"""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        if im.format != "JPEG":
            raise ValueError("not jpeg")
        w, h = im.size
        if min(w, h) < MIN_SIDE or max(w, h) > APP_SRC_MAX_SIDE:
            raise SessionError("frame_invalid", M("session.frame_size_out_of_range", width=str(w), height=str(h), min_side=str(MIN_SIDE), max_side=str(APP_SRC_MAX_SIDE)), 400)
        im.load()                                                        # decode to the end — truncated images are not put in the buffer
    except SessionError:
        raise
    except Exception as e:                                               # noqa: BLE001
        raise SessionError("frame_invalid", M("session.frame_not_jpeg"), 400) from e
    scale = 1.0
    if max(w, h) > APP_MAX_SIDE:
        scale = APP_MAX_SIDE / max(w, h)
        im = im.convert("RGB").resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.BILINEAR)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        data, (w, h) = buf.getvalue(), im.size
    return data, int(w), int(h), round(scale, 4)


class AppFeed:
    """Writes frames the app sends into the ring buffer in the same shape as the helper (session_capture.py): f<number>.jpg · state.json"""

    def __init__(self, d: Path, sid: str, fps: float, buffer_s: float):
        self.d, self.fps = Path(d), float(fps)
        self.keep = max(2, int(round(float(buffer_s) * self.fps)))
        self.seq, self.t_first, self.index, self.last = 0, None, [], []
        self.lock = threading.Lock()
        self.state = {"session_id": sid, "pid": os.getpid(), "seq": 0, "started_at": time.time(), "state": "starting", "fed_by": "app"}
        self._put()

    def _put(self, **kw):
        self.state.update(kw)
        _atomic(self.d / "state.json", json.dumps(self.state).encode())

    def push(self, data: bytes) -> dict:
        now = time.time()
        with self.lock:
            if self.last and now - self.last[-1] < 0.7 / self.fps:        # processing rate cap — frames that arrive too fast are dropped (not queued)
                return {"accepted": False, "reason": "too_fast", "seq": self.seq}
            data, w, h, scale = _checked_jpeg(data)
            self.seq += 1
            seq = self.seq
            self.t_first = self.t_first or now
            _atomic(self.d / f"f{seq:08d}.jpg", data)
            if seq > self.keep:
                (self.d / f"f{seq - self.keep:08d}.jpg").unlink(missing_ok=True)
            self.index = (self.index + [[seq, round(now - self.t_first, 3), round(now, 3)]])[-self.keep:]
            self.last = (self.last + [now])[-int(max(2, self.fps * 3)):]
            actual = (len(self.last) - 1) / (self.last[-1] - self.last[0]) if len(self.last) > 1 and self.last[-1] > self.last[0] else 0.0
            self._put(state="active", seq=seq, first_seq=max(1, seq - self.keep + 1), ts=now, t_rel=round(now - self.t_first, 3), t_first=self.t_first,
                      width=w, height=h, scale=scale, fps_actual=round(actual, 2), error=None, rect=None, index=self.index)
            return {"accepted": True, "seq": seq, "width": w, "height": h}


def _hex(s: str) -> int:
    try:
        return int(s, 16) if s.startswith("0x") else int(s)
    except ValueError:
        return -1


class SessionManager:
    def __init__(self, python: str | None = None):
        self.python = python or sys.executable
        self.lock = threading.RLock()
        self.recs: dict = {}
        self.procs: dict = {}
        self.root = spool_root() / f"p{os.getpid()}"                     # separate per process — buffers of other servers (tests, etc.) are not touched
        self._sweep()

    @staticmethod
    def _sweep():
        """Cleans up buffers (memory) left by dead servers"""
        for d in spool_root().glob("p*"):
            try:
                os.kill(int(d.name[1:]), 0)
            except (ValueError, ProcessLookupError):
                shutil.rmtree(d, ignore_errors=True)
            except PermissionError:
                pass

    # ── start·stop ──
    def start(self, kind: str, source: dict, fps=None, buffer_s=None) -> dict:
        src, label = normalize(kind, source or {})
        named = {"label": i18n.source_text(label)}
        i18n.keep(named, "label", label)                                 # write the name (source text + side field) first — if the name cannot be written, stop before creating the buffer · helper
        try:
            fps = float(fps) if fps is not None else FPS_DEFAULT
            buf = float(buffer_s) if buffer_s is not None else BUFFER_DEFAULT
        except (TypeError, ValueError) as e:
            raise SessionError("bad_request", M("session.fps_buffer_not_number"), 400) from e
        if not (FPS_MIN <= fps <= FPS_MAX and BUFFER_MIN <= buf <= BUFFER_MAX):
            raise SessionError("bad_request", M("session.fps_buffer_out_of_range", fps_min=f"{FPS_MIN:g}", fps_max=f"{FPS_MAX:g}", buffer_min=f"{BUFFER_MIN:g}", buffer_max=f"{BUFFER_MAX:g}"), 400)
        claim = STREAM_CLAIM if src.get("_sdp") else contextlib.nullcontext()
        with claim:                                                      # a camera-node stream: device search checks the sessions under the same claim
            if src.get("_sdp"):
                src, _ = normalize(kind, source or {})                   # again inside the claim — device search may have taken the stream since the first check
            with self.lock:
                self.reap()
                if sum(1 for r in self.recs.values() if r["state"] in ("starting", "active", "stalled")) >= MAX_SESSIONS:
                    raise SessionError("too_many_sessions", M("session.too_many", max=str(MAX_SESSIONS)), 409)
                if src.get("_sdp") and any(r["state"] in ("starting", "active", "stalled") and (r.get("source") or {}).get("device") == src["device"] for r in self.recs.values()):
                    raise SessionError("source_in_use", M("session.stream_in_use", name=str(src["device"][len("stream:"):])), 409)   # one RTP port has one receiver
                sid = new_id("sess")
                d = self.root / sid
                d.mkdir(parents=True, mode=0o700)
                proc = None
                try:
                    os.chmod(spool_root(), 0o700)
                    (d / "config.json").write_text(json.dumps({"session_id": sid, "kind": kind, "source": src, "fps": fps, "buffer_s": buf}), encoding="utf-8")
                    if src.get("from") == "app":                                 # no helper — the app sends frames. It becomes active when the first frame arrives
                        now = time.time()
                        rec = {"session_id": sid, "kind": kind, "state": "starting", "label": named["label"], "fps": fps, "buffer_s": buf, "source": dict(src),
                               "created_at": device.now(), "_t0": now, "_used": now, "_dir": str(d), "_feed": AppFeed(d, sid, fps, buf), "_token": secrets.token_urlsafe(24),
                               **{k: v for k, v in named.items() if k == i18n.SIDE}}
                        self.recs[sid] = rec
                    else:
                        with open(d / "helper.log", "ab") as log:
                            proc = subprocess.Popen([self.python, str(HELPER), str(d)], stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
                        now = time.time()
                        rec = {"session_id": sid, "kind": kind, "state": "starting", "label": named["label"], "fps": fps, "buffer_s": buf,
                               "source": {k: v for k, v in src.items() if k != "display" and not k.startswith("_")}, "created_at": device.now(), "_t0": now, "_used": now, "_dir": str(d),
                               **{k: v for k, v in named.items() if k == i18n.SIDE}}
                        self.recs[sid], self.procs[sid] = rec, proc
                except BaseException:                                         # if it fails before being promoted to a session (settings file · helper launch), the launched helper and buffer folder are not left behind
                    if proc is not None:
                        try:
                            os.killpg(proc.pid, signal.SIGTERM)
                        except OSError:
                            pass
                    shutil.rmtree(d, ignore_errors=True)
                    raise
                if src.get("from") == "app":
                    return self._public(rec, self._state(sid))
        deadline = time.time() + 6.0                                     # wait for the first frame or a failure
        while time.time() < deadline:
            st = self._state(sid)
            if st.get("state") in ("active", "failed") or proc.poll() is not None:
                break
            time.sleep(0.1)
        rec = self.get(sid)
        if rec["state"] == "failed":
            err = rec.get("error") or "start_failed"
            self.stop(sid, "failed")
            names = {"camera_open_failed": M("session.start_failed.camera_open"), "window_not_found": M("session.start_failed.window")}
            raise SessionError("session_start_failed", names.get(err) or M("session.start_failed.other", reason=str(err)), 502, retryable=True)
        return rec

    def stop(self, sid: str, reason: str = "user") -> dict:
        with self.lock:
            rec = self.recs.get(sid)
            if rec is None:
                raise SessionError("session_not_found", M("session.not_found", session_id=str(sid)), 404)
            proc = self.procs.pop(sid, None)
            if proc and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
            shutil.rmtree(rec["_dir"], ignore_errors=True)               # delete the buffer — only registered captures·clips·evidence remain
            if rec["state"] not in ("stopped", "failed"):
                rec.update(state="failed" if reason == "failed" else "stopped", stopped_at=device.now(), stop_reason=reason)
            return self._public(rec)

    def stop_all(self):
        for sid in list(self.recs):
            try:
                self.stop(sid, "server_shutdown")
            except SessionError:
                pass

    def reap(self):
        """Cleans up idle·maximum-time·exited-helper sessions (called on every query)"""
        now = time.time()
        for sid, rec in list(self.recs.items()):
            if rec["state"] in ("stopped", "failed"):
                continue
            proc = self.procs.get(sid)
            if rec.get("_feed") is not None and now - (self._state(sid).get("ts") or rec["_t0"]) > APP_GONE_S:
                rec.update(error="app_stopped_sending")                    # the app closed or stopped capturing — free the slot
                self.stop(sid, "source_ended")
            elif proc is not None and proc.poll() is not None:
                st = self._state(sid)
                rec.update(error=st.get("error") or f"helper_exit_{proc.returncode}")
                self.stop(sid, "source_ended" if st.get("error") in ("source_ended", "window_closed") else "failed")
            elif now - rec["_t0"] > MAX_AGE_S:
                self.stop(sid, "max_age")
            elif now - rec["_used"] > IDLE_STOP_S:
                self.stop(sid, "idle")

    # ── queries ──
    def _state(self, sid: str) -> dict:
        rec = self.recs.get(sid)
        if not rec:
            return {}
        try:
            return json.loads((Path(rec["_dir"]) / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _public(self, rec: dict, st: dict | None = None) -> dict:
        """Session → a copy visible outside. The name's side field (i18n.SIDE) is kept — where it goes out (service), i18n.show turns it into the name in the requested language and removes the side field."""
        st = st or {}
        out = {k: v for k, v in rec.items() if not k.startswith("_") or k == i18n.SIDE}
        if rec["state"] in ("starting", "active", "stalled"):
            age = time.time() - st["ts"] if st.get("ts") else None
            stream_gap = st.get("state") == "stalled" and str((rec.get("source") or {}).get("device") or "").startswith("stream:")   # a camera-node stream that has not sent a frame yet reads as cut off, not as starting
            state = "failed" if st.get("state") == "failed" else (("stalled" if stream_gap else "starting") if not st.get("seq") else ("stalled" if (age is not None and age > STALL_S) or st.get("state") == "stalled" else "active"))
            rec["state"] = out["state"] = state
            out.update(frames=st.get("seq", 0), buffered=len(st.get("index") or []), width=st.get("width"), height=st.get("height"),
                       fps_actual=st.get("fps_actual"), last_frame_age_s=round(age, 2) if age is not None else None,
                       t_rel=st.get("t_rel"), error=st.get("error"),
                       idle_stop_in_s=max(0, round(IDLE_STOP_S - (time.time() - rec["_used"]))), max_age_in_s=max(0, round(MAX_AGE_S - (time.time() - rec["_t0"]))))
            if st.get("rect"):
                out["source"] = {**out["source"], "rect": st["rect"]}
        return out

    def get(self, sid: str) -> dict:
        with self.lock:
            self.reap()
            rec = self.recs.get(sid) if valid_id(sid or "") else None
            if rec is None:
                raise SessionError("session_not_found", M("session.not_found", session_id=str(sid)), 404)
            return self._public(rec, self._state(sid))

    def hold_state(self, device: str) -> str | None:
        """Who holds this source (stream:<name>), read without the manager lock — device search asks this on the server's event loop, and a stop holds the lock while its
        helper exits. None · 'held' (a live session receives it) · 'stopping' (its stop is under way: the helper still holds the port for
        a moment) · 'overdue' (past its idle stop or maximum age: the next reap stops it). A record put in under STREAM_CLAIM is seen by anyone who takes the claim after it."""
        now, out = time.time(), None
        for sid, r in list(self.recs.items()):
            if r.get("state") not in ("starting", "active", "stalled") or (r.get("source") or {}).get("device") != device:
                continue
            p = self.procs.get(sid)
            if p is not None and p.poll() is not None:
                continue                                               # its helper is gone — the next reap closes the record
            if p is None:
                out = out or "stopping"                                # the stop took the helper out and waits for it to exit
            elif now - r.get("_t0", now) > MAX_AGE_S or now - r.get("_used", now) > IDLE_STOP_S:
                out = out or "overdue"
            else:
                return "held"
        return out

    def holds(self, device: str) -> bool:
        return self.hold_state(device) is not None

    def list(self) -> list:
        with self.lock:
            self.reap()
            return [self._public(r, self._state(s)) for s, r in self.recs.items()]

    def active(self, sid: str) -> dict:
        rec = self.get(sid)
        if rec["state"] not in ("active", "stalled"):
            raise SessionError("session_not_active", M("session.not_active", state=str(rec["state"])), 409)
        return rec

    def touch(self, sid: str):
        with self.lock:
            if sid in self.recs:
                self.recs[sid]["_used"] = time.time()

    def spool(self, sid: str) -> str:
        return self.recs[sid]["_dir"]

    # ── frames the app sends ──
    def ingest(self, sid: str) -> dict | None:
        """For a session the app sends: how to send and the token. The token lives only in memory (only the side that started the session knows it)."""
        rec = self.recs.get(sid)
        if not rec or rec.get("_feed") is None or rec["state"] in ("stopped", "failed"):
            return None
        return {**app_ingest(sid, rec["fps"]), "token": rec["_token"]}

    def push(self, sid: str, token, data: bytes) -> dict:
        with self.lock:
            rec = self.recs.get(sid) if valid_id(sid or "") else None
            if rec is None:
                raise SessionError("session_not_found", M("session.not_found", session_id=str(sid)), 404)
            feed = rec.get("_feed")
            if feed is None:
                raise SessionError("session_not_app_fed", M("session.not_app_fed"), 409)
            if not (isinstance(token, str) and hmac.compare_digest(token.encode(), rec["_token"].encode())):
                raise SessionError("session_token_invalid", M("session.token_invalid"), 403)
            if rec["state"] in ("stopped", "failed"):
                raise SessionError("session_not_active", M("session.not_active", state=str(rec["state"])), 409)
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise SessionError("frame_invalid", M("session.frame_empty"), 400)
        if len(data) > APP_MAX_BYTES:
            raise SessionError("frame_too_large", M("session.frame_too_large", bytes=str(len(data)), max_bytes=str(APP_MAX_BYTES)), 413)
        return feed.push(bytes(data))

    # ── taking from the buffer ──
    def frame(self, sid: str, seconds_ago: float = 0.0, at_ts: float | None = None) -> tuple[bytes, dict]:
        """Question-time frame (JPEG, buffer index entry). seconds_ago = seconds before the newest frame (within the buffer range).
        With at_ts, the frame closest to that time (wall clock) — after the newest frame gives the newest, before the buffer gives capture_out_of_range.
        (seconds_ago counts from 'the newest frame', so after input pauses briefly it diverges from 'seconds ago' by the wall clock — a side that knows the time uses at_ts)"""
        self.active(sid)
        st = self._state(sid)
        idx = st.get("index") or []
        if not idx:
            raise SessionError("session_no_frames", M("session.no_frames_yet"), 409, retryable=True)
        want = min(float(at_ts), idx[-1][2]) if at_ts is not None else idx[-1][2] - max(0.0, float(seconds_ago))
        if want < idx[0][2] - 0.5:
            raise SessionError("capture_out_of_range", M("session.out_of_buffer", seconds=f"{idx[-1][2] - idx[0][2]:.1f}"), 400)
        for seq, t_rel, ts in sorted(idx, key=lambda e: abs(e[2] - want)):   # closest frames first (ones just deleted are skipped)
            p = Path(self.recs[sid]["_dir"]) / f"f{seq:08d}.jpg"
            try:
                data = p.read_bytes()
            except OSError:
                continue
            self.touch(sid)
            return data, {"seq": seq, "t_rel": t_rel, "ts": ts, "scale": st.get("scale", 1.0)}
        raise SessionError("session_no_frames", M("session.frame_read_failed"), 409, retryable=True)

    def clip(self, sid: str, seconds: float) -> list:
        """Buffer frames of the last seconds seconds [(path, seq, t_rel, ts)] — in time order"""
        self.active(sid)
        idx = self._state(sid).get("index") or []
        if len(idx) < 2:
            raise SessionError("session_no_frames", M("session.clip_too_few_frames"), 409, retryable=True)
        lo = idx[-1][2] - float(seconds)
        d = Path(self.recs[sid]["_dir"])
        out = [(d / f"f{seq:08d}.jpg", seq, t_rel, ts) for seq, t_rel, ts in idx if ts >= lo - 1e-3]
        self.touch(sid)
        return out
