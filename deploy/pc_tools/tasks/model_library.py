"""Fetching models — find detection models on model sources for targets the registered detector (COCO) does not cover, and register them on this PC.

- Sources: Hugging Face works right away. Roboflow Universe · Kaggle need the user's account key (model_sources.py).
- Two accepted formats: ① transformers configuration (config · preprocessor) + safetensors weights ② **a single YOLO-style ONNX file** (onnx_det.py checks it on receipt and runs it;
  one published on Hugging Face, or a file on the server PC that the user exported themselves). Formats that can execute code when opened (.pt · .bin · pickle) are not accepted —
  the candidate is only shown with 'not usable now', the reason, and how to export to ONNX (this program does not open and convert .pt on the user's behalf: see the trade-off report in docs).
- Licenses are shown, not blocked: the model card's tag as-is, or 'unknown' if there is none (commercial use cannot be judged). For ONNX, the notice written inside the file is checked too.
  If it is copyleft (AGPL · GPL) or unclear, a notice is shown at install time and confirmation is required (consent.license_notice_copyleft · consent.license_notice_unclear —
  the confirmation is bound to the kind of notice) — judgment and responsibility rest with the user. The transformers format does not read the notice inside the files, so it asks before download based on the repository's tag.
- Many models have generic class names (LABEL_0). At registration the 'model label → target name' mapping (label_map) is recorded, and a guess is recorded as a guess.
- Quality is not guaranteed — after registering, try a test run with the user's input (the plan's quality mark is 'not measured').
- Registry: ~/.efantas/models/extra_detectors.json. If a target name not in COCO is listed here, the planner uses that model (block detect.hf).
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
from pathlib import Path

from . import device, i18n, langdata

RUNNABLE_TYPES = {"detr", "conditional_detr", "deformable_detr", "yolos", "rt_detr", "table-transformer", "deta"}
KNOWN_ISSUES = {"rt_detr_v2": i18n.Msg("model.known_issue.rt_detr_v2")}     # reasons for not accepting (sentences) — they become the candidate's why_not
UNSAFE_EXT = (".pt", ".pth", ".bin", ".pkl", ".pickle", ".ckpt")
DEFAULT_SCORE_MIN = 0.5
ONNX_RUNTIME = "onnxruntime"
INSTALL_FORMATS = ("safetensors", "onnx")   # installable card formats (same as formats[].format in the capability list) — values of expected_format in install requests
ONNX_SCORE_MIN = 0.25                # the threshold YOLO-style models are usually used with — at 0.5 small models miss many targets. Can be changed at registration (score_min) · per request
ONNX_VARIANT = re.compile(r"(?i)(quant|int8|uint8|q4|bnb4|fp16|half|qdq|qat|_q\b|-q\b)")     # reduced variants in the same repository — ranked last when choosing
# detection architectures run through the transformers configuration (whether or not a block exists for them now) — .onnx files in such repositories have a different output form and are not treated as YOLO-style ONNX candidates
TRANSFORMERS_DET = RUNNABLE_TYPES | {"rt_detr_v2", "d_fine", "rf_detr", "lw_detr", "owlvit", "owlv2", "grounding-dino", "omdet-turbo", "dab-detr", "mm-grounding-dino"}
NOTICE_VERSION = "2026-10-24"                                         # notice version — bump it when the text · obligations · form of confirmation change
CONCEPT_RE = re.compile(r"[a-z][a-z \-]{0,40}")


class LibraryError(Exception):
    def __init__(self, code: str, message, status: int = 400, details: dict | None = None):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg) — .message is the original (Korean), responses are in the requested language
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


def reg_path() -> Path:
    return Path(os.environ.get("EFANTAS_EXTRA_MODELS") or Path.home() / ".efantas" / "models" / "extra_detectors.json")


def norm_concept(s: str) -> str:
    c = re.sub(r"\s+", " ", str(s or "").strip().lower())
    return c[:-1] if len(c) > 3 and c.endswith("s") and not c.endswith("ss") else c       # potholes → pothole


def _valid_row(r) -> bool:
    """Shape of one registry record — broken lines are treated as absent (so a hand-edited file · records from an old version do not kill the server)"""
    if not (isinstance(r, dict) and isinstance(r.get("card_id"), str) and r["card_id"] and isinstance(r.get("revision"), str)):
        return False
    lm, cl = r.get("label_map"), r.get("classes")
    if not (isinstance(cl, list) and all(isinstance(c, str) for c in cl) and isinstance(lm, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in lm.items())):
        return False
    if not (r.get("license") is None or isinstance(r.get("license"), str)) or isinstance(r.get("score_min"), bool) or not isinstance(r.get("score_min", 0.5), (int, float)):
        return False
    if r.get("runtime") == ONNX_RUNTIME:
        ox = r.get("onnx")
        return (isinstance(r.get("sha256"), str) and bool(re.fullmatch(r"[0-9a-f]{64}", r["sha256"])) and isinstance(r.get("bytes"), int) and not isinstance(r.get("bytes"), bool)
                and isinstance(ox, dict) and isinstance(ox.get("layout"), dict) and isinstance(ox.get("names"), list) and isinstance(ox.get("imgsz"), list)
                and (r.get("hf_id") is None or isinstance(r.get("hf_id"), str)))
    return isinstance(r.get("hf_id"), str)


def _load(strict: bool = False) -> list:
    """Registry records. strict=True (when reading before rewriting): if the file exists but cannot be read, LibraryError — treating it as an empty list and overwriting would wipe out every registration."""
    p = reg_path()
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))["detectors"]
        if not isinstance(rows, list):
            raise TypeError(i18n.t("model_library._load.not_a_list"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as e:
        if strict:
            raise LibraryError("registry_unreadable", i18n.Msg("model.registry_unreadable", file=str(p.name), error=type(e).__name__), 500) from e
        return []
    return [r for r in rows if _valid_row(r)]


def _save(rows: list):
    p = reg_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{id(rows)}.tmp")          # a different name per writer — concurrent writers do not touch each other's temporary files
    try:
        tmp.write_text(json.dumps({"detectors": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def _locked():
    """Lock held while reading-modifying-writing the registry (even with the server · CLI · several threads using it together). with _locked(): …"""
    import contextlib

    @contextlib.contextmanager
    def hold():
        reg_path().parent.mkdir(parents=True, exist_ok=True)
        with open(reg_path().with_suffix(".lock"), "a+") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            yield
    return hold()


def _sweep_onnx(rows: list):
    """Delete copies in the storage location that no registration points to, and temporary check copies left for more than an hour (call inside the lock).
    Re-registering a different file under the same name, or the server shutting down mid-check, used to leave files of up to 1GB behind."""
    import time
    keep = {f"{r.get('sha256')}.onnx" for r in rows if r.get("runtime") == ONNX_RUNTIME}
    try:
        for f in onnx_dir().iterdir():
            try:                                                        # only touch names this program made — other files the user put in this folder are left alone
                if re.fullmatch(r"\.incoming\.\d+\.\d+\.onnx", f.name):
                    if time.time() - f.stat().st_mtime > 3600:
                        f.unlink(missing_ok=True)
                elif re.fullmatch(r"[0-9a-f]{64}\.onnx", f.name) and f.name not in keep:
                    f.unlink(missing_ok=True)
            except OSError:
                pass
    except OSError:
        pass


def installed() -> list:
    return [_public(r) for r in _load()]


UNMEASURED = "unmeasured"                                       # quality_code of a model installed without a test run — exported as model.quality.unmeasured


def _legacy(name: str) -> dict:
    """code → the Korean text that registry records carry next to the code (tasks/lang/ko/legacy.json)"""
    return langdata.load("ko", "legacy")[name]


def basis_code(r: dict) -> "str | None":
    """The label-map basis of a registry record (or a card snapshot) as a code — user_given · class_names · guess · single_class (sentence ids
    plan.scope.basis.*). Records store label_map_basis_code; older ones only the Korean text, read through the legacy table. None when neither is known."""
    code = r.get("label_map_basis_code")
    if isinstance(code, str) and code in _legacy("label_map_basis"):
        return code
    text = r.get("label_map_basis")
    return next((c for c, t in _legacy("label_map_basis").items() if t == text), None) if isinstance(text, str) else None


def quality_code(r: dict) -> "str | None":
    """unmeasured when the record says so (quality_code, or the Korean text of older records), otherwise None"""
    code = r.get("quality_code")
    if isinstance(code, str) and code in _legacy("quality"):
        return code
    text = r.get("quality")
    return next((c for c, t in _legacy("quality").items() if t == text), None) if isinstance(text, str) else None


def _basis_fields(code: str) -> dict:
    """What a new record stores for its basis — the code, and the Korean text older readers know"""
    return {"label_map_basis": _legacy("label_map_basis")[code], "label_map_basis_code": code}


def _unmeasured_fields() -> dict:
    return {"quality": _legacy("quality")[UNMEASURED], "quality_code": UNMEASURED}


def _public(r: dict) -> dict:
    """Registry record → for a response (sentences are IDs with values — rendered in the requested language where they go out). The registry keeps the original text as-is."""
    st = status(r)
    out = {**r, "weights_cached": st["weights_cached"], "license_entry": license_entry(r, msgs=True)}
    code = basis_code(r)
    if code is not None:
        out["label_map_basis"] = i18n.Msg(f"plan.scope.basis.{code}")
    if quality_code(r) == UNMEASURED:
        out["quality"] = i18n.Msg("model.quality.unmeasured")
    if is_onnx(r):                                                    # which device it will run on (expected — only the execution-provider list is checked). The device actually used is in the run's node stats (device)
        from . import onnx_det
        out["execution"] = dict(onnx_det.execution())
    return out


def for_concept(concept_key: str) -> dict | None:
    """Registered model that finds a target name (English, lower case) — if several, the most recently registered"""
    k = norm_concept(concept_key)
    rows = [r for r in _load() if k in (r.get("classes") or [])]
    return rows[-1] if rows else None


def onnx_dir() -> Path:
    return reg_path().parent / "onnx"


def is_onnx(r: dict) -> bool:
    return (r or {}).get("runtime") == ONNX_RUNTIME


def display(r: dict) -> str:
    """Name shown to people — the Hugging Face repository name, or if there is none (a file on the server PC), the file name at registration"""
    return str(r.get("hf_id") or r.get("name") or r.get("card_id") or "")


def onnx_revision(r: dict) -> str:
    """Version of an ONNX model pinned in a plan: the registration's version (repository commit or the first 12 characters of the file fingerprint) + fingerprint of the class mapping.
    Re-registering the same file with a different mapping changes it — so an old plan does not 'succeed' by finding a different class under the same name."""
    import hashlib
    lm = json.dumps(sorted((str(k), str(v)) for k, v in (r.get("label_map") or {}).items()), ensure_ascii=True)
    return f"{r['revision']}.{hashlib.sha256(lm.encode()).hexdigest()[:8]}"


def status(r: dict) -> dict:
    """Information handed to a run: ready only if the weights are on this PC — planning · running do not download.
    safetensors must be in the HF cache at that version (commit); ONNX must be at the location where the file checked at registration was stored under its fingerprint (SHA-256) name."""
    path = None
    if is_onnx(r):
        f = onnx_dir() / f"{r.get('sha256')}.onnx"
        try:
            path = str(f) if f.is_file() and f.stat().st_size == int(r.get("bytes") or -1) else None
        except OSError:
            path = None
        return {"card_id": r["card_id"], "hf_id": r.get("hf_id"), "name": display(r), "revision": onnx_revision(r), "weights_path": path, "weights_cached": bool(path),
                "runtime": ONNX_RUNTIME, "sha256": r.get("sha256"), "onnx": r.get("onnx") or {},
                "labels": [lb for lb, c in (r.get("label_map") or {}).items()], "label_map": r.get("label_map") or {}}
    try:
        from huggingface_hub import try_to_load_from_cache
        got = try_to_load_from_cache(r["hf_id"], "model.safetensors", revision=r["revision"])
        path = got if isinstance(got, str) else None
    except Exception:                                                    # noqa: BLE001
        path = None
    return {"card_id": r["card_id"], "hf_id": r["hf_id"], "name": display(r), "revision": r["revision"], "weights_path": path, "weights_cached": bool(path),
            "runtime": "transformers-torch", "labels": [lb for lb, c in (r.get("label_map") or {}).items()], "label_map": r.get("label_map") or {}}


def model_ref(r: dict) -> dict:
    if is_onnx(r):
        return {"card_id": r["card_id"], "revision": onnx_revision(r), "runtime": ONNX_RUNTIME, "artifact_sha256": r["sha256"]}
    return {"card_id": r["card_id"], "revision": r["revision"], "runtime": "transformers-torch"}


_PERMISSIVE = [("mit", r"(the\s+)?mit"), ("apache-2.0", r"apache(\s+software)?(\s+licen[sc]e)?[\s,\-]*(version\s*|v)?2(\.0)?"),
               ("bsd-3-clause", r"bsd[\s\-]*3[\s\-]*clause|new\s+bsd|modified\s+bsd"), ("bsd-2-clause", r"bsd[\s\-]*2[\s\-]*clause|simplified\s+bsd"),
               ("cc0-1.0", r"cc0([\s\-]*1\.0)?(\s+universal)?")]
_URL = r"https?://[A-Za-z0-9.\-]+(?::[0-9]{1,5})?(?:/(?:[A-Za-z0-9._~:/?@!$&'()*+,;=\-]|%[0-9A-Fa-f]{2})*)?(?:#(?:[A-Za-z0-9._~:/?@!$&'()*+,;=\-]|%[0-9A-Fa-f]{2})*)?"
# URLs allowed after the name of a permissive license — places that host that license's text. If another URL is attached, the wording is 'unclear' (the URL may point to other terms)
_LICENSE_HOSTS = ("opensource.org", "www.opensource.org", "spdx.org", "www.apache.org", "apache.org", "choosealicense.com", "mit-license.org", "creativecommons.org")
# copyleft license wording (regular-expression alternatives) by language — the English names (agpl · affero · lgpl · gpl · general public · gnu public) and the
# Korean · Japanese · Chinese (Simplified, then Traditional characters) wording of the GNU licenses' 'public license': tasks/lang/<language>/model_library.json,
# joined with '|' in this order
_COPYLEFT_WORDS = "|".join(w for lg in ("en", "ko", "ja", "zh") for w in langdata.load(lg, "model_library")["copyleft_words"])


def _norm_license(text) -> str:
    """License wording into a comparable form: full-width characters → normal characters, lower case, single spaces, dotted initials such as 'A.G.P.L.' joined up"""
    import unicodedata
    s = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(text or ""))).strip().lower()
    return re.sub(r"\b((?:[a-z]\.){2,}[a-z]?)", lambda m: m.group(1).replace(".", ""), s)


def stamp_tag(stamp) -> str | None:
    """License wording (notice inside the file · repository tag) → the name in the table. **Copyleft is read as such if the word appears anywhere** (agpl · gpl · affero · general public),
    **a permissive license only when the whole wording is that license's name** (a trailing 'License' and the URL of a place hosting that license's text may follow).
    Otherwise None (unrecognizable — ask). If it errs, it errs on the side of 'asking'.
    Merely containing the word is not enough — "CC BY-NC (non-commercial). NOT MIT." is not read as mit."""
    s = _norm_license(stamp)
    if not s:
        return None
    if re.search(_COPYLEFT_WORDS, s):
        two = bool(re.search(r"gpl[\s\-_v]*(?:version\s*)?2|general public licen[sc]e[\s,]*(?:version\s*|v)?2", s)) and not re.search(r"gpl[\s\-_v]*3|version\s*3", s)
        if "agpl" in s or "affero" in s:
            return "agpl-3.0"
        if "lgpl" in s or "lesser general public" in s:
            return "lgpl-2.1" if two or re.search(r"lgpl[\s\-_v]*2", s) else "lgpl-3.0"
        return "gpl-2.0" if two else "gpl-3.0"
    for tag, pat in _PERMISSIVE:
        m = re.fullmatch(rf"(?:{pat})(?:\s+licen[sc]e)?(?:\s*[\(\[<]?\s*(?P<url>{_URL})\s*[\)\]>]?)?\.?", s)
        if m:
            host = re.sub(r"^https?://([^/:#]+).*$", r"\1", m.group("url") or "")
            return tag if not m.group("url") or host in _LICENSE_HOSTS and "nc" not in re.split(r"[/\-]", m.group("url")) else None
    return None


def _copyleft(tag) -> bool:
    return str(tag or "").lower() in ("agpl-3.0", "gpl-3.0", "gpl-2.0", "lgpl-3.0", "lgpl-2.1")


def effective_license(tag, stamp=None, cut: bool = False) -> tuple:
    """Repository tag and notice inside the file → (license to record or None, kind of notice: None · "copyleft" · "unclear"). cut = the notice was too long to read entirely.
    - If either side is copyleft, copyleft (record the file's notice if it is copyleft, otherwise the tag). Tags are read as wording too ('gpl' · 'GPL-3.0-only')
    - If the file has a notice that cannot be recognized or could not be read entirely, 'unclear' whatever the tag — the two may disagree (tag mit while the file says CC-BY-NC)
    - Only when a permissive license is clear (tag permissive and the file's notice absent or permissive · no tag and the file's notice permissive) does it proceed without a notice"""
    tag = (str(tag).strip().lower() or None) if isinstance(tag, str) else None
    has = bool(str(stamp or "").strip())
    st = stamp_tag(stamp) if has else None
    if _copyleft(st):
        return st, "copyleft"
    if _copyleft(tag) or _copyleft(stamp_tag(tag)):
        return (tag if _copyleft(tag) else stamp_tag(tag)), "copyleft"
    allowed = lambda t: device.LICENSE_TABLE.get(t or "", ("unknown", []))[0] == "allowed"       # noqa: E731
    if has and (st is None or cut):
        return None, "unclear"
    if tag is None:
        return (st, None) if allowed(st) else (st, "unclear")
    if allowed(tag):
        return tag, None
    return tag, "unclear"


def _is_uri(u: str) -> bool:
    """Whether the URL is one the plan contract (contracts/v0) accepts — URLs given as evidence go through that same check (if a URL that fails it got in, every plan for that model would die in the contract check)"""
    if not isinstance(u, str) or not u.isascii() or len(u) > 300 or not re.fullmatch(_URL, u):
        return False
    try:
        from . import contract
        return bool(contract._load()[2].conforms(u, "uri"))
    except Exception:                                                    # noqa: BLE001 — if the validator cannot be used, do not include it
        return False


def license_notice(tag, stamp=None, cut: bool = False, repo: bool = True, target: dict | None = None) -> dict | None:
    """Notice to show and get confirmed at install time — when it is copyleft or the license is unclear. None if not needed.
    repo: whether the model came from a repository — for a file on the server PC (no repository), it writes 'no repository' and also says when the file has no notice inside.
    target: the file this notice refers to — {sha256} for a server PC file, {hf_id, revision, file} for Hugging Face. A confirmation must match this too (_ack).
    User principle: do not block — inform, get confirmation, responsibility rests with the user.
    Confirmations are bound to the kind of notice (consent_key): a confirmation given to an 'unclear' notice does not stand in for a copyleft notice — so no one ends up agreeing to text they never saw."""
    lic, kind = effective_license(tag, stamp, cut)
    if kind is None:
        return None
    tag_s = (str(tag).strip().lower()[:80] if isinstance(tag, str) and tag.strip() else None)
    shown = (i18n.Msg("model.notice.repo_tag", tag=str(tag_s)) if tag_s else i18n.Msg("model.notice.repo_none") if repo
             else i18n.Msg("model.notice.no_repo"))
    seen = re.sub(r"[\x00-\x1f\x7f]", " ", str(stamp or ""))[:160].strip()
    if seen:
        shown = i18n.joined([shown, i18n.Msg("model.notice.file_tag", seen=str(seen))], ", ")
    elif not repo:                                                    # the file is all the evidence there is — say that it is missing there too
        shown = i18n.joined([shown, i18n.Msg("model.notice.file_none")], ", ")
    body = i18n.Msg("model.notice.body_copyleft" if kind == "copyleft" else "model.notice.body_unclear")
    return {"version": NOTICE_VERSION, "kind": kind, "consent_key": f"license_notice_{kind}", "license": lic or "unknown",
            "file_license": (str(stamp)[:200] if str(stamp or "").strip() else None), **({"target": dict(target)} if target else {}),
            "text": i18n.Msg("model.notice.text", shown=shown, body=body)}       # text the user reads and confirms — goes out in the requested language (the original is the same text · the version NOTICE_VERSION is the same too)


def _confirm_notice(notice: dict, consent=None):
    """Message of the error that stops the installation to get a notice confirmed — notice text + the field to confirm in. If that field held the old-style true (an older app), it says to update the app to the new version —
    an old app shows this message as-is, and confirming again sends the same true, so it would never end"""
    legacy = isinstance(consent, dict) and consent.get(notice["consent_key"]) is True
    return i18n.Msg("model.notice.legacy_true" if legacy else "model.notice.confirm", notice=notice["text"], key=str(notice["consent_key"]))


def _ack(notice: dict | None, consent) -> dict | None:
    """Confirmation given to a notice → the record to keep in the registry (an empty record if there is no notice), None if not confirmed. Confirmations are bound to the kind of notice (consent_key).
    The value is a bound confirmation {version, target, text_sha256} or a list of them — at least one must match the version · target (file) and the SHA-256 of the text shown (details.notice.text — UTF-8).
    If one installation showed the notice twice, before and after download (tag only · including the notice inside the file), both are sent as a list — each gate finds the one matching its own notice.
    The server renders the notice again per language to compare, and records the language that produced the text (the first language in the order — languages without a translation get the English text).
    The old-style true is not accepted (the app sends bound confirmations). bound=false records already in the registry are kept as they are."""
    if notice is None:
        return {}
    v = consent.get(notice["consent_key"]) if isinstance(consent, dict) else None
    base = {"version": notice["version"], "kind": notice["kind"]}
    shown = None
    for a in (v if isinstance(v, list) else [v]):
        if not isinstance(a, dict) or a.get("version") != notice["version"] or a.get("target") != notice.get("target"):
            continue
        digest = a.get("text_sha256")
        if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-fA-F]{64}", digest)):
            continue
        if shown is None:                                                # fingerprint of the text → the language that produced it (rendered only once)
            shown = {}
            for lg in i18n.LANGS:
                shown.setdefault(hashlib.sha256(i18n.text_of(notice["text"], lg).encode("utf-8")).hexdigest(), lg)
        lg = shown.get(digest.lower())
        if lg:
            return {**base, "bound": True, "lang": lg, "text_sha256": digest.lower(), **({"target": notice["target"]} if notice.get("target") else {})}
    return None


def license_entry(r: dict, msgs: bool = False) -> dict:
    """msgs: obligations · basis explanations as sentences (Msg) (when putting them in a plan) — otherwise the original text, as now. Tags · notices inside files are values (not translated)."""
    tag = (r.get("license") or "unknown").lower()
    use = device.LICENSE_TABLE.get(tag, ("unknown", []))[0]
    obligations = device.obligations(tag, msgs)
    if is_onnx(r):
        stamp = ((r.get("onnx") or {}).get("meta") or {}).get("license")
        ev = []
        if r.get("hf_id"):
            ev.append({"url": f"https://huggingface.co/{r['hf_id']}", "source_revision": r["revision"],
                       "description": device._text(i18n.joined([i18n.Msg("license.evidence.hf_card_tag", tag=str(r['license_tag'])) if r.get("license_tag")
                                                                else i18n.Msg("license.evidence.hf_card_no_tag"),
                                                                *([" · ", i18n.Msg("license.evidence.file_stamp", stamp=str(stamp)[:200])] if stamp else []),
                                                                " ", i18n.Msg("license.evidence.not_legal_advice")], ""), msgs)})
        else:
            url = re.search(r"(?<![^\s(\[<])https?://[^\s<>\"']+", str(stamp or ""))     # starting after a space · bracket and running up to a space — only when the whole chunk is a URL
            u = url.group(0).rstrip(").,;]>") if url else ""                  # strip the tail of a URL wrapped in brackets · punctuation ('(https://…)')
            if u and _is_uri(u):                                          # only URLs that pass the contract's uri check are given as evidence — otherwise no evidence (unknown)
                ev.append({"url": u, "description": device._text(i18n.Msg("license.evidence.file_says", stamp=str(stamp)[:200]), msgs)})
        known = bool(r.get("license")) and bool(ev)                    # with no URL to cite as evidence, leave it 'unknown' (contract: no judgment without evidence)
        return {"card_id": r["card_id"], "license": tag, "commercial_use": use if known else "unknown", "obligations": obligations if known else [], "evidence": ev,
                **({"checked_at": r["installed_at"]} if r.get("installed_at") else {})}
    ev = [{"url": f"https://huggingface.co/{r['hf_id']}", "source_revision": r["revision"],
           "description": device._text(i18n.joined([i18n.Msg("license.evidence.hf_card_tag", tag=str(tag)) if r.get("license")
                                                    else i18n.Msg("license.evidence.hf_card_no_tag_unknown"), " ", i18n.Msg("license.evidence.not_legal_advice")], ""), msgs)}]
    return {"card_id": r["card_id"], "license": tag, "commercial_use": use if r.get("license") else "unknown", "obligations": obligations, "evidence": ev,
            **({"checked_at": r["installed_at"]} if r.get("installed_at") else {})}


def pick_onnx(files: dict, want: str | None = None) -> tuple:
    """The repository's .onnx files {name: size} → (chosen file or None, candidate list). None if it cannot be narrowed to one — the user picks with file."""
    from . import onnx_det
    def safe(f) -> bool:                                               # only plain relative paths inside the repository — names that point outside are not candidates
        parts = str(f).split("/")
        return isinstance(f, str) and 0 < len(f) <= 400 and not f.startswith("/") and "\\" not in f and "\0" not in f and all(x not in ("", ".", "..") for x in parts)
    cands = sorted(f for f, n in files.items() if safe(f) and f.lower().endswith(".onnx") and 0 < int(n or 0) <= onnx_det.MAX_BYTES)
    if want is not None:
        return (want if want in cands else None), cands
    plain = [f for f in cands if not ONNX_VARIANT.search(f)] or cands
    if len(plain) > 1:                                                 # if there is only one in the top folder, that one (over copies inside training-record folders); otherwise, if only one has a common name, that one
        top = [f for f in plain if "/" not in f]
        named = [f for f in plain if f.rsplit("/", 1)[-1].lower() in ("best.onnx", "model.onnx")]
        plain = top if len(top) == 1 else named if len(named) == 1 else plain
    return (plain[0] if len(plain) == 1 else None), cands


def export_hint(pt_files: list, library: str | None = None) -> dict:
    """Guidance attached to models that only have .pt: this program does not open .pt. If the user exports ONNX with the tool that made the model, that file can be registered.
    A command example is attached only when the repository states it was made with that tool (ultralytics) — so a command that does not fit another tool's .pt is not shown. The sentences are rendered in the requested language."""
    return i18n.resolve(_export_hint(pt_files, library))


def _export_hint(pt_files: list, library: str | None = None) -> dict:
    """Inner part of export_hint — keeps the sentences as IDs with values (i18n.Msg) (they ride on the candidate card and also go into error details · the command log). The example command is not translated."""
    f = re.sub(r"[^A-Za-z0-9._\-]", "_", (pt_files[0].rsplit("/", 1)[-1] if pt_files else "model.pt"))[:80]
    tool = (library or "").lower() == "ultralytics"
    out = {"what": i18n.Msg("model.export_hint.what"), "caution": i18n.Msg("model.export_hint.caution_ultralytics" if tool else "model.export_hint.caution")}
    if tool:
        out["example"] = f"ULTRALYTICS_SAFE_LOAD=true yolo export model={f} format=onnx"
    return out


def _inspect(hf_id: str) -> dict:
    """One HF repository → a candidate card (reads the configuration files to see the architecture · labels · format — downloads only small files).
    The card's guidance (why_not · onnx.check · export_hint) is sentences (i18n.Msg) — the side that sends it out (search · error details) renders it in the requested language."""
    from huggingface_hub import HfApi, hf_hub_download
    info = HfApi().model_info(hf_id, files_metadata=True)
    files = {s.rfilename: (s.size or 0) for s in (info.siblings or [])}
    lic = next((t.split(":", 1)[1] for t in (info.tags or []) if t.startswith("license:")), None)
    cfg = {}
    if "config.json" in files:
        try:
            cfg = json.loads(Path(hf_hub_download(hf_id, "config.json", revision=info.sha)).read_text(encoding="utf-8"))
        except Exception:                                                # noqa: BLE001
            cfg = {}
    mtype = cfg.get("model_type")
    labels = [str(v) for _, v in sorted((cfg.get("id2label") or {}).items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)]
    has_st = "model.safetensors" in files
    unsafe = sorted(f for f in files if f.lower().endswith(UNSAFE_EXT))
    why, onnx = None, None
    picked, onnx_files = pick_onnx(files) if mtype not in TRANSFORMERS_DET else (None, [])      # detection architectures with a transformers configuration have a different output form even if there is an .onnx
    if onnx_files:                                                     # YOLO-style ONNX candidate — whether the form fits is known only after downloading and checking (onnx_det)
        onnx = {"file": picked, "files": [{"file": f, "mb": round(files[f] / 1e6, 1)} for f in onnx_files[:12]], "more_files": max(0, len(onnx_files) - 12),
                "check": i18n.Msg("model.onnx.check_after_download")}
    elif (info.library_name or "") == "ultralytics" or (not cfg and any(f.endswith(".pt") for f in files)):
        why = i18n.Msg("model.why_not.pt_only" if unsafe else "model.why_not.no_runnable_weights")
    elif mtype in KNOWN_ISSUES:
        why = KNOWN_ISSUES[mtype]
    elif mtype not in RUNNABLE_TYPES:
        why = i18n.Msg("model.why_not.no_block_for_type", model_type=str(mtype) if mtype else i18n.Msg("model.type_unknown"), runnable=", ".join(sorted(RUNNABLE_TYPES)))
    elif not has_st:
        why = i18n.Msg("model.why_not.no_safetensors_unsafe", file=str(unsafe[0])) if unsafe else i18n.Msg("model.why_not.no_safetensors")
    elif "preprocessor_config.json" not in files:
        why = i18n.Msg("model.why_not.no_preprocessor")
    else:
        try:
            pre = json.loads(Path(hf_hub_download(hf_id, "preprocessor_config.json", revision=info.sha)).read_text(encoding="utf-8"))
        except Exception:                                                # noqa: BLE001
            pre = {}
        if not pre.get("image_processor_type"):                        # old format (only feature_extractor_type) — current transformers could not read it (measured with a YOLOS pothole model)
            why = i18n.Msg("model.why_not.old_preprocessor")
    use = device.LICENSE_TABLE.get((lic or "").lower(), ("unknown", []))[0] if lic else "unknown"
    card = {"card_id": f"hf:{hf_id}", "source": "hf", "hf_id": hf_id, "url": f"https://huggingface.co/{hf_id}", "revision": info.sha,
            "downloads": int(info.downloads or 0), "last_modified": str(info.last_modified)[:10] if info.last_modified else None,
            "license": lic, "commercial_use": use, "model_type": mtype, "labels": labels,
            "generic_labels": bool(labels) and all(re.fullmatch(r"(label|class)[_ ]?\d+|background|n/?a", lb.lower()) for lb in labels) or not labels,
            "weights_mb": round(files.get("model.safetensors", 0) / 1e6, 1) if has_st else None, "format": "safetensors" if has_st else ("onnx" if any(f.endswith(".onnx") for f in files) else "pt" if unsafe else "unknown"),
            "unsafe_files": unsafe[:5], "runnable": why is None, "why_not": why}
    if onnx is not None:
        card.update(format="onnx", runtime=ONNX_RUNTIME, model_type=mtype or "yolo-onnx", onnx=onnx, labels=[], generic_labels=False,
                    weights_mb=round(files[picked] / 1e6, 1) if picked else None, _files=files)
        notice = license_notice(lic, target={"hf_id": hf_id, "revision": info.sha, "file": picked} if picked else None)   # if the repository tag is copyleft, get confirmation before download. Anything else (unknown · other) asks only once, after also checking the
        if notice and notice["kind"] == "copyleft":                    # notice inside the file — so the two notices are not confirmed separately
            card["license_notice"] = notice
        elif notice:
            card["license_notice_after_download"] = True
    elif why is None:                                                  # transformers configuration: the notice inside the files is not read — ask before download based on the repository tag (both copyleft · unknown)
        notice = license_notice(lic, target={"hf_id": hf_id, "revision": info.sha, "file": "model.safetensors"})
        if notice:
            card["license_notice"] = notice
    elif why and unsafe and any(f.lower().endswith(".pt") for f in unsafe):
        card["export_hint"] = _export_hint([f for f in unsafe if f.lower().endswith(".pt")], info.library_name)
    return card


def search(concept: str, limit: int = 12) -> dict:
    """Search Hugging Face for detection models by target name → candidates (usable ones first). Installs nothing."""
    q = norm_concept(concept)
    if not CONCEPT_RE.fullmatch(q):
        raise LibraryError("bad_request", i18n.Msg("model.search.concept_not_english"), 400)     # the same message as the other sources (model_sources)
    try:
        from huggingface_hub import HfApi
        ids = [m.id for m in HfApi().list_models(search=q, pipeline_tag="object-detection", sort="downloads", limit=max(1, min(int(limit), 30)))]
    except Exception as e:                                              # noqa: BLE001
        raise LibraryError("search_failed", i18n.clip(i18n.Msg("model.search.hf_failed", error=f"{type(e).__name__}: {e}"), 300), 502) from e
    cands, errors = [], 0
    have = {r["card_id"] for r in _load()}
    for mid in ids:
        try:
            c = _inspect(mid)
        except Exception:                                                # noqa: BLE001
            errors += 1
            continue
        c.pop("_files", None)
        if c["runnable"] and c.get("runtime") == ONNX_RUNTIME:           # class names are inside the file — known only after downloading and checking
            c["label_map_suggestion"], c["label_map_basis"] = None, i18n.Msg("model.label_map.decided_at_install")
        elif c["runnable"]:                                             # with generic-name labels, every label (except background) is taken as a target to find — a guess
            real = [lb for lb in c["labels"] if lb.lower() not in ("background", "n/a")] or ["LABEL_0"]
            c["label_map_suggestion"] = ({lb: q for lb in real} if c["generic_labels"] else {lb: norm_concept(lb) for lb in real if norm_concept(lb) == q})
            c["label_map_basis"] = i18n.Msg("model.label_map.guessed" if c["generic_labels"] else "model.label_map.from_class_names")
            if not c["label_map_suggestion"]:
                c.update(runnable=False, why_not=i18n.Msg("model.why_not.concept_not_in_classes", classes=", ".join(c['labels'][:6]), concept=str(q)))
        c["installed"] = c["card_id"] in have
        cands.append(c)
    cands.sort(key=lambda c: (not c["runnable"], -c["downloads"]))
    return i18n.resolve({"concept": q, "source": "hf", "candidates": cands, "inspect_errors": errors,       # render the candidates' guidance sentences in the requested language
                         "policy": i18n.Msg("model.search.policy"), "other_sources": i18n.Msg("model.search.other_sources")})


def _check_label_map(label_map) -> None:
    if label_map is None:
        return
    if not isinstance(label_map, dict) or not label_map or len(label_map) > 2000 or not all(isinstance(k, str) and isinstance(v, str) for k, v in label_map.items()):
        raise LibraryError("bad_label_map", i18n.Msg("model.label_map.shape"), 400)


def _canon(name) -> str:
    """Form for comparing class names · target names: lower case, underscores · hyphens → spaces, plural s stripped ('License_Plate' ↔ 'license plate')"""
    return norm_concept(re.sub(r"[\s_\-]+", " ", str(name or "")))


def _generic(names: list) -> bool:
    return bool(names) and all(re.fullmatch(r"(label|class|cls|c)?[_ \-]?\d+", str(n).lower()) for n in names)


def _onnx_label_map(names: list, q: str, label_map: dict | None) -> tuple:
    """Class names inside the file and the target name to find → (label_map, basis). If no name matches, LibraryError(bad_label_map) carrying the class list."""
    if label_map:
        lm = {str(k): norm_concept(v) for k, v in label_map.items()}
        bad = [k for k in lm if k not in names]
        if bad or not all(CONCEPT_RE.fullmatch(v) for v in lm.values()):
            raise LibraryError("bad_label_map", i18n.Msg("model.label_map.bad", detail=str(bad or list(lm.values()))), 400, details={"labels": names[:200]})
        if q not in lm.values():
            raise LibraryError("bad_label_map", i18n.Msg("model.label_map.no_target", concept=str(q)), 400, details={"labels": names[:200]})
        return lm, "user_given"
    lm = {n: norm_concept(_canon(n)) for n in names if CONCEPT_RE.fullmatch(_canon(n) or "")}       # every class that reads as an English common noun is registered under that name
    if _canon(q) in {_canon(v) for v in lm.values()}:
        return {k: (q if _canon(v) == _canon(q) else v) for k, v in lm.items()}, "class_names"
    if len(names) == 1:                                                # with only one class, it is taken to be the target to find — a guess
        return {names[0]: q}, "single_class"
    raise LibraryError("bad_label_map", i18n.Msg("model.label_map.concept_missing_numbered" if _generic(names) else "model.label_map.concept_missing", concept=str(q)),
                       400, details={"labels": names[:200], "generic_labels": _generic(names)})


def _take_copy(src: Path) -> tuple:
    """**Copy** the received file to the storage location under a temporary name while computing its fingerprint (SHA-256) → (copy location, fingerprint, size).
    Checking and registering use this copy — even if the original changes after the check (including links pointing at the same file), what gets registered is exactly the content that was checked."""
    import hashlib
    import time
    from . import onnx_det
    d = onnx_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    tmp = d / f".incoming.{os.getpid()}.{time.time_ns()}.onnx"
    h, n = hashlib.sha256(), 0
    try:
        with open(src, "rb") as fi, open(tmp, "wb") as fo:
            for part in iter(lambda: fi.read(1 << 20), b""):
                n += len(part)
                if n > onnx_det.MAX_BYTES:
                    raise LibraryError("model_too_large", i18n.Msg("model.file_too_large", max_mb=f"{onnx_det.MAX_BYTES // 2 ** 20}"), 409)
                h.update(part)
                fo.write(part)
    except LibraryError:
        tmp.unlink(missing_ok=True)
        raise
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise LibraryError("model_not_found", i18n.Msg("model.file_unreadable", error=type(e).__name__), 404) from e
    return tmp, h.hexdigest(), n


def _register_onnx(src: Path, base: dict, q: str, label_map: dict | None, labels: list | None, score_min, consent: dict | None, tag, progress=None) -> dict:
    """One ONNX file: make a copy → check the copy → confirm the notice → class mapping → store under the fingerprint name → register.
    base = fields that differ by origin (card_id · source · hf_id · revision · name · file). Whichever stage it stops at, the copy is deleted."""
    from . import onnx_det
    sm = ONNX_SCORE_MIN if score_min is None else _score(score_min)
    if progress is not None:
        progress.update(phase="checking", cancellable=False)
    tmp, sha, size = _take_copy(Path(src))
    try:
        try:
            info = onnx_det.check_file(str(tmp), labels)
        except onnx_det.OnnxError as e:
            status = 400 if e.code in ("labels_required", "bad_request") else 404 if e.code == "model_not_found" else 409
            raise LibraryError(e.code, e.msg or e.message, status, details=e.details) from e
        names = info["names"]
        stamp = info.get("license_full") or (info.get("meta") or {}).get("license")     # the full notice is used for classifying (the displayed text is 200 characters — so words hidden toward the end are not missed)
        cut = bool(info.get("license_cut"))
        target = ({"sha256": sha} if base.get("source") == "file"                           # the file the confirmation refers to — the same target as the pre-download notice, so if the text is the same it asks only once
                  else {"hf_id": base.get("hf_id"), "revision": base.get("revision"), "file": base.get("file")})
        notice = license_notice(tag, stamp, cut, repo=base.get("source") != "file", target=target)
        ack = _ack(notice, consent)
        if ack is None:
            raise LibraryError("consent_required", _confirm_notice(notice, consent), 400,
                               details={"consent_key": notice["consent_key"], "notice": notice, "labels": names[:200]})
        lm, basis = _onnx_label_map(names, q, label_map)
        if base.get("source") == "file":
            base = {**base, "card_id": f"file:{sha[:16]}", "revision": sha[:12]}
        lic, _ = effective_license(tag, stamp, cut)
        rec = {**base, "runtime": ONNX_RUNTIME, "model_type": base.get("model_type") or "yolo-onnx", "sha256": sha, "bytes": int(size),
               # record the stricter of the repository tag and the notice inside the file (repositories with tag apache-2.0 whose file says AGPL-3.0 really exist). If they disagree and it cannot be determined, leave it empty — both remain in the evidence
               "license": lic, "license_tag": (str(tag).lower() if tag else None),
               **({"license_ack": {**ack, "file_sha256": sha, "at": device.now()}} if notice else {}),
               "onnx": {"layout": info["layout"], "imgsz": info["imgsz"], "names": names, "names_from": info.get("names_from"), "input": info["input"],
                        "opset": info.get("opset"), "producer": info.get("producer"), "meta": info.get("meta") or {}},
               "label_map": lm, **_basis_fields(basis), "classes": sorted(set(lm.values())), "score_min": sm,
               "weights_mb": round(int(size) / 1e6, 1), "installed_at": device.now(), **_unmeasured_fields()}
        if progress is not None:
            progress.update(phase="registering", cancellable=False)
        with _locked():                                                 # store · register · clean up in one go — so a copy another installation has not recorded yet is not deleted as 'ownerless'
            rows = _load(strict=True)
            prev = next((r for r in rows if r["card_id"] == rec["card_id"]), None)
            dst = onnx_dir() / f"{sha}.onnx"
            os.replace(tmp, dst)
            rows = [r for r in rows if r["card_id"] != rec["card_id"]] + [rec]
            try:
                _save(rows)
            except Exception:
                if not any(r.get("sha256") == sha for r in _load()):
                    dst.unlink(missing_ok=True)
                raise
            _sweep_onnx(rows)
    finally:
        tmp.unlink(missing_ok=True)
    out = _public(rec)
    gone = sorted(set((prev or {}).get("classes") or []) - set(rec["classes"]))
    if gone:                                                            # re-registering the same model removed an earlier target name — old plans made with that name stop at run time (model_changed)
        out["replaced"] = {"classes_removed": gone}
    return out


def _score(v) -> float:
    """Score threshold given at registration — must be a number in 0~1"""
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError) as e:
        raise LibraryError("bad_request", i18n.Msg("model.score_min_range"), 400) from e
    if isinstance(v, bool) or not (0.0 <= f <= 1.0):
        raise LibraryError("bad_request", i18n.Msg("model.score_min_range"), 400)
    return f


def install_file(path: str, concept: str, label_map: dict | None = None, score_min: float | None = None, progress=None,
                 consent: dict | None = None, labels: list | None = None) -> dict:
    """Check and register an ONNX file on the server PC (one the user exported themselves). Downloads nothing. The file is copied to the storage location (the original is left as it is)."""
    q = norm_concept(concept)
    if not CONCEPT_RE.fullmatch(q):
        raise LibraryError("bad_request", i18n.Msg("model.concept_english"), 400)
    _check_label_map(label_map)
    if not isinstance(path, str) or not path or "\0" in path or len(path) > 4096:
        raise LibraryError("bad_path", i18n.Msg("model.path_not_absolute"), 400)
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        raise LibraryError("bad_path", i18n.Msg("model.path_not_absolute"), 400)
    if p.suffix.lower() != ".onnx":                                     # judged by the name the user gave — not by the name at the end of the link (blobs/<fingerprint> in the HF cache)
        raise LibraryError("format_not_supported", i18n.Msg("onnx.only_onnx"), 409)
    name = p.name[:120]
    try:
        p = p.resolve()
        ok = p.is_file()
    except (OSError, ValueError, RuntimeError):
        ok = False
    if not ok:
        raise LibraryError("model_not_found", i18n.Msg("model.file_not_on_server"), 404)
    return _register_onnx(p, {"card_id": "file:", "source": "file", "name": name, "revision": ""}, q, label_map, labels, score_min, consent, None, progress)


def install(card_id: str, concept: str, label_map: dict | None = None, score_min: float | None = None, progress=None,
            consent: dict | None = None, file: str | None = None, labels: list | None = None, expected_format: str | None = None) -> dict:
    """Download and register one candidate. label_map = {model label: target name}.
    For the transformers format only the configuration files + safetensors, for an ONNX candidate only that one file, are downloaded, checked, then registered (file = the one chosen when the repository has several .onnx files,
    labels = list of names when the file has no class names, consent.<the notice's consent_key> = confirmation bound to that license notice,
    expected_format = the format of the search card the user saw — if the current version's format differs, the other format is not downloaded: format_changed).
    The notice is asked about: for the transformers format, before download based on the repository tag; for ONNX, before download if the tag is copyleft · otherwise after also checking the notice inside the file."""
    if not str(card_id).startswith("hf:"):
        raise LibraryError("source_not_supported", i18n.Msg("model.source_not_supported"), 400)
    q = norm_concept(concept)
    if not CONCEPT_RE.fullmatch(q):
        raise LibraryError("bad_request", i18n.Msg("model.concept_english"), 400)
    _check_label_map(label_map)
    if score_min is not None:
        score_min = _score(score_min)
    if expected_format is not None and not (isinstance(expected_format, str) and expected_format in INSTALL_FORMATS):   # only exactly the card's format —
        raise LibraryError("bad_request", i18n.Msg("model.expected_format_value"), 400)                                # before calling the hub
    hf_id = card_id[3:]
    try:
        c = _inspect(hf_id)
    except Exception as e:                                              # noqa: BLE001
        raise LibraryError("model_not_found", i18n.source_clip(i18n.Msg("model.info_unreadable", error=f"{type(e).__name__}: {e}"[:300]), 300), 404) from e
    files = c.pop("_files", None) or {}
    if not c["runnable"]:
        raise LibraryError("format_not_supported", c["why_not"], 409, details={"card": c})
    if expected_format is not None:                                     # the format of the card the user saw differs from the current version's (changed after the search — in either direction) — a different format
        if c.get("format") != expected_format:                          # is not downloaded silently. When the field is present, it decides instead of the name rule below
            raise LibraryError("format_changed", i18n.Msg("model.format_changed" if expected_format == "onnx" else "model.format_changed_now_onnx"), 409,
                               details={"format": c.get("format"), "revision": c.get("revision"), "expected_format": expected_format})
    elif file is not None and str(file).lower().endswith(".onnx") and c.get("runtime") != ONNX_RUNTIME:   # the request names an ONNX file but the current version is not ONNX (the format
                                                                        # changed after the search) — instead of the file the user saw,
        raise LibraryError("format_changed", i18n.Msg("model.format_changed"), 409,   # a different format is not downloaded silently
                           details={"format": c.get("format"), "revision": c.get("revision")})
    from . import downloads
    if c.get("runtime") == ONNX_RUNTIME:
        picked, cands = pick_onnx(files, file) if file else (c["onnx"]["file"], [x["file"] for x in c["onnx"]["files"]])
        if not picked:                                                 # even if the chosen file is not in the current version (renamed after the search), ask to choose again — the app shows the file picker again
            raise LibraryError("file_required",                             # the list is the first 12 — also gives the count of the rest and the current default file (that default file may be outside the list)
                               i18n.Msg("model.onnx_file_required" if not file else "model.onnx_file_not_in_repo"),
                               400, details={"files": c["onnx"]["files"], "more_files": int(c["onnx"].get("more_files") or 0),
                                             "default_file": c["onnx"].get("file")})
        notice = (license_notice(c["license"], target={"hf_id": hf_id, "revision": c["revision"], "file": picked})   # if the repository tag is copyleft, get confirmation before download (anything else
                  if c.get("license_notice") else None)                  # after also checking the notice inside the file) — bound to the chosen file (the candidate's notice is for the default file)
        if _ack(notice, consent) is None:
            raise LibraryError("consent_required", _confirm_notice(notice, consent), 400,
                               details={"consent_key": notice["consent_key"], "notice": notice})
        import glob
        try:                                                            # do not read the file name as a pattern — with [ ] · * in the name, other files got selected
            snap = downloads.hf_snapshot(hf_id, [glob.escape(picked)], revision=c["revision"], progress=progress)
        except downloads.Cancelled:
            raise
        except downloads.DownloadError as e:
            raise LibraryError("download_failed", e.msg or e.message, 502) from e
        except Exception as e:                                          # noqa: BLE001
            raise LibraryError("download_failed", i18n.source_clip(i18n.Msg("download.failed", error=f"{type(e).__name__}: {e}"[:300]), 300), 502) from e
        src = Path(snap) / picked
        try:
            inside = src.resolve().is_relative_to(Path(snap).resolve().parent.parent) and src.is_file()     # files in the snapshot are links to blobs in the same repository's cache
        except (OSError, ValueError):
            inside = False
        if not inside:
            raise LibraryError("download_failed", i18n.Msg("download.file_missing"), 502)
        return _register_onnx(src, {"card_id": card_id, "source": "hf", "hf_id": hf_id, "revision": c["revision"], "name": hf_id, "file": picked,
                                    "model_type": c.get("model_type")}, q, label_map, labels, score_min, consent, c["license"], progress)
    real = [lb for lb in c["labels"] if lb.lower() not in ("background", "n/a")] or ["LABEL_0"]
    lm = {str(k): norm_concept(v) for k, v in (label_map or {}).items()} or ({lb: q for lb in real} if c["generic_labels"] else {lb: norm_concept(lb) for lb in real})
    bad = [k for k in lm if k not in c["labels"] and not (not c["labels"] and re.fullmatch(r"LABEL_\d+", k))]
    if bad or not all(CONCEPT_RE.fullmatch(v) for v in lm.values()):
        raise LibraryError("bad_label_map", i18n.Msg("model.label_map.bad", detail=str(bad or list(lm.values()))), 400, details={"labels": c["labels"]})
    if q not in lm.values():
        raise LibraryError("bad_label_map", i18n.Msg("model.label_map.no_target", concept=str(q)), 400, details={"labels": c["labels"]})
    notice = license_notice(c["license"], target={"hf_id": hf_id, "revision": c["revision"], "file": "model.safetensors"})   # the notice inside the files is not read —
    ack = _ack(notice, consent)                                         # ask before download based on the repository tag (the same text · target as the candidate card's notice)
    if ack is None:
        raise LibraryError("consent_required", _confirm_notice(notice, consent), 400, details={"consent_key": notice["consent_key"], "notice": notice})
    try:                                                                # progress · cancellation are handled by downloads (child process — stops immediately on cancel)
        downloads.hf_snapshot(hf_id, ["config.json", "preprocessor_config.json", "model.safetensors"], revision=c["revision"], progress=progress)
    except downloads.Cancelled:
        raise
    except downloads.DownloadError as e:
        raise LibraryError("download_failed", e.msg or e.message, 502) from e
    except Exception as e:                                              # noqa: BLE001
        raise LibraryError("download_failed", i18n.source_clip(i18n.Msg("download.failed", error=f"{type(e).__name__}: {e}"[:300]), 300), 502) from e
    if progress is not None:
        progress.update(phase="registering", cancellable=False)
    rec = {"card_id": card_id, "source": "hf", "hf_id": hf_id, "revision": c["revision"], "model_type": c["model_type"], "license": c["license"],
           "label_map": lm, **_basis_fields("user_given" if label_map else ("guess" if c["generic_labels"] else "class_names")),
           "classes": sorted(set(lm.values())), "score_min": float(score_min) if score_min is not None else DEFAULT_SCORE_MIN,
           "weights_mb": c["weights_mb"], "installed_at": device.now(), **_unmeasured_fields(),
           **({"license_ack": {**ack, "at": device.now()}} if notice else {})}
    with _locked():                                                     # read-modify-write in one go (even with the server · CLI using it together)
        rows = [r for r in _load(strict=True) if r["card_id"] != card_id] + [rec]
        _save(rows)
        _sweep_onnx(rows)                                               # if the same card was previously registered as ONNX, clear away that copy
    return _public(rec)


def remove(card_id: str) -> dict:
    """Delete a registration (downloaded files stay in the HF cache — they may be used elsewhere). For ONNX, the stored copy is deleted too."""
    with _locked():                                                     # inside the same lock, so the registry does not break even if it overlaps an installation
        rows = _load(strict=True)
        if not any(r["card_id"] == card_id for r in rows):
            raise LibraryError("model_not_found", i18n.Msg("model.not_registered", card_id=str(card_id)), 404)
        left = [r for r in rows if r["card_id"] != card_id]
        _save(left)
        _sweep_onnx(left)                                               # the stored copy (the user's original · files in the HF cache are not touched)
    return {"removed": card_id}
