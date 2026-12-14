"""Connection descriptions are app preferences, never device deployment settings."""
from __future__ import annotations
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

DEVICES = {'desktop':'PC or workstation', 'embedded':'Embedded device', 'mobile':'Phone or tablet', 'other':'Other or undecided'}
METHODS = {'local':'Server on this PC', 'ssh':'Server on another device: SSH', 'forwarded':'Existing tunnel', 'direct':'Direct LAN or HTTPS'}


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_connection_profiles_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def port(value, name):
    if isinstance(value, bool) or not str(value).isdigit() or not 1 <= int(value) <= 65535:
        raise ValueError(name + _copy('p2.native.shell.connection_profiles.must_be_a_number_between_1_and_65535_87c417', ' must be a number between 1 and 65535.'))
    return int(value)


def local_origin(value):
    url = urlsplit(value)
    if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', 'localhost', '::1') or url.username is not None
            or url.password is not None or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError(_copy('p2.native.shell.connection_profiles.this_connection_uses_a_local_address_on_this_pc_choose_ssh_7a1d01', 'This connection uses a local address on this PC. Choose SSH for another device.'))
    host = '[::1]' if url.hostname == '::1' else url.hostname
    port_label = _copy('p2.native.shell.connection_profiles.server_port_1105e0', 'Server port')
    return f'http://{host}:{port(url.port if url.port is not None else 80, port_label)}'


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError(_copy('p2.native.shell.connection_profiles.check_the_connection_profile_8ddd94', 'Check the connection profile.'))
    result = {'name':str(raw.get('name') or _locale.legacy_text('connection.profile.default_name')).strip()[:80],
              'device':raw.get('device', 'embedded'), 'method':raw.get('method', 'local'),
              'wording':raw.get('wording', 'simple')}
    if raw.get('work_target') in ('local', 'remote'):
        result['work_target'] = raw['work_target']
    if raw.get('usage') in ('run', 'view'):
        result['usage'] = raw['usage']
    if result['device'] not in DEVICES or result['method'] not in METHODS or result['wording'] not in ('simple','technical'):
        raise ValueError(_copy('p2.native.shell.connection_profiles.choose_the_device_type_connection_method_and_explanation_s_888387', 'Choose the device type, connection method and explanation style.'))
    if result['method'] == 'ssh':
        host = str(raw.get('ssh_host') or '').strip()
        try:
            host = str(ipaddress.ip_address(host.strip('[]')))
        except ValueError:
            if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?', host) or '..' in host:
                raise ValueError(_copy('p2.native.shell.connection_profiles.enter_the_ip_address_or_host_name_of_the_device_running_th_c1b156', 'Enter the IP address or host name of the device running the server. Enter the user name in its separate field.'))
            host = host.lower()
        user = str(raw.get('ssh_user') or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}', user):
            raise ValueError(_copy('p2.native.shell.connection_profiles.enter_the_ssh_user_name_bdc990', 'Enter the SSH user name.'))
        key = str(raw.get('ssh_key') or '').strip()
        if key and not Path(key).is_absolute():
            raise ValueError(_copy('p2.native.shell.connection_profiles.use_an_absolute_path_on_this_pc_for_the_ssh_key_its_conten_a64ebf', 'Use an absolute path on this PC for the SSH key. Its contents are not stored in the app.'))
        result.update(ssh_host=host,ssh_user=user,ssh_port=port(raw.get('ssh_port',22),_copy('connection.native.dialog.technical_port', 'SSH port')),
                      api_port=port(raw.get('api_port',8790),_copy('p2.native.shell.connection_profiles.remote_server_port_7cd1bc', 'Remote server port')),ssh_key=key)
    elif result['method'] == 'direct':
        value = str(raw.get('origin') or '').strip()
        url = urlsplit(value)
        if (url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
                or url.password is not None or url.path not in ('', '/') or url.query or url.fragment):
            raise ValueError(_copy('p2.native.shell.connection_profiles.enter_only_a_server_url_without_credentials_in_the_direct_025e99', 'Enter only a server URL without credentials in the direct connection draft.'))
        if url.port is not None:
            port(url.port, _copy('p2.native.shell.connection_profiles.server_port_1105e0', 'Server port'))
        result['origin'] = value[:512]
    else:
        result['origin'] = local_origin(str(raw.get('origin') or 'http://127.0.0.1:8790'))
    return result


def identity(profile):
    p = normalize(profile)
    if p['method'] == 'ssh':
        host = '['+p['ssh_host']+']' if ':' in p['ssh_host'] else p['ssh_host']
        return f"ssh://{p['ssh_user']}@{host}:{p['ssh_port']}/efantas/{p['api_port']}"
    return p['origin']


def public(profile):
    p = normalize(profile)
    return {k:v for k,v in p.items() if k != 'ssh_key'}


class ProfileStore:
    def __init__(self, directory):
        self.path = Path(directory) / 'connections.json'
        self.profiles = []
        self.selected = None
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data.get('version') != 1 or not isinstance(data.get('profiles'),list):
                return
            for p in data['profiles'][:30]:
                try:
                    self.profiles.append(normalize(p))
                except (ValueError,TypeError):
                    continue
            self.selected = data.get('selected')
        except (OSError,ValueError,AttributeError):
            pass

    def save(self, profile):
        p = normalize(profile)
        key = identity(p)
        values = [v for v in self.profiles if identity(v) != key]
        values.insert(0,p)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.path.parent,prefix='connections-',suffix='.tmp',delete=False) as f:
                temporary=Path(f.name)
                json.dump({'version':1,'selected':key,'profiles':values[:30]},f,ensure_ascii=False)
            os.replace(temporary,self.path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        self.profiles,self.selected=values[:30],key
        return p
