"""A legacy poll timeout must not discard an in-flight v1 interpretation."""
import copy
import json
import threading
import unittest
from unittest.mock import patch

from PySide6.QtNetwork import QNetworkRequest
from deploy.desktop_preview.photo_tasks import PhotoTasks
from deploy.desktop_preview.read_api import ReadApiClient
import photo_tasks_test as previous


class InterpretationPollTest(unittest.TestCase):
    def fixture(self):
        previous.PhotoTasksTest.setUpClass()
        helper = previous.PhotoTasksTest('test_zero_is_success_and_execution_requires_explicit_confirm_start')
        helper.setUp(); self.addCleanup(helper.tearDown)
        api = ReadApiClient(helper.fixture.origin, identity='owned-fixture')
        self.addCleanup(api.stop)
        client = PhotoTasks(api, helper.temporary.name, allow_search=True)
        helper.clients.append(client); helper.client = client
        helper.connect(); client.registerServerPath('/server/photo.jpg')
        helper.wait(lambda: client.state['input'] is not None)
        return helper, api, client

    def hold(self, helper, *, timeout_poll=False):
        original = helper.fixture.route
        entered, released = threading.Event(), threading.Event()
        poll_entered, poll_released = threading.Event(), threading.Event()
        self.addCleanup(released.set); self.addCleanup(poll_released.set)
        def route(method, path, body):
            if method == 'POST' and path == '/api/v1/tasks':
                entered.set(); released.wait(10)
            if timeout_poll and method == 'GET' and path in ('/api/home', '/api/state'):
                poll_entered.set(); poll_released.wait(10)
                return None, {}
            return original(method, path, body)
        helper.fixture.route = route
        return entered, released, poll_entered, poll_released

    def test_real_legacy_poll_timeout_does_not_cancel_or_repeat_the_interpretation(self):
        helper, api, client = self.fixture()
        entered, released, poll_entered, poll_released = self.hold(helper, timeout_poll=True)
        statuses = []; api.connectionChanged.connect(lambda raw: statuses.append(json.loads(raw)))
        original_input = copy.deepcopy(client.state['input'])
        client.submitText('Count people in this photo'); helper.wait(entered.is_set)
        epoch = client._epoch; original_get = api.network.get
        def short_poll(request):
            if request.url().path() in ('/api/home', '/api/state'):
                request.setTransferTimeout(100)
            return original_get(request)
        # Run the actual legacy batch and its QNetworkReply timeout, not a
        # hand-written signal. Only its fixture deadline is shortened.
        with patch.object(api.network, 'get', side_effect=short_poll):
            api.running = True; api.refresh()
            helper.wait(lambda: any(row.get('reason') == 'transport_error' for row in statuses))
        self.assertTrue(poll_entered.is_set()); self.assertTrue(api.transport_available)
        self.assertEqual(client._epoch, epoch)
        self.assertEqual(client.state['phase'], 'interpreting'); self.assertTrue(client.busy)
        self.assertEqual(client.state['connection'], 'ready')
        self.assertEqual(client.state['input'], original_input)
        self.assertEqual(client.state['request_text'], 'Count people in this photo')
        self.assertIsNotNone(client.state['interpretation_started_at'])
        poll_released.set(); released.set()
        helper.wait(lambda: client.state['task'] is not None and not client.busy)
        self.assertEqual(client.state['phase'], 'confirm')
        self.assertEqual(client.state['task'], helper.fixture.tasks[client.state['task']['task_id']])
        self.assertIsNone(client.state['error'])
        self.assertEqual(client.state['request_text'], 'Count people in this photo')
        self.assertIsNone(client.state['plan']); self.assertFalse(client.state['task_confirmed'])
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/tasks' for method, path, _ in helper.fixture.requests), 1)
        self.assertEqual(helper.fixture.runs, {})

    def test_background_errors_keep_the_wait_but_real_transport_loss_discards_late_reply(self):
        helper, api, client = self.fixture()
        entered, released, _, _ = self.hold(helper)
        client.submitText('Count people in this photo'); helper.wait(entered.is_set)
        epoch = client._epoch
        for reason in ('transport_error', 'unsupported_endpoint', 'server_error', 'denied', 'invalid_response'):
            api._status('offline', reason=reason)
            self.assertEqual(client._epoch, epoch)
            self.assertEqual(client.state['phase'], 'interpreting'); self.assertTrue(client.busy)
        api.transport_available = False
        api._status('offline', reason='transport_error')
        self.assertNotEqual(client._epoch, epoch)
        self.assertFalse(client.busy); self.assertEqual(client.state['phase'], 'request')
        self.assertIsNone(client.state['interpretation_started_at'])
        released.set()
        from PySide6.QtTest import QTest
        QTest.qWait(100)
        self.assertIsNone(client.state['task']); self.assertIsNone(client.state['plan'])
        self.assertEqual(client.state['request_text'], 'Count people in this photo')
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/tasks' for method, path, _ in helper.fixture.requests), 1)

    def test_failed_common_api_background_poll_also_preserves_the_pending_answer(self):
        helper, api, client = self.fixture()
        entered, released, _, _ = self.hold(helper)
        original = helper.fixture.route
        def failed_runs(method, path, body):
            if method == 'GET' and path.startswith('/api/v1/runs'):
                return None, {}
            return original(method, path, body)
        helper.fixture.route = failed_runs
        client.submitText('Count people in this photo'); helper.wait(entered.is_set)
        epoch = client._epoch
        client.refresh()  # Actual common-API polling path while a POST is held.
        helper.wait(lambda: (client.state.get('error') or {}).get('code') == 'connection_failed')
        self.assertTrue(api.transport_available)
        self.assertEqual(client._epoch, epoch); self.assertTrue(client.busy)
        self.assertEqual(client.state['phase'], 'interpreting')
        self.assertEqual(client.state['connection'], 'ready')
        self.assertIsNotNone(client.state['interpretation_started_at'])
        released.set(); helper.wait(lambda: client.state['task'] is not None and not client.busy)
        self.assertEqual(client.state['phase'], 'confirm')
        self.assertEqual(client.state['task'], helper.fixture.tasks[client.state['task']['task_id']])
        self.assertIsNone(client.state['error'])
        self.assertIsNone(client.state['plan'])
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/tasks' for method, path, _ in helper.fixture.requests), 1)

    def test_interpretation_request_failure_still_ends_its_own_wait(self):
        helper, api, client = self.fixture(); original = helper.fixture.route
        def failed_task(method, path, body):
            if method == 'POST' and path == '/api/v1/tasks':
                return None, {}
            return original(method, path, body)
        helper.fixture.route = failed_task
        client.submitText('Count people in this photo')
        helper.wait(lambda: client.state['error'] is not None)
        self.assertFalse(client.busy); self.assertEqual(client.state['phase'], 'request')
        self.assertIsNone(client.state['interpretation_started_at'])
        self.assertIsNone(client.state['task'])
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/tasks' for method, path, _ in helper.fixture.requests), 1)


if __name__ == '__main__':
    unittest.main()
