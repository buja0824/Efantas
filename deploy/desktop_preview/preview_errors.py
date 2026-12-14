"""Presentation-only errors shared by automatic and manual search previews.

Classification never retries a request, prepares a model or authorizes a search.
Explicit codes are meaningful only with their documented HTTP status. Codeless
older servers retain the app's existing original-message compatibility.
"""
import re




from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

GUIDANCE = {
    'llm_unreachable': (502, 'preview_llm_unreachable', 'The server could not reach its request interpretation LLM. Open LLM connection and check Server request interpretation. App chat keys and server keys are configured separately. A local sLLM address of 127.0.0.1 refers to the server interpreting the request.'),
    'interpretation_failed': (502, 'preview_interpretation_failed', 'The LLM response could not be processed. Make the request more specific or select another interpretation LLM.'),
    'sllm_not_ready': (503, 'preview_sllm_not_ready', 'The server’s local interpretation LLM is not ready. Check its preparation status before trying again.'),
    'bad_request': (400, 'preview_bad_request', 'The request format is invalid. Review your input before trying again.'),
    'request_empty': (400, 'preview_request_empty', 'Enter what you want to find or the task you want to perform.'),
    'domain_invalid': (400, 'preview_domain_invalid', 'The selected analysis domain is unavailable. Review the domain and its configuration.'),
    'domain_version_mismatch': (409, 'preview_domain_version_mismatch', 'The analysis domain has changed. Create a new execution plan.'),
    'llm_profile_invalid': (400, 'preview_llm_profile_invalid', 'The selected LLM settings are unavailable. In LLM connection, check the request interpretation, result reporting, and server chat settings.'),
}


def _legacy_llm_unreachable(raw):
    """Recognize only the fixed older-server marker, independent of UI language."""
    marker = _locale.legacy_text('preview.llm_unreachable')
    return (isinstance(raw, str) and bool(raw) and isinstance(marker, str)
            and bool(marker.strip()) and marker in raw)


def classify(status, packet):
    has_code = isinstance(packet, dict) and 'code' in packet
    code = packet.get('code') if has_code else None
    raw = packet.get('error') if isinstance(packet, dict) else None
    raw = raw if isinstance(raw, str) else None
    diagnostic = {
        'http_status': status if type(status) is int and 100 <= status <= 599 else None,
        'code_present': has_code,
        'code': code if isinstance(code, str) and re.fullmatch(r'[a-z][a-z0-9_]{0,63}', code) else None,
        'message': raw,
    }
    key = 'preview_failed'
    message = _copy('prompt.native.preview_failed', 'The request could not be interpreted. Review your input and the server error details.')
    unreachable = False
    match = GUIDANCE.get(code) if has_code and isinstance(code, str) else None
    if match and type(status) is int and status == match[0]:
        key, message = match[1:]
        unreachable = code == 'llm_unreachable'
    elif not has_code and raw:
        if _legacy_llm_unreachable(raw):
            _, key, message = GUIDANCE['llm_unreachable']
            unreachable = True
        else:
            key, message = None, raw
    return {'message_key': 'prompt.native.' + key if key else None,
            'message': _copy('prompt.native.' + key, message) if key else message, 'llm_connection_error': unreachable,
            'preview_error': diagnostic}
