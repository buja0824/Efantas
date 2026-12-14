"""Opt-in read-only app smoke against a running loopback operations server.

No command permission, credentials, writes or exported server records. Only
normalizer states, counts and route names are included in the report.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--api-url',required=True);parser.add_argument('--out',required=True,type=Path);args=parser.parse_args()
    profile=Path(tempfile.mkdtemp(prefix='efantas-live-read-'))
    app=QApplication([]);window=host.PreviewWindow(profile,api_url=args.api_url)
    routes=['home','domains','models','chain','configuration','search','monitor','results','tasks','operations','experiments','progress','settings','connections']
    checks=[];started=finished=False
    def finish():
        nonlocal finished
        if finished:return
        finished=True
        checks.append({'route':'renderer','ok':not window.page.console_errors,'error_count':len(window.page.console_errors)})
        checks.append({'route':'transport','ok':all(method=='GET' for method,path in window.api_client.requests)})
        report={'passed':all(x.get('ok') for x in checks),'read_only':True,'checks':checks,'real_deployment_tested':False}
        window.close();args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False),flush=True);app.exit(0 if report['passed'] else 1)
    def next_route():
        if not routes:finish();return
        route=routes.pop(0)
        window.page.runJavaScript('location.hash='+json.dumps(route))
        deadline=time.monotonic()+9
        def inspect():
            script="JSON.stringify((()=>{const app=EfantasDesktop,s=app.provider.snapshot(),route="+json.dumps(route)+",map={domains:app.domains,models:app.models,chain:app.models,configuration:app.configuration,tasks:app.tasks,monitor:app.monitor};const status=map[route]?.snapshot().status;return {route,ok:s.connected&&(!status||status==='ready')&&!!document.querySelector('#main h1')&&!EfantasPlatform.searchControl&&!EfantasPlatform.deployControl,status:status||'rendered',connected:s.connected}})())"
            def done(raw):
                try:value=json.loads(raw)
                except (ValueError,TypeError):value={'route':route,'ok':False,'status':'renderer result unavailable'}
                if not value['ok'] and time.monotonic()<deadline:QTimer.singleShot(250,inspect);return
                checks.append(value);next_route()
            window.page.runJavaScript(script,done)
        QTimer.singleShot(900,inspect)
    def loaded(ok):
        nonlocal started
        if started:return
        started=True
        if ok:QTimer.singleShot(1200,next_route)
        else:checks.append({'route':'entry','ok':False});finish()
    window.view.loadFinished.connect(loaded);window.show();QTimer.singleShot(100000,lambda:(checks.append({'route':'timeout','ok':False}),finish()));return app.exec()

if __name__=='__main__':raise SystemExit(main())
