"""Common task screen in the native Qt host, backed by real GET handlers."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'tasks_ui_smoke.json').read_text(encoding='utf-8'))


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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-tasks-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_tasks()
    def seed_hold(code='baseline_fp_short'):
        def update(record):
            verdict={'state':'insufficient','reason_codes':[code], 'reasons':[_KO['text_001']]}
            record['artifacts'].update(gate_g1=verdict,hold=fixture.ops.train_job.hold_from(verdict,record))
            return record
        fixture.ops.train_job.update('sample-leaf-review',update)
        fixture.changed('job')
    seed_hold()
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    results, steps = [], []
    finished = started = False
    hidden_count = 0
    path = '/api/tasks'
    count = lambda: sum(route == path for _, route in fixture.requests)

    def step(name, js, delay=900, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('home connects without task reads; navigate to task screen', "check(EfantasDesktop.provider.snapshot().connected,'home'); location.hash='tasks';", before=lambda: results.append({'name': 'no task GET on startup', 'ok': count() == 0}))
    step('real task endpoint yields one execution slot and three jobs', "window.taskTrace=[]; EfantasDesktop.tasks.subscribe(s=>window.taskTrace.push({open:s.details,selected:s.selected,query:s.query,status:s.status})); check(tasks().status==='ready','ready'); check(tasks().value.jobs.length===3,'jobs'); check(tasks().value.execution.runs==='train','slot runs train'); check(document.querySelectorAll('.task-card').length===3,'job rows'); check(document.querySelector('.task-counts strong').textContent==='3','no double count'); [...document.querySelectorAll('.task-card')].find(el=>el.dataset.id.includes('sample-leaf-review')).click();")
    step('human waiting and detail rendered from selected task', ("check(tasks().selected.includes('sample-leaf-review'),'selected'); check(document.querySelector('.task-detail').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'waiting'); document.querySelector('#task-details summary').click(); check(tasks().details,'disclosure intent'); document.querySelector('#task-execution-details summary').click(); check(tasks().executionDetails,'execution disclosure');"), screenshot='tasks-overview.png')
    step('real tasks endpoint exposes insufficient reasons and other-data guidance', ("check(document.querySelector('.task-hold').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'insufficient');check(document.querySelector('.task-hold').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'other data');check(document.querySelector('.task-hold').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'reason');check(!document.querySelector('[data-action=advance]'),'no advance');document.querySelector('.task-hold').scrollIntoView({block:'center'});"), screenshot='tasks-hold.png')
    step('label-fixable hold has distinct guidance and stable selected task', ("check(document.querySelector('.task-hold').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'label guidance');check(tasks().selected.includes('sample-leaf-review'),'selection');"), delay=1300, before=lambda:seed_hold('unlabeled_reports'))
    step('focus and detail retained during base and task refresh', ("check(document.querySelector('#task-details').open,'detail kept'); check(document.querySelector('#task-execution-details').open,'execution kept'); document.querySelector('#task-execution-details summary').click(); const q=document.querySelector('#task-query'); q.focus(); q.value=" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "; q.dispatchEvent(new Event('input',{bubbles:true})); q.setSelectionRange(1,1); window.taskInput=q; EfantasDesktop.provider.refresh();"))

    def next_phase():
        # Match the real writer's atomic replacement; a truncated fixture file could
        # otherwise disappear briefly from api_tasks() during a concurrent GET.
        def release(record):
            previous = record['artifacts'].pop('hold',None)
            record['artifacts']['hold_history'] = [{'at':'2026-09-14 10:10:00', 'released_by':'advance --yes', 'reason':_KO['text_008'], 'was':previous}]
            return {**record,'state':'candidate_ready'}
        fixture.ops.train_job.update('sample-leaf-review',release)
        fixture.changed('job')
    step('SSE phase change preserves typed text, cursor, selection and disclosure', ("check(window.taskInput===document.querySelector('#task-query'),'node'); check(document.activeElement===window.taskInput,'focus'); check(window.taskInput.selectionStart===1,'cursor'); check(tasks().query===" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ",'filter'); check(tasks().selected.includes('sample-leaf-review'),'selection'); check(document.querySelector('#task-details').open,'disclosure'); check(document.querySelector('.task-detail').textContent.includes(" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + "),'new phase'); window.taskInput.blur(); document.querySelector('#task-hold-history summary').click(); check(tasks().historyDetails,'open history');"), delay=1300, before=next_phase)
    step('release history exposes method and reason with no current hold or approval claim', ("check(!document.querySelector('.task-hold'),'current hold cleared'); check(document.querySelector('#task-hold-history').open,'history stays open'); const h=document.querySelector('#task-hold-history'); for(const text of [" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + '])check(h.textContent.includes(text),text); h.scrollIntoView(); EfantasDesktop.provider.refresh();'),screenshot='tasks-hold-history.png')
    step('release disclosure survives API refresh before selecting another task', "check(document.querySelector('#task-hold-history').open,'history retained'); EfantasDesktop.tasks.filter('', 'failed');")
    step('failed task filter shows failure and no mutation controls', ("check(document.querySelectorAll('.task-card').length===1,'filter'); check(!document.querySelector('.task-hold'),'hold cleared');check(document.querySelector('.task-detail').textContent.includes(" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "),'cause'); check(!document.querySelector('[data-action=cancel]'),'no cancel'); check(!document.querySelector('[role=progressbar]'),'no invented percent');"), screenshot='tasks-failed.png')

    def failure(status, value):
        fixture.task_responses[path] = (status, value, 0)
        fixture.changed('job')
    step('unsupported tasks keep last data with stale marking and home stays connected', ("check(tasks().status==='unsupported','unsupported'); check(tasks().value.jobs.length===3,'retained'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + "),'stale'); check(EfantasDesktop.provider.snapshot().connected,'base connected');"), delay=1300, before=lambda: failure(404, {}), screenshot='tasks-unavailable.png')
    step('permission failure has its own display', ("check(tasks().status==='denied','denied'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'denied text');"), delay=1300, before=lambda: failure(403, {}))
    step('invalid response preserves selected job rather than reporting an empty list', "check(tasks().status==='invalid','invalid'); check(tasks().selected.includes('sample-pipe-failed'),'selection retained');", delay=1300, before=lambda: failure(200, {'tasks': 'broken'}))

    def recover():
        fixture.task_responses.clear()
        fixture.changed('job')
    step('task endpoint recovery restores current state', "check(tasks().status==='ready','recovered'); EfantasDesktop.tasks.filter('', '');", delay=1300, before=recover)
    step('small desktop retains readable layout without horizontal overflow', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'width');", before=lambda: window.resize(760, 650), screenshot='tasks-small.png')
    step('navigate away from task screen', "location.hash='home';")

    def remember_hidden():
        nonlocal hidden_count
        hidden_count = count()
        fixture.changed('job')
    step('base refresh continues with optional screen hidden', "check(EfantasDesktop.provider.snapshot().connected,'home');", delay=1300, before=remember_hidden)
    step('re-enter task screen', "location.hash='tasks';", before=lambda: results.append({'name': 'task GET count unchanged while hidden', 'ok': count() == hidden_count}))

    def empty_jobs():
        for file in fixture.ops.train_job.JOBS.glob('sample-*.json'):
            file.unlink()  # Only the three records this fixture created in its temp root.
        fixture.ops.JOB.update({'running': False, 'title': '', 'kind': None, 'started': None, 'finished': None, 'error': None, 'lines': []})
        fixture.changed('job')
    step('real endpoint with no jobs clears old details but preserves idle execution slot', ("check(tasks().status==='ready','ready empty'); check(tasks().value.jobs.length===0,'empty'); check(tasks().selected===null,'clear'); check(tasks().value.execution.state==='idle','idle'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + "),'empty UI'); check(!document.querySelector('.task-card'),'no stale rows');"), delay=1300, before=empty_jobs, screenshot='tasks-empty.png')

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
        (out / 'tasks-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const tasks=()=>EfantasDesktop.tasks.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message,taskState:EfantasDesktop.tasks.snapshot(),disclosure:document.querySelector('#task-details')?.outerHTML,trace:window.taskTrace?.slice(-12)}}})())"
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
