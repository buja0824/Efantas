"""Desktop promotion review against the actual API with synthetic records."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'promotion_ui_smoke.json').read_text(encoding='utf-8'))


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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-promotion-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    from promotion_fixture import seed_promotion, CARD_ID
    seed_promotion(fixture)
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    results, steps = [], []
    finished = started = False
    hidden_count = 0
    path = '/api/promotion/' + CARD_ID
    count = lambda: sum(route.startswith('/api/promotion/') for _, route in fixture.requests)

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('home starts with no promotion reads', "check(EfantasDesktop.provider.snapshot().connected,'home'); check(!EfantasDesktop.promotion.snapshot().opened,'closed'); location.hash='models';", before=lambda: results.append({'name':'no promotion GET at startup','ok':count()==0}))
    step('selecting a model does not load its review automatically', "EfantasDesktop.models.select('hf:sample/leaf-attributes');", before=lambda:results.append({'name':'no promotion GET while library is unopened','ok':count()==0}))
    step('open selected card review', "document.querySelector('[data-action=promotion-open]').click();")
    step('actual GET exposes declarations and recorded evidence separately', ("check(review().status==='ready','ready'); check(review().value.cardId==='hf:sample/leaf-attributes','card'); for(const text of [" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ",'sample-report-day'," + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "]) check(document.querySelector('.promotion-review').textContent.includes(text),text); check(!document.querySelector('[data-action=promote]'),'no approval POST control'); document.querySelector('.promotion-review').scrollIntoView();"), screenshot='promotion-review.png')
    step('review survives model refresh and preserves search focus', "const q=document.querySelector('#model-query'); q.focus(); q.value='sample/'; q.dispatchEvent(new Event('input',{bubbles:true})); q.setSelectionRange(3,3); window.reviewQuery=q; EfantasDesktop.provider.refresh();")

    def update_record():
        card=fixture.ops.R.load(CARD_ID)
        card['promotion']['profile']['version']='2'
        fixture.ops.R.save(card)
        fixture.changed('device')
    step('updated revision is shown while search focus and selected model survive', ("check(review().changed,'changed'); check(review().value.profile.value.version==='2','new profile'); check(window.reviewQuery===document.querySelector('#model-query'),'same input'); check(document.activeElement===window.reviewQuery,'focus'); check(window.reviewQuery.selectionStart===3,'cursor'); check(document.querySelector('.promotion-review').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'notice');"), delay=1300,before=update_record)

    def failure(status,value):
        fixture.promotion_responses[path]=(status,value,0)
        fixture.changed('device')
    step('404 keeps old review marked stale and does not break home', ("check(review().status==='unavailable','404 ambiguity'); check(document.querySelector('.promotion-review').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'stale'); check(EfantasDesktop.provider.snapshot().connected,'home still connected');"),delay=1300,before=lambda:failure(404,{}))
    step('wrong-card response is invalid and cannot replace the selected review', "check(review().status==='invalid','wrong identity'); check(review().value.cardId==='hf:sample/leaf-attributes','old selected identity');",delay=1300,before=lambda:failure(200,{'card_id':'hf:wrong'}))
    step('permission denial is distinct', "check(review().status==='denied','denied');",delay=1300,before=lambda:failure(403,{}))

    def recover():
        fixture.promotion_responses.clear()
        fixture.changed('device')
    step('recovery restores fresh data; narrow window fits', "check(review().status==='ready','recovered'); check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow'); document.querySelector('.promotion-review').scrollIntoView();",delay=1300,before=lambda:(recover(),window.resize(760,650)),screenshot='promotion-small.png')
    step('card switch clears previous review', "EfantasDesktop.models.select('local_training:sample/thermal-map'); check(review().value===null,'clear'); check(!document.querySelector('.promotion-review'),'closed for new card'); document.querySelector('[data-action=promotion-open]').click();")
    step('unmeasured card shows absence, never copies previous evidence', ("check(review().status==='ready','new card ready'); check(review().value.g1.status==='none','missing offline evaluation'); check(!document.querySelector('.promotion-review').textContent.includes('sample-report-day'),'no leaked evidence'); check(document.querySelector('.promotion-review').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'empty record'); location.hash='home';"))

    def remember_hidden():
        nonlocal hidden_count
        hidden_count=count()
        fixture.changed('device')
    step('hidden review does not poll on refresh', "check(EfantasDesktop.provider.snapshot().connected,'home');",delay=1300,before=remember_hidden)
    step('re-entering re-reads the same open card', "location.hash='models';",before=lambda:results.append({'name':'promotion GET count unchanged while hidden','ok':count()==hidden_count}))
    step('close review', "check(review().status==='ready','reentered'); document.querySelector('[data-action=promotion-close]').click();",screenshot='promotion-closed.png')
    step('closed review stays idle during SSE refresh', "check(!review().opened,'closed');",delay=1300,before=remember_hidden)
    step('closed review content remains hidden', "check(!document.querySelector('.promotion-review'),'no review');",before=lambda:results.append({'name':'promotion GET count unchanged while closed','ok':count()==hidden_count}))

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'all requests are GET', 'ok': all(method == 'GET' for method, _ in fixture.requests)})
        requests = list(window.api_client.requests)
        window.close()
        try:
            fixture.stop()
        except Exception as error:
            results.append({'name': 'fixture shutdown', 'ok': False, 'error': str(error)})
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': requests}
        (out / 'promotion-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const review=()=>EfantasDesktop.promotion.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
