"""Common task service — HTTP (/api/v1) and MCP use the same functions (the minimal skeleton of 3-1 + 1-6·1-7·2-1·2-2).

Lifecycle (contracts/v0/README §5):
  queued → preparing → running → succeeded
     └────────┴──────────┴──→ failed / interrupted
     └────────┴──────────┴──→ cancelling → cancelled
- The server creates the run ID. Resending the same request with the same command_id returns the same run (so a timeout resend does not run twice).
  The same command_id with a different request is 409 command_conflict.
- Right before running, the plan snapshot hash, input hash and detector executable are checked again.
- GPU work runs one at a time (queue). Worker processes end when the server dies (PR_SET_PDEATHSIG).
- When the server comes back up, unfinished runs become interrupted(server_restarted) — no automatic retry (v0).
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import blocks, contract, device, i18n, interpret, langdata, planner, reason_ids
from . import face_blur as _face_blur
from . import identity as _identity
from . import identity_collect as _collect
from . import identity_terms as _terms
from .store import Store, live_until, new_id, valid_id

TERMINAL = ("succeeded", "failed", "cancelled", "interrupted")
LIVE = ("queued", "preparing", "running", "cancelling")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_EXT = {".mp4", ".webm", ".mkv", ".avi", ".mov", ".ogv", ".m4v"}     # video files
VIDEO_MAX_BYTES = 8 * 1024 ** 3
VIDEO_UPLOAD_MAX_BYTES = 512 * 1024 ** 2                                  # uploads are received in memory — register large videos by server path
WORKER = Path(__file__).resolve().parent / "worker.py"
HANGUL = re.compile("[\uac00-\ud7a3]")                                 # Hangul syllables (U+AC00–U+D7A3)
_KO = langdata.load("ko", "service")                                   # Korean counters, particles and display names of the result summary: tasks/lang/ko/service.json (examples: tasks/lang/ko/service.md)
UNITS = dict(_KO["units"])                                             # detector class → Korean counter (people · vehicles and machines · animals)
ANIMAL_WORDS = ("dog", "cat", "shepherd", "retriever", "terrier", "poodle", "bulldog", "puppy", "kitten", "bird", "horse")   # counter for these open-vocabulary names ("mari", the Korean counter for animals)
DISPLAY = dict(_KO["display"])                                         # detector class → Korean display name
UNIT_ANIMAL, UNIT_THING = _KO["unit_animal"], _KO["unit_thing"]        # Korean counters for an animal ("mari") and for any other thing ("gae")
UNIT_PLATE, UNIT_TEXT_LINE = _KO["unit_plate"], _KO["unit_text_line"]  # counters of the reading summary: plates ("gae") · lines of text ("jul")
OBJ_PLATE, OBJ_TEXT_LINE = _KO["object_particle_plate"], _KO["object_particle_text_line"]   # the object particle that follows each of them ("reul" after "gae", "eul" after "jul")
JOSA_I_GA, JOSA_EUL_REUL, JOSA_EURO_RO = (tuple(_KO[k]) for k in ("josa_i_ga", "josa_eul_reul", "josa_euro_ro"))   # particle pairs (form after a final consonant, form after a vowel): subject (i, ga) · object (eul, reul) · 'as' (euro, ro)
EN_DISPLAY = {"aeroplane": "airplane", "diningtable": "dining table", "pottedplant": "potted plant", "tvmonitor": "TV/monitor"}   # detector run-together names (VOC style) → names shown in English sentences


def _batchim(word: str) -> bool:
    c = word[-1:] or "\uac00"                                          # an empty word reads as U+AC00, a syllable without a final consonant
    return "\uac00" <= c <= "\ud7a3" and (ord(c) - 0xAC00) % 28 != 0    # Hangul syllables (U+AC00–U+D7A3): every 28th code from U+AC00 has no final consonant


def _josa(word: str, with_b: str, without_b: str) -> str:
    """Pick the particle by the final consonant (batchim): of the pair (eul, reul) '3 myeong' (ends in a consonant) takes eul; of (euro, ro) '2 dae' (ends in a vowel) takes ro"""
    if with_b == JOSA_EURO_RO[0] and word[-1:] and "\uac00" <= word[-1] <= "\ud7a3" and (ord(word[-1]) - 0xAC00) % 28 == 8:   # a final rieul (l) takes 'ro' too (Hangul syllables U+AC00–U+D7A3)
        return word + without_b
    return word + (with_b if _batchim(word) else without_b)


FACE_SAFE_V = 4      # method version of the 'face-blurred copy' made on request — 2: detected faces + the head area of people whose face was not detected · 3: also finds people by role and in the other appearance spans of the video · 4: also looks for small faces enlarged 2x


def _display(concept: str) -> str:
    c = concept.strip()
    if HANGUL.search(c):                                             # Korean names written by the user stay as written (do not change the Korean 'worker' into 'person')
        return c
    return DISPLAY.get(planner.CONCEPT_ALIASES.get(c.lower(), c.lower()), c)


def _unit(concept: str) -> str:
    k = planner.CONCEPT_ALIASES.get(concept.strip().lower(), concept.strip().lower())
    if k in UNITS:
        return UNITS[k]
    return UNIT_ANIMAL if any(k.endswith(w) for w in ANIMAL_WORDS) else UNIT_THING


def _display_en(concept: str) -> str:
    """Target name to show in other languages — for a known name (the Korean 'person' · people → person) its English name, otherwise as written (these are words the user or the model wrote).
    Run-together detector names (tvmonitor · pottedplant …) become readable names (EN_DISPLAY)."""
    c = concept.strip()
    k = planner.CONCEPT_ALIASES.get(c.lower(), c)
    return EN_DISPLAY.get(k.lower(), k)


# ── Sentence pieces of the result summary (run.result.summary). Helpers named …_msg return a sentence (Msg) or text (the naming promise of the value-guard test) ──
def _concept_msg(concept: str, josa: tuple | None = None):
    """Target name in the summary: the source (Korean) as in the original code (_display — Korean names the user wrote stay as written, particles follow the final consonant), other languages use _display_en"""
    ko = _display(concept)
    return i18n.forms(_josa(ko, *josa) if josa else ko, _display_en(concept))


def _count_msg(n, unit: str, josa: tuple | None = None):
    """Number + counter (+ particle): the source is '3' with the Korean counter (and particle), other languages '3' — counters and particles exist only in Korean (the sentence template expresses them separately)"""
    ko = f"{n}{unit}"
    return i18n.forms(_josa(ko, *josa) if josa else ko, str(n))


_REASON_IDS = {   # unknown-reason code → name (the ones photos and videos share). Each table accepts different codes — a code not in the table is shown as the raw code (same as in the original code)
    "plate_not_found": i18n.Msg("run.summary.reason.plate_not_found"), "ocr_low_confidence": i18n.Msg("run.summary.reason.ocr_low_confidence"),
    "format_mismatch": i18n.Msg("run.summary.reason.format_mismatch"), "region_missing": i18n.Msg("run.summary.reason.region_missing"),
    "parent_ambiguous": i18n.Msg("run.summary.reason.parent_ambiguous"), "occluded": i18n.Msg("run.summary.reason.occluded"),
    "text_not_found": i18n.Msg("run.summary.reason.text_not_found"), "text_not_read": i18n.Msg("run.summary.reason.text_not_read"),
    "needs_confirmation": i18n.Msg("run.summary.reason.needs_confirmation"), "attribute_low_confidence": i18n.Msg("run.summary.reason.attribute_low_confidence"),
    "attribute_unreliable": i18n.Msg("run.summary.reason.attribute_unreliable"), "example_similarity_unsure": i18n.Msg("run.summary.reason.example_similarity_unsure"),
    "example_weaker_match": i18n.Msg("run.summary.reason.example_weaker_match"), "face_not_found": i18n.Msg("run.summary.reason.face_not_found"),
    "face_too_small": i18n.Msg("run.summary.reason.face_too_small"), "identity_unsure": i18n.Msg("run.summary.reason.identity_unsure"),
    "identity_single_observation": i18n.Msg("run.summary.reason.identity_single_observation"),
    "observations_disagree": i18n.Msg("run.summary.reason.observations_disagree"), "selection_not_found": i18n.Msg("run.summary.reason.selection_not_found")}
PHOTO_REASONS = {k: v for k, v in _REASON_IDS.items() if k not in ("observations_disagree", "selection_not_found")}
VIDEO_REASONS = dict(_REASON_IDS)                                   # videos also have plate conditions, so text-side codes (parent_ambiguous · text_not_found · text_not_read) arrive — they used to be missing from the table and showed as raw codes
TEXT_REASONS = {"ocr_low_confidence": _REASON_IDS["ocr_low_confidence"], "format_mismatch": _REASON_IDS["format_mismatch"],
                "region_missing": _REASON_IDS["region_missing"], "observations_disagree": i18n.Msg("run.summary.reason.text_observations_disagree")}
TEXT_REASON_NONE = i18n.Msg("run.summary.reason.not_read")
STOP_SESSION = {"session_stalled": i18n.Msg("run.summary.video.stop.session_stalled"), "session_stopped": i18n.Msg("run.summary.video.stop.session_stopped")}
STOP_LIMIT = {"max_samples": i18n.Msg("run.summary.video.stop.max_samples"), "max_tracks": i18n.Msg("run.summary.video.stop.max_tracks")}
EVENT_NAMES = {"appeared": i18n.Msg("run.summary.video.event.appeared"), "reappeared": i18n.Msg("run.summary.video.event.reappeared"),
               "disappeared": i18n.Msg("run.summary.video.event.disappeared")}


def _reason_msg(code, table: dict):
    return table[code] if code in table else str(code)


def _text_reason_msg(code):
    """Why the text could not be read: a known code gives its name, no code gives 'could not read', an unknown code is shown as the raw code"""
    return TEXT_REASONS[code] if code in TEXT_REASONS else (code or TEXT_REASON_NONE)


def _stop_session_msg(code):
    return STOP_SESSION[code]                                          # an unknown session_* code raises KeyError, as in the original code


def _stop_limit_msg(code):
    return STOP_LIMIT.get(code, str(code))


def _event_msg(kind):
    return EVENT_NAMES[kind]                                           # an unknown kind raises KeyError, as in the original code


def _text_cond_msg(c: dict, plate: bool):
    """One line for a text condition: 'plate/text '7' contains/matches' — the value as its repr (with the quotes)"""
    contains = c.get("operator") == "contains"
    if plate:
        return i18n.Msg("run.summary.cond.plate_contains" if contains else "run.summary.cond.plate_equals", value=f"{c['value']!r}")
    return i18n.Msg("run.summary.cond.text_contains" if contains else "run.summary.cond.text_equals", value=f"{c['value']!r}")


# Attribute names of the vocabulary (attributes.ALIASES) and their common values, as the summary names them — the same words the app shows (photo-tasks attributeNames · valueNames)
_ATTR_NAMES = ("top.color", "bottom.color", "hair.color", "headwear.type", "headwear.color", "outerwear.type", "outerwear.color", "outerwear.material",
               "eyewear", "bag", "gender", "color", "body_type", "taxi", "emergency")
_ATTR_VALUES = ("red", "orange", "yellow", "green", "blue", "purple", "pink", "black", "white", "gray", "brown", "beige", "silver", "blond",
                "hat", "cap", "helmet", "none", "jacket", "coat", "shirt", "t-shirt", "dress", "vest", "glasses", "sunglasses", "backpack", "handbag",
                "man", "male", "woman", "female", "sedan", "hatchback", "van", "pickup", "truck", "bus", "motorcycle", "taxi", "police", "ambulance",
                "fire truck", "true", "false", "leather", "denim", "puffer", "fleece", "knit beanie", "brimmed hat", "hat or cap", "no hat, bare head",
                "jacket or coat", "hi-vis vest", "wearing glasses", "not wearing glasses", "carrying a backpack", "carrying a handbag", "carrying nothing",
                "suv", "pickup truck", "regular car", "police car", "any")
# the vocabulary groups of an attribute (attributes.VALUES) — a word there (Korean ones too: the Korean words for leather · man) reads as the name of the label it maps to
_ATTR_VALUE_GROUPS = {"headwear.type": ("headwear", "headwear_style"), "outerwear.type": ("outerwear",), "outerwear.material": ("outerwear_material",),
                      "eyewear": ("eyewear",), "bag": ("bag",), "gender": ("gender",), "body_type": ("body_type",), "taxi": ("taxi",), "emergency": ("emergency",)}
_NEGATED_VALUES = {"none": "any", "true": "false", "false": "true"}   # 'not none' reads as 'any', 'not yes' as 'no' — no double negatives


def _attr_cond_msg(c: dict, concept: str, negated: bool):
    """One attribute condition: a vocabulary name reads as its name ('top.color = blue' → 'top color: blue', in Korean too), a value outside the table as written.
    A name outside the vocabulary (a free phrase — the words of the request) stays 'name = value' as before."""
    from . import attributes
    key = str(concept or "").strip().lower()
    key = planner.CONCEPT_ALIASES.get(key, key)
    canon = attributes.canonical_attribute(attributes.TARGET_OF_CONCEPT.get(key, "object"), str(c["attribute"]), (str(c.get("role_id") or ""),))
    if canon not in _ATTR_NAMES:
        return f"{c['attribute']} {'≠' if negated else '='} {c['value']}"
    raw = str(c["value"])
    v = raw.strip().lower()
    v = attributes.COLOR.get(v, v)                                     # a Korean color word (the Korean for blue) reads as the color's name in every language
    for g in _ATTR_VALUE_GROUPS.get(canon, ()) if v not in _ATTR_VALUES else ():
        label = re.sub(r"^(a|an) ", "", str(attributes.VALUES.get(g, {}).get(v) or "").lower())
        if label in _ATTR_VALUES:
            v = label
            break
    if negated and v in _NEGATED_VALUES:
        v, negated = _NEGATED_VALUES[v], False
    value_m = i18n.Msg(f"run.summary.attribute_value.{re.sub(r'[^a-z0-9]+', '_', v).strip('_')}") if v in _ATTR_VALUES else raw
    return i18n.Msg("run.summary.cond.attribute_not" if negated else "run.summary.cond.attribute", name=i18n.Msg(f"run.summary.attribute.{canon}"), value=value_m)


def _cond_msg(c: dict, plate: bool, video: bool = False, concept: str = ""):
    """One condition line (the 'conditions(…)' of the summary): selected target (video only) · reference image · reference person · text · attribute (concept: the target of the condition's role)"""
    if video and planner.is_selection(c):
        return i18n.Msg("run.summary.cond.selected" if c["operator"] == "equals" else "run.summary.cond.selected_not")
    if planner.is_example(c):
        return i18n.Msg("run.summary.cond.example" if c["operator"] == "equals" else "run.summary.cond.example_not")
    if planner.is_identity(c):
        return i18n.Msg("run.summary.cond.identity" if c["operator"] == "equals" else "run.summary.cond.identity_not")
    if c["kind"] == "text":                                            # a text condition may have no operator ('matches', as in the original code)
        return _text_cond_msg(c, plate)
    return _attr_cond_msg(c, concept, c["operator"] != "equals")


def _tail_msg(one_m, note):
    """'based on {one frame}, {notice}' — with no notice (sentence · None) the source keeps its 'based on …' ending with the trailing space, as in the original code"""
    return i18n.Msg("run.summary.tail", one=one_m, note=note) if note else i18n.Msg("run.summary.tail_no_note", one=one_m)


def _more_msg(n: int):
    """Tail of a shortened list: the source keeps ' …' as in the original code, other languages ' and N more' — so English does not get a period after '…' and end up with '….'"""
    return i18n.forms(" …", i18n.Msg("run.summary.reading.more", count=str(n)))


def _more_targets_msg(n: int):
    """Tail of a shortened target list (the 4 targets whose appearance spans are listed): source ' …', other languages '; and N more target(s)' — so it does not blend with the span tail of the last target"""
    return i18n.forms(" …", i18n.Msg("run.summary.video.more_targets", count=str(n)))


def _events_capped(tl: dict) -> bool:
    """Whether the stored event list was cut at the cap (EVENTS_MAX of the worker process) — events_total is larger than the stored count"""
    n = tl.get("events_total")
    return isinstance(n, int) and not isinstance(n, bool) and n > len(tl.get("events") or [])


def _reason_count_msg(reason_m, n):
    return i18n.Msg("run.summary.reason_count", reason=reason_m, count=str(n))


def _span_msg(seg: dict):
    return i18n.Msg("run.summary.video.span", start=f"{seg['start_s']:.1f}", end=f"{seg['end_s']:.1f}")     # resolve the start first, as in the original code (so odd values raise the same exception)


def _confirm_methods():
    from . import confirm
    return confirm.METHODS


class ServiceError(Exception):
    """message is text or an ID with values (i18n.Msg). For a Msg, .message is the source (Korean), and the response carries the sentence in the requested language via text().
    Errors not yet moved to message IDs still go out as Korean text, as now (they are moved bit by bit)."""
    def __init__(self, code: str, message, status: int = 400, retryable: bool = False, details: dict | None = None):
        self.msg = message if isinstance(message, i18n.Msg) else None
        text = self.msg.text(i18n.DEFAULT) if self.msg else str(message)
        super().__init__(text)
        self.code, self.message, self.status, self.retryable, self.details = code, text, status, retryable, details

    def text(self, lang=None) -> str:
        """Sentence to put in the response — without lang, the language of this request (i18n.current)"""
        return self.msg.text(lang) if self.msg else self.message

    def body(self) -> dict:
        e = {"code": self.code, "message": self.text(), "retryable": self.retryable}
        if self.details:
            e["details"] = i18n.resolve(self.details)                 # sentences inside details (quote basis · candidate card notes) also in the requested language
        return e


def _local_clock(ts: str) -> str:
    """'2026-10-11T14:05:20Z' → the local time of this PC '23:05:20'. If it cannot be parsed, the text as received."""
    from datetime import datetime, timezone
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return str(ts)


def _fp(obj) -> str:
    return contract.sha256_bytes(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode())


def _killpg(proc, sig):
    try:
        os.killpg(proc.pid, sig)                                        # the whole worker process group (grandchildren included)
    except (ProcessLookupError, PermissionError):
        pass


def _pdeathsig():
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)       # PR_SET_PDEATHSIG
    except OSError:
        pass


def model_library_notice_version() -> str:
    from . import model_library
    return model_library.NOTICE_VERSION


def _no_json_constant(name):
    raise ValueError(f"not JSON: {name}")


def _utf8(text) -> bool:
    try:
        str(text).encode("utf-8")
        return True
    except UnicodeEncodeError:                                          # unpaired surrogate
        return False


def _finite_float(text):
    v = float(text)
    if not math.isfinite(v):                                           # overflowing numbers like 1e999 also become infinite — treat them as non-JSON, like the words NaN · Infinity
        raise ValueError(f"not a finite number: {text}")
    return v


KO = langdata.load("ko", "service")["texts"]   # Korean texts kept verbatim


class TaskService:
    def __init__(self, root=None, server_instance_id: str = "local", python: str | None = None,
                 image_max_bytes: int = 50 * 1024 * 1024, run_timeout_s: float = 300.0, interpreter=None, local_vlm=None):
        blocks.check_registry()
        self.store = Store(root)
        self.sid = server_instance_id
        self.python = python or sys.executable
        self.image_max_bytes = image_max_bytes
        self.run_timeout_s = run_timeout_s
        self.lock = threading.RLock()
        self.q: queue.Queue = queue.Queue()
        self.procs: dict = {}
        self.cancel_requested: set = set()
        self._asked_ts: dict = {}                                    # run_id → when the run was requested (fractional seconds). Used to pick the live 'current scene', then dropped
        self._seq: dict = {}
        self._thread = None
        self._limits: dict = {}
        self.interpreter = interpreter          # messages → (response text, model name). The server sets it to the built-in LLM (3-2)
        self.local_vlm = local_vlm              # vision model of this PC: .status() → {available, why, model, backend …} · .session() → a block that holds the runtime while asking (passed in by the server)
        from . import sessions as _sessions
        self.sessions = _sessions.SessionManager(self.python)   # live camera/screen sessions — the helpers end when the server stops
        self.identity = _identity.IdentityStore(self.store.root / "identity")   # real-person identification — off by default; settings, references, audit log
        self.collector = _collect.Collector(self.identity)       # internet person-photo collection (off by default, separate consent) — only candidates the user picks become references
        self._id_runs: dict = {}                                 # identification runs in progress → {person_id, live, collected} (audit log at the end · stopping runs that use a feature that was turned off)
        self._blur_engine, self._blur_lock = None, threading.RLock()  # face blur (evidence images · crops · images sent out) — uses only the face detection model. Making copies also happens under this lock
        self._cmd_lock, self._cmd_running = threading.Lock(), set()    # command IDs of change requests (prevents double processing) — commands running now
        self._cmd_progress = {}                                         # progress of the download commands running now (downloads.Progress) — removed when done
        self._id_purged = 0.0

    # ── startup · recovery ──
    def start(self):
        try:                                                          # if the sentence files are empty or out of sync, IDs or another language reach the screen — do not pass silently (only report it)
            bad = i18n.problems()
            if not i18n.catalog(i18n.SOURCE)["messages"] or not i18n.catalog(i18n.DEFAULT)["messages"] or bad:
                print(f"[tasks] warning: the sentence files (deploy/pc_tools/i18n) could not be read or are out of sync — {len(i18n.catalog(i18n.SOURCE)['messages'])} source sentences · {len(i18n.catalog(i18n.DEFAULT)['messages'])} in the server's language · {len(bad)} problems {bad[:3]}", flush=True)
        except Exception as e:                                        # noqa: BLE001  so the check does not block service startup
            print(f"[tasks] warning: checking the sentence files failed — {type(e).__name__}", flush=True)
        self.recover()
        try:
            from . import confirm
            confirm.recover(self)                                     # close model confirmations cut off mid-run as 'interrupted' (not resent)
        except Exception:                                             # noqa: BLE001  so a cleanup failure does not block service startup
            pass
        self._identity_purge(force=True)                          # delete references and identification results past their retention period
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="tasks-dispatch", daemon=True)
            self._thread.start()
        return self

    def recover(self) -> int:
        n = 0
        for run in self.store.list_runs():
            if run.get("state") not in LIVE:
                continue
            with self.lock:
                if run["state"] == "cancelling":
                    self._finish(run, "cancelled")
                else:
                    gone = i18n.Msg("run.fail.server_restarted")
                    self._finish(run, "interrupted", error={"code": "server_restarted", "retryable": True, "message": i18n.source_text(gone)}, error_msg=gone)
                    run["recovery"] = {"state": "none", "attempt": 0, "limit": 0, "reason": ""}
                    side = self.store.get_run_msgs(run["run_id"])
                    i18n.keep(run, "recovery.reason", i18n.Msg("run.recovery.no_auto_retry"), side=side)
                    self._put_run_msgs(run["run_id"], side)
                    self._save(run)
            n += 1
        for p in (self.store.root / "improvements").glob("imp_*.json") if (self.store.root / "improvements").is_dir() else []:
            try:                                                       # improvements cut off by a restart — not rerun automatically (cost). The user picks again with a new command
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if j.get("state") == "running":
                j.update(state="interrupted", finished_at=device.now(), error={"code": "server_restarted", "retryable": True, "message": ""})
                i18n.keep(j, "error.message", i18n.Msg("improve.interrupted"))
                self.store_put_improvement(j)
        for p in (self.store.root / "quick_answers").glob("qa_*.json") if (self.store.root / "quick_answers").is_dir() else []:
            try:                                                       # quick answers cut off by a restart — not resent automatically (cost · external sending)
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if j.get("state") == "running":
                j.update(state="interrupted", finished_at=device.now(), error={"code": "server_restarted", "retryable": True, "message": ""})
                i18n.keep(j, "error.message", i18n.Msg("quick.interrupted"))
                self.put_quick(j)
                n += 1
        return n

    # ── inputs ──
    def register_path(self, path: str) -> dict:
        p = Path(os.path.expanduser(path or ""))
        if not path or not p.is_absolute():
            raise ServiceError("bad_path", i18n.Msg("input.path_not_absolute"), 400)
        p = p.resolve()
        if not p.is_file():
            raise ServiceError("input_not_found", i18n.Msg("input.file_not_on_server"), 404)
        if p.suffix.lower() in VIDEO_EXT:
            return self._register_video(p, p.name, "server_path")
        return self._register(p.read_bytes() if p.stat().st_size <= self.image_max_bytes else None, p.name, "server_path", p.stat().st_size)

    def register_upload(self, name: str, data: bytes) -> dict:
        if Path(name or "").suffix.lower() in VIDEO_EXT:
            if len(data) > VIDEO_UPLOAD_MAX_BYTES:
                raise ServiceError("input_too_large", i18n.Msg("input.video_upload_too_large", max_mb=str(VIDEO_UPLOAD_MAX_BYTES // 1024 ** 2)), 413)
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=Path(name).suffix.lower(), dir=self.store.root, delete=False) as f:
                f.write(data)
            try:
                return self._register_video(Path(f.name), name, "upload", move=True)
            finally:
                Path(f.name).unlink(missing_ok=True)
        return self._register(data if len(data) <= self.image_max_bytes else None, name or "upload", "upload", len(data))

    # ── fetching models — model_library.py ──
    def _lib(self, fn, *a, **kw):
        from . import model_library
        try:
            return fn(*a, **kw)
        except model_library.LibraryError as e:
            raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e

    def model_search(self, concept: str, source: str | None = None, limit: int = 12) -> dict:
        """Find detection model candidates by target name (does not install). source: hf (default)·roboflow·kaggle"""
        from . import model_library, model_sources
        src = (source or "hf").lower()
        if src == "hf":
            return self._lib(model_library.search, concept, limit)
        try:
            return model_sources.search(src, concept, limit)
        except model_sources.SourceError as e:
            raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e

    def model_sources(self) -> dict:
        from . import model_sources
        return model_sources.sources()

    def extra_models(self) -> dict:
        from . import model_library
        reg = Path(os.path.abspath(model_library.reg_path()))         # the registry actually read (sample mode · EFANTAS_EXTRA_MODELS taken literally — unlike reg_path, ~ is not expanded
        home = Path(os.path.abspath(Path.home()))                       # and links are not followed) — under home, shown as ~
        shown = "~/" + reg.relative_to(home).as_posix() if reg.is_relative_to(home) else str(reg)
        return i18n.resolve({"detectors": model_library.installed(), "registry": shown})   # basis · quality · license text in the requested language

    def install_extra_model(self, body: dict) -> dict:
        """Download a candidate and register it. This fetches from the internet, so only when the user picks it in the app (consent.download=true).
        With path, nothing is downloaded: the ONNX file on the server PC (one the user exported) is checked and registered.
        If the license is copyleft or unclear, the notice must be acknowledged (both transformers and ONNX) — the notice text and the name of the field to confirm come in details.notice · details.consent_key of the consent_required error.
        expected_format (the format on the search card the user saw) is passed on as received — the model library checks the value (it is not converted to a string)."""
        from . import downloads, model_library
        consent = body.get("consent") if isinstance(body.get("consent"), dict) else {}
        labels = body.get("labels") if isinstance(body.get("labels"), list) else None
        pg = downloads.Progress()
        if body.get("path"):                                            # a file on the server PC — nothing to download
            if body.get("card_id"):
                raise ServiceError("bad_request", i18n.Msg("model.card_id_or_path"), 400)
            return self._command("model.install", body, lambda: {"detector": self._lib(model_library.install_file, str(body.get("path")), body.get("concept") or "",
                                                                                       body.get("label_map"), body.get("score_min"), progress=pg, consent=consent, labels=labels)},
                                 status=201, background=body.get("async") is True, progress=pg)
        if consent.get("download") is not True:
            raise ServiceError("consent_required", i18n.Msg("model.download_consent_required"), 400)
        return self._command("model.install", body, lambda: {"detector": self._lib(model_library.install, body.get("card_id") or "", body.get("concept") or "",
                                                                                   body.get("label_map"), body.get("score_min"), progress=pg, consent=consent,
                                                                                   file=(str(body["file"]) if body.get("file") else None), labels=labels,
                                                                                   expected_format=body.get("expected_format"))},
                             status=201, background=body.get("async") is True, progress=pg)

    def remove_extra_model(self, card_id: str, body: dict | None = None) -> dict:
        from . import model_library
        return self._command("model.remove", body or {}, lambda: self._lib(model_library.remove, card_id), target=card_id)

    # ── first-time setup (on a fresh install: what is ready and what must be downloaded) — setup.py ──
    def setup_status(self, interpretation: dict | None = None) -> dict:
        from . import setup
        return setup.status(interpretation)

    def setup_prepare(self, body: dict) -> dict:
        """Download one built-in model (text-prompt detector · plate detector · attribute re-verifier). This fetches from the internet, so only when the user picks it (consent.download=true)."""
        from . import setup
        if (body.get("consent") or {}).get("download") is not True:
            raise ServiceError("consent_required", i18n.Msg("setup.download_consent_required"), 400)
        item = body.get("item") if isinstance(body.get("item"), str) else ""
        from . import downloads
        pg = downloads.Progress()

        def work():
            try:
                return {"prepared": setup.prepare(item, progress=pg)}
            except setup.SetupError as e:
                raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e
        return self._command("setup.prepare", body, work, target=item, background=body.get("async") is True, progress=pg)

    # ── external LLM quick answer — quick_answer.py ──
    def _quick_dir(self) -> Path:
        d = self.store.root / "quick_answers"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def new_quick_id(self) -> str:
        return new_id("qa")

    def put_quick(self, rec: dict):
        p = self._quick_dir() / f"{rec['quick_answer_id']}.json"
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def get_quick_answer(self, quick_answer_id: str) -> dict:
        p = self._quick_dir() / f"{quick_answer_id}.json" if valid_id(quick_answer_id or "") else None
        if p is None or not p.is_file():
            raise ServiceError("quick_answer_not_found", i18n.Msg("quick.not_found", quick_answer_id=str(quick_answer_id)), 404)
        return i18n.show(json.loads(p.read_text(encoding="utf-8")))     # the record holds the source text + a side field — rendered in the language of the request when sent out

    def list_quick_answers(self, input_id: str) -> list:
        out = []
        for p in self._quick_dir().glob("qa_*.json"):
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if j.get("input_id") == input_id:
                out.append({k: j.get(k) for k in ("quick_answer_id", "state", "text", "answer", "provider", "provider_model", "cost_usd", "created_at", "finished_at")})
        return sorted(out, key=lambda r: r.get("created_at") or "", reverse=True)

    def quick_answer_quote(self, input_id: str, text: str) -> dict:
        from . import quick_answer
        try:
            return quick_answer.quote(self, input_id, text)
        except quick_answer.QuickError as e:
            raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e

    def start_quick_answer(self, body: dict) -> dict:
        """Start the 'external LLM quick answer' the user chose. Requires consent (consent.external_send) and the ID of the quote the user saw (expected_quote_id).
        The same command_id returns the same record only when the request is the same (prevents duplicate cost)."""
        from . import quick_answer
        cid = body.get("command_id")
        if cid is not None and not valid_id(cid):
            raise ServiceError("bad_request", i18n.Msg("command.id_malformed"), 400)
        esid = body.get("expected_server_instance_id")
        if esid is not None and esid != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.other_server_expected"), 409, details={"server_instance_id": self.sid})
        fp = _fp(quick_answer.fingerprint(body))
        with self.lock:
            if cid:
                prev = self.store.get_command(cid)
                if prev:
                    if prev.get("kind") != "quick_answer.start" or prev.get("fingerprint") != fp:
                        raise ServiceError("command_conflict", i18n.Msg("command.id_used_by_other_request"), 409, details={"quick_answer_id": prev.get("quick_answer_id")})
                    return self.get_quick_answer(prev["quick_answer_id"])
            try:
                rec = quick_answer.start(self, body)
            except quick_answer.QuickError as e:
                raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e
            if cid:                                                   # the command record first — the copy to send out after it (the worker thread is editing the same record)
                self.store.put_command(cid, {"kind": "quick_answer.start", "fingerprint": fp, "quick_answer_id": rec["quick_answer_id"],
                                             "server_instance_id": self.sid, "at": device.now()})
        return i18n.show(rec)

    # ── command IDs · receipts of change requests ──
    # Requests that change state, such as session start · model register/delete · person identification settings/model/references · collection, may pass a command_id.
    #  · if expected_server_instance_id differs from the current server, 409 **before changing anything** (checked even without a command_id)
    #  · same command_id + same content → not run again; the first result is returned (replayed). Different content → 409 command_conflict
    #  · an app that got no response checks the outcome with GET /api/v1/commands/{command_id} — no need to resend
    #  · receipts hold no personal data such as labels or source notes (anonymous IDs and numbers only). When returned again, the current state is read fresh
    #  · the return value is always a dict. While running in the background: {"command": {state: "started"}, "accepted"|"replayed": true} — the HTTP side returns it as 202
    def _command(self, kind: str, body: dict, fn, status: int = 200, target: str | None = None, receipt=None, replay=None, background: bool = False,
                 progress=None):
        esid = body.get("expected_server_instance_id")
        if esid is not None and esid != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.other_server_expected_unchanged"), 409, details={"server_instance_id": self.sid})
        cid = body.get("command_id")
        if cid is None:
            if background:
                raise ServiceError("bad_request", i18n.Msg("command.async_needs_command_id"), 400)
            out = fn()
            return i18n.resolve(out) if i18n.has_msg(out) else out      # sentences inside the result (basis · license text of the installed model, etc.) in the requested language — unchanged if there are none
        if not valid_id(cid):
            raise ServiceError("bad_command_id", i18n.Msg("command.id_malformed"), 400)
        try:
            fp = _fp({"op": kind, "target": target, "body": {k: v for k, v in body.items() if k not in ("command_id", "async")}})
        except (TypeError, ValueError) as e:                            # a body that cannot be fingerprinted (unpaired surrogate) — a request error, not a 500
            raise ServiceError("bad_request", i18n.Msg("command.body_not_text"), 400) from e
        with self._cmd_lock:
            prev = self.store.get_command(cid)
            if prev:
                if prev.get("kind") != kind or prev.get("fingerprint") != fp:
                    raise ServiceError("command_conflict", i18n.Msg("command.id_used_by_other_request"), 409, details={"kind": prev.get("kind")})
                pub = self._command_public(cid, prev)
                if pub["state"] == "failed":                             # resending a failed command with the same ID returns the same failure (retry with a new ID)
                    e = prev.get("error") or {}
                    raise ServiceError(e.get("code") or "command_failed", i18n.stored(prev.get("error_msg")) or e.get("message") or i18n.Msg("command.failed"),
                                       int(e.get("status") or 409), details={**(self._packed_details(prev.get("error_details")) or e.get("details") or {}), "command": pub})
                if pub["state"] != "succeeded":                          # still running · cancelled · outcome unknown because the server stopped mid-run — not redone with the same ID
                    return {"command": pub, "replayed": True}
                res = {**((replay(prev.get("receipt") or {}) if replay else self._receipt_of(prev)) or {}), "command": pub, "replayed": True}
                return i18n.resolve(res) if i18n.has_msg(res) else res      # sentences of re-read resources (person identification state · collection, etc.) also in the language of this request
            base = {"kind": kind, "fingerprint": fp, "target": target, "at": device.now(), "server_instance_id": self.sid, "state": "started", "status": status}
            self.store.put_command(cid, base)
            self._cmd_running.add(cid)
            if progress is not None:
                self._cmd_progress[cid] = progress

        def work():
            from . import downloads
            try:                                                        # write the receipt first, then clear the 'running' mark — so a lookup in between does not see interrupted
                try:
                    out = fn()
                except downloads.Cancelled as e:                         # the user cancelled — the partial download was deleted; downloading again starts from scratch
                    self.store.put_command(cid, {**base, "state": "cancelled", "finished_at": device.now(),
                                                 "cancel": {"bytes_done": e.bytes_done, "partial": downloads.ON_CANCEL,
                                                            "requested_at": device.rfc3339_ts(progress.cancel_requested_at) if progress else None}})
                    raise ServiceError("command_cancelled", i18n.Msg("command.cancelled_by_user"), 409,
                                       details={"bytes_done": e.bytes_done, "partial": downloads.ON_CANCEL}) from e
                except ServiceError as e:
                    det = {k: v for k, v in e.details.items() if k != "consent_text"} if e.details else None
                    packed = i18n.pack(det)                              # if details contain sentences, keep a copy packed as IDs and values in a side field (None otherwise)
                    self.store.put_command(cid, {**base, "state": "failed", "finished_at": device.now(),
                                                 "error": {"code": e.code, "message": e.message, "status": e.status,
                                                           **({"details": i18n.resolve_source(det)} if det else {})},   # the record gets source text (sentence objects are not written as is)
                                                 **({"error_msg": e.msg.as_dict()} if e.msg else {}),          # IDs and values go in a field next to error — resolved in the language of the request on lookup · resend
                                                 **({"error_details": packed} if packed is not None else {})})
                    raise
                except Exception as e:                                   # noqa: BLE001
                    self.store.put_command(cid, {**base, "state": "failed", "finished_at": device.now(),
                                                 "error": {"code": "internal_error", "message": f"{type(e).__name__}"[:200], "status": 500}})
                    raise
                got = receipt(out) if receipt else out
                worded = i18n.has_msg(got)                               # if the receipt contains sentences: source text in the record, a copy packed as IDs and values in a side field (in the language of the request on lookup · resend)
                packed = i18n.pack(got) if worded else None              # a receipt without sentences is written as is, as before
                rec = {**base, "state": "succeeded", "finished_at": device.now(), "receipt": i18n.resolve_source(got) if worded else got,
                       **({"receipt_msgs": packed} if packed is not None else {})}
                self.store.put_command(cid, rec)
                res = {**out, "command": self._command_public(cid, rec)}
                return i18n.resolve(res) if i18n.has_msg(out) else res
            finally:
                self._cmd_running.discard(cid)
                self._cmd_progress.pop(cid, None)
        if background:                                                  # a long download — return 202 right away and run in the background
            def bg():
                try:
                    work()
                except Exception:                                        # noqa: BLE001 — the failure is recorded in the receipt
                    pass
            threading.Thread(target=bg, name=f"cmd-{cid}", daemon=True).start()
            return {"command": self._command_public(cid, base), "accepted": True}
        return work()

    def _command_public(self, command_id: str, rec: dict) -> dict:
        """Command record → for the response. States: started (running — progress for a download) · succeeded · failed · cancelled (the user stopped it — cancel) ·
        interrupted (the server stopped mid-run, so the outcome is unknown — check the resource state directly)."""
        state = rec.get("state") or "succeeded"                         # old records (run start, etc.) only kept finished ones
        if state == "started" and (rec.get("server_instance_id") != self.sid or command_id not in self._cmd_running):
            state = "interrupted"
        extra = {k: rec[k] for k in ("run_id", "improvement_id", "quick_answer_id", "option_id") if k in rec}
        pg = self._cmd_progress.get(command_id) if state == "started" else None
        return {"command_id": command_id, "kind": rec.get("kind"), "state": state, "at": rec.get("at"), "finished_at": rec.get("finished_at"),
                "server_instance_id": rec.get("server_instance_id"), **({"target": rec["target"]} if rec.get("target") else {}),
                **({"receipt": {**(self._receipt_of(rec) or {}), **extra}} if state == "succeeded" and (rec.get("receipt") or extra) else {}),
                **({"error": self._stored_error(rec["error"], rec.get("error_msg"), rec.get("error_details"))} if state == "failed" and rec.get("error") else {}),
                **({"progress": pg.public()} if pg is not None else {}),
                **({"cancel": rec["cancel"]} if state == "cancelled" and rec.get("cancel") else {})}

    @staticmethod
    def _receipt_of(rec: dict):
        """Receipt kept in the record → for the response. If the sentences in the side field (receipt_msgs) can be restored, in the language of this request — otherwise (old record · ID gone) the stored source text as is."""
        packed = rec.get("receipt_msgs")
        back = i18n.unpack(packed) if packed is not None else None
        return i18n.resolve(back) if isinstance(back, dict) else rec.get("receipt")

    @staticmethod
    def _stored_error(err: dict, msg=None, packed=None) -> dict:
        """Error kept in the record → for the response. If the ID and values stored with it exist and can still be resolved, the sentence is resolved again in the language of this request (sentences inside details too — packed).
        Old records without an ID · records whose ID has since disappeared keep the stored text as is."""
        if not isinstance(err, dict):
            return err
        m, det = i18n.stored(msg), TaskService._packed_details(packed)
        return {**err, **({"message": m.text()} if m is not None else {}), **({"details": i18n.resolve(det)} if det is not None else {})}

    @staticmethod
    def _packed_details(packed):
        """Details packed in the side field of the record → a dict with the sentences restored. None if they cannot be restored (ID gone) or it is not a dict (tampered · broken record) — the caller then uses the source-text details stored with it."""
        det = i18n.unpack(packed)
        return det if isinstance(det, dict) else None

    def cancel_command(self, command_id: str, body: dict | None = None) -> dict:
        """Stop a running download. Works only while downloading (phase downloading etc., cancellable) — the verify · placement steps run to the end.
        Stopping is not immediate: at the next check (within 0.5 s) the child process is ended and the command finishes with state cancelled."""
        body = body or {}
        esid = body.get("expected_server_instance_id")
        if esid is not None and esid != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.cancel_other_server_expected"), 409, details={"server_instance_id": self.sid})
        rec = self.store.get_command(command_id) if valid_id(command_id) else None
        if not rec:
            raise ServiceError("command_not_found", i18n.Msg("command.not_found", command_id=str(command_id)), 404)
        pub = self._command_public(command_id, rec)
        if pub["state"] != "started":
            raise ServiceError("command_not_running", i18n.Msg("command.already_finished", state=str(pub['state'])), 409, details={"command": pub})
        pg = self._cmd_progress.get(command_id)
        if pg is None or not pg.request_cancel():
            raise ServiceError("command_not_cancellable", i18n.Msg("command.not_cancellable_now"), 409,
                               details={"command": pub})
        return {"command": self._command_public(command_id, rec), "cancel_requested": True}

    def get_command(self, command_id: str) -> dict:
        """Look up the outcome by command ID — an app that got no response checks here instead of resending."""
        rec = self.store.get_command(command_id) if valid_id(command_id) else None
        if not rec:
            raise ServiceError("command_not_found", i18n.Msg("command.not_found_maybe_not_received", command_id=str(command_id)), 404)
        return {"command": self._command_public(command_id, rec)}

    def get_quick_answer_by_command(self, command_id: str) -> dict:
        prev = self.store.get_command(command_id) if valid_id(command_id) else None
        if not prev or prev.get("kind") != "quick_answer.start":
            raise ServiceError("command_not_found", i18n.Msg("quick.not_started_by_command", command_id=str(command_id)), 404)
        return {"command": self._command_public(command_id, prev), "quick_answer": self.get_quick_answer(prev["quick_answer_id"])}

    # ── live sessions — sessions.py ──
    def _sess(self, fn, *a, **kw):
        from . import sessions
        try:
            return fn(*a, **kw)
        except sessions.SessionError as e:
            raise ServiceError(e.code, e.msg or e.message, e.status, e.retryable, e.details) from e

    def session_sources(self) -> dict:
        from . import sessions
        out = sessions.sources()
        held = {(r.get("source") or {}).get("device") for r in self.sessions.list() if r.get("state") in ("starting", "active", "stalled")}
        for item in (out.get("streams") or {}).get("items") or []:            # a camera-node stream another session (or device search) receives cannot be opened again
            item["in_use"] = bool(item.get("in_use")) or item["source_id"] in held
        return i18n.resolve(out)                                             # notice sentences in the requested language

    def start_session(self, body: dict) -> dict:
        """Start a camera/screen session. Only accepts what the user turned on in the app (consent.capture=true) — MCP has no start tool.
        Each session creates one input record (kind camera|screen, session_id) that serves as inputs of the task spec."""
        if (body.get("consent") or {}).get("capture") is not True:
            raise ServiceError("consent_required", i18n.Msg("session.consent_required"), 400)

        def go():
            rec = self._sess(self.sessions.start, body.get("kind"), body.get("source") or {}, body.get("fps"), body.get("buffer_s"))
            input_id = new_id("in")
            meta = {"input_id": input_id, "kind": rec["kind"], "name": rec["label"], "origin": "session", "session_id": rec["session_id"],
                    "created_at": device.now(), "probe": {"decodable": True, "width": rec.get("width"), "height": rec.get("height"), "fps": rec["fps"]}}
            i18n.keep(meta, "name", i18n.kept(rec, "label"))             # the input name is also source text + a side field — lookups · run labels · plan sentences use it in the requested language
            self.store.put_input(meta)
            self.sessions.recs[rec["session_id"]]["input_id"] = input_id
            return self._session_out(rec["session_id"])
        return self._command("session.start", body, go, status=201, receipt=lambda o: {"session_id": o["session"]["session_id"], "input_id": o["session"].get("input_id")},
                             replay=lambda r: self._session_out(r.get("session_id")))

    def _session_out(self, session_id) -> dict:
        """Session start response: the session + (for an app-fed session) how to send frames and the token. The token is not kept in the receipt — it is taken only from the in-memory session."""
        sess = self._session_or_none(session_id)
        ing = self.sessions.ingest(session_id) if sess else None
        return {"session": sess, **({"ingest": i18n.resolve(ing)} if ing else {})}

    def push_session_frame(self, session_id: str, token, data: bytes) -> dict:
        """Put one frame captured by the app into the session buffer. Requires the token received when the session started."""
        return self._sess(self.sessions.push, session_id, token, data)

    def session_preview(self, body: dict) -> tuple[bytes, dict]:
        """One screen preview before starting a session, for picking a region (not saved). It captures the screen, so it needs the same consent as a session.
        body: {source: {mode: full|window, monitor?|window_id?}, max_side?, consent: {capture: true}, expected_server_instance_id?,
               select?: [px, py, pw, ph] (preview coordinates → also returned converted to a region rect)}"""
        from . import sessions
        if (body.get("consent") or {}).get("capture") is not True:
            raise ServiceError("consent_required", i18n.Msg("session.preview_consent_required"), 400)
        esid = body.get("expected_server_instance_id")
        if esid is not None and esid != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("request.other_server_expected"), 409, details={"server_instance_id": self.sid})
        data, info = self._sess(sessions.preview, body.get("source") or {}, body.get("max_side"))
        sel = body.get("select")
        if sel is not None:
            if not (isinstance(sel, list) and len(sel) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in sel) and sel[2] > 0 and sel[3] > 0):
                raise ServiceError("bad_request", i18n.Msg("session.preview_select_invalid"), 400)
            info["region_rect"] = sessions.region_from(info, *sel)
        return data, {**i18n.resolve(info), "server_instance_id": self.sid}       # names · notice sentences in the requested language

    def _session_or_none(self, session_id):
        try:
            return self.get_session(session_id)
        except ServiceError:
            return None

    def get_session(self, session_id: str) -> dict:
        return i18n.show({**self._sess(self.sessions.get, session_id), "server_instance_id": self.sid})   # session name in the requested language (side fields removed)

    def list_sessions(self) -> dict:
        return {"sessions": [i18n.show(s) for s in self._sess(self.sessions.list)]}

    def stop_session(self, session_id: str, body: dict | None = None) -> dict:
        return self._command("session.stop", body or {}, lambda: {"session": i18n.show(self._sess(self.sessions.stop, session_id, "user"))}, target=session_id,
                             receipt=lambda o: {"session_id": session_id, "state": (o["session"] or {}).get("state")},
                             replay=lambda r: {"session": self._session_or_none(session_id)})

    def session_frame(self, session_id: str, seconds_ago: float = 0.0) -> bytes:
        return self._sess(self.sessions.frame, session_id, float(seconds_ago or 0))[0]

    def session_frame_age(self, session_id: str) -> tuple[bytes, float]:
        """The newest frame of a live session and how many seconds ago it was captured (wall clock) — so 'the current scene' is not answered with a stale one"""
        data, e = self._sess(self.sessions.frame, session_id, 0.0)
        return data, max(0.0, time.time() - float(e["ts"]))

    def register_session_capture(self, session_id: str, seconds_ago=0.0) -> dict:
        """Capture at question time (live): pin the buffer frame of that moment as a photo input. Only then is it saved."""
        from datetime import datetime, timezone
        try:
            ago = float(seconds_ago or 0)
        except (TypeError, ValueError) as e:
            raise ServiceError("bad_request", i18n.Msg("input.seconds_ago_not_number"), 400) from e
        data, e = self._sess(self.sessions.frame, session_id, ago)
        rec = self.sessions.get(session_id)
        return self._register(data, f"{rec['kind']}_at_{e['t_rel']:.1f}s.jpg", "capture", len(data),
                              source={"session_id": session_id, "input_id": rec.get("input_id"), "kind": rec["kind"], "seq": e["seq"], "frame_index": e["seq"],
                                      "pts_s": e["t_rel"], "captured_at": datetime.fromtimestamp(e["ts"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})

    def register_session_clip(self, session_id: str, clip_s) -> dict:
        """Pin the last clip_s seconds of the buffer as a video input (analyse the scene that just went by through the video path). Frame index i is frame number source.seqs[i]."""
        import tempfile
        import cv2
        from . import sessions
        try:
            sec = float(clip_s)
        except (TypeError, ValueError) as e:
            raise ServiceError("bad_request", i18n.Msg("input.clip_seconds_not_number"), 400) from e
        if not 1.0 <= sec <= sessions.BUFFER_MAX:
            raise ServiceError("bad_request", i18n.Msg("input.clip_seconds_out_of_range", buffer_max=f"{sessions.BUFFER_MAX:g}"), 400)
        frames = self._sess(self.sessions.clip, session_id, sec)
        rec = self.sessions.get(session_id)
        imgs = [(cv2.imread(str(p), cv2.IMREAD_COLOR), seq, t_rel, ts) for p, seq, t_rel, ts in frames]
        imgs = [x for x in imgs if x[0] is not None]                      # drop frames pushed out of the buffer while reading
        if len(imgs) < 2:
            raise ServiceError("session_no_frames", i18n.Msg("session.clip_too_few_frames"), 409, retryable=True)
        h, w = imgs[0][0].shape[:2]
        dur = imgs[-1][3] - imgs[0][3]
        fps = round((len(imgs) - 1) / dur, 3) if dur > 0 else float(rec["fps"])
        tmp = Path(tempfile.NamedTemporaryFile(suffix=".mp4", dir=self.store.root, delete=False).name)
        try:
            vw = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
            for img, *_ in imgs:
                vw.write(img if img.shape[:2] == (h, w) else cv2.resize(img, (w, h)))
            vw.release()
            return self._register_video(tmp, f"{rec['kind']}_clip_{imgs[0][2]:.0f}-{imgs[-1][2]:.0f}s.mp4", "session_clip", move=True,
                                        source={"session_id": session_id, "input_id": rec.get("input_id"), "kind": rec["kind"], "seqs": [x[1] for x in imgs],
                                                "t_rel_start": imgs[0][2], "t_rel_end": imgs[-1][2], "fps": fps})
        finally:
            tmp.unlink(missing_ok=True)

    def register_capture(self, from_input: str, pts_s=None, frame_index=None) -> dict:
        """Capture at question time: pin one frame of a registered video as a photo input — from there on it follows the photo path as is.
        The origin (video input · frame number · time) is kept in input.source so a target picked here can be tracked in that video.
        The frame number matches the one the video run (worker) counts (if seeking drifts, it counts from the start)."""
        import cv2
        from . import improve
        src = self.store.get_input(from_input) if isinstance(from_input, str) and valid_id(from_input) else None
        if not src:
            raise ServiceError("input_not_found", i18n.Msg("input.not_found", input_id=str(from_input)), 404)
        if src["kind"] != "video":
            raise ServiceError("capture_source_not_supported", i18n.Msg("input.capture_source_not_video"), 400)
        pr = src.get("probe") or {}
        fps, total = float(pr.get("fps") or 0), int(pr.get("frames") or 0)
        if not pr.get("decodable") or fps <= 0:
            raise ServiceError("input_not_decodable", i18n.Msg("input.video_unreadable"), 422)
        try:
            fi = int(frame_index) if frame_index is not None else int(round(float(pts_s) * fps))
        except (TypeError, ValueError) as e:
            raise ServiceError("bad_request", i18n.Msg("input.capture_time_required"), 400) from e
        if fi < 0 or (total and fi >= total):
            raise ServiceError("capture_out_of_range", i18n.Msg("input.capture_time_out_of_range", max_s=f"{(total - 1) / fps:.2f}") if total else i18n.Msg("input.capture_time_out_of_range_unknown"), 400)
        img = improve.video_frame(str(self.store.input_dir(src["input_id"]) / src["file"]), fi)
        if img is None:
            raise ServiceError("capture_failed", i18n.Msg("input.frame_unreadable"), 422)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise ServiceError("capture_failed", i18n.Msg("input.frame_encode_failed"), 500)
        data = buf.tobytes()
        return self._register(data, f"{Path(src['name']).stem}_at_{fi / fps:.2f}s.jpg", "capture", len(data),   # no '@' (it reads like an email address)
                              source={"input_id": src["input_id"], "kind": "video", "frame_index": fi, "pts_s": round(fi / fps, 3), "sha256": src["sha256"]})

    def register_upload_file(self, name: str, fobj) -> dict:
        """multipart upload (file object). A video is not read whole into memory; it is moved to a temp file 8 MB at a time while its size is counted.
        A photo is read only up to the limit + 1 byte."""
        ext = Path(name or "").suffix.lower()
        if ext not in VIDEO_EXT:
            data = fobj.read(self.image_max_bytes + 1)
            return self._register(data if len(data) <= self.image_max_bytes else None, name or "upload", "upload", len(data))
        import tempfile
        out = tempfile.NamedTemporaryFile(suffix=ext, dir=self.store.root, delete=False)
        tmp, size = Path(out.name), 0
        try:
            with out:
                for chunk in iter(lambda: fobj.read(8 * 1024 * 1024), b""):
                    size += len(chunk)
                    if size > VIDEO_UPLOAD_MAX_BYTES:
                        raise ServiceError("input_too_large", i18n.Msg("input.video_upload_too_large", max_mb=str(VIDEO_UPLOAD_MAX_BYTES // 1024 ** 2)), 413)
                    out.write(chunk)
            return self._register_video(tmp, name, "upload", move=True)
        finally:
            tmp.unlink(missing_ok=True)

    def _register_video(self, src: Path, name: str, origin: str, move: bool = False, source: dict | None = None) -> dict:
        """Register a video: pin it with a hard link on the same file system, otherwise by copying. sha256 is computed by reading in pieces.
        A hard link changes too if the original is edited in place — the sha256 check right before the run blocks this with input_changed."""
        import hashlib
        import shutil
        size = src.stat().st_size
        if size > VIDEO_MAX_BYTES:
            raise ServiceError("input_too_large", i18n.Msg("input.video_too_large", max_gb=str(VIDEO_MAX_BYTES // 1024 ** 3)), 413)
        input_id = new_id("in")
        d = self.store.input_dir(input_id)
        d.mkdir(parents=True, exist_ok=True)
        ext = src.suffix.lower()
        dst = d / f"source{ext}"
        if move:
            shutil.move(str(src), dst)
        else:
            try:
                os.link(src, dst)
            except OSError:
                shutil.copyfile(src, dst)
        h = hashlib.sha256()
        with open(dst, "rb") as f:
            for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
                h.update(chunk)
        probe = {"decodable": False}
        try:
            import cv2
            cap = cv2.VideoCapture(str(dst))
            ok, fr = cap.read()
            fps, n = float(cap.get(cv2.CAP_PROP_FPS) or 0), int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            cap.release()
            if ok and fr is not None and fps > 0:
                probe = {"decodable": True, "width": int(fr.shape[1]), "height": int(fr.shape[0]), "fps": round(fps, 3), "frames": n,
                         "duration_s": round(n / fps, 2) if n else None}
        except Exception:                                                # noqa: BLE001
            pass
        safe = "".join(ch for ch in Path(name).name if ch.isprintable())[:200] or "video"
        meta = {"input_id": input_id, "kind": "video", "name": safe, "origin": origin, "sha256": h.hexdigest(), "size_bytes": size,
                "file": f"source{ext}", "created_at": device.now(), "probe": probe, **({"source": source} if source else {})}
        self.store.put_input(meta)
        return self._input_public(meta)

    def _register(self, data: bytes | None, name: str, origin: str, size: int, source: dict | None = None) -> dict:
        ext = Path(name).suffix.lower()
        if ext not in IMAGE_EXT:
            raise ServiceError("unsupported_media", i18n.Msg("input.unsupported_media", ext=ext or i18n.Msg("input.no_extension"), images=", ".join(sorted(IMAGE_EXT)), videos=", ".join(sorted(VIDEO_EXT))), 415)
        if data is None:
            raise ServiceError("input_too_large", i18n.Msg("input.image_too_large", max_mb=str(self.image_max_bytes // (1024 * 1024))), 413)
        sha = contract.sha256_bytes(data)
        input_id = new_id("in")
        d = self.store.input_dir(input_id)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"source{ext}").write_bytes(data)
        probe = {"decodable": False}
        try:
            import cv2
            import numpy as np
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                probe = {"decodable": True, "width": int(img.shape[1]), "height": int(img.shape[0])}
        except Exception:                                                # noqa: BLE001
            pass
        safe = "".join(ch for ch in Path(name).name if ch.isprintable())[:200] or "image"
        meta = {"input_id": input_id, "kind": "image", "name": safe, "origin": origin, "sha256": sha, "size_bytes": size,
                "file": f"source{ext}", "created_at": device.now(), "probe": probe, **({"source": source} if source else {})}
        self.store.put_input(meta)
        return self._input_public(meta)

    @staticmethod
    def _input_public(meta: dict) -> dict:
        return i18n.show({k: v for k, v in meta.items() if k != "file"})   # session input name in the requested language (side fields removed)

    def get_input(self, input_id: str) -> dict:
        m = self.store.get_input(input_id)
        if not m:
            raise ServiceError("input_not_found", i18n.Msg("input.not_found", input_id=str(input_id)), 404)
        out = self._input_public(m)
        if m.get("kind") in ("camera", "screen") and m.get("session_id"):
            # The size of a live input is unknown when the session starts (an app-fed session knows it only after the first frame) — a lookup carries the size the session knows now.
            # If the session has ended or has no frame yet, width·height stay null (both null = not known yet)
            sess = self._session_or_none(m["session_id"])
            if sess and sess.get("width") and sess.get("height"):
                out = {**out, "probe": {**(out.get("probe") or {}), "width": int(sess["width"]), "height": int(sess["height"])}}
        return out

    # ── tasks ──
    def put_task(self, task) -> dict:
        try:
            contract.validate("task", task)
        except contract.ContractError as e:
            raise ServiceError("task_invalid", i18n.Msg("task.format_error"), 422, details={"errors": e.errors}) from e
        issues = planner.task_issues(task, self.store.get_input)
        if issues:
            raise ServiceError("task_semantic_invalid", i18n.Msg("task.semantic_error"), 422, details={"issues": [planner.public_issue(x) for x in issues]})
        try:
            sha, created = self.store.put_task(task)
        except FileExistsError as e:
            raise ServiceError("task_id_conflict", i18n.Msg("task.id_conflict", task_id=str(task['task_id'])), 409) from e
        return {"task": task, "task_sha256": sha, "created": created}

    CLARIFY_TTL_S = 86400                                              # how long clarification records are kept (24 hours) — older ones are deleted
    CLARIFY_ID_RE = re.compile(r"clar_[0-9a-f]{24}")                   # checked with fullmatch (a trailing newline is also malformed)
    OPTION_ID_RE = re.compile(r"opt_[0-9a-f]{12}")

    def interpret(self, text: str, input_id: str, llm: str | None = None, selection: str | None = None, example: str | None = None,
                  identity: str | None = None, reply: str | None = None, clarification_id: str | None = None, option_id: str | None = None) -> tuple[dict, int]:
        """Natural language → TaskSpec (saved) or a clarification question. → (data, HTTP status). llm = auto | external | local (the server interpreter interprets it).
        selection = the target the user picked ('<run_id>:<object_id>' | 'box:…@seconds') — if the request points at 'this one / number N', it becomes a selected condition.
        clarification_id · option_id: the answer picked for a clarification — the server appends the stored source meaning of that option as reply (the interpreter input is byte-identical
        to old apps sending the option text as reply). reply then carries only what the user wrote in addition. Sentences in the response (written by the server) are in the request language — text the model wrote and the words of the user stay as is."""
        if not isinstance(text, str) or not text.strip():
            raise ServiceError("bad_request", i18n.Msg("interpret.text_empty"), 400)
        if reply is not None and not isinstance(reply, str):
            raise ServiceError("bad_request", i18n.Msg("interpret.reply_not_string"), 400)
        try:                                                            # do not accept characters that cannot be recorded (unpaired surrogates) — the request text ends up in task · clarification fingerprints (the old version gave a 500 on save)
            json.dumps([text, reply, selection, example, identity, clarification_id, option_id], ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError):
            raise ServiceError("bad_request", i18n.Msg("command.body_not_text"), 400) from None
        request_text = text.strip()
        inp = self.store.get_input(input_id or "")                     # the input first — a missing (malformed) input is 404 as in the old version, before looking at the clarification ID
        if inp is None:
            raise ServiceError("input_not_found", i18n.Msg("interpret.input_required"), 404)
        ctx = self._clarify_context(request_text, input_id, selection, example, identity)
        applied = None
        if clarification_id is not None or option_id is not None:     # the answer picked for a clarification — the other checks (selected target · person policy) are redone below unchanged
            reply, applied = self._clarification_answer(ctx, reply, clarification_id, option_id)
        prior = interpret.norm_reply(reply)
        text = interpret.with_reply(text, reply)                         # if a clarification was answered, append it to the request and interpret again (it also stays in the saved request text)
        if self.interpreter is None:
            raise ServiceError("llm_unavailable", i18n.Msg("interpret.no_llm_configured"), 503)
        sel = None
        if selection:
            if inp["kind"] != "video":
                raise ServiceError("selection_not_supported", i18n.Msg("interpret.selection_needs_video"), 400)
            sel = self._resolve_selection(inp, str(selection))
            if sel.get("error"):
                raise ServiceError(sel["error"][0], sel["error"][1], 400)
        exm = None
        if example:                                                    # reference image — "find the same thing as in this image"
            got = self._resolve_example(inp, str(example))
            if got.get("error"):
                raise ServiceError(got["error"][0], got["error"][1], 400)
            exm = str(example).strip()
        idn = None
        if identity:                                                   # reference person — "how often does this person appear?" Only the anonymous ID goes to the LLM
            got = self._resolve_identity(str(identity), inp["kind"] in ("camera", "screen"))
            if got.get("error"):
                raise ServiceError(got["error"][0], got["error"][1], 409 if got["error"][0].startswith("policy_") else 400)
            idn = got["person_id"]
        caps = self.capabilities()
        feedback, previous, model, attempts, via = None, None, None, 0, {}
        task_id = new_id("task")
        soft_retried, soft = False, []
        json_feedback = [{"kind": "json", "message": KO["TaskService.interpret.1"], "_user": i18n.Msg("interpret.feedback.json")}]
        for attempts in range(1, interpret.MAX_ATTEMPTS + 1):
            try:
                msgs = interpret.messages_for(text.strip(), inp["kind"], caps, feedback, previous, selection=sel, example=exm, identity=idn,
                                              lang=i18n.current())    # shown text (summary · assumptions · clarification) in the language of this request — for Korean or header-less requests the instructions stay unchanged
                got = self.interpreter(msgs, llm) if llm is not None else self.interpreter(msgs)
                if isinstance(got, dict):                               # server interpreter: {text, model, profile, fallback?}
                    raw, model = got["text"], got.get("model")
                    via = {k: got[k] for k in ("profile", "fallback") if k in got}
                else:                                                   # (text, model)
                    (raw, model), via = got, {}
            except ServiceError:
                raise
            except Exception as e:                                       # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"
                if "429" in msg and any(k in msg.lower() for k in ("credit", "quota", "billing")):   # retrying will not help — a billing/quota problem
                    raise ServiceError("llm_quota_exhausted", i18n.Msg("interpret.llm_quota_exhausted"),
                                       503, retryable=False, details={"provider_message": msg[:300]}) from e
                raise ServiceError("llm_failed", i18n.Msg("interpret.llm_failed", detail=str(msg)[:489]), 502, retryable=True) from e
            previous = raw
            try:
                ans = json.loads(raw, parse_constant=_no_json_constant, parse_float=_finite_float)   # NaN · Infinity · overflowing numbers are not JSON (if accepted, the saved task blows up in responses)
                json.dumps(ans, ensure_ascii=False).encode("utf-8")      # characters that cannot be recorded (unpaired surrogates) too — writing the task · note would blow up
            except (ValueError, RecursionError):
                ans = None
            if not isinstance(ans, dict):                               # not JSON or not an object (scalar · list — the old version gave a 500 without an envelope for non-objects)
                feedback = json_feedback
                continue
            meta = {"source": "llm", "model": model, "attempts": attempts, **via}
            if ans.get("kind") == "clarify" and isinstance(ans.get("question"), str) and ans["question"].strip():
                code = "inexpressible_request" if ans.get("reason") == "inexpressible" else "ambiguous_request"   # tell what cannot be done apart from what is ambiguous
                opts = interpret.clean_options(ans.get("options"))
                q = ans["question"].strip()
                return self._clarify(meta, "model", code, code, q, q, opts, opts, ctx, prior), 200
            if ans.get("kind") != "task" or (ans.get("task") and not isinstance(ans.get("task"), dict)):   # the task is not an object (string · number — the old version crashed)
                feedback = [{"kind": "shape", "message": KO["TaskService.interpret.2"], "_user": i18n.Msg("interpret.feedback.shape")}]
                continue
            said_names = {r.get("role_id"): r.get("concept") for r in ((ans.get("task") or {}).get("roles") or []) if isinstance(r, dict)}   # the model's own target names, before the server's repairs rename them ('woman' → person + gender)
            task, repairs = interpret.assemble(ans, task_id, text.strip(), inp)
            feedback = interpret.check(task, self.store.get_input)
            unused = [f for f in feedback if f.get("code") == "unused_role"]
            if unused and (len(unused) == len(feedback) or attempts >= interpret.MAX_ATTEMPTS):   # an inexpressible request — asking for a rewrite would just drop one side. Ask back
                # (with other issues too — a parent id that does not exist — the rewrite comes first: fixing those may join the roles)
                names = list(dict.fromkeys(str(said_names.get(r.get("role_id")) or r["concept"]) for r in task.get("roles", [])))
                verb = KO["TaskService.interpret.3"] if task.get("action") == "count" else KO["TaskService.interpret.4"] if task.get("action") == "track" else KO["TaskService.interpret.5"]
                q = i18n.ko_text(i18n.Msg("interpret.clarify.unused_role", names=' · '.join(names)))   # the Korean side is Korean on any server
                question = i18n.forms(q, i18n.Msg("interpret.clarify.unused_role", names=", ".join(str(n) for n in names)))   # Korean keeps the original text as is
                replies = [f"{n}{KO['TaskService.interpret.6']}{verb}" for n in names][:8]
                labels = [i18n.forms(r, i18n.Msg("interpret.choice.only_count", target=str(n)) if task.get("action") == "count"
                                     else i18n.Msg("interpret.choice.only_track", target=str(n)) if task.get("action") == "track"
                                     else i18n.Msg("interpret.choice.only_find", target=str(n))) for r, n in zip(replies, names)]
                return self._clarify(meta, "server", "unused_role", "inexpressible_request", question,
                                     planner.public_issue(unused[0])["message"], replies, labels, ctx, prior), 200
            if feedback:
                continue
            left = interpret.unexpressed_parts(ans)                    # parts of the request the spec could not hold — not dropped; they are carried to the end as warnings and in the quality notes of the plan
            left_m = interpret.unexpressed_part_msgs(ans)              # same order as left — the sentence if the server composed and added that part (None otherwise)
            said = interpret.declared_parts(ans)                       # of those, the ones the model declared itself — the omission check counts only these as 'declared' (not phrases the server found and added)
            back = interpret.backdrop_parts(ans)                       # parts treated as background — words that occur only there are not counted as omissions
            soft = interpret.coverage_gaps(task, said, back) + interpret.value_gaps(task, said, back)
            if soft and not soft_retried and attempts < interpret.MAX_ATTEMPTS:   # ask for one rewrite
                soft_retried = True
                feedback = [{"kind": "semantic", **x} for x in soft]
                continue
            hard = interpret.blocking_gaps(task, soft)                 # omissions to stop and ask about (attribute values · colors · constraints, targets turned into a broad category). Other target words are only reported as warnings
            if hard:                                                    # words of the request are still missing — do not accept silently
                words = interpret.gap_words(hard)
                if f"\n{interpret.FOLLOW_UP}:" not in text:              # the first time, stop and ask. If they remain after the user answered (follow-up), declare them as missing parts and accept
                    names = " · ".join(f"'{w}'" for w in words[:6]) or i18n.ko_text(i18n.Msg("interpret.clarify.some_parts"))
                    q = i18n.ko_text(i18n.Msg("interpret.clarify.incomplete", words=str(names)))   # the Korean side is Korean on any server
                    question = i18n.forms(q, i18n.Msg("interpret.clarify.incomplete", words=", ".join(f"'{w}'" for w in words[:6]) or i18n.Msg("interpret.clarify.some_parts")))
                    replies = [f"'{w}{KO['TaskService.interpret.7']}" for w in words[:3]]
                    labels = [i18n.forms(r, i18n.Msg("interpret.choice.proceed_without", word=str(w))) for r, w in zip(replies, words[:3])]
                    return self._clarify({**meta, "warnings": [planner.public_issue(x) for x in soft]}, "server", "interpretation_incomplete",
                                         "interpretation_incomplete", question, planner.public_issue(hard[0])["message"], replies, labels, ctx, prior), 200
            own = interpret.unexpressed_warnings(left, left_m)         # warnings for the parts the LLM declared itself (words the check caught are already reported by soft)
            left = left + [w for w in interpret.gap_words(hard) if not any(w in part for part in left)]
            left_m = left_m + [None] * (len(left) - len(left_m))
            hints = interpret.unexpressed_hints(task, left, left_m)      # same order · length as left — parts that may have been captured by a text condition (warnings · verdicts unchanged)
            note = None
            if left:                                                    # compose the note and try writing it as JSON before saving the task — so no task is left without its note
                um = {str(i): m.as_dict() for i, m in enumerate(left_m) if isinstance(m, i18n.Msg)}
                note = {"unexpressed": left, **({"unexpressed_msgs": um} if um else {}), **({"unexpressed_hints": hints} if any(hints) else {})}
                json.dumps(note, ensure_ascii=False).encode("utf-8")
            out = self.put_task(task)
            if any(hints):                                              # bind to the task fingerprint — so old hints are not used for another task (an edited request)
                hints = [dict(h, task_sha256=out["task_sha256"]) if h else None for h in hints]
                note["unexpressed_hints"] = hints
            warns = soft + own
            if note:
                self.store.put_task_note(task_id, note)
            echo = self._reply_echo(prior, applied)
            meta.update(summary=str(ans.get("summary") or "")[:500], assumptions=interpret.clean_assumptions(ans.get("assumptions")),
                        repairs=repairs, **({"unexpressed": [i18n.forms(x if i18n.DEFAULT == i18n.KO else m.text(i18n.KO), m) if isinstance(m, i18n.Msg) else x   # the Korean side is Korean on any server
                                                             for x, m in zip(left, left_m)],
                                             "unexpressed_hints": hints} if left else {}),
                        **({"warnings": [planner.public_issue(x) for x in warns]} if warns else {}), **({"reply": echo} if echo else {}))
            return i18n.resolve({**out, "interpretation": meta}), 201
        raise ServiceError("interpretation_invalid", i18n.Msg("interpret.spec_invalid_after_attempts", attempts=str(attempts)),
                           422, details={"errors": [planner.public_issue(x) for x in (feedback or [])], "attempts": attempts, "model": model, **via})

    @staticmethod
    def _clarify_context(text: str, input_id, selection, example, identity) -> str:
        """Fingerprint of the context a clarification is bound to — the original request (before the clarification answer was appended) · input · selected target · reference image · reference person. Only the fingerprint is kept, not the text."""
        norm = lambda v: (str(v).strip() or None) if v is not None else None      # noqa: E731 — treat missing and empty text the same
        ctx = {"text": str(text).strip(), "input_id": str(input_id or ""), "selection": norm(selection), "example": norm(example), "identity": norm(identity)}
        return contract.sha256_bytes(json.dumps(ctx, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())

    def _clarify(self, meta: dict, origin: str, reason: str, code: str, question, reason_message, replies: list, labels: list, ctx: str, prior: str) -> dict:
        """Clarification response (200). question is a sentence (request language) if the server wrote it, as is if the model wrote it. options (old field) are the source text to send back, as is —
        old apps send this text back as reply (translating it would make the interpreter input differ per language). New fields: origin · reason · clarification_id · choices[{option_id, label}]."""
        clar = {"question": question, "options": list(replies), "origin": origin, "reason": reason}
        saved = self._save_clarification(origin, reason, question, replies, labels, ctx, prior)
        if saved:                                                       # if it could not be saved, no ID (answer with the old reply)
            rec, shown = saved
            clar.update(clarification_id=rec["clarification_id"], choices=[{"option_id": c["option_id"], "label": lb} for c, lb in zip(rec["choices"], shown)])
        return i18n.resolve({"task": None, "clarification": clar,
                             "readiness": {"state": "needs_clarification", "reasons": [{"code": code, "message": reason_message}]}, "interpretation": meta})

    def _save_clarification(self, origin: str, reason: str, question, replies: list, labels: list, ctx: str, prior: str):
        """Store a clarification record → (record, names to show in the response) or None. IDs are not built from translated text or display order:
        clarification_id = fingerprint of the context fingerprint · earlier answers · origin · reason · source question · source options (sorted), option_id = fingerprint of that ID · the source option.
        The text (request sentence) is not stored — only the source meaning of the options (the text to send back) and fingerprints."""
        uniq, seen = [], set()
        for r, lb in zip(replies, labels):
            if isinstance(r, str) and r.strip() and r not in seen:
                seen.add(r)
                uniq.append((r, lb))
        h = lambda x: contract.sha256_bytes(json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())   # noqa: E731
        qsrc = i18n.source_text(question) if isinstance(question, i18n.Msg) else str(question)
        cid = "clar_" + h({"context": ctx, "prior": h(prior) if prior else None, "origin": origin, "reason": reason, "question": qsrc,
                           "replies": sorted(r for r, _ in uniq)})[:24]
        choices = []
        for r, lb in uniq:
            echo = {interpret.norm_reply(r)} | ({interpret.norm_reply(lb.text(lg)) for lg in i18n.LANGS} if isinstance(lb, i18n.Msg) else set())
            choices.append({"option_id": "opt_" + h({"clarification_id": cid, "reply": r})[:12], "reply": r,
                            **({"label_msg": lb.as_dict()} if isinstance(lb, i18n.Msg) else {}), "echo": sorted(echo)})
        rec = {"clarification_id": cid, "created_at": device.now(), "expires": time.time() + self.CLARIFY_TTL_S, "origin": origin, "reason": reason,
               "context": ctx, "prior": h(prior) if prior else None, "choices": choices}
        try:
            self.store.put_clarification(rec)
        except Exception:                                               # noqa: BLE001 — if the record cannot be kept, ask without an ID (answered with the old reply)
            return None
        return rec, [lb for _, lb in uniq]

    def _clarification_answer(self, ctx: str, reply, clarification_id, option_id) -> tuple:
        """Answer picked for a clarification → (answer to append for interpretation, applied ID). Resolved through the stored meaning — choices that are stale or belong to another question · another request are rejected with a code."""
        if option_id is not None and clarification_id is None:
            raise ServiceError("clarification_id_required", i18n.Msg("interpret.clarification.id_required"), 400)
        if not isinstance(clarification_id, str) or not self.CLARIFY_ID_RE.fullmatch(clarification_id):
            raise ServiceError("clarification_id_invalid", i18n.Msg("interpret.clarification.id_invalid"), 400)
        if option_id is not None and (not isinstance(option_id, str) or not self.OPTION_ID_RE.fullmatch(option_id)):
            raise ServiceError("option_id_invalid", i18n.Msg("interpret.clarification.option_id_invalid"), 400)
        extra = interpret.norm_reply(reply)
        if option_id is None and not extra:
            raise ServiceError("clarification_answer_required", i18n.Msg("interpret.clarification.answer_required"), 400)
        rec = self.store.get_clarification(clarification_id)
        if rec is None:
            raise ServiceError("clarification_not_found", i18n.Msg("interpret.clarification.not_found", clarification_id=str(clarification_id)), 404)
        if not live_until(rec.get("expires"), time.time()):
            self.store.remove_clarification(clarification_id)
            raise ServiceError("clarification_expired", i18n.Msg("interpret.clarification.expired"), 409)
        if rec.get("context") != ctx:
            raise ServiceError("clarification_mismatch", i18n.Msg("interpret.clarification.mismatch"), 409)
        applied = {"clarification_id": clarification_id}
        if option_id is None:
            return extra, applied
        ch = next((c for c in (rec.get("choices") if isinstance(rec.get("choices"), list) else []) if isinstance(c, dict) and c.get("option_id") == option_id), None)
        if ch is None or not isinstance(ch.get("reply"), str) or not ch["reply"].strip():
            raise ServiceError("clarification_option_not_found", i18n.Msg("interpret.clarification.option_not_found"), 400)
        if not _utf8(ch["reply"]):                                      # unrecordable characters in a hand-edited record — treat it as an unreadable record (before calling the interpreter)
            raise ServiceError("clarification_not_found", i18n.Msg("interpret.clarification.not_found", clarification_id=str(clarification_id)), 404)
        echo = {e for e in (ch.get("echo") if isinstance(ch.get("echo"), list) else []) if isinstance(e, str)}
        label = ch["reply"]
        try:
            lm = i18n.stored(ch.get("label_msg")) if ch.get("label_msg") else None
            if lm is not None:
                echo |= {interpret.norm_reply(lm.text(lg)) for lg in i18n.LANGS}
                shown = lm.text()                                       # the shown name is resolved once here (request language) — not resolved again in the response
                label = shown if _utf8(shown) else label
        except RecursionError:                                          # a too-deeply nested name in a hand-edited record — only the source meaning, no name
            pass
        if extra and extra in echo:
            extra = ""                                                  # the name of the picked option (in any language) typed back as is — not additional words
        out = ch["reply"] + (" " + extra if extra else "")
        if extra and len(interpret.norm_reply(out, cut=False)) > interpret.REPLY_MAX:   # only when there are additional words — a single long option is cut when appended, as on the old path
            raise ServiceError("reply_too_long", i18n.Msg("interpret.clarification.reply_too_long", max=str(interpret.REPLY_MAX)), 400)
        applied.update(option_id=option_id, label=label)
        return out, applied

    @staticmethod
    def _reply_echo(prior: str, applied) -> dict | None:
        """The 'answer attached to this task' carried in the 201 — so the app can show the saved request (original request + follow-up marker + answer) split apart without parsing the marker"""
        if not prior:
            return None
        return {"text": prior, **({k: applied[k] for k in ("clarification_id", "option_id", "label") if k in applied} if applied else {})}

    def get_task(self, task_id: str) -> dict:
        t, sha = self.store.get_task(task_id)
        if t is None:
            raise ServiceError("task_not_found", i18n.Msg("task.not_found", task_id=str(task_id)), 404)
        return {"task": t, "task_sha256": sha}

    # ── plans ──
    def make_plan(self, task_id: str, plan_id: str | None = None, overrides: dict | None = None, expected_base_revision: int | None = None,
                  expected_server_instance_id: str | None = None) -> dict:
        """With plan_id, a new revision of the same plan. overrides allow only permitted changes to how it runs (planner.PLAN_EDITS) — they do not change the task intent.
        If expected_base_revision differs from the current latest revision, 409 — so it does not overwrite a plan another screen or client edited first."""
        if expected_server_instance_id is not None and expected_server_instance_id != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.other_server_expected"), 409, details={"server_instance_id": self.sid})
        ov = {}
        for k, v in (overrides or {}).items():
            spec = planner.PLAN_EDITS.get(k)
            if spec is None:
                raise ServiceError("edit_not_allowed", i18n.Msg("plan.edit_not_allowed", field=str(k)), 400, details={"allowed": planner.plan_edits()})
            if "values" in spec and v not in spec["values"] or "min" in spec and not (isinstance(v, (int, float)) and not isinstance(v, bool)
                                                                                    and spec["min"] <= v <= spec["max"]):
                raise ServiceError("edit_value_invalid", i18n.Msg("plan.edit_value_out_of_range", field=str(k), given=f"{v!r}"), 400, details={"allowed": {k: planner.plan_edits()[k]}})
            ov[k] = v
        if ov and not plan_id:
            raise ServiceError("bad_request", i18n.Msg("plan.overrides_need_plan_id"), 400)
        task, tsha = self.store.get_task(task_id)
        if task is None:
            raise ServiceError("task_not_found", i18n.Msg("task.not_found", task_id=str(task_id)), 404)
        inp = self.store.get_input(task["inputs"][0]["input_id"])
        if inp is None:
            raise ServiceError("input_not_found", i18n.Msg("plan.input_gone"), 409)
        with self.lock:
            if plan_id:
                old, _ = self.store.get_plan(plan_id)
                if old is None:
                    raise ServiceError("plan_not_found", i18n.Msg("plan.not_found", plan_id=str(plan_id)), 404)
                if old["task_id"] != task_id:
                    raise ServiceError("plan_task_mismatch", i18n.Msg("plan.belongs_to_other_task"), 409)
                latest = self.store.latest_revision(plan_id)
                if expected_base_revision is not None and expected_base_revision != latest:
                    raise ServiceError("plan_revision_conflict", i18n.Msg("plan.changed_meanwhile", latest=str(latest)), 409,
                                       details={"latest_revision": latest})
                rev = latest + 1
            else:
                plan_id, rev = new_id("plan"), 1
            side = {}                                                  # what to keep beside the plan (message IDs and values · facts outside the plan) — goes to the side file of the revision
            plan, readiness = planner.build(task, tsha, inp, plan_id, rev, overrides=ov or None,
                                            resolve_selection=lambda v: self._resolve_selection(inp, v),
                                            resolve_example=lambda v: self._resolve_example(inp, v),
                                            resolve_identity=self._resolve_identity, resolve_person_phrase=self._resolve_person_phrase, side=side)
            if plan is None:                                           # if the edit is not runnable, no new revision is created
                return {"task_id": task_id, "plan": None, "plan_sha256": None, "readiness": readiness, "plan_facts": None,
                        **({"applied_overrides": ov} if ov else {})}
            note = self.store.get_task_note(task_id) or {}
            plan = planner.with_unexpressed(plan, note.get("unexpressed"), side=side, msgs=note.get("unexpressed_msgs"), hints=self._note_hints(note, task, tsha))
            psha = self.store.put_plan(plan)
            self._put_plan_side(plan, side)
        return {"task_id": task_id, "plan": plan, "plan_sha256": psha, "readiness": plan["readiness"],
                "plan_facts": self._plan_facts(plan["plan_id"], plan["plan_revision"]), **({"applied_overrides": ov} if ov else {})}

    def _put_plan_side(self, plan: dict, side: dict):
        """Side file of a plan revision — message IDs and values (messages) · facts outside the plan (facts). Written after the plan document (if it cannot be written, the source text goes out as is and the facts are 'not recorded')."""
        box = {"messages": side.get("messages") if isinstance(side.get("messages"), dict) else {},
               "facts": side.get("facts") if isinstance(side.get("facts"), dict) else {}}
        try:
            self.store.put_plan_side(plan["plan_id"], plan["plan_revision"], box)
        except OSError as e:
            print(f"[tasks] warning: could not write the side file of plan {plan['plan_id']} r{plan['plan_revision']}: {type(e).__name__}: {e}", file=sys.stderr)

    def _plan_facts(self, plan_id: str, revision) -> dict:
        """Facts outside the plan (plan_facts) — exactly as stored when that plan revision was made (not recounted from the current settings · reference list).
        excluded_references: the number of internet-collected references this plan does not use — 0 means nothing excluded (also 0 for plans without an identity condition).
        excluded_by (only when something is excluded): the switch that caused it — collect_enabled (internet collection off or awaiting renewed consent: recorded video · photo · live alike) ·
        collected_realtime_enabled (live input while 'live identification with collected references' is off). Earlier versions had only the latter reason (no field).
        Without stored facts (plans made before this field existed · plans whose side file could not be written) the field is absent — distinct from 0."""
        f = self.store.get_plan_side(plan_id, revision).get("facts")
        n = f.get("excluded_references") if isinstance(f, dict) else None
        by = f.get("excluded_by") if isinstance(f, dict) else None
        ok = isinstance(n, int) and not isinstance(n, bool) and n >= 0
        return {"plan_id": plan_id, "plan_revision": revision, **({"excluded_references": n} if ok else {}),
                **({"excluded_by": by} if ok and n and by in ("collect_enabled", "collected_realtime_enabled") else {})}

    def shown_plan(self, data):
        """Plan response (plan · readiness …) → what goes into the response: the server sentences written in the plan (readiness reasons · alternatives · quality notes · license duties and basis) in the language of this request —
        the IDs and values are in the side file of the plan revision. readiness carries the same text as plan.readiness (the app compares the two). The saved plan and its fingerprint stay in the source text.
        A reader in the language each place was written in (i18n.written_in — a Korean reader of a Korean server's plans) · old plans without a side file · places whose text has since changed keep the written text.
        Without a plan (unsupported) it is returned as is — its reason is already in the request language."""
        plan = data.get("plan") if isinstance(data, dict) else None
        if not isinstance(plan, dict) or (i18n.DEFAULT == i18n.KO and i18n.current() in (None, i18n.KO)):   # a Korean reader of a Korean server: as before
            return data
        msgs = self.store.get_plan_side(str(plan.get("plan_id") or ""), plan.get("plan_revision")).get("messages")
        side = msgs if isinstance(msgs, dict) else {}
        if i18n.in_reader_language(side):                              # nothing to render again for this reader (readiness is plan.readiness itself)
            return data
        shown = i18n.show(plan, side=side)
        return {**data, "plan": shown, **({"readiness": shown.get("readiness")} if "readiness" in data else {})}

    def _resolve_selection(self, inp: dict, value: str) -> dict:
        """Selected target value → the frame number · box in this video. '<run_id>:<object_id>' (an object found in a capture of this video, or a target of a run on this video)
        or 'box:x1,y1,x2,y2@seconds'. If it cannot be resolved, {"error": (code, reason)}. The resolved value is pinned in the plan."""
        pr = inp.get("probe") or {}
        fps, total = float(pr.get("fps") or 0), int(pr.get("frames") or 0)
        v = (value or "").strip()
        live = inp["kind"] in ("camera", "screen")
        if live and v.startswith("box:"):
            return {"error": ("selection_invalid", i18n.Msg("condition.selected.live_needs_object"))}
        if fps <= 0:
            return {"error": ("input_not_decodable", i18n.Msg("condition.selected.frame_rate_unknown"))}
        m = re.fullmatch(r"box:\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*@\s*(\d+(?:\.\d+)?)\s*s?", v)
        if m:
            x1, y1, x2, y2 = (int(m.group(i)) for i in range(1, 5))
            fi = int(round(float(m.group(5)) * fps))
            if not (0 <= x1 < x2 <= int(pr.get("width") or 0) and 0 <= y1 < y2 <= int(pr.get("height") or 0)):
                return {"error": ("selection_invalid", i18n.Msg("condition.selected.box_outside_video"))}
            if total and fi >= total:
                return {"error": ("selection_invalid", i18n.Msg("condition.selected.time_outside_video"))}
            return {"frame_index": fi, "pts_s": round(fi / fps, 3), "bbox": [x1, y1, x2, y2], "value": v}
        run_id, _, oid = v.partition(":")
        if not (valid_id(run_id) and valid_id(oid)):
            return {"error": ("selection_invalid", i18n.Msg("condition.selected.value_malformed"))}
        run = self.store.get_run(run_id)
        if not run or run.get("state") != "succeeded":
            return {"error": ("selection_not_found", i18n.Msg("condition.selected.run_not_succeeded", run_id=str(run_id)))}
        det = next((it for it in ((run.get("result") or {}).get("data") or {}).get("items", [])
                    if it["kind"] == "detection" and it["object_ref"]["object_id"] == oid), None)
        if det is None:
            return {"error": ("selection_not_found", i18n.Msg("condition.selected.object_not_in_run", object_id=str(oid)))}
        src = self.store.get_input(det["frame_ref"]["input_id"]) or {}
        ssrc, isrc = src.get("source") or {}, inp.get("source") or {}
        if src.get("input_id") == inp["input_id"]:                      # a target of a run on this video (session) (representative scene)
            fi = int(det["frame_ref"]["frame_index"])
        elif ssrc.get("input_id") == inp["input_id"] and "frame_index" in ssrc:   # an object of a photo captured from this video · this session
            fi = int(ssrc["frame_index"])
        elif ssrc.get("session_id") and ssrc.get("session_id") == isrc.get("session_id") and ssrc.get("seq") in (isrc.get("seqs") or []):
            fi = isrc["seqs"].index(ssrc["seq"])                         # a capture from the same session → frame index in the clip made from that session
        else:
            return {"error": ("selection_not_in_input", i18n.Msg("condition.selected.not_from_this_input"))}
        return {"frame_index": fi, "pts_s": float(ssrc["pts_s"]) if live and "pts_s" in ssrc else round(fi / fps, 3),
                "bbox": [int(x) for x in det["bbox"]], "label": str(det["label"]), "value": v,
                "from": {"run_id": run_id, "object_id": oid, "input_id": det["frame_ref"]["input_id"]}}

    def _resolve_example(self, inp: dict, value: str) -> dict:
        """Reference image value → {input_id, sha256, bbox?}. '<photo input_id>' or '<photo input_id>#x1,y1,x2,y2' (that region only).
        If it cannot be resolved, {"error": (code, reason)}. The resolved value (content hash included) is pinned in the plan."""
        m = re.fullmatch(r"\s*([A-Za-z0-9_\-]+)\s*(?:#\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+))?\s*", value or "")
        if not m or not valid_id(m.group(1)):
            return {"error": ("example_invalid", i18n.Msg("condition.example.value_malformed"))}
        ref = self.store.get_input(m.group(1))
        if ref is None:
            return {"error": ("example_not_found", i18n.Msg("condition.example.input_not_found", input_id=str(m.group(1))))}
        if ref["kind"] != "image":
            return {"error": ("example_invalid", i18n.Msg("condition.example.must_be_photo"))}
        if ref["input_id"] == inp["input_id"]:
            return {"error": ("example_invalid", i18n.Msg("condition.example.same_as_input"))}
        out = {"input_id": ref["input_id"], "sha256": ref["sha256"]}
        if m.group(2) is not None:
            x1, y1, x2, y2 = (int(m.group(i)) for i in range(2, 6))
            pr = ref.get("probe") or {}
            w, h = int(pr.get("width") or ref.get("width") or 0), int(pr.get("height") or ref.get("height") or 0)
            if not (0 <= x1 < x2 and 0 <= y1 < y2) or (w and x2 > w) or (h and y2 > h) or x2 - x1 < 16 or y2 - y1 < 16:
                return {"error": ("example_invalid", i18n.Msg("condition.example.region_invalid"))}
            out["bbox"] = [x1, y1, x2, y2]
        return out

    # ── real-person identification — safeguards are in identity.py. Turning it on · registering references only by the user in the app (MCP has no tool for it) ──
    def _idcall(self, fn):
        try:
            return fn()
        except _identity.IdentityError as e:
            raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e

    def _identity_purge(self, force: bool = False):
        """Delete references · identification results past their retention period and expired collection candidates — only when 10 minutes have passed since the previous cleanup (30 seconds if undeleted leftovers remain).
        Each step runs separately — if one step breaks the next still runs, and the broken step is reported via retention_incomplete.check_failed in the status and in the audit log."""
        if not force and time.time() - self._id_purged < (30 if self.identity.overdue() else 600):
            return
        self._id_purged = time.time()
        errors = []

        def step(name, fn):
            try:
                return fn()
            except Exception as e:                                     # noqa: BLE001 — so a cleanup failure does not block the service (it is reported instead)
                errors.append(f"{name}:{type(e).__name__}")

        def discard_off():
            with self.identity.lock:                                   # decide and discard under one lock — so a collection turned on and started in between is not discarded
                sw = self.identity.settings()["switches"]
                if not sw["collect_enabled"]["stored"] or not sw["enabled"]["stored"]:
                    self.collector.discard_all("disabled")             # delete candidates of a disabled collection that were left over from an earlier deletion
        if force or self.identity.runs_index_empty():                  # at server start · when the list is missing or empty — add the identification runs in the runs folder that are not in the list
            def adopt():
                found, unknown = self._identity_runs_on_disk()
                self.identity.adopt_runs(found)
                if unknown:                                            # runs whose plan cannot be read, so it is unknown whether they are identification runs — report them, do not delete
                    errors.append("adopt:plan_unreadable")
            step("adopt", adopt)
        gone = step("purge", lambda: self.identity.purge(self._remove_identity_run)) or {}
        errors += gone.get("errors") or []
        if gone.get("persons"):                                        # stop runs that were looking for a person deleted after the retention period
            step("stop_runs", lambda: self._stop_identity_runs(person_ids=gone["persons"]))
        step("discard", discard_off)
        step("expire", self.collector.expire)                          # delete unpicked collection candidates after 24 hours (crops without metadata too)
        step("report", lambda: self.identity.note_cleanup_errors(errors))

    def _remove_identity_run(self, run_id: str):
        """Delete the results · evidence of an identification run past its retention period entirely → True (the folder is really gone) · None (still running — next cleanup) ·
        False (leftovers remain — again at the next cleanup) · "unlisted" (the list is broken and this is not a run ID — nothing outside the runs folder is deleted; it is only removed from the list).
        The folder is first renamed to a name that cannot be a run ID (.purge_<id>) and then deleted — even if not everything can be deleted, a half-deleted run does not show up in lookups · evidence images
        (otherwise an identification run with only run.json deleted would look like 'not an identification run' and serve unblurred evidence). If the rename fails, nothing is deleted until next time."""
        if not valid_id(run_id):
            return "unlisted"
        run = self.store.get_run(run_id)
        if isinstance(run, dict) and run.get("state") in LIVE:          # if the record is not an object, it is not a running run
            return None
        d = self.store.run_dir(run_id)
        trash = d.with_name(".purge_" + run_id)
        if os.path.lexists(d):
            if os.path.lexists(trash) and not _identity._rmtree_ok(trash):
                return False
            try:
                os.replace(d, trash)
            except OSError:
                return False
        return _identity._rmtree_ok(trash)

    def _plan_of(self, run_id: str):
        """The plan of a run → dict, None if it cannot be read (run record · plan missing or broken · permissions)"""
        run = self.store.get_run(run_id)
        try:
            plan, _ = self.store.get_plan(run["plan_id"], run["plan_revision"]) if isinstance(run, dict) else (None, None)
        except (KeyError, TypeError, ValueError, RecursionError):
            return None
        ok = isinstance(plan, dict) and isinstance(plan.get("nodes"), list) and all(isinstance(n, dict) for n in plan["nodes"])
        return plan if ok else None                                     # a plan with malformed nodes also counts as unreadable — its evidence is treated as an identification run

    @staticmethod
    def _has_identity(plan: dict) -> bool:
        return any(isinstance(n, dict) and n.get("block") == "identity.face" for n in (plan.get("nodes") if isinstance(plan.get("nodes"), list) else []))

    def _identity_runs_on_disk(self) -> tuple:
        """Find person identification runs in the runs folder → ({run_id: start time}, number of runs whose plan cannot be read, so it is unknown whether they are identification runs). At server start and when runs.json
        is missing or empty — so the retention cleanup does not lose those results even if the list disappears. Runs left over from a deletion (.purge_<id>) are already expired,
        so they are deleted again right away. Start time: started_at → created_at → folder modification time → now (not deleted right away)."""
        out, unknown, root, mark = {}, 0, self.store.root / "runs", ".purge_"
        for d in (sorted(root.iterdir()) if root.is_dir() else []):
            if d.name.startswith(mark) and valid_id(d.name[len(mark):]):
                out[d.name[len(mark):]] = "1970-01-01T00:00:00Z"
                continue
            run = self.store.get_run(d.name) if valid_id(d.name) else None
            if not isinstance(run, dict) or not run.get("plan_id"):            # a record without a plan ID cannot be an identification run the server made
                continue
            plan = self._plan_of(d.name)
            if plan is None:
                unknown += 1
                continue
            if not self._has_identity(plan):
                continue
            at = None
            for c in (run.get("started_at"), run.get("created_at")):
                try:
                    _identity._ts(c)
                    at = c
                    break
                except (TypeError, ValueError, OverflowError):
                    continue
            if at is None:
                try:
                    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(d.stat().st_mtime))
                except (OSError, OverflowError, ValueError):
                    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            out[d.name] = at
        return out, unknown

    def _evidence_kind(self, run_id: str) -> str:
        """Run kind when serving evidence · crops (face_blur.KINDS) — identity (person identification in the plan) · general · unknown (the plan cannot be read: deleted · broken · permissions · node shape).
        For unknown it is not known which blur setting applies, so all faces are always blurred"""
        plan = self._plan_of(run_id)
        return "unknown" if plan is None else ("identity" if self._has_identity(plan) else "general")

    def _run_blur(self, run_id: str) -> dict:
        """Face blur settings at the start of a person identification run (job.json) {blur_others, blur_target} — if unreadable, both count as blurred (an old job without blur_others means blurred)"""
        try:
            job = json.loads((self.store.run_dir(run_id) / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            job = None
        idj = job.get("identity") if isinstance(job, dict) else None
        if not isinstance(idj, dict):
            return {"blur_others": True, "blur_target": True}
        return {"blur_others": idj.get("blur_others") is not False, "blur_target": idj.get("blur_target") is True}

    def _identity_caps(self) -> dict:
        st = self.identity.status(private=False)
        return {"what": i18n.t("capability.identity.what"),
                "enabled": st["enabled"], "realtime_enabled": st["realtime_enabled"], "needs_reconsent": st["needs_reconsent"], "terms_version": st["terms_version"],
                "collected_realtime_enabled": st["collected_realtime_enabled"],
                "collected_realtime": i18n.t("capability.identity.collected_realtime"),
                "collect": {"enabled": st["collect_enabled"], "what": i18n.t("capability.identity.collect.what"),
                            "providers": [{"provider": p["provider"], "ready": p["ready"]} for p in _collect.providers()],
                            "how": i18n.t("capability.identity.collect.how"),
                            "not_enabled": None if st["collect_enabled"] else i18n.t("capability.identity.collect.not_enabled")},
                "condition": {"kind": "attribute", "attribute": "identity", "operator": "equals", "value": "<person_id>", "role": i18n.t("capability.identity.condition.role")},
                "unknown_reason_codes": ["face_not_found", "face_too_small", "identity_unsure", "identity_single_observation"],
                "thresholds": st["thresholds"], "models_ready": st["models"]["ready"], "retention_days": st["retention_days"],
                "persons": [{"person_id": p["person_id"], "references": len(p["references"]), "expires_at": p["expires_at"]} for p in st["persons"]],
                "how": i18n.t("capability.identity.how"),
                "person_phrases": {"enabled": st["person_phrases_enabled"], "needs_reconsent": st["person_phrases_needs_reconsent"],
                                   "what": i18n.t("capability.identity.person_phrases.what"),
                                   "how": i18n.t("capability.identity.person_phrases.how"),
                                   "not_enabled": None if st["person_phrases_enabled"] else i18n.t("capability.identity.person_phrases.not_enabled")},
                "face_blur": {"what": i18n.t("capability.face_blur.what"), "detector_ready": st["face_blur"]["detector_ready"],
                              **{c: v["blur"] for c, v in st["face_blur"]["categories"].items()}},
                "not_enabled": None if st["enabled"] else i18n.t("capability.identity.not_enabled"), "policy": i18n.text_of(st["policy"])}   # policy explanations (sentences) in the requested language

    def _resolve_person_phrase(self) -> dict:
        """May a free-phrase condition about people be used → {terms_version} or {"error": (policy_person_phrase_disabled, reason)}. Off by default — the user turns it on in the app settings."""
        ok, why = self.identity.active_person_phrases()
        return {"terms_version": _identity.TERMS_VERSION} if ok else {"error": why}

    def _resolve_identity(self, value: str, live: bool = False) -> dict:
        """Value of a person identification condition (person_id) → {person_id, references:[{ref_id,image_sha256}], models_ready}. If off by policy, {"error": (policy_…, reason)}."""
        ok, why = self.identity.active(live)
        if not ok:
            return {"error": why}
        m = self.identity.person((value or "").strip())
        if m is None or not m["references"]:
            return {"error": ("identity_reference_not_found", i18n.Msg("condition.identity.person_gone"))}
        rf = self.identity.references_for(m["person_id"], live)
        if not rf["use"]:                                             # no usable reference — use the policy code matching why they were excluded (collection off · on hold / live use of collected references off)
            if rf["excluded_by"] == "collect_enabled":
                return {"error": ("policy_collect_disabled", i18n.Msg("identity.policy.collected_refs_collect_off"))}
            if rf["excluded_by"] == "collected_realtime_enabled":
                return {"error": ("policy_identity_collected_realtime_disabled", i18n.Msg("identity.policy.collected_realtime_off"))}
            return {"error": ("identity_reference_not_found", i18n.Msg("condition.identity.person_gone"))}
        return {"person_id": m["person_id"], "references": [{"ref_id": r["ref_id"], "image_sha256": r["image_sha256"]} for r in rf["use"]],
                "collected_excluded": rf["collected_excluded"], "excluded_by": rf["excluded_by"], "models_ready": _identity.models_status()["ready"]}

    def identity_status(self, private: bool = True) -> dict:
        self._identity_purge()
        return i18n.resolve({"identity": self.identity.status(private)})     # policy explanations · training-data notes of the model in the requested language

    def identity_settings(self, body: dict) -> dict:
        """{enabled?, realtime_enabled?, collect_enabled?, collected_realtime_enabled?, person_phrases_enabled?, retention_days?, blur_target?,
        face_blur?: {app_others|app_target|app_general|out_identity|out_general: whether to blur},
        consent?: {identity|realtime|collect|collected_realtime|person_phrases|face_unblur|face_unblur_identity_out: true, terms_version, typed?}} —
        turning a switch on (for face blur: turning it off) needs consent to the consent text of that switch. Face blur: app_target needs no consent, out_identity needs face_unblur_identity_out + the confirmation phrase,
        the rest need face_unblur. Blurring again · resending a class that is already unblurred need no consent (face_blur.py)."""
        patch = {k: body[k] for k in ("enabled", "realtime_enabled", "collect_enabled", "collected_realtime_enabled", "person_phrases_enabled",
                                      "retention_days", "blur_target") if k in body}
        fb = body.get("face_blur")
        if fb is not None:                                              # face blur classes (face_blur.py) {class: whether to blur} — turning blur off counts as turning on a switch that needs consent
            if not isinstance(fb, dict) or not fb:
                raise ServiceError("bad_request", i18n.Msg("identity.error.face_blur_type"), 400)
            bad = sorted(str(k) for k in fb if k not in _face_blur.CATEGORIES)
            if bad:
                raise ServiceError("bad_request", i18n.Msg("identity.error.face_blur_unknown", keys=", ".join(bad)), 400)
            for c, v in fb.items():
                if not isinstance(v, bool):
                    raise ServiceError("bad_request", i18n.Msg("identity.error.face_blur_bool", key=str(c)), 400)
            if "app_target" in fb:
                if "blur_target" in patch and patch["blur_target"] != fb["app_target"]:
                    raise ServiceError("bad_request", i18n.Msg("identity.error.face_blur_target_conflict"), 400)
                patch["blur_target"] = fb["app_target"]
            patch.update({k: not fb[c] for c, k in _face_blur.SWITCH.items() if c in fb})
        if not patch:
            raise ServiceError("bad_request", i18n.Msg("identity.no_setting_to_change"), 400)
        rev = body.get("expected_settings_revision")                    # revision of the settings the app read — if they changed elsewhere in between, change nothing and return 409 (without it, as now)
        if rev is not None and (not isinstance(rev, str) or not rev or len(rev) > 64):
            raise ServiceError("bad_request", i18n.Msg("identity.error.settings_revision_type"), 400)
        extra = ("persons_removed", "collected_removed", "cleanup_incomplete", "runs_stopping")
        def go():
            stopping, turned, err = [], [], None
            try:
                out = self._idcall(lambda: self.identity.set_settings(patch, body.get("consent") if isinstance(body.get("consent"), dict) else None,
                                                                      on_collect_off=lambda: self.collector.discard_all("disabled"), expected_revision=rev))
                turned = out["turned_off"]
            except ServiceError as e:
                err = e
                raise
            finally:                                                    # even if an error occurs after saving: stop runs that used a feature this request turned off · a feature without effect now
                stopping = self._stop_identity_runs(set(turned) | set(self._identity_off_now()))
                if err is not None and stopping:                       # include the runs told to stop in the error response too
                    err.details = {**(err.details or {}), "runs_stopping": stopping}
            return {"identity": self.identity.status(), **{k: out[k] for k in extra if k in out}, **({"runs_stopping": stopping} if stopping else {})}
        flags = ("enabled", "realtime_enabled", "collect_enabled", "collected_realtime_enabled", "person_phrases_enabled", "retention_days", "blur_target")
        return self._command("identity.settings", body, go,
                             receipt=lambda o: {**{k: o["identity"][k] for k in flags}, **{k: o[k] for k in extra if k in o},
                                                "face_blur": {c: v["blur"] for c, v in o["identity"]["face_blur"]["categories"].items()}},
                             replay=lambda r: {"identity": self.identity.status(), **{k: r[k] for k in extra if k in r}})

    # ── internet person-photo collection (identity_collect.py) — turning on · starting · approving only by the user in the app (admin token). MCP has no tool for it ──
    def identity_terms(self) -> dict:
        return {"terms": _terms.public()}

    def identity_collect_info(self) -> dict:
        st = self.identity.settings()
        return i18n.resolve({"enabled": st["collect_enabled"], "identity_enabled": st["enabled"], "providers": _collect.providers(), "not_included": _collect.NOT_INCLUDED,
                             "limits": self.collector.limits(), "policy": i18n.Msg("collect.policy")})

    def identity_collection_start(self, body: dict) -> tuple[dict, int]:
        """{query, providers?, urls?, person_id? (compare with an already registered person)} → start collection (async). Check the status with GET."""
        for k in ("providers", "urls"):
            if body.get(k) is not None and not (isinstance(body[k], list) and all(isinstance(x, str) for x in body[k])):
                raise ServiceError("bad_request", i18n.Msg("identity.not_string_list", field=str(k)), 400)
        # the receipt does not keep the search query (request content remains only as a hash fingerprint) — when returned again, the current collection state is read fresh
        return self._command("identity.collection_start", body,
                             lambda: {"collection": self._idcall(lambda: self.collector.start(body.get("query") or "", body.get("providers"), body.get("urls"), body.get("person_id")))},
                             status=202, receipt=lambda o: {"collection_id": o["collection"]["collection_id"]},
                             replay=lambda r: {"collection": self._collection_or_none(r.get("collection_id"))}), 202

    def _collection_or_none(self, collection_id):
        try:
            return self.collector.get(collection_id or "")
        except _identity.IdentityError:
            return None

    def identity_collection(self, collection_id: str) -> dict:
        return i18n.resolve({"collection": self._idcall(lambda: self.collector.get(collection_id))})

    def identity_collections(self) -> dict:
        return i18n.resolve({"collections": self.collector.list()})

    def identity_collection_thumb(self, collection_id: str, candidate_id: str) -> Path:
        return self._idcall(lambda: self.collector.thumb(collection_id, candidate_id))

    def identity_collection_confirm(self, collection_id: str, body: dict) -> tuple[dict, int]:
        """{select: [{candidate_id, face_index?}], label? (new person) | person_id? (add to an existing person)} — register only the faces the user picked as references and delete the other candidates."""
        return self._command("identity.collection_confirm", body,
                             lambda: self._idcall(lambda: self.collector.confirm(collection_id, body.get("select"), label=body.get("label"), person_id=body.get("person_id"))),
                             status=201, target=collection_id,
                             receipt=lambda o: {"person_id": o["person"]["person_id"], "selected": o["selected"], "collection_removed": o["collection_removed"]},
                             replay=lambda r: {"person": self._person_or_none(r.get("person_id")), "selected": r.get("selected"), "collection_removed": r.get("collection_removed")}), 201

    def identity_collection_discard(self, collection_id: str, body: dict | None = None) -> dict:
        def left():                                                     # are crops left over — the cleanup (expire) deletes them again
            return re.fullmatch(r"col_[0-9a-f]{12}", collection_id or "") is not None and self.collector._cdir(collection_id).exists()

        def go():
            if not self._idcall(lambda: self.collector.discard(collection_id or "")):
                raise ServiceError("collection_not_found", i18n.Msg("identity.collection_not_found", collection_id=str(collection_id)), 404)
            return {"discarded": collection_id, **({"removal_incomplete": True} if left() else {})}
        return self._command("identity.collection_discard", body or {}, go, target=collection_id,
                             replay=lambda r: {"discarded": r.get("discarded"), **({"removal_incomplete": True} if left() else {})})   # a resend gets the current state

    def identity_install_models(self, body: dict) -> dict:
        """Download the face models: {consent: {download: true}, only?: "detector"} — with only=detector, just the face detection model used for face blur (about 0.2 MB, used even without person identification turned on)"""
        if (body.get("consent") or {}).get("download") is not True:
            raise ServiceError("consent_required", i18n.Msg("identity.models_download_consent_required"), 409)
        only = body.get("only")
        if only not in (None, "detector"):
            raise ServiceError("bad_request", i18n.Msg("identity.error.models_only"), 400)
        from . import downloads
        pg = downloads.Progress()

        def go():
            st = self._idcall(lambda: _identity.install_models(progress=pg, only=("detector",) if only else None))
            self.identity.audit("models_installed", detector=_identity.MODELS["detector"]["revision"],
                                **({} if only else {"recognizer": _identity.MODELS["recognizer"]["revision"]}))
            return {"models": st}
        return self._command("identity.models", body, go, receipt=lambda o: {"ready": o["models"]["ready"], "detector_ready": o["models"]["detector"]["verified"]},
                             replay=lambda r: {"models": _identity.models_status()}, background=body.get("async") is True, progress=pg)

    def _identity_image(self, input_id: str):
        import cv2
        inp = self.store.get_input(input_id or "")
        if inp is None:
            raise ServiceError("input_not_found", i18n.Msg("identity.reference_input_required"), 404)
        if inp["kind"] != "image":
            raise ServiceError("bad_request", i18n.Msg("identity.reference_not_photo"), 400)
        img = cv2.imread(str(self.store.input_dir(inp["input_id"]) / inp["file"]), cv2.IMREAD_COLOR)
        if img is None:
            raise ServiceError("input_decode_failed", i18n.Msg("identity.reference_unreadable"), 422)
        return inp, img

    def identity_faces(self, input_id: str) -> dict:
        """List of faces in a photo to use as a reference (with several people, the app lets the user pick one) — only when identification is on."""
        ok, why = self.identity.active()
        if not ok:
            raise ServiceError(why[0], why[1], 409)
        inp, img = self._identity_image(input_id)
        faces = self._idcall(lambda: self.identity.faces_in(img))
        return {"input_id": inp["input_id"], "faces": [{"face_index": i, **f, "usable": f["px"] >= _identity.REF_MIN_FACE_PX and f["score"] >= _identity.REF_MIN_SCORE and not f["clipped"]}
                                                       for i, f in enumerate(faces)]}

    def identity_add_reference(self, body: dict) -> tuple[dict, int]:
        """{input_id, source_note, label? (new person), person_id? (add a reference to an existing person), face_index?} → register a reference face. The original photo is not copied."""
        def go():
            inp, img = self._identity_image(body.get("input_id") or "")
            fi = body.get("face_index")
            if fi is not None and (isinstance(fi, bool) or not isinstance(fi, int)):
                raise ServiceError("bad_request", i18n.Msg("identity.face_index_not_integer"), 400)
            m = self._idcall(lambda: self.identity.add_reference(img, inp["sha256"], body.get("source_note") or "", label=body.get("label"),
                                                                 person_id=body.get("person_id"), face_index=fi))
            gone = self.store.remove_input(inp["input_id"])           # delete the photo input used as a reference right away (only the face crop · features stay) — keep it if another task uses the input
            return {"person": m, "input_removed": gone}
        # the receipt does not keep labels · source notes — when returned again, the current reference person is read fresh (null if deleted)
        return self._command("identity.person_add", body, go, status=201, receipt=lambda o: {"person_id": o["person"]["person_id"], "input_removed": o["input_removed"]},
                             replay=lambda r: {"person": self._person_or_none(r.get("person_id")), "input_removed": r.get("input_removed")}), 201

    def _person_or_none(self, person_id):
        m = self.identity.person(person_id or "")
        return self.identity.public(m) if m else None

    def identity_remove_person(self, person_id: str, body: dict | None = None) -> dict:
        def go():
            stopping, err = [], None
            try:
                found = self._idcall(lambda: self.identity.remove_person(person_id or ""))
            except ServiceError as e:
                err = e
                raise
            finally:                                                    # if removed from the list (even when the folder could not be fully deleted and it errored), stop runs that were looking for that person
                if self.identity.person(person_id or "") is None:
                    stopping = self._stop_identity_runs(person_ids=[person_id])
                if err is not None and stopping:                       # include the runs told to stop in the error response too
                    err.details = {**(err.details or {}), "runs_stopping": stopping}
            if not found:
                raise ServiceError("identity_reference_not_found", i18n.Msg("identity.person_not_found", person_id=str(person_id)), 404)
            return {"removed": person_id, **({"runs_stopping": stopping} if stopping else {})}
        return self._command("identity.person_remove", body or {}, go, target=person_id)

    def identity_reference_file(self, person_id: str, ref_id: str) -> Path:
        p = self.identity.reference_image(person_id, ref_id)
        if p is None:
            raise ServiceError("identity_reference_not_found", i18n.Msg("identity.reference_not_found"), 404)
        return p

    AUDIT_PRIVATE = ("query", "sources")       # collection search query (may be a person name) and the sources of picked photos — only in the admin view

    def identity_audit(self, limit: int | None = None, private: bool = True) -> dict:
        """Audit log (newest first). With private=False (no admin token), collection search queries · photo sources are left out — only the fact that one existed (query_recorded) remains."""
        rows = self.identity.audit_tail(limit or 100)
        if not private:
            rows = [{**{k: v for k, v in a.items() if k not in self.AUDIT_PRIVATE}, **({"query_recorded": True} if "query" in a else {})} for a in rows]
        return {"audit": rows, "view": "private" if private else "public", "note": i18n.t("identity.audit_note")}

    def _identity_node(self, run_id: str):
        run = self.store.get_run(run_id)
        plan, _ = self.store.get_plan(run["plan_id"], run["plan_revision"]) if run else (None, None)
        return next((n for n in (plan or {}).get("nodes", []) if n["block"] == "identity.face"), None)

    def get_plan(self, plan_id: str, revision: int | None = None) -> dict:
        plan, sha = self.store.get_plan(plan_id, revision)
        if plan is None:
            raise ServiceError("plan_not_found", i18n.Msg("plan.not_found", plan_id=f"{plan_id} r{revision}" if revision else str(plan_id)), 404)
        return {"plan": plan, "plan_sha256": sha, "latest_revision": self.store.latest_revision(plan_id),
                "plan_facts": self._plan_facts(plan["plan_id"], plan["plan_revision"])}

    # ── runs ──
    def start_run(self, plan_id: str, expected_plan_revision: int, command_id: str, expected_server_instance_id: str | None = None) -> tuple[dict, bool]:
        if not valid_id(command_id):
            raise ServiceError("bad_command_id", i18n.Msg("run.command_id_missing_or_malformed"), 400)
        if not isinstance(expected_plan_revision, int) or isinstance(expected_plan_revision, bool):
            raise ServiceError("bad_request", i18n.Msg("run.expected_revision_required"), 400)
        if expected_server_instance_id is not None and expected_server_instance_id != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.other_server_expected"), 409, details={"server_instance_id": self.sid})
        fp = _fp({"op": "run.start", "plan_id": plan_id, "rev": expected_plan_revision, "sid": expected_server_instance_id})
        with self.lock:
            cmd = self.store.get_command(command_id)
            if cmd:
                if cmd["fingerprint"] != fp:
                    raise ServiceError("command_conflict", i18n.Msg("run.command_id_used_by_other_command"), 409, details={"run_id": cmd.get("run_id")})
                return self.store.get_run(cmd["run_id"]), True
            plan, psha = self.store.get_plan(plan_id)
            if plan is None:
                raise ServiceError("plan_not_found", i18n.Msg("plan.not_found", plan_id=str(plan_id)), 404)
            latest = self.store.latest_revision(plan_id)
            if expected_plan_revision != latest:
                raise ServiceError("plan_revision_conflict", i18n.Msg("run.plan_revision_changed", latest=str(latest)), 409, details={"latest_revision": latest})
            if plan["readiness"]["state"] != "ready":                 # readiness reasons in the language of this request (side file of the plan revision)
                raise ServiceError("plan_not_ready", i18n.Msg("run.plan_not_ready"), 409, details={"readiness": self.shown_plan({"plan": plan})["plan"]["readiness"]})
            problems = planner.graph_issues(plan)
            if problems:
                raise ServiceError("plan_invalid", i18n.Msg("run.plan_semantic_check_failed"), 409, details={"issues": [planner.public_issue(x) for x in problems]})
            now = device.now()
            run = {"spec_version": contract.SPEC_VERSION["run"], "run_id": new_id("run"), "task_id": plan["task_id"], "plan_id": plan_id,
                   "plan_revision": plan["plan_revision"], "plan_sha256": psha, "command_id": command_id, "server_instance_id": self.sid,
                   "device_id": plan["device"]["device_id"], "input_ids": [b["input_id"] for b in plan["inputs"]], "state": "queued",
                   "readiness": plan["readiness"], "quality": plan["quality"], "created_at": now, "updated_at": now,
                   "node_states": [{"node_id": n["node_id"], "state": "pending"} for n in plan["nodes"]]}
            self._asked_ts[run["run_id"]] = time.time()         # when the run was requested (fractional seconds) — created_at is truncated to seconds and would misjudge the age of the 'current scene' by up to 1 second
            self._save(run)
            msgs = self.store.get_plan_side(plan_id, plan["plan_revision"]).get("messages")
            kept = {k: v for k, v in msgs.items() if k.startswith("quality.")} if isinstance(msgs, dict) else {}
            if kept:                                              # the run record copies the quality notes of the plan as is — their IDs and values also go to the side file of the run (in the request language in responses)
                self._put_run_msgs(run["run_id"], kept)
            self.store.put_command(command_id, {"kind": "run.start", "fingerprint": fp, "run_id": run["run_id"], "at": now})
            self._event(run["run_id"], type="state", state="queued")
            self.q.put(run["run_id"])
        return run, False

    def get_run(self, run_id: str) -> dict:
        r = self.store.get_run(run_id)
        if r is None:
            raise ServiceError("run_not_found", i18n.Msg("run.not_found", run_id=str(run_id)), 404)
        return r

    def shown_run(self, run):
        """Run record → what goes into the response: the sentences the server wrote (failure reasons · recovery reasons) in the language of this request — the IDs and values are in the side file of the run folder.
        A reader in the language each place was written in (i18n.written_in) · old records without IDs · places whose text has since changed keep the written text. Not used for records rewritten internally (get_run) — only where they leave as a response."""
        if not isinstance(run, dict) or (i18n.DEFAULT == i18n.KO and i18n.current() in (None, i18n.KO)):   # a Korean reader of a Korean server: as before
            return run
        side = self.store.get_run_msgs(str(run.get("run_id") or ""))
        return run if i18n.in_reader_language(side) else i18n.show(run, side=side)

    def list_runs(self, state: str | None = None, limit: int = 50) -> list[dict]:
        rs = [r for r in self.store.list_runs() if state is None or r.get("state") == state]
        return rs[: max(1, min(int(limit), 500))]

    def run_labels(self, runs: list[dict]) -> dict:
        """Labels that make the run list recognizable to people: request sentence · action · input kind and name. Not put in the run object (contract: no extra fields) but carried beside it.
        For requests with a person identification condition the sentence is not included (it may contain a name) — only private: true is given."""
        out = {}
        for r in runs:
            got = self.store.get_task(r.get("task_id") or "")           # (task, fingerprint) or None
            task = (got[0] if isinstance(got, tuple) else got) or {}
            private = any(planner.is_identity(c) for c in task.get("conditions") or [])
            inputs = []
            for iid in (r.get("input_ids") or [])[:4]:
                rec = i18n.show(self.store.get_input(iid) or {})               # session input name in the requested language
                probe = rec.get("probe") or {}
                inputs.append({"input_id": iid, "kind": rec.get("kind"), "name": (str(rec.get("name") or "")[:120] or None),
                               "origin": (rec.get("source") or {}).get("kind") or rec.get("origin"),
                               **({"duration_s": probe.get("duration_s")} if rec.get("kind") == "video" and probe.get("duration_s") is not None else {})})
            req = " ".join(str(task.get("request") or "").split())
            out[r["run_id"]] = {"request": None if private or not req else req[:200], "private": private, "action": task.get("action"), "inputs": inputs}
        return out

    def events(self, run_id: str, after: int = 0) -> list[dict]:
        self.get_run(run_id)
        return self.store.events(run_id, after)

    def cancel_run(self, run_id: str, command_id: str, reason: str = "user_requested",
                   expected_server_instance_id: str | None = None) -> tuple[dict, bool]:
        """expected_server_instance_id: checked in here that the server the app picked is the one that received the request — prevents the race where the server changed right before sending.
        Cancelling an already finished run on the same server leaves the state unchanged, as now, and only records a receipt."""
        if not valid_id(command_id):
            raise ServiceError("bad_command_id", i18n.Msg("run.command_id_missing_or_malformed"), 400)
        if expected_server_instance_id is not None and expected_server_instance_id != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.other_server_expected"), 409, details={"server_instance_id": self.sid})
        fp = _fp({"op": "run.cancel", "run_id": run_id, **({"sid": expected_server_instance_id} if expected_server_instance_id is not None else {})})
        with self.lock:
            cmd = self.store.get_command(command_id)
            if cmd and cmd["fingerprint"] != fp:
                raise ServiceError("command_conflict", i18n.Msg("run.command_id_used_by_other_command"), 409)
            run = self.get_run(run_id)
            if cmd:
                return run, True
            self.store.put_command(command_id, {"kind": "run.cancel", "fingerprint": fp, "run_id": run_id, "at": device.now()})
            self._cancel_locked(run, reason or "user_requested")
        return run, False

    def _cancel_locked(self, run: dict, reason: str) -> bool:
        """Stop one run (inside self.lock) → True if it was made to stop. Leaves it alone if already finished or stopping."""
        if run["state"] in TERMINAL or run["state"] == "cancelling":
            return False
        run["cancellation_reason"] = reason[:200]
        if run["state"] == "queued":
            self._finish(run, "cancelled")
            return True
        self.cancel_requested.add(run["run_id"])
        self._set_state(run, "cancelling")
        proc = self.procs.get(run["run_id"])
        if proc and proc.poll() is None:
            _killpg(proc, signal.SIGTERM)
        return True

    def _identity_off_now(self) -> list:
        """Person identification switches without effect right now — runs that use these features must not run (off · on hold · blocked by a higher switch)"""
        sw = self.identity.settings()["switches"]
        return [k for k in ("enabled", "realtime_enabled", "collect_enabled", "collected_realtime_enabled") if not sw[k]["effective"]]

    def _stop_identity_runs(self, turned_off=(), person_ids=()) -> list:
        """Stop identification runs that use a disabled feature · a deleted person (same as cancelling) → the run_ids made to stop. Needed because a run keeps searching with the features it read at start.
        Turning person identification off stops all of them, turning live off stops live runs, turning collection off stops runs using collected references, turning live use of collected references off stops runs where the two overlap."""
        off, gone, out = set(turned_off), set(person_ids), []
        with self.lock:
            for rid, rec in list(self._id_runs.items()):
                live, coll = rec.get("live"), rec.get("collected")
                if not (rec.get("person_id") in gone or "enabled" in off or ("realtime_enabled" in off and live) or ("collect_enabled" in off and coll)
                        or ("collected_realtime_enabled" in off and live and coll)):
                    continue
                run = self.store.get_run(rid)
                if run and self._cancel_locked(run, "identity_person_removed" if rec.get("person_id") in gone else "identity_settings_changed"):
                    out.append(rid)
        return out

    def _config_drift(self, plan: dict) -> list:
        """Compare the configuration pinned in the plan with the current configuration of this PC (right before the run). The detector engine file is checked separately by the worker via its hash.
        → [{node_id, what (source text), msg (the same sentence — i18n.Msg)}]"""
        from . import attributes

        def _drift(n, m):
            return {"node_id": n["node_id"], "what": i18n.source_text(m), "msg": m}
        out = []
        for n in plan["nodes"]:
            m = n.get("model") or {}
            if n["block"] == "detect.within":
                cur = device.plate_detector()["revision"]
                if device.pinned_revision(m.get("revision")) and cur != m["revision"]:
                    out.append(_drift(n, i18n.Msg("run.drift.plate_detector_version", old=str(m['revision'][:12]), new=str(cur)[:12])))
            elif n["block"] in ("detect.open", "detect.example"):
                cur = device.open_detector()["revision"]
                if device.pinned_revision(m.get("revision")) and cur != m["revision"]:
                    out.append(_drift(n, i18n.Msg("run.drift.open_detector_version", old=str(m['revision'][:12]), new=str(cur)[:12])))
            elif n["block"] == "attribute.clip":
                p = n["params"]
                vf = p.get("verifier")
                if vf and device.pinned_revision(vf.get("revision")) and device.verifier()["revision"] != vf["revision"]:
                    out.append(_drift(n, i18n.Msg("run.drift.verifier_version")))
                if p.get("config_sha256"):
                    used = sorted({pt["group"] for c in p["conditions"] for pt in c["parts"]})
                    try:
                        gdefs, regions, _ = attributes.node_groups(p)
                    except Exception:                                    # noqa: BLE001 — the domain file is gone or broken
                        gdefs, regions = {}, None
                    if attributes.config_sha256(p["target_type"], gdefs, used, regions) != p["config_sha256"]:
                        out.append(_drift(n, i18n.Msg("run.drift.domain_groups", domain=str(p.get('domain') or attributes.CURATED_DOMAIN))))
                if p.get("domain_version"):
                    import domains
                    try:
                        cur = str(domains.load(p["domain"]).get("version"))
                    except Exception:                                    # noqa: BLE001
                        cur = None
                    if cur != p["domain_version"]:
                        out.append(_drift(n, i18n.Msg("run.drift.domain_version", domain=str(p['domain']), old=str(p['domain_version']), new=str(cur))))
                if p.get("calibration_sha256") and attributes.calibration_sha256() != p["calibration_sha256"]:
                    out.append(_drift(n, i18n.Msg("run.drift.calibration")))
        return out

    # ── improving 'unknown' results — improve.py ──
    def _no_identity_improvement(self, run_id: str):
        if self._identity_node(run_id) is not None:               # face images are not sent out or stored separately as label data
            raise ServiceError("improvement_not_supported", i18n.Msg("improve.not_for_identity_runs"), 409)

    def improvement_options(self, run_id: str) -> dict:
        from . import improve
        self._no_identity_improvement(run_id)
        return improve.options(self, run_id)

    def start_improvement(self, run_id: str, body: dict) -> dict:
        """Start the improvement the user chose. The same command_id returns the same job only when the normalized request (method · consent · ground truth · quote · expected server) is the same."""
        from . import improve
        self._no_identity_improvement(run_id)
        cid = body.get("command_id")
        if cid is not None and not valid_id(cid):
            raise ServiceError("bad_request", i18n.Msg("command.id_malformed"), 400)
        esid = body.get("expected_server_instance_id")
        if esid is not None and esid != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("command.other_server_expected"), 409, details={"server_instance_id": self.sid})
        fp = _fp(improve.fingerprint(run_id, body))
        with self.lock:
            if cid:                                                   # resending the same command gives the same improvement job (prevents duplicate cost)
                prev = self.store.get_command(cid)
                if prev:
                    if prev.get("kind") != "improvement.start" or prev.get("fingerprint") != fp:
                        raise ServiceError("command_conflict", i18n.Msg("improve.command_id_used_by_other_request"), 409,
                                           details={"improvement_id": prev.get("improvement_id")})
                    return self.get_improvement(prev["improvement_id"])
            try:
                job = improve.start(self, run_id, body)
            except improve.ImproveError as e:
                raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e
            if cid:                                                   # the command record first — the copy to send out after it (the worker thread is editing the same record)
                self.store.put_command(cid, {"kind": "improvement.start", "fingerprint": fp, "run_id": run_id, "option_id": body.get("option_id"),
                                             "improvement_id": job["improvement_id"], "server_instance_id": self.sid, "at": device.now()})
        return i18n.show(job)                                           # the record holds the source text + a side field — rendered in the language of the request when sent out

    def list_improvements(self, run_id: str) -> list:
        """Improvement records of that run kept on this server (newest first) — the whole server, not only what the app saved"""
        out = []
        for p in self._imp_dir().glob("imp_*.json"):
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(j, dict) and j.get("run_id") == run_id:
                try:
                    j = i18n.show(j)
                except Exception:                                      # noqa: BLE001 — so one tampered record does not block the whole list (stored text as is)
                    j = {k: v for k, v in j.items() if k != i18n.SIDE}
                out.append({k: j.get(k) for k in ("improvement_id", "option_id", "state", "created_at", "finished_at", "command_id", "quote_id", "summary")})
        return sorted(out, key=lambda r: r.get("created_at") or "", reverse=True)

    def get_improvement_by_command(self, command_id: str) -> dict:
        prev = self.store.get_command(command_id) if valid_id(command_id) else None
        if not prev or prev.get("kind") != "improvement.start":
            raise ServiceError("command_not_found", i18n.Msg("improve.not_started_by_command", command_id=str(command_id)), 404)
        return {"command": {k: prev.get(k) for k in ("kind", "run_id", "option_id", "improvement_id", "server_instance_id", "at")},
                "improvement": self.get_improvement(prev["improvement_id"])}

    # ── confirming free-phrase conditions (confirm.py) — words outside the attribute vocabulary are not judged by the run; they are settled by confirmation from a person or a model ──
    def _cfcall(self, fn):
        from . import confirm
        try:
            return fn(confirm)
        except confirm.ConfirmError as e:
            raise ServiceError(e.code, e.msg or e.message, e.status, details=e.details) from e

    def confirmation(self, run_id: str, limit: int | None = None) -> dict:
        """Confirmation status: targets to confirm (by similarity) · yes/no/not yet confirmed · the resulting current result · available confirmation methods and the quote for the external model. Runs nothing.
        limit: number of candidates to send to the external model (from the top, by similarity) — the quote is made for that number."""
        return {"confirmation": self._cfcall(lambda c: c.state(self, run_id, limit=limit))}

    def confirm(self, run_id: str, body: dict, by_user_gate: bool = False):
        """Add or start a confirmation. method: user (confirmation by a person — only requests for which the server endpoint verified loopback + admin token) ·
        external_vlm (external vision model — consent + quote) · local_vlm (vision model of this PC — nothing leaves, so no consent · quote) · cancel (stop a running model confirmation)."""
        esid = body.get("expected_server_instance_id")
        if esid is not None and esid != self.sid:
            raise ServiceError("server_instance_mismatch", i18n.Msg("request.other_server_expected"), 409, details={"server_instance_id": self.sid})
        cid = body.get("command_id")
        if cid is not None and not valid_id(cid):
            raise ServiceError("bad_request", i18n.Msg("command.id_malformed"), 400)
        method = body.get("method")
        if method == "user":
            if not by_user_gate:
                raise ServiceError("admin_token_required", i18n.Msg("confirm.app_on_this_device_only"), 401)
            return self._cfcall(lambda c: c.apply_user(self, run_id, body))
        if method == "external_vlm":                                    # the job record holds the source text + a side field — rendered in the language of the request when sent out (i18n.show)
            job = self._cfcall(lambda c: c.start_external(self, run_id, body))
            return {"job": i18n.show(job)}, 202
        if method == "cancel":
            return {"job": i18n.show(self._cfcall(lambda c: c.cancel(self, run_id)))}
        if method == "local_vlm":
            job = self._cfcall(lambda c: c.start_model(self, run_id, body, "local_vlm"))
            return {"job": i18n.show(job)}, 202
        raise ServiceError("bad_request", i18n.Msg("confirm.method_invalid"), 400)

    def timeline(self, run_id: str) -> dict:
        """Appearance spans of a video run (per target: spans · representative-scene evidence) — auxiliary data outside the contract. Photo runs have none."""
        run = self.get_run(run_id)
        tp = self.store.run_dir(run_id) / "timeline.json"
        if run["state"] != "succeeded" or not tp.is_file():
            raise ServiceError("timeline_not_available", i18n.Msg("run.no_timeline"), 404)
        tl = json.loads(tp.read_text(encoding="utf-8"))
        idn = tl.get("identity") if isinstance(tl, dict) else None
        notes = {_identity.SEGMENTS_NOTE_KO, *(i18n.t("run.timeline.identity_note", lang=lg) for lg in i18n.SERVER_LANGUAGES)}   # as a Korean or an English server wrote it
        if isinstance(idn, dict) and isinstance(idn.get("note"), str) and idn["note"] in notes:   # a hand-edited note of another kind goes out as stored
            idn["note"] = i18n.t("run.timeline.identity_note")            # identification span note (text the server wrote) in the request language — the same text for a reader in the language it was written in
        return {"timeline": tl}

    def object_crop(self, run_id: str, object_id: str, face_safe: str | None = None) -> tuple[bytes, dict]:
        """A JPEG of one object of a run, cut from the original input exactly at its box (no markings · no margin) — for previewing improvement targets · confirmation candidates. → (JPEG, info)
        face_safe works as for evidence images (None · app / outbound (old identity) / strict / original). If blurring is needed, faces are found in the whole original scene and blurred before cutting —
        the head area of people whose face was not detected is covered, and the sought target of a person identification run follows the app screen setting (app_target). A crop follows the current settings each time it is viewed.
        If blurring is needed but the face detection model is missing or blurring fails, 409 face_safe_unavailable — the original is never given instead.
        info: {run_id, object_id, identity_run, face_blur: all|partial|none, face_blur_rule, faces_blurred?, heads_blurred?}"""
        import cv2
        from . import improve
        mode = {None: "app", "identity": "outbound"}.get(face_safe, face_safe)
        if mode not in _face_blur.MODES:
            raise ServiceError("bad_request", i18n.Msg("evidence.face_safe_invalid"), 400)
        run = self.get_run(run_id)
        items = ((run.get("result") or {}).get("data") or {}).get("items") or []
        det = next((it for it in items if it["kind"] == "detection" and it["object_ref"]["object_id"] == object_id), None)
        if det is None:
            raise ServiceError("object_not_found", i18n.Msg("run.object_not_found", object_id=str(object_id)), 404)
        fi = int(det["frame_ref"].get("frame_index", 0))
        kind = self._evidence_kind(run_id)
        bo, bt, rule = _face_blur.crop_blur(mode, kind, self.face_blur_policy(), self._run_blur(run_id) if kind == "identity" else None)
        info = {"run_id": run_id, "object_id": object_id, "identity_run": kind != "general", "run_kind": kind, "face_blur_rule": rule, "face_blur": "none"}
        img, inp = improve.run_image(self, run, fi)
        if img is None or inp["input_id"] != det["frame_ref"]["input_id"] or not improve.crop(img, det["bbox"], 0.0).size:   # box outside the image (tampered record — inputs whose size changed are filtered out first by run_image)
            raise ServiceError("input_missing", i18n.Msg("run.crop_input_missing"), 410)
        if bo or bt:
            people = _face_blur.person_boxes(items, fi, _face_blur.person_roles(self._plan_of(run_id)) if kind != "unknown" else _face_blur.ANY_ROLE)
            try:
                st = self._blur_img(img, people, self._identity_targets(run, fi) if kind == "identity" else (), bo, bt)
            except _identity.IdentityError as e:
                raise ServiceError("face_safe_unavailable", i18n.Msg("evidence.face_safe_unavailable", reason=i18n.Msg("evidence.face_safe.models_missing")), 409,
                                   details={**info, "reason": "models_missing", "original_returned": False}) from e
            except Exception as e:                                       # noqa: BLE001 — no failure falls back to the original
                raise ServiceError("face_safe_unavailable", i18n.Msg("evidence.face_safe_unavailable",
                                                                     reason=i18n.Msg("evidence.face_safe.copy_failed_error", error=type(e).__name__)), 409,
                                   details={**info, "reason": "processing_failed", "original_returned": False}) from e
            info.update(face_blur="all" if bo and bt else ("partial" if bo or st["faces"] + st["heads"] else "none"),   # same rule as evidence images (face_blur.view_label)
                        faces_blurred=st["faces"], heads_blurred=st["heads"])
        ok, buf = cv2.imencode(".jpg", improve.crop(img, det["bbox"], 0.0), [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            raise ServiceError("crop_failed", i18n.Msg("run.crop_failed"), 500)
        return buf.tobytes(), info

    def _identity_targets(self, run: dict, frame_index: int) -> list:
        """Boxes in that frame of the targets a person identification run judged to be the same person (value match — a person with a similar face, even under a 'not' condition). None if the plan cannot be read (everything is blurred)."""
        plan = self._plan_of(run["run_id"])
        node = next((n for n in (plan or {}).get("nodes", []) if n.get("block") == "identity.face"), None)
        cid = ((node or {}).get("params") or {}).get("condition_id")
        items = ((run.get("result") or {}).get("data") or {}).get("items") or []
        hit = {(it.get("object_ref") or {}).get("object_id") for it in items
               if it.get("kind") == "attribute" and cid is not None and it.get("condition_id") == cid and it.get("value") == "match"}
        return [[int(v) for v in it["bbox"]] for it in items if it.get("kind") == "detection" and it["object_ref"]["object_id"] in hit
                and int((it.get("frame_ref") or {}).get("frame_index", 0)) == frame_index]

    def _imp_dir(self) -> Path:
        d = self.store.root / "improvements"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def store_new_improvement_id(self) -> str:
        return new_id("imp")

    def store_put_improvement(self, job: dict):
        p = self._imp_dir() / f"{job['improvement_id']}.json"
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def get_improvement(self, improvement_id: str) -> dict:
        if not valid_id(improvement_id):
            raise ServiceError("improvement_not_found", i18n.Msg("improve.not_found", improvement_id=str(improvement_id)), 404)
        p = self._imp_dir() / f"{improvement_id}.json"
        if not p.is_file():
            raise ServiceError("improvement_not_found", i18n.Msg("improve.not_found", improvement_id=str(improvement_id)), 404)
        return i18n.show(json.loads(p.read_text(encoding="utf-8")))     # the record holds the source text + a side field — rendered in the language of the request when sent out

    def add_user_label(self, rec: dict, crop) -> dict:
        """User ground truth (calibration data) — kept only on this PC together with the crop. calib_attributes reads it when measuring again."""
        import cv2
        d = self.store.root / "user_labels"
        d.mkdir(parents=True, exist_ok=True)
        lid = new_id("lbl")
        if crop is not None and getattr(crop, "size", 0):
            cv2.imwrite(str(d / f"{lid}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
        row = {"label_id": lid, "at": device.now(), **rec}
        with open(d / "labels.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def user_label_counts(self) -> dict:
        """Ground-truth counts per base label: the same input · box · condition (dedup_key) counts once, by the last answer. Label answers use part_labels
        (not_equals is inverted, and if an AND of several parts is 'no', it is unknown which part, so it is not counted). yes = that label is right, no = it is not."""
        f = self.store.root / "user_labels" / "labels.jsonl"
        latest: dict = {}
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                latest[r.get("dedup_key") or r.get("label_id")] = r
        out: dict = {}
        for r in latest.values():
            pls = r.get("part_labels")
            if pls is None:                                            # old record (before the rule): goes to the positive parts as is
                pls = [{"group": p["group"], "label": p["label"], "value": r.get("answer") == "yes"} for p in r.get("parts") or [] if not p.get("negate")]
            for pl in pls:
                k = (f"{r['domain']}:" if r.get("domain") else "") + f"{r.get('target_type')}/{pl['group']}={pl['label']}"
                o = out.setdefault(k, {"yes": 0, "no": 0})
                o["yes" if pl["value"] else "no"] += 1
        return out

    def evidence_refs(self, run_id: str) -> list[dict]:
        self.get_run(run_id)
        return self.store.evidence_refs(run_id)

    def evidence_page(self, run_id: str, cursor: str | None = None, limit: int | None = None) -> dict:
        """Evidence list page lookup: cursor = the next_cursor received before (start if absent), limit 1~500.
        The evidence list of a finished run does not change, so the order is fixed. Without limit·cursor, everything (as before) + total."""
        refs = self.evidence_refs(run_id)
        total = len(refs)
        if cursor is None and limit is None:
            return {"evidence": refs, "total": total, "next_cursor": None}
        try:
            start = int(cursor) if cursor not in (None, "") else 0
            n = max(1, min(int(limit) if limit is not None else 100, 500))
        except (TypeError, ValueError) as e:
            raise ServiceError("bad_request", i18n.Msg("evidence.cursor_or_limit_malformed"), 400) from e
        if start < 0 or start > total:
            raise ServiceError("bad_request", i18n.Msg("evidence.cursor_out_of_range"), 400)
        end = min(total, start + n)
        return {"evidence": refs[start:end], "total": total, "next_cursor": str(end) if end < total else None}

    def evidence_file(self, evidence_id: str, face_safe: bool = False) -> Path:
        """Evidence image file used inside the server — with face_safe a copy with all faces blurred, otherwise the original (paths that serve it outside use the modes of evidence_get)"""
        return self.evidence_get(evidence_id, "strict" if face_safe else "original")[0]

    def face_blur_policy(self) -> dict:
        """Whether each face blur class blurs right now {app_others, app_target, app_general, out_identity, out_general} — face_blur.py"""
        return self.identity.face_blur()

    def face_blur_ready(self) -> bool:
        """Whether the face detection model used for face blur is present and its hash matches"""
        return bool(_identity.models_status()["detector"]["verified"])

    def _blur_img(self, img, people=(), targets=(), blur_others: bool = True, blur_target: bool = True) -> dict:
        """Blur the image in place (face detection model only — one thread at a time). IdentityError if the model is missing. → {faces, heads, kept} (face_blur.blur_frame)"""
        with self._blur_lock:
            if self._blur_engine is None:
                self._blur_engine = _identity.FaceEngine(detector_only=True)
            return _face_blur.blur_frame(self._blur_engine, _identity, img, people, targets, blur_others, blur_target)

    def outbound_blur(self, img, people=(), force: bool = False) -> dict | None:
        """Blur images that are sent out (external LLM quick answer · external vision model confirmation · 'unknown' improvement · live search correction) per the setting (out_general) — edits the image in place.
        force: blurring was decided when the quote · job started (blurs even if the setting was turned off in between). → {faces, heads, kept} if blurred, None if not.
        If blurring is needed but the face detection model is missing or blurring fails, ServiceError(face_safe_unavailable) — the original is never sent instead."""
        if not (force or self.face_blur_policy()["out_general"]):
            return None
        try:
            return self._blur_img(img, people)
        except _identity.IdentityError as e:
            raise ServiceError("face_safe_unavailable", i18n.Msg("evidence.face_safe_unavailable", reason=i18n.Msg("evidence.face_safe.models_missing")), 409,
                               details={"reason": "models_missing", "original_returned": False}) from e
        except Exception as e:                                          # noqa: BLE001 — no failure sends the original
            raise ServiceError("face_safe_unavailable", i18n.Msg("evidence.face_safe_unavailable", reason=i18n.Msg("evidence.face_safe.copy_failed_error", error=type(e).__name__)),
                               409, details={"reason": "processing_failed", "original_returned": False}) from e

    @staticmethod
    def _side(p: Path):
        """Side record of an evidence image (<ev>.anon.json) — None if missing, unreadable or malformed"""
        try:
            v = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        except (OSError, ValueError, RecursionError):
            return None
        return v if isinstance(v, dict) else None

    def evidence_get(self, evidence_id: str, face_safe: str | None = None) -> tuple[Path, dict]:
        """One evidence image → (file, info). face_safe is the serving mode (face_blur.py):
          None · "app"  per the face blur setting of the app screen — for a person identification run, the display copy made at run time (<ev>.jpg) if it honors the current setting, otherwise a copy with
                        all faces blurred. Other runs: with app_general on, a copy with all faces blurred (made now if missing); with it off, the original.
          "outbound"    per the setting for images that leave (used by connected external LLM tools — the old name "identity" is the same). For a person identification run with out_identity off, the same image as the app screen.
          "strict"      only a copy with all detected faces blurred (the 'save a face-blurred copy' option of the app).
          "original"    the original as is — used only inside the server (not accepted over HTTP).
        If a copy with all faces blurred is needed but missing or cannot be made, face_safe_unavailable — **the original is never given instead, in any case**.
        The copy for a person identification run is made together with the run — if it is missing, that is a processing failure. Copies for other runs need the face detection model.
        info: {evidence_id, run_id, identity_run, face_blur: all|partial|none, face_blur_rule, face_safe: applied|not_requested|not_applicable (old field),
               source: original|stored|generated, sha256 (of the file served), faces_blurred?, heads_blurred?}. Blur applies only to detected faces — undetected faces may remain."""
        mode = {None: "app", "identity": "outbound"}.get(face_safe, face_safe)
        if mode not in _face_blur.MODES:
            raise ServiceError("bad_request", i18n.Msg("evidence.face_safe_invalid"), 400)
        p = self.store.evidence_file(evidence_id)
        run_id = evidence_id.rsplit(".e", 1)[0] if p is not None else None
        if p is None or self.store.get_run(run_id) is None:           # evidence without a run record is not served — it cannot be known whether it is an identification run (the original is not given)
            raise ServiceError("evidence_not_found", i18n.Msg("evidence.not_found", evidence_id=str(evidence_id)), 404)
        kind = self._evidence_kind(run_id)                             # unknown if the plan cannot be read — always blur all faces (the original is not given)
        pol = self.face_blur_policy()
        need, rule = _face_blur.evidence_need(mode, kind, pol)
        info = {"evidence_id": evidence_id, "run_id": run_id, "identity_run": kind != "general", "run_kind": kind, "face_blur_rule": rule}
        anon, side = p.with_name(p.stem + ".anon.jpg"), p.with_name(p.stem + ".anon.json")
        if need == "view":                                             # person identification run: does the display copy honor the current app screen setting (it cannot if blur was turned on after the run)
            view = _face_blur.main_view(self._side(side))
            if _face_blur.view_ok(view, pol):
                lab = _face_blur.view_label(view)
                return p, {**info, "face_blur": lab, "face_safe": "applied" if lab == "all" else ("not_requested" if mode == "app" else "not_applicable"),
                           "source": "original", "sha256": contract.sha256_file(p)}
            need = "all"
        if need == "none":
            return p, {**info, "face_blur": "none", "face_safe": "not_requested" if mode in ("app", "original") else "not_applicable",
                       "source": "original", "sha256": contract.sha256_file(p)}
        fail = lambda reason, msg: ServiceError("face_safe_unavailable", i18n.Msg("evidence.face_safe_unavailable", reason=msg), 409,
                                                details={**info, "reason": reason, "original_returned": False})
        source = "stored"
        with self._blur_lock:                                          # so two requests do not make the same copy at once
            old = self._side(side) or {}
            if anon.is_file() and old.get("generated") == "request" and old.get("v") != FACE_SAFE_V:
                anon.unlink(missing_ok=True)                          # request copies made with an older method are made again
            if not anon.is_file():
                if kind == "identity":                                # the copy for an identification run is made with the run — if missing, it is a processing failure (for unknown runs it is made now — with everything blurred)
                    raise fail("anonymized_copy_missing", i18n.Msg("evidence.face_safe.anonymized_copy_missing"))
                import cv2
                try:
                    img = cv2.imread(str(p), cv2.IMREAD_COLOR)
                    if img is None:
                        raise fail("processing_failed", i18n.Msg("evidence.face_safe.evidence_unreadable"))
                    st = self._blur_img(img, self._person_boxes(run_id, evidence_id))   # cover the head area of people whose face was not detected
                    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
                    if not ok:
                        raise fail("processing_failed", i18n.Msg("evidence.face_safe.copy_failed"))
                    tmp = anon.with_name(anon.name + ".part")
                    tmp.write_bytes(buf.tobytes())
                    os.replace(tmp, anon)
                    side.write_text(json.dumps({"faces_blurred": int(st["faces"]), "heads_blurred": int(st["heads"]), "generated": "request", "v": FACE_SAFE_V}))
                except _identity.IdentityError as e:
                    raise fail("models_missing", i18n.Msg("evidence.face_safe.models_missing")) from e
                except ServiceError:
                    raise
                except Exception as e:                                   # noqa: BLE001 — no failure falls back to the original
                    raise fail("processing_failed", i18n.Msg("evidence.face_safe.copy_failed_error", error=type(e).__name__)) from e
                source = "generated"
            meta = self._side(side) or {}
        return anon, {**info, "face_blur": "all", "face_safe": "applied", "source": source, "sha256": contract.sha256_file(anon),
                      "scope": i18n.t("service.TaskService.face_safe_scope"),
                      **{k: meta[k] for k in ("faces_blurred", "heads_blurred") if k in meta}}

    def _person_boxes(self, run_id: str, evidence_id: str) -> list:
        """Person boxes drawn in this evidence image (from the run result) — for photo runs all people in that frame, for video evidence the one target drawn in that scene (representative scene · other appearance spans).
        A person is the label person or a role that looks for people in the plan (face_blur.person_roles — labels like 'worker' in the open vocabulary)."""
        run = self.store.get_run(run_id) or {}
        items = ((run.get("result") or {}).get("data") or {}).get("items") or []
        try:
            refs = self.store.evidence_refs(run_id)
        except (OSError, ValueError):
            refs = []
        ref = next((e for e in refs if e["evidence_id"] == evidence_id), {})
        plan = self._plan_of(run_id)
        roles = _face_blur.person_roles(plan) if plan is not None else _face_blur.ANY_ROLE   # if the plan is unknown, treat all detections as person candidates (the side that blurs more)
        people = [i for i in items if i.get("kind") == "detection" and (str(i.get("label")) == "person" or "*" in roles or i.get("role_id") in roles)]
        if ref.get("bbox") and (ref.get("object_ref") or ref.get("track_ref")):   # video: the box of the target of this evidence if it is a person (evidence for other appearance spans has only track_ref)
            oid, tid = (ref.get("object_ref") or {}).get("object_id"), (ref.get("track_ref") or {}).get("track_id")
            mine = any((oid is not None and (i.get("object_ref") or {}).get("object_id") == oid) or (tid is not None and (i.get("track_ref") or {}).get("track_id") == tid)
                       for i in people)
            return [[int(v) for v in ref["bbox"]]] if mine else []
        fi = int(ref.get("frame_index", 0))
        return [[int(v) for v in i["bbox"]] for i in people if int((i.get("frame_ref") or {}).get("frame_index", 0)) == fi]

    @staticmethod
    def languages() -> dict:
        """Language of server sentences: chosen by the Accept-Language of the request. If a sentence is missing in that language, English, then Korean. Translations are machine-translated drafts (translated_by·reviewed are carried as is).
        coverage is the share, among sentences moved to message IDs, that exists in that language — sentences not yet moved to IDs go out in Korean whatever language is requested."""
        return {"request_header": "Accept-Language", "response_header": "Content-Language", "source": i18n.SOURCE, "default": i18n.DEFAULT, "fallback": list(i18n.FALLBACK),
                "current": i18n.current(), "languages": i18n.languages(),
                "migrated": sorted({k.split(".")[0] for k in i18n.catalog(i18n.SOURCE)["messages"] if k not in (i18n.JOIN, i18n.LIST, i18n.CLIP, i18n.FORMS, i18n.SOURCE_CLIP)}),   # join · cut templates are not an API area (only those IDs are excluded)
                "note": i18n.t("languages.note" if i18n.DEFAULT == i18n.KO else "languages.note_server")}   # a server in another language says so

    def capabilities(self) -> dict:
        """Capability list (GET /api/v1/capabilities). Descriptions are given in the requested language — Korean · header-less requests get the original text as is.
        Fields that go into the interpretation LLM prompt (descriptions of actions) are always re-inserted in the source text by the prompt (interpret._prompt_actions)."""
        det, dev = device.detector(), device.local_device()
        models = []
        if det:
            concepts = sorted(set(det["targets"]) | set(det["classes"]))
            models.append({"card_id": det["card_id"], "block": "detect", "runtime": det["runtime"], "revision": det["revision"],
                           "available": det["engine_exists"], "classes": det["classes"], "concepts": concepts,
                           "concept_aliases": planner.CONCEPT_ALIASES, "license": i18n.resolve(device.license_entry(det, msgs=True))})
        mt = device.matcher()
        if mt:
            models.append({"card_id": mt["card_id"], "block": "attribute.clip", "runtime": mt["runtime"], "revision": mt["revision"],
                           "available": mt["engine_exists"] and mt["text_model_cached"], "license": i18n.resolve(device.matcher_license(mt, msgs=True))})
        od = device.open_detector()
        models.append({"card_id": od["card_id"], "block": "detect.open", "runtime": od["runtime"], "revision": od["revision"], "available": od["weights_cached"],
                       "concepts": [], "open_vocabulary": {"language": "en", "pattern": "^[a-z][a-z \\-]{0,40}$", "example": "tumbler",
                                                          "note": i18n.t("capability.open_vocabulary_note")},
                       "license": i18n.resolve(device.open_license(od, msgs=True))})
        pd, ocr = device.plate_detector(), device.ocr_models()
        models.append({"card_id": pd["card_id"], "block": "detect.within", "runtime": pd["runtime"], "revision": pd["revision"],
                       "available": pd["weights_cached"], "concepts": sorted(planner.PLATE_CONCEPTS), "license": i18n.resolve(device.plate_license(pd, msgs=True))})
        models.append({**device.ocr_model_ref(), "block": "ocr.text", "available": ocr["ready"],
                       "files": {k: {"file": m["file"], "ok": m["sha256_ok"]} for k, m in ocr["models"].items()}, "license": i18n.resolve(device.ocr_license(msgs=True))})
        return {"contracts": contract.SPEC_VERSION, "format_checks": contract.format_checks(),
                "blocks": blocks.public(), "models": models,
                "devices": [{**dev, "available": bool(det and det["engine_exists"])}],
                "inputs": {"kinds": ["image", "video", "camera", "screen"], "extensions": sorted(IMAGE_EXT), "max_bytes": self.image_max_bytes,
                           "video": {"extensions": sorted(VIDEO_EXT), "max_bytes": VIDEO_MAX_BYTES, "upload_max_bytes": VIDEO_UPLOAD_MAX_BYTES,
                                     "note": i18n.t("capability.video_note", timeline="GET /api/v1/runs/{run_id}/timeline")},
                           "registration": ["server_path", "upload"]},
                "actions": {"count": {"scopes": ["frame", "unique_tracks", "appearances"], "condition_kinds": ["text", "attribute"],
                                      "video": i18n.t("capability.actions.count.video")},
                            "find": {"output_kinds": ["answer"], "condition_kinds": ["text", "attribute"],
                                     "video": i18n.t("capability.actions.find.video")},
                            "track": {"inputs": ["video", "camera", "screen"], "output_kinds": ["answer", "events", "timeline"], "condition_kinds": ["text", "attribute"],
                                      "note": i18n.t("capability.actions.track.note")}},
                # what a task spec cannot express — if a request has such parts, do not submit it with them dropped (tell the user it cannot be done).
                "not_expressible": {
                    "rule": i18n.t("capability.not_expressible.rule"),
                    "kinds": [i18n.t("capability.not_expressible.relation"), i18n.t("capability.not_expressible.zone_line"), i18n.t("capability.not_expressible.time"),
                              i18n.t("capability.not_expressible.compare_rank"), i18n.t("capability.not_expressible.video_text"),
                              i18n.t("capability.not_expressible.whole_scene"), i18n.t("capability.not_expressible.measurement"),
                              i18n.t("capability.not_expressible.alert_monitoring"), i18n.t("capability.not_expressible.sound"),
                              i18n.t("capability.not_expressible.multi_input")],
                    "refused_by_plan": ["relation_not_supported", "constraint_not_supported", "execution_not_supported", "condition_not_supported", "scope_not_supported"]},
                "special_conditions": {
                    "selected": {"kind": "attribute", "attribute": "selected", "operator": "equals",
                                 "value": i18n.t("capability.special.selected.value"),
                                 "inputs": ["video"], "unknown_reason_codes": ["selection_not_found"],
                                 "note": i18n.t("capability.special.selected.note")},
                    "example": {"kind": "attribute", "attribute": "example", "operator": "equals",
                                "value": i18n.t("capability.special.example.value"),
                                "inputs": ["image", "video", "camera", "screen"], "unknown_reason_codes": ["example_similarity_unsure", "example_weaker_match"],
                                "thresholds": {"candidate_min": planner.EX_SIM_MIN, "true_min": planner.EX_TRUE_MIN, "margin": planner.EX_MARGIN, "score_kind": "similarity"},
                                "note": i18n.t("capability.special.example.note")}},
                "commands": {"what": i18n.t("capability.commands.what"),
                             "lookup": "GET /api/v1/commands/{command_id} → state started|succeeded|failed|interrupted, receipt, error",
                             "kinds": ["run.start", "run.cancel", "improvement.start", "quick_answer.start", "session.start", "session.stop", "model.install", "model.remove",
                                       "setup.prepare",
                                       "identity.settings", "identity.models", "identity.person_add", "identity.person_remove",
                                       "identity.collection_start", "identity.collection_confirm", "identity.collection_discard"],
                             "server_check": i18n.t("capability.commands.server_check"),
                             "async": {"kinds": ["model.install", "identity.models", "setup.prepare"], "how": i18n.t("capability.commands.async.how"),
                                       "progress": True, "cancel": True,
                                       "progress_fields": ["phase", "bytes_done", "bytes_total", "percent", "files_done", "files_total", "rate_bytes_per_s", "eta_s",
                                                           "cancellable", "cancel_requested", "elapsed_s"],
                                       "phases": ["queued", "planning", "downloading", "checking", "verifying", "registering"],
                                       "cancel_how": i18n.t("capability.commands.async.cancel_how", command_id="{command_id}"),
                                       "on_cancel": "partial_removed",
                                       "note": i18n.t("capability.commands.async.note", command_id="{command_id}")},
                             "by_command": ["/api/v1/quick_answers/by-command/{command_id}", "/api/v1/improvements/by-command/{command_id}"]},
                "identity": self._identity_caps(),
                "setup": {"what": i18n.t("capability.setup.what"),
                          "status": "GET /api/v1/setup → items[{id, state ready|incomplete|missing, required, needed_for, model, how}], features, next",
                          "prepare": i18n.t("capability.setup.prepare"),
                          "downloadable": ["attribute_verifier", "open_detector", "person_reid", "plate_detector"],
                          "deploy": i18n.t("capability.setup.deploy")},
                "model_library": {"what": i18n.t("capability.model_library.what"),
                                  "how": i18n.t("capability.model_library.how"),
                                  "installed": self._installed_concepts(),
                                  "formats": [{"format": "safetensors", "runtime": "transformers-torch", "what": i18n.t("capability.model_library.format.safetensors"),
                                               "errors": [i18n.t("capability.model_library.error.consent_required"), "bad_label_map(details.labels)", "format_not_supported",
                                                          i18n.t("capability.model_library.error.format_changed")]},
                                              {"format": "onnx", "runtime": "onnxruntime", "sources": ["hf", "file"],
                                               "what": i18n.t("capability.model_library.format.onnx"),
                                               "errors": [i18n.t("capability.model_library.error.consent_required"), i18n.t("capability.model_library.error.file_required"),
                                                          "labels_required(details.class_count_candidates)", "bad_label_map(details.labels)",
                                                          "onnx_external_data", "onnx_not_allowed", "onnx_unreadable", "onnx_check_failed", "onnx_run_failed",
                                                          "format_not_supported", "model_too_large", i18n.t("capability.model_library.error.format_changed")]}],
                                  "license_notice": {"version": model_library_notice_version(), "consent_keys": ["license_notice_copyleft", "license_notice_unclear"],
                                                     "ack": {"fields": ["version", "target", "text_sha256"], "forms": ["object", "list"]},   # fields · accepted forms of a bound acknowledgment (the old true form is no longer accepted)
                                                     "when": i18n.t("capability.model_library.license_notice.when")},
                                  "policy": (i18n.t("capability.model_library.policy"))},
                "quick_answer": {"what": i18n.t("capability.quick_answer.what"),
                                 "how": i18n.t("capability.quick_answer.how", id="{id}"),
                                 "sends": {"image": i18n.t("capability.quick_answer.sends.image"), "video": i18n.t("capability.quick_answer.sends.video"), "session": i18n.t("capability.quick_answer.sends.session")},
                                 "consent": i18n.t("capability.quick_answer.consent")},
                "sessions": {"kinds": ["camera", "screen"], "screen_modes": ["full", "window", "region"],
                             "app_capture": {"supported": True, "source": {"from": "app", "label": i18n.t("capability.sessions.app_capture.label"), "mode": i18n.t("capability.sessions.app_capture.mode")},
                                             "how": i18n.t("capability.sessions.app_capture.how"),
                                             "ingest": i18n.t("capability.sessions.app_capture.ingest")},
                             "camera_streams": {"supported": True, "source": {"device": "stream:<name>"}, "list": "GET /api/v1/sessions/sources → streams.items[].source_id",
                                                "how": i18n.t("capability.sessions.camera_streams.how")},
                             "how": i18n.t("capability.sessions.how", id="{id}"),
                             "use": [i18n.t("capability.sessions.use.photo"),
                                     i18n.t("capability.sessions.use.clip"),
                                     i18n.t("capability.sessions.use.watch"),
                                     i18n.t("capability.sessions.use.now")],
                             "consent": i18n.t("capability.sessions.consent"),
                             "preview": i18n.t("capability.sessions.preview"),
                             "storage": i18n.t("capability.sessions.storage")},
                "capture": {"how": i18n.t("capability.capture.how"),
                            "then": i18n.t("capability.capture.then")},
                "attributes": self._attribute_vocabulary(),
                "plan_edits": {"how": i18n.t("capability.plan_edits.how"),
                               "allowed": planner.plan_edits(),
                               "forbidden": [i18n.t("capability.plan_edits.forbidden.intent"), i18n.t("capability.plan_edits.forbidden.blocks"), i18n.t("capability.plan_edits.forbidden.paths")],
                               "on_unsupported": i18n.t("capability.plan_edits.on_unsupported")},
                "conditions": {"text": {"operators": ["contains", "equals"],
                                        "roles": i18n.t("capability.conditions.text.roles"),
                                        "unknown_reason_codes": ["plate_not_found", "text_not_found", "text_not_read", "ocr_low_confidence", "format_mismatch", "region_missing",
                                                                 "parent_ambiguous"]}},
                "reading": {"what": i18n.t("capability.reading.what"),
                            "shapes": [i18n.t("capability.reading.shape.all"),
                                       i18n.t("capability.reading.shape.on_object"),
                                       i18n.t("capability.reading.shape.plate"),
                                       i18n.t("capability.reading.shape.condition")],
                            "result": i18n.t("capability.reading.result"),
                            "scripts": i18n.t("capability.reading.scripts"), "quality": i18n.t("capability.reading.quality"),
                            "not_yet": [i18n.t("capability.reading.not_yet.video"), i18n.t("capability.reading.not_yet.two_levels"), i18n.t("capability.reading.not_yet.or_parent"), i18n.t("capability.reading.not_yet.meaning")]},
                "languages": self.languages(),
                "request_checks": self.request_checks(),
                "limits": {"concurrent_runs": 1, "run_timeout_s": self.run_timeout_s}}

    @staticmethod
    def request_checks() -> dict:
        """The check the server runs on its own to see whether the interpretation LLM silently dropped part of the request — what it checks with and which request languages it covers.
        Missing parts appear in interpretation.unexpressed · the warning request_part_not_expressed · the quality notes of the plan · the opening of the answer sentence of the run."""
        from . import morph
        st = morph.status(msgs=True)                              # reason texts are received as sentences and resolved in the request language (Korean as is)
        why = lambda m: None if m is None else i18n.text_of(m)    # noqa: E731
        ko = st["ko"]
        names = {"en": i18n.t("capability.request_checks.lang.en"), "zh": i18n.t("capability.request_checks.lang.zh"), "ru": i18n.t("capability.request_checks.lang.ru"), "ja": i18n.t("capability.request_checks.lang.ja")}
        langs = {"ko": {"method": "morphological_analyzer" if ko["available"] else "word_shape", "analyzer": ko["analyzer"], "version": ko["version"],
                        "why_not_analyzer": why(ko["why_unavailable"])}}
        for lang in ("en", "zh", "ru", "ja"):                      # dependency parsing (spaCy) — if not installed, that language is not checked
            x = st[lang]
            langs[lang] = {"method": "dependency_parser" if x["available"] else None, "analyzer": x["analyzer"], "version": x["version"], "why_not_analyzer": why(x["why_unavailable"])}
        missing = [names[k] for k in names if not st[k]["available"]]
        return {"dropped_modifiers": {
            "what": i18n.t("capability.request_checks.dropped.what"),
            "languages": langs,
            "not_checked": (i18n.t("capability.request_checks.dropped.not_checked")
                            + (i18n.t("capability.request_checks.dropped.not_installed", names=", ".join(missing)) if missing else "")),
            "limits": [i18n.t("capability.request_checks.dropped.limit.named"), i18n.t("capability.request_checks.dropped.limit.predicate"), i18n.t("capability.request_checks.dropped.limit.has_condition"),
                       i18n.t("capability.request_checks.dropped.limit.parsing")]},
            "capture_context": {
                "what": (i18n.t("capability.request_checks.capture_context.what")),
                "anchor": i18n.t("capability.request_checks.capture_context.anchor"),
                "languages": {"ko": {"method": "morphological_analyzer" if ko["available"] else None}}, "not_checked": i18n.t("capability.request_checks.capture_context.not_checked")},
            "scene_narrowing": {
                "what": (i18n.t("capability.request_checks.scene_narrowing.what")),
                "languages": {"ko": {"method": "morphological_analyzer" if ko["available"] else None}}}}

    @staticmethod
    def _installed_concepts() -> list:
        try:
            from . import model_library
            return [{"card_id": r["card_id"], "classes": r["classes"], "license": r.get("license") or "unknown",
                     **({"runtime": r["runtime"]} if r.get("runtime") else {})} for r in model_library._load()]
        except Exception:                                                # noqa: BLE001
            return []

    @staticmethod
    def _attribute_vocabulary() -> dict:
        try:
            import domains
            from . import attributes
            return {"targets": attributes.vocabulary(domains.load(attributes.CURATED_DOMAIN)), "operators": ["equals", "not_equals"],
                    "domain": attributes.CURATED_DOMAIN,
                    "other_domains": attributes.domain_vocabularies(),
                    "roles": i18n.t("capability.attributes.roles"),
                    "unknown_reason_codes": ["attribute_low_confidence", "attribute_unreliable", "occluded", "region_missing", "observations_disagree",
                                             attributes.FREE_REASON],
                    "note": i18n.t("capability.attributes.note"),
                    "free_phrases": {
                        "what": i18n.t("capability.attributes.free_phrases.what"),
                        "block": "attribute.phrase", "reason_code": attributes.FREE_REASON, "score_kind": "similarity",
                        "condition": {"kind": "attribute", "attribute": i18n.t("capability.attributes.free_phrases.attribute"), "operator": "equals | not_equals",
                                      "value": i18n.t("capability.attributes.free_phrases.value", max=str(attributes.FREE_VALUE_MAX))},
                        "rules": [i18n.t("capability.attributes.free_phrases.rule.english"),
                                  i18n.t("capability.attributes.free_phrases.rule.self_only"),
                                  i18n.t("capability.attributes.free_phrases.rule.kind_as_concept"),
                                  i18n.t("capability.attributes.free_phrases.rule.person_concept"),
                                  i18n.t("capability.attributes.free_phrases.rule.not_live_or_reading_parent"),
                                  i18n.t("capability.attributes.free_phrases.rule.claim"),
                                  i18n.t("capability.attributes.free_phrases.rule.person_stop")],
                        "person": {"what": i18n.t("capability.attributes.free_phrases.person.what"),
                                   "how": i18n.t("capability.attributes.free_phrases.person.how")},
                        "confirmation": {"endpoint": "GET|POST /api/v1/runs/{run_id}/confirmation", "methods": list(_confirm_methods()),
                                         "user": i18n.t("capability.attributes.free_phrases.confirmation.user"),
                                         "local_vlm": i18n.t("capability.attributes.free_phrases.confirmation.local_vlm"),
                                         "external_vlm": i18n.t("capability.attributes.free_phrases.confirmation.external_vlm"),
                                         "record": i18n.t("capability.attributes.free_phrases.confirmation.record")}}}
        except Exception as e:                                           # noqa: BLE001
            return {"error": f"{type(e).__name__}: {e}"}

    # ── internal: state records ──
    def _event(self, run_id: str, **kw):
        with self.lock:
            if run_id not in self._seq:
                evs = self.store.events(run_id, 0, limit=1_000_000)
                self._seq[run_id] = evs[-1]["seq"] if evs else 0
            self._seq[run_id] += 1
            self.store.append_event(run_id, {"seq": self._seq[run_id], "at": device.now(), **kw})

    def _save(self, run: dict):
        run["updated_at"] = device.now()
        try:
            contract.validate("run", run)
        except contract.ContractError as e:                             # a record that violates the contract is a bug — keep it, do not hide it
            print(f"[tasks] warning: RunRecord contract violation {run.get('run_id')}: {e}", file=sys.stderr)
        self.store.put_run(run)

    def _set_state(self, run: dict, state: str, **extra):
        run["state"] = state
        run.update(extra)
        self._save(run)
        self._event(run["run_id"], type="state", state=state)

    def _finish(self, run: dict, state: str, error: dict | None = None, result: dict | None = None, failed_node: str | None = None,
                error_msg=None, summary_msg=None, reason_side: dict | None = None):
        """error_msg · summary_msg: sentences (i18n.Msg) of the error text · the one-line result (result.summary) — the record keeps the text (source) as is, and the IDs and values go to the side file of the run folder
        (no fields are added to the contract document). When sent out as a response, shown_run resolves them in the language of that request.
        reason_side: side fields for verdict reasons {path under result.data: {msg, src}} — already checked by _reason_side. Only merged here."""
        now = device.now()
        side = self.store.get_run_msgs(run["run_id"])
        before = dict(side)
        for k in [k for k in side if k.startswith(("error.", "result.")) or re.match(r"node_states\.\d+\.error\.", k)]:
            side.pop(k)                                               # error · result sentences left earlier — the newly finished one overwrites them
        for i, ns in enumerate(run.get("node_states") or []):
            if state == "failed" and ns["node_id"] == failed_node:
                ns.update(state="failed", finished_at=now, error=dict(error))
                if isinstance(error_msg, i18n.Msg) and isinstance(ns["error"].get("message"), str):
                    i18n.keep(run, f"node_states.{i}.error.message", error_msg, side=side, source=ns["error"]["message"])
            elif ns["state"] == "running":
                ns.update(state="cancelled", finished_at=now)
            elif ns["state"] == "pending":
                ns["state"] = "skipped"
        run.pop("error", None)
        if error:
            run["error"] = error
            if isinstance(error_msg, i18n.Msg) and isinstance(error.get("message"), str):
                i18n.keep(run, "error.message", error_msg, side=side, source=error["message"])
        if result is not None:
            run["result"] = result
            if isinstance(summary_msg, i18n.Msg) and isinstance(result.get("summary"), str):
                i18n.keep(run, "result.summary", summary_msg, side=side, source=result["summary"])
            for path, ent in (reason_side or {}).items():
                side["result.data." + path] = ent
        if side != before:
            self._put_run_msgs(run["run_id"], side)
        run["finished_at"] = now
        self.cancel_requested.discard(run["run_id"])
        self._asked_ts.pop(run["run_id"], None)
        # The temporary copy of the live 'current scene' is always deleted. A run that did not succeed leaves no image from that scene —
        # not only the original (e0) but also the box image (e1) · crops the output block already wrote are the same scene (they stayed behind when a cancel · timeout · restart came after the output)
        rd = self.store.run_dir(run["run_id"])
        snap = rd / "snapshot.jpg"
        plan = self.store.get_plan(run.get("plan_id"), run.get("plan_revision"))[0] if run.get("plan_id") else None
        from_live_frame = snap.exists() or any(n.get("block") == "source.session_frame" for n in (plan or {}).get("nodes", []))
        snap.unlink(missing_ok=True)
        import shutil
        shutil.rmtree(rd / "work", ignore_errors=True)                 # original scenes of the worker (one per chunk, unblurred) — the worker deletes them at the end, but they remain after a forced kill
        if state != "succeeded" and from_live_frame:
            shutil.rmtree(rd / "evidence", ignore_errors=True)
        pid = (self._id_runs.pop(run["run_id"], None) or {}).get("person_id")
        if pid is not None:                                            # record the end of an identification run in the audit log (numbers only)
            preds = [i for i in ((result or {}).get("data") or {}).get("items", []) if i.get("kind") == "predicate"]
            self.identity.audit("search_finished", run_id=run["run_id"], person_id=pid, state=state,
                                **({"matched": sum(1 for p in preds if p["value"] == "true"), "unknown": sum(1 for p in preds if p["value"] == "unknown"),
                                    "not_matched": sum(1 for p in preds if p["value"] == "false")} if result is not None else {}),
                                **({"error_code": error.get("code")} if error else {}))
        self._set_state(run, state)

    def _node(self, run: dict, node_id: str, state: str, info=None):
        now = device.now()
        for ns in run["node_states"]:
            if ns["node_id"] == node_id:
                ns["state"] = state
                ns["started_at" if state == "running" else "finished_at"] = now
        self._save(run)
        self._event(run["run_id"], type="node", node_id=node_id, state=state, **({"info": info} if info else {}))

    # ── internal: runs ──
    def _loop(self):
        while True:
            run_id = self.q.get()
            try:
                self._execute(run_id)
            except Exception as e:                                       # noqa: BLE001
                with self.lock:
                    run = self.store.get_run(run_id)
                    if run and run["state"] not in TERMINAL:
                        self._finish(run, "failed", error={"code": "internal_error", "message": f"{type(e).__name__}: {e}"[:2000], "retryable": False})

    def _take_snapshot(self, run: dict, session_id: str, max_age_s: float) -> dict:
        """Pin one 'current scene' of a live session to this run → the record to give the runner. 'Current' = the buffer frame closest to when the run started (run.created_at).
        If that scene was pushed out of the buffer while waiting for earlier runs, the newest frame is used (the capture time is kept in the result).
        If the captured scene is more than max_age_s older than the start, the input has stopped — 'now' is not answered with a stale scene.
        The file (runs/<id>/snapshot.jpg) is deleted when the run ends — only the evidence images of successful runs remain."""
        from datetime import datetime, timezone
        asked = self._asked_ts.pop(run["run_id"], None)              # request time (fractional seconds). Without it (direct call) created_at — truncated to seconds, so add half a second to aim at the middle
        if asked is None:
            try:
                asked = datetime.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() + 0.5
            except (KeyError, ValueError):
                asked = time.time()
        try:                                                         # pick by time — counting 'N seconds before the newest frame' would pick further into the past by as long as the input stalled
            data, e = self._sess(self.sessions.frame, session_id, 0.0, asked)
        except ServiceError as err:
            if err.code != "capture_out_of_range":
                raise
            data, e = self._sess(self.sessions.frame, session_id, 0.0)
        if asked - float(e["ts"]) > max_age_s:
            raise ServiceError("session_stalled", i18n.Msg("run.session_stalled", seconds=f"{asked - float(e['ts']):.0f}"), 409, retryable=True)
        p = self.store.run_dir(run["run_id"]) / "snapshot.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return {"path": str(p), "sha256": contract.sha256_bytes(data), "seq": int(e["seq"]), "t_rel": float(e["t_rel"]), "scale": float(e.get("scale") or 1.0),
                "captured_at": datetime.fromtimestamp(float(e["ts"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "session_id": session_id}

    def _put_run_msgs(self, run_id: str, side: dict):
        try:
            self.store.put_run_msgs(run_id, side)
        except (OSError, ValueError) as e:                            # keep the run record even if the side file cannot be written (then the written source text goes out as is) — also for unrecordable characters (ValueError)
            print(f"[tasks] warning: could not write the message side file of run {run_id}: {type(e).__name__}: {e}", file=sys.stderr)

    def _fail(self, run, code, message, retryable=False, node_id=None):
        """End the run as failed. message is text or a sentence (i18n.Msg) — the run record gets the source (Korean) text (a background thread does not know the request language).
        For a sentence, the ID and values are kept in the side file of the run folder and given in the language of the request in responses."""
        err = {"code": code, "message": i18n.source_text(message), "retryable": retryable, **({"node_id": node_id} if node_id else {})}
        self._finish(run, "failed", error=err, failed_node=node_id, error_msg=message if isinstance(message, i18n.Msg) else None)

    def _worker_failed(self, run, error: dict):
        """Error line sent by the worker process → run failure. If the server knows the ID and values sent along (msg), the record gets the source text the server resolved and the ID and values go to the side file —
        the worker process re-reads the sentence files on every error, so during an update of those files it may send an ID or another language (English).
        Without an ID, or with an ID the server does not know (a new sentence), the sent text is kept as is — and that text goes out in the response too."""
        return self._fail(run, error["code"], i18n.stored(error.get("msg")) or error["message"], bool(error.get("retryable")), error.get("node_id"))

    def _execute(self, run_id: str):
        with self.lock:
            run = self.store.get_run(run_id)
            if not run or run["state"] != "queued":
                return
            self._set_state(run, "preparing", started_at=device.now())
            plan, psha = self.store.get_plan(run["plan_id"], run["plan_revision"])
            if plan is None or psha != run["plan_sha256"]:
                return self._fail(run, "plan_snapshot_mismatch", i18n.Msg("run.fail.plan_snapshot_mismatch"))
            inp = self.store.get_input(run["input_ids"][0])
            live = bool(inp) and inp["kind"] in ("camera", "screen")
            sess = None
            if live:                                                      # live session: there is no file — the session must be running
                try:
                    sess = self._sess(self.sessions.active, inp["session_id"])
                except ServiceError as e:
                    return self._fail(run, e.code, i18n.msg_of(e) or e.message, node_id="src")
                path = None
            else:
                path = self.store.input_dir(inp["input_id"]) / inp["file"] if inp else None
                if not path or not path.is_file():
                    return self._fail(run, "input_missing", i18n.Msg("run.fail.input_file_missing"), node_id="src")
            det = device.detector()
            blocks_used = {n["block"] for n in plan["nodes"]}
            for n in plan["nodes"]:                                       # video tracking goes through the same readiness checks according to the chosen detector
                if n["block"] == "track.video" and n["params"].get("detector") != "hf":
                    blocks_used.add("detect.open" if n["params"].get("detector") in ("open", "example") else "detect")
                if n["block"] == "detect.example":                        # example detection also draws candidate boxes with OWLv2
                    blocks_used.add("detect.open")
            if "detect" in blocks_used and (det is None or not det["engine_exists"]):
                return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.detector_engine_missing_deploy"), node_id="det")
            job = {"run_id": run_id, "plan": plan, "evidence_dir": str(self.store.run_dir(run_id) / "evidence"), "detector": det,
                   "input": ({"input_id": inp["input_id"], "kind": inp["kind"], "session_id": inp["session_id"]} if live
                             else {"input_id": inp["input_id"], "path": str(path), "sha256": inp["sha256"]})}
            if live:
                job["session"] = {"dir": self.sessions.spool(inp["session_id"]), "fps": sess["fps"], "session_id": inp["session_id"]}
            if "detect.open" in blocks_used:
                od = device.open_detector()
                if not od["weights_cached"]:
                    return self._fail(run, "model_weights_missing", i18n.Msg("run.fail.open_detector_weights_missing"), node_id="det")
                job["open_detector"] = od
            xnode = next((n for n in plan["nodes"] if n["block"] == "detect.hf" or (n["block"] == "track.video" and n["params"].get("detector") == "hf")), None)
            if xnode is not None:                                         # fetched detection model: the registration must remain and the weights of that revision must be in the cache
                from . import model_library
                rec = next((r for r in model_library._load() if r["card_id"] == (xnode.get("model") or {}).get("card_id")), None)
                st = model_library.status(rec) if rec else None
                if st and st["weights_cached"] and st.get("runtime") == "onnxruntime" and st["revision"] != (xnode.get("model") or {}).get("revision"):
                    return self._fail(run, "model_changed", i18n.Msg("run.fail.model_registered_again"),
                                      node_id=xnode["node_id"])
                if not st or not st["weights_cached"] or st["revision"] != (xnode.get("model") or {}).get("revision"):
                    return self._fail(run, "model_weights_missing", i18n.Msg("run.fail.library_model_gone"),
                                      node_id=xnode["node_id"])
                want_sha = (xnode.get("model") or {}).get("artifact_sha256")
                if want_sha and st.get("sha256") != want_sha:               # a different file was registered again under the same name — not the file the plan saw
                    return self._fail(run, "model_changed", i18n.Msg("run.fail.detection_model_file_changed"), node_id=xnode["node_id"])
                asked = set((xnode.get("params") or {}).get("concepts") or [])
                if not asked <= set(rec.get("classes") or []):              # the same model was registered again with a different class mapping — running it as is would 'succeed' with 0 results
                    return self._fail(run, "model_changed", i18n.Msg("run.fail.model_class_mapping_changed"),
                                      node_id=xnode["node_id"])
                job["extra_detector"] = st
            enode = next((n for n in plan["nodes"] if n["block"] == "detect.example" or (n["block"] == "track.video" and n["params"].get("detector") == "example")), None)
            if enode is not None:                                         # example detection: the reference image must be unchanged since registration
                ex = enode["params"]["example"]
                ein = self.store.get_input(ex["input_id"])
                ep = self.store.input_dir(ex["input_id"]) / ein["file"] if ein else None
                if not ep or not ep.is_file():
                    return self._fail(run, "input_missing", i18n.Msg("run.fail.reference_input_missing"), node_id=enode["node_id"])
                if ein["sha256"] != ex["sha256"]:
                    return self._fail(run, "input_changed", i18n.Msg("run.fail.reference_image_changed"), node_id=enode["node_id"])
                mt = device.matcher()
                if not mt or not mt["engine_exists"]:
                    return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.reference_similarity_engine_missing"), node_id=enode["node_id"])
                job.update(example={"path": str(ep), "sha256": ex["sha256"], **({"bbox": ex["bbox"]} if ex.get("bbox") else {})}, matcher=mt)
            idn = next((n for n in plan["nodes"] if n["block"] == "identity.face"), None)
            if idn is not None:                                           # person identification: recheck policy · references right before the run — if turned off or deleted after planning, it does not run
                self._identity_purge()
                ok, why = self.identity.active(live)
                if not ok:
                    return self._fail(run, why[0], why[1], node_id="idf")
                if idn["params"].get("terms_version") != _identity.TERMS_VERSION:
                    return self._fail(run, "config_changed", i18n.Msg("run.fail.terms_version_changed"), node_id="idf")
                rf = self.identity.references_for(idn["params"]["person_id"], live)     # for live input, recheck with the current settings even the rule that excludes collected references
                refs = rf["use"]
                want = {(r["ref_id"], r["image_sha256"]) for r in idn["params"]["references"]}
                if not refs and rf["collected_excluded"]:                    # after planning, collection was turned off or put on hold / 'live identification with collected references' was turned off
                    if rf["excluded_by"] == "collect_enabled":
                        return self._fail(run, "policy_collect_disabled", i18n.Msg("run.fail.collected_references_collect_off"), node_id="idf")
                    return self._fail(run, "policy_identity_collected_realtime_disabled",
                                      i18n.Msg("run.fail.collected_references_live_off"), node_id="idf")
                if not refs or {(r["ref_id"], r["image_sha256"]) for r in refs} != want:
                    return self._fail(run, "config_changed" if refs else "identity_reference_not_found",
                                      i18n.Msg("run.fail.face_references_or_settings_changed"), node_id="idf")
                if not _identity.models_status()["ready"]:
                    return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.face_model_missing"), node_id="idf")
                fbp = self.face_blur_policy()                                  # display copy for this run: the app screen setting at run time (if blur is turned on later, a copy with everything blurred is served)
                job["identity"] = {"person_id": idn["params"]["person_id"], "refs": [r["path"] for r in refs],   # features only as paths — not written into job.json
                                   "blur_target": fbp["app_target"], "blur_others": fbp["app_others"]}
                self.identity.note_run(run_id)
                self.identity.audit("search_started", run_id=run_id, person_id=idn["params"]["person_id"], reference_sha256=sorted(r["image_sha256"] for r in refs),
                                    reference_origins=sorted({r["origin"] for r in refs}), collected_excluded=rf["collected_excluded"],
                                    input_id=inp["input_id"], input_kind=inp["kind"], input_sha256=inp.get("sha256"),
                                    **({"session_id": inp.get("session_id")} if live else {}))
                self._id_runs[run_id] = {"person_id": idn["params"]["person_id"], "live": live, "collected": any(r["origin"] == "collected" for r in refs)}
            if "detect.within" in blocks_used:
                pd = device.plate_detector()
                if not pd["weights_cached"]:
                    return self._fail(run, "model_weights_missing", i18n.Msg("run.fail.plate_detector_weights_missing"),
                                      node_id=next(n["node_id"] for n in plan["nodes"] if n["block"] == "detect.within"))
                job["plate_detector"] = pd
            if "ocr.text" in blocks_used or "detect.text" in blocks_used:
                ocr = device.ocr_models()
                if not ocr["ready"]:
                    return self._fail(run, "ocr_model_missing", i18n.Msg("run.fail.ocr_not_ready"), node_id="ocr")
                aux = device.ocr_aux()                                    # locations of the text detection · orientation models — passed directly to prevent downloads during the run
                if "detect.text" in blocks_used and not aux["ready"]:
                    return self._fail(run, "ocr_model_missing", i18n.Msg("run.fail.text_locator_missing_install"),
                                      node_id=next(n["node_id"] for n in plan["nodes"] if n["block"] == "detect.text"))
                job["ocr"] = {**ocr, "aux": aux}
            drift = self._config_drift(plan)                             # do not run if the current configuration differs from the approved one (model revision · domain · calibration table)
            if drift:
                return self._fail(run, "config_changed", i18n.Msg("run.fail.config_drift", items=i18n.joined([d["msg"] for d in drift], "; ")),
                                  node_id=drift[0]["node_id"])
            if "attribute.clip" in blocks_used:
                mt = device.matcher()
                if not mt or not mt["engine_exists"]:
                    return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.attribute_matcher_engine_missing"), node_id="attr")
                if not mt["text_model_cached"]:
                    return self._fail(run, "model_weights_missing", i18n.Msg("run.fail.attribute_text_model_missing"), node_id="attr")
                from . import attributes as _attrs
                ap = next(n for n in plan["nodes"] if n["block"] == "attribute.clip")["params"]
                try:
                    groups, regions, curated = _attrs.node_groups(ap)        # the domain pinned in the plan (urban_street for old plans)
                except Exception as e:                                       # noqa: BLE001
                    return self._fail(run, "domain_missing", i18n.Msg("run.fail.domain_unreadable", domain=str(ap.get('domain')), error=type(e).__name__), node_id="attr")
                job.update(matcher=mt, domain_groups=groups, domain_regions=regions,
                           calibration=_attrs.calibration() if curated else {})   # the calibration table was measured only with the urban_street sentence templates
            phr = next((n for n in plan["nodes"] if n["block"] == "attribute.phrase"), None)
            if phr is not None:                                           # free phrases (candidate order only, no verdict) — use the same CLIP matcher engine and text model
                mt = device.matcher()
                if not mt or not mt["engine_exists"]:
                    return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.attribute_matcher_clip_engine_missing"), node_id="phr")
                if not mt["text_model_cached"]:
                    return self._fail(run, "model_weights_missing", i18n.Msg("run.fail.phrase_text_model_missing"), node_id="phr")
                job.setdefault("matcher", mt)
                if phr["params"].get("about") == "person":                # free phrases about people: recheck the switch and the terms version right before the run (it may have been turned off after planning)
                    ok, why = self.identity.active_person_phrases()
                    if not ok:
                        return self._fail(run, why[0], why[1], node_id="phr")
                    if phr["params"].get("terms_version") != _identity.TERMS_VERSION:
                        return self._fail(run, "config_changed", i18n.Msg("run.fail.terms_version_changed"), node_id="phr")
                    self.identity.audit("person_phrase_search_started", run_id=run_id, input_id=inp["input_id"], input_kind=inp["kind"],
                                        input_sha256=inp.get("sha256"), conditions=len(phr["params"]["conditions"]),
                                        query=" | ".join(c["claim"] for c in phr["params"]["conditions"]),     # the phrase is visible only in the admin view (AUDIT_PRIVATE)
                                        **({"session_id": inp.get("session_id")} if live else {}))
            links = [n["params"] for n in plan["nodes"] if n["block"] == "track.video" and n["params"].get("link") == "appearance"]
            if any(p.get("link_by") == "person_reid" for p in links):    # linking person tracklets — person re-identification model (the run side checks it against the file pinned in the plan)
                rd = device.reid_model()
                if not rd["ready"]:
                    return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.reid_model_missing"), node_id="trk")
                job["reid"] = {"path": rd["path"], "sha256": rd["sha256"], "input_hw": device.REID["input_hw"]}
            if any(p.get("link_by") != "person_reid" for p in links) and "matcher" not in job:
                mt = device.matcher()                                     # linking tracklets by appearance — the same CLIP B/16 image engine as the attribute matcher
                if not mt or not mt["engine_exists"]:
                    return self._fail(run, "model_artifact_missing", i18n.Msg("run.fail.appearance_engine_missing_deploy"), node_id="trk")
                job["matcher"] = mt
            snap = next((n for n in plan["nodes"] if n["block"] == "source.session_frame"), None)
            if snap is not None:                                          # the live 'current scene': captured after all readiness checks pass, right before launching the runner
                try:
                    job["snapshot"] = self._take_snapshot(run, inp["session_id"], float(snap["params"]["max_age_s"]))
                except ServiceError as e:
                    return self._fail(run, e.code, i18n.msg_of(e) or e.message, retryable=e.retryable, node_id="src")
            jp = self.store.run_dir(run_id) / "job.json"
            jp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
            if run_id in self.cancel_requested:
                return self._finish(run, "cancelled")
            limit = self.run_timeout_s
            ssn = next((n for n in plan["nodes"] if n["block"] == "source.session"), None)
            if ssn is not None:                                           # live: runs for the set duration — keeps the session from shutting down as idle meanwhile
                limit = self.run_timeout_s + float(ssn["params"]["duration_s"]) * 1.5
                self.sessions.recs[inp["session_id"]]["_used"] = time.time() + float(ssn["params"]["duration_s"])
            src = next((n for n in plan["nodes"] if n["block"] == "source.video"), None)
            if src is not None:                                           # video: sample count × per-frame cost (open vocabulary is slow)
                pr = (inp.get("probe") or {})
                samples = min(float(src["params"].get("max_samples") or 3000), (pr.get("duration_s") or 600) * float(src["params"]["sample_fps"]))
                slow = any(n["block"] == "track.video" and n["params"].get("detector") == "open" for n in plan["nodes"])
                limit = self.run_timeout_s + samples * (0.4 if slow else 0.08)
            self._limits[run_id] = limit
            log = open(self.store.run_dir(run_id) / "worker.log", "ab")
            env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",   # planning · running do not download
                   "EFANTAS_LANG": i18n.DEFAULT}                        # the worker writes in the server's language — its reason ids are checked against it (_reason_side)
            proc = subprocess.Popen([self.python, str(WORKER), str(jp)], stdout=subprocess.PIPE, stderr=log, stdin=subprocess.DEVNULL,
                                    text=True, start_new_session=True, preexec_fn=_pdeathsig, env=env)
            self.procs[run_id] = proc
        lines: queue.Queue = queue.Queue()
        threading.Thread(target=lambda: ([lines.put(l) for l in proc.stdout], lines.put(None)), daemon=True).start()
        limit = self._limits.pop(run_id, self.run_timeout_s)
        deadline = time.time() + limit
        result = error = reason_raw = None
        timed_out = False
        exited_at = None
        while True:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                if time.time() > deadline:
                    timed_out = True
                    _killpg(proc, signal.SIGKILL)
                    break
                if proc.poll() is not None:                 # if it ended but the pipe did not close (grandchild processes etc.), read only a little longer
                    exited_at = exited_at or time.time()
                    if time.time() - exited_at > 1.0:
                        break
                continue
            if line is None:
                break
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError):                            # skip broken lines · too-deeply nested lines (so the whole run does not break)
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "reason_msgs":                            # IDs and values of verdict reasons — held apart from the result and checked outside the lock
                reason_raw = msg.get("msgs")
                continue
            with self.lock:
                run = self.store.get_run(run_id)
                if msg.get("type") == "node":
                    if run["state"] == "preparing" and msg.get("state") == "running":
                        self._set_state(run, "running")
                    self._node(run, msg["node_id"], msg["state"], msg.get("info"))
                elif msg.get("type") == "progress":                      # video processing progress (every 2 seconds) — recorded only as run events. Order by event seq (monotonically increasing)
                    self._event(run_id, type="progress", node_id=msg.get("node_id"), total=msg.get("total"),   # total stays null if unknown
                                **{k: msg[k] for k in ("done", "unit", "tracks", "frames_read", "pts_s", "effective_fps", "input_id", "session_id")
                                   if msg.get(k) is not None})
                elif msg.get("type") == "result":
                    result = msg
                elif msg.get("type") == "error":
                    error = msg
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _killpg(proc, signal.SIGKILL)
            proc.wait()
        proc.stdout.close()
        log.close()
        reason_side = self._reason_side((result or {}).get("items"), reason_raw) if result is not None and reason_raw is not None else {}
        with self.lock:
            self.procs.pop(run_id, None)
            run = self.store.get_run(run_id)
            if run_id in self.cancel_requested or run["state"] == "cancelling":
                return self._finish(run, "cancelled")
            if timed_out:
                return self._fail(run, "timeout", i18n.Msg("run.fail.timeout", seconds=f"{limit:.0f}"), retryable=True)
            if error:
                return self._worker_failed(run, error)
            if result is None:
                return self._fail(run, "worker_crashed", i18n.Msg("run.fail.worker_crashed", exit_code=str(proc.returncode)), retryable=True)
            data = {"spec_version": contract.SPEC_VERSION["data"], "run_id": run_id, "items": result["items"]}
            try:
                contract.validate("data", data)
                for ev in result["evidence"]:
                    contract.validate("evidence", ev)
            except contract.ContractError as e:
                return self._fail(run, "result_invalid", i18n.Msg("run.fail.result_invalid", error=str(e)))
            self.store.put_evidence(run_id, result["evidence"])
            tl = (result.get("extra") or {}).get("timeline")
            if tl:                                                        # appearance spans — the Data contract has no place for them, so they are kept separately (GET …/timeline)
                tp = self.store.run_dir(run_id) / "timeline.json"
                tp.write_text(json.dumps({"run_id": run_id, **tl}, ensure_ascii=False), encoding="utf-8")
            task, _ = self.store.get_task(run["task_id"])
            complete = bool((((result.get("extra") or {}).get("timeline") or {}).get("processed") or {}).get("complete", True))
            note = self.store.get_task_note(run["task_id"]) or {}
            summary_m = self._note_summary(note, task, data, plan, result.get("extra"))   # the one-line result — source text in the record, request language in responses
            self._finish(run, "succeeded", result={"complete": complete, "summary": i18n.source_text(summary_m),
                                                   "data": data, "evidence_ids": [e["evidence_id"] for e in result["evidence"]]}, summary_msg=summary_m,
                         reason_side=reason_side)

    REASON_PATH = re.compile(r"items\.(0|[1-9][0-9]*)\.(?:reason|condition_results\.(0|[1-9][0-9]*)\.reason)", re.ASCII)
    REASON_ITEM_MAX = 4096                                              # cap on the ID and values (JSON) of one reason
    REASON_SIDE_MAX = 1_000_000                                         # cap (bytes) on the reason side fields of one run — if exceeded, none are kept (so one response does not mix two languages)

    @classmethod
    def _reason_side(cls, items, raw) -> dict:
        """IDs and values of verdict reasons sent by the worker process {path: {msg, src}} → what to keep in the side file of the run. Accepted when:
        path shape (ASCII integers — with rebuilt keys) · the fingerprint (src) equals the non-empty reason at that place · size · depth · every ID is run.reason.* (no default)
        · resolves with no empty slots · matches the ID table of the reason code (reason_ids) · resolves to non-empty English text. A wrong one is dropped only at that place — that place keeps the source text in all languages.
        Never changes the run result (this function only reads the result, and exceptions are contained per item)."""
        out, size, over = {}, 0, False
        if not isinstance(raw, dict) or not isinstance(items, list):
            return out

        def depth(d) -> int:                                            # JSON nesting depth (non-recursive)
            best, stack = 0, [(d, 1)]
            while stack:
                v, k = stack.pop()
                best = max(best, k)
                if k > 64:
                    return k
                if isinstance(v, dict):
                    stack.extend((x, k + 1) for x in v.values())
                elif isinstance(v, list):
                    stack.extend((x, k + 1) for x in v)
            return best

        def ids_ok(m) -> bool:                                          # all reason IDs, nested sentences included · no original sentence (default)
            stack = [m]
            while stack:
                x = stack.pop()
                if not isinstance(x.id, str) or not x.id.startswith("run.reason.") or x.default is not None:
                    return False
                stack.extend(v for v in x.params.values() if isinstance(v, i18n.Msg))
            return True

        for path, ent in raw.items():
            try:
                mt = cls.REASON_PATH.fullmatch(path) if isinstance(path, str) else None
                if not mt or not isinstance(ent, dict) or not isinstance(ent.get("msg"), dict) or not isinstance(ent.get("src"), str):
                    continue
                i, j = int(mt.group(1)), (int(mt.group(2)) if mt.group(2) is not None else None)
                it = items[i] if i < len(items) and isinstance(items[i], dict) else None
                crs = it.get("condition_results") if it is not None and j is not None else None
                holder = it if j is None else (crs[j] if isinstance(crs, list) and j < len(crs) and isinstance(crs[j], dict) else None)
                text = holder.get("reason") if holder is not None else None
                if not isinstance(text, str) or not text.strip() or ent["src"] != i18n.text_digest(text):
                    continue
                blob = json.dumps(ent["msg"], ensure_ascii=False)
                if len(blob) > cls.REASON_ITEM_MAX or depth(ent["msg"]) > 24:
                    continue
                m = i18n.stored(ent["msg"])
                if m is None or not ids_ok(m) or not i18n.filled(m) or not reason_ids.fits(holder.get("reason_code"), m) or not m.text("en").strip():
                    continue
                if i18n.text_digest(m.text(i18n.DEFAULT)) != ent["src"]:   # the received ID resolved in the server's language must equal the text at that place — blocks IDs of other reasons (a generic sentence lacking the identification caution, etc.)
                    continue
                key = f"items.{i}.reason" if j is None else f"items.{i}.condition_results.{j}.reason"
                d = m.as_dict()
                kept = {"msg": d, "src": ent["src"], **({} if i18n.DEFAULT == i18n.KO else {"lang": i18n.DEFAULT})}   # the language the worker wrote it in (none: Korean — i18n.keep)
                line = json.dumps(kept, ensure_ascii=False).encode("utf-8")   # drop unrecordable characters (unpaired surrogates) here — so writing the side file does not break the run
                size += len(line) + len(key) + 8
                if size > cls.REASON_SIDE_MAX:
                    over = True
                    break
                out[key] = kept
            except Exception:                                           # noqa: BLE001 — one wrong item is dropped only at its place
                continue
        if over:                                                        # if over the cap, keep none (so one response does not mix two languages) — the decision stands even if the notice fails
            try:
                print(f"[tasks] the verdict reasons' message ids exceed the cap ({cls.REASON_SIDE_MAX} bytes) — this run's reasons are kept as source text only", file=sys.stderr)
            except Exception:                                           # noqa: BLE001
                pass
            return {}
        return out

    @staticmethod
    def _not_reflected(parts) -> str:
        """Put the request parts the interpretation could not fit into the spec at the very start of the answer sentence. If they appear only in the warnings (interpretation) and quality notes (plan), someone who reads only the answer takes it that the whole request was done
        (for example, 'how many people are walking?' would get a warning while the answer says 'counted 11 people')."""
        parts = [str(x).strip()[:200] for x in (parts if isinstance(parts, list) else []) if isinstance(x, str) and x.strip()][:8]
        return (i18n.source_text(i18n.Msg("service.TaskService.not_reflected_head")) + " · ".join(f"'{x}'" for x in parts)
                + i18n.source_text(i18n.Msg("service.TaskService.not_reflected_tail"))) if parts else ""

    @staticmethod
    def _note_hints(note, task: dict | None, task_sha256) -> list | None:
        """Rebuild the text-condition hints of the note from the task and keep only the ones that match — a different length · a tampered note · another task · hints that differ from the current rules are dropped (those parts are 'not captured', as before).
        The server writes the note, but it is a file and can be edited."""
        if not isinstance(note, dict) or not isinstance(task, dict) or not isinstance(task_sha256, str):
            return None
        parts, hints = note.get("unexpressed"), note.get("unexpressed_hints")
        if not (isinstance(parts, list) and isinstance(hints, list) and len(parts) == len(hints)):
            return None
        um = note.get("unexpressed_msgs") if isinstance(note.get("unexpressed_msgs"), dict) else {}
        again = interpret.unexpressed_hints(task, parts, [um.get(str(i)) for i in range(len(parts))])
        return [h if isinstance(h, dict) and a is not None and h == {**a, "task_sha256": task_sha256} else None for h, a in zip(hints, again)]

    @staticmethod
    def _note_summary(note: dict, task: dict | None, data: dict, plan: dict | None, extra: dict | None):
        """The one-line run result — passes on the task note (parts not captured · the sentences the server composed for them · rechecked text-condition hints)"""
        note = note if isinstance(note, dict) else {}
        hints = TaskService._note_hints(note, task, plan.get("task_sha256") if isinstance(plan, dict) else None)
        return TaskService._result_summary(note.get("unexpressed"), task, data, plan, extra, msgs=note.get("unexpressed_msgs"), hints=hints)

    @staticmethod
    def _result_summary(left, task: dict | None, data: dict, plan: dict | None = None, extra: dict | None = None, msgs: dict | None = None,
                        hints: list | None = None):
        """Sentence (Msg) of the one-line run result (run.result.summary) — the record gets the source text and the IDs and values go to the side file of the run folder. Request parts the interpretation could not fit into the spec are stated at the very start.
        hints (unexpressed_hints of the interpretation): for parts whose text condition is in the plan as is, instead of 'could not reflect' say 'check that it matches the request' along with the condition set in the plan —
        this separates the record that a condition exists from checking that it fits the request (do not assert that it is satisfied)."""
        body_m = TaskService._summary_msg(task, data, plan, extra)
        hs = list(hints) if isinstance(hints, list) else []
        rows = [(str(x).strip()[:200], hs[i] if i < len(hs) else None, i) for i, x in enumerate(left if isinstance(left, list) else []) if isinstance(x, str) and x.strip()][:8]
        held = [(x, h) for x, h, _ in rows if planner.text_condition_in_plan(plan, h)]
        if held:
            body_m = i18n.Msg("run.summary.condition_check", items=i18n.joined(planner.condition_items(held), " · "), summary=body_m)
        rest = [(x, i) for x, h, i in rows if not planner.text_condition_in_plan(plan, h)]
        if not rest:
            return body_m
        um = {int(k): m for k, m in ((k, i18n.stored(v)) for k, v in (msgs.items() if isinstance(msgs, dict) else ()) if str(k).isdigit()) if m is not None}
        parts_m = " · ".join(f"'{x}'" for x, _ in rest)                 # parts the server composed (sentences of the note) in that language for other languages — Korean keeps the original text as is
        ko_m = parts_m if i18n.DEFAULT == i18n.KO else " · ".join(f"'{i18n.ko_text(um[i])}'" if i in um else f"'{x}'" for x, i in rest)   # a composed part's Korean on any server
        return i18n.Msg("run.summary.not_reflected", parts=i18n.forms(ko_m, i18n.joined([i18n.joined(["'", um[i], "'"], "") if i in um else f"'{x}'" for x, i in rest], " · "))
                        if um else parts_m, summary=body_m)

    @staticmethod
    def _summary(task: dict | None, data: dict, plan: dict | None = None, extra: dict | None = None) -> str:
        return i18n.source_text(TaskService._summary_msg(task, data, plan, extra))

    @staticmethod
    def _summary_msg(task: dict | None, data: dict, plan: dict | None = None, extra: dict | None = None):
        if task and any(n["block"] in ("source.video", "source.session") for n in (plan or {}).get("nodes", [])):
            return TaskService._video_summary_msg(task, data, plan, extra)
        cnt = next((i for i in data["items"] if i["kind"] == "count"), None)
        det = next((n for n in (plan or {}).get("nodes", []) if n["node_id"] == "det"), None)
        one_m = i18n.Msg("run.summary.one_photo")
        if any(n["block"] == "source.session_frame" for n in (plan or {}).get("nodes", [])):   # the live 'current scene' — also say when the scene was captured
            at = next(((i.get("frame_ref") or {}).get("captured_at") for i in data["items"] if (i.get("frame_ref") or {}).get("captured_at")), None)
            one_m = i18n.Msg("run.summary.one_live_frame_at", at=str(_local_clock(at))) if at else i18n.Msg("run.summary.one_live_frame")
        out_concept = next((r["concept"] for r in (task or {}).get("roles", []) if r["role_id"] == (task or {}).get("output", {}).get("role_id")), "")
        if task and (planner.is_text_concept(out_concept) or planner.is_plate_concept(out_concept)):
            return TaskService._reading_summary_msg(task, data, one_m, planner.is_plate_concept(out_concept))
        smin = (det or {}).get("params", {}).get("score_min", planner.SCORE_MIN)
        opened = bool(det and det["block"] == "detect.open")
        by_ex = bool(det and det["block"] == "detect.example")           # found by resemblance to the reference image — the score is similarity
        score_m = (i18n.Msg("run.summary.basis.similarity_min", value=str(det["params"]["sim_min"])) if by_ex
                   else i18n.Msg("run.summary.basis.score_min", value=str(smin)))
        out_role = (task or {}).get("output", {}).get("role_id")
        preds = [i for i in data["items"] if i["kind"] == "predicate" and i["object_ref"]["object_id"].startswith(f"{out_role}_")]
        if preds:                                                   # find · count with condition verdicts
            role = next((r for r in task["roles"] if r["role_id"] == out_role), {"concept": out_role})
            unit = _unit(role["concept"])
            n = {v: sum(1 for p in preds if p["value"] == v) for v in ("true", "false", "unknown")}
            why = {}
            for p in preds:
                if p["value"] == "unknown":
                    why[p.get("reason_code") or "unknown"] = why.get(p.get("reason_code") or "unknown", 0) + 1
            why_m = i18n.joined([i18n.Msg("run.summary.reason_count", reason=_reason_msg(k, PHOTO_REASONS), count=str(v)) for k, v in why.items()], ", ")
            concept_of = {r["role_id"]: r["concept"] for r in task["roles"]}
            plate_of = lambda c: planner.is_plate_concept(concept_of.get(c["role_id"], ""))      # noqa: E731 — is the role of that condition a license plate
            cond_m = i18n.joined([_cond_msg(c, plate_of(c) if c.get("kind") == "text" else False, concept=concept_of.get(c.get("role_id"), "")) for c in task["conditions"]], "; ")   # whether it is a plate is checked only for text conditions (as in the original code)
            kinds = {"example" if planner.is_example(c) else "identity" if planner.is_identity(c) else c["kind"] for c in task["conditions"]}
            text_cs = [c for c in task["conditions"] if c["kind"] == "text"]
            an = next((n for n in (plan or {}).get("nodes", []) if n["block"] in ("attribute.clip", "attribute.color")), None)
            ap = (an or {}).get("params") or {}
            free_ids, waiting = TaskService._free_state(data, plan, preds)        # conditions with words outside the vocabulary (free phrases), and the targets awaiting their confirmation
            anote = (None if an is None else
                     i18n.Msg("run.summary.note.color_rule") if (an or {}).get("block") == "attribute.color" else
                     i18n.Msg("run.summary.note.default_threshold", domain=str(ap["domain"])) if ap.get("domain") not in (None, "urban_street") else
                     i18n.Msg("run.summary.note.measured_threshold"))
            if free_ids:
                anote = i18n.sentences(anote, i18n.Msg("run.summary.note.free_not_judged"))
            note = i18n.sentences(i18n.Msg("run.summary.note.plate_recall") if any(plate_of(c) for c in text_cs) else None,
                                  i18n.Msg("run.summary.note.text_accuracy") if any(not plate_of(c) for c in text_cs) else None, anote,
                                  i18n.Msg("run.summary.note.example_basis") if by_ex else None,
                                  i18n.Msg("run.summary.note.identity") if "identity" in kinds else None)
            tail_m = _tail_msg(one_m, note)
            if waiting:                                               # candidates are awaiting confirmation — do not state 0 or the count so far as if it were the answer
                free_m = " · ".join(f"'{c['attribute']} = {c['value']}'" for c in task["conditions"] if c["condition_id"] in free_ids)
                other = n["unknown"] - waiting
                return i18n.Msg("run.summary.photo.free_waiting", cond=cond_m, free=free_m, waiting=_count_msg(waiting, unit, JOSA_I_GA),
                                not_yet=i18n.Msg("run.summary.free.not_counted") if cnt is not None else i18n.Msg("run.summary.free.not_decided"),
                                yes=_count_msg(n["true"], unit), no=_count_msg(n["false"], unit),
                                other=i18n.Msg("run.summary.free.other_unknown", count=_count_msg(other, unit)) if other else "", tail=tail_m)
            head_m = (i18n.Msg("run.summary.head_counted", cond=cond_m, concept=_concept_msg(role["concept"]), count=_count_msg(cnt["value"], unit, JOSA_EURO_RO))
                      if cnt is not None else
                      i18n.Msg("run.summary.head_found", cond=cond_m, concept=_concept_msg(role["concept"]), count=_count_msg(n["true"], unit, JOSA_EUL_REUL)))
            return i18n.Msg("run.summary.photo.result", head=head_m, no=_count_msg(n["false"], unit), unknown=_count_msg(n["unknown"], unit),
                            why=i18n.Msg("run.summary.why", reasons=why_m) if why else "",
                            unk=i18n.Msg("run.summary.unknown_not_counted") if cnt is not None and n["unknown"] else "", tail=tail_m)
        if cnt is None:
            role = next((r for r in (task or {}).get("roles", []) if r["role_id"] == out_role), None)
            if role is None:
                return i18n.Msg("run.summary.done")
            if by_ex:                                                   # no target was found at all, so there was nothing to check the conditions on
                return i18n.Msg("run.summary.photo.none_like_reference", concept=_concept_msg(role["concept"], JOSA_EUL_REUL), basis=score_m, one=one_m)
            return i18n.Msg("run.summary.photo.none_to_check", concept=_concept_msg(role["concept"], JOSA_EUL_REUL),
                            basis=i18n.Msg("run.summary.basis.score_min", value=str(smin)), one=one_m,
                            open=i18n.Msg("run.summary.opened_by_english_name") if opened else "")
        role = next((r for r in (task or {}).get("roles", []) if r["role_id"] == cnt["role_id"]), {"concept": cnt["role_id"]})
        unit = _unit(role["concept"])
        basis_m = i18n.joined([i18n.Msg("run.summary.basis.score_min", value=str(smin)), one_m,
                               i18n.Msg("run.summary.basis.open_vocabulary") if opened else None], ", ")
        if cnt["value"] == 0:
            return i18n.Msg("run.summary.photo.none_counted", concept=_concept_msg(role["concept"], JOSA_EUL_REUL), zero=_count_msg(0, unit), basis=basis_m)
        return i18n.Msg("run.summary.photo.counted", concept=_concept_msg(role["concept"]), count=_count_msg(cnt["value"], unit, JOSA_EURO_RO), basis=basis_m)

    @staticmethod
    def _free_state(data: dict, plan: dict | None, preds: list) -> tuple:
        """(free-phrase condition IDs, number of targets awaiting their confirmation). Awaiting target = a target whose verdict is unknown and that has a 'needs confirmation' attribute —
        targets another condition already settled as 'no' give the same result without confirmation, so they are not counted (same rule as the count.complete verdict of the runner)."""
        free_ids = {c["condition_id"] for nd in (plan or {}).get("nodes", []) if nd["block"] == "attribute.phrase" for c in nd["params"]["conditions"]}
        need = {i["object_ref"]["object_id"] for i in data["items"] if i["kind"] == "attribute" and i.get("reason_code") == "needs_confirmation"}
        return free_ids, sum(1 for p in preds if p["value"] == "unknown" and p["object_ref"]["object_id"] in need)

    @staticmethod
    def _reading_summary(task: dict, data: dict, one, plate: bool) -> str:
        return i18n.source_text(TaskService._reading_summary_msg(task, data, one, plate))

    @staticmethod
    def _reading_summary_msg(task: dict, data: dict, one_m, plate: bool):
        """Result of reading text: number of lines found · text read · why it could not be read. Up to eight read texts are written as is."""
        rid = task["output"]["role_id"]
        role_of = {i["object_ref"]["object_id"]: i.get("role_id") for i in data["items"] if i["kind"] == "detection"}   # do not tell apart by name prefix (sign · sign_text)
        mine = lambda i: role_of.get(i["object_ref"]["object_id"]) == rid          # noqa: E731
        texts = [i for i in data["items"] if i["kind"] == "text" and mine(i)]
        preds = [i for i in data["items"] if i["kind"] == "predicate" and mine(i)]
        unit = UNIT_PLATE if plate else UNIT_TEXT_LINE
        obj = OBJ_PLATE if plate else OBJ_TEXT_LINE
        note_m = i18n.Msg("run.summary.note.plate_reading") if plate else i18n.Msg("run.summary.note.text_accuracy")
        # a plan that first picks the object carrying the text (parent) by attribute conditions: state the result of that pick — do not silently drop targets left out as unknown
        prole = next((r.get("parent_role_id") for r in task["roles"] if r["role_id"] == rid), None)
        pconds = [c for c in task["conditions"] if c["kind"] == "attribute" and c["role_id"] == prole] if prole else []
        ppreds = [i for i in data["items"] if i["kind"] == "predicate" and role_of.get(i["object_ref"]["object_id"]) == prole] if pconds else []
        if pconds:
            parent_m = _concept_msg(next(r["concept"] for r in task["roles"] if r["role_id"] == prole))   # resolve the parent name first, as in the original code (so odd inputs raise the same exception)
            pn = {v: sum(1 for p in ppreds if p["value"] == v) for v in ("true", "false", "unknown")}
            pc_m = i18n.joined([_attr_cond_msg(c, next(r["concept"] for r in task["roles"] if r["role_id"] == prole), c.get("operator") == "not_equals") for c in pconds], ", ")
            note_m = i18n.Msg("run.summary.reading.parent_note.plate" if plate else "run.summary.reading.parent_note.text", parent=parent_m, conds=pc_m,
                              yes=str(pn["true"]), no=str(pn["false"]), unknown=str(pn["unknown"]),
                              skipped=i18n.Msg("run.summary.reading.parent_skipped", unknown=str(pn["unknown"])) if pn["unknown"] else "", note=note_m)
        if not texts and pconds and not any(p["value"] == "true" for p in ppreds):     # it is not that no text was found — there was no target to look at
            return i18n.Msg("run.summary.reading.no_parent.plate" if plate else "run.summary.reading.no_parent.text", parent=parent_m, one=one_m, note=note_m)
        if not texts:
            return i18n.Msg("run.summary.reading.none.plate" if plate else "run.summary.reading.none.text", one=one_m, note=note_m)
        by = {t["object_ref"]["object_id"]: t for t in texts}

        def shown_msg(ts):
            more = len(ts) - 8
            return i18n.joined([", ".join(repr(t["text"]) for t in ts[:8]),
                                i18n.Msg("run.summary.reading.more", count=_count_msg(more, unit)) if more > 0 else None], "")
        if preds:
            hit = [by[p["object_ref"]["object_id"]] for p in preds if p["value"] == "true" and p["object_ref"]["object_id"] in by]
            n = {v: sum(1 for p in preds if p["value"] == v) for v in ("true", "false", "unknown")}
            cond_m = i18n.joined([_text_cond_msg(c, False) for c in task["conditions"] if c["kind"] == "text"], "; ")
            return i18n.Msg("run.summary.reading.matched.plate" if plate else "run.summary.reading.matched.text", cond=cond_m,
                            yes=i18n.forms(f"{n['true']}{unit}{obj}", str(n["true"])), hit=i18n.Msg("run.summary.reading.hit", texts=shown_msg(hit)) if hit else "",
                            no=_count_msg(n["false"], unit), unknown=_count_msg(n["unknown"], unit), tail=_tail_msg(one_m, note_m))
        read = [t for t in texts if t["status"] == "read"]
        why = {}
        for t in texts:
            if t["status"] != "read":
                k_m = _text_reason_msg(t.get("reason_code"))
                key = i18n.ko_text(k_m) if isinstance(k_m, i18n.Msg) else k_m         # count reasons with the same Korean name together, as in the original code (on any server)
                if key not in why:
                    why[key] = [k_m, 0]
                why[key][1] += 1
        bad_m = (i18n.Msg("run.summary.reading.unread", count=_count_msg(len(texts) - len(read), unit),
                          reasons=i18n.joined([_reason_count_msg(*kv) for kv in why.values()], ", ")) if why else "")
        head_m = i18n.Msg("run.summary.reading.found_read.plate" if plate else "run.summary.reading.found_read.text",
                          found=i18n.forms(f"{len(texts)}{unit}{obj}", str(len(texts))), read=i18n.forms(f"{len(read)}{unit}{obj}", str(len(read))),
                          shown=i18n.Msg("run.summary.reading.read_list", texts=shown_msg(read)) if read else ".")
        return i18n.Msg("run.summary.reading.result", head=head_m, bad=bad_m, tail=_tail_msg(one_m, note_m))

    @staticmethod
    def _video_summary(task: dict, data: dict, plan: dict | None, extra: dict | None) -> str:
        return i18n.source_text(TaskService._video_summary_msg(task, data, plan, extra))

    @staticmethod
    def _video_summary_msg(task: dict, data: dict, plan: dict | None, extra: dict | None):
        """One-line video result: number of distinct targets · appearance count, condition verdicts (majority vote), a few appearance spans per target, limits of the evidence"""
        cnt = next((i for i in data["items"] if i["kind"] == "count"), None)
        out_role = task["output"]["role_id"]
        role = next((r for r in task["roles"] if r["role_id"] == out_role), {"concept": out_role})
        concept, unit = role["concept"], _unit(role["concept"])
        nodes = {n["block"]: n for n in (plan or {}).get("nodes", [])}
        trk, src = nodes.get("track.video"), nodes.get("source.video")
        tp = (trk or {}).get("params") or {}
        proc = ((extra or {}).get("timeline") or {}).get("processed") or {}
        want_fps, got_fps = (float(src["params"]["sample_fps"]) if src else None), proc.get("effective_fps")
        fps_part = (i18n.Msg("run.summary.video.fps_widened", got=f"{got_fps:g}", want=f"{want_fps:g}") if got_fps and want_fps and got_fps < want_fps * 0.9
                    else i18n.Msg("run.summary.video.fps", fps=f"{(got_fps or want_fps):g}") if (got_fps or want_fps) else None)
        ssn = nodes.get("source.session")
        basis_m = i18n.joined([i18n.Msg("run.summary.video.live_for", seconds=f"{float(ssn['params']['duration_s']):g}") if ssn else None, fps_part,
                               ((i18n.Msg("run.summary.basis.similarity_min", value=str(tp.get("score_min"))) if tp.get("detector") == "example"
                                 else i18n.Msg("run.summary.basis.score_min", value=str(tp.get("score_min")))) if trk else None),
                               i18n.Msg("run.summary.basis.open_vocabulary") if tp.get("detector") == "open" else None,
                               i18n.Msg("run.summary.basis.link_by_appearance") if tp.get("link") == "appearance" else None], ", ")
        tl = (extra or {}).get("timeline") or {}
        tracks = tl.get("tracks") or []
        stop_part = None
        if proc.get("stopped"):
            stop_part = (i18n.Msg("run.summary.video.stopped_session", why=_stop_session_msg(proc["stopped"]), pts=f"{proc.get('last_pts_s') or 0:.1f}")   # original order: reason → time
                         if str(proc.get("stopped")).startswith("session_")
                         else i18n.Msg("run.summary.video.stopped_limit", limit=_stop_limit_msg(proc.get("stopped")), pts=f"{proc.get('last_pts_s') or 0:.1f}"))
        notes_m = i18n.joined([stop_part,
                               i18n.Msg("run.summary.video.scene_cuts", count=str(len(tl["scene_cuts"]))) if tl.get("scene_cuts") else None,
                               i18n.Msg("run.summary.video.monochrome") if tl.get("monochrome") and tp.get("link") == "appearance" else None], "")
        preds = [i for i in data["items"] if i["kind"] == "predicate"]
        n_obj = len([i for i in data["items"] if i["kind"] == "detection" and i["role_id"] == out_role])   # child (plate) detections are not counted
        if cnt is not None:
            shown = [t for t in tracks if t.get("counted")]
        else:
            shown = [t for t in tracks if t.get("match") in (None, "true")]
        spans_m = i18n.joined([i18n.joined([i18n.joined([f"{t['track_ref']['track_id']} ",
                                                         i18n.joined([_span_msg(sg) for sg in t["segments"][:3]], ", "),
                                                         _more_msg(len(t["segments"]) - 3) if len(t["segments"]) > 3 else None], "") for t in shown[:4]], "; "),
                               _more_targets_msg(len(shown) - 4) if len(shown) > 4 else None], "")
        n_true = sum(1 for p in preds if p["value"] == "true")
        if preds:
            nv = {v: sum(1 for p in preds if p["value"] == v) for v in ("false", "unknown")}
            why = {}
            for p in preds:
                if p["value"] == "unknown":
                    why[p.get("reason_code") or "unknown"] = why.get(p.get("reason_code") or "unknown", 0) + 1
            why_m = i18n.joined([i18n.Msg("run.summary.reason_count", reason=_reason_msg(k, VIDEO_REASONS), count=str(v)) for k, v in why.items()], ", ")
            concept_of = {r.get("role_id"): r.get("concept") for r in task["roles"]}
            cond_m = i18n.joined([_cond_msg(c, True, video=True, concept=concept_of.get(c.get("role_id"), "")) for c in task["conditions"]], "; ")
            free_ids, waiting = TaskService._free_state(data, plan, preds)
            if waiting:                                               # targets are awaiting confirmation of words outside the vocabulary (free phrases) — do not state the count as if it were the answer
                free_m = " · ".join(f"'{c['attribute']} = {c['value']}'" for c in task["conditions"] if c["condition_id"] in free_ids)
                other = nv["unknown"] - waiting
                return i18n.Msg("run.summary.video.free_waiting", cond=cond_m, free=free_m, concept=_concept_msg(concept), found=_count_msg(n_obj, unit),
                                waiting=_count_msg(waiting, unit, JOSA_I_GA),
                                not_yet=i18n.Msg("run.summary.free.not_counted") if cnt is not None else i18n.Msg("run.summary.free.not_decided"),
                                yes=_count_msg(n_true, unit), no=_count_msg(nv["false"], unit),
                                other=i18n.Msg("run.summary.free.other_unknown", count=_count_msg(other, unit)) if other else "", basis=basis_m, notes=notes_m)
            selx = tl.get("selection")
            if selx is not None and not selx.get("matched"):          # the selected target was not found again in that scene — no target to follow could be set
                return i18n.Msg("run.summary.video.selection_lost", concept=_concept_msg(concept), found=_count_msg(n_obj, unit), basis=basis_m)
            if selx and selx.get("matched") and len(task["conditions"]) == 1:
                t = next((t for t in tracks if t.get("selected")), None)
                if t:
                    evs = [e for e in tl.get("events") or [] if e["track_ref"]["track_id"] == t["track_ref"]["track_id"]]
                    ev_m = i18n.joined([i18n.joined([(i18n.Msg("run.summary.video.event.from_start") if e.get("at_range_start")
                                                      else i18n.Msg("run.summary.video.event", at=f"{e['pts_s']:.1f}", what=_event_msg(e["type"]))) for e in evs[:8]], ", "),
                                        _more_msg(len(evs) - 8) if len(evs) > 8 else None], "")
                    still = any(e["type"] == "disappeared" and e["segment"] == len(t["segments"]) for e in evs)
                    still_m = "" if still else i18n.Msg("run.summary.video.still_visible")
                    if not evs:                                       # events of this target are not in the stored (capped) list — the source stays as in the original code; other languages say 'none' and do not say 'visible to the end'
                        ev_m, still_m = i18n.forms(ev_m, i18n.Msg("run.summary.video.events_not_stored")), i18n.forms(still_m, "")
                    elif not still and _events_capped(tl):            # the list was cut — later events of this target may be missing: other languages say so instead of an unfounded 'visible to the end'
                        still_m = i18n.forms(still_m, i18n.Msg("run.summary.video.events_capped"))
                    return i18n.Msg("run.summary.video.selected_followed", track=str(t["track_ref"]["track_id"]),
                                    label=i18n.forms(str(t["label"]), _display_en(str(t["label"]))), times=str(len(t["segments"])),
                                    visible=f"{t['visible_s']:.1f}", events=ev_m, still=still_m, basis=basis_m, notes=notes_m)
            ids = (tl.get("identity") or {}).get("segments")            # person identification: spans that join, by time, the fragments judged to be the same person
            if ids is not None and cnt is not None:
                id_spans_m = i18n.joined([i18n.joined([_span_msg(m) for m in ids[:8]], ", "), _more_msg(len(ids) - 8) if len(ids) > 8 else None], "")
                if not ids:
                    head_m = i18n.Msg("run.summary.video.identity.none")
                elif cnt["scope"] == "appearances":
                    head_m = i18n.Msg("run.summary.video.identity.appearances", times=str(cnt["value"]), pieces=str(n_true), visible=f"{tl['identity']['visible_s']:.1f}")
                else:
                    head_m = i18n.Msg("run.summary.video.identity.one_person", pieces=str(n_true))
                spans_m = id_spans_m
            elif cnt is not None and cnt["scope"] == "appearances":
                head_m = (i18n.Msg("run.summary.video.head_appearances", cond=cond_m, concept=_concept_msg(concept), count=_count_msg(n_true, unit, JOSA_I_GA),
                                   times=str(cnt["value"])) if cnt["value"]
                          else i18n.Msg("run.summary.video.head_no_appearance", cond=cond_m, concept=_concept_msg(concept, JOSA_I_GA)))
            elif cnt is not None:
                head_m = i18n.Msg("run.summary.video.head_distinct_counted", cond=cond_m, concept=_concept_msg(concept), count=_count_msg(cnt["value"], unit, JOSA_EURO_RO))
            else:
                head_m = i18n.Msg("run.summary.head_found", cond=cond_m, concept=_concept_msg(concept), count=_count_msg(n_true, unit, JOSA_EUL_REUL))
            tail_m = (i18n.Msg("run.summary.video.tail_fragments", found=str(n_obj), no=str(nv["false"]), unknown=str(nv["unknown"]),
                               why=i18n.Msg("run.summary.why", reasons=why_m) if why else "") if ids is not None
                      else i18n.Msg("run.summary.video.tail_found", concept=_concept_msg(concept), found=_count_msg(n_obj, unit), no=str(nv["false"]),
                                    unknown=str(nv["unknown"]), why=i18n.Msg("run.summary.why", reasons=why_m) if why else ""))
            how_m = (i18n.Msg("run.summary.video.how.plates") if all(c["kind"] == "text" for c in task["conditions"])
                     else i18n.Msg("run.summary.video.how.mixed") if any(c["kind"] == "text" for c in task["conditions"])
                     else i18n.Msg("run.summary.video.how.example") if all(planner.is_example(c) for c in task["conditions"])
                     else i18n.Msg("run.summary.video.how.identity") if all(planner.is_identity(c) for c in task["conditions"])
                     else i18n.Msg("run.summary.video.how.attributes"))
            return i18n.Msg("run.summary.video.result", head=head_m, tail=tail_m,
                            unk=i18n.Msg("run.summary.unknown_not_counted") if cnt is not None and nv["unknown"] else "", how=how_m, basis=basis_m,
                            spans=i18n.Msg("run.summary.video.spans", spans=spans_m) if spans_m and n_true else "", notes=notes_m,
                            end=i18n.Msg("run.summary.end.identity") if any(planner.is_identity(c) for c in task["conditions"]) else i18n.Msg("run.summary.end.no_accuracy"))
        if cnt is None or cnt["value"] == 0:
            if tp.get("detector") == "example":
                return i18n.Msg("run.summary.video.none_like_reference", concept=_concept_msg(concept, JOSA_EUL_REUL), basis=basis_m)
            return i18n.Msg("run.summary.video.none", concept=_concept_msg(concept, JOSA_EUL_REUL), basis=basis_m)
        peak = ((extra or {}).get("peak") or {})
        if cnt["scope"] == "appearances":
            head_m = i18n.Msg("run.summary.video.head_distinct_appearances", concept=_concept_msg(concept), count=_count_msg(n_obj, unit, JOSA_I_GA), times=str(cnt["value"]))
        else:
            head_m = i18n.Msg("run.summary.video.head_distinct_found", concept=_concept_msg(concept), count=_count_msg(cnt["value"], unit, JOSA_EUL_REUL))
        peak_m = (i18n.Msg("run.summary.video.peak", count=_count_msg(peak["n"], unit), at=f"{peak['pts_s']:.1f}") if peak.get("n") and peak["n"] < n_obj else "")
        return i18n.Msg("run.summary.video.plain_result", head=head_m, basis=basis_m, peak=peak_m, notes=notes_m,
                        spans=i18n.Msg("run.summary.video.spans", spans=spans_m) if spans_m else "")
