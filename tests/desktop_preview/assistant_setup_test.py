"""Portable paths, bounded child processes and native MCP opt-in. No paid API calls."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "assistant_setup_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QTabWidget, QWidget

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


setup = load('assistant_setup')


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas setup ')
        self.root = Path(self.temp.name)
        self.worker = setup.Discovery(timeout_ms=350, budget_ms=1500)
        self.results = []
        self.worker.finished.connect(lambda paths, message: self.results.append((paths, message)))

    def tearDown(self):
        self.worker.cancel()
        self.app.processEvents()
        self.temp.cleanup()

    def wait(self, predicate, seconds=4):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('timed out')

    def touch(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('# test fixture only\n')
        return str(path)

    def discover(self, **overrides):
        options = dict(home=self.root/'user', environ={}, executable=self.root/'app/EfantasDesktop',
                       module_file=self.root/'app/_internal/assistant_setup.py', frozen=True, platform='linux')
        options.update(overrides)
        return setup.candidates(**options)

    def test_linux_installed_bundle_finds_sibling_backend_and_installer_venv(self):
        script = self.touch(self.root/'release/Project_Efantas/deploy/pc_tools/mcp_server.py')
        python = self.touch(self.root/'user/.efantas/venv/bin/python')
        binary = self.touch(self.root/'release/app/EfantasDesktop/EfantasDesktop')
        pythons, scripts = self.discover(executable=binary)
        self.assertIn(script, scripts)
        self.assertIn(python, pythons)
        self.assertNotIn(binary, pythons)

    def test_windows_paths_spaces_conda_and_store_alias_exclusion(self):
        python = self.touch(self.root/'User Name/miniconda3/envs/ops/python.exe')
        script = self.touch(self.root/'Program Files/Efantas/Project_Efantas/deploy/pc_tools/mcp_server.py')
        alias = self.touch(self.root/'User Name/AppData/Local/Microsoft/WindowsApps/python.exe')
        pythons, scripts = self.discover(platform='win32', home=self.root/'User Name',
            executable=self.root/'Program Files/Efantas/app/EfantasDesktop.exe',
            environ={'PATH':str(Path(alias).parent)})
        self.assertIn(python, pythons)
        self.assertIn(script, scripts)
        self.assertNotIn(alias, pythons)

    def test_macos_app_and_explicit_project_venv(self):
        script = self.touch(self.root/'my project/deploy/pc_tools/mcp_server.py')
        python = self.touch(self.root/'my project/.venv/bin/python3')
        binary = self.touch(self.root/'Applications/EfantasDesktop.app/Contents/MacOS/EfantasDesktop')
        pythons, scripts = self.discover(platform='darwin', executable=binary, project=self.root/'my project')
        self.assertEqual(scripts, [script])
        self.assertIn(python, pythons)
        self.assertNotIn(binary, pythons)

    def test_missing_selected_folder_does_not_silently_choose_another_project(self):
        self.touch(self.root/'app/Project_Efantas/deploy/pc_tools/mcp_server.py')
        self.assertEqual(self.discover(project=self.root/'wrong folder')[1], [])

    def test_custom_conda_registry_and_stale_cache_fallback(self):
        python = self.touch(self.root/'custom location/environment/bin/python')
        registry = self.root/'user/.conda/environments.txt'
        registry.parent.mkdir(parents=True)
        registry.write_text(str(Path(python).parents[1])+'\n')
        script = self.touch(self.root/'app/Project_Efantas/deploy/pc_tools/mcp_server.py')
        pythons, scripts = self.discover(saved=(str(self.root/'gone/python'), str(self.root/'gone/mcp_server.py')))
        self.assertIn(python, pythons)
        self.assertIn(script, scripts)
        self.assertNotIn(str(self.root/'gone/python'), pythons)

    @unittest.skipIf(os.name == 'nt', 'requires symlinks without elevation')
    def test_venv_python_symlink_is_preserved(self):
        target = self.root/'user/.efantas/venv/bin/python'
        target.parent.mkdir(parents=True)
        target.symlink_to(sys.executable)
        self.assertIn(str(target), self.discover()[0])

    def test_store_only_remembers_paths_and_recovers_corrupt_json(self):
        path = self.root/'settings/assistant-mcp.json'
        store = setup.PathStore(path)
        self.assertEqual(store.read(), ('',''))
        paths = (sys.executable, str(self.root/'mcp_server.py'))
        store.save(paths)
        self.assertEqual(store.read(), paths)
        self.assertEqual(set(json.loads(path.read_text())), {'version', 'paths'})
        path.write_text('{broken')
        self.assertEqual(store.read(), ('',''))

    def test_missing_script_and_missing_python_are_distinct(self):
        self.worker.start([], [])
        self.assertIn(_KO["text_30b013c51a39"], self.results[-1][1])
        self.worker.start([], [self.touch(self.root/'mcp_server.py')])
        self.assertIn(_KO["text_d68966b0dac4"], self.results[-1][1])

    def test_rejects_missing_dependencies_without_starting_server(self):
        script = self.touch(self.root/'must_not_execute.py')
        with patch.object(setup, 'PROBE', 'raise ImportError("missing fixture dependency")'):
            self.worker.start([sys.executable], [script])
            self.wait(lambda: self.results)
        self.assertIsNone(self.results[-1][0])
        self.assertIn('mcp, requests', self.results[-1][1])

    def test_probe_isolated_environment_and_no_blocking_gui(self):
        code = "import os, sys; assert sys.flags.ignore_environment; assert 'OPENAI_API_KEY' not in os.environ; assert 'PYTHONPATH' not in os.environ; print('EFANTAS_MCP_READY')"
        script = self.touch(self.root/'mcp_server.py')
        ticks = []
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(True))
        timer.start(1)
        with patch.dict(os.environ, {'OPENAI_API_KEY':'fake-probe-secret', 'PYTHONPATH':'/must-not-inherit'}), patch.object(setup, 'PROBE', code):
            self.worker.start([sys.executable], [script])
            self.wait(lambda: self.results)
        timer.stop()
        self.assertEqual(self.results[-1][0], (sys.executable, script))
        self.assertTrue(ticks)

    def test_timeout_and_cancel_reap_children_and_ignore_late_results(self):
        script = self.touch(self.root/'mcp_server.py')
        with patch.object(setup, 'PROBE', 'import time; time.sleep(10)'):
            self.worker.start([sys.executable], [script])
            self.wait(lambda: self.results)
            self.assertIsNone(self.results[-1][0])
            self.results.clear()
            self.worker.start([sys.executable], [script])
            proc = self.worker.process
            self.worker.cancel()
            self.wait(lambda: proc.state() == QProcess.ProcessState.NotRunning)
            self.assertFalse(self.results)
            self.assertIsNone(self.worker.process)

    def test_budget_bounds_multiple_slow_candidates(self):
        self.worker.budget.setInterval(60)
        with patch.object(setup, 'PROBE', 'import time; time.sleep(10)'):
            self.worker.start([sys.executable]*10, [self.touch(self.root/'mcp_server.py')])
            self.wait(lambda: self.results)
        self.assertIn(_KO["text_4692cef5ac69"], self.results[-1][1])


class DialogTests(SetupTests):
    # Reuse only setup/wait helpers, not the path suite below (see load_tests).
    def setUp(self):
        super().setUp()
        self.api = load('assistant_api')
        self.script = str(Path(__file__).with_name('assistant_mcp_fixture.py'))
        self.paths = (sys.executable, self.script)
        self.patches = [patch.object(self.api._setup, 'candidates', return_value=([sys.executable], [self.script])),
                        patch.object(self.api._setup, 'PROBE', "print('EFANTAS_MCP_READY')")]
        for item in self.patches:
            item.start()
        self.client = self.api.AssistantClient(load('assistant_protocol'), load('assistant_mcp').McpReader,
            api_origin='http://127.0.0.1:8790', setup_path=self.root/'assistant-mcp.json')

    def tearDown(self):
        self.client.close()
        for item in reversed(self.patches):
            item.stop()
        super().tearDown()

    def field(self, kind, name):
        return self.client.dialog.findChild(kind, name)

    def credentials(self):
        self.field(QLineEdit,'chat-model').setText('fake-model')
        self.field(QLineEdit,'chat-key').setText('fake-key-not-saved')

    def accept(self):
        self.client.dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    def test_mcp_checkbox_has_delayed_help_and_session_stays_native(self):
        self.client.openSettings()
        # Settings keep external API, local models and MCP apart.
        # Help belongs to a visible control, so open its real tab first.
        tabs = self.field(QTabWidget, 'llm-connection-method')
        tabs.setCurrentIndex(next(i for i in range(tabs.count()) if 'MCP' in tabs.tabText(i)))
        self.app.processEvents()
        check=self.field(QCheckBox,'mcp-enabled')
        self.assertIn('MCP',check.text())
        self.assertTrue(hasattr(check,'configure_help'))
        self.assertIn(_KO["text_f8d240bf18a6"],check.accessibleDescription())
        check.explain()
        self.assertIn('MCP',self.field(QLabel,'assistant-term-help').text())
        self.client.profiles['chat']={'provider':'openai','model':'fixture','key':'private-session-only'}
        session=self.client.session_settings()
        self.client.close()
        self.assertIsNone(self.client.profiles['chat'])
        replacement=self.api.AssistantClient(load('assistant_protocol'),load('assistant_mcp').McpReader)
        replacement.restore_session(session)
        self.assertEqual(replacement.key,'private-session-only')
        public=[];replacement.stateChanged.connect(public.append);replacement.publish()
        self.assertNotIn('private-session-only',public[-1]);self.assertIsNone(replacement.mcp.process)
        replacement.close()

    def test_server_available_flag_is_not_claimed_as_liveness(self):
        value={'defaults':{'query_compile':'local'},'profiles':{'local':{'available':True},'external':{'available':False}}}
        state=self.api.AssistantClient.server_summary(value)
        self.assertIn(_KO["text_3939bf55b374"],state['message']);self.assertFalse(state['external_configured'])

    def test_dialog_auto_fills_hidden_advanced_fields_without_starting_mcp(self):
        self.client.openSettings()
        self.assertTrue(self.field(QWidget,'mcp-path-details').isHidden())
        self.wait(lambda: self.field(QLineEdit,'mcp-python').text() == sys.executable)
        self.assertEqual(self.field(QLineEdit,'mcp-script').text(), self.script)
        self.assertIsNone(self.client.mcp.process)
        self.assertFalse(self.field(QCheckBox,'mcp-enabled').isChecked())
        self.assertFalse((self.root/'assistant-mcp.json').exists())
        self.field(QPushButton,'mcp-advanced').click()
        self.assertFalse(self.field(QWidget,'mcp-path-details').isHidden())

    def test_connect_while_searching_waits_and_saves_only_after_handshake(self):
        self.client.openSettings()
        self.credentials()
        self.field(QCheckBox,'mcp-enabled').setChecked(True)
        self.accept()
        self.assertIsNotNone(self.client.dialog)
        self.wait(lambda: self.client.dialog is None)
        self.wait(lambda: self.client.mcp.status == _KO["text_27648cde154a"])
        self.assertEqual(self.client.path_store.read(), self.paths)
        self.assertNotIn('fake-key', (self.root/'assistant-mcp.json').read_text())
        self.client.openSettings()
        self.assertEqual(self.field(QLineEdit,'mcp-python').text(), sys.executable)

    def test_missing_environment_keeps_chat_available(self):
        with patch.object(self.api._setup, 'candidates', return_value=([], [])):
            self.client.openSettings()
        self.assertIn(_KO["text_30b013c51a39"], self.field(QLabel,'mcp-setup-status').text())
        self.credentials()
        self.accept()
        self.assertIsNone(self.client.dialog)
        self.assertTrue(self.client.key)
        self.assertIsNone(self.client.mcp.process)

    def test_manual_paths_must_be_verified_and_missing_one_keeps_dialog_open(self):
        self.client.openSettings()
        self.wait(lambda: self.field(QLineEdit,'mcp-python').text() == sys.executable)
        field = self.field(QLineEdit,'mcp-script')
        field.setText(str(self.root/'missing.py'))
        field.textEdited.emit(field.text())
        self.credentials()
        self.field(QCheckBox,'mcp-enabled').setChecked(True)
        self.accept()
        self.assertIsNotNone(self.client.dialog)
        self.assertIn(_KO["text_30b013c51a39"], self.field(QLabel,'mcp-setup-status').text())
        self.assertIsNone(self.client.mcp.process)

    def test_close_during_discovery_does_not_start_mcp_or_write_preferences(self):
        with patch.object(self.api._setup, 'PROBE', 'import time; time.sleep(10)'):
            self.client.openSettings()
        self.client.dialog.reject()
        self.app.processEvents()
        self.assertIsNone(self.client.dialog)
        self.assertIsNone(self.client.mcp.process)
        self.assertFalse((self.root/'assistant-mcp.json').exists())

    def test_unconnected_workspace_explains_why_mcp_is_unavailable(self):
        self.client.origin = None
        self.client.openSettings()
        self.assertFalse(self.field(QCheckBox,'mcp-enabled').isEnabled())
        self.assertIn(_KO["text_7d585c3842de"], self.field(QLabel,'mcp-setup-status').text())


def load_tests(loader, tests, pattern):
    result = unittest.TestSuite([loader.loadTestsFromTestCase(SetupTests)])
    for name in DialogTests.__dict__:
        if name.startswith('test_'):
            result.addTest(DialogTests(name))
    return result


if __name__ == '__main__':
    unittest.main()
