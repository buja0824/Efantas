"""Late interpretation diagnostics and explicit device states stay correctly scoped."""
import json
import unittest
from deploy.desktop_preview import assistant_protocol
import interpretation_poll_test as poll_tests


class AppFeedbackTest(unittest.TestCase):
    def fixture(self):
        return poll_tests.InterpretationPollTest.fixture(self)

    def failed_poll(self, helper, client):
        entered, released, _, _ = poll_tests.InterpretationPollTest.hold(self, helper)
        route = helper.fixture.route
        def fail(method, path, body):
            if method == 'GET' and path.startswith('/api/v1/runs'):
                return None, {}
            return route(method, path, body)
        helper.fixture.route = fail
        client.submitText('Count people in this photo')
        helper.wait(entered.is_set)
        client.refresh()
        helper.wait(lambda: (client.state.get('error') or {}).get('code') == 'connection_failed')
        return released

    def test_delayed_valid_answer_clears_only_its_background_poll_diagnostic(self):
        helper, _, client = self.fixture()
        release = self.failed_poll(helper, client)
        self.assertTrue(client.busy)
        self.assertEqual(client.state['phase'], 'interpreting')
        release.set()
        helper.wait(lambda: client.state['task'] is not None and not client.busy)
        self.assertEqual(client.state['phase'], 'confirm')
        self.assertIsNone(client.state['error'])
        self.assertIsNone(client.state['plan'])
        self.assertFalse(client.state['task_confirmed'])
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/tasks'
                             for method, path, _ in helper.fixture.requests), 1)

    def test_delayed_answer_does_not_clear_an_unrelated_later_error(self):
        helper, _, client = self.fixture()
        release = self.failed_poll(helper, client)
        client._error('fixture_review_required', 'Another explicit action needs review.')
        unrelated = client.state['error']
        release.set()
        helper.wait(lambda: client.state['task'] is not None and not client.busy)
        self.assertIs(client.state['error'], unrelated)
        self.assertFalse(client.state['task_confirmed'])
        self.assertIsNone(client.state['plan'])

    def test_device_states_are_explicit_without_exposing_additional_context(self):
        for status in ('deploying', 'ended', 'error'):
            raw = {'page': 'search', 'mode': 'api', 'connected': True, 'task_status': status,
                   'request': 'private request', 'file': '/private/fixture', 'error': 'private details'}
            value = assistant_protocol.context(json.dumps(raw))
            self.assertEqual(value, {'page': 'search', 'mode': 'api', 'connected': True, 'task_status': status})
        for status in ('future', [], {}, None, True):
            self.assertNotIn('task_status', assistant_protocol.context(json.dumps({'task_status': status})))


if __name__ == '__main__':
    unittest.main()
