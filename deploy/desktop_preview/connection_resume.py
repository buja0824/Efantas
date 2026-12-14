"""Explicit startup reconnection consent, separate from saved address preferences."""
from __future__ import annotations
import json
import hashlib
import os
from pathlib import Path
import tempfile
import re
from contextlib import contextmanager
from uuid import uuid4

from PySide6.QtCore import QLockFile

PERMISSIONS = ('allow_feedback', 'allow_promotion', 'allow_configuration',
               'allow_model_deploy', 'allow_restore', 'allow_restart',
               'allow_registration', 'allow_search', 'allow_stop', 'allow_server_tools')
RUN_FEATURES = ('allow_registration', 'allow_configuration', 'allow_model_deploy', 'allow_search', 'allow_stop')


def server_identity(value):
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', value) else None


def _message(key, fallback):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_resume_locale', Path(__file__).with_name('app_locale.py'))
    module = module_from_spec(spec); spec.loader.exec_module(module)
    return module.text('connection.native.resume.' + key, fallback=fallback)


@contextmanager
def _locked(directory):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(directory / '.connection-resume.lock'))
    if not lock.tryLock(0):
        raise OSError(_message('busy', 'Another app window is updating the saved connection. Try again when it finishes.'))
    try:
        yield
    finally:
        lock.unlock()


def _profiles():
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_resume_profiles', Path(__file__).with_name('connection_profiles.py'))
    module = module_from_spec(spec); spec.loader.exec_module(module)
    return module


def _read(directory):
    path = Path(directory) / 'last-connection.json'
    try:
        if path.stat().st_size > 16384:
            return None
        value = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(value, dict) or value.get('version') != 3
                or type(value.get('confirmed')) is not bool or value.get('remember') is not True
                or value.get('usage') not in ('run', 'view')
                or not isinstance(value.get('permissions'), dict)
                or set(value['permissions']) != set(PERMISSIONS)
                or any(type(v) is not bool for v in value['permissions'].values())
                or server_identity(value.get('server_instance_id')) is None
                or not isinstance(value.get('consent_id'), str) or not re.fullmatch(r'[a-f0-9]{32}', value['consent_id'])):
            return None
        return value
    except (OSError, ValueError, TypeError):
        return None


def _write(directory, value):
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                        prefix='last-connection-', suffix='.tmp', delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, ensure_ascii=False)
        os.replace(temporary, directory / 'last-connection.json')
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def revoke(directory):
    """A new user choice supersedes old privileges before any connection attempt."""
    with _locked(directory):
        (Path(directory) / 'last-connection.json').unlink(missing_ok=True)


def prepare(directory, profile, permissions, *, remember=False, usage=None, server_instance_id=None):
    """A saved address alone and individually chosen permissions never opt in."""
    with _locked(directory):
        (Path(directory) / 'last-connection.json').unlink(missing_ok=True)
        if (not remember or usage not in ('run', 'view') or profile.get('work_target') not in ('local', 'remote')
                or server_identity(server_instance_id) is None):
            return None
        values = {key: permissions.get(key) is True for key in PERMISSIONS}
        expected = {key: usage == 'run' and key in RUN_FEATURES for key in PERMISSIONS}
        if values != expected:
            return None
        profiles = _profiles(); normalized = profiles.normalize(profile)
        binding = {'server_instance_id': server_instance_id, 'consent_id': uuid4().hex}
        _write(directory, {'version': 3, 'identity': profiles.identity(normalized),
                           'profile_digest': _digest(normalized), 'remember': True, 'usage': usage,
                           'confirmed': False, 'permissions': values, **binding})
        return binding


def _digest(profile):
    return hashlib.sha256(json.dumps(profile, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def _matches(value, directory, profile, permissions=None):
    if not value:
        return False
    profiles = _profiles(); normalized = profiles.normalize(profile)
    store = profiles.ProfileStore(directory)
    expected = {key: value['usage'] == 'run' and key in RUN_FEATURES for key in PERMISSIONS}
    return bool(value.get('identity') == store.selected == profiles.identity(normalized)
                and value.get('profile_digest') == _digest(normalized)
                and normalized.get('work_target') in ('local', 'remote')
                and normalized.get('usage') == value['usage']
                and value['permissions'] == expected
                and (permissions is None or value['permissions'] == {key: permissions.get(key) is True for key in PERMISSIONS}))


def _binding_matches(value, binding, server_instance_id=None):
    return bool(value and isinstance(binding, dict)
                and set(binding) == {'server_instance_id', 'consent_id'}
                and value['consent_id'] == binding.get('consent_id')
                and value['server_instance_id'] == binding.get('server_instance_id')
                and (server_instance_id is None or value['server_instance_id'] == server_instance_id))


def confirm(directory, profile, permissions, *, binding=None, server_instance_id=None):
    with _locked(directory):
        value = _read(directory)
        if (server_identity(server_instance_id) is None
                or not _matches(value, directory, profile, permissions)
                or not _binding_matches(value, binding, server_instance_id) or value['confirmed']):
            return False
        value['confirmed'] = True
        _write(directory, value)
        return True


def current(directory, profile, permissions, binding):
    """Revalidate the exact generation after async probes and queued handoffs."""
    try:
        with _locked(directory):
            value = _read(directory)
            return bool(value and value['confirmed'] and _binding_matches(value, binding)
                        and _matches(value, directory, profile, permissions))
    except (OSError, ValueError, TypeError):
        return False


def pending(directory, profile, permissions, binding):
    try:
        with _locked(directory):
            value = _read(directory)
            return bool(value and not value['confirmed'] and _binding_matches(value, binding)
                        and _matches(value, directory, profile, permissions))
    except (OSError, ValueError, TypeError):
        return False


def restore(directory):
    try:
        with _locked(directory):
            value = _read(directory)
            if not value or not value['confirmed']:
                return None
            profiles = _profiles(); store = profiles.ProfileStore(directory)
            profile = next((row for row in store.profiles if profiles.identity(row) == store.selected), None)
            if not profile or profile['method'] not in ('local', 'forwarded', 'ssh') or not _matches(value, directory, profile):
                return None
            return {'connection_profile': profile, **value['permissions'], 'setup_route': True,
                    'connection_consent': {key: value[key] for key in ('server_instance_id', 'consent_id')}}
    except OSError:
        return None
