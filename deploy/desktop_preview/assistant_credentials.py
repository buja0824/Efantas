"""Explicit, native-only import of one provider's credentials from a chosen file."""
from pathlib import Path
import os
import re
import shlex
import stat

# Sonnet 4.6 remains supported and accepts the named tool choice used for model
# recommendations. Sonnet 5.5 changes that contract; users can choose another ID.


from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

# The OpenAI default is the server's measured default, so choosing OpenAI no longer empties the model field.
DEFAULT_MODELS = {'openai': 'gpt-6-luna', 'claude': 'claude-sonnet-5-5', 'gemini': 'gemini-3.8-flash'}
ALIASES = {
    'openai': (('OPENAI_API_KEY', 'OPENAPI_KEY', 'OPENAIAPI_KEY'), ('OPENAI_MODEL', 'OPENAI_API_MODEL', 'LLM_API_MODEL')),
    'claude': (('ANTHROPIC_API_KEY', 'CLAUDE_API_KEY', 'CLAUDEAPI_KEY'), ('ANTHROPIC_MODEL', 'CLAUDE_MODEL')),
    'gemini': (('GEMINI_API_KEY', 'GEMINIAPI_KEY', 'GOOGLE_API_KEY'), ('GEMINI_MODEL', 'GEMINI_API_MODEL')),
}


def read_profile(path, provider):
    """Never execute/expand dotenv values or import unrelated settings into os.environ.

    The model is only one the file names ('' otherwise), so a key-only file keeps the model the user chose;
    the form applies DEFAULT_MODELS only when both are empty."""
    if provider not in ALIASES:
        raise ValueError(_copy('p2.native.assistant.assistant_credentials.select_a_provider_first', 'Select a provider first.'))
    key_names, model_names = ALIASES[provider]
    try:
        descriptor = os.open(Path(path), os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_CLOEXEC', 0))
        with os.fdopen(descriptor, 'rb') as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise ValueError(_copy('p2.native.assistant.assistant_credentials.select_a_regular_env_file', 'Select a regular .env file.'))
            raw = source.read(65537)
        if len(raw) > 65536:
            raise ValueError(_copy('p2.native.assistant.assistant_credentials.the_settings_file_is_too_large_select_a', 'The settings file is too large. Select a .env file no larger than 64 KB.'))
        lines = raw.decode('utf-8-sig').splitlines()
    except (OSError, UnicodeError):
        raise ValueError(_copy('p2.native.assistant.assistant_credentials.could_not_read_the_settings_file_select_a', 'Could not read the settings file. Select a UTF-8 .env file.')) from None
    values = {}
    for line in lines:
        match = re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=\s*(.*)$', line)
        if not match or match[1] not in key_names + model_names:
            continue
        try:
            parts = shlex.split(match[2], comments=True)
        except ValueError:
            raise ValueError(_copy('p2.native.assistant.assistant_credentials.check_the_quotation_marks_in_the_selected_provider', 'Check the quotation marks in the selected provider settings.')) from None
        if len(parts) > 1:
            raise ValueError(_copy('p2.native.assistant.assistant_credentials.api_keys_and_model_ids_cannot_contain_spaces', 'API keys and model IDs cannot contain spaces.'))
        value = parts[0] if parts else ''
        if value and (len(value) > 1024 or any(ord(c) < 33 or ord(c) > 126 for c in value)
                      or any(c in value for c in '$`')):
            raise ValueError(_copy('p2.native.assistant.assistant_credentials.enter_the_api_key_and_model_id_directly', 'Enter the API key and model ID directly, without variables or commands.'))
        if match[1] in values and values[match[1]] != value:
            raise ValueError(_copy('p2.native.assistant.assistant_credentials.one_setting_has_conflicting_values_check_the_file', 'One setting has conflicting values. Check the file.'))
        values[match[1]] = value
    keys = {values[name] for name in key_names if values.get(name)}
    if not keys:
        raise ValueError(_copy('p2.native.assistant.assistant_credentials.no_key_was_found_for_this_provider_check', 'No key was found for this provider. Check {names}.', {'names': ', '.join(key_names)}))
    if len(keys) != 1:
        raise ValueError(_copy('p2.native.assistant.assistant_credentials.multiple_api_keys_were_found_for_this_provider', 'Multiple API keys were found for this provider. Keep only the intended key or enter it directly.'))
    return {'key': keys.pop(), 'model': next((values[n] for n in model_names if values.get(n)), '')}
