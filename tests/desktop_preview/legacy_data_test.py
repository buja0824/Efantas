"""Historical wire data is separate from UI messages and loaded without execution."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
_KO = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'ko' /
                  'legacy_data_test.json').read_text(encoding='utf-8'))
spec = importlib.util.spec_from_file_location('locale_x', ROOT / 'deploy/desktop_preview/app_locale.py')
locale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(locale)


class LegacyDataTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-legacy-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ui = self.root / 'deploy/ops_web/static/desktop'
        self.docs = {code: {'version': 1, 'language': code,
                           'metadata': {'label': code, 'locale': code, 'coverage': 'fixture', 'reviewed': False},
                           'messages': {'display': _KO['display_text'] if code == 'ko' else 'Current {value}'}}
                     for code in ('ko', 'en')}
        self.docs['ko']['legacy'] = {'wire.marker': _KO['wire_text']}
        self.write()
        self.addCleanup(locale.catalog.cache_clear)
        self.addCleanup(locale._legacy_catalog.cache_clear)

    def write(self, base=None, docs=None):
        for code, value in (docs or self.docs).items():
            path = (base or self.ui) / 'locales' / (code + '.js')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'globalThis.EfantasLocale_{code} = ' + json.dumps(value, ensure_ascii=False) + ';\n', encoding='utf-8')
        locale.catalog.cache_clear()
        locale._legacy_catalog.cache_clear()

    def source(self):
        return patch.object(locale, '__file__', str(self.root / 'deploy/desktop_preview/app_locale.py'))

    def test_source_is_fixed_and_does_not_join_ui_messages_or_interpolate(self):
        with self.source(), patch.object(sys, 'frozen', False, create=True):
            for language in ('ko', 'en'):
                with patch.object(locale, 'language', return_value=language):
                    self.assertEqual(locale.legacy_text('wire.marker'), _KO['wire_text'])
                    self.assertNotIn('wire.marker', locale.catalog()['messages'])
                    self.assertEqual(locale.text('wire.marker', {'value': 'changed'}, fallback='unknown'), 'unknown')

    def test_missing_data_and_unknown_keys_never_fall_back_to_messages(self):
        del self.docs['ko']['legacy']
        self.write()
        with self.source(), patch.object(sys, 'frozen', False, create=True):
            for key in ('wire.marker', 'display', 'constructor', None, ['wire.marker']):
                self.assertIsNone(locale.legacy_text(key))
            self.assertEqual(set(locale.catalog()['messages']), {'display'})

    def test_malformed_legacy_data_is_rejected_instead_of_reinterpreted(self):
        for value in (None, [], True, 'text', {'key': []}, {'key': ''}, {'key': '  '},
                      {'constructor': 'text'}, {'bad key': 'text'}, {'__proto__': 'text'}):
            with self.subTest(value=value):
                self.docs['ko']['legacy'] = value
                self.write()
                with self.assertRaises(ValueError):
                    locale.load_catalog(self.ui)

    def test_unexpected_fields_and_english_legacy_data_remain_invalid(self):
        for code, field in (('en', 'legacy'), ('ko', 'unknown'), ('en', 'unknown')):
            with self.subTest(code=code, field=field):
                docs = copy.deepcopy(self.docs)
                docs[code][field] = {'wire.marker': 'Historical text'}
                self.write(docs=docs)
                with self.assertRaises(ValueError):
                    locale.load_catalog(self.ui)

    def test_frozen_lookup_uses_only_its_bundle(self):
        bundled = self.root / 'bundle'
        docs = copy.deepcopy(self.docs)
        docs['ko']['legacy']['wire.marker'] = _KO['different_wire_text']
        self.write(bundled / 'desktop-ui', docs)
        with self.source(), patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(locale.legacy_text('wire.marker'), _KO['wire_text'])
        with self.source(), patch.object(sys, 'frozen', True, create=True), patch.object(sys, '_MEIPASS', str(bundled), create=True):
            self.assertEqual(locale.legacy_text('wire.marker'), _KO['different_wire_text'])

    def test_data_is_not_executed_as_a_script(self):
        marker = self.root / 'must-not-exist'
        path = self.ui / 'locales/ko.js'
        path.write_text(path.read_text(encoding='utf-8') + f'Path({str(marker)!r}).touch();', encoding='utf-8')
        with self.assertRaises(ValueError):
            locale.load_catalog(self.ui)
        self.assertFalse(marker.exists())


if __name__ == '__main__':
    unittest.main()
