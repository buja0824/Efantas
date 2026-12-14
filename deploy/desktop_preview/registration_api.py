"""Prepare a model card and optionally register it with durable receipt recovery."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import uuid

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location
_locale_spec = spec_from_file_location(__name__ + "_locale", Path(__file__).with_name("app_locale.py"))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

PATH = '/api/models/registration/prepare'
REGISTER_PATH = '/api/models/registration'
LIMIT = 2 * 1024 * 1024
FIELDS = {'source': 32, 'name': 256, 'source_ref': 2048, 'family': 128, 'task': 128,
          'adapter': 128, 'license': 256, 'parent_card': 512, 'known_limits': 4000, 'note': 4000}


def payload(draft):
    if (not isinstance(draft, dict) or set(draft) != set(FIELDS)
            or any(not isinstance(draft[k], str) or len(draft[k]) > limit for k, limit in FIELDS.items())):
        raise ValueError(_locale.text('native.p2.analysis.registration_api.f96b9c4e78', fallback='Check the model input format.'))
    if draft['source'] != 'hf':
        raise ValueError(_locale.text('model_controls.registration.c013', fallback='Server information lookup currently supports Hugging Face models. Other sources can be kept as drafts.'))
    name = draft['name'].strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', name) or any(x in ('.', '..') for x in name.split('/')):
        raise ValueError(_locale.text('model_controls.registration.c014', fallback='Enter the Hugging Face repository ID as organization/model-name.'))
    declared = {k: draft[k].strip() or None for k in ('family', 'task', 'adapter', 'license', 'parent_card')}
    declared.update(known_limits=[s.strip() for s in draft['known_limits'].splitlines() if s.strip()], note=draft['note'].strip())
    # source_ref in the registration draft is a local/NGC location memo. It must not become an HF revision.
    return {'source': 'hf', 'name': name, 'source_ref': None, 'declared': declared}


def same_declarations(echo, sent):
    """The server echoes every declaration key it knows. Keys this client never sends
    (a local artifact's classes and io_contract) must come back empty."""
    return (isinstance(echo, dict) and set(sent) <= set(echo)
            and all(echo[k] == v for k, v in sent.items())
            and all(echo[k] is None for k in set(echo) - set(sent)))


def validate_result(value, body):
    """Reject incomplete or unrelated responses before presenting registration values."""
    if not isinstance(value, dict) or value.get('ok') is not True:
        raise ValueError(_locale.text('native.p2.analysis.registration_api.715ed405db', fallback="The server's model information response could not be read."))
    card, effective = value.get('candidate'), value.get('effective')
    cid = value.get('card_id')
    if (not isinstance(card, dict) or not isinstance(effective, dict)
            or cid != 'hf:' + body['name'] or card.get('card_id') != cid
            or card.get('source') != 'hf' or card.get('name') != body['name']
            or not same_declarations(value.get('declared'), body['declared'])
            or not isinstance(value.get('resolved'), dict)
            or type(value.get('exists')) is not bool
            or not isinstance(value.get('prepare_token'), str) or not value['prepare_token']
            or card.get('license_tier') not in ('production', 'test_only', 'blocked')
            or card.get('license_tier') != effective.get('license_tier')
            or type(card.get('export_supported')) is not bool
            or not isinstance(value.get('compat'), dict) or type(value['compat'].get('ok')) is not bool
            or not isinstance(card.get('known_limits'), list) or any(not isinstance(x, str) for x in card['known_limits'])
            or any(card.get(k) is not None and not isinstance(card[k], str) for k in ('family', 'task', 'license', 'adapter', 'parent_card'))):
        raise ValueError(_locale.text('native.p2.analysis.registration_api.2893e993d4', fallback="The proposed card's ID, tier or inputs could not be verified. Fetch the information again."))
    for key, fields in (('missing', ('field', 'why')), ('conflicts', ('field',))):
        if (not isinstance(value.get(key), list) or any(not isinstance(x, dict)
                or any(not isinstance(x.get(k), str) for k in fields) for x in value[key])):
            raise ValueError(_locale.text('native.p2.analysis.registration_api.e8cb510ff2', fallback="The server's missing-field or conflict information could not be verified."))
    if value['exists'] and (not isinstance(value.get('existing'), dict) or value['existing'].get('card_id') != cid):
        raise ValueError(_locale.text('native.p2.analysis.registration_api.08554bc581', fallback='The existing card information could not be verified.'))
    return value


def interpret_registration(status, value, ok, command, lookup=False):
    unknown = {'outcome': 'unknown', 'unresolved': True,
               'message': _locale.text('native.p2.analysis.registration_api.0b032ec50b', fallback='The registration outcome could not be verified. Checking command records without resending.')}
    if not isinstance(value, dict):
        return unknown
    match = value.get('command_id') == command['command_id']
    kind = value.get('kind') == 'register_model' if lookup else value.get('kind', 'register_model') == 'register_model'
    state = value.get('state')
    if match and kind:
        if (ok and status == 200 and value.get('ok') is True and value.get('created') is True
                and value.get('card_id') == command['card_id']
                and value.get('license_tier') == command['license_tier']
                and isinstance(value.get('card_revision'), str) and value['card_revision']
                and value.get('command_tracked') is True
                and ((state == 'done' and value.get('saved') is True)
                     or (not lookup and 'state' not in value and 'saved' not in value))):
            return {'outcome': 'saved', 'unresolved': False, 'card_revision': value['card_revision'],
                    'message': _locale.text('native.p2.analysis.registration_api.dc0506af44', fallback='The model card was registered on the server. Review the card and its terms in the model library.')}
        if ok and status in (200, 202) and state == 'in_progress' and value.get('saved') is False:
            return {'outcome': 'in_progress', 'unresolved': True, 'message': _locale.text('native.p2.analysis.registration_api.364572da63', fallback='The server is registering the model. Checking command records.')}
        if (state == 'rejected' and value.get('saved') is False and type(value.get('retryable')) is bool
                and ((lookup and ok and status == 200) or (not lookup and status in (400, 404, 409, 422, 501, 503)))):
            return {'outcome': 'rejected', 'unresolved': False,
                    'message': str(value.get('error') or _locale.text('native.p2.analysis.registration_api.d8cde774a0', fallback='The request was rejected before registration.'))[:600]
                    + _locale.text('native.p2.analysis.registration_api.8c0463762f', fallback='\nFetch the model information again and review it.')}
        if state == 'failed' and value.get('saved') == 'unknown':
            return {**unknown, 'outcome': 'failed', 'message': _locale.text('native.p2.analysis.registration_api.2670889c9b', fallback='A server error left registration unconfirmed. Check the command records.')}
    if (not lookup and 'state' not in value and 'saved' not in value
            and ('command_id' not in value or match) and status in (400, 401, 403, 404, 405, 422, 501, 503)
            and value.get('error')):
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value['error'])[:600]}
    if lookup and status == 404:
        unknown['message'] = _locale.text('native.p2.analysis.registration_api.81cdb7d3a4', fallback='No command record was found on the server. Registration cannot be ruled out, so the request will not be resent. Check registration status with the server administrator.')
    return unknown


class RegistrationClient(QObject):
    stateChanged = Signal(str)
    commandChanged = Signal(str)
    canRegister = Property(bool, lambda self: self.journal_path is not None, constant=True)

    def __init__(self, read_client, parent=None, *, journal_path=None):
        super().__init__(parent)
        self.read_client = read_client
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed = False
        self.reply = None
        self.epoch = 0
        self.requests = []
        self.prepared = None
        self.journal_path = Path(journal_path) if journal_path else None
        self.busy = self.checking = self.unresolved = self.journal_error = False
        self.command = None
        self.command_state = {'outcome': 'idle', 'message': ''}
        self.command_replies = set()
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.refresh)
        if self.journal_path and self.journal_path.exists():
            try:
                record = json.loads(self.journal_path.read_text(encoding='utf-8'))
                command = record['command']
                if (record.get('schema') != 1 or record['origin'] != getattr(read_client, 'identity', read_client.origin)
                        or not re.fullmatch(r'[0-9a-f]{32}', command['command_id'])
                        or not re.fullmatch(r'hf:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', command['card_id'])
                        or command['license_tier'] not in ('production', 'test_only', 'blocked')):
                    raise ValueError('invalid journal')
                self.command, self.unresolved = command, True
                self.command_state = {'outcome': 'unknown', 'message': _locale.text('native.p2.analysis.registration_api.0d302a7ccf', fallback='Checking the previous model registration command record.')}
            except (OSError, ValueError, TypeError, KeyError):
                self.journal_error = True
                self.command_state = {'outcome': 'unknown', 'message': _locale.text('native.p2.analysis.registration_api.36d78321b6', fallback='The previous registration request record could not be read. Check the registration journal in the app data directory.')}

    def emit_state(self, request_id, status, message, **extra):
        if not self.closed:
            self.stateChanged.emit(json.dumps({'request_id': request_id, 'status': status, 'message': message, **extra}, ensure_ascii=False))

    @Slot()
    def cancel(self):
        self.prepared = None
        self.epoch += 1
        reply, self.reply = self.reply, None
        if reply:
            reply.abort()

    @Slot(str)
    def prepare(self, raw):
        if self.closed or self.busy or self.unresolved or self.journal_error:
            return
        request_id = None
        try:
            if len(raw) > 100000:
                raise ValueError(_locale.text('native.p2.analysis.registration_api.e14547e3cb', fallback='The input is too large.'))
            data = json.loads(raw)
            request_id = data['request_id']
            if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', request_id):
                return
            body = payload(data['draft'])
        except (ValueError, TypeError, KeyError) as error:
            self.emit_state(request_id, 'error', str(error)[:500])
            return
        self.cancel()
        if not self.read_client.running or self.read_client.connection != 'ready':
            self.emit_state(request_id, 'error', _locale.text('native.p2.analysis.registration_api.fc1d095f82', fallback='Check the server connection and fetch the information again.'))
            return
        epoch = self.epoch
        request = QNetworkRequest(QUrl(self.read_client.origin + PATH))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setRawHeader(b'Content-Type', b'application/json')
        request.setRawHeader(b'Accept', b'application/json')
        request.setTransferTimeout(20000)
        self.emit_state(request_id, 'loading', _locale.text('model_controls.registration.c015', fallback='Retrieving model source and proposed registration information from the server.'))
        reply = self.network.post(request, json.dumps(body, ensure_ascii=False).encode('utf-8'))
        self.reply = reply
        self.requests.append(('POST', PATH))
        self.requests = self.requests[-100:]
        buffer = bytearray()

        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > LIMIT and reply.isRunning():
                reply.abort()

        def done():
            consume()
            if self.reply is reply:
                self.reply = None
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            try:
                if len(buffer) > LIMIT:
                    raise ValueError(_locale.text('native.p2.analysis.registration_api.ae93f14a0d', fallback='The server response is too large.'))
                value = json.loads(buffer)
                if status == 200 and reply.error() == QNetworkReply.NetworkError.NoError:
                    value = validate_result(value, body)
                    result = {'status': 'ready', 'message': _locale.text('native.p2.analysis.registration_api.86021fd45c', fallback='The proposed registration information was retrieved. It has not been saved to the server.'),
                              'result': value, 'received_at': datetime.now(timezone.utc).isoformat()}
                else:
                    messages = {400: _locale.text('native.p2.analysis.registration_api.c823ac9959', fallback='Check the model name or declaration.'), 401: _locale.text('native.p2.analysis.registration_api.5cc8c665bc', fallback='Check server access permissions.'),
                                403: _locale.text('native.p2.analysis.registration_api.d3d37a93e7', fallback='The server does not allow information queries.'), 404: _locale.text('native.p2.analysis.registration_api.4458dbbce0', fallback='This server does not support registration information queries.'),
                                405: _locale.text('native.p2.analysis.registration_api.4458dbbce0', fallback='This server does not support registration information queries.'),
                                501: _locale.text('native.p2.analysis.registration_api.434f4e8596', fallback='Model sources cannot be queried in this server mode.'),
                                502: _locale.text('native.p2.analysis.registration_api.4a8a086f7a', fallback='The model source query failed. Your input was retained so you can retry.')}
                    detail = value.get('error') if isinstance(value, dict) else None
                    result = {'status': 'error', 'message': messages.get(status, _locale.text('native.p2.analysis.registration_api.3513270838', fallback='No server response was received. Check the connection and fetch the information again.')),
                              'detail': str(detail)[:600] if detail else '', 'http_status': status}
            except (ValueError, TypeError, UnicodeDecodeError) as error:
                result = {'status': 'error', 'message': _locale.text('native.p2.analysis.registration_api.0e839f6b53', fallback='The server response could not be verified. Your input was retained; fetch the information again.'),
                          'detail': str(error)[:500]}
            if not self.closed and epoch == self.epoch:
                if result['status'] == 'ready':
                    self.prepared = (body, value)
                self.emit_state(request_id, **result)
            reply.deleteLater()

        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    def _emit_command(self):
        if not self.closed:
            self.commandChanged.emit(json.dumps({**self.command_state, 'busy': self.busy,
                'unresolved': self.unresolved or self.journal_error,
                'card_id': (self.command or {}).get('card_id'),
                'command_id': (self.command or {}).get('command_id')}, ensure_ascii=False))

    @Slot(str)
    def submit(self, raw):
        if self.closed or not self.journal_path or self.busy or self.unresolved or self.journal_error:
            return
        try:
            if not self.read_client.running or self.read_client.connection != 'ready':
                raise ValueError(_locale.text('native.p2.analysis.registration_api.258dc5beb6', fallback='Connect to the server and fetch the model information again.'))
            if len(raw) > 100000:
                raise ValueError(_locale.text('native.p2.analysis.registration_api.04d8c41e88', fallback='The registration input is too large.'))
            data = json.loads(raw)
            body = payload(data['draft'])
            if (not self.prepared or body != self.prepared[0]
                    or data.get('prepare_token') != self.prepared[1]['prepare_token']):
                raise ValueError(_locale.text('native.p2.analysis.registration_api.57b8d71934', fallback='No reviewed model information is available. Fetch it again and review the registration details.'))
            result = self.prepared[1]
            if result['exists']:
                raise ValueError(_locale.text('native.p2.analysis.registration_api.03824a0f4b', fallback='This card is already registered. Check the existing card in the model library.'))
            self.command = {'command_id': uuid.uuid4().hex, 'card_id': result['card_id'],
                            'license_tier': result['candidate']['license_tier']}
            request_body = {**body, 'prepare_token': result['prepare_token'],
                            'command_id': self.command['command_id'], 'on_exists': 'reject'}
            self.journal_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.journal_path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'schema': 1, 'origin': getattr(self.read_client, 'identity', self.read_client.origin),
                                             'command': self.command}), encoding='utf-8')
            os.replace(temporary, self.journal_path)
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.command_state = {'outcome': 'rejected', 'message': str(error)[:600]}
            self._emit_command()
            return
        self.cancel()
        self.busy = self.unresolved = True
        self.command_state = {'outcome': 'sending', 'message': _locale.text('native.p2.analysis.registration_api.5fc7a2eaea', fallback='Registering the model card on the server.')}
        self._emit_command()
        self._command_request('POST', REGISTER_PATH, request_body, False)

    def _command_request(self, method, path, body, lookup):
        assert (method == 'POST' and path == REGISTER_PATH) or (method == 'GET' and re.fullmatch(r'/api/device/command/[0-9a-f]{32}', path))
        request = QNetworkRequest(QUrl(self.read_client.origin + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setRawHeader(b'Content-Type', b'application/json')
        request.setTransferTimeout(20000 if method == 'POST' else 6000)
        reply = self.network.get(request) if lookup else self.network.post(request, json.dumps(body, ensure_ascii=False).encode())
        self.command_replies.add(reply)
        self.requests.append((method, path))
        self.requests = self.requests[-100:]
        buffer = bytearray()

        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > LIMIT and reply.isRunning():
                reply.abort()

        def done():
            consume()
            self.command_replies.discard(reply)
            if not self.closed:
                try:
                    value = json.loads(buffer) if len(buffer) <= LIMIT else None
                except (ValueError, UnicodeDecodeError):
                    value = None
                self.command_state = interpret_registration(reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute),
                    value, reply.error() == QNetworkReply.NetworkError.NoError, self.command, lookup)
                self.busy = self.checking = False
                self.unresolved = self.command_state['unresolved']
                if self.unresolved:
                    self.poll.start()
                else:
                    self.poll.stop()
                    try:
                        self.journal_path.unlink(missing_ok=True)
                    except OSError:
                        pass  # A leftover record only causes GET recovery on reopening.
                    self.read_client.refresh()
                self._emit_command()
            reply.deleteLater()
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    @Slot()
    def refresh(self):
        self._emit_command()
        if (self.closed or not self.journal_path or self.busy or self.checking or self.journal_error
                or not self.unresolved or not self.read_client.running or self.read_client.connection != 'ready'):
            return
        self.checking = True
        self._command_request('GET', '/api/device/command/' + self.command['command_id'], None, True)

    def close(self):
        self.closed = True
        self.poll.stop()
        self.cancel()
        for reply in list(self.command_replies):
            reply.abort()
