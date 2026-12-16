"""Full Qt app + native transport smoke against an isolated synthetic HTTP server.

Run (no model, GPU inference, credentials or production server):
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
    timeout 150 python tests/desktop_preview/photo_tasks_ui_smoke.py --out /tmp/photo-tasks-ui
Requires the complete app PySide6 distribution, including QtMultimedia.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'photo_tasks_ui_smoke.json').read_text(encoding='utf-8'))


from qt_test_isolation import korean_profile
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLineEdit
from shiboken6 import isValid

from photo_tasks_fixture import PhotoFixture, ROOT
from qt_test_isolation import isolate_qt_paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-photo-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    previous_environment = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(out / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(out / 'isolated-backend-home' / 'extra_detectors.json')
    app = QApplication([])
    image = QImage(640, 640, QImage.Format.Format_RGB32)
    image.fill(QColor('#112233'))
    painter = QPainter(image)
    painter.setPen(QColor('#eeeeee'))
    painter.drawText(30, 320, 'SYNTHETIC UI FIXTURE / NO INFERENCE')
    painter.end()
    input_file = out / 'fixture-photo.jpg'
    assert image.save(str(input_file), 'JPEG')
    fixture = PhotoFixture(input_file.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('photo_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    # Hardware probing is unrelated; the actual API shell/source picker still load.
    window.compatibility_client.close()
    window.show()
    checks = []
    selected_dialogs = []
    pending_dialogs = set()
    picker_errors = []
    picker = QTimer(window)
    picker.setInterval(40)
    def select_fixture_file():
        # Drive the real in-workspace QFileDialog. Patching its static API
        # bypasses the new inline picker and leaves its event loop blocked.
        for dialog in window.findChildren(QFileDialog):
            if dialog.isVisible() and dialog.windowTitle() == _KO['text_001'] and dialog not in pending_dialogs:
                pending_dialogs.add(dialog)
                selected_dialogs.append({'title': dialog.windowTitle(), 'embedded': not dialog.isWindow()})
                dialog.setDirectory(str(input_file.parent))
                def open_file(dialog=dialog):
                    if not isValid(dialog) or not dialog.isVisible():
                        return
                    dialog.selectFile(input_file.name)
                    dialog.findChild(QLineEdit, 'fileNameEdit').setText(input_file.name)
                    button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Open)
                    if not button or not button.isEnabled():
                        picker_errors.append('Inline file picker did not enable Open')
                        dialog.reject()
                        return
                    button.click()
                QTimer.singleShot(120, open_file)
    picker.timeout.connect(select_fixture_file)
    picker.start()

    def wait(predicate, seconds=15):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if picker_errors:
                raise AssertionError(picker_errors[0])
            if predicate():
                return
            QTest.qWait(40)
        raise AssertionError('UI condition did not become ready')

    def js(source):
        values = []
        wrapped = 'JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())'
        window.page.runJavaScript(wrapped, values.append)
        wait(lambda: bool(values), seconds=5)
        result = json.loads(values[0]) if values[0] else {}
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value, *, fatal=True, **details):
        checks.append({'name': name, 'ok': bool(value), **details})
        if not value and fatal:
            raise AssertionError(name)

    def click(selector):
        if 'data-photo-action="select-run"' in selector:
            route('analysis-results', 'results')
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing control: "+' + json.dumps(selector) + ');if(e.disabled)throw Error("disabled control: "+' + json.dumps(selector) + ');e.click();return true')

    def is_blocked(selector):
        # Guarded actions remain focusable so the app can explain the missing
        # prerequisite; ordinary unavailable choices still use native disabled.
        return js('const e=document.querySelector(' + json.dumps(selector) + ');'
                  'return !!e&&(e.disabled||e.getAttribute("aria-disabled")==="true");')

    def try_blocked(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing guarded action");if(!e.disabled)e.click();return true')
        QTest.qWait(70)

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def state():
        return json.loads(window.photo_tasks.getState())

    def route(name, view):
        js('location.hash=' + json.dumps('#' + name) + ';return true')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView===' + json.dumps(view)))

    def action(name):
        if name in ('reset', 'choose-image', 'choose-input'):
            route('photo-tasks', 'compose')
        if name == 'cancel-run':
            route('activity', 'activity')
        click('[data-photo-action="' + name + '"]')
        if name == 'start-run':
            route('analysis-results', 'results')

    def screenshot(name, selector):
        js('document.activeElement?.blur();const e=document.querySelector(' + json.dumps(selector) + ');if(e)e.scrollIntoView({block:"start"});return true')
        QTest.qWait(100)
        window.view.grab().save(str(out / name))

    def above_fold(selector):
        return js('const e=document.querySelector(' + json.dumps(selector) + '),m=document.querySelector("#main");'
                  'if(!e||!m)return {visible:false};const r=e.getBoundingClientRect(),b=m.getBoundingClientRect();'
                  'return {visible:r.width>0&&r.height>0&&r.top>=b.top&&r.bottom<=b.bottom,top:r.top,bottom:r.bottom,mainBottom:b.bottom};')

    def reachable(selector):
        js('const m=document.querySelector("#main"),e=document.querySelector(' + json.dumps(selector) + ');'
           'if(!m||!e)throw Error("missing scrollable input action");e.scrollIntoView({block:"center"});return true')
        QTest.qWait(80)
        return js('const m=document.querySelector("#main"),e=document.querySelector(' + json.dumps(selector) + '),'
                  'r=e.getBoundingClientRect(),b=m.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;'
                  'return {visible:r.width>0&&r.height>0&&r.top>=b.top&&r.bottom<=b.bottom,'
                  'uncovered:e.contains(document.elementFromPoint(x,y)),scrollTop:m.scrollTop,'
                  'scrollHeight:m.scrollHeight,clientHeight:m.clientHeight};')

    def choose():
        action('choose-image')
        wait(lambda: bool(state().get('input')) and not state().get('busy'))

    def submit(text):
        fill('#photo-request-text', text)
        action('submit-text')
        wait(lambda: not state().get('busy'))

    def reset():
        action('reset')
        wait(lambda: not state().get('task') and not state().get('busy'))

    def confirm():
        click('#photo-confirm-task')
        action('confirm-task')
        wait(lambda: bool(state().get('plan')) and not state().get('busy'))

    def profile(value):
        click('[data-photo-action="llm-profile"][data-value="' + value + '"]')

    def attribute_choice(index, kind, value):
        js('const row=document.querySelectorAll("[data-photo-attribute-row]")[' + str(index) + '];'
           'if(!row)throw Error("missing attribute row");'
           'const button=[...row.querySelectorAll("[data-photo-action]")].find(e=>e.dataset.photoAction===' + json.dumps(kind) + '&&JSON.parse(e.dataset.value).value===' + json.dumps(value) + ');'
           'if(!button)throw Error("missing advertised attribute choice");button.closest("details")?.setAttribute("open","");button.click();return true')

    def attributes_form(conditions):
        js('document.querySelector("[data-photo-disclosure=request-form]").open=true;return true')
        click('[data-photo-action="form-kind"][data-value="attributes"]')
        for index, (attribute, value) in enumerate(conditions):
            if js('return document.querySelectorAll("[data-photo-attribute-row]").length') <= index:
                action('attribute-add')
            attribute_choice(index, 'attribute-name', attribute)
            attribute_choice(index, 'attribute-value', value)
        action('submit-form')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        check('full app starts in API mode', js('return EfantasDesktop.mode==="api"'))
        check('home reads only capabilities, setup and recent run metadata without a mutation', not any(r['method'] == 'POST' or r['path'].startswith('/api/v1/') and r['path'] not in ('/api/v1/capabilities', '/api/v1/setup', '/api/v1/runs') for r in fixture.requests))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            check(role + ' can find photo analysis', js('return !!document.querySelector("[data-route=photo-tasks]")?.getClientRects().length'))
        js('EfantasDesktop.workspace.select("general");return true')
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return !!document.querySelector("#photo-tasks-view")&&!document.querySelector("[data-photo-action=choose-image]")?.disabled'))
        check('opening the route does not create or start anything', not any(r['method'] == 'POST' for r in fixture.requests))
        check('composer omits the duplicate shell substep strip', js('return !document.querySelector("#main .role-substeps")'))
        input_layouts = [('general', 1440, 960), ('general', 1280, 800)] + [
            (role, 1280, 720) for role in ('beginner', 'general', 'developer', 'researcher')]
        for role, width, height in input_layouts:
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisRole===' + json.dumps(role)))
            window.resize(width, height)
            QTest.qWait(120)
            js('document.querySelector("#main").scrollTop=0;return true')
            QTest.qWait(80)
            placement = above_fold('[data-photo-action="choose-image"], [data-photo-action="choose-input"]')
            access = reachable('[data-photo-action="choose-image"], [data-photo-action="choose-input"]')
            # Record a layout regression as a real failed check while still
            # exercising the remaining actions when scrolling can reach it.
            # The suite's final exit status stays failed until this is fixed.
            window.view.grab().save(str(out / f'photo-input-{role}-{width}x{height}.png'))
            check(f'{role} input picker visible without scrolling at {width}x{height}', placement['visible'], fatal=False, placement=placement, after_scroll=access)
            check(f'{role} input picker is reachable and uncovered at {width}x{height}', access['visible'] and access['uncovered'], access=access)
            live_choice = '[data-photo-action="input-mode"][data-value="live"]'
            if js('return !!document.querySelector(' + json.dumps(live_choice) + ')'):
                source_choice = reachable(live_choice)
                check(f'advertised live-source choice is reachable by scrolling at {width}x{height}', source_choice['visible'] and source_choice['uncovered'], access=source_choice)
            else:
                check('unadvertised live session choice is omitted', js('return !EfantasDesktop.photoTasks.snapshot().state.capabilities?.sessions'))
        js('EfantasDesktop.workspace.select("general");return true')
        window.resize(1440, 960)
        choose()
        check('profile options use server interpretation capability and show its model', js('return document.querySelectorAll("[data-photo-action=llm-profile]").length===3&&document.querySelector("#photo-request").textContent.includes("fixture-local-model.gguf")'))
        fixture.interpretation_capability['available']['local'] = False
        window.photo_tasks.refreshCapabilities()
        wait(lambda: js('return document.querySelector("[data-photo-action=llm-profile][data-value=local]")?.disabled'))
        check('unavailable local interpretation links to preparation and stays disabled', js('return [...document.querySelectorAll("#photo-request [data-photo-action=open-preparation]")].some(e=>{try{const v=JSON.parse(e.dataset.value);return v.route==="settings"&&v.item==="llm"}catch(_){return false}})&&document.querySelector("[data-photo-action=llm-profile][data-value=local]").disabled'))
        fixture.interpretation_capability['available']['local'] = True
        window.photo_tasks.refreshCapabilities()
        wait(lambda: js('return document.querySelector("[data-photo-action=llm-profile][data-value=local]")?.disabled===false'))
        check('capability refresh re-enables prepared local interpretation without a task or plan POST', fixture.post_count('/api/v1/tasks') == 0 and fixture.post_count('/api/v1/plans') == 0)
        check('native picker uploads the exact selected image via multipart', fixture.uploads == [input_file.read_bytes()])
        check('file is selected inside the app instead of a detached native window', len(selected_dialogs) == 1 and selected_dialogs[0]['embedded'])
        profile('external')
        submit(_KO['text_002'])
        check('request text reaches the interpretation endpoint with selected input', fixture.requests[-1].get('body', {}).get('text') == _KO['text_002'] or any(r['body'].get('text') == _KO['text_002'] and r['body'].get('input_id') == fixture.input_id for r in fixture.requests))
        check('interpreted task is presented for confirmation', bool(state().get('task')) and js(('return document.querySelector("#photo-tasks-view").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
        check('external profile is explicitly sent with the natural request', any(r['body'].get('text') == _KO['text_002'] and r['body'].get('llm') == 'external' for r in fixture.requests))
        # The folded request section can contain another, hidden copy of this
        # term. Exercise the visible label and the current curated definition.
        wait(lambda: js(('return !![...document.querySelectorAll("#photo-tasks-view .term-help-word")].find(e=>e.dataset.term===' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '&&e.getClientRects().length>0)')))
        check('visible LLM term opens its current meaning and effect with F1 and closes with Escape', js(('''
            const word=[...document.querySelectorAll('#photo-tasks-view .term-help-word')]
              .find(e=>e.dataset.term===''' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '''&&e.getClientRects().length>0);
            word.scrollIntoView({block:'center'});word.focus();
            word.dispatchEvent(new KeyboardEvent('keydown',{key:'F1',bubbles:true}));
            const bubble=document.querySelector('#term-help-tooltip');
            const expected=['meaning','effect'].map(part=>EfantasLocale.t('help.terms.interpretation_mode.'+part));
            const actual=[...bubble.querySelectorAll('p')].map(e=>e.textContent);
            const opened=!bubble.hidden&&bubble.matches(':popover-open')
              &&word.getAttribute('aria-describedby')===bubble.id
              &&JSON.stringify(actual)===JSON.stringify(expected);
            word.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
            return opened&&bubble.hidden&&!bubble.matches(':popover-open')&&!word.hasAttribute('aria-describedby');
        ''')))
        check('interpretation cannot implicitly plan or run', fixture.post_count('/api/v1/plans') == 0 and fixture.post_count('/api/v1/runs') == 0)
        check('plan action requires the user confirmation checkbox', is_blocked('[data-photo-action="confirm-task"]'))
        try_blocked('[data-photo-action="confirm-task"]')
        check('unconfirmed plan action sends no plan or run', fixture.post_count('/api/v1/plans') == 0 and fixture.post_count('/api/v1/runs') == 0)
        screenshot('photo-interpretation.png', '#photo-confirm')
        confirm()
        check('confirmed task obtains a five-block plan', len(state()['plan']['nodes']) == 5)
        check('plan preparation does not implicitly execute', fixture.post_count('/api/v1/runs') == 0)
        check('plan keeps readiness and unknown quality separate', state()['plan']['readiness']['state'] == 'ready' and state()['plan']['quality']['confirmed'] is False)
        wait(lambda: js('return !!document.querySelector("#photo-plan [data-quality-notice]")'))
        click('[data-photo-action="compose-step"][data-value="plan"]')
        wait(lambda: js('return !!document.querySelector("#photo-plan [data-quality-notice]")?.getClientRects().length'))
        check('short accuracy caution is visible before folded measurement details', js('const p=document.querySelector("#photo-plan [data-quality-notice]");return !!p&&p.getClientRects().length>0&&!p.closest("details:not([open])")&&!document.querySelector("#photo-plan [data-photo-disclosure=plan-quality]").open'))
        screenshot('photo-plan.png', '#photo-plan')
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', seconds=25)
        wait(lambda: bool(state().get('images')), seconds=15)
        check('explicit start creates exactly one run', fixture.post_count('/api/v1/runs') == 1)
        check('zero result is complete success', state()['run']['result']['complete'] is True and state()['run']['result']['data']['items'][0]['value'] == 0)
        wait(lambda: js('return !!document.querySelector(".pt-primary-evidence img")?.naturalWidth'))
        check('answer precedes history and optional related routes stay folded', js('const r=document.querySelector("#photo-result"),e=document.querySelector("#main .feature-context"),h=document.querySelector("#photo-history");return !!r&&!!e&&!!h&&(r.compareDocumentPosition(h)&Node.DOCUMENT_POSITION_FOLLOWING)!==0&&e.tagName==="DETAILS"&&!e.open&&!!e.querySelector("[data-feature-open=page-results]")&&!!e.querySelector("[data-feature-open=photo-input]")'))
        for width, height in ((1440, 960), (1280, 800), (1280, 720)):
            window.resize(width, height)
            QTest.qWait(120)
            js('document.querySelector("#main").scrollTop=0;return true')
            QTest.qWait(80)
            answer = above_fold('[data-answer-summary]')
            check(f'answer is visible before folded history at {width}x{height}', answer['visible'] and js('return !document.querySelector("#photo-history").open'), answer=answer)
            picture = reachable('.pt-primary-evidence img')
            check(f'evidence is reachable and uncovered at {width}x{height}', picture['visible'] and picture['uncovered'], picture=picture)
            window.view.grab().save(str(out / f'photo-answer-{width}x{height}.png'))
        window.resize(1440, 960)
        # The in-app viewer enlarges the evidence image: it mirrors the page picture, follows a swap,
        # empties when the page stops showing it, never calls the server, and closes back to its button.
        requests_before = len(fixture.requests)
        js('document.querySelector(".pt-primary-evidence [data-image-viewer-open]").scrollIntoView({block:"center"});return true')
        QTest.qWait(80)
        click('.pt-primary-evidence [data-image-viewer-open]')
        wait(lambda: js('const d=document.querySelector("#image-viewer");return !!d&&d.open&&d.querySelector(".iv-image").naturalWidth>0'), seconds=5)
        QTest.qWait(120)
        viewer = js('const d=document.querySelector("#image-viewer"),i=d.querySelector(".iv-image"),s=document.querySelector(".pt-primary-evidence img"),b=i.getBoundingClientRect();'
                    'return {same:i.getAttribute("src")===s.getAttribute("src"),focus:document.activeElement===d.querySelector(".iv-stage"),modal:d.matches(":modal"),'
                    'width:b.width,page:s.getBoundingClientRect().width,title:d.querySelector(".iv-title").textContent===s.closest("[data-viewer-key]").dataset.viewerCaption,zoom:d.querySelector(".iv-zoom").textContent}')
        check('evidence opens in the modal in-app viewer, focused and larger than on the page', viewer['same'] and viewer['focus'] and viewer['modal'] and viewer['title'] and viewer['width'] > viewer['page'], viewer=viewer)
        window.view.grab().save(str(out / 'image-viewer.png'))
        proxy = window.view.focusProxy() or window.view
        QTest.keyClicks(proxy, '+')
        QTest.qWait(80)
        zoomed = js('const i=document.querySelector("#image-viewer .iv-image");return {width:i.getBoundingClientRect().width,fit:document.querySelector("#image-viewer [data-iv-action=fit]").getAttribute("aria-pressed")}')
        QTest.keyClicks(proxy, '0')
        QTest.qWait(80)
        refit = js('return document.querySelector("#image-viewer .iv-image").getBoundingClientRect().width')
        check('viewer zoom keys enlarge and fit again', zoomed['width'] > viewer['width'] * 1.2 and zoomed['fit'] == 'false' and abs(refit - viewer['width']) < 2, zoomed=zoomed, refit=refit)
        js('const s=document.querySelector(".pt-primary-evidence img");window.__viewerSource=s.getAttribute("src");'
           's.setAttribute("src","data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==");return true')
        wait(lambda: js('return document.querySelector("#image-viewer .iv-image").getAttribute("src").startsWith("data:image/png;")'), seconds=3)
        js('const s=document.querySelector(".pt-primary-evidence img");s.setAttribute("src",window.__viewerSource);s.hidden=true;return true')
        wait(lambda: js('const d=document.querySelector("#image-viewer"),i=d.querySelector(".iv-image");return i.hidden&&!i.hasAttribute("src")&&!d.querySelector(".iv-empty").hidden'), seconds=3)
        js('document.querySelector(".pt-primary-evidence img").hidden=false;return true')
        wait(lambda: js('const i=document.querySelector("#image-viewer .iv-image");return !i.hidden&&i.getAttribute("src")===window.__viewerSource'), seconds=3)
        check('viewer follows the page picture and never keeps one the page stopped showing', True)
        QTest.keyClick(proxy, Qt.Key.Key_Escape)
        wait(lambda: js('return !document.querySelector("#image-viewer")'), seconds=3)
        check('Esc closes the viewer and focus returns to its button', js('return document.activeElement?.matches(".pt-primary-evidence [data-image-viewer-open]")===true'))
        check('the viewer fetched nothing: no evidence or image request while it was open', not any('/evidence/' in str(r.get('path', '')) or 'image' in str(r.get('path', '')) for r in fixture.requests[requests_before:]), requests=fixture.requests[requests_before:])
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView==="compose"'))
        wait(lambda: above_fold('[data-answer-summary]')['visible'], seconds=5)
        check('completed composer displays answer before preparation stages without a new request', above_fold('[data-answer-summary]')['visible'] and js('return EfantasDesktop.photoTasks.currentStage()==="execute"&&!!document.querySelector("#photo-answer")') and fixture.post_count('/api/v1/runs') == 1)
        retained_scroll = js('const m=document.querySelector("#main");m.scrollTop=Math.min(120,m.scrollHeight-m.clientHeight);EfantasDesktop.photoTasks.accept(EfantasDesktop.photoTasks.snapshot().state);return m.scrollTop')
        QTest.qWait(120)
        check('same-view result polls preserve the user reading position', js('return document.querySelector("#main").scrollTop') == retained_scroll)
        click('#photo-answer a[href="#analysis-results"]')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView==="results"'))
        js('if(document.querySelector("#workflow-toggle")?.getAttribute("aria-expanded")==="false")document.querySelector("#workflow-toggle").click();return true')
        wait(lambda: js(('return document.querySelector("[data-photo-summary] #work-guidance-title")?.textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')')))
        check('bottom guidance shows photo success instead of legacy connection requirements', js(('const e=document.querySelector("[data-photo-summary]");return !!e&&e.textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + '+EfantasDesktop.photoTasks.snapshot().state.run.run_id)&&!e.textContent.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')')))
        check('top control bar follows the photo analysis state', js(('const e=document.querySelector(".lifecycle-bar");return e?.getAttribute("aria-label")===' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + '&&e.textContent.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ')&&!e.textContent.includes(' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')&&e.querySelector("[data-lifecycle=stop]").disabled')))
        check('footer shows connection without repeating the next action', js(('return document.querySelector("#footer-status").textContent===' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + '')))
        check('connection label follows the photo API instead of legacy endpoints', js(('return document.querySelector("#connection-label").textContent===' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + '')))
        check('structured event details remain readable in the terminal', js('return !document.querySelector("[data-photo-summary]").textContent.includes("[object Object]")'))
        check('event cursor and evidence are read through the native bridge', bool(state().get('events')) and any(r['path'].startswith('/api/v1/evidence/') for r in fixture.requests))
        wait(lambda: js('return !!document.querySelector("#photo-tasks-view img")'))
        js('document.querySelector("#photo-tasks-view img").scrollIntoView({block:"center"});return true')
        wait(lambda: js('return [...document.querySelectorAll("#photo-tasks-view img")].some(i=>i.naturalWidth>0)'))
        check('evidence image is rendered without browser network access', js('return [...document.querySelectorAll("#photo-tasks-view img")].some(i=>i.src.startsWith("data:image/")&&i.naturalWidth>0)'))
        screenshot('photo-zero-result.png', '.pt-count')
        window.resize(850, 720)
        QTest.qWait(180)
        check('photo workflow fits 850px without horizontal page scrolling', js('const m=document.querySelector("#main"),v=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&v.scrollWidth<=v.clientWidth+1'))
        screenshot('photo-narrow.png', '.pt-count')
        window.resize(1440, 960)

        reset()
        action('refresh')
        wait(lambda: bool(state().get('runs')))
        click('[data-photo-action="select-run"][data-value="' + fixture.run_id + '"]')
        wait(lambda: bool(state().get('task')) and bool(state().get('plan')) and bool(state().get('input')))
        check('history selection restores task plan and result without another run', state()['run']['state'] == 'succeeded' and fixture.post_count('/api/v1/runs') == 1)
        route('photo-tasks', 'compose')
        check('restored completed run stays at its final stage without renewed execution consent', js('return EfantasDesktop.photoTasks.currentStage()==="execute"') and is_blocked('[data-photo-action="start-run"]') and fixture.post_count('/api/v1/runs') == 1)
        try_blocked('[data-photo-action="start-run"]')
        check('restored result cannot execute again through its guarded button', fixture.post_count('/api/v1/runs') == 1)
        reset()
        fixture.case = 'clarify'
        choose()
        profile('local')
        submit(_KO['text_013'])
        check('ambiguous request shows clarification without a task', bool(state().get('clarification')) and state().get('task') is None)
        check('clarification does not create a plan or run', fixture.post_count('/api/v1/plans') == 1 and fixture.post_count('/api/v1/runs') == 1)
        fixture.case = 'people'
        fill('#photo-clarification-reply', _KO['text_014'])
        action('clarification-submit')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        latest_request = [r['body'] for r in fixture.requests if 'text' in r['body']][-1]
        check('clarification keeps the original request and separate reply', latest_request['text'] == _KO['text_013'] and latest_request.get('reply') == _KO['text_014'] and latest_request.get('input_id') == fixture.input_id)
        check('clarification keeps the chosen local interpretation profile', [r['body'] for r in fixture.requests if 'text' in r['body']][-1].get('llm') == 'local')
        check('clarification still waits for fresh confirmation', fixture.post_count('/api/v1/plans') == 1)
        reset()
        fixture.case = 'quota'
        choose()
        submit(_KO['text_015'])
        check('quota exhaustion is displayed as nonretryable', (state().get('error') or {}).get('code') == 'llm_quota_exhausted' and state()['error'].get('retryable') is False)
        check('quota exhaustion does not send another command automatically', fixture.post_count('/api/v1/plans') == 1 and fixture.post_count('/api/v1/runs') == 1)

        reset()
        fixture.case = 'fallback'
        choose()
        profile('auto')
        submit(_KO['text_002'])
        check('auto profile reaches the server', [r['body'] for r in fixture.requests if 'text' in r['body']][-1].get('llm') == 'auto')
        check('local fallback remains explained and model/reason details are available before confirmation', js(('const e=document.querySelector("#photo-confirm");return e.textContent.includes("fixture-local-model")&&e.textContent.includes("llm_quota_exhausted")&&e.textContent.includes(' + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + ')')))
        check('external-to-local fallback does not start a plan or run', fixture.post_count('/api/v1/plans') == 1 and fixture.post_count('/api/v1/runs') == 1)

        reset()
        fixture.case = 'people'
        choose()
        profile('auto')
        started, release = fixture.hold_next_task_reply()
        fill('#photo-request-text', _KO['text_017'])
        action('submit-text')
        wait(lambda: started.is_set() and state().get('busy'))
        profile('local')
        check('LLM selection can change while an older request is pending', js('const s=EfantasDesktop.photoTasks.snapshot();return s.state.busy&&s.draft.llmProfile==="local"'))
        release.set()
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        check('late interpretation retains its original auto profile', state()['request_llm'] == 'auto' and state()['interpretation']['profile'] == 'auto')
        check('pending-request edit remains dirty after the old reply arrives', js('const s=EfantasDesktop.photoTasks.snapshot();return s.draft.llmProfile==="local"&&s.draft.changed===true'))
        click('#photo-confirm-task')
        check('old reply cannot be confirmed using a newer draft selection', is_blocked('[data-photo-action="confirm-task"]') and fixture.post_count('/api/v1/plans') == 1)
        try_blocked('[data-photo-action="confirm-task"]')
        check('guarded stale interpretation sends no new plan', fixture.post_count('/api/v1/plans') == 1)
        action('submit-text')
        wait(lambda: state().get('request_llm') == 'local' and bool(state().get('task')) and not state().get('busy'))
        check('explicit resubmission records local selection and clears stale draft warning', state()['interpretation']['profile'] == 'local' and js('return EfantasDesktop.photoTasks.snapshot().draft.changed===false'))

        reset()
        fixture.case = 'plate'
        choose()
        js('document.querySelector("[data-photo-disclosure=request-form]").open=true;return true')
        click('[data-photo-action="form-kind"][data-value="plate"]')
        fill('#photo-plate-text', '7')
        action('submit-form')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        check('plate fallback preserves parent role and contains condition', state()['task']['action'] == 'find' and state()['task']['conditions'][0]['value'] == '7' and state()['task']['conditions'][0]['operator'] == 'contains' and any(r.get('parent_role_id') for r in state()['task']['roles']))
        confirm()
        check('plate analysis displays all eight planned blocks', len(state()['plan']['nodes']) == 8 and js('return document.querySelectorAll(".pt-node").length===8'))
        previous_plan = state()['plan']['plan_id']
        previous_task = state()['task']['task_id']
        previous_task_posts = fixture.post_count('/api/v1/tasks')
        previous_run_posts = fixture.post_count('/api/v1/runs')
        fill('#photo-plate-text', '7' * 129)
        action('submit-form')
        wait(lambda: (state().get('error') or {}).get('code') == 'form_invalid' and not state().get('busy'))
        check('native rejection leaves the old plan but sends no new task', state()['plan']['plan_id'] == previous_plan and fixture.post_count('/api/v1/tasks') == previous_task_posts)
        check('rejected changed form cannot reactivate the previously approved plan', js('return EfantasDesktop.photoTasks.snapshot().draft.changed===true') and is_blocked('[data-photo-action="start-run"]') and fixture.post_count('/api/v1/runs') == previous_run_posts)
        try_blocked('[data-photo-action="start-run"]')
        check('invalid changed form sends no run through the guarded action', fixture.post_count('/api/v1/runs') == previous_run_posts)
        fill('#photo-plate-text', '7')
        action('submit-form')
        wait(lambda: bool(state().get('task')) and state()['task']['task_id'] != previous_task and not state().get('busy'))
        confirm()
        check('corrected form needs a new explicit plan confirmation', state()['plan']['plan_id'] != previous_plan and js('return EfantasDesktop.photoTasks.snapshot().draft.changed===false'))
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', seconds=25)
        check('unreadable plate predicates stay unknown instead of false', js(('return [...document.querySelectorAll(".pt-object-results .pt-badge")].filter(e=>e.textContent===' + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + ').length===4')))
        check('plate reasons remain visible', js('const t=document.querySelector(".pt-object-results").textContent;return t.includes("plate_not_found")&&t.includes("ocr_low_confidence")'))
        screenshot('photo-plate-unknown.png', '.pt-object-results')

        reset()
        fixture.case = 'attributes'
        choose()
        attributes_form([('headwear.type', 'hat'), ('outerwear.type', 'jacket')])
        attribute_task = state()['task']
        check('attribute form keeps both conditions on the same person with strict all', len(attribute_task['conditions']) == 2 and len({c['role_id'] for c in attribute_task['conditions']}) == 1 and attribute_task['match']['semantics'] == 'strict' and attribute_task['match']['expr']['op'] == 'all')
        check('attribute form preserves advertised values without broadening', [c['value'] for c in attribute_task['conditions']] == ['hat', 'jacket'])
        confirm()
        check('plan shows measured reliability states instead of promising accuracy', js(('const e=document.querySelector("#photo-plan");return e.textContent.includes("unreliable")&&e.textContent.includes("unmeasured")&&e.textContent.includes(' + _ko_json.dumps(_KO['text_019'], ensure_ascii=False) + ')')))
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', seconds=25)
        wait(lambda: js('return document.querySelectorAll("[data-photo-attribute]").length===6'))
        check('attributes stay attached to their exact input frame and object', js('return [...document.querySelectorAll("[data-photo-attribute]")].every(e=>{const ref=JSON.parse(e.dataset.objectRef),letter=ref[2].slice(-1);return ref[0]==="fixture-photo-input"&&ref[1]===0&&e.textContent.includes("fixture-"+letter+"-")&&!["A","B","C"].filter(l=>l!==letter).some(l=>e.textContent.includes("fixture-"+l+"-"));})'))
        check('conditions from different people do not become one matching person', js(('const badges=[...document.querySelectorAll(".pt-object-results > article")].map(e=>e.querySelector(".pt-badge")?.textContent);return badges.length===3&&badges.filter(s=>s===' + _ko_json.dumps(_KO['text_020'], ensure_ascii=False) + ').length===2&&badges.filter(s=>s===' + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + ').length===1&&!badges.includes(' + _ko_json.dumps(_KO['text_021'], ensure_ascii=False) + ')')))
        check('a false attribute keeps its unmeasured warning', js(('const e=[...document.querySelectorAll("[data-photo-attribute]")].find(e=>JSON.parse(e.dataset.objectRef)[2]==="fixture-person-A"&&e.textContent.includes("unmeasured"));return !!e&&e.textContent.includes(' + _ko_json.dumps(_KO['text_020'], ensure_ascii=False) + ')')))
        check('an unreliable attribute remains unknown', js(('const e=[...document.querySelectorAll("[data-photo-attribute]")].find(e=>e.textContent.includes("attribute_unreliable"));return !!e&&e.textContent.includes(' + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + ')')))
        check('attribute score and measured precision have term helpers', js(('const terms=[...document.querySelectorAll("#photo-tasks-view .term-help-word")].map(e=>e.dataset.term);return terms.includes(' + _ko_json.dumps(_KO['text_022'], ensure_ascii=False) + ')&&terms.includes(' + _ko_json.dumps(_KO['text_023'], ensure_ascii=False) + ')')))
        wait(lambda: bool(state().get('images')))
        wait(lambda: js('return !!document.querySelector("#photo-tasks-view img")'))
        js('document.querySelector("#photo-tasks-view img").scrollIntoView({block:"center"});return true')
        wait(lambda: js('return [...document.querySelectorAll("#photo-tasks-view img")].some(i=>i.naturalWidth>0)'))
        screenshot('photo-attributes.png', '.pt-object-results')
        window.resize(850, 720)
        QTest.qWait(100)
        check('attribute results fit a narrow window', js('const m=document.querySelector("#main"),v=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&v.scrollWidth<=v.clientWidth+1'))
        screenshot('photo-attributes-narrow.png', '.pt-object-results')
        window.resize(1440, 960)

        reset()
        fixture.case = 'attributes_measured'
        choose()
        attributes_form([('gender', 'woman'), ('top.color', 'black')])
        confirm()
        check('measured plan still does not confirm this photo accuracy', state()['plan']['quality']['basis'] == 'measured' and state()['plan']['quality']['confirmed'] is False and js(('const e=document.querySelector("#photo-plan");return e.textContent.includes(' + _ko_json.dumps(_KO['text_019'], ensure_ascii=False) + ')&&!!e.querySelector(".pt-quality-metrics")')))
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', seconds=25)
        check('measured result retains its scope and unconfirmed status', state()['run']['quality']['confirmed'] is False and js(('const e=document.querySelector("#photo-result");return e.textContent.includes(' + _ko_json.dumps(_KO['text_019'], ensure_ascii=False) + ')&&!!e.querySelector(".pt-quality-metrics")')))

        reset()
        fixture.case = 'vehicle_form'
        choose()
        js('document.querySelector("[data-photo-disclosure=request-form]").open=true;return true')
        click('[data-photo-action="form-kind"][data-value="attributes"]')
        click('[data-photo-action="attribute-target"][data-value="vehicle"]')
        if not js('return document.querySelectorAll("[data-photo-attribute-row]").length'):
            action('attribute-add')
        attribute_choice(0, 'attribute-name', 'color')
        attribute_choice(0, 'attribute-value', 'white')
        attribute_choice(0, 'attribute-operator', 'not_equals')
        check('vehicle picker excludes person-only and unadvertised choices', js('const row=document.querySelector("[data-photo-attribute-row]");return ![...row.querySelectorAll("[data-photo-action=attribute-name]")].some(e=>JSON.parse(e.dataset.value).value==="headwear.type")&&![...row.querySelectorAll("[data-photo-action=attribute-value]")].some(e=>JSON.parse(e.dataset.value).value==="beanie")'))
        action('submit-form')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        check('vehicle form sends exact advertised color and negation', state()['task']['roles'][0]['concept'] in ('vehicle', _KO['text_024']) and state()['task']['conditions'][0]['attribute'] == 'color' and state()['task']['conditions'][0]['operator'] == 'not_equals' and state()['task']['conditions'][0]['value'] == 'white')

        reset()
        fixture.finished = False
        fixture.case = 'people'
        choose()
        submit(_KO['text_014'])
        confirm()
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'running', seconds=15)
        action('cancel-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'cancelling')
        check('cancel acknowledgement is not displayed as completed cancellation', js(('return document.querySelector("#photo-run").textContent.includes(' + _ko_json.dumps(_KO['text_025'], ensure_ascii=False) + ')')) and is_blocked('[data-photo-action="cancel-run"]'))
        check('cancel request is bound to the advertised server instance', [r['body'] for r in fixture.requests if r['path'].endswith('/cancel')][-1]['expected_server_instance_id'] == fixture.server_id)
        check('no JavaScript renderer errors', not window.page.console_errors, errors=window.page.console_errors)
        check('no browser remote requests', not window.interceptor.blocked, blocked=window.interceptor.blocked)
        check('only v1 task POST endpoints were used', all(r['method'] != 'POST' or r['path'] in ('/api/v1/inputs', '/api/v1/tasks', '/api/v1/plans', '/api/v1/runs') or r['path'] == '/api/v1/runs/' + fixture.run_id + '/cancel' for r in fixture.requests))
    except Exception as error:
        failure_state = state()
        failure_state.pop('capabilities', None)
        failure_state['images'] = list(failure_state.get('images', {}))
        checks.append({'name': 'harness', 'ok': False, 'error': str(error), 'state': failure_state})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        picker.stop()
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
        for key, previous in previous_environment.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous
    result = {'passed': all(c['ok'] for c in checks), 'checks': checks,
              'fixture': 'synthetic HTTP responses; real app/native transport; no inference', 'output': str(out)}
    (out / 'photo-tasks-ui.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'requests.json').write_text(json.dumps(fixture.requests, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
