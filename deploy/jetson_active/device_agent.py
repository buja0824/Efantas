"""
Device agent — parses tegrastats and periodically POSTs RAM/CPU/GPU/temperature/power + sLLM · runner status to the operations web (live monitor · device control).
Independent of the runner, so the device status is visible even when no search is running. The orchestrator starts and stops it over ssh.

  python3 device_agent.py --url http://<PC>:8790/monitor/device --interval 2
"""
import argparse
import os
import re
import socket
import subprocess
import sys
import time

import requests

RE = {
    "ram":   re.compile(r"RAM (\d+)/(\d+)MB"),
    "swap":  re.compile(r"SWAP (\d+)/(\d+)MB"),
    "cpu":   re.compile(r"CPU \[([^\]]+)\]"),
    "gpu":   re.compile(r"GR3D_FREQ (\d+)%"),
    "tcpu":  re.compile(r"cpu@([\d.]+)C"),
    "tgpu":  re.compile(r"gpu@([\d.]+)C"),
    "power": re.compile(r"VDD_IN (\d+)mW/(\d+)mW"),
}
RUNNERS = ("search_inference.py", "gstreamer_inference.py")


def parse(line: str) -> dict | None:
    m = RE["ram"].search(line)
    if not m:
        return None
    d = {"ram_used_mb": int(m[1]), "ram_total_mb": int(m[2])}
    if (m := RE["swap"].search(line)):
        d["swap_used_mb"], d["swap_total_mb"] = int(m[1]), int(m[2])
    if (m := RE["cpu"].search(line)):
        pcts = [int(x.split("%")[0]) for x in m[1].split(",") if "%" in x]
        d["cpu_pct"] = round(sum(pcts) / len(pcts), 1) if pcts else None
        d["cpu_cores"] = len(pcts)
    if (m := RE["gpu"].search(line)):
        d["gpu_pct"] = int(m[1])
    if (m := RE["tcpu"].search(line)):
        d["temp_cpu"] = float(m[1])
    if (m := RE["tgpu"].search(line)):
        d["temp_gpu"] = float(m[1])
    if (m := RE["power"].search(line)):
        d["power_w"], d["power_avg_w"] = round(int(m[1]) / 1000, 2), round(int(m[2]) / 1000, 2)
    return d


def runner_name() -> str | None:
    """The running runner (excluding itself). With several channels, 'search_inference.py ×2 (cam1, cam2)'. Scans /proc, so no pgrep self-match."""
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="ignore")
        except OSError:
            continue
        for r in RUNNERS:
            if r in cmd and "python" in cmd:
                m = re.search(r"--camera-id (\S+)", cmd)
                found.append((r, m.group(1) if m else None))
    if not found:
        return None
    names = sorted({r for r, _ in found}); cams = [c for _, c in found if c]
    return " / ".join(names) + (f" ×{len(found)}" if len(found) > 1 else "") + (f" ({', '.join(cams)})" if cams else "")


def sllm_up() -> bool:
    try:
        return requests.get("http://127.0.0.1:8080/health", timeout=1).ok
    except requests.RequestException:
        return False


_props_cache = {"t": 0.0, "model": None}


def sllm_model() -> str | None:
    """Path of the model llama-server actually loaded (/props) — cached for 10 s. The 'applied value' of the swappable edge_llm layer (2026-09-22)."""
    if time.time() - _props_cache["t"] < 10:
        return _props_cache["model"]
    try:
        m = requests.get("http://127.0.0.1:8080/props", timeout=1).json().get("model_path")
    except (requests.RequestException, ValueError, AttributeError):
        m = None
    _props_cache.update(t=time.time(), model=m)
    return m


def _samples_tegrastats(interval: float):
    """Jetson: one tegrastats line = one sample."""
    proc = subprocess.Popen(["tegrastats", "--interval", str(int(interval * 1000))],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    for line in proc.stdout:
        d = parse(line)
        if d:
            yield d
    sys.exit(proc.wait())


def _samples_pc(interval: float):
    """PC local runtime (2026-09-22): there is no tegrastats — the same fields are filled from /proc/meminfo · /proc/stat + nvidia-smi.
    Missing values (power etc.) are left out — nothing is made up."""
    prev = None
    while True:
        d = {}
        try:
            mi = {}
            for line in open("/proc/meminfo"):
                k, v = line.split(":", 1); mi[k] = int(v.strip().split()[0])
            d["ram_total_mb"] = mi["MemTotal"] // 1024; d["ram_used_mb"] = (mi["MemTotal"] - mi.get("MemAvailable", 0)) // 1024
            if "SwapTotal" in mi:
                d["swap_total_mb"] = mi["SwapTotal"] // 1024; d["swap_used_mb"] = (mi["SwapTotal"] - mi.get("SwapFree", 0)) // 1024
            cpu = [int(x) for x in open("/proc/stat").readline().split()[1:8]]
            idle, total = cpu[3] + cpu[4], sum(cpu)
            if prev:
                dt, di = total - prev[1], idle - prev[0]
                d["cpu_pct"] = round(100.0 * (dt - di) / dt, 1) if dt > 0 else None
            prev = (idle, total); d["cpu_cores"] = os.cpu_count()
        except (OSError, ValueError, KeyError):
            pass
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=3).stdout.strip().splitlines()
            if out:
                g = [x.strip() for x in out[0].split(",")]
                d["gpu_pct"] = int(float(g[0])); d["temp_gpu"] = float(g[1])
                if len(g) > 2 and g[2] not in ("[N/A]", ""):
                    d["power_w"] = round(float(g[2]), 2)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        if d.get("ram_total_mb"):
            yield d
        time.sleep(interval)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--interval", type=float, default=2.0)
    a = ap.parse_args()
    from shutil import which
    src = "tegrastats" if which("tegrastats") else "pc"
    host, fail_t, t_boot = socket.gethostname(), float("-inf"), time.monotonic()   # uptime on the monotonic clock: NTP steps leave it alone
    print(f"[agent] {host} → {a.url} ({a.interval}s, stats from {src})", flush=True)
    for d in (_samples_tegrastats(a.interval) if src == "tegrastats" else _samples_pc(a.interval)):
        up = sllm_up()
        d.update({"kind": "device", "device": host, "ts": time.time(), "sllm": up, "sllm_model": sllm_model() if up else None,
                  "runner": runner_name(), "agent_uptime_s": int(time.monotonic() - t_boot), "stats_source": src})
        try:
            requests.post(a.url, json=d, timeout=3)
        except requests.RequestException as e:
            if time.monotonic() - fail_t > 30:
                fail_t = time.monotonic()
                print(f"[agent] POST failed: {type(e).__name__}", flush=True)


if __name__ == "__main__":
    main()
