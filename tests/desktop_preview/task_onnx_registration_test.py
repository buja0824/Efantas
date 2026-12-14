"""ONNX app registration through synthetic HTTP; no models, downloads or user files."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_onnx_registration_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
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
SID = 'fixture_onnx_server'
CARD = {'card_id': 'hf:fixture/onnx-pothole', 'source': 'hf', 'runnable': True,
        'format': 'onnx', 'runtime': 'onnxruntime', 'labels': [],
        'onnx': {'file': None, 'files': [{'file': 'small.onnx', 'mb': 1.}, {'file': 'large.onnx', 'mb': 2.}]}}
NOTICE = {'version': 'future-version', 'kind': 'unclear', 'consent_key': 'fixture_notice_unclear',
          'license': 'unknown', 'file_license': None, 'text': _KO["text_47d8b46406e3"],
          'target': {'hf_id': 'fixture/onnx-pothole', 'revision': 'fixture-revision', 'file': 'small.onnx'},
          'future_field': {'language': 'ko', 'text_digest': 'fixture-digest'}}
NOTICE2 = {**NOTICE, 'kind': 'copyleft', 'consent_key': 'fixture_notice_copyleft',
           'text': _KO["text_08c2da6a5494"]}


class BodyValidationTest(unittest.TestCase):
    def test_optional_model_metadata_types_fail_before_native_callbacks(self):
        for field in ('onnx', 'license_notice', 'export_hint', 'license_ack', 'replaced'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                ext.model_card({**CARD, field: ['malformed metadata']})
        self.assertEqual(ext.model_card({'card_id':'file:0123456789abcdef', 'source':'file', 'name':'detector.onnx'})['title'], 'detector.onnx')

    def test_onnx_lets_server_choose_default_score_and_class_names(self):
        raw = {'card_id': CARD['card_id'], 'concept': 'pothole', 'file': 'small.onnx', 'consent': {'download': True}}
        body = ext.install_body(raw, [CARD], 'pothole', SID)
        self.assertEqual(body['file'], 'small.onnx')
        self.assertNotIn('score_min', body)
        self.assertNotIn('label_map', body)
        self.assertEqual(body['expected_server_instance_id'], SID)

    def test_onnx_numeric_labels_and_user_score_forward_without_guessed_mapping(self):
        raw = {'card_id': CARD['card_id'], 'concept': 'pothole', 'file': 'small.onnx',
               'labels': ['0', '1'], 'label_map': {'1': 'pothole'}, 'score_min': .25, 'consent': {'download': True}}
        body = ext.install_body(raw, [CARD], 'pothole', SID)
        self.assertEqual(body['labels'], ['0', '1'])
        self.assertEqual(body['label_map'], {'1': 'pothole'})
        self.assertEqual(body['score_min'], .25)

    def test_dynamic_consent_is_bound_to_original_notice_without_forwarding_notice(self):
        raw = {'card_id': CARD['card_id'], 'concept': 'pothole', 'file': 'small.onnx',
               'consent': {'download': True, NOTICE['consent_key']: True}}
        body = ext.install_body(raw, [CARD], 'pothole', SID, notices=(NOTICE,))
        self.assertIs(body['consent'][NOTICE['consent_key']], True)
        self.assertNotIn('notice_confirm', body)
        self.assertNotIn('notice', body)
        with self.assertRaises(ValueError):
            ext.install_body(raw, [CARD], 'pothole', SID)
        bad = deepcopy(raw); bad['consent']['unseen_permission'] = True
        with self.assertRaises(ValueError):
            ext.install_body(bad, [CARD], 'pothole', SID, notices=(NOTICE,))

    def test_server_path_is_not_desktop_upload_and_explicit_register_is_app_only(self):
        for path in ('/srv/models/fixture.onnx', r'C:\Models\fixture.onnx', r'\\server\models\fixture.onnx'):
            body = ext.file_body({'path': path, 'concept': 'pothole', 'consent': {'register': True}}, SID)
            self.assertEqual(body['path'], path)
            self.assertEqual(body['expected_server_instance_id'], SID)
            self.assertNotIn('card_id', body)
            self.assertNotIn('score_min', body)
            self.assertNotIn('register', body.get('consent', {}))
            self.assertNotIn('download', body.get('consent', {}))
        for patch in ({'path': 'relative.onnx'}, {'path': '/srv/fixture.pt'}, {'path': 'https://example.test/model.onnx'},
                      {'consent': {}}, {'card_id': CARD['card_id']}, {'path': '/srv/fixture\0.onnx'}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                ext.file_body({'path': '/srv/fixture.onnx', 'concept': 'pothole', 'consent': {'register': True}, **patch}, SID)


class Photos(QObject):
    stateChanged = Signal(str)
    def __init__(self):
        super().__init__()
        self.state = {'server_instance_id': SID, 'connection': 'ready', 'run': None, 'capabilities': {}}
        self.busy = self.unresolved = False
        self.invalidations = self.refreshes = 0
    def invalidatePlanning(self): self.invalidations += 1
    def refresh(self): self.refreshes += 1


class ONNXHTTPTest(unittest.TestCase):
    """Historical server without bound-form advertisement: explicit bool compatibility."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.photos = Photos(); self.requests = []; self.records = {}; self.errors = []
        self.async_mode = self.drop_reply = False
        self.detectors = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                outer.requests.append(('POST', self.path, body))
                if self.path != '/api/v1/models/extra':
                    self.reply(404, error={'code': 'unsupported', 'message': 'synthetic'}); return
                error = outer.errors.pop(0) if outer.errors else None
                detector = {'card_id': 'file:0123456789abcdef' if 'path' in body else CARD['card_id'],
                            'source': 'file' if 'path' in body else 'hf', 'runtime': 'onnxruntime',
                            'name': 'fixture.onnx', 'classes': ['pothole'], 'score_min': .25,
                            'sha256': '0' * 64, 'onnx': {'names': ['pothole'], 'layout': {'kind': 'raw'}},
                            'replaced': {'classes_removed': ['gadget']}}
                command = {'command_id': body['command_id'], 'kind': 'model.install',
                           'server_instance_id': body['expected_server_instance_id'],
                           'state': 'failed' if error else 'succeeded'}
                if error: command['error'] = deepcopy(error)
                else:
                    command['receipt'] = {'detector': detector}
                    outer.detectors = [detector]
                outer.records[command['command_id']] = command
                if outer.drop_reply:
                    self.send_response(200); self.end_headers(); self.wfile.write(b'{lost'); return
                if outer.async_mode:
                    self.reply(202, {'command': {**command, 'state': 'started', 'error': {}, 'receipt': {}}}); return
                if error:
                    self.reply(400, error=error); return
                self.reply(201, {'command': command, 'detector': detector})
            def do_GET(self):
                outer.requests.append(('GET', self.path, None))
                if self.path.startswith('/api/v1/commands/'):
                    command = outer.records[self.path.rsplit('/', 1)[1]]
                    self.reply(200, {'command': command}); return
                self.reply(200, {'sources': [], 'detectors': outer.detectors, 'identity': {'models': {}, 'persons': []}})
            def reply(self, status, data=None, error=None):
                envelope = {'api_version': 'efantas.api/v0', 'server_instance_id': outer.photos.state['server_instance_id'],
                            'error' if error else 'data': error if error else data}
                raw = json.dumps(envelope).encode()
                self.send_response(status); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        api = SimpleNamespace(origin='http://127.0.0.1:' + str(self.server.server_port), identity='onnx-fixture-only', transport_available=True)
        self.bridge = ext.TaskExtensions(api, self.photos, self.temp.name, allow_write=True)
        self.bridge._photo_changed()
        self.bridge.state.update(candidates=[deepcopy(CARD)], concept='pothole')
        self.addCleanup(self.cleanup_bridge)

    def cleanup_bridge(self):
        self.bridge.close(); APP.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.bridge.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            APP.processEvents(); time.sleep(.005)
        self.assertTrue(predicate(), self.bridge.state)

    def settle(self):
        self.wait(lambda: not self.bridge._pending and self.bridge._command is None)

    def posts(self): return [r for r in self.requests if r[0] == 'POST']

    def request(self, consent=None, **fields):
        return {'card_id': CARD['card_id'], 'concept': 'pothole', 'file': 'small.onnx',
                'consent': {'download': True, **(consent or {})}, **fields}

    def test_sync_notice_preserved_and_only_explicit_confirmation_submits_new_command(self):
        self.errors = [{'code': 'consent_required', 'message': 'server notice',
                        'details': {'consent_key': NOTICE['consent_key'], 'notice': deepcopy(NOTICE), 'labels': ['pothole']}}]
        self.bridge.installModel(json.dumps(self.request()))
        self.settle()
        self.assertEqual(self.bridge.state['error']['details']['notice'], NOTICE)
        self.assertEqual(self.bridge.state['error']['details']['consent_key'], NOTICE['consent_key'])
        APP.processEvents(); self.bridge.refresh(); self.settle()
        self.assertEqual(len(self.posts()), 1)
        self.bridge.installModel(json.dumps(self.request({NOTICE['consent_key']: True})))
        self.settle()
        self.assertEqual(len(self.posts()), 2)
        first, second = [r[2] for r in self.posts()]
        self.assertNotEqual(first['command_id'], second['command_id'])
        self.assertIs(second['consent'][NOTICE['consent_key']], True)
        self.assertNotIn('score_min', second)
        self.assertEqual(self.bridge.state['detectors'][0]['runtime'], 'onnxruntime')
        self.assertEqual(self.photos.invalidations, 2)

    def test_rapid_second_native_registration_does_not_overwrite_the_pending_command(self):
        self.bridge.installModel(json.dumps(self.request()))
        command_id = self.bridge._command['command_id']
        self.bridge.installModel(json.dumps(self.request()))
        self.assertEqual(self.bridge._command['command_id'], command_id)
        self.settle()
        self.assertEqual(len(self.posts()), 1)

    def test_async_failure_keeps_labels_and_notice_without_reposting(self):
        self.async_mode = True
        self.photos.state['capabilities'] = {'commands': {'async': {'kinds': ['model.install']}}}
        details = {'consent_key': NOTICE['consent_key'], 'notice': deepcopy(NOTICE), 'labels': ['0', '1']}
        self.errors = [{'code': 'consent_required', 'message': 'server notice', 'details': details}]
        self.bridge.installModel(json.dumps(self.request()))
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.bridge.checkCommand(); self.settle()
        self.assertEqual(self.bridge.state['error']['code'], 'consent_required')
        self.assertEqual(self.bridge.state['error']['details'], details)
        self.assertEqual(len(self.posts()), 1)
        self.assertFalse(self.bridge._journal.exists())

    def test_async_missing_class_names_keeps_actual_count_and_output_shape_details(self):
        self.async_mode = True
        self.photos.state['capabilities'] = {'commands': {'async': {'kinds': ['model.install']}}}
        details = {'class_count_candidates': [2, 3], 'output_shape': [1, 7, 8400]}
        self.errors = [{'code': 'labels_required', 'message': 'server class names required', 'details': details}]
        self.bridge.installModel(json.dumps(self.request()))
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.bridge.checkCommand(); self.settle()
        self.assertEqual(self.bridge.state['error']['code'], 'labels_required')
        self.assertEqual(self.bridge.state['error']['details'], details)
        self.assertEqual(len(self.posts()), 1)
        self.bridge.installModel(json.dumps(self.request(labels=['crack', 'pothole'], label_map={'pothole': 'pothole'})))
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.bridge.checkCommand(); self.settle()
        self.assertEqual(len(self.posts()), 2)
        self.assertEqual(self.posts()[1][2]['labels'], ['crack', 'pothole'])

    def test_different_notice_kind_requires_its_own_explicit_confirmation(self):
        self.errors = [{'code': 'consent_required', 'message': 'server notice',
                        'details': {'consent_key': n['consent_key'], 'notice': deepcopy(n)}} for n in (NOTICE, NOTICE2)]
        self.bridge.installModel(json.dumps(self.request())); self.settle()
        self.bridge.installModel(json.dumps(self.request({NOTICE['consent_key']: True}))); self.settle()
        self.assertEqual(self.bridge.state['error']['details']['notice'], NOTICE2)
        self.assertEqual(len(self.posts()), 2)
        self.bridge.installModel(json.dumps(self.request({NOTICE['consent_key']: True, NOTICE2['consent_key']: True})))
        self.settle()
        self.assertEqual(len(self.posts()), 3)
        self.assertEqual(len({p[2]['command_id'] for p in self.posts()}), 3)

    def test_file_registration_accepts_server_returned_file_id_without_upload_or_download(self):
        self.bridge.registerServerModel(json.dumps({'path': '/srv/models/fixture.onnx', 'concept': 'pothole', 'consent': {'register': True}}))
        self.settle()
        self.assertEqual(len(self.posts()), 1)
        payload = self.posts()[0][2]
        self.assertEqual(payload['path'], '/srv/models/fixture.onnx')
        self.assertNotIn('card_id', payload)
        self.assertNotIn('register', payload.get('consent', {}))
        self.assertNotIn('download', payload.get('consent', {}))
        row = self.bridge.state['detectors'][0]
        self.assertEqual(row['card_id'], 'file:0123456789abcdef')
        self.assertEqual(row['source'], 'file')
        self.assertEqual(row['name'], 'fixture.onnx')
        self.assertIn('gadget', json.dumps(self.bridge.state, ensure_ascii=False))

    def test_lost_file_registration_reply_recovers_command_without_resubmitting_path(self):
        self.drop_reply = True
        self.bridge.registerServerModel(json.dumps({'path': '/srv/models/fixture.onnx', 'concept': 'pothole', 'consent': {'register': True}}))
        self.settle()
        self.assertEqual(len(self.posts()), 1)
        self.assertTrue(any(r[0] == 'GET' and r[1].startswith('/api/v1/commands/') for r in self.requests))
        self.assertEqual(self.bridge.state['detectors'][0]['card_id'], 'file:0123456789abcdef')
        self.assertFalse(self.bridge._journal.exists())

    def test_server_change_discards_old_license_confirmation(self):
        self.assertEqual(json.loads(self.bridge.getState())['server_instance_id'], SID)
        self.errors = [{'code': 'consent_required', 'message': 'server notice',
                        'details': {'consent_key': NOTICE['consent_key'], 'notice': deepcopy(NOTICE)}}]
        self.bridge.installModel(json.dumps(self.request())); self.settle()
        self.photos.state['server_instance_id'] = 'fixture_onnx_server_restarted'
        self.photos.stateChanged.emit('{}'); APP.processEvents()
        self.assertEqual(json.loads(self.bridge.getState())['server_instance_id'], 'fixture_onnx_server_restarted')
        self.bridge.state.update(candidates=[deepcopy(CARD)], concept='pothole')
        self.bridge.installModel(json.dumps(self.request({NOTICE['consent_key']: True})))
        APP.processEvents()
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.bridge.state['error']['code'], 'invalid_install')

    def test_different_selected_file_cannot_reuse_earlier_file_notice(self):
        self.errors = [{'code': 'consent_required', 'message': 'server notice',
                        'details': {'consent_key': NOTICE['consent_key'], 'notice': deepcopy(NOTICE)}}]
        self.bridge.installModel(json.dumps(self.request())); self.settle()
        self.bridge.installModel(json.dumps(self.request({NOTICE['consent_key']: True}, file='large.onnx')))
        APP.processEvents()
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.bridge.state['error']['code'], 'invalid_install')


class CurrentONNXHTTPTest(unittest.TestCase):
    """The current object/list contract runs through the actual native HTTP client."""
    def setUp(self):
        self.fixture = ONNXHTTPTest('test_sync_notice_preserved_and_only_explicit_confirmation_submits_new_command')
        self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        current = json.loads((Path(__file__).resolve().parents[2] / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']['capabilities.current']['body']['data']
        self.fixture.photos.state['capabilities'] = {'model_library': deepcopy(current['model_library'])}
        self.fixture.bridge._photo_changed()

    @staticmethod
    def ack(notice):
        return {'version': notice['version'], 'target': deepcopy(notice['target']),
                'text_sha256': hashlib.sha256(notice['text'].encode('utf-8')).hexdigest()}

    def run_notice_retry(self, async_mode=False):
        fixture = self.fixture
        fixture.async_mode = async_mode
        if async_mode:
            fixture.photos.state['capabilities']['commands'] = {'async': {'kinds': ['model.install']}}
        fixture.errors = [{'code': 'consent_required', 'message': NOTICE['text'],
                           'details': {'consent_key': NOTICE['consent_key'], 'notice': deepcopy(NOTICE)}}]
        fixture.bridge.installModel(json.dumps(fixture.request())); fixture.settle()
        self.assertEqual(len(fixture.posts()), 1)
        self.assertEqual(fixture.bridge.state['model_ack_forms'], ['object', 'list'])
        self.assertEqual(fixture.bridge.state['model_review']['notices'], [NOTICE])
        for invalid in (True, {**self.ack(NOTICE), 'version': 'old'},
                        {**self.ack(NOTICE), 'text_sha256': '0' * 64},
                        {**self.ack(NOTICE), 'target': {**NOTICE['target'], 'file': 'large.onnx'}}):
            fixture.bridge.installModel(json.dumps(fixture.request({NOTICE['consent_key']: invalid})))
            APP.processEvents()
            self.assertEqual(fixture.bridge.state['error']['code'], 'invalid_install')
            self.assertEqual(len(fixture.posts()), 1)
        fixture.bridge.installModel(json.dumps(fixture.request({NOTICE['consent_key']: self.ack(NOTICE)})))
        fixture.settle()
        self.assertEqual(len(fixture.posts()), 2)
        first, last = [row[2] for row in fixture.posts()]
        self.assertNotEqual(first['command_id'], last['command_id'])
        self.assertEqual(last['consent'][NOTICE['consent_key']], self.ack(NOTICE))
        self.assertEqual(fixture.bridge.state['detectors'][0]['runtime'], 'onnxruntime')
        if async_mode:
            self.assertTrue(last['async'])
            self.assertTrue(any(row[1].startswith('/api/v1/commands/') for row in fixture.requests))

    def test_current_sync_receipt_requires_exact_bound_notice_on_manual_retry(self):
        self.run_notice_retry()

    def test_current_async_receipt_requires_exact_bound_notice_on_manual_retry(self):
        self.run_notice_retry(async_mode=True)


if __name__ == '__main__': unittest.main()
