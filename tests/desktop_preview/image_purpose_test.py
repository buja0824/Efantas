"""Purpose-specific image request races with generated JPEGs and local HTTP only.

No camera, screen capture, inference, cloud service or operational server is used.
"""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "image_purpose_test.json").read_text(encoding="utf-8")
)

import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from deploy.desktop_preview import photo_tasks
from qt_test_isolation import isolate_qt_paths
from video_receipts_test import VideoReceiptsTest


class SnapshotEncodingTest(unittest.TestCase):
    def test_client_digest_matches_pinned_snapshot_bytes_without_a_server_import(self):
        # The same literal is pinned in the server ContractAndBlocks test.
        # Do not compute expected bytes with json.dumps: that would mirror the
        # client implementation and fail to detect an encoding change.
        document = {'b': _KO["text_491041beffa8"], 'a': [1, 2.5, {'z': None}], 'k': True}
        expected = _KO["text_22ca4712ee95"].encode('utf-8')
        digest = hashlib.sha256(expected).hexdigest()
        sha256 = hashlib.sha256
        with patch.object(photo_tasks.hashlib, 'sha256', wraps=sha256) as encode:
            self.assertEqual(photo_tasks.PhotoTasks._task_response_sha256({'task_sha256': digest}, document), digest)
            encode.assert_called_once_with(expected)
        self.assertIsNone(photo_tasks.PhotoTasks._task_response_sha256(
            {'task_sha256': digest}, {'a': document['a'], 'b': document['b'], 'k': document['k']}))


class ImagePurposeTransportTest(VideoReceiptsTest):
    @classmethod
    def setUpClass(cls):
        cls.qt_storage = tempfile.TemporaryDirectory(prefix='efantas-images-qt-')
        isolate_qt_paths(cls.qt_storage.name)
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.qt_storage.cleanup()

    def setUp(self):
        super().setUp()
        self.reply_gates = []

    def tearDown(self):
        for gate in self.reply_gates:
            gate.set()
        super().tearDown()

    def hold(self, predicate):
        original = self.fixture.route
        entered, released = threading.Event(), threading.Event()
        self.reply_gates.append(released)
        held = []

        def route(method, path, body):
            if not held and predicate(method, path, body):
                held.append((method, path, body))
                entered.set()
                if not released.wait(10):
                    raise AssertionError('Synthetic reply gate was not released')
            return original(method, path, body)

        self.fixture.route = route
        return entered, released

    def preview_setup(self):
        self.connect()
        self.client.refreshSessionSources()
        self.wait(lambda: not self.client._requests)

    def preview_picker(self, *, on_select=None):
        real_load = photo_tasks._local_module

        def load(name):
            module = real_load(name)
            if name == 'screen_region':
                def choose(image):
                    if on_select:
                        on_select()
                    return [5, 10, 20, 25]
                module.choose_region = choose
            return module
        return patch.object(photo_tasks, '_local_module', side_effect=load)

    def assert_preview_finished(self):
        self.assertEqual(self.client.state['screen_region']['rect'], [-150, 120, 40, 50])
        self.assertFalse(self.client.busy)
        previews = [(method, body) for method, path, body in self.fixture.requests if path == '/api/v1/sessions/preview']
        self.assertEqual(len(previews), 2)
        self.assertTrue(all(method == 'POST' for method, _ in previews))
        self.assertNotIn('select', previews[0][1])
        self.assertEqual(previews[1][1]['select'], [5, 10, 20, 25])
        self.assertTrue(all(body['expected_server_instance_id'] == self.fixture.server_id for _, body in previews))
        self.assertFalse(any(method == 'POST' and path == '/api/v1/sessions' for method, path, _ in self.fixture.requests))
        self.assertNotIn('data:image', self.client.getState())

    def test_capture_preview_first_reply_finishes_after_app_blur_policy_change(self):
        self.preview_setup()
        entered, released = self.hold(lambda method, path, body: method == 'POST' and path == '/api/v1/sessions/preview' and 'select' not in body)
        with self.preview_picker():
            self.client.chooseScreenRegion(json.dumps({'source': {'mode': 'full', 'monitor': 'fixture'}, 'consent': {'capture': True}}))
            self.wait(entered.is_set)
            self.client.invalidateFaceBlurImages()
            released.set()
            self.wait(lambda: not self.client._requests)
        self.assert_preview_finished()

    def test_capture_preview_selected_reply_finishes_after_app_blur_policy_change(self):
        self.preview_setup()
        entered, released = self.hold(lambda method, path, body: method == 'POST' and path == '/api/v1/sessions/preview' and 'select' in body)
        with self.preview_picker():
            self.client.chooseScreenRegion(json.dumps({'source': {'mode': 'full', 'monitor': 'fixture'}, 'consent': {'capture': True}}))
            self.wait(entered.is_set)
            self.client.invalidateFaceBlurImages()
            released.set()
            self.wait(lambda: not self.client._requests)
        self.assert_preview_finished()

    def test_strict_export_reply_finishes_and_saves_exact_safe_copy_after_policy_change(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        route = evidence['uri'] + '?face_safe=1'
        entered, released = self.hold(lambda method, path, body: method == 'GET' and path == route)
        target = Path(self.temporary.name) / 'private-strict-copy.jpg'
        with patch.object(photo_tasks.QFileDialog, 'getSaveFileName', return_value=(str(target), '')) as chooser:
            self.client.exportEvidence(evidence['evidence_id'])
            self.wait(entered.is_set)
            self.client.invalidateFaceBlurImages()
            released.set()
            self.wait(lambda: not self.client._requests)
        chooser.assert_called_once()
        self.assertEqual(target.read_bytes(), self.fixture.jpeg)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.client.state['evidence_export']['state'], 'saved')
        self.assertNotIn(target.name, self.client.getState())
        self.assertEqual(sum(path == route for _, path, _ in self.fixture.requests), 1)
        self.assertFalse(any(path == evidence['uri'] for _, path, _ in self.fixture.requests))

    def test_strict_export_refusal_after_policy_change_finishes_without_original_fallback(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        route = evidence['uri'] + '?face_safe=1'
        self.fixture.safe_error = True
        entered, released = self.hold(lambda method, path, body: method == 'GET' and path == route)
        with patch.object(photo_tasks.QFileDialog, 'getSaveFileName') as chooser:
            self.client.exportEvidence(evidence['evidence_id'])
            self.wait(entered.is_set)
            self.client.invalidateFaceBlurImages()
            released.set()
            self.wait(lambda: not self.client._requests)
        chooser.assert_not_called()
        self.assertEqual(self.client.state['error']['code'], 'face_safe_unavailable')
        self.assertEqual(self.client.state['evidence_export']['state'], 'unavailable')
        self.assertFalse(self.client.busy)
        self.assertEqual(sum(path == route for _, path, _ in self.fixture.requests), 1)
        self.assertFalse(any(path == evidence['uri'] for _, path, _ in self.fixture.requests))

    def test_strict_export_can_finish_when_app_policy_changes_in_save_dialog(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        target = Path(self.temporary.name) / 'dialog-strict-copy.jpg'

        def choose(*_):
            self.client.invalidateFaceBlurImages()
            return str(target), ''

        with patch.object(photo_tasks.QFileDialog, 'getSaveFileName', side_effect=choose):
            self.client.exportEvidence(evidence['evidence_id'])
            self.wait(lambda: not self.client._requests)
        self.assertEqual(target.read_bytes(), self.fixture.jpeg)
        self.assertEqual(self.client.state['evidence_export']['state'], 'saved')

    def test_app_evidence_reply_from_old_policy_is_still_discarded_without_auto_retry(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        entered, released = self.hold(lambda method, path, body: method == 'GET' and path == evidence['uri'])
        writes_before = sum(method == 'POST' for method, _, _ in self.fixture.requests)
        self.client.loadEvidence(evidence['evidence_id'])
        self.wait(entered.is_set)
        self.client.invalidateFaceBlurImages()
        released.set()
        self.wait(lambda: not self.client._requests)
        self.assertNotIn(evidence['evidence_id'], self.client.state['images'])
        self.assertEqual(sum(path == evidence['uri'] for _, path, _ in self.fixture.requests), 1)
        self.assertEqual(sum(method == 'POST' for method, _, _ in self.fixture.requests), writes_before)

    def test_session_source_preview_remains_independent_of_app_result_blur_policy(self):
        self.session_start()
        session_id = self.client.state['session']['session_id']
        entered, released = self.hold(lambda method, path, body: method == 'GET' and path.startswith('/api/v1/sessions/' + session_id + '/frame.jpg'))
        self.client.loadSessionPreview()
        self.wait(entered.is_set)
        self.client.invalidateFaceBlurImages()
        released.set()
        self.wait(lambda: not self.client._requests)
        self.assertTrue(self.client.state['session_preview'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/sessions' for method, path, _ in self.fixture.requests), 1)

    def test_source_preview_from_previous_server_or_selection_is_not_displayed(self):
        self.session_start()
        session_id = self.client.state['session']['session_id']
        for change in ('server', 'selection'):
            with self.subTest(change=change):
                self.client.state['session_preview'] = None
                self.client.state['server_instance_id'] = self.fixture.server_id
                entered, released = self.hold(lambda method, path, body: method == 'GET' and path.startswith('/api/v1/sessions/' + session_id + '/frame.jpg'))
                self.client.loadSessionPreview()
                self.wait(entered.is_set)
                if change == 'server':
                    self.client.state['server_instance_id'] = 'another-synthetic-server'
                else:
                    self.client._epoch += 1
                released.set()
                self.wait(lambda: not self.client._requests)
                self.assertIsNone(self.client.state['session_preview'])


def load_tests(loader, tests, pattern):
    result = unittest.TestSuite()
    for cls in (SnapshotEncodingTest, ImagePurposeTransportTest):
        result.addTests(cls(name) for name in cls.__dict__ if name.startswith('test_'))
    return result


if __name__ == '__main__':
    unittest.main()
