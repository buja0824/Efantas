"""Offline Qt smoke for contract documents, without a server, model, or API key.

Run with an external timeout because a blocked Qt loop cannot run its own timer:
  QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
    timeout 90 python tests/desktop_preview/task_documents_ui_smoke.py --out /tmp/task-documents-ui

The optional --api-unavailable mode also exercises the server shell. It requires
the full app's QtMultimedia module, even though no camera or capture is started.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'task_documents_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contracts" / "v0" / "examples"
# The bundled examples are document data: the app shows their text as written
# (English since the contract examples moved to English on 11-08), so the
# checks read the expected request and decision evidence from the files.
EXAMPLE_REQUEST = json.loads((FIXTURES / "people.task.json").read_text(encoding="utf-8"))["request"]
OCCLUDED_REASON = json.loads((FIXTURES / "outfit_unknown.data.json").read_text(encoding="utf-8"))["items"][0]["reason"]
spec = importlib.util.spec_from_file_location("task_document_host", ROOT / "deploy/desktop_preview/launch.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--api-unavailable", action="store_true", help="Open the server shell against an isolated unavailable API.")
    args = parser.parse_args()
    if args.api_unavailable:
        try:
            from PySide6 import QtMultimedia  # noqa: F401: the existing source picker imports this module.
        except ImportError:
            parser.error("--api-unavailable requires the full app dependency PySide6.QtMultimedia; the offline smoke can run without this option.")
    output = args.out or Path(tempfile.mkdtemp(prefix="efantas-task-documents-"))
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    requests = []
    server = thread = None
    options = {"welcome": True}
    if args.api_unavailable:
        class UnavailableApi(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def respond(self):
                requests.append((self.command, self.path))
                body = b'{"error":"isolated unavailable test API"}'
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = respond

        server = ThreadingHTTPServer(("127.0.0.1", 0), UnavailableApi)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        options = {"api_url": "http://127.0.0.1:" + str(server.server_port)}
    window = host.PreviewWindow(korean_profile(output / "profile"), **options)
    # This test concerns document presentation, so skip the unrelated GPU probe.
    # Closing before the first event-loop turn also cancels the queued recheck.
    window.compatibility_client.close()
    window.show()
    checks = []

    def wait(predicate, seconds=12):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(40)
        raise AssertionError("UI condition did not become ready")

    def js(source):
        values = []
        wrapped = "JSON.stringify((()=>{try{return {value:(()=>{" + source + "})()}}catch(e){return {error:e.message}}})())"
        window.page.runJavaScript(wrapped, values.append)
        wait(lambda: bool(values))
        value = json.loads(values[0]) if values[0] else {}
        if value.get("error"):
            raise AssertionError(value["error"])
        return value.get("value")

    def check(name, value, **details):
        checks.append({"name": name, "ok": bool(value), **details})
        if not value:
            raise AssertionError(name)

    def click(selector):
        js("const el=document.querySelector(" + json.dumps(selector) + ");if(!el)throw Error('missing control');el.click();return true")

    def example(name):
        js("const catalog=document.querySelector('.td-catalog');if(catalog&&!catalog.open)catalog.querySelector('summary').click();return true")
        click('[data-task-doc="example"][data-example-id="' + name + '"]')
        wait(lambda: js("const s=EfantasDesktop.taskDocuments.snapshot();return s.status==='ready'&&s.selected===" + json.dumps(name)))

    def paste(text):
        js("if(!EfantasDesktop.taskDocuments.snapshot().pasteOpen)document.querySelector('[data-task-doc=toggle-paste]').click();return true")
        js("const input=document.querySelector('#task-doc-json');input.value=" + json.dumps(text) + ";input.dispatchEvent(new Event('input',{bubbles:true}));return true")
        click('[data-task-doc="inspect"]')
        wait(lambda: js("return ['ready','error'].includes(EfantasDesktop.taskDocuments.snapshot().status)"))

    try:
        wait(lambda: js("return !!window.EfantasDesktop?.ready"))
        expected_mode = "api" if args.api_unavailable else "welcome"
        check("correct app shell starts", js("return EfantasDesktop.mode===" + json.dumps(expected_mode)))
        check("document inspector is exposed in the app", js("return !!EfantasDesktop.taskDocuments"))
        check("document catalog stays lazy on the home screen", js("return EfantasDesktop.taskDocuments.snapshot().catalogStatus==='idle'"))
        for role in ("beginner", "general"):
            js("EfantasDesktop.workspace.select(" + json.dumps(role) + ");EfantasDesktop.workspace.menus(true);document.querySelector('[data-shell-section=research]').click();return true")
            wait(lambda:js("return !!document.querySelector('[data-route=task-documents]')?.getClientRects().length"))
            check(role + " can find documents through the research activity", js("return !!document.querySelector('[data-route=task-documents]')?.getClientRects().length"))
        for role in ("developer", "researcher"):
            js("EfantasDesktop.workspace.select(" + json.dumps(role) + ");EfantasDesktop.workspace.menus(false);document.querySelector('[data-shell-section=research]').click();return true")
            wait(lambda:js("return !!document.querySelector('[data-route=task-documents]')?.getClientRects().length"))
            check(role + " has document navigation in the research activity", js("return !!document.querySelector('[data-route=task-documents]')?.getClientRects().length"))
        click('[data-route="task-documents"]')
        wait(lambda: js("return EfantasDesktop.taskDocuments.snapshot().status==='ready'"))
        check("document route works without a ready backend", js(("return location.hash==='#task-documents'&&document.querySelector('#task-documents-view')&&document.querySelector('#route-label').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + '')))
        check("bundled examples are labelled as synthetic", js(("return document.querySelector('.td-notice.example')?.textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ")&&document.querySelector('.td-request')?.textContent===" + json.dumps(EXAMPLE_REQUEST) + '')))
        check("all contract example kinds are offered", js("return new Set(EfantasDesktop.taskDocuments.snapshot().examples.map(e=>e.kind)).size===6"))
        check("local inspector has no execution controls", js(("return ![...document.querySelectorAll('#task-documents-view button')].some(b=>" + 'new RegExp(' + _ko_json.dumps(_KO['pattern_004'], ensure_ascii=False) + ', "")' + '.test(b.textContent.trim()))')))

        example("people.plan.json")
        check("plan renders every block and explicit data edge", js("return document.querySelectorAll('.td-node').length===5&&document.querySelectorAll('.td-edges li').length===7&&[...document.querySelectorAll('.td-edges li')].some(e=>e.textContent.includes('src.frame')&&e.textContent.includes('cnt.frame'))"))
        check("readiness and quality remain separate", js(("const text=document.querySelector('.td-document').textContent;return text.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')&&text.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')&&text.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ')')))
        js("const details=document.querySelectorAll('.td-node details')[1];details.querySelector('summary').click();const catalog=document.querySelector('.td-catalog');if(catalog.open)catalog.querySelector('summary').click();return true")
        QTest.qWait(80)
        js("document.dispatchEvent(new Event('compatibility-changed'));return true")
        QTest.qWait(120)
        check("opened model parameters and closed catalog survive a refresh", js("return document.querySelectorAll('.td-node details')[1].open&&!document.querySelector('.td-catalog').open"))
        check("plan parameter text is readable", js("return document.querySelectorAll('.td-node details')[1].textContent.includes('score_min')"))

        example("people_zero.run.json")
        check("zero objects remains a successful completed count", js(("const badges=[...document.querySelectorAll('.td-document .td-badge')].map(e=>e.textContent);return document.querySelector('.td-count strong')?.textContent==='0'&&badges.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')&&badges.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
        for name, label in (("cancelling.run.json", _KO['text_010']), ("cancelled.run.json", _KO['text_011']), ("interrupted.run.json", _KO['text_012']), ("failed.run.json", _KO['text_013'])):
            example(name)
            check(name + " preserves its recorded execution state", js("return document.querySelector('.td-document .td-section .td-badge')?.textContent===" + json.dumps(label)))
        example("unreadable.data.json")
        check("unreadable OCR remains unknown with a reason", js(("const badges=[...document.querySelectorAll('.td-results .td-badge')].map(e=>e.textContent);return badges.includes(" + _ko_json.dumps(_KO['text_014'], ensure_ascii=False) + ')&&badges.includes(' + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + ')&&!badges.includes(' + _ko_json.dumps(_KO['text_016'], ensure_ascii=False) + ")&&document.querySelector('.td-results').textContent.includes('ocr_low_confidence')")))
        example("outfit_unknown.data.json")
        check("occluded attributes are not interpreted as false", js(("return document.querySelector('.td-results .td-badge')?.textContent===" + _ko_json.dumps(_KO['text_015'], ensure_ascii=False) + "&&document.querySelector('.td-results').textContent.includes(" + json.dumps(OCCLUDED_REASON) + ')')))
        example("people.evidence.json")
        check("evidence remains metadata without image or link requests", js("return document.querySelector('.td-document').textContent.includes('/api/v1/evidence/')&&!document.querySelector('.td-document img,.td-document video,.td-document a[href]')"))

        paste('{"spec_version":"efantas.task/v0"}')
        check("invalid schema shows an actionable error instead of a previous result", js("return EfantasDesktop.taskDocuments.snapshot().status==='error'&&document.querySelector('.td-error')?.textContent.includes('schema_validation_failed')&&!document.querySelector('.td-notice')"))
        paste((FIXTURES / "people.task.json").read_text(encoding="utf-8"))
        check("pasted valid document is distinguished from bundled examples", js(("return EfantasDesktop.taskDocuments.snapshot().status==='ready'&&document.querySelector('.td-notice.imported')?.textContent.includes(" + _ko_json.dumps(_KO['text_018'], ensure_ascii=False) + ")&&document.querySelector('.td-validation')?.textContent.includes(" + _ko_json.dumps(_KO['text_019'], ensure_ascii=False) + ')')))
        js("const input=document.querySelector('#task-doc-json');input.value+=' broken';input.dispatchEvent(new Event('input',{bubbles:true}));return true")
        check("editing a checked document invalidates the displayed result", js(("return !EfantasDesktop.taskDocuments.snapshot().document&&!document.querySelector('.td-validation')&&!document.querySelector('.td-dirty').hidden&&document.querySelector('.td-dirty').textContent.includes(" + _ko_json.dumps(_KO['text_020'], ensure_ascii=False) + ')')))
        paste((FIXTURES / "people.task.json").read_text(encoding="utf-8"))
        js("const input=document.querySelector('#task-doc-json');window.savedDocumentInput=input;input.focus();input.setSelectionRange(11,25);document.dispatchEvent(new Event('compatibility-changed'));return true")
        QTest.qWait(120)
        check("an unrelated redraw preserves pasted text and cursor", js("const input=document.querySelector('#task-doc-json');return input===savedDocumentInput&&document.activeElement===input&&input.selectionStart===11&&input.selectionEnd===25&&input.value===EfantasDesktop.taskDocuments.snapshot().text"))
        js("location.hash='home';return true")
        wait(lambda: js("return !document.querySelector('#task-documents-view')"))
        click('[data-route="task-documents"]')
        wait(lambda: js("return !!document.querySelector('#task-documents-view')"))
        check("leaving and returning retains the draft in this window", js(("return document.querySelector('#task-doc-json').value===EfantasDesktop.taskDocuments.snapshot().text&&document.querySelector('.td-request').textContent===" + json.dumps(EXAMPLE_REQUEST) + '')))

        partial = json.loads((FIXTURES / "people_zero.run.json").read_text(encoding="utf-8"))
        partial["state"] = "cancelled"
        partial["cancellation_reason"] = "user_requested"
        partial["result"]["complete"] = False
        partial["result"]["data"]["items"][0]["complete"] = False
        paste(json.dumps(partial, ensure_ascii=False))
        check("a partial count is not presented as complete", js(("const badges=[...document.querySelectorAll('.td-document .td-badge')].map(e=>e.textContent);return badges.includes(" + _ko_json.dumps(_KO['text_021'], ensure_ascii=False) + ')&&badges.includes(' + _ko_json.dumps(_KO['text_022'], ensure_ascii=False) + ')&&badges.includes(' + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ')&&!badges.includes(' + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ')')))
        injection = json.loads((FIXTURES / "people.task.json").read_text(encoding="utf-8"))
        injection["request"] = '<img id="task-document-injection" src="https://example.invalid/image" onerror="window.taskDocumentInjected=true">'
        paste(json.dumps(injection, ensure_ascii=False))
        check("imported strings are text instead of executable HTML", js("return !window.taskDocumentInjected&&!document.querySelector('#task-document-injection')&&document.querySelector('.td-request').textContent.includes('<img id=')"))

        example("people.plan.json")
        js("document.querySelector('.td-catalog').open=false;document.querySelector('.td-document').scrollIntoView({block:'start'});return true")
        window.view.grab().save(str(output / "task-documents.png"))
        js("document.querySelector('.td-graph').closest('.td-section').scrollIntoView({block:'start'});return true")
        window.view.grab().save(str(output / "task-documents-blocks.png"))
        window.resize(850, 720)
        QTest.qWait(180)
        check("document view fits a narrow window without horizontal page scroll", js("const main=document.querySelector('#main'),view=document.querySelector('#task-documents-view');return main.scrollWidth<=main.clientWidth+1&&view.scrollWidth<=view.clientWidth+1"))
        window.view.grab().save(str(output / "task-documents-narrow.png"))
        check("no renderer errors", not window.page.console_errors, errors=window.page.console_errors)
        check("no remote renderer request", not window.interceptor.blocked, blocked=window.interceptor.blocked)
        # --api-unavailable: the shell's common-analysis readers ask the unavailable API
        # for /api/v1/capabilities; no document, task or run goes to the v1 API.
        check("no API command or v0 backend request", all(method == "GET" and (not path.startswith("/api/v1/") or path == "/api/v1/capabilities") for method, path in requests), requests=requests)
    except Exception as error:
        checks.append({"name": "harness", "ok": False, "error": str(error)})
        window.view.grab().save(str(output / "failure.png"))
    finally:
        window.exit_approved = True
        window.close()
        app.processEvents()
        if server:
            server.shutdown()
            server.server_close()
            thread.join(2)
    result = {"passed": all(item["ok"] for item in checks), "checks": checks, "mode": "api-unavailable" if args.api_unavailable else "welcome", "output": str(output)}
    (output / "task-documents-ui.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
