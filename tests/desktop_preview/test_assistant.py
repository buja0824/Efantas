"""Real Qt HTTP and stdio transport with synthetic providers; never paid API calls."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "test_assistant.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProviderServer:
    def __init__(self):
        self.requests = []
        self.responses = []
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                status, result, delay = owner.responses.pop(0)
                if delay:
                    time.sleep(delay)
                data = json.dumps(result).encode()
                try:
                    self.send_response(status)
                    self.send_header('Content-Type', 'application/json')
                    if status == 302:
                        self.send_header('Location', '/must-not-follow')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError): pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f'http://127.0.0.1:{self.server.server_port}'

    def add(self, body, status=200, delay=0):
        self.responses.append((status, body, delay))

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def answer(provider, text=_KO["text_b8e47b7480c7"]):
    if provider == 'gemini':
        return {'candidates': [{'finishReason': 'STOP', 'content': {'role': 'model', 'parts': [{'text': text}]}}]}
    if provider == 'openai':
        return {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': text}]}]}
    return {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': text}]}


def calls(provider, items):
    if provider == 'gemini':
        return {'candidates': [{'finishReason': 'STOP', 'content': {'role': 'model', 'parts': [
            {'functionCall': {'name': name, 'args': args, 'id': str(i)}, 'thoughtSignature': 'opaque-signature'}
            for i, (name, args) in enumerate(items)]}}]}
    if provider == 'openai':
        return {'status': 'completed', 'output': [{'type': 'function_call', 'call_id': str(i), 'name': name, 'arguments': json.dumps(args)} for i, (name, args) in enumerate(items)]}
    return {'stop_reason': 'tool_use', 'content': [{'type': 'tool_use', 'id': str(i), 'name': name, 'input': args} for i, (name, args) in enumerate(items)]}


class AssistantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.server = ProviderServer()
        self.protocol = load('assistant_protocol')
        self.protocol.PROVIDERS = {k: (v[0], self.server.origin + '/' + k) for k, v in self.protocol.PROVIDERS.items()}
        self.client = load('assistant_api').AssistantClient(self.protocol, load('assistant_mcp').McpReader, api_origin='http://127.0.0.1:8790')
        self.states = []
        self.client.stateChanged.connect(lambda raw: self.states.append(json.loads(raw)))
        self.client.configure('openai', 'fixture-model', 'sk-fake-desktop-only')

    def tearDown(self):
        self.client.close()
        self.server.close()
        self.app.processEvents()

    def wait(self, predicate, seconds=5):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail('condition timed out')

    def send(self):
        self.client.send(_KO["text_b4cbb35b499a"], json.dumps({'page': 'models', 'mode': 'api', 'connected': True, 'raw_secret': 'must-not-leave', 'camera_url': 'rtsp://private'}))
        self.wait(lambda: not self.client.busy)

    def test_all_providers_and_parallel_tool_results(self):
        for provider in ('openai', 'claude', 'gemini'):
            with self.subTest(provider=provider):
                self.client.configure(provider, 'fixture-model', 'sk-fake-desktop-only')
                self.server.add(calls(provider, [('read_app_context', {}), ('propose_app_action', {'page': 'search', 'request': _KO["text_29ff474df574"], 'reason': _KO["text_745a671056cd"]})]))
                self.server.add(answer(provider))
                self.send()
                self.assertTrue(self.client.verified)
                self.assertEqual(len(self.client.proposals), 1)
                body = self.server.requests[-1][2]
                self.assertNotIn('must-not-leave', json.dumps(body))
                self.assertNotIn('rtsp://private', json.dumps(body))
                self.assertNotIn('sk-fake', json.dumps(self.states))
                if provider == 'openai':
                    self.assertFalse(body['store'])
                    self.assertEqual(self.server.requests[-1][1]['authorization'], 'Bearer sk-fake-desktop-only')
                    self.assertEqual(sum(i.get('type') == 'function_call_output' for i in body['input']), 2)
                elif provider == 'gemini':
                    self.assertEqual(self.server.requests[-1][1]['x-goog-api-key'], 'sk-fake-desktop-only')
                    self.assertNotIn('authorization', self.server.requests[-1][1])
                    self.assertEqual(len(body['contents'][-1]['parts']), 2)
                    self.assertEqual(body['contents'][-2]['parts'][0]['thoughtSignature'], 'opaque-signature')
                    self.assertEqual(body['contents'][-1]['parts'][0]['functionResponse']['id'], '0')
                else:
                    self.assertEqual(self.server.requests[-1][1]['x-api-key'], 'sk-fake-desktop-only')
                    self.assertEqual(len(body['messages'][-1]['content']), 2)
                actions = []
                self.client.actionRequested.connect(actions.append)
                ident = next(iter(self.client.proposals))
                self.assertEqual(actions, [])
                self.client.applyProposal(ident)
                self.client.applyProposal(ident)
                self.assertEqual(len(actions), 1)
                self.client.actionRequested.disconnect(actions.append)

    def test_shared_and_independent_profile_routing(self):
        chat = dict(provider='openai', model='chat-model', key='sk-chat-test')
        analysis = dict(provider='claude', model='analysis-model', key='sk-analysis-test')
        self.client.configureProfiles(chat)
        self.client.selectPurpose('analysis')
        self.server.add(answer('openai'))
        self.send()
        self.assertEqual(self.server.requests[-1][2]['model'], 'chat-model')
        self.assertEqual(self.server.requests[-1][1]['authorization'], 'Bearer sk-chat-test')
        self.client.configureProfiles(chat, analysis)
        self.server.add(answer('claude'))
        self.send()
        self.assertEqual(self.server.requests[-1][2]['model'], 'analysis-model')
        self.assertEqual(self.server.requests[-1][1]['x-api-key'], 'sk-analysis-test')
        self.client.selectPurpose('chat')
        self.assertEqual(self.client.history, [])
        self.server.add(answer('openai'))
        self.send()
        self.assertEqual(self.server.requests[-1][2]['model'], 'chat-model')
        self.assertNotIn('sk-chat-test', json.dumps(self.states))
        self.assertNotIn('sk-analysis-test', json.dumps(self.states))
        self.client.disconnectProvider()
        self.assertFalse(any(self.client.profiles.values()))

    def test_gemini_analysis_profile_and_invalid_model(self):
        chat = dict(provider='openai', model='chat-model', key='sk-chat-test')
        analysis = dict(provider='gemini', model='gemini-fixture', key='gemini-analysis-test')
        self.client.configureProfiles(chat, analysis)
        self.client.selectPurpose('analysis')
        self.server.add(answer('gemini'))
        self.send()
        self.assertTrue(self.client.verified)
        self.assertIn('analyze the provided CV/sLLM', self.server.requests[-1][2]['contents'][0]['parts'][0]['text'])
        self.assertNotIn('gemini-analysis-test', json.dumps(self.states))
        with self.assertRaises(ValueError):
            self.client.configure('gemini', '../bad-model', 'test-key')
        self.assertEqual(self.client.provider, 'gemini')
        self.assertEqual(self.client.model, 'gemini-fixture')
        self.client.selectPurpose('chat')
        self.assertEqual(self.client.provider, 'openai')

    def test_invalid_second_profile_preserves_both_connections(self):
        before = copy.deepcopy(self.client.profiles)
        with self.assertRaises(ValueError):
            self.client.configureProfiles(dict(provider='openai', model='valid', key='valid-key'),
                                          dict(provider='claude', model='invalid model', key='other-key'))
        self.assertEqual(self.client.profiles, before)

    def test_analysis_context_is_bounded_and_whitelisted(self):
        raw = dict(analysis=dict(chain=[dict(name='detector',model='actual-cv',key='secret',engine_url='private')],
                                 events=[dict(id='1',note='observed',image='private',raw={'key':'secret'})]*5))
        result = self.protocol.context(json.dumps(raw))
        self.assertEqual(len(result['analysis']['events']), 3)
        self.assertNotIn('note', result['analysis']['events'][0])
        self.assertEqual(result['analysis']['chain'][0]['model'], 'actual-cv')
        self.assertNotIn('secret', json.dumps(result))
        self.assertNotIn('private', json.dumps(result))

    def test_common_task_tool_and_photo_proposal_use_frozen_context_for_all_providers(self):
        from assistant_common_tasks_test import summary
        for provider in ('openai', 'claude', 'gemini'):
            with self.subTest(provider=provider):
                self.client.configure(provider, 'fixture-model', 'sk-fake-desktop-only')
                self.server.add(calls(provider, [('read_common_task', {}), ('propose_app_action', {
                    'page': 'photo-tasks', 'request': _KO["text_b48fe7127314"], 'reason': _KO["text_a3f9a7b20b87"]})]))
                self.server.add(answer(provider))
                raw = summary()
                self.client.send(_KO["text_1201164b5cc0"], json.dumps({'page': 'photo-tasks', 'mode': 'api', 'common_task': raw}))
                raw['run']['result']['count'] = 999
                self.wait(lambda: not self.client.busy)
                self.assertEqual(self.client.context['common_task']['run']['result']['count'], 0)
                history = json.dumps(self.server.requests[-1][2], ensure_ascii=False)
                self.assertIn('run-one', history)
                self.assertIn('quality_confirmed', history)
                self.assertNotIn('999', history)
                self.assertEqual(len(self.client.proposals), 1)
                self.assertEqual(next(iter(self.client.proposals.values()))['page'], 'photo-tasks')

    def test_common_task_unavailable_and_invalid_arguments_do_not_read_other_tools(self):
        self.server.add(calls('openai', [('read_common_task', {}), ('read_common_task', {'run_id': 'not-selected'})]))
        self.server.add(answer('openai'))
        self.send()
        results = [json.loads(item['output']) for item in self.server.requests[-1][2]['input'] if item.get('type') == 'function_call_output']
        self.assertEqual(results[0]['error'], 'common_task_unavailable')
        self.assertIn(_KO["text_e8777065aabe"], results[1]['error'])
        self.assertFalse(self.client.mcp.pending)

    def test_guide_proposal_binds_to_observed_documents_and_requires_user_click(self):
        from assistant_common_tasks_test import summary
        for provider in ('openai', 'claude', 'gemini'):
            with self.subTest(provider=provider):
                self.client.configure(provider, 'fixture-model', 'sk-fake-desktop-only')
                raw = summary()
                raw['server_instance_id'] = 'fixture-server-one'
                self.server.add(calls(provider, [('guide_analysis_step', {'step': 'review-plan', 'reason': _KO["text_021e845e10ae"]})]))
                self.server.add(answer(provider))
                actions = []
                self.client.actionRequested.connect(actions.append)
                self.client.send(_KO["text_7ae12ad318e2"], json.dumps({'page': 'photo-tasks', 'mode': 'api', 'common_task': raw}))
                raw['server_instance_id'] = 'changed-after-send'
                self.wait(lambda: not self.client.busy)
                self.assertEqual(actions, [])
                self.assertEqual(len(self.client.proposals), 1)
                ident, proposal = next(iter(self.client.proposals.items()))
                self.assertEqual(proposal['source'], 'guide')
                self.assertEqual(proposal['step'], 'review-plan')
                self.assertEqual(proposal['binding'], {'server_instance_id': 'fixture-server-one',
                    'input_id': self.client.context['common_task']['input']['input_id'],
                    'task_id': self.client.context['common_task']['task']['task_id'],
                    'plan_id': self.client.context['common_task']['plan']['plan_id'],
                    'plan_revision': self.client.context['common_task']['plan']['plan_revision'],
                    'run_id': self.client.context['common_task']['run']['run_id']})
                self.client.applyProposal(ident)
                self.client.applyProposal(ident)
                self.assertEqual(len(actions), 1)
                self.client.actionRequested.disconnect(actions.append)

    def test_guide_rejects_unadvertised_steps_and_extra_execution_arguments(self):
        self.server.add(calls('openai', [('guide_analysis_step', {'step': 'execute-shell', 'reason': 'bad'}),
                                          ('guide_analysis_step', {'step': 'run', 'reason': 'bad', 'consent': True})]))
        self.server.add(answer('openai'))
        self.send()
        self.assertFalse(self.client.proposals)
        results = [json.loads(item['output']) for item in self.server.requests[-1][2]['input'] if item.get('type') == 'function_call_output']
        self.assertEqual(len(results), 2)
        self.assertTrue(all('error' in result for result in results))

    def test_contract_navigation_does_not_accept_request_or_execution_tools(self):
        self.server.add(calls('openai', [('propose_app_action', {'page': 'task-documents', 'request': _KO["text_5732db2c0167"], 'reason': _KO["text_cc6314d04dbd"]}),
                                       ('start_run', {'plan_id': 'plan-one'}),
                                       ('propose_app_action', {'page': 'task-documents', 'request': '', 'reason': _KO["text_56fc87f0ad89"]})]))
        self.server.add(answer('openai'))
        self.send()
        self.assertEqual(len(self.client.proposals), 1)
        self.assertEqual(next(iter(self.client.proposals.values()))['page'], 'task-documents')

    def test_unconnected_context_is_not_sample_or_server_state(self):
        value = self.protocol.context(json.dumps({'page':'home','mode':'unconnected',
                                                  'connected':False,'result_count':0}))
        self.assertEqual(value, {'page':'home','mode':'unconnected','connected':False,'result_count':0})

    def test_unknown_write_tool_is_rejected(self):
        self.server.add(calls('openai', [('confirm', {'ticket': 'no'}), ('stop_search', {})]))
        self.server.add(answer('openai'))
        self.send()
        self.assertEqual(self.client.proposals, {})
        results = [i for i in self.server.requests[-1][2]['input'] if i.get('type') == 'function_call_output']
        self.assertTrue(all(_KO["text_e8777065aabe"] in json.loads(i['output'])['error'] for i in results))

    def test_error_redaction_redirect_and_malformed_responses(self):
        for status, result in [(401, {'error': 'sk-fake-desktop-only'}), (429, {}), (302, {}), (200, {'status': 'completed', 'output': None})]:
            self.server.add(result, status)
            previous = len(self.server.requests)
            self.send()
            self.assertEqual(len(self.server.requests), previous + 1)
            self.assertEqual(self.client.history, [])
            self.assertFalse(self.client.proposals)
            self.assertNotIn('sk-fake-desktop-only', json.dumps(self.states))

    def test_cancel_ignores_late_response_and_clears_on_disconnect(self):
        self.server.add(answer('openai', 'late answer'), delay=.15)
        self.client.send(_KO["text_cdb923637377"], '{}')
        self.wait(lambda: len(self.server.requests) == 1)
        self.client.cancel()
        self.wait(lambda: not self.client.busy)
        deadline = time.monotonic() + .3
        self.wait(lambda: time.monotonic() > deadline)
        self.assertNotIn('late answer', json.dumps(self.states))
        self.assertEqual(self.client.history, [])
        self.client.disconnectProvider()
        self.assertEqual(self.client.key, '')
        self.assertEqual(self.client.messages, [])

    def test_mcp_reads_only_and_does_not_inherit_credentials(self):
        os.environ['OPENAI_API_KEY'] = 'synthetic-not-inherited'
        script = str(Path(__file__).with_name('assistant_mcp_fixture.py'))
        self.client.mcp.start(sys.executable, script, 'http://127.0.0.1:8790')
        self.wait(lambda: self.client.mcp.status == _KO["text_27648cde154a"])
        self.assertEqual(self.client.mcp.tools, {'get_status', 'get_stats', 'query_logs'})
        self.server.add(calls('openai', [('mcp_query_logs', {})]))
        self.server.add(answer('openai'))
        self.send()
        result = json.loads(self.server.requests[-1][2]['input'][-1]['output'])
        self.assertEqual(json.loads(result['content'][0]['text'])['arguments'], {'store': 'events', 'limit': 5})
        self.client.mcp.close()
        self.assertFalse(self.client.mcp.tools)
        os.environ.pop('OPENAI_API_KEY')

    def test_tool_loop_is_bounded_and_history_rollback(self):
        for _ in range(5):
            self.server.add(calls('openai', [('read_app_context', {})]))
        self.send()
        self.assertEqual(len(self.server.requests), 5)
        self.assertEqual(self.client.history, [])
        self.assertFalse(self.client.proposals)

    def test_keys_not_exposed_as_qt_slots_or_properties(self):
        meta = self.client.metaObject()
        self.assertEqual(meta.indexOfMethod('configure(QString,QString,QString)'), -1)
        self.assertEqual(meta.indexOfProperty('key'), -1)

    def test_malformed_tool_identifier_fails_without_leaving_busy_state(self):
        body = calls('openai', [('read_app_context', {})])
        body['output'][0]['name'] = ['not-a-name']
        self.server.add(body)
        self.send()
        self.assertFalse(self.client.busy)
        self.assertFalse(self.client.history)

    def test_claude_conversation_keeps_its_first_system_and_tools(self):
        # Claude accepts the thinking it gets back only while system and tools are unchanged (Fable 5.2 rejects the request otherwise)
        def thought(body):
            body['content'].insert(0, {'type': 'thinking', 'thinking': 'plan', 'signature': 'opaque-signature'})
            return body
        def names(index):
            return [tool['name'] for tool in self.server.requests[index][2]['tools']]
        language = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', language)
        self.app.setProperty('efantas_app_language', 'ko')
        mcp = self.client.mcp
        self.client.configure('claude', 'claude-fable-5-2', 'sk-fake-desktop-only')
        self.server.add(thought(answer('claude')))
        self.send()
        first = self.server.requests[-1][2]
        self.assertNotIn('mcp_get_status', names(-1))
        # MCP becomes ready and the app language changes after the first answer: the next turn sends what the first one did
        mcp.tools.update({'get_status', 'get_stats', 'query_logs'})
        mcp.state_code = 'ready'
        self.app.setProperty('efantas_app_language', 'en')
        self.server.add(answer('claude'))
        self.send()
        self.assertTrue(self.client.verified)
        self.assertEqual(self.server.requests[-1][2]['tools'], first['tools'])
        self.assertEqual(self.server.requests[-1][2]['system'], first['system'])
        self.assertEqual(self.server.requests[-1][2]['messages'][1]['content'][0]['type'], 'thinking')
        # a new conversation takes the tools and language of its own start
        self.client.newConversation()
        self.server.add(answer('claude'))
        self.send()
        self.assertIn('mcp_get_status', names(-1))
        self.assertNotEqual(self.server.requests[-1][2]['system'], first['system'])
        # MCP still connecting at the start: its tools are declared at once; when it is not connected a call gets the error result
        self.client.newConversation()
        mcp.tools.clear()
        mcp.state_code = 'connecting'
        self.server.add(thought(calls('claude', [('mcp_get_status', {})])))
        self.server.add(answer('claude'))
        self.send()
        self.assertTrue(self.client.verified)
        self.assertIn('mcp_get_status', names(-2))
        self.assertEqual(names(-1), names(-2))
        result = self.server.requests[-1][2]['messages'][-1]['content'][0]
        self.assertEqual(result['type'], 'tool_result')
        self.assertIn('error', json.dumps(result))
        # other providers follow the live tool set as before
        self.client.configure('openai', 'fixture-model', 'sk-fake-desktop-only')
        self.server.add(answer('openai'))
        self.send()
        mcp.tools.update({'get_status'})
        mcp.state_code = 'ready'
        self.server.add(answer('openai'))
        self.send()
        self.assertEqual([tool['name'] for tool in self.server.requests[-2][2]['tools']].count('mcp_get_status'), 0)
        self.assertIn('mcp_get_status', [tool['name'] for tool in self.server.requests[-1][2]['tools']])
        mcp.tools.clear()

    def test_gemini_4_thinks_low_with_room_for_the_answer(self):
        history = [{'role': 'user', 'content': 'hello'}]
        for model in ('gemini-4-carbon', 'gemini-4-neon', 'gemini-4-hydrogen', 'models/gemini-4-neon'):
            with self.subTest(model=model):
                self.assertEqual(self.protocol.payload('gemini', model, history, [])['generationConfig'],
                                 {'maxOutputTokens': 32768, 'candidateCount': 1, 'thinkingConfig': {'thinkingLevel': 'low'}})
        for model in ('gemini-3.6-flash', 'gemini-2.5-pro', 'gemini-40-test'):
            with self.subTest(model=model):
                self.assertEqual(self.protocol.payload('gemini', model, history, [])['generationConfig'],
                                 {'maxOutputTokens': 4096, 'candidateCount': 1})


if __name__ == '__main__':
    unittest.main()
