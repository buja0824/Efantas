[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# Reference assets

Test and reference files used by model conversion, engine checks, and common-task tests. Keep provenance with redistributed files.

| File | Use | Source |
|---|---|---|
| `ref_street.jpg` | Real image for export equivalence (`export_detector.py`, `export_clip.py`), `verify_engine --smoke` runtime copies, and person-count API tests | Wikimedia Commons; details below |
| `stanford_cars_classes.json` | Class-name list for vehicle-type attributes; contains no dataset images | Stanford Cars dataset class names |

## `ref_street.jpg` provenance

| Field | Recorded value |
|---|---|
| Original title | Traffic and pedestrians on Calle Velásquez near Catedral San Nicolás de Bari in Porlamar, Venezuela |
| Author | Wilfredor, Wikimedia Commons contributor and photographer |
| License | **CC0 1.0 Universal Public Domain Dedication**; attribution is not required by this dedication, but provenance is retained here |
| Downloaded | 2026-10-08 |
| Original size | 2367×1374 |
| Original SHA-1 | `2777f46f3ec67af9d3e71fadebb5e5b541e75564`, checked against the Commons record |
| Modification | Resized to 1280×743; JPEG quality 88 |
| This file's SHA-256 | `ca5c59e58ab29b8b93d2206dd3d8d42c18abf26b468c446443278670f2ab1dd9` |

[Original file and licensing record](https://commons.wikimedia.org/wiki/File:Traffic_and_pedestrians_on_Calle_Vel%C3%A1squez_near_Catedral_San_Nicol%C3%A1s_de_Bari_in_Porlamar,_Venezuela.jpg)

**Content review, 2026-10-08:** the current PC RT-DETR r18vd detector at score ≥ 0.5 returned 11 people, 3 passenger cars, and 1 motorcycle. All 11 person boxes were visually checked as real people. Plate text `001-098` is visible. These are observations for this asset, not an accuracy benchmark.
