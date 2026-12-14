"""Transport copy preserves actionable guidance and actual adapter signal behavior."""
import json
from pathlib import Path
_KO = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'ko' / 'transport_copy.json').read_text(encoding='utf-8'))

import http.server
import importlib.util
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QProcess
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
def load(name):
    spec = importlib.util.spec_from_file_location('transport_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module
transport, dialog_module, locale = map(load, ('connection_transport', 'connection_dialog', 'app_locale'))


from connection_test_isolation import isolate_connection_discovery

class TransportCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        isolate_connection_discovery(self, dialog_module)
        self.profile = {'ssh_host':'fixture.example.invalid','ssh_port':22,'ssh_user':'fixture','api_port':8790}
        self.tunnels = []; self.dialogs = []
        locale.set_language('ko')

    def tearDown(self):
        for tunnel in self.tunnels: tunnel.close(); tunnel.deleteLater()
        for dialog in self.dialogs: dialog.close(); dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        locale.set_language('ko')

    def tunnel(self, profile=None):
        value = transport.SshTunnel(profile or self.profile); self.tunnels.append(value)
        changes = []; value.changed.connect(lambda state, message: changes.append((state, message)))
        return value, changes

    def wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline: QTest.qWait(10)
        self.assertTrue(condition())

    def test_fifteen_original_korean_messages_are_exact_and_english_retains_recovery_information(self):
        self.assertEqual(len(_KO), 15)
        for key, original in _KO.items():
            self.assertEqual(locale.text('connection.native.dialog.' + key, locale='ko'), original, key)
        english = lambda key: locale.text('connection.native.dialog.' + key, locale='en')
        self.assertIn('ssh-agent', english('ssh_auth_failed'))
        self.assertIn('does not store passwords', english('ssh_auth_failed'))
        self.assertIn('already in use', english('ssh_port_failed'))
        self.assertIn('new port', english('ssh_port_failed'))
        self.assertIn('VPN', english('ssh_failed'))
        self.assertEqual(english('probe_failed'), 'Could not get an Efantas server response. Check the server process, address, port and SSH connection.')
        self.assertEqual(english('ssh_bind_failed'), 'Could not open an SSH forwarding port on this PC. Check the network and reconnect.')
        self.assertIn('Could not find', english('ssh_client_missing'))
        self.assertEqual(english('ssh_closed'), "The app's SSH tunnel is closed. Server operations may continue.")
        self.assertNotEqual(english('ssh_port_failed'), english('ssh_bind_failed'))
        self.assertNotEqual(english('ssh_client_missing'), english('ssh_start_failed'))

    def test_error_classifier_preserves_original_guidance_for_distinct_terminal_failures(self):
        cases = {'host key verification failed':'ssh_identity_failed','permission denied':'ssh_auth_failed',
                 'address already in use':'ssh_port_failed','connection refused':'ssh_refused','fixture interruption':'ssh_failed'}
        for language in ('ko','en'):
            locale.set_language(language)
            for stderr, key in cases.items():
                self.assertEqual(transport.error_text(stderr), _KO[key] if language == 'ko' else locale.text('connection.native.dialog.' + key, locale='en'))

    def test_start_failures_emit_distinct_states_without_launching_any_process(self):
        for language in ('ko','en'):
            locale.set_language(language)
            for case, key in (('client','ssh_client_missing'),('key','ssh_key_missing'),('bind','ssh_bind_failed')):
                profile = {**self.profile, **({'ssh_key':str(Path(self.temporary.name)/'missing-key')} if case == 'key' else {})}
                tunnel, changes = self.tunnel(profile)
                with patch.object(transport.shutil, 'which', return_value=None if case == 'client' else '/synthetic/ssh'), \
                     patch.object(transport.socket, 'socket', side_effect=OSError('synthetic bind failure')), \
                     patch.object(tunnel.process, 'start') as start:
                    tunnel.start()
                expected = _KO[key] if language == 'ko' else locale.text('connection.native.dialog.' + key, locale='en')
                self.assertEqual(changes, [('failed', expected)]); self.assertEqual(tunnel.state, 'failed')
                self.assertIsNone(tunnel.origin); start.assert_not_called()

    def test_success_and_process_start_failure_use_actual_qt_signals_without_ssh(self):
        for language in ('ko','en'):
            locale.set_language(language); tunnel, changes = self.tunnel(); ready = []; tunnel.ready.connect(ready.append)
            with patch.object(transport.shutil, 'which', return_value='/synthetic/ssh'), patch.object(tunnel.process, 'start') as start:
                tunnel.start()
            self.assertEqual(changes[-1], ('connecting', locale.text('connection.native.dialog.ssh_connecting')))
            self.assertTrue(tunnel.timer.isActive()); self.assertEqual(start.call_args.args[0], '/synthetic/ssh')
            self.assertIn('PasswordAuthentication=no', start.call_args.args[1])
            marker = f'Local forwarding listening on 127.0.0.1 port {tunnel.local_port}.'
            with patch.object(tunnel.process, 'readAllStandardError', return_value=QByteArray(marker.encode())):
                tunnel.process.readyReadStandardError.emit()
            self.assertEqual(changes[-1], ('ready', locale.text('connection.native.dialog.ssh_ready')))
            self.assertEqual(ready, [tunnel.origin]); self.assertFalse(tunnel.timer.isActive())
            tunnel.process.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
            self.assertEqual(changes[-1], ('failed', locale.text('connection.native.dialog.ssh_start_failed')))
            self.assertEqual(len(ready), 1)
            tunnel.close(); self.assertEqual(changes[-1], ('closed', locale.text('connection.native.dialog.ssh_closed')))

    def test_finished_and_timeout_emit_only_guidance_with_diagnostic_retained_off_label(self):
        for language in ('ko','en'):
            locale.set_language(language); tunnel, changes = self.tunnel()
            raw = 'Permission denied (publickey).\nfixture diagnostic remains original'
            with patch.object(tunnel.process, 'readAllStandardError', return_value=QByteArray(raw.encode())):
                tunnel.process.finished.emit(255, QProcess.ExitStatus.NormalExit)
            self.assertEqual(changes[-1][0], 'failed')
            self.assertEqual(changes[-1][1], locale.text('connection.native.dialog.ssh_auth_failed'))
            self.assertEqual(tunnel.output,raw)
            with patch.object(tunnel.process, 'kill') as kill:
                tunnel.timer.timeout.emit(); kill.assert_called_once()
            self.assertEqual(changes[-1], ('failed', locale.text('connection.native.dialog.ssh_timeout')))

    def test_real_health_probe_emits_exact_copy_and_preserves_health_payload(self):
        response = {'status':200,'value':{'ok':True,'service':'efantas-ops-web','fixture':'original-data'}}; requests = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path); raw = json.dumps(response['value']).encode()
                self.send_response(response['status']); self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def log_message(self, *_): pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        probe = transport.HealthProbe(); self.addCleanup(probe.deleteLater); self.addCleanup(probe.cancel)
        packets = []; probe.finished.connect(lambda *args: packets.append(args))
        origin = 'http://127.0.0.1:' + str(server.server_port)
        for language in ('ko','en'):
            locale.set_language(language)
            for valid in (True,False):
                response['status'] = 200 if valid else 503
                count = len(packets); probe.start(origin); self.wait(lambda:len(packets)>count)
                key = 'probe_ok' if valid else 'probe_failed'
                self.assertEqual(packets[-1], (valid, locale.text('connection.native.dialog.' + key), response['value'] if valid else {}))
                self.assertIsNone(probe.reply)
        # A missing catalog entry uses the same approved English fallback.
        count = len(packets)
        with patch.object(transport._locale, 'text', side_effect=lambda key, **values: values['fallback']):
            probe.start(origin); self.wait(lambda:len(packets)>count)
        self.assertEqual(packets[-1][1], 'Could not get an Efantas server response. Check the server process, address, port and SSH connection.')
        self.assertEqual(requests, ['/api/health']*5)

    def test_dialog_adapter_distinguishes_legacy_bind_and_start_errors_and_retains_original(self):
        locale.set_language('en'); dialog = dialog_module.ConnectionDialog(Path(self.temporary.name)); self.dialogs.append(dialog)
        for key in ('ssh_auth_failed','ssh_port_failed','ssh_bind_failed','ssh_client_missing','ssh_start_failed','ssh_failed'):
            message = _KO[key] + '\nfixture raw diagnostic'
            expected = locale.text('connection.native.dialog.' + key, locale='en')
            self.assertEqual(dialog._transport_message('failed', message), expected)
            dialog._tunnel_changed('failed', message)
            self.assertEqual(dialog.error.toolTip(), message)
            self.assertEqual(dialog.error.text(),expected)
            self.assertFalse(dialog.busy)
            self.assertEqual(dialog._transport_message('failed', expected), expected)


if __name__ == '__main__':
    unittest.main()
