"""Model add/replace against actual async APIs, with synthetic model/edge work."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'deploy_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import asyncio
import importlib.util
import json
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
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-deploy-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    from deploy_fixture import seed_deploy
    seed_deploy(fixture)
    # The fenced fixture implements this one deployment route with synthetic
    # conversion/device work. Advertise that test capability through the real
    # runtime transport; the general no-edge server correctly forbids deploy.
    runtime = asyncio.run(fixture.ops.api_runtime())
    runtime['runtime']['supports']['deploy'] = True
    actual_app = fixture.app
    async def deployment_fixture_app(scope, receive, send):
        if scope['type'] == 'http' and scope['method'] == 'GET' and scope['path'] == '/api/runtime':
            fixture.requests.append(('GET', '/api/runtime'))
            await send({'type':'http.response.start', 'status':200, 'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]})
            await send({'type':'http.response.body', 'body':json.dumps(runtime).encode()})
        elif scope['type'] == 'http' and scope['method'] == 'GET' and scope['path'] == '/api/v1/capabilities':
            # Bind the actual disposable server ID without hardware probing.
            # The native deployment proof reads identity, not feature contents;
            # full capabilities have separate tests and can launch probes.
            fixture.requests.append(('GET', '/api/v1/capabilities'))
            packet = {'api_version': 'efantas.api/v0', 'server_instance_id': fixture.ops.SERVER_INFO['instance_id'], 'data': {}}
            await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'application/json')]})
            await send({'type': 'http.response.body', 'body': json.dumps(packet).encode()})
        else:
            await actual_app(scope, receive, send)
    fixture.app = deployment_fixture_app
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_configuration=True, allow_model_deploy=True)
    # Keep real fixture-server compatibility checks and deployment guards, but
    # do not inspect host hardware in this synthetic conversion/deployment test.
    compatibility = window.compatibility_client
    def unavailable_host_gpu(program, arguments):
        expected = (program == 'nvidia-smi' and arguments == [
            '--query-gpu=name,driver_version,memory.total,memory.free', '--format=csv,noheader,nounits'])
        if not expected:
            fixture.blocked.append('unexpected host GPU probe')
        assert expected, 'The synthetic host GPU probe contract changed'
        compatibility._gpu_error(None)
    compatibility.probe.start = unavailable_host_gpu
    results, steps = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))



    step('open the model library with explicit deployment permission', "check(EfantasDesktop.provider.snapshot().connected,'connected');location.hash='models';")
    step('select a registered model and an empty supported slot', "EfantasDesktop.models.select('hf:sample/leaf-attributes');set('model-deploy-slot','verifier');check(!document.querySelector('[data-action=deploy-review]').disabled,'deploy ready');document.querySelector('[data-action=deploy-review]').click();")
    step('confirmation identifies addition and explains stop/restart before consent', ("check(document.querySelector('#deploy-dialog').open,'dialog');const text=document.querySelector('#deploy-dialog').textContent;for(const word of [" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "])check(text.includes(word),word);check(document.querySelector('#deploy-confirm').disabled,'ack required');"),screenshot='deploy-confirm.png')
    def mutate():
        man=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE);man['layers']['detector']['target_types']=['leaf','flower'];fixture.ops.R.save_manifest(man);fixture.changed('device')
    step('a changed configuration invalidates an open confirmation', "check(document.querySelector('#deploy-confirm').disabled,'stale');check(!document.querySelector('#deploy-error').hidden,'warning');document.querySelector('[data-action=deploy-cancel]').click();document.querySelector('[data-action=deploy-review]').click();",before=mutate,delay=1300)
    step('approve addition; native sends one request', "document.querySelector('#deploy-accept').click();document.querySelector('#deploy-confirm').click();",before=lambda:fixture.deploy_release.clear())
    step('202 is processing rather than saved; only matching server logs appear', ("check(control().outcome==='in_progress'&&control().unresolved,'processing');check(!control().saved_revision,'not saved');check(document.querySelector('.model-deploy-status').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'bound progress');location.hash='chain';"),delay=2600,screenshot='deploy-progress.png')
    step('chain editing is blocked while the same native client deploys', "check(document.querySelector('[data-action=chain-review]').disabled,'shared lock');location.hash='models';")
    step('complete addition and recover stored revision', "check(control().outcome==='saved','saved');check(EfantasDesktop.models.snapshot().value.layers.some(l=>l.name==='verifier'&&l.cardId==='hf:sample/leaf-attributes'),'added');",before=lambda:fixture.deploy_release.set(),delay=2500)
    step('select replacement of the existing primary matcher', "set('model-deploy-slot','matcher');document.querySelector('[data-action=deploy-review]').click();")
    def drop():fixture.deploy_drop=True;fixture.deploy_lookup_missing=True
    step('replacement confirmation fits a narrow window and includes old/new models', ("check(document.querySelector('#deploy-dialog').open,'dialog');const text=document.querySelector('#deploy-dialog').textContent;check(text.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ")&&text.includes('hf:sample/previous-attributes'),'old model');check(document.querySelector('#deploy-dialog').scrollWidth<=document.querySelector('#deploy-dialog').clientWidth+1,'fits');"),before=lambda:(window.resize(760,720),drop()),screenshot='deploy-narrow.png')
    step('submit the reviewed replacement once', "document.querySelector('#deploy-accept').click();document.querySelector('#deploy-confirm').click();")
    step('lost acceptance and missing receipt retain uncertainty without resending', "check(control().unresolved&&control().outcome==='unknown','unknown');check(document.querySelector('[data-action=deploy-review]').disabled,'blocked');location.reload();",delay=1400)
    step('reloaded renderer restores pending deployment', "check(control().unresolved,'pending retained');location.hash='models';")
    step('receipt lookup resolves replacement', "EfantasDesktop.modelDeploy.connect();",before=lambda:setattr(fixture,'deploy_lookup_missing',False))
    step('replacement is stored and automatic rerun is never claimed', ("check(control().outcome==='saved','recovered');check(EfantasDesktop.models.snapshot().value.layers.find(l=>l.name==='attribute_matcher').cardId==='hf:sample/leaf-attributes','replaced');check(document.querySelector('.model-deploy-status').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'manual restart');"),delay=2500,screenshot='deploy-saved.png')
    def verify_success():
        man=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
        results.append({'name':'two explicit posts added and replaced models with old matcher history and preserved flags','ok':len(fixture.deploy_posts)==2 and len(fixture.deploy_work)==2 and man['layers']['attribute_matcher']['target_types']==['leaf'] and any(h.get('card_id')=='hf:sample/previous-attributes' for h in man['history'])})
        fixture.deploy_drop=False
    step('prepare a different registered model for a stale-save rejection', "EfantasDesktop.models.select('hf:sample/previous-attributes');set('model-deploy-slot','matcher');document.querySelector('[data-action=deploy-review]').click();",before=verify_success)
    def race():
        def changed():
            man=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE);man['layers']['detector']['target_types']=['stem'];fixture.ops.R.save_manifest(man)
        fixture.deploy_before=changed
    step('submit once while another writer changes config after review', "document.querySelector('#deploy-accept').click();document.querySelector('#deploy-confirm').click();",before=race)
    step('worker rejection discloses runner-stop impact instead of claiming no changes', ("check(control().outcome==='rejected'&&!control().unresolved,'rejected');check(document.querySelector('.model-deploy-status').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'stop disclosure');"),delay=2500)
    def fail():fixture.deploy_before=None;fixture.deploy_error=RuntimeError('synthetic export failure')
    step('prepare an independent conversion failure case', "document.querySelector('[data-action=deploy-review]').click();",before=fail)
    step('confirm the request that will fail in worker', "document.querySelector('#deploy-accept').click();document.querySelector('#deploy-confirm').click();")
    step('worker failure keeps saved state unknown and offers status inspection', "check(control().outcome==='failed'&&control().unresolved,'unknown save');check(document.querySelector('[data-action=deploy-review]').disabled,'no automatic resubmit');check(document.querySelector('.model-deploy-status a[href=\"#configuration\"]'),'config link');",delay=2500,screenshot='deploy-failed.png')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        fixture.deploy_release.set()
        worker_stops = len(fixture.deploy_stop_calls)
        results.append({'name':'four explicit posts, four workers and four synthetic stops; no POST retries','ok':len(fixture.deploy_posts)==4 and len(fixture.deploy_work)==4 and len(fixture.deploy_stop_calls)==4})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'only model deploy POST is used', 'ok': all(method == 'GET' or (method == 'POST' and path=='/api/device/deploy') for method, path in fixture.requests)})
        requests = list(window.api_client.requests)
        window.close()
        try:
            fixture.stop()
        except Exception as error:
            results.append({'name': 'fixture shutdown', 'ok': False, 'error': str(error)})
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': requests, 'deploy_requests': list(window.chain_client.requests), 'post_count': len(fixture.deploy_posts), 'synthetic_worker_count': len(fixture.deploy_work), 'temporary_manifest_saves': len(fixture.restore_saves), 'synthetic_stop_count': worker_stops, 'fixture_shutdown_stop_count': len(fixture.deploy_stop_calls) - worker_stops}
        (out / 'deploy-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
