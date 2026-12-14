#!/usr/bin/env python3
"""artifacts.py — local model artifact store · checks.

When the app **uploads** model files from the PC (ONNX · GGUF + companion files) to the server, they are kept here, and `artifact_id` · content hash · size · state are returned.
**Receiving a file does not mean running it** — without loading arbitrary Python, only the ONNX graph header (onnx package, external data not loaded) and the GGUF header (parsed directly) are read.
Registration (card) refers to this store through `registration/prepare {source: local_artifact, artifact_id}`, and deployment uses the existing local card path (`artifacts.onnx`/`artifacts.gguf`).

    <EFANTAS_HOME|~/efantas_events>/artifacts/<artifact_id>/manifest.json + files
    states: receiving (receiving files) → complete (marked complete + check results) | cancelled | failed
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import threading
import time
from pathlib import Path

from tasks import i18n

ROOT = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events")) / "artifacts"
MODEL_EXT = {".onnx": "onnx", ".gguf": "gguf"}
COMPANION_EXT = {".json", ".txt", ".yaml", ".yml", ".npz", ".md", ".csv"}
MAX_MB = int(os.environ.get("EFANTAS_ARTIFACT_MAX_MB") or 8192)
MAX_FILES = 12
STATES = ("receiving", "complete", "cancelled", "failed")
_MANIFEST_LOCK = threading.Lock()   # manifest read-modify-save happens inside this lock (concurrent requests within the same process)
GGUF_MAX_STR = 1 << 20              # cap on GGUF string values (1MB) — do not trust header length fields into huge allocations
GGUF_MAX_KV = 100_000


class ArtifactError(Exception):
    """code tells callers what happened without reading the sentence: "limit_exceeded" for a size or file-count limit (HTTP 413 on upload), None otherwise."""

    def __init__(self, message: str = "", code: str | None = None):
        super().__init__(message)
        self.code = code


LIMIT_EXCEEDED = "limit_exceeded"


def capabilities() -> dict:
    return {"model_formats": {"onnx": [".onnx"], "gguf": [".gguf"]},
            "companion_formats": sorted(COMPANION_EXT),
            "companions_understood": {"classes.json": i18n.t("artifacts.capabilities.classes_json"), "labels.txt": i18n.t("artifacts.capabilities.labels_txt"),
                                      "config.json": i18n.t("artifacts.capabilities.config_json")},
            "max_mb": MAX_MB, "max_files": MAX_FILES, "multi_part_gguf": i18n.t("artifacts.capabilities.multi_part_gguf"),
            "upload": {"method": "POST", "path": "/api/models/artifacts/upload", "multipart": ["file", "artifact_id?", "name?", "sha256?", "command_id?"]},
            "complete": {"method": "POST", "path": "/api/models/artifacts/{artifact_id}/complete"},
            "register": {"method": "POST", "path": "/api/models/registration/prepare", "body": {"source": "local_artifact", "artifact_id": "…", "declared": {"family": "rtdetr|clip|owlvit|gguf", "license": "…", "classes?": [], "io_contract?": {"input_hw": [640, 640], "preprocess": "rtdetr_hf"}}}},
            "no_execution": i18n.t("artifacts.capabilities.no_execution")}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


RESERVED_NAMES = ("manifest.json",)   # the store's own files — not accepted as companion file names (prevents overwriting)
COMPANION_MAX_MB = 32                  # cap for companion files (classes.json etc.) — read whole during the completion check
ONNX_MAX_MB = 2000                     # protobuf 2GB limit — larger ONNX files are not checked (parsed)


def _safe_name(name: str) -> str:
    base = os.path.basename(name or "").strip()
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return base or "file"


safe_name = _safe_name


def _check_name(fname: str) -> None:
    low = fname.lower()
    if any(low == r or low.startswith(r + ".") for r in RESERVED_NAMES):
        raise ArtifactError(i18n.t("artifacts._check_name.reserved", name=str(fname)))


def new_id(name: str) -> str:
    return f"art_{int(time.time())}_{hashlib.sha1(f'{name}{time.time_ns()}'.encode()).hexdigest()[:6]}"


def path_of(aid: str) -> Path:
    if not re.fullmatch(r"art_[0-9]+_[0-9a-f]{6}", aid or ""):
        raise ArtifactError(i18n.t("artifacts.path_of.bad_id", value=f"{aid!r}"))
    return ROOT / aid


def load(aid: str) -> dict | None:
    try:
        p = path_of(aid) / "manifest.json"
    except ArtifactError:
        return None
    if not p.is_file():
        return None
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None                                            # so one broken manifest does not block the whole list
    return m if isinstance(m, dict) and m.get("artifact_id") == aid else None


def save(m: dict) -> Path:
    d = path_of(m["artifact_id"])                              # re-check the id format — the manifest content is not trusted as-is for paths
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "manifest.json.tmp"
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, d / "manifest.json")
    return d / "manifest.json"


def list_all() -> list[dict]:
    out = []
    if not ROOT.is_dir():
        return out
    for d in sorted(ROOT.iterdir()):
        m = load(d.name) if d.is_dir() else None
        if m:
            out.append(m)
    return out


def gc(max_age_s: float = 86400.0) -> list:
    """Delete receiving artifacts left for a long time (interrupted uploads etc.). Returns the list of deleted ids."""
    gone = []
    for m in list_all():
        if m.get("state") != "receiving":
            continue
        try:
            age = time.time() - time.mktime(time.strptime(m.get("created_at") or "", "%Y-%m-%d %H:%M:%S"))
        except (ValueError, OverflowError):
            continue
        if age > max_age_s:
            remove(m); gone.append(m["artifact_id"])
    return gone


def create(name: str | None = None) -> dict:
    m = {"artifact_id": new_id(name or "artifact"), "name": _safe_name(name or "artifact"), "state": "receiving",
         "files": [], "primary": None, "kind": None, "created_at": _now(), "completed_at": None, "inspect": None, "error": None}
    save(m)
    return m


def public(m: dict) -> dict:
    """For responses — id · hash · size · state instead of the storage path."""
    return {k: m.get(k) for k in ("artifact_id", "name", "state", "kind", "primary", "created_at", "completed_at", "inspect", "error", "duplicate_of",
                                  "resources", "referenced_by")} | \
           {"files": [{k: f.get(k) for k in ("name", "size", "sha256", "kind", "received_at")} for f in m.get("files") or []],
            "total_mb": round(sum(f.get("size") or 0 for f in m.get("files") or []) / 1e6, 1)}


def classify_file(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in MODEL_EXT:
        return MODEL_EXT[ext]
    if ext in COMPANION_EXT:
        return "companion"
    raise ArtifactError(i18n.t("artifacts.classify_file.not_allowed", name=str(filename), models=str(sorted(MODEL_EXT)), companions=str(sorted(COMPANION_EXT))))


_INFLIGHT: set = set()          # (artifact_id, file name) — the same name is not received concurrently
_INFLIGHT_LOCK = threading.Lock()


class FileWriter:
    """Receive one file in chunks — on exceeding the cap · hash mismatch · interruption, the .part is deleted. It enters the manifest only on completion (finish).
    finish **re-reads the manifest from disk** and adds the entry — so it does not overwrite the entries of other files uploaded concurrently to the same artifact."""

    def __init__(self, m: dict, filename: str):
        if m["state"] != "receiving":
            raise ArtifactError(i18n.t("artifacts.FileWriter.not_receiving", state=str(m['state'])))
        if len(m["files"]) >= MAX_FILES:
            raise ArtifactError(i18n.t("artifacts.FileWriter.too_many_files", limit=str(MAX_FILES)), code=LIMIT_EXCEEDED)
        self.fname = _safe_name(filename)
        self.kind = classify_file(self.fname)                  # classify by the sanitized name (the original name's extension can disappear after sanitizing)
        _check_name(self.fname)
        self.limit = (COMPANION_MAX_MB if self.kind == "companion" else MAX_MB) * 1e6
        if any(f["name"] == self.fname for f in m["files"]):
            raise ArtifactError(i18n.t("artifacts.FileWriter.same_name_exists", name=str(self.fname)))
        self.key = (m["artifact_id"], self.fname)
        with _INFLIGHT_LOCK:
            if self.key in _INFLIGHT:
                raise ArtifactError(i18n.t("artifacts.FileWriter.same_name_receiving", name=str(self.fname)))
            _INFLIGHT.add(self.key)
        self.m = m
        self.dir = ROOT / m["artifact_id"]; self.dir.mkdir(parents=True, exist_ok=True)
        self.tmp = self.dir / (self.fname + ".part")
        self.h = hashlib.sha256(); self.total = 0
        try:
            self.out = open(self.tmp, "wb")
        except BaseException:
            self._release(); raise

    def _release(self) -> None:
        with _INFLIGHT_LOCK:
            _INFLIGHT.discard(self.key)

    def write(self, chunk: bytes) -> None:
        if not chunk:
            return
        self.total += len(chunk)
        if self.total > self.limit:
            self.abort(); raise ArtifactError(i18n.t("artifacts.FileWriter.too_big", limit_mb=str(int(self.limit / 1e6)),
                                                     what=i18n.t("artifacts.FileWriter.companion_file") if self.kind == 'companion' else i18n.t("artifacts.FileWriter.model_file")),
                                              code=LIMIT_EXCEEDED)
        self.h.update(chunk); self.out.write(chunk)

    def abort(self) -> None:
        try:
            self.out.close()
        finally:
            self.tmp.unlink(missing_ok=True)
            self._release()

    def finish(self, declared_sha256: str | None = None) -> dict:
        try:
            self.out.close()
            sha = self.h.hexdigest()
            if declared_sha256 and declared_sha256.strip().lower() != sha:
                self.tmp.unlink(missing_ok=True)
                raise ArtifactError(i18n.t("artifacts.FileWriter.hash_mismatch", declared=str(declared_sha256[:12]), received=str(sha[:12])))
            with _MANIFEST_LOCK:
                cur = load(self.m["artifact_id"]) or self.m          # add to the latest manifest on disk (preserves concurrent uploads)
                if cur.get("state") != "receiving":
                    self.tmp.unlink(missing_ok=True)
                    raise ArtifactError(i18n.t("artifacts.FileWriter.state_changed", state=str(cur.get('state'))))
                if len(cur["files"]) >= MAX_FILES:
                    self.tmp.unlink(missing_ok=True)
                    raise ArtifactError(i18n.t("artifacts.FileWriter.too_many_files", limit=str(MAX_FILES)), code=LIMIT_EXCEEDED)
                os.replace(self.tmp, self.dir / self.fname)
                f = {"name": self.fname, "size": self.total, "sha256": sha, "kind": self.kind, "received_at": _now()}
                cur["files"].append(f)
                save(cur)
                self.m.clear(); self.m.update(cur)                    # bring the caller's copy up to date too
            return f
        finally:
            self._release()


def write_file(m: dict, filename: str, chunks, declared_sha256: str | None = None) -> dict:
    """Take a chunk iterator, write the file and record the hash · size (for synchronous calls — the server uses FileWriter directly)."""
    w = FileWriter(m, filename)
    try:
        for chunk in chunks:
            w.write(chunk)
    except BaseException:
        w.abort(); raise
    return w.finish(declared_sha256)


def _read_companions(m: dict) -> dict:
    d = path_of(m["artifact_id"])
    out: dict = {}
    names = {f["name"]: f for f in m["files"] if (f.get("size") or 0) <= COMPANION_MAX_MB * 1e6}
    if "classes.json" in names:
        try:
            v = json.loads((d / "classes.json").read_text(encoding="utf-8"))
            if isinstance(v, dict):
                v = [v[k] for k in sorted(v, key=lambda x: int(x) if str(x).isdigit() else str(x))]
            if isinstance(v, list) and all(isinstance(x, str) for x in v):
                out["classes"] = v
        except Exception as e:                                 # noqa: BLE001
            out["classes_error"] = f"classes.json: {type(e).__name__}: {e}"[:120]
    elif "labels.txt" in names:
        try:
            out["classes"] = [ln.strip() for ln in (d / "labels.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
        except Exception as e:                                 # noqa: BLE001
            out["classes_error"] = f"labels.txt: {type(e).__name__}: {e}"[:120]
    if "config.json" in names:
        try:
            cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                out["hf_config"] = {"architectures": cfg.get("architectures"), "model_type": cfg.get("model_type"),
                                    "id2label": cfg.get("id2label"), "image_size": ((cfg.get("vision_config") or {}).get("image_size") if isinstance(cfg.get("vision_config"), dict) else None)}
                if not out.get("classes") and isinstance(cfg.get("id2label"), dict) and cfg["id2label"]:
                    out["classes"] = [cfg["id2label"][k] for k in sorted(cfg["id2label"], key=lambda x: int(x) if str(x).isdigit() else 0)]
        except Exception as e:                                 # noqa: BLE001
            out["config_error"] = f"config.json: {type(e).__name__}: {e}"[:120]
    return out


_ONNX_DT = {1: "FLOAT", 2: "UINT8", 3: "INT8", 6: "INT32", 7: "INT64", 10: "FLOAT16", 11: "DOUBLE", 16: "BFLOAT16"}
_ONNX_BYTES = {"FLOAT": 4, "UINT8": 1, "INT8": 1, "INT32": 4, "INT64": 8, "FLOAT16": 2, "DOUBLE": 8, "BFLOAT16": 2}


def inspect_onnx(path: Path) -> dict:
    import onnx                                                 # present in the server Python (model_test.check_onnx uses it too)
    if path.stat().st_size > ONNX_MAX_MB * 1e6:
        raise ArtifactError(i18n.source_text(i18n.Msg("artifacts.inspect_onnx.too_big", size_mb=f"{path.stat().st_size / 1e6:.0f}", limit_mb=str(ONNX_MAX_MB))))
    m = onnx.load(str(path), load_external_data=False)          # weights are not read — only the graph signature
    def _vi(v):
        tt = v.type.tensor_type
        return {"name": v.name, "dtype": _ONNX_DT.get(tt.elem_type, str(tt.elem_type)),
                "shape": [(d.dim_value if d.dim_value else (d.dim_param or "?")) for d in tt.shape.dim]}
    params = 0; wdt: dict = {}
    for t in m.graph.initializer:
        n = 1
        for d in t.dims:
            n *= int(d)
        params += n
        dt = _ONNX_DT.get(t.data_type, str(t.data_type)); wdt[dt] = wdt.get(dt, 0) + n
    ops = {}
    for node in m.graph.node:
        ops[node.op_type] = ops.get(node.op_type, 0) + 1
    custom = sorted({node.domain for node in m.graph.node if node.domain and node.domain not in ("", "ai.onnx", "ai.onnx.ml")})
    return {"format": "onnx", "ir_version": m.ir_version, "opset": {o.domain or "ai.onnx": o.version for o in m.opset_import},
            "producer": f"{m.producer_name} {m.producer_version}".strip(),
            "inputs": [_vi(v) for v in m.graph.input], "outputs": [_vi(v) for v in m.graph.output],
            "params_m": round(params / 1e6, 1), "weight_dtypes": wdt, "nodes": sum(ops.values()), "op_types": len(ops),
            "custom_op_domains": custom, "external_data": any(t.data_location == 1 for t in m.graph.initializer)}


_GGUF_TYPES = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}   # 8 string, 9 array


GGUF_MAX_ARRAY = 1 << 22             # 4M — headroom for tokenizer token lists (hundreds of thousands)


def _gguf_read(f, t: int, depth: int = 0):
    if t == 8:
        (n,) = struct.unpack("<Q", f.read(8))
        if n > GGUF_MAX_STR:
            raise ArtifactError(i18n.source_text(i18n.Msg("artifacts._gguf_read.string_too_long", n=str(n), limit=str(GGUF_MAX_STR))))
        return f.read(n).decode("utf-8", "replace")
    if t == 9:
        (et,) = struct.unpack("<I", f.read(4)); (n,) = struct.unpack("<Q", f.read(8))
        if n > GGUF_MAX_ARRAY or depth > 1:
            raise ArtifactError(i18n.source_text(i18n.Msg("artifacts._gguf_read.bad_array", n=str(n), depth=str(depth))))
        if et in _GGUF_TYPES:                                  # scalar arrays are skipped in one go (tokenizer scores etc.)
            sz = struct.calcsize("<" + _GGUF_TYPES[et]); f.seek(sz * n, 1); return {"array": n, "elem": et}
        for _ in range(n):                                     # string arrays (token lists of 150k) are followed by length only
            _gguf_read(f, et, depth + 1)
        return {"array": n, "elem": et}
    fmt = _GGUF_TYPES.get(t)
    if not fmt:
        raise ArtifactError(i18n.source_text(i18n.Msg("artifacts._gguf_read.unknown_type", type=str(t))))
    (v,) = struct.unpack("<" + fmt, f.read(struct.calcsize("<" + fmt))); return v


def inspect_gguf(path: Path) -> dict:
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ArtifactError(i18n.source_text(i18n.Msg("artifacts.inspect_gguf.not_gguf")))
        (ver,) = struct.unpack("<I", f.read(4))
        if ver < 2:
            raise ArtifactError(i18n.source_text(i18n.Msg("artifacts.inspect_gguf.old_version", version=str(ver))))
        n_t, n_kv = struct.unpack("<QQ", f.read(16))
        if n_kv > GGUF_MAX_KV:
            raise ArtifactError(i18n.source_text(i18n.Msg("artifacts.inspect_gguf.bad_kv_count", n=str(n_kv))))
        meta = {}
        for _ in range(n_kv):
            (kl,) = struct.unpack("<Q", f.read(8))
            if kl > 4096:
                raise ArtifactError(i18n.source_text(i18n.Msg("artifacts.inspect_gguf.bad_key_length", n=str(kl))))
            key = f.read(kl).decode("utf-8", "replace")
            (t,) = struct.unpack("<I", f.read(4)); v = _gguf_read(f, t)
            if not isinstance(v, dict) and (key.startswith("general.") or key.endswith((".context_length", ".block_count", ".embedding_length", ".attention.head_count"))):
                meta[key] = v
    arch = meta.get("general.architecture")
    return {"format": "gguf", "version": ver, "tensors": n_t, "kv": n_kv, "architecture": arch, "name": meta.get("general.name"),
            "file_type": meta.get("general.file_type"), "context_length": meta.get(f"{arch}.context_length") if arch else None,
            "block_count": meta.get(f"{arch}.block_count") if arch else None,
            "split": {"no": meta.get("split.no"), "count": meta.get("split.count")} if "split.count" in meta else None}


def complete(m: dict) -> dict:
    """Mark complete: a model file must be present, and the header check result is recorded. On failure state=failed + error (the files are kept).
    The decision re-reads the manifest from disk (so files added by concurrent uploads are not missed)."""
    with _MANIFEST_LOCK:
        cur = load(m["artifact_id"])
        if cur:
            m.clear(); m.update(cur)
    if m["state"] == "complete":
        return m
    if m["state"] != "receiving":
        raise ArtifactError(i18n.t("artifacts.complete.cannot_complete", state=str(m['state'])))
    with _INFLIGHT_LOCK:
        if any(k[0] == m["artifact_id"] for k in _INFLIGHT):
            raise ArtifactError(i18n.t("artifacts.complete.still_receiving"))
    models = [f for f in m["files"] if f["kind"] in ("onnx", "gguf")]
    if not models:
        raise ArtifactError(i18n.t("artifacts.complete.no_model_file"))
    kinds = {f["kind"] for f in models}
    if len(kinds) > 1:
        raise ArtifactError(i18n.t("artifacts.complete.mixed_kinds"))
    kind = kinds.pop()
    if kind == "onnx" and len(models) > 1:
        raise ArtifactError(i18n.t("artifacts.complete.one_onnx"))
    models.sort(key=lambda f: f["name"])
    primary = models[0]["name"]
    d = ROOT / m["artifact_id"]
    try:
        insp = inspect_onnx(d / primary) if kind == "onnx" else inspect_gguf(d / primary)
        if kind == "gguf":
            insp["parts"] = [f["name"] for f in models]
            insp["size_mb"] = round(sum(f["size"] for f in models) / 1e6)
        else:
            insp["size_mb"] = round(models[0]["size"] / 1e6)
        insp["companions"] = _read_companions(m)
    except Exception as e:                                     # noqa: BLE001
        m.update(state="failed", error=i18n.source_text(i18n.Msg("artifacts.complete.check_failed", etype=str(type(e).__name__), error=str(e)))[:200], kind=kind, primary=primary)
        save(m); return m
    m.update(state="complete", kind=kind, primary=primary, inspect=insp, completed_at=_now(), error=None)
    m["resources"] = resources(m)
    sha = models[0]["sha256"]
    m["duplicate_of"] = next((o["artifact_id"] for o in list_all() if o["artifact_id"] != m["artifact_id"] and o.get("state") == "complete"
                              and any(f.get("sha256") == sha for f in o.get("files") or [])), None)
    save(m)
    return m


def resources(m: dict) -> dict:
    """Only computable resources — unknowns are left as unconfirmed."""
    insp = m.get("inspect") or {}
    if m.get("kind") == "gguf":
        sz = insp.get("size_mb") or 0
        return {"file_mb": sz, "ram_mb_estimate": int(sz * 1.15 + 400) if sz else None, "gpu": i18n.source_text(i18n.Msg("artifacts.resources.gguf_gpu")), "runtime": "llama-server",
                "device_build": None, "verified": False, "note": i18n.source_text(i18n.Msg("artifacts.resources.gguf_note"))}
    return {"file_mb": insp.get("size_mb"), "params_m": insp.get("params_m"), "weight_dtypes": insp.get("weight_dtypes"),
            "gpu": i18n.source_text(i18n.Msg("artifacts.resources.onnx_gpu")), "device_build": i18n.source_text(i18n.Msg("artifacts.resources.onnx_device_build")),
            "custom_ops": insp.get("custom_op_domains") or [], "verified": False,
            "note": i18n.source_text(i18n.Msg("artifacts.resources.onnx_note"))}


def remove(m: dict) -> None:
    import shutil
    d = path_of(m["artifact_id"])                              # delete only after checking the id format
    if d.is_dir():
        shutil.rmtree(d, ignore_errors=True)


def primary_path(m: dict) -> Path:
    prim = m.get("primary") or ""
    if prim != _safe_name(prim) or not any(f.get("name") == prim for f in m.get("files") or []):
        raise ArtifactError(i18n.source_text(i18n.Msg("artifacts.primary_path.mismatch", value=f"{prim!r}")))
    return path_of(m["artifact_id"]) / prim
