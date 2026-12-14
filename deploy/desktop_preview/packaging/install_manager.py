"""Component manager for a single Linux desktop release (stdlib only).

Backend dependency setup is delegated with --skip-service. Each component has
its own data and owned service; remote/sample may reuse prepared common tools.
Only local analysis uses a PC runtime path. Existing servers are untouched.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time
import threading

import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


import importlib.util as _installer_import
_locale_spec = _installer_import.spec_from_file_location('efantas_installer_locale', Path(__file__).with_name('installer_locale.py'))
_installer_locale = _installer_import.module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_installer_locale)

MODES = {'local': 'Analyze on this PC', 'remote': 'Analyze on another device', 'sample': 'Sample server'}
KO_MODE_NAMES = _installer_locale.mode_names('ko')

# Standalone installer-owned copy: English source -> Korean translation.
# The manager must run before the app/Qt is available. Dependency logs stay raw.
KO_MESSAGES = _installer_locale.translation_map('manager.message')
KO_PREFIXES = _installer_locale.translation_map('manager.prefix')


def installer_text(message, language):
    if language == 'ko':
        if message in KO_MESSAGES: return KO_MESSAGES[message]
        for original, translated in KO_PREFIXES.items():
            if message.startswith(original): return translated + message[len(original):]
    else:
        # Accept installer-owned legacy messages; preserve other diagnostics.
        for original, translated in KO_MESSAGES.items():
            if message == translated: return original
        for original, translated in KO_PREFIXES.items():
            if message.startswith(translated): return original + message[len(translated):]
    return message


def pick_language(*sources):
    """The display language: the first source that gives 'ko' or 'en', else the system language. A source is a value or a
    zero-argument callable, read only when the sources before it gave nothing (help text never opens files it does not need).
    Manager and argument_language both use this, with the same sources in the same order (main() hands an explicit
    --language to Manager as the caller's language)."""
    for source in sources:
        value = source() if callable(source) else source
        if value in ('ko', 'en'):
            return value
    return _installer_locale.system_language()


def _long_option(arg, options):
    """The long option argparse reads from arg: an exact name, or a prefix of exactly one (argparse's abbreviations); else None."""
    name = arg.split('=', 1)[0]
    if not name.startswith('--') or name == '--':
        return None
    hits = [option for option in options if option == name] or [option for option in options if option.startswith(name)]
    return hits[0] if len(hits) == 1 else None


def argument_language(argv):
    """Select CLI help/error copy without changing settings, in Manager's order: --language, the caller's language,
    the one recorded at install, the app's saved one, then the system language."""
    selected, root = None, Path(__file__).resolve().parent
    options = [option for option in build_parser('en')._option_string_actions if option.startswith('--')]
    for index, arg in enumerate(argv):
        if arg == '--': break
        name = _long_option(arg, options)
        if name not in ('--language', '--root'):
            continue
        value = arg.split('=', 1)[1] if '=' in arg else argv[index + 1] if index + 1 < len(argv) else None
        if value is None:
            continue
        if name == '--language':
            selected = value
        else:
            root = Path(value)
    return pick_language(selected, os.environ.get('EFANTAS_INSTALLER_LANGUAGE'), lambda: receipt_language(root),
                         lambda: saved_app_language(default_app_data()))


def default_app_data(home=None):
    """The app's data folder, as Manager computes it (XDG_DATA_HOME unless a fixture home is given)."""
    base = Path(os.environ['XDG_DATA_HOME']) if home is None and os.environ.get('XDG_DATA_HOME') else Path(home or Path.home())/'.local/share'
    return base/'Efantas/DesktopPreview'


def receipt_language(root):
    """The app language recorded at install (installation.json app_language), from a receipt Manager would accept
    (schema 1, this root); None if absent, unreadable or not this installation's."""
    try:
        root = Path(root).resolve()
        with (root/'installation.json').open(encoding='utf-8') as stream:
            raw = stream.read(1048577)
        value = json.loads(raw) if len(raw) <= 1048576 else None
        if not isinstance(value, dict) or value.get('schema') != 1 or value.get('root') != str(root):
            return None
        language = value.get('app_language')
        return language if language in ('ko', 'en') else None
    except (OSError, ValueError, RuntimeError):   # RuntimeError: a symlink loop in resolve(), and RecursionError
        return None


def saved_app_language(app_data):
    """The app's saved language (desktop.json, then the installer marker), as the installer header reads it; None if absent."""
    for name, limit in (('desktop.json', 65536), ('installer-language.json', 4096)):
        try:
            with (Path(app_data) / name).open(encoding='utf-8') as stream:
                raw = stream.read(limit + 1)
            value = json.loads(raw) if len(raw) <= limit else None
            if isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 1 and value.get('language') in ('ko', 'en'):
                return value['language']
        except (OSError, ValueError, RecursionError):           # a deeply nested profile is unreadable, not fatal
            pass
    return None


def validated_language(value):
    if value not in ('ko', 'en'):
        raise ValueError(_installer_locale.text('p5.packaging.manager.legacy.64132b7f21a2fc'))
    return value


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
    temp.chmod(0o600); temp.replace(path)


def quote(value):
    return '"'+str(value).replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('\n','\\n')+'"'


def route_address(host):
    # UDP connect selects the local route; no application packet is sent.
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.settimeout(3);sock.connect((host,22));return sock.getsockname()[0]


class Manager:
    def __init__(self, root, home=None, run=None):
        self.root = Path(root).resolve(); self.home = Path(home or Path.home())
        # An explicit fixture home isolates preference writes from the real PC.
        self.app_data = default_app_data(home)
        # Errors before the receipt is checked use the same order as everything after (pick_language).
        self.language = pick_language(os.environ.get('EFANTAS_INSTALLER_LANGUAGE'), lambda: receipt_language(self.root),
                                      lambda: saved_app_language(self.app_data))
        if any(ord(c)<32 for c in str(self.root)): raise ValueError(self.text('The installation path cannot contain control characters.'))
        self.run = run or subprocess.run
        self.json_progress = False
        self.path = self.root/'installation.json'
        self.index = self.home/'.local/share/Efantas/installations'/('release-'+hashlib.sha256(str(self.root).encode()).hexdigest()[:16]+'.json')
        self.unit_dir = self.home/'.config/systemd/user'
        if not (self.root/'Project_Efantas/deploy/install_pc.sh').is_file(): raise ValueError(self.text('Installation source files were not found.'))
        self.data = {'schema':1, 'version':self.root.name, 'root':str(self.root), 'app':False, 'servers':{}}
        if self.path.exists():
            value = json.loads(self.path.read_text())
            if not isinstance(value, dict): raise ValueError(self.text('Check the installation record.'))
            if value.get('schema') != 1 or value.get('root') != str(self.root): raise ValueError(self.text('The installation record belongs to a different location.'))
            if not isinstance(value.get('servers'),dict): raise ValueError(self.text('Check the installation record.'))
            self.data = value
        # The installer's language, then the one recorded at install, then the app's saved one, then the system language.
        self.language = pick_language(os.environ.get('EFANTAS_INSTALLER_LANGUAGE'), self.data.get('app_language'),
                                      lambda: saved_app_language(self.app_data))

    def text(self, message):
        return installer_text(message, self.language)

    def mode_name(self, mode):
        return (KO_MODE_NAMES if self.language == 'ko' else MODES)[mode]

    def seed_language(self, language):
        """Set the first-run default without rewriting existing app preferences.

        DesktopSettings uses this marker only when desktop.json has no valid
        language. Reinstalling or adding a server without --language leaves it.
        """
        language = validated_language(language)
        atomic(self.app_data/'installer-language.json', {'version':1, 'language':language})
        self.data['app_language'] = language
        self.language = language
        self.save()

    @contextmanager
    def lock(self):
        import fcntl
        with (self.root/'.manage.lock').open('w') as stream:
            try: fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise ValueError(self.text('Another installation or removal is in progress.'))
            yield

    def save(self):
        index=self.root.parent.parent/'installations'/self.index.name if self.data.get('custom') else self.index
        atomic(self.path, self.data); atomic(index, {'root':str(self.root)})

    def unit_name(self, mode):
        return 'efantas-desktop-'+hashlib.sha256(str(self.root).encode()).hexdigest()[:12]+'-'+mode+'.service'

    def component(self, mode):
        if mode not in MODES: raise ValueError(self.text('Unsupported server component.'))
        result = self.root/'components'/mode
        if result.resolve() != result or (self.root/'components').is_symlink(): raise ValueError(self.text('Component folders cannot be symbolic links.'))
        return result

    def progress(self, step, message):
        message = self.text(message)
        if self.json_progress:
            print(json.dumps({'step':step,'total':4,'message':message},ensure_ascii=False),flush=True)
        else:
            print('['+'■'*step+'□'*(4-step)+'] '+message,flush=True)

    def command(self, args, **kwargs):
        if args[0] != 'bash': return self.run(args, check=True, capture_output=True, text=True, **kwargs)
        logs=self.root/'logs';logs.mkdir(exist_ok=True)
        log=logs/('setup-'+str(time.time_ns())+'.log')
        done=threading.Event()
        def pulse():
            while not done.wait(10): self.progress(2,'Preparing analysis tools. Please wait…')
        worker=threading.Thread(target=pulse,daemon=True);worker.start()
        try:
            with log.open('w') as stream:
                log.chmod(0o600)
                return self.run(args,check=True,stdout=stream,stderr=subprocess.STDOUT,**kwargs)
        except subprocess.CalledProcessError:
            raise ValueError(self.text('Analysis tools could not be prepared. Details: '+str(log))) from None
        finally: done.set();worker.join(timeout=1)

    def prepare(self):
        """Install common tools once; choose the inference device inside the app."""
        common=self.root/'common'
        if common.is_symlink(): raise ValueError(self.text('Check the shared tools folder.'))
        if self.data.get('common',{}).get('status')=='installed' and (common/'venv/bin/python').is_file():
            self.progress(2,'Using the analysis tools already installed.'); return
        common.mkdir(exist_ok=True)
        self.data['common']={'status':'installing'};self.save()
        env=dict(os.environ,EFANTAS_HOME=str(common/'data'),EFANTAS_SAY_LANG=self.language)
        for key in ('EFANTAS_RUNTIME_DIR','EFANTAS_DEVICE','EFANTAS_JETSON','EFANTAS_INPUT_DIRS','EFANTAS_REMOTE_DIR'):env.pop(key,None)
        self.progress(2,'Preparing analysis tools: the first installation includes a download.')
        try:
            self.command(['bash',str(self.root/'Project_Efantas/deploy/install_pc.sh'),'--no-edge','--skip-service','--venv',str(common/'venv')],env=env)
            self.data['common']={'status':'installed'};self.save()
        except Exception:
            self.data['common']={'status':'failed'};self.save();raise


    def owned(self, mode):
        unit = self.unit_dir/self.unit_name(mode)
        if not unit.exists(): return False
        # Never stop/delete a service with a coincidentally matching filename.
        marker = '# Efantas owner: '+str(self.component(mode))+'\n'
        content=unit.read_text()
        if not content.startswith(marker) or ('WorkingDirectory='+str(self.component(mode)/'Project_Efantas').replace('%','%%')+'\n') not in content: raise ValueError(self.text('This service belongs to another installation: '+unit.name))
        return True

    def app(self, custom=False):
        exe = self.root/'app/EfantasDesktop/EfantasDesktop'
        if not exe.is_file(): raise ValueError(self.text('The app executable is missing. Run the installer again to restore it.'))
        custom = custom or self.data.get('custom',False)
        self.data['custom'] = custom
        menu = self.root/'applications' if custom else self.home/'.local/share/applications'
        menu.mkdir(parents=True, exist_ok=True)
        entry = menu/'efantas-desktop.desktop'
        entry.write_text('[Desktop Entry]\nType=Application\nName=Efantas Desktop\nExec='+quote(exe).replace('$','\\$').replace('`','\\`')+'\nIcon='+str(exe.parent/'_internal/desktop-ui/assets/app-icon.png')+'\nTerminal=false\nCategories=Utility;\nStartupWMClass=DesktopPreview\n')
        marker='X-Efantas-Install-ID='+hashlib.sha256(str(self.root).encode()).hexdigest()+'\n'
        entry.write_text(entry.read_text()+marker)
        remove_entry=menu/'efantas-uninstall.desktop'
        remove_entry.write_text('[Desktop Entry]\nType=Application\nName='+self.text('Uninstall Efantas')+'\nExec=/bin/bash '+quote(self.root/'uninstall.sh').replace('$','\\$').replace('`','\\`')+'\nIcon=utilities-terminal\nTerminal=true\nCategories=Utility;\n'+marker)
        self.data['setup_version'] = 1
        self.data['app'] = True; self.data['menu'] = str(entry); self.save()

    def other_receipts(self):
        paths = list((self.home/'.local/opt/efantas/releases').glob('*/installation.json'))
        for directory in (self.home/'.local/share/Efantas/installations',self.root.parent.parent/'installations'):
            for entry in list(directory.glob('*.json'))[:128]:
                try:
                    if entry.stat().st_size>4096: continue
                    path=Path(json.loads(entry.read_text())['root'])/'installation.json'
                    if path.is_absolute(): paths.append(path)
                except (OSError,ValueError,KeyError,TypeError,AttributeError): pass
        values=[]
        for path in set(paths):
            try:
                if path.resolve()==self.path.resolve() or path.stat().st_size>65536: continue
                value=json.loads(path.read_text())
                if value.get('schema')==1 and Path(value['root']).resolve()==path.parent.resolve() and isinstance(value.get('servers'),dict):values.append(value)
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
        return values

    def reserved_ports(self):
        ports={8790}  # Legacy efantas-ops default remains reserved while stopped.
        for receipt in self.other_receipts():
            ports.update(v['port'] for v in receipt['servers'].values() if isinstance(v,dict) and type(v.get('port')) is int)
        unit=self.unit_dir/'efantas-ops.service'
        if unit.is_file():
            ports.update(int(v) for v in re.findall(r'--port["\']?[=\s]+["\']?(\d{1,5})',unit.read_text()))
        return ports

    def check_local(self):
        if not re.fullmatch(r'[A-Za-z0-9_./-]+',str(self.root)):
            raise ValueError(self.text('For local analysis, use an installation path with letters, numbers, underscores or hyphens and no spaces.'))
        for receipt in self.other_receipts():
            if (receipt['servers'].get('local') or {}).get('status') in ('installed','installing'):
                raise ValueError(self.text('Another installation has a local analysis server. Use that connection or move the existing server first.'))
        unit=self.unit_dir/'efantas-ops.service'
        if unit.is_file() and re.search(r'--jetson["\']?[=\s]+["\']?local(?:["\']|\s|$)',unit.read_text()):
            raise ValueError(self.text('An efantas-ops local analysis server already exists. Move it before creating another local environment.'))

    def runtime_status(self,port):
        import urllib.request
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        for _ in range(3):
            try:
                with opener.open('http://127.0.0.1:'+str(port)+'/api/runtime',timeout=2) as response:
                    data=json.loads(response.read(128*1024))
                status=(data.get('runtime') or {}).get('status')
                if status in ('online','sample'):return status
            except (OSError,ValueError,AttributeError):pass
            time.sleep(.5)
        return 'unconfirmed'

    def choose_port(self, requested=0):
        # No fuser/kill: test the same all-interface bind the existing backend uses.
        reserved=self.reserved_ports()
        used = {v.get('port') for v in self.data['servers'].values() if isinstance(v,dict)}
        for port in ([requested] if requested else range(8790, 8890)):
            if port in reserved or (not requested and port in used): continue
            try:
                with socket.socket() as sock: sock.bind(('0.0.0.0',port))
                return port
            except OSError: pass
        raise ValueError(self.text('No available port was found. Specify another port.'))

    def install_server(self, mode, *, remote='', pc_ip='', port=0):
        component = self.component(mode)
        if mode=='local':self.check_local()
        existing = self.data['servers'].get(mode,{})
        if existing.get('status') == 'installed':
            if not self.owned(mode): raise ValueError(self.text('The saved server service was not found. Check the installation record.'))
            if mode == 'sample':
                expected_registry = 'Environment=' + quote('EFANTAS_EXTRA_MODELS=' + str(component/'data/models/extra_detectors.json'))
                unit_text = (self.unit_dir/self.unit_name(mode)).read_text()
                registry_lines = [line for line in unit_text.splitlines()
                                  if 'EFANTAS_EXTRA_MODELS' in line and not line.lstrip().startswith('#')]
                if registry_lines != [expected_registry]:
                    # Reusing/restarting an old unit could inherit the real
                    # registry. Do not silently restart a possibly active job.
                    raise ValueError(self.text("The sample server needs a separate model registry. Finish any sample analysis, then remove and add this installation's sample server component again. Stored data will be kept."))
            if mode=='remote' and existing.get('remote') and existing['remote']!=remote:
                raise ValueError(self.text('Another external device is already registered. Use the saved connection or check advanced settings.'))
            unit=self.unit_name(mode)
            active=self.run(['systemctl','--user','is-active','--quiet',unit],check=False,capture_output=True)
            if active.returncode:
                self.progress(3,'Starting the saved analysis environment')
                self.command(['systemctl','--user','start',unit])
                if not self.wait_ready(unit,existing['port']):
                    self.command(['systemctl','--user','stop',unit])
                    raise ValueError(self.text('The server could not start at the saved address. Check whether the port is in use.'))
            self.progress(4,'Using the saved connection: http://127.0.0.1:'+str(existing['port'])); return
        if self.owned(mode):
            self.command(['systemctl','--user','disable','--now',self.unit_name(mode)])
            (self.unit_dir/self.unit_name(mode)).unlink()
            self.command(['systemctl','--user','daemon-reload'])
        if mode == 'remote' and not re.fullmatch(r'[A-Za-z0-9_.-]+@[A-Za-z0-9][A-Za-z0-9.-]*',remote):
            raise ValueError(self.text('Enter the external device as username@address.'))
        if mode=='remote' and not pc_ip:
            try: pc_ip=route_address(remote.split('@',1)[1])
            except OSError: raise ValueError(self.text('The PC address for the external device could not be found. Check the network or specify --pc-ip.'))
        component.mkdir(parents=True, exist_ok=True)
        repo = component/'Project_Efantas'; venv=component/'venv'
        shared=mode in ('remote','sample') and self.data.get('common',{}).get('status')=='installed' and (self.root/'common/venv/bin/python').is_file()
        if shared: venv=self.root/'common/venv'
        if not repo.exists(): shutil.copytree(self.root/'Project_Efantas', repo)
        selected = self.choose_port(port)
        self.data['servers'][mode]={'status':'installing','port':selected,'unit':self.unit_name(mode)}; self.save()
        # The server's own language (records, logs): the one shown here. In the unit it outranks anything the service manager's
        # environment holds (i18n._default_language reads EFANTAS_LANG first); install_pc.sh's steps speak it too.
        environment={'EFANTAS_HOME':str(component/'data'), 'EFANTAS_LANG':self.language}
        if mode == 'sample':
            # Never inherit a production model registry from the user's shell or
            # service manager. Sample registration/removal owns this directory.
            environment['EFANTAS_EXTRA_MODELS'] = str(component/'data/models/extra_detectors.json')
        # This is the runner path on the ANALYSIS device. A PC component path
        # must never be sent over SSH to an embedded device.
        if mode == 'local':
            environment.update(EFANTAS_DEVICE='pc-local', EFANTAS_RUNTIME_DIR=str(component/'runtime'))
        env=dict(os.environ)
        # A developer shell's target must not leak into the installed component.
        for key in ('EFANTAS_DEVICE','EFANTAS_JETSON','EFANTAS_RUNTIME_DIR','EFANTAS_INPUT_DIRS','EFANTAS_REMOTE_DIR'): env.pop(key,None)
        env.update(environment)
        env['EFANTAS_SAY_LANG']=self.language   # install_pc.sh writes its log in the language shown here
        args=['bash',str(repo/'deploy/install_pc.sh'),'--skip-service','--venv',str(venv),'--port',str(selected)]
        args += ['--local'] if mode=='local' else ['--no-edge'] if mode=='sample' else ['--jetson',remote]
        try:
            # Kept in the data root too, for the tools and MCP of this component (they read it when no EFANTAS_LANG is set). install_pc.sh
            # writes the same file, but a component that shares the common tools does not run it.
            atomic(component/'data'/'server_language.json', {'language': self.language})
            if not shared:
                self.progress(2,'Preparing analysis on this PC' if mode=='local' else 'Preparing connection tools')
                self.command(args, env=env)
            self.progress(3,'Choosing an address and starting the server')
            # Recheck after dependency downloads. Do not touch whoever took the port.
            try: selected=self.choose_port(selected)
            except ValueError:
                if port: raise
                selected=self.choose_port()
            self.data['servers'][mode]['port']=selected;self.save()
            exec_args=[str(venv/'bin/python'),'-u','deploy/ops_web/server.py','--port',str(selected)]
            exec_args += ['--jetson','local','--pc-ip','127.0.0.1'] if mode=='local' else ['--no-edge','--pc-ip','127.0.0.1'] if mode=='sample' else ['--jetson',remote]+(['--pc-ip',pc_ip] if pc_ip else [])
            unit=self.unit_dir/self.unit_name(mode);self.unit_dir.mkdir(parents=True,exist_ok=True)
            environment.update(PYTHONUNBUFFERED='1', PATH=str(venv/'bin')+':/usr/local/bin:/usr/bin:/bin')
            content='# Efantas owner: '+str(component)+'\n[Unit]\nDescription=Efantas '+mode+' server\nAfter=network-online.target\n[Service]\nWorkingDirectory='+str(repo).replace('%','%%')+'\n'
            content+=''.join('Environment='+quote(k+'='+v)+'\n' for k,v in environment.items())
            content+='UnsetEnvironment=EFANTAS_INPUT_DIRS EFANTAS_JETSON EFANTAS_REMOTE_DIR\n'
            if mode != 'local': content+='UnsetEnvironment=EFANTAS_RUNTIME_DIR EFANTAS_DEVICE\n'
            content+='ExecStart=:'+ ' '.join(quote(v) for v in exec_args)+'\nKillMode=process\nRestart=always\nRestartSec=5\nTimeoutStopSec=20\n[Install]\nWantedBy=default.target\n'
            unit.write_text(content);unit.chmod(0o600)
            self.command(['systemctl','--user','daemon-reload'])
            self.command(['systemctl','--user','enable','--now',unit.name])
            if not self.wait_ready(unit.name,selected):
                self.command(['systemctl','--user','disable','--now',unit.name])
                raise ValueError(self.text("The server did not start on the selected port. Only this installation's service was stopped. Check its service log."))
            profile={'name':KO_MODE_NAMES[mode],'method':'local','device':'desktop' if mode=='local' else 'embedded',
                     'wording':'simple','origin':'http://127.0.0.1:'+str(selected),'usage':'run',
                     'work_target':'local' if mode=='local' else 'remote'}
            self.data['servers'][mode].update(status='installed',port=selected,connection=profile,remote=remote,shared=shared)
            observed=self.runtime_status(selected)
            self.data['servers'][mode]['runtime_status']=observed
            self.save(); self.progress(4,('Device connection confirmed and saved in the app: ' if observed in ('online','sample') else 'Server address saved. The device has not responded yet. Check the connection and callback address in the app: ')+profile['origin'])
        except Exception:
            self.data['servers'][mode]['status']='failed'; self.save(); raise

    def wait_ready(self, unit, port):
        # Linux only: verify this service owns the listening socket, not another API.
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            result=self.run(['systemctl','--user','show',unit,'--property=MainPID','--value'],capture_output=True,text=True,check=True)
            pid=result.stdout.strip()
            if pid.isdigit() and int(pid)>0:
                try:
                    inodes=set()
                    for table in ('tcp','tcp6'):
                        for line in Path('/proc/net/'+table).read_text().splitlines()[1:]:
                            fields=line.split()
                            if fields[3]=='0A' and int(fields[1].rsplit(':',1)[1],16)==port:inodes.add('socket:['+fields[9]+']')
                    for fd in Path('/proc/'+pid+'/fd').iterdir():
                        if os.readlink(fd) in inodes:return True
                except OSError:pass
            time.sleep(.25)
        return False

    def removal_state(self, port):
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open('http://127.0.0.1:'+str(int(port))+'/api/home', timeout=4) as response:
            data=response.read(2*1024*1024+1)
            if response.status!=200 or len(data)>2*1024*1024: raise ValueError(self.text('Invalid status response'))
            return json.loads(data)

    def check_removal(self, mode):
        # A stopped service no longer means its runner has stopped. Keep the
        # runner's Python environment until the API confirms idle work.
        record=self.data['servers'][mode]
        if record.get('status')!='installed': return
        try:
            if not self.wait_ready(self.unit_name(mode),record['port']): raise ValueError()
            state=self.removal_state(record['port'])
            if not isinstance(state,dict) or 'search' not in state: raise ValueError()
            search=state['search']
            if search is not None and (not isinstance(search,dict) or search.get('status') not in ('stopped','ended')):
                raise ValueError()
            if not isinstance(state.get('job'),dict) or state['job'].get('running') is not False: raise ValueError()
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            raise ValueError(self.mode_name(mode)+self.text(': Could not confirm that the search stopped. Start the server, stop searches and deployment in the app, then try removal again. Stopping only the server does not stop a search.')) from None

    def remove(self, *, app=False, modes=(), common=False):
        for mode in modes:
            if mode not in self.data['servers']: raise ValueError(self.text('A server without an installation record cannot be removed.'))
            self.owned(mode)
            self.check_removal(mode)
            if (self.component(mode)/'venv').is_symlink(): raise ValueError(self.text('External Python environments are not removed.'))
        if app and (self.root/'app').is_symlink(): raise ValueError(self.text('External app folders are not removed.'))
        if app:
            for exe in Path('/proc').glob('[0-9]*/exe'):
                try:
                    if Path(os.readlink(exe)).is_relative_to(self.root/'app'):
                        raise ValueError(self.text('The app is running. Close it before removing it.'))
                except OSError: pass
        for mode in modes:
            component=self.component(mode);unit=self.unit_dir/self.unit_name(mode)
            if self.owned(mode):
                self.command(['systemctl','--user','disable','--now',unit.name])
                unit.unlink();self.command(['systemctl','--user','daemon-reload'])
            venv=component/'venv'
            if venv.is_symlink(): raise ValueError(self.text('External Python environments are not removed.'))
            if venv.exists(): shutil.rmtree(venv)
            self.data['servers'].pop(mode,None); self.save()
        if app:
            folder=self.root/'app'
            if folder.is_symlink(): raise ValueError(self.text('External app folders are not removed.'))
            if folder.exists(): shutil.rmtree(folder)
            # Only remove this release's launcher; a newer release may own the menu.
            for menu in (self.home/'.local/share/applications/efantas-desktop.desktop',self.root/'applications/efantas-desktop.desktop'):
                if menu.is_file() and ('X-Efantas-Install-ID='+hashlib.sha256(str(self.root).encode()).hexdigest()) in menu.read_text(): menu.unlink()
            self.data['app']=False; self.save()
        if common and not self.data['servers']:
            folder=self.root/'common/venv'
            if folder.is_symlink(): raise ValueError(self.text('External shared environments are not removed.'))
            if folder.exists():shutil.rmtree(folder)
            self.data.pop('common',None);self.save()
        if not self.data.get('app') and not self.data['servers'] and not self.data.get('common'):
            for menu in (self.home/'.local/share/applications/efantas-uninstall.desktop',self.root/'applications/efantas-uninstall.desktop'):
                if menu.is_file() and ('X-Efantas-Install-ID='+hashlib.sha256(str(self.root).encode()).hexdigest()) in menu.read_text(): menu.unlink()
        print(self.text('The selected components were removed. Settings, models, videos, events, API keys and server source were kept.'))
        if app and self.data['servers']: print(self.text('Removing the app may leave server analysis running. Stop the search from a connected app.'))


def build_parser(language):
    parser=argparse.ArgumentParser(description=installer_text('Manage Efantas installation components. Add servers to the same app or remove selected components.', language))
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--install',choices=['app','integrated',*MODES])
    parser.add_argument('--json-progress',action='store_true')
    parser.add_argument('--language',choices=('ko','en'),help='First-run app language; existing app preferences are kept')
    parser.add_argument('--remote',default='');parser.add_argument('--pc-ip',default='')
    parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--remove',choices=['app','servers','all',*MODES])
    parser.add_argument('--yes',action='store_true');parser.add_argument('--custom',action='store_true')
    return parser


def main():
    if sys.argv[1:2] == ['--print-language']:   # the archive's install.sh asks which language its own lines use
        print(argument_language(sys.argv[2:])); return 0
    language = argument_language(sys.argv[1:])
    parser=build_parser(language)
    args=parser.parse_args()
    if not 0<=args.port<=65535: parser.error(installer_text('Use a port from 1 to 65535, or 0 for automatic selection.', language))
    # The explicit choice is the caller's language for everything Manager says, construction errors included.
    if args.language is not None: os.environ['EFANTAS_INSTALLER_LANGUAGE'] = args.language
    try:
        manager=Manager(args.root)
    except (ValueError,OSError,RuntimeError) as exc:   # a moved release, a foreign or broken receipt (RecursionError), a symlink loop: a message, not a traceback
        message=installer_text('Setup could not be completed: ', language)+str(exc)
        if args.json_progress: print(json.dumps({'error':True,'step':0,'message':message},ensure_ascii=False),flush=True)
        else: print(message,file=sys.stderr)
        return 1
    manager.json_progress=args.json_progress
    if args.language is not None: manager.language = args.language
    try:
        with manager.lock():
            if not args.install and not args.remove:
                print(manager.text('Closing the app or stopping the server does not stop a search. Stop the search and deployment in the app before removal.'))
                print(manager.text("1) Remove app  2) Remove this installation's servers  3) Remove both  0) Cancel"))
                args.remove={'1':'app','2':'servers','3':'all'}.get(input(manager.text('Choose: ')).strip())
                if not args.remove:return 0
            if args.install:
                manager.progress(1,'Preparing the app')
                manager.app(args.custom)
                if args.language is not None: manager.seed_language(args.language)
                if args.install=='integrated':
                    manager.prepare();manager.progress(4,'Installation complete. Choose your device in the app.')
                elif args.install!='app': manager.install_server(args.install,remote=args.remote,pc_ip=args.pc_ip,port=args.port)
                else: manager.progress(4,'The app is ready.')
            elif args.remove:
                modes=list(manager.data['servers']) if args.remove in ('servers','all') else [args.remove] if args.remove in MODES else []
                if args.remove in ('app','all'): print(manager.text('App to remove: '+str(manager.root/'app')))
                for mode in modes:
                    port=str(manager.data['servers'].get(mode,{}).get('port',manager.text('unknown')))
                    print(manager.text('Server to remove: ')+manager.mode_name(mode)+manager.text(' (port ')+port+')')
                print(manager.text("Personal settings, models, videos, events and API keys are kept. Other installations' servers are unchanged."))
                confirmation='REMOVE' if manager.language == 'en' else _installer_locale.text('p5.packaging.manager.legacy.b562ef25c3b020')
                prompt=manager.text('Type REMOVE to remove: ')
                if not args.yes and input(prompt).strip()!=confirmation: return 0
                manager.remove(app=args.remove in ('app','all'),modes=modes,common=args.remove in ('servers','all'))
    except (ValueError,OSError,subprocess.SubprocessError) as exc:
        message=manager.text('Setup could not be completed: ')+manager.text(str(exc))
        if args.json_progress: print(json.dumps({'error':True,'step':0,'message':message},ensure_ascii=False),flush=True)
        else: print(message,file=sys.stderr)
        return 1
    return 0


if __name__=='__main__': raise SystemExit(main())
