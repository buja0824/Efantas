"""Opt-in event feedback transport. Cannot start, stop or deploy anything."""
from __future__ import annotations

import json
import re

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest



from pathlib import Path as _LocalePath
from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
_copy_spec = _locale_spec_for(__name__ + "_copy_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_copy_spec)
_copy_spec.loader.exec_module(_locale)

def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

VERDICTS = ('true_positive', 'false_positive', 'unsure')


def reference(event):
    origin = event.get('origin') if isinstance(event.get('origin'), dict) else {}
    camera = event.get('camera') if event.get('camera') is not None else event.get('camera_id')
    timestamp = event.get('timestamp') if event.get('timestamp') is not None else event.get('ts')
    values = (event.get('id'), event.get('query_id'), camera, timestamp, origin.get('session'))
    return [value if index == 3 and type(value) in (int, float)
            else str(value) if value is not None else '' for index, value in enumerate(values)]


class FeedbackClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, read_client, parent=None):
        super().__init__(parent)
        self.read_client = read_client
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed = False
        self.pending = set()
        self.states = {}
        self.requests = []

    def _state(self, event_id, status, message, **extra):
        self.states[event_id] = {'status': status, 'message': message, **extra}
        if not self.closed:
            self.stateChanged.emit(json.dumps(self.states, ensure_ascii=False))

    @Slot()
    def refresh(self):
        self.stateChanged.emit(json.dumps(self.states, ensure_ascii=False))
        self.read_client.refresh()

    @Slot(str)
    def submit(self, raw):
        if self.closed or not self.read_client.running:
            return
        try:
            data = json.loads(raw)
            event_id = data['event_id']
            if 'groups' in data:
                groups=data['groups']
                if not isinstance(groups,dict) or len(groups)>32 or any(not isinstance(k,str) or not 1<=len(k)<=80 or k.startswith('_') or not isinstance(v,str) or len(v)>200 for k,v in groups.items()):return
            body = {k: data[k].strip() for k in ('verdict', 'reason', 'by')}
            if (not isinstance(event_id, str) or not re.fullmatch(r'\d{1,20}', event_id)
                    or body['verdict'] not in VERDICTS or len(body['reason']) > 1000
                    or not body['by'] or len(body['by']) > 80
                    or not isinstance(data['reference'], list) or len(data['reference']) != 5
                    or any(not isinstance(v, str) and not (i == 3 and type(v) in (int, float)) for i, v in enumerate(data['reference']))
                    or (data.get('previous') is not None and not isinstance(data['previous'], dict))):
                return
        except (ValueError, TypeError, KeyError, AttributeError):
            return
        if 'groups' in data:body['groups']={k:v.strip() for k,v in data['groups'].items() if v.strip()}
        if self.states.get(event_id, {}).get('status') in ('checking', 'sending'):
            return
        # Unknown outcomes are never retried automatically. A fresh dialog must
        # show the current server record before the user can submit a new opinion.
        self._state(event_id, 'checking', _copy('device_legacy.checking_the_report_and_its_current_assessment_record', 'Checking the report and its current assessment record.'))

        def checked(ok, raw_body, status):
            if self.closed:
                return
            try:
                packet = json.loads(raw_body) if ok else {}
                events = packet['events']
                matches = [e for e in events if isinstance(e, dict) and str(e.get('id')) == event_id]
                event = next((e for e in reversed(matches) if e.get('report_status') == 'done'), matches[-1] if matches else None)
                valid = (event is not None and reference(event) == data['reference']
                         and event.get('feedback') == data.get('previous'))
            except (ValueError, TypeError, KeyError):
                valid = False
            if not valid:
                self._state(event_id, 'rejected', _copy('p2.native.assistant.feedback_api.the_report_or_feedback_record_changed_or_is', 'The report or feedback record changed or is unavailable. Check again.'))
                self.read_client.refresh()
                return
            previous = event.get('feedback') or {}
            if all((previous.get(k) or ({} if isinstance(v,dict) else '')) == v for k, v in body.items()):
                self._state(event_id, 'unchanged', _copy('p2.native.assistant.feedback_api.identical_feedback_is_already_recorded_on_the_server', 'Identical feedback is already recorded on the server. No additional record was saved.'))
                return
            self._state(event_id, 'sending', _copy('p2.native.assistant.feedback_api.saving_feedback_to_the_server', 'Saving feedback to the server.'))
            self._post(event_id, body)

        self.read_client._get('/api/state', checked)

    def _post(self, event_id, body):
        path = '/api/events/' + event_id + '/feedback'
        request = QNetworkRequest(QUrl(self.read_client.origin + path))
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setRawHeader(b'Content-Type', b'application/json')
        request.setTransferTimeout(6000)
        reply = self.network.post(request, json.dumps(body, ensure_ascii=False).encode('utf-8'))
        self.requests.append(('POST', path))
        self.pending.add(reply)
        buffer = bytearray()

        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 65536:
                reply.abort()

        def done():
            consume()
            self.pending.discard(reply)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            try:
                value = json.loads(buffer) if len(buffer) <= 65536 else None
            except (ValueError, UnicodeDecodeError):
                value = None
            if not self.closed:
                self._result(event_id, body, status, value, reply.error() == QNetworkReply.NetworkError.NoError)
            reply.deleteLater()

        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    def _result(self, event_id, body, status, value, ok):
        if (ok and status == 200 and isinstance(value, dict) and value.get('ok') is True
                and str(value.get('event_id')) == event_id and value.get('verdict') == body['verdict']
                and type(value.get('linked_to_session')) is bool):
            self._state(event_id, 'saved', _copy('p2.native.assistant.feedback_api.feedback_saved_to_the_server', 'Feedback saved to the server.'), linked=value['linked_to_session'])
        elif status in (400, 401, 403, 404, 405, 422, 501):
            self._state(event_id, 'rejected', _copy('p2.native.assistant.feedback_api.could_not_save_feedback_check_that_the_report', 'Could not save feedback. Check that the report exists, access permissions, and server support.'))
        else:
            self._state(event_id, 'unknown', _copy('p2.native.assistant.feedback_api.the_save_outcome_is_unconfirmed_the_request_was', 'The save outcome is unconfirmed. The request was not resent. Refresh the server record.'))
        self.read_client.refresh()

    def close(self):
        self.closed = True
        for reply in list(self.pending):
            reply.abort()
