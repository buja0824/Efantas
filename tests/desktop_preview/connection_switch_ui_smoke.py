"""Native menu switching with two isolated servers; no execution commands."""
from __future__ import annotations

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'connection_switch_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
import importlib.util
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]


def serve(out, label):
    from sample_server import SampleServer
    fixture = SampleServer(out / 'data')
    fixture.seed_configuration()
    fixture.seed_domains()
    fixture.ops.STATE['search']['request'] = _KO['text_001'] + label
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        fixture.start()
        (out / 'ready.json').write_text(json.dumps({'origin': f'http://127.0.0.1:{fixture.port}'}))
        stop.wait()
    finally:
        fixture.stop()
        (out / 'audit.json').write_text(json.dumps({'requests': fixture.requests, 'blocked': fixture.blocked}))


def ui(out, origins):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    spec = importlib.util.spec_from_file_location('desktop', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    app = QApplication([])
    controller = host.WorkspaceController(app, korean_profile(out / 'profile'))
    options = {'api_url': origins[0], 'allow_configuration': True, 'allow_feedback': True, 'allow_promotion': True}
    controller.open(options)
    checks, steps, old_windows = [], [], []
    finished = False

    def check(name, value):
        checks.append({'name': name, 'ok': bool(value)})
        if not value:
            raise AssertionError(name)

    def add(name, js='', before=None, delay=650):
        steps.append((name, js, before, delay))

    def native_form(window):
        # The workspace shows native forms as panes in its inline dialog host;
        # a window without that host would show them as modal dialogs.
        entries = getattr(getattr(window, 'inline_host', None), 'entries', None) or []
        return entries[-1]['dialog'] if entries else app.activeModalWidget()

    def when_form(window, expected, act, seconds=10):
        # Act once the expected form is showing (poll, no fixed delay); after
        # the deadline act on whatever is showing so its check reports it.
        deadline = time.monotonic() + seconds
        def poll():
            form = native_form(window)
            if (form is None or not expected(form)) and time.monotonic() < deadline:
                QTimer.singleShot(40, poll)
                return
            act(form)
        QTimer.singleShot(40, poll)

    def dialog_choice(origin=None, preview=False, cancel=False, flags=()):
        old = controller.window
        def choose(dialog):
            try:
                check('menu opens native connection selector', dialog is not None and hasattr(dialog, 'address'))
                check('current server prefilled', dialog.address.text() == (old.api_client.origin if old.api_client else origins[0]))
                dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('manual'))
                check('write features default off', all(not getattr(dialog, name).isChecked() for name in ('feedback','promotion','configuration','model_deploy','restore','restart')))
                if cancel:
                    dialog.reject()
                    return
                if preview:
                    dialog.mode.setCurrentIndex(dialog.mode.findData('preview'))
                else:
                    dialog.address.setText(origin)
                for name in flags:
                    getattr(dialog, name).setChecked(True)
                dialog.grab().save(str(out / 'connection-dialog.png'))
                dialog.accept()
            except Exception as error:
                current = native_form(old)
                if current is not None:
                    current.reject()
                finish(error)
        when_form(old, lambda form: hasattr(form, 'address'), choose)
        old.connection_action.trigger()
        if cancel:
            check('cancel keeps same window and clients', controller.window is old and not old.closed)
        else:
            old_windows.append(old)

    def blocked_request():
        window = controller.window
        window.chain_client.unresolved = True
        def dismiss(dialog):
            explained = isinstance(dialog, QMessageBox) and _KO['text_002'] in dialog.text()
            if dialog is not None:
                # Close the notice; any other form (such as the selector) is cancelled, never accepted.
                dialog.accept() if explained else dialog.reject()
            check('unresolved command explains why workspace is retained', explained)
        when_form(window, lambda form: isinstance(form, QMessageBox), dismiss)
        window.connection_action.trigger()
        check('unresolved command preserves window', controller.window is window and not controller.changing)
        window.chain_client.unresolved = False
        for client in (window.chain_client, window.promotion_client):
            for attribute in ('busy','unresolved','journal_error'):
                setattr(client, attribute, True)
                check('guard ' + type(client).__name__ + '.' + attribute, bool(window.connection_blocker()))
                setattr(client, attribute, False)
        for status in ('checking','sending','unknown'):
            window.feedback_client.states['9002'] = {'status': status}
            check('feedback ' + status + ' retains workspace', bool(window.connection_blocker()))
        window.feedback_client.states.clear()

    def ensure_old_stopped():
        old = old_windows[-1]
        check('previous clients closed and polling stopped', old.closed and (old.api_client is None or not old.api_client.running))
        check('replacement uses a single live window', len([w for w in app.topLevelWidgets() if isinstance(w, host.PreviewWindow) and not w.closed]) == 1)
        check('normal last-window exit policy restored', app.quitOnLastWindowClosed())

    add('initial server connects', ("check(d.provider.snapshot().connected,'connected');check(d.provider.snapshot().task.request===" + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ",'server A');d.workspace.select('researcher');d.provider.markReviewed('9002');location.hash='domains';"), delay=2000)
    add('domain draft saved for A', "check(d.domains.snapshot().status==='ready','domain catalog');d.domains.choose('warehouse_demo');", delay=1000)
    add('cancel retains role and draft', "check(d.workspace.snapshot().mode==='researcher','role');check(d.domains.snapshot().selected.id==='warehouse_demo','draft');", before=lambda:dialog_choice(cancel=True))
    add('pending native requests block switching', before=blocked_request)
    def switch_b():
        controller.window.desktop_settings.save(zoom=120)
        controller.window.view.setZoomFactor(1.2)
        dialog_choice(origins[1])
    add('switch to B isolates server data and capabilities', ("check(d.provider.snapshot().connected,'connected');check(d.provider.snapshot().task.request===" + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ",'B not A');check(!d.provider.snapshot().events.find(e=>e.id==='9002').reviewed,'A review not copied');check(d.workspace.snapshot().mode==='researcher','role retained');location.hash='domains';"), before=switch_b, delay=2200)
    add('B has independent domain choice', "check(d.domains.snapshot().selected.id==='urban_street','B default domain');", before=ensure_old_stopped, delay=900)
    def readonly_b():
        window = controller.window
        check('previous capabilities not inherited', window.chain_client is None and window.feedback_client is None and window.promotion_client is None)
        check('zoom restored', window.view.zoomFactor() == 1.2)
        dialog_choice(origins[0], flags=('configuration',))
    add('return to A restores only its saved state', ('check(d.provider.snapshot().task.request===' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + ",'A');check(d.provider.snapshot().events.find(e=>e.id==='9002').reviewed,'A review restored');location.hash='domains';"), before=readonly_b, delay=2000)
    add('A domain draft survives browser profile replacement', "check(d.domains.snapshot().selected.id==='warehouse_demo','A draft restored');", before=ensure_old_stopped, delay=900)
    def to_preview():
        window = controller.window
        check('only newly selected capability enabled', window.chain_client is not None and window.chain_client.allow_edit and not window.chain_client.allow_restart and window.feedback_client is None and window.promotion_client is None)
        dialog_choice(preview=True)
    add('API to offline sample replaces the bridge', "check(window.EfantasHost.mode==='preview' && !window.EfantasHost.origin && !window.EfantasHost.storageOrigin,'no old API host');check(!d.controls,'no old command bridge');check(document.querySelector('#main h1'),'sample rendered');", before=to_preview, delay=1700)
    add('offline client has no API and keeps close policy', before=lambda:(ensure_old_stopped(),check('sample has no API',controller.window.api_client is None)))
    add('offline back to API keeps per-server data', "check(d.provider.snapshot().connected,'connected');check(d.provider.snapshot().events.find(e=>e.id==='9002').reviewed,'A review');", before=lambda:dialog_choice(origins[0]), delay=2000)
    add('final window and client lifecycle', before=ensure_old_stopped)

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            checks.append({'name':'harness','ok':False,'error':str(error)})
        window = controller.window
        checks.append({'name':'renderer errors absent across replacements','ok':all(not w.page.console_errors for w in old_windows + [window])})
        window.grab().save(str(out / 'last-workspace.png'))
        window.close()
        (out / 'ui.json').write_text(json.dumps({'passed':all(c['ok'] for c in checks),'checks':checks},ensure_ascii=False,indent=2)+'\n')
        app.exit(0 if all(c['ok'] for c in checks) else 1)

    def next_step():
        if finished:
            return
        if not steps:
            finish()
            return
        name, js, before, delay = steps.pop(0)
        try:
            if before:
                before()
        except Exception as error:
            finish(error)
            return
        def execute():
            if finished:
                return
            source = "JSON.stringify((()=>{const d=window.EfantasDesktop;const check=(v,m)=>{if(!v)throw Error(m)};try{"+js+";return {ok:true}}catch(e){return {ok:false,error:e.message}}})())"
            def received(raw):
                value = json.loads(raw) if raw else {'ok':False,'error':'no page response'}
                checks.append({'name':name,**value})
                if not value['ok']:
                    finish()
                else:
                    next_step()
            controller.window.page.runJavaScript(source, received)
        QTimer.singleShot(delay, execute)
    QTimer.singleShot(300, next_step)
    QTimer.singleShot(60000, lambda:finish('timeout'))
    return app.exec()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);parser.add_argument('--serve',choices=('A','B'))
    args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-connection-switch-'))
    out.mkdir(parents=True,exist_ok=True)
    if args.serve:
        serve(out,args.serve)
        return 0
    servers=[];origins=[]
    try:
        for label in ('A','B'):
            directory=Path(tempfile.mkdtemp(prefix='efantas-switch-server-'))
            log=(out/f'server-{label}.log').open('w')
            process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--serve',label,'--out',str(directory)],stdout=log,stderr=subprocess.STDOUT)
            servers.append((process,directory,log))
            deadline=time.monotonic()+20
            while not (directory/'ready.json').exists():
                if process.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError('Sample server startup failed; see logs')
                time.sleep(.05)
            origins.append(json.loads((directory/'ready.json').read_text())['origin'])
        code=ui(out,origins)
    finally:
        for process,directory,log in servers:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
            log.close()
    report=json.loads((out/'ui.json').read_text())
    for index,(_,directory,_) in enumerate(servers):
        audit=json.loads((directory/'audit.json').read_text())
        (out/f'audit-{index}.json').write_text(json.dumps(audit,indent=2))
        report['checks'].append({'name':f'server {index} GET only, no external/model calls','ok':bool(audit['requests']) and all(method=='GET' for method,_ in audit['requests']) and not audit['blocked']})
    report['passed']=code==0 and all(c['ok'] for c in report['checks'])
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failures':[c for c in report['checks'] if not c['ok']],'output':str(out)},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
