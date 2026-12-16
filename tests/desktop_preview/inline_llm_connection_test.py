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
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLineEdit, QMainWindow, QPushButton, QTabWidget, QWidget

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


class FixtureDiscovery(QObject):
    """MCP path discovery that starts no process; a test decides when and how it finishes."""
    changed = Signal(str)
    finished = Signal(object, str)
    instances = []

    def __init__(self, parent=None, **_):
        super().__init__(parent)
        self.starts = []
        FixtureDiscovery.instances.append(self)

    def start(self, pythons, scripts):
        self.starts.append((list(pythons), list(scripts)))

    def cancel(self):
        pass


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
        self.assertEqual([tabs.tabText(index) for index in range(tabs.count())][:3], [_KO["text_97398d059e33"], _KO["text_43a56476d908"], _KO["text_2429342bdacb"]])
        self.assertEqual(tabs.count(), 4)
        self.assertEqual(tabs.widget(3).objectName(), 'llm-connection-help')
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

    def test_shortlist_picks_and_model_page_stay_on_huggingface(self):
        def model(ident, verdict, **extra):
            return {'id': ident, 'title': ident, 'size_mb': 3000, 'license': 'apache-2.0', 'hf_id': 'owner/' + ident,
                    'revision': 'a' * 40, 'file': ident + '-Q4_K_M.gguf',
                    'fit': {'verdict': verdict, 'label': verdict, 'disk_ok': extra.pop('disk_ok', True)}, **extra}
        state = ready()
        state['overview']['models'] = [model('fixture-small', 'cpu'), model('fixture-weak', 'gpu', recommend=False),
                                       model('fixture-shared', 'gpu_shared'), model('fixture-gpu', 'gpu'),
                                       model('fixture-full', 'gpu', disk_ok=False), model('fixture-large', 'too_big'),
                                       model('fixture-bad', 'gpu', hf_id='https://example.invalid/x', recommend=False)]
        self.window.local_llm_client.state = state
        opened = []
        self.assistant_module._connection.QDesktopServices = type('Services', (), {'openUrl': staticmethod(lambda url: opened.append(url.toString()))})
        self.client.openLocalSettings()
        dialog = self.client.dialog
        panel = dialog.findChild(QWidget, 'local-connection-panel')
        picks = [dialog.findChild(QPushButton, f'local-connection-pick-{index}') for index in range(3)]
        # The server's pick first, then GPU, GPU shared; low-scoring, full-disk and too-big models stay in the full list only.
        self.assertEqual([pick.property('modelId') for pick in picks], ['fixture-small', 'fixture-gpu', 'fixture-shared'])
        self.assertTrue(all(pick.isVisibleTo(dialog) for pick in picks))
        self.assertIn('\u2713 fixture-gpu', picks[1].text())
        picks[1].click()
        self.assertEqual(panel.choice.currentData(), 'fixture-gpu')
        self.assertEqual([pick.isChecked() for pick in picks], [False, True, False])
        page = dialog.findChild(QPushButton, 'local-connection-model-page')
        self.assertTrue(page.isEnabled())
        self.assertIn('https://huggingface.co/owner/fixture-gpu', page.toolTip())
        self.assertIn('hf download owner/fixture-gpu fixture-gpu-Q4_K_M.gguf --revision ' + 'a' * 40, panel.details.text())
        page.click()
        self.assertEqual(opened, ['https://huggingface.co/owner/fixture-gpu'])
        panel.choice.setCurrentIndex(panel.choice.findData('fixture-bad'))
        self.assertFalse(page.isEnabled())
        page.click()
        self.assertEqual(len(opened), 1)
        self.assertNotIn('example.invalid', panel.details.text())
        # Choosing a recommended model or opening its page never prepares it.
        self.assertNotIn('install', [call[0] for call in self.window.local_llm_client.calls])

    def test_shortlist_rules_and_links_without_a_dialog(self):
        connection = self.connection
        for hf_id in ('owner/name/extra', '../owner', 'owner/..', 'https://huggingface.co/x', 'owner/name?x=1', 'owner', '', None, 7):
            self.assertIsNone(connection.model_page_url({'hf_id': hf_id}), hf_id)
        self.assertEqual(connection.model_page_url({'hf_id': 'Qwen/Qwen3-8B-GGUF'}), 'https://huggingface.co/Qwen/Qwen3-8B-GGUF')
        base = {'hf_id': 'owner/name', 'file': 'name-Q4.gguf', 'revision': 'b' * 40}
        self.assertIn('--revision ' + 'b' * 40, connection.download_note(base))
        for change in ({'revision': 'main'}, {'revision': None}, {'file': '../name.gguf'}, {'file': 'name.bin'}, {'hf_id': 'bad'}):
            self.assertIsNone(connection.download_note({**base, **change}), change)
        for locale in ('ko', 'en'):
            # The command's hf is the Hugging Face CLI of the server's Python environment, which is not on PATH: the note says where.
            self.assertIn('~/.efantas/venv/bin/hf', connection.download_note(base, locale))
            self.assertIn('~/.local/opt/efantas/releases/', connection.download_note(base, locale))
            # The overview names only the first part of a split model, so a one-file command would leave the rest to the server.
            split = connection.download_note({**base, 'file': 'name-q4_k_m-00001-of-00002.gguf'}, locale)
            self.assertEqual(split, connection._locale.text('native.local_llm.manual_download_split', locale=locale))
            self.assertNotIn('hf download', split)
        single = connection.download_note({**base, 'file': 'name-00001-of-00001.gguf'})
        self.assertIn('hf download owner/name name-00001-of-00001.gguf --revision ' + 'b' * 40, single)
        rows = [{'id': str(index), 'size_mb': 1000 + index, 'fit': {'verdict': 'gpu', 'disk_ok': True}} for index in range(5)]
        self.assertEqual(len(connection.shortlist(rows)), 3)
        self.assertEqual(connection.shortlist([{'id': 'x', 'fit': {'verdict': 'gpu', 'disk_ok': None}}]), [])
        scored = [{'id': 'low', 'size_mb': 1, 'fit': {'verdict': 'gpu', 'disk_ok': True}, 'measured': {'interpret': {'passed': 10, 'total': 15}}},
                  {'id': 'high', 'size_mb': 2, 'fit': {'verdict': 'gpu', 'disk_ok': True}, 'measured': {'interpret': {'passed': 15, 'total': 15}}}]
        self.assertEqual([row['id'] for row in connection.shortlist(scored)], ['high', 'low'])
        self.assertEqual([row['id'] for row in connection.shortlist(scored, {'id': 'low'})], ['low', 'high'])

    def test_how_to_connect_tab_switches_tabs_and_only_closes(self):
        self.client.openSettings()
        dialog = self.client.dialog
        tabs = dialog.findChild(QTabWidget, 'llm-connection-method')
        language = dialog.property('efantas_language')
        text = lambda key: self.assistant_module._locale.text(key, locale=language)
        ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
        for name, index in (('llm-help-open-local', 1), ('llm-help-open-external', 0), ('llm-help-open-mcp', 2)):
            tabs.setCurrentIndex(3)
            self.assertEqual(ok.text(), text('native.llm_connection.close'))
            dialog.findChild(QPushButton, name).click()
            self.assertEqual(tabs.currentIndex(), index, name)
        self.assertEqual(dialog.findChild(QWidget, 'chat-llm-status').text(), text('native.llm_connection.chat_status_off'))
        provider = dialog.findChild(QComboBox, 'chat-provider')
        model = dialog.findChild(QLineEdit, 'chat-model')
        provider.setCurrentIndex(provider.findData('gemini'))
        provider.setCurrentIndex(provider.findData('openai'))
        self.assertEqual(model.text(), 'gpt-6-luna')
        tabs.setCurrentIndex(3)
        ok.click()
        self.app.processEvents()
        self.assertIsNone(self.client.dialog)
        self.assertIsNone(self.client.profiles['chat'])

    def test_known_models_show_dates_and_default_first(self):
        compatibility = load('llm_compatibility')
        rows = [{'provider': 'openai', 'model': 'other-model', 'level': 'verified', 'date': '2026-10-09'},
                {'provider': 'openai', 'model': 'gpt-6-luna', 'level': 'verified', 'date': '2026-10-09'},
                {'provider': 'openai', 'model': 'gpt-6-luna', 'level': 'usable', 'date': '2026-12-06'}]
        plain = compatibility.model_choices(rows, 'openai')
        detailed = compatibility.model_choices(rows, 'openai', default='gpt-6-luna', details=True)
        self.assertEqual([ident for ident, _ in plain], ['other-model', 'gpt-6-luna'])
        self.assertEqual([ident for ident, _ in detailed], ['gpt-6-luna', 'other-model'])
        self.assertIn('2026-12-06', detailed[0][1])
        self.assertNotIn('2026-10-09', detailed[0][1])
        self.assertIn('2026-10-09', detailed[1][1])
        mark = compatibility._copy('p2.native.assistant.llm_compatibility.default_mark', ' · default')
        self.assertTrue(detailed[0][1].endswith(mark))
        self.assertFalse(detailed[1][1].endswith(mark))
        self.assertNotIn(mark, plain[1][1])

    def test_key_only_import_keeps_the_chosen_model_for_every_provider(self):
        defaults = self.assistant_module._credentials.DEFAULT_MODELS
        aliases = self.assistant_module._credentials.ALIASES
        source = Path(self.temporary.name) / 'synthetic-provider-settings'
        self.client.openSettings()
        dialog = self.client.dialog
        provider = dialog.findChild(QComboBox, 'chat-provider')
        model = dialog.findChild(QLineEdit, 'chat-model')
        key = dialog.findChild(QLineEdit, 'chat-key')

        def import_file(text):
            source.write_text(text, encoding='utf-8')
            with patch.object(self.assistant_module._setup, 'candidates', return_value=([], [])), \
                    patch.object(self.assistant_module._inline, 'get_open_file_name', return_value=(str(source), '')):
                dialog.findChild(QPushButton, 'chat-env-import').click()

        for ident, (key_names, model_names) in aliases.items():
            with self.subTest(provider=ident):
                provider.setCurrentIndex(provider.findData(ident))
                self.assertEqual(model.text(), defaults[ident])
                # A model the user chose survives a file that holds only the key.
                model.setText('fixture-chosen-model')
                import_file(f'{key_names[0]}=synthetic-key-{ident}\n')
                self.assertEqual((key.text(), model.text()), (f'synthetic-key-{ident}', 'fixture-chosen-model'))
                # The provider's default fills only an empty field; a model the file names comes first.
                model.clear()
                import_file(f'{key_names[0]}=synthetic-key-{ident}\n')
                self.assertEqual(model.text(), defaults[ident])
                model.setText('fixture-chosen-model')
                import_file(f'{key_names[0]}=synthetic-key-{ident}\n{model_names[0]}=fixture-file-model\n')
                self.assertEqual(model.text(), 'fixture-file-model')
        provider.setCurrentIndex(provider.findData('openai'))
        model.setText('fixture-chosen-model')
        import_file('OPENAI_API_KEY=synthetic-key-openai\n')
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        self.assertIsNone(self.client.dialog)
        self.assertEqual(self.client.profiles['chat'], {'provider': 'openai', 'model': 'fixture-chosen-model', 'key': 'synthetic-key-openai'})

    def test_prepare_waiting_for_mcp_discovery_saves_whatever_tab_is_open(self):
        # With MCP on, Prepare connection waits for path discovery; the user may open any tab before it finishes.
        root = Path(self.temporary.name)
        paths = (str(root / 'python'), str(root / 'mcp_server.py'))
        for path in paths:
            Path(path).write_text('')
        origin, started = 'http://127.0.0.1:9', []
        self.client.origin = origin
        self.client.mcp.start = lambda *args: started.append(args)
        self.client.refreshLocalAssistant = lambda: None
        with patch.object(self.assistant_module._setup, 'Discovery', FixtureDiscovery), \
                patch.object(self.assistant_module._setup, 'candidates', return_value=([], [])):
            for tab in range(4):
                with self.subTest(tab=tab):
                    self.client.profiles = {'chat': None, 'analysis': None}
                    started.clear()
                    self.client.openSettings()
                    dialog = self.client.dialog
                    dialog.findChild(QLineEdit, 'chat-key').setText('synthetic-key-fixture')
                    dialog.findChild(QLineEdit, 'chat-model').setText('fixture-model')
                    dialog.findChild(QCheckBox, 'mcp-enabled').setChecked(True)
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
                    self.assertIs(self.client.dialog, dialog)
                    self.assertIsNone(self.client.profiles['chat'])
                    dialog.findChild(QTabWidget, 'llm-connection-method').setCurrentIndex(tab)
                    FixtureDiscovery.instances[-1].finished.emit(paths, 'found')
                    self.app.processEvents()
                    self.assertIsNone(self.client.dialog)
                    self.assertEqual(self.client.profiles['chat'], {'provider': 'openai', 'model': 'fixture-model', 'key': 'synthetic-key-fixture'})
                    self.assertEqual(started, [(*paths, origin)])

    def test_chat_line_shows_the_local_llm_only_while_chat_can_use_it(self):
        origin, sid = 'http://127.0.0.1:9', 'fixture-server'
        self.client.origin = origin
        self.client.server_api = SimpleNamespace(origin=origin, running=True, transport_available=True)
        self.client.refreshServer = lambda: None
        self.client.refreshLocalAssistant = lambda: None
        self.client.local_state = {'supported': True, 'state': 'ready', 'ready': True, 'server_instance_id': sid}
        self.client.local_profiles = {'chat': {'provider': 'local', 'model': 'fixture-local', 'key': '',
                                               'origin': origin, 'server_instance_id': sid}}
        self.client._activate_profile()
        self.assertTrue(self.client.configured())
        with patch.object(self.assistant_module._setup, 'Discovery', FixtureDiscovery), \
                patch.object(self.assistant_module._setup, 'candidates', return_value=([], [])):
            self.client.openSettings()
        dialog = self.client.dialog
        text = lambda key: self.assistant_module._locale.text(key, locale=dialog.property('efantas_language'))
        line = dialog.findChild(QWidget, 'chat-llm-status')
        self.assertEqual(line.text(), text('native.llm_connection.chat_status_local'))
        # The server goes offline: chat cannot answer, so the line no longer reads as connected.
        self.client._server_connection(json.dumps({'status': 'offline'}))
        self.assertFalse(self.client.configured())
        self.assertEqual(line.text(), text('native.llm_connection.chat_status_local_unavailable'))
        # Back online, but the local model now belongs to another server instance: still not usable.
        self.client.local_state = {'supported': True, 'state': 'ready', 'ready': True, 'server_instance_id': 'other-server'}
        self.client.publish()
        self.assertFalse(self.client.configured())
        self.assertEqual(line.text(), text('native.llm_connection.chat_status_local_unavailable'))
        self.client.local_state = {'supported': True, 'state': 'ready', 'ready': True, 'server_instance_id': sid}
        self.client.publish()
        self.assertEqual(line.text(), text('native.llm_connection.chat_status_local'))


if __name__ == '__main__':
    unittest.main()
