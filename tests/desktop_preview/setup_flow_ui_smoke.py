"""Inline onboarding in the real Qt desktop against an isolated GET-only fixture."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'setup_flow_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import time
from PySide6.QtWidgets import QApplication,QDialog
from PySide6.QtTest import QTest
from sample_server import SampleServer,ROOT
spec=importlib.util.spec_from_file_location('setup_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 app=QApplication([]);app.setQuitOnLastWindowClosed(False);platform.processor()
 fixture=SampleServer(a.out/'server');fixture.seed_configuration();fixture.seed_tasks();fixture.seed_domains();fixture.start()
 origin=f'http://127.0.0.1:{fixture.port}'
 fixture.inputs_enabled=True;fixture.ops.CFG.jetson='local';fixture.ops.CFG.no_edge=False
 fixture.ops.RT.update(at=time.time(),mono=time.monotonic(),info={'os':'Linux'},probing=False,error=None)
 fixture.ops._device_inputs=lambda refresh=False:{'inputs':[{'source_id':'cam:usb','type':'camera','name':_KO['text_001'],'runner_input':'0','available':True}]}
 fixture.layer_responses['/api/llm/status']=(200,{'effective':{'query_compile':{'profile':'local','ready':False}},'local':{'ready':False},'external':{'configured':False},'hints':[{'kind':'no_llm'}]},0)
 fixture.health_responses['/api/health']=(200,{'service':'efantas-ops-web','ok':True,'mode':'edge','device':{'host':'local'}},0)
 fixture.operation_responses['/api/runtime']=(200,{'runtime':{'host':'local','status':'online'}},0)
 fixture.operation_responses['/api/device/inputs']=(200,{'inputs':[{'source_id':'cam:usb','type':'camera','name':_KO['text_001'],'runner_input':'0','available':True}]},0)
 host.local_module('connection_profiles').ProfileStore(a.out/'profile').save({'name':_KO['text_002'],'method':'local','origin':origin})
 controller=host.WorkspaceController(app,korean_profile(a.out/'profile'));checks=[];phases=[]
 def isolate(window):
  f=window.setup_client;f.installation.local_candidates=lambda:[];f.installation.receipts=lambda:[]
  Probe=f.transport.HealthProbe;original=Probe.start
  def start(p,url):
   if url==origin:original(p,url)
   else:p.finished.emit(False,'fixture only',{})
  Probe.start=start
  f.stateChanged.connect(lambda raw:phases.append(json.loads(raw)['phase']))
 controller.windowChanged.connect(isolate)
 def wait(condition,seconds=20):
  end=time.monotonic()+seconds
  while time.monotonic()<end:
   if condition():return
   QTest.qWait(40);time.sleep(.01)
  raise AssertionError('UI wait timed out')
 def settled(condition,seconds=20):
  try:wait(condition,seconds);return True
  except AssertionError:return False
 def js(code):
  values=[];controller.window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append);wait(lambda:bool(values))
  return json.loads(values[0]) if values[0] else None
 def check(name,value):
  checks.append({'name':name,'ok':bool(value)})
  if not value:raise AssertionError(name)
 try:
  first=controller.open({'welcome':True});wait(lambda:js('return !!window.EfantasDesktop?.ready'))
  check('two device cards on first screen',js('return document.querySelectorAll(".welcome-start [data-setup-target]").length')==2)
  check('no startup dialog',not any(w.isVisible() for w in app.topLevelWidgets() if isinstance(w,QDialog)))
  check('LLM setup encouraged before choosing a device',js('return !!document.querySelector(".welcome-start").previousElementSibling?.classList.contains("llm-setup-card")'))
  first.assistant_client.restore_session({'profiles':{'chat':{'provider':'openai','model':'fixture-model','key':'fixture-private-session-key'},'analysis':None},'analysis_same':True,'purpose':'chat'})
  check('configured app LLM shown without exposing key',js('return document.querySelector(".llm-setup-card").textContent.includes("fixture-model") && !document.body.textContent.includes("fixture-private-session-key")'))
  js('document.querySelector("[data-setup-target=local]").click();return true')
  wait(lambda:controller.window is not first)
  # A guided connection opens New analysis (since 11-04). The device page keeps
  # the connection details and, folded, the device-search input chooser.
  check('guided connection opens New analysis',settled(lambda:js('return !!window.EfantasDesktop?.ready && location.hash==="#photo-tasks"')))
  js("location.hash='#connections';return true")
  wait(lambda:js('return location.hash==="#connections" && !!document.querySelector("[data-source-select]")'))
  check('explicit device click reuses the only saved server',controller.window.connection_profile['origin']==origin)
  check('initial LLM settings survive device window replacement',controller.window.assistant_client.profiles['chat']['key']=='fixture-private-session-key')
  check('MCP does not auto-connect to a different server',controller.window.assistant_client.mcp.process is None)
  wait(lambda:controller.window.assistant_client.server_state['status']=='ready')
  check('observed unavailable local LLM shown',controller.window.assistant_client.server_state.get('observed') is True and _KO['text_003'] in controller.window.assistant_client.server_state['title'])
  # The server's LLM has its own block in the LLM card, showing the observed status.
  server_title=controller.window.assistant_client.server_state['title']
  check('server LLM status is displayed separately',js(('const server=document.querySelector(".llm-setup-card .llm-setup-server");return !!server && server.querySelector("strong")?.textContent===' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ' && server.textContent.includes(' + _ko_json.dumps(server_title, ensure_ascii=False) + ')')))
  check('connection progress reported','scanning' in phases and 'connecting' in phases)
  check('advanced settings collapsed',js('const s=[...document.querySelectorAll(".setup-advanced")];return s.length>0 && s.every(d=>!d.open)'))
  check('no automatic source dialog',controller.window.source_client.dialog is None)
  # Open the folded device-search input section the way a user does.
  js('document.querySelector(".setup-legacy > summary").click();return true')
  wait(lambda:js('return document.querySelector(".setup-legacy").open'))
  check('USB camera visible inside app',js(('return document.querySelector(".setup-legacy [data-source-select]").textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
  js('document.querySelector("[data-source-select]").click();return true')
  wait(lambda:controller.window.source_client.selection is not None)
  check('stable source selected',controller.window.source_client.selection['source_id']=='cam:usb')
  check('next step enabled',js('return !!document.querySelector(".setup-selected a[href=\\"#progress\\"]")'))
  js('document.querySelector("[data-setup-source=file]").click();return true')
  check('file picker available inline',js('return !!document.querySelector("[data-source-file]")'))
  js('document.querySelector("[data-setup-source=screen]").click();return true')
  check('PC screen choice available',js('return !document.querySelector("[data-source-screen]").disabled'))
  js('document.querySelector("[data-setup-source=camera]").click();return true')
  # The input section shares the advanced look; opening it must not unfold the advanced settings.
  check('advanced settings stay folded while choosing an input',js('return document.querySelector(".setup-legacy").open && !document.querySelector(".setup-advanced:not(.setup-legacy)").open'))
  # Show the chosen input in the evidence picture: scroll it into view and let two frames paint.
  js('document.querySelector(".setup-legacy").scrollIntoView({block:"start"});window.setupShot=false;requestAnimationFrame(()=>requestAnimationFrame(()=>{window.setupShot=true;}));return true')
  wait(lambda:js('return window.setupShot===true'))
  controller.window.grab().save(str(a.out/'inline-setup.png'))
  js("location.hash='#settings';return true")
  wait(lambda:js('return !!document.querySelector(".sllm-preparation")'))
  check('two sLLM locations and six inline radio choices',js('return document.querySelectorAll("[data-sllm-scope]").length===2 && document.querySelectorAll(".sllm-choice input[type=radio]").length===6'))
  check('local preference is explicitly not applied to server',js(('return document.querySelector(".sllm-pending-note").textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')')))
  check('request-server failed health remains separate from device state',js(('return document.querySelector("[data-sllm-scope=request_server] .sllm-observation").textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')')))
  check('unknown and stale observations cannot show ready',js(("const view=EfantasSllmPreparation.observations({status:'offline',observed:true,local_sllm:{ready:true}},{fresh:false,target:{runtime:{status:'online'}},edge_llm:{observed:{up:true}}});return view.every(row=>row.status.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + '))')))
  check('external API and device sLLM are independent observations',js(("const view=EfantasSllmPreparation.observations({status:'ready',observed:true,profile:'external',local_sllm:{ready:false}},{fresh:true,target:{runtime:{status:'online'}},edge_llm:{observed:{up:true}}});return view[0].status.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ') && view[0].note.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ') && view[1].status.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
  js('document.querySelector("[name=sllm-request_server][value=manual]").click();return true')
  wait(lambda:controller.window.desktop_settings.sllm_preferences['request_server']=='manual')
  js('document.querySelector("[name=sllm-analysis_device][value=on_connect]").click();return true')
  wait(lambda:controller.window.desktop_settings.sllm_preferences['analysis_device']=='on_connect')
  js('const input=document.querySelector("#sllm-idle-minutes");input.value="0";input.dispatchEvent(new Event("change",{bubbles:true}));return true')
  wait(lambda:controller.window.desktop_settings.sllm_preferences['idle_minutes']==0)
  check('independent policies stored with auto-stop disabled',controller.window.desktop_settings.sllm_preferences=={'request_server':'manual','analysis_device':'on_connect','idle_minutes':0})
  js('window.sllmBeforeReload=true;location.reload();return true')
  wait(lambda:js('return !!window.EfantasDesktop?.ready && !window.sllmBeforeReload'))
  js("location.hash='#settings';return true")
  wait(lambda:js('return !!document.querySelector("[name=sllm-request_server][value=manual]")?.checked'))
  check('policies and idle timeout survive renderer reload',js('return document.querySelector("[name=sllm-analysis_device][value=on_connect]").checked && document.querySelector("#sllm-idle-minutes").value==="0"'))
  check('new terminology supports keyboard help',js(('const term=[...document.querySelectorAll(".sllm-preparation .term-help-word")].find(e=>e.textContent===' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ');term.focus();term.dispatchEvent(new KeyboardEvent("keydown",{key:"F1",bubbles:true}));const ok=!document.querySelector("#term-help-tooltip").hidden && document.querySelector("#term-help-tooltip").textContent.includes(' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ');term.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true}));return ok')))
  fixture.layer_responses['/api/llm/status']=(200,{'effective':{'query_compile':{'profile':'external'}},'local':{'ready':True},'external':{'configured':True},'observed_at':'fixture-time'},0)
  js('document.querySelector("[data-sllm-refresh]").click();return true')
  wait(lambda:js(('return document.querySelector("[data-sllm-scope=request_server] .sllm-observation").textContent.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
  check('read-only refresh updates settings while external is selected',js(('return document.querySelector("[data-sllm-scope=request_server]").textContent.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')')))
  fixture.layer_responses['/api/llm/status']=(503,{'error':'fixture unavailable'},0)
  js('document.querySelector("[data-sllm-refresh]").click();return true')
  wait(lambda:js(('return document.querySelector("[data-sllm-scope=request_server] .sllm-observation").textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')')))
  check('failed refresh clears successful observation',controller.window.assistant_client.server_state['status']=='unavailable')
  controller.window.resize(1440,1000)
  js('document.querySelector(".sllm-preparation").scrollIntoView({block:"start"});return true');QTest.qWait(250)
  controller.window.grab().save(str(a.out/'sllm-settings-wide.png'))
  controller.window.resize(900,850);QTest.qWait(300)
  check('narrow sLLM cards stay within panel',js('const p=document.querySelector(".sllm-preparation").getBoundingClientRect();return [...document.querySelectorAll("[data-sllm-scope]")].every(el=>el.getBoundingClientRect().right<=p.right+1)'))
  check('radio has compact fixed size',js('const r=document.querySelector(".sllm-choice input").getBoundingClientRect();return r.width<=20 && r.height<=20'))
  controller.window.grab().save(str(a.out/'sllm-settings-narrow.png'))

  check('no renderer exceptions',not controller.window.page.console_errors)
  check('only GET requests',all(m=='GET' for m,p in fixture.requests))
 except Exception as e:
  checks.append({'name':'harness','ok':False,'error':str(e)})
  if controller.window:
   print('console',controller.window.page.console_errors);print('phases',phases);print('profile',controller.window.connection_profile);print('setup',controller.window.setup_client.phase,controller.window.setup_client.message);print('page',js('return {hash:location.hash,ready:window.EfantasDesktop?.ready,text:document.querySelector(\"#main\")?.innerText.slice(0,2000)}'));print('requests',fixture.requests[-12:])
 finally:
  if controller.window:controller.window.exit_approved=True;controller.window.close()
  fixture.stop()
 result={'passed':all(c['ok'] for c in checks),'checks':checks};(a.out/'setup-ui.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
