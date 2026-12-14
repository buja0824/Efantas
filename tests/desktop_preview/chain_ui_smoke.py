"""Saved-chain desktop editing against actual APIs and disposable manifest writes."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'chain_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-chain-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    from chain_fixture import seed_chain
    seed_chain(fixture)
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_configuration=True)
    results, steps = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))


    step('open chain with native configuration capability', "check(EfantasDesktop.provider.snapshot().connected,'connected');location.hash='chain';")
    step('choose secondary step and edit target and enabled fields', "const el=document.querySelector('#chain-edit-name');el.value='quality_check';el.dispatchEvent(new Event('change',{bubbles:true}));set('chain-edit-targets','leaf, flower');set('chain-edit-enabled','false');document.querySelector('[data-action=chain-review]').click();")
    step('native preview lists exact changes and requires acknowledgement', "check(document.querySelector('#chain-dialog').open,'confirmation');check(!document.querySelector('#chain-confirm-error').hidden===false,'fresh');check(document.querySelector('#chain-dialog').textContent.includes('flower'),'target change');check(document.querySelector('#chain-save').disabled,'acknowledgement');",screenshot='chain-confirm.png')

    def mutate():
        man=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
        man['layers']['quality_check']['target_types']=['stem']
        fixture.ops.R.save_manifest(man);fixture.changed('device')
    step('review changes invalidate confirmation while preserving draft', "check(document.querySelector('#chain-save').disabled,'disabled');check(!document.querySelector('#chain-confirm-error').hidden,'changed');document.querySelector('[data-action=chain-cancel]').click();check(document.querySelector('#chain-edit-targets').value==='leaf, flower','draft kept');document.querySelector('[data-action=chain-reset]').click();check(document.querySelector('#chain-edit-targets').value==='stem','explicit reset');",delay=1300,before=mutate)
    step('prepare exact new revision and save once', "set('chain-edit-targets','leaf, flower');set('chain-edit-enabled','false');document.querySelector('[data-action=chain-review]').click();")
    step('narrow confirmation fits and sends only after acknowledgement', "check(document.querySelector('#chain-dialog').open,'dialog');check(document.querySelector('#chain-dialog').scrollWidth<=document.querySelector('#chain-dialog').clientWidth+1,'width');document.querySelector('#chain-accept').click();document.querySelector('#chain-save').click();",before=lambda:window.resize(760,720),screenshot='chain-narrow.png')
    step('saved settings remain distinct from execution', ("check(control().outcome==='saved','saved');check(document.querySelector('.chain-command-status').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'execution separate');"),delay=1400,screenshot='chain-saved.png')

    def verify_settings():
        layer=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)['layers']['quality_check']
        results.append({'name':'actual set_layer saved disabled targets and preserved engine and combine','ok':len(fixture.chain_posts)==1 and layer['enabled'] is False and layer['target_types']==['leaf','flower'] and layer['engine']=='quality-sample.engine' and layer['combine']=={'policy':'avg','weight':0.5}})
    step('remove preview follows explicit fresh edit', "document.querySelector('[data-action=chain-reset]').click();document.querySelector('[data-action=chain-remove]').click();",before=verify_settings)

    def drop():
        fixture.chain_drop=True;fixture.chain_lookup_missing=True
    step('remove confirmation explains engine files remain then saves once', ("check(document.querySelector('#chain-dialog').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'files kept');document.querySelector('#chain-accept').click();document.querySelector('#chain-save').click();"),before=drop)
    step('missing reply is unresolved and blocks another configuration request', "check(control().unresolved&&control().outcome==='unknown','unknown');check(document.querySelector('[data-action=chain-review]').disabled,'no second request');",delay=1400)
    step('renderer restart retains the pending native command', "location.reload();")
    step('reloaded renderer retains uncertainty', "check(control().unresolved,'pending');location.hash='chain';")
    step('receipt resolves with GET only', "EfantasDesktop.chainControl.connect();",before=lambda:setattr(fixture,'chain_lookup_missing',False))
    step('removed stage disappears and config state remains reachable', "check(control().outcome==='saved','resolved');check(!EfantasDesktop.models.snapshot().value.layers.some(l=>l.name==='quality_check'),'removed');location.hash='configuration';",delay=2200)
    step('configuration view shows saved chain with a separate runner start record', "check(EfantasDesktop.configuration.snapshot().status==='ready','configuration');check(!EfantasDesktop.configuration.snapshot().value.requested.chain.includes('quality_check'),'saved chain');location.hash='chain';")
    step('base detector cannot be disabled or removed; narrow editor fits', "set('chain-edit-name','leaf_detector');check(document.querySelector('[data-action=chain-remove]').disabled,'base protected');check(document.querySelector('#chain-edit-enabled option[value=false]').disabled,'base on');check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'editor fits');",screenshot='chain-editor.png')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name':'exactly two explicit configuration posts and two temporary saves','ok':len(fixture.chain_posts)==2 and len(fixture.restore_saves)==2})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'only configured chain POST routes are allowed', 'ok': all(method == 'GET' or (method == 'POST' and path in ('/api/device/layer','/api/device/remove_layer')) for method, path in fixture.requests)})
        requests = list(window.api_client.requests)
        window.close()
        try:
            fixture.stop()
        except Exception as error:
            results.append({'name': 'fixture shutdown', 'ok': False, 'error': str(error)})
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': requests, 'chain_requests': list(window.chain_client.requests), 'post_count': len(fixture.chain_posts), 'manifest_saves': len(fixture.restore_saves)}
        (out / 'chain-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const control=()=>EfantasDesktop.chainControl.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
    QTimer.singleShot(80000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
