"""Seven unmodified server screens in Qt tabs; writes touch fresh sample data only."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'server_tools_ui_smoke.json').read_text(encoding='utf-8'))

from qt_test_isolation import korean_profile
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication
from sample_server import ROOT, SampleServer

spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-server-tools-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication(sys.argv[:1]);app.setQuitOnLastWindowClosed(False)
    fixture=SampleServer(out/'server');fixture.seed_configuration();fixture.seed_domains()
    fixture.legacy_tools_enabled=True
    fixture.sample_offline_allowed=False
    original_app=fixture.app
    async def sample_runtime(scope,receive,send):
        if scope['type']=='http' and scope['method']=='GET' and scope['path']=='/api/runtime' and fixture.sample_offline_allowed:
            # Explicit synthetic capability to exercise the sample offline form.
            # The real no-edge advertisement is tested as unsupported first.
            value=await fixture.ops.api_runtime()
            value['runtime']['supports']['offline']=True
            fixture.requests.append(('GET','/api/runtime'))
            await send({'type':'http.response.start','status':200,'headers':[(b'content-type',b'application/json')]})
            await send({'type':'http.response.body','body':json.dumps(value).encode()})
            return
        await original_app(scope,receive,send)
    fixture.app=sample_runtime
    fixture.ops.CFG.jetson='fixture-device'
    sd=fixture.data_dir/'datasets/test/v1/sessions/one';(sd/'keyframes').mkdir(parents=True)
    (sd/'session.json').write_text(json.dumps({'query':{'query_id':'fixture'},'source_segment_id':'fixture','started_at':'2026-09-21','saved':{'keyframes':3}}))
    frames=[{'processed_seq':i,'pts':(i-1)*.5,'seen':{'persons':[{'track':7,'bbox':[10,10,100,180]}],
              'vehicles':[{'track':9,'class':'car','bbox':[110,10,240,180]}]},
             'rel':{'candidates':[{'p':7,'v':9,'near':True}]},'events':[]} for i in range(1,4)]
    (sd/'trace.jsonl').write_text('\n'.join(json.dumps(f) for f in frames)+'\n')
    im=QImage(640,360,QImage.Format.Format_RGB32);im.fill(QColor('#8795a0'))
    for i in range(1,4):im.save(str(sd/f'keyframes/{i}.jpg'))
    fixture.start();checks=[];window=None;errors=[]
    def pump(seconds=.1):
        end=time.monotonic()+seconds
        while time.monotonic()<end:app.processEvents();time.sleep(.005)
    def js(page,source):
        result=[];page.runJavaScript('JSON.stringify((()=>{'+source+'})())',result.append)
        end=time.monotonic()+5
        while not result and time.monotonic()<end:pump(.02)
        if not result:raise AssertionError('JavaScript timeout: '+source[:100])
        return json.loads(result[0]) if result[0] else None
    def wait(test,label,timeout=12):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            if test():return
            pump(.05)
        raise AssertionError('timeout: '+label)
    def check(name,condition):
        checks.append({'name':name,'ok':bool(condition)})
        print(name+': '+str(bool(condition)),flush=True)
        if not condition:raise AssertionError(name)
    def open_tool(ident,selector):
        window.server_tools.openTool(ident);entry=window.server_tools.entries[ident];page=entry['page']
        # An MJPEG image intentionally keeps load pending. DOM readiness is the
        # correct boundary for the live screen, not window.load.
        wait(lambda:js(page,'return document.readyState !== "loading" && !!document.querySelector('+json.dumps(selector)+');'),ident+' loaded')
        pump(.35)
        check(ident+' isolated from native bridge',page.webChannel() is None and page.profile().isOffTheRecord())
        return page
    def close_tools():
        for entry in list(window.server_tools.entries.values()):
            errors.extend(entry['page'].errors)
            window.server_tools.closeTab(window.server_tools.tabs.indexOf(entry['widget']))
        pump(.1)
    def new_window(writes):
        w=host.PreviewWindow(korean_profile(out/('write-profile' if writes else 'read-profile')),
                             api_url=f'http://127.0.0.1:{fixture.port}',allow_server_tools=writes)
        w.resize(1400,950);w.show()
        wait(lambda:js(w.page,'return !!globalThis.EfantasDesktop?.provider?.snapshot().connected;'),'main app connected')
        return w
    try:
        window=new_window(False)
        js(window.page,"location.hash='tools';return true;");pump(.3)
        check('all seven tools in native catalog',js(window.page,"return document.querySelectorAll('[data-server-tool]').length===7;"))
        check('recommendations do not hide other roles',js(window.page,"return ['beginner','general','developer','researcher'].every(m=>EfantasServerTools.groups(m).length===7);"))
        check('search reaches review',js(window.page,("return EfantasServerTools.groups('beginner'," + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ").some(t=>t.id==='review');")))
        window.grab().save(str(out/'server-tools-catalog.png'))
        js(window.page,"document.querySelector('[data-server-tool=offline]').click();return true;")
        wait(lambda:'offline' in window.server_tools.entries,'catalog WebChannel slot')
        check('catalog button opens a native tab',window.server_tools.tabs.currentIndex()==1)
        for ident,selector in [('offline','#btn-run'),('logs','#btn-ask'),('review','#sessions'),('device','#btn-refresh'),('search','#btn-start'),('monitor','canvas'),('dashboard','nav')]:
            page=open_tool(ident,selector)
            check(ident+' HTML and JS executed without errors',not page.errors)
            close_tools()
        check('browsing never submits a command',all(m=='GET' for m,p in fixture.requests))
        page=open_tool('offline','#btn-run')
        js(page,"globalThis.blockedResult='pending';fetch('/api/review/label',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:'one',label:'not_riding'})}).then(()=>blockedResult='escaped').catch(()=>blockedResult='blocked');return true;")
        wait(lambda:js(page,"return globalThis.blockedResult==='blocked';"),'readonly write blocked')
        check('readonly rejected before reaching server',all(m=='GET' for m,p in fixture.requests))
        status=window.server_tools.entries['offline']['status'].text()
        check('readonly explains where to enable changes',all(word in status for word in (_KO['text_002'],_KO['text_003'],_KO['text_004'])) and not window.server_tools.writes)
        close_tools();errors.clear()  # The one intentional net::ERR_BLOCKED_BY_CLIENT is expected.
        first=open_tool('offline','#btn-run');js(first,"document.querySelector('#req').value='preserved draft';return true;")
        second=open_tool('logs','#btn-ask');third=open_tool('review','#sessions')
        window.server_tools.openTool('device')
        check('at most three specialist renderers',len(window.server_tools.entries)==3 and _KO['text_005'] in window.server_tools.message)
        window.server_tools.tabs.setCurrentIndex(0);pump(.2)
        check('hidden specialist pages frozen',all(e['page'].lifecycleState()==e['page'].LifecycleState.Frozen for e in window.server_tools.entries.values()))
        window.server_tools.openTool('offline');pump(.2)
        check('returning retains unsent input',js(first,"return document.querySelector('#req').value==='preserved draft';"))
        close_tools();window.close();pump(.3)
        window=new_window(True)
        page=open_tool('offline','#btn-run')
        wait(lambda:window.compatibility_client.last_received>0,'real no-edge capabilities read')
        before_posts=sum(method=='POST' and path=='/api/offline' for method,path in fixture.requests)
        js(page,"globalThis.noEdgeResult='pending';fetch('/api/offline',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request:'fixture',source:'fixture.mp4'})}).then(()=>noEdgeResult='escaped').catch(()=>noEdgeResult='blocked');return true;")
        wait(lambda:js(page,"return globalThis.noEdgeResult==='blocked';"),'no-edge offline capability blocked')
        check('real no-edge offline capability blocks before server',sum(method=='POST' and path=='/api/offline' for method,path in fixture.requests)==before_posts and not window.compatibility_client.snapshot()['target']['permissions']['offline'])
        check('unsupported operation gives its actual capability reason',_KO['text_006'] in window.server_tools.entries['offline']['status'].text())
        fixture.sample_offline_allowed=True
        window.compatibility_client.refresh()
        wait(lambda:window.compatibility_client.snapshot()['target']['permissions']['offline'],'explicit synthetic offline capability')
        js(page,"document.querySelector('#req').value='fixture red car';document.querySelector('#source').value='fixture.mp4';document.querySelector('#form').requestSubmit();return true;")
        wait(lambda:len(fixture.ops.OFFLINE['results'])==1,'offline sample result')
        wait(lambda:js(page,"return document.querySelector('#results').textContent.includes('fixture red car');"),'offline result rendered')
        check('offline job completes through actual API',fixture.ops.OFFLINE['results'][0]['sample'])
        window.grab().save(str(out/'server-tools-offline.png'));close_tools()
        page=open_tool('logs','#btn-ask')
        js(page,"document.querySelector('#question').value='fixture only question';document.querySelector('#ask').requestSubmit();return true;")
        wait(lambda:('POST','/api/chat/stream') in fixture.requests,'server LLM request')
        wait(lambda:js(page,"return !document.querySelector('#btn-ask').disabled && !!document.querySelector('.msg.a div')?.textContent;"),'sample LLM answer')
        check('server chat uses sample backend',not fixture.blocked);close_tools()
        page=open_tool('review','#sessions')
        wait(lambda:js(page,"return !!document.querySelector('.sess');"),'review session')
        js(page,"document.querySelector('#f-frames').value='1';document.querySelector('.sess').click();return true;")
        wait(lambda:js(page,"return !!document.querySelector('.segrow');"),'review segment')
        js(page,"document.querySelector('.segrow').click();return true;")
        wait(lambda:js(page,"return !!st.seg && !document.querySelector('#lab').hidden;"),'review label form')
        js(page,"document.querySelector('input[name=label][value=not_riding]').checked=true;document.querySelector('input[name=tr-9][value=not_near]').checked=true;save(false);return true;")
        labels=fixture.data_dir/'datasets/test/v1/labels/one.jsonl'
        wait(lambda:labels.exists() and 'not_riding' in labels.read_text(),'review label stored')
        check('review save reaches actual temporary dataset',('POST','/api/review/label') in fixture.requests)
        wait(lambda:('POST','/api/review/pair') in fixture.requests,'relationship label stored')
        wait(lambda:any(m=='GET' and '/api/review/file/' in p for m,p in fixture.requests),'review photos')
        pump(.5);window.grab().save(str(out/'server-tools-review.png'))
        check('specialist JavaScript errors absent',not errors and not page.errors)
        window.transport_failed=True;window.server_tools.disconnect();pump(.2)
        check('connection loss closes all server views',not window.server_tools.entries and not window.server_tools.interceptor.available)
        window.server_tools.openTool('device')
        check('lost connection cannot reopen stale port',not window.server_tools.entries)
        check('no actual device or model boundary entered',not fixture.blocked)
        check('main native renderer errors absent',not window.page.console_errors)
    except Exception as exc:
        checks.append({'name':'harness','ok':False,'error':str(exc)})
        if window:window.grab().save(str(out/'failure.png'))
    finally:
        if window:window.close()
        pump(.2);QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);fixture.stop()
    result={'passed':all(c['ok'] for c in checks),'checks':checks,'requests':fixture.requests,'blocked':fixture.blocked,'errors':errors}
    (out/'server-tools-ui-smoke.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({'passed':result['passed'],'checks':len(checks),'failures':[c for c in checks if not c['ok']],'out':str(out)},ensure_ascii=False),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
