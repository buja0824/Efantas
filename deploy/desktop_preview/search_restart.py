"""Legacy observation for journals written by older app versions; new commands use search_request."""
import copy
import json
import math
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

_locale_spec = spec_from_file_location(__name__ + '_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

OPTIONS = {'max_persons': (1, 10, int), 'conf_a': (.2, .9, float),
           'min_person_h': (30, 300, int), 'max_fps': (1, 30, float), 'idle_fps': (1, 30, float)}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def state_key(state):
    search = state.get('search') or {}
    return {'options': {k: state[k] for k in ('source', *OPTIONS) if k in state},
            'search': {k: search[k] for k in ('request', 'query_id', 'status', 'domain', 'domain_version') if k in search}}


def body_from(state):
    search = state.get('search') or {}
    request, source = search.get('request'), state.get('source')
    if not isinstance(request, str) or not request.strip() or not isinstance(source, str) or not source.strip():
        raise ValueError(_locale.text('native.p2.analysis.search_restart.7cb5e2e715', fallback='Retrieve the existing request and video source before restarting.'))
    body = {'request': request.strip(), 'source': source}
    for key, (low, high, kind) in OPTIONS.items():
        if key not in state:
            raise ValueError(_locale.text('native.p2.analysis.search_restart.31abffb3de', fallback='Not all current execution options were provided.'))
        value = state[key]
        if value is None and key != 'max_persons':
            body[key] = None
            continue
        if (type(value) not in (int, float) or (kind is int and type(value) is not int)
                or not math.isfinite(value) or not low <= value <= high):
            raise ValueError(_locale.text('native.p2.analysis.search_restart.60547fbaf2', fallback='The current execution options cannot be reused as-is: ') + key)
        body[key] = value
    if 'domain' not in search or 'domain_version' not in search:
        raise ValueError(_locale.text('native.p2.analysis.search_restart.f3bad94355', fallback="The existing search's domain information could not be verified. Review a search that provides domain information."))
    domain, version = search.get('domain'), search.get('domain_version')
    if domain is not None:
        if not isinstance(domain, str) or not domain or not isinstance(version, str) or not version:
            raise ValueError(_locale.text('native.p2.analysis.search_restart.a3c20a036c', fallback='The current domain name and version could not be verified.'))
        body.update(domain=domain, domain_version=version)
    elif version is not None:
        raise ValueError(_locale.text('native.p2.analysis.search_restart.87f1257101', fallback='A version was provided without a domain name.'))
    return body


def fingerprint(state, config):
    search = state.get('search') or {}
    requested, applied = config.get('requested') or {}, config.get('applied') or {}
    runner = applied.get('runner') or {}
    return {'body': body_from(state), 'query_id': search.get('query_id'), 'status': search.get('status'),
            'revision': requested.get('revision'), 'aux_mode': requested.get('aux_mode'),
            'runner': {k: runner.get(k) for k in ('query_id', 'generation', 'started_at', 'config_rev')}}


def plan(data, state, device, config, source, revision):
    current = fingerprint(state, config)
    requested, applied = config.get('requested') or {}, config.get('applied') or {}
    health = applied.get('device_query') or {}
    rev = current['revision']
    if current['status'] not in ('running', 'stopped', 'error'):
        raise ValueError(_locale.text('native.p2.analysis.search_restart.65907f10d6', fallback='A query is being prepared, or the existing search status could not be verified.'))
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.search_restart.f1cf69c2b7', fallback='Restart after the device job finishes.'))
    if (not rev or data.get('expected_revision') != rev or revision(source(device)) != rev
            or applied.get('revision') != rev or applied.get('manifest_synced') is not True):
        raise ValueError(_locale.text('native.p2.analysis.search_restart.23159d037f', fallback='First confirm that the PC and device have the same saved configuration.'))
    if health.get('stale') is not False or health.get('error') is not None or not health.get('succeeded_at'):
        raise ValueError(_locale.text('native.p2.analysis.search_restart.cd8840b089', fallback="The device's latest saved configuration could not be retrieved."))
    if requested.get('query_id') != current['query_id'] or type(current['runner']['generation']) is not int:
        raise ValueError(_locale.text('native.p2.analysis.search_restart.261fa47f42', fallback='The search and run-start record changed. Fetch them again.'))
    if 'baseline' in data and canonical(data['baseline']) != canonical(current):
        raise ValueError(_locale.text('native.p2.analysis.search_restart.d144858d45', fallback='The reviewed request, source, options, configuration or execution status changed. Review again.'))
    intent = {'action': 'restart_search', 'expected_revision': rev, 'baseline': current}
    return {'action': 'restart_search', 'intent': intent, 'device': device.get('chain', {}).get('device'),
            'command': {'name': 'search', 'body': current['body'], 'baseline': copy.deepcopy(current), 'acknowledged': False}}


def response(status, value, ok):
    if ok and status == 200 and isinstance(value, dict) and value.get('ok') is True:
        return {'outcome': 'accepted', 'unresolved': True, 'message': _locale.text('native.command.restart_accepted', fallback='The restart request was accepted. Waiting for a new start record and device status.')}
    if status in (400, 401, 403, 409, 422, 501, 503) and isinstance(value, dict) and value.get('error'):
        return {'outcome': 'rejected', 'unresolved': False, 'message': _locale.text('native.command.restart_rejected', fallback='The restart request was rejected: ') + str(value['error'])[:500]}
    return {'outcome': 'unknown', 'unresolved': True, 'message': _locale.text('native.command.restart_unknown', fallback='Restart acceptance is unconfirmed. Checking the current run without resending.')}


def observe(command, state, device, config):
    acknowledged = command.get('acknowledged') is True
    search = state.get('search') or {}
    applied, requested = config.get('applied') or {}, config.get('requested') or {}
    runner, health = applied.get('runner') or {}, applied.get('device_query') or {}
    before = command['baseline']
    observation = {'status': search.get('status'), 'message': str(search.get('message') or '')[:600],
                   'query_id': search.get('query_id'), 'runner_state': applied.get('runner_state'),
                   'observed_at': applied.get('runner_state_observed_at'), 'started_at': runner.get('started_at'),
                   'revision': runner.get('config_rev'), 'generation': runner.get('generation')}
    result = {'outcome': 'accepted' if acknowledged else 'unknown', 'unresolved': True,
              'acknowledged': acknowledged, 'observation': observation,
              'message': _locale.text('native.command.restart_waiting', fallback='Waiting for the new run and device status.') if acknowledged else _locale.text('native.command.restart_observation_unknown', fallback='Acceptance is unconfirmed. Checking the current run without resending automatically.')}
    # A compile failure may precede domain/query metadata. Report the current error
    # without inventing those missing fields or claiming a correlated receipt.
    same_options = canonical({k: state.get(k) for k in ('source', *OPTIONS)}) == canonical({k: command['body'].get(k) for k in ('source', *OPTIONS)})
    if (acknowledged and search.get('status') == 'error' and search.get('request') == command['body']['request']
            and same_options and requested.get('revision') == before['revision']):
        return {**result, 'outcome': 'execution_error', 'unresolved': False, 'message': _locale.text('native.command.restart_execution_error', fallback='An execution error was observed in the current search. Check its details. If query preparation failed before domain information was available, this view cannot restart it.')}
    try:
        same = canonical(body_from(state)) == canonical(command['body'])
    except (ValueError, TypeError):
        same = False
    if not same:
        return {**result, 'message': _locale.text('native.command.restart_options_changed', fallback='The server request or execution options changed. Check the current search.')}
    rev = before['revision']
    new_start = (type(runner.get('generation')) is int and runner['generation'] > before['runner']['generation']
                 and isinstance(runner.get('started_at'), str) and runner['started_at'])
    # An old monitor sample must not turn a newly written start record into live confirmation.
    fresh_monitor = (isinstance(observation['observed_at'], str) and new_start
                     and observation['observed_at'] > runner['started_at'])
    matched = (new_start and fresh_monitor and search.get('status') == 'running' and search.get('query_id')
               and runner.get('query_id') == search['query_id'] == requested.get('query_id')
               and runner.get('config_rev') == rev == requested.get('revision') == applied.get('revision')
               and runner.get('aux_mode') == before['aux_mode'] == requested.get('aux_mode')
               and applied.get('manifest_synced') is True and applied.get('runner_state') == 'running'
               and health.get('stale') is False and health.get('error') is None and health.get('succeeded_at')
               and (device.get('job') or {}).get('running') is False)
    if matched:
        return {**result, 'outcome': 'observed', 'unresolved': False,
                'message': _locale.text('native.command.restart_observed', fallback='A new run with the reviewed configuration and conditions was observed.') + ('' if acknowledged else _locale.text('native.command.restart_observed_unacknowledged', fallback=' Acceptance was not received. Tracking ends based on the current observation.'))}
    return result
