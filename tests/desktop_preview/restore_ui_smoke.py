"""Native restore confirmation and receipt recovery over the actual API."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'restore_ui_smoke.json').read_text(encoding='utf-8'))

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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-restore-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data', restore_controls=True)
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), restore_session=fixture.descriptor)
    steps, results = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    posts=lambda: sum(m=='POST' for m,p in fixture.requests)
    def changed_history():
        man=fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
        next(h for h in man['history'] if h['layer']=='leaf_detector')['replaced_at']='changed-history-'+str(posts())
        fixture.ops.R.save_manifest(man)
        fixture.changed('device')
    step('restore capability connects independently of search controls', "check(state().connected,'base');check(EfantasDesktop.controls===null,'no search controls');check(control().available,'capability');location.hash='configuration';")
    step('actual history tokens and device query success enable review', ("check(config().status==='ready','config');check(config().value.device.query.usable,'query health');EfantasDesktop.configuration.select('leaf_detector');check(!document.querySelector('[data-action=restore-review]').disabled,'enabled');document.querySelector('[data-action=restore-review]').click();check(document.querySelector('#restore-dialog').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'preview');"), screenshot='restore-confirm.png')
    step('cancel returns without a mutation', "check(document.querySelector('#restore-dialog').open,'dialog');document.querySelector('#restore-cancel').click();", before=lambda: results.append({'name':'no POST before confirmation','ok':posts()==0}))

    def override_preview(mode):
        value=asyncio.run(fixture.ops.api_device_config())
        for candidate in value['revertible']:
            if mode=='legacy': candidate.pop('changes',None)
            elif mode=='unavailable': candidate.update(changes=None,changes_error='synthetic preview unavailable')
            elif mode=='mixed' and candidate.get('current'): candidate['current']['engine']='concurrent.engine'
            elif mode=='changed': candidate['changes']['layer']['enabled']={'before':False,'after':True}
        fixture.config_responses['/api/device/config']=(200,value,0)
        fixture.changed('device')
    def clear_preview():
        fixture.config_responses.clear();fixture.changed('device')
    step('legacy server remains readable but cannot authorize a restore without preview', ("check(config().status==='ready','readable');check(document.querySelector('[data-action=restore-review]').disabled,'no preview');check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'notice');"), delay=1300, before=lambda:override_preview('legacy'))
    step('calculation failure never opens confirmation', "check(document.querySelector('[data-action=restore-review]').disabled,'blocked');check(document.querySelector('#main').textContent.includes('synthetic preview unavailable'),'reason');", delay=1300, before=lambda:override_preview('unavailable'))
    step('mixed requested and candidate snapshot cannot authorize restore', "check(document.querySelector('[data-action=restore-review]').disabled,'mixed snapshot');", delay=1300, before=lambda:override_preview('mixed'))
    step('valid preview recovers and confirmation captures it', "check(!document.querySelector('[data-action=restore-review]').disabled,'recovered');document.querySelector('[data-action=restore-review]').click();", delay=1300, before=clear_preview)
    step('preview changes invalidate open confirmation even with same revision and token', "check(document.querySelector('#restore-confirm').disabled,'changed preview');document.querySelector('#restore-cancel').click();", delay=1300, before=lambda:override_preview('changed'))
    step('restore preview recovers after changed summary', "check(!document.querySelector('[data-action=restore-review]').disabled,'valid');", delay=1300, before=clear_preview)
    step('open confirmation then change candidate in the server', "document.querySelector('[data-action=restore-review]').click();")
    step('candidate change invalidates open confirmation', ("check(document.querySelector('#restore-confirm').disabled,'changed token');check(document.querySelector('#restore-error').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'notice');"), delay=1200, before=changed_history, screenshot='restore-candidate-changed.png')
    step('dismiss invalidated confirmation', "document.querySelector('#restore-cancel').click();")
    step('confirm refreshed candidate but encounter a server race', "document.querySelector('[data-action=restore-review]').click();document.querySelector('#restore-confirm').click();", before=lambda: setattr(fixture,'restore_before',changed_history))
    step('409 result is rejected without saving', ("check(control().outcome==='rejected','rejected');check(control().message.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'server reason');"), delay=1500)
    step('review and send one actual restore', "window.confirmedPlan=config().value.history.items.find(i=>i.name===config().selected).preview.changes;document.querySelector('[data-action=restore-review]').click();document.querySelector('#restore-confirm').click();document.querySelector('[data-action=restore-review]').click();", before=lambda: setattr(fixture,'restore_before',None))
    step('saved receipt equals preview and stays separate from runner start', ("check(control().outcome==='saved','saved');check(JSON.stringify(control().changes.layer)===JSON.stringify(window.confirmedPlan.layer),'saved layer equals preview');check(JSON.stringify(control().changes.chain)===JSON.stringify(window.confirmedPlan.chain),'saved chain equals preview');check(control().saved_revision===config().value.requested.revision,'saved revision');check(config().value.runner.revision==='previous-start','runner untouched');check(document.querySelector('.restore-controls').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'save only');document.querySelector('.restore-controls').scrollIntoView({block:'start'});"), delay=1800, screenshot='restore-saved.png')

    def lost_ack():
        fixture.restore_drop=True
        fixture.restore_lookup_missing=True
    step('send second restore with lost acknowledgement', "document.querySelector('[data-action=restore-review]').click();document.querySelector('#restore-confirm').click();", before=lost_ack)
    step('lost acknowledgement keeps command locked with local journal', "check(control().outcome==='unknown','unknown');check(control().unresolved,'locked');check(document.querySelector('[data-action=restore-review]').disabled,'no duplicate');document.querySelector('[data-action=restore-refresh]').click();", delay=1600, screenshot='restore-unknown.png')
    step('404 receipt is not treated as nonexecution', ("check(control().unresolved,'still locked');check(control().message.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'404');"), delay=1200, before=lambda: results.append({'name':'journal persists unresolved command','ok':(out/'profile/pending-restore.json').is_file()}))
    step('recover stored receipt without another POST', "document.querySelector('[data-action=restore-refresh]').click();", before=lambda: setattr(fixture,'restore_lookup_missing',False))
    step('receipt lookup resolves uncertain result', "check(control().outcome==='saved','recovered');check(!control().unresolved,'resolved');check(control().saved_revision===config().value.requested.revision,'revision');", delay=1200, before=lambda: results.append({'name':'only three explicit POST attempts','ok':posts()==3}))
    step('small window keeps restore workflow in bounds', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow');document.querySelector('.restore-controls').scrollIntoView({block:'start'});", before=lambda: window.resize(760,650), screenshot='restore-small.png')
    step('small confirmation remains in viewport then leaves page', "document.querySelector('[data-action=restore-review]').click();const d=document.querySelector('#restore-dialog');check(d.scrollWidth<=d.clientWidth+1,'dialog width');check(d.getBoundingClientRect().height<=innerHeight,'dialog height');location.hash='home';")
    step('navigation dismisses unsubmitted confirmation', "check(!document.querySelector('#restore-dialog').open,'closed');", before=lambda: results.append({'name':'resolved journal removed','ok':not (out/'profile/pending-restore.json').exists()}))

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'only restore endpoint receives mutations', 'ok': all(m == 'GET' or (m == 'POST' and p == '/api/device/restore_layer') for m, p in fixture.requests)})
        results.append({'name': 'actual restores only changed temporary manifests', 'ok': len(fixture.restore_saves) == 2 and fixture.ops.R.MANIFEST_DIR.is_relative_to(fixture.data_dir)})
        window.close()
        fixture.stop()
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(r['ok'] for r in results), 'checks': results, 'requests': fixture.requests}
        (out / 'restore-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'passed': report['passed'], 'checks': len(results), 'failures': [r for r in results if not r['ok']], 'output': str(out)}, ensure_ascii=False), flush=True)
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const config=()=>EfantasDesktop.configuration.snapshot();const control=()=>EfantasDesktop.restore.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message,task:state().task,configuration:config(),control:control()}}})())"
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
                    QTimer.singleShot(650, capture)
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
    QTimer.singleShot(90000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
