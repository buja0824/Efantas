"""Same-server transport repair preserves only current, identity-bound auto consent."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_repair_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QByteArray, QObject, Signal
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('repair_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


APP = QApplication.instance() or QApplication([])
connection = load('connection_dialog'); resume = load('connection_resume')
profiles = load('connection_profiles'); locale = load('app_locale'); launch = load('launch')
transport = load('connection_transport')


from connection_test_isolation import isolate_connection_discovery

class Probe(QObject):
    finished = Signal(bool, str, object)
    def start(self, origin): self.origin = origin
    def cancel(self): pass


class Tunnel(QObject):
    changed = Signal(str, str)
    ready = Signal(str)
    def __init__(self, profile, parent=None):
        super().__init__(parent); self.profile = profile; self.state = 'idle'
        self.origin = 'http://127.0.0.1:19876'; self.closed = False
    def start(self): self.state = 'ready'; self.ready.emit(self.origin)
    def close(self): self.closed = True


class ConnectionRepairTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(); self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        isolate_connection_discovery(self, connection)
        locale.set_language('ko'); self.addCleanup(locale.set_language, 'ko')
        self.profile = profiles.ProfileStore(self.root).save({'name':'Explicit SSH choice', 'method':'ssh',
            'device':'embedded', 'ssh_host':'fixture.example', 'ssh_user':'fixture',
            'work_target':'remote', 'usage':'run'})
        self.permissions = {key:key in resume.RUN_FEATURES for key in resume.PERMISSIONS}
        self.binding = resume.prepare(self.root, self.profile, self.permissions,
            remember=True, usage='run', server_instance_id='fixture_server')
        self.assertTrue(resume.confirm(self.root, self.profile, self.permissions,
            binding=self.binding, server_instance_id='fixture_server'))
        original = connection.local_module
        def local(name):
            if name == 'connection_transport': return SimpleNamespace(HealthProbe=Probe, SshTunnel=Tunnel)
            return original(name)
        helper = patch.object(connection, 'local_module', side_effect=local)
        helper.start(); self.addCleanup(helper.stop)

    def dialog(self, **values):
        options = dict(current_profile=self.profile, reconnect=True, reconnect_consent=self.binding,
            reconnect_server_instance_id='fixture_server', reconnect_permissions=self.permissions)
        options.update(values)
        dialog = connection.ConnectionDialog(self.root, **options); self.addCleanup(dialog.close)
        return dialog

    def finish(self, dialog, sid='fixture_server'):
        dialog._begin(True)
        dialog.probe.finished.emit(True, 'Synthetic health only',
            {'instance_id':sid, 'mode':'edge', 'device':{'host':'remote-fixture'}})

    def test_same_verified_ssh_repair_preserves_receipt_profile_and_exact_permissions(self):
        receipt = (self.root/'last-connection.json').read_bytes()
        saved = (self.root/'connections.json').read_bytes()
        dialog = self.dialog()
        # Native repair permissions are authoritative even if a disabled
        # individual widget is changed by an incidental callback.
        dialog.promotion.setChecked(True); dialog.search.setChecked(False)
        self.finish(dialog)
        self.assertIsNotNone(dialog.options)
        self.assertEqual(dialog.options['connection_profile'], self.profile)
        self.assertEqual(dialog.options['connection_consent'], self.binding)
        self.assertEqual(dialog.options['connection_server_instance_id'], 'fixture_server')
        self.assertEqual({key:dialog.options[key] for key in resume.PERMISSIONS}, self.permissions)
        self.assertEqual((self.root/'last-connection.json').read_bytes(), receipt)
        self.assertEqual((self.root/'connections.json').read_bytes(), saved)
        self.assertEqual(resume.restore(self.root)['connection_consent'], self.binding)
        dialog.options['connection_transport'].close()

    def test_changed_or_unknown_health_identity_cannot_receive_previous_permissions(self):
        receipt = (self.root/'last-connection.json').read_bytes()
        for sid in ('different_server', None, ''):
            with self.subTest(identity=sid):
                dialog = self.dialog(); self.finish(dialog, sid)
                self.assertIsNone(dialog.options); self.assertFalse(dialog.busy)
                self.assertIsNone(dialog.tunnel)
                self.assertEqual((self.root/'last-connection.json').read_bytes(), receipt)

    def test_missing_original_identity_cannot_repair_privileged_transport(self):
        dialog = self.dialog(reconnect_server_instance_id=None)
        self.finish(dialog)
        self.assertIsNone(dialog.options); self.assertFalse(dialog.busy)

    def test_same_identity_with_a_different_or_unknown_analysis_target_does_not_repair(self):
        receipt=(self.root/'last-connection.json').read_bytes()
        for health in ({'mode':'sample','device':{'host':'remote-fixture'}}, {'mode':'edge','device':{}}):
            with self.subTest(health=health):
                dialog=self.dialog();dialog._begin(True)
                dialog.probe.finished.emit(True,'Synthetic health only',{'instance_id':'fixture_server',**health})
                self.assertIsNone(dialog.options);self.assertFalse(dialog.busy)
                self.assertEqual((self.root/'last-connection.json').read_bytes(),receipt)

    def test_repair_never_restores_revoked_or_newer_read_only_consent(self):
        for newer in (False, True):
            with self.subTest(newer=newer):
                dialog = self.dialog()
                resume.revoke(self.root)
                if newer:
                    profile = profiles.ProfileStore(self.root).save({**self.profile,'usage':'view'})
                    binding = resume.prepare(self.root,profile,{},remember=True,usage='view',server_instance_id='fixture_server')
                    self.assertTrue(resume.confirm(self.root,profile,{},binding=binding,server_instance_id='fixture_server'))
                self.finish(dialog)
                self.assertIsNotNone(dialog.options); self.assertFalse(dialog.busy)
                self.assertNotIn('connection_consent', dialog.options)
                self.assertEqual({key: dialog.options[key] for key in resume.PERMISSIONS}, self.permissions)
                dialog.options['connection_transport'].close()
                current = resume.restore(self.root)
                if newer:
                    self.assertEqual(current['connection_consent'],binding)
                    self.assertFalse(any(current[key] for key in resume.PERMISSIONS))
                else: self.assertIsNone(current)

    def test_unremembered_repair_keeps_choices_without_making_new_auto_consent(self):
        resume.revoke(self.root)
        dialog = self.dialog(reconnect_consent=None)
        self.finish(dialog)
        self.assertIsNotNone(dialog.options)
        self.assertEqual(dialog.options['connection_profile']['work_target'],'remote')
        self.assertNotIn('connection_consent',dialog.options)
        self.assertIsNone(resume.restore(self.root))
        dialog.options['connection_transport'].close()

    def test_newer_choice_after_dialog_acceptance_drops_auto_receipt_but_allows_repair(self):
        dialog = self.dialog(); self.finish(dialog)
        controller = launch.WorkspaceController(APP,self.root)
        old = SimpleNamespace(closed=False,transport_failed=True,reconnect_available=lambda:True,
            connection_server_instance_id='fixture_server', connection_permissions=self.permissions,
            connection_blocker=lambda:'',api_client=SimpleNamespace(identity=profiles.identity(self.profile)),
            close=Mock(), deleteLater=Mock(), setEnabled=Mock(),setup_client=SimpleNamespace(phase='idle'),
            assistant_client=SimpleNamespace(session_settings=lambda:{},restore_session=Mock()),
            inline_module=SimpleNamespace(information=Mock()))
        controller.window=old;controller.changing=True
        profile=profiles.ProfileStore(self.root).save({**self.profile,'usage':'view'})
        binding=resume.prepare(self.root,profile,{},remember=True,usage='view',server_instance_id='fixture_server')
        self.assertTrue(resume.confirm(self.root,profile,{},binding=binding,server_instance_id='fixture_server'))
        opened=[]
        def new_window(options):
            opened.append(options)
            controller.window=SimpleNamespace(assistant_client=SimpleNamespace(restore_session=Mock()))
        with patch.object(controller,'open',side_effect=new_window), \
             patch.object(launch.QCoreApplication,'sendPostedEvents'):
            controller._replace(dialog.options, repair_connection=True)
        old.close.assert_called_once()
        self.assertIsNot(controller.window,old);self.assertFalse(controller.changing)
        self.assertNotIn('connection_consent',opened[0])
        self.assertEqual({key:opened[0][key] for key in resume.PERMISSIONS},self.permissions)
        self.assertEqual(resume.restore(self.root)['connection_consent'],binding)
        old.inline_module.information.assert_not_called()
        opened[0]['connection_transport'].close()

    def test_manual_guided_choice_revokes_saved_auto_privileges_even_when_blocked(self):
        controller = launch.WorkspaceController(APP,self.root)
        controller.window = SimpleNamespace(closed=False, connection_blocker=lambda:'Synthetic outstanding command',
            setup_client=SimpleNamespace(phase='connecting',refresh=Mock()))
        controller._replace = Mock(); controller._reuse_guided_connection = Mock()
        controller.guided_connect({'api_url':'http://127.0.0.1:19876'})
        self.assertIsNone(resume.restore(self.root))
        self.assertFalse((self.root/'last-connection.json').exists())
        self.assertEqual(controller.window.setup_client.phase,'error')
        self.assertEqual(controller.window.setup_client.message,'Synthetic outstanding command')
        controller._replace.assert_not_called(); controller._reuse_guided_connection.assert_not_called()
        self.assertFalse(controller.changing)

    def test_failed_revoke_releases_new_transport_without_a_queued_handoff(self):
        controller = launch.WorkspaceController(APP,self.root)
        controller.window = SimpleNamespace(closed=False, setup_client=SimpleNamespace(phase='connecting',refresh=Mock()))
        incoming = Tunnel(self.profile); original = launch.local_module
        with patch.object(launch,'local_module',side_effect=lambda name:
                SimpleNamespace(revoke=Mock(side_effect=OSError('Synthetic lock busy'))) if name=='connection_resume' else original(name)):
            controller.guided_connect({'connection_transport':incoming})
        self.assertTrue(incoming.closed); self.assertFalse(controller.changing)
        self.assertEqual(controller.window.setup_client.phase,'error')
        self.assertIsNotNone(resume.restore(self.root))

    def test_producer_ssh_guidance_follows_locale_and_opaque_dialog_errors_remain_raw(self):
        for language, fragment in (('en','login was rejected'),('ko',_KO["text_cc6314d04dbd"])):
            locale.set_language(language)
            self.assertIn(fragment,transport.error_text('Permission denied (publickey)'))
            tunnel = transport.SshTunnel(self.profile)
            with patch.object(transport.shutil,'which',return_value=None): tunnel.start()
            self.assertEqual(tunnel.state,'failed')
            self.assertIn('OpenSSH',tunnel.message)
            if language=='en': self.assertFalse(any(_KO["text_64ee5293d31b"] <= c <= _KO["text_96c91a36d9d5"] for c in tunnel.message))
            tunnel.close(); tunnel.deleteLater()
        locale.set_language('en'); dialog = self.dialog()
        dialog.busy=True; dialog.pending_profile={'method':'local'}; dialog.opening=False
        original=_KO["text_401ea14313c0"]
        dialog._probed(False,original,{})
        self.assertEqual(dialog.error.text(),original)
        self.assertEqual(dialog.error.toolTip(),original)

    def test_real_health_probe_emits_localized_app_guidance_for_success_and_failure(self):
        class Reply(QObject):
            readyRead=Signal();finished=Signal()
            def __init__(self,ok):
                super().__init__();self.ok=ok;self.body=json.dumps({'service':'efantas-ops-web','ok':True}).encode()
            def isOpen(self):return True
            def readAll(self):
                value,self.body=self.body,b'';return QByteArray(value)
            def error(self):return QNetworkReply.NetworkError.NoError if self.ok else QNetworkReply.NetworkError.ConnectionRefusedError
            def attribute(self,_):return 200
            def abort(self):pass
        class Network(QObject):
            def setProxy(self,_):pass
            def get(self,_):self.reply=Reply(self.ok);return self.reply
        for language in ('ko','en'):
            locale.set_language(language)
            for ok in (True,False):
                with self.subTest(language=language,ok=ok),patch.object(transport,'QNetworkAccessManager',Network):
                    probe=transport.HealthProbe();probe.network.ok=ok;result=[]
                    probe.finished.connect(lambda *values:result.append(values))
                    probe.start('http://127.0.0.1:19876');probe.network.reply.finished.emit()
                    self.assertEqual(result[0][0],ok)
                    self.assertEqual(result[0][1],locale.text('connection.native.dialog.probe_ok' if ok else 'connection.native.dialog.probe_failed'))
                    if language=='en':self.assertFalse(any(_KO["text_64ee5293d31b"]<=c<=_KO["text_96c91a36d9d5"] for c in result[0][1]))
                    probe.deleteLater()

    def test_real_ssh_exit_keeps_os_stderr_separate_from_localized_summary(self):
        locale.set_language('en'); tunnel = transport.SshTunnel(self.profile)
        raw=_KO["text_165cbe5def79"]
        tunnel.process=SimpleNamespace(readAllStandardError=lambda:QByteArray(raw.encode()))
        tunnel._ended(1)
        self.assertIn('login was rejected',tunnel.message)
        self.assertEqual(tunnel.message,locale.text('connection.native.dialog.ssh_auth_failed',locale='en'))
        self.assertEqual(tunnel.output,raw)
        dialog=self.dialog();dialog._tunnel_changed('failed',tunnel.message)
        self.assertEqual(dialog.error.text(),tunnel.message)
        self.assertEqual(dialog.error.toolTip(),'')
        tunnel.output='prefix-'+'x'*5000+raw
        tunnel.process.readAllStandardError=lambda:QByteArray()
        tunnel._ended(1)
        self.assertEqual(tunnel.message,locale.text('connection.native.dialog.ssh_auth_failed',locale='en'))
        self.assertTrue(tunnel.output.endswith(raw))
        self.assertLessEqual(len(tunnel.output),65536)
        tunnel.closed=True;tunnel.deleteLater()

    def test_transport_loss_adds_english_reconnect_guidance_without_changing_raw_detail(self):
        locale.set_language('en')
        window=SimpleNamespace(closed=False,transport_failed=False,api_client=Mock(),server_tools=Mock(),
            assistant_client=SimpleNamespace(origin='synthetic',mcp=Mock()),connection_client=Mock())
        for key in ('prompt_flow','control_client','feedback_client','promotion_client','registration_client',
                'chain_client','monitor_client','sllm_client','insights','photo_tasks','task_extensions',
                'local_llm_client','first_setup'):
            setattr(window,key,Mock())
        raw=_KO["text_6a27bf2e8ac2"]
        launch.PreviewWindow._transport_changed(window,'failed',raw)
        message=window.connection_client.lost.call_args.args[0]
        self.assertTrue(message.startswith(raw+'\n'))
        self.assertIn('Reconnect to the same server',message)
        self.assertTrue(window.transport_failed);self.assertFalse(window.api_client.transport_available)


if __name__ == '__main__': unittest.main()
