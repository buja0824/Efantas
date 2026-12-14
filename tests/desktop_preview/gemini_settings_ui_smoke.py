"""Native Gemini settings interactions with synthetic .env files and no network."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'gemini_settings_ui_smoke.json').read_text(encoding='utf-8'))

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialogButtonBox,
                               QLabel, QLineEdit, QPushButton, QTabWidget)


ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('gemini_settings_' + name,
                                                 ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeMcp(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.tools = set()
        self.status = _KO['text_001']
        # Same as McpReader: the app decides on this language-independent code, not on the shown status.
        self.state_code = 'disconnected'

    def close(self):
        self.process = None
        self.state_code = 'disconnected'


class GeminiSettingsUiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-gemini-settings-')
        self.directory = Path(self.temp.name)
        self.module = load('assistant_api')
        self.client = self.module.AssistantClient(load('assistant_protocol'), FakeMcp,
                                                  setup_path=self.directory / 'mcp.json')
        self.states = []
        self.client.stateChanged.connect(self.states.append)
        self.secrets = []

    def tearDown(self):
        self.client.close()
        self.app.processEvents()
        serialized = '\n'.join(self.states)
        for secret in self.secrets:
            self.assertNotIn(secret, serialized)
        self.temp.cleanup()

    def field(self, name, kind=QLineEdit):
        result = self.client.dialog.findChild(kind, name)
        self.assertIsNotNone(result, name)
        return result

    def open_gemini(self, scope='chat'):
        self.client.openSettings()
        if scope == 'analysis':
            self.field('analysis-same', QCheckBox).setChecked(False)
            self.client.dialog.findChild(QTabWidget,'llm-api-purpose').setCurrentIndex(1)
        provider = self.field(scope + '-provider', QComboBox)
        index = provider.findData('gemini')
        self.assertGreaterEqual(index, 0)
        provider.setCurrentIndex(index)
        self.app.processEvents()

    def import_env(self, scope='chat', *, secret='synthetic-gemini-key', model='gemini-ui-fixture', alias='GEMINIAPI_KEY'):
        self.secrets.append(secret)
        path = self.directory / (scope + '.env')
        path.write_text(f'{alias}={secret}\nGEMINI_MODEL={model}\n', encoding='utf-8')
        with patch.object(self.module.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            self.field(scope + '-env-import', QPushButton).click()
        self.app.processEvents()
        return path

    def accept(self):
        self.client.dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    def test_gemini_default_and_native_password_field(self):
        self.open_gemini()
        self.assertEqual(self.field('chat-model').text(), 'gemini-3.8-flash')
        self.assertEqual(self.field('chat-key').echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(self.client.dialog.windowTitle(),self.module._locale.text('native.llm_connection.title'))
        self.assertEqual(self.field('chat-provider',QComboBox).currentData(),'gemini')
        self.assertFalse(self.client.dialog.findChild(QTabWidget,'llm-api-purpose').isTabEnabled(1))
        self.assertIsNotNone(self.field('chat-env-import', QPushButton))

    def test_import_chat_and_apply_keeps_key_native(self):
        self.open_gemini()
        self.import_env()
        self.assertEqual(self.field('chat-key').text(), 'synthetic-gemini-key')
        self.assertEqual(self.field('chat-model').text(), 'gemini-ui-fixture')
        self.assertIsNone(self.client.profiles['chat'])
        self.client.publish()
        self.accept()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.client.profiles['chat'], {'provider': 'gemini', 'model': 'gemini-ui-fixture',
                                                       'key': 'synthetic-gemini-key'})
        self.assertTrue(self.client.analysis_same)
        state = json.loads(self.states[-1])
        self.assertEqual(state['routing']['analysis']['provider'], 'gemini')
        self.assertNotIn('key', state['routing']['chat'])
        self.assertFalse(self.client.verified)

    def test_both_scopes_accept_independent_env_files(self):
        self.open_gemini()
        self.import_env(secret='synthetic-chat-secret', model='gemini-chat-fixture', alias='GEMINI_API_KEY')
        self.field('analysis-same', QCheckBox).setChecked(False)
        self.client.dialog.findChild(QTabWidget,'llm-api-purpose').setCurrentIndex(1)
        provider = self.field('analysis-provider', QComboBox)
        provider.setCurrentIndex(provider.findData('gemini'))
        self.import_env('analysis', secret='synthetic-analysis-secret', model='gemini-analysis-fixture')
        self.accept()
        self.assertIsNone(self.client.dialog)
        self.assertFalse(self.client.analysis_same)
        self.assertEqual(self.client.profiles['chat']['model'], 'gemini-chat-fixture')
        self.assertEqual(self.client.profiles['analysis']['key'], 'synthetic-analysis-secret')
        self.client.selectPurpose('analysis')
        self.assertEqual(self.client.model, 'gemini-analysis-fixture')
        self.assertEqual(self.client.key, 'synthetic-analysis-secret')
        self.assertFalse(self.client.busy)

    def test_cancel_import_does_not_apply_and_clears_password(self):
        self.open_gemini()
        self.import_env()
        secret_field = self.field('chat-key')
        self.client.dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel).click()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(secret_field.text(), '')
        self.assertEqual(self.client.profiles, {'chat': None, 'analysis': None})
        self.assertEqual(self.client.key, '')

    def test_switching_provider_clears_imported_key_and_cannot_reuse_other_provider_key(self):
        old_key = 'synthetic-openai-old-secret'
        self.secrets.append(old_key)
        self.client.configure('openai', 'openai-fixture', old_key)
        self.open_gemini()
        self.assertEqual(self.field('chat-key').text(), '')
        self.accept()
        self.assertIsNotNone(self.client.dialog)
        self.assertEqual(self.client.profiles['chat']['provider'], 'openai')
        self.import_env()
        provider = self.field('chat-provider', QComboBox)
        provider.setCurrentIndex(provider.findData('claude'))
        self.assertEqual(self.field('chat-key').text(), '')
        self.field('chat-model').setText('claude-fixture')
        self.accept()
        self.assertIsNotNone(self.client.dialog)
        self.assertEqual(self.client.profiles['chat']['key'], old_key)

    def test_cancel_file_chooser_preserves_user_input(self):
        self.open_gemini()
        secret = 'synthetic-manual-secret'
        self.secrets.append(secret)
        self.field('chat-key').setText(secret)
        self.field('chat-model').setText('gemini-manual-fixture')
        with patch.object(self.module.QFileDialog, 'getOpenFileName', return_value=('', '')):
            self.field('chat-env-import', QPushButton).click()
        self.assertEqual(self.field('chat-key').text(), secret)
        self.assertEqual(self.field('chat-model').text(), 'gemini-manual-fixture')
        self.assertIsNone(self.client.profiles['chat'])

    def test_wrong_provider_env_does_not_import_its_secret(self):
        self.open_gemini()
        wrong_secret = 'synthetic-wrong-provider-secret'
        self.secrets.append(wrong_secret)
        path = self.directory / 'wrong.env'
        path.write_text(f'OPENAI_API_KEY={wrong_secret}\nOPENAI_MODEL=other-model\n', encoding='utf-8')
        with patch.object(self.module.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            self.field('chat-env-import', QPushButton).click()
        self.assertEqual(self.field('chat-key').text(), '')
        self.assertEqual(self.field('chat-model').text(), 'gemini-3.8-flash')
        labels = '\n'.join(label.text() for label in self.client.dialog.findChildren(QLabel))
        self.assertNotIn(wrong_secret, labels)
        self.assertIsNone(self.client.profiles['chat'])

    def test_reopen_keeps_custom_model_and_reuses_same_provider_key_only(self):
        secret = 'synthetic-stored-gemini-secret'
        self.secrets.append(secret)
        self.client.configure('gemini', 'gemini-custom-fixture', secret)
        self.client.openSettings()
        self.assertEqual(self.field('chat-provider', QComboBox).currentData(), 'gemini')
        self.assertEqual(self.field('chat-model').text(), 'gemini-custom-fixture')
        self.assertEqual(self.field('chat-key').text(), '')
        self.accept()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.client.key, secret)


if __name__ == '__main__':
    unittest.main()
