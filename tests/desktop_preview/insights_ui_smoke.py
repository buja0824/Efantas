"""Insights Qt/WebChannel/real HTTP smoke; disposable server and synthetic insight states."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'insights_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from sample_server import SampleServer,ROOT
spec=importlib.util.spec_from_file_location('insights_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
 app=QApplication([]);app.setQuitOnLastWindowClosed(False);platform.processor()
 fixture=SampleServer(args.out/'server',feedback=True);fixture.seed_configuration();fixture.seed_tasks();fixture.seed_domains();fixture.insights_enabled=True
 fixture.ops.JOB['running']=False
 fixture.ops.STATE['search'].update(status='running',generation=5);fixture.ops.SEARCH['generation']=5
 first=fixture.ops.STATE['events'][0];first.update(report_status='capped',report=None,run_id='fixture-run',received_at=time.time(),gates={'head_visible':True},unjudged=['color']);first['origin']['tracks']=[3]
 second=fixture.ops.STATE['events'][1];second.update(report_status='off',run_id='older-run');second.setdefault('origin',{})['tracks']=[3]
 calibration={'generation':5,'mode':'propose','calibration':{'status':'proposed','message':_KO['text_001'],'changes':[_KO['text_002']],'judged':{'match':4,'no_match':6,'unclear':1},'verification':{'current':{'tp':4,'fp':6},'proposed':{'tp':4,'fp':2},'recall_checkable':False}}}
 fixture.layer_responses['/api/search/calibration']=(200,calibration,0)
 fixture.layer_responses['/api/search/summaries']=(200,{'generation':5,'every_min':15,'summaries':[{'id':'2','text':_KO['text_003'],'n_events':4,'from':'10:00','to':'10:15','model':'fixture'},{'id':'1','text':_KO['text_004'],'n_events':3,'from':'09:45','to':'10:00','model':'fixture'}]},0)
 fixture.layer_responses['/api/llm/routing']=(200,{'routing':{'report':{'model':'fixture-mini','configured':'fixture-mini','source':'default(openai)'}},'purposes':{'report':_KO['text_005']},'revision':'test'},0)
 fixture.layer_responses['/api/llm/usage']=(200,{'today_cost_usd':.012,'days':{'2026-09-27':{'cost_usd':.012,'by_purpose':{'report':{'fixture-mini':{'calls':4,'cost_usd':.012,'unpriced_calls':1}}}}}},0)
 fixture.start();window=host.PreviewWindow(korean_profile(args.out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_search=True,allow_configuration=True,allow_feedback=True)
 checks=[]
 def wait(condition,seconds=20):
  end=time.monotonic()+seconds
  while time.monotonic()<end:
   if condition():return
   QTest.qWait(30)
  raise AssertionError('UI wait timed out')
 def js(code):
  values=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append);wait(lambda:bool(values));return json.loads(values[0]) if values[0] else None
 def check(name,value):
  checks.append({'name':name,'ok':bool(value)})
  if not value:raise AssertionError(name)
 try:
  window.show();wait(lambda:js('return !!window.EfantasDesktop?.ready && EfantasDesktop.provider.snapshot().connected'))
  js("location.hash='results';return true");wait(lambda:js('return !!document.querySelector(".result-entry .feedback-quick")'))
  check('quick verdicts on every retained result',js('return document.querySelectorAll(".result-entry .feedback-quick").length===EfantasDesktop.provider.snapshot().events.length'))
  check('capped report and unknown groups distinct',js(('return document.querySelector(".result-detail").textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ') && document.querySelector(".result-detail").textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')')))
  js('document.querySelector(".result-entry [data-verdict=false_positive]").click();return true')
  wait(lambda:first.get('feedback',{}).get('verdict')=='false_positive')
  wait(lambda:js('return !!document.querySelector(".result-entry [data-action=feedback-open]")'))
  js('document.querySelector(".result-entry [data-action=feedback-open]").click();return true');wait(lambda:js('return document.querySelector("#feedback-dialog").open'))
  check('optional actual value inputs exist',js('return document.querySelectorAll("[data-feedback-group]").length>0'))
  group=js(('const e=document.querySelector("[data-feedback-group]");e.value=' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ';document.querySelector("#feedback-save").click();return e.dataset.feedbackGroup'))
  wait(lambda:first.get('feedback',{}).get('groups',{}).get(group)==_KO['text_008'])
  check('actual value saved in real feedback endpoint',first['feedback']['groups'][group]==_KO['text_008'])
  js('const s=document.querySelector("[data-alarm-filter=track]");s.value=s.options[1].value;s.dispatchEvent(new Event("change",{bubbles:true}));return true')
  check('same numeric track in another run excluded',js('return document.querySelectorAll(".result-entry").length===1'))
  window.grab().save(str(args.out/'results.png'))
  js("location.hash='monitor';return true");wait(lambda:js('return document.querySelector("[data-key=search-calibration]")?.textContent.includes("6 → 2")'))
  check('monitor quick verdict list',js('return !!document.querySelector(".monitor-alarms .feedback-quick")'))
  check('proposed actions and latest summary',js(('return !document.querySelector("[data-insight=apply]").disabled && document.querySelector(".insight-summary").textContent.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
  js('document.querySelector("[data-key=summary-history]").open=true;return true');window.insights.refresh();QTest.qWait(150)
  check('summary disclosure survives poll',js('return document.querySelector("[data-key=summary-history]").open'))
  # Only summary invokes the real sample POST endpoint: it must decline without an external call.
  js('document.querySelector("[data-insight=summary]").click();return true');wait(lambda:any(m=='POST' and p=='/api/search/summary' for m,p in fixture.requests));wait(lambda:not window.insights.busy)
  check('sample summary returns a reason without external inference',not window.insights.unresolved and bool(window.insights.message))
  for mode in ('beginner','general','developer','researcher'):
   js("EfantasDesktop.workspace.select('"+mode+"');location.hash='progress';return true")
   wait(lambda:js('return !!document.querySelector("[data-key=search-calibration]")'))
   check(mode+' sees calibration and advanced options',js('return !!document.querySelector("[data-search-option=calibrate]") && !!document.querySelector("[data-key=search-summaries]")'))
  js('const s=document.querySelector("[data-search-option=report_max_per_hour]");s.value="0";s.dispatchEvent(new Event("change",{bubbles:true}));return true')
  check('disabled report value remains zero after rerender',js('return document.querySelector("[data-search-option=report_max_per_hour]").value==="0"'))
  js('document.querySelector("[data-key=search-calibration]").scrollIntoView({block:"start"});return true');QTest.qWait(100)
  window.grab().save(str(args.out/'progress.png'))
  js("location.hash='settings';return true");wait(lambda:js('return document.querySelector("[data-key=llm-routing]")?.textContent.includes("fixture-mini")'))
  check('estimated cost and price gaps visible',js(('return document.querySelector("[data-key=llm-usage]").textContent.includes("$0.0120") && document.querySelector("[data-key=llm-usage]").textContent.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ')')))
  window.resize(900,700);QTest.qWait(200)
  check('narrow window has no horizontal page overflow',js('const m=document.querySelector("#main");return m.scrollWidth<=m.clientWidth+1'))
  js('document.querySelector("[data-key=llm-routing]").scrollIntoView({block:"start"});return true');QTest.qWait(100)
  window.grab().save(str(args.out/'settings.png'))
  js("location.hash='monitor';return true");wait(lambda:js('return !!document.querySelector("[data-insight=apply]")'))
  window.insights.connection('{"status":"offline"}');QTest.qWait(100)
  check('offline calibration actions disabled',js('return document.querySelector("[data-insight=apply]")?.disabled!==false'))
  check('no renderer errors',not window.page.console_errors)
 except Exception as e:checks.append({'name':'harness','ok':False,'error':str(e),'console':window.page.console_errors,'insight_message':window.insights.message,'busy':window.insights.busy,'blocker':window.connection_blocker()})
 finally:
  window.prompt_flow.cancel();window.insights.unresolved=False;window.close();fixture.stop()
 checks.append({'name':'no external socket/model/process','ok':not fixture.blocked,'blocked':fixture.blocked})
 checks.append({'name':'writes restricted to feedback and explicit sample summary','ok':all(m=='GET' or m=='POST' and (p.endswith('/feedback') or p=='/api/search/summary') for m,p in fixture.requests)})
 report={'passed':all(c['ok'] for c in checks),'checks':checks,'requests':fixture.requests};(args.out/'insights-ui.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':report['passed'],'checks':len(checks),'failures':[c for c in checks if not c['ok']]},ensure_ascii=False),flush=True);return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
