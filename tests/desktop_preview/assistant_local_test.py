"""Local contract limits, real Qt loopback and explicit native scope selection.

Synthetic replies only. No external API, files, model installation or server writes.
"""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "assistant_local_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QWidget

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


local, protocol = load('assistant_local'), load('assistant_protocol')


def envelope(data, sid='server-test'):
    return {'api_version': local.API_VERSION, 'server_instance_id': sid, 'data': data}


def capability(**updates):
    assistant = dict(supported=True, contract=1, endpoint='POST /api/v1/assistant/messages',
                     profile='local', external_fallback=False, state='ready', ready=True,
                     starts_on_request=True, model={'file': 'fixture.gguf'},
                     limits={**{k: v for k, v in local.HARD_LIMITS.items() if k != 'max_tools'}, 'client_timeout_s': 180},
                     tools={'supported': True, 'mode': 'schema', 'max_tools': 8, 'tool_choice': True,
                            'after_tool_result': {'proposal': 'tool_choice_none', 'read': 'auto'}},
                     storage={'conversation': 'none'}, cancel='close_connection')
    assistant.update(updates)
    return envelope({'assistant': assistant})


def answer(text=_KO["text_aab4729deba5"], calls=None, sid='server-test'):
    parts = [{'type': 'tool_use', 'id': f'call-{i}', 'name': name, 'input': args} for i, (name, args) in enumerate(calls or [])]
    if text:
        parts.insert(0, {'type': 'text', 'text': text})
    return envelope({'profile': 'local', 'role': 'assistant', 'model': 'fixture.gguf',
                     'stop_reason': 'tool_use' if calls else 'end_turn', 'content': parts}, sid)


class LimitsTests(unittest.TestCase):
    def test_loopback_only_and_preparing_error_is_truthful_without_auto_retry(self):
        self.assertTrue(local.valid_origin('http://127.0.0.1:8790'))
        self.assertTrue(local.valid_origin('http://[::1]:8790'))
        for address in ('https://external.example', 'http://192.0.2.1:8790', 'http://key@127.0.0.1:8790', 'http://127.0.0.1:8790/path', 'http://127.0.0.1:8790?key=secret'):
            self.assertFalse(local.valid_origin(address))
        message = local.error_message({'error': {'code': 'local_llm_unavailable', 'details': {'state': 'loading', 'retry_after_s': 15, 'message': 'PRIVATE_DETAIL'}}})
        self.assertIn(_KO["text_9ce364fc9c6f"], message)
        self.assertIn(_KO["text_53cc4198b7b4"], message)
        self.assertNotIn('PRIVATE_DETAIL', message)

    def test_missing_capability_and_state_unknown_fail_closed(self):
        self.assertFalse(local.capabilities(envelope({}))['supported'])
        for state in ('unavailable', 'no_model', 'sample'):
            self.assertFalse(local.capabilities(capability(state=state))['supported'])
        for patch_ in ({'contract': 2}, {'external_fallback': True}, {'cancel': 'unsupported'}):
            with self.assertRaises(ValueError):
                local.capabilities(capability(**patch_))

    def test_fixed_instructions_fit_4096_context_and_timeout_floor(self):
        source = capability()
        source['data']['assistant']['limits'].update(total_chars=10000, client_timeout_s=90)
        caps = local.capabilities(source)
        body, retained, _ = local.payload(protocol, [{'role': 'user', 'content': _KO["text_2c68318e3529"]}], protocol.APP_TOOLS, caps, 'chat', 'request-one')
        self.assertEqual(retained[0]['content'], _KO["text_2c68318e3529"])
        self.assertEqual(caps['limits']['client_timeout_s'], 180)
        self.assertEqual(body['expected_server_instance_id'], 'server-test')
        self.assertEqual(body['max_tokens'], 1024)
        self.assertNotIn('model', body)

    def test_proposal_only_none_mixed_and_read_auto(self):
        for names, choice in ((['guide_analysis_step'], 'none'), (['propose_app_action'], 'none'),
                              (['guide_analysis_step', 'read_common_task'], 'auto'), (['read_common_task'], 'auto')):
            history = [{'role': 'user', 'content': _KO["text_b4cbb35b499a"]}, {'role': 'assistant', 'content': [
                {'type': 'tool_use', 'id': str(i), 'name': name, 'input': {}} for i, name in enumerate(names)]},
                {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': str(i), 'content': '{}'} for i in range(len(names))]}]
            self.assertEqual(local.tool_choice(history), {'type': choice})

    def test_prunes_whole_older_turns_without_orphaning_tools(self):
        history = []
        for i in range(10):
            history += [{'role': 'user', 'content': _KO["text_5bc41e052f11"] * 150},
                        {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': str(i), 'name': 'read_common_task', 'input': {}}]},
                        {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': str(i), 'content': _KO["text_695e695a116f"] * 150}]},
                        {'role': 'assistant', 'content': [{'type': 'text', 'text': _KO["text_2664edc39a8d"]}]}]
        history += [{'role': 'user', 'content': _KO["text_af0a3043c240"]}]
        body, retained, pruned = local.payload(protocol, history, protocol.APP_TOOLS, local.capabilities(capability()), 'chat', 'request-one')
        self.assertTrue(pruned)
        self.assertIsInstance(retained[0]['content'], str)
        self.assertEqual(retained[-1]['content'], _KO["text_af0a3043c240"])
        self.assertLessEqual(len(retained), 24)
        self.assertLessEqual(len(local.compact(body).encode()), 65536)
        calls = {part['id'] for row in retained if isinstance(row['content'], list) for part in row['content'] if part['type'] == 'tool_use'}
        self.assertTrue(all(part['tool_use_id'] in calls for row in retained if isinstance(row['content'], list) for part in row['content'] if part['type'] == 'tool_result'))

    def test_utf8_and_current_intent_fail_without_truncating(self):
        caps = local.capabilities(capability())
        caps['limits']['request_bytes'] = 1000
        with self.assertRaises(ValueError):
            local.payload(protocol, [{'role': 'user', 'content': _KO["text_bd87f9bb68b6"] * 1500}], protocol.APP_TOOLS, caps, 'chat', 'request-one')
        caps = local.capabilities(capability())
        with self.assertRaises(ValueError):
            local.payload(protocol, [{'role': 'user', 'content': 'x' * 8001}], protocol.APP_TOOLS, caps, 'chat', 'request-one')

    def test_retry_removes_inline_context_but_preserves_question(self):
        history = [{'role': 'user', 'content': _KO["text_16f413af3413"] + _KO["text_b006b321387d"] * 1200}]
        _, retained, pruned = local.payload(protocol, history, protocol.APP_TOOLS, local.capabilities(capability()), 'chat', 'request-one', retry=True)
        self.assertTrue(pruned)
        self.assertIn(_KO["text_973dce589ad0"], retained[0]['content'])
        self.assertNotIn(_KO["text_312e012dc9b7"], retained[0]['content'])


class LocalServer:
    def __init__(self):
        self.capability = capability()
        self.requests, self.responses = [], []
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def write_json(self, status, data):
                encoded = json.dumps(data).encode()
                try:
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def do_GET(self):
                owner.requests.append(('GET', self.path, dict(self.headers), None))
                self.write_json(200, owner.capability)
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.requests.append(('POST', self.path, dict(self.headers), body))
                status, data, delay = owner.responses.pop(0)
                time.sleep(delay)
                self.write_json(status, data)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f'http://127.0.0.1:{self.server.server_port}'
    def add(self, body, status=200, delay=0):
        self.responses.append((status, body, delay))
    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Api(QObject):
    connectionChanged = Signal(str)
    def __init__(self, origin):
        super().__init__()
        self.origin, self.running, self.transport_available = origin, True, True
    def _get(self, path, finished, **_):
        finished(False, '{}', 404)


class NativeLocalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    def setUp(self):
        self.server = LocalServer()
        self.parent = QWidget()
        self.parent.api_client = Api(self.server.origin)
        self.parent.photo_tasks = SimpleNamespace(state={'server_instance_id': 'server-test'})
        self.module = load('assistant_api')
        self.client = self.module.AssistantClient(protocol, load('assistant_mcp').McpReader, self.parent, api_origin=self.server.origin)
        self.states = []
        self.client.stateChanged.connect(lambda raw: self.states.append(json.loads(raw)))
        self.client.refreshLocalAssistant()
        self.wait(lambda: self.client.local_state.get('state') != 'checking')
        self.client.configureLocalScopes(True, True)
    def tearDown(self):
        self.client.close()
        self.parent.close()
        self.server.close()
        self.app.processEvents()
    def wait(self, test, seconds=5):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.app.processEvents()
            if test():
                return
            time.sleep(.005)
        self.fail('Qt loopback timed out')
    def send(self):
        self.client.send(_KO["text_9190780cef8c"], json.dumps({'page': 'photo-tasks', 'mode': 'api', 'connected': True}))
    def posts(self):
        return [row for row in self.server.requests if row[0] == 'POST']

    def test_keyless_real_transport_and_safe_native_buttons(self):
        self.server.add(answer(calls=[('guide_analysis_step', {'step': 'input', 'reason': _KO["text_231299bf7aa2"]})], text=''))
        self.server.add(answer(_KO["text_144049f225fa"]))
        self.send()
        self.assertGreaterEqual(self.client.reply.request().transferTimeout(), 180000)
        self.wait(lambda: not self.client.busy)
        self.assertTrue(self.client.verified)
        self.assertEqual(self.client.key, '')
        self.assertEqual(len(self.client.proposals), 1)
        actions = []
        self.client.actionRequested.connect(actions.append)
        self.assertEqual(actions, [])
        self.assertEqual(self.posts()[1][3]['tool_choice'], {'type': 'none'})
        self.assertEqual(self.posts()[0][3]['expected_server_instance_id'], 'server-test')
        self.assertNotIn('Authorization', self.posts()[0][2])
        self.assertEqual({key.lower(): value for key, value in self.posts()[0][2].items()}['accept-language'], 'ko')
        self.client.applyProposal(next(iter(self.client.proposals)))
        self.assertEqual(len(actions), 1)

    def test_read_round_and_mixed_round_keep_auto(self):
        self.server.add(answer(calls=[('read_app_context', {}), ('propose_app_action', {'page': 'photo-tasks', 'request': _KO["text_84a7aade8a82"], 'reason': _KO["text_145b2413ae27"]})], text=''))
        self.server.add(answer())
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertTrue(self.client.verified)
        self.assertEqual(self.posts()[-1][3]['tool_choice'], {'type': 'auto'})

    def test_only_one_context_retry_and_no_external_fallback(self):
        self.server.add({'error': {'code': 'assistant_context_too_long'}}, 422)
        self.server.add({'error': {'code': 'assistant_context_too_long'}}, 422)
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertEqual(len(self.posts()), 2)
        self.assertFalse(self.client.verified)
        self.assertTrue(all(row[1] == local.ENDPOINT for row in self.posts()))

    def test_unsupported_and_busy_do_not_retry_or_use_preserved_external_api(self):
        self.client.configureProfiles({'provider': 'openai', 'model': 'external-fixture', 'key': 'synthetic-key'})
        self.client.configureLocalScopes(True, True)
        self.server.add({'error': {'code': 'assistant_busy', 'details': {'retry_after_s': 3}}}, 429)
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertEqual(len(self.posts()), 1)
        self.server.add({'error': {'code': 'assistant_not_supported'}}, 501)
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertEqual(len(self.posts()), 2)
        self.assertFalse(self.client.configured())
        self.send()
        self.assertEqual(len(self.posts()), 2)
        self.assertEqual(self.client.profiles['chat']['provider'], 'openai')

    def test_reply_envelope_must_match_bound_server(self):
        self.server.add(answer(_KO["text_1fa2ba86dbbd"], sid='different-server'))
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertFalse(self.client.verified)
        self.assertNotIn(_KO["text_1fa2ba86dbbd"], json.dumps(self.client.messages, ensure_ascii=False))

    def test_none_result_cannot_repeat_proposals(self):
        proposal = [('guide_analysis_step', {'step': 'input', 'reason': _KO["text_0910a05ae90d"]})]
        self.server.add(answer(text='', calls=proposal))
        self.server.add(answer(text='', calls=proposal))
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertEqual(len(self.posts()), 2)
        self.assertEqual(self.posts()[1][3]['tool_choice'], {'type': 'none'})
        self.assertFalse(self.client.verified)
        self.assertEqual(self.client.proposals, {})

    def test_sid_change_and_late_response_are_not_accepted(self):
        self.server.add(answer(_KO["text_17525d0ad35d"]), delay=.15)
        self.send()
        self.wait(lambda: bool(self.posts()))
        self.parent.photo_tasks.state['server_instance_id'] = 'other-server'
        self.wait(lambda: not self.client.busy)
        self.assertFalse(self.client.verified)
        self.assertNotIn(_KO["text_17525d0ad35d"], json.dumps(self.client.messages))
        self.assertEqual(self.client.history, [])

    def test_cancel_discards_old_reply_new_reply_still_works(self):
        self.server.add(answer(_KO["text_110011c8ab5a"]), delay=.2)
        self.send()
        self.wait(lambda: bool(self.posts()))
        self.client.cancel()
        self.server.add(answer(_KO["text_55c65496ba8a"]))
        self.send()
        self.wait(lambda: not self.client.busy)
        self.assertTrue(self.client.verified)
        until = time.monotonic() + .3
        while time.monotonic() < until:
            self.app.processEvents()
            time.sleep(.005)
        self.assertNotIn(_KO["text_110011c8ab5a"], json.dumps(self.client.messages, ensure_ascii=False))
        self.assertIn(_KO["text_55c65496ba8a"], json.dumps(self.client.messages, ensure_ascii=False))

    def test_external_profiles_preserved_and_per_purpose_switch(self):
        self.client.configureProfiles({'provider': 'openai', 'model': 'external-fixture', 'key': 'synthetic-key'})
        external = copy.deepcopy(self.client.profiles)
        self.client.configureLocalScopes(True, False)
        self.assertEqual(self.client.provider, 'local')
        self.assertEqual(self.client.profiles, external)
        self.client.selectPurpose('analysis')
        self.assertEqual(self.client.provider, 'openai')
        self.client.selectPurpose('chat')
        self.assertEqual(self.client.provider, 'local')
        self.assertNotIn('synthetic-key', json.dumps(self.states))

    def test_user_can_clear_local_selection_even_after_server_goes_offline(self):
        self.client.configureProfiles({'provider': 'openai', 'model': 'external-fixture', 'key': 'synthetic-key'})
        self.client.configureLocalScopes(True, True)
        self.client.local_state = {'supported': False, 'state': 'offline'}
        self.parent.api_client.running = False
        with patch.object(self.module._setup.Discovery, 'start'):
            self.client.openLocalSettings()
        chat = self.client.dialog.findChild(QCheckBox, 'local-assistant-chat')
        analysis = self.client.dialog.findChild(QCheckBox, 'local-assistant-analysis')
        self.assertTrue(chat.isEnabled())
        self.assertTrue(analysis.isEnabled())
        chat.setChecked(False)
        analysis.setChecked(False)
        button = self.client.dialog.findChild(QPushButton, 'local-assistant-connect')
        self.assertTrue(button.isEnabled())
        button.click()
        self.assertEqual(self.client.local_profiles, {})
        self.assertEqual(self.client.provider, 'openai')
        self.assertTrue(self.client.configured())

    def test_inline_local_panel_connect_requires_explicit_choice(self):
        self.client.disconnectProvider()
        with patch.object(self.module._setup.Discovery, 'start'):
            self.client.openLocalSettings()
        self.wait(lambda: self.client.local_state.get('state') != 'checking')
        chat = self.client.dialog.findChild(QCheckBox, 'local-assistant-chat')
        self.assertFalse(chat.isChecked())
        chat.setChecked(True)
        self.client.dialog.findChild(QPushButton, 'local-assistant-connect').click()
        self.assertEqual(self.client.provider, 'local')
        self.assertTrue(self.client.configured())


if __name__ == '__main__':
    unittest.main()
