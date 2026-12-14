"""Native credential consent and HTTP boundaries; only disposable fake keys."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "server_llm_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from types import SimpleNamespace
import unittest
from PySide6.QtWidgets import QApplication,QWidget

ROOT=Path(__file__).resolve().parents[2]
def load(name):
 s=importlib.util.spec_from_file_location(name,ROOT/'deploy/desktop_preview'/f'{name}.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
llm=load('server_llm');transport=load('connection_transport')

class StatusTest(unittest.TestCase):
 def test_local_declaration_does_not_override_failed_health(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'local','ready':True}},'local':{'ready':False},'hints':[{'kind':'no_llm','do':'raw secret / detail'}]})
  self.assertIn(_KO["text_64f84d3868ab"],v['title']);self.assertNotIn('raw secret',str(v));self.assertIn(_KO["text_c0099f474b9d"],v['hints'][0])
 def test_external_not_called_is_not_authentication_success(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'external','ready':True}},'external':{'configured':True,'reachable':True,'auth_verified':False}})
  self.assertEqual(v['title'],_KO["text_17f05e5b7fb7"]);self.assertIn(_KO["text_fc3d924ec672"],v['message'])
 def test_source_and_environment_override_without_paths_or_key(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'external'}},'credentials':{'source':{'key':{'kind':'user_file','from':'/private/path'}},'env_override':['LLM_API_KEY'],'api_key':'fixture-private'}})
  self.assertEqual(v['source_label'],_KO["text_99cc3b436cbf"]);self.assertNotIn('/private',str(v));self.assertNotIn('fixture-private',str(v));self.assertTrue(v['hints'])
 def test_local_health_visible_even_when_external_is_selected(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'external'}},'local':{'ready':False,'listening':True,'url':'private-host','reason':'private-detail'},'external':{'configured':True}})
  self.assertEqual(v['local_sllm'],{'ready':False,'listening':True});self.assertNotIn('private-',str(v))
 def test_missing_local_health_is_unknown_not_stopped(self):
  for local in ({},{'ready':'true','listening':1}):
   v=llm.summary({'effective':{'query_compile':{'profile':'external'}},'local':local})
   self.assertEqual(v['local_sllm'],{'ready':None,'listening':None})
 def test_external_and_credential_providers_remain_distinct(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'external'}},'external':{'provider':'gemini'},'credentials':{'provider':'anthropic'}})
  self.assertEqual(v['provider'],'gemini');self.assertEqual(v['external_provider'],'gemini');self.assertEqual(v['credentials_provider'],'anthropic')
  self.assertEqual(v['provider_text'],_KO["text_0f77005a8fd8"])
 def test_missing_or_unknown_provider_is_not_assumed_openai(self):
  for name in (None, 'openai-compatible', 'private-secret', {'provider':'openai'}):
   v=llm.summary({'effective':{'query_compile':{'profile':'external'}},'external':{'provider':name}})
   self.assertIsNone(v['provider']);self.assertNotIn('private-secret',str(v));self.assertIn(_KO["text_dc0c487c9693"],v['provider_text'])
 def test_credentials_provider_is_visible_when_external_probe_omits_it(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'local'}},'credentials':{'provider':'anthropic'}})
  self.assertEqual(v['provider_label'],'Claude');self.assertEqual(v['provider_text'],_KO["text_595ad41f90c5"])
 def test_custom_server_provider_is_reported_as_compatible_not_verified_openai(self):
  v=llm.summary({'effective':{'query_compile':{'profile':'external'}},'external':{'provider':'custom'}})
  self.assertEqual(v['provider'],'custom');self.assertEqual(v['provider_label'],_KO["text_65ecf01d1773"])
 def test_ssh_token_command_has_no_forwarding_or_injected_shell(self):
  profile={'ssh_host':'device.test','ssh_user':'user','ssh_port':22,'api_port':8790}
  args=llm.ssh_token_args(profile,"/home/user/a'b/admin.token",transport)
  self.assertNotIn('-L',args);self.assertNotIn('-N',args);self.assertIn('StrictHostKeyChecking=yes',args);self.assertIn("'\"'\"'",args[-1])
  with self.assertRaises(ValueError):llm.ssh_token_args(profile,'/home/user/admin.token\nwhoami',transport)

class DialogTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'admin.token';self.path.write_text('t'*43);self.path.chmod(0o600)
  self.requests=[];self.response=200;self.metadata_status=200;self.redirect=None;self.refreshes=[];self.metadata_provider='openai'
  self.provider_metadata={p:{'default_model':p+'-fixture'} for p in llm.PROVIDER_LABELS}
  outer=self
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*a):pass
   def handle_request(self):
    body=json.loads(self.rfile.read(int(self.headers['Content-Length']))) if int(self.headers.get('Content-Length',0)) else None
    outer.requests.append((self.command,self.path,body,self.headers.get('X-Efantas-Token')))
    if self.command=='GET':
     code=outer.metadata_status;value={'auth':{'header':'X-Efantas-Token','token_file':str(outer.path)},'user_file':{'path':str(outer.path.with_name('llm.env'))},'model':'fixture','provider':outer.metadata_provider,'providers':outer.provider_metadata,'how':{'import':'POST /api/llm/credentials/import'}}
    else:code=outer.response;value={'ok':code==200,'test':{'ok':code==200},'llm_revision':'new','credentials':{'provider':(body or {}).get('provider',outer.metadata_provider)}}
    self.send_response(code)
    if outer.redirect:self.send_header('Location',outer.redirect)
    data=json.dumps(value).encode();self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
   do_GET=do_PUT=do_POST=handle_request
  self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
  self.parent=QWidget();self.parent.connection_profile={'method':'local'};self.parent.connection_blocker=lambda:''
  self.assistant=SimpleNamespace(dialog=None,parent=lambda:self.parent,origin=f'http://127.0.0.1:{self.server.server_port}',profiles={'chat':{'provider':'openai','model':'fixture','key':'synthetic-test-key'}},refreshServer=lambda:self.refreshes.append(True))
  self.dialog=llm.CredentialDialog(self.assistant,transport);self.dialog.show();self.wait(lambda:len(self.requests)>0 and self.dialog.can_write)
 def tearDown(self):
  self.dialog.shutdown();self.app.processEvents();self.parent.close();self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
 def wait(self,predicate):
  until=time.monotonic()+4
  while time.monotonic()<until:
   self.app.processEvents()
   if predicate():return
   time.sleep(.005)
  self.fail('native dialog timed out')
 def test_open_and_reuse_never_write_without_consent(self):
  self.dialog.reuse();self.dialog.save();self.dialog.reload();self.app.processEvents()
  self.assertEqual([r[0] for r in self.requests],['GET']);self.assertFalse(self.dialog.consent.isChecked())
 def test_confirmed_save_uses_native_token_and_clears_key(self):
  self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.dialog.save()
  self.wait(lambda:self.dialog.success)
  puts=[r for r in self.requests if r[0]=='PUT'];self.assertEqual(len(puts),1)
  self.assertEqual(puts[0][3],'t'*43);self.assertEqual(puts[0][2]['api_key'],'synthetic-test-key');self.assertTrue(puts[0][2]['test']);self.assertTrue(puts[0][2]['require_test_ok'])
  self.assertEqual(puts[0][2]['provider'],'openai')
  self.assertEqual(self.dialog.key.text(),'');self.assertNotIn('synthetic-test-key',self.dialog.result.text());self.assertTrue(self.refreshes)
 def test_refused_authentication_does_not_retry(self):
  self.response=422;self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.wait(lambda:not self.dialog.busy)
  self.assertIn(_KO["text_ff35dc0bc4ff"],self.dialog.result.text());self.assertEqual(len([r for r in self.requests if r[0]=='PUT']),1);self.assertFalse(self.dialog.success)
 def test_active_work_blocks_setting_changes(self):
  self.parent.connection_blocker=lambda:'running';self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.assertEqual(len(self.requests),1)
 def test_world_readable_token_refused(self):
  self.path.chmod(0o644);self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.assertFalse(self.dialog.busy);self.assertEqual(len(self.requests),1)
 def test_claude_reuse_copies_only_to_native_fields_before_consent(self):
  self.assistant.profiles['chat']={'provider':'claude','model':'claude-fixture','key':'not-a-real-key'}
  self.dialog.consent.setChecked(True);self.dialog.reuse();self.dialog.save();self.app.processEvents()
  self.assertEqual(self.dialog.provider.currentData(),'anthropic');self.assertEqual(self.dialog.url.text(),'https://api.anthropic.com/v1/chat/completions')
  self.assertEqual(self.dialog.model.text(),'claude-fixture');self.assertEqual(self.dialog.key.text(),'not-a-real-key')
  self.assertFalse(self.dialog.consent.isChecked());self.assertEqual([r[0] for r in self.requests],['GET'])
 def test_claude_confirmed_save_sets_anthropic_provider(self):
  self.assistant.profiles['chat']={'provider':'claude','model':'claude-fixture','key':'not-a-real-key'}
  self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.wait(lambda:self.dialog.success)
  puts=[r for r in self.requests if r[0]=='PUT'];self.assertEqual(len(puts),1)
  self.assertEqual(puts[0][2],{'provider':'anthropic','api_url':'https://api.anthropic.com/v1/chat/completions','api_key':'not-a-real-key','model':'claude-fixture','test':True,'require_test_ok':True})
  self.assertIn('Claude',self.dialog.provider_status.text());self.assertFalse(self.dialog.key.text())
 def test_old_server_cannot_silently_treat_other_provider_as_openai(self):
  self.dialog.meta.pop('providers');self.assistant.profiles['chat']['provider']='claude';self.dialog.reuse()
  self.assertFalse(self.dialog.key.text());self.assertIn(_KO["text_2e26352dd795"],self.dialog.result.text());self.assertEqual(len(self.requests),1)
 def test_selecting_provider_clears_key_and_requires_new_consent(self):
  self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.provider.setCurrentIndex(self.dialog.provider.findData('gemini'))
  self.assertFalse(self.dialog.key.text());self.assertFalse(self.dialog.consent.isChecked());self.assertEqual(self.dialog.model.text(),'gemini-fixture')
  self.assertEqual(len(self.requests),1)
 def test_gemini_reuse_shows_google_endpoint_without_sending_key(self):
  self.assistant.profiles['chat']={'provider':'gemini','model':'models/gemini-fixture','key':'gemini-synthetic-test-key'}
  self.dialog.consent.setChecked(True);self.dialog.reuse();self.dialog.save();self.app.processEvents()
  self.assertEqual(self.dialog.url.text(),'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions')
  self.assertEqual(self.dialog.model.text(),'gemini-fixture');self.assertEqual(self.dialog.key.text(),'gemini-synthetic-test-key')
  self.assertFalse(self.dialog.consent.isChecked());self.assertEqual([r[0] for r in self.requests],['GET'])
  self.assertNotIn('gemini-synthetic-test-key',self.dialog.result.text())
 def test_gemini_confirmed_save_keeps_explicit_server_consent(self):
  self.assistant.profiles['chat']={'provider':'gemini','model':'gemini-fixture','key':'gemini-synthetic-test-key'}
  self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.wait(lambda:self.dialog.success)
  puts=[r for r in self.requests if r[0]=='PUT'];self.assertEqual(len(puts),1)
  self.assertEqual(puts[0][1],'/api/llm/credentials')
  self.assertEqual(puts[0][2],{'api_url':'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
                            'api_key':'gemini-synthetic-test-key','model':'gemini-fixture','provider':'gemini','test':True,'require_test_ok':True})
  self.assertEqual(self.dialog.key.text(),'');self.assertFalse(self.dialog.consent.isChecked())
 def test_import_requires_consent_and_never_reads_server_key_into_app(self):
  self.dialog.provider.setCurrentIndex(self.dialog.provider.findData('gemini'));self.dialog.import_path.setText('/home/example/project/.env')
  self.dialog.import_credentials();self.assertEqual(len(self.requests),1)
  self.dialog.consent.setChecked(True);self.dialog.import_credentials();self.wait(lambda:self.dialog.success)
  posts=[r for r in self.requests if r[0]=='POST'];self.assertEqual(len(posts),1)
  self.assertEqual(posts[0][1],'/api/llm/credentials/import');self.assertEqual(posts[0][2],{'provider':'gemini','path':'/home/example/project/.env','test':True,'require_test_ok':True})
  self.assertEqual(posts[0][3],'t'*43);self.assertFalse(self.dialog.key.text());self.assertFalse(self.dialog.consent.isChecked())
 def test_import_sends_explicit_provider_for_every_supported_provider(self):
  for name in ('openai','gemini','anthropic'):
   self.dialog.success=False;self.dialog.provider.setCurrentIndex(self.dialog.provider.findData(name));self.dialog.import_path.setText('/home/example/app.env')
   self.dialog.consent.setChecked(True);self.dialog.import_credentials();self.wait(lambda:self.dialog.success)
   self.assertEqual(self.requests[-1][2]['provider'],name);self.assertNotIn('api_key',self.requests[-1][2])
 def test_import_rejects_relative_or_wrong_extension_or_control_characters(self):
  self.dialog.consent.setChecked(True)
  for path in ('.env','/home/user/key.txt','/home/user/a\n.env'):
   self.dialog.import_path.setText(path);self.dialog.import_credentials()
  self.assertEqual(len(self.requests),1)
 def test_import_connection_change_while_reading_token_prevents_transmission(self):
  waiting=[];self.dialog.token=waiting.append;self.dialog.import_path.setText('/home/example/.env');self.dialog.consent.setChecked(True);self.dialog.import_credentials()
  self.assistant.origin=None;waiting[0]('t'*43)
  self.assertEqual(len(self.requests),1);self.assertIn(_KO["text_d149e31e1402"],self.dialog.result.text())
 def test_save_consent_withdrawn_during_token_lookup_prevents_put(self):
  waiting=[];self.dialog.token=waiting.append;self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save()
  self.dialog.consent.setChecked(False);waiting[0]('t'*43)
  self.assertEqual(len(self.requests),1);self.assertFalse(self.dialog.busy);self.assertIn(_KO["text_9ef215a6a7a4"],self.dialog.result.text())
 def test_import_consent_withdrawn_during_token_lookup_prevents_post(self):
  waiting=[];self.dialog.token=waiting.append;self.dialog.import_path.setText('/home/example/.env');self.dialog.consent.setChecked(True);self.dialog.import_credentials()
  self.dialog.consent.setChecked(False);waiting[0]('t'*43)
  self.assertEqual(len(self.requests),1);self.assertFalse(self.dialog.busy);self.assertIn(_KO["text_9ef215a6a7a4"],self.dialog.result.text())
 def test_reload_consent_withdrawn_during_token_lookup_prevents_post(self):
  waiting=[];self.dialog.token=waiting.append;self.dialog.reload_consent.setChecked(True);self.dialog.reload()
  self.dialog.reload_consent.setChecked(False);waiting[0]('t'*43)
  self.assertEqual(len(self.requests),1);self.assertFalse(self.dialog.busy);self.assertIn(_KO["text_9ef215a6a7a4"],self.dialog.result.text())
 def test_redirect_does_not_forward_key_or_token(self):
  self.response=307;self.redirect=self.assistant.origin+'/other';self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save();self.wait(lambda:not self.dialog.busy)
  self.assertFalse(any(r[1]=='/other' for r in self.requests));self.assertIn(_KO["text_fe761bca388e"],self.dialog.result.text())
 def test_reload_requires_separate_consent(self):
  self.dialog.reload_consent.setChecked(True);self.dialog.reload();self.wait(lambda:self.dialog.success)
  self.assertEqual(self.requests[-1][0:2],('POST','/api/llm/reload'));self.assertEqual(self.requests[-1][2],{})
 def test_connection_change_during_token_read_prevents_transmission(self):
  waiting=[];self.dialog.token=waiting.append;self.dialog.reuse();self.dialog.consent.setChecked(True);self.dialog.save()
  self.assistant.origin=None;waiting[0]('t'*43)
  self.assertEqual(len(self.requests),1);self.assertIn(_KO["text_d149e31e1402"],self.dialog.result.text())
 def test_invalid_token_path_and_symlink_rejected(self):
  with self.assertRaises(ValueError):llm.local_token(self.path.with_name('.env'))
  other=self.path.with_name('saved');self.path.rename(other);self.path.symlink_to(other)
  with self.assertRaises(ValueError):llm.local_token(self.path)

if __name__=='__main__':unittest.main()
