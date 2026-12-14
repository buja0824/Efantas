"""Claude settings using synthetic credentials; no real files or outbound calls."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'claude_settings_ui_smoke.json').read_text(encoding='utf-8'))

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
    spec = importlib.util.spec_from_file_location('claude_settings_' + name,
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


class ClaudeSettingsUiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-claude-settings-')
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
        for secret in self.secrets:
            self.assertNotIn(secret, '\n'.join(self.states))
        self.assertFalse((self.directory / 'mcp.json').exists())
        self.assertEqual(self.client.key, '')
        self.temp.cleanup()

    def field(self, name, kind=QLineEdit):
        result = self.client.dialog.findChild(kind, name)
        self.assertIsNotNone(result, name)
        return result

    def select_claude(self, scope='chat'):
        if self.client.dialog is None:
            self.client.openSettings()
        if scope == 'analysis':
            self.field('analysis-same', QCheckBox).setChecked(False)
            self.client.dialog.findChild(QTabWidget,'llm-api-purpose').setCurrentIndex(1)
        provider = self.field(scope + '-provider', QComboBox)
        provider.setCurrentIndex(provider.findData('claude'))
        self.app.processEvents()

    def import_env(self, scope='chat', *, model=None, alias='CLAUDEAPI_KEY'):
        secret = 'synthetic-claude-' + scope + '-secret'
        self.secrets.append(secret)
        path = self.directory / (scope + '.env')
        content = f'{alias}={secret}\nLLM_API_MODEL=gpt-fixture\n'
        if model:
            content += f'CLAUDE_MODEL={model}\n'
        path.write_text(content, encoding='utf-8')
        with patch.object(self.module.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            self.field(scope + '-env-import', QPushButton).click()
        self.app.processEvents()
        return secret

    def finish(self, button=QDialogButtonBox.StandardButton.Ok):
        self.client.dialog.findChild(QDialogButtonBox).button(button).click()

    def test_claude_alias_import_default_model_and_private_state(self):
        self.select_claude()
        self.assertEqual(self.field('chat-model').text(), 'claude-sonnet-5-5')
        self.assertEqual(self.field('chat-key').echoMode(), QLineEdit.EchoMode.Password)
        secret = self.import_env()
        self.assertEqual(self.field('chat-model').text(), 'claude-sonnet-5-5')
        self.assertEqual(self.field('chat-key').text(), secret)
        self.assertIsNone(self.client.profiles['chat'])
        self.client.publish()
        self.finish()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.client.profiles['chat'], {'provider': 'claude', 'model': 'claude-sonnet-5-5', 'key': secret})
        state = json.loads(self.states[-1])
        self.assertEqual(state['routing']['analysis']['provider'], 'claude')
        self.assertNotIn('key', state['routing']['chat'])
        self.assertFalse(self.client.verified)

    def test_analysis_uses_independent_claude_profile_and_purpose_switch(self):
        chat_secret = 'synthetic-gemini-chat-secret'
        self.secrets.append(chat_secret)
        self.client.configure('gemini', 'gemini-chat-fixture', chat_secret)
        self.select_claude('analysis')
        analysis_secret = self.import_env('analysis', model='claude-analysis-fixture', alias='ANTHROPIC_API_KEY')
        self.finish()
        self.assertIsNone(self.client.dialog)
        self.assertFalse(self.client.analysis_same)
        self.assertEqual(self.client.profiles['chat']['provider'], 'gemini')
        self.client.selectPurpose('analysis')
        self.assertEqual((self.client.provider, self.client.model, self.client.key),
                         ('claude', 'claude-analysis-fixture', analysis_secret))
        self.client.selectPurpose('chat')
        self.assertEqual((self.client.provider, self.client.key), ('gemini', chat_secret))

    def test_switch_provider_clears_imported_key_and_cancel_drops_changes(self):
        self.select_claude()
        self.import_env()
        provider = self.field('chat-provider', QComboBox)
        provider.setCurrentIndex(provider.findData('gemini'))
        self.assertEqual(self.field('chat-key').text(), '')
        provider.setCurrentIndex(provider.findData('claude'))
        self.assertEqual(self.field('chat-key').text(), '')
        self.assertEqual(self.field('chat-model').text(), 'claude-sonnet-5-5')
        self.import_env(alias='CLAUDE_API_KEY')
        password = self.field('chat-key')
        self.finish(QDialogButtonBox.StandardButton.Cancel)
        self.assertIsNone(self.client.dialog)
        self.assertEqual(password.text(), '')
        self.assertEqual(self.client.profiles, {'chat': None, 'analysis': None})

    def test_custom_model_survives_reopen_and_existing_key_is_native_only(self):
        self.select_claude()
        secret = self.import_env(model='claude-custom-fixture')
        self.finish()
        self.client.openSettings()
        self.assertEqual(self.field('chat-provider', QComboBox).currentData(), 'claude')
        self.assertEqual(self.field('chat-model').text(), 'claude-custom-fixture')
        self.assertEqual(self.field('chat-key').text(), '')
        self.finish()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.client.key, secret)
        self.assertEqual(self.client.model, 'claude-custom-fixture')

    def test_other_provider_file_is_rejected_without_leaking_key(self):
        self.select_claude()
        secret = self.import_env(alias='OPENAI_API_KEY')
        self.assertEqual(self.field('chat-key').text(), '')
        self.assertEqual(self.field('chat-model').text(), 'claude-sonnet-5-5')
        self.assertIn('CLAUDEAPI_KEY', self.field('chat-env-status', QLabel).text())
        labels = '\n'.join(label.text() for label in self.client.dialog.findChildren(QLabel))
        self.assertNotIn(secret, labels)
        self.assertIsNone(self.client.profiles['chat'])


if __name__ == '__main__':
    unittest.main()
