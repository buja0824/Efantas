"""Real Qt F5/draft isolation and synthetic loopback send outcomes. No cloud API."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'assistant_draft_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
import os
from pathlib import Path
import time
import traceback

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


class DraftFixture(SetupFixture):
    assistant_result = 'success'
    assistant_delay = .12

    def dispatch(self, method, path, headers, body):
        if method == 'POST' and path == '/fixture-assistant':
            self.requests.append({'method': method, 'path': path})
            time.sleep(self.assistant_delay)
            if self.assistant_result == 'failure':
                return 503, {'error': {'message': 'Synthetic reply failure'}}
            return 200, {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
                        'content': [{'type': 'output_text', 'text': 'Synthetic response. No real LLM was called.'}]}]}
        return super().dispatch(method, path, headers, body)


class Audit:
    def __init__(self, app, host, fixture, folder, *, writable=True):
        self.app, self.fixture, self.folder = app, fixture, folder
        self.window = host.PreviewWindow(korean_profile(folder/'profile'), api_url=fixture.origin, allow_search=writable)
        self.window.compatibility_client.close()
        self.window.resize(1280, 800)
        self.window.show()
        self.wait(lambda: self.js('return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!document.querySelector("#assistant-input")'))
        self.wait(lambda: bool(self.js('return document.querySelector("#assistant-provider").textContent')))
        self.js('EfantasWorkbenchShell.show("assistant",true);return true')

    def wait(self, predicate, seconds=15):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(25)
        raise AssertionError('Draft UI condition timed out')

    def js(self, code):
        values = []
        self.window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())', values.append)
        self.wait(lambda: bool(values), 6)
        value = json.loads(values[0] or '{}')
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def text(self, value):
        self.js('const e=document.querySelector("#assistant-input");e.value='+json.dumps(value)+';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def input(self):
        return self.js('return document.querySelector("#assistant-input").value')

    def click(self, selector):
        point = self.js('const n=document.querySelector('+json.dumps(selector)+');if(!n||n.disabled||n.hidden)throw Error("Unavailable control");'
            'const chain=[];for(let p=n.parentElement;p;p=p.parentElement)chain.push(p);'
            'for(const p of chain.reverse()){const s=getComputedStyle(p),r=n.getBoundingClientRect(),a=p.getBoundingClientRect();'
            'if(["auto","scroll"].includes(s.overflowY))p.scrollTop+=r.top-a.top-(a.height-r.height)/2;}'
            'const r=n.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}')
        zoom = self.window.view.zoomFactor()
        QTest.mouseClick(self.window.view.focusProxy() or self.window.view, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(round(point['x']*zoom), round(point['y']*zoom)))
        QTest.qWait(50)

    def refresh(self):
        scope = self.window.assistant_client.draft_scope
        self.js('window.__draftBeforeF5=true;return true')
        QTest.keyClick(self.window.view.focusProxy() or self.window.view, Qt.Key.Key_F5)
        self.wait(lambda: self.js('return !window.__draftBeforeF5&&!!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!document.querySelector("#assistant-input")'))
        self.wait(lambda: self.js('return !!document.querySelector("#assistant-provider").textContent'))
        assert self.window.assistant_client.draft_scope == scope, 'F5 replaced the native draft scope'
        self.js('EfantasWorkbenchShell.show("assistant",true);return true')

    def stored(self):
        return self.js('return Object.keys(sessionStorage).filter(k=>k.startsWith(EfantasAssistantDraft.PREFIX)).map(k=>JSON.parse(sessionStorage.getItem(k)))')

    def picture(self, name):
        self.window.view.grab().save(str(self.folder/(name+'.png')))

    def configure_synthetic(self):
        self.window.assistant_client.protocol.endpoint = lambda provider, model: self.fixture.origin+'/fixture-assistant'
        self.window.assistant_client.protocol.request_headers = lambda provider, key: {}
        self.window.assistant_client.configure('openai', 'fixture-small-model', 'fixture-test-key')
        self.wait(lambda: self.js('return !document.querySelector("#assistant-send").disabled'))

    def send_count(self):
        return sum(r['method'] == 'POST' and r['path'] == '/fixture-assistant' for r in self.fixture.requests)

    def close(self):
        self.window.exit_approved = True
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QTest.qWait(100)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ['EFANTAS_NO_ENV_FILES'] = '1'
    os.environ['EFANTAS_HOME'] = str(args.out/'isolated-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(args.out/'isolated-home/extra_detectors.json')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    spec = importlib.util.spec_from_file_location('assistant_draft_host', ROOT/'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    first, second = DraftFixture(b'').start(), DraftFixture(b'').start()
    windows, checks, failure = [], [], None

    def check(name, condition, **details):
        checks.append({'name': name, 'ok': bool(condition), **details})
        if not condition:
            raise AssertionError(name)

    try:
        folder = args.out/'same-session'
        folder.mkdir()
        a = Audit(app, host, first, folder)
        windows.append(a)
        a.wait(lambda: a.js(('return document.querySelector("#assistant-provider").textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
        check('disconnected chat does not claim OpenAI connection', a.js('return !document.querySelector("#assistant-provider").textContent.includes("OpenAI")'))
        a.text(_KO['text_002'])
        a.refresh()
        a.wait(lambda: a.input() == _KO['text_002'])
        check('F5 restores disconnected draft', a.input() == _KO['text_002'])
        check('restore is explained without auto send', a.js(('return document.querySelector("#assistant-draft-status").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')) and a.send_count() == 0)
        check('only bounded unsent draft fields are stored', len(a.stored()) == 1 and set(a.stored()[0]) == {'version', 'text', 'edit', 'pending'})
        a.picture('disconnected-restored')
        a.configure_synthetic()
        check('first provider configuration keeps existing draft', a.input() == _KO['text_002'])
        original_context = a.window.assistant_client.protocol.context
        def reject_context(_raw):
            raise ValueError('Synthetic context failure')
        a.window.assistant_client.protocol.context = reject_context
        a.click('#assistant-send')
        a.wait(lambda: a.window.assistant_client.draft_send_state == 'failed')
        check('native rejection keeps draft and reports failure without network', a.input() == _KO['text_002']
              and a.send_count() == 0 and a.js(('return document.querySelector("#assistant-draft-status").textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        a.window.assistant_client.protocol.context = original_context
        a.click('#assistant-new')
        a.refresh()
        check('new conversation clears text and stored draft', not a.input() and not a.stored())
        a.text('explicitly cleared')
        a.click('#assistant-draft-clear')
        a.refresh()
        check('clear draft survives F5', not a.input() and not a.stored())
        before = a.send_count()
        a.text(' \n ')
        a.click('#assistant-send')
        check('blank input neither sends nor persists', a.send_count() == before and not a.stored())

        first.assistant_result = 'failure'
        a.text('failed send remains editable')
        a.click('#assistant-send')
        a.wait(lambda: not a.window.assistant_client.busy and a.window.assistant_client.draft_send_state == 'failed')
        check('failed real loopback send retains draft', a.input() == 'failed send remains editable')
        check('failed response is not labelled user cancellation', a.js(('return document.querySelector("#assistant-draft-status").textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        before = a.send_count()
        a.refresh()
        a.wait(lambda: a.input() == 'failed send remains editable')
        check('failed draft restored without retrying automatically', a.send_count() == before)
        a.picture('failed-send-restored')
        first.assistant_result = 'success'
        a.click('#assistant-send')
        a.wait(lambda: a.window.assistant_client.draft_send_state == 'succeeded' and not a.input())
        check('successful response clears matching draft', not a.input() and not a.stored())

        first.assistant_delay = .6
        a.text('first request in flight')
        a.click('#assistant-send')
        a.wait(lambda: a.window.assistant_client.busy)
        a.text('next question typed while waiting')
        a.wait(lambda: not a.window.assistant_client.busy)
        check('completion preserves new input edited while pending', a.input() == 'next question typed while waiting')
        a.click('#assistant-send')
        a.wait(lambda: a.window.assistant_client.busy)
        a.click('#assistant-cancel')
        a.wait(lambda: not a.window.assistant_client.busy)
        check('cancelled response keeps draft', a.input() == 'next question typed while waiting')
        a.click('#assistant-send')
        a.wait(lambda: a.window.assistant_client.busy)
        a.wait(lambda: a.send_count() >= 5)
        before = a.send_count()
        a.refresh()
        a.wait(lambda: not a.window.assistant_client.busy)
        outcome = a.window.assistant_client.draft_send_state
        expected = '' if outcome == 'succeeded' else 'next question typed while waiting'
        a.wait(lambda: a.input() == expected)
        check('F5 during pending reply never resends and honors native outcome', a.send_count() == before and a.input() == expected,
              outcome=outcome)
        a.text('next question typed while waiting')
        a.js('EfantasLocale.setLanguage("en");return true')
        check('language change retains text and explains session storage', a.input() == 'next question typed while waiting' and a.js('return document.querySelector("#assistant-draft-status").textContent.includes("window session")'))
        a.picture('pending-refresh-english')

        a.text('must not cross native window boundary')
        prior_scope = a.window.assistant_client.draft_scope
        a.close()
        windows.remove(a)
        same_profile = Audit(app, host, first, folder)
        windows.append(same_profile)
        check('same profile reopened in a new native window gets no draft', not same_profile.input() and same_profile.window.assistant_client.draft_scope != prior_scope)
        check('new window has no inherited credentials', not same_profile.window.assistant_client.key)
        same_profile.text('private server A draft')
        prior_scope = same_profile.window.assistant_client.draft_scope
        same_profile.close()
        windows.remove(same_profile)
        other = Audit(app, host, second, folder, writable=False)
        windows.append(other)
        check('different server and read-only permission window do not inherit draft', not other.input() and other.window.assistant_client.draft_scope != prior_scope)
        check('fixture operations never execute analysis/setup', not any(r['method'] == 'POST' and r['path'] != '/fixture-assistant' for fixture in (first, second) for r in fixture.requests))
        check('renderer has no JavaScript errors', not other.window.page.console_errors)
    except Exception as error:
        failure = {'error': str(error), 'traceback': traceback.format_exc()}
        if windows:
            windows[-1].picture('failure')
    finally:
        console_errors = [error for audit in windows for error in audit.window.page.console_errors]
        for audit in windows:
            audit.close()
        first.close()
        second.close()
    report = {'checks': checks, 'failure': failure, 'console_errors': console_errors,
              'scope': 'Actual Qt F5 and native assistant over synthetic localhost replies only. No credentials/env files/cloud LLM/model calls.'}
    (args.out/'assistant-draft-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'checks': len(checks), 'passed': sum(c['ok'] for c in checks), 'failure': failure,
                      'artifact': str(args.out/'assistant-draft-ui-smoke.json')}, ensure_ascii=False))
    return 1 if failure else 0


if __name__ == '__main__':
    raise SystemExit(main())
