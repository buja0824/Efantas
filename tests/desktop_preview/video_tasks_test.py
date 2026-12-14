"""App video contract checks using fixed responses and isolated HTTP only."""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "video_tasks_test.json").read_text(encoding="utf-8")
)

import copy
import json
import re
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from deploy.desktop_preview.photo_tasks import PhotoTasks, make_task, MAX_VIDEO_UPLOAD_BYTES
from photo_tasks_test import Fixture, response


class VideoChildEvidenceTest(unittest.TestCase):
    """Video OCR emits an untracked plate child and a tracked parent vehicle."""

    @staticmethod
    def documents():
        frame = {'input_id': 'in_video_fixture', 'frame_index': 44, 'pts_s': 4.4, 'width': 960, 'height': 540}
        track = {'input_id': 'in_video_fixture', 'session_id': 'run_video_fixture', 'track_id': 't16'}
        parent_ref = {'input_id': 'in_video_fixture', 'frame_index': 44, 'object_id': 'car_t16'}
        child_ref = {'input_id': 'in_video_fixture', 'frame_index': 44, 'object_id': 'plate_t16'}
        parent = {'kind': 'detection', 'object_ref': parent_ref, 'frame_ref': frame,
                  'track_ref': track, 'role_id': 'car', 'label': 'car', 'bbox': [49, 288, 344, 458]}
        child = {'kind': 'detection', 'object_ref': child_ref, 'frame_ref': copy.deepcopy(frame),
                 'parent_ref': copy.deepcopy(parent_ref), 'role_id': 'plate', 'label': 'license_plate',
                 'bbox': [110, 415, 171, 437]}
        evidence = {'kind': 'crop', 'run_id': 'run_video_fixture', 'input_id': 'in_video_fixture',
                    'evidence_id': 'run_video_fixture.e33', 'frame_index': 44, 'pts_s': 4.4,
                    'frame_size': {'width': 960, 'height': 540}, 'bbox': copy.deepcopy(child['bbox']),
                    'object_ref': copy.deepcopy(child_ref), 'parent_ref': copy.deepcopy(parent_ref),
                    'track_ref': copy.deepcopy(track)}
        run = {'run_id': 'run_video_fixture', 'input_ids': ['in_video_fixture'],
               'result': {'data': {'items': [parent, child]}, 'evidence_ids': [evidence['evidence_id']]}}
        return run, evidence

    def test_plate_crop_is_bound_through_its_exact_same_frame_parent_track(self):
        run, evidence = self.documents()
        self.assertTrue(PhotoTasks._video_evidence_matches(run, evidence))
        # Existing directly tracked object crops remain valid as well.
        parent = run['result']['data']['items'][0]
        evidence.update(object_ref=copy.deepcopy(parent['object_ref']), bbox=copy.deepcopy(parent['bbox']))
        evidence.pop('parent_ref')
        self.assertTrue(PhotoTasks._video_evidence_matches(run, evidence))

    def test_plate_crop_can_use_a_different_observation_from_the_parent_representative(self):
        run, evidence = self.documents()
        parent, child = run['result']['data']['items']
        child['object_ref']['frame_index'] = child['frame_ref']['frame_index'] = evidence['frame_index'] = 71
        child['frame_ref']['pts_s'] = evidence['pts_s'] = 7.1
        evidence['object_ref'] = copy.deepcopy(child['object_ref'])
        self.assertNotEqual(parent['frame_ref'], child['frame_ref'])
        self.assertEqual(evidence['parent_ref'], parent['object_ref'])
        self.assertTrue(PhotoTasks._video_evidence_matches(run, evidence))

    def test_child_crop_rejects_changed_evidence_binding_and_non_crop_kinds(self):
        changes = [('kind', 'overlay'), ('kind', 'frame'), ('input_id', 'foreign_input'),
                   ('frame_index', 45), ('pts_s', 4.5), ('bbox', [111, 415, 171, 437]),
                   ('frame_size', {'width': 961, 'height': 540}), ('object_ref', None), ('parent_ref', None),
                   ('parent_ref', {'input_id': 'in_video_fixture', 'frame_index': 44, 'object_id': 'car_other'}),
                   ('track_ref', {'input_id': 'in_video_fixture', 'session_id': 'run_video_fixture', 'track_id': 'other'}),
                   ('track_ref', {'input_id': 'in_video_fixture', 'session_id': 'foreign_run', 'track_id': 't16'})]
        for key, value in changes:
            with self.subTest(key=key, value=value):
                run, evidence = self.documents()
                evidence[key] = value
                self.assertFalse(PhotoTasks._video_evidence_matches(run, evidence))

    def test_child_crop_requires_unique_detection_and_unique_direct_parent(self):
        for name in ('duplicate_child', 'duplicate_parent', 'missing_parent', 'non_detection_child',
                     'non_detection_parent', 'child_with_foreign_track', 'child_with_parent_track',
                     'tracked_child_omits_evidence_parent', 'parent_with_parent', 'wrong_parent_track'):
            with self.subTest(name=name):
                run, evidence = self.documents()
                rows = run['result']['data']['items']
                parent, child = rows
                if name == 'duplicate_child':
                    rows.append(copy.deepcopy(child))
                elif name == 'duplicate_parent':
                    duplicate = copy.deepcopy(parent)
                    duplicate['track_ref']['track_id'] = 'foreign_track'
                    rows.append(duplicate)
                elif name == 'missing_parent':
                    rows.remove(parent)
                    # Keep this a video result even though its true parent was removed.
                    rows.append({'kind': 'count', 'scope': 'unique_tracks'})
                elif name == 'non_detection_child':
                    child['kind'] = 'attribute'
                elif name == 'non_detection_parent':
                    parent['kind'] = 'attribute'
                elif name == 'child_with_foreign_track':
                    child['track_ref'] = {**parent['track_ref'], 'track_id': 'foreign_track'}
                elif name == 'child_with_parent_track':
                    child['track_ref'] = copy.deepcopy(parent['track_ref'])
                elif name == 'tracked_child_omits_evidence_parent':
                    child['track_ref'] = copy.deepcopy(parent['track_ref'])
                    evidence.pop('parent_ref')
                elif name == 'parent_with_parent':
                    parent['parent_ref'] = {'input_id': 'in_video_fixture', 'frame_index': 44, 'object_id': 'grandparent'}
                else:
                    parent['track_ref']['track_id'] = 'foreign_track'
                self.assertFalse(PhotoTasks._video_evidence_matches(run, evidence))

    def test_child_crop_validates_each_observation_and_its_own_frame_binding(self):
        for target, key, value in [('parent_frame', 'pts_s', float('nan')), ('parent_frame', 'width', 0),
                                   ('parent_frame', 'height', True), ('parent_frame', 'frame_index', 45),
                                   ('child_frame', 'pts_s', 4.5), ('child_frame', 'input_id', 'foreign_input'),
                                   ('child_object', 'frame_index', 45), ('child_parent', 'frame_index', 45)]:
            with self.subTest(target=target, key=key):
                run, evidence = self.documents()
                parent, child = run['result']['data']['items']
                ref = {'parent_frame': parent['frame_ref'], 'child_frame': child['frame_ref'],
                       'child_object': child['object_ref'], 'child_parent': child['parent_ref']}[target]
                ref[key] = value
                self.assertFalse(PhotoTasks._video_evidence_matches(run, evidence))

    def test_cross_frame_crop_still_rejects_foreign_objects_and_malformed_metadata(self):
        changes = [
            lambda p, c, e: e['parent_ref'].update(frame_index=71),
            lambda p, c, e: c['parent_ref'].update(object_id='car_other'),
            lambda p, c, e: e['track_ref'].update(track_id='other'),
            lambda p, c, e: c['frame_ref'].update(pts_s=4.4),
            lambda p, c, e: c['frame_ref'].update(width='960'),
            lambda p, c, e: c['frame_ref'].update(extra=True),
            lambda p, c, e: p['frame_ref'].update(pts_s=-1),
            lambda p, c, e: p['frame_ref'].update(frame_index=True),
            lambda p, c, e: c.update(frame_ref=None),
            lambda p, c, e: e.update(bbox=[0, 0, 9999, 9999]),
            lambda p, c, e: c.update(bbox=[0, 0, 9999, 9999]),
        ]
        for change in changes:
            with self.subTest(change=changes.index(change)):
                run, evidence = self.documents()
                parent, child = run['result']['data']['items']
                child['object_ref']['frame_index'] = child['frame_ref']['frame_index'] = evidence['frame_index'] = 71
                child['frame_ref']['pts_s'] = evidence['pts_s'] = 7.1
                evidence['object_ref'] = copy.deepcopy(child['object_ref'])
                change(parent, child, evidence)
                self.assertFalse(PhotoTasks._video_evidence_matches(run, evidence))


class VideoFixture(Fixture):
    def __init__(self):
        super().__init__()
        self.input = copy.deepcopy(response('inputs.register_video')['data']['input'])
        self.input['name'] = 'fixture.webm'
        self.evidence = []
        self.bad_track = False
        self.bad_input_kind = False
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(80, 60, QImage.Format.Format_RGB32)
        image.fill(0xff6688)
        image.save(buffer, 'JPEG')
        self.jpeg = bytes(buffer.data())

    def route(self, method, path, body):
        route = urlsplit(path).path
        if route == '/api/v1/capabilities':
            status, data = super().route(method, path, body)
            data['inputs'].update(kinds=['image', 'video'], extensions=['.jpg', '.png'],
                                  video={'extensions': ['.mp4', '.webm'], 'max_bytes': 8 * 1024 ** 3,
                                         'upload_max_bytes': MAX_VIDEO_UPLOAD_BYTES})
            data['models'] = [{'block': 'detect', 'concepts': ['dog', 'person', 'car']},
                              {'block': 'detect.open', 'open_vocabulary': {
                                  'language': 'en', 'pattern': '^[a-z][a-z \\-]{0,40}$'}}]
            return status, data
        if route == '/api/v1/tasks':
            task = copy.deepcopy(body.get('task_spec') or response('tasks.video_unique_tracks')['data']['task'])
            task['inputs'] = [{'input_id': self.input['input_id'], 'kind': 'image' if self.bad_input_kind else 'video'}]
            self.tasks[task['task_id']] = task
            return 201, {'task': task}
        if route == '/api/v1/plans' and 'plan_id' not in body:
            plan = copy.deepcopy(response('plans.video_unique_tracks')['data']['plan'])
            plan['task_id'] = body['task_id']
            plan['plan_id'] = 'plan_' + body['task_id']
            role = self.tasks[body['task_id']]['output']['role_id']
            plan['nodes'][1]['params']['role_id'] = role
            plan['nodes'][2]['params']['role_id'] = role
            self.plans[plan['plan_id']] = plan
            return 201, {'plan': plan, 'readiness': plan['readiness']}
        if route == '/api/v1/plans' and 'plan_id' in body:
            plan = copy.deepcopy(self.plans[body['plan_id']])
            plan['plan_revision'] += 1
            plan['nodes'][1]['params'].update({k: v for k, v in body['overrides'].items() if k in ('detector', 'score_min')})
            self.plans[plan['plan_id']] = plan
            return 201, {'plan': plan, 'readiness': plan['readiness']}
        if route == '/api/v1/runs' and method == 'POST':
            run = copy.deepcopy(response('runs.video_unique_tracks')['data']['run'])
            plan = self.plans[body['plan_id']]
            run.update(task_id=plan['task_id'], plan_id=plan['plan_id'], plan_revision=plan['plan_revision'],
                       command_id=body['command_id'], server_instance_id=self.server_id)
            for item in run['result']['data']['items']:
                item['role_id'] = plan['nodes'][1]['params']['role_id']
            self.runs[run['run_id']] = run
            self.evidence = copy.deepcopy(response('runs.video_evidence')['data']['evidence'])
            return 202, {'run': run}
        if route.endswith('/evidence'):
            rows = copy.deepcopy(self.evidence)
            if rows and self.bad_track:
                rows[0]['track_ref']['session_id'] = 'other_run'
            return 200, {'evidence': rows}
        if route.endswith('/timeline'):
            return 404, {'code': 'timeline_not_available', 'message': _KO["text_b54490b5d7f7"]}
        if route.startswith('/api/v1/evidence/'):
            return 200, self.jpeg
        return super().route(method, path, body)


class VideoTasksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.fixture = VideoFixture()
        self.temporary = tempfile.TemporaryDirectory()
        self.client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='video-fixture', transport_available=True),
                                 self.temporary.name, allow_search=True)

    def tearDown(self):
        self.client.close()
        self.app.processEvents()
        self.fixture.close()
        self.temporary.cleanup()

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('timeout: ' + self.client.getState())

    def connect(self):
        self.client.refresh()
        self.wait(lambda: self.client.state['capabilities'] is not None)

    def prepare(self, *, start=False):
        self.connect()
        self.client.registerInputPath('/remote/server/video.webm')
        self.wait(lambda: self.client.state['input'] is not None)
        self.client.submitForm(json.dumps({'kind': 'video', 'target': 'dog', 'action': 'count'}))
        self.wait(lambda: self.client.state['task'] is not None)
        self.client.confirmTask()
        self.wait(lambda: self.client.state['plan'] is not None)
        if start:
            self.client.startRun()
            self.wait(lambda: self.client.state['run'] is not None and not self.client._requests)

    def test_cross_frame_plate_page_and_explicit_image_load_leave_connection_ready(self):
        self.prepare(start=True)
        run = self.client.state['run']
        parent = next(row for row in run['result']['data']['items'] if row.get('kind') == 'detection')
        frame = {**parent['frame_ref'], 'frame_index': parent['frame_ref']['frame_index'] + 3,
                 'pts_s': parent['frame_ref']['pts_s'] + .3}
        ref = {'input_id': frame['input_id'], 'frame_index': frame['frame_index'], 'object_id': 'plate_fixture'}
        child = {**copy.deepcopy(parent), 'role_id': 'plate', 'label': 'license_plate', 'object_ref': ref,
                 'frame_ref': frame, 'parent_ref': copy.deepcopy(parent['object_ref'])}
        child.pop('track_ref')
        run['result']['data']['items'].append(child)
        evidence_id = run['run_id'] + '.plate'
        crop = {'spec_version': 'efantas.evidence/v0', 'evidence_id': evidence_id, 'run_id': run['run_id'],
                'input_id': frame['input_id'], 'frame_index': frame['frame_index'], 'pts_s': frame['pts_s'],
                'frame_size': {'width': frame['width'], 'height': frame['height']}, 'kind': 'crop',
                'uri': '/api/v1/evidence/' + evidence_id, 'bbox': copy.deepcopy(child['bbox']),
                'object_ref': copy.deepcopy(ref), 'parent_ref': copy.deepcopy(parent['object_ref']),
                'track_ref': copy.deepcopy(parent['track_ref'])}
        self.fixture.evidence.append(crop)
        run['result']['evidence_ids'].append(evidence_id)
        self.client._evidence_page(run, self.client._epoch, None)
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['connection'], 'ready')
        self.assertIsNone(self.client.state['error'])
        self.assertIn(crop, self.client.state['evidence'])
        self.assertNotIn(evidence_id, self.client.state['images'])
        self.client.loadEvidence(evidence_id)
        self.wait(lambda: not self.client._requests)
        self.assertTrue(self.client.state['images'][evidence_id].startswith('data:image/jpeg;base64,'))
        self.assertEqual(self.client.state['connection'], 'ready')

    def test_direct_video_form_uses_unique_tracks_and_rejects_image_conditions(self):
        self.connect()
        capabilities = self.client.state['capabilities']
        for noun in ('dog', 'person', 'german shepherd'):
            task = make_task('fixture_video', {'kind': 'video', 'target': noun, 'action': 'count'}, capabilities, input_kind='video')
            self.assertEqual(task['inputs'][0]['kind'], 'video')
            self.assertEqual(task['roles'][0]['concept'], noun)
            self.assertEqual(task['aggregate']['scope'], 'unique_tracks')
            self.assertEqual(task['conditions'], [])
        task = make_task('fixture_video', {'kind': 'video', 'target': 'dog', 'action': 'find'}, capabilities, input_kind='video')
        self.assertNotIn('aggregate', task)
        for form in ({'kind': 'video', 'target': _KO["text_a57ab05712bf"]},
                     {'kind': 'video', 'target': 'dog', 'conditions': []},
                     {'kind': 'video', 'target': 'dog', 'action': 'appearances'}):
            with self.assertRaises(ValueError):
                make_task('fixture_video', form, capabilities, input_kind='video')

    def test_server_path_does_not_need_to_exist_on_this_pc(self):
        self.connect()
        self.client.registerInputPath('/remote/device/not/on/this/pc.webm')
        self.wait(lambda: self.client.state['input'] is not None)
        self.assertEqual(self.client.state['input']['kind'], 'video')
        self.assertEqual(self.client.state['input']['probe']['duration_s'], 9.07)
        sent = next(body for method, path, body in self.fixture.requests if method == 'POST')
        self.assertEqual(sent, {'path': '/remote/device/not/on/this/pc.webm'})

    def test_picker_uses_advertised_formats_and_streams_safe_name_without_python_file_read(self):
        self.connect()
        video = Path(self.temporary.name) / 'private path.webm'
        video.write_bytes(b'video-fixture' * 8000)
        with patch('deploy.desktop_preview.photo_tasks.QFileDialog.getOpenFileName', return_value=(str(video), '')) as picker, \
                patch.object(Path, 'read_bytes', side_effect=AssertionError('must stream')), \
                patch.object(Path, 'open', side_effect=AssertionError('must stream')):
            self.client.chooseInput()
        self.wait(lambda: self.client.state['input'] is not None)
        self.assertIn('*.webm', picker.call_args.args[3])
        advertised = self.client.state['capabilities']['inputs']
        expected = set(advertised['extensions'] + advertised['video']['extensions'])
        # Derived fixtures advertise more formats than VideoFixture. Assert
        # the exact advertised set, including rejection of unadvertised ones.
        self.assertEqual(set(re.findall(r'\*([.][A-Za-z0-9]+)', picker.call_args.args[3])), expected)
        payload = next(body for method, path, body in self.fixture.requests if method == 'POST')
        self.assertIn(b'filename="video.webm"', payload)
        self.assertNotIn(str(video).encode(), payload)
        self.assertIn(b'video-fixture', payload)
        self.assertEqual(self.client.state['input_upload']['fraction'], 1)

    def test_video_upload_limit_guides_server_path_before_network_read(self):
        self.connect()
        video = Path(self.temporary.name) / 'too-large.mp4'
        with video.open('wb') as file:
            file.truncate(MAX_VIDEO_UPLOAD_BYTES + 1)
        before = sum(method == 'POST' for method, _, _ in self.fixture.requests)
        self.client._upload_input(video)
        self.assertIn(_KO["text_ee8fab6f752d"], self.client.state['error']['message'])
        self.assertEqual(sum(method == 'POST' for method, _, _ in self.fixture.requests), before)
        self.client.state['capabilities']['inputs']['video']['upload_max_bytes'] = 10
        small = Path(self.temporary.name) / 'over-server-limit.mp4'
        small.write_bytes(b'01234567890')
        self.client._upload_input(small)
        self.assertEqual(sum(method == 'POST' for method, _, _ in self.fixture.requests), before)

    def test_invalid_video_probe_and_input_kind_are_rejected(self):
        self.connect()
        for mutation in ({'fps': float('nan')}, {'fps': True}, {'frames': -1}, {'width': 0}, {'duration_s': -1}):
            item = copy.deepcopy(self.fixture.input)
            item['probe'].update(mutation)
            with self.assertRaises(ValueError):
                self.client._checked_input(item)
        self.client.registerInputPath('/remote/video.webm')
        self.wait(lambda: self.client.state['input'] is not None)
        self.fixture.bad_input_kind = True
        self.client.submitText(_KO["text_4d98e5d74349"])
        self.wait(lambda: self.client.state['error'] is not None)
        self.assertIsNone(self.client.state['task'])
        self.assertEqual(self.client.state['error']['code'], 'invalid_response')

    def test_video_plan_edits_keep_track_detector_and_use_detector_defaults(self):
        self.prepare()
        self.client.editPlan('{"detector":"open"}')
        self.wait(lambda: not self.client.busy)
        sent = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST')
        self.assertEqual(sent['overrides']['score_min'], .3)
        self.assertNotIn('verifier', sent['overrides'])
        self.assertFalse(json.loads(self.client.getState())['plan_confirmed'])
        self.client.editPlan('{"score_min":0.65}')
        self.wait(lambda: not self.client.busy)
        sent = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST')
        self.assertEqual(sent['overrides']['detector'], 'open')
        self.assertEqual(sent['overrides']['score_min'], .65)
        self.client.editPlan('{"detector":"coco"}')
        self.wait(lambda: not self.client.busy)
        sent = next(body for method, path, body in reversed(self.fixture.requests) if method == 'POST')
        self.assertEqual(sent['overrides']['score_min'], .5)

    def test_video_run_history_and_exact_track_evidence_are_supported_with_bounded_images(self):
        self.prepare(start=True)
        run = self.client.state['run']
        self.assertEqual(run['result']['data']['items'][-1]['scope'], 'unique_tracks')
        self.assertEqual(len(self.client.state['evidence']), 20)
        self.assertEqual(self.client.state['images'], {})
        self.assertFalse(any(path.startswith('/api/v1/evidence/') for _, path, _ in self.fixture.requests))
        for item in self.client.state['evidence'][:10]:
            self.client.loadEvidence(item['evidence_id'])
            self.wait(lambda: not self.client._requests)
        self.assertEqual(len(self.client.state['images']), 6)
        self.client.refresh()
        self.wait(lambda: bool(self.client.state['runs']))
        self.client.selectRun(run['run_id'])
        self.wait(lambda: self.client.state['input'] is not None and self.client.state['task'] is not None
                  and self.client.state['plan'] is not None and not self.client._requests)
        self.assertEqual(self.client.state['input']['kind'], 'video')
        self.assertFalse(json.loads(self.client.getState())['plan_confirmed'])

    def test_foreign_track_session_frame_box_and_count_refs_cannot_load_evidence(self):
        self.prepare(start=True)
        item = self.client.state['evidence'][0]
        run = self.client.state['run']
        for field, value in (('pts_s', 99), ('bbox', [1, 2, 3, 4]), ('frame_index', 999),
                             ('track_ref', {**item['track_ref'], 'session_id': 'other'})):
            changed = copy.deepcopy(item)
            changed[field] = value
            self.assertFalse(self.client._video_evidence_matches(run, changed))
        for field in ('session_id', 'input_id'):
            changed_run = copy.deepcopy(run)
            changed_run['result']['data']['items'][0]['track_ref'][field] = 'foreign'
            with self.assertRaises(ValueError):
                self.client._checked_video_result(changed_run)
        changed_run = copy.deepcopy(run)
        changed_run['result']['data']['items'][-1]['track_refs'][0]['session_id'] = 'foreign'
        with self.assertRaises(ValueError):
            self.client._checked_video_result(changed_run)

    def test_identity_video_improvement_is_blocked_before_network(self):
        self.prepare(start=True)
        self.client.state['run']['result']['data']['items'].append({'kind': 'attribute', 'attribute': 'identity'})
        before = len(self.fixture.requests)
        self.client.getImprovementOptions(self.client.state['run']['run_id'])
        self.assertEqual(self.client.state['error']['code'], 'improvement_unavailable')
        self.assertEqual(len(self.fixture.requests), before)


if __name__ == '__main__':
    unittest.main()
