"""Connection entry validation does not contact servers or run processes."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from PySide6.QtWidgets import QApplication, QDialog

spec = importlib.util.spec_from_file_location('connection', Path(__file__).resolve().parents[2] / 'deploy/desktop_preview/connection_dialog.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


from connection_test_isolation import isolate_connection_discovery

class ConnectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='efantas-connection-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        isolate_connection_discovery(self, module)

    def dialog(self):
        dialog = module.ConnectionDialog(self.root)
        dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData("manual"))
        self.addCleanup(dialog.close)
        return dialog

    def test_address_persists_but_write_mode_requires_explicit_selection(self):
        dialog = self.dialog()
        dialog.address.setText('http://localhost:8793/')
        dialog.feedback.setChecked(True)
        dialog.accept()
        self.assertEqual({k:v for k,v in dialog.options.items() if k!='connection_profile'}, {'api_url': 'http://localhost:8793', 'allow_feedback': True})
        again = self.dialog()
        self.assertEqual(again.address.text(), 'http://localhost:8793')
        self.assertFalse(again.feedback.isChecked())
        self.assertEqual(json.loads((self.root/'connection.json').read_text()), {'origin': 'http://localhost:8793'})

    def test_bad_addresses_leave_dialog_open_without_saving(self):
        dialog = self.dialog()
        for address in ('https://localhost:9', 'http://remote.invalid:9', 'http://user:password@localhost:9', 'http://localhost:99999'):
            dialog.address.setText(address)
            dialog.accept()
            self.assertIsNone(dialog.options)
            self.assertTrue(dialog.error.text())
        self.assertFalse((self.root/'connection.json').exists())

    def test_server_tools_permission_is_separate_and_connection_scoped(self):
        dialog=self.dialog();self.assertFalse(dialog.server_tools.isChecked())
        dialog.server_tools.setChecked(True);dialog.accept()
        self.assertTrue(dialog.options['allow_server_tools'])
        self.assertNotIn('allow_model_deploy',dialog.options)
        self.assertFalse(self.dialog().server_tools.isChecked())
        preview=self.dialog();preview.server_tools.setChecked(True)
        preview.mode.setCurrentIndex(preview.mode.findData('preview'));preview.accept()
        self.assertEqual(preview.options,{})

    def test_prompt_shortcut_selects_only_the_three_required_capabilities(self):
        dialog = self.dialog()
        dialog.prompt_flow.setChecked(True)
        dialog.accept()
        self.assertEqual(set(dialog.options), {'connection_profile', 'api_url', 'allow_feedback', 'allow_search', 'allow_configuration', 'allow_model_deploy'})
        self.assertTrue(all(dialog.options[k] for k in ('allow_search', 'allow_configuration', 'allow_model_deploy')))
        dialog.model_deploy.setChecked(False)
        self.assertFalse(dialog.prompt_flow.isChecked())
        self.assertTrue(dialog.search.isChecked())

    def test_promotion_permission_is_explicit_and_not_persisted_or_carried_into_preview(self):
        dialog = self.dialog()
        dialog.promotion.setChecked(True)
        dialog.accept()
        self.assertTrue(dialog.options['allow_promotion'])
        self.assertFalse(self.dialog().promotion.isChecked())
        another = self.dialog()
        another.promotion.setChecked(True)
        another.mode.setCurrentIndex(another.mode.findData('preview'))
        another.accept()
        self.assertEqual(another.options, {})

    def test_configuration_permission_is_opt_in_and_never_persisted(self):
        dialog = self.dialog()
        self.assertFalse(dialog.configuration.isChecked())
        dialog.configuration.setChecked(True)
        dialog.accept()
        self.assertTrue(dialog.options['allow_configuration'])
        self.assertFalse(self.dialog().configuration.isChecked())
        preview = self.dialog()
        preview.configuration.setChecked(True)
        preview.mode.setCurrentIndex(preview.mode.findData('preview'))
        preview.accept()
        self.assertEqual(preview.options, {})

    def test_preview_does_not_retain_hidden_feedback_choice(self):
        dialog = self.dialog()
        dialog.feedback.setChecked(True)
        dialog.mode.setCurrentIndex(dialog.mode.findData('preview'))
        dialog.accept()
        self.assertEqual(dialog.options, {})
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_model_deploy_is_independent_opt_in_and_not_persisted(self):
        dialog = self.dialog()
        self.assertFalse(dialog.model_deploy.isChecked())
        dialog.model_deploy.setChecked(True)
        dialog.accept()
        self.assertTrue(dialog.options['allow_model_deploy'])
        self.assertNotIn('allow_configuration', dialog.options)
        self.assertFalse(self.dialog().model_deploy.isChecked())
        preview = self.dialog()
        preview.model_deploy.setChecked(True)
        preview.mode.setCurrentIndex(preview.mode.findData('preview'))
        preview.accept()
        self.assertEqual(preview.options, {})

    def test_restore_permission_is_independent_and_never_persisted(self):
        dialog = self.dialog()
        self.assertFalse(dialog.restore.isChecked())
        dialog.restore.setChecked(True)
        dialog.accept()
        self.assertEqual({k:v for k,v in dialog.options.items() if k!='connection_profile'}, {'api_url': 'http://127.0.0.1:8792', 'allow_feedback': False, 'allow_restore': True})
        self.assertFalse(self.dialog().restore.isChecked())
        preview = self.dialog()
        preview.restore.setChecked(True)
        preview.mode.setCurrentIndex(preview.mode.findData('preview'))
        preview.accept()
        self.assertEqual(preview.options, {})

    def test_sample_descriptor_is_validated_and_not_copied_to_settings(self):
        dialog = self.dialog()
        dialog.mode.setCurrentIndex(dialog.mode.findData('restore'))
        dialog.session.setText(str(self.root/'missing.json'))
        dialog.accept()
        self.assertIsNone(dialog.options)
        descriptor = self.root/'session.json'
        descriptor.write_text(json.dumps({'protocol': 'efantas-desktop-sample-control-v1', 'origin': 'http://127.0.0.1:8000', 'token': 'a'*64}))
        dialog.session.setText(str(descriptor))
        dialog.accept()
        self.assertEqual(dialog.options, {'restore_session': descriptor})
        self.assertFalse((self.root/'connection.json').exists())

    def test_restart_permission_is_independent_and_never_persisted(self):
        dialog=self.dialog();self.assertFalse(dialog.restart.isChecked());dialog.restart.setChecked(True);dialog.accept()
        self.assertTrue(dialog.options['allow_restart']);self.assertNotIn('allow_configuration',dialog.options)
        self.assertFalse(self.dialog().restart.isChecked())
        preview=self.dialog();preview.restart.setChecked(True);preview.mode.setCurrentIndex(preview.mode.findData('preview'));preview.accept()
        self.assertEqual(preview.options,{})

    def test_registration_is_independent_and_not_carried_to_preview(self):
        dialog = self.dialog()
        dialog.registration.setChecked(True)
        dialog.accept()
        self.assertTrue(dialog.options['allow_registration'])
        self.assertNotIn('allow_model_deploy', dialog.options)
        self.assertFalse(self.dialog().registration.isChecked())
        preview = self.dialog()
        preview.registration.setChecked(True)
        preview.mode.setCurrentIndex(preview.mode.findData('preview'))
        preview.accept()
        self.assertEqual(preview.options, {})

    def test_new_search_is_independent_and_not_remembered(self):
        dialog=self.dialog();self.assertFalse(dialog.search.isChecked());dialog.search.setChecked(True);dialog.accept()
        self.assertTrue(dialog.options['allow_search']);self.assertNotIn('allow_restart',dialog.options)
        self.assertFalse(self.dialog().search.isChecked())
        preview=self.dialog();preview.search.setChecked(True);preview.mode.setCurrentIndex(preview.mode.findData('preview'));preview.accept()
        self.assertEqual(preview.options,{})

    def test_stop_is_independent_and_not_remembered(self):
        dialog=self.dialog();self.assertFalse(dialog.stop.isChecked());dialog.stop.setChecked(True);dialog.accept()
        self.assertTrue(dialog.options['allow_stop']);self.assertNotIn('allow_search',dialog.options)
        self.assertFalse(self.dialog().stop.isChecked())
        preview=self.dialog();preview.stop.setChecked(True);preview.mode.setCurrentIndex(preview.mode.findData('preview'));preview.accept()
        self.assertEqual(preview.options,{})

    def test_cancel_or_invalid_saved_settings_do_not_create_options(self):
        (self.root/'connection.json').write_text('{broken')
        dialog = self.dialog()
        self.assertEqual(dialog.address.text(), 'http://127.0.0.1:8792')
        dialog.reject()
        self.assertIsNone(dialog.options)


if __name__ == '__main__':
    unittest.main()
