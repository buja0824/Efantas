"""
train_job.py — training job orchestration

Chains collect → pull & check → review (human) → data generation → training & selection → evaluation → gate → approval (human) → attach into **one job**.
It only calls existing tools; there is no new algorithm. Humans step in at only two places: `review_pending` (labels) and `candidate_ready` (human approval).

  python3 train_job.py new --query pedestrian_near_vehicle --target-state riding --source-id seoul3 [--collect-min 20] [--labels 40 --pairs 30]
  python3 train_job.py advance JOB_ID [--yes] [--no-edge]      # one step to the next state (stays put in a human-wait state)
  python3 train_job.py status [JOB_ID]                          # job list / details
  python3 train_job.py cancel JOB_ID
  python3 train_job.py --self-test                              # one lap of the state machine with stand-in executors (0 device/model calls)

Job file: `$EFANTAS_HOME/jobs/<job_id>.json` (default ~/efantas_events/jobs/). Only one job is active at a time (avoids resource contention).
The trigger numbers (40 labels · 30 relation pairs, etc.) are **not fixed yet**, so they are all arguments — the defaults are a proposal.
"""
import argparse
import pathlib
import json
import os
import subprocess
import sys
import uuid
import contextlib
import fcntl
import threading
import time
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tasks import i18n  # noqa: E402  (standard-library-only module — job records keep the source text, exceptions follow the caller's language)

HOME = Path(os.environ.get("EFANTAS_HOME") or (Path.home() / "efantas_events"))
JOBS = HOME / "jobs"
_LOCK_THREAD = threading.RLock()
DATASET = HOME / "datasets" / "riding" / "v1"
PY = sys.executable
# helper script paths in one place: if a file moves, fix only this. A missing path fails immediately —
# if a subprocess silently skipped with rc≠0, the review stage would look like "no candidates".
SCRIPTS = {
    "collect_pull":      HERE / "collect_pull.py",
    "collect_check":     HERE / "collect_check.py",
    "review_candidates": HERE / "review" / "review_candidates.py",
    "v3_dataset":        HERE / "v3_dataset.py",
    "v3_score":          HERE / "v3_score.py",
    "v3_replay_eval":    HERE / "v3_replay_eval.py",
    "attach_aux":        HERE / "attach_aux.py",
}
COLLECT_RESULT_MARK = "EFANTAS_COLLECT_RESULT "     # the machine line collect_pull prints (same as collect_pull.RESULT_MARK — a test checks they match)


def _script(name: str) -> str:
    p = SCRIPTS[name]
    if not p.exists():
        raise FileNotFoundError(i18n.t("train_job._script.missing", name=str(name), path=str(p)))
    return str(p)

# state machine. human = moves on only after the human's task is done
FLOW = ["requested", "collecting", "pulled", "review_pending", "generating", "training", "scoring", "candidate_ready", "attached", "monitoring"]
HUMAN = {"review_pending", "candidate_ready"}
TERMINAL = {"cancelled", "failed", "monitoring"}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _run(cmd: list, timeout: int = 3600) -> tuple[int, str]:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


class StaleJob(Exception):
    """Another writer changed the job after it was read — this save is discarded (so a cancel is not overwritten by a late executor)"""


@contextlib.contextmanager
def job_lock(purpose: str = ""):
    """Inter-process lock shared by all writers (web threads, CLI, MCP).
    Keeps other writers from cutting in between the rev check and the write — threads use the same file lock too."""
    JOBS.mkdir(parents=True, exist_ok=True)
    lf = JOBS / ".lock"
    with _LOCK_THREAD:                                       # between threads of the same process (flock works per fd, so it cannot stop threads)
        fd = os.open(str(lf), os.O_CREAT | os.O_RDWR, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)


def load(job_id: str) -> dict:
    f = JOBS / f"{job_id}.json"
    if not f.exists():   # this is a library, so a catchable exception instead of SystemExit (the web turns it into 404)
        raise FileNotFoundError(i18n.t("train_job.load.not_found", job_id=str(job_id), jobs=str(JOBS)))
    return json.loads(f.read_text(encoding="utf-8"))


def _write(job: dict, create: bool) -> dict:
    """The actual save, with the lock already held — not called directly from outside."""
    dst = JOBS / f"{job['job_id']}.json"
    if create:
        if dst.exists():
            raise SystemExit(i18n.t("train_job._write.exists", path=str(dst)))
    else:
        cur = json.loads(dst.read_text(encoding="utf-8")) if dst.exists() else None
        if cur is not None and cur.get("rev") != job.get("rev"):
            raise StaleJob(i18n.t("train_job._write.stale", job_id=str(job['job_id']), read_rev=str(job.get('rev')), cur_rev=str(cur.get('rev')),
                                  state=str(cur.get('state'))))
    job["rev"] = int(job.get("rev") or 0) + 1
    job["saved_at"] = _now()
    tmp = dst.with_suffix(f".json.tmp.{os.getpid()}.{threading.get_ident()}")   # so paths do not collide even between threads of the same process
    tmp.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
    if create:
        fd = os.open(str(dst), os.O_CREAT | os.O_EXCL | os.O_WRONLY)  # the first creation is exclusive
        os.close(fd)
    tmp.replace(dst)
    return job


def save(job: dict, create: bool = False) -> dict:
    """Read → rev check → write inside one lock. If the rev at read time differs from the one on disk, raise StaleJob and write nothing."""
    JOBS.mkdir(parents=True, exist_ok=True)
    with job_lock("save"):
        return _write(job, create)


def update(job_id: str, fn):
    """Re-read inside the lock, apply fn(job) and save — an update path that does not race with cancel.
    If fn returns None, nothing is saved (e.g. a job already cancelled)."""
    with job_lock("update"):
        job = load(job_id)
        out = fn(job)
        return _write(out, False) if out is not None else job


def active() -> list:
    return [j for j in (json.loads(p.read_text(encoding="utf-8")) for p in sorted(JOBS.glob("*.json")))
            if j["state"] not in TERMINAL or j["state"] == "monitoring"]


def note_only(job: dict, msg: str, state: str | None = None) -> dict:
    """Changes only the history and state without saving — used inside `update()`, which already holds the lock."""
    job.setdefault("history", []).append({"at": _now(), "state": state or job["state"], "msg": msg})
    if state:
        job["state"] = state
    return job


def note(job: dict, msg: str, state: str | None = None) -> dict:
    return save(note_only(job, msg, state))


# ── Gate verdict — three values (a common principle of the promotion criteria) ──────────────────────────────────
# pass / fail / **insufficient for evaluation (insufficient)**.
# with only two values, a lack of samples automatically becomes a 'pass' — night rider near false positives going 2→1
# met −50% and were counted as a pass, in a real case. The numeric criteria are not fixed yet, so
# every threshold here is an argument. Only the 'evaluable conditions' below are built into the structure first.
GATE_STATES = ("pass", "fail", "insufficient")

# conservative reference values — **not used for the verdict.** Even on a pass, items past these lines are surfaced in `disclosures`.
# when the user relaxed the criteria to pass, what was accepted must remain on the promotion screen (as 'known limitations' at approval).
GATE_REFERENCE = {"min_near_episodes": 20, "max_unknown_ratio": 0.5, "min_fp_baseline": 10, "min_rider_minutes": 15.0}
# gate defaults put in when a job is created. gate_g1 uses the same table so that **old jobs (a spec without the key)** do not silently raise KeyError,
# but the fact that defaults were applied is disclosed in the verdict.
GATE_DEFAULTS = {"fp_drop": 0.5, "recall_drop": 5.0, "min_fp_baseline": 10, "min_rider_minutes": 15.0,
                 "min_near_episodes": 15, "max_near_lost": 0, "max_unknown_ratio": 0.8}


# 'insufficient' reason code → (resolvable by labels?, next action). Per-reason resume conditions,
# blocking automatic repeats on the same input. A lack of labels is resolved by adding valid labels; a lack of targets/situations only by other evaluation data.
# The next actions are written into job records, so they are the source text, rendered once at import.
HOLD_ACTIONS = {
    "unlabeled_reports":   (True,  i18n.source_text(i18n.Msg("train_job.top.hold_unlabeled_reports"))),
    "ambiguous_reports":   (True,  i18n.source_text(i18n.Msg("train_job.top.hold_ambiguous_reports"))),
    "near_episodes_short": (True,  i18n.source_text(i18n.Msg("train_job.top.hold_near_episodes_short"))),
    "unknown_ratio_high":  (True,  i18n.source_text(i18n.Msg("train_job.top.hold_unknown_ratio_high"))),
    "baseline_fp_short":   (False, i18n.source_text(i18n.Msg("train_job.top.hold_baseline_fp_short"))),
    "rider_minutes_short": (False, i18n.source_text(i18n.Msg("train_job.top.hold_rider_minutes_short"))),
}


def hold_from(verdict: dict, job: dict) -> dict:
    """Turns an insufficient verdict into a **hold record**: reason code · whether labels resolve it · next action · the input fingerprint at that time.
    do_review does not rerun the same generation, training and scoring while the input fingerprint is unchanged."""
    codes = list(verdict.get("reason_codes") or [])
    fixable = [c for c in codes if HOLD_ACTIONS.get(c, (True, ""))[0]]
    needs_data = [c for c in codes if not HOLD_ACTIONS.get(c, (True, ""))[0]]
    return {"reason_codes": codes, "reasons": verdict.get("reasons"),
            "label_fixable": fixable, "needs_other_data": needs_data,
            "next_actions": [HOLD_ACTIONS[c][1] for c in codes if c in HOLD_ACTIONS],
            "resumable_by_labeling": bool(fixable) and not needs_data,
            "inputs": {"truth_hash": job["artifacts"].get("truth_hash"), "split_plan_sha": job["artifacts"].get("split_plan_sha"),
                       "candidate_sha": job["artifacts"].get("candidate_sha")},
            "at": _now(),
            "note": (i18n.source_text(i18n.Msg("train_job.hold_from.resumable")) if (fixable and not needs_data) else
                     i18n.source_text(i18n.Msg("train_job.hold_from.needs_other_data")) if needs_data else i18n.source_text(i18n.Msg("train_job.hold_from.no_reason")))}


def gate_g1(geo: dict, cand: dict, g: dict) -> dict:
    """Relation metric verdict of the offline-evaluation gate. `g` holds the job's gate arguments (fp_drop · recall_drop · min_fp_baseline · min_rider_minutes ·
    min_near_episodes · max_unknown_ratio). If the samples fall short of the criteria, pass/fail is **not decided**.
    Keys missing from the spec are filled from GATE_DEFAULTS, and that fact is recorded in `gate_defaults_applied` and disclosures —
    so old jobs neither die silently nor get silently judged by other criteria."""
    defaults_applied = sorted(k for k in GATE_DEFAULTS if k not in g)
    g = {**GATE_DEFAULTS, **g}
    fp0, fp1 = geo.get("rider_near_fp"), cand.get("rider_near_fp")
    rc0, rc1 = geo.get("pedestrian_near_recall"), cand.get("pedestrian_near_recall")
    hit0, hit1 = geo.get("pedestrian_near_hit"), cand.get("pedestrian_near_hit")
    eps = cand.get("pedestrian_near_episodes")
    minutes = geo.get("rider_labeled_minutes")
    by = cand.get("by_category") or {}
    reports = cand.get("events") or 0
    unknown = sum(v for k, v in by.items() if k.endswith("_unknown") or k == "person_unknown")
    unlabeled = by.get("unlabeled_person", 0)
    amb = cand.get("ambiguous_label") or 0

    # ① conditions under which no verdict is possible at all — 'insufficient', not 'fail'. The reasons · disclosures · meanings go into job records
    # (and the promotion record), so they are the source text whatever language the caller uses
    why, codes = [], []
    if unlabeled:
        why.append(i18n.source_text(i18n.Msg("train_job.gate_g1.unlabeled_reports", n=str(unlabeled)))); codes.append("unlabeled_reports")
    if amb:
        why.append(i18n.source_text(i18n.Msg("train_job.gate_g1.ambiguous_reports", n=str(amb)))); codes.append("ambiguous_reports")
    if fp0 is None or fp0 < g["min_fp_baseline"]:
        why.append(i18n.source_text(i18n.Msg("train_job.gate_g1.baseline_fp_short", fp0=str(fp0), min_fp=str(g['min_fp_baseline'])))); codes.append("baseline_fp_short")
    if minutes is None or minutes < g["min_rider_minutes"]:
        why.append(i18n.source_text(i18n.Msg("train_job.gate_g1.rider_minutes_short", minutes=str(minutes), min_minutes=str(g['min_rider_minutes'])))); codes.append("rider_minutes_short")
    if not eps or eps < g["min_near_episodes"]:
        why.append(i18n.source_text(i18n.Msg("train_job.gate_g1.near_episodes_short", eps=str(eps), min_near=str(g['min_near_episodes'])))
                   + (i18n.source_text(i18n.Msg("train_job.gate_g1.zero_denominator")) if not eps else "")); codes.append("near_episodes_short")
    if reports and unknown / reports > g["max_unknown_ratio"]:
        why.append(i18n.source_text(i18n.Msg("train_job.gate_g1.unknown_ratio_high", unknown=str(unknown), reports=str(reports),
                                             max_ratio=f"{g['max_unknown_ratio']:.0%}"))); codes.append("unknown_ratio_high")

    drop = (1 - fp1 / fp0) if (fp0 and fp1 is not None) else None
    lost = (hit0 - hit1) if (hit0 is not None and hit1 is not None) else None
    rec_drop = (rc0 - rc1) if (rc0 is not None and rc1 is not None) else None
    common = {"fp_before": fp0, "fp_after": fp1, "fp_drop": None if drop is None else round(drop, 3),
              "recall_before": rc0, "recall_after": rc1, "near_episodes": eps,
              "near_hit_before": hit0, "near_hit_after": hit1, "near_hit_lost": lost,
              "recall_drop_pp": None if rec_drop is None else round(rec_drop * 100, 1),
              "rider_labeled_minutes": minutes, "reports": reports,
              "unknown_reports": unknown, "unlabeled_reports": unlabeled, "ambiguous_label": amb,
              "thresholds": dict(g), "gate_defaults_applied": defaults_applied, "reason_codes": codes}
    # regardless of pass/fail, items past the conservative reference values are always disclosed (not used for the verdict)
    disc = []
    if defaults_applied:
        disc.append(i18n.source_text(i18n.Msg("train_job.gate_g1.defaults_applied", n=len(defaults_applied)))
                    + ", ".join(f"{k}={GATE_DEFAULTS[k]}" for k in defaults_applied))
    if eps is not None and eps < GATE_REFERENCE["min_near_episodes"]:
        disc.append(i18n.source_text(i18n.Msg("train_job.gate_g1.few_near_episodes", eps=str(eps), ref=str(GATE_REFERENCE['min_near_episodes']),
                                              pp=f"{100 / max(eps, 1):.1f}")))
    if reports and unknown / reports > GATE_REFERENCE["max_unknown_ratio"]:
        disc.append(i18n.source_text(i18n.Msg("train_job.gate_g1.unknown_share", unknown=str(unknown), reports=str(reports), pct=f"{unknown / reports:.0%}")))
    if fp0 is not None and fp0 < GATE_REFERENCE["min_fp_baseline"]:
        disc.append(i18n.source_text(i18n.Msg("train_job.gate_g1.small_baseline", fp0=str(fp0))))
    if minutes is not None and minutes < GATE_REFERENCE["min_rider_minutes"]:
        disc.append(i18n.source_text(i18n.Msg("train_job.gate_g1.thin_rider_time", minutes=str(minutes))))
    common["disclosures"] = disc
    common["reference"] = dict(GATE_REFERENCE)

    if why:
        return {**common, "state": "insufficient", "ok": None, "reasons": why,
                "meaning": i18n.source_text(i18n.Msg("train_job.gate_g1.insufficient_meaning"))}

    # ② compare against the criteria only when a verdict is possible
    fails = []
    if drop < g["fp_drop"]:
        fails.append(i18n.source_text(i18n.Msg("train_job.gate_g1.fp_drop_short", drop=f"{drop:.0%}", min_drop=f"{g['fp_drop']:.0%}")))
    if lost is not None and lost > g["max_near_lost"]:
        fails.append(i18n.source_text(i18n.Msg("train_job.gate_g1.near_lost", lost=str(lost), max_lost=str(g['max_near_lost']))))
    if rec_drop is not None and rec_drop * 100 > g["recall_drop"]:
        fails.append(i18n.source_text(i18n.Msg("train_job.gate_g1.recall_drop", pp=f"{rec_drop * 100:.1f}", max_pp=str(g['recall_drop']))))
    if fails:
        return {**common, "state": "fail", "ok": False, "reasons": fails}
    return {**common, "state": "pass", "ok": True, "reasons": [],
            "meaning": (i18n.source_text(i18n.Msg("train_job.gate_g1.pass_meaning")) if not disc else
                        i18n.source_text(i18n.Msg("train_job.gate_g1.pass_with_limits")))}


def fail(job: dict, stage: str, msg: str, code: int | None = None) -> dict:
    """Exceptions and non-zero exits are recorded through the same path — the stage a retry returns to is always kept."""
    # attempts = how many times this stage has failed so far. Even when a retry clears the current failure, counting continues from the history.
    past = sum(1 for h in (job.get("failure_history") or []) if (h or {}).get("failed_from") == stage)
    cur = job.get("failure") or {}
    n = (int(cur.get("attempts") or 0) if cur.get("failed_from") == stage else 0) + past + 1
    job["failure"] = {"failed_from": stage, "error": msg[:500], "exit_code": code, "at": _now(),
                      "attempts": n, "retryable": stage not in ONCE_ONLY}
    return note(job, i18n.source_text(i18n.Msg("train_job.fail.note", stage=str(stage), msg=str(msg)))[:300], "failed")


def new_job(a) -> dict:
    guard_not_test(source_id=a.source_id)
    running = [j for j in active() if j["state"] not in TERMINAL]
    if running and not a.force:
        raise SystemExit(i18n.t("train_job.new_job.already_running", job_id=str(running[0]['job_id']), state=str(running[0]['state'])))
    job = {"job_id": f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}", "created_at": _now(), "rev": 0, "state": "requested",
           "spec": {"query_id": a.query, "target_state": a.target_state, "source_id": a.source_id, "camera": a.camera,
                    "collect_min": a.collect_min, "dataset": str(DATASET),
                    "targets": {"labels": a.labels, "pairs": a.pairs, "relabel_step": a.relabel_step},
                    "split_plan": a.split_plan, "test_sources": a.test_sources,
                    "role": getattr(a, "role", "train"),
                    # the runner records the query_id inside the spec, so the job keeps that name too (it may differ from the npz name)
                    "query_spec_id": _query_spec_id(a.query),     # train = training material (+ own-session evaluation) · eval = evaluation only
                    "gate": {"fp_drop": a.gate_fp_drop, "recall_drop": a.gate_recall_drop,
                             # 'evaluable conditions' — with fewer samples than this, pass/fail is not decided
                             "min_fp_baseline": getattr(a, "gate_min_fp", GATE_DEFAULTS["min_fp_baseline"]),
                             "min_rider_minutes": getattr(a, "gate_min_rider_min", GATE_DEFAULTS["min_rider_minutes"]),
                             "min_near_episodes": getattr(a, "gate_min_near", GATE_DEFAULTS["min_near_episodes"]),
                             "max_near_lost": getattr(a, "gate_max_near_lost", GATE_DEFAULTS["max_near_lost"]),
                             "max_unknown_ratio": getattr(a, "gate_max_unknown", GATE_DEFAULTS["max_unknown_ratio"])}},
           "artifacts": {}, "history": []}
    # new_job also runs inside the API request (POST /api/train) — the record gets the source text, not the request's language
    return note(save(job, create=True), i18n.source_text(i18n.Msg("train_job.new_job.created", query=str(a.query), target_state=str(a.target_state),
                                                                  source_id=str(a.source_id), collect_min=str(a.collect_min),
                                                                  labels=str(a.labels), pairs=str(a.pairs))))


def _manifest() -> dict:
    f = DATASET / "manifest.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def guard_not_test(source_id: str | None = None, session_id: str | None = None) -> None:
    """Pinned test sources and sessions are kept out of the repeated feedback of collection, review and candidate selection.
    The final evaluation on test is done only through the separate approval path of `v3_score.py --score-test --candidate`."""
    m = _manifest()
    rows = m.get("sessions") or m.get("sources") or []          # the real manifest is a list of sessions (sources is the old form)
    for r in rows:
        if not isinstance(r, dict):
            continue
        if (source_id and r.get("source_id") == source_id) or (session_id and r.get("session_id") == session_id):
            if r.get("split") == "test":
                raise SystemExit(i18n.t("train_job.guard_not_test.pinned_test", session_id=str(r.get('session_id')), source_id=str(r.get('source_id'))))
            if r.get("pinned"):   # pinned (kept) entries that are not test are not blocked — there is data the user designated for development, like kl1
                print(i18n.t("train_job.guard_not_test.pinned_dev", session_id=str(r.get('session_id')), source_id=str(r.get('source_id')),
                             split=str(r.get('split'))), file=sys.stderr)


def truth_hash(session_id: str) -> str:
    """Content hash of this session's ground-truth (labels · relations) files — ties a gate verdict to the ground truth it came from."""
    h = hashlib.sha256()
    for f in (DATASET / "labels" / f"{session_id}.jsonl", DATASET / "pairs" / f"{session_id}.jsonl"):
        h.update(f.read_bytes() if f.exists() else b"")
        h.update(b"|")
    return h.hexdigest()[:16]


# ── per-state executors ─────────────────────────────────────────────────────────────────────────────
def _remote_sessions(host: str) -> list:
    rc, out = _run([PY, _script("collect_pull"), "--list", "--host", host], timeout=120)
    return [l.strip() for l in out.splitlines() if l.strip() and l.strip()[0].isdigit()] if rc == 0 else []


def do_collecting(job: dict, a) -> dict:
    """Starts the runner with --collect. Needs the real device; skipped with --no-edge (a session a person ran by hand can also be given with --session)."""
    if a.session:
        guard_not_test(session_id=a.session)
        job["artifacts"]["expected_session"] = a.session       # a session given by a person uses the same binding
        job["artifacts"]["session_source"] = "operator"
        if a.pulled:
            job["artifacts"]["session_id"] = a.session
        return note(job, i18n.source_text(i18n.Msg("train_job.do_collecting.use_session", session=str(a.session))), "pulled" if a.pulled else "collecting")
    if a.no_edge:
        return note(job, i18n.source_text(i18n.Msg("train_job.do_collecting.sample_skip")), "collecting")
    import orchestrator as orch
    s = job["spec"]
    npz = f"query_{s['query_id']}.npz"
    before = set(_remote_sessions(a.host))                    # snapshot **before** starting — so a new session is not missed even on a fast start
    job["artifacts"]["sessions_before"] = sorted(before)
    out = orch.start_remote_search(a.host, npz, "0", a.wake_url, 15.0, None, monitor_url=a.monitor_url, max_persons=8,
                                   camera_id=s.get("camera") or "cam1", conf_a=0.35, min_person_h=50,
                                   riding_aux=a.riding_aux, edge_save=None,
                                   collect="collect", collect_segment=s["source_id"], stop_after_s=int(s["collect_min"]) * 60)
    job["artifacts"]["collect_started_at"] = _now()
    job["artifacts"]["collect_host"] = a.host
    for _ in range(20):                                       # until the runner creates the session folder (binds the actual collection session to the job)
        time.sleep(3)
        newly = sorted(set(_remote_sessions(a.host)) - before)
        if newly:
            job["artifacts"]["expected_session"] = newly[-1]
            job["artifacts"]["bound_at"] = _now()
            break
    if not job["artifacts"].get("expected_session"):
        return fail(job, "collecting", i18n.source_text(i18n.Msg("train_job.do_collecting.not_bound")))
    job["artifacts"]["collect_stop_at"] = time.strftime("%H:%M:%S", time.localtime(time.time() + int(s["collect_min"]) * 60))
    return note(job, i18n.source_text(i18n.Msg("train_job.do_collecting.started", runner=str(out.strip()), minutes=str(s['collect_min']),
                                               stop_at=str(job['artifacts']['collect_stop_at']))), "collecting")


def _query_spec_id(npz_stem: str) -> str | None:
    """The query_id written in the PC's query spec (queries/query_<name>.json) — None if absent (unknown)."""
    p = HERE / "queries" / f"query_{npz_stem}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("query_id") if p.exists() else None
    except Exception:                                         # noqa: BLE001
        return None


def _same_query(spec: dict, got_query_id: str | None, npz_name: str | None) -> bool:
    """Whether the pulled session belongs to the job's query. The job calls the query by its npz name (`query_id`, e.g. pedestrian_near_vehicle_aux)
    while the runner records the id inside the spec (e.g. pedestrian_near_vehicle) — two names for the same file. If either matches, it is the same query."""
    want = {v for v in (spec.get("query_id"), spec.get("query_spec_id")) if v}
    if got_query_id and got_query_id in want:
        return True
    if npz_name and pathlib.Path(npz_name).stem.removeprefix("query_") == spec.get("query_id"):
        return True
    return not got_query_id and not npz_name              # with neither recorded there is nothing to judge by — pass without blocking (existing behavior)


def do_pulled(job: dict, a) -> dict:
    """Pull + re-evaluability check (reference · round trip) + report reproduction + manifest registration"""
    if a.no_edge:
        return note(job, i18n.source_text(i18n.Msg("train_job.do_pulled.sample_skip")), "pulled")
    s = job["spec"]
    import orchestrator as orch
    if orch.ssh(a.host, "pgrep -f 'search_inferenc[e]\\.py' >/dev/null && echo running || echo stopped").strip() == "running":   # only the runner executable (same pattern as orchestrator)
        return note(job, i18n.source_text(i18n.Msg("train_job.do_pulled.still_collecting")))
    want = job["artifacts"].get("expected_session")
    if not want:                                              # no --latest fallback — if it is unknown which session, nothing is pulled
        return fail(job, "collecting", i18n.source_text(i18n.Msg("train_job.do_pulled.no_session")))
    cmd = [PY, _script("collect_pull"), "--host", job["artifacts"].get("collect_host") or a.host,
           "--dataset", s["dataset"], "--split", ("eval" if s.get("role") == "eval" else "train"),
           "--split-policy", ("source_disjoint" if s.get("role") == "eval" else "within_source_development"), "--source-id", s["source_id"],
           "--session", want]                                 # pull by naming the very session the job started
    if s.get("role") == "eval":
        # an evaluation-only source must be kept apart from training sources, so it is source_disjoint. A call that differs from the dataset-wide policy (within_source_development)
        # is refused by collect_pull and allowed only with --force, **recording it** — the same path as registering a test session.
        cmd.append("--force")
    rc, out = _run(cmd, timeout=2400)
    if rc != 0:
        return fail(job, "collecting", i18n.source_text(i18n.Msg("train_job.do_pulled.pull_failed", tail=str(out.strip()[-300:]))), rc)
    sid = None
    for ln in out.splitlines():
        if ln.startswith(COLLECT_RESULT_MARK):
            try:
                sid = str(json.loads(ln[len(COLLECT_RESULT_MARK):])["session_id"]).strip() or None
            except (ValueError, KeyError, TypeError):
                sid = None
    if want and sid and sid != want:
        return fail(job, "collecting", i18n.source_text(i18n.Msg("train_job.do_pulled.session_mismatch", want=str(want), got=str(sid))))
    job["artifacts"]["session_id"] = sid
    sd = DATASET / "sessions" / (sid or "")
    reg = next((r for r in (_manifest().get("sessions") or []) if r.get("session_id") == sid), None)
    if reg:                                                   # not only the session name: do the recorded source and query match the job
        got = {"source_id": reg.get("source_id"), "query_id": (reg.get("counts") or {}).get("query_id")}
        try:
            ra = json.loads((sd / "session.json").read_text(encoding="utf-8")).get("runner_args") or []
            npz = next((x for x in (ra if isinstance(ra, list) else str(ra).split()) if str(x).endswith(".npz")), None)
        except Exception:                                     # noqa: BLE001
            npz = None
        diff = {}
        if got["source_id"] and got["source_id"] != s["source_id"]:
            diff["source_id"] = (s["source_id"], got["source_id"])
        if not _same_query(s, got["query_id"], npz):
            diff["query_id"] = ((s.get("query_spec_id") or s["query_id"]), got["query_id"])
        job["artifacts"]["session_registered"] = {**got, "npz": npz}
        if diff:
            return fail(job, "collecting", i18n.source_text(i18n.Msg("train_job.do_pulled.target_mismatch", diff=str(diff))))
    sd = DATASET / "sessions" / (sid or "")
    rc1, o1 = _run([PY, _script("collect_check"), str(sd), "--record-integrity"], timeout=1800)
    rc2, o2 = _run([PY, str(HERE.parent / "jetson_active" / "trace_replay.py"), str(sd)], timeout=1800)
    ok = ("PASS" in o1 or rc1 == 0) and "PASS" in o2
    msg = i18n.source_text(i18n.Msg("train_job.do_pulled.checked", result='PASS' if ok else 'FAIL', sid=str(sid), rc1=str(rc1),
                                    p2='PASS' if 'PASS' in o2 else 'FAIL'))
    return note(job, msg, "review_pending") if ok else fail(job, "collecting", msg, rc1 or rc2)


DATASET_DROP_TAGS = {"identity_mixed", "multi_person", "out_of_scope", "transition"}   # same as the per-person exclusion in v3_dataset.py


def review_progress(job: dict) -> dict:
    """Review progress. Counts 'judged' separately from **the number the generator can actually use**.
    The usable-for-training criteria are the same as v3_dataset.py's rules — rider/not_riding · no mixed tags · review_status=ok
    (`hold` is excluded, no status is excluded as 'needs normalization') · there are crops left."""
    sid = job["artifacts"].get("session_id")
    lf, pf = DATASET / "labels" / f"{sid}.jsonl", DATASET / "pairs" / f"{sid}.jsonl"
    rows = [json.loads(l) for l in lf.read_text(encoding="utf-8").splitlines() if l.strip()] if lf.exists() else []
    prs = [json.loads(l) for l in pf.read_text(encoding="utf-8").splitlines() if l.strip()] if pf.exists() else []
    # the excluded tags must match v3_dataset's per-person exclusion rule — because the confirmed count here drives the gate
    judged = {r["annotation_segment_id"]: r for r in rows if r.get("label") in ("rider", "not_riding")
              and not (DATASET_DROP_TAGS & set(r.get("sub_tags") or []))}
    excl = {}
    usable = {}
    for k, r in judged.items():
        st = r.get("review_status")
        if st is None:
            excl[k] = "schema_normalize_needed"
        elif st == "hold":
            excl[k] = "hold"
        elif st != "ok":
            excl[k] = f"review_status={st}"
        elif not (set((r.get("crops") or [])) - set(r.get("excluded_crops") or [])) and (r.get("crops") is not None):
            excl[k] = "no_usable_crop"
        else:
            usable[k] = r
    from collections import Counter
    near_all = [p for p in prs if p.get("truth") == "near" and (judged.get(p.get("person_segment_id")) or {}).get("label") == "not_riding"]
    near_usable = [p for p in near_all if p.get("person_segment_id") in usable]
    return {"labels_total": len(rows), "judged": len(judged), "confirmed": len(usable),   # confirmed = the number usable for training
            "rider": sum(1 for r in usable.values() if r["label"] == "rider"), "not_riding": sum(1 for r in usable.values() if r["label"] == "not_riding"),
            "pairs_near_pedestrian": len(near_usable), "pairs_near_judged": len(near_all),
            "unknown": sum(1 for r in rows if r.get("label") == "unknown"),
            "excluded": dict(Counter(excl.values())),
            "eligibility": i18n.source_text(i18n.Msg("train_job.review_progress.eligibility")) % "·".join(sorted(DATASET_DROP_TAGS))}   # the sentence keeps the %s


def do_review(job: dict, a) -> dict:
    """Human wait. Only judges whether the target is reached; if not yet, it builds a fresh list of review candidates."""
    p = review_progress(job); t = job["spec"]["targets"]
    job["artifacts"]["review"] = p
    hold = job["artifacts"].get("hold")
    if hold and a.yes:                                         # forced resume by a person — the hold is not deleted but **moved to the history**, with who and why
        job["artifacts"].setdefault("hold_history", []).append(
            {"at": _now(), "released_by": "advance --yes", "reason": getattr(a, "yes_reason", None) or i18n.source_text(i18n.Msg("train_job.do_review.no_reason_paren")),
             "was": hold})
        job["artifacts"].pop("hold", None)
        note_only(job, i18n.source_text(i18n.Msg("train_job.do_review.forced_release",
                                                  reason=str(getattr(a, 'yes_reason', None) or i18n.source_text(i18n.Msg("train_job.do_review.no_reason"))))))
    elif hold:                                                 # do not repeat generation, training and scoring on the same input
        sid = job["artifacts"].get("session_id")
        now = {"truth_hash": truth_hash(sid) if sid else None,
               "split_plan_sha": (hashlib.sha256(Path(job["spec"]["split_plan"] or (DATASET / "split_plan.json")).read_bytes()).hexdigest()[:16]
                                  if Path(job["spec"].get("split_plan") or (DATASET / "split_plan.json")).exists() else None)}
        changed = [k for k in ("truth_hash", "split_plan_sha") if now.get(k) != (hold.get("inputs") or {}).get(k)]
        # even if the ground truth changed, while a 'needs other evaluation data' reason remains, adding labels alone does not resume —
        # rescoring the same session leaves that reason as is. Only a change of plan (evaluation data) or --yes opens it.
        release = ("split_plan_sha" in changed) or ("truth_hash" in changed and not hold.get("needs_other_data"))
        if not release:
            why = (i18n.source_text(i18n.Msg("train_job.do_review.inputs_unchanged")) if not changed else
                   i18n.source_text(i18n.Msg("train_job.do_review.needs_other_data")) + ", ".join(hold.get("needs_other_data") or []) + ")")
            return note(job, i18n.source_text(i18n.Msg("train_job.do_review.hold_kept", why=str(why))) + "; ".join(hold.get("next_actions") or [])
                             + (i18n.source_text(i18n.Msg("train_job.do_review.labels_not_enough")) if hold.get("needs_other_data") else ""), "review_pending")
        job["artifacts"].setdefault("hold_history", []).append({"at": _now(), "released_by": "inputs_changed", "changed": changed, "was": hold})
        job["artifacts"]["hold_released"] = {"at": _now(), "changed": changed, "was": hold}   # kept for compatibility
        job["artifacts"].pop("hold", None)
    if a.yes or (p["confirmed"] >= t["labels"] and p["pairs_near_pedestrian"] >= t["pairs"]):
        return note(job, i18n.source_text(i18n.Msg("train_job.do_review.target_reached", confirmed=str(p['confirmed']), labels=str(t['labels']),
                                                   pairs_done=str(p['pairs_near_pedestrian']), pairs=str(t['pairs']))), "generating")
    if not a.no_edge and job["artifacts"].get("session_id"):
        todo = DATASET / "labels" / f"todo_{job['job_id']}.txt"
        rc, out = _run([PY, _script("review_candidates"), job["artifacts"]["session_id"], "--mode", "reported", "--n", "12", "--out", str(todo)], timeout=1800)
        if rc == 0:
            job["artifacts"]["review_todo"] = str(todo)
    return note(job, i18n.source_text(i18n.Msg("train_job.do_review.waiting", confirmed=str(p['confirmed']), labels=str(t['labels']),
                                               pairs_done=str(p['pairs_near_pedestrian']), pairs=str(t['pairs']),
                                               todo=str(job['artifacts'].get('review_todo', '-')))), "review_pending")


def do_generating(job: dict, a) -> dict:
    s = job["spec"]; ver = f"j{job['job_id']}"
    cmd = [PY, _script("v3_dataset"), "--dataset", s["dataset"], "--out-version", ver]
    plan = Path(s["split_plan"]) if s.get("split_plan") else (DATASET / "split_plan.json")
    if not plan.exists():                                     # the job does not create a new split plan
        return fail(job, "generating", i18n.source_text(i18n.Msg("train_job.do_generating.no_plan", plan=str(plan))))
    job["artifacts"]["split_plan"] = str(plan)
    job["artifacts"]["split_plan_sha"] = hashlib.sha256(plan.read_bytes()).hexdigest()[:16]
    cmd += ["--split-plan", str(plan)]
    if s.get("test_sources"):
        cmd += ["--test-sources", s["test_sources"]]
    rc, out = _run(cmd, timeout=3600)
    if rc != 0:
        return fail(job, "generating", i18n.source_text(i18n.Msg("train_job.do_generating.failed", tail=str(out.strip()[-300:]))), rc)
    job["artifacts"]["derived"] = str(DATASET / "derived" / ver)
    try:
        summ = json.loads((Path(job["artifacts"]["derived"]) / "summary.json").read_text(encoding="utf-8"))["counts"]
        job["artifacts"]["derived_counts"] = {k: summ[k] for k in ("persons_included", "rows", "episodes") if k in summ}
    except Exception:
        pass
    return note(job, i18n.source_text(i18n.Msg("train_job.do_generating.done", ver=str(ver), counts=str(job['artifacts'].get('derived_counts')))), "training")


def do_training(job: dict, a) -> dict:
    """'Training' covers v3_score's selection (grid + head training). The output is the candidate file."""
    d = job["artifacts"].get("derived")
    rc, out = _run([PY, _script("v3_score"), "--derived", d], timeout=7200)
    if rc != 0:
        return fail(job, "training", i18n.source_text(i18n.Msg("train_job.do_training.failed", tail=str(out.strip()[-300:]))), rc)
    job["artifacts"]["candidate"] = str(Path(d) / "candidate_clip.json")
    job["artifacts"]["report_validation"] = str(Path(d) / "report_validation.json")
    # **register** the training output (cosine head) **as a model card** — it has to enter the library through the same path as other models
    # so the list, detail and license gates apply as they are. A registration failure does not fail the training.
    head = Path(d) / "candidate_head.json"
    if head.exists():
        try:
            import candidate_card
            card = candidate_card.card_from_candidate(json.loads(head.read_text(encoding="utf-8")),
                                                      job["spec"].get("target_state") or "riding")
            import model_registry as _R
            _R.save_merged(card)                              # even re-registering the same head clears the promotion record
            job["artifacts"]["head_card"] = card["card_id"]
            job["artifacts"]["head_card_limits"] = card["known_limits"]
        except Exception as e:                                # noqa: BLE001
            job["artifacts"]["head_card_error"] = f"{type(e).__name__}: {e}"
    line = next((l for l in out.splitlines() if l.startswith("validation clip_best")), "")
    return note(job, i18n.source_text(i18n.Msg("train_job.do_training.done", line=str(line[:200])))
                     + (i18n.source_text(i18n.Msg("train_job.do_training.head_card", card=str(job['artifacts']['head_card'])))
                        if job["artifacts"].get("head_card") else ""), "scoring")


def do_scoring(job: dict, a) -> dict:
    """Frame replay evaluation + offline-evaluation gate verdict (against the geometric baseline)"""
    d, sid = job["artifacts"].get("derived"), job["artifacts"].get("session_id")
    cand = job["artifacts"].get("candidate")
    cand_bytes = Path(cand).read_bytes()
    cand_id = json.loads(cand_bytes.decode("utf-8"))["candidate_id"]
    cand_sha = hashlib.sha256(cand_bytes).hexdigest()[:16]
    th = truth_hash(sid); job["artifacts"]["truth_hash"] = th; job["artifacts"]["candidate_sha"] = cand_sha
    outp = Path(d) / f"replay_job_{job['job_id']}.json"       # no guessing by file-name order — the output path of this run is specified
    if outp.exists():
        outp.unlink()
    rc, out = _run([PY, _script("v3_replay_eval"), "--session-dir", str(DATASET / "sessions" / sid),
                    "--candidate", cand, "--out", str(outp)], timeout=7200)
    if rc != 0:
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.failed", tail=str(out.strip()[-300:]))), rc)
    g = job["spec"]["gate"]; verdict = {"ok": None}
    if not outp.exists():
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.no_report", path=str(outp))))
    r = json.loads(outp.read_text(encoding="utf-8"))
    if hashlib.sha256(Path(cand).read_bytes()).hexdigest()[:16] != cand_sha:
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.candidate_changed")))
    bad = ([] if r.get("candidate_id") == cand_id else [i18n.source_text(i18n.Msg("train_job.do_scoring.other_candidate", got=str(r.get('candidate_id')), want=str(cand_id)))]) + \
          ([] if r.get("session") == sid else [i18n.source_text(i18n.Msg("train_job.do_scoring.other_session", got=str(r.get('session')), want=str(sid)))]) + \
          ([] if not (r.get("combine") or {}).get("simulation") else [i18n.source_text(i18n.Msg("train_job.do_scoring.simulation"))])
    if bad:
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.unusable_report")) + " · ".join(bad))
    rep0 = r.get("reproduces_original") or r.get("geometry_reproduces_original") or {}
    # the evaluation evidence must be 'present and passing' — a missing one also counts as a failure
    need = [k for k in ("basis", "orig", "matched", "pass") if rep0.get(k) is None]
    if need:
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.no_baseline_evidence", missing=', '.join(need))))
    if rep0.get("pass") is not True:
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.baseline_not_reproduced", matched=str(rep0.get('matched')),
                                                              orig=str(rep0.get('orig')), basis=str(rep0.get('basis')))))
    th_after = truth_hash(sid)                                 # if the ground truth changes during evaluation, that result does not pass the gate
    if th_after != th:
        return fail(job, "scoring", i18n.source_text(i18n.Msg("train_job.do_scoring.truth_changed", before=str(th), after=str(th_after))))
    job["artifacts"]["replay_report"] = str(outp)
    if outp.exists():
        geo, cd = r.get("geometry") or {}, r.get("candidate") or {}
        fp0, fp1 = geo.get("rider_near_fp"), cd.get("rider_near_fp")
        verdict = {"candidate_id": cand_id, "session": sid, "truth_hash": th, "policy": r.get("policy"),
                   "reproduces_original": {k: rep0.get(k) for k in ("basis", "orig", "matched", "pass")},
                   "candidate_sha": cand_sha, "split_plan_sha": job["artifacts"].get("split_plan_sha"),
                   "match_tiers": cd.get("match_tiers"), **gate_g1(geo, cd, g)}
    job["artifacts"]["gate_g1"] = verdict
    st = verdict.get("state")
    if st == "pass":
        return note(job, i18n.source_text(i18n.Msg("train_job.do_scoring.passed", fp_before=str(verdict['fp_before']), fp_after=str(verdict['fp_after']),
                                                   hit_before=str(verdict['near_hit_before']), hit_after=str(verdict['near_hit_after']),
                                                   episodes=str(verdict['near_episodes']))), "candidate_ready")
    if st == "insufficient":                                   # neither pass nor fail — tell the human exactly that
        job["artifacts"]["hold"] = hold_from(verdict, job)
        return note(job, i18n.source_text(i18n.Msg("train_job.do_scoring.insufficient")) + " · ".join(verdict["reasons"])
                         + " | " + job["artifacts"]["hold"]["note"], "review_pending")
    job["artifacts"]["hold"] = {**hold_from(verdict, job), "gate_state": "fail"}
    return note(job, i18n.source_text(i18n.Msg("train_job.do_scoring.not_passed")) + " · ".join(verdict["reasons"])
                     + i18n.source_text(i18n.Msg("train_job.do_scoring.candidate_kept")), "review_pending")


def do_candidate_ready(job: dict, a) -> dict:
    """Human wait — approval. Moves to the attach stage only after an approval is recorded with --approve-as."""
    if not a.approve_as:
        return note(job, i18n.source_text(i18n.Msg("train_job.do_candidate_ready.waiting")))
    g = job["artifacts"].get("gate_g1") or {}                  # re-check that what is approved is the very candidate and ground truth that passed the gate
    now_c = hashlib.sha256(Path(job["artifacts"]["candidate"]).read_bytes()).hexdigest()[:16]
    now_t = truth_hash(job["artifacts"].get("session_id") or "")
    drift = {k: (v, n) for k, v, n in (("candidate_sha", g.get("candidate_sha"), now_c), ("truth_hash", g.get("truth_hash"), now_t)) if v and v != n}
    if drift:
        return fail(job, "candidate_ready", i18n.source_text(i18n.Msg("train_job.do_candidate_ready.drift", drift=str(drift))))
    rc, out = _run([PY, _script("v3_score"), "--approve", job["artifacts"]["candidate"], "--approved-by", a.approve_as], timeout=600)
    if rc != 0:
        return note(job, i18n.source_text(i18n.Msg("train_job.do_candidate_ready.record_failed", tail=str(out.strip()[-200:]))), "candidate_ready")
    return note(job, i18n.source_text(i18n.Msg("train_job.do_candidate_ready.recorded", by=str(a.approve_as))), "attached")


def do_attached(job: dict, a) -> dict:
    """Attach to the query npz (approved candidates only). The runner is restarted by the ops web `POST /api/search/aux` or by a person."""
    if a.no_edge:
        return note(job, i18n.source_text(i18n.Msg("train_job.do_attached.sample_skip")), "monitoring")
    npz = HERE / "queries" / f"query_{job['spec']['query_id']}.npz"
    rc, out = _run([PY, _script("attach_aux"), "--npz", str(npz), "--candidate", job["artifacts"]["candidate"], "--push", a.host], timeout=1200)
    if rc != 0:
        return note(job, i18n.source_text(i18n.Msg("train_job.do_attached.failed", tail=str(out.strip()[-300:]))), "candidate_ready")
    return note(job, i18n.source_text(i18n.Msg("train_job.do_attached.done", first=str(out.strip().splitlines()[0][:200]))), "monitoring")


STEP = {"requested": do_collecting, "collecting": do_pulled, "pulled": do_review, "review_pending": do_review,
        "generating": do_generating, "training": do_training, "scoring": do_scoring,
        "candidate_ready": do_candidate_ready, "attached": do_attached}


# stages that must not run twice through a retry → the side effect, as a sentence (rendered in the language of the message it is put into)
ONCE_ONLY = {"requested": i18n.Msg("train_job.top.once_collect"), "candidate_ready": i18n.Msg("train_job.top.once_approval"),
             "attached": i18n.Msg("train_job.top.once_attach")}


def advance(job_id: str, a) -> dict:
    job = load(job_id)
    if job["state"] == "failed":
        # a failure records the reason, the previous state and the attempt number, then goes back to that state to retry
        if not getattr(a, "retry", False):
            f = job.get("failure") or {}
            raise SystemExit(i18n.t("train_job.advance.failed_state", error=str(f.get('error', '?')[:200]), stage=str(f.get('failed_from')),
                                    attempts=str(f.get('attempts', 1))))
        back = (job.get("failure") or {}).get("failed_from")
        if not back:
            raise SystemExit(i18n.t("train_job.advance.no_back_stage"))
        if back in ONCE_ONLY and not getattr(a, "force", False):
            raise SystemExit(i18n.t("train_job.advance.once_only", back=str(back), what=str(ONCE_ONLY[back])))
        prev = job.get("failure") or {}
        job.setdefault("failure_history", []).append(prev)     # a resolved failure is moved to the history and the current failure is cleared
        job["failure"] = None
        job = note(job, i18n.source_text(i18n.Msg("train_job.advance.retry_note", back=str(back), error=str(prev.get('error', '')[:120]),
                                                  attempt=str(int(prev.get('attempts') or 1) + 1))), back)
    if job["state"] in TERMINAL and job["state"] != "monitoring":
        raise SystemExit(i18n.t("train_job.advance.ended", state=str(job['state'])))
    fn = STEP.get(job["state"])
    if not fn:
        raise SystemExit(i18n.t("train_job.advance.no_step", state=str(job['state'])))
    before = job["state"]
    try:
        job = fn(job, a)
    except StaleJob as e:
        raise SystemExit(i18n.t("train_job.advance.stale", error=str(e)))
    except Exception as e:                                   # exceptions are recorded in the job file too
        job = load(job_id)                                   # record on top of the current state instead of the dict the executor held
        if job["state"] == "cancelled":
            raise SystemExit(i18n.t("train_job.advance.cancelled", etype=str(type(e).__name__), error=str(e)))
        fail(job, before, f"{type(e).__name__}: {e}")
        raise SystemExit(i18n.t("train_job.advance.failed", job_id=str(job_id), before=str(before), etype=str(type(e).__name__), error=str(e)))
    print(f"[{job_id}] {before} → {job['state']}: {job['history'][-1]['msg'][:220]}")
    return job


def self_test():
    """One lap of the state machine with stand-in executors — checks only file I/O and transitions (0 device/model calls)"""
    import json as _fx_json
    from pathlib import Path as _FxPath
    KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
    missing = [f"{k} → {v}" for k, v in SCRIPTS.items() if not v.exists()]   # catches path typos without a device
    assert not missing, "auxiliary script paths missing: " + "; ".join(missing)
    import tempfile
    global HOME, JOBS, DATASET
    td = Path(tempfile.mkdtemp(prefix="trainjob_")); HOME, JOBS, DATASET = td, td / "jobs", td / "ds"
    _bad = []
    def chk(name, got, want):
        if got != want: _bad.append(name); print(f"  FAIL {name}: {got} != {want}")
        else: print(f"  ok   {name}: {got}")
    (DATASET / "labels").mkdir(parents=True); (DATASET / "pairs").mkdir()
    ns = argparse.Namespace(query="q", target_state="riding", source_id="src", camera="cam1", collect_min=1, labels=2, pairs=1,
                            relabel_step=20, split_plan=None, test_sources=None, gate_fp_drop=0.5, gate_recall_drop=5.0, force=False)
    job = new_job(ns)
    a = argparse.Namespace(no_edge=True, yes=False, session=None, pulled=False, host="h", wake_url="w", monitor_url="m",
                           riding_aux="auto", approve_as=None)
    for expect in ("collecting", "pulled", "review_pending"):
        job = advance(job["job_id"], a); assert job["state"] == expect, (job["state"], expect)
    # without labels it stays waiting for review
    job["artifacts"]["session_id"] = "S"; save(job)
    (DATASET / "labels" / "S.jsonl").write_text("", encoding="utf-8"); (DATASET / "pairs" / "S.jsonl").write_text("", encoding="utf-8")
    job = advance(job["job_id"], a); assert job["state"] == "review_pending", job["state"]
    assert job["artifacts"]["review"]["confirmed"] == 0
    # once the target is met it moves on to generation
    rows = [{"annotation_segment_id": "t1@1", "label": "rider", "sub_tags": [], "review_status": "ok"},
            {"annotation_segment_id": "t2@2", "label": "not_riding", "sub_tags": [], "review_status": "ok"},
            {"annotation_segment_id": "t3@3", "label": "rider", "sub_tags": [], "review_status": "hold"},        # excluded from training
            {"annotation_segment_id": "t4@4", "label": "not_riding", "sub_tags": []},                            # no status → needs normalization, excluded
            {"annotation_segment_id": "t5@5", "label": "not_riding", "sub_tags": ["out_of_scope"],               # out of scope (occupants inside cars, etc.) → not used by the generator
             "review_status": "ok"}]
    (DATASET / "labels" / "S.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (DATASET / "pairs" / "S.jsonl").write_text("".join(json.dumps(e) + "\n" for e in (
        {"episode_id": "e", "person_segment_id": "t2@2", "truth": "near"},
        {"episode_id": "e5", "person_segment_id": "t5@5", "truth": "near"})), encoding="utf-8")
    job = advance(job["job_id"], a); assert job["state"] == "generating", job["state"]
    # while on hold with the ground truth and plan unchanged, it does not go back to generation even past the target
    job["state"] = "review_pending"; job["artifacts"]["hold"] = hold_from(
        {"reason_codes": ["baseline_fp_short"], "reasons": ["x"]}, {"artifacts": {"truth_hash": truth_hash("S"), "split_plan_sha": None}})
    save(job); job = advance(job["job_id"], a)
    assert job["state"] == "review_pending" and KO["self_test.2"] in job["history"][-1]["msg"], job["history"][-1]
    with (DATASET / "labels" / "S.jsonl").open("a", encoding="utf-8") as fh:            # even if the ground truth changes…
        fh.write(json.dumps({"annotation_segment_id": "t6@6", "label": "rider", "sub_tags": [], "review_status": "ok"}) + "\n")
    job = advance(job["job_id"], a)                                                       # …it stays on hold while a needs-data reason remains
    assert job["state"] == "review_pending" and KO["self_test.3"] in job["history"][-1]["msg"], job["history"][-1]
    job["artifacts"]["hold"] = hold_from({"reason_codes": ["unlabeled_reports"], "reasons": ["x"]},               # if only label-resolvable reasons remain
                                         {"artifacts": {"truth_hash": "stale", "split_plan_sha": None}}); save(job)
    job = advance(job["job_id"], a); assert job["state"] == "generating" and "hold_released" in job["artifacts"], job["state"]
    assert job["artifacts"]["hold_history"][-1]["released_by"] == "inputs_changed", job["artifacts"]["hold_history"]
    print("  ok   hold: the same inputs block the loop, a remaining needs-data reason keeps the hold even when the ground truth changes, label-only reasons resume when the ground truth changes")
    # a forced release with --yes moves the hold to the history and records who and why
    job["state"] = "review_pending"; job["artifacts"]["hold"] = hold_from({"reason_codes": ["baseline_fp_short"], "reasons": ["x"]},
                                                                            {"artifacts": {"truth_hash": truth_hash("S"), "split_plan_sha": None}}); save(job)
    job = advance(job["job_id"], argparse.Namespace(**{**vars(a), "yes": True, "yes_reason": KO["self_test.4"]}))
    hh = job["artifacts"]["hold_history"][-1]
    assert "hold" not in job["artifacts"] and hh["released_by"] == "advance --yes" and hh["reason"] == KO["self_test.5"] and hh["was"]["reason_codes"] == ["baseline_fp_short"], hh
    print("  ok   a forced release with --yes leaves the reason, who released it and the original hold in hold_history")
    job["state"] = "generating"; save(job)
    (DATASET / "labels" / "S.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")   # the tally below is based on the original 4 rows
    p = review_progress(job)
    # 4 judged (of 5 labels) but only 2 usable for training — hold and no-status are left out of confirmed
    assert p["judged"] == 4 and p["confirmed"] == 2 and p["pairs_near_pedestrian"] == 1, p
    assert p["excluded"] == {"hold": 1, "schema_normalize_needed": 1}, p["excluded"]
    # a generator-excluded tag (out_of_scope) is left out of confirmed and out of that person's near relations — only 1 of the 2 near ground truths counts
    assert p["labels_total"] == 5 and p["pairs_near_judged"] == 1, p
    assert DATASET_DROP_TAGS >= {"out_of_scope", "transition", "identity_mixed", "multi_person"}, DATASET_DROP_TAGS
    # check the human-wait points
    job["state"] = "candidate_ready"; job["artifacts"]["candidate"] = "c.json"; save(job)
    job = advance(job["job_id"], a); assert job["state"] == "candidate_ready", "must not move on without approval"
    # ── regression checks ──────────────────────────────────────────────────────────────────
    # a cancel is not overwritten by a late executor
    stale = load(job["job_id"])                                # the dict the executor read earlier
    cancelled = note(load(job["job_id"]), KO["self_test.7"], "cancelled")
    stale["state"] = "scoring"
    try:
        save(stale); raise AssertionError("overwrote the cancellation")
    except StaleJob:
        pass
    assert load(job["job_id"])["state"] == "cancelled", load(job["job_id"])["state"]
    assert any(h["msg"] == KO["self_test.9"] for h in load(job["job_id"])["history"]), "the cancellation history is gone"
    # race where a cancel cuts in between the rev check and the write — must be handled inside the lock
    j5 = new_job(argparse.Namespace(**{**ns.__dict__, "force": True}))
    worker = load(j5["job_id"])                                # the dict the executor read beforehand
    started, released = threading.Event(), threading.Event()
    err = []
    def cancel_thread():
        started.wait()
        try:
            update(j5["job_id"], lambda job: note_only(job, KO["self_test.cancel_thread.1"], "cancelled"))
        except Exception as e:                                  # noqa: BLE001
            err.append(e)
        released.set()
    t = threading.Thread(target=cancel_thread); t.start()
    started.set(); released.wait()                              # let the cancel complete first, then try the late save
    t.join()
    worker["state"] = "scoring"
    try:
        note(worker, "late training complete"); raise AssertionError("overwrote the cancellation")
    except StaleJob:
        pass
    fin = load(j5["job_id"])
    assert fin["state"] == "cancelled" and not err, (fin["state"], err)
    assert any(h["msg"] == KO["self_test.12"] for h in fin["history"]), "the cancellation history is gone"
    # a non-zero exit also records a failure and is recovered with --retry
    j6 = new_job(argparse.Namespace(**{**ns.__dict__, "force": True}))
    j6 = update(j6["job_id"], lambda job: note_only(job, KO["self_test.14"], "training"))
    real_run = globals()["_run"]
    globals()["_run"] = lambda cmd, timeout=3600: (1, "fixture training failed")
    try:
        advance(j6["job_id"], a)
        f6 = load(j6["job_id"])
        assert f6["state"] == "failed", f6["state"]
        assert (f6.get("failure") or {}).get("failed_from") == "training" and f6["failure"]["exit_code"] == 1, f6.get("failure")
        a.retry = True
        try:
            advance(j6["job_id"], a)                            # go back and retry (the record continues even if it fails again)
        except SystemExit:
            pass
        f6 = load(j6["job_id"])
        assert f6["failure_history"] and f6["failure"]["attempts"] == 2, (f6.get("failure"), f6.get("failure_history"))
    finally:
        globals()["_run"] = real_run; a.retry = False
    # three-valued gate — a lack of samples does not leak into a 'pass'
    G = {"fp_drop": 0.5, "recall_drop": 5.0, "min_fp_baseline": 10, "min_rider_minutes": 15.0,
         "min_near_episodes": 20, "max_near_lost": 0, "max_unknown_ratio": 0.5}
    full = {"rider_near_fp": 22, "rider_labeled_minutes": 16.6, "pedestrian_near_recall": 0.16,
            "pedestrian_near_hit": 3, "pedestrian_near_episodes": 25, "events": 80, "by_category": {"rider_near_fp": 22}}
    good = {**full, "rider_near_fp": 4, "pedestrian_near_hit": 4, "pedestrian_near_recall": 0.20,
            "by_category": {"rider_near_fp": 4}, "ambiguous_label": 0}
    v = gate_g1(full, good, G)
    chk("enough samples + criteria met → pass", (v["state"], v["ok"]), ("pass", True))
    # with a small baseline sample, as at night, meeting -50% is not a pass (a hole that really existed)
    small = {**full, "rider_near_fp": 2, "rider_labeled_minutes": 0.4, "pedestrian_near_episodes": 0, "pedestrian_near_hit": 0}
    v = gate_g1(small, {**good, "rider_near_fp": 1, "pedestrian_near_hit": 0, "pedestrian_near_episodes": 0}, G)
    chk("too few samples → insufficient evaluation", (v["state"], v["ok"]), ("insufficient", None))
    chk("a zero denominator is not read as recall 0", any("N/A" in w for w in v["reasons"]), True)
    # below the criteria is a fail
    v = gate_g1(full, {**good, "rider_near_fp": 20}, G)
    chk("not enough reduction → fail", (v["state"], v["ok"]), ("fail", False))
    # losing ground-truth near cases is a fail
    v = gate_g1(full, {**good, "pedestrian_near_hit": 1}, G)
    chk("loss of a correct near → fail", (v["state"], any(KO["self_test.20"] in w for w in v["reasons"])), ("fail", True))
    # if unknown is the majority, no verdict
    v = gate_g1(full, {**good, "events": 72, "by_category": {"person_unknown": 56, "rider_near_fp": 4}}, G)
    chk("unknown in the majority → insufficient evaluation", v["state"], "insufficient")
    # unlabeled and ambiguous reports also make a verdict impossible
    v = gate_g1(full, {**good, "by_category": {"unlabeled_person": 3}}, G)
    chk("a report without labels → insufficient evaluation", v["state"], "insufficient")
    chk("three gate states", sorted(GATE_STATES), ["fail", "insufficient", "pass"])
    # query check of a pulled session: the npz name and the spec id are two names of the same query
    sp = {"query_id": "pedestrian_near_vehicle_aux", "query_spec_id": "pedestrian_near_vehicle"}
    chk("query match: spec id matches", _same_query(sp, "pedestrian_near_vehicle", None), True)
    chk("query match: npz name matches (a job without a recorded spec id)", _same_query({"query_id": "pedestrian_near_vehicle_aux"}, "pedestrian_near_vehicle", "query_pedestrian_near_vehicle_aux.npz"), True)
    chk("query match: another query is refused", _same_query(sp, "blue_bus_search", "query_blue_bus_search.npz"), False)
    # an old job (a spec without the evaluable-condition keys) does not die either, and discloses that defaults were applied
    v = gate_g1(full, good, {"fp_drop": 0.5, "recall_drop": 5.0})
    chk("an old spec gate decides without KeyError", v["state"] in GATE_STATES, True)
    chk("that defaults were applied is disclosed", len(v["gate_defaults_applied"]) == 5 and any(KO["self_test.29"] in d for d in v["disclosures"]), True)
    chk("no defaults applied when every key is there", gate_g1(full, good, G)["gate_defaults_applied"], [])
    # reason codes · whether labels resolve them · resume conditions
    vi = gate_g1(small, {**good, "rider_near_fp": 1, "pedestrian_near_hit": 0, "pedestrian_near_episodes": 0}, G)
    hj = {"artifacts": {"truth_hash": "t0", "split_plan_sha": "p0", "candidate_sha": "c0"}}
    h = hold_from(vi, hj)
    chk("a reason code is attached", "baseline_fp_short" in h["reason_codes"] and "near_episodes_short" in h["reason_codes"], True)
    chk("a reason that needs the data replaced cannot resume by labels", h["resumable_by_labeling"], False)
    vl = gate_g1(full, {**good, "by_category": {"unlabeled_person": 3}}, G)
    chk("when only labels are short it can resume by labels", hold_from(vl, hj)["resumable_by_labeling"], True)
    # even with criteria relaxed by the user, the accepted limitations stay in the pass result
    Guser = {**G, "min_near_episodes": 15, "max_unknown_ratio": 0.8}
    v = gate_g1(full, {**good, "pedestrian_near_episodes": 19, "events": 72,
                       "by_category": {"person_unknown": 56, "rider_near_fp": 4}}, Guser)
    chk("passes under the relaxed criteria", (v["state"], v["ok"]), ("pass", True))
    chk("the accepted limits are disclosed", len(v["disclosures"]) >= 2, True)
    chk("the pass wording mentions the acceptance", KO["self_test.37"] in v.get("meaning", ""), True)
    chk("the reference values are not used in the decision", v["reference"]["max_unknown_ratio"] != Guser["max_unknown_ratio"], True)
    # even when relaxed, if there really are no samples, still no verdict
    v = gate_g1(small, {**good, "rider_near_fp": 1, "pedestrian_near_hit": 0, "pedestrian_near_episodes": 0}, Guser)
    chk("zero samples is insufficient evaluation even when relaxed", v["state"], "insufficient")
    # job IDs do not collide even when created in the same second, and the first creation does not replace an existing file
    n_before = len(list(JOBS.glob("*.json")))
    ns.force = True; j2 = new_job(ns); j3 = new_job(ns)
    assert j2["job_id"] != j3["job_id"], (j2["job_id"], j3["job_id"])
    assert len(list(JOBS.glob("*.json"))) == n_before + 2, [f.name for f in JOBS.glob("*.json")]
    j_eval = new_job(argparse.Namespace(**{**vars(ns), "role": "eval"})); assert j_eval["spec"]["role"] == "eval" and j2["spec"]["role"] == "train", (j_eval["spec"].get("role"), j2["spec"].get("role"))
    print("  ok   the eval role stays in the job spec")
    # an exception stays in the job file, and --retry recovers from the previous stage
    def boom(job, a): raise TimeoutError(KO["self_test.boom.1"])
    STEP["training"] = boom
    j4 = new_job(ns); j4["state"] = "training"; save(j4)
    try:
        advance(j4["job_id"], a); raise AssertionError("the exception was silently swallowed")
    except SystemExit:
        pass
    f = load(j4["job_id"]); assert f["state"] == "failed" and f["failure"]["failed_from"] == "training", f.get("failure")
    assert "TimeoutError" in f["failure"]["error"] and f["failure"]["attempts"] == 1, f["failure"]
    try:
        advance(j4["job_id"], a); raise AssertionError("retried without --retry")
    except SystemExit as e:
        assert "--retry" in str(e), str(e)
    STEP["training"] = do_training                             # after going back, start again from training
    a.retry = True
    try:
        advance(j4["job_id"], a)
    except SystemExit:
        pass
    assert load(j4["job_id"])["history"][-2]["state"] == "training", "did not restore the previous stage"
    a.retry = False
    # a pinned test source cannot be put into a job
    (DATASET / "manifest.json").write_text(json.dumps({"sessions": [                # the real manifest shape
        {"session_id": "S9", "source_id": "testS", "split": "test", "pinned": True},
        {"session_id": "S8", "source_id": "pinnedDev", "split": "train", "pinned": True}]}), encoding="utf-8")  # pinned but for development → allowed
    ns.source_id = "testS"
    try:
        new_job(ns); raise AssertionError("a test original got through")
    except SystemExit as e:
        assert "test" in str(e), str(e)
    ns.source_id = "src"
    try:
        guard_not_test(session_id="S9"); raise AssertionError("a test session got through")
    except SystemExit:
        pass
    guard_not_test(source_id="pinnedDev")   # pinned entries that are not test are not blocked (data the user designated for development, like kl1)
    assert not _bad, f"{len(_bad)} failed: {_bad}"
    print("self-test ok:", {"job": job["job_id"], "states": [h["state"] for h in job["history"]][:8], "review": p,
                            KO["self_test.47"]: [KO["self_test.48"], KO["self_test.49"], KO["self_test.50"], KO["self_test.51"],
                                   KO["self_test.52"], KO["self_test.53"], KO["self_test.54"], KO["self_test.55"]]})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--self-test", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    n = sub.add_parser("new"); n.add_argument("--query", required=True); n.add_argument("--target-state", default="riding")
    n.add_argument("--source-id", required=True); n.add_argument("--camera", default="cam1")
    n.add_argument("--role", choices=["train", "eval"], default="train",
                   help="train = use the collected session as training material and evaluate the gate on its own session · eval = evaluation only (left out of the training dataset, gate replay only)")
    n.add_argument("--collect-min", type=int, default=25, help="collection target time (minutes)")
    n.add_argument("--labels", type=int, default=40, help="review target: number of confirmed labels (a proposal)")
    n.add_argument("--pairs", type=int, default=30, help="review target: number of ground-truth near pedestrian relations")
    n.add_argument("--relabel-step", type=int, default=20, help="regenerate·rescore every time the labels grow by this much (for the record)")
    n.add_argument("--split-plan", default=None); n.add_argument("--test-sources", default=None)
    n.add_argument("--gate-fp-drop", type=float, default=0.5, help="offline-evaluation gate: minimum drop in rider-near false positives (0.5=50%%)")
    n.add_argument("--gate-recall-drop", type=float, default=5.0, help="offline-evaluation gate: maximum drop in near-pedestrian recall (%%p)")
    n.add_argument("--gate-min-fp", type=int, default=10, help="evaluable condition: minimum number of baseline rider-near false positives (below it: 'insufficient for evaluation')")
    n.add_argument("--gate-min-rider-min", type=float, default=15.0, help="evaluable condition: minimum rider label time (minutes)")
    n.add_argument("--gate-min-near", type=int, default=15,
                   help="evaluable condition: minimum number of ground-truth near episodes (the recall denominator)")
    n.add_argument("--gate-max-near-lost", type=int, default=0, help="maximum number of ground-truth near episodes that may be lost compared with the baseline")
    n.add_argument("--gate-max-unknown", type=float, default=0.8,
                   help="evaluable condition: maximum unknown ratio of the reports used for evaluation "
                        "(above the reference value 0.5 it is disclosed in disclosures even on a pass)")
    n.add_argument("--force", action="store_true")
    v = sub.add_parser("advance"); v.add_argument("job_id"); v.add_argument("--yes", action="store_true", help="skip the human wait (review target) · force-release a hold (kept in the history)")
    v.add_argument("--yes-reason", default=None, help="reason for releasing a hold with --yes (recorded in hold_history)")
    v.add_argument("--no-edge", action="store_true", help="skip the device stages (for design and regression runs)")
    v.add_argument("--session", default=None, help="use an already collected session id"); v.add_argument("--pulled", action="store_true")
    v.add_argument("--approve-as", default=None, help="record the approver (required to move on to the attach stage)")
    v.add_argument("--host", default=os.environ.get("EFANTAS_JETSON", "local"))
    v.add_argument("--wake-url", default=os.environ.get("EFANTAS_WAKE_URL", "http://127.0.0.1:8790/event"))
    v.add_argument("--monitor-url", default=os.environ.get("EFANTAS_MONITOR_URL", "http://127.0.0.1:8790/monitor/frame")); v.add_argument("--riding-aux", default="auto")
    v.add_argument("--retry", action="store_true", help="retry a failed job from the recorded previous stage (`advance <id> --retry`)")
    v.add_argument("--force", action="store_true", help="allow retrying stages whose side effects would happen twice (collect·approve·attach) — only after checking the outputs")
    s = sub.add_parser("status"); s.add_argument("job_id", nargs="?")
    c = sub.add_parser("cancel"); c.add_argument("job_id")
    a = ap.parse_args()
    if a.self_test:
        self_test(); return
    if getattr(a, "job_id", None) and a.cmd != "status":
        try:
            load(a.job_id)
        except FileNotFoundError as e:
            raise SystemExit(str(e))
    if a.cmd == "new":
        j = new_job(a); print(f"job created: {j['job_id']} ({j['state']}) → {JOBS / (j['job_id'] + '.json')}")
    elif a.cmd == "advance":
        advance(a.job_id, a)
    elif a.cmd == "cancel":
        update(a.job_id, lambda j: note_only(j, i18n.source_text(i18n.Msg("train_job.main.cancelled_note")), "cancelled")); print("cancelled:", a.job_id)
    elif a.cmd == "status":
        if a.job_id:
            print(json.dumps(load(a.job_id), ensure_ascii=False, indent=1))
        else:
            for p in sorted(JOBS.glob("*.json")):
                j = json.loads(p.read_text(encoding="utf-8"))
                print(f"{j['job_id']}  {j['state']:<16} {j['spec']['query_id']}/{j['spec']['source_id']}  {j['history'][-1]['msg'][:80] if j.get('history') else ''}")
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
