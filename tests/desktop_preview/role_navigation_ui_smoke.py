"""Role cards navigate once, with no backend mutations or implicit confirmations."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'role_navigation_ui_smoke.json').read_text(encoding='utf-8'))

import argparse,importlib.util,json,platform,time
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from sample_server import SampleServer,ROOT
spec=importlib.util.spec_from_file_location('nav_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
def main():
 parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True);args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
 app=QApplication([]);platform.processor();fixture=SampleServer(args.out/'server');fixture.seed_configuration();fixture.seed_tasks();fixture.seed_domains();fixture.start()
 window=host.PreviewWindow(korean_profile(args.out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_search=True);window.show();checks=[]
 def wait(fn,seconds=15):
  until=time.monotonic()+seconds
  while time.monotonic()<until:
   if fn():return
   QTest.qWait(40)
  raise AssertionError('timed out')
 def settled(fn,seconds=15):
  try:wait(fn,seconds);return True
  except AssertionError:return False
 def js(source):
  values=[];window.page.runJavaScript('JSON.stringify((()=>{'+source+'})())',values.append);wait(lambda:bool(values));return json.loads(values[0]) if values[0] else None
 def check(name,value):
  checks.append({'name':name,'ok':bool(value)})
  if not value:raise AssertionError(name)
 try:
  # A first /api/device read that times out (6 s) is retried on the app's
  # 10-second poll, so the start-up waits allow more than one poll cycle.
  wait(lambda:js('return window.EfantasDesktop?.ready'),40);js('location.hash="models";return true');wait(lambda:js('return EfantasDesktop.models.snapshot().status==="ready"'),40)
  # Wait for the control instead of a fixed pause, press it, then let the page
  # settle before reading the outcome (still polled, so a slow frame is not a failure).
  def press(route,step):
   wait(lambda:js('return location.hash==="#'+route+'" && !!document.querySelector("#main [data-role-step='+step+']")'))
   js('document.querySelector("#main [data-role-step='+step+']").click();return true')
  for mode in ('beginner','general','developer','researcher'):
   js('EfantasDesktop.workspace.select('+json.dumps(mode)+');location.hash="models";return true')
   wait(lambda:js('return EfantasDesktop.workspace.snapshot().mode==='+json.dumps(mode)))
   # Drop the previous mode's focus so this mode's card has to move it again.
   js('document.activeElement?.blur();return true')
   press('models','limits');QTest.qWait(250)
   check(mode+' model card jumps directly to its details',settled(lambda:js('return !!document.querySelector(".model-detail[data-role-focus]") && document.activeElement.matches(".model-detail")')))
   received=js('return EfantasDesktop.models.snapshot().updatedAt')
   js('EfantasDesktop.provider.refresh();return true');QTest.qWait(500)
   # Read focus after the refreshed model data has been drawn.
   check(mode+' refreshed model data is drawn',settled(lambda:js('return EfantasDesktop.models.snapshot().updatedAt!=='+json.dumps(received)),10))
   check(mode+' target keeps focus during refresh',js('return document.activeElement.matches(".model-detail[data-role-focus]")'))
  # The request step now requires a usable source. Seed a remembered manual
  # selection as the user's prior choice; this performs no read or analysis.
  js('location.hash="progress";return true')
  wait(lambda:js('return location.hash==="#progress"') and not window.source_client.busy)
  window.source_client.remember({'kind':'manual','label':'Synthetic prior input','source':'fixture-video.mp4','usable':True})
  wait(lambda:js('return document.querySelector("#main")?.textContent.includes("Synthetic prior input")'))
  js('location.hash="search";return true')
  press('search','request');QTest.qWait(450)
  check('request card opens the actual input',settled(lambda:js('return location.hash==="#progress" && document.activeElement.id==="prompt-request"')))
  js('location.hash="search";return true')
  press('search','plan');QTest.qWait(450)
  check('missing plan preserves the current screen and explains its prerequisite',settled(lambda:js(('const n=document.querySelector("#action-notice");return location.hash==="#search"&&n&&!n.hidden&&n.textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')'))))
  js('location.hash="results";return true')
  press('results','export');QTest.qWait(300)
  check('sharing card opens experiment notebook',settled(lambda:js('return location.hash==="#experiments"')))
  window.view.grab().save(str(args.out/'navigation.png'))
  check('no confirmation dialog opened',not js('return !!document.querySelector("dialog[open]")'))
  check('no renderer errors',not window.page.console_errors)
  check('no backend write or device calls',all(m=='GET' for m,p in fixture.requests) and not fixture.blocked)
 except Exception as e:
  checks.append({'name':'harness','ok':False,'error':str(e)});window.view.grab().save(str(args.out/'failure.png'));print(window.page.console_errors);print(js('return {route:location.hash,activeId:document.activeElement.id,activeTag:document.activeElement.tagName,requestDisabled:document.querySelector("#prompt-request")?.disabled,flow:EfantasDesktop?.flow.snapshot(),status:EfantasDesktop?.models.snapshot().status,detail:!!document.querySelector(".model-detail"),text:document.querySelector("#main")?.textContent.slice(0,400)}'))
 finally:
  window.exit_approved=True;window.close();fixture.stop()
 result={'passed':all(c['ok'] for c in checks),'checks':checks};(args.out/'navigation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
