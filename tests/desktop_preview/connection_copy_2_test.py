"""Bounded SSH diagnostics, stable repair copy and accurate identity-loss messages."""
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QProcess
from native_connection_test import Probe
from PySide6.QtTest import QTest
import transport_copy_test as previous
from native_connection_test import APP, launch, profiles
from photo_tasks_test import Fixture

transport, dialog_module, locale = previous.transport, previous.dialog_module, previous.locale
_KO = json.loads((Path(__file__).resolve().parent/'fixtures'/'ko'/'connection_copy.json').read_text(encoding='utf-8'))


class ConnectionCopyTest(unittest.TestCase):
    def setUp(self):
        previous.TransportCopyTest.setUp(self)
        original = dialog_module.local_module
        def local(name):
            if name == 'connection_transport':
                from types import SimpleNamespace
                return SimpleNamespace(HealthProbe=Probe, SshTunnel=transport.SshTunnel)
            return original(name)
        patcher = patch.object(dialog_module, 'local_module', side_effect=local)
        patcher.start(); self.addCleanup(patcher.stop)

    tearDown = previous.TransportCopyTest.tearDown
    tunnel = previous.TransportCopyTest.tunnel

    def test_copy_fixture_never_starts_a_real_health_request_when_shown(self):
        with patch.object(transport.QNetworkAccessManager, 'get', return_value=Mock()) as request:
            dialog = dialog_module.ConnectionDialog(Path(self.temporary.name)); self.dialogs.append(dialog)
            dialog.show(); QTest.qWait(40)
            self.assertTrue(dialog.guide.probes)
            request.assert_not_called()

    def test_large_process_diagnostics_do_not_expand_dialog_and_remain_bounded_on_hover(self):
        for language in ('ko','en'):
            locale.set_language(language)
            dialog = dialog_module.ConnectionDialog(Path(self.temporary.name)); self.dialogs.append(dialog)
            dialog.resize(790,760); dialog.show(); QTest.qWait(30)
            expected = locale.text('connection.native.dialog.ssh_auth_failed',locale=language)
            dialog._tunnel_changed('failed',expected); QTest.qWait(30)
            geometry = (dialog.size(),dialog.tabs.size(),dialog.error.heightForWidth(dialog.error.width()))
            raw = ('debug1: private fixture path /home/fixture/.ssh/id_key\n'*1800)+'Permission denied (publickey).'
            tunnel,changes = self.tunnel();dialog.tunnel = tunnel
            tunnel.changed.connect(dialog._tunnel_changed)
            with patch.object(tunnel.process,'readAllStandardError',return_value=QByteArray(raw.encode())):
                tunnel.process.finished.emit(255,QProcess.ExitStatus.NormalExit)
            QTest.qWait(30)
            self.assertEqual(changes[0],('failed',expected))
            self.assertEqual(dialog.error.text(),expected)
            self.assertEqual(dialog.error.accessibleDescription(),expected)
            self.assertEqual(dialog.error.toolTip(),raw[-4096:])
            self.assertLessEqual(len(tunnel.output),65536)
            self.assertEqual((dialog.size(),dialog.tabs.size(),dialog.error.heightForWidth(dialog.error.width())),geometry)
            # Legacy adapters that append raw text must have the same layout.
            dialog._tunnel_changed('failed',expected+'\n'+raw)
            QTest.qWait(30)
            self.assertEqual(dialog.error.text(),expected)
            self.assertEqual(dialog.error.accessibleDescription(),expected)
            self.assertLessEqual(len(dialog.error.toolTip()),4096)
            self.assertEqual((dialog.size(),dialog.tabs.size(),dialog.error.heightForWidth(dialog.error.width())),geometry)
            # _cleanup owns this Qt object and schedules its deletion.
            self.tunnels.remove(tunnel)

    def test_ssh_repair_preserves_original_note_and_local_repair_has_its_own_copy(self):
        for language in ('ko','en'):
            locale.set_language(language)
            for method in ('ssh','local','forwarded'):
                raw={'name':'Fixture','method':method,'device':'desktop','origin':'http://127.0.0.1:18790',
                     'ssh_host':'fixture.invalid','ssh_user':'fixture','usage':'view'}
                profile=profiles.normalize(raw)
                dialog=dialog_module.ConnectionDialog(Path(self.temporary.name),current_profile=profile,reconnect=True,
                    reconnect_server_instance_id='fixture_server',reconnect_permissions={})
                self.dialogs.append(dialog)
                key='reconnect_note' if method=='ssh' else 'local_reconnect_note'
                expected=_KO[key] if language=='ko' else locale.text('connection.native.dialog.'+key,locale='en')
                self.assertEqual(dialog.note.text(),expected)
                self.assertFalse(dialog.permissions.isEnabled())
                if method!='ssh':self.assertNotIn('SSH',dialog.note.text())

    def test_identity_change_copy_distinguishes_saved_consent_from_manual_connection(self):
        fixture=Fixture();self.addCleanup(fixture.close)
        for language in ('ko','en'):
            for remembered in (False,True):
                directory=Path(self.temporary.name)/f'{language}-{remembered}';directory.mkdir()
                profile=profiles.normalize({'name':'Fixture','method':'local','origin':fixture.origin,'device':'desktop'})
                consent={'server_instance_id':fixture.server_id,'consent_id':'fixture'} if remembered else None
                window=launch.PreviewWindow(directory,api_url=fixture.origin,connection_profile=profile,
                    connection_server_instance_id=fixture.server_id,connection_consent=consent)
                try:
                    window.compatibility_client.close();locale.set_language(language)
                    window.photo_tasks.state['connection_reason']='server_instance_mismatch'
                    window.photo_tasks.stateChanged.emit('{}')
                    self.assertTrue(window.transport_failed)
                    key='resume_identity_changed' if remembered else 'connection_identity_changed'
                    expected=_KO[key] if language=='ko' else locale.text('native.launch.'+key,locale='en')
                    self.assertTrue(window.connection_client.message.startswith(expected),window.connection_client.message)
                    if not remembered:
                        self.assertNotIn('saved permissions',window.connection_client.message)
                        self.assertNotIn(_KO['saved_permissions'],window.connection_client.message)
                finally:
                    window.exit_approved=True;window.close();window.deleteLater()
                    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


if __name__=='__main__':unittest.main()
