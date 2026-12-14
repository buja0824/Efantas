"""Actual Qt HTTP language diagnostics; no models or operational server are used."""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "language_diagnostics_test.json").read_text(encoding="utf-8")
)

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import tempfile
import threading
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from deploy.desktop_preview import app_locale
from deploy.desktop_preview.photo_tasks import API_VERSION, PhotoTasks
from qt_test_isolation import isolate_qt_paths


LANGUAGES = {'request_header': 'Accept-Language', 'response_header': 'Content-Language',
             'source': 'ko', 'fallback': ['en', 'ko'], 'current': 'en',
             'languages': [{'language': 'ko', 'name': _KO["text_ea3252281bc3"], 'reviewed': True},
                           {'language': 'en', 'name': 'English', 'reviewed': False},
                           {'language': 'zh-Hans', 'name': '简体中文', 'reviewed': False}]}
CONTRACTS = {kind: f'efantas.{kind}/v0' for kind in ('task', 'plan', 'run', 'data', 'evidence')}


class Api(QObject):
    connectionChanged = Signal(str)

    def __init__(self, origin):
        super().__init__()
        self.origin, self.identity = origin, 'fixture-language'
        self.transport_available = True


class Fixture:
    def __init__(self):
        self.requests, self.responses, self.gates, self.entered = [], {}, {}, {}
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                language = self.headers.get('Accept-Language')
                fixture.requests.append({'method': 'GET', 'path': self.path, 'language': language})
                fixture.entered.setdefault(self.path, threading.Event()).set()
                gate = fixture.gates.get(self.path)
                if gate is not None and not gate.wait(5):
                    return
                response = fixture.responses.get(self.path, {})
                data = ({'contracts': CONTRACTS, 'languages': copy.deepcopy(LANGUAGES)}
                        if self.path == '/api/v1/capabilities' else
                        {'runs': []} if self.path == '/api/v1/runs?limit=30' else {'original': _KO["text_69555fb8743e"]})
                envelope = response.get('envelope', {'api_version': API_VERSION,
                    'server_instance_id': response.get('server_id', 'fixture_server'),
                    'data': response.get('data', data)})
                raw = json.dumps(envelope, ensure_ascii=False).encode('utf-8')
                self.send_response(response.get('status', 200))
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                header = response.get('header', language)
                if header is not None:
                    self.send_header('Content-Language', header)
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f'http://127.0.0.1:{self.server.server_port}'

    def close(self):
        for gate in self.gates.values():
            gate.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class LanguageDiagnosticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = tempfile.TemporaryDirectory(prefix='efantas-language-qt-')
        isolate_qt_paths(cls.storage.name)
        cls.addClassCleanup(cls.storage.cleanup)
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_language = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', self.previous_language)
        app_locale.set_language('ko')
        self.fixture = Fixture()
        self.addCleanup(self.fixture.close)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.api = Api(self.fixture.origin)
        self.client = PhotoTasks(self.api, self.temporary.name)
        self.addCleanup(self.client.close)
        self.signals, self.callbacks = [], []
        self.client.languageDiagnosticsChanged.connect(lambda raw: self.signals.append(json.loads(raw)))

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('Local fixture did not complete')

    def idle(self):
        deadline = time.monotonic() + .05
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)

    def diagnosis(self):
        return json.loads(self.client.getLanguageDiagnostics())

    def read(self, suffix='value', **kwargs):
        self.client._request('GET', '/api/v1/fixture/' + suffix, self.callbacks.append, **kwargs)

    def complete(self):
        self.wait(lambda: not self.client._requests)

    def test_real_capability_shape_updates_separate_replayable_snapshot(self):
        app_locale.set_language('en')
        self.client.refreshCapabilities()
        self.complete()
        diagnosis = self.diagnosis()
        self.assertEqual(diagnosis['response_language'], 'en')
        self.assertEqual(diagnosis['server_languages'], ['ko', 'en', 'zh-Hans'])
        self.assertEqual(self.signals[-1], diagnosis)
        self.assertEqual(set(diagnosis), {'version', 'revision', 'response_language', 'server_languages'})
        self.assertEqual(self.client.state['capabilities']['languages'], LANGUAGES)
        self.assertNotIn('language_diagnostics', self.client.state)
        self.assertEqual([request['path'] for request in self.fixture.requests],
                         ['/api/v1/capabilities', '/api/v1/runs?limit=30'])
        before = copy.deepcopy(self.fixture.requests)
        for language in ('ko', 'en', 'ko'):
            app_locale.set_language(language)
            self.diagnosis()
            self.client.getState()
            self.idle()
        self.assertEqual(self.fixture.requests, before)

    def test_late_reply_cannot_replace_a_newer_response_language(self):
        slow = '/api/v1/fixture/slow'
        self.fixture.gates[slow] = threading.Event()
        self.read('slow')
        self.wait(lambda: self.fixture.entered.get(slow, threading.Event()).is_set())
        app_locale.set_language('en')
        self.read('new')
        self.wait(lambda: self.diagnosis()['response_language'] == 'en')
        newer = self.diagnosis()
        self.fixture.gates[slow].set()
        self.complete()
        self.assertEqual(self.diagnosis(), newer)
        self.assertEqual([request['language'] for request in self.fixture.requests], ['ko', 'en'])
        self.assertEqual(len(self.callbacks), 2)

    def test_offline_reset_retires_inflight_diagnostic_without_reposting(self):
        self.read()
        self.complete()
        self.assertEqual(self.diagnosis()['response_language'], 'ko')
        slow = '/api/v1/fixture/slow'
        self.fixture.gates[slow] = threading.Event()
        self.read('slow')
        self.wait(lambda: self.fixture.entered.get(slow, threading.Event()).is_set())
        self.api.connectionChanged.emit(json.dumps({'status': 'offline', 'stream': 'fixture'}))
        reset = self.diagnosis()
        self.assertIsNone(reset['response_language'])
        self.assertIsNone(reset['server_languages'])
        self.fixture.gates[slow].set()
        self.complete()
        self.assertEqual(self.diagnosis(), reset)
        self.assertEqual(len(self.fixture.requests), 2)
        self.assertEqual(len(self.callbacks), 2)

    def test_pending_capabilities_still_supply_support_after_a_newer_ordinary_get(self):
        path = '/api/v1/capabilities'
        self.fixture.gates[path] = threading.Event()
        self.client.refreshCapabilities()
        self.wait(lambda: self.fixture.entered.get(path, threading.Event()).is_set())
        app_locale.set_language('en')
        self.read('newer')
        self.wait(lambda: self.diagnosis()['response_language'] == 'en')
        self.assertIsNone(self.diagnosis()['server_languages'])
        self.fixture.gates[path].set()
        self.complete()
        self.assertEqual(self.diagnosis()['response_language'], 'en')
        self.assertEqual(self.diagnosis()['server_languages'], ['ko', 'en', 'zh-Hans'])
        self.assertEqual(len(self.fixture.requests), 3)

    def test_connection_identity_replacement_clears_snapshot_and_ignores_old_reply(self):
        self.read()
        self.complete()
        slow = '/api/v1/fixture/slow'
        self.fixture.gates[slow] = threading.Event()
        self.read('slow')
        self.wait(lambda: self.fixture.entered.get(slow, threading.Event()).is_set())
        self.api.identity = 'other-fixture-server'
        reset = self.diagnosis()
        self.assertIsNone(reset['response_language'])
        self.fixture.gates[slow].set()
        self.complete()
        self.assertEqual(self.diagnosis(), reset)

    def test_server_instance_mismatch_clears_both_diagnostics(self):
        self.client.refreshCapabilities()
        self.complete()
        self.fixture.responses['/api/v1/fixture/new-server'] = {'server_id': 'different_server', 'header': 'en'}
        self.read('new-server')
        self.complete()
        self.assertEqual(self.client.state['server_instance_id'], 'fixture_server')
        self.assertIsNone(self.diagnosis()['response_language'])
        self.assertIsNone(self.diagnosis()['server_languages'])
        self.assertEqual(self.callbacks, [])

    def test_arbitrary_or_missing_headers_are_not_forwarded(self):
        for index, header in enumerate(('http://private.invalid:1234', '<script>en</script>',
                                        'arbitrary-response-secret', 'en_US', 'x' * 256, None)):
            path = '/api/v1/fixture/header-' + str(index)
            self.fixture.responses[path] = {'header': header}
            self.read('header-' + str(index))
            self.complete()
            self.assertIsNone(self.diagnosis()['response_language'])
            self.assertNotIn(str(header), json.dumps(self.diagnosis()))
        self.assertEqual(len(self.callbacks), 6)

    def test_malformed_capability_advertisement_clears_support_without_changing_raw_data(self):
        self.client.refreshCapabilities()
        self.complete()
        self.assertEqual(self.diagnosis()['server_languages'], ['ko', 'en', 'zh-Hans'])
        malformed = copy.deepcopy(LANGUAGES)
        malformed['languages'][1]['language'] = 'http://private.invalid'
        data = {'contracts': CONTRACTS, 'languages': malformed}
        self.fixture.responses['/api/v1/capabilities'] = {'data': data}
        self.client.refreshCapabilities()
        self.complete()
        self.assertIsNone(self.diagnosis()['server_languages'])
        self.assertEqual(self.client.state['capabilities']['languages'], malformed)

    def test_valid_error_reports_language_without_rewriting_message_or_consent(self):
        error = {'code': 'fixture_error', 'message': _KO["text_f3cb2ccbf9a4"], 'retryable': False,
                 'details': {'original': 'untouched'}}
        self.fixture.responses['/api/v1/fixture/error'] = {'status': 400, 'header': 'en',
            'envelope': {'api_version': API_VERSION, 'server_instance_id': 'fixture_server', 'error': error}}
        approval = ('task', 'plan', 1, 'fixture_server', 0)
        self.client._approval = approval
        self.read('error')
        self.complete()
        self.assertEqual(self.client.state['error'], error)
        self.assertEqual(self.client.state['message'], error['message'])
        self.assertEqual(self.client._approval, approval)
        self.assertEqual(self.diagnosis()['response_language'], 'en')
        self.assertEqual(self.callbacks, [])

    def test_invalid_api_envelope_clears_previously_verified_language(self):
        self.read()
        self.complete()
        self.fixture.responses['/api/v1/fixture/bad'] = {'header': 'en', 'envelope': {'unrelated': 'data'}}
        self.read('bad')
        self.complete()
        self.assertIsNone(self.diagnosis()['response_language'])
        self.assertEqual(self.client.state['error']['code'], 'invalid_response')

    def test_stale_selection_reply_and_closed_client_cannot_publish_diagnostics(self):
        slow = '/api/v1/fixture/slow'
        self.fixture.gates[slow] = threading.Event()
        self.read('slow', epoch=self.client._epoch)
        self.wait(lambda: self.fixture.entered.get(slow, threading.Event()).is_set())
        self.client._epoch += 1
        self.fixture.gates[slow].set()
        self.complete()
        self.assertEqual(self.callbacks, [])
        self.assertEqual(self.diagnosis()['revision'], 0)
        self.read('current')
        self.complete()
        self.client.close()
        self.assertIsNone(self.diagnosis()['response_language'])

    def test_local_metadata_helpers_reject_invalid_shapes(self):
        self.assertEqual(app_locale.response_language({'Content-Language': 'en, ko'}), 'en')
        for value in (None, [], {'Content-Language': 123}, {'Content-Language': '<script>'}):
            self.assertIsNone(app_locale.response_language(value))
        for value in (None, [], {}, dict(LANGUAGES, languages=[]),
                      dict(LANGUAGES, languages=[{'language': 'ko'}, {'language': 'ko'}]),
                      dict(LANGUAGES, languages=['ko']),
                      dict(LANGUAGES, response_header='Arbitrary-Secret')):
            self.assertIsNone(app_locale.server_language_codes(value))

    def test_actual_webchannel_replays_prior_http_response_and_resets_in_settings_locale(self):
        # These flags apply only to this synthetic offscreen test process.
        os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu --no-sandbox')
        os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')
        from pathlib import Path
        from PySide6.QtCore import QEvent, QUrl
        from PySide6.QtWebChannel import QWebChannel
        from PySide6.QtWebEngineWidgets import QWebEngineView
        app_locale.set_language('en')
        self.client.refreshCapabilities()
        self.complete()
        self.assertEqual(len(self.fixture.requests), 2)
        view = QWebEngineView()
        channel = QWebChannel(view.page())
        channel.registerObject('photoTasks', self.client)
        view.page().setWebChannel(channel)
        loaded = []
        view.loadFinished.connect(loaded.append)
        def close_view():
            view.close()
            view.deleteLater()
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()
        self.addCleanup(close_view)
        assets = Path(__file__).resolve().parents[2] / 'deploy/ops_web/static/desktop'
        # setHtml encodes its entire input in a data URL with Chromium's 2 MB
        # limit. Load a tiny disposable document that references the real assets
        # instead, so catalog growth cannot silently prevent WebChannel startup.
        scripts = ''.join('<script src="' + (assets / path).as_uri() + '"></script>'
                          for path in ('platform.js', 'locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js'))
        document = Path(self.temporary.name) / 'locale-webchannel.html'
        document.write_text('<!doctype html><html><head><script src="qrc:///qtwebchannel/qwebchannel.js"></script>'
                            + scripts + '</head><body></body></html>', encoding='utf-8')
        view.load(QUrl.fromLocalFile(str(document)))
        self.wait(lambda: bool(loaded))
        self.assertTrue(loaded[-1])

        def javascript(expression):
            result = []
            view.page().runJavaScript(expression, result.append)
            self.wait(lambda: bool(result))
            return result[0]

        self.wait(lambda: javascript("Boolean(window.EfantasLocale?.diagnostics().response_language)"))
        diagnosis = json.loads(javascript('JSON.stringify(EfantasLocale.diagnostics())'))
        self.assertEqual(diagnosis['response_language'], 'en')
        self.assertTrue(diagnosis['server_support'])
        javascript("EfantasLocale.setLanguage('en')")
        self.api.connectionChanged.emit(json.dumps({'status': 'offline'}))
        self.wait(lambda: javascript('EfantasLocale.diagnostics().response_language === null'))
        diagnosis = json.loads(javascript('JSON.stringify(EfantasLocale.diagnostics())'))
        self.assertIsNone(diagnosis['response_language'])
        self.assertIsNone(diagnosis['server_support'])
        self.assertEqual(diagnosis['language'], 'en')
        self.assertEqual(len(self.fixture.requests), 2)
        view.close()


if __name__ == '__main__':
    unittest.main()
