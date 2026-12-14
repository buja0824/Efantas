"""Native capability check, adapter and extended card views through actual API handlers."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'capability_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from capability_fixture import set_case
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('efantas_preview', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-capability-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_capability()
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    steps, results = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    def change_case(kind):
        set_case(fixture, kind)
        fixture.changed('state')

    def cap_value(value):
        with fixture.ops._lock:
            fixture.ops.STATE['search']['capability'] = value
        fixture.changed('state')

    def legacy_cards(enabled):
        fixture.model_responses.clear()
        if enabled:
            value = asyncio.run(fixture.ops.api_device())
            for card in value['cards']:
                for key in ('adapter', 'targets', 'known_limits'):
                    card.pop(key, None)
            fixture.model_responses['/api/device'] = (200, value, 0)
        fixture.changed('device')

    step('home connects without device reads; open current query', "check(state().connected,'connected'); location.hash='search';", before=lambda: results.append({'name': 'no device GET on startup', 'ok': not any(p == '/api/device' for _, p in fixture.requests)}))
    step('actual capability check shows limitation, effect and synthetic measured evidence together', ("check(state().task.capability.status==='ready','ready'); check(state().task.capability.value.verdict==='degraded','degraded'); const c=document.querySelector('.capability-panel'); for(const t of ['55%'," + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ",'20'," + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "])check(c.textContent.includes(t),t); check(state().task.status==='running','status not rewritten'); c.scrollIntoView({block:'start'});"), screenshot='capability-limited.png')
    step('open configured chain from capability notice', "document.querySelector('.capability-panel [href=\"#chain\"]').click();")
    step('select detailed chain list from the default block view', "check(document.querySelector('[data-layer-view=blocks]').getAttribute('aria-pressed')==='true','default blocks'); document.querySelector('[data-layer-view=list]').click();")
    step('actual adapter table and missing requirement shown without claiming execution', ("check(models().status==='ready','models ready'); check(['rtdetr','clip'].every(id=>models().value.adapters.supported.some(a=>a.id===id)),'actual catalog'); const a=models().value.adapters.layers; check(a.find(a=>a.name==='detector').unsupported===null,'no missing metadata'); check(a.find(a=>a.name==='attribute_matcher').unsupported.includes('engine'),'actual missing engine'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'meaning'); document.querySelector('[data-key=layer-attribute_matcher]').scrollIntoView({block:'start'});"), screenshot='adapter-requirements.png')
    step('open model library', "location.hash='models'; EfantasDesktop.models.select(models().value.cards.find(c=>c.id==='hf:sample/leaf-detector').id);")
    step('actual card API returns adapter, target mapping and recorded limits', ("const c=models().value.cards.find(c=>c.id==='hf:sample/leaf-detector'); check(c.extensions.adapter==='rtdetr','adapter'); check(c.extensions.targets[0].id==='leaf','target'); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'limit'); document.querySelector('.model-extensions').scrollIntoView({block:'start'});"), screenshot='model-extensions.png')
    step('legacy card response clears extensions and shows missing information', ("check(!models().value.cards.find(c=>c.id==='hf:sample/leaf-detector').extensions.adapterKnown,'legacy absent'); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'absence');"), delay=1200, before=lambda: legacy_cards(True), screenshot='model-extension-absent.png')
    step('explicit null and empty limits differ from missing fields', ("EfantasDesktop.models.select(models().value.cards.find(c=>c.id==='hf:sample/leaf-attributes').id); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'null targets'); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'empty limits'); EfantasDesktop.models.select(models().value.cards.find(c=>c.family==='experimental').id); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'null adapter');"), delay=1200, before=lambda: legacy_cards(False))
    step('actual API extensions stay bound to selected card before returning to search', "check(models().value.cards.find(c=>c.family==='experimental').extensions.adapterKnown,'explicit null is present'); location.hash='search';")
    step('actual cannot judgment preserves current running state and explains missing target', ("check(state().task.capability.value.verdict==='cannot','cannot'); check(state().task.status==='running','running unchanged'); check(document.querySelector('.capability-panel').textContent.includes('forklift'),'target'); check(document.querySelector('.capability-panel').textContent.includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + "),'effect'); document.querySelector('.capability-panel').scrollIntoView({block:'start'});"), delay=1200, before=lambda: change_case('cannot'), screenshot='capability-cannot.png')
    step('different query judgment is suppressed rather than shown on current request', ("check(state().task.capability.status==='mismatch','mismatch'); check(!document.querySelector('.capability-verdict'),'no old verdict'); check(document.querySelector('.capability-panel').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'reason');"), delay=1200, before=lambda: cap_value({'query_id': 'old', 'verdict': 'cannot', 'tags': []}))
    step('malformed optional judgment leaves base connection healthy', "check(state().connected,'connected'); check(state().task.capability.status==='invalid','invalid'); check(!document.querySelector('.capability-verdict'),'no guessed verdict');", delay=1200, before=lambda: cap_value({'query_id': 'fixture-search', 'verdict': 'cannot', 'tags': 'wrong'}))
    step('null judgment is unavailable, not failure', ("check(state().task.capability.status==='unavailable','unavailable'); check(document.querySelector('.capability-panel').textContent.includes(" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "),'honest absence');"), delay=1200, before=lambda: cap_value(None))

    def new_query():
        with fixture.ops._lock:
            fixture.ops.STATE['search'].update({'query_id': 'new-query', 'request': _KO['text_014']})
            fixture.ops.STATE['search'].pop('capability', None)
        fixture.changed('state')
    step('new query with no capability never inherits previous judgment', "check(state().task.id==='new-query','new query'); check(state().task.capability.status==='absent','absent'); check(!document.querySelector('.capability-verdict'),'cleared');", delay=1200, before=new_query)
    step('capability check recovers bound to the new query', "check(state().task.capability.value.queryId==='new-query','bound'); check(document.querySelector('.capability-tags'),'tags');", delay=1200, before=lambda: change_case('limited'))

    def broken_home():
        fixture.bad_response = True
        fixture.changed('state')
    step('disconnection labels historical judgment', ("check(!state().connected,'offline'); check(document.querySelector('.capability-panel').textContent.includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'stale');"), delay=1200, before=broken_home)

    def stopped():
        fixture.bad_response = False
        fixture.ops.STATE['search']['status'] = 'stopped'
        fixture.changed('state')
    step('stopped query keeps saved limitations without describing an active execution', ("check(state().connected,'reconnected'); check(document.querySelector('.capability-panel').textContent.includes(" + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + "),'stopped');"), delay=1200, before=stopped)
    step('small desktop keeps capability content in viewport', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'width'); document.querySelector('.capability-panel').scrollIntoView({block:'start'});", before=lambda: window.resize(760, 650), screenshot='capability-small.png')
    step('ok with no limitations hides the notice', "check(state().task.capability.value.verdict==='ok','ok'); check(!document.querySelector('.capability-panel'),'no positive banner');", delay=1200, before=lambda: cap_value({'query_id': 'new-query', 'verdict': 'ok', 'tags': []}))

    def empty():
        fixture.ops.STATE['search'] = None
        fixture.changed('state')
    step('no query clears capability together with current search', "check(state().task===null,'idle'); check(!document.querySelector('.capability-panel'),'no old judgment');", delay=1200, before=empty)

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
        report = {'passed': all(r['ok'] for r in results), 'checks': results, 'requests': fixture.requests,
                  'card_extensions': 'Actual API over temporary cards; legacy field absence simulated separately.'}
        (out / 'capability-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const models=()=>EfantasDesktop.models.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message,task:state().task,models:models()}}})())"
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
