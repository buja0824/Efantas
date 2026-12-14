"""Plan/command sequence, stale reviews, receipts, cancellation and restart behavior."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "prompt_flow_test.json").read_text(encoding="utf-8")
)

import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result

control, planner, flow_module = (module(n) for n in ('chain_control', 'prompt_plan', 'prompt_flow'))


class PromptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        language = self.app.property('efantas_app_language')
        self.addCleanup(self.app.setProperty, 'efantas_app_language', language)
        self.app.setProperty('efantas_app_language', 'ko')
        tmp = tempfile.TemporaryDirectory(prefix='efantas-prompt-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.reader = SimpleNamespace(origin='http://127.0.0.1:9876', running=True, refresh=lambda: None)
        self.chain = control.ChainClient(self.reader, self.root/'command.json', allow_edit=True, allow_deploy=True, allow_search=True)
        self.flow = flow_module.PromptFlow(self.chain, planner, self.root/'flow.json')
        self.addCleanup(self.chain.close)
        self.addCleanup(self.flow.close)
        self.catalog = {'domains': [{'domain': 'garden', 'version': '1', 'display_name': {'ko': _KO["text_d5c971809d22"]},
                                    'targets': {'leaf': {'display_name': {'ko': _KO["text_1f5ed7d9a9f8"]}, 'detector_classes': ['leaf'], 'groups': []}}}]}
        self.device = {'job': {'running': False}, 'layers_available': {'detector': 'detect'},
                       'adapters': {'supported': {'rtdetr': {'role': 'detect'}}},
                       'chain': {'chain_names': ['detector'], 'layers': {'detector': {'type': 'detect', 'family': 'rtdetr', 'card_id': 'old', 'engine': 'old.engine', 'classes': ['person']}}},
                       'cards': [{'card_id': 'new', 'source': 'hf', 'family': 'rtdetr', 'adapter': 'rtdetr', 'tier': 'production', 'compat_ok': True, 'targets': {'leaf': ['leaf']}}]}
        self.server = {'search_generation': 2, 'search': None, 'source': 'fixture=0', 'max_persons': 5, 'conf_a': None, 'min_person_h': None, 'max_fps': None, 'idle_fps': None}
        self.receipts, self.posts = {}, []
        self.hold_deploy = self.drop_acceptance = False
        self.chain._request = self.request

    def revision(self):
        return control.revision(control.source(self.device))

    def config(self):
        return {'requested': {'revision': self.revision(), 'aux_mode': None},
                'applied': {'revision': self.revision(), 'manifest_synced': True, 'device_query': {'stale': False, 'error': None, 'succeeded_at': 'now'}}}

    def request(self, method, path, body, callback):
        if method == 'GET':
            values = {'/api/state': self.server, '/api/device': self.device, '/api/device/config': self.config(), '/api/domains': self.catalog, '/api/device/job': {'job': {}, 'lines': []},
                      '/api/v1/capabilities':{'api_version':'efantas.api/v0','server_instance_id':'fixture_sid','data':{}}}
            if path.startswith('/api/device/command/'):
                value = self.receipts[path.rsplit('/', 1)[-1]]
                if self.hold_deploy and value['kind'] == 'deploy':
                    value = {**value, 'state': 'in_progress', 'saved': False}
            else:
                value = values[path]
            callback(200, copy.deepcopy(value), True)
            return
        self.posts.append((path, copy.deepcopy(body)))
        cid = body['command_id']
        if path == '/api/device/deploy':
            self.device['chain']['layers']['detector'].update(card_id='new', classes=['leaf'], targets={'leaf': ['leaf']}, engine='new.engine')
            self.receipts[cid] = {'command_id': cid, 'kind': 'deploy', 'known': True, 'state': 'done', 'ok': True, 'saved': True,
                                  'server_instance_id':'fixture_sid','fingerprint':'a'*12,
                                  'request':{k:v for k,v in body.items() if k!='command_id'},
                                  'saved_revision': self.revision(), 'result': {'layer': 'detector', 'dry_run': False, 'engine': 'new.engine'}}
            callback(502 if self.drop_acceptance else 202, {} if self.drop_acceptance else {'command_id': cid, 'kind': 'deploy', 'state': 'in_progress', 'saved': False}, not self.drop_acceptance)
        elif path == '/api/search':
            self.server['search_generation'] += 1
            self.server['search'] = {'query_id': 'our-query', 'generation': self.server['search_generation'], 'status': 'running', 'request': body['request'], 'command_id': cid}
            self.receipts[cid] = {'command_id': cid, 'kind': 'search_start', 'known': True, 'state': 'done', 'saved': True,
                                  'generation': self.server['search_generation'], 'status': 'running', 'query_id': 'our-query',
                                  'request_context': {**body, 'options': {**body, 'riding_aux': None}}}
            callback(200, {'command_id': cid, 'ok': True, 'command_tracked': True, 'state': 'accepted', 'generation': self.server['search_generation']}, True)
        else:
            raise AssertionError(path)

    def prepare(self, **extra):
        self.flow.prepare(json.dumps({'request': _KO["text_258e39a97b34"], **extra}))

    def settle(self):
        for _ in range(8):
            self.chain.refresh()
            self.app.processEvents()

    def test_llm_connection_failure_names_server_setup_without_retrying_or_writes(self):
        values={'/api/domains':self.catalog,'/api/llm/capabilities':{'revision':'r','defaults':{'query_compile':'local','report':'local','server_chat':'local'},'profiles':{'local':{'available':True}}}}
        calls=[]
        def fail(method,path,body,callback):
            calls.append((method,path));callback(502,{'error':_KO["text_dc2f2e7f9f8d"]},False)
        self.chain._request=fail
        self.flow._preview({'request':_KO["text_258e39a97b34"]},values,lambda value:self.fail('must not execute'))
        self.assertTrue(self.flow.state['llm_connection_error'])
        self.assertIn(_KO["text_9ddd533fe795"],self.flow.state['message'])
        self.assertNotIn('HTTPConnectionPool',self.flow.state['message'])
        self.assertEqual(calls,[('POST','/api/search/preview')])

    def test_sllm_prepare_failure_keeps_request_and_offers_only_explicit_retry(self):
        values={'/api/domains':self.catalog,'/api/llm/capabilities':{'revision':'r','defaults':{'query_compile':'local','report':'local','server_chat':'local'},'profiles':{'local':{'available':True}}}}
        calls=[]
        def fail(method,path,body,callback):
            calls.append((method,path));callback(503,{'error':'raw /private/path','sllm':{'code':'model_missing','action':'raw detail'},'retry':True},False)
        self.chain._request=fail
        self.flow.state['request']=_KO["text_258e39a97b34"]
        self.flow._preview({'request':_KO["text_258e39a97b34"]},values,lambda value:self.fail('must not execute'))
        self.assertTrue(self.flow.state['sllm_retry'])
        self.assertEqual(self.flow.state['sllm_error']['code'],'model_missing')
        self.assertEqual(self.flow.state['request'],_KO["text_258e39a97b34"])
        self.assertIn(_KO["text_f9f4d4113aa1"],self.flow.state['message']);self.assertNotIn('raw',str(self.flow.state))
        self.assertEqual(calls,[('POST','/api/search/preview')])

    def test_one_confirmation_deploys_then_starts_and_observes(self):
        self.prepare()
        self.assertEqual(self.flow.state['phase'], 'review')
        self.assertEqual(self.posts, [])
        self.flow.start()
        self.settle()
        self.assertEqual([p for p, _ in self.posts], ['/api/device/deploy', '/api/search'])
        self.assertEqual(self.flow.state['phase'], 'running')
        self.assertIsNone(self.chain.workflow_owner)

    def _language_switch_preserves_review(self, original, selected):
        self.app.setProperty('efantas_app_language', original)
        self.prepare()
        self.assertEqual(self.flow.state['phase'], 'review')
        reviewed = copy.deepcopy(self.flow.plan)
        self.app.setProperty('efantas_app_language', selected)
        self.flow.start()
        self.settle()
        self.assertEqual(self.flow.state['phase'], 'running')
        self.assertEqual(self.flow.plan, reviewed)
        self.assertEqual(self.app.property('efantas_app_language'), selected)
        self.assertEqual([path for path, _ in self.posts], ['/api/device/deploy', '/api/search'])
        body = self.posts[-1][1]
        self.assertEqual(body['request'], reviewed['request'])
        self.assertEqual(body['source'], reviewed['source'])
        self.assertNotIn('plan_language', body)
        self.assertNotIn('locale', body)

    def test_korean_review_can_start_after_switching_to_english(self):
        self._language_switch_preserves_review('ko', 'en')

    def test_english_review_can_start_after_switching_to_korean(self):
        self._language_switch_preserves_review('en', 'ko')

    def test_empty_sllm_configuration_plans_default_registered_gguf(self):
        self.device['layers_available']['edge_llm'] = 'llm'
        self.device['cards'].append({'card_id':planner.FALLBACK['edge_llm'], 'family':'gguf', 'tier':'production', 'adapter':None})
        self.flow.model_selections = lambda:{}
        self.prepare()
        self.assertEqual(self.flow.state['phase'], 'review')
        self.assertEqual([s['layer'] for s in self.flow.plan['steps'] if s['action']=='deploy'],['detector','edge_llm'])
        self.assertEqual(self.posts,[])

    def test_existing_user_sllm_not_replaced_by_default(self):
        self.device['layers_available']['edge_llm']='llm'
        self.device['chain']['layers']['edge_llm']={'type':'llm','card_id':'custom/report','engine':'custom.gguf'}
        self.flow.model_selections=lambda:{}
        self.prepare()
        self.assertEqual(self.flow.state['phase'],'review')
        self.assertFalse(any(s.get('layer')=='edge_llm' for s in self.flow.plan['steps']))
        self.assertEqual(self.flow.plan['models'][-1]['card'],'custom/report')

    def test_missing_custom_model_does_not_silently_fall_back(self):
        self.flow.model_selections=lambda:{'detector':'deleted-card'}
        self.prepare()
        self.assertEqual(self.flow.state['phase'],'error');self.assertEqual(self.posts,[])

    def test_model_preference_change_invalidates_review(self):
        self.flow.model_selections=lambda:{}
        self.prepare()
        self.app.setProperty('efantas_app_language', 'en')
        self.flow.model_selections=lambda:{'detector':'deleted-card'}
        self.flow.start()
        self.assertEqual(self.flow.state['phase'],'error');self.assertEqual(self.posts,[])

    def test_pc_file_cannot_be_submitted_as_an_execution_device_path(self):
        from types import SimpleNamespace
        self.flow.source_client = SimpleNamespace(selection={'kind':'file','usable':False,'reason':_KO["text_be6fb48d0cd6"]})
        self.prepare(source='/pc/video.mp4')
        self.assertEqual(self.flow.state['phase'], 'error')
        self.assertEqual(self.posts, [])

    def test_source_change_invalidates_review_even_without_browser_guard(self):
        from types import SimpleNamespace
        self.flow.source_client = SimpleNamespace(selection={'kind':'server','usable':True,'source':'0'})
        self.prepare(); self.assertEqual(self.flow.plan['source'], '0')
        self.app.setProperty('efantas_app_language', 'en')
        self.flow.source_client.selection['source'] = '1'
        self.flow.start()
        self.assertEqual(self.flow.state['phase'], 'error'); self.assertEqual(self.posts, [])

    def test_ready_model_skips_deployment(self):
        self.device['chain']['layers']['detector']['classes'] = ['leaf']
        self.prepare()
        self.assertEqual(self.flow.plan['models'][0]['mode'], 'keep')
        self.flow.start(); self.settle()
        self.assertEqual([p for p, _ in self.posts], ['/api/search'])

    def test_completed_flow_unlocks_later_signal_subscribers_without_manual_refresh(self):
        self.device['chain']['layers']['detector']['classes'] = ['leaf']
        states = []
        self.chain.stateChanged.connect(lambda raw: states.append(json.loads(raw)))
        self.prepare(); self.flow.start()
        self.chain.refresh()  # Receive the terminal start receipt once, like the real server.
        self.app.processEvents()
        self.assertEqual(self.flow.state['phase'], 'running')
        self.assertIsNone(self.chain.workflow_owner)
        self.assertFalse(states[-1]['busy'])
        self.assertFalse(states[-1]['unresolved'])

    def test_reuses_matcher_family_advertised_by_server_adapter_metadata(self):
        self.device['chain']['layers']['detector']['classes'] = ['leaf']
        self.catalog['domains'][0]['targets']['leaf']['groups'] = {'color': {'values':['green']}}
        self.device['chain']['chain_names'].append('attribute_matcher')
        self.device['chain']['layers']['attribute_matcher'] = {
            'type':'attribute','when':'always','engine':'clip.engine','card_id':'existing-clip'}
        self.device['adapters']['layers'] = {'attribute_matcher':{'family':'clip','unsupported':None}}
        self.prepare()
        self.assertEqual(self.flow.state['phase'], 'review')
        self.assertEqual([m['mode'] for m in self.flow.plan['models']], ['keep','keep'])
        self.assertNotIn('family',self.device['chain']['layers']['attribute_matcher'])

    def test_blank_video_override_uses_server_default(self):
        self.prepare(source='')
        self.assertEqual(self.flow.plan['source'], 'fixture=0')

    def test_disabled_matching_model_changes_configuration_without_deploying(self):
        self.device['chain']['layers']['detector'].update(classes=['leaf'], enabled=False, target_types=['person'])
        self.prepare()
        self.assertEqual([s['action'] for s in self.flow.plan['steps']], ['set_layer', 'start_search'])
        self.assertEqual(self.flow.plan['steps'][0]['target_types'], ['leaf', 'person'])

    def test_ambiguous_sentence_asks_in_plain_language_without_writes(self):
        self.prepare(request=_KO["text_eabd106d090e"])
        self.assertEqual(self.flow.state['phase'], 'question')
        selected = self.flow.state['question']['options'][0]
        self.prepare(selection=selected)
        self.assertEqual(self.flow.state['phase'], 'review')
        self.assertEqual(self.posts, [])

    def test_review_rejects_domain_card_and_generation_changes(self):
        for change in (lambda: self.catalog['domains'][0].update(version='2'),
                       lambda: self.device['cards'][0].update(compat_ok=False),
                       lambda: self.server.update(search_generation=9)):
            saved = copy.deepcopy((self.catalog, self.device, self.server))
            self.app.setProperty('efantas_app_language', 'ko')
            self.prepare()
            self.app.setProperty('efantas_app_language', 'en')
            change(); self.flow.start()
            self.assertEqual(self.flow.state['phase'], 'error')
            self.assertEqual(self.posts, [])
            self.catalog, self.device, self.server = saved

    def test_lost_reply_uses_receipt_without_resending(self):
        self.drop_acceptance = True
        self.prepare(); self.flow.start(); self.settle()
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(self.flow.state['phase'], 'running')

    def test_discovery_precedes_plan_and_cancel_discards_late_suggestion(self):
        pending=[];cancelled=[]
        self.flow.discovery=SimpleNamespace(search=lambda request,catalog,device,done:pending.append(done),cancel=lambda:cancelled.append(True))
        self.prepare(discover=True)
        self.assertEqual(self.flow.state['phase'],'discovering');self.assertTrue(self.flow.loading)
        self.assertEqual(self.posts,[])
        self.flow.cancel();pending.pop()(planner.choices(self.catalog)[0])
        self.assertEqual(self.flow.state['phase'],'cancelled');self.assertIsNone(self.flow.plan)
        self.prepare(discover=True)
        pending.pop()(planner.choices(self.catalog)[0])
        self.assertEqual(self.flow.state['phase'],'review');self.assertFalse(self.flow.loading)
        self.assertEqual(self.posts,[]);self.assertTrue(cancelled)

    def test_cancel_pending_deploy_does_not_start_search(self):
        self.hold_deploy = True
        self.prepare(); self.flow.start(); self.flow.cancel()
        self.hold_deploy = False
        self.settle()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.flow.state['phase'], 'cancelled')

    def test_another_native_command_cannot_steal_the_plan(self):
        self.prepare()
        self.chain.prepare(json.dumps({'action': 'stop_search'}))
        self.assertEqual(self.posts, [])
        self.assertIs(self.chain.workflow_owner, self.flow)
        self.flow.start(); self.settle()
        self.assertEqual(self.flow.state['phase'], 'running')

    def test_reopening_never_continues_unfinished_steps(self):
        self.hold_deploy = True
        self.prepare(); self.flow.start(); self.flow.close()
        other = flow_module.PromptFlow(self.chain, planner, self.root/'flow.json')
        self.addCleanup(other.close)
        self.hold_deploy = False
        other.refresh(); self.settle()
        self.assertEqual(other.state['phase'], 'interrupted')
        self.assertEqual(len(self.posts), 1)

    def test_storage_failure_prevents_execution(self):
        with patch.object(flow_module.os, 'replace', side_effect=OSError('fixture')):
            self.prepare()
        self.flow.start(); self.settle()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.flow.state['phase'], 'error')

    def test_partial_target_coverage_is_not_an_automatic_match(self):
        self.assertFalse(planner.detector_covers({'targets': {'vehicle': ['bus']}}, {'vehicle': {'detector_classes': ['car', 'bus']}}))


if __name__ == '__main__':
    unittest.main()
