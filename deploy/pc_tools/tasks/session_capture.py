#!/usr/bin/env python3
"""Capture helper process for a live session — one per session.

  python session_capture.py <session folder>

Reads config.json in the session folder (under /dev/shm, in memory), writes frames as f<seq>.jpg and keeps only the most recent `buffer` frames (ring buffer).
Writes the last frame number, time, size, actual rate and errors to state.json. Nothing is written to disk.
Ends when the server sends SIGTERM (stop) or when the server dies (PDEATHSIG).

Inputs:
- camera: {"device": 0 | "/dev/video0" | "rtsp://…"} — OpenCV. {"file": path, "loop": bool} is for tests (played at real-time speed).
- screen: {"mode": "full" | "window" | "region", "display": ":1", "rect": [x, y, w, h], "window_id": "0x…"}
  Grabs a screen rectangle on X11. window re-reads the current position and size of the window ID every second and follows it (if covered, whatever covers it is captured).
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

STOP = False
PUMPING = False             # a camera-node stream pump thread runs — the helper then leaves with os._exit (see the end of this file)
STREAM_GAP_MS = 2500        # camera-node streams: a read that waits this long had no packets (the source device stopped sending)


def _stop(*_):
    global STOP
    STOP = True


def _atomic(path: Path, data: bytes):
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def window_rect(window_id: str, display: str) -> tuple | None:
    """Screen coordinates of the window (x, y, w, h) — xwininfo. None if there is no window"""
    try:
        out = subprocess.run(["xwininfo", "-display", display, "-id", str(window_id)], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    g = {k: int(v) for k, v in re.findall(r"(Absolute upper-left X|Absolute upper-left Y|Width|Height):\s+(-?\d+)", out)}
    if len(g) < 4 or g["Width"] <= 0 or g["Height"] <= 0:
        return None
    return g["Absolute upper-left X"], g["Absolute upper-left Y"], g["Width"], g["Height"]


class Screen:
    def __init__(self, src: dict):
        from PIL import ImageGrab
        self.grab = ImageGrab.grab
        self.display = src.get("display") or os.environ.get("DISPLAY") or ":0"
        self.mode = src["mode"]
        self.window_id = src.get("window_id")
        self.rect = tuple(int(v) for v in src["rect"]) if src.get("rect") else None
        self.checked = 0.0
        if self.mode == "window":
            self.rect = window_rect(self.window_id, self.display)
            if self.rect is None:
                raise RuntimeError("window_not_found")
            self.checked = time.time()

    def read(self):
        if self.mode == "window" and time.time() - self.checked >= 1.0:   # follows the window even when it is moved or resized
            r = window_rect(self.window_id, self.display)
            self.checked = time.time()
            if r is None:
                raise RuntimeError("window_closed")
            self.rect = r
        x, y, w, h = self.rect
        im = self.grab(bbox=(x, y, x + w, y + h), xdisplay=self.display)
        return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


class Camera:
    def __init__(self, src: dict):
        self.file = src.get("file")
        self.loop = bool(src.get("loop"))
        self.stream = src.get("_sdp")                                   # a camera-node stream: another device pushes RTP to this PC, described by the .sdp the server received
        dev = self.file or self.stream or src.get("device", 0)
        if isinstance(dev, str) and dev.isdigit():
            dev = int(dev)
        self.dev = dev
        self.live = not self.file and (isinstance(dev, int) or str(dev).startswith("/dev/video"))     # a camera plugged into this PC (V4L2)
        if self.stream:                                                 # same options as the device-search runner (search_inference) — the FFmpeg backend opens an .sdp only if rtp/udp is allowed
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "protocol_whitelist;file,rtp,udp"   # this helper captures one session only, so the process-wide setting is its own
            self.cap = self._open_stream()
            self._latest, self._seq, self._served, self._lock = None, 0, 0, threading.Lock()
        else:
            self.cap = cv2.VideoCapture(dev)
        if not self.cap.isOpened():
            raise RuntimeError("camera_open_failed")
        if self.live:
            self._tune()
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 0) or 30.0
        self.t0, self.n, self.last = time.time(), 0, 0.0
        if self.stream and not STOP:                                    # started last: from here on only the pump touches self.cap (VideoCapture is not thread-safe)
            global PUMPING
            PUMPING = True
            threading.Thread(target=self._pump, daemon=True).start()

    def _tune(self):
        """Opens a plugged-in camera in a usable state (measured with a real webcam: the default was 640x480 uncompressed, and reading at 5 frames per second the scene lagged 0.8 s).
        - Requests 1920x1080 compressed (MJPG) — a larger frame arrives at the same rate. Devices that cannot provide it stay at a nearby size or the default.
        - Shrinks the driver buffer to one frame — reads the frame just taken, not stale buffered ones.
        If reading fails with the requested settings, it reopens with the defaults (only the buffer is shrunk)."""
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        ok, img = self.cap.read()
        if not ok or img is None:
            self.cap.release()
            self.cap = cv2.VideoCapture(self.dev)
            if not self.cap.isOpened():
                raise RuntimeError("camera_open_failed")
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    def _open_stream(self):
        params = [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, STREAM_GAP_MS]
        if hasattr(cv2, "CAP_PROP_N_THREADS"):                          # one decoder thread: H.264 frame threading holds ~1 frame per thread — with OpenCV's default (16 on a 32-CPU PC)
            params += [cv2.CAP_PROP_N_THREADS, 1]                       # the newest frame was ~1 s old
        return cv2.VideoCapture(self.stream, cv2.CAP_FFMPEG, params)

    def _pump(self):
        """Camera-node streams: read every frame as it arrives and keep only the newest. A session reads 1–10 frames a second while the device sends 15–30, so
        unread frames would pile up in FFmpeg's buffers — the picture falls further behind, and after the sender stops the backlog still plays for seconds
        (measured: 44 old frames over 9 s at 5 fps). A read that waited for its timeout had no packets, yet FFmpeg still hands back a frame then and
        flushes a decoded one after it — both from before the gap. So a gap closes the capture and opens a fresh one: nothing old comes back, and when the device
        sends again (a key frame with its headers every second — ops/stream_camera.sh) the picture returns."""
        cap = self.cap
        while not STOP:
            t = time.time()
            ok, img = cap.read()
            if ok and img is not None and time.time() - t < STREAM_GAP_MS / 1000 * 0.8:
                with self._lock:
                    self._latest, self._seq = img, self._seq + 1
                continue
            cap.release()
            cap = self._open_stream()
            while not STOP and not cap.isOpened():
                time.sleep(0.5)
                cap = self._open_stream()
        cap.release()

    def _stream_read(self):
        """The newest frame the pump has not handed out yet — or stream_no_data if none arrives within STREAM_GAP_MS (the source device stopped sending)"""
        end = time.time() + STREAM_GAP_MS / 1000
        while time.time() < end and not STOP:
            with self._lock:
                if self._seq > self._served:
                    self._served = self._seq
                    return self._latest
            time.sleep(0.01)
        raise RuntimeError("stream_no_data")

    def read(self):
        if self.stream:
            return self._stream_read()
        if self.file:                                               # file: skips ahead to the frame for the current time, to keep real-time speed
            target = int((time.time() - self.t0) * self.fps)
            while self.n < target:
                if not self.cap.grab():
                    if not self.loop:
                        raise RuntimeError("source_ended")
                    self.cap.release()
                    self.cap = cv2.VideoCapture(self.dev)
                    self.t0, self.n, target = time.time(), 0, 0
                    break
                self.n += 1
        if self.live and time.time() - self.last > 2.0 / self.fps:      # when reading slower than the camera: drop the one frame left in the buffer (from the last cycle) and take the current one
            self.cap.grab()
        ok, img = self.cap.read()
        self.last = time.time()
        self.n += 1
        if not ok or img is None:
            if self.file and self.loop:
                self.cap.release()
                self.cap = cv2.VideoCapture(self.dev)
                self.t0, self.n = time.time(), 0
                ok, img = self.cap.read()
            if not ok or img is None:
                raise RuntimeError("source_ended" if self.file else "camera_read_failed")
        return img


def gives_up(err: str, fails: int, fps: float) -> bool:
    """Does the helper end after this failed read. A camera-node stream gap (stream_no_data) never counts toward the 'too many failed reads' limit — the device may
    send again, and the session stays stalled until the user stops it, the idle stop or the maximum age."""
    return err in ("source_ended", "window_closed") or (fails > fps * 30 and err != "stream_no_data")


def main(argv) -> int:
    d = Path(argv[1])
    cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)             # ends together with the server if it dies
    except OSError:
        pass
    fps = float(cfg.get("fps") or 5.0)
    keep = max(2, int(round(float(cfg.get("buffer_s") or 15.0) * fps)))
    max_side = int(cfg.get("max_side") or 1920)
    state = {"session_id": cfg["session_id"], "pid": os.getpid(), "seq": 0, "started_at": time.time(), "state": "starting"}

    def put_state(**kw):
        state.update(kw)
        _atomic(d / "state.json", json.dumps(state).encode())

    put_state()
    try:
        src = Screen(cfg["source"]) if cfg["kind"] == "screen" else Camera(cfg["source"])
    except Exception as e:                                             # noqa: BLE001
        put_state(state="failed", error=str(e) or type(e).__name__)
        return 2
    seq, t_first, fails, last, index = 0, None, 0, [], []
    period = 1.0 / fps
    nxt = time.time()
    while not STOP:
        now = time.time()
        if now < nxt:
            time.sleep(min(0.05, nxt - now))
            continue
        nxt = max(nxt + period, now - period)                          # when behind, do not catch up; go to the next cycle (rate cap)
        try:
            img = src.read()
            fails = 0
        except RuntimeError as e:
            fails += 1
            put_state(state="stalled", error=str(e), stalled_at=now)   # input stalled — the server shows it as the state
            if gives_up(str(e), fails, fps):
                return 3
            time.sleep(0.5)
            continue
        except Exception as e:                                         # noqa: BLE001
            put_state(state="failed", error=f"{type(e).__name__}: {e}"[:200])
            return 4
        h, w = img.shape[:2]
        s = min(1.0, max_side / max(h, w))
        if s < 1.0:
            img = cv2.resize(img, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            continue
        seq += 1
        t_first = t_first or now
        _atomic(d / f"f{seq:08d}.jpg", buf.tobytes())
        old = d / f"f{seq - keep:08d}.jpg"
        if seq > keep and old.exists():
            old.unlink(missing_ok=True)
        index = (index + [[seq, round(now - t_first, 3), round(now, 3)]])[-keep:]      # [number, seconds since session start, timestamp] of the frames in the buffer
        last = (last + [now])[-int(max(2, fps * 3)):]
        actual = (len(last) - 1) / (last[-1] - last[0]) if len(last) > 1 and last[-1] > last[0] else 0.0
        put_state(state="active", seq=seq, first_seq=max(1, seq - keep + 1), ts=now, t_rel=round(now - t_first, 3), t_first=t_first,
                  width=int(img.shape[1]), height=int(img.shape[0]), scale=round(s, 4), fps_actual=round(actual, 2), error=None,
                  rect=list(getattr(src, "rect", None) or []) or None, index=index)
    put_state(state="stopped")
    return 0


if __name__ == "__main__":
    code = main(sys.argv)
    if PUMPING:                     # the daemon pump is usually inside OpenCV; when that call returns during interpreter finalization the process aborts (SIGABRT/SIGSEGV).
        sys.stdout.flush()          # The final state is already written, so leave without finalization
        sys.stderr.flush()
        os._exit(code)
    sys.exit(code)
