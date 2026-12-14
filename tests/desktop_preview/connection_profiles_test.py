"""Profile isolation and SSH/health lifecycle with temporary local services only."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_profiles_test.json").read_text(encoding="utf-8")
)

import http.server
import importlib.util
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QProcess
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'deploy/desktop_preview'/f'{name}.py')
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value); return value


profiles, transport, dialog_module = map(module, ('connection_profiles','connection_transport','connection_dialog'))


from connection_test_isolation import isolate_connection_discovery

class ConnectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        isolate_connection_discovery(self, dialog_module)
        self.profile = profiles.normalize({'method':'ssh','ssh_host':'server.example.org','ssh_user':'operator'})

    def wait(self, condition, timeout=2500):
        end = time.monotonic()+timeout/1000
        while not condition() and time.monotonic()<end: QTest.qWait(20)
        self.assertTrue(condition())

    def test_stable_server_identity_ignores_display_fields_and_authentication_key(self):
        original=profiles.identity(self.profile)
        self.assertEqual(original,profiles.identity({**self.profile,'name':'renamed','device':'mobile','wording':'technical','ssh_key':'/missing/key'}))
        for field,value in [('ssh_host','other.example.org'),('ssh_user','someone'),('ssh_port',2222),('api_port',9999)]:
            self.assertNotEqual(original,profiles.identity({**self.profile,field:value}))
        self.assertEqual(profiles.identity({'origin':'http://localhost:8792/'}),'http://localhost:8792')

    def test_profiles_store_only_allowlisted_metadata_and_preserve_moved_key_path(self):
        store=profiles.ProfileStore(self.root)
        value={**self.profile,'password':'secret','token':'secret','allow_search':True,'ssh_key':'/missing/key'}
        store.save(value);store.save({**value,'name':'updated'})
        text=store.path.read_text();self.assertNotIn('secret',text);self.assertNotIn('allow_search',text)
        again=profiles.ProfileStore(self.root)
        self.assertEqual(len(again.profiles),1);self.assertEqual(again.profiles[0]['name'],'updated')
        self.assertEqual(again.profiles[0]['ssh_key'],'/missing/key')
        self.assertNotIn('ssh_key', profiles.public(value))

    def test_invalid_hosts_credentials_ports_and_direct_urls_are_rejected(self):
        for host in ['-oProxyCommand=anything','user@host','host; command','host\ncommand']:
            with self.assertRaises(ValueError): profiles.normalize({**self.profile,'ssh_host':host})
        for port in [0,65536,True,'22x',-1]:
            with self.assertRaises(ValueError): profiles.normalize({**self.profile,'ssh_port':port})
        for address in ['http://localhost:0','https://localhost:9','http://user:pass@localhost:9','http://localhost:9/?token=secret']:
            with self.assertRaises(ValueError): profiles.normalize({'origin':address})
        with self.assertRaises(ValueError): profiles.normalize({'method':'direct','origin':'https://user:pass@host'})

    def test_system_ssh_receives_agent_but_not_app_libraries_or_provider_credentials(self):
        values={'PATH':'/usr/bin','HOME':str(self.root),'SSH_AUTH_SOCK':'/tmp/test-agent',
                'LD_LIBRARY_PATH':'/bundled/lib','DYLD_LIBRARY_PATH':'/bundled/lib','OPENAI_API_KEY':'synthetic'}
        with patch.dict(os.environ,values,clear=True):
            env=transport.ssh_environment()
            self.assertEqual(env.value('SSH_AUTH_SOCK'),'/tmp/test-agent')
            self.assertEqual(env.value('LC_ALL'),'C')
            for key in ('LD_LIBRARY_PATH','DYLD_LIBRARY_PATH','OPENAI_API_KEY'):
                self.assertFalse(env.contains(key))
            self.assertEqual(os.environ['LD_LIBRARY_PATH'],'/bundled/lib')

    def test_ssh_argv_preserves_server_verification_and_has_no_remote_command(self):
        args=transport.ssh_arguments(self.profile,34567)
        self.assertIn('StrictHostKeyChecking=yes',args);self.assertIn('BatchMode=yes',args)
        self.assertIn('ExitOnForwardFailure=yes',args);self.assertIn('ProxyCommand=none',args)
        self.assertIn('-N',args);self.assertIn('-T',args)
        self.assertEqual(args[-1],self.profile['ssh_host'])
        self.assertIn('127.0.0.1:34567:127.0.0.1:8790',args)

    def test_missing_ssh_key_or_client_fails_without_launch(self):
        for profile, executable in [(self.profile,None),({**self.profile,'ssh_key':'/missing/key'},'/usr/bin/ssh')]:
            tunnel=transport.SshTunnel(profile);self.addCleanup(tunnel.close)
            with patch.object(transport.shutil,'which',return_value=executable): tunnel.start()
            self.assertEqual(tunnel.state,'failed');self.assertEqual(tunnel.process.state(),QProcess.ProcessState.NotRunning)

    def test_real_openssh_refused_local_port_reports_failure_and_releases_process(self):
        if not transport.shutil.which('ssh'): self.skipTest('OpenSSH client unavailable')
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1',0)); unused=reserved.getsockname()[1]
        tunnel=transport.SshTunnel({**self.profile,'ssh_host':'127.0.0.1','ssh_port':unused})
        self.addCleanup(tunnel.close);tunnel.start();self.wait(lambda:tunnel.state=='failed')
        self.assertIn(_KO["text_665077303607"],tunnel.message)
        self.assertEqual(tunnel.process.state(),QProcess.ProcessState.NotRunning)

    def server(self, mode):
        requests=[]
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_GET(self):
                requests.append(self.path)
                if mode=='slow': time.sleep(.3)
                self.send_response(302 if mode=='redirect' else 200)
                self.send_header('Content-Type','application/json')
                if mode=='redirect': self.send_header('Location','/different')
                self.end_headers()
                value={'ok':True,'service':'unrelated' if mode=='wrong' else 'efantas-ops-web','device':{}}
                try:self.wfile.write(json.dumps(value).encode())
                except (BrokenPipeError,ConnectionResetError):pass
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}',requests

    def test_health_probe_checks_identity_never_follows_redirect_and_cancel_discards_result(self):
        for mode in ['good','wrong','redirect','slow']:
            origin,requests=self.server(mode)
            probe=transport.HealthProbe();results=[];probe.finished.connect(lambda *v:results.append(v))
            probe.start(origin)
            if mode=='slow':
                probe.cancel();QTest.qWait(400);self.assertEqual(results,[])
            else:
                self.wait(lambda:bool(results));self.assertEqual(results[0][0],mode=='good')
                self.assertEqual(requests,['/api/health'])
            probe.cancel()

    def test_dialog_migrates_legacy_address_and_keeps_device_choice_as_metadata(self):
        (self.root/'connection.json').write_text(json.dumps({'origin':'http://localhost:9999'}))
        dialog=dialog_module.ConnectionDialog(self.root);self.addCleanup(dialog.close);dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData("manual"))
        self.assertEqual(dialog.address.text(),'http://localhost:9999')
        dialog.device.setCurrentIndex(dialog.device.findData('mobile'))
        dialog.wording.setCurrentIndex(dialog.wording.findData('technical'))
        self.assertIn(_KO["text_29fcfbad9508"],dialog.device_label.text())
        dialog.accept()
        self.assertEqual(dialog.options['connection_profile']['device'],'mobile')
        self.assertEqual(dialog.options['api_url'],'http://localhost:9999')
        self.assertNotIn('allow_search',dialog.options)

    def test_direct_draft_saves_without_connecting_or_enabling_write_permissions(self):
        dialog=dialog_module.ConnectionDialog(self.root);self.addCleanup(dialog.close);dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData("manual"))
        dialog.method.setCurrentIndex(dialog.method.findData('direct'));dialog.address.setText('https://example.org:8443')
        dialog.save_profile();self.assertTrue((self.root/'connections.json').exists())
        dialog.accept();self.assertIsNone(dialog.options);self.assertIsNone(dialog.tunnel);self.assertIsNone(dialog.probe.reply)

    def test_native_help_waits_three_seconds_and_respects_disabled_setting(self):
        dialog=dialog_module.ConnectionDialog(self.root);self.addCleanup(dialog.close);dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData("manual"));dialog.show()
        label=dialog.device_label
        QTest.qWait(100);label.setFocus();QTest.qWait(50);label.end()
        before=dialog.help_panel.text();label.begin();QTest.qWait(150)
        self.assertGreater(label.progress,0);self.assertEqual(dialog.help_panel.text(),before)
        label.end();QTest.qWait(100);self.assertEqual(label.progress,0)
        label.begin();self.wait(lambda:label.progress==1,3400);self.assertIn(_KO["text_38f6d2fb4aa0"],dialog.help_panel.text())
        dialog.help_toggle.setChecked(False);label.begin();label.explain();self.assertIn(_KO["text_94ebce35f8b9"],dialog.help_panel.text())

    def test_pending_command_is_restored_by_remote_identity_across_new_local_ports(self):
        chain=module('chain_control');path=self.root/'pending.json'
        command={'command_id':'a'*32,'action':'set_layer','name':'aux'}
        path.write_text(json.dumps({'origin':profiles.identity(self.profile),'command':command}))
        for origin in ['http://127.0.0.1:30001','http://127.0.0.1:30002']:
            reader=SimpleNamespace(origin=origin,identity=profiles.identity(self.profile),running=True,refresh=Mock())
            client=chain.ChainClient(reader,path);self.addCleanup(client.close)
            calls=[];client._request=lambda *args:calls.append(args);client.refresh()
            self.assertTrue(client.unresolved);self.assertFalse(client.journal_error)
            self.assertEqual([c[0] for c in calls],['GET'])
            client.close()
        other=SimpleNamespace(origin=origin,identity='ssh://other/server',running=True,refresh=Mock())
        client=chain.ChainClient(other,path);self.addCleanup(client.close);self.assertTrue(client.journal_error)


if __name__=='__main__': unittest.main()
