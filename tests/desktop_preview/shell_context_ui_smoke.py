"""Viewport, contextual guidance and saved panel choices in real Qt.

Uses only an ephemeral synthetic localhost server; navigation performs no POST.
"""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'shell_context_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from photo_tasks_fixture import ROOT
from task_extensions_ui_smoke import ExtensionsFixture


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-shell-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);image=QImage(320,240,QImage.Format.Format_RGB32);image.fill(QColor('#315b6a'))
    source=out/'synthetic-input.jpg';assert image.save(str(source),'JPEG')
    token=out/'synthetic-token';token.write_text('SMOKE_SYNTHETIC_TOKEN_NO_REAL_CREDENTIAL');token.chmod(0o600)
    fixture=ExtensionsFixture(source.read_bytes(),source.read_bytes(),token).start()
    spec=importlib.util.spec_from_file_location('shell_context_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(korean_profile(out/'profile'),api_url=fixture.origin,allow_search=True)
    window.compatibility_client.close();window.resize(1440,960);window.show();checks=[];geometry=[]
    def wait(predicate,seconds=15):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            QTest.qWait(35)
        raise AssertionError('condition timeout')
    def js(code):
        result=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',result.append)
        wait(lambda:bool(result),5);data=json.loads(result[0]) if result[0] else {}
        if data.get('error'):raise AssertionError(data['error'])
        return data.get('value')
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        print(name+': '+str(bool(ok)),flush=True)
        if not ok:raise AssertionError(name)
    def navigate(route):
        js('location.hash='+json.dumps('#'+route)+';return true');QTest.qWait(160)
        wait(lambda:js('return document.querySelector("#route-label").textContent===EfantasWorkspace.label('+json.dumps(route)+')'))
    def post_count():return sum(r['method']=='POST' for r in fixture.requests)+sum(r['method']=='POST' for r in fixture.ext_requests)
    try:
        wait(lambda:js('return !!window.EfantasDesktop?.ready&&!!window.EfantasPanels'))
        navigate('photo-tasks');wait(lambda:window.photo_tasks.state.get('connection')=='ready' and not window.photo_tasks.busy)
        # The lower execution pane starts closed until it is needed; the status bar opens it in one click.
        check('fresh wide Dockview layout exposes the assistant and keeps execution one click away',js('return EfantasPanels.snapshot().engine==="dockview"&&!document.querySelector("#assistant-panel").hidden&&document.querySelector("#workflow-progress").hidden&&document.querySelector("#workflow-toggle").getAttribute("aria-expanded")==="false"'))
        js('document.querySelector(".ide-panel-actions [data-shell-toggle=activity]").click();return true');QTest.qWait(200)
        check('the status bar opens the execution pane',js('return !document.querySelector("#workflow-progress").hidden&&document.querySelector("#workflow-toggle").getAttribute("aria-expanded")==="true"'))
        check('common composer has one stage navigator and no duplicate role step strip',js('return !document.querySelector("#main .role-substeps")&&document.querySelectorAll("#main .pt-step-nav").length===1'))
        for width,height in ((1440,960),(1280,720)):
            window.resize(width,height);QTest.qWait(200)
            for role in ('beginner','general','developer','researcher'):
                js('EfantasDesktop.workspace.select('+json.dumps(role)+');document.querySelector("#main").scrollTop=0;return true');QTest.qWait(200)
                g=js('const m=document.querySelector("#main").getBoundingClientRect(),b=document.querySelector("[data-photo-action=choose-input],[data-photo-action=choose-image]").getBoundingClientRect();return {width:innerWidth,height:innerHeight,role:document.body.dataset.workspace,main:{x:m.x,y:m.y,width:m.width,height:m.height,bottom:m.bottom},button:{x:b.x,y:b.y,bottom:b.bottom,height:b.height},overflow:document.querySelector("#main").scrollWidth>document.querySelector("#main").clientWidth+1}')
                geometry.append(g)
                check(f'{width}x{height} {role}: input action fully above fold',g['button']['y']>=g['main']['y'] and g['button']['bottom']<=g['main']['bottom'] and g['button']['height']>0)
                check(f'{width}x{height} {role}: no horizontal overflow',not g['overflow'])
            window.view.grab().save(str(out/f'composer-{width}x{height}.png'))
        check('preparation navigation never falsely claims readiness',js('return document.querySelector("[data-route=preparation]").dataset.preparationReady!=="true"&&!document.querySelector("[data-route=preparation]").firstElementChild.textContent.includes("✓")'))
        js('document.querySelector("#workflow-toggle").click();return true');QTest.qWait(120)
        check('lower pane can be explicitly folded',js('return document.querySelector("#workflow-progress").hidden&&document.querySelector("#workflow-toggle").getAttribute("aria-expanded")==="false"'))
        js('document.querySelector("#workflow-toggle").click();return true');QTest.qWait(120)
        check('lower pane can be explicitly expanded',js('return !document.querySelector("#workflow-progress").hidden&&document.querySelector("#workflow-toggle").getAttribute("aria-expanded")==="true"'))
        for route in ('preparation','connections','settings','monitor','task-documents','experiments','tools'):
            navigate(route)
            check(route+' lower guidance follows this screen',js('return document.querySelector("[data-context-summary]")?.dataset.contextSummary==='+json.dumps(route)))
            check(route+' lower guidance contains no search prompt',js(('return !document.querySelector("#workflow-progress").textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
        navigate('photo-tasks')
        js('if(!document.querySelector("#assistant-panel").hidden)document.querySelector("#assistant-toggle").click();document.querySelector("#assistant-toggle").click();return true');QTest.qWait(120)
        check('explicit assistant choice is respected',js('return !document.querySelector("#assistant-panel").hidden&&EfantasPlatform.preferences.get("assistant-pane-open-v1")===true'))
        window.view.reload();QTest.qWait(250);wait(lambda:js('return !!window.EfantasDesktop?.ready&&!!window.EfantasPanels'))
        check('both explicit expanded choices survive a reload',js('return !document.querySelector("#assistant-panel").hidden&&!document.querySelector("#workflow-progress").hidden'))
        js('document.querySelector("#assistant-hide").click();document.querySelector("#workflow-toggle").click();return true');QTest.qWait(120)
        window.view.reload();QTest.qWait(250);wait(lambda:js('return !!window.EfantasDesktop?.ready&&!!window.EfantasPanels'))
        check('both explicit folded choices survive a reload',js('return document.querySelector("#assistant-panel").hidden&&document.querySelector("#workflow-progress").hidden'))
        check('navigation and layout perform no POST',post_count()==0)
        check('Qt renderer reports no console errors',not window.page.console_errors)
    except Exception as exc:
        checks.append({'name':'harness','ok':False,'error':str(exc)});print(str(exc),flush=True);window.view.grab().save(str(out/'failure.png'))
    finally:
        window.close();QTest.qWait(120);fixture.close()
    result={'passed':all(c['ok'] for c in checks),'checks':checks,'geometry':geometry,'post_count':post_count(),'output':str(out)}
    (out/'shell-context-ui-smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({'passed':result['passed'],'checks':len(checks),'failures':[c for c in checks if not c['ok']],'out':str(out)},ensure_ascii=False),flush=True)
    return 0 if result['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
