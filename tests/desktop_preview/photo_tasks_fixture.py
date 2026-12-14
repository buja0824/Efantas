"""Isolated HTTP UI fixture, derived from the recorded v1 response envelopes.

All IDs, uploads and results belong to this fixture. No runner, model, credentials,
backend import or external network request is used. The supplied JPEG is a test
card, not detection evidence from a real photo.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'photo_tasks_fixture.json').read_text(encoding='utf-8'))


from copy import deepcopy
from email.parser import BytesParser
from email.policy import default
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[2]

# A small advertised vocabulary in the same shape as the server's capabilities.
# Keep deliberately absent values (beanie/leather) absent; this is not a model.
ATTRIBUTE_VOCABULARY = {
    'targets': {
        'person': {'headwear.type': ['hat', 'helmet', 'none'],
                   'outerwear.type': ['jacket', 'shirt', 't-shirt'],
                   'gender': ['man', 'woman'], 'top.color': ['black', 'red', 'white']},
        'vehicle': {'color': ['white', 'red'], 'body_type': ['suv', 'sedan']},
    },
    'operators': ['equals', 'not_equals'],
    'roles': _KO['text_001'],
    'note': _KO['text_002'],
}


class PhotoFixture:
    def __init__(self, jpeg: bytes, *, async_command_kinds=()):
        self.responses = json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']
        self.jpeg = jpeg
        self.requests = []
        self.uploads = []
        self.server_id = 'fixture-photo-server'
        self.input_id = 'fixture-photo-input'
        self.task_id = 'fixture-photo-task'
        self.plan_id = 'fixture-photo-plan'
        self.run_id = 'fixture-photo-run'
        self.case = 'people'
        self.task = self.plan = self.run = None
        self.input = None
        self.finished = True
        self.run_reads = 0
        self.old_server = False
        self.interpretation_capability = deepcopy(self.responses['capabilities.interpretation']['body']['data']['interpretation'])
        self.interpretation_capability['local_model'] = 'fixture-local-model.gguf'
        self.interpretation_capability['note'] = _KO['text_003']
        self.sequence = 0
        self.task_reply_gate = None
        self.task_reply_started = threading.Event()
        self.reply_gates = []
        # Individual journeys can opt into the current async command contract.
        # Keep the historical photo/identity journeys' advertised contract stable.
        self.async_command_kinds = tuple(async_command_kinds)
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.reply(*fixture.dispatch('GET', self.path, {}, b''))

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                response = fixture.dispatch('POST', self.path, self.headers, body)
                if self.path == '/api/v1/tasks' and fixture.task_reply_gate is not None:
                    gate = fixture.task_reply_gate
                    fixture.task_reply_gate = None
                    fixture.task_reply_started.set()
                    if not gate.wait(15):
                        response = fixture.error('fixture_gate_timeout', 'The UI test did not release its response gate.', 500)
                self.reply(*response)

            def reply(self, status, value):
                content_type = 'image/jpeg' if isinstance(value, bytes) else 'application/json'
                raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(raw)))
                for key, header in getattr(fixture, 'response_headers', lambda *_: {})(self.path, status, value).items():
                    self.send_header(key, header)
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # A route change can abort a GET.

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def origin(self):
        return f'http://127.0.0.1:{self.server.server_port}'

    def start(self):
        self.thread.start()
        return self

    def close(self):
        for gate in self.reply_gates:
            gate.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def hold_next_task_reply(self):
        """Pause one reply until the UI has made its edit; no timing-based race."""
        self.task_reply_started.clear()
        self.task_reply_gate = threading.Event()
        self.reply_gates.append(self.task_reply_gate)
        return self.task_reply_started, self.task_reply_gate

    def envelope(self, data):
        return {'api_version': 'efantas.api/v0', 'server_instance_id': self.server_id, 'data': data}

    def error(self, code, message, status=404):
        return status, {'api_version': 'efantas.api/v0', 'server_instance_id': self.server_id,
                        'error': {'code': code, 'message': message, 'retryable': False}}

    def remap(self, value, key=''):
        if isinstance(value, dict):
            return {k: self.remap(v, k) for k, v in value.items()}
        if isinstance(value, list):
            if key == 'input_ids':
                return [self.input_id]
            if key == 'evidence_ids':
                return [self.run_id + '.e1'] if value else []
            return [self.remap(v, key) for v in value]
        replacements = {'server_instance_id': self.server_id, 'input_id': self.input_id,
                        'task_id': self.task_id, 'plan_id': self.plan_id, 'run_id': self.run_id,
                        'evidence_id': self.run_id + '.e1', 'device_id': 'fixture-pc'}
        if key in replacements:
            return replacements[key]
        if key == 'uri' and isinstance(value, str) and value.startswith('/api/v1/evidence/'):
            return '/api/v1/evidence/' + self.run_id + '.e1'
        return deepcopy(value)

    def data(self, name):
        record = self.responses[name]
        return self.remap(record['body']['data'])

    def post_count(self, path):
        return sum(r['method'] == 'POST' and r['path'] == path for r in self.requests)

    def attribute_plan(self, plan):
        """Synthetic graph with the production attribute/self-match port names."""
        role = self.task['output']['role_id']
        conditions = self.task['conditions']
        nodes = plan['nodes'][:3]
        nodes[1]['params']['role_id'] = role
        nodes += [
            {'node_id': 'attr', 'block': 'attribute.clip', 'block_version': '0.1.0',
             'model': {'card_id': 'fixture:clip', 'revision': 'fixture-v1', 'runtime': 'fixture'},
             'params': {'role_id': role, 'conditions': deepcopy(conditions)}},
            {'node_id': 'match', 'block': 'match.parent', 'block_version': '0.1.0',
             'params': {'self_conditions': [c['condition_id'] for c in conditions],
                        'match': deepcopy(self.task['match'])}},
            {'node_id': 'out', 'block': 'output.matches', 'block_version': '0.1.0', 'params': {}},
        ]
        plan['nodes'] = nodes
        plan['edges'] = [{'from': {'node_id': a, 'port': ap}, 'to': {'node_id': b, 'port': bp}}
                         for a, ap, b, bp in [('src', 'frame', 'det', 'frame'),
                                             ('det', 'objects', 'dedup', 'objects'),
                                             ('src', 'frame', 'attr', 'frame'),
                                             ('dedup', 'objects', 'attr', 'objects'),
                                             ('attr', 'attributes', 'match', 'attributes'),
                                             ('dedup', 'objects', 'match', 'objects'),
                                             ('dedup', 'objects', 'out', 'objects'),
                                             ('match', 'predicates', 'out', 'predicates'),
                                             ('attr', 'attributes', 'out', 'attributes'),
                                             ('src', 'frame', 'out', 'frame')]]
        measured = self.case == 'attributes_measured'
        plan['quality'] = {
            'confirmed': False, 'basis': 'measured' if measured else 'none',
            'scope': _KO['text_004'],
            'metrics': {conditions[0]['condition_id'] + ':fixture': 0.87 if measured else 'unreliable(best 0.53)',
                        conditions[1]['condition_id'] + ':fixture': 0.95 if measured else 'unmeasured'},
        }

    def attribute_result(self, run):
        """A/B satisfy different conditions; C stays unknown, never a combined match."""
        template = next(i for i in self.data('runs.succeeded')['run']['result']['data']['items'] if i['kind'] == 'detection')
        conditions = self.task['conditions']
        measured = self.case == 'attributes_measured'
        items = []
        for index, truths in enumerate((('true', 'false'), ('false', 'true'), ('unknown', 'true'))):
            detection = deepcopy(template)
            ref = {'input_id': self.input_id, 'frame_index': 0, 'object_id': 'fixture-person-' + chr(65 + index)}
            detection.update(object_ref=ref, role_id=self.task['output']['role_id'], label='person')
            items.append(detection)
            observed = []
            for condition_index, condition in enumerate(conditions):
                truth = truths[condition_index]
                attribute = {'kind': 'attribute', 'condition_id': condition['condition_id'],
                             'object_ref': deepcopy(ref), 'attribute': condition['attribute'],
                             'value': 'fixture-' + chr(65 + index) + '-' + str(condition_index + 1),
                             'truth': truth, 'score': 0.91 if truth != 'unknown' else 0.2,
                             'score_kind': 'probability', 'threshold': 0.85,
                             'model_ref': {'card_id': 'fixture:clip-' + chr(65 + index),
                                           'revision': 'fixture-v1', 'runtime': 'fixture'}}
                if truth == 'unknown':
                    attribute.update(reason_code='attribute_low_confidence' if measured else 'attribute_unreliable',
                                     reason=_KO['text_005'])
                elif condition_index == 1 and not measured:
                    attribute.update(reason_code='unmeasured', reason=_KO['text_006'])
                observed.append({'condition_id': condition['condition_id'], 'value': truth,
                                 **{k: attribute[k] for k in ('reason', 'reason_code') if k in attribute}})
                items.append(attribute)
            predicate = {'kind': 'predicate', 'object_ref': deepcopy(ref),
                         'value': 'false' if 'false' in truths else 'unknown', 'condition_results': observed}
            if predicate['value'] == 'unknown':
                predicate.update(reason_code='attribute_low_confidence' if measured else 'attribute_unreliable',
                                 reason=_KO['text_007'])
            items.append(predicate)
        run['quality'] = deepcopy(self.plan['plan']['quality'])
        run['node_states'] = [{'node_id': n['node_id'], 'state': 'succeeded'} for n in self.plan['plan']['nodes']]
        run['result'] = {'complete': True,
                         'summary': _KO['text_008'],
                         'data': {'spec_version': 'efantas.data/v0', 'run_id': self.run_id, 'items': items},
                         'evidence_ids': [self.run_id + '.e1']}

    def dispatch(self, method, target, headers, raw):
        url = urlsplit(target)
        path = url.path
        body = {}
        multipart = 'multipart/form-data' in headers.get('Content-Type', '')
        if raw and not multipart:
            body = json.loads(raw)
        self.requests.append({'method': method, 'path': path, 'query': url.query,
                              'body': body, 'multipart': multipart})
        if path == '/api/home':
            return 200, {'cams': {}, 'backend': 'fixture', 'device': {}}
        if path == '/api/state':
            return 200, {'events': [], 'search': None, 'backend': 'fixture', 'search_generation': 0}
        if not path.startswith('/api/v1/'):
            return self.error('fixture_unavailable', 'This endpoint is outside the photo UI fixture.')
        if path == '/api/v1/capabilities':
            if self.old_server:
                return self.error('not_found', 'Synthetic old server without v1.')
            capabilities = self.data('capabilities')
            if self.async_command_kinds:
                commands = capabilities.setdefault('commands', {})
                commands.setdefault('async', {})['kinds'] = list(self.async_command_kinds)
            capabilities['attributes'] = deepcopy(ATTRIBUTE_VOCABULARY)
            if self.interpretation_capability is not None:
                capabilities['interpretation'] = deepcopy(self.interpretation_capability)
            return 200, self.envelope(capabilities)
        if path == '/api/v1/inputs' and method == 'POST':
            value = self.data('inputs.register_path')['input']
            if multipart:
                message = BytesParser(policy=default).parsebytes(
                    ('Content-Type: ' + headers['Content-Type'] + '\r\nMIME-Version: 1.0\r\n\r\n').encode() + raw)
                parts = list(message.iter_parts())
                file = next(part for part in parts if part.get_param('name', header='content-disposition') == 'file')
                uploaded = file.get_payload(decode=True)
                self.uploads.append(uploaded)
                value.update(origin='upload', name='fixture-photo.jpg', size_bytes=len(uploaded),
                             sha256=hashlib.sha256(uploaded).hexdigest())
            else:
                value.update(name='fixture-server-photo.jpg', origin='server_path')
            self.input = value
            return 201, self.envelope({'input': value})
        if path.startswith('/api/v1/inputs/') and self.input:
            return 200, self.envelope({'input': self.input})
        if path == '/api/v1/tasks' and method == 'POST':
            self.sequence += 1
            self.task_id = 'fixture-photo-task-' + str(self.sequence)
            if self.case == 'clarify':
                return 200, self.envelope(self.data('sample.tasks.interpret_clarify'))
            if self.case == 'quota':
                return 503, self.remap(self.responses['error.llm_quota_exhausted']['body'])
            if 'task_spec' in body:
                self.task = deepcopy(body['task_spec'])
                self.task_id = self.task['task_id']
                data = {'task': self.task, 'created': True, 'task_sha256': 'a' * 64}
            else:
                data = self.data('sample.tasks.interpret_people')
                data['task']['request'] = body['text']
                data['interpretation']['model'] = 'fixture-rules'
                data['interpretation']['summary'] = _KO['text_009']
                data['interpretation']['assumptions'] = [_KO['text_010']]
                data['interpretation']['profile'] = body.get('llm', 'auto')
                if self.case == 'fallback':
                    data['interpretation'].update(profile='local', model='fixture-local-model',
                                                  fallback={'from': 'external', 'reason': 'llm_quota_exhausted',
                                                            'message': _KO['text_011']})
                self.task = data['task']
            data['task_sha256'] = hashlib.sha256(json.dumps(self.task, ensure_ascii=False).encode()).hexdigest()
            return 201, self.envelope(data)
        if path == '/api/v1/plans' and method == 'POST':
            self.plan_id = 'fixture-photo-plan-' + str(self.sequence)
            self.plan = self.data('plans.plate_find_7' if self.case == 'plate' else 'plans.ready')
            self.plan['plan']['task_sha256'] = hashlib.sha256(json.dumps(self.task, ensure_ascii=False).encode()).hexdigest()
            self.plan['plan']['inputs'][0]['sha256'] = self.input['sha256']
            self.plan['plan']['quality']['scope'] = _KO['text_012']
            if self.case.startswith('attributes'):
                self.attribute_plan(self.plan['plan'])
            self.plan['plan_sha256'] = hashlib.sha256(json.dumps(self.plan['plan'], ensure_ascii=False).encode()).hexdigest()
            return 201, self.envelope(self.plan)
        if path == '/api/v1/runs' and method == 'POST':
            if body.get('expected_server_instance_id') != self.server_id:
                return self.error('server_instance_mismatch', 'fixture server id mismatch', 409)
            self.run_id = 'fixture-photo-run-' + str(self.sequence)
            self.run = self.data('runs.start')['run']
            self.run['command_id'] = body['command_id']
            self.run['plan_sha256'] = self.plan['plan_sha256']
            self.run['node_states'] = [{'node_id': n['node_id'], 'state': 'pending'} for n in self.plan['plan']['nodes']]
            self.run_reads = 0
            return 202, self.envelope({'run': self.run, 'duplicate': False})
        if path == '/api/v1/runs':
            return 200, self.envelope({'runs': [self.run] if self.run else []})
        if path == '/api/v1/runs/' + self.run_id + '/cancel':
            if body.get('expected_server_instance_id') != self.server_id:
                return 409, {'api_version': 'efantas.api/v0', 'server_instance_id': self.server_id,
                             'error': deepcopy(self.responses['runs.cancel_server_mismatch']['body']['error'])}
            self.run = self.data('runs.cancel')['run']
            self.finished = False
            return 202, self.envelope({'run': self.run, 'duplicate': False})
        if path == '/api/v1/runs/' + self.run_id:
            self.run_reads += 1
            if self.finished and self.run_reads >= 2:
                command = self.run['command_id']
                self.run = self.data('runs.plate_find_7' if self.case == 'plate' else 'runs.succeeded_zero')['run']
                self.run['command_id'] = command
                self.run['plan_sha256'] = self.plan['plan_sha256']
                self.run['result']['summary'] = _KO['text_013'] + self.run['result']['summary']
                if self.case.startswith('attributes'):
                    self.attribute_result(self.run)
            elif self.run.get('state') == 'queued':
                self.run['state'] = 'running'
            return 200, self.envelope({'run': self.run})
        if path.endswith('/events'):
            data = self.data('runs.events')
            if self.case.startswith('attributes') and self.plan:
                events = [{'at': '2026-10-08T11:00:16Z', 'type': 'state', 'state': state}
                          for state in ('queued', 'preparing', 'running')]
                for node in self.plan['plan']['nodes']:
                    for state in ('running', 'succeeded'):
                        events.append({'at': '2026-10-08T11:00:16Z', 'type': 'node',
                                       'node_id': node['node_id'], 'state': state,
                                       'info': {'source': 'synthetic-ui'}})
                events.append({'at': '2026-10-08T11:00:17Z', 'type': 'state', 'state': 'succeeded'})
                data = {'events': [dict(event, seq=index + 1) for index, event in enumerate(events)],
                        'last_seq': len(events)}
            after = int(parse_qs(url.query).get('after', ['0'])[0])
            data['events'] = [e for e in data['events'] if e['seq'] > after]
            return 200, self.envelope(data)
        if path.endswith('/evidence'):
            return 200, self.envelope(self.data('runs.evidence'))
        if path.startswith('/api/v1/evidence/'):
            return 200, self.jpeg
        if path.startswith('/api/v1/tasks/') and self.task:
            return 200, self.envelope({'task': self.task, 'task_sha256': hashlib.sha256(json.dumps(self.task, ensure_ascii=False).encode()).hexdigest()})
        if path.startswith('/api/v1/plans/') and self.plan:
            return 200, self.envelope(self.plan)
        return self.error('fixture_unavailable', 'No synthetic response exists for this request.')
