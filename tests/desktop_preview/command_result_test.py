"""Receipt identity and terminal meaning are independent of HTTP success."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "command_result_test.json").read_text(encoding="utf-8")
)

import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location('result',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/command_result.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class CommandResultTest(unittest.TestCase):
    command={'command_id':'a'*32,'name':'leaf','expected_revision':'old'}

    def receipt(self, **kw):
        return {'command_id':'a'*32,'kind':'restore_layer','state':'done','saved':True,'ok':True,
                'layer':'leaf','saved_revision':'new','restart_needed':False,**kw}

    def read(self, code, value, ok=True, lookup=False):
        return module.interpret(code,value,ok,self.command,lookup=lookup)

    def test_acceptance_is_pending_even_though_saved_is_false(self):
        for code in (200,202):
            result=self.read(code,self.receipt(state='in_progress',saved=False))
            self.assertEqual(result['outcome'],'in_progress');self.assertTrue(result['unresolved'])

    def test_rejected_receipt_lookup_resolves_and_preserves_both_retry_policies(self):
        for retry in (True,False):
            result=self.read(200,self.receipt(state='rejected',saved=False,retryable=retry),lookup=True)
            self.assertEqual(result['outcome'],'rejected');self.assertFalse(result['unresolved'])
            self.assertIs(result['retryable'],retry)

    def test_post_error_status_is_not_enough_to_discard_receipt(self):
        for change in [{'command_id':'other'},{'kind':'deploy'},{'state':'in_progress','saved':False}]:
            result=self.read(409,self.receipt(error='conflict',**change),False)
            self.assertTrue(result['unresolved']);self.assertEqual(result['outcome'],'unknown')

    def test_failed_unknown_is_never_safe_to_retry(self):
        for code in (200,500):
            result=self.read(code,self.receipt(state='failed',saved='unknown',retryable=False),code==200,lookup=code==200)
            self.assertEqual(result['outcome'],'failed');self.assertTrue(result['unresolved']);self.assertIs(result['retryable'],False)

    def test_evicted_or_restarted_server_does_not_mean_nonexecution(self):
        result=self.read(404,{'command_id':'a'*32,'state':'unknown','known':False,'saved':'unknown'},False,lookup=True)
        self.assertTrue(result['unresolved']);self.assertIn(_KO["text_8cfcd6bcbadf"],result['message'])

    def test_success_requires_checked_identity_and_explicit_saved_state(self):
        for change in [{'state':'future'},{'saved':'unknown'},{'revision_checked':False},{'command_tracked':False},{'layer':'other'},{'saved_revision':''}]:
            self.assertEqual(self.read(200,self.receipt(**change))['outcome'],'unknown')
        changes={'layer':{'enabled':{'before':False,'after':True}},'chain':None}
        self.assertEqual(self.read(200,self.receipt(changes=changes))['changes'],changes)

    def test_old_server_success_and_auth_gate_remain_supported(self):
        legacy={k:v for k,v in self.receipt().items() if k not in ('state','saved','kind')}
        self.assertEqual(self.read(200,legacy)['outcome'],'saved')
        self.assertEqual(self.read(403,{'error':'sample auth'},False)['outcome'],'rejected')
        self.assertTrue(self.read(403,{'error':'receipt denied'},False,lookup=True)['unresolved'])


if __name__=='__main__':unittest.main()
