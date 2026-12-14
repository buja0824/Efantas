"""Opted-in server restore UI through actual handlers and temporary manifests."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'config_restore_ui_smoke.json').read_text(encoding='utf-8'))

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

spec=importlib.util.spec_from_file_location('preview',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-config-restore-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);fixture=SampleServer(out/'server-data')
    from restore_fixture import seed_restore
    seed_restore(fixture);fixture.server_restore_enabled=True;fixture.start()
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}',allow_restore=True,allow_configuration=True,allow_model_deploy=True)
    results,steps=[],[];finished=started=False
    def step(name,js,delay=850,before=None,screenshot=None):steps.append((name,js,delay,before,screenshot))
    def history_change():
        man=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
        next(h for h in reversed(man['history']) if h['layer']=='leaf_detector')['replaced_at']='changed-history-'+str(len(fixture.restore_posts))
        fixture.ops.R.save_manifest(man);fixture.changed('device')
    def missing_preview():
        value=asyncio.run(fixture.ops.api_device_config())
        for candidate in value['revertible']:candidate.pop('changes',None)
        fixture.config_responses['/api/device/config']=(200,value,0);fixture.changed('device')
    def clear_preview():fixture.config_responses.clear();fixture.changed('device')

    step('server connection exposes production restore without sample search capability',"check(EfantasDesktop.provider.snapshot().connected,'connected');check(EfantasDesktop.restore===null&&EfantasDesktop.controls===null,'no sample control');location.hash='configuration';")
    step('current candidate and healthy query enable native restore review',"check(config().status==='ready'&&config().deviceStatus==='ready','config');EfantasDesktop.configuration.select('leaf_detector');check(!document.querySelector('[data-action=config-restore-review]').disabled,'enabled');document.querySelector('[data-action=config-restore-review]').click();")
    step('confirmation lists step settings and separate restart and requires consent',("const d=document.querySelector('#config-restore-dialog');check(d.open,'dialog');for(const word of [" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "])check(d.textContent.includes(word),word);check(document.querySelector('#config-restore-confirm').disabled,'consent required');"),screenshot='restore-confirm.png')
    step('cancel does not post',"document.querySelector('[data-action=config-restore-cancel]').click();",before=lambda:results.append({'name':'no POST before explicit confirmation','ok':len(fixture.restore_posts)==0}))
    step('legacy missing preview leaves configuration readable but blocks restore',"check(config().status==='ready','readable');check(document.querySelector('[data-action=config-restore-review]').disabled,'no preview');",before=missing_preview,delay=1300)
    step('fresh preview allows another review',"document.querySelector('[data-action=config-restore-review]').click();",before=clear_preview,delay=1300)
    step('fresh native review is open before history changes',"check(document.querySelector('#config-restore-dialog').open,'review open');")
    step('history change invalidates open confirmation independently of config revision',"check(document.querySelector('#config-restore-confirm').disabled,'stale');check(!document.querySelector('#config-restore-error').hidden,'notice');document.querySelector('[data-action=config-restore-cancel]').click();",before=history_change,delay=1300)
    step('prepare refreshed candidate for server-side race',"document.querySelector('[data-action=config-restore-review]').click();")
    step('confirm with an injected change after native preflight',"document.querySelector('#config-restore-accept').click();document.querySelector('#config-restore-confirm').click();",before=lambda:setattr(fixture,'restore_before',history_change))
    step('actual API rejects stale history without saving',"check(control().outcome==='rejected'&&control().retryable===true&&!control().unresolved,'recheck');",delay=1300)
    step('prepare new candidate explicitly after rejection',"document.querySelector('[data-action=config-restore-review]').click();",before=lambda:setattr(fixture,'restore_before',None))
    step('narrow confirmation fits and retains the reviewed settings',"const d=document.querySelector('#config-restore-dialog');check(d.open,'dialog');check(d.scrollWidth<=d.clientWidth+1&&d.getBoundingClientRect().height<=innerHeight,'fits');window.confirmedPlan=config().value.history.items.find(r=>r.name===config().selected).preview.changes;",before=lambda:window.resize(760,720),screenshot='restore-narrow.png')
    step('send the confirmed restore once',"document.querySelector('#config-restore-accept').click();document.querySelector('#config-restore-confirm').click();")
    step('saved settings match preview without changing runner start record',("check(control().outcome==='saved','saved');check(JSON.stringify(control().changes.layer)===JSON.stringify(window.confirmedPlan.layer),'saved settings');check(config().value.runner.revision==='previous-start','runner unchanged');check(document.querySelector('.server-restore').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'restart separate');document.querySelector('.server-restore').scrollIntoView({block:'start'});"),delay=1400,screenshot='restore-saved.png')
    step('prepare a second restore with a lost acknowledgement',"document.querySelector('[data-action=config-restore-review]').click();",before=lambda:(setattr(fixture,'restore_drop',True),setattr(fixture,'restore_lookup_missing',True)))
    step('submit second restore',"document.querySelector('#config-restore-accept').click();document.querySelector('#config-restore-confirm').click();")
    step('lost reply remains unresolved and keeps the journal',"check(control().unresolved&&control().outcome==='unknown','unknown');check(document.querySelector('[data-action=config-restore-review]').disabled,'blocked');location.hash='chain';",delay=1400)
    step('shared client blocks chain changes until restore receipt is resolved',"check(document.querySelector('[data-action=chain-review]').disabled,'chain locked');location.hash='models';")
    step('shared client also blocks model deployment',"check(document.querySelector('[data-action=deploy-review]').disabled,'deploy locked');location.reload();")
    step('renderer reload restores pending native command',"check(control().unresolved,'pending');location.hash='configuration';",delay=1300)
    step('404 receipt stays uncertain while missing',"check(control().unresolved,'404 unknown');")
    step('allow receipt recovery',"EfantasDesktop.configRestore.connect();",before=lambda:setattr(fixture,'restore_lookup_missing',False))
    step('GET receipt resolves without another POST',"check(control().outcome==='saved'&&!control().unresolved,'resolved');",delay=1400,before=lambda:results.append({'name':'three explicit restore posts produced two saved configurations','ok':len(fixture.restore_posts)==3 and len(fixture.restore_saves)==2}))
    step('prepare missing-engine case',"document.querySelector('[data-action=config-restore-review]').click();",before=lambda:(setattr(fixture,'restore_drop',False),setattr(fixture,'restore_inventory',[])))
    step('confirm selected candidate for engine existence check',"document.querySelector('#config-restore-accept').click();document.querySelector('#config-restore-confirm').click();")
    step('missing engine is nonretryable and same conditions stay blocked',"check(control().outcome==='rejected'&&control().retryable===false,'nonretryable');check(document.querySelector('[data-action=config-restore-review]').disabled,'same condition blocked');",delay=1300)
    def partial_write():
        history_change();fixture.restore_inventory=[{'name':r['engine']} for r in fixture.ops.fd.restorable()]
        original=fixture.ops.fd.commit_manifest
        def fail_after_save(host,man):original(host,man);raise OSError('synthetic failure after temporary save')
        fixture.ops.fd.commit_manifest=fail_after_save
    step('changed history permits review of a different command',"check(!document.querySelector('[data-action=config-restore-review]').disabled,'changed candidate');document.querySelector('[data-action=config-restore-review]').click();",before=partial_write,delay=1300)
    step('confirm partial-write failure case',"document.querySelector('#config-restore-accept').click();document.querySelector('#config-restore-confirm').click();")
    step('partial failure never claims no save and blocks automatic retries',"check(control().outcome==='failed'&&control().unresolved,'save unknown');check(document.querySelector('[data-action=config-restore-review]').disabled,'no retry');document.querySelector('.server-restore').scrollIntoView({block:'start'});",delay=1400,screenshot='restore-failed.png')

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:results.append({'name':'harness','ok':False,'error':str(error)})
        results.append({'name':'five explicit posts, three temporary saves including injected partial failure','ok':len(fixture.restore_posts)==5 and len(fixture.restore_saves)==3})
        results.append({'name':'no renderer console errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        results.append({'name':'only restore POST and no sample capability handshake','ok':all(m=='GET' or (m=='POST' and p=='/api/device/restore_layer') for m,p in fixture.requests) and not any(p=='/api/desktop-sample/session' for m,p in fixture.requests)})
        requests=list(window.chain_client.requests);window.close();fixture.stop()
        results.append({'name':'no external socket process or model calls','ok':not fixture.blocked,'blocked':fixture.blocked})
        report={'passed':all(r['ok'] for r in results),'checks':results,'requests':requests,'post_count':len(fixture.restore_posts),'temporary_saves':len(fixture.restore_saves)}
        (out/'config-restore-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const control=()=>EfantasDesktop.configRestore.snapshot();const config=()=>EfantasDesktop.configuration.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
