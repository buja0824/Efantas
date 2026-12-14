"""Untrusted LAN hints, followed by an explicit, key-only SSH identity read.

No connection, installation, host-key registration, or firewall change follows
an advertisement. The setup owner asks for confirmation after verification.
"""
import ipaddress
import json
import re
import shutil
from urllib.parse import urlsplit
from PySide6.QtCore import QObject, QProcess, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest, QNetworkReply


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_lan_discovery_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def devices(value):
    if not isinstance(value, dict) or str(value.get('service','')).rstrip('.') != '_efantas._tcp.local':
        raise ValueError(_copy('p2.native.shell.lan_discovery.unexpected_discovery_response_format_e5f15d', 'Unexpected discovery response format.'))
    if not isinstance(value.get('devices'), list): raise ValueError(_copy('p2.native.shell.lan_discovery.the_device_list_is_missing_c6622f', 'The device list is missing.'))
    rows=[];seen=set()
    for item in value['devices'][:64]:
        if not isinstance(item,dict) or item.get('contract_ok') is not True or item.get('role')!='device': continue
        txt=item.get('txt'); conn=item.get('connect')
        if not isinstance(txt,dict) or not isinstance(conn,dict) or conn.get('method')!='ssh': continue
        host=conn.get('host'); uid=txt.get('id'); port=conn.get('port')
        try: ip=ipaddress.ip_address(host)
        except (ValueError,TypeError): continue
        # Current remote installer accepts IPv4 and port 22. Do not silently
        # replace a custom SSH port or interpret api_port=0 as an API endpoint.
        if ip.version!=4 or not ip.is_private or ip.is_loopback or ip.is_unspecified or ip.is_multicast: continue
        if not isinstance(uid,str) or not re.fullmatch('[0-9a-f]{12}',uid): continue
        if type(port) is not int or not 1<=port<=65535: continue
        identity=f'{host}:{port}:{uid}'
        if identity in seen: continue
        seen.add(identity)
        rows.append({'id':identity,'host':host,'port':port,'device_id':uid,
            'name':str(txt.get('name') or txt.get('model') or host)[:100],
            'model':str(txt.get('model') or _copy('p2.native.shell.lan_discovery.device_type_unconfirmed_ee80c8', 'Device type unconfirmed'))[:100],
            'supported':port==22 and conn.get('runner_dir') in (None,'~/projects/Efantas/jetson_alpha'),'verified':False})
    return rows


def identity_arguments(host, user, port):
    import os
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}',user): raise ValueError(_copy('p2.native.shell.lan_discovery.check_the_device_login_name_8abbbf', 'Check the device login name.'))
    if ipaddress.ip_address(host).version!=4 or type(port) is not int or not 1<=port<=65535: raise ValueError(_copy('p2.native.shell.lan_discovery.check_the_device_address_228e00', 'Check the device address.'))
    return ['-F',os.devnull,'-T','-v','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
        '-o','ConnectTimeout=8','-o','PasswordAuthentication=no','-o','KbdInteractiveAuthentication=no',
        '-o','PreferredAuthentications=publickey','-o','ForwardAgent=no','-o','ForwardX11=no',
        '-o','ClearAllForwardings=yes','-o','PermitLocalCommand=no','-o','ProxyCommand=none',
        '-o','ProxyJump=none','-o','ControlMaster=no','-o','ControlPath=none',
        '-p',str(port),'-l',user,host,'sha256sum /etc/machine-id']


def identity_result(code, stdout, stderr, expected):
    fingerprints=re.findall(r'Server host key: [\w@.-]+ (SHA256:[A-Za-z0-9+/]+)',stderr)
    fingerprint=fingerprints[-1] if fingerprints else ''
    if code!=0:
        return False,fingerprint,_copy('p2.native.shell.lan_discovery.could_not_verify_the_device_identity_with_an_ssh_key_verif_e4869e', 'Could not verify the device identity with an SSH key. Verify and register the trusted device key in terminal SSH, confirm key login works, then try again.')
    digest=stdout.strip().split()[0] if stdout.strip() else ''
    if not re.fullmatch('[0-9a-f]{64}',digest) or digest[:12]!=expected:
        return False,fingerprint,_copy('p2.native.shell.lan_discovery.the_advertised_device_differs_from_the_device_verified_thr_22a84e', 'The advertised device differs from the device verified through SSH. Connection was not continued.')
    if not fingerprint: return False,'',_copy('p2.native.shell.lan_discovery.could_not_verify_the_ssh_key_fingerprint_connection_was_no_9344a3', 'Could not verify the SSH key fingerprint. Connection was not continued.')
    return True,fingerprint,_copy('p2.native.shell.lan_discovery.ssh_key_and_device_identity_verified_249196', 'SSH key and device identity verified.')


class LanDiscovery(QObject):
    found=Signal(object,str)
    verified=Signal(bool,str,str)

    def __init__(self, environment, parent=None):
        super().__init__(parent)
        self.environment=environment;self.network=QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.reply=None;self.process=None;self.epoch=0
        self.timer=QTimer(self);self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timeout)

    def scan(self, origin):
        self.cancel();epoch=self.epoch
        parts=urlsplit(origin)
        if parts.scheme!='http' or parts.hostname!='127.0.0.1' or parts.path or parts.query or parts.fragment or parts.username or not parts.port:
            self.found.emit([], _copy('p2.native.shell.lan_discovery.connect_to_this_pc_s_server_first_1b3ce4', "Connect to this PC's server first."));return
        request=QNetworkRequest(QUrl(origin+'/api/discovery/devices?timeout=2.5'))
        request.setRawHeader(b'Accept-Language',_locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setTransferTimeout(6500)
        reply=self.reply=self.network.get(request);data=bytearray()
        def read():
            if reply.isOpen():data.extend(bytes(reply.readAll()))
            if len(data)>256*1024:reply.abort()
        def done():
            read()
            if epoch!=self.epoch:reply.deleteLater();return
            self.reply=None
            try:
                if reply.error()!=QNetworkReply.NetworkError.NoError or len(data)>256*1024:raise ValueError()
                rows=devices(json.loads(data))
                self.found.emit(rows,_copy('p2.native.shell.lan_discovery.discovered_devices_are_not_connected_yet_choose_a_device_t_6a4549', 'Discovered devices are not connected yet. Choose a device to use.') if rows else _copy('p2.native.shell.lan_discovery.no_devices_found_check_device_discovery_permissions_the_ne_98e111', 'No devices found. Check device discovery permissions, the network and firewall access for mDNS (UDP 5353). On a VPN, you can enter the address directly.'))
            except (ValueError,TypeError):self.found.emit([],_copy('p2.native.shell.lan_discovery.device_discovery_did_not_finish_check_whether_this_pc_s_se_759f68', "Device discovery did not finish. Check whether this PC's server is up to date."))
            reply.deleteLater()
        reply.readyRead.connect(read);reply.finished.connect(done)

    def scan_installed(self, python, script):
        """Use installed backend's stdlib discovery when no server is running."""
        self.cancel();epoch=self.epoch
        process=self.process=QProcess(self);data=bytearray()
        process.setProcessEnvironment(self.environment());process.setStandardInputFile(QProcess.nullDevice())
        def read():
            data.extend(bytes(process.readAllStandardOutput()))
            process.readAllStandardError()
            if len(data)>256*1024:process.kill()
        def done(code, *_):
            read()
            if epoch!=self.epoch:process.deleteLater();return
            self.timer.stop();self.process=None
            try:
                if code!=0 or len(data)>256*1024:raise ValueError()
                rows=devices(json.loads(data))
                self.found.emit(rows,_copy('p2.native.shell.lan_discovery.choose_a_device_to_use_no_connection_has_been_made_yet_5a8a9e', 'Choose a device to use. No connection has been made yet.') if rows else _copy('p2.native.shell.lan_discovery.no_devices_found_check_device_discovery_permissions_the_ne_bca938', 'No devices found. Check device discovery permissions, the network and firewall access for mDNS (UDP 5353).'))
            except (ValueError,TypeError):self.found.emit([],_copy('p2.native.shell.lan_discovery.could_not_run_the_installed_discovery_tool_run_the_install_6044c8', 'Could not run the installed discovery tool. Run the installer again or use advanced connection settings.'))
            process.deleteLater()
        process.readyReadStandardOutput.connect(read);process.readyReadStandardError.connect(read)
        process.finished.connect(done)
        process.errorOccurred.connect(lambda error:done(1) if error==QProcess.ProcessError.FailedToStart else None)
        process.start(str(python),['-B',str(script),'--json','--timeout','2.5']);self.timer.start(7000)

    def verify(self, row, user):
        self.cancel();epoch=self.epoch
        try:args=identity_arguments(row['host'],user,row['port'])
        except (ValueError,KeyError):self.verified.emit(False,'',_copy('p2.native.shell.lan_discovery.check_the_login_name_and_address_3e93fb', 'Check the login name and address.'));return
        ssh=shutil.which('ssh')
        if not ssh:self.verified.emit(False,'',_copy('p2.native.shell.lan_discovery.install_the_openssh_client_77b710', 'Install the OpenSSH client.'));return
        process=self.process=QProcess(self);out=bytearray();err=bytearray()
        process.setProcessEnvironment(self.environment())
        process.setStandardInputFile(QProcess.nullDevice())
        def read():
            out.extend(bytes(process.readAllStandardOutput()));err.extend(bytes(process.readAllStandardError()))
            if len(out)>8192 or len(err)>65536:process.kill()
        def done(code, *_):
            read()
            if epoch!=self.epoch:process.deleteLater();return
            self.timer.stop();self.process=None
            self.verified.emit(*identity_result(code,out.decode(errors='replace'),err.decode(errors='replace'),row['device_id']))
            process.deleteLater()
        def error(kind):
            if kind==QProcess.ProcessError.FailedToStart:done(1)
        process.readyReadStandardOutput.connect(read);process.readyReadStandardError.connect(read)
        process.finished.connect(done);process.errorOccurred.connect(error)
        process.start(ssh,args);self.timer.start(12000)

    def _timeout(self):
        if self.process:self.process.kill()

    def cancel(self):
        self.epoch+=1;self.timer.stop()
        if self.reply:
            reply,self.reply=self.reply,None;reply.abort()
        if self.process:
            process,self.process=self.process,None;process.kill()
            process.waitForFinished(250)
