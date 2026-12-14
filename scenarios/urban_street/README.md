[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# Urban-street scenario

Definition: `../urban_street.json`. Example requests/specifications: `queries/`. Datasets, labels, and jobs live outside the repository at `$EFANTAS_HOME/datasets/riding/v1` and `$EFANTAS_HOME/jobs`.

This reference scenario covers pedestrians, vehicles, and `riding`. It was used to build query compilation, registry/deployment, job management, promotion, and monitoring.

## Historical coupling inventory

**Snapshot: 2026-09-15.** This inventory records scenario literals found during the directory reorganization. It is a migration checklist, not a fresh claim that every listed literal remains today. The reorganization moved files; it did not remove these couplings. Verify the current code before scheduling work. The original `train_job.py` dataset path had no CLI override.

| File | Recorded identifiers | Coupling | Proposed pack boundary |
|---|---|---|---|
| `deploy/pc_tools/train_job.py` | `DATASET = HOME/"datasets"/"riding"/"v1"`; `target_state=riding`; `rider/not_riding/near` | Dataset path and state/relation names | `dataset`, `aux.state`, `relations[].name` |
| `deploy/pc_tools/v3_dataset.py` | `TRAIN_LABELS` (`rider/not_riding`) | Label vocabulary | Ground-truth schema |
| `deploy/pc_tools/v3_score.py` | `PROMPT_SETS`; `riding_head.npz` | Prompts and output filenames | `aux.prompts`, `aux_<state>_head.npz` |
| `deploy/pc_tools/v3_replay_eval.py` | `near` | Rider/pedestrian metric names | Neutral relation-recall and excluded-state report metrics |
| `deploy/pc_tools/checks/aux_shift_report.py` | `p(riding)` | State name; internal tool, excluded from public export | `aux.state` |
| `deploy/pc_tools/review/{review_candidates,review_shot,review_save}.py` | `DS, VER = "riding", "v1"`; `pedestrian/rider/near` | Dataset ID and review mode | Arguments and pack ground-truth schema |
| `deploy/pc_tools/capability_check.py` | `riding` | Auxiliary-group tag | `aux.name` |
| `deploy/pc_tools/compile_query.py` | `VOCABS` (`person/vehicle`); `RELATIONS`; `"near"` | Target/relation vocabulary and default `near`; partly already loaded through `domains.load` | `domains.py` definitions |
| `deploy/pc_tools/fetch_deploy.py` | `TARGET_CLASS_MAP` | Target-to-detector mapping | `targets[].detector_classes` |
| `deploy/pc_tools/promote.py` | `rider_fp_ratio` | Monitoring metric name | Neutral metric name |
| `deploy/pc_tools/attach_aux.py` | `riding_emb`; `--group` | Head array name; group is already an argument | Group-specific head key |
| `deploy/pc_tools/mcp_server.py` | `riding` | Auxiliary-tool description | Pack-derived description |
| `deploy/pc_tools/install_ops_service.sh` | `--aux-candidate`; `datasets/riding/v1/...` | Default path | Required path argument |
| `deploy/ops_web/server.py` | `--riding-aux` | Flag name | `--aux <group>` |
| `deploy/ops_web/review_api.py` | `rider/not_riding` | Label vocabulary | Pack ground-truth schema |
| `deploy/jetson_active/search_inference.py` | `"person"` | Three person-trigger assumptions; partially migrated to manifest | `detector.targets` |
| `deploy/jetson_active/relations.py` | `riding()`; `relations.riding` | Geometry using two-wheeler classes; implementation name already registered | Pack parameters; retain registered `impl` name |

## Ground-truth schema

| Record | Labels and metadata |
|---|---|
| Person | `rider`, `not_riding`, `unknown`, `invalid_detection` |
| Person tags | `identity_mixed`, `out_of_scope`, `context_insufficient` |
| Visibility | `visible`, `low_res` |
| Pair relation | `near`, `not_near`, `unknown` |
| Evidence time | `evidence_pts` |

For a single-moment observation use `evidence_pts`, not `span_pts`, following the 2026-09-14 convention. A domain-independent research workflow requires moving scenario vocabulary into pack data rather than renaming files alone.
