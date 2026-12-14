"""Real Qt graph + actual GET handlers with disposable model/run records; no inference."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'layer_graph_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from sample_server import ROOT, SampleServer

spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-layer-graph-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);fixture=SampleServer(out/'server');fixture.seed_configuration();ops=fixture.ops
    ops.RUNS_DIR=out/'server/runs'
    man=ops.R.load_manifest(ops.fd.DEVICE)
    man['layers']['leaf_detector'].update({'input_hw':[640,640],'conf_thresh':0,'normalize':False,'preprocess':'rtdetr_hf_u8'})
    ops.R.save_manifest(man);fixture.config_remote['manifest']=copy.deepcopy(man);ops.DEV['remote']=copy.deepcopy(fixture.config_remote)
    card=ops.R.load('hf:sample/leaf-detector');card['io_contract']={'input':{'shape':[1,640,640,3],'dtype':'uint8'},'output':'boxes','preprocess':'rtdetr_hf_u8'};ops.R.save(card)
    run={'run_id':'run-graph-1','status':'running','query_id':'fixture-search','config_rev':ops._config_rev(man),'generation':1,
         'started_at':'2026-09-22 10:00:00','domain':'leaf','domain_version':'1','options':{'max_fps':2,'idle_fps':0,'conf_a':0},
         'unknown':['input_version'],'llm':{'query_compile':'local','report':'local'},
         'chain':[{'name':n,'card_id':l.get('card_id'),'hf_id':l.get('hf_id'),'engine':l.get('engine'),'type':l['type'],'enabled':l.get('enabled',True)} for n,l in man['layers'].items()]}
    ops._run_write(run);ops.RUNNER.update({'run_id':run['run_id'],'config_rev':run['config_rev']});ops.STATE['search']['run_id']=run['run_id']
    # The server times a device report by its monotonic stamp (received_at is only shown): a fresh report writes both.
    def fresh():ops.MON['device'].update({'runner':'search_inference.py','sllm':True,'received_at':time.time()});ops.MON['device_mono']=time.monotonic()
    fresh();fixture.start()
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}')
    window.resize(1500,1040)
    steps=[];checks=[];started=finished=False
    def step(name,source,delay=450,before=None,screenshot=None):steps.append((name,source,delay,before,screenshot))
    step('connect and enter developer graph',"check(EfantasDesktop.provider.snapshot().connected,'connected');EfantasDesktop.workspace.select('developer');location.hash='chain';",1800)
    step('auto selects actual run and keeps loading unconfirmed',("check(s().graph.source==='run','run source');check(s().graph.runActive,'matching active runner');check(s().graph.layers.length===2,'two layers');check(document.querySelectorAll('[data-layer-node]').length===6,'CV + three LLM + event');check(document.querySelector('.layer-graph').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'load unknown');check(!EfantasPlatform.chainControl,'read only');"),1600)
    step('stored model parameters show zero and false',('document.querySelector(\'[data-layer-source=stored]\').click();document.querySelector(\'[data-layer-node="layer:leaf_detector"]\').click();check(s().graph.layers[0].params.conf_thresh===0,\'zero retained\');check(s().graph.layers[0].params.normalize===false,\'false retained\');check(document.querySelector(\'.lg-inspector\').textContent.includes(' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'developer');"),400)
    step('selected card IO fetched and annotated with help',("check(s().evidence.io.status==='ready','IO ready');check(document.querySelector('.lg-inspector').textContent.includes('640'),'shape');check(document.querySelector(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'IO help');check(document.querySelector(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'parameter help');"),900,screenshot='blocks-developer.png')
    step('scroll parameter into view',('document.querySelector(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ").scrollIntoView({block:'center'});"),250)
    step('actual pointer starts parameter help',("check(document.body.dataset.termHelp==='on','help enabled');check(document.querySelector(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ").matches(':hover'),'native hover');"),500)
    step('three-second helper describes parameter',("check(!document.querySelector('#term-help-tooltip').hidden,'help visible');check(document.querySelector('#term-help-tooltip').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'meaning');document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));"),3250)
    step('research role uses same graph and additional comparison guidance',("EfantasDesktop.workspace.select('researcher');check(document.querySelector('.lg-inspector').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'research');check(document.querySelector('#navigation [data-role-step=parameters]'),'sidebar substep');check(document.querySelector('#main .role-substeps [data-role-step=parameters]'),'in-page substep');check(!document.querySelector('#workflow-progress [data-role-step]'),'bottom pane avoids duplicate navigation');"),400,screenshot='blocks-researcher.png')
    step('run parameters do not inherit stored model settings',"document.querySelector('[data-layer-source=run]').click();check(Object.keys(s().graph.layers[0].params).length===0,'no inherited model settings');check(s().graph.run.options.max_fps===2,'run option');check(document.querySelector('.lg-inspector').textContent.includes('run-graph-1'),'run id');",300)
    step('LLM branch explains independent reporting',("document.querySelector('[data-layer-node=report]').click();check(document.querySelector('.lg-inspector').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'not serial sLLM');check(document.querySelector(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'LLM help');"),400)
    step('stored and running mismatch never falsely reuses model settings',"document.querySelector('[data-layer-source=stored]').click();document.querySelector('[data-layer-node=\"layer:leaf_matcher\"]').click();check(s().graph.layers[1].status==='disabled','disabled visible');",300)
    step('fast selection keeps IO identity in sync',"for(let i=0;i<4;i++){document.querySelector('[data-layer-node=\"layer:leaf_detector\"]').click();document.querySelector('[data-layer-node=\"layer:leaf_matcher\"]').click();}",150)
    step('latest card owns inspector',"check(s().evidence.io.cardId==='hf:sample/leaf-attributes','selected identity');check(!document.querySelector('.lg-inspector').textContent.includes('640'),'no prior card input');",1000)
    step('list view remains available',"document.querySelector('[data-layer-view=list]').click();check(document.querySelector('.model-chain'),'legacy list');check(!document.querySelector('.lg-canvas'),'one view');document.querySelector('[data-layer-view=blocks]').click();",250)
    # The docked workbench leaves the main pane most of the window, so only the
    # minimum window width (760) brings the graph below its 740px stacking query.
    step('narrow layout does not overflow main or inspector',"check(document.querySelector('.layer-graph').clientWidth<=740,'graph container narrow');check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'main width');check(document.querySelector('.lg-inspector').scrollWidth<=document.querySelector('.lg-inspector').clientWidth+1,'inspector width');check(getComputedStyle(document.querySelector('.lg-layout')).gridTemplateColumns.split(' ').length===1,'stacked');",500,before=lambda:window.resize(760,760),screenshot='blocks-narrow.png')
    step('reload retains source selection and role',"location.hash='chain';",1400,before=lambda:window.view.reload())
    step('reloaded preferences and fresh IO',"check(s().source==='stored','source');check(s().selected==='layer:leaf_matcher','selection');check(EfantasDesktop.workspace.snapshot().mode==='researcher','role');check(s().evidence.io.cardId==='hf:sample/leaf-attributes','IO card');",1500)
    def stop_run():
        ops.MON['device'].update({'runner':None,'sllm':False,'received_at':time.time()});ops.MON['device_mono']=time.monotonic();ops.STATE['search']['status']='stopped';ops._run_end(run['run_id'],'test stopped')
    step('stop observations refresh',"document.querySelector('[data-layer-source=run]').click();EfantasDesktop.provider.refresh();",100,before=stop_run)
    step('stopped run and service cannot stay green',"check(!s().graph.runActive,'not active');check(s().graph.run.status==='ended','ended');check(s().graph.sllm===false,'service false');",1000)
    def lose_optional():fixture.layer_responses.update({'/api/runs':(404,{},0),'/api/models/io':(404,{},0),'/api/llm/capabilities':(404,{},0)})
    step('old server optional APIs',"EfantasDesktop.provider.refresh();",100,before=lose_optional)
    step('missing optional APIs retain core model browsing',"check(EfantasDesktop.models.snapshot().status==='ready','models ready');check(s().evidence.run.status==='unsupported','unsupported run');check(!s().graph.runActive,'no stale running');document.querySelector('[data-layer-source=stored]').click();check(s().graph.layers.length===2,'stored fallback selectable');",1000)
    step('leave graph stops optional subscriptions',"location.hash='results';",200)
    step('subscriptions stopped',"check(location.hash==='#results','results');",400)

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:checks.append({'name':'harness','ok':False,'error':str(error)})
        checks.extend([{'name':'renderer has no errors','ok':not window.page.console_errors,'errors':window.page.console_errors},
                       {'name':'GET only and no model/device calls','ok':all(m=='GET' for m,p in fixture.requests) and not fixture.blocked},
                       {'name':'hidden graph cancels native reads','ok':not window.api_client.layers_watched and not window.api_client.layer_replies}])
        if not all(x['ok'] for x in checks):window.view.grab().save(str(out/'failure.png'))
        window.close();fixture.stop()
        result={'passed':all(x['ok'] for x in checks),'checks':checks,'output':str(out)}
        (out/'layer-graph-ui-smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        print(json.dumps({'passed':result['passed'],'checks':len(checks),'failures':[x for x in checks if not x['ok']],'output':str(out)},ensure_ascii=False),flush=True)
        app.exit(0 if result['passed'] else 1)
    def next_step():
        if not steps:finish();return
        name,source,delay,before,screenshot=steps.pop(0)
        if before:before()
        def run_step():
            script="JSON.stringify((()=>{const check=(v,m)=>{if(!v)throw Error(m)},s=()=>EfantasDesktop.layerGraph.snapshot();try{"+source+";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(raw):
                value=json.loads(raw) if raw else {'ok':False,'error':'no result'};checks.append({'name':name,**value})
                if not value['ok']:finish();return
                if screenshot:QTimer.singleShot(200,lambda:(window.view.grab().save(str(out/screenshot)),next_step()))
                else:next_step()
            window.page.runJavaScript(script,done)
        if name=='actual pointer starts parameter help':
            def move(raw):
                x,y=json.loads(raw);QTest.mouseMove(window.view.focusProxy() or window.view,QPoint(int(x),int(y)))
                QTimer.singleShot(delay,run_step)
            window.page.runJavaScript(('JSON.stringify((()=>{const r=document.querySelector(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})())'),move)
        else:QTimer.singleShot(delay,run_step)
    def loaded(ok):
        nonlocal started
        if started:return
        started=True
        if ok:next_step()
        else:finish('load failed')
    window.view.loadFinished.connect(loaded);window.show();QTimer.singleShot(75000,lambda:finish('timeout'));return app.exec()

if __name__=='__main__':raise SystemExit(main())
