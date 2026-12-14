"""Exercise the installer with a tiny payload in an isolated prefix, never HOME."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "installer_test.json").read_text(encoding="utf-8")
)

import hashlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import json
import os
import pty

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('installer', ROOT/'deploy/desktop_preview/packaging/installer.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class InstallerTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='efantas-installer-test-');self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.prefix=self.root/'install space'
        archive=self.root/'payload.tar.gz'
        manager_source=(ROOT/'deploy/desktop_preview/packaging/install_manager.py').read_text()
        # The bundled manager must never touch the real home or run real commands: a fixture home and a printing runner.
        self.assertEqual(manager_source.count('manager=Manager(args.root)'),1)
        manager_source=manager_source.replace('manager=Manager(args.root)', "manager=Manager(args.root, home=args.root/'fixture-home', run=lambda argv, **kw: (print('\\n'.join(argv)) or subprocess.CompletedProcess(argv,0,stdout='1')));manager.wait_ready=lambda unit,port:True")
        with tarfile.open(archive,'w:gz') as tf:
            for name,data in [('install_manager.py',manager_source.encode()),('installer_locale.py',(ROOT/'deploy/desktop_preview/packaging/installer_locale.py').read_bytes()),('installer-locales.json',m._installer_locale.bundle_bytes()),('Project_Efantas/deploy/install_pc.sh',b'#!/bin/sh\nexit 0\n'),('app/EfantasDesktop/EfantasDesktop',b'#!/bin/sh\necho fixture\n'),('install.sh',b'#!/bin/sh\nprintf "%s\\n" "$@"\n'),
                              ('app/EfantasDesktop/_internal/desktop-ui/assets/app-icon.png', (ROOT/'deploy/ops_web/static/desktop/assets/app-icon.png').read_bytes()),
                              ('app/EfantasDesktop/_internal/PySide6/Qt/lib/libQt6Multimedia.so.6',b'synthetic multimedia dependency fixture'),
                              ('app/EfantasDesktop/_internal/PySide6/Qt/plugins/multimedia/libffmpegmediaplugin.so',b'synthetic capture plugin fixture')]:
                info=tarfile.TarInfo('efantas-0.0.1-linux-x86_64/'+name);info.size=len(data);info.mode=0o755;tf.addfile(info,io.BytesIO(data))
        self.payload=archive.read_bytes()
        self.header=m.HEADER.replace('@VERSION@','0.0.1').replace('@SHA@',hashlib.sha256(self.payload).hexdigest()).replace('@GLIBC@','2.17')
        self.installer=self.root/'setup.run';self.installer.write_bytes(self.header.encode()+self.payload)

    def run_installer(self,*args,env=None):
        return subprocess.run(['bash',str(self.installer),'--prefix',str(self.prefix),*args],capture_output=True,text=True,env=env)

    def interactive_installer(self,choice,*,env=None):
        # The bundled manager uses this same fixture home. Never read the real
        # user's language while checking an interactive install default.
        data=self.prefix/'releases/0.0.1/fixture-home/.local/share'
        environment=dict(os.environ,**(env or {}),XDG_DATA_HOME=str(data))
        master,slave=pty.openpty()
        process=None
        try:
            process=subprocess.Popen(['bash',str(self.installer),'--prefix',str(self.prefix),'--app-only'],
                                     stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=environment)
            os.close(slave);slave=None
            os.write(master,(choice+'\n').encode())
            stdout,stderr=process.communicate(timeout=20)
            return subprocess.CompletedProcess(process.args,process.returncode,stdout,stderr)
        finally:
            if process is not None and process.poll() is None:
                process.kill();process.communicate(timeout=5)
            os.close(master)
            if slave is not None:os.close(slave)

    def test_missing_pulse_dependency_explained_before_install_registration_and_can_retry(self):
        bin_dir=self.root/'bin';bin_dir.mkdir()
        loader=bin_dir/'ldd'
        loader.write_text('#!/bin/sh\ncase "$1" in *libQt6Multimedia.so.6) printf "libpulse.so.0 => not found\\n";; esac\n')
        loader.chmod(0o755)
        env=dict(os.environ,PATH=str(bin_dir)+os.pathsep+os.environ['PATH'])
        r=self.run_installer('--app-only',env=env)
        self.assertNotEqual(r.returncode,0)
        self.assertIn('sudo apt install libpulse0',r.stdout)
        self.assertFalse((self.prefix/'releases/0.0.1/installation.json').exists())
        self.assertFalse((self.prefix/'releases/0.0.1/applications').exists())
        loader.write_text('#!/bin/sh\nexit 0\n')
        r=self.run_installer('--app-only',env=env)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertTrue((self.prefix/'releases/0.0.1/applications/efantas-desktop.desktop').exists())

    def test_capture_plugin_dependencies_checked_separately(self):
        bin_dir=self.root/'bin';bin_dir.mkdir()
        loader=bin_dir/'ldd'
        loader.write_text('#!/bin/sh\ncase "$1" in *libffmpegmediaplugin.so) printf "libfixture-codec.so => not found\\n";; esac\n')
        loader.chmod(0o755)
        env=dict(os.environ,PATH=str(bin_dir)+os.pathsep+os.environ['PATH'])
        r=self.run_installer('--app-only',env=env)
        self.assertNotEqual(r.returncode,0)
        self.assertIn('libfixture-codec.so',r.stdout)
        self.assertNotIn('sudo apt install libpulse0',r.stdout)
        self.assertFalse((self.prefix/'releases/0.0.1/installation.json').exists())

    def test_app_install_registers_launcher_in_isolated_prefix_and_preserves_reinstall(self):
        r=self.run_installer('--app-only');self.assertEqual(r.returncode,0,r.stderr+r.stdout)
        entry=(self.prefix/'releases/0.0.1/applications/efantas-desktop.desktop').read_text()
        self.assertIn('Exec="',entry);self.assertIn('install space',entry)
        self.assertIn('StartupWMClass=DesktopPreview',entry)
        icon=next(line.removeprefix('Icon=') for line in entry.splitlines() if line.startswith('Icon='))
        self.assertTrue(Path(icon).is_file())
        exe=self.prefix/'releases/0.0.1/app/EfantasDesktop/EfantasDesktop'
        self.assertEqual(subprocess.check_output([str(exe)],text=True).strip(),'fixture')
        self.assertEqual(self.run_installer('--app-only').returncode,0);self.assertTrue(exe.exists())

    def test_payload_tampering_rejected_before_extract(self):
        self.installer.write_bytes(self.header.encode()+self.payload[:-1]+bytes([self.payload[-1]^1]))
        self.assertNotEqual(self.run_installer('--app-only').returncode,0)
        self.assertFalse((self.prefix/'releases/0.0.1').exists())

    def test_unsupported_glibc_rejected_before_writing(self):
        self.installer.write_bytes(self.header.replace("MIN_GLIBC='2.17'","MIN_GLIBC='999.0'").encode()+self.payload)
        self.assertNotEqual(self.run_installer('--app-only').returncode,0);self.assertFalse(self.prefix.exists())

    def test_noninteractive_requires_explicit_install_mode(self):
        self.assertNotEqual(self.run_installer().returncode,0);self.assertFalse(self.prefix.exists())

    def test_print_plan_writes_nothing(self):
        self.assertEqual(self.run_installer('--print-plan').returncode,0);self.assertFalse(self.prefix.exists())

    def test_english_choice_reaches_progress_and_first_run_marker(self):
        result=self.run_installer('--app-only','--language','en')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Checking installer files',result.stdout)
        self.assertIn('Preparing the app',result.stdout)
        self.assertIn('The app is ready.',result.stdout)
        marker=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview/installer-language.json'
        self.assertEqual(json.loads(marker.read_text()),{'version':1,'language':'en'})
        self.assertEqual(marker.stat().st_mode&0o777,0o600)

    def test_korean_choice_and_existing_app_preferences_are_kept(self):
        self.assertEqual(self.run_installer('--app-only','--language','ko').returncode,0)
        profile=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview'
        saved=profile/'desktop.json'
        content='{"version":1,"language":"ko","zoom":125,"geometry":"fixture"}\n'
        saved.write_text(content)
        result=self.run_installer('--app-only','--language','en')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(saved.read_text(),content)
        marker=profile/'installer-language.json'
        self.assertEqual(json.loads(marker.read_text())['language'],'en')
        before=marker.read_bytes()
        result=self.run_installer('--app-only',env=dict(os.environ,LANG='ko_KR.UTF-8'))
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(marker.read_bytes(),before)
        self.assertEqual(saved.read_text(),content)

    def test_unsupported_language_and_missing_language_value_write_nothing(self):
        for args in (('--app-only','--language','ja'),('--app-only','--language','zh-CN'),('--app-only','--language')):
            with self.subTest(args=args):
                result=self.run_installer(*args)
                self.assertNotEqual(result.returncode,0)
                self.assertFalse(self.prefix.exists())

    def test_language_after_plan_flag_is_honored_without_writes(self):
        result=self.run_installer('--print-plan','--language','en')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('Install location:',result.stdout)
        self.assertIn('existing app language is kept',result.stdout)
        self.assertFalse(self.prefix.exists())

    def test_interactive_language_choice_is_offered_before_app_install(self):
        result=self.interactive_installer('2')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn(_KO["text_1d6bbd966ea3"],result.stdout)
        self.assertIn('Extracting app files',result.stdout)
        marker=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview/installer-language.json'
        self.assertEqual(json.loads(marker.read_text())['language'],'en')

    def test_empty_interactive_reinstall_keeps_english_default_on_korean_system(self):
        self.assertEqual(self.run_installer('--app-only','--language','en').returncode,0)
        marker=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview/installer-language.json'
        before=marker.read_bytes()
        result=self.interactive_installer('',env={'LC_ALL':'ko_KR.UTF-8','LANG':'ko_KR.UTF-8'})
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Enter: English',result.stdout)
        self.assertIn('Preparing the app',result.stdout)
        self.assertEqual(marker.read_bytes(),before)
        self.assertFalse((marker.parent/'desktop.json').exists())

    def test_empty_first_choice_follows_the_system_language(self):
        # User decision 2026-11-23: Korean for a Korean system, English otherwise. Enter writes no marker,
        # so the app's first run applies the same rule (settings.installer_language).
        marker=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview/installer-language.json'
        result=self.interactive_installer('',env={'LC_ALL':'C.UTF-8','LANG':'en_US.UTF-8'})
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Enter: English',result.stdout)
        self.assertIn('Preparing the app',result.stdout)
        self.assertFalse(marker.exists())
        result=self.interactive_installer('',env={'LC_ALL':'ko_KR.UTF-8','LANG':'ko_KR.UTF-8'})
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn(_KO["text_9a7743931a42"],result.stdout)
        self.assertIn(_KO["text_714a857d1d70"],result.stdout)
        self.assertFalse(marker.exists())

    def test_unattended_install_speaks_the_system_language(self):
        environment={key:value for key,value in os.environ.items() if key not in ('LC_ALL','LC_MESSAGES','LANG')}
        for extra,english in (({},True),({'LANG':'C.UTF-8'},True),({'LANG':'en_US.UTF-8'},True),({'LANG':'ko_KR.UTF-8'},False),
                              ({'LC_ALL':'ko_KR.UTF-8','LANG':'en_US.UTF-8'},False),({'LC_MESSAGES':'en_US.UTF-8','LANG':'ko_KR.UTF-8'},True),
                              ({'LC_ALL':'C.UTF-8','LANG':'ko_KR.UTF-8'},True),({'LC_MESSAGES':'ko_KR.UTF-8','LANG':'en_US.UTF-8'},False),
                              ({'LANG':'ko'},False),({'LANG':'korean'},False),({'LANG':'ko_KR@x'},False),
                              ({'LANG':'kok_IN.UTF-8'},True),({'LANG':'KO_KR.UTF-8'},True)):
            with self.subTest(environment=extra):
                result=self.run_installer('--app-only',env=dict(environment,**extra))
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual('Preparing the app' in result.stdout,english)
                self.assertEqual(_KO["text_714a857d1d70"] in result.stdout,not english)
                marker=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview/installer-language.json'
                self.assertFalse(marker.exists())

    def test_empty_choice_displays_saved_app_language_before_installer_default(self):
        self.assertEqual(self.run_installer('--app-only','--language','en').returncode,0)
        marker=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview/installer-language.json'
        settings=marker.parent/'desktop.json'
        settings.write_text('{"version":1,"language":"ko","zoom":125}\n')
        before_marker=marker.read_bytes();before_settings=settings.read_bytes()
        result=self.interactive_installer('',env={'LC_ALL':'C.UTF-8'})
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn(_KO["text_9a7743931a42"],result.stdout)
        self.assertIn(_KO["text_714a857d1d70"],result.stdout)
        self.assertEqual(marker.read_bytes(),before_marker)
        self.assertEqual(settings.read_bytes(),before_settings)

    def test_archive_install_sh_speaks_the_managers_language(self):
        # The archive's install.sh carries both language versions and asks the install manager which one to use
        # (--print-language: caller, receipt, saved app language, system), so its lines and the manager's agree.
        folder=self.root/'archive';folder.mkdir();data=self.root/'xdg-data';app=data/'Efantas/DesktopPreview'
        real=ROOT/'deploy/desktop_preview/packaging/install_manager.py'
        (folder/'install_manager.py').write_text('import importlib.util,os,sys\n'
            'if sys.argv[1:2]==["--print-language"]:\n'
            f'    spec=importlib.util.spec_from_file_location("real_manager",{str(real)!r});real=importlib.util.module_from_spec(spec);spec.loader.exec_module(real)\n'
            '    print(real.argument_language(sys.argv[2:]));raise SystemExit(0)\n'
            'print("manager", os.environ.get("EFANTAS_INSTALLER_LANGUAGE"), " ".join(sys.argv[1:]))\n')
        combined=folder/'install.sh';combined.write_text(m.install_wrapper())
        singles={}
        for language in ('ko','en'):
            single=folder/f'single-{language}.sh';single.write_text(m._installer_locale.text('p5.packaging.installer.wrapper.852da33e2f56d7',language))
            singles[language]=single
        base={key:value for key,value in os.environ.items() if key not in ('LC_ALL','LC_MESSAGES','LANG','EFANTAS_INSTALLER_LANGUAGE')}
        base['XDG_DATA_HOME']=str(data)                    # never the real user's app profile
        cases=(({},None,None,'en'),({'LANG':'C.UTF-8'},None,None,'en'),({'LANG':'en_US.UTF-8'},None,None,'en'),({'LANG':'ko_KR.UTF-8'},None,None,'ko'),
               ({'LANG':'kok_IN.UTF-8'},None,None,'en'),({'LC_ALL':'ko_KR.UTF-8','LANG':'en_US.UTF-8'},None,None,'ko'),
               ({'LANG':'en_US.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'ko'},None,None,'ko'),({'LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'en'},None,None,'en'),
               ({'LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'fr'},None,None,'ko'),
               ({'LANG':'en_US.UTF-8'},'ko',None,'ko'),({'LANG':'ko_KR.UTF-8'},None,'en','en'),({'LANG':'en_US.UTF-8'},'fr','ko','ko'),
               ({'LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'en'},'ko','ko','en'))
        for extra,recorded,kept,language in cases:
            (folder/'installation.json').unlink(missing_ok=True);(app/'desktop.json').unlink(missing_ok=True)
            if recorded: (folder/'installation.json').write_text(json.dumps({'schema':1,'root':str(folder.resolve()),'servers':{},'app_language':recorded}))
            if kept: app.mkdir(parents=True,exist_ok=True);(app/'desktop.json').write_text(json.dumps({'version':1,'language':kept}))
            for args in ((),('--bogus',),('--app-only',)):
                with self.subTest(environment=extra,recorded=recorded,kept=kept,args=args):
                    env=dict(base,**extra)
                    got=subprocess.run(['bash',str(combined),*args],capture_output=True,text=True,env=env,cwd=folder)
                    # the single-language copy, run from the same folder, is what install.sh used to be in that language
                    (folder/'install.sh.tmp').write_text(singles[language].read_text());os.replace(folder/'install.sh.tmp',folder/'want.sh')
                    want=subprocess.run(['bash',str(folder/'want.sh'),*args],capture_output=True,text=True,env=env,cwd=folder)
                    self.assertEqual((got.returncode,got.stdout),(want.returncode,want.stdout))

    def test_print_language_answers_without_touching_anything(self):
        folder=self.root/'print-language';folder.mkdir();data=self.root/'print-data'
        (folder/'installation.json').write_text(json.dumps({'schema':1,'root':str(folder.resolve()),'servers':{},'app_language':'ko'}))
        before={p.name:p.read_bytes() for p in folder.iterdir()}
        home=self.root/'print-home';home.mkdir()
        env={key:value for key,value in os.environ.items() if key not in ('LC_ALL','LC_MESSAGES','LANG','EFANTAS_INSTALLER_LANGUAGE')}
        env['HOME']=str(home)
        real=ROOT/'deploy/desktop_preview/packaging/install_manager.py'
        for extra,expected in (({'LANG':'en_US.UTF-8'},'ko'),({'LANG':'en_US.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'en'},'en')):
            with self.subTest(environment=extra):
                result=subprocess.run(['python3',str(real),'--print-language','--root',str(folder)],capture_output=True,text=True,
                                      env=dict(env,XDG_DATA_HOME=str(data),**extra),timeout=60)
                self.assertEqual((result.returncode,result.stdout),(0,expected+'\n'),result.stderr)
        self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()},before)
        self.assertFalse(data.exists())
        self.assertEqual(list(home.iterdir()),[])

    def test_archive_install_sh_falls_back_to_the_locale_when_the_manager_cannot_answer(self):
        folder=self.root/'no-answer';folder.mkdir()
        (folder/'install_manager.py').write_text('import sys\nif sys.argv[1:2]==["--print-language"]: sys.exit(3)\nprint("manager"," ".join(sys.argv[1:]))\n')
        (folder/'install.sh').write_text(m.install_wrapper())
        base={key:value for key,value in os.environ.items() if key not in ('LC_ALL','LC_MESSAGES','LANG','EFANTAS_INSTALLER_LANGUAGE')}
        for extra,language in (({'LANG':'ko_KR.UTF-8'},'ko'),({'LANG':'en_US.UTF-8'},'en'),({},'en')):
            with self.subTest(environment=extra):
                (folder/'want.sh').write_text(m._installer_locale.text('p5.packaging.installer.wrapper.852da33e2f56d7',language))
                got=subprocess.run(['bash',str(folder/'install.sh'),'--bogus'],capture_output=True,text=True,env=dict(base,**extra),cwd=folder)
                want=subprocess.run(['bash',str(folder/'want.sh'),'--bogus'],capture_output=True,text=True,env=dict(base,**extra),cwd=folder)
                self.assertEqual((got.returncode,got.stdout),(want.returncode,want.stdout))

    def test_header_reads_past_a_profile_it_cannot_parse(self):
        # A deeply nested desktop.json is unreadable, not fatal: Enter falls back to the marker, else the system language.
        self.assertEqual(self.run_installer('--app-only').returncode,0)
        profile=self.prefix/'releases/0.0.1/fixture-home/.local/share/Efantas/DesktopPreview'
        profile.mkdir(parents=True,exist_ok=True);(profile/'desktop.json').write_text('['*60000)
        for env,expected in (({'LC_ALL':'C.UTF-8','LANG':'en_US.UTF-8'},'Enter: English'),({'LC_ALL':'ko_KR.UTF-8','LANG':'ko_KR.UTF-8'},_KO["text_9a7743931a42"])):
            with self.subTest(environment=env):
                result=self.interactive_installer('',env=env)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn(expected,result.stdout)
                self.assertNotIn('Traceback',result.stderr)
        # with an installer marker next to the unreadable desktop.json, the marker decides (here English on a Korean system)
        self.assertEqual(self.run_installer('--app-only','--language','en').returncode,0)
        (profile/'desktop.json').write_text('['*60000)
        result=self.interactive_installer('',env={'LC_ALL':'ko_KR.UTF-8','LANG':'ko_KR.UTF-8'})
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Enter: English',result.stdout)

    def test_remote_mode_forwards_address_as_one_argument(self):
        r=self.run_installer('--embedded','test@device','--pc-ip','192.0.2.1')
        self.assertEqual(r.returncode,0,r.stderr);self.assertIn('--jetson\ntest@device',r.stdout)

    def test_extract_only_does_not_install_or_register(self):
        self.assertEqual(self.run_installer('--extract-only').returncode,0)
        self.assertFalse((self.prefix/'applications').exists());self.assertTrue((self.prefix/'releases/0.0.1/install.sh').exists())

    def test_public_launch_wrappers_survive_moving_release_folder(self):
        bundle = self.root / 'public release'
        executable = bundle / 'dist/EfantasDesktop/EfantasDesktop'
        executable.parent.mkdir(parents=True)
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$1"\n')
        executable.chmod(0o755)
        installer = bundle / 'installer/setup.run'
        installer.parent.mkdir()
        installer.write_text('#!/bin/sh\nprintf "%s\\n" "$1"\n')
        m.launchers(bundle, installer, public=True)
        self.assertFalse(list(bundle.rglob('*.desktop')))
        self.assertNotIn(str(self.root), (bundle/'launch-app.sh').read_text())
        moved = self.root / 'moved release'
        bundle.rename(moved)
        self.assertEqual(subprocess.check_output([str(moved/'launch-app.sh'), 'app works'], text=True).strip(), 'app works')
        self.assertEqual(subprocess.check_output([str(moved/'installer/setup.sh'), 'setup works'], text=True).strip(), 'setup works')

    def test_public_archive_contains_only_verified_export_and_neutral_owners(self):
        source = self.root / 'source fixture'
        source.mkdir()
        (source/'README.md').write_text('public synthetic')
        for name, content in (('THIRD_PARTY_NOTICES.md', 'Synthetic package notices'),
                              ('THIRD_PARTY_PACKAGES.json', '{"schema":1,"environments":[],"not_examined":[]}')):
            (source/name).write_text(content)
        for name in ('requirements-pc-ocr.txt', 'requirements-pc-ocr-nodeps.txt'):
            (source/'deploy').mkdir(exist_ok=True)
            (source/'deploy'/name).write_text('# synthetic OCR requirements fixture\n')
        manifest = {'schema': 1, 'source_commit': 'a'*40,
                    'package_audit': {'examined_environments': ['server', 'app']},
                    'files': [{'path': 'README.md', 'sha256': hashlib.sha256((source/'README.md').read_bytes()).hexdigest()}]}
        bundle = self.root / 'public bundle'
        (bundle/'dist/EfantasDesktop').mkdir(parents=True)
        (bundle/'dist/EfantasDesktop/EfantasDesktop').write_text('synthetic executable')
        notices = bundle/'dist/EfantasDesktop/_internal/licenses/Efantas'
        notices.mkdir(parents=True)
        for name in ('THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json'):
            (notices/name).write_bytes((source/name).read_bytes())
        (bundle/'public-source-manifest.json').write_text(json.dumps(manifest))
        (bundle/'build-info.json').write_text('{}')
        def exported(repo, target, commit, *, notice_app_env=None):
            import shutil
            self.assertEqual(notice_app_env, m.sys.prefix)
            shutil.copytree(source, target)
            return manifest
        archive = self.root / 'public.tar.gz'
        for labels in ([], ['app'], ['server']):
            manifest['package_audit'] = {'examined_environments': labels}
            (bundle/'public-source-manifest.json').write_text(json.dumps(manifest))
            rejected = self.root / ('missing-notices-' + '-'.join(labels) + '.tar.gz')
            with patch.object(m, 'export_snapshot') as exporter:
                with self.assertRaisesRegex(ValueError, 'examined'):
                    m.create_public_archive(ROOT, bundle, rejected, '0.0.1', 'a'*40)
                exporter.assert_not_called()
            self.assertFalse(rejected.exists())
        manifest['package_audit'] = {'examined_environments': ['server', 'app']}
        (bundle/'public-source-manifest.json').write_text(json.dumps(manifest))
        with patch.object(m, 'export_snapshot', side_effect=exported):
            m.create_public_archive(ROOT, bundle, archive, '0.0.1', 'a'*40)
        with tarfile.open(archive) as tf:
            names = tf.getnames()
            self.assertTrue(any(name.endswith('/Project_Efantas/README.md') for name in names))
            for name in ('THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json'):
                self.assertTrue(any(path.endswith('/Project_Efantas/'+name) for path in names))
                self.assertTrue(any(path.endswith('/_internal/licenses/Efantas/'+name) for path in names))
            for name in ('requirements-pc-ocr.txt', 'requirements-pc-ocr-nodeps.txt'):
                self.assertTrue(any(path.endswith('/Project_Efantas/deploy/'+name) for path in names))
            self.assertFalse(any(name.endswith('/TODO.md') for name in names))
            self.assertTrue(all(member.uid == member.gid == 0 and not member.uname and not member.gname for member in tf))
        for name in ('THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json'):
            for invalid in ('missing', 'changed'):
                with self.subTest(name=name, invalid=invalid):
                    path=notices/name
                    if invalid=='missing':path.unlink()
                    else:path.write_text('changed fixture')
                    rejected=self.root/(name+'-'+invalid+'.tar.gz')
                    with patch.object(m,'export_snapshot',side_effect=exported):
                        with self.assertRaisesRegex(ValueError,'exact exported'):
                            m.create_public_archive(ROOT,bundle,rejected,'0.0.1','a'*40)
                    self.assertFalse(rejected.exists())
                    path.write_bytes((source/name).read_bytes())
        manifest['files'][0]['sha256'] = 'b'*64
        with patch.object(m, 'export_snapshot', side_effect=exported):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                m.create_public_archive(ROOT, bundle, self.root/'mismatch.tar.gz', '0.0.1', 'a'*40)
        self.assertFalse((self.root/'mismatch.tar.gz').exists())

    def test_public_installer_refuses_app_only_notices_before_output(self):
        bundle = self.root / 'app-only candidate'
        bundle.mkdir()
        (bundle / 'build-info.json').write_text(json.dumps({
            'platform': 'linux', 'architecture': 'x86_64', 'source_dirty': False,
            'distribution': 'public', 'package_audit': {'examined_environments': ['app']}}))
        output = self.root / 'rejected installer'
        result = subprocess.run([sys.executable, str(ROOT/'deploy/desktop_preview/packaging/installer.py'),
                                 '--bundle', str(bundle), '--output', str(output)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('examined server environment', result.stderr)
        self.assertFalse(output.exists())


if __name__=='__main__':unittest.main()
