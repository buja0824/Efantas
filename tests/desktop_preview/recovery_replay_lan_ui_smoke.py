"""Qt/WebChannel/HTTP check of recovery, replay and explicit LAN discovery."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'recovery_replay_lan_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from sample_server import SampleServer,ROOT
spec=importlib.util.spec_from_file_location('collab_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);args=ap.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);app.setQuitOnLastWindowClosed(False);platform.processor()
    fixture=SampleServer(args.out/'server');fixture.seed_configuration();fixture.seed_tasks();fixture.seed_domains()
    fixture.ops.STATE['search']['status']='running';fixture.ops.STATE['search']['message']=_KO['text_001']
    fixture.ops.STATE['events'][0].update(report_status='replayed_no_report',report=None,event_uid='fixture-event',delivery={'replayed':True,'queued_at':1788922800,'received_at':'2026-09-25T20:01:00+09:00'})
    fixture.layer_responses['/api/discovery/devices']=(200,{'service':'_efantas._tcp.local','devices':[{'contract_ok':True,'role':'device','txt':{'id':'123456abcdef','api_port':'0','name':'<img src=x onerror=alert(1)>','model':'embedded fixture'},'connect':{'method':'ssh','host':'192.168.1.50','port':22}}]},0)
    fixture.health_responses['/api/health']=(200,{'service':'efantas-ops-web','ok':True,'mode':'edge','device':{'host':'local'}},0)
    fixture.start();origin=f'http://127.0.0.1:{fixture.port}';window=host.PreviewWindow(korean_profile(args.out/'profile'),api_url=origin)
    checks=[]
    def wait(condition,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if condition():return
            QTest.qWait(30)
        raise AssertionError('UI wait timed out')
    def js(code):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append);wait(lambda:bool(values))
        return json.loads(values[0]) if values[0] else None
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    try:
        window.show();wait(lambda:js('return !!window.EfantasDesktop?.ready && EfantasDesktop.provider.snapshot().connected'))
        # Home is the workbench; the server's search status panel is on the search route.
        js("location.hash='#search';return true")
        wait(lambda:js(('return document.querySelector(".current-task")?.textContent.includes(' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ')')))
        check('recovering has its own label without changing running state',js('return EfantasDesktop.provider.snapshot().task.status==="running" && EfantasDesktop.provider.snapshot().task.recovering'))
        js("location.hash='#results';return true")
        wait(lambda:js('return !!document.querySelector(".result-detail .replayed-event")'))
        check('replay badge on list and details',js('return document.querySelectorAll(".replayed-event").length>=2'))
        check('report quota is explained without claiming missing evidence',js(('return document.querySelector(".result-detail").textContent.includes(' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ')')))
        check('separate queued and received times',js(('return document.querySelector(".result-detail").textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        check('event metadata survives export view model',js('return EfantasDesktop.provider.snapshot().events.find(e=>e.eventUid==="fixture-event").delivery.replayed'))
        window.grab().save(str(args.out/'replayed-result.png'))
        f=window.setup_client;f.installation.local_candidates=lambda:[{'origin':origin,'name':'fixture'}];f.installation.receipts=lambda:[]
        Probe=f.transport.HealthProbe;start=Probe.start
        Probe.start=lambda p,url:start(p,url) if url==origin else p.finished.emit(False,'fixture only',{})
        js("location.hash='#connections';return true")
        wait(lambda:js('return !!document.querySelector("[data-setup-change]")'))
        js('document.querySelector("[data-setup-change]").click();document.querySelector("[data-setup-target=remote]").click();return true')
        wait(lambda:f.phase=='ready')
        js('document.querySelector("[data-lan-scan]").click();return true')
        wait(lambda:js('return !!document.querySelector("[data-lan-use]")'))
        check('advertisement is escaped and not connected',js(('return !document.querySelector(".setup-lan-device img") && document.querySelector(".setup-lan-device").textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')')))
        check('discovery never starts SSH or installation',f.process is None and f.lan_client.process is None)
        seen=[]
        def verify(row,user):
            seen.append((row,user));f.lan_client.verified.emit(False,'SHA256:fixture',_KO['text_006'])
        f.lan_client.verify=verify
        js('const e=document.querySelector("#lan-user");e.value="tester";e.dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("[data-lan-use]").click();return true')
        wait(lambda:bool(seen));check('explicit choice carries login and advertised identity',seen[0][1]=='tester' and seen[0][0]['device_id']=='123456abcdef')
        check('failed identity cannot start setup',f.process is None and 'SHA256:fixture' in f.lan['message'])
        js('document.querySelector(".setup-lan").scrollIntoView({block:"start"});return true');QTest.qWait(100)
        window.grab().save(str(args.out/'lan-candidates.png'))
        check('fixture receives GET only',all(method=='GET' for method,path in fixture.requests))
    finally:
        window.exit_approved=True;window.close();fixture.stop()
        (args.out/'checks.json').write_text(json.dumps({'checks':checks},ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':len(checks),'out':str(args.out)}))
if __name__=='__main__':main()
