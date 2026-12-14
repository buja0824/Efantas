"""Actual default entry: logo -> disconnected app -> optional settings or sample."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'launch_entry_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from PySide6.QtCore import QTimer, QObject, Signal
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('launch', ROOT / 'deploy/desktop_preview/launch.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
class IsolatedProbe(QObject):
    finished = Signal(bool, str, dict)
    def start(self, origin):
        # The saved-only fixture must not probe automatically. Optional dialog
        # discovery is also kept away from real default-port services.
        self.origin = origin
    def cancel(self): pass


class NoSsh(QObject):
    def __init__(self, *args, **kwargs):
        raise AssertionError('A saved address alone must not start SSH')


original_module = host.local_module

def isolated_module(name):
    value = original_module(name)
    if name == 'connection_transport':
        value.HealthProbe = IsolatedProbe; value.SshTunnel = NoSsh
    if name == 'connection_dialog':
        original_dialog_module = value.local_module
        def isolated_dialog_module(child):
            module = original_dialog_module(child)
            if child == 'connection_transport':
                module.HealthProbe = IsolatedProbe; module.SshTunnel = NoSsh
            return module
        value.local_module = isolated_dialog_module
    return value

host.local_module = isolated_module
parser = argparse.ArgumentParser()
parser.add_argument('--out', type=Path)
args = parser.parse_args()
out = args.out or Path(tempfile.mkdtemp(prefix='efantas-entry-'))
out.mkdir(parents=True, exist_ok=True)
store = host.local_module('connection_profiles').ProfileStore(out/'profile')
store.save({'name':'Saved server', 'method':'ssh', 'ssh_host':'server.example.org', 'ssh_user':'operator'})
# A normal saved-but-never-connected profile stays selected and must not auto-connect.
saved_profiles = store.path.read_bytes()
checks, finished = [], False


class DrivenApplication(QApplication):
    def __init__(self, args):
        super().__init__(args)
        self.window = None
        QTimer.singleShot(120, self.inspect_splash)
        QTimer.singleShot(1100, self.inspect_home)
        QTimer.singleShot(25000, lambda: self.finish(False, 'entry timeout'))

    def check(self, name, ok):
        checks.append({'name': name, 'ok': bool(ok)})

    def chooser(self):
        dialogs=[w for w in self.topLevelWidgets() if hasattr(w, 'mode') and hasattr(w, 'options') and w.isVisible()]
        if self.window:
            dialogs += [row['dialog'] for row in self.window.inline_host.entries if hasattr(row['dialog'], 'mode') and hasattr(row['dialog'], 'options')]
        return next(iter(dialogs), None)

    def inspect_splash(self):
        splash = next((w for w in self.topLevelWidgets() if w.objectName() == 'startup-splash'), None)
        self.check('logo visible before workspace without a selector', bool(splash and splash.isVisible()) and self.chooser() is None
                   and not any(isinstance(w, host.PreviewWindow) and w.isVisible() for w in self.topLevelWidgets()))
        if splash: splash.grab().save(str(out/'startup-logo.png'))

    def wait_js(self, name, expression, then, timeout=5):
        end = time.monotonic()+timeout
        def inspect():
            if finished: return
            if not self.window.isVisible():
                receive(False); return
            self.window.page.runJavaScript('Boolean('+expression+')', receive)
        def receive(value):
            if finished: return
            if value:
                self.check(name, True); QTimer.singleShot(250, then)
            elif time.monotonic()<end: QTimer.singleShot(70, inspect)
            else:
                self.window.page.runJavaScript("JSON.stringify({ready:!!window.EfantasDesktop?.ready,mode:window.EfantasHost?.mode,h1:document.querySelector('#main h1')?.textContent,targets:document.querySelectorAll('[data-setup-target]').length,inline:!!document.querySelector('#inline-dialog-host')})",lambda raw:(print('entry state: '+str(raw),flush=True),self.finish(False,name)))
        inspect()

    def inspect_home(self):
        self.window = next((w for w in self.topLevelWidgets() if isinstance(w, host.PreviewWindow)), None)
        if self.window is None:
            self.finish(False, 'default window was not constructed'); return
        self.wait_js('default home ready without a setup dialog', ("window.EfantasDesktop?.ready && window.EfantasHost?.mode==='welcome' && document.querySelector('#main h1')?.textContent.includes(" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ") && document.querySelectorAll('[data-setup-target]').length===2"), self.home_ready)

    def home_ready(self):
        w = self.window
        self.check('full app visible and splash gone', w.isVisible() and not any(x.isVisible() for x in self.topLevelWidgets() if x.objectName()=='startup-splash'))
        self.check('no compulsory dialog or automatic connection for a saved-but-never-connected profile', self.chooser() is None and w.api_client is None and w.control_client is None and w.feedback_client is None and w.connection_transport is None)
        w.grab().save(str(out/'welcome-home.png'))
        self.wait_js('disconnected home has no sample observations or task', ("!EfantasDesktop.provider.snapshot().connected && EfantasDesktop.provider.snapshot().cameras.length===0 && EfantasDesktop.provider.snapshot().events.length===0 && EfantasDesktop.provider.snapshot().task===null && document.querySelector('#workflow-progress').textContent.includes(" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ')'), self.connections)

    def connections(self):
        self.window.page.runJavaScript("location.hash='connections'")
        self.wait_js('connection page accessible before connecting', "document.querySelector('#main h1')?.textContent===EfantasLocale.t('connection_view.device_heading') && !EfantasDesktop.provider.snapshot().connected && document.querySelector('[data-connection-action=advanced]')", self.settings)

    def settings(self):
        self.window.page.runJavaScript("location.hash='settings'")
        self.wait_js('app settings accessible before connecting', "document.querySelector('#term-help-enabled')", self.disable_help)

    def disable_help(self):
        self.window.page.runJavaScript("document.querySelector('#term-help-enabled').click()")
        self.wait_js('app help preference can be changed before connecting', "!EfantasAppSettings.snapshot().pending && !EfantasAppSettings.snapshot().term_help", self.open_from_home)

    def open_from_home(self):
        self.window.page.runJavaScript("location.hash='home'")
        self.wait_js('home offers this PC or another device', "document.querySelectorAll('#main [data-setup-target]').length===2", self.open_advanced)

    def open_advanced(self):
        self.window.page.runJavaScript("location.hash='connections'")
        self.wait_js('advanced connection remains optional inside the app', "document.querySelector('#main .setup-advanced [data-connection-action=advanced]')", self.click_connection)

    def click_connection(self):
        QTimer.singleShot(250, self.inspect_dialog)
        self.window.page.runJavaScript("document.querySelector('#main .setup-advanced').open=true; document.querySelector('#main [data-connection-action=advanced]').click()")

    def inspect_dialog(self):
        dialog = self.chooser()
        if dialog is None:
            self.finish(False, 'in-app connection settings did not open'); return
        self.check('connection dialog belongs to the running app', any(row['dialog'] is dialog for row in self.window.inline_host.entries) and self.window.isVisible())
        self.check('saved profile remains available without connecting', dialog.ssh_host.text()=='server.example.org' and dialog.tunnel is None)
        self.check('native settings follows app help OFF preference', not dialog.help_toggle.isChecked() and _KO['text_003'] in dialog.help_panel.text())
        dialog.grab().save(str(out/'connection-in-app.png'))
        dialog.help_toggle.setChecked(True)
        dialog.reject()
        QTimer.singleShot(100, self.after_cancel)

    def after_cancel(self):
        self.check('cancel keeps the same app open and profile unchanged', not self.window.closed and self.window.isVisible() and store.path.read_bytes()==saved_profiles)
        self.wait_js('native help setting synchronizes back to app', "EfantasAppSettings.snapshot().term_help", self.open_sample)

    def open_sample(self):
        self.check('welcome renderer has no errors', not self.window.page.console_errors and not self.window.interceptor.blocked)
        self.window.page.runJavaScript("location.hash='home'")
        self.wait_js('sample action available from home after cancel', "document.querySelector('#preview-settings')", self.click_sample)

    def click_sample(self):
        self.window.page.runJavaScript("document.querySelector('#preview-settings').click()")
        QTimer.singleShot(500, self.inspect_sample)

    def inspect_sample(self):
        self.window = next((w for w in self.topLevelWidgets() if isinstance(w, host.PreviewWindow) and not w.closed), None)
        if self.window is None:
            self.finish(False, 'explicit sample window missing'); return
        self.wait_js('sample data appears only after explicit sample action', "window.EfantasHost?.mode==='preview' && window.EfantasDesktop?.ready && EfantasDesktop.provider.snapshot().cameras.length>0", lambda:self.finish(not self.window.page.console_errors, 'sample renderer has no errors'))

    def finish(self, ok, name):
        global finished
        if finished: return
        finished = True
        self.check(name, ok)
        for window in self.topLevelWidgets():
            if hasattr(window, 'options') and window.isVisible(): window.reject()
        for window in self.topLevelWidgets():
            if isinstance(window, host.PreviewWindow) and not window.closed: window.close()
        self.exit(0 if all(c['ok'] for c in checks) else 1)


host.QApplication = DrivenApplication
korean_profile(out/'profile')   # written for the Korean app: the first run follows the system language now
sys.argv = ['launch.py', '--data-dir', str(out/'profile')]
code = host.main()
passed = finished and code == 0 and all(c['ok'] for c in checks)
report = {'passed': passed, 'checks': checks, 'output': str(out)}
(out/'entry-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
print(json.dumps(report, ensure_ascii=False))
raise SystemExit(0 if passed else 1)
