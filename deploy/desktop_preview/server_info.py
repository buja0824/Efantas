"""Optional server identity view. Health is a cached observation, not a readiness gate."""
from __future__ import annotations

import json
import math
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout



_locale_spec = spec_from_file_location('efantas_server_info_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec); _locale_spec.loader.exec_module(_locale)

def _ui(key, fallback, values=None, *, locale=None):
    return _locale.text('server_info.' + key, values, locale=locale, fallback=fallback)

def shown(value, *, locale=None):
    if value is None or value == '':
        return _ui('unknown', 'Not available', locale=locale)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def fact_values(data, *, locale=None):
    ui = lambda key, fallback, values=None: _ui(key, fallback, values, locale=locale)
    show = lambda value: shown(value, locale=locale)
    obj = lambda key: data.get(key) if isinstance(data.get(key), dict) else {}
    device, config, runner, job, commands = (obj(key) for key in ('device', 'config', 'runner', 'job', 'commands'))
    sample = data.get('mode') == 'sample'
    uptime = data.get('uptime_s')
    duration = ui('uptime_seconds', '{seconds} s', {'seconds': f'{uptime:g}'}) if type(uptime) in (int, float) and math.isfinite(uptime) and uptime >= 0 else ui('unknown', 'Not available')
    contact = (ui('sample_unobserved', 'Sample mode · No device observations') if sample else ui('device_unprovided', 'Device observation not provided') if 'last_ok_at' not in device else
               ui('no_observation', 'No device observation') if device.get('last_ok_at') is None else show(device.get('last_ok_at')))
    return {
        'mode': {'sample': ui('sample', 'Sample server'), 'edge': ui('edge', 'Device-connected server')}.get(data.get('mode'), show(data.get('mode'))),
        'code': show(data.get('code')),
        'started': show(data.get('started_at')),
        'uptime': duration,
        'last_contact': contact,
        'last_error': ui('none', 'None') if 'last_error' in device and device['last_error'] is None else show(device.get('last_error')),
        'config': show(config.get('revision')),
        'runner_started': show(runner.get('started_at')),
        'runner_config': show(runner.get('config_rev')),
        'search_state': show(runner.get('search_status')),
        'job': (ui('job_running', 'In progress · ') + show(job.get('title')) if job.get('running') is True else
                          ui('job_none', 'No operation in progress') if job.get('running') is False else ui('unknown', 'Not available')),
        'command': show(job.get('command_id')),
        'kept': show(commands.get('kept')),
        'evicted': show(commands.get('evicted')),
    }


FACT_LABELS = (
    ('mode', 'Server mode'),
    ('code', 'Server code'),
    ('started', 'Server started at'),
    ('uptime', 'Server uptime'),
    ('last_contact', 'Last device contact'),
    ('last_error', 'Last device error'),
    ('config', 'Current configuration ID'),
    ('runner_started', 'Runner started at'),
    ('runner_config', 'Runner start configuration'),
    ('search_state', 'Server search state'),
    ('job', 'Server operation'),
    ('command', 'Operation command ID'),
    ('kept', 'Retained command limit'),
    ('evicted', 'Records evicted by limit'),
)


def facts(data, *, locale=None):
    """Preserve the existing display mapping for read-only callers."""
    values = fact_values(data, locale=locale)
    return {_ui(key, fallback, locale=locale): values[key] for key, fallback in FACT_LABELS}


class ServerInfoDialog(QDialog):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.locale = _locale.language()
        self.setProperty('efantas_language', self.locale)
        self.client = client
        self.value = None
        self.last_received = None
        self.detached = False
        self.setWindowTitle(self._ui('title', 'Efantas | Server information'))
        self.resize(640, 680)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.status = QLabel(self._ui('loading', 'Retrieving server information…'))
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        note = QLabel(self._ui('note', 'A response here confirms that the server process replied.\nDevice contact is a saved observation; a runner start record does not prove it is running now.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.fields = {}
        for key, fallback in [('address', 'Connection address'), *FACT_LABELS]:
            widget = QLabel(client.origin if key == 'address' else self._ui('unknown', 'Not available'))
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            widget.setWordWrap(True)
            form.addRow(self._ui(key, fallback), widget)
            self.fields[key] = widget
        layout.addLayout(form)
        self.detail_toggle = QPushButton(self._ui('details', 'Show server response details'))
        self.detail_toggle.setCheckable(True)
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setMaximumHeight(170)
        self.raw.hide()
        self.detail_toggle.toggled.connect(self.raw.setVisible)
        layout.addWidget(self.detail_toggle)
        layout.addWidget(self.raw)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(self._ui('close', 'Close'))
        self.refresh_button = buttons.addButton(self._ui('refresh', 'Refresh'), QDialogButtonBox.ButtonRole.ActionRole)
        self.refresh_button.clicked.connect(client.refreshHealth)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        client.healthReady.connect(self.receive)
        self.finished.connect(self.detach)
        client.watchHealth(True)

    def _ui(self, key, fallback, values=None):
        return _ui(key, fallback, values, locale=self.locale)

    def receive(self, raw):
        if self.detached:
            return
        payload = json.loads(raw)
        status = payload.get('status')
        if status == 'ready':
            self.value = payload['data']
            self.last_received = payload['receivedAt']
            for key, value in fact_values(self.value, locale=self.locale).items():
                self.fields[key].setText(value)
            self.raw.setPlainText(json.dumps(self.value, ensure_ascii=False, indent=2))
            self.status.setText(self._ui('received', 'Server replied · Last received ') + self.last_received)
        else:
            text = {'unsupported': self._ui('unsupported', 'This server does not support server information.'),
                    'denied': self._ui('denied', 'You do not have permission to view server information.'),
                    'invalid': self._ui('invalid', 'Could not validate the server information response.'),
                    'offline': self._ui('offline', 'Could not retrieve server information.')}.get(status, self._ui('unavailable', 'No server information is available.'))
            if self.last_received:
                text += self._ui('previous', '\nLast received data is shown below: ') + self.last_received
            self.status.setText(text)

    def detach(self, *_):
        if not self.detached:
            self.detached = True
            self.client.healthReady.disconnect(self.receive)
            self.client.watchHealth(False)
