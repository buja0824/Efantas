"""Actual desktop connection flow; only temporary backend and a simulated SSH process.

The process tests transport ownership, interruption, and port changes. Authentication
and cryptography remain OpenSSH's responsibility and require an actual SSH server.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'connections_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from sample_server import SampleServer, ROOT

spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


from connection_test_isolation import connection_discovery_patch

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-connections-'))
    out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    server=SampleServer(out/'server');server.seed_configuration();server.seed_tasks();server.start()
    # Real child process and TCP forwarding, but deliberately no SSH authentication.
    fake=out/'ssh-test-fixture'
    fake.write_text('#!'+sys.executable+'\n'+(Path(__file__).with_name('connection_ssh_fixture.py')).read_text())
    fake.chmod(0o700)
    checks=[];controller=host.WorkspaceController(app,korean_profile(out/'profile'));dialog=None
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        if not ok: raise AssertionError(name)
    def wait(condition,timeout=10000):
        until=time.monotonic()+timeout/1000
        while not condition() and time.monotonic()<until:
            QTest.qWait(30)
            time.sleep(.01)  # Let the fixture ASGI thread run while Qt is polled.
        if not condition(): raise AssertionError('timeout: '+ (str((dialog.busy,dialog.error.text(),dialog.tunnel.state if dialog.tunnel else None,dialog.tunnel.output if dialog.tunnel else None)) if dialog else 'no dialog'))
    def js(source):
        values=[]
        controller.window.page.runJavaScript('JSON.stringify((()=>{'+source+'})())',values.append)
        wait(lambda:bool(values));return json.loads(values[0])
    def ready():
        wait(lambda:js('return Boolean(window.EfantasDesktop?.ready && document.querySelector("#main h1"))'))
    def make_dialog():
        module = host.local_module('connection_dialog')
        with connection_discovery_patch(module):
            value = module.ConnectionDialog(out/'profile')
        value.guide.mode.setCurrentIndex(value.guide.mode.findData('manual'))
        value.method.setCurrentIndex(value.method.findData('ssh'))
        value.name.setText(_KO['text_001'])
        value.ssh_host.setText('127.0.0.1');value.ssh_user.setText('test-user');value.api_port.setText(str(server.port))
        value.show();QTest.qWait(100)
        return value
    try:
        dialog=make_dialog()
        with patch.object(dialog.transport_module.shutil,'which',return_value=str(fake)):
            dialog._begin(False)
        cancelled_tunnel=dialog.tunnel
        dialog.reject()
        check('cancel closes pending child process',cancelled_tunnel.closed and cancelled_tunnel.process.processId()==0 and dialog.options is None)
        dialog=make_dialog()
        # Pointer interactions use inline radios, never the native select popup.
        for index in range(4):
            button=dialog.device.group.button(index)
            QTest.mouseClick(button,Qt.MouseButton.LeftButton, pos=QPoint(8,button.height()//2))
            check('device choice '+str(index),dialog.device.currentData()==dialog.device.values[index] and app.activePopupWidget() is None)
        dialog.device.setCurrentIndex(dialog.device.findData('embedded'))
        dialog.wording.setCurrentIndex(dialog.wording.findData('technical'))
        QTest.qWait(100)
        check('technical label and choices do not overlap',dialog.device_label.geometry().right()<dialog.device.geometry().left() or dialog.device_label.geometry().bottom()<dialog.device.geometry().top())
        dialog.grab().save(str(out/'connection-dialog.png'))
        with patch.object(dialog.transport_module.shutil,'which',return_value=str(fake)):
            dialog._begin(False)
        wait(lambda:not dialog.busy)
        check('probe validates server then closes test tunnel',dialog.tunnel is None and _KO['text_002'] in dialog.error.text())
        dialog.configuration.setChecked(True)
        with patch.object(dialog.transport_module.shutil,'which',return_value=str(fake)):
            dialog.accept()
        wait(lambda:dialog.options is not None)
        check('successful open transfers owned tunnel',dialog.options['connection_transport'].state=='ready' and dialog.tunnel is None)
        options=dialog.options;dialog.close();controller.open(options);ready()
        window=controller.window;first_origin=window.api_client.origin;identity=window.api_client.identity
        check('ephemeral address separated from durable identity',first_origin.startswith('http://127.0.0.1:') and identity.startswith('ssh://'))
        wait(lambda:js('return EfantasDesktop.provider.snapshot().connected'))
        js("location.hash='connections';return true");QTest.qWait(250)
        check('connection page shows actual device intent and the new-analysis next action',js(("return document.querySelector('#main h1').textContent===" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + " && document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ') && !!document.querySelector(\'.setup-analysis-next a[href="#photo-tasks"]\') && !!document.querySelector(\'.setup-analysis-next a[href="#preparation"]\') && !document.querySelector(\'[data-key=legacy-device-source]\').open')))
        js("document.querySelector('.setup-advanced:not(.setup-legacy)').open=true;return true")
        js("document.querySelector('[data-connection-action=check]').click();return true")
        wait(lambda:window.connection_client.checked)
        check('health shows cached device separately',js(("return document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        window.view.grab().save(str(out/'connections-page.png'))
        js("EfantasPlatform.preferences.setStored('probe:'+EfantasHost.storageOrigin,{draft:'preserved'});return true")
        command={'command_id':'a'*32,'action':'set_layer','name':'check'}
        path=window.chain_client.journal_path
        path.write_text(json.dumps({'origin':identity,'command':command}))
        window.chain_client.unresolved=True
        window.connection_transport.process.kill()
        wait(lambda:window.transport_failed)
        check('transport loss closes native clients and halts polling',window.chain_client.closed and window.registration_client.closed and window.monitor_client.closed and not window.api_client.running)
        from types import SimpleNamespace
        window.downloads=[SimpleNamespace(isFinished=lambda:False)]
        check('reconnect respects unfinished local downloads',not window.reconnect_available())
        window.downloads=[]
        count=len(server.requests);window.api_client.start();window.chain_client.refresh();window.connection_client.check();window.monitor_client.watch(True);QTest.qWait(350)
        check('lost transport cannot restart against released port',len(server.requests)==count and not window.api_client.running)
        window.view.grab().save(str(out/'connection-lost.png'))
        def reconnect():
            entries=window.inline_host.entries
            current=entries[-1]['dialog'] if entries else app.activeModalWidget()
            try:
                check('reconnect locks identity and retains session capabilities',current.reconnect and not current.environment.isEnabled() and current.configuration.isChecked())
                with patch.object(current.transport_module.shutil,'which',return_value=str(fake)):current.accept()
            except Exception:
                if current is not None: current.reject()
                raise
        QTimer.singleShot(100,reconnect);window.connection_action.trigger()
        wait(lambda:controller.window is not window);ready();replacement=controller.window
        check('reconnect uses new port with same stable identity',replacement.api_client.origin!=first_origin and replacement.api_client.identity==identity)
        check('same-server pending command recovered',replacement.chain_client.unresolved and not replacement.chain_client.journal_error)
        check('same-server UI draft restored',js("return EfantasPlatform.preferences.getStored('probe:'+EfantasHost.storageOrigin).draft==='preserved'"))
        check('pending receipt fetched without resending',any('/api/device/command/' in path for method,path in server.requests) and all(method=='GET' for method,path in server.requests))
        tunnel=replacement.connection_transport;replacement.close()
        check('app close terminates only owned tunnel',tunnel.closed and tunnel.process.processId()==0)
        check('no popup or retained input grab',app.activePopupWidget() is None and QWidget.mouseGrabber() is None and QWidget.keyboardGrabber() is None)
        check('no renderer errors',not replacement.page.console_errors)
        check('no device/model calls',not server.blocked)
    except Exception as error:
        checks.append({'name':'harness','ok':False,'error':str(error)})
    finally:
        if dialog:dialog.close()
        if controller.window and not controller.window.closed:controller.window.close()
        server.stop()
    report={'passed':all(c['ok'] for c in checks),'checks':checks,'platform':app.platformName(),'requests':server.requests,'ssh_authentication':'simulated; no real SSH server used'}
    (out/'connections-ui.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'out':str(out)},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1


if __name__=='__main__':sys.exit(main())
