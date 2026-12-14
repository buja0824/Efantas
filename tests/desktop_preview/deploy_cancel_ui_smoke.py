"""Close dialog waits for an actual backend cancelled receipt before exiting."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import platform
import time
import urllib.request
from PySide6.QtCore import QEventLoop,QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer,ROOT
from deploy_fixture import seed_deploy
from restart_fixture import seed_restart
spec=importlib.util.spec_from_file_location('cancel_host',ROOT/'deploy/desktop_preview/launch.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);platform.processor();fixture=SampleServer(a.out/'server');seed_restart(fixture);seed_deploy(fixture)
    fixture.preview_enabled=True;fixture.ops.STATE['search']=None;fixture.deploy_release.clear()
    original_app=fixture.app
    async def scoped_app(scope,receive,send):
        # Deployments bind to the server ID read from /api/v1/capabilities. Return the
        # disposable server's actual envelope without probing host hardware.
        if scope['type']=='http' and scope['method']=='GET' and scope['path']=='/api/v1/capabilities':
            fixture.requests.append(('GET',scope['path']))
            await fixture.ops._v1_ok({})(scope,receive,send);return
        await original_app(scope,receive,send)
    fixture.app=scoped_app;fixture.start()
    url=f'http://127.0.0.1:{fixture.port}'
    window=host.PreviewWindow(a.out/'profile',api_url=url,allow_search=True,allow_model_deploy=True,allow_configuration=True,allow_stop=True)
    window.chain_client.capability_guard=lambda action:'';window.interactive_exit=True;window.show();checks=[]
    def pump(ms):
        # QTest.qWait keeps Python's GIL while it waits, which starves the sample server
        # running in this process (replies took seconds and crossed the app's 6 s
        # request limit). An event loop handles the same events and releases the GIL.
        loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
    def wait(fn,title):
        until=time.monotonic()+30
        while time.monotonic()<until:
            if fn():return
            pump(40)
        raise TimeoutError(title)
    def check(title,ok):
        checks.append({'name':title,'ok':bool(ok)})
        if not ok:raise AssertionError(title)
    try:
        wait(lambda:window.api_client.last_success,'ready')
        with urllib.request.urlopen(url+'/api/device') as r:device=json.load(r)
        card=next(c for c in device['cards'] if c.get('family')=='clip' and c['card_id']!=device['chain']['layers']['attribute_matcher']['card_id'])
        chain=window.chain_client
        chain.prepare(json.dumps({'action':'deploy','layer':'matcher','card':card['card_id'],'card_source':card,'source':{'chain':device['chain']['chain_names'],'layers':device['chain']['layers']}}))
        wait(lambda:chain.review,'review');before=copy.deepcopy(fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE))
        chain.submit(chain.review['token']);wait(lambda:fixture.ops.JOB.get('stage')=='export','export stage')
        window.close();check('close offers deploy cancel',window.lifecycle.deploy_button.isVisible() and window.lifecycle.deploy_button.isEnabled())
        window.lifecycle.deploy_button.click();wait(lambda:chain.cancel_requested,'cancel accepted')
        check('accepted cancel does not close app early',not window.closed)
        window.grab().save(str(a.out/'cancel-pending.png'))
        fixture.deploy_release.set();wait(lambda:window.closed,'cancel receipt then exit')
        check('terminal cancelled receipt',chain.state.get('outcome')=='cancelled')
        check('cancelled before manifest commit',fixture.ops.R.load_manifest(fixture.ops.fd.DEVICE)==before)
        check('one deploy only',len(fixture.deploy_posts)==1)
        check('no real device calls',not fixture.blocked)
    except Exception as e:
        checks.append({'name':'harness','ok':False,'error':str(e),'state':window.chain_client.state,'api_success':window.api_client.last_success,'renderer_errors':window.page.console_errors})
        window.grab().save(str(a.out/'failure.png'))
    finally:
        fixture.deploy_release.set();window.exit_approved=True;window.close();fixture.stop()
    result={'passed':all(c['ok'] for c in checks),'checks':checks};(a.out/'deploy-cancel.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
