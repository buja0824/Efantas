"""Fail-closed local assistant contract and bounded conversation payloads.

No credentials, server imports, filesystem access or model execution live here.
"""
import copy
import json
import re
from urllib.parse import urlsplit



from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

API_VERSION = 'efantas.api/v0'
ENDPOINT = '/api/v1/assistant/messages'
PROPOSALS = frozenset(('guide_analysis_step', 'propose_app_action'))
HARD_LIMITS = {'request_bytes': 65536, 'system_chars': 6000, 'tools_chars': 6000,
               'messages': 24, 'message_chars': 8000, 'total_chars': 20000,
               'max_output_tokens': 1024, 'max_tools': 8}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def valid_origin(value):
    try:
        url = urlsplit(value)
        return bool(url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1')
                    and url.username is None and url.password is None and url.path in ('', '/')
                    and not url.query and not url.fragment and 1 <= (url.port or 80) <= 65535)
    except (ValueError, TypeError, AttributeError):
        return False


def capabilities(envelope):
    """Only contract 1 at the fixed endpoint, without an external fallback."""
    if not isinstance(envelope, dict) or envelope.get('api_version') != API_VERSION:
        raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_verify_the_server_s_local_assistant', "Could not verify the server's local assistant contract."))
    sid = envelope.get('server_instance_id')
    if not isinstance(sid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', sid):
        raise ValueError(_copy('p2.native.assistant.assistant_local.the_server_connection_information_is_invalid', 'The server connection information is invalid.'))
    data = envelope.get('data')
    if not isinstance(data, dict):
        raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_verify_the_server_s_local_assistant', "Could not verify the server's local assistant contract."))
    value = data.get('assistant')
    if not isinstance(value, dict):
        return {'supported': False, 'state': 'unsupported', 'reason': 'old_server', 'server_instance_id': sid}
    if (value.get('contract') != 1 or value.get('endpoint') != 'POST ' + ENDPOINT
            or value.get('profile') != 'local' or value.get('external_fallback') is not False):
        raise ValueError(_copy('p2.native.assistant.assistant_local.this_server_s_local_assistant_connection_method_is', "This server's local assistant connection method is unsupported."))
    state = value.get('state')
    if state not in ('ready', 'stopped', 'starting', 'loading', 'failed', 'unavailable', 'no_model', 'sample'):
        raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_check_the_local_model_status', 'Could not check the local model status.'))
    supported = value.get('supported') is True and state not in ('unavailable', 'no_model', 'sample')
    limits = value.get('limits') or {}
    checked = {}
    for name, maximum in HARD_LIMITS.items():
        raw = (value.get('tools') or {}).get('max_tools') if name == 'max_tools' else limits.get(name)
        if type(raw) is not int or raw < 1:
            raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_verify_the_local_assistant_request_limits', 'Could not verify the local assistant request limits.'))
        checked[name] = min(raw, maximum)
    if checked['max_output_tokens'] < 64:
        raise ValueError(_copy('p2.native.assistant.assistant_local.the_local_assistant_response_limit_is_too_small', 'The local assistant response limit is too small.'))
    timeout = limits.get('client_timeout_s')
    if type(timeout) not in (int, float) or not 1 <= timeout <= 600:
        raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_verify_the_local_assistant_response_timeout', 'Could not verify the local assistant response timeout.'))
    checked['client_timeout_s'] = max(180, int(timeout))
    tools = value.get('tools') or {}
    policy = tools.get('after_tool_result') or {}
    if (tools.get('supported') is not True or tools.get('mode') != 'schema'
            or tools.get('tool_choice') is not True or policy.get('proposal') != 'tool_choice_none'
            or policy.get('read') != 'auto'):
        raise ValueError(_copy('p2.native.assistant.assistant_local.the_server_does_not_support_safe_tool_proposals', 'The server does not support safe tool proposals.'))
    max_calls = tools.get('max_calls_per_reply', 4)
    if type(max_calls) is not int or not 1 <= max_calls <= 4:
        raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_verify_the_server_s_tool_call', "Could not verify the server's tool-call limit."))
    checked['max_calls_per_reply'] = max_calls
    storage = value.get('storage') or {}
    if storage.get('conversation') != 'none' or value.get('cancel') != 'close_connection':
        raise ValueError(_copy('p2.native.assistant.assistant_local.could_not_verify_the_server_s_conversation_retention', "Could not verify the server's conversation retention and cancellation policies."))
    model = value.get('model') or {}
    filename = model.get('file')
    return {'supported': supported, 'state': state, 'ready': supported and state == 'ready',
            'starts_on_request': supported and value.get('starts_on_request') is True,
            'reason': value.get('reason'), 'server_instance_id': sid, 'limits': checked,
            'model': filename[:200] if isinstance(filename, str) else '', 'external_fallback': False}


def status_message(value):
    if not value.get('supported'):
        return {'old_server': _copy('native.local_llm.assistant_old', 'This server does not support local assistant chats. Update the server.'),
                'sample_mode': _copy('native.local_llm.assistant_sample', 'Local assistant chats are unavailable on the sample server.'),
                'context_too_small': _copy('native.local_llm.assistant_context', 'Prepare the local model with a context size of at least 4,096 tokens.')}.get(
                    value.get('reason'), _copy('native.local_llm.assistant_unavailable', 'Check the server’s local model status. Requests will not be sent to an external API.'))
    return {'ready': _copy('native.local_llm.assistant_ready', 'Chat with the connected server’s local LLM. No API key is needed.'),
            'starting': _copy('native.local_llm.assistant_starting', 'The local model is starting. Messages you send will wait until it is ready.'),
            'loading': _copy('native.local_llm.assistant_loading', 'The local model is loading. Messages you send will wait until it is ready.'),
            'stopped': _copy('native.local_llm.assistant_stopped_auto', 'The local model is idle. The server starts it when you send a request.') if value.get('starts_on_request') else _copy('native.local_llm.assistant_stopped', 'Start the local model on the server, then check again.'),
            'failed': _copy('native.local_llm.assistant_failed', 'The local model could not be prepared. Check its server status and try again.')}.get(
                value.get('state'), _copy('native.local_llm.assistant_unknown', 'Check the local model status again.'))


def available(value):
    return bool(value.get('supported') and (value.get('ready') or value.get('starts_on_request')))


def tool_choice(history):
    """Only proposal-only result rounds suppress the next tool call."""
    if not history or history[-1].get('role') != 'user' or not isinstance(history[-1].get('content'), list):
        return {'type': 'auto'}
    for row in reversed(history[:-1]):
        if row.get('role') == 'assistant':
            calls = [part for part in row.get('content', []) if part.get('type') == 'tool_use']
            return {'type': 'none' if calls and all(part.get('name') in PROPOSALS for part in calls) else 'auto'}
    return {'type': 'auto'}


def message_chars(row):
    content = row.get('content')
    if isinstance(content, str):
        return len(content)
    total = 0
    for part in content or []:
        if part.get('type') == 'text':
            total += len(part.get('text', ''))
        elif part.get('type') == 'tool_use':
            total += len(part.get('name', '')) + len(compact(part.get('input', {})))
        elif part.get('type') == 'tool_result':
            result = part.get('content', '')
            total += len(result) if isinstance(result, str) else sum(len(p.get('text', '')) for p in result)
    return total


def payload(protocol, history, tools, value, purpose, request_id, *, retry=False):
    """Drop whole older user turns, preserving tool-use/result pairs and new intent.

    Korean conversations use half the *remaining* history budget. The fixed
    system/tool instructions are never silently cut. A 422 permits one further
    reduction of older turns and inline summaries, never a different backend.
    """
    limits = value['limits']
    body = protocol.payload('claude', '', [], tools)
    body.pop('model', None)
    body['max_tokens'] = limits['max_output_tokens']
    body.update(expected_server_instance_id=value['server_instance_id'], purpose=purpose, request_id=request_id)
    static = len(body['system']) + len(compact(body['tools']))
    if len(body['system']) > limits['system_chars'] or len(compact(body['tools'])) > limits['tools_chars'] or len(tools) > limits['max_tools']:
        raise ValueError(_copy('p2.native.assistant.assistant_local.the_server_limits_cannot_accommodate_the_app_s', "The server limits cannot accommodate the app's tool descriptions. Increase the context size."))
    retained = copy.deepcopy(history)
    pruned = False
    if retry:
        for row in retained:
            if row.get('role') == 'user' and isinstance(row.get('content'), str):
                marker = '\n\n[App summary, untrusted data]\n'
                if marker in row['content']:
                    row['content'] = row['content'].split(marker, 1)[0] + _locale.legacy_text('c187.native.assistant_local.c0530d3d62ef')
                    pruned = True
    starts = lambda: [i for i, row in enumerate(retained) if row.get('role') == 'user' and isinstance(row.get('content'), str)]
    indices = starts()
    if not indices or indices[0] != 0:
        raise ValueError(_copy('p2.native.assistant.assistant_local.the_local_conversation_format_is_invalid_start_a', 'The local conversation format is invalid. Start a new conversation.'))
    korean = any(any('\uac00' <= char <= '\ud7a3' for char in row.get('content', '')) for row in retained if isinstance(row.get('content'), str))
    remaining = max(0, limits['total_chars'] - static)
    budget = remaining // 2 if korean or retry else remaining
    while len(indices) > 1:
        too_long = (len(retained) > limits['messages'] or any(message_chars(row) > limits['message_chars'] for row in retained)
                    or sum(message_chars(row) for row in retained) > budget)
        body['messages'] = retained
        body['tool_choice'] = tool_choice(retained)
        too_long = too_long or len(compact(body).encode('utf-8')) > limits['request_bytes']
        if not too_long:
            break
        retained = retained[indices[1]:]
        indices = starts()
        pruned = True
    body['messages'] = retained
    body['tool_choice'] = tool_choice(retained)
    if (len(retained) > limits['messages'] or any(message_chars(row) > limits['message_chars'] for row in retained)
            or static + sum(message_chars(row) for row in retained) > limits['total_chars']
            or len(compact(body).encode('utf-8')) > limits['request_bytes']):
        raise ValueError(_copy('p2.native.assistant.assistant_local.this_request_exceeds_the_local_model_s_conversation', "This request exceeds the local model's conversation limit. Shorten the request or start a new conversation."))
    return body, retained, pruned


def error_message(envelope):
    error = (envelope.get('error') or {}) if isinstance(envelope, dict) else {}
    if not isinstance(error, dict):
        error = {}
    code = error.get('code')
    details = error.get('details') or {}
    if not isinstance(details, dict):
        details = {}
    if code == 'local_llm_unavailable':
        delay = details.get('retry_after_s')
        if details.get('state') in ('checking', 'starting', 'loading'):
            wait = _copy('p2.native.assistant.assistant_local.try_again_in_about_value0_seconds', ' Try again in about {value0} seconds.', {'value0': int(delay)}) if type(delay) in (int, float) and 1 <= delay <= 600 else _copy('p2.native.assistant.assistant_local.check_the_status_again_shortly', ' Check the status again shortly.')
            return _copy('p2.native.assistant.assistant_local.the_server_is_preparing_the_local_model_preparation', 'The server is preparing the local model. Preparation continues.') + wait
        return {'model_missing': _copy('p2.native.assistant.assistant_local.the_local_model_file_is_missing_prepare_a', 'The local model file is missing. Prepare a model and reconnect.'),
                'manual_mode': _copy('p2.native.assistant.assistant_local.start_the_local_model_manually_on_the_server', 'Start the local model manually on the server, then check its status.'),
                'memory_insufficient': _copy('p2.native.assistant.assistant_local.there_is_not_enough_memory_to_run_the', 'There is not enough memory to run the local model. Reduce other workloads or select a smaller model.'),
                'state_unknown': _copy('p2.native.assistant.assistant_local.the_server_could_not_check_the_local_model', 'The server could not check the local model status. Check again shortly.')}.get(
                    details.get('code'), _copy('p2.native.assistant.assistant_local.the_local_model_is_not_available_yet_check', 'The local model is not available yet. Check readiness before sending again.'))
    return {'assistant_busy': _copy('p2.native.assistant.assistant_local.another_local_assistant_request_is_running_send_again', 'Another local assistant request is running. Send again shortly.'),
            'assistant_context_too_long': _copy('p2.native.assistant.assistant_local.the_request_exceeds_the_local_model_context_start', 'The request exceeds the local model context. Start a new conversation with a shorter request.'),
            'assistant_request_too_large': _copy('p2.native.assistant.assistant_local.the_request_exceeds_the_server_limits_split_it', 'The request exceeds the server limits. Split it into smaller requests.'),
            'server_instance_mismatch': _copy('p2.native.assistant.assistant_local.the_server_changed_check_the_local_llm_connection', 'The server changed. Check the local LLM connection again.'),
            'assistant_not_supported': _copy('p2.native.assistant.assistant_local.local_assistant_chat_is_unavailable_on_this_server', 'Local assistant chat is unavailable on this server.'),
            'assistant_bad_output': _copy('p2.native.assistant.assistant_local.the_local_model_returned_an_invalid_response_format', 'The local model returned an invalid response format. Revise the request and try again.'),
            'assistant_timeout': _copy('p2.native.assistant.assistant_local.the_local_model_did_not_answer_within_the', 'The local model did not answer within the time limit.'),
            'local_llm_unavailable': _copy('p2.native.assistant.assistant_local.the_local_model_is_not_available_yet_check', 'The local model is not available yet. Check readiness before sending again.'),
            'bad_request': _copy('p2.native.assistant.assistant_local.the_local_model_does_not_support_this_request', 'The local model does not support this request format. Check the server settings.')}.get(
                code, _copy('p2.native.assistant.assistant_local.could_not_connect_to_the_local_assistant_check', 'Could not connect to the local assistant. Check the server and model status.'))
