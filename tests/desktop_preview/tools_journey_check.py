"""Opt-in real GUI audit of read-only server tools and private app libraries.

The live server is queried, never changed. Test model files and notebook data
live under --out/profile. No API key, camera frame, or live result body is saved
in the report. Small placeholder model files test shelf checks, not inference.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'tools_journey_check.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QComboBox, QDialogButtonBox,
                               QFileDialog, QInputDialog, QLabel, QLineEdit, QPushButton, QTabWidget)

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('tools_host', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', default='http://127.0.0.1:8790')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--quick-only', action='store_true', help='One explicitly approved external question, public input only')
    parser.add_argument('--improvement-only', action='store_true', help='One approved separate VLM improvement for at most six public-image crops')
    parser.add_argument('--public-run', help='Existing run backed by a public, non-camera input')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    checks, dialogs, downloads = [], [], []
    paid_requests = 0
    window = host.PreviewWindow(korean_profile(args.out / 'profile'), api_url=args.origin, allow_search=args.quick_only or args.improvement_only)
    window.compatibility_client.close()
    window.resize(1500, 1000)
    loaded = []
    window.view.loadFinished.connect(loaded.append)
    window.show()

    def wait(predicate, label, seconds=25):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(30)
        raise TimeoutError(label)

    def js(code, page=None):
        values = []
        (page or window.page).runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 'JavaScript callback', 7)
        packet = json.loads(values[0] or '{}')
        if packet.get('error'):
            raise ValueError(packet['error'])
        return packet.get('value')

    def report(name, ok, **extra):
        row = {'name': name, 'status': 'passed' if ok else 'failed', **extra}
        checks.append(row)
        (args.out / 'partial.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2))
        print(json.dumps(row, ensure_ascii=False), flush=True)

    def require(name, ok, **extra):
        report(name, ok, **extra)
        if not ok:
            raise AssertionError(name)

    def click(selector, page=None, view=None):
        page, view = page or window.page, view or window.view
        literal = json.dumps(selector)
        js('const e=document.querySelector(' + literal + ');if(!e)throw Error("missing control: ' + selector.replace('"', '') + '");e.scrollIntoView({block:"center"});return true', page)
        QTest.qWait(100)
        p = js('const e=document.querySelector(' + literal + ');const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2,w:r.width,h:r.height,disabled:!!e.disabled}', page)
        if p['disabled'] or not p['w'] or not p['h']:
            raise ValueError('unavailable control: ' + selector)
        target = view.focusProxy() or view
        zoom = view.zoomFactor()
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(round(p['x'] * zoom), round(p['y'] * zoom)))
        QTest.qWait(120)

    def route(name):
        # Expand the user's navigation groups, then follow its real link.
        if name != 'settings' and js('return document.querySelector("#navigation [data-route=' + name + ']").hidden'):
            click('#workspace-more')
            QTest.qWait(200)
        js('for(const e of document.querySelectorAll("#navigation details"))e.open=true;return true')
        selector = '#app-settings-link' if name == 'settings' else '#navigation [data-route="' + name + '"]'
        click(selector)
        wait(lambda: js('return location.hash===' + json.dumps('#' + name) + '&&!!document.querySelector("#main h1")'), name + ' route')

    def fill(selector, value):
        click(selector)
        # Paste-equivalent input dispatch keeps real app draft/change handlers.
        js('const e=document.querySelector(' + json.dumps(selector) + ');e.value=' + json.dumps(value) + ';e.dispatchEvent(new Event("input",{bubbles:true}));e.dispatchEvent(new Event("change",{bubbles:true}));return true')
        QTest.qWait(100)

    def native_click(button):
        if not button or not button.isEnabled():
            raise ValueError('unavailable native control')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        QTest.qWait(100)

    dialog_queue, handled, prepared = [], set(), set()
    last_native_debug = [0]

    def answer_dialog():
        if not dialog_queue or not window.inline_host.entries:
            return
        dialog = window.inline_host.entries[-1]['dialog']
        if time.monotonic() - last_native_debug[0] > 5:
            last_native_debug[0] = time.monotonic()
            print(json.dumps({'phase': 'native-picker-status', 'type': type(dialog).__name__, 'queue': dialog_queue[0]['type'], 'handled': dialog in handled}), flush=True)
        if dialog in handled:
            return
        action = dialog_queue[0]
        if action['type'] == 'file' and isinstance(dialog, QFileDialog):
            target = action['path']
            if dialog not in prepared:
                prepared.add(dialog)
                dialog.setDirectory(str(target.parent))
                if action.get('all_files'):
                    dialog.selectNameFilter(dialog.nameFilters()[-1])
                dialog.selectFile(str(target))
                filename = dialog.findChild(QLineEdit, 'fileNameEdit')
                if filename:
                    filename.setText(target.name)
                print(json.dumps({'phase': 'native-file-picker', 'save': bool(action.get('save'))}), flush=True)
            buttons = dialog.findChild(QDialogButtonBox)
            button = buttons.button(QDialogButtonBox.StandardButton.Save if action.get('save') else QDialogButtonBox.StandardButton.Open)
            if button is None:
                button = next((item for item in buttons.buttons() if buttons.buttonRole(item) == QDialogButtonBox.ButtonRole.AcceptRole), None)
            name_field = dialog.findChild(QLineEdit, 'fileNameEdit')
            if name_field and not name_field.text():
                QTest.keyClicks(name_field, target.name)
            if button and button.isEnabled():
                handled.add(dialog)
                dialog_queue.pop(0)
                dialogs.append({'type': 'save' if action.get('save') else 'open', 'accepted': True})
                # Do not spin another event loop while answering an exec()-based
                # picker: browse() opens the role picker immediately afterward.
                button.click()
                if action.get('save'):
                    downloads.append(target)
        elif action['type'] == 'role' and isinstance(dialog, QInputDialog):
            handled.add(dialog)
            choice = dialog.findChild(QComboBox)
            choice.setCurrentIndex(action['index'])
            dialog_queue.pop(0)
            dialogs.append({'type': 'role', 'index': action['index'], 'accepted': True})
            print(json.dumps({'phase': 'native-role-picker', 'index': action['index']}), flush=True)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    timer = QTimer()
    timer.timeout.connect(answer_dialog)
    timer.start(120)

    def browse(path, role, *, all_files=False):
        before = len(dialogs)
        dialog_queue.extend([{'type': 'file', 'path': path, 'all_files': all_files}, {'type': 'role', 'index': role}])
        click('[data-discovery="browse"]')
        wait(lambda: not dialog_queue and not window.inline_host.entries, 'embedded model file and role selections', 30)
        require('embedded model picker and role completed', len(dialogs) == before + 2)

    def discovery():
        return js('return EfantasModelDiscovery.snapshot()')

    def notebook():
        return js('return EfantasDesktop.experiments.store.snapshot()')

    try:
        wait(lambda: bool(loaded), 'initial page load')
        require('desktop initial document loaded', loaded[-1])
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&!!EfantasDesktop.provider.snapshot().connected'), 'native bridge and live server', 45)
        js('EfantasDesktop.workspace.select("researcher");return true')
        QTest.qWait(600)

        if args.quick_only or args.improvement_only:
            if not args.public_run:
                raise ValueError('A known public-image run is required; no camera input can be used')
            route('analysis-results')
            window.photo_tasks.refresh()
            wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'public run list')
            click('[data-photo-action="select-run"][data-value="' + args.public_run + '"]')
            wait(lambda: ((json.loads(window.photo_tasks.getState()).get('run') or {}).get('run_id') == args.public_run and bool(json.loads(window.photo_tasks.getState()).get('input')) and not json.loads(window.photo_tasks.getState())['busy']), 'public input chosen by history')
            require('quick-answer source is the provided public image run', (json.loads(window.photo_tasks.getState()).get('input') or {}).get('kind') == 'image')
            if args.improvement_only:
                original_result = json.dumps((json.loads(window.photo_tasks.getState()).get('run') or {}).get('result'), sort_keys=True)
                js('document.querySelector("details[data-photo-disclosure=result-improvements]").open=true;return true')
                js('document.querySelector("[data-photo-action=improvement-options]").click();return true')
                QTest.qWait(120)
                wait(lambda: bool(json.loads(window.photo_tasks.getState()).get('improvement_options')) and not json.loads(window.photo_tasks.getState())['busy'], 'actual VLM improvement quote')
                info = json.loads(window.photo_tasks.getState())['improvement_options']
                option = next(item for item in info['options'] if item['option_id'] == 'vlm_verify')
                estimate = option.get('estimate') or {}
                require('separate VLM improvement quote fits six-call/$0.02 cap', option.get('available') is True and len(info['targets']) <= 6 and 0 < estimate.get('calls', 0) <= 6 and type(estimate.get('cost_usd')) in (int, float) and 0 <= estimate['cost_usd'] <= 0.02,
                        targets=len(info['targets']), calls=estimate.get('calls'), estimate_usd=estimate.get('cost_usd'), model=option.get('provider_model'), provider=option.get('provider'))
                js('document.querySelector("[data-photo-action=improvement-select][data-value*=vlm_verify]").click();return true')
                QTest.qWait(150)
                require('VLM improvement requires an explicit external-send consent', js('return !document.querySelector("#photo-improvement-consent").checked&&document.querySelector("[data-photo-action=improvement-start]").disabled'))
                js('document.querySelector("#photo-improvement-consent").click();return true')
                QTest.qWait(150)
                started = time.monotonic()
                js('document.querySelector("[data-photo-action=improvement-start]").click();return true')
                paid_requests = estimate['calls']
                QTest.qWait(180)
                wait(lambda: bool(json.loads(window.photo_tasks.getState()).get('improvement')) and not json.loads(window.photo_tasks.getState())['busy'], 'separate improvement accepted', 30)
                while (json.loads(window.photo_tasks.getState()).get('improvement') or {}).get('state') == 'running':
                    if time.monotonic() - started > 100:
                        raise TimeoutError('VLM improvement completion')
                    QTest.qWait(1200)
                    js('document.querySelector(".pt-improvement-record [data-photo-action=improvement-record]").click();return true')
                    QTest.qWait(140)
                    wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'VLM improvement status read')
                improvement = json.loads(window.photo_tasks.getState())['improvement']
                require('real VLM improvement completed in its own record', improvement.get('state') == 'succeeded' and len(improvement.get('answers', [])) == len(info['targets']),
                        state=improvement.get('state'), answers=len(improvement.get('answers', [])), latency_ms=round((time.monotonic() - started) * 1000),
                        actual_cost_usd=improvement.get('cost_usd'), calls=improvement.get('calls'), error=improvement.get('error'),
                        answer_totals={name: sum(item.get('answer') == name for item in improvement.get('answers', [])) for name in ('yes', 'no', 'unsure', 'error')})
                require('VLM UI separates original and improved results', js(('const p=document.querySelector(".pt-improvement-record");return p.textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')&&p.textContent.includes(' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ')&&p.textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
                window.photo_tasks.refresh()
                wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'original run reread')
                require('original primary analysis result is unchanged after VLM improvement', json.dumps((json.loads(window.photo_tasks.getState()).get('run') or {}).get('result'), sort_keys=True) == original_result)
                return 0
            route('photo-tasks')
            # Open the optional external question panel; other analysis stays idle.
            quick_selector = 'details[data-photo-disclosure="quick-answer"] > summary'
            click(quick_selector)
            fill('#photo-quick-text', _KO['text_004'])
            require('quick send is not available before quote and consent', not js('return !!document.querySelector("[data-photo-action=quick-start]")&&!document.querySelector("[data-photo-action=quick-start]").disabled'))
            started = time.monotonic()
            js('document.querySelector("[data-photo-action=quick-quote]").click();return true')
            QTest.qWait(160)
            wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'external quote request settled')
            state = json.loads(window.photo_tasks.getState())
            quote = state.get('quick_quote') or {}
            require('external quote returned to app', bool(quote), error=state.get('quick_error') or state.get('error'), message=state.get('message'))
            price = (quote.get('estimate') or {}).get('cost_usd')
            require('quoted external model and price are available under $0.05', quote.get('available') is True and type(price) in (int, float) and 0 <= price <= 0.05,
                    provider=quote.get('provider'), model=quote.get('provider_model'), estimate_usd=price,
                    quote_latency_ms=round((time.monotonic() - started) * 1000), per_call_model_override=False)
            require('quote does not automatically consent or send', js('return !document.querySelector("#photo-quick-consent").checked&&document.querySelector("[data-photo-action=quick-start]").disabled'))
            js('document.querySelector("#photo-quick-consent").click();return true')
            QTest.qWait(160)
            started = time.monotonic()
            js('document.querySelector("[data-photo-action=quick-start]").click();return true')
            QTest.qWait(160)
            paid_requests = 1
            wait(lambda: bool(json.loads(window.photo_tasks.getState()).get('quick_answer')) and not json.loads(window.photo_tasks.getState())['busy'], 'external question command', 45)
            while (json.loads(window.photo_tasks.getState()).get('quick_answer') or {}).get('state') in ('running', 'queued'):
                if time.monotonic() - started > 75:
                    raise TimeoutError('external quick answer completion')
                QTest.qWait(900)
                js('document.querySelector("[data-photo-action=quick-refresh]").click();return true')
                QTest.qWait(100)
                wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'external answer read')
            answer = json.loads(window.photo_tasks.getState())['quick_answer']
            require('one real external quick-answer request completed', answer.get('state') == 'succeeded' and bool(answer.get('answer')),
                    state=answer.get('state'), provider=answer.get('provider'), model=answer.get('provider_model'),
                    latency_ms=round((time.monotonic() - started) * 1000), cost_usd=answer.get('cost_usd'),
                    returned_text_length=len(answer.get('answer') or ''), error=answer.get('error'))
            require('external answer is clearly separated from block evidence', js(('return document.querySelector(".pt-quick-result").textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')')))
            js('document.querySelector("[data-photo-action=quick-history]").click();return true')
            QTest.qWait(100)
            wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'external question history')
            require('quick-answer command appears in public-input history without another send', any(row.get('quick_answer_id') == answer['quick_answer_id'] for row in json.loads(window.photo_tasks.getState()).get('quick_answers', [])))
            return 0

        route('tools')
        require('seven server tool cards visible', js('return document.querySelectorAll("[data-server-tool]").length===7'))
        for ident, selector in [('offline', '#btn-run'), ('logs', '#btn-ask'), ('review', '#sessions'), ('device', '#btn-refresh'), ('search', '#btn-start'), ('monitor', 'canvas'), ('dashboard', 'nav')]:
            started = time.monotonic()
            click('[data-server-tool="' + ident + '"]')
            wait(lambda: ident in window.server_tools.entries, ident + ' embedded tab')
            entry = window.server_tools.entries[ident]
            wait(lambda: js('return document.readyState!=="loading"&&!!document.querySelector(' + json.dumps(selector) + ')', entry['page']), ident + ' server page', 30)
            QTest.qWait(550)
            report(ident + ' live tool renders and finishes initial reads', not entry['page'].errors,
                   latency_ms=round((time.monotonic() - started) * 1000),
                   javascript_error_count=len(entry['page'].errors),
                   errors=entry['page'].errors)
            require(ident + ' has no native WebChannel and no persistent profile',
                    entry['page'].webChannel() is None and entry['page'].profile().isOffTheRecord())
            native_click(next(button for button in entry['widget'].findChildren(QPushButton) if button.text() == _KO['text_006']))
            wait(lambda: ident not in window.server_tools.entries, ident + ' close')
        require('server tools issued no mutations', not any(method != 'GET' for method, _, allowed in window.server_tools.interceptor.requests if allowed))

        route('settings')
        started = time.monotonic()
        if js('return !!document.querySelector("[data-llm-setup=local]")'):
            click('[data-llm-setup="local"]')
        else:
            click('#assistant-toggle')
            click('#assistant-connect')
        wait(lambda: bool(window.inline_host.entries), 'LLM connection embedded panel')
        dialog = window.inline_host.entries[-1]['dialog']
        methods = dialog.findChild(QTabWidget, 'llm-connection-method')
        QTest.mouseClick(methods.tabBar(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, methods.tabBar().tabRect(1).center())
        wait(lambda: (dialog.findChild(QComboBox, 'local-connection-model') is not None and dialog.findChild(QComboBox, 'local-connection-model').count() > 1), 'real local model catalog', 35)
        combo = dialog.findChild(QComboBox, 'local-connection-model')
        require('LLM connection displays live local model catalog', combo.count() > 1, models=combo.count() - 1, latency_ms=round((time.monotonic() - started) * 1000))
        native_click(dialog.findChild(QPushButton, 'local-connection-refresh'))
        wait(lambda: not window.local_llm_client.state.get('busy'), 'local model catalog refresh')
        require('local model installation disabled in read-only connection', not dialog.findChild(QPushButton, 'local-connection-apply').isEnabled())
        combo.setCurrentIndex(1)
        QTest.qWait(200)
        details = dialog.findChild(QLabel, 'local-connection-details').text()
        require('choosing a model updates size/license/device suitability', _KO['text_007'] in details and _KO['text_008'] in details)
        native_click(window.inline_host.entries[-1]['frame'].findChild(QPushButton, 'inline-native-back'))
        wait(lambda: not window.inline_host.entries, 'LLM embedded page back')

        route('models')
        before_rows = len(discovery().get('rows', []))
        files = args.out / 'owned-model-files'
        files.mkdir(exist_ok=True)
        cv = files / 'synthetic-shelf-only.onnx'
        cv.write_bytes(b'SYNTHETIC SHELF VALIDATION ONLY, NOT A RUNNABLE MODEL')
        gguf = files / 'synthetic-shelf-only.gguf'
        gguf.write_bytes(b'GGUF\x03\x00\x00\x00SYNTHETIC SHELF VALIDATION ONLY')
        invalid = files / 'unsupported.txt'
        invalid.write_text('unsupported shelf fixture')
        broken = files / 'invalid-header.gguf'
        broken.write_bytes(b'NOT A GGUF FILE')
        browse(cv, 0)
        require('CV model candidate added by real file chooser', any(row.get('name') == cv.name and row.get('role') == 'detector' and row.get('status') == 'local_draft' for row in discovery()['rows']))
        browse(gguf, 2)
        require('sLLM model candidate added by real file chooser', any(row.get('name') == gguf.name and row.get('role') == 'edge_llm' for row in discovery()['rows']))
        require('native model paths never reach shelf DOM', str(files) not in js('return document.querySelector("#main").innerText'))
        count = len(discovery()['rows'])
        # The unsupported-extension picker automation was inconclusive. Test
        # the native shelf guard directly and disclose that narrower scope;
        # valid files and a malformed GGUF above/below use the real picker.
        try:
            window.model_discovery.add_files([str(invalid)], 'detector')
            unsupported_error = ''
        except ValueError as error:
            unsupported_error = str(error)
        require('unsupported extension rejected by native shelf guard', len(discovery()['rows']) == count and _KO['text_009'] in unsupported_error, scope='native_guard_after_actual_valid_file_picker')
        browse(broken, 2)
        require('invalid GGUF header rejected with user guidance', len(discovery()['rows']) == count and _KO['text_010'] in discovery().get('message', ''))
        cv.write_bytes(cv.read_bytes() + b' CHANGED')
        window.model_discovery.refresh()
        wait(lambda: any(row.get('name') == cv.name and row.get('status') == 'file_changed' for row in discovery()['rows']), 'changed file detection')
        require('changed model becomes unavailable candidate', True)
        for row in list(discovery()['rows']):
            if row.get('source') == 'local':
                click('[data-discovery="remove"][data-model-id="' + row['id'] + '"]')
                wait(lambda: not any(x['id'] == row['id'] for x in discovery()['rows']), 'remove private shelf file')
        require('removing own shelf entries preserves original files and registry', cv.exists() and gguf.exists() and len(discovery()['rows']) == before_rows)

        route('task-documents')
        wait(lambda: js('return EfantasDesktop.taskDocuments.snapshot().catalogStatus==="ready"'), 'task document examples')
        click('.td-catalog > summary')
        click('[data-task-doc="example"][data-example-id="people.plan.json"]')
        wait(lambda: js('return EfantasDesktop.taskDocuments.snapshot().status==="ready"'), 'bundled plan document')
        require('plan example opened as structural document only', js('const s=EfantasDesktop.taskDocuments.snapshot();return s.document.spec_version==="efantas.plan/v0"&&s.validation.structural_only'))
        click('[data-task-doc="toggle-paste"]')
        valid = (ROOT / 'contracts/v0/examples/people.task.json').read_text()
        fill('#task-doc-json', valid)
        click('[data-task-doc="inspect"]')
        wait(lambda: js('return EfantasDesktop.taskDocuments.snapshot().status!=="loading"'), 'valid task pasted')
        require('valid task JSON accepted without implying runnable analysis', js('const s=EfantasDesktop.taskDocuments.snapshot();return s.status==="ready"&&s.document.spec_version==="efantas.task/v0"&&s.validation.structural_only'))
        fill('#task-doc-json', '{"spec_version":"efantas.task/v0"}')
        click('[data-task-doc="inspect"]')
        wait(lambda: js('return EfantasDesktop.taskDocuments.snapshot().status==="error"'), 'invalid task schema')
        require('invalid task schema gives actionable field-level error', js('const s=EfantasDesktop.taskDocuments.snapshot();return s.document===null&&s.error.details.length>0&&!!document.querySelector(".td-error[role=alert]")'))
        fill('#task-doc-json', '{ invalid json')
        click('[data-task-doc="inspect"]')
        wait(lambda: js('return EfantasDesktop.taskDocuments.snapshot().status==="error"'), 'malformed JSON')
        require('malformed JSON clears previous document and explains error', js('const s=EfantasDesktop.taskDocuments.snapshot();return s.document===null&&!!s.error.message'))
        fill('#task-doc-json', valid)
        click('[data-task-doc="inspect"]')
        wait(lambda: js('return EfantasDesktop.taskDocuments.snapshot().status==="ready"'), 'task repair')
        require('document editor recovers after malformed JSON', True)
        report('task document JSON file import/export', False, classification='not_implemented', detail='Only example opening and JSON pasting are available; file import and export buttons are absent.')

        # Use an existing terminal run. Selecting it is a GET operation only.
        route('analysis-results')
        window.photo_tasks.refresh()
        wait(lambda: not json.loads(window.photo_tasks.getState())['busy'], 'analysis runs read', 30)
        runs = json.loads(window.photo_tasks.getState()).get('runs', [])
        terminal = next((row for row in runs if row.get('state') in ('succeeded', 'failed', 'cancelled', 'interrupted')), None)
        require('live analysis history has a terminal run for notebook', bool(terminal), available_count=len(runs))
        click('[data-photo-action="select-run"][data-value="' + terminal['run_id'] + '"]')
        wait(lambda: ((json.loads(window.photo_tasks.getState()).get('run') or {}).get('run_id') == terminal['run_id'] and bool(json.loads(window.photo_tasks.getState()).get('plan')) and bool(json.loads(window.photo_tasks.getState()).get('input')) and not json.loads(window.photo_tasks.getState())['busy']), 'historical run documents', 30)
        route('experiments')
        fill('#experiment-title', _KO['text_011'])
        fill('#experiment-question', _KO['text_012'])
        click('[data-experiment="question-save"]')
        require('research question draft saved without creating experiment', not notebook()['items'] and _KO['text_013'] in js('return document.querySelector("#experiment-message").textContent'))
        route('tools')
        route('experiments')
        require('research draft persists after leaving its page', js(('return document.querySelector("#experiment-title").value===' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + '')))
        click('[data-experiment="refresh-common"]')
        wait(lambda: not js('return document.querySelector("[data-experiment=create]").disabled'), 'fresh live notebook baseline', 30)
        click('[data-experiment="create"]')
        wait(lambda: len(notebook()['items']) == 1, 'local experiment baseline saved')
        item = notebook()['items'][0]
        require('notebook baseline binds actual run/plan/input', item['baseline']['kind'] == 'task-analysis-observation' and item['baseline']['binding']['runId'] == terminal['run_id'])
        fill('#experiment-name', _KO['text_014'])
        fill('#experiment-change', _KO['text_015'])
        click('[data-experiment="variant"]')
        require('variant creates local plan without executing analysis', len(notebook()['items'][0]['variants']) == 1 and not notebook()['items'][0]['observations'])
        fill('#experiment-note', _KO['text_016'])
        click('[data-experiment="observe"]')
        wait(lambda: len(notebook()['items'][0]['observations']) == 1, 'actual run observation saved')
        require('actual run observation saved to selected local variant', notebook()['items'][0]['observations'][0]['variantId'] != 'baseline')
        exported = args.out / 'owned-experiment.json'
        dialog_queue.append({'type': 'file', 'path': exported, 'save': True})
        click('[data-experiment="export"]')
        wait(lambda: exported.exists() and exported.stat().st_size > 0 and not window.inline_host.entries, 'experiment native JSON download', 30)
        packet = json.loads(exported.read_text())
        require('notebook exported via actual embedded save dialog', packet.get('schema') == 'efantas.desktop.experiment.v1' and packet['localNotebook'] and len(packet['experiment']['observations']) == 1, bytes=exported.stat().st_size)
        route('tools')
        route('experiments')
        require('saved notebook persists across navigation', len(notebook()['items']) == 1 and len(notebook()['items'][0]['observations']) == 1)
        report('experiment JSON file import', False, classification='not_implemented', detail='Experiment notes currently support JSON export only; there is no button to import a saved file.')
        require('every permitted tool request remained read-only', not any(method != 'GET' for method, _, allowed in window.server_tools.interceptor.requests if allowed), requests=len(window.server_tools.interceptor.requests))
    except Exception as error:
        report('journey stopped before completion', False, error_type=type(error).__name__, detail=str(error)[:350])
    finally:
        timer.stop()
        window.exit_approved = True
        window.close()
        QTest.qWait(350)
        (args.out / 'report.json').write_text(json.dumps({'checks': checks, 'dialogs': dialogs,
            'constraints': {'server_mutations': 'approved separate VLM improvement record' if args.improvement_only and paid_requests else 'approved external quick-answer record' if paid_requests else False, 'profile': 'isolated', 'paid_requests': paid_requests,
                            'placeholder_model_files_not_inference': True, 'live_result_body_excluded_from_report': True}}, ensure_ascii=False, indent=2))
    return 1 if any(row['status'] == 'failed' and row.get('classification') != 'not_implemented' for row in checks) else 0


if __name__ == '__main__':
    raise SystemExit(main())
