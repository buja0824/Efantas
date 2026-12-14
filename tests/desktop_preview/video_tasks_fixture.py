"""Isolated video HTTP fixture using recorded API shapes, without inference.

The uploaded bytes are a synthetic marker, not a playable video. Metadata,
tracks and images are invented UI test data. No backend modules, model, API key,
device or external service is imported or contacted.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'video_tasks_fixture.json').read_text(encoding='utf-8'))


from copy import deepcopy
from email.parser import BytesParser
from email.policy import default
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

from photo_tasks_fixture import PhotoFixture


VIDEO_BYTES = b'EFANTAS SYNTHETIC VIDEO UPLOAD / NO DECODE OR INFERENCE\n' * 6000


class VideoFixture(PhotoFixture):
    def __init__(self, jpeg):
        super().__init__(jpeg)
        self.server_id = 'fixture-video-server'
        self.input_id = 'fixture-video-input'
        self.task_id = 'fixture-video-task'
        self.plan_id = 'fixture-video-plan'
        self.run_id = 'fixture-video-run'
        self.case = 'video'
        self.cancel_final = False
        self.events = []

    def remap(self, value, key=''):
        if isinstance(value, dict):
            return {k: self.remap(v, k) for k, v in value.items()}
        if isinstance(value, list):
            if key == 'input_ids':
                return [self.input_id]
            return [self.remap(v, 'evidence_id' if key == 'evidence_ids' else key) for v in value]
        if key == 'session_id':
            return self.run_id
        if key == 'evidence_id':
            return self.run_id + '.' + value.rsplit('.', 1)[-1]
        if key == 'uri' and isinstance(value, str) and value.startswith('/api/v1/evidence/'):
            return '/api/v1/evidence/' + self.run_id + '.' + value.rsplit('.', 1)[-1]
        if key == 'card_id':
            return 'fixture:video-detector'
        if key == 'revision':
            return 'synthetic-v1'
        if key == 'runtime':
            return 'synthetic'
        return super().remap(value, key)

    def _hash(self, value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()

    def _request(self, method, url, body, multipart=False):
        self.requests.append({'method': method, 'path': url.path, 'query': url.query,
                              'body': deepcopy(body), 'multipart': multipart})

    def _task(self, text):
        task = self.data('tasks.video_unique_tracks')['task']
        task.update(request=text, roles=[{'role_id': 'target', 'concept': 'dog'}])
        task['aggregate']['of'] = 'target'
        task['output']['role_id'] = 'target'
        if self.case == 'appearances':
            task['aggregate']['scope'] = 'appearances'
        if self.case == 'conditions':
            task['conditions'] = [{'condition_id': 'brown', 'kind': 'attribute',
                                   'role_id': 'target', 'attribute': 'color',
                                   'operator': 'equals', 'value': 'brown'}]
            task['match'] = {'semantics': 'strict', 'expr': {'op': 'condition', 'condition_id': 'brown'}}
        return task

    def _result(self):
        result = self.data('runs.video_unique_tracks')['run']['result']
        detections = [x for x in result['data']['items'] if x['kind'] == 'detection'][:2]
        evidence = []
        for index, detection in enumerate(detections):
            detection.update(role_id='target', bbox=[30 + index * 200, 20, 160 + index * 200, 280])
            detection['frame_ref'].update(width=640, height=360)
            evidence.append({'spec_version': 'efantas.evidence/v0',
                             'evidence_id': self.run_id + '.e' + str(index + 2),
                             'run_id': self.run_id, 'input_id': self.input_id,
                             'frame_index': detection['frame_ref']['frame_index'],
                             'pts_s': detection['frame_ref']['pts_s'],
                             'frame_size': {'width': 640, 'height': 360},
                             'kind': 'overlay', 'bbox': deepcopy(detection['bbox']),
                             'object_ref': deepcopy(detection['object_ref']),
                             'track_ref': deepcopy(detection['track_ref']),
                             'uri': '/api/v1/evidence/' + self.run_id + '.e' + str(index + 2)})
        count = {'kind': 'count', 'role_id': 'target', 'scope': 'unique_tracks',
                 'value': len(detections), 'complete': True, 'input_id': self.input_id,
                 'session_id': self.run_id, 'track_refs': [deepcopy(d['track_ref']) for d in detections],
                 'evidence_ids': [e['evidence_id'] for e in evidence]}
        result.update(summary=_KO['text_001'],
                      data={'spec_version': 'efantas.data/v0', 'run_id': self.run_id,
                            'items': [*detections, count]}, evidence_ids=count['evidence_ids'])
        self.evidence = evidence
        return result

    def dispatch(self, method, target, headers, raw):
        url = urlsplit(target)
        path = url.path
        multipart = 'multipart/form-data' in headers.get('Content-Type', '')
        body = json.loads(raw) if raw and not multipart else {}
        if not path.startswith('/api/v1/'):
            return super().dispatch(method, target, headers, raw)
        self._request(method, url, body, multipart)
        if path == '/api/v1/capabilities':
            capabilities = self.data('capabilities')
            capabilities.update(inputs={'kinds': ['image', 'video'],
                                        'extensions': ['.jpg', '.jpeg', '.png', '.bmp', '.webp'],
                                        'max_bytes': 50 * 1024 ** 2,
                                        'video': {'extensions': ['.mp4', '.webm', '.mkv', '.avi', '.mov', '.ogv', '.m4v'],
                                                  'max_bytes': 8 * 1024 ** 3, 'upload_max_bytes': 512 * 1024 ** 2,
                                                  'note': _KO['text_002']},
                                        'registration': ['server_path', 'upload']},
                                interpretation=deepcopy(self.interpretation_capability),
                                plan_edits={'allowed': {'detector': {'values': ['coco', 'open']},
                                                       'score_min': {'min': .1, 'max': .9, 'defaults': {'coco': .5, 'open': .3}},
                                                       'verifier': {'values': [True, False]}}})
            capabilities['models'] = [{'card_id': 'fixture:video-detector', 'block': 'detect',
                                       'available': True, 'concepts': ['dog', 'person']},
                                      {'card_id': 'fixture:video-open', 'block': 'detect.open',
                                       'available': True, 'concepts': [],
                                       'open_vocabulary': {'language': 'en', 'pattern': '^[a-z][a-z \\-]{0,40}$'}}]
            capabilities['actions']['count']['scopes'] = ['frame', 'unique_tracks']
            return 200, self.envelope(capabilities)
        if path == '/api/v1/inputs' and method == 'POST':
            self.input = self.data('inputs.register_video')['input']
            self.input.update(name='synthetic-video.webm', probe={'decodable': True, 'width': 640, 'height': 360,
                                                                'fps': 30.0, 'frames': 272, 'duration_s': 9.07})
            if multipart:
                message = BytesParser(policy=default).parsebytes(
                    ('Content-Type: ' + headers['Content-Type'] + '\r\nMIME-Version: 1.0\r\n\r\n').encode() + raw)
                part = next(p for p in message.iter_parts() if p.get_param('name', header='content-disposition') == 'file')
                uploaded = part.get_payload(decode=True)
                self.uploads.append(uploaded)
                self.input.update(origin='upload', size_bytes=len(uploaded), sha256=hashlib.sha256(uploaded).hexdigest())
            return 201, self.envelope({'input': self.input})
        if path.startswith('/api/v1/inputs/') and self.input:
            return 200, self.envelope({'input': deepcopy(self.input)})
        if path == '/api/v1/tasks' and method == 'POST':
            self.sequence += 1
            self.task_id = 'fixture-video-task-' + str(self.sequence)
            self.task = deepcopy(body['task_spec']) if 'task_spec' in body else self._task(body['text'])
            self.task_id = self.task['task_id']
            data = {'task': self.task, 'created': True, 'task_sha256': self._hash(self.task)}
            if 'text' in body:
                data['interpretation'] = {'profile': body.get('llm', 'auto'), 'model': 'synthetic-rules',
                                          'summary': _KO['text_003'], 'assumptions': [_KO['text_004']]}
            return 201, self.envelope(data)
        if path == '/api/v1/plans' and method == 'POST':
            if self.case in ('appearances', 'conditions'):
                code = 'scope_not_supported' if self.case == 'appearances' else 'condition_not_supported'
                message = _KO['text_005'] if self.case == 'appearances' else _KO['text_006']
                return 200, self.envelope({'task_id': self.task_id, 'plan': None, 'plan_sha256': None,
                                          'readiness': {'state': 'unsupported', 'reasons': [{'code': code, 'message': message}],
                                                        'alternatives': [_KO['text_007']]}})
            if body.get('plan_id'):
                assert body['expected_server_instance_id'] == self.server_id
                assert body['expected_base_revision'] == self.plan['plan']['plan_revision']
                overrides = body['overrides']
                assert 'verifier' not in overrides, 'Video has no verifier block.'
                self.plan['plan']['plan_revision'] += 1
                track = next(n for n in self.plan['plan']['nodes'] if n['block'] == 'track.video')
                track['params'].update(overrides)
                if overrides.get('detector') == 'open':
                    track['params'].pop('classes', None)
                    track['params']['queries'] = ['dog']
                elif overrides.get('detector') == 'coco':
                    track['params'].pop('queries', None)
                    track['params']['classes'] = ['dog']
                self.plan['applied_overrides'] = deepcopy(overrides)
            else:
                self.plan_id = 'fixture-video-plan-' + str(self.sequence)
                self.plan = self.data('plans.video_unique_tracks')
                self.plan['plan']['task_sha256'] = self._hash(self.task)
                self.plan['plan']['inputs'][0]['sha256'] = self.input['sha256']
                self.plan['plan']['quality']['scope'] = _KO['text_008']
                for node in self.plan['plan']['nodes']:
                    if 'role_id' in node['params']:
                        node['params']['role_id'] = 'target'
            self.plan['plan_sha256'] = self._hash(self.plan['plan'])
            return 201, self.envelope(deepcopy(self.plan))
        if path == '/api/v1/runs' and method == 'POST':
            assert body['expected_server_instance_id'] == self.server_id
            assert body['expected_plan_revision'] == self.plan['plan']['plan_revision']
            self.run_id = 'fixture-video-run-' + str(self.sequence)
            self.run = self.data('runs.video_unique_tracks')['run']
            self.run.update(state='queued', command_id=body['command_id'],
                            plan_revision=self.plan['plan']['plan_revision'], plan_sha256=self.plan['plan_sha256'],
                            node_states=[{'node_id': n['node_id'], 'state': 'pending'} for n in self.plan['plan']['nodes']])
            self.run.pop('finished_at', None)
            self.run.pop('result', None)
            self.run_reads = 0
            return 202, self.envelope({'run': deepcopy(self.run), 'duplicate': False})
        if path == '/api/v1/runs':
            return 200, self.envelope({'runs': [deepcopy(self.run)] if self.run else []})
        if path == '/api/v1/runs/' + self.run_id + '/cancel' and method == 'POST':
            assert body['expected_server_instance_id'] == self.server_id
            self.run['state'] = 'cancelling'
            return 202, self.envelope({'run': deepcopy(self.run), 'duplicate': False})
        if path == '/api/v1/runs/' + self.run_id:
            self.run_reads += 1
            if self.run['state'] == 'cancelling' and self.cancel_final:
                self.run.update(state='cancelled', finished_at='2026-10-09T12:00:20Z')
            elif self.run['state'] != 'cancelling' and self.run['state'] != 'cancelled':
                if self.finished and self.run_reads >= 2:
                    self.run.update(state='succeeded', result=self._result(), finished_at='2026-10-09T12:00:20Z',
                                    node_states=[{'node_id': n['node_id'], 'state': 'succeeded'} for n in self.plan['plan']['nodes']])
                else:
                    self.run.update(state='running', node_states=[{'node_id': n['node_id'], 'state': 'running' if n['node_id'] == 'trk' else 'succeeded' if n['node_id'] == 'src' else 'pending'} for n in self.plan['plan']['nodes']])
            return 200, self.envelope({'run': deepcopy(self.run)})
        if path.endswith('/events'):
            events = [{'seq': 1, 'at': '2026-10-09T12:00:00Z', 'type': 'node', 'node_id': 'src',
                       'state': 'succeeded', 'info': {'effective_fps': 5.0, 'frames': 272, 'duration_s': 9.07}},
                      {'seq': 2, 'at': '2026-10-09T12:00:01Z', 'type': 'node', 'node_id': 'trk', 'state': 'running'}]
            if self.run['state'] == 'succeeded':
                events.append({'seq': 3, 'at': '2026-10-09T12:00:20Z', 'type': 'node', 'node_id': 'trk',
                               'state': 'succeeded', 'info': {'sampled': 46, 'frames_read': 272, 'tracks': 2}})
            after = int(parse_qs(url.query).get('after', ['0'])[0])
            return 200, self.envelope({'events': [e for e in events if e['seq'] > after], 'last_seq': events[-1]['seq']})
        if path.endswith('/timeline'):
            return 404, {'api_version': 'efantas.api/v0', 'server_instance_id': self.server_id,
                         'error': {'code': 'timeline_not_available', 'message': _KO['text_009']}}
        if path.endswith('/evidence'):
            return 200, self.envelope({'evidence': deepcopy(self.evidence) if self.run and self.run['state'] == 'succeeded' else []})
        if path.startswith('/api/v1/evidence/'):
            assert any(e['uri'] == path for e in self.evidence)
            return 200, self.jpeg
        if path.startswith('/api/v1/tasks/'):
            return 200, self.envelope({'task': self.task, 'task_sha256': self._hash(self.task)})
        if path.startswith('/api/v1/plans/'):
            return 200, self.envelope(deepcopy(self.plan))
        return self.error('fixture_unavailable', 'No synthetic video response exists for this request.')
