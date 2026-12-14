# Korean examples — `tasks/interpret.py`

The comments and docstrings of `deploy/pc_tools/tasks/interpret.py` are English.
The Korean requests, words and glosses they used to quote are kept here, under the constant or function they explain.
The words, particles and patterns the code reads are in `interpret.json` next to this file; the other languages' words
of the mixed lists are in `../<language>/interpret.json` under the same keys.

LLM-facing texts: the protocol marker `FOLLOW_UP` (`추가 설명`), the LLM prompt
(`SYSTEM`, `_NOT_GIVEN`, the assumption line of `context_hint`) and the omission-check messages of `coverage_gaps` ·
`value_gaps` · `grounding_issues`, which are repair feedback the LLM reads and which `gap_words` reads back.

## FOLLOW_UP

- The marker `추가 설명` (additional explanation) appends the user's answer to a clarifying question after the request.
- The prompt (`SYSTEM`) sees this marker and accepts `그 부분 없이 진행` (proceed without that part).

## SYSTEM — the measurement note above it

The prompt is English. The Korean requests of the comparison:

- external gpt-6-luna: 8 of 25 rows differ only in names (vehicle · `차` (car), thermos cup · insulated tumbler).
- local Qwen3-14B Q4_K_M, English better on 4: it asks back on `이상한 거` (a strange thing), …
- worse on 2: `자전거나 오토바이` (bicycles or motorcycles) written as one role with two body_type conditions;
  the condition of `주차된` (parked) written only in match — the server's omission warning shows it.
- both wrong on 2: `소화기` (fire extinguisher) read as fire hydrant — the Korean prompt did it in role_id and summary too;
  `노트북 거치대` (laptop stand).

## display_language_hint

- Other texts gave `소화기` (fire extinguisher) → fire hydrant · `노트북 거치대` (laptop stand) → notebook.

## GENDERED_CONCEPTS

- Small models put `여자` (woman) into the target name (measured: Qwen3.5 9B gives concept `여자`,
  Qwen3 14B · Gemini give person + a gender condition).
- Words meaning a child (`소녀` girl) are not included — the age meaning would be lost (they are in `AGE_CONCEPTS`).

## _add_to_match

- `회색 승합차` (gray van) loses gray when the expression is built from the added condition alone.

## gender_roles

- `{concept: '여자'}` → `{concept: "person"}` + gender equals woman.
- Without moving, it would look for a detection target called `여자` (woman).

## PLATE_WORDS · ungrounded_roles

- A small model added a plate role to `흰색 차 찾아줘` (find the white car) (Qwen3 14B, copying the prompt's plate example).
- The request may call a target by another word: `테이블` · `식탁` (table · dining table) — such roles are not removed.
- The Korean words that point to a license plate (`PLATE_WORDS`, ko part): `번호` (number) · `넘버` (number, loanword).

## _KIND_GROUPS · _KIND_KEEP · kind_roles

- Vehicle type · use words given as the target name: `승합차` (van) · `세단` (sedan) · SUV · `택시` (taxi) · `경찰차` (police car).
  Left as is, the detector does not know `승합차`, so no plan can be made.
- `{concept: '승합차'}` → `{concept: "vehicle"}` + body_type = van.
- Names the detector knows are not moved (`_KIND_KEEP`, ko part): `트럭` (truck) · `버스` (bus) · `오토바이` (motorcycle).
- The value is the word exactly as the request wrote it (if English): shortening 'pickup truck' to 'pickup' makes the later
  omission check think `트럭` (truck) was dropped.

## AGE_CONCEPTS · AGE_GENDER · age_roles

- Words meaning an age given as the target name: `아이` (child) · `어르신` (elderly).
- Measured: Qwen3 14B turned `아이가 몇 명이야?` (how many children?) into concept `아이` + age child.
- `{concept: '아이'}` → `{concept: "person"}` + age = child.
- Words that also carry a gender: `할머니` (grandmother) · `소년` (boy) — moving only the age would widen `할머니` to 'an elderly person'.

## The modifier check (`_MOD_STOP` … `_AGE_MODIFIERS`, `uncovered_modifiers`)

- Measured: the local Qwen3 14B, on `주차된 차가 몇 대야?` (how many parked cars?) · `걸어가는 사람 몇 명이야?`
  (how many people walking?), did not write the modifier as a condition and counted all cars · people (4 of 27 sentences).
- The first word-shape version took for modifiers: nouns ending in the final consonant (batchim) ㄴ · adverbs · the ending `-면` (if) ·
  contracted pronouns (a test of 669 sentences: false warnings on 5 of 60 ordinary sentences).
- `_MOD_STOP`: from `나타난` (appeared) on, the list holds words like `있다 · 보인다 · 찍혔다` (there is · is seen · was filmed) — they do not narrow the target.
- `_MOD_NOT`: words ending in batchim ㄴ that are not modifier forms — nouns for photos · time · amounts, adverbs, contracted pronouns, conjunctions, numerals.
- `_MOD_LINK`: the final vowel of the preceding word ㅏ·ㅓ·ㅕ·ㅘ·ㅝ (vowel numbers 0 · 4 · 6 · 9 · 14) — the word before `있는` in
  `서 있는` · `누워 있는` · `켜져 있는` (standing · lying · turned on).
- `_MOD_HERE`: `사진에 나와 있는` (shown in the photo) — says it is there, not what the target looks like.
- `_MOD_QUANT`: the words between a modifier and the target, as in `주차된 모든 차` (all parked cars).
- `_NAME_FAMILY`: targets called by the same word in a request — `차` · `차량` · `자동차` (car · vehicle · automobile).
- `_NAME_TAIL`: what may follow a target name (particles (josa) · predicate endings (eomi)); anything else makes it a different word —
  `책` ≠ `책상` (book ≠ desk), `차` ≠ `차고` (car ≠ garage).
- `_WORD_START`: only at the start of a word — the `는` of `CCTV는` and the `번` of `1번` are not taken as words.
- `_HERE_GLUED`: written without spaces — `여기있는` · `사진에있는` (here-located · in-the-photo).

The single forms the word-shape path compares with (`interpret.json`):

| name | Korean | what it is |
|---|---|---|
| `_NOT_MOD_LAST` | `만 · 뿐 · 면` | last syllables of words ending in ㄴ that are not modifier forms (only · just · if) |
| `_PARTICLE_ENDS` | `에는 · 에서는 · 에선 · 엔 · 에서도 · 로는 · 으로는 · 으론 · 와는 · 과는 · 보다는 · 보단` | noun + particle endings that end in ㄴ |
| `_TOPIC_LAST` | `은 · 는` | the topic particles as a last syllable |
| `_PLURAL` | `들` | the plural suffix (a regex piece) |
| `_BE_FORM` | `있는` (itneun) | 'that is there'; also the auxiliary of `-어 있는` · `-고 있는` |
| `_AUX_LAST` | `고 · 해 · 돼` | last syllables of the word before `있는` in `걷고 있는` · `정차해 있는` · `주차돼 있는` |
| `_BE_FORMS` | `있는 · 없는` | with · without |
| `_SUBJECT_LAST` | `이 · 가` | the subject particles as a last syllable |
| `_NOT_SUBJECT` | `여기가 · 거기가 · 저기가 · 어디가 · 사이` | words ending in those syllables that are not noun + subject particle |
| `_I_TOPIC` | `나는 · 저는 · 난` | 'I' + the topic particle (plain · humble · contracted) |
| `_DEMONSTRATIVES` | `이 · 그 · 저` | this · that · that (over there) |
| `_COLOR_TAIL` | `(색\|색의)$` | the noun 'color' (+ the genitive particle) at the end of a word (a regex) |
| `_COLOR_WORD` | `색` | the noun 'color' |
| `_AGE_MODIFIERS` | `어린` + child · `어린` + baby · `늙은` + elderly · `든` + elderly | modifiers that repeat the age already in the name |

## _ends_n

- Modifier forms: `주차된` · `달리는` · `빈` · `열린` · `큰` · `입은` (parked · running · empty · open · big · wearing).
- Not modifier forms although they end in batchim ㄴ: a noun with a particle (`사진은` · `영상에는` · `모델로만`),
  a connective form (`보면` · `아니면`), a noun · adverb (`사진` · `동안` · `일단` (photo · during · first)).

## _shape_modifiers

- `서 있는` · `누워 있는` · `켜져 있는` (standing · lying · turned on)
- `걷고 있는` · `정차해 있는` · `주차돼 있는` (walking · stopped · parked)
- `번호판이 없는` · `짐이 있는` (without a plate · with luggage)
- `주차된 모든 차` · `쓰러진 한 사람` (all parked cars · one fallen person)
- `나는` · `난` (I) at the start of a sentence is the topic; `고장 난 차` · `하늘을 나는 새` (broken-down car · bird flying in the sky) are still checked.
- `개는 사람 옆에` · `이 이미지는 차가` (the dog is next to a person · this image, a car) — particles attached to nouns.
- `여기있는` · `사진에있는` · `화면에보이는` (written without spaces: here-located · in-the-photo · seen-on-screen).

## _asked

- The answer to a clarifying question, `추가 설명: …` (additional explanation), is removed.

## narrowing_phrases

- `문 앞에 있는` (in front of the door) · `처음 10초 동안` (during the first 10 seconds).

## _only_inside

- The `큰` (big) of the truck in `큰길 CCTV에서 큰 트럭` (a big truck on the main-road CCTV) — `큰길` (main road) starts with the same word,
  and the second `큰` is outside the context.

## context_hint

- The `배경:` (context) line — today the prompt line starts with `Background:`.
- Saying only 'where · when it was taken' makes the model write `찍힌 곳·때로 보았다` (treated as where · when it was taken) in the assumptions
  even for `강아지 사진이야` (it's a puppy photo — what was photographed).
- The assumption the line asks for (prompt text): `'…'은 어느 사진·영상인지를 말한 것으로 보았다` ('…' was read as saying which photo · video this is).
- Not given when the user has already answered a clarifying question (`추가 설명`, additional explanation).

## uncovered_modifiers

- Words narrowing by a place · time inside the scene: `문 앞에 있는` · `처음 10초 동안` (in front of the door · during the first 10 seconds).
- Another role the model made from another name in the request: `선반` · `간판` (shelf · sign).
- The answer to a clarifying question is not a modifier: `추가 설명: 개 전체 세기` (additional explanation: count all dogs).
- A word only inside the context part: the `찍은` (taken) of `지난주에 찍은 사진인데 …` (it is a photo taken last week …).
- The same age as in the name: `어린 아이` · `나이 든 어르신` (young child · aged elder).
- `싱크대 앞에 서 있는` (standing in front of the sink) rather than `서 있는` (standing) — the longer one tells what was dropped.

## assemble

- A part containing the name of a target is not treated as context: `카메라 몇 대야?` (how many cameras?).
- The context part is not an 'uncaptured part'.
- The model declared only a fragment (`있는`, that is) — replaced with the one that shows what was dropped (`문 앞에 서 있는`, standing in front of the door).

## backdrop_parts

- The `버스` (bus) of `버스 블랙박스 영상에서 사람 몇 명이야?` (how many people in the bus dashcam video?) is inside the context;
  counting it as dropped would trigger exactly the clarification that `context_hint` sets out to remove.

## _only_in

- `버스 블랙박스 영상에서 버스 옆 사람` (the person next to the bus in the bus dashcam video) — the second `버스` is outside the context.

## unexpressed_hints

- The `7이 들어간` (containing 7) of `7이 들어간 번호판의 차` (the car whose plate contains 7) ↔ plate contains '7'.
- Picked by word shape, so it can be wrong: `17이 들어간` (containing 17) ↔ '7'.

## CONSTRAINT_WORDS · _PLATE_CONCEPT_WORDS · coverage_gaps

- Concrete target words: `자전거` · `오토바이` · `버스` · `트럭` · `승용차` · `번호판` (bicycle · motorcycle · bus · truck · passenger car · license plate).
  `_PLATE_CONCEPT_WORDS` adds `번호판` → plate to the alias words.
- A constraint word like `상업적` (commercial); `CONSTRAINT_WORDS` holds the stem `상업` (Korean part) and `commercial` (English part).
- Measured: Qwen3-14B widened `자전거나 오토바이` (bicycles or motorcycles) to `차량` (vehicles) when counting.
- Words common inside other words are not checked, like the single-syllable `차` (car) inside `주차장` · `차선` (parking lot · lane).
- A word captured as a condition value: `배낭 멘` (wearing a backpack) → bag backpack.
- With a pickup truck condition, `트럭` (truck) is captured too.

## The omission-check messages

`coverage_gaps` · `value_gaps` write `요청의 '<word>' 이(가) …` (the request's '<word>' …) and `grounding_issues` writes
`글자 조건 값 '<value>' 이(가) 요청 문장에 없다 …` (the text condition value '<value>' is not in the request sentence …).
These are the repair feedback the LLM reads on the retry; the user sees the numbered sentence next to each (`issue.*`).
`_GAP_WORD` (`요청의 '(.+?)'`, in `interpret.json`) reads the request's word back from the first two — they change together.

## blocking_gaps

- Answers that correctly translated a compound get caught by the substring search: `손목시계` → wristwatch, `종이비행기` → paper airplane
  (they contain `시계` (clock) and `비행기` (airplane)).

## _value_words

- A 'pickup truck' condition captures both `픽업` (pickup) and `트럭` (truck).
- true · false values do not count as capturing `안경` · `택시` (glasses · taxi).

## _NONE_VALUES · _SKIP_VALUE_WORDS

- Meaningless values: `없음` · `예` · `아니오` (none · yes · no) — of these only `없음` is in the set.
- Short words that cause false hits inside other words: `청` · `캡` · `밴` (inside `청소` · `캡처` · `밴드` — cleaning · capture · band).

## _find_words

- The `은색` (silver) inside `검은색` (black) and the `조끼` (vest) inside `형광 조끼` (hi-vis vest) are not counted separately.

## value_gaps

- Words of the attribute vocabulary: `비니` · `가죽` · `안경` · `배낭` · `헬멧` (beanie · leather · glasses · backpack · helmet).
- Measured: on `빨간색 비니를 쓰고 검정색 가죽 재킷을 입은 사람` (a person wearing a red beanie and a black leather jacket),
  Qwen3-14B dropped the type (beanie) and wrote only the color.
- Asked as 'none': `모자 안 쓴` (not wearing a hat). A target name: `버스 몇 대` (how many buses). Not in the word tables: `레인부츠` (rain boots).
- helmet = true must not count as capturing `안경` · `택시` (glasses · taxi).
- Other words for the same label: `경찰차` = police car.

## _norm · grounding_issues

- `'12가 3456' == '12가3456'` (a plate number with and without the space).
- A small model turned `12가3456` into `123456` (measured with the local model).
