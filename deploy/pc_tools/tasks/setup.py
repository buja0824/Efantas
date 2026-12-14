"""First-time setup — see in one place what is ready and what is left on a freshly installed PC.

The readiness of a plan says 'what this task is missing'. This comes before that and says, per feature group, 'what must be downloaded to use it'.
Files that already existed on the development PC as by-products of other work are missing on a new PC — this fills the gaps found by installing the public source in a fresh environment and running it end to end.

- status(): read only (does not download). Gives each item a state (ready·incomplete·missing) and how to prepare it (how).
- prepare(item): only when the user picks it. Downloads only the safetensors weights and config · tokenizer of the three built-in torch models (text-prompt detector · plate detector · attribute re-verifier)
  (no pickle weights). Returns the downloaded revision and also says whether it matches the revision confirmed by the default card.
- Models that build engines (default detector · attribute matcher) are not downloaded here — the device deploy (POST /api/device/deploy) handles download · conversion · verification.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import device, i18n

DEFAULT_DETECTOR = "hf:PekingU/rtdetr_r18vd_coco_o365"
DEFAULT_MATCHER = "hf:flavour/CLIP-ViT-B-16-DataComp.XL-s13B-b90K"
DOWNLOADS = {"open_detector": device.OPEN_DETECTOR, "plate_detector": device.PLATE_DETECTOR, "attribute_verifier": device.VERIFIER}
FILES = ["config.json", "model.safetensors", "preprocessor_config.json", "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt",
         "special_tokens_map.json", "added_tokens.json"]              # only what is needed to run — pickle weights such as *.bin·*.pt are not in the list
PREPARE = {"method": "POST", "path": "/api/v1/setup/prepare"}
DEPLOY = {"method": "POST", "path": "/api/device/deploy"}


class SetupError(Exception):
    def __init__(self, code: str, message, status: int = 400, details: dict | None = None):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details or {}


def _card(card_id: str) -> dict:
    """Facts from the card to show the user: license · size · revision confirmed by the default card · source"""
    c = device.card(card_id) or {}
    prov = c.get("provenance") or {}
    use, _ = device.LICENSE_TABLE.get((c.get("license") or "unknown").lower(), ("unknown", []))
    return {"card_id": card_id, "license": c.get("license") or "unknown", "commercial_use": use if c else "unknown",
            "size_mb": (c.get("metrics") or {}).get("weights_mb"), "checked_revision": (prov.get("catalog") or {}).get("revision"),
            "source": f"https://huggingface.co/{c.get('hf_id') or card_id.split(':', 1)[-1]}"}


def _item(id_: str, state: str, required: bool, how: dict | None, card_id: str | None = None,
          revision: str | None = None, note: str | None = None, model: dict | None = None) -> dict:
    """One setup item. The name (title) · use (needed_for) are taken in the language of this request from the message IDs setup.item.<id>.title · .needed_for."""
    out = {"id": id_, "title": i18n.t(f"setup.item.{id_}.title"), "state": state, "required": required, "needed_for": i18n.t(f"setup.item.{id_}.needed_for")}
    if model:                                                         # a model not in the model card registry (a single public file) carries its facts directly
        out["model"] = model
    elif card_id:
        out["model"] = _card(card_id)
        rev = revision if revision and device.COMMIT_RE.match(revision) else None
        if rev:
            out["model"]["revision"] = rev
            if out["model"]["checked_revision"]:
                out["model"]["revision_matches_checked"] = rev == out["model"]["checked_revision"]
    if state != "ready" and how:
        out["how"] = how
    if note:
        out["note"] = note
    return out


def _arg_name(word: str, fallback: str) -> str:
    """Placeholder name to put inside <…> in the command line. Users copy this line, so text from the translation files is not used if it escapes the angle brackets or contains characters the shell interprets."""
    return word if re.fullmatch(r"[^<>|;&$`'\"\\\s][^<>|;&$`'\"\\\n\r]{0,39}", word) else fallback


def _download(item: str) -> dict:
    return {"kind": "download", **PREPARE, "body": {"item": item, "consent": {"download": True}},
            "note": i18n.t("setup.download.note", status_path="GET /api/v1/commands/{id}")}


def status(interpretation: dict | None = None) -> dict:
    rt = device.runtime_dir().is_dir()
    det, mt, vf, od, pd, ocr = device.detector(), device.matcher(), device.verifier(), device.open_detector(), device.plate_detector(), device.ocr_models()
    rd = device.reid_model()
    det_ok = bool(det and det["engine_exists"])
    mt_engine = bool(mt and mt["engine_exists"])
    mt_ok = mt_engine and bool(mt["text_model_cached"])
    items = [
        _item("runtime", "ready" if rt else "missing", True,
              {"kind": "command", "command": "bash deploy/install_pc.sh --local", "note": i18n.t("setup.item.runtime.how_note")}),
        _item("detector", "ready" if det_ok else "missing", True,
              {"kind": "deploy", **DEPLOY, "body": {"layer": "detector", "card": (det or {}).get("card_id") or DEFAULT_DETECTOR},   # the chosen detector as is (like the matcher)
               "note": i18n.t("setup.item.detector.how_note", options_path="GET /api/device/base_options", result_path="GET /api/device/command/{command_id}")},
              (det or {}).get("card_id") or DEFAULT_DETECTOR, (det or {}).get("revision") if det_ok else None),
        _item("attribute_matcher", "ready" if mt_ok else "incomplete" if mt_engine else "missing", False,
              {"kind": "deploy", **DEPLOY, "body": {"layer": "matcher", "card": (mt or {}).get("card_id") or DEFAULT_MATCHER},
               "note": i18n.t("setup.item.attribute_matcher.how_note")},
              (mt or {}).get("card_id") or DEFAULT_MATCHER, (mt or {}).get("revision") if mt_ok else None),
        _item("attribute_verifier", "ready" if vf["cached"] else "missing", False,
              _download("attribute_verifier"), vf["card_id"], vf["revision"] if vf["cached"] else None),
        _item("open_detector", "ready" if od["weights_cached"] else "missing", False,
              _download("open_detector"), od["card_id"], od["revision"] if od["weights_cached"] else None),
        _item("plate_detector", "ready" if pd["weights_cached"] else "missing", False,
              _download("plate_detector"), pd["card_id"], pd["revision"] if pd["weights_cached"] else None),
        _item("ocr", "ready" if ocr["ready"] else "missing", False,
              {"kind": "command", "command": f"bash deploy/pc_tools/install_ocr.sh --python <{_arg_name(i18n.t('setup.item.ocr.python_arg'), 'python')}>",   # the command is not translated — only the placeholder name
               "note": i18n.t("setup.item.ocr.how_note")}),
        _item("person_reid", "ready" if rd["ready"] else "incomplete" if rd["sha256_ok"] else "missing", False,
              _download("person_reid"),
              model={"card_id": rd["card_id"], "license": "apache-2.0", "commercial_use": device.LICENSE_TABLE["apache-2.0"][0], "size_mb": rd["size_mb"],
                     "checked_revision": device.REID["revision"], "source": "https://github.com/openvinotoolkit/open_model_zoo/tree/master/models/intel/person-reidentification-retail-0277",
                     **({"revision": device.REID["revision"], "revision_matches_checked": True} if rd["sha256_ok"] else {})},
              note=i18n.t("setup.item.person_reid.note" if rd["package"] else "setup.item.person_reid.note_unusable")),
    ]
    if interpretation is not None:
        av = interpretation.get("available") or {}
        items.append(_item("llm", "ready" if any(av.values()) else "missing", False,
                           {"kind": "settings", "note": i18n.t("setup.item.llm.how_note")},
                           note=i18n.t("setup.item.llm.note", paths=", ".join(k for k, v in av.items() if v)) if any(av.values()) else None))
    st = {i["id"]: i["state"] == "ready" for i in items}
    base = st["runtime"] and st["detector"]
    return {"items": items,
            "features": {"count_and_find": base, "attributes": base and st["attribute_matcher"], "open_vocabulary": st["runtime"] and st["open_detector"],
                         "plate_text": base and st["plate_detector"] and st["ocr"], "person_relink": base and st["person_reid"],
                         **({"natural_language": st["llm"]} if "llm" in st else {})},
            "next": next((i["id"] for i in items if i["required"] and i["state"] != "ready"), None),
            "note": i18n.t("setup.note")}


def prepare(item: str, progress=None) -> dict:
    """Download one built-in model into the HF cache. Items that build engines (detector·attribute_matcher) are not downloaded — they are prepared by the device deploy.
    person_reid downloads a single public ONNX file and checks its SHA-256."""
    if item == "person_reid":
        return _prepare_reid(progress)
    if item not in DOWNLOADS:
        able = sorted([*DOWNLOADS, "person_reid"])
        raise SetupError("setup_item_not_downloadable", i18n.Msg("setup.item_not_downloadable", item=str(item), able=", ".join(able)), 400, {"downloadable": able})
    card_id = DOWNLOADS[item]
    hf_id = (device.card(card_id) or {}).get("hf_id") or card_id.split(":", 1)[1]
    from . import downloads
    try:                                                                # progress · cancellation are handled by downloads (a child process — cancelling stops it right away)
        if progress is not None:
            progress.update(phase="planning")
        path = downloads.hf_snapshot(hf_id, FILES, progress=progress)
    except downloads.Cancelled:
        raise
    except downloads.DownloadError as e:
        raise SetupError("download_failed", e.msg or e.message, 502, {"item": item, "card_id": card_id}) from e
    except Exception as e:                                              # noqa: BLE001
        raise SetupError("download_failed", i18n.source_clip(i18n.Msg("download.failed", error=f"{type(e).__name__}: {e}"[:300]), 300), 502, {"item": item, "card_id": card_id}) from e
    if progress is not None:
        progress.update(phase="checking", cancellable=False)
    if not (Path(path) / "model.safetensors").is_file():
        raise SetupError("format_not_supported", i18n.Msg("setup.no_safetensors"), 409, {"item": item, "card_id": card_id})
    rev = Path(path).name
    checked = _card(card_id)["checked_revision"]
    return {"item": item, "card_id": card_id, "revision": rev, "checked_revision": checked,
            **({"revision_matches_checked": rev == checked} if checked else {}),
            "files": sorted(p.name for p in Path(path).iterdir() if p.is_file() or p.is_symlink())}


def _prepare_reid(progress=None) -> dict:
    """Download the person re-identification model (a single ONNX file) from its public address — the file is kept only if its SHA-256 equals the confirmed value."""
    from . import downloads
    R = device.REID
    rd = device.reid_model()
    if not rd["sha256_ok"]:
        try:
            downloads.url_file(R["url"], device.reid_dir() / R["file"], R["sha256"], R["bytes"], progress=progress)
        except downloads.Cancelled:
            raise
        except downloads.DownloadError as e:
            raise SetupError("download_failed", e.msg or e.message, 502, {"item": "person_reid", "card_id": R["card_id"]}) from e
    if progress is not None:
        progress.update(phase="checking", cancellable=False)
    rd = device.reid_model()
    if not rd["sha256_ok"]:
        raise SetupError("download_failed", i18n.Msg("setup.reid_check_failed"), 502, {"item": "person_reid", "card_id": R["card_id"]})
    return {"item": "person_reid", "card_id": R["card_id"], "revision": R["revision"], "checked_revision": R["revision"], "revision_matches_checked": True,
            "files": [R["file"]], **({} if rd["package"] else {"note": i18n.Msg("setup.reid_needs_runtime")})}   # in the requested language in responses · receipts (source text in the command record)
