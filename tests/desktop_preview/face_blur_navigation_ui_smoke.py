"""Real Qt discovery of face-blur settings using synthetic localhost reads only."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'face_blur_navigation_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QWidget
from qt_test_isolation import isolate_qt_paths
from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    isolate_qt_paths(args.out / 'qt-isolation')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    fixture = SetupFixture(b'').start()
    spec = importlib.util.spec_from_file_location('navigation_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=fixture.origin, allow_search=True)
    window.compatibility_client.close()
    window.resize(1440, 900)
    window.show()
    checks, error = [], None

    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Face-blur navigation condition timed out')

    def js(source):
        replies = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', replies.append)
        wait(lambda: bool(replies), 6)
        packet = json.loads(replies[0] or '{}')
        if packet.get('error'):
            raise AssertionError(packet['error'])
        return packet.get('value')

    def check(name, condition):
        checks.append({'name': name, 'ok': bool(condition)})
        if not condition:
            raise AssertionError(name)

    def click(selector):
        point = js('const e=document.querySelector(' + json.dumps(selector) + ');if(!e)throw Error("Missing control");e.scrollIntoView({block:"nearest",inline:"nearest",behavior:"instant"});const r=e.getBoundingClientRect();if(r.width<=0||r.height<=0)throw Error("Hidden control");return {x:r.x+r.width/2,y:r.y+r.height/2}')
        zoom = window.view.zoomFactor()
        QTest.mouseClick(window.view.focusProxy() or window.view, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(round(point['x'] * zoom), round(point['y'] * zoom)))
        QTest.qWait(80)

    def search_settings(query):
        js('const e=document.querySelector("#settings-query");e.value=' + json.dumps(query) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')

    presented = []
    host_type = type(window.inline_host)
    actual_present = host_type.present

    def tracked_present(owner, dialog):
        presented.append(dialog.objectName() or dialog.metaObject().className())
        return actual_present(owner, dialog)

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&EfantasWorkbenchShell.snapshot().ready'))
        # Inline forms are children, not top-level dialogs. Instrument both the
        # actual host entry and inspect all child forms; prove detection with a real
        # embedded form before checking the navigation-only routes.
        host_type.present = tracked_present
        probe_window = QMainWindow()
        probe_host = host_type(probe_window, QWidget())
        probe_window.setCentralWidget(probe_host)
        probe_window.show()
        sentinel = QDialog(probe_window)
        sentinel.setObjectName('navigation-probe-sentinel')
        probe_host.present(sentinel)
        wait(lambda: sentinel.isVisible())
        check('dialog probe detects a real inline form presentation',
              presented == ['navigation-probe-sentinel'] and sentinel in [entry['dialog'] for entry in probe_host.entries])
        sentinel.reject()
        wait(lambda: not probe_host.entries)
        probe_host.shutdown()
        probe_window.close()
        QTest.qWait(100)
        presented.clear()
        js('location.hash="settings";return true')
        wait(lambda: js('return !!document.querySelector("[data-key=face-blur-settings]")'))
        check('opening settings first initializes the extension card handler',
              js('return document.querySelector("[data-key=face-blur-settings]").__efantasFaceBlurBound===true'))
        check('unsupported server keeps the native-settings button disabled',
              js('return document.querySelector("[data-key=face-blur-settings] [data-extension-action=face-blur-settings]").disabled'))
        for language in ('ko', 'en'):
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            terms = (_KO['text_001'], _KO['text_002'], _KO['text_003'], _KO['text_004'], _KO['text_005'], _KO['text_006'],
                     _KO['text_007'], _KO['text_008'], _KO['text_009'], 'faces', 'anonymization', 'pixelated', 'mask faces',
                     'maskfaces', 'de-identify', 'original', _KO['text_010'], _KO['text_011'], _KO['text_012'],
                     _KO['text_013'], _KO['text_014'], _KO['text_015'], _KO['text_016'], _KO['text_017'],
                     'blurred', 'anonymized', 'masking', 'de-identification')
            for term in terms:
                search_settings(term)
                check(language + ' settings finds ' + term,
                      js('return !document.querySelector("[data-key=face-blur-settings]").hidden'))
            search_settings('unrelated_synthetic_query')
            check(language + ' unrelated settings query hides the face-blur card',
                  js('return document.querySelector("[data-key=face-blur-settings]").hidden'))
            for term in terms:
                js('EfantasWorkbenchShell.executeCommand("find");return true')
                wait(lambda: js('return !!document.querySelector("#workbench-command[open]")'))
                js('const e=document.querySelector("#workbench-command input");e.value=' + json.dumps(term) + ';e.dispatchEvent(new Event("input",{bubbles:true}));return true')
                check(language + ' command palette finds ' + term,
                      js('return !!document.querySelector("#workbench-command [data-shell-feature=face-blur-settings]")'))
            click('#workbench-command [data-shell-feature=face-blur-settings]')
            wait(lambda: js('return !document.querySelector("#workbench-command[open]")&&location.hash==="#settings"&&!document.querySelector("[data-key=face-blur-settings]").hidden'))
            check(language + ' selected command clears the previous settings filter',
                  js('return document.querySelector("#settings-query").value===""'))
            click('[data-workbench-menu=models]')
            menu_selector = '.ide-app-menu [data-menu-command="feature:face-blur-settings"]'
            wait(lambda: js('return !!document.querySelector(' + json.dumps(menu_selector) + ')'))
            click(menu_selector)
            check(language + ' models menu reaches the same settings card',
                  js('return location.hash==="#settings"&&!document.querySelector("[data-key=face-blur-settings]").hidden'))
        original_part = _KO['text_018']
        concept = _KO['text_019']
        literal_value = ' A—B–C <script> & '
        task = {'roles': [{'role_id': 'plate', 'concept': concept}],
                'conditions': [{'condition_id': 'p', 'role_id': 'plate', 'kind': 'text',
                                'operator': 'contains', 'value': literal_value}],
                'match': {'semantics': 'strict', 'expr': {'op': 'condition', 'condition_id': 'p'}}}
        interpretation = {'unexpressed': [original_part], 'unexpressed_hints': [
            {'kind': 'maybe_in_text_condition', 'condition_id': 'p', 'role_id': 'plate',
             'concept': concept, 'operator': 'contains', 'value': literal_value, 'task_sha256': 'a' * 64}]}
        js('const p=document.createElement("div");p.id="smoke-hints";p.hidden=true;'
           'p.innerHTML=EfantasPhotoTasks.renderUnexpressedHints(' + json.dumps(task) + ','
           + json.dumps(interpretation) + ',' + json.dumps('a' * 64) + ');document.body.append(p);return true')
        QTest.qWait(60)  # Let the real display-copy MutationObserver process it.
        check('hint request text remains exact after the live DOM copy helpers',
              js('return document.querySelector("#smoke-hints span[data-preserve-text]").textContent===' + json.dumps(original_part)))
        check('hint target and quoted value preserve both dash characters and whitespace',
              js('const v=[...document.querySelectorAll("#smoke-hints dd[data-preserve-text]")].map(e=>e.textContent);'
                 'return v[0]===' + json.dumps(concept) + '&&v[2]===' + json.dumps(json.dumps(literal_value, ensure_ascii=False))))
        check('HTML-looking hint data never becomes an image, script or formatting node',
              js('return !document.querySelector("#smoke-hints img,#smoke-hints script,#smoke-hints b")'))
        js('const p=document.querySelector("#smoke-hints");p.innerHTML=EfantasPhotoTasks.renderError({code:"face_safe_unavailable",message:"Synthetic 409",details:{reason:"models_missing"}});return true')
        check('409 image guidance follows native settings eligibility and gives a blocker',
              js('const p=document.querySelector("#smoke-hints");return p.querySelector("[data-photo-action=face-blur-settings]").disabled&&!!p.querySelector(".pt-face-blur-blocker[role=status]")'))
        js('document.querySelector("#smoke-hints").remove();return true')
        check('discovery does not submit any privacy or model mutation',
              not any(row.get('method') == 'POST' for row in fixture.requests))
        check('discovery does not open a native consent or settings dialog',
              presented == [] and not window.inline_host.entries
              and not any(dialog.isVisible() for dialog in window.findChildren(QDialog)))
        window.view.grab().save(str(args.out / 'settings.png'))
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        checks.append({'name': 'harness', 'ok': False, 'error': error})
        window.view.grab().save(str(args.out / 'failure.png'))
    finally:
        host_type.present = actual_present
        window.close()
        QTest.qWait(100)
        fixture.close()
    report = {'passed': error is None and all(row['ok'] for row in checks), 'checks': checks,
              'error': error, 'post_count': sum(row.get('method') == 'POST' for row in fixture.requests),
              'inline_presentations': presented,
              'scope': 'Disposable Qt profile and synthetic localhost reads; no cloud, models, camera, settings write or consent.'}
    (args.out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'error': error, 'out': str(args.out)}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
