"""Actual Qt/WebChannel KO/EN analysis journey with a synthetic localhost server.

Only generated images, a temporary profile and a fake fixture token are used.
No inference, camera, production server, API provider or model download is used.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'analysis_locale_ui_smoke.json').read_text(encoding='utf-8'))

from copy import deepcopy
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from photo_tasks_fixture import ROOT
from task_onnx_ui_smoke import CARD, EXPORT_CARD, NOTICE, ONNXFixture


class LocaleFixture(ONNXFixture):
    def dispatch(self, method, target, headers, raw):
        status, value = super().dispatch(method, target, headers, raw)
        if urlsplit(target).path == '/api/v1/models/search' and status == 200:
            value['data']['candidates'][0]['license_notice'] = deepcopy(NOTICE)
        return status, value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-analysis-locale-'))
    out.mkdir(parents=True, exist_ok=True)
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"en"}\n', encoding='utf-8')
    app = QApplication([])
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor('#18384a'))
    source = out / 'synthetic-input.jpg'
    assert image.save(str(source), 'JPEG')
    token = out / 'synthetic-admin.token'
    token.write_text('fixture_locale_token_no_real_credentials', encoding='utf-8')
    token.chmod(0o600)
    fixture = LocaleFixture(source.read_bytes(), source.read_bytes(), token).start()
    spec = importlib.util.spec_from_file_location('analysis_locale_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 960)
    window.show()
    checks = []

    def wait(predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(35)
        raise AssertionError('UI condition did not become ready')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        value = json.loads(values[0]) if values[0] else {}
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e||e.disabled)throw Error("missing/disabled: "+' + json.dumps(selector) + ');e.click();return true')

    def field(selector, value, event='input'):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field: "+' + json.dumps(selector) + ');e.' + ('checked' if isinstance(value, bool) else 'value') + '=' + json.dumps(value) + ';e.dispatchEvent(new Event(' + json.dumps(event) + ',{bubbles:true}));return true')

    def route(name, view):
        js('location.hash=' + json.dumps('#' + name) + ';return true')
        wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisView===' + json.dumps(view)))

    def state():
        return json.loads(window.photo_tasks.getState())

    def settled():
        return not window.photo_tasks.busy and not window.task_extensions.busy

    def mutations():
        return sum(row['method'] == 'POST' for row in fixture.requests) + sum(row['method'] == 'POST' for row in fixture.ext_requests)

    def language(code):
        before = mutations()
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: window.desktop_settings.language == code and js('return EfantasLocale.language()===' + json.dumps(code)))
        QTest.qWait(80)
        check('language ' + code + ' changes presentation without server mutations', mutations() == before)

    def translated(selector, key):
        return js('const e=document.querySelector(' + json.dumps(selector) + ');return !!e&&e.textContent.includes(EfantasLocale.t(' + json.dumps(key) + '))')

    def screenshot(name, keep_scroll=False):
        js('document.activeElement?.blur();' + ('' if keep_scroll else 'document.querySelector("#main").scrollTop=0;') + 'return true')
        QTest.qWait(100)
        assert window.view.grab().save(str(out / name))

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&EfantasAppSettings.snapshot().ready'))
        check('installer English default reaches the first renderer', window.desktop_settings.language == 'en' and js('return EfantasLocale.language()==="en"&&document.documentElement.lang==="en"'))
        route('photo-tasks', 'compose')
        wait(lambda: state()['connection'] == 'ready' and settled())
        check('English input controls appear on first analysis page', js('const e=document.querySelector("[data-photo-action=choose-image],[data-photo-action=choose-input]");return !!e&&e.textContent===EfantasLocale.t(e.dataset.photoAction==="choose-image"?"analysis.input.pick_photo":"analysis.input.pick_files")') and translated('#photo-tasks-view h1', 'analysis.view.compose'))
        check('English connection and footer labels update with the locale', js('return document.querySelector("#connection-label").textContent===EfantasLocale.t("shell.connection.analysis_ready")&&document.querySelector("#footer-status").textContent===EfantasLocale.t("shell.connection.analysis_ready")'))
        check('display-only connection capabilities never render a function into the window title', js('return !document.title.includes("=>")&&!document.title.includes("workflow.connectionLabel")&&document.querySelector(".preview-label").textContent===EfantasWorkflow.connectionLabel(EfantasWorkflow.capabilities(EfantasPlatform))'))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return document.querySelector("#photo-tasks-view")?.dataset.analysisRole===' + json.dumps(role)))
            check('English common composer remains usable for ' + role, js('return document.querySelectorAll(".pt-step-nav button").length===5&&!!document.querySelector("[data-photo-action=choose-image],[data-photo-action=choose-input]")'))
        check('opening role screens performs no server mutations', mutations() == 0)
        window.photo_tasks._upload_input(str(source))
        wait(lambda: bool(state().get('input')) and settled())
        request = _KO['text_001']
        field('#photo-request-text', request)
        click('[data-photo-action=llm-profile][data-value=local]')
        js('const e=document.querySelector("#photo-request-text");e.focus();e.setSelectionRange(3,12);document.querySelector("#photo-request").open=true;return true')
        before = mutations()
        for code in ('ko', 'en'):
            language(code)
            check(code + ' preserves request draft, server LLM choice, role and caret', js('const s=EfantasDesktop.photoTasks.snapshot(),e=document.querySelector("#photo-request-text");return s.draft.requestText===' + json.dumps(request) + '&&s.draft.llmProfile==="local"&&e.value===' + json.dumps(request) + '&&e===document.activeElement&&e.selectionStart===3&&e.selectionEnd===12&&document.querySelector("#photo-tasks-view").dataset.analysisRole==="researcher"&&document.querySelector("#photo-request").open'))
            screenshot('analysis-request-' + code + '.png')
            js('const e=document.querySelector("#photo-request-text");e.focus();e.setSelectionRange(3,12);return true')
        check('draft locale switches do not interpret or plan', fixture.post_count('/api/v1/tasks') == 0 and fixture.post_count('/api/v1/plans') == 0 and mutations() == before)
        click('[data-photo-action=submit-text]')
        wait(lambda: bool(state().get('task')) and settled())
        check('selected server LLM profile is sent only on explicit interpretation', fixture.post_count('/api/v1/tasks') == 1 and next(row for row in fixture.requests if row['method'] == 'POST' and row['path'] == '/api/v1/tasks')['body']['llm'] == 'local')
        interpretation = state()['interpretation']['summary']
        field('#photo-confirm-task', True, 'change')
        for code in ('ko', 'en'):
            language(code)
            check(code + ' keeps interpretation approval and original server summary', js('return document.querySelector("#photo-confirm-task").checked&&EfantasDesktop.photoTasks.snapshot().draft.confirmed&&document.querySelector("#photo-confirm").textContent.includes(' + json.dumps(interpretation) + ')') and fixture.post_count('/api/v1/plans') == 0)
        click('[data-photo-action=confirm-task]')
        wait(lambda: bool(state().get('plan')) and settled())
        plan_id = state()['plan']['plan_id']
        check('plan review does not run analysis', fixture.post_count('/api/v1/plans') == 1 and fixture.post_count('/api/v1/runs') == 0)
        language('ko')
        language('en')
        check('locale changes retain the approved task and exact plan', state()['plan']['plan_id'] == plan_id and state()['task_confirmed'] and translated('[data-photo-action=start-run]', 'analysis.run.start'))
        screenshot('analysis-plan-en.png')
        route('task-models', 'models')
        wait(lambda: settled() and json.loads(window.task_extensions.getState()).get('supported'))
        js('document.querySelector("#task-model-library").open=true;return true')
        field('[data-extension-field=concept]', 'pothole')
        click('[data-extension-action=search-models]')
        wait(lambda: settled() and len(json.loads(window.task_extensions.getState())['candidates']) == 2)
        file_choice = '[data-extension-action=onnx-file]'
        js('const e=[...document.querySelectorAll(' + json.dumps(file_choice) + ')].find(e=>JSON.parse(e.dataset.value)[1]==="large.onnx");e.click();return true')
        field('[data-extension-labels="' + CARD['card_id'] + '"]', 'crack\npothole')
        field('[data-extension-map="' + CARD['card_id'] + '"]', '{"pothole":"pothole"}')
        field('[data-extension-consent="' + CARD['card_id'] + '"]', True, 'change')
        field('[data-extension-notice]', True, 'change')
        js('document.querySelector("#task-server-model").open=true;return true')
        field('[data-extension-field=serverPath]', _KO['text_002'])
        field('[data-extension-field=serverConcept]', 'pothole')
        field('[data-extension-field=serverConsent]', True, 'change')
        # Changing the path legitimately clears earlier notice consent; check it again for this scope.
        field('[data-extension-notice]', True, 'change')
        labels = '[data-extension-labels="' + CARD['card_id'] + '"]'
        js('const e=document.querySelector(' + json.dumps(labels) + ');e.closest("details").open=true;e.focus();e.setSelectionRange(2,8);return true')
        for code in ('ko', 'en'):
            language(code)
            check(code + ' keeps model choices, draft, terms consent, focus and folds', js('const s=EfantasTaskExtensions.snapshot(),e=document.querySelector(' + json.dumps(labels) + ');return s.draft.files.get(' + json.dumps(CARD['card_id']) + ')==="large.onnx"&&e.value==="crack\\npothole"&&e===document.activeElement&&e.selectionStart===2&&e.selectionEnd===8&&e.closest("details").open&&document.querySelector("#task-server-model").open&&document.querySelector("[data-extension-field=serverConsent]").checked&&document.querySelector("[data-extension-notice]").checked&&document.querySelector("[data-extension-consent]").checked&&document.querySelector(".te-notice-original").textContent===' + json.dumps(NOTICE['text']) + ''))
            check(code + ' renders translated model chrome', translated('[data-extension-action=search-models]', 'te.library.search') and translated('[data-extension-action=register-server-model]', 'te.server_file.register'))
        check('model language changes do not register, upload or invalidate analysis plan', not fixture.model_posts and not fixture.server_posts and len(fixture.uploads) == 1 and state()['plan']['plan_id'] == plan_id)
        js('document.querySelector("[data-extension-disclosure=\\"export:hf:fixture/pt-model\\"]").open=true;return true')
        check('model export command remains original text in English', js('return document.querySelector(".te-export-example").textContent===' + json.dumps(EXPORT_CARD['export_hint']['example']) + ''))
        window.resize(850, 760)
        QTest.qWait(120)
        check('English model editors fit the narrow desktop', js('const p=document.querySelector("#task-extensions-panel"),m=document.querySelector("#main");return p.scrollWidth<=p.clientWidth+1&&m.scrollWidth<=m.clientWidth+1'))
        screenshot('models-en-narrow.png')
        window.resize(1440, 960)
        route('photo-tasks', 'compose')
        check('analysis draft and plan survive model page language changes', js('return EfantasDesktop.photoTasks.snapshot().draft.requestText===' + json.dumps(request)) and state()['plan']['plan_id'] == plan_id)
        click('[data-photo-action=start-run]')
        route('activity', 'activity')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', 25)
        check('English execution status uses translated chrome', translated('#photo-run h2', 'analysis.run.current') and fixture.post_count('/api/v1/runs') == 1)
        route('analysis-results', 'results')
        wait(lambda: bool(state().get('images')) and settled())
        summary = state()['run']['result']['summary']
        # The existing display-copy policy changes an em dash to a colon. A locale
        # change must keep that presentation and the actual server summary intact.
        displayed_summary = js('return document.querySelector("[data-answer-summary]").textContent')
        for code in ('en', 'ko'):
            language(code)
            check(code + ' result chrome preserves server summary state, displayed summary and evidence', state()['run']['result']['summary'] == summary and translated('#photo-result h2', 'analysis.view.results') and js('return document.querySelector("[data-answer-summary]").textContent===' + json.dumps(displayed_summary) + '&&document.querySelector(".pt-count strong").textContent==="0"&&[...document.querySelectorAll("#photo-result img")].some(e=>e.src.startsWith("data:image/"))'))
            screenshot('analysis-result-' + code + '.png')
        window.resize(850, 720)
        language('en')
        check('English result fits a narrow desktop', js('const m=document.querySelector("#main"),p=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&p.scrollWidth<=p.clientWidth+1'))
        screenshot('analysis-result-en-narrow.png')
        check('only explicit input task plan and run mutations occurred', mutations() == 4 and not fixture.model_posts and not fixture.server_posts)
        check('language preference is persisted through the native settings bridge', json.loads((profile / 'desktop.json').read_text())['language'] == 'en')
        check('no console errors or browser remote traffic', not window.page.console_errors and not window.interceptor.blocked)
    except BaseException as error:
        try:
            debug = {'state': state(), 'result': js('return {heading:document.querySelector("#photo-result h2")?.textContent,summary:document.querySelector("[data-answer-summary]")?.textContent,count:document.querySelector(".pt-count strong")?.textContent,image_count:document.querySelectorAll("#photo-result img").length,language:EfantasLocale.language()}')}
            (out / 'failure-state.json').write_text(json.dumps(debug, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception:
            pass
        checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        window.exit_approved = True
        window.close()
        QTest.qWait(100)
        fixture.close()
        token.unlink(missing_ok=True)
    report = {'passed': all(row['ok'] for row in checks), 'checks': checks,
              'scope': 'Actual Qt/WebChannel; synthetic HTTP/image; KO/EN core analysis and model UI only. No inference, external API or model download.',
              'server_mutations': mutations(), 'output': str(out)}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'output': str(out)}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
