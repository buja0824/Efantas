"""Native commands for the owned test fixture only; not a production API adapter.

A descriptor and authenticated fixture handshake are required. Credentials never
enter the renderer. Every mutation has a revision precondition; no POST is retried.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import uuid

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location
_locale_spec = spec_from_file_location(__name__ + "_locale", Path(__file__).with_name("app_locale.py"))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

PROTOCOL = 'efantas-desktop-sample-control-v1'
SESSION_PATH = '/api/desktop-sample/session'


def read_descriptor(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        from urllib.parse import urlsplit
        url = urlsplit(value['origin'])
        valid = (value['protocol'] == PROTOCOL and url.scheme == 'http'
                 and url.hostname == '127.0.0.1' and url.port and 1 <= url.port <= 65535
                 and not (url.username or url.password or url.path or url.query or url.fragment)
                 and re.fullmatch(r'[0-9a-f]{64}', value['token']))
        if valid:
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise ValueError(_locale.text('native.p2.analysis.sample_control.d101d9088e', fallback='Specify a valid session file created by the separate sample server.'))


class SampleControlClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, descriptor, read_client, parent=None):
        super().__init__(parent)
        self.descriptor = read_descriptor(descriptor)
        if self.descriptor['origin'] != read_client.origin:
            raise ValueError(_locale.text('native.p2.analysis.sample_control.ac0d64e77f', fallback='The query address differs from the sample session address.'))
        self.read_client = read_client
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed = False
        self.pending = set()
        self.checking = False
        self.inflight = None
        self.unresolved = None
        self.timeout_ms = 6000
        self.session = None
        self.available = False
        self.message = _locale.text('p2.controls.sample_controls.c105', fallback='Checking the sample server.')
        self.outcome = 'idle'
        self.requests = []
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.refresh)

    def _emit(self):
        if not self.closed:
            self.stateChanged.emit(json.dumps({
                'available': self.available, 'busy': bool(self.inflight),
                'unresolved': bool(self.unresolved), 'session': self.session,
                'message': self.message, 'outcome': self.outcome,
            }, ensure_ascii=False))

    def _allowed_request(self, method, path):
        return (method == 'GET' and path == SESSION_PATH) or (method == 'POST' and path in ('/api/search', '/api/search/stop'))

    def _request(self, method, path, body, callback):
        assert self._allowed_request(method, path)
        request = QNetworkRequest(QUrl(self.descriptor['origin'] + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setRawHeader(b'X-Efantas-Sample-Token', self.descriptor['token'].encode('ascii'))
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setRawHeader(b'Content-Type', b'application/json')
        request.setTransferTimeout(self.timeout_ms)
        reply = self.network.get(request) if method == 'GET' else self.network.post(request, json.dumps(body).encode('utf-8'))
        self.requests.append((method, path))
        self.pending.add(reply)
        data = bytearray()
        def consume():
            if reply.isOpen():
                data.extend(bytes(reply.readAll()))
            if len(data) > 65536:
                reply.abort()
        def done():
            consume()
            self.pending.discard(reply)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            try:
                value = json.loads(data) if len(data) <= 65536 else None
            except (ValueError, UnicodeDecodeError):
                value = None
            if not self.closed:
                callback(status, value, reply.error() == QNetworkReply.NetworkError.NoError)
            reply.deleteLater()
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    @Slot()
    def refresh(self):
        if self.closed or self.checking or self.inflight:
            return
        self.poll.start()
        self.checking = True
        def received(status, value, ok):
            self.checking = False
            # This exact server fixture identity is protocol data, not UI copy.
            valid = (ok and status == 200 and isinstance(value, dict)
                     and value.get('protocol') == PROTOCOL and value.get('sample') is True
                     and type(value.get('revision')) is int and isinstance(value.get('commands'), dict)
                     and value.get('cameras') == [{'id': 'fixture', 'name': _locale.legacy_text('c187.native.sample_control.a5fd9b4f1cab')}])
            self.available = bool(valid)
            if valid:
                self.session = value
                if self.unresolved:
                    result = value['commands'].get(self.unresolved)
                    if isinstance(result, dict) and result.get('outcome') in ('accepted', 'rejected'):
                        self.unresolved = None
                        self.outcome = result['outcome']
                        self.message = _locale.text('native.p2.analysis.sample_control.7005af5115', fallback='The server record confirms that the request was accepted.') if self.outcome == 'accepted' else _locale.text('native.p2.analysis.sample_control.5a2f9ea641', fallback='The server record confirms that the request was rejected.')
                        self.read_client.refresh()
                elif self.outcome == 'idle':
                    self.message = _locale.text('native.p2.analysis.sample_control.a33eb543ec', fallback='Connected to a separate sample server. No actual video analysis is performed.')
            elif not self.unresolved:
                self.message = _locale.text('native.p2.analysis.sample_control.f02c757ce1', fallback='The sample server could not be verified. Check the connection again.')
            self._emit()
        self._request('GET', SESSION_PATH, None, received)

    @Slot(str)
    def submit(self, raw):
        if self.closed or self.inflight or self.unresolved:
            return
        try:
            command = json.loads(raw)
            action = command['action']
            revision = command['revision']
            request = command.get('request', '').strip()
            domain = command.get('domain')
            domain_version = command.get('domain_version')
            if action == 'start' and ('domain' in command or 'domain_version' in command):
                if (not isinstance(domain, str) or not re.fullmatch(r'[\w][\w.-]{0,127}', domain)
                        or not isinstance(domain_version, str) or not domain_version.strip()
                        or len(domain_version) > 128 or any(ord(c) < 32 for c in domain_version)):
                    raise ValueError()
            if (not self.available or not self.session or type(revision) is not int
                    or revision != self.session['revision'] or action not in ('start', 'stop')
                    or (action == 'start' and (not 1 <= len(request) <= 1000 or command.get('camera') != 'fixture'))):
                raise ValueError()
            status = self.session.get('status')
            if self.session.get('job_busy') or (action == 'start' and status not in ('idle', 'stopped', 'ended', 'error')) or (action == 'stop' and status != 'running'):
                raise ValueError()
        except (ValueError, KeyError, TypeError, AttributeError):
            self.outcome = 'rejected'
            self.message = _locale.text('native.p2.analysis.sample_control.d84845c99c', fallback='The input or job status changed. Fetch it again and review the details.')
            self._emit()
            self.refresh()
            return
        command_id = uuid.uuid4().hex
        self.inflight = command_id
        self.available = False
        self.outcome = 'sending'
        self.message = _locale.text('native.p2.analysis.sample_control.f2d62a3740', fallback='Sending the start request.') if action == 'start' else _locale.text('native.p2.analysis.sample_control.9cf1c45c2f', fallback='Sending the stop request.')
        self._emit()
        payload = {'expected_revision': revision, 'command_id': command_id}
        if action == 'start':
            payload.update({'request': request, 'camera': 'fixture'})
            if domain is not None:
                payload.update({'domain': domain, 'domain_version': domain_version})
        def received(status, value, ok):
            self.inflight = None
            authenticated = isinstance(value, dict) and value.get('protocol') == PROTOCOL and value.get('command_id') == command_id
            if authenticated and ok and status == 200 and value.get('ok') is True:
                self.outcome = 'accepted'
                self.message = _locale.text('native.p2.analysis.sample_control.331103cf33', fallback='The request was accepted. Check the search status on the server.')
            elif authenticated and status in (400, 403, 409, 422) and value.get('ok') is False:
                self.outcome = 'rejected'
                self.message = str(value.get('error') or _locale.text('native.p2.analysis.sample_control.f450dae9a4', fallback='The request was rejected.'))[:500]
            else:
                self.unresolved = command_id
                self.outcome = 'unknown'
                self.message = _locale.text('native.p2.analysis.sample_control.296ede797f', fallback='The response could not be verified. Checking server command records without resending.')
            self._emit()
            self.read_client.refresh()
            self.refresh()
        self._request('POST', '/api/search' if action == 'start' else '/api/search/stop', payload, received)

    def close(self):
        # Transport cleanup never sends a search stop or starts a replacement.
        self.closed = True
        self.poll.stop()
        for reply in list(self.pending):
            reply.abort()


def preview_changes(value):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('efantas_command_result', Path(__file__).with_name('command_result.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.preview_changes(value)


class RestoreControlClient(SampleControlClient):
    """Restore exercise capability, issued only by an authenticated disposable fixture.

    Uses actual restore/receipt contracts. Unknown responses never trigger another
    POST; a local journal preserves the unresolved command across application exits.
    """
    def __init__(self, descriptor, read_client, journal_path, parent=None):
        super().__init__(descriptor, read_client, parent)
        import hashlib
        self.journal_path = Path(journal_path)
        self.session_key = hashlib.sha256(self.descriptor['token'].encode()).hexdigest()
        self.command = None
        self.saved_revision = None
        self.restart_needed = None
        self.retryable = None
        self.changes = None
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location('efantas_command_result', Path(__file__).with_name('command_result.py'))
        self.result_module = module_from_spec(spec)
        spec.loader.exec_module(self.result_module)
        self.journal_error = False
        self.message = _locale.text('p2.controls.restore_controls.c084', fallback='Checking the restoration practice server.')
        if self.journal_path.exists():
            try:
                record = json.loads(self.journal_path.read_text(encoding='utf-8'))
                if (record['session'] != self.session_key or record['origin'] != self.descriptor['origin']
                        or not re.fullmatch(r'[0-9a-f]{32}', record['command']['command_id'])
                        or not all(isinstance(record['command'].get(k), str) and record['command'][k] for k in ('name', 'candidate_token', 'expected_revision'))):
                    raise ValueError()
                self.command = record['command']
                self.unresolved = self.command['command_id']
                self.outcome = 'unknown'
            except (OSError, ValueError, KeyError, TypeError):
                self.journal_error = True
                self.outcome = 'unknown'
                self.message = _locale.text('native.p2.analysis.sample_control.8d7b5d198b', fallback='The previous restoration request record could not be verified. Check the original sample session and app data directory.')

    def _emit(self):
        if not self.closed:
            self.stateChanged.emit(json.dumps({'available': self.available and not self.journal_error,
                'busy': bool(self.inflight), 'unresolved': bool(self.unresolved) or self.journal_error,
                'message': self.message, 'outcome': self.outcome, 'command_id': (self.command or {}).get('command_id'),
                'layer': (self.command or {}).get('name'), 'saved_revision': self.saved_revision,
                'restart_needed': self.restart_needed, 'retryable': self.retryable,
                'changes': self.changes, 'confirmed': {k: v for k, v in (self.command or {}).items() if k != 'command_id'}}, ensure_ascii=False))

    def _allowed_request(self, method, path):
        return (method == 'GET' and (path in (SESSION_PATH, '/api/device/config')
                or re.fullmatch(r'/api/device/command/[0-9a-f]{32}', path))) or (method == 'POST' and path == '/api/device/restore_layer')

    def _persist(self):
        import os
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.journal_path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'session': self.session_key, 'origin': self.descriptor['origin'], 'command': self.command}), encoding='utf-8')
        os.replace(temporary, self.journal_path)

    def _clear_journal(self):
        try:
            self.journal_path.unlink(missing_ok=True)
        except OSError:
            # Keep the receipt readable on next launch; never retry the mutation.
            pass

    def _result(self, status, value, ok, lookup=False):
        self.inflight = None
        result = self.result_module.interpret(status, value, ok, self.command, lookup=lookup)
        self.outcome, self.message, self.retryable = result['outcome'], result['message'], result['retryable']
        self.unresolved = self.command['command_id'] if result['unresolved'] else None
        self.saved_revision = result.get('saved_revision')
        self.restart_needed = result.get('restart_needed')
        self.changes = result.get('changes')
        if not result['unresolved']:
            self._clear_journal()
        self.read_client.refresh()
        self._emit()

    @Slot()
    def refresh(self):
        if self.closed or self.checking or self.inflight:
            return
        self.poll.start()
        self.checking = True
        def received(status, value, ok):
            self.available = bool(ok and status == 200 and isinstance(value, dict)
                and value.get('protocol') == PROTOCOL and value.get('sample') is True
                and value.get('capability') == 'restore' and value.get('instance') == self.session_key)
            if self.available and self.unresolved and not self.journal_error:
                def resolved(status, value, ok):
                    self.checking = False
                    self._result(status, value, ok, lookup=True)
                self._request('GET', '/api/device/command/' + self.unresolved, None, resolved)
                return
            self.checking = False
            if not self.journal_error and self.outcome == 'idle':
                self.message = _locale.text('native.p2.analysis.sample_control.16fe0136a3', fallback='Practice restoration with a separate sample configuration.') if self.available else _locale.text('native.p2.analysis.sample_control.38aac236b1', fallback='The restoration practice server could not be verified.')
            self._emit()
        self._request('GET', SESSION_PATH, None, received)

    @Slot(str)
    def submit(self, raw):
        if self.closed or self.inflight or self.unresolved or self.journal_error:
            return
        try:
            data = json.loads(raw)
            if not self.available or not isinstance(data, dict):
                raise ValueError()
            command = {k: data[k] for k in ('name', 'candidate_token', 'expected_revision')}
            confirmed_preview = preview_changes(data['preview'])
            if any(not isinstance(v, str) or not v or len(v) > 256 or any(ord(c) < 32 for c in v) for v in command.values()):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self.outcome = 'rejected'
            self.message = _locale.text('native.p2.analysis.sample_control.c7ccfc5384', fallback='Review the current configuration and restoration candidate again.')
            self._emit()
            return
        if (self.outcome == 'rejected' and self.retryable is False
                and command == {k: v for k, v in (self.command or {}).items() if k != 'command_id'}):
            self.message = _locale.text('native.p2.analysis.sample_control.cdfbaf31a9', fallback='This request was rejected with the same conditions. Change the target, engine or other request conditions before reviewing again.')
            self._emit()
            return
        self.command = {**command, 'command_id': uuid.uuid4().hex}
        self.saved_revision = None
        self.restart_needed = None
        self.retryable = None
        self.changes = None
        self.inflight = self.command['command_id']
        self.outcome = 'checking'
        self.message = _locale.text('native.p2.analysis.sample_control.f3b639322c', fallback='Checking that the reviewed configuration and candidate are unchanged.')
        self._emit()
        def checked(status, value, ok):
            try:
                q = value['requested']
                health = value['applied']['device_query']
                candidate = next((r for r in value['revertible'] if r.get('layer') == command['name']), {})
                current = candidate.get('current')
                requested = q['layers'].get(command['name'])
                same_current = ('current' in candidate and (current is None) == (requested is None)
                                and all((current or {}).get(k) == (requested or {}).get(k) for k in ('card_id', 'hf_id', 'engine')))
                valid = (ok and status == 200 and q['revision'] == command['expected_revision']
                         and same_current
                         and health['stale'] is False and health['error'] is None and bool(health['succeeded_at'])
                         and candidate.get('candidate_token') == command['candidate_token']
                         and candidate.get('expected_revision') == command['expected_revision']
                         and not candidate.get('changes_error')
                         and preview_changes(candidate.get('changes')) == confirmed_preview)
            except (KeyError, TypeError, ValueError, AttributeError):
                valid = False
            if not valid:
                self.inflight = None
                self.outcome = 'rejected'
                self.message = _locale.text('native.p2.analysis.sample_control.23ca1ef113', fallback='The configuration, candidate or device query status changed. Fetch it again and review.')
                self.read_client.refresh()
                self._emit()
                return
            try:
                self._persist()
            except OSError:
                self.inflight = None
                self.outcome = 'rejected'
                self.message = _locale.text('native.p2.analysis.sample_control.76d561a505', fallback='The request was not sent because its record could not be saved. Check the app data directory.')
                self._emit()
                return
            self.outcome = 'sending'
            self.message = _locale.text('native.p2.analysis.sample_control.d5d21d31a4', fallback='Requesting restoration of the sample configuration.')
            self._emit()
            self._request('POST', '/api/device/restore_layer', self.command, self._result)
        self._request('GET', '/api/device/config', None, checked)
