"""Cancel only the app's interpretation wait; late replies never approve a task."""
import copy
import json
import threading
import unittest

import photo_tasks_test as previous
import model_format_native_test as model_tests


class AnalysisWaitTest(unittest.TestCase):
    def fixture(self):
        previous.PhotoTasksTest.setUpClass()
        helper = previous.PhotoTasksTest('test_zero_is_success_and_execution_requires_explicit_confirm_start')
        helper.setUp(); self.addCleanup(helper.tearDown)
        helper.connect(); helper.client.registerServerPath('/server/photo.jpg')
        helper.wait(lambda: helper.client.state['input'] is not None)
        return helper

    def test_cancel_wait_keeps_input_and_request_and_discards_late_reply(self):
        helper = self.fixture(); client = helper.client; original = helper.fixture.route
        entered = threading.Event(); released = threading.Event()
        self.addCleanup(released.set)
        def delayed(method, path, body):
            if method == 'POST' and path == '/api/v1/tasks':
                entered.set(); released.wait(5)
            return original(method, path, body)
        helper.fixture.route = delayed
        before = copy.deepcopy(client.state['input'])
        client.submitText('Count people in this photo')
        helper.wait(entered.is_set)
        self.assertEqual(client.state['phase'], 'interpreting')
        self.assertIsInstance(client.state['interpretation_started_at'], str)
        # A background read failure must not hide the still-running wait or its
        # stop button. The POST remains pending until this explicit action.
        client._error('background_fixture', 'Unrelated synthetic read failure.')
        self.assertEqual(client.state['phase'], 'interpreting')
        self.assertTrue(client.busy)
        self.assertIsInstance(client.state['interpretation_started_at'], str)
        client.submitText('This must not replace the in-flight request')
        self.assertEqual(len([r for r in helper.fixture.requests if r[:2] == ('POST', '/api/v1/tasks')]), 1)
        client.stopWaitingForInterpretation()
        self.assertEqual(client.state['phase'], 'request')
        self.assertFalse(client.busy)
        self.assertEqual(client.state['input'], before)
        self.assertEqual(client.state['request_text'], 'Count people in this photo')
        self.assertIsNone(client.state['task'])
        self.assertIsNone(client.state['interpretation_started_at'])
        self.assertIsNone(client._command); self.assertIsNone(client._session_command)
        released.set(); helper.app.processEvents()
        # Force the event loop past receipt delivery. No task, plan or automatic
        # new request may appear even if the remote server finishes successfully.
        from PySide6.QtTest import QTest
        QTest.qWait(120)
        self.assertIsNone(client.state['task']); self.assertIsNone(client.state['plan'])
        self.assertEqual(len([r for r in helper.fixture.requests if r[:2] == ('POST', '/api/v1/tasks')]), 1)
        self.assertEqual(helper.fixture.runs, {})
        client.submitText('Count people in this photo')
        helper.wait(lambda: client.state['task'] is not None)
        self.assertEqual(len([r for r in helper.fixture.requests if r[:2] == ('POST', '/api/v1/tasks')]), 2)
        self.assertEqual(client.state['phase'], 'confirm')
        self.assertIsNone(client.state['interpretation_started_at'])
        self.assertFalse(client.state['task_confirmed']); self.assertIsNone(client.state['plan'])

    def test_stop_waiting_is_inert_without_an_interpretation_request(self):
        helper = self.fixture(); client = helper.client
        before = client.getState(); epoch = client._epoch; requests = len(helper.fixture.requests)
        client.stopWaitingForInterpretation()
        self.assertEqual(client.getState(), before)
        self.assertEqual(client._epoch, epoch); self.assertEqual(len(helper.fixture.requests), requests)

    def test_failed_interpretation_returns_to_request_instead_of_waiting_forever(self):
        helper = self.fixture(); original = helper.fixture.route
        def rejected(method, path, body):
            if method == 'POST' and path == '/api/v1/tasks':
                return 503, {'code': 'llm_failed', 'message': 'Synthetic interpreter unavailable.'}
            return original(method, path, body)
        helper.fixture.route = rejected
        helper.client.submitText('Count people in this photo')
        helper.wait(lambda: helper.client.state['error'] is not None)
        self.assertEqual(helper.client.state['phase'], 'request')
        self.assertIsNone(helper.client.state['interpretation_started_at'])
        self.assertFalse(helper.client.busy)


class OlderModelReceiptTest(unittest.TestCase):
    def helper(self, format):
        helper = model_tests.ReviewedModelFormatTest('test_server_file_body_does_not_add_reviewed_format')
        self.addCleanup(helper.doCleanups)
        fixture, card = helper.fixture(format=format)
        return helper, fixture, card

    def test_targetless_safetensors_notice_requires_search_but_targetless_onnx_is_valid(self):
        for format in ('safetensors', 'onnx'):
            with self.subTest(format=format):
                helper, fixture, card = self.helper(format)
                notice = helper.notice('model.safetensors'); notice.pop('target')
                error = {'code': 'consent_required', 'message': 'Exact targetless legacy notice.',
                         'details': {'notice': notice, 'consent_key': notice['consent_key']}}
                shown = helper.refused(fixture, card, error)
                self.assertEqual(shown['code'], 'format_changed' if format == 'safetensors' else 'consent_required')
                self.assertEqual(fixture.bridge.state['model_review']['notices'], [] if format == 'safetensors' else [notice])

    def test_unknown_server_label_names_explain_new_search_without_broadening_card(self):
        helper, fixture, card = self.helper('safetensors')
        original = copy.deepcopy(card)
        error = {'code': 'bad_label_map', 'message': 'Map the current labels.',
                 'details': {'labels': ['changed_label']}}
        shown = helper.refused(fixture, card, error)
        self.assertEqual(shown['code'], 'model_search_required')
        self.assertEqual(shown['server_error'], error)
        self.assertEqual(card, original)
        fixture.bridge.installModel(json.dumps(helper.request(card, label_map={'changed_label': 'pothole'})))
        self.assertEqual(len(fixture.posts()), 1)

    def test_known_server_labels_keep_in_place_mapping_guidance(self):
        helper, fixture, card = self.helper('safetensors')
        shown = helper.refused(fixture, card, {'code': 'bad_label_map', 'message': 'Fix mapping.',
                                             'details': {'labels': ['LABEL_0']}})
        self.assertEqual(shown['code'], 'bad_label_map')


if __name__ == '__main__': unittest.main()
