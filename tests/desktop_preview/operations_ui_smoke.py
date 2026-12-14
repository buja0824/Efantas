"""Qt and actual merged ops GET handlers, with synthetic metadata and isolated faults."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'operations_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import asyncio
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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-operations-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_operations()
    fixture.start()
    initial_search = json.loads(json.dumps(fixture.ops.STATE['search']))
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
    results, steps = [], []
    finished = started = False
    hidden_count = 0
    aux_path, policy_path = '/api/search/aux', '/api/search/policy'

    def count_operations():
        return sum(path in (aux_path, policy_path) for _, path in fixture.requests)

    def step(name, js, delay=180, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('home works without querying optional operations endpoints', "check(state().connected,'home connected'); check(state().events.length===2,'results'); check(document.querySelector('[href=\"#operations\"]'),'new navigation'); document.querySelector('[href=\"#operations\"]').click();", delay=1300,
         before=lambda: results.append({'name': 'optional endpoints not queried at startup', 'ok': count_operations() == 0}))
    step('real merged backend separates synthetic last start from missing candidate file', ("check(operations().aux.status==='ready','aux'); check(operations().policy.status==='ready','policy'); check(document.querySelector('[data-key=operation-aux]').textContent.includes('sample-riding-candidate'),'candidate'); check(operations().aux.value.applied.mode==='auto','applied'); check(operations().aux.value.inSync===true,'same settings'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "),'missing file'); check(!JSON.stringify(operations()).includes('server-data'),'private path excluded'); check(document.querySelector('[data-key=operation-policy] .operation-priority li strong').textContent==='state_margin','order'); check(!document.querySelector('#main input,#main select,#main textarea'),'no setting controls');"), delay=1000, screenshot='operations-overview.png')
    step('developer details open on demand', "document.querySelector('#operation-aux-details summary').click(); document.querySelector('#operation-policy-details summary').click();")
    step('details distinguish thresholds from probabilities and defaults from current policy', ("check(document.querySelector('#operation-aux-details').open,'aux details'); check(document.querySelector('#operation-policy-details').open,'policy details'); check(document.querySelector('#operation-aux-details').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'zero delta'); check(document.querySelector('#operation-policy-details').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'default scope'); window.auxPanel=document.querySelector('[data-key=operation-aux]'); EfantasDesktop.provider.refresh();"), screenshot='operations-details.png')
    step('snapshot refresh retains expanded details and panel identity', "check(document.querySelector('#operation-aux-details').open,'aux details retained'); check(document.querySelector('#operation-policy-details').open,'default details retained'); check(window.auxPanel===document.querySelector('[data-key=operation-aux]'),'panel node retained');", delay=700)

    def disable_aux():
        fixture.ops.CFG.riding_aux = 'off'
        fixture.changed('state')
    step('SSE refresh shows requested off while last start remains auto', ("check(operations().aux.value.mode==='off','off'); check(operations().aux.value.applied.mode==='auto','previous start unchanged'); check(document.querySelector('[data-key=operation-aux]').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'mismatch');"), before=disable_aux, delay=1100, screenshot='operations-request-mismatch.png')

    def stopped():
        fixture.ops.STATE['search']['status'] = 'stopped'
        fixture.ops.RUNNER.update({'aux_mode': None, 'query_id': None, 'started_at': None, 'channels': None})
        fixture.changed('state')
    step('stopped server clears applied mode, time and channels while keeping requested off', ("check(operations().aux.value.applied.mode==='','cleared mode'); check(operations().aux.value.applied.startedAt==='','cleared time'); check(document.querySelector('[data-key=operation-aux]').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'no record'); check(!document.querySelector('[data-key=application-summary]').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'no false match'); check(operations().aux.value.mode==='off','request remains');"), before=stopped, delay=1100, screenshot='operations-stopped.png')

    def applied_off():
        fixture.ops.STATE['search']['status'] = 'running'
        fixture.ops.RUNNER.update({'gen': 2, 'aux_mode': 'off', 'query_id': 'fixture-search', 'started_at': '2026-09-09 00:02:00', 'channels': ['fixture']})
        fixture.changed('state')
    step('new last-start record agrees with request and both endpoint generations', ("check(operations().aux.value.generation===2&&operations().policy.value.generation===2,'new generation'); check(document.querySelector('[data-key=application-summary]').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'agreement'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + "),'liveness distinction');"), before=applied_off, delay=1100)

    synthetic_candidate = {'kind': 'clip', 'candidate_id': 'sample-next-candidate', 'text_emb': [[0, 1], [1, 0]],
                           'approved_by': _KO['text_009']}
    def candidate_file(approved=True):
        document = dict(synthetic_candidate)
        if not approved:
            del document['approved_by']
        path = fixture.data_dir / 'synthetic-candidate.json'
        path.write_text(json.dumps(document, ensure_ascii=False))
        fixture.ops.CFG.aux_candidate = str(path)
        fixture.changed('state')
    step('actual loader validates temporary candidate separately from attached candidate', ("check(operations().aux.value.candidate.ok,'candidate passed'); check(operations().aux.value.attached.id==='sample-riding-candidate','old attached ID'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'candidate mismatch');"), before=candidate_file, delay=1100)
    step('actual loader rejects unapproved temporary candidate with a path-free reason', ("check(!operations().aux.value.candidate.ok,'unapproved'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + "),'reason'); check(!JSON.stringify(operations()).includes('synthetic-candidate.json'),'no file path');"), before=lambda: candidate_file(False), delay=1100)

    def different_generation():
        policy = json.loads(json.dumps(asyncio.run(fixture.ops.api_policy_get())))
        policy['generation'] += 1
        fixture.operation_responses[policy_path] = (200, policy, 0)
        fixture.changed('state')
    step('separate GETs at different generations cannot appear as one execution snapshot', "check(document.querySelector('[data-key=operation-snapshot-warning]'),'cross endpoint warning');", before=different_generation, delay=1100, screenshot='operations-generation-mismatch.png')

    def legacy():
        aux = asyncio.run(fixture.ops.api_aux_get())
        fixture.operation_responses[aux_path] = (200, {k: aux[k] for k in ('configured', 'enabled', 'compound', 'runner_mode', 'attached')}, 0)
        policy = asyncio.run(fixture.ops.api_policy_get())
        fixture.operation_responses[policy_path] = (200, {k: policy[k] for k in ('active', 'query_id', 'policy', 'cooldown_s', 'keys', 'default')}, 0)
        fixture.changed('state')
    step('legacy backend remains readable without invented application or candidate validation', ("check(operations().aux.status==='ready'&&operations().policy.status==='ready','legacy readable'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + "),'missing extension'); check(!document.querySelector('[data-key=operation-snapshot-warning]'),'unknown generation not zero');"), before=legacy, delay=1100)

    def reorder():
        fixture.operation_responses.clear()
        fixture.ops.STATE['search']['spec_full']['report_policy'] = {'priority': ['size', 'recent_match'], 'object_class_order': ['bus']}
        fixture.changed('state')
    step('new policy preserves server descriptions and warns about unused class order', ("check(document.querySelector('[data-key=operation-policy] .operation-priority li strong').textContent==='size','new first criterion'); check(document.querySelector('[data-key=operation-policy]').textContent.includes(" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + "),'class order inactive');"), before=reorder, delay=1100)

    def unsupported():
        fixture.operation_responses[aux_path] = (404, {'error': 'older-server'}, 0)
        fixture.changed('state')
    step('missing optional endpoint keeps other panel and main connection healthy', ("check(operations().aux.status==='unsupported','unsupported'); check(operations().policy.status==='ready','policy remains'); check(state().connected,'main healthy'); check(document.querySelector('[data-key=operation-aux]').textContent.includes(" + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + "),'last value identified'); check(document.querySelector('[data-key=operation-aux]').textContent.includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'stale warning');"), before=unsupported, delay=1100, screenshot='operations-unsupported.png')

    def malformed():
        fixture.operation_responses[policy_path] = (200, {'active': 'yes', 'policy': []}, 0)
        fixture.changed('state')
    step('malformed policy retains last valid policy without fabricating defaults', "check(operations().policy.status==='invalid','invalid'); check(operations().policy.value.policy.priority[0]==='size','retained'); check(state().connected,'main unaffected');", before=malformed, delay=1100)

    def recover():
        fixture.operation_responses.clear()
        fixture.changed('state')
    step('valid optional responses recover independently', "check(operations().aux.status==='ready','aux recovered'); check(operations().policy.status==='ready','policy recovered');", before=recover, delay=1100)

    def unavailable():
        fixture.operation_responses[aux_path] = (503, {}, 0)
        fixture.operation_responses[policy_path] = (403, {}, 0)
        fixture.changed('state')
    step('permission and temporary server errors have distinct messages', ("check(operations().aux.status==='offline','temporary error'); check(operations().policy.status==='denied','denied'); check(document.querySelector('[data-key=operation-policy]').textContent.includes(" + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + "),'permission explanation');"), before=unavailable, delay=1100)

    def empty():
        fixture.operation_responses.clear()
        fixture.ops.STATE['search'] = None
        fixture.ops.CFG.aux_candidate = None
        fixture.ops.RUNNER.update({'aux_mode': None, 'query_id': None, 'started_at': None, 'channels': None})
        fixture.changed('state')
    step('valid empty state clears previous attachment and current policy', ("check(operations().aux.value.attached===null,'clear candidate'); check(operations().policy.value.policy===null,'clear policy'); check(!document.querySelector('[data-key=operation-aux]').textContent.includes('sample-riding-candidate'),'no stale candidate'); check(document.querySelector('[data-key=operation-policy]').textContent.includes(" + _ko_json.dumps(_KO['text_017'], ensure_ascii=False) + "),'empty policy'); check(state().events.length===2,'results retained');"), before=empty, delay=1100, screenshot='operations-empty.png')

    def malicious():
        fixture.ops.STATE['search'] = json.loads(json.dumps(initial_search))
        fixture.ops.STATE['search']['spec_full']['query_id'] = 'other-query'
        fixture.ops.STATE['search']['spec_full']['aux_groups']['riding']['candidate_id'] = '<img src=x onerror=window.injected=true>'
        fixture.ops.STATE['search']['spec_full']['report_policy'] = {'priority': ['<script>'], 'object_class_order': ['<img>']}
        fixture.changed('state')
    step('escaped server text and a different query are shown honestly', ("check(!window.injected,'no injection'); check(!document.querySelector('#main img,#main script'),'no injected tags'); check(document.querySelector('.operation-warning').textContent.includes(" + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + "),'mismatch warning'); check(document.querySelector('[data-key=operation-aux]').textContent.includes('<img src=x'),'text retained');"), before=malicious, delay=1100)

    def slow():
        fixture.operation_responses[aux_path] = (200, {'late': True}, 1.2)
        fixture.operation_responses[policy_path] = (200, {'late': True}, 1.2)
    step('start delayed optional reads', "EfantasDesktop.provider.refresh();", before=slow)
    step('navigate away while optional requests are in flight', "document.querySelector('[href=\"#results\"]').click(); window.lastOperations=JSON.stringify(operations());", delay=200)
    step('late responses cannot replace hidden screen data', "check(JSON.stringify(operations())===window.lastOperations,'late response ignored'); check(document.querySelector('.result-list'),'result screen remains'); EfantasDesktop.provider.refresh();", delay=1600,
         before=lambda: fixture.operation_responses.clear())

    def remember_hidden():
        nonlocal hidden_count
        hidden_count = count_operations()
        fixture.changed('state')
    step('base refresh and SSE do not poll hidden operations screen', "check(state().connected,'results remain connected');", delay=1200, before=remember_hidden)
    step('return to operations obtains fresh data', "document.querySelector('[href=\"#operations\"]').click();", before=lambda: results.append({'name': 'optional GET count unchanged while hidden', 'ok': count_operations() == hidden_count}))
    step('small desktop layout and renderer network boundary', "check(operations().aux.status==='ready','fresh on return'); check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no horizontal overflow'); check(performance.getEntriesByType('resource').every(e=>!/^https?:/.test(e.name)),'renderer stays local');", delay=900, before=lambda: window.resize(760, 650), screenshot='operations-small.png')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        # While the home is open, the app's common-analysis readers ask this legacy
        # fixture for /api/v1/capabilities; it answers 405, so no other v1 read follows.
        # api_ui_smoke allows the same startup metadata read.
        allowed = {'/api/home', '/api/state', '/api/stream', '/api/device', '/api/device/config', '/api/device/inputs',
                   '/api/runtime', '/api/models/io', '/api/llm/capabilities', '/api/llm/status', '/api/sllm/capabilities',
                   '/api/v1/capabilities', aux_path, policy_path}
        unexpected=[(method,path) for method,path in fixture.requests if not (method == 'GET' and (path.split('?',1)[0] in allowed or path.startswith('/api/events/')))]
        results.append({'name': 'only allowlisted operation and startup metadata GETs, zero mutation requests', 'ok': not unexpected, 'unexpected': unexpected})
        requests = list(window.api_client.requests)
        window.close()
        fixture.stop()
        results.append({'name': 'no external socket, child process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': requests, 'sample_root': str(fixture.data_dir)}
        (out / 'operations-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const operations=()=>EfantasDesktop.operations.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
        next_step() if ok else finish('page load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(60000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
