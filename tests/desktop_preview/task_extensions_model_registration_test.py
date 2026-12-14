"""Native model registration over isolated loopback HTTP; no actual models or keys."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_extensions_model_registration_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'))
from PySide6.QtCore import QObject, Signal, QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
import task_extensions as ext

APP = QApplication.instance() or QApplication([])
SID = 'fixture_registration_server'


class Photos(QObject):
    stateChanged = Signal(str)
    def __init__(self):
        super().__init__()
        self.state = {'server_instance_id': SID, 'connection': 'ready', 'run': None,
                      'capabilities': {'commands': {'async': {'kinds': ['model.install']}}}}
        self.busy = self.unresolved = False
        self.refreshes = 0
    def refresh(self): self.refreshes += 1


class ModelRegistrationHTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.photos = Photos(); self.requests = []; self.headers = []; self.records = {}
        self.error = None; self.async_mode = True; self.block_response = False
        self.response_ready = threading.Event(); self.response_release = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                outer.requests.append(('POST', self.path, deepcopy(body)))
                outer.headers.append(self.headers.get('Accept-Language'))
                # These are the server's actual normalization rules, independent
                # of the app helper. Receipt classes derive from this request.
                concept = re.sub(r'\s+', ' ', str(body['concept']).strip().lower())
                if len(concept) > 3 and concept.endswith('s') and not concept.endswith('ss'):
                    concept = concept[:-1]
                detector = {'card_id': body.get('card_id') or 'file:0123456789abcdef', 'source': 'hf' if body.get('card_id') else 'file',
                            'classes': [concept], 'runtime': 'onnxruntime', 'revision': 'fixture_v1'}
                command = {'command_id': body['command_id'], 'kind': 'model.install',
                           'server_instance_id': body['expected_server_instance_id'],
                           'state': 'failed' if outer.error else 'succeeded'}
                if outer.error: command['error'] = deepcopy(outer.error)
                else: command['receipt'] = {'detector': detector}
                outer.records[body['command_id']] = command
                outer.response_ready.set()
                if outer.block_response: outer.response_release.wait(4)
                if outer.async_mode:
                    self.reply(202, {'command': {key: command[key] for key in ('command_id', 'kind', 'server_instance_id')} | {'state': 'started'}})
                elif outer.error: self.reply(400, error=outer.error)
                else: self.reply(201, {'command': command, 'detector': detector})
            def do_GET(self):
                outer.requests.append(('GET', self.path, None))
                outer.headers.append(self.headers.get('Accept-Language'))
                if self.path.startswith('/api/v1/commands/'):
                    self.reply(200, {'command': deepcopy(outer.records[self.path.rsplit('/', 1)[1]])})
                else: self.reply(200, {'sources': [], 'detectors': [], 'identity': {'models': {}, 'persons': []}})
            def reply(self, status, data=None, error=None):
                packet = {'api_version': ext.API_VERSION, 'server_instance_id': SID,
                          'error' if error else 'data': error if error else data}
                raw = json.dumps(packet).encode()
                self.send_response(status); self.send_header('Content-Length', str(len(raw)))
                self.end_headers(); self.wfile.write(raw)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.addCleanup(self.response_release.set)
        api = SimpleNamespace(origin=f'http://127.0.0.1:{self.server.server_port}',
                              identity='registration-fixture-only', transport_available=True)
        self.bridge = ext.TaskExtensions(api, self.photos, self.temp.name, allow_write=True)
        self.bridge._photo_changed()
        self.addCleanup(self.close_bridge)
        ext._locale.set_language('ko'); self.addCleanup(ext._locale.set_language, 'ko')

    def close_bridge(self):
        self.bridge.close(); APP.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.bridge.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            APP.processEvents(); time.sleep(.005)
        self.assertTrue(predicate(), self.bridge.state)

    def register(self, concept='potholes', **options):
        self.bridge.registerServerModel(json.dumps({'path': '~/models/model.onnx', 'concept': concept,
                    'label_map': {'LABEL_0': concept}, 'consent': {'register': True}, **options}))

    def finish(self):
        if self.async_mode:
            self.wait(lambda: self.bridge._command_timer.isActive())
            self.bridge.checkCommand()
        self.wait(lambda: not self.bridge._pending and self.bridge._command is None)

    def posts(self): return [row for row in self.requests if row[0] == 'POST']

    def test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion(self):
        self.async_mode = False; self.photos.state['capabilities'] = {}
        self.register(); self.finish()
        body = self.posts()[0][2]
        self.assertEqual(body['path'], '~/models/model.onnx')
        self.assertEqual(body['concept'], 'pothole')
        self.assertEqual(body['label_map'], {'LABEL_0': 'pothole'})
        self.assertNotIn('download', body['consent']); self.assertNotIn('register', body['consent'])
        self.assertEqual(self.bridge.state['detectors'][0]['classes'], ['pothole'])
        self.assertEqual(self.bridge.state['detectors'][0]['registration_concept'], 'pothole')
        self.assertIsNone(self.bridge.state['error']); self.assertFalse(self.bridge._uncertain)
        self.assertEqual(len(self.posts()), 1)

    def test_async_double_spaces_finish_with_original_request_language(self):
        ext._locale.set_language('en'); self.register('Road  potholes')
        ext._locale.set_language('ko'); self.finish()
        body = self.posts()[0][2]
        self.assertEqual(body['concept'], 'road pothole')
        self.assertEqual(body['label_map'], {'LABEL_0': 'road pothole'})
        self.assertIs(body['async'], True)
        self.assertEqual(self.bridge.state['detectors'][0]['classes'], ['road pothole'])
        self.assertIn('Model registered', self.bridge.state['message'])
        self.assertEqual(self.headers[0], 'en')
        self.assertEqual(len(self.posts()), 1)

    def test_sync_error_preserves_complete_original_and_guidance_without_sending_again(self):
        self.async_mode = False; self.photos.state['capabilities'] = {}
        self.error = {'code': 'format_not_supported', 'message': _KO["text_7be04b53a016"],
                      'status': 400, 'retryable': False,
                      'details': {'output_shape': [1, 32, 8400], 'layout': {'task': 'segment'}}}
        self.register(); self.finish()
        self.assertEqual(self.bridge.state['error']['server_error'], self.error)
        self.assertNotIn(_KO["text_2b0233b7948c"], self.bridge.state['error']['message'])
        self.assertEqual(self.bridge.state['error']['code'], 'format_not_supported')
        self.assertEqual(len(self.posts()), 1); self.assertFalse(self.bridge._journal.exists())
        ext._locale.set_language('en'); APP.processEvents(); self.bridge.checkCommand(); APP.processEvents()
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.bridge.state['error']['server_error'], self.error)

    def test_async_terminal_error_preserves_full_message_and_details_without_replay(self):
        self.error = {'code': 'onnx_bad_layout', 'message': 'Output contains normalized coordinates: ' + 'x' * 507,
                      'status': 400, 'retryable': False,
                      'details': {'output_shape': [1, 6, 300], 'future': {'normalized': True}}}
        ext._locale.set_language('en'); self.register(); ext._locale.set_language('ko'); self.finish()
        error = self.bridge.state['error']
        self.assertEqual(error['server_error'], self.error)
        self.assertEqual(error['code'], 'onnx_bad_layout')
        self.assertIn('could not be registered', error['message'])
        self.assertEqual(self.bridge.state['command']['state'], 'failed')
        self.assertFalse(self.bridge._journal.exists()); self.assertFalse(self.bridge._uncertain)
        self.bridge.checkCommand(); APP.processEvents(); self.assertEqual(len(self.posts()), 1)

    def test_server_change_cannot_accept_stale_registration_or_replay_it(self):
        self.block_response = True; self.register()
        self.wait(self.response_ready.is_set)
        self.photos.state['server_instance_id'] = 'fixture_other_server'
        self.photos.stateChanged.emit('{}'); self.response_release.set()
        self.wait(lambda: not self.bridge._pending)
        self.assertEqual(self.bridge.state['detectors'], [])
        self.assertTrue(self.bridge._uncertain); self.assertTrue(self.bridge._journal.exists())
        self.assertEqual(len(self.posts()), 1)


if __name__ == '__main__': unittest.main()
