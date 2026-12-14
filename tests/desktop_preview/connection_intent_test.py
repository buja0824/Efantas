"""Explicit connection choices survive failures; repair alone retains old rights."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import reconnect_test as recovery
from connection_repair_test import APP, connection, launch, profiles, resume, Tunnel


class ConnectionIntentTest(unittest.TestCase):
    setUp = recovery.ReconnectRecoveryTest.setUp
    dialog = recovery.ReconnectRecoveryTest.dialog
    old_window = recovery.ReconnectRecoveryTest.old_window

    def controller(self, old):
        controller = launch.WorkspaceController(APP, self.root)
        controller.window = old
        controller.changing = False
        opened = []
        def new(value):
            opened.append(value)
            controller.window = SimpleNamespace(assistant_client=SimpleNamespace(restore_session=Mock()))
        controller.open = new
        return controller, opened

    def options(self, permissions=None):
        tunnel = Tunnel(self.profile); tunnel.start()
        self.addCleanup(tunnel.close)
        return {'connection_profile':self.profile,'connection_transport':tunnel,'api_url':tunnel.origin,
                'connection_server_instance_id':'fixture_server', **(permissions or self.permissions)}

    def replace(self, old, options, **kwargs):
        controller, opened = self.controller(old)
        with patch.object(launch.QCoreApplication, 'sendPostedEvents'):
            controller._replace(options, **kwargs)
        return controller, opened

    def test_ordinary_dialog_keeps_view_feedback_and_new_remember_choice_if_transport_fails_during_it(self):
        for choice in ('view','feedback','remember-view'):
            with self.subTest(choice=choice):
                old = self.old_window(failed=False)
                old.connection_profile = self.profile
                old.connection_consent = None
                old.connection_blocker = lambda: '' if not old.transport_failed else 'Unresolved previous request'
                old.reconnect_available = lambda: old.transport_failed
                controller, opened = self.controller(old)
                dialogs = []
                def create(*args, **kwargs):
                    kwargs.pop('switching', None); kwargs.pop('current_origin', None)
                    value = connection.ConnectionDialog(self.root, **kwargs)
                    dialogs.append(value)
                    return value
                def choose(dialog, parent):
                    self.assertFalse(dialog.reconnect)
                    old.transport_failed = True
                    dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('remote' if choice != 'feedback' else 'manual'))
                    dialog.usage.setCurrentIndex(dialog.usage.findData('view' if choice != 'feedback' else 'custom'))
                    if choice == 'feedback':
                        for key in resume.PERMISSIONS:
                            getattr(dialog,key.removeprefix('allow_')).setChecked(key == 'allow_feedback')
                    dialog.remember_usage.setChecked(choice == 'remember-view')
                    dialog._begin(True)
                    dialog.probe.finished.emit(True,'fixture',{'instance_id':'fixture_server','mode':'edge','device':{'host':'remote'}})
                    self.assertIsNotNone(dialog.options)
                    return True
                old.inline_module.exec_dialog = choose
                original = launch.local_module
                with patch.object(launch,'local_module',side_effect=lambda name: SimpleNamespace(ConnectionDialog=create) if name=='connection_dialog' else original(name)), \
                     patch.object(launch.QTimer,'singleShot',side_effect=lambda _delay,fn:fn()), \
                     patch.object(launch.QCoreApplication,'sendPostedEvents'):
                    controller.change()
                self.assertEqual(len(opened),1)
                self.assertEqual([k for k in resume.PERMISSIONS if opened[0].get(k)], ['allow_feedback'] if choice=='feedback' else [])
                if choice=='remember-view':
                    binding = opened[0]['connection_consent']
                    self.assertTrue(resume.pending(self.root,opened[0]['connection_profile'],opened[0],binding))
                    self.assertTrue(resume.confirm(self.root,opened[0]['connection_profile'],opened[0],binding=binding,server_instance_id='fixture_server'))
                    self.assertEqual(resume.restore(self.root)['connection_consent'],binding)

    def test_only_explicit_repair_restores_authoritative_permissions(self):
        for repair in (False,True):
            old=self.old_window(); options=self.options({k:False for k in resume.PERMISSIONS})
            _,opened=self.replace(old,options,repair_connection=repair,fresh_connection=not repair)
            self.assertEqual(len(opened),1)
            self.assertEqual({k:opened[0].get(k,False) for k in resume.PERMISSIONS}, self.permissions if repair else {k:False for k in resume.PERMISSIONS})

    def test_local_and_forwarded_repair_require_same_origin_and_identity(self):
        for method in ('local','forwarded'):
            for mismatch in (False,True):
                old=self.old_window(); profile=profiles.normalize({'name':'fixture','method':method,'origin':'http://127.0.0.1:19876','device':'desktop'})
                old.api_client.identity=profiles.identity(profile)
                options={'connection_profile':profile,'api_url':profile['origin'] if not mismatch else 'http://127.0.0.1:19877',
                         'connection_server_instance_id':'fixture_server',**self.permissions}
                _,opened=self.replace(old,options,repair_connection=True)
                self.assertEqual(bool(opened),not mismatch)

    def test_failed_window_preview_recovers_but_never_closes_an_installing_workspace(self):
        for installing in (False,True):
            old=self.old_window();old.setup_client.phase='installing' if installing else 'idle'
            controller,opened=self.controller(old)
            with patch.object(launch.QTimer,'singleShot',side_effect=lambda _delay,fn:fn()), patch.object(launch.QCoreApplication,'sendPostedEvents'):
                controller.preview()
            self.assertEqual(bool(opened),not installing)
            if installing: old.close.assert_not_called()

    def test_guided_fresh_recovers_but_installation_blocks_before_and_after_queueing(self):
        for installing,late in ((False,False),(True,False),(False,True)):
            old=self.old_window();old.setup_client.phase='installing' if installing else 'idle';old.setup_client.refresh=Mock()
            controller,opened=self.controller(old);controller._reuse_guided_connection=Mock(return_value=False);queued=[]
            with patch.object(launch.QTimer,'singleShot',side_effect=lambda _delay,fn:queued.append(fn)), patch.object(launch.QCoreApplication,'sendPostedEvents'):
                controller.guided_connect(self.options())
                if late:old.setup_client.phase='installing'
                for callback in queued:callback()
            self.assertEqual(bool(opened),not installing and not late)
            if installing:self.assertEqual(queued,[])
            if installing or late:
                old.close.assert_not_called()
                self.assertEqual(old.setup_client.phase,'installing')

    def test_same_server_repair_retains_existing_installation_exception(self):
        old=self.old_window();old.setup_client.phase='installing'
        _,opened=self.replace(old,self.options(),repair_connection=True)
        self.assertEqual(len(opened),1)

    def test_discovery_choice_preserves_explicit_usage_and_repair_locks_permissions(self):
        ordinary=connection.ConnectionDialog(self.root,current_profile=self.profile);self.addCleanup(ordinary.close)
        ordinary.guide.items=[self.profile];ordinary.guide.list.clear();ordinary.guide.list.addItem('Fixture');ordinary.guide.list.setCurrentRow(0)
        ordinary.usage.setCurrentIndex(ordinary.usage.findData('view'))
        ordinary.guide.choose(None)
        self.assertEqual(ordinary.usage.currentData(),'view')
        value=self.dialog()
        self.assertFalse(value.permissions.isEnabled())
        self.assertFalse(value.search.isEnabled())


if __name__=='__main__':unittest.main()
