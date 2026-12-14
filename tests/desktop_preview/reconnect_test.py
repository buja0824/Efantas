"""Repair identity and automatic consent are independent; fresh recovery is explicit."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import tempfile
import unittest

from connection_repair_test import APP, connection, launch, profiles, resume, Probe, Tunnel


from connection_test_isolation import isolate_connection_discovery

class ReconnectRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(); self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        isolate_connection_discovery(self, connection)
        self.profile = profiles.ProfileStore(self.root).save({'name':'Explicit SSH', 'method':'ssh',
            'device':'embedded','ssh_host':'fixture.invalid','ssh_user':'fixture','work_target':'remote','usage':'run'})
        self.permissions = {key:key in resume.RUN_FEATURES for key in resume.PERMISSIONS}
        self.binding = resume.prepare(self.root,self.profile,self.permissions,remember=True,usage='run',server_instance_id='fixture_server')
        original = connection.local_module
        self.mock = patch.object(connection,'local_module',side_effect=lambda name:
            SimpleNamespace(HealthProbe=Probe,SshTunnel=Tunnel) if name=='connection_transport' else original(name))
        self.mock.start();self.addCleanup(self.mock.stop)

    def dialog(self, **values):
        options=dict(current_profile=self.profile,reconnect=True,reconnect_consent=self.binding,
            reconnect_server_instance_id='fixture_server',reconnect_permissions=self.permissions)
        options.update(values); value=connection.ConnectionDialog(self.root,**options)
        self.addCleanup(value.close);return value

    def finish(self, value, sid='fixture_server', ok=True):
        value.accept()
        value.probe.finished.emit(ok,'Synthetic health',{'instance_id':sid,'mode':'edge','device':{'host':'remote'}})

    def test_pending_consent_before_first_ready_never_blocks_same_server_repair(self):
        # A: the first transport failed before startup consent confirmation.
        value=self.dialog();self.finish(value)
        self.assertIsNotNone(value.options)
        self.assertNotIn('connection_consent',value.options)
        self.assertEqual(value.options['connection_server_instance_id'],'fixture_server')
        self.assertFalse(resume._read(self.root)['confirmed'])
        self.assertIsNone(resume.restore(self.root))
        value.options['connection_transport'].close()

    def test_failed_health_can_be_retried_without_a_new_auto_receipt(self):
        # B: one health request failed; retry is a user action, not an auto loop.
        value=self.dialog();self.finish(value,ok=False)
        self.assertIsNone(value.options);self.assertFalse(value.busy)
        self.finish(value)
        self.assertIsNotNone(value.options)
        self.assertNotIn('connection_consent',value.options)
        self.assertFalse(resume._read(self.root)['confirmed'])
        value.options['connection_transport'].close()

    def test_save_then_cancel_cannot_strand_the_original_window(self):
        # G: a saved address preference revokes automatic connection only.
        self.assertTrue(resume.confirm(self.root,self.profile,self.permissions,binding=self.binding,server_instance_id='fixture_server'))
        ordinary=connection.ConnectionDialog(self.root,current_profile=self.profile);self.addCleanup(ordinary.close)
        ordinary.save_profile();ordinary.reject()
        self.assertIsNone(resume.restore(self.root))
        value=self.dialog();self.finish(value)
        self.assertIsNotNone(value.options);self.assertNotIn('connection_consent',value.options)
        self.assertFalse((self.root/'last-connection.json').exists())
        value.options['connection_transport'].close()

    def test_unknown_or_changed_identity_requires_new_feature_review(self):
        for old_sid,new_sid in ((None,'fixture_server'),('fixture_server','replacement'),(None,None)):
            with self.subTest(old=old_sid,new=new_sid):
                value=self.dialog(reconnect_server_instance_id=old_sid)
                self.finish(value,new_sid)
                self.assertIsNone(value.options)
                self.assertFalse(value.fresh_button.isHidden())
                value.fresh_button.click()
                self.assertFalse(value.reconnect);self.assertTrue(value.fresh_connection)
                self.assertTrue(value.permissions.isEnabled());self.assertTrue(value.environment.isEnabled())
                self.assertFalse(any(getattr(value,key.removeprefix('allow_')).isChecked() for key in resume.PERMISSIONS))
                self.assertFalse(value.remember_usage.isChecked())
                self.finish(value,new_sid)
                self.assertIsNotNone(value.options)
                self.assertFalse(any(value.options.get(key) for key in resume.PERMISSIONS))
                self.assertNotIn('connection_consent',value.options)
                self.assertEqual(value.options.get('connection_server_instance_id'),new_sid)
                value.options['connection_transport'].close()

    def test_local_identity_quarantine_probes_again_and_allows_explicit_fresh_choice(self):
        profile=profiles.ProfileStore(self.root).save({'name':'Local fixture','method':'local','device':'desktop','origin':'http://127.0.0.1:19876'})
        value=self.dialog(current_profile=profile,reconnect_server_instance_id='prior_server')
        value.accept();self.assertTrue(value.busy)
        value.probe.finished.emit(True,'Synthetic health',{'instance_id':'replacement','mode':'edge','device':{'host':'local'}})
        self.assertIsNone(value.options)
        value.fresh_button.click();value.accept();self.assertTrue(value.busy)
        value.probe.finished.emit(True,'Synthetic health',{'instance_id':'replacement','mode':'edge','device':{'host':'local'}})
        self.assertIsNotNone(value.options);self.assertNotIn('connection_transport',value.options)
        self.assertEqual(value.options['connection_server_instance_id'],'replacement')
        self.assertFalse(any(value.options.get(key) for key in resume.PERMISSIONS))

    def old_window(self, sid='fixture_server', *, failed=True, download=False):
        return SimpleNamespace(closed=False,transport_failed=failed,reconnect_available=lambda:failed and not download,
            connection_server_instance_id=sid,connection_permissions=self.permissions,
            api_client=SimpleNamespace(identity=profiles.identity(self.profile),origin='http://127.0.0.1:19876'),
            connection_blocker=lambda:'Unresolved original request',close=Mock(),deleteLater=Mock(),setEnabled=Mock(),
            setup_client=SimpleNamespace(phase='idle'),assistant_client=SimpleNamespace(session_settings=lambda:{}),
            inline_module=SimpleNamespace(information=Mock()))

    def replacement(self, old, options, *, fresh=False):
        controller=launch.WorkspaceController(APP,self.root);controller.window=old;controller.changing=True;opened=[]
        def new_window(value):
            opened.append(value);controller.window=SimpleNamespace(assistant_client=SimpleNamespace(restore_session=Mock()))
        with patch.object(controller,'open',side_effect=new_window),patch.object(launch.QCoreApplication,'sendPostedEvents'):
            controller._replace(options,fresh_connection=fresh,repair_connection=not fresh)
        return controller,opened

    def test_controller_rechecks_identity_and_requires_explicit_fresh_authority(self):
        for old_sid,new_sid,fresh,allowed in [('fixture_server','fixture_server',False,True),
                ('fixture_server','replacement',False,False),(None,'fixture_server',False,False),
                (None,'replacement',True,True)]:
            old=self.old_window(old_sid);tunnel=Tunnel(self.profile);tunnel.start()
            options={'connection_profile':self.profile,'connection_transport':tunnel,'api_url':tunnel.origin,
                     'connection_server_instance_id':new_sid,**self.permissions}
            controller,opened=self.replacement(old,options,fresh=fresh)
            self.assertEqual(bool(opened),allowed)
            self.assertFalse(controller.changing)
            if allowed:old.close.assert_called_once()
            else:self.assertTrue(tunnel.closed);old.close.assert_not_called()
            tunnel.close()

    def test_explicit_fresh_cannot_bypass_live_work_or_file_save(self):
        for failed,download in [(False,False),(True,True)]:
            old=self.old_window(failed=failed,download=download)
            controller,opened=self.replacement(old,{},fresh=True)
            self.assertEqual(opened,[]);old.close.assert_not_called()
            self.assertIs(controller.window,old)

    def test_fresh_handoff_preserves_only_a_current_new_opt_in(self):
        for revoke in (False,True):
            with self.subTest(revoked_after_dialog=revoke):
                binding=resume.prepare(self.root,self.profile,self.permissions,remember=True,usage='run',server_instance_id='new_server')
                if revoke: resume.revoke(self.root)
                old=self.old_window();tunnel=Tunnel(self.profile);tunnel.start()
                options={'connection_profile':self.profile,'connection_transport':tunnel,'api_url':tunnel.origin,
                    'connection_server_instance_id':'new_server','connection_consent':binding,**self.permissions}
                _,opened=self.replacement(old,options,fresh=True)
                self.assertEqual(len(opened),1)
                self.assertEqual(opened[0].get('connection_consent'),None if revoke else binding)
                self.assertIsNone(resume.restore(self.root))
                tunnel.close()


if __name__=='__main__':unittest.main()
