"""Native domain choice and auxiliary groups through the real local API handlers."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'domains_ui_smoke.json').read_text(encoding='utf-8'))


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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-domains-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data', controls=True)
    fixture.seed_domains()
    # This scenario exercises two named definitions, independently of new packs
    # registered in the project. Restrict only this disposable fixture copy.
    for definition in fixture.ops.domain_defs.DOMAIN_DIR.glob('*.json'):
        if definition.stem not in ('urban_street', 'warehouse_demo'):
            definition.unlink()
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), sample_session=fixture.descriptor)
    results, steps = [], []
    finished = started = False
    path = '/api/domains'
    count = lambda: sum(route == path for _, route in fixture.requests)
    hidden_count = 0

    def step(name, js, delay=900, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    def version(value, notify=True):
        file = fixture.ops.domain_defs.DOMAIN_DIR / 'warehouse_demo.json'
        data = json.loads(file.read_text())
        data['version'] = value
        temporary = file.with_suffix('.tmp')
        temporary.write_text(json.dumps(data))
        temporary.replace(file)
        if notify:
            fixture.changed('state')

    def failure(status, value):
        fixture.domain_responses[path] = (status, value, 0)
        fixture.changed('state')

    def recover():
        fixture.domain_responses.clear()
        fixture.changed('state')

    step('home connects without domain requests', "check(EfantasDesktop.provider.snapshot().connected,'connected'); location.hash='domains';", before=lambda: results.append({'name': 'no domain GET on startup', 'ok': count() == 0}))
    step('real domain catalog includes urban and warehouse; browse arbitrary target', "check(domains().status==='ready','catalog'); check(domains().value.domains.length===2,'two definitions'); check(domains().selected.id==='urban_street','server default'); document.querySelector('[data-action=domain-inspect][data-id=warehouse_demo]').click(); check(document.querySelector('.domain-detail').textContent.includes('forklift'),'forklift definition'); check(domains().selected.id==='urban_street','browse does not select'); document.querySelector('[data-action=domain-choose]').click();", screenshot='domains-warehouse.png')
    step('draft choice is distinct from absent server query; open sample request', "check(domains().selected.id==='warehouse_demo','choice'); check(!domains().value.current.queryId,'no invented query'); location.hash='search';")
    step('sample confirmation pins domain and version', ("check(!document.querySelector('#sample-review-request').disabled,'can start'); const input=document.querySelector('#sample-control-request'); input.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "; input.dispatchEvent(new Event('input',{bubbles:true})); document.querySelector('#sample-review-request').click(); check(document.querySelector('#sample-command-dialog').open,'open'); check(document.querySelector('#sample-command-dialog').textContent.includes('v1'),'version');"), screenshot='domain-confirm.png')
    step('catalog version change invalidates open confirmation without silently changing draft', "check(domains().selected.version==='1','pinned'); check(document.querySelector('#sample-command-confirm').disabled,'invalidated'); check(!document.querySelector('#sample-confirm-error').hidden,'reason'); document.querySelector('#sample-command-cancel').click(); const select=document.querySelector('#domain-choice'); select.value='warehouse_demo'; select.dispatchEvent(new Event('change',{bubbles:true})); document.querySelector('#sample-review-request').click(); check(document.querySelector('#sample-command-dialog').textContent.includes('v2'),'explicit new version');", delay=1300, before=lambda: version('2'))
    step('server catches a version race after confirmation', "document.querySelector('#sample-command-confirm').click();", delay=0, before=lambda: version('3', notify=False))
    step('409 leaves request draft and idle state intact', ("check(control().outcome==='rejected','rejected'); check(control().session.status==='idle','no start'); check(document.querySelector('#sample-control-request').value.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'draft'); EfantasDesktop.provider.refresh();"), screenshot='domain-version-conflict.png')
    step('select latest version and confirm one request', "check(domains().status==='ready','refresh'); check(domains().selected.version==='2','old draft retained'); const select=document.querySelector('#domain-choice'); select.value='warehouse_demo'; select.dispatchEvent(new Event('change',{bubbles:true})); document.querySelector('#sample-review-request').click(); document.querySelector('#sample-command-confirm').click();")
    step('actual sample API accepts chosen domain and preserves result metadata', "check(control().outcome==='accepted','accepted'); check(control().session.status==='running','running'); location.hash='domains';", delay=2600)
    step('server response identifies the exact selected version', ("check(domains().value.current.queryId,'query exists'); check(domains().value.current.id==='warehouse_demo','actual domain'); check(domains().value.current.version==='3','actual version'); check(document.querySelector('.domain-current').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'server record');"), before=lambda: results.append({'name': 'actual backend preserved selected domain snapshot', 'ok': fixture.ops.STATE['search']['spec_full']['domain_runtime']['domain'] == 'warehouse_demo' and fixture.revision == 1}))
    step('optional error retains catalog with stale state', ("check(domains().status==='unsupported','unsupported'); check(domains().value.domains.length===2,'last catalog'); check(!EfantasDesktop.domains.choice(true).ready,'no request'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'stale'); check(EfantasDesktop.provider.snapshot().connected,'base connected');"), delay=1300, before=lambda: failure(404, {}))
    step('invalid catalog is not reported as empty', "check(domains().status==='invalid','invalid'); check(domains().value.domains.length===2,'retained');", delay=1300, before=lambda: failure(200, {'domains': 'broken'}))
    step('catalog recovers', "check(domains().status==='ready','recovery');", delay=1300, before=recover)

    def broken_definition():
        (fixture.ops.domain_defs.DOMAIN_DIR / 'broken.json').write_text('{invalid')
        fixture.changed('state')
    step('invalid definition excluded by actual loader while valid domains remain', "check(domains().value.invalid.length===1,'excluded'); check(domains().value.domains.length===2,'valid remain'); check(document.querySelector('[data-key=domain-invalid]').textContent.includes('broken.json'),'filename');", delay=1300, before=broken_definition)
    step('small desktop domain layout remains within viewport', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'width'); location.hash='operations';", before=lambda: window.resize(760, 650), screenshot='domains-small.png')

    def groups():
        fixture.seed_aux_groups()
        fixture.changed('state')
    step('actual aux API renders multiple groups and arbitrary subject', "const a=EfantasDesktop.operations.snapshot().aux; check(a.status==='ready','aux ready'); check(a.value.groups.length===2,'groups'); check(document.querySelectorAll('.aux-group').length===2,'group cards'); check(document.querySelector('#main').textContent.includes('forklift'),'subject');", delay=1300, before=groups, screenshot='aux-groups.png')

    def off():
        fixture.ops.CFG.riding_aux = 'off'
        fixture.changed('state')
    step('off describes all groups and preserves distinct last applied auto', ("check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'all groups off'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'applied separate');"), delay=1300, before=off)

    def remember_hidden():
        nonlocal hidden_count
        hidden_count = count()
        fixture.changed('state')
    step('domain polling remains hidden on operations', "check(EfantasDesktop.provider.snapshot().connected,'connected');", delay=1300, before=remember_hidden)
    step('return to domain screen', "location.hash='domains';", before=lambda: results.append({'name': 'hidden domain GET count unchanged', 'ok': count() == hidden_count}))
    step('explicit valid empty catalog clears old rows but retains draft', ("check(domains().status==='ready','ready'); check(domains().value.domains.length===0,'empty'); check(domains().selected.id==='warehouse_demo','draft kept'); check(!document.querySelector('.domain-card'),'old rows gone'); check(document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'empty UI');"), delay=1300, before=lambda: failure(200, {'default_domain': 'urban_street', 'domains': [], 'invalid': [], 'current': None}), screenshot='domains-empty.png')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        posts = [route for method, route in fixture.requests if method == 'POST']
        results.append({'name': 'only the two confirmed sample search attempts mutate', 'ok': posts == ['/api/search', '/api/search'], 'posts': posts})
        window.close()
        fixture.stop()
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(r['ok'] for r in results), 'checks': results, 'requests': fixture.requests}
        (out / 'domains-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const domains=()=>EfantasDesktop.domains.snapshot();const control=()=>EfantasDesktop.controls.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message,domainState:domains(),control:control()}}})())"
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
