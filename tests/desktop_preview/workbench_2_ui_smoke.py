"""Light/dark, bottom panels and real Qt geometry using synthetic localhost only.

The fixture supplies a version warning through the existing setup API. No
analysis, model preparation, camera, cloud API or backend module is used.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'workbench_2_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from qt_test_isolation import isolate_qt_paths

from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


class ThemeFixture(SetupFixture):
    def dispatch(self, method, path, headers, body):
        status, response = super().dispatch(method, path, headers, body)
        if method == 'GET' and path == '/api/v1/setup' and status == 200:
            for item in response['data']['items']:
                if item['id'] == 'plate_detector':
                    item.setdefault('model', {})['revision_matches_checked'] = False
        return status, response


CONTRAST_JS = r"""
const categories={
  button:'#main button:not(:disabled),#main a.button',
  label:'#main .first-setup-consent span',
  empty:'#assistant-panel .assistant-empty,#workflow-progress .terminal-request',
  info:'#main .first-setup-features>p,#workflow-progress .work-pane-heading>span,#workflow-progress .terminal-caption',
  warning:'#main .form-error[role=alert]'
};
function rgba(value){
  if(!value||value==='transparent')return [0,0,0,0];
  const parts=value.match(/[\d.]+/g)?.map(Number)||[];
  if(parts.length<3)throw Error('Unsupported computed color: '+value);
  return [parts[0],parts[1],parts[2],parts.length>3?parts[3]:1];
}
function over(top,bottom){
  const alpha=top[3]+bottom[3]*(1-top[3]);
  return alpha?[0,1,2].map(i=>(top[i]*top[3]+bottom[i]*bottom[3]*(1-top[3]))/alpha).concat(alpha):[0,0,0,0];
}
function background(node){
  const ancestors=[];for(let el=node;el;el=el.parentElement)ancestors.unshift(el);
  let value=[255,255,255,1];
  for(const el of ancestors)value=over(rgba(getComputedStyle(el).backgroundColor),value);
  return value;
}
function luminance(color){
  const c=color.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
  return .2126*c[0]+.7152*c[1]+.0722*c[2];
}
const results=[];
for(const [category,selector]of Object.entries(categories)){
  const elements=[...document.querySelectorAll(selector)].filter(el=>{
    const r=el.getBoundingClientRect(),s=getComputedStyle(el);
    return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'&&el.textContent.trim();
  }).slice(0,12);
  for(const el of elements){
    const bg=background(el),fg=over(rgba(getComputedStyle(el).color),bg),a=luminance(fg),b=luminance(bg);
    results.push({category,tag:el.tagName,className:el.className,text:el.textContent.trim().slice(0,90),
      foreground:fg,background:bg,backgroundImage:getComputedStyle(el).backgroundImage,
      contrast:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)});
  }
}
return results;
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-workbench-2-'))
    if out.exists() and any(out.iterdir()):
        parser.error('--out must be an empty disposable directory')
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(320, 240, QImage.Format.Format_RGB32)
    image.fill(QColor('#385b68'))
    source = out / 'synthetic-input.jpg'
    assert image.save(str(source), 'JPEG')
    fixture = ThemeFixture(source.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('theme_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1500, 960)
    window.show()
    checks, geometry, contrasts, panel_text = [], [], [], {}

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('Condition timed out')

    def js(code):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', result.append)
        wait(lambda: bool(result), 6)
        packet = json.loads(result[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, ok):
        checks.append({'name': name, 'ok': bool(ok)})
        print(name + ': ' + str(bool(ok)), flush=True)
        if not ok:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("Missing or disabled UI control");e.click();return true')
        QTest.qWait(100)

    def ready():
        return js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready===true&&!!globalThis.EfantasWorkbenchTheme')

    def reload():
        window.view.reload()
        QTest.qWait(250)
        wait(ready)
        QTest.qWait(350)

    def open_page(page):
        js('EfantasWorkbenchShell.open(' + json.dumps(page) + ');return true')
        wait(lambda: js('return location.hash==="#' + page + '"&&EfantasWorkbenchShell.snapshot().currentPage===' + json.dumps(page)))
        QTest.qWait(120)

    def screenshot(name):
        QTest.qWait(100)
        window.view.grab().save(str(out / name))

    def posts():
        return sum(row['method'] == 'POST' for row in fixture.requests)

    def remember():
        js('window.__smokeNodes=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));window.__smokeConsent=document.querySelector("[data-setup-consent=plate_detector]");window.__smokeChat=document.querySelector("#assistant-input");return true')

    def preserved():
        return js('return Object.entries(__smokeNodes).every(([id,node])=>node===document.getElementById(id)&&node.isConnected&&document.querySelectorAll("#"+id).length===1)&&__smokeChat===document.querySelector("#assistant-input")&&__smokeChat.value==="Smoke unsent conversation"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="Smoke unsent analysis"&&__smokeConsent===document.querySelector("[data-setup-consent=plate_detector]")&&__smokeConsent.checked')

    def inspect_geometry(panel='activity'):
        selector = '#workflow-progress' if panel == 'activity' else '#workbench-' + panel
        return js('const main=document.querySelector("#main"),nav=document.querySelector("#workspace-sidebar"),assistant=document.querySelector("#assistant-panel"),footer=document.querySelector(".status-bar"),dock=document.querySelector("#workbench-dock"),node=document.querySelector(' + json.dumps(selector) + '),bottom=node?.closest(".ide-dock-content");let group=node?.closest(".dv-groupview");if(!group&&bottom){const b=bottom.getBoundingClientRect();group=[...dock.querySelectorAll(".dv-groupview")].find(e=>{const r=e.getBoundingClientRect();return Math.abs(r.left-b.left)<2&&Math.abs(r.right-b.right)<2&&Math.abs(r.bottom-b.bottom)<2;});}const rect=e=>{const r=e?.getBoundingClientRect();return r?{left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height}:null};return {viewport:{width:innerWidth,height:innerHeight},main:rect(main),navigation:rect(nav),assistant:rect(assistant),footer:rect(footer),dock:rect(dock),bottom:rect(bottom),bottomGroup:rect(group),mainOverflow:main.scrollWidth>main.clientWidth+2,bodyOverflow:document.body.scrollWidth>innerWidth+2}')

    error = None
    try:
        wait(ready)
        wait(lambda: js('return EfantasDesktop.firstSetup.snapshot().status==="ready"'))
        QTest.qWait(350)  # Include the two-frame default-layout placement before observing fresh geometry.
        check('a fresh native workbench defaults to light theme', js('return EfantasWorkbenchTheme.get()==="light"&&document.body.dataset.workbenchTheme==="light"'))
        check('new bottom views do not issue server mutations during startup', posts() == 0)
        fresh = inspect_geometry()
        geometry.append({'kind': 'fresh', **fresh})
        # Fresh startup: explorer and assistant in the approved proportions; the lower group starts closed.
        check('fresh startup applies the same usable panel proportions as a reset', abs(fresh['navigation']['width'] / fresh['dock']['width'] - .17) <= .02 and abs(fresh['assistant']['width'] / fresh['dock']['width'] - .266) <= .02 and fresh['bottomGroup'] is None and not js('return EfantasWorkbenchShell.snapshot().panels.some(id=>["activity","problems","output","debug","connections"].includes(id))'))
        screenshot('light-home.png')
        open_page('preparation')
        wait(lambda: js('return !!document.querySelector("[data-setup-consent=plate_detector]")&&!!document.querySelector(".form-error[role=alert]")'))
        if js('return document.querySelector("#assistant-panel").hidden'):
            click('#assistant-toggle')
        js('const checkbox=document.querySelector("[data-setup-consent=plate_detector]");checkbox.checked=true;checkbox.dispatchEvent(new Event("change",{bubbles:true}));document.querySelector("#assistant-input").value="Smoke unsent conversation";document.querySelector("#assistant-input").dispatchEvent(new Event("input",{bubbles:true}));EfantasDesktop.photoTasks.setDraft("requestText","Smoke unsent analysis");return true')
        QTest.qWait(100)
        remember()
        # The one theme control is the title-bar button (the toolbar keeps Layout).
        theme_button = window.window_chrome.buttons['theme']
        theme_control_visible = theme_button.isVisible() and theme_button.isEnabled() and not js('return !!document.querySelector("#workbench-theme")')
        QTest.mouseClick(theme_button, Qt.MouseButton.LeftButton)
        wait(lambda: js('return EfantasWorkbenchTheme.get()==="dark"'))
        check('visible title-bar theme button changes theme without replacing user state', theme_control_visible and preserved())
        QTest.mouseClick(theme_button, Qt.MouseButton.LeftButton)
        wait(lambda: js('return EfantasWorkbenchTheme.get()==="light"'))
        for theme in ('light', 'dark', 'light', 'dark'):
            js('EfantasWorkbenchTheme.set(' + json.dumps(theme) + ');return true')
            wait(lambda: js('return EfantasWorkbenchTheme.get()===' + json.dumps(theme) + '&&document.body.dataset.workbenchTheme===' + json.dumps(theme)))
            check(theme + ' switch retains canonical anchors, unsent drafts and explicit download consent', preserved())
        check('theme changes leave task, plan and capture consent unapproved', js('const s=EfantasDesktop.photoTasks.snapshot();return !s.state.task_confirmed&&!s.state.plan_confirmed&&!s.draft.captureConsent&&!s.draft.quickConsent') and posts() == 0)
        check('invalid explicit theme is rejected without changing the rendered selection', js('try{EfantasWorkbenchTheme.set("__proto__");return false}catch(e){return e.name==="TypeError"&&EfantasWorkbenchTheme.get()==="dark"}'))

        for theme in ('light', 'dark'):
            js('EfantasWorkbenchTheme.set(' + json.dumps(theme) + ');return true')
            QTest.qWait(150)
            rows = js(CONTRAST_JS)
            contrasts.extend({'theme': theme, **row} for row in rows)
            for category in ('button', 'label', 'empty', 'info', 'warning'):
                samples = [row for row in rows if row['category'] == category]
                check(theme + ': representative ' + category + ' text contrast is at least 4.5:1', bool(samples) and all(row['contrast'] >= 4.5 for row in samples))
            screenshot(theme + '-preparation.png')

        reload()
        check('saved dark theme survives a native app view reload', js('return EfantasWorkbenchTheme.get()==="dark"&&document.body.dataset.workbenchTheme==="dark"'))
        for width, height in ((1500, 960), (1280, 800)):
            window.resize(width, height)
            QTest.qWait(250)  # Let Qt/WebEngine publish the new viewport before requesting defaults.
            js('EfantasWorkbenchShell.reset();return true')
            QTest.qWait(450)
            open_page('photo-tasks')
            if js('return document.querySelector("#workflow-progress").hidden'):
                click('.ide-panel-actions [data-shell-toggle=activity]')
                QTest.qWait(300)
            value = inspect_geometry()
            geometry.append({'kind': 'default', 'window_width': width, 'window_height': height, **value})
            group_height = value['bottomGroup']['height'] if value['bottomGroup'] else value['bottom']['height']
            # A normal window (a dock 640 px or taller) opens the lower panel at 24 percent within 184-190 px; a short one at 170 px.
            expected_height = max(184 if value['dock']['height'] >= 640 else 170, min(190, round(value['dock']['height'] * .24)))
            check(str(width) + ': default navigation and assistant use the approved 17 and 26.6 percent proportions', abs(value['navigation']['width'] / value['dock']['width'] - .17) <= .02 and abs(value['assistant']['width'] / value['dock']['width'] - .266) <= .02)
            check(str(width) + ': opened bottom pane uses 24 percent within 184-190px (170px in a short window)', abs(group_height - expected_height) <= 3 and group_height <= 193)
            check(str(width) + ': bottom content touches the status bar without blank space', abs(value['bottom']['bottom'] - value['footer']['top']) <= 2)
            check(str(width) + ': analysis canvas stays useful without horizontal overflow', value['main']['width'] >= 350 and value['main']['height'] >= 320 and not value['mainOverflow'] and not value['bodyOverflow'])
            check(str(width) + ': input action is fully visible in the central canvas', js('const m=document.querySelector("#main").getBoundingClientRect(),b=document.querySelector("[data-photo-action=choose-input],[data-photo-action=choose-image]")?.getBoundingClientRect();return !!b&&b.height>0&&b.top>=m.top&&b.bottom<=m.bottom+1'))
            screenshot('dark-analysis-' + str(width) + '.png')

        for panel in ('activity', 'problems', 'output', 'debug', 'connections'):
            js('EfantasWorkbenchShell.show(' + json.dumps(panel) + ',true);return true')
            QTest.qWait(150)
            selector = '#workflow-progress' if panel == 'activity' else '#workbench-' + panel
            check(panel + ': bottom tab displays its real app content', js('const e=document.querySelector(' + json.dumps(selector) + '),r=e?.getBoundingClientRect();return EfantasWorkbenchShell.snapshot().panels.includes(' + json.dumps(panel) + ')&&!!r&&r.width>0&&r.height>0&&getComputedStyle(e).visibility!=="hidden"'))
            value = inspect_geometry(panel)
            geometry.append({'kind': 'bottom-tab', 'panel': panel, **value})
            check(panel + ': active bottom content touches the footer and spans the right panel', abs(value['bottom']['bottom'] - value['footer']['top']) <= 2 and value['bottom']['right'] >= value['assistant']['right'] - 2)
            panel_text[panel] = js('return document.querySelector(' + json.dumps(selector) + ').textContent.trim()')
            if panel != 'activity':
                observation = js('return document.querySelector(' + json.dumps(selector) + ').dataset.observation')
                check(panel + ': panel identifies observed versus unavailable data', observation in ('observed', 'unknown') and bool(panel_text[panel]) and 'Smoke unsent' not in panel_text[panel])
            if panel == 'problems':
                check('missing diagnostics do not imply that the whole system has no problems', not any(text in panel_text[panel].lower() for text in (_KO['text_001'], _KO['text_002'], 'all systems normal', 'all clear', '0 problems')))
        screenshot('dark-bottom-connections.png')
        theme_before_restore = js('return EfantasWorkbenchTheme.get()')
        js('EfantasWorkbenchShell.show("problems",false);return true')
        wait(lambda: js('return !EfantasWorkbenchShell.snapshot().panels.includes("problems")'))
        click('[data-shell-command="bottom"]')
        wait(lambda: js('return !!document.querySelector("#workbench-command[open] [data-shell-panel=problems]")'))
        click('#workbench-command[open] [data-shell-panel="problems"]')
        wait(lambda: js('return EfantasWorkbenchShell.snapshot().panels.includes("problems")'))
        check('closed lower tab can be restored through the visible bottom-tab picker', js('const p=document.querySelector("#workbench-problems"),r=p.getBoundingClientRect();return r.width>0&&r.height>0&&!document.querySelector("#workbench-command").open'))
        check('restoring a closed tab keeps the selected theme and performs no mutation', js('return EfantasWorkbenchTheme.get()===' + json.dumps(theme_before_restore)) and posts() == 0)
        screenshot('dark-bottom-problems-restored.png')
        check('the new layout storage version is explicit and separate from the previous shell', js('const s=EfantasWorkbenchShell.snapshot();return s.layoutKey==="workbench-dock-layout-v2"'))
        QTest.qWait(350)
        check('v2 layout storage contains presentation panels without execution params', js('const saved=EfantasPlatform.preferences.get("workbench-dock-layout-v2",null);return saved?.version===2&&Object.values(saved.layout.panels).every(panel=>!Object.hasOwn(panel,"params"))'))

        js('EfantasPlatform.preferences.set("workbench-theme-v1",{theme:"dark",request:"Smoke synthetic non-theme value"});return true')
        reload()
        check('malformed persisted theme safely falls back to light', js('return EfantasWorkbenchTheme.get()==="light"&&document.body.dataset.workbenchTheme==="light"'))
        open_page('home')
        screenshot('light-restored-home.png')
        check('theme and bottom panel operations issue zero POST requests', posts() == 0)
        check('only bundled local UI assets were requested', not window.interceptor.blocked)
        check('the Qt renderer has no JavaScript errors', not window.page.console_errors)
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        checks.append({'name': 'harness', 'ok': False, 'error': error})
        try:
            screenshot('failure.png')
            value = js('return {theme:globalThis.EfantasWorkbenchTheme?.get(),shell:globalThis.EfantasWorkbenchShell?.snapshot(),body:document.body.dataset}')
            (out / 'failure-state.json').write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception:
            pass
    finally:
        window.close()
        QTest.qWait(150)
        fixture.close()
    report = {'passed': error is None and all(row['ok'] for row in checks), 'checks': checks,
              'geometry': geometry, 'contrasts': contrasts, 'panel_text': panel_text,
              'error': error, 'post_count': posts(), 'console_errors': window.page.console_errors,
              'blocked_requests': window.interceptor.blocked,
              'scope': 'Actual Qt/WebChannel, real bundled CSS and Dockview, synthetic localhost GET responses. No inference or paid API.'}
    (out / 'workbench-theme-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'error': error, 'out': str(out)}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
