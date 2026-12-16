#!/usr/bin/env python3
"""Local LLM helper — choose, download and apply an LLM that runs on this PC, without an external LLM (API key, fees).

This path is for users who do not want to pay or to send data out. It looks at this PC's specs (GPU memory, RAM, disk) and recommends a fitting model
from the **measured list** (local_llm_catalog.json). Installing downloads two things.
  - Runtime: the official llama.cpp build (llama-server). The tag is pinned and SHA-256 is checked. Chooses CUDA, Vulkan or CPU to match the GPU and driver
  - Model: a GGUF from Hugging Face. The revision (commit) is pinned and SHA-256 is checked. Interrupted downloads resume
Applying uses the existing deploy path as is (fetch_deploy edge_llm: config → restart llama-server → verify → revert to the previous model on failure).
In PC local mode, this PC's single llama-server (:8080) handles request interpretation, reports and on-site sentences together.

  python local_llm.py hw                          # this PC's specs
  python local_llm.py list                        # list + whether each fits this PC + recommendation
  python local_llm.py install auto --yes          # install and apply the recommended model (plus the runtime if missing or outdated)
  python local_llm.py install qwen3-14b --yes --no-apply   # download and verify only
  python local_llm.py runtime --yes               # runtime only
  python local_llm.py remove qwen3-8b             # the model in use is not deleted
  # list maintenance (developers)
  python local_llm.py pin-runtime b11499          # pin the GitHub release's SHA-256 in the list
  python local_llm.py pin-model Qwen/Qwen3-14B-GGUF Qwen3-14B-Q4_K_M.gguf --id qwen3-14b --title "Qwen3 14B"
  python local_llm.py bench qwen3-14b --update    # measure 15 interpretation sentences, speed, GPU memory → record in the list

Downloads happen only when the user explicitly asks for an install (listing and recommendations use no network).
"""
from __future__ import annotations

import argparse
import ctypes.util
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:                                   # to import the sentence machinery (tasks.i18n) — the server, installer and tests already have this folder on the path
    sys.path.insert(0, str(HERE))
from tasks import i18n  # noqa: E402  (standard-library-only module)
from tasks import langdata  # noqa: E402  (standard library only — the Korean texts of the quick check and the stored GPU warning)

CATALOG_FILE = HERE / "local_llm_catalog.json"
GH_REPO = "ggml-org/llama.cpp"
CV_RESERVE_MB = 4096          # video analysis share — it uses the same GPU. Task API worker measured at most 2.2GB (attributes, license plates, RTX 4090) + headroom for a search runner running alongside
GPU_MARGIN_MB = 512           # display/driver share
CPU_RAM_SHARE = 0.6           # share of total RAM considered usable by the LLM when running on CPU
DISK_MARGIN_MB = 2048
UNMEASURED_EXTRA_MB = 1792    # memory needed by a not-yet-measured model = file size + this
RETRIES = 6                   # download retries (resumes)
STALL_S = 45                  # if not a single byte arrives in this time, disconnect and resume
_sleep = time.sleep           # retry wait (tests replace it)
VERDICTS = {                  # the source text of local_llm.verdict.<verdict> (rendered once at import, in the source language)
    "gpu": i18n.source_text(i18n.Msg("local_llm.verdict.gpu")),
    "gpu_shared": i18n.source_text(i18n.Msg("local_llm.verdict.gpu_shared")),
    "cpu": i18n.source_text(i18n.Msg("local_llm.verdict.cpu")),
    "too_big": i18n.source_text(i18n.Msg("local_llm.verdict.too_big")),
}
KO = langdata.load("ko", "local_llm")["texts"]   # Korean measurement texts
GPU_UNSEEN = KO["gpu unseen warning"] if i18n.DEFAULT == i18n.KO else i18n.t("local_llm.runtime.gpu_unseen", lang=i18n.DEFAULT)   # runtime.json's warning, in the server's language


def _said(msgs: bool, source: str, msg):
    """The plain text (source) and a same-meaning sentence (msg — id and values). With msgs, a sentence whose original (Korean) is the source text verbatim and whose other languages render from msg (i18n.forms);
    otherwise the source text — the command line · installer (install_pc.sh) · runtime.json · tests receive plain text. Only the server, which emits the requested language, calls with msgs=True."""
    return i18n.forms(source if i18n.DEFAULT == i18n.KO else msg.text(i18n.KO), msg) if msgs else source   # the Korean side is Korean on any server


class LocalLLMError(Exception):
    def __init__(self, code: str, message, **detail):
        super().__init__(i18n.source_text(message))                     # the text (str(e)) is the original (Korean) — a sentence (Msg) is carried with its id in .msg (the server renders it in the requested language)
        self.code, self.detail, self.msg = code, detail, message if isinstance(message, i18n.Msg) else None


class Cancelled(Exception):
    def __init__(self, stage: str):
        super().__init__(i18n.t("local_llm.Cancelled.cancelled", stage=str(stage)))
        self.stage = stage


# ---------------------------------------------------------------- Paths · list

def models_dir() -> Path:
    return Path(os.environ.get("EFANTAS_LLM_MODELS") or Path.home() / ".efantas" / "models" / "llm")


def llama_dir() -> Path:
    return Path(os.environ.get("EFANTAS_LLAMA_DIR") or Path.home() / ".efantas" / "llama.cpp")


def runtime_file() -> Path:
    return llama_dir() / "runtime.json"


def load_catalog(path: Path | None = None) -> dict:
    return json.loads(Path(path or CATALOG_FILE).read_text(encoding="utf-8"))


def save_catalog(cat: dict, path: Path | None = None):
    p = Path(path or CATALOG_FILE)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(cat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(p)


def get_model(cat: dict, mid: str, msgs: bool = False) -> dict:
    for m in cat["models"]:
        if m["id"] == mid:
            return m
    raise LocalLLMError("unknown_model", _said(msgs, i18n.source_text(i18n.Msg("local_llm.unknown_model", model=str(mid))), i18n.Msg("local_llm.unknown_model", model=str(mid))),
                        available=[m["id"] for m in cat["models"]])


def entry_for_path(cat: dict, path: str | None) -> dict | None:
    """Finds the list entry by GGUF path (file name) — None for a model chosen outside the helper"""
    name = os.path.basename(str(path or ""))
    return next((m for m in cat["models"] if m["file"] == name), None) if name else None


def gpu_layers_for(path: str | None, hw: dict | None = None) -> int | None:
    """0 for a listed model judged 'cpu' on this PC (starting a model that does not fit on the GPU with 99 dies while loading), otherwise None (keep the default)"""
    try:
        m = entry_for_path(load_catalog(), path)
    except (OSError, ValueError):
        return None
    return 0 if (m and fit(m, hw or hardware())["verdict"] == "cpu") else None


def hf_url(hf_id: str, revision: str, name: str) -> str:
    from urllib.parse import quote
    base = (os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
    return f"{base}/{hf_id}/resolve/{revision}/{quote(name)}"


# ---------------------------------------------------------------- Specs

def _run(cmd: list, timeout: int = 15) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return ""


def _cpu_name() -> str:
    try:
        for ln in Path("/proc/cpuinfo").read_text().splitlines():
            if ln.lower().startswith("model name"):
                return ln.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "CPU"


def _arch() -> str:
    m = platform.machine().lower()
    return {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(m, m)


def _ver(s) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(s or "0")))[:3] or (0,)


def hardware(probe_path: Path | None = None) -> dict:
    """This PC's specs — uses no network. For GPUs it looks at NVIDIA (nvidia-smi) and AMD (sysfs)."""
    hw = {"os": platform.system().lower(), "arch": _arch(), "cpu_threads": os.cpu_count() or 1, "gpus": [], "driver_cuda": None,
          "vulkan": bool(ctypes.util.find_library("vulkan")), "ram_mb": None, "ram_available_mb": None, "disk_free_mb": None}
    try:
        mi = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines() if ":" in ln)}
        hw["ram_mb"], hw["ram_available_mb"] = mi.get("MemTotal", 0) // 1024, mi.get("MemAvailable", 0) // 1024
    except (OSError, ValueError):
        pass
    if shutil.which("nvidia-smi"):
        out = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version", "--format=csv,noheader,nounits"])
        for ln in out.strip().splitlines():
            p = [x.strip() for x in ln.split(",")]
            if len(p) >= 4 and p[1].isdigit():
                hw["gpus"].append({"vendor": "nvidia", "name": p[0], "vram_mb": int(p[1]), "used_mb": int(p[2]) if p[2].isdigit() else None,
                                   "driver": p[3]})
        m = re.search(r"CUDA Version:\s*([\d.]+)", _run(["nvidia-smi"]))
        hw["driver_cuda"] = m.group(1) if m else None
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*/device")):
        try:
            if (card / "vendor").read_text().strip() == "0x1002" and (card / "mem_info_vram_total").is_file():
                hw["gpus"].append({"vendor": "amd", "name": "AMD GPU", "vram_mb": int((card / "mem_info_vram_total").read_text()) // 2**20,
                                   "used_mb": None, "driver": None})
        except (OSError, ValueError):
            continue
    p = Path(probe_path or models_dir())
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        hw["disk_free_mb"] = shutil.disk_usage(p).free // 2**20
    except OSError:
        pass
    return hw


# ---------------------------------------------------------------- Fit · recommendation

def _best_gpu(hw: dict) -> dict | None:
    gs = [g for g in hw.get("gpus") or [] if g.get("vram_mb")]
    return max(gs, key=lambda g: g["vram_mb"]) if gs else None


def fit(m: dict, hw: dict, need_runtime_mb: int = 0, msgs: bool = False) -> dict:
    """Does one model fit this PC? vram_mb·ram_mb are measured values (ctx 8192, llama-server process)."""
    need = m.get("needs") or {}
    g = _best_gpu(hw)
    gpu_ok = g is not None and (g["vendor"] == "nvidia" or hw.get("vulkan"))
    # estimate before measurement: file + 1.75GB (ctx 8192 KV and compute buffers) — across 14 measured models it was +0.1~1.7GB over the file (RTX 4090)
    v = need.get("vram_mb") or m["size_mb"] + UNMEASURED_EXTRA_MB
    r = need.get("ram_mb") or m["size_mb"] + UNMEASURED_EXTRA_MB + 512
    if gpu_ok and v + CV_RESERVE_MB + GPU_MARGIN_MB <= g["vram_mb"]:
        verdict = "gpu"
    elif gpu_ok and v + GPU_MARGIN_MB <= g["vram_mb"]:
        verdict = "gpu_shared"
    elif m.get("cpu_ok") and hw.get("ram_mb") and r <= hw["ram_mb"] * CPU_RAM_SHARE:
        verdict = "cpu"
    else:
        verdict = "too_big"
    disk_need = m["size_mb"] + need_runtime_mb + DISK_MARGIN_MB       # when the image input file is downloaded too, the caller adds its size to need_runtime_mb (mmproj_need_mb)
    disk_ok = hw.get("disk_free_mb") is None or hw["disk_free_mb"] >= disk_need
    return {"verdict": verdict, "label": _said(msgs, VERDICTS[verdict], i18n.Msg(f"local_llm.verdict.{verdict}")), "gpu": g["name"] if g else None, "gpu_vram_mb": g["vram_mb"] if g else None,
            "need_vram_mb": v, "need_ram_mb": r, "cv_reserve_mb": CV_RESERVE_MB, "disk_need_mb": disk_need, "disk_ok": disk_ok}


def score(m: dict) -> float:
    """Pass rate combining the 15 interpretation sentences + the app's other LLM-purpose compatibility cases (if any) — filters out models that interpret well but fail at reports or query compilation"""
    me = m.get("measured") or {}
    it, c = me.get("interpret") or {}, me.get("compat") or {}
    return ((it.get("passed") or 0) + (c.get("passed") or 0)) / ((it.get("total") or 15) + (c.get("total") or 0))


def recommend(cat: dict, hw: dict, need_runtime_mb: int = 0, msgs: bool = False) -> dict:
    """recommend=false (models with a low interpretation score) is chosen only when there is no other option, and it says so. Within that,
    the order is fits on the GPU (leaving the video analysis share) → shares with video analysis → CPU; at the same rank, the higher interpretation score and the smaller size."""
    order = {"gpu": 0, "gpu_shared": 1, "cpu": 2}
    rows = []
    for m in cat["models"]:
        f = fit(m, hw, need_runtime_mb, msgs=msgs)
        if f["verdict"] in order and f["disk_ok"]:
            rows.append((not m.get("recommend", True), order[f["verdict"]], -score(m), m["size_mb"], m, f))
    if not rows:
        return {"id": None, "why": _said(msgs, i18n.source_text(i18n.Msg("local_llm.recommend.none")),
                                         i18n.Msg("local_llm.recommend.none"))}
    rows.sort(key=lambda t: t[:4])
    weak, _, _, _, m, f = rows[0]
    it = (m.get("measured") or {}).get("interpret") or {}
    c = (m.get("measured") or {}).get("compat") or {}
    why = i18n.source_text(i18n.Msg("local_llm.recommend.why_measured", verdict=str(VERDICTS[f['verdict']]), passed=str(it.get('passed')), total=str(it.get('total')))) \
        + (i18n.source_text(i18n.Msg("local_llm.recommend.why_compat", passed=str(c.get('passed')), total=str(c.get('total')))) if c else "")
    if weak:
        why += i18n.source_text(i18n.Msg("local_llm.recommend.why_weak"))
    why = _said(msgs, why, i18n.joined([f["label"], i18n.Msg("local_llm.recommend.measured", passed=str(it.get("passed")), total=str(it.get("total"))),
                                        i18n.Msg("local_llm.recommend.compat", passed=str(c.get("passed")), total=str(c.get("total"))) if c else None,
                                        i18n.Msg("local_llm.recommend.weak") if weak else None], " · "))
    return {"id": m["id"], "verdict": f["verdict"], "why": why}


# ---------------------------------------------------------------- Runtime (llama-server)

def _server_build(path: str) -> int | None:
    out = _run([path, "--version"], timeout=20)
    m = re.search(r"build (\d+)", out) or re.search(r"version:\s*(\d+)", out)
    return int(m.group(1)) if m else None


def _server_devices(path: str) -> list:
    out = _run([path, "--list-devices"], timeout=30)
    return [ln.strip() for ln in out.splitlines() if re.match(r"\s+\w+\d*:\s", ln)]


def installed_runtime() -> dict | None:
    """The runtime this helper installed (runtime.json) — only while the executable is still there"""
    try:
        rec = json.loads(runtime_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if os.access(rec.get("server") or "", os.X_OK) else None


def find_runtimes() -> list:
    """Usable llama-server candidates — the helper's install comes first. build is read with --version."""
    out, seen = [], set()
    rec = installed_runtime()
    cands = [(rec["server"], "efantas")] if rec else []
    cands += [(os.environ.get("EFANTAS_LLAMA_SERVER"), "env"),
              (str(Path.home() / "llama.cpp/build/bin/llama-server"), "found"),
              (str(llama_dir() / "bin/llama-server"), "found"),
              (shutil.which("llama-server"), "path")]
    for p, src in cands:
        if not p or not os.access(p, os.X_OK):
            continue
        rp = os.path.realpath(p)
        if rp in seen:
            continue
        seen.add(rp)
        out.append({"server": p, "source": src, "build": rec["build"] if (rec and src == "efantas") else _server_build(p)})
    return out


def pick_variant(hw: dict, cat: dict, msgs: bool = False) -> tuple:
    """The official build matching the GPU and driver. For NVIDIA, the build with the highest CUDA version the driver accepts; for other GPUs, Vulkan; with no GPU, CPU."""
    vs = cat["runtime"]["variants"]
    arch = hw.get("arch")
    mine = {k: v for k, v in vs.items() if v["arch"] == arch}
    if not mine:
        raise LocalLLMError("unsupported_platform", _said(msgs, i18n.source_text(i18n.Msg("local_llm.variant.unsupported_platform", os=str(hw.get('os')), arch=str(arch))),
                                                          i18n.Msg("local_llm.variant.unsupported_platform", os=str(hw.get("os")), arch=str(arch))))
    nv = any(g["vendor"] == "nvidia" for g in hw.get("gpus") or [])
    if nv and hw.get("driver_cuda"):
        cuda = sorted((v for v in mine.items() if v[1]["backend"] == "cuda"), key=lambda kv: _ver(kv[1]["min_driver_cuda"]), reverse=True)
        for k, v in cuda:
            if _ver(hw["driver_cuda"]) >= _ver(v["min_driver_cuda"]):
                return k, _said(msgs, i18n.source_text(i18n.Msg("local_llm.variant.cuda", driver=str(hw['driver_cuda']), required=str(v['min_driver_cuda']))),
                                i18n.Msg("local_llm.variant.cuda", driver=str(hw["driver_cuda"]), required=str(v["min_driver_cuda"])))
    if hw.get("gpus") and hw.get("vulkan"):
        for k, v in mine.items():
            if v["backend"] == "vulkan":
                return k, (_said(msgs, i18n.source_text(i18n.Msg("local_llm.variant.vulkan_old_driver")), i18n.Msg("local_llm.variant.vulkan_old_driver")) if nv
                           else _said(msgs, i18n.source_text(i18n.Msg("local_llm.variant.vulkan")), i18n.Msg("local_llm.variant.vulkan")))
    for k, v in mine.items():
        if v["backend"] == "cpu":
            return k, _said(msgs, i18n.source_text(i18n.Msg("local_llm.variant.cpu")), i18n.Msg("local_llm.variant.cpu"))
    raise LocalLLMError("unsupported_platform", _said(msgs, i18n.source_text(i18n.Msg("local_llm.variant.none")), i18n.Msg("local_llm.variant.none")))


def runtime_for(cat: dict, m: dict | None = None) -> dict | None:
    """A runtime that can run the model — the helper's install first, then other installs, at or above the model's min_build"""
    need = (m or {}).get("min_build") or 0
    for r in find_runtimes():
        if (r.get("build") or 0) >= need:
            return r
    return None


def _flatten_extract(tar_path: Path, dest: Path):
    """Extracts the release tar into dest, stripping its top folder. tarfile 'data' filter — absolute paths, .., outside links and device files are refused."""
    with tarfile.open(tar_path) as tf:
        for mem in tf.getmembers():
            parts = Path(mem.name).parts
            if len(parts) < 2 or not (mem.isfile() or mem.issym() or mem.islnk()):
                continue
            mem.name = str(Path(*parts[1:]))
            if mem.islnk() and mem.linkname:
                lp = Path(mem.linkname).parts
                mem.linkname = str(Path(*lp[1:])) if len(lp) > 1 else mem.linkname
            tf.extract(mem, dest, filter="data")


def install_runtime(cat: dict, variant: str | None = None, hw: dict | None = None, progress=None, cancel=None, msgs: bool = False) -> dict:
    """msgs: progress label names and errors as sentences (server). The text in runtime.json (why · warning) is always the original (Korean) text — it is a record."""
    hw = hw or hardware()
    var, why = (variant, i18n.source_text(i18n.Msg("local_llm.install_runtime.variant_given"))) if variant else pick_variant(hw, cat, msgs=msgs)
    rt = cat["runtime"]
    if var not in rt["variants"]:
        raise LocalLLMError("unknown_variant", i18n.Msg("local_llm.install_runtime.unknown_variant", variant=str(var)), available=sorted(rt["variants"]))
    spec, tag = rt["variants"][var], rt["tag"]
    dest = llama_dir() / f"{tag}-{var}"
    cur = installed_runtime()
    if cur and cur.get("tag") == tag and cur.get("variant") == var:
        return {**cur, "reused": True}
    dl = llama_dir() / "downloads"
    tars = []
    for f in spec["files"]:
        url = f"https://github.com/{GH_REPO}/releases/download/{tag}/{f['name']}"
        tars.append(download(url, dl / f["name"], f["sha256"], f["size"], progress=progress, cancel=cancel,
                             label=_said(msgs, i18n.source_text(i18n.Msg("local_llm.runtime.label", name=str(f['name']))), i18n.Msg("local_llm.runtime.label", name=str(f["name"])))))
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for t in tars:
        _flatten_extract(t, tmp)
    srv = tmp / "llama-server"
    if not os.access(srv, os.X_OK):
        raise LocalLLMError("runtime_broken", _said(msgs, i18n.source_text(i18n.Msg("local_llm.runtime.no_server", name=str(spec['files'][0]['name']))),
                                                    i18n.Msg("local_llm.runtime.no_server", name=str(spec["files"][0]["name"]))))
    build = _server_build(str(srv))
    if build != int(tag.lstrip("b")):
        raise LocalLLMError("runtime_broken", _said(msgs, i18n.source_text(i18n.Msg("local_llm.runtime.wrong_build", tag=str(tag), build=str(build))),
                                                    i18n.Msg("local_llm.runtime.wrong_build", tag=str(tag), build=str(build))))
    devices = _server_devices(str(srv))
    shutil.rmtree(dest, ignore_errors=True)
    tmp.replace(dest)
    rec = {"server": str(dest / "llama-server"), "tag": tag, "build": build, "variant": var, "backend": spec["backend"], "why": i18n.source_text(why),
           "devices": devices, "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "files": [{"name": f["name"], "sha256": f["sha256"]} for f in spec["files"]], "license": rt.get("license")}
    if spec["backend"] != "cpu" and not devices:
        rec["warning"] = GPU_UNSEEN
    runtime_file().parent.mkdir(parents=True, exist_ok=True)
    tmp_rec = runtime_file().with_name("runtime.json.tmp")
    tmp_rec.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp_rec.replace(runtime_file())
    for t in tars:                                              # the archives are extracted, so delete them (hundreds of MB) — verification markers and lock files too
        for f in (t, _marker(t), t.with_name(t.name + ".lock")):
            f.unlink(missing_ok=True)
    return rec


def runtime_warning(text, msgs: bool = False):
    """runtime.json's warning (original text) → with msgs, when it is the text this helper writes (GPU_UNSEEN), a sentence that also renders as the same-meaning sentence. Other text (a hand-edited record etc.) stays as is."""
    known = text in (KO["gpu unseen warning"], i18n.t("local_llm.runtime.gpu_unseen", lang="en"), GPU_UNSEEN,   # as a Korean or an English server wrote it
                     langdata.load("ko", "legacy")["gpu_unseen_warning"])                                       # or an install from before the formal style
    return _said(msgs and known, text, i18n.Msg("local_llm.runtime.gpu_unseen"))


# ---------------------------------------------------------------- Download

def _sha256_file(p: Path, cancel=None) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            if cancel and cancel():
                raise Cancelled("verify")
            b = f.read(8 << 20)
            if not b:
                return h.hexdigest()
            h.update(b)


def _marker(p: Path) -> Path:
    return p.with_name(p.name + ".sha256")


def is_verified(p: Path, sha256: str) -> bool:
    try:
        return p.is_file() and _marker(p).read_text().strip() == sha256
    except OSError:
        return False


def download(url: str, dest: Path, sha256: str, size: int | None = None, progress=None, cancel=None, label="",
             adopt: Path | None = None) -> Path:
    """Resumable download + SHA-256 check. If the hash differs after the full download, the file is deleted and it fails. A <name>.sha256 marker is left next to a verified file so it is not hashed again next time.
    adopt: an existing file that may have the same content (HF cache etc.) — if the hash matches, it is hard-linked (copied if that fails) instead of downloaded.
    A file lock keeps two places (CLI, ops server) from downloading the same file at once — if it is locked, it fails right away with busy.
    If label is a sentence (Msg — an install the server called with msgs=True), errors and notices are emitted as sentences too. If it is text, they stay text."""
    import fcntl
    msgs = isinstance(label, i18n.Msg)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if is_verified(dest, sha256):
        return dest
    with open(dest.with_name(dest.name + ".lock"), "w") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise LocalLLMError("busy", _said(msgs, i18n.source_text(i18n.Msg("local_llm.download.busy", file=str(dest.name))),
                                              i18n.Msg("local_llm.download.busy", file=str(dest.name)))) from e
        return _download_locked(url, dest, sha256, size, progress, cancel, label, adopt, msgs)


def _download_locked(url, dest: Path, sha256: str, size, progress, cancel, label, adopt, msgs: bool = False) -> Path:
    import requests
    if is_verified(dest, sha256):                               # the other side finished while we waited
        return dest
    say = progress or (lambda **kw: None)
    lab = i18n.source_text(label) if isinstance(label, i18n.Msg) else label    # the name to put into the original text (its original if a sentence, otherwise the label itself — None becomes the file name)
    for cand in ([dest] if dest.is_file() else []) + ([Path(adopt)] if adopt and Path(adopt).is_file() else []):
        if size and cand.stat().st_size != size:
            continue
        say(stage="verify", label=label, done=0, total=size, note=_said(msgs, i18n.source_text(i18n.Msg("local_llm.download.existing", file=str(cand.name))), i18n.Msg("local_llm.download.existing", file=str(cand.name))))
        if _sha256_file(cand, cancel) == sha256:
            if cand != dest:
                _place(cand, dest)
            _marker(dest).write_text(sha256)
            return dest
    part = dest.with_name(dest.name + ".part")
    h, done = hashlib.sha256(), 0
    if part.is_file():
        done = part.stat().st_size
        if size and done > size:
            part.unlink(); done = 0
        else:
            with open(part, "rb") as f:                         # resume: rebuild the hash over what was already received
                while b := f.read(8 << 20):
                    h.update(b)
    total = size
    for attempt in range(1, RETRIES + 1):                       # if the connection drops or stalls (0 bytes for STALL_S), restart from where it got to
        if size and done >= size:
            break
        headers = {"User-Agent": "efantas-local-llm/1"}
        if done:
            headers["Range"] = f"bytes={done}-"
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(20, STALL_S), allow_redirects=True) as r:
                if r.status_code in (401, 403):
                    raise LocalLLMError("gated", _said(msgs, i18n.source_text(i18n.Msg("local_llm.download.gated", status=str(r.status_code))),
                                                       i18n.Msg("local_llm.download.gated", status=str(r.status_code))), url=url)
                if r.status_code == 416 and size and done == size:
                    break
                if r.status_code not in (200, 206):
                    raise LocalLLMError("network", _said(msgs, i18n.source_text(i18n.Msg("local_llm.download.http_failed", status=str(r.status_code))), i18n.Msg("local_llm.download.http_failed", status=str(r.status_code))),
                                        url=url, retryable=r.status_code >= 500)
                mode = "ab"
                if r.status_code == 200 and done:               # the server did not accept the resume — start over
                    h, done, mode = hashlib.sha256(), 0, "wb"
                total = size or (done + int(r.headers.get("Content-Length") or 0)) or None
                t0, last, base = time.time(), 0.0, done
                with open(part, mode) as f:
                    for chunk in r.iter_content(1 << 20):
                        if cancel and cancel():
                            raise Cancelled("download")
                        f.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        now = time.time()
                        if now - last >= 0.5:
                            last = now
                            rate = (done - base) / max(now - t0, 1e-6)
                            say(stage="download", label=label, done=done, total=total, rate_mb_s=round(rate / 1e6, 1),
                                eta_s=round((total - done) / rate) if (total and rate > 0) else None)
            if not size:
                break
        except requests.RequestException as e:
            if attempt == RETRIES:
                raise LocalLLMError("network", _said(msgs, i18n.source_text(i18n.Msg("local_llm.download.dropped", retries=str(RETRIES), error=str(type(e).__name__))),
                                                     i18n.Msg("local_llm.download.dropped", retries=str(RETRIES), error=type(e).__name__)),
                                    url=url, done=done, total=total) from e
            say(stage="download", label=label, done=done, total=total,
                note=_said(msgs, i18n.source_text(i18n.Msg("local_llm.download.resuming", attempt=str(attempt), attempts=str(RETRIES - 1), error=str(type(e).__name__))),
                           i18n.Msg("local_llm.download.resuming", attempt=str(attempt), attempts=str(RETRIES - 1), error=type(e).__name__)))
            _sleep(min(2 * attempt, 10))
        except LocalLLMError as e:
            if not e.detail.get("retryable") or attempt == RETRIES:
                raise
            _sleep(min(2 * attempt, 10))
    if size and done != size:
        raise LocalLLMError("incomplete", _said(msgs, i18n.source_text(i18n.Msg("local_llm.download.size_mismatch", got=str(done), size=str(size))),
                                                i18n.Msg("local_llm.download.size_mismatch", got=str(done), size=str(size))), url=url)
    say(stage="download", label=label, done=done, total=size or done)
    if h.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise LocalLLMError("checksum", _said(msgs, i18n.source_text(i18n.Msg("local_llm.download.checksum", what=str(lab or dest.name))),
                                              i18n.Msg("local_llm.download.checksum", what=label or str(dest.name))), expected=sha256, got=h.hexdigest())
    os.replace(part, dest)
    _marker(dest).write_text(sha256)
    return dest


def _place(src: Path, dst: Path):
    """A hard link on the same file system (disk space is not used twice), otherwise a copy.
    src is resolved to the real file — files in the HF cache are relative symlinks, and Linux link() duplicates the link itself, which breaks at the new location"""
    src = Path(os.path.realpath(src))
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _hf_cache_file(m: dict, name: str) -> Path | None:
    try:
        from huggingface_hub import try_to_load_from_cache
        p = try_to_load_from_cache(m["hf_id"], name, revision=m["revision"])
        return Path(p) if isinstance(p, str) else None
    except Exception:                                            # noqa: BLE001 — if checking the cache fails, just download
        return None


def model_path(m: dict) -> Path:
    return models_dir() / m["id"] / m["file"]


def is_installed(m: dict) -> bool:
    d = models_dir() / m["id"]
    return all(is_verified(d / p["name"], p["sha256"]) for p in m["parts"])


def mmproj_path(m: dict) -> Path | None:
    """Location of the projector file for image input (None if not in the list). It is not moved to the runtime folder — every repository uses the same name ('mmproj-F16.gguf'), so they would collide in one folder."""
    return models_dir() / m["id"] / m["mmproj"]["name"] if isinstance(m.get("mmproj"), dict) and m["mmproj"].get("name") else None


def mmproj_installed(m: dict) -> bool:
    p = mmproj_path(m)
    return bool(p) and is_verified(p, m["mmproj"]["sha256"])


def install_mmproj(cat: dict, mid: str, progress=None, cancel=None, msgs: bool = False) -> dict | None:
    """Downloads the projector file (same revision as the main model · SHA-256 check). None for a model not in the list."""
    m = get_model(cat, mid, msgs=msgs)
    p = mmproj_path(m)
    if p is None:
        return None
    mm = m["mmproj"]
    download(hf_url(m["hf_id"], m["revision"], mm["name"]), p, mm["sha256"], mm["size"], progress=progress, cancel=cancel,
             label=_said(msgs, i18n.source_text(i18n.Msg("local_llm.label.mmproj", title=str(m['title']))), i18n.Msg("local_llm.label.mmproj", title=str(m["title"]))), adopt=_hf_cache_file(m, mm["name"]))
    return {"id": m["id"], "path": str(p), "size_mb": round(mm["size"] / 2**20)}


def mmproj_need_mb(m: dict) -> int:
    """Disk (MB) needed to also download the image input file — 0 if not in the list or already downloaded"""
    mm = m.get("mmproj") if isinstance(m.get("mmproj"), dict) else None
    return 0 if not mm or mmproj_installed(m) else -(-int(mm["size"]) // 2**20)


VISION_SETS = {"vg17_680": KO["vision set vg17_680"]}            # set_key → the set's description in Korean (the list keeps English)


def cpu_device() -> str:
    """This PC's CPU as a bench writes it into the list — the English sentence local_llm.main.cpu_device (the list holds English; _device_text shows it)."""
    return i18n.Msg("local_llm.main.cpu_device", cpu=str(_cpu_name()), threads=str(min(8, os.cpu_count() or 4))).text(i18n.SOURCE)


def vision_measured_view(vm):
    """A model's vision measurement as shown (overview · this PC's vision model for confirmations): the set's description in the server's language
    (the list keeps English and set_key — measurements are data, every reader gets the same text); set_key is not shown."""
    if not isinstance(vm, dict):
        return vm
    out = {k: v for k, v in vm.items() if k != "set_key"}
    ko = VISION_SETS.get(vm.get("set_key")) if isinstance(vm.get("set_key"), str) else None
    if isinstance(ko, str) and i18n.DEFAULT == i18n.KO:
        out["set"] = ko
    return out


def vision_info(m: dict) -> dict:
    """Can this model look at images — whether a projector is in the list · downloaded · has a measured confirmation accuracy"""
    mm = m.get("mmproj") if isinstance(m.get("mmproj"), dict) else None
    return {"supported": bool(mm), "file": mm["name"] if mm else None, "size_mb": round(mm["size"] / 2**20) if mm else None,
            "installed": mmproj_installed(m) if mm else False, "measured": vision_measured_view(m.get("vision_measured"))}


def vision_models(cat: dict) -> list:
    """Models ready to look at images (both main file and projector downloaded). Measured ones first (highest 'yes' precision first), never-measured ones last."""
    ready = [m for m in cat["models"] if m.get("mmproj") and is_installed(m) and mmproj_installed(m)]
    return sorted(ready, key=lambda m: -float((m.get("vision_measured") or {}).get("yes_precision") or 0))


def install_model(cat: dict, mid: str, progress=None, cancel=None, vision: bool = True, msgs: bool = False) -> dict:
    """Downloads the model files. With vision=True, the projector for image input too (when listed) — text interpretation works without it.
    msgs: progress label names · errors · the result's mmproj_error.message as sentences (server — rendered in the requested language)."""
    m = get_model(cat, mid, msgs=msgs)
    d = models_dir() / m["id"]
    for i, p in enumerate(m["parts"], 1):
        label = (_said(msgs, i18n.source_text(i18n.Msg("local_llm.label.model_part", title=str(m['title']), part=str(i), parts=str(len(m['parts'])))), i18n.Msg("local_llm.label.model_part", title=str(m["title"]), part=str(i), parts=str(len(m["parts"]))))
                 if len(m["parts"]) > 1 else _said(msgs, i18n.source_text(i18n.Msg("local_llm.label.model", title=str(m['title']))), i18n.Msg("local_llm.label.model", title=str(m["title"]))))
        legacy = HERE / "models" / m["hf_id"].replace("/", "__") / p["name"]          # a copy downloaded earlier by the old deploy path (fetch_deploy)
        download(hf_url(m["hf_id"], m["revision"], p["name"]), d / p["name"], p["sha256"], p["size"], progress=progress, cancel=cancel,
                 label=label, adopt=_hf_cache_file(m, p["name"]) or (legacy if legacy.is_file() else None))
    info = {k: m.get(k) for k in ("id", "title", "hf_id", "revision", "file", "license", "quant")}
    (d / "model.json").write_text(json.dumps({**info, "parts": m["parts"], "installed_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                                             ensure_ascii=False, indent=1), encoding="utf-8")
    # the image input file is a bonus — even if it cannot be downloaded (network · checksum · permission) the text model's install is complete. Only the reason goes into the result (a cancel is re-raised as is).
    mm = err = None
    if vision and mmproj_path(m) is not None:
        try:
            mm = install_mmproj(cat, mid, progress=progress, cancel=cancel, msgs=msgs)
        except Cancelled:
            raise
        except LocalLLMError as e:
            err = {"code": e.code, "message": i18n.clip(e.msg, 300) if msgs and e.msg is not None else str(e)[:300]}
        except Exception as e:                                           # noqa: BLE001
            err = {"code": type(e).__name__, "message": str(e)[:300]}
    return {"id": m["id"], "dir": str(d), "path": str(d / m["file"]), "size_mb": m["size_mb"], **({"mmproj": mm} if mm else {}),
            **({"mmproj_error": err} if err else {})}


def remove_model(cat: dict, mid: str, active_paths: set, link_dirs: list | None = None, msgs: bool = False) -> dict:
    """Deletes model files. The model in use (the same file as in active_paths) is not deleted.
    link_dirs: folders holding the same file (hard links) (the PC local runtime's llm folder) — with the same inode, they must be deleted too for the disk space to actually free up."""
    m = get_model(cat, mid, msgs=msgs)
    d = models_dir() / m["id"]
    files = [d / p["name"] for p in m["parts"] if (d / p["name"]).exists()]
    mp = mmproj_path(m)
    if mp is not None and mp.exists():
        files.append(mp)                                                # the image input file is deleted too — counted in the freed space, and not deleted while the image runtime is using it
    act = {os.path.realpath(p) for p in active_paths if p}
    act_ino = {(os.stat(p).st_dev, os.stat(p).st_ino) for p in act if os.path.exists(p)}
    ino = {(os.stat(f).st_dev, os.stat(f).st_ino) for f in files}
    if any(os.path.realpath(f) in act for f in files) or (ino & act_ino):
        raise LocalLLMError("in_use", _said(msgs, i18n.source_text(i18n.Msg("local_llm.remove.in_use", title=str(m['title']))),
                                            i18n.Msg("local_llm.remove.in_use", title=str(m["title"]))))
    links = []
    for ld in link_dirs or []:
        for f in Path(ld).glob("*.gguf") if Path(ld).is_dir() else []:
            st = os.stat(f)
            if (st.st_dev, st.st_ino) in ino:
                links.append(f)
    # space actually freed: only when the link deleted now is the file's last link — if a link remains elsewhere (HF cache etc.) the disk stays the same
    freed = kept = 0
    for f in files:
        st = os.stat(f)
        mine = 1 + sum(1 for x in links if os.stat(x).st_ino == st.st_ino and os.stat(x).st_dev == st.st_dev)
        if st.st_nlink <= mine:
            freed += st.st_size
        else:
            kept += st.st_size
    for f in links:
        f.unlink(missing_ok=True)
    shutil.rmtree(d, ignore_errors=True)
    return {"id": m["id"], "freed_mb": round(freed / 2**20), "links_removed": [f.name for f in links],
            **({"still_linked_mb": round(kept / 2**20), "note": _said(msgs, i18n.source_text(i18n.Msg("local_llm.remove.still_linked")),
                                                                       i18n.Msg("local_llm.remove.still_linked"))} if kept else {})}


# ---------------------------------------------------------------- Apply · check

def apply_local(m: dict, runtime: dict | None, host: str = "local", cancel_check=None, status=None, verdict: str | None = None) -> dict:
    """PC local mode: applies via the existing edge_llm deploy path (license gate · config · restart · verification · revert on failure · manifest record).
    The files come from the helper folder (no download) — they are placed in the runtime folder as hard links.
    With verdict == "cpu" (does not fit on the GPU) it starts with 0 GPU layers — starting with 99 dies from running out of memory while loading on a small GPU."""
    import fetch_deploy as fd
    from orchestrator import is_local
    if is_local(host):
        fd.use_local_runtime()                                 # even when called without the server (the installer's --skip-service), use this PC's runtime folder and device ID — inside the server these are the same values, so nothing changes
    return fd.deploy(None, pick_id=m["hf_id"], host=host, layer="edge_llm", status=status, cancel_check=cancel_check,
                     llm_file=m["file"], llm_local_dir=str(models_dir() / m["id"]), llm_server=(runtime or {}).get("server"),
                     llm_params={"n_gpu_layers": 0} if verdict == "cpu" else None)


QUICK_CASES = tuple(langdata.load("ko", "eval_interpret")["texts"][k] for k in (   # the benchmark's own sentences (one source: tasks/lang/ko/eval_interpret.json),
    "count the people in this photo", "find the car whose plate contains 7", "find a person in a red hat and a black leather jacket"))   # so their judges are found


def quick_check(url: str, name: str = "local", texts=QUICK_CASES, max_tokens: int = 1500, msgs: bool = False) -> dict:
    """Runs a few sentences through the real interpretation path (generation grammar · repair · clarification) with the applied model — the same verdicts as eval_interpret.
    The sentences (texts) and verdict reasons (from eval_interpret) are measurement data and are not translated — with msgs, only the 'unjudgeable' reason this function builds (local_llm.check.unjudgeable) becomes a sentence."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    from tasks import eval_interpret as E
    run = E.make_direct(url, name, max_tokens)
    judges = dict(E.CASES)
    rows, t_all = [], time.time()
    for t in texts:
        t0 = time.time()
        tok = i18n.use(i18n.KO)                                         # the benchmark's sentences are Korean: the check prompt is the Korean one on any server
        try:
            o = run(t)
        finally:
            i18n.reset(tok)
        try:
            why = judges[t](o, o["task"])
        except Exception as e:                                  # noqa: BLE001
            why = _said(msgs, i18n.source_text(i18n.Msg("local_llm.check.unjudgeable", error=str(type(e).__name__))), i18n.Msg("local_llm.check.unjudgeable", error=type(e).__name__))
        rows.append({"text": t, "pass": why is None, "why": why, "seconds": round(time.time() - t0, 1)})
    return {"passed": sum(r["pass"] for r in rows), "total": len(rows), "seconds": round(time.time() - t_all, 1), "rows": rows}


# ---------------------------------------------------------------- List maintenance (developers)

def pin_runtime(cat: dict, tag: str) -> dict:
    """Pins the GitHub release assets' SHA-256 (digest) and sizes in the list. CPU · Vulkan · CUDA builds for Linux x64 · arm64."""
    import requests
    r = requests.get(f"https://api.github.com/repos/{GH_REPO}/releases/tags/{tag}", timeout=30)
    r.raise_for_status()
    assets = {a["name"]: a for a in r.json().get("assets", [])}

    def asset(name):
        a = assets.get(name)
        if not a or not str(a.get("digest") or "").startswith("sha256:"):
            raise LocalLLMError("pin_failed", i18n.Msg("local_llm.pin_runtime.asset_missing", tag=str(tag), name=str(name)))
        return {"name": name, "sha256": a["digest"].split(":", 1)[1], "size": a["size"]}
    variants = {}
    for arch in ("x64", "arm64"):
        variants[f"cpu-{arch}"] = {"backend": "cpu", "arch": arch, "files": [asset(f"llama-{tag}-bin-ubuntu-{arch}.tar.gz")]}
        variants[f"vulkan-{arch}"] = {"backend": "vulkan", "arch": arch, "files": [asset(f"llama-{tag}-bin-ubuntu-vulkan-{arch}.tar.gz")]}
    for cv in sorted({re.match(r"llama-.*-bin-ubuntu-cuda-([\d.]+)-(x64|arm64)\.tar\.gz$", n).groups() for n in assets
                      if re.match(r"llama-.*-bin-ubuntu-cuda-([\d.]+)-(x64|arm64)\.tar\.gz$", n)}):
        ver, arch = cv
        main = f"llama-{tag}-bin-ubuntu-cuda-{ver}-{arch}.tar.gz"
        rt = f"cudart-llama-{tag}-bin-ubuntu-cuda-{ver}-{arch}.tar.gz"
        variants[f"cuda-{ver}-{arch}"] = {"backend": "cuda", "arch": arch, "min_driver_cuda": ver,
                                          "files": [asset(main)] + ([asset(rt)] if rt in assets else [])}
    for v in variants.values():
        v["size_mb"] = round(sum(f["size"] for f in v["files"]) / 2**20)
    cat["runtime"] = {"project": GH_REPO, "license": "MIT", "tag": tag, "pinned_at": time.strftime("%Y-%m-%d"), "variants": variants}
    return cat["runtime"]


def pin_model(cat: dict, hf_id: str, file: str, mid: str, title: str | None = None) -> dict:
    """Pins the HF repository's current commit, file SHA-256, size and license in the list. The measured values (measured) and needs are filled in by bench."""
    from huggingface_hub import HfApi
    info = HfApi().model_info(hf_id, files_metadata=True)
    sib = {s.rfilename: s for s in info.siblings or []}
    m_ = re.match(r"(.*)-(\d{5})-of-(\d{5})\.gguf$", file)
    names = sorted(n for n in sib if m_ and n.startswith(m_.group(1) + "-") and n.endswith(f"-of-{m_.group(3)}.gguf")) if m_ else [file]
    if not names or any(n not in sib for n in names):
        raise LocalLLMError("pin_failed", i18n.Msg("local_llm.pin_model.file_missing", hf_id=str(hf_id), file=str(file)))
    parts = []
    for n in names:
        lfs = getattr(sib[n], "lfs", None)
        sha = lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)
        if not sha:
            raise LocalLLMError("pin_failed", i18n.Msg("local_llm.pin_model.no_sha", name=str(n)))
        parts.append({"name": n, "sha256": sha, "size": int(sib[n].size)})
    lic = next((t.split(":", 1)[1] for t in info.tags or [] if t.startswith("license:")), None)
    old = next((m for m in cat["models"] if m["id"] == mid), {})
    entry = {**old, "id": mid, "title": title or old.get("title") or mid, "hf_id": hf_id, "revision": info.sha, "file": file, "parts": parts,
             "size_mb": round(sum(p["size"] for p in parts) / 2**20), "license": lic or old.get("license"),
             "quant": (re.search(r"(Q\d_K_[SML]|Q\d_\d|Q\d_K|MXFP4|IQ\d_\w+|BF16|F16)", file, re.I) or [None])[0], "pinned_at": time.strftime("%Y-%m-%d")}
    mm = old.get("mmproj") if isinstance(old.get("mmproj"), dict) else None
    if mm:                                                          # pin the image input file to the same commit again — keeping the old hash would not match the new commit's file
        s_ = sib.get(mm.get("name"))
        lfs = getattr(s_, "lfs", None) if s_ is not None else None
        sha = lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)
        if sha:
            entry["mmproj"] = {"name": mm["name"], "sha256": sha, "size": int(s_.size)}
        else:                                                       # that commit lacks the file — drop the image input and its measured values (pin and measure again)
            entry.pop("mmproj", None); entry.pop("vision_measured", None)
    cat["models"] = [m for m in cat["models"] if m["id"] != mid] + [entry]
    return entry


def _port_pid(port: int) -> int | None:
    out = _run(["ss", "-ltnp"])
    for ln in out.splitlines():
        if f"127.0.0.1:{port} " in ln:
            m = re.search(r"pid=(\d+)", ln)
            return int(m.group(1)) if m else None
    return None


def _gpu_mem_of(pid: int) -> int | None:
    out = _run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"])
    for ln in out.splitlines():
        p = [x.strip() for x in ln.split(",")]
        if len(p) == 2 and p[0] == str(pid) and p[1].isdigit():
            return int(p[1])
    return None


def bench(cat: dict, mid: str, port: int = 8091, server: str | None = None, gpu_layers: int = 99, ctx: int = 8192,
          path: str | None = None, full: bool = True, compat: bool = False) -> dict:
    """Starts llama-server on another port and measures: startup time · GPU memory (process) · generation speed · 15 interpretation sentences. Stops it at the end.
    Same arguments as the start script (start_llm_server.sh) (--jinja --reasoning-budget 0, ctx, 1 slot)."""
    import urllib.request
    m = get_model(cat, mid)
    gguf = Path(path) if path else model_path(m)
    if not gguf.is_file():
        raise LocalLLMError("not_installed", i18n.Msg("local_llm.bench.not_installed", path=str(gguf), model=str(mid)))
    rt = {"server": server, "build": _server_build(server)} if server else runtime_for(cat, m)
    if not rt:
        raise LocalLLMError("no_runtime", i18n.Msg("local_llm.bench.no_runtime"))
    if _port_pid(port):
        raise LocalLLMError("port_in_use", i18n.Msg("local_llm.bench.port_in_use", port=str(port)))
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = str(Path(rt["server"]).parent) + ":" + env.get("LD_LIBRARY_PATH", "")
    if gpu_layers == 0:
        env["CUDA_VISIBLE_DEVICES"] = ""
    log = Path(tempfile.gettempdir()) / f"efantas_{os.getuid()}_bench_{mid}.log"        # separate per account (cannot write another account's file)
    t0 = time.time()
    logf = open(log, "w")
    proc = subprocess.Popen([rt["server"], "--model", str(gguf), "--port", str(port), "--host", "127.0.0.1", "--n-gpu-layers", str(gpu_layers),
                             "--ctx-size", str(ctx), "--parallel", "1", "--threads", str(min(8, os.cpu_count() or 4)), "--jinja",
                             "--reasoning-budget", "0"], stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            env=env, start_new_session=True)
    try:
        while time.time() - t0 < 600:
            if proc.poll() is not None:
                raise LocalLLMError("start_failed", i18n.Msg("local_llm.bench.exited", log=str(log)), tail=log.read_text(errors="replace")[-800:])
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise LocalLLMError("timeout", i18n.Msg("local_llm.bench.timeout"))
        load_s = round(time.time() - t0, 1)
        vram = _gpu_mem_of(proc.pid) if gpu_layers else None
        body = {"messages": [{"role": "user", "content": KO["speed bench prompt"]}], "max_tokens": 200, "temperature": 0}
        req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            tim = json.loads(r.read()).get("timings") or {}
        res = {"date": time.strftime("%Y-%m-%d"), "build": rt.get("build"), "gpu_layers": gpu_layers, "ctx": ctx, "load_s": load_s,
               "vram_mb": vram, "tokens_per_s": round(tim.get("predicted_per_second") or 0, 1), "prompt_tokens_per_s": round(tim.get("prompt_per_second") or 0, 1)}
        if full:
            if str(HERE) not in sys.path:
                sys.path.insert(0, str(HERE))
            from tasks import eval_interpret as E
            run = E.make_direct(f"http://127.0.0.1:{port}/v1/chat/completions", mid, 1500)
            rows = []
            for text, judge in E.CASES:
                t1 = time.time()
                tok = i18n.use(i18n.KO)                                 # the benchmark's sentences are Korean (as in quick_check)
                try:
                    o = run(text)
                finally:
                    i18n.reset(tok)
                try:
                    why = judge(o, o["task"])
                except Exception as e:                          # noqa: BLE001
                    why = i18n.t("local_llm.check.unjudgeable", error=str(type(e).__name__))
                rows.append({"text": text, "pass": why is None, "why": why, "seconds": round(time.time() - t1, 1), "error": o.get("error"),
                             "task": o.get("task"), "clarify": o.get("clarify"), "status": o.get("status")})
                print(f"  [{i18n.t('local_llm.bench.passed') if why is None else i18n.t('local_llm.bench.failed')}] {text} ({rows[-1]['seconds']}s){'' if why is None else ' — ' + why}", flush=True)
            res["interpret"] = {"passed": sum(r["pass"] for r in rows), "total": len(rows),
                                "avg_s": round(sum(r["seconds"] for r in rows) / len(rows), 1),
                                "failures": E.failure_names(rows)}
            res["rows"] = rows
        if compat:                                              # the app's other LLM purposes (query compile · report · chat · summary · model picking · on-site alerts) — llm_compat.py
            if str(HERE) not in sys.path:
                sys.path.insert(0, str(HERE))
            import llm_compat
            c = llm_compat.run((llm_compat.KO["local sLLM label"], f"http://127.0.0.1:{port}/v1/chat/completions", None, mid), port=port)   # the label the local check knows (safety_chat.LABEL_LOCAL) on every server
            res["compat"] = {k: c[k] for k in ("date", "passed", "total", "purposes")}
            res["compat_rows"] = c["rows"]
        if gpu_layers:
            res["vram_mb_after"] = _gpu_mem_of(proc.pid)
        return res
    finally:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
        logf.close()


# ---------------------------------------------------------------- Overview (shared by API and CLI)

def _catalog_text(msgs: bool, text, key=None):
    """A description text of the list (note · quantized_by) with the entry's sentence key (note_key · quantized_by_key — the sentence
    local_llm.catalog.<key>) → that sentence: with msgs as a sentence (rendered in the request language), without msgs as text in the server's
    language. Only when the sentence's source (English) is that text character for character — a list text edited since goes out as it is
    (the list holds English). Otherwise (no key, e.g. a name such as "unsloth") the text as it is."""
    if isinstance(text, str) and isinstance(key, str) and re.fullmatch(r"[a-z0-9_]+", key) \
            and i18n.t(f"local_llm.catalog.{key}", lang=i18n.SOURCE) == text:
        m = i18n.Msg(f"local_llm.catalog.{key}")
        return m if msgs else i18n.source_text(m)                     # the list holds the source (English); without msgs (the command line) the server's language
    return text


def _case_text(name, suite: str):
    """A failing case as the list keeps it (its English case name) → the Korean sentence that was measured, in the server's language (Korean:
    that sentence; another language: the name). Measurements are data — every reader gets the same text. A name that is no case of
    the suite stays as it is."""
    if not isinstance(name, str):
        return name
    ko = (langdata.load("ko", suite).get("texts") or {}).get(name)
    return ko if isinstance(ko, str) and i18n.DEFAULT == i18n.KO else name


def _device_text(text):
    """A measuring device as the list keeps it (English) → a CPU written with the sentence local_llm.main.cpu_device ('<cpu> (<n> threads)') becomes that
    sentence again in the server's language; anything else (a GPU name) stays as it is."""
    tpl = i18n.catalog(i18n.SOURCE)["messages"].get("local_llm.main.cpu_device")
    if isinstance(text, str) and isinstance(tpl, str) and "{cpu}" in tpl and "{threads}" in tpl:
        pat = re.escape(tpl).replace(re.escape("{cpu}"), "(?P<cpu>.+?)").replace(re.escape("{threads}"), "(?P<threads>[0-9]+)")
        hit = re.fullmatch(pat, text)
        if hit:
            return i18n.source_text(i18n.Msg("local_llm.main.cpu_device", cpu=str(hit["cpu"]), threads=str(hit["threads"])))
    return text


def _measured_view(me):
    """A model's measurements as the overview · tables show them: without the raw rows; failure lists as the measured sentences (_case_text) and the
    CPU device as its sentence (_device_text) — the list keeps English and case names; what is shown is the same for every reader."""
    if not isinstance(me, dict):
        return me

    def interp(d):
        return {**d, "failures": [_case_text(x, "eval_interpret") for x in d["failures"]]} if isinstance(d, dict) and isinstance(d.get("failures"), list) else d

    out = {k: v for k, v in me.items() if k != "rows"}
    if "interpret" in out:
        out["interpret"] = interp(out["interpret"])
    comp = out.get("compat")
    if isinstance(comp, dict) and isinstance(comp.get("purposes"), dict):
        out["compat"] = {**comp, "purposes": {p: ({**v, "failures": [_case_text(x, "llm_compat") for x in v["failures"]]}
                                                  if isinstance(v, dict) and isinstance(v.get("failures"), list) else v) for p, v in comp["purposes"].items()}}
    if "device" in out:
        out["device"] = _device_text(out["device"])
    if isinstance(out.get("cpu"), dict):
        cpu = dict(out["cpu"])
        if "interpret" in cpu:
            cpu["interpret"] = interp(cpu["interpret"])
        if "device" in cpu:
            cpu["device"] = _device_text(cpu["device"])
        out["cpu"] = cpu
    return out


def overview(cat: dict | None = None, hw: dict | None = None, active_path: str | None = None, msgs: bool = False) -> dict:
    """msgs: verdicts · recommendation · build reasons · notices (notes) · list description texts as sentences (server — rendered in the requested language). runtime.installed is runtime.json as is (the record from install time)."""
    cat = cat or load_catalog()
    hw = hw or hardware()
    rt = installed_runtime()
    others = [r for r in find_runtimes() if r["source"] != "efantas"]
    try:
        var, why = pick_variant(hw, cat, msgs=msgs)
        rt_mb = cat["runtime"]["variants"][var]["size_mb"]
    except LocalLLMError as e:
        var, why, rt_mb = None, e.msg if e.msg is not None else str(e), 0
    need_rt = 0 if rt else rt_mb
    act = os.path.realpath(active_path) if active_path else None
    act_ino = None
    if act and os.path.exists(act):
        st = os.stat(act); act_ino = (st.st_dev, st.st_ino)
    rows = []
    for m in cat["models"]:
        f = fit(m, hw, need_rt, msgs=msgs)
        mp = model_path(m)
        active = bool(act) and mp.exists() and (os.path.realpath(mp) == act or (os.stat(mp).st_dev, os.stat(mp).st_ino) == act_ino)
        rows.append({"id": m["id"], "title": m["title"], "hf_id": m["hf_id"], "revision": m.get("revision"), "file": m["file"], "quant": m.get("quant"), "size_mb": m["size_mb"],
                     "license": m.get("license"), "quantized_by": _catalog_text(msgs, m.get("quantized_by"), m.get("quantized_by_key")), "params_b": m.get("params_b"),
                     "note": _catalog_text(msgs, m.get("note"), m.get("note_key")),
                     "recommend": m.get("recommend", True), "measured": _measured_view(m.get("measured") or {}),
                     "fit": f, "installed": is_installed(m), "active": active, "min_build": m.get("min_build"), "vision": vision_info(m)})
    return {"hardware": hw, "runtime": {"installed": rt, "others": others, "variant": var, "variant_why": why, "download_mb": rt_mb,
                                        "tag": cat["runtime"]["tag"], "license": cat["runtime"].get("license")},
            "models": rows, "recommended": recommend(cat, hw, need_rt, msgs=msgs), "catalog_version": cat.get("catalog_version"),
            "paths": {"models": str(models_dir()), "runtime": str(llama_dir())},
            "notes": [_said(msgs, i18n.source_text(i18n.Msg("local_llm.overview.scores")), i18n.Msg("local_llm.overview.scores")),
                      _said(msgs, i18n.source_text(i18n.Msg("local_llm.overview.vision")),
                            i18n.Msg("local_llm.overview.vision")),
                      _said(msgs, i18n.source_text(i18n.Msg("local_llm.overview.pinned")), i18n.Msg("local_llm.overview.pinned")),
                      _said(msgs, i18n.source_text(i18n.Msg("local_llm.overview.gpu_reserve", reserve_mb=str(CV_RESERVE_MB))), i18n.Msg("local_llm.overview.gpu_reserve", reserve_mb=str(CV_RESERVE_MB)))]}


def _compat_cell(c: dict | None) -> str:
    if not c:
        return "-"
    bad = [f"{p} {v['passed']}/{v['total']}" for p, v in (c.get("purposes") or {}).items() if v["passed"] < v["total"]]
    return f"{c['passed']}/{c['total']}" + (f" ({', '.join(bad)})" if bad else "")


def markdown_table(cat: dict) -> str:
    """Measured table for the docs — never copied by hand (the list is the source)"""
    rows = [i18n.t("local_llm.markdown_table.header"), "|---|---|---|---|---|---|---|---|---|---|"]
    for m in sorted(cat["models"], key=lambda m: (-score(m), m["size_mb"])):
        me = m.get("measured") or {}
        it = me.get("interpret") or {}
        cpu = me.get("cpu") or {}
        cit = cpu.get("interpret") or {}
        rows.append(f"| {m['title']} | `{m['hf_id']}` {m.get('quant') or ''} | {m['size_mb'] / 1024:.1f}GB | {m.get('license')} | "
                    f"{it.get('passed', '-')}/{it.get('total', 15)} | {it.get('avg_s', '-')}s | {_compat_cell(me.get('compat'))} | {me.get('tokens_per_s', '-')} tok/s | "
                    f"{((m.get('needs') or {}).get('vram_mb') or 0) / 1024:.1f}GB | "
                    + (f"{cpu.get('tokens_per_s')} tok/s" + (f" · {cit.get('passed')}/{cit.get('total')} · {cit.get('avg_s')}s" if cit else "") if cpu else "-") + " |")
    dev = sorted({_device_text((m.get("measured") or {}).get("device")) for m in cat["models"] if (m.get("measured") or {}).get("device")})
    cdev = sorted({_device_text(((m.get("measured") or {}).get("cpu") or {}).get("device")) for m in cat["models"] if (m.get("measured") or {}).get("cpu")})
    return "\n".join(rows) + i18n.t("local_llm.markdown_table.footer", tag=str(cat['runtime'].get('tag')), gpus=str(', '.join(dev) or '-'),
                                     cpus=str(', '.join(c for c in cdev if c) or '-'))


# ---------------------------------------------------------------- CLI

def _bar(done, total) -> str:
    if not total:
        return f"{done / 2**20:.0f}MB"
    return f"{done / 2**20:.0f}/{total / 2**20:.0f}MB ({100 * done / total:.0f}%)"


def _cli_progress():
    last = {"t": 0.0}

    def say(stage, label="", done=0, total=None, rate_mb_s=None, eta_s=None, note=None):
        now = time.time()
        if note:
            print(f"  {label}: {note}", flush=True)
            return
        if now - last["t"] < 2 and (not total or done < total):
            return
        last["t"] = now
        print(f"  {label}: {_bar(done, total)}" + (f" · {rate_mb_s}MB/s" if rate_mb_s else "") + (i18n.t("local_llm._cli_progress.eta", seconds=str(eta_s)) if eta_s else ""), flush=True)
    return say


def main():
    ap = argparse.ArgumentParser(description=i18n.t("local_llm.main.description"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hw")
    sub.add_parser("list")
    p = sub.add_parser("recommend"); p.add_argument("--short", action="store_true")
    p = sub.add_parser("runtime"); p.add_argument("--variant"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("install"); p.add_argument("model"); p.add_argument("--yes", action="store_true")
    p.add_argument("--no-apply", action="store_true"); p.add_argument("--host", default=os.environ.get("EFANTAS_JETSON", "local"))
    p.add_argument("--no-check", action="store_true"); p.add_argument("--force", action="store_true", help=i18n.t("local_llm.main.help_force"))
    p.add_argument("--no-vision", action="store_true", help=i18n.t("local_llm.main.help_no_vision"))
    sub.add_parser("table")
    p = sub.add_parser("remove"); p.add_argument("model")
    p = sub.add_parser("pin-runtime"); p.add_argument("tag")
    p = sub.add_parser("pin-model"); p.add_argument("hf_id"); p.add_argument("file"); p.add_argument("--id", required=True); p.add_argument("--title")
    p = sub.add_parser("bench"); p.add_argument("model"); p.add_argument("--port", type=int, default=8091); p.add_argument("--server")
    p.add_argument("--gpu-layers", type=int, default=99); p.add_argument("--path"); p.add_argument("--update", action="store_true")
    p.add_argument("--speed-only", action="store_true"); p.add_argument("--out")
    p.add_argument("--compat", action="store_true", help=i18n.t("local_llm.main.help_compat"))
    p.add_argument("--compat-only", action="store_true", help=i18n.t("local_llm.main.help_compat_only"))
    a = ap.parse_args()
    cat = load_catalog()
    try:
        if a.cmd == "hw":
            print(json.dumps(hardware(), ensure_ascii=False, indent=1))
        elif a.cmd in ("list", "recommend"):
            ov = overview(cat)
            if a.cmd == "recommend":
                r = ov["recommended"]
                m = next((x for x in ov["models"] if x["id"] == r["id"]), None)
                if not a.short:
                    print(json.dumps(r, ensure_ascii=False))
                else:
                    print(f"{m['title']} ({m['size_mb'] / 1024:.1f}GB, {m['license']}) — {r['why']}" if m else r["why"])
                return
            hw = ov["hardware"]
            g = _best_gpu(hw)
            print(i18n.t("local_llm.main.this_pc", gpu=str(g['name'] + ' ' + str(g['vram_mb'] // 1024) + 'GB' if g else i18n.t("local_llm.main.no_gpu")),
                         ram_gb=str((hw['ram_mb'] or 0) // 1024), disk_gb=str((hw['disk_free_mb'] or 0) // 1024)))
            rt = ov["runtime"]
            print(i18n.t("local_llm.main.runtime_line", state=str(i18n.t("local_llm.main.installed_tag") + rt['installed']['tag'] + ' ' + rt['installed']['variant'] if rt['installed']
                                                              else i18n.t("local_llm.main.no_helper_runtime")))
                  + (i18n.t("local_llm.main.other_servers", n=str(len(rt['others']))) if rt["others"] else "")
                  + i18n.t("local_llm.main.build_line", variant=str(rt['variant']), why=str(rt['variant_why'])))
            for m in ov["models"]:
                it = m["measured"].get("interpret") or {}
                mark = {"gpu": "○", "gpu_shared": "△", "cpu": "□", "too_big": "×"}[m["fit"]["verdict"]]
                print(i18n.t("local_llm.main.model_row", mark=str(mark), id=f"{m['id']:<22}", size_gb=f"{m['size_mb'] / 1024:5.1f}", passed=str(it.get('passed', '?')),
                             total=str(it.get('total', '?')), tokens_per_s=str(m['measured'].get('tokens_per_s') or '?'), license=f"{m['license']:<11}",
                             installed=i18n.t("local_llm.main.installed") if m['installed'] else '', active=i18n.t("local_llm.main.active") if m['active'] else ''))
            print(i18n.t("local_llm.main.legend"))
            r = ov["recommended"]
            print(i18n.t("local_llm.main.recommended", model=str(r['id']), why=str(r['why'])) if r["id"] else i18n.t("local_llm.main.no_recommendation", why=str(r['why'])))
        elif a.cmd == "runtime":
            hw = hardware()
            var, why = (a.variant, i18n.t("local_llm.install_runtime.variant_given")) if a.variant else pick_variant(hw, cat)
            spec = cat["runtime"]["variants"][var]
            print(i18n.t("local_llm.main.runtime_plan", tag=str(cat['runtime']['tag']), variant=str(var), why=str(why), size_mb=str(spec['size_mb'])))
            if not a.yes:
                print(i18n.t("local_llm.main.need_yes")); return
            rec = install_runtime(cat, a.variant, hw=hw, progress=_cli_progress())
            print(json.dumps(rec, ensure_ascii=False, indent=1))
        elif a.cmd == "install":
            hw = hardware()
            mid = a.model
            if mid == "auto":
                r = recommend(cat, hw, 0 if installed_runtime() else 800)
                if not r["id"]:
                    print(r["why"]); sys.exit(2)
                mid = r["id"]; print(i18n.t("local_llm.job.recommended", model=str(mid), why=str(r['why'])))
            m = get_model(cat, mid)
            rt = runtime_for(cat, m)
            f = fit(m, hw, (0 if rt else 800) + (0 if a.no_vision else mmproj_need_mb(m)))
            print(i18n.t("local_llm.main.chosen", title=str(m['title']), file=str(m['file']), size_mb=str(m['size_mb']), license=str(m['license']), verdict=str(f['label'])))
            vi = vision_info(m)
            if vi["supported"] and not a.no_vision:
                print(i18n.t("local_llm.main.mmproj_file", file=str(vi['file']), size_mb=str(vi['size_mb']))
                      + (i18n.t("local_llm.main.mmproj_present") if vi["installed"] else i18n.t("local_llm.main.mmproj_with")))
            if f["verdict"] == "too_big" and not a.force:
                print(i18n.t("local_llm.main.too_big")); sys.exit(2)
            if not f["disk_ok"]:
                print(i18n.t("local_llm.main.disk_short", disk_mb=str(f['disk_need_mb']))); sys.exit(2)
            if not a.yes:
                print(i18n.t("local_llm.main.need_yes")); return
            say = _cli_progress()
            if not rt:
                print(i18n.t("local_llm.main.step_runtime"))
                rt = install_runtime(cat, hw=hw, progress=say)
                print(f"   {rt['server']} (build {rt['build']}, {rt['variant']})")
            else:
                print(i18n.t("local_llm.main.runtime_reused", server=str(rt['server']), build=str(rt['build'])))
            print(i18n.t("local_llm.main.step_download"))
            res = install_model(cat, mid, progress=say, vision=not a.no_vision)
            print(f"   {res['path']}" + (f"\n   {res['mmproj']['path']}" if res.get("mmproj") else ""))
            if res.get("mmproj_error"):
                print(i18n.t("local_llm.main.mmproj_failed", code=str(res['mmproj_error']['code'])))
            if a.no_apply:
                return
            from orchestrator import is_local
            if not is_local(a.host):
                print(i18n.t("local_llm.main.remote_mode")); return
            print(i18n.t("local_llm.main.step_apply"))
            out = apply_local(m, rt, host=a.host, verdict=f["verdict"])
            print(i18n.t("local_llm.main.verified", tokens_per_s=str((out.get('verified') or {}).get('tokens_per_s'))))
            if not a.no_check:
                print(i18n.t("local_llm.main.step_check"))
                qc = quick_check("http://127.0.0.1:8080/v1/chat/completions", mid)
                for r_ in qc["rows"]:
                    print(f"   [{i18n.t('local_llm.bench.passed') if r_['pass'] else i18n.t('local_llm.bench.failed')}] {r_['text']} ({r_['seconds']}s)")
                print(f"   {qc['passed']}/{qc['total']}")
        elif a.cmd == "table":
            print(markdown_table(cat))
        elif a.cmd == "remove":
            import fetch_deploy as fd
            import model_registry as R
            from orchestrator import is_local
            L = R.llm_layer(R.load_manifest(fd.DEVICE)) or {}
            dirs = [Path(os.path.expanduser(fd.LLM_DIR))] if is_local(os.environ.get("EFANTAS_JETSON", "local")) else []
            print(json.dumps(remove_model(cat, a.model, {L.get("path")}, dirs), ensure_ascii=False))
        elif a.cmd == "pin-runtime":
            print(json.dumps(pin_runtime(cat, a.tag), ensure_ascii=False)[:600]); save_catalog(cat)
        elif a.cmd == "pin-model":
            print(json.dumps(pin_model(cat, a.hf_id, a.file, a.id, a.title), ensure_ascii=False, indent=1)); save_catalog(cat)
        elif a.cmd == "bench":
            res = bench(cat, a.model, port=a.port, server=a.server, gpu_layers=a.gpu_layers, path=a.path,
                        full=not (a.speed_only or a.compat_only), compat=a.compat or a.compat_only)
            g = _best_gpu(hardware())
            res["device"] = (g or {}).get("name") if a.gpu_layers else cpu_device()
            print(json.dumps({k: v for k, v in res.items() if k not in ("rows", "compat_rows")}, ensure_ascii=False))
            if a.out:
                Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            if a.update:
                m = get_model(cat, a.model)
                meas = m.setdefault("measured", {})
                if a.gpu_layers:
                    meas.update({k: res[k] for k in ("date", "build", "device", "load_s", "tokens_per_s") if res.get(k) is not None})
                    if res.get("interpret"):
                        meas["interpret"] = res["interpret"]
                    if res.get("compat"):
                        meas["compat"] = res["compat"]
                    if res.get("vram_mb"):
                        m.setdefault("needs", {})["vram_mb"] = max(res["vram_mb"], res.get("vram_mb_after") or 0)
                else:
                    meas["cpu"] = {k: res[k] for k in ("date", "build", "device", "load_s", "tokens_per_s") if res.get(k) is not None}
                    if res.get("interpret"):
                        meas["cpu"]["interpret"] = res["interpret"]
                save_catalog(cat)
    except LocalLLMError as e:
        print(i18n.t("local_llm.main.error", code=str(e.code), error=str(e)), file=sys.stderr)
        if e.detail:
            print(json.dumps(e.detail, ensure_ascii=False)[:600], file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
