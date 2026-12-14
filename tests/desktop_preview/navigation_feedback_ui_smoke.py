"""Native Qt disclosure, destination feedback and theme contrast checks.

Only generated media, a synthetic localhost fixture and synthetic compatibility
observations are used. No model, cloud request, camera or deployment is involved.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'navigation_feedback_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
import os
from pathlib import Path
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT
from readability_ui_smoke import compatibility_state


class FeedbackFixture(SetupFixture):
    def dispatch(self, method, path, headers, body):
        if path.split('?', 1)[0] == '/api/llm/status':
            # A current server answers the LLM status read. Without it the app checks again on every connection
            # heartbeat and the settings page moves by a line each time, which is not what this test is about.
            self.requests.append({'method': method, 'path': '/api/llm/status'})
            return 200, {'effective': {'query_compile': {'profile': 'sample'}}, 'local': {'ready': False},
                         'external': {}, 'credentials': {}, 'hints': []}
        return super().dispatch(method, path, headers, body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--reduced', action='store_true', help='run with the reduced-motion preference turned on')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    if args.reduced:
        # The page reads the preference from Chromium, which takes it from its flags before the first view exists.
        flags = os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS', '')
        if '--force-prefers-reduced-motion' not in flags.split():
            os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = (flags + ' --force-prefers-reduced-motion').strip()
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor('#284634'))
    source = args.out / 'synthetic.jpg'
    assert image.save(str(source), 'JPEG')
    fixture = FeedbackFixture(source.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('feedback_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1280, 800)
    window.show()
    checks, colors, failure = [], [], None

    def wait(test, seconds=12):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if test():
                return
            QTest.qWait(25)
        raise AssertionError('Timed out waiting for native feedback UI')

    def settled(test, seconds=6):
        # A real click reaches the page through Qt and Chromium; under load that takes longer than a fixed pause.
        try:
            wait(test, seconds)
            return True
        except AssertionError:
            return False

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code +
                                  '})()}}catch(error){return {error:error.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        value = json.loads(values[0] or '{}')
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, ok, **observed):
        checks.append({'name': name, 'ok': bool(ok), **observed})
        if not ok:
            raise AssertionError(name)

    repeated_clicks = []

    def click(selector):
        locate = ('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("Missing control");'
            'for(let p=e.parentElement;p;p=p.parentElement)if(p.tagName==="DETAILS"&&!p.open&&e.tagName!=="SUMMARY")p.open=true;'
            'EfantasPaneNavigation.reveal(e,{block:"center",highlight:false});'
            'const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=document.elementFromPoint(x,y);'
            'if(!r.width||!r.height||!h||!(h===e||e.contains(h)))throw Error("Unreachable control: "+'+json.dumps(selector)+');return {x,y}')
        # A background refresh can move the page between measuring and pressing. A press that lands on inert
        # content (text, a panel background) did nothing and is made again; one that lands on another control fails.
        # Every repeat is listed in the report, so a page that keeps moving stays visible.
        for _ in range(3):
            point = js(locate)
            js('const e=document.querySelector(' + json.dumps(selector) + ');window.__clickLanded=null;'
               'document.addEventListener("click",v=>{window.__clickLanded={inside:e.contains(v.target),'
               'inert:!v.target.closest("a,button,input,select,textarea,label,summary,[role=button],[contenteditable=true]")}},'
               '{capture:true,once:true});return true')
            zoom = window.view.zoomFactor()
            QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier,
                             QPoint(round(point['x'] * zoom), round(point['y'] * zoom)))
            wait(lambda: js('return window.__clickLanded!==null'), 6)
            landed = js('return window.__clickLanded')
            if landed['inside']:
                break
            if not landed['inert']:
                raise AssertionError('The click on ' + selector + ' landed on another control: the page moved while pressing')
            repeated_clicks.append(selector)
            QTest.qWait(600)   # past the double-click interval, so the repeat is a fresh single click
        else:
            raise AssertionError('The click on ' + selector + ' kept landing elsewhere: the page did not hold still')
        QTest.qWait(70)

    def route(name):
        js('EfantasWorkbenchShell.open(' + json.dumps(name) + ');return true')
        wait(lambda: js('return location.hash==="#' + name + '"'))
        QTest.qWait(120)

    def measure(selector):
        row = js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("Missing contrast target");'
            'const rgba=s=>(s.match(/[\\d.]+/g)||[]).map(Number),fg=rgba(getComputedStyle(e).color);'
            'let bg=[255,255,255,1];const chain=[];for(let p=e;p;p=p.parentElement)chain.unshift(p);'
            'for(const p of chain){const c=rgba(getComputedStyle(p).backgroundColor),a=c[3]??1;if(c.length>=3)bg=[0,1,2].map(i=>c[i]*a+bg[i]*(1-a)).concat(1);}'
            'const linear=v=>(v/=255)<=.04045?v/12.92:((v+.055)/1.055)**2.4;'
            'const luminance=c=>.2126*linear(c[0])+.7152*linear(c[1])+.0722*linear(c[2]);'
            'const a=luminance(fg),b=luminance(bg);return {selector:'+json.dumps(selector)+',text:e.textContent.trim().slice(0,180),'
            'foreground:fg,background:bg,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),theme:document.body.dataset.workbenchTheme}')
        colors.append(row)
        check(row['theme'] + ' contrast: ' + selector, row['ratio'] >= 4.5, measured=row)

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready'))
        wait(lambda: js('return EfantasDesktop.photoTasks.snapshot().state.connection==="ready"'))
        before_posts = sum(request['method'] == 'POST' for request in fixture.requests)
        js('window.__feedbackAnchors=["main","workspace-sidebar","assistant-panel","workflow-progress"].map(id=>document.getElementById(id));'
           'window.__feedbackScrollMoves=[];document.addEventListener("scroll",e=>{if(e.target.matches?.(".ide-work-area,body,html")&&(e.target.scrollTop||e.target.scrollLeft))__feedbackScrollMoves.push(e.target.scrollTop)},true);return true')

        if not args.reduced:
            window.compatibility_client.stateChanged.emit(json.dumps(compatibility_state()))
            route('settings')
            wait(lambda: js('return !!document.querySelector("[data-key=capacity-method]")'))
            click('[data-key=capacity-method] > summary')
            check('capacity explanation opens through a real pointer click', settled(lambda: js('return document.querySelector("[data-key=capacity-method]").open')))
            js('window.__capacityDetails=document.querySelector("[data-key=capacity-method]");return true')
            window.compatibility_client.stateChanged.emit(json.dumps(compatibility_state()))
            QTest.qWait(2350)
            check('periodic compatibility updates preserve the same open explanation', js('return __capacityDetails===document.querySelector("[data-key=capacity-method]")&&__capacityDetails.open'))
            click('[data-key=capacity-method] > summary')
            closed = settled(lambda: js('return !__capacityDetails.open'))
            window.compatibility_client.stateChanged.emit(json.dumps(compatibility_state()))
            QTest.qWait(2350)
            after = js('return {same:__capacityDetails===document.querySelector("[data-key=capacity-method]"),open:__capacityDetails.open}')
            check('a user-closed explanation also stays closed on update', closed and after['same'] and not after['open'], closed_by_click=closed, after=after)

        route('progress')
        wait(lambda: js('return !!document.querySelector(".prompt-video")&&!!document.querySelector("[data-prompt-step=\\"3\\"]")'))
        # A fresh wide layout keeps the execution pane folded until the user opens it.
        if js('return document.querySelector("#workflow-progress").hidden'):
            click('.ide-panel-actions [data-shell-toggle=activity]')
            wait(lambda: js('return !document.querySelector("#workflow-progress").hidden'))
        if not args.reduced:
            click('#workflow-progress .work-options > summary')
            js('window.__executionHelp=document.querySelector("#workflow-progress .work-options");return true')
            QTest.qWait(2300)
            check('execution help remains open across regular refresh', js('return __executionHelp===document.querySelector("#workflow-progress .work-options")&&__executionHelp.open'))

        click('[data-prompt-step="3"]')
        wait(lambda: js('return !document.querySelector("#action-notice").hidden&&!!document.querySelector("#workflow-progress .guide-notice")'))
        check('skipping a required step preserves a visible request prerequisite', js(('return document.querySelector("#action-notice-message").textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
        for theme in ['light', 'dark']:
            js('EfantasWorkbenchTheme.set('+json.dumps(theme)+');return true')
            for selector in ['#workflow-progress .guide-notice','#main .guide-notice',
                             '#main .prompt-video > span','#main .prompt-video strong','#main .prompt-video small',
                             '#main .prompt-discover-toggle > span','#main .process-label',
                             '#action-notice-message']:
                measure(selector)
            js('EfantasPaneNavigation.reveal(document.querySelector(".prompt-video"),{highlight:false,block:"center"});return true')
            window.view.grab().save(str(args.out / (theme + '-source-and-warning.png')))

        js('EfantasMotion.setEnabled(true);window.__feedbackEvents=[];window.__feedbackAlpha=[];window.__requestTarget=document.getElementById("prompt-request");'
           'for(const kind of ["animationstart","animationiteration","animationend"])__requestTarget.addEventListener(kind,e=>{if(e.animationName!=="pane-navigation-attention")return;__feedbackEvents.push({kind,name:e.animationName});'
           'if(kind==="animationstart"){const until=performance.now()+2150;const sample=()=>{const c=getComputedStyle(__requestTarget).outlineColor.match(/[\\d.]+/g).map(Number);__feedbackAlpha.push(c.length>3?c[3]:1);if(performance.now()<until)requestAnimationFrame(sample)};requestAnimationFrame(sample)}});return true')
        click('#action-notice-action')
        wait(lambda: js('return document.activeElement===__requestTarget'))
        expected = 'static' if args.reduced else 'pulse'
        check('guidance marks the exact request field without a modal or execution', js('return __requestTarget.getAttribute("data-pane-highlight")==='+json.dumps(expected)+'&&document.querySelectorAll(".pane-navigation-target").length===1'))
        animation = js('const s=getComputedStyle(__requestTarget);return {name:s.animationName,count:s.animationIterationCount,duration:s.animationDuration,reduced:matchMedia("(prefers-reduced-motion: reduce)").matches}')
        if args.reduced:
            check('native reduced-motion preference produces only a static outline', animation['reduced'] and animation['name'] == 'none', animation=animation)
        else:
            check('the destination border runs exactly three finite cycles', animation['name'] == 'pane-navigation-attention' and animation['count'] == '3' and animation['duration'] == '0.65s', animation=animation)
        QTest.qWait(130)
        window.view.grab().save(str(args.out / 'destination-highlight.png'))
        QTest.qWait(2600)
        observed = js('return {events:__feedbackEvents,classPresent:__requestTarget.classList.contains("pane-navigation-target"),same:__requestTarget===document.getElementById("prompt-request")}')
        check('attention finishes cleanly on the original input node', observed['same'] and not observed['classPresent'], observed=observed)
        if not args.reduced:
            kinds = [event['kind'] for event in observed['events']]
            check('refresh does not restart or truncate the three-cycle border', kinds.count('animationstart') == 1 and kinds.count('animationiteration') == 2 and kinds.count('animationend') == 1, events=kinds)
            alpha = js('return __feedbackAlpha')
            states = [value > .75 for value in alpha]
            rises = sum(value and (index == 0 or not states[index-1]) for index, value in enumerate(states))
            check('computed outline color visibly pulses three times and stops transparent', rises == 3 and alpha[-1] < .05, cycles=rises, alpha=alpha)
            js('EfantasMotion.setEnabled(false);return true')
            click('[data-workbench-menu=help]')
            wait(lambda: js('return !!document.querySelector(".ide-app-menu [data-menu-command=language]")'))
            click('.ide-app-menu [data-menu-command=language]')
            wait(lambda: js('return document.activeElement?.id==="app-language"'))
            check('app motion OFF keeps the language destination static', js('const e=document.getElementById("app-language");return e.dataset.paneHighlight==="static"&&getComputedStyle(e).animationName==="none"'))
            window.view.grab().save(str(args.out / 'motion-off-static.png'))
        check('navigation and explanations never submit or download', sum(request['method'] == 'POST' for request in fixture.requests) == before_posts)
        check('four permanent anchors retain identity', js('return __feedbackAnchors.every(e=>document.getElementById(e.id)===e)'))
        check('no hidden-parent reset or movement occurs', js('return !__feedbackScrollMoves.length&&document.querySelector(".ide-work-area").scrollTop===0'))
        check('renderer reports no JavaScript errors', not window.page.console_errors, errors=list(window.page.console_errors))
    except Exception as error:
        failure = type(error).__name__ + ': ' + str(error)
        window.view.grab().save(str(args.out / 'failure.png'))
    finally:
        window.hide()
        window.close()
        QTest.qWait(120)
        fixture.close()
    report = {'checks': checks, 'colors': colors, 'error': failure, 'repeated_clicks': repeated_clicks,
              'passed': failure is None and all(check['ok'] for check in checks),
              'scope': 'Actual isolated Qt; synthetic localhost responses and compatibility estimates only.'}
    (args.out / 'navigation-feedback-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'out': str(args.out), 'checks': len(checks), 'passed': report['passed'], 'error': failure}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
