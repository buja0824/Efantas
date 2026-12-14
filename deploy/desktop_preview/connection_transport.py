"""App-owned OpenSSH local forwarding and GET-only Efantas identification."""
from __future__ import annotations
import json
import os
import shutil
import socket
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from PySide6.QtCore import QCoreApplication,QObject,QProcess,QProcessEnvironment,QTimer,QUrl,Signal
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkProxy,QNetworkRequest,QNetworkReply


_locale_spec = spec_from_file_location('efantas_transport_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec); _locale_spec.loader.exec_module(_locale)


def _ui(key, fallback):
    return _locale.text('connection.native.dialog.' + key, fallback=fallback)


def ssh_environment():
    # System ssh must not inherit PyInstaller's bundled OpenSSL/library paths,
    # provider keys, or askpass helpers. Keep only OS identity and key-agent access.
    source = QProcessEnvironment.systemEnvironment()
    result = QProcessEnvironment()
    for name in ('PATH','HOME','USERPROFILE','SYSTEMROOT','WINDIR','TMP','TEMP','SSH_AUTH_SOCK','SSH_AGENT_PID'):
        if source.contains(name):
            result.insert(name,source.value(name))
    result.insert('LC_ALL','C')
    return result


def ssh_arguments(profile, local_port):
    args=['-F',os.devnull,'-N','-T','-v','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
          '-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=10',
          '-o','ServerAliveCountMax=2','-o','ForwardAgent=no','-o','ForwardX11=no',
          '-o','PermitLocalCommand=no','-o','ControlMaster=no','-o','ControlPath=none',
          '-o','ProxyCommand=none','-o','ProxyJump=none','-o','PasswordAuthentication=no',
          '-o','KbdInteractiveAuthentication=no','-o','ForkAfterAuthentication=no',
          '-p',str(profile['ssh_port']),'-l',profile['ssh_user'],
          '-L',f"127.0.0.1:{local_port}:127.0.0.1:{profile['api_port']}"]
    if profile.get('ssh_key'):
        args += ['-o','IdentitiesOnly=yes','-i',profile['ssh_key']]
    return args+[profile['ssh_host']]


def error_text(stderr):
    text=stderr.lower()
    if 'host key verification failed' in text or 'remote host identification has changed' in text:
        return _ui('ssh_identity_failed', 'Could not verify the server identity. Verify and register its host key using SSH in a terminal, then reconnect.')
    if 'permission denied' in text or 'no more authentication methods' in text:
        return _ui('ssh_auth_failed', 'SSH login was rejected. Check the user name and key, or add the key to ssh-agent first. The app does not store passwords.')
    if 'address already in use' in text or 'cannot listen to port' in text:
        return _ui('ssh_port_failed', 'The connection port on this PC is already in use. Reconnect to choose a new port.')
    if 'connection refused' in text:
        return _ui('ssh_refused', 'The SSH connection was refused. Check the SSH service and port on the server device.')
    return _ui('ssh_failed', 'The SSH connection was interrupted or could not be completed. Check the device address, network or VPN, and SSH key.')


class HealthProbe(QObject):
    finished=Signal(bool, str, object)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.network=QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.reply=None
        self.epoch=0

    def start(self,origin):
        self.cancel();self.epoch+=1;epoch=self.epoch
        request=QNetworkRequest(QUrl(origin+'/api/health'))
        request.setRawHeader(b'Accept-Language',_locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(6000)
        reply=self.network.get(request);self.reply=reply;buffer=bytearray()
        def consume():
            if reply.isOpen():buffer.extend(bytes(reply.readAll()))
            if len(buffer)>256*1024:reply.abort()
        reply.readyRead.connect(consume)
        def done():
            consume()
            if epoch != self.epoch:
                reply.deleteLater();return
            self.reply=None
            try:
                if reply.error()!=QNetworkReply.NetworkError.NoError or reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)!=200 or len(buffer)>256*1024:
                    raise ValueError()
                value=json.loads(buffer)
                if not isinstance(value,dict) or value.get('service')!='efantas-ops-web' or value.get('ok') is not True:
                    raise ValueError()
                self.finished.emit(True,_ui('probe_ok', 'The Efantas server replied. Check the actual device execution state separately.'),value)
            except (ValueError,TypeError):
                self.finished.emit(False,_ui('probe_failed', 'Could not get an Efantas server response. Check the server process, address, port and SSH connection.'),{})
            reply.deleteLater()
        reply.finished.connect(done)

    def cancel(self):
        self.epoch+=1
        if self.reply:
            reply,self.reply=self.reply,None
            reply.abort()


class SshTunnel(QObject):
    changed=Signal(str,str)
    ready=Signal(str)

    def __init__(self,profile,parent=None):
        super().__init__(parent)
        self.profile=profile
        self.process=QProcess(self)
        self.process.setInputChannelMode(QProcess.InputChannelMode.ManagedInputChannel)
        self.process.setStandardInputFile(QProcess.nullDevice())
        self.process.readyReadStandardError.connect(self._read)
        self.process.errorOccurred.connect(self._process_error)
        self.process.finished.connect(self._ended)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self._timeout)
        self.state='idle';self.message='';self.output='';self.origin=None;self.local_port=None
        self.closed=False
        if QCoreApplication.instance():
            QCoreApplication.instance().aboutToQuit.connect(self.close)

    def start(self):
        if self.state!='idle' or self.closed:return
        executable=shutil.which('ssh')
        if not executable:
            self._set('failed',_ui('ssh_client_missing', "Could not find the OpenSSH client. Install your operating system's SSH client, then reconnect."));return
        if self.profile.get('ssh_key') and not Path(self.profile['ssh_key']).is_file():
            self._set('failed',_ui('ssh_key_missing', 'The selected private key file is missing. Choose its file again in connection settings.'));return
        try:
            with socket.socket() as candidate:
                candidate.bind(('127.0.0.1',0));self.local_port=candidate.getsockname()[1]
        except OSError:
            self._set('failed',_ui('ssh_bind_failed', 'Could not open an SSH forwarding port on this PC. Check the network and reconnect.'));return
        self.origin=f'http://127.0.0.1:{self.local_port}'
        self._set('connecting',_ui('ssh_connecting', 'Connecting to the server through SSH…'))
        self.timer.start(16000)
        self.process.setProcessEnvironment(ssh_environment())
        self.process.start(executable,ssh_arguments(self.profile,self.local_port))

    def _set(self,state,message):
        self.state,self.message=state,message;self.changed.emit(state,message)

    def _read(self):
        self.output=(self.output+bytes(self.process.readAllStandardError()).decode('utf-8',errors='replace'))[-65536:]
        marker=f'Local forwarding listening on 127.0.0.1 port {self.local_port}.'
        if not self.closed and self.state=='connecting' and marker in self.output:
            self.timer.stop();self._set('ready',_ui('ssh_ready', 'SSH tunnel connected. Checking the server response.'));self.ready.emit(self.origin)

    def _process_error(self,error):
        if not self.closed and error==QProcess.ProcessError.FailedToStart:
            self.timer.stop();self._set('failed',_ui('ssh_start_failed', 'Could not start the SSH program. Check the OpenSSH installation.'))

    def _ended(self,*_):
        self.timer.stop()
        if not self.closed:
            self.output = (self.output + bytes(self.process.readAllStandardError()).decode('utf-8',errors='replace'))[-65536:]
            # Native labels and the device page receive only stable guidance.
            # The dialog may show a bounded excerpt on an intentional hover.
            self._set('failed', error_text(self.output))

    def _timeout(self):
        if self.closed:return
        self._set('failed',_ui('ssh_timeout', 'The SSH connection timed out. Check the device address, SSH service and network.'))
        self.process.kill()

    def close(self):
        if self.closed:return
        self.closed=True;self.timer.stop()
        if self.process.state()!=QProcess.ProcessState.NotRunning:
            self.process.terminate()
            if not self.process.waitForFinished(250):
                self.process.kill();self.process.waitForFinished(250)
        self._set('closed',_ui('ssh_closed', "The app's SSH tunnel is closed. Server operations may continue."))
