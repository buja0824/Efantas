"""Standalone installer English source retains its shipped Korean output."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "installer_source_test.json").read_text(encoding="utf-8")
)

import contextlib
import ast
import io
import os
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('manager_x', ROOT / 'deploy/desktop_preview/packaging/install_manager.py')
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
BASE = json.loads((Path(__file__).parent / 'fixtures/ko/installer_copy.json').read_text())


class InstallerSourceTest(unittest.TestCase):
    def setUp(self):
        # Text lookup has no service/filesystem effects and works without Qt.
        self.manager = manager.Manager.__new__(manager.Manager)

    def test_all_previous_messages_preserve_korean_and_english(self):
        for ko, en in BASE['EN_MESSAGES'].items():
            for lang, expected in [('ko', ko), ('en', en)]:
                with self.subTest(message=en, language=lang):
                    self.manager.language = lang
                    self.assertEqual(self.manager.text(en), expected)
                    self.assertEqual(self.manager.text(ko), expected)

    def test_prefixes_keep_the_original_diagnostic_suffix(self):
        suffix = _KO["text_af882f75097e"]
        for ko, en in BASE['EN_PREFIXES'].items():
            for lang, expected in [('ko', ko), ('en', en)]:
                with self.subTest(prefix=en, language=lang):
                    self.manager.language = lang
                    self.assertEqual(self.manager.text(en + suffix), expected + suffix)
                    self.assertEqual(self.manager.text(ko + suffix), expected + suffix)

    def test_device_mode_ids_and_korean_names_do_not_change(self):
        for lang, names in [('ko', BASE['MODES']), ('en', BASE['MODE_NAMES_EN'])]:
            self.manager.language = lang
            self.assertEqual(set(manager.MODES), set(names))
            for key, text in names.items():
                self.assertEqual(self.manager.mode_name(key), text)

    def test_unknown_dependency_errors_stay_original_in_both_languages(self):
        raw = _KO["text_d76d7d1258ad"]
        for lang in ('ko', 'en'):
            self.manager.language = lang
            self.assertEqual(self.manager.text(raw), raw)

    def test_cli_help_uses_explicit_language_without_opening_installation(self):
        for args, expected in [(['--help'], _KO["text_ff8ca25d7afc"]), (['--help', '--language=en'], 'Manage Efantas'), (['--language', 'ko', '--help'], _KO["text_ff8ca25d7afc"])]:
            output = io.StringIO()
            with patch.dict(os.environ, {'EFANTAS_INSTALLER_LANGUAGE': 'ko'}), patch.object(manager.sys, 'argv', ['manager', *args]), patch.object(manager, 'Manager') as constructor, contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit) as caught:
                    manager.main()
            self.assertEqual(caught.exception.code, 0)
            constructor.assert_not_called()
            self.assertIn(expected, output.getvalue())

    def test_cli_port_rejection_keeps_language_and_writes_nothing(self):
        for code, expected in [('ko', _KO["text_441bee2e5810"]), ('en', 'Use a port from 1 to 65535')]:
            output = io.StringIO()
            with patch.object(manager.sys, 'argv', ['manager', '--port', '65536', '--language', code]), patch.object(manager, 'Manager') as constructor, contextlib.redirect_stderr(output):
                with self.assertRaises(SystemExit) as caught:
                    manager.main()
            self.assertEqual(caught.exception.code, 2)
            constructor.assert_not_called()
            self.assertIn(expected, output.getvalue())

    def test_removal_confirmation_tokens_remain_literal(self):
        korean_token = ast.literal_eval(_KO["text_b9a5f217c256"].rsplit('else ', 1)[1])
        self.manager.root = Path('/synthetic-installation')
        self.manager.data = {'servers': {}}
        self.manager.lock = contextlib.nullcontext
        self.manager.remove = Mock()
        for language, token in [('ko', korean_token), ('en', 'REMOVE')]:
            for supplied, accepted in [(token, True), ('incorrect', False)]:
                self.manager.remove.reset_mock()
                with patch.dict(os.environ, {}), patch.object(manager, 'Manager', return_value=self.manager), \
                        patch.object(manager.sys, 'argv', ['manager', '--remove', 'app', '--language', language]), \
                        patch('builtins.input', return_value=supplied), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(manager.main(), 0)
                self.assertEqual(self.manager.remove.called, accepted)
        for lang, expected in [('ko', _KO["text_b9a1ca80896d"]), ('en', 'Type REMOVE to remove: ')]:
            self.manager.language = lang
            self.assertEqual(self.manager.text('Type REMOVE to remove: '), expected)


if __name__ == '__main__':
    unittest.main()
