"""Shipped model UI + actual WebChannel/native transport, with synthetic HTTP only."""
from __future__ import annotations
import argparse
import copy
import json
from pathlib import Path
import tempfile
import time

from qt_test_isolation import isolate_qt_paths
from PySide6.QtCore import QCoreApplication, QEvent, QFile, QIODevice, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage
import task_extensions_model_registration_test as registration
import identity_license_2_test as native

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / 'deploy/ops_web/static/desktop'


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--out', type=Path)
    out = parser.parse_args().out or Path(tempfile.mkdtemp(prefix='efantas-safetensors-ui-'))
    out.mkdir(parents=True, exist_ok=True); isolate_qt_paths(out / 'qt-isolation')
    fixture = registration.ModelRegistrationHTTPTest('test_sync_server_file_plural_is_confirmed_without_replay_or_local_path_expansion')
    fixture.setUp()
    fixture.photos.state['capabilities']['model_library'] = {'license_notice': {'ack': {'forms': ['object', 'list']}}}
    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):
            print('JS', str(message)[:300], line, flush=True)
    view = QWebEngineView(); view.setPage(Page(view)); view.resize(980, 860)
    channel = QWebChannel(view.page()); channel.registerObject('taskExtensions', fixture.bridge); view.page().setWebChannel(channel)
    script = (DESKTOP / 'task-extensions.js').read_text()
    resource = QFile(':/qtwebchannel/qwebchannel.js'); assert resource.open(QIODevice.OpenModeFlag.ReadOnly)
    webchannel = bytes(resource.readAll()).decode(); resource.close()
    html = '<!doctype html><html><head><style>' + (DESKTOP / 'task-extensions.css').read_text() + '</style></head><body><main id="task-extensions-panel"></main><script>' + webchannel + '</script><script>' + '\n'.join((DESKTOP / name).read_text() for name in ('locales/en.js', 'locales/ko.js', 'locales/catalog.js')) + '</script><script>let fixtureLanguage="ko";globalThis.EfantasLocale={t(key,values={},fallback){const s=EfantasLocaleCatalog.messages[key]?.[fixtureLanguage]??fallback;return s.replace(/\\{([A-Za-z0-9_]+)\\}/g,(all,k)=>values[k]??all);}};</script><script>' + script + '\nnew QWebChannel(qt.webChannelTransport,channel=>{EfantasTaskExtensions.install(channel.objects);globalThis.fixtureReady=true;});</script></body></html>'
    loaded = []; view.loadFinished.connect(loaded.append)
    html_path = out / 'fixture.html'; html_path.write_text(html, encoding='utf-8')
    view.load(QUrl.fromLocalFile(str(html_path.resolve()))); view.show()
    def wait(predicate, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate(): return
            QTest.qWait(25)
        raise AssertionError('Qt/WebChannel fixture did not become ready')
    def js(source):
        values = []; view.page().runJavaScript('JSON.stringify((()=>{'+source+'})())', values.append); wait(lambda: bool(values))
        return json.loads(values[0])
    checks = []
    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value: raise AssertionError(name)
    def tick(selector):
        return js('const e=document.querySelector('+json.dumps(selector)+');if(!e)throw Error("missing checkbox");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
    def click_install():
        js('document.querySelector("[data-extension-action=install-model]").click();return true;')
    try:
        wait(lambda: bool(loaded)); check('local shipped model renderer loads', loaded[-1]); wait(lambda: js('return !!globalThis.fixtureReady;'))
        for language in ('ko', 'en'):
            for kind in ('copyleft', 'unclear'):
                label = language + '-' + kind; before = native.notice('safetensors', kind)
                before['text'] = 'Original — '+kind+'\n  <no markup> 🧪'
                card = {'card_id': 'hf:fixture/'+label, 'hf_id': 'fixture/'+label, 'source': 'hf', 'format': 'safetensors',
                        'runnable': True, 'revision': 'before', 'license_notice': copy.deepcopy(before),
                        'labels': ['LABEL_0'], 'label_map_suggestion': {'LABEL_0': 'pothole'}}
                before['target']['hf_id'] = card['hf_id']; card['license_notice'] = copy.deepcopy(before)
                fixture.bridge.state.update(concept='pothole', candidates=[card], detectors=[], model_review=None, error=None)
                fixture.bridge._model_notices.clear(); fixture.bridge._model_scope = None
                fixture.error = None; native.ext._locale.set_language(language)
                js('fixtureLanguage='+json.dumps(language)+';return true;'); fixture.bridge._emit()
                wait(lambda: js('return EfantasTaskExtensions.snapshot().state.candidates?.[0]?.card_id=== '+json.dumps(card['card_id'])+';'))
                wait(lambda: not fixture.bridge._pending and fixture.bridge._command is None
                     and js('const s=EfantasTaskExtensions.snapshot().state;return s.can_write&&!s.busy;'))
                js('document.querySelector("#task-model-library").open=true;return true;')
                check(label+' renders one original non-ONNX license notice', js('return document.querySelectorAll(".te-license-notice").length===1 && document.querySelector(".te-notice-original").textContent=== '+json.dumps(before['text'])+';'))
                check(label+' renders the actual current-language confirmation label', js('return document.querySelector(".te-license-notice label span").textContent===EfantasLocaleCatalog.messages["te.model.terms_ack"][fixtureLanguage];'))
                tick('[data-extension-consent]')
                check(label+' download permission alone does not enable install', js('return document.querySelector("[data-extension-action=install-model]").disabled;'))
                check(label+' notice text stays escaped', js('return !document.querySelector(".te-license-notice no");'))
                tick('[data-extension-notice]')
                check(label+' explicit notice check enables install', js('return !document.querySelector("[data-extension-action=install-model]").disabled;'))
                start = len(fixture.posts())
                # The repository changes after the search. The response replaces
                # the stale card notice; no second POST occurs until another click.
                after = copy.deepcopy(before); after['target']['revision'] = 'after'
                fixture.error = {'code': 'consent_required', 'message': 'Synthetic current revision notice',
                                 'details': {'consent_key': after['consent_key'], 'notice': after}}
                click_install(); wait(lambda: len(fixture.posts()) == start + 1 and not fixture.bridge.state['busy'])
                wait(lambda: js('return EfantasTaskExtensions.snapshot().state.error?.code==="consent_required";'))
                check(label+' current server revision replaces stale notice without duplication', js('const rows=document.querySelectorAll("[data-extension-notice]");return rows.length===1&&JSON.parse(rows[0].getAttribute("data-extension-notice"))[1].target.revision==="after";'))
                check(label+' changed revision revokes the original confirmation', js('return !document.querySelector("[data-extension-notice]").checked && document.querySelector("[data-extension-action=install-model]").disabled;'))
                check(label+' server rejection is not automatically replayed', len(fixture.posts()) == start + 1)
                tick('[data-extension-consent]'); tick('[data-extension-notice]'); fixture.error = None; click_install()
                wait(lambda: len(fixture.posts()) == start + 2 and bool(fixture.bridge.state['detectors']) and not fixture.bridge.state['busy'])
                body = fixture.posts()[-1][2]
                check(label+' actual WebChannel retry sends exact version target and raw UTF8 digest', body['consent'][after['consent_key']] == native.ack(after))
                check(label+' safetensors sends label mapping without an ONNX filename', body['label_map'] == {'LABEL_0': 'pothole'} and 'file' not in body)
                check(label+' native registration finishes without stale-consent loop', fixture.bridge.state['error'] is None and not fixture.bridge._uncertain)
                view.grab().save(str(out/(label+'.png')))
        report = {'passed': True, 'checks': checks, 'check_count': len(checks), 'posts': len(fixture.posts()),
                  'scope': 'Shipped local renderer, actual WebChannel and Qt native synthetic loopback HTTP. Four KO/EN x license-kind cases. No backend implementation, model file, external API, production service or user app is used.'}
        (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n'); print(json.dumps({'passed': True, 'checks': len(checks)}))
    except BaseException as error:
        (out/'summary.json').write_text(json.dumps({'passed': False, 'checks': checks, 'error': str(error)},ensure_ascii=False,indent=2)+'\n')
        raise
    finally:
        view.close(); view.deleteLater(); QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.doCleanups(); registration.APP.processEvents()


if __name__ == '__main__': main()
