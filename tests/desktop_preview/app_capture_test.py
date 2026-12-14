"""Synthetic app frames only: consent, bounded transport, recovery and shutdown."""
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.app_capture import checked_ingest, checked_region, crop_frame, encode_frame
from deploy.desktop_preview.photo_tasks import PhotoTasks


class Fixture:
    def __init__(self):
        self.server_id = 'capture_fixture'; self.requests = []; self.commands = {}
        self.session = None; self.drop_start = False; self.delay_frame = 0
        self.swap_frame = False; self.concurrent = 0; self.max_concurrent = 0
        self.token = 'synthetic-token-never-written-1234'; self.accepted = 0
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self): self.serve('GET')
            def do_POST(self): self.serve('POST')
            def serve(self, method):
                payload = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                body = json.loads(payload) if self.headers.get('Content-Type') == 'application/json' else payload
                fixture.requests.append((method, self.path, body))
                if self.path.endswith('/frames'):
                    fixture.concurrent += 1; fixture.max_concurrent = max(fixture.max_concurrent, fixture.concurrent)
                    time.sleep(fixture.delay_frame)
                    self_token = self.headers.get('X-Efantas-Session-Token')
                    if self_token != fixture.token:
                        status, data = 403, {'code': 'session_token_invalid', 'message': 'synthetic rejection'}
                    else:
                        fixture.accepted += 1
                        fixture.session.update(state='active', frames=fixture.accepted, buffered=fixture.accepted)
                        status, data = 200, {'accepted': True, 'seq': fixture.accepted, 'width': 128, 'height': 128}
                    fixture.concurrent -= 1
                elif method == 'POST' and self.path == '/api/v1/sessions':
                    cid = body['command_id']
                    fixture.session = fixture.session or {'session_id': 'session_fixture', 'input_id': 'input_fixture',
                        'kind': body['kind'], 'state': 'starting', 'server_instance_id': fixture.server_id,
                        'frames': 0, 'buffered': 0, 'width': 0, 'height': 0, 'buffer_s': 15}
                    command = fixture.commands.setdefault(cid, {'command_id': cid, 'kind': 'session.start',
                        'server_instance_id': fixture.server_id, 'state': 'succeeded',
                        'receipt': {'session_id': 'session_fixture', 'input_id': 'input_fixture'}})
                    status, data = 200, {'session': fixture.session, 'command': command, 'ingest': fixture.ingest()}
                    if fixture.drop_start:
                        fixture.drop_start = False; self.close_connection = True; return
                elif method == 'POST' and self.path.endswith('/stop'):
                    fixture.session['state'] = 'stopped'
                    command = {'command_id': body['command_id'], 'kind': 'session.stop', 'server_instance_id': fixture.server_id,
                        'state': 'succeeded', 'target': 'session_fixture', 'receipt': {'session_id': 'session_fixture'}}
                    fixture.commands[body['command_id']] = command
                    status, data = 200, {'session': fixture.session, 'command': command}
                elif self.path.startswith('/api/v1/commands/'):
                    command = fixture.commands.get(self.path.rsplit('/', 1)[-1])
                    status, data = (200, {'command': command}) if command else (404, {'code': 'command_not_found'})
                elif self.path == '/api/v1/sessions/session_fixture':
                    status, data = 200, {'session': fixture.session}
                else:
                    status, data = 404, {'code': 'fixture_not_found', 'message': 'unused synthetic route'}
                sid = 'changed_server' if fixture.swap_frame and self.path.endswith('/frames') else fixture.server_id
                envelope = {'api_version': 'efantas.api/v0', 'server_instance_id': sid,
                            'data' if status < 400 else 'error': data}
                raw = json.dumps(envelope).encode(); self.send_response(status)
                self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                try: self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError): pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.origin = 'http://127.0.0.1:' + str(self.server.server_port)

    def ingest(self):
        return {'method': 'POST', 'path': '/api/v1/sessions/session_fixture/frames', 'content_type': 'image/jpeg',
                'token_header': 'X-Efantas-Session-Token', 'token': self.token,
                'max_bytes': 4194304, 'max_side': 1920, 'max_fps': 5.0}

    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)


class CaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.fixture = Fixture(); self.temp = tempfile.TemporaryDirectory()
        api = SimpleNamespace(origin=self.fixture.origin, identity=self.fixture.origin, transport_available=True)
        self.client = PhotoTasks(api, self.temp.name, allow_search=True)
        self.client.state.update(supported=True, connection='ready', can_write=True, server_instance_id=self.fixture.server_id,
            capabilities={'sessions': {'kinds': ['camera', 'screen'], 'screen_modes': ['full', 'region', 'window'],
                         'app_capture': {'supported': True}}, 'commands': {'kinds': ['session.start', 'session.stop']}})
        self.capture = self.client.app_capture
        # A dummy Qt source avoids reading any real camera, screen or user file.
        self.capture._source = SimpleNamespace(stop=lambda: None, deleteLater=lambda: None)
        self.capture.state.update(status='preview', revision=1, selection={'id': 'synthetic', 'kind': 'camera', 'label': 'synthetic camera'},
            preview='data:image/jpeg;base64,c3ludGhldGlj', preview_size={'width': 128, 'height': 128})
        self.image = QImage(128, 128, QImage.Format.Format_RGB32); self.image.fill(QColor('blue'))

    def tearDown(self):
        self.client.close(); self.pump(.1); self.fixture.close(); self.temp.cleanup()

    def pump(self, seconds=.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents(); time.sleep(.005)

    def wait(self, predicate, seconds=3):
        end = time.monotonic() + seconds
        while not predicate() and time.monotonic() < end: self.pump(.01)
        self.assertTrue(predicate())

    def start(self):
        self.client.startAppCaptureSession(json.dumps({'revision': 1, 'fps': 5, 'buffer_s': 15, 'consent': {'capture': True}}))

    def encode(self):
        self.capture._latest = self.image; self.capture._sample()

    def test_a_removed_screen_reaches_the_capture_without_a_page_callable_method(self):
        # QApplication outlives the window, so its screenRemoved reaches the handler through an unpublished child: the
        # handler is not a method the page can call (a page call with a non-screen argument crashed the app), and the
        # connection goes with the capture.
        from PySide6.QtCore import QCoreApplication, QEvent
        meta = self.capture.metaObject()
        self.assertNotIn('_screen_removed', [meta.method(i).name().data().decode() for i in range(meta.methodCount())])
        screen, seen = self.app.primaryScreen(), []
        api = SimpleNamespace(origin=self.fixture.origin, identity=self.fixture.origin, transport_available=True)
        other = PhotoTasks(api, self.temp.name, allow_search=True); other.close()
        for capture, name in ((self.capture, 'kept'), (other.app_capture, 'gone')):
            capture._sampled_screen = screen
            capture.halt = lambda message, name=name: seen.append((name, 'halt'))
            capture.refreshSources = lambda name=name: seen.append((name, 'refresh'))
        other.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.screenRemoved.emit(screen)
        del self.capture.halt, self.capture.refreshSources
        self.assertEqual(seen, [('kept', 'halt'), ('kept', 'refresh')])

    def test_crop_and_jpeg_contain_only_selected_region(self):
        image = QImage(256, 128, QImage.Format.Format_RGB32); image.fill(QColor('red'))
        for x in range(128, 256):
            for y in range(128): image.setPixelColor(x, y, QColor('blue'))
        jpeg, thumb, width, height, sw, sh = encode_frame(image, [.5, 0, .5, 1])
        decoded = QImage.fromData(jpeg); self.assertEqual((width, height), (128, 128))
        self.assertGreater(decoded.pixelColor(64, 64).blue(), 200)
        self.assertLess(decoded.pixelColor(64, 64).red(), 30)
        self.assertEqual((sw, sh), (256, 128)); self.assertLess(len(thumb), 100000)
        for rect in [[-.1, 0, .5, 1], [0, 0, float('nan'), 1], [0, 0, .1, .1], [0, 0, True, 1]]:
            with self.assertRaises(ValueError): crop_frame(image, rect)

    def test_ingest_cannot_redirect_frame_or_token(self):
        data = {'session': {'session_id': 'session_fixture', 'state': 'starting', 'server_instance_id': 'capture_fixture'}, 'ingest': self.fixture.ingest()}
        self.assertEqual(checked_ingest(data, 'session_fixture', 'capture_fixture')['path'], self.fixture.ingest()['path'])
        for key, value in [('path', 'https://invalid.example/frames'), ('path', '/api/v1/sessions/other/frames'),
                           ('token_header', 'Authorization'), ('token', 'x\r\nHeader: bad'), ('max_bytes', True), ('max_fps', float('inf'))]:
            changed = copy.deepcopy(data); changed['ingest'][key] = value
            with self.assertRaises(ValueError): checked_ingest(changed, 'session_fixture', 'capture_fixture')

    def test_fresh_consent_revision_preview_and_server_capability_required(self):
        for value in [{'revision': 0, 'fps': 5, 'buffer_s': 15, 'consent': {'capture': True}},
                      {'revision': 1, 'fps': float('nan'), 'buffer_s': 15, 'consent': {'capture': True}},
                      {'revision': 1, 'fps': 5, 'buffer_s': 15, 'consent': {'capture': False}}]:
            self.client.startAppCaptureSession(json.dumps(value))
        self.client.state['capabilities']['sessions']['app_capture']['supported'] = False; self.start()
        self.assertEqual(self.fixture.requests, [])

    def test_local_preview_and_crop_do_not_contact_server(self):
        self.encode(); self.wait(lambda: not self.capture._worker_busy)
        self.capture.setRegion(json.dumps([0, 0, .5, 1]))
        self.assertEqual(self.capture.state['revision'], 2); self.assertEqual(self.fixture.requests, [])
        self.start(); self.assertEqual(self.fixture.requests, [])

    def test_single_frame_request_no_hidden_queue_and_token_never_in_state(self):
        self.start(); self.wait(lambda: self.capture._binding is not None)
        self.fixture.delay_frame = .2
        self.encode(); self.wait(lambda: self.capture._reply is not None)
        for _ in range(30): self.encode()
        self.assertGreaterEqual(self.capture.state['frames_skipped'], 30)
        self.wait(lambda: self.capture.state['frames_sent'] == 1)
        self.assertEqual(self.fixture.max_concurrent, 1)
        self.assertEqual(len([r for r in self.fixture.requests if r[1].endswith('/frames')]), 1)
        self.assertNotIn(self.fixture.token, self.capture.getState()); self.assertNotIn(self.fixture.token, self.client.getState())
        self.assertFalse(list(Path(self.temp.name).glob('*.jpg')))

    def test_lost_start_recovers_same_command_only_after_explicit_click(self):
        self.fixture.drop_start = True; self.start()
        self.wait(lambda: not self.client.busy)
        self.assertIsNone(self.capture._binding); self.assertEqual(self.fixture.accepted, 0)
        cid = self.client._session_command['command_id']; path = self.client._session_journal
        journal = path.read_text(); self.assertNotIn(self.fixture.token, journal); self.assertNotIn('synthetic camera', journal)
        self.client.state['connection'] = 'ready'; self.client.recoverSessionCommand()
        self.wait(lambda: self.client._session_command is None)
        self.assertIsNone(self.capture._binding); self.assertEqual(self.fixture.accepted, 0)
        self.client.recoverAppCaptureToken(); self.wait(lambda: self.capture._binding is not None)
        starts = [r[2] for r in self.fixture.requests if r[:2] == ('POST', '/api/v1/sessions')]
        self.assertEqual(len(starts), 2); self.assertEqual(starts[0], starts[1]); self.assertEqual(starts[1]['command_id'], cid)
        self.assertFalse(path.exists()); self.encode(); self.wait(lambda: self.fixture.accepted == 1)

    def test_stop_turns_off_local_source_before_server_confirmation(self):
        self.start(); self.wait(lambda: self.capture._binding is not None)
        self.capture.stopCapture()
        self.assertIsNone(self.capture._binding); self.assertIsNone(self.capture._source)
        self.assertFalse(self.capture.timer.isActive())
        self.wait(lambda: self.client.state['session']['state'] == 'stopped')
        self.assertEqual(self.capture.state['status'], 'idle'); self.assertIsNone(self.capture._ingest)

    def test_changed_server_frame_response_stops_transmission(self):
        self.start(); self.wait(lambda: self.capture._binding is not None)
        self.fixture.swap_frame = True; self.encode()
        self.wait(lambda: self.capture._binding is None)
        self.assertEqual(self.capture.state['frames_sent'], 0); self.assertFalse(self.capture.timer.isActive())

    def test_source_stop_discards_authority_and_prevents_recovery(self):
        self.fixture.drop_start = True; self.start(); self.wait(lambda: not self.client.busy)
        self.capture.endPreview(); self.client.state['connection'] = 'ready'; self.client.recoverAppCaptureToken()
        self.assertEqual(self.client.state['error']['code'], 'capture_recovery_unavailable')
        self.assertEqual(len([r for r in self.fixture.requests if r[:2] == ('POST', '/api/v1/sessions')]), 1)

    def test_global_stop_targets_owned_session_even_when_another_row_is_selected(self):
        self.start(); self.wait(lambda: self.capture._binding is not None)
        original = dict(self.client.state['session'])
        other = {**original, 'session_id': 'other_session', 'input_id': 'other_input', 'state': 'active'}
        self.client.state.update(session=other, sessions=[original, other])
        self.capture.stopCapture(); self.wait(lambda: self.fixture.session['state'] == 'stopped')
        self.wait(lambda: self.client._session_command is None)
        self.assertEqual(self.client.state['session']['session_id'], 'other_session')
        self.assertTrue(any(path == '/api/v1/sessions/session_fixture/stop' for _, path, _ in self.fixture.requests))
        self.assertFalse(any(path == '/api/v1/sessions/other_session/stop' for _, path, _ in self.fixture.requests))

    def test_no_frames_timeout_clears_preview_and_releases_source(self):
        self.capture._opened_at = time.monotonic() - 9
        self.capture._latest = QImage(); self.capture._sample()
        self.assertIsNone(self.capture._source); self.assertIsNone(self.capture.state['preview'])
        self.assertEqual(self.capture.state['error']['code'], 'capture_no_frames')


if __name__ == '__main__': unittest.main()
