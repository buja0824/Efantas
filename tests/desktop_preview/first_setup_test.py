"""First preparation uses synthetic HTTP only; it never downloads a model."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "first_setup_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.first_setup import FirstSetup, preparation_status, progress_view, download_support

ROOT = Path(__file__).resolve().parents[2]
RESPONSES = json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']
FRESH = RESPONSES['setup.status_fresh_install']['body']['data']


class ReadClient(QObject):
    connectionChanged = Signal(str)


class Fixture:
    def __init__(self):
        self.sid = 'setup_fixture'
        self.requests, self.commands = [], {}
        self.command_state = 'succeeded'
        self.swap_on_check = False
        self.cap_reads = 0
        self.download_flags = {'progress': True, 'cancel': True}
        self.cancel_requested, self.progress_reads = False, 0
        self.languages, self.setup_error, self.command_error = [], None, None
        outer = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self): self.serve('GET')
            def do_POST(self): self.serve('POST')
            def serve(self, method):
                data = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                body = json.loads(data) if data else None
                outer.requests.append((method, self.path, body))
                outer.languages.append(self.headers.get('Accept-Language'))
                status, value = 200, {}
                if self.path == '/api/v1/capabilities':
                    outer.cap_reads += 1
                    if outer.swap_on_check and outer.cap_reads > 1: outer.sid = 'changed_fixture'
                    value = {'setup': {'status': {'method': 'GET', 'path': '/api/v1/setup'}},
                             'commands': {'async': {'kinds': ['setup.prepare'], **outer.download_flags}}}
                elif self.path == '/api/v1/setup':
                    if outer.setup_error: status, value = 409, deepcopy(outer.setup_error)
                    else: value = deepcopy(FRESH)
                elif self.path == '/api/v1/setup/prepare':
                    outer.commands[body['command_id']] = dict(body, _sid=outer.sid)
                    status = 202
                    value = {'command': {'command_id': body['command_id'], 'state': 'started'}}
                elif self.path.startswith('/api/v1/commands/') and self.path.endswith('/cancel'):   # Download cancellation (2026-10-11).
                    cid = self.path.split('/')[-2]
                    if cid not in outer.commands or outer.command_state != 'progress':
                        status, value = 409, {'code': 'command_not_running', 'message': 'synthetic'}
                    elif (body or {}).get('expected_server_instance_id') != outer.commands[cid]['_sid']:
                        status, value = 409, {'code': 'server_instance_mismatch', 'message': 'synthetic'}
                    else:
                        outer.cancel_requested = True
                        status, value = 202, {'command': {'command_id': cid, 'state': 'started'}, 'cancel_requested': True}
                elif self.path.startswith('/api/v1/commands/'):
                    cid = self.path.rsplit('/', 1)[-1]
                    if cid not in outer.commands:
                        status, value = 404, {'code': 'command_not_found', 'message': 'not received'}
                    elif outer.command_state == 'progress':                       # Downloading: the server provides progress.
                        if outer.cancel_requested and outer.progress_reads >= 1:
                            value = {'command': {'command_id': cid, 'kind': 'setup.prepare', 'server_instance_id': outer.commands[cid]['_sid'],
                                                 'state': 'cancelled', 'cancel': {'bytes_done': 40, 'partial': 'partial_removed'}}}
                            outer.command_state = 'cancelled'
                        else:
                            outer.progress_reads += 1
                            value = {'command': {'command_id': cid, 'kind': 'setup.prepare', 'server_instance_id': outer.commands[cid]['_sid'],
                                                 'state': 'started', 'progress': {'phase': 'downloading', 'bytes_done': 40, 'bytes_total': 100, 'percent': 40.0,
                                                 'files_done': 1, 'files_total': 3, 'rate_bytes_per_s': 10, 'eta_s': 6, 'cancellable': True,
                                                 'cancel_requested': outer.cancel_requested, 'elapsed_s': 2.0}}}
                    else:
                        value = {'command': {'command_id': cid, 'kind': 'setup.prepare',
                            'server_instance_id': outer.commands[cid]['_sid'], 'state': outer.command_state,
                            'receipt': {'prepared': {'item': outer.commands[cid]['item']}}}}
                        if outer.command_error: value['command']['error'] = deepcopy(outer.command_error)
                packet = {'api_version': 'efantas.api/v0', 'server_instance_id': outer.sid,
                          'error' if status >= 400 else 'data': value}
                raw = json.dumps(packet).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                try: self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError): pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = 'http://127.0.0.1:' + str(self.server.server_port)
    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()


class StatusTests(unittest.TestCase):
    def test_preparation_method_note_is_original_and_bounded(self):
        data = deepcopy(FRESH)
        row = next(r for r in data['items'] if r['id'] == 'detector')
        row['how']['note'] = _KO["text_7f26eb946f01"]
        got = next(r for r in preparation_status(data, language='en')['items'] if r['id'] == 'detector')
        self.assertEqual(got['how']['note'], row['how']['note'])
        for invalid in (None, True, ['text'], 'x' * 4001):
            row['how']['note'] = invalid
            with self.subTest(value=type(invalid).__name__), self.assertRaises(ValueError):
                preparation_status(data, language='en')

    def test_progress_requires_declared_support_and_valid_numbers(self):
        self.assertEqual(download_support({}, 'setup.prepare'), {'progress': False, 'cancel': False})
        self.assertFalse(download_support({'commands': {'async': {'kinds': ['setup.prepare'], 'progress': 'true'}}}, 'setup.prepare')['progress'])
        valid = {'phase': 'downloading', 'bytes_done': 40, 'bytes_total': 100, 'percent': 40,
                 'files_done': 0, 'files_total': 1, 'rate_bytes_per_s': None, 'eta_s': None,
                 'elapsed_s': 2, 'cancellable': True, 'cancel_requested': False}
        self.assertEqual(progress_view(valid)['percent'], 40)
        for field, value in (('percent', 101), ('files_done', 0.5), ('bytes_done', 101), ('files_total', True), ('eta_s', float('nan'))):
            with self.subTest(field=field): self.assertIsNone(progress_view({**valid, field: value}))

    def test_recorded_setup_both_states(self):
        for name in ('setup.status_fresh_install', 'setup.status_after_first_models'):
            got = preparation_status(RESPONSES[name]['body']['data'])
            self.assertEqual(len(got['items']), 8)
            self.assertTrue(all(type(x) is bool for x in got['features'].values()))

    def test_arbitrary_paths_and_bodies_rejected(self):
        for edit in ('path', 'body'):
            data = deepcopy(FRESH)
            row = next(r for r in data['items'] if r['id'] == 'plate_detector')
            if edit == 'path': row['how']['path'] = '/api/danger'
            else: row['how']['body']['exec'] = 'anything'
            with self.assertRaises(ValueError): preparation_status(data)

    def test_optional_person_reid_direct_metadata_and_strict_download(self):
        data = deepcopy(FRESH)
        row = {'id': 'person_reid', 'state': 'missing', 'required': False,
               'title': _KO["text_576b1c6ab0ee"], 'note': _KO["text_aa9b4f911c4e"],
               'model': {'card_id': 'omz:person-reidentification-retail-0277',
                         'license': 'apache-2.0', 'commercial_use': 'allowed', 'size_mb': 9.6,
                         'checked_revision': 'omz-2023.0', 'source': 'https://github.com/openvinotoolkit/open_model_zoo'},
               'how': {'kind': 'download', 'method': 'POST', 'path': '/api/v1/setup/prepare',
                       'body': {'item': 'person_reid', 'consent': {'download': True}}}}
        data['items'].insert(-1, row)
        data['features']['person_relink'] = False
        got = preparation_status(data)
        self.assertEqual(got['next'], data['next'])
        self.assertEqual(next(r for r in got['items'] if r['id'] == 'person_reid')['model'], row['model'])
        self.assertFalse(got['features']['person_relink'])
        for mutation in ('unknown_item', 'path', 'body'):
            invalid = deepcopy(data)
            changed = next(r for r in invalid['items'] if r['id'] == 'person_reid')
            if mutation == 'unknown_item': changed['id'] = 'unknown_model'
            elif mutation == 'path': changed['how']['path'] = '/api/execute'
            else: changed['how']['body']['exec'] = 'unexpected'
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                preparation_status(invalid)

    def test_required_order_and_unknown_boolean_rejected(self):
        data = deepcopy(FRESH); data['next'] = 'ocr'
        with self.assertRaises(ValueError): preparation_status(data)

    def test_nonfinite_model_size_rejected_before_json_signal(self):
        data = deepcopy(FRESH)
        row = next(r for r in data['items'] if r.get('model'))
        row['model']['size_mb'] = float('nan')
        with self.assertRaises(ValueError): preparation_status(data)
        data = deepcopy(FRESH); data['features']['count_and_find'] = 'true'
        with self.assertRaises(ValueError): preparation_status(data)


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])
    def setUp(self):
        self.app.setProperty('efantas_app_language', 'ko')
        self.fixture = Fixture()
        self.folder = tempfile.TemporaryDirectory(prefix='efantas-setup-test-')
        self.api = ReadClient(); self.api.origin = self.fixture.origin
        self.api.identity = 'synthetic_setup'; self.api.transport_available = True
        self.client = FirstSetup(self.api, self.folder.name, self.api, allow_prepare=True)
    def tearDown(self):
        self.client.close(); self.app.processEvents(); self.fixture.close(); self.folder.cleanup()
        self.app.setProperty('efantas_app_language', 'ko')
    def wait(self, predicate):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            self.app.processEvents()
            if predicate(): return
            time.sleep(.005)
        self.fail('native state timed out: ' + self.client.getState())
    def load(self):
        self.client.refresh()
        self.wait(lambda: self.client.state['status'] == 'ready')

    def test_request_language_snapshot_and_original_server_fields(self):
        self.app.setProperty('efantas_app_language', 'en')
        self.client.refresh()
        # Change the preference before either asynchronous response arrives.
        self.app.setProperty('efantas_app_language', 'ko')
        self.wait(lambda: self.client.state['status'] == 'ready')
        self.assertEqual(self.fixture.languages, ['en', 'en'])
        self.assertEqual(self.client.state['message'], 'Review the required setup and optional features.')
        self.assertEqual(json.loads(self.client.getState())['message_key'], 'setup.native.ready')
        self.assertEqual(self.client.state['items'][0]['title'], FRESH['items'][0]['title'])
        original_model = next(row['model'] for row in FRESH['items'] if row.get('model'))
        self.assertEqual(next(row['model'] for row in self.client.state['items'] if row.get('model')), original_model)
        self.load()
        self.assertEqual(self.fixture.languages[-2:], ['ko', 'ko'])
        self.assertEqual(self.client.state['message'], _KO["text_857e39a239e1"])
        self.assertFalse(any(method == 'POST' for method, *_ in self.fixture.requests))

    def test_language_switch_reads_existing_command_without_replay(self):
        self.app.setProperty('efantas_app_language', 'en')
        self.fixture.command_state = 'started'
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('command_state') == 'started')
        self.client.poll.stop()
        original = deepcopy(self.client._command)
        self.app.setProperty('efantas_app_language', 'ko')
        before = len(self.fixture.requests)
        self.client.recover()
        self.wait(lambda: len(self.fixture.requests) > before and not self.client._loading)
        self.client.poll.stop()
        self.assertEqual(self.fixture.languages[-1], 'ko')
        self.assertEqual(self.client._command, original)
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), 1)

    def test_structured_server_failure_and_failed_command_keep_original_diagnostics(self):
        self.app.setProperty('efantas_app_language', 'en')
        error = {'code': 'fixture_failure', 'message': '服务器原文错误', 'details': {'path': '/fixture/original', 'revision': 'v1'}}
        self.fixture.setup_error = error
        self.client.refresh()
        self.wait(lambda: self.client.state['status'] == 'error')
        self.assertEqual(self.client.state['server_error'], error)
        self.assertEqual(self.client.state['message'], 'Preparation status could not be loaded. Try checking again.')
        self.fixture.setup_error = None; self.fixture.command_state = 'failed'; self.fixture.command_error = error
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('last_result', {}).get('state') == 'failed')
        self.wait(lambda: self.client.state['status'] == 'ready')
        self.assertEqual(self.client.state['last_result']['error'], error)
        # Even identical text from a blocker is not app-origin presentation copy.
        self.client.blocker = lambda: 'Review the required setup and optional features.'
        self.client.prepare('plate_detector', True)
        self.assertIsNone(json.loads(self.client.getState())['message_key'])
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), 1)

    def test_connect_is_read_only_and_unknown_license_not_permission(self):
        self.api.connectionChanged.emit(json.dumps({'status': 'ready'}))
        self.wait(lambda: self.client.state['status'] == 'ready')
        self.assertFalse(any(method == 'POST' for method, *_ in self.fixture.requests))
        self.assertEqual(self.client.state['next'], 'detector')
        self.assertFalse(self.client.state['features']['count_and_find'])
        self.client.prepare('plate_detector', False)
        self.assertFalse(any(method == 'POST' for method, *_ in self.fixture.requests))

    def test_explicit_async_download_receipt_and_no_replay(self):
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('last_result', {}).get('state') == 'succeeded')
        posts = [r for r in self.fixture.requests if r[0] == 'POST']
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][2]['expected_server_instance_id'], self.fixture.sid)
        self.assertEqual(posts[0][2]['consent'], {'download': True})
        self.assertFalse(self.client._journal.exists())
        self.client.recover(); self.app.processEvents()
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), 1)

    def test_server_changes_before_write_no_post(self):
        self.load(); self.fixture.swap_on_check = True
        self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state['status'] == 'error')
        self.assertFalse(any(method == 'POST' for method, *_ in self.fixture.requests))

    def test_restart_recovers_started_journal_by_get(self):
        self.fixture.command_state = 'started'
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('command_state') == 'started')
        self.client.close()
        self.client = FirstSetup(self.api, self.folder.name, self.api, allow_prepare=True)
        self.load()
        self.fixture.command_state = 'succeeded'; self.client.recover()
        self.wait(lambda: self.client.state.get('last_result', {}).get('state') == 'succeeded')
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), 1)

    def test_interrupted_and_missing_receipts_require_acknowledgement(self):
        self.fixture.command_state = 'interrupted'
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('command_state') == 'interrupted')
        self.assertTrue(self.client._journal.exists())
        self.assertFalse(json.loads(self.client.getState())['can_prepare'])
        self.fixture.commands.clear(); self.client.recover()
        self.wait(lambda: self.client.state.get('command_state') == 'not_received')
        self.client.acknowledge()
        self.wait(lambda: self.client.state['status'] == 'ready')
        self.assertFalse(self.client._journal.exists())
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), 1)

    def test_same_endpoint_server_restart_recovers_original_interrupted_record(self):
        self.fixture.command_state = 'started'
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('command_state') == 'started')
        self.client.poll.stop(); self.fixture.sid = 'restarted_fixture'; self.fixture.command_state = 'interrupted'
        self.load(); self.client.recover()
        self.wait(lambda: self.client.state.get('command_state') == 'interrupted')
        self.assertFalse(json.loads(self.client.getState())['command']['same_server'])
        self.client.acknowledge()
        self.wait(lambda: self.client.state['status'] == 'ready')
        self.assertFalse(self.client._journal.exists())
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), 1)

    def test_progress_from_server_and_explicit_cancel(self):
        self.fixture.command_state = 'progress'
        self.load(); self.client.prepare('open_detector', True)
        self.wait(lambda: (self.client.state.get('progress') or {}).get('percent') == 40.0)
        state = json.loads(self.client.getState())
        self.assertTrue(state['can_cancel']); self.assertIn('40.0%', state['message'])
        install = next(r[2]['command_id'] for r in self.fixture.requests if r[0] == 'POST')
        self.client.cancel()
        self.wait(lambda: self.client.state.get('last_result', {}).get('state') == 'cancelled')
        cancels = [r for r in self.fixture.requests if r[0] == 'POST' and r[1].endswith('/cancel')]
        self.assertEqual([r[1] for r in cancels], ['/api/v1/commands/' + install + '/cancel'])
        self.assertEqual(cancels[0][2], {'expected_server_instance_id': self.fixture.sid})
        self.assertFalse(self.client._journal.exists()); self.assertIsNone(self.client.state.get('progress'))
        self.wait(lambda: self.client.state['status'] == 'ready')            # Refresh readiness after completion; the result remains in last_result.
        self.assertEqual(self.client.state['last_result']['state'], 'cancelled')
        self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST' and r[1] == '/api/v1/setup/prepare']), 1)   # The request is not sent again.
        self.client.cancel(); self.app.processEvents()                     # No cancellation request is sent after completion.
        self.assertEqual(len([r for r in self.fixture.requests if r[1].endswith('/cancel')]), 1)

    def test_no_progress_means_no_cancel(self):
        self.fixture.command_state = 'started'
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('command_state') == 'started')
        self.assertFalse(json.loads(self.client.getState())['can_cancel'])   # No cancel button is shown when the server provides no progress.
        self.client.cancel(); self.app.processEvents()
        self.assertFalse(any(r[1].endswith('/cancel') for r in self.fixture.requests))

    def test_undeclared_download_support_ignores_server_progress(self):
        self.fixture.download_flags = {}
        self.fixture.command_state = 'progress'
        self.load(); self.client.prepare('plate_detector', True)
        self.wait(lambda: self.client.state.get('command_state') == 'started')
        self.assertIsNone(self.client.state.get('progress'))
        self.assertFalse(json.loads(self.client.getState())['can_cancel'])
        self.client.cancel(); self.app.processEvents()
        self.assertFalse(any(r[1].endswith('/cancel') for r in self.fixture.requests))

    def test_deployment_disabled_until_environment_checked_without_queuing(self):
        self.load()
        self.client.deploy_guard = lambda: _KO["text_469ad865696e"]
        self.assertFalse(json.loads(self.client.getState())['can_deploy'])
        self.client.deploy_guard = lambda: ''
        self.assertTrue(json.loads(self.client.getState())['can_deploy'])
        self.assertFalse(any(r[0] == 'POST' for r in self.fixture.requests))

    def test_read_only_mode_and_blocker_do_not_send(self):
        self.load(); self.client.allow_prepare = False; self.client.prepare('plate_detector', True)
        self.client.allow_prepare = True; self.client.blocker = lambda: _KO["text_339f0f366ce0"]
        self.client.prepare('plate_detector', True)
        self.assertFalse(any(method == 'POST' for method, *_ in self.fixture.requests))


if __name__ == '__main__': unittest.main()
