"""Installation lifecycle under temporary roots; no packages/system services changed."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "installation_test.json").read_text(encoding="utf-8")
)

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
def load(name, file):
    spec=importlib.util.spec_from_file_location(name,ROOT/file)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

manager=load('manager','deploy/desktop_preview/packaging/install_manager.py')
receipts=load('receipt','deploy/desktop_preview/installation.py')
discovery=load('discovery','deploy/desktop_preview/connection_discovery.py')
installer=load('installer','deploy/desktop_preview/packaging/installer.py')


class InstallationTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)/'home';self.home.mkdir()
        self.root=Path(self.tmp.name)/'release/0.58.0'
        self.exe=self.root/'app/EfantasDesktop/EfantasDesktop';self.exe.parent.mkdir(parents=True);self.exe.write_text('app binary')
        script=self.root/'Project_Efantas/deploy/install_pc.sh';script.parent.mkdir(parents=True);script.write_text('fixture')
        self.calls=[]
        # These tests were written for a Korean default. Without a recorded or saved language the manager
        # now follows the system language (test_display_language_order_ends_with_the_system_language).
        environment=patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':''})
        environment.start();self.addCleanup(environment.stop)
        def run(args,**kw):
            self.calls.append((args,kw))
            if args[0]=='bash':
                venv=Path(args[args.index('--venv')+1]);(venv/'bin').mkdir(parents=True,exist_ok=True);(venv/'bin/python').touch()
            return subprocess.CompletedProcess(args,0,stdout='1\n')
        self.manager=manager.Manager(self.root,self.home,run)
        self.manager.wait_ready=lambda unit,port:True
        self.manager.runtime_status=lambda port:"online"
        self.manager.removal_state=lambda port:{"search":None,"job":{"running":False}}

    def test_sample_registry_is_explicitly_isolated_from_local_server_and_shell(self):
        production = str(self.home / '.efantas/models/extra_detectors.json')
        with patch.dict('os.environ', {'EFANTAS_EXTRA_MODELS': production}):
            self.manager.install_server('local')
            self.manager.install_server('sample')
        sample = self.manager.component('sample')
        expected = str(sample / 'data/models/extra_detectors.json')
        units = {mode:(self.manager.unit_dir/self.manager.unit_name(mode)).read_text() for mode in ('local','sample')}
        self.assertIn('EFANTAS_EXTRA_MODELS=' + expected, units['sample'])
        self.assertNotIn(production, units['sample'])
        self.assertNotIn(expected, units['local'])
        install_envs = [kwargs['env'] for args,kwargs in self.calls if args[0]=='bash']
        self.assertEqual(install_envs[-1]['EFANTAS_EXTRA_MODELS'], expected)
        self.assertEqual(install_envs[0]['EFANTAS_EXTRA_MODELS'], production)

    def test_old_sample_unit_is_not_reused_or_started_with_an_unbound_registry(self):
        self.manager.install_server('sample')
        path = self.manager.unit_dir/self.manager.unit_name('sample')
        original = path.read_text()
        for altered in ('\n'.join(line for line in original.splitlines() if 'EFANTAS_EXTRA_MODELS' not in line) + '\n',
                        original + 'Environment="EFANTAS_EXTRA_MODELS=/other/production.json"\n'):
            path.write_text(altered); self.calls.clear()
            with self.assertRaisesRegex(ValueError, _KO["text_229321192e79"]):
                self.manager.install_server('sample')
            self.assertEqual(path.read_text(), altered)
            self.assertEqual(self.calls, [])
            self.assertEqual(self.manager.data['servers']['sample']['status'], 'installed')
        path.write_text(original)
        self.manager.install_server('sample')

    def test_old_sample_unit_refusal_is_translated_by_the_english_installer(self):
        self.manager.install_server('sample')
        path = self.manager.unit_dir/self.manager.unit_name('sample')
        original = path.read_text()
        path.write_text('\n'.join(line for line in original.splitlines() if 'EFANTAS_EXTRA_MODELS' not in line) + '\n')
        self.calls.clear()
        self.manager.language = 'en'
        with self.assertRaises(ValueError) as caught:
            self.manager.install_server('sample')
        translated = self.manager.text(str(caught.exception))
        self.assertTrue(translated.startswith('The sample server needs a separate model registry.'))
        self.assertIn('Finish any sample analysis', translated)
        self.assertIn('Stored data will be kept.', translated)
        self.assertFalse(any(_KO["text_64ee5293d31b"] <= char <= _KO["text_96c91a36d9d5"] for char in translated))
        self.assertEqual(self.calls, [])
        self.manager.language = 'ko'
        self.assertEqual(self.manager.text(str(caught.exception)),
                         _KO["text_de554a3904fa"])

    def test_app_then_local_addition_reuses_binary_and_registers_auto_endpoint(self):
        self.manager.app(custom=True);before=self.exe.read_bytes()
        self.manager.install_server('local')
        self.assertEqual(self.exe.read_bytes(),before)
        call=next(args for args,kw in self.calls if args[0]=='bash')
        self.assertIn('--skip-service',call);self.assertNotIn('--app',call)
        port=self.manager.data['servers']['local']['port']
        self.assertIn('http://127.0.0.1:'+str(port),receipts.local_origins(self.home,self.exe))
        info=receipts.snapshot(self.home,self.exe)
        self.assertEqual(info['items'][0]['label'],_KO["text_c46f59e1c4c9"])
        # Explicit receipt is installation evidence, not inference readiness.
        self.assertIn(_KO["text_f7c02af72c13"],info['note'])
        self.manager.app();self.assertTrue((self.root/'applications/efantas-desktop.desktop').exists())
        count=len([a for a,k in self.calls if a[0]=='bash']);self.manager.install_server('local');self.assertEqual(len([a for a,k in self.calls if a[0]=='bash']),count)

    def test_runtime_path_belongs_to_analysis_device_and_shell_target_does_not_leak(self):
        # Reproduce a PC development shell contaminating a fresh remote install.
        with patch.dict('os.environ', {'EFANTAS_RUNTIME_DIR':'/pc/only/runtime',
                                      'EFANTAS_DEVICE':'pc-local', 'EFANTAS_JETSON':'local', 'EFANTAS_INPUT_DIRS':'/private/old', 'EFANTAS_REMOTE_DIR':'/wrong/device'}):
            for mode in ('remote','local','sample'):
                self.manager.install_server(mode, remote='tester@device.example', pc_ip='192.0.2.3')
        installs=[kw['env'] for args,kw in self.calls if args[0]=='bash']
        for mode,env in zip(('remote','local','sample'),installs):
            unit=(self.manager.unit_dir/self.manager.unit_name(mode)).read_text()
            self.assertNotIn('/pc/only/runtime',unit)
            self.assertIn('UnsetEnvironment=EFANTAS_INPUT_DIRS EFANTAS_JETSON EFANTAS_REMOTE_DIR',unit)
            self.assertNotIn('EFANTAS_INPUT_DIRS',env)
            self.assertNotIn('EFANTAS_REMOTE_DIR',env)
            self.assertNotIn('EFANTAS_JETSON',env)
            if mode=='local':
                expected=str(self.manager.component(mode)/'runtime')
                self.assertEqual(env['EFANTAS_RUNTIME_DIR'],expected)
                self.assertIn('Environment="EFANTAS_RUNTIME_DIR='+expected+'"',unit)
                self.assertEqual(env['EFANTAS_DEVICE'],'pc-local')
            else:
                self.assertNotIn('EFANTAS_RUNTIME_DIR',env)
                self.assertNotIn('EFANTAS_DEVICE',env)
                self.assertNotIn('Environment="EFANTAS_RUNTIME_DIR=',unit)
                self.assertIn('UnsetEnvironment=EFANTAS_RUNTIME_DIR',unit)

    def test_integrated_setup_prepares_once_and_remote_reuses_common_tools(self):
        self.manager.app(custom=True);self.manager.prepare()
        self.assertFalse(self.manager.data['servers'])
        self.assertEqual(self.manager.data['common']['status'],'installed')
        count=len(self.calls);self.manager.prepare();self.assertEqual(len(self.calls),count)
        self.manager.install_server('remote',remote='tester@device.example',pc_ip='192.0.2.3')
        installs=[args for args,kw in self.calls if args[0]=='bash']
        self.assertEqual(len(installs),1)
        unit=(self.manager.unit_dir/self.manager.unit_name('remote')).read_text()
        self.assertIn(str(self.root/'common/venv/bin/python'),unit)
        self.assertIn('KillMode=process',unit)
        self.assertIn('Restart=always',unit)
        connection=self.manager.data['servers']['remote']['connection']
        self.assertEqual(connection['work_target'],'remote')
        self.assertEqual(connection['origin'],'http://127.0.0.1:'+str(self.manager.data['servers']['remote']['port']))
        self.assertEqual(receipts.snapshot(self.home,self.exe)['items'][0]['label'],_KO["text_01ef1e9c7862"])

    def test_common_environment_survives_app_only_removal_until_server_removal(self):
        self.manager.app();self.manager.prepare();self.manager.install_server('sample')
        common=self.root/'common/venv/bin/python'
        self.manager.remove(app=True)
        self.assertTrue(common.exists())
        self.assertTrue((self.home/'.local/share/applications/efantas-uninstall.desktop').exists())
        self.manager.remove(modes=['sample'],common=True)
        self.assertFalse(common.exists());self.assertNotIn('common',self.manager.data)
        self.assertFalse((self.home/'.local/share/applications/efantas-uninstall.desktop').exists())

    def test_active_or_unreachable_search_blocks_removal_before_any_files_change(self):
        self.manager.app();self.manager.install_server('local')
        for state in ({'search':{'status':'running'},'job':{'running':False}},
                      {'search':None,'job':{'running':True}},
                      {'search':None}, {}, {'search':{'status':'error'},'job':{'running':False}}):
            self.manager.removal_state=lambda port:state
            with self.assertRaisesRegex(ValueError,_KO["text_b5e989d3535f"]):self.manager.remove(app=True,modes=['local'])
            self.assertTrue(self.exe.exists());self.assertTrue(self.manager.owned('local'))
        def unavailable(port):raise OSError('offline')
        self.manager.removal_state=unavailable
        with self.assertRaisesRegex(ValueError,_KO["text_b5e989d3535f"]):self.manager.remove(modes=['local'])
        self.manager.removal_state=lambda port:{'search':{'status':'stopped'},'job':{'running':False}}
        self.manager.wait_ready=lambda unit,port:False
        with self.assertRaisesRegex(ValueError,_KO["text_b5e989d3535f"]):self.manager.remove(modes=['local'])
        self.assertTrue(self.manager.owned('local'))
        self.manager.wait_ready=lambda unit,port:True
        self.manager.remove(modes=['local']);self.assertFalse(self.manager.owned('local'))

    def test_dependency_failure_keeps_private_log_and_allows_retry(self):
        real=self.manager.run
        def fail(args,**kwargs):
            if args[0]=='bash':
                kwargs['stdout'].write('package installer diagnostic')
                raise subprocess.CalledProcessError(1,args)
            return real(args,**kwargs)
        self.manager.run=fail
        with self.assertRaisesRegex(ValueError,_KO["text_fb5efe747b4d"]):self.manager.prepare()
        self.assertEqual(self.manager.data['common']['status'],'failed')
        log=next((self.root/'logs').glob('*.log'))
        self.assertEqual(log.stat().st_mode&0o777,0o600)
        self.assertIn('diagnostic',log.read_text())
        self.manager.run=real;self.manager.prepare()
        self.assertEqual(self.manager.data['common']['status'],'installed')

    def test_saved_inactive_server_starts_without_reinstalling(self):
        self.manager.install_server('sample');self.calls.clear();base=self.manager.run
        def inactive(args,**kw):
            if 'is-active' in args:return subprocess.CompletedProcess(args,3)
            return base(args,**kw)
        self.manager.run=inactive;self.manager.install_server('sample')
        self.assertTrue(any('start' in a for a,k in self.calls))
        self.assertFalse(any(a[0]=='bash' for a,k in self.calls))

    def test_auto_port_does_not_take_existing_listener_and_explicit_collision_fails(self):
        with socket.socket() as sock:
            sock.bind(('0.0.0.0',0));sock.listen();port=sock.getsockname()[1]
            with self.assertRaises(ValueError):self.manager.choose_port(port)
            self.assertNotEqual(self.manager.choose_port(),port)
        self.assertFalse(self.calls)

    def test_two_server_components_get_distinct_ports_and_preserve_existing_service(self):
        self.manager.unit_dir.mkdir(parents=True);old=self.manager.unit_dir/'efantas-ops.service';old.write_text('existing service')
        self.manager.install_server('local');self.manager.install_server('sample')
        self.assertNotEqual(self.manager.data['servers']['local']['port'],self.manager.data['servers']['sample']['port'])
        self.assertEqual(old.read_text(),'existing service')
        self.assertTrue(all('efantas-ops.service' not in args for args,kw in self.calls))

    def test_server_start_failure_is_not_reported_as_installed(self):
        self.manager.wait_ready=lambda unit,port:False
        with self.assertRaises(ValueError):self.manager.install_server('sample')
        self.assertEqual(self.manager.data['servers']['sample']['status'],'failed')
        self.assertEqual(receipts.local_origins(self.home,self.exe),[])
        self.assertTrue(any('disable' in args for args,kw in self.calls))

    def test_failed_install_retry_reuses_venv_and_unknown_removal_is_rejected(self):
        self.manager.wait_ready=lambda unit,port:False
        with self.assertRaises(ValueError):self.manager.install_server('sample')
        marker=self.manager.component('sample')/'venv/existing-package';marker.write_text('keep')
        self.manager.wait_ready=lambda unit,port:True;self.manager.install_server('sample')
        self.assertEqual(marker.read_text(),'keep')
        self.assertEqual(self.manager.data['servers']['sample']['status'],'installed')
        with self.assertRaises(ValueError):self.manager.remove(modes=['local'])

    def test_app_removal_keeps_server_keys_models_and_saved_settings(self):
        self.manager.app();self.manager.install_server('local')
        component=self.manager.component('local');key=component/'Project_Efantas/.env';key.write_text('fixture secret')
        model=component/'runtime/model.engine';model.parent.mkdir();model.write_text('model')
        self.calls.clear();self.manager.remove(app=True)
        self.assertFalse(self.exe.exists());self.assertFalse(self.calls)
        self.assertEqual(key.read_text(),'fixture secret');self.assertEqual(model.read_text(),'model')
        self.assertTrue(self.manager.owned('local'))

    def test_language_default_survives_backend_addition_reinstall_and_removal(self):
        self.manager.app(custom=True)
        self.manager.seed_language('en')
        marker=self.manager.app_data/'installer-language.json'
        settings=self.manager.app_data/'desktop.json'
        settings.write_text('{"version":1,"language":"ko","zoom":120}\n')
        marker_before=marker.read_bytes();settings_before=settings.read_bytes()
        self.manager.install_server('sample')
        self.assertEqual(self.manager.data['servers']['sample']['connection']['name'], _KO["text_d080d0ef2e9a"])
        replacement=manager.Manager(self.root,self.home,self.manager.run)
        replacement.app(custom=True)
        self.assertEqual(replacement.language,'en')
        replacement.remove(app=True)
        self.assertEqual(marker.read_bytes(),marker_before)
        self.assertEqual(settings.read_bytes(),settings_before)

    def test_language_progress_and_dependency_diagnostics_are_separate(self):
        import contextlib,io
        self.manager.language='en'
        self.manager.json_progress=True
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            self.manager.progress(1,_KO["text_714a857d1d70"])
        self.assertEqual(json.loads(output.getvalue())['message'],'Preparing the app')
        self.assertEqual(self.manager.text(_KO["text_8b65b24ae934"]),
                         'Analysis tools could not be prepared. Details: /tmp/example.log')
        diagnostic=_KO["text_7e6c95e6385e"]
        self.assertEqual(self.manager.text(diagnostic),diagnostic)

    def test_display_language_order_ends_with_the_system_language(self):
        # The caller's language, then the one recorded at install, then the app's saved one, then the system language.
        def language(**environment):
            with patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'','EFANTAS_INSTALLER_LANGUAGE':'',**environment}):
                return manager.Manager(self.root,self.home,lambda args,**kw:subprocess.CompletedProcess(args,0,stdout='1\n')).language
        self.assertEqual(language(LANG='en_US.UTF-8'),'en')
        self.assertEqual(language(LANG='C.UTF-8'),'en')
        self.assertEqual(language(),'en')
        self.assertEqual(language(LANG='ko_KR.UTF-8'),'ko')
        self.manager.app_data.mkdir(parents=True,exist_ok=True)
        (self.manager.app_data/'installer-language.json').write_text('{"version":1,"language":"ko"}\n')
        self.assertEqual(language(LANG='en_US.UTF-8'),'ko')
        (self.manager.app_data/'desktop.json').write_text('{"version":1,"language":"en"}\n')
        self.assertEqual(language(LANG='ko_KR.UTF-8'),'en')
        self.manager.data['app_language']='ko';self.manager.save()
        self.assertEqual(language(LANG='en_US.UTF-8'),'ko')
        self.assertEqual(language(LANG='ko_KR.UTF-8',EFANTAS_INSTALLER_LANGUAGE='en'),'en')
        # argument_language reads the app's saved language too: never the real user's profile (an empty fixture folder).
        empty=str(self.home/'no-app-data')
        with patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'en_US.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':empty}):
            self.assertEqual(manager.argument_language([]),'en')
            self.assertEqual(manager.argument_language(['--language','ko']),'ko')
            self.assertEqual(manager.argument_language(['--language','ja']),'en')
        with patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':empty}):
            self.assertEqual(manager.argument_language([]),'ko')

    def test_help_language_always_matches_the_display_language(self):
        # One pick for both (pick_language): over every combination of caller, receipt, saved app language and system
        # language, including values that are set but not supported.
        data=self.home/'.local/share';app=data/'Efantas/DesktopPreview';app.mkdir(parents=True,exist_ok=True)
        receipt=self.root/'installation.json';saved=app/'desktop.json'
        run=lambda args,**kw:subprocess.CompletedProcess(args,0,stdout='1\n')
        checked=0
        for caller in ('','ko','en','fr','KO'):
            for recorded in (None,'ko','en','fr',1):
                for kept in (None,'ko','en'):
                    for system in ('ko_KR.UTF-8','en_US.UTF-8'):
                        if recorded is None: receipt.unlink(missing_ok=True)
                        else: receipt.write_text(json.dumps({'schema':1,'version':self.root.name,'root':str(self.root.resolve()),'app':False,'servers':{},'app_language':recorded}))
                        if kept is None: saved.unlink(missing_ok=True)
                        else: saved.write_text(json.dumps({'version':1,'language':kept}))
                        with self.subTest(caller=caller,recorded=recorded,kept=kept,system=system), \
                             patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':system,'EFANTAS_INSTALLER_LANGUAGE':caller,'XDG_DATA_HOME':str(data)}):
                            shown=manager.Manager(self.root,self.home,run).language
                            self.assertEqual(manager.argument_language(['--root',str(self.root)]),shown)
                            self.assertEqual(manager.argument_language(['--ro',str(self.root)]),shown)          # argparse's prefix
                            self.assertEqual(manager.argument_language([f'--roo={self.root}']),shown)
                        checked+=1
        self.assertEqual(checked,150)

    def test_only_this_installations_receipt_gives_a_language(self):
        receipt=self.root/'installation.json'
        for value,expected in (({'schema':1,'root':str(self.root.resolve()),'app_language':'ko'},'ko'),
                               ({'schema':1,'root':'/moved/elsewhere','app_language':'ko'},None),
                               ({'schema':2,'root':str(self.root.resolve()),'app_language':'ko'},None),
                               ({'schema':1,'root':str(self.root.resolve()),'app_language':'fr'},None),([1,2],None),('x',None)):
            with self.subTest(value=value):
                receipt.write_text(json.dumps(value))
                self.assertEqual(manager.receipt_language(self.root),expected)
        loop=self.home/'loop';loop.symlink_to(loop)
        self.assertIsNone(manager.receipt_language(loop))                                  # a symlink loop is unreadable

    def test_errors_while_reading_the_installation_use_the_same_order(self):
        # Before the receipt is checked: the caller, this installation's receipt, the saved app language, the system language.
        bare=self.home/'bare-release';bare.mkdir()                                          # no Project_Efantas: Manager refuses
        (bare/'installation.json').write_text(json.dumps({'schema':1,'root':str(bare.resolve()),'app_language':'ko'}))
        empty=str(self.home/'no-app-data')
        data=self.home/'early-data'                                                         # XDG for argument_language; Manager with a fixture home reads
        app=self.manager.app_data;app.mkdir(parents=True,exist_ok=True)                       # the app's saved language under that home
        refuse=lambda: manager.Manager(bare,self.home,lambda args,**kw:None)
        missing='Installation source files were not found.'
        for caller,saved,system,expected in (('','', 'en_US.UTF-8','ko'),          # the receipt over the system language
                                             ('','en','ko_KR.UTF-8','ko'),          # the receipt over the saved app language
                                             ('en','','ko_KR.UTF-8','en')):         # the caller over the receipt
            (app/'desktop.json').unlink(missing_ok=True)
            if saved: (app/'desktop.json').write_text(json.dumps({'version':1,'language':saved}))
            with self.subTest(caller=caller,saved=saved,system=system), \
                 patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':system,'EFANTAS_INSTALLER_LANGUAGE':caller,'XDG_DATA_HOME':str(data),'HOME':str(self.home)}):
                with self.assertRaises(ValueError) as caught: refuse()
                self.assertEqual(str(caught.exception),manager.installer_text(missing,expected))
        (bare/'installation.json').unlink()                                                  # no receipt: the saved app language, then the system
        (app/'desktop.json').write_text(json.dumps({'version':1,'language':'en'}))
        with patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':str(data),'HOME':str(self.home)}):
            with self.assertRaises(ValueError) as caught: refuse()
            self.assertEqual(str(caught.exception),manager.installer_text(missing,'en'))
        (app/'desktop.json').unlink()                                                        # nothing at all: the system language
        with patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':str(data),'HOME':str(self.home)}):
            with self.assertRaises(ValueError) as caught: refuse()
            self.assertEqual(str(caught.exception),manager.installer_text(missing,'ko'))
        self.assertFalse((app/'desktop.json').exists())                                       # so below only --language can give English
        # main(): an explicit --language reaches construction errors, reported as a message (no traceback), never past them.
        # Manager runs in the fixture home with a runner that refuses everything, whatever the receipt check does.
        moved=self.root;(moved/'installation.json').write_text(json.dumps({'schema':1,'root':'/moved/elsewhere','servers':{},'app_language':'ko'}))
        def no_run(args,**kw): raise AssertionError('main() ran a command: '+' '.join(map(str,args)))
        real=manager.Manager
        built=lambda root: real(root,self.home,no_run)
        for json_progress in (False,True):
            stderr,stdout=io.StringIO(),io.StringIO()
            argv=['manager','--root',str(moved),'--language','en','--install','sample']+(['--json-progress'] if json_progress else [])
            with self.subTest(json_progress=json_progress), \
                 patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':empty,'HOME':str(self.home)}), \
                 patch.object(manager,'Manager',side_effect=built),patch.object(manager.sys,'argv',argv), \
                 contextlib.redirect_stderr(stderr),contextlib.redirect_stdout(stdout):
                self.assertEqual(manager.main(),1)
            message=manager.installer_text('Setup could not be completed: ','en')+manager.installer_text('The installation record belongs to a different location.','en')
            if json_progress: self.assertEqual(json.loads(stdout.getvalue()),{'error':True,'step':0,'message':message})
            else: self.assertEqual(stderr.getvalue(),message+'\n')
        # receipts Manager cannot read are messages too: not an object, or nested too deeply to decode
        for raw,reason in (('[]','Check the installation record.'),('null','Check the installation record.'),('['*200000,None)):
            (moved/'installation.json').write_text(raw)
            stderr=io.StringIO()
            with self.subTest(receipt=raw[:8]), \
                 patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'en_US.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':empty,'HOME':str(self.home)}), \
                 patch.object(manager,'Manager',side_effect=built),patch.object(manager.sys,'argv',['manager','--root',str(moved),'--install','sample']), \
                 contextlib.redirect_stderr(stderr),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(manager.main(),1)
            self.assertTrue(stderr.getvalue().startswith(manager.installer_text('Setup could not be completed: ','en')),stderr.getvalue()[:200])
            self.assertNotIn('Traceback',stderr.getvalue())
            if reason: self.assertIn(manager.installer_text(reason,'en'),stderr.getvalue())

    def test_the_installer_copy_of_the_locale_rule_is_exact(self):
        rule=manager._installer_locale
        for value,expected in (('ko','ko'),('ko_KR.UTF-8','ko'),('ko.UTF-8','ko'),('ko_KR@x','ko'),('korean','ko'),('korean.euc','ko'),
                               ('kok_IN.UTF-8','en'),('KO_KR.UTF-8','en'),('Korean','en'),('kor','en'),('C.UTF-8','en'),('','en')):
            with self.subTest(value=value):
                self.assertEqual(rule.system_language({'LANG':value}),expected)
        self.assertEqual(rule.system_language({'LC_ALL':'ko_KR.UTF-8','LANG':'en_US.UTF-8'}),'ko')
        self.assertEqual(rule.system_language({'LC_MESSAGES':'en_US.UTF-8','LANG':'ko_KR.UTF-8'}),'en')
        self.assertEqual(rule.LOCALE_PICK,'ko|ko_*|ko.*|ko@*|korean|korean.*')

    def test_install_script_logs_in_the_shown_language(self):
        for code in ('en','ko'):
            self.calls.clear();self.manager.language=code;self.manager.data.pop('common',None)
            self.manager.prepare()
            scripts=[kw['env'] for args,kw in self.calls if args[0]=='bash']
            self.assertTrue(scripts)
            self.assertEqual({env['EFANTAS_SAY_LANG'] for env in scripts},{code})
        for code in ('en','ko'):
            self.calls.clear();self.manager.language=code;self.manager.data['servers'].pop('sample',None);self.manager.data.pop('common',None)   # not shared: install_pc.sh runs
            with patch.dict('os.environ',{'EFANTAS_SAY_LANG':'ko' if code=='en' else 'en'}):   # a caller's value does not win
                self.manager.install_server('sample')
            scripts=[kw['env'] for args,kw in self.calls if args[0]=='bash']
            self.assertTrue(scripts)
            self.assertEqual({env['EFANTAS_SAY_LANG'] for env in scripts},{code})

    def test_a_profile_the_manager_cannot_read_does_not_stop_it(self):
        self.manager.app_data.mkdir(parents=True,exist_ok=True)
        (self.manager.app_data/'desktop.json').write_text('['*60000)
        self.assertIsNone(manager.saved_app_language(self.manager.app_data))
        (self.manager.app_data/'installer-language.json').write_text('{"version":1,"language":"en"}\n')
        self.assertEqual(manager.saved_app_language(self.manager.app_data),'en')
        (self.root/'installation.json').write_text('['*60000)
        self.assertIsNone(manager.receipt_language(self.root))
        (self.root/'installation.json').unlink()
        with patch.dict('os.environ',{'LC_ALL':'','LC_MESSAGES':'','LANG':'en_US.UTF-8','EFANTAS_INSTALLER_LANGUAGE':''}):
            self.assertEqual(manager.Manager(self.root,self.home,lambda args,**kw:subprocess.CompletedProcess(args,0,stdout='1\n')).language,'en')

    def test_help_and_errors_use_the_same_order_as_the_display(self):
        data=self.home/'xdg-data';app=data/'Efantas/DesktopPreview';app.mkdir(parents=True)
        base={'LC_ALL':'','LC_MESSAGES':'','LANG':'ko_KR.UTF-8','EFANTAS_INSTALLER_LANGUAGE':'','XDG_DATA_HOME':str(data)}
        with patch.dict('os.environ',base):
            self.assertEqual(manager.argument_language(['--root',str(self.root)]),'ko')
            (app/'desktop.json').write_text('{"version":1,"language":"en"}\n')
            self.assertEqual(manager.argument_language(['--root',str(self.root)]),'en')          # the app's saved language
            self.assertEqual(manager.argument_language(['--root',str(self.root),'--language','ko']),'ko')
            (self.root/'installation.json').write_text(json.dumps({'schema':1,'root':str(self.root.resolve()),'app_language':'ko'}))
            self.assertEqual(manager.argument_language(['--root',str(self.root)]),'ko')          # the one recorded at install
            self.assertEqual(manager.argument_language([f'--root={self.root}']),'ko')
        with patch.dict('os.environ',dict(base,EFANTAS_INSTALLER_LANGUAGE='en')):
            self.assertEqual(manager.argument_language(['--root',str(self.root)]),'en')          # the caller's language first

    def test_invalid_language_does_not_change_saved_default(self):
        self.manager.seed_language('ko')
        marker=self.manager.app_data/'installer-language.json'
        before=marker.read_bytes()
        for code in ('ja','zh-CN','auto',''):
            with self.assertRaises(ValueError):self.manager.seed_language(code)
            self.assertEqual(marker.read_bytes(),before)

    def test_server_removal_keeps_app_and_personal_files_but_removes_own_venv(self):
        self.manager.app();self.manager.install_server('sample')
        component=self.manager.component('sample');data=component/'data';data.mkdir(exist_ok=True);(data/'event.json').write_text('keep')
        self.manager.remove(modes=['sample'])
        self.assertTrue(self.exe.exists());self.assertFalse((component/'venv').exists())
        self.assertEqual((data/'event.json').read_text(),'keep');self.assertFalse(self.manager.owned('sample'))
        self.assertEqual(json.loads((data/'server_language.json').read_text()),{'language':self.manager.language})   # kept with the data

    def test_a_server_keeps_the_language_shown_at_its_install(self):
        """The component's data root keeps the language (for its tools and MCP) and its unit sets EFANTAS_LANG (which outranks the
        service manager's environment) — also for a component that shares the common tools and runs no install_pc.sh."""
        for language in ('ko','en'):
            self.manager.language=language
            self.manager.install_server('sample')
            component=self.manager.component('sample')
            self.assertEqual(json.loads((component/'data'/'server_language.json').read_text()),{'language':language})
            unit=(self.manager.unit_dir/self.manager.unit_name('sample')).read_text()
            self.assertIn('Environment="EFANTAS_LANG='+language+'"',unit)
            self.manager.remove(modes=['sample'])
        # with the shared tools prepared, no install_pc.sh runs: the manager's own write is the only one
        self.manager.data['common']={'status':'installed'};python=self.root/'common/venv/bin/python';python.parent.mkdir(parents=True);python.touch()
        for language in ('en','ko'):
            self.calls.clear();self.manager.language=language
            self.manager.install_server('sample')
            self.assertFalse([args for args,kw in self.calls if args[0]=='bash'])
            self.assertTrue(self.manager.data['servers']['sample']['shared'])
            component=self.manager.component('sample')
            self.assertEqual(json.loads((component/'data'/'server_language.json').read_text()),{'language':language})
            self.assertIn('Environment="EFANTAS_LANG='+language+'"',(self.manager.unit_dir/self.manager.unit_name('sample')).read_text())
            self.manager.remove(modes=['sample'])

    def test_foreign_service_or_symlink_refuses_removal_before_app_deletion(self):
        self.manager.install_server('sample');unit=self.manager.unit_dir/self.manager.unit_name('sample')
        unit.write_text(unit.read_text().replace('WorkingDirectory=','ForeignDirectory='))
        with self.assertRaises(ValueError):self.manager.remove(app=True,modes=['sample'])
        self.assertTrue(self.exe.exists())
        self.assertFalse(any('disable' in args for args,kw in self.calls))

    def test_newer_launcher_is_not_deleted_with_old_app(self):
        self.manager.app();menu=Path(self.manager.data['menu']);menu.write_text('Exec=/different/release/app/EfantasDesktop/EfantasDesktop')
        self.manager.remove(app=True);self.assertTrue(menu.exists())

    def test_unknown_install_and_removed_receipt_do_not_claim_local_capability(self):
        self.assertEqual(receipts.snapshot(self.home,self.exe)['items'],[])
        self.manager.app();self.manager.remove(app=True)
        self.assertFalse(receipts.snapshot(self.home,self.exe)['items'][0]['app'])
        self.assertEqual(receipts.local_origins(self.home,self.exe),[])

    def test_ssh_config_hints_never_run_proxy_or_accept_wildcards(self):
        config=self.home/'.ssh/config';config.parent.mkdir()
        config.write_text('Host device\n HostName 192.0.2.10\n User tester\n Port 2222\n IdentityFile ~/.ssh/key\nHost *\n User root\nHost proxy\n HostName 192.0.2.11\n User tester\n ProxyCommand bad\n')
        values=discovery.ssh_profiles(self.home)
        self.assertEqual(len(values),1);self.assertEqual(values[0]['ssh_host'],'192.0.2.10')
        self.assertEqual(values[0]['ssh_port'],2222);self.assertEqual(values[0]['ssh_key'],str(self.home/'.ssh/key'))

    def test_remote_callback_address_is_selected_from_route_and_manual_value_is_preserved(self):
        with patch.object(manager,'route_address',return_value='192.0.2.3') as route:
            self.manager.install_server('remote',remote='tester@device.example')
            route.assert_called_once_with('device.example')
        content=(self.manager.unit_dir/self.manager.unit_name('remote')).read_text()
        self.assertIn('"--pc-ip" "192.0.2.3"',content)
        self.assertIn('"--jetson" "tester@device.example"',content)

    @unittest.skipUnless(shutil.which('systemd-analyze'), 'systemd parser unavailable')
    def test_generated_unit_is_accepted_by_real_systemd_parser(self):
        self.manager.install_server('sample')
        exe=self.manager.component('sample')/'venv/bin/python'
        exe.write_text('#!/bin/sh\nexit 0\n');exe.chmod(0o755)
        result=subprocess.run(['systemd-analyze','--user','verify',str(self.manager.unit_dir/self.manager.unit_name('sample'))],capture_output=True,text=True)
        if 'Failed to lookup RuntimeDirectory' in result.stderr:self.skipTest('No user systemd environment')
        self.assertEqual(result.returncode,0,result.stderr)

    def test_ready_check_verifies_the_service_pid_owns_the_port(self):
        import os
        with socket.socket() as sock:
            sock.bind(('0.0.0.0',0));sock.listen()
            m=manager.Manager(self.root,self.home,lambda args,**kw:subprocess.CompletedProcess(args,0,stdout=str(os.getpid())))
            self.assertTrue(m.wait_ready('fixture.service',sock.getsockname()[1]))

    def test_stopped_legacy_and_other_installation_ports_are_reserved(self):
        self.manager.unit_dir.mkdir(parents=True)
        (self.manager.unit_dir/'efantas-ops.service').write_text('ExecStart=python server.py --port 8807 --jetson remote')
        with patch.object(self.manager,'other_receipts',return_value=[{'servers':{'remote':{'port':8808}}}]):
            for port in (8790,8807,8808):
                with self.assertRaises(ValueError):self.manager.choose_port(port)

    def test_second_local_configuration_is_rejected_before_installing(self):
        with patch.object(self.manager,'other_receipts',return_value=[{'servers':{'local':{'status':'installed'}}}]):
            with self.assertRaisesRegex(ValueError,_KO["text_e17314a913ff"]):self.manager.install_server('local')
        self.assertFalse(self.calls)
        self.manager.unit_dir.mkdir(parents=True)
        (self.manager.unit_dir/'efantas-ops.service').write_text('ExecStart=python server.py --jetson local --port 8790')
        with self.assertRaisesRegex(ValueError,_KO["text_3361d9c4ef64"]):self.manager.install_server('local')
        self.assertFalse(self.calls)

    def test_local_unsafe_prefix_rejected_but_app_supports_spaces(self):
        target=self.root.parent/'release with spaces'
        shutil.copytree(self.root,target)
        m=manager.Manager(target,self.home,self.manager.run)
        m.app(custom=True)
        with self.assertRaisesRegex(ValueError,_KO["text_e10cf8d02696"]):m.install_server('local')
        self.assertFalse(self.calls)

    def test_installer_header_is_valid_shell_and_uses_manager_without_global_server_kills(self):
        result=subprocess.run(['bash','-n'],input=installer.HEADER,text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotIn('fuser',installer.HEADER);self.assertIn('install_manager.py',installer.HEADER)


if __name__=='__main__':unittest.main()
