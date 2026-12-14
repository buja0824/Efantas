"""Real Qt pointer input and redraw stress around model choices; no backend/model calls.

Run legacy comparisons in a nested X11 server with -no-host-grab. A legacy popup
observation demonstrates the input path, not a reproduction of a desktop freeze.
"""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_picker_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import json
from pathlib import Path
import sys
import time

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtWebEngineWidgets import QWebEngineView

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT/'deploy/ops_web/static/desktop'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--legacy-script', type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    view = QWebEngineView()
    view.resize(1200, 900)
    script = (args.legacy_script or UI/'graph-composer.js').read_text()
    css = (UI/'desktop.css').read_text()+(UI/'composer.css').read_text()
    plan = dict(request='synthetic fixture', revision='1', source='fixture',
        composition=[dict(name='detector', card='fixture/owl-v1', enabled=True)],
        graph=dict(note=_KO['text_001'],
            nodes=[dict(name='detector', card='fixture/owl-v1', label=_KO['text_002'], kind='detect', slot='detector',
                        editable=True, required=True, enabled=True, parameters={})],
            palette=[dict(name='detector', slot='detector', label=_KO['text_003'], cards=['fixture/owl-v1','fixture/owl-v2']),
                     dict(name='verifier', slot='verifier', label=_KO['text_004'], cards=['fixture/clip'])]))
    # The composer's copy lives in the app's locale catalog (English source + language files). Load it in
    # index.html's order; with no native host, locale.js shows the Korean the fixture texts come from.
    locale = ''.join('<script>'+(UI/name).read_text(encoding='utf-8')+'</script>'
                     for name in ('locales/en.js','locales/ko.js','locales/catalog.js','locale.js'))
    html = '<html><meta charset="utf-8"><style>'+css+'</style><body><main id="main" style="margin:0;padding:20px"></main>'+locale+'<script>'+script+'</script><script>'
    html += 'window.state='+json.dumps(dict(phase='review', plan=plan))+';'
    html += "window.writes=[];window.store={};window.composer=EfantasGraphComposer.create({preferences:{get:(k,d)=>store[k]??d,set:(k,v)=>store[k]=v}},'fixture',()=>redraw(),v=>writes.push(v));"
    html += ("window.redraw=()=>{document.querySelector('#main').innerHTML=composer.render(state,'researcher')+" + _ko_json.dumps('<label class="gc-accept"><input id="ack" type="checkbox"><span>' + _KO['text_005'] + '</span></label>', ensure_ascii=False) + ';composer.afterRender();};redraw();</script></body></html>')
    results, gaps = [], []
    last = time.monotonic()
    timer = QTimer()
    def tick():
        nonlocal last
        now = time.monotonic(); gaps.append(now-last); last=now
    timer.timeout.connect(tick); timer.start(50)
    # setHtml makes a percent-encoded data URL capped at 2 MiB; with the catalog the page is larger, so it is a UTF-8 file.
    page = args.out/'model-picker-fixture.html'
    page.write_text(html, encoding='utf-8')
    loaded = []
    view.loadFinished.connect(loaded.append)
    view.load(QUrl.fromLocalFile(str(page.resolve())))
    view.show()

    def js(code):
        box=[]
        view.page().runJavaScript('JSON.stringify((()=>{'+code+'})())', lambda value:box.append(value))
        deadline=time.monotonic()+4
        while not box and time.monotonic()<deadline:
            QTest.qWait(10)
        if not box: raise AssertionError('renderer did not answer')
        return json.loads(box[0]) if box[0] else None

    def check(name, ok, **extra):
        results.append(dict(name=name,ok=bool(ok),**extra))
        if not ok: raise AssertionError(name)

    def click(selector):
        js('document.querySelector('+json.dumps(selector)+').scrollIntoView({block:"center"});')
        QTest.qWait(100)
        r=js('const r=document.querySelector('+json.dumps(selector)+').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2];')
        QTest.mouseClick(view.focusProxy() or view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(int(r[0]),int(r[1])))
        QTest.qWait(100)

    error=''
    try:
        deadline=time.monotonic()+15
        while not loaded and time.monotonic()<deadline: QTest.qWait(50)
        check('fixture page loaded', loaded and loaded[-1])
        deadline=time.monotonic()+6
        while not js('return !!document.querySelector(".gc-inspector");') and time.monotonic()<deadline: QTest.qWait(50)
        if args.legacy_script:
            click('[data-composer-model]')
            popup=app.activePopupWidget()
            results.append(dict(name='legacy native popup observed',ok=popup is not None,
                                widget_type=popup.metaObject().className() if popup else None))
            js('redraw();')
            QTest.qWait(200)
            results.append(dict(name='legacy popup after redraw',popup=app.activePopupWidget() is not None,ok=True))
            if app.activePopupWidget(): QTest.keyClick(app.activePopupWidget(),Qt.Key.Key_Escape)
        else:
            check('composer contains no native select', js('return !document.querySelector(".graph-composer select");'))
            click('[data-composer=model-picker]')
            check('pointer opens inline model choices without Qt popup', js('return document.querySelectorAll("[data-composer-model]").length===2;') and app.activePopupWidget() is None)
            js('for(let i=0;i<20;i++)redraw();')
            check('choices survive repeated redraw',js('return document.querySelectorAll("[data-composer-model]").length===2;'))
            click('[data-composer-model="fixture/owl-v2"]')
            check('actual pointer selects draft model only',js('return composer.snapshot().rows[0].card==="fixture/owl-v2" && composer.dirty() && writes.length===0;'))
            click('[data-composer=model-picker]')
            js('document.querySelector("[data-composer-model]").focus();')
            QTest.keyClick(view.focusProxy() or view,Qt.Key.Key_Escape)
            QTest.qWait(50)
            check('Escape closes inline list without a grab',js('return !document.querySelector("[data-composer-model]");'))
            click('[data-composer=add-picker]')
            click('[data-composer-add=verifier]')
            check('optional block stays a draft',js('return composer.snapshot().rows.length===2 && writes.length===0;'))
            js('state.loading=true;redraw();')
            check('loading disables selection with explanation',js(('return document.querySelector("[data-composer=model-picker]").disabled && document.querySelector(".gc-model-picker").textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ');')))
            js('state.loading=false;state.plan.graph.palette[0].cards=[];state.plan.composition[0].card="";state.plan.graph.nodes[0].card="";state.plan.revision="2";state.plan=JSON.parse(JSON.stringify(state.plan));redraw();')
            check('empty model list explains missing data',js(('return document.querySelector("[data-composer=model-picker]").disabled && document.querySelector(".gc-model-picker").textContent.includes(' + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ');')))
            for width in (1200,780):
                view.resize(width,900); QTest.qWait(80)
                check('checkbox and text align at width '+str(width),js('const i=document.querySelector("#ack").getBoundingClientRect(),s=document.querySelector(".gc-accept>span").getBoundingClientRect();return i.width===18 && s.left-i.right>=8 && s.left-i.right<=12;'))
            click('#ack')
            check('acknowledgment remains clickable',js('return document.querySelector("#ack").checked;'))
        check('no retained popup or input grab',app.activePopupWidget() is None and QWidget.mouseGrabber() is None and QWidget.keyboardGrabber() is None)
        check('Qt remains responsive',bool(gaps) and max(gaps)<2,max_gap_s=round(max(gaps,default=0),3))
        view.grab().save(str(args.out/'model-picker.png'))
    except Exception as exc:
        error=str(exc)
        results.append(dict(name='test completed',ok=False,error=error))
    finally:
        if app.activePopupWidget(): app.activePopupWidget().close()
        timer.stop();view.close();QTest.qWait(50)
    report=dict(passed=all(r['ok'] for r in results),platform=app.platformName(),legacy=bool(args.legacy_script),
                checks=results,error=error,backend_calls=0,paid_api_calls=0)
    (args.out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
