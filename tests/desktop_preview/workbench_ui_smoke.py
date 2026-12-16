"""Real Dockview/Qt shell, synthetic localhost reads and disposable preferences.

No backend modules, real cameras, cloud LLMs, model downloads or analysis jobs are
used. Layout actions must not issue POST requests. This checks the native app's
existing nodes and draft state rather than a separate browser mockup.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from qt_test_isolation import isolate_qt_paths

from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-workbench-'))
    if out.exists() and any(out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(320, 240, QImage.Format.Format_RGB32)
    image.fill(QColor('#30515f'))
    source = out / 'synthetic-input.jpg'
    assert image.save(str(source), 'JPEG')
    fixture = SetupFixture(source.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('workbench_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1500, 960)
    window.show()
    checks, geometry = [], []

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Workbench UI condition timed out')

    def js(code):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', result.append)
        wait(lambda: bool(result), 6)
        data = json.loads(result[0] or '{}')
        if data.get('error'):
            raise AssertionError(data['error'])
        return data.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        print(name + ': ' + str(bool(value)), flush=True)
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("Missing/disabled control");e.click();return true')
        QTest.qWait(100)

    def ready():
        return js('return !!globalThis.EfantasDesktop?.ready && globalThis.EfantasWorkbenchShell?.snapshot().ready===true')

    def open_page(page):
        js('EfantasWorkbenchShell.open(' + json.dumps(page) + ');return true')
        actual = 'photo-tasks' if page == 'analysis-blocks' else page
        wait(lambda: js('return location.hash==="#' + actual + '" && EfantasWorkbenchShell.snapshot().currentPage===' + json.dumps(page)))
        QTest.qWait(100)

    def reload():
        window.view.reload()
        QTest.qWait(250)
        wait(ready)
        QTest.qWait(400)

    def screenshot(name):
        QTest.qWait(100)
        window.view.grab().save(str(out / name))

    def posts():
        return [row for row in fixture.requests if row['method'] == 'POST']

    def remember_anchors():
        return js("window.__smokeAnchors=Object.fromEntries(['main','workspace-sidebar','assistant-panel','workflow-progress'].map(id=>[id,document.getElementById(id)]));return Object.values(__smokeAnchors).every(Boolean)")

    def same_anchors():
        return js("return Object.entries(__smokeAnchors).every(([id,node])=>node===document.getElementById(id)&&node.isConnected&&document.querySelectorAll('#'+id).length===1)")

    def drag_left_sash(distance=40):
        rect = js('return [...document.querySelectorAll("#workbench-dock .dv-sash")].map(e=>e.getBoundingClientRect()).filter(r=>r.width>0&&r.width<=12&&r.height>100).sort((a,b)=>a.x-b.x).map(r=>({x:r.x+r.width/2,y:r.y+r.height/2}))[0]')
        if not rect:
            raise AssertionError('No visible Dockview vertical sash')
        zoom = window.view.zoomFactor()
        start = QPoint(round(rect['x'] * zoom), round(rect['y'] * zoom))
        receiver = window.view.focusProxy() or window.view

        def send(kind, point, button, buttons):
            event = QMouseEvent(kind, QPointF(point), QPointF(receiver.mapToGlobal(point)), button, buttons, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(receiver, event)
            QTest.qWait(40)

        send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        for step in range(1, 6):
            send(QEvent.Type.MouseMove, start + QPoint(round(distance * zoom * step / 5), 0), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        send(QEvent.Type.MouseButtonRelease, start + QPoint(round(distance * zoom), 0), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
        QTest.qWait(350)

    error = None
    try:
        wait(ready)
        check('actual native shell uses the bundled Dockview runtime', js("return EfantasWorkbenchShell.snapshot().engine==='dockview'&&!!document.querySelector('#workbench-dock .dv-dockview')&&document.body.dataset.workbenchShell==='ready'"))
        check('four existing app anchors are connected exactly once', remember_anchors() and same_anchors())
        check('fixed native lifecycle and status controls remain outside the dock', js("return !!document.querySelector('.lifecycle-bar [data-lifecycle=exit]')&&!document.querySelector('.lifecycle-bar').closest('#workbench-dock')&&!document.querySelector('.status-bar').closest('#workbench-dock')"))
        check('initial shell navigation performs no POST', len(posts()) == 0)
        screenshot('workbench-ko-home.png')

        guide_visible = js('const e=document.querySelector(".app-bar #step-button"),r=e?.getBoundingClientRect();return !!r&&r.width>0&&r.height>0&&getComputedStyle(e).visibility!=="hidden"&&!!e.querySelector(".step-button-title").textContent')
        click('.app-bar #step-menu-toggle')
        wait(lambda: js('return !document.querySelector("#step-menu").hidden&&!!document.querySelector("#step-menu [data-guide-toggle]")'))
        check('the step menu lists the steps of a new analysis', js('return document.querySelectorAll("#step-menu [data-step-go]").length===11&&document.querySelector("#step-menu-toggle").getAttribute("aria-expanded")==="true"'))
        click('#step-menu [data-guide-toggle]')
        wait(lambda: js('return EfantasAssistantGuide.enabled()&&!!document.querySelector("#assistant-guide")&&document.querySelector("#step-menu").hidden'))
        check('visible step button and its menu open the existing guide without an LLM request', guide_visible and len(posts()) == 0)
        js('EfantasAssistantGuide.enable(false);return true')
        wait(lambda: js('return !EfantasAssistantGuide.enabled()&&!document.querySelector("#assistant-guide")'))

        click('[data-shell-section="models"]')
        check('activity rail filters navigation to model-related pages', js("const nav=document.querySelector('#navigation');return EfantasWorkbenchShell.snapshot().section==='models'&&!nav.querySelector('[data-route=task-models]').hidden&&nav.querySelector('[data-route=connections]').hidden"))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            QTest.qWait(100)
            check(role + ' keeps all original anchors through presentation changes', same_anchors())
            click('[data-shell-section="research"]')
            check(role + ' can reach research documents through the activity rail', js("return !document.querySelector('#navigation [data-route=task-documents]').hidden"))

        click('[data-shell-section="workspace"]')
        js('document.querySelector("#navigation [data-workspace-group=analysis]").open=true;return true')
        QTest.qWait(100)
        click('#navigation [data-workspace-group="analysis"] > summary')
        wait(lambda: js('return EfantasDesktop.workspace.snapshot().groups.analysis===false'))
        js('const w=EfantasDesktop.workspace,s=w.snapshot();w.guide(!s.guide);w.guide(s.guide);const a=EfantasWorkbenchShell.snapshot();EfantasWorkbenchShell.sync(a.route,a.mode);return true')
        QTest.qWait(2300)
        check('user-collapsed navigation group stays closed through shell sync and polling', js('return !document.querySelector("#navigation [data-workspace-group=analysis]").open&&EfantasDesktop.workspace.snapshot().groups.analysis===false'))

        for page in ('connections', 'settings', 'photo-tasks', 'analysis-results'):
            open_page(page)
            check(page + ' opens a real app route in an editor tab', js('return EfantasWorkbenchShell.snapshot().panels.includes(' + json.dumps('page:' + page) + ')&&document.querySelector("#main").closest("#workbench-dock")!==null'))
            check(page + ' does not replace the permanent app nodes', same_anchors())
        open_page('settings')
        wait(lambda: js('return !!document.querySelector("#local-llm")'))
        check('local LLM settings still use the existing native bridge', js('return !!EfantasPlatform.localLlm&&!!EfantasDesktop.localLlm&&!!document.querySelector("#local-llm-heading")'))

        if js('return document.querySelector("#assistant-panel").hidden'):
            click('#assistant-toggle')
        js('document.querySelector("#assistant-input").value="Smoke synthetic chat draft";document.querySelector("#assistant-input").dispatchEvent(new Event("input",{bubbles:true}));EfantasDesktop.photoTasks.setDraft("requestText","Smoke synthetic analysis draft");return true')
        check('local unsent drafts have not started an LLM or analysis request', len(posts()) == 0)
        for page in ('home', 'photo-tasks', 'task-documents', 'settings'):
            open_page(page)
        check('route tabs preserve the unsent conversation and analysis drafts', js('return document.querySelector("#assistant-input").value==="Smoke synthetic chat draft"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke synthetic analysis draft"') and same_anchors())

        click('#assistant-toggle')
        wait(lambda: js('return !EfantasWorkbenchShell.snapshot().panels.includes("assistant")'))
        check('hiding the assistant retains its original input node and draft', same_anchors() and js('return document.querySelector("#assistant-input").value==="Smoke synthetic chat draft"'))
        click('#assistant-toggle')
        wait(lambda: js('return EfantasWorkbenchShell.snapshot().panels.includes("assistant")'))
        check('restoring the assistant reconnects the same pane', same_anchors() and js('return !!document.querySelector("#assistant-panel").closest("#workbench-dock")&&!document.querySelector("#assistant-panel").hidden'))
        width_states = []
        for width in (1280, 1100, 1280):
            window.resize(width, 800)
            QTest.qWait(200)
            width_states.append(same_anchors() and js('return !document.querySelector("#assistant-panel").hidden&&EfantasWorkbenchShell.snapshot().panels.includes("assistant")&&document.querySelector("#assistant-input").value==="Smoke synthetic chat draft"'))
        check('open docked assistant retains visibility, tab and draft across 1280-1100-1280 resize', all(width_states))
        window.resize(1500, 960)
        QTest.qWait(200)
        # More editor tabs than the strip shows. Dockview scrolls a tab into view when it is selected, but not when the
        # window narrows or when the app reopens the page already selected; the shell keeps the tab in sight then, and
        # only the tab strip moves.
        tab_strip = '[...document.querySelectorAll("#workbench-dock .dv-tabs-container")].sort((a,b)=>b.querySelectorAll(".dv-tab").length-a.querySelectorAll(".dv-tab").length)[0]'
        tab_in_view = ('const strip=' + tab_strip + ',tab=strip?.querySelector(".dv-active-tab"),a=strip?.getBoundingClientRect(),b=tab?.getBoundingClientRect();'
                       'return !!b&&strip.scrollWidth>strip.clientWidth+40&&b.width>0&&b.left>=a.left-1&&b.right<=a.right+1&&document.scrollingElement.scrollLeft===0')
        for page in ('features', 'preparation', 'roadmap', 'experiments', 'tools'):
            open_page(page)
        window.resize(1024, 680)
        QTest.qWait(900)
        check('a narrower window keeps the active editor tab inside its tab strip', js(tab_in_view))
        window.resize(1500, 960)
        QTest.qWait(600)
        open_page('home')
        js('const strip=' + tab_strip + ';strip.scrollLeft=strip.scrollWidth;return true')
        QTest.qWait(150)
        open_page('home')
        check('reopening the selected page brings its scrolled-away tab back into the strip', js(tab_in_view))
        js('EfantasWorkbenchShell.show("properties",true);return true')
        QTest.qWait(2300)  # Let the existing assistant's context refresh run while its tab is inactive.
        check('inactive assistant tab keeps native context and unsent input connected', same_anchors() and js('return document.querySelector("#assistant-input")?.value==="Smoke synthetic chat draft"'))
        js('EfantasWorkbenchShell.show("assistant",true);return true')
        QTest.qWait(100)
        check('switching back from properties preserves the conversation draft', same_anchors() and js('return document.querySelector("#assistant-input")?.value==="Smoke synthetic chat draft"'))
        js('EfantasWorkbenchShell.show("navigation",false);return true')
        QTest.qWait(100)
        js('EfantasWorkbenchShell.show("navigation",true);return true')
        QTest.qWait(100)
        check('navigation can be hidden and restored without rebuilding its controls', same_anchors())
        click('#workflow-toggle')
        QTest.qWait(100)
        click('#workflow-toggle')
        check('lower execution pane toggles without losing its identity', same_anchors())
        js('EfantasWorkbenchShell.reset();return true')
        QTest.qWait(400)
        check('resetting Dockview preserves both unsent drafts', same_anchors() and js('return document.querySelector("#assistant-input").value==="Smoke synthetic chat draft"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke synthetic analysis draft"'))
        check('presentation actions never approve a plan, capture or external request', js('const {state,draft}=EfantasDesktop.photoTasks.snapshot();return !state.task_confirmed&&!state.plan_confirmed&&draft.confirmed===false&&draft.captureConsent===false&&draft.quickConsent===false'))

        open_page('photo-tasks')
        for width, height, zoom in ((1280, 800, 1), (1280, 800, 1.25), (1500, 960, 1)):
            window.resize(width, height)
            window.view.setZoomFactor(zoom)
            QTest.qWait(350)
            value = js('const m=document.querySelector("#main"),r=m.getBoundingClientRect(),d=document.querySelector("#workbench-dock").getBoundingClientRect(),b=m.querySelector("[data-photo-action=choose-input],[data-photo-action=choose-image]")?.getBoundingClientRect();return {width:innerWidth,height:innerHeight,mainWidth:r.width,mainHeight:r.height,mainTop:r.top,mainBottom:r.bottom,inputButton:b?{top:b.top,bottom:b.bottom,height:b.height}:null,dockRight:d.right,dockBottom:d.bottom,bodyOverflow:document.body.scrollWidth>innerWidth+2,mainOverflow:m.scrollWidth>m.clientWidth+2,pane:m.dataset.paneSize}')
            geometry.append({'window_width': width, 'window_height': height, 'zoom': zoom, **value})
            check(f'{width}x{height} at {zoom}: dock remains inside the viewport', value['dockRight'] <= value['width'] + 2 and value['dockBottom'] <= value['height'] + 2 and not value['bodyOverflow'])
            check(f'{width}x{height} at {zoom}: actual input screen remains usable', value['mainWidth'] >= 260 and value['mainHeight'] >= 180 and not value['mainOverflow'])
            if width == 1280 and zoom == 1:
                button = value['inputButton']
                check('default 1280px analysis view exposes the input action without scrolling', button is not None and button['height'] > 0 and button['top'] >= value['mainTop'] and button['bottom'] <= value['mainBottom'] + 1)
        check('returning from zoom to a larger window restores the central work area', geometry[-1]['mainWidth'] >= geometry[0]['mainWidth'] - 1 and geometry[-1]['mainHeight'] >= geometry[0]['mainHeight'] - 1)
        screenshot('workbench-ko-analysis.png')

        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:"en"}));return true')
        wait(lambda: js('return EfantasLocale.language()==="en"'))
        QTest.qWait(200)
        check('editor tab titles follow the selected English app language', js('return document.querySelector("#route-label").textContent===EfantasWorkspace.label("photo-tasks")&&EfantasWorkbenchShell.snapshot().mode===document.body.dataset.workspace'))
        check('new workbench chrome is translated into English', js('return document.querySelector("#workbench-find").textContent.includes(EfantasLocale.t("dock.find",{},"Find feature"))&&document.querySelector("[data-shell-section=models] span").textContent===EfantasLocale.t("dock.models",{},"Models")'))
        check('locale changes do not replace nodes or clear unsent drafts', same_anchors() and js('return document.querySelector("#assistant-input").value==="Smoke synthetic chat draft"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke synthetic analysis draft"'))
        screenshot('workbench-en-analysis.png')

        before_width = js('return document.querySelector("#workspace-sidebar").clientWidth')
        drag_left_sash()
        saved_sidebar_width = js('return document.querySelector("#workspace-sidebar").clientWidth')
        check('real Qt pointer drag resizes the Dockview navigation pane', saved_sidebar_width >= before_width + 25)
        check('dragging Dockview sash preserves native anchors and unsent drafts', same_anchors() and js('return document.querySelector("#assistant-input").value==="Smoke synthetic chat draft"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke synthetic analysis draft"'))

        wait(lambda: js('return !!EfantasPlatform.preferences.get("workbench-dock-layout-v2",null)'))
        QTest.qWait(400)
        check('saved layout contains no execution parameters or draft text', js('const saved=EfantasPlatform.preferences.get("workbench-dock-layout-v2",null);return saved.version===2&&Object.values(saved.layout.panels).every(p=>!Object.hasOwn(p,"params"))&&!JSON.stringify(saved).includes("synthetic analysis draft")&&!JSON.stringify(saved).includes("synthetic chat draft")'))
        reload()
        check('layout reload keeps the real Dockview shell and native app route', js('return EfantasWorkbenchShell.snapshot().ready&&EfantasWorkbenchShell.snapshot().currentPage==="photo-tasks"&&document.querySelectorAll("#main").length===1&&!!document.querySelector("#main").closest("#workbench-dock")'))
        check('sash adjustment is stored and restored at the same viewport size', abs(js('return document.querySelector("#workspace-sidebar").clientWidth') - saved_sidebar_width) <= 2)
        check('explicit assistant visibility survives a reload', js('return !document.querySelector("#assistant-panel").hidden&&EfantasWorkbenchShell.snapshot().panels.includes("assistant")'))
        remember_anchors()
        js('EfantasPlatform.preferences.setStored("workbench-dock-layout-v2",{version:2,section:"__proto__",layout:{grid:{},panels:{"page:foreign":{id:"page:foreign",contentComponent:"execute-server-command",params:{request:"Smoke synthetic blocked restored request"}}}}});return true')
        reload()
        check('foreign stored components and prototype sections fall back to the app layout', js('return EfantasWorkbenchShell.snapshot().ready&&EfantasWorkbenchShell.snapshot().section!=="__proto__"&&!EfantasWorkbenchShell.snapshot().panels.includes("page:foreign")&&document.querySelectorAll("#main").length===1&&!!document.querySelector("#main").closest("#workbench-dock")'))
        check('layout movement, roles, locales, reset and reload issue no POST', len(posts()) == 0)
        check('bundled shell makes no blocked external asset requests', not window.interceptor.blocked)
        check('Qt renderer has no JavaScript errors', not window.page.console_errors)
        screenshot('workbench-en-recovered.png')
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        checks.append({'name': 'harness', 'ok': False, 'error': error})
        try:
            screenshot('failure.png')
            state = js('return {shell:globalThis.EfantasWorkbenchShell?.snapshot(),body:document.body.dataset,location:location.hash,main:document.querySelector("#main")?.getBoundingClientRect().toJSON()}')
            (out / 'failure-state.json').write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception:
            pass
    finally:
        window.close()
        QTest.qWait(150)
        fixture.close()
    report = {'passed': error is None and all(row['ok'] for row in checks), 'checks': checks,
              'geometry': geometry, 'post_count': len(posts()), 'error': error,
              'scope': 'Actual Qt/WebChannel app and bundled Dockview. Synthetic localhost reads only; no inference or cloud LLM.',
              'console_errors': window.page.console_errors, 'blocked_requests': window.interceptor.blocked}
    (out / 'workbench-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'error': error, 'out': str(out)}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
