"""Named layouts in an isolated Qt app; no inference or server mutations."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'layouts_ui_smoke.json').read_text(encoding='utf-8'))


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


LAYOUT_CONTRAST = r'''
function rgba(value){const p=value.match(/[\d.]+/g)?.map(Number)||[];return p.length>=3?[p[0],p[1],p[2],p[3]??1]:[0,0,0,0];}
function over(a,b){const alpha=a[3]+b[3]*(1-a[3]);return alpha?[0,1,2].map(i=>(a[i]*a[3]+b[i]*b[3]*(1-a[3]))/alpha).concat(alpha):[0,0,0,0];}
function background(node){const chain=[];for(let e=node;e;e=e.parentElement)chain.unshift(e);return chain.reduce((value,e)=>over(rgba(getComputedStyle(e).backgroundColor),value),[255,255,255,1]);}
function luminance(a){const rgb=a.slice(0,3).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];}
return [...document.querySelectorAll('.ide-layout-popup strong,.ide-layout-popup label,.ide-layout-popup legend,.ide-layout-presets button,.ide-layout-save button,.ide-layout-save p,.ide-layout-save input,.ide-layout-saved select,.ide-layout-saved button,[data-layout-action=reset]')].filter(e=>{
 const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&!e.disabled&&s.visibility!=='hidden'&&s.display!=='none';
}).map(e=>{const b=background(e),f=over(rgba(getComputedStyle(e).color),b),a=luminance(f),z=luminance(b);return {tag:e.tagName,control:e.dataset.layoutPreset||e.dataset.layoutAction||e.id||e.className,foreground:f,background:b,contrast:(Math.max(a,z)+.05)/(Math.min(a,z)+.05)};});
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('layout_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1500, 960)
    window.show()
    checks, observations, error = [], {}, None

    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Layout condition timed out')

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

    def key(value, modifier=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(window.view.focusProxy() or window.view, value, modifier)
        QTest.qWait(70)

    def click(selector):
        point = js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("Missing layout control");EfantasPaneNavigation.reveal(e,{block:"nearest"});const r=e.getBoundingClientRect();if(r.width<=0||r.height<=0||r.top<0||r.bottom>innerHeight)throw Error("Layout control is clipped: "+' + json.dumps(selector) + ');return {x:r.x+r.width/2,y:r.y+r.height/2}')
        zoom = window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(point['x'] * zoom), round(point['y'] * zoom)))
        QTest.qWait(100)

    def popup():
        if not js('return !!document.querySelector(".ide-layout-popup")'):
            click('#workbench-layout')
        wait(lambda: js('return !!document.querySelector(".ide-layout-popup")'))

    def preserved():
        return js('return Object.entries(window.__smokeNodes).every(([id,n])=>n===document.getElementById(id)&&n.isConnected&&document.querySelectorAll("#"+id).length===1)&&document.querySelector("#assistant-input").value==="Smoke unsent note"&&EfantasDesktop.photoTasks.snapshot().draft.requestText==="SMOKE_PRIVATE_REQUEST"&&location.hash===window.__smokeRoute&&EfantasWorkbenchShell.snapshot().mode===window.__smokeRole')

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!globalThis.EfantasWorkbenchLayouts'))
        QTest.qWait(250)
        js('window.__smokeNodes=Object.fromEntries(["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>[id,document.getElementById(id)]));window.__smokeRoute=location.hash;window.__smokeRole=EfantasWorkbenchShell.snapshot().mode;EfantasDesktop.photoTasks.setDraft("requestText","SMOKE_PRIVATE_REQUEST");EfantasWorkbenchShell.show("assistant");return true')
        click('#assistant-input')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Smoke unsent note')
        popup()
        check('layout popup is named and within the viewport', js('const p=document.querySelector(".ide-layout-popup"),r=p.getBoundingClientRect();return p.getAttribute("role")==="dialog"&&!!document.getElementById(p.getAttribute("aria-labelledby"))&&r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight'))
        click('#workbench-layout')
        check('repeated toolbar click dismisses the popup', js('return !document.querySelector(".ide-layout-popup")'))
        popup()
        key(Qt.Key.Key_Down)
        check('layout options support arrow key movement', js('return document.activeElement?.dataset.layoutPreset==="analysis"'))
        key(Qt.Key.Key_Escape)
        check('Escape restores the toolbar focus', js('return !document.querySelector(".ide-layout-popup")&&document.activeElement?.id==="workbench-layout"'))
        for preset in ('analysis', 'development', 'research', 'basic'):
            popup()
            click('[data-layout-preset=' + preset + ']')
            check(preset + ' preset actually applies', js('return EfantasWorkbenchShell.snapshot().layoutPreset===' + json.dumps(preset) + '&&!document.querySelector(".ide-layout-popup")'))
            check(preset + ' preserves original nodes, request, chat and current role', preserved())
        popup()
        click('[data-layout-toggle=assistant]')
        check('assistant visibility is a persistent UI toggle only', js('return !EfantasWorkbenchShell.snapshot().panels.includes("assistant")&&document.querySelector("#assistant-panel").hidden'))
        click('#workbench-layout-name')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Smoke Workspace')
        key(Qt.Key.Key_Return)
        check('named layout is stored and selected', js('const rows=EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key,null)?.items;return rows?.length===1&&rows[0].name==="Smoke Workspace"&&document.querySelector("#workbench-saved-layout").value===rows[0].id'))
        js('window.__smokeSaved=EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items[0].id;return true')
        check('saved JSON excludes request, chat, credentials, title and execution data', js('const s=JSON.stringify(EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key));return !["SMOKE_PRIVATE_REQUEST","Smoke unsent note","params","requestText","consent","origin","api_key","title"].some(v=>s.includes(v))'))
        click('[data-layout-preset=analysis]')
        check('analysis preset hides navigation and properties', js('const p=EfantasWorkbenchShell.snapshot().panels;return !p.includes("navigation")&&!p.includes("properties")&&p.includes("assistant")'))
        popup()
        js('document.querySelector("#workbench-saved-layout").value=window.__smokeSaved;document.querySelector("#workbench-saved-layout").dispatchEvent(new Event("change",{bubbles:true}));return true')
        click('[data-layout-action=load]')
        check('loading restores saved panel visibility without navigation', js('const p=EfantasWorkbenchShell.snapshot().panels;return p.includes("navigation")&&!p.includes("assistant")&&EfantasWorkbenchShell.snapshot().layoutPreset===window.__smokeSaved') and preserved())
        js('window.__smokeWide=JSON.stringify(EfantasPlatform.preferences.get("workbench-dock-layout-v2"));return true')
        window.resize(850, 680)
        QTest.qWait(400)
        wait(lambda: js('return EfantasWorkbenchShell.snapshot().responsiveMode!=="wide"'))
        check('automatic compact layout does not overwrite wide preferences', js('return JSON.stringify(EfantasPlatform.preferences.get("workbench-dock-layout-v2"))===window.__smokeWide'))
        popup()
        click('[data-layout-preset=research]')
        check('a preset in a compact window adapts to existing tabs', js('return EfantasWorkbenchShell.snapshot().responsiveMode!=="wide"&&EfantasWorkbenchShell.snapshot().layoutPreset==="research"') and preserved())
        popup()
        click('#workbench-layout-name')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Smoke Compact')
        key(Qt.Key.Key_Return)
        check('saving in compact mode stores a valid canonical layout', js('const r=EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items;return r.length===2&&r.some(x=>x.name==="Smoke Compact"&&EfantasWorkbenchLayouts.sanitizeLayout(x.layout,[...EfantasWorkspace.routeIds.map(id=>"page:"+id),"page:analysis-blocks","navigation","assistant","properties","activity","problems","output","debug","connections"]))&&EfantasWorkbenchShell.snapshot().responsiveMode!=="wide"'))
        key(Qt.Key.Key_Escape)
        window.resize(1500, 960)
        QTest.qWait(400)
        wait(lambda: js('return EfantasWorkbenchShell.snapshot().responsiveMode==="wide"'))
        check('wide return restores the selected preset without losing content', preserved())
        popup()
        js('document.querySelector("#workbench-saved-layout").value=window.__smokeSaved;document.querySelector("#workbench-saved-layout").dispatchEvent(new Event("change",{bubbles:true}));return true')
        click('[data-layout-action=delete]')
        check('deletion removes only the selected saved layout', js('return EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items.length===1&&!EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items.some(x=>x.id===window.__smokeSaved)'))
        click('[data-layout-action=reset]')
        QTest.qWait(250)
        check('reset restores layout without deleting named layouts or drafts', preserved() and js('return EfantasWorkbenchShell.snapshot().layoutPreset==="basic"&&EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items.length===1'))
        js('const d=document.createElement("dialog");d.id="smoke-blocker";document.body.append(d);d.showModal();return true')
        check('layout menu cannot open over a modal app dialog', js('return EfantasWorkbenchShell.openLayoutMenu()===false&&!document.querySelector(".ide-layout-popup")'))
        js('document.querySelector("#smoke-blocker").close();document.querySelector("#smoke-blocker").remove();return true')
        popup()
        saved_id = js('return EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items[0].id')
        js('document.querySelector("#workbench-saved-layout").value='+json.dumps(saved_id)+';document.querySelector("#workbench-saved-layout").dispatchEvent(new Event("change",{bubbles:true}));return true')
        click('[data-layout-action=load]')
        loaded = []
        window.view.loadFinished.connect(loaded.append)
        key(Qt.Key.Key_F5)
        wait(lambda: bool(loaded))
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&globalThis.EfantasWorkbenchShell?.snapshot().ready'))
        check('named layout and selected preset survive renderer reload', js('return EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items[0].id==='+json.dumps(saved_id)+'&&EfantasWorkbenchShell.snapshot().layoutPreset==='+json.dumps(saved_id)))
        js('const first=EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items[0];EfantasPlatform.preferences.setStored(EfantasWorkbenchLayouts.key,{version:1,items:Array.from({length:10},(_,i)=>({...first,id:"saved-limit-"+i,name:"Reserved "+i}))});window.__smokeFull=JSON.stringify(EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key));return true')
        popup()
        click('#workbench-layout-name')
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Eleventh layout')
        key(Qt.Key.Key_Return)
        check('a full library rejects a new name without discarding saved layouts', js('return JSON.stringify(EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key))===window.__smokeFull&&document.querySelector(".ide-layout-status").textContent.length>0'))
        click('#workbench-layout-name')
        key(Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(window.view.focusProxy() or window.view, 'Reserved 1')
        key(Qt.Key.Key_Return)
        check('an existing name can be replaced at the library limit', js('const r=EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items;return r.length===10&&r[0].id==="saved-limit-1"&&EfantasWorkbenchShell.snapshot().layoutPreset==="saved-limit-1"&&new Set(r.map(x=>x.id)).size===10'))
        observations['popup_states'] = []
        expected = {
            'ko': [_KO['text_001'], _KO['text_002'], _KO['text_003'], _KO['text_004'], _KO['text_005'], _KO['text_006'], _KO['text_007']],
            'en': ['Workspace layout', 'Default', 'Analysis focus', 'Models and development', 'Research review', 'Save current layout', 'Saved layouts'],
        }
        for language in ('ko', 'en'):
            for theme in ('light', 'dark'):
                key(Qt.Key.Key_Escape)
                js('EfantasLocale.setLanguage('+json.dumps(language)+');EfantasWorkbenchTheme.set('+json.dumps(theme)+');return true')
                QTest.qWait(200)
                popup()
                labels = js('return [document.querySelector("#workbench-layout-title").textContent,...[...document.querySelectorAll("[data-layout-preset]")].map(e=>e.textContent),document.querySelector(".ide-layout-save button").textContent,document.querySelector("label[for=workbench-saved-layout]").textContent]')
                check(language+' '+theme+' popup displays localized layout controls', labels == expected[language])
                rows = js(LAYOUT_CONTRAST)
                check(language+' '+theme+' popup text contrast meets 4.5 to 1', len(rows) >= 15 and all(row['contrast'] >= 4.5 for row in rows))
                observations['popup_states'].append({'language': language, 'theme': theme, 'labels': labels, 'contrasts': rows})
                if (language, theme) in (('ko', 'light'), ('en', 'dark')):
                    window.view.grab().save(str(args.out / ('layout-popup-'+language+'-'+theme+'.png')))
        observations['presentation'] = js('return {preset:EfantasWorkbenchShell.snapshot().layoutPreset,mode:EfantasWorkbenchShell.snapshot().responsiveMode,saved:EfantasPlatform.preferences.get(EfantasWorkbenchLayouts.key).items.length}')
        check('layout operations send no server mutation', not any(row.get('method') == 'POST' for row in fixture.requests))
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
    finally:
        console = list(window.page.console_errors)
        blocked = list(window.interceptor.blocked)
        window._close_without_prompt = True
        window.close()
        QTest.qWait(100)
        fixture.close()
    result = {'checks': checks, 'observations': observations, 'error': error, 'console_errors': console,
              'blocked_requests': blocked, 'mutation_requests': sum(row.get('method') == 'POST' for row in fixture.requests),
              'scope': 'Actual Qt and renderer DOM; synthetic read-only localhost fixture; no model, LLM or cloud use.'}
    (args.out / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'checks': len(checks), 'passed': sum(row['ok'] for row in checks), 'error': error, 'out': str(args.out)}, ensure_ascii=False))
    return 1 if error or console or blocked else 0


if __name__ == '__main__':
    raise SystemExit(main())
