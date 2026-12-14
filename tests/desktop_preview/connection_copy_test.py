"""Native connection copy, locale state, and unchanged setup consent boundaries."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_copy_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, QCoreApplication, QEvent, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('efantas_test_' + name,
        ROOT / 'deploy' / 'desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


connection, setup, locale = map(load, ('connection_dialog', 'setup_flow', 'app_locale'))


from connection_test_isolation import isolate_connection_discovery

class Probe(QObject):
    finished = Signal(bool, str, dict)
    instances = []

    def __init__(self, parent=None):
        super().__init__(parent)
        self.instances.append(self)

    def start(self, origin):
        self.origin = origin

    def cancel(self):
        pass


class ConnectionCopyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        isolate_connection_discovery(self, connection)
        self.dialogs = []
        self.flows = []
        locale.set_language('en')

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.close()
            dialog.deleteLater()
        for flow in self.flows:
            flow.process = None
            flow.close()
            flow.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        locale.set_language('ko')

    def dialog(self, **kwargs):
        value = connection.ConnectionDialog(self.root, **kwargs)
        self.dialogs.append(value)
        return value

    def flow(self):
        value = setup.SetupFlow(self.root)
        value.transport = SimpleNamespace(HealthProbe=Probe)
        value.installation = SimpleNamespace(local_candidates=lambda: [], receipts=lambda: [])
        self.flows.append(value)
        return value

    def snapshot(self, flow):
        states = []
        flow.stateChanged.connect(states.append)
        try:
            flow.refresh()
        finally:
            flow.stateChanged.disconnect(states.append)
        return json.loads(states[-1])

    def test_english_form_has_localized_choices_help_and_accessibility(self):
        dialog = self.dialog()
        self.assertEqual(dialog.windowTitle(), 'Efantas | Connection settings')
        self.assertEqual(dialog.saved.accessibleName(), 'Saved connections')
        self.assertEqual(dialog.device.group.button(dialog.device.findData('embedded')).text(), 'Embedded device')
        self.assertEqual(dialog.method.group.button(dialog.method.findData('ssh')).text(), 'Server on another device: SSH')
        self.assertEqual(dialog.guide.mode.group.button(dialog.guide.mode.findData('local')).text(), 'Work on this device')
        self.assertIn('127.0.0.1', dialog.address_label.meaning)
        self.assertEqual(dialog.help_panel.help_delay(), 1500)
        self.assertEqual(dialog.ssh_host.placeholderText(), 'For example: device.example')

    def test_existing_form_keeps_opening_locale_and_new_form_uses_current_locale(self):
        dialog = self.dialog()
        locale.set_language('ko')
        dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('manual'))
        dialog.wording.setCurrentIndex(dialog.wording.findData('technical'))
        self.assertEqual(dialog.ssh_labels['ssh_host'].text(), 'SSH host')
        self.assertIn('App →', dialog.method_note.text())
        self.assertEqual(dialog.buttons.button(dialog.buttons.StandardButton.Open).text(), 'Apply connection')
        self.assertEqual(self.dialog().saved.accessibleName(), _KO["text_b094387daadc"])

    def test_help_reset_uses_opening_locale_and_keeps_configured_delay(self):
        dialog = self.dialog()
        dialog.settings.term_help_delay = 2750
        dialog.help_panel.help_owner = dialog.device_label
        dialog.device_label.end()
        self.assertEqual(dialog.help_panel.text(), 'Hover over an underlined term, or select it with Tab and press F1.')
        self.assertEqual(dialog.help_panel.help_delay(), 2750)
        dialog._help_changed(False)
        self.assertEqual(dialog.help_panel.text(), 'Term help is off. You can turn it on below.')
        dialog._help_changed(True)
        self.assertIn('press F1', dialog.help_panel.text())

    def test_locale_does_not_change_profile_values_or_enable_operations(self):
        dialog = self.dialog()
        profile = {'name': _KO["text_6ad234ed5b62"], 'device': 'embedded', 'method': 'ssh',
            'wording': 'simple', 'ssh_host': 'device.example', 'ssh_user': _KO["text_9bc07d0c7c37"],
            'ssh_key': _KO["text_2393f3eabecc"], 'ssh_port': 22, 'api_port': 8790}
        # Loading does not validate or connect; preserve names and keys exactly.
        dialog._load_profile(profile)
        locale.set_language('ko')
        self.assertEqual(dialog.name.text(), profile['name'])
        self.assertEqual(dialog.ssh_user.text(), profile['ssh_user'])
        self.assertEqual(dialog.ssh_key.text(), profile['ssh_key'])
        self.assertEqual(dialog.method.currentData(), 'ssh')
        self.assertIsNone(dialog.options)
        self.assertFalse(dialog.search.isChecked())
        self.assertFalse((self.root / 'connections.json').exists())

    def test_missing_selection_is_actionable_without_connecting(self):
        dialog = self.dialog()
        dialog.accept()
        self.assertIn('Choose a device from the list', dialog.error.text())
        self.assertIsNone(dialog.options)
        self.assertFalse(dialog.busy)

    def test_probe_and_os_messages_remain_opaque(self):
        dialog = self.dialog()
        dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('manual'))
        dialog.busy = True
        dialog.pending_profile = {'method': 'local'}
        raw = _KO["text_cd180b85213b"]
        dialog._probed(False, raw, {})
        self.assertEqual(dialog.error.text(), raw)
        self.assertIsNone(dialog.options)

    def test_english_target_mismatch_still_refuses_wrong_device(self):
        dialog = self.dialog()
        dialog.busy = True
        dialog.pending_profile = {'method': 'local'}
        dialog._probed(True, 'raw probe', {'mode': 'edge', 'device': {'host': 'remote-box'}})
        self.assertIn('Choose “Work on another device”', dialog.error.text())
        self.assertIsNone(dialog.options)
        self.assertFalse((self.root / 'connections.json').exists())

    def test_setup_status_key_survives_locale_change_without_starting_work(self):
        flow = self.flow()
        english = self.snapshot(flow)
        self.assertEqual(english['message'], 'Choose a device to use.')
        self.assertEqual(english['message_key'], 'connection.native.setup.choose_device')
        locale.set_language('ko')
        korean = self.snapshot(flow)
        self.assertEqual(korean['message'], _KO["text_91c0f6444e0e"])
        self.assertEqual(korean['message_key'], english['message_key'])
        self.assertEqual(korean['message_values'], {})
        self.assertIsNone(flow.process)

    def test_installer_message_clears_key_and_stays_raw_after_language_change(self):
        flow = self.flow()
        raw = _KO["text_a5fc5422e564"]
        flow.process = SimpleNamespace(readAllStandardOutput=lambda:
            (json.dumps({'step': 2, 'message': raw, 'error': True}) + '\n').encode())
        flow.read_progress()
        self.assertEqual(flow.failure_message, raw)
        locale.set_language('ko')
        state = self.snapshot(flow)
        self.assertEqual(state['message'], raw)
        self.assertEqual(state['message_key'], '')
        self.assertEqual(state['step'], 2)

    def test_lan_status_keys_are_removed_for_discovery_results(self):
        flow = self.flow()
        flow.scanLan()
        self.assertEqual(self.snapshot(flow)['lan']['message_key'], 'connection.native.setup.discovery_missing')
        raw = _KO["text_3ecd1e89459f"]
        flow.lan_found([{'id': 'opaque'}], raw)
        state = self.snapshot(flow)
        self.assertEqual(state['lan']['message'], raw)
        self.assertNotIn('message_key', state['lan'])
        self.assertEqual(state['lan']['rows'], [{'id': 'opaque'}])

    def test_app_connection_blocker_is_keyed_but_parent_notice_stays_opaque(self):
        parent = QObject()
        parent.transport_failed = True
        raw = _KO["text_e5d31f0b8c32"]
        parent.connection_blocker = lambda: raw
        flow = self.flow()
        flow.setParent(parent)
        flow.discover('local')
        self.assertEqual(self.snapshot(flow)['message_key'], 'connection.native.setup.connection_lost')
        locale.set_language('ko')
        self.assertIn(_KO["text_7b6e69ea5753"], flow.message)
        parent.transport_failed = False
        flow.discover('local')
        self.assertEqual(self.snapshot(flow)['message_key'], '')
        self.assertEqual(flow.message, raw)
        flow.setParent(None)

    def test_empty_installer_failure_uses_keyed_app_copy(self):
        flow = self.flow()
        flow.process = SimpleNamespace(readAllStandardOutput=lambda: b'', deleteLater=lambda: None)
        flow.prepared(1)
        state = self.snapshot(flow)
        self.assertEqual(state['phase'], 'error')
        self.assertEqual(state['message_key'], 'connection.native.setup.prepare_failed')
        self.assertIn('logs folder', state['message'])
        locale.set_language('ko')
        self.assertIn(_KO["text_9f5ace51b715"], flow.message)

    def test_local_title_sidecar_does_not_leak_into_saved_profile(self):
        flow = self.flow()
        Probe.instances = []
        flow.discover('local')
        for probe in list(Probe.instances):
            probe.finished.emit(probe.origin.endswith(':8790'), 'raw', {'mode': 'edge', 'device': {'host': 'local'}})
        row = self.snapshot(flow)['rows'][0]
        self.assertEqual(row['title'], 'This PC')
        self.assertEqual(row['title_key'], 'connection.native.setup.this_pc')
        self.assertNotIn('profile', row)
        self.assertNotIn('title_key', flow.rows[0]['profile'])
        self.assertEqual(flow.phase, 'ready')
        self.assertIsNone(flow.process)

    def test_invalid_remote_is_localized_and_never_starts_installer(self):
        flow = self.flow()
        flow.available_install = lambda: {'root': str(self.root), 'servers': {}}
        flow.prepare('remote', 'missing-login')
        state = self.snapshot(flow)
        self.assertEqual(state['message_key'], 'connection.native.setup.invalid_remote')
        self.assertIn('user@device.example', state['message'])
        self.assertIsNone(flow.process)

    def test_lan_consent_preserves_identity_and_requires_explicit_confirmation(self):
        flow = self.flow()
        row = {'name': _KO["text_6f849e6bc84a"], 'host': 'device.example', 'device_id': _KO["text_50da2201ac83"]}
        flow.lan_choice = (row, 'user')
        seen = []

        def decline(dialog, parent):
            seen.append(dialog)
            self.assertEqual(dialog.textFormat(), Qt.TextFormat.PlainText)
            self.assertEqual(dialog.text(), 'Use this device for analysis?')
            self.assertIn(row['name'], dialog.informativeText())
            self.assertIn(row['device_id'], dialog.informativeText())
            self.assertIn(_KO["text_4875a66a9225"], dialog.informativeText())
            self.assertEqual(dialog.button(QMessageBox.StandardButton.Yes).text(), 'Use this device')
            self.assertEqual(dialog.button(QMessageBox.StandardButton.No).text(), 'Cancel')
            self.assertEqual(dialog.defaultButton(), dialog.button(QMessageBox.StandardButton.No))
            return QMessageBox.StandardButton.No

        with patch.object(setup._inline, 'exec_dialog', side_effect=decline):
            flow.lan_verified(True, _KO["text_4875a66a9225"], _KO["text_ad024cfb1e87"])
        self.assertEqual(len(seen), 1)
        self.assertEqual(flow.expected_remote, '')
        self.assertIsNone(flow.process)


if __name__ == '__main__':
    unittest.main()
