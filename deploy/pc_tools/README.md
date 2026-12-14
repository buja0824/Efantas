[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# PC platform tools

Backend modules and command-line tools for **requests, model preparation, deployment, and research workflows**. Start the desktop app or server from the [project guide](../../README.md); use this directory for advanced operations.

## Before running a command

This is a **flat script directory**, not a Python package (`__init__.py` is absent). The server imports top-level names such as `model_registry`, and job scripts resolve files relative to this directory. Keep existing filenames and locations intact. Run repository-relative commands from the repository root.

```bash
python3 deploy/pc_tools/domains.py --list
python3 deploy/pc_tools/domains.py --self-test
python3 deploy/pc_tools/train_job.py --self-test
```

These inspect domain definitions and the job tool's self-test. They do not replace hardware deployment verification.

## File map

| Area | Main entry points | Responsibility |
|---|---|---|
| Requests and tasks | `make_query.py`, `compile_query.py`, `domains.py`, `capability_check.py`, `tasks/` | Interpret requests, compile queries, check capabilities, and manage common task plans and runs |
| Models and deployment | `model_registry.py`, `model_test.py`, `fetch_deploy.py`, `export_clip.py`, `export_detector.py`, `export_owl.py` | Find models, check compatibility, export, transfer, build TensorRT engines, and update manifests |
| Device control and MCP | `orchestrator.py`, `promote.py`, `oplog.py`, `attach_aux.py`, `candidate_card.py`, `mcp_server.py` | Coordinate execution, record operations, attach reviewed candidates, and expose tools |
| Research workflow | `train_job.py`, `collect_pull.py`, `collect_check.py`, `v3_dataset.py`, `v3_score.py`, `v3_replay_eval.py`, `eval_attributes.py` | Collect, label, train, evaluate, and manage jobs; script paths are centralized in `train_job.SCRIPTS` |
| Review clients | `review/review_candidates.py`, `review/review_shot.py`, `review/review_save.py` | Select candidates, prepare composite images, and save review results through the operations HTTP server on port `8790` |
| Public source verification | `public_source.py` | Check files against `PUBLIC_SOURCE.json`; `verify` checks integrity, and `snapshot --out DIR` copies listed build inputs using only the standard library |
| Service installation | `install_ops_service.sh` | Install the operations service |

## Models, state, and assets

| Directory | What belongs here |
|---|---|
| `catalog/cards/` | Bundled model facts: source, license, and verified revision |
| `registry/{cards,deployments,eval}/` | This installation's registrations, device engines, and evaluation records; generated locally and excluded from the public repository |
| `assets/` | Tracked reference assets with [provenance](assets/README.md) |
| `queries/`, `models/` | Generated runtime outputs excluded by Git |

Installer/server startup seeds only missing default cards with `model_registry.py seed`. Paths are resolved from `__file__`; moving directories can break imports or data lookup.

## Adding a tool or scenario

- Keep a module at the top level when the server or job manager imports or executes it. Put scenario definitions and query examples in [`scenarios/`](../../scenarios/README.md).
- Do not duplicate basenames across top-level scripts, `review/`, internal `checks/`, and `deploy/jetson_active/`; `sys.path` shadowing can load the wrong module. The `train_job.py --self-test` basename check helps detect this.
- Domain-neutral object handling belongs in `compile_query.py` and the `domains.py` target contract. Request-based discovery uses `fetch_deploy.find_candidates` and `model_registry.search_hf`.
- A new model family also needs registry metadata, a `fetch_deploy.LAYERS`/export path, and an adapter in `deploy/jetson_active/model_adapters.py`. See the [historical traffic coupling inventory](../../scenarios/urban_street/README.md).

<details>
<summary>Private development utilities and hardware cautions</summary>

The development repository also has `checks/`, `ownership_check.py`, and the public-export implementation (`public_export.py`, `public_export.json`, `public_templates/`). These are deliberately omitted from the public export; they are not missing installation dependencies.

Internal `a4_remove_check.py`, `a4_restore_check.py`, and `command_contract_check.py` **change and restore a real device manifest immediately when executed**. They have no argument parser, so even `--help` can start the operation. Run them only while the runner is idle. Other internal diagnostics include `v3_test_breakdown.py` (`--derived/--labels`), `aux_shift_report.py`, `soak_report.py`, and `test_registry.py`. Standalone checks that import sibling modules use `sys.path.insert(0, parents[1])`.

</details>
