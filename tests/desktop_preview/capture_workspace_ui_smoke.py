"""Role cards, retained request draft and contextual lower pane on a GET-only fixture."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'capture_workspace_ui_smoke.json').read_text(encoding='utf-8'))

import argparse, importlib.util, json
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from sample_server import SampleServer
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
def main():
 p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 app=QApplication([]);fixture=SampleServer(a.out/'server');fixture.seed_configuration();fixture.start()
 window=host.PreviewWindow(korean_profile(a.out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}');window.resize(1440,960);window.show();window.raise_();window.activateWindow();checks=[]
 def js(code):
  values=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append)
  for _ in range(300):
   if values:return json.loads(values[0]) if values[0] else None
   QTest.qWait(10)
  raise AssertionError('renderer did not respond')
 def check(name,ok):
  checks.append({'name':name,'ok':bool(ok)})
  if not ok:
   diagnostics=js("return {route:location.hash,lower:document.querySelector('#workflow-progress')?.innerHTML,main:document.querySelector('#main')?.textContent.slice(0,200)};")
   raise AssertionError(name+': '+json.dumps(diagnostics,ensure_ascii=False))
 try:
  for _ in range(150):
   if js('return !!window.EfantasDesktop?.ready;'):break
   QTest.qWait(40)
  # The fixture's search is running: once its state arrives the bar is busy and the lower pane opens by itself.
  for _ in range(150):
   if js("return document.querySelector('.lifecycle-bar')?.dataset.idle==='false'&&!document.querySelector('#workflow-progress').hidden;"):break
   QTest.qWait(40)
  check('mode selector is in upper right, above app exit controls',js("return !!document.querySelector('.app-bar-meta #workspace-open') && !document.querySelector('.sidebar #workspace-mode') && document.querySelector('#workspace-open').getBoundingClientRect().bottom<=document.querySelector('[data-lifecycle=exit]').getBoundingClientRect().top;"))
  check('a running search opens the execution pane in the Dockview layout',js("return EfantasPanels.snapshot().engine==='dockview'&&!document.querySelector('#workflow-progress').hidden&&document.querySelector('#workflow-toggle').getAttribute('aria-expanded')==='true';"))
  js("document.querySelector('#workflow-toggle').click();return true;");QTest.qWait(150)
  check('lower pane can be explicitly folded',js("return document.querySelector('#workflow-progress').hidden&&document.querySelector('#workflow-toggle').getAttribute('aria-expanded')==='false';"))
  js("document.querySelector('#workflow-toggle').click();return true;");QTest.qWait(150)
  check('lower pane can be expanded again without starting capture',js("return !document.querySelector('#workflow-progress').hidden&&document.querySelector('#workflow-toggle').getAttribute('aria-expanded')==='true';"))
  js("location.hash='connections';return true;");QTest.qWait(200)
  check('connection guidance provides a contextual shortcut without duplicated stages',js("const summary=document.querySelector('#workflow-progress [data-context-summary=connections]');return !!summary?.querySelector('a[href=\"#connections\"]')&&!summary.querySelector('[data-role-step],[aria-current=step]');"))
  js("location.hash='progress';return true;");QTest.qWait(200)
  check('lower pane summarizes legacy execution without duplicating its stage navigation',js("return !!document.querySelector('#workflow-progress .execution-summary') && !document.querySelector('#workflow-progress [data-role-step], #workflow-progress [aria-current=step]');"))
  check('compact checkbox and one-line label at normal width',js("const e=document.querySelector('#prompt-discover'),label=e?.closest('label').querySelector('span');if(!e||!label)return false;const r=e.getBoundingClientRect();return r.width<=18 && r.height<=18 && label.getBoundingClientRect().height<=parseFloat(getComputedStyle(label).lineHeight)+2;"))
  js(("const e=document.querySelector('#prompt-request');e.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ";e.dispatchEvent(new Event('input',{bubbles:true}));return true;"))
  for mode in ['beginner','developer','researcher','general']:
   js("document.querySelector('#workspace-open').click();return true;")
   check(mode+' card dialog contains four reachable choices',js("return document.querySelector('#workspace-dialog').open && document.querySelectorAll('#workspace-mode input').length===4;"))
   check(mode+' loading is shown before changing the mode',js("document.querySelector('#workspace-mode input[value="+mode+"]').click();return !document.querySelector('#workspace-switch-overlay').hidden && document.querySelector('#main').getAttribute('aria-busy')==='true';"))
   QTest.qWait(400)
   check(mode+' finishes without losing draft or native popup grab',js("return EfantasDesktop.workspace.snapshot().mode==='"+mode+("' && document.querySelector('#workspace-switch-overlay').hidden && document.querySelector('#prompt-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ';')) and app.activePopupWidget() is None)
  window.view.grab().save(str(a.out/'workspace.png'))
  window.resize(900,720);QTest.qWait(300)
  check('small layout stays inside viewport',js("return document.body.scrollWidth<=innerWidth+1 && document.querySelector('#workflow-progress').getBoundingClientRect().bottom<=innerHeight+1;"))
  check('no JavaScript renderer errors',not window.page.console_errors)
 except Exception as e:checks.append({'name':'harness','ok':False,'error':str(e)})
 checks.append({'name':'navigation and role selection use only fixture GETs','ok':all(m=='GET' for m,p in fixture.requests)})
 window.exit_approved=True;window.close();QTest.qWait(100);fixture.stop()
 checks.append({'name':'no external calls or model and device commands','ok':not fixture.blocked,'blocked':fixture.blocked})
 report={'passed':all(c['ok'] for c in checks),'checks':checks,'external_calls':False,'device_commands':False};(a.out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False));return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
