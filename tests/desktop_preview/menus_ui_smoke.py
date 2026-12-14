"""Real Qt workbench menus, bilingual discovery and safe context actions.

Only synthetic localhost reads are used. No model, camera, cloud, analysis,
download, stop or deployment request is submitted by this check.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'menus_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from qt_test_isolation import isolate_qt_paths

from PySide6.QtWidgets import QApplication, QDialog

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-menus-'))
    if out.exists() and any(out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('menus_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1500, 960)
    window.show()
    checks, search_rows, menu_geometry = [], [], []
    error = None

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Condition timed out')

    def js(code):
        results = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', results.append)
        wait(lambda: bool(results), 6)
        packet = json.loads(results[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, ok, detail=None):
        checks.append({'name': name, 'ok': bool(ok), **({'detail': detail} if detail is not None else {})})

    def click(selector):
        point = js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("Missing UI control");e.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});const r=e.getBoundingClientRect();let clip={left:0,top:0,right:innerWidth,bottom:innerHeight};for(let p=e.parentElement;p;p=p.parentElement){const s=getComputedStyle(p),a=p.getBoundingClientRect();if(["hidden","clip","auto","scroll"].includes(s.overflowX)){clip.left=Math.max(clip.left,a.left);clip.right=Math.min(clip.right,a.right);}if(["hidden","clip","auto","scroll"].includes(s.overflowY)){clip.top=Math.max(clip.top,a.top);clip.bottom=Math.min(clip.bottom,a.bottom);}}if(r.width<=0||r.height<=0||r.left<clip.left-2||r.top<clip.top-2||r.right>clip.right+2||r.bottom>clip.bottom+2)throw Error("Control is not visibly clickable: "+'+json.dumps(selector)+');return {x:r.x+r.width/2,y:r.y+r.height/2}')
        zoom = window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(point['x'] * zoom), round(point['y'] * zoom)))
        QTest.qWait(70)

    def key(value, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(window.view.focusProxy() or window.view, value, modifiers)
        QTest.qWait(80)

    def screenshot(name):
        window.view.grab().save(str(out / name))

    def close_popup():
        js('for(const e of document.querySelectorAll(".ide-app-menu")){if(e.getBoundingClientRect().width)e.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true,cancelable:true}));}return true')
        QTest.qWait(40)

    def popup_state():
        return js('const p=[...document.querySelectorAll(".ide-app-menu")].find(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0;});if(!p)return null;const r=p.getBoundingClientRect(),s=getComputedStyle(p);return {left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height,viewport:[innerWidth,innerHeight],overflowY:s.overflowY,scrollHeight:p.scrollHeight,clientHeight:p.clientHeight,items:[...p.querySelectorAll("[data-menu-command]")].filter(e=>!e.disabled).map(e=>e.dataset.menuCommand),focused:document.activeElement?.dataset.menuCommand||null}')

    def context_tab(panel_id, corner=False):
        return js('const id=' + json.dumps(panel_id) + ',e=[...document.querySelectorAll(".dv-tab[data-tab-panel-id]")].find(e=>e.dataset.tabPanelId===id);if(!e)throw Error("Tab not present: "+id);e.scrollIntoView({block:"nearest",inline:"nearest"});const r=e.getBoundingClientRect(),event=new MouseEvent("contextmenu",{bubbles:true,cancelable:true,button:2,clientX:' + ('innerWidth-1' if corner else 'r.x+r.width/2') + ',clientY:' + ('innerHeight-1' if corner else 'r.y+r.height/2') + '});e.dispatchEvent(event);return event.defaultPrevented')

    def command(value):
        click('.ide-app-menu [data-menu-command=' + json.dumps(value) + ']')

    def preserved():
        return js('return Object.entries(window.__smokeNodes).every(([id,node])=>node===document.getElementById(id)&&node.isConnected&&document.querySelectorAll("#"+id).length===1)&&document.querySelector("#assistant-input").value==="Smoke unsent chat"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke unsent analysis"')

    def consent_preserved():
        return js('const e=document.querySelector("[data-setup-consent=plate_detector]");return !!e&&e===window.__smokeConsent&&e.checked&&e.isConnected')

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready===true&&document.querySelectorAll("[data-workbench-menu]:not([data-workbench-menu=more])").length===7'))
        QTest.qWait(350)
        js('window.__smokeNodes=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));document.querySelector("#assistant-input").value="Smoke unsent chat";document.querySelector("#assistant-input").dispatchEvent(new Event("input",{bubbles:true}));EfantasDesktop.photoTasks.setDraft("requestText","Smoke unsent analysis");return true')
        check('the app provides seven named application menus', js('return [...document.querySelectorAll("[data-workbench-menu]:not([data-workbench-menu=more])")].map(e=>e.dataset.workbenchMenu).join(",")==="work,view,analysis,models,connections,tools,help"'))
        check('all seven menu headers are visibly arranged in a single horizontal row', js('const bar=document.querySelector(".ide-menubar").getBoundingClientRect(),rows=[...document.querySelectorAll("[data-workbench-menu]:not([data-workbench-menu=more])")].map(e=>e.getBoundingClientRect());return rows.every((r,i)=>r.width>0&&r.height>0&&r.top>=bar.top-1&&r.bottom<=bar.bottom+1&&r.left>=bar.left-1&&r.right<=bar.right+1&&(!i||r.left>=rows[i-1].right-1))'))
        check('compact branding retains an accessible product name without visible wordmark text', js('const b=document.querySelector(".ide-brand");return !!b&&!!b.querySelector("img,svg")&&!!(b.getAttribute("aria-label")||b.getAttribute("title"))&&!b.textContent.trim()'))

        original_commands = {}
        for menu_id in ('work', 'view', 'analysis', 'models', 'connections', 'tools', 'help'):
            click('[data-workbench-menu=' + menu_id + ']')
            original_commands[menu_id] = popup_state()['items']
            close_popup()
        original_menu_style = js('return document.querySelector(".ide-menubar").getAttribute("style")')
        js('document.querySelector(".ide-menubar").style.maxWidth="160px";return true')
        QTest.qWait(200)
        hidden_menus = js('return [...document.querySelectorAll("[data-workbench-menu]:not([data-workbench-menu=more])")].filter(e=>e.hidden).map(e=>e.dataset.workbenchMenu)')
        check('a constrained menu bar exposes an accessible More entry', hidden_menus and js('const e=document.querySelector("[data-workbench-menu=more]"),r=e.getBoundingClientRect();return !e.hidden&&r.width>0&&r.height>0'))
        click('[data-workbench-menu=more]')
        overflow_menu = popup_state()
        expected_commands = {item for name in hidden_menus for item in original_commands[name]}
        check('More retains every command from the hidden top-level menus', overflow_menu and expected_commands.issubset(set(overflow_menu['items'])), {'hidden': hidden_menus, 'expected': sorted(expected_commands), 'menu': overflow_menu})
        key(Qt.Key.Key_End)
        check('the last overflow command remains keyboard and scroll accessible', js('const e=document.activeElement,p=e.closest(".ide-app-menu"),r=e.getBoundingClientRect(),a=p?.getBoundingClientRect();return !!a&&r.top>=a.top-1&&r.bottom<=a.bottom+1'))
        screenshot('constrained-more-menu.png')
        close_popup()
        js('const e=document.querySelector(".ide-menubar"),value=' + json.dumps(original_menu_style) + ';if(value===null)e.removeAttribute("style");else e.setAttribute("style",value);return true')
        QTest.qWait(150)
        check('restoring menu width restores every top-level header', js('return [...document.querySelectorAll("[data-workbench-menu]:not([data-workbench-menu=more])")].every(e=>!e.hidden)'))

        # Search must be discoverable in either language, independently of the
        # current app locale. Opening a result is navigation, never execution.
        for language in ('ko', 'en'):
            changing_language = js('return EfantasLocale.language()!=='+json.dumps(language))
            if changing_language:
                click('[data-workbench-menu=view]')
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            check(language + ' menu headers follow the selected app language', js('return document.querySelector("[data-workbench-menu=work]").textContent.trim()===' + json.dumps(_KO['text_001'] if language == 'ko' else 'Workspace')))
            if changing_language:
                check('locale change dismisses stale open menu labels', popup_state() is None)
            click('[data-workbench-menu=view]')
            check(language + ' popup translates actual panel commands', js('return [...document.querySelectorAll(".ide-app-menu [data-menu-command]")].find(e=>e.dataset.menuCommand==="toggle:assistant").querySelector(".ide-menu-label").textContent===' + json.dumps(_KO['text_002'] if language == 'ko' else 'LLM assistant')))
            screenshot('view-menu-' + language + '.png')
            close_popup()
            for query, route in ((_KO['text_003'], 'connections'), ('connections', 'connections'), (_KO['text_004'], 'task-models'), ('model', 'task-models')):
                click('#workbench-find')
                js('const e=document.querySelector("#workbench-command input");e.value=' + json.dumps(query) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
                result = js('return [...document.querySelectorAll("#workbench-command [data-shell-open]")].map(e=>({route:e.dataset.shellOpen,text:e.textContent.trim()}))')
                search_rows.append({'language': language, 'query': query, 'matches': result})
                found = any(item['route'] == route for item in result)
                check(language + ' search resolves ' + query + ' to ' + route, found, result)
                if found:
                    click('#workbench-command [data-shell-open=' + json.dumps(route) + ']')
                    wait(lambda: js('return location.hash==="#' + route + '"'))
                else:
                    click('#workbench-command [data-shell-command-close]')
            for query in (_KO['text_005'], 'language'):
                click('#workbench-find')
                js('const e=document.querySelector("#workbench-command input");e.value=' + json.dumps(query) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
                check(language + ' language action is discoverable through ' + query, js('return !!document.querySelector("#workbench-command [data-command-action=language]")'))
                click('#workbench-command [data-shell-command-close]')
            check(language + ' search navigation preserves anchors and unsent drafts', preserved())

        # The language action should expose the real settings control and use
        # its existing persistence handler rather than a duplicate preference.
        click('[data-workbench-menu=help]')
        command('language')
        wait(lambda: js('return location.hash==="#settings"&&document.activeElement?.id==="app-language"'))
        check('language menu opens and focuses the actual app language setting', js('return document.activeElement===document.querySelector("#app-language")'))
        js('const e=document.querySelector("#app-language");e.value="ko";e.dispatchEvent(new Event("change",{bubbles:true}));return true')
        wait(lambda: js('return EfantasLocale.language()==="ko"'))
        check('language selection uses the native saved preference', window.desktop_settings.language == 'ko' and json.loads(window.desktop_settings.path.read_text())['language'] == 'ko')

        # Genuine native key events exercise the same menu keyboard handlers
        # used by desktop users, including Escape focus restoration.
        js('document.querySelector("#main").focus();return true')
        key(Qt.Key.Key_F10)
        check('F10 focuses the first menu without executing an action', js('return document.activeElement?.dataset.workbenchMenu==="work"'))
        key(Qt.Key.Key_Escape)
        key(Qt.Key.Key_Alt)
        check('Alt alone enters the application menu without a duplicate native menu', js('return document.activeElement?.dataset.workbenchMenu==="work"') and not window.menuBar().isVisible())
        key(Qt.Key.Key_Right)
        check('right arrow moves focus to the adjacent application menu', js('return document.activeElement?.dataset.workbenchMenu==="view"'))
        key(Qt.Key.Key_Down)
        opened = popup_state()
        check('down arrow opens the focused menu and focuses an enabled command', opened and opened['focused'] in opened['items'], opened)
        QTest.qWait(2300)
        check('periodic app status updates leave the open menu available', popup_state() is not None)
        key(Qt.Key.Key_End)
        end_state = popup_state()
        check('End focuses the last enabled menu command', end_state and end_state['focused'] == end_state['items'][-1], end_state)
        key(Qt.Key.Key_Home)
        home_state = popup_state()
        check('Home focuses the first enabled menu command', home_state and home_state['focused'] == home_state['items'][0], home_state)
        key(Qt.Key.Key_Escape)
        check('Escape closes the menu and restores its header focus', popup_state() is None and js('return document.activeElement?.dataset.workbenchMenu==="view"'))
        navigation_was_open = js('return EfantasWorkbenchShell.snapshot().panels.includes("navigation")')
        click('[data-workbench-menu=view]')
        # Layout presets precede the checkbox commands; focus navigation explicitly.
        js('document.querySelector(\'.ide-app-menu [data-menu-command="toggle:navigation"]\').focus();return true')
        key(Qt.Key.Key_Return)
        check('Enter activates the focused checkbox command exactly as a click', popup_state() is None and js('return EfantasWorkbenchShell.snapshot().panels.includes("navigation")') != navigation_was_open)
        click('[data-workbench-menu=view]')
        command('toggle:navigation')

        js('window.__smokeReveal=EfantasDesktop.photoTasks.revealSection;window.__smokeNotice=EfantasActionNotice.show;window.__smokeReveals=[];window.__smokeNotices=[];EfantasDesktop.photoTasks.revealSection=function(name){window.__smokeReveals.push(name);return window.__smokeReveal.call(this,name)};EfantasActionNotice.show=function(value){window.__smokeNotices.push({key:value.key,message:value.message});return window.__smokeNotice.call(this,value)};return true')
        click('[data-workbench-menu=analysis]')
        command('stage:run')
        QTest.qWait(150)
        check('stage navigation delegates once to the existing prerequisite guard', js('return __smokeReveals.join(",")==="run"&&__smokeNotices.length===1&&__smokeNotices[0].key==="photo-compose-step"&&__smokeNotices[0].message===EfantasLocale.t("analysis.guard.compose_input")&&EfantasDesktop.photoTasks.currentStage()==="input"'))
        js('EfantasDesktop.photoTasks.revealSection=window.__smokeReveal;EfantasActionNotice.show=window.__smokeNotice;EfantasActionNotice.hide();return true')
        click('[data-workbench-menu=analysis]')
        check('idle analysis Stop is explicitly disabled in the menu', js('return document.querySelector(".ide-app-menu [data-menu-command=stop]").getAttribute("aria-disabled")==="true"'))
        command('stop')
        check('a disabled stop command does not execute or dismiss its menu', popup_state() is not None)
        close_popup()

        # Capture a real explicit model-download choice, then move or close
        # panels while that page remains active. Never press a download button.
        js('EfantasWorkbenchShell.open("preparation");return true')
        wait(lambda: js('return !!document.querySelector("[data-setup-consent=plate_detector]")'))
        js('const e=document.querySelector("[data-setup-consent=plate_detector]");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));window.__smokeConsent=e;return true')
        QTest.qWait(80)
        js('document.querySelector("#assistant-input").focus();return true')
        context_tab('page:preparation')
        key(Qt.Key.Key_Escape)
        check('Escape from a context menu restores the previous live input focus', popup_state() is None and js('return document.activeElement===document.querySelector("#assistant-input")'))
        js('window.__smokePlan=JSON.stringify(EfantasDesktop.photoTasks.snapshot().state.plan);const e=document.createElement("div");e.id="smoke-block";e.className="pt-node";e.dataset.key="photo-node-smoke-example";e.textContent="Synthetic block; no model";document.querySelector("#main").append(e);e.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,cancelable:true,button:2,clientX:400,clientY:300}));return true')
        check('a synthetic block exposes inspection through its context menu', popup_state() and 'inspect-block' in popup_state()['items'])
        command('inspect-block')
        check('block inspection opens properties without changing the actual plan or consent', js('return EfantasWorkbenchShell.snapshot().panels.includes("properties")&&JSON.stringify(EfantasDesktop.photoTasks.snapshot().state.plan)===window.__smokePlan') and consent_preserved() and preserved())
        js('document.querySelector("#smoke-block")?.remove();return true')
        handled = context_tab('page:preparation')
        check('a real Dockview tab is recognized by the application context menu', handled and popup_state() is not None)
        command('tab-close-others')
        check('closing other document tabs retains the active page and explicit consent', js('return EfantasWorkbenchShell.snapshot().panels.filter(id=>id.startsWith("page:")).join(",")==="page:preparation"') and consent_preserved() and preserved())
        js('EfantasWorkbenchShell.show("assistant",true);return true')
        context_tab('assistant')
        command('tab-close')
        check('context close removes only the selected assistant panel', js('return !EfantasWorkbenchShell.snapshot().panels.includes("assistant")') and consent_preserved() and preserved())
        click('[data-workbench-menu=view]')
        command('toggle:assistant')
        check('the View menu restores the same assistant node and unsent chat', js('return EfantasWorkbenchShell.snapshot().panels.includes("assistant")') and consent_preserved() and preserved())

        for selector in ('#assistant-input', '[data-setup-consent=plate_detector]'):
            close_popup()
            default_free = js('const e=document.querySelector(' + json.dumps(selector) + '),event=new MouseEvent("contextmenu",{bubbles:true,cancelable:true,button:2});e.dispatchEvent(event);return !event.defaultPrevented')
            check('editable control keeps the platform context menu: ' + selector, default_free and popup_state() is None)
        # Add the synthetic editable and open its context menu in one script: a
        # periodic redraw of #main between two scripts would remove the node.
        # It sits in a synthetic block, where the app would otherwise open its block menu.
        default_free = js('const b=document.createElement("div");b.id="smoke-editable-block";b.className="pt-node";b.dataset.key="photo-node-smoke-editable";const e=document.createElement("div");e.id="smoke-editable";e.contentEditable="true";e.textContent="Synthetic editable text";b.append(e);document.querySelector("#main").append(b);const event=new MouseEvent("contextmenu",{bubbles:true,cancelable:true,button:2});e.dispatchEvent(event);return !event.defaultPrevented')
        check('contenteditable retains its default context menu', default_free and popup_state() is None)
        js('document.querySelector("#smoke-editable-block")?.remove();return true')

        for width, height, zoom in ((1500, 960, 1), (1280, 720, 1.25), (850, 600, 1.5)):
            window.resize(width, height)
            window.view.setZoomFactor(zoom)
            QTest.qWait(350)
            js('EfantasWorkbenchShell.open("preparation");return true')
            handled = context_tab('page:preparation', corner=True)
            state = popup_state()
            menu_geometry.append({'window': [width, height], 'zoom': zoom, 'menu': state})
            check(f'context menu is bounded at the viewport corner {width}x{height} {zoom}', handled and state is not None and state['left'] >= -1 and state['top'] >= -1 and state['right'] <= state['viewport'][0] + 1 and state['bottom'] <= state['viewport'][1] + 1, state)
            check(f'long menus remain scrollable or fully visible {width}x{height} {zoom}', state and (state['scrollHeight'] <= state['clientHeight'] + 1 or state['overflowY'] in ('auto', 'scroll')), state)
            screenshot(f'context-corner-{width}-{int(zoom * 100)}.png')
            close_popup()
            click('[data-workbench-menu=view]')
            state = popup_state()
            check(f'top menu remains inside a resized scaled viewport {width}x{height} {zoom}', state and state['left'] >= -1 and state['top'] >= -1 and state['right'] <= state['viewport'][0] + 1 and state['bottom'] <= state['viewport'][1] + 1, state)
            check(f'all View commands remain scrollable or fully visible {width}x{height} {zoom}', state and (state['scrollHeight'] <= state['clientHeight'] + 1 or state['overflowY'] in ('auto', 'scroll')), state)
            screenshot(f'view-menu-{width}-{int(zoom * 100)}.png')
            close_popup()
        window.resize(1500, 960)
        window.view.setZoomFactor(1)
        QTest.qWait(350)
        check('menu and responsive transitions preserve live nodes, drafts and consent', preserved() and consent_preserved())

        click('[data-workbench-menu=view]')
        key(Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        wait(lambda: js('return !!document.querySelector("#workbench-command[open]")'))
        check('Ctrl K closes an open app menu before opening command search', popup_state() is None)
        js('const input=document.querySelector("#workbench-command input");input.value="connections";input.dispatchEvent(new Event("input",{bubbles:true}));window.__smokeSearchResult=document.querySelector("#workbench-command [data-shell-open=connections]");window.__smokeSearchResult.focus();return true')
        QTest.qWait(2300)
        js('const state=EfantasWorkbenchShell.snapshot();EfantasWorkbenchShell.sync(state.route,state.mode);return true')
        QTest.qWait(100)
        check('periodic refresh preserves the existing command result node and keyboard focus', js('return window.__smokeSearchResult===document.querySelector("#workbench-command [data-shell-open=connections]")&&window.__smokeSearchResult.isConnected&&document.activeElement===window.__smokeSearchResult&&document.querySelector("#workbench-command input").value==="connections"'))
        key(Qt.Key.Key_Escape)
        check('Escape dismisses command search without changing task or consent', js('return !document.querySelector("#workbench-command[open]")') and preserved() and consent_preserved())

        # Force the *existing* native exit guard to stay reviewable even though
        # this fixture has no running task. Count its entry and cancel it.
        original_blocker, original_dialog = window.connection_blocker, window.lifecycle._dialog
        guard_calls = []

        def guard(exiting):
            guard_calls.append(exiting)
            return original_dialog(exiting)

        window.connection_blocker = lambda *args, **kwargs: True
        window.lifecycle._dialog = guard
        js('window.__smokeExitClicks=0;document.querySelector("[data-lifecycle=exit]").addEventListener("click",()=>window.__smokeExitClicks++,true);return true')
        try:
            click('[data-workbench-menu=work]')
            command('exit')
            wait(lambda: window.lifecycle.dialog is not None)
            check('menu Exit invokes the original lifecycle control and native guard exactly once', guard_calls == [True] and js('return window.__smokeExitClicks===1'))
            window.lifecycle.dialog.reject()
            QTest.qWait(100)
            check('cancelling the original exit guard leaves the app and user state intact', window.isVisible() and window.lifecycle.dialog is None and preserved() and consent_preserved())
        finally:
            window.connection_blocker, window.lifecycle._dialog = original_blocker, original_dialog
        info_dialogs = []
        info_timer = QTimer(window)
        def close_info():
            for dialog in window.findChildren(QDialog):
                if dialog.isVisible() and _KO['text_006'] in dialog.windowTitle():
                    info_dialogs.append({'embedded': not dialog.isWindow(), 'address': dialog.fields['address'].text()})
                    dialog.reject()
        info_timer.timeout.connect(close_info)
        info_timer.start(25)
        try:
            click('[data-workbench-menu=connections]')
            command('server-info')
            wait(lambda: bool(info_dialogs))
            check('in-app connection menu opens the existing read-only server information on Linux and Windows',
                  info_dialogs[0]['embedded'] and info_dialogs[0]['address'] == fixture.origin)
        finally:
            info_timer.stop()
        screenshot('final-menus-ko.png')
        check('menu navigation leaves analysis and capture unapproved', js('const s=EfantasDesktop.photoTasks.snapshot();return !s.state.task_confirmed&&!s.state.plan_confirmed&&!s.draft.captureConsent&&!s.draft.quickConsent'))
        check('menu and context actions submit no POST requests', not any(row['method'] == 'POST' for row in fixture.requests))
        check('the renderer has no JavaScript errors', not window.page.console_errors)
        check('all UI assets remain local', not window.interceptor.blocked)
        connected_window = window
        try:
            window = host.PreviewWindow(korean_profile(out / 'welcome-profile'), welcome=True)
            window.compatibility_client.close()
            window.resize(1280, 800)
            window.show()
            wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready===true'))
            click('[data-workbench-menu=help]')
            command('language')
            wait(lambda: js('return document.activeElement?.id==="app-language"'))
            check('before connecting, Help language settings waits for its visible panel and focuses the actual field',
                  js('return document.activeElement===document.querySelector("#app-language")'))
            click('[data-workbench-menu=connections]')
            check('server information is unavailable before a server connection exists',
                  js('return document.querySelector(".ide-app-menu [data-menu-command=server-info]").getAttribute("aria-disabled")==="true"'))
            close_popup()
            check('welcome language navigation has no renderer errors', not window.page.console_errors)
        finally:
            window.close()
            QTest.qWait(100)
            window = connected_window
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        check('harness', False, error)
        try:
            screenshot('harness-failure.png')
        except Exception:
            pass
    finally:
        window.close()
        QTest.qWait(100)
        fixture.close()
    report = {'passed': error is None and all(row['ok'] for row in checks), 'checks': checks,
              'search': search_rows, 'menu_geometry': menu_geometry, 'error': error,
              'console_errors': window.page.console_errors, 'blocked_requests': window.interceptor.blocked,
              'post_count': sum(row['method'] == 'POST' for row in fixture.requests),
              'scope': 'Actual Qt/WebChannel and synthetic localhost reads; no cloud, model, analysis, download or stop request.'}
    (out / 'menus-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'failures': sum(not row['ok'] for row in checks), 'error': error, 'out': str(out)}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
