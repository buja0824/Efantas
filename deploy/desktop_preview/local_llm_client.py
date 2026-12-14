"""Native, opt-in local LLM installation client; never downloads on its own.

The server owns installation and inference. Install receipts are process-local:
a missing receipt is unknown, not proof of nonexecution. The local journal is
only used to resume GET requests, never to automatically repeat a mutation.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QMessageBox, QWidget




def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

def _local_module(name):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_local_llm_' + name, Path(__file__).with_name(name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


api_origin = _local_module('read_api').api_origin
_inline = _local_module('inline_dialogs')
_locale = _local_module('app_locale')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')
TERMINAL = {'done', 'failed', 'rejected', 'cancelled'}


def _ui(key, fallback, values=None):
    return _locale.text('native.local_llm.' + key, values, fallback=fallback)


# Presentation metadata is emitted only for app-authored progress. Raw messages,
# server failures and command records retain their original values.
PROGRESS_MESSAGES = {'previous_request': 'Checking the previous local LLM request. Installation or removal will not be sent again.', 'checking_selection': 'Checking the selected model and current server state.', 'not_sent': 'The request was not sent.', 'requesting_remove': 'Requesting model removal on the server.', 'requesting_vision': 'Requesting image-analysis files while keeping the current interpretation model.', 'requesting_install': 'Requesting model installation and activation on the server.', 'install_accepted': 'Installation is in progress. Checking the request record for completion.', 'install_unconfirmed': 'Installation acceptance is unconfirmed. Checking the request record without sending it again.', 'removing': 'The server is removing the model.', 'installing': 'The server is installing the model.', 'removed': 'Model removed. Actual space freed: {freed_mb} MB.', 'vision_done': 'Image-analysis files are ready. The current interpretation model is unchanged.', 'install_done': 'Installation and activation are complete. Check the interpretation results and measured speed.', 'vision_partial': 'Text-model files are ready, but image-input files could not be downloaded. Image analysis is not available yet.', 'cancelled': 'Installation was cancelled. Some downloaded files may remain.', 'rejected': 'The model change request was rejected.', 'install_failed': 'Installation failed. Check the failed stage and current model state.', 'remove_lookup': 'Checking the removal record. The removal request will not be sent again.', 'cancel_requested': 'Cancellation was requested. Wait for the request record to confirm completion.', 'unknown_acknowledged': 'The unresolved record was cleared. This does not confirm that the previous request succeeded. Review the current state before starting a new task.'}


def progress_text(state, locale=None):
    """Use explicit app progress provenance; never infer a translation from text."""
    raw = state.get('message', '')
    if not isinstance(raw, str):
        return str(raw)
    view = state.get('message_presentation')
    if state.get('error') or not isinstance(view, dict) or view.get('source') != raw:
        return raw
    key = view.get('key')
    if not isinstance(key, str) or not key.startswith('local_models.progress.'):
        return raw
    code = key.removeprefix('local_models.progress.')
    source_language = view.get('source_language', 'ko')
    if source_language not in ('ko', 'en'):
        return raw
    template = (PROGRESS_MESSAGES.get(code) if source_language == 'en' else
                _locale.catalog()['messages'].get('native.local_llm.progress_source.' + code, {}).get('ko'))
    values = view.get('values')
    if template is None or not isinstance(values, dict):
        return raw
    if code == 'removed':
        value = values.get('freed_mb')
        if (set(values) != {'freed_mb'} or type(value) not in (int, float)
                or not math.isfinite(value) or value < 0):
            return raw
    elif values:
        return raw
    if template.format(**values) != raw:
        return raw
    return _locale.text(key, values, locale=locale, fallback=raw)



def confirmation_copy(overview, model, server_id, *, remove=False, vision=False, locale=None):
    """Localize app confirmation prose while preserving server-provided details."""
    tr = lambda key, values=None: _locale.text('native.local_llm.confirmation.' + key, values, locale=locale)
    runtime = overview.get('runtime') or {}
    remote = overview['mode'] == 'remote_device'
    values = {'model_title': model.get('title') or model['id'], 'server': server_id,
              'model_id': model['id'], 'size_mb': model.get('size_mb'),
              'model_license': model.get('license')}
    if vision:
        values['vision_size_mb'] = model['vision']['size_mb']
    elif not remove:
        values.update(target=tr('remote_target' if remote else 'local_target'),
                      shared=tr('remote_shared' if remote else 'local_shared'),
                      download_mb=0 if model.get('installed') else model['size_mb'],
                      runtime_download_mb=0 if runtime_ready(overview, model) else runtime.get('download_mb'),
                      runtime_license=runtime.get('license') or tr('license_unknown'),
                      fit_label=(model.get('fit') or {}).get('label'))
    title = tr('remove_title' if remove else 'vision_title' if vision else 'install_title')
    body = tr('vision_body' if vision else 'remove_body' if remove else 'install_body', values)
    return title, body


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def failure_detail(receipt):
    """Failures use top-level fields; cancellation records them in partial."""
    partial = receipt.get('partial') if isinstance(receipt.get('partial'), dict) else {}
    return {key: receipt[key] if key in receipt else partial.get(key) for key in
            ('failed_stage', 'restored_previous', 'active_model', 'error_code', 'target')}


def rollback_state(value):
    if value is True:
        return 'confirmed'
    if value is False:
        return 'failed'
    return value if value in ('not_needed', 'no_previous') else 'unconfirmed'


def runtime_ready(overview, model):
    runtime = overview.get('runtime') or {}
    minimum = model.get('min_build') or 0
    candidates = [runtime.get('installed'), *(runtime.get('others') or [])]
    return any(isinstance(item, dict) and type(item.get('build')) is int and item['build'] >= minimum
               for item in candidates)


def checked_overview(value):
    if not isinstance(value, dict) or value.get('mode') not in ('pc_local', 'remote_device', 'sample'):
        raise ValueError(_ui('error.list_format', "The server's local LLM list format could not be verified."))
    server = value.get('server')
    if not isinstance(server, dict) or not isinstance(server.get('instance_id'), str) or not ID.fullmatch(server['instance_id']):
        raise ValueError(_ui('error.server_identity', 'The server identity could not be verified.'))
    models = value.get('models')
    if not isinstance(models, list) or len(models) > 200:
        raise ValueError(_ui('error.models_format', 'The model list has an invalid size or format.'))
    ids = set()
    for model in models:
        if (not isinstance(model, dict) or not isinstance(model.get('id'), str) or not ID.fullmatch(model['id'])
                or model['id'] in ids):
            raise ValueError(_ui('error.model_ids', 'A model ID is missing or duplicated.'))
        ids.add(model['id'])
    return value


def selection(overview, model_id, *, remove=False):
    if overview.get('install_supported') is not True or overview['mode'] == 'sample':
        raise ValueError(_ui('selection.list_only', 'This server only shows the model list. Connect to a server that can run models.'))
    if model_id == 'auto':
        if remove:
            raise ValueError(_ui('selection.remove_choose', 'Choose the model to remove.'))
        model_id = (overview.get('recommended') or {}).get('id')
    model = next((row for row in overview['models'] if row['id'] == model_id), None)
    if model is None:
        raise ValueError(_ui('selection.choose_listed', "Choose a model from the current server's list."))
    if remove:
        if model.get('active') is True:
            raise ValueError(_locale.text('local_models.a_model_currently_in_use', fallback='A model currently in use cannot be removed.'))
        if not model.get('installed'):
            raise ValueError(_ui('selection.installed_only', 'Choose a model installed on the server.'))
    else:
        fit = model.get('fit') or {}
        if fit.get('verdict') not in ('gpu', 'gpu_shared', 'cpu'):
            raise ValueError(_ui('selection.hardware_fit', 'Models that do not fit the current hardware cannot be installed from the app.'))
        if fit.get('disk_ok') is not True:
            raise ValueError(_ui('selection.disk_space', 'Free up disk space on the server first.'))
        if (not isinstance(model.get('license'), str) or not model['license']
                or type(model.get('size_mb')) not in (int, float) or not math.isfinite(model['size_mb']) or model['size_mb'] <= 0):
            raise ValueError(_ui('selection.size_license', "The model's size and license could not be verified."))
        runtime = overview.get('runtime') or {}
        if not runtime_ready(overview, model) and not runtime.get('variant'):
            raise ValueError(_ui('selection.runtime_build', 'The runtime build to install on this server could not be determined. Check operating system and hardware support.'))
    return model


def approval_identity(overview, model):
    runtime = overview.get('runtime') or {}
    # Exclude volatile free-space figures but bind facts shown for approval.
    return fingerprint({'server': overview['server']['instance_id'], 'mode': overview['mode'],
                        'model': {key: model.get(key) for key in ('id', 'title', 'hf_id', 'file', 'quant', 'size_mb', 'license', 'installed', 'active', 'min_build', 'vision')},
                        'fit': {key: (model.get('fit') or {}).get(key) for key in ('verdict', 'disk_ok', 'disk_need_mb')},
                        'runtime': {key: runtime.get(key) for key in ('installed', 'others', 'variant', 'download_mb', 'tag', 'license')}})


class LocalLLMClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, api_client, data_dir, parent=None, *, allow_deploy=False, blocker=None):
        super().__init__(parent)
        self.api = api_client
        self.origin = api_origin(api_client.origin) if api_client else ''
        self.identity = str(getattr(api_client, 'identity', self.origin))
        self.allow_deploy = bool(allow_deploy)
        self.guard = blocker or (lambda: '')
        self.closed = False
        self.busy = False
        self.unresolved = False
        self.journal_error = False
        self.command = None
        self._watched = False
        self._refreshing = False
        self._pending = {}
        self._server_id = None
        self._journal = Path(data_dir) / ('local-llm-command-' + hashlib.sha256(self.identity.encode()).hexdigest()[:24] + '.json')
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.state = {'connection': 'unavailable' if not api_client else 'checking', 'can_write': False,
                      'busy': False, 'unresolved': False, 'message': '', 'message_presentation': None, 'error': None,
                      'overview': None, 'job': None, 'lines': [], 'command': None, 'receipt': None,
                      'result': None, 'removal': None, 'can_cancel': False, 'cancel_requested': False,
                      'rollback': 'unconfirmed'}
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh)
        self._load_journal()
        if self.unresolved:
            QTimer.singleShot(0, self.refresh)

    def blocker(self):
        if self.busy:
            return _ui('blocker.busy', 'Processing a local LLM request. Check the result before changing the connection.')
        if self.unresolved or self.journal_error:
            return _ui('blocker.unresolved', 'Check the local LLM installation or removal result first. An unconfirmed request remains.')
        return ''

    def _available(self):
        return bool(not self.closed and self.api and self.api.transport_available)

    def _snapshot(self):
        self.state['busy'] = self.busy
        self.state['unresolved'] = self.unresolved or self.journal_error
        self.state['can_write'] = bool(self.allow_deploy and self._available() and self.state['connection'] == 'ready'
                                       and (self.state['overview'] or {}).get('install_supported') is True
                                       and (self.state['overview'] or {}).get('mode') != 'sample')
        job = self.state['job'] or {}
        self.state['can_cancel'] = bool(self.state['can_write'] and not self.busy and self.unresolved and self.command
            and self.command['kind'] == 'install' and job.get('kind') == 'local_llm' and job.get('running') is True
            and job.get('command_id') == self.command['command_id'] and job.get('stage') != 'commit'
            and not self.state['cancel_requested'])
        self.state['command'] = ({key: self.command.get(key) for key in
            ('command_id', 'model', 'kind', 'server_instance_id', 'outcome')} if self.command else None)
        return self.state

    @Slot(result=str)
    def getState(self):
        return json.dumps(self._snapshot(), ensure_ascii=False)

    def _emit(self):
        if not self.closed:
            self.stateChanged.emit(self.getState())
        if self._watched or self.unresolved:
            if not self.closed:
                self.timer.start()
        else:
            self.timer.stop()

    def message_text(self, state, locale=None):
        return progress_text(state, locale)

    def _progress(self, code, **values):
        message = PROGRESS_MESSAGES[code].format(**values)
        self.state.update(message=message, message_presentation={
            'key': 'local_models.progress.' + code, 'values': values, 'source': message, 'source_language': 'en'})

    def _error(self, code, message, details=None):
        self.busy = False
        self.state.update(error={'code': code, 'message': str(message), 'details': details or {}}, message=str(message), message_presentation=None)
        self._emit()

    def _load_journal(self):
        if not self._journal.exists():
            return
        try:
            if self._journal.stat().st_size > 16384:
                raise ValueError()
            record = json.loads(self._journal.read_text('utf-8'))
            signature = record.pop('fingerprint')
            if signature != fingerprint(record) or record['identity'] != self.identity:
                raise ValueError()
            if (record['kind'] not in ('install', 'remove') or not re.fullmatch('[a-f0-9]{32}', record['command_id'])
                    or not ID.fullmatch(record['model']) or not ID.fullmatch(record['server_instance_id'])):
                raise ValueError()
            expected = {'model': record['model']}
            if record['kind'] == 'install':
                if record.get('receipt_contract') == 104:
                    options = record.get('install_options')
                    if options != {'vision': True, 'apply': False}:
                        raise ValueError()
                    expected.update(command_id=record['command_id'], apply=False, check=False, force=False, vision=True)
                else:
                    expected.update(command_id=record['command_id'], apply=True, check=True, force=False)
            if record.get('receipt_contract') in (103, 104):
                expected.update(command_id=record['command_id'], expected_server_instance_id=record['server_instance_id'],
                                expected_target=record['mode'])
            elif record.get('receipt_contract') is not None:
                raise ValueError()
            if fingerprint(record['body']) != fingerprint(expected) or record['mode'] not in ('pc_local', 'remote_device'):
                raise ValueError()
            if record.get('server_fingerprint') is not None and not re.fullmatch('[a-f0-9]{12}', record['server_fingerprint']):
                raise ValueError()
            self.command = record
            self.unresolved = True
            self._progress('previous_request')
        except (OSError, ValueError, KeyError, TypeError):
            self.journal_error = True
            self.state['error'] = {'code': 'journal_invalid', 'message': _ui('journal.invalid', 'The previous local LLM request record could not be verified.'), 'details': {}}

    def _save_journal(self):
        try:
            self._journal.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._journal.with_suffix('.tmp')
            with temporary.open('w', encoding='utf-8') as stream:
                os.chmod(temporary, 0o600)
                json.dump({**self.command, 'fingerprint': fingerprint(self.command)}, stream, ensure_ascii=False, allow_nan=False)
                stream.flush(); os.fsync(stream.fileno())
            temporary.replace(self._journal)
            return True
        except (OSError, ValueError):
            self.journal_error = True
            self._error('journal_unavailable', _ui('journal.save_failed', 'The command record could not be saved. Requests already sent will not be sent again.'))
            return False

    def _finish_journal(self):
        try:
            self._journal.unlink(missing_ok=True)
        except OSError:
            self.journal_error = True
            self._error('journal_unavailable', _ui('journal.clear_failed', 'The finished command record could not be cleared.'))
            return False
        self.unresolved = False
        return True

    def _request(self, method, path, callback, *, body=None, key=None):
        if not self._available():
            callback(0, None, False)
            return
        key = key or method + path
        if key in self._pending:
            return
        allowed = path in ('/api/llm/local', '/api/device/job', '/api/llm/local/install', '/api/llm/local/remove', '/api/device/job/cancel')
        allowed = allowed or bool(re.fullmatch(r'/api/device/command/[a-f0-9]{32}', path))
        if not allowed:
            raise ValueError('unsupported endpoint')
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(15000)
        request.setRawHeader(b'Content-Type', b'application/json')
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        reply = self.network.get(request) if method == 'GET' else self.network.post(request, json.dumps(body, allow_nan=False).encode())
        self._pending[key] = reply
        buffer = bytearray()
        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 2 * 1024 * 1024:
                reply.abort()
        def done():
            consume(); self._pending.pop(key, None)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
            ok = reply.error() == QNetworkReply.NetworkError.NoError
            try:
                value = json.loads(buffer) if len(buffer) <= 2 * 1024 * 1024 else None
            except (ValueError, UnicodeError):
                value = None
            reply.deleteLater()
            if not self.closed:
                try:
                    callback(status, value, ok)
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    self.state['connection'] = 'error'
                    self._error('invalid_response', str(error) or _ui('error.response_format', 'Check the server response format.'))
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    def _overview(self, callback, key='overview'):
        def received(status, value, ok):
            if status in (404, 405):
                self.state['connection'] = 'unsupported'
                self._error('unsupported_server', _locale.text('local_models.this_server_does_not_support', fallback='This server does not support local LLM assistance.'))
                callback(None)
                return
            if not ok or status != 200:
                self.state['connection'] = 'error'
                self._error('connection_failed', _ui('error.list_unavailable', "The server's local LLM list could not be loaded."))
                callback(None)
                return
            try:
                overview = checked_overview(value)
                server_id = overview['server']['instance_id']
                if self._server_id and self._server_id != server_id:
                    raise ValueError(_ui('error.server_changed', 'The connected server has changed. Reconnect to the original server.'))
                if self.unresolved and self.command and self.command['server_instance_id'] != server_id:
                    raise ValueError(_ui('error.command_server', 'This is not the server that received the previous command. Connect to the original server to check the result.'))
                self._server_id = server_id
                self.state.update(connection='ready', overview=overview)
                callback(overview)
            except (ValueError, TypeError, KeyError) as error:
                self.state.update(connection='error', overview=None, job=None, lines=[])
                # Preserve a mutation's 409 reason when the following overview
                # confirms that the connected server changed in the meantime.
                self._error('server_mismatch', str(error), (self.state.get('error') or {}).get('details'))
                callback(None)
        self._request('GET', '/api/llm/local', received, key=key)

    @Slot(bool)
    def watch(self, enabled):
        self._watched = bool(enabled)
        if enabled:
            self.refresh()
        self._emit()

    @Slot()
    def refresh(self):
        if self.closed or self._refreshing or self.busy:
            return
        self._refreshing = True
        def overview_received(overview):
            if overview is None:
                self._refreshing = False
                return
            def job_received(status, value, ok):
                self._refreshing = False
                if ok and status == 200 and isinstance(value, dict) and isinstance(value.get('job'), dict):
                    self.state.update(job=value['job'], lines=(value.get('lines') or [])[-200:])
                else:
                    self.state.update(job=None, lines=[])
                    self._error('job_unavailable', _ui('error.job_unavailable', 'The current server job could not be checked.'))
                receipt = self.state.get('receipt') or {}
                if (self.command and receipt.get('state') in TERMINAL and self.state['job']
                        and self.state['job'].get('command_id') == self.command['command_id']):
                    self.state['job'] = {**self.state['job'], 'running': False, 'cancel_requested': False}
                if self.unresolved and self.command:
                    self._lookup()
                self._emit()
            self._request('GET', '/api/device/job', job_received, key='job')
        self._overview(overview_received)

    def _write_ready(self):
        self._snapshot()
        if not self.state['can_write']:
            self._error('write_unavailable', _ui('error.write_unavailable', 'Check the server connection and the model installation permission.'))
            return False
        if self.busy or self.unresolved or self.journal_error:
            return False
        reason = self.guard()
        if reason:
            self._error('other_operation', reason)
            return False
        return True

    def _confirm(self, title, message):
        parent = self.parent() if isinstance(self.parent(), QWidget) else None
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        from PySide6.QtCore import Qt
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        locale = getattr(self, '_confirmation_locale', None)
        if locale in _locale.SUPPORTED:
            box.setProperty('efantas_language', locale)
        for button, name in ((QMessageBox.StandardButton.Yes, 'yes'), (QMessageBox.StandardButton.No, 'no')):
            box.button(button).setText(_locale.text('native.local_llm.confirmation.' + name, locale=locale))
        return _inline.exec_dialog(box, parent) == QMessageBox.StandardButton.Yes

    def _ask_confirmation(self, title, message, locale):
        # Preserve the native two-argument confirmation boundary and its default No.
        previous = getattr(self, '_confirmation_locale', None)
        self._confirmation_locale = locale
        try:
            return self._confirm(title, message)
        finally:
            self._confirmation_locale = previous

    def _begin(self, model_id, remove, *, vision=False):
        if not self._write_ready():
            return
        locale = _locale.language()
        self.busy = True
        self.state['error'] = None
        self._progress('checking_selection')
        self._emit()
        def prepared(overview):
            if overview is None:
                self.busy = False; self._emit(); return
            try:
                model = selection(overview, model_id, remove=remove)
                if vision:
                    vi = model.get('vision')
                    if (not isinstance(vi, dict) or vi.get('supported') is not True
                            or type(vi.get('installed')) is not bool or type(vi.get('size_mb')) not in (int, float)
                            or not math.isfinite(vi['size_mb']) or vi['size_mb'] <= 0):
                        raise ValueError(_ui('selection.vision_files', "This model's image input files and size could not be verified."))
                approved = approval_identity(overview, model)
            except ValueError as error:
                self._error('selection_invalid', str(error)); return
            title, message = confirmation_copy(overview, model, self._server_id, remove=remove, vision=vision, locale=locale)
            if not self._ask_confirmation(title, message, locale):
                self.busy = False
                self._progress('not_sent')
                self._emit(); return
            # Re-read after a modal confirmation: another client may have changed
            # the active model, catalog, or server while the user was reading.
            def verified(current):
                if current is None:
                    self.busy = False; self._emit(); return
                try:
                    latest = selection(current, model['id'], remove=remove)
                    if approval_identity(current, latest) != approved:
                        raise ValueError(_ui('selection.changed', 'The model or target location changed while you were confirming. Check the list again.'))
                except ValueError as error:
                    self._error('selection_changed', str(error)); return
                def job_checked(status, value, ok):
                    job = value.get('job') if isinstance(value, dict) else None
                    if not ok or status != 200 or not isinstance(job, dict) or job.get('running') is not False:
                        self._error('job_busy', _ui('error.job_busy', 'Another server job is running, or its status is unknown. Try again after it finishes.')); return
                    if not self._available() or not self.allow_deploy:
                        self._error('write_unavailable', _ui('error.deploy_unavailable', 'Check the server connection and the installation permission again.')); return
                    reason = self.guard()
                    if reason:
                        self._error('other_operation', reason); return
                    self.state.update(job=job, lines=[], receipt=None, result=None, removal=None, rollback='unconfirmed', cancel_requested=False)
                    self._submit(latest, current, remove, vision=vision)
                self._request('GET', '/api/device/job', job_checked, key='preflight-job')
            self._overview(verified, key='confirm-overview')
        self._overview(prepared, key='prepare-overview')

    @Slot(str)
    def install(self, model_id):
        self._begin(model_id, False)

    @Slot(str)
    def installVision(self, model_id):
        self._begin(model_id, False, vision=True)

    @Slot(str)
    def remove(self, model_id):
        self._begin(model_id, True)

    def _submit(self, model, overview, remove, *, vision=False):
        command_id = uuid4().hex
        body = {'model': model['id'], 'command_id': command_id,
                'expected_server_instance_id': self._server_id, 'expected_target': overview['mode']}
        if not remove:
            body.update(command_id=command_id, apply=not vision, check=not vision, force=False)
            if vision:
                body['vision'] = True
        self.command = {'kind': 'remove' if remove else 'install', 'command_id': command_id, 'model': model['id'],
                        'server_instance_id': self._server_id, 'server_started_at': overview['server'].get('started_at'),
                        'mode': overview['mode'], 'identity': self.identity, 'body': body, 'outcome': 'unknown',
                        'receipt_contract': 104 if vision else 103}
        if vision:
            self.command['install_options'] = {'vision': True, 'apply': False}
        if not self._save_journal():
            return
        self.unresolved = True
        self._progress('requesting_remove' if remove else 'requesting_vision' if vision else 'requesting_install')
        self._emit()
        if remove:
            self._request('POST', '/api/llm/local/remove', self._removed, body=body)
        else:
            def installed(status, value, ok):
                self.busy = False
                # Initial receipt uses job kind; command lookups use command kind.
                if ok and status == 202 and isinstance(value, dict) and value.get('command_id') == command_id and value.get('kind') in ('local_llm', 'local_llm_install'):
                    self.command['outcome'] = 'in_progress'
                    self._progress('install_accepted')
                elif isinstance(value, dict) and status in (400, 401, 403, 501) and 'state' not in value and value.get('error'):
                    self.command['outcome'] = 'rejected'
                    self._finish_journal()
                    self._error('install_rejected', value['error'])
                else:
                    self._progress('install_unconfirmed')
                    if isinstance(value, dict) and status == 409:
                        self._error('install_rejected', value.get('error') or _ui('install.rejected', 'The installation request was rejected.'),
                                    {'reason': value.get('reason'), 'target': value.get('target'),
                                     'server_instance_id': value.get('server_instance_id')})
                self._emit(); self.refresh()
            self._request('POST', '/api/llm/local/install', installed, body=body)

    def _lookup(self):
        command = self.command
        if not command:
            return
        if command['kind'] == 'remove' and command.get('receipt_contract') != 103:
            self._error('legacy_remove_unknown', _ui('receipt.legacy_remove', 'Removal requests from an earlier version left no record on the server. Do not remove again; check the current list of installed models.'))
            return
        def received(status, value, ok):
            if self.command is not command:
                return
            if status == 404:
                command['outcome'] = 'unknown'
                self._error('command_unknown', _ui('receipt.not_found', 'The server has no record of this request. The record may have been lost (for example, in a server restart), so the app does not assume the request never ran and does not request installation or removal again.'))
                return
            if not ok or status != 200 or not isinstance(value, dict):
                self._error('receipt_unavailable', _ui('receipt.unavailable', 'The installation or removal record could not be checked. Check again.'))
                return
            expected_request = {key: val for key, val in command['body'].items() if key != 'command_id'}
            signature = value.get('fingerprint')
            if (value.get('command_id') != command['command_id'] or value.get('kind') != 'local_llm_' + command['kind']
                    or value.get('known') is not True or value.get('server_instance_id') != command['server_instance_id']
                    or not isinstance(signature, str) or not re.fullmatch('[a-f0-9]{12}', signature)
                    or fingerprint(value.get('request')) != fingerprint(expected_request)
                    or (command.get('server_fingerprint') is not None and signature != command['server_fingerprint'])):
                self._error('receipt_mismatch', _ui('receipt.mismatch', 'The record does not match the confirmed server and request. The request will not be sent again.'))
                return
            if command.get('server_fingerprint') is None:
                # The server hash includes its private device identifier. Verify
                # the normalized request and server identity, then pin the hash.
                command['server_fingerprint'] = signature
                if not self._save_journal():
                    return
            self.state['receipt'] = value
            outcome = value.get('state')
            if outcome == 'in_progress' and value.get('saved') is False:
                command['outcome'] = outcome
                self._progress('removing' if command['kind'] == 'remove' else 'installing')
                self._emit(); return
            if outcome not in TERMINAL:
                self._error('receipt_invalid', _ui('receipt.state_invalid', 'The final installation state could not be verified.')); return
            # The receipt can finish before the preceding job poll does. Never
            # leave a terminal result under a stale installing/cancelling banner.
            job = self.state['job'] or {}
            if job.get('command_id') == command['command_id']:
                self.state['job'] = {**job, 'running': False, 'cancel_requested': False}
            self.state['cancel_requested'] = False
            detail = failure_detail(value)
            self.state['rollback'] = rollback_state(detail['restored_previous'])
            if outcome == 'done':
                if command['kind'] == 'remove':
                    if (value.get('saved') is not True or value.get('ok') is not True or value.get('id') != command['model']
                            or value.get('target') != command['mode'] or type(value.get('freed_mb')) not in (int, float)
                            or not math.isfinite(value['freed_mb']) or value['freed_mb'] < 0
                            or not isinstance(value.get('links_removed'), list)):
                        self._error('receipt_mismatch', _ui('receipt.remove_mismatch', "The removal result's model, target location or freed space could not be verified.")); return
                    self.state['removal'] = {key: value[key] for key in ('id', 'freed_mb', 'links_removed')}
                    self._progress('removed', freed_mb=value['freed_mb'])
                    command['outcome'] = outcome
                    self.state['error'] = None
                    self._finish_journal(); self._emit(); return
                result = value.get('result')
                expected_target = 'pc_local' if command['mode'] == 'pc_local' else 'request_server'
                vision_only = command.get('install_options') == {'vision': True, 'apply': False}
                if (value.get('saved') is not True or value.get('ok') is not True or not isinstance(result, dict)
                        or result.get('model') != command['model']
                        or (vision_only and ('applied' not in result or result['applied'] is not None))
                        or (not vision_only and (result.get('applied') or {}).get('target') != expected_target)):
                    self._error('receipt_mismatch', _ui('receipt.install_mismatch', "The installation result's model or target location differs from what was confirmed.")); return
                self.state['result'] = result
                self._progress('vision_done' if command.get('install_options') else 'install_done')
                mm_error = (result.get('installed') or {}).get('mmproj_error')
                if command.get('install_options') and mm_error:
                    self._progress('vision_partial')
            elif outcome in ('cancelled', 'rejected') and value.get('saved') is False:
                self._progress('cancelled' if outcome == 'cancelled' else 'rejected')
            elif outcome == 'failed' and value.get('saved') is False and self.state['rollback'] in ('confirmed', 'not_needed', 'no_previous'):
                self._progress('install_failed')
            elif outcome == 'failed' and value.get('saved') == 'unknown':
                command['outcome'] = 'failed'
                failure = str(value.get('error') or _ui('change.failed', 'The model change failed.'))
                message = (_ui('change.restore_failed', '{error} The previous model could not be restored.', {'error': failure})
                           if self.state['rollback'] == 'failed' else
                           _ui('change.restore_unconfirmed', '{error} It is not confirmed whether the previous model was restored.', {'error': failure}))
                self._error('install_failed' if command['kind'] == 'install' else 'remove_failed', message, detail)
                return
            else:
                self._error('receipt_invalid', _ui('receipt.saved_mismatch', 'The saved status does not match the final state.')); return
            command['outcome'] = outcome
            self.state['error'] = None
            self._finish_journal()
            if outcome == 'rejected':
                self._error(command['kind'] + '_rejected', value.get('error') or _locale.text('local_models.progress.rejected', fallback='The model change request was rejected.'),
                            {'reason': value.get('reason'), 'target': value.get('target'), 'server_instance_id': value.get('server_instance_id')})
            self._emit()
        self._request('GET', '/api/device/command/' + command['command_id'], received, key='receipt')

    def _removed(self, status, value, ok):
        self.busy = False
        if isinstance(value, dict) and status in (400, 401, 403, 501) and 'state' not in value and value.get('error'):
            self.command['outcome'] = 'rejected'; self._finish_journal()
            self._error(str(value.get('code') or 'remove_rejected'), value['error'])
        else:
            # Even a successful POST lacks the normalized request/fingerprint.
            # Resolve it only through the server's command receipt, also after
            # connection loss or a tracked rejection.
            self._progress('remove_lookup')
            if isinstance(value, dict) and status == 409:
                self._error('remove_rejected', value.get('error') or _ui('remove.rejected', 'The removal request was rejected.'), {'reason': value.get('reason')})
        self._emit(); self.refresh()

    @Slot()
    def cancelInstall(self):
        self._snapshot()
        if not self.state['can_cancel']:
            return
        command = self.command
        self.busy = True
        def overview_checked(overview):
            if overview is None:
                self.busy = False; self._emit(); return
            def job_checked(status, value, ok):
                job = value.get('job') if isinstance(value, dict) else None
                if (not ok or status != 200 or not isinstance(job, dict) or job.get('running') is not True
                        or job.get('kind') != 'local_llm' or job.get('command_id') != command['command_id']):
                    self._error('cancel_target_changed', _ui('cancel.target_changed', 'The installation job changed or finished. No other job was cancelled.')); return
                self.state['job'] = job
                if job.get('stage') == 'commit':
                    self._error('cancel_unavailable', _ui('cancel.commit_stage', 'The installation is saving its final settings and cannot be cancelled. Wait for the result.')); return
                def cancelled(status, value, ok):
                    self.busy = False
                    if ok and status == 200 and isinstance(value, dict) and value.get('command_id') == command['command_id'] and value.get('state') == 'cancel_requested':
                        self.state['cancel_requested'] = True
                        self._progress('cancel_requested')
                    else:
                        self._error('cancel_unavailable', (value or {}).get('error', _ui('cancel.unconfirmed', 'Whether the cancellation was accepted could not be confirmed.')))
                    self._emit(); self.refresh()
                self._request('POST', '/api/device/job/cancel', cancelled, body={'command_id': command['command_id']})
            self._request('GET', '/api/device/job', job_checked, key='cancel-job')
        self._overview(overview_checked, key='cancel-overview')
        self._emit()

    @Slot()
    def acknowledgeUnknown(self):
        if self.busy or not self.unresolved or not self.command:
            return
        job = self.state['job'] or {}
        if self.state['connection'] != 'ready' or job.get('running') is not False:
            self._error('status_required', _ui('error.status_required', "Check the server's installed models and job status first.")); return
        if self.command.get('outcome') not in ('unknown', 'failed'):
            return
        locale = _locale.language()
        if not self._ask_confirmation(
                _locale.text('native.local_llm.confirmation.acknowledge_title', locale=locale),
                _locale.text('native.local_llm.confirmation.acknowledge_body', locale=locale), locale):
            return
        if self._finish_journal():
            self.command['outcome'] = 'unknown_acknowledged'
            self._progress('unknown_acknowledged')
        self._emit()

    def close(self):
        self.closed = True
        self.timer.stop()
        for reply in list(self._pending.values()):
            reply.abort()
        self._pending.clear()
