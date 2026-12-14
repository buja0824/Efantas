"""Keep Qt preferences, file-dialog history and app discovery in test storage."""
from __future__ import annotations

import json
import os
from pathlib import Path


def isolate_qt_paths(root):
    """Call before QApplication; never read or replace the real user's Qt files."""
    root = Path(root).resolve()
    paths = {'HOME': root / 'home', 'XDG_CONFIG_HOME': root / 'config',
             'XDG_CACHE_HOME': root / 'cache', 'XDG_DATA_HOME': root / 'data',
             'XDG_RUNTIME_DIR': root / 'runtime', 'EFANTAS_HOME': root / 'efantas'}
    for key, path in paths.items():
        path.mkdir(parents=True, exist_ok=True)
        if key == 'XDG_RUNTIME_DIR':
            path.chmod(0o700)
        os.environ[key] = str(path)
    os.environ['EFANTAS_NO_ENV_FILES'] = '1'
    os.environ['EFANTAS_EXTRA_MODELS'] = str(root / 'efantas' / 'extra_detectors.json')
    # Qt can cache the platform path before a test changes its environment.
    # Pin QSettings as well so QFileDialog's QtProject settings stay disposable.
    from PySide6.QtCore import QSettings
    for fmt in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):
        for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
            QSettings.setPath(fmt, scope, str(root / 'config'))
    return paths


def korean_profile(directory):
    """Seed a fresh app profile with Korean, as the Korean installer choice would; return the folder.

    The first run follows the system language and test environments are often
    C.UTF-8, so a smoke written for the Korean app says so before it opens PreviewWindow. DesktopSettings starts from a
    valid installer marker and a valid language in desktop.json replaces it, so a profile with either is already a choice
    and is left as it is; a missing or invalid marker is replaced with the Korean one.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    def saved_language():
        try:
            value = json.loads((directory / 'desktop.json').read_text(encoding='utf-8'))
            return isinstance(value, dict) and value.get('version') == 1 and value.get('language') in ('ko', 'en')
        except (OSError, ValueError, RecursionError):
            return False
    def installer_choice():
        try:
            with (directory / 'installer-language.json').open(encoding='utf-8') as stream:
                raw = stream.read(4097)
            value = json.loads(raw) if len(raw) <= 4096 else None
            return (isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 1
                    and value.get('language') in ('ko', 'en'))
        except (OSError, ValueError, RecursionError):
            return False
    if not saved_language() and not installer_choice():
        (directory / 'installer-language.json').write_text('{"version":1,"language":"ko"}\n', encoding='utf-8')
    return directory


def app_language_state(locale):
    """The process-wide app language a window may change, taken before the window for restore_app_language: the
    efantas_app_language property and the files of the Qt translators app_locale installed (found by their object name,
    as app_locale finds them). The two are kept apart, so a start where they do not match (the property with no
    translator) is given back as it was."""
    from PySide6.QtCore import QCoreApplication, QTranslator
    app = QCoreApplication.instance()
    return (app.property('efantas_app_language'),
            tuple(translator.filePath() for translator in app.findChildren(QTranslator, locale._QT_TRANSLATOR_NAME)))


def restore_app_language(locale, previous):
    """Give back the process-wide app language a window set, as app_language_state recorded it: the property and
    app_locale's Qt translators (none for English, Qt's own). Translators other code installed are left alone, as
    app_locale leaves them, but app_locale's come back in front of them (searched first), whatever the order was before
    (Qt lists no installed order); that matters only when two translate the same text. Every recorded file is loaded
    before anything changes: one that does not load again (a translator loaded from memory has no file) raises with
    the language as the window left it."""
    from PySide6.QtCore import QCoreApplication, QEvent, QTranslator
    app = QCoreApplication.instance()
    language, files = previous
    loaded = []
    for path in files:
        loaded.append(QTranslator(app))
        if not loaded[-1].load(path):
            for translator in loaded:
                translator.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            raise RuntimeError('the Qt translation the test started with does not load again: ' + repr(path))
    locale._apply_qt_translation('en')          # takes out the ones app_locale installed, by their object name
    for translator in loaded:                   # named only now, so the line above does not take them out too
        translator.setObjectName(locale._QT_TRANSLATOR_NAME)
        app.installTranslator(translator)
    app.setProperty('efantas_app_language', language)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
