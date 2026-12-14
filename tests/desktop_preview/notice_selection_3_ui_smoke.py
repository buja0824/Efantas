"""Effective default-file notices and accepted/rejected search through Qt/WebChannel."""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'notice_selection_3_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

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
    out = parser.parse_args().out or Path(tempfile.mkdtemp(prefix='efantas-search-notice-ui-'))
    out.mkdir(parents=True, exist_ok=True); isolate_qt_paths(out / 'qt-isolation')
    fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
    fixture.setUp()
    fixture.async_mode = False
    fixture.search_card = None; fixture.search_error = None
    original_get = fixture.server.RequestHandlerClass.do_GET
    def fixture_get(handler):
        if not handler.path.startswith('/api/v1/models/search?'):
            return original_get(handler)
        fixture.requests.append(('GET', handler.path, None))
        fixture.headers.append(handler.headers.get('Accept-Language'))
        query = parse_qs(urlsplit(handler.path).query)
        if fixture.search_error:
            return handler.reply(400, error=copy.deepcopy(fixture.search_error))
        return handler.reply(200, {'concept': query['concept'][0], 'source': query['source'][0],
                                   'candidates': [copy.deepcopy(fixture.search_card)]})
    fixture.server.RequestHandlerClass.do_GET = fixture_get
    fixture.photos.state['capabilities'] = {'model_library': {'license_notice': {'ack': {'forms': ['object', 'list']}}}}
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
        # Search replies pass through the same normalizer. Start with the exact
        # same card metadata so cache invalidation cannot be attributed to a
        # different title/default field on the subsequent search result.
        card = registration.ext.model_card(card)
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

    def input_concept(value):
        js('const e=document.querySelector("[data-extension-field=concept]");e.value='+json.dumps(value)+';e.dispatchEvent(new Event("input",{bubbles:true}));return true;')

    def search_count():
        return sum(row[0] == 'GET' and row[1].startswith('/api/v1/models/search?') for row in fixture.requests)

    def choices():
        return js('return [...document.querySelectorAll("[data-extension-action=onnx-file]")].map(e=>JSON.parse(e.dataset.value)[1]);')

    def pick(file):
        js('const e=[...document.querySelectorAll("[data-extension-action=onnx-file]")].find(e=>JSON.parse(e.dataset.value)[1]==='+json.dumps(file)+');if(!e||e.disabled)throw Error("file not available");e.click();return true;')

    def error_is(code):
        return (fixture.bridge.state.get('error') or {}).get('code') == code and js('return EfantasTaskExtensions.snapshot().state.error?.code==='+json.dumps(code)+';')

    def ready():
        return not fixture.bridge._pending and fixture.bridge._command is None and js('const s=EfantasTaskExtensions.snapshot().state;return s.can_write&&!s.busy;')

    try:
        wait(lambda: bool(loaded)); check('shipped renderer loads', loaded[-1]); wait(lambda: js('return !!globalThis.fixtureReady;'))
        for language in ('ko', 'en'):
            before = {'version': 'fixture-v1', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
                      'license': 'AGPL-3.0', 'file_license': None,
                      'target': {'hf_id': 'fixture/default/'+language, 'revision': 'fixture-r1', 'file': 'default.onnx'},
                      'text': 'Original before notice  \n<literal> '+language}
            after = {**before, 'file_license': 'AGPL-3.0+', 'text': 'Original after notice  \n<literal> '+language}
            card = {'card_id': 'hf:fixture/default/'+language, 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'revision': 'fixture-r1', 'onnx': {'file': 'default.onnx', 'files': [{'file': 'default.onnx', 'mb': 1}]},
                    'license_notice': before}
            setup(card, language); start = len(fixture.posts())
            fixture.error = {'code': 'consent_required', 'message': 'Synthetic post-download terms',
                             'details': {'consent_key': after['consent_key'], 'notice': after}}
            request = {'card_id': card['card_id'], 'concept': 'pothole', 'consent': {'download': True, before['consent_key']: ack(before)}}
            fixture.bridge.installModel(json.dumps(request)); wait(lambda: settled(start+1))
            wait(lambda: js('return document.querySelectorAll("[data-extension-notice]").length===2;'))
            check(language+' omitted file reaches the native default-file scope', fixture.posts()[-1][2].get('file') == 'default.onnx' and fixture.bridge.state['model_review']['file'] == 'default.onnx')
            check(language+' UI shows both exact before and after notice texts', js('return [...document.querySelectorAll(".te-notice-original")].map(e=>e.textContent);') == [before['text'], after['text']])
            check(language+' new receipt requires explicit checkbox confirmation', js('return [...document.querySelectorAll("[data-extension-notice]")].every(e=>!e.checked)&&document.querySelector("[data-extension-action=install-model]").disabled;'))
            check(language+' receipt does not automatically retry', len(fixture.posts()) == start+1)
            # Directly repeating only the visible card acknowledgment is rejected
            # without losing the effective-file review shown by the renderer.
            fixture.bridge.installModel(json.dumps(request)); wait(lambda: error_is('invalid_install') and ready())
            check(language+' incomplete direct repeat does not POST or hide either notice', len(fixture.posts()) == start+1 and js('return document.querySelectorAll("[data-extension-notice]").length===2;'))
            for index in range(2):
                js('const e=document.querySelectorAll("[data-extension-notice]")['+str(index)+'];e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
            tick('[data-extension-consent]'); fixture.error = None
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
            check(language+' explicit final action carries effective file and both bound confirmations', fixture.posts()[-1][2]['file'] == 'default.onnx' and fixture.posts()[-1][2]['consent'][before['consent_key']] == [ack(before), ack(after)])
            check(language+' omitted-file flow completes registration without a new search', fixture.bridge.state['error'] is None and not fixture.bridge._uncertain)

            card = {'card_id': 'hf:fixture/rejected/'+language, 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'revision': 'fixture-r1', 'onnx': {'file': 'old.onnx', 'files': [{'file': 'old.onnx', 'mb': 1}, {'file': 'other.onnx', 'mb': 2}]}}
            setup(card, language); start = len(fixture.posts()); searches = search_count()
            fixture.error = {'code': 'file_required', 'message': 'Synthetic current choices', 'details': {'files': [{'file': 'renamed.onnx', 'mb': 2}, {'file': 'new.onnx', 'mb': 3}]}}
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); wait(lambda: settled(start+1))
            wait(lambda: choices() == ['renamed.onnx', 'new.onnx']); pick('renamed.onnx')
            notice = {'version': 'fixture-search', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
                      'license': 'AGPL-3.0', 'file_license': None, 'text': 'Exact selected-file terms  \n<literal>',
                      'target': {'hf_id': 'fixture/rejected/'+language, 'revision': 'fixture-r2', 'file': 'renamed.onnx'}}
            fixture.error = {'code': 'consent_required', 'message': 'Synthetic selected terms', 'details': {'consent_key': notice['consent_key'], 'notice': notice}}
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
            wait(lambda: js('return !!document.querySelector("[data-extension-notice]");'))
            tick('[data-extension-notice]'); tick('[data-extension-consent]')
            for invalid in (_KO['text_001'], 'Pothole'):
                input_concept(invalid); click('[data-extension-action=search-models]'); wait(lambda: error_is('invalid_search') and ready())
                check(language+' '+invalid+' rejected search makes no HTTP search or install', search_count() == searches and len(fixture.posts()) == start+2)
                check(language+' '+invalid+' rejection preserves current files and explicit selection', choices() == ['renamed.onnx', 'new.onnx'] and js('return document.querySelector("[data-extension-action=onnx-file][aria-pressed=true]")?.textContent.includes("renamed.onnx");'))
                check(language+' '+invalid+' rejection preserves checked exact terms', js('return document.querySelector(".te-notice-original").textContent==='+json.dumps(notice['text'])+'&&document.querySelector("[data-extension-notice]").checked&&document.querySelector("[data-extension-consent]").checked;'))
            fixture.error = None; click('[data-extension-action=install-model]'); wait(lambda: settled(start+3))
            check(language+' explicit retry after rejected searches installs the chosen current file', fixture.posts()[-1][2]['file'] == 'renamed.onnx' and fixture.posts()[-1][2]['consent'][notice['consent_key']] == ack(notice) and fixture.bridge.state['error'] is None)

            card = {**card, 'card_id': 'hf:fixture/accepted/'+language}
            setup(card, language); start = len(fixture.posts()); searches = search_count()
            fixture.error = {'code': 'file_required', 'message': 'Synthetic current choices', 'details': {'files': [{'file': 'renamed.onnx', 'mb': 2}, {'file': 'new.onnx', 'mb': 3}]}}
            tick('[data-extension-consent]'); click('[data-extension-action=install-model]'); wait(lambda: settled(start+1)); wait(lambda: choices() == ['renamed.onnx', 'new.onnx'])
            pick('renamed.onnx'); fixture.search_card = card
            fixture.search_error = {'code': 'fixture_search_failed', 'message': 'Synthetic search failure'}
            input_concept('pothole'); click('[data-extension-action=search-models]')
            wait(lambda: search_count() == searches+1 and error_is('fixture_search_failed') and ready())
            check(language+' accepted search clears candidates even if its GET later fails', fixture.bridge.state['candidates'] == [] and js('return EfantasTaskExtensions.snapshot().state.candidates.length===0&&!document.querySelector("[data-extension-action=install-model]");'))
            check(language+' accepted failed search does not install or retry automatically', len(fixture.posts()) == start+1)
            fixture.search_error = None; input_concept('pothole'); click('[data-extension-action=search-models]')
            wait(lambda: search_count() == searches+2 and ready() and len(fixture.bridge.state['candidates']) == 1)
            wait(lambda: choices() == ['old.onnx', 'other.onnx'])
            check(language+' accepted search invalidates cache even when the same card returns', choices() == ['old.onnx', 'other.onnx'] and not fixture.bridge.state['model_review'])
            check(language+' accepted search shows the missing old draft and blocks its hidden filename', js('return document.querySelector(".te-file-picker").textContent.includes(EfantasLocaleCatalog.messages["te.onnx.file_changed"][fixtureLanguage])&&!document.querySelector("[data-extension-action=onnx-file][aria-pressed=true]")&&document.querySelector("[data-extension-action=install-model]").disabled;'))
            tick('[data-extension-consent]')
            js('EfantasTaskExtensions.action("install-model",'+json.dumps(card['card_id'])+');return true;')
            check(language+' a direct action cannot send the hidden draft after the search', len(fixture.posts()) == start+1)
            pick('other.onnx'); tick('[data-extension-consent]'); fixture.error = None
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
            check(language+' explicit new visible selection is the file actually sent', fixture.posts()[-1][2]['file'] == 'other.onnx')
        report = {'passed': True, 'checks': checks, 'posts': len(fixture.posts()), 'searches': search_count(), 'scope': 'Shipped JS/CSS/catalog, actual Qt/WebChannel/native and synthetic loopback HTTP. No cloud API, models, capture, production service or user app.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n'); print(json.dumps({'passed': True, 'checks': len(checks)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed': False, 'checks': checks, 'error': str(error)},ensure_ascii=False,indent=2)+'\n'); raise
    finally:
        view.close(); view.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.doCleanups(); registration.APP.processEvents()


if __name__ == '__main__': main()
