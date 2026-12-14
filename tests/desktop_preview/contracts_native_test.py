"""Contracts: explicit forms, camera-node IDs and lost interpretation waits."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "contracts_native_test.json").read_text(encoding="utf-8")
)

import copy
import json
import threading
import unittest

import photo_tasks_test as previous
from deploy.desktop_preview import photo_tasks as photo


class FormLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_form_language_changes_only_the_description(self):
        self.addCleanup(photo._app_locale.set_language, 'ko')
        caps = {'inputs': {'kinds': ['image', 'video', 'camera', 'screen']},
                'models': [{'block': 'detect', 'concepts': ['person']}],
                'actions': {'count': {'scopes': ['frame', 'unique_tracks', 'appearances']}, 'track': {}},
                'reading': {'what': 'text', 'shapes': []},
                'attributes': copy.deepcopy(previous.ATTRIBUTE_CAPABILITY)}
        cases = [('image', {'kind': 'people'}),
                 ('image', {'kind': 'plate', 'text': '7', 'action': 'find'}),
                 ('image', {'kind': 'attributes', 'target': 'person', 'action': 'find',
                            'conditions': [{'attribute': 'headwear.type', 'operator': 'not_equals', 'value': 'hat'},
                                           {'attribute': 'top.color', 'operator': 'equals', 'value': 'black'}]}),
                 ('video', {'kind': 'video', 'target': 'person', 'scope': 'unique_tracks'}),
                 ('video', {'kind': 'video', 'target': 'person', 'scope': 'appearances'}),
                 ('camera', {'kind': 'people', 'scope': 'frame'}),
                 ('camera', {'kind': 'reading', 'scope': 'frame'}),
                 ('screen', {'kind': 'plate', 'text': '7', 'action': 'count', 'scope': 'appearances'})]
        for kind, form in cases:
            with self.subTest(kind=kind, form=form):
                photo._app_locale.set_language('ko'); ko = photo.make_task('fixture_input', form, caps, input_kind=kind)
                original = copy.deepcopy(ko)
                photo._app_locale.set_language('en'); en = photo.make_task('fixture_input', form, caps, input_kind=kind)
                self.assertNotRegex(en['request'], _KO["text_f0dae71f5626"])
                self.assertNotEqual(en['request'], ko['request'])
                self.assertEqual(ko, original)  # No translation of a loaded task.
                for task in (ko, en):
                    task.pop('task_id'); task.pop('request')
                self.assertEqual(ko, en)
                if form.get('scope') == 'appearances': self.assertIn('appearances', photo.make_task('fixture_input', form, caps, input_kind=kind)['request'])
                if kind == 'camera' and form.get('kind') == 'reading':
                    self.assertEqual(photo.make_task('fixture_input', form, caps, input_kind=kind)['request'], 'Read the visible text in the current frame.')

    def test_stream_identifiers_require_a_supported_fresh_list(self):
        caps = {'sessions': {'camera_streams': {'supported': True}}}
        row = {'source_id': 'stream:cam', 'name': 'cam', 'in_use': False}
        source = {'streams': {'available': True, 'items': [row]}}
        self.assertEqual(photo.camera_stream_items(caps, source), [row])
        self.assertEqual(photo.camera_stream_items({'sessions': {}}, source), [])
        self.assertEqual(photo.camera_stream_items(caps, {}), [])
        for replacement in [{'source_id': 'stream:../cam'}, {'in_use': 'false'}, {'name': 'other'}]:
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                photo.camera_stream_items(caps, {'streams': {'available': True, 'items': [{**row, **replacement}]}})
        with self.assertRaises(ValueError):
            photo.camera_stream_items(caps, {'streams': {'available': True, 'items': [row, row]}})


class NativeWaitAndStreamTest(unittest.TestCase):
    def fixture(self):
        previous.PhotoTasksTest.setUpClass()
        helper = previous.PhotoTasksTest('test_zero_is_success_and_execution_requires_explicit_confirm_start')
        helper.setUp(); self.addCleanup(helper.tearDown)
        helper.connect(); helper.client.registerServerPath('/server/photo.jpg')
        helper.wait(lambda: helper.client.state['input'] is not None)
        return helper

    def hold_interpretation(self, helper):
        original = helper.fixture.route; entered = threading.Event(); released = threading.Event()
        self.addCleanup(released.set)
        def delayed(method, path, body):
            if method == 'POST' and path == '/api/v1/tasks':
                entered.set(); released.wait(5)
            return original(method, path, body)
        helper.fixture.route = delayed
        helper.client.submitText('Count people in this photo'); helper.wait(entered.is_set)
        return released

    def test_transport_loss_clears_wait_and_rejects_late_reply_without_losing_draft(self):
        helper = self.fixture(); released = self.hold_interpretation(helper); client = helper.client
        original = copy.deepcopy(client.state['input'])
        client.api_client.transport_available = False
        client._language_connection_changed(json.dumps({'status': 'offline', 'reason': 'transport_error'}))
        self.assertEqual(client.state['phase'], 'request'); self.assertFalse(client.busy)
        self.assertIsNone(client.state['interpretation_started_at'])
        self.assertEqual(client.state['input'], original)
        self.assertEqual(client.state['request_text'], 'Count people in this photo')
        released.set(); helper.app.processEvents()
        from PySide6.QtTest import QTest
        QTest.qWait(80)
        self.assertIsNone(client.state['task']); self.assertIsNone(client.state['plan'])

    def test_missing_legacy_endpoint_does_not_cancel_a_healthy_v1_wait(self):
        helper = self.fixture(); self.hold_interpretation(helper); client = helper.client
        client._language_connection_changed(json.dumps({'status': 'offline', 'reason': 'unsupported_endpoint'}))
        self.assertEqual(client.state['phase'], 'interpreting'); self.assertTrue(client.busy)
        client.stopWaitingForInterpretation(); self.assertFalse(client.busy)

    def test_server_instance_change_cannot_leave_an_orphaned_wait(self):
        helper = self.fixture(); released = self.hold_interpretation(helper); client = helper.client
        helper.fixture.server_id = 'replacement_server'; client.refreshCapabilities()
        helper.wait(lambda: client.state['connection'] == 'error')
        self.assertNotEqual(client.state['phase'], 'interpreting')
        self.assertIsNone(client.state['interpretation_started_at']); self.assertFalse(client.busy)
        released.set(); helper.app.processEvents()
        self.assertIsNone(client.state['task'])

    def test_native_stream_start_requires_list_membership_not_in_use_and_explicit_consent(self):
        helper = self.fixture(); client = helper.client; calls = []
        client.state['capabilities']['sessions'] = {'kinds': ['camera'], 'camera_streams': {'supported': True}}
        client.state['session_sources'] = {'streams': {'available': True, 'items': [
            {'source_id': 'stream:cam', 'name': 'cam', 'in_use': False}]}}
        client._request = lambda method, path, callback, **kwargs: calls.append((method, path, kwargs))
        body = {'kind': 'camera', 'source': {'device': 'stream:cam'}, 'consent': {'capture': True}}
        for mutation in ['unsupported', 'busy', 'missing', 'no_consent']:
            with self.subTest(mutation=mutation):
                candidate = copy.deepcopy(body)
                client.state['capabilities']['sessions']['camera_streams']['supported'] = mutation != 'unsupported'
                client.state['session_sources']['streams']['items'][0]['in_use'] = mutation == 'busy'
                if mutation == 'missing': candidate['source']['device'] = 'stream:missing'
                if mutation == 'no_consent': candidate['consent'] = {'capture': False}
                client.startSession(json.dumps(candidate)); self.assertEqual(calls, [])
        client.state['session_sources']['streams']['items'][0]['in_use'] = False
        client.startSession(json.dumps(body))
        self.assertEqual(len(calls), 1); self.assertEqual(calls[0][:2], ('POST', '/api/v1/sessions'))
        self.assertEqual(calls[0][2]['body']['source'], {'device': 'stream:cam'})


if __name__ == '__main__':
    unittest.main()
