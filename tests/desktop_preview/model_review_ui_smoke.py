"""Current model choices and reviewed format through shipped Qt/WebChannel code.

Only isolated synthetic HTTP is used; no Hub, model, cloud or capture access.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_review_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import time

from qt_test_isolation import isolate_qt_paths
from PySide6.QtCore import QCoreApplication, QEvent, QFile, QIODevice, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView
import task_extensions_model_registration_test as registration

DESKTOP = Path(__file__).resolve().parents[2] / 'deploy/ops_web/static/desktop'


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-review-ui-'))
    out.mkdir(parents=True, exist_ok=True); isolate_qt_paths(out / 'qt-isolation')
    fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
    fixture.setUp(); fixture.install_rule = None
    original_post = fixture.server.RequestHandlerClass.do_POST
    def post(handler):
        raw = handler.rfile.read(int(handler.headers.get('Content-Length', 0)))
        body = json.loads(raw)
        fixture.error = fixture.install_rule(body) if fixture.install_rule else None
        handler.rfile = io.BytesIO(raw)
        return original_post(handler)
    fixture.server.RequestHandlerClass.do_POST = post
    original_reply = fixture.server.RequestHandlerClass.reply
    def reply(handler, status, data=None, error=None):
        return original_reply(handler, 409 if error and error.get('code') == 'format_changed' else status, data, error)
    fixture.server.RequestHandlerClass.reply = reply
    view = QWebEngineView(); view.resize(1000, 900)
    channel = QWebChannel(view.page()); channel.registerObject('taskExtensions', fixture.bridge); view.page().setWebChannel(channel)
    resource = QFile(':/qtwebchannel/qwebchannel.js'); assert resource.open(QIODevice.OpenModeFlag.ReadOnly)
    webchannel = bytes(resource.readAll()).decode(); resource.close()
    html = '<!doctype html><html><meta charset="UTF-8"><style>' + (DESKTOP / 'task-extensions.css').read_text() + '</style><main id="task-extensions-panel"></main><script>' + webchannel + '</script><script>' + '\n'.join((DESKTOP / name).read_text() for name in ('locales/en.js', 'locales/ko.js', 'locales/catalog.js')) + '</script><script>let fixtureLanguage="ko";globalThis.EfantasLocale={t(key,values={},fallback){const s=EfantasLocaleCatalog.messages[key]?.[fixtureLanguage]??fallback;return s.replace(/\\{([A-Za-z0-9_]+)\\}/g,(all,k)=>values[k]??all);}};</script><script>' + (DESKTOP / 'task-extensions.js').read_text() + '\nnew QWebChannel(qt.webChannelTransport,c=>{EfantasTaskExtensions.install(c.objects);globalThis.fixtureReady=true;});</script></html>'
    page = out / 'fixture.html'; page.write_text(html, encoding='utf-8'); loaded = []
    view.loadFinished.connect(loaded.append); view.load(QUrl.fromLocalFile(str(page.resolve()))); view.show()
    checks = []

    def wait(predicate, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate(): return
            QTest.qWait(25)
        raise AssertionError('Qt model-review condition did not become ready')

    def js(source):
        values = []
        view.page().runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values)); result = json.loads(values[0])
        if result.get('error'): raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value: raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled)throw Error("control unavailable: "+'+json.dumps(selector)+');e.click();return true;')

    def tick(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("checkbox missing");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')

    def ready():
        return not fixture.bridge._pending and fixture.bridge._command is None and js('const s=EfantasTaskExtensions.snapshot().state;return s.can_write&&!s.busy;')

    def setup(card, language, asynchronous=False):
        fixture.async_mode = asynchronous; fixture.error = None; fixture.install_rule = None
        fixture.photos.state['capabilities'] = {'model_library': {'license_notice': {'ack': {'forms': ['object', 'list']}}}}
        if asynchronous: fixture.photos.state['capabilities']['commands'] = {'async': {'kinds': ['model.install']}}
        fixture.bridge.state.update(concept='pothole', candidates=[registration.ext.model_card(card)], detectors=[], model_review=None, error=None)
        fixture.bridge._model_scope = None; fixture.bridge._model_notices.clear()
        registration.ext._locale.set_language(language)
        js('fixtureLanguage='+json.dumps(language)+';return true;'); fixture.bridge._emit()
        wait(lambda: js('return EfantasTaskExtensions.snapshot().state.candidates?.[0]?.card_id==='+json.dumps(card['card_id'])+';') and ready())
        js('document.querySelector("#task-model-library").open=true;return true;')

    def settled(total):
        wait(lambda: len(fixture.posts()) == total)
        if fixture.async_mode:
            wait(lambda: fixture.bridge._command_timer.isActive())
            fixture.bridge.checkCommand()
        wait(ready)

    def files():
        return js('return [...document.querySelectorAll("[data-extension-action=onnx-file]")].map(e=>({file:JSON.parse(e.dataset.value)[1],text:e.textContent,pressed:e.getAttribute("aria-pressed")==="true"}));')

    def pick(file):
        js('const e=[...document.querySelectorAll("[data-extension-action=onnx-file]")].find(e=>JSON.parse(e.dataset.value)[1]==='+json.dumps(file)+');if(!e||e.disabled)throw Error("file not available");e.click();return true;')

    def terms(key, file, revision):
        return {'version': 'fixture-v1', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
                'target': {'hf_id': key.removeprefix('hf:'), 'revision': revision, 'file': file},
                'text': 'Exact synthetic terms '+revision+'  \n<literal> 🧪'}

    def ack(notice):
        return {'version': notice['version'], 'target': copy.deepcopy(notice['target']),
                'text_sha256': hashlib.sha256(notice['text'].encode('utf-8')).hexdigest()}

    try:
        wait(lambda: bool(loaded)); check('shipped renderer loaded', loaded[-1]); wait(lambda: js('return !!globalThis.fixtureReady;'))
        for language in ('ko', 'en'):
            key = 'hf:fixture/search-size/'+language
            card = {'card_id': key, 'source': 'hf', 'format': 'onnx', 'runnable': True, 'weights_mb': 42.5,
                    'revision': 'search-r1', 'onnx': {'file': 'model.onnx', 'more_files': 1,
                    'files': [{'file': 'checkpoints/'+str(i)+'.onnx', 'mb': i} for i in range(12)]}}
            setup(card, language)
            row = next(row for row in files() if row['file'] == 'model.onnx')
            check(language+' appended search default displays its own known weight size', '42.5' in row['text'] and row['pressed'])

            # A stale explicit draft must not be silently replaced by the newer
            # default. The current receipt can still offer that default to click.
            key = 'hf:fixture/server-default/'+language
            card.update(card_id=key, weights_mb=777, onnx={'file': 'old.onnx', 'files': [{'file': 'old.onnx', 'mb': 777}, {'file': 'other.onnx', 'mb': 2}]})
            setup(card, language); pick('old.onnx'); start = len(fixture.posts())
            default = 'model_final.onnx'; notice = terms(key, default, 'server-r2')
            listed = [{'file': 'checkpoints/'+str(i)+'.onnx', 'mb': i} for i in range(12)]
            phase = {'labels_seen': False}
            def server_default(body):
                if body.get('file') != default:
                    return {'code': 'file_required', 'message': 'Current default is outside the first twelve files.',
                            'details': {'files': listed, 'more_files': 1, 'default_file': default}}
                if body.get('labels') != ['LABEL_0']:
                    phase['labels_seen'] = True
                    return {'code': 'labels_required', 'message': 'Synthetic labels required.', 'details': {'class_count_candidates': [1]}}
                if body['consent'].get(notice['consent_key']) != ack(notice):
                    return {'code': 'consent_required', 'message': 'Current default terms.',
                            'details': {'consent_key': notice['consent_key'], 'notice': notice}}
                return None
            fixture.install_rule = server_default
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); settled(start+1)
            check(language+' native exposes the complete server file-choice metadata', fixture.bridge.state['error']['details']['default_file'] == default and fixture.bridge.state['error']['details']['more_files'] == 1)
            check(language+' server default outside twelve files is visible without replacing the explicit draft', len(files()) == 13 and files()[-1]['file'] == default and not any(row['pressed'] for row in files()))
            check(language+' server default does not reuse stale search-card weight size', '777' not in files()[-1]['text'] and (_KO['text_001'] in files()[-1]['text'] if language == 'ko' else 'Unknown' in files()[-1]['text']))
            check(language+' missing old choice blocks install until manual reselection', js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
            pick(default); tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); settled(start+2)
            check(language+' server default stays visible and selected after labels receipt', phase['labels_seen'] and files()[-1]['file'] == default and files()[-1]['pressed'])
            js('const e=document.querySelector("[data-extension-labels]");e.value="LABEL_0";e.dispatchEvent(new Event("input",{bubbles:true}));return true;')
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); settled(start+3)
            check(language+' selected server default keeps its exact current notice after another receipt', files()[-1]['pressed'] and js('return document.querySelector(".te-notice-original").textContent;') == notice['text'] and js('return !document.querySelector("[data-extension-notice]").checked;'))
            tick('[data-extension-consent]'); tick('[data-extension-notice]'); click('[data-extension-action=install-model]'); settled(start+4)
            body = fixture.posts()[-1][2]
            check(language+' current default installs only after labels and exact explicit acknowledgment', body['file'] == default and body['labels'] == ['LABEL_0'] and body['expected_format'] == 'onnx' and body['consent'][notice['consent_key']] == ack(notice) and fixture.bridge.state['error'] is None)

            # No explicit user draft: use the new server default, not the search
            # card's obsolete default, and bind the next receipt to that filename.
            key = 'hf:fixture/no-draft/'+language; card['card_id'] = key
            setup(card, language); start = len(fixture.posts())
            def replaced(body):
                if body.get('file') != default:
                    return {'code': 'file_required', 'message': 'New default.', 'details': {'files': listed, 'more_files': 1, 'default_file': default}}
                return None
            fixture.install_rule = replaced
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); settled(start+1)
            check(language+' no draft selects the server-current default without old card fallback', files()[-1]['pressed'] and files()[-1]['file'] == default)
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); settled(start+2)
            check(language+' implicit current server choice is the filename actually serialized', fixture.posts()[-1][2]['file'] == default and fixture.bridge.state['error'] is None)

            for asynchronous in (False, True):
                for expected, actual in (('onnx', 'safetensors'), ('safetensors', 'onnx')):
                    key = 'hf:fixture/format/'+language+'/'+str(asynchronous)+'/'+expected
                    candidate = {'card_id': key, 'source': 'hf', 'format': expected, 'runnable': True, 'revision': 'viewed-r1',
                                 'onnx': {'file': 'model.onnx'}, 'labels': ['LABEL_0'], 'label_map_suggestion': {'LABEL_0': 'pothole'}}
                    setup(candidate, language, asynchronous); start = len(fixture.posts())
                    original = {'code': 'format_changed', 'message': 'Exact original server format message '+language+'  \n<literal>',
                                'details': {'format': actual, 'revision': 'now-r2', 'expected_format': expected}}
                    fixture.install_rule = lambda body: copy.deepcopy(original)
                    tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); settled(start+1)
                    label = language+'/'+str(asynchronous)+'/'+expected
                    check(label+' native sends reviewed format independently of renderer payload', fixture.posts()[-1][2]['expected_format'] == expected)
                    check(label+' format receipt remains exact without notice merge or false success', fixture.bridge.state['error']['server_error'] == original and fixture.bridge.state['model_review']['notices'] == [] and fixture.bridge.state['detectors'] == [])
                    check(label+' re-search guidance is shown in the current app language', js('return document.querySelector(".te-error").textContent.includes(EfantasLocaleCatalog.messages["te.native.model.format_changed"][fixtureLanguage]);'))
                    other = 'en' if language == 'ko' else 'ko'
                    js('fixtureLanguage='+json.dumps(other)+';document.dispatchEvent(new Event("app-locale-changed"));return true;')
                    check(label+' changing UI language translates guidance and preserves original server text', js('return document.querySelector(".te-error").textContent.includes(EfantasLocaleCatalog.messages["te.native.model.format_changed"][fixtureLanguage]);') and fixture.bridge.state['error']['server_error'] == original)
                    check(label+' no implicit replay or uncertain registration is introduced', len(fixture.posts()) == start+1 and not fixture.bridge._uncertain and not fixture.bridge._journal.exists())
        report = {'passed': True, 'checks': checks, 'posts': len(fixture.posts()),
                  'scope': 'Actual shipped Qt/WebChannel/JS/native with isolated synthetic HTTP only; KO/EN; search size, server current default through labels/notices, no-draft selection, sync/async bidirectional format error and language change. No actual Hub/model/cloud/capture/production/user app.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n'); print(json.dumps({'passed': True, 'checks': len(checks), 'posts': len(fixture.posts())}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed': False, 'checks': checks, 'error': str(error)},ensure_ascii=False,indent=2)+'\n'); raise
    finally:
        view.close(); view.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.doCleanups(); registration.APP.processEvents()


if __name__ == '__main__': main()
