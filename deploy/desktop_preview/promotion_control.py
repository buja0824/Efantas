"""Opt-in card approval. Only recorded evidence is selected; no device commands."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from urllib.parse import quote
import uuid

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location
_locale_spec = spec_from_file_location(__name__ + "_locale", Path(__file__).with_name("app_locale.py"))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

CONTRACT = 'promotion-atomic-v1'
PROFILE_FIELDS = ('id', 'name', 'version', 'device', 'domain', 'environment')


def card_path(card_id):
    if (not isinstance(card_id, str) or not card_id or len(card_id) > 512
            or any(ord(c) < 32 or ord(c) == 127 for c in card_id)
            or any(part in ('.', '..') for part in card_id.split('/'))):
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.15a53a8e4b', fallback='Check the card ID.'))
    return '/api/promotion/' + quote(card_id, safe='')


def payload(data, review):
    """Build the wire body from a fresh review, never renderer-supplied measurements."""
    card_id = data['card_id']
    card_path(card_id)
    if (review.get('card_id') != card_id or review.get('revision') != data['expected_revision']
            or review.get('approval_contract') != CONTRACT
            or {k: review.get(k) for k in ('gate_g1', 'gate_g2')} != data['evidence_source']):
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.59ac8b960e', fallback='The review changed or this server does not provide the approval-storage contract. Fetch the information again.'))
    to = {'candidate': 'canary', 'canary': 'promoted'}.get(review.get('stage'))
    if not to or to != data['to']:
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.3753bb9bcb', fallback='Check the next promotion stage again.'))
    by = data['by'].strip()
    if not by or len(by) > 80:
        raise ValueError(_locale.text('p2.analysis.promotion_controls.f8d6cd2785b9', fallback="Enter the approver's display name."))
    old_profile = review.get('profile')
    if old_profile is not None and not isinstance(old_profile, dict):
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.6c54cb8272', fallback='The existing support-scope record format could not be verified.'))
    edits = data['profile_fields']
    if not isinstance(edits, dict) or set(edits) != set(PROFILE_FIELDS):
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.7b3fc53ee2', fallback='Check the support-scope input.'))
    profile = dict(old_profile or {})
    for key, value in edits.items():
        if not isinstance(value, str) or len(value) > 500:
            raise ValueError(_locale.text('native.p2.analysis.promotion_control.f3e62b50c0', fallback='Limit each support-scope field to 500 characters.'))
        # Preserve unknown structured fields; only these six declaration fields are edited.
        profile[key] = value.strip()
    if any(not profile[k] for k in ('id', 'name', 'version', 'domain')):
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.5e5bdab481', fallback="Enter the support scope's ID, name, version and domain."))
    if data.get('accepted_limits') is not True:
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.e3fb778709', fallback='Review the displayed limits and what will be saved.'))
    g1, g2 = review.get('gate_g1'), review.get('gate_g2')
    if not isinstance(g1, dict) or g1.get('state') != 'pass':
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.e8685af690', fallback='Recorded evidence of passing the offline evaluation is required.'))
    indices = data['condition_indices']
    if (not isinstance(indices, list) or any(type(i) is not int or i < 0 for i in indices)
            or len(indices) != len(set(indices))):
        raise ValueError(_locale.text('native.p2.analysis.promotion_control.aa00cdd3ce', fallback='Check the selected measurement conditions.'))
    conditions = (g2 or {}).get('conditions') if isinstance(g2, dict) else None
    chosen = []
    for index in indices:
        if not isinstance(conditions, list) or index >= len(conditions):
            raise ValueError(_locale.text('native.p2.analysis.promotion_control.6d5bec3a9e', fallback='The selected measurement condition is not in the records.'))
        condition = conditions[index]
        ev = condition.get('evidence') if isinstance(condition, dict) else None
        candidate = (review.get('candidate') or {}).get('candidate_id')
        if (not isinstance(ev, dict) or not (ev.get('id') or ev.get('sha'))
                or condition.get('evidence_ok') is not True
                or (ev.get('candidate_id') and candidate and ev['candidate_id'] != candidate)):
            raise ValueError(_locale.text('native.p2.analysis.promotion_control.987a1b79fd', fallback='Choose from the server-accepted evidence records for this candidate.'))
        chosen.append(condition)
    if to == 'promoted':
        if (not isinstance(g2, dict) or any(g2.get(k) is None for k in
                ('decision_match', 'report_reproduce', 'fps_drop_pct', 'ram_drift_mb'))
                or len(chosen) < 2 or len({str(c.get('illumination') or '').strip().lower() for c in chosen} - {''}) < 2):
            raise ValueError(_locale.text('native.p2.analysis.promotion_control.3d6d139cd7', fallback='Production promotion requires measured metrics and at least two evidence conditions with different illumination levels.'))
    return {'card_id': card_id, 'expected_revision': data['expected_revision'], 'to': to, 'by': by,
            'profile': profile, 'gate_g1': g1, 'gate_g2': {**g2, 'conditions': chosen} if isinstance(g2, dict) else None}


def interpret(status, value, ok, command, lookup=False):
    unknown = {'outcome': 'unknown', 'unresolved': True, 'message': _locale.text('native.p2.analysis.promotion_control.78d4f1dfc2', fallback='The save outcome could not be verified. Checking command records without resending.')}
    if not isinstance(value, dict):
        return unknown
    match = value.get('command_id') == command.get('command_id') and value.get('kind', 'promote') == 'promote'
    if match:
        state = value.get('state')
        if (ok and status == 200 and value.get('ok') is True
                and value.get('card_id') == command['card_id'] and value.get('stage') == command['to']
                and value.get('by') == command['by'] and isinstance(value.get('saved_revision'), str) and value['saved_revision']
                and value.get('command_tracked') is True and value.get('revision_checked') is True
                and (('state' not in value and 'saved' not in value) or (state == 'done' and value.get('saved') is True))):
            return {'outcome': 'saved', 'unresolved': False, 'saved_revision': value['saved_revision'],
                    'message': _locale.text('native.p2.analysis.promotion_control.a6406fd936', fallback='Approval was saved to the card. Apply the actual model separately.')}
        if ok and status in (200, 202) and state == 'in_progress' and value.get('saved') is False:
            return {'outcome': 'in_progress', 'unresolved': True, 'message': _locale.text('native.p2.analysis.promotion_control.8af16d4a74', fallback='The server is processing the approval request. Checking command records.')}
        if (state == 'rejected' and value.get('saved') is False and type(value.get('retryable')) is bool
                and ((lookup and ok and status == 200) or status in (400, 404, 409, 422, 503))):
            return {'outcome': 'rejected', 'unresolved': False, 'message': str(value.get('error') or _locale.text('native.p2.analysis.promotion_control.6b12edccdd', fallback='Rejected before saving.'))[:600]}
        if state == 'failed' and value.get('saved') == 'unknown':
            return {'outcome': 'failed', 'unresolved': True, 'message': _locale.text('native.p2.analysis.promotion_control.510a5e9f35', fallback='A server error left the save outcome unconfirmed. Check the command records.')}
    if (not lookup and 'state' not in value and 'saved' not in value and ('command_id' not in value or match)
            and status in (400, 401, 403, 404, 409, 422, 501, 503) and value.get('error')):
        return {'outcome': 'rejected', 'unresolved': False, 'message': str(value['error'])[:600]}
    return unknown


class PromotionClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, read_client, journal_path, parent=None):
        super().__init__(parent)
        self.read_client, self.journal_path = read_client, Path(journal_path)
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed = self.busy = self.checking = self.unresolved = self.journal_error = False
        self.command = None
        self.state = {'outcome': 'idle', 'message': ''}
        self.pending, self.requests = set(), []
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.refresh)
        if self.journal_path.exists():
            try:
                stored = json.loads(self.journal_path.read_text(encoding='utf-8'))
                c = stored['command']
                if (stored['origin'] != getattr(read_client, 'identity', read_client.origin) or not re.fullmatch(r'[0-9a-f]{32}', c['command_id'])
                        or c['to'] not in ('canary', 'promoted') or not isinstance(c['by'], str)):
                    raise ValueError()
                card_path(c['card_id'])
                self.command, self.unresolved = c, True
                self.state = {'outcome': 'unknown', 'message': _locale.text('native.p2.analysis.promotion_control.0ef2a29102', fallback='Checking the previous approval request record.')}
            except (OSError, ValueError, KeyError, TypeError):
                self.journal_error = True
                self.state = {'outcome': 'unknown', 'message': _locale.text('native.p2.analysis.promotion_control.4be263e8d5', fallback='The previous approval request record could not be read. Check the request journal in the app data directory.')}

    def _emit(self):
        if not self.closed:
            self.stateChanged.emit(json.dumps({**self.state, 'busy': self.busy,
                'unresolved': self.unresolved or self.journal_error, 'card_id': (self.command or {}).get('card_id'),
                'to': (self.command or {}).get('to'), 'command_id': (self.command or {}).get('command_id')}, ensure_ascii=False))

    def _request(self, method, path, body, callback):
        assert ((method == 'GET' and re.fullmatch(r'/api/device/command/[0-9a-f]{32}', path))
                or (method in ('GET', 'POST') and re.fullmatch(r'/api/promotion/(?:[A-Za-z0-9_~.-]|%[A-F0-9]{2})+', path)))
        request = QNetworkRequest(QUrl(self.read_client.origin + path))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(6000)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setRawHeader(b'Content-Type', b'application/json')
        reply = self.network.get(request) if method == 'GET' else self.network.post(request, json.dumps(body, allow_nan=False).encode())
        self.requests.append((method, path))
        self.pending.add(reply)
        buffer = bytearray()
        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 2 * 1024 * 1024:
                reply.abort()
        def done():
            consume()
            self.pending.discard(reply)
            try:
                value = json.loads(buffer) if len(buffer) <= 2 * 1024 * 1024 else None
            except (ValueError, UnicodeDecodeError):
                value = None
            if not self.closed:
                callback(reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute), value,
                         reply.error() == QNetworkReply.NetworkError.NoError)
            reply.deleteLater()
        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    @Slot(str)
    def submit(self, raw):
        if self.closed or self.busy or self.unresolved or self.journal_error or not self.read_client.running:
            return
        try:
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError()
            data = json.loads(raw)
            path = card_path(data['card_id'])
            if not isinstance(data.get('expected_revision'), str) or not data['expected_revision']:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self.state = {'outcome': 'rejected', 'message': _locale.text('native.p2.analysis.promotion_control.f6b6f0f7cd', fallback='Review the card and approval details again.')}
            self._emit()
            return
        self.busy = True
        self.command = {'card_id': data['card_id'], 'to': data.get('to')}
        self.state = {'outcome': 'checking', 'message': _locale.text('native.p2.analysis.promotion_control.c4fa530775', fallback='Rechecking the reviewed card and measurement records.')}
        self._emit()
        def checked(status, review, ok):
            try:
                if not ok or status != 200 or not isinstance(review, dict):
                    raise ValueError(_locale.text('native.p2.analysis.promotion_control.cf7a160210', fallback='The card query failed before approval.'))
                command = payload(data, review)
                self.command = {**command, 'command_id': uuid.uuid4().hex}
                self.journal_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.journal_path.with_suffix('.tmp')
                temporary.write_text(json.dumps({'origin': getattr(self.read_client, 'identity', self.read_client.origin), 'command': self.command}, allow_nan=False), encoding='utf-8')
                os.replace(temporary, self.journal_path)
            except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
                self.busy = False
                self.state = {'outcome': 'rejected', 'message': str(error)[:600] or _locale.text('native.p2.analysis.promotion_control.5fd5b43595', fallback='Check the approval input or request journal storage.')}
                self._emit()
                return
            self.unresolved = True
            self.state = {'outcome': 'sending', 'message': _locale.text('native.p2.analysis.promotion_control.f45d86ac76', fallback='Saving approval on the server.')}
            self._emit()
            self.poll.start()
            self._request('POST', path, self.command, self._result)
        self._request('GET', path, None, checked)

    def _result(self, status, value, ok, lookup=False):
        self.busy = self.checking = False
        self.state = interpret(status, value, ok, self.command, lookup)
        self.unresolved = self.state['unresolved']
        if not self.unresolved:
            self.poll.stop()
            try:
                self.journal_path.unlink(missing_ok=True)
            except OSError:
                pass  # Reopening a leftover journal only queries the receipt; it never resends.
        self.read_client.refresh()
        self._emit()

    @Slot()
    def refresh(self):
        self._emit()
        if self.closed or self.busy or self.checking or self.journal_error or not self.unresolved:
            return
        self.checking = True
        self.poll.start()
        self._request('GET', '/api/device/command/' + self.command['command_id'], None,
                      lambda status, value, ok: self._result(status, value, ok, True))

    def close(self):
        self.closed = True
        self.poll.stop()
        for reply in list(self.pending):
            reply.abort()
