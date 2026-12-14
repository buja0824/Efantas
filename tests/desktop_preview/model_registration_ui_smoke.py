"""Local registration drafts in Qt against disposable, GET-only server fixtures."""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_registration_ui_smoke.json').read_text(encoding='utf-8'))


from qt_test_isolation import korean_profile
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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-registration-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_models()
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    results, steps = [], []
    finished = started = False
    catalog_ids = None

    def step(name, js, delay=800, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('read-only connection opens the library', "check(EfantasDesktop.provider.snapshot().connected,'connected'); location.hash='models';")
    step('draft entry is separate from the received catalog', "check(EfantasDesktop.models.snapshot().status==='ready','catalog'); const ids=EfantasDesktop.models.snapshot().value.cards.map(c=>c.id).sort(); check(ids.includes('hf:sample/leaf-detector'),'seeded fixture card'); check(document.querySelectorAll('.model-card').length===ids.length,'catalog matches rendered cards'); click('registration-open'); check(document.querySelector('#registration-title'),'editor'); check(document.activeElement.id==='registration-source','focus');")
    step('new model and domain text are accepted without a matching adapter', ("edit('name','sample/spectral-model'); edit('family','spectral-v9'); edit('task','plant-temperature'); edit('note'," + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + '); check(panel().includes(' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'unknown family'); click('registration-save'); check(!draft().dirty && draft().hasSaved,'saved'); check(panel().includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'local only'); check(sameCatalog(),'no fake card'); document.querySelector('.model-registration').scrollIntoView();"), screenshot='registration-draft.png')
    step('catalog refresh preserves focused input, cursor and unsaved edits', ("const input=document.querySelector('#registration-note'); input.focus(); edit('note'," + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '); input.setSelectionRange(3,3); window.registrationInput=input; EfantasDesktop.provider.refresh();'))
    step('focus and draft survive refreshed catalog', ("check(window.registrationInput===document.querySelector('#registration-note'),'node'); check(document.activeElement===window.registrationInput,'focus'); check(window.registrationInput.selectionStart===3,'cursor'); check(draft().draft.note===" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + " && draft().dirty,'unsaved edit'); click('registration-restore'); check(document.querySelector('#registration-note').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'restored DOM');"))
    step('Korean composition is retained until composition ends', ("const input=document.querySelector('#registration-note'); input.focus(); input.value=" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "; input.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true})); check(draft().draft.note===" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ",'composition stored'); input.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true})); check(document.activeElement===input && input.value===" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ",'composition node'); click('registration-save');"))
    step('reload restores saved content in the same server workspace', "check(EfantasDesktop.provider.snapshot().connected,'connected again'); if(location.hash!=='#models') location.hash='models';", delay=1800, before=lambda: window.view.reload())
    step('reopened draft contains durable fields and same catalog', ("click('registration-open'); check(document.querySelector('#registration-family').value==='spectral-v9','family restored'); check(document.querySelector('#registration-note').value===" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ",'note restored'); check(sameCatalog(),'catalog unchanged'); edit('family','rtdetr'); check(panel().includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'no support verdict');"))
    step('aux adapter is described as a component, and duplicate card remains separate', ("edit('adapter','cosine_head'); check(panel().includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'aux'); edit('name','sample/leaf-detector'); check(panel().includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'existing card'); click('registration-existing', '.registration-assessment'); check(EfantasDesktop.models.snapshot().selected==='hf:sample/leaf-detector','existing selected'); check(!draft().open,'draft folded'); check(document.querySelector('.model-detail').getBoundingClientRect().top<window.innerHeight,'detail visible');"))

    def unavailable():
        fixture.model_responses['/api/device'] = (404, {}, 0)
        fixture.changed('device')
    step('stale catalog is not shown as current adapter support; drafts still save', ("click('registration-open'); check(EfantasDesktop.models.snapshot().status==='unsupported','unavailable'); check(panel().includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'unknown support'); check(panel().includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'stale duplicate'); click('registration-save'); check(!draft().error,'local save works');"), delay=1400, before=unavailable)

    def recover():
        fixture.model_responses.clear()
        fixture.changed('device')
    step('source fields retain location notes and partial draft can be saved', ("check(EfantasDesktop.models.snapshot().status==='ready','recovered'); edit('source','local_training'); edit('source_ref','/server/training/model.pt'); edit('name',''); check(panel().includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + "),'incomplete'); edit('source','ngc'); check(panel().includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'source label'); check(document.querySelector('#registration-source_ref').value==='/server/training/model.pt','memo retained'); click('registration-save');"), delay=1400, before=recover)
    step('collapse and navigation preserve in-memory edits', ("edit('note'," + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "); EfantasDesktop.workspace.select('developer'); check(draft().draft.note===" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + ",'role keeps draft'); click('registration-close'); location.hash='home';"))
    step('return to library', "location.hash='models';")
    step('continue draft without server mutation', ("click('registration-open'); check(document.querySelector('#registration-note').value===" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + ",'unsaved retained'); edit('source','hf'); edit('name','missing-owner'); check(panel().includes(" + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + "),'HF hint'); edit('note','</textarea><img src=x onerror=alert(1)>'); check(!document.querySelector('.model-registration img'),'escaped note');"))
    step('small window fits the preparation fields', "document.querySelector('.model-registration').scrollIntoView(); check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow');", before=lambda: window.resize(760, 650), screenshot='registration-small.png')
    step('small window save action stays reachable and storage failure is visible', ("document.querySelector('[data-action=registration-save]').scrollIntoView({block:'center'}); const saved=EfantasPlatform.preferences.setStored; EfantasPlatform.preferences.setStored=()=>{throw Error('quota')}; click('registration-save'); check(draft().error && draft().dirty,'save failure'); check(panel().includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'honest error'); EfantasPlatform.preferences.setStored=saved;"), screenshot='registration-save-error.png')
    step('retry saves the same fields', "click('registration-save'); check(!draft().error && !draft().dirty,'retry'); check(sameCatalog(),'received catalog unchanged');")

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name':'harness', 'ok':False, 'error':str(error)})
        results.append({'name':'no renderer console errors', 'ok':not window.page.console_errors, 'errors':window.page.console_errors})
        results.append({'name':'all server requests are GET', 'ok':all(method == 'GET' for method, _ in fixture.requests)})
        window.close()
        fixture.stop()
        results.append({'name':'no external socket, process or model call', 'ok':not fixture.blocked, 'blocked':fixture.blocked})
        report = {'passed':all(item['ok'] for item in results), 'checks':results, 'requests':fixture.requests}
        (out / 'model-registration-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
              const expectedCatalogIds=""" + json.dumps(catalog_ids) + """;
              const check=(ok,msg)=>{if(!ok)throw Error(msg)};
              const draft=()=>EfantasDesktop.registration.snapshot();
              const panel=()=>document.querySelector('.model-registration').textContent;
              const sameCatalog=()=>{const ids=expectedCatalogIds; return Array.isArray(ids)&&JSON.stringify(EfantasDesktop.models.snapshot().value.cards.map(c=>c.id).sort())===JSON.stringify(ids)&&JSON.stringify([...document.querySelectorAll('.model-card')].map(c=>c.dataset.id).sort())===JSON.stringify(ids);};
              const click=(action,scope='')=>document.querySelector(scope+' [data-action="'+action+'"]').click();
              const edit=(field,value)=>{const input=document.querySelector('#registration-'+field); input.value=value; input.dispatchEvent(new Event(input.tagName==='SELECT'?'change':'input',{bubbles:true}));};
              try {""" + js + ";return {ok:true,catalog:EfantasDesktop.models.snapshot().value?.cards?.map(c=>c.id).sort()}}catch(e){return {ok:false,error:e.message}}})())"
            def done(value):
                nonlocal catalog_ids
                result = json.loads(value) if value else {'ok':False, 'error':'no renderer result'}
                if result.get('ok') and catalog_ids is None and result.get('catalog'):
                    catalog_ids = result['catalog']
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
