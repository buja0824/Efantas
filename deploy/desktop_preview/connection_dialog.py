"""Native connection profiles and optional app-owned SSH transport."""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea,
    QTabWidget, QVBoxLayout, QWidget,
)


def local_module(name):
    spec = importlib.util.spec_from_file_location('desktop_connection_' + name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _ConnectionStatus(QLabel):
    """Keep screen-reader guidance aligned with the visible result, not diagnostics."""
    def setText(self, text):
        super().setText(text)
        if not self.text(): super().setToolTip('')
        self.setAccessibleDescription(self.text())

    def clear(self):
        self.setText('')


class ConnectionDialog(QDialog):
    def __init__(self, data_dir, parent=None, *, switching=False, current_origin=None, current_profile=None, reconnect=False,
                 reconnect_consent=None, reconnect_server_instance_id=None, reconnect_permissions=None):
        super().__init__(parent)
        self._locale = local_module('app_locale')
        self.locale = self._locale.language()
        self.data_dir = Path(data_dir)
        self.options = None
        self.switching = switching
        self.profiles_module = local_module('connection_profiles')
        self.transport_module = local_module('connection_transport')
        self.store = self.profiles_module.ProfileStore(data_dir)
        self.settings = local_module('settings').DesktopSettings(data_dir)
        help_module = local_module('connection_help')
        self.tunnel = None
        self.opening = False
        self.busy = False
        self.reconnect = reconnect
        self.fresh_connection = False
        self.reconnect_profile = self.profiles_module.normalize(current_profile) if reconnect and current_profile else None
        self.reconnect_consent = dict(reconnect_consent) if isinstance(reconnect_consent, dict) else None
        self.reconnect_server_instance_id = local_module('connection_resume').server_identity(reconnect_server_instance_id)
        self.reconnect_permissions = dict(reconnect_permissions or {})
        self.probe = self.transport_module.HealthProbe(self)
        self.probe.finished.connect(self._probed)
        self.setWindowTitle(self._ui('title', 'Efantas | Connection settings'))
        self.resize(790, 760)
        self.setMinimumSize(620, 570)
        layout = QVBoxLayout(self)
        heading = QLabel(self._ui('heading', 'Choose where to work'))
        heading.setStyleSheet('font-size:21px; font-weight:600; margin:6px 0;')
        layout.addWidget(heading)
        self.mode = help_module.InlineChoice()
        for label, value in [(self._ui('mode_api', 'Connect to a server'), 'api'), (self._ui('mode_preview', 'Explore sample screens'), 'preview'),
                             (self._ui('mode_sample', 'Practice a sample search'), 'sample'), (self._ui('mode_restore', 'Practice restoring sample settings'), 'restore')]:
            self.mode.addItem(label, value)
        layout.addWidget(self.mode)
        self.help_panel = QLabel(self._ui('help_intro', 'Hover over an underlined term for help. You can also select it with Tab and press F1.'))
        self.help_panel.help_idle_text = lambda:self._ui('help_idle', 'Hover over an underlined term, or select it with Tab and press F1.')
        self.help_panel.help_delay = lambda: self.settings.term_help_delay
        self.help_panel.setTextFormat(Qt.TextFormat.PlainText)
        self.help_panel.setWordWrap(True)
        self.help_panel.setMinimumHeight(52)
        self.help_panel.setStyleSheet('padding:8px; border-radius:6px;')
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.environment = QWidget()
        self.env_form = QFormLayout(self.environment)
        self.env_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.env_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(self.environment)
        self.tabs.addTab(scroll, self._ui('tab_connect', '1  Connect a device'))
        self.saved = QListWidget(); self.saved.setMaximumHeight(82)
        self.saved.setAccessibleName(self._ui('saved_accessible', 'Saved connections'))
        self.saved.itemClicked.connect(self._load_selected)
        self.env_form.addRow(self._ui('saved', 'Saved connections'), self.saved)
        self.name = QLineEdit(self._ui('default_name', 'My connection')); self.name.setMaxLength(80)
        self.env_form.addRow(self._ui('name', 'Connection name'), self.name)
        self.wording = help_module.InlineChoice()
        self.wording.addItem(self._ui('simple', 'Simple labels'), 'simple'); self.wording.addItem(self._ui('technical', 'Include technical terms'), 'technical')
        self.env_form.addRow(self._ui('wording', 'Label style'), self.wording)
        self.device = help_module.InlineChoice()
        for value, label in self.profiles_module.DEVICES.items(): self.device.addItem(self._ui('device_' + value, label), value)
        self.device.setCurrentIndex(self.device.findData('desktop'))
        def label(text, meaning):
            item = help_module.HelpLabel(text, meaning, self.help_panel, lambda:self.settings.term_help)
            item.setStyleSheet('text-decoration:underline;')
            return item
        self.device_label = label(self._ui('device', 'Analysis device'), self._ui('device_help', 'The type of device that will analyze video. This label is saved with the connection; it does not change where the server deploys or runs models.'))
        self.env_form.addRow(self.device_label, self.device)
        self.device_note = QLabel(); self.device_note.setWordWrap(True)
        self.env_form.addRow('', self.device_note)
        self.method = help_module.InlineChoice()
        for value, title in self.profiles_module.METHODS.items(): self.method.addItem(self._ui('method_' + value, title), value)
        self.env_form.addRow(label(self._ui('method', 'Server connection method'), self._ui('method_help', 'How the app connects to the Efantas server. The server may use a separate connection to an embedded device. SSH can also be used on a LAN or VPN.')), self.method)
        self.address = QLineEdit('http://127.0.0.1:8792')
        self.address.setAccessibleName(self._ui('address', 'Server address'))
        self.address_label = label(self._ui('address', 'Server address'), self._ui('address_help', 'Enter the local address of a server on this PC or an existing tunnel. 127.0.0.1 refers to the PC running this app.'))
        self.env_form.addRow(self.address_label, self.address)
        self.ssh_box = QWidget(); ssh_form = QFormLayout(self.ssh_box); ssh_form.setContentsMargins(0,0,0,0)
        self.ssh_host = QLineEdit(); self.ssh_host.setPlaceholderText(self._ui('host_example', 'For example: device.example'))
        self.ssh_user = QLineEdit(); self.ssh_user.setPlaceholderText(self._ui('user_placeholder', 'Login name on the server device'))
        self.ssh_port = QLineEdit('22'); self.api_port = QLineEdit('8790'); self.ssh_key = QLineEdit()
        self.ssh_key.setPlaceholderText(self._ui('key_placeholder', 'Leave empty to use ssh-agent or the default key'))
        fields = [('ssh_host',self._ui('host', 'Server device address'),self._ui('host_help', 'The address of the device running the Efantas server. Use the PC address if a PC server controls an embedded device.')),
                  ('ssh_user',self._ui('user', 'Login name'),self._ui('user_help', 'The operating system account used for SSH. This is separate from an app or LLM account.')),
                  ('ssh_port',self._ui('ssh_port', 'SSH port'),self._ui('ssh_port_help', 'The SSH service port, usually 22. Ask the server administrator if you are unsure.')),
                  ('api_port',self._ui('api_port', 'Server API port'),self._ui('api_port_help', 'The Efantas API port on 127.0.0.1 of the SSH target device. This is different from the SSH port.')),
                  ('ssh_key',self._ui('key', 'SSH key file'),self._ui('key_help', 'The path to the private key used to log in. The app stores only the path. Add password-protected keys to ssh-agent first.'))]
        self.ssh_labels = {}
        for field, title, meaning in fields:
            self.ssh_labels[field] = label(title, meaning)
            getattr(self, field).setAccessibleName(title)
            ssh_form.addRow(self.ssh_labels[field], getattr(self,field))
        pick = QPushButton(self._ui('pick_key', 'Choose a key file…')); pick.clicked.connect(self._pick_key); ssh_form.addRow('',pick)
        self.env_form.addRow(self.ssh_box)
        self.method_note = QLabel(); self.method_note.setWordWrap(True); self.env_form.addRow(self.method_note)
        actions = QWidget(); row = QHBoxLayout(actions); row.setContentsMargins(0,0,0,0)
        self.save_button = QPushButton(self._ui('save', 'Save connection')); self.save_button.clicked.connect(self.save_profile)
        self.test_button = QPushButton(self._ui('test', 'Test connection')); self.test_button.clicked.connect(lambda:self._begin(False))
        row.addWidget(self.save_button); row.addWidget(self.test_button); self.env_form.addRow(actions)
        export_button = QPushButton(self._ui('export', 'Share a connection file…'))
        export_button.clicked.connect(self.export_profile); self.env_form.addRow(export_button)
        self.permissions = QWidget(); form = QFormLayout(self.permissions)
        hint = QLabel(self._ui('permissions_hint', 'Choose the features to enable below. Selecting “Start analysis” enables the required features together.')); hint.setWordWrap(True)
        form.addRow(hint)
        self.feedback = help_module.HelpCheckBox(self._ui('feedback', 'Leave feedback on results'))
        self.feedback.setToolTip(self._ui('feedback_help', 'Save feedback as correct, incorrect, or unsure. This does not control execution or deployment.'))
        form.addRow('', self.feedback)
        self.registration = help_module.HelpCheckBox(self._ui('registration', 'Register model cards'))
        self.registration.setToolTip(self._ui('registration_help', 'Review model details and save a new model card. Deployment is a separate step.'))
        form.addRow('', self.registration)
        self.promotion = help_module.HelpCheckBox(self._ui('promotion', 'Approve model promotion'))
        self.promotion.setToolTip(self._ui('promotion_help', 'Save the approval stage and supported capabilities of a model card. Deployment is a separate step.'))
        form.addRow('', self.promotion)
        self.configuration = help_module.HelpCheckBox(self._ui('configuration', 'Save execution chain settings'))
        self.configuration.setToolTip(self._ui('configuration_help', 'Save stage settings and auxiliary stage removal. Replacing models and restarting execution are separate actions.'))
        form.addRow('', self.configuration)
        self.model_deploy = help_module.HelpCheckBox(self._ui('deploy', 'Add or replace models'))
        self.model_deploy.setToolTip(self._ui('deploy_help', 'Preparing models may stop the current search. Restarting the search after deployment is a separate action.'))
        form.addRow('', self.model_deploy)
        self.restore = help_module.HelpCheckBox(self._ui('restore', 'Restore previous settings'))
        self.restore.setToolTip(self._ui('restore_help', 'Restore model, engine, and stage settings from a previous record. Restarting the runner is a separate action.'))
        form.addRow('', self.restore)
        self.search = help_module.HelpCheckBox(self._ui('search', 'Start new analyses and searches'))
        self.search.setToolTip(self._ui('search_help', 'Lets you start photo and video analyses. For device search, it starts the first search or replaces the current one after you review the request, domain and video source.'))
        form.addRow('', self.search)
        self.restart = help_module.HelpCheckBox(self._ui('restart', 'Restart with previous conditions'))
        self.restart.setToolTip(self._ui('restart_help', 'Prepare the previous request’s domain and options using the saved configuration. This stops a running search.'))
        form.addRow('', self.restart)
        self.stop = help_module.HelpCheckBox(self._ui('stop', 'Allow stopping a search'))
        self.stop.setToolTip(self._ui('stop_help', 'Review and stop the selected search. Starting or restarting a search is a separate action.'))
        form.addRow('', self.stop)
        self.prompt_flow = help_module.HelpCheckBox(self._ui('prompt_flow', 'Prepare and start from one request'))
        self.prompt_flow.setToolTip(self._ui('prompt_flow_help', 'Prepare the request and review the changes once. The app then deploys registered models, updates settings, and starts the search in order.'))
        self.prompt_flow.toggled.connect(self._prompt_permissions)
        for field in (self.configuration, self.model_deploy, self.search):
            field.toggled.connect(self._sync_prompt_permissions)
        form.insertRow(0, '', self.prompt_flow)
        self.server_tools = help_module.HelpCheckBox(self._ui('server_tools', 'Advanced server tools'))
        self.server_tools.setToolTip(self._ui('server_tools_help', 'Use editing features in the embedded server interface. Recorded video analysis and model replacement may affect a running search. Log chat uses the server LLM. Its confirmations may differ from those of the app.'))
        form.addRow('',self.server_tools)
        perm_scroll = QScrollArea(); perm_scroll.setWidgetResizable(True); perm_scroll.setWidget(self.permissions)
        self.tabs.addTab(perm_scroll, self._ui('tab_features', 'Features'))
        self.session = QLineEdit(); self.session.setAccessibleName(self._ui('session', 'Sample session file'))
        self.session_box = QWidget(); row = QHBoxLayout(self.session_box); row.setContentsMargins(0,0,0,0)
        self.session_label = QLabel(self._ui('session', 'Sample session file')); row.addWidget(self.session_label); row.addWidget(self.session)
        browse = QPushButton(self._ui('browse', 'Choose a file')); browse.clicked.connect(self.pick_session); row.addWidget(browse)
        layout.addWidget(self.session_box)
        self.note = QLabel(); self.note.setWordWrap(True); layout.addWidget(self.note)
        self.fresh_button = QPushButton(self._ui('fresh_connection', 'Set up a new connection'))
        self.fresh_button.setVisible(reconnect)
        self.fresh_button.clicked.connect(self._fresh_connection)
        layout.addWidget(self.fresh_button)
        self.error = _ConnectionStatus(); self.error.setTextFormat(Qt.TextFormat.PlainText); self.error.setWordWrap(True)
        self.error.setAccessibleName(self._ui('test_result', 'Connection test result')); layout.addWidget(self.error)
        layout.addWidget(self.help_panel)
        self.help_toggle = QCheckBox(self._ui('help_toggle', 'Term help')); self.help_toggle.setChecked(self.settings.term_help)
        self.help_toggle.toggled.connect(self._help_changed); layout.addWidget(self.help_toggle)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Open).setText(self._ui('open_workspace', 'Open workspace'))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(self._ui('cancel', 'Cancel'))
        self.buttons.accepted.connect(self.accept); self.buttons.rejected.connect(self.reject); layout.addWidget(self.buttons)
        enabled = lambda:self.settings.term_help
        self.mode.configure_help({
            'api':self._ui('mode_api_help', 'Connect to a running Efantas server. Installing and starting the server are separate steps.'),
            'preview':self._ui('mode_preview_help', 'Explore example screens without a server. No real devices or video are used.'),
            'sample':self._ui('mode_sample_help', 'Practice a search using a session file from a separate sample server.'),
            'restore':self._ui('mode_restore_help', 'Practice restoring settings using a session file from a separate practice server.')}, self.help_panel, enabled)
        self.device.configure_help({
            'desktop':self._ui('desktop_help', 'Choose this for analysis on a PC or workstation. The server must support PC execution. This choice is saved as a connection label.'),
            'embedded':self._ui('embedded_help', 'Analyze video on a small embedded device while using the app on a PC. The server manages the actual deployment target.'),
            'mobile':self._ui('mobile_help', 'A phone can provide video or run AI itself. This choice is only a label; it does not install mobile connectivity or execution support.'),
            'other':self._ui('other_help', 'Choose this if the device is undecided or not listed. Check the server’s supported environments separately.')}, self.help_panel, enabled)
        self.method.configure_help({
            'local':self._ui('local_help', 'The app and Efantas server run on the same PC. Choose this even when that server connects to an embedded device over SSH.'),
            'ssh':self._ui('ssh_help', 'The app opens an encrypted SSH tunnel to a server on another device. An account and key are required. The app closes the tunnel when it exits.'),
            'forwarded':self._ui('forwarded_help', 'Use the local HTTP address of an existing tunnel. The app does not start or close that tunnel.'),
            'direct':self._ui('direct_help', 'LAN means the same network. HTTPS protects HTTP with a certificate. Direct connections require server authentication support, so this option currently saves connection details only.')}, self.help_panel, enabled)
        self.wording.configure_help({'simple':self._ui('simple_help', 'Show simple labels. This does not change how the connection works.'),
            'technical':self._ui('technical_help', 'Include terms such as SSH host and remote API port. This does not change how the connection works.')}, self.help_panel, enabled)
        for field in (self.feedback,self.registration,self.promotion,self.configuration,self.model_deploy,
                      self.restore,self.search,self.restart,self.stop,self.prompt_flow,self.server_tools):
            field.configure_help(field.toolTip(),self.help_panel,enabled)
        if not self.settings.term_help:
            self.help_panel.setText(self._ui('help_off', 'Term help is off. You can turn it on below.'))
        self._fill_saved()
        try:
            stored = json.loads((self.data_dir/'connection.json').read_text(encoding='utf-8'))
            self.address.setText(local_module('read_api').api_origin(stored['origin']))
        except (OSError, ValueError, KeyError, TypeError): pass
        if current_profile:
            self._load_profile(current_profile)
        elif current_origin:
            self.address.setText(current_origin)
        elif self.store.profiles:
            self._load_profile(next((p for p in self.store.profiles if self.profiles_module.identity(p)==self.store.selected), self.store.profiles[0]))
        self.mode.currentIndexChanged.connect(self.changed)
        self.method.currentIndexChanged.connect(self.changed)
        self.device.currentIndexChanged.connect(self.changed)
        self.wording.currentIndexChanged.connect(self.changed)
        self.guide = local_module('connection_guide').ConnectionGuide(self, help_module)
        self.env_form.insertRow(0, self.guide)
        self.usage_box = QWidget(); usage_layout = QVBoxLayout(self.usage_box)
        usage_layout.setContentsMargins(0, 0, 0, 0)
        usage_layout.addWidget(QLabel(self._ui('usage_heading', 'Next step after connecting')))
        self.usage = help_module.InlineChoice()
        for title, value in [(self._ui('usage_run', 'Start analysis'), 'run'), (self._ui('usage_view', 'View current activity'), 'view'), (self._ui('usage_custom', 'Choose features'), 'custom')]:
            self.usage.addItem(title, value)
        self.usage.configure_help({
            'run':self._ui('usage_run_help', 'Enable model registration, configuration, deployment, search, and stop controls. Connecting does not register or run anything. Enter a request, review the plan, and then start.'),
            'view':self._ui('usage_view_help', 'View video and results without sending model changes or commands to start analysis.'),
            'custom':self._ui('usage_custom_help', 'Choose only the features you need. Individual feature choices are not automatically enabled on the next connection.')}, self.help_panel, enabled)
        usage_layout.addWidget(self.usage)
        self.remember_usage = help_module.HelpCheckBox(self._ui('remember_auto', 'Connect to this server automatically next time'))
        self.remember_usage.setChecked(False)
        self.remember_usage.configure_help(self._ui('remember_help', 'At the next app launch, reconnect to this server automatically and restore the selected standard usage. Custom feature choices never reconnect or restore individual permissions automatically. Previous analysis commands are not repeated, and private-key contents and API keys are not saved.'), self.help_panel, enabled)
        usage_layout.addWidget(self.remember_usage)
        self.remember_note = QLabel()
        self.remember_note.setObjectName('connection-auto-resume-note')
        self.remember_note.setWordWrap(True)
        self.remember_note.setTextFormat(Qt.TextFormat.PlainText)
        usage_layout.addWidget(self.remember_note)
        self.env_form.insertRow(1, self.usage_box)
        self.usage.currentIndexChanged.connect(self.changed)
        previous = current_profile or next((p for p in self.store.profiles if self.profiles_module.identity(p) == self.store.selected), None)
        if previous:
            self.usage.setCurrentIndex(self.usage.findData(previous.get('usage', 'run')))
            if previous.get('work_target') == 'remote' or previous['method'] == 'ssh':
                self.guide.mode.setCurrentIndex(self.guide.mode.findData('remote'))
                self.guide.selected = previous
            elif previous['method'] == 'direct':
                self.guide.mode.setCurrentIndex(self.guide.mode.findData('manual'))
        if reconnect:
            self.guide.mode.setCurrentIndex(self.guide.mode.findData('manual'))
            self.usage.setCurrentIndex(self.usage.findData('custom'))
            self.mode.setEnabled(False); self.environment.setEnabled(False)
            self.permissions.setEnabled(False)
            for key, value in self.reconnect_permissions.items():
                if key in local_module('connection_resume').PERMISSIONS:
                    getattr(self, key.removeprefix('allow_')).setChecked(value is True)
        self.changed()

    def _fresh_connection(self):
        """A user choice starts a new permission review, never an inherited repair."""
        if self._new_connection_blocked(fresh=True): return
        self.probe.cancel(); self._cleanup()
        self.reconnect = False
        self.fresh_connection = True
        self.reconnect_consent = None
        self.options = None
        self._probed_server_instance_id = None
        self.opening = False
        self.mode.setCurrentIndex(self.mode.findData('api'))
        self.guide.mode.setCurrentIndex(self.guide.mode.findData('manual'))
        self.usage.setCurrentIndex(self.usage.findData('custom'))
        for key in local_module('connection_resume').PERMISSIONS:
            getattr(self, key.removeprefix('allow_')).setChecked(False)
        self.prompt_flow.setChecked(False)
        self.remember_usage.setChecked(False)
        self.permissions.setEnabled(True)
        self.environment.setEnabled(True)
        self.fresh_button.hide()
        self._set_busy(False)
        self.changed()
        self.note.setText(self._ui('fresh_connection_note', 'Choose the server and enabled features again. Existing server work may continue; previous commands are not repeated.'))
        self.tabs.setCurrentIndex(0)
        self.method.setFocus()

    def _new_connection_blocked(self, *, fresh=False):
        if self.reconnect and not fresh: return False
        reason = getattr(self, 'new_connection_blocker', lambda: '')()
        if not reason: return False
        # Rejecting a fresh choice must not interrupt an allowed repair.
        if not (self.reconnect and fresh):
            self.probe.cancel(); self._cleanup(); self._set_busy(False)
        self.error.setToolTip(''); self.error.setText(reason)
        return True

    def _ui(self, key, fallback, values=None):
        # Existing forms retain their opening locale, including labels changed by choices.
        return self._locale.text('connection.native.dialog.' + key, values, locale=self.locale, fallback=fallback)

    def _fill_saved(self):
        self.saved.clear()
        for profile in self.store.profiles:
            self.saved.addItem(profile['name'] + ' · ' + self._ui('method_' + profile['method'], self.profiles_module.METHODS[profile['method']]))

    def _load_selected(self, _item):
        index = self.saved.currentRow()
        if 0 <= index < len(self.store.profiles): self._load_profile(self.store.profiles[index])

    def _load_profile(self, profile, *, restore_usage=True):
        self.name.setText(profile['name'])
        for field in ('device','method','wording'):
            getattr(self,field).setCurrentIndex(getattr(self,field).findData(profile[field]))
        if profile.get('origin'): self.address.setText(profile['origin'])
        for field in ('ssh_host','ssh_user','ssh_key','ssh_port','api_port'):
            if field in profile: getattr(self,field).setText(str(profile[field]))
        if restore_usage and hasattr(self, 'usage'):
            self.usage.setCurrentIndex(self.usage.findData(profile.get('usage', 'run')))

    def profile_value(self):
        return self.profiles_module.normalize({
            'name':self.name.text(), 'device':self.device.currentData(), 'method':self.method.currentData(),
            'wording':self.wording.currentData(), 'origin':self.address.text().strip(),
            **{k:getattr(self,k).text() for k in ('ssh_host','ssh_user','ssh_key','ssh_port','api_port')}})

    def save_profile(self):
        if self._new_connection_blocked(fresh=True): return
        try:
            local_module('connection_resume').revoke(self.data_dir)
            profile = self.store.save(self.profile_value()); self._fill_saved()
            self.error.setText(self._ui('saved_ok', 'Connection saved.') + (self._ui('saved_direct', ' Direct connections are not supported yet; only the entered details are saved.') if profile['method']=='direct' else self._ui('saved_check', ' Select “Test connection” to check its status.')))
        except (OSError,ValueError) as error: self.error.setText(str(error))

    def _pick_key(self):
        value,_ = local_module('inline_dialogs').get_open_file_name(self, self._ui('pick_key_title', 'Choose an SSH private key file'))
        if value: self.ssh_key.setText(value)

    def export_profile(self):
        try:
            profile = self.profiles_module.public(self.profile_value())
            if profile['method'] != 'ssh':
                raise ValueError(self._ui('export_ssh_only', 'Enter an SSH connection for use from another PC first. This PC’s local address cannot be used from another PC.'))
            profile.pop('usage', None)
            path, _ = local_module('inline_dialogs').get_save_file_name(self, self._ui('export_title', 'Save connection file'), 'efantas-connection.json', 'JSON (*.json)')
            if path:
                Path(path).write_text(json.dumps({'format':'efantas-connection-v1','connection':profile}, ensure_ascii=False, indent=2), encoding='utf-8')
                self.error.setText(self._ui('export_ok', 'Connection file saved. It does not include login keys, passwords, or execution permissions.'))
        except (ValueError, OSError) as error: self.error.setText(str(error))

    def _help_changed(self, enabled):
        try: self.settings.save(term_help=enabled)
        except OSError:
            self.help_toggle.blockSignals(True); self.help_toggle.setChecked(self.settings.term_help); self.help_toggle.blockSignals(False)
            self.error.setText(self._ui('help_save_failed', 'Could not save help settings. Check the app data folder.'))
        if not self.settings.term_help:
            for widget in self.findChildren(QWidget):
                if hasattr(widget, 'help_enabled'): widget.end()
            self.help_panel.setText(self._ui('help_off', 'Term help is off. You can turn it on below.'))
        else:
            self.help_panel.setText(self._ui('help_idle', 'Hover over an underlined term, or select it with Tab and press F1.'))
        owner = self.parentWidget()
        # Inline forms are reparented into a frame inside the workspace.
        while owner is not None and not hasattr(owner, 'settings_client'):
            owner = owner.parentWidget()
        if owner is not None:
            owner.desktop_settings.term_help = self.settings.term_help
            owner.settings_client.refresh()

    def pick_session(self):
        path, _ = local_module('inline_dialogs').get_open_file_name(self, self._ui('pick_session_title', 'Choose a sample server session file'), '', 'JSON (*.json)')
        if path: self.session.setText(path)

    def _prompt_permissions(self, enabled):
        for field in (self.configuration, self.model_deploy, self.search): field.setChecked(enabled)

    def _sync_prompt_permissions(self):
        self.prompt_flow.blockSignals(True)
        self.prompt_flow.setChecked(all(f.isChecked() for f in (self.configuration, self.model_deploy, self.search)))
        self.prompt_flow.blockSignals(False)

    def changed(self):
        mode, method = self.mode.currentData(), self.method.currentData()
        self.tabs.setVisible(mode=='api'); self.session_box.setVisible(mode in ('sample','restore'))
        self.ssh_box.setVisible(method=='ssh'); self.address.setVisible(method!='ssh'); self.address_label.setVisible(method!='ssh')
        technical = self.wording.currentData()=='technical'
        for field, title in {'ssh_host':self._ui('technical_host', 'SSH host'),'ssh_user':self._ui('technical_user', 'SSH user'),'ssh_port':self._ui('technical_port', 'SSH port'),'api_port':self._ui('technical_api_port', 'Remote API port'),'ssh_key':self._ui('technical_key', 'SSH private key path')}.items():
            simple = {'ssh_host':self._ui('host', 'Server device address'),'ssh_user':self._ui('user', 'Login name'),'ssh_port':self._ui('ssh_port', 'SSH port'),'api_port':self._ui('api_port', 'Server API port'),'ssh_key':self._ui('key', 'SSH key file')}
            self.ssh_labels[field].setText(title if technical else simple[field])
        self.device_label.setText(self._ui('technical_device', 'Execution target and runtime') if technical else self._ui('device', 'Analysis device'))
        self.device_label.setMinimumWidth(self.device_label.fontMetrics().horizontalAdvance(self.device_label.text()))
        self.device_note.setText({
            'desktop':self._ui('desktop_note', 'PC-only execution requires a server with PC runtime support. This label does not switch an embedded deployment to the PC.'),
            'embedded':self._ui('embedded_note', 'For example, use the app on a PC and analyze video on an embedded device. If the server runs on this PC, choose the server on the same PC below.'),
            'mobile':self._ui('mobile_note', 'A phone can provide video or run AI itself. Mobile execution and camera connections require server support. This choice is only a device label.'),
            'other':self._ui('other_note', 'Save a device label now. Actual support depends on the server runtime and model compatibility.')}[self.device.currentData()])
        self.method_note.setText({
            'local':self._ui('local_note', 'App → Efantas server on this PC → execution device managed by the server. Choose this even when the PC server connects to an embedded device over SSH.'),
            'ssh':self._ui('ssh_note', 'App → encrypted SSH tunnel → Efantas server on another device. Use an SSH-accessible address on a LAN, VPN, or the internet. Set up server key verification and key login first. For SSH aliases, jump hosts, or password login, use an existing tunnel.'),
            'forwarded':self._ui('forwarded_note', 'Use the local endpoint of an existing SSH tunnel or VPN gateway. The app does not create or close it. Enter its HTTP address on this PC.'),
            'direct':self._ui('direct_note', 'Direct LAN or HTTPS connections require server authentication and TLS support. This option currently saves connection details only. Use SSH or an existing local tunnel to connect now.')}[method])
        self.test_button.setEnabled(method!='direct')
        self.note.setText((self._ui('reconnect_note', 'Restore the SSH connection to the same server. Enabled features and request history are kept; previously sent commands are not repeated.') if method == 'ssh' else
                           self._ui('local_reconnect_note', 'Restore the connection to the same server. Enabled features and request history are kept; previously sent commands are not repeated.')) if self.reconnect else {
            'api':self._ui('mode_api_note', 'Connection details are saved on this PC. Starting a server or device and changing a deployment target are separate actions.'),
            'preview':self._ui('mode_preview_note', 'Explore sample screens without a server.'),
            'sample':self._ui('mode_sample_note', 'Choose a sample server session file to practice a search.'),
            'restore':self._ui('mode_restore_note', 'Choose a session file from the restore practice server.')}[mode])
        self.buttons.button(QDialogButtonBox.StandardButton.Open).setText(self._ui('apply', 'Apply connection') if mode=='api' else self._ui('open_sample', 'Open sample screens'))
        if hasattr(self, 'guide') and hasattr(self, 'usage'):
            manual = self.guide.mode.currentData() == 'manual'
            self.mode.setVisible(manual or mode != 'api')
            self.usage_box.setVisible(not manual or bool(self.guide.required_target()))
            for row in range(2, self.env_form.rowCount()):
                self.env_form.setRowVisible(row, manual)
            if manual:
                self.ssh_box.setVisible(method=='ssh')
                self.address.setVisible(method!='ssh'); self.address_label.setVisible(method!='ssh')
            guided = bool(self.guide.required_target())
            custom = self.usage.currentData() == 'custom'
            # A visible individual choice must never be overwritten by a preset
            # on acceptance. Advanced manual connections without a target keep
            # their existing individual-permission workflow.
            self.tabs.setTabVisible(1, custom if guided else manual)
            self.remember_usage.setEnabled(not custom and not self.reconnect)
            if custom:
                self.remember_usage.setChecked(False)
            self.remember_note.setText(self._ui('remember_custom_note', 'Individually selected permissions are not restored automatically. Connect again the next time you open the app.') if custom else self._ui('remember_auto_note', 'When selected, the app reconnects next time and restores the selected standard permissions. It does not start analysis, registration or deployment automatically.'))
            self.buttons.button(QDialogButtonBox.StandardButton.Open).setText(self._ui('connect_source', 'Connect and start analysis') if mode == 'api' and not manual else self._ui('apply', 'Apply connection') if mode == 'api' else self._ui('open_sample', 'Open sample screens'))
        self.error.clear(); self.error.setToolTip('')

    def _set_busy(self, busy):
        self.busy = busy
        self.mode.setEnabled(not busy and not self.reconnect)
        self.tabs.setEnabled(not busy)
        self.buttons.button(QDialogButtonBox.StandardButton.Open).setEnabled(not busy)

    def _begin(self, opening):
        if self.busy: return
        if opening and self._new_connection_blocked(): return
        self._probed_server_instance_id = None
        try:
            self.pending_profile = self.profile_value()
            if self.pending_profile['method']=='direct':
                raise ValueError(self._ui('direct_unavailable', 'Direct LAN and HTTPS connections require server authentication support. Choose SSH or an existing tunnel for now.'))
        except ValueError as error: self.error.setText(str(error)); return
        if opening and not self.reconnect:
            try:
                local_module('connection_resume').revoke(self.data_dir)
            except OSError as error:
                self.error.setText(str(error)); return
        self.error.setToolTip('')
        self.opening = opening; self._set_busy(True); self.error.setText(self._ui('checking', 'Checking the server response…'))
        if self.pending_profile['method']=='ssh':
            self.tunnel = self.transport_module.SshTunnel(self.pending_profile,self)
            self.tunnel.changed.connect(self._tunnel_changed)
            self.tunnel.ready.connect(self.probe.start)
            self.tunnel.start()
        else: self.probe.start(self.pending_profile['origin'])

    def _tunnel_changed(self, state, message):
        guidance = self._transport_message(state, message)
        diagnostic = str(getattr(self.tunnel, 'output', '') or (message if message != guidance else ''))
        self.error.setToolTip(diagnostic.strip()[-4096:])
        self.error.setText(guidance)
        if state=='failed':
            self.probe.cancel(); self._cleanup(); self._set_busy(False)

    def _transport_message(self, state, message):
        # These diagnostics come from the app's transport adapter, not an LLM
        # or a remote server. Preserve the original in the status tooltip.
        # Current adapters already localize their own guidance. The legacy
        # mappings below still handle opaque diagnostics from older adapters.
        localized = {self._ui(key, '') for key in ('ssh_connecting', 'ssh_ready', 'ssh_closed',
                'ssh_identity_failed', 'ssh_auth_failed', 'ssh_port_failed', 'ssh_refused',
                'ssh_client_missing', 'ssh_key_missing', 'ssh_bind_failed', 'ssh_start_failed', 'ssh_timeout', 'ssh_failed')}
        for text in localized:
            if text and (message == text or message.startswith(text + '\n')):
                return text
        if state in ('connecting', 'ready', 'closed'):
            return {
                'connecting':self._ui('ssh_connecting', 'Connecting to the server through SSH…'),
                'ready':self._ui('ssh_ready', 'SSH tunnel connected. Checking the server response.'),
                'closed':self._ui('ssh_closed', "The app's SSH tunnel is closed. Server operations may continue.")
            }[state]
        rows = (
            ('ssh_identity_failed', 'Could not verify the server identity. Verify and register its host key using SSH in a terminal, then reconnect.'),
            ('ssh_auth_failed', 'SSH login was rejected. Check the user name and key, or add the key to ssh-agent first. The app does not store passwords.'),
            ('ssh_port_failed', 'The connection port on this PC is already in use. Reconnect to choose a new port.'),
            ('ssh_bind_failed', 'Could not open an SSH forwarding port on this PC. Check the network and reconnect.'),
            ('ssh_refused', 'The SSH connection was refused. Check the SSH service and port on the server device.'),
            ('ssh_client_missing', "Could not find the OpenSSH client. Install your operating system's SSH client, then reconnect."),
            ('ssh_start_failed', 'Could not start the SSH program. Check the OpenSSH installation.'),
            ('ssh_key_missing', 'The selected private key file is missing. Choose its file again in connection settings.'),
            ('ssh_timeout', 'The SSH connection timed out. Check the device address, SSH service and network.'),
        )
        for key, fallback in rows:
            prefix = self._locale.legacy_text('connection.ssh_prefix.' + key)
            if prefix and message.startswith(prefix):
                return self._ui(key, fallback)
        return self._ui('ssh_failed', 'The SSH connection was interrupted or could not be completed. Check the device address, network or VPN, and SSH key.')

    def _cleanup(self):
        if self.tunnel:
            tunnel,self.tunnel=self.tunnel,None
            tunnel.changed.disconnect(self._tunnel_changed)
            tunnel.close(); tunnel.deleteLater()

    def _probed(self, ok, message, health):
        if not self.busy: return
        self.error.setToolTip(message)
        ok = ok and (self.tunnel is None or self.tunnel.state=='ready')
        target = self.reconnect_profile.get('work_target') if self.reconnect and self.reconnect_profile else self.guide.required_target()
        if ok and target:
            actual = local_module('connection_guide').analysis_target(health, self.pending_profile['method'])
            if actual != target:
                self._cleanup(); self._set_busy(False)
                self.error.setText(self._ui('target_mismatch', 'The selected device does not match the server settings. ') +
                    (self._ui('target_remote', 'This server analyzes on another device. Choose “Work on another device” or connect to a PC analysis server.') if actual == 'remote' else
                     self._ui('target_sample', 'Sample servers do not analyze real video.') if actual == 'sample' else
                     self._ui('target_local', 'This server analyzes on this PC. Choose “Work on this device”.') if actual == 'local' else
                     self._ui('target_unknown', 'Could not identify the analysis device from the server. Check the server settings.')))
                return
        if ok and self.opening:
            self._probed_server_instance_id = local_module('connection_resume').server_identity(health.get('instance_id'))
            if self.reconnect and (not self.reconnect_server_instance_id
                    or self._probed_server_instance_id != self.reconnect_server_instance_id):
                self._cleanup(); self._set_busy(False)
                self.error.setText(self._ui('reconnect_identity_unverified', 'The previous server could not be verified. Select “Set up a new connection”, then review the server and enabled features.'))
                return
            self._complete(self.pending_profile)
            return
        self._cleanup(); self._set_busy(False)
        self.error.setToolTip(message)
        self.error.setText(message)
        if ok:
            device = health.get('device') if isinstance(health.get('device'),dict) else {}
            self.error.setText(message + self._ui('runtime_prefix', '\nExecution mode: ') + str(health.get('mode',self._ui('unknown', 'Not available'))) + self._ui('last_success_prefix', ' · Last successful device record: ') + str(device.get('last_ok_at') or self._ui('none', 'None')) + self._ui('historical_note', ' (This is a saved server record. It may differ from the current connection status.)'))

    def _complete(self, profile):
        if self._new_connection_blocked(): return
        try:
            resume = local_module('connection_resume')
            if self.reconnect:
                if (not self.reconnect_profile
                        or self.profiles_module.identity(profile) != self.profiles_module.identity(self.reconnect_profile)
                        or not self.reconnect_server_instance_id
                        or getattr(self, '_probed_server_instance_id', None) != self.reconnect_server_instance_id):
                    raise ValueError(self._ui('reconnect_identity_unverified', 'The previous server could not be verified. Select “Set up a new connection”, then review the server and enabled features.'))
                # This is a transport repair, not a new preference choice. Do
                # not revoke/recreate consent or overwrite another window's
                # saved profile while checking the same native server identity.
                profile = dict(self.reconnect_profile)
            else:
                resume.revoke(self.data_dir)
            profile = dict(profile)
            if not self.reconnect:
                profile.pop('usage', None)
                if self.guide.required_target(): profile['work_target'] = self.guide.required_target()
            if self.guide.required_target() and not self.reconnect:
                usage = self.usage.currentData()
                if usage != 'custom':
                    for key in ('feedback','registration','promotion','configuration','model_deploy','restore','search','restart','stop','server_tools'):
                        getattr(self, key).setChecked(usage == 'run' and key in ('registration','configuration','model_deploy','search','stop'))
                    if self.remember_usage.isChecked(): profile['usage'] = usage
            origin = self.tunnel.origin if self.tunnel else profile['origin']
            if not self.reconnect:
                self.store.save(profile)
            if profile['method'] in ('local','forwarded'):
                path = self.data_dir/'connection.json'; temporary=path.with_suffix('.tmp')
                temporary.write_text(json.dumps({'origin':origin})+'\n',encoding='utf-8'); os.replace(temporary,path)
            options = {'api_url':origin, 'allow_feedback':self.feedback.isChecked(), 'connection_profile':profile}
            if self.guide.required_target(): options['setup_route'] = True   # guided: open New analysis, not the device-search video picker
            for key in ('registration','promotion','configuration','model_deploy','restore','search','restart','stop','server_tools'):
                if getattr(self,key).isChecked(): options['allow_'+key] = True
            if self.reconnect:
                # Disabled UI controls cannot widen the permissions handed to
                # the repaired window; retain exactly the native original set.
                options.update({key: self.reconnect_permissions.get(key) is True for key in resume.PERMISSIONS})
                options['connection_server_instance_id'] = self.reconnect_server_instance_id
                binding = (self.reconnect_consent if resume.current(self.data_dir, self.reconnect_profile,
                    self.reconnect_permissions, self.reconnect_consent) else None)
            else:
                binding = resume.prepare(
                    self.data_dir, profile, options, remember=self.remember_usage.isChecked(),
                    usage=self.usage.currentData() if self.guide.required_target() else None,
                    server_instance_id=getattr(self, '_probed_server_instance_id', None))
            if not self.reconnect and getattr(self, '_probed_server_instance_id', None):
                options['connection_server_instance_id'] = self._probed_server_instance_id
            if binding:
                options['connection_consent'] = binding
            if self.tunnel:
                if self.tunnel.state!='ready': raise ValueError(self._ui('ssh_lost', 'SSH connection lost. Reconnect to continue.'))
                self.tunnel.changed.disconnect(self._tunnel_changed)
                self.tunnel.ready.disconnect(self.probe.start)
                self.tunnel.setParent(None)
                options['connection_transport'],self.tunnel=self.tunnel,None
            self.options = options
        except (OSError,ValueError) as error:
            self._cleanup(); self._set_busy(False); self.error.setText(str(error)); return
        self._set_busy(False); super().accept()

    def accept(self):
        if self.busy: return
        mode = self.mode.currentData()
        try:
            if mode=='api':
                if self.guide.mode.currentData() != 'manual':
                    if not self.guide.selected:
                        self.error.setText(self._ui('select_device', 'Choose a device from the list. If this PC has no analysis server, prepare the analysis environment first. For another device, enter its address or open its connection file.'))
                        return
                    self._begin(True)
                    return
                profile=self.profile_value()
                if self.reconnect or self.fresh_connection or profile['method'] in ('ssh','direct') or self.guide.required_target(): self._begin(True)
                else: self._complete(profile)
                return
            if mode in ('sample','restore'):
                path=Path(self.session.text().strip()); local_module('sample_control').read_descriptor(path)
                self.options={'sample_session' if mode=='sample' else 'restore_session':path}
            else: self.options={}
        except (ValueError,OSError) as error: self.error.setText(str(error)); return
        super().accept()

    def done(self, result):
        self.guide.closed = True
        self.guide.stop()
        self.probe.cancel(); self._cleanup()
        super().done(result)
