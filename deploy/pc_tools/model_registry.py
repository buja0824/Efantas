"""
Model card registry + three-tier license gate

Card = one sheet of model metadata that the LLM browses. The three sources (hf / zero_shot / local_training)
are stored with the same schema in `registry/cards/<card_id>.json`. `license` is required, and on registration
`license_tier` is classified automatically — production / test_only / blocked.

Deployment paths must pass gate(card, "deploy") (production only).
Local experiments (gate(card, "experiment")) allow up to test_only.

Usage:
  python model_registry.py list
  python model_registry.py seed            # registers only the default cards (catalog/cards) that are missing — called by the installer and at server start
  python model_registry.py search --task zero-shot-image-classification --query clip
  python model_registry.py register openai/clip-vit-base-patch16
  python model_registry.py gate hf:openai/clip-vit-base-patch16 --purpose deploy
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
import pathlib
from pathlib import Path

from tasks import i18n

try:                                       # file locks only on POSIX — otherwise only the in-process lock is used
    import fcntl
except ImportError:                        # pragma: no cover - Windows
    fcntl = None

HERE = Path(__file__).resolve().parent
REG_DIR = HERE / "registry"
CARDS_DIR = REG_DIR / "cards"
CATALOG_DIR = HERE / "catalog" / "cards"          # default cards shipped with the repository (public models) — seed_defaults registers only those missing from the registry
MANIFEST_DIR = REG_DIR / "deployments"
DEFAULT_DEVICE = os.environ.get("EFANTAS_DEVICE") or "jetson-orin-nano"   # the device used when called without an argument (PC local runtime: pc-local)

# ── license tier table (by lowercase SPDX identifier) ──────────────────────────
PRODUCTION = {"mit", "apache-2.0", "bsd", "bsd-2-clause", "bsd-3-clause", "bsd-3-clause-clear",
              "isc", "unlicense", "cc0-1.0", "zlib", "bsl-1.0", "openrail", "efantas-proprietary",
              "ngc-conditional"}   # NGC: assigned only to those approved after checking the redistribution terms
TEST_ONLY = {"agpl-3.0", "gpl-3.0", "gpl-2.0", "gpl", "lgpl-3.0", "lgpl-2.1", "lgpl", "lgpl-lr",
             "mpl-2.0", "epl-2.0", "cc-by-sa-4.0", "cc-by-sa-3.0", "osl-3.0"}
BLOCKED_PATTERNS = ("nc", "non-commercial", "noncommercial", "other", "unknown", "proprietary",
                    "gemma", "llama", "creativeml", "bigscience", "deepfloyd")

# models whose upstream source is clear even without a license tag on the HF card — the evidence URL is recorded on the card (auditable)
_OPENAI_CLIP = ("mit", "https://github.com/openai/CLIP/blob/main/LICENSE")
LICENSE_OVERRIDES = {
    "openai/clip-vit-base-patch32": _OPENAI_CLIP, "openai/clip-vit-base-patch16": _OPENAI_CLIP,
    "openai/clip-vit-large-patch14": _OPENAI_CLIP, "openai/clip-vit-large-patch14-336": _OPENAI_CLIP,
}

TIER_LABEL = {"production": i18n.source_text(i18n.Msg("model_registry.top.tier_production")), "test_only": i18n.source_text(i18n.Msg("model_registry.top.tier_test_only")),
              "blocked": i18n.source_text(i18n.Msg("model_registry.top.tier_blocked"))}   # display labels (rendered once at import, in the source language)

# transformers `architectures` → export adapter family (support is decided by EXPORT_ADAPTERS)
FAMILY_BY_ARCH = {"CLIPModel": "clip", "CLIPVisionModel": "clip", "SiglipModel": "siglip",
                  "Siglip2Model": "siglip", "RTDetrForObjectDetection": "rtdetr",
                  "RTDetrV2ForObjectDetection": "rtdetr", "RtDetrV2ForObjectDetection": "rtdetr", "DFineForObjectDetection": "dfine",
                  "YolosForObjectDetection": "yolos", "OwlViTForObjectDetection": "owlvit",
                  "Owlv2ForObjectDetection": "owlvit", "DetrForObjectDetection": "detr"}
EXPORT_ADAPTERS = {"clip", "rtdetr", "owlvit"}   # families with automatic export implemented: CLIP family (export_clip), HF RT-DETR v1 (export_detector), OWL-ViT/OWLv2 (export_owl)
# known problems per architecture — recorded on the card and excluded from export (measured evidence required)
KNOWN_ISSUES = {
    "RtDetrV2ForObjectDetection": i18n.source_text(i18n.Msg("model_registry.top.known_issue_rtdetr_v2")),   # stored on cards — the source text
}
_KNOWN_ISSUES_CF = {k.casefold(): v for k, v in KNOWN_ISSUES.items()}


def known_issue_for(architectures) -> str | None:
    """Architecture list → known-defect text. **Case-insensitive** — the table key is 'RtDetrV2…' but HF's actual class name is
    'RTDetrV2…', so this table had never matched a v2 model (the defective model was still marked exportable · selectable)."""
    for a in architectures or []:
        v = _KNOWN_ISSUES_CF.get(str(a).casefold())
        if v:
            return v
    return None


TASK_BY_FAMILY = {"gguf": "text-generation",
                  "clip": "image-embedding", "siglip": "image-embedding", "open_clip": "image-embedding", "rtdetr": "object-detection",
                  "dfine": "object-detection", "yolos": "object-detection", "owlvit": "open-vocab-detection",
                  "detr": "object-detection"}


def runtime_adapters() -> dict:
    """The runtime adapter table has a single source of truth: `jetson_active/model_adapters.py` — no copy is kept here.
    Where the runner module cannot be loaded (deployments with separated paths), an empty dict is returned and the card records 'cannot verify'."""
    try:
        sys.path.insert(0, str(HERE.parent / "jetson_active"))
        import model_adapters
        return model_adapters.ADAPTERS
    except Exception:                                       # noqa: BLE001
        return {}


def adapter_for_family(family: str | None) -> str | None:
    """Name of the adapter that runs this family. None if there is none — so the card explicitly carries 'no runtime adapter'."""
    return family if family and family in runtime_adapters() else None


def classify_license(lic: str | None) -> str:
    """License string → tier. Unknown/non-commercial/other is blocked (conservative)."""
    if not lic:
        return "blocked"
    s = str(lic).strip().lower()
    if s in PRODUCTION:
        return "production"
    if s in TEST_ONLY or s.startswith(("gpl", "agpl", "lgpl")):
        return "test_only"
    if s.startswith(("cc-by-4.0", "cc-by-3.0", "cc-by-2")) and "-nc" not in s and "-sa" not in s and "-nd" not in s:
        return "production"
    return "blocked"


def card_id_for(source: str, name: str) -> str:
    return f"{source}:{name}"


def _slug(card_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "__", card_id)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


# ── card creation ─────────────────────────────────────────────────────────────
def new_card(*, source: str, name: str, license: str | None, family: str | None, task: str | None,
             hf_id: str | None = None, classes: list[str] | None = None, io_contract: dict | None = None,
             provenance: dict | None = None, metrics: dict | None = None, note: str = "",
             parent_card: str | None = None, targets: dict | None = None,
             known_limits: list | None = None, adapter: str | None = None) -> dict:
    """Common schema. license is required — None registers it as blocked (marked as not importable)."""
    tier = classify_license(license)
    if parent_card:   # trained weights inherit the parent's (base model's) tier — training from test_only gives test_only
        parent = load(parent_card)
        if parent and _tier_rank(parent["license_tier"]) < _tier_rank(tier):
            tier = parent["license_tier"]
    return {
        "card_id": card_id_for(source, name), "source": source, "name": name, "hf_id": hf_id,
        "family": family, "task": task or TASK_BY_FAMILY.get(family or "", None),
        "license": license, "license_tier": tier,
        "export_supported": family in EXPORT_ADAPTERS and known_issue_for((provenance or {}).get("architectures")) is None,
        "known_issue": known_issue_for((provenance or {}).get("architectures")),
        "classes": classes, "io_contract": io_contract or {}, "engines": {}, "verified": {},
        # ── platform contract — what a card must carry so models · domains can be swapped ──
        "adapter": adapter or adapter_for_family(family),     # runtime adapter. None = no adapter can run this family yet
        "targets": targets,                                   # target type → detection classes (meaningful only for detector families)
        "known_limits": list(known_limits or []) +            # known limits — the capability check puts them into its report as is
                        ([known_issue_for((provenance or {}).get("architectures"))] if known_issue_for((provenance or {}).get("architectures")) else []),
        "metrics": metrics or {}, "provenance": provenance or {}, "parent_card": parent_card,
        "note": note, "registered_at": now_iso(),
    }


def _tier_rank(t: str) -> int:
    return {"blocked": 0, "test_only": 1, "production": 2}[t]


def hf_card(hf_id: str) -> dict:
    """HF model ID → card (license · architecture · parameter count · download count filled in automatically)"""
    from huggingface_hub import HfApi
    info = HfApi().model_info(hf_id, files_metadata=True)
    lic = None
    cd = getattr(info, "card_data", None)
    if cd is not None:
        lic = getattr(cd, "license", None) or (cd.get("license") if hasattr(cd, "get") else None)
    if not lic:
        for t in info.tags or []:
            if t.startswith("license:"):
                lic = t.split(":", 1)[1]
                break
    if isinstance(lic, list):
        lic = lic[0] if lic else None
    prov = {"library": info.library_name, "fetched_at": now_iso(),
            "last_modified": str(info.last_modified)[:10] if info.last_modified else None}
    if not lic and hf_id in LICENSE_OVERRIDES:
        lic, prov["license_source"] = LICENSE_OVERRIDES[hf_id]
    cfg = info.config or {}
    if not cfg.get("architectures"):
        cfg = _hf_config_json(hf_id)          # not in the API summary: check config.json directly (cached)
    archs = cfg.get("architectures") or []
    prov["architectures"] = archs
    family = next((FAMILY_BY_ARCH[a] for a in archs if a in FAMILY_BY_ARCH), None)
    io = {}
    ggufs = [x for x in (info.siblings or []) if str(x.rfilename).lower().endswith(".gguf")]
    if family is None and ggufs:
        # edge sLLM card (swappable edge_llm layer): no export; the GGUF file is placed on the device as is and llama-server reads it.
        # with several files (one per quantization) the default is Q4_K_M, else the smallest — can be changed with file at deployment
        family = "gguf"
        files = sorted(((x.rfilename, int(getattr(x, "size", 0) or 0)) for x in ggufs), key=lambda t: t[1])
        # for split GGUF (…-00001-of-00002.gguf) the first part is the main file and the other parts must sit next to it — only the first part is a candidate
        split = {f: re.match(r"(.*)-(\d{5})-of-(\d{5})\.gguf$", f) for f, _ in files}
        cands = [(f, sz) for f, sz in files if not split[f] or split[f].group(2) == "00001"]
        pick = next((f for f, _ in cands if "q4_k_m" in f.lower()), cands[0][0] if cands else files[0][0])
        parts = {}
        for f, sz in files:
            m_ = split[f]
            if m_:
                parts.setdefault(f"{m_.group(1)}-00001-of-{m_.group(3)}.gguf", []).append(f)
        sizes = dict(files)
        io = {"format": "gguf", "file": pick,
              "files": [{"name": f, "size_mb": (round(sum(sizes[q] for q in parts[f]) / 1e6) if f in parts else (round(sz / 1e6) if sz else None)),
                         **({"parts": sorted(parts[f])} if f in parts else {})} for f, sz in files
                        if not split[f] or split[f].group(2) == "00001"],
              "runtime": "llama-server", "api": "openai-chat-completions", "port": 8080}
    if family is None and any(x.rfilename == "open_clip_config.json" for x in info.siblings or []):
        family = "open_clip"          # open_clip-only weights — cannot be loaded with transformers, no adapter implemented
        oc = _hf_json(hf_id, "open_clip_config.json").get("model_cfg", {})
        vc = oc.get("vision_cfg", {})
        io = {"image_size": vc.get("image_size"), "patch_size": vc.get("patch_size"), "preprocess": "clip",
              "embed_dim": oc.get("embed_dim")}
    params = None
    if getattr(info, "safetensors", None) and getattr(info.safetensors, "total", None):
        params = round(info.safetensors.total / 1e6, 1)
    size_mb = _weights_size_mb(info)
    if params is None and size_mb:      # repositories without safetensors metadata (openai etc.): estimated from the fp32 .bin size
        params = round(size_mb / 4, 1)
        prov["params_estimated"] = True
    classes = None
    if family in ("rtdetr", "dfine", "detr", "yolos"):
        full = cfg if cfg.get("id2label") else _hf_config_json(hf_id)
        id2label = full.get("id2label") or {}
        classes = [id2label[k] for k in sorted(id2label, key=lambda x: int(x))] if id2label else None
        pp = _hf_json(hf_id, "preprocessor_config.json")
        size = pp.get("size") or {}
        img_size = size if isinstance(size, (int, float)) else (size.get("height") or size.get("shortest_edge"))   # old detr/yolos configs have an integer size
        io = {"image_size": img_size, "preprocess": "rtdetr_hf",
              "normalize": bool(pp.get("do_normalize")), "num_queries": full.get("num_queries"),
              "output": i18n.source_text(i18n.Msg("model_registry.hf_card.detr_output"))}
    if family in ("clip", "siglip"):
        vc = cfg.get("vision_config") or _hf_config_json(hf_id).get("vision_config") or {}
        if vc.get("image_size"):
            io = {"image_size": vc["image_size"], "patch_size": vc.get("patch_size"), "preprocess": family,
                  "embed_dim": cfg.get("projection_dim")}
    if family == "owlvit":                                  # open-vocabulary detector: runner preprocessing owlvit (square padding · CLIP normalization)
        io = dict(io or {}); io.setdefault("preprocess", "owlvit")
        vc = (cfg.get("vision_config") or {}) if isinstance(cfg, dict) else {}
        io.setdefault("image_size", vc.get("image_size"))
        io.setdefault("embed_dim", cfg.get("projection_dim") if isinstance(cfg, dict) else None)

    return new_card(source="hf", name=hf_id, hf_id=hf_id, license=lic, family=family, io_contract=io, classes=classes,
                    task=("text-generation" if family == "gguf" else (info.pipeline_tag or TASK_BY_FAMILY.get(family or "", None))),
                    metrics={"params_m": params, "weights_mb": size_mb, "downloads": info.downloads,
                             "likes": info.likes}, provenance=prov)


def _hf_json(hf_id: str, fname: str) -> dict:
    from huggingface_hub import hf_hub_download
    try:
        return json.loads(Path(hf_hub_download(hf_id, fname)).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _hf_config_json(hf_id: str) -> dict:
    return _hf_json(hf_id, "config.json")


def _weights_size_mb(info) -> float | None:
    """Total of the larger of safetensors / bin (avoids double counting when the same weights exist in both formats)"""
    by_fmt = {}
    for sib in info.siblings or []:
        n = sib.rfilename
        if n.endswith((".safetensors", ".bin")) and sib.size:
            by_fmt[n.rsplit(".", 1)[1]] = by_fmt.get(n.rsplit(".", 1)[1], 0) + sib.size
    return round(max(by_fmt.values()) / 1e6, 1) if by_fmt else None


# ── save/load ─────────────────────────────────────────────────────────────────
def save(card: dict) -> Path:
    """Writes the whole card. Writes to a temporary file and swaps it in so that **nobody ever reads a half-written card**.
    Paths where read-modify-save are split must use `card_lock`/`update_card`/`save_merged`."""
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    p = CARDS_DIR / f"{_slug(card['card_id'])}.json"
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def load(card_id: str) -> dict | None:
    p = CARDS_DIR / f"{_slug(card_id)}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def list_cards() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(CARDS_DIR.glob("*.json"))]


def default_cards() -> list[dict]:
    """Default cards shipped with the repository (catalog/cards) — only facts about public models (no device records · measurements)."""
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(CATALOG_DIR.glob("*.json"))]


SENTENCE_FIELDS = ("io_contract", "known_issue")              # card fields the registry writes from the server's sentences (hf_card · KNOWN_ISSUE)


def same_sentence(value, from_lang: str, to_lang: str, prefix: str = "model_registry."):
    """A text that is exactly one of the server's sentences without values, in from_lang → that sentence in to_lang (through dicts · lists); anything
    else is kept. The shipped default cards (catalog/cards) hold the source (English) text; a server registers them in its own language, so its cards
    read in that language. checks/make_catalog.py goes the other way when it builds the shipped cards. Only the
    sentences this module writes on cards (prefix) are looked up — a card text such as 'truck' is not a sentence of the card."""
    if isinstance(value, dict):
        return {k: same_sentence(v, from_lang, to_lang, prefix) for k, v in value.items()}
    if isinstance(value, list):
        return [same_sentence(v, from_lang, to_lang, prefix) for v in value]
    if not isinstance(value, str) or not value or from_lang == to_lang:
        return value
    hits = [k for k, t in i18n.catalog(from_lang)["messages"].items() if k.startswith(prefix) and t == value and not i18n._PLACE.search(t)]
    if len(hits) != 1:
        return value
    out = i18n.catalog(to_lang)["messages"].get(hits[0])
    return out if isinstance(out, str) and out else value


def seed_defaults() -> list[str]:
    """Registers **only the default cards not yet present** in the registry (existing cards are not touched — this device's engine · verification records live there).
    Keeps the model library of a freshly installed PC from being empty. Registration writes cards only: weights are downloaded at deployment. Returns the newly registered card_ids."""
    added = []
    for c in default_cards():
        with card_lock(c["card_id"]):
            if load(c["card_id"]) is None:
                save({**c, **{k: same_sentence(c[k], i18n.SOURCE, i18n.DEFAULT) for k in SENTENCE_FIELDS if k in c}, "registered_at": now_iso()})
                added.append(c["card_id"])
    return added


# ── gate ──────────────────────────────────────────────────────────────────────
class GateError(Exception):
    pass


def gate(card: dict, purpose: str = "deploy") -> str:
    """purpose=deploy: production only / experiment: up to test_only. A violation raises GateError (with the reason)."""
    tier = card.get("license_tier") or classify_license(card.get("license"))
    lic = card.get("license") or i18n.source_text(i18n.Msg("plan.scope.license_unknown"))
    if tier == "blocked":
        raise GateError(i18n.source_text(i18n.Msg("model_registry.gate.blocked", tier=str(TIER_LABEL[tier]), card_id=str(card['card_id']), license=str(lic))))
    if purpose == "deploy" and tier != "production":
        raise GateError(i18n.source_text(i18n.Msg("model_registry.gate.copyleft", tier=str(TIER_LABEL[tier]), card_id=str(card['card_id']), license=str(lic))))
    return tier


# ── HF search ─────────────────────────────────────────────────────────────────
def search_hf(task: str, query: str | None = None, limit: int = 30, min_tier: str = "production",
              families: set[str] | None = None) -> list[dict]:
    """HF hub search → tier filter → card list (for the LLM to choose from). Each entry is marked with its tier."""
    from huggingface_hub import HfApi
    api = HfApi()
    out, dropped = [], {"blocked": 0, "test_only": 0, "family": 0}
    for m in api.list_models(pipeline_tag=task, search=query, sort="downloads", limit=limit):
        try:
            card = hf_card(m.id)
        except Exception as e:  # repositories without a card, etc.
            print(i18n.t("model_registry.search_hf.metadata_failed", model=str(m.id), error=str(e)), file=sys.stderr)
            continue
        if families and card["family"] not in families:
            dropped["family"] += 1
            continue
        if _tier_rank(card["license_tier"]) < _tier_rank(min_tier):
            dropped[card["license_tier"]] += 1
            continue
        out.append(card)
    print(i18n.t("model_registry.search_hf.summary", task=str(task), query=f"{query!r}", found=str(len(out)), blocked=str(dropped['blocked']),
                 test_only=str(dropped['test_only']), family=str(dropped['family'])), file=sys.stderr)
    return out


# ── deployment manifest (active layers per device) ────────────────────────────
def manifest_path(device: str | None) -> Path:
    return MANIFEST_DIR / f"{device or DEFAULT_DEVICE}.json"


def load_manifest(device: str | None) -> dict:
    device = device or DEFAULT_DEVICE
    p = manifest_path(device)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"device": device, "layers": {}}


def save_manifest(m: dict) -> Path:
    """Writes a temporary file completely, then swaps it in — readers during a save (reads outside the lock such as GET /api/device) never see a half-written file
    (reading a half-written file during a save gave JSONDecodeError). Serializing read-modify-save is handled separately by manifest_lock."""
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    m["updated_at"] = now_iso()
    p = manifest_path(m["device"])
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)                                            # rename within the same directory — atomic on POSIX
    return p


# ── serialization boundary for configuration changes ──────────────────────────
# Every path that modifies the manifest must do **read → check → save** inside this one lock.
# If read and save are split, changes made by others in between go unnoticed, and the save overwrites a configuration other than the one that was checked.
_SCOPED_LOCKS: dict[str, threading.Lock] = {}
_SCOPED_LOCKS_GUARD = threading.Lock()


@contextlib.contextmanager
def _scoped_lock(kind: str, key: str, what: str, timeout: float = 30.0):
    """Serializes the read-check-save of one `kind:key`.

    Threads in the same process are blocked with `threading.Lock`, other processes (CLI tools) with `flock`.
    Where `fcntl` is missing (Windows) only the in-process lock applies, and that limit is not hidden —
    in that case running the CLI and the server at the same time is not serialized."""
    with _SCOPED_LOCKS_GUARD:
        lk = _SCOPED_LOCKS.setdefault(f"{kind}:{key}", threading.Lock())
    if not lk.acquire(timeout=timeout):
        raise TimeoutError(i18n.source_text(i18n.Msg("model_registry._scoped_lock.timeout", what=str(what), timeout=str(timeout), key=str(key))))
    fh = None
    try:
        if fcntl is not None:
            # lock files go in the temp directory, not the repository — they are neither deployment artifacts nor things to commit
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", key)
            # the user id goes into the name — deployment failed because a lock file created by another account on the same PC could not be opened
            fh = open(pathlib.Path(tempfile.gettempdir()) / f"efantas_{os.getuid()}_{kind}_{safe}.lock", "w", encoding="utf-8")
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(i18n.source_text(i18n.Msg("model_registry._scoped_lock.file_timeout", what=str(what), timeout=str(timeout), key=str(key))))
                    time.sleep(0.05)
        yield
    finally:
        if fh is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()
        lk.release()


@contextlib.contextmanager
def manifest_lock(device: str, timeout: float = 30.0):
    """Serializes the read-check-save of one device manifest. Implemented by `_scoped_lock`."""
    with _scoped_lock("manifest", device, i18n.source_text(i18n.Msg("model_registry.manifest_lock.what")), timeout):
        yield


# ── serialization boundary for card changes ──────────────────
# Every path that **reads and rewrites** a card, such as promotion · demotion · recording deployment results, re-reads, compares and saves inside this lock.
# Saving inside the lock a card that was read outside it overwrites the changes made in between (other candidates · other stages).
@contextlib.contextmanager
def card_lock(card_id: str, timeout: float = 30.0):
    """Serializes the read-compare-save of one card. threading.Lock within the process, flock across processes (same limits as manifest_lock)."""
    with _scoped_lock("card", card_id, i18n.source_text(i18n.Msg("model_registry.card_lock.what")), timeout):
        yield


def update_card(card_id: str, fn, timeout: float = 30.0) -> dict:
    """Inside the lock, reads the **currently stored** card, modifies it with `fn(card)` and saves it. KeyError if the card does not exist.
    `fn` modifies the card in place or returns a new dict."""
    with card_lock(card_id, timeout):
        card = load(card_id)
        if not card:
            raise KeyError(i18n.source_text(i18n.Msg("model_registry.update_card.no_card", card_id=str(card_id))))
        out = fn(card)
        card = out if isinstance(out, dict) else card
        save(card)
        return card


def save_merged(card: dict, keep: tuple = ("promotion",), timeout: float = 30.0) -> Path:
    """Saves the whole card, but **keeps** the `keep` fields of the already stored card (by default the promotion record).
    This keeps deployment · re-registration paths from unknowingly erasing the promotion record — the only path that changes the promotion record is promote.py."""
    with card_lock(card["card_id"], timeout):
        old = load(card["card_id"])
        if old:
            for k in keep:
                if k in old:
                    card[k] = old[k]
        return save(card)


def config_revision(man: dict | None = None, device: str | None = None) -> str | None:
    """Revision of the chain configuration — a hash of the manifest **content**. Same content means the same configuration even if file times differ.

    The computation lives in one place because the checking side and the saving side must get **the same value in the same way**.
    A value the caller read in advance cannot catch changes made after the read and before the save."""
    try:
        m = man if man is not None else load_manifest(device or "")
        return hashlib.sha256(json.dumps({"layers": m.get("layers"), "chain": manifest_chain(m)},
                                         sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    except Exception:                                          # noqa: BLE001
        return None


# ── layer chain (layered CV model) ─────────────────────────────────────────
# layers is a name → layer dict. The execution order is the chain list. type: detect | attribute, when: always | matched | not_matched.
def layer_type(name: str, layer: dict) -> str:
    """Layer → role (detect|attribute). The single source of truth is `jetson_active/model_adapters.layer_role`;
    only where that module cannot be loaded does it fall back to the same rule (detector2 is a detector too)."""
    try:
        sys.path.insert(0, str(HERE.parent / "jetson_active"))
        import model_adapters
        return model_adapters.layer_role(name, layer)
    except Exception:                                       # noqa: BLE001
        return layer.get("type") or ("detect" if str(name).startswith("detector") or name == "person_detector" else "attribute")


def manifest_chain(m: dict) -> list[str]:
    """Execution order. Without chain, builds it from the existing keys in the default order (detector → matcher → verifier)."""
    layers = {k: v for k, v in m.get("layers", {}).items()
              if not (k == "person_detector" and "detector" in m.get("layers", {}))    # the old alias is ignored when detector exists
              and (v or {}).get("type") != "llm"}                                      # edge_llm (sLLM) is not part of the CV execution order
    if m.get("chain"):
        chain = [n for n in m["chain"] if n in layers]
        for n in layers:                      # new layers missing from chain are appended at the end (detectors at the front)
            if n not in chain:
                chain.insert(0, n) if layer_type(n, layers[n]) == "detect" else chain.append(n)
        return chain
    chain = ["detector"] if "detector" in layers else (["person_detector"] if "person_detector" in layers else [])
    chain += [n for n in ("attribute_matcher", "verifier") if n in layers]
    chain += [n for n in layers if n not in chain and n != "person_detector"]
    return chain


def layer_enabled(layer: dict) -> bool:
    """Layer ON/OFF (default ON). OFF stays in the chain but the runner skips it — unlike deletion, the engine · settings are kept."""
    return bool(layer.get("enabled", True))


def base_layer(m: dict) -> str | None:
    """Base CV model = the always-on detector. Without an explicit base: true, the first detect layer of the chain."""
    L = m.get("layers", {})
    for n in manifest_chain(m):
        if L[n].get("base"):
            return n
    return next((n for n in manifest_chain(m) if layer_type(n, L[n]) == "detect"), None)


def llm_layer(m: dict) -> dict | None:
    """The manifest's edge sLLM layer (type=llm) — None if absent. Handled separately from the CV chain."""
    for n, L in (m.get("layers") or {}).items():
        if (L or {}).get("type") == "llm":
            return {"name": n, **L}
    return None


def attribute_layers(device: str | None = None, include_disabled: bool = False) -> list[tuple[str, str]]:
    """Attribute (zero-shot) layers in chain order [(name, HF ID)] — query embeddings are built for every enabled model"""
    m = load_manifest(device); L = m.get("layers", {})
    return [(n, L[n]["hf_id"]) for n in manifest_chain(m)
            if layer_type(n, L[n]) == "attribute" and L[n].get("hf_id") and (include_disabled or layer_enabled(L[n]))]


def detect_layers(device: str | None = None) -> list:
    """All deployed detector layers [(name, layer)] — there may be more than one detector."""
    m = load_manifest(device)
    try:
        sys.path.insert(0, str(HERE.parent / "jetson_active"))
        import model_adapters
        return model_adapters.detect_layers(m)
    except Exception:                                       # noqa: BLE001
        L = m.get("layers") or {}
        return [(n, v) for n, v in L.items() if layer_type(n, v) == "detect" and v.get("engine") and v.get("enabled", True)]


def open_vocab_detector(device: str | None = None) -> str | None:
    """If a deployed detector is open-vocabulary (OWLv2 etc.), its HF ID — make_query must embed the pack sentences with the same text tower.
    With several detectors, the **first open-vocabulary detector** is used: the query npz has only one array of detection sentences, so two different OWL models cannot be carried yet."""
    for _n, L in detect_layers(device):
        if L.get("open_vocab") and L.get("hf_id"):
            return L["hf_id"]
    return None


def active_matcher_model(device: str | None = None) -> str | None:
    """HF model ID the query compiler must use for text embeddings (must be the same as the edge image encoder)"""
    layer = load_manifest(device)["layers"].get("attribute_matcher")
    return layer.get("hf_id") if layer else None


def active_matcher_engine(device: str | None = None, default: str = "clip_b32_img_fp16.engine") -> str:
    layer = load_manifest(device)["layers"].get("attribute_matcher")
    return (layer or {}).get("engine") or default


def summarize(card: dict) -> str:
    m = card.get("metrics", {})
    io = card.get("io_contract", {})
    return (f"{card['card_id']:<48} {TIER_LABEL[card['license_tier']]:<7} {card.get('license') or '-':<12} "
            f"{card.get('family') or '-':<7} {str(m.get('params_m') or '-'):>7}M {str(m.get('weights_mb') or '-'):>6}MB "
            f"{str(io.get('image_size') or '-'):>4}px  ↓{m.get('downloads') or '-'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("seed")
    s = sub.add_parser("search"); s.add_argument("--task", default="zero-shot-image-classification")
    s.add_argument("--query", default=None); s.add_argument("--limit", type=int, default=30)
    s.add_argument("--min-tier", default="blocked", choices=["blocked", "test_only", "production"])
    s.add_argument("--family", default=None)
    r = sub.add_parser("register"); r.add_argument("hf_id")
    g = sub.add_parser("gate"); g.add_argument("card_id"); g.add_argument("--purpose", default="deploy")
    a = ap.parse_args()
    if a.cmd == "list":
        for c in list_cards():
            print(summarize(c))
    elif a.cmd == "seed":
        got = seed_defaults()
        print(i18n.t("model_registry.top.seeded", total=str(len(default_cards())), new=str(len(got))) + (": " + ", ".join(got) if got else i18n.t("model_registry.top.seed_all_present")))
    elif a.cmd == "search":
        fam = {a.family} if a.family else None
        for c in search_hf(a.task, a.query, a.limit, a.min_tier, fam):
            print(summarize(c))
    elif a.cmd == "register":
        c = hf_card(a.hf_id)
        from model_test import check_card, fmt          # Test Module: automatic compatibility check on registration → recorded in the card's compat
        c["compat"] = check_card(c); p = save(c)
        print(summarize(c)); print(fmt(c["card_id"], c["compat"])); print(f"→ {p}")
    elif a.cmd == "gate":
        c = load(a.card_id) or (hf_card(a.card_id.split(":", 1)[1]) if a.card_id.startswith("hf:") else None)
        if not c:
            sys.exit(i18n.t("server.api_promote.no_card", card_id=str(a.card_id)))
        try:
            print(f"✓ Passed ({gate(c, a.purpose)}) — {c['card_id']}")
        except GateError as e:
            sys.exit(f"✗ {e}")
