[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# Scenario packs

Scenario packs are **input data**, not separate application code. They describe targets, attributes, regions, relations, and auxiliary states for the request → model selection → layer placement → execution → report flow.

## Start here

```bash
python3 deploy/pc_tools/domains.py --list
python3 deploy/pc_tools/domains.py --self-test
```

Run these commands from the repository root. `deploy/pc_tools/domains.py` resolves `DOMAIN_DIR` to this folder.

## Pack layout

| Layout | Meaning |
|---|---|
| `scenarios/<name>.json` | Active flat domain definition |
| `scenarios/<name>/domain.json` | Nested definition supported by the loader; a same-name flat definition takes precedence |
| `scenarios/<name>/queries/` | Example requests/specifications |
| `scenarios/<name>/README.md` | Pack-specific guidance and limitations |

The 2026-09-15 reorganization moved former `deploy/pc_tools/domains/` definitions and `query_spec_*.json` examples here. Flat definitions currently coexist with example folders. Before moving a definition into `domain.json`, confirm that consumers, including the desktop sample fixture, copy `*/domain.json` as well as flat `*.json` files.

## Included packs

| Pack | Definition | Examples and scope |
|---|---|---|
| [Urban street](urban_street/README.md) | `urban_street.json` | Pedestrians, vehicles, and `riding`; `queries/{scenario1,llm_hivis_example,test_green}.json` |
| Warehouse demo | `warehouse_demo.json` | Domain-loader example |
| [License plate](license_plate/README.md) | `license_plate.json` | Object detection pack introduced 2026-09-16; its original detector-only route does not perform OCR |
| [Pothole](pothole/README.md) | No definition file | Historical exploration and required integration work; not a ready-to-run pack |

The pack notes document their own execution paths and dated findings. They do not override capabilities advertised by the current common-task server.

## Authoring rules

- Use target `kind: attributed` for attribute-group decisions, such as people or vehicles. Use `kind: object` for detection-only targets, such as a plate; object targets use `groups: {}` and `regions: {"full": 1.0}`.
- Do not add Python files here. Implement reusable algorithms with domain-neutral names in `deploy/pc_tools` or `deploy/jetson_active`, then reference them from the pack data.
- An `impl` value names a registered implementation in `domains.py` (`RELATION_IMPLS` or `AUX_IMPLS`). Implement and register a new algorithm before referring to its name.
- Ids (the pack, its targets, relations and auxiliary groups) are text of at most 200 characters, and each pack id is listed once across files (a copy that keeps another pack's id is left out). Descriptions are text of at most 4,000 characters, display names at most 200, `label_ko` is text, and `exclude_aux` is a list or an object of auxiliary-group names. A pack that breaks a rule, or whose listed summary is nested deeper than 32 levels or larger than 1 MiB, is left out of the list with its reason; the other packs stay.

## Language overlays

Pack files are written in English. The words of the server's language — display names, the `aliases` and `request_keywords` that request interpretation matches, descriptions, notes, report guidance, and example requests — are language data in `deploy/pc_tools/tasks/lang/<language>/domains/`, at the path the file has under this folder (`urban_street.json` → `domains/urban_street.json`, `urban_street/queries/scenario1.json` → `domains/urban_street/queries/scenario1.json`). `deploy/pc_tools/domains.py` merges the overlay of the server's language (Korean in this release) whenever it reads a file of this folder, and `make_query.py --spec` reads the query examples the same way.

Merge rules (`domains.merge`):

- Two objects merge key by key. A key of the pack keeps its place and takes the overlay's value; when both values are objects, they merge the same way.
- A key that only the overlay has is taken only when its value is text: a name in the server's language that the pack has no slot for. It goes in front of the pack's keys, in the overlay's order, so `display_name` still reads `{"ko": …, "en": …}`. Any other part that only the overlay has (an object or a list whose place the pack no longer has, such as the words of a removed or renamed target, group or relation) is left out, so it cannot make the pack invalid.
- An overlay list replaces the pack's list whole (a translation, such as `requests`), unless it holds the entry `"$pack"`: then the pack's own entries go in at that place, in the pack's order. The word lists (`aliases`, `request_keywords`) use it, so the overlay holds only the Korean words and an English word added to or removed from the pack counts.
- Text, numbers, true/false and null replace the pack's value when that is one of those too. When the kinds differ (an object over a list, a list over text), the pack's value stands.
- An overlay cannot remove a key. Validation runs on the merged pack.
- The overlay is read each time a file is read, like the pack, so an edit counts without a restart. A broken overlay leaves its pack out of the list with the reason, as a broken pack file does.
- A pack in the user folder (`$EFANTAS_HOME/domains`) never has an overlay and is read as written; so is a pack without an overlay file.
- The server language's overlay is merged whole. Every other shipped language gives only its words — its display names and the word lists `aliases` and `request_keywords` (`domains.words_only`) — so a Korean request is understood on an English server and the merged words and the attribute configuration hash are the same on every server; descriptions, notes, report guidance and example requests follow the server's language.

The list API (`/api/domains`) shows the merged words and, for a pack with an overlay, also sends its descriptions in the other language as `source` (`language`, `description`, and the `relations` and `aux_groups` descriptions by id; `domains.list_entry`): on a Korean server the pack's own English words, on an English server the Korean ones. An app whose language is `source.language` shows the pack description from it; no screen shows the relation and auxiliary-group descriptions yet. Names need no such field: `display_name` already holds every language.

When you change a shipped pack, keep its English values in the pack (`display_name.en`, an English `description`, the English aliases and keywords) and its Korean words in the overlay. A list whose entries are all Korean stays in the pack as an empty list, so the key keeps its place. When you remove or rename a target, group or relation, or change an English text that has a Korean text, change the overlay too. `python3 deploy/pc_tools/domains.py --self-test` (run by `deploy/pc_tools/test_domains.py`) checks that every shipped pack has no Hangul, validates on its own, has an overlay, has its file or folder name as its id and has English words of its own wherever its overlay has a description, and that every overlay fits its pack (`domains.overlay_drift`: no part without a place in the pack, no part of another kind, no English word repeated from the pack's list).
