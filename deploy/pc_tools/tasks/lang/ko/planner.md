# Korean data of `tasks/planner.py`

`planner.py` reads its word lists at import from `tasks/lang/ko/planner.json` (Korean) and `tasks/lang/en/planner.json` (English) and joins the two languages (`_words`, `PERSON_CONCEPT_NAMES`). These notes keep the explanations that sat next to the Korean words in the code, with English glosses.

## CONCEPT_ALIASES

Target name → detector class. The table is kept whole in the Korean file: its order mixes Korean and English names, and the order is kept (`interpret._caps_text` lists the aliases in this order, and `interpret.SPECIFIC_CONCEPT_WORDS` is built from it).

- `사람` · `인물` · `보행자` (person · figure · pedestrian) → `person`.
- `차` (the everyday word for car) → `vehicle`: in everyday Korean it covers SUV · truck · motorcycle too (the SUV in the reference photo is COCO truck). `자동차` · `차량` · `탈것` (car · vehicle · something to ride) → `vehicle` too; `승용차` (passenger car) → `car`.
- Korean names of COCO objects · animals (2026-10-09), from `개` (dog) to `칫솔` (toothbrush): `개` written in a hand-written spec could not even go to the open vocabulary and was rejected. The interpretation LLM writes English, but these names are for specs written directly via MCP · the app.
- Korean names of the domain targets (warehouse_demo): `작업자` · `근로자` (worker) → `person`, `지게차` (forklift) → `forklift` (outside COCO, so the open vocabulary with its English name), `포트홀` · `도로 파임` (pothole) → `pothole`.

## PERSON_CONCEPT_NAMES

`person` and `사람` (person). While no detector is prepared, a target with one of these names gets the class `person` in the plan, so the plan shape stands before the detector is ready (`build` — the photo plan, `_target_source` — one role such as the parent of text, `_build_video` — the video plan).

## ANY_CONCEPTS

Korean part: `물체` · `객체` · `사물` (object · entity · thing), `모든 물체` (all objects), `모든 것` (everything), `아무거나` (anything) — the target kind is unknown, as in "what is that?".

## PLATE_CONCEPTS

Korean part: `번호판` (license plate), `차량 번호판` · `자동차 번호판` (vehicle · car license plate).

## TEXT_CONCEPTS

Korean part: `글자` · `문자` · `글씨` (letters · characters · handwriting), `문구` (phrase), `글` (writing), `텍스트` (text), `숫자` (digits).

## SELECT_ATTRS · EXAMPLE_ATTRS · IDENTITY_ATTRS

Korean names of the reserved attribute-condition names:

- `SELECT_ATTRS`: `선택` · `선택한 대상` · `고른 대상` (selection · the selected target · the picked target).
- `EXAMPLE_ATTRS`: `예시` · `참조` · `참조 그림` (example · reference · reference picture).
- `IDENTITY_ATTRS`: `인물` · `얼굴` · `동일인` (person · face · the same person).
