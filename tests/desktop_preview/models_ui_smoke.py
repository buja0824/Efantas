"""Desktop library/chain against actual ops GET handlers and a disposable registry."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'models_ui_smoke.json').read_text(encoding='utf-8'))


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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-models-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_models()
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    # This synthetic library smoke must not launch host GPU probes.
    window.compatibility_client.close()
    results, steps = [], []
    finished = started = False
    hidden_count = 0
    path = '/api/device'
    count = lambda: sum(route == path for _, route in fixture.requests)

    def step(name, js, delay=1000, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('home configuration lookup does not activate the library; navigate to library', "check(EfantasDesktop.provider.snapshot().connected,'home'); document.querySelector('[href=\"#models\"]').click();", before=lambda: results.append({'name': 'library polling stays off on home; configuration has its own device lookup', 'ok': not window.api_client.models_watched}))
    step('real registry retains the three fixture cards alongside shipped catalog cards and two layers', "check(models().status==='ready','device ready'); check(['hf:sample/leaf-detector','hf:sample/leaf-attributes','local_training:sample/thermal-map'].every(id=>models().value.cards.some(c=>c.id===id)),'cards'); check(models().value.layers.length===2,'layers'); check(document.querySelectorAll('.model-card').length===models().value.cards.length,'rendered cards'); document.querySelector('[data-id=\"hf:sample/leaf-detector\"]').click();")
    step('card selection opens metadata and its configured role without a mutation', ("check(models().selected==='hf:sample/leaf-detector','selected'); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'compatibility'); check(document.querySelector('.model-detail').textContent.includes('leaf_detector'),'membership'); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'no liveness claim');"), screenshot='models-library.png')
    step('unknown model family is listed with its own purpose', ('document.querySelector(\'[data-id="local_training:sample/thermal-map"]\').click(); check(document.querySelector(\'.model-detail\').textContent.includes(\'thermal-segmentation\'),\'custom purpose\'); check(document.querySelector(\'.model-detail\').textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'unconfigured'); check(document.querySelector('.model-detail').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'failed record');"))
    step('refresh while typing preserves cursor, selection and input node', "const q=document.querySelector('#model-query'); q.focus(); q.value='sample/'; q.dispatchEvent(new Event('input',{bubbles:true})); q.setSelectionRange(3,3); window.modelInput=q; EfantasDesktop.provider.refresh();")
    step('typed search survives updated device snapshot', "check(window.modelInput===document.querySelector('#model-query'),'input retained'); check(document.activeElement===window.modelInput,'focus'); check(window.modelInput.selectionStart===3,'cursor'); check(models().query==='sample/','query'); check(models().selected==='local_training:sample/thermal-map','selection'); document.querySelector('[href=\"#chain\"]').click();")
    step('open the detailed chain list from the default block view', "check(document.querySelector('[data-layer-view=blocks]').getAttribute('aria-pressed')==='true','default blocks'); document.querySelector('[data-layer-view=list]').click();")
    step('chain shows ordered stages and configured off; manifest match is not execution', ("check(document.querySelectorAll('.chain-layer').length===2,'two stages'); check(document.querySelector('.chain-layer h2').textContent==='leaf_detector','first stage'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'off'); check(document.querySelector('[data-key=chain-sync]').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'stored match'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ")&&document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'execution is checked separately');"), screenshot='models-chain.png')

    def change_configuration():
        manifest = fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)
        manifest['chain'].reverse()
        manifest['layers']['leaf_matcher']['enabled'] = True
        fixture.ops.R.save_manifest(manifest)
        fixture.ops.JOB.update({'running': True, 'kind': 'sample', 'title': _KO['text_009']})
        fixture.changed('device')
    step('SSE updates order, enabled state and job while detecting remote configuration mismatch', ("check(models().value.layers[0].name==='leaf_matcher','server order'); check(models().value.layers[0].enabled,'on'); check(document.querySelector('.chain-layer h2').textContent==='leaf_matcher','rendered order'); check(document.querySelector('[data-key=chain-sync]').textContent.includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'mismatch'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'job');"), delay=1300, before=change_configuration, screenshot='models-chain-changed.png')
    step('chain card link navigates to the matching library detail', "document.querySelector('.chain-layer [data-action=model-open]').click();")
    step('library link keeps its card selected', "check(location.hash==='#models','route'); check(models().selected==='hf:sample/leaf-attributes','matching card');", screenshot='models-selected-from-chain.png')

    def failure(status, value):
        fixture.model_responses[path] = (status, value, 0)
        fixture.changed('device')
    step('optional unsupported API preserves last data without breaking home', ("check(models().status==='unsupported','unsupported'); check(['hf:sample/leaf-detector','hf:sample/leaf-attributes','local_training:sample/thermal-map'].every(id=>models().value.cards.some(c=>c.id===id)),'preserved'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + "),'stale'); check(EfantasDesktop.provider.snapshot().connected,'home connected');"), delay=1300, before=lambda: failure(404, {}), screenshot='models-unavailable.png')
    step('malformed data stays distinct and preserves last valid cards', "check(models().status==='invalid','invalid'); check(['hf:sample/leaf-detector','hf:sample/leaf-attributes','local_training:sample/thermal-map'].every(id=>models().value.cards.some(c=>c.id===id)),'preserved');", delay=1300, before=lambda: failure(200, {'cards': [], 'chain': 'broken'}))
    step('access refusal has its own status', ("check(models().status==='denied','denied'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'access refusal');"), delay=1300, before=lambda: failure(403, {}))

    def recover():
        fixture.model_responses.clear()
        fixture.changed('device')
    step('fresh data recovers the optional view', "check(models().status==='ready','recovered');", delay=1300, before=recover)
    step('library fits small desktop width', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow');", before=lambda: window.resize(760, 650), screenshot='models-small.png')
    step('chain fits small desktop width', "document.querySelector('[href=\"#chain\"]').click();")
    step('small chain preserves order and labels', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow'); check(document.querySelectorAll('.chain-layer').length===2,'chain');", screenshot='models-chain-small.png')

    step('leave model views for results, which has no configuration lookup', "location.hash='results';")

    def remember_hidden():
        nonlocal hidden_count
        hidden_count = count()
        fixture.changed('device')
    step('hidden model view does not poll during base refresh', "check(EfantasDesktop.provider.snapshot().connected,'home remains healthy');", before=remember_hidden, delay=1300)
    step('returning to library fetches fresh information', "location.hash='models';", before=lambda: results.append({'name': 'device GET count unchanged while hidden', 'ok': count() == hidden_count}))

    def empty_registry():
        for card in fixture.ops.R.CARDS_DIR.glob('*.json'):
            card.unlink()  # This fixture created every card in its temporary registry.
        fixture.ops.R.save_manifest({'device': fixture.ops.fd.DEVICE, 'chain': [], 'layers': {}})
        fixture.changed('device')
    step('empty real registry clears old selection and stale details', ("check(models().status==='ready','valid empty'); check(models().value.cards.length===0,'empty cards'); check(models().value.layers.length===0,'empty chain'); check(models().selected===null,'cleared selection'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "),'empty UI'); check(!document.querySelector('.model-detail').textContent.includes('sample/leaf-attributes'),'no old selected-model detail'); check(!document.querySelector('.model-card'),'no old library cards');"), delay=1300, before=empty_registry, screenshot='models-empty.png')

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
        (out / 'models-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const models=()=>EfantasDesktop.models.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
