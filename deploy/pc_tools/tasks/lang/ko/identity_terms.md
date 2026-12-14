# tasks/identity_terms.py — the consent wording

`identity_terms.json` next to this file holds the approved Korean wording of the consent screens (terms `TERMS_VERSION`, appendix A of the
terms document `TERMS_DOC`). The module keeps the structure and reads this file next to itself (`json` + `pathlib`, not
`tasks.langdata`, because the public export and the app's tests execute the module from its text).

| key | what it is | used in the code as |
|---|---|---|
| `typed_confirm` | the phrase a Korean screen asks the user to type (동의합니다, "I agree") | `TYPED_CONFIRM`, `TYPED_CONFIRMS["ko"]`, the `typed` of A-2 · A-4 · A-7 |
| `responsibility` | the liability notice of every risky feature (three lines) | `RESPONSIBILITY`, shared by A-1 … A-5 |
| `unblur_responsibility` | the first two lines of the notice for turning face blurring off | `UNBLUR_RESPONSIBILITY` = these two + `RESPONSIBILITY[2]` (the same last line), shared by A-6 · A-7 |
| `consents.<key>` | `title` · `intro` · `points` · `checkbox` of one consent screen | `CONSENTS[<key>]`; the consent key, appendix number, notice and typed phrase are set in the code |
| `legal_review` | "these terms have not been reviewed by legal counsel …" | `public()["legal_review"]` |

`checkbox` is the source text of the f-string the code had, `{TERMS_VERSION}` included; the code fills that field with `TERMS_VERSION`, so the
checkbox cites the version as before.

Changing a word here changes approved legal text: change it only together with a new terms version (`TERMS_VERSION`, consent is asked again)
and the terms documents (`TERMS.md` and its translations, kept in `docs/public/TERMS*.md`). Tests and the public export gate compare the documents with this wording.
