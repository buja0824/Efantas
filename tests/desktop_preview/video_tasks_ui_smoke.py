"""Real Qt/native video regression with isolated synthetic HTTP responses.

Run with the full desktop build environment and no inference/credentials:
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
    timeout 180 python tests/desktop_preview/video_tasks_ui_smoke.py --out /tmp/video-ui
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'video_tasks_ui_smoke.json').read_text(encoding='utf-8'))


from qt_test_isolation import korean_profile
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLineEdit
from shiboken6 import isValid

from photo_tasks_fixture import ROOT
from video_tasks_fixture import VIDEO_BYTES, VideoFixture
from qt_test_isolation import isolate_qt_paths


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-video-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([])
    image = QImage(640, 360, QImage.Format.Format_RGB32)
    image.fill(QColor('#122436'))
    painter = QPainter(image)
    painter.setPen(QColor('#eeeeee'))
    painter.drawText(20, 180, 'SYNTHETIC VIDEO UI / NO INFERENCE')
    painter.end()
    jpeg = out / 'synthetic-evidence.jpg'
    assert image.save(str(jpeg), 'JPEG')
    video = out / 'synthetic-video.webm'
    video.write_bytes(VIDEO_BYTES)
    fixture = VideoFixture(jpeg.read_bytes()).start()
    spec = importlib.util.spec_from_file_location('video_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.show()
    checks, picker_calls = [], []
    selected_file = [video]
    pending_dialogs, picker_errors = set(), []
    picker = QTimer(window)
    picker.setInterval(40)

    def select_fixture_file():
        # File selection now uses the real in-app QFileDialog. Patching the old
        # static API no longer accepts this dialog and leaves its loop waiting.
        for dialog in window.findChildren(QFileDialog):
            if not dialog.isVisible() or dialog in pending_dialogs:
                continue
            pending_dialogs.add(dialog)
            choice = selected_file[0]
            picker_calls.append({'filters': dialog.nameFilters(),
                                 'embedded': not dialog.isWindow(),
                                 'non_native': dialog.testOption(QFileDialog.Option.DontUseNativeDialog)})
            dialog.setDirectory(str(choice.parent))

            def open_file(dialog=dialog, choice=choice):
                if not isValid(dialog) or not dialog.isVisible():
                    return
                try:
                    dialog.selectFile(choice.name)
                    filename = dialog.findChild(QLineEdit, 'fileNameEdit')
                    buttons = dialog.findChild(QDialogButtonBox)
                    if filename is None or buttons is None:
                        raise AssertionError('Inline file picker is missing filename/Open controls')
                    filename.setText(choice.name)
                    button = buttons.button(QDialogButtonBox.StandardButton.Open)
                    if button is None or not button.isEnabled():
                        raise AssertionError('Inline file picker did not enable Open')
                    button.click()
                except Exception as error:
                    picker_errors.append(type(error).__name__ + ': ' + str(error))
                    dialog.reject()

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
            QTest.qWait(35)
        raise AssertionError('UI condition did not become ready')

    def js(source):
        values = []
        wrapped = 'JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())'
        window.page.runJavaScript(wrapped, values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0]) if values[0] else {}
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def state():
        return json.loads(window.photo_tasks.getState())

    def check(name, value, **details):
        checks.append({'name': name, 'ok': bool(value), **details})
        if not value:
            raise AssertionError(name)

    def click(selector):
        if 'data-photo-action="select-run"' in selector:
            route('analysis-results', 'results')
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing control: "+' + json.dumps(selector) + ');if(e.disabled)throw Error("disabled control: "+' + json.dumps(selector) + ');e.click();return true')

    def fill(selector, value):
        js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("missing field");e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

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
            route('activity', 'activity')

    def choose():
        action('choose-input')
        wait(lambda: bool(state().get('input')) and not state().get('busy'))

    def submit(text):
        fill('#photo-request-text', text)
        action('submit-text')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))

    def confirm():
        click('#photo-confirm-task')
        action('confirm-task')
        wait(lambda: not state().get('busy') and (bool(state().get('plan')) or (state().get('readiness') or {}).get('state') == 'unsupported'))

    def reset():
        action('reset')
        wait(lambda: not state().get('task') and not state().get('busy'))

    def detector(value):
        js('const b=[...document.querySelectorAll("[data-photo-action=plan-edit-choice]")].find(e=>{const p=JSON.parse(e.dataset.value);return p.name==="detector"&&p.value===' + json.dumps(value) + '});if(!b||b.disabled)throw Error("missing detector choice");b.click();return true')

    def apply(revision):
        action('plan-edit-apply')
        wait(lambda: (state().get('plan') or {}).get('plan_revision') == revision and not state().get('busy'))

    def screenshot(name, selector):
        js('document.activeElement?.blur();document.querySelector(' + json.dumps(selector) + ')?.scrollIntoView({block:"start"});return true')
        QTest.qWait(100)
        window.view.grab().save(str(out / name))

    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        check('home reads metadata only and starts no video command', not any(r['method'] == 'POST' or r['path'].startswith('/api/v1/') and r['path'] not in ('/api/v1/capabilities', '/api/v1/setup', '/api/v1/runs') for r in fixture.requests))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            check(role + ' exposes the shared photo/video route', js('return !!document.querySelector("[data-route=photo-tasks]")?.getClientRects().length'))
        click('[data-route="photo-tasks"]')
        wait(lambda: js('return !!document.querySelector("[data-photo-action=choose-input]")&&!document.querySelector("[data-photo-action=choose-input]").disabled'))
        check('opening video capable route starts no task or run', not any(r['method'] == 'POST' for r in fixture.requests))
        choose()
        check('QFile multipart uploads exact synthetic video bytes', fixture.uploads == [VIDEO_BYTES])
        offered_filters = ';;'.join(picker_calls[0]['filters'])
        check('embedded picker offers only capability-backed photo/video extensions',
              '*.webm' in offered_filters and '*.mp4' in offered_filters
              and '*.exe' not in offered_filters and picker_calls[0]['non_native']
              and picker_calls[0]['embedded'])
        check('native preserves registered video kind and probe', state()['input']['kind'] == 'video' and state()['input']['probe'] == {'decodable': True, 'width': 640, 'height': 360, 'fps': 30.0, 'frames': 272, 'duration_s': 9.07})
        check('metadata is visible before request interpretation', js('const t=document.querySelector("#photo-input").textContent;return t.includes("9.07")&&t.includes("640")&&t.includes("360")&&t.includes("30")'))
        js('document.querySelector("[data-photo-disclosure=request-form]").open=true;return true')
        fill('#photo-video-target', 'dog')
        action('submit-form')
        wait(lambda: bool(state().get('task')) and not state().get('busy'))
        check('direct video request preserves video input and unique_tracks intent', state()['task']['inputs'] == [{'input_id': fixture.input_id, 'kind': 'video'}] and state()['task']['aggregate']['scope'] == 'unique_tracks' and state()['task']['conditions'] == [])
        check('direct request does not automatically plan or run', fixture.post_count('/api/v1/plans') == 0 and fixture.post_count('/api/v1/runs') == 0)
        confirm()
        check('plan exposes four video processing blocks', [n['block'] for n in state()['plan']['nodes']] == ['source.video', 'track.video', 'aggregate.count', 'output.answer'] and js('return document.querySelectorAll(".pt-node").length===4'))
        check('video block facts show sampling and tracking settings', js(('const t=document.querySelector("#photo-plan").textContent;return [' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',"3000",' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ',' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + '].every(v=>t.includes(v))')))
        check('video plan omits the unused verifier setting', js('return ![...document.querySelectorAll("[data-photo-action=plan-edit-choice]")].some(e=>JSON.parse(e.dataset.value).name==="verifier")'))
        detector('open')
        check('detector switch uses advertised open default score', js('return Number(document.querySelector("#photo-plan-score").value)===0.3'))
        apply(2)
        edited = [r['body'] for r in fixture.requests if r['path'] == '/api/v1/plans' and r['body'].get('plan_id')][-1]
        check('plan edit sends pinned base revision and detector default', edited['expected_base_revision'] == 1 and edited['expected_server_instance_id'] == fixture.server_id and edited['overrides'] == {'detector': 'open', 'score_min': .3})
        check('edited video plan cannot run before explicit reconfirmation', state()['plan_confirmed'] is False and js('const button=document.querySelector("[data-photo-action=start-run]");return button.disabled||button.getAttribute("aria-disabled")==="true"'))
        click('[data-photo-action="start-run"]')
        check('blocked start explains plan approval and sends no execution',
              fixture.post_count('/api/v1/runs') == 0 and state()['plan_confirmed'] is False
              and js('return document.querySelector("#action-notice-message").textContent===EfantasLocale.t("analysis.guard.plan_unconfirmed")'))
        click('#action-notice-action')
        wait(lambda: js('return !!document.querySelector("[data-photo-action=confirm-plan]")'))
        action('confirm-plan')
        wait(lambda: state().get('plan_confirmed'))
        fill('#photo-plan-score', '0.65')
        detector('coco')
        check('explicit score survives switching back to registered detector', js('return Number(document.querySelector("#photo-plan-score").value)===0.65'))
        apply(3)
        check('explicit score reaches new video plan revision', next(n for n in state()['plan']['nodes'] if n['block'] == 'track.video')['params']['score_min'] == .65)
        action('confirm-plan')
        wait(lambda: state().get('plan_confirmed'))
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'succeeded', 25)
        wait(lambda: len(state().get('evidence', [])) == 2)
        check('explicit run starts once at the confirmed revision', fixture.post_count('/api/v1/runs') == 1 and [r['body'] for r in fixture.requests if r['path'] == '/api/v1/runs' and r['method'] == 'POST'][-1]['expected_plan_revision'] == 3)
        route('analysis-results', 'results')
        # The results workspace leads with the server's answer, while the
        # technical count card is optional detail. Verify the visible answer
        # against the bound count and retain the distinct-object limitation.
        check('count is labelled as different tracks rather than actual individuals',
              any(item.get('kind') == 'count' and item.get('scope') == 'unique_tracks'
                  and item.get('value') == 2 for item in state()['run']['result']['data']['items'])
              and js(('const e=document.querySelector("[data-answer-summary]");return e&&e.textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')')),
              answer_dom=js('return {answer:document.querySelector("[data-answer-summary]")?.textContent||null,summary:EfantasDesktop.photoTasks.snapshot().state.run.result.summary,language:EfantasLocale.language()}'))
        check('each representative track exposes exact original time and model score', js(('const c=[...document.querySelectorAll("[data-video-track]")];return c.length===2&&c.every(e=>e.textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + '))')))
        QTest.qWait(300)
        check('video result does not automatically load every evidence JPEG', not any(r['path'].startswith('/api/v1/evidence/') for r in fixture.requests))
        evidence_id = state()['evidence'][0]['evidence_id']
        click('[data-photo-action="load-evidence"][data-value="' + evidence_id + '"]')
        wait(lambda: evidence_id in state()['images'])
        js('document.querySelector(".pt-video-track img")?.scrollIntoView({block:"center"});return true')
        wait(lambda: js('return !!document.querySelector(".pt-video-track img")?.naturalWidth'))
        check('explicit track image loads only its bound evidence', [r['path'] for r in fixture.requests if r['path'].startswith('/api/v1/evidence/')] == ['/api/v1/evidence/' + evidence_id])
        check('video evidence is rendered as a data image through native transport', js('return document.querySelector(".pt-video-track img").src.startsWith("data:image/")'))
        check('unsupported photo improvement controls stay absent for video', js('return !document.querySelector("[data-photo-action^=improvement-]")'))
        screenshot('video-result.png', '.pt-video-tracks')
        window.resize(850, 720)
        QTest.qWait(180)
        check('video blocks and track results fit 850px without horizontal scrolling', js('const m=document.querySelector("#main"),v=document.querySelector("#photo-tasks-view");return m.scrollWidth<=m.clientWidth+1&&v.scrollWidth<=v.clientWidth+1'))
        screenshot('video-narrow.png', '.pt-video-tracks')
        window.resize(1440, 960)
        post_total = sum(r['method'] == 'POST' for r in fixture.requests)
        old_run = fixture.run_id
        reset()
        action('refresh')
        wait(lambda: bool(state().get('runs')))
        click('[data-photo-action="select-run"][data-value="' + old_run + '"]')
        wait(lambda: bool(state().get('task')) and bool(state().get('plan')) and bool(state().get('input')))
        check('history restores video input plan and tracks without POST', state()['input']['kind'] == 'video' and state()['run']['run_id'] == old_run and sum(r['method'] == 'POST' for r in fixture.requests) == post_total)
        check('restored history leaves plan approval revoked', state()['plan_confirmed'] is False)
        reset()
        js('document.querySelector("[data-photo-disclosure=server-path]").open=true;return true')
        fill('#photo-server-path', '/synthetic-server/videos/dog.webm')
        action('input-path')
        wait(lambda: bool(state().get('input')) and not state().get('busy'))
        check('server path registration does not inspect a local filesystem path', state()['input']['origin'] == 'server_path' and [r['body'] for r in fixture.requests if r['path'] == '/api/v1/inputs' and not r['multipart']][-1] == {'path': '/synthetic-server/videos/dog.webm'})
        submit(_KO['text_009'])
        check('natural video interpretation sends registered input without changing kind', [r['body'] for r in fixture.requests if r['path'] == '/api/v1/tasks'][-1]['input_id'] == fixture.input_id and state()['task']['inputs'][0]['kind'] == 'video')
        confirm()
        fixture.finished = False
        action('start-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'running')
        check('video progress reports actual node state without fabricated percent', js(('const e=document.querySelector(".pt-video-progress");return !!e&&!e.textContent.includes("%")&&e.textContent.includes(' + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ')&&e.textContent.includes(' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')')))
        action('cancel-run')
        wait(lambda: (state().get('run') or {}).get('state') == 'cancelling')
        check('stop acknowledgement remains cancelling until server completes it', js(('return document.querySelector("#photo-run").textContent.includes(' + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ')&&document.querySelector("[data-photo-action=cancel-run]").disabled')))
        fixture.cancel_final = True
        window.photo_tasks.refresh()
        wait(lambda: (state().get('run') or {}).get('state') == 'cancelled')
        check('server-confirmed stop becomes cancelled without a new run', fixture.post_count('/api/v1/runs') == 2 and state()['run']['state'] == 'cancelled')
        for case, text, code in [('appearances', _KO['text_013'], 'scope_not_supported'), ('conditions', _KO['text_014'], 'condition_not_supported')]:
            reset()
            fixture.case = case
            choose()
            submit(text)
            confirm()
            check(case + ' remains unsupported with explicit reason', state()['plan'] is None and state()['readiness']['state'] == 'unsupported' and state()['readiness']['reasons'][0]['code'] == code)
            check(case + ' does not silently change scope or remove conditions', state()['task']['aggregate']['scope'] == ('appearances' if case == 'appearances' else 'unique_tracks') and bool(state()['task']['conditions']) == (case == 'conditions') and fixture.post_count('/api/v1/runs') == 2)
        reset()
        fixture.case = 'video'
        large = out / 'synthetic-large.webm'
        with large.open('wb') as stream:
            stream.truncate(512 * 1024 ** 2 + 1)
        selected_file[0] = large
        previous_uploads = len(fixture.uploads)
        action('choose-input')
        wait(lambda: bool(state().get('error')))
        check('over-limit video is rejected before transfer and suggests server path', len(fixture.uploads) == previous_uploads and _KO['text_015'] in state()['error']['message'] and '512' in state()['error']['message'])
        check('no JavaScript renderer error', not window.page.console_errors, errors=window.page.console_errors)
        check('no browser remote request', not window.interceptor.blocked, blocked=window.interceptor.blocked)
        check('all mutation requests stay inside common task API endpoints', all(r['method'] != 'POST' or r['path'] in ('/api/v1/inputs', '/api/v1/tasks', '/api/v1/plans', '/api/v1/runs') or r['path'].endswith('/cancel') for r in fixture.requests))
    except Exception as error:
        failure = state()
        failure.pop('capabilities', None)
        failure['images'] = list(failure.get('images', {}))
        checks.append({'name': 'harness', 'ok': False, 'error': str(error), 'state': failure})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        picker.stop()
        for dialog in window.findChildren(QFileDialog):
            if dialog.isVisible():
                dialog.reject()
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
    result = {'passed': all(c['ok'] for c in checks), 'checks': checks,
              'fixture': 'synthetic video HTTP responses; real Qt/native transport; no decode or inference',
              'output': str(out)}
    (out / 'video-tasks-ui.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'requests.json').write_text(json.dumps(fixture.requests, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': result['passed'], 'checks': len(checks), 'output': str(out),
                      'failures': [c for c in checks if not c['ok']]}, ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
