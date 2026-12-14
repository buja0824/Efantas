"""Devices · detectors · model cards of this PC (local runtime) — the plan's model references · readiness · license evidence come from here.

deploy_manifest.json in the runtime folder (default ~/.efantas/runtime, environment variable EFANTAS_RUNTIME_DIR) tells which layers are deployed.
Detector = layers.detector (engine file · classes · input size · normalization). Without an engine, the plan becomes needs_setup.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import contract, i18n

CARDS_DIR = Path(__file__).resolve().parents[1] / "registry" / "cards"
_SHA_CACHE: dict = {}
_lock = threading.Lock()
_GPU: list = []

# the card's license tag → (commercial-use display value, obligations as sentence IDs — license.obligation.<ID> in the language files) (evidence is the card's original URL.
# Not legal advice — contracts/v0/README §6). obligations() gives the texts (the server's language) or the sentences.
LICENSE_TABLE = {
    "apache-2.0": ("allowed", ["apache_2_0"]),
    "mit": ("allowed", ["mit"]),
    "bsd-3-clause": ("allowed", ["bsd"]),
    "bsd-2-clause": ("allowed", ["bsd"]),
    "lgpl-3.0": ("conditional", ["lgpl_3_0"]),
    "gpl-3.0": ("conditional", ["gpl_3_0"]),
    "gpl-2.0": ("conditional", ["gpl_2_0"]),
    "lgpl-2.1": ("conditional", ["lgpl_2_1"]),
    "agpl-3.0": ("conditional", ["agpl_3_0"]),
    "cc-by-nc-4.0": ("noncommercial", ["cc_by_nc_4_0"]),
    "cc-by-nc-sa-4.0": ("noncommercial", ["cc_by_nc_sa_4_0"]),
}


def secret(*names: str) -> str | None:
    """One external service key: process environment variables → settings files (the user's llm.env · the project .env, in the same order the runner config reads them).
    The files are re-read on every call — keys added after the server started are read too. The value is never put into responses · logs · error messages.
    With EFANTAS_NO_ENV_FILES=1, only environment variables are checked (tests)."""
    for n in names:
        if os.environ.get(n):
            return os.environ[n]
    if os.environ.get("EFANTAS_NO_ENV_FILES") == "1":
        return None
    try:
        import sys
        ja = str(Path(__file__).resolve().parent.parent.parent / "jetson_active")
        if ja not in sys.path:
            sys.path.insert(0, ja)
        import config as _cfg
        env = _cfg._load_env()
    except Exception:                                                # noqa: BLE001 — environments without the settings module (parts of the public copy)
        return None
    return next((env[n] for n in names if env.get(n)), None)


LICENSE_TABLE.update({   # CC licenses common for datasets · images (used to label source candidates · collected photos)
    "cc0-1.0": ("allowed", []),
    "cc-by-4.0": ("allowed", ["cc_by_4_0"]),
    "cc-by-sa-4.0": ("conditional", ["cc_by_sa_4_0"]),
})


def obligations(tag, msgs: bool = False) -> list:
    """Obligations of a tag (table above), a new list — with msgs, sentences (Msg) (when putting them in a plan, which keeps the IDs and values so responses come out in
    the requested language); otherwise their text in the server's language (Korean in this release)"""
    found = [i18n.Msg(f"license.obligation.{x}") for x in LICENSE_TABLE.get(tag, ("unknown", []))[1]]
    return found if msgs else [i18n.source_text(m) for m in found]


def _text(m, msgs: bool):
    """Sentence of a license entry — with msgs, the sentence (Msg) as-is (the plan records the original text and the ID separately); otherwise the original text (as now)"""
    return m if msgs else i18n.source_text(m)


def runtime_dir() -> Path:
    return Path(os.environ.get("EFANTAS_RUNTIME_DIR") or Path.home() / ".efantas" / "runtime")


def manifest() -> dict | None:
    p = runtime_dir() / "deploy_manifest.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def gpu_name() -> str | None:
    if not _GPU:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=5).stdout
            _GPU.append(out.strip().splitlines()[0] if out.strip() else None)
        except (OSError, subprocess.SubprocessError):
            _GPU.append(None)
    return _GPU[0]


def local_device() -> dict:
    m = manifest()
    return {"device_id": (m or {}).get("device") or "pc-local", "execution": "local", "runtime_dir_exists": runtime_dir().is_dir(),
            "manifest": m is not None, "gpu": gpu_name()}


def file_sha256(path: Path) -> str:
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    with _lock:
        if key in _SHA_CACHE:
            return _SHA_CACHE[key]
    v = contract.sha256_file(path)
    with _lock:
        _SHA_CACHE[key] = v
    return v


def card(card_id: str) -> dict | None:
    name = card_id.replace(":", "__", 1).replace("/", "__") + ".json"
    try:
        return json.loads((CARDS_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rfc3339(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt.isoformat(timespec="seconds")


def rfc3339_ts(ts: float | None) -> str | None:
    """time.time() value → RFC 3339 (UTC). None if absent"""
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if ts else None


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def detector() -> dict | None:
    """The deployed detector layer. Returns the information even without an engine (engine_exists=False → needs_setup)"""
    m = manifest()
    lay = ((m or {}).get("layers") or {}).get("detector")
    if not lay or not lay.get("engine"):
        return None
    eng = runtime_dir() / lay["engine"]
    c = card(lay.get("card_id") or "") or {}
    prov = c.get("provenance") or {}
    revision = prov.get("revision") or (f"hf-last-modified:{prov['last_modified']}" if prov.get("last_modified") else "unknown")
    runtime = "tensorrt-fp16" + ("-u8" if "_u8_" in lay["engine"] else "")
    return {"card_id": lay.get("card_id"), "hf_id": lay.get("hf_id"), "engine": lay["engine"], "engine_path": str(eng),
            "engine_exists": eng.is_file(), "classes": list(lay.get("classes") or []), "targets": dict(lay.get("targets") or {}),
            "input_hw": list(lay.get("input_hw") or [640, 640]), "normalize": bool(lay.get("normalize", False)),
            "revision": revision, "runtime": runtime, "license_tag": (c.get("license") or "unknown").lower(), "card": bool(c),
            "checked_at": rfc3339((c.get("compat") or {}).get("date") or c.get("registered_at"))}


def model_ref(det: dict) -> dict:
    ref = {"card_id": det["card_id"], "revision": det["revision"], "runtime": det["runtime"]}
    if det["engine_exists"]:
        ref["artifact_sha256"] = file_sha256(Path(det["engine_path"]))
    return ref


def license_entry(det: dict, msgs: bool = False) -> dict:
    """msgs: obligations · basis explanations as sentences (Msg) (when putting them in a plan) — otherwise the original text, as now"""
    tag = det["license_tag"]
    use = LICENSE_TABLE.get(tag, ("unknown", []))[0]
    entry = {"card_id": det["card_id"], "license": tag or "unknown", "commercial_use": use, "obligations": obligations(tag, msgs), "evidence": []}
    if det.get("hf_id") and det["card"]:
        entry["evidence"].append({"url": f"https://huggingface.co/{det['hf_id']}",
                                  "description": _text(i18n.Msg("license.evidence.hf_card_tag_registered", tag=str(tag)), msgs),
                                  "source_revision": det["revision"]})
    if use != "unknown" and not entry["evidence"]:
        entry["commercial_use"] = "unknown"                    # no judgment without evidence
    if det.get("checked_at"):
        entry["checked_at"] = det["checked_at"]
    return entry


# ── license plate detector · OCR ── planning · running do not download: ready only if in the cache · files
PLATE_DETECTOR = "hf:Garon16/rtdetr_r50vd_russia_plate_detector"
OCR_DIR_ENV = "EFANTAS_OCR_MODELS"
OCR_MODELS = {   # name → (file, SHA-256 published by RapidOCR 3.9.2, original model card)
    "multi": ("PP-OCRv6_rec_small.onnx", "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884", "PaddlePaddle/PP-OCRv6_small_rec"),
    "korean": ("korean_PP-OCRv5_rec_mobile.onnx", "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b", "PaddlePaddle/korean_PP-OCRv5_mobile_rec"),
}
OCR_SOURCE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.9.2/onnx/"
OCR_AUX = {   # text-line localization (det) · orientation classification (cls) — files bundled in the rapidocr 3.9.2 package. Used for reading text outside license plates (signs · screens · labels)
    "det": ("PP-OCRv6_det_small.onnx", "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f", "PaddlePaddle/PP-OCRv6_small_det"),
    "cls": ("ch_ppocr_mobile_v2.0_cls_mobile.onnx", "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c", None),
}


def plate_detector() -> dict:
    """License plate detector (HF transformers, GPU). Ready only if the weights are in the HF cache — nothing is downloaded during a run."""
    c = card(PLATE_DETECTOR) or {}
    hf_id = c.get("hf_id") or PLATE_DETECTOR.split(":", 1)[1]
    path = None
    try:
        from huggingface_hub import try_to_load_from_cache
        got = try_to_load_from_cache(hf_id, "model.safetensors")
        path = got if isinstance(got, str) else None
    except Exception:                                                    # noqa: BLE001
        path = None
    revision = Path(path).parent.name if path else ((c.get("provenance") or {}).get("revision") or "unknown")
    return {"card_id": PLATE_DETECTOR, "hf_id": hf_id, "weights_path": path, "weights_cached": bool(path), "revision": revision,
            "runtime": "transformers-torch", "license_tag": (c.get("license") or "unknown").lower(), "card": bool(c),
            "checked_at": rfc3339((c.get("compat") or {}).get("date") or c.get("registered_at"))}


def ocr_dir() -> Path:
    return Path(os.environ.get(OCR_DIR_ENV) or Path.home() / ".efantas" / "models" / "ocr")


def ocr_models() -> dict:
    """RapidOCR (recognition only) — 2 models + the package. Ready only if the file SHA-256 equals the published value."""
    import importlib.util
    out = {"package": importlib.util.find_spec("rapidocr") is not None, "dir": str(ocr_dir()), "models": {}}
    for name, (fname, sha, origin) in OCR_MODELS.items():
        f = ocr_dir() / fname
        ok = f.is_file() and file_sha256(f) == sha
        out["models"][name] = {"file": fname, "path": str(f), "present": f.is_file(), "sha256_ok": ok, "sha256": sha, "origin": origin}
    out["ready"] = out["package"] and all(m["sha256_ok"] for m in out["models"].values())
    return out


def ocr_aux() -> dict:
    """Location of the text localization · orientation models: the one in the OCR folder if present, otherwise the one in the rapidocr package. Used only if the SHA-256 equals the published value (nothing is downloaded during a run)."""
    import importlib.util
    spec = importlib.util.find_spec("rapidocr")
    pkg = Path(spec.origin).parent / "models" if spec and spec.origin else None
    out = {}
    for name, (fname, sha, origin) in OCR_AUX.items():
        p = next((c for c in ([ocr_dir() / fname] + ([pkg / fname] if pkg else [])) if c.is_file() and file_sha256(c) == sha), None)
        out[name] = {"file": fname, "path": str(p) if p else None, "sha256_ok": p is not None, "sha256": sha, "origin": origin}
    out["ready"] = out["det"]["sha256_ok"] and out["cls"]["sha256_ok"]
    return out


def text_model_ref() -> dict:
    return {"card_id": "rapidocr:PP-OCRv6_det_small+PP-OCRv6_rec_small+korean_PP-OCRv5_rec_mobile", "revision": "rapidocr-3.9.2", "runtime": "onnxruntime-cpu"}


def text_license(msgs: bool = False) -> dict:
    use = LICENSE_TABLE["apache-2.0"][0]
    return {"card_id": text_model_ref()["card_id"], "license": "apache-2.0", "commercial_use": use, "obligations": obligations("apache-2.0", msgs),
            "evidence": [{"url": "https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det", "description": _text(i18n.Msg("license.evidence.ppocr_det"), msgs),
                          "source_revision": "106c97591b235f607453300d9fc8c1cad1b25488"},
                         *ocr_license(msgs)["evidence"]],
            "checked_at": "2026-10-11T00:00:00+09:00"}


def ocr_model_ref() -> dict:
    return {"card_id": "rapidocr:PP-OCRv6_rec_small+korean_PP-OCRv5_rec_mobile", "revision": "rapidocr-3.9.2", "runtime": "onnxruntime-cpu"}


def plate_model_ref(pd: dict) -> dict:
    return {"card_id": pd["card_id"], "revision": pd["revision"], "runtime": pd["runtime"]}


def plate_license(pd: dict, msgs: bool = False) -> dict:
    tag = pd["license_tag"]
    use = LICENSE_TABLE.get(tag, ("unknown", []))[0]
    entry = {"card_id": pd["card_id"], "license": tag, "commercial_use": use, "obligations": obligations(tag, msgs), "evidence": []}
    if pd["card"]:
        entry["evidence"].append({"url": f"https://huggingface.co/{pd['hf_id']}", "description": _text(i18n.Msg("license.evidence.hf_card_tag_registered", tag=str(tag)), msgs),
                                  "source_revision": pd["revision"]})
    if use != "unknown" and not entry["evidence"]:
        entry["commercial_use"] = "unknown"
    if pd.get("checked_at"):
        entry["checked_at"] = pd["checked_at"]
    return entry


def ocr_license(msgs: bool = False) -> dict:
    use = LICENSE_TABLE["apache-2.0"][0]
    return {"card_id": ocr_model_ref()["card_id"], "license": "apache-2.0", "commercial_use": use, "obligations": obligations("apache-2.0", msgs),
            "evidence": [{"url": "https://pypi.org/project/rapidocr/3.9.2/", "description": _text(i18n.Msg("license.evidence.rapidocr"), msgs)},
                         {"url": "https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec", "description": _text(i18n.Msg("license.evidence.ppocr_rec"), msgs)},
                         {"url": "https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec", "description": _text(i18n.Msg("license.evidence.ppocr_rec_korean"), msgs)}],
            "checked_at": "2026-10-08T00:00:00+09:00"}


# ── person re-identification: whether broken-off pieces are the same person (optional model) ──
# A person-only model — not used for non-person targets. General image features (CLIP · DINOv2 · SigLIP) separated same and different people no better than color distributions did,
# while this model did much better on the same pairs (measured on pedestrian pairs from the public tracking dataset MOT17).
# The file is a single published ONNX (not a pickle). It is used only if the downloaded file's SHA-256 equals the value below. Input is RGB 256x128 — the same model's OpenVINO IR is BGR, but RGB is right for the ONNX (measured).
REID_DIR_ENV = "EFANTAS_REID_MODELS"
REID = {"card_id": "omz:person-reidentification-retail-0277", "revision": "omz-2023.0", "file": "person-reidentification-retail-0277.onnx",
        "sha256": "e87c21b80d3dfafd6197c2830faeb1abf8d09e608b94cd90c3c7763b65bfbead", "bytes": 9632724,
        "url": "https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/person-reidentification-retail-0277/"
               "person-reidentification-retail-0265.onnx",
        "input_hw": [256, 128], "dim": 256}


def reid_dir() -> Path:
    return Path(os.environ.get(REID_DIR_ENV) or Path.home() / ".efantas" / "models" / "reid")


def reid_model() -> dict:
    """Person re-identification model file + onnxruntime. Ready only if the file SHA-256 equals that of the published file — nothing is downloaded during a run."""
    import importlib.util
    f = reid_dir() / REID["file"]
    ok = f.is_file() and file_sha256(f) == REID["sha256"]
    pkg = importlib.util.find_spec("onnxruntime") is not None
    return {"card_id": REID["card_id"], "path": str(f), "present": f.is_file(), "sha256_ok": ok, "sha256": REID["sha256"], "package": pkg, "ready": ok and pkg,
            "size_mb": round(REID["bytes"] / 1e6, 1), "source": REID["url"]}


def reid_model_ref() -> dict:
    return {"card_id": REID["card_id"], "revision": REID["revision"], "runtime": "onnxruntime-cpu", "artifact_sha256": REID["sha256"]}


def reid_license(msgs: bool = False) -> dict:
    use = LICENSE_TABLE["apache-2.0"][0]
    return {"card_id": REID["card_id"], "license": "apache-2.0", "commercial_use": use, "obligations": obligations("apache-2.0", msgs),
            "evidence": [{"url": "https://github.com/openvinotoolkit/open_model_zoo/blob/master/models/intel/person-reidentification-retail-0277/model.yml",
                          "description": _text(i18n.Msg("license.evidence.omz_model"), msgs)},
                         {"url": "https://github.com/openvinotoolkit/open_model_zoo/blob/master/LICENSE", "description": _text(i18n.Msg("license.evidence.omz_repo"), msgs)}],
            "checked_at": "2026-10-11T00:00:00+09:00"}


# ── attribute matcher (CLIP) ── image = the runtime's TRT engine, text = the same model in the HF cache (nothing is downloaded during a run)
def text_side_cached(hf_id: str | None) -> str | None:
    """The weights path if **all** files needed for attribute sentence embeddings are in the HF cache, otherwise None.
    Checking the weights alone is not enough: building the engine downloads only weights · config, so a freshly installed PC lacks the preprocessing config · tokenizer,
    and a 'ready' plan would fail at run time. For the tokenizer, either tokenizer.json or vocab.json is enough."""
    if not hf_id:
        return None
    try:
        from huggingface_hub import try_to_load_from_cache
        have = lambda name: isinstance(try_to_load_from_cache(hf_id, name), str)     # noqa: E731
        got = try_to_load_from_cache(hf_id, "model.safetensors")
        if isinstance(got, str) and have("preprocessor_config.json") and (have("tokenizer.json") or have("vocab.json")):
            return got
    except Exception:                                                    # noqa: BLE001
        pass
    return None


def matcher() -> dict | None:
    m = manifest()
    lay = ((m or {}).get("layers") or {}).get("attribute_matcher")
    if not lay or not lay.get("engine"):
        return None
    eng = runtime_dir() / lay["engine"]
    c = card(lay.get("card_id") or "") or {}
    hf_id = lay.get("hf_id") or c.get("hf_id")
    text_ok = text_side_cached(hf_id) is not None
    prov = c.get("provenance") or {}
    return {"card_id": lay.get("card_id"), "hf_id": hf_id, "engine": lay["engine"], "engine_path": str(eng), "engine_exists": eng.is_file(),
            "text_model_cached": text_ok, "revision": prov.get("revision") or (f"hf-last-modified:{prov['last_modified']}" if prov.get("last_modified") else "unknown"),
            "runtime": "tensorrt-fp16" + ("-u8" if "_u8_" in lay["engine"] else ""), "license_tag": (c.get("license") or "unknown").lower(),
            "card": bool(c), "checked_at": rfc3339((c.get("compat") or {}).get("date") or c.get("registered_at"))}


def matcher_model_ref(mt: dict) -> dict:
    ref = {"card_id": mt["card_id"], "revision": mt["revision"], "runtime": mt["runtime"]}
    if mt["engine_exists"]:
        ref["artifact_sha256"] = file_sha256(Path(mt["engine_path"]))
    return ref


def matcher_license(mt: dict, msgs: bool = False) -> dict:
    return license_entry({"card_id": mt["card_id"], "hf_id": mt["hf_id"], "license_tag": mt["license_tag"], "card": mt["card"],
                          "revision": mt["revision"], "checked_at": mt.get("checked_at")}, msgs)


VERIFIER = "hf:openai/clip-vit-large-patch14"
VERIFIER_GROUPS = ["gender", "headwear", "hair", "headwear_style"]   # search chain setting (registry eval: gender 70→79 · headwear 82→90 · hair 69→73) + hat type (high-resolution photo, beanie B/16 1/3 → ViT-L 3/3)


def verifier() -> dict:
    """Attribute re-verifier (ViT-L/14) — overwrites only the groups that were more accurate in quantitative evaluation (same as the search chain's groups policy). The PC has no engine, so it runs on torch."""
    c = card(VERIFIER) or {}
    hf_id = c.get("hf_id") or VERIFIER.split(":", 1)[1]
    got = text_side_cached(hf_id)                                        # used only when weights + preprocessing config + tokenizer are all present
    cached = got is not None
    prov = c.get("provenance") or {}
    snap = Path(got).parent.name if cached else None                     # cache snapshot commit — pinned in the plan and read at this version at run time
    return {"card_id": VERIFIER, "hf_id": hf_id, "cached": cached, "groups": list(VERIFIER_GROUPS), "runtime": "transformers-torch-fp16",
            "revision": snap or prov.get("revision") or (f"hf-last-modified:{prov['last_modified']}" if prov.get("last_modified") else "unknown"),
            "license_tag": (c.get("license") or "unknown").lower(), "card": bool(c),
            "checked_at": rfc3339((c.get("compat") or {}).get("date") or c.get("registered_at"))}


def verifier_license(v: dict, msgs: bool = False) -> dict:
    return license_entry({"card_id": v["card_id"], "hf_id": v["hf_id"], "license_tag": v["license_tag"], "card": v["card"],
                          "revision": v["revision"], "checked_at": v.get("checked_at")}, msgs)



# ── open-vocabulary detector (OWLv2) ── finds objects the COCO detector does not know, by English name. Ready only if in the HF cache (nothing is downloaded during a run)
OPEN_DETECTOR = "hf:google/owlv2-base-patch16-ensemble"


def open_detector() -> dict:
    c = card(OPEN_DETECTOR) or {}
    hf_id = c.get("hf_id") or OPEN_DETECTOR.split(":", 1)[1]
    path = None
    try:
        from huggingface_hub import try_to_load_from_cache
        got = try_to_load_from_cache(hf_id, "model.safetensors")
        path = got if isinstance(got, str) else None
    except Exception:                                                    # noqa: BLE001
        path = None
    prov = c.get("provenance") or {}
    revision = Path(path).parent.name if path else (prov.get("revision") or "unknown")
    return {"card_id": OPEN_DETECTOR, "hf_id": hf_id, "weights_path": path, "weights_cached": bool(path), "revision": revision,
            "runtime": "transformers-torch", "license_tag": (c.get("license") or "unknown").lower(), "card": bool(c),
            "checked_at": rfc3339((c.get("compat") or {}).get("date") or c.get("registered_at"))}


def open_model_ref(od: dict) -> dict:
    return {"card_id": od["card_id"], "revision": od["revision"], "runtime": od["runtime"]}


def open_license(od: dict, msgs: bool = False) -> dict:
    return license_entry({"card_id": od["card_id"], "hf_id": od["hf_id"], "license_tag": od["license_tag"], "card": od["card"],
                          "revision": od["revision"], "checked_at": od.get("checked_at")}, msgs)


COMMIT_RE = __import__("re").compile(r"^[0-9a-f]{40}$")


def pinned_revision(rev: str | None) -> str | None:
    """If the version written in the plan is an HF commit, read at that version (so it does not change to another version at run time). For old plans' 'hf-last-modified:' etc., None."""
    return rev if rev and COMMIT_RE.match(rev) else None
