"""Confirmed search stop; command completion is distinct from current device state."""
import copy

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)



def plan(data, state, device):
    generation, search = state.get('search_generation'), state.get('search')
    if type(generation) is not int or generation < 0:
        raise ValueError(_locale.text('native.p2.analysis.search_stop.eb700c3ad0', fallback='The server does not provide a search generation. Update the server.'))
    if not isinstance(search, dict) or search.get('status') not in ('running', 'deploying', 'error'):
        raise ValueError(_locale.text('native.p2.analysis.search_stop.7b2ccf57ed', fallback='The search to stop could not be verified. Fetch its current status again.'))
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.search_stop.e1b46f891b', fallback='A device configuration job is running, or its status could not be verified.'))
    baseline = {'generation': generation, 'query_id': search.get('query_id'),
                'request': search.get('request'), 'status': search.get('status')}
    if type(data.get('expected_generation')) is not int or data.get('expected_generation') != generation or ('baseline' in data and data['baseline'] != baseline):
        raise ValueError(_locale.text('native.p2.analysis.search_stop.ba51dda2b3', fallback='The reviewed search changed. Review the current search again.'))
    return {'action': 'stop_search', 'device': device.get('edge') or device.get('chain', {}).get('device'),
            'intent': {'action': 'stop_search', 'expected_generation': generation, 'baseline': copy.deepcopy(baseline)},
            'command': {'name': 'search', 'stop_receipt_version': 1, 'expected_generation': generation, 'baseline': baseline}}


def response(status, value, ok, command, lookup=False):
    unknown = {'outcome': 'unknown', 'unresolved': True,
               'message': _locale.text('native.p2.analysis.search_stop.6c0a6e1bb4', fallback='Stop outcome unknown: checking command records without resending the stop request.')}
    if not isinstance(value, dict):
        return unknown
    matches = value.get('command_id') == command['command_id']
    tracked = matches and value.get('kind') == 'search_stop' and value.get('known') is True
    receipt = tracked and ok and status == 200
    direct = not lookup and matches and value.get('command_tracked') is True and ok and status == 200
    state = value.get('state')
    if receipt and state == 'in_progress' and value.get('saved') is False:
        return {**unknown, 'outcome': 'stopping', 'message': _locale.text('native.p2.analysis.search_stop.ca9ae8a312', fallback='The server is processing the stop request. Checking the result.')}
    completed = (receipt and state == 'done' and value.get('saved') is True) or (direct and state == 'stopped')
    if (completed and (receipt or value.get('ok') is True) and type(value.get('generation')) is int
            and value['generation'] == command['expected_generation'] + 1
            and value.get('stopped_query_id') == command['baseline']['query_id'] and value.get('runners_left') == []):
        return {'outcome': 'stopped', 'unresolved': False, 'generation': value['generation'],
                'message': _locale.text('native.p2.analysis.search_stop.bd0b66155c', fallback='This stop request completed. The server confirmed that no runners remained. Check current search status for any subsequent execution.')}
    if (receipt and state == 'failed') or (direct and state == 'failed' and value.get('ok') is False):
        left = value.get('runners_left')
        detail = str(value.get('error') or (_locale.text('native.p2.analysis.search_stop.82dd0f9675', fallback='Remaining runners: ') + ', '.join(map(str, left)) if isinstance(left, list) and left else _locale.text('native.command.search_check', fallback='Check the server command record.')))[:500]
        return {'outcome': 'stop_failed', 'unresolved': False, 'message': _locale.text('native.p2.analysis.search_stop.61a457f2af', fallback='Search stop failed: ') + detail}
    if receipt and state == 'rejected' and value.get('saved') is False:
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value.get('error') or _locale.text('native.p2.analysis.search_stop.37e6b22a82', fallback='The stop request was rejected.'))[:600]}
    if (not lookup and status in (400, 401, 403, 409, 422, 501, 503) and value.get('error')
            and (not value.get('command_id') or (matches and value.get('state') == 'rejected' and value.get('saved') is False))):
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value['error'])[:600]}
    return unknown
