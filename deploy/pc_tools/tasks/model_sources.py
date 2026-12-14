"""Model source adapters — sources other than Hugging Face, in the same candidate card shape.

- Kaggle Models: search works without a key (GET https://www.kaggle.com/api/v1/models/list — confirmed with a real response).
  Downloading needs a Kaggle account key and formats vary (many are PyTorch .pt), so for now they are only shown as candidates.
- Roboflow Universe: search requires an API key (401 without one). The URL is the same as the official SDK's (roboflow.adapters.rfapi.search_universe).
  The response shape was confirmed with a real response: {query, page, page_size (fixed at 12), count, results:[{name, url, workspace{name,url}, projectId, type,
  classes[], classCount, images, license, tags[], updated, stars, views, downloads, modelCount, latestVersion}]}. It ignores the limit · type arguments —
  so pages are collected one after another and the type is filtered here.
- Candidate card: {card_id, source, title, url, license, commercial_use, format, runnable(false), why_not, …}. Only model_library (HF) installs.
Key: ROBOFLOW_API_KEY or ROBOFLOWAPI_KEY (environment variable or the project .env — device.secret). Keys are never left in responses · logs.
"""
from __future__ import annotations

import os
import re

from . import device, i18n

KAGGLE_LIST = "https://www.kaggle.com/api/v1/models/list"
ROBOFLOW_API = "https://api.roboflow.com"
TIMEOUT = 30
# license names used by Kaggle → SPDX-like tags (for display and for device.LICENSE_TABLE lookups)
ROBOFLOW_KEYS = ("ROBOFLOW_API_KEY", "ROBOFLOWAPI_KEY")
ROBOFLOW_PAGES = 3              # fixed at 12 per page — goes through at most 3 pages
KAGGLE_LICENSE = {"apache 2.0": "apache-2.0", "mit": "mit", "cc0: public domain": "cc0-1.0", "cc by 4.0": "cc-by-4.0", "cc by-sa 4.0": "cc-by-sa-4.0",
                  "cc by-nc 4.0": "cc-by-nc-4.0", "cc by-nc-sa 4.0": "cc-by-nc-sa-4.0", "gpl 3": "gpl-3.0", "agpl 3": "agpl-3.0", "bsd 3-clause": "bsd-3-clause"}
UNSAFE_FRAMEWORKS = {"pytorch": i18n.Msg("model.format.pytorch_runs_code"), "keras": i18n.Msg("model.format.keras_runs_code"),
                     "other": i18n.Msg("model.format.unknown"), "unspecified": i18n.Msg("model.format.unknown")}    # reasons for not accepting (sentences) — they go into the candidate's why_not


class SourceError(Exception):
    def __init__(self, code: str, message, status: int = 400, details: dict | None = None):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


def _q(concept: str) -> str:
    q = re.sub(r"\s+", " ", str(concept or "").strip().lower())
    if not re.fullmatch(r"[a-z][a-z \-]{0,40}", q):
        raise SourceError("bad_request", i18n.Msg("model.search.concept_not_english"), 400)
    return q


def sources() -> dict:
    return {"sources": [
        {"source": "hf", "name": "Hugging Face", "search": True, "install": True, "needs": None,
         "note": i18n.t("model.source.hf.note")},
        {"source": "kaggle", "name": "Kaggle Models", "search": True, "install": False, "needs": None,
         "note": i18n.t("model.source.kaggle.note")},
        {"source": "roboflow", "name": "Roboflow Universe", "search": bool(_roboflow_key()), "install": False,
         "needs": None if _roboflow_key() else i18n.t("model.source.roboflow.needs"),
         "note": i18n.t("model.source.roboflow.note")}],
        "policy": i18n.t("model.sources.policy")}


def search(source: str, concept: str, limit: int = 12) -> dict:
    q = _q(concept)
    n = max(1, min(int(limit or 12), 30))
    if source == "kaggle":
        return _kaggle(q, n)
    if source == "roboflow":
        return _roboflow(q, n)
    raise SourceError("source_not_supported", i18n.Msg("model.search.unknown_source", source=str(source)), 400)


def _get(url: str, params: dict, headers: dict | None = None):
    import requests
    try:
        r = requests.get(url, params=params, headers={"Accept": "application/json", **(headers or {})}, timeout=TIMEOUT)
    except Exception as e:                                              # noqa: BLE001
        raise SourceError("search_failed", i18n.Msg("model.search.connect_failed", error=type(e).__name__), 502) from e
    return r


def _kaggle(q: str, n: int) -> dict:
    r = _get(KAGGLE_LIST, {"search": q, "pageSize": n})
    if r.status_code != 200:
        raise SourceError("search_failed", i18n.Msg("model.kaggle.search_failed", status=str(r.status_code)), 502)
    d = r.json()
    cands = []
    for m in d.get("models") or []:
        insts = m.get("instances") or [{}]
        for inst in insts[:3]:
            fw = str(inst.get("framework") or "unspecified")
            lic_name = str(inst.get("licenseName") or "")
            tag = KAGGLE_LICENSE.get(lic_name.lower())
            use = device.LICENSE_TABLE.get(tag, ("unknown", []))[0] if tag else "unknown"
            why = UNSAFE_FRAMEWORKS.get(fw.lower()) or i18n.Msg("model.format.no_block", format=str(fw))
            cands.append({"card_id": f"kaggle:{m.get('ref')}" + (f"/{fw}/{inst.get('slug')}" if inst else ""), "source": "kaggle", "title": m.get("title") or m.get("ref"),
                          "url": inst.get("url") or m.get("url"), "author": m.get("author"), "framework": fw if inst else None,
                          "license": lic_name or None, "license_tag": tag, "commercial_use": use,
                          "weights_mb": round(int(inst.get("totalUncompressedBytes") or 0) / 1e6, 2) if inst.get("totalUncompressedBytes") else None,
                          "version": inst.get("versionNumber"), "votes": m.get("voteCount"), "updated": str(m.get("updateTime") or "")[:10] or None,
                          "runnable": False, "installed": False,
                          "why_not": i18n.t("model.kaggle.why_not", reason=why if inst else i18n.Msg("model.kaggle.no_instance"))})
    return {"concept": q, "source": "kaggle", "candidates": cands[:n], "total": d.get("totalResults"),
            "note": i18n.t("model.kaggle.note")}


def _roboflow_key() -> str | None:
    return device.secret(*ROBOFLOW_KEYS)


def _roboflow(q: str, n: int) -> dict:
    key = _roboflow_key()
    if not key:
        raise SourceError("source_needs_key", i18n.Msg("model.roboflow.key_required"), 409,
                          details={"needs": "ROBOFLOW_API_KEY"})
    rows, seen, total_seen, other = [], set(), 0, 0
    for page in range(1, ROBOFLOW_PAGES + 1):
        r = _get(f"{ROBOFLOW_API}/universe/search", {"q": q, "page": page}, {"Authorization": f"Bearer {key}"})
        if r.status_code == 401:
            raise SourceError("source_key_rejected", i18n.Msg("model.roboflow.key_rejected"), 409)
        if r.status_code != 200:
            if rows:
                break
            raise SourceError("search_failed", i18n.Msg("model.roboflow.search_failed", status=str(r.status_code)), 502)
        d = r.json()
        got = [p for p in (d.get("results") if isinstance(d, dict) else None) or [] if isinstance(p, dict)]
        if not got:
            break
        for p in got:
            if p.get("url") in seen:
                continue
            seen.add(p.get("url"))
            total_seen += 1
            if p.get("type") == "object-detection":
                rows.append(p)
            else:
                other += 1
        if len(rows) >= n or len(got) < int(d.get("page_size") or 12):
            break
    cands = []
    for p in rows[:n]:
        url = str(p.get("url") or "")
        slug = "/".join(url.rstrip("/").split("/")[-2:]) if url else str(p.get("projectId") or p.get("name"))
        lic = p.get("license")
        tag = KAGGLE_LICENSE.get(str(lic or "").lower())
        use, obl = (device.LICENSE_TABLE.get(tag, ("unknown", []))[0], device.obligations(tag)) if tag else ("unknown", [])
        has_model = int(p.get("modelCount") or 0) > 0
        cands.append({"card_id": f"roboflow:{slug}", "source": "roboflow", "title": p.get("name"), "url": url or None,
                      "author": (p.get("workspace") or {}).get("name"), "type": p.get("type"), "images": p.get("images"),
                      "classes": list(p.get("classes") or [])[:40], "class_count": p.get("classCount"),
                      "license": lic, "license_tag": tag, "commercial_use": use, "obligations": list(obl),
                      "license_note": i18n.t("model.roboflow.license_note"),
                      "has_hosted_model": has_model, "model_count": p.get("modelCount"), "latest_version": p.get("latestVersion"),
                      "stars": p.get("stars"), "downloads": p.get("downloads"), "updated": str(p.get("updated") or "")[:10] or None,
                      "thumbnail": p.get("thumbnail"), "annotation_thumbnail": p.get("annotationThumbnail"),
                      "runnable": False, "installed": False,
                      "why_not": i18n.t("model.roboflow.why_not_hosted" if has_model else "model.roboflow.why_not_dataset")})
    return {"concept": q, "source": "roboflow", "candidates": cands, "seen": total_seen, "not_detection": other,
            "note": i18n.t("model.roboflow.note")}
