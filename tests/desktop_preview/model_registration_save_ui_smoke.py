"""Model registration in Qt with actual API writes to a temporary registry."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_registration_save_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT
from registration_fixture import seed_registration

spec = importlib.util.spec_from_file_location('efantas_preview', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-registration-save-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    fixture = SampleServer(out / 'server-data')
    fixture.seed_models()
    seed_registration(fixture, writes=True)
    before_cards = {p.name: p.read_bytes() for p in fixture.ops.R.CARDS_DIR.glob('*.json')}
    fixture.start()
    app.setQuitOnLastWindowClosed(False)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_registration=True)
    results, steps = [], []
    finished = started = False

    def step(name, js, delay=800, before=None, screenshot=None):
        steps.append((name, js, delay, before, screenshot))

    step('registration workspace opens with explicit write capability', "check(EfantasDesktop.provider.snapshot().connected,'connected'); check(draft().canRegister,'write enabled'); location.hash='models';")
    step('prepare a new model without writing', "click('registration-open'); edit('name','sample/registered-from-app'); click('registration-prepare');")
    step('final confirmation identifies card and server', "check(draft().preparation.status==='ready',JSON.stringify(draft().preparation)); click('registration-review'); check(draft().confirmation,'confirmation'); check(document.querySelector('.registration-confirm').textContent.includes('hf:sample/registered-from-app'),'card'); document.querySelector('.registration-confirm').scrollIntoView();", screenshot='registration-confirm.png')
    step('editing invalidates confirmation before any registration', ("edit('note'," + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + "); check(draft().confirmation===null,'invalidated'); check(!EfantasDesktop.registration.submit(true),'cannot submit old confirmation'); click('registration-prepare');"))
    step('submit exactly once after fresh confirmation', "click('registration-review'); click('registration-submit'); check(draft().command.busy,'busy'); check(!EfantasDesktop.registration.submit(true),'duplicate suppressed');", delay=700)
    step('actual card is saved and model list refreshes', ("check(draft().command.outcome==='saved',JSON.stringify(draft().command)); check(EfantasDesktop.models.snapshot().value.cards.some(x=>x.id==='hf:sample/registered-from-app'),'card in list'); check(draft().preparation.result===null,'old preparation cleared'); check(document.querySelector('.registration-command').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + "),'result'); document.querySelector('.registration-command').scrollIntoView();"), delay=1100, screenshot='registration-saved.png')
    step('registered card navigation works', "click('registration-existing','.registration-command'); check(EfantasDesktop.models.snapshot().selected==='hf:sample/registered-from-app','card selected'); click('registration-open'); click('registration-prepare');")
    step('duplicate card offers view instead of another write', "check(draft().preparation.result.exists,'exists'); check(!document.querySelector('[data-action=registration-review]'),'no write action'); check(!EfantasDesktop.registration.review(true),'native UI guard');")

    def fetched_time():
        fixture.registration_fetched_at = '2026-09-16 10:00:00'
    def change_fetched_time():
        fixture.registration_before_register = lambda: setattr(fixture, 'registration_fetched_at', '2026-09-16 10:00:01')
    step('prepare registration with volatile source timestamp', "edit('name','sample/timestamp-stable'); click('registration-prepare');", before=fetched_time)
    step('send confirmed registration after only fetch timestamp changes', "check(draft().preparation.status==='ready','ready'); click('registration-review'); click('registration-submit');", before=change_fetched_time)
    step('timestamp-only change remains a valid registration', "check(draft().command.outcome==='saved',JSON.stringify(draft().command)); check(!draft().command.unresolved,'definite save'); check(draft().command.card_id==='hf:sample/timestamp-stable','same candidate');")

    def lost_reply():
        fixture.registration_fetched_at = None
        fixture.registration_before_register = None
        fixture.registration_drop = True
        fixture.registration_lookup_response = (404, {'state':'unknown','known':False,'saved':'unknown'}, 0)
    step('prepare the next card for lost reply recovery', "edit('name','sample/recover-registration'); click('registration-save'); click('registration-prepare');", before=lost_reply)
    step('send a registration whose response will be lost', "click('registration-review'); click('registration-submit');")
    step('unknown receipt does not resubmit or unlock registration', "check(draft().command.unresolved && !draft().command.busy,JSON.stringify(draft().command)); check(!EfantasDesktop.registration.submit(true),'no retry'); check(!EfantasDesktop.registration.prepare(true),'no new write'); check(document.querySelector('.registration-fields').disabled,'input locked'); location.hash='results';", delay=1000)
    def check_pending():
        assert window.connection_blocker(), 'workspace must remain until receipt resolves'
        records = list((out / 'profile').glob('pending-registration-*.json'))
        assert len(records) == 1
        assert 'prepare_token' not in records[0].read_text()
        assert fixture.ops.R.load('hf:sample/recover-registration'), 'API really saved before losing response'
    # Home is the common-analysis entry since the workbench redesign; device
    # workflow screens carry the reminder of a pending device command instead.
    step('workflow screens point to unresolved registration', ("check(EfantasDesktop.workflow().commands.some(x=>x?.action==='register_model' && x.unresolved),'workflow command'); const advice=EfantasWorkflow.next(EfantasDesktop.workflow()); check(advice.id==='pending' && advice.route==='models','pending advice'); const reminder=document.querySelector('#main .workflow-pending'); check(reminder && reminder.querySelector('a').hash==='#models','reminder destination'); check(reminder.textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'reminder status'); reminder.scrollIntoView({block:'center'});"), before=check_pending, screenshot='registration-pending-reminder.png')
    def reopen():
        nonlocal window
        window.close()
        fixture.registration_drop = False
        fixture.registration_lookup_response = None
        window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_registration=True)
        window.show()
    step('reopen app and recover command through GET', "check(EfantasDesktop.provider.snapshot().connected,'reconnected'); location.hash='models';", before=reopen, delay=1700)
    step('recovered result is saved without repeating POST', "check(draft().command.outcome==='saved',JSON.stringify(draft().command)); check(draft().command.card_id==='hf:sample/recover-registration','correct recovery'); check(!draft().command.unresolved,'resolved'); click('registration-open'); check(draft().draft.name==='sample/recover-registration','draft retained');")
    def small():
        assert not window.connection_blocker(), 'resolved command releases workspace'
        assert not list((out / 'profile').glob('pending-registration-*.json'))
        window.resize(760,650)
    step('small window keeps result and fields within viewport', "check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow'); document.querySelector('.registration-command').scrollIntoView();", before=small, screenshot='registration-small.png')

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            results.append({'name':'harness', 'ok':False, 'error':str(error)})
        results.append({'name':'no renderer console errors', 'ok':not window.page.console_errors, 'errors':window.page.console_errors})
        writes = [(method,path) for method,path in fixture.requests if method == 'POST' and path == '/api/models/registration']
        results.append({'name':'three explicit registration attempts and no recovery POST', 'ok':len(writes)==3, 'writes':len(writes)})
        results.append({'name':'only GET, preparation and registration routes used', 'ok':all(method=='GET' or path in ('/api/models/registration/prepare','/api/models/registration') for method,path in fixture.requests)})
        results.append({'name':'original cards unchanged', 'ok':all((fixture.ops.R.CARDS_DIR/name).read_bytes()==data for name,data in before_cards.items())})
        results.append({'name':'three new cards saved including timestamp-stable registration', 'ok':bool(fixture.ops.R.load('hf:sample/registered-from-app')) and bool(fixture.ops.R.load('hf:sample/recover-registration')) and bool(fixture.ops.R.load('hf:sample/timestamp-stable'))})
        window.close()
        fixture.stop()
        results.append({'name':'no external socket, process or model call', 'ok':not fixture.blocked, 'blocked':fixture.blocked})
        report = {'passed':all(item['ok'] for item in results), 'checks':results, 'requests':fixture.requests}
        (out / 'model-registration-save-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'passed':report['passed'], 'checks':len(results), 'failures':[item for item in results if not item['ok']], 'output':str(out)}, ensure_ascii=False), flush=True)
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
            source = """JSON.stringify((()=>{
              const check=(ok,msg)=>{if(!ok)throw Error(msg)};
              const draft=()=>EfantasDesktop.registration.snapshot();
              const panel=()=>document.querySelector('.model-registration').textContent;
              const click=(action,scope='')=>document.querySelector(scope+' [data-action="'+action+'"]').click();
              const edit=(field,value)=>{const input=document.querySelector('#registration-'+field); input.value=value; input.dispatchEvent(new Event(input.tagName==='SELECT'?'change':'input',{bubbles:true}));};
              try {""" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(value):
                result = json.loads(value) if value else {'ok':False, 'error':'no renderer result'}
                results.append({'name':name, **result})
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
    QTimer.singleShot(70000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
