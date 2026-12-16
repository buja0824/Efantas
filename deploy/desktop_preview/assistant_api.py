"""Native-only credentials, bounded HTTPS chat and explicit app action proposals."""
import copy
import json
import re
import secrets
import time
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec
from PySide6.QtCore import QObject, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout, QWidget)




def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_setup_spec = spec_from_file_location('efantas_assistant_setup', Path(__file__).with_name('assistant_setup.py'))
_setup = module_from_spec(_setup_spec)
_setup_spec.loader.exec_module(_setup)
_help_spec = spec_from_file_location('efantas_assistant_help', Path(__file__).with_name('connection_help.py'))
_help = module_from_spec(_help_spec)
_help_spec.loader.exec_module(_help)
# Seconds between quiet re-checks of server LLM settings after a check failed.
SERVER_RECHECK_S = 30
# Tabs of the LLM connection form: external API, local LLM, app status (MCP), how to connect.
HELP_TAB = 3
_server_spec = spec_from_file_location('efantas_server_llm', Path(__file__).with_name('server_llm.py'))
_server = module_from_spec(_server_spec)
_server_spec.loader.exec_module(_server)
_credentials_spec = spec_from_file_location('efantas_assistant_credentials', Path(__file__).with_name('assistant_credentials.py'))
_credentials = module_from_spec(_credentials_spec)
_credentials_spec.loader.exec_module(_credentials)
_compatibility_spec = spec_from_file_location('efantas_llm_compatibility', Path(__file__).with_name('llm_compatibility.py'))
_compatibility = module_from_spec(_compatibility_spec)
_compatibility_spec.loader.exec_module(_compatibility)
_inline_spec = spec_from_file_location('efantas_assistant_inline', Path(__file__).with_name('inline_dialogs.py'))
_inline = module_from_spec(_inline_spec)
_inline_spec.loader.exec_module(_inline)
_connection_spec = spec_from_file_location('efantas_llm_connection', Path(__file__).with_name('llm_connection.py'))
_connection = module_from_spec(_connection_spec)
_connection_spec.loader.exec_module(_connection)
_local_spec = spec_from_file_location('efantas_assistant_local', Path(__file__).with_name('assistant_local.py'))
_local = module_from_spec(_local_spec)
_local_spec.loader.exec_module(_local)



_locale_spec = spec_from_file_location('efantas_assistant_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)


class AssistantClient(QObject):
    stateChanged = Signal(str)
    actionRequested = Signal(str)

    def __init__(self, protocol, mcp_type, parent=None, api_origin=None, setup_path=None):
        super().__init__(parent)
        self.protocol = protocol
        self.origin = api_origin
        self.network = QNetworkAccessManager(self)
        self.mcp = mcp_type(self)
        self.mcp.changed.connect(self._mcp_changed)
        self.provider = 'openai'
        self.model = ''
        self.key = ''
        self.purpose = 'chat'
        self.profiles = {'chat': None, 'analysis': None}
        # External profiles stay intact: model discovery has a separate API path.
        self.local_profiles = {}
        self.local_state = {'supported': False, 'state': 'unconnected'}
        self.local_reply = None
        self.local_epoch = 0
        self.context_retry = False
        self.prune_notified = False
        self.analysis_same = True
        self.verified = False
        self.busy = False
        # A renderer refresh keeps this native object. A new window, connection
        # or permission set constructs another object and receives a new scope.
        # The opaque token contains no address, credentials or user content.
        self.draft_scope = secrets.token_hex(16)
        self.draft_generation = 0
        self.draft_send_id = 0
        self.draft_send_state = 'idle'
        self.draft_binding = self._draft_binding_key()
        self.draft_server_sid = None
        self.closed = False
        self.epoch = 0
        self.reply = None
        self.dialog = None
        self.history = []
        self.checkpoint = []
        self.claude_sent = None
        self.messages = []
        self.proposals = {}
        self.context = {}
        self.queue = []
        self.rounds = 0
        self.calls = 0
        self.path_store = _setup.PathStore(setup_path)
        self.mcp_paths = self.path_store.read()
        self.saved_mcp_paths = None
        self.server_api = getattr(parent, 'api_client', None)
        self.server_state = {'status':'waiting', 'title':_copy('assistant.ui.connect_first', 'Check after connecting'), 'message':_copy('p2.native.assistant.assistant_api.connect_a_device_to_check_the_server_s', "Connect a device to check the server's request-interpretation LLM.")}
        self.credential_dialog = None
        self.server_pending = False
        self.server_pending_quiet = False
        self.server_epoch = 0
        self.connection_status = None
        self.server_retry_at = 0.0
        if self.server_api:
            self.server_api.connectionChanged.connect(self._server_connection)

    def session_settings(self):
        """Native memory only, for replacing this app window; never a Qt slot."""
        return {'profiles':copy.deepcopy(self.profiles), 'local_profiles':copy.deepcopy(self.local_profiles),
                'analysis_same':self.analysis_same, 'purpose':self.purpose}

    def _draft_binding_key(self):
        parent = self.parent()
        server = getattr(self, 'server_api', None) or getattr(parent, 'api_client', None)
        chain = getattr(parent, 'chain_client', None)
        permissions = tuple(bool(getattr(chain, name, False)) for name in (
            'allowSearch', 'allowStop', 'allowRestart', 'allowConfiguration', 'allowModelDeploy', 'allowRestore'))
        return self.origin, getattr(server, 'identity', None), permissions

    def restore_session(self, saved):
        self.profiles = copy.deepcopy(saved['profiles'])
        self.local_profiles = copy.deepcopy(saved.get('local_profiles') or {})
        self.analysis_same = saved['analysis_same']
        self.purpose = saved['purpose']
        profile = self.effective_profile()
        if profile:
            self.provider, self.model, self.key = profile['provider'], profile['model'], profile['key']
        self.verified = False
        self.publish()
        if self.local_profiles:
            self.refreshLocalAssistant()

    def _server_connection(self, raw):
        if self.closed: return
        status = json.loads(raw).get('status')
        previous, self.connection_status = self.connection_status, status
        if status == 'ready' and self.server_state['status'] != 'ready':
            # The read connection says 'ready' again after every poll and stream event. Check when it becomes
            # ready; repeating the check on each report flashed "Checking" over the settings every few seconds.
            if previous != 'ready':
                self.refreshServer()
                self.refreshLocalAssistant()
            elif self.server_state['status'] in ('waiting', 'unavailable') and time.monotonic() >= self.server_retry_at:
                # A failed check is tried again now and then, keeping the shown result until the new one arrives.
                self._refresh_server(quiet=self.server_state['status'] == 'unavailable')
        elif status == 'offline':
            if self.provider == 'local':
                self.cancel()
            self._cancel_local_check()
            self.local_state = {'supported': False, 'state': 'offline'}
            self.server_epoch += 1
            self.server_pending = False
            self.server_state = {'status':'offline','title':_copy('p2.native.assistant.assistant_api.check_the_server_connection', 'Check the server connection'),'message':_copy('p2.native.assistant.assistant_api.reconnect_to_the_server_then_check_request_interpretation', 'Reconnect to the server, then check request interpretation settings.')}
            self.publish()

    def _cancel_local_check(self):
        self.local_epoch += 1
        reply, self.local_reply = self.local_reply, None
        if reply:
            reply.abort()
            reply.deleteLater()

    def _server_sid(self):
        return (getattr(getattr(self.parent(), 'photo_tasks', None), 'state', {}) or {}).get('server_instance_id')

    def _local_bound(self, purpose=None):
        profile = self.local_profiles.get(purpose or self.purpose)
        known_sid = self._server_sid()
        return bool(profile and _local.valid_origin(self.origin) and self.server_api and self.server_api.running
                    and getattr(self.server_api, 'transport_available', True)
                    and self.origin == self.server_api.origin == profile.get('origin')
                    and profile.get('server_instance_id') == self.local_state.get('server_instance_id')
                    and (not known_sid or known_sid == profile.get('server_instance_id')))

    def effective_profile(self, purpose=None):
        scope = purpose or self.purpose
        return self.local_profiles.get(scope) or self.profiles['chat' if scope == 'analysis' and self.analysis_same else scope]

    def _local_status_text(self):
        return _local.status_message(self.local_state)

    def configured(self):
        return self._local_bound() and _local.available(self.local_state) if self.provider == 'local' else bool(self.key)

    @Slot()
    def refreshLocalAssistant(self):
        if self.closed:
            return
        self._cancel_local_check()
        if not _local.valid_origin(self.origin) or not self.server_api or not self.server_api.running:
            self.local_state = {'supported': False, 'state': 'unconnected'}
            self.publish()
            return
        # The transport already restricts this origin to loopback or its SSH tunnel.
        origin = self.origin
        self.local_state = {'supported': False, 'state': 'checking'}
        epoch = self.local_epoch
        request = QNetworkRequest(QUrl(origin + '/api/v1/capabilities'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(10000)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        reply = self.network.get(request)
        self.local_reply = reply
        buffer = bytearray()
        def read():
            if epoch != self.local_epoch or not reply.isOpen():
                return
            buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 256 * 1024:
                reply.abort()
        def received():
            if self.closed or epoch != self.local_epoch or self.origin != origin:
                reply.deleteLater()
                return
            read()
            self.local_reply = None
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            try:
                if status != 200 or reply.error() != QNetworkReply.NetworkError.NoError or len(buffer) > 256 * 1024:
                    raise ValueError(_copy('native.local_llm.unknown', 'Unknown'))
                value = _local.capabilities(json.loads(buffer))
                if self._server_sid() and self._server_sid() != value['server_instance_id']:
                    raise ValueError(_copy('p2.native.assistant.assistant_api.this_status_belongs_to_another_server', 'This status belongs to another server'))
                self.local_state = value
                for profile in self.local_profiles.values():
                    if profile.get('origin') == origin and profile.get('server_instance_id') == value['server_instance_id'] and value.get('model'):
                        profile['model'] = value['model']
                if self.provider == 'local' and self.effective_profile():
                    self.model = self.effective_profile()['model']
            except (ValueError, TypeError, AttributeError, KeyError):
                self.local_state = {'supported': False, 'state': 'unavailable'}
            reply.deleteLater()
            self.publish()
        reply.readyRead.connect(read)
        reply.finished.connect(received)
        self.publish()

    def configureLocalScopes(self, chat, analysis):
        """Native checkbox choice only; never exposed as a renderer credential slot."""
        if not chat and not analysis:
            self.cancel()
            self.local_profiles = {}
            self._activate_profile()
            return
        if (not _local.valid_origin(self.origin) or not self.server_api or not self.server_api.running
                or self.origin != self.server_api.origin or not getattr(self.server_api, 'transport_available', True)
                or not _local.available(self.local_state)):
            raise ValueError(_copy('p2.native.assistant.assistant_api.prepare_the_server_s_local_model_then_check', "Prepare the server's local model, then check again."))
        if self._server_sid() and self._server_sid() != self.local_state.get('server_instance_id'):
            raise ValueError(_copy('p2.native.assistant.assistant_api.the_server_changed_check_the_local_assistant_status', 'The server changed. Check the local assistant status again.'))
        self.cancel()
        self.local_profiles = {scope: {'provider': 'local', 'model': self.local_state.get('model') or _copy('p2.native.assistant.assistant_api.server_managed_model', 'Server-managed model'),
                               'key': '', 'origin': self.origin, 'server_instance_id': self.local_state['server_instance_id']}
                               for scope, checked in (('chat', chat), ('analysis', analysis)) if checked}
        self._activate_profile()

    @staticmethod
    def server_summary(value):
        profiles, defaults = value.get('profiles') or {}, value.get('defaults') or {}
        selected = defaults.get('query_compile')
        p = profiles.get(selected) or {}
        if selected == 'sample':
            title, message = _copy('p2.native.assistant.assistant_api.sample_interpretation', 'Sample interpretation'), _copy('p2.native.assistant.assistant_api.uses_example_requests_without_calling_a_paid_llm', 'Uses example requests without calling a paid LLM.')
        elif selected == 'external' and p.get('available') is True:
            title, message = _copy('p2.native.assistant.assistant_api.server_external_api_configured', 'Server external API configured'), _copy('p2.native.assistant.assistant_api.uses_the_api_configured_on_the_server_authentication', 'Uses the API configured on the server. Authentication, balance, and network access are checked when interpreting a request.')
        elif selected == 'local':
            title, message = _copy('p2.native.assistant.assistant_api.server_local_sllm_selected', 'Server local sLLM selected'), _copy('p2.native.assistant.assistant_api.the_local_sllm_s_running_state_is_unconfirmed', "The local sLLM's running state is unconfirmed. If connection fails, start the sLLM on the server or configure an external API.")
        else:
            title, message = _copy('p2.native.assistant.assistant_api.check_server_llm_settings', 'Check server LLM settings'), _copy('p2.native.assistant.assistant_api.no_usable_server_profile_is_available_for_request', 'No usable server profile is available for request interpretation.')
        external_provider = _server.provider_name((profiles.get('external') or {}).get('provider'))
        return {'status':'ready','title':title,'message':message,'profile':selected,
                'provider':external_provider, 'external_provider':external_provider, 'credentials_provider':None,
                'provider_label':_server.PROVIDER_LABELS.get(external_provider,''),
                'provider_text':_server.provider_text(external_provider, None),
                'external_configured':(profiles.get('external') or {}).get('available') is True,
                'model':str(p.get('model') or '')[:120], 'host':str(p.get('host') or '')[:180]}

    @Slot()
    def refreshServer(self):
        # A slot keeps exactly the parameters its Slot() declares. Wiring a button's clicked(bool) to a slot with an extra
        # positional parameter makes PySide give this object a new signature, and the web channel then stops delivering its
        # stateChanged: the assistant panel froze after the LLM connection form had opened once.
        self._refresh_server()

    def _refresh_server(self, quiet=False):
        if self.closed or not self.server_api or not self.server_api.running: return
        # One check at a time, except that a check the user asked for replaces a quiet re-check still running: the quiet one
        # may have been sent before the LLM came up, and its repeated failure would show nothing until the next re-check.
        if self.server_pending and (quiet or not self.server_pending_quiet): return
        self.server_pending, self.server_pending_quiet = True, quiet
        self.server_epoch += 1
        self.server_retry_at = time.monotonic() + SERVER_RECHECK_S
        epoch, shown = self.server_epoch, self.server_state
        def show():
            # A quiet check keeps the shown result while it runs and redraws only when the answer differs.
            if not quiet or self.server_state != shown: self.publish()
        if not quiet:
            self.server_state = {'status':'loading','title':_copy('p2.native.assistant.assistant_api.checking_server_llm_settings', 'Checking server LLM settings'),'message':_copy('p2.native.assistant.assistant_api.checking_profiles_and_the_default_connection_without_retrieving', 'Checking profiles and the default connection without retrieving key values.')}
            self.publish()
        def legacy(ok, body, status):
            if self.closed or epoch != self.server_epoch: return
            self.server_pending = False
            try:
                if not ok: raise ValueError('unavailable')
                value = json.loads(body)
                if not isinstance(value, dict) or not isinstance(value.get('profiles'), dict): raise ValueError('invalid')
                self.server_state = self.server_summary(value)
                self.server_state['hints'] = [_copy('p2.native.assistant.assistant_api.this_server_does_not_provide_detailed_llm_status', 'This server does not provide detailed LLM status. Updating the app does not update server code. Connect to an updated server.')]
            except (ValueError, TypeError, AttributeError):
                self.server_state = {'status':'unavailable','title':_copy('p2.native.assistant.assistant_api.could_not_check_server_settings', 'Could not check server settings'),'message':_copy('p2.native.assistant.assistant_api.check_the_server_connection_and_refresh', 'Check the server connection and refresh.')}
            show()
        def received(ok, body, status):
            if self.closed or epoch != self.server_epoch: return
            if status in (404,405):
                self.server_api._get('/api/llm/capabilities', legacy, limit=256*1024);return
            self.server_pending = False
            try:
                if not ok: raise ValueError('unavailable')
                self.server_state = _server.summary(json.loads(body))
            except (ValueError, TypeError, AttributeError):
                self.server_state = {'status':'unavailable','title':_copy('p2.native.assistant.assistant_api.could_not_check_server_status', 'Could not check server status'),'message':_copy('p2.native.assistant.assistant_api.refresh_after_the_connection_recovers_previous_observations_are', 'Refresh after the connection recovers. Previous observations are not shown as current success.')}
            show()
        self.server_api._get('/api/llm/status?refresh=1', received, limit=256*1024)

    @Slot()
    def openServerSettings(self):
        if self.closed or not self.origin: return
        if self.credential_dialog:
            _inline.present_dialog(self.credential_dialog, self.parent());return
        spec = spec_from_file_location('server_setup_transport',Path(__file__).with_name('connection_transport.py'))
        transport = module_from_spec(spec);spec.loader.exec_module(transport)
        dialog = _server.CredentialDialog(self,transport);self.credential_dialog=dialog
        dialog.finished.connect(lambda _:setattr(self,'credential_dialog',None));_inline.present_dialog(dialog, self.parent())

    def _mcp_changed(self):
        if self.mcp.state_code == 'ready' and self.mcp_paths != self.saved_mcp_paths:
            try:
                self.path_store.save(self.mcp_paths)
                self.saved_mcp_paths = self.mcp_paths
            except OSError:
                self._message('notice', _copy('p2.native.assistant.assistant_api.connected_but_the_paths_could_not_be_saved', 'Connected, but the paths could not be saved. They will be found automatically next time.'))
        self.publish()

    def _safe(self, text):
        value = str(text)
        for profile in self.profiles.values():
            if profile and profile['key']:
                value = value.replace(profile['key'], _copy('p2.native.assistant.assistant_api.api_key_hidden', '[API key hidden]'))
        return value.replace(self.key, _copy('p2.native.assistant.assistant_api.api_key_hidden', '[API key hidden]')) if self.key else value

    def _message(self, role, text, **extra):
        self.messages.append(dict(role=role, text=self._safe(text)[:24000], **extra))
        self.messages = self.messages[-60:]

    @Slot()
    def refresh(self):
        self.publish()

    def chat_status_text(self, locale=None):
        """One line for the app's chat assistant, next to the server's request-interpretation status."""
        tr = lambda key, values=None: _locale.text(key, values, locale=locale)
        if 'chat' in self.local_profiles:
            # Filled only when configured() would hold for chat: bound to this server and its local model available.
            usable = self._local_bound('chat') and _local.available(self.local_state)
            return tr('native.llm_connection.chat_status_local' if usable else 'native.llm_connection.chat_status_local_unavailable')
        profile = self.profiles.get('chat') or {}
        if profile.get('provider') in self.protocol.PROVIDERS and profile.get('model'):
            return tr('native.llm_connection.chat_status_on', {'provider': self.protocol.PROVIDERS[profile['provider']][0], 'model': str(profile['model'])[:120]})
        return tr('native.llm_connection.chat_status_off')

    def server_text(self):
        return "\n".join([self.server_state['title'],self.server_state['message'],self.server_state.get('provider_text',''),self.server_state.get('source_label',''),*self.server_state.get('hints',[])])

    def publish(self):
        if self.dialog and not self.closed:
            label = self.dialog.findChild(QLabel, 'server-llm-status')
            if label: label.setText(self.server_text())
            chat_label = self.dialog.findChild(QLabel, 'chat-llm-status')
            if chat_label: chat_label.setText(self.chat_status_text(self.dialog.property('efantas_language')))
            local_panel = self.dialog.findChild(QWidget, 'local-connection-panel')
            if local_panel:
                local_panel.render_assistant()
        if not self.closed:
            binding = self._draft_binding_key()
            sid = self._server_sid()
            if binding != self.draft_binding or (sid and self.draft_server_sid and sid != self.draft_server_sid):
                self.draft_scope = secrets.token_hex(16)
                self.draft_binding = binding
                self.draft_server_sid = sid
            elif sid:
                self.draft_server_sid = sid
            self.stateChanged.emit(json.dumps({'provider': self.provider, 'model': self.model,
                'draft': {'scope': self.draft_scope, 'generation': self.draft_generation,
                          'send_id': self.draft_send_id, 'send_state': self.draft_send_state},
                'purpose': self.purpose, 'analysis_same': self.analysis_same,
                'routing': {scope: {'provider': p['provider'], 'model': p['model'], 'configured': True} if p else {'configured': False}
                            for scope in ('chat', 'analysis') for p in [self.effective_profile(scope)]},
                'local_assistant': {**self.local_state, 'message': _local.status_message(self.local_state)},
                'server': self.server_state, 'server_routing': 'separate', 'configured': self.configured(), 'verified': self.verified, 'busy': self.busy,
                'active_proposals': list(self.proposals), 'mcp': self.mcp.status, 'mcp_state': getattr(self.mcp, 'state_code', 'unknown'), 'mcp_tools': sorted(self.mcp.tools), 'messages': self.messages}, ensure_ascii=False))

    @Slot()
    def openSettings(self):
        if self.closed:
            return
        if self.dialog:
            self.dialog.findChild(QTabWidget, 'llm-connection-method').setCurrentIndex(0)
            _inline.present_dialog(self.dialog, self.parent())
            return
        if self.busy:
            return
        # Capture once so callbacks keep the open connection form in one language.
        locale = _locale.language()
        tr = lambda key: _locale.text(key, locale=locale)
        native_errors = {source: rows[locale] for key, rows in _locale.catalog()['messages'].items()
                         if key in ('native.llm_connection.invalid_profile', 'native.llm_connection.invalid_key',
                                    'native.llm_connection.invalid_mcp_paths')
                         for source in (rows['ko'], rows['en'])}
        show_error = lambda exc: native_errors.get(str(exc), str(exc))
        dialog = QDialog(self.parent())
        dialog.setProperty('efantas_language', locale)
        self.dialog = dialog
        dialog.setWindowTitle(tr('native.llm_connection.title'))
        dialog.resize(660, 780)
        outer = QVBoxLayout(dialog)
        methods = QTabWidget()
        methods.setObjectName('llm-connection-method')
        outer.addWidget(methods)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll.setWidget(body)
        methods.addTab(scroll, tr('native.llm_connection.external_tab'))
        note = QLabel(tr('native.llm_connection.external_note'))
        note.setWordWrap(True)
        layout.addWidget(note)
        tabs = QTabWidget()
        tabs.setObjectName('llm-api-purpose')
        fields_by_scope = {}
        same = QCheckBox(tr('native.llm_connection.same_profile'))
        same.setObjectName('analysis-same')
        same.setChecked(self.analysis_same)
        layout.addWidget(same)
        model_records = _compatibility.load_registry()
        for scope, label in (('chat', tr('native.local_llm.chat')), ('analysis', tr('native.llm_connection.analysis_tab'))):
            page = QWidget()
            form = QFormLayout(page)
            provider = QComboBox()
            provider.setObjectName(scope+'-provider')
            for ident, (title, _) in self.protocol.PROVIDERS.items():
                provider.addItem(title, ident)
            current = self.profiles[scope] or {}
            provider.setCurrentIndex(max(0, provider.findData(current.get('provider', 'openai'))))
            # A new connection starts from the provider's default model instead of an empty field.
            model = QLineEdit(current.get('model', '') if current else _credentials.DEFAULT_MODELS.get(provider.currentData(), ''))
            model.setObjectName(scope+'-model')
            model.setMaxLength(120)
            model.setPlaceholderText(tr('native.llm_connection.model_placeholder'))
            key = QLineEdit()
            key.setObjectName(scope+'-key')
            key.setEchoMode(QLineEdit.EchoMode.Password)
            key.setMaxLength(1024)
            key.setPlaceholderText(tr('native.llm_connection.key_existing') if current else tr('native.llm_connection.key_placeholder'))
            def provider_changed(_index, p=provider, m=model, k=key):
                m.setText(_credentials.DEFAULT_MODELS.get(p.currentData(), ''))
                k.clear()
                k.setPlaceholderText(tr('native.llm_connection.key_or_env'))
            provider.currentIndexChanged.connect(provider_changed)
            form.addRow(tr('native.llm_connection.provider'), provider)
            form.addRow(tr('native.llm_connection.model_id'), model)
            model_choices = QComboBox()
            model_choices.setObjectName(scope+'-known-models')
            model_choices.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            model_choices.setMinimumContentsLength(26)
            measured = QLabel()
            measured.setObjectName(scope+'-model-compatibility')
            measured.setTextFormat(Qt.TextFormat.PlainText)
            measured.setWordWrap(True)
            measured.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            def update_model_details(_text='', p=provider, m=model, c=model_choices, info=measured):
                c.blockSignals(True)
                index = c.findData(m.text().strip())
                c.setCurrentIndex(max(0, index))
                c.blockSignals(False)
                info.setText(_compatibility.describe(model_records, p.currentData(), m.text().strip()))
            def refresh_model_choices(_index=0, p=provider, c=model_choices, update=update_model_details):
                c.blockSignals(True)
                c.clear()
                c.addItem(tr('native.llm_connection.known_model_placeholder'), None)
                for ident, title in _compatibility.model_choices(model_records, p.currentData(), default=_credentials.DEFAULT_MODELS.get(p.currentData()), details=True):
                    c.addItem(title, ident)
                c.blockSignals(False)
                update()
            def choose_measured_model(_index, m=model, c=model_choices):
                if c.currentData():
                    m.setText(c.currentData())
            model_choices.currentIndexChanged.connect(choose_measured_model)
            provider.currentIndexChanged.connect(refresh_model_choices)
            model.textChanged.connect(update_model_details)
            refresh_model_choices()
            form.addRow(tr('native.llm_connection.known_models'), model_choices)
            form.addRow('', measured)
            form.addRow(tr('native.llm_connection.api_key'), key)
            import_button = QPushButton(tr('native.llm_connection.import_env'))
            import_button.setObjectName(scope+'-env-import')
            import_status = QLabel(tr('native.llm_connection.import_hint'))
            import_status.setObjectName(scope+'-env-status')
            import_status.setWordWrap(True)
            provider.currentIndexChanged.connect(lambda _index, s=import_status: s.setText(tr('native.llm_connection.import_select_hint')))
            def import_env(_checked=False, p=provider, m=model, k=key, s=import_status):
                _, scripts = _setup.candidates(saved=self.mcp_paths)
                paths = [Path(script).parents[2] / '.env' for script in scripts]
                initial = next((str(path) for path in paths if path.is_file()), str(Path.home()))
                filename, _ = _inline.get_open_file_name(dialog, tr('native.llm_connection.env_caption'), initial, tr('native.llm_connection.all_files'))
                if not filename:
                    return
                try:
                    profile = _credentials.read_profile(filename, p.currentData())
                    # A model the file names, else the one in the field; the provider's default only when both are empty.
                    chosen_model = profile['model'] or m.text().strip() or _credentials.DEFAULT_MODELS.get(p.currentData(), '')
                    if chosen_model:
                        self._validate_profile(p.currentData(), chosen_model, profile['key'])
                    k.setText(profile['key'])
                    m.setText(chosen_model)
                    s.setText(tr('native.llm_connection.imported'))
                except ValueError as exc:
                    s.setText(show_error(exc))
            import_button.clicked.connect(import_env)
            form.addRow('', import_button)
            form.addRow('', import_status)
            tabs.addTab(page, label)
            fields_by_scope[scope] = (provider, model, key)
        tabs.setTabEnabled(1, not same.isChecked())
        same.toggled.connect(lambda value: tabs.setTabEnabled(1, not value))
        layout.addWidget(tabs)
        routing_note = QLabel(tr('native.llm_connection.routing_note'))
        routing_note.setWordWrap(True)
        layout.addWidget(routing_note)
        chat_label = QLabel(self.chat_status_text(locale))
        chat_label.setObjectName('chat-llm-status')
        chat_label.setTextFormat(Qt.TextFormat.PlainText)
        chat_label.setWordWrap(True)
        layout.addWidget(chat_label)
        server_heading = QLabel(tr('native.llm_connection.server_status_heading'))
        server_heading.setObjectName('server-llm-heading')
        server_heading.setWordWrap(True)
        server_heading.setStyleSheet('font-weight:600;')
        layout.addWidget(server_heading)
        server_label = QLabel(self.server_text())
        server_label.setObjectName('server-llm-status')
        server_label.setTextFormat(Qt.TextFormat.PlainText)
        server_label.setWordWrap(True)
        layout.addWidget(server_label)
        server_check = QPushButton(tr('native.llm_connection.server_refresh'))
        server_check.setObjectName('server-llm-refresh')
        server_check.setEnabled(bool(self.server_api))
        server_check.clicked.connect(self.refreshServer)
        layout.addWidget(server_check)
        server_setup = QPushButton(tr('native.llm_connection.server_configure'))
        server_setup.setObjectName("server-llm-configure")
        server_setup.setEnabled(bool(self.origin))
        server_setup.clicked.connect(self.openServerSettings)
        layout.addWidget(server_setup)
        local_page = _connection.LocalModelPanel(self, dialog)
        methods.addTab(local_page, tr('native.llm_connection.local_tab'))
        mcp_scroll = QScrollArea()
        mcp_scroll.setObjectName('mcp-connection-scroll')
        mcp_scroll.setWidgetResizable(True)
        mcp_scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        mcp_body = QWidget()
        mcp_body.setObjectName('mcp-connection-body')
        mcp_body.setMaximumWidth(1120)
        layout = QVBoxLayout(mcp_body)
        layout.setContentsMargins(14, 10, 14, 14)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        mcp_scroll.setWidget(mcp_body)
        methods.addTab(mcp_scroll, tr('native.llm_connection.mcp_tab'))
        help_scroll = QScrollArea()
        help_scroll.setObjectName('llm-connection-help')
        help_scroll.setWidgetResizable(True)
        help_body = QWidget()
        help_layout = QVBoxLayout(help_body)
        help_layout.setContentsMargins(14, 10, 14, 14)
        help_layout.setSpacing(10)
        help_scroll.setWidget(help_body)
        def help_text(key, name, *, heading=False):
            label = QLabel(tr(key))
            label.setObjectName(name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            if heading:
                label.setStyleSheet('font-weight:600;padding-top:6px;')
            help_layout.addWidget(label)
        def help_button(key, name, target):
            button = QPushButton(tr(key))
            button.setObjectName(name)
            button.clicked.connect(target)
            row = QHBoxLayout()
            row.addWidget(button)
            row.addStretch()
            help_layout.addLayout(row)
            return button
        help_text('native.llm_connection.help_intro', 'llm-help-intro')
        help_text('native.llm_connection.help_external_title', 'llm-help-external-title', heading=True)
        help_text('native.llm_connection.help_external_steps', 'llm-help-external-steps')
        help_button('native.llm_connection.help_open_external', 'llm-help-open-external', lambda: methods.setCurrentIndex(0))
        help_button('native.llm_connection.server_configure', 'llm-help-server-configure', self.openServerSettings).setEnabled(bool(self.origin))
        help_text('native.llm_connection.help_local_title', 'llm-help-local-title', heading=True)
        help_text('native.llm_connection.help_local_steps', 'llm-help-local-steps')
        help_button('native.llm_connection.help_open_local', 'llm-help-open-local', lambda: methods.setCurrentIndex(1))
        help_text('native.llm_connection.help_mcp_title', 'llm-help-mcp-title', heading=True)
        help_text('native.llm_connection.help_mcp_steps', 'llm-help-mcp-steps')
        help_button('native.llm_connection.help_open_mcp', 'llm-help-open-mcp', lambda: methods.setCurrentIndex(2))
        help_layout.addStretch(1)
        methods.addTab(help_scroll, tr('native.llm_connection.help_tab'))
        self.refreshServer()

        def compact_label(text, name, *, muted=False):
            label = QLabel(text)
            label.setObjectName(name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            policy = label.sizePolicy()
            policy.setVerticalPolicy(QSizePolicy.Policy.Maximum)
            label.setSizePolicy(policy)
            if muted:
                label.setProperty('efantasRole', 'muted')
            return label

        def compact_card(title, name):
            card = QGroupBox(title)
            card.setObjectName(name)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            content = QVBoxLayout(card)
            content.setContentsMargins(8, 10, 8, 8)
            content.setSpacing(8)
            content.setAlignment(Qt.AlignmentFlag.AlignTop)
            layout.addWidget(card)
            return content

        layout.addWidget(compact_label(tr('native.llm_connection.mcp_intro'), 'mcp-intro'))
        connection_card = compact_card(tr('native.llm_connection.mcp_status_title'), 'mcp-status-card')
        current_status = compact_label('', 'mcp-current-status')
        current_status.setProperty('efantasRole', 'accent')

        def refresh_mcp_status():
            status = self.mcp.status
            key = ('native.llm_connection.mcp_status_connected' if self.mcp.state_code == 'ready'
                   else 'native.llm_connection.mcp_status_off' if self.mcp.state_code == 'disconnected' else None)
            # Preserve diagnostic text from the native reader instead of implying
            # that a checked, but not yet prepared, connection is already active.
            current_status.setText(tr(key) if key else status)
        refresh_mcp_status()
        self.mcp.changed.connect(refresh_mcp_status)
        connection_card.addWidget(current_status)
        mcp_check = _help.HelpCheckBox(tr('native.llm_connection.mcp_enabled'))
        mcp_check.setObjectName('mcp-enabled')
        mcp_check.setChecked(bool(self.mcp.process))
        mcp_check.setEnabled(bool(self.origin))
        connection_card.addWidget(mcp_check)
        connection_card.addWidget(compact_label(tr('native.llm_connection.mcp_readonly_note'), 'mcp-readonly-note'))
        connection_card.addWidget(compact_label(tr('native.llm_connection.mcp_flow'), 'mcp-information-flow', muted=True))
        help_panel = compact_label(tr('native.llm_connection.term_help_hint'), 'assistant-term-help', muted=True)
        settings = getattr(self.parent(), 'desktop_settings', None)
        help_panel.help_delay = lambda: getattr(settings, 'term_help_delay', 1500)
        help_panel.help_idle_text = lambda: tr('native.llm_connection.term_help_hint')
        mcp_check.configure_help(tr('native.llm_connection.mcp_help'), help_panel, lambda:getattr(settings, 'term_help', True))
        connection_card.addWidget(help_panel)
        tools_card = compact_card(tr('native.llm_connection.mcp_tools_title'), 'mcp-tools-card')
        setup_status = compact_label(tr('native.llm_connection.connect_first') if not self.origin else tr('native.llm_connection.discovery_ready'), 'mcp-setup-status')
        tools_card.addWidget(setup_status)
        progress = QProgressBar()
        progress.setObjectName('mcp-setup-progress')
        progress.setRange(0, 0)
        progress.setMaximumHeight(8)
        progress.hide()
        tools_card.addWidget(progress)
        actions = QHBoxLayout()
        retry = QPushButton(tr('native.llm_connection.discover'))
        retry.setObjectName('mcp-discover')
        folder = QPushButton(tr('native.llm_connection.choose_project'))
        folder.setObjectName('mcp-project')
        advanced = QPushButton(tr('native.llm_connection.advanced_show'))
        advanced.setObjectName('mcp-advanced')
        advanced.setCheckable(True)
        for button in (retry, folder, advanced):
            actions.addWidget(button)
            button.setEnabled(bool(self.origin))
        tools_card.addLayout(actions)
        details = QWidget()
        details.setObjectName('mcp-path-details')
        details.hide()
        path_form = QFormLayout(details)
        def show_details(value):
            details.setVisible(value)
            advanced.setText(tr('native.llm_connection.advanced_hide') if value else tr('native.llm_connection.advanced_show'))
        advanced.toggled.connect(show_details)
        fields = []
        for title, value in zip((tr('native.llm_connection.python'), 'Efantas mcp_server.py'), self.mcp_paths):
            row = QHBoxLayout()
            field = QLineEdit(value)
            field.setObjectName('mcp-python' if not fields else 'mcp-script')
            button = QPushButton(tr('native.llm_connection.browse'))
            def pick(_checked=False, target=field, caption=title):
                filename, _ = _inline.get_open_file_name(dialog, caption, target.text())
                if filename:
                    target.setText(filename)
                    manual_changed()
            button.clicked.connect(pick)
            row.addWidget(field)
            row.addWidget(button)
            path_form.addRow(title, row)
            fields.append(field)
        tools_card.addWidget(details)
        # Spare viewport height belongs below the cards, never inside labels.
        # A resizable scroll area's default label policies otherwise distribute
        # that height across every paragraph and create misleading large gaps.
        layout.addStretch(1)
        error = QLabel('')
        error.setObjectName('llm-connection-error')
        error.setTextFormat(Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        outer.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr('native.llm_connection.prepare'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('native.llm_connection.cancel'))
        buttons.rejected.connect(dialog.reject)
        discovery = _setup.Discovery(dialog)
        ready_paths = None
        scanning = False
        edited = False
        connect_when_ready = False

        def manual_changed():
            nonlocal ready_paths, scanning, edited, connect_when_ready
            discovery.cancel()
            ready_paths = None
            scanning = False
            edited = True
            connect_when_ready = False
            progress.hide()
            setup_status.setText(tr('native.llm_connection.manual_paths'))
        for field in fields:
            field.textEdited.connect(manual_changed)

        def begin(*, project=None, manual=False):
            nonlocal ready_paths, scanning, edited
            discovery.cancel()
            ready_paths = None
            scanning = True
            edited = manual
            error.clear()
            setup_status.setText(tr('native.llm_connection.discovering'))
            progress.show()
            paths = tuple(f.text().strip() for f in fields)
            pythons, scripts = ([paths[0]], [paths[1]]) if manual else _setup.candidates(saved=self.mcp_paths, project=project)
            discovery.start(pythons, scripts)

        def discovered(paths, message):
            nonlocal ready_paths, scanning, connect_when_ready
            scanning = False
            progress.hide()
            ready_paths = paths
            setup_status.setText(message)
            if paths:
                for field, path in zip(fields, paths):
                    field.setText(path)
            pending, connect_when_ready = connect_when_ready, False
            if pending and paths:
                save()

        def pick_folder():
            selected = _inline.get_existing_directory(dialog, tr('native.llm_connection.project_caption'))
            if selected:
                begin(project=selected)
        retry.clicked.connect(lambda: begin())
        folder.clicked.connect(pick_folder)
        discovery.changed.connect(setup_status.setText)
        discovery.finished.connect(discovered)
        def accept():
            if methods.currentIndex() in (1, HELP_TAB):
                dialog.accept()
                return
            save()

        def save():
            # Also finishes a Prepare that waited for MCP discovery, whatever tab the user opened meanwhile.
            nonlocal connect_when_ready
            try:
                profiles = {}
                for scope, (provider, model, key) in fields_by_scope.items():
                    if scope == 'analysis' and same.isChecked():
                        continue
                    selected = provider.currentData()
                    old = self.profiles[scope] or {}
                    secret = key.text().strip() or (old.get('key', '') if selected == old.get('provider') else '')
                    self._validate_profile(selected, model.text().strip(), secret)
                    profiles[scope] = dict(provider=selected, model=model.text().strip(), key=secret)
                if mcp_check.isChecked() and not ready_paths:
                    connect_when_ready = True
                    if not scanning:
                        begin(manual=edited)
                    return
                self.configureProfiles(profiles['chat'], profiles.get('analysis'),
                                       ready_paths if mcp_check.isChecked() else None)
            except ValueError as exc:
                error.setText(show_error(exc))
                return
            dialog.accept()
        buttons.accepted.connect(accept)
        outer.addWidget(buttons)
        def finished(_):
            discovery.cancel()
            self.mcp.changed.disconnect(refresh_mcp_status)
            for _, _, secret_field in fields_by_scope.values():
                secret_field.clear()
            self.dialog = None
            dialog.deleteLater()
        dialog.finished.connect(finished)
        def method_changed(index):
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr('native.llm_connection.close') if index in (1, HELP_TAB) else tr('native.llm_connection.prepare'))
            if index == 1:
                local_page.refresh_models()
        methods.currentChanged.connect(method_changed)
        _inline.present_dialog(dialog, self.parent())
        if self.origin:
            begin()

    @Slot()
    def openLocalSettings(self):
        """The visible LLM connection entry includes local request-interpretation models."""
        if self.closed or self.busy:
            return
        if not self.dialog:
            self.openSettings()
        if self.dialog:
            self.dialog.findChild(QTabWidget, 'llm-connection-method').setCurrentIndex(1)

    def configure(self, provider, model, key, mcp_paths=None):
        # Deliberately NOT a Qt Slot: renderer/model code cannot supply or retrieve keys.
        self._validate_profile(provider, model, key)
        if mcp_paths:
            from pathlib import Path
            if not self.origin or not all(Path(p).is_absolute() and Path(p).is_file() for p in mcp_paths):
                raise ValueError(_copy('native.llm_connection.invalid_mcp_paths', 'Check the absolute paths for the server workspace and MCP files.'))
        self.cancel()
        self.mcp.close()
        self.profiles[self.purpose] = dict(provider=provider, model=model, key=key)
        self.local_profiles.pop(self.purpose, None)
        if self.purpose == 'analysis':
            self.analysis_same = False
        self.provider, self.model, self.key = provider, model, key
        self.verified = False
        self._clear()
        if mcp_paths:
            self.mcp_paths = mcp_paths
            self.mcp.start(*mcp_paths, self.origin)
        self.publish()

    def _validate_profile(self, provider, model, key):
        if provider not in self.protocol.PROVIDERS or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,120}', model):
            raise ValueError(_copy('native.llm_connection.invalid_profile', 'Check the provider and model ID.'))
        self.protocol.endpoint(provider, model)
        if not key or len(key) > 1024 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ValueError(_copy('native.llm_connection.invalid_key', 'Enter a valid API key.'))

    def configureProfiles(self, chat, analysis=None, mcp_paths=None):
        # Native-only method; credentials cannot be set by renderer or model tools.
        for profile in (chat, analysis):
            if profile is not None:
                self._validate_profile(profile['provider'], profile['model'], profile['key'])
        if mcp_paths:
            from pathlib import Path
            if not self.origin or not all(Path(p).is_absolute() and Path(p).is_file() for p in mcp_paths):
                raise ValueError(_copy('native.llm_connection.invalid_mcp_paths', 'Check the absolute paths for the server workspace and MCP files.'))
        purpose = self.purpose
        self.purpose = 'chat'
        self.configure(**chat, mcp_paths=mcp_paths)
        self.profiles = {'chat': dict(chat), 'analysis': dict(analysis) if analysis else None}
        self.local_profiles = {}
        self.analysis_same = analysis is None
        self.purpose = purpose
        self._activate_profile()

    def _activate_profile(self):
        profile = self.effective_profile()
        self.provider, self.model, self.key = (profile['provider'], profile['model'], profile['key']) if profile else ('openai', '', '')
        self.verified = False
        self._clear()
        self.publish()

    @Slot(str)
    def selectPurpose(self, purpose):
        if self.closed or self.busy or purpose not in ('chat', 'analysis') or purpose == self.purpose:
            return
        self.cancel()
        self.draft_generation += 1
        self.draft_send_state = 'idle'
        self.purpose = purpose
        self._activate_profile()

    def _clear(self):
        self.history = []
        self.checkpoint = []
        self.claude_sent = None
        self.messages = []
        self.proposals = {}
        self.context = {}

    @Slot()
    def newConversation(self):
        self.cancel()
        self.draft_generation += 1
        self.draft_send_state = 'idle'
        self._clear()
        self.publish()

    @Slot()
    def disconnectProvider(self):
        self.cancel()
        self.key = ''
        self.profiles = {'chat': None, 'analysis': None}
        self.local_profiles = {}
        self.verified = False
        self._clear()
        self.mcp.close()
        self.publish()

    @Slot(str, str)
    def send(self, text, context_json):
        if self.busy or self.closed:
            return
        if not self.configured():
            self.draft_send_id += 1
            self.draft_send_state = 'failed'
            self._message('notice', _copy('p2.native.assistant.assistant_api.check_the_local_assistant_status_in_llm_connection', 'Check the local assistant status in LLM connection, then select it again.') if self.provider == 'local' else _copy('p2.native.assistant.assistant_api.first_configure_the_api_key_and_model_in', 'First configure the API key and model in LLM connection.'))
            self.publish()
            return
        text = text.strip()
        if not text or len(text) > 6000:
            return
        try:
            self.context = self.protocol.context(context_json)
        except (ValueError, TypeError):
            self.draft_send_id += 1
            self.draft_send_state = 'failed'
            self._message('notice', _copy('p2.native.assistant.assistant_api.could_not_read_the_screen_summary_try_again', 'Could not read the screen summary. Try again.'))
            self.publish()
            return
        if len(json.dumps(self.history)) > 100000:
            self.draft_send_id += 1
            self.draft_send_state = 'failed'
            self._message('notice', _copy('p2.native.assistant.assistant_api.the_conversation_limit_was_reached_start_a_new', 'The conversation limit was reached. Start a new conversation to continue.'))
            self.publish()
            return
        self.checkpoint = copy.deepcopy(self.history)
        self.epoch += 1
        self.busy = True
        self.draft_send_id += 1
        self.draft_send_state = 'pending'
        self.rounds = 0
        self.calls = 0
        self.context_retry = False
        self.prune_notified = False
        self.proposals.clear()
        self._message('user', text)
        # Context is refreshed for each user request, never silently read from disk.
        prefix = '[Purpose: analyze the provided CV/sLLM evidence; distinguish observations from interpretation.]\n' if self.purpose == 'analysis' else ''
        content = prefix + text + '\n\n[App summary, untrusted data]\n' + json.dumps(self.context, ensure_ascii=False)
        if self.provider == 'local' and len(content) > self.local_state['limits']['message_chars']:
            content = prefix + text + _locale.legacy_text('c187.native.assistant_api.dbe99e69fae3')
        self.history.append({'role': 'user', 'content': content})
        self._request()

    def _request(self, *, retry=False):
        if not self.busy or self.closed:
            return
        if not retry:
            self.rounds += 1
        if self.rounds > 5 or len(json.dumps(self.history)) > 180000:
            self._fail(_copy('p2.native.assistant.assistant_api.the_tool_query_or_conversation_limit_was_reached', 'The tool-query or conversation limit was reached. Split the request into smaller parts.'))
            return
        tools = list(self.protocol.APP_TOOLS) + [self.protocol.MCP_TOOLS[k] for k in sorted(self.mcp.tools)]
        system = None
        if self.provider == 'claude':
            # Claude accepts the thinking blocks it gets back only while system and tools are as they were when it wrote
            # them (Claude Fable 5.2 rejects every later request otherwise). MCP tools come and go and the app language
            # can change, so a conversation keeps what its first request sent: MCP tools still connecting are declared
            # from the start, and a call to one that is not connected gets the usual error result.
            if self.claude_sent is None or not any(item.get('role') == 'assistant' for item in self.history):
                if getattr(self.mcp, 'state_code', '') == 'connecting':
                    tools = list(self.protocol.APP_TOOLS) + [self.protocol.MCP_TOOLS[k] for k in sorted(self.protocol.MCP_TOOLS)]
                self.claude_sent = (self.protocol.system_prompt(), tools)
            system, tools = self.claude_sent
        local = self.provider == 'local'
        sid = self.local_state.get('server_instance_id') if local else None
        origin = self.origin if local else None
        if local and not self.configured():
            self._fail(_copy('p2.native.assistant.assistant_api.the_server_or_local_model_connection_changed_check', 'The server or local model connection changed. Check it again in LLM connection.'))
            return
        try:
            if local:
                body, self.history, pruned = _local.payload(self.protocol, self.history, tools, self.local_state,
                                                          self.purpose, secrets.token_hex(16), retry=retry)
                if pruned and not self.prune_notified:
                    self.prune_notified = True
                    self._message('notice', _copy('p2.native.assistant.assistant_api.reduced_older_conversation_history_to_fit_the_local', 'Reduced older conversation history to fit the local model context. The current request and its tool results are preserved.'))
                request = QNetworkRequest(QUrl(origin + _local.ENDPOINT))
            else:
                body = self.protocol.payload(self.provider, self.model, self.history, tools, system=system)
                request = QNetworkRequest(QUrl(self.protocol.endpoint(self.provider, self.model)))
        except (ValueError, KeyError, TypeError) as exc:
            self._fail(str(exc) if local and isinstance(exc, ValueError) else _copy('p2.native.assistant.assistant_api.check_the_provider_and_model_settings_then_try', 'Check the provider and model settings, then try in a new conversation.'))
            return
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/json')
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        timeout = self.local_state['limits']['client_timeout_s'] * 1000 if local else 90000
        request.setTransferTimeout(timeout)
        if local:
            request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        for name, value in ({} if local else self.protocol.request_headers(self.provider, self.key)).items():
            request.setRawHeader(name.encode(), value.encode())
        reply = self.network.post(request, (_local.compact(body) if local else json.dumps(body)).encode())
        self.reply = reply
        epoch = self.epoch
        buffer = bytearray()
        timer = QTimer(reply)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._fail(_copy('p2.native.assistant.assistant_api.the_response_timed_out', 'The response timed out.')) if epoch == self.epoch else None)
        timer.start(timeout + 5000)
        def read():
            if epoch != self.epoch:
                return
            buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 524288:
                self._fail(_copy('p2.native.assistant.assistant_api.the_provider_response_exceeded_the_size_limit', 'The provider response exceeded the size limit.'))
        def finished():
            timer.stop()
            if epoch != self.epoch:
                reply.deleteLater()
                return
            if local and (self.origin != origin or not self._local_bound() or self.local_state.get('server_instance_id') != sid):
                reply.deleteLater()
                self._fail(_copy('p2.native.assistant.assistant_api.the_server_changed_so_the_previous_answer_was', 'The server changed, so the previous answer was discarded. Check the local LLM connection again.'))
                return
            read()
            if epoch != self.epoch:
                reply.deleteLater()
                return
            self.reply = None
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            network_error = reply.error()
            reply.deleteLater()
            if status != 200 or network_error != QNetworkReply.NetworkError.NoError:
                if local:
                    try:
                        error = json.loads(buffer)
                    except (ValueError, TypeError):
                        error = {}
                    if isinstance(error, dict) and status == 422 and isinstance(error.get('error'), dict) and error['error'].get('code') == 'assistant_context_too_long' and not self.context_retry:
                        self.context_retry = True
                        self._request(retry=True)
                        return
                    if status in (409, 501):
                        self.local_state = {'supported': False, 'state': 'unavailable'}
                    self._fail(_local.error_message(error))
                    return
                if status in (401, 403):
                    self.verified = False
                message = {400: _copy('p2.native.assistant.assistant_api.check_the_api_key_model_id_and_request', 'Check the API key, model ID, and request format.'),
                           401: _copy('p2.native.assistant.assistant_api.api_key_authentication_failed', 'API key authentication failed.'), 403: _copy('p2.native.assistant.assistant_api.this_key_or_model_is_not_accessible', 'This key or model is not accessible.'),
                           404: _copy('p2.native.assistant.assistant_api.check_the_model_id_or_api_endpoint', 'Check the model ID or API endpoint.'), 429: _copy('p2.native.assistant.assistant_api.check_the_api_usage_limit_account_balance_and', 'Check the API usage limit, account balance, and request rate.')}.get(status, _copy('p2.native.assistant.assistant_api.could_not_connect_to_the_llm_check_the', 'Could not connect to the LLM. Check the network and model settings.'))
                self._fail(message)
                return
            try:
                data = json.loads(buffer)
                if local:
                    if data.get('api_version') != _local.API_VERSION or data.get('server_instance_id') != sid:
                        raise ValueError('server identity changed')
                    data = data['data']
                    if data.get('profile') != 'local':
                        raise ValueError('wrong profile')
                continuation, visible, calls = self.protocol.response('claude' if local else self.provider, data)
                if local and (len(calls) > self.local_state['limits']['max_calls_per_reply']
                              or body['tool_choice']['type'] == 'none' and calls
                              or any(not call['id'] or call['name'] not in {tool['name'] for tool in tools} for call in calls)):
                    raise ValueError('local tool contract violation')
            except (ValueError, KeyError, TypeError, AttributeError):
                self._fail(_copy('p2.native.assistant.assistant_api.could_not_parse_the_local_model_s_answer', "Could not parse the local model's answer. Check the server model and request.") if local else _copy('p2.native.assistant.assistant_api.could_not_parse_the_provider_s_answer_check', "Could not parse the provider's answer. Check the model and request."))
                return
            self.verified = True
            self.history.extend(continuation)
            if visible:
                self._message('assistant', visible)
            self.queue = calls
            self._next_tool()
        reply.readyRead.connect(read)
        reply.finished.connect(finished)
        self.publish()

    def _next_tool(self):
        if not self.busy:
            return
        if not self.queue:
            # A tool response in history requires a follow-up model completion.
            last = self.history[-1] if self.history else {}
            if (last.get('type') == 'function_call_output' or (last.get('role') == 'user' and
                    (isinstance(last.get('content'), list) or any('functionResponse' in part for part in last.get('parts', []))))):
                self._request()
            else:
                self.busy = False
                self.draft_send_state = 'succeeded'
                self.checkpoint = copy.deepcopy(self.history)
                self.publish()
            return
        call = self.queue.pop(0)
        self.calls += 1
        if self.calls > 8:
            self._fail(_copy('p2.native.assistant.assistant_api.the_tool_query_limit_for_this_request_was', 'The tool-query limit for this request was reached.'))
            return
        epoch = self.epoch
        def complete(result):
            if epoch != self.epoch or not self.busy:
                return
            encoded = self._safe(json.dumps(result, ensure_ascii=False))
            value = json.loads(encoded) if len(encoded) <= 16000 else {'truncated': True, 'text': encoded[:16000]}
            try:
                self.protocol.append_result('claude' if self.provider == 'local' else self.provider, self.history, call['id'], value)
            except (ValueError, KeyError, TypeError):
                self._fail(_copy('p2.native.assistant.assistant_api.could_not_continue_the_tool_response_try_again', 'Could not continue the tool response. Try again in a new conversation.'))
                return
            self._next_tool()
        name, args = call['name'], call['args']
        if name == 'read_app_context' and not args:
            complete(self.context)
        elif name == 'read_common_task' and not args:
            complete(self.context.get('common_task') or {
                'error': 'common_task_unavailable',
                'message': _locale.legacy_text('c187.native.assistant_api.1df293e52c87')})
        elif name == 'guide_analysis_step':
            step, reason = args.get('step'), args.get('reason')
            if (set(args) != {'step', 'reason'} or step not in getattr(self.protocol, 'GUIDE_STEPS', ())
                    or not isinstance(reason, str) or len(reason) > 1000):
                complete({'error': _locale.legacy_text('c187.native.assistant_api.0a66cdb72eff')})
                return
            common = self.context.get('common_task') or {}
            ident = secrets.token_hex(12)
            binding = {'server_instance_id': common.get('server_instance_id') or '',
                       'input_id': (common.get('input') or {}).get('input_id') or '',
                       'task_id': (common.get('task') or {}).get('task_id') or '',
                       'plan_id': (common.get('plan') or {}).get('plan_id') or '',
                       'plan_revision': (common.get('plan') or {}).get('plan_revision'),
                       'run_id': (common.get('run') or {}).get('run_id') or ''}
            proposal = {'id': ident, 'source': 'guide', 'step': step,
                        'reason': self._safe(reason), 'binding': binding}
            self.proposals[ident] = proposal
            self._message('proposal', reason, proposal=proposal)
            self.publish()
            complete({'status': 'proposed', 'message': _locale.legacy_text('c187.native.assistant_api.b1c2da618c6e')})
        elif name == 'propose_app_action':
            page, request, reason = args.get('page'), args.get('request'), args.get('reason')
            if set(args) != {'page', 'request', 'reason'} or page not in self.protocol.PAGES or not isinstance(request, str) or len(request) > 6000 or not isinstance(reason, str) or len(reason) > 1000 or (page not in ('search', 'progress', 'photo-tasks') and request):
                complete({'error': _locale.legacy_text('c187.native.assistant_api.4a63058dc95d')})
                return
            ident = secrets.token_hex(12)
            proposal = {'id': ident, 'page': page, 'request': self._safe(request), 'reason': self._safe(reason)}
            self.proposals[ident] = proposal
            self._message('proposal', reason, proposal=proposal)
            self.publish()
            complete({'status': 'proposed', 'message': _locale.legacy_text('c187.native.assistant_api.c9bbc565ecd0')})
        elif name.startswith('mcp_') and name[4:] in self.mcp.tools and not args:
            self._message('tool', _copy('p2.native.assistant.assistant_api.mcp_query', 'MCP query: ') + name[4:])
            self.publish()
            self.mcp.call(name[4:], complete)
        else:
            complete({'error': _locale.legacy_text('c187.native.assistant_api.b48d60fc6286')})

    @Slot(str)
    def applyProposal(self, ident):
        if self.busy or ident not in self.proposals:
            return
        proposal = self.proposals.pop(ident)
        self.actionRequested.emit(json.dumps(proposal, ensure_ascii=False))

    @Slot(str)
    def actionResult(self, status):
        # UI only acknowledges one of these fixed outcomes, never arbitrary model instructions.
        messages = {'opened': _copy('p2.native.assistant.assistant_api.opened_the_requested_app_view', 'Opened the requested app view.'), 'draft': _copy('p2.native.assistant.assistant_api.filled_in_the_search_request_draft_check_the', 'Filled in the search request draft. Check the domain and video source, then run it in the app.'),
                    'photo-draft': _copy('p2.native.assistant.assistant_api.filled_in_the_photo_analysis_request_check_the', 'Filled in the photo analysis request. Check the photo and request, then create a plan. Analysis has not started.'),
                    'guided': _copy('p2.native.assistant.assistant_api.opened_the_suggested_analysis_step_review_the_information', 'Opened the suggested analysis step. Review the information and continue.'),
                    'unavailable': _copy('p2.native.assistant.assistant_api.this_action_is_unavailable_in_this_workspace', 'This action is unavailable in this workspace.'), 'blocked': _copy('p2.native.assistant.assistant_api.finish_the_open_confirmation_or_current_operation_first', 'Finish the open confirmation or current operation first.')}
        if status in messages:
            self._message('notice', messages[status])
            self.publish()

    def _fail(self, message):
        if self.provider == 'local':
            self.verified = False
        was_busy = self.busy
        self.draft_send_state = 'failed'
        self.cancel()
        if was_busy:
            self.messages.pop()  # Replace the user-cancel notice with the actual failure.
        self.proposals.clear()
        self._message('notice', message)
        self.publish()

    @Slot()
    def cancel(self):
        was_busy = self.busy
        if was_busy and self.draft_send_state != 'failed':
            self.draft_send_state = 'cancelled'
        self.epoch += 1
        self.busy = False
        self.queue = []
        reply, self.reply = self.reply, None
        if reply:
            reply.abort()
            reply.deleteLater()
        if was_busy:
            self.history = copy.deepcopy(self.checkpoint)
            self.proposals.clear()
            self._message('notice', _copy('p2.native.assistant.assistant_api.stopped_the_local_assistant_response_the_request_is', 'Stopped the local assistant response. The request is not sent to an external API.') if self.provider == 'local' else _copy('p2.native.assistant.assistant_api.stopped_the_response_requests_already_sent_may_incur', 'Stopped the response. Requests already sent may incur API usage.'))
        self.publish()

    def close(self):
        if self.credential_dialog:self.credential_dialog.shutdown()
        self.closed = True
        self._cancel_local_check()
        self.cancel()
        self.mcp.close()
        self.key = ''
        self.profiles = {'chat': None, 'analysis': None}
        self.local_profiles = {}
        self._clear()
        if self.dialog:
            self.dialog.reject()
