"""Actual Qt renderer checks for visible prerequisites without automatic execution.

The disconnected shell and an isolated synthetic photo HTTP fixture use temporary
profiles. No production server, model, credentials or paid API is used. Existing
fixture and smoke files are kept unchanged.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'action_notice_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QLineEdit

from photo_tasks_fixture import PhotoFixture, ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-action-notice-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    spec = importlib.util.spec_from_file_location('action_notice_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    checks, windows = [], []
    window, fixture = None, None

    def wait(predicate, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(40)
        raise AssertionError('action notice UI condition did not become ready')

    def js(source):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source +
            '})()}}catch(error){return {error:error.message}}})())', result.append)
        wait(lambda: bool(result), 5)
        value = json.loads(result[0]) if result[0] else {}
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, value, **details):
        checks.append(dict(name=name, ok=bool(value), **details))
        if not value:
            raise AssertionError(name)

    def click(selector):
        js('const element=document.querySelector(' + json.dumps(selector) + ');'
           'if(!element)throw Error("missing control: "+' + json.dumps(selector) + ');'
           'element.click();return true')
        QTest.qWait(60)

    def show(message, duration=7000):
        js('EfantasActionNotice.show({message:' + json.dumps(message) + ',duration:' +
           str(duration) + ',key:"qt-notice-check"});return true')

    def notice():
        return js('return EfantasActionNotice.snapshot()')

    def open_window(profile, api_url=None):
        nonlocal window
        window = host.PreviewWindow(korean_profile(out / profile), **({'api_url': api_url, 'allow_search': True} if api_url else {'welcome': True}))
        windows.append(window)
        window.compatibility_client.close()
        window.resize(1440, 960)
        window.show()
        wait(lambda: js('return !!window.EfantasDesktop?.ready&&!!window.EfantasActionNotice'))
        window.activateWindow()
        window.view.setFocus()
        QTest.qWait(120)

    def photo_action(name, value=None):
        selector = '[data-photo-action=' + json.dumps(name) + ']'
        if value is not None:
            selector += '[data-value=' + json.dumps(value) + ']'
        click(selector)

    def photo_state():
        return json.loads(window.photo_tasks.getState())

    def post_counts():
        return {path: fixture.post_count(path) for path in ('/api/v1/inputs', '/api/v1/tasks', '/api/v1/plans', '/api/v1/runs')}

    def roles():
        for role in ('beginner', 'general', 'developer', 'researcher'):
            js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');return true')
            wait(lambda: js('return EfantasDesktop.workspace.snapshot().mode===' + json.dumps(role)))
            yield role

    failure = None
    try:
        open_window('disconnected-profile')
        check('disconnected app loads notice module without request permissions',
              js('return !EfantasPlatform.searchControl&&!EfantasPlatform.feedbackApi'))
        js(('window.noticeActions=0;window.noticeClicks=0;const field=document.createElement("input");field.id="notice-smoke-focus";field.style="position:fixed;left:-300px;top:0;width:200px;height:20px";document.body.append(field);field.focus();const button=document.createElement("button");button.id="notice-smoke-blocked";button.textContent="blocked fixture";button.setAttribute("aria-disabled","true");button.dataset.blockedMessage=' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ';button.dataset.blockedTarget="#connections";button.dataset.blockedActionLabel=' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ';button.style="position:fixed;left:-300px;top:30px;width:200px;height:20px";button.addEventListener("click",()=>window.noticeClicks++);document.body.append(button);window.noticeRouteBefore=location.hash;return true'))
        click('#notice-smoke-blocked')
        check('blocked click displays visible alert and exact prerequisite without invoking handler or navigating',
              notice()['visible'] and js(('return document.querySelector("#action-notice").getAttribute("role")==="alert"&&document.querySelector("#action-notice-message").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')&&window.noticeClicks===0&&location.hash===window.noticeRouteBefore')))
        check('popup does not steal keyboard focus', js('return document.activeElement.id==="notice-smoke-focus"'))
        window.view.grab().save(str(out / 'disconnected-prerequisite.png'))
        click('#action-notice-action')
        wait(lambda: js('return location.hash==="#connections"'))
        check('help action navigates only after the user clicks it and never invokes blocked action',
              js('return window.noticeClicks===0&&!EfantasPlatform.searchControl'))
        show(_KO['text_004'])
        check('notice message is rendered as literal text', js('return document.querySelector("#action-notice-message").textContent.includes("<img")&&!document.querySelector("#action-notice-message img")'))
        click('#action-notice-dismiss')
        check('explicit dismiss hides the notice', not notice()['visible'])
        show(_KO['text_005'], 1000)
        QTest.qWait(400)
        check('notice remains long enough to read instead of flashing', notice()['visible'])
        wait(lambda: not notice()['visible'], 5)
        check('readable notice disappears automatically', not notice()['visible'])
        js('location.hash="#home";return true')
        wait(lambda: js('return !!document.querySelector(".welcome-start")'))
        window.activateWindow()
        window.view.setFocus()
        QTest.qWait(150)
        js(('EfantasActionNotice.show({message:' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ',duration:1000,key:"focus-pause",actionLabel:' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ',onAction:()=>window.noticeActions++});document.querySelector("#action-notice-action").focus();return true'))
        focus_before = js('const style=getComputedStyle(document.querySelector("[data-notice-countdown]"));'
                          'return {active:document.activeElement.id,hasFocus:document.hasFocus(),notice:EfantasActionNotice.snapshot(),'
                          'animation:style.animationName,playState:style.animationPlayState}')
        QTest.qWait(1300)
        check('focusing the popup pauses dismissal without executing its action', notice()['visible'] and js('return window.noticeActions===0'),
              before=focus_before, after=js('return {active:document.activeElement.id,hasFocus:document.hasFocus(),notice:EfantasActionNotice.snapshot()}'))
        check('animated countdown pauses with keyboard focus when motion is enabled',
              focus_before['animation'] == 'none' or focus_before['playState'] == 'paused', style=focus_before)
        click('#action-notice-dismiss')
        check('focused notice can still be dismissed', not notice()['visible'])
        window.view.setFocus()
        js('document.querySelector("#notice-smoke-blocked").focus();return true')
        QTest.qWait(60)
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Return)
        QTest.qWait(150)
        check('keyboard activation of blocked control also displays a reason without executing', notice()['visible'] and js('return window.noticeClicks===0'),
              state=js('return {active:document.activeElement.id,hasFocus:document.hasFocus(),clicks:window.noticeClicks,notice:EfantasActionNotice.snapshot()}'))
        click('#action-notice-dismiss')
        js('document.activeElement?.blur();return true')
        show(_KO['text_006'], 1000)
        point = js('const rect=document.querySelector("#action-notice").getBoundingClientRect();return {x:rect.x+rect.width/2,y:rect.y+rect.height/2}')
        QTest.mouseMove(window.view, QPoint(round(point['x']), round(point['y'])))
        QTest.qWait(1300)
        check('hovering over the notice pauses dismissal', notice()['visible'])
        QTest.mouseMove(window.view, QPoint(5, 5))
        wait(lambda: not notice()['visible'], 5)
        check('dismissal resumes after the mouse leaves the notice', not notice()['visible'])
        js(('window.noticeFormSubmits=0;const form=document.createElement("form");form.id="notice-required-form";form.style="position:fixed;left:-400px;top:80px;width:250px;height:90px";form.innerHTML=' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ';form.addEventListener("submit",event=>{event.preventDefault();window.noticeFormSubmits++});document.body.append(form);form.requestSubmit();return true'))
        wait(lambda: notice()['visible'])
        check('multiple required fields produce one first-missing-field notice and no form submission',
              _KO['text_009'] in notice()['message'] and _KO['text_010'] not in notice()['message'] and js('return window.noticeFormSubmits===0'))
        click('#action-notice-action')
        check('required-field help only focuses the first missing input',
              js('return document.activeElement.id==="notice-required-first"&&window.noticeFormSubmits===0'))
        js(('EfantasActionNotice.show({message:' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ',onAction:()=>window.noticeActions++});document.querySelector("#action-notice-action").focus();return true'))
        QTest.keyClick(window.view.focusProxy() or window.view, Qt.Key.Key_Escape)
        QTest.qWait(80)
        check('Escape closes a focused popup and restores the original field without invoking an action',
              not notice()['visible'] and js('return document.activeElement.id==="notice-required-first"&&window.noticeActions===0&&window.noticeFormSubmits===0'))
        window.close()

        image = QImage(640, 480, QImage.Format.Format_RGB32)
        image.fill(QColor('#14232d'))
        input_file = out / 'synthetic-photo.jpg'
        assert image.save(str(input_file), 'JPEG')
        fixture = PhotoFixture(input_file.read_bytes()).start()
        open_window('photo-profile', fixture.origin)
        wait(lambda: photo_state().get('supported') is True)
        js('location.hash="#photo-tasks";return true')
        wait(lambda: js('return !!document.querySelector("#photo-tasks-view")'))
        for role in roles():
            before = post_counts()
            photo_action('compose-step', 'request')
            check(role + ' sees exact missing input and does not skip an earlier step',
                  notice()['visible'] and _KO['text_011'] in notice()['message'] and before == post_counts()
                  and js('return document.querySelector("[data-photo-action=compose-step][data-value=request]").getAttribute("aria-disabled")==="true"'))
            window.view.grab().save(str(out / (role + '-missing-input.png')))
            click('#action-notice-dismiss')
        def select_file(attempt=0):
            dialogs = [entry['dialog'] for entry in window.inline_host.entries if isinstance(entry.get('dialog'), QFileDialog)]
            if dialogs:
                dialog = dialogs[-1]
                dialog.setDirectory(str(input_file.parent))
                editor = dialog.findChild(QLineEdit, 'fileNameEdit')
                if editor is None:
                    dialog.reject()
                    return
                # The embedded picker can ignore selectFile after reparenting.
                # Enter the selected file and click Open like an actual user.
                editor.setText(str(input_file))
                button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Open)
                QTimer.singleShot(300, button.click)
                QTimer.singleShot(3000, lambda: dialog.reject() if any(entry.get('dialog') is dialog for entry in window.inline_host.entries) else None)
            elif attempt < 40:
                QTimer.singleShot(50, lambda: select_file(attempt + 1))
        QTimer.singleShot(50, select_file)
        photo_action('choose-image')
        wait(lambda: bool(photo_state().get('input')) and not photo_state().get('busy'))
        photo_action('compose-step', 'request')
        before = post_counts()
        photo_action('submit-text')
        check('missing request is visible and never sent to interpretation', notice()['visible'] and _KO['text_012'] in notice()['message'] and post_counts() == before)
        click('#action-notice-action')
        check('request help focuses the missing field without submission',
              js('return document.activeElement.id==="photo-request-text"') and post_counts() == before)
        js(('const input=document.querySelector("#photo-request-text");input.value=' + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + ';input.dispatchEvent(new Event("input",{bubbles:true}));return true'))
        photo_action('submit-text')
        wait(lambda: bool(photo_state().get('task')) and not photo_state().get('busy'))
        check('explicit valid request sends exactly one interpretation and no plan or run',
              fixture.post_count('/api/v1/tasks') == 1 and fixture.post_count('/api/v1/plans') == 0 and fixture.post_count('/api/v1/runs') == 0)
        for role in roles():
            before = post_counts()
            photo_action('confirm-task')
            check(role + ' sees unchecked confirmation reason with no plan POST',
                  notice()['visible'] and _KO['text_014'] in notice()['message'] and post_counts() == before)
            click('#action-notice-dismiss')
        click('#photo-confirm-task')
        photo_action('confirm-task')
        wait(lambda: bool(photo_state().get('plan')) and not photo_state().get('busy'))
        check('explicit confirmation prepares a plan and never auto starts analysis',
              fixture.post_count('/api/v1/plans') == 1 and fixture.post_count('/api/v1/runs') == 0)
        # Initial confirmTask approves its newly generated plan. Revoke only the
        # isolated client ledger to represent a plan requiring renewed approval.
        window.photo_tasks._approval = None
        window.photo_tasks._emit()
        wait(lambda: photo_state().get('plan_confirmed') is False)
        for role in roles():
            before = post_counts()
            photo_action('compose-step', 'execute')
            check(role + ' exposes the unapproved plan as blocked before clicking',
                  js('return document.querySelector("[data-photo-action=start-run]").getAttribute("aria-disabled")==="true"'))
            photo_action('start-run')
            check(role + ' sees required plan approval and cannot start analysis',
                  notice()['visible'] and _KO['text_015'] in notice()['message'] and post_counts() == before)
            if role == 'beginner':
                window.view.grab().save(str(out / 'beginner-missing-plan-approval.png'))
            click('#action-notice-dismiss')
        window.photo_tasks.allow_search = False
        window.photo_tasks._emit()
        wait(lambda: not photo_state().get('can_write'))
        for role in roles():
            before = post_counts()
            photo_action('start-run')
            check(role + ' sees read-only restriction without acquiring request permissions',
                  notice()['visible'] and _KO['text_016'] in notice()['message'] and post_counts() == before and not photo_state()['can_write'])
            click('#action-notice-dismiss')
        check('all blocked actions leave run POST count at zero', fixture.post_count('/api/v1/runs') == 0)
        check('both real renderer windows report no JavaScript errors', all(not value.page.console_errors for value in windows))
    except Exception as error:
        failure = str(error)
        checks.append(dict(name='harness', ok=False, error=failure))
    finally:
        for value in windows:
            value.close()
        if fixture:
            fixture.close()
        report = dict(passed=failure is None and all(row['ok'] for row in checks), checks=checks,
                      scope='isolated profiles and synthetic HTTP fixture; no production model or paid API',
                      posts=post_counts() if fixture else {}, paid_calls=0)
        (out / 'checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps(dict(passed=report['passed'], checks=len(checks),
            failures=[row for row in checks if not row['ok']], output=str(out)), ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
