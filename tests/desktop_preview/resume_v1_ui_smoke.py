"""A real app window confirms explicit resume consent on a v1-only fixture."""
import argparse,json,tempfile,time
from pathlib import Path
from PySide6.QtCore import QCoreApplication,QEvent
from native_connection_test import APP,launch,profiles
from photo_tasks_test import Fixture

parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
out=args.out or Path(tempfile.mkdtemp(prefix='efantas-v1-resume-ui-'));out.mkdir(parents=True,exist_ok=True)
fixture=Fixture();checks=[];window=None
try:
    profile=profiles.ProfileStore(out/'profile').save({'name':'Synthetic common-API server','method':'local',
        'device':'desktop','origin':fixture.origin,'usage':'view','work_target':'local'})
    resume=launch.local_module('connection_resume');binding=resume.prepare(out/'profile',profile,{},remember=True,usage='view',server_instance_id=fixture.server_id)
    parent=fixture.server.RequestHandlerClass
    class Handler(parent):
        def serve(self,method):
            if method=='GET' and self.path=='/api/health':
                fixture.requests.append((method,self.path,None))
                body=json.dumps({'ok':True,'service':'efantas-ops-web','instance_id':fixture.server_id,'mode':'edge','device':{'host':'local'}}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            else:
                if method=='GET' and not int(self.headers.get('Content-Length','0')) and 'Content-Type' in self.headers:del self.headers['Content-Type']
                super().serve(method)
    fixture.server.RequestHandlerClass=Handler
    checks.append({'name':'unconfirmed consent does not resume yet','ok':resume.restore(out/'profile') is None})
    controller=launch.WorkspaceController(APP,out/'profile')
    window=controller.open({'api_url':fixture.origin,'connection_profile':profile,'connection_consent':binding,'setup_route':True},show=False)
    window.compatibility_client.close()
    window.photo_tasks.refresh()
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        APP.processEvents();time.sleep(.01)
        if (resume.restore(out/'profile') and window.api_client.connection=='offline'
                and window.api_client.connection_reason=='unsupported_endpoint'):
            break
    checks.extend([
        {'name':'legacy routes are unavailable','ok':window.api_client.connection=='offline' and window.api_client.connection_reason=='unsupported_endpoint'},
        {'name':'common API has validated server identity','ok':window.photo_tasks.state['connection']=='ready' and window.photo_tasks.state['supported'] is True and bool(window.photo_tasks.state['server_instance_id'])},
        {'name':'matching health and v1 identities confirm explicit pending consent','ok':resume.restore(out/'profile') is not None},
        {'name':'pending consent confirms with one matching health observation','ok':sum(path=='/api/health' for _,path,_ in fixture.requests)==1},
        {'name':'view-only consent retains no write permissions','ok':not any((resume.restore(out/'profile') or {}).get(key) for key in resume.PERMISSIONS)},
        {'name':'no command, capture, or analysis is started','ok':all(method=='GET' for method,_,_ in fixture.requests) and not window.photo_tasks.app_capture.active and window.photo_tasks.state['run'] is None},
        {'name':'renderer and native transport have no errors','ok':not window.page.console_errors and not window.interceptor.blocked},
    ])
finally:
    if window:
        window.exit_approved=True;window.close();window.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    fixture.close()
report={'passed':all(row['ok'] for row in checks),'checks':checks,'scope':'Real PreviewWindow/Qt transport; generated common-API responses on an ephemeral loopback fixture, legacy404. No cloud, model, physical input, or production service.'}
(out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(report,ensure_ascii=False));raise SystemExit(not report['passed'])
