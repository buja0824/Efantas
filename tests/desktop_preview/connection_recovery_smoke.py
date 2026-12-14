"""Real Qt recovery from unknown identities and local quarantine using loopback only.

The SSH process is a deterministic stand-in. No saved user settings, real device,
model, cloud API, or command mutation is used. Run with an isolated Qt guard.
"""
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QObject, QCoreApplication, QEvent, QTimer, Signal
from shiboken6 import isValid
from native_connection_test import APP, launch, profiles, load
from photo_tasks_test import Fixture


from connection_test_isolation import connection_discovery_patch

class FakeTunnel(QObject):
    changed = Signal(str, str)
    ready = Signal(str)
    origin_value = ''
    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.profile = profile
        self.state = 'idle'
        self.origin = self.origin_value
        self.closed = False
    def start(self):
        self.state = 'ready'; self.ready.emit(self.origin)
    def close(self):
        self.closed = True; self.state = 'closed'


def wait(predicate, seconds=15):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        APP.processEvents()
        if predicate(): return True
        time.sleep(.01)
    return False


def run(variant):
    windows = []
    fixture = Fixture()
    temporary = tempfile.TemporaryDirectory(prefix='efantas-recovery-')
    directory = Path(temporary.name)
    fixture.legacy = variant == 'E'
    parent = fixture.server.RequestHandlerClass
    class Handler(parent):
        def serve(self, method):
            if method == 'GET' and self.path == '/api/health':
                fixture.requests.append((method, self.path, None))
                body = json.dumps({'ok':True, 'service':'efantas-ops-web', 'instance_id':fixture.server_id,
                    'mode':'edge', 'device':{'host':'local' if variant == 'D' else 'remote-fixture'}}).encode()
                self.send_response(200); self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
            else:
                if method == 'GET' and not int(self.headers.get('Content-Length', '0')) and 'Content-Type' in self.headers:
                    del self.headers['Content-Type']
                super().serve(method)
    fixture.server.RequestHandlerClass = Handler
    FakeTunnel.origin_value = fixture.origin
    resume = launch.local_module('connection_resume')
    transport = launch.local_module('connection_transport')
    dialog_module = load('connection_dialog')
    discovery = connection_discovery_patch(dialog_module)
    discovery.start()
    original_dialog_local = dialog_module.local_module
    original_launch_local = launch.local_module
    class OwnedProbe(transport.HealthProbe):
        def start(self, origin):
            if origin != fixture.origin:
                # Discovery suggestions are not allowed to reach existing servers.
                QTimer.singleShot(0, lambda:self.finished.emit(False,'Synthetic server only',{}))
                return
            super().start(origin)
    dialog_module.local_module = lambda name: (SimpleNamespace(HealthProbe=OwnedProbe,SshTunnel=FakeTunnel)
        if name == 'connection_transport' else original_dialog_local(name))
    try:
        raw = {'name':'Synthetic recovery', 'device':'desktop' if variant == 'D' else 'embedded',
               'method':'local' if variant == 'D' else 'ssh', 'work_target':'local' if variant == 'D' else 'remote'}
        raw.update({'origin':fixture.origin} if variant == 'D' else {'ssh_host':'fixture.invalid','ssh_user':'fixture'})
        profile = profiles.ProfileStore(directory).save(raw)
        controller = launch.WorkspaceController(APP,directory)
        observations = []
        def observe(window):
            windows.append(window); window.compatibility_client.close()
            def choose(dialog, _parent):
                dialog.accept()
                assert wait(lambda:not dialog.busy), 'Initial repair did not finish'
                if variant == 'S':
                    assert dialog.options is not None, dialog.error.text()
                    assert dialog.reconnect and not dialog.fresh_connection
                    assert not dialog.permissions.isEnabled()
                    assert dialog.options['connection_server_instance_id'] == fixture.server_id
                    observations.append({'same_server_before_capabilities':True,'locked_permissions':True})
                    return True
                assert dialog.options is None, 'Unknown or changed identity reused old authority'
                assert not dialog.fresh_button.isHidden(), 'No explicit recovery action'
                dialog.fresh_button.click()
                assert dialog.fresh_connection and not dialog.reconnect
                assert dialog.permissions.isEnabled() and dialog.environment.isEnabled()
                assert not any(getattr(dialog,key.removeprefix('allow_')).isChecked() for key in resume.PERMISSIONS)
                assert not dialog.remember_usage.isChecked()
                # A different feature choice must replace, never merge, old permissions.
                dialog.stop.setChecked(True)
                dialog.accept()
                assert wait(lambda:not dialog.busy), 'Fresh connection probe did not finish'
                assert dialog.options is not None, dialog.error.text()
                assert dialog.options.get('connection_consent') is None
                observations.append({'rejected_old_identity':True,'explicit_fresh':True,'selected_features':['allow_stop']})
                return True
            window.inline_module = SimpleNamespace(exec_dialog=choose,
                information=lambda *_:None, warning=lambda *_:None)
        controller.windowChanged.connect(observe)
        tunnel = None
        options = {'api_url':fixture.origin,'connection_profile':profile,'allow_search':True,'allow_model_deploy':True}
        if variant == 'D':
            options['connection_server_instance_id'] = 'prior_server'
        else:
            tunnel = FakeTunnel(profile); tunnel.start(); options['connection_transport'] = tunnel
        if variant == 'S':
            # Health supplied the identity, but the first capabilities reply has
            # not reached this workspace. A real repair dialog must retain it.
            options['connection_server_instance_id'] = fixture.server_id
        old = controller.open(options,show=False)
        if variant == 'S':
            assert old.photo_tasks.state.get('connection') != 'ready'
        if variant == 'D':
            assert wait(lambda:old.transport_failed), 'Instance mismatch did not quarantine the local window'
        else:
            if variant == 'E': assert wait(lambda:old.photo_tasks.state.get('connection') == 'ready')
            tunnel.state = 'failed'; tunnel.changed.emit('failed','Synthetic tunnel loss')
            assert old.transport_failed
        with patch.object(launch,'local_module',side_effect=lambda name:dialog_module if name == 'connection_dialog' else original_launch_local(name)):
            controller.change()
            assert wait(lambda:not controller.changing), 'Window replacement did not finish'
        current = controller.window
        assert current is not old, 'Failed window was not replaced'
        assert wait(lambda:current.photo_tasks.state.get('connection') == 'ready'), 'Fresh connection is not ready'
        assert current.connection_server_instance_id == fixture.server_id
        assert not current.transport_failed
        expected = {'allow_search','allow_model_deploy'} if variant == 'S' else {'allow_stop'}
        assert {k for k,v in current.connection_permissions.items() if v} == expected
        assert current.connection_consent is None
        assert not (directory/'last-connection.json').exists(), 'An old automatic receipt was revived'
        if tunnel: assert tunnel.closed
        assert all(method == 'GET' for method,_,_ in fixture.requests), 'Recovery replayed a mutating command'
        return {'variant':variant,'passed':True,'new_instance':current.connection_server_instance_id,
                'requests':len(fixture.requests),'writes':0,'receipt_recreated':False,'steps':observations}
    finally:
        discovery.stop()
        for window in reversed(windows):
            if isValid(window):
                window.exit_approved = True
                if not window.closed: window.close()
                window.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        fixture.close(); temporary.cleanup()


if __name__ == '__main__':
    variants = [sys.argv[1]] if len(sys.argv) > 1 else ['D','E','F','S']
    print(json.dumps({'passed':True,'results':[run(variant) for variant in variants]},indent=2))
