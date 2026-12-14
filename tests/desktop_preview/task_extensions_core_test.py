"""Native task extensions against synthetic HTTP, without capture or model execution."""
from __future__ import annotations
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "task_extensions_core_test.json").read_text(encoding="utf-8")
)

import copy
import json
import re
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from urllib.parse import urlsplit, parse_qs

from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.photo_tasks import PhotoTasks, make_task
from photo_tasks_test import response
from video_tasks_test import VideoFixture, VideoTasksTest


class ExtendedFixture(VideoFixture):
    def __init__(self):
        super().__init__()
        self.inputs = {self.input['input_id']: self.input}
        self.capabilities = copy.deepcopy(response('capabilities.stage5')['data'])
        # This fixture deliberately models the legacy session/quick routes.
        # Current receipt and region-preview contracts have their own suites.
        self.capabilities.pop('commands', None)
        self.capabilities.get('sessions', {}).pop('preview', None)
        self.capabilities['models'] = [{'block': 'detect', 'concepts': ['dog', 'person', 'car', 'anything']},
                                      {'block': 'detect.open', 'open_vocabulary': {'language': 'en', 'pattern': '^[a-z][a-z \\-]{0,40}$'}}]
        self.session = {'session_id': 'fixture_session', 'input_id': 'input_live', 'kind': 'screen', 'state': 'active',
                        'fps': 5., 'buffer_s': 15., 'frames': 3, 'buffered': 3, 'width': 640, 'height': 480,
                        'server_instance_id': self.server_id, 'label': _KO["text_0acb498587a4"]}
        self.live = {'input_id': 'input_live', 'kind': 'screen', 'session_id': 'fixture_session', 'origin': 'session',
                     'probe': {'decodable': True, 'width': 640, 'height': 480, 'fps': 5.}}
        self.inputs['input_live'] = self.live
        self.quick = {}
        self.drop_quick = False
        self.drop_session = False
        self.timeline_foreign = False
        self.progress_total = None
        self.evidence_limit = None

    def route(self, method, path, body):
        route, query = urlsplit(path).path, parse_qs(urlsplit(path).query)
        if route == '/api/v1/capabilities':
            return 200, copy.deepcopy(self.capabilities)
        if route == '/api/v1/inputs' and isinstance(body, dict) and ('from_input' in body or 'from_session' in body):
            if 'clip_s' in body:
                item = copy.deepcopy(self.input)
                item.update(input_id='input_clip', origin='session_clip', source={'session_id': body['from_session'], 'input_id': 'input_live'})
            else:
                item = {'input_id': 'input_capture', 'kind': 'image', 'origin': 'capture',
                        'probe': {'decodable': True, 'width': 640, 'height': 480},
                        'source': {'input_id': body.get('from_input', 'input_live'), 'session_id': body.get('from_session'),
                                   'frame_index': body.get('frame_index', 3), 'pts_s': body.get('pts_s', 1.)}}
            self.inputs[item['input_id']] = item
            return 201, {'input': item}
        if route == '/api/v1/inputs' and isinstance(body, bytes):
            # Inherited video-upload tests still exercise the real streaming
            # client. Only image uploads are reference fixtures in this layer.
            header = body.split(b'\r\n\r\n', 1)[0]
            if re.search(rb'filename="video\.(?:mp4|webm|mkv|avi|mov|ogv|m4v)"', header):
                return super().route(method, path, body)
            item = {'input_id': 'reference_fixture', 'kind': 'image', 'name': 'ref.png', 'origin': 'upload',
                    'probe': {'decodable': True, 'width': 640, 'height': 480}}
            self.inputs[item['input_id']] = item
            return 201, {'input': item}
        if route.startswith('/api/v1/inputs/') and not route.endswith('/quick_answers'):
            iid = route.rsplit('/', 1)[1]
            return 200, {'input': self.inputs.get(iid, self.input)}
        if route.endswith('/timeline'):
            rid = route.split('/')[-2]; run = self.runs[rid]
            tracks = []
            for det in run['result']['data']['items']:
                if det['kind'] != 'detection':
                    continue
                frame = det['frame_ref']; eid = next(e['evidence_id'] for e in self.evidence if e.get('object_ref') == det['object_ref'])
                tracks.append({'track_ref': det['track_ref'], 'object_id': det['object_ref']['object_id'], 'label': det['label'],
                               'match': None, 'counted': True, 'evidence_id': eid,
                               'segments': [{'start_s': 0., 'end_s': 4., 'pts_s': frame['pts_s'], 'frame_index': frame['frame_index'],
                                             'bbox': det['bbox'], 'evidence_id': eid}]})
            return 200, {'timeline': {'run_id': 'foreign' if self.timeline_foreign else rid, 'input_id': run['input_ids'][0],
                                     'session_id': rid, 'tracks': tracks, 'events': [], 'processed': {'complete': True, 'last_pts_s': 4., 'effective_fps': 5.}}}
        if route.endswith('/evidence'):
            offset = int(query.get('cursor', ['0'])[0]); limit = int(query.get('limit', ['100'])[0]); self.evidence_limit = limit
            return 200, {'evidence': copy.deepcopy(self.evidence[offset:offset+limit]), 'total': len(self.evidence),
                         'next_cursor': str(offset+limit) if offset+limit < len(self.evidence) else None}
        if route.endswith('/events'):
            rid = route.split('/')[-2]
            return 200, {'events': [{'seq': 2, 'type': 'progress', 'node_id': 'trk', 'input_id': self.runs[rid]['input_ids'][0],
                                    'session_id': rid, 'done': 1, 'total': self.progress_total, 'unit': 'samples', 'tracks': 1,
                                    'pts_s': .2, 'effective_fps': 5.}], 'last_seq': 2}
        if route == '/api/v1/sessions/sources':
            return 200, {'screen': {'available': True, 'modes': ['full','window','region'], 'windows': [], 'monitors': []},
                         'camera': {'available': False, 'devices': []}, 'limits': {'max_sessions': 2}}
        if route == '/api/v1/sessions' and method == 'POST':
            return (None, {}) if self.drop_session else (201, {'session': self.session})
        if route == '/api/v1/sessions':
            return 200, {'sessions': [self.session]}
        if route.endswith('/stop'):
            self.session = {**self.session, 'state': 'stopped'}
            return 200, {'session': self.session}
        if route.endswith('/frame.jpg'):
            return 200, self.jpeg
        if route.startswith('/api/v1/sessions/'):
            return 200, {'session': self.session}
        if route == '/api/v1/quick_answers/quote':
            return 200, {'available': True, 'input_id': body['input_id'], 'text': body['text'], 'server_instance_id': self.server_id,
                         'quote_id': 'b'*64, 'sends_external': True, 'estimate': {'cost_usd': .001}, 'note': _KO["text_278b61a6b093"],
                         'provider': 'synthetic', 'what_is_sent': _KO["text_7dec7618e943"]}
        if route == '/api/v1/quick_answers' and method == 'POST':
            job = {'quick_answer_id': 'quick_fixture', 'input_id': body['input_id'], 'text': body['text'], 'command_id': body['command_id'],
                   'quote_id': body['expected_quote_id'], 'server_instance_id': self.server_id, 'state': 'running', 'note': _KO["text_278b61a6b093"]}
            self.quick[job['quick_answer_id']] = job
            return (None, {}) if self.drop_quick else (202, {'quick_answer': job})
        if route.endswith('/quick_answers'):
            return 200, {'quick_answers': [{k: v for k,v in j.items() if k in ('quick_answer_id','state','text','answer')}
                                         for j in self.quick.values()]}
        if route.startswith('/api/v1/quick_answers/'):
            return 200, {'quick_answer': self.quick[route.rsplit('/',1)[1]]}
        return super().route(method, path, body)


class TaskExtensionsCoreTest(VideoTasksTest):
    # Inherit the QApplication/wait/prepare utilities but not duplicate the
    # old feature tests in this separate suite (loader below filters names).
    def setUp(self):
        self.fixture = ExtendedFixture()
        self.temporary = tempfile.TemporaryDirectory()
        self.client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='extensions-fixture', transport_available=True),
                                 self.temporary.name, allow_search=True)

    def test_reference_upload_preserves_input_and_options_are_explicit(self):
        self.connect(); self.client.state['input'] = self.fixture.input
        path = Path(self.temporary.name)/'reference.png'; path.write_bytes(b'synthetic image')
        self.client._upload_input(str(path), reference=True)
        self.wait(lambda: self.client.state['reference_input'] is not None and not self.client.busy)
        self.assertEqual(self.client.state['input'], self.fixture.input)
        self.assertEqual(self.client.state['task_options'], {})
        self.client.setTaskOptions('{"example":"reference_fixture#1,2,100,200"}')
        self.assertEqual(self.client.state['task_options']['example'], 'reference_fixture#1,2,100,200')
        self.client.submitText(_KO["text_a16120610d7c"])
        self.wait(lambda: not self.client.busy)
        posted = next(body for m,p,body in reversed(self.fixture.requests) if m=='POST' and p=='/api/v1/tasks')
        self.assertEqual(posted['example'], 'reference_fixture#1,2,100,200')
        self.client.clearReference(); self.assertIsNone(self.client.state['reference_input'])

    def test_unknown_reference_or_options_are_rejected_without_post(self):
        self.connect()
        # Capabilities also starts the initial run-list GET. Exclude that
        # connection setup before asserting no request of any kind is added.
        self.wait(lambda: not self.client._requests)
        before=len(self.fixture.requests)
        for options in ('{"example":"unknown"}', '{"python":"arbitrary"}', '{"selection":"run_fake:obj_fake"}'):
            self.client.setTaskOptions(options)
            self.assertEqual(self.client.state['error']['code'], 'task_options_invalid')
        self.assertEqual(len(self.fixture.requests), before)

    def test_video_appearance_attributes_plate_and_live_forms_keep_explicit_scope(self):
        self.connect(); caps=self.client.state['capabilities']
        for kind in ('video','camera','screen'):
            task=make_task('input_fixture',{'kind':'video','target':'dog','action':'count','scope':'appearances'},caps,input_kind=kind)
            self.assertEqual(task['inputs'][0]['kind'],kind); self.assertEqual(task['aggregate']['scope'],'appearances')
            plate=make_task('input_fixture',{'kind':'plate','action':'count','text':'7','scope':'appearances'},caps,input_kind=kind)
            self.assertEqual(plate['conditions'][0]['kind'],'text'); self.assertEqual(plate['aggregate']['scope'],'appearances')
        task=make_task('input_fixture',{'kind':'video','target':'dog','action':'track'},caps,input_kind='video')
        self.assertEqual(task['action'],'track'); self.assertNotIn('aggregate',task)
        with self.assertRaises(ValueError):
            make_task('input_fixture',{'kind':'video','target':'dog','scope':'frame'},caps,input_kind='video')

    def test_numbered_capture_form_and_source_restore_keep_selection(self):
        self.prepare(start=True); original=self.client.state['input']; run=self.client.state['run']; det=run['result']['data']['items'][0]
        selection=run['run_id']+':'+det['object_ref']['object_id']
        self.client.captureInput('{"pts_s":1.0}')
        self.wait(lambda: (self.client.state['input'] or {}).get('kind')=='image' and not self.client.busy)
        task=make_task('input_capture',{'kind':'objects','target':'anything','action':'find'},self.client.state['capabilities'])
        self.assertEqual(task['roles'][0]['concept'],'anything')
        self.client.setTaskOptions(json.dumps({'selection':selection}))
        self.client.useCapturedSource()
        self.wait(lambda:self.client.state['input']['input_id']==original['input_id'] and not self.client._requests)
        self.assertEqual(self.client.state['task_options']['selection'],selection)
        self.client.submitForm('{"kind":"video","target":"dog","action":"track"}')
        self.wait(lambda:not self.client.busy)
        self.assertEqual(self.client.state['task']['conditions'][0]['attribute'],'selected')

    def test_timeline_foreign_binding_is_rejected(self):
        self.fixture.timeline_foreign=True
        self.prepare(start=True)
        self.assertEqual(self.client.state['error']['code'],'invalid_response')
        self.assertIsNone(self.client.state['timeline']); self.assertEqual(self.client.state['evidence'],[])

    def test_progress_unknown_total_uses_server_sequence(self):
        self.prepare(start=True)
        progress=self.client.state['progress']; self.assertIsNone(progress['total']); self.assertEqual(progress['seq'],2)
        self.assertEqual(progress['done'],1); self.assertEqual(progress['session_id'],self.client.state['run']['run_id'])
        changed={**progress,'input_id':'foreign'}
        with self.assertRaises(ValueError): self.client._checked_progress(self.client.state['run'],changed)

    def test_evidence_page_is_bounded_and_more_is_explicit(self):
        self.prepare(start=True); run=self.client.state['run']; seed=self.fixture.evidence[0]
        self.fixture.evidence=[{**seed,'evidence_id':run['run_id']+'.page'+str(i),'uri':'/api/v1/evidence/'+run['run_id']+'.page'+str(i)} for i in range(205)]
        run['result']['evidence_ids']=[e['evidence_id']for e in self.fixture.evidence]
        self.client.state['evidence']=[]; self.client._evidence_page(run,self.client._epoch,None)
        self.wait(lambda:len(self.client.state['evidence'])==100 and not self.client._requests)
        self.assertEqual(self.fixture.evidence_limit,100); self.assertEqual(self.client.state['evidence_next_cursor'],'100')
        self.assertEqual(self.client.state['images'],{})
        self.client.loadMoreEvidence(); self.wait(lambda:len(self.client.state['evidence'])==200 and not self.client._requests)
        self.client.loadMoreEvidence(); self.wait(lambda:len(self.client.state['evidence'])==205 and not self.client._requests)
        self.assertIsNone(self.client.state['evidence_next_cursor'])

    def test_session_requires_consent_and_separate_stop_does_not_cancel_run(self):
        self.connect()
        self.wait(lambda: not self.client._requests)
        before=len(self.fixture.requests)
        self.client.startSession('{"kind":"screen","source":{"mode":"full"}}')
        self.assertEqual(self.client.state['error']['code'],'session_invalid'); self.assertEqual(len(self.fixture.requests),before)
        self.client.startSession('{"kind":"screen","source":{"mode":"full"},"consent":{"capture":true}}')
        self.wait(lambda:self.client.state['session'] is not None and not self.client.busy)
        self.client.state['sessions']=[copy.deepcopy(self.fixture.session)]
        self.assertIn(_KO["text_50ee4ea7c243"],self.client.blocker())
        self.client.loadSessionPreview(0.)
        self.wait(lambda:self.client.state['session_preview'] is not None)
        self.client.selectSessionInput(); self.wait(lambda:(self.client.state['input']or{}).get('kind')=='screen')
        self.client.stopSession(); self.wait(lambda:self.client.state['session']['state']=='stopped' and not self.client.busy)
        self.assertIsNone(self.client.state['session_preview'])
        self.assertEqual(self.client.state['sessions'][0]['state'],'stopped')
        self.client._remember_session({**self.fixture.session,'state':'active'})
        self.assertEqual(self.client.state['session']['state'],'stopped')
        self.assertFalse(any(path.endswith('/cancel')for _,path,_ in self.fixture.requests))

    def test_lost_session_start_never_replays_and_requires_list_selection(self):
        self.connect(); self.fixture.drop_session=True
        body='{"kind":"screen","source":{"mode":"full"},"consent":{"capture":true}}'
        self.client.startSession(body); self.wait(lambda:not self.client.busy)
        self.assertTrue(self.client.state['session_uncertain'])
        self.client.startSession(body)
        self.assertEqual(sum(m=='POST'and p=='/api/v1/sessions'for m,p,_ in self.fixture.requests),1)
        self.client.refreshSessions(); self.wait(lambda:bool(self.client.state['sessions']))
        self.client.selectSession('fixture_session'); self.wait(lambda:not self.client._requests)
        self.assertFalse(self.client.state['session_uncertain'])

    def test_session_capture_and_clip_have_bound_source(self):
        self.connect(); self.client.state['session']=self.fixture.session
        self.client.captureSession('{"seconds_ago":0,"reference":true}')
        self.wait(lambda:self.client.state['reference_input'] is not None and not self.client.busy)
        self.assertIsNone(self.client.state['input'])
        self.client.captureSession('{"clip_s":5}')
        self.wait(lambda:(self.client.state['input']or{}).get('input_id')=='input_clip' and not self.client.busy)
        self.assertEqual(self.client.state['input']['source']['session_id'],'fixture_session')

    def test_quick_answer_quote_has_no_external_start_and_requires_current_consent(self):
        self.connect(); self.client.state['input']=self.fixture.input
        self.client.quoteQuickAnswer('何匹いますか')
        self.wait(lambda:self.client.state['quick_quote'] is not None and not self.client.busy)
        self.assertEqual(self.fixture.quick,{})
        self.client.startQuickAnswer('{"consent":{"external_send":true},"expected_quote_id":"wrong"}')
        self.assertEqual(self.client.state['error']['code'],'quick_consent_required'); self.assertEqual(self.fixture.quick,{})
        self.client.startQuickAnswer(json.dumps({'consent':{'external_send':True},'expected_quote_id':'b'*64}))
        self.wait(lambda:self.client.state['quick_answer'] is not None and not self.client.busy)
        self.assertEqual(self.client.state['quick_answer']['note'],_KO["text_278b61a6b093"]); self.assertIsNone(self.client._command)

    def test_lost_quick_answer_recovers_by_get_without_resend(self):
        self.connect(); self.client.state['input']=self.fixture.input; self.fixture.drop_quick=True
        self.client.quoteQuickAnswer(_KO["text_5b5788a5de69"]); self.wait(lambda:self.client.state['quick_quote'] is not None and not self.client.busy)
        self.client.startQuickAnswer(json.dumps({'consent':{'external_send':True},'expected_quote_id':'b'*64}))
        self.wait(lambda:not self.client.busy)
        self.assertTrue(self.client.unresolved)
        self.client.refreshCapabilities(); self.wait(lambda:self.client.state['connection']=='ready' and not self.client._requests)
        self.client.resendCommand(); self.assertEqual(self.client.state['error']['code'],'quick_recovery_required')
        self.client.recoverQuickAnswerCommand(); self.wait(lambda:not self.client.unresolved)
        self.assertEqual(sum(m=='POST'and p=='/api/v1/quick_answers'for m,p,_ in self.fixture.requests),1)
        self.assertEqual(self.client.state['quick_answer']['command_id'],self.fixture.quick['quick_fixture']['command_id'])

    def test_quick_answer_quote_is_invalidated_by_input_change(self):
        self.connect(); self.client.state['input']=self.fixture.input
        self.client.quoteQuickAnswer(_KO["text_5b5788a5de69"]); self.wait(lambda:self.client.state['quick_quote']is not None and not self.client.busy)
        self.client.resetDraft()
        self.client.startQuickAnswer(json.dumps({'consent':{'external_send':True},'expected_quote_id':'b'*64}))
        self.assertEqual(self.client.state['error']['code'],'quick_consent_required'); self.assertEqual(self.fixture.quick,{})

    def test_active_quick_job_survives_changing_selected_input_until_server_finishes(self):
        self.connect(); self.client.state['input']=self.fixture.input
        self.client.quoteQuickAnswer(_KO["text_5b5788a5de69"]); self.wait(lambda:self.client.state['quick_quote']is not None and not self.client.busy)
        self.client.startQuickAnswer(json.dumps({'consent':{'external_send':True},'expected_quote_id':'b'*64}))
        self.wait(lambda:self.client.state['quick_answer']is not None and not self.client.busy)
        self.client.resetDraft()
        self.assertEqual(len(json.loads(self.client.getState())['quick_active']),1)
        self.assertIn(_KO["text_7cfc53d2e3d3"],self.client.blocker())
        self.fixture.quick['quick_fixture']['state']='succeeded'
        self.client.refresh(); self.wait(lambda:not json.loads(self.client.getState())['quick_active'])
        self.assertIsNone(self.client.state['quick_answer'])

    def test_identity_evidence_uses_app_rule_without_strict_query(self):
        self.prepare(start=True); run=self.client.state['run']
        run['result']['data']['items'].append({'kind':'attribute','attribute':'identity'})
        evidence=self.client.state['evidence'][0]
        self.client.loadEvidence(evidence['evidence_id']); self.wait(lambda:not self.client._requests)
        self.assertTrue(any(path==evidence['uri'] for _,path,_ in self.fixture.requests))
        self.assertFalse(any('face_safe=' in path for _,path,_ in self.fixture.requests))

    def test_additional_segment_evidence_requires_exact_timeline_track_and_time(self):
        self.prepare(start=True); run=self.client.state['run']; seed=self.client.state['evidence'][0]
        evidence={k:v for k,v in seed.items() if k!='object_ref'}
        evidence.update(evidence_id=run['run_id']+'.extra',uri='/api/v1/evidence/'+run['run_id']+'.extra',frame_index=77,pts_s=2.5)
        track=self.client.state['timeline']['tracks'][0]
        track['segments'].append({'start_s':2.,'end_s':3.,'frame_index':77,'pts_s':2.5,'bbox':evidence['bbox'],'evidence_id':evidence['evidence_id']})
        self.assertTrue(self.client._video_evidence_matches(run,evidence,self.client.state['timeline']))
        self.assertFalse(self.client._video_evidence_matches(run,{**evidence,'pts_s':2.6},self.client.state['timeline']))
        self.assertFalse(self.client._video_evidence_matches(run,evidence,None))


def load_tests(loader, tests, pattern):
    own=[name for name in TaskExtensionsCoreTest.__dict__ if name.startswith('test_')]
    return unittest.TestSuite(TaskExtensionsCoreTest(name) for name in own)

if __name__ == '__main__': unittest.main()
