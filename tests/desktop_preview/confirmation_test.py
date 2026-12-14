"""Confirmation's candidate references, model consent and uncertain-command guards."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from deploy.desktop_preview.confirmation import checked_confirmation, ConfirmationClient
ROOT = Path(__file__).resolve().parents[2]


def documents():
    info = json.loads((ROOT / 'deploy/pc_tools/tasks/fixtures/ko/v1_responses.json').read_text())['responses']['runs.confirmation_local_available']['body']['data']['confirmation']
    run = {'run_id': info['run_id'], 'task_id': 'task_test', 'state': 'succeeded', 'input_ids': [info['targets'][0]['object_ref']['input_id']], 'result': {'data': {'items': []}}}
    task = {'task_id': 'task_test', 'conditions': [{'kind': 'attribute', 'role_id': 'vehicle', **{k: c[k] for k in ('condition_id', 'attribute', 'operator', 'value')}} for c in info['conditions']]}
    for t in info['targets']:
        run['result']['data']['items'] += [{'kind': 'detection', 'role_id': 'vehicle', 'object_ref': t['object_ref'], 'frame_ref': t['frame_ref'], 'bbox': t['bbox']}, {'kind': 'attribute', 'object_ref': t['object_ref'], 'condition_id': t['condition_id'], 'truth': 'unknown', 'reason_code': 'needs_confirmation'}]
    return copy.deepcopy(info), copy.deepcopy(run), copy.deepcopy(task)


class ConfirmationValidationTest(unittest.TestCase):
    def test_real_response_shape_and_refs_pass_without_altering_run(self):
        info, run, task = documents(); before=copy.deepcopy(run)
        self.assertEqual(checked_confirmation(info, run, task, info['server_instance_id']), info)
        self.assertEqual(run, before)

    def test_foreign_server_run_condition_frame_crop_or_bbox_rejected(self):
        for change in ('sid','run','condition','value','frame','crop','bbox','reason'):
            with self.subTest(change=change):
                info, run, task=documents()
                if change=='sid': info['server_instance_id']='other'
                if change=='run': info['run_id']='other'
                if change=='condition': info['targets'][0]['condition_id']='other'
                if change=='value': info['conditions'][0]['value']='moving'
                if change=='frame': info['targets'][0]['frame_ref']['frame_index']=1
                if change=='crop': info['targets'][0]['crop_uri']='https://external.invalid/photo'
                if change=='bbox': info['targets'][0]['bbox'][0]+=1
                if change=='reason': run['result']['data']['items'][1]['reason_code']='unmeasured'
                with self.assertRaises(ValueError): checked_confirmation(info,run,task,documents()[0]['server_instance_id'])

    def test_local_has_no_external_consent_and_external_requires_bound_quote(self):
        for change in ('local_quote','local_external','external_quote','external_consent'):
            info,run,task=documents(); m=info['methods'][1 if change.startswith('local') else 2]
            if change=='local_quote': m['quote_id']='a'*64
            if change=='local_external': m['sends_external']=True
            if change=='external_quote': m['quote_id']='unsafe'
            if change=='external_consent': m['consent_required']=None
            with self.subTest(change=change),self.assertRaises(ValueError): checked_confirmation(info,run,task,info['server_instance_id'])

    def test_derived_not_original_count_and_provenance_are_distinct(self):
        info,run,task=documents(); info['derived']['objects']=[{'object_id':'foreign','original':'unknown','value':'true'}]
        with self.assertRaises(ValueError):checked_confirmation(info,run,task,info['server_instance_id'])
        info,run,task=documents();info['counts']['targets']+=1
        with self.assertRaises(ValueError):checked_confirmation(info,run,task,info['server_instance_id'])


class ConfirmationTransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QObject, Signal
        class Photos(QObject):
            stateChanged=Signal(str)
            @property
            def unresolved(p):return bool(p._command or p._session_command or p.confirmation_client.command)
            def _available(p):return True
            def _emit(p):p.confirmation_client.snapshot()
            def _error(p,code,message):p.errors.append(code)
            def _write_ready(p, *,resend=False,confirmation=False):return not getattr(p,'blocked',False) and p.state['can_write'] and (not p.unresolved or resend and confirmation)
            def _request(p,method,path,callback,**kw):p.requests.append((method,path,callback,kw))
        self.temp=tempfile.TemporaryDirectory(); self.p=Photos(); self.p._closed=False;self.p._epoch=1;self.p._journal=Path(self.temp.name)/'photo-command-fixture.json';self.p._command=None;self.p._session_command=None;self.p.busy=False;self.p.errors=[];self.p.requests=[]
        info,run,task=documents(); self.p.state={'run':run,'task':task,'server_instance_id':info['server_instance_id'],'connection':'ready','confirmation':info,'confirmation_images':{},'can_write':True}
        self.c=ConfirmationClient(self.p);self.p.confirmation_client=self.c
    def tearDown(self): self.c.timer.stop();self.temp.cleanup()

    def test_local_request_no_consent_no_quote_persisted_before_send(self):
        self.c.start({'method':'local_vlm'})
        self.assertTrue(self.c.path.exists());self.assertEqual(len(self.p.requests),1)
        body=self.p.requests[0][3]['body'];self.assertEqual(set(body),{'method','command_id','expected_server_instance_id'})
        self.assertNotIn('token', self.p.requests[0][3]);self.assertTrue(self.p.unresolved)
        self.c.start({'method':'local_vlm'});self.assertEqual(len(self.p.requests),1)
        self.c.start({'method':'local_vlm'},resend=True);self.assertEqual(self.p.requests[-1][3]['body']['command_id'],body['command_id'])

    def test_external_not_sent_without_explicit_true_and_exact_quote(self):
        quote=self.p.state['confirmation']['methods'][2]['quote_id']
        for body in ({'method':'external_vlm'},{'method':'external_vlm','consent':{'external_send':False},'expected_quote_id':quote},{'method':'external_vlm','consent':{'external_send':True},'expected_quote_id':'a'*64}):self.c.start(body)
        self.assertFalse(self.p.requests)
        self.c.start({'method':'external_vlm','consent':{'external_send':True},'expected_quote_id':quote});self.assertEqual(len(self.p.requests),1)

    def test_user_needs_native_admin_and_loaded_bound_crop_token_not_state(self):
        t=self.p.state['confirmation']['targets'][0]
        self.c.review(t['object_id'],t['condition_id'],'true');self.assertFalse(self.p.requests)
        self.c.admin=SimpleNamespace(_admin_eligible=lambda:True,_writable=lambda:True,_with_token=lambda cb:cb('native-fixture-secret'))
        self.c.review(t['object_id'],t['condition_id'],'true');self.assertFalse(self.p.requests)
        self.p.state['confirmation_images'][t['crop_uri']]='synthetic-loaded'
        self.c.review(t['object_id'],t['condition_id'],'false')
        method,path,cb,kw=self.p.requests[-1];self.assertEqual(kw['token'],'native-fixture-secret');self.assertEqual(kw['body']['verdicts'][0]['verdict'],'false');self.assertNotIn('native-fixture-secret',json.dumps(self.p.state))
        self.c.review(t['object_id'],t['condition_id'],None);self.assertIsNone(self.p.requests[-1][3]['body']['verdicts'][0]['verdict'])

    def test_prepare_guard_blocks_start_and_resend(self):
        self.p.blocked=True;self.c.start({'method':'local_vlm'});self.assertFalse(self.p.requests)
        self.p.blocked=False;self.c.start({'method':'local_vlm'});self.p.requests.clear()
        self.p.blocked=True;self.c.start({'method':'local_vlm'},resend=True);self.assertFalse(self.p.requests)

    def test_mismatched_command_method_sid_response_keeps_journal(self):
        for field in ('command_id','method','server_instance_id'):
            with self.subTest(field=field):
                self.c.command=None;self.p.requests.clear();self.c.start({'method':'local_vlm'})
                job={'job_id':'job','run_id':self.p.state['run']['run_id'],'command_id':self.c.command['command_id'],'server_instance_id':self.p.state['server_instance_id'],'method':'local_vlm','state':'succeeded',**{k:0 for k in ('total','done','yes','no','unsure','error','skipped')}}
                job[field]='external_vlm' if field=='method' else 'other'
                with self.assertRaises(ValueError):self.p.requests[-1][2]({'job':job})
                self.assertIsNotNone(self.c.command);self.assertTrue(self.c.path.exists())

    def test_unknown_command_not_auto_replayed_and_cannot_move_to_other_run(self):
        self.c.start({'method':'local_vlm'});cid=self.c.command['command_id'];self.p.requests.clear()
        self.c.refresh();self.assertEqual([r[0] for r in self.p.requests],['GET'])
        restored=ConfirmationClient(self.p);self.assertEqual(restored.command['command_id'],cid);restored.timer.stop()
        self.p.state['run']['run_id']='other';self.c.start({'method':'local_vlm'},resend=True);self.assertEqual(len(self.p.requests),1)

    def test_sid_bound_job_read_resolves_uncertain_command_without_resending(self):
        self.c.start({'method':'local_vlm'});self.c.refresh();get=self.p.requests[-1]
        info=copy.deepcopy(self.p.state['confirmation']);info['job']={'job_id':'job1','run_id':info['run_id'],'server_instance_id':info['server_instance_id'],'command_id':self.c.command['command_id'],'method':'local_vlm','state':'succeeded',**{k:0 for k in ('total','done','yes','no','unsure','error','skipped')}}
        get[2]({'confirmation':info});self.assertIsNone(self.c.command);self.assertFalse(self.c.path.exists());self.assertEqual(sum(r[0]=='POST' for r in self.p.requests),1)

    def posted_job(self, *, state='succeeded'):
        return {'job_id':'job_after_policy', 'run_id':self.p.state['run']['run_id'],
                'server_instance_id':self.p.state['server_instance_id'], 'command_id':self.c.command['command_id'],
                'method':self.c.command['method'], 'state':state,
                **{k:0 for k in ('total','done','yes','no','unsure','error','skipped')}}

    def test_start_reply_after_policy_invalidated_view_resolves_command_without_old_quote(self):
        self.c.start({'method':'local_vlm'})
        posted=self.p.requests[-1];job=self.posted_job()
        self.p._face_blur_revision=1
        self.p.state['confirmation']=None
        posted[2]({'job':job})
        self.assertIsNone(self.p.state['confirmation'])
        self.assertIsNone(self.c.command);self.assertFalse(self.c.path.exists())
        self.assertEqual([r[0] for r in self.p.requests],['POST','GET'])
        self.assertEqual(self.p.requests[-1][3]['face_blur_revision'],1)
        fresh,_,_=documents();fresh['job']=job
        self.p.requests[-1][2]({'confirmation':fresh})
        self.assertEqual(self.p.state['confirmation']['job'],job)
        self.assertEqual(sum(r[0]=='POST' for r in self.p.requests),1)

    def test_old_start_reply_cannot_overwrite_fresh_post_policy_confirmation(self):
        self.c.start({'method':'local_vlm'})
        posted=self.p.requests[-1];old_job=self.posted_job()
        self.p._face_blur_revision=1
        fresh,_,_=documents();fresh['job']={**old_job,'state':'running'}
        self.p.state['confirmation']=fresh
        posted[2]({'job':old_job})
        self.assertEqual(self.p.state['confirmation']['job']['state'],'running')
        self.assertEqual([r[0] for r in self.p.requests],['POST','GET'])

    def test_old_refresh_error_is_ignored_after_policy_change(self):
        self.c.refresh();request=self.p.requests[-1]
        self.p._face_blur_revision=1
        self.p.state['confirmation_error']=None
        self.assertTrue(request[3]['on_error']({'code':'old_policy_failure'}))
        self.assertIsNone(self.p.state['confirmation_error'])

    def test_token_dialog_policy_change_cannot_submit_unloaded_old_crop(self):
        target=self.p.state['confirmation']['targets'][0];callbacks=[]
        self.p.state['confirmation_images'][target['crop_uri']]='synthetic-loaded'
        self.c.admin=SimpleNamespace(_writable=lambda:True,_with_token=callbacks.append)
        self.c.review(target['object_id'],target['condition_id'],'true')
        self.assertEqual(len(callbacks),1)
        self.p._face_blur_revision=1;self.p.state['confirmation_images']={};self.p.state['confirmation']=None
        callbacks[0]('native-secret')
        self.assertEqual(self.p.requests,[])
        self.assertNotIn('native-secret',json.dumps(self.p.state))

    def test_review_reply_after_policy_change_reads_fresh_methods_without_reusing_old_response(self):
        target=self.p.state['confirmation']['targets'][0]
        self.p.state['confirmation_images'][target['crop_uri']]='synthetic-loaded'
        self.c.admin=SimpleNamespace(_writable=lambda:True,_with_token=lambda cb:cb('native-secret'))
        self.c.review(target['object_id'],target['condition_id'],'false')
        posted=self.p.requests[-1];old=copy.deepcopy(self.p.state['confirmation'])
        self.p._face_blur_revision=1;self.p.state['confirmation_images']={};self.p.state['confirmation']=None
        posted[2]({'confirmation':old})
        self.assertIsNone(self.p.state['confirmation'])
        self.assertEqual([r[0] for r in self.p.requests],['POST','GET'])
        self.assertNotIn('native-secret',json.dumps(self.p.state))

if __name__=='__main__': unittest.main()
