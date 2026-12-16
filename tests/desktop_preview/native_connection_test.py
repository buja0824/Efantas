"""Native connection recovery and translated forms; no server, SSH or device use."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "native_connection_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QStyle, QWidget

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'


def load(name):
    spec = importlib.util.spec_from_file_location('native_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


APP = QApplication.instance() or QApplication([])
locale = load('app_locale')
picker = load('source_picker')
info = load('server_info')
tools = load('server_tools')
launch = load('launch')
profiles = load('connection_profiles')


from connection_test_isolation import isolate_connection_discovery

class Probe(QObject):
    finished = Signal(bool, str, object)
    def __init__(self, parent=None):
        super().__init__(parent); self.origins = []; self.cancelled = False
    def start(self, origin): self.origins.append(origin)
    def cancel(self): self.cancelled = True


class Tunnel(QObject):
    changed = Signal(str, str)
    ready = Signal(str)
    def __init__(self, profile, parent=None):
        super().__init__(parent); self.profile = profile; self.state = 'idle'
        self.origin = 'http://127.0.0.1:19876'; self.starts = 0; self.closed = False
    def start(self):
        self.starts += 1; self.state = 'ready'; self.ready.emit(self.origin)
    def close(self): self.closed = True


class HealthClient(QObject):
    healthReady = Signal(str)
    origin = 'http://localhost:8792'
    def watchHealth(self, _value): pass
    def refreshHealth(self): pass


class NativeConnectionTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(); self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name); locale.set_language('ko')
        self.addCleanup(locale.set_language, 'ko')

    def profile(self, *, resume=True, **values):
        profile = profiles.ProfileStore(self.root).save({'name': 'Saved by user', 'device': 'desktop',
            'method': 'local', 'origin': 'http://127.0.0.1:18790', 'usage':'view',
            'work_target':'remote' if values.get('method') == 'ssh' else 'local', **values})
        if resume:
            module = launch.local_module('connection_resume')
            permissions = {key: profile.get('usage') == 'run' and key in module.RUN_FEATURES for key in module.PERMISSIONS}
            binding = module.prepare(self.root, profile, permissions, remember=True, usage=profile.get('usage'), server_instance_id='fixture_server')
            launch.remember_connection_permissions(self.root, profile, permissions, binding=binding, server_instance_id='fixture_server')
        return profile

    def test_no_saved_or_selected_profile_does_not_guess_a_connection(self):
        self.assertIsNone(launch.saved_connection_options(self.root))
        self.profile()
        file = self.root/'connections.json'; value = json.loads(file.read_text()); value['selected'] = None
        file.write_text(json.dumps(value)); self.assertIsNone(launch.saved_connection_options(self.root))

    def test_saved_and_legacy_usage_profiles_never_imply_reconnection_consent(self):
        for usage in (None, 'run', 'view'):
            self.profile(resume=False, usage=usage)
            self.assertIsNone(launch.saved_connection_options(self.root))

    def test_confirmed_explicit_standard_usage_restores_only_its_five_features(self):
        self.profile(usage='run')
        options = launch.saved_connection_options(self.root)
        self.assertEqual({key for key in launch.CONNECTION_PERMISSIONS if options[key]},
                         {'allow_registration', 'allow_configuration', 'allow_model_deploy', 'allow_search', 'allow_stop'})
        saved = json.loads((self.root/'last-connection.json').read_text())
        self.assertEqual(saved['version'], 3); self.assertIs(saved['confirmed'], True)
        self.assertEqual(saved['server_instance_id'], 'fixture_server');self.assertRegex(saved['consent_id'], r'^[a-f0-9]{32}$')
        self.assertNotIn('ssh_key', str(saved))

    def test_invalid_or_wrong_profile_receipt_does_not_enable_a_connection(self):
        self.profile(usage='run')
        path = self.root/'last-connection.json'; baseline = json.loads(path.read_text())
        for field, value in [('version', 1), ('identity', 'http://other.invalid'), ('permissions', {'allow_search': True})]:
            with self.subTest(field=field):
                path.write_text(json.dumps({**baseline, field: value}))
                self.assertIsNone(launch.saved_connection_options(self.root))
        baseline['permissions']['allow_search'] = 1; path.write_text(json.dumps(baseline))
        self.assertIsNone(launch.saved_connection_options(self.root))

    def controller(self):
        controller = launch.WorkspaceController(APP, self.root)
        controller.window = SimpleNamespace(closed=False, welcome=True,
            setup_client=SimpleNamespace(phase='idle', refresh=Mock(), set_message=Mock()),
            page=SimpleNamespace(runJavaScript=Mock()))
        controller.guided_connect = Mock()
        original = launch.local_module
        helper = patch.object(launch, 'local_module', side_effect=lambda name:
            SimpleNamespace(HealthProbe=Probe, SshTunnel=Tunnel) if name == 'connection_transport' else original(name))
        helper.start(); self.addCleanup(helper.stop); self.addCleanup(controller.cancel_saved_connection)
        return controller

    def test_local_resume_is_single_get_probe_then_one_handoff(self):
        self.profile(usage='view'); controller = self.controller()
        self.assertTrue(controller.restore_saved_connection()); attempt = controller._saved_attempt
        self.assertEqual(attempt['probe'].origins, ['http://127.0.0.1:18790'])
        self.assertFalse(controller.restore_saved_connection())
        attempt['probe'].finished.emit(True, 'Synthetic health only', {'mode':'edge','device':{'host':'local'},'instance_id':'fixture_server'})
        controller.guided_connect.assert_called_once()
        options = controller.guided_connect.call_args.args[0]
        self.assertEqual(options['api_url'], 'http://127.0.0.1:18790')
        self.assertFalse(options['allow_search']); self.assertIsNone(controller._saved_attempt)

    def test_resume_failure_keeps_welcome_and_explains_manual_recovery_without_retry(self):
        self.profile(); controller = self.controller(); controller.restore_saved_connection()
        attempt = controller._saved_attempt; attempt['probe'].finished.emit(False, 'Synthetic offline', {})
        self.assertTrue(controller.window.welcome); self.assertEqual(controller.window.setup_client.phase, 'error')
        self.assertEqual(controller.window.setup_client.set_message.call_args.args[0], 'resume_failed')
        controller.guided_connect.assert_not_called(); self.assertIsNone(controller._saved_attempt)
        attempt['probe'].finished.emit(True, 'Late synthetic response', {})
        controller.guided_connect.assert_not_called()

    def test_ssh_resume_opens_one_owned_tunnel_and_transfers_it_after_health(self):
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture', usage='view')
        controller = self.controller(); controller.restore_saved_connection(); attempt = controller._saved_attempt
        tunnel = attempt['tunnel']; self.assertEqual(tunnel.starts, 1)
        self.assertEqual(attempt['probe'].origins, [tunnel.origin]); self.assertFalse(controller.restore_saved_connection())
        attempt['probe'].finished.emit(True, 'Synthetic health', {'mode':'edge','device':{'host':'local'},'instance_id':'fixture_server'})
        self.assertIs(controller.guided_connect.call_args.args[0]['connection_transport'], tunnel)
        self.assertFalse(tunnel.closed); tunnel.close(); tunnel.deleteLater()

    def test_user_cancellation_closes_pending_owned_tunnel_and_ignores_late_health(self):
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture')
        controller = self.controller(); controller.restore_saved_connection(); attempt = controller._saved_attempt
        tunnel = attempt['tunnel']; controller.cancel_saved_connection()
        self.assertTrue(tunnel.closed); self.assertTrue(attempt['probe'].cancelled)
        attempt['probe'].finished.emit(True, 'Late response', {}); controller.guided_connect.assert_not_called()

    def actual_guided(self, controller):
        controller.guided_connect = launch.WorkspaceController.guided_connect.__get__(controller)
        controller.window.connection_blocker = Mock(return_value='')
        controller.window.inline_host = SimpleNamespace(entries=[])
        controller._replace = Mock()
        return controller

    def test_actual_guided_busy_rejection_closes_the_detached_resumed_tunnel(self):
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture')
        controller = self.actual_guided(self.controller())
        controller.restore_saved_connection(); attempt = controller._saved_attempt
        tunnel = attempt['tunnel']
        controller.window.connection_blocker.return_value = 'Synthetic pending operation'
        attempt['probe'].finished.emit(True, 'Synthetic health', {'mode':'edge','device':{'host':'local'},'instance_id':'fixture_server'})
        self.assertTrue(tunnel.closed)
        self.assertIsNone(tunnel.parent()); self.assertIsNone(controller._saved_attempt)
        self.assertEqual(controller.window.setup_client.phase, 'error')
        self.assertFalse(controller.changing); controller._replace.assert_not_called()

    def test_actual_guided_closed_or_changing_rejection_releases_incoming_tunnel(self):
        for closed, changing in ((True, False), (False, True)):
            with self.subTest(closed=closed, changing=changing):
                controller = self.actual_guided(self.controller())
                controller.window.closed = closed; controller.changing = changing
                tunnel = Tunnel({}, None); tunnel.start()
                controller.guided_connect({'connection_transport':tunnel}, automatic=True)
                self.assertTrue(tunnel.closed); controller._replace.assert_not_called()

    def test_changed_window_cancels_owned_probe_and_tunnel_before_handoff(self):
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture')
        controller = self.controller(); controller.restore_saved_connection(); attempt = controller._saved_attempt
        tunnel = attempt['tunnel']; controller.window = SimpleNamespace(closed=False, welcome=True)
        attempt['probe'].finished.emit(True, 'Stale health', {})
        self.assertTrue(tunnel.closed); self.assertTrue(attempt['probe'].cancelled)
        self.assertIsNone(controller._saved_attempt); controller.guided_connect.assert_not_called()

    def test_inline_settings_prevent_automatic_network_attempt(self):
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture')
        controller = self.controller(); draft = {'text':'Unsaved settings draft'}
        controller.window.inline_host = SimpleNamespace(entries=[draft])
        self.assertFalse(controller.restore_saved_connection())
        self.assertIsNone(controller._saved_attempt); self.assertIs(controller.window.inline_host.entries[0], draft)
        self.assertEqual(controller.window.setup_client.set_message.call_args.args[0], 'resume_paused')
        controller.guided_connect.assert_not_called()

    def test_close_question_window_prevents_automatic_network_attempt(self):
        # The question about closing or exiting the app is a small window of its own over the workspace, not an inline
        # entry; replacing the workspace behind it would take the question away.
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture')
        controller = self.controller(); inline = launch.local_module('inline_dialogs')
        host = QWidget(); self.addCleanup(host.deleteLater)
        host.closed, host.welcome = False, True
        host.setup_client = SimpleNamespace(phase='idle', refresh=Mock(), set_message=Mock())
        host.page = SimpleNamespace(runJavaScript=Mock())
        controller.window = host
        question = QDialog(host); inline.present_window(question, host)
        self.assertTrue(inline.own_window_open(host))
        self.assertFalse(controller.restore_saved_connection())
        self.assertIsNone(controller._saved_attempt)
        self.assertEqual(host.setup_client.set_message.call_args.args[0], 'resume_paused')
        controller.guided_connect.assert_not_called()
        # Once it is answered, the next attempt goes ahead.
        question.reject(); APP.processEvents()
        self.assertFalse(inline.own_window_open(host))
        self.assertTrue(controller.restore_saved_connection())
        self.assertIsNotNone(controller._saved_attempt)

    def test_permission_reconnect_is_offered_only_for_a_plain_connection_to_this_pc(self):
        # Device connection's fix for a missing analysis permission (SetupFlow.reconnectCurrent) reconnects the window's
        # own server. The window names it only for a plain connection to a server on this PC.
        offer = launch.PreviewWindow.permission_reconnect_profile
        api = SimpleNamespace(origin='http://127.0.0.1:8795')
        window = lambda **values: SimpleNamespace(**{'closed': False, 'api_client': api, 'connection_transport': None,
                                                     '_title_mode': 'server', 'connection_profile': None, **values})
        bare = offer(window())
        self.assertEqual([bare[key] for key in ('origin', 'method')], ['http://127.0.0.1:8795', 'local'])
        self.assertTrue(bare['name'])
        saved = offer(window(connection_profile={'name': 'Saved', 'method': 'local', 'device': 'desktop', 'wording': 'simple',
                                                 'origin': 'http://127.0.0.1:8790', 'usage': 'view'}))
        self.assertEqual([saved[key] for key in ('origin', 'name', 'usage')], ['http://127.0.0.1:8795', 'Saved', 'view'],
                         'the address is the one this window uses')
        ssh = {'name': 'Jetson', 'method': 'ssh', 'device': 'embedded', 'wording': 'simple', 'ssh_host': 'fixture.invalid',
               'ssh_user': 'fixture', 'ssh_port': 22, 'api_port': 8790}
        for name, values in (('ssh tunnel', {'connection_profile': ssh, 'connection_transport': object()}),
                             ('forwarded port', {'connection_profile': {'name': 'Forwarded', 'method': 'forwarded', 'origin': 'http://127.0.0.1:18790'}}),
                             ('practice session', {'_title_mode': 'sample'}), ('restored session', {'_title_mode': 'restore'}),
                             ('no server', {'api_client': None}), ('closed window', {'closed': True})):
            self.assertIsNone(offer(window(**values)), name)

    def test_inline_settings_opened_during_health_keep_draft_and_close_pending_tunnel(self):
        self.profile(method='ssh', ssh_host='fixture.invalid', ssh_user='fixture')
        controller = self.controller(); controller.restore_saved_connection(); attempt = controller._saved_attempt
        tunnel = attempt['tunnel']; draft = {'text':'Still editing settings'}
        controller.window.inline_host = SimpleNamespace(entries=[draft])
        attempt['probe'].finished.emit(True, 'Synthetic health', {'mode':'edge','device':{'host':'local'},'instance_id':'fixture_server'})
        self.assertTrue(tunnel.closed); self.assertIsNone(controller._saved_attempt)
        self.assertTrue(controller.window.welcome); self.assertIs(controller.window.inline_host.entries[0], draft)
        self.assertEqual(controller.window.setup_client.phase, 'idle'); controller.guided_connect.assert_not_called()

    def test_inline_settings_opened_before_queued_handoff_are_not_replaced(self):
        controller = self.actual_guided(self.controller()); tunnel = Tunnel({}, None); tunnel.start()
        controller.guided_connect({'connection_transport':tunnel}, automatic=True)
        self.assertTrue(controller.changing)
        draft = {'text':'Draft created on the next UI turn'}
        controller.window.inline_host.entries.append(draft)
        APP.processEvents()
        self.assertTrue(tunnel.closed); self.assertFalse(controller.changing)
        controller._replace.assert_not_called(); self.assertIs(controller.window.inline_host.entries[0], draft)

    def test_source_dialog_six_choices_and_helpers_follow_english_without_network(self):
        locale.set_language('en')
        help_module = load('connection_help')
        settings = SimpleNamespace(term_help=False, term_help_delay=1.5)
        client = SimpleNamespace(capture_allowed=lambda _:False, capture=SimpleNamespace(active=False),
                                 transfer=SimpleNamespace(busy=False), same_pc=True, allow_transfer=False)
        dialog = picker.SourceDialog({}, {'runtime': {'host':'local'}}, help_module, settings,
            catalog={'inputs':[]}, client=client); self.addCleanup(dialog.close)
        self.assertEqual(dialog.windowTitle(), 'Choose the video for device search')
        choices = [dialog.mode.group.button(i).text() for i in range(len(dialog.mode.values))]
        self.assertEqual(len(choices), 6)
        self.assertTrue(all(not any(_KO["text_64ee5293d31b"] <= char <= _KO["text_96c91a36d9d5"] for char in value) for value in choices))
        self.assertIn('No camera', dialog.note.text())
        locale.set_language('ko'); dialog.mode.setCurrentIndex(dialog.mode.findData('manual'))
        self.assertTrue(dialog.note.text().startswith('A file on the analysis device'))

    def test_server_information_keeps_opening_language_and_verbatim_server_values(self):
        locale.set_language('en'); client = HealthClient(); dialog = info.ServerInfoDialog(client)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.windowTitle(), 'Efantas | Server information')
        locale.set_language('ko')
        client.healthReady.emit(json.dumps({'status':'ready','receivedAt':'Synthetic time',
            'data':{'code':_KO["text_b77f7bc89562"],'uptime_s':0,'device':{'last_ok_at':None}}}))
        self.assertEqual(dialog.fields['code'].text(), _KO["text_b77f7bc89562"])
        self.assertEqual(dialog.fields['uptime'].text(), '0 s')
        self.assertIn('Last received', dialog.status.text())

    def test_tool_titles_resolve_when_opened_after_language_change(self):
        locale.set_language('en'); self.assertEqual(tools.tool_title('logs'), 'Logs and server LLM')
        locale.set_language('ko'); self.assertEqual(tools.tool_title('logs'), _KO["text_15092329bafb"])

    def test_new_connection_name_translates_without_renaming_saved_profiles(self):
        locale.set_language('en'); module = load('connection_dialog'); isolate_connection_discovery(self, module)
        dialog = module.ConnectionDialog(self.root); self.addCleanup(dialog.close)
        self.assertEqual(dialog.name.text(), 'My connection')
        self.profile(name=_KO["text_d6fc254655d2"])
        saved = module.ConnectionDialog(self.root); self.addCleanup(saved.close)
        self.assertEqual(saved.name.text(), _KO["text_d6fc254655d2"])

    def test_connection_probe_guidance_is_english_and_keeps_original_diagnostic(self):
        locale.set_language('en'); module = load('connection_dialog'); isolate_connection_discovery(self, module)
        dialog = module.ConnectionDialog(self.root); self.addCleanup(dialog.close)
        dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('manual'))
        dialog.pending_profile = dialog.profile_value(); dialog.opening = False
        for ok, original in ((True, _KO["text_6e117fb57549"]), (False, _KO["text_06f607d98408"])):
            with self.subTest(ok=ok):
                dialog.busy = True; dialog._probed(ok, original, {'mode':'edge','device':{}})
                self.assertEqual(dialog.error.toolTip(), original)
                self.assertIn(original, dialog.error.text())

    def test_ssh_label_keeps_korean_guidance_and_original_only_in_tooltip(self):
        module = load('connection_dialog'); isolate_connection_discovery(self, module); dialog = module.ConnectionDialog(self.root)
        self.addCleanup(dialog.close); original = _KO["text_b0bbbcdba88a"]
        guidance = locale.text('connection.native.dialog.ssh_auth_failed',locale='ko')
        self.assertEqual(dialog._transport_message('failed', original), guidance)
        dialog._tunnel_changed('failed', original)
        self.assertEqual(dialog.error.text(), guidance); self.assertEqual(dialog.error.toolTip(), original)

    def test_ssh_guidance_is_english_and_original_is_kept_in_tooltip(self):
        locale.set_language('en'); module = load('connection_dialog'); isolate_connection_discovery(self, module)
        dialog = module.ConnectionDialog(self.root); self.addCleanup(dialog.close)
        messages = [('connecting',_KO["text_24099947dc1e"],'Connecting'),
                    ('ready',_KO["text_92c2cf73d83b"],'SSH tunnel connected'),
                    ('closed',_KO["text_4ece89edc1f5"],'SSH tunnel is closed'),
                    ('failed',_KO["text_cddae36fd8b7"],'server identity'),
                    ('failed',_KO["text_f66c55aa7501"],'login was rejected'),
                    ('failed',_KO["text_57fa91d60eab"],'already in use'),
                    ('failed',_KO["text_2aef3c72216c"],'was refused'),
                    ('failed',_KO["text_f2d5e3fc84b2"],'Could not find the OpenSSH client'),
                    ('failed',_KO["text_24b0edb2317b"],'private key file is missing'),
                    ('failed',_KO["text_da77171c3318"],'timed out'),
                    ('failed',_KO["text_93fcfb74ea19"],'interrupted or could not be completed')]
        for state, original, expected in messages:
            with self.subTest(state=state, original=original):
                dialog._tunnel_changed(state, original)
                self.assertIn(expected, dialog.error.text())
                self.assertEqual(dialog.error.toolTip(), original)
                self.assertNotIn(original, dialog.error.text())

    def test_file_picker_toolbar_icons_have_visible_pixels_without_icon_theme(self):
        module = load('native_file_icons'); style = module.install(APP)
        dialog = QFileDialog(None, 'Synthetic file chooser', str(self.root)); self.addCleanup(dialog.close)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        for kind in (QStyle.StandardPixmap.SP_ArrowBack, QStyle.StandardPixmap.SP_ArrowForward,
                     QStyle.StandardPixmap.SP_FileDialogToParent, QStyle.StandardPixmap.SP_FileDialogNewFolder,
                     QStyle.StandardPixmap.SP_FileDialogListView, QStyle.StandardPixmap.SP_FileDialogDetailedView):
            with self.subTest(kind=kind):
                icon = style.standardIcon(kind, None, dialog); image = icon.pixmap(24,24).toImage()
                self.assertFalse(icon.isNull())
                self.assertTrue(any(image.pixelColor(x,y).alpha() for x in range(image.width()) for y in range(image.height())))


if __name__ == '__main__': unittest.main()
