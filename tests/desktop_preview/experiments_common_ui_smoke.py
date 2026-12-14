"""Real Qt/WebChannel research notebook using existing synthetic runs via GET.

No analysis, capture, model download, identity change or external API is started.
The only writes are explicitly requested notebook records and JSON in a temp dir.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'experiments_common_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import PhotoFixture, ROOT


PRIVATE_SENTINEL = 'SYNTHETIC_NOTEBOOK_PAYLOAD_NOT_FOR_EXPORT'


class ResearchFixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        self.task = self.data('sample.tasks.interpret_people')['task']
        self.task['request'] = PRIVATE_SENTINEL
        self.input = self.data('inputs.register_path')['input']
        self.input['name'] = PRIVATE_SENTINEL
        self.plan = self.data('plans.ready')
        self.plan['plan']['inputs'][0]['sha256'] = self.input['sha256']
        self.plan['plan']['task_sha256'] = hashlib.sha256(json.dumps(self.task, ensure_ascii=False).encode()).hexdigest()
        self.plan['plan']['quality']['scope'] = PRIVATE_SENTINEL
        self.plan['plan_sha256'] = hashlib.sha256(json.dumps(self.plan['plan'], ensure_ascii=False).encode()).hexdigest()
        self.run = self.data('runs.succeeded_zero')['run']
        self.run['plan_sha256'] = self.plan['plan_sha256']
        self.run['result']['summary'] = PRIVATE_SENTINEL
        self.run['quality']['scope'] = PRIVATE_SENTINEL
        self.runs = {self.run_id: deepcopy(self.run)}
        self.plans = {1: deepcopy(self.plan)}
        self.finished = False
        self.read_gate = None
        self.read_started = threading.Event()
        self.fail_reads = False

    def hold_reads(self):
        self.read_started.clear()
        self.read_gate = threading.Event()
        self.reply_gates.append(self.read_gate)
        return self.read_gate

    def add_variant_run(self):
        plan = deepcopy(self.plans[1])
        plan['plan']['plan_revision'] = 2
        for node in plan['plan']['nodes']:
            if node['block'] == 'detect':
                node['params']['score_min'] = 0.6
        plan['plan_sha256'] = hashlib.sha256(json.dumps(plan['plan'], ensure_ascii=False).encode()).hexdigest()
        run = deepcopy(self.run)
        run['run_id'] = 'fixture-research-variant'
        run['plan_revision'] = 2
        run['plan_sha256'] = plan['plan_sha256']
        run['result']['data']['run_id'] = run['run_id']
        self.runs[run['run_id']] = run
        self.plans[2] = plan
        return run['run_id']

    def dispatch(self, method, target, headers, body):
        url = urlsplit(target)
        if method == 'GET':
            path = url.path
            if path.startswith('/api/v1/'):
                gate = self.read_gate
                if gate is not None:
                    self.read_started.set()
                    if not gate.wait(15):
                        return 503, self.envelope({})
                if self.fail_reads:
                    self.requests.append({'method': method, 'path': path, 'query': url.query})
                    return 503, self.envelope({})
            value = None
            if path == '/api/v1/runs':
                value = {'runs': list(self.runs.values())}
            elif path.startswith('/api/v1/runs/'):
                run_id = path.removeprefix('/api/v1/runs/').split('/')[0]
                if run_id in self.runs:
                    if path.endswith('/events'):
                        value = {'events': [], 'last_seq': 0}
                    elif path.endswith('/evidence'):
                        value = {'evidence': [], 'total': 0, 'next_cursor': None}
                    elif path == '/api/v1/runs/' + run_id:
                        value = {'run': deepcopy(self.runs[run_id])}
            elif path == '/api/v1/plans/' + self.plan_id:
                revision = int(parse_qs(url.query).get('revision', ['1'])[0])
                value = deepcopy(self.plans.get(revision))
            if value is not None:
                self.requests.append({'method': method, 'path': path, 'query': url.query})
                return 200, self.envelope(value)
        return super().dispatch(method, target, headers, body)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-research-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    fixture = ResearchFixture().start()
    spec = importlib.util.spec_from_file_location('research_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks, downloads = [], []
    exported = out / 'explicit-notebook.json'

    def save_picker(filename):
        downloads.append(filename)
        return str(exported)
    window.save_picker = save_picker

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Research Qt condition did not become ready')

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0] or '{}')
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, ok):
        checks.append({'name': name, 'ok': bool(ok)})
        if not ok:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing/disabled control");e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def native_state():
        return json.loads(window.photo_tasks.getState())

    def select_run(run_id):
        window.photo_tasks.refresh()
        wait(lambda: any(run.get('run_id') == run_id for run in native_state().get('runs', [])))
        js('EfantasDesktop.photoTasks.action("select-run",' + json.dumps(run_id) + ');return true')
        wait(lambda: (native_state().get('run') or {}).get('run_id') == run_id and (native_state().get('plan') or {}).get('plan_revision') == fixture.runs[run_id]['plan_revision'] and bool(native_state().get('input')) and not native_state()['busy'])

    def snapshot():
        return js('return EfantasDesktop.experiments.store.snapshot()')

    def no_mutation():
        return not any(row['method'] == 'POST' for row in fixture.requests)

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready'))
        wait(lambda: native_state()['connection'] == 'ready' and not native_state()['busy'])
        js('location.hash="experiments";return true')
        wait(lambda: js('return !!document.querySelector("[data-experiment=create]")'))
        check('opening the notebook creates no baseline or export', not snapshot()['items'] and not downloads)
        check('common notebook capture is disabled until the run and documents are selected', js('return document.querySelector("[data-experiment=create]").disabled'))
        select_run(fixture.run_id)
        wait(lambda: js('return !document.querySelector("[data-experiment=create]").disabled'))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return !!document.querySelector("[data-experiment=create]")'))
            check(role + ' reaches both explicitly named notebook sources', js('return !!document.querySelector("[data-source=common]")&&!!document.querySelector("[data-source=legacy]")'))
            check(role + ' receives the same validated common snapshot', js('return document.querySelector("[data-source=common]").getAttribute("aria-pressed")==="true"&&!document.querySelector("[data-experiment=create]").disabled'))
        check('all role changes and reads perform no POST', no_mutation())
        fill('#experiment-title', _KO['text_001'])
        fill('#experiment-question', _KO['text_002'])
        check('typing a question does not save or run an experiment', not snapshot()['items'] and no_mutation())
        click('[data-experiment=create]')
        wait(lambda: len(snapshot()['items']) == 1)
        check('manual baseline records exact common run and plan version', snapshot()['items'][0]['baseline']['binding']['runId'] == fixture.run_id and snapshot()['items'][0]['baseline']['binding']['planRevision'] == 1)
        check('baseline omits private request, input name and result text', PRIVATE_SENTINEL not in json.dumps(snapshot()))
        fill('#experiment-name', _KO['text_003'])
        fill('#experiment-change', _KO['text_004'])
        click('[data-experiment=variant]')
        wait(lambda: len(snapshot()['items'][0]['variants']) == 1)
        check('variant is a local plan and does not execute analysis', not snapshot()['items'][0]['observations'] and no_mutation())
        variant_run = fixture.add_variant_run()
        select_run(variant_run)
        wait(lambda: js('return !document.querySelector("[data-experiment=observe]").disabled'))
        fill('#experiment-note', _KO['text_005'])
        click('[data-experiment=observe]')
        wait(lambda: len(snapshot()['items'][0]['observations']) == 1)
        check('observation uses its own run and revision', snapshot()['items'][0]['observations'][0]['value']['binding']['runId'] == variant_run and snapshot()['items'][0]['observations'][0]['value']['binding']['planRevision'] == 2)
        check('comparison separates planned change from recorded node parameter difference', js(('const m=document.querySelector("#main").textContent;return m.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')&&m.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')')))
        js('const detail=document.querySelector("[data-key^=observation-]");detail.open=true;return true')
        check('comparison displays plan revision and updated detector threshold', js('const m=document.querySelector("[data-key^=observation-]").textContent;return m.includes("plan.revision")&&m.includes("0.6")'))
        check('common notes do not offer legacy request copying', js('return !document.querySelector("[data-experiment=draft]")'))
        window.photo_tasks.poll.stop()
        saved = deepcopy(window.photo_tasks.state)
        for name, patch in [
            ('stale native successful read disables recording', {'last_read_at': '2000-01-01T00:00:00Z'}),
            ('native error disables recording', {'error': {'code': 'synthetic_read_error'}}),
            ('current server mismatch disables recording', {'server_instance_id': 'different_synthetic_server'}),
            ('unsupported API disables recording', {'supported': False}),
        ]:
            window.photo_tasks.state.update(patch)
            window.photo_tasks._emit()
            wait(lambda: js('return document.querySelector("[data-experiment=observe]").disabled'))
            check(name, js('return document.querySelector("[data-experiment=observe]").disabled'))
            window.photo_tasks.state = deepcopy(saved)
            window.photo_tasks._emit()
            wait(lambda: js('return !document.querySelector("[data-experiment=observe]").disabled'))
        changed = deepcopy(saved['plan'])
        changed['plan_revision'] = 77
        window.photo_tasks.state['plan'] = changed
        window.photo_tasks._emit()
        wait(lambda: js('return document.querySelector("[data-experiment=observe]").disabled'))
        check('run-plan mismatch disables recording', js(('return document.querySelector("#main").textContent.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')')))
        window.photo_tasks.state = deepcopy(saved)
        window.photo_tasks._emit()
        wait(lambda: js('return !document.querySelector("[data-experiment=observe]").disabled'))
        check('legacy observation cannot attach to a common notebook', js(('try{EfantasDesktop.experiments.store.observe("baseline","",{kind:"desktop-observation",recordedAt:new Date().toISOString(),query:{id:"legacy_synthetic"},domain:{},configuration:{},chain:[],models:[],cameras:[],reports:[],limitations:[]});return false}catch(e){return e.message.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')}')))
        fill('#experiment-note', _KO['text_010'])
        notebook_id = snapshot()['selected']
        observations_before = len(snapshot()['items'][0]['observations'])
        window.photo_tasks.state['last_read_at'] = '2000-01-01T00:00:00Z'
        window.photo_tasks._emit()
        wait(lambda: js('return document.querySelector("[data-experiment=observe]").disabled'))
        check('stale observation preserves its memo and has an explicit common refresh button', js(('return document.querySelector("#experiment-note").value===' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + '&&!document.querySelector("[data-experiment=refresh-common]").disabled')))
        check('the research view keeps common auto polling disabled', not window.photo_tasks.poll.isActive())
        requests_before = len(fixture.requests)
        gate = fixture.hold_reads()
        click('[data-experiment=refresh-common]')
        wait(lambda: fixture.read_started.is_set())
        check('explicit native refresh shows checking and does not enable recording before a GET succeeds', js(('return document.querySelector("[data-experiment=refresh-common]").disabled&&document.querySelector("[data-experiment=observe]").disabled&&document.querySelector("#experiment-refresh-status").textContent.includes(' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')')))
        fixture.read_gate = None
        gate.set()
        wait(lambda: js(('return !document.querySelector("[data-experiment=observe]").disabled&&document.querySelector("#experiment-refresh-status").textContent.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')')))
        check('explicit refresh actually reads the selected native common run and changes no notebook data', any(row['path'] == '/api/v1/runs/' + variant_run for row in fixture.requests[requests_before:]) and snapshot()['selected'] == notebook_id and len(snapshot()['items'][0]['observations']) == observations_before)
        check('successful read keeps the current notebook, variant and memo in the same view', js(('return location.hash==="#experiments"&&document.querySelector("#experiment-note").value===' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + '&&document.querySelector("input[name=experiment-variant]:checked").value!=="baseline"')))
        click('[data-experiment=observe]')
        wait(lambda: len(snapshot()['items'][0]['observations']) == observations_before + 1)
        check('only the explicit observation click records the memo and fresh native timestamp', snapshot()['items'][0]['observations'][-1]['note'] == _KO['text_010'] and snapshot()['items'][0]['observations'][-1]['value']['readAt'].startswith(str(time.strftime('%Y-%m-%d', time.gmtime()))))
        fill('#experiment-note', _KO['text_013'])
        window.photo_tasks.state['last_read_at'] = '2000-01-01T00:00:00Z'
        window.photo_tasks._emit()
        wait(lambda: js('return document.querySelector("[data-experiment=observe]").disabled'))
        fixture.fail_reads = True
        click('[data-experiment=refresh-common]')
        wait(lambda: js(('return document.querySelector("#experiment-refresh-status").textContent.includes(' + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + ')')))
        wait(lambda: not window.photo_tasks._requests)
        check('failed native GET keeps capture blocked and the memo intact without storing an observation', js(('return document.querySelector("[data-experiment=observe]").disabled&&document.querySelector("#experiment-note").value===' + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + '')) and len(snapshot()['items'][0]['observations']) == observations_before + 1)
        fixture.fail_reads = False
        click('[data-experiment=refresh-common]')
        wait(lambda: js(('return !document.querySelector("[data-experiment=observe]").disabled&&document.querySelector("#experiment-refresh-status").textContent.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')')))
        check('manual retry recovers the same note without auto polling or POST', snapshot()['selected'] == notebook_id and not window.photo_tasks.poll.isActive() and no_mutation())
        check('no export starts before an explicit export click', not downloads and not exported.exists())
        click('[data-experiment=export]')
        wait(lambda: exported.exists() and exported.stat().st_size > 0)
        export = json.loads(exported.read_text())
        check('explicit export opens the native save handler', len(downloads) == 1 and downloads[0].startswith('efantas-experiment-'))
        check('export is a local notebook and contains neither private payload nor original image', export['localNotebook'] is True and PRIVATE_SENTINEL not in json.dumps(export) and 'images' not in json.dumps(export))
        check('entire research notebook flow performs no POST', no_mutation())
        window.grab().save(str(out / 'common-research.png'))
        window.resize(850, 720)
        QTest.qWait(150)
        check('research notebook stays inside a narrow main pane', js('const m=document.querySelector("#main");return m.scrollWidth<=m.clientWidth+1'))
        window.grab().save(str(out / 'common-research-narrow.png'))
        js('globalThis.researchFullPhotoSnapshot=EfantasDesktop.photoTasks.snapshot;EfantasDesktop.photoTasks.snapshot=()=>{throw Error("full photo snapshot cloned during metadata render")};return true')
        for route, selector in [
            ('home', '[data-key=workbench-next]'),
            ('analysis-results', '#photo-tasks-view[data-analysis-view=results]'),
            ('activity', '#photo-tasks-view[data-analysis-view=activity]'),
            ('experiments', '[data-experiment=export]'),
        ]:
            js('location.hash=' + json.dumps('#' + route) + ';return true')
            wait(lambda selector=selector: js('return !!document.querySelector(' + json.dumps(selector) + ')'))
            for role in ('beginner', 'general', 'developer', 'researcher'):
                js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
                wait(lambda selector=selector: js('return !!document.querySelector(' + json.dumps(selector) + ')'))
            check(route + ' and all roles render without cloning the full photo snapshot', js('return !!document.querySelector(' + json.dumps(selector) + ')&&EfantasDesktop.photoTasks.assistantSnapshot().state.run.run_id===' + json.dumps(variant_run) + '&&!document.querySelector("#main").textContent.includes("full photo snapshot cloned")'))
        js('EfantasDesktop.photoTasks.snapshot=globalThis.researchFullPhotoSnapshot;delete globalThis.researchFullPhotoSnapshot;return true')
        check('read-only metadata rendering regression performs no POST', no_mutation())
        report = {'passed': True, 'checks': checks, 'output': str(out), 'fixture': 'synthetic GET-only records, actual native transport and Qt WebChannel'}
        (out / 'research-ui.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps(report, ensure_ascii=False))
    finally:
        window.close()
        QTest.qWait(100)
        fixture.close()


if __name__ == '__main__':
    main()
