"""Read real Qt text and feature-navigation geometry in all four app roles.

The only server is a temporary synthetic HTTP fixture. A registered input and
task are seeded into the test host so the check can inspect forms and consent
layout without uploading a file, interpreting a request, or starting analysis.
No model, external API, real camera, account, or user profile is used.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'readability_workspace_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app_capture_ui_smoke import CaptureFixture
from photo_tasks_fixture import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-readability-workspace-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor('#274f54'))
    image_path = out / 'synthetic-input.jpg'
    assert image.save(str(image_path), 'JPEG')
    fixture = CaptureFixture(image_path.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('readability_workspace_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'isolated-profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks = []

    def wait(predicate, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(40)
        raise AssertionError('readability workspace UI did not become ready')

    def js(source):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source +
            '})()}}catch(error){return {error:error.message}}})())', result.append)
        wait(lambda: bool(result), 5)
        value = json.loads(result[0]) if result[0] else {}
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, ok, **details):
        checks.append(dict(name=name, ok=bool(ok), **details))
        print(name + ': ' + str(bool(ok)), flush=True)
        if not ok:
            raise AssertionError(name)

    def click(selector):
        js('const target=document.querySelector(' + json.dumps(selector) + ');'
           'if(!target)throw Error("missing control: "+' + json.dumps(selector) + ');'
           'target.click();return true')
        QTest.qWait(70)

    def fill(selector, value):
        js('const field=document.querySelector(' + json.dumps(selector) + ');'
           'if(!field)throw Error("missing field: "+' + json.dumps(selector) + ');'
           'field.value=' + json.dumps(value) + ';field.dispatchEvent(new Event("input",{bubbles:true}));return true')
        QTest.qWait(100)

    def route(value, selector):
        js('location.hash=' + json.dumps('#' + value) + ';return true')
        wait(lambda: js('return !!document.querySelector(' + json.dumps(selector) + ')'))
        QTest.qWait(120)

    def metrics(selector):
        return js('const element=document.querySelector(' + json.dumps(selector) + ');'
                  'if(!element)throw Error("missing text: "+' + json.dumps(selector) + ');'
                  'const s=getComputedStyle(element),r=element.getBoundingClientRect();'
                  'return {font:parseFloat(s.fontSize),line:parseFloat(s.lineHeight)/parseFloat(s.fontSize),'
                  'family:s.fontFamily,wordBreak:s.wordBreak,overflowWrap:s.overflowWrap,'
                  'marginTop:parseFloat(s.marginTop),marginBottom:parseFloat(s.marginBottom),'
                  'rect:{left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}}')

    def no_overflow():
        return js('const main=document.querySelector("#main");return {ok:main.scrollWidth<=main.clientWidth+2&&'
                  'document.body.scrollWidth<=document.documentElement.clientWidth+1,'
                  'mainWidth:main.clientWidth,mainScroll:main.scrollWidth,bodyWidth:document.body.scrollWidth,'
                  'viewport:document.documentElement.clientWidth}')

    def requests():
        return sum(row['method'] != 'GET' for row in fixture.requests)

    def navigation_shape():
        return js('const nav=document.querySelector("#navigation"),groups=[...nav.querySelectorAll(".role-nav-group")];'
                  'return {anchors:nav.querySelectorAll("a[data-route]").length,groups:groups.length,'
                  'sidebarAnchors:document.querySelectorAll("#workspace-sidebar a[data-route]").length,'
                  'routes:[...nav.querySelectorAll("a[data-route]")].map(link=>link.dataset.route).sort(),'
                  'settingsGrouped:!!nav.querySelector(".role-nav-group #app-settings-link"),'
                  'orphans:groups.filter(group=>!group.querySelector("a[data-route]")).length,'
                  'oneAnchorEach:groups.every(group=>group.querySelectorAll("a[data-route]").length===1)}')

    def category_geometry():
        return js('const nav=document.querySelector(".feature-categories"),bounds=nav.getBoundingClientRect();'
                  'const boxes=[...nav.querySelectorAll("button")].map(button=>{const r=button.getBoundingClientRect();'
                  'return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}});'
                  'return {direction:getComputedStyle(nav).flexDirection,width:bounds.width,height:bounds.height,'
                  'rows:new Set(boxes.map(box=>Math.round(box.top))).size,boxes,'
                  'contained:boxes.every(box=>box.left>=bounds.left-1&&box.right<=bounds.right+1),'
                  'overlap:boxes.some((a,i)=>boxes.slice(i+1).some(b=>a.left<b.right-1&&a.right>b.left+1&&'
                  'a.top<b.bottom-1&&a.bottom>b.top+1))}')

    draft_text = _KO['text_001']
    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&!!window.EfantasFeatureHub'))
        wait(lambda: json.loads(window.photo_tasks.getState()).get('connection') == 'ready')
        check('shared typography sheet is loaded after the screen styles', js(
            'const sheets=[...document.querySelectorAll("link[rel=stylesheet]")].map(n=>n.getAttribute("href"));'
            'const typography=sheets.findIndex(s=>s.endsWith("typography.css"));return typography>=0&&["desktop.css","photo-tasks.css","composer.css"].every(name=>typography>sheets.findIndex(s=>s.split("?")[0]===name))'))
        baseline_navigation = navigation_shape()
        # Seed valid fixture records directly; actual HTTP writes remain forbidden.
        fixture.input = fixture.data('inputs.register_path')['input']
        fixture.input['name'] = _KO['text_002'] + _KO['text_003'] * 24 + '.jpg'
        fixture.task = fixture.data('tasks.create')['task']
        window.photo_tasks.state.update(input=deepcopy(fixture.input), task=deepcopy(fixture.task),
                                       task_confirmed=False, request_text='', plan=None, run=None)
        window.photo_tasks._emit()
        route('photo-tasks', '#photo-tasks-view')
        wait(lambda: js('return !!document.querySelector("#photo-confirm-task")'))
        click('[data-photo-action="compose-step"][data-value="request"]')
        wait(lambda: js('return document.querySelector("#photo-request-text").getBoundingClientRect().height>0'))
        fill('#photo-request-text', draft_text)

        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return EfantasDesktop.workspace.snapshot().mode===' + json.dumps(role) +
                           '&&document.querySelector("#workspace-switch-overlay").hidden'))
            for size, dimensions in (('normal', (1440, 960)), ('narrow', (760, 680))):
                window.resize(*dimensions)
                QTest.qWait(260)
                route('photo-tasks', '#photo-tasks-view')
                click('[data-photo-action="compose-step"][data-value="request"]')
                prefix = role + ' ' + size
                body = metrics('.photo-tasks > .page-heading p')
                check(prefix + ' paragraph uses readable type and line spacing', body['font'] >= 15 and body['line'] >= 1.7, metrics=body)
                helper = metrics('#photo-request .pt-llm-picker p')
                check(prefix + ' explanations stay readable without splitting Korean words',
                      helper['font'] >= 13 and helper['line'] >= 1.7 and helper['wordBreak'] == 'keep-all', metrics=helper)
                label = metrics('label[for="photo-request-text"]')
                field = metrics('#photo-request-text')
                check(prefix + ' input label has breathing room and input uses UI font',
                      label['font'] >= 14 and label['marginTop'] >= 14 and label['marginBottom'] >= 8
                      and field['font'] >= 15 and field['line'] >= 1.7
                      and field['rect']['top'] - label['rect']['bottom'] >= 7, label=label, field=field)
                # Opening the review stage is an explicit navigation action only.
                click('[data-photo-action="compose-step"][data-value="confirm"]')
                wait(lambda: js('return document.querySelector("#photo-confirm-task").getBoundingClientRect().width>0'))
                checkbox = metrics('#photo-confirm-task')
                statement = metrics('#photo-confirm-task + span')
                check(prefix + ' confirmation checkbox stays beside its statement',
                      14 <= checkbox['rect']['width'] <= 22 and 14 <= checkbox['rect']['height'] <= 22
                      and 6 <= statement['rect']['left'] - checkbox['rect']['right'] <= 24
                      and statement['rect']['width'] > 100, checkbox=checkbox, statement=statement)
                heading = metrics('.photo-tasks > .page-heading h1')
                check(prefix + ' title is visibly distinct and text does not overflow',
                      heading['font'] >= 26 and no_overflow()['ok'], heading=heading, layout=no_overflow())
                window.view.grab().save(str(out / (role + '-' + size + '-analysis.png')))

                click('[data-photo-action="compose-step"][data-value="input"]')
                click('[data-photo-action="input-mode"][data-value="live"]')
                wait(lambda: js('return !!document.querySelector(".ac-panel")'))
                capture_note = metrics('.ac-preview-note')
                capture_footer = metrics('.ac-start-row > span')
                check(prefix + ' capture explanations and footer stay readable',
                      capture_note['font'] >= 13 and capture_note['line'] >= 1.7
                      and capture_footer['font'] >= 13 and capture_footer['line'] >= 1.7,
                      note=capture_note, footer=capture_footer)
                click('.ac-options > summary')
                capture_label = metrics('.ac-fields label')
                check(prefix + ' optional capture labels stay legible',
                      capture_label['font'] >= 14 and capture_label['line'] >= 1.7, metrics=capture_label)
                click('[data-photo-action="input-mode"][data-value="file"]')

                route('features', '.feature-hub')
                check(prefix + ' all feature groups are available in one place', js(
                    'return ["all","connections","analysis","activity","models","tools","device"].every('
                    'id=>!!document.querySelector("[data-feature-category="+id+"]"))&&'
                    'document.querySelectorAll(".feature-group").length===6&&'
                    '[...document.querySelectorAll(".feature-group")].every(group=>group.getBoundingClientRect().height>0)'))
                categories = category_geometry()
                check(prefix + ' category controls form compact rows without overlap',
                      categories['direction'] == 'row' and categories['contained'] and not categories['overlap']
                      and len(categories['boxes']) == 7 and 1 <= categories['rows'] <= (2 if size == 'normal' else 4)
                      and all(box['width'] < categories['width'] * .6 for box in categories['boxes']), metrics=categories)
                feature_body = metrics('.feature-hub .feature-card p')
                check(prefix + ' feature descriptions are legible and fit the pane',
                      feature_body['font'] >= 13 and feature_body['line'] >= 1.7 and no_overflow()['ok'],
                      metrics=feature_body, layout=no_overflow())
                unfiltered_count=js('return document.querySelectorAll(".feature-card").length')
                fill('[data-feature-query]', _KO['text_004'])
                wait(lambda: js(('return document.querySelector("[data-feature-query]").value===' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '')))
                # Search includes aliases/keywords, not only visible card copy.
                filtered=js(('return {count:document.querySelectorAll(".feature-card").length,known:[...document.querySelectorAll(".feature-card")].some(card=>card.textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '))}'))
                check(prefix + ' search narrows the feature list', 0<filtered['count']<unfiltered_count and filtered['known'])
                click('[data-feature-category="models"]')
                check(prefix + ' model category keeps matching destinations', js(
                    'return document.querySelectorAll(".feature-card").length>0&&'
                    'document.querySelector("[data-feature-category=models]").getAttribute("aria-pressed")==="true"'))
                fill('[data-feature-query]', '')
                click('[data-feature-category="all"]')
                check(prefix + ' clearing search restores the catalog', js('return document.querySelectorAll(".feature-card").length===22'))
                navigation = navigation_shape()
                check(prefix + ' repeated renders keep one sidebar group per route',
                      navigation['anchors'] == baseline_navigation['anchors']
                      and navigation['routes'] == baseline_navigation['routes']
                      and len(set(navigation['routes'])) == navigation['anchors']
                      and navigation['groups'] == navigation['anchors'] == navigation['sidebarAnchors']
                      and navigation['settingsGrouped'] and navigation['orphans'] == 0
                      and navigation['oneAnchorEach'], metrics=navigation)
                window.view.grab().save(str(out / (role + '-' + size + '-features.png')))
                click('[data-feature-open="photo-request"]')
                wait(lambda: js('return location.hash==="#photo-tasks"&&document.querySelector("#photo-request")?.open'))
                check(prefix + ' feature link reveals the task section and preserves unsent work', js(
                    'return document.querySelector("#photo-request-text").value===' + json.dumps(draft_text)) and requests() == 0)

            route('task-documents', '#task-documents-view')
            wait(lambda: js('return !!document.querySelector(".td-document pre")'))
            code = metrics('.td-document pre')
            check(role + ' technical source uses a separate readable monospace style',
                  code['font'] >= 13 and code['line'] >= 1.7 and 'monospace' in code['family'], metrics=code)
            check(role + ' technical document fits narrow window', no_overflow()['ok'], layout=no_overflow())
            route('settings', '.app-settings-card')
            help_text = metrics('.settings-switch small')
            check(role + ' settings explanations share the readable baseline',
                  help_text['font'] >= 13 and help_text['line'] >= 1.7 and no_overflow()['ok'], metrics=help_text, layout=no_overflow())
            route('photo-tasks', '#photo-tasks-view')

        # User search text is a literal string; it cannot become a DOM instruction.
        route('features', '.feature-hub')
        fill('[data-feature-query]', '')
        js(('const field=document.querySelector("[data-feature-query]");field.focus();window.readabilityCompositionNode=field;field.dispatchEvent(new CompositionEvent("compositionstart",{bubbles:true,data:' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + '}));field.value=' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ';field.dispatchEvent(new InputEvent("input",{bubbles:true,data:' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ',isComposing:true}));return true'))
        QTest.qWait(120)
        check('Korean IME composition retains the focused search field before commit', js(
            ('return document.querySelector("[data-feature-query]")===readabilityCompositionNode&&document.activeElement===readabilityCompositionNode&&readabilityCompositionNode.value===' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + '')))
        js(('const field=document.querySelector("[data-feature-query]");field.value=' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ';field.dispatchEvent(new CompositionEvent("compositionend",{bubbles:true,data:' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '}));return true'))
        QTest.qWait(160)
        check('Korean IME commit updates search while keeping the draft and focus', js(
            ('return document.querySelector("[data-feature-query]").value===' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '&&document.activeElement===document.querySelector("[data-feature-query]")&&document.querySelectorAll(".feature-card").length>0')))
        fill('[data-feature-query]', '<img src=x onerror=alert(1)>')
        check('feature search renders arbitrary text safely', js(
            'return !document.querySelector(".feature-hub img[src=x]")&&document.querySelectorAll(".feature-card").length===0'))
        fill('[data-feature-query]', '')
        click('[data-feature-open="photo-execute"]')
        wait(lambda: js('return location.hash==="#photo-tasks"&&EfantasActionNotice.snapshot().visible'))
        check('opening a later feature shows its prerequisite and never approves or starts analysis', js(
            ('const state=EfantasDesktop.photoTasks.snapshot();return !state.state.plan&&!state.state.run&&state.draft.confirmed===false&&EfantasActionNotice.snapshot().message.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')')) and requests() == 0)
        # The English help term must remain inside its label cell, even when a
        # two-column plan card is narrower than the overall 1440px window.
        window.resize(1440, 960)
        fixture.plan = fixture.data('plans.ready')['plan']
        window.photo_tasks.state.update(input=deepcopy(fixture.input), task=deepcopy(fixture.task),
                                       plan=deepcopy(fixture.plan), run=None, task_confirmed=True)
        window.photo_tasks._emit()
        js('EfantasLocale.setLanguage("en");return true')
        route('photo-tasks', '#photo-tasks-view')
        click('[data-photo-action="compose-step"][data-value="plan"]')
        wait(lambda: js('return [...document.querySelectorAll("#photo-plan .pt-node dt")].some(e=>e.textContent.includes("Detection threshold"))'))
        threshold = js('const label=[...document.querySelectorAll("#photo-plan .pt-node dt")].find(e=>e.textContent.includes("Detection threshold"));'
                       'const value=label.nextElementSibling,term=label.querySelector(".term-help-word")||label;'
                       'const a=term.getBoundingClientRect(),b=value.getBoundingClientRect();'
                       'return {label:label.textContent,value:value.textContent,labelWidth:a.width,valueWidth:b.width,'
                       'overlap:a.left<b.right-1&&a.right>b.left+1&&a.top<b.bottom-1&&a.bottom>b.top+1,'
                       'within:term.scrollWidth<=label.clientWidth+1}');
        check('English detection threshold label and value do not overlap at 1440px',
              threshold['labelWidth'] > 0 and threshold['valueWidth'] > 0
              and threshold['value'] == '0.5' and not threshold['overlap'] and threshold['within'], metrics=threshold)
        window.view.grab().save(str(out / 'en-plan-threshold-1440.png'))
        check('all reading, searching, filtering and navigation uses GET only', requests() == 0, requests=fixture.requests)
        check('real renderer reports no script errors', not window.page.console_errors, errors=window.page.console_errors)
    except Exception as error:
        checks.append(dict(name='harness', ok=False, error=str(error)))
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        window.close()
        QTest.qWait(120)
        fixture.close()
    report = dict(passed=all(item['ok'] for item in checks), checks=checks, output=str(out),
                  scope='Synthetic records and isolated profiles; no execution or paid APIs.')
    (out / 'readability-workspace-ui.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(dict(passed=report['passed'], checks=len(checks),
                          failures=[item for item in checks if not item['ok']], output=str(out)), ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
