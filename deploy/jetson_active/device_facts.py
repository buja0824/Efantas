#!/usr/bin/env python3
"""device_facts.py — the **runnability facts** of an analysis device as one JSON line.

    python3 device_facts.py [--runtime-dir .]

It runs with the very python3 that starts the runner, so "do TensorRT · pycuda · cv2 import in this Python" directly answers whether the runner can start.
Runs anywhere, on the Jetson or locally on the PC (standard library + optional imports used when present). Missing values are left null with the reason in error — nothing is invented.

Output:
  { observed_at, python{executable, version}, os{system, release, arch, distro}, jetpack{l4t, jetpack}|null,
    imports{tensorrt, pycuda, cv2, numpy, requests, gi_gst}: {ok, version, error},
    cuda{driver_version, runtime_version, gpu{name, compute_capability, vram_total_mb, vram_free_mb}, source},
    memory{total_mb, available_mb}, disk{runtime_dir, free_mb}, capture{gst, opencv}, runner_python_ok: bool,
    errors: [] }
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import texts


def _imp(name: str, attr: str = "__version__"):
    try:
        m = __import__(name)
        return {"ok": True, "version": str(getattr(m, attr, "") or "") or None, "error": None}
    except Exception as e:                                     # noqa: BLE001
        return {"ok": False, "version": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}


def _gst():
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        return {"ok": True, "version": Gst.version_string(), "error": None}
    except Exception as e:                                     # noqa: BLE001
        return {"ok": False, "version": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}


def _meminfo():
    out = {}
    try:
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            if k in ("MemTotal", "MemAvailable"):
                out[k] = int(v.strip().split()[0]) // 1024
    except OSError:
        pass
    return {"total_mb": out.get("MemTotal"), "available_mb": out.get("MemAvailable")}


def _cuda(errors: list):
    info = {"driver_version": None, "runtime_version": None, "gpu": None, "source": None}
    # 1) nvidia-smi (PC)
    if shutil.which("nvidia-smi"):
        try:
            q = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.free,compute_cap",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
            if q:
                g = [x.strip() for x in q[0].split(",")]
                info["driver_version"] = g[1]
                info["gpu"] = {"name": g[0], "vram_total_mb": int(float(g[2])), "vram_free_mb": int(float(g[3])),
                               "compute_capability": g[4] if len(g) > 4 else None}
                info["source"] = "nvidia-smi"
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            errors.append(f"nvidia-smi: {type(e).__name__}")
    # 2) driver version file (Jetson included)
    if not info["driver_version"]:
        try:
            txt = open("/proc/driver/nvidia/version").read()
            import re
            m = re.search(r"Kernel Module\s+([\d.]+)", txt)
            info["driver_version"] = m.group(1) if m else txt.strip().splitlines()[0][:60]
            info["source"] = (info["source"] or "") + "+/proc/driver/nvidia/version"
        except OSError:
            pass
    # 3) pycuda — name · compute capability · memory (the Jetson has unified memory, so vram = free system RAM)
    try:
        import pycuda.driver as cuda
        cuda.init()
        d = cuda.Device(0)
        ctx = d.make_context()
        try:
            free, total = cuda.mem_get_info()
        finally:
            ctx.pop()
        cc = d.compute_capability()
        g = info["gpu"] or {}
        g.update({"name": g.get("name") or d.name(), "compute_capability": g.get("compute_capability") or f"{cc[0]}.{cc[1]}",
                  "vram_total_mb": g.get("vram_total_mb") or int(total / 1048576), "vram_free_mb": int(free / 1048576),
                  "unified_memory": bool(d.get_attribute(cuda.device_attribute.INTEGRATED))})
        info["gpu"] = g
        info["runtime_version"] = ".".join(str(x) for x in cuda.get_version()[:2]) if hasattr(cuda, "get_version") else None
        try:
            dv = cuda.get_driver_version()
            info["driver_api"] = f"{dv // 1000}.{(dv % 1000) // 10}"
        except Exception:                                      # noqa: BLE001
            pass
        info["source"] = (info["source"] or "") + "+pycuda"
    except Exception as e:                                     # noqa: BLE001
        errors.append(f"pycuda: {type(e).__name__}: {str(e)[:80]}")
    return info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime-dir", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    errors: list = []
    distro = None
    try:
        for line in open("/etc/os-release"):
            if line.startswith("PRETTY_NAME="):
                distro = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    jet = None
    try:
        l4t = open("/etc/nv_tegra_release").readline().strip()
        jet = {"l4t": l4t[:80], "jetpack": None}
        try:
            out = subprocess.run(["bash", "-c", "dpkg -l nvidia-jetpack 2>/dev/null | awk '/^ii/{print $3}'"], capture_output=True, text=True, timeout=5).stdout.strip()
            jet["jetpack"] = out or None
        except (OSError, subprocess.SubprocessError):
            pass
    except OSError:
        pass
    imports = {"tensorrt": _imp("tensorrt"), "pycuda": _imp("pycuda", "VERSION_TEXT"), "cv2": _imp("cv2"), "numpy": _imp("numpy"),
               "requests": _imp("requests"), "gi_gst": _gst()}
    cuda = _cuda(errors)
    try:
        st = os.statvfs(a.runtime_dir)
        disk = {"runtime_dir": a.runtime_dir, "free_mb": int(st.f_bavail * st.f_frsize / 1048576)}
    except OSError as e:
        disk = {"runtime_dir": a.runtime_dir, "free_mb": None}; errors.append(f"statvfs: {e}")
    capture = {"gst": imports["gi_gst"]["ok"], "opencv": imports["cv2"]["ok"]}
    runner_ok = all(imports[k]["ok"] for k in ("tensorrt", "pycuda", "cv2", "numpy", "requests")) and (capture["gst"] or capture["opencv"])
    out = {"observed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "python": {"executable": sys.executable, "version": platform.python_version()},
           "os": {"system": platform.system(), "release": platform.release(), "arch": platform.machine(), "distro": distro},
           "jetpack": jet, "imports": imports, "cuda": cuda, "memory": _meminfo(), "disk": disk, "capture": capture,
           "runner_python_ok": runner_ok, "errors": errors,
           "note": texts.t("device_facts.note")}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
