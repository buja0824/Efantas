"""Restart UI against the actual search handler, with synthetic execution boundaries."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'search_restart_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import platform
import sys
import tempfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT
from restart_fixture import seed_restart
from configuration_fixture import set_case

spec=importlib.util.spec_from_file_location('preview',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);parser.add_argument('--backend-root',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-search-restart-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1])
    # Python 3.12 resolves this lazily via uname. Read the host metadata before
    # the synthetic server fences all subprocesses; never relax that fence.
    platform.processor()
    fixture=SampleServer(out/'server-data',backend_root=args.backend_root)
    seed_restart(fixture);fixture.ops.STATE['search']=None
    # The generic fixture is leaf-only. Manual search now checks the actual
    # preview capability, so give this test an explicit synthetic person model.
    # Keep capability reads in the same temporary registry as configuration.
    fixture.ops.capability_check.REG=fixture.ops.R.REG_DIR
    manifest=copy.deepcopy(fixture.config_manifest)
    manifest['layers']['leaf_detector'].update(classes=['person'],targets={'person':['person']},target_types=['person'])
    fixture.config_manifest=manifest
    set_case(fixture,'old_start')
    fixture.ops.MON['device']['runner']=False
    fixture.preview_enabled=True
    previews=[];accepted_previews=[]
    preview_put=fixture.ops._preview_put
    search_accept=fixture.ops._search_accept
    def remember_preview(spec):
        token=preview_put(spec)
        previews.append({'token':token,'query_id':spec['query_id']})
        return token
    def remember_accept(body):
        accepted_previews.append({'preview':copy.deepcopy(previews[-1]),'body':copy.deepcopy(body),
                                  'preview_count':len(previews)})
        return search_accept(body)
    fixture.ops._preview_put=remember_preview
    fixture.ops._search_accept=remember_accept
    fixture.start()
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_search=True,allow_restart=True,allow_configuration=True,allow_model_deploy=True)
    window.chain_client.capability_guard=lambda action: ''  # Synthetic device only.
    results,steps=[],[];finished=started=False
    def step(name,js,delay=850,before=None,screenshot=None):steps.append((name,js,delay,before,screenshot))

    step('native search and restart capabilities are separate from sample controls',"check(EfantasDesktop.provider.snapshot().connected,'connected');check(EfantasDesktop.controls===null,'no sample control');location.hash='search';")
    step('first search has no prior request and needs input',("check(EfantasDesktop.provider.snapshot().task===null,'first search');check(document.querySelector('[data-action=new-search-review]').disabled,'empty disabled');set('new-search-request'," + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ");set('new-search-source','front=0');set('domain-choice','warehouse_demo');"))
    step('draft domain is not an active server search',"check(EfantasDesktop.provider.snapshot().task===null,'draft only');document.querySelector('[data-action=new-search-review]').click();")
    step('review displays domain source options and requires consent',("const d=document.querySelector('#new-search-dialog');check(d.open,'dialog');for(const word of ['warehouse_demo','front=0','0.65','95','5.5'," + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '])check(d.textContent.includes(word),word);check(d.textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'compiled preview shown');check(control().review.preview.executable===true,'synthetic person supported');check(control().review.command.body.preview_token===control().review.preview.preview_token,'preview pinned');check(control().review.command.body.expected_llm_revision===control().review.preview.llm_revision,'LLM revision pinned');check(document.querySelector('#new-search-confirm').disabled,'consent');"),screenshot='new-search-confirm.png')
    step('cancel has no search write',"document.querySelector('[data-action=new-search-cancel]').click();",before=lambda:results.append({'name':'no writes before consent','ok':not fixture.restart_posts}))
    step('prepare first search again',"document.querySelector('[data-action=new-search-review]').click();",before=lambda:setattr(fixture,'restart_hold',True))
    step('submit first search once',"document.querySelector('#new-search-accept').click();document.querySelector('#new-search-confirm').click();document.querySelector('#new-search-confirm').click();")
    step('accepted is pending and locks repeated search',"check(control().outcome==='accepted'&&control().unresolved,'pending');check(document.querySelector('[data-action=new-search-review]').disabled,'locked');location.hash='chain';",delay=1200)
    step('shared configuration mutation waits for search result',"check(document.querySelector('[data-action=chain-review]').disabled,'chain locked');location.hash='home';")
    # Since the 10-10 workbench redesign the home is about common analysis: a search being
    # prepared shows there as an ongoing task, and the device workflow trail (results is on
    # the general role's path) carries the pending request's link to the search page.
    step('home shows the pending search as an ongoing task',"check(EfantasDesktop.provider.snapshot().task?.status==='deploying','search being prepared');check(document.querySelector('[data-key=workbench-resume] a')?.getAttribute('href')==='#activity','ongoing task');location.hash='results';",before=lambda:results.append({'name':'workspace switch blocked during pending search','ok':bool(window.connection_blocker())}))
    step('pending search request routes to search',"check(document.querySelector('.workflow-pending a')?.getAttribute('href')==='#search','route');location.hash='search';")
    step('command completion does not claim device liveness',("check(control().outcome==='started'&&!control().unresolved,'receipt done');check(document.querySelector('.new-search').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'device separate');"),delay=2600,before=lambda:setattr(fixture,'restart_hold',False),screenshot='search-started.png')
    step('switch domain by explicit next request',("set('domain-choice','urban_street');set('new-search-request'," + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ");set('new-search-source','side=0');document.querySelector('[data-action=new-search-review]').click();"),before=lambda:(setattr(fixture,'restart_drop',True),setattr(fixture,'restart_lookup_missing',True)))
    step('narrow confirmation fits before replacing active search',"const d=document.querySelector('#new-search-dialog');check(d.open,'review');check(d.scrollWidth<=d.clientWidth+1&&d.getBoundingClientRect().height<=innerHeight,'fits');document.querySelector('#new-search-accept').click();document.querySelector('#new-search-confirm').click();",before=lambda:window.resize(760,720),screenshot='search-narrow.png')
    step('lost POST and missing receipt remain unknown despite running state',"check(control().outcome==='unknown'&&control().unresolved,'unknown');check(EfantasDesktop.provider.snapshot().task.status==='running','running is not receipt');location.reload();",delay=2800)
    step('renderer reload retains pending request and draft',"check(control().unresolved,'retained');location.hash='search';",delay=1100)
    step('saved draft restored without submitting',("check(document.querySelector('#new-search-request').value===" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ",'draft');check(document.querySelector('[data-action=new-search-review]').disabled,'no retry');"))
    def reopen_search(enabled):
        nonlocal window
        window.close()
        window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_search=enabled,allow_restart=enabled,allow_model_deploy=True)
        window.show()
    step('native reopen recovers pending search with only deployment capability',"check(control().unresolved,'journal retained');check(!EfantasPlatform.searchControl,'search not enabled');location.hash='search';",before=lambda:reopen_search(False),delay=2200)
    step('tracking remains visible without permission to start again',"check(document.querySelector('.new-search'),'receipt visible');check(document.querySelector('[data-action=new-search-review]').disabled,'write disabled');")
    step('GET receipt recovers lost reply without another POST',"check(control().outcome==='started'&&!control().unresolved,'recovered');",delay=2700,before=lambda:setattr(fixture,'restart_lookup_missing',False))
    step('reopen with restart capability after result resolved',"location.hash='search';",before=lambda:reopen_search(True),delay=2000)
    step('prepare restart from original accepted context',"document.querySelector('[data-action=restart-review]').click();")
    step('restart reuses accepted context instead of draft source',"const d=document.querySelector('#search-restart-dialog');check(d.open,'restart review');check(d.textContent.includes('side=0')&&d.textContent.includes('urban_street'),'captured context');document.querySelector('#restart-accept').click();document.querySelector('#restart-confirm').click();",before=lambda:(setattr(fixture,'restart_drop',False),setattr(fixture,'restart_fail',True)))
    step('failed preparation is a terminal command result',"check(control().outcome==='execution_error'&&!control().unresolved,'failed');check(document.querySelector('.search-restart').textContent.includes('synthetic query preparation failure'),'error');",delay=2700,screenshot='search-error.png')
    step('prepare a new attempt only after explicit review',"document.querySelector('[data-action=new-search-review]').click();",before=lambda:(setattr(fixture,'restart_fail',False),setattr(fixture,'restart_hold',True)))
    step('submit request for cancellation case',"document.querySelector('#new-search-accept').click();document.querySelector('#new-search-confirm').click();")
    step('awaiting current command before external cancellation',"check(control().unresolved,'in progress');")
    def cancel_search():
        ops=fixture.ops
        with ops._lock:
            gen=ops._bump_generation('stop')
            ops.STATE['search'].update(status='stopped',generation=gen)
        ops._cmd_finish_if_open(ops.STATE['search']['command_id'],'rejected',False,error=_KO['text_006'],retryable=False,code=409)
        fixture.restart_hold=False
        fixture.changed('device')
    step('server cancellation closes matching receipt',"check(control().outcome==='rejected'&&!control().unresolved,'cancelled');document.querySelector('[data-action=new-search-review]').click();",delay=2700,before=cancel_search)
    step('new confirmation uses generation after stop',"check(document.querySelector('#new-search-dialog').open,'new review');check(control().review.command.expected_generation===EfantasDesktop.provider.snapshot().searchGeneration,'latest generation');document.querySelector('[data-action=new-search-cancel]').click();")

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:results.append({'name':'harness','ok':False,'error':str(error)})
        fixture.restart_hold=False
        results.append({'name':'four explicit posts with distinct commands and generation guard','ok':len(fixture.restart_posts)==4 and len({b['command_id'] for b in fixture.restart_posts})==4 and all(type(b.get('expected_generation')) is int for b in fixture.restart_posts)})
        results.append({'name':'domain switch and original restart context preserved','ok':[b['domain'] for b in fixture.restart_posts]==['warehouse_demo','urban_street','urban_street','urban_street'] and [b['source'] for b in fixture.restart_posts]==['front=0','side=0','side=0','side=0']})
        results.append({'name':'each explicit approval starts its pinned preview without compiling again',
                        'ok':len(previews)==6 and len(accepted_previews)==4
                             and [r['preview_count'] for r in accepted_previews]==[2,3,4,5]
                             and all(r['body'].get('preview_token')==r['preview']['token']
                                     and r['body'].get('expected_revision')
                                     and r['body'].get('expected_llm_revision') for r in accepted_previews)})
        results.append({'name':'no renderer console errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        results.append({'name':'only explicit search writes and real receipt GETs','ok':all(m=='GET' or (m=='POST' and p in ('/api/search','/api/search/preview')) for m,p in fixture.requests) and any('/command/' in p for m,p in fixture.requests)})
        requests=list(window.chain_client.requests);posts=len(fixture.restart_posts);window.close();fixture.stop()
        results.append({'name':'no external socket process or model calls','ok':not fixture.blocked,'blocked':fixture.blocked})
        report={'passed':all(r['ok'] for r in results),'checks':results,'requests':requests,'post_count':posts,
                'native_state':window.chain_client.state,'server_search':fixture.ops.STATE['search'],
                'search_posts':fixture.restart_posts,'previews':previews,'accepted_previews':accepted_previews}
        (out/'search-restart-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const control=()=>EfantasDesktop.newSearch.snapshot();const config=()=>EfantasDesktop.configuration.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event(id==='domain-choice'?'change':'input',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
