"""App forms for live-frame counting, reading and complete condition matching."""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "photo_tasks_live_forms_test.json").read_text(encoding="utf-8")
)

import copy
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from deploy.desktop_preview.photo_tasks import make_task, PhotoTasks


CAPABILITIES = {
    'inputs': {'kinds': ['image', 'video', 'camera', 'screen']},
    'models': [{'block': 'detect', 'concepts': ['person']}],
    'actions': {'count': {'scopes': ['frame', 'unique_tracks', 'appearances']}},
    'reading': {'what': _KO["text_5d2975ec6729"], 'shapes': ['roles [text]']},
    'attributes': {'targets': {'person': {'headwear.type': ['beanie'],
                                         'headwear.color': ['red'],
                                         'outerwear.material': ['leather'],
                                         'outerwear.color': ['black']}},
                   'operators': ['equals', 'not_equals']},
}


def references(expr):
    if expr['op'] == 'condition':
        return [expr['condition_id']]
    if expr['op'] == 'not':
        return references(expr['arg'])
    return [cid for arg in expr['args'] for cid in references(arg)]


class LiveFrameFormTest(unittest.TestCase):
    def test_live_camera_and_screen_explicit_frame_count(self):
        for input_kind in ('camera', 'screen'):
            for form in ({'kind': 'video', 'target': 'person', 'action': 'count', 'scope': 'frame'},
                         {'kind': 'people', 'scope': 'frame'},
                         {'kind': 'plate', 'text': '7', 'action': 'count', 'scope': 'frame'}):
                task = make_task('in_live', form, CAPABILITIES, input_kind=input_kind)
                self.assertEqual(task['inputs'], [{'input_id': 'in_live', 'kind': input_kind}])
                self.assertEqual(task['aggregate']['scope'], 'frame')
                self.assertNotIn(_KO["text_2a9d70b212b4"], task['request'])
                self.assertIn(_KO["text_d568a4b56c42"], task['request'])

    def test_frame_scope_cannot_be_invented_for_stored_video_or_old_server(self):
        form = {'kind': 'video', 'target': 'person', 'action': 'count', 'scope': 'frame'}
        with self.assertRaises(ValueError):
            make_task('in_video', form, CAPABILITIES, input_kind='video')
        caps = copy.deepcopy(CAPABILITIES)
        caps['actions']['count']['scopes'].remove('frame')
        with self.assertRaises(ValueError):
            make_task('in_camera', form, caps, input_kind='camera')

    def test_camera_only_server_does_not_need_stored_video_capability(self):
        caps = copy.deepcopy(CAPABILITIES)
        caps['inputs']['kinds'] = ['camera']
        task = make_task('in_camera', {'kind': 'video', 'target': 'person', 'action': 'count', 'scope': 'frame'}, caps, input_kind='camera')
        self.assertEqual(task['aggregate']['scope'], 'frame')

    def test_reading_is_explicit_and_keeps_text_as_output_role(self):
        for input_kind in ('image', 'camera', 'screen'):
            task = make_task('in_read', {'kind': 'reading', **({'scope': 'frame'} if input_kind != 'image' else {})}, CAPABILITIES, input_kind=input_kind)
            self.assertEqual(task['action'], 'find')
            self.assertEqual(task['roles'], [{'role_id': 'text', 'concept': 'text'}])
            self.assertEqual(task['output']['role_id'], 'text')
            self.assertEqual(task['inputs'][0]['kind'], input_kind)
            self.assertFalse(task['conditions'])
        for input_kind in ('image', 'video'):
            with self.assertRaises(ValueError):
                make_task('in_read', {'kind': 'reading'}, {}, input_kind=input_kind)
        with self.assertRaises(ValueError):
            make_task('in_video', {'kind': 'reading'}, CAPABILITIES, input_kind='video')
        with self.assertRaises(ValueError):
            make_task('in_camera', {'kind': 'reading', 'scope': 'appearances'}, CAPABILITIES, input_kind='camera')

    def test_all_four_outfit_conditions_are_in_strict_match_for_all_inputs(self):
        form = {'kind': 'attributes', 'target': 'person', 'action': 'count', 'conditions': [
            {'attribute': attribute, 'operator': 'equals', 'value': value}
            for attribute, value in [('headwear.type', 'beanie'), ('headwear.color', 'red'),
                                     ('outerwear.material', 'leather'), ('outerwear.color', 'black')]]}
        for input_kind in ('image', 'video', 'camera', 'screen'):
            task = make_task('in_outfit', {**form, **({'scope': 'frame'} if input_kind in ('camera', 'screen') else {})}, CAPABILITIES, input_kind=input_kind)
            self.assertEqual(references(task['match']['expr']), [condition['condition_id'] for condition in task['conditions']])
            self.assertEqual(len(task['conditions']), 4)
            self.assertEqual(task['match']['semantics'], 'strict')

    def test_plate_and_reference_conditions_are_used_in_the_match_expression(self):
        for task in (make_task('in_plate', {'kind': 'plate', 'text': '7'}, CAPABILITIES),
                     make_task('in_attr', {'kind': 'attributes', 'target': 'person', 'action': 'find',
                               'conditions': [{'attribute': 'headwear.type', 'operator': 'equals', 'value': 'beanie'}]}, CAPABILITIES)):
            owner = SimpleNamespace(state={'capabilities': {'special_conditions': {'example': {}}},
                                           'reference_input': {'input_id': 'in_reference'}})
            PhotoTasks._task_references(owner, task, {'example': 'in_reference'})
            self.assertEqual(set(references(task['match']['expr'])), {condition['condition_id'] for condition in task['conditions']})

    def test_live_input_can_keep_two_unknown_dimensions_without_inventing_a_size(self):
        owner = SimpleNamespace(state={'capabilities': CAPABILITIES})
        for kind in ('camera', 'screen'):
            item = {'input_id': 'in_live', 'session_id': 'session_live', 'kind': kind,
                    'probe': {'decodable': True, 'width': None, 'height': None, 'fps': 5}}
            self.assertIs(PhotoTasks._checked_input(owner, item), item)
            self.assertIsNone(item['probe']['width'])
            self.assertIsNone(item['probe']['height'])
            for width, height in ((None, 720), (1280, None), (0, 0), (-1, 720), ('1280', 720)):
                with self.assertRaises(ValueError):
                    PhotoTasks._checked_input(owner, {**item, 'probe': {**item['probe'], 'width': width, 'height': height}})
        with self.assertRaises(ValueError):
            PhotoTasks._checked_input(owner, {'input_id': 'in_photo', 'kind': 'image', 'probe': {'decodable': True, 'width': None, 'height': None}})


if __name__ == '__main__':
    unittest.main()
