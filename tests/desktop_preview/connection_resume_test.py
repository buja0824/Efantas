"""Regression: explicit consent survives neither opt-out nor failed downgrade."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_resume_test.json").read_text(encoding="utf-8")
)

from pathlib import Path
import json
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget
from native_connection_test import load, Probe, Tunnel

launch=load('launch'); dialog_module=load('connection_dialog'); resume=load('connection_resume')
profiles=load('connection_profiles'); locale=load('app_locale'); transfer_module=load('input_transfer')
APP=QApplication.instance() or QApplication([])


from connection_test_isolation import isolate_connection_discovery

class ConnectionResumeTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);locale.set_language('ko');self.addCleanup(locale.set_language,'ko')
        isolate_connection_discovery(self, dialog_module)
        self.profile=profiles.ProfileStore(self.root).save({'name':'Explicit choice', 'method':'local',
            'device':'desktop','origin':'http://127.0.0.1:18790','work_target':'local','usage':'run'})
        self.permissions={key:key in resume.RUN_FEATURES for key in resume.PERMISSIONS}
        self.dialogs=[]

    def prepare(self, *, usage='run', remember=True, confirmed=True, profile=None, permissions=None):
        profile=profile or self.profile; permissions=self.permissions if permissions is None else permissions
        self.binding=resume.prepare(self.root,profile,permissions,remember=remember,usage=usage,server_instance_id='fixture_server')
        if confirmed:resume.confirm(self.root,profile,permissions,binding=self.binding,server_instance_id='fixture_server')

    def dialog(self):
        value=dialog_module.ConnectionDialog(self.root);self.dialogs.append(value);self.addCleanup(value.close)
        value.guide.required_target=lambda:'local';value.profile_value=lambda:dict(self.profile)
        value.remember_usage.setChecked(True);value._probed_server_instance_id='fixture_server'
        return value

    def controller(self):
        value=launch.WorkspaceController(APP,self.root)
        value.window=SimpleNamespace(closed=False,welcome=True,
            setup_client=SimpleNamespace(phase='idle',refresh=Mock(),set_message=Mock()),
            page=SimpleNamespace(runJavaScript=Mock()))
        value.guided_connect=Mock();original=launch.local_module
        helper=patch.object(launch,'local_module',side_effect=lambda name:
            SimpleNamespace(HealthProbe=Probe,SshTunnel=Tunnel) if name=='connection_transport' else original(name))
        helper.start();self.addCleanup(helper.stop);self.addCleanup(value.cancel_saved_connection)
        return value

    def test_real_dialog_change_handoff_confirms_opt_in_once_on_the_new_window(self):
        class Api(QObject):
            connectionChanged=Signal(str)
            origin=self.profile['origin'];running=True;transport_available=True
        class Setup(QObject):
            connectRequested=Signal(dict)
        def apply(dialog, parent):
            dialog.guide.required_target=lambda:'local'
            dialog.usage.setCurrentIndex(dialog.usage.findData('run'))
            dialog.remember_usage.setChecked(True)
            dialog._probed_server_instance_id='fixture_server'
            dialog._complete(self.profile)
            self.assertIsNotNone(dialog.options)
            self.assertIsNone(resume.restore(self.root))
            return True
        class Window(QWidget):
            connectionRequested=Signal()
            previewRequested=Signal()
            def __init__(window,directory,**options):
                super().__init__();window.closed=False;window.transport_failed=False
                window.connection_action=Mock();window.setup_client=Setup(window)
                window.api_client=Api(window) if options.get('api_url') else None
                window.connection_profile=options.get('connection_profile')
                window.connection_permissions={key:options.get(key) is True for key in resume.PERMISSIONS}
                window.connection_blocker=lambda:''
                window.reconnect_available=lambda:False
                window.inline_module=SimpleNamespace(exec_dialog=apply)
        controller=launch.WorkspaceController(APP,self.root)
        def replace(options, **_intent):
            controller.window.close();controller.window.deleteLater()
            controller.open(options,show=False);controller.changing=False
        controller._replace=replace
        original=launch.local_module
        with patch.object(launch,'local_module',side_effect=lambda name:SimpleNamespace(HealthProbe=Probe) if name=='connection_transport' else original(name)), patch.object(launch,'PreviewWindow',Window), patch.object(launch,'remember_connection_permissions',wraps=launch.remember_connection_permissions) as remember:
            controller.open({'welcome':True},show=False)
            controller.change();APP.processEvents()
            self.assertIsNotNone(controller.window.api_client)
            controller.window.api_client.connectionChanged.emit(json.dumps({'status':'ready'}))
            controller.window.resume_health_probe.finished.emit(True,'Synthetic health',{'mode':'edge','device':{'host':'local'},'instance_id':'fixture_server'})
            self.assertIsNotNone(resume.restore(self.root))
            controller.window.api_client.connectionChanged.emit(json.dumps({'status':'ready'}))
            self.assertEqual(remember.call_count,1)
            controller.window.close();controller.window.deleteLater()

    def test_valid_bound_v1_response_confirms_pending_consent_without_legacy_routes(self):
        self.prepare(confirmed=False)
        class Api(QObject):
            connectionChanged=Signal(str)
            origin=self.profile['origin'];identity=profiles.identity(self.profile)
            running=True;transport_available=True
        class Photos(QObject):
            stateChanged=Signal(str)
        class Setup(QObject):
            connectRequested=Signal(dict)
        class Window(QWidget):
            connectionRequested=Signal();previewRequested=Signal()
            def __init__(window,directory,**options):
                super().__init__();window.closed=False;window.transport_failed=False
                window.connection_action=Mock();window.setup_client=Setup(window);window.api_client=Api(window)
                window.connection_profile=options['connection_profile'];window.connection_permissions=self.permissions
                window.photo_tasks=Photos(window);window.photo_tasks.api_client=window.api_client
                window.photo_tasks.origin=window.api_client.origin;window.photo_tasks.identity=window.api_client.identity
                window.photo_tasks.state={'connection':'ready','supported':False,'server_instance_id':'fixture_server'}
        controller=launch.WorkspaceController(APP,self.root)
        original=launch.local_module
        with patch.object(launch,'local_module',side_effect=lambda name:SimpleNamespace(HealthProbe=Probe) if name=='connection_transport' else original(name)), patch.object(launch,'PreviewWindow',Window), patch.object(launch,'remember_connection_permissions',wraps=launch.remember_connection_permissions) as remember:
            window=controller.open({'connection_profile':self.profile,'connection_consent':self.binding},show=False);photos=window.photo_tasks
            window.api_client.connectionChanged.emit(json.dumps({'status':'offline','reason':'unsupported_endpoint'}))
            photos.stateChanged.emit('{}');self.assertIsNone(resume.restore(self.root))
            photos.state.update(supported=True,server_instance_id=None)
            photos.stateChanged.emit('{}');self.assertIsNone(resume.restore(self.root))
            photos.state['server_instance_id']='fixture_server';window.api_client.transport_available=False
            photos.stateChanged.emit('{}');self.assertIsNone(resume.restore(self.root))
            window.api_client.transport_available=True;photos.identity='foreign'
            photos.stateChanged.emit('{}');self.assertIsNone(resume.restore(self.root))
            photos.identity=window.api_client.identity;photos.stateChanged.emit('{}')
            window.resume_health_probe.finished.emit(True,'Synthetic health',{'mode':'edge','device':{'host':'local'},'instance_id':'fixture_server'})
            self.assertIsNotNone(resume.restore(self.root));self.assertEqual(remember.call_count,1)
            photos.stateChanged.emit('{}');window.api_client.connectionChanged.emit(json.dumps({'status':'ready'}))
            self.assertEqual(remember.call_count,1);window.close();window.deleteLater()

    def test_legacy_v1_receipt_and_saved_ssh_never_reconnect(self):
        (self.root/'last-connection.json').write_text(json.dumps({'version':1,'identity':profiles.identity(self.profile),'permissions':self.permissions}))
        self.assertIsNone(resume.restore(self.root))
        profiles.ProfileStore(self.root).save({'method':'ssh','ssh_host':'never-connect.invalid','ssh_user':'fixture','usage':'run'})
        controller=self.controller()
        self.assertFalse(controller.restore_saved_connection());self.assertIsNone(controller._saved_attempt)

    def test_explicit_remember_waits_for_success_and_confirmed_refresh_does_not_write_again(self):
        self.prepare(confirmed=False)
        self.assertIsNone(resume.restore(self.root))
        self.assertTrue(resume.confirm(self.root,self.profile,self.permissions,binding=self.binding,server_instance_id='fixture_server'))
        self.assertIsNotNone(resume.restore(self.root))
        with patch.object(resume,'_write',side_effect=AssertionError('must not rewrite confirmed receipt')):
            self.assertFalse(resume.confirm(self.root,self.profile,self.permissions,binding=self.binding,server_instance_id='fixture_server'))

    def test_dialog_remember_off_removes_old_wide_authorization_before_connection_ready(self):
        self.prepare();dialog=self.dialog();dialog.remember_usage.setChecked(False)
        dialog._complete(self.profile)
        self.assertIsNotNone(dialog.options)
        launch.remember_connection_permissions(self.root,dialog.options['connection_profile'],dialog.options,binding=dialog.options.get('connection_consent'),server_instance_id='fixture_server')
        self.assertIsNone(resume.restore(self.root));self.assertFalse((self.root/'last-connection.json').exists())

    def test_dialog_custom_never_restores_individual_permissions(self):
        self.prepare();dialog=self.dialog();dialog.usage.setCurrentIndex(dialog.usage.findData('custom'))
        dialog.search.setChecked(True);dialog.restart.setChecked(True);dialog.server_tools.setChecked(True)
        dialog._complete(self.profile)
        self.assertTrue(dialog.options['allow_restart'])
        launch.remember_connection_permissions(self.root,dialog.options['connection_profile'],dialog.options,binding=dialog.options.get('connection_consent'),server_instance_id='fixture_server')
        self.assertIsNone(resume.restore(self.root))

    def test_later_view_only_choice_revokes_old_write_permissions_even_if_probe_fails(self):
        self.prepare();dialog=self.dialog();dialog.usage.setCurrentIndex(dialog.usage.findData('view'))
        dialog.probe.start=Mock();dialog._begin(True)
        self.assertIsNone(resume.restore(self.root));self.assertTrue(dialog.busy)
        dialog._probed(False,'Synthetic failure',{})
        self.assertIsNone(dialog.options);self.assertIsNone(resume.restore(self.root))

    def test_save_address_alone_invalidates_previous_auto_restore(self):
        self.prepare();dialog=self.dialog();dialog.save_profile()
        self.assertIsNone(resume.restore(self.root));self.assertIsNone(dialog.options)

    def test_standard_run_confirmed_only_preserves_five_standard_permissions(self):
        dialog=self.dialog();dialog.usage.setCurrentIndex(dialog.usage.findData('run'));dialog._complete(self.profile)
        self.assertIsNone(resume.restore(self.root))
        launch.remember_connection_permissions(self.root,dialog.options['connection_profile'],dialog.options,binding=dialog.options.get('connection_consent'),server_instance_id='fixture_server')
        options=resume.restore(self.root)
        self.assertEqual({key for key in resume.PERMISSIONS if options[key]},set(resume.RUN_FEATURES))
        self.assertNotIn('ssh_key',json.dumps(json.loads((self.root/'last-connection.json').read_text())))

    def test_view_confirmation_persists_no_write_permissions(self):
        dialog=self.dialog();dialog.usage.setCurrentIndex(dialog.usage.findData('view'));dialog._complete(self.profile)
        launch.remember_connection_permissions(self.root,dialog.options['connection_profile'],dialog.options,binding=dialog.options.get('connection_consent'),server_instance_id='fixture_server')
        options=resume.restore(self.root)
        self.assertTrue(options);self.assertFalse(any(options[key] for key in resume.PERMISSIONS))

    def test_changed_analysis_target_unknown_or_sample_is_refused_without_handoff(self):
        for health in ({'mode':'sample','device':{'host':'local'}}, {'mode':'edge','device':{'host':'another-device'}}, {}):
            with self.subTest(health=health):
                self.prepare();controller=self.controller();self.assertTrue(controller.restore_saved_connection())
                controller._saved_attempt['probe'].finished.emit(True,'Synthetic health',health)
                controller.guided_connect.assert_not_called();self.assertIsNone(controller._saved_attempt)
                self.assertEqual(controller.window.setup_client.phase,'error')

    def test_cancelling_restore_clears_checking_status(self):
        self.prepare();controller=self.controller();controller.restore_saved_connection();controller.cancel_saved_connection()
        self.assertEqual(controller.window.setup_client.phase,'idle')
        self.assertEqual(controller.window.setup_client.set_message.call_args.args[0],'choose_device')

    def test_changed_profile_or_forged_optional_permission_does_not_restore(self):
        self.prepare();stored=json.loads((self.root/'last-connection.json').read_text());stored['permissions']['allow_restart']=True
        (self.root/'last-connection.json').write_text(json.dumps(stored));self.assertIsNone(resume.restore(self.root))
        self.prepare();profiles.ProfileStore(self.root).save({**self.profile,'work_target':'remote'})
        self.assertIsNone(resume.restore(self.root))

    def test_english_transfer_guidance_keeps_raw_server_error(self):
        locale.set_language('en');api=SimpleNamespace(identity='synthetic',origin='http://127.0.0.1:18790',running=True,transport_available=True)
        value=transfer_module.InputTransfer(api,self.root/'upload.json');self.addCleanup(value.close)
        value.upload(str(self.root/'missing.mp4'))
        self.assertIn('Select a non-empty video file',value.state['message'])
        self.assertTrue(value.state['message_key'].startswith('native.input_transfer.'))
        picker=load('source_picker');help_module=load('connection_help')
        source_dialog=picker.SourceDialog({}, {'runtime':{'host':'local'}},help_module,
            SimpleNamespace(term_help=False,term_help_delay=1.5));self.addCleanup(source_dialog.close)
        locale.set_language('ko');value.upload(str(self.root/'missing.mp4'))
        source_dialog.transfer_changed(value.state)
        self.assertIn('Select a non-empty video file',source_dialog.status.text())
        value.busy=True;value.receipt={'command_id':'a'*32,'job_id':'up_1_ab'}
        value.request=lambda method,path,body,ready:ready(200,{'job_id':'up_1_ab','command_id':'a'*32,'state':'failed','error':_KO["text_1c6f6151f662"]},True)
        value.refresh();self.assertEqual(value.state['message'],_KO["text_1c6f6151f662"])


if __name__=='__main__':unittest.main()
