"""Installation refusals preserve data; explicit choices revoke consent now."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QWidget
import connection_repair_test as previous

connection, resume, profiles, launch, locale = (
    previous.connection, previous.resume, previous.profiles, previous.launch, previous.locale)
APP = previous.APP


class ConnectionSafetyTest(unittest.TestCase):
    def setUp(self):
        self.helper = previous.ConnectionRepairTest()
        self.helper.setUp(); self.addCleanup(self.helper.doCleanups)
        self.root, self.profile = self.helper.root, self.helper.profile
        self.permissions = self.helper.permissions
        self.windows = []
        self.addCleanup(self.close_windows)

    def close_windows(self):
        for window in self.windows:
            window.close(); window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def snapshot(self):
        return {name: (self.root/name).read_bytes() if (self.root/name).exists() else None
                for name in ('last-connection.json', 'connections.json', 'connection.json')}

    def dialog(self, **values):
        dialog = self.helper.dialog(reconnect=False, reconnect_consent=None, **values)
        dialog.usage.setCurrentIndex(dialog.usage.findData('view'))
        dialog.remember_usage.setChecked(False)
        self.addCleanup(lambda: dialog.options and launch.WorkspaceController.release_options(dialog.options))
        return dialog

    def pending_old_binding(self):
        return resume.prepare(self.root, self.profile, self.permissions, remember=True,
                              usage='run', server_instance_id='fixture_server')

    def confirm_old(self, binding):
        return resume.confirm(self.root, self.profile, self.permissions, binding=binding,
                              server_instance_id='fixture_server')

    def controller(self, *, installing=False, failed=False):
        window = QWidget(); self.windows.append(window)
        window.closed = False; window.transport_failed = failed
        window.setup_client = SimpleNamespace(phase='installing' if installing else 'idle',
                                               refresh=Mock(), set_message=Mock())
        window.connection_blocker = lambda: 'Synthetic installation in progress' if window.setup_client.phase == 'installing' else ''
        window.reconnect_available = lambda: failed
        window.connection_profile = self.profile; window.connection_permissions = self.permissions
        window.connection_consent = self.helper.binding; window.connection_server_instance_id = 'fixture_server'
        window.api_client = SimpleNamespace(origin='http://127.0.0.1:19876')
        window.inline_module = SimpleNamespace(information=Mock(), exec_dialog=Mock(return_value=False))
        controller = launch.WorkspaceController(APP, self.root); controller.window = window
        self.addCleanup(controller.cancel_saved_connection)
        original = launch.local_module
        patcher = patch.object(launch, 'local_module', side_effect=lambda name:
            connection if name == 'connection_dialog' else original(name))
        patcher.start(); self.addCleanup(patcher.stop)
        return controller

    def test_installing_preserves_verified_repair_but_refuses_a_fresh_choice_in_that_form(self):
        before = self.snapshot(); controller = self.controller(installing=True, failed=True)
        observed = {}
        def inside(dialog, parent):
            dialog._fresh_connection()
            observed['still_repair'] = dialog.reconnect
            dialog._begin(True)
            dialog.probe.finished.emit(True, 'Synthetic repair health',
                {'mode':'edge', 'device':{'host':'remote-fixture'}, 'instance_id':'fixture_server'})
            observed['options'] = dialog.options
            if dialog.options: launch.WorkspaceController.release_options(dialog.options)
            return False
        controller.window.inline_module.exec_dialog = inside
        controller.change()
        self.assertTrue(observed['still_repair'])
        self.assertEqual(observed['options']['connection_consent'], self.helper.binding)
        self.assertEqual({key:observed['options'][key] for key in resume.PERMISSIONS}, self.permissions)
        self.assertFalse(controller.changing); self.assertEqual(self.snapshot(), before)

    def test_real_controller_hook_blocks_an_installation_started_inside_the_open_form(self):
        before = self.snapshot(); controller = self.controller()
        observed = {}
        def inside(dialog, parent):
            # This is the real dialog supplied by WorkspaceController.change.
            parent.setup_client.phase = 'installing'
            dialog._begin(True)
            observed['busy'] = dialog.busy
            dialog._complete(self.profile)
            observed['options'] = dialog.options
            observed['status'] = dialog.error.text()
            return False
        controller.window.inline_module.exec_dialog = inside
        controller.change()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(observed['busy']); self.assertIsNone(observed['options'])
        self.assertEqual(observed['status'], 'Synthetic installation in progress')
        self.assertFalse(controller.changing)

    def test_installing_blocks_direct_completion_and_save_without_touching_any_selection(self):
        dialog = self.dialog(); before = self.snapshot()
        dialog.new_connection_blocker = lambda: 'Synthetic installation in progress'
        profile = profiles.normalize({'name':'Blocked local choice', 'method':'local',
                                      'origin':'http://127.0.0.1:19877', 'device':'desktop'})
        dialog._complete(profile); dialog.save_profile()
        self.assertEqual(self.snapshot(), before); self.assertIsNone(dialog.options)
        self.assertEqual(dialog.error.accessibleDescription(), dialog.error.text())

    def test_installation_started_during_probe_refuses_completion_without_saving_new_choice(self):
        dialog = self.dialog(); phase = {'installing': False}
        dialog.new_connection_blocker = lambda: 'Synthetic installation in progress' if phase['installing'] else ''
        dialog._begin(True)
        # This explicit attempt was allowed and already revoked the old receipt.
        self.assertIsNone(resume.restore(self.root)); after_choice = self.snapshot()
        phase['installing'] = True
        dialog.probe.finished.emit(True, 'Synthetic health',
            {'mode':'edge', 'device':{'host':'remote-fixture'}, 'instance_id':'fixture_server'})
        self.assertIsNone(dialog.options); self.assertEqual(self.snapshot(), after_choice)

    def test_guided_installation_refusal_keeps_existing_confirmed_receipt(self):
        before = self.snapshot(); controller = self.controller(installing=True)
        controller.guided_connect({'api_url':'http://127.0.0.1:19876', 'connection_profile':self.profile})
        self.assertEqual(self.snapshot(), before); self.assertFalse(controller.changing)
        controller.window.inline_module.information.assert_called_once()

    def test_new_ssh_view_choice_wins_the_old_windows_first_confirmation(self):
        for language in ('ko','en'):
            with self.subTest(language=language):
                locale.set_language(language); old = self.pending_old_binding(); dialog = self.dialog()
                dialog._begin(True)
                self.assertFalse(self.confirm_old(old))
                dialog.probe.finished.emit(True, 'Synthetic health',
                    {'mode':'edge', 'device':{'host':'remote-fixture'}, 'instance_id':'fixture_server'})
                self.assertIsNotNone(dialog.options)
                self.assertFalse(any(dialog.options.get(key) for key in resume.PERMISSIONS))
                saved = profiles.ProfileStore(self.root)
                self.assertEqual(saved.selected, profiles.identity(dialog.options['connection_profile']))
                self.assertNotIn('usage', next(p for p in saved.profiles if profiles.identity(p) == saved.selected))
                self.assertFalse(self.confirm_old(old)); self.assertIsNone(resume.restore(self.root))

    def test_failed_and_cancelled_explicit_attempts_keep_the_old_receipt_revoked(self):
        for outcome in ('failure','cancel'):
            with self.subTest(outcome=outcome):
                old = self.pending_old_binding(); dialog = self.dialog()
                dialog._begin(True); self.assertFalse(self.confirm_old(old))
                if outcome == 'failure': dialog.probe.finished.emit(False, 'Synthetic 503', {})
                dialog.reject()
                self.assertFalse(self.confirm_old(old)); self.assertIsNone(resume.restore(self.root))
                self.assertIsNone(dialog.options)

    def test_local_device_b_is_saved_even_when_the_old_ssh_window_confirms_during_probe(self):
        old = self.pending_old_binding(); dialog = self.dialog()
        profile = profiles.normalize({'name':'Synthetic local B', 'method':'local', 'device':'desktop',
                                      'origin':'http://127.0.0.1:19877', 'work_target':'local'})
        dialog.guide.required_target = lambda: 'local'
        dialog.profile_value = lambda: profile
        dialog._begin(True); self.assertFalse(self.confirm_old(old))
        dialog.probe.finished.emit(True, 'Synthetic health',
            {'mode':'edge', 'device':{'host':'local'}, 'instance_id':'local_fixture_server'})
        self.assertEqual(dialog.options['api_url'], profile['origin'])
        saved = profiles.ProfileStore(self.root)
        self.assertEqual(saved.selected, profiles.identity(profile))
        self.assertEqual(json.loads((self.root/'connection.json').read_text())['origin'], profile['origin'])
        self.assertFalse(self.confirm_old(old)); self.assertIsNone(resume.restore(self.root))

    def test_pending_discovery_preserves_the_clicked_device_and_its_view_purpose(self):
        dialog = self.dialog(); dialog.guide.search()
        probes = list(dialog.guide.probes)
        profile = profiles.normalize({'name':'Synthetic device B', 'method':'ssh', 'device':'embedded',
                                      'ssh_host':'other.fixture.invalid', 'ssh_user':'fixture'})
        dialog.guide.add(profile, profile['name'])
        dialog.guide.list.setCurrentRow(len(dialog.guide.items)-1); dialog.guide.choose(None)
        dialog.usage.setCurrentIndex(dialog.usage.findData('view'))
        for probe in probes: probe.finished.emit(False, 'Synthetic unavailable', {})
        self.assertEqual(profiles.identity(dialog.guide.selected), profiles.identity(profile))
        self.assertEqual(dialog.usage.currentData(), 'view')
        self.assertTrue(dialog.guide.refresh.isEnabled())

    def test_each_status_transition_replaces_screen_reader_guidance_and_preserves_raw_hover(self):
        dialog = self.dialog()
        dialog._tunnel_changed('failed', 'Permission denied (publickey). fixture debug')
        self.assertEqual(dialog.error.accessibleDescription(), dialog.error.text())
        self.assertIn('fixture debug', dialog.error.toolTip())
        dialog._begin(False)
        self.assertEqual(dialog.error.accessibleDescription(), dialog.error.text())
        self.assertNotIn('fixture debug', dialog.error.accessibleDescription())
        dialog.probe.finished.emit(True, 'Synthetic health',
            {'mode':'edge','device':{'host':'remote-fixture','last_ok_at':'synthetic record'}})
        self.assertEqual(dialog.error.accessibleDescription(), dialog.error.text())
        self.assertIn('synthetic record', dialog.error.accessibleDescription())
        dialog.changed(); self.assertEqual(dialog.error.accessibleDescription(), '')
        dialog.save_profile(); self.assertEqual(dialog.error.accessibleDescription(), dialog.error.text())
        dialog._tunnel_changed('failed', 'fixture debug')
        dialog._begin(False)
        dialog.probe.finished.emit(True, 'Synthetic wrong target',
            {'mode':'sample', 'device':{'host':'remote-fixture'}})
        self.assertEqual(dialog.error.accessibleDescription(), dialog.error.text())
        self.assertNotIn('fixture debug', dialog.error.accessibleDescription())


if __name__ == '__main__': unittest.main()
