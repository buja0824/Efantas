"""Local-LLM native tests: fake loopback HTTP only; no model or runtime work."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "local_llm_client_test.json").read_text(encoding="utf-8")
)

import copy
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
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.local_llm_client import LocalLLMClient, fingerprint


def receipt_identity(body, kind, server='fixture_server'):
    request = {k: v for k, v in body.items() if k != 'command_id'}
    return {'server_instance_id': server, 'request': request,
            'fingerprint': fingerprint({'kind': kind, 'device': 'fixture-device', **request})[:12]}


def catalog():
    return {'server': {'instance_id': 'fixture_server', 'started_at': '2026-10-09 00:00:00'},
            'mode': 'pc_local', 'install_supported': True, 'external_llm_configured': False,
            'hardware': {'ram_mb': 32000}, 'runtime': {'installed': None, 'variant': 'cpu', 'tag': 'fixture',
                'download_mb': 100, 'license': 'MIT'}, 'recommended': {'id': 'model-one', 'why': 'fixture'},
            'models': [{'id': 'model-one', 'title': 'Fixture model', 'size_mb': 1024, 'license': 'Apache-2.0',
                        'hf_id': 'fixture/model', 'file': 'fixture.gguf', 'quant': 'q4', 'installed': False, 'active': False,
                        'fit': {'verdict': 'cpu', 'label': _KO["text_3d76a580a80b"], 'disk_ok': True, 'disk_need_mb': 4096}}]}


class Server:
    def __init__(self):
        self.overview = catalog()
        self.job = {'running': False, 'kind': None, 'command_id': None, 'stage': None}
        self.commands = {}
        self.requests = []
        self.request_languages = []
        self.drop_install = self.drop_remove = False
        self.reject_install = self.reject_remove = None
        self.before_install = lambda body: None
        self.removal = {'ok': True, 'id': 'model-one', 'freed_mb': 0, 'links_removed': ['fixture.gguf']}
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self): self.serve('GET')
            def do_POST(self): self.serve('POST')
            def serve(self, method):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))) or b'{}')
                fixture.requests.append((method, self.path, body))
                fixture.request_languages.append(self.headers.get('Accept-Language'))
                status, value = fixture.route(method, self.path, body)
                if status is None:
                    self.close_connection = True; return
                raw = json.dumps(value).encode()
                self.send_response(status); self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw))); self.end_headers()
                try: self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError): pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f'http://127.0.0.1:{self.server.server_port}'

    def route(self, method, path, body):
        if path == '/api/llm/local' and method == 'GET':
            return 200, self.overview
        if path == '/api/device/job':
            return 200, {'job': self.job, 'lines': [{'t': '00:00', 'msg': 'fixture progress'}]}
        if path.startswith('/api/device/command/'):
            cid = path.rsplit('/', 1)[-1]
            return (200, self.commands[cid]) if cid in self.commands else (404, {'command_id': cid, 'state': 'unknown', 'known': False})
        if path == '/api/llm/local/install':
            self.before_install(body)
            cid = body['command_id']
            self.commands[cid] = {'known': True, 'command_id': cid, 'kind': 'local_llm_install', 'state': 'in_progress', 'saved': False,
                                  **receipt_identity(body, 'local_llm_install')}
            if self.reject_install:
                self.commands[cid].update(state='rejected', saved=False, error='fixture rejection', reason=self.reject_install)
                return 409, {'command_id': cid, 'state': 'rejected', 'saved': False, 'error': 'fixture rejection', 'reason': self.reject_install}
            self.job = {'running': True, 'kind': 'local_llm', 'command_id': cid, 'stage': 'download',
                        'progress': {'stage': 'download', 'done_mb': 50, 'total_mb': 100, 'pct': 50}}
            if self.drop_install:
                return None, None
            return 202, {'ok': True, 'state': 'in_progress', 'command_id': cid, 'kind': 'local_llm', 'command_tracked': True}
        if path == '/api/device/job/cancel':
            if self.job['stage'] == 'commit':
                return 409, {'error': 'commit started', 'cancellable': False}
            self.job['cancel_requested'] = True
            return 200, {'ok': True, 'state': 'cancel_requested', 'command_id': body['command_id']}
        if path == '/api/llm/local/remove':
            cid = body['command_id']
            self.commands[cid] = {'known': True, 'command_id': cid, 'kind': 'local_llm_remove', 'state': 'done', 'saved': True,
                                  'target': self.overview['mode'], **self.removal, **receipt_identity(body, 'local_llm_remove')}
            if self.reject_remove:
                self.commands[cid].update(state='rejected', saved=False, error='fixture rejection', reason=self.reject_remove)
                return 409, {'command_id': cid, 'state': 'rejected', 'saved': False, 'error': 'fixture rejection', 'reason': self.reject_remove}
            self.overview['models'][0]['installed'] = False
            if self.drop_remove:
                return None, None
            return 200, self.removal
        return 404, {'error': 'not found'}

    def finish(self, outcome='done', *, model='model-one'):
        cid = self.job['command_id']
        self.job.update(running=False, stage='commit')
        row = self.commands[cid]
        row.update(state=outcome, saved=True if outcome == 'done' else 'unknown' if outcome == 'failed' else False)
        if outcome == 'done':
            row.update(ok=True, result={'model': model, 'title': 'Fixture', 'license': 'Apache-2.0',
                       'installed': {'size_mb': 1024}, 'runtime': {'tag': 'fixture', 'build': 1},
                       'applied': {'target': 'pc_local' if self.overview['mode'] == 'pc_local' else 'request_server', 'verified': {'tokens_per_s': 14}},
                       'quick_check': {'passed': 2, 'total': 3, 'rows': []}})
        if outcome == 'failed': row['error'] = 'fixture failure without restoration proof'

    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()


class LocalLLMTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.server = Server()
        self.tmp = tempfile.TemporaryDirectory()
        self.clients = []
        self.confirmations = []
        self.client = self.new_client()
        self.client.refresh()
        self.wait(lambda: self.client.state['job'] is not None)

    def new_client(self, allow=True):
        api = SimpleNamespace(origin=self.server.origin, identity='stable-fixture', transport_available=True)
        client = LocalLLMClient(api, self.tmp.name, allow_deploy=allow)
        client._confirm = lambda title, message: (self.confirmations.append((title, message)) or True)
        self.clients.append(client)
        return client

    def tearDown(self):
        for client in self.clients: client.close()
        self.app.processEvents(); self.server.close(); self.tmp.cleanup()

    def wait(self, condition, seconds=5):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition(): return
            time.sleep(.005)
        self.fail('timeout: ' + self.client.getState())

    def install(self):
        self.client.install('auto')
        self.wait(lambda: bool(self.server.commands) and not self.client.busy)
        self.client.refresh()
        self.wait(lambda: self.client.state['job'] and self.client.state['job'].get('kind') == 'local_llm')

    def posts(self, path=None):
        return [r for r in self.server.requests if r[0] == 'POST' and (path is None or r[1] == path)]

    def test_requests_read_current_app_language_without_changing_models(self):
        try:
            self.app.setProperty('efantas_app_language', 'en')
            self.client.refresh()
            self.wait(lambda: self.server.request_languages[-1:] == ['en'] and not self.client.busy and not self.client._pending)
            self.assertEqual(self.posts(), [])
            self.app.setProperty('efantas_app_language', 'ko')
            self.client.refresh()
            self.wait(lambda: self.server.request_languages[-1:] == ['ko'] and not self.client.busy and not self.client._pending)
            self.assertEqual(self.posts(), [])
        finally:
            self.app.setProperty('efantas_app_language', 'ko')

    def prepare_vision(self):
        self.server.overview['models'][0]['vision'] = {
            'supported': True, 'installed': False, 'size_mb': 512, 'file': 'mmproj.gguf'}
        self.client.refresh()
        self.wait(lambda: bool(self.client.state.get('overview', {}).get('models', [{}])[0].get('vision')))

    def test_vision_install_prepares_files_without_applying_or_checking_interpreter(self):
        self.prepare_vision()
        self.client.installVision('model-one')
        self.wait(lambda: bool(self.posts('/api/llm/local/install')) and not self.client.busy)
        body = self.posts('/api/llm/local/install')[0][2]
        self.assertIs(body['vision'], True)
        self.assertIs(body['apply'], False)
        self.assertIs(body['check'], False)
        self.assertEqual(self.client.command['receipt_contract'], 104)
        self.assertIn(_KO["text_c143fe9e8e3a"], self.confirmations[-1][0])
        self.server.finish()
        receipt = self.server.commands[body['command_id']]
        receipt['result']['applied'] = None
        self.client.refresh()
        self.wait(lambda: not self.client.unresolved)
        self.assertIsNone(self.client.state['result']['applied'])
        self.assertIn(_KO["text_5366d97b1f3a"], self.client.message_text(self.client.state, 'ko'))
        self.assertEqual(self.client.state['message_presentation']['source_language'], 'en')

    def test_vision_receipt_rejects_an_unrequested_interpreter_change(self):
        self.prepare_vision()
        self.client.installVision('model-one')
        self.wait(lambda: bool(self.posts('/api/llm/local/install')) and not self.client.busy)
        self.server.finish()
        self.client.refresh()
        self.wait(lambda: bool(self.client.state['error']))
        self.assertEqual(self.client.state['error']['code'], 'receipt_mismatch')
        self.assertIsNone(self.client.state['result'])

    def test_projection_download_failure_is_not_displayed_as_ready(self):
        self.prepare_vision()
        self.client.installVision('model-one')
        self.wait(lambda: bool(self.posts('/api/llm/local/install')) and not self.client.busy)
        self.server.finish()
        row = self.server.commands[self.server.job['command_id']]
        row['result']['applied'] = None
        row['result']['installed']['mmproj_error'] = {'code': 'fixture_download_failed'}
        self.client.refresh()
        self.wait(lambda: not self.client.unresolved)
        self.assertIn(_KO["text_02b35ab200cf"], self.client.message_text(self.client.state, 'ko'))
        self.assertEqual(self.client.state['message_presentation']['source_language'], 'en')

    def test_vision_requires_declared_metadata_and_rechecks_it_after_confirmation(self):
        self.client.installVision('model-one')
        self.wait(lambda: not self.client.busy)
        self.assertEqual(self.posts(), [])
        self.prepare_vision()
        def changed(*_):
            self.server.overview['models'][0]['vision']['file'] = 'changed.gguf'
            return True
        self.client._confirm = changed
        self.client.installVision('model-one')
        self.wait(lambda: not self.client.busy)
        self.assertEqual(self.posts(), [])

    def test_vision_journal_restarts_with_get_only(self):
        self.prepare_vision()
        self.server.drop_install = True
        self.client.installVision('model-one')
        self.wait(lambda: bool(self.posts('/api/llm/local/install')) and not self.client.busy)
        old_id = self.client.command['command_id']
        self.client.close()
        resumed = self.new_client()
        resumed.refresh()
        self.wait(lambda: resumed.state['receipt'] is not None)
        self.assertEqual(resumed.command['command_id'], old_id)
        self.assertEqual(resumed.command['install_options'], {'vision': True, 'apply': False})
        self.assertEqual(len(self.posts('/api/llm/local/install')), 1)

    def test_catalog_and_recommendation_never_mutate(self):
        self.assertEqual(self.client.state['overview']['recommended']['id'], 'model-one')
        self.assertEqual(self.posts(), [])
        self.assertEqual(self.confirmations, [])
        readonly = self.new_client(False)
        readonly.refresh(); self.wait(lambda: readonly.state['overview'] is not None)
        readonly.install('auto'); readonly.remove('model-one'); readonly.cancelInstall()
        self.assertEqual(self.posts(), [])

    def test_install_is_confirmed_and_journalled_before_post(self):
        observed = []
        def inspect_journal(body):
            data = json.loads(next(Path(self.tmp.name).glob('local-llm-command-*.json')).read_text())
            sig = data.pop('fingerprint')
            observed.append((sig == fingerprint(data), data['body'] == body))
        self.server.before_install = inspect_journal
        self.install()
        self.assertEqual(observed, [(True, True)])
        message = self.confirmations[0][1]
        for expected in ('1024', '100', 'Apache-2.0', 'MIT', _KO["text_1da4133ff22c"], _KO["text_5ddbcd8b04a4"], 'fixture_server'):
            self.assertIn(expected, message)
        body = self.posts('/api/llm/local/install')[0][2]
        self.assertEqual(body['model'], 'model-one')
        self.assertEqual(body['expected_server_instance_id'], 'fixture_server')
        self.assertEqual(body['expected_target'], 'pc_local')
        self.assertIs(body['apply'], True); self.assertIs(body['check'], True); self.assertIs(body['force'], False)
        self.client.install('model-one')
        self.assertEqual(len(self.posts('/api/llm/local/install')), 1)
        self.server.finish()
        self.client.refresh(); self.wait(lambda: not self.client.unresolved)
        self.assertEqual(self.client.state['result']['quick_check']['passed'], 2)
        self.assertEqual(self.client.state['rollback'], 'unconfirmed')
        self.assertFalse(list(Path(self.tmp.name).glob('local-llm-command-*.json')))

    def test_cancel_confirmation_and_preflight_changes_never_post(self):
        self.client._confirm = lambda *_: False
        self.client.install('auto'); self.wait(lambda: not self.client.busy)
        self.assertEqual(self.posts(), [])
        def changed(*_):
            self.server.overview['models'][0]['license'] = 'different'; return True
        self.client._confirm = changed
        self.client.install('auto'); self.wait(lambda: not self.client.busy)
        self.assertEqual(self.client.state['error']['code'], 'selection_changed')
        self.assertEqual(self.posts(), [])

    def test_too_big_disk_sample_and_active_removal_are_blocked(self):
        for change in ({'fit': {'verdict': 'too_big', 'disk_ok': True}}, {'fit': {'verdict': 'cpu', 'disk_ok': False}}, {'active': True, 'installed': True}):
            self.server.overview = catalog(); self.server.overview['models'][0].update(change)
            self.client.refresh(); self.wait(lambda: not self.client._refreshing)
            self.client.remove('model-one') if 'active' in change else self.client.install('model-one')
            self.wait(lambda: not self.client.busy)
            self.assertEqual(self.posts(), [])
        self.server.overview.update(mode='sample', install_supported=False)
        self.client.refresh(); self.wait(lambda: not self.client._refreshing)
        self.client.install('auto')
        self.assertEqual(self.posts(), [])

    def test_other_operation_started_during_confirmation_blocks_submission(self):
        blocked = []
        self.client.guard = lambda: _KO["text_49afd1b58ccb"] if blocked else ''
        def confirmation(*_):
            blocked.append(True)
            return True
        self.client._confirm = confirmation
        self.client.install('auto')
        self.wait(lambda: not self.client.busy)
        self.assertEqual(self.client.state['error']['code'], 'other_operation')
        self.assertEqual(self.posts(), [])
        self.assertFalse(list(Path(self.tmp.name).glob('local-llm-command-*.json')))

    def test_lost_install_and_app_restart_only_resume_gets(self):
        self.server.drop_install = True
        self.install()
        self.assertTrue(self.client.unresolved)
        cid = self.client.command['command_id']
        self.client.close()
        restored = self.new_client()
        self.wait(lambda: restored.state['receipt'] is not None)
        self.assertEqual(restored.command['command_id'], cid)
        self.assertEqual(len(self.posts('/api/llm/local/install')), 1)
        self.server.finish(); restored.refresh()
        self.wait(lambda: not restored.unresolved)
        self.assertEqual(len(self.posts('/api/llm/local/install')), 1)

    def test_unknown_receipt_never_resends_or_claims_nonexecution(self):
        self.install()
        self.server.commands.clear(); self.server.job['running'] = False
        self.client.refresh()
        self.wait(lambda: self.client.state['error'] and self.client.state['error']['code'] == 'command_unknown'
                  and self.client.state['job'].get('running') is False)
        self.assertTrue(self.client.unresolved)
        self.assertIsNone(self.client.state['result'])
        self.client.acknowledgeUnknown()
        self.assertFalse(self.client.unresolved)
        self.assertEqual(self.client.command['outcome'], 'unknown_acknowledged')
        self.assertEqual(len(self.posts()), 1)

    def test_cancel_targets_only_original_job_and_waits_for_receipt(self):
        self.install()
        self.client.cancelInstall()
        self.wait(lambda: self.client.state['cancel_requested'])
        self.assertTrue(self.client.unresolved)
        self.assertNotEqual(self.client.command['outcome'], 'cancelled')
        self.assertEqual(self.posts('/api/device/job/cancel')[0][2]['command_id'], self.client.command['command_id'])
        self.server.finish('cancelled'); self.client.refresh()
        self.wait(lambda: not self.client.unresolved)
        self.assertEqual(self.client.command['outcome'], 'cancelled')

    def test_commit_or_other_job_is_not_cancelled(self):
        self.install()
        self.server.job['stage'] = 'commit'
        self.client.cancelInstall(); self.wait(lambda: not self.client.busy)
        self.assertEqual(self.posts('/api/device/job/cancel'), [])
        self.server.job.update(stage='download', command_id='other-command')
        self.client.state['job']['stage'] = 'download'
        self.client.cancelInstall(); self.wait(lambda: not self.client.busy)
        self.assertEqual(self.posts('/api/device/job/cancel'), [])

    def test_failed_receipt_does_not_invent_rollback(self):
        self.install(); self.server.finish('failed'); self.client.refresh()
        self.wait(lambda: self.client.state['error'] and self.client.state['error']['code'] == 'install_failed')
        self.assertTrue(self.client.unresolved)
        self.assertEqual(self.client.state['rollback'], 'unconfirmed')
        self.assertIsNone(self.client.state['result'])
        self.assertIn(_KO["text_145cf6165363"], self.client.state['message'])

    def test_mismatched_model_receipt_remains_unresolved(self):
        self.install(); self.server.finish(model='different-model'); self.client.refresh()
        self.wait(lambda: self.client.state['error'] and self.client.state['error']['code'] == 'receipt_mismatch')
        self.assertTrue(self.client.unresolved)
        self.assertIsNone(self.client.state['result'])

    def test_removal_shows_actual_zero_freed_with_unlinked_files(self):
        self.server.overview['models'][0]['installed'] = True
        self.client.remove('model-one'); self.wait(lambda: self.client.state['removal'] is not None)
        self.assertEqual(self.client.state['removal']['freed_mb'], 0)
        self.assertEqual(self.client.state['removal']['links_removed'], ['fixture.gguf'])
        self.assertFalse(self.client.unresolved)
        self.assertEqual(len(self.confirmations), 1)
        body = self.posts('/api/llm/local/remove')[0][2]
        self.assertEqual(body['expected_server_instance_id'], 'fixture_server')
        self.assertEqual(body['expected_target'], 'pc_local')
        self.assertEqual(body['command_id'], self.client.state['receipt']['command_id'])

    def test_removal_response_loss_resolves_from_receipt_without_repeat(self):
        self.server.overview['models'][0]['installed'] = True
        self.server.drop_remove = True
        self.client.remove('model-one')
        self.wait(lambda: self.client.state['removal'] is not None)
        self.assertFalse(self.client.unresolved)
        self.assertEqual(len(self.posts('/api/llm/local/remove')), 1)

    def test_removal_missing_receipt_after_response_loss_remains_unknown_on_restart(self):
        self.server.overview['models'][0]['installed'] = True
        self.server.drop_remove = True
        original = self.server.route
        def route(method, path, body):
            result = original(method, path, body)
            if path == '/api/llm/local/remove': self.server.commands.clear()
            return result
        self.server.route = route
        self.client.remove('model-one')
        self.wait(lambda: self.client.state['error'] and self.client.state['error']['code'] == 'command_unknown')
        self.client.close()
        restored = self.new_client()
        self.wait(lambda: restored.state['error'] and restored.state['error']['code'] == 'command_unknown')
        self.assertTrue(restored.unresolved)
        self.assertIsNone(restored.state['removal'])
        self.assertEqual(len(self.posts('/api/llm/local/remove')), 1)

    def test_server_request_and_fingerprint_mismatch_cannot_confirm_success(self):
        self.install()
        self.wait(lambda: self.client.state['receipt'] is not None)
        self.server.finish()
        cid = self.client.command['command_id']
        original = copy.deepcopy(self.server.commands[cid])
        for field, value in [('server_instance_id', 'different'), ('request', {'model': 'different'}), ('fingerprint', '0' * 12)]:
            with self.subTest(field=field):
                self.server.commands[cid] = {**copy.deepcopy(original), field: value}
                self.client.refresh()
                self.wait(lambda: not self.client._refreshing and not self.client._pending)
                self.assertEqual(self.client.state['error']['code'], 'receipt_mismatch')
                self.assertTrue(self.client.unresolved)
                self.assertIsNone(self.client.state['result'])
        self.assertEqual(len(self.posts('/api/llm/local/install')), 1)

    def test_structured_failed_result_distinguishes_all_restore_states(self):
        for restored, expected, saved in [(True, 'confirmed', False), (False, 'failed', 'unknown'),
                ('not_needed', 'not_needed', False), ('no_previous', 'no_previous', False), ('unknown', 'unconfirmed', 'unknown')]:
            with self.subTest(restored=restored):
                self.install(); self.server.finish('failed')
                self.server.commands[self.client.command['command_id']].update(
                    saved=saved, failed_stage='apply:restart', restored_previous=restored, error_code='fixture_error',
                    active_model={'configured': 'configured.gguf', 'running': 'running.gguf', 'runtime_state': 'ready'})
                self.client.refresh()
                self.wait(lambda: self.client.command['outcome'] == 'failed' and not self.client._pending)
                self.assertEqual(self.client.state['rollback'], expected)
                self.assertEqual(self.client.unresolved, saved == 'unknown')
                self.assertNotIn(_KO["text_8f90f72db43a"], self.client.state['message'])
                self.assertEqual(self.client.state['receipt']['active_model']['running'], 'running.gguf')
                if self.client.unresolved:
                    self.client.acknowledgeUnknown()
                self.assertFalse(self.client.unresolved)

    def test_terminal_receipt_overrides_stale_running_and_cancel_banner(self):
        self.install(); self.client.cancelInstall(); self.wait(lambda: self.client.state['cancel_requested'])
        self.server.finish('cancelled')
        self.server.commands[self.client.command['command_id']]['partial'] = {'restored_previous': True, 'failed_stage': 'apply:restart'}
        self.server.job.update(running=True, cancel_requested=True)
        self.client.refresh(); self.wait(lambda: not self.client.unresolved)
        self.assertFalse(self.client.state['job']['running'])
        self.assertFalse(self.client.state['cancel_requested'])
        self.assertEqual(self.client.state['rollback'], 'confirmed')
        self.assertIn(_KO["text_c8e7d3c0a76b"], self.client.message_text(self.client.state, 'ko'))
        self.assertEqual(self.client.state['message_presentation']['source_language'], 'en')

    def test_tracked_install_and_remove_rejections_surface_reason_and_resolve(self):
        for remove in (False, True):
            if remove:
                self.server.overview['models'][0]['installed'] = True
                self.server.reject_remove = 'target_mismatch'
                self.client.remove('model-one')
            else:
                self.server.reject_install = 'server_instance_mismatch'
                self.client.install('model-one')
            self.wait(lambda: not self.client.busy and not self.client._pending)
            self.assertFalse(self.client.unresolved)
            expected = 'target_mismatch' if remove else 'server_instance_mismatch'
            self.assertEqual(self.client.state['receipt']['reason'], expected)
            self.assertEqual(self.client.state['error']['details']['reason'], expected)
        self.assertEqual(len(self.posts()), 2)

    def test_409_reason_survives_server_switch_during_submission(self):
        self.server.reject_install = 'server_instance_mismatch'
        def switch(_):
            self.server.overview['server']['instance_id'] = 'replacement_server'
        self.server.before_install = switch
        self.client.install('model-one')
        self.wait(lambda: self.client.state['error'] and self.client.state['error']['code'] == 'server_mismatch')
        self.assertEqual(self.client.state['error']['details']['reason'], 'server_instance_mismatch')
        self.assertTrue(self.client.unresolved)
        self.assertEqual(len(self.posts()), 1)

    def test_legacy_journal_is_get_only_and_untracked_removal_needs_review(self):
        self.client.close()
        for kind in ('install', 'remove'):
            cid = ('a' if kind == 'install' else 'b') * 32
            body = {'model': 'model-one'}
            if kind == 'install': body.update(command_id=cid, apply=True, check=True, force=False)
            record = {'kind': kind, 'command_id': cid, 'model': 'model-one', 'server_instance_id': 'fixture_server',
                      'mode': 'pc_local', 'identity': 'stable-fixture', 'body': body, 'outcome': 'unknown'}
            self.client._journal.write_text(json.dumps({**record, 'fingerprint': fingerprint(record)}))
            restored = self.new_client()
            self.wait(lambda: restored.state['error'] is not None)
            self.assertTrue(restored.unresolved)
            self.assertFalse(restored.journal_error)
            self.assertEqual(restored.state['error']['code'], 'command_unknown' if kind == 'install' else 'legacy_remove_unknown')
            restored.close()
        self.assertEqual(self.posts(), [])

    def test_server_change_after_confirmation_refuses_mutation(self):
        def changed(*_):
            self.server.overview['server']['instance_id'] = 'different_server'; return True
        self.client._confirm = changed
        self.client.install('auto'); self.wait(lambda: not self.client.busy)
        self.assertEqual(self.client.state['connection'], 'error')
        self.assertEqual(self.posts(), [])

    def test_remote_device_confirmation_targets_request_server_only(self):
        self.server.overview['mode'] = 'remote_device'
        self.install()
        self.assertIn(_KO["text_9358a42391db"], self.confirmations[0][1])
        self.assertIn(_KO["text_e683a23d4d76"], self.confirmations[0][1])
        self.server.finish(); self.client.refresh(); self.wait(lambda: not self.client.unresolved)
        self.assertEqual(self.client.state['result']['applied']['target'], 'request_server')


if __name__ == '__main__': unittest.main()
