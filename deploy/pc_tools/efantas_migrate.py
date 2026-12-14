#!/usr/bin/env python3
"""efantas_migrate.py — migrates server state between installs (versions): plan → apply.

    python3 efantas_migrate.py --from <old Project_Efantas> --to <new Project_Efantas>
                               [--data-from <old EFANTAS_HOME> --data-to <new EFANTAS_HOME>]
                               [--models link|copy|skip] [--overwrite] [--apply] [--json]

**Plan only by default** — without --apply nothing is written. **Nothing is overwritten** — files already at the destination are skipped (only --overwrite changes that).
The old install is not touched (read only). Stopping and switching services is the installer's job — this tool only moves files.

What is moved (things that live inside the server source copy and disappear when the version changes):
  registry/cards/*.json          registered model cards
  registry/deployments/*.json    PC-side deploy records (if missing, a new server restores them from the device manifest, but the rollback history exists only here)
  registry/eval/**               accuracy evidence
  pc_tools/queries/*             compiled queries
  pc_tools/models/**             export artifacts (ONNX etc., large) — hard links by default (zero space on the same file system), copies if that fails
Data root (only when --data-from/--data-to are given): runs/ feedback/ domains/ artifacts/ datasets/ workflows/ ops/ jobs/
  — if an absolute path inside a card points at the old data root (local artifact cards), it is rewritten to the new path.
Not moved: LLM keys (per-user ~/.config/efantas/llm.env — every version reads the same file; keys in a source folder's .env go through POST /api/llm/credentials/import),
  the device's engines and runtime (they stay on the device), service units and the venv (the installer's job).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from tasks import i18n  # standard-library-only sentence machinery (deploy/pc_tools/tasks) — this script's folder is on sys.path

SOURCE_ITEMS = [  # (kind, relative path, glob, per-file action)
    ("cards", "deploy/pc_tools/registry/cards", "*.json", "copy"),
    ("deployments", "deploy/pc_tools/registry/deployments", "*.json", "copy"),
    ("eval", "deploy/pc_tools/registry/eval", "**/*", "copy"),
    ("queries", "deploy/pc_tools/queries", "*", "copy"),
    ("models", "deploy/pc_tools/models", "**/*", "models"),
]
DATA_DIRS = ("runs", "feedback", "domains", "artifacts", "datasets", "workflows", "ops", "jobs")


def _is_repo(p: Path) -> bool:
    return (p / "deploy" / "ops_web" / "server.py").is_file()


def plan(src_root: Path, dst_root: Path, data_from: Path | None, data_to: Path | None,
         models: str = "link", overwrite: bool = False) -> dict:
    items, warn = [], []
    for kind, rel, pat, how in SOURCE_ITEMS:
        base = src_root / rel
        if not base.is_dir():
            continue
        for f in sorted(base.glob(pat)):
            if not f.is_file() or f.name.endswith((".tmp", ".lock")) or "__pycache__" in f.parts:
                continue
            d = dst_root / rel / f.relative_to(base)
            if how == "models" and models == "skip":
                action = "skip"
            elif d.exists() and not overwrite:
                action = "exists"
            else:
                action = ("link" if models == "link" else "copy") if how == "models" else "copy"
            items.append({"kind": kind, "src": str(f), "dst": str(d), "action": action, "bytes": f.stat().st_size})
    if data_from and data_to:
        for sub in DATA_DIRS:
            base = data_from / sub
            if not base.is_dir():
                continue
            for f in sorted(base.rglob("*")):
                if not f.is_file():
                    continue
                d = data_to / sub / f.relative_to(base)
                items.append({"kind": f"data:{sub}", "src": str(f), "dst": str(d), "bytes": f.stat().st_size,
                              "action": "exists" if (d.exists() and not overwrite) else "link"})
        kept = data_from / i18n.LANGUAGE_FILE                           # the server's kept language moves with its records — a data root that
        if kept.is_file():                                              # holds records but no language file is read as Korean (tasks/i18n)
            d = data_to / i18n.LANGUAGE_FILE
            items.append({"kind": "data:language", "src": str(kept), "dst": str(d), "bytes": kept.stat().st_size,
                          "action": "exists" if (d.exists() and not overwrite) else "copy"})
    for it in items:
        if it["kind"] == "cards" and data_from and data_to and it["action"] == "copy":
            try:
                if str(data_from) in Path(it["src"]).read_text(encoding="utf-8"):
                    it["rewrite"] = [str(data_from), str(data_to)]
            except OSError:
                pass
    if not any(i["kind"] == "deployments" for i in items):
        warn.append(i18n.t("efantas_migrate.plan.no_deployments"))
    by = {}
    for i in items:
        b = by.setdefault(i["kind"], {"files": 0, "bytes": 0, "to_write": 0})
        b["files"] += 1; b["bytes"] += i["bytes"]; b["to_write"] += i["action"] in ("copy", "link")
    return {"from": str(src_root), "to": str(dst_root), "data_from": str(data_from) if data_from else None,
            "data_to": str(data_to) if data_to else None, "models": models, "overwrite": overwrite,
            "summary": by, "warnings": warn, "items": items}


def apply(p: dict) -> dict:
    done = {"copied": 0, "linked": 0, "copied_instead_of_link": 0, "rewritten": 0, "errors": []}
    for it in p["items"]:
        if it["action"] not in ("copy", "link"):
            continue
        src, dst = Path(it["src"]), Path(it["dst"])
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".migrating")
            if tmp.exists():
                tmp.unlink()
            if it.get("rewrite"):
                a, b = it["rewrite"]
                tmp.write_text(src.read_text(encoding="utf-8").replace(a, b), encoding="utf-8"); done["rewritten"] += 1
            elif it["action"] == "link":
                try:
                    os.link(src, tmp); done["linked"] += 1
                except OSError:
                    shutil.copy2(src, tmp); done["copied_instead_of_link"] += 1
            else:
                shutil.copy2(src, tmp); done["copied"] += 1
            os.replace(tmp, dst)
        except OSError as e:
            done["errors"].append({"src": str(src), "error": f"{type(e).__name__}: {e}"})
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--data-from"); ap.add_argument("--data-to")
    ap.add_argument("--models", choices=("link", "copy", "skip"), default="link")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    src, dst = Path(a.src).expanduser().resolve(), Path(a.dst).expanduser().resolve()
    if src == dst:
        print("The paths are the same", file=sys.stderr); return 2
    if not _is_repo(src) or not _is_repo(dst):
        print("--from/--to must be Project_Efantas roots (containing deploy/ops_web/server.py)", file=sys.stderr); return 2
    df = Path(a.data_from).expanduser().resolve() if a.data_from else None
    dt = Path(a.data_to).expanduser().resolve() if a.data_to else None
    if bool(df) != bool(dt) or (df and df == dt):
        print("Give --data-from and --data-to together, using different paths", file=sys.stderr); return 2
    p = plan(src, dst, df, dt, a.models, a.overwrite)
    out = {k: v for k, v in p.items() if k != "items"}
    if a.apply:
        out["applied"] = apply(p)
    else:
        out["applied"] = None; out["note"] = i18n.t("efantas_migrate.main.plan_only")
    if a.json:
        print(json.dumps({**out, "items": p["items"] if not a.apply else None}, ensure_ascii=False))
    else:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return 1 if (a.apply and out["applied"]["errors"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
