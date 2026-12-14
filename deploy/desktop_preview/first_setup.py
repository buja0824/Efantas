"""Read-only first preparation overview and explicitly chosen model downloads.

Device deployment uses the existing configuration review UI. This bridge never
executes the server's suggested shell commands or arbitrary URLs.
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

from importlib.util import module_from_spec, spec_from_file_location
_locale_spec = spec_from_file_location('efantas_first_setup_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

IDS = ('runtime', 'detector', 'attribute_matcher', 'attribute_verifier', 'open_detector', 'plate_detector', 'ocr', 'person_reid', 'llm')
DOWNLOADS = frozenset(('attribute_verifier', 'open_detector', 'plate_detector', 'person_reid'))
FEATURES = ('count_and_find', 'attributes', 'open_vocabulary', 'plate_text', 'person_relink', 'natural_language')
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')


def identifier(value, *, language=None):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(_locale.text('setup.native.invalid_identifier', locale=language, fallback='The server identifier is invalid.'))
    return value


PHASES = ('queued', 'planning', 'downloading', 'checking', 'verifying', 'registering')


def download_support(capabilities, kind):
    """Use explicit capability advertisements, including the command kind."""
    commands = capabilities.get('commands') if isinstance(capabilities, dict) else None
    declared = commands.get('async') if isinstance(commands, dict) else None
    if not isinstance(declared, dict) or not isinstance(declared.get('kinds'), list) or kind not in declared['kinds']:
        return {'progress': False, 'cancel': False}
    return {key: declared.get(key) is True for key in ('progress', 'cancel')}


def progress_view(value):
    """Copy only the numeric download progress the server advertises; anything else is dropped."""
    if not isinstance(value, dict) or value.get('phase') not in PHASES:
        return None
    out = {'phase': value['phase']}
    for key in ('bytes_done', 'bytes_total', 'percent', 'files_done', 'files_total', 'rate_bytes_per_s', 'eta_s', 'elapsed_s'):
        v = value.get(key)
        if v is None:
            out[key] = None
        elif type(v) in (int, float) and math.isfinite(v) and v >= 0:
            out[key] = v
        else:
            return None
    if out['percent'] is not None and out['percent'] > 100:
        return None
    for key in ('files_done', 'files_total'):
        if out[key] is not None and type(out[key]) is not int:
            return None
    for done, total in (('files_done', 'files_total'), ('bytes_done', 'bytes_total')):
        if out[done] is not None and out[total] is not None and out[total] > 0 and out[done] > out[total]:
            return None
    for key in ('cancellable', 'cancel_requested'):
        if type(value.get(key)) is not bool:
            return None
        out[key] = value[key]
    return out


def preparation_status(data, *, language=None):
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        raise ValueError(_locale.text('setup.native.invalid_status', locale=language, fallback='The preparation status is invalid.'))
    rows, seen = [], set()
    for raw in data['items']:
        if (not isinstance(raw, dict) or raw.get('id') not in IDS or raw['id'] in seen
                or raw.get('state') not in ('ready', 'missing', 'incomplete') or type(raw.get('required')) is not bool):
            raise ValueError(_locale.text('setup.native.invalid_item', locale=language, fallback='A preparation item is invalid.'))
        seen.add(raw['id'])
        row = {key: raw[key] for key in ('id', 'state', 'required')}
        for key in ('title', 'needed_for', 'note'):
            if key in raw:
                if not isinstance(raw[key], str) or len(raw[key]) > 4000:
                    raise ValueError(_locale.text('setup.native.invalid_description', locale=language, fallback='A preparation description is invalid.'))
                row[key] = raw[key]
        model = raw.get('model')
        if model is not None:
            if not isinstance(model, dict):
                raise ValueError(_locale.text('setup.native.invalid_model', locale=language, fallback='The model information is invalid.'))
            row['model'] = {k: model[k] for k in ('card_id', 'license', 'commercial_use', 'size_mb',
                'revision', 'checked_revision', 'revision_matches_checked', 'source') if k in model}
            for key, value in row['model'].items():
                if key == 'size_mb':
                    if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                        raise ValueError(_locale.text('setup.native.invalid_size', locale=language, fallback='The model size is invalid.'))
                elif key == 'revision_matches_checked':
                    if type(value) is not bool: raise ValueError(_locale.text('setup.native.invalid_revision', locale=language, fallback='The model revision comparison is invalid.'))
                elif value is not None and (not isinstance(value, str) or len(value) > 2000):
                    raise ValueError(_locale.text('setup.native.invalid_metadata', locale=language, fallback='The model metadata is invalid.'))
        how = raw.get('how')
        if how is not None and row['state'] != 'ready':
            if not isinstance(how, dict) or how.get('kind') not in ('command', 'deploy', 'download', 'settings'):
                raise ValueError(_locale.text('setup.native.invalid_method', locale=language, fallback='The preparation method is invalid.'))
            kind = how['kind']
            row['how'] = {'kind': kind}
            if 'note' in how:
                if not isinstance(how['note'], str) or len(how['note']) > 4000:
                    raise ValueError(_locale.text('setup.native.invalid_description', locale=language, fallback='A preparation description is invalid.'))
                row['how']['note'] = how['note']
            if kind == 'download':
                if (row['id'] not in DOWNLOADS or how.get('method') != 'POST'
                        or how.get('path') != '/api/v1/setup/prepare'
                        or how.get('body') != {'item': row['id'], 'consent': {'download': True}}):
                    raise ValueError(_locale.text('setup.native.disallowed_request', locale=language, fallback='This model preparation request is not allowed.'))
            if kind == 'deploy':
                expected_layer = {'detector': 'detector', 'attribute_matcher': 'matcher'}.get(row['id'])
                body = how.get('body')
                if (not expected_layer or how.get('method') != 'POST' or how.get('path') != '/api/device/deploy'
                        or not isinstance(body, dict) or set(body) != {'layer', 'card'}
                        or body['layer'] != expected_layer or not isinstance(body['card'], str)
                        or len(body['card']) > 300 or model is None or body['card'] != model.get('card_id')):
                    raise ValueError(_locale.text('setup.native.invalid_deploy', locale=language, fallback='The default model preparation request is invalid.'))
                row['how']['body'] = body
            # Only text is presented. These suggested commands are never run.
            if kind == 'command' and isinstance(how.get('command'), str):
                row['how']['command'] = how['command'][:1000]
        rows.append(row)
    nxt = data.get('next')
    expected = next((r['id'] for r in rows if r['required'] and r['state'] != 'ready'), None)
    if nxt != expected:
        raise ValueError(_locale.text('setup.native.invalid_next', locale=language, fallback='The next preparation item does not match the required items.'))
    features = data.get('features')
    if not isinstance(features, dict) or any(type(v) is not bool for v in features.values()):
        raise ValueError(_locale.text('setup.native.invalid_features', locale=language, fallback='The available features are invalid.'))
    return {'items': rows, 'features': {k: features[k] for k in FEATURES if k in features},
            'next': nxt, 'note': str(data.get('note', ''))[:4000]}


class _AppMessage(str):
    """Carry presentation metadata only for copy created by this app."""
    def __new__(cls, value, key, values):
        result = super().__new__(cls, value)
        result.key, result.values = key, values
        return result


class FirstSetup(QObject):
    stateChanged = Signal(str)

    def __init__(self, api_client, data_dir, parent=None, *, allow_prepare=False, blocker=None):
        super().__init__(parent)
        self._language = _locale.language()
        self.api_client, self.allow_prepare = api_client, bool(allow_prepare)
        self.blocker = blocker or (lambda: '')
        self.deploy_guard = lambda: ''
        self.download_support = {'progress': False, 'cancel': False}
        self.origin = api_client.origin if api_client else ''
        self.identity = str(getattr(api_client, 'identity', self.origin))
        self._closed, self._loading = False, False
        self._pending = set()
        self._command = None
        self._journal_error = False
        self._journal = Path(data_dir) / ('setup-command-' + hashlib.sha256(self.identity.encode()).hexdigest()[:24] + '.json')
        self.state = {'status': 'waiting', 'server_instance_id': None, 'items': [], 'features': {},
                      'next': None, 'busy': False, 'message': '', 'command': None, 'can_prepare': False, 'server_error': None}
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.recover)
        if self._journal.exists():
            try:
                if self._journal.stat().st_size > 4096:
                    raise ValueError()
                rec = json.loads(self._journal.read_text('utf-8'))
                if (set(rec) != {'identity', 'command_id', 'server_instance_id', 'item'} or rec['identity'] != self.identity
                        or rec['item'] not in DOWNLOADS):
                    raise ValueError()
                identifier(rec['command_id']); identifier(rec['server_instance_id'])
                self._command = rec
            except (OSError, ValueError, TypeError, KeyError):
                self._journal_error = True
                self.state['message'] = self._text('setup.native.journal_invalid', fallback='New requests are blocked because the previous preparation record could not be read.')
        if api_client:
            api_client.connectionChanged.connect(self._connection)

    def _text(self, key, *, fallback, values=None):
        values = dict(values or {})
        message = _locale.text(key, values, locale=self._language, fallback=fallback)
        return _AppMessage(message, key, values)

    @property
    def busy(self):
        return self._loading or bool(self._command) or self._journal_error

    @Slot(result=str)
    def getState(self):
        message = self.state['message']
        self.state['message_key'] = message.key if isinstance(message, _AppMessage) else None
        self.state['message_values'] = message.values if isinstance(message, _AppMessage) else {}
        self.state['busy'] = self.busy
        self.state['can_prepare'] = bool(self.allow_prepare and self._available() and self.state['status'] == 'ready'
                                        and not self.busy)
        self.state['write_enabled'] = self.allow_prepare
        self.state['deploy_blocker'] = str(self.deploy_guard() or '')
        self.state['can_deploy'] = bool(self.state['can_prepare'] and not self.state['deploy_blocker'])
        progress = self.state.get('progress') if self._command else None
        self.state['can_cancel'] = bool(self.allow_prepare and self._command and not self._loading and isinstance(progress, dict)
                                        and self.download_support['cancel'] and progress.get('cancellable') and not progress.get('cancel_requested')
                                        and self._command['server_instance_id'] == self.state['server_instance_id'])
        if self._command:
            self.state['command'] = {k: self._command[k] for k in ('command_id', 'item')}
            self.state['command']['same_server'] = self._command['server_instance_id'] == self.state['server_instance_id']
        else:
            self.state['command'] = None
        return json.dumps(self.state, ensure_ascii=False, allow_nan=False)

    def _emit(self):
        if not self._closed:
            self.stateChanged.emit(self.getState())

    def _available(self):
        return bool(self.api_client and self.api_client.transport_available and not self._closed)

    def _connection(self, raw):
        try:
            ready = json.loads(raw).get('status') == 'ready'
        except (ValueError, TypeError):
            ready = False
        if ready and self.state['status'] in ('waiting', 'offline'):
            self.refresh()
        elif not ready:
            self.poll.stop()
            self.download_support = {'progress': False, 'cancel': False}
            self.state['progress'] = None
            self.state['status'] = 'offline'
            self._emit()

    def _request(self, method, path, callback, body=None):
        if not self._available():
            callback(0, None)
            return
        assert (method == 'GET' and path in ('/api/v1/capabilities', '/api/v1/setup') or
                method == 'GET' and path.startswith('/api/v1/commands/') and IDENTIFIER.fullmatch(path.rsplit('/', 1)[-1]) or
                method == 'POST' and path == '/api/v1/setup/prepare' or
                method == 'POST' and bool(self._command) and path == '/api/v1/commands/' + identifier(self._command['command_id']) + '/cancel')
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(15000)
        request.setRawHeader(b'Content-Type', b'application/json')
        request.setRawHeader(b'Accept-Language', self._language.encode('ascii'))
        reply = self.network.get(request) if method == 'GET' else self.network.post(request, json.dumps(body, allow_nan=False).encode())
        self._pending.add(reply)
        buffer = bytearray()
        def consume():
            if reply.isOpen(): buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 512 * 1024: reply.abort()
        def done():
            consume()
            self._pending.discard(reply)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
            try:
                value = json.loads(buffer) if len(buffer) <= 512 * 1024 else None
                if reply.error() != QNetworkReply.NetworkError.NoError and status < 400: value = None
            except (ValueError, UnicodeDecodeError): value = None
            reply.deleteLater()
            if not self._closed:
                # Server diagnostics are data, not app copy. Keep their codes and detail values unchanged.
                error = value.get('error') if isinstance(value, dict) else None
                self.state['server_error'] = {key: error[key] for key in ('code', 'message', 'details', 'detail') if key in error} if isinstance(error, dict) else None
                callback(status, value)
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    def _envelope(self, packet, sid=None):
        if not isinstance(packet, dict) or packet.get('api_version') != 'efantas.api/v0':
            raise ValueError(self._text('setup.native.invalid_envelope', fallback='The server response could not be verified.'))
        current = identifier(packet.get('server_instance_id'), language=self._language)
        if sid is not None and current != sid:
            self.poll.stop()
            raise ValueError(self._text('setup.native.server_changed', fallback='The server has changed. Check the previous request on the original server.'))
        return current

    def _fail(self, message, status='error'):
        self._loading = False
        self.state.update(status=status, message=message)
        self._emit()

    @Slot()
    def refresh(self):
        if self._loading or self._closed: return
        self._language = _locale.language()
        self._loading = True
        self.state.update(status='loading', message=self._text('setup.native.loading', fallback='Checking analysis preparation.'))
        self._emit()
        def capabilities(status, packet):
            try:
                if status == 404:
                    self._fail(self._text('setup.native.unsupported', fallback='This server does not support preparation guidance.'), 'unsupported'); return
                sid = self._envelope(packet)
                if status != 200 or not isinstance(packet.get('data', {}).get('setup'), dict):
                    self._fail(self._text('setup.native.unsupported', fallback='This server does not support preparation guidance.'), 'unsupported'); return
                self.state['server_instance_id'] = sid
                self.download_support = download_support(packet.get('data'), 'setup.prepare')
                def loaded(status, packet):
                    try:
                        self._envelope(packet, sid)
                        if status != 200: raise ValueError(self._text('setup.native.load_failed', fallback='Preparation status could not be loaded. Try checking again.'))
                        self.state.update(preparation_status(packet['data'], language=self._language), status='ready', message=self._text('setup.native.ready', fallback='Review the required setup and optional features.'))
                        self._loading = False
                        self._emit()
                    except (ValueError, KeyError, TypeError, AttributeError) as error: self._fail(str(error))
                self._request('GET', '/api/v1/setup', loaded)
            except (ValueError, KeyError, TypeError, AttributeError) as error: self._fail(str(error), 'offline' if not status else 'error')
        self._request('GET', '/api/v1/capabilities', capabilities)

    @Slot(str, bool)
    def prepare(self, item, consent):
        if not json.loads(self.getState())['can_prepare'] or consent is not True: return
        row = next((r for r in self.state['items'] if r['id'] == item), None)
        if item not in DOWNLOADS or not row or row.get('how', {}).get('kind') != 'download': return
        blocked = self.blocker()
        if blocked: self.state['message'] = blocked; self._emit(); return
        sid = self.state['server_instance_id']
        self._language = _locale.language()
        # Recheck authority after the user made a choice, before transmission.
        self._loading = True
        self._emit()
        def checked(status, packet):
            try:
                self._envelope(packet, sid)
                if status != 200: raise ValueError(self._text('setup.native.check_failed', fallback='The server could not be verified before the request.'))
                blocked = self.blocker()
                if blocked: raise ValueError(blocked)
                rec = {'identity': self.identity, 'server_instance_id': sid, 'command_id': 'cmd_' + uuid4().hex, 'item': item}
                self._journal.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._journal.with_suffix('.tmp')
                with tmp.open('w', encoding='utf-8') as handle:
                    os.chmod(tmp, 0o600)
                    json.dump(rec, handle); handle.flush(); os.fsync(handle.fileno())
                tmp.replace(self._journal)
                self._command = rec
                self.state.update(command_state='checking', progress=None, message=self._text('setup.native.requesting', fallback='Requesting model preparation. Progress and completion are checked against server records.'))
                body = {'item': item, 'consent': {'download': True}, 'command_id': rec['command_id'],
                        'async': True, 'expected_server_instance_id': sid}
                def accepted(status, packet):
                    self._loading = False
                    self._emit()
                    # Even failed/uncertain responses are resolved by GET, never POST replay.
                    self.recover()
                self._request('POST', '/api/v1/setup/prepare', accepted, body)
                self._emit()
            except (OSError, ValueError, TypeError, KeyError) as error: self._fail(str(error))
        self._request('GET', '/api/v1/capabilities', checked)

    @Slot()
    def recover(self):
        rec = self._command
        if not rec or self._loading or not self.state['server_instance_id']: return
        current_sid = self.state['server_instance_id']
        self._language = _locale.language()
        self._loading = True
        def received(status, packet):
            self._loading = False
            try:
                self._envelope(packet, current_sid)
                if status == 404 and packet.get('error', {}).get('code') == 'command_not_found':
                    self.state.update(command_state='not_received', message=self._text('setup.native.not_received', fallback='The server has no record of this request. It was not sent again. Check the preparation status.'))
                    self.poll.stop(); self._emit(); return
                command = packet.get('data', {}).get('command')
                if (status != 200 or not isinstance(command, dict) or command.get('command_id') != rec['command_id']
                        or command.get('server_instance_id') != rec['server_instance_id'] or command.get('kind') != 'setup.prepare'):
                    raise ValueError(self._text('setup.native.record_invalid', fallback='The preparation record could not be verified. The request will not be sent again automatically.'))
                state = command.get('state')
                if rec['server_instance_id'] != current_sid and state != 'interrupted':
                    raise ValueError(self._text('setup.native.restart_unverified', fallback='The interrupted request from before the server restart could not be verified. The original request will not be sent again.'))
                self.state['command_state'] = state
                if state == 'started':
                    progress = progress_view(command.get('progress')) if self.download_support['progress'] else None
                    self.state['progress'] = progress
                    self.poll.start()
                    if progress and progress.get('cancel_requested'):
                        self.state['message'] = self._text('setup.native.cancelling', fallback='Cancellation requested. Stopping the download.')
                    elif progress and progress.get('phase') == 'downloading' and progress.get('percent') is not None:
                        self.state['message'] = self._text('setup.native.downloading', fallback='Downloading the model: {percent}%', values={'percent': str(progress['percent'])})
                    else:
                        self.state['message'] = self._text('setup.native.preparing', fallback='Preparing the model. Progress is checked against server records.')
                elif state == 'cancelled':
                    self.poll.stop()
                    self._journal.unlink(missing_ok=True)
                    self._command = None
                    self.state['progress'] = None
                    self.state['last_result'] = {'item': rec['item'], 'state': state, 'command_id': rec['command_id']}
                    self.state['message'] = self._text('setup.native.cancelled', fallback='The download was cancelled and partial files were removed. Preparing it again starts a new download.')
                    self._emit(); self.refresh(); return
                elif state in ('succeeded', 'failed'):
                    if state == 'succeeded' and command.get('receipt', {}).get('prepared', {}).get('item') != rec['item']:
                        raise ValueError(self._text('setup.native.receipt_mismatch', fallback='The preparation result does not match the requested item.'))
                    self.poll.stop()
                    self._journal.unlink(missing_ok=True)
                    self._command = None
                    self.state['progress'] = None
                    self.state['last_result'] = {'item': rec['item'], 'state': state, 'command_id': rec['command_id']}
                    if isinstance(command.get('error'), dict):
                        self.state['last_result']['error'] = {key: command['error'][key] for key in ('code', 'message', 'details', 'detail') if key in command['error']}
                    self.state['message'] = self._text('setup.native.succeeded', fallback='Model preparation is complete.') if state == 'succeeded' else self._text('setup.native.failed', fallback='Model preparation failed. Check the status before requesting it again.')
                    self._emit(); self.refresh(); return
                elif state == 'interrupted':
                    self.poll.stop(); self.state['message'] = self._text('setup.native.interrupted', fallback='The server stopped during preparation. Check the status because partial files may remain. The request will not be sent again automatically.')
                else: raise ValueError(self._text('setup.native.unknown_state', fallback='The command status is unknown.'))
                self._emit()
            except (OSError, ValueError, TypeError, KeyError) as error:
                self.poll.stop(); self.state['message'] = str(error); self._emit()
        self._request('GET', '/api/v1/commands/' + identifier(rec['command_id']), received)

    @Slot()
    def cancel(self):
        """Ask the server to stop the download this app started. Only while the server says it can be cancelled;
        the result is read back from the command record, never assumed."""
        if not json.loads(self.getState()).get('can_cancel'): return
        rec, sid = self._command, self.state['server_instance_id']
        self._language = _locale.language()
        self._loading = True
        self.state['message'] = self._text('setup.native.cancel_requesting', fallback='Requesting cancellation.')
        self._emit()
        def answered(status, packet):
            self._loading = False
            try:
                self._envelope(packet, sid)
                code = (packet.get('error') or {}).get('code') if isinstance(packet, dict) else None
                if status == 202:
                    self.state['message'] = self._text('setup.native.cancelling', fallback='Cancellation requested. Stopping the download.')
                elif code == 'command_not_cancellable':
                    self.state['message'] = self._text('setup.native.not_cancellable', fallback='This stage (verification or placement) cannot be cancelled. It should finish shortly.')
                elif code == 'command_not_running':
                    self.state['message'] = self._text('setup.native.already_finished', fallback='The request has already finished. Checking the result.')
                else:
                    raise ValueError(self._text('setup.native.cancel_unverified', fallback='The cancellation response could not be verified. Check the command record.'))
            except (ValueError, TypeError, AttributeError) as error:
                self.state['message'] = str(error)
            self._emit()
            if self._command is rec: self.recover()
        self._request('POST', '/api/v1/commands/' + identifier(rec['command_id']) + '/cancel', answered,
                      {'expected_server_instance_id': sid})

    @Slot()
    def acknowledge(self):
        if self._command and self.state.get('command_state') in ('not_received', 'interrupted') and not self._loading:
            self._language = _locale.language()
            try:
                self._journal.unlink(missing_ok=True)
                self._command = None
                self.state['message'] = self._text('setup.native.acknowledged', fallback='The result review was recorded. Choose the next request yourself.')
                self._emit(); self.refresh()
            except OSError: self.state['message'] = self._text('setup.native.journal_cleanup', fallback='The preparation record could not be removed.'); self._emit()

    def close(self):
        self._closed = True
        self.poll.stop()
        if self.api_client:
            try: self.api_client.connectionChanged.disconnect(self._connection)
            except RuntimeError: pass
        for reply in tuple(self._pending): reply.abort()
