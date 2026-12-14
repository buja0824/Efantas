"""Native dialog -> synthetic LLM -> proposal -> real desktop draft; no backend writes."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'assistant_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import sys
import tempfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit
from sample_server import SampleServer, ROOT
from test_assistant import ProviderServer, answer, calls

spec = importlib.util.spec_from_file_location('host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-assistant-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    # Python 3.12 may run uname -p on its first processor() access. Warm the
    # read-only host fact before the sample server forbids subprocess calls.
    platform.processor()
    fixture = SampleServer(out / 'server')
    fixture.seed_configuration()
    fixture.start()
    llm = ProviderServer()
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=f'http://127.0.0.1:{fixture.port}', allow_search=True)
    client = window.assistant_client
    client.protocol.PROVIDERS = {k: (v[0], llm.origin + '/' + k) for k, v in client.protocol.PROVIDERS.items()}
    steps, checks = [], []
    started = finished = False

    def step(name, js, before=None, delay=650, screenshot=None):
        steps.append((name, js, before, delay, screenshot))

    def login():
        assert client.dialog is not None
        client.dialog.findChild(QLineEdit,'chat-model').setText('fixture-model')
        client.dialog.findChild(QLineEdit,'chat-key').setText('sk-ui-fake-only')
        client.dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        assert client.dialog is None
        llm.add(calls('openai', [('read_app_context', {}), ('propose_app_action', {'page': 'search', 'request': _KO['text_001'], 'reason': _KO['text_002']})]))
        llm.add(answer('openai', _KO['text_003']))

    step('bottom workflow and right assistant share the desktop', "check(EfantasDesktop.ready,'app');check(EfantasPlatform.assistantApi,'native bridge');const main=rect('#main'),panel=rect('#assistant-panel'),flow=rect('#workflow-progress');check(panel.left>=main.right-1,'right sidebar');check(flow.top>=main.bottom-1,'bottom progress');check(document.querySelector('#workflow-progress .work-guidance')&&document.querySelector('#workflow-progress .work-terminal'),'guidance and process log');document.querySelector('#assistant-connect').click();", delay=1600, screenshot='assistant-home.png')
    step('native credentials connect without entering the renderer', ("check(!EfantasPlatform.assistantApi.configure&&!EfantasPlatform.assistantApi.key,'no credential interface');check(document.querySelector('#assistant-status').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'not yet verified');document.querySelector('#assistant-input').value=" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ";document.querySelector('#assistant-send').click();"), before=login)
    step('LLM proposes without executing and generated markup stays text', ("check(document.querySelectorAll('.assistant-message.proposal').length===1,'proposal');check(!document.querySelector('.assistant-message img'),'no markup');check(!window.compromised,'no script');check(!document.querySelector('#assistant-messages').textContent.includes('sk-ui-fake-only'),'no key');check(document.querySelector('#assistant-status').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + "),'verified');check(location.hash!=='#search','not navigated automatically');document.querySelector('.assistant-message.proposal button').click();"), delay=1100, screenshot='assistant-proposal.png')
    step('click fills existing draft without a search command', ("check(location.hash==='#search','search page');check(document.querySelector('#new-search-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft filled');check(!document.querySelector('dialog[open]'),'no execution review auto opened');check(document.querySelector('#navigation [data-route=search]').getAttribute('aria-current')==='page','navigation follows');check(document.querySelector('#assistant-messages').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + "),'app acknowledgment');"), screenshot='assistant-draft.png')
    step('new conversation clears proposals and keeps API connection', "document.querySelector('#assistant-new').click();")
    step('Claude uses the same panel', ("check(!document.querySelector('.assistant-message'),'fresh conversation');document.querySelector('#assistant-input').value=" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ";document.querySelector('#assistant-send').click();"), before=lambda: (client.configure('claude', 'fixture-claude', 'sk-claude-fake-only'), llm.add(answer('claude', _KO['text_009']))))
    step('Claude response and draft survive role changes', ("check(document.querySelector('#assistant-provider').textContent.includes('Claude'),'provider');check(document.querySelector('#assistant-messages').textContent.includes(" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + "),'reply');EfantasDesktop.workspace.select('researcher');check(document.querySelector('#new-search-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft preserved');"), screenshot='assistant-claude.png')
    step('narrow screen can dismiss assistant and retain bottom workflow', "document.querySelector('#assistant-hide').click();check(document.querySelector('#assistant-panel').hidden,'hidden');check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no main overflow');const flow=rect('#workflow-progress');check(flow.height>0&&flow.bottom<=innerHeight,'bottom reachable '+JSON.stringify({top:Math.round(flow.top),bottom:Math.round(flow.bottom),height:innerHeight}));document.querySelector('#assistant-toggle').click();check(!document.querySelector('#assistant-panel').hidden,'reopened');", before=lambda: window.resize(760,680), screenshot='assistant-small.png')
    step('active assistant composer fits after the Dockview repaint', "const send=rect('#assistant-send'),panel=rect('#assistant-panel');check(send.height>0&&send.top>=panel.top&&send.bottom<=panel.bottom+1,'send button reachable: '+JSON.stringify({send,panel,viewport:{width:innerWidth,height:innerHeight},mode:EfantasWorkbenchShell.snapshot().responsiveMode,height:document.querySelector('#assistant-panel').dataset.paneHeight,scroll:document.querySelector('#assistant-panel').scrollTop}));",delay=700)
    step('assistant can propose preparing a one sentence plan', ("document.querySelector('#assistant-new').click();document.querySelector('#assistant-input').value=" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ";document.querySelector('#assistant-send').click();"), before=lambda: (llm.add(calls('claude', [('propose_app_action', {'page':'progress','request':_KO['text_011'],'reason':_KO['text_012']})])), llm.add(answer('claude', _KO['text_013']))))
    step('progress proposal only prepares the plan after a click', "check(location.hash!=='#progress','not automatic');document.querySelector('.assistant-message.proposal button').click();", delay=1000)
    step('assistant handoff preserves the request without deploying', ("check(location.hash==='#progress','progress');check(document.querySelector('#prompt-request').value===" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ",'request kept');const state=EfantasDesktop.flow.snapshot();check(['question','review','error'].includes(state.phase),'preparation needs a choice, review or a reported error');check(!state.active&&!state.loading,'no automatic execution');if(state.phase==='error')check(!!state.message,'missing preparation is explained');"), delay=1200)
    step('switch to shared result analysis', "document.querySelector('.assistant-secondary-options').open=true;document.querySelector('[name=assistant-purpose][value=analysis]').click();",before=lambda:llm.add(answer('claude',_KO['text_014'])))
    step('analysis shows bounded evidence before explicit send', ("check(document.querySelector('#assistant-context').textContent.includes('analysis'),'evidence preview');check(document.querySelector('#assistant-routing').textContent.includes(" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "),'server separate');document.querySelector('#assistant-input').value=" + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + ";document.querySelector('#assistant-send').click();"))
    step('shared analysis receives a real provider-format response', ("check(document.querySelector('#assistant-messages').textContent.includes(" + _ko_json.dumps(_KO['text_017'], ensure_ascii=False) + "),'reply');check(document.querySelector('[name=assistant-purpose][value=analysis]').checked,'purpose');"),delay=1000,screenshot='assistant-analysis.png')
    step('disconnect clears conversation and credentials', "document.querySelector('.assistant-secondary-options').open=true;document.querySelector('#assistant-disconnect').click();")
    step('disconnected panel is ready for another provider', "check(!document.querySelector('.assistant-message'),'conversation cleared');check(document.querySelector('#assistant-send').disabled,'send disabled');check(!Object.values(localStorage).join().includes('sk-ui-fake-only'),'no persisted key');")

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        checks.extend([
            {'name': 'no renderer errors', 'ok': not window.page.console_errors, 'errors': window.page.console_errors},
            {'name': 'no backend writes', 'ok': all(method == 'GET' for method, path in fixture.requests)},
            {'name': 'no external device or model calls', 'ok': not fixture.blocked},
            {'name': 'native key cleared', 'ok': not client.key},
            {'name': 'both API formats exercised', 'ok': {r[0] for r in llm.requests} == {'/openai', '/claude'}},
        ])
        window.close()
        fixture.stop()
        llm.close()
        report = {'passed': all(c['ok'] for c in checks), 'checks': checks, 'output': str(out)}
        (out / 'assistant-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'failures': [c for c in checks if not c['ok']], 'output': str(out)}, ensure_ascii=False), flush=True)
        app.exit(0 if report['passed'] else 1)

    def next_step():
        if not steps:
            finish()
            return
        name, source, before, delay, screenshot = steps.pop(0)
        if before:
            try:
                before()
            except Exception as exc:
                finish(exc)
                return
        def run():
            js = "JSON.stringify((()=>{const check=(v,m)=>{if(!v)throw Error(m)};const rect=s=>document.querySelector(s).getBoundingClientRect();try{" + source + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(raw):
                result = json.loads(raw) if raw else {'ok': False, 'error': 'no renderer result'}
                checks.append({'name': name, **result})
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
            window.page.runJavaScript(js, done)
        QTimer.singleShot(delay, run)

    def loaded(ok):
        nonlocal started
        if started:
            return
        started = True
        next_step() if ok else finish('page load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(40000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
