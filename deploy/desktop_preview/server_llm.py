"""Native server LLM setup. Secrets never enter the renderer or app preferences."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
from urllib.parse import urlsplit
from PySide6.QtCore import QProcess, QTimer, QUrl, Qt
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location


def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_locale_spec = spec_from_file_location('efantas_server_llm_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)
from PySide6.QtWidgets import QBoxLayout, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

CHAT_COMPLETION_URLS = {
    'openai': 'https://api.openai.com/v1/chat/completions',
    # Google documents this endpoint for existing OpenAI-compatible servers.
    'gemini': 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
    'anthropic': 'https://api.anthropic.com/v1/chat/completions',
}
PROVIDER_LABELS = {'openai': 'OpenAI', 'gemini': 'Gemini', 'anthropic': 'Claude'}
PROVIDER_DISPLAY_LABELS = {**PROVIDER_LABELS, 'custom': 'Custom (OpenAI-compatible)'}


def provider_name(value):
    """Only expose known provider codes, never arbitrary server metadata."""
    return value if isinstance(value, str) and value in PROVIDER_DISPLAY_LABELS else None


def provider_text(external, credentials):
    parts = []
    if external: parts.append(_copy('p2.native.assistant.server_llm.server_external_api', 'Server external API: ') + _provider_label(external))
    if credentials and credentials != external: parts.append(_copy('p2.native.assistant.server_llm.saved_settings', 'Saved settings: ') + _provider_label(credentials))
    return ' / '.join(parts) or _copy('p2.native.assistant.server_llm.server_external_api_provider_unconfirmed', 'Server external API provider unconfirmed')

ADVICE = {
    'no_llm':'Register an API key on the server or start its local sLLM.',
    'backend_stale':"The saved key differs from the server's default connection. Reapply the server settings.",
    'auth':'Check the server API key and access permissions.',
    'quota':'Check the API account balance and usage limits.',
    'rate_limit':'Too many requests. Try again shortly.',
    'model_not_found':'Check the model name and permission to use it.',
    'local_down':"The server's local sLLM is not running. Start it or register an API key.",
    'network':'The server could not connect to the external API. Check the network and DNS.',
    'timeout':'The LLM response timed out. Check the server connection.',
    'server':'The LLM provider returned an error. Try again shortly.',
}
ADVICE_KEYS = {'no_llm': 'p2.native.assistant.server_llm.register_an_api_key_on_the_server_or', 'backend_stale': 'p2.native.assistant.server_llm.the_saved_key_differs_from_the_server_s', 'auth': 'p2.native.assistant.server_llm.check_the_server_api_key_and_access_permissions', 'quota': 'p2.native.assistant.server_llm.check_the_api_account_balance_and_usage_limits', 'rate_limit': 'p2.native.assistant.server_llm.too_many_requests_try_again_shortly', 'model_not_found': 'p2.native.assistant.server_llm.check_the_model_name_and_permission_to_use', 'local_down': 'p2.native.assistant.server_llm.the_server_s_local_sllm_is_not_running', 'network': 'p2.native.assistant.server_llm.the_server_could_not_connect_to_the_external', 'timeout': 'p2.native.assistant.server_llm.the_llm_response_timed_out_check_the_server', 'server': 'p2.native.assistant.server_llm.the_llm_provider_returned_an_error_try_again'}


def _advice(code, fallback=None):
    return _copy(ADVICE_KEYS[code], ADVICE[code]) if code in ADVICE_KEYS else fallback


def _provider_label(code):
    return _copy('native.server_llm.custom_provider', PROVIDER_DISPLAY_LABELS[code]) if code == 'custom' else PROVIDER_DISPLAY_LABELS.get(code, '')


def summary(value):
    selected = (value.get('effective') or {}).get('query_compile') or {}
    if not isinstance(selected, dict) or selected.get('profile') not in ('external','local','sample'):
        raise ValueError('invalid status')
    profile = selected['profile']; ext = value.get('external') or {}; creds = value.get('credentials') or {}
    if profile == 'sample':
        title, message = _copy('p2.native.assistant.server_llm.sample_interpretation', 'Sample interpretation'), _copy('p2.native.assistant.server_llm.this_is_a_sample_server_no_real_llm', 'This is a sample server. No real LLM is called.')
    elif profile == 'local':
        ready = (value.get('local') or {}).get('ready') is True
        title = _copy('p2.native.assistant.server_llm.server_local_sllm_response_confirmed', 'Server local sLLM response confirmed') if ready else _copy('p2.native.assistant.server_llm.server_local_sllm_connection_required', 'Server local sLLM connection required')
        message = _copy('p2.native.assistant.server_llm.the_server_health_check_received_a_response', 'The server health check received a response.') if ready else _advice('local_down')
    else:
        if ext.get('reachable') is False: title, message = _copy('p2.native.assistant.server_llm.server_external_api_connection_failed', 'Server external API connection failed'), _advice('network')
        elif ext.get('auth_verified') is True:
            title, message = _copy('p2.native.assistant.server_llm.server_external_api_usage_confirmed', 'Server external API usage confirmed'), _copy('p2.native.assistant.server_llm.a_successful_call_is_recorded_for_this_key', 'A successful call is recorded for this key. Model permissions and balance are checked again when a search is requested.')
        else: title, message = _copy('p2.native.assistant.server_llm.server_external_api_configured', 'Server external API configured'), _copy('p2.native.assistant.server_llm.a_key_is_configured_authentication_model_permissions_and', 'A key is configured. Authentication, model permissions, and account balance still need checking.')
    hints = list(dict.fromkeys(_advice(h.get('kind'), _copy('p2.native.assistant.server_llm.check_the_server_settings', 'Check the server settings.')) for h in (value.get('hints') or [])[:8] if isinstance(h,dict)))
    source = (creds.get('source') or {}).get('key') or {}
    source_label = {'environment':_copy('p2.native.assistant.server_llm.server_environment', 'Server environment'),'user_file':_copy('native.server_llm.user_settings_file', 'Server user configuration file'),'project_env':_copy('p2.native.assistant.server_llm.project_settings_file', 'Project settings file')}.get(source.get('kind'),_copy('p2.native.assistant.server_llm.setting_source_unconfirmed', 'Setting source unconfirmed'))
    if creds.get('env_override'): hints.append(_copy('p2.native.assistant.server_llm.server_environment_values_override_the_file_editing_the', 'Server environment values override the file. Editing the file may not change the effective value.'))
    local = value.get('local') or {}
    local_sllm = {key: local.get(key) if type(local.get(key)) is bool else None for key in ('ready', 'listening')}
    external_provider = provider_name(ext.get('provider')); credentials_provider = provider_name(creds.get('provider'))
    provider = external_provider or credentials_provider
    return {'local_sllm':local_sllm,'status':'ready','observed':True,'title':title,'message':message,'hints':hints,'profile':profile,
            'provider':provider, 'external_provider':external_provider, 'credentials_provider':credentials_provider,
            'provider_label':_provider_label(provider), 'provider_text':provider_text(external_provider, credentials_provider),
            'model':str(ext.get('model') or creds.get('model') or '')[:120], 'source_label':source_label,
            'observed_at':str(value.get('observed_at') or '')[:60], 'external_configured':ext.get('configured') is True}


def local_token(path):
    p=Path(path)
    if not p.is_absolute() or p.name!='admin.token' or p.is_symlink(): raise ValueError(_copy('p2.native.assistant.server_llm.check_the_management_token_location', 'Check the management token location.'))
    flags=os.O_RDONLY | getattr(os,'O_NOFOLLOW',0) | getattr(os,'O_NONBLOCK',0)
    fd=os.open(p,flags)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>512 or (hasattr(os,'getuid') and (info.st_uid!=os.getuid() or info.st_mode & 0o077)):
            raise ValueError(_copy('p2.native.assistant.server_llm.check_the_management_token_owner_and_file_permissions', 'Check the management token owner and file permissions (600).'))
        token=os.read(fd,513).decode().strip()
    finally: os.close(fd)
    return valid_token(token)


def valid_token(token):
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',token): raise ValueError(_copy('p2.native.assistant.server_llm.check_the_management_token_format', 'Check the management token format.'))
    return token


def ssh_token_args(profile,path,transport):
    if not path.startswith('/') or Path(path).name!='admin.token' or any(ord(c)<32 for c in path): raise ValueError(_copy('p2.native.assistant.server_llm.check_the_server_token_location', 'Check the server token location.'))
    args=transport.ssh_arguments(profile,1); i=args.index('-L'); del args[i:i+2]
    args=[a for a in args if a not in ('-N','-v')]
    return args+['head -c 513 -- '+shlex.quote(path)]


class CredentialDialog(QDialog):
    def __init__(self, assistant, transport):
        super().__init__(assistant.dialog or assistant.parent())
        self.assistant=assistant;self.transport=transport;self.origin=assistant.origin;self.busy=False;self.closed=False
        self.locale=_locale.language()
        self.tr=lambda key, values=None: _locale.text(key, values, locale=self.locale)
        self.reply=None;self.process=None;self.meta={};self.can_write=False;self.success=False
        self.profile=dict(getattr(assistant.parent(),'connection_profile',{}) or {})
        self.network=QNetworkAccessManager(self);self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.setWindowTitle(self.tr('native.server_llm.credentials_title'));self.resize(680,780)
        layout=QVBoxLayout(self);layout.setSpacing(12)
        self.note=QLabel(self.tr('native.server_llm.connection_note', {'server': str(self.origin)}));self.note.setWordWrap(True);self.note.setTextFormat(Qt.TextFormat.PlainText);layout.addWidget(self.note)
        self.result=QLabel(self.tr('native.server_llm.checking_management'));self.result.setWordWrap(True);self.result.setTextFormat(Qt.TextFormat.PlainText);self.result.setObjectName('server-credential-result');layout.addWidget(self.result)
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);form.setVerticalSpacing(10);layout.addLayout(form)
        self.provider=QComboBox();self.provider.setObjectName('server-api-provider')
        for name, label in PROVIDER_LABELS.items():self.provider.addItem(label, name)
        self.provider.setEnabled(False)
        self.url=QLineEdit(CHAT_COMPLETION_URLS['openai']);self.model=QLineEdit();self.key=QLineEdit();self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setObjectName('server-api-key');self.model.setObjectName('server-api-model')
        form.addRow(self.tr('native.server_llm.provider'),self.provider);form.addRow(self.tr('native.server_llm.api_url'),self.url);form.addRow(self.tr('native.server_llm.model_name'),self.model);form.addRow(self.tr('native.server_llm.server_key'),self.key)
        self.provider.currentIndexChanged.connect(self.provider_changed)
        self.provider_status=QLabel(self.tr('native.server_llm.checking_provider'));self.provider_status.setObjectName('server-provider-status');self.provider_status.setWordWrap(True);layout.addWidget(self.provider_status)
        reuse=QPushButton(self.tr('native.server_llm.reuse_chat'));reuse.setObjectName('server-reuse-chat');reuse.clicked.connect(self.reuse);layout.addWidget(reuse)
        info=QLabel(self.tr('native.server_llm.provider_help'));info.setWordWrap(True);layout.addWidget(info)
        self.import_path=QLineEdit();self.import_path.setObjectName('server-env-path');self.import_path.setPlaceholderText(self.tr('native.server_llm.env_example'))
        form.addRow(self.tr('native.server_llm.server_file'), self.import_path)
        self.import_button=QPushButton(self.tr('native.server_llm.import_key'));self.import_button.setObjectName('server-credential-import');self.import_button.clicked.connect(self.import_credentials);self.import_button.setEnabled(False);layout.addWidget(self.import_button)
        import_info=QLabel(self.tr('native.server_llm.import_help'));import_info.setWordWrap(True);layout.addWidget(import_info)
        self.consent=QCheckBox(self.tr('native.server_llm.consent'));self.consent.setObjectName('server-credential-consent');layout.addWidget(self.consent)
        self.save_button=QPushButton(self.tr('native.server_llm.save_server'));self.save_button.setObjectName('server-credential-save');self.save_button.clicked.connect(self.save)
        self.reload_button=QPushButton(self.tr('native.server_llm.reload'));self.reload_button.clicked.connect(self.reload)
        self.reload_consent=QCheckBox(self.tr('native.server_llm.reload_consent'));layout.addWidget(self.reload_consent)
        buttons=QHBoxLayout();self.action_buttons=buttons;buttons.addWidget(self.save_button);buttons.addWidget(self.reload_button);close=QPushButton(self.tr('native.server_llm.close'));close.clicked.connect(self.reject);buttons.addWidget(close);layout.addLayout(buttons)
        self.save_button.setEnabled(False);self.reload_button.setEnabled(False)
        QTimer.singleShot(0,self.discover)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # English action labels must fit the center pane as well as a wide window.
        if hasattr(self, 'action_buttons'):
            direction = QBoxLayout.Direction.TopToBottom if self.width() < 560 else QBoxLayout.Direction.LeftToRight
            if self.action_buttons.direction() != direction:
                self.action_buttons.setDirection(direction)

    def provider_label(self, name):
        return self.tr('native.server_llm.custom_provider') if name == 'custom' else PROVIDER_LABELS.get(name, '')

    def provider_changed(self):
        self.key.clear();self.consent.setChecked(False)
        name=self.provider.currentData()
        self.url.setText(CHAT_COMPLETION_URLS[name])
        spec=(self.meta.get('providers') or {}).get(name) or {}
        model=spec.get('default_model')
        self.model.setText(model if isinstance(model,str) and re.fullmatch(r'[A-Za-z0-9._:/-]{1,100}',model) else '')

    def provider_supported(self,name):
        # Older servers silently ignore unknown fields. Only OpenAI is safe there.
        return name=='openai' or name in (self.meta.get('providers') or {})

    def reuse(self):
        if self.busy:return
        profile=self.assistant.profiles.get('chat')
        name='anthropic' if profile and profile.get('provider')=='claude' else (profile or {}).get('provider')
        if not profile or name not in CHAT_COMPLETION_URLS:
            self.result.setText(self.tr('native.server_llm.reuse_missing'));return
        if not self.can_write or not self.provider_supported(name):
            self.result.setText(self.tr('native.server_llm.provider_unsupported'));return
        model=profile['model'].removeprefix('models/') if name=='gemini' else profile['model']
        self.provider.setCurrentIndex(self.provider.findData(name))
        self.url.setText(CHAT_COMPLETION_URLS[name]);self.model.setText(model);self.key.setText(profile['key']);self.consent.setChecked(False)
        self.result.setText(self.tr('native.server_llm.reuse_complete'))

    def request(self,method,path,body,token,done):
        request=QNetworkRequest(QUrl(self.origin+path));request.setTransferTimeout(18000)
        request.setRawHeader(b'Accept-Language', self.locale.encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setRawHeader(b'Content-Type',b'application/json');request.setRawHeader(b'Accept',b'application/json')
        if token:request.setRawHeader(b'X-Efantas-Token',token.encode())
        reply=self.network.sendCustomRequest(request,method.encode(),json.dumps(body).encode() if body is not None else b'');self.reply=reply;buffer=bytearray()
        def read():
            if reply.isOpen():buffer.extend(bytes(reply.readAll()))
            if len(buffer)>256*1024:reply.abort()
        def finished():
            read();self.reply=None
            status=reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            ok=reply.error()==QNetworkReply.NetworkError.NoError and status==200 and len(buffer)<=256*1024
            try:value=json.loads(buffer)
            except (ValueError,UnicodeError):value={}
            reply.deleteLater()
            if not self.closed:done(ok,status,value if isinstance(value,dict) else {})
        reply.readyRead.connect(read);reply.finished.connect(finished)

    def discover(self):
        if self.closed:return
        u=urlsplit(self.origin or '')
        if u.scheme not in ('http','https') or u.hostname not in ('localhost','127.0.0.1','::1'):
            self.result.setText(self.tr('native.server_llm.key_transport'));return
        if self.profile.get('method','local') not in ('local','ssh'):
            self.result.setText(self.tr('native.server_llm.unknown_tunnel'));return
        def done(ok,status,value):
            auth=value.get('auth') or {}
            if not ok or auth.get('header')!='X-Efantas-Token' or not isinstance(auth.get('token_file'),str):
                self.result.setText(self.tr('native.server_llm.management_unsupported'));return
            self.meta=value;self.can_write=True;self.save_button.setEnabled(True);self.reload_button.setEnabled(True)
            self.provider.setEnabled(True)
            for index in range(self.provider.count()):self.provider.model().item(index).setEnabled(self.provider_supported(self.provider.itemData(index)))
            self.import_button.setEnabled(bool((value.get('how') or {}).get('import')))
            name=provider_name(value.get('provider'))
            self.provider_status.setText(self.tr('native.server_llm.saved_provider', {'provider': self.provider_label(name)}) if name else self.tr('native.server_llm.provider_unknown'))
            if name and self.provider_supported(name):self.provider.setCurrentIndex(self.provider.findData(name))
            self.result.setText(self.tr('native.server_llm.saved_location', {'path': str((value.get('user_file') or {}).get('path', self.tr('native.server_llm.user_settings_file')))}))
            self.model.setText(str(value.get('model') or ''));self.url.setText(CHAT_COMPLETION_URLS[self.provider.currentData()])
        self.request('GET','/api/llm/credentials',None,None,done)

    def token(self,done):
        path=self.meta['auth']['token_file']
        if self.profile.get('method')!='ssh':
            try:done(local_token(path))
            except (OSError,ValueError,UnicodeError):self.failed(self.tr('native.server_llm.token_unreadable'))
            return
        executable=shutil.which('ssh')
        if not executable:self.failed(self.tr('native.server_llm.ssh_missing'));return
        proc=QProcess(self);self.process=proc;proc.setProcessEnvironment(self.transport.ssh_environment())
        buffer=bytearray();errors=bytearray();settled=False
        def read():
            buffer.extend(bytes(proc.readAllStandardOutput()));errors.extend(bytes(proc.readAllStandardError()))
            if len(buffer)>513 or len(errors)>8192:proc.kill()
        def finish(*_):
            nonlocal settled
            if settled:return
            settled=True;read();self.process=None
            if not self.closed:
                try:
                    if proc.exitStatus()!=QProcess.ExitStatus.NormalExit or proc.exitCode()!=0:raise ValueError()
                    done(valid_token(buffer.decode().strip()))
                except (ValueError,UnicodeError):self.failed(self.tr('native.server_llm.ssh_token_unreadable'))
            proc.deleteLater()
        proc.readyReadStandardOutput.connect(read);proc.readyReadStandardError.connect(read);proc.finished.connect(finish);proc.errorOccurred.connect(lambda *_:finish() if proc.state()==QProcess.ProcessState.NotRunning else None)
        try:args=ssh_token_args(self.profile,path,self.transport)
        except ValueError:self.failed(self.tr('native.server_llm.invalid_token_path'));return
        proc.start(executable,args)
        QTimer.singleShot(15000,self,lambda:proc.kill() if self.process is proc else None)

    def failed(self,message):
        self.busy=False;self.save_button.setEnabled(self.can_write);self.reload_button.setEnabled(self.can_write);self.result.setText(message)
        if hasattr(self,'provider'):
            self.provider.setEnabled(self.can_write);self.import_button.setEnabled(self.can_write and bool((self.meta.get('how') or {}).get('import')))

    def current_connection(self):
        return not getattr(self.assistant,'closed',False) and self.assistant.origin==self.origin and not getattr(self.assistant.parent(),'transport_failed',False)

    def submit(self,method,path,body):
        if self.busy or not self.can_write:return
        if not self.current_connection():self.result.setText(self.tr('native.server_llm.connection_changed'));return
        blocker=getattr(self.assistant.parent(),'connection_blocker',lambda:'')()
        if blocker:self.result.setText(self.tr('native.server_llm.work_active'));return
        self.busy=True;self.save_button.setEnabled(False);self.reload_button.setEnabled(False);self.result.setText(self.tr('native.server_llm.checking_settings'))
        if hasattr(self,'provider'):self.provider.setEnabled(False);self.import_button.setEnabled(False)
        def ready(token):
            if self.closed:return
            action_consent=self.reload_consent if path=='/api/llm/reload' else self.consent
            if not action_consent.isChecked():
                self.failed(self.tr('native.server_llm.consent_withdrawn'));return
            if not self.current_connection() or getattr(self.assistant.parent(),'connection_blocker',lambda:'')():
                self.failed(self.tr('native.server_llm.context_changed'));return
            def done(ok,status,value):
                self.key.clear();self.consent.setChecked(False);self.reload_consent.setChecked(False)
                if ok and value.get('ok') is True:
                    self.success=True;note=self.tr('native.server_llm.applied')
                    if hasattr(self,'provider_status'):
                        name=provider_name((value.get('credentials') or {}).get('provider'))
                        if name:self.provider_status.setText(self.tr('native.server_llm.saved_provider', {'provider': self.provider_label(name)}))
                    if (value.get('credentials') or {}).get('env_override'):note+=self.tr('native.server_llm.env_override')
                    if (value.get('test') or {}).get('ok') is None and path in ('/api/llm/credentials','/api/llm/credentials/import'):note+=self.tr('native.server_llm.auth_unconfirmed')
                    self.failed(note)
                elif status==422:self.failed(self.tr('native.server_llm.auth_failed'))
                elif status in (401,403):self.failed(self.tr('native.server_llm.permission_denied'))
                elif status in (400,404) and path.endswith('/import'):self.failed(self.tr('native.server_llm.import_failed'))
                else:self.failed(self.tr('native.server_llm.result_unknown'))
                self.assistant.refreshServer()
            self.request(method,path,body,token,done)
        self.token(ready)

    def save(self):
        if not self.consent.isChecked():self.result.setText(self.tr('native.server_llm.save_consent_required'));return
        name=self.provider.currentData()
        if not self.provider_supported(name):self.result.setText(self.tr('native.server_llm.latest_provider'));return
        key=self.key.text().strip();url=self.url.text().strip();model=self.model.text().strip();parsed=urlsplit(url)
        if not re.fullmatch(r'[^\s]{8,512}',key) or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,100}',model):self.result.setText(self.tr('native.server_llm.invalid_key_model'));return
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.path.endswith('/chat/completions'):
            self.result.setText(self.tr('native.server_llm.invalid_url'));return
        self.submit('PUT','/api/llm/credentials',{'api_key':key,'api_url':url,'model':model,'provider':name,'test':True,'require_test_ok':True})

    def import_credentials(self):
        if not self.consent.isChecked():self.result.setText(self.tr('native.server_llm.import_consent_required'));return
        name=self.provider.currentData();path=self.import_path.text().strip()
        if not self.provider_supported(name) or not (self.meta.get('how') or {}).get('import'):
            self.result.setText(self.tr('native.server_llm.latest_import'));return
        if not path.startswith('/') or any(ord(c)<32 for c in path) or len(path)>4096 or not (Path(path).name=='.env' or Path(path).name.endswith('.env')):
            self.result.setText(self.tr('native.server_llm.invalid_env_path'));return
        self.submit('POST','/api/llm/credentials/import',{'path':path,'provider':name,'test':True,'require_test_ok':True})

    def reload(self):
        if not self.reload_consent.isChecked():self.result.setText(self.tr('native.server_llm.reload_consent_required'));return
        self.submit('POST','/api/llm/reload',{})

    def reject(self):
        if self.busy:self.result.setText(self.tr('native.server_llm.await_result'));return
        self.shutdown()

    def shutdown(self):
        self.closed=True;self.key.clear()
        if self.reply:self.reply.abort()
        if self.process:self.process.kill()
        super().reject()


class RoutingDialog(CredentialDialog):
    """Uses the same native-only token transport; no credentials in WebChannel."""
    def __init__(self,assistant,transport,on_changed):
        QDialog.__init__(self,assistant.parent())
        self.assistant=assistant;self.transport=transport;self.origin=assistant.origin;self.busy=False;self.closed=False
        self.locale=_locale.language()
        self.tr=lambda key, values=None: _locale.text(key, values, locale=self.locale)
        self.reply=None;self.process=None;self.meta={};self.can_write=False;self.success=False;self.on_changed=on_changed
        self.profile=dict(getattr(assistant.parent(),'connection_profile',{}) or {})
        self.network=QNetworkAccessManager(self);self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.setWindowTitle(self.tr('native.server_llm.routing_title'));self.resize(720,560)
        layout=QVBoxLayout(self);layout.setSpacing(12)
        note=QLabel(self.tr('native.server_llm.routing_help'))
        note.setWordWrap(True);layout.addWidget(note)
        self.result=QLabel(self.tr('native.server_llm.reading_settings'));self.result.setWordWrap(True);self.result.setTextFormat(Qt.TextFormat.PlainText);layout.addWidget(self.result)
        self.form=QFormLayout();self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);self.form.setVerticalSpacing(10);layout.addLayout(self.form);self.fields={};self.original={};self.revision=None
        self.consent=QCheckBox(self.tr('native.server_llm.routing_consent'));layout.addWidget(self.consent)
        self.save_button=QPushButton(self.tr('native.server_llm.routing_save'));self.save_button.setEnabled(False);self.save_button.clicked.connect(self.save);layout.addWidget(self.save_button)
        close=QPushButton(self.tr('native.server_llm.close'));close.clicked.connect(self.reject);layout.addWidget(close)
        QTimer.singleShot(0,self.discover)
    def discover(self):
        if self.closed:return
        u=urlsplit(self.origin or '')
        if u.scheme not in ('http','https') or u.hostname not in ('localhost','127.0.0.1','::1') or self.profile.get('method','local') not in ('local','ssh'):
            self.result.setText(self.tr('native.server_llm.routing_transport'));return
        def auth(ok,status,value):
            a=value.get('auth') or {}
            if not ok or a.get('header')!='X-Efantas-Token' or not isinstance(a.get('token_file'),str):
                self.result.setText(self.tr('native.server_llm.management_denied'));return
            self.meta=value;self.request('GET','/api/llm/routing',None,None,loaded)
        def loaded(ok,status,value):
            rows=value.get('routing');purposes=value.get('purposes')
            if not ok or not isinstance(rows,dict) or not isinstance(purposes,dict):self.result.setText(self.tr('native.server_llm.routing_unsupported'));return
            self.revision=value.get('revision')
            for purpose in list(purposes)[:16]:
                row=rows.get(purpose) or {};edit=QLineEdit(str(row.get('configured') or ''))
                edit.setMaxLength(80);edit.setObjectName('routing-'+purpose)
                edit.setReadOnly(str(row.get('source','')).startswith('env ') or row.get('source')=='LLM_ROUTING=off')
                label=QLabel(str(purposes[purpose])[:180]);label.setWordWrap(True);label.setTextFormat(Qt.TextFormat.PlainText)
                edit.setToolTip(self.tr('native.server_llm.model_tooltip', {'model': str(row.get('model') or self.tr('native.server_llm.unset')), 'source': str(row.get('source') or self.tr('native.server_llm.unknown'))}))
                self.form.addRow(label,edit);self.fields[purpose]=edit;self.original[purpose]=edit.text()
            self.can_write=True;self.save_button.setEnabled(True);self.result.setText(self.tr('native.server_llm.current_server', {'server': str(self.origin)}))
        self.request('GET','/api/llm/credentials',None,None,auth)
    def failed(self,message):
        self.busy=False;self.save_button.setEnabled(self.can_write);self.result.setText(message)
    def save(self):
        if self.busy or not self.can_write:return
        if not self.current_connection() or self.assistant.parent().connection_blocker():self.failed(self.tr('native.server_llm.reopen_after_check'));return
        if not self.consent.isChecked():self.failed(self.tr('native.server_llm.routing_consent_required'));return
        body={k:e.text().strip() or None for k,e in self.fields.items() if not e.isReadOnly() and e.text().strip()!=self.original[k]}
        if not body:self.failed(self.tr('native.server_llm.routing_unchanged'));return
        if any(v is not None and not re.fullmatch(r'[A-Za-z0-9._:/-]{1,80}',v) for v in body.values()):self.failed(self.tr('native.server_llm.invalid_model_name'));return
        self.busy=True;self.save_button.setEnabled(False);self.result.setText(self.tr('native.server_llm.checking_routing'))
        def current(ok,status,value):
            if not ok or value.get('revision')!=self.revision:self.failed(self.tr('native.server_llm.routing_changed'));return
            self.token(send)
        def send(token):
            if self.closed:return
            if not self.current_connection() or self.assistant.parent().connection_blocker():self.failed(self.tr('native.server_llm.routing_context_changed'));return
            self.request('PUT','/api/llm/routing',body,token,done)
        def done(ok,status,value):
            self.consent.setChecked(False)
            if ok and value.get('ok') is True:
                self.revision=value.get('revision');self.original.update({k:self.fields[k].text().strip() for k in body})
                self.failed(self.tr('native.server_llm.routing_saved'));self.on_changed()
            else:self.failed(self.tr('native.server_llm.routing_result_unknown'));self.can_write=False;self.save_button.setEnabled(False)
        self.request('GET','/api/llm/routing',None,None,current)
    def shutdown(self):
        self.closed=True
        if self.reply:self.reply.abort()
        if self.process:self.process.kill()
        QDialog.reject(self)
