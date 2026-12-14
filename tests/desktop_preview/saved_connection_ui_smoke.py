"""Normal launcher reconnects a selected synthetic server without a dialog or writes."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT

spec = importlib.util.spec_from_file_location('resume_launch', ROOT/'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec); spec.loader.exec_module(host)

class FixtureWindow(host.PreviewWindow):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.compatibility_client.close()  # No host GPU probe in a connection-only fixture.
host.PreviewWindow=FixtureWindow
parser = argparse.ArgumentParser(); parser.add_argument('--out', type=Path); args = parser.parse_args()
out = args.out or Path(tempfile.mkdtemp(prefix='efantas-resume-ui-'))
out.mkdir(parents=True, exist_ok=True)
checks = []; finished = False; fixture = None


class DrivenApplication(QApplication):
    def __init__(self, arguments):
        super().__init__(arguments)
        global fixture
        fixture = SampleServer(out/'server'); fixture.seed_configuration(); fixture.seed_tasks()
        fixture.health_responses['/api/health'] = (200, {'ok':True, 'service':'efantas-ops-web', 'mode':'edge', 'instance_id':fixture.ops.SERVER_INFO['instance_id'], 'device':{'host':'local'}}, 0)
        fixture.start(); self.origin = 'http://127.0.0.1:'+str(fixture.port)
        module = host.local_module('connection_profiles')
        profile = module.ProfileStore(out/'profile').save({'name':'Synthetic selected server', 'method':'local',
            'device':'desktop', 'origin':self.origin, 'usage':'view', 'work_target':'local'})
        # Only explicit remembered usage, confirmed by an earlier connection, may resume.
        binding=host.local_module('connection_resume').prepare(out/'profile', profile, {}, remember=True, usage='view',server_instance_id=fixture.ops.SERVER_INFO['instance_id'])
        host.remember_connection_permissions(out/'profile', profile, {},binding=binding,server_instance_id=fixture.ops.SERVER_INFO['instance_id'])
        self.deadline = time.monotonic()+25
        QTimer.singleShot(150, self.splash)
        QTimer.singleShot(1200, self.inspect)

    def check(self, name, condition):
        checks.append({'name':name, 'ok':bool(condition)})

    def splash(self):
        self.check('logo is presented before connecting', any(w.objectName()=='startup-splash' and w.isVisible() for w in self.topLevelWidgets()))

    def inspect(self):
        if finished: return
        window = next((w for w in self.topLevelWidgets() if isinstance(w,host.PreviewWindow)
                       and not w.closed and w.api_client is not None), None)
        if not window:
            if time.monotonic()<self.deadline:
                QTimer.singleShot(80, self.inspect); return
            self.finish(False, 'saved connection did not reach an API workspace'); return
        self.window = window
        window.page.runJavaScript("JSON.stringify({ready:!!window.EfantasDesktop?.ready,hash:location.hash,connected:!!window.EfantasDesktop?.provider?.snapshot()?.connected})", self.received)

    def received(self, raw):
        if finished: return
        try: value = json.loads(raw)
        except (ValueError,TypeError): value = {}
        if not (value.get('ready') and value.get('connected') and value.get('hash')=='#photo-tasks'):
            if time.monotonic()<self.deadline:
                QTimer.singleShot(80,self.inspect); return
            self.finish(False,'connected New analysis was not ready'); return
        w = self.window
        self.check('normal launcher selects the remembered server without a dialog', w.api_client.origin==self.origin and not w.inline_host.entries)
        self.check('connected workspace opens New analysis', value['hash']=='#photo-tasks')
        enabled = {key for key,val in w.connection_permissions.items() if val}
        self.check('explicitly remembered view-only usage remains read-only', enabled==set())
        self.check('analysis does not become writable without saved permission', not w.photo_tasks.allow_search)
        self.check('legacy video picker does not open automatically', w.source_client.dialog is None)
        self.check('no SSH transport starts for a local profile', w.connection_transport is None)
        self.check('only synthetic loopback reads were sent', bool(fixture.requests) and all(method=='GET' for method,path in fixture.requests))
        self.check('no capture or analysis was resumed', w.photo_tasks.state.get('run') is None and not w.photo_tasks.app_capture.active)
        self.check('renderer has no JavaScript errors', not w.page.console_errors)
        w.grab().save(str(out/'saved-connection.png'))
        self.finish(True,'saved connection flow complete')

    def finish(self, ok, name):
        global finished
        if finished: return
        finished=True; self.check(name,ok)
        for widget in self.topLevelWidgets():
            if isinstance(widget,host.PreviewWindow) and not widget.closed:
                widget.exit_approved=True; widget.close()
        self.exit(0 if all(row['ok'] for row in checks) else 1)


host.QApplication = DrivenApplication
sys.argv=['launch.py','--data-dir',str(out/'profile')]
try:
    code=host.main()
finally:
    if fixture: fixture.stop()
report={'passed':finished and code==0 and all(row['ok'] for row in checks),'checks':checks,
        'scope':'Actual normal launcher/splash/Qt/WebChannel and sample HTTP server bound to temporary loopback. No real device, SSH, capture, cloud or inference.'}
(out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(report,ensure_ascii=False)); raise SystemExit(not report['passed'])
