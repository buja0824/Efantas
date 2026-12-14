"""Actual Qt shell + actual GET monitor handlers, entirely synthetic images and no edge."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'monitor_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from PySide6.QtCore import QTimer, QBuffer, QIODevice
from PySide6.QtGui import QImage, QPainter, QColor, QPen
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT

spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def jpeg(color):
    image=QImage(960,540,QImage.Format.Format_RGB32);image.fill(QColor('#20332e'))
    painter=QPainter(image);painter.setPen(QPen(QColor(color),4));painter.drawRect(320,130,160,240)
    painter.drawText(50,60,'SYNTHETIC TEST FRAME / fixture box');painter.end()
    buffer=QBuffer();buffer.open(QIODevice.OpenModeFlag.WriteOnly);image.save(buffer,'JPEG');return bytes(buffer.data())

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-monitor-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);fixture=SampleServer(out/'server-data');fixture.seed_configuration()
    green,blue=jpeg('#89ffb4'),jpeg('#88bbff')
    def feed(cid,body,age=0):
        with fixture.ops._lock:fixture.ops.MON['cams'][cid]={'frame':body,'frame_ts':time.time()-age,'_frame_mono':time.monotonic()-age,'pipeline':{'fps':5,'rx_fps':8,'camera':cid}}
    feed('fixture',green);feed('second & camera',blue)
    fresh=True
    def heartbeat():
        if fresh:
            with fixture.ops._lock:
                for c in fixture.ops.MON['cams'].values():
                    if c['frame']:c['frame_ts'],c['_frame_mono']=time.time(),time.monotonic()
    ticker=QTimer();ticker.setInterval(200);ticker.timeout.connect(heartbeat);ticker.start()
    fixture.start();window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}')
    results,steps=[],[];finished=started=False
    def step(name,js,delay=850,before=None,screenshot=None):steps.append((name,js,delay,before,screenshot))
    def stale():
        nonlocal fresh
        fresh=False;feed('second & camera',blue,30)
    def recover():
        nonlocal fresh
        fresh=True;fixture.monitor_responses.clear()
    # A fresh layout starts with the lower pane closed; the fixture's running search may already have opened it.
    step('wide Dockview execution pane opens and folds on request',"const pane=document.querySelector('#workflow-progress'),toggle=document.querySelector('#workflow-toggle');if(pane.hidden)toggle.click();check(!pane.hidden,'open on request');check(toggle.getAttribute('aria-expanded')==='true','expanded accessible state');toggle.click();check(pane.hidden,'explicit fold');check(toggle.getAttribute('aria-expanded')==='false','folded accessible state');toggle.click();",delay=1300)
    step('expanded lower guidance is visible after the layout paints',"check(!document.querySelector('#workflow-progress').hidden,'explicit open');check(document.querySelector('#workflow-toggle').getAttribute('aria-expanded')==='true','expanded accessible state');",delay=200)
    for role in ['beginner','general','developer','researcher']:
        expected=['home','photo-tasks']  # Dockview workspace section; specialist routes live in their activity sections.
        step(role+' opens the role card chooser',"document.querySelector('#workspace-open').click();check(document.querySelector('#workspace-dialog').open,'chooser opens');mode("+json.dumps(role)+");",delay=400)
        step(role+' retains grouped core links after asynchronous layout paint',"check(document.body.dataset.workspace==="+json.dumps(role)+",'role changed');check(document.querySelector('#workspace-switch-overlay').hidden,'layout finished');const core=['home','photo-tasks','progress','domains','models','chain','configuration','search','monitor','results'];check(JSON.stringify([...document.querySelectorAll('#navigation a:not([hidden])')].filter(a=>core.includes(a.dataset.route)).map(a=>a.dataset.route))==="+json.dumps(json.dumps(expected,separators=(',',':')))+",'role core order');check(document.querySelector('[data-route=monitor]').getAttribute('aria-label')===EfantasWorkspace.label('monitor'),'accessible monitor label');check(!document.querySelector('[data-route=monitor] .nav-step'),'no obsolete workflow numbering');",delay=450)
    step('navigate to the monitor with the preserved role',"location.hash='monitor';",delay=300)
    step('annotated JPEG is shown from actual monitor handler',("check(EfantasDesktop.monitor.snapshot().status==='ready','monitor metadata');check(document.querySelector('#monitor-image').naturalWidth===960,'JPEG decoded');check(document.querySelector('#monitor-image').naturalHeight===540,'source aspect');check(document.querySelector('#monitor-status').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ',\'fresh\');check(document.querySelector(\'#navigation [data-route=monitor]\').getAttribute(\'aria-current\')===\'page\',\'current monitor\');check(document.querySelector(\'#workflow-progress .execution-summary .work-guidance\')&&document.querySelector(\'#workflow-progress .work-terminal\'),\'split guidance and processing record\');check(document.querySelector(\'#workflow-progress [data-context-summary=monitor] a[href="#photo-tasks"]\'),\'contextual camera and screen analysis shortcut\');check(!document.querySelector(\'#workflow-progress [aria-current=step]\'),\'no duplicate bottom navigation\');check(!document.querySelector(\'.monitor-panel .target-box\'),\'no invented overlay\');window.firstImage=document.querySelector(\'#monitor-image\').src;'),delay=1500,screenshot='monitor-live.png')
    step('new server JPEG updates the existing image node',"check(document.querySelector('#monitor-image').src!==window.firstImage,'new frame');check(document.querySelector('#monitor-image').naturalWidth===960,'decoded');set('monitor-camera','second & camera');check(document.querySelector('#monitor-image').hidden,'old camera immediately cleared');",before=lambda:feed('fixture',blue))
    step('encoded camera selector stays within advertised IDs',"check(EfantasDesktop.monitor.snapshot().camera==='second & camera','selection');check(!document.querySelector('#monitor-image').hidden,'selected feed shown');set('monitor-camera','silent');",delay=1300)
    step('camera with no frame clears previous picture',("check(document.querySelector('#monitor-image').hidden,'no wrong picture');check(document.querySelector('#monitor-status').textContent===" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ",'no frame status');set('monitor-camera','second & camera');"))
    step('stale frame remains explicitly labelled as last picture',("check(document.querySelector('#monitor-status').textContent.includes(" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + "),'stale');check(!document.querySelector('#monitor-image').hidden,'last picture');"),delay=1500,before=stale,screenshot='monitor-stale.png')
    step('transport failure hides stale imagery and reports unavailable',("check(document.querySelector('#monitor-image').hidden,'hidden offline');check(document.querySelector('#monitor-status').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + "),'offline');"),delay=1600,before=lambda:fixture.monitor_responses.update({'/api/monitor':(503,{},0)}))
    step('reconnection reloads image even when JPEG bytes match old frame',("check(document.querySelector('#monitor-image').naturalWidth===960&&!document.querySelector('#monitor-image').hidden,'reconnected');check(document.querySelector('#monitor-status').textContent===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'fresh again');"),delay=1600,before=recover)
    step('invalid JPEG is rejected without keeping apparently live image',("check(document.querySelector('#monitor-image').hidden,'invalid bytes hidden');check(document.querySelector('#monitor-status').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + "),'failure');"),before=lambda:feed('second & camera',b'not a jpeg'))
    step('camera removal reselects an advertised camera',"check(EfantasDesktop.monitor.snapshot().camera==='fixture','known camera');check(document.querySelector('#monitor-image').naturalWidth===960,'valid feed');",delay=1600,before=lambda:fixture.ops.MON['cams'].pop('second & camera'))
    step('unknown native camera selections cause no request',"check(EfantasDesktop.monitor.snapshot().camera==='fixture','selection unchanged');location.hash='results';",before=lambda:window.monitor_client.selectCamera('unknown/path?x=1'))
    step('leaving monitor aborts requests and preserves the shared status panes',"check(location.hash==='#results','results');check(document.querySelector('#navigation [data-route=results]').getAttribute('aria-current')==='page','results navigation active');check(document.querySelector('#workflow-progress .work-guidance')&&document.querySelector('#workflow-progress .work-terminal'),'status panes retained');")
    step('navigate back and resize retains current-step display above footer',"location.hash='monitor';",before=lambda:(results.append({'name':'hidden monitor stops timers and in-flight reads','ok':not window.monitor_client.visible and not window.monitor_client.pending and not window.monitor_client.frames.isActive()}),window.resize(900,720)))
    step('compact monitor fits and split status panes remain above the footer',"const p=document.querySelector('#workflow-progress').getBoundingClientRect();for(const name of ['work-guidance','work-terminal']){const pane=document.querySelector('#workflow-progress .'+name),r=pane.getBoundingClientRect();check(r.width>0&&r.height>0&&r.top>=p.top&&r.bottom<=p.bottom+1,name+' bounded and visible');check(getComputedStyle(pane).overflowY==='auto',name+' scrolls independently');pane.scrollTop=pane.scrollHeight;check(pane.scrollHeight<=pane.clientHeight+1||pane.scrollTop>0,name+' last content reachable');}check(p.bottom<=document.querySelector('.status-bar').getBoundingClientRect().top+1,'rail above footer');check(document.querySelector('#main').scrollWidth<=document.querySelector('#main').clientWidth+1,'no overflow');check(document.querySelector('#monitor-image').naturalWidth===960,'frame restored');",delay=1500,screenshot='monitor-compact.png')
    step('all frame reads use exact advertised encoded camera and GET only',"check(!EfantasPlatform.searchControl&&!EfantasPlatform.stopControl,'no write permission added');",before=lambda:results.append({'name':'camera URL encoded and unknown never requested','ok':any(p.endswith('cam=second%20%26%20camera') for _,p in window.monitor_client.requests) and all('unknown' not in p for _,p in window.monitor_client.requests)}))

    def finish(error=None):
        nonlocal finished
        if finished:return
        finished=True
        if error:results.append({'name':'harness','ok':False,'error':str(error)})
        results.append({'name':'no renderer console errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        results.append({'name':'all navigation and role changes issue only GETs','ok':all(m=='GET' for m,p in fixture.requests)})
        window.close();fixture.stop()
        results.append({'name':'no external process socket or model calls','ok':not fixture.blocked,'blocked':fixture.blocked})
        report={'passed':all(r['ok'] for r in results),'checks':results,'requests':fixture.requests,'output':str(out)}
        (out/'monitor-ui-smoke.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'passed':report['passed'],'checks':len(results),'failures':[r for r in results if not r['ok']],'output':str(out)},ensure_ascii=False),flush=True)
        app.exit(0 if report['passed'] else 1)

    def next_step():
        if not steps:
            finish()
            return
        name, js, delay, before, screenshot = steps.pop(0)
        if before:
            try:
                before()
            except Exception as error:
                finish(error)
                return
        def execute():
            source = "JSON.stringify((()=>{const check=(ok,msg)=>{if(!ok)throw Error(msg)};const state=()=>EfantasDesktop.provider.snapshot();const next=()=>document.querySelector('.workflow-next')?.dataset.next;const mode=id=>{document.querySelector('#workspace-mode input[value='+id+']').click();};const config=()=>EfantasDesktop.configuration.snapshot();const set=(id,value)=>{const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};try{" + js + ";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def done(value):
                result = json.loads(value) if value else {'ok': False, 'error': 'no renderer result'}
                results.append({'name': name, **result})
                if not result['ok']:
                    window.view.grab().save(str(out / 'failure.png'))
                    finish()
                elif screenshot:
                    def capture():
                        window.view.grab().save(str(out / screenshot))
                        next_step()
                    QTimer.singleShot(100, capture)
                else:
                    next_step()
            window.page.runJavaScript(source, done)
        QTimer.singleShot(delay, execute)

    def loaded(ok):
        nonlocal started
        if started:
            return
        started = True
        next_step() if ok else finish('page load failed')
    window.view.loadFinished.connect(loaded)
    window.show()
    QTimer.singleShot(90000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
