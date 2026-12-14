"""Real Qt command keyboard/deep-link regressions with a read-only fixture.

Uses an isolated profile and synthetic localhost responses. No model, LLM,
camera, deployment or cloud service is exercised.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('commands_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(args.out / 'profile', api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks, observations, error = [], {}, None

    def wait(predicate, seconds=15):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Command condition timed out')

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        packet = json.loads(values[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def key(value, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(window.view.focusProxy() or window.view, value, modifiers)
        QTest.qWait(60)

    def search(value):
        key(Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: js('return document.querySelector("#workbench-command").open'))
        QTest.keyClicks(window.view.focusProxy() or window.view, value)
        QTest.qWait(100)

    def chosen():
        return js('const e=document.querySelector("#workbench-command input");return document.getElementById(e.getAttribute("aria-activedescendant"))?.dataset.commandId||null')

    def choose(command):
        index = js('return [...document.querySelectorAll("#workbench-command [data-command-id]")].findIndex(e=>e.dataset.commandId===' + json.dumps(command) + ')')
        check('command destination exists: ' + command, index >= 0)
        key(Qt.Key.Key_Home)
        for _ in range(index):
            key(Qt.Key.Key_Down)
        check('keyboard selects the intended command: ' + command, chosen() == command)
        key(Qt.Key.Key_Return)
        wait(lambda: js('return !document.querySelector("#workbench-command").open'))
        QTest.qWait(200)

    def click(selector):
        point = js('const n=document.querySelector(' + json.dumps(selector) + ');if(!n)throw Error("Missing command test control");EfantasPaneNavigation.reveal(n,{block:"nearest"});const r=n.getBoundingClientRect();if(r.width<=0||r.height<=0||r.top<0||r.bottom>innerHeight)throw Error("Command test control is not visible");return {x:r.x+r.width/2,y:r.y+r.height/2}')
        zoom = window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(round(point['x'] * zoom), round(point['y'] * zoom)))
        QTest.qWait(80)

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!globalThis.EfantasPaneNavigation'))
        js('window.__smokeAnchors=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));EfantasWorkbenchShell.show("assistant");EfantasDesktop.photoTasks.setDraft("requestText","Smoke unsent analysis");return true')
        click('#assistant-input')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Smoke unsent chat')
        search('local LLM')
        check('search exposes concrete local LLM controls', js('return !!document.querySelector("#workbench-command [data-shell-feature=local-llm-install]")'))
        check('command input and results have combobox/listbox semantics', js('const i=document.querySelector("#workbench-command input"),l=document.getElementById(i.getAttribute("aria-controls"));return i.getAttribute("role")==="combobox"&&i.getAttribute("aria-expanded")==="true"&&l.getAttribute("role")==="listbox"'))
        key(Qt.Key.Key_Down)
        check('ArrowDown activates the first row while keeping input focus', js('const i=document.querySelector("#workbench-command input"),r=document.querySelectorAll("#workbench-command [data-command-id]");return document.activeElement===i&&i.getAttribute("aria-activedescendant")===r[0].id&&r[0].getAttribute("aria-selected")==="true"'))
        first = chosen()
        key(Qt.Key.Key_End)
        last = chosen()
        check('End reaches the last result', js('return document.querySelector("#workbench-command [aria-selected=true]")===document.querySelector("#workbench-command [data-command-id]:last-child")'))
        key(Qt.Key.Key_Down)
        check('ArrowDown wraps to first result', chosen() == first)
        key(Qt.Key.Key_Up)
        check('ArrowUp wraps to last result', chosen() == last)
        key(Qt.Key.Key_Home)
        check('Home returns to first result', chosen() == first)
        key(Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        check('native Ctrl+A still selects the search text', js('const i=document.querySelector("#workbench-command input");return i.selectionStart===0&&i.selectionEnd===i.value.length'))
        js('window.__smokeSelected=document.querySelector("#workbench-command [aria-selected=true]");return true')
        QTest.qWait(2200)
        check('background refresh preserves active result identity and input focus', js('return window.__smokeSelected===document.querySelector("#workbench-command [aria-selected=true]")&&document.activeElement===document.querySelector("#workbench-command input")'))
        choose('feature:local-llm-install')
        observations['local_destination'] = js('const n=document.querySelector("#local-llm"),r=n?.getBoundingClientRect(),m=document.querySelector("#main");return {route:location.hash,hidden:n?.hidden,top:r?.top,height:r?.height,headingTop:n?.querySelector("h2,h3")?.getBoundingClientRect().top,mainTop:m.getBoundingClientRect().top,mainScroll:m.scrollTop,outerScroll:document.querySelector(".ide-work-area").scrollTop,activeId:document.activeElement?.id}')
        check('Enter opens local model management rather than device models', js('const n=document.querySelector("#local-llm"),r=n?.getBoundingClientRect();return location.hash==="#settings"&&!!n&&!n.hidden&&r.top>=document.querySelector("#main").getBoundingClientRect().top-2&&r.top<innerHeight'))
        check('deep navigation does not scroll the hidden outer dock', js('return document.querySelector(".ide-work-area").scrollTop===0&&document.querySelector("#workbench-dock").getBoundingClientRect().top>=0'))

        js('const i=document.querySelector("#settings-query");i.value="language";i.dispatchEvent(new Event("input",{bubbles:true}));return true')
        check('settings filter can hide local model card', js('return document.querySelector("#local-llm").hidden'))
        search('local LLM')
        choose('feature:local-llm-install')
        check('a deep link reveals its card through an existing settings filter', js('return !document.querySelector("#local-llm").hidden&&document.querySelector("#settings-query").value===""'))

        for language in ('en', 'ko'):
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            search('sLLM')
            choose('feature:sllm-policy')
            check(language + ' sLLM search reveals automatic preparation settings', js('const n=document.querySelector("#sllm-preparation-heading"),r=n?.getBoundingClientRect();return location.hash==="#settings"&&!!n&&r.top>=0&&r.top<innerHeight'))

        click('[data-workbench-menu=help]')
        click('.ide-app-menu [data-menu-command=language]')
        wait(lambda: js('return document.activeElement?.id==="app-language"'))
        check('language menu retains direct native preference control focus', js('return location.hash==="#settings"&&document.activeElement===document.querySelector("#app-language")'))
        search('no_matching_smoke_feature')
        before = js('return location.hash')
        key(Qt.Key.Key_Down)
        key(Qt.Key.Key_Return)
        check('empty results cannot execute or navigate', js('return !document.querySelector("#workbench-command input").hasAttribute("aria-activedescendant")&&document.querySelector("#workbench-command").open&&location.hash===' + json.dumps(before)))
        key(Qt.Key.Key_Escape)
        observations['escape'] = js('return {open:document.querySelector("#workbench-command").open,expanded:document.querySelector("#workbench-command input").getAttribute("aria-expanded"),route:location.hash}')
        check('Escape closes search without changing route', js('return !document.querySelector("#workbench-command").open&&document.querySelector("#workbench-command input").getAttribute("aria-expanded")==="false"&&location.hash===' + json.dumps(before)))
        observations['preservation'] = js('return {anchors:Object.fromEntries(Object.entries(window.__smokeAnchors).map(([id,n])=>[id,document.getElementById(id)===n&&n.isConnected])),chat:document.querySelector("#assistant-input").value,analysis:EfantasDesktop.photoTasks.snapshot().draft.requestText}')
        check('navigation preserves original nodes and unsent drafts', js('return Object.entries(window.__smokeAnchors).every(([id,n])=>document.getElementById(id)===n&&n.isConnected)&&document.querySelector("#assistant-input").value==="Smoke unsent chat"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke unsent analysis"'))
        check('search and navigation send no server mutation', not any(row.get('method') == 'POST' for row in fixture.requests))
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
    finally:
        console_errors = list(window.page.console_errors)
        blocked = list(window.interceptor.blocked)
        window._close_without_prompt = True
        window.close()
        QTest.qWait(100)
        fixture.close()
    result = {'scope': 'real Qt/WebChannel; synthetic read-only localhost fixture; no LLM/model/cloud execution',
              'checks': checks, 'observations': observations, 'error': error, 'console_errors': console_errors, 'blocked_requests': blocked,
              'mutation_requests': sum(row.get('method') == 'POST' for row in fixture.requests)}
    (args.out / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'checks': len(checks), 'passed': sum(row['ok'] for row in checks), 'error': error, 'output': str(args.out)}, ensure_ascii=False))
    return 1 if error or console_errors or blocked else 0


if __name__ == '__main__':
    raise SystemExit(main())
