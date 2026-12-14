"""Actual native windows distinguish non-analysis write permissions from read-only."""
import argparse
import json
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QCoreApplication, QEvent
from shiboken6 import isValid
from native_connection_test import APP, launch
from photo_tasks_test import Fixture


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-permission-forwarding-'))
    out.mkdir(parents=True,exist_ok=True);checks=[];windows=[];fixture=Fixture()
    parent=fixture.server.RequestHandlerClass
    class Handler(parent):
        def serve(self,method):
            if method=='GET' and not int(self.headers.get('Content-Length','0')) and 'Content-Type' in self.headers:
                del self.headers['Content-Type']
            super().serve(method)
    fixture.server.RequestHandlerClass=Handler
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def wait(predicate):
        end=time.monotonic()+10
        while time.monotonic()<end:
            if predicate():return
            APP.processEvents();time.sleep(.01)
        raise AssertionError('Synthetic connection did not become ready')
    try:
        for flag in (None,'allow_stop','allow_configuration','allow_model_deploy'):
            permissions={flag:True} if flag else {}
            directory=out/(flag or 'read-only')
            window=launch.PreviewWindow(directory,api_url=fixture.origin,**permissions)
            windows.append(window);window.compatibility_client.close()
            wait(lambda:window.photo_tasks.state['connection']=='ready')
            name=flag or 'read-only'
            check(name+': native constructor forwards any-write metadata',
                window.photo_tasks.state['any_write_allowed'] is bool(flag))
            check(name+': analysis permission remains off',window.photo_tasks.state['write_allowed'] is False)
            check(name+': no analysis or capture starts automatically',
                not window.photo_tasks.app_capture.active and all(method=='GET' for method,_,_ in fixture.requests))
            window.exit_approved=True;window.close();window.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        result={'passed':True,'checks':checks,'scope':'Actual PreviewWindow constructors and common API GETs on a synthetic ephemeral loopback fixture. No analysis writes, device, model, capture or cloud.'}
        (out/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'passed':True,'checks':len(checks)}))
    finally:
        for window in reversed(windows):
            if isValid(window):
                window.exit_approved=True
                if not window.closed:window.close()
                window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.close()


if __name__=='__main__':main()
