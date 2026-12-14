"""Exact ONNX notice selection and retained checks through actual Qt/WebChannel."""
from __future__ import annotations
import argparse
import copy
import hashlib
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

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / 'deploy/ops_web/static/desktop'


def ack(notice):
    return {'version': notice['version'], 'target': copy.deepcopy(notice['target']),
            'text_sha256': hashlib.sha256(notice['text'].encode('utf-8')).hexdigest()}


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--out', type=Path)
    out = parser.parse_args().out or Path(tempfile.mkdtemp(prefix='efantas-notice-selection-ui-'))
    out.mkdir(parents=True, exist_ok=True); isolate_qt_paths(out / 'qt-isolation')
    fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
    fixture.setUp()
    fixture.photos.state['capabilities']['model_library'] = {'license_notice': {'ack': {'forms': ['object', 'list']}}}
    view = QWebEngineView(); view.resize(1000, 900)
    channel = QWebChannel(view.page()); channel.registerObject('taskExtensions', fixture.bridge); view.page().setWebChannel(channel)
    resource = QFile(':/qtwebchannel/qwebchannel.js'); assert resource.open(QIODevice.OpenModeFlag.ReadOnly)
    webchannel = bytes(resource.readAll()).decode(); resource.close()
    html = '<!doctype html><html><head><meta charset="UTF-8"><style>' + (DESKTOP / 'task-extensions.css').read_text() + '</style></head><body><main id="task-extensions-panel"></main><script>' + webchannel + '</script><script>' + '\n'.join((DESKTOP / name).read_text() for name in ('locales/en.js', 'locales/ko.js', 'locales/catalog.js')) + '</script><script>let fixtureLanguage="ko";globalThis.EfantasLocale={t(key,values={},fallback){const s=EfantasLocaleCatalog.messages[key]?.[fixtureLanguage]??fallback;return s.replace(/\\{([A-Za-z0-9_]+)\\}/g,(all,k)=>values[k]??all);}};</script><script>' + (DESKTOP / 'task-extensions.js').read_text() + '\nnew QWebChannel(qt.webChannelTransport,channel=>{EfantasTaskExtensions.install(channel.objects);globalThis.fixtureReady=true;});</script></body></html>'
    page = out / 'fixture.html'; page.write_text(html, encoding='utf-8'); loaded = []
    view.loadFinished.connect(loaded.append); view.load(QUrl.fromLocalFile(str(page.resolve()))); view.show()

    def wait(predicate, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate(): return
            QTest.qWait(30)
        raise AssertionError('Qt notice-selection condition did not become ready')

    def js(source):
        values = []; view.page().runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values)); result = json.loads(values[0])
        if result.get('error'): raise AssertionError(result['error'])
        return result.get('value')

    checks = []
    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value: raise AssertionError(name)

    def click(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled)throw Error("control unavailable");e.click();return true;')

    def tick(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("checkbox missing");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')

    def setup(card, language):
        fixture.error = None
        fixture.bridge.state.update(concept='pothole', candidates=[card], detectors=[], model_review=None, error=None)
        fixture.bridge._model_scope = None; fixture.bridge._model_notices.clear()
        registration.ext._locale.set_language(language); js('fixtureLanguage='+json.dumps(language)+';return true;'); fixture.bridge._emit()
        wait(lambda: js('return EfantasTaskExtensions.snapshot().state.candidates?.[0]?.card_id==='+json.dumps(card['card_id'])+';'))
        wait(lambda: not fixture.bridge._pending and fixture.bridge._command is None
             and js('const s=EfantasTaskExtensions.snapshot().state;return s.can_write&&!s.busy;'))
        js('document.querySelector("#task-model-library").open=true;return true;')

    def settled(count):
        return (len(fixture.posts()) == count and not fixture.bridge._pending and fixture.bridge._command is None
                and js('const s=EfantasTaskExtensions.snapshot().state;return s.can_write&&!s.busy;'))

    try:
        wait(lambda: bool(loaded)); check('shipped local renderer loads', loaded[-1]); wait(lambda: js('return !!globalThis.fixtureReady;'))
        for language in ('ko', 'en'):
            before = {'version': 'fixture-v1', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
                      'license': 'AGPL-3.0', 'file_license': None,
                      'target': {'hf_id': 'fixture/'+language, 'revision': 'fixture-revision', 'file': 'a.onnx'},
                      'text': 'Original — preserve  spaces\n<literal> 🧪'}
            selected = copy.deepcopy(before); selected['target']['file'] = 'b.onnx'
            after = {**selected, 'file_license': 'AGPL-3.0+', 'text': 'Embedded obligations — also confirm.'}
            card = {'card_id': 'hf:fixture/'+language, 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'onnx': {'file': 'a.onnx', 'files': [{'file': 'a.onnx', 'mb': 1}, {'file': 'b.onnx', 'mb': 2}]},
                    'license_notice': before}
            setup(card, language)
            wait(lambda: js('const e=[...document.querySelectorAll("[data-extension-action=onnx-file]")].find(e=>JSON.parse(e.dataset.value)[1]==="b.onnx");return !!e&&!e.disabled;'))
            js('const e=[...document.querySelectorAll("[data-extension-action=onnx-file]")].find(e=>JSON.parse(e.dataset.value)[1]==="b.onnx");e.click();return true;')
            wait(lambda: js('return EfantasTaskExtensions.snapshot().draft.files.get('+json.dumps(card['card_id'])+')==="b.onnx"&&!!document.querySelector(".te-license-preview");'))
            check(language+' preview shows the exact default-file terms before any request', js('return document.querySelector(".te-license-preview .te-notice-original").textContent==='+json.dumps(before['text'])+';'))
            check(language+' preview names its source file and has no wrong-file checkbox', js('return document.querySelector(".te-license-preview").textContent.includes("a.onnx")&&!document.querySelector("[data-extension-notice]");'))
            check(language+' first action says check selected-file terms', js('return document.querySelector("[data-extension-action=install-model]").textContent===EfantasLocaleCatalog.messages["te.model.check_selected_terms"][fixtureLanguage];'))
            start = len(fixture.posts()); tick('[data-extension-consent]')
            fixture.error = {'code': 'consent_required', 'message': 'Synthetic selected-file notice', 'details': {'consent_key': selected['consent_key'], 'notice': selected}}
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+1))
            wait(lambda: js('return !!document.querySelector("[data-extension-notice]")&&!document.querySelector(".te-license-preview");'))
            check(language+' first actual request has no acknowledgement for the wrong file', fixture.posts()[-1][2]['consent'] == {'download': True})
            check(language+' selected-file notice is initially unchecked', js('return !document.querySelector("[data-extension-notice]").checked&&document.querySelector("[data-extension-action=install-model]").disabled;'))
            tick('[data-extension-notice]'); tick('[data-extension-consent]')
            fixture.error = {'code': 'consent_required', 'message': 'Synthetic post-download notice', 'details': {'consent_key': after['consent_key'], 'notice': after}}
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
            wait(lambda: js('return document.querySelectorAll("[data-extension-notice]").length===2;'))
            check(language+' pre-download confirmation remains checked while the new notice is unchecked', js('const rows=[...document.querySelectorAll("[data-extension-notice]")];return rows.filter(e=>e.checked).length===1&&JSON.parse(rows.find(e=>e.checked).dataset.extensionNotice)[1].file_license===null;'))
            check(language+' native request retained the exact selected-file acknowledgement', fixture.posts()[-1][2]['consent'][selected['consent_key']] == ack(selected))
            check(language+' receipt does not automatically retry registration', len(fixture.posts()) == start+2)
            js('const e=[...document.querySelectorAll("[data-extension-notice]")].find(e=>!e.checked);e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
            tick('[data-extension-consent]'); fixture.error = None; click('[data-extension-action=install-model]')
            wait(lambda: settled(start+3)); check(language+' final actual request carries both independently bound notices', fixture.posts()[-1][2]['consent'][selected['consent_key']] == [ack(selected), ack(after)])
            check(language+' selected-file registration finishes without an unconfirmed command', fixture.bridge.state['error'] is None and not fixture.bridge._uncertain)
            view.grab().save(str(out/(language+'-notices.png')))

        card = {'card_id': 'hf:fixture/renamed', 'source': 'hf', 'format': 'onnx', 'runnable': True,
                'onnx': {'file': 'old.onnx', 'files': [{'file': 'old.onnx', 'mb': 1}]}}
        setup(card, 'ko'); tick('[data-extension-consent]'); start = len(fixture.posts())
        fixture.error = {'code': 'bad_request', 'message': 'Synthetic old server filename rejection', 'details': {'files': [{'file': 'renamed.onnx', 'mb': 2}]}}
        click('[data-extension-action=install-model]'); wait(lambda: settled(start+1))
        wait(lambda: js('return document.querySelector(".te-file-picker")?.textContent.includes("renamed.onnx");'))
        check('legacy bad_request displays the current single replacement file', js('return document.querySelectorAll("[data-extension-action=onnx-file]").length===1&&document.querySelector("[data-extension-action=onnx-file]").textContent.includes("renamed.onnx");'))
        check('missing old file blocks another install until explicit reselection', js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
        click('[data-extension-action=onnx-file]')
        check('replacement selection stays visible without another search or request', js('return document.querySelector("[data-extension-action=onnx-file]").getAttribute("aria-pressed")==="true";') and len(fixture.posts()) == start+1)
        tick('[data-extension-consent]'); fixture.error = None; click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
        check('actual native retry sends only the explicitly selected replacement filename', fixture.posts()[-1][2]['file'] == 'renamed.onnx' and fixture.bridge.state['error'] is None)
        report = {'passed': True, 'checks': checks, 'posts': len(fixture.posts()), 'scope': 'Local shipped JS/CSS, actual Qt WebChannel/native and synthetic HTTP only. No backend implementation, real model, external API, personal image, capture, production service or user app.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n'); print(json.dumps({'passed': True, 'checks': len(checks)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed': False, 'checks': checks, 'error': str(error)},ensure_ascii=False,indent=2)+'\n'); raise
    finally:
        view.close(); view.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.doCleanups(); registration.APP.processEvents()


if __name__ == '__main__': main()
