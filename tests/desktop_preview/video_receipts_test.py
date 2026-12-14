"""Video receipt UI contracts against synthetic local HTTP; no real screen/model use."""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "video_receipts_test.json").read_text(encoding="utf-8")
)

import copy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from deploy.desktop_preview.photo_tasks import PhotoTasks
from deploy.desktop_preview.screen_region import RegionCanvas, checked_preview
from task_extensions_core_test import ExtendedFixture
from video_tasks_test import VideoTasksTest


class ReceiptFixture(ExtendedFixture):
    def __init__(self):
        super().__init__()
        self.capabilities['commands'] = {
            'kinds': ['session.start', 'session.stop'],
            'by_command': ['/api/v1/quick_answers/by-command/{command_id}']}
        self.capabilities['sessions']['preview'] = 'POST /api/v1/sessions/preview'
        self.commands = {}
        self.drop_stop = False
        self.safe_error = False
        self.bad_safe_header = None
        self.bad_preview = False
        self.preview_body = None
        self.preview_info = {'server_instance_id': self.server_id, 'mode': 'full', 'stored': False,
                             'screen_rect': [-160, 100, 160, 120], 'preview_size': [80, 60], 'scale': .5}
        self.preview_selected = None
        self.reset_sessions = False
        self.camera_rejection = None

    def command(self, kind, body, session):
        receipt = {'session_id': session['session_id']}
        if kind == 'session.start':
            receipt['input_id'] = session['input_id']
        return {'command_id': body['command_id'], 'kind': kind, 'state': 'succeeded',
                'server_instance_id': self.server_id, 'receipt': receipt,
                **({'target': session['session_id']} if kind == 'session.stop' else {})}

    def response_headers(self, path, status, data):
        route = urlsplit(path).path
        if status != 200 or not isinstance(data, bytes):
            return {}
        if route == '/api/v1/sessions/preview':
            return {'X-Efantas-Preview': json.dumps({**self.preview_info,
                        **({'region_rect': self.preview_selected} if self.preview_selected else {}),
                        **({'server_instance_id': 'foreign'} if self.bad_preview else {})})}
        if route.startswith('/api/v1/evidence/'):
            headers = {'X-Efantas-Face-Safe': 'applied', 'X-Efantas-Face-Safe-Source': 'stored',
                       'X-Efantas-Evidence-Sha256': hashlib.sha256(self.jpeg).hexdigest(),
                       'X-Efantas-Evidence-Id': route.rsplit('/', 1)[1], 'X-Efantas-Run-Id': next(iter(self.runs))}
            if self.bad_safe_header:
                headers[self.bad_safe_header] = 'wrong'
            return headers
        return {}

    def route(self, method, path, body):
        route = urlsplit(path).path
        if route == '/api/v1/sessions/sources':
            status, data = super().route(method, path, body)
            data['screen']['monitors'] = [{'name': 'fixture', 'rect': [-160, 100, 160, 120]}]
            return status, data
        if route == '/api/v1/sessions' and method == 'POST':
            if self.camera_rejection is not None:
                return 400, {'code': 'source_invalid', 'message': _KO["text_0d2c576d4c9f"],
                             'details': {'cameras': self.camera_rejection}}
            if body.get('expected_server_instance_id') != self.server_id:
                return 409, {'code': 'server_instance_mismatch', 'message': _KO["text_94c5fb6f9af1"]}
            command = self.command('session.start', body, self.session)
            self.commands[body['command_id']] = command
            return (None, {}) if self.drop_session else (201, {'session': self.session, 'command': command})
        if route.endswith('/stop') and method == 'POST':
            self.session = {**self.session, 'state': 'stopped'}
            command = self.command('session.stop', body, self.session)
            self.commands[body['command_id']] = command
            return (None, {}) if self.drop_stop else (200, {'session': self.session, 'command': command})
        if route.startswith('/api/v1/commands/'):
            command = self.commands.get(route.rsplit('/', 1)[1])
            return (200, {'command': command}) if command else (404, {'code': 'command_not_found', 'message': _KO["text_400bfe8b41d2"]})
        if route == '/api/v1/sessions' and self.reset_sessions:
            return 200, {'sessions': []}
        if route.startswith('/api/v1/quick_answers/by-command/'):
            cid = route.rsplit('/', 1)[1]
            job = next((row for row in self.quick.values() if row['command_id'] == cid), None)
            if not job:
                return 404, {'code': 'command_not_found', 'message': _KO["text_852bf68e8e0b"]}
            return 200, {'quick_answer': job, 'command': {'command_id': cid, 'kind': 'quick_answer.start',
                'state': 'succeeded', 'server_instance_id': self.server_id, 'receipt': {'quick_answer_id': job['quick_answer_id']}}}
        if route == '/api/v1/sessions/preview':
            self.preview_body = copy.deepcopy(body)
            self.preview_selected = None
            if 'select' in body:
                px, py, pw, ph = body['select']
                self.preview_selected = [-160 + round(px / .5), 100 + round(py / .5), round(pw / .5), round(ph / .5)]
            return 200, self.jpeg
        if route.startswith('/api/v1/evidence/') and self.safe_error:
            return 409, {'code': 'face_safe_unavailable', 'message': _KO["text_64818a85bd73"], 'details': {'reason': 'anonymized_copy_missing', 'original_returned': False}}
        return super().route(method, path, body)


class VideoReceiptsTest(VideoTasksTest):
    def setUp(self):
        self.fixture = ReceiptFixture()
        self.temporary = tempfile.TemporaryDirectory()
        self.client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='receipt-fixture', transport_available=True),
                                 self.temporary.name, allow_search=True)

    def session_start(self):
        self.connect()
        self.client.startSession(json.dumps({'kind': 'screen', 'source': {'mode': 'full', 'monitor': 'all'}, 'consent': {'capture': True}}))
        self.wait(lambda: not self.client._requests)

    def reconnect(self):
        self.client.refreshCapabilities()
        self.wait(lambda: self.client.state['connection'] == 'ready' and not self.client._requests)

    def test_metadata_camera_rejection_uses_bound_server_list_without_retry(self):
        self.connect()
        self.fixture.camera_rejection = [{'device': 0, 'path': '/dev/video0', 'name': 'Synthetic capture camera'}]
        self.client.state['session_sources'] = {'camera': {'available': True, 'devices': [{'device': 1}]},
                                                'limits': {'fps': [1, 10]}}
        self.client.startSession(json.dumps({'kind': 'camera', 'source': {'device': 1}, 'consent': {'capture': True}}))
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['session_sources']['camera']['devices'], self.fixture.camera_rejection)
        self.assertEqual(self.client.state['session_sources']['limits'], {'fps': [1, 10]})
        self.assertEqual(self.client.state['session_error']['code'], 'source_invalid')
        self.assertIsNone(self.client._session_command)
        self.assertFalse(self.client.state['session_uncertain'])
        self.assertEqual(sum(m == 'POST' and p == '/api/v1/sessions' for m, p, _ in self.fixture.requests), 1)

    def test_invalid_camera_recovery_details_do_not_replace_previous_source(self):
        self.connect()
        self.fixture.camera_rejection = [{'device': 0, 'path': 'https://example.invalid/secret', 'name': 'invalid'}]
        previous = {'camera': {'available': True, 'devices': [{'device': 2, 'path': '/dev/video2'}]}}
        self.client.state['session_sources'] = copy.deepcopy(previous)
        self.client.startSession(json.dumps({'kind': 'camera', 'source': {'device': 2}, 'consent': {'capture': True}}))
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['session_sources'], previous)
        self.assertEqual(sum(m == 'POST' and p == '/api/v1/sessions' for m, p, _ in self.fixture.requests), 1)

    def test_read_timestamp_is_successful_get_only_and_snapshot_does_not_refresh_it(self):
        self.connect()
        self.wait(lambda: not self.client._requests)
        first = self.client.state['last_read_at']
        self.assertTrue(first and first.endswith('+00:00'))
        self.client.getState()
        self.assertEqual(self.client.state['last_read_at'], first)
        body = {'kind': 'screen', 'source': {'mode': 'full', 'monitor': 'all'},
                'consent': {'capture': True}, 'command_id': 'synthetic_timestamp',
                'expected_server_instance_id': self.fixture.server_id}
        self.client._request('POST', '/api/v1/sessions', lambda _data: None, body=body)
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['last_read_at'], first)
        self.client._request('GET', '/api/v1/sessions/sources', lambda _data: None)
        self.wait(lambda: not self.client._requests)
        second = self.client.state['last_read_at']
        self.assertNotEqual(first, second)
        def invalid(_data):
            raise ValueError('synthetic malformed business payload')
        self.client._request('GET', '/api/v1/sessions/sources', invalid)
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['last_read_at'], second)

    def test_session_start_and_stop_have_bound_ids_and_receipts(self):
        self.session_start()
        start = next(body for method, path, body in self.fixture.requests if method == 'POST' and path == '/api/v1/sessions')
        self.assertEqual(start['expected_server_instance_id'], self.fixture.server_id)
        self.assertTrue(start['command_id'])
        self.assertIsNone(self.client._session_command)
        self.client.stopSession()
        self.wait(lambda: not self.client._requests)
        stop = next(body for method, path, body in self.fixture.requests if method == 'POST' and path.endswith('/stop'))
        self.assertNotEqual(start['command_id'], stop['command_id'])
        self.assertEqual(stop['expected_server_instance_id'], self.fixture.server_id)
        self.assertEqual(self.client.state['session']['state'], 'stopped')
        self.assertFalse(self.client._session_journal.exists())

    def test_lost_session_response_survives_restart_and_recovers_without_post(self):
        self.fixture.drop_session = True
        self.session_start()
        command = copy.deepcopy(self.client._session_command)
        self.assertTrue(self.client.state['session_uncertain'])
        previous_client = self.client
        self.client.close()
        self.client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='receipt-fixture', transport_available=True), self.temporary.name, allow_search=True)
        self.connect()
        self.client.recoverSessionCommand()
        self.wait(lambda: self.client._session_command is None and not self.client._requests)
        self.assertEqual(self.client.state['session']['session_id'], self.fixture.session['session_id'])
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/sessions' for method, path, _ in self.fixture.requests), 1)
        self.assertTrue(any(path == '/api/v1/commands/' + command['command_id'] for _, path, _ in self.fixture.requests))

    def test_not_received_and_interrupted_have_different_outcomes(self):
        self.fixture.drop_session = True
        self.session_start(); command = self.client._session_command
        self.fixture.commands[command['command_id']]['state'] = 'interrupted'
        self.reconnect(); self.client.recoverSessionCommand()
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['session_command_status']['state'], 'interrupted')
        self.assertIs(self.client._session_command, command)
        self.client.selectSession(self.fixture.session['session_id'])
        self.assertTrue(self.client.state['session_uncertain'])
        self.fixture.commands.clear()
        self.client.recoverSessionCommand(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['session_command_status']['state'], 'not_received')
        self.assertIsNone(self.client._session_command)
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/sessions' for method, path, _ in self.fixture.requests), 1)

    def test_receipt_mismatches_never_clear_or_adopt_session(self):
        self.fixture.drop_session = True; self.session_start()
        command = self.client._session_command
        self.fixture.commands[command['command_id']]['receipt']['session_id'] = 'foreign_session'
        self.reconnect(); self.client.recoverSessionCommand(); self.wait(lambda: not self.client._requests)
        self.assertIs(self.client._session_command, command)
        self.assertIsNone(self.client.state['session'])
        self.assertEqual(self.client.state['error']['code'], 'invalid_response')

    def test_same_endpoint_restart_reads_old_receipt_and_requires_interrupted_ack(self):
        self.fixture.drop_session = True; self.session_start()
        previous_client = self.client
        command = copy.deepcopy(self.client._session_command)
        self.client.close()
        self.fixture.server_id = 'fixture_restarted'
        self.fixture.reset_sessions = True
        self.fixture.commands[command['command_id']]['state'] = 'interrupted'
        self.client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='receipt-fixture', transport_available=True), self.temporary.name, allow_search=True)
        self.connect(); self.client.recoverSessionCommand(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['session_command_status']['state'], 'interrupted')
        self.assertIsNotNone(self.client._session_command)
        self.assertIsNone(self.client.state['session'])
        with patch('deploy.desktop_preview.photo_tasks.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes):
            self.client.acknowledgeInterruptedSessionCommand()
        self.assertIsNone(self.client._session_command)
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/sessions' for method, path, _ in self.fixture.requests), 1)

    def test_succeeded_old_server_receipt_is_not_adopted_as_current_session(self):
        self.fixture.drop_session = True; self.session_start()
        previous_client = self.client; self.client.close()
        self.fixture.server_id = 'fixture_restarted'; self.fixture.reset_sessions = True
        self.client = PhotoTasks(SimpleNamespace(origin=self.fixture.origin, identity='receipt-fixture', transport_available=True), self.temporary.name, allow_search=True)
        self.connect(); self.client.recoverSessionCommand(); self.wait(lambda: not self.client._requests)
        self.assertIsNone(self.client._session_command)
        self.assertIsNone(self.client.state['session'])
        self.assertTrue(self.client.state['session_command_status']['previous_server'])
        self.assertFalse(any(path == '/api/v1/sessions/' + self.fixture.session['session_id'] for _, path, _ in self.fixture.requests))

    def test_first_setup_mutation_guard_blocks_session_start_and_stop_without_post(self):
        self.connect(); self.client.state['session'] = self.fixture.session
        self.client.mutation_guard = lambda: _KO["text_abea39355d51"]
        before = len(self.fixture.requests)
        self.client.startSession('{"kind":"screen","source":{"mode":"full"},"consent":{"capture":true}}')
        self.client.stopSession()
        self.assertEqual(self.client.state['error']['code'], 'setup_in_progress')
        self.assertEqual(len(self.fixture.requests), before)
        self.assertIsNone(self.client._session_command)
        state = json.loads(self.client.getState())
        self.assertFalse(state['can_write'])
        self.assertIn(_KO["text_d2c3ffde6b77"], state['mutation_blocker'])

    def test_session_recovery_journal_keeps_ids_and_digest_without_capture_source(self):
        self.connect(); self.fixture.drop_session = True
        private_source = '/native/private-capture-source.mp4'
        self.client.startSession(json.dumps({'kind': 'camera', 'source': {'file': private_source}, 'consent': {'capture': True}}))
        self.wait(lambda: not self.client._requests)
        journal = self.client._session_journal.read_text()
        self.assertNotIn(private_source, journal)
        row = json.loads(journal)
        self.assertEqual(row['journal_version'], 2)
        self.assertEqual(set(row['body']), {'kind', 'command_id', 'expected_server_instance_id'})
        self.assertEqual(len(row['request_sha256']), 64)

    def test_stop_journal_does_not_overwrite_analysis_command_and_recovers(self):
        self.session_start()
        old = {'kind': 'start', 'command_id': 'analysis_pending', 'server_instance_id': self.fixture.server_id}
        self.client._command = old
        self.fixture.drop_stop = True
        self.client.stopSession(); self.wait(lambda: not self.client._requests)
        self.assertIs(self.client._command, old)
        self.reconnect(); self.client.recoverSessionCommand(); self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['session']['state'], 'stopped')
        self.assertIs(self.client._command, old)
        self.assertEqual(sum(method == 'POST' and path.endswith('/stop') for method, path, _ in self.fixture.requests), 1)
        self.client._command = None

    def test_safe_export_saves_only_verified_exact_bytes_and_keeps_path_native(self):
        self.prepare(start=True)
        evidence = self.client.state['evidence'][0]
        target = Path(self.temporary.name) / 'native-only-private-filename.jpg'
        with patch('deploy.desktop_preview.photo_tasks.QFileDialog.getSaveFileName', return_value=(str(target), '')):
            self.client.exportEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
        self.assertEqual(target.read_bytes(), self.fixture.jpeg)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(target.name, self.client.getState())
        self.assertTrue(any(path == evidence['uri'] + '?face_safe=1' for _, path, _ in self.fixture.requests))

    def test_export_headers_checksum_and_409_fail_closed_before_save_dialog(self):
        self.prepare(start=True); evidence = self.client.state['evidence'][0]
        for header in ('X-Efantas-Face-Safe', 'X-Efantas-Face-Safe-Source', 'X-Efantas-Evidence-Sha256', 'X-Efantas-Evidence-Id', 'X-Efantas-Run-Id'):
            self.fixture.bad_safe_header = header
            with patch('deploy.desktop_preview.photo_tasks.QFileDialog.getSaveFileName') as chooser:
                self.client.exportEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
                chooser.assert_not_called()
            self.assertEqual(self.client.state['error']['code'], 'evidence_invalid')
        self.fixture.bad_safe_header = None; self.fixture.safe_error = True
        with patch('deploy.desktop_preview.photo_tasks.QFileDialog.getSaveFileName') as chooser:
            self.client.exportEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
            chooser.assert_not_called()
        self.assertEqual(self.client.state['error']['code'], 'face_safe_unavailable')
        self.assertEqual(sum(path == evidence['uri'] for _, path, _ in self.fixture.requests), 0)

    def test_selection_change_during_save_dialog_prevents_write(self):
        self.prepare(start=True); evidence = self.client.state['evidence'][0]
        target = Path(self.temporary.name) / 'should-not-exist.jpg'
        def choose(*_):
            self.client._epoch += 1
            return str(target), ''
        with patch('deploy.desktop_preview.photo_tasks.QFileDialog.getSaveFileName', side_effect=choose):
            self.client.exportEvidence(evidence['evidence_id']); self.wait(lambda: not self.client._requests)
        self.assertFalse(target.exists())

    def test_preview_selection_is_click_only_coordinates_checked_and_pixels_native(self):
        self.connect(); self.client.refreshSessionSources(); self.wait(lambda: not self.client._requests)
        self.assertFalse(any(path == '/api/v1/sessions/preview' for _, path, _ in self.fixture.requests))
        # Patch only the user's modal selection; HTTP and metadata validation run.
        real_load = __import__('deploy.desktop_preview.photo_tasks', fromlist=['_local_module'])._local_module
        def load(name):
            module = real_load(name)
            if name == 'screen_region':
                module.choose_region = lambda image: [5, 10, 20, 25]
            return module
        with patch('deploy.desktop_preview.photo_tasks._local_module', side_effect=load):
            self.client.chooseScreenRegion(json.dumps({'source': {'mode': 'full', 'monitor': 'fixture'}, 'consent': {'capture': True}}))
            self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['screen_region']['rect'], [-150, 120, 40, 50])
        previews = [body for method, path, body in self.fixture.requests if path == '/api/v1/sessions/preview']
        self.assertEqual(len(previews), 2)
        self.assertEqual(previews[-1]['select'], [5, 10, 20, 25])
        self.assertTrue(all(row['expected_server_instance_id'] == self.fixture.server_id for row in previews))
        self.assertNotIn('data:image', self.client.getState())
        self.assertFalse(any(method == 'POST' and path == '/api/v1/sessions' for method, path, _ in self.fixture.requests))

    def test_preview_requires_consent_and_foreign_header_blocks_picker(self):
        self.connect(); self.client.refreshSessionSources(); self.wait(lambda: not self.client._requests)
        self.client.chooseScreenRegion('{"source":{"mode":"full"},"consent":{"capture":false}}')
        self.assertFalse(any(path == '/api/v1/sessions/preview' for _, path, _ in self.fixture.requests))
        self.fixture.bad_preview = True
        self.client.chooseScreenRegion('{"source":{"mode":"full"},"consent":{"capture":true}}')
        self.wait(lambda: not self.client._requests)
        self.assertEqual(self.client.state['error']['code'], 'evidence_invalid')
        self.assertIsNone(self.client.state['screen_region'])

    def test_native_canvas_drag_accounts_for_letterboxing_and_reverse_drag(self):
        headers = {'content-type': 'image/jpeg', 'x-efantas-preview': json.dumps(self.fixture.preview_info)}
        image, _ = checked_preview(self.fixture.jpeg, headers, self.fixture.server_id, {'mode': 'full'})
        canvas = RegionCanvas(image, lambda *_: None)
        canvas.resize(800, 700); canvas.show(); self.app.processEvents()
        rect = canvas.image_rect(); scale = rect.width() / 80
        start = QPoint(round(rect.x() + 60 * scale), round(rect.y() + 50 * scale))
        end = QPoint(round(rect.x() + 20 * scale), round(rect.y() + 10 * scale))
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(canvas.selection(), [20, 10, 40, 40])
        canvas.close(); canvas.deleteLater()

    def test_quick_answer_recovers_by_command_without_list_or_repaid_post(self):
        self.connect(); self.client.state['input'] = self.fixture.input
        self.client.quoteQuickAnswer(_KO["text_505bd4950d1d"]); self.wait(lambda: not self.client._requests)
        self.fixture.drop_quick = True
        self.client.startQuickAnswer(json.dumps({'consent': {'external_send': True}, 'expected_quote_id': self.client.state['quick_quote']['quote_id']}))
        self.wait(lambda: not self.client._requests)
        cid = self.client._command['command_id']
        self.reconnect(); self.client.recoverQuickAnswerCommand(); self.wait(lambda: not self.client._requests)
        self.assertIsNone(self.client._command)
        self.assertTrue(any(path == '/api/v1/quick_answers/by-command/' + cid for _, path, _ in self.fixture.requests))
        self.assertEqual(sum(method == 'POST' and path == '/api/v1/quick_answers' for method, path, _ in self.fixture.requests), 1)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(VideoReceiptsTest(name) for name in VideoReceiptsTest.__dict__ if name.startswith('test_'))


if __name__ == '__main__':
    unittest.main()
