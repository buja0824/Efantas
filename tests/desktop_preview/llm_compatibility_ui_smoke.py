"""Real native controls with public fixture records; no API or server writes."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'llm_compatibility_ui_smoke.json').read_text(encoding='utf-8'))

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QLineEdit

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('compatibility_ui_' + name,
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


def measured(provider, model, level='verified'):
    return {'provider': provider, 'model': model, 'level': level, 'date': '2026-10-09',
            'interface': 'Chat Completions : public measurement fixture',
            'effort': 'low', 'pipeline': '932431d',
            'interpret': {'passed': 15, 'total': 15, 'avg_s': 2.0},
            'compat': {'passed': 13, 'total': 13}}


class CompatibilityUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='efantas-compatible-settings-')
        self.module = load('assistant_api')
        self.client = self.module.AssistantClient(load('assistant_protocol'), FakeMcp,
                                                  setup_path=Path(self.directory.name) / 'mcp.json')
        self.states = []
        self.client.stateChanged.connect(self.states.append)
        self.records = [measured('claude', 'claude-sonnet-5-5'),
                        measured('claude', 'claude-haiku-5-5'),
                        measured('gemini', 'gemini-3.6-flash'),
                        measured('gemini', 'gemini-3.8-flash'),
                        measured('openai', 'gpt-fixture')]
        self.patch = patch.object(self.module._compatibility, 'load_registry', return_value=self.records)
        self.patch.start()

    def tearDown(self):
        self.client.close()
        self.app.processEvents()
        self.patch.stop()
        self.assertFalse((Path(self.directory.name) / 'mcp.json').exists())
        self.directory.cleanup()

    def field(self, name, kind=QLineEdit):
        item = self.client.dialog.findChild(kind, name)
        self.assertIsNotNone(item, name)
        return item

    def open_provider(self, provider, scope='chat'):
        if self.client.dialog is None:
            self.client.openSettings()
        if scope == 'analysis':
            self.field('analysis-same', QCheckBox).setChecked(False)
        combo = self.field(scope + '-provider', QComboBox)
        combo.setCurrentIndex(combo.findData(provider))
        self.app.processEvents()

    def test_provider_defaults_stay_native_and_measured_model_is_selectable(self):
        self.open_provider('claude')
        self.assertEqual(self.field('chat-model').text(), 'claude-sonnet-5-5')
        choices = self.field('chat-known-models', QComboBox)
        self.assertEqual(choices.currentData(), 'claude-sonnet-5-5')
        choices.setCurrentIndex(choices.findData('claude-haiku-5-5'))
        self.assertEqual(self.field('chat-model').text(), 'claude-haiku-5-5')
        details = self.field('chat-model-compatibility', QLabel)
        for text in ('Claude', '15/15', '13/13', '2026-10-09', _KO['text_002'], _KO['text_003']):
            self.assertIn(text, details.text())
        self.assertEqual(details.textFormat(), Qt.TextFormat.PlainText)
        self.assertIsNone(self.client.profiles['chat'])
        self.assertFalse(self.client.verified)

    def test_typing_unknown_model_keeps_id_and_has_no_verified_grade(self):
        self.open_provider('claude')
        self.field('chat-model').setText('claude-custom-model')
        choices = self.field('chat-known-models', QComboBox)
        self.assertEqual(choices.currentIndex(), 0)
        details = self.field('chat-model-compatibility', QLabel).text()
        self.assertIn(_KO['text_004'], details)
        self.assertNotIn(_KO['text_005'], details)
        self.assertEqual(self.field('chat-model').text(), 'claude-custom-model')

    def test_switch_provider_uses_only_that_provider_records_and_clears_key(self):
        self.open_provider('claude')
        self.field('chat-key').setText('not-a-real-key')
        self.open_provider('gemini')
        choices = self.field('chat-known-models', QComboBox)
        self.assertEqual(self.field('chat-model').text(), 'gemini-3.8-flash')
        self.assertEqual(self.field('chat-key').text(), '')
        self.assertEqual(choices.findData('claude-haiku-5-5'), -1)
        choices.setCurrentIndex(choices.findData('gemini-3.6-flash'))
        self.assertEqual(self.field('chat-model').text(), 'gemini-3.6-flash')
        self.assertIn('Gemini', self.field('chat-model-compatibility', QLabel).text())
        self.assertNotIn('not-a-real-key', '\n'.join(self.states))

    def test_analysis_model_selection_does_not_change_chat(self):
        self.open_provider('claude')
        self.open_provider('gemini', 'analysis')
        choices = self.field('analysis-known-models', QComboBox)
        choices.setCurrentIndex(choices.findData('gemini-3.6-flash'))
        self.assertEqual(self.field('chat-model').text(), 'claude-sonnet-5-5')
        self.assertEqual(self.field('analysis-model').text(), 'gemini-3.6-flash')
        self.assertIn('Gemini', self.field('analysis-model-compatibility', QLabel).text())
        self.assertIn('Claude', self.field('chat-model-compatibility', QLabel).text())

    def test_missing_registry_keeps_manual_model_entry_available(self):
        self.patch.stop()
        self.patch = patch.object(self.module._compatibility, 'load_registry', return_value=[])
        self.patch.start()
        self.open_provider('gemini')
        choices = self.field('chat-known-models', QComboBox)
        self.assertEqual(choices.count(), 1)
        self.field('chat-model').setText('manual-fixture-model')
        self.assertEqual(self.field('chat-model').text(), 'manual-fixture-model')
        self.assertIn(_KO['text_004'], self.field('chat-model-compatibility', QLabel).text())

    def test_legacy_server_provider_is_named_without_inventing_missing_provider(self):
        value = {'profiles': {'external': {'provider': 'gemini', 'available': True,
                                          'model': 'gemini-server-fixture'}},
                 'defaults': {'query_compile': 'external'}}
        self.client.server_state = self.client.server_summary(value)
        self.assertEqual(self.client.server_state['provider'], 'gemini')
        self.assertIn(_KO['text_006'], self.client.server_text())
        self.assertEqual(self.client.server_state['credentials_provider'], None)
        value['profiles']['external']['provider'] = 'unsupported-provider'
        unknown = self.client.server_summary(value)
        self.assertIsNone(unknown['provider'])
        self.assertIn(_KO['text_007'], unknown['provider_text'])


if __name__ == '__main__':
    unittest.main()
