[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# Pothole scenario: integration notes

**No domain definition is included.** This is a historical record of an exploration on **2026-09-14**, not a ready-to-run pack or a current capability verdict.

Example request: “I want to find potholes. Can you prepare the model orchestration?”

## Recorded blockers

| Stage | Result on 2026-09-14 | Integration needed | Code area |
|---|---|---|---|
| Request interpretation and query compilation | Failed after 3 retries: “At least one distinguishable attribute is required” | Detection-only `object` targets; restrict the attribute requirement to people/vehicles | `deploy/pc_tools/compile_query.py`, `domains.py` target contract |
| Model discovery and selection | Retrieved 22 RT-DETR models from HF; the LLM found no pothole class and kept the current model | Extract the requested class, search by its keyword, and filter by family, license, and device constraints | `fetch_deploy.find_candidates`, `model_registry.search_hf` |
| Layer placement | 7 HF pothole models, all YOLOv8/11 with MIT/Apache labels, did not enter the candidates | YOLO adapter: ONNX → existing TensorRT build → output interpretation → manifest classes. Alternative: OWLv2 as the open-vocabulary base detector | Registry family table, `fetch_deploy.LAYERS`/export path, `deploy/jetson_active/model_adapters.py` |

`kind: object` was absent from the contract at the time of this exploration; it was later used by the license-plate pack. Do not treat that dated blocker as a current system-wide limitation. Recheck the current implementations and actual model cards before adding a definition.

## Proposed definition

The following is a **proposal**, not an installed `pothole.json` file:

```json
{"domain": "pothole", "version": "1",
 "targets": {"pothole": {"kind": "object", "detector_classes": ["pothole"], "groups": []}},
 "relations": [], "aux": []}
```

Add the definition only after model compatibility and the end-to-end route are confirmed. Search results and repository license labels alone do not establish deployment readiness.
