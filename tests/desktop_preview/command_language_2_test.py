"""Receipt stages use app prose in the selected language without changing meaning."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "command_language_2_test.json").read_text(encoding="utf-8")
)

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from command_language_test import APP, load


class AllReceiptStageLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {name: load(name) for name in ('command_result', 'model_deploy', 'search_request', 'search_restart')}

    def setUp(self):
        self.addCleanup(APP.setProperty, 'efantas_app_language', APP.property('efantas_app_language'))

    def assert_localized(self, call, args, expected):
        before = copy.deepcopy(args)
        APP.setProperty('efantas_app_language', 'ko'); ko = call(*args)
        APP.setProperty('efantas_app_language', 'en'); en = call(*args)
        self.assertEqual(ko['outcome'], expected); self.assertEqual(en['outcome'], expected)
        self.assertNotEqual(ko['message'], en['message'])
        self.assertTrue(any(_KO["text_64ee5293d31b"] <= c <= _KO["text_96c91a36d9d5"] for c in ko['message']))
        self.assertFalse(any(_KO["text_64ee5293d31b"] <= c <= _KO["text_96c91a36d9d5"] for c in en['message']), en['message'])
        self.assertEqual({k:v for k,v in ko.items() if k != 'message'}, {k:v for k,v in en.items() if k != 'message'})
        self.assertEqual(args, before)
        return en

    def test_restore_unknown_progress_saved_and_missing_receipt_use_current_app_language(self):
        call = self.modules['command_result'].interpret; command = {'command_id':'fixture', 'name':'detector'}
        rows = [
            ((502, None, False, command), 'unknown'),
            ((202, {'command_id':'fixture', 'state':'in_progress', 'saved':False}, True, command), 'in_progress'),
            ((200, {'command_id':'fixture', 'state':'done', 'saved':True, 'ok':True, 'layer':'detector',
                    'saved_revision':'new', 'restart_needed':False}, True, command), 'saved')]
        for args,expected in rows:
            with self.subTest(outcome=expected): self.assert_localized(call, args, expected)
        missing = lambda *args:self.modules['command_result'].interpret(*args,lookup=True)
        self.assert_localized(missing, (404, {'known':False}, False, command), 'unknown')

    def test_deployment_unknown_server_change_cancel_progress_and_saved_are_localized(self):
        call = self.modules['model_deploy'].interpret; command = {'command_id':'fixture', 'layer':'detector'}
        def value(state, saved, **kwargs):
            return {'command_id':'fixture','kind':'deploy','state':state,'saved':saved,**kwargs}
        rows = [
            ((502, None, False, command), 'unknown'),
            ((409, value('rejected',False,reason='server_instance_mismatch',retryable=False), False, command), 'rejected'),
            ((200, value('cancelled',False), True, command, True), 'cancelled'),
            ((202, value('in_progress',False), True, command), 'in_progress'),
            ((200, value('done',True,ok=True,saved_revision='new',result={'layer':'detector','dry_run':False,'engine':'fixture.engine'}),True,command), 'saved')]
        for args,expected in rows:
            with self.subTest(outcome=expected): self.assert_localized(call,args,expected)

    def search_data(self):
        options={'source':'front=0','max_persons':4,'conf_a':.6,'min_person_h':90,'max_fps':5.5,'idle_fps':None}
        command={'command_id':'fixture','expected_generation':1,'body':{'request':'find leaves','domain':'leaves','domain_version':'1',**options},'baseline':{'aux_mode':'auto'}}
        ctx={'request':'find leaves','domain':'leaves','domain_version':'1','options':{**options,'riding_aux':'auto'}}
        return command,ctx

    def test_search_unknown_accepted_approval_mismatch_preparing_and_started_are_localized(self):
        call=self.modules['search_request'].response;command,ctx=self.search_data()
        ack={'command_id':'fixture','ok':True,'command_tracked':True,'state':'accepted','generation':2}
        def value(state,saved,**extra):
            return {'command_id':'fixture','kind':'search_start','known':True,'state':state,'saved':saved,**extra}
        rows=[((502,None,False,command),'unknown'),((200,ack,True,command),'accepted'),
              ((200,value('in_progress',False),True,command,True),'accepted'),
              ((200,value('done',True,status='running',generation=2,query_id='new',request_context=ctx),True,command,True),'started')]
        for args,expected in rows:
            with self.subTest(outcome=expected):self.assert_localized(call,args,expected)
        changed=copy.deepcopy(command);changed['body']['expected_llm_revision']='llm-revision'
        self.assert_localized(call,(200,ack,True,changed),'unknown')

    def test_legacy_restart_response_accepted_and_unknown_are_localized(self):
        call=self.modules['search_restart'].response
        self.assert_localized(call,(200,{'ok':True},True),'accepted')
        self.assert_localized(call,(502,None,False),'unknown')

    def observation_data(self):
        command,ctx=self.search_data()
        body=copy.deepcopy(command['body'])
        state={**ctx['options'],'search':{'request':ctx['request'],'query_id':'new','status':'running','domain':'leaves','domain_version':'1',
                                        'message':_KO["text_6c322ce650a5"]}}
        baseline={'revision':'rev','aux_mode':'auto','runner':{'generation':1}}
        command={'acknowledged':True,'body':body,'baseline':baseline}
        config={'requested':{'revision':'rev','query_id':'new','aux_mode':'auto'},
                'applied':{'revision':'rev','manifest_synced':True,'runner_state':'running','runner_state_observed_at':'2026-10-29T01:00:02Z',
                           'runner':{'query_id':'new','config_rev':'rev','generation':2,'started_at':'2026-10-29T01:00:01Z','aux_mode':'auto'},
                           'device_query':{'stale':False,'error':None,'succeeded_at':'2026-10-29T01:00:02Z'}}}
        device={'job':{'running':False}}
        return command,state,device,config

    def test_legacy_restart_pending_mismatch_error_and_observed_keep_server_observation_raw(self):
        call=self.modules['search_restart'].observe
        original=self.observation_data()
        args=copy.deepcopy(original);args[3]['applied']['runner']['generation']=1
        self.assert_localized(call,args,'accepted')
        args[0]['acknowledged']=False;self.assert_localized(call,args,'unknown')
        args=copy.deepcopy(original);args[1]['source']='other=0';self.assert_localized(call,args,'accepted')
        args=copy.deepcopy(original);args[1]['search']['status']='error';self.assert_localized(call,args,'execution_error')
        for acknowledged in (True,False):
            args=copy.deepcopy(original);args[0]['acknowledged']=acknowledged
            en=self.assert_localized(call,args,'observed')
            self.assertEqual(en['observation']['message'], original[1]['search']['message'])
            self.assertFalse(en['unresolved'])


if __name__=='__main__':unittest.main()
