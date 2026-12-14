"""Interpret command receipts independently of HTTP success or a specific UI."""

import json
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

_locale_spec = spec_from_file_location(__name__ + '_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def preview_changes(value):
    """Validate the plan acknowledged by the renderer and strip nonsemantic notes."""
    if not isinstance(value, dict) or not isinstance(value.get('layer'), dict) or 'chain' not in value:
        raise ValueError('Missing restore preview')
    if any(not isinstance(v, dict) or not {'before', 'after'} <= v.keys() for v in value['layer'].values()):
        raise ValueError('Invalid layer changes')
    chain = value['chain']
    if chain is not None:
        if not isinstance(chain, dict) or not {'before', 'after'} <= chain.keys():
            raise ValueError('Invalid chain changes')
        for names in (chain['before'], chain['after']):
            if not isinstance(names, list) or any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names):
                raise ValueError('Invalid chain names')
    # JSON distinguishes false from 0 (Python dict equality does not).
    return json.dumps({'layer': value['layer'], 'chain': chain}, sort_keys=True, allow_nan=False)



def interpret(status, value, transport_ok, command, *, kind='restore_layer', lookup=False):
    unknown = {'outcome': 'unknown', 'retryable': None, 'unresolved': True,
               'message': _locale.text('native.command.restore_unknown', fallback='The save result is unconfirmed. Checking the command record without resending.')}
    if not isinstance(value, dict):
        return unknown
    matches = value.get('command_id') == command.get('command_id')
    compatible = value.get('kind', kind) == kind
    explicit = 'state' in value or 'saved' in value
    state = value.get('state')
    if matches and compatible:
        if state == 'in_progress' and value.get('saved') is False and status in (200, 202) and transport_ok:
            return {'outcome': 'in_progress', 'retryable': None, 'unresolved': True,
                    'message': _locale.text('native.command.restore_progress', fallback='The server is processing the request. Checking its result without resending.')}
        if (status == 200 and transport_ok and value.get('ok') is True
                and value.get('layer') == command.get('name')
                and isinstance(value.get('saved_revision'), str) and value['saved_revision']
                and type(value.get('restart_needed')) is bool
                and (not explicit or (state == 'done' and value.get('saved') is True))
                and value.get('command_tracked', True) is True and value.get('revision_checked', True) is True):
            return {'outcome': 'saved', 'retryable': None, 'unresolved': False,
                    'saved_revision': value['saved_revision'], 'restart_needed': value['restart_needed'],
                    'changes': value.get('changes') if isinstance(value.get('changes'), dict) else None,
                    'message': _locale.text('native.command.restore_saved', fallback='The previous configuration was saved. Check the start record and device status separately to confirm it is running.')}
        if (state == 'rejected' and value.get('saved') is False and type(value.get('retryable')) is bool
                and ((lookup and status == 200 and transport_ok) or status in (400, 409, 422, 503))):
            retryable = value['retryable']
            guidance = (_locale.text('native.command.restore_recheck', fallback='Refresh the configuration and candidates before reviewing a new request.') if retryable else
                        _locale.text('native.command.restore_change', fallback='Do not resend this request. Review the target, engine and other request conditions first.'))
            return {'outcome': 'rejected', 'retryable': retryable, 'unresolved': False,
                    'message': str(value.get('error') or _locale.text('native.command.restore_rejected', fallback='The request was rejected before saving.'))[:500] + '\n' + guidance}
        if state == 'failed' and value.get('saved') == 'unknown':
            return {'outcome': 'failed', 'retryable': False, 'unresolved': True,
                    'message': _locale.text('native.command.restore_failed', fallback='Server processing failed and the save result is unknown. Check the configuration and command record without resending.') + '\n' + str(value.get('error') or '')[:500]}
    # Older servers and the sample authentication gate reject before tracking a command.
    # A conflict containing another recorded state is NOT evidence of nonexecution.
    if (not explicit and not lookup and ('command_id' not in value or matches)
            and status in (400, 401, 403, 409, 422, 501, 503) and value.get('error')):
        return {'outcome': 'rejected', 'retryable': True if value.get('recheck') is True else None,
                'unresolved': False, 'message': str(value['error'])[:500]}
    if lookup and status == 404:
        unknown['message'] = _locale.text('native.command.restore_not_found', fallback='No command record is available yet. Checking again without assuming the request was not executed.')
    return unknown
