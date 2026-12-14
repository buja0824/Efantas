"""Read-only, bounded latest-frame transport for the visible desktop monitor."""
from __future__ import annotations

import base64
import hashlib
import json
import math
from urllib.parse import quote

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImageReader
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
_locale_spec = spec_from_file_location('efantas_monitor_api_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def camera_map(value):
    """Only advertised cameras with usable frame observations are addressable."""
    if not isinstance(value, dict) or not isinstance(value.get('cams'), dict):
        raise ValueError('invalid monitor snapshot')
    result = {}
    for key, item in value['cams'].items():
        if not isinstance(key, str) or not key or len(key) > 200 or not isinstance(item, dict):
            continue
        age = item.get('frame_age')
        age = float(age) if type(age) in (float, int) and math.isfinite(age) and age >= 0 else None
        result[key] = {'frame_age': age, 'pipeline': item.get('pipeline') if isinstance(item.get('pipeline'), dict) else {}}
    return result


def jpeg_url(body):
    if not body.startswith(b'\xff\xd8'):
        return None
    buffer = QBuffer()
    buffer.setData(QByteArray(body))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, b'jpeg')
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 16_000_000 or reader.read().isNull():
        return None
    return 'data:image/jpeg;base64,' + base64.b64encode(body).decode('ascii')


class MonitorClient(QObject):
    snapshotReady = Signal(str)
    frameReady = Signal(str, str)

    def __init__(self, read_api, parent=None):
        super().__init__(parent)
        self.origin = read_api.origin  # Already validated by ReadApiClient.
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.visible = False
        self.closed = False
        self.epoch = 0
        self.camera = ''
        self.cameras = {}
        self.pending = {}
        self.digest = None
        self.requests = []
        self.poll = QTimer(self)
        self.poll.setInterval(1000)
        self.poll.timeout.connect(self._snapshot)
        self.frames = QTimer(self)
        self.frames.setInterval(100)
        self.frames.timeout.connect(self._frame)

    def _cancel(self, kind):
        reply = self.pending.pop(kind, None)
        if reply is not None:
            reply.abort()

    def _get(self, kind, path, callback, limit):
        if self.closed or not self.visible or kind in self.pending:
            return
        epoch = self.epoch
        request = QNetworkRequest(QUrl(self.origin + path))
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setTransferTimeout(3000)
        reply = self.network.get(request)
        reply.setReadBufferSize(limit + 1)
        self.pending[kind] = reply
        self.requests = (self.requests + [('GET', path)])[-500:]
        body = bytearray()

        def consume():
            if reply.isOpen():
                body.extend(bytes(reply.readAll()))
            if len(body) > limit:
                reply.abort()

        def done():
            current = self.pending.get(kind) is reply
            if current:
                self.pending.pop(kind)
            consume()
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            ok = status == 200 and reply.error() == QNetworkReply.NetworkError.NoError and len(body) <= limit
            if current and self.visible and epoch == self.epoch:
                callback(ok, bytes(body))
            reply.deleteLater()

        reply.readyRead.connect(consume)
        reply.finished.connect(done)

    @Slot(bool)
    def watch(self, visible):
        if self.closed and visible:
            return
        if self.visible == visible:
            return
        self.visible = visible
        self.epoch += 1
        self.cameras = {}
        self.digest = None
        for kind in list(self.pending):
            self._cancel(kind)
        if visible:
            self.poll.start()
            self.frames.start()
            self._snapshot()
        else:
            self.poll.stop()
            self.frames.stop()

    @Slot(str)
    def selectCamera(self, camera):
        # The server falls back to another feed for an unknown ID; never request it.
        if camera not in self.cameras or camera == self.camera:
            return
        self._cancel('frame')
        self.camera = camera
        self.digest = None
        self._frame()

    def _snapshot(self):
        def receive(ok, body):
            try:
                value = json.loads(body) if ok else None
                self.cameras = camera_map(value)
            except (ValueError, UnicodeDecodeError):
                self.cameras = {}
                self._cancel('frame')
                self.digest = None
                self.snapshotReady.emit(json.dumps({'status': 'unavailable', 'cams': {}}))
                return
            if self.camera not in self.cameras:
                self._cancel('frame')
                self.camera = next(iter(self.cameras), '')
                self.digest = None
            if self.cameras.get(self.camera, {}).get('frame_age') is None:
                self._cancel('frame')
                self.digest = None
            self.snapshotReady.emit(json.dumps({'status': 'ready', 'cams': self.cameras, 'camera': self.camera,
                'search': value.get('search') if isinstance(value.get('search'), dict) else None}, ensure_ascii=False))
            self._frame()
        self._get('snapshot', '/api/monitor', receive, 2 * 1024 * 1024)

    def _frame(self):
        camera = self.camera
        age = self.cameras.get(camera, {}).get('frame_age')
        if age is None:
            return
        # A stopped feed needs at most one image, not ten identical downloads/sec.
        if age > 5 and self.digest is not None:
            return

        def receive(ok, body):
            if camera != self.camera:
                return
            digest = hashlib.sha256(body).digest() if ok else None
            if digest is not None and digest == self.digest:
                return
            url = jpeg_url(body) if ok else None
            self.digest = digest if url else None
            self.frameReady.emit(camera, url or '')
        self._get('frame', '/api/monitor/frame.jpg?cam=' + quote(camera, safe=''), receive, 8 * 1024 * 1024)

    def close(self):
        self.closed = True
        self.watch(False)
