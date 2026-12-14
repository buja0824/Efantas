"""Address-free entry using identified loopback services and saved connections."""
import json
from pathlib import Path
import importlib.util

def module(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(name+'.py'))
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QListWidget, QHBoxLayout, QFileDialog


def analysis_target(health, method='local'):
    """Where inference runs, not where the API's socket happens to be."""
    if health.get('mode') == 'sample':
        return 'sample'
    device = health.get('device')
    host = device.get('host') if isinstance(device, dict) else None
    if not isinstance(host, str) or not host.strip():
        return 'unknown'
    if method != 'local':
        return 'remote'
    return 'local' if host.strip().lower() in ('local', 'localhost', 'pc-local') else 'remote'


class ConnectionGuide(QWidget):
    def __init__(self, dialog, help_module):
        super().__init__(dialog)
        self.dialog = dialog
        self.locale = dialog.locale
        self.probes = []
        self.epoch = 0
        self.selected = None
        self.items = []
        self.started = False
        self.closed = False
        box = QVBoxLayout(self); box.setContentsMargins(0, 0, 0, 12)
        title = QLabel(self._ui('heading', 'Choose analysis device')); title.setStyleSheet('font-size:19px;font-weight:600;')
        box.addWidget(title)
        self.mode = help_module.InlineChoice()
        for label, value in [(self._ui('local', 'Work on this device'), 'local'), (self._ui('remote', 'Work on another device'), 'remote'), (self._ui('manual', 'Enter an address (advanced)'), 'manual')]:
            self.mode.addItem(label, value)
        self.mode.configure_help({
            'local':self._ui('local_help', 'This PC runs the app and analyzes video. No embedded device is needed. The app checks for a running PC analysis server.'),
            'remote':self._ui('remote_help', 'An embedded device or another PC analyzes video. This includes a server on this PC controlling another device. Use a saved device, a connection file, or an address.'),
            'manual':self._ui('manual_help', 'Enter the address and SSH settings yourself. Saved connections and connection files let you connect without entering an address.')}, dialog.help_panel, lambda:dialog.settings.term_help)
        box.addWidget(self.mode)
        self.description = QLabel(); self.description.setWordWrap(True); box.addWidget(self.description)
        self.list = QListWidget(); self.list.setMinimumHeight(70); self.list.setMaximumHeight(105)
        self.list.setAccessibleName(self._ui('list_accessible', 'Available Efantas connections')); box.addWidget(self.list)
        self.list.currentRowChanged.connect(self.choose)
        row = QHBoxLayout(); box.addLayout(row)
        self.refresh = QPushButton(self._ui('refresh', 'Search again')); self.refresh.clicked.connect(self.search); row.addWidget(self.refresh)
        self.import_button = QPushButton(self._ui('import', 'Open a connection file…')); self.import_button.clicked.connect(self.import_file); row.addWidget(self.import_button)
        self.enter_address = QPushButton(self._ui('enter_address', 'Enter a server address…'))
        self.enter_address.clicked.connect(self.manual)
        row.addWidget(self.enter_address)
        self.setup_hint = QLabel(self._ui('setup_hint', 'PC-only analysis needs a PC analysis server. Select “Analyze on this PC” in the installer, then search again. Local CV execution currently needs an NVIDIA GPU, its driver, and CUDA. Check compatibility after connecting. This choice does not reconfigure a server that controls another device.'))
        self.setup_hint.setWordWrap(True)
        box.addWidget(self.setup_hint)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setTextFormat(Qt.TextFormat.PlainText); box.addWidget(self.status)
        self.mode.currentIndexChanged.connect(self.changed)
        self.changed()

    def _ui(self, key, fallback, values=None):
        return self.dialog._locale.text('connection.native.guide.' + key, values, locale=self.locale, fallback=fallback)

    def stop(self):
        self.epoch += 1
        for probe in self.probes:
            probe.cancel(); probe.deleteLater()
        self.probes = []

    def changed(self):
        self.stop(); self.selected = None; self.items = []; self.list.clear()
        kind = self.mode.currentData()
        if kind != 'manual': self.manual_target = None
        self.list.setVisible(kind != 'manual'); self.refresh.setVisible(kind != 'manual')
        self.enter_address.setVisible(kind != 'manual'); self.setup_hint.setVisible(kind == 'local')
        self.enter_address.setText(self._ui('enter_other_port', 'Enter a server address on another port…') if kind == 'local' else self._ui('enter_new_device', 'Enter a new device address…'))
        self.import_button.setVisible(kind == 'remote')
        self.description.setText({
            'local':self._ui('local_description', 'Analyze a camera, video file, or screen on this PC. No embedded device is needed. The app finds the PC analysis server automatically.'),
            'remote':self._ui('remote_description', 'Analyze on an embedded device or another PC. Choose one below or select “Enter a new device address”.'),
            'manual':self._ui('manual_description', 'Enter the server address or SSH connection details below.')}[kind])
        self.status.setText(self._ui('check_environment', 'Check your analysis environment.') if kind != 'manual' else '')
        if hasattr(self.dialog, 'guide'):
            self.dialog.changed()
            if kind != 'manual': self.search()

    def manual(self):
        # Keep the chosen execution target when entering a custom port/address.
        intent = self.mode.currentData()
        self.manual_target = intent if intent in ('local', 'remote') else None
        self.mode.setCurrentIndex(self.mode.findData('manual'))
        self.dialog.method.setCurrentIndex(self.dialog.method.findData('local' if intent == 'local' else 'ssh'))
        self.dialog.device.setCurrentIndex(self.dialog.device.findData('desktop' if intent == 'local' else 'embedded'))
        self.dialog.address.setFocus() if intent == 'local' else self.dialog.ssh_host.setFocus()

    def required_target(self):
        mode = self.mode.currentData()
        return mode if mode in ('local','remote') else getattr(self,'manual_target',None)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.started:
            self.started = True
            if self.mode.currentData() != 'manual': QTimer.singleShot(0, self.search)

    def add(self, profile, title):
        identity = self.dialog.profiles_module.identity(profile)
        existing = next((i for i, item in enumerate(self.items)
                         if self.dialog.profiles_module.identity(item) == identity), None)
        if existing is not None: return existing
        self.items.append(profile); self.list.addItem(title)
        return len(self.items) - 1

    def search(self):
        if self.closed or self.mode.currentData() not in ('local','remote') or self.dialog.reconnect: return
        self.stop(); epoch = self.epoch; self.selected = None; self.items = []; self.list.clear()
        kind = self.mode.currentData()
        self.status.setText(self._ui('searching', 'Looking for analysis devices…')); self.refresh.setEnabled(False)
        if kind == 'remote':
            for profile in self.dialog.store.profiles:
                if profile['method'] == 'ssh':
                    self.add(profile, profile['name'] + self._ui('saved_suffix', ' · Saved device (connection not checked)'))
            for profile in module('connection_discovery').ssh_profiles():
                self.add(profile, profile['name']+self._ui('ssh_config_suffix', ' · Found in SSH settings (check the server port and login)'))
        installed = module('installation').local_candidates()
        discovered = [row['origin'] for row in installed]
        origins = discovered + ['http://127.0.0.1:8790', 'http://127.0.0.1:8792', 'http://127.0.0.1:8797']
        saved = [p for p in self.dialog.store.profiles if p['method'] in ('local', 'forwarded')]
        try: origins.insert(0, self.dialog.profiles_module.local_origin(self.dialog.address.text()))
        except ValueError: pass
        origins = list(dict.fromkeys(origins + [p['origin'] for p in saved]))[:24]
        pending = set(origins)
        excluded = []
        def received(origin, ok, message, health):
            if epoch != self.epoch: return
            pending.discard(origin)
            if ok:
                profile = next((p for p in saved if p['origin'] == origin),
                    {'name':next((row['name'] for row in installed if row['origin']==origin),self._ui('local_profile_name', 'Efantas on this PC')), 'device':'other', 'method':'local', 'wording':'simple', 'origin':origin})
                target = analysis_target(health, profile['method'])
                if target == kind:
                    profile = dict(profile, device='desktop' if kind == 'local' else profile.get('device','other'))
                    label = self._ui('analyze_local', 'Analyze on this PC') if target == 'local' else self._ui('analyze_remote_prefix', 'Analyze on another device: ') + str(health['device']['host'])
                    self.add(profile, profile['name'] + ' · ' + label + self._ui('response_prefix', '\nServer response verified: ') + origin)
                else:
                    excluded.append(target)
            if not pending:
                self.refresh.setEnabled(True)
                previous = next((i for i,p in enumerate(self.items) if self.dialog.profiles_module.identity(p) == self.dialog.store.selected), None)
                if previous is not None and self.selected is None:
                    self.list.setCurrentRow(previous); self.choose(None)
                if self.items:
                    self.status.setText(self._ui('choose_device', 'Choose an analysis device. After connecting, select a camera, video, or screen.'))
                elif kind == 'local':
                    self.status.setText(self._ui('local_missing', 'Could not find an analysis server for this PC. ') +
                        (self._ui('found_remote', 'The detected server is configured to analyze on another device. ') if 'remote' in excluded else '') +
                        self._ui('local_missing_next', 'Use the instructions below to prepare PC analysis, or enter the address if your server runs on another port.'))
                else:
                    self.status.setText(self._ui('remote_missing', 'No available devices found yet. Devices in your SSH settings appear automatically. Add a new device with an address or connection file. Discovering nearby unregistered devices requires server support.'))
        for origin in origins:
            probe = self.dialog.transport_module.HealthProbe(self)
            self.probes.append(probe)
            probe.finished.connect(lambda ok, msg, health, origin=origin:received(origin, ok, msg, health))
            probe.start(origin)

    def choose(self, _item):
        item = self.list.currentItem()
        if item is None or not item.isSelected():     # Tab into the list makes a row current without selecting it: not a choice
            return
        index = self.list.currentRow()
        if 0 <= index < len(self.items):
            self.selected = self.items[index]
            self.dialog._load_profile(self.selected, restore_usage=False)
            self.dialog.error.setText(self._ui('selected_prefix', 'Selected: ') + self.selected['name'] + self._ui('selected_suffix', ' · Connect below, then choose a video.'))

    def import_file(self):
        path, _ = module('inline_dialogs').get_open_file_name(self, self._ui('import_title', 'Open an Efantas connection file'), '', self._ui('import_filter', 'Efantas connections (*.json)'))
        if not path: return
        try:
            if Path(path).stat().st_size > 16384: raise ValueError(self._ui('import_too_large', 'The connection file is too large.'))
            value = json.loads(Path(path).read_text(encoding='utf-8'))
            if not isinstance(value, dict) or value.get('format') != 'efantas-connection-v1':
                raise ValueError(self._ui('import_invalid', 'This is not an Efantas connection file.'))
            raw = value.get('connection')
            if not isinstance(raw, dict) or raw.get('method') != 'ssh':
                raise ValueError(self._ui('import_ssh_only', 'Choose an SSH connection file for another device.'))
            # File imports cannot select local keys, enable operations or initiate a connection.
            profile = self.dialog.profiles_module.normalize({**raw, 'ssh_key':'', 'usage':'view'})
            title = profile['name'] + self._ui('imported_suffix', ' · Imported connection (connection not checked)')
            index = self.add(profile, title)
            # Re-importing replaces only that identity with the sanitized file
            # values; it must never select the unrelated final row or reuse keys.
            self.items[index] = profile
            self.list.item(index).setText(title)
            self.dialog.usage.setCurrentIndex(self.dialog.usage.findData('view'))
            self.list.setCurrentRow(index); self.choose(None)
        except (OSError, ValueError, TypeError) as error:
            self.status.setText(str(error))
