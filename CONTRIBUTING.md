# Contributing

[English](CONTRIBUTING.md) | [한국어](CONTRIBUTING.ko.md) | [日本語](CONTRIBUTING.ja.md)

Bug reports, clearer documentation, reproducible tests and proposals for supported models or blocks are welcome. Source code is provided under Apache License 2.0; the distributed `LICENSE` governs code permissions and contribution provisions.

## Before starting

Use the distribution repository's issue tracker if available. Discuss the purpose and scope before large structural changes, new model downloads/execution or shared-contract changes. Report vulnerabilities privately through the [security procedure](SECURITY.md).

Include these details in a bug report:

- App/server version and operating system.
- Local or remote connection method and actual analysis-device type.
- Minimal reproduction steps, expected behavior and actual behavior.
- Sanitized errors, sample data and relevant task state.

Do not upload API keys, `.env`, real device addresses, personal paths, or original media containing faces or plates. Prefer synthetic inputs when they reproduce the issue.

## Keys and personal files

Keep keys and personal files out of the repository:

- Register external LLM keys in the app (LLM settings). The app stores them in `~/.config/efantas/llm.env`, outside every source folder. The server can also import a key from an existing `.env` file in your home folder (`POST /api/llm/credentials/import`).
- Keep files that a script must read next to the code (a key for a probe, test media, notes) in the `private/` folder at the repository root. Git ignores it, the server reads `private/.env`, and the public-source check matches the key values stored there against every published file. A tracked file in `private/` fails that check.

## Where code belongs

| Area | Path | Responsibility |
|---|---|---|
| Shared contracts | `contracts/v0/` | Source formats for requests, plans, runs, blocks, data and evidence. |
| Desktop app | `deploy/desktop_preview/` | Native launcher, connections, permissions and API bridge. |
| App UI | `deploy/ops_web/static/desktop/` | Views and user interaction. |
| Task service | `deploy/pc_tools/tasks/` | Readiness, planning, execution, three-valued decisions and storage. |
| API server | `deploy/ops_web/server.py` | Server API and operational connections. |
| MCP | `deploy/pc_tools/mcp_server.py` | Tools exposed to external LLM clients. |
| Device runtime | `deploy/jetson_active/` | Model and input execution on supported analysis devices. |
| Scenarios | `scenarios/` | Domain vocabulary and settings. |

Do not add app-side paths that directly perform model inference or arbitrary shell commands. Keep request meaning, plans and execution distinct; the app and MCP must use the same server records. A replaceable model interface does not mean every adapter is implemented.

## Preserve these behaviors

- Do not remove required conditions or broaden them merely to make a request executable.
- Preserve `true`, `false` and `unknown`. Distinguish processing completion from quality evidence.
- Combine only data belonging to the same object, input and plan revision.
- Keep the displayed plan consistent with actual execution. Obtain renewed confirmation when required after a change.
- Do not automatically submit a new execution or improvement command when the outcome of the previous command is uncertain.
- Make external image transfer, costs, model downloads and device-setting changes reviewable by the user.
- Do not include real-person data or model weights in a code change. Use separately sourced material with verified provenance and permission.

## Check the change

Contracts and most app behavior can be tested without real models or paid API calls. Run appropriate checks from the repository root:

```bash
sudo apt install -y python3-venv   # Ubuntu
python3 -m venv .venv-check
.venv-check/bin/python -m pip install -r tests/contracts/requirements.txt
.venv-check/bin/python -m unittest discover -s tests/contracts -p 'test_*.py' -v

# Synthetic photo-view responses; requires Node.js.
node --test tests/desktop_preview/photo_tasks.test.cjs
```

On Windows, use `.venv-check\Scripts\python.exe` instead of `.venv-check/bin/python`.

Qt checks use `tests/desktop_preview/requirements.txt`. Follow each test's instructions and use a separate graphical test session or offscreen environment when required. Server/runtime tests need their declared dependencies and devices. Read installation, deployment and physical-device test scripts before running them: some change models, settings or device state.

## Submit a focused change

In a PR, describe the problem, resulting behavior, changed areas, checks actually run and remaining limits. Distinguish synthetic-response tests from real API/model/device verification. Explain app, MCP and server effects when changing request meaning or contracts.

Use **UTC** for commit author and committer timestamps. A readable timestamp in commit text, if included, should use `YYYY-MM-DDTHH:mm:ssZ`. Do not rewrite existing history solely to normalize dates.

You must have the right to submit the code, documentation and data. Unless explicitly stated or separately agreed otherwise, Apache License 2.0's contribution provisions apply to contributions intentionally submitted for inclusion. Provide the source, license and required notices for third-party material. Do not relabel third-party work as Apache License 2.0.

[Security](SECURITY.md) · [Terms of Use](TERMS.md) · [Home](README.md)
