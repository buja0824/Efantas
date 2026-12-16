"""Actual Qt settings search/scopes, shared native shortcut and role selection.

No server, API provider, inference, downloads or physical captures are used.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-settings-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    spec = importlib.util.spec_from_file_location('settings_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(out / 'profile', welcome=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks, error, unexpected_dialogs = [], None, []

    def wait(test, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return
            QTest.qWait(30)
        raise AssertionError('Timed out waiting for settings UI')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{' + code + '})())', values.append)
        wait(lambda: bool(values), 5)
        return json.loads(values[0] or 'null')

    def check(name, ok, observed=None):
        checks.append({'name': name, 'ok': bool(ok), 'observed': observed})

    def click(selector):
        position = js('const e=document.querySelector(' + json.dumps(selector) + ');'
                      'if(!e)throw Error("Missing UI control");'
                      'for(let p=e.parentElement;p;p=p.parentElement){const s=getComputedStyle(p);'
                      'if(["auto","scroll"].includes(s.overflowY)){const a=p.getBoundingClientRect(),r=e.getBoundingClientRect();p.scrollTop+=r.top-a.top-(a.height-r.height)/2;}}'
                      'const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;'
                      'const hit=document.elementFromPoint(x,y);'
                      'if(!r.width||!r.height||!hit||!(hit===e||e.contains(hit)))throw Error("Control is not reachable");return {x,y}')
        z = window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier,
                         QPoint(round(position['x'] * z), round(position['y'] * z)))
        QTest.qWait(100)

    def search(value):
        click('#settings-query')
        proxy = window.view.focusProxy() or window.view
        QTest.keyClick(proxy, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(proxy, Qt.Key.Key_Backspace)
        QTest.keyClicks(proxy, value)
        QTest.qWait(120)

    def visible():
        return js('return [...document.querySelectorAll("[data-settings-item]")].filter(e=>!e.hidden).map(e=>e.dataset.settingsItem)')

    def change(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("change",{bubbles:true}));return true')
        QTest.qWait(150)

    def reject_unexpected():
        for dialog in window.findChildren(QDialog):
            if dialog.isVisible():
                unexpected_dialogs.append(type(dialog).__name__)
                dialog.reject()

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready'))
        click('#workspace-open')
        click('label:has(input[name=workspace-mode][value=general])')
        check('reselecting current role accepts and closes chooser', js('return !document.querySelector("#workspace-dialog").open'))
        click('#assistant-input')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Settings test draft')
        QTimer.singleShot(400, reject_unexpected)
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: js('return location.hash==="#settings"&&!!document.querySelector("#settings-query")'))
        check('native Ctrl+, uses shared in-app settings', not unexpected_dialogs)
        check('settings route preserves unsent draft', js('return document.querySelector("#assistant-input").value==="Settings test draft"'))
        check('settings annotate all thirteen cards including face blur, closing the window and the live input display', len(visible()) == 13 and {'face-blur', 'close', 'live-hud'} <= set(visible()), visible())

        for language in ['ko', 'en']:
            change('#app-language', language)
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            search('local LLM')
            check(language + ' English search finds server local-model card', 'local' in visible() and set(visible()).issubset({'local', 'sllm'}), visible())
            check(language + ' search does not move shell', js('return document.querySelector(".ide-work-area").scrollTop===0'))
            QTest.qWait(80)
            window.view.grab().save(str(out / ('settings-local-' + language + '.png')))
            search('language')
            check(language + ' language search finds app language only', visible() == ['language'], visible())
            change('#settings-scope', 'server')
            check(language + ' scope and query combine with empty guidance', visible() == [] and js('return document.querySelector("#settings-search-count").textContent.length>10'))
            click('[data-settings-clear]')
            change('#settings-scope', 'server')
            check(language + ' server scope separates app and environment', set(visible()) == {'llm', 'face-blur', 'local', 'sllm'}, visible())
            # A menu destination must reveal its hidden card without clearing data.
            click('[data-workbench-menu=help]')
            click('.ide-app-menu [data-menu-command=language]')
            wait(lambda: js('return document.activeElement?.id==="app-language"'))
            check(language + ' language deep link clears obstructing filters', js('const s=EfantasAppSettings.filterSnapshot();return s.scope==="all"&&s.query===""&&!document.querySelector("[data-settings-item=language]").hidden'))
            check(language + ' language deep link keeps shell and tabs visible', js('return document.querySelector(".ide-work-area").scrollTop===0&&document.querySelector("#workbench-dock").getBoundingClientRect().top>0'))

        # Put arbitrary user data in a visible setting card. Search must use only
        # app-owned metadata, not form values or the rendered server payload.
        js('const n=document.createElement("input");n.value="private-value-sentinel";document.querySelector("#local-llm").append(n);return true')
        search('private-value-sentinel')
        check('search excludes entered setting values', visible() == [])
        click('[data-settings-clear]')
        # Connected runtimes append these sibling groups to settings. Exercise
        # their filtering without contacting a real device or changing a model.
        js('const main=document.querySelector("#main");for(const id of ["default-models","capacity","search-insights"]){const n=document.createElement("section");n.dataset.key=id;n.textContent="Synthetic connected settings group";main.append(n);}EfantasAppSettings.afterRender();return true')
        search('nothing-matches-this')
        check('connected-model, capacity and usage groups follow empty search', visible() == [])
        click('[data-settings-clear]')
        change('#settings-scope', 'app')
        check('app scope excludes all connected model and usage groups', not set(visible()).intersection({'local','default-models','capacity','server-llm'}), visible())
        click('[data-settings-clear]')
        change('#app-zoom', '120')
        wait(lambda: abs(window.view.zoomFactor() - 1.2) < .001)
        check('shared settings changes actual native zoom', abs(window.view.zoomFactor() - 1.2) < .001)
        window.resize(780, 650)
        QTest.qWait(200)
        check('zoomed narrow settings remain inside the viewport', js('const m=document.querySelector("#main");return m.scrollWidth<=m.clientWidth+1'))
        check('settings do not grant server or write capabilities', window.api_client is None and window.control_client is None)
        check('renderer has no JS errors', not window.page.console_errors, list(window.page.console_errors))
        check('no unexpected modal settings window', not unexpected_dialogs, unexpected_dialogs)
        window.close()
        again = host.PreviewWindow(out / 'profile', welcome=True)
        again.compatibility_client.close()
        check('native zoom and window geometry persist on reopening', abs(again.view.zoomFactor()-1.2)<.001 and again.width()==780 and again.height()==650)
        again.close()
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        window.view.grab().save(str(out / 'settings-error.png'))
    finally:
        window.close()
        QTest.qWait(100)
    report = {'checks': checks, 'error': error, 'passed': error is None and all(c['ok'] for c in checks),
              'scope': 'Actual isolated Qt welcome app, no backend/model/provider/camera.'}
    (out / 'settings-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'out': str(out), 'passed': report['passed'], 'checks': len(checks), 'error': error}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
