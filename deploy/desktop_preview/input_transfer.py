"""Stream local files to the connected server; persist and query upload receipts."""
import json
import os
from pathlib import Path
import re
import uuid

from PySide6.QtCore import QObject, QFile, QIODevice, QTimer, QUrl, Signal
from PySide6.QtNetwork import QHttpMultiPart, QHttpPart, QNetworkAccessManager, QNetworkProxy, QNetworkRequest, QNetworkReply


from importlib.util import module_from_spec, spec_from_file_location
_locale_spec = spec_from_file_location('efantas_transfer_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec); _locale_spec.loader.exec_module(_locale)


class LocalizedStatus(str):
    def __new__(cls, key, fallback):
        value = super().__new__(cls, _locale.text('native.input_transfer.' + key, fallback=fallback))
        value.message_key = 'native.input_transfer.' + key
        return value


def _ui(key, fallback):
    return LocalizedStatus(key, fallback)


class InputTransfer(QObject):
    changed = Signal(dict)
    completed = Signal(dict)

    def __init__(self, api, path, parent=None):
        super().__init__(parent)
        self.api, self.path = api, Path(path)
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed = self.busy = self.checking = False
        self.receipt = {}; self.state = {'state': 'idle'}; self.replies = set(); self.cancel_wanted = False
        self.timer = QTimer(self); self.timer.setInterval(2000); self.timer.timeout.connect(self.refresh)
        try:
            data = json.loads(self.path.read_text())
            if data.get('origin') == api.identity and re.fullmatch(r'[0-9a-f]{32}', data.get('command_id', '')):
                jid = data.get('job_id')
                if jid and not re.fullmatch(r'up_[0-9]+_[0-9a-f]+', jid): raise ValueError()
                self.receipt = data; self.busy = True; self.state = {'state': 'unknown', 'message': _ui('status_1', 'Checking the previous video transfer result.')}
                self.timer.start()
        except (OSError, ValueError, TypeError): pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp'); tmp.write_text(json.dumps(self.receipt), encoding='utf-8'); os.replace(tmp, self.path)

    def publish(self, **changes):
        if 'message' in changes:
            changes['message_key'] = getattr(changes['message'], 'message_key', '')
            changes['message'] = str(changes['message'])
        self.state.update(changes)
        self.changed.emit({**self.state, 'busy': self.busy, 'job_id': self.receipt.get('job_id')})

    def clear_record(self):
        try: self.path.unlink(missing_ok=True)
        except OSError: pass  # A retained terminal receipt is safe to query again.

    def request(self, method, path, body, ready, multipart=None):
        assert ((method == 'GET' and (path == '/api/inputs/jobs' or re.fullmatch(r'/api/inputs/jobs/up_[0-9]+_[0-9a-f]+', path)))
                or (method == 'POST' and (path in ('/api/inputs/upload', '/api/inputs/stream') or re.fullmatch(r'/api/inputs/jobs/up_[0-9]+_[0-9a-f]+/cancel', path))))
        req = QNetworkRequest(QUrl(self.api.origin + path))
        req.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        req.setTransferTimeout(120000 if multipart else 60000)
        if multipart:
            reply = self.network.post(req, multipart); multipart.setParent(reply)
            reply.uploadProgress.connect(lambda sent, total: self.publish(state='sending', bytes=sent, total=total, message=_ui('status_2', 'Sending the video from the app to the server')))
        else:
            req.setRawHeader(b'Content-Type', b'application/json')
            reply = self.network.get(req) if method == 'GET' else self.network.post(req, json.dumps(body).encode())
        self.replies.add(reply); data = bytearray()
        def consume():
            if reply.isOpen(): data.extend(bytes(reply.readAll()))
            if len(data) > 2*1024*1024: reply.abort()
        def done():
            consume(); self.replies.discard(reply)
            try: value = json.loads(data) if len(data) <= 2*1024*1024 else {}
            except (ValueError, UnicodeError): value = {}
            if not self.closed: ready(reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute), value,
                                      reply.error() == QNetworkReply.NetworkError.NoError)
            reply.deleteLater()
        reply.readyRead.connect(consume); reply.finished.connect(done)
        return reply

    def upload(self, filename):
        if self.busy or self.closed or not self.api.transport_available: return
        path = Path(filename)
        try: size = path.stat().st_size if path.is_file() else 0
        except OSError: size = 0
        if path.suffix.lower() not in ('.mp4','.mov','.avi','.mkv','.h264','.ts','.m4v','.webm') or not 0 < size <= 2000*1000000:
            self.publish(state='failed', message=_ui('status_3', 'Select a non-empty video file no larger than 2 GB.')); return
        self.receipt = {'origin': self.api.identity, 'command_id': uuid.uuid4().hex, 'name': path.name}
        try: self.save()
        except OSError:
            self.publish(state='failed', message=_ui('status_4', 'Could not save the transfer record.')); return
        multi = QHttpMultiPart(QHttpMultiPart.ContentType.FormDataType)
        file = QFile(str(path), multi)
        if not file.open(QIODevice.OpenModeFlag.ReadOnly):
            multi.deleteLater(); self.clear_record(); self.publish(state='failed', message=_ui('status_5', 'Could not open the video file.')); return
        # Server shell paths currently require a simple, safe basename.
        name = re.sub(r'[^A-Za-z0-9_.-]', '_', path.stem)[:80].lstrip('.') or 'video'
        part = QHttpPart(); part.setHeader(QNetworkRequest.KnownHeaders.ContentDispositionHeader, f'form-data; name="file"; filename="{name}{path.suffix.lower()}"')
        part.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/octet-stream'); part.setBodyDevice(file); multi.append(part)
        command = QHttpPart(); command.setHeader(QNetworkRequest.KnownHeaders.ContentDispositionHeader, 'form-data; name="command_id"')
        command.setBody(self.receipt['command_id'].encode()); multi.append(command)
        self.busy = True; self.checking = True; self.cancel_wanted = False
        self.publish(state='sending', message=_ui('status_2', 'Sending the video from the app to the server'), bytes=0, total=size)
        def received(status, value, ok):
            self.checking = False
            jid = value.get('job_id') if isinstance(value, dict) else None
            if ok and status == 202 and isinstance(jid, str) and re.fullmatch(r'up_[0-9]+_[0-9a-f]+', jid):
                self.receipt['job_id'] = jid
                try: self.save()
                except OSError: self.publish(message=_ui('status_6', 'Could not save the transfer ID. Check the result in this window.'))
            elif status in (400, 401, 403, 413, 422, 501):
                self.busy = False; self.clear_record()
                self.publish(state='failed', message=(str(value['error']) if isinstance(value, dict) and value.get('error') else _ui('status_7', 'The server rejected the file.'))); return
            else:
                self.publish(state='unknown', message=_ui('status_8', 'The upload response is unconfirmed. Checking the same command without resending.'))
            self.timer.start(); self.refresh()
        self.request('POST', '/api/inputs/upload', None, received, multi)

    def refresh(self):
        if self.closed or not self.busy or self.checking or not self.api.running or not self.api.transport_available: return
        self.checking = True
        jid = self.receipt.get('job_id')
        def received(status, value, ok):
            self.checking = False
            if not ok or status != 200 or not isinstance(value, dict):
                self.publish(state='unknown', message=_ui('status_9', 'The transfer result is unconfirmed. A server restart may have removed its record. Check the device video list.')); return
            if not jid:
                matches = [j for j in value.get('jobs', []) if j.get('command_id') == self.receipt['command_id']]
                if len(matches) != 1:
                    self.publish(state='unknown', message=_ui('status_10', 'Could not find the upload result. Waiting without resending.')); return
                value = matches[0]
                candidate = value.get('job_id', '')
                if not re.fullmatch(r'up_[0-9]+_[0-9a-f]+', candidate): return
                self.receipt['job_id'] = candidate
                try: self.save()
                except OSError: pass
            if value.get('job_id') != self.receipt.get('job_id') or value.get('command_id') != self.receipt['command_id']:
                self.publish(state='unknown', message=_ui('status_11', 'The server returned a result for a different transfer.')); return
            state = value.get('state')
            messages = {'queued':_ui('status_12', 'Waiting to transfer to the device'), 'hashing':_ui('status_13', 'Checking the video contents'), 'transferring':_ui('status_14', 'Transferring to the analysis device'), 'verifying':_ui('status_15', 'Verifying the transferred video'), 'done':_ui('status_16', 'Video transferred and verified'), 'cancelled':_ui('status_17', 'Video transfer cancelled'), 'failed':_ui('status_18', 'Video transfer failed')}
            if state == 'done' and (not isinstance(value.get('source_id'), str) or not isinstance(value.get('runner_input'), str)):
                self.publish(state='unknown', message=_ui('status_19', 'The transferred video has no input ID.')); return
            terminal = state in ('done','failed','cancelled')
            if terminal:
                self.busy = False; self.timer.stop(); self.clear_record()
            self.publish(**{k: value[k] for k in ('state','bytes','total','source_id','runner_input','sha256','skipped_transfer') if k in value}, message=(str(value['error']) if value.get('error') else messages.get(state, _ui('status_20', 'Transfer status unconfirmed'))))
            if state == 'done': self.completed.emit(value)
            elif self.cancel_wanted and not value.get('cancel_requested'): self.cancel()
        self.request('GET', '/api/inputs/jobs/' + jid if jid else '/api/inputs/jobs', None, received)

    def cancel(self):
        if not self.busy or self.closed: return
        self.cancel_wanted = True
        jid = self.receipt.get('job_id')
        if not jid:
            self.publish(message=_ui('status_21', 'Cancellation will follow server acceptance. Continuing to check the transfer result.')); return
        if self.checking: return
        self.cancel_wanted = False
        self.checking = True
        def received(status, value, ok):
            self.checking = False
            self.publish(message=_ui('status_22', 'Checking the final result after the cancellation request.') if ok else _ui('status_23', 'Cancellation is unconfirmed. Checking the final transfer status.'))
            self.refresh()
        self.request('POST', '/api/inputs/jobs/' + jid + '/cancel', {}, received)

    def abandon(self):
        """Stop local tracking after explicit confirmation, never claim cancellation."""
        if not self.busy or self.checking or self.state.get('state') != 'unknown': return
        try:
            if self.path.exists():
                os.replace(self.path, self.path.with_suffix('.'+self.receipt['command_id']+'.unresolved.json'))
        except OSError:
            self.publish(message=_ui('status_24', 'Could not archive the unconfirmed transfer record. Continuing to check.')); return
        self.busy = False; self.timer.stop(); self.cancel_wanted = False
        self.publish(state='untracked', message=_ui('status_25', 'Only app-side tracking has stopped. The server transfer may continue. Check the device video list before selecting again.'))

    def close(self):
        self.closed = True; self.timer.stop()
        for reply in list(self.replies): reply.abort()
