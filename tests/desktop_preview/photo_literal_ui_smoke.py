"""Real Qt DOM/copy-helper checks for exact task text; no HTTP or app process."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile
import time

from qt_test_isolation import isolate_qt_paths
from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / 'deploy/ops_web/static/desktop'


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--out', type=Path)
    out = parser.parse_args().out or Path(tempfile.mkdtemp(prefix='efantas-photo-literal-ui-'))
    out.mkdir(parents=True, exist_ok=True); isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([]); view = QWebEngineView(); view.resize(1120, 900)
    request = 'Find — A–B\n  <img src=x>  '
    concept = '  A–B — C\n<model>  '; value = ' A—B–C\n  <script> &  '
    task = {'task_id':'task', 'request':request, 'roles':[{'role_id':'target','concept':concept}],
            'conditions':[{'condition_id':'text','role_id':'target','kind':'text','operator':'contains','value':value}],
            'output':{'kind':'matches','role_id':'target'}, 'match':{'semantics':'strict','expr':{'op':'condition','condition_id':'text'}}}
    sha = 'a' * 64
    interpretation = {'unexpressed':[' Part — A–B\n  <span>  '],
                      'unexpressed_hints':[{'kind':'maybe_in_text_condition','condition_id':'text','role_id':'target',
                        'concept':concept,'operator':'contains','value':value,'task_sha256':sha}]}
    plan = {'plan_id':'plan', 'plan_revision':1, 'nodes':[{'node_id':'n1', 'block':'detect',
            'params':{'label':'A—B', 'path':'/fixture/a—b.onnx'}}], 'edges':[], 'licenses':[]}
    script = (DESKTOP / 'photo-tasks.js').read_text()
    payload = json.dumps({'task':task,'interpretation':interpretation,'plan':plan}, ensure_ascii=False).replace('<','\\u003c')
    html = '<!doctype html><html><head><style>' + (DESKTOP / 'photo-tasks.css').read_text() + '</style></head><body><main id="output" class="photo-tasks"></main><pre id="unmarked-raw">A—B</pre><p id="regular-prose">A—B</p><script>' + script + '\nconst fixture=' + payload + ';document.querySelector("#output").innerHTML=EfantasPhotoTasks.renderTask(fixture.task,fixture.interpretation,"researcher","' + sha + '")+EfantasPhotoTasks.renderPlan(fixture.plan);</script><script>' + (DESKTOP / 'display-copy.js').read_text() + '</script></body></html>'
    loaded = []; view.loadFinished.connect(loaded.append); view.setHtml(html, QUrl('about:blank')); view.show()
    def wait(predicate):
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if predicate(): return
            QTest.qWait(30)
        raise AssertionError('Qt DOM did not become ready')
    def js(source):
        results=[]; view.page().runJavaScript('JSON.stringify((()=>{'+source+'})())',results.append); wait(lambda:bool(results))
        return json.loads(results[0])
    checks=[]
    def check(name, ok):
        checks.append({'name':name,'ok':bool(ok)})
        if not ok: raise AssertionError(name)
    try:
        wait(lambda:bool(loaded)); check('local renderer loads without HTTP', loaded[-1])
        QTest.qWait(100)
        for selector, expected, label in [('.pt-request',request,'request'),('.pt-card > strong',concept,'role'),
                ('[data-task-condition-value]',value,'condition value'),
                ('.pt-condition-hints article > p > span',interpretation['unexpressed'][0],'hint request'),
                ('.pt-condition-hints dd',concept,'hint role')]:
            observed = js('const e=document.querySelector('+json.dumps(selector)+');return {text:e?.textContent,white:e?getComputedStyle(e).whiteSpace:null};')
            check(label+' survives real display-copy unchanged',observed['text']==expected)
            check(label+' preserves rendered whitespace',observed['white']=='pre-wrap')
        check('HTML-looking data never creates elements',js('return !document.querySelector("#output img,#output model,#output script")'))
        check('hint warning remains visible',js('return !!document.querySelector(".pt-interpretation-warnings")&&!!document.querySelector("[data-unexpressed-hint]")'))
        for name in ('task', 'plan'):
            selector = '[data-photo-disclosure="' + name + '-json"] pre'
            observed = js('const e=document.querySelector('+json.dumps(selector)+');return {text:e?.textContent,preserve:e?.hasAttribute("data-preserve-text")};')
            check(name+' raw JSON bypasses prose rewriting', observed['preserve'])
            check(name+' raw JSON retains exact values through actual display-copy', json.loads(observed['text']) == (task if name == 'task' else plan))
        check('all preformatted code remains exact even without an explicit marker', js('return document.querySelector("#unmarked-raw").textContent==="A—B"'))
        check('ordinary prose still uses the display-only punctuation helper', js('return document.querySelector("#regular-prose").textContent==="A · B"'))
        view.grab().save(str(out/'literal-review.png'))
    except Exception as error:
        checks.append({'name':'harness','ok':False,'error':str(error)})
    finally:
        view.close(); view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    result={'passed':all(c['ok'] for c in checks),'checks':checks,'scope':'Real Qt rendering of local shipped modules and synthetic text only.'}
    (out/'photo-literal-ui.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'checks':len(checks),'out':str(out)}))
    return 0 if result['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
