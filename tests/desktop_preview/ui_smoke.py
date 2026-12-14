"""Exercise the local desktop UI, including the native JSON download path.

QT_QPA_PLATFORM=offscreen python -B tests/desktop_preview/ui_smoke.py --out /tmp/efantas-ui-check
No ops server, device connection, real dataset, or model is involved.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('efantas_preview_host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-ui-check-'))
    out.mkdir(parents=True, exist_ok=True)
    exports = out / 'exports'
    exports.mkdir(exist_ok=True)
    app = QApplication(sys.argv[:1])
    app.setApplicationName('EfantasPreviewSmoke')
    window = host.PreviewWindow(korean_profile(out / 'profile'), save_picker=lambda name: str(exports / name))
    results = []
    failed = False
    ready = False
    steps = []

    def step(name, expression, delay=120, screenshot=None, resize=None):
        steps.append((name, expression, delay, screenshot, resize))

    step('home renders without a backend', ("check(window.EfantasDesktop?.ready, 'ready'); check(document.querySelector('h1').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ", 'home'); check(state().events.length===3, 'seed events'); check(noOverflow(), 'layout');"), screenshot='home.png')
    step('navigate to search', "document.querySelector('nav [href=\"#search\"]').click();")
    step('fill request from example', ("document.querySelector('[data-example]').click(); check(document.querySelector('#search-request').value.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "), 'example');"), screenshot='search.png')
    step('request requires confirmation', "document.querySelector('#search-form').requestSubmit(); check(document.querySelector('#confirm-dialog').open, 'confirmation'); check(state().task===null, 'not started before confirmation');")
    step('start through confirmation', "document.querySelector('#confirm-start').click();")
    step('stop during preparation', "check(state().task.status==='deploying', 'preparing'); document.querySelector('.advanced').open=true; document.querySelector('[data-action=stop]').click(); check(document.querySelector('.advanced').open, 'advanced settings stay open');", delay=350)
    step('stopped task cannot produce late results', "check(state().task.status==='stopped', 'stopped'); check(state().events.length===3, 'no late result');", delay=2800)
    step('cancel a reopened confirmation', "document.querySelector('#search-form').requestSubmit(); check(document.querySelector('#confirm-dialog').returnValue==='', 'reset confirmation'); document.querySelector('#confirm-dialog').close();")
    step('cancellation cannot repeat the previous start', "check(state().task.status==='stopped', 'still stopped');")
    step('new request changes camera and condition', ("const camera=document.querySelector('#camera-select'); camera.value='sample-cam-2'; camera.dispatchEvent(new Event('change',{bubbles:true})); const input=document.querySelector('#search-request'); input.value=" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "; input.dispatchEvent(new Event('input',{bubbles:true})); document.querySelector('#search-form').requestSubmit(); document.querySelector('#confirm-start').click();"))
    step('successful task produces a candidate', ("check(state().task.status==='running', 'running'); check(state().events.length===4, 'candidate'); check(state().events[0].cameraId==='sample-cam-2', 'camera'); check(state().task.payload.request===" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ", 'request contract');"), delay=2900, screenshot='search-running.png')
    step('open findings', "document.querySelector('nav [href=\"#results\"]').click();")
    step('result detail and local review', ("check(document.querySelector('.result-detail').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "), 'detail'); document.querySelector('[data-action=review]').click(); check(state().events[0].reviewed, 'reviewed');"), screenshot='results.png')
    step('filter reviewed candidates', "document.querySelector('[data-filter=reviewed]').click(); check(document.querySelectorAll('.result-row').length===1, 'review filter');")
    step('empty filter preserves input focus', ("const input=document.querySelector('#result-query'); input.focus(); input.value=" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "; input.setSelectionRange(3,3); input.dispatchEvent(new Event('input',{bubbles:true})); check(document.querySelector('.empty-results'), 'empty'); check(document.activeElement.id==='result-query', 'focus'); check(document.activeElement.selectionStart===3, 'caret');"))
    step('export sample through native host', "document.querySelector('[data-action=clear-filters]').click(); document.querySelector('[data-action=export]').click();")
    step('guide and disconnected state', "document.querySelector('#guide-toggle').click(); check(document.querySelector('.guide-panel'), 'guide'); document.querySelector('#preview-settings').click(); document.querySelector('#sample-scenario').value='disconnected'; document.querySelector('#apply-scenario').click();", delay=600)
    step('disconnected camera cannot start search', "document.querySelector('nav [href=\"#search\"]').click();")
    step('reconnect preserves previous candidates', "check(document.querySelector('#review-request').disabled, 'disabled start'); check(state().events.length===4, 'history'); document.querySelector('[data-action=reconnect]').click(); check(!document.querySelector('#review-request').disabled, 'reconnected');")
    step('set failure scenario', "document.querySelector('#preview-settings').click(); document.querySelector('#sample-scenario').value='error'; document.querySelector('#apply-scenario').click();")
    step('error presents a next action', "check(state().task.status==='error', 'error'); check(document.querySelector('[data-action=retry]'), 'retry action'); check(state().events.length===4, 'no fabricated result');", delay=1500)
    step('cancel previously applied settings', "window.previousTaskId=state().task.id; document.querySelector('#preview-settings').click(); check(document.querySelector('#settings-dialog').returnValue==='', 'reset settings'); document.querySelector('#settings-dialog').close();")
    step('settings cancellation cannot restart a task', "check(state().task.status==='error'&&state().task.id===window.previousTaskId, 'unchanged error task');")
    step('set empty scenario', "document.querySelector('#preview-settings').click(); document.querySelector('#sample-scenario').value='empty'; document.querySelector('#apply-scenario').click();")
    step('empty task keeps history separate', "check(state().task.status==='running', 'running'); check(state().task.matches===0, 'zero matches'); check(state().events.length===4, 'previous history');", delay=2800)
    step('small desktop layout', "document.querySelector('nav [href=\"#home\"]').click();", resize=(900, 720))
    step('small layout has no horizontal overflow', "check(noOverflow(), 'small layout'); check([...document.querySelectorAll('button')].every(el=>el.textContent.trim()||el.getAttribute('aria-label')), 'named buttons');", screenshot='home-small.png')
    step('search using the camera shown on home', "document.querySelector('[data-action=choose-camera]').click();")
    step('camera selection and escaped request display', "check(document.querySelector('#camera-select').value==='sample-cam-1', 'home camera overrides previous selection'); const input=document.querySelector('#search-request'); input.value='<img src=x onerror=window.injected=true>'; input.dispatchEvent(new Event('input',{bubbles:true})); document.querySelector('#search-form').requestSubmit(); check(!document.querySelector('#confirm-request img'), 'escaped confirmation'); document.querySelector('#confirm-start').click();")
    step('escaped task and zero external resources', "check(!window.injected, 'no injection'); check(!document.querySelector('.task-body img'), 'escaped task'); check(performance.getEntriesByType('resource').every(entry=>!/^https?:/.test(entry.name)), 'local resources'); check(document.querySelector('meta[http-equiv=\"Content-Security-Policy\"]').content.includes(\"connect-src 'none'\"), 'network disabled');", delay=300)

    def finish(error=None):
        nonlocal failed
        if error:
            failed = True
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        files = list(exports.glob('*.json'))
        exported = False
        if files:
            document = json.loads(files[0].read_text())
            exported = document.get('sample') is True and document.get('result', {}).get('sample') is True
        results.append({'name': 'native JSON export', 'ok': exported})
        results.append({'name': 'renderer has no console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        report = {'checks': results, 'passed': all(item['ok'] for item in results), 'blocked_request_schemes': window.interceptor.blocked}
        (out / 'ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        failed = failed or not report['passed']
        window.close()
        app.exit(1 if failed else 0)

    def run_next():
        if not steps:
            finish()
            return
        name, expression, delay, screenshot, resize = steps.pop(0)
        if resize:
            window.resize(*resize)
        def execute():
            code = "JSON.stringify((() => { const check=(ok, message)=>{if(!ok)throw new Error(message)}; const state=()=>EfantasDesktop.provider.snapshot(); const noOverflow=()=>{const m=document.querySelector('#main');return m.scrollWidth<=m.clientWidth+1&&document.documentElement.scrollWidth<=window.innerWidth+1}; try { " + expression + "; return {ok:true}; } catch(error){return {ok:false,error:error.message};} })())"
            def done(result):
                result = json.loads(result) if result else {'ok': False, 'error': 'no renderer result'}
                results.append({'name': name, **result})
                if not result['ok']:
                    finish()
                elif screenshot:
                    # Let Chromium paint the DOM changes before grabbing the widget.
                    def capture():
                        window.view.grab().save(str(out / screenshot))
                        run_next()
                    QTimer.singleShot(100, capture)
                else:
                    run_next()
            window.page.runJavaScript(code, done)
        QTimer.singleShot(delay, execute)

    def loaded(ok):
        nonlocal ready
        if ready:
            return
        ready = True
        if not ok:
            finish('local page failed to load')
            return
        QTimer.singleShot(700, run_next)

    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(45000, lambda: finish('smoke timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
