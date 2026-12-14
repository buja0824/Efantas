"""Read-only desktop transport. No operations server imports or process control."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import re
from urllib.parse import quote, urlsplit

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImageReader
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def _copy(key, fallback, values=None):
    """Translate app-authored display copy; preserve external data separately."""
    return _locale.text(key, values, fallback=fallback)

_locale_spec = spec_from_file_location('efantas_read_api_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def api_origin(value: str) -> str:
    """First adapter targets a separately started loopback server, without credentials."""
    url = urlsplit(value)
    if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', 'localhost', '::1')
            or url.username is not None or url.password is not None
            or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError(_copy('p2.native.assistant.read_api.use_a_local_read_server_address_in_the', 'Use a local read-server address in the form http://127.0.0.1:port.'))
    port = url.port if url.port is not None else 80
    if not 1 <= port <= 65535:
        raise ValueError(_copy('p2.native.assistant.read_api.check_the_server_port', 'Check the server port.'))
    hostname = '[::1]' if url.hostname == '::1' else url.hostname
    return f'http://{hostname}:{port}'


def thumbnail_image(body, status, headers):
    """Decode a bounded raster or preserve a known blur refusal without fallback."""
    if status == 409:
        try:
            value = json.loads(body)
            if not isinstance(value, dict):
                raise ValueError('invalid error envelope')
            # Legacy routes put the diagnostic sentence in `error` and keep
            # code/reason beside it. The v1 envelope nests an error object.
            error = value.get('error') if isinstance(value.get('error'), dict) else value
            details = error.get('details') if isinstance(error.get('details'), dict) else error
            if error.get('code') == 'face_safe_unavailable':
                reason = details.get('reason')
                return {'state': 'blocked', 'code': 'face_safe_unavailable',
                        'reason': reason if reason in ('models_missing', 'anonymized_copy_missing', 'processing_failed') else 'unknown'}, ''
        except (ValueError, UnicodeError, TypeError, AttributeError):
            pass
        return {'state': 'missing'}, ''
    if status != 200 or not body.startswith(b'\xff\xd8\xff'):
        return {'state': 'missing'}, ''
    blur, rule = headers.get('x-efantas-face-blur'), headers.get('x-efantas-face-blur-rule')
    metadata = {'blur': 'unknown'}
    if blur is not None or rule is not None:
        if blur not in ('all', 'partial', 'none') or rule not in ('app_identity', 'app_general', 'out_identity', 'out_general', 'strict', 'unknown_run'):
            return {'state': 'missing'}, ''
        metadata = {'blur': blur, 'rule': rule}
    source = QBuffer(); source.setData(QByteArray(body)); source.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(source); size = reader.size()
    if not reader.canRead() or min(size.width(), size.height()) < 1 or size.width() * size.height() > 40_000_000:
        return {'state': 'missing'}, ''
    image = reader.read(); output = QBuffer(); output.open(QIODevice.OpenModeFlag.WriteOnly)
    if image.isNull() or not image.save(output, 'JPEG'):
        return {'state': 'missing'}, ''
    return {'state': 'ready', 'face_blur': metadata}, 'data:image/jpeg;base64,' + base64.b64encode(bytes(output.data())).decode('ascii')


class ReadApiClient(QObject):
    snapshotReady = Signal(str)
    connectionChanged = Signal(str)
    thumbnailReady = Signal(str, str)
    thumbnailStatusReady = Signal(str, str)
    thumbnailCacheInvalidated = Signal()
    operationsReady = Signal(str)
    modelsReady = Signal(str)
    promotionReady = Signal(str)
    tasksReady = Signal(str)
    domainsReady = Signal(str)
    configReady = Signal(str)
    healthReady = Signal(str)
    layerEvidenceReady = Signal(str)

    def __init__(self, origin: str, parent=None, *, identity=None):
        super().__init__(parent)
        self.origin = api_origin(origin)
        self.identity = identity or self.origin
        self.transport_available = True
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.running = False
        self.last_success = None
        self.connection = 'loading'
        self.connection_reason = None
        self.connection_observed_at = None
        self.stream_status = 'connecting'
        self.pending = set()
        self.batch = None
        self.refresh_again = False
        self.stream_reply = None
        self.stream_buffer = b''
        self.thumb_pending = set()
        self._thumbnail_replies = {}
        self._face_blur_revision = 0
        self.allowed_thumbnails = set()
        self.requests = []
        self.operations_watched = False
        self.operations_epoch = 0
        self.operations_replies = set()
        self.models_watched = False
        self.models_epoch = 0
        self.models_reply = None
        self.promotion_card = ''
        self.promotion_epoch = 0
        self.promotion_reply = None
        self.tasks_watched = False
        self.tasks_epoch = 0
        self.tasks_reply = None
        self.domains_watched = False
        self.domains_epoch = 0
        self.domains_reply = None
        self.config_watched = False
        self.config_epoch = 0
        self.config_reply = None
        self.health_watched = False
        self.health_epoch = 0
        self.health_reply = None
        self.layers_watched = False
        self.layers_epoch = 0
        self.layer_replies = {}
        self.layer_card = ''
        self.retry_ms = 1000
        self.poll = QTimer(self)
        self.poll.setInterval(10000)
        self.poll.timeout.connect(self.refresh)
        self.dirty = QTimer(self)
        self.dirty.setSingleShot(True)
        self.dirty.setInterval(300)
        self.dirty.timeout.connect(self.refresh)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self._connect_stream)

    def _status(self, state=None, *, reason=None):
        if state:
            self.connection = state
        if reason is not None:
            self.connection_reason = reason
            self.connection_observed_at = datetime.now(timezone.utc).isoformat()
        self.connectionChanged.emit(json.dumps({
            'reason': self.connection_reason, 'observedAt': self.connection_observed_at,
            'status': self.connection, 'stream': self.stream_status,
            'lastSuccess': self.last_success,
        }))

    def _get(self, path, finished=None, limit=8 * 1024 * 1024, stream=False, image_headers=False):
        assert path in ('/api/home', '/api/state', '/api/stream', '/api/search/aux', '/api/search/policy', '/api/device', '/api/tasks', '/api/domains', '/api/device/config', '/api/health', '/api/runtime', '/api/runs', '/api/llm/capabilities', '/api/llm/status?refresh=1', '/api/monitor', '/api/device/inputs', '/api/device/inputs?refresh=1', '/api/chain/capabilities', '/api/inputs/jobs', '/api/inputs/stream', '/api/connection/descriptor?method=ssh', '/api/connection/descriptor?method=direct') or re.fullmatch(r'/api/events/\d{1,20}/thumb\.jpg', path) or re.fullmatch(r'/api/promotion/(?:[A-Za-z0-9_~.-]|%[A-F0-9]{2})+', path) or re.fullmatch(r'/api/runs/[A-Za-z0-9_-]{1,128}', path) or re.fullmatch(r'/api/models/io\?card_id=(?:[A-Za-z0-9_~.-]|%[A-F0-9]{2})+', path)
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(35000 if stream else 6000)
        request.setRawHeader(b'Accept', b'text/event-stream' if stream else b'application/json, image/jpeg')
        reply = self.network.get(request)
        self.requests.append(('GET', path))
        self.requests = self.requests[-500:]
        self.pending.add(reply)
        buffer = bytearray()

        def consume():
            if reply.isOpen():
                buffer.extend(bytes(reply.readAll()))
            if len(buffer) > limit:
                reply.abort()

        if not stream:
            reply.readyRead.connect(consume)

        def done():
            self.pending.discard(reply)
            if not stream:
                consume()
                status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                ok = reply.error() == QNetworkReply.NetworkError.NoError and status == 200 and len(buffer) <= limit
                if self.running and finished:
                    if image_headers:
                        headers = {bytes(k).decode('ascii', 'replace').lower(): bytes(v).decode('utf-8', 'replace') for k, v in reply.rawHeaderPairs()}
                        finished(ok, bytes(buffer), status, headers)
                    else:
                        finished(ok, bytes(buffer), status)
            reply.deleteLater()

        reply.finished.connect(done)
        return reply

    @Slot()
    def start(self):
        if not self.transport_available:
            self._status("offline", reason="transport_error")
            return
        if self.running:
            self.refresh()
            return
        self.running = True
        self._status('loading')
        self.poll.start()
        self.refresh()
        self._connect_stream()

    @Slot()
    def refresh(self):
        if not self.running:
            return
        self._read_operations()
        self._read_models()
        self._read_promotion()
        self._read_tasks()
        self._read_domains()
        self._read_config()
        self.refreshHealth()
        self._read_layers()
        if self.batch is not None:
            self.refresh_again = True
            return
        self.batch = {}
        batch = self.batch
        failures = []

        def receive(name, ok, body, status):
            try:
                value = json.loads(body) if ok else None
            except (ValueError, UnicodeDecodeError):
                value = None
            valid = isinstance(value, dict) and 'search' in value
            if name == 'state':
                valid = valid and isinstance(value.get('events'), list)
            else:
                valid = valid and isinstance(value.get('cams'), dict) and isinstance(value.get('recent_events'), list)
            if not valid:
                failures.append('transport_error' if status is None else 'unsupported_endpoint' if status in (404, 405, 501)
                                else 'denied' if status in (401, 403) else 'server_error' if status >= 500 else 'invalid_response')
            batch[name] = value if valid else None
            if len(batch) != 2:
                return
            self.batch = None
            if all(batch.values()):
                self.last_success = datetime.now(timezone.utc).isoformat()
                self.allowed_thumbnails = {
                    str(e['id']) for e in batch['state']['events']
                    if isinstance(e, dict) and re.fullmatch(r'\d{1,20}', str(e.get('id', '')))
                    and e.get('thumb_url') == f"/api/events/{e['id']}/thumb.jpg"
                }
                self.snapshotReady.emit(json.dumps({**batch, 'receivedAt': self.last_success}, ensure_ascii=False))
                self._status('ready', reason='ready')
            else:
                # Endpoint availability and a failed network transport are different facts.
                # The common v1 API can work on a server without these legacy routes.
                reason = next((kind for kind in ('transport_error', 'server_error', 'denied', 'invalid_response', 'unsupported_endpoint') if kind in failures), 'invalid_response')
                self._status('offline', reason=reason)
            if self.refresh_again:
                self.refresh_again = False
                self.dirty.start()

        self._get('/api/home', lambda ok, body, status: receive('home', ok, body, status))
        self._get('/api/state', lambda ok, body, status: receive('state', ok, body, status))

    @Slot(bool)
    def watchOperations(self, enabled):
        """Optional endpoints are queried only while their screen is visible."""
        if self.operations_watched == enabled:
            return
        self.operations_watched = enabled
        self.operations_epoch += 1
        for reply in list(self.operations_replies):
            reply.abort()
        self.operations_replies.clear()
        if enabled:
            self._read_operations()

    def _read_operations(self):
        if not self.running or not self.operations_watched or self.operations_replies:
            return
        epoch = self.operations_epoch
        def request(name):
            def receive(ok, body, status):
                self.operations_replies.discard(reply)
                if epoch != self.operations_epoch or not self.operations_watched:
                    return
                value = None
                state = 'ready' if ok else 'unsupported' if status in (404, 405, 501) else 'denied' if status in (401, 403) else 'offline'
                if ok:
                    try:
                        value = json.loads(body)
                        if not isinstance(value, dict):
                            state = 'invalid'
                    except (ValueError, UnicodeDecodeError):
                        state = 'invalid'
                self.operationsReady.emit(json.dumps({'name': name, 'status': state, 'data': value,
                                                      'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))
            reply = self._get('/api/search/' + name, receive, limit=256 * 1024)
            self.operations_replies.add(reply)
        request('aux')
        request('policy')

    @Slot(bool)
    def watchModels(self, enabled):
        """The library and chain share one optional device snapshot."""
        if self.models_watched == enabled:
            return
        self.models_watched = enabled
        self.models_epoch += 1
        if self.models_reply is not None:
            self.models_reply.abort()
            self.models_reply = None
        if enabled:
            self._read_models()

    def _read_models(self):
        if not self.running or not self.models_watched or self.models_reply is not None:
            return
        epoch = self.models_epoch

        def receive(ok, body, status):
            if epoch != self.models_epoch or not self.models_watched:
                return
            self.models_reply = None
            value = None
            state = ('ready' if ok else 'unsupported' if status in (404, 405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict):
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            self.modelsReady.emit(json.dumps({'status': state, 'data': value,
                                              'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

        self.models_reply = self._get('/api/device', receive, limit=2 * 1024 * 1024)

    @Slot(bool)
    def watchLayers(self, enabled):
        """Optional graph evidence; cancelling a view only cancels GET requests."""
        if self.layers_watched == enabled:
            return
        self.layers_watched = enabled
        self.layers_epoch += 1
        for reply in list(self.layer_replies.values()):
            reply.abort()
        self.layer_replies.clear()
        if enabled:
            self._read_layers()

    @Slot(str)
    def inspectLayer(self, card_id):
        if (len(card_id) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in card_id)
                or any(part in ('.', '..') for part in card_id.split('/'))):
            card_id = ''
        if self.layer_card == card_id:
            return
        self.layer_card = card_id
        # Remove before abort: a synchronous aborted callback must not own the next request.
        reply = self.layer_replies.pop('io', None)
        if reply is not None:
            reply.abort()
        if card_id:
            self._read_layer_io()

    def _layer_get(self, name, path, done, card_id=''):
        if not self.running or not self.layers_watched or name in self.layer_replies:
            return
        epoch = self.layers_epoch
        def receive(ok, body, status):
            if epoch != self.layers_epoch or not self.layers_watched or (name == 'io' and card_id != self.layer_card):
                return
            self.layer_replies.pop(name, None)
            state = ('ready' if ok else 'unsupported' if status in (404, 405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            value = None
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict):
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            done(state, value if state == 'ready' else None)
        self.layer_replies[name] = self._get(path, receive, limit=2 * 1024 * 1024)

    def _layer_emit(self, name, state, value, card_id=''):
        self.layerEvidenceReady.emit(json.dumps({'name': name, 'status': state, 'data': value,
            'cardId': card_id, 'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

    def _read_layers(self):
        if not self.running or not self.layers_watched:
            return
        self._layer_get('runtime', '/api/monitor', lambda s, v: self._layer_emit('runtime', s, {'runtime': v.get('runtime')} if s == 'ready' else None))
        self._layer_get('llm', '/api/llm/capabilities', lambda s, v: self._layer_emit('llm', s, v))
        if 'run' not in self.layer_replies:
            def listed(state, value):
                if state != 'ready':
                    self._layer_emit('run', state, None)
                    return
                if 'current' not in value or not isinstance(value.get('runs'), list):
                    self._layer_emit('run', 'invalid', None)
                    return
                current = value.get('current')
                if current is None:
                    self._layer_emit('run', 'empty', None)
                elif isinstance(current, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', current):
                    def detail(s, v):
                        if s == 'ready' and v.get('run_id') != current:
                            s, v = 'invalid', None
                        self._layer_emit('run', s, v)
                    self._layer_get('run', '/api/runs/' + current, detail)
                else:
                    self._layer_emit('run', 'invalid', None)
            self._layer_get('runs', '/api/runs', listed)
        self._read_layer_io()

    def _read_layer_io(self):
        cid = self.layer_card
        if cid:
            def detail(state, value):
                if state == 'ready' and value.get('card_id') != cid:
                    state, value = 'invalid', None
                self._layer_emit('io', state, value, cid)
            self._layer_get('io', '/api/models/io?card_id=' + quote(cid, safe=''), detail, cid)

    @Slot(str)
    def watchPromotion(self, card_id):
        """Read only the inspected card; empty ID closes the review subscription."""
        if (len(card_id) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in card_id)
                or any(part in ('.', '..') for part in card_id.split('/'))):
            card_id = ''
        if self.promotion_card == card_id:
            return
        self.promotion_card = card_id
        self.promotion_epoch += 1
        if self.promotion_reply is not None:
            self.promotion_reply.abort()
            self.promotion_reply = None
        if card_id:
            self._read_promotion()

    def _read_promotion(self):
        if not self.running or not self.promotion_card or self.promotion_reply is not None:
            return
        epoch, card_id = self.promotion_epoch, self.promotion_card

        def receive(ok, body, status):
            if not self.running or epoch != self.promotion_epoch or card_id != self.promotion_card:
                return
            self.promotion_reply = None
            value = None
            # 404 can mean an old server OR a card removed since the library read.
            state = ('ready' if ok else 'unavailable' if status == 404
                     else 'unsupported' if status in (405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict) or value.get('card_id') != card_id:
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            self.promotionReady.emit(json.dumps({'cardId': card_id, 'status': state,
                'data': value if state == 'ready' else None,
                'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

        self.promotion_reply = self._get('/api/promotion/' + quote(card_id, safe=''), receive, limit=2 * 1024 * 1024)

    @Slot(bool)
    def watchTasks(self, enabled):
        """Common tasks are optional and only watched on the task screen."""
        if self.tasks_watched == enabled:
            return
        self.tasks_watched = enabled
        self.tasks_epoch += 1
        if self.tasks_reply is not None:
            self.tasks_reply.abort()
            self.tasks_reply = None
        if enabled:
            self._read_tasks()

    def _read_tasks(self):
        if not self.running or not self.tasks_watched or self.tasks_reply is not None:
            return
        epoch = self.tasks_epoch

        def receive(ok, body, status):
            if epoch != self.tasks_epoch or not self.tasks_watched:
                return
            self.tasks_reply = None
            value = None
            state = ('ready' if ok else 'unsupported' if status in (404, 405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict):
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            self.tasksReady.emit(json.dumps({'status': state, 'data': value,
                                             'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

        self.tasks_reply = self._get('/api/tasks', receive, limit=2 * 1024 * 1024)

    @Slot(bool)
    def watchDomains(self, enabled):
        if self.domains_watched == enabled:
            return
        self.domains_watched = enabled
        self.domains_epoch += 1
        if self.domains_reply is not None:
            self.domains_reply.abort()
            self.domains_reply = None
        if enabled:
            self._read_domains()

    def _read_domains(self):
        if not self.running or not self.domains_watched or self.domains_reply is not None:
            return
        epoch = self.domains_epoch

        def receive(ok, body, status):
            if epoch != self.domains_epoch or not self.domains_watched:
                return
            self.domains_reply = None
            value = None
            state = ('ready' if ok else 'unsupported' if status in (404, 405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict):
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            self.domainsReady.emit(json.dumps({'status': state, 'data': value,
                                               'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

        self.domains_reply = self._get('/api/domains', receive, limit=2 * 1024 * 1024)

    @Slot(bool)
    def watchConfig(self, enabled):
        if self.config_watched == enabled:
            return
        self.config_watched = enabled
        self.config_epoch += 1
        if self.config_reply is not None:
            self.config_reply.abort()
            self.config_reply = None
        if enabled:
            self._read_config()

    def _read_config(self):
        if not self.running or not self.config_watched or self.config_reply is not None:
            return
        epoch = self.config_epoch
        device_status = 'unavailable'

        def receive(ok, body, status):
            if epoch != self.config_epoch or not self.config_watched:
                return
            self.config_reply = None
            value = None
            state = ('ready' if ok else 'unsupported' if status in (404, 405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict):
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            self.configReady.emit(json.dumps({'status': state, 'data': value, 'deviceStatus': device_status,
                                               'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

        def device_received(ok, body, status):
            nonlocal device_status
            if epoch != self.config_epoch or not self.config_watched:
                return
            try:
                value = json.loads(body) if ok else None
                if isinstance(value, dict) and 'remote_error' in value and value['remote_error'] is None:
                    device_status = 'ready'
            except (ValueError, UnicodeDecodeError):
                pass
            # /config reads DEV without refreshing it or exposing DEV.error. Keep this
            # sequence and pass health separately; never merge two response revisions.
            self.config_reply = self._get('/api/device/config', receive, limit=2 * 1024 * 1024)

        self.config_reply = self._get('/api/device', device_received, limit=2 * 1024 * 1024)

    @Slot(bool)
    def watchHealth(self, enabled):
        if self.health_watched == enabled:
            return
        self.health_watched = enabled
        self.health_epoch += 1
        if self.health_reply is not None:
            self.health_reply.abort()
            self.health_reply = None
        if enabled:
            self.refreshHealth()

    @Slot()
    def refreshHealth(self):
        if not self.running or not self.health_watched or self.health_reply is not None:
            return
        epoch = self.health_epoch

        def receive(ok, body, status):
            if not self.running or epoch != self.health_epoch or not self.health_watched:
                return
            self.health_reply = None
            value = None
            state = ('ready' if ok else 'unsupported' if status in (404, 405, 501)
                     else 'denied' if status in (401, 403) else 'offline')
            if ok:
                try:
                    value = json.loads(body)
                    if not isinstance(value, dict) or value.get('service') != 'efantas-ops-web' or value.get('ok') is not True:
                        state = 'invalid'
                except (ValueError, UnicodeDecodeError):
                    state = 'invalid'
            self.healthReady.emit(json.dumps({'status': state, 'data': value if state == 'ready' else None,
                                              'receivedAt': datetime.now(timezone.utc).isoformat()}, ensure_ascii=False))

        self.health_reply = self._get('/api/health', receive, limit=256 * 1024)

    def _connect_stream(self):
        if not self.running or self.stream_reply is not None:
            return
        self.stream_status = 'connecting'
        self._status()
        reply = self._get('/api/stream', stream=True)
        self.stream_reply = reply
        self.stream_buffer = b''

        def read():
            if not self.running:
                return
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if status != 200:
                reply.abort()
                return
            content_type = bytes(reply.rawHeader('Content-Type')).lower()
            if not content_type.startswith(b'text/event-stream'):
                reply.abort()
                return
            if self.stream_status != 'connected':
                self.stream_status = 'connected'
                self.retry_ms = 1000
                self._status()
                self.refresh()  # Recover anything missed between the snapshot and SSE subscription.
            self.stream_buffer += bytes(reply.readAll())
            if len(self.stream_buffer) > 1024 * 1024:
                reply.abort()
                return
            # The current server emits LF-delimited data lines and comment keepalives.
            self.stream_buffer = self.stream_buffer.replace(b'\r\n', b'\n')
            while b'\n\n' in self.stream_buffer:
                block, self.stream_buffer = self.stream_buffer.split(b'\n\n', 1)
                data = b'\n'.join(line[5:].lstrip(b' ') for line in block.split(b'\n') if line.startswith(b'data:'))
                if not data:
                    continue
                try:
                    event = json.loads(data)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(event, dict) and event.get('kind') in ('state', 'event', 'report', 'device', 'monitor', 'job', 'offline', 'calibration', 'summary'):
                    if not self.dirty.isActive():
                        self.dirty.start()

        def ended():
            self.stream_reply = None
            if self.running:
                self.stream_status = 'retrying'
                self._status()
                self.retry.start(self.retry_ms)
                self.retry_ms = min(15000, self.retry_ms * 2)
                self.refresh()

        reply.readyRead.connect(read)
        reply.finished.connect(ended)

    @Slot(str)
    def readThumbnail(self, event_id):
        if not self.running or event_id not in self.allowed_thumbnails or event_id in self.thumb_pending:
            return
        self.thumb_pending.add(event_id)
        revision = self._face_blur_revision

        def done(ok, body, status, headers):
            if revision != self._face_blur_revision:
                return
            self.thumb_pending.discard(event_id)
            self._thumbnail_replies.pop(event_id, None)
            # Do not pass an arbitrary URL or HTML/SVG response into the local renderer.
            info, image = thumbnail_image(body, status, headers) if ok or status == 409 else ({'state': 'missing'}, '')
            self.thumbnailReady.emit(event_id, image)
            self.thumbnailStatusReady.emit(event_id, json.dumps(info))

        self._thumbnail_replies[event_id] = self._get(f'/api/events/{event_id}/thumb.jpg', done, limit=3 * 1024 * 1024, image_headers=True)

    @Slot()
    def invalidateFaceBlurImages(self):
        self._face_blur_revision += 1
        replies = list(self._thumbnail_replies.values())
        self._thumbnail_replies.clear(); self.thumb_pending.clear()
        for reply in replies:
            reply.abort()
        self.thumbnailCacheInvalidated.emit()

    @Slot()
    def stop(self):
        self.running = False
        self._face_blur_revision += 1
        self._thumbnail_replies.clear()
        self.layers_watched = False
        self.layers_epoch += 1
        self.layer_card = ''
        self.layer_replies.clear()
        self.operations_watched = False
        self.operations_epoch += 1
        self.models_watched = False
        self.models_epoch += 1
        self.tasks_watched = False
        self.tasks_epoch += 1
        self.domains_watched = False
        self.domains_epoch += 1
        self.config_watched = False
        self.config_epoch += 1
        self.health_watched = False
        self.health_epoch += 1
        self.promotion_card = ''
        self.promotion_epoch += 1
        for timer in (self.poll, self.dirty, self.retry):
            timer.stop()
        for reply in list(self.pending):
            reply.abort()
        self.batch = None
        self.operations_replies.clear()
        self.models_reply = None
        self.tasks_reply = None
        self.thumb_pending.clear()
        self.domains_reply = None
        self.config_reply = None
        self.health_reply = None
        self.promotion_reply = None
        self.refresh_again = False
