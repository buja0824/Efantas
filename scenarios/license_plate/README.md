[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# License-plate scenario

Definition: `../license_plate.json`. Introduced **2026-09-16** as the first `kind: object` pack independent of person/vehicle attribute vocabularies.

> This page describes the original **detector-only embedded search path**. Its lack of OCR is a limitation of this pack route, not a statement that the current common-task system has no OCR.

## What this pack checks

The goal is to run request → Hugging Face model selection → layer placement → execution → report without embedding domain-specific words in platform code. The pack supplies Korean/English target names, detector class candidates, and reporting instructions.

| Stage | Pack data used by code | Recorded check |
|---|---|---|
| Query compilation | `targets.plate.kind=object`; detection only, `groups: []`, `min_groups: 0` | “Find plates on incoming cars” produced a `target_type: plate` specification; passed 2026-09-16 |
| HF discovery | English target name and class names when the request mentions 번호판 / License plate / plate | Four plate RT-DETR candidates found; passed |
| Model selection | Reject candidates without the requested class, such as `license_plate`; correct even an unsuitable LLM selection | Dry run |
| Manifest target mapping | Detector classes mapped through pack `detector_classes` into `targets.plate`, without a built-in lookup table | Internal registry check; not included in the public export |
| Capability check | `missing_class` (`cannot`) when the deployed detector's `targets` lacks `plate` | Confirmed `cannot` before replacement; passed |
| Runner | `domain_runtime.targets.plate.kind` triggers on detection, with cooldown and one report per track | Real video path |

## Model and limitations

`justjuu/rtdetr-v2-license-plate-detection`: RT-DETR v2, r50 class **42.9M**, **Apache-2.0**, one `license_plate` class, **640px**. The RT-DETR v1/v2 converter can deploy it without a new adapter. Training may favor overseas plates; validate Korean plates on representative video.

- This original route reports a plate observation and thumbnail; reading the number requires an OCR layer.
- Its single detector slot replaces person/vehicle classes when a plate model is installed. A compound request such as “the plate of a white SUV” needs simultaneous detectors in that route.
- The r50-class model may be slower than r18 (**30fps**) on Orin Nano. Record actual latency during deployment verification.

## Device test

1. Confirm the runner is idle. Use `fetch_deploy.py --layer detector "들어오는 차 번호판 감지 모델이 필요하다"` or app model replacement. Check engine build, smoke verification, and manifest `targets.plate`.
2. In the operations web UI, choose `license_plate` and request `들어오는 차 번호판 찾아줘`.
3. Replay an authorized parking-entry or dashcam clip on a tablet, with plates large enough to inspect. Check events, thumbnails, and reports.
4. Restore the detector with `/api/device/restore_layer` (`detector`) or `fetch_deploy.py --pick PekingU/rtdetr_r18vd_coco_o365 --layer detector`. An existing device engine skips rebuilding.
