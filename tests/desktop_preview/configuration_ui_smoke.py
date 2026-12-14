"""Native configuration receipts and restore previews through actual API handlers."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'configuration_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from configuration_fixture import set_case
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('efantas_preview', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-configuration-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_configuration()
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    steps, results = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    path = '/api/device/config'
    count = lambda: sum(p == path for _, p in fixture.requests)
    hidden_count = 0

    def change_case(kind):
        fixture.config_responses.clear()
        set_case(fixture, kind)
        fixture.changed('device')

    def failure(status, value):
        fixture.config_responses[path] = (status, value, 0)
        fixture.changed('device')

    def legacy():
        data = asyncio.run(fixture.ops.api_device_config())
        data['requested'].pop('revision', None)
        for key in ('revision', 'revision_at', 'runner_state', 'runner_state_observed_at', 'restart_needed'):
            data['applied'].pop(key, None)
        data['applied']['runner'].pop('config_rev', None)
        failure(200, data)

    step('home reads configuration for next-action guidance', "check(state().connected,'home');check(config().status==='ready','home configuration'); location.hash='chain';", delay=1200)
    step('choose detailed list before opening saved configuration', "check(document.querySelector('[data-layer-view=blocks]').getAttribute('aria-pressed')==='true','default blocks'); document.querySelector('[data-layer-view=list]').click();")
    step('chain links to configuration screen', "document.querySelector('#main [href=\"#configuration\"]').click();")
    step('actual API identifies old runner despite in_sync true', ("check(config().status==='ready','ready'); check(config().value.runner.revision==='previous-start','old runner'); check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'difference'); check(document.querySelectorAll('.config-stages>section').length===3,'three records');"), screenshot='configuration-old-start.png', before=lambda: results.append({'name':'backend in_sync true does not cover runner configuration','ok':asyncio.run(fixture.ops.api_device_config())['in_sync'] is True}))
    step('open identifiers and removed layer candidate', ("document.querySelector('#config-identifiers summary').click(); document.querySelector('[data-id=thermal_check]').click(); check(document.querySelector('.config-candidate').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'removed layer'); document.querySelector('.config-history').scrollIntoView({block:'start'});"), screenshot='configuration-restore-preview.png')
    step('refresh preserves selected candidate and expanded details', "EfantasDesktop.provider.refresh();")
    step('record selection survives refreshed actual history', ("check(config().selected==='thermal_check','selection'); check(document.querySelector('#config-identifiers').open,'details'); check(document.querySelector('.config-history').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'candidate only');"))
    step('actual matching three configurations have explicit observations', ("check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'equal'); check(document.querySelector('.config-observation').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'observed'); check(document.querySelector('#config-identifiers').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'generation'); document.querySelector('.config-summary').scrollIntoView({block:'start'});"), delay=1200, before=lambda: change_case('same'), screenshot='configuration-same.png')
    def device_error():
        fixture.ops.DEV['error'] = 'synthetic device read failure'
        fixture.changed('device')
    step('cached configuration success never hides failed device refresh', ("check(config().status==='ready','config returned'); check(config().deviceStatus==='unavailable','device failed'); check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'no live claim');"), delay=1200, before=device_error)
    step('no fresh observation stays unknown even with equal revisions and false restart flag', ("check(config().value.runner.state==='unknown','unknown'); check(config().value.runner.restart===false,'backend false'); check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'unknown heading');"), delay=1200, before=lambda: change_case('unknown'))
    step('device storage mismatch recommends checking transfer before restart', ("check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'transfer'); check(config().value.device.synced===false,'actual mismatch');"), delay=1200, before=lambda: change_case('not_sent'), screenshot='configuration-not-sent.png')
    step('observed stopped runner does not use its start record as live execution', ("check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'stopped');"), delay=1200, before=lambda: change_case('stopped'))
    step('missing remote manifest is unknown not a successful sync', ("check(!config().value.device.revision,'missing'); check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + "),'unknown');"), delay=1200, before=lambda: change_case('missing_device'))
    step('different query stays independent of equal configuration revisions', ("check(config().value.runner.query==='previous-query','other query'); check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'query mismatch');"), delay=1200, before=lambda: change_case('other_query'))
    step('legacy API leaves missing identifiers and observation explicit', "check(!config().value.requested.revision,'absent revision'); check(config().value.runner.state==='unknown','legacy unknown');", delay=1200, before=legacy)
    step('unsupported endpoint preserves historical data and base connection', ("check(config().status==='unsupported','unsupported'); check(state().connected,'base'); check(document.querySelector('.config-receipt, [data-key=config-receipt]').textContent.includes(" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "),'history'); check(document.querySelector('.config-summary').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'stale heading');"), delay=1200, before=lambda: failure(404,{}))
    step('malformed base response differs from empty history', "check(config().status==='invalid','invalid'); check(config().value.history.items.length===2,'last history');", delay=1200, before=lambda: failure(200,{'requested':{},'applied':{}}))
    step('access refusal is explicit', "check(config().status==='denied','denied');", delay=1200, before=lambda: failure(403,{}))
    step('actual API recovers', "check(config().status==='ready','recovered');", delay=1200, before=lambda: change_case('same'))

    def disconnect():
        fixture.bad_response = True
        fixture.changed('state')
    step('base disconnection suppresses live interpretation of optional success', ("check(!state().connected,'offline'); check(document.querySelector('.config-observation').textContent.includes(" + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + "),'past');"), delay=1200, before=disconnect)

    def recover():
        fixture.bad_response = False
        fixture.changed('state')
    step('configuration fits narrow desktop and reconnects', "check(state().connected,'recovered'); check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow'); document.querySelector('.config-summary').scrollIntoView({block:'start'});", delay=1200, before=lambda: (recover(), window.resize(760,650)), screenshot='configuration-small.png')
    step('leave configuration and home views', "location.hash='results';")

    def remember_hidden():
        nonlocal hidden_count
        hidden_count = count()
        fixture.changed('device')
    step('hidden view receives no configuration refresh', "check(state().connected,'results remain connected');", delay=1200, before=remember_hidden)
    step('return to configuration', "location.hash='configuration';", before=lambda: results.append({'name':'configuration GET count stable while hidden','ok':count()==hidden_count}))

    def clear_history():
        man = fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
        man['history'] = []
        fixture.ops.R.save_manifest(man)
        fixture.changed('device')
    step('empty actual history clears old selection and preview', ("check(config().status==='ready','ready'); check(config().selected===null,'cleared'); check(document.querySelector('.config-history').textContent.includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'empty'); check(!document.querySelector('.config-candidate'),'no stale preview');"), delay=1200, before=clear_history)

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'all API requests are GET', 'ok': all(m == 'GET' for m, _ in fixture.requests)})
        window.close()
        fixture.stop()
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(r['ok'] for r in results), 'checks': results, 'requests': fixture.requests}
        (out / 'configuration-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const config=()=>EfantasDesktop.configuration.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message,task:state().task,configuration:config()}}})())"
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
    QTimer.singleShot(60000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
