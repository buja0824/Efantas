"""Imported/keyboard selections and rejected fresh choices retain the intended device."""
import json
from pathlib import Path
from unittest.mock import Mock, patch
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest

import connection_safety_test as previous

_KO = json.loads((Path(__file__).resolve().parent/'fixtures'/'ko'/'connection_followup_test.json').read_text(encoding='utf-8'))
connection, profiles, locale, resume = previous.connection, previous.profiles, previous.locale, previous.resume


class ConnectionFollowupTest(unittest.TestCase):
    setUp = previous.ConnectionSafetyTest.setUp
    close_windows = previous.ConnectionSafetyTest.close_windows
    dialog = previous.ConnectionSafetyTest.dialog
    def import_connection(self, dialog, profile):
        path = self.root/'imported.json'
        path.write_text(json.dumps({'format':'efantas-connection-v1','connection':profile}))
        picker = Mock(return_value=(str(path), ''))
        namespace = dialog.guide.import_file.__globals__
        original = namespace['module']
        with patch.dict(namespace, {'module':lambda name: type('Picker', (), {'get_open_file_name':staticmethod(picker)})
                        if name == 'inline_dialogs' else original(name)}):
            dialog.guide.import_file()

    def test_reimport_selects_its_exact_existing_identity_and_sanitizes_it(self):
        dialog = self.dialog()
        first = dict(self.profile, name='Saved A', ssh_key='/synthetic/local-key', usage='run')
        second = profiles.normalize({**first,'name':'Saved B','ssh_host':'second.fixture.invalid'})
        dialog.guide.add(first, first['name']); dialog.guide.add(second, second['name'])
        dialog.guide.list.setCurrentRow(1)
        count = len(dialog.guide.items)
        imported = dict(first, name='Imported A', ssh_key='/not-importable/key', usage='run')
        self.import_connection(dialog, imported)
        self.assertEqual(len(dialog.guide.items), count)
        self.assertEqual(profiles.identity(dialog.guide.selected), profiles.identity(first))
        self.assertEqual(dialog.guide.list.currentRow(), next(i for i,p in enumerate(dialog.guide.items)
                         if profiles.identity(p) == profiles.identity(first)))
        self.assertEqual(dialog.guide.selected['name'], 'Imported A')
        self.assertEqual(dialog.ssh_key.text(), '')
        self.assertEqual(dialog.usage.currentData(), 'view')
        self.assertFalse(dialog.busy); self.assertIsNone(dialog.options)
        for probe in list(dialog.guide.probes): probe.finished.emit(False, 'Synthetic unavailable', {})
        self.assertEqual(profiles.identity(dialog.guide.selected), profiles.identity(first))
        dialog._begin(True)
        self.assertEqual(dialog.tunnel.profile['ssh_host'], first['ssh_host'])
        dialog.probe.finished.emit(True, 'Synthetic health',
            {'mode':'edge','device':{'host':'remote-fixture'},'instance_id':'fixture_server'})
        self.assertEqual(profiles.identity(dialog.options['connection_profile']), profiles.identity(first))
        self.assertFalse(any(dialog.options.get(key) for key in resume.PERMISSIONS))

    def test_keyboard_selection_survives_pending_discovery_without_becoming_a_connection(self):
        dialog = self.dialog(); dialog.guide.search()
        first = profiles.normalize({**self.profile,'name':'Saved A'})
        second = profiles.normalize({**first,'name':'Keyboard B','ssh_host':'keyboard.fixture.invalid'})
        # Use indices returned by identity-aware insertion, including preloaded A.
        start = dialog.guide.add(first, first['name'])
        target = dialog.guide.add(second, second['name'])
        self.assertEqual(target, start + 1)
        dialog.guide.list.setCurrentRow(start)
        dialog.show(); dialog.guide.list.setFocus()
        QTest.keyClick(dialog.guide.list, Qt.Key.Key_Down)
        self.assertEqual(dialog.guide.list.currentRow(), target)
        self.assertIsNotNone(dialog.guide.selected)
        self.assertEqual(profiles.identity(dialog.guide.selected), profiles.identity(second))
        for probe in list(dialog.guide.probes): probe.finished.emit(False, 'Synthetic unavailable', {})
        self.assertEqual(profiles.identity(dialog.guide.selected), profiles.identity(second))
        self.assertEqual(dialog.usage.currentData(), 'view')
        self.assertFalse(dialog.busy); self.assertIsNone(dialog.options)

    def test_rejected_fresh_choice_does_not_cancel_an_active_verified_repair(self):
        dialog = self.helper.dialog()
        dialog.new_connection_blocker = lambda: 'Synthetic installation in progress'
        dialog._begin(True)
        tunnel = dialog.tunnel
        self.assertTrue(dialog.busy)
        with patch.object(dialog.probe, 'cancel', wraps=dialog.probe.cancel) as cancel:
            dialog._fresh_connection()
            cancel.assert_not_called()
        self.assertIs(dialog.tunnel, tunnel); self.assertFalse(tunnel.closed)
        self.assertTrue(dialog.busy); self.assertTrue(dialog.reconnect)
        dialog.probe.finished.emit(True, 'Synthetic repair health',
            {'mode':'edge','device':{'host':'remote-fixture'},'instance_id':'fixture_server'})
        self.assertIsNotNone(dialog.options)
        self.assertEqual(dialog.options['connection_consent'], self.helper.binding)
        self.addCleanup(previous.launch.WorkspaceController.release_options, dialog.options)

    def test_empty_status_has_no_raw_hover_fallback_in_the_actual_accessibility_interface(self):
        dialog = self.dialog()
        dialog._tunnel_changed('failed', 'Permission denied (publickey). synthetic private diagnostic')
        self.assertIn('synthetic private diagnostic', dialog.error.toolTip())
        interface = QAccessible.queryAccessibleInterface(dialog.error)
        self.assertIsNotNone(interface)
        self.assertEqual(interface.text(QAccessible.Text.Description), dialog.error.text())
        dialog.error.clear()
        self.assertEqual(dialog.error.text(), '')
        self.assertEqual(dialog.error.toolTip(), '')
        self.assertEqual(dialog.error.accessibleDescription(), '')
        self.assertEqual(interface.text(QAccessible.Text.Description), '')

    def test_connection_discovery_does_not_consult_personal_home(self):
        with patch.object(Path, 'home', return_value=self.root/'unrelated-home') as home:
            dialog = self.dialog()
            dialog.guide.search()
            home.assert_not_called()
        self.assertFalse(dialog.busy); self.assertIsNone(dialog.options)

    def test_standalone_copy_fixture_also_excludes_personal_discovery(self):
        import connection_copy_2_test as copy
        helper = copy.ConnectionCopyTest()
        try:
            with patch.object(Path, 'home', return_value=self.root/'unrelated-home') as home:
                helper.setUp()
                helper.test_copy_fixture_never_starts_a_real_health_request_when_shown()
                home.assert_not_called()
        finally:
            if hasattr(helper, 'dialogs'): helper.tearDown()
            helper.doCleanups()

    def test_historical_ssh_prefixes_and_stored_default_name_remain_byte_exact(self):
        for language in ('ko','en'):
            locale.set_language(language)
            self.assertEqual(profiles.normalize({'origin':'http://127.0.0.1:19876'})['name'], _KO['default_name'])
            dialog = self.dialog()
            for key,prefix in _KO['prefixes'].items():
                with self.subTest(language=language, key=key):
                    self.assertEqual(dialog._transport_message('failed', prefix + '\nsynthetic diagnostic'),
                                     locale.text('connection.native.dialog.'+key, locale=language))


if __name__ == '__main__': unittest.main()
