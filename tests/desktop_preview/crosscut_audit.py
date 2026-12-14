"""Observe current app discovery, settings and unsent-draft behavior.

This is a usability audit, not a pass claim for expected future behavior.
It uses an isolated real Qt welcome window and no analysis server or LLM.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'crosscut_audit.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    spec = importlib.util.spec_from_file_location('crosscut_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), welcome=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    records, error = [], None

    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('UI audit condition timed out')

    def js(code):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{' + code + '})())', result.append)
        wait(lambda: bool(result), 6)
        return json.loads(result[0] or 'null')

    def click(selector):
        point = js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("Missing audit control");e.scrollIntoView({block:"nearest"});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}')
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(round(point['x']), round(point['y'])))
        QTest.qWait(100)

    def picture(name):
        window.view.grab().save(str(out / (name + '.png')))

    try:
        wait(lambda: js('return !!window.EfantasWorkbenchShell?.snapshot().ready&&!!window.EfantasDesktop?.ready'))
        click('#workbench-find')
        js('const e=document.querySelector("#workbench-command input");e.value="model";e.dispatchEvent(new Event("input",{bubbles:true}));e.focus();return true')
        before = js('return {route:location.hash,focus:document.activeElement?.outerHTML,results:[...document.querySelectorAll(".ide-command-items button")].map(e=>e.textContent.trim())}')
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Down)
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Return)
        QTest.qWait(150)
        records.append({'scenario': 'command_keyboard', 'before': before,
                        'after': js('return {route:location.hash,dialogOpen:document.querySelector("#workbench-command").open,activeId:document.activeElement?.id,activeTag:document.activeElement?.tagName,insideResult:!!document.activeElement?.closest(".ide-command-items")}')})
        picture('command-keyboard')
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Escape)
        comparisons = []
        for query in [_KO['text_001'], _KO['text_002'], _KO['text_003'], _KO['text_004'], 'sLLM', _KO['text_005'], _KO['text_006']]:
            click('#workbench-find')
            js('const e=document.querySelector("#workbench-command input");e.value=' + json.dumps(query) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
            results = js('return [...document.querySelectorAll(".ide-command-items button")].map(e=>({label:e.textContent.trim(),route:e.dataset.shellOpen,panel:e.dataset.shellPanel,command:e.dataset.commandAction}))')
            QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Escape)
            js('EfantasWorkbenchShell.open("features");return true')
            wait(lambda: js('return !!document.querySelector("#feature-hub-query")'))
            js('const e=document.querySelector("#feature-hub-query");e.value=' + json.dumps(query) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
            QTest.qWait(80)
            detailed = js('return [...document.querySelectorAll("[data-feature-card]")].map(e=>({route:e.dataset.featureCard,links:[...e.querySelectorAll("[data-feature-open]")].map(a=>({label:a.textContent.trim(),target:a.dataset.featureOpen}))}))')
            comparisons.append({'query': query, 'command_results': results, 'feature_results': detailed})
            if query in [_KO['text_001'], 'sLLM']:
                picture('features-' + ('local-llm' if query == _KO['text_001'] else 'sllm'))
        records.append({'scenario': 'discovery_comparison', 'results': comparisons})

        click('[data-workbench-menu=help]')
        click('.ide-app-menu [data-menu-command=about]')
        wait(lambda: js('return location.hash==="#settings"&&!!document.querySelector("#app-language")'))
        records.append({'scenario': 'settings_and_about', 'page': js('const main=document.querySelector("#main");return {viewport:innerHeight,height:main.clientHeight,scrollHeight:main.scrollHeight,headings:[...main.querySelectorAll("h2")].map(e=>e.textContent.trim()),searchControls:[...main.querySelectorAll("input[type=search]")].map(e=>({id:e.id,placeholder:e.placeholder})),installationText:main.querySelector("[data-key=app-installation]")?.textContent.trim()}')})
        picture('settings-about')
        dialog_observations = []
        def dismiss_settings():
            # The native settings action enters its existing nested dialog loop.
            # Observe/cancel it from a Qt timer, not after synchronous keyClick.
            for dialog in window.findChildren(QDialog):
                if dialog.isVisible():
                    dialog_observations.append({'class': type(dialog).__name__, 'title': dialog.windowTitle(), 'embedded': not dialog.isWindow()})
                    dialog.reject()
        QTimer.singleShot(250, dismiss_settings)
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
        QTest.qWait(300)
        records.append({'scenario': 'settings_keyboard', 'visible_dialogs': dialog_observations,
                        'route': js('return location.hash')})
        QTest.qWait(100)

        js('EfantasWorkbenchShell.open("home");EfantasWorkbenchShell.show("assistant");return true')
        click('#assistant-input')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Smoke unsent draft: do not send')
        before_draft = js('return document.querySelector("#assistant-input").value')
        picture('before-refresh-draft')
        loaded = []
        window.view.loadFinished.connect(loaded.append)
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_F5)
        wait(lambda: bool(loaded))
        wait(lambda: js('return !!window.EfantasWorkbenchShell?.snapshot().ready&&!!window.EfantasDesktop?.ready'))
        js('EfantasWorkbenchShell.show("assistant");return true')
        QTest.qWait(120)
        records.append({'scenario': 'unsent_chat_refresh', 'before': before_draft,
                        'after': js('return document.querySelector("#assistant-input").value'),
                        'recovery_controls': js(('return [...document.querySelectorAll("button,a")].map(e=>e.textContent.trim()).filter(s=>' + 'new RegExp(' + _ko_json.dumps(_KO['pattern_007'], ensure_ascii=False) + ', "i")' + '.test(s))'))})
        picture('after-refresh-draft')
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        picture('harness-error')
    finally:
        console = list(window.page.console_errors)
        blocked = list(window.interceptor.blocked)
        window.close()
        QTest.qWait(100)
    report = {'harness_completed': error is None, 'observations': records, 'error': error,
              'javascript_errors': console, 'blocked_requests': blocked,
              'scope': 'Actual isolated Qt welcome app, no backend/LLM/model/camera. Records are usability observations, not success assertions for desired behavior.'}
    (out / 'crosscut-audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if error is None else 1


if __name__ == '__main__':
    raise SystemExit(main())
