"""Qt -> WebChannel -> HTTP/SSE -> actual ops GET handlers; isolated local fixtures."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'api_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('efantas_preview', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-api-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    # Render our own existing illustration to a temporary JPEG to exercise the real thumb API.
    picture = QImage(1000, 560, QImage.Format.Format_RGB32)
    picture.fill(0xffffff)
    painter = QPainter(picture)
    QSvgRenderer(str(host.ASSET_DIR / 'assets/crosswalk.svg')).render(painter)
    painter.end()
    assert picture.save(str(fixture.data_dir / 'ops/9002.jpg'), 'JPEG')
    # This test covers HTTP/SSE/native image transport. Its own illustration is
    # the synthetic already-anonymized output; real face detection/blur policy
    # is exercised by the separate privacy tests, never by this fixture.
    from starlette.responses import FileResponse
    fixture.ops._face_blur_legacy_q=lambda path,*_args,**_kwargs:FileResponse(path,media_type='image/jpeg',headers={'X-Efantas-Face-Blur':'all','X-Efantas-Face-Blur-Rule':'app_general','Cache-Control':'no-store'})
    fixture.start()
    exports = out / 'exports'
    exports.mkdir(exist_ok=True)
    window = host.PreviewWindow(korean_profile(out / 'profile'), save_picker=lambda name: str(exports / name), api_url=f'http://127.0.0.1:{fixture.port}')
    results, steps = [], []
    finished = False
    started = False

    def step(name, js, delay=200, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('common home keeps legacy event images lazy', "check(EfantasDesktop.mode==='api'&&state().connected,'mode and connection');check(state().events.length===2,'events');check(document.querySelectorAll('.wb-input-card').length===4,'common analysis home');check(!document.querySelector('.api-scene'),'legacy scene is not on home');location.hash='results';",delay=1500)
    # This legacy-only server must stay connected even without the common v1 API.
    step('native event JPEG arrives when its legacy result is opened', ("check(state().events[0].image?.startsWith('data:image/jpeg;base64,'),'native thumbnail');check(document.querySelector('.result-detail img').naturalWidth===1000,'JPEG decoded');check(!document.querySelector('[data-action=stop]'),'no stop');check(state().connected,'legacy server transport remains connected');check(document.querySelector('#connection-label').dataset.connectionState==='ready','unified toolbar remains connected');check(document.querySelector('#connection-label').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'sample server is identified');check(document.querySelector('#footer-status').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'footer sample status');check(state().cameras.some(c=>c.id==='silent'&&c.frameAge===null),'no fabricated camera freshness');location.hash='search';"),delay=2000,screenshot='api-results-entry.png')
    step('search screen has no write actions or request form', "check(!document.querySelector('#search-form'),'no form'); check(!document.querySelector('[data-action=retry],[data-action=stop],#review-request'),'no write actions'); let blocked=false; try{EfantasDesktop.provider.stop()}catch(e){blocked=true} check(blocked,'provider write rejected'); document.querySelector('nav [href=\"#results\"]').click();")
    step('result selection and local review', "document.querySelector('[data-action=review]').click(); check(state().events[0].reviewed,'review'); window.originalRow=document.querySelector('[data-key=\"row-9002\"]'); window.originalImage=document.querySelector('.result-detail img');", screenshot='api-results.png')
    step('typing and caret survive a report refresh', ("const input=document.querySelector('#result-query'); input.focus(); input.value=" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "; input.setSelectionRange(1,1); input.dispatchEvent(new Event('input',{bubbles:true})); window.originalInput=input;"))

    def update_report():
        fixture.ops.STATE['events'][0]['report'] = _KO['text_003']
        fixture.changed('report')
    step('SSE refresh preserves input, image, row, and selection', "check(document.querySelector('.observation').textContent.includes('SSE'),'report refresh'); check(document.activeElement===window.originalInput,'same focus node'); check(document.activeElement.selectionStart===1,'caret'); check(document.querySelector('.result-detail img')===window.originalImage,'same image'); check(document.querySelector('[data-key=\"row-9002\"]')===window.originalRow,'same row'); check(state().events[0].reviewed,'review persists');", delay=1500, before=update_report)

    def add_event():
        fixture.ops.STATE['events'].insert(0, {'id': 9003, 'camera': 'fixture', 'query_id': 'fixture-search', 'attributes': {_KO['text_004']: {'label': _KO['text_002']}}, 'ts': 2000000000, 'score': .9, 'sample': True})
        fixture.changed('event')
    step('new SSE event retains selected candidate and text filter', "check(state().events.length===3,'new event'); check(document.querySelectorAll('.result-row').length===2,'filter preserved'); check(document.querySelector('[data-key=\"row-9002\"]').getAttribute('aria-pressed')==='true','selected candidate preserved'); check(document.querySelector('.result-detail img')===window.originalImage,'detail image retained');", delay=1500, before=add_event)
    step('select a camera filter', "const select=document.querySelector('#result-camera'); select.value='fixture'; select.dispatchEvent(new Event('change',{bubbles:true}));")
    step('native export and retained history on HTTP error', "document.querySelector('[data-action=export]').click(); EfantasDesktop.provider.refresh();", before=lambda: setattr(fixture, 'bad_response', True))
    step('failed snapshot displays last successful time without clearing results', ("check(!state().connected,'offline'); check(state().events.length===3,'history'); check(document.querySelector('.connection-notice').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'last successful time');"), delay=1000, screenshot='api-offline.png')
    step('recover valid snapshot', "EfantasDesktop.provider.refresh();", before=lambda: setattr(fixture, 'bad_response', False))
    step('recovery restores server status and preserves local review', "check(state().connected,'recovered'); check(state().events.find(e=>e.id==='9002').reviewed,'review retained');", delay=1000)
    step('stop only the fixture server', "EfantasDesktop.provider.refresh();", before=fixture.stop)
    step('connection loss retains last candidates', "check(!state().connected,'connection loss');check(document.querySelector('#connection-label').dataset.connectionState==='off','toolbar transport loss'); check(state().events.length===3,'retained');", delay=1800)
    step('restart same isolated server', "", before=fixture.start)
    step('SSE reconnect resynchronizes missed data', "check(state().connected,'reconnected'); check(state().stream==='connected','SSE reconnected');", delay=4000)

    def empty():
        fixture.ops.STATE['search'] = None
        fixture.ops.STATE['events'] = []
        fixture.ops.MON['cams'] = {}
        fixture.changed('state')
    step('valid empty response clears stale data and keeps filter meaning visible', "check(state().events.length===0,'empty events'); check(state().cameras.length===0,'empty cameras'); check(state().task===null,'no task'); check(document.querySelector('.empty-results'),'empty UI'); check(document.querySelector('#result-camera').value==='fixture','camera filter still visible');", delay=1200, before=empty, screenshot='api-empty.png')

    def malicious():
        fixture.ops.STATE['events'] = [{'id': 9004, 'camera': '<img src=x onerror=window.injected=true>', 'attributes': {'name': {'label': '<script>window.injected=true</script>'}}, 'thumb_url': 'http://external.invalid/image.jpg'}]
        fixture.changed('event')
    step('clear filter for incoming malformed content', "document.querySelector('[data-action=clear]').click();", before=malicious)
    step('API text is escaped and external thumbnail URLs are ignored', "check(!window.injected,'escaped'); check(!document.querySelector('.row-content img, .row-content script'),'no HTML from API'); check(!state().events[0].hasThumbnail,'external URL rejected'); check(!document.querySelector('.result-detail img'),'no external image');", delay=1000)
    step('minimum desktop width preserves usable layout', "document.querySelector('nav [href=\"#home\"]').click();", before=lambda: window.resize(760, 650))
    step('small layout and browser network prohibition', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow'); check(performance.getEntriesByType('resource').every(e=>!/^https?:/.test(e.name)),'renderer stays local');", screenshot='api-small.png')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        documents = [json.loads(p.read_text()) for p in exports.glob('*.json')]
        results.append({'name': 'native export contains actual mapped sample and local review', 'ok': bool(documents) and documents[0].get('sample') is True and documents[0]['result'].get('reviewed') is True})
        results.append({'name': 'renderer console has no errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        approved_reads = ('/api/home', '/api/state', '/api/stream', '/api/device',
                          '/api/device/config', '/api/device/inputs', '/api/runtime',
                          '/api/llm/capabilities', '/api/llm/status',
                          '/api/sllm/capabilities', '/api/models/io', '/api/v1/capabilities', '/api/v1/runs')
        results.append({'name': 'client sends only approved GET routes', 'ok': bool(fixture.requests) and all(method == 'GET' and (path.split('?',1)[0] in approved_reads or path.startswith('/api/events/')) for method, path in fixture.requests)})
        client_requests = list(window.api_client.requests)
        window.close()
        fixture.stop()
        results.append({'name': 'no child process, external socket, or model call from fixture', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': fixture.requests, 'client_requests': client_requests,
                  'sample_root': str(fixture.data_dir), 'port': fixture.port}
        (out / 'api-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(value):
                result = json.loads(value) if value else {'ok': False, 'error': 'no renderer result'}
                results.append({'name': name, **result})
                if not result['ok']:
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
        if not ok:
            finish('page load failed')
        else:
            next_step()
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(60000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
