# Desktop test fixtures

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

Keep test logic in Python or JavaScript and localized inputs and expected text in `ko/*.json`. These files are test data, not the app's translation catalog.

| Data | Use |
|---|---|
| `<test-stem>.json` | Exact Korean requests, responses, labels and regex patterns used by the matching test. |
| Existing baseline snapshots | Preserve the recorded behavior and provenance of earlier versions. |
| `locale_harness.cjs` | Load the real app language data for renderer tests. |

Load data relative to the test's own file, not the working directory. Preserve spaces, newlines, punctuation, HTML escaping and regex flags. Keep executable code and assertions in the test source. Do not generate expected values from the implementation under test.

For a behavior change, update the relevant fixture and test together and explain the changed expectation. A data-only move must preserve every original value and assertion.

Run the data check from the repository root:

```bash
python3 tests/desktop_preview/fixture_integrity_test.py
```

It checks strict UTF-8 JSON, duplicate keys, text-only extracted data and Python lookup keys. Required-file checks cover the extracted Python `_KO` loaders and direct CJS `require` loaders; existing baseline snapshots are checked by their own tests. Also run the affected Python or Node tests; this check does not replace them. Include the complete `fixtures` directory when copying or exporting tests.
