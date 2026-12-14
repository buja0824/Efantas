"""File storage for inputs · tasks · plans · runs · evidence · command records.

Root: (EFANTAS_HOME or ~/efantas_events)/v1
  inputs/<input_id>/meta.json + original copy   copied and pinned at registration (images) — runs use the same bytes even if the original changes after registration
  tasks/<task_id>.json                          TaskSpec snapshot (immutable). The hash is over the bytes of this file
  plans/<plan_id>/r<rev>.json, latest           PlanSpec snapshot (immutable) — edits make a new revision
  plans/<plan_id>/r<rev>.side.json              side file of that revision — message IDs and values (in the request language in responses) · facts outside the plan (number of excluded collected references)
  runs/<run_id>/run.json, events.jsonl, worker.log, evidence/
  commands/<command_id>.json                    command fingerprint → result (resending the same command gives the same run)
  clarifications/<clarification_id>.json        clarification ID · source meaning of the options · context fingerprint (the request text is not kept) — deleted after 24 hours
Writes are atomic via a temp file + os.replace.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import time
from pathlib import Path

from . import contract

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


def default_root() -> Path:
    return Path(os.environ.get("EFANTAS_HOME") or Path.home() / "efantas_events") / "v1"


def new_id(prefix: str) -> str:
    return f"{prefix}_{time.strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


def valid_id(s) -> bool:
    return isinstance(s, str) and bool(ID_RE.match(s)) and "\n" not in s


def _atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:                                              # if writing fails (disk full · a folder at that path), do not leave a half-written temp file
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):                       # too deeply nested JSON also counts as unreadable
        return None


def live_until(expires, now: float) -> bool:
    """Is the deadline (seconds) still ahead — non-numbers · booleans · non-finite numbers (NaN · infinity · integers too large for a float) count as expired (so hand-edited records do not stay forever)"""
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        return False
    try:
        e = float(expires)
    except OverflowError:
        return False
    return math.isfinite(e) and e >= now


class Store:
    def __init__(self, root: Path | None = None):
        self.root = Path(root or default_root())
        for d in ("inputs", "tasks", "plans", "runs", "commands"):
            (self.root / d).mkdir(parents=True, exist_ok=True)

    # ── inputs ──
    def input_dir(self, input_id: str) -> Path:
        return self.root / "inputs" / input_id

    def put_input(self, meta: dict):
        _atomic_write(self.input_dir(meta["input_id"]) / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())

    def remove_input(self, input_id: str) -> bool:
        """Delete one input (registered copy · metadata). If a task uses this input, it is not deleted → False"""
        import shutil
        if not valid_id(input_id) or not self.input_dir(input_id).is_dir():
            return False
        for t in (self.root / "tasks").glob("*.json"):
            try:
                if input_id in t.read_text(encoding="utf-8"):
                    return False
            except OSError:
                continue
        shutil.rmtree(self.input_dir(input_id), ignore_errors=True)
        return True

    def get_input(self, input_id: str):
        return _read_json(self.input_dir(input_id) / "meta.json") if valid_id(input_id) else None

    # ── tasks (immutable snapshots) ──
    def task_path(self, task_id: str) -> Path:
        return self.root / "tasks" / f"{task_id}.json"

    def put_task(self, task: dict) -> tuple[str, bool]:
        """→ (sha256, created). FileExistsError for different content under the same task_id"""
        b = contract.snapshot_bytes(task)
        p = self.task_path(task["task_id"])
        if p.exists():
            old = p.read_bytes()
            if old != b:
                raise FileExistsError(task["task_id"])
            return contract.sha256_bytes(old), False
        _atomic_write(p, b)
        return contract.sha256_bytes(b), True

    def get_task(self, task_id: str):
        if not valid_id(task_id):
            return None, None
        p = self.task_path(task_id)
        try:
            b = p.read_bytes()
        except OSError:
            return None, None
        return json.loads(b), contract.sha256_bytes(b)

    # ── notes attached to tasks (facts outside the spec: request parts the interpretation could not capture, etc.) — kept apart from the task snapshots (tasks/ holds snapshots only) ──
    def put_task_note(self, task_id: str, note: dict):
        if valid_id(task_id):
            _atomic_write(self.root / "task_notes" / f"{task_id}.json", json.dumps(note, ensure_ascii=False, indent=1).encode())

    def get_task_note(self, task_id: str):
        return _read_json(self.root / "task_notes" / f"{task_id}.json") if valid_id(task_id) else None

    # ── clarifications — kept to resolve option IDs to their stored meaning. Expired ones are deleted on write ──
    def put_clarification(self, rec: dict):
        d = self.root / "clarifications"
        d.mkdir(parents=True, exist_ok=True)
        now = time.time()
        for f in d.glob("clar_*.json"):                                    # delete expired records
            r = _read_json(f)
            if not live_until(r.get("expires") if isinstance(r, dict) else None, now):
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    pass                                                   # so one undeletable file does not prevent writing a new record
        _atomic_write(d / f"{rec['clarification_id']}.json", json.dumps(rec, ensure_ascii=False).encode())

    def get_clarification(self, clarification_id: str):
        if not (isinstance(clarification_id, str) and re.fullmatch(r"clar_[0-9a-f]{24}", clarification_id)):
            return None
        r = _read_json(self.root / "clarifications" / f"{clarification_id}.json")
        return r if isinstance(r, dict) else None

    def remove_clarification(self, clarification_id: str):
        if isinstance(clarification_id, str) and re.fullmatch(r"clar_[0-9a-f]{24}", clarification_id):
            try:
                (self.root / "clarifications" / f"{clarification_id}.json").unlink(missing_ok=True)
            except OSError:
                pass                                                       # even if it cannot be deleted, expired is expired — the next cleanup tries again

    # ── plans (immutable snapshots per revision) ──
    def plan_dir(self, plan_id: str) -> Path:
        return self.root / "plans" / plan_id

    def latest_revision(self, plan_id: str) -> int | None:
        try:
            return int((self.plan_dir(plan_id) / "latest").read_text().strip())
        except (OSError, ValueError):
            return None

    def put_plan(self, plan: dict) -> str:
        d = self.plan_dir(plan["plan_id"])
        p = d / f"r{plan['plan_revision']}.json"
        if p.exists():
            raise FileExistsError(f"{plan['plan_id']} r{plan['plan_revision']}")
        b = contract.snapshot_bytes(plan)
        _atomic_write(p, b)
        _atomic_write(d / "latest", str(plan["plan_revision"]).encode())
        return contract.sha256_bytes(b)

    def get_plan(self, plan_id: str, revision: int | None = None):
        if not valid_id(plan_id):
            return None, None
        rev = revision or self.latest_revision(plan_id)
        if rev is None:
            return None, None
        try:
            b = (self.plan_dir(plan_id) / f"r{int(rev)}.json").read_bytes()
        except (OSError, ValueError):
            return None, None
        return json.loads(b), contract.sha256_bytes(b)

    def get_plan_side(self, plan_id: str, revision) -> dict:
        """Side file of a plan revision (plans/<plan_id>/r<rev>.side.json): messages — IDs and values of the server sentences written in the plan (side fields of i18n.keep),
        facts — facts outside the plan (excluded_references). No fields are added to the contract document (r<rev>.json) or its fingerprint. Empty dict if missing or broken."""
        if not valid_id(plan_id) or not isinstance(revision, int) or isinstance(revision, bool):
            return {}
        d = _read_json(self.plan_dir(plan_id) / f"r{revision}.side.json")
        return d if isinstance(d, dict) else {}

    def put_plan_side(self, plan_id: str, revision: int, side: dict):
        if not valid_id(plan_id) or not isinstance(revision, int) or isinstance(revision, bool):
            return
        _atomic_write(self.plan_dir(plan_id) / f"r{revision}.side.json", json.dumps(side, ensure_ascii=False, indent=1).encode())

    # ── runs ──
    def run_dir(self, run_id: str) -> Path:
        return self.root / "runs" / run_id

    def put_run(self, run: dict):
        _atomic_write(self.run_dir(run["run_id"]) / "run.json", json.dumps(run, ensure_ascii=False, indent=1).encode())

    def get_run(self, run_id: str):
        return _read_json(self.run_dir(run_id) / "run.json") if valid_id(run_id) else None

    def get_run_msgs(self, run_id: str) -> dict:
        """Side file of a run record (runs/<id>/messages.json) — IDs and values of the server sentences written in the record (side fields of i18n.keep). No fields are added to the contract document (run.json)."""
        d = _read_json(self.run_dir(run_id) / "messages.json") if valid_id(run_id) else None
        return d if isinstance(d, dict) else {}

    def put_run_msgs(self, run_id: str, box: dict):
        if not valid_id(run_id):
            return
        p = self.run_dir(run_id) / "messages.json"
        if box:
            _atomic_write(p, json.dumps(box, ensure_ascii=False, indent=1).encode())
        else:
            p.unlink(missing_ok=True)

    def list_runs(self) -> list[dict]:
        out = []
        for d in (self.root / "runs").iterdir():
            if not valid_id(d.name):                                    # runs being deleted (.purge_<id> — retention cleanup of identification runs) and any other names are not runs
                continue
            r = _read_json(d / "run.json")
            if r:
                out.append(r)
        return sorted(out, key=lambda r: r.get("created_at") or "", reverse=True)

    def append_event(self, run_id: str, ev: dict):
        p = self.run_dir(run_id) / "events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    def events(self, run_id: str, after: int = 0, limit: int = 500) -> list[dict]:
        p = self.run_dir(run_id) / "events.jsonl"
        out = []
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("seq", 0) > after:
                        out.append(ev)
                        if len(out) >= limit:
                            break
        except OSError:
            pass
        return out

    # ── evidence ── evidence_id = "<run_id>.e<n>" — finds the run folder without an index (the ID itself is treated as opaque)
    def evidence_file(self, evidence_id: str) -> Path | None:
        if not valid_id(evidence_id) or ".e" not in evidence_id:
            return None
        run_id = evidence_id.rsplit(".e", 1)[0]
        if not valid_id(run_id):
            return None
        p = self.run_dir(run_id) / "evidence" / f"{evidence_id}.jpg"
        return p if p.is_file() else None

    def put_evidence(self, run_id: str, refs: list[dict]):
        _atomic_write(self.run_dir(run_id) / "evidence.json", json.dumps(refs, ensure_ascii=False, indent=1).encode())

    def evidence_refs(self, run_id: str) -> list[dict]:
        return _read_json(self.run_dir(run_id) / "evidence.json") or []

    # ── commands ──
    def command_path(self, command_id: str) -> Path:
        return self.root / "commands" / f"{command_id}.json"

    def get_command(self, command_id: str):
        return _read_json(self.command_path(command_id)) if valid_id(command_id) else None

    def put_command(self, command_id: str, rec: dict):
        _atomic_write(self.command_path(command_id), json.dumps(rec, ensure_ascii=False).encode())
