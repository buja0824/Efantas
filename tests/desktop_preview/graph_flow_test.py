"""Visual drafts cannot mutate devices before approval; interpretations stay pinned."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "graph_flow_test.json").read_text(encoding="utf-8")
)

import copy
import json
import time
import unittest
import prompt_flow_test as existing


class GraphFlowTest(existing.PromptTest):
    def setUp(self):
        super().setUp()
        self.flow.graph_planner = existing.module('graph_plan')
        self.flow.preview_enabled = True
        self.caps = {'revision': 'profiles-1', 'defaults': {k: 'local' for k in ('query_compile', 'report', 'server_chat')},
                     'profiles': {'local': {'model': 'fixture', 'available': True}}}
        self.previews = []
        original = self.request
        def request(method, path, body, callback):
            if path == '/api/chain/capabilities':
                callback(404, {'error':'legacy fixture'}, False); return
            if path == '/api/llm/capabilities':
                callback(200, copy.deepcopy(self.caps), True); return
            if path == '/api/search/preview':
                self.previews.append(copy.deepcopy(body))
                callback(200, {'ok': True, 'domain': {'name': 'garden', 'version': '1'}, 'preview_token': 'fixed-interpretation',
                    'preview_ttl_s': 1800, 'interpretation': {'query_id': 'our-query', 'targets': [{'type': 'leaf'}], 'summary': _KO["text_fb5c87aed6ff"]},
                    'llm_used': {'backend': 'fixture'}, 'blockers': [], 'questions': []}, True); return
            def receive(status, value, ok):
                if isinstance(value, dict) and value.get('kind') == 'search_start' and value.get('request_context'):
                    value['request_context']['llm']['revision'] = self.caps['revision']
                callback(status, value, ok)
            original(method, path, body, receive)
        self.chain._request = request

    def test_review_graph_and_pinned_query_are_read_only_until_start(self):
        self.prepare()
        self.assertEqual(self.flow.state['phase'], 'review', self.flow.state)
        self.assertEqual(len(self.previews), 1)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.flow.plan['graph']['nodes'][0]['card'], 'new')
        self.flow.start(); self.settle()
        self.assertEqual(self.flow.state['phase'], 'running', self.flow.state)
        self.assertEqual(self.posts[-1][1]['preview_token'], 'fixed-interpretation')
        self.assertEqual(len(self.previews), 1)

    def test_invalid_graph_disables_old_approval_and_can_be_corrected(self):
        self.prepare(); approved = copy.deepcopy(self.flow.plan['composition'])
        self.flow.compose('[]')
        self.assertTrue(self.flow.state['graph_error'])
        self.flow.start(); self.settle(); self.assertEqual(self.posts, [])
        self.flow.compose(json.dumps(approved))
        self.assertFalse(self.flow.state['graph_error'])
        self.flow.start(); self.settle(); self.assertEqual(self.flow.state['phase'], 'running')

    def test_replacement_cannot_inherit_previous_models_classes(self):
        self.device['cards'].append({'card_id':'wrong-target','family':'rtdetr','adapter':'rtdetr','tier':'production','compat_ok':True,'targets':{'car':['car']}})
        self.device['chain']['layers']['detector']['classes']=['leaf']
        self.prepare();self.flow.compose(json.dumps([{'name':'detector','card':'wrong-target','enabled':True}]))
        self.assertTrue(self.flow.state['graph_error']);self.assertEqual(self.posts,[])

    def test_wrong_family_and_duplicate_names_rejected(self):
        self.prepare()
        for rows in [[{'name':'detector','card':'bogus','enabled':True}], self.flow.plan['composition'] * 2,
                     [{'name':'detector','card':'new','enabled':False}]]:
            self.flow.compose(json.dumps(rows)); self.assertTrue(self.flow.state['graph_error'])
        self.assertEqual(self.posts, [])

    def test_expired_interpretation_never_starts_deployment(self):
        self.prepare(); self.flow.plan['preview_expires'] = time.time() - 1
        self.flow.start(); self.settle(); self.assertEqual(self.posts, [])
        self.assertIn(_KO["text_c64674dc5592"], self.flow.state['message'])

    def test_deployment_capability_rejection_is_not_left_working(self):
        self.prepare()
        self.chain.capability_guard=lambda action: 'fixture incompatible' if action=='deploy' else ''
        self.flow.start();self.settle()
        self.assertEqual(self.flow.state['phase'],'error');self.assertIn('fixture incompatible',self.flow.state['message'])
        self.assertEqual(self.posts,[])

    def test_profile_change_invalidates_approval(self):
        self.prepare(); self.caps['revision'] = 'profiles-2'
        self.flow.start(); self.settle(); self.assertEqual(self.posts, [])
        self.assertIn(_KO["text_ee45b2fa184c"], self.flow.state['message'])

    def test_old_preview_callback_ignored_after_cancel(self):
        orig = self.chain._request; callbacks = []
        def request(method,path,body,cb):
            if path == '/api/search/preview': callbacks.append(cb)
            else: orig(method,path,body,cb)
        self.chain._request = request
        self.prepare(); self.flow.cancel()
        callbacks[0](200, {}, True)
        self.assertEqual(self.flow.state['phase'], 'cancelled')
        self.assertEqual(self.posts, [])

    def test_optional_slot_add_remove_generates_only_reviewed_operations(self):
        self.device['layers_available']['verifier'] = 'attribute'
        self.device['cards'].append({'card_id':'verify','source':'hf','family':'clip','adapter':'clip','tier':'production','compat_ok':True})
        self.prepare()
        rows = self.flow.plan['composition'] + [{'name':'verifier','card':'verify','enabled':True}]
        self.flow.compose(json.dumps(rows))
        self.assertFalse(self.flow.state.get('graph_error'), self.flow.state)
        self.assertEqual([s['name'] for s in self.flow.plan['steps'] if s['action']=='deploy'], ['detector','verifier'])
        self.assertEqual(self.posts, [])
        self.flow.compose(json.dumps(rows[:-1]))
        self.assertEqual([s['name'] for s in self.flow.plan['steps'] if s['action']=='deploy'], ['detector'])

    def test_pinned_receipt_with_wrong_query_stays_unresolved(self):
        self.prepare(); self.flow.start(); self.settle()
        command = self.chain.command
        value = copy.deepcopy(self.receipts[command['command_id']]);value['query_id']='other'
        value['request_context']['llm']['revision']='profiles-1'
        self.assertTrue(self.chain.searching.response(200,value,True,command,True)['unresolved'])

if __name__ == '__main__': unittest.main()
