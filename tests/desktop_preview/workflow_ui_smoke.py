"""Purpose and next-action navigation with real GETs; no execution is submitted."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'workflow_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import platform
platform.processor()  # Resolve host metadata before the fixture blocks subprocesses.
from sample_server import SampleServer, ROOT
from configuration_fixture import set_case

spec=importlib.util.spec_from_file_location('preview',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-workflow-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);fixture=SampleServer(out/'server-data');fixture.seed_configuration();fixture.start()
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_restart=True,allow_configuration=True,allow_model_deploy=True)
    results,steps=[],[];finished=started=False
    def step(name,js,delay=850,before=None,screenshot=None):steps.append((name,js,delay,before,screenshot))
    def change(case):set_case(fixture,case);fixture.changed('device')
    def emit_command(pending):
        # Presentation fixture: exercise the native signal without issuing a command.
        window.chain_client.stateChanged.emit(json.dumps({'action':'deploy','outcome':'unknown' if pending else 'idle',
            'busy':False,'unresolved':pending,'message':'synthetic pending deployment' if pending else ''}))
    step('home opens common analysis while legacy advice derives from actual configuration',"check(state().connected,'connected');check(next()==='restart','legacy restart advice');check(EfantasWorkflow.next(EfantasDesktop.workflow()).route==='search','legacy review path');check(document.querySelectorAll('.wb-input-card[href=\"#photo-tasks\"]').length===4,'four common inputs');check(!document.querySelector('#flow-request'),'legacy composer is not on home');",delay=1500,screenshot='workflow-home.png')
    step('selected native capabilities remain independent of layout',"const flags=EfantasDesktop.workflow().flags;check(Object.keys(flags).length===9,'nine declared features');check(Object.values(flags).filter(Boolean).length===3,'three enabled');EfantasDesktop.provider.refresh();")
    step('role changes preserve selected permissions',"mode('developer');check(Object.values(EfantasDesktop.workflow().flags).filter(Boolean).length===3,'permissions not widened by role');check(!EfantasPlatform.configRestore&&!EfantasPlatform.feedbackApi,'no extra mutation bridge');location.hash='models';")
    step('developer flow connects all seven screens without declaring completion',("check(document.querySelectorAll('#workflow-progress a').length===0,'no duplicate navigation');check(!!document.querySelector('#workflow-progress .execution-summary'),'current location');check(!document.querySelector('.workflow-trail').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'not progress');document.querySelector('.workflow-neighbors a:last-child').click();"),delay=1200,screenshot='workflow-developer.png')
    step('next link reaches chain while retaining role',"check(location.hash==='#chain','chain');check(EfantasDesktop.workspace.snapshot().mode==='developer','role');document.querySelector('.workflow-neighbors a:last-child').click();")
    step('chain leads to configuration comparison',"check(location.hash==='#configuration','configuration');check(document.querySelectorAll('.config-stages>section').length===3,'comparison');document.querySelector('.workflow-neighbors a:last-child').click();")
    step('configuration leads to existing search and restart review',"check(location.hash==='#search','search');check(document.querySelector('.search-restart'),'restart remains separate');document.querySelector('.workflow-neighbors a:last-child').click();")
    step('monitor sits between search and results',"check(location.hash==='#monitor','monitor');check(document.querySelector('#monitor-camera'),'camera picker');document.querySelector('.workflow-neighbors a:last-child').click();")
    step('result flow preserves selected report while switching to researcher',"check(location.hash==='#results','results');window.resultId=document.querySelector('.result-row[aria-pressed=true]').dataset.id;mode('researcher');check(document.querySelector('.result-row[aria-pressed=true]').dataset.id===window.resultId,'same result');check(document.querySelector('.workspace-evidence'),'source details');check(document.querySelectorAll('#workflow-progress a').length===0,'execution summary');check(document.querySelector('.workflow-neighbors a:last-child').hash==='#home','home next');",screenshot='workflow-researcher.png')
    step('beginner retains current route and the execution summary',"mode('beginner');check(document.querySelectorAll('#workflow-progress a').length===0,'execution summary');check(!document.querySelector('.workspace-evidence'),'detail folded');location.hash='home';")
    step('storage mismatch precedes restart suggestion',"check(next()==='storage','storage first');check('#'+EfantasWorkflow.next(EfantasDesktop.workflow()).route==='#configuration','compare');",delay=1300,before=lambda:change('not_sent'))
    step('unknown device observation is never a completed application',"check(next()==='observation','unknown');",delay=1300,before=lambda:change('unknown'))
    step('matching current configuration leads to unreviewed results',"check(next()==='results','results next');location.hash=EfantasWorkflow.next(EfantasDesktop.workflow()).route;",delay=1300,before=lambda:change('same'))
    step('mark reports reviewed locally and return home',"for(const event of state().events)if(!event.reviewed)EfantasDesktop.provider.markReviewed(event.id);location.hash='home';")
    step('zero remaining review count points to search observation',"check(next()==='watch','no invented outstanding work');")
    step('pending native command replaces normal guidance',"check(next()==='pending','pending first');check('#'+EfantasWorkflow.next(EfantasDesktop.workflow()).route==='#models','command destination');mode('researcher');check(next()==='pending','role cannot clear request');location.hash=EfantasWorkflow.next(EfantasDesktop.workflow()).route;",before=lambda:emit_command(True))
    step('secondary screen retains pending command reminder',"check(document.querySelector('.workflow-pending'),'pending reminder');check(document.querySelector('.workflow-pending a').hash==='#models','matching destination');location.hash='home';")
    step('disconnect retains unresolved request instead of suggesting retransmission',("check(!state().connected,'offline');check(next()==='pending','still pending');check(EfantasWorkflow.next(EfantasDesktop.workflow()).detail.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'offline context');"),delay=1300,before=lambda:(setattr(fixture,'bad_response',True),fixture.changed('state')))
    step('cleared request with disconnected server exposes only refresh navigation',"check(next()==='connection','connection first');check(EfantasWorkflow.next(EfantasDesktop.workflow()).route===null,'no automatic reconnect or replay');",before=lambda:emit_command(False))
    step('reconnect restores researcher advice using new observations',"check(state().connected,'connected');check(next()==='evidence','research advice');",delay=1400,before=lambda:(setattr(fixture,'bad_response',False),fixture.changed('state')))
    step('small desktop keeps action and feature controls reachable',"check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'fits');check(document.querySelector('.wb-next a').getBoundingClientRect().width>0,'common action');document.querySelector('.wb-next').scrollIntoView({block:'start'});",before=lambda:window.resize(760,680),screenshot='workflow-small.png')

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:results.append({'name':'harness','ok':False,'error':str(error)})
        results.append({'name':'no renderer console errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        results.append({'name':'all navigation and role changes issue only GETs','ok':all(m=='GET' for m,p in fixture.requests)})
        window.close();fixture.stop()
        results.append({'name':'no external process socket or model calls','ok':not fixture.blocked,'blocked':fixture.blocked})
        report={'passed':all(r['ok'] for r in results),'checks':results,'requests':fixture.requests,'output':str(out)}
        (out/'workflow-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'passed':report['passed'],'checks':len(results),'failures':[r for r in results if not r['ok']],'output':str(out)},ensure_ascii=False),flush=True)
        app.exit(0 if report['passed'] else 1)

    def next_step():
        if not steps:
            finish()
            return
        name, js, delay, before, screenshot = steps.pop(0)
        if before:
            try:
                before()
            except Exception as error:
                finish(error)
                return
        def execute():
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const next=()=>EfantasWorkflow.next(EfantasDesktop.workflow()).id;const mode=id=>{EfantasDesktop.workspace.select(id);};const config=()=>EfantasDesktop.configuration.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(value):
                result = json.loads(value) if value else {'ok': False, 'error': 'no renderer result'}
                results.append({'name': name, **result})
                if not result['ok']:
                    window.view.grab().save(str(out / 'failure.png'))
                    finish()
                elif screenshot:
                    def capture():
                        window.view.grab().save(str(out / screenshot))
                        next_step()
                    QTimer.singleShot(100, capture)
                else:
                    next_step()
            window.page.runJavaScript(source, done)
        QTimer.singleShot(delay, execute)

    def loaded(ok):
        nonlocal started
        if started:
            return
        started = True
        next_step() if ok else finish('page load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(100000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
