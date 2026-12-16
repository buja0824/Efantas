"""Native desktop preferences; separate from connections and pending commands."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QSpinBox, QVBoxLayout

_locale_spec = importlib.util.spec_from_file_location('app_locale', Path(__file__).with_name('app_locale.py'))
app_locale = importlib.util.module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(app_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return app_locale.text(key, values, locale=locale, fallback=fallback)

def installation_snapshot():
    spec=importlib.util.spec_from_file_location('installation',Path(__file__).with_name('installation.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.snapshot()


SLLM_DEFAULTS = {'request_server': 'on_demand', 'analysis_device': 'on_demand', 'idle_minutes': 10}


def installer_language(data_dir):
    """Installer choice seeds first use; saved app preferences always take priority.

    Without a valid installer choice, the first run follows the system language (app_locale.system_language).
    """
    try:
        with (Path(data_dir) / 'installer-language.json').open(encoding='utf-8') as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return app_locale.system_language()
        value = json.loads(raw)
        if isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 1:
            return app_locale.validate_language(value.get('language'))
    except (OSError, ValueError):
        pass
    return app_locale.system_language()


def validate_sllm_preferences(value):
    """Local preferences only. Never an assertion of server policy application."""
    if not isinstance(value, dict) or set(value) != set(SLLM_DEFAULTS):
        raise ValueError(_copy('p2.native.shell.settings.choose_the_sllm_startup_mode_again_d0da6c', 'Choose the sLLM startup mode again.'))
    for target in ('request_server', 'analysis_device'):
        if value[target] not in ('on_demand', 'on_connect', 'manual'):
            raise ValueError(_copy('p2.native.shell.settings.this_sllm_startup_mode_is_not_supported_3501eb', 'This sLLM startup mode is not supported.'))
    if type(value['idle_minutes']) is not int or not 0 <= value['idle_minutes'] <= 120:
        raise ValueError(_copy('p2.native.shell.settings.enter_an_idle_shutdown_delay_from_0_to_120_minutes_cd1b46', 'Enter an idle shutdown delay from 0 to 120 minutes.'))
    return dict(value)


CLOSE_ACTIONS = ('', 'minimize', 'quit')


class DesktopSettings:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'desktop.json'
        self.zoom = 100
        self.geometry = ''
        self.term_help = True
        self.motion = True
        self.language = installer_language(data_dir)
        self.term_help_delay = 1500
        self.sllm_preferences = dict(SLLM_DEFAULTS)
        # What the window's close button does when no work is running: '' asks each time.
        self.close_action = ''
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(value, dict) or value.get('version') != 1:
                return
            zoom = value.get('zoom')
            if type(zoom) is int and 70 <= zoom <= 150:
                self.zoom = zoom
            geometry = value.get('geometry')
            if isinstance(geometry, str) and len(geometry) <= 4096:
                self.geometry = geometry
            if type(value.get('term_help')) is bool:
                self.term_help = value['term_help']
            if type(value.get('motion')) is bool:
                self.motion = value['motion']
            if value.get('language') in app_locale.SUPPORTED:
                self.language = value['language']
            delay = value.get('term_help_delay')
            if type(delay) is int and 500 <= delay <= 10000:
                self.term_help_delay = delay
            if value.get('close_action') in CLOSE_ACTIONS:
                self.close_action = value['close_action']
            if "sllm_preferences" in value:
                self.sllm_preferences = validate_sllm_preferences(value["sllm_preferences"])
        except (OSError, ValueError):
            pass

    def save(self, *, zoom=None, geometry=None, term_help=None, term_help_delay=None, sllm_preferences=None, motion=None, language=None, close_action=None):
        next_language = app_locale.validate_language(self.language if language is None else language)
        next_zoom = self.zoom if zoom is None else zoom
        if type(next_zoom) is not int or not 70 <= next_zoom <= 150:
            raise ValueError(_copy('p2.native.shell.settings.choose_a_screen_scale_from_70_to_150_8193b1', 'Choose a screen scale from 70% to 150%.'))
        next_geometry = self.geometry if geometry is None else geometry
        next_help = self.term_help if term_help is None else term_help
        if type(next_help) is not bool:
            raise ValueError(_copy('p2.native.shell.settings.turn_terminology_help_on_or_off_8ee09d', 'Turn terminology help on or off.'))
        next_motion = self.motion if motion is None else motion
        if type(next_motion) is not bool:
            raise ValueError(_copy('p2.native.shell.settings.turn_screen_effects_on_or_off_891abf', 'Turn screen effects on or off.'))
        next_delay = self.term_help_delay if term_help_delay is None else term_help_delay
        if type(next_delay) is not int or not 500 <= next_delay <= 10000:
            raise ValueError(_copy('p2.native.shell.settings.enter_a_help_delay_from_0_5_to_10_seconds_06a0c7', 'Enter a help delay from 0.5 to 10 seconds.'))
        next_sllm = validate_sllm_preferences(self.sllm_preferences if sllm_preferences is None else sllm_preferences)
        next_close = self.close_action if close_action is None else close_action
        if next_close not in CLOSE_ACTIONS:
            raise ValueError(_copy('p2.native.shell.settings.choose_what_closing_the_window_does', 'Choose what closing the window does.'))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent, prefix='desktop-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({'version': 1, 'zoom': next_zoom, 'geometry': next_geometry, 'term_help': next_help, 'motion': next_motion, 'term_help_delay': next_delay, 'sllm_preferences': next_sllm, 'language': next_language, 'close_action': next_close}, stream)
                stream.write('\n')
            os.replace(temporary, self.path)
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        self.zoom, self.geometry = next_zoom, next_geometry
        self.term_help = next_help
        self.motion = next_motion
        self.term_help_delay = next_delay
        self.sllm_preferences = next_sllm
        self.language = next_language
        self.close_action = next_close


class SettingsClient(QObject):
    """Only local app preferences cross the renderer boundary; no runtime commands."""
    stateChanged = Signal(str)
    connectionRequested = Signal()
    previewRequested = Signal()
    serverInfoRequested = Signal()
    languageChanged = Signal(str)

    @Slot()
    def openPreview(self):
        self.previewRequested.emit()

    @Slot()
    def openWorkspace(self):
        self.connectionRequested.emit()

    @Slot()
    def openServerInfo(self):
        self.serverInfoRequested.emit()

    def __init__(self, settings, apply_zoom, parent=None, version=None):
        super().__init__(parent)
        self.settings = settings
        self.apply_zoom = apply_zoom
        self.version = version if version is not None else _copy('installation.development', 'Development', locale=settings.language)
        app_locale.set_language(settings.language)

    def publish(self, error=''):
        self.stateChanged.emit(json.dumps({'term_help': self.settings.term_help,
                                          'motion': self.settings.motion,
                                          'language': self.settings.language,
                                          'term_help_delay': self.settings.term_help_delay,
                                          'sllm_preferences': self.settings.sllm_preferences,
                                          'close_action': self.settings.close_action,
                                          'zoom': self.settings.zoom, 'error': error, 'app_version':self.version, 'installation':installation_snapshot()}))

    @Slot()
    def refresh(self):
        self.publish()

    @Slot(str)
    def update(self, raw):
        try:
            if len(raw) > 256:
                raise ValueError(_copy('p2.native.shell.settings.the_settings_request_is_too_large_701810', 'The settings request is too large.'))
            value = json.loads(raw)
            if not isinstance(value, dict) or len(value) != 1 or not set(value) <= {'term_help', 'zoom', 'term_help_delay', 'sllm_preferences', 'motion', 'language', 'close_action'}:
                raise ValueError(_copy('p2.native.shell.settings.this_app_setting_is_not_supported_556cae', 'This app setting is not supported.'))
            if 'term_help' in value and type(value['term_help']) is not bool:
                raise ValueError(_copy('p2.native.shell.settings.turn_terminology_help_on_or_off_8ee09d', 'Turn terminology help on or off.'))
            if 'zoom' in value and (type(value['zoom']) is not int or not 70 <= value['zoom'] <= 150):
                raise ValueError(_copy('p2.native.shell.settings.choose_a_screen_scale_from_70_to_150_8193b1', 'Choose a screen scale from 70% to 150%.'))
            if 'sllm_preferences' in value:
                validate_sllm_preferences(value['sllm_preferences'])
            if 'close_action' in value and value['close_action'] not in CLOSE_ACTIONS:
                raise ValueError(_copy('p2.native.shell.settings.choose_what_closing_the_window_does', 'Choose what closing the window does.'))
            if 'language' in value:
                app_locale.validate_language(value['language'])
            previous_language = self.settings.language
            self.settings.save(**value)
        except (OSError, ValueError):
            self.publish(app_locale.text('settings.save_error_permission', locale=self.settings.language))
            return
        app_locale.set_language(self.settings.language)
        if self.settings.language != previous_language:
            self.languageChanged.emit(self.settings.language)
        self.apply_zoom(self.settings.zoom / 100)
        self.publish()


class SettingsDialog(QDialog):
    def __init__(self, settings, connection, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.tr_text = lambda key: app_locale.text(key, locale=settings.language)
        self.setWindowTitle('Efantas | '+self.tr_text('settings.heading'))
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.language = QComboBox()
        for code, entry in app_locale.catalog()['languages'].items():
            self.language.addItem(entry['label'], code)
        self.language.setCurrentIndex(self.language.findData(settings.language))
        form.addRow(self.tr_text('settings.language_label'), self.language)
        self.zoom = QSpinBox()
        self.zoom.setRange(70, 150)
        self.zoom.setSingleStep(10)
        self.zoom.setSuffix('%')
        self.zoom.setValue(settings.zoom)
        form.addRow(self.tr_text('settings.zoom'), self.zoom)
        self.term_help = QCheckBox(self.tr_text('settings.help_enable'))
        self.term_help.setChecked(settings.term_help)
        form.addRow(self.tr_text('settings.help_heading'), self.term_help)
        self.motion = QCheckBox(self.tr_text('settings.motion_enable'))
        self.motion.setChecked(settings.motion)
        form.addRow(self.tr_text('settings.motion_heading'), self.motion)
        self.delay = QDoubleSpinBox()
        self.delay.setRange(0.5, 10)
        self.delay.setDecimals(1)
        self.delay.setSingleStep(0.5)
        self.delay.setSuffix(self.tr_text('role_steps.unit.seconds') if settings.language=='ko' else ' s')
        self.delay.setValue(settings.term_help_delay / 1000)
        form.addRow(self.tr_text('settings.help_delay'), self.delay)
        for label, text in [(self.tr_text('settings.current_connection'), connection), (self.tr_text('settings.data_location'), str(settings.path.parent))]:
            value = QLabel(text)
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label, value)
        layout.addLayout(form)
        installed = installation_snapshot()
        info = QLabel(_copy('p2.native.shell.settings.installed_components_589aad', 'Installed components: ')+(' / '.join(i['label']+' '+i['version'] for i in installed['items']) or installed['empty'])+'\n'+installed['note'])
        info.setWordWrap(True);layout.addWidget(info)
        note = QLabel(_copy('p2.native.shell.settings.choose_the_layout_and_step_guide_from_the_left_menu_window_f74b0e', 'Choose the layout and step guide from the left menu.\nWindow size, position and screen scale are remembered for the next launch.\nChoose server connections and enabled features from App → Change workspace.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color:#a33c26')
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(self.tr_text('settings.save'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(self.tr_text('settings.cancel'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        try:
            self.settings.save(zoom=self.zoom.value(), term_help=self.term_help.isChecked(), term_help_delay=round(self.delay.value()*1000), motion=self.motion.isChecked(), language=self.language.currentData())
        except (OSError, ValueError) as error:
            self.error.setText(self.tr_text('settings.save_error'))
            return
        app_locale.set_language(self.settings.language)
        super().accept()
