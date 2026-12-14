"""Face-blur image contracts with generated JPEGs and disposable local HTTP.

No user images, identity/model downloads, operational server or API calls.
"""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "face_blur_images_test.json").read_text(encoding="utf-8")
)

import json
import threading
import unittest
from unittest.mock import patch

from deploy.desktop_preview.confirmation import image_blur_metadata, checked_blur_note
from deploy.desktop_preview.photo_tasks import PhotoTasks
from deploy.desktop_preview.read_api import ReadApiClient
from video_receipts_test import VideoReceiptsTest
from confirmation_test import ConfirmationTransportTest


class BlurMetadataTest(unittest.TestCase):
    def test_known_pairs_are_processing_labels_and_legacy_is_unknown(self):
        for value in ('all', 'partial', 'none'):
            self.assertEqual(image_blur_metadata({'x-efantas-face-blur': value, 'x-efantas-face-blur-rule': 'app_identity'}), {'blur': value, 'rule': 'app_identity'})
        self.assertEqual(image_blur_metadata({}), {'blur': 'unknown'})

    def test_incomplete_unknown_or_injected_headers_are_not_trusted(self):
        for headers in ({'x-efantas-face-blur': 'all'}, {'x-efantas-face-blur-rule': 'strict'},
                        {'x-efantas-face-blur': 'safe', 'x-efantas-face-blur-rule': 'strict'},
                        {'x-efantas-face-blur': 'all', 'x-efantas-face-blur-rule': '<script>'}):
            with self.subTest(headers=headers), self.assertRaises(ValueError): image_blur_metadata(headers)

    def test_optional_server_note_is_boolean_and_bounded(self):
        checked_blur_note(None)
        checked_blur_note({'applied': True, 'note': _KO["text_92dd19dea57b"]})
        for value in ({}, {'applied': 1, 'note': 'x'}, {'applied': True, 'note': []}, {'applied': False, 'note': 'x' * 4001}):
            with self.subTest(value=str(value)[:40]), self.assertRaises(ValueError): checked_blur_note(value)


class BlurImageTransportTest(VideoReceiptsTest):
    def test_policy_change_replaces_same_image_request_before_old_reply_finishes(self):
        self.prepare(start=True)
        evidence=self.client.state['evidence'][0]
        writes_before=sum(m=='POST' for m,_,_ in self.fixture.requests)
        original=self.fixture.route
        entered,released=threading.Event(),threading.Event()
        attempts=[]
        def route(method,path,body):
            if method=='GET' and path==evidence['uri']:
                attempts.append(path)
                if len(attempts)==1:
                    entered.set();released.wait(10)
                    return 409, {'code':'face_safe_unavailable','details':{'reason':'models_missing'}}
            return original(method,path,body)
        self.fixture.route=route
        try:
            self.client.loadEvidence(evidence['evidence_id']);self.wait(entered.is_set)
            old=self.client._requests['GET'+evidence['uri']]
            self.client.invalidateFaceBlurImages()
            self.client.loadEvidence(evidence['evidence_id'])
            self.wait(lambda:evidence['evidence_id'] in self.client.state['images'])
            self.assertEqual(len(attempts),2)
            self.assertNotIn(old,self.client._requests.values())
            image=self.client.state['images'][evidence['evidence_id']]
            released.set();self.wait(lambda:not self.client._requests)
            self.app.processEvents()
            self.assertEqual(self.client.state['images'][evidence['evidence_id']],image)
            self.assertNotEqual((self.client.state.get('error') or {}).get('code'),'face_safe_unavailable')
            self.assertEqual(sum(m=='POST' for m,_,_ in self.fixture.requests),writes_before)
        finally:
            released.set()

    def test_identity_and_general_view_follow_app_mode_with_bounded_header_label(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        old_headers = self.fixture.response_headers
        for label in ('all', 'partial', 'none'):
            self.fixture.response_headers = lambda *args, label=label: {**old_headers(*args), 'X-Efantas-Face-Blur': label, 'X-Efantas-Face-Blur-Rule': 'app_identity'}
            self.client.loadEvidence(evidence['evidence_id'])
            self.wait(lambda: not self.client._requests)
            self.assertEqual(self.client.state['image_blur'][evidence['evidence_id']], {'blur': label, 'rule': 'app_identity'})
            self.assertIn(evidence['evidence_id'], self.client.state['images'])
        self.assertTrue(all('face_safe=' not in path for _, path, _ in self.fixture.requests))

    def test_409_reason_preserved_and_never_retried_with_original(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        original = self.fixture.route
        for reason in ('models_missing', 'anonymized_copy_missing', 'processing_failed'):
            def route(method, path, body, reason=reason):
                if path == evidence['uri']:
                    return 409, {'code': 'face_safe_unavailable', 'message': _KO["text_699d719e5fc0"], 'details': {'reason': reason, 'original_returned': False}}
                return original(method, path, body)
            self.fixture.route = route
            before = len(self.fixture.requests)
            self.client.loadEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
            self.assertEqual(self.client.state['error']['code'], 'face_safe_unavailable')
            self.assertEqual(self.client.state['error']['details']['reason'], reason)
            self.assertNotIn(evidence['evidence_id'], self.client.state['images'])
            self.assertEqual(self.fixture.requests[before:], [('GET', evidence['uri'], b'')])
            self.assertEqual(self.client.state['connection'], 'ready')

    def test_policy_change_invalidates_cached_and_inflight_images_and_quotes(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        self.client.loadEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
        self.client.state.update(confirmation_images={'crop': 'raw-data'}, improvement_images={'crop': 'raw-data'}, quick_quote={'available': True}, improvement_options={'old': True})
        captured = []
        from types import SimpleNamespace
        fanout = []
        host = SimpleNamespace(api_client=SimpleNamespace(invalidateFaceBlurImages=lambda: fanout.append('legacy-thumbnails')),
                               server_tools=SimpleNamespace(invalidateFaceBlurImages=lambda: fanout.append('open-tool-tabs')))
        with patch.object(self.client, 'parent', return_value=host), patch.object(self.client, '_request', side_effect=lambda *a, **k: captured.append((a, k))):
            self.client.loadEvidence(evidence['evidence_id'])
            self.client.invalidateFaceBlurImages()
            captured[0][0][2](self.fixture.jpeg, {})
        for key in ('images', 'image_blur', 'confirmation_images', 'confirmation_image_blur', 'improvement_images', 'improvement_image_blur'):
            self.assertEqual(self.client.state[key], {})
        self.assertIsNone(self.client.state['quick_quote'])
        self.assertIsNone(self.client.state['improvement_options'])
        self.assertIsNone(self.client._quick_binding)
        self.assertEqual(fanout, ['legacy-thumbnails', 'open-tool-tabs'])

    def test_legacy_thumbnail_native_headers_409_and_cache_signal_are_isolated_reads(self):
        # Keep the QObject/manager alive until the fixture's event-draining
        # teardown has processed reply.deleteLater callbacks.
        legacy = self.legacy_client = ReadApiClient(self.fixture.origin)
        legacy.running = True; legacy.allowed_thumbnails = {'17'}
        images, states, invalidated = [], [], []
        legacy.thumbnailReady.connect(lambda ident, image: images.append((ident, image)))
        legacy.thumbnailStatusReady.connect(lambda ident, raw: states.append((ident, json.loads(raw))))
        legacy.thumbnailCacheInvalidated.connect(lambda: invalidated.append(True))
        original_route, original_headers = self.fixture.route, self.fixture.response_headers
        self.fixture.route = lambda method, path, body: (200, self.fixture.jpeg) if path == '/api/events/17/thumb.jpg' else original_route(method, path, body)
        self.fixture.response_headers = lambda path, status, body: {'X-Efantas-Face-Blur': 'all', 'X-Efantas-Face-Blur-Rule': 'app_general'} if path == '/api/events/17/thumb.jpg' else original_headers(path, status, body)
        try:
            legacy.readThumbnail('17'); self.wait(lambda: bool(states))
            self.assertEqual(states[-1][1]['face_blur'], {'blur': 'all', 'rule': 'app_general'})
            self.assertTrue(images[-1][1].startswith('data:image/jpeg;base64,'))
            self.fixture.route = lambda method, path, body: (409, {'code': 'face_safe_unavailable', 'details': {'reason': 'models_missing', 'original_returned': False}}) if path == '/api/events/17/thumb.jpg' else original_route(method, path, body)
            legacy.readThumbnail('17'); self.wait(lambda: len(states) == 2)
            self.assertEqual(states[-1][1]['reason'], 'models_missing'); self.assertEqual(images[-1][1], '')
            legacy.invalidateFaceBlurImages(); self.assertEqual(invalidated, [True])
            self.assertTrue(all(m == 'GET' and path == '/api/events/17/thumb.jpg' for m, path in legacy.requests))
        finally:
            legacy.stop()
            self.app.processEvents()

    def test_strict_export_rejects_app_or_partial_rule_before_file_dialog(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        old = self.fixture.response_headers
        for blur, rule in (('partial', 'app_identity'), ('all', 'app_general'), ('none', 'strict')):
            self.fixture.response_headers = lambda *args, blur=blur, rule=rule: {**old(*args), 'X-Efantas-Face-Blur': blur, 'X-Efantas-Face-Blur-Rule': rule}
            with patch('deploy.desktop_preview.photo_tasks.QFileDialog.getSaveFileName') as chooser:
                self.client.exportEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
                chooser.assert_not_called()
            self.assertEqual(self.client.state['error']['code'], 'evidence_invalid')


class BlurConfirmationTransportTest(ConfirmationTransportTest):
    def test_crop_response_annotation_does_not_change_review_or_send_privileges(self):
        target = self.p.state['confirmation']['targets'][0]
        self.c.load_crop(target['object_id'], target['condition_id'])
        method, uri, callback, options = self.p.requests[-1]
        self.assertEqual((method, uri), ('GET', target['crop_uri']))
        self.assertTrue(options['image_headers'])
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        image = QImage(32, 24, QImage.Format.Format_RGB32); image.fill(0x772288)
        buf = QBuffer(); buf.open(QIODevice.OpenModeFlag.WriteOnly); image.save(buf, 'JPEG')
        callback(bytes(buf.data()), {'x-efantas-face-blur': 'partial', 'x-efantas-face-blur-rule': 'app_identity'})
        self.assertEqual(self.p.state['confirmation_image_blur'][uri]['blur'], 'partial')
        self.assertIn(uri, self.p.state['confirmation_images'])
        self.assertEqual(len(self.p.requests), 1)

    def test_stale_crop_after_policy_change_and_409_are_not_hidden_or_sent(self):
        target = self.p.state['confirmation']['targets'][0]
        self.c.load_crop(target['object_id'], target['condition_id'])
        _, uri, callback, options = self.p.requests[-1]
        error = {'code': 'face_safe_unavailable', 'details': {'reason': 'models_missing'}}
        options['on_error'](error)
        self.assertEqual(self.p.state['confirmation_error'], error)
        self.p._face_blur_revision = 1
        callback(b'invalid-should-not-decode', {})
        self.assertNotIn(uri, self.p.state['confirmation_images'])
        self.assertEqual(len(self.p.requests), 1)


def load_tests(loader, tests, pattern):
    # Reuse isolated fixtures, not inherited feature test bodies a second time.
    result = unittest.TestSuite()
    for cls in (BlurMetadataTest, BlurImageTransportTest, BlurConfirmationTransportTest):
        result.addTests(cls(name) for name in cls.__dict__ if name.startswith('test_'))
    return result


if __name__ == '__main__': unittest.main()
