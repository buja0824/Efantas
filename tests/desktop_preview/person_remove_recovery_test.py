"""Native removal recovery against a disposable loopback HTTP server.

The server delays both POST completion and reconciliation GET responses. No
production port, model, face image, real token or external service is used.
"""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "person_remove_recovery_test.json").read_text(encoding="utf-8")
)

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path[:0] = [str(Path(__file__).resolve().parent),
               str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview')]
from qt_test_isolation import isolate_qt_paths

_storage = tempfile.TemporaryDirectory(prefix='efantas-remove-qt-')
isolate_qt_paths(_storage.name)

from PySide6.QtCore import QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
import task_extensions as ext

APP = QApplication.instance() or QApplication([])
SID = 'fixture-synthetic-server'
PID = 'fixture-synthetic-person'
TOKEN = 'synthetic_admin_token_0123456789'


class Photos(QObject):
    stateChanged = Signal(str)
    busy = False
    unresolved = False

    def __init__(self):
        super().__init__()
        self.state = {'connection': 'ready', 'server_instance_id': SID, 'run': None,
                      'task_options': {'identity': PID}}

    def setTaskOptions(self, raw):
        self.state['task_options'] = json.loads(raw)
        self.stateChanged.emit(json.dumps(self.state))


class RemovalServer:
    def __init__(self, token_path):
        self.token_path = token_path
        self.requests = []
        self.post_seen = threading.Event()
        self.post_release = threading.Event()
        self.get_seen = threading.Event()
        self.get_release = threading.Event()
        self.command = None
        self.post_status = 500
        self.remove_from_list = True
        self.cleanup_files = 1
        self.error = {'code': 'cleanup_incomplete',
                      'details': {'runs_stopping': ['fixture-synthetic-run']}}
        self.identity = {'enabled': True, 'models': {'ready': True},
                         'persons': [{'person_id': PID, 'label': 'SYNTHETIC PRIVATE LABEL',
                                      'references': []}]}
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status, value):
                raw = json.dumps(value).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def envelope(self, *, data=None, error=None):
                return {'api_version': ext.API_VERSION, 'server_instance_id': SID,
                        **({'data': data} if error is None else {'error': error})}

            def do_GET(self):
                path = urlsplit(self.path).path
                fixture.requests.append(('GET', path, self.headers.get('X-Efantas-Token')))
                if path == '/api/llm/credentials':
                    self.reply(200, {'auth': {'header': 'X-Efantas-Token',
                                              'token_file': str(fixture.token_path)}})
                elif path == '/api/v1/identity':
                    if fixture.post_seen.is_set():
                        fixture.get_seen.set()
                        if not fixture.get_release.wait(8):
                            self.reply(503, self.envelope(error={'code': 'synthetic_timeout'}))
                            return
                    self.reply(200, self.envelope(data={'identity': copy.deepcopy(fixture.identity)}))
                elif path.startswith('/api/v1/commands/') and fixture.command:
                    self.reply(200, self.envelope(data={'command': {
                        **fixture.command, 'state': 'failed', 'error': fixture.error}}))
                elif path == '/api/v1/models/sources':
                    self.reply(200, self.envelope(data={'sources': []}))
                elif path == '/api/v1/models/extra':
                    self.reply(200, self.envelope(data={'detectors': []}))
                else:
                    self.reply(404, self.envelope(error={'code': 'synthetic_not_found'}))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
                path = urlsplit(self.path).path
                fixture.requests.append(('POST', path, self.headers.get('X-Efantas-Token'), body))
                if path != '/api/v1/identity/persons/' + PID + '/remove':
                    self.reply(404, self.envelope(error={'code': 'synthetic_not_found'}))
                    return
                fixture.command = {'command_id': body['command_id'],
                                   'kind': 'identity.person_remove', 'server_instance_id': SID}
                # A removal can alter the index before a later file deletion fails.
                if fixture.remove_from_list:
                    fixture.identity['persons'] = []
                fixture.identity['cleanup_incomplete'] = ({'reference_files': fixture.cleanup_files} if fixture.cleanup_files else None)
                fixture.post_seen.set()
                if not fixture.post_release.wait(8):
                    self.reply(503, self.envelope(error={'code': 'synthetic_timeout'}))
                    return
                self.reply(fixture.post_status, self.envelope(error=fixture.error))

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.origin = 'http://127.0.0.1:' + str(self.server.server_port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.post_release.set()
        self.get_release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class PersonRemovalRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-remove-http-')
        self.token_path = Path(self.temp.name) / 'admin.token'
        self.token_path.write_text(TOKEN)
        self.token_path.chmod(0o600)
        self.server = RemovalServer(self.token_path)
        self.parent = QWidget()
        self.parent.connection_profile = {'method': 'local'}
        self.parent.connection_transport = None
        self.photos = Photos()
        api = SimpleNamespace(origin=self.server.origin, transport_available=True,
                              identity='fixture-unique-synthetic-' + self.temp.name)
        self.bridge = ext.TaskExtensions(api, self.photos, self.temp.name, self.parent, allow_write=True)
        self.photos.stateChanged.emit(json.dumps(self.photos.state))
        self.old_language = ext._locale.language()
        ext._locale.set_language('ko')

    def tearDown(self):
        self.bridge.close()
        self.parent.close()
        self.server.close()
        APP.processEvents()
        ext._locale.set_language(self.old_language)
        self.temp.cleanup()

    def wait(self, condition, timeout=5):
        end = time.monotonic() + timeout
        while not condition() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(condition(), 'Timed out waiting for synthetic native request state')

    def open_and_remove(self):
        self.bridge.openReferences()
        self.wait(lambda: bool(self.bridge._dialogs))
        dialog = next(iter(self.bridge._dialogs))
        remove = next(button for button in dialog.findChildren(QPushButton)
                      if button.text() == _KO["text_53aacf735dc6"])
        with patch.object(ext._inline, 'question', return_value=ext.QMessageBox.StandardButton.Yes):
            remove.click()
        self.wait(self.server.post_seen.is_set)
        return dialog

    def complete_recovery(self):
        self.server.get_release.set()
        self.wait(lambda: self.bridge._command is None and not self.bridge._pending)
        self.assertFalse(self.bridge._uncertain)
        self.assertFalse(self.bridge._command_timer.isActive())
        self.assertFalse(self.bridge._journal.exists())
        self.assertIsNone(self.photos.state['task_options']['identity'])
        self.assertEqual(self.bridge.state['identity']['persons'], [])
        self.assertEqual(self.bridge.state['identity']['cleanup_incomplete'], {'reference_files': 1})
        posts = [request for request in self.server.requests if request[0] == 'POST']
        self.assertEqual(len(posts), 1, 'An uncertain removal must never be replayed')
        self.assertEqual(posts[0][2], TOKEN)
        self.assertEqual(posts[0][3]['expected_server_instance_id'], SID)
        self.assertTrue(any(request[1].startswith('/api/v1/commands/') for request in self.server.requests))
        self.assertNotIn('SYNTHETIC PRIVATE LABEL', self.bridge.getState())
        self.assertNotIn(TOKEN, self.bridge.getState())

    def test_open_dialog_delayed_reconciliation_keeps_receipt_polling_and_stop_notice(self):
        dialog = self.open_and_remove()
        feedback = dialog.findChild(QLabel, 'identity-reference-feedback')
        self.server.post_release.set()
        self.wait(self.server.get_seen.is_set)
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.assertTrue(self.bridge._uncertain)
        self.assertTrue(self.bridge._pending)
        self.assertIn(_KO["text_8191212b2b7b"], feedback.text())
        self.complete_recovery()
        self.assertIn(_KO["text_0c86416814fb"], feedback.text())
        self.assertIn(_KO["text_8191212b2b7b"], feedback.text())

    def test_closing_before_post_failure_still_reconciles_global_state_and_receipt(self):
        dialog = self.open_and_remove()
        dialog.reject()
        APP.processEvents()
        self.assertFalse(self.bridge._dialogs)
        self.server.post_release.set()
        self.wait(self.server.get_seen.is_set)
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.complete_recovery()

    def test_closing_after_reconciliation_started_does_not_drop_its_global_result(self):
        dialog = self.open_and_remove()
        self.server.post_release.set()
        self.wait(self.server.get_seen.is_set)
        dialog.reject()
        APP.processEvents()
        self.complete_recovery()

    def test_old_server_delayed_get_cannot_replace_new_server_identity_or_selection(self):
        self.open_and_remove()
        self.server.post_release.set()
        self.wait(self.server.get_seen.is_set)
        self.photos.state.update(server_instance_id='fixture-different-server',
                                 task_options={'identity': 'fixture-new-server-person'})
        self.photos.stateChanged.emit(json.dumps(self.photos.state))
        self.bridge.state['identity'] = {'enabled': False, 'persons': [{'person_id': 'fixture-new-server-person'}]}
        expected = copy.deepcopy(self.bridge.state['identity'])
        self.server.get_release.set()
        self.wait(lambda: not self.bridge._pending)
        self.assertEqual(self.bridge.state['identity'], expected)
        self.assertEqual(self.photos.state['task_options']['identity'], 'fixture-new-server-person')
        self.assertTrue(self.bridge._uncertain)
        self.assertFalse(self.bridge._dialogs)
        self.assertEqual(sum(request[0] == 'POST' for request in self.server.requests), 1)


if __name__ == '__main__':
    unittest.main()
