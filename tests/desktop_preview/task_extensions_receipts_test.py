"""Command recovery over synthetic loopback HTTP; no models or user data used."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_extensions_receipts_test.json").read_text(encoding="utf-8")
)

from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import stat
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qt_test_isolation import isolate_qt_paths
_storage = tempfile.TemporaryDirectory(prefix='efantas-receipts-qt-')
isolate_qt_paths(_storage.name)
from PySide6.QtCore import QObject, Signal, QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
import task_extensions as ext

APP = QApplication.instance() or QApplication([])
PATHS = ('/api/v1/models/extra', '/api/v1/models/extra/remove', '/api/v1/identity/settings',
         '/api/v1/identity/models', '/api/v1/identity/persons', '/api/v1/identity/persons/person_fixture/remove',
         '/api/v1/identity/collections', '/api/v1/identity/collections/collection_fixture/confirm',
         '/api/v1/identity/collections/collection_fixture/discard')


class Photos(QObject):
    stateChanged = Signal(str)
    def __init__(self):
        super().__init__()
        self.state = {'server_instance_id': 'fixture_server', 'connection': 'ready', 'run': None,
                      'capabilities': {'commands': {'async': {'kinds': ['model.install', 'identity.models'], 'progress': True, 'cancel': True}}}}
        self.busy = self.unresolved = False
    def refresh(self): pass


class CommandHTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.photos = Photos(); self.records = {}; self.requests = []; self.journals = []
        self.mode = 'normal'; self.lookups = 0; self.cancelled_at_lookup = 0
        outer = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                outer.requests.append(('POST', self.path, body))
                if self.path.endswith('/cancel'):                       # Download cancellation (2026-10-11): the command receipt ends as cancelled.
                    command = outer.records.get(self.path.split('/')[-2])
                    if not command or command['state'] != 'started':
                        self.reply(409, None, {'code': 'command_not_running', 'message': 'synthetic'}); return
                    if body.get('expected_server_instance_id') != command['server_instance_id']:
                        self.reply(409, None, {'code': 'server_instance_mismatch', 'message': 'synthetic'}); return
                    command['progress']['cancel_requested'] = True
                    outer.cancelled_at_lookup = outer.lookups + 1
                    self.reply(202, {'command': deepcopy(command), 'cancel_requested': True}); return
                outer.journals.append(json.loads(outer.bridge._journal.read_text()))
                kind = ext.mutation_kind(self.path)
                receipt = {'detector': {'card_id': 'hf:fixture/pothole', 'classes': ['pothole']}} if kind == 'model.install' else {'ready': True} if kind == 'identity.models' else {'person_id': 'person_fixture'}
                command = {'command_id': body['command_id'], 'kind': kind,
                           'server_instance_id': body['expected_server_instance_id'],
                           'state': 'started' if body.get('async') else 'succeeded', 'receipt': receipt}
                outer.records[body['command_id']] = command
                if outer.mode in ('lost', 'not_received', 'interrupted', 'foreign', 'failed'):
                    if outer.mode == 'not_received': outer.records.clear()
                    if outer.mode == 'interrupted': command['state'] = 'interrupted'
                    if outer.mode == 'foreign': command['server_instance_id'] = 'foreign_server'
                    if outer.mode == 'failed': command.update(state='failed', error={'code': 'synthetic_failure', 'message': 'PRIVATE FIXTURE NAME'})
                    self.send_response(200); self.end_headers(); self.wfile.write(b'{unconfirmed')
                    return
                data = {'command': deepcopy(command)}
                if command['state'] == 'succeeded': data.update(receipt)
                self.reply(202 if body.get('async') else 200, data)
            def do_GET(self):
                outer.requests.append(('GET', self.path, None))
                if not self.path.startswith('/api/v1/commands/'):
                    self.reply(200, {'sources': [], 'detectors': [], 'identity': {'models': {}, 'persons': []}})
                    return
                outer.lookups += 1
                command = outer.records.get(self.path.rsplit('/', 1)[1])
                if not command:
                    self.reply(404, None, {'code': 'command_not_found', 'message': 'synthetic missing command'})
                    return
                if outer.mode == 'progress' and command['state'] == 'started':
                    if command.get('progress', {}).get('cancel_requested') and outer.lookups >= outer.cancelled_at_lookup:
                        command.update(state='cancelled', cancel={'bytes_done': 4, 'partial': 'partial_removed'}); command.pop('progress')
                    else:
                        command['progress'] = {'phase': 'downloading', 'bytes_done': 4, 'bytes_total': 10, 'percent': 40.0, 'files_done': 1,
                                               'files_total': 3, 'rate_bytes_per_s': 2, 'eta_s': 3, 'cancellable': True,
                                               'cancel_requested': command.get('progress', {}).get('cancel_requested', False), 'elapsed_s': 1.0}
                elif command['state'] == 'started': command['state'] = 'succeeded'
                self.reply(200, {'command': deepcopy(command)})
            def reply(self, status, data, error=None):
                envelope = {'api_version': 'efantas.api/v0', 'server_instance_id': outer.photos.state['server_instance_id']}
                envelope['error' if error else 'data'] = error if error else data
                raw = json.dumps(envelope).encode()
                self.send_response(status); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.api = SimpleNamespace(origin='http://127.0.0.1:' + str(self.server.server_port), identity='fixture_only', transport_available=True)
        self.bridge = ext.TaskExtensions(self.api, self.photos, self.temp.name, allow_write=True)
        self.bridges = [self.bridge]
        self.addCleanup(self.cleanup_bridges)

    def cleanup_bridges(self):
        for bridge in self.bridges:
            bridge.close()
        # QNetworkReply.deleteLater must settle before its manager is destroyed.
        APP.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for bridge in self.bridges:
            bridge.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def wait(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            APP.processEvents(); time.sleep(.005)
        self.assertTrue(predicate(), self.bridge.state)

    def post(self, path, callback=None, body=None, failed=None):
        self.bridge._request('POST', path, callback or (lambda _: None), body or {}, failed=failed)

    def test_every_mutation_has_unique_id_sid_and_private_free_journal(self):
        self.photos.state['capabilities'] = {}  # Legacy server: synchronous writes only.
        for path in PATHS:
            self.post(path, body={'query': 'PRIVATE FIXTURE NAME', 'source_note': 'PRIVATE SOURCE', 'label': 'PRIVATE LABEL'})
            self.wait(lambda: not self.bridge._pending and self.bridge._command is None)
            self.assertFalse(self.bridge._journal.exists())
        posts = [r for r in self.requests if r[0] == 'POST']
        self.assertEqual(len(posts), len(PATHS)); self.assertEqual(len({r[2]['command_id'] for r in posts}), len(PATHS))
        for (_, path, body), journal in zip(posts, self.journals):
            self.assertEqual(body['expected_server_instance_id'], 'fixture_server')
            self.assertEqual(journal['kind'], ext.mutation_kind(path))
            self.assertEqual(set(journal), {'command_id', 'kind', 'server_instance_id', 'origin_hash'})
            for private in ('PRIVATE', 'source_note', 'query', 'label', 'http://'):
                self.assertNotIn(private, json.dumps(journal))

    def test_async_receipts_poll_without_reposting_or_progress(self):
        for path in ('/api/v1/models/extra', '/api/v1/identity/models'):
            completed = []
            self.post(path, completed.append)
            self.wait(lambda: self.bridge._command_timer.isActive())
            self.assertFalse(self.bridge._writable()); self.assertIn(_KO["text_137472e2a771"], self.bridge.state['message'])
            self.assertFalse(self.bridge.state.get('can_cancel'))          # No cancel button is shown when the server provides no progress.
            self.assertEqual(stat.S_IMODE(self.bridge._journal.stat().st_mode), 0o600)
            self.bridge.checkCommand()
            self.wait(lambda: self.bridge._command is None)
            self.assertEqual(len(completed), 1)
            if path.endswith('/models'): self.assertEqual(completed[0], {'models': {'ready': True}})
        self.assertEqual(sum(r[0] == 'POST' for r in self.requests), 2)
        self.assertTrue(all(r[2]['async'] is True for r in self.requests if r[0] == 'POST'))

    def test_server_progress_is_shown_and_cancel_is_explicit(self):
        self.mode = 'progress'; completed, failures = [], []
        self.post('/api/v1/models/extra', completed.append, failed=failures.append)
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.bridge.checkCommand()
        self.wait(lambda: (self.bridge.state.get('command_progress') or {}).get('percent') == 40.0)
        self.assertTrue(self.bridge.state['can_cancel']); self.assertIn('40.0%', self.bridge.state['message'])
        install = self.requests[0][2]['command_id']
        self.bridge.cancelCommand()
        self.wait(lambda: self.bridge._command is None)
        cancels = [r for r in self.requests if r[0] == 'POST' and r[1].endswith('/cancel')]
        self.assertEqual(len(cancels), 1)
        self.assertEqual(cancels[0][1], '/api/v1/commands/' + install + '/cancel')
        self.assertEqual(cancels[0][2], {'expected_server_instance_id': 'fixture_server'})
        self.assertEqual((completed, failures), ([], [{'code': 'command_cancelled'}]))
        self.assertEqual(self.bridge.state['command']['state'], 'cancelled'); self.assertIn(_KO["text_be876433993a"], self.bridge.state['message'])
        self.assertFalse(self.bridge._journal.exists())
        self.assertEqual(sum(r[0] == 'POST' and not r[1].endswith('/cancel') for r in self.requests), 1)   # The installation request is not sent again.

    def test_progress_without_capability_is_ignored_and_cannot_cancel(self):
        declared = self.photos.state['capabilities']['commands']['async']
        declared.pop('progress'); declared.pop('cancel')
        self.mode = 'progress'
        self.post('/api/v1/models/extra', lambda _: None)
        self.wait(lambda: self.bridge._command_timer.isActive())
        self.assertIsNone(self.bridge.state.get('command_progress'))
        self.assertFalse(self.bridge.state.get('can_cancel'))
        self.bridge.cancelCommand(); APP.processEvents()
        self.assertFalse(any(r[1].endswith('/cancel') for r in self.requests))

    def test_lost_identity_response_recovers_receipt_without_private_callback_or_repost(self):
        self.mode = 'lost'; completed = []
        self.post('/api/v1/identity/settings', completed.append, {'enabled': False})
        self.wait(lambda: self.lookups > 0 and self.bridge._command is None)
        self.assertEqual(completed, [])  # Anonymous receipt is not a private identity response.
        self.assertEqual(sum(r[0] == 'POST' for r in self.requests), 1)
        self.assertEqual(self.bridge.state['command']['state'], 'succeeded')

    def test_missing_command_is_distinct_from_unknown_and_never_reposts(self):
        self.mode = 'not_received'; self.post('/api/v1/identity/settings')
        self.wait(lambda: self.bridge.state.get('command_state') == 'not_received')
        self.assertFalse(self.bridge._uncertain); self.assertFalse(self.bridge._journal.exists())
        self.assertIn(_KO["text_a6dbe5723b07"], self.bridge.state['message'])
        self.assertEqual(sum(r[0] == 'POST' for r in self.requests), 1)

    def test_interrupted_requires_explicit_resource_inspection(self):
        self.mode = 'interrupted'; self.post('/api/v1/identity/settings')
        self.wait(lambda: self.bridge.state.get('command_state') == 'interrupted')
        self.assertTrue(self.bridge._uncertain); self.assertTrue(self.bridge._journal.exists())
        self.assertIn(_KO["text_2b46828d7a03"], self.bridge.state['message'])
        self.bridge.acknowledgeUncertain(); self.assertFalse(self.bridge._journal.exists())
        self.assertEqual(sum(r[0] == 'POST' for r in self.requests), 1)

    def test_wrong_receipt_binding_cannot_clear_journal(self):
        self.mode = 'foreign'; self.post('/api/v1/identity/settings')
        self.wait(lambda: self.lookups > 0 and not self.bridge._pending)
        self.assertTrue(self.bridge._uncertain); self.assertTrue(self.bridge._journal.exists())
        self.assertEqual(self.bridge.state['error']['code'], 'response_unconfirmed')

    def test_failed_receipt_does_not_expose_backend_message(self):
        self.mode = 'failed'; failures = []; self.post('/api/v1/identity/settings', failed=failures.append)
        self.wait(lambda: self.lookups > 0 and self.bridge._command is None)
        self.assertEqual(self.bridge.state['command']['state'], 'failed')
        self.assertNotIn('PRIVATE FIXTURE NAME', self.bridge.getState())
        self.assertIn({'code': 'synthetic_failure'}, failures)

    def test_restart_recovers_original_server_receipt_and_detects_interruption(self):
        command = {'command_id': 'fixture_restart_command', 'kind': 'identity.person_add',
                   'server_instance_id': 'fixture_server', 'origin_hash': self.bridge._identity_hash}
        self.bridge._journal.write_text(json.dumps(command))
        self.records[command['command_id']] = {**command, 'state': 'interrupted'}
        self.photos.state['server_instance_id'] = 'fixture_server_restarted'
        restored = ext.TaskExtensions(self.api, self.photos, self.temp.name, allow_write=True)
        self.bridges.append(restored); restored.checkCommand()
        deadline = time.monotonic() + 4
        while restored.state.get('command_state') != 'interrupted' and time.monotonic() < deadline:
            APP.processEvents(); time.sleep(.005)
        self.assertEqual(restored.state['command_state'], 'interrupted')
        self.assertTrue(restored._uncertain); self.assertFalse(any(r[0] == 'POST' for r in self.requests))


class ReceiptBoundaryTest(unittest.TestCase):
    def test_private_failure_copy_preserves_only_code_retryable_and_structured_details(self):
        original = {'code': 'cleanup_incomplete', 'message': 'PRIVATE PERSON', 'status': 500,
                    'retryable': False, 'details': {'runs_stopping': ['synthetic-run'],
                                                  'native_only': {'label': 'PRIVATE PERSON'}},
                    'future': 'PRIVATE URL'}
        result = ext.private_command_error(original)
        self.assertEqual(result, {key: original[key] for key in ('code', 'retryable', 'details')})
        result['details']['native_only']['label'] = 'CHANGED IN CALLBACK'
        self.assertEqual(original['details']['native_only']['label'], 'PRIVATE PERSON')
        self.assertEqual(ext.private_command_error({'code': 'PRIVATE PERSON', 'retryable': 1,
                                                    'details': 'PRIVATE TEXT'}), {'code': 'command_failed'})

    def test_malformed_receipt_cannot_reach_a_native_callback(self):
        command = {'command_id': 'fixture_command', 'kind': 'identity.models', 'server_instance_id': 'fixture_server'}
        for patch in ({'receipt': ['private']}, {'error': 'private'}, {'command_id': 'foreign'}, {'state': 'unexpected'}):
            with self.assertRaises(ValueError):
                ext.checked_command({**command, 'state': 'succeeded', **patch}, command)

    def test_public_audit_redacts_even_unexpected_query_and_sources(self):
        private, rows = ext.audit_copy({'view': 'public', 'audit': [{'query': 'PRIVATE NAME', 'sources': ['PRIVATE URL'], 'event': 'collected'}]})
        self.assertFalse(private); self.assertNotIn('PRIVATE', json.dumps(rows))
        self.assertEqual(rows[0]['query'], _KO["text_cbf1576ece8f"])
        private, rows = ext.audit_copy({'view': 'private', 'audit': [{'query': 'NATIVE ONLY'}]}, allow_private=True)
        self.assertTrue(private); self.assertEqual(rows[0]['query'], 'NATIVE ONLY')
        private, rows = ext.audit_copy({'view': 'private', 'audit': [{'query': 'PRIVATE NAME'}]})
        self.assertFalse(private); self.assertNotIn('PRIVATE NAME', json.dumps(rows))


if __name__ == '__main__': unittest.main()
