[English](build-and-integrity.md) | [한국어](build-and-integrity.ko.md) | [日本語](build-and-integrity.ja.md)

# Source integrity and builds

Use the checked public source for a public build. Do not append files to an exported snapshot or edit its manifest by hand.

## Verify the received source

```bash
python3 deploy/pc_tools/public_source.py verify --exact
```

`PUBLIC_SOURCE.json` records the development commit and file fingerprints. A new public repository commit is a different identifier; do not replace the recorded source commit with it. Integrity checks are not signatures or guarantees of byte-identical executables.

## Build prerequisites

The native host uses Qt/PySide6. Install `deploy/desktop_preview/packaging/requirements.txt` in a dedicated build environment and inspect `python3 deploy/desktop_preview/packaging/build.py --help`. Native Windows builds must run on Windows; Linux artifacts cannot simply be renamed as EXE files.

Public builds reject source changes. Linux builds require a neutral Python installation and libraries without personal home paths, plus verified origins/notices for bundled libraries. When available, original app/server package audit records must remain attached to the source.

A Linux installer containing the server requires a bundle with confirmed app and server package audits. `python3 deploy/desktop_preview/packaging/build.py --require-server-notices` requests both audits before building from development source. A public source copy without server audit data cannot repair that omission merely by setting environment variables; obtain a fresh strict export containing the needed records.

## Notices and remaining review

| File | Purpose |
|---|---|
| `THIRD_PARTY_NOTICES.md` | Third-party notices, including original terms that must not be casually rewritten. |
| `THIRD_PARTY_PACKAGES.json` | Package versions and the environments examined; `not_examined` preserves gaps. |
| `LICENSE` and `NOTICE` | Project code license and notices. Model/data conditions remain separate. |

Matching hashes, existing notice files and completed package audits do not by themselves approve copyright/license obligations. Unresolved bundled dependency notices must keep publication readiness false. Validate actual installer contents and the target OS separately.

## Commit timestamps

New work records author and committer times in UTC (`+0000`) and uses an ISO8601 UTC timestamp in commit messages. Preserve existing history rather than rewriting old timestamps.


[Documentation](README.md) | [Project home](../README.md)
