"""Locale catalog integrity and request headers, without calling any LLM or server."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "app_locale_test.json").read_text(encoding="utf-8")
)

import importlib.util
import copy
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('app_locale', ROOT/'deploy/desktop_preview/app_locale.py')
locale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(locale)


class LocaleTest(unittest.TestCase):
    def setUp(self):
        locale.catalog.cache_clear()
        self.addCleanup(locale.catalog.cache_clear)

    def test_invalid_app_language_uses_selected_language_without_accepting_it(self):
        rows = {'messages': {'p2.native.core.unsupported_language': {
            'en': 'Unsupported app language.', 'ko': _KO["text_86dd42146b36"]}}}
        for code, expected in [('ko', _KO["text_86dd42146b36"]), ('en', 'Unsupported app language.')]:
            with self.subTest(language=code), patch.object(locale, 'catalog', return_value=rows), patch.object(locale, 'language', return_value=code):
                for invalid in ('ja', 'zh-CN', '', None, True, ['en']):
                    with self.assertRaises(ValueError) as caught:
                        locale.validate_language(invalid)
                    self.assertEqual(str(caught.exception), expected)
        self.assertEqual(locale.validate_language('ko'), 'ko')
        self.assertEqual(locale.validate_language('en'), 'en')

    def test_catalog_has_only_selected_languages_and_discloses_partial_draft(self):
        data=locale.catalog()
        self.assertEqual(data['sourceLanguage'], 'en')
        self.assertEqual(set(data['languages']),{'ko','en'})
        self.assertGreaterEqual(len(data['messages']),164)
        for key, values in data['messages'].items():
            self.assertEqual(set(values), {'ko','en'}, key)
            self.assertTrue(all(isinstance(value, str) and value.strip()
                                for value in values.values()), key)
        self.assertIn('notice.missing_choice', data['messages'])
        self.assertIn('notice.missing_input', data['messages'])
        self.assertEqual(data['languages']['en']['coverage'],'core-workflows')
        self.assertFalse(data['languages']['en']['reviewed'])
        self.assertIn('draft',data['languages']['en']['attribution'])

    def test_typed_parameters_and_deterministic_fallback_do_not_lose_unfilled_values(self):
        self.assertEqual(locale.text('shell.loading_role',{'role':'Developer'},locale='en'),'Loading Developer workspace…')
        self.assertIn('{role}',locale.text('shell.loading_role',locale='en'))
        with patch.object(locale,'catalog',return_value={'messages':{'ko_only':{'ko':_KO["text_ea3252281bc3"]},'en_only':{'en':'English'}}}):
            self.assertEqual(locale.text('ko_only',locale='en'),_KO["text_ea3252281bc3"])
            self.assertEqual(locale.text('en_only',locale='ko'),'English')
            self.assertEqual(locale.text('absent',locale='en',fallback='safe'),'safe')

    def test_language_headers_and_response_language_do_not_replace_server_text(self):
        self.assertEqual(locale.request_headers('en'),{'Accept-Language':'en'})
        self.assertEqual(locale.request_headers('ja'),{'Accept-Language':'ko'})
        self.assertEqual(locale.response_language({'content-language':'en, ko'}),'en')
        self.assertIsNone(locale.response_language({'unrelated':'secret'}))
        for invalid in (None,True,['en'],'en-US','zh-Hant'):
            with self.assertRaises(ValueError): locale.validate_language(invalid)

    def test_catalog_parameters_match_between_korean_and_english(self):
        for key, rows in locale.catalog()['messages'].items():
            parameters=lambda text: set(re.findall(r'\{([a-zA-Z0-9_]+)\}',text))
            self.assertEqual(parameters(rows['ko']),parameters(rows['en']),key)


class SplitCatalogTest(unittest.TestCase):
    def setUp(self):
        locale.catalog.cache_clear()
        self.addCleanup(locale.catalog.cache_clear)
        self.directory = tempfile.TemporaryDirectory(prefix='efantas-locale-data-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.ui = self.root / 'deploy/ops_web/static/desktop'
        self.documents = {
            code: {'version': 1, 'language': code,
                   'metadata': {'label': code, 'locale': {'en': 'en-US', 'ko': 'ko-KR'}[code],
                                'coverage': 'test-fixture', 'reviewed': False},
                   'messages': {'greeting': {'en': 'Hello {name}', 'ko': _KO["text_a57ecfc051cb"]}[code],
                                'analysis.value.fire truck': {'en': 'Fire truck', 'ko': _KO["text_f81b9eab297d"]}[code]}}
            for code in ('en', 'ko')}
        self.write(self.ui)

    def write(self, base, documents=None):
        for code, document in (documents or self.documents).items():
            path = base / 'locales' / f'{code}.js'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'globalThis.EfantasLocale_{code} = '
                            + json.dumps(document, ensure_ascii=False) + ';\n', encoding='utf-8')

    def test_source_and_frozen_paths_load_only_their_own_bundles(self):
        fake_module = self.root / 'deploy/desktop_preview/app_locale.py'
        frozen = self.root / 'frozen'
        other = copy.deepcopy(self.documents)
        other['en']['messages']['greeting'] = 'Bundled {name}'
        self.write(frozen / 'desktop-ui', other)
        with patch.object(locale, '__file__', str(fake_module)), patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(locale.text('greeting', {'name': 'A'}, locale='en'), 'Hello A')
            data = locale.catalog()
            self.assertEqual(list(data['languages']), ['ko', 'en'])
            self.assertEqual(data['sourceLanguage'], 'en')
            self.assertEqual(data['languages']['en'], self.documents['en']['metadata'])
            self.assertEqual(data['messages']['analysis.value.fire truck'], {'ko': _KO["text_f81b9eab297d"], 'en': 'Fire truck'})
        locale.catalog.cache_clear()
        with patch.object(locale, '__file__', str(fake_module)), patch.object(sys, 'frozen', True, create=True), patch.object(sys, '_MEIPASS', str(frozen), create=True):
            self.assertEqual(locale.text('greeting', {'name': 'B'}, locale='en'), 'Bundled B')

    def test_missing_translation_falls_back_without_rewriting_or_evaluating_values(self):
        del self.documents['ko']['messages']['greeting']
        self.write(self.ui)
        data = locale.load_catalog(self.ui)
        with patch.object(locale, 'catalog', return_value=data):
            self.assertEqual(locale.text('greeting', {'name': '<script>{remaining}</script>'}, locale='ko'),
                             'Hello <script>{remaining}</script>')
            self.assertEqual(locale.text('greeting', locale='ko'), 'Hello {name}')
            self.assertEqual(locale.text('missing', locale='en', fallback='safe'), 'safe')

    def test_missing_file_or_appended_program_is_rejected_and_never_executed(self):
        path = self.ui / 'locales/ko.js'
        original = path.read_text()
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            locale.load_catalog(self.ui)
        marker = self.root / 'executed'
        for bad in ('globalThis.EfantasLocale_en = {};',
                    original + f'__import__("pathlib").Path({str(marker)!r}).touch();',
                    original[:-2] + '\n',
                    'globalThis.EfantasLocale_ko = (() => ({}))();'):
            with self.subTest(payload=bad[:45]):
                path.write_text(bad)
                with self.assertRaises(ValueError):
                    locale.load_catalog(self.ui)
                self.assertFalse(marker.exists())

    def test_malformed_data_is_rejected_before_any_message_is_published(self):
        variants = [
            ('root-array', 'en', []),
            ('extra-root', 'en', {**self.documents['en'], 'path': '../other.js'}),
            ('bool-version', 'en', {**self.documents['en'], 'version': True}),
            ('wrong-version', 'en', {**self.documents['en'], 'version': 2}),
            ('wrong-language', 'ko', {**self.documents['ko'], 'language': 'en'}),
            ('missing-metadata', 'ko', {k: v for k, v in self.documents['ko'].items() if k != 'metadata'}),
            ('metadata-array', 'ko', {**self.documents['ko'], 'metadata': []}),
            ('metadata-extra', 'ko', {**self.documents['ko'], 'metadata': {**self.documents['ko']['metadata'], 'arbitrary': 'value'}}),
            ('metadata-empty', 'ko', {**self.documents['ko'], 'metadata': {**self.documents['ko']['metadata'], 'label': ' '}}),
            ('metadata-reviewed', 'ko', {**self.documents['ko'], 'metadata': {**self.documents['ko']['metadata'], 'reviewed': 'true'}}),
            ('metadata-attribution', 'en', {**self.documents['en'], 'metadata': {**self.documents['en']['metadata'], 'attribution': {}}}),
            ('messages-array', 'en', {**self.documents['en'], 'messages': []}),
            ('empty-source', 'en', {**self.documents['en'], 'messages': {}}),
            ('unknown-translation', 'ko', {**self.documents['ko'], 'messages': {'not.in.english': _KO["text_b73accca8a4a"]}}),
            ('nonstring-value', 'en', {**self.documents['en'], 'messages': {'greeting': 3}}),
            ('blank-value', 'ko', {**self.documents['ko'], 'messages': {'greeting': ' '}}),
            ('blank-id', 'en', {**self.documents['en'], 'messages': {'': 'Invalid'}}),
            ('padded-id', 'en', {**self.documents['en'], 'messages': {' greeting': 'Invalid'}}),
        ]
        variants.extend((f'reserved-{key}', 'en', {**self.documents['en'], 'messages': {key: 'Invalid'}})
                        for key in ('__proto__', 'prototype', 'constructor'))
        for name, code, bad in variants:
            with self.subTest(name=name):
                documents = copy.deepcopy(self.documents)
                documents[code] = bad
                self.write(self.ui, documents)
                with self.assertRaises(ValueError):
                    locale.load_catalog(self.ui)

    def test_failed_load_is_not_cached_and_fixed_bundle_can_be_retried(self):
        with patch.object(locale, '__file__', str(self.root / 'deploy/desktop_preview/app_locale.py')), patch.object(sys, 'frozen', False, create=True):
            (self.ui / 'locales/en.js').unlink()
            with self.assertRaises(FileNotFoundError):
                locale.catalog()
            self.write(self.ui)
            self.assertEqual(locale.text('greeting', {'name': 'A'}, locale='en'), 'Hello A')

    def test_ecmascript_whitespace_is_blank_in_both_renderers(self):
        whitespace = ('\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680'
                      '\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a'
                      '\u2028\u2029\u202f\u205f\u3000\ufeff')
        for char in whitespace:
            for field in ('message', 'id', 'metadata'):
                with self.subTest(codepoint=hex(ord(char)), field=field):
                    documents = copy.deepcopy(self.documents)
                    if field == 'message':
                        documents['ko']['messages']['greeting'] = char
                    elif field == 'id':
                        documents['en']['messages'][char + 'extra'] = 'Extra'
                    else:
                        documents['ko']['metadata']['label'] = char
                    self.write(self.ui, documents)
                    with self.assertRaises(ValueError):
                        locale.load_catalog(self.ui)

    def test_python_only_whitespace_remains_literal_as_in_javascript(self):
        for char in ('\u0085', '\u001c', '\u001d', '\u001e', '\u001f'):
            with self.subTest(codepoint=hex(ord(char))):
                documents = copy.deepcopy(self.documents)
                for code in ('en', 'ko'):
                    documents[code]['messages'] = {char + 'key': char}
                    documents[code]['metadata']['label'] = char
                self.write(self.ui, documents)
                data = locale.load_catalog(self.ui)
                self.assertEqual(data['messages'], {char + 'key': {'ko': char, 'en': char}})
                self.assertEqual(data['languages']['ko']['label'], char)

    def test_wrapper_accepts_javascript_whitespace_but_remains_fixed_json(self):
        path = self.ui / 'locales/ko.js'
        original = path.read_text()
        for char in ('\ufeff', '\u2028', '\u2029', '\u00a0'):
            with self.subTest(accepted=hex(ord(char))):
                path.write_text(char + original + char)
                self.assertEqual(locale.load_catalog(self.ui)['messages']['greeting']['ko'], _KO["text_a57ecfc051cb"])
        for char in ('\u0085', '\u001c', '\u001d', '\u001e', '\u001f'):
            with self.subTest(rejected=hex(ord(char))):
                path.write_text(char + original + char)
                with self.assertRaises(ValueError):
                    locale.load_catalog(self.ui)


if __name__=='__main__':
    unittest.main()
