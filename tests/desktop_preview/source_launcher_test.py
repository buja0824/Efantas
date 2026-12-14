"""A source run's menu entry (source_launcher.py) under temporary homes: written for its checkout, refreshed only when it is its own,
installer launchers never touched; and the app, the source entry and the installers name the same window class and entry."""
import importlib.util
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]


def load(name, relative):
    spec = importlib.util.spec_from_file_location('source_launcher_test_' + name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launcher = load('module', 'deploy/desktop_preview/source_launcher.py')
launch = load('launch', 'deploy/desktop_preview/launch.py')
installer = load('installer', 'deploy/desktop_preview/packaging/installer.py')
manager = load('manager', 'deploy/desktop_preview/packaging/install_manager.py')


def fields(text):
    """The [Desktop Entry] keys with the string escapes undone (Desktop Entry Specification)."""
    values, group = {}, None
    for line in text.splitlines():
        if line.startswith('['):
            group = line.strip('[]')
        elif group == 'Desktop Entry' and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = re.sub(r'\\(.)', lambda m: {'s': ' ', 'n': '\n', 't': '\t', 'r': '\r'}.get(m.group(1), m.group(1)),
                                         value.strip())
    return values


def exec_argv(value):
    """Split an unescaped Exec value: quoted arguments, a backslash before " ` $ and itself inside quotes, %% for %."""
    argv, current, started, quoted, index = [], '', False, False, 0
    while index < len(value):
        char = value[index]
        if quoted and char == '\\' and value[index + 1:index + 2] in ('"', '`', '$', '\\'):
            current, started, index = current + value[index + 1], True, index + 2
            continue
        if char == '"':
            quoted, started, index = not quoted, True, index + 1
            continue
        if char == ' ' and not quoted:
            if started:
                argv.append(current)
            current, started, index = '', False, index + 1
            continue
        if char == '%':
            if value[index + 1:index + 2] != '%':
                raise AssertionError('unexpected field code in ' + value)
            current, started, index = current + '%', True, index + 2
            continue
        current, started, index = current + char, True, index + 1
    if started:
        argv.append(current)
    return argv


def checkout(base, name='checkout'):
    """A minimal source tree: launch.py and the app icon at their places."""
    root = Path(base) / name
    for relative in ('deploy/desktop_preview/launch.py', 'deploy/ops_web/static/desktop/assets/app-icon.png'):
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_bytes(b'fixture')
    return root


class SourceLauncherTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.home = self.base / 'home'
        self.home.mkdir()
        self.menu = self.home / '.local/share/applications'
        self.entry = self.menu / 'efantas-desktop.desktop'
        self.root = checkout(self.base)

    def ensure(self, root=None, **changes):
        root = root or self.root
        values = dict(platform='xcb', window_class='DesktopPreview', desktop_id='efantas-desktop', name='Efantas Desktop',
                      script=root / 'deploy/desktop_preview/launch.py', checkout=root,
                      icon=root / 'deploy/ops_web/static/desktop/assets/app-icon.png', python=sys.executable,
                      environ={'HOME': str(self.home)})
        values.update(changes)
        return launcher.ensure(**values)

    def test_a_source_run_writes_the_entry_for_its_checkout(self):
        self.assertEqual(self.ensure(), 'written')
        entry = fields(self.entry.read_text(encoding='utf-8'))
        self.assertEqual(exec_argv(entry['Exec']), [sys.executable, str(self.root / 'deploy/desktop_preview/launch.py')])
        self.assertEqual(entry['Icon'], str(self.root / 'deploy/ops_web/static/desktop/assets/app-icon.png'))
        self.assertEqual((entry['Type'], entry['Name'], entry['Terminal'], entry['Categories'], entry['StartupWMClass']),
                         ('Application', 'Efantas Desktop', 'false', 'Utility;', 'DesktopPreview'))
        self.assertEqual((entry['TryExec'], entry['Path'], entry[launcher.MARKER]), (sys.executable, str(self.root), str(self.root)))
        self.assertEqual(self.entry.stat().st_mode & 0o777, 0o644)
        self.assertEqual([path.name for path in self.menu.iterdir()], ['efantas-desktop.desktop'])   # no temporary file left

    def test_a_current_entry_is_left_as_it_is(self):
        self.ensure()
        before = self.entry.stat()
        self.assertEqual(self.ensure(), 'current')
        after = self.entry.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_its_own_entry_for_another_checkout_or_interpreter_is_rewritten(self):
        other = checkout(self.base, 'other checkout')
        self.assertEqual(self.ensure(other), 'written')
        self.assertEqual(self.ensure(), 'updated')
        entry = fields(self.entry.read_text(encoding='utf-8'))
        self.assertEqual(exec_argv(entry['Exec'])[1], str(self.root / 'deploy/desktop_preview/launch.py'))
        self.assertEqual(entry['Icon'], str(self.root / 'deploy/ops_web/static/desktop/assets/app-icon.png'))
        python = self.base / 'venv/bin/python'
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        self.assertEqual(self.ensure(python=str(python)), 'updated')
        self.assertEqual(exec_argv(fields(self.entry.read_text(encoding='utf-8'))['Exec'])[0], str(python))
        self.assertEqual([path.name for path in self.menu.iterdir()], ['efantas-desktop.desktop'])

    def test_installer_and_user_launchers_are_never_touched(self):
        release = self.base / 'releases/0.92.0'
        (release / 'Project_Efantas/deploy').mkdir(parents=True)
        (release / 'Project_Efantas/deploy/install_pc.sh').write_text('fixture')
        (release / 'app/EfantasDesktop').mkdir(parents=True)
        (release / 'app/EfantasDesktop/EfantasDesktop').write_text('app binary')
        with patch.dict(os.environ, {'EFANTAS_INSTALLER_LANGUAGE': 'en'}):
            manager.Manager(release, self.home, Mock()).app()
        installed = self.entry.read_bytes()
        self.assertIn(b'X-Efantas-Install-ID=', installed)
        self.assertEqual(self.ensure(), 'foreign')
        self.assertEqual(self.entry.read_bytes(), installed)
        # install_pc.sh's launcher carries no marker at all; a user's entry neither.
        script_entry = ('[Desktop Entry]\nType=Application\nName=Efantas Desktop\nExec=/opt/efantas/EfantasDesktop\nPath=/opt/efantas\n'
                        'Terminal=false\nCategories=Utility;\nStartupWMClass=DesktopPreview\nIcon=/opt/efantas/app-icon.png\n')
        self.entry.write_text(script_entry, encoding='utf-8')
        self.assertEqual(self.ensure(), 'foreign')
        self.assertEqual(self.entry.read_text(encoding='utf-8'), script_entry)
        # The marker only counts inside the [Desktop Entry] group.
        elsewhere = script_entry + '[Desktop Action other]\n' + launcher.MARKER + '=/elsewhere\n'
        self.entry.write_text(elsewhere, encoding='utf-8')
        self.assertEqual(self.ensure(), 'foreign')
        self.assertEqual(self.entry.read_text(encoding='utf-8'), elsewhere)
        self.entry.unlink()
        own = self.base / 'my-launcher.desktop'
        own.write_text(script_entry + launcher.MARKER + '=/elsewhere\n', encoding='utf-8')
        self.entry.symlink_to(own)
        self.assertEqual(self.ensure(), 'foreign')
        self.assertTrue(self.entry.is_symlink())
        self.assertEqual(own.read_text(encoding='utf-8'), script_entry + launcher.MARKER + '=/elsewhere\n')
        self.entry.unlink()
        self.entry.mkdir()
        self.assertEqual(self.ensure(), 'foreign')
        self.assertTrue(self.entry.is_dir())

    def test_a_launcher_written_meanwhile_is_kept(self):
        real_link = os.link

        def installer_first(source, target):
            Path(target).write_text('[Desktop Entry]\nType=Application\nName=Installed\nExec=/opt/x\n', encoding='utf-8')
            return real_link(source, target)

        with patch.object(launcher.os, 'link', installer_first):
            self.assertEqual(self.ensure(), 'foreign')
        self.assertIn('Name=Installed', self.entry.read_text(encoding='utf-8'))
        self.assertEqual([path.name for path in self.menu.iterdir()], ['efantas-desktop.desktop'])

    def test_opt_out_and_runs_off_a_desktop_write_nothing(self):
        bad = checkout(self.base, 'line\nbreak')
        percent = self.base / '100% venv/python'
        percent.parent.mkdir()
        percent.symlink_to(sys.executable)
        cases = {'opt-out': dict(environ={'EFANTAS_NO_DESKTOP_ENTRY': '1'}),
                 'offscreen': dict(platform='offscreen'), 'minimal': dict(platform='minimal'),
                 'no home': dict(environ={'HOME': ''}), 'relative home': dict(environ={'HOME': 'home'}),
                 'control character': dict(root=bad), 'percent in the interpreter path': dict(python=str(percent)),
                 'missing icon': dict(icon=self.root / 'missing.png'), 'bad desktop id': dict(desktop_id='../efantas'),
                 'empty window class': dict(window_class=''), 'frozen bundle': {}, 'Windows': {}}
        for index, (label, changes) in enumerate(cases.items()):
            home = self.base / ('home %d' % index)
            home.mkdir()
            changes['environ'] = {'HOME': str(home), **changes.get('environ', {})}
            with self.subTest(label), patch.object(sys, 'frozen', label == 'frozen bundle', create=True), \
                    patch.object(sys, 'platform', 'win32' if label == 'Windows' else sys.platform):
                self.assertEqual(self.ensure(**changes), 'off' if label == 'opt-out' else 'skipped')
                self.assertEqual(list(home.iterdir()), [])
        self.assertEqual(self.ensure(environ={'HOME': str(self.home), 'EFANTAS_NO_DESKTOP_ENTRY': '0'}), 'written')
        self.assertEqual(self.ensure(platform='wayland'), 'current')

    def test_xdg_data_home_is_followed_when_absolute(self):
        data = self.base / 'data'
        self.assertEqual(self.ensure(environ={'HOME': str(self.home), 'XDG_DATA_HOME': str(data)}), 'written')
        self.assertTrue((data / 'applications/efantas-desktop.desktop').is_file())
        self.assertFalse(self.entry.exists())
        self.assertEqual(self.ensure(environ={'HOME': str(self.home), 'XDG_DATA_HOME': 'relative/data'}), 'written')
        self.assertTrue(self.entry.is_file())

    def test_exec_quotes_unusual_checkout_paths(self):
        root = checkout(self.base, 'odd $HOME `x` "q" 100% back\\slash é')
        self.assertEqual(self.ensure(root), 'written')
        entry = fields(self.entry.read_text(encoding='utf-8'))
        self.assertEqual(exec_argv(entry['Exec']), [sys.executable, str(root / 'deploy/desktop_preview/launch.py')])
        self.assertEqual((entry['Path'], entry['Icon']), (str(root), str(root / 'deploy/ops_web/static/desktop/assets/app-icon.png')))

    def test_the_process_home_is_used_by_default(self):
        with patch.dict(os.environ, {'HOME': str(self.home)}):
            for name in ('XDG_DATA_HOME', 'EFANTAS_NO_DESKTOP_ENTRY'):
                os.environ.pop(name, None)
            self.assertEqual(self.ensure(environ=None), 'written')
        self.assertTrue(self.entry.is_file())


class Stop(Exception):
    pass


class Desktop:
    """The running app as a desktop session would show it (the tests run offscreen)."""

    def __init__(self, app, platform='xcb'):
        self.app, self.platform = app, platform

    def platformName(self):
        return self.platform

    def __getattr__(self, name):
        return getattr(self.app, name)


class LaunchIdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.main_calls = cls.run_main([])
        cls.window_class, cls.desktop_id = cls.app.applicationName(), cls.app.desktopFileName()

    @classmethod
    def run_main(cls, extra):
        """launch.main up to the first step after the app identity; returns the source_launcher calls."""
        with tempfile.TemporaryDirectory() as data, \
                patch.object(launch, 'QApplication', Mock(return_value=cls.app)), \
                patch.object(launch, 'source_launcher', Mock(return_value='current')) as recorded, \
                patch.object(launch, 'startup_language', Mock(side_effect=Stop)), \
                patch.object(sys, 'argv', ['launch.py', '--data-dir', data, *extra]):
            try:
                launch.main()
            except Stop:
                pass
            else:
                raise AssertionError('launch.main went past the language step')
            return recorded.call_args_list

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        environment = patch.dict(os.environ, {'HOME': str(self.home)})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ('XDG_DATA_HOME', 'EFANTAS_NO_DESKTOP_ENTRY'):
            os.environ.pop(name, None)
        self.entry = self.home / '.local/share/applications' / (self.desktop_id + '.desktop')

    def test_main_keeps_the_entry_before_the_first_window_but_not_in_a_bundle_check(self):
        self.assertEqual(len(self.main_calls), 1)
        self.assertIs(self.main_calls[0].args[0], self.app)
        with tempfile.TemporaryDirectory() as check:
            self.assertEqual(self.run_main(['--check-bundle', str(Path(check) / 'check.json')]), [])

    def test_the_entry_names_the_window_class_and_desktop_file_the_app_sets(self):
        self.assertEqual((self.window_class, self.desktop_id), ('DesktopPreview', 'efantas-desktop'))
        self.assertEqual(launch.source_launcher(Desktop(self.app)), 'written')
        entry = fields(self.entry.read_text(encoding='utf-8'))
        self.assertEqual(entry['StartupWMClass'], self.window_class)
        self.assertEqual(entry['Name'], self.app.applicationDisplayName())
        self.assertEqual(exec_argv(entry['Exec']), [sys.executable, str(ROOT / 'deploy/desktop_preview/launch.py')])
        self.assertEqual(entry['Icon'], str(ROOT / 'deploy/ops_web/static/desktop/assets/app-icon.png'))
        self.assertTrue(Path(entry['Icon']).is_file())
        self.assertEqual(entry['Path'], str(ROOT))
        self.assertEqual(launch.source_launcher(Desktop(self.app, 'wayland')), 'current')

    def test_offscreen_and_frozen_runs_write_nothing(self):
        self.assertEqual(self.app.platformName(), 'offscreen')
        self.assertEqual(launch.source_launcher(self.app), 'skipped')
        with patch.object(sys, 'frozen', True, create=True):
            self.assertEqual(launch.source_launcher(Desktop(self.app)), 'skipped')
        self.assertFalse((self.home / '.local').exists())

    def test_installers_use_the_same_window_class_and_entry_name(self):
        self.assertEqual(fields(installer.desktop_entry('Efantas Desktop', '/opt/x', '/opt/x.png'))['StartupWMClass'], self.window_class)
        release = self.home / 'releases/0.92.0'
        (release / 'Project_Efantas/deploy').mkdir(parents=True)
        (release / 'Project_Efantas/deploy/install_pc.sh').write_text('fixture')
        (release / 'app/EfantasDesktop').mkdir(parents=True)
        (release / 'app/EfantasDesktop/EfantasDesktop').write_text('app binary')
        with patch.dict(os.environ, {'EFANTAS_INSTALLER_LANGUAGE': 'en'}):
            manager.Manager(release, self.home, Mock()).app()
        self.assertEqual(fields(self.entry.read_text(encoding='utf-8'))['StartupWMClass'], self.window_class)
        script = (ROOT / 'deploy/install_pc.sh').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'cat > "\$HOME/\.local/share/applications/([^"]+)"', script), [self.desktop_id + '.desktop'])
        self.assertEqual(re.findall(r'^StartupWMClass=(.*)$', script, re.M), [self.window_class])


if __name__ == '__main__':
    unittest.main()
