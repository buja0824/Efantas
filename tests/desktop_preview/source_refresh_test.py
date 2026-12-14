"""Delayed, real Qt source reads cannot restore pre-stop input occupancy."""
import copy
import json
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.photo_tasks import PhotoTasks
from photo_tasks_test import Fixture


class SourceRefreshTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def exercise(self, *, defer_abort):
        fixture = Fixture()
        directory = tempfile.TemporaryDirectory()
        entered, release, returned = threading.Event(), threading.Event(), threading.Event()
        current = {'session_id': 'session_1', 'input_id': 'input_1',
                   'server_instance_id': fixture.server_id, 'kind': 'camera',
                   'source': {'device': 'stream:cam'}, 'state': 'active'}
        reads = []
        original = fixture.route
        def route(method, path, body):
            if method == 'GET' and path == '/api/v1/sessions/sources':
                index = len(reads); reads.append(index)
                occupied = index == 0
                if occupied:
                    entered.set(); release.wait(10); returned.set()
                return 200, {'camera': {'available': False, 'devices': []},
                             'screen': {'available': False}, 'limits': {},
                             'streams': {'available': True, 'items': [
                                 {'source_id': 'stream:cam', 'name': 'cam', 'in_use': occupied}]}}
            if method == 'GET' and path == '/api/v1/sessions':
                return 200, {'sessions': [copy.deepcopy(current)]}
            if method == 'POST' and path == '/api/v1/sessions/session_1/stop':
                current['state'] = 'stopped'
                return 200, {'session': copy.deepcopy(current)}
            return original(method, path, body)
        fixture.route = route
        api = SimpleNamespace(origin=fixture.origin, identity='synthetic-source-read', transport_available=True)
        client = PhotoTasks(api, directory.name, allow_search=True)
        client.state.update(connection='ready', supported=True, server_instance_id=fixture.server_id,
                            capabilities={'sessions': {'kinds': ['camera'], 'camera_streams': {'supported': True}}},
                            session=copy.deepcopy(current))
        observations = []
        client.stateChanged.connect(lambda raw: observations.append(json.loads(raw)))
        def wait(predicate):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                self.app.processEvents()
                if predicate(): return
                time.sleep(.005)
            self.fail('Synthetic source-read condition timed out')
        def free():
            items = ((client.state.get('session_sources') or {}).get('streams') or {}).get('items') or []
            return bool(items) and items[0]['in_use'] is False
        try:
            client.refreshSessionSources(); wait(entered.is_set)
            previous = client._requests['session-sources']
            finished = []; previous.finished.connect(lambda: finished.append(True))
            if defer_abort:
                # Simulate an already-queued completion: abort cannot retract
                # the old HTTP data, so the response-generation guard must win.
                with patch.object(previous, 'abort') as abort:
                    client.stopSession(); wait(free)
                    abort.assert_called_once_with()
            else:
                client.stopSession(); wait(free)
            self.assertEqual(client.state['session']['state'], 'stopped')
            self.assertEqual(len(reads), 2)
            release.set(); wait(returned.is_set); wait(lambda: bool(finished))
            self.assertTrue(free(), 'A stale successful reply replaced post-stop occupancy')
            self.assertFalse(any(row.get('error') or row.get('session_error') for row in observations),
                             'An intentionally superseded read surfaced a cancellation error')
            self.assertEqual([(method, path) for method, path, _ in fixture.requests if method == 'POST'],
                             [('POST', '/api/v1/sessions/session_1/stop')])
            self.assertFalse(client.app_capture.active)
        finally:
            release.set(); client.close(); self.app.processEvents(); fixture.close(); directory.cleanup()

    def test_real_abort_does_not_surface_an_error_and_refreshes_occupancy(self):
        self.exercise(defer_abort=False)

    def test_late_successful_pre_stop_reply_cannot_overwrite_the_fresh_read(self):
        self.exercise(defer_abort=True)


if __name__ == '__main__':
    unittest.main()
