#!/usr/bin/env python3
"""Public source check — checks whether this folder is the same as 'the source that was exported after passing the checks' (2026-10-10).

At the top of the public repository there is PUBLIC_SOURCE.json: a list recording the file list·SHA-256·source commit·check results at export time.
This tool compares that list with the current folder. It uses only the Python standard library (runs without installing anything).

  python3 deploy/pc_tools/public_source.py verify                  # same as the list? (missing·changed → failure; extra files are only reported)
  python3 deploy/pc_tools/public_source.py verify --exact          # also fails if there are files not in the list
  python3 deploy/pc_tools/public_source.py snapshot --out DIR      # copy only the listed files to a new folder (after checking) — the input for rebuilding the installer
  python3 deploy/pc_tools/public_source.py snapshot --out DIR --allow-modified    # also builds from a modified source (recorded as official=false in the result)
  python3 deploy/pc_tools/public_source.py info                    # summary of the list

This list is not a signature. It only tells whether the files are the same (integrity), not who made them — trust it only as far as you trust where you got the list (the official repository·release).
'Extra files' are counted from the tracked files in a git repository, otherwise from the whole folder (excluding .git·virtual environments·caches·.env).
Exit codes: 0 same · 1 different · 2 usage error (including no list).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

NAME = "PUBLIC_SOURCE.json"
KIND = "efantas-public-source"
SCHEMA = 1
ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", ".venv-desktop", "node_modules", ".pytest_cache", ".mypy_cache", ".ipynb_checkpoints"}
SKIP_FILES = {NAME, ".env"}


HERE = Path(__file__).resolve().parent
_PLACE = re.compile(r"\{([a-z_][a-z0-9_]*)\}")       # how tasks/i18n.py fills a sentence: one pass; a placeholder without a value stays as it is
_PROBE = "public_source.main.result"


def _listed_sha256(rel: str):
    """The SHA-256 the list records for one file — None without a readable list or without that entry."""
    if not (ROOT / NAME).is_file():                               # a pipe or a device is not read (load() refuses it too)
        return None
    try:
        m = json.loads((ROOT / NAME).read_text(encoding="utf-8"))
        return next((e.get("sha256") for e in m.get("files") or [] if isinstance(e, dict) and e.get("path") == rel), None)
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def _sentences():
    """The server's sentence machinery — tasks/i18n.py next to this tool, standard library only — read and run without importing it, so this tool leaves no
    __pycache__ in the public copy (the same approach as public_snapshot._public_source). Its texts come out in the server's language (Korean on a Korean
    system, English otherwise — tasks/i18n._default_language). None — and _Catalog stands in — when the file is not there (this tool copied on its own), when
    it differs from the list (the tool does not run a changed file of the folder it is checking; it reports it), when it does not run on this Python, or when
    it cannot render this tool's sentences (its language files are missing)."""
    mod = HERE / "tasks" / "i18n.py"
    if not mod.is_file() or any(p.exists() and not p.is_file() for p in (HERE / "i18n").glob("*.json")):   # a language file that is a pipe or a device is not read
        return None
    try:
        listed = _listed_sha256(mod.relative_to(ROOT).as_posix())
        if listed is not None and hashlib.sha256(mod.read_bytes()).hexdigest() != listed:
            return None
        m = types.ModuleType("_efantas_public_source_i18n")
        m.__file__ = str(mod)
        exec(compile(mod.read_bytes(), str(mod), "exec"), m.__dict__)  # noqa: S102
        return None if m.t(_PROBE) == _PROBE else _Machinery(m)
    except Exception:                                              # noqa: BLE001 — a broken machinery must not stop the check that reports it
        return None


SERVER_TAGS = ("ko", "en", "ja", "zh", "fr", "es", "ru", "ar")   # tasks/i18n.LANGS by their first subtag (a test keeps them equal)


def _korean_system() -> bool:
    """tasks/i18n._default_language without the machinery (this tool copied on its own): EFANTAS_LANG when it names a supported language — a Korean
    locale name (glibc's korean alias as it is spelled) or tag is Korean, any other supported language English (i18n.server_language) — else the
    first of LC_ALL, LC_MESSAGES and LANG that is set: Korean when it is Korean. (The data-root steps — the kept language, a data root with older
    records — need the machinery.)"""
    chosen = os.environ.get("EFANTAS_LANG", "").strip()
    if chosen in ("ko", "korean") or chosen.startswith(("ko_", "ko.", "ko@", "korean.")):
        return True
    parts = [p for p in re.split(r"[-_]", chosen.split(".", 1)[0].split("@", 1)[0].strip().lower()) if p]   # as i18n.normalize reads a tag
    first = parts[0] if parts else ""
    if first in SERVER_TAGS:
        return first == "ko"
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name)
        if value:
            return value in ("ko", "korean") or value.startswith(("ko_", "ko.", "ko@", "korean."))
    return False


class _Catalog:
    """Stands in for the machinery (see _sentences): the sentences come from the language files next to this tool — the server's language, then the source,
    as the machinery picks them — with each {name} filled in one pass. A sentence in neither file (this tool copied on its own) shows its id and values."""
    def __init__(self):
        self.tables = []
        first = "ko" if _korean_system() else "en"
        for lang in (first, "en" if first == "ko" else "ko"):     # the server's language by tasks/i18n.py's rule, then the other one
            path = HERE / "i18n" / f"{lang}.json"
            if not path.is_file():
                continue
            try:
                msgs = json.loads(path.read_text(encoding="utf-8")).get("messages")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(msgs, dict):
                self.tables.append(msgs)

    def t(self, msg_id: str, **values) -> str:
        for msgs in self.tables:
            text = msgs.get(msg_id)
            if isinstance(text, str):
                return _PLACE.sub(lambda m: m.group(0) if values.get(m.group(1)) is None else str(values[m.group(1)]), text)
        return msg_id + "".join(f" {k}={v}" for k, v in values.items())


class _Machinery:
    """The machinery, with _Catalog for a sentence it does not have (language files older than this tool): that line still shows its values."""
    def __init__(self, m):
        self.m, self.fallback = m, _Catalog()

    def t(self, msg_id: str, **values) -> str:
        text = self.m.t(msg_id, **values)
        return self.fallback.t(msg_id, **values) if text == msg_id else text


i18n = _sentences() or _Catalog()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_digest(files: list) -> str:
    """One fingerprint for the whole file list — hashes the lines in `sha256sum` output form (hash, two spaces, path) concatenated in path order."""
    lines = "".join(f"{e['sha256']}  {e['path']}\n" for e in sorted(files, key=lambda e: e["path"]))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def describe(root: Path, paths) -> list:
    """A file entry for the list (path·hash·size·executable flag). Symbolic links are not accepted."""
    root = Path(root)
    out = []
    for rel in sorted(set(paths)):
        p = root / rel
        if p.is_symlink() or not p.is_file():
            raise ValueError(i18n.t("public_source.describe.not_listable", path=str(rel)))
        out.append({"path": rel, "sha256": sha256_file(p), "size": p.stat().st_size, "mode": "755" if os.access(p, os.X_OK) else "644"})
    return out


def manifest(files: list, source_commit: str | None, source_time: str | None = None, checked: dict | None = None) -> dict:
    return {"schema": SCHEMA, "kind": KIND, "source_commit": source_commit, "source_time": source_time,
            "file_count": len(files), "tree_sha256": tree_digest(files), "checked": checked or {}, "files": files}


def load(root: Path | None = None) -> dict | None:
    """The folder's list. None if missing, ValueError if unreadable or of an unknown format."""
    p = Path(root or ROOT) / NAME
    if not p.is_file():
        return None
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError(i18n.t("public_source.load.unreadable", name=str(NAME), error=str(e))) from None
    if not isinstance(m, dict) or m.get("schema") != SCHEMA or m.get("kind") != KIND or not isinstance(m.get("files"), list):
        raise ValueError(i18n.t("public_source.load.unknown_format", name=str(NAME), schema=str(m.get('schema') if isinstance(m, dict) else '?')))
    for e in m["files"]:
        rel = e.get("path") if isinstance(e, dict) else None
        if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or ".." in Path(rel).parts or "\\" in rel or not isinstance(e.get("sha256"), str):
            raise ValueError(i18n.t("public_source.load.bad_entry", name=str(NAME), path=f"{rel!r}"))
    return m


def _present(root: Path) -> list:
    """Source files present in the current folder (excluding the list itself·secrets·environments·caches). In a git repository, only tracked files are considered."""
    if (root / ".git").exists():
        try:
            out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True, timeout=60).stdout
            return sorted(p for p in out.decode("utf-8", "replace").split("\0") if p and Path(p).name not in SKIP_FILES and (root / p).is_file())
        except (OSError, subprocess.SubprocessError):
            pass
    found = []
    for base, dirs, names in os.walk(root):
        top = Path(base) == root
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (top and d.startswith(".venv-"))]   # the guides' .venv-* at the top only: a nested one is reported
        for n in names:
            if n in SKIP_FILES or n.endswith((".pyc", ".pyo")):
                continue
            found.append((Path(base) / n).relative_to(root).as_posix())
    return sorted(found)


def verify(root: Path | None = None, exact: bool = False) -> dict:
    """Compares the list and the folder. ok = nothing missing·changed (with exact, nothing extra either) + the list's own fingerprint matches."""
    root = Path(root or ROOT).resolve()
    m = load(root)
    if m is None:
        return {"ok": False, "manifest": False, "reason": i18n.t("public_source.verify.no_manifest", name=str(NAME))}
    listed = {e["path"]: e for e in m["files"]}
    missing, changed = [], []
    for rel, e in sorted(listed.items()):
        p = root / rel
        if p.is_symlink() or not p.is_file():
            missing.append(rel)
        elif sha256_file(p) != e["sha256"]:
            changed.append(rel)
    extra = [p for p in _present(root) if p not in listed]
    digest_ok = tree_digest(m["files"]) == m.get("tree_sha256") and m.get("file_count") == len(m["files"])
    ok = digest_ok and not missing and not changed and not (exact and extra)
    return {"ok": ok, "manifest": True, "manifest_consistent": digest_ok, "source_commit": m.get("source_commit"), "source_time": m.get("source_time"),
            "tree_sha256": m.get("tree_sha256"), "file_count": len(m["files"]), "checked": m.get("checked") or {},
            "missing": missing, "changed": changed, "extra": extra}


def snapshot(root: Path | None, out: Path, allow_modified: bool = False) -> dict:
    """Copies only the listed files to a new folder — so other files mixed into the received folder (build outputs·personal settings) do not get into the installer.

    Done only when it matches the list. With allow_modified it also works from a modified source (changed files with their current content, extra files included),
    and the returned record carries official=False and the changed·added·missing files. The returned files are the paths·hashes **exactly as copied**.
    """
    root, out = Path(root or ROOT).resolve(), Path(out).resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(i18n.t("public_source.snapshot.out_not_empty", out=str(out)))
    if out == root or root in out.parents:
        raise ValueError(i18n.t("public_source.snapshot.inside_source"))
    v = verify(root)
    if not v["manifest"]:
        raise ValueError(v["reason"])
    if not v["manifest_consistent"]:
        raise ValueError(i18n.t("public_source.manifest_modified", name=str(NAME)))
    official = not (v["missing"] or v["changed"] or v["extra"])
    if not official and not allow_modified:
        raise ValueError(i18n.t("public_source.snapshot.differs", missing=str(len(v['missing'])), changed=str(len(v['changed'])), extra=str(len(v['extra']))))
    m = load(root)
    want = [e["path"] for e in m["files"] if e["path"] not in v["missing"]] + list(v["extra"]) + [NAME]
    out.mkdir(parents=True, exist_ok=True)
    for rel in want:
        src, dst = root / rel, out / rel
        if src.is_symlink():
            raise ValueError(i18n.t("public_source.snapshot.symlink", path=str(rel)))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o755 if os.access(src, os.X_OK) else 0o644)
    files = [{"path": e["path"], "sha256": e["sha256"]} for e in describe(out, want)]
    return {"schema": SCHEMA, "source_commit": m.get("source_commit"), "source_tree_sha256": m.get("tree_sha256"), "official": official,
            "modified": {"changed": v["changed"], "added": v["extra"], "removed": v["missing"]}, "checked": m.get("checked") or {}, "files": files}


def _show(names: list, kind: str) -> None:
    """One line of a verify report for the files of one kind (missing · changed · extra), the first 8 named."""
    if names:
        print("  " + i18n.t(f"public_source.show.{kind}", count=str(len(names)), names=", ".join(names[:8]) + (" …" if len(names) > 8 else "")))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("verify", "snapshot", "info"):
        s = sub.add_parser(name)
        s.add_argument("--root", default=str(ROOT), help="Folder to check (default: the repository that holds this tool)")
        s.add_argument("--json", action="store_true", help="Print the result as JSON")
        if name == "verify":
            s.add_argument("--exact", action="store_true", help="Fail also when there are files not in the list")
        if name == "snapshot":
            s.add_argument("--out", required=True)
            s.add_argument("--allow-modified", action="store_true", help="Build even from a modified source (official=false)")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "snapshot":
            rec = snapshot(a.root, a.out, a.allow_modified)
            if a.json:
                print(json.dumps(rec, ensure_ascii=False, indent=2))
            else:
                print(i18n.t("public_source.main.snapshot_done", count=str(len(rec['files'])), out=str(a.out), commit=str(rec['source_commit']),
                             verdict=i18n.t("public_source.main.snapshot_official" if rec["official"] else "public_source.main.snapshot_modified")))
            return 0
        v = verify(a.root, getattr(a, "exact", False))
    except ValueError as e:
        print(f"[public_source] {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=2))
        return 0 if v["ok"] or a.cmd == "info" else (2 if not v["manifest"] else 1)
    if not v["manifest"]:
        print(f"[public_source] {v['reason']}", file=sys.stderr)
        return 2
    c = v["checked"]
    print(i18n.t("public_source.main.summary", commit=str(v['source_commit']), time=str(v['source_time']), count=str(v['file_count']), sha=str(v['tree_sha256'])))
    if c:
        print("  " + i18n.t("public_source.main.checked", blocked=str(c.get('blocked')), pending=str(c.get('review_pending')),
                            strict=i18n.t("public_source.main.yes" if c.get('strict') else "public_source.main.no")))
    if a.cmd == "info":
        return 0
    if not v["manifest_consistent"]:
        print("  " + i18n.t("public_source.manifest_modified", name=str(NAME)))
    _show(v["missing"], "missing")
    _show(v["changed"], "changed")
    _show(v["extra"], "extra")
    print("  " + i18n.t("public_source.main.result", verdict=i18n.t("public_source.main.same" if v["ok"] else "public_source.main.different")))
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
