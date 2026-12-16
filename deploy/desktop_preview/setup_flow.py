"""In-app setup. Discovery reads health; device setup only follows an explicit click."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys

from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _Path
_inline_spec = _spec_from_file_location('efantas_inline_ui', _Path(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec)
_inline_spec.loader.exec_module(_inline)

from PySide6.QtCore import QObject, Signal, Slot, QProcess, QProcessEnvironment, QTimer


def load(name):
    spec=importlib.util.spec_from_file_location('setup_'+name,Path(__file__).with_name(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


class SetupFlow(QObject):
    stateChanged=Signal(str)
    connectRequested=Signal(dict)

    def __init__(self, directory, parent=None):
        super().__init__(parent)
        self._locale=load('app_locale')
        self._message_key='';self._message_values={};self._message_fallback='';self._message=''
        self.directory=Path(directory);self.profiles=load('connection_profiles')
        self.installation=load('installation');self.transport=load('connection_transport')
        self.target='';self.phase='idle';self.set_message('choose_device', 'Choose a device to use.')
        self.rows=[];self.probes=[];self.epoch=0;self.closed=False;self.process=None
        self.progress=0;self.buffer=b'';self.install_root=None;self.auto_connect=False;self.failure_message=''
        self.store=self.profiles.ProfileStore(self.directory)

        self.lan_client=load('lan_discovery').LanDiscovery(self.transport.ssh_environment,self)
        # Lambdas, not bound methods: a plain method wired here becomes a meta-object method the page can call. The page
        # could then report a forged SSH check (lan_verified) or crash the app with a wrong argument type (lan_found).
        self.lan_client.found.connect(lambda rows, message: self.lan_found(rows, message))
        self.lan_client.verified.connect(lambda ok, fingerprint, message: self.lan_verified(ok, fingerprint, message))
        self.lan={'phase':'idle','rows':[],'message':''};self.lan_origin='';self.lan_choice=None;self.expected_remote=''

    def _ui(self, key, fallback, values=None):
        return self._locale.text('connection.native.setup.' + key, values, fallback=fallback)

    @property
    def message(self):
        if self._message_key:
            return self._locale.text(self._message_key, self._message_values, fallback=self._message_fallback)
        return self._message

    @message.setter
    def message(self, value):
        # Installer/probe messages are opaque. Clear any previous app message key.
        self._message=str(value);self._message_key='';self._message_values={};self._message_fallback=''

    def set_message(self, key, fallback, values=None):
        self._message_key='connection.native.setup.' + key
        self._message_values=dict(values or {});self._message_fallback=fallback

    def set_lan_message(self, key, fallback, values=None):
        self.lan.update(message=self._ui(key, fallback, values),
            message_key='connection.native.setup.' + key, message_values=dict(values or {}))

    def set_lan_raw(self, value):
        self.lan['message']=value
        self.lan.pop('message_key',None);self.lan.pop('message_values',None)

    def set_blocked_message(self, reason, *, lan=False):
        # The transport-lost notice belongs to this app; parent notices stay opaque.
        if getattr(self, '_blocked_app_owned', False):
            setter=self.set_lan_message if lan else self.set_message
            setter('connection_lost', 'Connection lost. Reconnect to the same server in advanced settings.')
        elif lan:self.set_lan_raw(reason)
        else:self.message=reason

    @Slot()
    def scanLan(self):
        if self.closed or self.phase in ('scanning','installing','connecting') or self.lan['phase'] in ('scanning','verifying'):return
        reason=self.blocked()
        if reason:self.set_blocked_message(reason,lan=True);self.refresh();return
        installed=self.installed_discovery()
        if not self.lan_origin and not installed:
            self.set_lan_message('discovery_missing', 'The device discovery tool is unavailable. Run the integrated installer or start the Efantas server on this PC, then search again.');self.refresh();return
        self.lan={'phase':'scanning','rows':[],'message':''};self.set_lan_message('lan_scanning', 'Finding devices on the same network…');self.refresh()
        if self.lan_origin:self.lan_client.scan(self.lan_origin)
        else:self.lan_client.scan_installed(*installed)

    def installed_discovery(self):
        install=self.available_install()
        if not install:return None
        root=Path(install['root']).resolve()
        script=root/'Project_Efantas/deploy/pc_tools/efantas_discover.py'
        if not script.is_file() or not script.resolve().is_relative_to(root):return None
        choices=[]
        if install.get('common',{}).get('status')=='installed':choices.append(root/'common/venv/bin/python')
        for mode in ('local','remote','sample'):
            if install.get('servers',{}).get(mode,{}).get('status')=='installed':choices.append(root/'components'/mode/'venv/bin/python')
        return next(((python,script) for python in choices if python.is_file()),None)

    def lan_found(self, rows, message):
        if self.closed:return
        self.lan={'phase':'ready','rows':rows,'message':message};self.refresh()

    @Slot(str,str)
    def useLan(self, identity, user):
        if self.closed or self.phase in ('scanning','installing','connecting') or self.lan['phase'] in ('scanning','verifying'):return
        row=next((r for r in self.lan['rows'] if r['id']==identity and r['supported']),None)
        if not row:return
        reason=self.blocked()
        if reason:self.set_blocked_message(reason,lan=True);self.refresh();return
        self.lan_choice=(dict(row),user.strip())
        self.lan['phase']='verifying';self.set_lan_message('lan_verifying', 'Checking the SSH key and device identity…');self.refresh()
        self.lan_client.verify(row,user.strip())

    def lan_verified(self, ok, fingerprint, message):
        if self.closed:return
        self.lan['phase']='ready';self.set_lan_raw(message+(self._ui('fingerprint_prefix', ' Key fingerprint: ')+fingerprint if fingerprint else ''));self.refresh()
        if not ok or not self.lan_choice:return
        row,user=self.lan_choice;self.lan_choice=None
        from PySide6.QtWidgets import QMessageBox
        from PySide6.QtCore import Qt
        dialog=QMessageBox(self.parent())
        dialog.setWindowTitle(self._ui('confirm_title', 'Confirm the device'));dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(self._ui('confirm_question', 'Use this device for analysis?'))
        dialog.setInformativeText(row['name']+'\n'+user+'@'+row['host']+self._ui('key_prefix', '\nSSH key: ')+fingerprint+self._ui('device_id_prefix', '\nDevice ID: ')+row['device_id']+self._ui('confirm_detail', '\nThe saved SSH key and advertised device ID match. Confirming prepares a device connection server on this PC.'))
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No)
        dialog.button(QMessageBox.StandardButton.Yes).setText(self._ui('confirm_yes', 'Use this device'))
        dialog.button(QMessageBox.StandardButton.No).setText(self._ui('confirm_no', 'Cancel'))
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        if _inline.exec_dialog(dialog, self.parent())==QMessageBox.StandardButton.Yes:
            self.expected_remote=user+'@'+row['host'];self.prepare('remote',self.expected_remote)

    def available_install(self):
        values=self.installation.receipts()
        return next((r for r in values if r.get('setup_version')==1 and
                     (Path(r['root'])/'install_manager.py').is_file()),None)

    def blocked(self):
        parent=self.parent()
        self._blocked_app_owned=bool(parent and getattr(parent,'transport_failed',False))
        if self._blocked_app_owned:return self._ui('connection_lost', 'Connection lost. Reconnect to the same server in advanced settings.')
        return getattr(parent,'connection_blocker',lambda:'')() if parent else ''

    @Slot()
    def refresh(self):
        ready=self.available_install()
        self.stateChanged.emit(json.dumps({'target':self.target,'phase':self.phase,'message':self.message,
            'message_key':self._message_key,'message_values':self._message_values,
            'lan':self.lan,'lan_available':bool(self.lan_origin),
            'rows':[{k:v for k,v in row.items() if k!='profile'} for row in self.rows],
            'can_prepare':bool(ready),'common_ready':bool(ready and ready.get('common',{}).get('status')=='installed'),
            'reconnect_available':bool(self.current_connection()),
            'step':self.progress,'busy':self.phase in ('scanning','connecting','installing')},ensure_ascii=False))

    def current_connection(self):
        """The window's own connection when this flow may reconnect it with analysis permissions (reconnectCurrent): a
        plain connection to a server on this PC. The window decides; SSH tunnels, forwarded ports, practice and restored
        sessions and a window without a server give None, and connection options are the way to change those."""
        parent=self.parent()
        profile=getattr(parent,'permission_reconnect_profile',lambda:None)() if parent else None
        return profile if isinstance(profile,dict) and profile.get('origin') else None

    def cancel_reads(self):
        self.epoch+=1
        self.lan_client.cancel()
        self.lan_choice=None
        if self.lan['phase'] in ('scanning','verifying'):self.lan['phase']='idle'
        for probe in self.probes:
            try: probe.finished.disconnect()
            except (RuntimeError,TypeError): pass
            probe.cancel();probe.deleteLater()
        self.probes=[]

    @Slot(str)
    def begin(self, target):
        if self.phase in ('installing','connecting'):return
        self.expected_remote=''
        self.auto_connect=True
        self.discover(target)

    @Slot(str)
    def discover(self, target):
        if self.closed or self.phase in ('installing','connecting') or target not in ('local','remote'):return
        reason=self.blocked()
        if reason:self.set_blocked_message(reason);self.refresh();return
        self.cancel_reads();epoch=self.epoch;self.target=target;self.rows=[]
        self.lan_origin='';self.lan={'phase':'idle','rows':[],'message':''}
        self.phase='scanning';self.set_message('scanning', 'Finding available devices…');self.refresh()
        self.store=self.profiles.ProfileStore(self.directory)
        candidates={r['origin']:r['name'] for r in self.installation.local_candidates()}
        for p in self.store.profiles:
            if p['method'] in ('local','forwarded'):candidates.setdefault(p['origin'],p['name'])
        for port in (8790,8791,8792,8797):candidates.setdefault('http://127.0.0.1:'+str(port),self._locale.text('c187.setup.saved_environment',fallback='Saved analysis environment'))
        candidates=dict(list(candidates.items())[:24]);pending=set(candidates)
        def receive(origin,ok,message,health):
            if self.closed or epoch!=self.epoch:return
            pending.discard(origin)
            profile=next((p for p in self.store.profiles if p.get('origin')==origin and p['method'] in ('local','forwarded')),
                {'name':candidates[origin], 'origin':origin,'method':'local','device':'desktop' if target=='local' else 'embedded','wording':'simple'})
            actual=load('connection_guide').analysis_target(health,profile['method']) if ok else 'unknown'
            if ok and profile['method']=='local' and origin.startswith('http://127.0.0.1:') and not self.lan_origin:self.lan_origin=origin
            if actual==target:
                host=str((health.get('device') or {}).get('host') or '')
                profile=self.profiles.normalize(dict(profile,work_target=target,usage='run',device='desktop' if target=='local' else 'embedded'))
                self.rows.append({'id':origin,'title':self._ui('this_pc', 'This PC') if target=='local' else host,
                    'title_key':'connection.native.setup.this_pc' if target=='local' else '', 'title_values':{},
                    'name':profile['name'],'address':origin,'profile':profile,
                    'remote':host,'previous':self.store.selected==self.profiles.identity(profile)})
            if not pending:
                self.rows.sort(key=lambda r:not r['previous'])
                self.phase='ready';self.set_message('found' if self.rows else 'not_ready', 'Devices found. Choose one to connect.' if self.rows else 'No connection is ready yet. Prepare an analysis environment below.')
                preferred=next((row for row in self.rows if row['previous']),self.rows[0] if len(self.rows)==1 else None)
                if self.expected_remote:
                    preferred=next((r for r in self.rows if r.get('remote')==self.expected_remote),None)
                if self.auto_connect and preferred:
                    self.auto_connect=False
                    QTimer.singleShot(0,lambda:self.connectDevice(preferred['id']) if epoch==self.epoch else None)
            self.refresh()
        for origin in candidates:
            probe=self.transport.HealthProbe(self);self.probes.append(probe)
            probe.finished.connect(lambda ok,msg,health,origin=origin:receive(origin,ok,msg,health));probe.start(origin)

    @Slot(str)
    def connectDevice(self, identity):
        if self.closed or self.phase in ('installing','connecting','scanning'):return
        row=next((r for r in self.rows if r['id']==identity),None)
        if row is None:return
        reason=self.blocked()
        if reason:self.set_blocked_message(reason);self.refresh();return
        self.cancel_reads();epoch=self.epoch;profile=dict(row['profile'])
        self.phase='connecting';self.set_message('connecting', 'Connecting to the device…');self.refresh()
        probe=self.transport.HealthProbe(self);self.probes.append(probe)
        def received(ok,message,health):
            if self.closed or epoch!=self.epoch:return
            actual=load('connection_guide').analysis_target(health,profile['method']) if ok else 'unknown'
            if not ok or actual!=self.target:
                self.phase='error';self.set_message('connection_changed', 'The device connection changed or did not respond. Search again.');self.refresh();return
            self._request(profile)
        probe.finished.connect(received);probe.start(profile['origin'])

    def _request(self, profile):
        """Save the checked connection as the selected one and ask the app to open it with the run permissions."""
        try:
            self.profiles.ProfileStore(self.directory).save(profile)
        except (OSError,ValueError):
            self.phase='error';self.set_message('save_failed', 'Could not save the connection. Check the app settings folder.');self.refresh();return
        self.set_message('connected', 'Connected. You can start an analysis.');self.refresh()
        self.connectRequested.emit({'api_url':profile['origin'],'connection_profile':profile,
            'allow_registration':True,'allow_configuration':True,'allow_model_deploy':True,
            'allow_search':True,'allow_stop':True,'allow_feedback':True,'setup_route':True})

    @Slot()
    def reconnectCurrent(self):
        """Device connection's fix for a missing analysis permission: connect again to the very server this window is on,
        with the run permissions. Only that address is checked; discovery and its preferred rows are not used, so a saved
        choice or another server on this PC is never picked instead."""
        if self.closed or self.phase in ('installing','connecting','scanning'):return
        current=self.current_connection()
        if not current:
            self.phase='error';self.set_message('reconnect_unavailable', 'This connection cannot be reconnected here. Choose permissions in connection options.');self.refresh();return
        reason=self.blocked()
        if reason:self.set_blocked_message(reason);self.refresh();return
        self.cancel_reads();epoch=self.epoch;origin=current['origin']
        self.phase='connecting';self.set_message('connecting', 'Connecting to the device…');self.refresh()
        probe=self.transport.HealthProbe(self);self.probes.append(probe)
        def received(ok,message,health):
            if self.closed or epoch!=self.epoch:return
            target=load('connection_guide').analysis_target(health,'local') if ok else 'unknown'
            if target not in ('local','remote'):
                self.phase='error';self.set_message('connection_changed', 'The device connection changed or did not respond. Search again.');self.refresh();return
            try:
                profile=self.profiles.normalize(dict(current,origin=origin,method='local',work_target=target,usage='run',
                    device='desktop' if target=='local' else 'embedded'))
            except (ValueError,TypeError):
                self.phase='error';self.set_message('connection_changed', 'The device connection changed or did not respond. Search again.');self.refresh();return
            self.target=target
            self._request(profile)
        probe.finished.connect(received);probe.start(origin)

    @Slot(str, str)
    def prepare(self, target, remote):
        if self.closed or self.phase in ('installing','connecting','scanning') or target not in ('local','remote'):return
        reason=self.blocked()
        if reason:self.set_blocked_message(reason);self.refresh();return
        install=self.available_install()
        if not install:
            self.phase='error';self.set_message('install_required', 'Run the integrated installer once. You can then prepare devices in the app.');self.refresh();return
        if target=='remote':
            import re
            if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}@[A-Za-z0-9][A-Za-z0-9.-]{0,251}',remote):
                self.phase='error';self.set_message('invalid_remote', 'Enter the device login name and address. For example: user@device.example');self.refresh();return
            existing=install['servers'].get('remote') or {}
            if existing.get('status')=='installed' and existing.get('remote')!=remote:
                self.phase='error';self.set_message('different_remote', 'Another external device is registered with this installation. Use its existing connection or advanced settings.');self.refresh();return
        python=shutil.which('python3')
        if not python:
            self.phase='error';self.set_message('python_missing', 'Could not find Python to prepare the analysis environment. Run the installer again.');self.refresh();return
        self.expected_remote=remote if target=='remote' else ''
        self.cancel_reads();self.target=target;self.install_root=install['root']
        self.phase='installing';self.set_message('preparing', 'Starting analysis environment setup…');self.progress=1;self.buffer=b'';self.failure_message='';self.refresh()
        process=QProcess(self);self.process=process
        env=QProcessEnvironment.systemEnvironment()
        for name in ('PYTHONHOME','PYTHONPATH','LD_LIBRARY_PATH','QT_PLUGIN_PATH'):
            env.remove(name)
        env.insert('PYTHONUNBUFFERED','1')
        # Progress lines follow the app language. --language is not passed: it would rewrite the first-run marker.
        env.insert('EFANTAS_INSTALLER_LANGUAGE',self._locale.language());process.setProcessEnvironment(env)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        # Lambdas, not bound methods: wiring a published object's plain method after the page has subscribed gives it a new
        # meta-object method, and the page then stops getting its stateChanged (the connections page stayed on "installing").
        process.readyReadStandardOutput.connect(lambda: self.read_progress())
        process.finished.connect(lambda code, _status: self.prepared(code))
        process.errorOccurred.connect(lambda _e:self.process_error(process))
        args=[str(Path(install['root'])/'install_manager.py'),'--root',install['root'],'--install',target,'--json-progress']
        if target=='remote':args+=['--remote',remote]
        process.start(python,args)

    def read_progress(self):
        if self.closed or not self.process:return
        self.buffer+=bytes(self.process.readAllStandardOutput())
        lines=self.buffer.split(b'\n');self.buffer=lines.pop()[-8192:]
        for line in lines:
            try:
                value=json.loads(line)
                if isinstance(value,dict) and isinstance(value.get('message'),str):
                    self.message=value['message'][:500];self.progress=max(0,min(4,int(value.get('step',0))))
                    if value.get('error'):self.failure_message=self.message
            except (ValueError,TypeError):pass
        self.refresh()

    def process_error(self, process):
        if self.process is process and process.state()==QProcess.ProcessState.NotRunning:
            self.prepared(1)

    def prepared(self, code, *_):
        if self.closed or not self.process:return
        self.read_progress();process,self.process=self.process,None;process.deleteLater()
        self.phase='ready' if code==0 else 'error'
        if code==0:
            self.auto_connect=True;self.discover(self.target)
        else:
            if self.failure_message:self.message=self.failure_message
            else:self.set_message('prepare_failed', 'Could not finish analysis setup. Check the logs folder in the installation directory, then try again.')
            self.refresh()

    def close(self):
        self.closed=True;self.cancel_reads()
        process,self.process=self.process,None
        if not process:return
        # The installer handlers are lambdas, which outlive this object. Cut them before the process stops.
        for signal in (process.readyReadStandardOutput,process.finished,process.errorOccurred):
            signal.disconnect()
        # Workspace/exit is blocked while this installer owns its subprocess.
        if process.state()!=QProcess.ProcessState.NotRunning:
            process.terminate();process.waitForFinished(1500)
