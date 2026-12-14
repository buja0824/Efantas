"""Exercise desktop confirmations and fenced POSTs against the real no-edge handlers."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'control_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import uuid

import requests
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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-control-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data', controls=True)
    fixture.start()
    origin = f'http://127.0.0.1:{fixture.port}'
    results, steps, native_states = [], [], []
    window = host.PreviewWindow(korean_profile(out / 'profile'), sample_session=fixture.descriptor)
    window.control_client.stateChanged.connect(lambda raw: native_states.append(json.loads(raw)))
    finished = started = False
    release = threading.Event()
    original_deploy = fixture.ops._deploy
    def held_deploy(*args, **kwargs):
        if not release.wait(15):
            fixture.ops._set_status('error', 'test deployment hold timed out')
            return
        original_deploy(*args, **kwargs)
    fixture.ops._deploy = held_deploy

    def post(path, body, token=None):
        return requests.post(origin + path, json=body, headers={'X-Efantas-Sample-Token': token or fixture.token}, timeout=3)

    def boundary_checks():
        state = fixture.ops.STATE['search']
        body = {'command_id': uuid.uuid4().hex, 'expected_revision': 0, 'request': 'test', 'camera': 'fixture'}
        checks = [
            ('untrusted session cannot mutate', post('/api/search', body, 'bad').status_code == 403),
            ('stale revision rejected before start', post('/api/search', {**body, 'expected_revision': 99}).status_code == 409),
            ('camera paths rejected', post('/api/search', {**body, 'command_id': uuid.uuid4().hex, 'camera': '/tmp/video.mp4'}).status_code == 400),
            ('non-allowlisted operation rejected', post('/api/search/aux', body).status_code == 405),
            ('rejected commands leave search unchanged', fixture.ops.STATE['search'] is state and fixture.revision == 0),
        ]
        for name, ok in checks:
            results.append({'name': name, 'ok': ok})
        assert all(ok for _, ok in checks)
    boundary_checks()
    initial_posts = sum(method == 'POST' for method, _ in fixture.requests)

    def step(name, js, delay=180, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))
    def posts():
        return sum(method == 'POST' for method, _ in fixture.requests) - initial_posts

    step('authenticated fixture available in desktop', "check(state().connected,'read connection'); check(control().available,'sample handshake'); check(control().session.status==='idle','idle'); document.querySelector('nav [href=\"#search\"]').click();", delay=1500)
    step('blank request does not send command', "document.querySelector('#sample-review-request').click(); check(document.querySelector('.form-error:not([hidden])'),'input feedback'); check(!document.querySelector('#sample-command-dialog').open,'no confirmation');")
    step('confirmation contains immutable request; cancel retains draft', ("const input=document.querySelector('#sample-control-request'); input.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "; input.dispatchEvent(new Event('input',{bubbles:true})); document.querySelector('#sample-review-request').click(); check(document.querySelector('#sample-command-dialog').open,'confirmation'); check(document.querySelector('#sample-command-dialog dd:last-of-type').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'escaped exact request'); document.querySelector('#sample-command-cancel').click(); check(input.value.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'draft retained');"), screenshot='control-draft.png')
    step('editing focus and caret survive server refresh', "const input=document.querySelector('#sample-control-request'); input.focus(); input.setSelectionRange(3,3); window.draftInput=input; EfantasDesktop.provider.refresh();")
    step('no command before confirmation', "check(document.activeElement===window.draftInput,'focus'); check(document.activeElement.selectionStart===3,'caret'); document.querySelector('#sample-review-request').click();", before=lambda: results.append({'name': 'cancel and validation produced zero POSTs', 'ok': posts() == 0}))
    step('confirm consumes one command despite double activation', "const button=document.querySelector('#sample-command-confirm'); button.click(); button.click(); check(!document.querySelector('#sample-command-dialog').open,'dialog closes');", screenshot='control-sending.png')
    step('accepted request remains preparing until server advances', "check(control().outcome==='accepted','accepted'); check(state().task.status==='deploying','actual preparation'); check(document.querySelector('[data-action=sample-stop]').disabled,'no unsafe stop during preparation'); check(document.querySelector('#sample-review-request').disabled,'no replacement');", delay=1000, screenshot='control-preparing.png')

    def preparation_guard():
        results.append({'name': 'double activation sends exactly one POST', 'ok': posts() == 1})
        response = post('/api/search/stop', {'command_id': uuid.uuid4().hex, 'expected_revision': fixture.revision})
        results.append({'name': 'server fence rejects stop during unversioned deployment', 'ok': response.status_code == 409 and fixture.ops.STATE['search']['status'] == 'deploying'})
        release.set()
    step('running state enables scoped stop', "check(state().task.status==='running','server running'); check(!document.querySelector('[data-action=sample-stop]').disabled,'stop enabled'); check(document.querySelector('#sample-review-request').disabled,'start blocked');", delay=2500, before=preparation_guard, screenshot='control-running.png')
    step('stop confirmation can be cancelled', "document.querySelector('[data-action=sample-stop]').click(); check(document.querySelector('#sample-command-dialog').open,'stop confirm'); document.querySelector('#sample-command-cancel').click(); check(state().task.status==='running','still running'); document.querySelector('[data-action=sample-stop]').click();")

    def competing_stop():
        response = post('/api/search/stop', {'command_id': uuid.uuid4().hex, 'expected_revision': fixture.revision})
        assert response.status_code == 200
    step('another client invalidates open confirmation', "check(document.querySelector('#sample-command-dialog').open,'dialog retained'); check(document.querySelector('#sample-command-confirm').disabled,'stale confirmation disabled'); check(!document.querySelector('#sample-confirm-error').hidden,'explanation'); document.querySelector('#sample-command-cancel').click();", delay=2600, before=competing_stop)
    step('stopped search retains results and draft', ("check(state().task.status==='stopped','stopped'); check(state().events.length===2,'history retained'); check(document.querySelector('#sample-control-request').value.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'draft'); document.querySelector('#sample-review-request').click();"))

    def race_job():
        fixture.ops.JOB['running'] = True
        fixture.ops.JOB['title'] = _KO['text_003']
    step('request raced by another job is rejected', "document.querySelector('#sample-command-confirm').click();", delay=0, before=race_job)
    step('409 is displayed with draft intact', ("check(control().outcome==='rejected','rejected'); check(document.querySelector('.sample-command-status').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'conflict reason'); check(state().task.status==='stopped','no replaced search'); check(document.querySelector('#sample-control-request').value.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'draft preserved');"), delay=600, screenshot='control-conflict.png')

    def allow_and_delay():
        fixture.ops.JOB['running'] = False
        fixture.response_delay = 3
        window.control_client.timeout_ms = 500
    step('prepare acknowledgement-loss scenario', "EfantasPlatform.sampleControl.refresh();", before=allow_and_delay)
    step('submit once while response will be lost', "check(!document.querySelector('#sample-review-request').disabled,'start available'); document.querySelector('#sample-review-request').click(); document.querySelector('#sample-command-confirm').click();", delay=400)
    step('unknown acknowledgement reconciled from server command record', "check(control().outcome==='accepted','receipt recovered'); check(!control().unresolved,'resolved'); check(state().task.status==='running','server running'); check(document.querySelector('#sample-review-request').disabled,'no duplicate');", delay=2000, screenshot='control-recovered.png')

    def normal_reply():
        fixture.response_delay = 0
        window.control_client.timeout_ms = 6000
    step('stop through desktop', "document.querySelector('[data-action=sample-stop]').click(); document.querySelector('#sample-command-confirm').click();", before=normal_reply)
    step('stop receipt confirmed by server state; candidates remain', "check(state().task.status==='stopped','stopped'); check(state().events.length===2,'retained'); check(control().session.status==='stopped','fence consistent');", delay=1200, screenshot='control-stopped.png')
    step('small application layout remains usable', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow'); check(performance.getEntriesByType('resource').every(e=>!/^https?:/.test(e.name)),'renderer stays local');", before=lambda: window.resize(760, 650), screenshot='control-small.png')
    step('start a final sample search for application-close policy', "document.querySelector('#sample-review-request').click(); document.querySelector('#sample-command-confirm').click();")
    step('server continues independently of window', "check(state().task.status==='running','running before app close');", delay=1300)

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        release.set()
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        outcomes = [value['outcome'] for value in native_states]
        results.append({'name': 'transport reports acknowledgement uncertainty', 'ok': 'unknown' in outcomes})
        mutations = [path for method, path in window.control_client.requests if method == 'POST']
        results.append({'name': 'five explicit desktop commands; no automatic POST replay', 'ok': mutations == ['/api/search', '/api/search', '/api/search', '/api/search/stop', '/api/search'], 'paths': mutations})
        before_close = len(fixture.requests)
        window.close()
        results.append({'name': 'closing app keeps active sample search; no stop request', 'ok': fixture.ops.STATE['search']['status'] == 'running' and not any(method == 'POST' for method, _ in fixture.requests[before_close:])})
        fixture.stop()
        results.append({'name': 'no external socket, child process, or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': fixture.requests, 'sample_root': str(fixture.data_dir)}
        (out / 'control-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const control=()=>EfantasDesktop.controls.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
