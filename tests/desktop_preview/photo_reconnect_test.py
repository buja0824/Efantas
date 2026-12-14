"""Task-digest recovery uses same-server immutable GETs, never a replayed POST."""
from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import threading
import unittest

from photo_tasks_test import PhotoTasksTest
from qt_test_isolation import isolate_qt_paths


class PhotoReconnectTest(PhotoTasksTest):
    @classmethod
    def setUpClass(cls):
        cls.qt_storage = tempfile.TemporaryDirectory(prefix='efantas-photo-reconnect-')
        isolate_qt_paths(cls.qt_storage.name)
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.qt_storage.cleanup()

    def setUp(self):
        super().setUp()
        self.reply_gates = []
        original = self.fixture.route
        self.task_read_transform = lambda value: value

        def route(method, path, body):
            status, data = original(method, path, body)
            if isinstance(data, dict) and isinstance(data.get('task'), dict):
                data = copy.deepcopy(data)
                if method == 'GET':
                    data['task'] = self.task_read_transform(data['task'])
                raw = (json.dumps(data['task'], ensure_ascii=False, indent=2) + '\n').encode()
                data['task_sha256'] = hashlib.sha256(raw).hexdigest()
            return status, data
        self.fixture.route = route

    def tearDown(self):
        for gate in self.reply_gates:
            gate.set()
        super().tearDown()

    def prepared(self):
        self.prepare()
        self.wait(lambda: not self.client._requests)
        self.assertIsNotNone(self.client.state['task_sha256'])
        return copy.deepcopy(self.client.state['task']), self.client.state['task_sha256']

    def disconnect(self):
        self.client.api_client.transport_available = False
        self.client._language_connection_changed('{"status":"offline"}')
        self.assertIsNone(self.client.state['task_sha256'])

    def reconnect(self):
        self.client.api_client.transport_available = True
        self.client._language_connection_changed('{"status":"ready"}')

    def hold_task_reads(self, count=1, *, malformed_first=False):
        original = self.fixture.route
        pairs = [(threading.Event(), threading.Event()) for _ in range(count)]
        self.reply_gates.extend(released for _, released in pairs)
        reads = []
        def route(method, path, body):
            if method == 'GET' and path.startswith('/api/v1/tasks/') and len(reads) < count:
                index = len(reads); reads.append(path)
                pairs[index][0].set()
                if not pairs[index][1].wait(10):
                    raise AssertionError('Synthetic task GET was not released')
                if index == 0 and malformed_first:
                    return 200, b'not-json-from-an-old-connection'
            return original(method, path, body)
        self.fixture.route = route
        return pairs

    def test_same_server_reconnect_refetches_task_before_restoring_its_digest(self):
        task, digest = self.prepared()
        before = len(self.fixture.requests)
        self.disconnect(); self.reconnect()
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['task_sha256'], digest)
        self.assertEqual(self.client.state['task'], task)
        requests = self.fixture.requests[before:]
        self.assertIn(('GET', '/api/v1/tasks/' + task['task_id'], b''), requests)
        self.assertTrue(all(method == 'GET' for method, _, _ in requests))

    def test_different_server_does_not_restore_the_previous_task_digest(self):
        self.prepared(); before = len(self.fixture.requests)
        self.disconnect(); self.fixture.server_id = 'another-synthetic-server'; self.reconnect()
        self.wait(lambda: not self.client._requests)
        self.assertIsNone(self.client.state['task_sha256'])
        self.assertIsNone(self.client.state['task'])
        self.assertFalse(any(path.startswith('/api/v1/tasks/') for _, path, _ in self.fixture.requests[before:]))
        self.assertTrue(all(method == 'GET' for method, _, _ in self.fixture.requests[before:]))

    def test_changed_task_snapshot_cannot_rebind_even_with_a_matching_new_digest(self):
        task, _ = self.prepared()
        self.task_read_transform = lambda value: {**value, 'request': 'Changed immutable task'}
        self.disconnect(); self.reconnect(); self.wait(lambda: not self.client._requests)
        self.assertIsNone(self.client.state['task_sha256'])
        self.assertEqual(self.client.state['task'], task)

    def test_reordered_snapshot_cannot_replace_original_immutable_byte_digest(self):
        task, digest = self.prepared()
        self.task_read_transform = lambda value: dict(sorted(value.items()))
        self.disconnect(); self.reconnect(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['task'], task)
        self.assertIsNone(self.client.state['task_sha256'])
        self.assertNotEqual(digest, self.client._task_response_sha256(
            {'task_sha256':hashlib.sha256((json.dumps(dict(sorted(task.items())),ensure_ascii=False,indent=2)+'\n').encode()).hexdigest()},dict(sorted(task.items()))))

    def test_late_rebind_cannot_replace_a_new_task_epoch(self):
        old_task, _ = self.prepared(); [(entered, released)] = self.hold_task_reads()
        self.disconnect(); self.reconnect(); self.wait(entered.is_set)
        self.client.submitForm(json.dumps({'kind': 'people'}))
        self.wait(lambda: self.client.state['task'] is not None and self.client.state['task']['task_id'] != old_task['task_id'])
        new_task = copy.deepcopy(self.client.state['task']); new_digest = self.client.state['task_sha256']
        released.set(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['task'], new_task)
        self.assertEqual(self.client.state['task_sha256'], new_digest)

    def test_previous_reconnect_generation_cannot_restore_before_fresh_task_get(self):
        _, digest = self.prepared(); [(first_entered, first_release), (next_entered, next_release)] = self.hold_task_reads(2)
        self.disconnect(); self.reconnect(); self.wait(first_entered.is_set)
        self.disconnect(); self.reconnect(); self.wait(next_entered.is_set)
        first_release.set()
        self.wait(lambda: len(self.client._requests) == 1)
        self.assertIsNone(self.client.state['task_sha256'])
        next_release.set(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['task_sha256'], digest)

    def test_malformed_previous_generation_reply_cannot_break_fresh_connection(self):
        _, digest = self.prepared(); [(first_entered, first_release), (next_entered, next_release)] = self.hold_task_reads(2, malformed_first=True)
        self.disconnect(); self.reconnect(); self.wait(first_entered.is_set)
        self.disconnect(); self.reconnect(); self.wait(next_entered.is_set)
        first_release.set(); self.wait(lambda: len(self.client._requests) == 1)
        self.assertIsNone(self.client.state['error'])
        self.assertEqual(self.client.state['connection'], 'ready')
        next_release.set(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['task_sha256'], digest)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(PhotoReconnectTest(name) for name in PhotoReconnectTest.__dict__ if name.startswith('test_'))


if __name__ == '__main__': unittest.main()
