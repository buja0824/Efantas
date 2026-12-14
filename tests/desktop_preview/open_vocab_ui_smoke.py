"""OWL UI with an immutable backend snapshot and writes fenced to temporary output."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'open_vocab_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import asyncio
import importlib.util
import json
import copy
import hashlib
import types
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('efantas_preview', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    parser.add_argument('--backend-root', type=Path, required=True)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-open-vocab-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data', backend_root=args.backend_root)
    lock_root=out/'locks';lock_root.mkdir()
    # Preserve the real lock implementation, with a per-test filesystem location.
    fixture.ops.R.tempfile=types.SimpleNamespace(gettempdir=lambda:str(lock_root))
    from deploy_fixture import seed_deploy
    seed_deploy(fixture)
    fixture.seed_domains()
    ops=fixture.ops
    files=[Path(m.__file__) for m in (ops,ops.fd,ops.model_adapters,ops.domain_defs)]
    hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    roles=ops.model_adapters.ADAPTERS['owlvit'].get('roles',())
    if 'detect' not in roles:raise RuntimeError(_KO['text_001'])
    card=ops.R.new_card(source='hf',name='sample/open-vocab',license='mit',family='owlvit',task='zero-shot-object-detection')
    card['known_limits']=[_KO['text_002']];ops.R.save(card)
    original=copy.deepcopy(ops.STATE['events'][0]);events=[]
    for id_,kind,score in [(9101,'detection',.57),(9102,'attribute',0),(9103,None,0),(9104,'detection',None)]:
        ev={**original,'id':id_,'score':score,'attributes':{},'report_status':'done','report':_KO['text_003'],'description':_KO['text_004']+str(id_)}
        if kind:ev['score_kind']=kind
        events.append(ev)
    ops.STATE['events']=events
    ops.model_adapters.ADAPTERS['owlvit'].pop('roles',None)
    # This disposable fixture implements deployment with fenced synthetic work.
    # Advertise that route and bind its real server ID, as deploy_ui_smoke does;
    # the general no-edge runtime deliberately does not advertise deployment.
    runtime=asyncio.run(ops.api_runtime());runtime['runtime']['supports']['deploy']=True
    actual_app=fixture.app
    async def fixture_app(scope,receive,send):
        if scope['type']=='http' and scope['method']=='GET' and scope['path'] in ('/api/runtime','/api/v1/capabilities'):
            path=scope['path'];fixture.requests.append(('GET',path))
            value=runtime if path=='/api/runtime' else {'api_version':'efantas.api/v0','server_instance_id':ops.SERVER_INFO['instance_id'],'data':{}}
            await send({'type':'http.response.start','status':200,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]})
            await send({'type':'http.response.body','body':json.dumps(value).encode()})
        else:
            await actual_app(scope,receive,send)
    fixture.app=fixture_app
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_configuration=True, allow_model_deploy=True, save_picker=lambda _:str(out/'saved-result.json'))
    results, steps = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))



    step('open models',"check(EfantasDesktop.provider.snapshot().connected,'connected');location.hash='models';")
    step('legacy server offers only verification',"EfantasDesktop.models.select('hf:sample/open-vocab');check([...document.querySelector('#model-deploy-slot').options].map(o=>o.value).join(',')==='owl_verifier','no primary');")
    def advertise_roles():
        ops.model_adapters.ADAPTERS['owlvit']['roles']=roles
        fixture.changed('device')
    step('new server advertises both roles and needs explicit choice',"check([...document.querySelector('#model-deploy-slot').options].some(o=>o.value==='detector'),'primary');check(document.querySelector('[data-action=deploy-review]').disabled,'choose');set('model-deploy-slot','detector');document.querySelector('[data-action=deploy-review]').click();",before=advertise_roles,delay=1400)
    step('primary review shows role and query preparation',("const d=document.querySelector('#deploy-dialog');check(d.open,'review');check(d.textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')&&d.textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'meaning');check(document.querySelector('#deploy-confirm').disabled,'consent');"),screenshot='owl-primary-confirm.png')
    step('cancel and review verification role',"document.querySelector('[data-action=deploy-cancel]').click();set('model-deploy-slot','owl_verifier');document.querySelector('[data-action=deploy-review]').click();")
    step('verification uses target regions',("check(document.querySelector('#deploy-dialog').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'region');document.querySelector('[data-action=deploy-cancel]').click();set('model-deploy-slot','detector');document.querySelector('[data-action=deploy-review]').click();"))
    step('explicit primary deploy once',"document.querySelector('#deploy-accept').click();document.querySelector('#deploy-confirm').click();document.querySelector('#deploy-confirm').click();",before=lambda:fixture.deploy_release.clear())
    step('accepted is not saved',"check(control().outcome==='in_progress'&&control().unresolved,'pending');check(document.querySelector('[data-action=deploy-review]').disabled,'locked');",delay=1300)
    step('saved primary requires a separate restart',("check(control().outcome==='saved'&&!control().unresolved,'saved');check(EfantasDesktop.models.snapshot().value.layers.find(l=>l.name==='detector').cardId==='hf:sample/open-vocab','primary saved');check(document.querySelector('.model-deploy-status').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'restart');location.hash='chain';"),before=lambda:fixture.deploy_release.set(),delay=2600)
    step('open detailed chain list from the default block view',"check(document.querySelector('[data-layer-view=blocks]').getAttribute('aria-pressed')==='true','default blocks');document.querySelector('[data-layer-view=list]').click();")
    step('adapter catalog shows both roles',("const t=document.querySelector('[data-key=adapter-owlvit]').textContent;check(t.includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')&&t.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'roles');location.hash='domains';"))
    step('read domain prompts',("EfantasDesktop.domains.inspect('license_plate');check(document.querySelector('#main').textContent.includes('a license plate'),'prompt');check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + "),'definition');"),screenshot='domain-prompts.png')
    step('open results',"location.hash='results';")
    step('detection list and detail labels',('document.querySelector(\'.result-row[data-id="9101"]\').click();check(document.querySelector(\'.score-line\').textContent.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + '),\'detection\');check(document.querySelector(\'.result-row[data-id="9101"]\').textContent.includes(' + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "),'list');"),screenshot='detection-score.png')
    step('attribute zero stays zero',('document.querySelector(\'.result-row[data-id="9102"]\').click();check(document.querySelector(\'.score-line span\').textContent===' + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + ",'attribute');check(document.querySelector('.score-line strong').textContent==='0.00','zero');"))
    step('legacy score remains untyped',('document.querySelector(\'.result-row[data-id="9103"]\').click();check(document.querySelector(\'.score-line span\').textContent===' + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + ",'untyped');check(document.querySelector('.score-line strong').textContent==='0.00','old zero');"))
    step('missing score stays absent',('document.querySelector(\'.result-row[data-id="9104"]\').click();check(document.querySelector(\'.score-line strong\').textContent===' + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + ",'absent');"))
    step('select researcher while retaining the result',"document.querySelector('.result-row[data-id=\"9101\"]').click();document.querySelector('#workspace-mode input[value=researcher]').click();")
    step('researcher and export retain score kind',("check(document.querySelector('.workspace-evidence').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'evidence');document.querySelector('[data-action=export]').click();"))
    def exported():
        data=json.loads((out/'saved-result.json').read_text())
        results.append({'name':'exported score kind and value','ok':data['result']['scoreKind']=='detection' and data['result']['score']==.57})
    step('narrow layout fits',"check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'fits');",before=lambda:window.resize(760,720),screenshot='score-narrow.png')
    step('offline state retains last score meaning',("check(!EfantasDesktop.provider.snapshot().connected,'offline');check(document.querySelector('.score-line').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'meaning');"),before=lambda:(exported(),setattr(fixture,'bad_response',True),fixture.changed('state')),delay=1300)

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        fixture.deploy_release.set()
        worker_stops = len(fixture.deploy_stop_calls)
        man=ops.R.load_manifest(ops.fd.DEVICE)
        results.append({'name':'one explicit primary deploy; no retries','ok':len(fixture.deploy_posts)==1 and len(fixture.deploy_work)==1 and fixture.deploy_posts[0]['layer']=='detector'})
        results.append({'name':'actual backend saved open-vocabulary primary and history','ok':man['layers']['detector'].get('open_vocab') is True and man['layers']['detector']['type']=='detect' and any(h.get('layer')=='detector' for h in man['history'])})
        results.append({'name':'backend source unchanged','ok':all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in hashes.items())})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'only model deploy POST is used', 'ok': all(method == 'GET' or (method == 'POST' and path=='/api/device/deploy') for method, path in fixture.requests)})
        requests = list(window.api_client.requests)
        window.close()
        try:
            fixture.stop()
        except Exception as error:
            results.append({'name': 'fixture shutdown', 'ok': False, 'error': str(error)})
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': requests, 'deploy_requests': list(window.chain_client.requests), 'post_count': len(fixture.deploy_posts), 'synthetic_worker_count': len(fixture.deploy_work), 'temporary_manifest_saves': len(fixture.restore_saves), 'synthetic_stop_count': worker_stops, 'fixture_shutdown_stop_count': len(fixture.deploy_stop_calls) - worker_stops, 'backend_root':str(fixture.backend_root), 'backend_hashes':hashes}
        (out / 'open-vocab-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'passed': report['passed'], 'checks': len(results), 'failures': [item for item in results if not item['ok']], 'output': str(out)}, ensure_ascii=False), flush=True)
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const control=()=>EfantasDesktop.modelDeploy.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
