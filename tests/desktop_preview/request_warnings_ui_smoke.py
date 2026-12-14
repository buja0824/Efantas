"""Actual Qt WebEngine widgets for guided/manual warning reviews, without a server."""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'request_warnings_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineWidgets import QWebEngineView

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / 'deploy/ops_web/static/desktop'

SCRIPT = ('''
const checks=[];
function check(name,value){checks.push({name,ok:!!value});if(!value)throw Error(name);}
const main=document.querySelector('#main');
const signal=()=>({connect(fn){this.fn=fn},disconnect(){this.fn=null},emit(value){this.fn?.(JSON.stringify(value))}});
const preferences={get:()=>({}),set(){}};
globalThis.EfantasSearchOptions={defaults:{},render:()=>''};
const changed=signal(),calls=[];
const bridge={stateChanged:changed,prepare:v=>calls.push(v),start:()=>calls.push('start'),refresh(){}};
let flow;
const redraw=()=>{if(flow)main.innerHTML=flow.render({connected:true},null)};
flow=EfantasPromptFlow.create(bridge,{preferences},'fixture',redraw);
flow.prepareRequest(''' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ''');
const plan={selection:{context:''' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ',label:' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "},source:'front=0',models:[],steps:[],llm:{query_compile:'local',report:'local'},preview:{preview_token:'first',interpretation:{summary:" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ''',coverage_warnings:[{keyword:'<img src=x onerror=alert(1)>',group:'taxi'}]}}};
const review={phase:'review',title:''' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ''',history:[],plan};
changed.emit(review);
const warning=main.querySelector('.query-coverage-warnings');
check('guided warning appears before checkbox',!!warning&&(warning.compareDocumentPosition(main.querySelector('#prompt-accept-interpretation'))&Node.DOCUMENT_POSITION_FOLLOWING));
check('untrusted warning remains plain text',warning.textContent.includes('<img')&&!warning.querySelector('img'));
check('warning does not accept automatically',!main.querySelector('#prompt-accept-interpretation').checked&&main.querySelector('#prompt-run').getAttribute('aria-disabled')==='true');
main.querySelector('#prompt-accept-interpretation').click();
check('explicit consent can continue despite soft warning',main.querySelector('#prompt-run').getAttribute('aria-disabled')!=='true');
const omitted=structuredClone(review);delete omitted.plan.preview.interpretation.coverage_warnings;changed.emit(omitted);
check('same query poll retains warning and consent',!!main.querySelector('.query-coverage-warnings')&&main.querySelector('#prompt-accept-interpretation').checked);
const newWarning=structuredClone(review);newWarning.plan.preview.interpretation.coverage_warnings.push({keyword:''' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ''',group:'gender'});changed.emit(newWarning);
check('added warning revokes earlier consent',!main.querySelector('#prompt-accept-interpretation').checked&&main.querySelector('#prompt-run').getAttribute('aria-disabled')==='true');
const next=structuredClone(omitted);next.plan.preview.preview_token='second';changed.emit(next);
check('new query removes old warnings and consent',!main.querySelector('.query-coverage-warnings')&&!main.querySelector('#prompt-accept-interpretation').checked);
check('guided review never sends start automatically',!calls.includes('start'));
flow.destroy();flow=null;
const manualSignal=signal(),manualCalls=[];
const manualBridge={stateChanged:manualSignal,allowSearch:true,prepare:v=>manualCalls.push(['prepare',v]),submit:v=>manualCalls.push(['submit',v]),refresh(){}};
const config={status:'ready',deviceStatus:'ready',value:{requested:{revision:'r'},device:{query:{usable:true}}}};
const snapshot={connected:true,task:null,searchGeneration:1};
let manual;
const manualRedraw=()=>{if(manual)main.innerHTML=manual.panel()};
manual=EfantasSearchRestart.create(manualBridge,()=>config,()=>snapshot,manualRedraw,{origin:'fixture',preferences,domains:{choice:()=>({ready:true,params:{domain:'street',domain_version:'1'}}),picker:()=>''}});
manualRedraw();
for(const [id,value] of [['new-search-request',''' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + '''],['new-search-source','front=0']]){const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('input',{bubbles:true}));}
main.querySelector('[data-action=new-search-review]').click();
const manualReview={token:'review-id',device:''' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ',command:{body:{request:' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",source:'front=0',domain:'street',domain_version:'1'},baseline:{revision:'r'}},preview:{executable:true,blockers:[],questions:[],interpretation:{summary:" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ',coverage_warnings:[{keyword:' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ''',group:'taxi'}]}}};
manualSignal.emit({action:'start_search',outcome:'review',review:manualReview});
let dialog=document.getElementById('new-search-dialog');
check('manual warning visible before consent',dialog.open&&!!dialog.querySelector('.query-coverage-warnings')&&!!(dialog.querySelector('.query-coverage-warnings').compareDocumentPosition(dialog.querySelector('#new-search-accept'))&Node.DOCUMENT_POSITION_FOLLOWING));
check('manual review never starts automatically',manualCalls.length===1&&dialog.querySelector('#new-search-confirm').disabled);
dialog.querySelector('#new-search-accept').click();check('manual soft warning permits explicit acceptance',!dialog.querySelector('#new-search-confirm').disabled);
manualSignal.emit({action:'start_search',outcome:'review'});
check('manual poll cannot erase reviewed warnings',!!dialog.querySelector('.query-coverage-warnings')&&dialog.querySelector('#new-search-accept').checked);
for(const patch of [{executable:false,blockers:[{why:''' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + '}],questions:[{ask:' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + '''}]},{executable:null,blockers:[],questions:[]}]){
  manual.hide();main.querySelector('[data-action=new-search-review]').click();
  manualSignal.emit({action:'start_search',outcome:'review',review:{...manualReview,preview:{...manualReview.preview,...patch}}});
  dialog.querySelector('#new-search-accept').click();
  check('unsupported or unknown readiness cannot confirm',dialog.querySelector('#new-search-confirm').disabled&&!!dialog.querySelector('.query-preview-requirements'));
  if(patch.questions.length)check('blocker and question displayed',dialog.textContent.includes(''' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')&&dialog.textContent.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + '''));
}
check('manual checks never send search execution',manualCalls.every(c=>c[0]==='prepare'));
return checks;
''')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-request-warnings-ui-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);view=QWebEngineView();view.resize(1080,850)
    scripts=''.join('<script>'+ (STATIC/name).read_text()+'</script>' for name in ('search-insights.js','workflow-guide.js','prompt-flow.js','search-restart.js'))
    css=(STATIC/'desktop.css').read_text()+(STATIC/'prompt-flow.css').read_text()
    loaded=[];view.loadFinished.connect(loaded.append)
    view.setHtml('<!doctype html><meta charset="utf-8"><style>'+css+'</style><main id="main"></main>'+scripts)
    view.show()
    deadline=time.monotonic()+20
    while not loaded and time.monotonic()<deadline:QTest.qWait(30)
    assert loaded and loaded[-1]
    result=[]
    view.page().runJavaScript('JSON.stringify((()=>{try{const checks=(()=>{'+SCRIPT+'})();return {passed:checks.every(c=>c.ok),checks};}catch(e){return {passed:false,error:e.message,stack:e.stack}}})())',result.append)
    while not result and time.monotonic()<deadline:QTest.qWait(30)
    report=json.loads(result[0]) if result else {'passed':False,'error':'timeout'}
    QTest.qWait(100);view.grab().save(str(out/'warning-review.png'))
    (out/'request-warnings-ui.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False));view.close();app.processEvents()
    return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
