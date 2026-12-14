"""Capped current defaults and format-specific notices through actual Qt/WebChannel."""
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
    parser.add_argument('--scenario', choices=('all', 'capped', 'format'), default='all')
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-model-choices-ui-'))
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

    def notice(card_id, file, revision='fixture-r1', text='Exact synthetic model terms'):
        return {'version': 'fixture-v1', 'kind': 'copyleft', 'consent_key': 'license_notice_copyleft',
                'license': 'AGPL-3.0', 'file_license': None,
                'target': {'hf_id': card_id.removeprefix('hf:'), 'revision': revision, 'file': file},
                'text': text + '  \n<literal> 🧪'}

    def capped_card(key, terms):
        return {'card_id': key, 'source': 'hf', 'format': 'onnx', 'runnable': True, 'revision': 'fixture-r1',
                'onnx': {'file': 'model.onnx',
                         'files': [{'file': 'checkpoints/epoch_'+str(i).zfill(2)+'.onnx', 'mb': i} for i in range(1, 13)],
                         'more_files': 1}, 'license_notice': copy.deepcopy(terms)}

    def file_terms_rule(expected_file, terms):
        def rule(body):
            if body.get('file') != expected_file:
                return {'code': 'bad_request', 'message': 'Unexpected synthetic fixture filename.'}
            if body.get('consent', {}).get(terms['consent_key']) != ack(terms):
                return {'code': 'consent_required', 'message': 'Current synthetic terms',
                        'details': {'notice': copy.deepcopy(terms), 'consent_key': terms['consent_key']}}
            return None
        return rule

    def search(card):
        fixture.search_card = copy.deepcopy(card); fixture.search_error = None
        count = search_count(); input_concept('pothole'); click('[data-extension-action=search-models]')
        wait(lambda: search_count() == count + 1 and ready() and len(fixture.bridge.state['candidates']) == 1)
        wait(lambda: js('const c=EfantasTaskExtensions.snapshot().state.candidates?.[0];return c?.card_id===' + json.dumps(card['card_id'])
                        + '&&c?.format===' + json.dumps(card['format']) + '&&c?.revision===' + json.dumps(card['revision']) + ';'))
        return count

    def pressed():
        return js('const e=document.querySelector("[data-extension-action=onnx-file][aria-pressed=true]");return e?JSON.parse(e.dataset.value)[1]:null;')

    def warning_shown():
        return js('return !!document.querySelector(".te-file-picker")?.textContent.includes(EfantasLocaleCatalog.messages["te.onnx.file_changed"][fixtureLanguage]);')

    def finish_with_terms(start, file, terms, label):
        tick('[data-extension-consent]'); tick('[data-extension-notice]')
        click('[data-extension-action=install-model]'); wait(lambda: settled(start + 1))
        body = fixture.posts()[-1][2]
        check(label + ' registration uses the selected file and exact bound notice', body.get('file') == file
              and body['consent'][terms['consent_key']] == ack(terms)
              and fixture.bridge.state['error'] is None and fixture.bridge.state['model_review'] is None)

    try:
        wait(lambda: bool(loaded)); check('shipped model renderer loads', loaded[-1]); wait(lambda: js('return !!globalThis.fixtureReady;'))
        for language in ('ko', 'en'):
            if args.scenario in ('all', 'capped'):
                key = 'hf:fixture/capped/' + language
                terms = notice(key, 'model.onnx', text='Current capped default '+language)
                card = capped_card(key, terms)
                setup(card, language); fixture.install_rule = file_terms_rule('model.onnx', terms)
                start = len(fixture.posts()); count = search_count()
                expected = [row['file'] for row in card['onnx']['files']] + ['model.onnx']
                check(language+' valid current default is visible after the twelve enumerated files', choices() == expected)
                check(language+' current default outside the capped list is pressed without a stale-file warning', pressed() == 'model.onnx' and not warning_shown())
                check(language+' current default notice is displayed verbatim', js('return document.querySelector(".te-notice-original").textContent;') == terms['text'])
                tick('[data-extension-consent]')
                check(language+' current default still requires its explicit notice acknowledgment', js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
                js('EfantasTaskExtensions.action("install-model",'+json.dumps(key)+');return true;')
                check(language+' no automatic or incomplete registration occurs', len(fixture.posts()) == start and search_count() == count)
                finish_with_terms(start, 'model.onnx', terms, language+' capped default')

                key = 'hf:fixture/stale/' + language
                terms = notice(key, 'model.onnx', text='Current default after old selection '+language)
                current = capped_card(key, terms)
                old = copy.deepcopy(current); old['revision'] = 'fixture-r0'
                old['onnx'] = {'file': 'former.onnx', 'files': [{'file': 'former.onnx', 'mb': 1}, {'file': 'former-alternate.onnx', 'mb': 2}], 'more_files': 0}
                old['license_notice'] = notice(key, 'former.onnx', 'fixture-r0', 'Former file terms '+language)
                setup(old, language); fixture.install_rule = file_terms_rule('model.onnx', terms)
                pick('former.onnx'); start = len(fixture.posts()); search(current)
                wait(lambda: choices() == [row['file'] for row in current['onnx']['files']] + ['model.onnx'])
                check(language+' new current default is visible but does not overwrite the old explicit draft', js('return EfantasTaskExtensions.snapshot().draft.files.get('+json.dumps(key)+')==="former.onnx";') and pressed() is None and warning_shown())
                tick('[data-extension-consent]')
                js('EfantasTaskExtensions.action("install-model",'+json.dumps(key)+');return true;')
                check(language+' old hidden draft remains blocked despite the added current default', len(fixture.posts()) == start and js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
                check(language+' options cannot serialize the old hidden draft', js('try{EfantasTaskExtensions.modelOptions('+json.dumps(key)+',EfantasTaskExtensions.snapshot().state.candidates[0]);return false;}catch(error){return true;}'))
                pick('model.onnx')
                check(language+' visible current-default reselection alone does not install', pressed() == 'model.onnx' and not warning_shown() and len(fixture.posts()) == start)
                finish_with_terms(start, 'model.onnx', terms, language+' current default after manual reselection')

                key = 'hf:fixture/authoritative/' + language
                terms = notice(key, 'model.onnx', text='Old capped-card default '+language)
                replacement = notice(key, 'replacement.onnx', 'fixture-r2', 'Current replacement terms '+language)
                current = capped_card(key, terms)
                setup(current, language); start = len(fixture.posts())
                def removed_default(body):
                    if body.get('file') == 'model.onnx':
                        return {'code': 'file_required', 'message': 'Current repository no longer includes the old default.',
                                'details': {'files': [{'file': 'replacement.onnx', 'mb': 2}]}}
                    return file_terms_rule('replacement.onnx', replacement)(body)
                fixture.install_rule = removed_default
                tick('[data-extension-consent]'); tick('[data-extension-notice]')
                click('[data-extension-action=install-model]'); wait(lambda: settled(start+1))
                wait(lambda: choices() == ['replacement.onnx'])
                check(language+' authoritative current file list never resurrects the capped-card default', choices() == ['replacement.onnx'] and pressed() is None and warning_shown())
                tick('[data-extension-consent]')
                js('EfantasTaskExtensions.action("install-model",'+json.dumps(key)+');return true;')
                check(language+' removed current default stays blocked until manual replacement choice', len(fixture.posts()) == start+1 and js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
                pick('replacement.onnx'); tick('[data-extension-consent]')
                click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
                check(language+' replacement notice is exact and requires a new explicit check', js('return document.querySelector(".te-notice-original").textContent;') == replacement['text']
                      and js('return !document.querySelector("[data-extension-notice]").checked&&document.querySelector("[data-extension-action=install-model]").disabled;'))
                finish_with_terms(start+2, 'replacement.onnx', replacement, language+' authoritative replacement')

            if args.scenario in ('all', 'format'):
                key = 'hf:fixture/format/' + language
                old_terms = notice(key, 'old.onnx', 'fixture-r0', 'Original ONNX terms '+language)
                old = {'card_id': key, 'source': 'hf', 'format': 'onnx', 'runnable': True, 'revision': 'fixture-r0',
                       'onnx': {'file': 'old.onnx', 'files': [{'file': 'old.onnx', 'mb': 1}, {'file': 'other.onnx', 'mb': 2}]},
                       'license_notice': old_terms}
                setup(old, language); pick('old.onnx')
                before = notice(key, 'model.safetensors', 'fixture-r1', 'Search safetensors terms '+language)
                after = notice(key, 'model.safetensors', 'fixture-r2', 'Current server safetensors terms '+language)
                current = {'card_id': key, 'source': 'hf', 'format': 'safetensors', 'runnable': True, 'revision': 'fixture-r1',
                           'labels': ['LABEL_0'], 'label_map_suggestion': {'LABEL_0': 'pothole'}, 'license_notice': before}
                fixture.install_rule = None; search(current)
                check(language+' format transition leaves the old ONNX draft for this regression scene', js('return EfantasTaskExtensions.snapshot().draft.files.get('+json.dumps(key)+')==="old.onnx";'))
                check(language+' safetensors options do not serialize the old ONNX filename', js('return !Object.hasOwn(EfantasTaskExtensions.modelOptions('+json.dumps(key)+',EfantasTaskExtensions.snapshot().state.candidates[0]),"file");'))
                start = len(fixture.posts()); count = search_count()
                def current_safetensors(body):
                    if 'file' in body:
                        return {'code': 'bad_request', 'message': 'Safetensors must not contain an ONNX filename.'}
                    if body.get('consent', {}).get(after['consent_key']) != ack(after):
                        return {'code': 'consent_required', 'message': 'Current safetensors revision terms',
                                'details': {'notice': copy.deepcopy(after), 'consent_key': after['consent_key']}}
                    return None
                fixture.install_rule = current_safetensors
                tick('[data-extension-consent]'); tick('[data-extension-notice]')
                click('[data-extension-action=install-model]'); wait(lambda: settled(start+1))
                check(language+' first safetensors request is fileless and carries the displayed search notice', 'file' not in fixture.posts()[-1][2] and fixture.posts()[-1][2]['consent'][before['consent_key']] == ack(before))
                check(language+' newer safetensors server notice is visible despite the retained ONNX draft', js('return document.querySelectorAll(".te-license-notice").length===1&&document.querySelector(".te-notice-original").textContent=== '+json.dumps(after['text'])+';'))
                check(language+' newer safetensors notice revokes the old confirmation without automatic replay', js('return !document.querySelector("[data-extension-notice]").checked&&document.querySelector("[data-extension-action=install-model]").disabled;') and len(fixture.posts()) == start+1)
                tick('[data-extension-consent]')
                js('EfantasTaskExtensions.action("install-model",'+json.dumps(key)+');return true;')
                check(language+' incomplete safetensors confirmation stays blocked', len(fixture.posts()) == start+1)
                tick('[data-extension-notice]'); tick('[data-extension-consent]')
                click('[data-extension-action=install-model]'); wait(lambda: settled(start+2))
                body = fixture.posts()[-1][2]
                check(language+' explicit current safetensors confirmation finishes without new search or ONNX filename', 'file' not in body
                      and body['consent'][after['consent_key']] == ack(after) and body['label_map'] == {'LABEL_0': 'pothole'}
                      and fixture.bridge.state['error'] is None and fixture.bridge.state['model_review'] is None and search_count() == count)
        report = {'passed': True, 'scenario': args.scenario, 'checks': checks, 'posts': len(fixture.posts()), 'searches': search_count(),
                  'scope': 'Shipped JS/CSS/catalog, actual Qt/WebChannel/native and synthetic loopback HTTP; KO/EN capped default, stale draft, authoritative file list and ONNX-to-safetensors current notice. No real Hub/models/cloud/capture/production/user app.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n'); print(json.dumps({'passed': True, 'checks': len(checks)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed': False, 'scenario': args.scenario, 'checks': checks, 'error': str(error)},ensure_ascii=False,indent=2)+'\n'); raise
    finally:
        view.close(); view.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.doCleanups(); registration.APP.processEvents()


if __name__ == '__main__': main()
