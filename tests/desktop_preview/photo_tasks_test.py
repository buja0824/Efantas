"""Native photo client tests against a local deterministic HTTP fixture.

No operational server, LLM, model, GPU, or user photo is involved.
"""
from __future__ import annotations
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "photo_tasks_test.json").read_text(encoding="utf-8")
)

import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from urllib.parse import urlsplit

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from deploy.desktop_preview.photo_tasks import PhotoTasks, make_task, interpretation_profiles, _id, run_labels

ROOT = Path(__file__).resolve().parents[2]
ATTRIBUTE_CAPABILITY = {
    'targets': {'person': {'headwear.type': ['hat', 'helmet', 'none'], 'top.color': ['black', 'red'],
                           'gender': ['man', 'woman']},
                'vehicle': {'color': ['white', 'red'], 'body_type': ['suv', 'sedan']}},
    'operators': ['equals', 'not_equals'],
}

def example(name):
    return json.loads((ROOT / 'contracts/v0/examples' / name).read_text('utf-8'))


def response(name):
    return json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text('utf-8'))['responses'][name]['body']


class Fixture:
    def __init__(self):
        self.requests = []
        self.tasks = {}
        self.plans = {}
        self.runs = {}
        self.server_id = 'fixture_server'
        self.legacy = False
        self.quota = False
        self.clarify = False
        self.drop_start = False
        self.hide_runs = False
        self.bad_evidence = False
        self.cancel_state = 'cancelled'
        self.drop_cancel = False
        self.swap_server_on_cancel = False
        self.attribute_capability = copy.deepcopy(ATTRIBUTE_CAPABILITY)
        self.interpretation_capability = response('capabilities.interpretation')['data']['interpretation']
        self.interpretation_extra = {}
        self.local_unavailable = False
        self.profile_rejected = False
        self.edit_unsupported = False
        self.input = {'input_id': 'input_photo', 'kind': 'image', 'name': 'photo.jpg', 'origin': 'upload',
                      'sha256': 'a' * 64, 'size_bytes': 10, 'created_at': '2026-10-08T00:00:00Z',
                      'probe': {'decodable': True, 'width': 640, 'height': 480}}
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_GET(self):
                self.serve('GET')
            def do_POST(self):
                self.serve('POST')
            def serve(self, method):
                payload = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                body = json.loads(payload) if self.headers.get('Content-Type') == 'application/json' else payload
                fixture.requests.append((method, self.path, body))
                status, data = fixture.route(method, self.path, body)
                if status is None:
                    self.close_connection = True
                    return
                envelope = {'api_version': 'efantas.api/v0', 'server_instance_id': fixture.server_id,
                            'error' if status >= 400 else 'data': data}
                raw = data if isinstance(data, bytes) else json.dumps(envelope).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'image/jpeg' if isinstance(data, bytes) else 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                for key, value in getattr(fixture, 'response_headers', lambda *_: {})(self.path, status, data).items():
                    self.send_header(key, value)
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = 'http://127.0.0.1:' + str(self.server.server_port)

    def route(self, method, path, body):
        path = urlsplit(path).path
        if path == '/api/v1/capabilities':
            if self.legacy:
                return 404, {'code': 'not_found', 'message': 'old server'}
            return 200, {'contracts': {kind: f'efantas.{kind}/v0' for kind in ('task', 'plan', 'run', 'data', 'evidence')},
                         'inputs': {'kinds': ['image'], 'max_bytes': 1024 * 1024},
                         'plan_edits': {'allowed': {'detector': {'values': ['coco', 'open']},
                            'score_min': {'min': .1, 'max': .9, 'defaults': {'coco': .5, 'open': .3}}, 'verifier': {'values': [True, False]}}},
                         **({'attributes': self.attribute_capability} if self.attribute_capability is not None else {}),
                         **({'interpretation': self.interpretation_capability} if self.interpretation_capability is not None else {})}
        if path == '/api/v1/inputs':
            return 201, {'input': self.input}
        if path.startswith('/api/v1/inputs/'):
            return 200, {'input': self.input}
        if path == '/api/v1/tasks':
            if self.profile_rejected:
                return 400, response('error.llm_profile_not_supported')['error']
            if self.local_unavailable:
                return 503, {'code': 'local_llm_unavailable', 'message': _KO["text_85f04771b74c"],
                             'retryable': True, 'details': {'code': 'memory_insufficient', 'action': _KO["text_374ad0edf0d0"]}}
            if self.quota:
                return 503, {'code': 'llm_quota_exhausted', 'message': _KO["text_7bec6f318379"], 'retryable': False}
            if self.clarify:
                return 200, {'task': None, 'clarification': {'question': _KO["text_21397587edd9"], 'options': [_KO["text_389e7564ae25"], _KO["text_02cb09e20c94"]]},
                             'readiness': {'state': 'needs_clarification', 'reasons': []}}
            task = copy.deepcopy(body.get('task_spec') or example('people.task.json'))
            task['inputs'] = [{'input_id': self.input['input_id'], 'kind': 'image'}]
            self.tasks[task['task_id']] = task
            return 201, {'task': task, 'task_sha256': 'a' * 64,
                         'interpretation': {'source': 'llm', 'model': 'fixture', 'summary': _KO["text_bc08680ca8e3"],
                                            'assumptions': [], 'repairs': [], **self.interpretation_extra}}
        if path.startswith('/api/v1/tasks/'):
            return 200, {'task': self.tasks[path.rsplit('/', 1)[1]], 'task_sha256': 'a' * 64}
        if path == '/api/v1/plans':
            if 'plan_id' in body:
                old = self.plans[body['plan_id']]
                if body.get('expected_base_revision') != old['plan_revision']:
                    return 409, {'code': 'plan_revision_conflict', 'message': _KO["text_d9ca3402dc69"],
                                 'details': {'latest_revision': old['plan_revision']}}
                if self.edit_unsupported:
                    return 200, {'plan': None, 'readiness': {'state': 'unsupported', 'reasons': [
                        {'code': 'edit_not_possible', 'message': _KO["text_41bbac4f163a"]}]}}
                plan = copy.deepcopy(old)
                plan['plan_revision'] += 1
                plan['nodes'][1]['params']['score_min'] = body['overrides'].get('score_min', .5)
                self.plans[plan['plan_id']] = plan
                return 201, {'plan': plan, 'readiness': plan['readiness'], 'applied_overrides': body['overrides']}
            plan = example('people.plan.json')
            plan['task_id'] = body['task_id']
            plan['plan_id'] = 'plan_' + body['task_id']
            plan['inputs'][0]['input_id'] = self.input['input_id']
            self.plans[plan['plan_id']] = plan
            return 201, {'plan': plan, 'plan_sha256': 'b' * 64, 'readiness': plan['readiness']}
        if path.startswith('/api/v1/plans/'):
            return 200, {'plan': self.plans[path.rsplit('/', 1)[1]], 'plan_sha256': 'b' * 64}
        if path == '/api/v1/runs' and method == 'POST':
            old = next((run for run in self.runs.values() if run['command_id'] == body['command_id']), None)
            if old:
                return 200, {'run': old, 'duplicate': True}
            plan = self.plans[body['plan_id']]
            run = example('people_zero.run.json')
            run.update(run_id='run_' + body['command_id'], task_id=plan['task_id'], plan_id=plan['plan_id'],
                       plan_revision=plan['plan_revision'], command_id=body['command_id'],
                       server_instance_id=self.server_id, input_ids=[self.input['input_id']])
            run['result']['data']['run_id'] = run['run_id']
            for item in run['result']['data']['items']:
                if 'frame_ref' in item:
                    item['frame_ref']['input_id'] = self.input['input_id']
            self.runs[run['run_id']] = run
            if self.drop_start:
                self.drop_start = False
                return None, None
            return 202, {'run': run, 'duplicate': False}
        if path == '/api/v1/runs':
            return 200, {'runs': [] if self.hide_runs else list(self.runs.values())}
        if path.endswith('/events'):
            return 200, {'events': [{'seq': 1, 'at': '2026-10-08T00:00:00Z', 'type': 'state', 'state': 'succeeded'}], 'last_seq': 1}
        if path.endswith('/evidence'):
            rows = []
            if self.bad_evidence:
                run = self.runs[path.split('/')[-2]]
                evidence = example('people.evidence.json')
                evidence.update(run_id=run['run_id'], input_id=self.input['input_id'], uri='https://example.invalid/image.jpg')
                rows.append(evidence)
            return 200, {'evidence': rows}
        if path.endswith('/cancel'):
            if self.swap_server_on_cancel:
                self.swap_server_on_cancel = False
                self.server_id = 'fixture_replaced_server'
            if body.get('expected_server_instance_id') not in (None, self.server_id):
                return 409, response('runs.cancel_server_mismatch')['error']
            if self.drop_cancel:
                self.drop_cancel = False
                return None, None
            run = self.runs[path.split('/')[-2]]
            if self.cancel_state == 'cancelling':
                run.update(state='cancelling')
                run.pop('finished_at', None)
                run['result']['complete'] = False
            else:
                run.update(state='cancelled', finished_at='2026-10-08T00:00:01Z', cancellation_reason='user request')
                run['result']['complete'] = False
            return 202, {'run': run}
        if path.startswith('/api/v1/runs/'):
            return 200, {'run': self.runs[path.rsplit('/', 1)[1]]}
        return 404, {'code': 'not_found', 'message': 'not found', 'retryable': False}

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class PhotoTasksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.fixture = Fixture()
        self.temporary = tempfile.TemporaryDirectory()
        self.clients = []
        self.client = self.new_client()

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.app.processEvents()
        self.fixture.close()
        self.temporary.cleanup()

    def new_client(self, allow=True):
        api = SimpleNamespace(origin=self.fixture.origin, identity='fixture-identity', transport_available=True)
        client = PhotoTasks(api, self.temporary.name, allow_search=allow)
        self.clients.append(client)
        return client

    def wait(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('timed out: ' + self.client.getState())

    def connect(self, client=None):
        client = client or self.client
        client.refresh()
        self.wait(lambda: client.state['capabilities'] is not None or client.state['error'])

    def prepare(self):
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        self.client.submitForm(json.dumps({'kind': 'people'}))
        self.wait(lambda: self.client.state['task'] is not None)
        self.assertIsNone(self.client.state['plan'])
        self.assertEqual(len(self.fixture.runs), 0)
        self.client.confirmTask()
        self.wait(lambda: self.client.state['plan'] is not None)

    def start(self):
        self.prepare()
        self.client.startRun()
        self.wait(lambda: self.client.state['run'] is not None)

    def test_task_hint_digest_is_exact_current_response_and_revoked_on_replacement(self):
        original=self.fixture.route
        def route(method,path,body):
            status,data=original(method,path,body)
            if isinstance(data,dict) and isinstance(data.get('task'),dict):
                raw=(json.dumps(data['task'],ensure_ascii=False,indent=2)+'\n').encode()
                data={**data,'task_sha256':hashlib.sha256(raw).hexdigest()}
            return status,data
        self.fixture.route=route
        self.prepare()
        task=copy.deepcopy(self.client.state['task'])
        bound=self.client.state['task_sha256']
        self.assertEqual(bound,hashlib.sha256((json.dumps(task,ensure_ascii=False,indent=2)+'\n').encode()).hexdigest())
        self.client.submitText(_KO["text_cef2b4bc0126"])
        self.assertIsNone(self.client.state['task_sha256'])
        self.wait(lambda:self.client.state['task'] is not None)
        self.assertEqual(self.client.state['task_sha256'],self.client._task_response_sha256({'task_sha256':self.client.state['task_sha256']},self.client.state['task']))
        self.client._language_connection_changed('{"status":"offline"}')
        self.assertIsNone(self.client.state['task_sha256'])
        self.client._clear_selection()
        self.assertIsNone(self.client.state['task_sha256'])

    def test_missing_malformed_or_other_task_digest_does_not_become_a_hint_binding(self):
        task=example('people.task.json')
        expected=hashlib.sha256((json.dumps(task,ensure_ascii=False,indent=2)+'\n').encode()).hexdigest()
        for value in (None,expected.upper(),'a'*64,42,expected+'\n'):
            with self.subTest(value=value):
                self.assertIsNone(self.client._task_response_sha256({'task_sha256':value},task))
        self.assertEqual(self.client._task_response_sha256({'task_sha256':expected},task),expected)
        changed={**task,'request':task['request']+' changed'}
        self.assertIsNone(self.client._task_response_sha256({'task_sha256':expected},changed))

    def test_restored_task_without_authoritative_digest_drops_previous_binding(self):
        self.start()
        self.client.refresh()
        self.wait(lambda:bool(self.client.state['runs']) and not self.client._requests)
        original = self.fixture.route
        def without_digest(method, path, body):
            status, data = original(method, path, body)
            if method == 'GET' and isinstance(data, dict) and 'task' in data:
                data = copy.deepcopy(data)
                data.pop('task_sha256', None)
            return status, data
        # Subclasses also test new servers that advertise the digest. This
        # particular test must explicitly model a legacy response without it.
        self.fixture.route = without_digest
        self.client.state['task_sha256']='f'*64
        self.client.selectRun(self.client.state['run']['run_id'])
        self.wait(lambda:self.client.state['task'] is not None and not self.client._requests)
        self.assertIsNone(self.client.state['task_sha256'])

    def test_history_labels_are_separate_bounded_and_bound_to_run_inputs(self):
        run = example('people.run.json')
        rid = run['run_id']
        row = {'request': _KO["text_02713284b905"], 'private': False, 'action': 'count',
               'inputs': [{'input_id': run['input_ids'][0], 'name': 'people.jpg', 'kind': 'image'}]}
        self.assertEqual(self.client._valid(run, 'run'), run)
        self.assertEqual(run_labels({rid: row}, [run])[rid]['request'], row['request'])
        self.assertEqual(run_labels(None, [run]), {})
        self.assertEqual(run_labels({rid: {**row, 'private': True}}, [run])[rid]['request'], None)
        self.assertEqual(run_labels({'other_run': row}, [run]), {})
        for mutate in ('unbound', 'duplicate', 'long_request', 'wrong_private'):
            broken = copy.deepcopy(row)
            if mutate == 'unbound': broken['inputs'][0]['input_id'] = 'other_input'
            elif mutate == 'duplicate': broken['inputs'].append(copy.deepcopy(broken['inputs'][0]))
            elif mutate == 'wrong_private': broken['private'] = 'true'
            else: broken['request'] = 'x' * 201
            with self.subTest(mutate=mutate): self.assertEqual(run_labels({rid: broken}, [run]), {})
        copied = copy.deepcopy(row); copied['inputs'][0]['name'] = '/private/people.jpg'
        self.assertEqual(run_labels({rid: copied}, [run])[rid]['inputs'][0]['name'], 'people.jpg')
        with self.assertRaises(ValueError): self.client._valid({**run, 'request': row['request']}, 'run')

    def test_offline_and_readonly_never_write(self):
        empty = PhotoTasks(None, self.temporary.name)
        empty.startRun()
        self.assertFalse(json.loads(empty.getState())['can_write'])
        empty.close()
        client = self.new_client(False)
        self.connect(client)
        client.registerServerPath('/server/photo.jpg')
        client.submitText(_KO["text_84a7aade8a82"])
        client.submitForm('{"kind":"people"}')
        client.confirmTask(); client.startRun(); client.cancelRun(); client.resendCommand()
        self.app.processEvents()
        self.assertFalse(any(method == 'POST' for method, *_ in self.fixture.requests))

    def test_reading_the_state_during_a_post_does_not_keep_the_app_busy(self):
        # Some replies do not clear the busy flag themselves (stopping a capture session). When the state was
        # read while such a POST was in flight, the app stayed busy after the reply and its buttons stayed off.
        self.connect()
        self.assertFalse(self.client.busy)
        hold, original, received = threading.Event(), self.fixture.route, []
        def route(method, path, body):
            if path == '/api/v1/fixture/hold':
                hold.wait(5)
                return 200, {}
            return original(method, path, body)
        self.fixture.route = route
        self.client._request('POST', '/api/v1/fixture/hold', received.append, body={}, key='fixture-hold')
        self.assertTrue(json.loads(self.client.getState())['busy'])
        hold.set()
        self.wait(lambda: received and not self.client._posting)
        self.assertFalse(self.client.busy)
        self.assertFalse(json.loads(self.client.getState())['busy'])

    def test_legacy_capabilities_disables_new_flow(self):
        self.fixture.legacy = True
        self.connect()
        self.assertIs(self.client.state['supported'], False)
        self.assertEqual(self.client.state['error']['code'], 'unsupported_server')

    def test_zero_is_success_and_execution_requires_explicit_confirm_start(self):
        self.start()
        self.wait(lambda: self.client.state['events'])
        run = self.client.state['run']
        self.assertEqual(run['state'], 'succeeded')
        self.assertEqual(run['result']['data']['items'][0]['value'], 0)
        self.assertFalse(self.client.unresolved)
        self.assertFalse(list(Path(self.temporary.name).glob('photo-command-*.json')))
        before = len(self.fixture.requests)
        self.client.cancelRun()
        self.assertEqual(len(self.fixture.requests), before)

    def test_task_edit_and_history_selection_invalidate_approval(self):
        self.start()
        self.client.submitText(_KO["text_c18f85f6849f"])
        self.wait(lambda: not self.client.busy)
        self.assertIsNone(self.client.state['plan'])
        self.assertFalse(self.client.state['task_confirmed'])
        self.client.startRun()
        self.assertEqual(self.client.state['error']['code'], 'plan_not_confirmed')
        self.client.refresh()
        self.wait(lambda: len(self.client.state['runs']) == 1)
        self.client.selectRun(self.client.state['runs'][0]['run_id'])
        self.wait(lambda: self.client.state['plan'] is not None and self.client.state['task'] is not None)
        self.assertFalse(self.client.state['task_confirmed'])
        self.client.startRun()
        self.assertEqual(self.client.state['error']['code'], 'plan_not_confirmed')

    def test_clarification_and_quota_error_do_not_plan_or_run(self):
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        self.fixture.clarify = True
        self.client.submitText(_KO["text_492a112e3349"])
        self.wait(lambda: self.client.state['clarification'] is not None)
        self.assertIsNone(self.client.state['task'])
        self.assertEqual(self.client.state['phase'], 'clarification')
        self.fixture.clarify = False
        self.fixture.quota = True
        self.client.submitText(_KO["text_107a646301d0"])
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertEqual(self.client.state['error']['code'], 'llm_quota_exhausted')
        self.assertFalse(self.client.state['error']['retryable'])
        self.assertEqual(self.fixture.plans, {})
        self.assertEqual(self.fixture.runs, {})

    def test_interpretation_warnings_survive_plan_and_status_reads(self):
        warnings=[{'code':'concept_not_covered','message':_KO["text_82cd6f0dadd9"],'path':'/roles'},
                  {'code':'constraint_not_covered','message':_KO["text_005c7be9b43d"],'path':'/constraints'}]
        self.fixture.interpretation_extra={'warnings':warnings}
        self.connect();self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda:self.client.state['input'] is not None)
        self.client.submitText(_KO["text_502ee9377467"])
        self.wait(lambda:self.client.state['task'] is not None)
        self.assertEqual(self.client.state['interpretation']['warnings'],warnings)
        self.assertFalse(self.fixture.plans)
        self.client.confirmTask();self.wait(lambda:self.client.state['plan'] is not None)
        self.client.refresh();self.wait(lambda:not self.client.state['busy'])
        self.assertEqual(self.client.state['interpretation']['warnings'],warnings)
        self.assertFalse(self.fixture.runs)

    def test_text_and_clarification_keep_explicit_llm_profile(self):
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        self.fixture.clarify = True
        self.client.submitTextWithProfile(_KO["text_492a112e3349"], 'local')
        self.assertEqual(self.client._requests['POST/api/v1/tasks'].request().transferTimeout(), 420000)
        self.assertEqual(bytes(self.client._requests['POST/api/v1/tasks'].request().rawHeader('Accept-Language')), b'ko')
        self.assertIn(_KO["text_ce47002e4e9f"], self.client.state['message'])
        self.wait(lambda: self.client.state['clarification'] is not None)
        self.fixture.clarify = False
        self.fixture.interpretation_extra = {'profile': 'local', 'model': 'fixture-local'}
        self.client.submitClarificationWithProfile(_KO["text_492a112e3349"], _KO["text_45fe2dccef1a"], 'local')
        self.wait(lambda: self.client.state['task'] is not None)
        posts = [body for method, path, body in self.fixture.requests if method == 'POST' and path == '/api/v1/tasks']
        self.assertEqual([body['llm'] for body in posts], ['local', 'local'])
        self.assertEqual(posts[1]['text'], _KO["text_492a112e3349"])
        self.assertEqual(posts[1]['reply'], _KO["text_45fe2dccef1a"])
        self.assertEqual(self.client.state['request_text'], _KO["text_492a112e3349"])
        self.assertEqual(self.client.state['request_llm'], 'local')
        self.assertEqual(self.client.state['interpretation']['profile'], 'local')
        self.assertEqual(self.fixture.plans, {})
        self.assertEqual(self.fixture.runs, {})

    def test_auto_fallback_and_local_preparation_failure_are_not_hidden(self):
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        fallback = {'from': 'external', 'reason': 'llm_quota_exhausted', 'message': _KO["text_c493d2ef451a"]}
        self.fixture.interpretation_extra = {'profile': 'local', 'model': 'fixture-local', 'fallback': fallback}
        self.client.submitText(_KO["text_6c2b8abae610"])
        self.wait(lambda: self.client.state['task'] is not None)
        self.assertEqual(self.client.state['request_llm'], 'auto')
        self.assertEqual(self.client.state['interpretation']['fallback'], fallback)
        self.fixture.local_unavailable = True
        self.client.submitTextWithProfile(_KO["text_6c2b8abae610"], 'local')
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertEqual(self.client.state['error']['code'], 'local_llm_unavailable')
        self.assertEqual(self.client.state['error']['details']['code'], 'memory_insufficient')
        self.assertIsNone(self.client.state['task'])

    def test_old_server_and_invalid_profiles_do_not_receive_explicit_choice(self):
        self.fixture.interpretation_capability = None
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        for profile in ('local', 'external'):
            self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], profile)
            self.assertEqual(self.client.state['error']['code'], 'llm_profile_not_supported')
        self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'http://external.invalid')
        self.assertEqual(self.client.state['error']['code'], 'llm_profile_not_supported')
        self.assertFalse(any(method == 'POST' and path == '/api/v1/tasks' for method, path, _ in self.fixture.requests))
        self.client.submitText(_KO["text_84a7aade8a82"])
        self.wait(lambda: self.client.state['task'] is not None)
        self.assertNotIn('profile', self.client.state['interpretation'])
        self.assertNotIn('llm', [r[2] for r in self.fixture.requests if r[1] == '/api/v1/tasks'][-1])

    def test_explicit_interpretation_contract_does_not_require_attributes(self):
        self.fixture.attribute_capability = None
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'local')
        self.wait(lambda: self.client.state['task'] is not None)
        self.assertEqual([r[2]['llm'] for r in self.fixture.requests if r[1] == '/api/v1/tasks'], ['local'])

    def test_unavailable_local_is_blocked_until_explicit_capability_refresh(self):
        self.fixture.interpretation_capability['available']['local'] = False
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'local')
        self.assertEqual(self.client.state['error']['code'], 'local_llm_unavailable')
        self.assertEqual(self.client.state['error']['details']['settings_section'], 'local-llm')
        self.assertFalse(any(p == '/api/v1/tasks' for _, p, _ in self.fixture.requests))
        self.fixture.interpretation_capability['available']['local'] = True
        self.client.refreshCapabilities()
        self.wait(lambda: self.client.state['capabilities']['interpretation']['available']['local'])
        self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'local')
        self.wait(lambda: self.client.state['task'] is not None)

    def test_sample_and_malformed_profiles_never_invent_support(self):
        sample = {'profiles': ['auto', 'local', 'external'], 'available': {'auto': True, 'local': True}, 'sample': True}
        self.fixture.interpretation_capability = sample
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        for profile in ('local', 'external', 'future', ''):
            self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], profile)
            self.assertEqual(self.client.state['error']['code'], 'llm_profile_not_supported')
        self.assertFalse(any(p == '/api/v1/tasks' for _, p, _ in self.fixture.requests))
        for raw in ({'profiles': ['future'], 'available': {'future': True}},
                    {'profiles': ['local'], 'available': []}, {'profiles': 'local', 'available': {'local': True}}):
            self.assertEqual(interpretation_profiles({'interpretation': raw})['profiles'], [])
        self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'auto')
        self.wait(lambda: self.client.state['task'] is not None)
        self.assertEqual([r[2]['llm'] for r in self.fixture.requests if r[1] == '/api/v1/tasks'], ['auto'])

    def test_published_profile_rejection_remains_visible_without_auto_fallback(self):
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        self.fixture.profile_rejected = True
        self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'external')
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertEqual(self.client.state['error']['code'], 'llm_profile_not_supported')
        self.assertEqual(self.client.state['error']['details'], response('error.llm_profile_not_supported')['error']['details'])
        self.assertEqual([r[2]['llm'] for r in self.fixture.requests if r[1] == '/api/v1/tasks'], ['external'])
        self.assertIsNone(self.client.state['task'])

    def test_attribute_form_posts_exact_same_object_conditions_without_execution(self):
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None)
        form = {'kind': 'attributes', 'target': 'person', 'action': 'count', 'conditions': [
            {'attribute': 'headwear.type', 'operator': 'not_equals', 'value': 'hat'},
            {'attribute': 'top.color', 'operator': 'equals', 'value': 'black'}]}
        self.client.submitForm(json.dumps(form))
        self.assertEqual(self.client._requests['POST/api/v1/tasks'].request().transferTimeout(), 90000)
        self.wait(lambda: self.client.state['task'] is not None)
        task = self.client.state['task']
        self.assertEqual(task['roles'], [{'role_id': 'person', 'concept': 'person'}])
        self.assertEqual({row['role_id'] for row in task['conditions']}, {'person'})
        self.assertEqual([(row['attribute'], row['operator'], row['value']) for row in task['conditions']],
                         [('headwear.type', 'not_equals', 'hat'), ('top.color', 'equals', 'black')])
        self.assertEqual(task['match']['semantics'], 'strict')
        self.assertEqual(task['match']['expr']['op'], 'all')
        self.assertEqual(task['aggregate']['of'], task['output']['role_id'])
        self.assertFalse(self.client.state['task_confirmed'])
        self.assertEqual(self.fixture.plans, {})
        self.assertEqual(self.fixture.runs, {})

    def test_attribute_vocabulary_never_broadens_unsupported_input(self):
        capabilities = {'attributes': ATTRIBUTE_CAPABILITY}
        form = {'kind': 'attributes', 'target': 'person', 'action': 'find', 'conditions': [
            {'attribute': 'headwear.type', 'operator': 'equals', 'value': 'hat'}]}
        self.assertNotIn('aggregate', make_task('photo', form, capabilities))
        cases = [({}, form),
                 (capabilities, {**form, 'conditions': []}),
                 (capabilities, {**form, 'conditions': form['conditions'] * 33}),
                 (capabilities, {**form, 'constraints': {'commercial_only': True}}),
                 (capabilities, {**form, 'target': 'dog'}),
                 (capabilities, {**form, 'conditions': [{'attribute': 'headwear.type', 'operator': 'equals', 'value': 'beanie'}]}),
                 (capabilities, {**form, 'conditions': [{'attribute': 'outerwear.material', 'operator': 'equals', 'value': 'leather'}]}),
                 (capabilities, {**form, 'conditions': [{'attribute': 'top.color', 'operator': 'contains', 'value': 'black'}]})]
        for caps, candidate in cases:
            with self.subTest(form=candidate), self.assertRaises(ValueError):
                make_task('photo', candidate, caps)
        vehicle = {'kind': 'attributes', 'target': 'vehicle', 'action': 'find', 'conditions': [
            {'attribute': 'color', 'operator': 'equals', 'value': 'white'}]}
        task = make_task('photo', vehicle, capabilities)
        self.assertEqual(task['conditions'][0]['role_id'], 'vehicle')
        self.assertEqual(task['roles'][0]['concept'], 'vehicle')
        self.assertEqual(task['conditions'][0]['value'], 'white')
        self.client._valid(task, 'task')

    def test_readonly_text_profile_and_attribute_form_cannot_post(self):
        client = self.new_client(False)
        self.connect(client)
        client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'local')
        client.submitForm(json.dumps({'kind': 'attributes', 'target': 'vehicle', 'action': 'find', 'conditions': [
            {'attribute': 'color', 'operator': 'equals', 'value': 'white'}]}))
        self.assertEqual(client.state['error']['code'], 'write_unavailable')
        self.assertFalse(any(method == 'POST' for method, _, _ in self.fixture.requests))

    def test_rejected_replacement_revokes_previous_execution_consent(self):
        self.prepare()
        old_task, old_plan = copy.deepcopy(self.client.state['task']), copy.deepcopy(self.client.state['plan'])
        old_approval = self.client._approval
        reject_attempts = [
            lambda: self.client.submitForm(json.dumps({'kind': 'plate', 'text': '7' * 129})),
            lambda: self.client.submitForm('{not json'),
            lambda: self.client.submitTextWithProfile(_KO["text_84a7aade8a82"], 'unrecognized'),
            lambda: self.client.submitTextWithProfile('x' * 8001, 'local'),
        ]
        for attempt in reject_attempts:
            with self.subTest(attempt=attempt):
                self.client._approval = old_approval
                self.client.state['task_confirmed'] = True
                before = len([r for r in self.fixture.requests if r[0] == 'POST'])
                attempt()
                self.assertFalse(self.client.state['task_confirmed'])
                self.assertIsNone(self.client._approval)
                self.assertEqual(self.client.state['task'], old_task)
                self.assertEqual(self.client.state['plan'], old_plan)
                self.client.startRun()
                self.assertEqual(self.client.state['error']['code'], 'plan_not_confirmed')
                self.assertEqual(len([r for r in self.fixture.requests if r[0] == 'POST']), before)
        self.assertEqual(self.fixture.runs, {})

    def test_lost_start_recovered_after_restart_without_posting(self):
        self.prepare()
        self.fixture.drop_start = True
        self.client.startRun()
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertTrue(self.client.unresolved)
        self.assertEqual(len(self.fixture.runs), 1)
        journal = next(Path(self.temporary.name).glob('photo-command-*.json'))
        self.assertNotIn('photo.jpg', journal.read_text())
        self.assertNotIn(_KO["text_389e7564ae25"], journal.read_text())
        self.client.close()
        restored = self.new_client()
        before = len([r for r in self.fixture.requests if r[0] == 'POST'])
        self.connect(restored)
        self.wait(lambda: restored.state['run'] is not None and not restored.unresolved)
        after = len([r for r in self.fixture.requests if r[0] == 'POST'])
        self.assertEqual(before, after)
        self.assertFalse(restored.state['task_confirmed'])

    def test_manual_resend_keeps_exact_command_and_prevents_duplicate_clicks(self):
        self.prepare()
        self.fixture.drop_start = True
        self.fixture.hide_runs = True
        self.client.startRun(); self.client.startRun()
        self.wait(lambda: self.client.state['error'] is not None)
        command = copy.deepcopy(self.client._command)
        self.client.refresh()
        self.wait(lambda: self.client.state['connection'] == 'ready')
        self.client.resendCommand()
        self.wait(lambda: self.client.state['run'] is not None and not self.client.unresolved)
        posts = [r for r in self.fixture.requests if r[0] == 'POST' and r[1] == '/api/v1/runs']
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0][2], posts[1][2])
        self.assertEqual(posts[1][2]['command_id'], command['command_id'])
        self.assertEqual(len(self.fixture.runs), 1)

    def test_pending_from_other_server_is_not_resent(self):
        self.prepare()
        self.fixture.drop_start = True
        self.client.startRun()
        self.wait(lambda: self.client.state['error'] is not None)
        self.client.close()
        self.fixture.server_id = 'different_server'
        self.fixture.hide_runs = True
        restored = self.new_client()
        self.connect(restored)
        self.assertTrue(restored.unresolved)
        restored.resendCommand()
        self.assertEqual(restored.state['error']['code'], 'command_server_mismatch')
        self.assertEqual(len(self.fixture.runs), 1)

    def test_unverified_evidence_url_is_never_requested(self):
        self.fixture.bad_evidence = True
        self.start()
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertEqual(self.client.state['images'], {})
        self.assertFalse(any('/evidence/' in path for _, path, _ in self.fixture.requests))

    def test_explicit_evidence_requires_membership_in_current_run_result(self):
        self.start()
        self.wait(lambda: not self.client._requests)
        before = len(self.fixture.requests)
        self.client.loadEvidence('unlisted')
        self.assertEqual(self.client.state['error']['code'], 'evidence_invalid')
        other = example('people.evidence.json')
        other.update(evidence_id='run_other.e1', run_id='run_other', input_id='input_photo',
                     uri='/api/v1/evidence/run_other.e1')
        self.client.state['evidence'] = [other]
        self.client.state['run']['result']['evidence_ids'] = ['run_other.e1']
        self.client.loadEvidence('run_other.e1')
        self.assertEqual(self.client.state['error']['code'], 'evidence_invalid')
        self.app.processEvents()
        self.assertEqual(len(self.fixture.requests), before)

    def test_changed_server_invalidates_plan_and_images(self):
        self.prepare()
        self.wait(lambda: not self.client._requests)
        self.client.state['images'] = {'old': 'data:image/jpeg;base64,AAAA'}
        self.fixture.server_id = 'replacement_server'
        self.client.refresh()
        self.wait(lambda: self.client.state['connection'] == 'error')
        self.assertIsNone(self.client.state['plan'])
        self.assertIsNone(self.client.state['task'])
        self.assertEqual(self.client.state['images'], {})
        self.assertFalse(json.loads(self.client.getState())['can_write'])
        self.client.startRun()
        self.assertEqual(self.fixture.runs, {})

    def test_a_reference_upload_keeps_its_progress_when_another_reply_clears_the_flag(self):
        # A reference image is uploaded while an input is selected. Another reply (a confirmation read, a failed background
        # read) may clear the stored busy flag meanwhile; the upload is still in flight, so its progress keeps being shown.
        self.connect()
        self.client.registerServerPath('/server/photo.jpg')
        self.wait(lambda: self.client.state['input'] is not None and not self.client.busy)
        hold, original = threading.Event(), self.fixture.route
        def route(method, path, body):
            if method == 'POST' and path == '/api/v1/inputs' and isinstance(body, bytes):
                hold.wait(5)
                return 201, {'input': {**self.fixture.input, 'input_id': 'input_reference'}}
            return original(method, path, body)
        self.fixture.route = route
        image = Path(self.temporary.name) / 'reference.jpg'
        image.write_bytes(b'\xff\xd8\xff' + b'0' * 4000)
        self.client._upload_input(str(image), reference=True)
        reply = self.client._requests.get('POST/api/v1/inputs')
        self.assertIsNotNone(reply)
        reply.uploadProgress.emit(1000, 4003)
        self.assertEqual(self.client.state['input_upload']['sent'], 1000)
        self.client.state['busy'] = False
        self.client._emit()
        reply.uploadProgress.emit(4003, 4003)
        self.assertEqual(self.client.state['input_upload']['sent'], 4003)
        hold.set()
        self.wait(lambda: self.client.state.get('reference_input') is not None)

    def test_upload_uses_advertised_limit_and_safe_multipart_name(self):
        self.connect()
        image = Path(self.temporary.name) / 'my secret photo.jpg'
        image.write_bytes(b'image fixture')
        self.client._upload_image(image)
        self.wait(lambda: self.client.state['input'] is not None)
        post = next(body for method, path, body in self.fixture.requests if method == 'POST' and path == '/api/v1/inputs')
        self.assertIn(b'filename="image.jpg"', post)
        self.assertNotIn(str(image).encode(), post)
        image.write_bytes(b'1' * (1024 * 1024 + 1))
        count = len(self.fixture.requests)
        self.client._upload_image(image)
        self.assertEqual(self.client.state['error']['code'], 'image_unavailable')
        self.assertEqual(len(self.fixture.requests), count)

    def test_forms_preserve_same_vehicle_predicate_and_count(self):
        task = make_task('photo_1', {'kind': 'plate', 'text': '7', 'operator': 'contains', 'action': 'count'})
        self.assertEqual(task['output']['role_id'], 'car')
        self.assertEqual(task['aggregate']['of'], 'car')
        self.assertEqual(task['roles'][1]['parent_role_id'], 'car')
        self.assertEqual(task['conditions'][0]['value'], '7')
        self.assertEqual(task['match']['semantics'], 'strict')

    def test_identifiers_match_shared_contract_without_path_delimiters(self):
        for value in ('task:mcp:person-count', 'run_photo.e1', 'p1', 'A' * 128):
            self.assertEqual(_id(value), value)
        for value in ('../photo', '/photo', 'photo?query=1', 'photo#fragment', '_leading', 'a\n', 'A' * 129):
            with self.assertRaises(ValueError):
                _id(value)

    def test_cancel_cancelling_is_not_terminal(self):
        self.start()
        run = self.client.state['run']
        run['state'] = 'running'
        run.pop('finished_at', None)
        run['result']['complete'] = False
        self.fixture.runs[run['run_id']] = copy.deepcopy(run)
        self.fixture.cancel_state = 'cancelling'
        self.client.cancelRun()
        self.wait(lambda: not self.client.busy and not self.client.unresolved)
        self.assertEqual(self.client.state['run']['state'], 'cancelling')
        self.assertEqual(self.client.state['phase'], 'running')
        posted = [body for method, path, body in self.fixture.requests if path.endswith('/cancel')]
        self.assertEqual(posted[0]['expected_server_instance_id'], self.fixture.server_id)

    def running(self):
        self.start()
        self.wait(lambda: not self.client._requests)
        run = self.client.state['run']
        run.update(state='running')
        run.pop('finished_at', None)
        run['result']['complete'] = False
        self.fixture.runs[run['run_id']] = copy.deepcopy(run)
        return run

    def legacy_cancel(self):
        run = self.running()
        command_id = 'old_cancel_command'
        old = {'kind': 'cancel', 'identity': self.client.identity, 'server_instance_id': self.fixture.server_id,
               'command_id': command_id, 'run_id': run['run_id'], 'path': '/api/v1/runs/' + run['run_id'] + '/cancel',
               'body': {'command_id': command_id, 'reason': _KO["text_b0e657b2b811"]}}
        self.assertTrue(self.client._save_command(old))
        self.client.close()
        self.client = self.new_client()
        self.connect()
        self.wait(lambda: not self.client._requests)
        return old

    def test_cancel_lost_reply_restores_and_resends_exact_bound_body(self):
        self.running()
        self.fixture.drop_cancel = True
        self.client.cancelRun()
        self.wait(lambda: self.client.state['error'] is not None)
        original = copy.deepcopy(self.client._command)
        self.client.close()
        self.client = self.new_client()
        self.connect()
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client._command, original)
        self.assertTrue(json.loads(self.client.getState())['pending_command']['can_resend'])
        self.client.resendCommand()
        self.wait(lambda: not self.client.unresolved)
        posted = [body for method, path, body in self.fixture.requests if path.endswith('/cancel')]
        self.assertEqual(len(posted), 2)
        self.assertEqual(posted[0], posted[1])
        self.assertEqual(posted[1]['expected_server_instance_id'], self.fixture.server_id)

    def test_legacy_cancel_never_resends_unbound_and_explicitly_replaces_after_get(self):
        old = self.legacy_cancel()
        state = json.loads(self.client.getState())['pending_command']
        self.assertTrue(state['legacy_unbound']); self.assertFalse(state['can_resend']); self.assertTrue(state['can_replace'])
        before = len(self.fixture.requests)
        self.client.resendCommand()
        self.assertEqual(self.client.state['error']['code'], 'cancel_confirmation_required')
        self.assertEqual(self.client._command, old)
        self.assertEqual(len(self.fixture.requests), before)
        self.client.replaceLegacyCancel()
        self.wait(lambda: not self.client.unresolved)
        requests = self.fixture.requests[before:]
        self.assertEqual(requests[0][:2], ('GET', '/api/v1/runs/' + old['run_id']))
        posted = [body for method, path, body in requests if path.endswith('/cancel')]
        self.assertEqual(len(posted), 1)
        self.assertNotEqual(posted[0]['command_id'], old['command_id'])
        self.assertEqual(posted[0]['expected_server_instance_id'], old['server_instance_id'])

    def test_legacy_cancel_terminal_is_resolved_without_post(self):
        old = self.legacy_cancel()
        run = self.fixture.runs[old['run_id']]
        run.update(state='cancelled', finished_at='2026-10-08T00:00:01Z', cancellation_reason='prior request')
        before = len(self.fixture.requests)
        self.client.replaceLegacyCancel()
        self.wait(lambda: not self.client.unresolved)
        self.assertFalse(any(method == 'POST' for method, _, _ in self.fixture.requests[before:]))
        self.assertEqual(self.client.state['run']['state'], 'cancelled')

    def test_replaced_server_409_cannot_cancel_wrong_run_or_resend_original_receipt(self):
        run = self.running()
        old = copy.deepcopy(run)
        self.fixture.swap_server_on_cancel = True
        self.client.cancelRun()
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertEqual(self.client.state['error']['code'], 'server_instance_mismatch')
        self.assertEqual(self.fixture.runs[run['run_id']], old)
        self.assertTrue(self.client.unresolved)
        self.assertIsNone(self.client.state['run'])
        self.assertEqual(self.client._command['server_instance_id'], 'fixture_server')
        before = len(self.fixture.requests)
        self.client.resendCommand()
        self.app.processEvents()
        self.assertEqual(len(self.fixture.requests), before)

    def test_plan_edit_binds_revision_server_and_needs_confirmation(self):
        self.prepare()
        old = copy.deepcopy(self.client.state['plan'])
        self.client.editPlan('{"detector":"coco","score_min":0.7,"verifier":false}')
        self.wait(lambda: not self.client.busy)
        self.assertEqual(self.client.state['plan']['plan_revision'], old['plan_revision'] + 1)
        self.assertFalse(json.loads(self.client.getState())['plan_confirmed'])
        sent = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST' and path == '/api/v1/plans')
        self.assertEqual(sent['expected_base_revision'], old['plan_revision'])
        self.assertEqual(sent['expected_server_instance_id'], self.fixture.server_id)
        self.client.startRun()
        self.assertEqual(self.client.state['error']['code'], 'plan_not_confirmed')
        self.assertFalse(self.fixture.runs)
        self.client.confirmPlan()
        self.client.startRun()
        self.wait(lambda: self.client.state['run'] is not None)
        self.assertEqual(self.client.state['run']['plan_revision'], 2)

    def test_plan_edit_conflict_reads_latest_without_confirming_or_starting(self):
        self.prepare()
        latest = self.fixture.plans[self.client.state['plan']['plan_id']]
        latest['plan_revision'] = 2
        self.client.editPlan('{"score_min":0.6}')
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['error']['code'], 'plan_revision_conflict')
        self.assertEqual(self.client.state['plan']['plan_revision'], 2)
        self.assertFalse(json.loads(self.client.getState())['plan_confirmed'])
        self.assertFalse(self.fixture.runs)

    def test_single_control_edit_preserves_current_detector_and_verifier_choice(self):
        self.prepare()
        self.client.editPlan('{"detector":"coco","score_min":0.7,"verifier":false}')
        self.wait(lambda: not self.client.busy)
        self.client.editPlan('{"score_min":0.6}')
        self.wait(lambda: not self.client.busy)
        body = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST' and path == '/api/v1/plans')
        self.assertEqual(body['overrides'], {'detector': 'coco', 'score_min': .6, 'verifier': False})
        self.assertEqual(body['expected_base_revision'], 2)

    def test_detector_change_uses_advertised_default_unless_score_selected_explicitly(self):
        self.prepare()
        self.client.editPlan('{"detector":"open"}')
        self.wait(lambda: not self.client.busy)
        body = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST' and path == '/api/v1/plans')
        self.assertEqual(body['overrides']['score_min'], .3)
        self.client.editPlan('{"detector":"open","score_min":0.65}')
        self.wait(lambda: not self.client.busy)
        body = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST' and path == '/api/v1/plans')
        self.assertEqual(body['overrides']['score_min'], .65)

    def test_invalid_edits_revoke_approval_and_unsupported_plan_is_not_retained(self):
        self.prepare()
        before = len(self.fixture.requests)
        for raw in ('{"score_min":true}', '{"score_min":0.91}', '{"score_min":NaN}',
                    '{"verifier":1}', '{"detector":"other"}', '{"shell":"ls"}'):
            self.client.editPlan(raw)
            self.assertEqual(self.client.state['error']['code'], 'plan_edit_invalid')
            self.assertFalse(json.loads(self.client.getState())['plan_confirmed'])
        self.assertEqual(before, len(self.fixture.requests))
        self.fixture.edit_unsupported = True
        self.client.editPlan('{"detector":"open"}')
        self.wait(lambda: not self.client.busy)
        self.assertIsNone(self.client.state['plan'])
        self.assertEqual(self.client.state['readiness']['state'], 'unsupported')

    def test_config_changed_failure_revokes_approval_and_explains_replanning(self):
        self.start()
        run = copy.deepcopy(self.client.state['run'])
        run.update(state='failed', error={'code': 'config_changed', 'message': 'changed'})
        self.client._accept_run(run)
        self.assertFalse(json.loads(self.client.getState())['plan_confirmed'])
        self.assertIn(_KO["text_aed707fec141"], self.client.state['message'])


class PlanFactsExclusionReasonTest(unittest.TestCase):
    def test_exclusion_reasons_retain_count_and_never_guess_unknown_or_malformed_causes(self):
        client = SimpleNamespace(state={})
        plan = {'plan_id': 'plan_fixture', 'plan_revision': 2}
        facts = {**plan, 'excluded_references': 3}
        for value in ('collect_enabled', 'collected_realtime_enabled', None, 'future_reason', [], {}, True, 7):
            with self.subTest(value=value):
                PhotoTasks._remember_plan_facts(client, {'plan_facts': {**facts, 'excluded_by': value}}, plan)
                expected = value if value in ('collect_enabled', 'collected_realtime_enabled') else None
                self.assertEqual(client.state['plan_facts']['excluded_references'], 3)
                self.assertEqual(client.state['plan_facts']['excluded_by'], expected)
        PhotoTasks._remember_plan_facts(client, {'plan_facts': facts}, plan)
        self.assertNotIn('excluded_by', client.state['plan_facts'])
        for invalid in (None, {**facts, 'plan_revision': 1}, {'excluded_by': 'collect_enabled'}, {**facts, 'excluded_references': True}):
            PhotoTasks._remember_plan_facts(client, {'plan_facts': invalid}, plan)
            self.assertIsNone(client.state['plan_facts'])
        PhotoTasks._remember_plan_facts(client, {}, plan)
        self.assertNotIn('plan_facts', client.state)


if __name__ == '__main__':
    unittest.main()
