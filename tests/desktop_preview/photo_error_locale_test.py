"""Real Qt HTTP checks for translated server errors against a localhost fixture.

No operational server, credentials, paid API, model, capture or inference is used.
The fixture deliberately returns a 507-character LLM diagnostic, including
original detail strings; the app must preserve them without retrying on locale
changes or confusing a changed error code with a translated message.
"""
from __future__ import annotations

import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "photo_error_locale_test.json").read_text(encoding="utf-8")
)

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from deploy.desktop_preview.app_locale import set_language
from deploy.desktop_preview.photo_tasks import API_VERSION, PhotoTasks


class ErrorFixture:
    def __init__(self):
        self.requests = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.code = 'llm_failed'
        self.details = {
            'reason': _KO["text_2a69a1fe2a66"],
            'attempts': 2, 'provider': 'fixture', 'model': 'fixture-model',
            'nested': {'code': 'fixture_upstream_timeout', 'values': [None, 0, False]},
        }
        self.messages = {
            'ko': _KO["text_8d640f44d642"] + _KO["text_64ee5293d31b"] * (507 - len(_KO["text_8d640f44d642"])),
            'en': 'Fixture LLM request failed: ' + 'x' * (507 - len('Fixture LLM request failed: ')),
        }
        self.responses = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.serve('GET')

            def do_POST(self):
                self.serve('POST')

            def serve(self, method):
                payload = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                body = json.loads(payload) if payload else None
                language = self.headers.get('Accept-Language')
                fixture.requests.append({'method': method, 'path': self.path,
                                         'language': language, 'body': body})
                error = {'code': fixture.code,
                         'message': fixture.messages.get(language, 'missing fixture language'),
                         'retryable': False, 'details': copy.deepcopy(fixture.details)}
                fixture.responses.append(error)
                fixture.entered.set()
                if not fixture.release.wait(5):
                    return
                raw = json.dumps({'api_version': API_VERSION,
                                  'server_instance_id': 'fixture_server',
                                  'error': error}, ensure_ascii=False).encode('utf-8')
                self.send_response(500)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('Content-Language', language or 'ko')
                self.send_header('Vary', 'Accept-Language')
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
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class PhotoErrorLocaleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_language = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', self.previous_language)
        self.fixture = ErrorFixture()
        self.addCleanup(self.fixture.close)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        api = SimpleNamespace(origin=self.fixture.origin, identity='fixture-locale',
                              transport_available=True)
        self.client = PhotoTasks(api, self.temporary.name, allow_search=True)
        self.client.state['server_instance_id'] = 'fixture_server'
        self.addCleanup(self.client.close)
        self.callbacks = []

    def wait(self, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('Local fixture request did not complete in time')

    def idle(self, seconds=.1):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)

    def request(self, method='POST', path='/api/v1/tasks'):
        self.client.state['error'] = None
        body = {'text': _KO["text_bc08680ca8e3"], 'input_id': 'fixture_input'} if method == 'POST' else None
        self.client._request(method, path, self.callbacks.append, body=body)

    def assert_original_error(self, language, code='llm_failed'):
        expected = self.fixture.responses[-1]
        state = json.loads(self.client.getState())
        self.assertEqual(expected['code'], code)
        self.assertEqual(len(expected['message']), 507)
        self.assertEqual(state['error'], expected)
        self.assertEqual(state['message'], expected['message'])
        self.assertEqual(state['error']['message'], self.fixture.messages[language])
        self.assertEqual(state['error']['details'], self.fixture.details)
        self.assertEqual(state['server_instance_id'], 'fixture_server')
        self.assertEqual(self.callbacks, [])

    def test_post_language_is_captured_before_inflight_locale_change(self):
        set_language('ko')
        self.fixture.release.clear()
        self.request()
        self.wait(self.fixture.entered.is_set)
        self.assertEqual(self.fixture.requests[0]['language'], 'ko')
        set_language('en')
        self.fixture.release.set()
        self.wait(lambda: bool(self.client.state['error']) and not self.client._requests)
        self.assert_original_error('ko')
        self.idle()
        self.assertEqual(len(self.fixture.requests), 1)
        self.assertEqual(self.fixture.requests[0]['body']['text'], _KO["text_bc08680ca8e3"])

    def test_english_post_preserves_full_507_character_diagnostic_and_details(self):
        set_language('en')
        self.request()
        self.wait(lambda: bool(self.client.state['error']) and not self.client._requests)
        self.assertEqual(self.fixture.requests[0]['language'], 'en')
        self.assert_original_error('en')
        self.assertEqual(self.fixture.requests[0]['method'], 'POST')
        self.assertFalse(self.client.poll.isActive())

    def test_get_uses_current_language_and_locale_changes_never_replay_requests(self):
        for language in ('ko', 'en'):
            set_language(language)
            self.request('GET', '/api/v1/commands/cmd_fixture')
            self.wait(lambda: bool(self.client.state['error']) and not self.client._requests)
            self.assert_original_error(language)
            self.assertEqual(self.fixture.requests[-1]['language'], language)
        before = copy.deepcopy(self.fixture.requests)
        error = copy.deepcopy(self.client.state['error'])
        for language in ('ko', 'en', 'ko'):
            set_language(language)
            self.client.getState()
            self.idle()
        self.assertEqual(self.fixture.requests, before)
        self.assertEqual(self.client.state['error'], error)
        self.assertEqual([row['method'] for row in before], ['GET', 'GET'])

    def test_changed_server_error_code_remains_distinct_from_a_translated_message(self):
        set_language('en')
        self.request()
        self.wait(lambda: bool(self.client.state['error']) and not self.client._requests)
        self.assert_original_error('en', 'llm_failed')
        before = copy.deepcopy(self.client.state['error'])
        self.fixture.code = 'local_llm_unavailable'
        self.request()
        self.wait(lambda: bool(self.client.state['error']) and not self.client._requests)
        self.assert_original_error('en', 'local_llm_unavailable')
        self.assertEqual(before['message'], self.client.state['error']['message'])
        self.assertNotEqual(before['code'], self.client.state['error']['code'])
        self.idle()
        self.assertEqual([row['method'] for row in self.fixture.requests], ['POST', 'POST'])
        self.assertEqual(len(self.fixture.requests), 2)


if __name__ == '__main__':
    unittest.main()
