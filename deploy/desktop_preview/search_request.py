"""Search confirmation and correlated receipts; device liveness remains a separate read."""
import copy
import json
import math
import time
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

_locale_spec = spec_from_file_location(__name__ + '_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

OPTIONS = {'max_persons': (1, 10, int), 'conf_a': (.2, .9, float),
           'min_person_h': (30, 300, int), 'max_fps': (1, 30, float), 'idle_fps': (1, 30, float)}


ADVANCED_DEFAULTS = {'report_max_per_hour': 120, 'summary_every_min': 15,
                     'calibrate': 'auto', 'exclude_self_body': None}
ADVANCED_RANGES = {'report_max_per_hour': (0, 3600, int), 'summary_every_min': (0, 240, float),
                   'exclude_self_body': (.01, .3, float)}

def search_options(value, defaults=False):
    if not isinstance(value, dict) or any(k not in ADVANCED_DEFAULTS for k in value):
        raise ValueError(_locale.text('native.p2.analysis.search_request.9b98b43d9a', fallback='Check the advanced search options.'))
    result = {**(ADVANCED_DEFAULTS if defaults else {}), **value}
    for key, item in result.items():
        if item is None:  # Explicit null restores the server default / disables self-body exclusion.
            continue
        if key == 'calibrate':
            if item not in ('off', 'propose', 'auto'): raise ValueError(_locale.text('native.p2.analysis.search_request.8722057e00', fallback='Check the calibration mode.'))
        else:
            low, high, kind = ADVANCED_RANGES[key]
            if type(item) not in (int, float) or (kind is int and type(item) is not int) or not math.isfinite(item) or not low <= item <= high:
                raise ValueError(_locale.text('native.p2.analysis.search_request.a90e62579a', fallback='Check the advanced search option ranges: ') + key)
            result[key] = kind(item)  # Server normalizes minutes/ratios to float in receipts.
    return result


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def context_body(ctx):
    if not isinstance(ctx, dict) or not isinstance(ctx.get('options'), dict):
        raise ValueError(_locale.text('native.p2.analysis.search_request.0a4eb7f683', fallback='No confirmed conditions are available for the previous request. Review the conditions in a new search.'))
    options = ctx['options']
    request, source = ctx.get('request'), options.get('source_id') or options.get('source')
    if not isinstance(request, str) or not request.strip() or len(request) > 10000:
        raise ValueError(_locale.text('native.p2.analysis.search_request.73709e5290', fallback='Enter a search request of up to 10,000 characters.'))
    if not isinstance(source, str) or not source.strip() or len(source) > 4096:
        raise ValueError(_locale.text('native.p2.analysis.search_request.c07cdbf883', fallback='Enter a video source of up to 4,096 characters.'))
    body = {'request': request.strip(), 'source_id' if options.get('source_id') else 'source': source.strip()}
    for key, (low, high, kind) in OPTIONS.items():
        value = options.get(key)
        if key not in options or (value is None and key == 'max_persons'):
            raise ValueError(_locale.text('native.p2.analysis.search_request.eb174bb95b', fallback='Not all execution options were provided.'))
        if value is not None and (type(value) not in (int, float) or (kind is int and type(value) is not int)
                                  or not math.isfinite(value) or not low <= value <= high):
            raise ValueError(_locale.text('native.p2.analysis.search_request.2e252ef2b3', fallback='Check the execution options: ') + key)
        body[key] = value
    domain, version = ctx.get('domain'), ctx.get('domain_version')
    if not isinstance(domain, str) or not domain or not isinstance(version, str) or not version:
        raise ValueError(_locale.text('native.p2.analysis.search_request.7c44b59101', fallback='The request must specify a domain and version. Select them in a new search.'))
    body.update(search_options({k: options[k] for k in ADVANCED_DEFAULTS if k in options}))
    body.update(domain=domain, domain_version=version)
    return body


def state_key(state):
    search = state.get('search') or {}
    return {'generation': state.get('search_generation'),
            'options': {k: state.get(k) for k in ('source', *OPTIONS)},
            'search': {k: search.get(k) for k in ('request', 'query_id', 'status', 'generation', 'command_id', 'request_context')}}


def plan(data, state, device, config, catalog, source, revision):
    action = data['action']
    generation = state.get('search_generation')
    if type(generation) is not int or generation < 0:
        raise ValueError(_locale.text('native.p2.analysis.search_request.f72096ea40', fallback='The server does not provide a search generation. Update the server.'))
    requested, applied = config.get('requested') or {}, config.get('applied') or {}
    rev, health = requested.get('revision'), applied.get('device_query') or {}
    if (device.get('job') or {}).get('running') is not False:
        raise ValueError(_locale.text('native.p2.analysis.search_request.82d6fb7747', fallback='Start after the device job finishes.'))
    if (not rev or data.get('expected_revision') != rev or revision(source(device)) != rev
            or applied.get('revision') != rev or applied.get('manifest_synced') is not True
            or health.get('stale') is not False or health.get('error') is not None or not health.get('succeeded_at')):
        raise ValueError(_locale.text('native.p2.analysis.search_request.90531ea173', fallback='First confirm that the PC and device have the same latest saved configuration.'))
    search = state.get('search') or {}
    if search and search.get('status') not in ('running', 'stopped', 'error', 'ended'):
        raise ValueError(_locale.text('native.p2.analysis.search_request.8fa65f5205', fallback='Wait for current search preparation to finish, then review again.'))
    if action == 'restart_search':
        ctx = search.get('request_context')
        body = context_body(ctx)
        if ctx.get('options', {}).get('riding_aux') != requested.get('aux_mode'):
            raise ValueError(_locale.text('native.p2.analysis.search_request.602e342855', fallback='The auxiliary evaluation settings differ from the previous request. Review the current conditions in a new search.'))
    else:
        body = context_body({'request': data.get('request'), 'domain': data.get('domain'),
                             'domain_version': data.get('domain_version'),
                             'options': {**{k: state.get(k) for k in OPTIONS}, **search_options(data.get('search_options', {})), 'source': data.get('source'), 'source_id': data.get('source_id')}})
    if data.get('preview_token'):
        if not isinstance(data['preview_token'], str) or len(data['preview_token']) > 512 or not isinstance(data.get('preview_query_id'), str):
            raise ValueError(_locale.text('native.p2.analysis.search_request.96a4615300', fallback='The reviewed request interpretation is invalid.'))
        body['preview_token'] = data['preview_token']
    if data.get('llm'):
        if not isinstance(data['llm'], dict) or any(k not in ('query_compile', 'report', 'server_chat') or not isinstance(v, str) for k, v in data['llm'].items()):
            raise ValueError(_locale.text('native.p2.analysis.search_request.d9a6e1b267', fallback='Check the selected server LLM profile.'))
        body['llm'] = copy.deepcopy(data['llm'])
    body['expected_revision'] = rev
    if data.get('expected_llm_revision'):
        if not isinstance(data['expected_llm_revision'], str): raise ValueError(_locale.text('native.p2.analysis.search_request.0145a24d60', fallback='Check the approved LLM settings revision.'))
        body['expected_llm_revision'] = data['expected_llm_revision']
    if not any(isinstance(d, dict) and d.get('domain') == body['domain'] and d.get('version') == body['domain_version']
               for d in catalog.get('domains', [])):
        raise ValueError(_locale.text('native.p2.analysis.search_request.f00c9f9c4a', fallback='The selected domain version is not in the current list. Select it again.'))
    baseline = {'state': state_key(state), 'revision': rev, 'aux_mode': requested.get('aux_mode'),
                'body': body, 'query_id': search.get('query_id'), 'status': search.get('status')}
    if 'baseline' in data and canonical(data['baseline']) != canonical(baseline):
        raise ValueError(_locale.text('native.p2.analysis.search_request.b856d29407', fallback='The reviewed request, domain, conditions or search generation changed. Review again.'))
    intent = {k: data[k] for k in ('action', 'expected_revision', 'expected_llm_revision', 'request', 'source', 'source_id', 'domain', 'domain_version', 'preview_token', 'preview_query_id', 'llm', 'llm_revision', 'search_options', '_review_query', 'query_preview', 'preview_expires') if k in data}
    intent['baseline'] = copy.deepcopy(baseline)
    return {'action': action, 'intent': intent, 'device': device.get('chain', {}).get('device'),
            **({'preview': copy.deepcopy(data['query_preview'])} if data.get('query_preview') else {}),
            'command': {'name': 'search', 'receipt_version': 1, 'expected_generation': generation,
                        'body': body, 'baseline': baseline, **{k: data[k] for k in ('preview_query_id', 'llm_revision') if k in data}}}


def bind_preview(data, prepared, preview):
    """Pin one explicit manual review to the same compiled query used at start."""
    if not isinstance(preview, dict) or preview.get('ok') is not True:
        raise ValueError(_locale.text('native.p2.analysis.search_request.99a4502f66', fallback='The search conditions could not be interpreted. Check connection settings and try again.'))
    body = prepared['command']['body']
    interpretation = preview.get('interpretation') or {}
    domain = preview.get('domain') or {}
    ttl = preview.get('preview_ttl_s')
    profiles = preview.get('llm_profiles')
    if (preview.get('request') != body['request'] or domain.get('name') != body['domain']
            or domain.get('version') != body['domain_version']
            or preview.get('config_revision') != body['expected_revision']
            or not isinstance(preview.get('llm_revision'), str) or not preview['llm_revision']
            or not isinstance(interpretation, dict) or not interpretation.get('query_id')
            or not isinstance(preview.get('preview_token'), str) or not preview['preview_token']
            or type(ttl) not in (int, float) or not math.isfinite(ttl) or ttl <= 0
            or not isinstance(profiles, dict)):
        raise ValueError(_locale.text('native.p2.analysis.search_request.56ed6fe3e3', fallback='The interpretation does not match the current request or configuration. Review the conditions again.'))
    selected = {k: copy.deepcopy(profiles[k]) for k in ('query_compile', 'report', 'server_chat') if k in profiles}
    # 'sample' describes no-edge interpretation; it is not a selectable LLM profile.
    # Keep the reviewed token/revisions while allowing the sample server's defaults.
    if len(selected) == 3 and all(v == 'sample' for v in selected.values()):
        selected = {}
    elif 'sample' in selected.values():
        raise ValueError(_locale.text('native.p2.analysis.search_request.ecfdb9a9f1', fallback='Sample interpretation and real LLM settings are mixed. Review the server settings again.'))
    bound = {k: copy.deepcopy(v) for k, v in data.items() if k != 'baseline'}
    bound.update(preview_token=preview['preview_token'], preview_query_id=interpretation['query_id'],
                 expected_llm_revision=preview['llm_revision'], llm_revision=preview['llm_revision'],
                 llm=selected,
                 query_preview=copy.deepcopy(preview),
                 preview_expires=time.time() + ttl)
    return bound


def validate_preview(data, capabilities):
    """Submission checks metadata only; it never compiles a replacement query."""
    preview = data.get('query_preview') or {}
    if preview.get('executable') is not True or preview.get('blockers'):
        raise ValueError(_locale.text('native.p2.analysis.search_request.0bd79cc00e', fallback='Execution with the current configuration has not been verified. Review the displayed support scope and questions, then prepare the conditions again.'))
    if time.time() >= data.get('preview_expires', 0):
        raise ValueError(_locale.text('native.p2.analysis.search_request.3b20864935', fallback='The reviewed interpretation expired. Go back and review the conditions again.'))
    if not isinstance(capabilities, dict) or capabilities.get('revision') != data.get('expected_llm_revision'):
        raise ValueError(_locale.text('native.p2.analysis.search_request.c2366f3ad5', fallback='The request-interpretation LLM settings changed. Go back and review the conditions again.'))


def response(status, value, ok, command, lookup=False):
    unknown = {'outcome': 'unknown', 'unresolved': True,
               'message': _locale.text('native.command.search_unknown', fallback='The result is unconfirmed. Checking the command record without resending.')}
    if not isinstance(value, dict):
        return unknown
    matches = value.get('command_id') == command['command_id']
    def approved_matches(approved):
        expected = command['body']
        return (isinstance(approved, dict) and approved.get('config_rev') == expected.get('expected_revision')
                and approved.get('llm_revision') == expected.get('expected_llm_revision')
                and approved.get('preview_token') == expected.get('preview_token')
                and all((approved.get('llm_profiles') or {}).get(k) == v for k, v in expected.get('llm', {}).items())
                and (approved.get('bound_by_client') or {}).get('config_rev') is True
                and (approved.get('bound_by_client') or {}).get('llm_revision') is True)
    if not lookup and ok and status == 200 and matches and value.get('ok') is True and value.get('command_tracked') is True and value.get('state') == 'accepted' and type(value.get('generation')) is int and value['generation'] == command['expected_generation'] + 1:
        if command['body'].get('expected_llm_revision') and not approved_matches(value.get('approved')):
            return {**unknown, 'message': _locale.text('native.command.search_approval_changed', fallback='The accepted approval details do not match. Checking the command record without resending.')}
        return {'outcome': 'accepted', 'unresolved': True, 'message': _locale.text('native.command.search_accepted', fallback='The search request was accepted. Checking query preparation and the server start result.')}
    if matches and value.get('kind') == 'search_start' and ok and status == 200 and value.get('known') is True:
        state = value.get('state')
        if state == 'in_progress' and value.get('saved') is False:
            return {'outcome': 'accepted', 'unresolved': True, 'message': _locale.text('native.command.search_preparing', fallback='The server is preparing the search.')}
        if state in ('failed', 'rejected') and (value.get('saved') in (False, 'unknown') if state == 'failed' else value.get('saved') is False):
            return {'outcome': 'execution_error' if state == 'failed' else 'rejected', 'unresolved': False,
                    'message': (_locale.text('native.command.search_failed', fallback='Search preparation or execution failed: ') if state == 'failed' else _locale.text('native.command.search_rejected', fallback='Search request rejected or interrupted: ')) + str(value.get('error') or _locale.text('native.command.search_check', fallback='Check the server command record.'))[:500]}
        if state == 'done' and value.get('saved') is True and value.get('status') == 'running' and type(value.get('generation')) is int and value['generation'] == command['expected_generation'] + 1 and isinstance(value.get('query_id'), str) and value['query_id']:
            try:
                ctx = value['request_context']
                expected = command['body']
                actual = context_body(ctx)
                actual = {k: v for k, v in actual.items() if k not in ADVANCED_DEFAULTS or k in expected}
                same = canonical(actual) == canonical({k: v for k, v in expected.items() if k not in ('preview_token', 'llm', 'expected_revision', 'expected_llm_revision')}) and ctx['options'].get('riding_aux') == command['baseline']['aux_mode']
                if expected.get('expected_llm_revision'):
                    same = same and approved_matches(ctx.get('approved'))
                if 'preview_token' in expected:
                    same = same and ctx.get('preview_token') == expected['preview_token'] and value['query_id'] == command.get('preview_query_id')
                if 'llm' in expected:
                    same = same and all((ctx.get('llm') or {}).get(k) == v for k, v in expected['llm'].items())
                    same = same and (ctx.get('llm') or {}).get('revision') == command.get('llm_revision')
            except (KeyError, ValueError, TypeError):
                same = False
            if same:
                return {'outcome': 'started', 'unresolved': False, 'query_id': value['query_id'],
                        'generation': value['generation'], 'message': _locale.text('native.command.search_started', fallback='The server completed the start request. Check search status and the applied configuration separately to confirm the device is running.')}
    # Explicit refusal before tracking starts, or a tracked generation conflict.
    if not lookup and status in (400, 401, 403, 409, 422, 501, 503) and value.get('error') and (not value.get('command_id') or (matches and value.get('state') == 'rejected' and value.get('saved') is False)):
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value['error'])[:600]}
    return unknown
