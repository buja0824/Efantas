"""Actual Qt windows: server identity replacement never receives saved writes."""
import argparse,json,tempfile,time
from pathlib import Path
from PySide6.QtCore import QCoreApplication,QEvent
from shiboken6 import isValid
from native_connection_test import APP,launch,profiles
from photo_tasks_test import Fixture


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-resume-identity-ui-'));out.mkdir(parents=True,exist_ok=True)
    checks=[];fixtures=[];windows=[]
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def wait(predicate,seconds=15):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            APP.processEvents();time.sleep(.01)
        raise AssertionError('Qt resume identity condition timed out')
    def fixture(*,rotate=False):
        value=Fixture();fixtures.append(value);parent=value.server.RequestHandlerClass
        class Handler(parent):
            def serve(self,method):
                if method=='GET' and self.path=='/api/health':
                    value.requests.append((method,self.path,None))
                    body=json.dumps({'ok':True,'service':'efantas-ops-web','instance_id':value.server_id,'mode':'edge','device':{'host':'local'}}).encode()
                    if rotate:value.server_id='replacement_server'
                    self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
                else:
                    if method=='GET' and not int(self.headers.get('Content-Length','0')) and 'Content-Type' in self.headers:del self.headers['Content-Type']
                    super().serve(method)
        value.server.RequestHandlerClass=Handler
        return value
    def consent(directory,value,*,confirmed=True):
        profile=profiles.ProfileStore(directory).save({'name':'Synthetic instance-bound server','method':'local','device':'desktop','origin':value.origin,'usage':'run','work_target':'local'})
        resume=launch.local_module('connection_resume');permissions={key:key in resume.RUN_FEATURES for key in resume.PERMISSIONS}
        binding=resume.prepare(directory,profile,permissions,remember=True,usage='run',server_instance_id=value.server_id)
        if confirmed:assert resume.confirm(directory,profile,permissions,binding=binding,server_instance_id=value.server_id)
        return resume,profile,permissions,binding
    try:
        value=fixture();directory=out/'changed-before-health';resume,profile,permissions,binding=consent(directory,value)
        value.server_id='replacement_server'
        controller=launch.WorkspaceController(APP,directory);welcome=controller.open({'welcome':True},show=False);windows.append(welcome);welcome.compatibility_client.close()
        check('confirmed consent can start only a read-only health check',controller.restore_saved_connection())
        wait(lambda:controller._saved_attempt is None)
        check('changed server at the same address keeps the welcome window',controller.window is welcome and welcome.welcome)
        check('no saved write permission was handed to the replacement server',welcome.api_client is None and not any(welcome.connection_permissions.values()))
        check('identity mismatch explains the required manual reconnection',welcome.setup_client.phase=='error' and welcome.setup_client._message_key=='connection.native.setup.resume_server_changed')
        check('identity mismatch sends only one health GET and no command',[(method,path) for method,path,_ in value.requests]==[('GET','/api/health')])

        value=fixture(rotate=True);directory=out/'changed-after-health';resume,profile,permissions,binding=consent(directory,value)
        controller=launch.WorkspaceController(APP,directory);welcome=controller.open({'welcome':True},show=False);windows.append(welcome);welcome.compatibility_client.close();seen=[]
        def observe(window):
            if window not in windows:windows.append(window)
            window.compatibility_client.close()
            if window.api_client:
                window.photo_tasks.stateChanged.connect(lambda raw:seen.append(json.loads(raw).get('can_write')))
        controller.windowChanged.connect(observe)
        check('the original verified health identity begins the saved connection',controller.restore_saved_connection())
        wait(lambda:controller.window is not welcome and controller.window.transport_failed)
        replaced=controller.window
        check('the first v1 response is constrained by the verified health identity',replaced.photo_tasks.state['server_instance_id']==binding['server_instance_id'])
        check('replacement between health and capabilities quarantines the transport',not replaced.api_client.running and not replaced.api_client.transport_available)
        check('the replaced server never reaches a writable analysis state',bool(seen) and not any(seen))
        check('identity quarantine leaves manual reconnection available',replaced.reconnect_available() and replaced.photo_tasks._closed)
        check('identity replacement never starts analysis, capture or another command',all(method=='GET' for method,_,_ in value.requests) and not replaced.photo_tasks.app_capture.active)
        check('confirmed startup does not repeat the pending-consent health check',sum(path=='/api/health' for _,path,_ in value.requests)==1)
        check('actual renderer/native logs contain no JavaScript failure',not replaced.page.console_errors and not replaced.interceptor.blocked)
        result={'passed':True,'checks':checks,'scope':'Actual PreviewWindow and asynchronous Qt HTTP on owned ephemeral loopback fixtures. No device, model, cloud, capture or production service.'}
        (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':True,'checks':len(checks)}))
    finally:
        for window in reversed(windows):
            if not isValid(window):continue
            window.exit_approved=True
            if not window.closed:window.close()
            window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        for value in fixtures:value.close()


if __name__=='__main__':main()
