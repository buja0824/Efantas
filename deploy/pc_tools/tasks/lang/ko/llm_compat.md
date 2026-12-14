# LLM compatibility test: Korean data and examples

Data: `llm_compat.json`, read by `deploy/pc_tools/llm_compat.py`.

## SENTENCE_END (`_sentences`)

`(?<=[.!?。다요])\s+|\n+`: a sentence of a generated report or answer ends after `.` `!` `?` `。`, or after the final
syllable `다` (the declarative ending, as in `확인했습니다` "confirmed") or `요` (the polite ending, as in `없어요`
"there is none"), when spaces follow; a line break also ends one. Pieces of 3 characters or fewer are not counted.

- `정문에서 확인했습니다. 확신도 0.86입니다.\n현장 확인을 권합니다.` (Confirmed at the main gate. The confidence is
  0.86. An on-site check is advised.) → 3 sentences
