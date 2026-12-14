"""korean_profile: the four kept copies agree with each other and with the app.

A smoke written for the Korean app seeds its fresh profile with the Korean installer choice, because the first run follows
the system language and test environments are often C.UTF-8. A profile that is already a
choice for the app (a valid language in desktop.json, or a valid installer marker — the rules DesktopSettings and
settings.installer_language apply) is left alone; any other profile gets the Korean marker.
"""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from qt_test_isolation import korean_profile

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / 'deploy/pc_tools/checks'
SEEDED = '{"version":1,"language":"ko"}\n'


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


settings = load(ROOT / 'deploy/desktop_preview/settings.py', 'korean_profile_settings')
MARKERS = {'none': None, 'ko': '{"version":1,"language":"ko"}', 'en': '{"version":1,"language":"en"}',
           'en_true': '{"version":true,"language":"en"}', 'en_float': '{"version":1.0,"language":"en"}',
           'ja': '{"version":1,"language":"ja"}', 'broken': 'not json', 'big_en': '{"version":1,"language":"en"}' + ' ' * 5000}
DESKTOPS = {'none': None, 'ko': '{"version":1,"language":"ko"}', 'en': '{"version":1,"language":"en"}',
            'en_true': '{"version":true,"language":"en"}', 'nolang': '{"version":1,"zoom":110}', 'broken': '{',
            'big_en': json.dumps({'version': 1, 'language': 'en', 'geometry': 'x' * 70000}), 'deep': '[' * 60000}


class KoreanProfileTest(unittest.TestCase):
    def copies(self):
        found = {'qt_test_isolation': korean_profile}
        if CHECKS.is_dir():                     # internal live checks: not in the public export
            found['app_driver'] = load(CHECKS / 'app_driver.py', 'korean_profile_app_driver').korean_profile
            found['app_real_server_check'] = load(CHECKS / 'app_real_server_check.py', 'korean_profile_real')._korean_profile
            found['app_local_llm_real_check'] = load(CHECKS / 'app_local_llm_real_check.py', 'korean_profile_llm')._korean_profile
        return found

    def test_every_copy_leaves_a_choice_alone_and_seeds_korean_otherwise(self):
        copies = self.copies()
        checked = 0
        for marker_name, marker in MARKERS.items():
            for desktop_name, desktop in DESKTOPS.items():
                outcomes = {}
                for name, seed in copies.items():
                    folder = Path(tempfile.mkdtemp(prefix='efantas-korean-profile-')); self.addCleanup(shutil.rmtree, folder, True)
                    if marker is not None:
                        (folder / 'installer-language.json').write_text(marker, encoding='utf-8')
                    if desktop is not None:
                        (folder / 'desktop.json').write_text(desktop, encoding='utf-8')
                    self.assertEqual(seed(folder), folder)
                    marker_now = (folder / 'installer-language.json').read_text(encoding='utf-8') if (folder / 'installer-language.json').exists() else None
                    languages = []
                    for system in ('ko_KR.UTF-8', 'en_US.UTF-8'):   # a choice does not move with the system language
                        with patch.dict(os.environ, {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': system}):
                            try:
                                languages.append(settings.DesktopSettings(folder).language)
                            except RecursionError:      # a deeply nested desktop.json: the app reports the profile
                                languages.append(settings.installer_language(folder))
                    outcomes[name] = (marker_now, tuple(languages))
                with self.subTest(marker=marker_name, desktop=desktop_name):
                    self.assertEqual(len(set(outcomes.values())), 1, outcomes)
                    marker_now, languages = next(iter(outcomes.values()))
                    # whether the untouched profile was already a choice, asked of the app itself
                    untouched = Path(tempfile.mkdtemp(prefix='efantas-korean-profile-app-')); self.addCleanup(shutil.rmtree, untouched, True)
                    if marker is not None:
                        (untouched / 'installer-language.json').write_text(marker, encoding='utf-8')
                    if desktop is not None:
                        (untouched / 'desktop.json').write_text(desktop, encoding='utf-8')
                    app = []
                    for system in ('ko_KR.UTF-8', 'en_US.UTF-8'):
                        with patch.dict(os.environ, {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': system}):
                            try:
                                app.append(settings.DesktopSettings(untouched).language)
                            except RecursionError:
                                app.append(settings.installer_language(untouched))
                    chosen = app[0] == app[1]
                    self.assertEqual(marker_now, marker if chosen else SEEDED)
                    self.assertEqual(languages, tuple(app) if chosen else ('ko', 'ko'))   # seeded profiles start in Korean anywhere
                checked += 1
        self.assertEqual(checked, len(MARKERS) * len(DESKTOPS))


if __name__ == '__main__':
    unittest.main()
