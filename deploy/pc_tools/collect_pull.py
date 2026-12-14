"""
collect_pull.py — pull a Jetson collection session into a PC dataset folder and register it in the manifest.

  python3 collect_pull.py --latest --dataset ~/efantas_events/datasets/riding/v1 --split train --split-policy within_source_development --source-id vn1
  python3 collect_pull.py --session 20260906_213932_cam1 ...
  python3 collect_pull.py --list                      # list of sessions on the Jetson

manifest.json: task, label_schema_version, split_policy, sessions[{session_id, source_id, split, pinned, policy, counts}], created_at.
The same source_id is kept only in the same split (source_disjoint) — otherwise refused. test is kept separate from development sources.
"""
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path

from orchestrator import SSH_OPTS, JETSON_DIR, ssh
from tasks import i18n  # standard-library-only module (a CLI tool and a train_job subprocess: it speaks the source language)

REMOTE_COLLECT = f"{JETSON_DIR}/collect"
RESULT_MARK = "EFANTAS_COLLECT_RESULT "     # machine line (ASCII marker + JSON) that train_job reads — the human lines may be translated


def list_remote(host: str) -> list:
    out = ssh(host, f"ls -1 {REMOTE_COLLECT}/sessions 2>/dev/null || true")
    return [l.strip() for l in out.splitlines() if l.strip()]


_SESSION_ID = re.compile(r"[\w][\w.-]{0,120}")   # letters of any script (a camera named in Korean names its session)


def pull(host: str, session_id: str, dataset: Path) -> Path:
    if not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id) or ".." in session_id:
        raise SystemExit(i18n.t("collect_pull.pull.bad_session"))   # it becomes a local folder and a remote scp path
    dst = dataset / "sessions" / session_id
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["scp", *SSH_OPTS, "-q", "-r", f"{host}:{REMOTE_COLLECT}/sessions/{session_id}", str(dst.parent)], check=True, timeout=1800)
    return dst


def summarize(sd: Path) -> dict:
    sess = json.loads((sd / "session.json").read_text(encoding="utf-8"))
    lines = [json.loads(l) for l in (sd / "trace.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    ptracks, vtracks, pairs, events, judg, riding_ex = set(), set(), 0, 0, 0, 0
    cap_gaps = 0
    for ln in lines:
        for t in (ln.get("seen") or {}).get("persons", []): ptracks.add(t["track"])
        for t in (ln.get("seen") or {}).get("vehicles", []): vtracks.add(t["track"])
        rel = ln.get("rel") or {}
        pairs += len(rel.get("candidates") or []); riding_ex += len(rel.get("riding_excluded") or [])
        events += len(ln.get("events") or []); judg += len(ln.get("judgments") or [])
        cap_gaps += (ln.get("drops") or {}).get("capture_since_last", 0)
    crops = sum(1 for _ in (sd / "crops").glob("*.jpg")); embs = sum(1 for _ in (sd / "emb").glob("*.npz")); keys = sum(1 for _ in (sd / "keyframes").glob("*.jpg"))
    return {"frames_processed": len(lines), "capture_last": lines[-1]["capture_seq"] if lines else 0, "capture_gaps": cap_gaps,
            "person_tracks": len(ptracks), "vehicle_tracks": len(vtracks), "judgments": judg, "pair_candidates": pairs,
            "riding_excluded": riding_ex, "events": events, "crops": crops, "emb": embs, "keyframes": keys,
            "save_dropped": (sess.get("drops") or {}).get("save_queue_dropped"), "started_at": sess.get("started_at"), "ended_at": sess.get("ended_at"),
            "policy": sess.get("policy"), "query_id": (sess.get("query") or {}).get("query_id")}


def register(dataset: Path, session_id: str, source_id: str, split: str, split_policy: str, pinned: bool, counts: dict, task: str, force: bool = False, reassign: bool = False,
             allow_test_to_dev: str | None = None):
    mp = dataset / "manifest.json"
    man = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {
        "task": task, "label_schema_version": "1", "dataset_version": dataset.name, "split_policy": split_policy,
        "sessions": [], "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "notes": i18n.t("collect_pull.register.manifest_note")}
    if man.get("split_policy") and man["split_policy"] != split_policy and not force:
        raise SystemExit(i18n.t("collect_pull.register.policy_differs", dataset_policy=repr(man['split_policy']), call_policy=repr(split_policy)))
    for s in man["sessions"]:
        if s["session_id"] == session_id:
            # re-registering the same session only updates the summary. If source/split changes, refused unless it is an explicit move (--reassign); moves are recorded in the history
            if (s["source_id"], s["split"]) != (source_id, split):
                if not reassign:
                    raise SystemExit(i18n.t("collect_pull.register.already_assigned", session_id=str(session_id), source_id=str(s['source_id']), split=str(s['split'])))
                if (s["split"] == "test") != (split == "test"):
                    # moving test → development is forbidden in principle. Allowed only with an explicit decision via --allow-test-to-dev "reason", recording the reason in the history.
                    if not allow_test_to_dev or split == "test":
                        raise SystemExit(i18n.t("collect_pull.register.test_boundary", session_id=str(session_id)))
                man.setdefault("history", []).append({"session_id": session_id, "from": {"source_id": s["source_id"], "split": s["split"]}, "to": {"source_id": source_id, "split": split},
                                                      "at": time.strftime("%Y-%m-%d %H:%M:%S"), **({"test_to_dev_reason": allow_test_to_dev, "note": i18n.t("collect_pull.register.exposed_note")} if allow_test_to_dev else {})})
            continue
        same = s["source_id"] == source_id
        # mixing test ↔ development (train/validation) is blocked **in both directions** — regardless of registration order · call policy
        if same and ((split == "test") != (s["split"] == "test")):
            raise SystemExit(i18n.t("collect_pull.register.test_dev_shared", source_id=repr(source_id), split=str(s['split'])))
        if same and s["split"] != split and split_policy == "source_disjoint":
            raise SystemExit(i18n.t("collect_pull.register.source_disjoint", source_id=repr(source_id), split=str(s['split'])))
    man["sessions"] = [s for s in man["sessions"] if s["session_id"] != session_id]
    man["sessions"].append({"session_id": session_id, "source_id": source_id, "split": split, "split_policy": split_policy,
                            "pinned": bool(pinned), "counts": counts, "pulled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                            **({"policy_override": True} if man.get("split_policy") and man["split_policy"] != split_policy else {})})
    man["split"] = {k: sorted({s["session_id"] for s in man["sessions"] if s["split"] == k}) for k in ("train", "validation", "test")}
    mp.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return man


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("EFANTAS_JETSON", "local"), help="local or user@host (environment variable EFANTAS_JETSON)")
    ap.add_argument("--list", action="store_true"); ap.add_argument("--latest", action="store_true"); ap.add_argument("--session", default=None)
    ap.add_argument("--dataset", default=str(Path.home() / "efantas_events" / "datasets" / "riding" / "v1"))
    ap.add_argument("--task", default="riding")
    ap.add_argument("--split", choices=["train", "validation", "test", "pilot", "eval"], default="pilot",
                    help="eval = evaluation only — excluded from training, used only for gate replay")
    ap.add_argument("--split-policy", choices=["source_disjoint", "within_source_development"], default="within_source_development")
    ap.add_argument("--source-id", default=None, help="source video identifier (e.g. vn1, vn2, seoul1, shinjuku1)")
    ap.add_argument("--pinned", action="store_true", help="pin as an evaluation set (excluded from storage cleanup)")
    ap.add_argument("--no-register", action="store_true")
    ap.add_argument("--force", action="store_true", help="allow a call policy that differs from the dataset policy (recorded)")
    ap.add_argument("--reassign", action="store_true", help="explicit move that changes the source/split of the same session (test↔development moves are not allowed, recorded in the history)")
    ap.add_argument("--register-only", action="store_true", help="update only the manifest summary, without pulling")
    ap.add_argument("--allow-test-to-dev", default=None, metavar="REASON", help="allow a test session to move to development — provide the decision-record reason; it is retained in the history")
    a = ap.parse_args()
    sessions = list_remote(a.host)
    if a.list:
        print("\n".join(sessions) or i18n.t("collect_pull.main.none")); return     # train_job reads only the lines that start with a digit
    sid = a.session or (sorted(sessions)[-1] if sessions else None)
    if not sid:
        raise SystemExit(i18n.t("collect_pull.main.no_sessions"))
    ds = Path(a.dataset).expanduser()
    sd = (ds / "sessions" / sid) if a.register_only else pull(a.host, sid, ds)
    counts = summarize(sd)
    print(i18n.t("collect_pull.main.pulled", path=str(sd), summary=str(json.dumps(counts, ensure_ascii=False))))
    print(RESULT_MARK + json.dumps({"session_id": sd.name, "session_dir": str(sd), "counts": counts}, ensure_ascii=False))   # for train_job — the lines above are for people
    if not a.no_register and a.split != "pilot":
        if not a.source_id:
            raise SystemExit(i18n.t("collect_pull.main.source_id_required"))
        man = register(ds, sid, a.source_id, a.split, a.split_policy, a.pinned, counts, a.task, force=a.force, reassign=a.reassign, allow_test_to_dev=a.allow_test_to_dev)
        print(f"manifest: {ds / 'manifest.json'} | split {json.dumps({k: len(v) for k, v in man['split'].items()})}")


if __name__ == "__main__":
    main()
