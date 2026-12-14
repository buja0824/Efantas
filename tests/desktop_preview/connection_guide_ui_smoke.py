"""Execution target selection and video entry through an isolated API fixture."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'connection_guide_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from sample_server import SampleServer, ROOT

spec=importlib.util.spec_from_file_location('guide_host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


from connection_test_isolation import connection_discovery_patch

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-guide-ui-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    import platform
    platform.processor()  # Resolve before fixture denies external processes.
    server=SampleServer(out/'server');server.seed_configuration();server.seed_tasks();server.start();origin=f'http://127.0.0.1:{server.port}'
    server.health_responses['/api/health']=(200,{'ok':True,'service':'efantas-ops-web','mode':'edge','device':{'host':'local'}},0)
    checks=[];window=None;dialog=None;completed=False
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value: raise AssertionError(name)
    def wait(condition,timeout=12000):
        end=time.monotonic()+timeout/1000
        while not condition() and time.monotonic()<end: QTest.qWait(30);time.sleep(.01)
        if not condition(): raise AssertionError('timed out')
    def js(code):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())', values.append)
        wait(lambda:bool(values));return json.loads(values[0])
    try:
        profiles=host.local_module('connection_profiles')
        profiles.ProfileStore(out/'profile').save({'name':_KO['text_001'],'method':'local','device':'other','origin':origin,'usage':'run'})
        module = host.local_module('connection_dialog')
        with connection_discovery_patch(module):
            dialog = module.ConnectionDialog(out/'profile')
        # Probe the real fixture only; never contact unrelated services on this desktop.
        Probe=dialog.transport_module.HealthProbe
        original=Probe.start
        def fixture_only(probe,candidate):
            if candidate==origin: return original(probe,candidate)
            probe.finished.emit(False,'fixture only',{})
        namespace=dialog.guide.search.__globals__; original_module=namespace['module']
        def isolated_module(name):
            return SimpleNamespace(ssh_profiles=lambda:[]) if name=='connection_discovery' else original_module(name)
        with patch.object(Probe,'start',fixture_only), patch.dict(namespace,{'module':isolated_module}):
            dialog.show();dialog.raise_();dialog.activateWindow()
            wait(lambda:dialog.guide.refresh.isEnabled() and bool(dialog.guide.items))
            check('loopback service discovered without typed address',dialog.guide.items[0]['origin']==origin)
            check('address fields hidden in guided entry',not dialog.address.isVisible())
            check('last connection preselected without opening workspace',dialog.guide.selected is not None and dialog.options is None)
            check('analysis purpose restored',dialog.usage.currentData()=='run')
            dialog.grab().save(str(out/'choose-device.png'))
            button=dialog.guide.mode.group.button(1)
            QTest.mouseMove(button,button.rect().center());QTest.qWait(2000)
            check('guided choice has timed help',button.progress==1 and _KO['text_002'] in dialog.help_panel.text())
            server.health_responses['/api/health']=(200,{'ok':True,'service':'efantas-ops-web','mode':'edge','device':{'host':'fixture-jetson'}},0)
            QTest.mouseClick(button,Qt.MouseButton.LeftButton)
            wait(lambda:dialog.guide.refresh.isEnabled() and bool(dialog.guide.items))
            check('same-PC controller of Jetson appears under other device', 'fixture-jetson' in dialog.guide.list.item(0).text())
            dialog.grab().save(str(out/'other-device.png'))
            dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('local'))
            wait(lambda:dialog.guide.refresh.isEnabled())
            check('Jetson is excluded from this PC analysis',not dialog.guide.items and _KO['text_003'] in dialog.guide.status.text())
            server.health_responses['/api/health']=(200,{'ok':True,'service':'efantas-ops-web','mode':'edge','device':{'host':'local'}},0)
            dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('manual'))
            check('manual form available on demand',dialog.address.isVisible())
            dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('local'))
            wait(lambda:dialog.guide.refresh.isEnabled() and bool(dialog.guide.items))
            dialog.accept();wait(lambda:dialog.options is not None)
        options=dialog.options
        controller=host.WorkspaceController(app,korean_profile(out/'profile'))
        window=controller.open(options)
        wait(lambda:js('return !!window.EfantasDesktop?.ready&&location.hash==="#photo-tasks"'))
        check('connection opens new analysis without an automatic source picker', window.source_client.dialog is None)
        window.source_client.choose()
        wait(lambda:window.source_client.dialog is not None)
        video=window.source_client.dialog
        check('explicit video choice opens inside the app',video.isVisible())
        check('known source offered from actual state API',bool(video.items))
        check('sample runtime not described as local inference','sample' in video.target.text())
        video.grab().save(str(out/'choose-video.png'))
        video.list.setCurrentRow(0);video.picked(None);video.accept()
        wait(lambda:window.source_client.dialog is None)
        js('location.hash="#progress";return true')
        wait(lambda:js('return !!document.querySelector("#prompt-form")'))
        check('saved source applied to prompt launcher',js(('return document.querySelector(".prompt-video strong")?.textContent.includes(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ')')))
        check('beginner connection words replace address setup',js('return !!document.querySelector("[data-prompt-action=source]")'))
        check('general sidebar hides model configuration',js('return document.querySelector("#navigation [data-route=models]").hidden'))
        check('bottom does not duplicate navigation',js('return !document.querySelector("#workflow-progress .progress-steps") && !!document.querySelector("#workflow-progress .execution-summary")'))
        window.grab().save(str(out/'ready-to-request.png'))
        window.source_client.choose();wait(lambda:window.source_client.dialog is not None)
        video=window.source_client.dialog;video.mode.setCurrentIndex(video.mode.findData('file'))
        file=out/'local-video.mp4';file.write_bytes(b'fixture, not decoded')
        with patch.object(video.pick_file.__globals__['_inline'],'get_open_file_name',return_value=(str(file),'')): video.pick_file()
        video.grab().save(str(out/'pc-file-boundary.png'));video.accept()
        wait(lambda:window.source_client.selection and window.source_client.selection['kind']=='file')
        check('PC path not sent as an execution source','source' not in window.source_client.selection)
        wait(lambda:js('return document.querySelector(".prompt-video strong")?.textContent==="local-video.mp4"'))
        check('unavailable PC transfer explains why prepare is blocked',js('const b=document.querySelector("#prompt-form button[type=submit]");return b.getAttribute("aria-disabled")==="true"&&b.dataset.blockedMessage.includes('+json.dumps(window.source_client.selection['reason'])+');'))
        js('document.querySelector("#prompt-form button[type=submit]").click();return true')
        wait(lambda:js('return EfantasActionNotice.snapshot().visible'))
        check('attempting to prepare shows the input prerequisite instead of submitting',js('return EfantasActionNotice.snapshot().message.includes('+json.dumps(window.source_client.selection['reason'])+');') and all(method=='GET' for method,path in server.requests))
        check('selection alone never deploys or starts',all(method=='GET' for method,path in server.requests))
        check('no JavaScript errors',not window.page.console_errors)
        window.close();window=None
        window=controller.open({'api_url':origin,'allow_search':True})
        wait(lambda:js('return !!window.EfantasDesktop?.ready'))
        check('same connection remembers pending local video',window.source_client.selection['kind']=='file')
        check('reopening never resumes analysis',all(method=='GET' for method,path in server.requests))
        completed=True
    finally:
        if window: window.close()
        if dialog: dialog.close()
        server.stop();app.processEvents()
        (out/'summary.json').write_text(json.dumps({'checks':checks,'passed':completed and bool(checks) and all(c['ok'] for c in checks),
            'scope':'Qt desktop and temporary API; no physical cameras, SSH authentication, real inference or PC media transfer.'},ensure_ascii=False,indent=2))
    print(json.dumps({'passed':len(checks),'out':str(out)}))


if __name__=='__main__': main()
