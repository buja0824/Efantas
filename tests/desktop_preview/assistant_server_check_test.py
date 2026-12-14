"""The assistant checks the server's LLM settings when the read connection becomes ready.

The read connection says 'ready' again after every poll and stream event. Checking again on each of those
reports flashed "Checking server LLM settings" over the settings every few seconds while the server had no
usable answer. Synthetic replies only: no network, files or server writes.
"""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

ROOT = Path(__file__).resolve().parents[2]
STATUS = '/api/llm/status?refresh=1'
SAMPLE = json.dumps({'effective': {'query_compile': {'profile': 'sample', 'ready': True}}})


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Api(QObject):
    connectionChanged = Signal(str)

    def __init__(self):
        super().__init__()
        # Port 9 on the loopback refuses at once; the local assistant check fails without leaving the host.
        self.origin, self.running, self.transport_available = 'http://127.0.0.1:9', True, True
        self.answer, self.paths, self.held = (False, '', 500), [], None

    def _get(self, path, finished, **_):
        self.paths.append(path)
        if self.held is not None:
            self.held.append(finished)
        else:
            finished(*self.answer)

    def say(self, status):
        self.connectionChanged.emit(json.dumps({'status': status}))


class ServerCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.module = load('assistant_api')
        cls.protocol = load('assistant_protocol')
        cls.reader = load('assistant_mcp').McpReader

    def setUp(self):
        # The form looks for Python interpreters on this PC (HOME, conda environments, PATH) and starts the ones it
        # finds to check them: give it none, so the test starts no process.
        candidates = patch.object(self.module._setup, 'candidates', lambda *args, **kwargs: ([], []))
        candidates.start()
        self.addCleanup(candidates.stop)
        self.parent = QWidget()
        self.api = self.parent.api_client = Api()
        self.client = self.module.AssistantClient(self.protocol, self.reader, self.parent, api_origin=self.api.origin)
        self.shown = []
        publish = self.client.publish
        def record():
            self.shown.append(self.client.server_state['status'])
            publish()
        self.client.publish = record

    def tearDown(self):
        self.client.close()
        self.parent.close()
        self.app.processEvents()

    def checks(self):
        return [path for path in self.api.paths if path == STATUS]

    def signatures(self):
        # Every method, inherited ones included: the client already has a dynamic part (its slots for the read
        # connection), so a new signature shows up as one more method at the end.
        meta = self.client.metaObject()
        return [meta.method(i).methodSignature().data().decode() for i in range(meta.methodCount())]

    def test_the_connection_form_keeps_the_signals_the_page_reads(self):
        # The LLM connection form wires its server check button straight to the client. PySide gave the client a new
        # signature there when the slot took a parameter its Slot() does not declare, and the web channel then stopped
        # delivering stateChanged: the assistant panel froze after the form had opened once. The real form is opened and
        # its real button clicked, so a later change of that wiring is checked too.
        before = self.signatures()
        self.assertIn('stateChanged(QString)', before)
        self.assertIn('refreshServer()', before)
        self.client.openSettings()
        self.app.processEvents()
        self.assertIsNotNone(self.client.dialog)
        self.assertEqual(self.signatures(), before)
        button = self.client.dialog.findChild(QPushButton, 'server-llm-refresh')
        self.assertIsNotNone(button)
        sent = len(self.checks())
        button.click()
        self.assertEqual(len(self.checks()), sent + 1, 'the button sends one status check')

    def test_repeated_ready_reports_do_not_check_again(self):
        self.api.say('loading')
        self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS])
        self.assertEqual(self.client.server_state['status'], 'unavailable')
        shown = list(self.shown)
        for _ in range(5):
            self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS])
        self.assertNotIn('loading', self.shown[len(shown):])

    def test_a_settled_answer_is_not_checked_again(self):
        self.api.answer = (True, SAMPLE, 200)
        self.api.say('ready')
        for _ in range(5):
            self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS])
        self.assertEqual(self.client.server_state['status'], 'ready')

    def test_reconnection_checks_again(self):
        self.api.say('ready')
        self.api.say('offline')
        self.assertEqual(self.client.server_state['status'], 'offline')
        self.api.answer = (True, SAMPLE, 200)
        self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS, STATUS])
        self.assertEqual(self.client.server_state['status'], 'ready')

    def test_a_failed_check_is_retried_later_without_showing_checking(self):
        self.api.say('ready')
        self.assertEqual(self.client.server_state['status'], 'unavailable')
        shown = len(self.shown)
        self.client.server_retry_at = 0.0
        self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS, STATUS])
        # The same failure again changes nothing on screen.
        self.assertEqual(self.shown[shown:], [])
        self.client.server_retry_at = 0.0
        self.api.answer = (True, SAMPLE, 200)
        self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS] * 3)
        self.assertEqual(self.shown[shown:], ['ready'])

    def test_a_check_the_user_asks_for_replaces_a_quiet_one_in_flight(self):
        # The user starts the LLM and presses "check again" while a quiet re-check sent before is still running.
        self.api.say('ready')
        self.assertEqual(self.client.server_state['status'], 'unavailable')
        self.api.held = []
        self.client.server_retry_at = 0.0
        self.api.say('ready')
        self.assertEqual(self.checks(), [STATUS] * 2)
        shown = len(self.shown)
        self.client.refreshServer()
        self.assertEqual(self.checks(), [STATUS] * 3)
        self.assertEqual(self.shown[shown:], ['loading'])
        # One check at a time from here: neither another click nor a quiet re-check sends a fourth.
        self.client.refreshServer()
        self.client._refresh_server(quiet=True)
        self.assertEqual(self.checks(), [STATUS] * 3)
        quiet, asked = self.api.held
        asked(True, SAMPLE, 200)
        self.assertEqual(self.client.server_state['status'], 'ready')
        # The quiet answer that arrives late is dropped.
        quiet(False, '', 500)
        self.assertEqual(self.client.server_state['status'], 'ready')
        self.assertEqual(self.shown[shown:], ['loading', 'ready'])
        self.assertFalse(self.client.server_pending)


if __name__ == '__main__':
    unittest.main()
