# Korean data of `tasks/service.py`

The result summary's Korean grammar helpers keep their logic in `service.py`; the Korean characters they use (counters, particles, display names) are in `tasks/lang/ko/service.json`. These notes explain them with Korean examples and English glosses.

## UNITS · UNIT_ANIMAL · UNIT_THING (`_unit`)

Counters that follow a number in Korean: `명` (myeong — people), `대` (dae — vehicles and machines), `마리` (mari — animals). A detector class in `UNITS` takes its counter; any other name takes `마리` when it ends in one of `ANIMAL_WORDS` (open-vocabulary names such as "golden retriever"), otherwise `개` (gae — the general counter for things).

## DISPLAY (`_display`)

Korean display names of detector classes: `사람` (person), `차량` (vehicle), `자동차` (car), `트럭` (truck), `버스` (bus), `오토바이` (motorbike), `자전거` (bicycle), `개` (dog), `고양이` (cat), `지게차` (forklift). A name the user wrote in Korean (it contains Hangul syllables, `HANGUL`) stays as written, so `작업자` (worker) is not changed into `사람` (person).

## JOSA_I_GA · JOSA_EUL_REUL · JOSA_EURO_RO (`_josa`, `_batchim`)

Particle pairs, as [form after a final consonant, form after a vowel]: `이` / `가` (i / ga — subject), `을` / `를` (eul / reul — object), `으로` / `로` (euro / ro — 'as', 'by').

- A word whose last Hangul syllable has a final consonant (batchim) takes the first form: `3명을` (3 people, object) but `2대를` (2 vehicles, object); `3명으로` but `2대로`.
- `(ord(c) - 0xAC00) % 28` is the final-consonant index of a Hangul syllable: 0 means none. In the pair `으로` / `로`, index 8 — rieul (ㄹ) — takes `로` like a vowel: `1줄로` (as 1 line).
- A word that does not end in a Hangul syllable (an empty word, a digit, a Latin name) counts as ending in a vowel.

## UNIT_PLATE · UNIT_TEXT_LINE · OBJ_PLATE · OBJ_TEXT_LINE (`_reading_summary_msg`)

The text-reading summary counts plates with `개` (gae), followed by the object particle `를` (`3개를`), and lines of text with `줄` (jul), followed by `을` (`3줄을`).
