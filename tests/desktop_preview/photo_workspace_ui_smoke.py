"""Focused analysis views in the real Qt/WebChannel desktop.

Only a temporary synthetic localhost server and a generated test card are used.
No external API, model download, camera capture or identity mutation is performed.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'photo_workspace_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from photo_tasks_fixture import ROOT
from task_extensions_ui_smoke import ExtensionsFixture


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-analysis-views-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    image = QImage(320, 240, QImage.Format.Format_RGB32)
    image.fill(QColor('#315b6a'))
    source = out / 'synthetic-input.jpg'
    assert image.save(str(source), 'JPEG')
    token = out / 'synthetic-admin-token'
    token.write_text('SMOKE_SYNTHETIC_TOKEN_NO_REAL_CREDENTIAL', encoding='utf-8')
    token.chmod(0o600)
    fixture = ExtensionsFixture(source.read_bytes(), source.read_bytes(), token).start()
    spec = importlib.util.spec_from_file_location('analysis_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks = []
    photo_globals=window.photo_tasks.chooseInput.__func__.__globals__
    original_loader=photo_globals['_local_module']
    def fixture_module(name):
        module=original_loader(name)
        if name=='inline_dialogs':
            module.get_open_file_name=lambda *_args,**_kwargs:(str(source),'Images')
        return module
    photo_globals['_local_module']=fixture_module

    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('UI condition did not become ready')

    def js(code):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', result.append)
        wait(lambda: bool(result), 5)
        value = json.loads(result[0]) if result[0] else {}
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, ok):
        checks.append({'name': name, 'ok': bool(ok)})
        if not ok:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing/disabled: "+' + json.dumps(selector) + ');e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    def route(name, view):
        js('location.hash=' + json.dumps('#' + name) + ';return true')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView===' + json.dumps(view)))

    def state():
        return json.loads(window.photo_tasks.getState())

    def screenshot(name, keep_scroll=False):
        js('document.activeElement?.blur();' + ('' if keep_scroll else 'document.querySelector("#main").scrollTop=0;') + 'return true')
        QTest.qWait(100)
        window.view.grab().save(str(out / name))

    def mutations():
        return sum(r['method'] == 'POST' for r in fixture.requests) + sum(r['method'] == 'POST' for r in fixture.ext_requests)

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        route('photo-tasks', 'compose')
        wait(lambda: state()['connection'] == 'ready' and not state()['busy'])
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisRole===' + json.dumps(role)))
            check(role + ' reaches the same common composer', js('return !!document.querySelector("[data-photo-section=input]")&&document.querySelectorAll(".pt-step-nav button").length===5'))
        check('opening all role views performs no POST', mutations() == 0)
        check('desktop step navigation stays compact instead of inheriting the sidebar column', js('return getComputedStyle(document.querySelector(".pt-step-nav")).flexDirection==="row"&&document.querySelector(".pt-step-nav").getBoundingClientRect().height<130'))
        screenshot('analysis-input.png')
        click('[data-photo-action=choose-image]')
        wait(lambda: bool(state().get('input')) and not state()['busy'])
        check('input completion folds the old step and opens the required request', js('return !document.querySelector("#photo-input").open&&document.querySelector("#photo-request").open'))
        fill('#photo-request-text', _KO['text_001'])
        before = mutations()
        for name, view in [('activity', 'activity'), ('analysis-results', 'results'), ('task-models', 'models'), ('identity', 'identity'), ('references', 'references')]:
            route(name, view)
            check(view + ' is a focused page', js('return document.querySelector("#photo-tasks-view").dataset.analysisView===' + json.dumps(view)))
        check('navigation performs no automatic mutation', mutations() == before)
        check('identity and collection remain independently disabled', fixture.identity['enabled'] is False and fixture.identity['collect_enabled'] is False)
        check('reference page keeps collection private in the native window', js('return !!document.querySelector("[data-extension-action=identity-collections]")&&!document.querySelector("[data-extension-action=identity-settings]")&&!document.querySelector("[data-extension-field=concept]")&&!document.querySelector("[data-extension-field=collection-query]")'))
        route('task-models', 'models')
        wait(lambda: json.loads(window.task_extensions.getState()).get('supported') and not window.task_extensions.busy)
        window.task_extensions.refresh()
        wait(lambda: not window.task_extensions.busy)
        check('native extension refresh preserves the current focused models page', js('return document.querySelector("#task-extensions-panel").dataset.extensionView==="models"&&!!document.querySelector("#task-model-library")&&!document.querySelector("#task-identity")&&!document.querySelector("#task-references")'))
        check('model source choices avoid OS popup menus', js('return !document.querySelector("#task-extensions-panel select")&&!!document.querySelector("[data-extension-action=source-choice]")'))
        route('photo-tasks', 'compose')
        check('draft survives five feature pages and native polling', js(('return document.querySelector("#photo-request-text").value===' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + '')))
        fill('#photo-request-text', _KO['text_002'])
        click('[data-photo-action=submit-text]')
        wait(lambda: bool(state().get('task')) and not state()['busy'])
        check('interpretation opens the current review and folds the request', js('return document.querySelector("#photo-confirm").open&&!document.querySelector("#photo-request").open'))
        check('review identifies the missing checkbox consent', js('const e=document.querySelector("[data-photo-action=confirm-task]");return e.disabled||e.getAttribute("aria-disabled")==="true"') and fixture.post_count('/api/v1/plans') == 0)
        js('document.querySelector("[data-photo-action=confirm-task]").click();return true')
        QTest.qWait(80)
        check('clicking an unconfirmed review cannot submit a plan', fixture.post_count('/api/v1/plans')==0 and not state().get('plan'))
        click('#photo-confirm-task')
        click('[data-photo-action=confirm-task]')
        wait(lambda: bool(state().get('plan')) and not state()['busy'])
        check('planning does not execute', fixture.post_count('/api/v1/runs') == 0)
        before = mutations()
        js('EfantasDesktop.photoTasks.revealSection("request");return true')
        wait(lambda: js('return document.querySelector("#photo-request").open'))
        check('backtracking preserves approval and performs no POST', state()['task_confirmed'] and mutations() == before)
        click('[data-role-step=confirmPlan][data-step-route=photo-tasks]')
        wait(lambda: js('return document.querySelector("#photo-plan").open&&document.activeElement?.dataset.photoSection==="plan"'))
        check('sidebar common plan step unfolds and focuses the plan without POST', mutations() == before and state()['task_confirmed'])
        js('EfantasDesktop.photoTasks.revealSection("request");return true')
        wait(lambda: js('return document.activeElement?.dataset.photoSection==="request"'))
        # The lower pane follows required work, independently of the older step
        # inspected in the composer. An approved plan is now ready to execute.
        click('#workflow-progress [data-work-section=run]')
        wait(lambda: js('return document.querySelector("#photo-execute").open&&document.activeElement?.dataset.photoSection==="run"'))
        check('lower current-stage shortcut opens execution confirmation without POST', mutations() == before and state()['task_confirmed'])
        screenshot('analysis-request-focused.png', keep_scroll=True)
        click('[data-photo-action=compose-step][data-value=execute]')
        screenshot('analysis-approved-plan.png')
        click('[data-photo-action=start-run]')
        route('activity', 'activity')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', 25)
        check('activity provides real block status, logs and a stop control', js('return !!document.querySelector("#photo-active-blocks")&&!!document.querySelector("#photo-execution-log")&&!!document.querySelector("[data-photo-action=cancel-run]")&&!document.querySelector("#photo-result")'))
        screenshot('analysis-activity.png')
        route('analysis-results', 'results')
        wait(lambda: bool(state().get('images')))
        check('results retain successful zero and bound native evidence', js('return document.querySelector(".pt-count strong")?.textContent==="0"&&!!document.querySelector("#photo-result")&&[...document.querySelectorAll("#photo-result img")].some(i=>i.src.startsWith("data:image/"))'))
        wait(lambda: any(r['run_id'] == fixture.run_id for r in state().get('runs', [])))
        check('history and result use the same completed run', js('return [...document.querySelectorAll("[data-photo-action=select-run]")].some(e=>e.dataset.value===' + json.dumps(fixture.run_id) + ')') and fixture.post_count('/api/v1/runs') == 1)
        screenshot('analysis-result.png')
        window.resize(850, 720)
        QTest.qWait(120)
        check('focused result fits a narrow desktop without page overflow', js('const m=document.querySelector("#main"),p=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&p.scrollWidth<=p.clientWidth+1'))
        screenshot('analysis-narrow.png')
        window.resize(1440, 960)
        route('photo-tasks', 'compose')
        click('[data-photo-action=reset]')
        wait(lambda: not state().get('task') and not state()['busy'])
        route('analysis-results', 'results')
        wait(lambda: bool(state().get('runs')))
        click('[data-photo-action=select-run][data-value="' + fixture.run_id + '"]')
        wait(lambda: bool(state().get('task')) and bool(state().get('plan')) and bool(state().get('input')))
        check('history restores the input request plan and result without a new run', fixture.post_count('/api/v1/runs') == 1 and state()['run']['state'] == 'succeeded')
        route('photo-tasks', 'compose')
        check('restored composer preserves the selected input and plan ID', state()['input']['input_id'] == fixture.input_id and js('return document.querySelector("#photo-plan").textContent.includes("fixture-photo-plan")'))
        check('no identity, model or collection POST was made', not any(r['method'] == 'POST' for r in fixture.ext_requests))
        check('no JavaScript errors or browser remote traffic', not window.page.console_errors and not window.interceptor.blocked)
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        photo_globals['_local_module'] = original_loader
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
    passed = all(item['ok'] for item in checks)
    report = {'passed': passed, 'checks': checks, 'fixture': 'synthetic local HTTP; actual Qt/WebChannel desktop; no inference', 'output': str(out)}
    (out / 'photo-workspace-ui.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
