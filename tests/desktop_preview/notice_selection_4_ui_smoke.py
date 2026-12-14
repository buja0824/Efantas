"""Pinned default changes and visible file selection through actual Qt/WebChannel."""
from __future__ import annotations
import argparse
import copy
import hashlib
import io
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
    out = parser.parse_args().out or Path(tempfile.mkdtemp(prefix='efantas-default-change-ui-'))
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
    fixture.install_rule = None
    original_post = fixture.server.RequestHandlerClass.do_POST
    def fixture_post(handler):
        raw = handler.rfile.read(int(handler.headers.get('Content-Length', 0)))
        body = json.loads(raw)
        if fixture.install_rule:
            fixture.error = fixture.install_rule(body)
        handler.rfile = io.BytesIO(raw)
        return original_post(handler)
    fixture.server.RequestHandlerClass.do_POST = fixture_post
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
                      'target': {'hf_id': 'fixture/default/'+language, 'revision': 'fixture-r1', 'file': 'old-default.onnx'},
                      'text': 'Exact old-file terms  \n<literal> '+language}
            after = {**before, 'target': {**before['target'], 'revision': 'fixture-r2', 'file': 'new-default.onnx'},
                     'text': 'Exact new-file terms  \n<literal> '+language}
            card = {'card_id': 'hf:fixture/default/'+language, 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'revision': 'fixture-r1', 'onnx': {'file': 'old-default.onnx', 'files': [{'file': 'old-default.onnx', 'mb': 1}]},
                    'license_notice': before}
            setup(card, language); start = len(fixture.posts()); searches = search_count()
            def changed_default(body):
                # The current synthetic repository has removed the old default.
                # A missing filename would mean the new default, independently
                # of the client's old search card. An explicit old filename must
                # instead receive the current file list.
                if body.get('file') == 'old-default.onnx':
                    return {'code': 'file_required', 'message': 'Pinned file no longer exists in the current revision.',
                            'details': {'files': [{'file': 'new-default.onnx', 'mb': 2}]}}
                if body.get('file') not in (None, 'new-default.onnx'):
                    return {'code': 'bad_request', 'message': 'Unexpected fixture filename.'}
                if body.get('consent', {}).get(after['consent_key']) != ack(after):
                    return {'code': 'consent_required', 'message': 'Current selected file terms',
                            'details': {'consent_key': after['consent_key'], 'notice': copy.deepcopy(after)}}
                return None
            fixture.install_rule = changed_default
            request = {'card_id': card['card_id'], 'concept': 'pothole',
                       'consent': {'download': True, before['consent_key']: ack(before)}}
            fixture.bridge.installModel(json.dumps(request)); wait(lambda: settled(start+1))
            wait(lambda: choices() == ['new-default.onnx'])
            check(language+' omitted input is pinned to the actual old search-card filename', fixture.posts()[-1][2].get('file') == 'old-default.onnx')
            check(language+' changed repository default returns file_required instead of silently switching files', error_is('file_required') and fixture.bridge.state['model_review']['file'] == 'old-default.onnx')
            check(language+' missing pinned file is visible and installation is blocked', js('return document.querySelector(".te-file-picker").textContent.includes(EfantasLocaleCatalog.messages["te.onnx.file_changed"][fixtureLanguage])&&!document.querySelector("[data-extension-action=onnx-file][aria-pressed=true]")&&document.querySelector("[data-extension-action=install-model]").disabled;'))
            check(language+' no unrelated new-file notice is hidden in native requirements', all(n.get('target', {}).get('file') == 'old-default.onnx' for n in fixture.bridge.state['model_review']['notices']))
            check(language+' changed default is not automatically downloaded or searched', len(fixture.posts()) == start+1 and search_count() == searches)
            pick('new-default.onnx'); tick('[data-extension-consent]')
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
            wait(lambda: js('return document.querySelectorAll("[data-extension-notice]").length===1;'))
            check(language+' explicit current-file selection sends its exact filename', fixture.posts()[-1][2]['file'] == 'new-default.onnx')
            check(language+' new-file notice is visible verbatim with its exact new target', js('return document.querySelector(".te-notice-original").textContent;') == after['text'] and fixture.bridge.state['model_review']['notices'] == [after])
            check(language+' new-file terms need an explicit new confirmation without replay', js('return !document.querySelector("[data-extension-notice]").checked&&document.querySelector("[data-extension-action=install-model]").disabled;') and len(fixture.posts()) == start+2)
            tick('[data-extension-consent]')
            js('EfantasTaskExtensions.action("install-model",'+json.dumps(card['card_id'])+');return true;')
            check(language+' incomplete current-file confirmation never sends another request', len(fixture.posts()) == start+2)
            tick('[data-extension-notice]'); tick('[data-extension-consent]')
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+3))
            check(language+' explicit current-file confirmation finishes without a new search', fixture.posts()[-1][2]['file'] == 'new-default.onnx' and fixture.posts()[-1][2]['consent'][after['consent_key']] == ack(after) and fixture.bridge.state['error'] is None and not fixture.bridge.state['model_review'] and search_count() == searches)

            fixture.install_rule = None; fixture.error = None
            names = ['visible-'+str(index).zfill(2)+'.onnx' for index in range(1,13)] + ['hidden-13.onnx']
            card = {'card_id': 'hf:fixture/visible/'+language, 'source': 'hf', 'format': 'onnx', 'runnable': True,
                    'revision': 'fixture-r1', 'onnx': {'file': names[1], 'files': [{'file': name, 'mb': 1} for name in names[1:]]}}
            setup(card, language); start = len(fixture.posts()); searches = search_count()
            pick('hidden-13.onnx')
            check(language+' previously selected thirteenth file was a visible explicit choice', js('return document.querySelector("[data-extension-action=onnx-file][aria-pressed=true]")?.textContent.includes("hidden-13.onnx");'))
            fixture.search_card = copy.deepcopy(card); fixture.search_card['onnx']['files'] = [{'file': name, 'mb': 1} for name in names[:12]]
            fixture.search_error = None; input_concept('pothole'); click('[data-extension-action=search-models]')
            wait(lambda: search_count() == searches+1 and ready() and len(fixture.bridge.state['candidates']) == 1)
            wait(lambda: choices() == names[:12])
            check(language+' accepted search shows only the current twelve choices', choices() == names[:12] and 'hidden-13.onnx' not in choices())
            check(language+' invisible retained draft is marked missing with no pressed file', js('return EfantasTaskExtensions.snapshot().draft.files.get('+json.dumps(card['card_id'])+')==="hidden-13.onnx"&&!document.querySelector("[data-extension-action=onnx-file][aria-pressed=true]")&&document.querySelector(".te-file-picker").textContent.includes(EfantasLocaleCatalog.messages["te.onnx.file_changed"][fixtureLanguage]);'))
            tick('[data-extension-consent]')
            js('EfantasTaskExtensions.action("install-model",'+json.dumps(card['card_id'])+');return true;')
            check(language+' hidden selection cannot install even when the server would still accept it', len(fixture.posts()) == start and js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
            check(language+' direct option generation also rejects the hidden selection', js('try{EfantasTaskExtensions.modelOptions('+json.dumps(card['card_id'])+',EfantasTaskExtensions.snapshot().state.candidates[0]);return false;}catch(error){return error.message.includes("selected ONNX file");}'))
            pick(names[11]); tick('[data-extension-consent]')
            check(language+' choosing a current visible file alone does not download it', len(fixture.posts()) == start)
            click('[data-extension-action=install-model]'); wait(lambda: settled(start+1))
            check(language+' explicit confirmation sends the pressed visible file and never the hidden draft', fixture.posts()[-1][2]['file'] == names[11] and fixture.bridge.state['error'] is None)
        report = {'passed': True, 'checks': checks, 'posts': len(fixture.posts()), 'searches': search_count(), 'scope': 'Shipped JS/CSS/catalog, actual Qt/WebChannel/native and synthetic loopback HTTP. Changed default and truncated visible file list; no real Hub, models, cloud API, capture, production service or user app.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n'); print(json.dumps({'passed': True, 'checks': len(checks)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed': False, 'checks': checks, 'error': str(error)},ensure_ascii=False,indent=2)+'\n'); raise
    finally:
        view.close(); view.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.doCleanups(); registration.APP.processEvents()


if __name__ == '__main__': main()
