"""Real isolated APIs for stop, detector2 deployment and domain result semantics."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'desktop_controls_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT
from deploy_fixture import seed_deploy
from stop_fixture import seed_stop

spec=importlib.util.spec_from_file_location('preview',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);parser.add_argument('--backend-root',type=Path,required=True);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-desktop-controls-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);fixture=SampleServer(out/'server-data',backend_root=args.backend_root)
    locks=out/'locks';locks.mkdir();fixture.ops.R.tempfile=types.SimpleNamespace(gettempdir=lambda:str(locks))
    seed_deploy(fixture);fixture.seed_domains();seed_stop(fixture);ops=fixture.ops
    files=[Path(m.__file__) for m in (ops,ops.fd,ops.model_adapters)]
    hashes={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    card=ops.R.new_card(source='hf',name='sample/extra-plates',license='mit',family='rtdetr',task='object-detection',classes=['license_plate'])
    card['targets']={'plate':['license_plate']};ops.R.save(card)
    primary=copy.deepcopy(ops.R.load_manifest(ops.fd.DEVICE)['layers']['detector'])
    ops.STATE['search'].update(query_id='desktop-multi',request=_KO['text_001'],status='running',capability={'query_id':'desktop-multi','verdict':'ok','tags':[],
      'chain':{'detector':'sample/coco','detectors':['sample/coco','sample/plates']}})
    event=copy.deepcopy(ops.STATE['events'][0]);event.update(id=9301,query_id='desktop-multi',target_type='compound',score=.75,score_kind='attribute',description=_KO['text_001'],
      report_status='done',relation={'type':'inside','subject':'plate','object':'vehicle','description':_KO['text_002']},attributes={'vehicle.type':{'label':_KO['text_003']},'plate.<custom>':{'label':_KO['text_004']}})
    other={**event,'id':9302,'target_type':'<custom-target>','relation':{'type':'near','subject':'<subject>','object':None},'description':_KO['text_005']}
    ops.STATE['events']=[event,other];fixture.start()
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_model_deploy=True,save_picker=lambda _:str(out/'saved-result.json'))
    results,steps=[],[];finished=started=False
    def step(name,js,delay=850,before=None,screenshot=None):steps.append((name,js,delay,before,screenshot))
    def reopen(stop=True):
        nonlocal window
        window.close();window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_model_deploy=True,allow_stop=stop,save_picker=lambda _:str(out/'saved-result.json'));window.show()
    step('connected with two recorded detectors',"check(EfantasDesktop.provider.snapshot().connected,'connected');location.hash='search';")
    step('stop is independent opt in; capability names both models',"check(document.querySelector('[data-action=stop-review]').disabled,'read only');check(document.querySelector('.capability-detectors').textContent.includes('sample/plates'),'two detectors');")
    step('enable stop independently',"location.hash='search';check(!EfantasPlatform.searchControl&&!EfantasPlatform.restartControl,'independent');",before=lambda:reopen(),delay=1700)
    step('review current search',"document.querySelector('[data-action=stop-review]').click();")
    step('stop confirmation names target and requires consent',("const d=document.querySelector('#search-stop-dialog');check(d.open&&d.textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'target');check(document.querySelector('#stop-confirm').disabled,'consent');"),screenshot='stop-confirm.png')
    step('cancel sends no stop',"document.querySelector('[data-action=stop-cancel]').click();check(!document.querySelector('#search-stop-dialog').open,'closed');document.querySelector('[data-action=stop-review]').click();",before=lambda:results.append({'name':'cancel has zero POSTs','ok':not fixture.stop_posts}))
    def bump():
        with ops._lock:ops._bump_generation('fixture race')
    step('native preflight rejects changed generation',"document.querySelector('#stop-accept').click();document.querySelector('#stop-confirm').click();",before=bump)
    step('stale confirmation does not send',"check(control().outcome==='rejected','rejected');document.querySelector('[data-action=stop-refresh]').click();",before=lambda:results.append({'name':'stale generation has zero POSTs','ok':not fixture.stop_posts}))
    step('review refreshed generation',"document.querySelector('[data-action=stop-review]').click();")
    step('submit a stop with remaining runner',"document.querySelector('#stop-accept').click();document.querySelector('#stop-confirm').click();document.querySelector('#stop-confirm').click();",before=lambda:setattr(fixture,'stop_left',['123']))
    step('remaining runner is failed rather than stopped',"check(control().outcome==='stop_failed'&&!control().unresolved,'failure');check(document.querySelector('.search-stop').textContent.includes('123'),'runner detail');document.querySelector('[data-action=stop-review]').click();",screenshot='stop-failed.png')
    step('request again only after a new confirmation',"document.querySelector('#stop-accept').click();document.querySelector('#stop-confirm').click();",before=lambda:(setattr(fixture,'stop_left',[]),setattr(fixture,'stop_drop',True),setattr(fixture,'stop_lookup_missing',True)))
    step('lost acknowledgement stays unknown even if current search stopped',"check(control().unresolved&&control().outcome==='unknown','unknown');check(EfantasDesktop.provider.snapshot().task.status==='stopped','state alone insufficient');check(document.querySelector('[data-action=stop-review]').disabled,'no retry');",delay=2400)
    step('pending stop blocks workspace change',"check(control().unresolved,'pending');",before=lambda:results.append({'name':'pending stop protects workspace','ok':bool(window.connection_blocker())}))
    step('reopen without stop permission retains receipt',"location.hash='search';check(!EfantasPlatform.stopControl,'stop permission absent');check(control().unresolved,'journal');",before=lambda:reopen(False),delay=1700)
    step('GET recovers stop with no duplicate POST',("check(control().outcome==='stopped'&&!control().unresolved,'recovered');check(document.querySelector('.search-stop').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'completion scope');location.hash='models';"),delay=2800,before=lambda:setattr(fixture,'stop_lookup_missing',False))
    step('choose extra detector explicitly',"EfantasDesktop.models.select('hf:sample/extra-plates');const el=document.querySelector('#model-deploy-slot');check(el.value==='','no implicit replacement');check([...el.options].some(o=>o.value==='detector2'),'advertised extra');el.value='detector2';el.dispatchEvent(new Event('change',{bubbles:true}));")
    step('additional detector deployment confirmation',("check(document.querySelector('.model-deploy-panel').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'addition meaning');document.querySelector('[data-action=deploy-review]').click();"))
    step('extra detector names slot in confirmation',("const d=document.querySelector('#deploy-dialog');check(d.open&&d.textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'slot');document.querySelector('#deploy-accept').click();document.querySelector('#deploy-confirm').click();"),screenshot='detector2-confirm.png')
    step('actual temporary manifest saved through backend',"check(EfantasDesktop.modelDeploy.snapshot().outcome==='saved','saved');location.hash='results';",delay=2800)
    step('relation endpoints appear in result detail',"document.querySelector('[data-action=select][data-id=\"9301\"]').click();check(document.querySelector('.result-targets').textContent.includes('plate'),'plate subject');check(document.querySelector('.result-targets').textContent.includes('vehicle'),'vehicle object');EfantasDesktop.workspace.select('researcher');")
    step('researcher evidence preserves relation and attribute prefix',"check(document.querySelector('.workspace-evidence').textContent.includes('plate'),'evidence');check(document.querySelector('.result-detail').textContent.includes('plate.<custom>'),'attribute key');check(!document.querySelector('.result-detail custom'),'text only');document.querySelector('[data-action=export][data-id=\"9301\"]').click();",screenshot='compound-result.png')
    step('unknown domain values are escaped without substituted endpoints',('document.querySelector(\'[data-action=select][data-id="9302"]\').click();check(document.querySelector(\'.result-targets\').textContent.includes(\'<subject>\'),\'literal subject\');check(document.querySelector(\'.result-targets\').textContent.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'missing object');check(!document.querySelector('.result-targets subject'),'no HTML');"),delay=1300)
    step('narrow layout fits',"check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow');",before=lambda:window.resize(760,720),screenshot='compound-narrow.png')
    step('offline retains meaning but disables stop',"check(!EfantasDesktop.provider.snapshot().connected,'offline');check(EfantasDesktop.provider.snapshot().events.find(e=>e.id==='9301').relation.subject==='plate','cached meaning');location.hash='search';",delay=2300,before=lambda:(setattr(fixture,'bad_response',True),window.api_client.refresh()))
    step('offline stop remains unavailable',"check(document.querySelector('[data-action=stop-review]').disabled,'offline disabled');")

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:results.append({'name':'harness','ok':False,'error':str(error)})
        man=ops.R.load_manifest(ops.fd.DEVICE)
        results.append({'name':'two distinct stop commands, two runner boundary calls, no resend','ok':len(fixture.stop_posts)==2 and len({b['command_id'] for b in fixture.stop_posts})==2 and fixture.stop_calls==3}) # deployment also stops once
        results.append({'name':'one detector2 deployment preserves primary','ok':len(fixture.deploy_posts)==1 and fixture.deploy_posts[0]['layer']=='detector2' and man['layers'].get('detector2',{}).get('card_id')==card['card_id'] and man['layers']['detector']==primary})
        try:
            saved=json.loads((out/'saved-result.json').read_text())['result']
            exported=saved['targetType']=='compound' and saved['relation']['subject']=='plate' and saved['relation']['object']=='vehicle' and saved['scoreKind']=='attribute'
        except Exception:exported=False
        results.append({'name':'Qt result export preserves domain relationship and score kind','ok':exported})
        results.append({'name':'backend snapshot unchanged','ok':hashes=={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}})
        results.append({'name':'no renderer console errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        results.append({'name':'only selected stop and deployment writes','ok':all(m=='GET' or (m=='POST' and p in ('/api/search/stop','/api/device/deploy')) for m,p in fixture.requests)})
        window.close();fixture.stop();results.append({'name':'no external/model/process calls','ok':not fixture.blocked,'blocked':fixture.blocked})
        report={'passed':all(r['ok'] for r in results),'checks':results,'stop_posts':len(fixture.stop_posts),'deploy_posts':len(fixture.deploy_posts),'backend_commit':'99605ce','final_native_state':window.chain_client.state,'stop_boundary_calls':fixture.stop_calls}
        (out/'desktop-controls-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const control=()=>EfantasDesktop.stop.snapshot();const config=()=>EfantasDesktop.configuration.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event(id==='domain-choice'?'change':'input',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
    QTimer.singleShot(120000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
