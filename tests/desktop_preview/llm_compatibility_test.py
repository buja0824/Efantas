"""Public registry parsing; no network, credentials or registry mutation."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "llm_compatibility_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('llm_compatibility_tested',
                                            ROOT / 'deploy/desktop_preview/llm_compatibility.py')
compatibility = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compatibility)


def entry(**values):
    result = {'kind': 'external', 'provider': 'anthropic', 'model': 'claude-test-model',
              'level': 'verified', 'date': '2026-10-09', 'pipeline': '932431d',
              'interface': _KO["text_67a147462e1c"],
              'settings': {'reasoning_effort': None},
              'interpret': {'passed': 15, 'total': 15, 'avg_s': 2.8},
              'compat': {'passed': 13, 'total': 13},
              'cost_usd': {'per_interpret': 0.00063}}
    result.update(values)
    return result


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='efantas-llm-registry-')
        self.path = Path(self.directory.name) / 'public-registry.json'

    def tearDown(self):
        self.directory.cleanup()

    def write(self, rows):
        self.path.write_text(json.dumps({'entries': rows}), encoding='utf-8')

    def test_public_scores_and_scope_without_raw_failures(self):
        raw = entry()
        raw['interpret']['failures'] = ['not-a-real-key']
        raw['settings']['unexpected_key'] = 'not-a-real-key'
        self.write([raw])
        before = self.path.read_bytes()
        rows = compatibility.load_registry(self.path)
        self.assertEqual(rows[0]['provider'], 'claude')
        self.assertEqual(compatibility.model_choices(rows, 'claude'),
                         [('claude-test-model', _KO["text_a6c5fe2ec572"])])
        text = compatibility.describe(rows, 'claude', 'claude-test-model')
        for expected in ('15/15', '13/13', '2026-10-09', _KO["text_51bd203686e1"],
                         'Chat Completions', _KO["text_4a9d2708dbde"], _KO["text_44b90b0c3a88"], '$0.000630', '932431d'):
            self.assertIn(expected, text)
        self.assertNotIn('not-a-real-key', text)
        self.assertNotIn('—', text)
        self.assertEqual(before, self.path.read_bytes())

    def test_multiple_settings_remain_visible_in_one_model_choice(self):
        self.write([entry(settings={'reasoning_effort': 'low'}),
                    entry(settings={'reasoning_effort': 'none'}, level='usable',
                          compat={'passed': 12, 'total': 13})])
        rows = compatibility.load_registry(self.path)
        choices = compatibility.model_choices(rows, 'claude')
        self.assertEqual(len(choices), 1)
        self.assertIn(_KO["text_bf3e8319cc45"], choices[0][1])
        text = compatibility.describe(rows, 'claude', choices[0][0])
        for expected in (_KO["text_2dc76996ace6"], _KO["text_dd17ff40f359"], _KO["text_2039a2438e53"], _KO["text_341334251ca9"], '12/13'):
            self.assertIn(expected, text)

    def test_custom_model_and_absent_registry_are_unknown(self):
        self.assertEqual(compatibility.load_registry(self.path), [])
        self.write([entry()])
        text = compatibility.describe(compatibility.load_registry(self.path), 'claude', 'custom-model')
        self.assertIn(_KO["text_fb3ba22f1be9"], text)
        self.assertNotIn(_KO["text_4b629c26826a"], text)
        self.assertEqual(compatibility.model_choices([], 'claude'), [])

    def test_malformed_oversized_and_non_json_data_are_safe(self):
        for content in ('{invalid', '{}', '{"entries":{}}', '\udcff',
                        '{"entries":' + '[' * 1200):
            self.path.write_bytes(content.encode('utf-8', errors='surrogatepass'))
            self.assertEqual(compatibility.load_registry(self.path), [])
        with patch.object(compatibility, 'MAX_BYTES', 16):
            self.write([entry()])
            self.assertEqual(compatibility.load_registry(self.path), [])

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO unavailable')
    def test_fifo_is_not_opened_as_a_blocking_json_stream(self):
        os.mkfifo(self.path)
        self.assertEqual(compatibility.load_registry(self.path), [])

    def test_only_valid_external_measurements_can_receive_a_grade(self):
        invalid = [entry(kind='local'), entry(provider=['claude']), entry(level={}),
                   entry(model='<script>'), entry(date='2026-13-99'),
                   entry(interpret={'passed': True, 'total': 15}),
                   entry(compat={'passed': 14, 'total': 13}), entry(interface='path\nvalue'),
                   entry(interface='path\udcffvalue'), entry(interface='path\u202evalue'),
                   entry(settings={'reasoning_effort': 'apply-secret-setting'})]
        self.write(invalid + [entry()])
        rows = compatibility.load_registry(self.path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['model'], 'claude-test-model')

    def test_bundle_registry_precedes_checkout_and_invalid_does_not_fall_through(self):
        source = Path(self.directory.name) / 'source.json'
        source.write_text(json.dumps({'entries': [entry(model='source-model')]}), encoding='utf-8')
        self.write([entry(model='bundle-model')])
        with patch.object(compatibility, 'registry_paths', return_value=(self.path, source)):
            self.assertEqual(compatibility.load_registry()[0]['model'], 'bundle-model')
            self.path.write_text('{}', encoding='utf-8')
            self.assertEqual(compatibility.load_registry(), [])
            self.path.unlink()
            self.assertEqual(compatibility.load_registry()[0]['model'], 'source-model')

    def test_real_readonly_registry_excludes_local_records(self):
        rows = compatibility.load_registry(ROOT / 'deploy/pc_tools/llm_verified.json')
        self.assertGreater(len(rows), 0)
        self.assertEqual(set(record['provider'] for record in rows), {'claude', 'gemini', 'openai'})
        self.assertIn('gemini-3.6-flash', [model for model, _ in compatibility.model_choices(rows, 'gemini')])

    def test_retired_records_are_not_offered(self):
        self.write([entry(model='claude-current-model'),
                    entry(model='claude-retired-model', retired={'date': '2026-12-11', 'note': 'Shut down'})])
        self.assertEqual([model for model, _ in compatibility.model_choices(compatibility.load_registry(self.path), 'claude')],
                         ['claude-current-model'])
        rows = compatibility.load_registry(ROOT / 'deploy/pc_tools/llm_verified.json')
        offered = [model for provider in ('openai', 'gemini') for model, _ in compatibility.model_choices(rows, provider)]
        for gone in ('gpt-5-mini', 'gemini-2.5-flash', 'gemini-3.5-flash', 'gemini-3.7-flash'):
            self.assertNotIn(gone, offered)


if __name__ == '__main__':
    unittest.main()
