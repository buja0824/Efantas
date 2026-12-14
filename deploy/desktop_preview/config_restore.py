"""Restore a reviewed server history entry through the existing device contract."""
import copy
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


spec = spec_from_file_location('efantas_command_result', Path(__file__).with_name('command_result.py'))
results = module_from_spec(spec)
spec.loader.exec_module(results)


def identity(command):
    return {k: command.get(k) for k in ('name', 'candidate_token', 'expected_revision')}


def plan(data, device, config, source, revision):
    command = identity(data)
    if any(not isinstance(v, str) or not v or len(v) > 256 or any(ord(c) < 32 for c in v) for v in command.values()):
        raise ValueError(_locale.text('native.p2.analysis.config_restore.8ee8b162f9', fallback='Select the current configuration and a restoration candidate.'))
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.config_restore.0c07230451', fallback='A device job is running, or its status could not be verified. Restore after it finishes.'))
    requested = config.get('requested') or {}
    if requested.get('revision') != command['expected_revision'] or revision(source(device)) != command['expected_revision']:
        raise ValueError(_locale.text('native.p2.analysis.config_restore.c8d21bbfc2', fallback='The configuration changed. Fetch the current configuration and restoration candidate again.'))
    health = (config.get('applied') or {}).get('device_query') or {}
    if health.get('stale') is not False or health.get('error') is not None or not health.get('succeeded_at'):
        raise ValueError(_locale.text('native.p2.analysis.config_restore.8c672d1a68', fallback='The device configuration query could not be verified. Check the connection and fetch it again.'))
    candidates = config.get('revertible')
    if not isinstance(candidates, list):
        raise ValueError(_locale.text('native.p2.analysis.config_restore.450d41e22d', fallback='The server does not provide restoration candidates.'))
    rows = [r for r in candidates if isinstance(r, dict) and r.get('layer') == command['name']]
    if len(rows) != 1:
        raise ValueError(_locale.text('native.p2.analysis.config_restore.b86b8cf15e', fallback='The selected restoration candidate could not be verified.'))
    candidate = rows[0]
    current = candidate.get('current')
    wanted = (requested.get('layers') or {}).get(command['name'])
    if ('current' not in candidate or (current is None) != (wanted is None)
            or any((current or {}).get(k) != (wanted or {}).get(k) for k in ('card_id', 'hf_id', 'engine'))):
        raise ValueError(_locale.text('native.p2.analysis.config_restore.95c21ae35b', fallback="The candidate's current configuration differs from the request. Fetch it again."))
    if (candidate.get('candidate_token') != command['candidate_token']
            or candidate.get('expected_revision') != command['expected_revision']
            or candidate.get('changes_error') or not isinstance(candidate.get('engine'), str) or not candidate['engine']
            or results.preview_changes(candidate.get('changes')) != results.preview_changes(data.get('preview'))):
        raise ValueError(_locale.text('native.p2.analysis.config_restore.65b28f0ce3', fallback='The restoration candidate or expected changes changed. Review again.'))
    return {'action': 'restore_layer', 'command': command, 'intent': copy.deepcopy(data),
            'changes': json.loads(results.preview_changes(candidate['changes'])),
            'candidate': copy.deepcopy(candidate), 'current': copy.deepcopy(current),
            'device': device.get('chain', {}).get('device')}


def interpret(status, value, ok, command, lookup=False):
    outcome = results.interpret(status, value, ok, command, lookup=lookup)
    # Actual restore responses explicitly confirm tracked, revision-checked saving.
    # Keep incomplete legacy success responses unresolved in the production UI.
    if outcome['outcome'] == 'saved' and (value.get('command_tracked') is not True or value.get('revision_checked') is not True):
        return {'outcome': 'unknown', 'unresolved': True, 'retryable': None,
                'message': _locale.text('native.p2.analysis.config_restore.8ba8a01867', fallback='The configuration identity or request record could not be verified. Checking command records without resending the same restoration request.')}
    return outcome
