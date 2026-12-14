"""Offline app language catalog and request language, independent of server state."""
from __future__ import annotations

from functools import lru_cache
from collections import OrderedDict
import json
import os
from pathlib import Path
import re
import sys
from threading import RLock
from types import ModuleType

# Native modules load this file under different names. Share parsed immutable-in-use
# bundle data in one process cache; UI language and request state remain separate.
_shared_candidate = ModuleType('_efantas_locale_bundle_cache_v1')
_shared_candidate.entries = OrderedDict()
_shared_candidate.lock = RLock()
_shared_candidate.generation = 0
_shared = sys.modules.setdefault(_shared_candidate.__name__, _shared_candidate)
del _shared_candidate

SUPPORTED = ('ko', 'en')
SOURCE_LANGUAGE = 'en'


def korean_locale(value):
    """A POSIX locale name for Korean: ko, ko_<territory>, ko.<codeset>, ko@<modifier>, or glibc's korean alias.

    Case-sensitive, as the shell copies of this rule (ko|ko_*|ko.*|ko@*|korean|korean.*) are; Konkani (kok_IN) is not Korean.
    """
    return value in ('ko', 'korean') or value.startswith(('ko_', 'ko.', 'ko@', 'korean.'))


def system_language(environ=None):
    """First-run language: Korean when the system language is Korean, otherwise English.

    The same rule as the Linux installer header: the first of LC_ALL, LC_MESSAGES and LANG that is set decides.
    A language saved in the app or chosen in an installer always comes first (settings.DesktopSettings).
    On Windows these are usually unset, so the installer's choice decides there.
    """
    env = os.environ if environ is None else environ
    for name in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = env.get(name)
        if isinstance(value, str) and value:
            return 'ko' if korean_locale(value) else 'en'
    return 'en'
# String.prototype.trim() in the renderer uses ECMAScript WhiteSpace and
# LineTerminator characters, not Python's broader Unicode whitespace rules.
_ECMASCRIPT_WHITESPACE = '\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'


def language(value=None):
    """Read the app property at request time; unsupported languages fall back to Korean.

    The app sets the property at startup, before the splash (launch.main), from DesktopSettings: the saved
    language, or system_language() on first run. This fallback only applies without a running app (unit tests).
    """
    if value is None:
        try:
            from PySide6.QtCore import QCoreApplication
            app = QCoreApplication.instance()
            value = app.property('efantas_app_language') if app else None
        except ImportError:
            value = None
    return value if isinstance(value, str) and value in SUPPORTED else 'ko'


def validate_language(value):
    if not isinstance(value, str) or value not in SUPPORTED:
        raise ValueError(text('p2.native.core.unsupported_language', fallback='Unsupported app language.'))
    return value


_QT_TRANSLATOR = None          # the translator this copy installed last (another copy may have removed it since)
_QT_TRANSLATOR_NAME = 'efantas-qt-translation'


def _apply_qt_translation(value):
    """Translate Qt's own dialogs (file picker labels and buttons) to the app language; English is Qt's default.

    The app loads this file under several module names, each copy with its own globals, so the translator in use is
    found on the application by its object name, not kept in _QT_TRANSLATOR: a copy that switches the language also
    removes the one another copy installed. Before, Korean then English in Settings left Qt's own dialogs Korean."""
    global _QT_TRANSLATOR
    try:
        from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator
    except ImportError:
        return
    app = QCoreApplication.instance()
    if not app:
        return
    for installed in app.findChildren(QTranslator, _QT_TRANSLATOR_NAME):
        app.removeTranslator(installed)
        installed.setObjectName('')
        installed.deleteLater()
    _QT_TRANSLATOR = None
    if value == 'en':
        return
    translator = QTranslator(app)
    translator.setObjectName(_QT_TRANSLATOR_NAME)
    if translator.load('qtbase_' + value, QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
        _QT_TRANSLATOR = translator
    else:
        translator.setObjectName('')
        translator.deleteLater()


def set_language(value):
    value = validate_language(value)
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance()
    if app:
        app.setProperty('efantas_app_language', value)
        _apply_qt_translation(value)
    return value


def request_headers(value=None):
    return {'Accept-Language': language(value)}


def response_language(headers):
    """Report server language without claiming the server translated every field."""
    if not isinstance(headers, dict):
        return None
    value = next((v for k, v in headers.items() if str(k).lower() == 'content-language'), None)
    if not isinstance(value, str) or len(value) > 128:
        return None
    value = value.split(',')[0].strip()
    return value if language_tag(value) else None


def language_tag(value):
    """Bound presentation-only language tags; never display arbitrary headers."""
    return (isinstance(value, str) and len(value) <= 32
            and re.fullmatch(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}', value) is not None)


def server_language_codes(value):
    """Read only codes from the v1 capabilities language advertisement."""
    if (not isinstance(value, dict) or value.get('request_header') != 'Accept-Language'
            or value.get('response_header') != 'Content-Language'):
        return None
    rows = value.get('languages')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        return None
    codes = [row.get('language') if isinstance(row, dict) else None for row in rows]
    if any(not language_tag(code) for code in codes) or len(set(codes)) != len(codes):
        return None
    return codes


def _read_language(base, code):
    """Parse the fixed local data wrapper as JSON; never execute JavaScript."""
    prefix = f'globalThis.EfantasLocale_{code} = '
    raw = (base / 'locales' / f'{code}.js').read_text(encoding='utf-8').strip(_ECMASCRIPT_WHITESPACE)
    if not raw.startswith(prefix) or not raw.endswith(';'):
        raise ValueError(f'Invalid app locale wrapper: {code}')
    value = json.loads(raw[len(prefix):-1])
    required = {'version', 'language', 'metadata', 'messages'}
    allowed = required | ({'legacy'} if code == 'ko' else set())
    if (not isinstance(value, dict) or not required <= set(value) or set(value) - allowed
            or type(value.get('version')) not in (int, float)
            or value['version'] != 1 or value.get('language') != code):
        raise ValueError(f'Invalid app locale data: {code}')
    metadata, messages = value.get('metadata'), value.get('messages')
    if (not isinstance(metadata, dict)
            or set(metadata) - {'label', 'locale', 'coverage', 'reviewed', 'attribution'}
            or any(not isinstance(metadata.get(key), str) or not metadata[key].strip(_ECMASCRIPT_WHITESPACE)
                   for key in ('label', 'locale', 'coverage'))
            or not isinstance(metadata.get('reviewed'), bool)
            or ('attribution' in metadata and not isinstance(metadata['attribution'], str))):
        raise ValueError(f'Invalid app locale metadata: {code}')
    if (not isinstance(messages, dict)
            or code == SOURCE_LANGUAGE and not messages
            or any(not isinstance(key, str) or not key or key != key.strip(_ECMASCRIPT_WHITESPACE)
                   or key in {'__proto__', 'prototype', 'constructor'}
                   or not isinstance(text, str) or not text.strip(_ECMASCRIPT_WHITESPACE)
                   for key, text in messages.items())):
        raise ValueError(f'Invalid app locale messages: {code}')
    if 'legacy' in value:
        legacy = value['legacy']
        if (not isinstance(legacy, dict)
                or any(not isinstance(key, str) or re.fullmatch(r'[a-z][a-z0-9_.]*', key) is None
                       or key in {'__proto__', 'prototype', 'constructor'}
                       or not isinstance(text, str) or not text.strip(_ECMASCRIPT_WHITESPACE)
                       for key, text in legacy.items())):
            raise ValueError(f'Invalid app legacy source data: {code}')
    return value


def _load_bundle(base):
    """Load source or bundled UI data. English owns IDs; translations may omit IDs."""
    base = Path(base)
    sources = {code: _read_language(base, code) for code in SUPPORTED}
    source_messages = sources[SOURCE_LANGUAGE]['messages']
    if any(key not in source_messages for code in SUPPORTED if code != SOURCE_LANGUAGE
           for key in sources[code]['messages']):
        raise ValueError('App translation contains an unknown source message')
    catalog_value = {
        'version': 1,
        'sourceLanguage': SOURCE_LANGUAGE,
        'languages': {code: sources[code]['metadata'] for code in SUPPORTED},
        'messages': {key: {code: sources[code]['messages'][key] for code in SUPPORTED
                           if key in sources[code]['messages']}
                     for key in source_messages},
    }
    return catalog_value, sources['ko'].get('legacy', {})


def load_catalog(base):
    """Validate explicit build/test input afresh, without runtime cache reuse."""
    return _load_bundle(base)[0]


@lru_cache(maxsize=4)
def _source_base(filename):
    return Path(filename).resolve().parents[1] / 'ops_web' / 'static' / 'desktop'


def _base():
    return (Path(sys._MEIPASS) / 'desktop-ui' if getattr(sys, 'frozen', False)
            else _source_base(__file__))


@lru_cache(maxsize=16)
def _resolved_base(base, generation):
    # A clear from any alias invalidates these inexpensive per-module keys too.
    return str(Path(base).resolve())


def _cached_bundle(base):
    key = _resolved_base(base, _shared.generation)
    value = _shared.entries.get(key)
    if value is not None:
        return value
    with _shared.lock:
        if key not in _shared.entries:
            # Failed validation is never cached. Both language files are required.
            _shared.entries[key] = _load_bundle(Path(key))
            # Bound distinct runtime bundles; hot reads do not alter shared state.
            while len(_shared.entries) > 4:
                _shared.entries.popitem(last=False)
        return _shared.entries[key]


def _clear_bundle_cache():
    with _shared.lock:
        _shared.entries.clear()
        _shared.generation += 1


def catalog():
    return _cached_bundle(_base())[0]


def _legacy_catalog(base):
    return _cached_bundle(base)[1]


catalog.cache_clear = _clear_bundle_cache
_legacy_catalog.cache_clear = _clear_bundle_cache


def legacy_text(key):
    """Read fixed historical Korean wire text; never translate or interpolate."""
    if not isinstance(key, str):
        return None
    return _legacy_catalog(_base()).get(key)


def text(key, values=None, locale=None, fallback=None):
    rows = catalog()['messages'].get(key, {})
    template = rows.get(language(locale), rows.get('en', rows.get('ko', fallback or key)))
    return re.sub(r'\{([a-zA-Z0-9_]+)\}',
                  lambda match: str((values or {}).get(match[1], match[0])), template)
