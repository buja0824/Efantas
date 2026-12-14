# Sample-mode stand-ins: Korean data and examples

Data: `sample_mode.json`, read by `deploy/ops_web/server.py` in sample mode (`--no-edge`). The stand-ins answer without a
device, a model or an LLM. What they say to people (the fixed answer, summaries, questions, options, assumptions) is not
here: those are sentences in the language files (`server.top.sample_answer`, `server._sample_task_answer.*`).

## SAMPLE_TARGET

`빨간 상의` (a red top): the target text of group `red_top` in the fixed sample spec `SAMPLE_SPEC`.

## SAMPLE_BARE_FIND_SUFFIX (`_sample_spec`)

`을 찾아줘` (object particle + "find it for me"). A request of at most 8 characters that ends with it is a bare find
request without attributes, and gets the mock spec without groups:

- `사람을 찾아줘` (find a person)

## SAMPLE_REQUEST_WORD (`_sample_request_prepare`)

`(을|를|이|가)?\s*(찾아줘|찾아|찾기|탐지|감지|보여줘).*$`: an optional particle (`을` · `를` object, `이` · `가` subject)
and a find verb (`찾아줘` find it for me · `찾아` find · `찾기` finding · `탐지` detection · `감지` detection ·
`보여줘` show me), with everything after it, are cut off. The last word left is the target word of the draft domain:

- `드론을 찾아줘` (find a drone) → `드론` (drone)
- `고양이를 찾아줘` (find a cat) → `고양이` (cat)

## _sample_task_answer

- `SAMPLE_COUNT_WORDS`: `몇` (how many) · `개수` (the number of) · `수를` (the number, as an object). A request with one
  of them counts; otherwise it finds.
- `SAMPLE_PLATE_WORD`: `번호판` (license plate). A request with it is read by the plate rule. `SAMPLE_PLATE_TEXT` takes
  the plate text (up to 8 letters or digits, optionally quoted) that comes before an optional particle (`이` · `가` ·
  `을` · `를`) and `들어` (is in) or `포함` (includes):
  - `번호판에 098이 들어간 차가 몇 대야?` (how many cars have 098 on their plate?) → count, text `098`
  - `번호판에 7이 들어간 차 찾아줘` (find the car with 7 on its plate) → find, text `7`
  - a plate request without such text asks which text the plate should contain
- `SAMPLE_PERSON_WORD`: `사람` (person). A request with it (and without the plate word) counts people:
  - `이 사진에 사람이 몇 명 있어?` (how many people are in this photo?)
- Anything else asks what to find or count: `이거 뭐야` (what is this).
- `SAMPLE_CONCEPTS`: the concept words written into the mock task specs — `car`: `차` (car), `plate`: `번호판`
  (license plate), `person`: `사람` (person).
