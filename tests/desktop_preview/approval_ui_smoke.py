"""Desktop approval controls against temporary real API writes; capability comes from the backend."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'approval_ui_smoke.json').read_text(encoding='utf-8'))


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
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-approval-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    from approval_fixture import seed_approval
    from promotion_fixture import CARD_ID
    seed_approval(fixture)
    fixture.start()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_promotion=True)
    results, steps = [], []
    finished = started = False

    def step(name, js, delay=850, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('open library on an opted-in desktop window', "check(EfantasDesktop.provider.snapshot().connected,'home');location.hash='models';")
    step('select candidate', "EfantasDesktop.models.select('hf:sample/leaf-attributes');")
    step('open promotion review', "document.querySelector('[data-action=promotion-open]').click();")
    step('old server permits draft editing but not approval', ("check(review().status==='ready','review ready'); check(document.querySelector('[data-action=promotion-confirm]').disabled,'old server gated'); const name=document.querySelector('#promotion-field-name'); name.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ";name.dispatchEvent(new Event('input',{bubbles:true})); const by=document.querySelector('#promotion-by'); by.value=" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ';by.dispatchEvent(new Event(\'input\',{bubbles:true})); document.querySelector(\'[data-promotion-condition="0"]\').click(); document.querySelector(\'[data-promotion-condition="1"]\').click(); document.querySelector(\'.promotion-editor\').scrollIntoView();'),screenshot='approval-old-server.png')

    def advertise():
        fixture.approval_marker=None
        fixture.changed('device')
    step('actual backend capability enables confirmation and preserves user draft through refresh', ("check(!document.querySelector('[data-action=promotion-confirm]').disabled,'ready to confirm');check(document.querySelector('#promotion-field-name').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft preserved'); document.querySelector('[data-action=promotion-confirm]').click();"),delay=1300,before=advertise)
    step('confirmation pins the chosen scope, evidence and limits; acknowledgement required', ("check(document.querySelector('#promotion-dialog').open,'dialog');const text=document.querySelector('#promotion-dialog').textContent;for(const s of [" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'sample-report-day','sample-report-night','UI test only'," + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "])check(text.includes(s),s);check(document.querySelector('#promotion-save').disabled,'needs acknowledgement');document.querySelector('#promotion-accept').click();check(!document.querySelector('#promotion-save').disabled,'can save');"),screenshot='approval-confirm.png')

    def mutate():
        card=fixture.ops.R.load(CARD_ID);card['known_limits'].append(_KO['text_003']);fixture.ops.R.save(card);fixture.changed('device')
    step('changed card disables an open confirmation', ("check(document.querySelector('#promotion-save').disabled,'invalidated');check(!document.querySelector('#promotion-confirm-error').hidden,'warning');document.querySelector('[data-action=promotion-confirm-cancel]').click();check(document.querySelector('[data-action=promotion-confirm]').disabled,'must rebase'); document.querySelector('[data-action=promotion-rebase]').click();check(document.querySelector('#promotion-field-name').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',\'keep declaration\');check(!document.querySelector(\'[data-promotion-condition="0"]\').checked,\'reselect evidence\');document.querySelector(\'[data-promotion-condition="0"]\').click();document.querySelector(\'[data-promotion-condition="1"]\').click();'),delay=1300,before=mutate)
    step('narrow editor and confirmation fit; save only after acknowledgement', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'editor width');document.querySelector('[data-action=promotion-confirm]').click();check(document.querySelector('#promotion-dialog').scrollWidth<=document.querySelector('#promotion-dialog').clientWidth+1,'dialog width');document.querySelector('#promotion-accept').click();document.querySelector('#promotion-save').click();",before=lambda:window.resize(760,650))
    step('actual API saves candidate-to-canary and the app shows stored stage separately', ("check(control().outcome==='saved','saved');check(review().value.stage==='canary','card refresh');check(document.querySelector('.promotion-command-status').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'not deployed');check(document.querySelector('#promotion-field-name').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft after save');"),delay=1300,screenshot='approval-saved.png')

    def verify_first():
        card=fixture.ops.R.load(CARD_ID)
        results.append({'name':'one real POST saved exact edited profile, selected evidence and reviewer','ok':len(fixture.approval_posts)==1 and card['promotion']['stage']=='canary' and card['promotion']['profile']['name']==_KO['text_001'] and card['promotion']['by']==_KO['text_002'] and len(card['promotion']['gate_g2']['conditions'])==2})
    step('prepare next stage with a fresh review', "document.querySelector('[data-action=promotion-rebase]').click();document.querySelector('[data-promotion-condition=\"0\"]').click();document.querySelector('[data-promotion-condition=\"1\"]').click();document.querySelector('[data-action=promotion-confirm]').click();document.querySelector('#promotion-accept').click();",before=verify_first)

    def drop_reply():
        fixture.approval_drop=True;fixture.approval_lookup_missing=True
    step('send second stage once with a simulated lost reply', "document.querySelector('#promotion-save').click();",before=drop_reply)
    step('unknown result blocks a new command and does not claim failure or retry', "check(control().unresolved,'unresolved');check(control().outcome==='unknown','unknown');check(document.querySelector('[data-action=promotion-confirm]').disabled,'no duplicate');",delay=1400,screenshot='approval-unknown.png')
    step('renderer reload preserves native pending state and declaration draft', "location.reload();")
    step('reloaded view keeps pending operation', "check(control().unresolved,'pending survives reload');location.hash='models';")
    step('open review again', "EfantasDesktop.models.select('hf:sample/leaf-attributes');document.querySelector('[data-action=promotion-open]').click();")

    def allow_lookup():
        fixture.approval_lookup_missing=False
    step('read receipt recovery without another approval POST', "EfantasDesktop.promotionControl.connect();",before=allow_lookup)
    step('receipt resolves to stored promoted stage', "check(control().outcome==='saved','recovered');check(!control().unresolved,'resolved');check(review().value.stage==='promoted','promoted record');",delay=2200,screenshot='approval-recovered.png')
    step('two explicit approvals produced exactly two posts', "check(EfantasDesktop.provider.snapshot().connected,'base connection');",before=lambda:results.append({'name':'no automatic POST retries; each stage approved once','ok':len(fixture.approval_posts)==2}))

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name': 'harness', 'ok': False, 'error': str(error)})
        results.append({'name': 'no renderer console errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors})
        results.append({'name': 'only promotion POST is allowed', 'ok': all(method == 'GET' or (method == 'POST' and path.startswith('/api/promotion/')) for method, path in fixture.requests)})
        requests = list(window.api_client.requests)
        window.close()
        try:
            fixture.stop()
        except Exception as error:
            results.append({'name': 'fixture shutdown', 'ok': False, 'error': str(error)})
        results.append({'name': 'no external socket, process or model call', 'ok': not fixture.blocked, 'blocked': fixture.blocked})
        report = {'passed': all(item['ok'] for item in results), 'checks': results, 'requests': requests, 'approval_requests': list(window.promotion_client.requests), 'atomic_marker_is_test_double': False}
        (out / 'approval-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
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
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const review=()=>EfantasDesktop.promotion.snapshot();const control=()=>EfantasDesktop.promotionControl.snapshot();try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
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
    QTimer.singleShot(80000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
