"""Consent wording shown when turning on risky features (the same text as appendix A of the terms document — a test compares the two: the terms document the server points to (terms_document) must contain
all wording of the current version, and consents not yet fully carried into the public copy (docs/public/TERMS.md) are listed in PENDING_PUBLIC).

The wording itself (the approved Korean reference text) is data: tasks/lang/ko/identity_terms.json, moved there byte for byte. This module keeps the
structure — which consents exist, their appendix numbers, which liability notice and typed confirmation each one uses — and the terms version.
It reads that file next to itself with json + pathlib, not through tasks.langdata: the public export (public_export._exported_terms) and the app's
tests execute this file from its text, outside the package. A missing or broken file raises (it is never replaced by empty wording).

The app receives this wording via GET /api/v1/identity/terms, shows it as-is, and sends consent only after the user confirms.
When the version changes, the server treats the feature as off until consent is given again.
This text has not been through legal review. There is no guarantee that the liability notice removes all legal liability.
"""
from __future__ import annotations

import json
from pathlib import Path

TERMS_VERSION = "v0.4"                                   # when the version changes, all received consents are collected again (meanwhile the feature is on hold, identity.py)
TERMS_DOC = "TERMS.md"                                   # the terms document of the public repository (top level)
TERMS_DOCS = (TERMS_DOC, "docs/public/TERMS.md")         # the source of that document in the development repository, which exports it to the top level


def _read_wording():
    """The approved wording of this version. A missing or broken file raises its own error (the export gate reports its type); the file is noted on it."""
    path = Path(__file__).resolve().parent / "lang" / "ko" / "identity_terms.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        if hasattr(e, "add_note"):                                    # Python 3.11+: shown with the traceback
            e.add_note(f"terms wording file: {path}")
        raise


_WORDING = _read_wording()


def _is_file(p: Path) -> bool:
    """Whether the file exists — if it cannot be checked (permissions etc.), treated as absent (so the terms GET does not become a 500)"""
    try:
        return p.is_file()
    except OSError:
        return False


def terms_document() -> str:
    """Path (relative to the repository) of the terms document actually present in this installation — prefers a document containing all consent wording of the current version. In the public repository TERMS.md;
    in the development repository its source, docs/public/TERMS.md. If no such document exists, the first one present (in the public copy, the document comparison test prevents this)."""
    root = Path(__file__).resolve().parents[3]
    have = [d for d in TERMS_DOCS if _is_file(root / d)]
    want = [line for kind in CONSENTS for line in lines(kind)]
    for d in have:
        try:
            text = (root / d).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if all(line in text for line in want):
            return d
    return (have or list(TERMS_DOCS))[0]
TYPED_CONFIRM = _WORDING["typed_confirm"]   # text the user must type to turn on internet collection · 'live identification with collected references', and to send pictures of person-identification runs outside unblurred (Korean screen)
# text to type per screen language — the app accepts exactly the text shown, and the server accepts either (only leading/trailing spaces are ignored · case-sensitive)
TYPED_CONFIRMS = {"ko": TYPED_CONFIRM, "en": "I agree"}


def typed_for(lang=None) -> str:
    """The text to type, shown in this request's language — for languages without one, English, then Korean"""
    from . import i18n
    return next(TYPED_CONFIRMS[lg] for lg in i18n.chain(lang) if lg in TYPED_CONFIRMS)

# liability notice included in the consent screen of every risky feature (summary of terms Articles 5 · 6 · 11)
RESPONSIBILITY = _WORDING["responsibility"]

# liability notice for turning face blurring off — the same meaning as above, worded for 'turning blurring off' (the last line is the same: the data file holds the first two lines)
UNBLUR_RESPONSIBILITY = [
    *_WORDING["unblur_responsibility"],
    RESPONSIBILITY[2],
]


def _consent(key: str, appendix: str, responsibility: list, typed) -> dict:
    """One consent screen: the structure is given here, the wording (title · intro · points · checkbox) comes from the data file. The checkbox text is the source text
    of the f-string it was, so its {TERMS_VERSION} is filled with this terms version"""
    w = _WORDING["consents"][key]
    return {"consent_key": key, "appendix": appendix, "title": w["title"], "intro": w["intro"], "points": w["points"],
            "responsibility": responsibility, "checkbox": w["checkbox"].replace("{TERMS_VERSION}", TERMS_VERSION), "typed": typed}


CONSENTS = {
    "identity": _consent("identity", "A-1", RESPONSIBILITY, None),
    "collect": _consent("collect", "A-2", RESPONSIBILITY, TYPED_CONFIRM),
    "realtime": _consent("realtime", "A-3", RESPONSIBILITY, None),
    "collected_realtime": _consent("collected_realtime", "A-4", RESPONSIBILITY, TYPED_CONFIRM),
    # free-phrase conditions about people (accepted but off by default, terms consent when turning on). A switch independent of face identification.
    # The body article is Article 7-2 (v0.4 — v0.3 did not have it, so only Articles 5 · 6 · 11 were cited).
    "person_phrases": _consent("person_phrases", "A-5", RESPONSIBILITY, None),
    # turning face blurring off (blurred by default, can be turned off per category with consent — face_blur.py). Non-target people on the app screen · runs other than person identification,
    # other pictures sent outside. The body article is Article 7-3 (v0.4).
    "face_unblur": _consent("face_unblur", "A-6", UNBLUR_RESPONSIBILITY, None),
    # turning off blurring for outbound pictures of person-identification runs (connected external LLM tools) — the confirmation phrase must be typed too
    "face_unblur_identity_out": _consent("face_unblur_identity_out", "A-7", UNBLUR_RESPONSIBILITY, TYPED_CONFIRM),
}
# consents whose current-version text is not yet fully in the public terms document (docs/public/TERMS.md) — a test checks both ways (fails if fully carried but listed here, or not fully carried but missing here).
# Empty: the public document is at v0.4. It must be empty before publishing (in the public copy the document the server points to is TERMS.md, and it must contain all wording to pass the test).
PENDING_PUBLIC = ()


def public() -> dict:
    return {"terms_version": TERMS_VERSION, "document": terms_document(),
            "legal_review": _WORDING["legal_review"],
            "consents": CONSENTS, "typed_confirms": TYPED_CONFIRMS}


def lines(kind: str) -> list:
    """Every sentence of one consent screen (for document comparison)"""
    c = CONSENTS[kind]
    return [c["title"], c["intro"], *c["points"], *c["responsibility"], c["checkbox"]]
