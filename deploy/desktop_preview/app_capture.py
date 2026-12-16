"""App-owned camera/screen preview and bounded JPEG session transport.

Qt captures on its GUI thread. A single worker scales/encodes one image, and a
single asynchronous request sends it. Frames and ingest tokens never go to disk.
Selecting a source starts a local preview only; PhotoTasks owns server commands.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import sys
from time import monotonic

from PySide6.QtCore import (QByteArray, QBuffer, QCameraPermission, QIODevice,
                           QObject, QRunnable, QRect, QThreadPool, QTimer, QUrl,
                           Qt, Signal, Slot)
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtMultimedia import (QCamera, QMediaCaptureSession, QMediaDevices,
                                 QScreenCapture, QVideoSink, QWindowCapture)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')
ACTIVE = ('starting', 'active', 'stalled')
MAX_BYTES = 4 * 1024 * 1024
# The renderer accepts a preview data URL up to 1 MiB; a detailed preview stays well inside it.
PREVIEW = (720, 480)
PREVIEW_DETAIL = (1920, 1080)
PREVIEW_BYTES = 600 * 1024
V4L2_ROOT = '/sys/class/video4linux'
NODE = re.compile(r'/dev/video[0-9]{1,4}\Z')


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_app_capture_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def checked_region(value):
    if value is None:
        return None
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in value)):
        raise ValueError(_copy('p2.native.shell.app_capture.choose_the_preview_region_again_20a263', 'Choose the preview region again.'))
    x, y, w, h = value
    if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0
            and x + w <= 1.000001 and y + h <= 1.000001):
        raise ValueError(_copy('p2.native.shell.app_capture.choose_a_region_within_the_preview_4e4abb', 'Choose a region within the preview.'))
    return tuple(float(v) for v in value)


def crop_frame(image, region):
    region = checked_region(region)
    if region is None:
        return image
    x, y, w, h = region
    left, top = round(x * image.width()), round(y * image.height())
    right, bottom = round((x + w) * image.width()), round((y + h) * image.height())
    if right - left < 64 or bottom - top < 64:
        raise ValueError(_copy('p2.native.shell.app_capture.the_selected_region_must_be_at_least_64_pixels_wide_and_hi_f9d867', 'The selected region must be at least 64 pixels wide and high.'))
    return image.copy(QRect(left, top, right - left, bottom - top))


def encode_frame(image, region=None, *, max_side=1920, max_bytes=MAX_BYTES, preview=PREVIEW):
    """Return a bounded JPEG plus a full-source thumbnail for inline cropping.

    preview is the thumbnail's box: PREVIEW_DETAIL while a region is being chosen (the renderer
    magnifies it), never larger than the source and never over PREVIEW_BYTES."""
    if image.isNull() or min(image.width(), image.height()) < 64:
        raise ValueError(_copy('p2.native.shell.app_capture.no_readable_frame_was_received_from_the_camera_or_screen_8386c9', 'No readable frame was received from the camera or screen.'))
    frame = crop_frame(image, region)
    if max(frame.width(), frame.height()) > max_side:
        frame = frame.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    if min(frame.width(), frame.height()) < 64:
        raise ValueError(_copy('p2.native.shell.app_capture.the_selected_region_is_too_small_choose_a_larger_region_168e0f', 'The selected region is too small. Choose a larger region.'))
    def jpeg(img, quality):
        array = QByteArray(); buf = QBuffer(array); buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not img.save(buf, 'JPEG', quality):
            raise ValueError(_copy('p2.native.shell.app_capture.could_not_convert_the_captured_scene_to_a_transferable_ima_634821', 'Could not convert the captured scene to a transferable image.'))
        return bytes(array)
    output = jpeg(frame, 78)
    if len(output) > max_bytes:
        output = jpeg(frame, 55)
    if len(output) > max_bytes:
        raise ValueError(_copy('p2.native.shell.app_capture.the_captured_image_is_too_large_choose_a_smaller_region_7fe273', 'The captured image is too large. Choose a smaller region.'))
    def thumbnail(width, height):
        return jpeg(image.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation), 65)
    small = None
    if tuple(preview) != PREVIEW and (image.width() > PREVIEW[0] or image.height() > PREVIEW[1]):
        small = thumbnail(min(preview[0], image.width()), min(preview[1], image.height()))
        if len(small) > PREVIEW_BYTES:
            small = None
    if small is None:
        small = thumbnail(*PREVIEW)
    return output, small, frame.width(), frame.height(), image.width(), image.height()


def video_nodes(root=V4L2_ROOT, *, platform=None):
    """The V4L2 device nodes the kernel lists now, {'/dev/video0': True, ...}, or None when unknown: off Linux,
    or when sysfs itself cannot be read (a sandbox or container may hide it while the camera still opens). The class
    folder is missing until a V4L2 driver loads, which means no nodes yet ({}), so plugging in is still noticed.

    The value is True for a device's first node (index 0); a UVC camera adds a metadata node with
    index 1. Read from sysfs: no device is opened. Qt's camera list on Linux follows a watch on /dev
    that can fail to start (for example when the user's inotify watches are used up); this list
    lets the app notice a camera being plugged in or out without it."""
    if not (platform or sys.platform).startswith('linux'):
        return None
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return {} if os.path.isdir(os.path.dirname(os.path.normpath(root))) else None
    except OSError:
        return None  # Unknown: hide nothing rather than every camera Qt lists.
    nodes = {}
    for name in names:
        if not NODE.fullmatch('/dev/' + name):
            continue
        try:
            with open(os.path.join(root, name, 'index'), encoding='ascii') as handle:
                first = handle.read(16).strip() in ('', '0')
        except (OSError, ValueError):
            first = True
        nodes['/dev/' + name] = first
    return nodes


def camera_list_check(listed, nodes, baseline=frozenset(), *, readable=None):
    """Compare Qt's camera paths with the kernel's nodes: (paths to hide, issue code or None).

    A listed /dev/videoN whose node is gone is hidden. 'permission': no camera is left and a first
    node cannot be read. 'restart': a first node Qt does not list appeared after startup (baseline
    holds the ones Qt already left out then, such as codec nodes), so Qt missed the change."""
    if nodes is None:
        return frozenset(), None
    paths = {path for path in listed if NODE.fullmatch(path)}
    gone = frozenset(path for path in paths if path not in nodes)
    first = {path for path, primary in nodes.items() if primary}
    readable = readable or (lambda path: os.access(path, os.R_OK))
    if not [path for path in listed if path not in gone] and any(not readable(path) for path in sorted(first)):
        return gone, 'permission'
    if first - paths - set(baseline):
        return gone, 'restart'
    return gone, None


def checked_ingest(data, session_id, expected_server):
    """Accept only the exact same-origin session route and fixed token header."""
    if not isinstance(data, dict):
        raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_the_capture_transfer_response_format_b2c263', 'Could not verify the capture transfer response format.'))
    session, ingest = data.get('session'), data.get('ingest')
    if (not isinstance(session, dict) or not isinstance(session_id, str) or not ID.fullmatch(session_id)
            or session.get('session_id') != session_id
            or session.get('server_instance_id') not in (None, expected_server)
            or session.get('state') not in ACTIVE or not isinstance(ingest, dict)
            or ingest.get('method') != 'POST'
            or ingest.get('path') != '/api/v1/sessions/' + session_id + '/frames'
            or ingest.get('content_type') != 'image/jpeg'
            or ingest.get('token_header') != 'X-Efantas-Session-Token'
            or not isinstance(ingest.get('token'), str)
            or not 16 <= len(ingest['token']) <= 512
            or any(ord(c) < 33 or ord(c) > 126 for c in ingest['token'])):
        raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_the_server_s_capture_transfer_information_5c3b31', "Could not verify the server's capture transfer information. No frames were sent."))
    limits = {'max_bytes': (65536, MAX_BYTES), 'max_side': (64, 1920), 'max_fps': (1, 10)}
    for key, (low, high) in limits.items():
        value = ingest.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_the_capture_limits_advertised_by_the_serv_ef4d24', 'Could not verify the capture limits advertised by the server.'))
        if key != 'max_fps' and type(value) is not int:
            raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_the_capture_image_size_limit_aeaf71', 'Could not verify the capture image size limit.'))
    return dict(ingest)


class _WorkerSignals(QObject):
    done = Signal(int, object, str)


class _Relay(QObject):
    """Passes a signal from an object that outlives the window (the application) to a handler of its parent. The handler
    stays out of the parent's meta-object, which the page can call (a page call with a non-screen argument crashed the app),
    and Qt cuts the connection when this child goes with its parent."""

    def __init__(self, parent, target):
        super().__init__(parent)
        self._target = target

    def relay(self, *args):
        self._target(*args)


class _Encode(QRunnable):
    def __init__(self, generation, image, region, limits, signals):
        super().__init__()
        self.generation, self.image, self.region = generation, image, region
        self.limits, self.signals = limits, signals

    def run(self):
        try:
            result = encode_frame(self.image, self.region, **self.limits)
            error = ''
        except (ValueError, RuntimeError) as exc:
            result, error = None, str(exc)
        self.signals.done.emit(self.generation, result, error)


class AppCapture(QObject):
    stateChanged = Signal(str)

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.devices = QMediaDevices(self)
        self.devices.videoInputsChanged.connect(self.refreshSources)
        app = QGuiApplication.instance()
        app.screenAdded.connect(self.refreshSources)
        self._screen_relay = _Relay(self, self._screen_removed); app.screenRemoved.connect(self._screen_relay.relay)
        self.pool = QThreadPool(self); self.pool.setMaxThreadCount(1)
        # Internal signals reach their handlers through lambdas, never as methods of this object: the page can call every method of a
        # published object's meta-object, and a bound method wired to a signal becomes one (a page call to _received with a non-frame
        # argument crashed the app). A lambda wired here still runs in this thread when a worker emits. The senders are children.
        self.signals = _WorkerSignals(self); self.signals.done.connect(lambda generation, result, error: self._encoded(generation, result, error))
        self.timer = QTimer(self); self.timer.setInterval(500); self.timer.timeout.connect(lambda: self._sample())
        self.state = {'status': 'idle', 'message': _copy('p2.native.shell.app_capture.choose_this_pc_s_camera_or_screen_6cd4f1', "Choose this PC's camera or screen."),
                      'sources': [], 'selection': None, 'revision': 0, 'region': None,
                      'preview': None, 'preview_size': None, 'frames_sent': 0, 'frames_skipped': 0, 'last_seq': None,
                      'session_id': None, 'recoverable': False, 'error': None,
                      'camera_issue': None, 'preview_detail': False,
                      'permission_note': _copy('p2.native.shell.app_capture.the_system_may_request_camera_or_screen_sharing_permission_a1f92c', 'The system may request camera or screen sharing permission.')}
        self._objects = {}; self._source = None; self._capture_session = None
        self._sink = None; self._latest = QImage(); self._sampled_screen = None
        self._worker_busy = False; self._worker_generation = None; self._generation = 0
        self._binding = None; self._ingest = None; self._reply = None; self._pending = None
        self._closed = False; self._last_frame = 0; self._last_preview = 0; self._failures = 0
        self._opened_at = monotonic(); self._last_source_at = 0
        self._preview_detail = False
        # Qt's camera list on Linux depends on a /dev watch that can fail to start. A cheap sysfs
        # listing every two seconds notices plugging in or out; Qt's list is then read again.
        self._video_nodes = video_nodes
        self._node_readable = lambda path: os.access(path, os.R_OK)
        self._camera_baseline = None
        self._camera_nodes = self._video_nodes()
        self._device_poll = QTimer(self); self._device_poll.setInterval(2000)
        self._device_poll.timeout.connect(self._poll_devices)
        # udev sets a new node's permissions just after it appears; Qt's list is read once that settles.
        self._device_settle = QTimer(self); self._device_settle.setSingleShot(True); self._device_settle.setInterval(2000)
        self._device_settle.timeout.connect(self.refreshSources)
        self.refreshSources()
        if self._camera_nodes is not None:
            self._device_poll.start()

    @property
    def active(self):
        return bool(self._source or self._sampled_screen or self._binding or self._pending)

    @Slot(result=str)
    def getState(self):
        # No token, command body, camera id, window title, or JPEG leaves this in a file.
        return json.dumps(self.state, ensure_ascii=False)

    def _emit(self):
        if not self._closed:
            self.stateChanged.emit(self.getState())

    def _error(self, code, message):
        self.state.update(error={'code': code, 'message': message}, message=message)
        self._emit()

    @Slot()
    def refreshSources(self):
        if self._closed:
            return
        objects, rows = {}, []
        try:
            cameras, failed = list(self.devices.videoInputs())[:32], False
        except (RuntimeError, TypeError, AttributeError):
            cameras, failed = [], True
        ids = [bytes(camera.id()) for camera in cameras]
        paths = [raw.decode('utf-8', 'replace') for raw in ids]
        nodes = self._video_nodes()
        if self._camera_baseline is None and nodes is not None and not failed:
            self._camera_baseline = frozenset(path for path, first in nodes.items() if first) - set(paths)
        gone, issue = camera_list_check(paths, nodes, self._camera_baseline or frozenset(), readable=self._node_readable)
        for index, camera in enumerate(cameras):
            if paths[index] in gone:
                continue  # Unplugged, though Qt's list (without its /dev watch) still has it.
            key = 'camera:' + hashlib.sha256(ids[index]).hexdigest()[:24]
            objects[key] = camera
            rows.append({'id': key, 'kind': 'camera', 'label': camera.description()[:80] or _copy('p2.native.shell.app_capture.camera_value0_b19f60', 'Camera {value0}', {'value0': index + 1})})
        for index, screen in enumerate(QGuiApplication.screens()[:16]):
            key = 'screen:' + str(index)
            objects[key] = screen
            size = screen.size()
            rows.append({'id': key, 'kind': 'screen', 'mode': 'full',
                         'label': (screen.name() or _copy('p2.native.shell.app_capture.screen_value0_94953f', 'Screen {value0}', {'value0': index + 1}))[:80],
                         'width': size.width(), 'height': size.height()})
        # Qt's native window handle stays in the process, not in commands or receipts.
        try:
            windows = QWindowCapture.capturableWindows()[:64]
        except (AttributeError, RuntimeError):
            windows = []
        for index, window in enumerate(windows):
            # QCapturableWindow intentionally has no public native window id.
            # This list-local handle is never persisted or sent to the server.
            key = 'window:' + str(index)
            objects[key] = window
            rows.append({'id': key, 'kind': 'screen', 'mode': 'window',
                         'label': window.description()[:80] or _copy('p2.native.shell.app_capture.window_value0_164111', 'Window {value0}', {'value0': index + 1})})
        self._objects = objects; self.state['sources'] = rows
        self.state['camera_issue'] = 'failed' if failed else issue
        selected = self.state.get('selection')
        matching = next((r for r in rows if selected and r['id'] == selected['id']), None)
        if selected and (selected['id'] not in objects or matching.get('label') != selected.get('label')):
            self.halt(_copy('p2.native.shell.app_capture.the_selected_device_was_disconnected_choose_another_device_a04951', 'The selected device was disconnected. Choose another device.'))
            self.state.update(selection=None, preview=None, region=None, revision=self.state['revision'] + 1)
        self._emit()

    @Slot()
    def _poll_devices(self):
        if self._closed:
            return
        nodes = self._video_nodes()
        if nodes != self._camera_nodes:
            self._camera_nodes = nodes
            self._device_settle.start()

    @Slot(bool)
    def setPreviewDetail(self, on):
        # While a region is chosen the renderer magnifies the preview; a larger thumbnail keeps it legible.
        on = bool(on) and not self._closed
        if on != self._preview_detail:
            self._preview_detail = on; self.state['preview_detail'] = on
            self._emit()

    def _screen_removed(self, screen):
        if screen is self._sampled_screen:
            self.halt(_copy('p2.native.shell.app_capture.the_selected_display_was_disconnected_d32217', 'The selected display was disconnected.'))
        self.refreshSources()

    @Slot(str)
    def selectSource(self, key):
        if self._closed or self._binding or self._pending:
            self._error('capture_active', _copy('p2.native.shell.app_capture.turn_capture_off_before_choosing_another_device_515bd8', 'Turn capture off before choosing another device.'))
            return
        row = next((r for r in self.state['sources'] if r['id'] == key), None)
        obj = self._objects.get(key)
        if not row or obj is None:
            self._error('source_missing', _copy('p2.native.shell.app_capture.choose_a_camera_or_screen_from_the_current_device_list_fedf8b', 'Choose a camera or screen from the current device list.'))
            return
        self.halt(_copy('p2.native.shell.app_capture.previewing_the_selected_scene_in_this_app_nothing_is_sent_90f4f9', 'Previewing the selected scene in this app. Nothing is sent to the server yet.'))
        self.state.update(selection=dict(row), region=None, preview=None, preview_size=None,
                          revision=self.state['revision'] + 1, status='preview', error=None)
        generation = self._generation
        if row['kind'] == 'camera':
            app = QGuiApplication.instance()
            permission = QCameraPermission()
            if app.checkPermission(permission) == Qt.PermissionStatus.Denied:
                self._error('camera_permission', _copy('p2.native.shell.app_capture.allow_camera_access_for_this_app_in_system_settings_aa65d0', 'Allow camera access for this app in system settings.'))
                return
            if app.checkPermission(permission) == Qt.PermissionStatus.Undetermined:
                self.state.update(status='permission', message=_copy('p2.native.shell.app_capture.allow_camera_access_in_the_system_dialog_b3d5d6', 'Allow camera access in the system dialog.'))
                self._emit()
                def allowed(result):
                    if self._closed or generation != self._generation:
                        return
                    if result.status() == Qt.PermissionStatus.Granted:
                        self._open_source(row, obj)
                    else:
                        self._error('camera_permission', _copy('p2.native.shell.app_capture.camera_access_was_not_allowed_you_may_choose_another_input_352352', 'Camera access was not allowed. You may choose another input.'))
                app.requestPermission(permission, self, allowed)
                return
        self._open_source(row, obj)

    def _open_source(self, row, obj):
        if self._closed:
            return
        self.state['status'] = 'preview'
        self._opened_at = monotonic(); self._last_source_at = 0
        try:
            if row['kind'] == 'screen' and row.get('mode') == 'full' and QGuiApplication.platformName() == 'xcb':
                # X11 continuous capture merged monitors in the measured Qt backend.
                self._sampled_screen = obj
            else:
                self._capture_session = QMediaCaptureSession(self)
                self._sink = QVideoSink(self); self._sink.videoFrameChanged.connect(lambda frame: self._received(frame))
                self._capture_session.setVideoSink(self._sink)
                if row['kind'] == 'camera':
                    self._source = QCamera(obj, self)
                    formats = [f for f in obj.videoFormats() if 64 <= min(f.resolution().width(), f.resolution().height())
                               and f.resolution().width() <= 1280 and f.resolution().height() <= 720]
                    if formats:
                        fmt = max(formats, key=lambda f: f.resolution().width() * f.resolution().height())
                        self._source.setCameraFormat(fmt)
                    self._capture_session.setCamera(self._source)
                elif row.get('mode') == 'window':
                    self._source = QWindowCapture(self); self._source.setWindow(obj)
                    self._capture_session.setWindowCapture(self._source)
                else:
                    self._source = QScreenCapture(self); self._source.setScreen(obj)
                    self._capture_session.setScreenCapture(self._source)
                    if QGuiApplication.platformName().startswith('wayland'):
                        self.state['message'] = _copy('p2.native.shell.app_capture.choose_a_screen_in_the_system_sharing_dialog_nothing_is_se_45d157', 'Choose a screen in the system sharing dialog. Nothing is sent to the server yet.')
                self._source.errorOccurred.connect(lambda *_: self._source_error())
                self._source.start()
            self.timer.setInterval(500); self.timer.start(); self._sample()
            self._emit()
        except (RuntimeError, TypeError):
            self.halt(_copy('p2.native.shell.app_capture.could_not_open_the_selected_device_check_the_device_and_sy_90b76e', 'Could not open the selected device. Check the device and system permissions.'))
            self._error('capture_source_failed', _copy('p2.native.shell.app_capture.could_not_start_the_device_preview_808853', 'Could not start the device preview.'))

    def _source_error(self):
        self.halt(_copy('p2.native.shell.app_capture.camera_or_screen_input_was_disconnected_check_the_device_a_c00638', 'Camera or screen input was disconnected. Check the device and permissions, then select it again.'))
        self._error('capture_source_failed', _copy('p2.native.shell.app_capture.could_not_receive_camera_or_screen_input_ce8074', 'Could not receive camera or screen input.'))

    def _received(self, frame):
        if self._closed or not self.timer.isActive() or not frame.isValid():
            return
        now = monotonic()
        if now - self._last_frame < self.timer.interval() / 1000 or self._worker_busy or self._reply:
            return
        self._last_frame = now
        self._latest = frame.toImage()  # One latest image. No history or queued video frames.
        if not self._latest.isNull():
            self._last_source_at = now

    def _sample(self):
        if self._closed or self._worker_busy or self._reply:
            self.state['frames_skipped'] += 1
            return
        if self._binding and not self._binding_current():
            self.halt(_copy('p2.native.shell.app_capture.screen_transfer_stopped_because_the_server_connection_chan_318d3d', 'Screen transfer stopped because the server connection changed. Reconnect before turning capture on.'))
            return
        if self._sampled_screen is not None:
            image = self._sampled_screen.grabWindow(0).toImage()
            if not image.isNull():
                self._last_source_at = monotonic()
        else:
            image, self._latest = self._latest, QImage()
        if image.isNull():
            if monotonic() - (self._last_source_at or self._opened_at) > 8:
                self.halt(_copy('p2.native.shell.app_capture.capture_on_this_pc_was_turned_off_because_no_new_camera_or_9d36c7', 'Capture on this PC was turned off because no new camera or screen frames were received.'))
                self._error('capture_no_frames', _copy('p2.native.shell.app_capture.check_the_device_and_system_permissions_then_select_it_aga_1f4041', 'Check the device and system permissions, then select it again.'))
            return
        self._worker_busy = True; self._worker_generation = self._generation
        ingest = self._ingest or {}
        worker = _Encode(self._generation, image, self.state['region'] if self._binding else None,
                         {'max_side': ingest.get('max_side', 1920), 'max_bytes': ingest.get('max_bytes', MAX_BYTES),
                          'preview': PREVIEW_DETAIL if self._preview_detail and not self._binding else PREVIEW},
                         self.signals)
        self.pool.start(worker)

    def _encoded(self, generation, result, error):
        if generation == self._worker_generation:
            self._worker_busy = False; self._worker_generation = None
        if self._closed or generation != self._generation:
            return
        if error:
            self.halt(error); self._error('frame_invalid', error)
            return
        jpeg, thumbnail, width, height, source_w, source_h = result
        now = monotonic()
        if now - self._last_preview >= .45:
            self._last_preview = now
            self.state.update(preview='data:image/jpeg;base64,' + base64.b64encode(thumbnail).decode('ascii'),
                              preview_size={'width': source_w, 'height': source_h})
            self._emit()
        if self._binding and self._ingest:
            self._send(jpeg)

    @Slot(str)
    def setRegion(self, raw):
        if self._binding or self._pending:
            self._error('capture_active', _copy('p2.native.shell.app_capture.turn_transfer_off_before_changing_the_region_then_confirm_d353ff', 'Turn transfer off before changing the region, then confirm consent again.'))
            return
        try:
            region = checked_region(json.loads(raw))
            size = self.state.get('preview_size')
            if region and (not size or round(region[2] * size['width']) < 64 or round(region[3] * size['height']) < 64):
                raise ValueError(_copy('p2.native.shell.app_capture.choose_a_region_at_least_64_pixels_wide_and_high_5a20f1', 'Choose a region at least 64 pixels wide and high.'))
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._error('crop_invalid', str(exc)); return
        self.state.update(region=list(region) if region else None,
                          revision=self.state['revision'] + 1, error=None,
                          message=_copy('p2.native.shell.app_capture.the_selected_region_changed_review_it_again_before_sending_ef149a', 'The selected region changed. Review it again before sending.'))
        self._emit()

    def start_body(self, raw):
        value = json.loads(raw)
        selected = self.state.get('selection')
        if (not isinstance(value, dict) or set(value) != {'revision', 'fps', 'buffer_s', 'consent'}
                or value.get('consent') != {'capture': True} or type(value.get('revision')) is not int
                or value['revision'] != self.state['revision'] or not selected or not self.state['preview']
                or self.state['status'] != 'preview' or not (self._source or self._sampled_screen)):
            raise ValueError(_copy('p2.native.shell.app_capture.review_the_preview_on_this_pc_and_agree_to_screen_transfer_a7f504', 'Review the preview on this PC and agree to screen transfer.'))
        for key, low, high in (('fps', 1, 10), ('buffer_s', 2, 60)):
            if type(value[key]) not in (int, float) or not math.isfinite(value[key]) or not low <= value[key] <= high:
                raise ValueError(_copy('p2.native.shell.app_capture.check_the_capture_rate_and_recent_frame_retention_time_c5f6ed', 'Check the capture rate and recent frame retention time.'))
        source = {'from': 'app', 'label': selected['label'][:80]}
        if selected['kind'] == 'screen':
            source['mode'] = 'region' if self.state['region'] else selected.get('mode', 'full')
        return {'kind': selected['kind'], 'source': source, 'fps': value['fps'],
                'buffer_s': value['buffer_s'], 'consent': {'capture': True}}

    def remember_start(self, row):
        self._pending = {'row': row, 'generation': self._generation,
                         'revision': self.state['revision'], 'origin': self.owner.origin}
        self.state.update(status='starting', message=_copy('p2.native.shell.app_capture.requesting_a_capture_connection_from_the_server_no_screen_6eac68', 'Requesting a capture connection from the server. No screen content is sent yet.'),
                          recoverable=True, session_id=None, error=None)
        self._emit()

    def validate_start(self, data, row):
        pending = self._pending
        if (not pending or pending['row'] is not row or pending['generation'] != self._generation
                or pending['revision'] != self.state['revision'] or pending['origin'] != self.owner.origin
                or row['server_instance_id'] != self.owner.state['server_instance_id']
                or (data.get('session') or {}).get('kind') != row['body']['kind']):
            raise ValueError(_copy('p2.native.shell.app_capture.the_device_or_server_changed_while_capture_was_starting_no_22a56b', 'The device or server changed while capture was starting. No frames were sent.'))
        sid = (data.get('session') or {}).get('session_id')
        return checked_ingest(data, sid, row['server_instance_id'])

    def accept_start(self, data, row):
        ingest = self.validate_start(data, row)
        sid = data['session']['session_id']
        self._binding = (self.owner.origin, row['server_instance_id'], sid, self._generation)
        self._ingest = ingest; self._pending = None; self._failures = 0
        self.state.update(status='sending', session_id=sid, recoverable=False, frames_sent=0, frames_skipped=0, last_seq=None,
                          message=_copy('p2.native.shell.app_capture.sending_the_selected_scene_to_the_connected_analysis_serve_333679', 'Sending the selected scene to the connected analysis server.'), error=None)
        self.timer.setInterval(max(100, round(1000 / ingest['max_fps']))); self.timer.start()
        self._emit()

    def reject_start(self):
        self._pending = None
        self.state.update(status='preview' if self.timer.isActive() else 'idle', recoverable=False)
        self._emit()

    def recovery_row(self):
        pending = self._pending
        if (not pending or pending['generation'] != self._generation or pending['revision'] != self.state['revision']
                or pending['origin'] != self.owner.origin
                or pending['row']['server_instance_id'] != self.owner.state['server_instance_id']
                or not (self._source or self._sampled_screen)):
            raise ValueError(_copy('p2.native.shell.app_capture.transfer_can_be_recovered_only_with_the_device_opened_in_t_5a411a', 'Transfer can be recovered only with the device opened in this app and the same server connection. Close the session and start again.'))
        return pending['row']

    def _binding_current(self):
        return bool(self._binding and self._binding == (self.owner.origin, self.owner.state['server_instance_id'],
                    self.state['session_id'], self._generation) and self.owner._available()
                    and self.owner.state['connection'] == 'ready')

    def _send(self, jpeg):
        if self._reply or not self._binding_current():
            return
        binding = self._binding
        request = QNetworkRequest(QUrl(binding[0] + self._ingest['path']))
        request.setRawHeader(b'Accept-Language', _locale.language().encode('ascii'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setTransferTimeout(5000)
        request.setRawHeader(b'Content-Type', b'image/jpeg')
        request.setRawHeader(b'Accept', b'application/json')
        request.setRawHeader(b'X-Efantas-Session-Token', self._ingest['token'].encode('ascii'))
        reply = self.network.post(request, QByteArray(jpeg)); self._reply = reply
        chunks = bytearray()
        def consume():
            if reply.isOpen():
                chunks.extend(bytes(reply.readAll()))
            if len(chunks) > 32768:
                reply.abort()
        def finished():
            consume()
            if self._reply is reply:
                self._reply = None
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            success = reply.error() == QNetworkReply.NetworkError.NoError
            reply.deleteLater()
            if self._closed or binding != self._binding:
                return
            try:
                envelope = json.loads(chunks)
                if len(chunks) > 32768 or not isinstance(envelope, dict) or envelope.get('api_version') != 'efantas.api/v0':
                    raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_the_capture_transfer_response_000740', 'Could not verify the capture transfer response.'))
                if envelope.get('server_instance_id') != binding[1]:
                    self.halt(_copy('p2.native.shell.app_capture.capture_transfer_stopped_because_the_connected_server_chan_7a0ee8', 'Capture transfer stopped because the connected server changed.')); return
                if status in (400, 403, 404, 409, 413):
                    self.halt(_copy('p2.native.shell.app_capture.the_server_rejected_frame_transfer_turn_capture_off_and_ch_7ad77d', 'The server rejected frame transfer. Turn capture off and check the device and server status.'))
                    self._error('frame_rejected', _copy('p2.native.shell.app_capture.frame_transfer_stopped_check_the_server_session_status_ad5c90', 'Frame transfer stopped. Check the server session status.')); return
                data = envelope.get('data')
                if status != 200 or not success or not isinstance(data, dict) or type(data.get('accepted')) is not bool:
                    raise ValueError(_copy('p2.native.shell.app_capture.could_not_confirm_the_frame_transfer_response_9ad7b4', 'Could not confirm the frame transfer response.'))
                if data['accepted']:
                    if (type(data.get('seq')) is not int or data['seq'] < 1
                            or any(type(data.get(k)) is not int or not 64 <= data[k] <= 8192 for k in ('width', 'height'))):
                        raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_the_frame_information_received_by_the_ser_79614f', 'Could not verify the frame information received by the server.'))
                    self.state['frames_sent'] += 1
                    # The server's own number of the frame it accepted last (the live display shows it).
                    self.state['last_seq'] = data['seq']
                    self.state['status'] = 'sending'
                    self.state['message'] = _copy('p2.native.shell.app_capture.sending_the_selected_scene_to_the_connected_analysis_serve_333679', 'Sending the selected scene to the connected analysis server.')
                elif data.get('reason') != 'too_fast':
                    raise ValueError(_copy('p2.native.shell.app_capture.could_not_verify_why_the_frame_was_not_accepted_54a063', 'Could not verify why the frame was not accepted.'))
                else:
                    self.state['frames_skipped'] += 1
                self._failures = 0
            except (ValueError, TypeError, KeyError):
                self._failures += 1
                self.state.update(status='stalled', message=_copy('p2.native.shell.app_capture.checking_frame_transfer_buffered_scenes_will_not_be_sent_a_e8537e', 'Checking frame transfer. Buffered scenes will not be sent again.'))
                if self._failures >= 3:
                    self.halt(_copy('p2.native.shell.app_capture.screen_transfer_stopped_because_the_server_did_not_respond_6fe44f', 'Screen transfer stopped because the server did not respond. Check the connection before starting again.'))
            self._emit()
        reply.readyRead.connect(consume); reply.finished.connect(finished)

    def observe_session(self, session):
        if self._binding and session.get('session_id') == self._binding[2] and session.get('state') in ('stopped', 'failed'):
            self.halt(_copy('p2.native.shell.app_capture.the_server_capture_session_ended_so_this_pc_s_input_was_tu_fe22dc', "The server capture session ended, so this PC's input was turned off."))

    def halt(self, message=None):
        if message is None: message = _copy('p2.native.shell.app_capture.capture_on_this_pc_is_off_you_can_stop_an_ongoing_analysis_fbf6fd', 'Capture on this PC is off. You can stop an ongoing analysis separately.')
        self._generation += 1; self.timer.stop(); self._latest = QImage()
        # Drop authority before aborting: a late HTTP completion cannot resume capture.
        self._binding = None; self._ingest = None; self._pending = None
        if self._reply:
            reply, self._reply = self._reply, None; reply.abort()
        self._sampled_screen = None
        if self._source:
            self._source.stop(); self._source.deleteLater(); self._source = None
        if self._capture_session:
            self._capture_session.deleteLater(); self._capture_session = None
        if self._sink:
            self._sink.deleteLater(); self._sink = None
        self.state.update(status='idle', message=message, recoverable=False, preview=None, preview_size=None)
        self._emit()

    @Slot()
    def endPreview(self):
        if self._binding or self._pending:
            self.stopCapture()
        else:
            self.halt(_copy('p2.native.shell.app_capture.preview_is_off_no_scenes_were_sent_to_the_server_d4a3ca', 'Preview is off. No scenes were sent to the server.'))

    @Slot()
    def stopCapture(self):
        binding = self._binding
        self.halt()
        if binding:
            self.owner.stopSession(app_binding=binding)
        elif self.owner._session_command:
            self.owner._error('session_command_unresolved', _copy('p2.native.shell.app_capture.capture_on_this_pc_is_off_check_the_server_capture_command_c41ffd', 'Capture on this PC is off. Check the server capture command, then close its session too.'))

    @Slot()
    def recoverToken(self):
        self.owner.recoverAppCaptureToken()

    def close(self):
        self.halt(); self._closed = True
        self._device_poll.stop(); self._device_settle.stop()
        # A worker already encoding is bounded; no blocking wait on the GUI thread.
        self.pool.clear()
