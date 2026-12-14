"""Explicit connection permissions and automatic-reconnect consent; no network."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "connection_permissions_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('dialog_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


connection = load('connection_dialog')
locale = load('app_locale')
PERMISSIONS = ('feedback', 'registration', 'promotion', 'configuration', 'model_deploy',
               'restore', 'search', 'restart', 'stop', 'server_tools')
RUN = {'registration', 'configuration', 'model_deploy', 'search', 'stop'}


from connection_test_isolation import isolate_connection_discovery

class Probe(QObject):
    finished = Signal(bool, str, dict)
    def start(self, origin): self.origin = origin
    def cancel(self): pass


class ConnectionPermissionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        isolate_connection_discovery(self, connection)
        locale.set_language('ko'); self.addCleanup(locale.set_language, 'ko')
        original = connection.local_module
        def isolated(name):
            value = original(name)
            if name == 'connection_transport':
                value.HealthProbe = Probe
                value.SshTunnel = lambda *args, **kwargs: self.fail('An SSH process must not start in this fixture')
            return value
        helper = patch.object(connection, 'local_module', side_effect=isolated)
        helper.start(); self.addCleanup(helper.stop)

    def dialog(self):
        d = connection.ConnectionDialog(self.root); self.addCleanup(d.close)
        return d

    def guided(self, target='local', manual=False):
        d = self.dialog()
        d.guide.mode.setCurrentIndex(d.guide.mode.findData(target))
        if manual: d.guide.manual()
        # A local PC server can manage a remote inference device. No real SSH
        # process is needed to test the same manual-target permission workflow.
        d.method.setCurrentIndex(d.method.findData('local'))
        d.address.setText('http://127.0.0.1:12345')
        return d

    def completed(self, d, target='local'):
        d.pending_profile = d.profile_value(); d.opening = True; d._set_busy(True)
        d._probed(True, 'Synthetic health response', {'service': 'efantas-ops-web',
            'instance_id': 'a' * 32, 'mode': 'edge',
            'device': {'host': 'local' if target == 'local' else 'embedded-fixture'}})
        self.assertIsNotNone(d.options)
        return {key for key in PERMISSIONS if d.options.get('allow_' + key) is True}

    def test_guided_presets_hide_individual_permissions_even_for_manual_addresses(self):
        for target in ('local', 'remote'):
            for manual in (False, True):
                d = self.guided(target, manual)
                for usage in ('run', 'view'):
                    d.usage.setCurrentIndex(d.usage.findData(usage)); d.changed()
                    with self.subTest(target=target, manual=manual, usage=usage):
                        self.assertEqual(d.guide.required_target(), target)
                        self.assertFalse(d.tabs.isTabVisible(1))

    def test_custom_permissions_are_visible_and_preserved_exactly(self):
        for target in ('local', 'remote'):
            for manual in (False, True):
                with self.subTest(target=target, manual=manual):
                    d = self.guided(target, manual)
                    d.usage.setCurrentIndex(d.usage.findData('custom'))
                    self.assertTrue(d.tabs.isTabVisible(1))
                    d.feedback.setChecked(True); d.restart.setChecked(True)
                    self.assertEqual(self.completed(d, target), {'feedback', 'restart'})
                    self.assertNotIn('usage', d.options['connection_profile'])
                    self.assertFalse((self.root / 'last-connection.json').exists())

    def test_advanced_manual_without_target_preserves_individual_feature_workflow(self):
        d = self.dialog(); d.guide.mode.setCurrentIndex(d.guide.mode.findData('manual'))
        self.assertIsNone(d.guide.required_target()); self.assertTrue(d.tabs.isTabVisible(1))
        d.feedback.setChecked(True); d.stop.setChecked(True)
        d._complete(d.profile_value())
        self.assertEqual({key for key in PERMISSIONS if d.options.get('allow_' + key) is True}, {'feedback', 'stop'})
        self.assertFalse((self.root / 'last-connection.json').exists())

    def test_default_run_permissions_do_not_opt_in_to_automatic_reconnection(self):
        d = self.guided(manual=True)
        self.assertFalse(d.remember_usage.isChecked())
        self.assertEqual(self.completed(d), RUN)
        self.assertNotIn('usage', d.options['connection_profile'])
        self.assertFalse((self.root / 'last-connection.json').exists())

    def test_custom_selection_clears_previous_opt_in_and_never_rechecks_it(self):
        d = self.guided(manual=True); d.remember_usage.setChecked(True)
        d.usage.setCurrentIndex(d.usage.findData('custom'))
        self.assertFalse(d.remember_usage.isChecked()); self.assertFalse(d.remember_usage.isEnabled())
        self.assertIn(_KO["text_e8de1ed02dfd"], d.remember_note.text())
        d.usage.setCurrentIndex(d.usage.findData('run'))
        self.assertTrue(d.remember_usage.isEnabled()); self.assertFalse(d.remember_usage.isChecked())

    def test_auto_connect_explanation_is_visible_with_term_help_disabled_in_both_languages(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language):
                locale.set_language(language)
                d = self.guided(manual=True); d.help_toggle.setChecked(False)
                d.show(); self.app.processEvents()
                self.assertFalse(d.settings.term_help)
                self.assertFalse(d.remember_usage.isChecked())
                self.assertTrue(d.remember_note.isVisible())
                self.assertGreater(d.remember_note.height(), 0)
                if language == 'en':
                    self.assertIn('automatically', d.remember_usage.text())
                    self.assertIn('permissions', d.remember_note.text())
                    self.assertNotRegex(d.remember_note.text(), _KO["text_f0dae71f5626"])
                else:
                    self.assertIn(_KO["text_1e92352ade3e"], d.remember_usage.text())
                    self.assertIn(_KO["text_3841afbbad89"], d.remember_note.text())
                d.close()


if __name__ == '__main__': unittest.main()
