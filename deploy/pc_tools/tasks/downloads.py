"""Download progress · cancellation (2026-10-11) — shared by first-time setup · additional models · face models.

One Progress per command (command_id). It carries the stage · bytes · file count · speed · time remaining · whether it can be cancelled, and is included in the command lookup (GET /api/v1/commands/{id}).

- Downloading into the Hugging Face cache happens in a **child process**. Cancelling ends that process — it stops immediately, even in the middle of a large file.
- Progress bytes are counted by reading, in the cache's blobs folder, the sizes of the finished files · pieces (.incomplete) of the files being downloaded this time (the amount actually written to disk).
- On cancel or failure, the pieces (.incomplete) being downloaded this time are deleted. Downloading again starts from the beginning — measured (2026-10-11, OWLv2 620MB):
  after a cancel, Hugging Face discarded the 559MB piece left behind on the next download and started over (Xet storage). Resuming does not work, so the piece would only take up disk space.
- If the server dies, the child process ends with it (PDEATHSIG).
"""
from __future__ import annotations

import ctypes
import fnmatch
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import i18n

ON_CANCEL = "partial_removed"                        # on cancel · failure the pieces being downloaded are deleted — downloading again starts from the beginning
POLL_S = 0.5

_CHILD = r"""
import json, sys
from huggingface_hub import snapshot_download
a = json.loads(sys.argv[1])
p = snapshot_download(a["repo"], revision=a.get("revision"), allow_patterns=a["allow"])
print(json.dumps({"path": p}))
"""


class Cancelled(Exception):
    """The user cancelled. It stopped with bytes_done downloaded, and the pieces being downloaded were deleted."""

    def __init__(self, bytes_done: int = 0):
        super().__init__("cancelled")
        self.bytes_done = int(bytes_done)


class DownloadError(Exception):
    def __init__(self, message):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg) — .message is the original (Korean), responses are in the requested language
        super().__init__(message)
        self.message = message


class Progress:
    """Progress state of one command. Several threads (the downloading side · the querying side) look at it together."""

    def __init__(self):
        self.lock = threading.Lock()
        self.phase = "queued"
        self.bytes_done, self.bytes_total = 0, None
        self.files_done, self.files_total = 0, None
        self.cancellable = True
        self.cancel_requested = False
        self.cancel_requested_at = None
        self.updated = self.started = time.time()
        self._samples = []                           # (time, bytes) — speed over the last few seconds

    def update(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)
            now = time.time()
            self.updated = now
            if "bytes_done" in kw:
                self._samples = [s for s in self._samples if now - s[0] <= 5.0] + [(now, int(kw["bytes_done"]))]

    def request_cancel(self) -> bool:
        with self.lock:
            if not self.cancellable:
                return False
            if not self.cancel_requested:
                self.cancel_requested, self.cancel_requested_at = True, time.time()
            return True

    def public(self) -> dict:
        with self.lock:
            rate = None
            if len(self._samples) >= 2 and self._samples[-1][0] > self._samples[0][0]:
                rate = max(0.0, (self._samples[-1][1] - self._samples[0][1]) / (self._samples[-1][0] - self._samples[0][0]))
            total = self.bytes_total
            pct = round(100.0 * self.bytes_done / total, 1) if total else None
            eta = round((total - self.bytes_done) / rate, 1) if total and rate and rate > 0 and self.bytes_done < total else None
            return {"phase": self.phase, "bytes_done": int(self.bytes_done), "bytes_total": total, "percent": pct,
                    "files_done": self.files_done, "files_total": self.files_total,
                    "rate_bytes_per_s": round(rate) if rate is not None else None, "eta_s": eta,
                    "cancellable": self.cancellable, "cancel_requested": self.cancel_requested,
                    "elapsed_s": round(time.time() - self.started, 1)}


def _repo_cache(repo: str) -> Path:
    from huggingface_hub import constants
    return Path(constants.HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def plan(repo: str, allow: list, revision: str | None = None) -> dict:
    """List and sizes of the files to download (the denominator of progress). Also returns the cache blob names (sha256 for LFS, otherwise the git blob id)."""
    from huggingface_hub import HfApi
    info = HfApi().model_info(repo, revision=revision, files_metadata=True)
    files = []
    for s in info.siblings or []:
        if any(fnmatch.fnmatch(s.rfilename, pat) for pat in allow):
            lfs = getattr(s, "lfs", None)
            blob = (lfs.get("sha256") if isinstance(lfs, dict) else getattr(lfs, "sha256", None)) or s.blob_id
            files.append({"path": s.rfilename, "size": int(s.size or 0), "blob": blob})
    return {"repo": repo, "revision": info.sha, "files": files, "total": sum(f["size"] for f in files)}


def _on_disk(repo: str, files: list) -> tuple[int, int]:
    """Amount written to the cache for the files of this download (finished + pieces) and the number of fully downloaded files"""
    blobs = _repo_cache(repo) / "blobs"
    done = n = 0
    for f in files:
        if not f.get("blob"):
            continue
        p = blobs / f["blob"]
        try:
            done += p.stat().st_size
            n += 1
            continue
        except OSError:
            pass
        try:
            done += (blobs / (f["blob"] + ".incomplete")).stat().st_size
        except OSError:
            pass
    return done, n


def _remove_partials(repo: str, files: list) -> int:
    """Delete the pieces being downloaded this time (blobs/<blob>.incomplete). Fully downloaded files are left as they are. Returns the bytes deleted."""
    blobs = _repo_cache(repo) / "blobs"
    freed = 0
    for f in files:
        if not f.get("blob"):
            continue
        p = blobs / (f["blob"] + ".incomplete")
        try:
            freed += p.stat().st_size
            p.unlink()
        except OSError:
            pass
    return freed


def _die_with_parent():
    try:
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)       # PR_SET_PDEATHSIG — if the server dies, the download stops too
    except OSError:
        pass


def hf_snapshot(repo: str, allow: list, revision: str | None = None, progress: Progress | None = None,
                planned: dict | None = None, offset: int = 0, files_offset: int = 0) -> str:
    """Run snapshot_download in a child process, filling in progress and accepting cancellation. Returns the snapshot folder.
    Given planned, that plan (sizes) is used; offset · files_offset are the amounts already downloaded when downloading several repositories in a row."""
    pl = planned or plan(repo, allow, revision)
    if progress is not None:
        if progress.cancel_requested:
            raise Cancelled(offset)
        if planned is None:
            progress.update(phase="downloading", bytes_total=pl["total"] + offset, files_total=len(pl["files"]) + files_offset)
        else:
            progress.update(phase="downloading")
    env = {**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1"}
    args = json.dumps({"repo": repo, "revision": revision, "allow": list(allow)})
    proc = subprocess.Popen([sys.executable, "-c", _CHILD, args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            env=env, preexec_fn=_die_with_parent)
    out = {"stdout": b"", "stderr": b""}

    def drain(name, pipe):                                          # so the child does not stall on a full pipe
        out[name] = pipe.read()
    readers = [threading.Thread(target=drain, args=(n, p), daemon=True) for n, p in (("stdout", proc.stdout), ("stderr", proc.stderr))]
    for t in readers:
        t.start()
    try:
        while proc.poll() is None:
            if progress is not None:
                done, n = _on_disk(repo, pl["files"])
                progress.update(bytes_done=offset + min(done, pl["total"] or done), files_done=files_offset + n)
                if progress.cancel_requested:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=10)
                    done, _ = _on_disk(repo, pl["files"])
                    _remove_partials(repo, pl["files"])
                    raise Cancelled(offset + done)
            time.sleep(POLL_S)
    finally:
        if proc.poll() is None:
            proc.kill()
        for t in readers:
            t.join(timeout=5)
        for pipe in (proc.stdout, proc.stderr):
            pipe.close()
        proc.wait(timeout=10)
    if proc.returncode != 0:
        _remove_partials(repo, pl["files"])
        tail = out["stderr"].decode("utf-8", "replace").strip().splitlines()[-1:] or [f"exit {proc.returncode}"]
        raise DownloadError(i18n.Msg("download.failed", error=str(tail[0])[:300]))
    try:
        path = json.loads(out["stdout"].decode("utf-8").strip().splitlines()[-1])["path"]
    except (ValueError, IndexError, KeyError) as e:
        raise DownloadError(i18n.Msg("download.location_unknown", error=type(e).__name__)) from e
    if progress is not None:
        done, n = _on_disk(repo, pl["files"])
        progress.update(bytes_done=offset + max(done, pl["total"]), files_done=files_offset + len(pl["files"]))
    return path


def url_file(url: str, dest: Path, sha256: str, size: int | None = None, progress: Progress | None = None, timeout: float = 30.0) -> Path:
    """Download one file from a public URL, verify its SHA-256, then put it in place (for small model files — downloaded in this process).
    If the hash differs, it is not put in place. On cancel · failure, the piece being downloaded is deleted. Only https is accepted."""
    import hashlib
    import urllib.request
    if not url.startswith("https://"):
        raise DownloadError(i18n.Msg("download.https_only"))
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.part")
    done, h = 0, hashlib.sha256()
    if progress is not None:
        if progress.cancel_requested:
            raise Cancelled(0)
        progress.update(phase="downloading", bytes_total=size, files_total=1, bytes_done=0, files_done=0)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "efantas-setup"}), timeout=timeout) as r, open(tmp, "wb") as f:
            limit = (size or 0) * 2 + (1 << 20)                       # if it is much larger than the announced size, it is a different file — do not download it to the end
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                done += len(chunk)
                if size and done > limit:
                    raise DownloadError(i18n.Msg("download.larger_than_known"))
                h.update(chunk)
                f.write(chunk)
                if progress is not None:
                    progress.update(bytes_done=done)
                    if progress.cancel_requested:
                        raise Cancelled(done)
        if h.hexdigest() != sha256:
            raise DownloadError(i18n.Msg("download.sha_mismatch"))
        os.replace(tmp, dest)
    except (Cancelled, DownloadError):
        raise
    except Exception as e:                                          # noqa: BLE001
        raise DownloadError(i18n.source_clip(i18n.Msg("download.failed", error=f"{type(e).__name__}: {e}"[:300]), 300)) from e
    finally:
        tmp.unlink(missing_ok=True)
    if progress is not None:
        progress.update(files_done=1)
    return dest
