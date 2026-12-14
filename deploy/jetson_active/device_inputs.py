#!/usr/bin/env python3
"""device_inputs.py — the analysis device's **video input list** with stable IDs.

    python3 device_inputs.py [--dirs ~ ~/testvids ~/uploads <runtime>/uploads]

Output, one JSON line:
  { observed_at, device, inputs: [ {source_id, type: camera|file, name, runner_input, available, ...} ], dirs_scanned, note }

A camera ID is **bus path (usb-…) + name**, not /dev/videoN — it stays the same across reboots as long as it is plugged into the same port. When one device exposes several nodes
(capture + metadata), only the capture node is listed (by the Video Capture capability if v4l2-ctl is present, otherwise the first node per device). runner_input is the value the runner
takes (camera = number N, file = absolute path). Files are looked for only in set folders (the whole device is not searched). available is **whether it exists at query time**.
"""
import argparse
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import texts

VIDEO_EXT = (".mp4", ".mov", ".avi", ".mkv", ".h264", ".ts", ".m4v", ".webm")


def _read(path: str) -> str:
    try:
        return open(path, encoding="utf-8", errors="ignore").read().strip()
    except OSError:
        return ""


def cameras() -> list:
    out, seen_bus = [], {}
    have_v4l2 = bool(shutil.which("v4l2-ctl"))
    nodes = sorted(glob.glob("/sys/class/video4linux/video*"), key=lambda p: int(re.sub(r"\D", "", p) or 0))
    for node in nodes:
        n = int(re.sub(r"\D", "", os.path.basename(node)) or 0)
        name = _read(f"{node}/name") or f"video{n}"
        try:
            dev_link = os.readlink(f"{node}/device")
        except OSError:
            dev_link = ""
        bus = os.path.basename(dev_link.rstrip("/")) or _read(f"{node}/device/../busnum") or "unknown"
        cap = None
        if have_v4l2:
            try:
                info = subprocess.run(["v4l2-ctl", "--device", f"/dev/video{n}", "--all"], capture_output=True, text=True, timeout=3).stdout
                cap = "Video Capture" in info.split("Device Caps")[-1] if "Device Caps" in info else ("Video Capture" in info)
            except (OSError, subprocess.SubprocessError):
                cap = None
        key = f"{bus}:{name}"
        first_of_device = key not in seen_bus
        seen_bus.setdefault(key, n)
        is_capture = cap if cap is not None else first_of_device            # without v4l2-ctl, treat the first node per device as the capture node
        if not is_capture:
            continue
        out.append({"source_id": f"cam:{bus}:{name}", "type": "camera", "name": name, "node": f"/dev/video{n}", "bus": bus,
                    "runner_input": str(n), "available": os.path.exists(f"/dev/video{n}"),
                    "capture_verified": cap is not None, "observed_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    return out


def files(dirs: list) -> tuple[list, list]:
    out, scanned = [], []
    home = os.path.expanduser("~")
    for d in dirs:
        d = os.path.expanduser(d)
        if not os.path.isdir(d):
            continue
        scanned.append(d)
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in names:
            if not fn.lower().endswith(VIDEO_EXT):
                continue
            p = os.path.join(d, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            rel = "~" + p[len(home):] if p.startswith(home) else p
            out.append({"source_id": f"file:{rel}", "type": "file", "name": fn, "path": p, "dir": d,
                        "size_mb": round(st.st_size / 1e6, 1), "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                        "runner_input": p, "available": True})
    return out, scanned


def main() -> int:
    ap = argparse.ArgumentParser()
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--dirs", nargs="*", default=["~", "~/testvids", "~/uploads", os.path.join(here, "uploads")])
    a = ap.parse_args()
    extra = [d for d in (os.environ.get("EFANTAS_INPUT_DIRS") or "").split(":") if d.strip()]   # extra folders (PC local runtime etc.)
    a.dirs = list(a.dirs) + [d for d in extra if d not in a.dirs]
    fl, scanned = files(a.dirs)
    streams = []
    sdir = os.path.join(here, "streams")                      # SDP of RTP streams received from camera nodes (created by the server's /api/inputs/stream)
    if os.path.isdir(sdir):
        for fn in sorted(os.listdir(sdir)):
            if fn.endswith(".sdp"):
                p = os.path.join(sdir, fn)
                streams.append({"source_id": f"stream:{fn[:-4]}", "type": "stream", "name": fn[:-4], "path": p, "runner_input": p,
                                "available": None, "note": texts.t("device_inputs.rtp_note")})
    inputs = cameras() + fl + streams
    print(json.dumps({"observed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "device": socket.gethostname(), "inputs": inputs,
                      "dirs_scanned": scanned, "v4l2_ctl": bool(shutil.which("v4l2-ctl")),
                      "note": texts.t("device_inputs.note")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
