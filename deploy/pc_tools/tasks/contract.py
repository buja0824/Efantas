"""Loading · format checking of the common contract v0.

The Schema sources are contracts/v0/*.schema.json. $id is urn:efantas:contracts:v0:<kind>,
and only local files go into the Registry — unregistered references are rejected, not downloaded (contracts/v0/README §8).
The date-time format check is enabled only when rfc3339-validator is present → exposed via format_checks().
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource
from referencing.jsonschema import DRAFT202012

from . import i18n

REPO = Path(__file__).resolve().parents[3]
CONTRACTS = Path(os.environ.get("EFANTAS_CONTRACTS_DIR") or REPO / "contracts" / "v0")
URN = "urn:efantas:contracts:v0:"
KINDS = ("task", "plan", "run", "block", "data", "evidence")
SPEC_VERSION = {k: f"efantas.{k}/v0" for k in KINDS}


class ContractError(ValueError):
    """Format check failure. errors = [{"path": "/a/0/b", "message": "..."}] (the first 8)"""

    def __init__(self, kind: str, errors: list[dict]):
        self.kind, self.errors = kind, errors
        first = errors[0] if errors else {"path": "/", "message": "invalid"}
        super().__init__(f"{kind}: {first['path']} — {first['message']}")


def _no_fetch(uri: str):
    raise NoSuchResource(ref=uri)


@lru_cache(maxsize=1)
def _load():
    schemas = {p.name[: -len(".schema.json")]: json.loads(p.read_text(encoding="utf-8"))
               for p in sorted(CONTRACTS.glob("*.schema.json"))}
    if not schemas:
        raise RuntimeError(i18n.t("contract._load.no_schemas", path=str(CONTRACTS)))
    registry = Registry(retrieve=_no_fetch).with_resources(
        (URN + name, Resource.from_contents(s, default_specification=DRAFT202012)) for name, s in schemas.items())
    fc = FormatChecker()
    validators = {}
    for name, s in schemas.items():
        Draft202012Validator.check_schema(s)
        validators[name] = Draft202012Validator(s, registry=registry, format_checker=fc)
    return schemas, registry, fc, validators


def format_checks() -> dict:
    fc = _load()[2]
    return {"date_time": "date-time" in fc.checkers, "uri": "uri" in fc.checkers}


def _errors(validator, obj) -> list[dict]:
    errs = sorted(validator.iter_errors(obj), key=lambda e: (len(e.absolute_path), [str(x) for x in e.absolute_path]))
    return [{"path": "/" + "/".join(str(x) for x in e.absolute_path), "message": e.message[:300]} for e in errs[:8]]


def validate(kind: str, obj) -> None:
    errs = _errors(_load()[3][kind], obj)
    if errs:
        raise ContractError(kind, errs)


def is_valid(kind: str, obj) -> bool:
    return not _errors(_load()[3][kind], obj)


def check_params_schema(params_schema: dict) -> None:
    Draft202012Validator.check_schema(params_schema)


def params_errors(params_schema: dict, params) -> list[dict]:
    _, registry, fc, _ = _load()
    return _errors(Draft202012Validator(params_schema, registry=registry, format_checker=fc), params)


def snapshot_bytes(obj) -> bytes:
    """The raw bytes of the immutable snapshot the server stores — task_sha256/plan_sha256 are hashes of these bytes (README §5)"""
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(chunk), b""):
            h.update(part)
    return h.hexdigest()


_SEEN: dict = {}                                                      # (path, ino, size, modification time, change time) → sha256 — not recomputed for the same file (large videos)
RACY_NS = 2_000_000_000                                               # files modified more recently than this are not remembered — a second edit within the same timestamp tick would keep the same key (racy-git)


def same_file(path, want) -> bool:
    """Is the file the same as at registration (sha256 = want) — catches images changed at the same size · videos edited in place (videos registered by server path are hard links).
    If ino · size · modification time · change time (ctime — cannot be reset with utime) are the same, the earlier value is used (up to 256). If unreadable, it counts as different."""
    def stat_key():
        st = os.stat(path)
        return (str(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    try:
        key, now = stat_key(), time.time_ns()                          # take the times before hashing — hashing a large file takes longer than RACY_NS
        got = _SEEN.get(key)
        if got is None:
            got = sha256_file(path)
            if now - max(key[3], key[4]) > RACY_NS and stat_key() == key:   # remember only when it was modified long ago and did not change while hashing
                if len(_SEEN) >= 256:
                    _SEEN.clear()
                _SEEN[key] = got
    except OSError:
        return False
    return got == want


def read_verified(path, want, size=None) -> bytes | None:
    """Read the file once and return its bytes if the sha256 equals want, None if different or unreadable — the hashed bytes and the used bytes are the same (small files like photos).
    With size (the size at registration), the size is compared first — if it was replaced by another large file, it is not read."""
    try:
        if isinstance(size, int) and not isinstance(size, bool) and os.stat(path).st_size != size:
            return None
        data = Path(path).read_bytes()
    except OSError:
        return None
    return data if isinstance(want, str) and hashlib.sha256(data).hexdigest() == want else None
