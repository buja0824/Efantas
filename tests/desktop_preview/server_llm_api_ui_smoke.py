"""Use the server's real credential handlers through native UI in a disposable sample server."""
import argparse
import importlib.util
import json
from pathlib import Path
import platform
import time
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from sample_server import ROOT,SampleServer

def load(name):
 s=importlib.util.spec_from_file_location(name,ROOT/'deploy/desktop_preview'/f'{name}.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 app=QApplication([]);app.setQuitOnLastWindowClosed(False);platform.processor()
 llm=load('server_llm');transport=load('connection_transport');fixture=SampleServer(a.out/'server');original=fixture.app
 async def scoped(scope,receive,send):
  if scope['type']=='http' and scope['method'] in ('GET','PUT','POST') and scope['path'] in ('/api/llm/credentials','/api/llm/credentials/import','/api/llm/reload','/api/llm/status'):
   fixture.requests.append((scope['method'],scope['path']));await fixture.ops.app(scope,receive,send)
  else:await original(scope,receive,send)
 fixture.app=scoped;fixture.start()
 parent=QWidget();parent.connection_profile={'method':'local'};parent.connection_blocker=lambda:''
 refreshes=[];assistant=SimpleNamespace(dialog=None,parent=lambda:parent,origin=f'http://127.0.0.1:{fixture.port}',profiles={'chat':{'provider':'openai','key':'synthetic-disposable-key','model':'fixture-model'}},refreshServer=lambda:refreshes.append(True))
 dialog=llm.CredentialDialog(assistant,transport);checks=[]
 def check(name,ok):
  checks.append({'name':name,'ok':bool(ok)})
  if not ok:raise AssertionError(name)
 def wait(predicate):
  end=time.monotonic()+12
  while time.monotonic()<end:
   if predicate():return
   QTest.qWait(30);time.sleep(.005)
  raise AssertionError('timeout')
 try:
  dialog.show();wait(lambda:dialog.can_write)
  config=fixture.ops._cfg_mod();path=Path(config.USER_LLM_ENV)
  check('sample config isolated',path.is_relative_to(a.out/'server'))
  # Subsequent reloads read only this fixture, never an installed user's secrets.
  config.env_candidates=lambda:[path]
  check('opening settings only reads',all(m=='GET' for m,p in fixture.requests))
  dialog.reuse();dialog.save();check('consent required',not path.exists())
  before=fixture.ops._llm_revision();dialog.consent.setChecked(True);dialog.save();wait(lambda:not dialog.busy)
  check('real handler saved',dialog.success and path.is_file())
  check('private file permissions',path.stat().st_mode&0o777==0o600)
  check('revision changed',before!=fixture.ops._llm_revision())
  check('only expected disposable key written','LLM_API_KEY=synthetic-disposable-key' in path.read_text())
  check('native entry cleared',not dialog.key.text())
  public=fixture.ops._llm_credentials_view();check('no key returned', 'synthetic-disposable-key' not in json.dumps(public))
  dialog.success=False;dialog.reload_consent.setChecked(True);dialog.reload();wait(lambda:not dialog.busy)
  check('real reload completed',dialog.success)
  expected=[('PUT','/api/llm/credentials'),('POST','/api/llm/reload')]
  source=a.out/'import.env';source.write_text('LLM_API_KEY=not-a-real-key\nLLM_API_MODEL=openai-fixture\nGEMINIAPI_KEY=not-a-real-key\nGEMINI_MODEL=gemini-fixture\nCLAUDEAPI_KEY=not-a-real-key\nCLAUDE_MODEL=claude-fixture\n')
  for app_provider,provider in (('gemini','gemini'),('claude','anthropic'),('openai','openai')):
   # Official provider endpoints keep their identity; only custom endpoints are custom.
   observed_provider=provider
   assistant.profiles['chat']={'provider':app_provider,'key':'not-a-real-key','model':provider+'-fixture'}
   dialog.success=False;dialog.reuse();dialog.save()
   check(provider+' reuse does not grant server consent',not dialog.busy and not dialog.consent.isChecked())
   dialog.consent.setChecked(True);dialog.save();wait(lambda:not dialog.busy)
   expected.append(('PUT','/api/llm/credentials'))
   public=fixture.ops._llm_credentials_view()
   check(provider+' PUT sets provider in real handler',dialog.success and public['provider']==observed_provider and fixture.ops._cfg_mod().read_env_file(path)['LLM_PROVIDER']==provider)
   check(provider+' native key cleared after save',not dialog.key.text() and 'not-a-real-key' not in json.dumps(public))
   dialog.success=False;dialog.import_path.setText(str(source));dialog.import_credentials()
   check(provider+' import requires separate consent',not dialog.busy)
   dialog.consent.setChecked(True)
   # Test server has a disposable home, so the real import home fence is retained.
   with patch.object(Path,'home',return_value=a.out.resolve()):
    dialog.import_credentials();wait(lambda:not dialog.busy)
   expected.append(('POST','/api/llm/credentials/import'))
   public=fixture.ops._llm_credentials_view()
   check(provider+' import selects only requested provider',dialog.success and public['provider']==observed_provider and public['model']==app_provider+'-fixture')
   check(provider+' provider label visible without key',llm.PROVIDER_DISPLAY_LABELS[observed_provider] in dialog.provider_status.text() and not dialog.key.text())
  check('requests limited to explicit actions',[(m,p) for m,p in fixture.requests if m!='GET']==expected)
  check('no external calls',not fixture.blocked)
  dialog.grab().save(str(a.out/'server-llm.png'))
 except Exception as e:checks.append({'name':'harness','ok':False,'error':str(e),'message':dialog.result.text(),'requests':fixture.requests})
 finally:dialog.shutdown();parent.close();fixture.stop()
 result={'passed':all(c['ok'] for c in checks),'checks':checks,'scope':'Real no-edge credential handlers, fake key and disposable config; no provider calls.'};(a.out/'server-llm-ui.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
