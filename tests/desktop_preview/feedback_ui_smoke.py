"""Native connection chooser and report opinions over the actual feedback API."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'feedback_ui_smoke.json').read_text(encoding='utf-8'))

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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-feedback-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    import platform
    platform.processor()
    fixture = SampleServer(out / 'server-data', feedback=True)
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_feedback=True)
    steps, results = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    posts=lambda: sum(m=='POST' for m,p in fixture.requests)
    def records():
        return [json.loads(line) for path in fixture.ops.FEEDBACK_DIR.glob('*.jsonl') for line in path.read_text().splitlines() if line.strip()]
    step('connect through native chooser and open results', "check(state().connected,'connected');check(EfantasDesktop.feedback,'feedback');check(!EfantasDesktop.controls,'no search controls');location.hash='results';", delay=1800)
    step('linked report is shown separately from local review', ("check(document.querySelector('.feedback-panel').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'linked');check(!state().events.find(e=>e.id==='9002').reviewed,'not marked reviewed');document.querySelector('.feedback-panel [data-verdict=false_positive]').click();"), screenshot='feedback-confirm.png')
    step('cancel never writes', "document.querySelector('#feedback-cancel').click();", before=lambda: results.append({'name':'no POST before confirmation','ok':posts()==0}))
    step('enter reason and author', ("document.querySelector('.feedback-panel [data-verdict=false_positive]').click();document.querySelector('#feedback-reason').value=" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ";document.querySelector('#feedback-by').value=" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ';'))
    step('save once despite a second submit', "document.querySelector('#feedback-save').click();document.querySelector('#feedback-save').click();")
    step('actual saved feedback arrives over state refresh', ("check(control()['9002'].status==='saved','saved');check(state().events.find(e=>e.id==='9002').feedback.verdict==='false_positive','server verdict');check(document.querySelector('.feedback-panel [data-verdict=false_positive]').getAttribute('aria-pressed')==='true','selected');check(document.querySelector('.feedback-reason').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'reason');check(!state().events.find(e=>e.id==='9002').reviewed,'local mark independent');"), delay=1600, screenshot='feedback-saved.png')
    step('open unlinked historical report', ('document.querySelector(\'[data-action=select][data-id="9001"]\').click();check(document.querySelector(\'.feedback-panel\').textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'unlinked');document.querySelector('.feedback-panel [data-verdict=unsure]').click();document.querySelector('#feedback-save').click();"))
    step('unlinked feedback stored in unlinked file', "check(control()['9001'].status==='saved','saved');check(control()['9001'].linked===false,'unlinked response');document.querySelector('[data-action=review]').click();check(state().events.find(e=>e.id==='9001').reviewed,'local mark');check(state().events.find(e=>e.id==='9001').feedback.verdict==='unsure','feedback retained');", delay=1400, screenshot='feedback-unlinked.png')
    step('save changed verdict with lost acknowledgement', "document.querySelector('[data-action=select][data-id=\"9002\"]').click();document.querySelector('.feedback-panel [data-verdict=true_positive]').click();document.querySelector('#feedback-save').click();", before=lambda: setattr(fixture,'feedback_drop',True))
    step('lost acknowledgement remains unknown even after state shows new feedback', "check(control()['9002'].status==='unknown','unknown');check(state().events.find(e=>e.id==='9002').feedback.verdict==='true_positive','server state received');document.querySelector('[data-action=feedback-refresh]').click();", delay=1600, screenshot='feedback-unknown.png')
    step('refresh does not repost', "check(control()['9002'].status==='unknown','still unknown');document.querySelector('.feedback-panel [data-verdict=true_positive]').click();", before=lambda: results.append({'name':'three explicit opinions made three POSTs','ok':posts()==3}))
    step('new confirmation shows ambiguity and current record', ("check(document.querySelector('#feedback-dialog .notice').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'uncertainty');document.querySelector('#feedback-save').click();"), before=lambda: setattr(fixture,'feedback_drop',False))
    step('identical current opinion is not appended again', "check(control()['9002'].status==='unchanged','same record');", delay=1100, before=lambda: results.append({'name':'only three feedback records exist','ok':len(records())==3}))
    step('open dialog before another operator changes the opinion', "document.querySelector('.feedback-panel [data-verdict=false_positive]').click();")
    def change_opinion():
        fixture.ops.STATE['events'][0]['feedback']['by']=_KO['text_007']
        fixture.changed('event')
    step('changed server opinion invalidates confirmation', "check(document.querySelector('#feedback-save').disabled,'invalidated');check(!document.querySelector('#feedback-error').hidden,'notice');document.querySelector('#feedback-cancel').click();", before=change_opinion, delay=1200)
    step('small window has no horizontal overflow', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'bounds');document.querySelector('.feedback-panel').scrollIntoView({block:'end'});", before=lambda: window.resize(760,650), screenshot='feedback-small.png')
    step('refresh while base connection is unavailable', "EfantasDesktop.provider.refresh();", before=lambda: setattr(fixture,'bad_response',True))
    step('offline feedback disabled while history remains visible', ("check(!state().connected,'offline');check(document.querySelector('.feedback-panel [data-verdict=true_positive]').disabled,'disabled');check(document.querySelector('.feedback-panel').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'last receipt');"), delay=1200)
    step('recover connection', "EfantasDesktop.provider.refresh();", before=lambda: setattr(fixture,'bad_response',False))
    step('actual missing event response rejects before writing', "document.querySelector('.feedback-panel [data-verdict=unsure]').click();document.querySelector('#feedback-save').click();", delay=1200, before=lambda: setattr(fixture,'feedback_before',lambda: fixture.ops.STATE.update(events=[e for e in fixture.ops.STATE['events'] if e['id']!=9002])))
    step('404 is rejection and other event opinion is retained', "check(control()['9002'].status==='rejected','404');check(state().events.find(e=>e.id==='9001').feedback.verdict==='unsure','other event retained');", delay=1200)

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'only event feedback receives mutations', 'ok': all(m == 'GET' or (m == 'POST' and p in ('/api/events/9001/feedback','/api/events/9002/feedback')) for m, p in fixture.requests)})
        results.append({'name': 'actual opinions stored only in temporary feedback files', 'ok': len(records()) == 3 and fixture.ops.FEEDBACK_DIR.is_relative_to(fixture.data_dir)})
        window.close()
        fixture.stop()
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(r['ok'] for r in results), 'checks': results, 'requests': fixture.requests}
        (out / 'feedback-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const control=()=>EfantasDesktop.feedback.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message,task:state().task,control:control()}}})())"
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
    QTimer.singleShot(65000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
