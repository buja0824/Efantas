"""Registration preparation in Qt with the real API and synthetic HF metadata."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_registration_prepare_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT
from registration_fixture import seed_registration

spec = importlib.util.spec_from_file_location('efantas_preview', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-registration-prepare-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_models()
    seed_registration(fixture)
    fixture.start()
    # The server registers its shipped catalog cards while it starts. From the
    # moment the app connects, preparing must not add or change any card.
    before_cards = {p.name: p.read_bytes() for p in fixture.ops.R.CARDS_DIR.glob('*.json')}
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    results, steps = [], []
    finished = started = False

    def step(name, js, delay=800, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('server workspace opens library without fetching model sources', "check(EfantasDesktop.provider.snapshot().connected,'connected'); location.hash='models';")
    step('prepare sends only an explicit user request and suppresses double click', ("click('registration-open'); edit('name','sample/source-model'); edit('family','declared-family'); edit('license','apache-2.0'); edit('note'," + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "); click('registration-prepare'); click('registration-prepare'); check(draft().preparation.status==='loading','loading'); check(document.querySelector('[data-action=registration-prepare]').disabled,'double click disabled');"))
    step('actual API source values, conflicts and local draft are kept distinct', ("const p=draft().preparation; check(p.status==='ready',JSON.stringify(p)); check(p.result.candidate.family==='rtdetr','source wins'); check(p.result.conflicts.length===2,'conflicts'); check(draft().draft.family==='declared-family','typed input kept'); check(!draft().hasSaved,'no automatic draft save'); const cards=EfantasDesktop.models.snapshot().value.cards; check(cards.length===" + str(len(before_cards)) + " && document.querySelectorAll('.model-card').length===cards.length && !cards.some(c=>c.id==='hf:sample/source-model'),'no registration'); check(panel().includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ') && panel().includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'comparison'); document.querySelector('.registration-server').scrollIntoView();"), screenshot='registration-server-values.png')
    step('new family and missing adapter are explained without blocking preparation', "edit('name','sample/new-family'); edit('family','spectral-v9'); edit('task','thermal-segmentation'); check(draft().preparation.result===null,'old result removed'); click('registration-prepare');")
    step('unsupported adapter remains visible with server limits', ("const p=draft().preparation; check(p.status==='ready',JSON.stringify(p)); check(p.result.candidate.family==='spectral-v9' && p.result.candidate.adapter===null,'unknown adapter'); check(panel().includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ') && panel().includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'missing fields');"))
    step('existing card is recognized by the server', "edit('name','sample/leaf-detector'); click('registration-prepare');")
    step('existing card is not presented as a new registration', ("check(draft().preparation.result.exists,'existing'); check(panel().includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'existing notice'); click('registration-save');"))
    step('local training and NGC stay draft-only', "edit('source','local_training'); edit('source_ref','/private/model.pt'); check(document.querySelector('[data-action=registration-prepare]').disabled,'local disabled'); edit('source','ngc'); check(document.querySelector('[data-action=registration-prepare]').disabled,'NGC disabled'); edit('source','hf'); click('registration-prepare');")
    step('hidden non-HF memo is not sent as a revision', "check(draft().preparation.status==='ready','ready'); check(draft().draft.source_ref==='/private/model.pt','memo remains local');")

    for status, value, name in ((501, {'error':'sample source unavailable'}, 'sample unavailable'),
                                 (404, {'error':'missing route'}, 'old server unsupported'),
                                 (502, {'error':'synthetic upstream failure'}, 'source lookup failed'),
                                 (200, {'ok':True}, 'malformed successful reply')):
        def override(status=status, value=value):
            fixture.registration_response = (status, value, 0)
        step(name + ' request', "click('registration-prepare');", before=override, delay=100)
        step(name + ' is an error and does not erase inputs', "check(draft().preparation.status==='error','error'); check(draft().preparation.result===null,'no stale result'); check(draft().draft.name==='sample/leaf-detector','name retained');", delay=500)

    def slow():
        fixture.registration_response = (200, {'ok':True}, 1.5)
    step('begin a slow lookup', "edit('name','sample/slow'); click('registration-prepare');", before=slow, delay=100)
    step('slow request reaches the temporary server', "check(draft().preparation.status==='loading','old request pending');", delay=400)
    def recover():
        fixture.registration_response = None
    step('editing during lookup allows a new lookup', "check(draft().preparation.status==='loading','old request pending'); edit('name','sample/latest'); check(draft().preparation.result===null,'invalidated'); click('registration-prepare');", before=recover, delay=100)
    step('late response cannot replace current result', "check(draft().preparation.status==='ready',JSON.stringify(draft().preparation)); check(draft().preparation.result.card_id==='hf:sample/latest','latest only');", delay=1700)
    step('small window keeps final values and action reachable', "document.querySelector('.registration-server').scrollIntoView(); check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow');", before=lambda: window.resize(760,650), screenshot='registration-server-small.png')
    def disconnected():
        fixture.bad_response = True
        window.api_client.refresh()
    step('connection loss invalidates the previous result', "check(!EfantasDesktop.provider.snapshot().connected,'offline'); check(draft().preparation.result===null,'stale result removed'); check(document.querySelector('[data-action=registration-prepare]').disabled,'offline disabled');", before=disconnected, delay=900)
    def reconnected():
        fixture.bad_response = False
        window.api_client.refresh()
    step('connection recovery never automatically repeats source lookup', "check(EfantasDesktop.provider.snapshot().connected,'online'); check(draft().preparation.status==='idle','explicit retry required'); click('registration-save');", before=reconnected, delay=900)
    step('reload starts with saved draft and no old preparation', "location.hash='models';", before=lambda: window.view.reload(), delay=1300)
    step('restored draft can prepare again', "click('registration-open'); check(draft().draft.name==='sample/latest','saved draft restored'); check(draft().preparation.result===null,'result not persisted'); click('registration-prepare');")
    step('new host bridge returns fresh preparation after reload', "check(draft().preparation.status==='ready',JSON.stringify(draft().preparation)); check(draft().preparation.result.card_id==='hf:sample/latest','restored client');")

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name':'harness', 'ok':False, 'error':str(error)})
        results.append({'name':'no renderer console errors', 'ok':not window.page.console_errors, 'errors':window.page.console_errors})
        results.append({'name':'only GET and registration prepare POST were requested', 'ok':all(method == 'GET' or (method, path) == ('POST', '/api/models/registration/prepare') for method, path in fixture.requests)})
        results.append({'name':'card files unchanged', 'ok':before_cards == {p.name:p.read_bytes() for p in fixture.ops.R.CARDS_DIR.glob('*.json')}})
        results.append({'name':'source lookup is explicit, same-server and has no inherited location memo', 'ok':len(fixture.registration_sources)==6 and all(source=='hf' and ref is None for source, name, ref in fixture.registration_sources), 'calls':fixture.registration_sources})
        window.close()
        fixture.stop()
        results.append({'name':'no external socket, process or model call', 'ok':not fixture.blocked, 'blocked':fixture.blocked})
        report = {'passed':all(item['ok'] for item in results), 'checks':results, 'requests':fixture.requests}
        (out / 'model-registration-prepare-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'passed':report['passed'], 'checks':len(results), 'failures':[item for item in results if not item['ok']], 'output':str(out)}, ensure_ascii=False), flush=True)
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
            source = """JSON.stringify((()=>{
              const check=(ok,msg)=>{if(!ok)throw Error(msg)};
              const draft=()=>EfantasDesktop.registration.snapshot();
              const panel=()=>document.querySelector('.model-registration').textContent;
              const click=(action,scope='')=>document.querySelector(scope+' [data-action="'+action+'"]').click();
              const edit=(field,value)=>{const input=document.querySelector('#registration-'+field); input.value=value; input.dispatchEvent(new Event(input.tagName==='SELECT'?'change':'input',{bubbles:true}));};
              try {""" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(value):
                result = json.loads(value) if value else {'ok':False, 'error':'no renderer result'}
                results.append({'name':name, **result})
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
