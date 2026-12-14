"""Native copy keeps Korean output, current-language choices and authority boundaries."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_shell_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('shell_' + name, ROOT/'deploy/desktop_preview'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


locale = load('app_locale')
profiles = load('connection_profiles')
installation = load('installation')
startup = load('startup')
settings = load('settings')
region = load('screen_region')
capture = load('app_capture')
connection = load('connection_dialog')


from connection_test_isolation import isolate_connection_discovery

class NativeShellCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        locale.set_language('ko')
        self.addCleanup(locale.set_language, 'ko')
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-native-copy-')
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        isolate_connection_discovery(self, connection)

    def test_profile_errors_translate_without_changing_identity_or_stored_names(self):
        raw = {'name': _KO["text_d6379ec89fb0"], 'method': 'ssh', 'ssh_host': 'host.example', 'ssh_user': 'operator'}
        baseline = profiles.normalize(raw)
        identifier = profiles.identity(raw)
        for language, message in [('ko', _KO["text_93a9f938ce11"]), ('en', 'Server port must be a number between 1 and 65535.')]:
            locale.set_language(language)
            self.assertEqual(profiles.normalize(raw), baseline)
            self.assertEqual(profiles.identity(raw), identifier)
            with self.assertRaises(ValueError) as error:
                profiles.local_origin('http://localhost:0')
            self.assertEqual(str(error.exception), message)
        self.assertEqual(profiles.normalize({'origin': 'http://localhost:8790'})['name'], _KO["text_1dd45c3583c4"])

    def test_installation_labels_follow_language_after_import_without_rewriting_receipt(self):
        folder = self.home/'product'
        folder.mkdir()
        receipt = {'schema': 1, 'root': str(folder), 'version': 'fixture', 'servers': {'local': {'status': 'installed', 'port': 8790}}}
        receipt_path = folder/'installation.json'
        receipt_path.write_text(json.dumps(receipt))
        before = receipt_path.read_bytes()
        for language, label in [('ko', _KO["text_3a30ae7d66b7"]), ('en', 'Analysis server on this PC'), ('ko', _KO["text_3a30ae7d66b7"])]:
            locale.set_language(language)
            with patch.object(installation, 'receipts', return_value=[receipt]):
                result = installation.snapshot()
                candidates = installation.local_candidates()
            self.assertEqual(result['items'][0]['servers'][0]['label'], label)
            self.assertEqual(candidates[0]['name'], label+' · fixture')
            self.assertEqual(candidates[0]['origin'], 'http://127.0.0.1:8790')
            self.assertEqual(receipt_path.read_bytes(), before)

    def test_capture_validation_preserves_rejection_and_translates_only_copy(self):
        expected = {'ko': _KO["text_20a2638bb9ed"], 'en': 'Choose the preview region again.'}
        for language, message in expected.items():
            locale.set_language(language)
            with self.assertRaises(ValueError) as error:
                capture.checked_region('not a region')
            self.assertEqual(str(error.exception), message)
            self.assertEqual(capture.checked_region([0.1, 0.2, 0.4, 0.5]), (0.1, 0.2, 0.4, 0.5))

    def test_region_defaults_are_resolved_when_opened_not_when_imported(self):
        image = QImage(240, 160, QImage.Format.Format_RGB32)
        for language, title, button in [('ko', _KO["text_871f512549f1"], _KO["text_2c7e71e6b8e9"]), ('en', 'Select an analysis region on the server screen', 'Use this region')]:
            locale.set_language(language)
            observed = []
            def cancel(dialog, parent):
                observed.append((dialog.windowTitle(), [x.text() for x in dialog.findChildren(QLabel)]))
                self.assertIn(button, [x.text() for x in dialog.findChildren(QPushButton)])
                return QDialog.DialogCode.Rejected
            with patch.object(region._inline, 'exec_dialog', side_effect=cancel):
                self.assertIsNone(region.choose_region(image))
            self.assertEqual(observed[0][0], title)

    def test_startup_copy_uses_current_language_without_initializing_analysis(self):
        for language, title, status in [('ko', _KO["text_a9505fa6e9b8"], _KO["text_cb02488b04c2"]), ('en', 'Efantas | Starting', 'Preparing the workspace')]:
            locale.set_language(language)
            splash = startup.StartupSplash(ROOT/'deploy/ops_web/static/desktop/assets/mark.svg', 'fixture')
            self.assertEqual(splash.windowTitle(), title)
            self.assertEqual(splash.status.text(), status)
            splash.close()

    def test_connection_dialog_labels_keep_opening_language_and_permissions(self):
        locale.set_language('en')
        dialog = connection.ConnectionDialog(self.home)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.locale, 'en')
        before = (dialog.windowTitle(), dialog.method.group.button(0).text(), dialog.device.group.button(0).text())
        locale.set_language('ko')
        dialog._fill_saved()
        self.assertEqual((dialog.windowTitle(), dialog.method.group.button(0).text(), dialog.device.group.button(0).text()), before)
        self.assertIsNone(dialog.options)
        self.assertFalse(dialog.model_deploy.isChecked())
        self.assertFalse(dialog.stop.isChecked())

    def test_settings_validation_is_bilingual_and_does_not_save_rejected_input(self):
        value = settings.DesktopSettings(self.home)
        baseline = value.sllm_preferences.copy()
        for language, message in [('ko', _KO["text_cd1b4698e004"]), ('en', 'Enter an idle shutdown delay from 0 to 120 minutes.')]:
            locale.set_language(language)
            with self.assertRaises(ValueError) as error:
                settings.validate_sllm_preferences({**settings.SLLM_DEFAULTS, 'idle_minutes': 121})
            self.assertEqual(str(error.exception), message)
            self.assertEqual(value.sllm_preferences, baseline)


if __name__ == '__main__':
    unittest.main()
