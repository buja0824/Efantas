"""Real-person identification — finds, in photos · videos, the same person as the face in a reference photo the user supplied.

Safeguards (terms appendix A):
- Off by default. Turning it on requires consent to the terms version (again when the version changes). Live (camera · screen sessions) is turned on separately.
- References are only photos the user supplied, with a mandatory source note. The original photo is not kept — only the face crop (112×112) and the feature vector.
- Processing happens only on this PC. Face images · features are never put into responses · logs · outbound transfers (responses carry only anonymous IDs and numbers).
- In result evidence images, faces that are not the target are blurred by default (turning that off needs consent — the face blur classes are in face_blur.py). There is an option to blur the target face too.
  A copy with all faces blurred is kept as well, for external tools.
- References · identification run results past the retention period (default 7 days) are deleted.
- The audit log cannot be turned off: consent time · terms version, when · with which reference · which input was searched. No images · features · labels are written.
- Turning it off deletes all references and features (the audit log stays).
Collecting person photos from the internet is identity_collect.py — with its own switch (collect_enabled, off by default) and consent (typing a confirmation phrase).
The switch (person_phrases_enabled, off by default) for free-phrase conditions about people (picking people with words outside the vocabulary) also lives in this store —
it is a different feature from face identification, so it is independent of the person identification switch (it can be turned on without identification, and turning identification off does not turn it off). It uses the same gate (loopback + admin token) · consent · audit log.

Face models: OpenCV YuNet (face detection, MIT) + SFace (face features, Apache-2.0) — ONNX files from opencv_zoo, run on the CPU with cv2.FaceDetectorYN / FaceRecognizerSF.
The SFace card does not disclose its training data — the license is shown as on the card, and the training data source is written as 'unknown'.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import threading
import time
from pathlib import Path

import numpy as np

from . import face_blur, i18n, langdata
from .identity_terms import TERMS_VERSION, TYPED_CONFIRM, TYPED_CONFIRMS   # terms version (of the terms document, identity_terms.TERMS_DOC) — consent is asked again when it changes
RETENTION_DEFAULT, RETENTION_RANGE = 7, (1, 365)
MAX_PERSONS, MAX_REFS = 50, 10
REF_MIN_FACE_PX, REF_MIN_SCORE = 64, 0.8     # reference face: short side 64 px or more (smaller gives weak features), detection score 0.8 or more
FACE_MIN_PX, FACE_MIN_SCORE = 32, 0.7        # faces to search: no verdict for a short side under 32 px (unknown face_too_small)
# verdict thresholds (cosine similarity) — set by measuring the 6,000 LFW pairs with this code (YuNet alignment + SFace). Basis · table: calibration/identity_thresholds.json
TRUE_MIN, FALSE_MAX = 0.42, 0.25
KO = langdata.load("ko", "identity")["texts"]   # Korean texts kept verbatim
# training_data: the English source text of license.face.<kind>.training_data (responses and plans use that sentence). The table stays a literal:
# public_export reads it from the source without importing (source_literal).
MODELS = {
    "detector": {"card_id": "hf:opencv/face_detection_yunet", "hf_id": "opencv/face_detection_yunet", "revision": "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310",
                 "file": "face_detection_yunet_2023mar.onnx", "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
                 "license": "mit", "runtime": "opencv-dnn", "training_data": "WIDER FACE (stated on the card)"},
    "recognizer": {"card_id": "hf:opencv/face_recognition_sface", "hf_id": "opencv/face_recognition_sface", "revision": "3d7082438a6e4551e840c9b2bb60b71e8da4b524",
                   "file": "face_recognition_sface_2021dec.onnx", "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
                   "license": "apache-2.0", "runtime": "opencv-dnn", "training_data": "not on the card (unknown)"},
}
POLICY_TEXT = i18n.Msg("identity.policy_text")                     # policy explanation carried in the status (status.policy) — in the requested language where it goes out


class IdentityError(Exception):
    def __init__(self, code: str, message, status: int = 400, details: dict | None = None):
        self.msg, message = i18n.split(message)                    # text, or an ID with values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


def model_dir() -> Path:
    return Path(os.environ.get("EFANTAS_FACE_MODELS") or Path.home() / ".efantas" / "models" / "face")   # same place as the OCR models (~/.efantas/models/…)


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


_SHA_CACHE: dict = {}


def models_status() -> dict:
    """Whether the face model files exist and their content hashes equal the pinned values. A hash is not recomputed while (size, modification time) stay the same."""
    d, out, ready = model_dir(), {}, True
    for k, m in MODELS.items():
        p = d / m["file"]
        ok = False
        if p.is_file():
            st = p.stat()
            key = (str(p), st.st_size, st.st_mtime_ns)
            if key not in _SHA_CACHE:
                _SHA_CACHE[key] = _sha256(p)
            ok = _SHA_CACHE[key] == m["sha256"]
        ready = ready and ok
        out[k] = {"card_id": m["card_id"], "revision": m["revision"], "file": m["file"], "path": str(p), "present": p.is_file(), "verified": ok,
                  "license": m["license"], "training_data": i18n.Msg("license.face.detector.training_data" if k == "detector" else "license.face.recognizer.training_data")}
    return {"ready": ready, "dir": str(d), **out}


def install_models(progress=None, only=None) -> dict:
    """Download the two ONNX files from the pinned Hugging Face revision, check their hashes and put them in the model folder (about 39 MB). With only=("detector",), just the face detection model (for face blur, about 0.2 MB).
    With progress, stage · bytes are filled in and cancellation is accepted (downloads — cancellable only while downloading)."""
    from . import downloads
    d = model_dir()
    d.mkdir(parents=True, exist_ok=True)
    todo = [m for k, m in MODELS.items() if (only is None or k in only) and not ((d / m["file"]).is_file() and _sha256(d / m["file"]) == m["sha256"])]
    try:
        if progress is not None:
            progress.update(phase="planning")
        plans = [downloads.plan(m["hf_id"], [m["file"]], m["revision"]) for m in todo]
        if progress is not None:
            progress.update(bytes_total=sum(p["total"] for p in plans), files_total=sum(len(p["files"]) for p in plans), bytes_done=0, files_done=0)
        done = files = 0
        srcs = {}                                                       # do not touch the MODELS table of the module
        for m, pl in zip(todo, plans):
            snap = downloads.hf_snapshot(m["hf_id"], [m["file"]], revision=m["revision"], progress=progress, planned=pl, offset=done, files_offset=files)
            done += pl["total"]
            files += len(pl["files"])
            srcs[m["file"]] = Path(snap) / m["file"]
    except downloads.Cancelled:
        raise
    except downloads.DownloadError as e:
        raise IdentityError("download_failed", e.msg or e.message, 502) from e
    except Exception as e:                                              # noqa: BLE001
        raise IdentityError("download_failed", i18n.source_clip(i18n.Msg("download.failed", error=f"{type(e).__name__}: {e}"[:300]), 300), 502) from e
    if progress is not None:
        progress.update(phase="verifying", cancellable=False)
    for m in todo:
        src, dst = srcs[m["file"]], d / m["file"]
        if _sha256(src) != m["sha256"]:
            raise IdentityError("model_hash_mismatch", i18n.Msg("identity.error.model_hash_mismatch", file=str(m['file'])), 502)
        tmp = dst.with_suffix(".part")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    return models_status()


def calibration() -> dict:
    """Basis on which the verdict thresholds were measured (calibration/identity_thresholds.json) — empty dict if missing"""
    p = Path(__file__).resolve().parent / "calibration" / "identity_thresholds.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        return {}


def model_ref(kind: str = "recognizer") -> dict:
    m = MODELS[kind]
    return {"card_id": m["card_id"], "revision": m["revision"], "runtime": m["runtime"], "artifact_sha256": m["sha256"]}


def license_entries(msgs: bool = False) -> list:
    """Entries for the licenses of a plan — as on the card (the LICENSE file of the repository). The training data source goes into obligations.
    msgs: obligations · basis notes as sentences (Msg) (the plan writes the source text and the IDs separately) — otherwise source text. Model names · training data text live in the language files (license.face.*, same as the text in MODELS)."""
    from . import device
    out = []
    for kind in ("detector", "recognizer"):
        m = MODELS[kind]
        use = device.LICENSE_TABLE.get(m["license"], ("unknown", []))[0]
        extra = [i18n.Msg("license.obligation.face_model", model=i18n.Msg("license.face.detector.name" if kind == "detector" else "license.face.recognizer.name"),
                          training_data=i18n.Msg("license.face.detector.training_data" if kind == "detector" else "license.face.recognizer.training_data"))]
        if kind == "recognizer":                                       # the file license is Apache-2.0, but the card does not disclose the training data —
            use = "unknown"                                            # face datasets often carry non-commercial terms, so commercial use is left as 'needs checking'
            extra.append(i18n.Msg("license.obligation.sface_commercial_unclear"))
        out.append({"card_id": m["card_id"], "license": m["license"], "commercial_use": use,
                    "obligations": list(device.obligations(m["license"], msgs)) + [x if msgs else i18n.source_text(x) for x in extra],
                    "evidence": [{"url": f"https://huggingface.co/{m['hf_id']}", "source_revision": m["revision"],
                                  "description": device._text(i18n.Msg("license.evidence.repo_license_file", license=str(m['license'])), msgs)}]})
    return out


# ── face engine (shared by reference registration in the server · the task runner) ──
class FaceEngine:
    def __init__(self, mdir: Path | None = None, detector_only: bool = False):
        """With detector_only=True, only the face detection model is used (for face blur — the feature model that tells who someone is is not used)."""
        import cv2
        st = models_status() if mdir is None else None
        d = Path(mdir) if mdir else model_dir()
        if st is not None and not (st["detector"]["verified"] if detector_only else st["ready"]):
            raise IdentityError("model_artifact_missing", i18n.Msg("identity.error.models_missing"), 409)
        self.cv2 = cv2
        self.det = cv2.FaceDetectorYN.create(str(d / MODELS["detector"]["file"]), "", (320, 320), 0.6, 0.3, 2000)
        self.rec = None if detector_only else cv2.FaceRecognizerSF.create(str(d / MODELS["recognizer"]["file"]), "")

    def detect(self, img, sides=(1280, 640, 320), score_min: float = 0.6, upscale: bool = False) -> list:
        """→ [{"bbox": [x1,y1,x2,y2], "score", "px" (short side), "row" (15 values for alignment, original coordinates)}] by score.
        YuNet was trained for face sizes of about 10~300 px — for large faces (close-up photos) it also searches a downscaled image and merges.
        upscale: for blur — images with a long side of 1280 or less are also searched at 2x (misses fewer small faces of about 10 px. Measured on 8790: 5 → 7 on a 960×540 evidence image, about 0.2 s more per image)."""
        cv2 = self.cv2
        h, w = img.shape[:2]
        rows, done = [], set()
        for s in [min(1.0, side / max(h, w)) for side in sides] + ([2.0] if upscale and max(h, w) <= 1280 else []):
            if round(s, 4) in done:
                continue
            done.add(round(s, 4))
            im = img if s == 1.0 else cv2.resize(img, (max(16, round(w * s)), max(16, round(h * s))), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
            self.det.setInputSize((im.shape[1], im.shape[0]))
            _, f = self.det.detect(im)
            for r in (f if f is not None else []):
                r = np.asarray(r, np.float32).copy()
                r[:14] /= s
                if r[14] >= score_min and r[2] >= 8 and r[3] >= 8:
                    rows.append(r)
        rows.sort(key=lambda r: -float(r[14]))
        keep = []
        for r in rows:
            b = [float(r[0]), float(r[1]), float(r[0] + r[2]), float(r[1] + r[3])]
            if all(_iou(b, k["_b"]) < 0.4 for k in keep):
                keep.append({"_b": b, "row": r})
        # clipped = the face box touches the image edge (only partly visible) — not used for identification (the alignment is off, so the similarity cannot be trusted). Used for blur.
        return [{"bbox": [max(0, int(round(k["_b"][0]))), max(0, int(round(k["_b"][1]))), min(w, int(round(k["_b"][2]))), min(h, int(round(k["_b"][3])))],
                 "score": round(float(k["row"][14]), 4), "px": int(round(min(k["row"][2], k["row"][3]))), "row": k["row"],
                 "clipped": _clipped(k["_b"], w, h)} for k in keep]

    def aligned(self, img, row):
        return self.rec.alignCrop(img, np.asarray(row, np.float32).reshape(1, -1))

    def embed(self, img, row) -> np.ndarray:
        f = np.asarray(self.rec.feature(self.aligned(img, row)), np.float32).reshape(-1).copy()
        return f / (float(np.linalg.norm(f)) or 1.0)

    def blur(self, img, faces: list, keep: list | tuple = ()) -> int:
        """Blur face boxes (edits the image in place). Faces whose center lies inside a box of keep are left. → number of faces blurred"""
        cv2 = self.cv2
        h, w = img.shape[:2]
        n = 0
        for f in faces:
            x1, y1, x2, y2 = f["bbox"]
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            if any(k[0] <= cx <= k[2] and k[1] <= cy <= k[3] for k in keep):
                continue
            mx, my = (0, 0) if f.get("head") else (int((x2 - x1) * 0.25), int((y2 - y1) * 0.25))   # head areas are already generous
            a, b, c, d = max(0, x1 - mx), max(0, y1 - my), min(w, x2 + mx), min(h, y2 + my)
            if c - a < 2 or d - b < 2:
                continue
            small = cv2.resize(img[b:d, a:c], (max(1, (c - a) // 12) if c - a >= 24 else 2, max(1, (d - b) // 12) if d - b >= 24 else 2), interpolation=cv2.INTER_AREA)
            small = cv2.GaussianBlur(small, (3, 3), 0)
            img[b:d, a:c] = cv2.resize(small, (c - a, d - b), interpolation=cv2.INTER_LINEAR)
            n += 1
        return n


def _clipped(b, w: int, h: int) -> bool:
    """Whether the face box sticks to the image edge — a margin smaller than 8% of the short side of the face (at least 2 px) counts as cut off.
    (Test video: in a scene where the camera pans down, the box of a face cut at the top started at y=2. Whole faces may be discarded, but that side is safer)"""
    m = max(2.0, 0.08 * min(b[2] - b[0], b[3] - b[1]))
    return bool(b[0] < m or b[1] < m or b[2] > w - m or b[3] > h - m)


def head_boxes(person_boxes: list, faces: list) -> list:
    """Head areas (top of the person box) of people whose face was not detected → a list shaped like face boxes. A complement to face blur.
    Face detection misses small faces · profiles · backs of heads (test photo: only 5 faces detected among 11 people) — for those people the head area is covered instead.
    The head height is 0.45 × the box width (close to the head size for both full-body and upper-body boxes) and does not exceed half the box height."""
    out = []
    for x1, y1, x2, y2 in person_boxes:
        w, h = x2 - x1, y2 - y1
        if w < 6 or h < 6:
            continue
        hb = [int(x1 + 0.1 * w), int(y1), int(x2 - 0.1 * w), int(y1 + min(0.5 * h, 0.45 * w))]
        if not any(hb[0] <= (f["bbox"][0] + f["bbox"][2]) / 2 <= hb[2] and y1 - 0.1 * h <= (f["bbox"][1] + f["bbox"][3]) / 2 <= hb[3] + 0.15 * h for f in faces):
            out.append({"bbox": hb, "head": True})
    return out


def _iou(a, b) -> float:
    ix, iy = max(0.0, min(a[2], b[2]) - max(a[0], b[0])), max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / u if u > 0 else 0.0


def face_of(person_bbox, faces: list) -> dict | None:
    """The one face belonging to a person box: the largest of those whose center is within the top 60% of the box. None if there is none"""
    x1, y1, x2, y2 = person_bbox
    lim = y1 + (y2 - y1) * 0.6
    cand = [f for f in faces if x1 <= (f["bbox"][0] + f["bbox"][2]) / 2 <= x2 and y1 <= (f["bbox"][1] + f["bbox"][3]) / 2 <= lim]
    return max(cand, key=lambda f: f["px"], default=None)


def assign_faces(person_boxes: list, faces: list) -> dict:
    """Faces → person boxes (so one face does not go to two people among overlapping people). → {person index: face}
    Each face goes to the person, among the boxes 'whose top 60% contains the face center', whose horizontal center · top is closest to the face center."""
    out = {}
    for f in sorted(faces, key=lambda f: -f["px"]):
        cx, cy = (f["bbox"][0] + f["bbox"][2]) / 2, (f["bbox"][1] + f["bbox"][3]) / 2
        best, bd = None, None
        for i, (x1, y1, x2, y2) in enumerate(person_boxes):
            if i in out or not (x1 <= cx <= x2 and y1 <= cy <= y1 + (y2 - y1) * 0.6):
                continue
            d = abs(cx - (x1 + x2) / 2) / max(1.0, x2 - x1) + abs(cy - (y1 + (y2 - y1) * 0.12)) / max(1.0, y2 - y1)
            if bd is None or d < bd:
                best, bd = i, d
        if best is not None:
            out[best] = f
    return out


SEGMENTS_NOTE_KO = KO["timeline identity note"]   # note on identification spans in the video timeline — the Korean original, which older timelines hold
SEGMENTS_NOTE = SEGMENTS_NOTE_KO if i18n.DEFAULT == i18n.KO else i18n.t("run.timeline.identity_note", lang=i18n.DEFAULT)   # what the worker writes: the server's language
                                                   # (run.timeline.identity_note — service.timeline renders it in the request language)


def judge(sims: list, true_min: float = TRUE_MIN, false_max: float = FALSE_MAX) -> tuple:
    """Similarities of face observations (the best match among the references) → (value, representative similarity, reason code, reason).
    true = 2 or more observations at or above the threshold (if there is only 1 observation, that one). false = all observations below the false threshold. Anything else is unknown.
    The reason is a sentence (forms — the source keeps the original text, other languages get ID and values): the worker process splits it into source text and ID when it outputs the result."""
    if not sims:
        return "unknown", None, "face_not_found", i18n.forms(KO["judge.1"], i18n.Msg("run.reason.face_not_found"))
    s = sorted((float(x) for x in sims), reverse=True)
    hits = sum(1 for x in s if x >= true_min)
    need = min(2, len(s))
    if hits >= need:
        return "true", s[need - 1], "unverified_identity", i18n.forms(
            (f"{KO['judge.2']}{len(s)}{KO['judge.3']}{hits}{KO['judge.4']}{true_min}{KO['judge.5']}{s[0]:.2f}{KO['judge.6']}"),
            i18n.Msg("run.reason.identity_match_unverified", count=str(len(s)), hits=str(hits), true_min=str(true_min), best=f"{s[0]:.2f}"))
    if s[0] < false_max:
        return "false", s[0], None, None
    if hits == 1:
        return "unknown", s[0], "identity_single_observation", i18n.forms(
            f"{KO['judge.7']}{len(s)}{KO['judge.8']}{true_min}{KO['judge.9']}{s[0]:.2f}{KO['judge.10']}",
            i18n.Msg("run.reason.identity_single_observation", count=str(len(s)), true_min=str(true_min), best=f"{s[0]:.2f}"))
    return "unknown", s[0], "identity_unsure", i18n.forms(
        f"{KO['judge.11']}{s[0]:.2f}{KO['judge.12']}{true_min}{KO['judge.13']}{false_max}{KO['judge.14']}",
        i18n.Msg("run.reason.identity_unsure", best=f"{s[0]:.2f}", true_min=str(true_min), false_max=str(false_max)))


# ── settings · references · audit log ──
def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _ts(s: str) -> float:
    import calendar
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


def _rmtree_ok(p: Path) -> bool:
    """Delete a folder → True if nothing remains. Failures are not hidden — deletion counts and 'deleted' responses are counted only from this result.
    If a file sits where the folder should be, that file is deleted. Symbolic links are not followed and count as remaining (also links whose target is gone)."""
    if p.is_file() and not p.is_symlink():
        try:
            p.unlink()
        except OSError:
            pass
    else:
        shutil.rmtree(p, ignore_errors=True)
    try:
        os.lstat(p)
    except FileNotFoundError:
        return True
    except OSError:                                                      # unreadable (permissions of a parent folder, etc.) — counts as remaining
        return False
    return False


class IdentityStore:
    DEFAULTS = {"enabled": False, "realtime_enabled": False, "collect_enabled": False, "collected_realtime_enabled": False,
                "retention_days": RETENTION_DEFAULT, "blur_target": False,
                "consent": None, "realtime_consent": None, "collect_consent": None, "collected_realtime_consent": None,
                "person_phrases_enabled": False, "person_phrases_consent": None,
                # the intent to turn face blur off (face_blur.SWITCH — on means 'do not blur'). Default: blur everything
                **{k: False for k in face_blur.SWITCH.values()}, **{f"{k}_consent": None for k in face_blur.SWITCH.values()}}
    SWITCHES = (("enabled", "identity", "consent", "identity"), ("realtime_enabled", "realtime", "realtime_consent", "identity_realtime"),
                ("collect_enabled", "collect", "collect_consent", "identity_collect"),
                ("collected_realtime_enabled", "collected_realtime", "collected_realtime_consent", "identity_collected_realtime"))   # (setting, consent key, consent record field, audit log name)
    TYPED = ("collect_enabled", "collected_realtime_enabled", "face_unblur_out_identity")    # switches that turn on only after the confirmation phrase is typed too
    # switches not tied to person identification (enabled) — same shape (setting, consent key, consent record field, audit log name). No prerequisite to turn on, and they stay as they are when person identification is turned off.
    INDEPENDENT = (("person_phrases_enabled", "person_phrases", "person_phrases_consent", "person_phrases"),
                   # the intent to turn face blur off — turning on (= not blurring) needs consent, turning off (= blurring again) is always allowed. When the terms version changes, on hold (blurs again)
                   *((k, face_blur.CONSENT_KEY[k], f"{k}_consent", k) for k in face_blur.SWITCH.values()))
    # the switch directly above — it must be in effect for this one to be turned on and for its intent to take effect. The only switch above live identification with collected references is live identification (whether collected references are actually used is decided by references_for)
    PREREQ = {"realtime_enabled": ("enabled",), "collect_enabled": ("enabled",), "collected_realtime_enabled": ("realtime_enabled",)}
    # collected_realtime_enabled: whether references collected from the internet are used for live (camera · screen) identification. If off, live uses only references added directly (the option
    # serves purposes like checking media appearances of public figures · finding missing persons, and it turns on only with separate consent). Live identification must be on for it to be turned on.

    def __init__(self, root: Path):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.elock = threading.Lock()            # the face engine (cv2 DNN) runs one thread at a time — shared by reference registration and collection
        self._engine = None
        # things past the retention period that could not be deleted (as of the last cleanup — after a server restart the startup cleanup recounts): persons · identification runs · collection (filled by the collector) ·
        # cleanup steps that could not finish (errors — filled by service._identity_purge via note_cleanup_errors) · kinds of fragments left even after deleting again (fragments — keys of cleanup_incomplete)
        self._overdue = {"persons": set(), "runs": set(), "collections": set(), "errors": set(), "fragments": set()}
        self._audited = {"persons": set(), "runs": set(), "errors": set(), "remove_failed": set()}   # what was written to the audit log — added only after writing (on failure, it is written again at the next cleanup)

    def _dir(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        return self.root

    def _write(self, p: Path, data: bytes):
        tmp = p.with_name(p.name + ".part")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, p)

    # audit log — cannot be turned off. No images · features · labels · source notes are written (anonymous IDs · hashes · numbers only).
    def audit(self, event: str, **fields):
        with self.lock:
            p = self._dir() / "audit.jsonl"
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": _now(), "event": event, **fields}, ensure_ascii=False) + "\n")

    def audit_tail(self, limit: int = 100) -> list:
        p = self.root / "audit.jsonl"
        if not p.is_file():
            return []
        out = []
        for ln in p.read_text(encoding="utf-8").splitlines()[-max(1, min(int(limit or 100), 1000)):]:
            try:
                out.append(json.loads(ln))
            except ValueError:
                continue
        return out[::-1]

    def _stored(self) -> dict:
        p = self.root / "settings.json"
        try:
            got = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except ValueError:
            got = {}
        s = {**self.DEFAULTS, **(got if isinstance(got, dict) else {})}
        rd = s["retention_days"]
        if isinstance(rd, bool) or not isinstance(rd, int) or not RETENTION_RANGE[0] <= rd <= RETENTION_RANGE[1]:
            s["retention_days"] = RETENTION_DEFAULT                      # a hand-edited or broken value — treated as the default period (so the cleanup does not delete all results at once or stop)
        for k in ("blur_target", *face_blur.SWITCH.values()):
            if not isinstance(s[k], bool):
                s[k] = self.DEFAULTS[k]                                  # a blur field that is not true · false — treated as the default (blur)
        return s

    def _switch_states(self, s: dict) -> dict:
        """Per switch {stored, valid, effective, pending, consented_version, blocked_by} — s is the stored values (_stored()).
        stored: the intent to have it on · valid: whether the consent for that switch is for the current version · effective: whether it can be used now (including the effect of the switch directly above) ·
        pending: on by intent but stopped because there is no consent for the current version (on hold — even without a consent record) · blocked_by: the switches directly above that have no effect now"""
        out = {}
        for k, _key, slot, _ev in (*self.SWITCHES, *self.INDEPENDENT):  # evaluate the switches above first
            rec = s.get(slot)
            ver = rec.get("terms_version") if isinstance(rec, dict) else None
            stored, valid = bool(s.get(k)), ver == TERMS_VERSION
            up = [p for p in self.PREREQ.get(k, ()) if not out[p]["effective"]]
            out[k] = {"stored": stored, "valid": valid, "effective": stored and valid and not up, "pending": stored and not valid,
                      "consented_version": ver if isinstance(ver, str) else None, "blocked_by": up}
        return out

    @staticmethod
    def _revision(s: dict) -> str:
        """Revision of the settings (an opaque string) — changes on every save. The app sends the revision it read back as expected_settings_revision to notice other changes in between"""
        r = s.get("revision")
        return r if isinstance(r, str) and r else "initial"

    def settings(self) -> dict:
        s = self._stored()
        sw = self._switch_states(s)                                      # when the terms change, no effect until consent is given again (on hold) — the intent stays as is
        # the need to re-consent for person free phrases is reported separately — merged into needs_reconsent, old apps would pop up the consent dialog again for every person identification switch
        return {**s, **{k: v["effective"] for k, v in sw.items()},
                "needs_reconsent": any(sw[k]["pending"] for k, *_ in self.SWITCHES), "terms_version": TERMS_VERSION,
                "person_phrases_needs_reconsent": sw["person_phrases_enabled"]["pending"],
                "face_blur_needs_reconsent": any(sw[k]["pending"] for k in face_blur.SWITCH.values()),
                "switches": sw, "settings_revision": self._revision(s)}

    def face_blur(self, s: dict | None = None) -> dict:
        """Whether each face blur class blurs right now (effect) → {app_others, app_target, app_general, out_identity, out_general: bool}.
        Even with the intent to turn blur off, it blurs if there is no consent for the current version (on hold). s: the values of settings() (read now if absent)."""
        s = s if s is not None else self.settings()
        out = {c: not s[k] for c, k in face_blur.SWITCH.items()}
        out["app_target"] = s["blur_target"] is True
        return out

    def _face_blur_status(self, s: dict, models: dict) -> dict:
        """face_blur of the status — per class {blur (effect), stored_blur (stored intent), pending, consented_version, default, consent_key, typed}"""
        eff, sw, cats = self.face_blur(s), s["switches"], {}
        for c in face_blur.CATEGORIES:
            k = face_blur.SWITCH.get(c)
            row = {"blur": eff[c], "default": face_blur.DEFAULT_BLUR[c]}
            if k:
                st = sw[k]
                row.update(stored_blur=not st["stored"], pending=st["pending"], consented_version=st["consented_version"] if st["stored"] else None,
                           consent_key=face_blur.CONSENT_KEY[k], typed=k in self.TYPED)
            else:                                                        # the face of the sought target — old field (blur_target), changed without consent
                row.update(stored_blur=eff[c], pending=False, consented_version=None, consent_key=None, typed=False)
            cats[c] = row
        return {"categories": cats, "needs_reconsent": s["face_blur_needs_reconsent"],
                "detector_ready": bool(((models or {}).get("detector") or {}).get("verified")),
                "scope": i18n.Msg("identity.face_blur.scope"), "not_covered": i18n.Msg("identity.face_blur.not_covered")}

    def active(self, live: bool = False) -> tuple:
        """Whether identification may be used → (True, None) or (False, (code, reason)). The reason is a sentence (i18n.Msg) — pass it as is to error classes, and write the source text via i18n.source_text when storing."""
        s = self.settings()
        if not s["enabled"]:
            return False, ("policy_identity_disabled", i18n.Msg("identity.policy.off_reconsent" if s["needs_reconsent"] else "identity.policy.off"))
        if live and not s["realtime_enabled"]:
            return False, ("policy_identity_realtime_disabled", i18n.Msg("identity.policy.realtime_off"))
        return True, None

    def active_person_phrases(self) -> tuple:
        """Whether free-phrase conditions about people may be used → (True, None) or (False, (code, reason))."""
        s = self.settings()
        if not s["person_phrases_enabled"]:
            return False, ("policy_person_phrase_disabled", i18n.Msg("identity.policy.person_phrases_off_reconsent" if s["person_phrases_needs_reconsent"]
                                                                      else "identity.policy.person_phrases_off"))
        return True, None

    def active_collect(self) -> tuple:
        """Whether internet collection may be used → (True, None) or (False, (code, reason))."""
        ok, why = self.active()
        if not ok:
            return ok, why
        if not self.settings()["collect_enabled"]:
            return False, ("policy_collect_disabled", i18n.Msg("identity.policy.collect_off"))
        return True, None

    def set_settings(self, patch: dict, consent: dict | None = None, on_collect_off=None, expected_revision: str | None = None) -> dict:
        """Change switches · retention period · blur.
        Starts from the stored intent — switches not in the request (including ones on hold because the terms changed) keep their intent and consent records. Whether a switch can be turned on is judged by the effect of the switch directly above.
        Turning off saves first to block new use, then deletes the data — leftovers are reported via cleanup_incomplete (turning off again or the cleanup deletes them again).
        If expected_revision differs from the current revision, nothing changes and 409 settings_conflict. The returned turned_off (switches turned off — including ones below turned off along with them) is merged by the service, when stopping runs,
        with the switches that have no effect now (even on an error after saving · even if another request turned them back on in between)."""
        consent = consent or {}
        with self.lock:
            raw = self._stored()                                         # the values before masking (switches on hold are on here too)
            if expected_revision is not None and expected_revision != self._revision(raw):
                raise IdentityError("settings_conflict", i18n.Msg("identity.error.settings_conflict"), 409, details={"settings_revision": self._revision(raw)})
            sw = self._switch_states(raw)
            cur = {k: raw[k] for k in self.DEFAULTS}                     # from the stored intent — starting from the masked values would save on-hold switches as off without cleanup
            removed = None
            bad = [k for k in patch if k not in ("enabled", "realtime_enabled", "collect_enabled", "collected_realtime_enabled", "retention_days", "blur_target",
                                                 "person_phrases_enabled", *face_blur.SWITCH.values())]
            if bad:
                raise IdentityError("bad_request", i18n.Msg("identity.error.unknown_settings", keys=str(bad)), 400)
            if "retention_days" in patch:
                v = patch["retention_days"]
                if isinstance(v, bool) or not isinstance(v, int) or not (RETENTION_RANGE[0] <= v <= RETENTION_RANGE[1]):
                    raise IdentityError("bad_request", i18n.Msg("identity.error.retention_range", min=str(RETENTION_RANGE[0]), max=str(RETENTION_RANGE[1])), 400)
                cur["retention_days"] = v
            if "blur_target" in patch:
                if not isinstance(patch["blur_target"], bool):
                    raise IdentityError("bad_request", i18n.Msg("identity.error.blur_target_bool"), 400)
                cur["blur_target"] = patch["blur_target"]
            collected = None

            def may_turn_on(k, key, free, state):
                """May this switch be turned on (prerequisite switches · consent) — error if not. state: the switch values at that point"""
                if not free and k != "enabled" and not state["enabled"]:
                    raise IdentityError("policy_identity_disabled", i18n.Msg("identity.error.needs_identity_on"), 409)
                if k == "collected_realtime_enabled" and not state["realtime_enabled"]:
                    raise IdentityError("policy_identity_realtime_disabled", i18n.Msg("identity.error.needs_realtime_on"), 409)
                typed_ok = k not in self.TYPED or str(consent.get("typed") or "").strip() in TYPED_CONFIRMS.values()
                if consent.get(key) is not True or consent.get("terms_version") != TERMS_VERSION or not typed_ok:
                    from . import identity_terms
                    typed = identity_terms.typed_for() if k in self.TYPED else None     # the text to type, shown in the screen language of this request
                    need = f"consent: {{{key}: true, terms_version: '{TERMS_VERSION}'" + (f", typed: '{typed}'" if typed else "") + "}"
                    raise IdentityError("consent_required", i18n.Msg("identity.error.consent_required", terms_version=str(TERMS_VERSION), need=str(need)), 409,
                                        details={"terms_version": TERMS_VERSION, "consent_key": key, "typed": typed,
                                                 "consent_text": identity_terms.CONSENTS[key]})

            # first check all switches of the request (form · prerequisite switches · consent). Only after all pass are deletion · audit log · save done — with several switches in one request,
            # a rejection of a later one would otherwise leave behind the side effects of the earlier ones (reference deletion · a 'turned on' audit entry).
            # switches above are judged by their 'effect' — the intent of an on-hold switch above alone does not allow turning on a switch below
            sim = {k: v["effective"] for k, v in sw.items()}
            for k, key, slot, ev in (*self.SWITCHES, *self.INDEPENDENT):
                if k not in patch:
                    continue
                if not isinstance(patch[k], bool):
                    raise IdentityError("bad_request", i18n.Msg("identity.error.switch_bool", key=str(k)), 400)
                if patch[k]:
                    if not (k in face_blur.CONSENT_KEY and sw[k]["effective"]):   # resending a class that is already unblurred leaves it as is (consent is not asked again). If on hold, consent again
                        may_turn_on(k, key, (k, key, slot, ev) in self.INDEPENDENT, sim)
                    sim[k] = True
                else:
                    sim[k] = False
                    if k == "enabled":
                        for k2, *_ in self.SWITCHES[1:]:
                            sim[k2] = False
                    elif k == "realtime_enabled":
                        sim["collected_realtime_enabled"] = False
            # if data of a previously disabled feature was left over from deletion, delete once more before turning that feature on again — if some still remains, do not turn it on (so data meant to be deleted does not come back)
            if any(patch.get(k) is True and not raw[k] for k in ("enabled", "collect_enabled")) and self._leftovers(raw):
                self._sweep(raw, on_collect_off)
                left = self._leftovers(raw)
                if left:
                    raise IdentityError("cleanup_incomplete", i18n.Msg("identity.error.cleanup_incomplete_on", left=str(json.dumps(left))), 409,
                                        details={"cleanup_incomplete": left})
            steps, off = [], []
            for k, key, slot, ev in (*self.SWITCHES, *self.INDEPENDENT):
                if k not in patch:
                    continue
                free = (k, key, slot, ev) in self.INDEPENDENT            # a switch not tied to person identification
                if patch[k]:
                    if not cur[k] or not sw[k]["valid"]:                 # newly turning on, or re-consenting an on-hold switch (consent for an old version) for the current version
                        cur[slot] = {"at": _now(), "terms_version": TERMS_VERSION, **({"typed": True} if k in self.TYPED else {})}
                        steps.append(("on", k, ev))
                    cur[k] = True
                    continue
                was, pend, down = bool(cur[k]), bool(cur[k]) and sw[k]["pending"], []
                cur[k], cur[slot] = False, None
                if k == "enabled":                                       # turning person identification off also turns off live · collection · live use of collected references (on-hold ones too — by stored intent)
                    for k2, _, slot2, ev2 in self.SWITCHES[1:]:
                        if cur[k2]:
                            cur[k2], cur[slot2] = False, None
                            down.append((k2, ev2, "identity_disabled"))
                elif k == "realtime_enabled" and cur["collected_realtime_enabled"]:   # turning live off also turns off 'live with collected references'
                    cur["collected_realtime_enabled"], cur["collected_realtime_consent"] = False, None
                    down.append(("collected_realtime_enabled", "identity_collected_realtime", "realtime_disabled"))
                steps.append(("off", k, ev, was, pend, free, down))
                off += [k, *(d[0] for d in down)]
            # turning off is also saved before deleting — even if deletion fails, new use is blocked
            cur["revision"] = secrets.token_hex(8)
            self._write(self._dir() / "settings.json", json.dumps(cur, ensure_ascii=False, indent=1).encode())
            for st in steps:                                             # audit log · deletion in the order of the switches in the request
                if st[0] == "on":
                    self.audit(f"{st[2]}_enabled", terms_version=TERMS_VERSION, **({"typed_confirmation": True} if st[1] in self.TYPED else {}))
                    continue
                _, k, ev, was, pend, free, down = st
                why = {"reason": "declined_after_terms_change"} if pend else {}   # explicitly turned off a switch that was on hold because the terms changed
                if free:                                                 # no data to delete — once off, no new plans · runs · confirmations are accepted (past results stay)
                    if was:                                              # recorded only when the stored intent was on (on-hold ones too). Deletion counts of other switches are not attached
                        self.audit(f"{ev}_disabled", **why)
                    continue
                rm, col = None, None                                     # only what this switch deleted — so counts of earlier switches do not leak in
                if k == "enabled":                                       # turning off deletes all references · features · collection candidates (also when it was on hold)
                    col = (self._try(on_collect_off) or {}) if on_collect_off else None
                    rm = (self._try(self._remove_all) or (0, 0))[0]
                elif k == "collect_enabled":                             # turning collection off deletes collection candidates and the references · features registered via collection
                    col = {**((self._try(on_collect_off) or {}) if on_collect_off else {}), **(self._try(self._remove_collected) or {})}
                if rm is not None:
                    removed = (removed or 0) + rm
                if col is not None:
                    collected = {**(collected or {}), **{x: (collected or {}).get(x, 0) + n for x, n in col.items()}}
                for _k2, ev2, r in down:
                    self.audit(f"{ev2}_disabled", reason=r)
                if was or rm or (col and any(col.values())):
                    self.audit(f"{ev}_disabled", **({"persons_removed": rm} if rm is not None else {}), **(col or {}), **why)
            left = self._leftovers(cur) if {"enabled", "collect_enabled"} & set(off) else {}
            if left:                                                     # not everything could be deleted — do not say 'deleted'. The cleanup (purge) or resending the same turn-off deletes again
                self.audit("cleanup_incomplete", **left)
            if {"retention_days", "blur_target"} & set(patch):
                self.audit("settings_changed", retention_days=cur["retention_days"], blur_target=cur["blur_target"])
            return {**self.settings(), **({"persons_removed": removed} if removed is not None else {}), **({"collected_removed": collected} if collected is not None else {}),
                    **({"cleanup_incomplete": left} if left else {}), "turned_off": off}

    @staticmethod
    def _try(fn):
        """One deletion — file errors are not hidden but do not break the request (the switch is already off and saved). Leftovers are counted by _leftovers"""
        try:
            return fn()
        except OSError:
            return None

    def _leftovers(self, s: dict | None = None) -> dict:
        """Data that should have been deleted but remains (deletion failures · late writes during turn-off) → the non-zero ones among {persons, collected_references, reference_files, collections}.
        With person identification off, all person folders · collection folders; with only collection off, collected references and collection folders. At any time, person · collection folders without metadata (fragments) and reference files not in the list.
        s is the stored values — on hold (the intent to be on remains) is not something to delete. Unreadable folders · files count as remaining (no crash)."""
        def dirs(d):
            try:
                return [p for p in d.iterdir() if p.is_dir()] if d.is_dir() else []
            except OSError:
                return [d]

        def bare(p):                                                     # a collection folder without (or with unreadable) metadata
            try:
                return not (p / "meta.json").is_file()
            except OSError:
                return True
        with self.lock:
            s = s if s is not None else self._stored()
            pdirs, cdirs = dirs(self.root / "persons"), dirs(self.root / "collections")
            conf = self._confirmed_collections()                        # confirmed collections whose list could not be deleted
            out = {"persons": len(pdirs) if not s.get("enabled") else sum(1 for p in pdirs if self._meta_state(p.name) != "ok"),   # persons whose list is missing, broken or unreadable
                   "collections": len(cdirs) if not s.get("enabled") or not s.get("collect_enabled") else sum(1 for p in cdirs if bare(p) or p.name in conf)}
            if s.get("enabled"):
                try:
                    ms = self.persons()
                except OSError:                                          # the person folder cannot be read — report it as remaining (no crash)
                    out["persons"] = max(out["persons"], 1)
                    ms = []
                if not s.get("collect_enabled"):
                    out["collected_references"] = sum(1 for m in ms for r in m["references"] if r.get("origin") == "collected")
                out["reference_files"] = sum(len(self._stray_files(m)) for m in ms)
            return {k: v for k, v in out.items() if v}

    def _confirmed_collections(self) -> set:
        """Confirmed collections whose list (meta) could not be deleted (left by identity_collect — collections_confirmed.json)"""
        p = self.root / "collections_confirmed.json"
        try:
            xs = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
        except (OSError, ValueError):
            return set()
        return {x for x in xs if isinstance(x, str)} if isinstance(xs, list) else set()

    def _stray_files(self, m: dict) -> list:
        """Reference files in person folders that are not in the list (meta) — collected references removed from the list but not deleted"""
        keep = {r["ref_id"] for r in m["references"]}
        d = self._pdir(m["person_id"])
        try:
            return [p for p in d.iterdir() if p.is_file() and p.suffix in (".jpg", ".npy") and p.stem.startswith("ref_") and p.stem not in keep] if d.is_dir() else []
        except OSError:
            return []

    def _sweep(self, s: dict | None = None, on_collect_off=None):
        """Delete again the data that should have been deleted but remains (same criteria as _leftovers). Called by the cleanup (purge) and right before a disabled feature is turned on again. File errors are left as remaining."""
        with self.lock:
            s = s if s is not None else self._stored()
            before = self._leftovers(s)
            if not before:
                return {}
            if not s.get("enabled"):
                self._try(self._remove_all)
            else:
                pd = self.root / "persons"
                for p in (list(pd.iterdir()) if pd.is_dir() else []):
                    if p.is_dir() and self._meta_state(p.name) == "garbage":   # the list is missing, broken or malformed — a fragment that is neither used nor deleted by retention.
                        _rmtree_ok(p)                                          # a temporary read error (unknown) does not cause deletion
                if not s.get("collect_enabled"):
                    self._try(self._remove_collected)
                for m in self.persons():
                    for f in self._stray_files(m):
                        self._try(lambda f=f: f.unlink(missing_ok=True))
            if on_collect_off and (not s.get("enabled") or not s.get("collect_enabled")):
                self._try(on_collect_off)
            after = self._leftovers(s)
            done = {k: v - after.get(k, 0) for k, v in before.items() if v > after.get(k, 0)}
            if done:                                                     # leftovers were deleted again — note it in the log that cannot be turned off
                self.audit("cleanup_completed", **done, **({"cleanup_incomplete": after} if after else {}))
            return after                                                 # what still remains — the cleanup checks again more often

    # reference persons
    def _pdir(self, pid: str) -> Path:
        return self.root / "persons" / pid

    def _remove_all(self) -> tuple:
        """Delete all reference persons → (number of persons deleted, number of person folders left). Anything left means deletion failed (not hidden)."""
        d = self.root / "persons"
        if not d.is_dir():
            return 0, 0
        n = len([p for p in d.iterdir() if p.is_dir()])
        if _rmtree_ok(d):
            return n, 0
        left = len([p for p in d.iterdir() if p.is_dir()])
        return n - left, left

    def _remove_collected(self) -> dict:
        """Delete references registered via collection (origin=collected) and their face crops · features. A person left with no references is deleted entirely.
        The list (meta) is rewritten first, then the files are deleted — even if a file cannot be deleted, it is not used again. Counts include only what was actually deleted."""
        refs = persons = 0
        for m in self.persons():
            keep = [r for r in m["references"] if r.get("origin") != "collected"]
            gone = [r for r in m["references"] if r.get("origin") == "collected"]
            if not gone:
                continue
            d = self._pdir(m["person_id"])
            if not keep:
                try:
                    (d / "meta.json").unlink()                           # remove from the list first
                except OSError:
                    continue
                if _rmtree_ok(d):
                    refs, persons = refs + len(gone), persons + 1
                continue
            m["references"] = keep
            try:
                self._write(d / "meta.json", json.dumps(m, ensure_ascii=False, indent=1).encode())
            except OSError:
                continue
            for r in gone:
                try:
                    for ext in (".jpg", ".npy"):
                        (d / f"{r['ref_id']}{ext}").unlink(missing_ok=True)
                    refs += 1
                except OSError:
                    pass
        return {"collected_references_removed": refs, "collected_persons_removed": persons}

    def _meta(self, pid: str) -> dict | None:
        """Person list (meta.json) — None if missing, broken, malformed or unreadable (treated as not listed)"""
        p = self._pdir(pid) / "meta.json"
        try:
            m = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        except (ValueError, OSError):
            return None
        return m if self._meta_ok(m) and m["person_id"] == pid else None         # a list labeled with another person (person_id) is a fragment

    @staticmethod
    def _meta_ok(m) -> bool:
        """Shape of the list — does it have the fields the writer (enroll) has always written since the first version (a readable but malformed list would otherwise break list lookups or stay forever).
        The expiry time must be readable, and each reference must have the fields that responses · the cleanup read — without them the cleanup · status lookup would break right there."""
        if not (isinstance(m, dict) and isinstance(m.get("person_id"), str) and isinstance(m.get("label"), str) and isinstance(m.get("created_at"), str)
                and isinstance(m.get("expires_at"), str) and isinstance(m.get("references"), list)):
            return False
        try:
            _ts(m["expires_at"])
        except (ValueError, OverflowError):
            return False
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)      # noqa: E731
        return all(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("ref_id", "added_at", "source_note", "image_sha256"))
                   and num(r.get("face_px")) and num(r.get("det_score")) for r in m["references"])

    def _meta_state(self, pid: str) -> str:
        """List state of a person folder — "ok" · "garbage" (missing · broken · malformed · no permission: a fragment neither used nor deleted by retention — the cleanup deletes it) ·
        "unknown" (other read errors — may be temporary, like running out of file descriptors · I/O errors: counted as remaining but not deleted)"""
        p = self._pdir(pid) / "meta.json"
        try:
            if not p.is_file():
                return "garbage"
            m = json.loads(p.read_text(encoding="utf-8"))
        except (FileNotFoundError, NotADirectoryError, PermissionError, ValueError):
            return "garbage"
        except OSError:
            return "unknown"
        return "ok" if self._meta_ok(m) and m["person_id"] == pid else "garbage"   # a list for a person other than the folder name counts as garbage — otherwise it would be neither deleted nor counted

    @staticmethod
    def public(m: dict, private: bool = True) -> dict:
        """For responses. With private=False (external tools), labels · source notes are removed — anonymous IDs and numbers only."""
        out = {"person_id": m["person_id"], "created_at": m["created_at"], "expires_at": m["expires_at"],
               "references": [{"ref_id": r["ref_id"], "added_at": r["added_at"], "face_px": r["face_px"], "det_score": r["det_score"],
                               "origin": r.get("origin", "user"),
                               **({"source_note": r["source_note"], "image_sha256": r["image_sha256"],
                                   **{k: r[k] for k in ("provider", "source_url", "collection_id") if r.get(k)}} if private else {})} for r in m["references"]]}
        return {**out, "label": m["label"]} if private else out

    def persons(self) -> list:
        d = self.root / "persons"
        out = [m for m in (self._meta(p.name) for p in sorted(d.iterdir()) if p.is_dir()) if m] if d.is_dir() else []
        return sorted(out, key=lambda m: m["created_at"])

    def person(self, pid: str) -> dict | None:
        m = self._meta(pid) if pid and pid.replace("_", "").isalnum() else None
        return m if m and _ts(m["expires_at"]) > time.time() else None

    def engine(self) -> FaceEngine:
        if self._engine is None:
            self._engine = FaceEngine()
        return self._engine

    def faces_in(self, img) -> list:
        with self.elock:
            return [{k: f.get(k, False) for k in ("bbox", "score", "px", "clipped")} for f in self.engine().detect(img)]

    def add_reference(self, img, image_sha256: str, source_note: str, label: str | None = None, person_id: str | None = None,
                      face_index: int | None = None) -> dict:
        """Register one reference face. Without person_id, a new person. With several faces, pick one with face_index (reference_face_ambiguous without it)."""
        ok, why = self.active()
        if not ok:
            raise IdentityError(why[0], why[1], 409)
        note = (source_note or "").strip()
        if len(note) < 3:
            raise IdentityError("source_note_required", i18n.Msg("identity.error.source_note_required"), 400)
        eng = self.engine()
        with self.elock:
            faces = eng.detect(img)
        if not faces:
            raise IdentityError("reference_face_not_found", i18n.Msg("identity.error.reference_face_not_found"), 422)
        if face_index is None and len(faces) > 1:
            raise IdentityError("reference_face_ambiguous", i18n.Msg("identity.error.reference_face_ambiguous", count=str(len(faces))), 409,
                                details={"faces": [{"face_index": i, "bbox": f["bbox"], "px": f["px"], "score": f["score"]} for i, f in enumerate(faces)]})
        if face_index is not None and not (isinstance(face_index, int) and 0 <= face_index < len(faces)):
            raise IdentityError("bad_request", i18n.Msg("identity.error.face_index_range"), 400)
        f = faces[face_index or 0]
        if f["px"] < REF_MIN_FACE_PX or f["score"] < REF_MIN_SCORE or f.get("clipped"):
            raise IdentityError("reference_face_too_small", i18n.Msg("identity.error.reference_face_too_small", px=str(f['px']), score=str(f['score']), min_px=str(REF_MIN_FACE_PX)), 422)
        import cv2
        with self.elock:
            crop, emb = eng.aligned(img, f["row"]), eng.embed(img, f["row"])
        okj, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not okj:
            raise IdentityError("internal", i18n.Msg("identity.error.crop_save_failed"), 500)
        return self.enroll([{"emb": emb, "crop_jpg": buf.tobytes(), "image_sha256": image_sha256, "source_note": note,
                             "face_bbox": f["bbox"], "face_px": f["px"], "det_score": f["score"]}], label=label, person_id=person_id)

    def enroll(self, faces: list, label: str | None = None, person_id: str | None = None, origin: str = "user") -> dict:
        """Register several faces (features · face crops · sources) as references of one person — all or nothing.
        faces: [{emb, crop_jpg, image_sha256, source_note, face_bbox, face_px, det_score, provider?, source_url?, collection_id?}]
        Whether it is on is checked inside the lock right before registering (for collected references, collection too) — it is the same lock as turning off, so if turning off finished first it is rejected, and if registration came first, turning off deletes it."""
        with self.lock:
            ok, why = self.active_collect() if origin == "collected" else self.active()
            if not ok:
                raise IdentityError(why[0], why[1], 409)
            if not faces:
                raise IdentityError("bad_request", i18n.Msg("identity.error.no_faces"), 400)
            s = self.settings()
            if person_id:
                m = self.person(person_id)
                if m is None:
                    raise IdentityError("identity_reference_not_found", i18n.Msg("identity.error.person_gone", person_id=str(person_id)), 404)
            else:
                if len(self.persons()) >= MAX_PERSONS:
                    raise IdentityError("limit_exceeded", i18n.Msg("identity.error.max_persons", max=str(MAX_PERSONS)), 409)
                lb = (label or "").strip()[:64]
                if not lb:
                    raise IdentityError("bad_request", i18n.Msg("identity.error.label_required"), 400)
                now = time.time()
                m = {"person_id": "person_" + secrets.token_hex(6), "label": lb, "created_at": _now(),
                     "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + s["retention_days"] * 86400)), "references": []}
            if len(m["references"]) + len(faces) > MAX_REFS:
                raise IdentityError("limit_exceeded", i18n.Msg("identity.error.max_refs", max=str(MAX_REFS), now=str(len(m['references'])), adding=str(len(faces))), 409)
            d = self._pdir(m["person_id"])
            d.mkdir(parents=True, exist_ok=True)
            self._dir()
            import io
            added = []
            for f in faces:
                rid = "ref_" + secrets.token_hex(4)
                self._write(d / f"{rid}.jpg", bytes(f["crop_jpg"]))
                bio = io.BytesIO()
                np.save(bio, np.asarray(f["emb"], np.float32))
                self._write(d / f"{rid}.npy", bio.getvalue())
                m["references"].append({"ref_id": rid, "source_note": str(f["source_note"])[:300], "image_sha256": f["image_sha256"], "added_at": _now(),
                                        "face_bbox": f["face_bbox"], "face_px": f["face_px"], "det_score": f["det_score"], "origin": origin,
                                        **{k: str(f[k])[:500] for k in ("provider", "source_url", "collection_id") if f.get(k)}})
                added.append(rid)
            self._write(d / "meta.json", json.dumps(m, ensure_ascii=False, indent=1).encode())
            for rid, f in zip(added, faces):
                self.audit("reference_added", person_id=m["person_id"], ref_id=rid, image_sha256=f["image_sha256"], new_person=not person_id and rid == added[0],
                           origin=origin, **{k: f[k] for k in ("provider", "collection_id") if f.get(k)})
            return self.public(m)

    def reference_image(self, pid: str, rid: str) -> Path | None:
        m = self.person(pid)
        if m is None or not any(r["ref_id"] == rid for r in m["references"]):
            return None
        p = self._pdir(pid) / f"{rid}.jpg"
        return p if p.is_file() else None

    def references_for(self, pid: str, live: bool = False) -> dict:
        """References to use for this run → {"use": [{ref_id, image_sha256, path, origin}], "collected_excluded": n, "excluded_by": switch | None}.
        References collected from the internet are used only while the collection switch is in effect (off · on hold because the terms changed · leftovers from deletion — for recorded video · photo · live alike).
        For live (camera · screen) input, 'live identification with collected references' must be in effect too. excluded_by: the switch that caused the exclusion (collection first)."""
        m = self.person(pid)
        rows = [{"ref_id": r["ref_id"], "image_sha256": r["image_sha256"], "path": str(self._pdir(pid) / f"{r['ref_id']}.npy"), "origin": r.get("origin", "user")}
                for r in (m or {}).get("references", []) if (self._pdir(pid) / f"{r['ref_id']}.npy").is_file()]
        s = self.settings()
        why = "collect_enabled" if not s["collect_enabled"] else "collected_realtime_enabled" if live and not s["collected_realtime_enabled"] else None
        use = rows if why is None else [r for r in rows if r["origin"] != "collected"]
        n = len(rows) - len(use)
        return {"use": use, "collected_excluded": n, "excluded_by": why if n else None}

    def embeddings(self, pid: str) -> list:
        """→ [(ref_id, image_sha256, feature file path)] — only paths are passed to the runner (features are not written into job.json)."""
        m = self.person(pid)
        return [(r["ref_id"], r["image_sha256"], str(self._pdir(pid) / f"{r['ref_id']}.npy")) for r in (m or {}).get("references", [])
                if (self._pdir(pid) / f"{r['ref_id']}.npy").is_file()]

    def remove_person(self, pid: str, reason: str = "user", quiet: bool = False) -> bool:
        """Delete one reference person → True if it existed. The list (meta) is deleted first so it is not used again; if the folder cannot be fully deleted,
        cleanup_incomplete error — do not say 'deleted' (the cleanup deletes the remaining fragments again).
        quiet: the cleanup again failed to remove the same person from the list while deleting again — do not pile up person_remove_failed again."""
        with self.lock:
            if self._meta(pid) is None:
                return False
            d = self._pdir(pid)
            try:
                (d / "meta.json").unlink()
            except OSError:
                pass
            try:
                listed = (d / "meta.json").exists()
            except OSError:
                listed = True
            if listed:                                                   # could not even remove it from the list — report that nothing was deleted
                if not quiet:
                    self.audit("person_remove_failed", person_id=pid, reason=reason)
                raise IdentityError("person_remove_failed", i18n.Msg("identity.error.person_remove_failed", person_id=str(pid)), 500)
            ok = _rmtree_ok(d)
            self.audit("person_removed", person_id=pid, reason=reason, **({} if ok else {"removal_incomplete": True}))
            if not ok:
                raise IdentityError("cleanup_incomplete", i18n.Msg("identity.error.person_remove_incomplete", person_id=str(pid)), 500,
                                    details={"cleanup_incomplete": {"persons": 1}})
            return True

    # identification run records — the service deletes run results past the retention period
    def note_run(self, run_id: str):
        with self.lock:
            p = self._dir() / "runs.json"
            runs = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            runs[run_id] = _now()
            self._write(p, json.dumps(runs).encode())

    def purge(self, remove_run=None) -> dict:
        """Delete reference persons and identification run results past the retention period → {persons, runs, errors}. remove_run(run_id) is given by the service → True (deleted · did not exist) ·
        None (still running — next cleanup) · False (leftovers remain) · "unlisted" (the list is broken and this is not a run ID — not deleted, only removed from the list).
        What could not be deleted stays in the lists (runs.json · person list) so the next cleanup deletes it again, and is reported via retention_incomplete in the status and in the audit log (retention_incomplete —
        only the first time it remains). Each step (leftover fragments · persons · runs) runs separately — if one step breaks the next still runs,
        and broken steps are returned as errors (the caller reports them via note_cleanup_errors)."""
        with self.lock:
            now, gone_p, gone_r, unlisted, left_p, left_r, errors = time.time(), [], [], 0, set(), set(), []
            try:
                frag = self._sweep() or {}                               # delete leftovers again — if some still remain (cleanup_incomplete), check again more often
            except Exception as e:                                       # noqa: BLE001 — do not block the next step (a broken one is reported)
                errors.append(f"sweep:{type(e).__name__}")
                frag = self._overdue["fragments"]
            try:
                for m in self.persons():
                    if _ts(m["expires_at"]) <= now:
                        pid = m["person_id"]
                        try:
                            self.remove_person(pid, reason="retention", quiet=pid in self._audited["remove_failed"])
                        except IdentityError as e:                       # fragments left after removal from the list count as cleanup_incomplete (deleted at the next cleanup)
                            if e.code == "person_remove_failed":         # could not even remove it from the list — counted here (it is expired, so it is not used)
                                left_p.add(pid)
                                self._audited["remove_failed"].add(pid)  # that line was written — had writing failed, an OSError would not get here
                        gone_p.append(pid)
            except Exception as e:                                       # noqa: BLE001 — the person folders cannot be read, etc.
                errors.append(f"persons:{type(e).__name__}")
                left_p |= self._overdue["persons"]                       # not everything was checked this time — keep the earlier count
            try:
                gone_r, unlisted, left_r = self._purge_runs(remove_run, now)
            except Exception as e:                                       # noqa: BLE001 — the run list (runs.json) is unreadable or malformed (not rewritten)
                errors.append(f"runs:{type(e).__name__}")
                left_r = set(self._overdue["runs"])
            self._overdue.update(persons=left_p, runs=left_r, fragments=set(frag))   # before writing the audit log — so it shows in the status even if logging fails
            for k, v in (("persons", left_p), ("runs", left_r)):
                self._audited[k] &= v                                    # forget what was deleted — if it remains again, it is written again
            self._audited["remove_failed"] &= left_p
            new = {k: sorted(v - self._audited[k]) for k, v in (("persons", left_p), ("runs", left_r))}
            if gone_r or unlisted:                                       # for ones only removed from the list, just the count — text from a broken list is not copied into the log
                self.audit("retention_purged", **({"runs": gone_r} if gone_r else {}), **({"unlisted": unlisted} if unlisted else {}))
            if new["persons"] or new["runs"]:                            # write only what remains for the first time — do not pile up the same line on every cleanup
                self.audit("retention_incomplete", **{k: v for k, v in new.items() if v})
                for k, v in new.items():
                    self._audited[k] |= set(v)                           # only after writing — if writing fails, it is written again at the next cleanup
            return {"persons": gone_p, "runs": gone_r, "errors": errors}

    def _purge_runs(self, remove_run, now: float) -> tuple:
        """Delete identification runs past the retention period from runs.json → (deleted, number only removed from the list, remaining). If the list is unreadable or malformed, an exception —
        it is not rewritten (overwriting would lose the runs not yet deleted forever). A run whose start time cannot be read counts as expired (its retention period cannot be kept otherwise).
        If deleting one run raises, only that run counts as remaining — the other runs are still deleted."""
        p = self.root / "runs.json"
        if not p.is_file():
            return [], 0, set()
        runs = json.loads(p.read_text(encoding="utf-8"))
        keep_s, gone, unlisted, left = self.settings()["retention_days"] * 86400, [], 0, set()
        for rid, at in list(runs.items()):
            try:
                due = _ts(at) + keep_s <= now
            except (TypeError, ValueError, OverflowError):
                due = True
            if not due:
                continue
            try:
                done = True if remove_run is None else remove_run(rid)
            except Exception:                                            # noqa: BLE001
                done = False
            if done is None:                                             # still running — next cleanup
                continue
            if done is False:                                            # leftovers remain — keep it in the list and retry at the next cleanup
                left.add(rid)
                continue
            runs.pop(rid)
            if done == "unlisted":
                unlisted += 1
            else:
                gone.append(rid)
        if gone or unlisted:
            self._write(p, json.dumps(runs).encode())
        return gone, unlisted, left

    def adopt_runs(self, found: dict) -> int:
        """Add the person identification runs found in the runs folder ({run_id: start time}) that are not in runs.json → number added. So that, even if the list disappeared or is empty,
        the retention cleanup does not lose those results (at server start). If the list is unreadable or malformed, it is not rewritten (the cleanup reports check_failed)."""
        with self.lock:
            p = self._dir() / "runs.json"
            try:
                runs = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            except (OSError, ValueError):
                return 0
            if not isinstance(runs, dict):
                return 0
            add = {str(rid): str(at) for rid, at in found.items() if rid not in runs}
            if add:
                self._write(p, json.dumps({**runs, **add}).encode())
                self.audit("retention_runs_adopted", runs=len(add))
            return len(add)

    def overdue(self) -> bool:
        """Is there anything that could not be deleted · leftover fragments (cleanup_incomplete — including ones created between cleanups) · unfinished cleanup steps — if so, the cleanup checks again more often (30 seconds)
        (service._identity_purge)"""
        if any(self._overdue.values()):
            return True
        try:
            return bool(self._leftovers())
        except OSError:
            return True

    def runs_index_empty(self) -> bool:
        """runs.json is missing or empty — every cleanup searches the runs folder for identification runs again (including a list that disappeared or was emptied while the server runs).
        Not for an unreadable or malformed list — the cleanup reports check_failed and does not rewrite it."""
        p = self.root / "runs.json"
        try:
            return not p.is_file() or json.loads(p.read_text(encoding="utf-8")) == {}
        except (OSError, ValueError):
            return False

    def note_cleanup_errors(self, errors: list):
        """After the whole cleanup (the last step of service._identity_purge): unfinished steps ('step:exception name' — no paths · contents are written) → retention_incomplete.check_failed
        in the status; only first occurrences are written to the audit log (counted as 'written' only after writing — if writing fails, again at the next cleanup).
        The kinds of fragments that still remain (cleanup_incomplete) are recounted too — if any, the cleanup checks again more often."""
        with self.lock:
            now_ = {str(x) for x in errors}
            self._overdue["errors"] = now_                               # before writing the audit log — so it shows in the status even if logging fails
            try:
                self._overdue["fragments"] = set(self._leftovers())
            except OSError:
                pass
            self._audited["errors"] &= now_
            new = sorted(now_ - self._audited["errors"])
            if new:
                self.audit("retention_incomplete", errors=new)
                self._audited["errors"] |= set(new)

    def _retention_left(self) -> dict:
        """What is past the retention period but could not be deleted (as of the last cleanup) → the non-zero ones among {persons, runs, collections, check_failed}.
        Persons removed from the list · collections deleted by other paths in the meantime are not counted. check_failed: one step of the cleanup could not finish (more may remain)."""
        def there(p):
            try:
                return p.exists()
            except OSError:                                              # unreadable — counts as remaining
                return True
        with self.lock:
            out = {"persons": sum(1 for pid in self._overdue["persons"] if self._meta_state(pid) == "ok"), "runs": len(self._overdue["runs"]),
                   "collections": sum(1 for cid in self._overdue["collections"] if there(self.root / "collections" / cid)),
                   "check_failed": len(self._overdue["errors"])}
            return {k: v for k, v in out.items() if v}

    def status(self, private: bool = True) -> dict:
        s = self.settings()
        ms = models_status()
        ps = [m for m in self.persons() if _ts(m["expires_at"]) > time.time()]
        return {"enabled": s["enabled"], "realtime_enabled": s["realtime_enabled"], "collect_enabled": s["collect_enabled"],
                "collected_realtime_enabled": s["collected_realtime_enabled"],
                "needs_reconsent": s["needs_reconsent"], "terms_version": TERMS_VERSION,
                "person_phrases_enabled": s["person_phrases_enabled"], "person_phrases_needs_reconsent": s["person_phrases_needs_reconsent"],
                "person_phrases_consent": s.get("person_phrases_consent") if s["person_phrases_enabled"] else None,
                "consent": s.get("consent") if s["enabled"] else None, "collect_consent": s.get("collect_consent") if s["collect_enabled"] else None,
                "retention_days": s["retention_days"], "blur_target": s["blur_target"],
                # on-hold contract: per switch the stored intent · effect · on hold · consented version · blocking switch above. Old fields (enabled …) equal effective
                "switches": {k: {f: v[f] for f in ("stored", "effective", "pending", "consented_version", "blocked_by")} for k, v in s["switches"].items()},
                "settings_revision": s["settings_revision"], "cleanup_incomplete": self._leftovers() or None,
                "retention_incomplete": self._retention_left() or None,
                "blur_others": self.face_blur(s)["app_others"], "face_blur": self._face_blur_status(s, ms), "audit": "always_on", "processing": "local_only",
                "thresholds": {"true_min": TRUE_MIN, "false_max": FALSE_MAX, "score_kind": "similarity", "face_min_px": FACE_MIN_PX},
                "models": ms, "persons": [self.public(m, private) for m in ps], "policy": POLICY_TEXT}
