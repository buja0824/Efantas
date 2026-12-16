"""Read-only, bounded server LLM measurements for native app model selection.

These results describe the server's Chat Completions pipeline. They do not
certify the desktop's native provider protocols or tool calling.
"""
from datetime import date
import json
import math
import os
from pathlib import Path
import re
import stat



from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

MAX_BYTES = 1024 * 1024
PROVIDERS = {'openai': 'OpenAI', 'gemini': 'Gemini', 'claude': 'Claude'}
LEVELS = {'verified': 'Compatibility verified', 'usable': 'Usable',
          'not_recommended': 'Not recommended', 'failed': 'Failed'}
LEVEL_KEYS = {'verified': 'p2.native.assistant.llm_compatibility.compatibility_verified', 'usable': 'p2.native.assistant.llm_compatibility.usable', 'not_recommended': 'p2.native.assistant.llm_compatibility.not_recommended', 'failed': 'local_models.failed'}
LEVEL_ORDER = {'verified': 0, 'usable': 1, 'not_recommended': 2, 'failed': 3}
SCOPE_NOTE = ("These measurements use the server's Chat Completions endpoint. The app's native APIs and tool calling require separate checks. Selecting a model does not apply the server settings or measured reasoning effort.")


def _level(code):
    return _copy(LEVEL_KEYS[code], LEVELS[code])


def _scope_note():
    return _copy('p2.native.assistant.llm_compatibility.these_measurements_use_the_server_s_chat_completions', SCOPE_NOTE)


def registry_paths():
    here = Path(__file__).resolve().parent
    return (here / 'llm-data' / 'llm_verified.json',
            here.parent / 'pc_tools' / 'llm_verified.json')


def _number(value, maximum):
    return (type(value) in (int, float) and 0 <= value <= maximum
            and math.isfinite(value))


def _score(value):
    if not isinstance(value, dict):
        return None
    passed, total = value.get('passed'), value.get('total')
    if (type(passed) is not int or type(total) is not int
            or not 0 <= passed <= total <= 10000 or total == 0):
        return None
    result = {'passed': passed, 'total': total}
    if _number(value.get('avg_s'), 86400):
        result['avg_s'] = value['avg_s']
    return result


def _entry(value):
    if not isinstance(value, dict) or value.get('kind') != 'external':
        return None
    if value.get('retired'):
        # The provider shut this model ID down or now answers it with another
        # model. The record stays for history; the app does not offer it.
        return None
    provider = value.get('provider')
    provider = 'claude' if provider == 'anthropic' else provider
    model, level = value.get('model'), value.get('level')
    if (not isinstance(provider, str) or provider not in PROVIDERS or not isinstance(model, str)
            or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,120}', model)
            or not isinstance(level, str) or level not in LEVELS):
        return None
    measured = value.get('date')
    try:
        if not isinstance(measured, str) or len(measured) != 10:
            return None
        date.fromisoformat(measured)
    except ValueError:
        return None
    # Only fields from the public measurement schema can reach a label. Raw
    # failures, arbitrary settings and unexpected fields are not displayed.
    interface = value.get('interface')
    if (not isinstance(interface, str) or not 1 <= len(interface) <= 180
            or not all(char.isprintable() for char in interface)):
        return None
    interpret, compat = _score(value.get('interpret')), _score(value.get('compat'))
    if interpret is None or compat is None:
        return None
    settings = value.get('settings')
    if not isinstance(settings, dict):
        return None
    effort = settings.get('reasoning_effort')
    if effort is not None and (not isinstance(effort, str)
                               or effort not in ('none', 'minimal', 'low', 'medium', 'high', 'xhigh')):
        return None
    result = {'provider': provider, 'model': model, 'level': level, 'date': measured,
              'interface': interface.replace('—', ':'), 'interpret': interpret,
              'compat': compat, 'effort': effort}
    pipeline = value.get('pipeline')
    if isinstance(pipeline, str) and re.fullmatch(r'[a-f0-9]{7,40}', pipeline):
        result['pipeline'] = pipeline
    cost = value.get('cost_usd')
    if isinstance(cost, dict) and _number(cost.get('per_interpret'), 10000):
        result['cost_per_interpret'] = cost['per_interpret']
    return result


def load_registry(path=None):
    """Missing/invalid files are an empty record, never a compatibility pass.

    No API requests, directory scans, .env reads or writes take place here.
    Nonblocking open plus fstat prevents a FIFO from hanging the settings UI.
    """
    paths = (Path(path),) if path is not None else registry_paths()
    for candidate in paths:
        try:
            descriptor = os.open(candidate, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0)
                                 | getattr(os, 'O_CLOEXEC', 0))
            with os.fdopen(descriptor, 'rb') as source:
                if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                    return []
                raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return []
            data = json.loads(raw.decode('utf-8-sig'))
            if not isinstance(data, dict) or not isinstance(data.get('entries'), list):
                return []
            if len(data['entries']) > 1000:
                return []
            records = [record for value in data['entries'] if (record := _entry(value)) is not None]
            return sorted(records, key=lambda record: (LEVEL_ORDER[record['level']],
                                                       record['provider'], record['model'], record['date']))
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError):
            return []
    return []


def model_choices(records, provider, default=None, details=False):
    """One choice per model; multiple measured settings remain in its details.

    details=True adds the latest measurement date and marks the app's default model for the provider."""
    models = {}
    for record in records:
        if record['provider'] == provider:
            models.setdefault(record['model'], []).append(record)
    result = []
    for model, rows in models.items():
        levels = list(dict.fromkeys(_level(row['level']) for row in rows))
        title = model + _copy('p2.native.assistant.llm_compatibility.server', ' : server ') + ' / '.join(levels)
        if len(rows) > 1:
            title += _copy('p2.native.assistant.llm_compatibility.value0_records', ' ({value0} records)', {'value0': len(rows)})
        if details:
            title += _copy('p2.native.assistant.llm_compatibility.measured_on_short', ' · measured {date}', {'date': max(row['date'] for row in rows)})
            if default and model == default:
                title += _copy('p2.native.assistant.llm_compatibility.default_mark', ' · default')
        result.append((model, title))
    if details and default:
        result.sort(key=lambda choice: choice[0] != default)
    return result


def describe(records, provider, model):
    rows = [record for record in records
            if record['provider'] == provider and record['model'] == model]
    if not rows:
        return _copy('p2.native.assistant.llm_compatibility.no_server_measurements_are_available_for_this_model', 'No server measurements are available for this model. You can enter its model ID directly.\n') + _scope_note()
    lines = [PROVIDERS[provider] + ' : ' + model]
    for record in rows[:5]:
        interpret, compat = record['interpret'], record['compat']
        lines.append(_copy('p2.native.assistant.llm_compatibility.server_rating_value0_measured_on_value1', 'Server rating: {value0} | Measured on: {value1}', {'value0': _level(record['level']), 'value1': record['date']}))
        lines.append(_copy('p2.native.assistant.llm_compatibility.request_interpretation_value0_value1_purpose_compatibility_value2_value3', 'Request interpretation: {value0}/{value1} | Purpose compatibility: {value2}/{value3}', {'value0': interpret['passed'], 'value1': interpret['total'], 'value2': compat['passed'], 'value3': compat['total']}))
        if 'avg_s' in interpret:
            lines.append(_copy('p2.native.assistant.llm_compatibility.mean_interpretation_time_value0_s', 'Mean interpretation time: {value0} s', {'value0': format(interpret['avg_s'], 'g')}))
        if 'cost_per_interpret' in record:
            lines.append(_copy('p2.native.assistant.llm_compatibility.estimated_cost_per_interpretation_value0_as_of_the', 'Estimated cost per interpretation: ${value0} (as of the measurement date)', {'value0': format(record['cost_per_interpret'], '.6f')}))
        lines.append(_copy('p2.native.assistant.llm_compatibility.measurement_endpoint', 'Measurement endpoint: ') + record['interface'])
        effort = record['effort'] or _copy('p2.native.assistant.llm_compatibility.not_specified', 'Not specified')
        setting = _copy('p2.native.assistant.llm_compatibility.measured_setting_reasoning_effort', 'Measured setting: reasoning effort ') + effort
        if record.get('pipeline'):
            setting += _copy('p2.native.assistant.llm_compatibility.code', ' | Code ') + record['pipeline']
        lines.append(setting)
    lines.append(_scope_note())
    return '\n'.join(lines)
