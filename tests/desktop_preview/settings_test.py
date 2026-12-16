"""Settings persistence, cancellation and failed writes preserve other app data."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "settings_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('settings', ROOT / 'deploy/desktop_preview/settings.py')
settings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settings)


class SettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='efantas-settings-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # Most tests here were written for a Korean first run. The first run now follows the system
        # language (test_first_run_language_follows_the_system_language), so they run on a Korean system.
        environment = patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'ko_KR.UTF-8'})
        environment.start()
        self.addCleanup(environment.stop)
        settings.app_locale.set_language('ko')
        self.addCleanup(settings.app_locale.set_language, 'ko')

    def test_first_run_language_follows_the_system_language(self):
        # User decision 2026-11-23: Korean for a Korean system, English otherwise. The first of LC_ALL,
        # LC_MESSAGES and LANG that is set decides, as in the installer header. A saved choice comes first.
        cases = (({'LANG': 'ko_KR.UTF-8'}, 'ko'), ({'LANG': 'en_US.UTF-8'}, 'en'), ({'LANG': 'C.UTF-8'}, 'en'),
                 ({'LANG': ''}, 'en'), ({'LANG': 'ja_JP.UTF-8'}, 'en'),
                 ({'LC_ALL': 'ko_KR.UTF-8', 'LANG': 'en_US.UTF-8'}, 'ko'),
                 ({'LC_MESSAGES': 'en_US.UTF-8', 'LANG': 'ko_KR.UTF-8'}, 'en'),
                 ({'LANG': 'ko'}, 'ko'), ({'LANG': 'ko.UTF-8'}, 'ko'), ({'LANG': 'ko_KR@x'}, 'ko'), ({'LANG': 'korean'}, 'ko'),
                 ({'LANG': 'korean.euc'}, 'ko'), ({'LANG': 'kok_IN.UTF-8'}, 'en'), ({'LANG': 'KO_KR.UTF-8'}, 'en'),
                 ({'LANG': 'Korean'}, 'en'), ({'LANG': 'kor'}, 'en'))
        marker = self.root / 'installer-language.json'
        saved = self.root / 'desktop.json'
        for environment, expected in cases:
            other = 'en' if expected == 'ko' else 'ko'
            with self.subTest(environment=environment), \
                    patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': '', **environment}):
                self.assertEqual(settings.app_locale.system_language(), expected)
                self.assertEqual(settings.DesktopSettings(self.root).language, expected)
                marker.write_text('broken')
                self.assertEqual(settings.DesktopSettings(self.root).language, expected)
                marker.write_text(' ' * 4097)
                self.assertEqual(settings.DesktopSettings(self.root).language, expected)
                marker.write_text('{"version":1,"language":"%s"}' % other)
                self.assertEqual(settings.DesktopSettings(self.root).language, other)
                saved.write_text('{"version":1,"language":"%s"}' % expected)
                self.assertEqual(settings.DesktopSettings(self.root).language, expected)
                marker.unlink()
                saved.unlink()

    def test_server_information_slot_requests_only_the_existing_native_view(self):
        value = settings.DesktopSettings(self.root)
        client = settings.SettingsClient(value, lambda _zoom: None)
        requests = []
        client.serverInfoRequested.connect(lambda: requests.append('server-info'))
        client.openServerInfo()
        self.assertEqual(requests, ['server-info'])
        self.assertFalse(value.path.exists())

    def test_settings_preserve_connection_and_pending_command(self):
        for name in ('connection.json', 'pending-restore.json'):
            (self.root / name).write_text('keep this unchanged')
        value = settings.DesktopSettings(self.root)
        value.save(zoom=120, geometry='c2FtcGxl')
        again = settings.DesktopSettings(self.root)
        self.assertEqual((again.zoom, again.geometry), (120, 'c2FtcGxl'))
        for name in ('connection.json', 'pending-restore.json'):
            self.assertEqual((self.root / name).read_text(), 'keep this unchanged')

    def test_invalid_saved_data_uses_defaults(self):
        for raw in ('broken', '[]', '{"version":2,"zoom":120}', '{"version":1,"zoom":true}', '{"version":1,"zoom":1000}'):
            (self.root / 'desktop.json').write_text(raw)
            self.assertEqual(settings.DesktopSettings(self.root).zoom, 100)

    def test_installer_choice_seeds_language_without_creating_app_settings(self):
        marker = self.root / 'installer-language.json'
        marker.write_text('{"version":1,"language":"en"}')
        value = settings.DesktopSettings(self.root)
        self.assertEqual(value.language, 'en')
        self.assertFalse(value.path.exists())
        self.assertEqual(value.zoom, 100)
        value.save(zoom=110)
        self.assertEqual(settings.DesktopSettings(self.root).language, 'en')

    def test_saved_app_language_wins_over_later_installer_choice(self):
        value = settings.DesktopSettings(self.root)
        value.save(language='ko', zoom=120, geometry='keep')
        (self.root / 'installer-language.json').write_text('{"version":1,"language":"en"}')
        after = settings.DesktopSettings(self.root)
        self.assertEqual((after.language, after.zoom, after.geometry), ('ko', 120, 'keep'))
        self.assertEqual(value.path.read_bytes(), after.path.read_bytes())

    def test_invalid_installer_language_is_ignored_and_old_settings_are_preserved(self):
        marker = self.root / 'installer-language.json'
        for raw in ('broken', '[]', '{"version":2,"language":"en"}',
                    '{"version":true,"language":"en"}', '{"version":1.0,"language":"en"}',
                    '{"version":1,"language":"ja"}', '{"version":1,"language":"zh-CN"}',
                    '{"version":1,"language":true}', ' ' * 4097):
            marker.write_text(raw)
            self.assertEqual(settings.DesktopSettings(self.root).language, 'ko')
        marker.write_text('{"version":1,"language":"en"}')
        (self.root / 'desktop.json').write_text('{"version":1,"zoom":110,"term_help":false}')
        value = settings.DesktopSettings(self.root)
        self.assertEqual((value.language, value.zoom, value.term_help), ('en', 110, False))

    def test_write_failure_keeps_previous_file_and_memory(self):
        value = settings.DesktopSettings(self.root)
        value.save(zoom=110)
        before = value.path.read_bytes()
        with patch.object(settings.os, 'replace', side_effect=OSError('read only')):
            with self.assertRaises(OSError):
                value.save(zoom=130)
        self.assertEqual(value.path.read_bytes(), before)
        self.assertEqual(value.zoom, 110)
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_cancel_does_not_save_and_accept_preserves_geometry(self):
        value = settings.DesktopSettings(self.root)
        value.save(geometry='c2FtcGxl')
        dialog = settings.SettingsDialog(value, _KO["text_bccba97727f9"])
        dialog.zoom.setValue(140)
        dialog.reject()
        self.assertEqual(value.zoom, 100)
        dialog = settings.SettingsDialog(value, _KO["text_bccba97727f9"])
        dialog.zoom.setValue(120)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual((value.zoom, value.geometry), (120, 'c2FtcGxl'))

    def test_failed_dialog_save_keeps_dialog_pending(self):
        value = settings.DesktopSettings(self.root)
        dialog = settings.SettingsDialog(value, _KO["text_bccba97727f9"])
        with patch.object(value, 'save', side_effect=OSError('read only')):
            dialog.accept()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertIn(_KO["text_7ed0510953e9"], dialog.error.text())

    def test_help_migrates_defaults_persists_and_survives_window_save(self):
        for raw in ('{"version":1,"zoom":110}', '{"version":1,"term_help":"false"}'):
            (self.root / 'desktop.json').write_text(raw)
            self.assertTrue(settings.DesktopSettings(self.root).term_help)
        value = settings.DesktopSettings(self.root)
        value.save(term_help=False)
        value.save(geometry='window', zoom=120)
        self.assertFalse(settings.DesktopSettings(self.root).term_help)
        dialog = settings.SettingsDialog(value, _KO["text_bccba97727f9"])
        self.assertFalse(dialog.term_help.isChecked())
        dialog.term_help.setChecked(True)
        dialog.reject()
        self.assertFalse(value.term_help)
        dialog.accept()
        self.assertTrue(settings.DesktopSettings(self.root).term_help)

    def test_help_delay_migrates_validates_and_rolls_back(self):
        (self.root/'desktop.json').write_text('{"version":1,"term_help":false}')
        value = settings.DesktopSettings(self.root)
        self.assertEqual(value.term_help_delay, 1500)
        value.save(term_help_delay=2300)
        self.assertEqual(settings.DesktopSettings(self.root).term_help_delay, 2300)
        for invalid in (True, 499, 10001, 1500.5, '1500'):
            with self.assertRaises(ValueError): value.save(term_help_delay=invalid)
        with patch.object(settings.os, 'replace', side_effect=OSError('read only')):
            with self.assertRaises(OSError): value.save(term_help_delay=500)
        self.assertEqual(value.term_help_delay, 2300)
        dialog = settings.SettingsDialog(value, _KO["text_bccba97727f9"])
        dialog.delay.setValue(1.5); dialog.accept()
        self.assertEqual(value.term_help_delay, 1500)

    def test_sllm_preferences_old_files_and_invalid_values(self):
        old = {'version': 1, 'zoom': 110, 'term_help': False}
        for invalid in (None, {}, {'request_server': 'manual'},
                        {**settings.SLLM_DEFAULTS, 'idle_minutes': True},
                        {**settings.SLLM_DEFAULTS, 'analysis_device': 'unknown'},
                        {**settings.SLLM_DEFAULTS, 'token': 'fake-private'}):
            (self.root/'desktop.json').write_text(json.dumps({**old, 'sllm_preferences': invalid}))
            value = settings.DesktopSettings(self.root)
            self.assertEqual(value.sllm_preferences, settings.SLLM_DEFAULTS)
            self.assertEqual(value.zoom, 110)
            self.assertFalse(value.term_help)
        (self.root/'desktop.json').write_text(json.dumps(old))
        self.assertEqual(settings.DesktopSettings(self.root).sllm_preferences, settings.SLLM_DEFAULTS)

    def test_sllm_save_roundtrip_and_window_save_preserve_choice(self):
        value = settings.DesktopSettings(self.root)
        preferences = {'request_server': 'manual', 'analysis_device': 'on_connect', 'idle_minutes': 0}
        value.save(sllm_preferences=preferences)
        preferences['idle_minutes'] = 999
        value.save(geometry='window', zoom=120)
        again = settings.DesktopSettings(self.root)
        self.assertEqual(again.sllm_preferences, {'request_server': 'manual', 'analysis_device': 'on_connect', 'idle_minutes': 0})
        dialog = settings.SettingsDialog(value, _KO["text_bccba97727f9"]); dialog.accept()
        self.assertEqual(settings.DesktopSettings(self.root).sllm_preferences, again.sllm_preferences)

    def test_sllm_bridge_validation_and_failed_write_preserve_saved_policy(self):
        value = settings.DesktopSettings(self.root)
        states = []
        client = settings.SettingsClient(value, lambda _: None)
        client.stateChanged.connect(lambda raw: states.append(json.loads(raw)))
        preferences = {'request_server': 'manual', 'analysis_device': 'on_demand', 'idle_minutes': 120}
        client.update(json.dumps({'sllm_preferences': preferences}))
        self.assertEqual(states[-1]['sllm_preferences'], preferences)
        before = value.path.read_bytes()
        invalid = [None, [], {}, {**preferences, 'request_server': ['manual']},
                   {**preferences, 'applied': True}]
        invalid += [{**preferences, 'idle_minutes': v} for v in (True, -1, 121, 1.5, '10')]
        for v in invalid:
            client.update(json.dumps({'sllm_preferences': v}))
            self.assertTrue(states[-1]['error'])
            self.assertEqual(value.path.read_bytes(), before)
        with patch.object(settings.os, 'replace', side_effect=OSError('read only')):
            client.update(json.dumps({'sllm_preferences': settings.SLLM_DEFAULTS}))
        self.assertTrue(states[-1]['error'])
        self.assertEqual(states[-1]['sllm_preferences'], preferences)
        self.assertEqual(value.path.read_bytes(), before)
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_bridge_limits_settings_and_failed_save_rolls_back(self):
        value = settings.DesktopSettings(self.root)
        applied, states = [], []
        client = settings.SettingsClient(value, applied.append)
        client.stateChanged.connect(lambda raw: states.append(json.loads(raw)))
        client.update('{"term_help":false}')
        self.assertFalse(states[-1]['term_help'])
        self.assertEqual(set(states[-1]), {'term_help', 'term_help_delay', 'zoom', 'error', 'app_version', 'installation', 'sllm_preferences', 'motion', 'language', 'close_action'})
        before = value.path.read_bytes()
        for raw in ('[]', '{}', '{"geometry":"overwrite"}', '{"zoom":true}', '{"zoom":151}', '{"term_help":null}', '{"term_help":1}'):
            client.update(raw)
            self.assertTrue(states[-1]['error'])
            self.assertEqual(value.path.read_bytes(), before)
        with patch.object(settings.os, 'replace', side_effect=OSError('private/path')):
            client.update('{"term_help":true}')
        self.assertFalse(value.term_help)
        self.assertFalse(states[-1]['term_help'])
        self.assertNotIn('private/path', states[-1]['error'])
        client.update('{"zoom":130}')
        self.assertEqual(applied[-1], 1.3)
        self.assertFalse(value.term_help)

    def test_language_migration_roundtrip_and_other_preference_preservation(self):
        for invalid in (None, True, 'ja', 'en-US', ['en']):
            (self.root/'desktop.json').write_text(json.dumps({'version':1,'language':invalid,'zoom':110}))
            value = settings.DesktopSettings(self.root)
            self.assertEqual((value.language,value.zoom),('ko',110))
        value = settings.DesktopSettings(self.root)
        value.save(language='en',term_help=False)
        value.save(geometry='unchanged',zoom=120)
        again = settings.DesktopSettings(self.root)
        self.assertEqual((again.language,again.zoom,again.term_help),('en',120,False))
        before = value.path.read_bytes()
        for invalid in ('fr',True,[],{'token':'not a language'}):
            with self.assertRaises(ValueError): value.save(language=invalid)
            self.assertEqual(value.path.read_bytes(),before)

    def test_language_bridge_commits_after_success_and_does_not_modify_other_data(self):
        value = settings.DesktopSettings(self.root)
        value.save(zoom=110)
        for name in ('connection.json','pending-restore.json'):
            (self.root/name).write_text('leave unchanged')
        states,changes,zooms = [],[],[]
        client = settings.SettingsClient(value,zooms.append)
        client.stateChanged.connect(lambda raw: states.append(json.loads(raw)))
        client.languageChanged.connect(changes.append)
        client.update('{"language":"en"}')
        self.assertEqual((value.language,settings.app_locale.language()),('en','en'))
        self.assertEqual(changes,['en'])
        self.assertEqual(states[-1]['language'],'en')
        before=value.path.read_bytes()
        with patch.object(settings.os,'replace',side_effect=OSError('private-secret-path')):
            client.update('{"language":"ko"}')
        self.assertEqual((value.language,settings.app_locale.language()),('en','en'))
        self.assertEqual(value.path.read_bytes(),before)
        self.assertEqual(changes,['en'])
        self.assertIn('Could not save',states[-1]['error'])
        self.assertNotIn('private-secret-path',states[-1]['error'])
        for name in ('connection.json','pending-restore.json'):
            self.assertEqual((self.root/name).read_text(),'leave unchanged')

    def test_native_language_cancel_and_accept_use_the_same_preferences(self):
        value = settings.DesktopSettings(self.root)
        dialog=settings.SettingsDialog(value,'sample')
        dialog.language.setCurrentIndex(dialog.language.findData('en'))
        dialog.reject()
        self.assertEqual(value.language,'ko')
        dialog.accept()
        self.assertEqual((value.language,settings.app_locale.language()),('en','en'))


if __name__ == '__main__':
    unittest.main()
