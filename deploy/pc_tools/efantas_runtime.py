#!/usr/bin/env python3
"""efantas_runtime.py — status · start · stop of this PC's Efantas operations server (runtime) as one line of JSON.

    python3 deploy/pc_tools/efantas_runtime.py status [--port 8790]
    python3 deploy/pc_tools/efantas_runtime.py start|stop|restart
    python3 deploy/pc_tools/efantas_runtime.py paths

Called when the app could not find the server with 'Find on this PC'. Uses only the standard library (runs even without the server venv);
its sentences come from the sentence machinery (tasks.i18n, standard library only, found next to this file).
status response:
  { installed: bool,            # is there a systemd user service unit efantas-ops
    service: "efantas-ops", active: bool, enabled: bool,
    port, listening: bool,       # is the port open (also catches a server started by hand, regardless of the service)
    health: {ok, code, instance_id, mode, ...}|null,   # GET /api/health response (when listening)
    python: <the unit's Python executable>|null, repo: <working folder>|null,
    how_to_start: [...], how_to_install: [...] }
Honest note: 'active' is systemd's answer and 'listening/health' is the actual response — if they differ, the service is starting up or dying.
"""
import argparse
import json
import os
import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

from tasks import i18n  # standard-library-only sentence machinery (deploy/pc_tools/tasks) — this script's folder is on sys.path

SERVICE = "efantas-ops"
UNIT = Path.home() / ".config/systemd/user" / f"{SERVICE}.service"
REPO = Path(__file__).resolve().parents[2]


def _run(cmd: list, timeout: float = 10.0) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "").strip() or (r.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 127, f"{type(e).__name__}: {e}"


def _systemctl(*args) -> tuple[int, str]:
    return _run(["systemctl", "--user", *args])


def _unit_info() -> dict:
    if not UNIT.exists():
        return {"installed": False, "python": None, "repo": None, "port_in_unit": None}
    txt = UNIT.read_text(encoding="utf-8", errors="ignore")
    m_exec = re.search(r"^ExecStart=(\S+)\s+.*?--port\s+(\d+)", txt, re.M)
    m_wd = re.search(r"^WorkingDirectory=(.+)$", txt, re.M)
    return {"installed": True, "python": (m_exec.group(1) if m_exec else None),
            "port_in_unit": (int(m_exec.group(2)) if m_exec else None), "repo": (m_wd.group(1).strip() if m_wd else None)}


def _listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _health(port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8"))
            return {k: d.get(k) for k in ("ok", "service", "code", "instance_id", "mode", "started_at", "uptime_s")}
    except Exception:                                          # noqa: BLE001  no response = null
        return None


def status(port: int) -> dict:
    u = _unit_info()
    port = port or u.get("port_in_unit") or 8790
    rc_a, out_a = _systemctl("is-active", SERVICE) if u["installed"] else (3, "not-installed")
    rc_e, out_e = _systemctl("is-enabled", SERVICE) if u["installed"] else (1, "not-installed")
    listening = _listening(port)
    return {**u, "service": SERVICE, "active": rc_a == 0, "state": out_a, "enabled": rc_e == 0, "port": port,
            "listening": listening, "health": _health(port) if listening else None,
            "how_to_start": ([f"systemctl --user start {SERVICE}"] if u["installed"] else
                             [i18n.t("efantas_runtime.status.how_to_start_install", repo=str(REPO))]),
            "how_to_install": [f"bash {REPO}/deploy/install_pc.sh --help"],
            "note": i18n.t("efantas_runtime.status.note")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=["status", "start", "stop", "restart", "paths"])
    ap.add_argument("--port", type=int, default=0, help="Port to check (default: the unit's --port, or 8790 if absent)")
    ap.add_argument("--wait", type=float, default=30.0, help="Maximum seconds to wait for health after start/restart")
    a = ap.parse_args()
    if a.action == "paths":
        print(json.dumps({"repo": str(REPO), "unit": str(UNIT), "venv_default": str(Path.home() / ".efantas/venv"),
                          "app_default": str(Path.home() / ".local/opt/efantas/desktop"),
                          "data": os.environ.get("EFANTAS_HOME") or str(Path.home() / "efantas_events")}, ensure_ascii=False)); return 0
    if a.action == "status":
        print(json.dumps(status(a.port), ensure_ascii=False)); return 0
    u = _unit_info()
    if not u["installed"]:
        print(json.dumps({"ok": False, "error": i18n.t("efantas_runtime.main.not_installed"), **status(a.port)}, ensure_ascii=False)); return 1
    rc, out = _systemctl(a.action, SERVICE)
    if rc != 0:
        print(json.dumps({"ok": False, "action": a.action, "error": out, **status(a.port)}, ensure_ascii=False)); return 1
    if a.action in ("start", "restart"):
        import time
        t0 = time.time(); st = status(a.port)
        while time.time() - t0 < a.wait and not st.get("health"):
            time.sleep(1); st = status(a.port)
        print(json.dumps({"ok": bool(st.get("health")), "action": a.action, "waited_s": round(time.time() - t0, 1), **st}, ensure_ascii=False))
        return 0 if st.get("health") else 1
    print(json.dumps({"ok": True, "action": a.action, **status(a.port)}, ensure_ascii=False)); return 0


if __name__ == "__main__":
    sys.exit(main())
