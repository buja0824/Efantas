"""LLM settings stay in the app, expose local models and never start on entry."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "inline_llm_connection_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QLineEdit, QMainWindow, QPushButton, QTabWidget, QWidget

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('inline_test_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FixtureLocalClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.calls = []
        self.state = {'connection': 'unavailable', 'can_write': False}

    def getState(self):
        return json.dumps(self.state)

    def refresh(self):
        self.calls.append(('refresh',))

    def install(self, ident):
        self.calls.append(('install', ident))

    def cancelInstall(self):
        self.calls.append(('cancel',))

    def publish(self):
        self.stateChanged.emit(self.getState())


def ready():
    return {'connection': 'ready', 'can_write': True, 'overview': {
        'mode': 'pc_local', 'install_supported': True, 'recommended': {'id': 'fixture-small'}, 'models': [
            {'id': 'fixture-small', 'title': '<Fixture small>', 'size_mb': 2000, 'license': 'apache-2.0',
             'fit': {'verdict': 'cpu', 'label': _KO["text_aaadc1ba39b1"], 'disk_ok': True}},
            {'id': 'fixture-large', 'title': 'Fixture large', 'size_mb': 6000, 'license': 'apache-2.0',
             'fit': {'verdict': 'too_big', 'label': _KO["text_4c69827dc2a8"], 'disk_ok': True}}
        ]}}


class InlineLLMConnectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.assistant_module = load('assistant_api')
        cls.connection = load('llm_connection')
        cls.inline = load('inline_dialogs')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.window = QMainWindow()
        self.window.local_llm_client = FixtureLocalClient(self.window)
        self.host = self.inline.InlineDialogHost(self.window, QWidget())
        self.window.setCentralWidget(self.host)
        self.client = self.assistant_module.AssistantClient(load('assistant_protocol'), load('assistant_mcp').McpReader,
                                                            self.window, setup_path=Path(self.temporary.name) / 'mcp.json')
        self.states = []
        self.client.stateChanged.connect(lambda raw: self.states.append(json.loads(raw)))
        self.window.show()

    def tearDown(self):
        self.client.close()
        self.host.shutdown()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temporary.cleanup()

    def test_local_entry_is_inline_and_disconnected_has_a_clear_requirement(self):
        self.client.openLocalSettings()
        dialog = self.client.dialog
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.isWindow())
        self.assertEqual(len(self.host.entries), 1)
        tabs = dialog.findChild(QTabWidget, 'llm-connection-method')
        self.assertEqual([tabs.tabText(index) for index in range(tabs.count())], [_KO["text_97398d059e33"], _KO["text_43a56476d908"], _KO["text_2429342bdacb"]])
        self.assertEqual(tabs.currentIndex(), 1)
        self.assertIn(_KO["text_c3a5984e780f"], dialog.findChild(QWidget, 'local-connection-status').text())
        self.assertNotIn(_KO["text_06c1336d0a93"], dialog.findChild(QWidget, 'local-connection-status').text())
        self.assertFalse(dialog.findChild(QPushButton, 'local-connection-apply').isEnabled())
        self.assertEqual(self.window.local_llm_client.calls, [('refresh',)])
        self.assertFalse(any(isinstance(widget, QDialog) and widget.isWindow() and widget.isVisible()
                             for widget in self.app.topLevelWidgets()))
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        self.assertIsNone(self.client.dialog)
        self.assertFalse(self.client.key)

    def test_actual_catalog_selection_preserves_choice_and_blocks_insufficient_memory(self):
        local = self.window.local_llm_client
        local.state = ready()
        self.client.openLocalSettings()
        dialog = self.client.dialog
        choice = dialog.findChild(QComboBox, 'local-connection-model')
        apply = dialog.findChild(QPushButton, 'local-connection-apply')
        details = dialog.findChild(QWidget, 'local-connection-details')
        self.assertEqual(choice.currentData(), 'fixture-small')
        self.assertIn('2,000 MB', details.text())
        self.assertIn('apache-2.0', details.text())
        self.assertTrue(apply.isEnabled())
        self.assertEqual(local.calls, [('refresh',)])
        choice.setCurrentIndex(choice.findData('fixture-large'))
        self.assertFalse(apply.isEnabled())
        local.publish()
        self.assertEqual(choice.currentData(), 'fixture-large')
        choice.setCurrentIndex(choice.findData('fixture-small'))
        apply.click()
        self.assertEqual(local.calls[-1], ('install', 'fixture-small'))
        local.state['unresolved'] = True
        local.publish()
        self.assertFalse(apply.isEnabled())

    def test_api_key_is_native_password_field_and_cleared_on_return(self):
        self.client.openSettings()
        dialog = self.client.dialog
        key = dialog.findChild(QLineEdit, 'chat-key')
        model = dialog.findChild(QLineEdit, 'chat-model')
        self.assertEqual(key.echoMode(), QLineEdit.EchoMode.Password)
        key.setText('sk-inline-fixture-only')
        model.setText('fixture-model')
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.client.key, 'sk-inline-fixture-only')
        self.assertEqual(key.text(), '')
        self.assertNotIn('sk-inline-fixture-only', json.dumps(self.states))
        self.assertEqual(self.host.currentWidget(), self.host.workspace)

    def test_local_permission_and_catalog_size_are_never_assumed(self):
        state = ready()
        model = state['overview']['models'][0]
        self.assertTrue(self.connection.can_apply(state, model))
        for patch in ({'can_write': False}, {'unresolved': True}, {'busy': True}, {'job': {'running': True}}):
            self.assertFalse(self.connection.can_apply({**state, **patch}, model))
        for size in (None, 0, True, float('nan'), float('inf')):
            self.assertIn(_KO["text_586512870943"], self.connection.selection_summary({**model, 'size_mb': size}))

    def test_server_key_form_returns_to_connection_page_and_clears_typed_key(self):
        self.client.openSettings()
        dialog = self.client.dialog
        self.client.origin = 'https://server.example.test'
        self.client.openServerSettings()
        server = self.client.credential_dialog
        self.assertIsNotNone(server)
        self.assertFalse(server.isWindow())
        self.assertEqual(len(self.host.entries), 2)
        key = server.findChild(QLineEdit, 'server-api-key')
        key.setText('SYNTHETIC_SERVER_INLINE_PASSWORD_FIELD')
        server.reject()
        self.assertEqual(key.text(), '')
        self.assertIsNone(self.client.credential_dialog)
        self.assertEqual(len(self.host.entries), 1)
        self.assertEqual(self.host.entries[0]['dialog'], dialog)
        self.assertNotIn('SYNTHETIC_SERVER_INLINE_PASSWORD_FIELD', json.dumps(self.states))

    def test_cancel_uses_observed_native_permission_and_unknown_progress_stays_indeterminate(self):
        local = self.window.local_llm_client
        local.state = {**ready(), 'can_cancel': True, 'job': {'kind': 'local_llm', 'running': True, 'stage': 'download'}}
        self.client.openLocalSettings()
        dialog = self.client.dialog
        cancel = dialog.findChild(QPushButton, 'local-connection-cancel')
        progress = dialog.findChild(QWidget, 'local-connection-progress')
        self.assertTrue(cancel.isEnabled())
        self.assertEqual((progress.minimum(), progress.maximum()), (0, 0))
        cancel.click()
        self.assertEqual(local.calls[-1], ('cancel',))
        local.state['cancel_requested'] = True
        local.publish()
        self.assertFalse(cancel.isEnabled())
        self.assertEqual(cancel.text(), _KO["text_a36545752f70"])
        local.state['cancel_requested'] = False
        local.state['job'] = {'kind': 'other', 'running': True}
        local.publish()
        self.assertTrue(cancel.isHidden())


if __name__ == '__main__':
    unittest.main()
