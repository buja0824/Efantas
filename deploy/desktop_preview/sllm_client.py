"""sLLM desktop control: explicit policy application, preparation and job observation."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location


def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_locale_spec = spec_from_file_location(__name__ + "_locale", Path(__file__).with_name("app_locale.py"))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)

TARGETS = ('request_server', 'analysis_device')
MODES = ('on_demand', 'on_connect', 'manual')
STATES = ('stopped', 'checking', 'starting', 'loading', 'ready', 'failed', 'unavailable', 'cancelled')
ACTIVE = ('checking', 'starting', 'loading')
ACTIONS = {
    'binary_missing': 'Install the sLLM runtime on the server.',
    'model_missing': 'Deploy an sLLM model to the analysis device or select a GGUF model for the request server.',
    'memory_insufficient': 'There is not enough memory. Stop other workloads or select a smaller model.',
    'port_in_use': 'Another program is using the sLLM port. Check the server port settings.',
    'start_failed': 'Could not start the sLLM. Check the server execution log.',
    'timeout': 'Model preparation timed out. Check the server status and try again.',
    'device_unreachable': 'Could not connect to the analysis device. Check the device connection.',
    'manual_mode': 'Manual start is selected. Prepare the sLLM in app settings and try again.',
    'script_outdated': 'Update the sLLM startup script on the analysis device.',
    'cancelled': 'Preparation was cancelled.',
}
ACTION_KEYS = {'binary_missing': 'p2.native.assistant.sllm_client.install_the_sllm_runtime_on_the_server', 'model_missing': 'p2.native.assistant.sllm_client.deploy_an_sllm_model_to_the_analysis_device', 'memory_insufficient': 'p2.native.assistant.sllm_client.there_is_not_enough_memory_stop_other_workloads', 'port_in_use': 'p2.native.assistant.sllm_client.another_program_is_using_the_sllm_port_check', 'start_failed': 'p2.native.assistant.sllm_client.could_not_start_the_sllm_check_the_server', 'timeout': 'p2.native.assistant.sllm_client.model_preparation_timed_out_check_the_server_status', 'device_unreachable': 'p2.native.assistant.sllm_client.could_not_connect_to_the_analysis_device_check', 'manual_mode': 'p2.native.assistant.sllm_client.manual_start_is_selected_prepare_the_sllm_in', 'script_outdated': 'p2.native.assistant.sllm_client.update_the_sllm_startup_script_on_the_analysis', 'cancelled': 'p2.native.assistant.sllm_client.preparation_was_cancelled'}


def advice(error):
    code = error.get('code') if isinstance(error, dict) else None
    return {'code': code if code in ACTIONS else 'unknown',
            'action': (_copy(ACTION_KEYS[code], ACTIONS[code]) if code in ACTIONS else _copy('p2.native.assistant.sllm_client.check_the_server_sllm_status_and_execution_log', 'Check the server sLLM status and execution log.'))}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_:.-]{1,160}', value):
        raise ValueError('invalid identifier')
    return value


def policy(value):
    out = {}
    for target in TARGETS:
        row = value[target]
        if row['mode'] not in MODES or type(row['idle_minutes']) is not int or not 0 <= row['idle_minutes'] <= 120:
            raise ValueError('invalid policy')
        out[target] = {'mode': row['mode'], 'idle_minutes': row['idle_minutes']}
    return out


def desired(settings):
    prefs = settings.sllm_preferences
    return policy({target: {'mode': prefs[target], 'idle_minutes': prefs['idle_minutes']} for target in TARGETS})


def job_view(value):
    jid = identifier(value['job_id'])
    if not jid.startswith('sllm_') or value['state'] not in STATES:
        raise ValueError('invalid job')
    return {'job_id': jid, 'state': value['state'], 'runtime_id': identifier(value['runtime_id']),
            'error': advice(value['error']) if value.get('error') else None,
            'cancel_requested': value.get('cancel_requested') is True,
            'reused': (value.get('result') or {}).get('reused') is True}


class SllmClient(QObject):
    stateChanged = Signal(str)

    def __init__(self, api, settings, data_dir, parent=None, *, allow_policy=False, allow_prepare=False):
        super().__init__(parent if parent is not None else api)
        self.api, self.settings = api, settings
        self.allow_policy, self.allow_prepare = allow_policy, allow_prepare
        identity = getattr(api, 'identity', '') if api else ''
        self.path = Path(data_dir) / ('sllm-session-' + hashlib.sha256(identity.encode()).hexdigest()[:16] + '.json')
        self.receipt = self.pending = self.review = None
        self.snapshot = {}; self.supported = False; self.message = ''; self.phase = 'waiting'
        self.busy = self.checking = self.closed = self.workflow_active = False; self.last_received = 0
        self.network = QNetworkAccessManager(self); self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.replies = set(); self.timer = QTimer(self); self.timer.setInterval(15000); self.timer.timeout.connect(self.refresh)
        try:
            saved = json.loads(self.path.read_text())
            if saved.get('version') == 1 and saved.get('identity') == identity:
                receipt = saved.get('receipt')
                if receipt:
                    self.receipt = {'instance_id': identifier(receipt['instance_id']), 'revision': identifier(receipt['revision'])}
                pending = saved.get('pending')
                if pending:
                    if pending['target'] not in TARGETS or not re.fullmatch(r'[0-9a-f]{32}', pending['command_id']): raise ValueError()
                    identifier(pending['instance_id'])
                    if pending.get('job_id'): identifier(pending['job_id'])
                    self.pending = {k: pending.get(k) for k in ('instance_id', 'command_id', 'target', 'job_id', 'cancel_sent')}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.pending = None
        if api:
            api.connectionChanged.connect(self._connection)

    def _store(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile('w', dir=self.path.parent, prefix='sllm-', suffix='.tmp', delete=False) as f:
                temporary = Path(f.name)
                json.dump({'version': 1, 'identity': self.api.identity, 'receipt': self.receipt, 'pending': self.pending}, f)
            os.replace(temporary, self.path)
        finally:
            if temporary: temporary.unlink(missing_ok=True)

    def _remember(self):
        try: self._store(); return True
        except OSError:
            self.message = _copy('p2.native.assistant.sllm_client.could_not_save_progress_check_write_permissions_for', 'Could not save progress. Check write permissions for the app data folder.')
            return False

    def _connection(self, raw):
        if json.loads(raw).get('status') == 'offline':
            self.last_received = 0; self.review = None; self.phase = 'offline'; self.publish()

    def _request(self, method, path, body, done):
        if self.closed: return
        if not self.api or not getattr(self.api, 'transport_available', True):
            done(0, {}, False); return
        origin = self.api.origin
        request = QNetworkRequest(QUrl(origin + path)); request.setTransferTimeout(20000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setRawHeader(b'Content-Type', b'application/json'); request.setRawHeader(b'Accept', b'application/json')
        reply = self.network.sendCustomRequest(request, method.encode(), json.dumps(body).encode() if body is not None else b'')
        self.replies.add(reply); buffer = bytearray()
        def read():
            if reply.isOpen(): buffer.extend(bytes(reply.readAll()))
            if len(buffer) > 512*1024: reply.abort()
        def finish():
            read(); self.replies.discard(reply)
            code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) or 0
            ok = reply.error() == QNetworkReply.NetworkError.NoError and 200 <= code < 300 and len(buffer) <= 512*1024
            try: value = json.loads(buffer)
            except (ValueError, UnicodeError): value = {}
            reply.deleteLater()
            if not self.closed and self.api.origin == origin and getattr(self.api, 'transport_available', True):
                done(code, value if isinstance(value, dict) else {}, ok)
            elif not self.closed: done(0, {}, False)
        reply.readyRead.connect(read); reply.finished.connect(finish)

    def publish(self):
        if self.closed: return
        fresh = bool(self.last_received and time.monotonic()-self.last_received < 30 and self.phase == 'ready')
        snapshot = self.snapshot if fresh else {}
        same = snapshot.get('policy') == desired(self.settings)
        recorded = bool(fresh and self.receipt and self.receipt == {'instance_id': snapshot['instance_id'], 'revision': snapshot['revision']})
        self.stateChanged.emit(json.dumps({'phase': self.phase, 'fresh': fresh, 'supported': self.supported,
            'allow_policy': self.allow_policy, 'allow_prepare': self.allow_prepare, 'busy': self.busy, 'checking': self.checking,
            'message': self.message, 'snapshot': snapshot, 'review': self.review, 'pending': self.pending,
            'applied': recorded and same, 'policy_matches': fresh and same}, ensure_ascii=False))

    def _read_status(self, done):
        def received(status, value, ok):
            try:
                if not ok: raise ValueError()
                sid = identifier(value['server']['instance_id']); rev = identifier(value['policy_revision'])
                pol = policy(value['policy']); rows = {}
                for target in TARGETS:
                    t = value['targets'][target]; rid = identifier(t['runtime_id']); rt = value['runtimes'][rid]
                    state = rt['state'] if rt.get('state') in STATES else 'unavailable'
                    rows[target] = {'state': state, 'runtime_id': rid, 'model': str(rt.get('model_id') or '')[:180],
                        'model_matches': rt.get('model_matches') if type(rt.get('model_matches')) is bool else None,
                        'managed': rt.get('managed') is True, 'needed': t.get('needed') is True,
                        'consumers': (rt.get('consumers') or {}).get('count', 0),
                        'job': job_view(rt['job']) if rt.get('job') else None,
                        'error': advice(rt['error']) if rt.get('error') else None}
                self.snapshot = {'instance_id': sid, 'revision': rev, 'policy': pol, 'targets': rows,
                                 'same_runtime': value.get('same_runtime') is True, 'origin': self.api.origin}
                self.last_received = time.monotonic(); self.phase = 'ready'
                if self.pending and self.pending['instance_id'] != sid:
                    self.pending = None; self._remember()
                    self.message = _copy('p2.native.assistant.sllm_client.the_server_process_changed_preparation_on_the_previous', 'The server process changed. Preparation on the previous server will not be cancelled or requested again here.')
                done(True)
            except (ValueError, TypeError, KeyError, AttributeError):
                self.phase = 'unsupported' if status in (404,405,501) else 'offline'
                self.last_received = 0; self.review = None; done(False)
        self._request('GET', '/api/sllm/status', None, received)

    @Slot(bool)
    def watchWorkflow(self, active):
        changed = self.workflow_active != active
        self.workflow_active = active
        self.timer.setInterval(2000 if active or self.pending else 15000)
        if changed and active: self.refresh()

    @Slot()
    def refresh(self):
        if self.closed or self.busy or self.checking: return
        if not self.api: self.publish(); return
        self.checking = True; self.publish()
        def finished(ok):
            def end():
                self.checking = False; self.timer.setInterval(2000 if self.pending or self.workflow_active else 15000); self.timer.start(); self.publish()
            if not ok: end(); return
            if self.pending: self._recover(end)
            else: end()
        if self.supported: self._read_status(finished); return
        def discovered(status, value, ok):
            self.supported = bool(ok and all(t in (value.get('targets') or {}) for t in TARGETS)
                                  and all(m in (value.get('modes') or {}) for m in MODES) and value.get('cancel_supported') is True)
            if self.supported: self._read_status(finished)
            else:
                self.phase = 'unsupported' if status in (404,405,501) or ok else 'offline'; finished(False)
        self._request('GET', '/api/sllm/capabilities', None, discovered)

    def _guard(self):
        return not self.closed and not self.busy and not self.checking and self.supported and bool(self.api and getattr(self.api,'transport_available',True))

    @Slot()
    def reviewPolicy(self):
        if not self._guard() or not self.allow_policy or self.pending: return
        self.busy = True; self.message = ''; self.publish()
        def ready(ok):
            self.busy = False
            if ok:
                self.review = {'instance_id': self.snapshot['instance_id'], 'revision': self.snapshot['revision'],
                    'before': self.snapshot['policy'], 'after': desired(self.settings), 'origin': self.api.origin}
            self.publish()
        self._read_status(ready)

    @Slot()
    def dismissReview(self):
        self.review = None; self.publish()

    @Slot()
    def applyPolicy(self):
        if not self._guard() or not self.allow_policy or not self.review or self.pending: return
        reviewed = copy.deepcopy(self.review); self.review = None; self.busy = True; self.publish()
        def ready(ok):
            if not ok or reviewed['instance_id'] != self.snapshot.get('instance_id') or reviewed['revision'] != self.snapshot.get('revision') or reviewed['after'] != desired(self.settings):
                self.busy = False; self.message = _copy('p2.native.assistant.sllm_client.the_server_or_settings_changed_review_the_changes', 'The server or settings changed. Review the changes again.'); self.publish(); return
            body = {**reviewed['after'], 'expected_revision': reviewed['revision']}
            def applied(status, value, success):
                self.busy = False
                try:
                    if not success or value.get('ok') is not True or value['server']['instance_id'] != reviewed['instance_id'] or policy(value['policy']) != reviewed['after']: raise ValueError()
                    self.receipt = {'instance_id': reviewed['instance_id'], 'revision': identifier(value['revision'])}
                    self.message = _copy('p2.native.assistant.sllm_client.applied_the_startup_mode_on_the_server', 'Applied the startup mode on the server.'); self._remember()
                except (ValueError, KeyError, TypeError):
                    self.message = _copy('p2.native.assistant.sllm_client.the_policy_changed_review_it_again', 'The policy changed. Review it again.') if status==409 else _copy('p2.native.assistant.sllm_client.the_application_outcome_is_unconfirmed_checking_server_settings', 'The application outcome is unconfirmed. Checking server settings without resending.')
                self.refresh()
            self._request('PUT', '/api/sllm/policy', body, applied)
        self._read_status(ready)

    @Slot(str)
    def prepare(self, target):
        if target not in TARGETS or not self._guard() or not self.allow_prepare or self.pending: return
        self.busy = True; self.review = None; self.message = ''; self.publish()
        before = self.snapshot.get('instance_id')
        def ready(ok):
            if not ok or before != self.snapshot['instance_id']:
                self.busy = False; self.message = _copy('p2.native.assistant.sllm_client.check_the_connected_server_before_preparing_the_model', 'Check the connected server before preparing the model.'); self.publish(); return
            self.pending = {'instance_id': before, 'target': target, 'command_id': uuid.uuid4().hex, 'job_id': None, 'cancel_sent': False}
            if not self._remember(): self.pending = None; self.busy = False; self.publish(); return
            body = {'target': target, 'purpose': 'desktop', 'command_id': self.pending['command_id'], 'expected_policy_revision': self.snapshot['revision']}
            def started(status, value, success):
                self.busy = False
                try:
                    if not success or value['server']['instance_id'] != before or value['command_id'] != body['command_id']: raise ValueError()
                    self.pending['job_id'] = identifier(value['job_id']); self._remember()
                    self.message = _copy('p2.native.assistant.sllm_client.preparation_requested_checking_progress', 'Preparation requested. Checking progress.')
                except (ValueError, KeyError, TypeError):
                    if status in (400,401,403,409,422): self.pending = None; self._remember()
                    self.message = _copy('p2.native.assistant.sllm_client.check_the_preparation_request_outcome_its_receipt_is', 'Check the preparation request outcome. Its receipt is queried without automatically starting it again.')
                self.refresh()
            self._request('POST', '/api/sllm/prepare', body, started)
        self._read_status(ready)

    def _recover(self, done):
        p = self.pending
        if not p: done(); return
        path = '/api/sllm/jobs/' + p['job_id'] if p.get('job_id') else '/api/device/command/' + p['command_id']
        def received(status, value, ok):
            try:
                if not ok: raise ValueError()
                if not p.get('job_id'):
                    result = value  # The command lookup flattens the original receipt.
                    if value.get('command_id') != p['command_id'] or value.get('kind') != 'sllm_prepare': raise ValueError()
                    if value.get('state') == 'rejected': self.pending = None; self._remember(); done(); return
                    if result.get('server',{}).get('instance_id') != p['instance_id']: raise ValueError()
                    p['job_id'] = identifier(result['job_id']); self._remember(); self._recover(done); return
                job = job_view(value)
                if job['job_id'] != p['job_id']: raise ValueError()
                for row in self.snapshot['targets'].values():
                    if row['runtime_id'] == job['runtime_id']: row['job'] = job
                if job['state'] not in ACTIVE:
                    self.message = job['error']['action'] if job['error'] else _copy('p2.native.assistant.sllm_client.sllm_preparation_is_complete', 'sLLM preparation is complete.') if job['state']=='ready' else _copy('p2.native.assistant.sllm_client.preparation_is_complete', 'Preparation is complete.')
                    self.pending = None; self._remember()
            except (ValueError, KeyError, TypeError):
                self.message = _copy('p2.native.assistant.sllm_client.could_not_verify_the_preparation_record_checking_server', 'Could not verify the preparation record. Checking server status without starting another operation.')
            done()
        self._request('GET', path, None, received)

    @Slot()
    def cancel(self):
        if not self.allow_prepare or not self._guard() or not self.pending or not self.pending.get('job_id') or self.pending.get('cancel_sent'): return
        p = dict(self.pending); self.busy = True; self.publish()
        def ready(ok):
            if not ok or not self.pending or self.snapshot['instance_id'] != p['instance_id']:
                self.busy = False; self.publish(); return
            # Cancel is not idempotent: persist BEFORE sending, never retry it.
            self.pending['cancel_sent'] = True
            if not self._remember(): self.busy = False; self.publish(); return
            def cancelled(status, value, success):
                self.busy = False
                if success and value.get('cancelled_for_caller') is True:
                    self.pending = None; self.message = _copy('p2.native.assistant.sllm_client.cancelled_this_preparation_request_preparation_needed_by_other', 'Cancelled this preparation request. Preparation needed by other waiting tasks continues.'); self._remember()
                elif success and value.get('cancelled') is True: self.message = _copy('p2.native.assistant.sllm_client.cancellation_requested_wait_while_the_server_cleans_up', 'Cancellation requested. Wait while the server cleans up.')
                else: self.message = _copy('p2.native.assistant.sllm_client.checking_cancellation_the_cancellation_request_is_not_repeated', 'Checking cancellation. The cancellation request is not repeated, to avoid affecting other requests.')
                self.refresh()
            self._request('POST', '/api/sllm/jobs/' + p['job_id'] + '/cancel', {}, cancelled)
        self._read_status(ready)

    def close(self):
        if self.closed: return
        self.closed = True; self.timer.stop()
        if self.api:
            try: self.api.connectionChanged.disconnect(self._connection)
            except (RuntimeError, TypeError): pass
        for reply in list(self.replies):
            reply.readyRead.disconnect(); reply.finished.disconnect()
            reply.abort(); reply.deleteLater()
        self.replies.clear()
