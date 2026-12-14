"""Explicit desktop capture -> bounded, loopback-only MJPEG input for the PC runner.

Frames stay in memory. No model runtime, remote transport or recording is owned here.
"""
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Signal, Slot, QTimer, Qt, QRect, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor
from PySide6.QtMultimedia import QScreenCapture, QWindowCapture, QMediaCaptureSession, QVideoSink
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QRubberBand


from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _InlinePath
_inline_spec = _spec_from_file_location('efantas_inline_dialogs', _InlinePath(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec); _inline_spec.loader.exec_module(_inline)
_selection_spec = _spec_from_file_location('efantas_capture_selection_list', _InlinePath(__file__).with_name('selection_list.py'))
_selection = _module_from_spec(_selection_spec); _selection_spec.loader.exec_module(_selection)


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_screen_capture_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def local_capture_allowed(same_pc, origin, runtime):
    try:
        url = urlsplit(origin)
        return bool(same_pc and url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1')
                    and runtime.get('runtime', {}).get('host') in ('local', 'localhost', 'pc-local'))
    except (ValueError, AttributeError):
        return False


def crop_frame(image, region):
    """Normalized bounds survive HiDPI. Never silently fall back to a full screen."""
    if region is None:
        return image
    x, y, w, h = region
    if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0 and x + w <= 1.000001 and y + h <= 1.000001):
        raise ValueError(_copy('p2.native.shell.screen_capture.select_the_screen_region_again_604379', 'Select the screen region again.'))
    return image.copy(QRect(round(x*image.width()), round(y*image.height()),
                            max(1, round(w*image.width())), max(1, round(h*image.height()))))


class FrameStream:
    """Latest-frame mailbox; at most two readers and no frame queue per reader."""
    def __init__(self):
        self.condition = threading.Condition()
        self.jpeg = b''; self.sequence = 0; self.closed = False
        self.readers = threading.BoundedSemaphore(2)
        self.path = '/screen/' + secrets.token_urlsafe(24) + '.mjpg'
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass

            def do_GET(self):
                if self.path != owner.path:
                    self.send_error(404); return
                if not owner.readers.acquire(blocking=False):
                    self.send_error(503); return
                try:
                    self.connection.settimeout(2)
                    self.send_response(200)
                    self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=efantas-frame')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Connection', 'close'); self.end_headers()
                    sequence = -1
                    while True:
                        with owner.condition:
                            owner.condition.wait_for(lambda: owner.closed or owner.sequence != sequence, timeout=2)
                            if owner.closed: break
                            data, sequence = owner.jpeg, owner.sequence
                        if not data: continue
                        self.wfile.write(b'--efantas-frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                                         + str(len(data)).encode() + b'\r\n\r\n' + data + b'\r\n')
                        self.wfile.flush()
                except (OSError, TimeoutError): pass
                finally:
                    owner.readers.release(); self.close_connection = True

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 2

            def get_request(self):
                conn, address = super().get_request()
                conn.settimeout(2)
                return conn, address

        self.server = Server(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=.05), daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}{self.path}'

    def publish(self, jpeg):
        if not jpeg or len(jpeg) > 2*1024*1024: return
        with self.condition:
            if self.closed: return
            self.jpeg = jpeg; self.sequence += 1; self.condition.notify_all()

    def close(self):
        if self.closed: return
        with self.condition:
            if self.closed: return
            self.closed = True; self.jpeg = b''; self.condition.notify_all()
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=.2)


class RegionDialog(QDialog):
    def __init__(self, screen, parent=None):
        super().__init__(parent)
        self.region = None; self.origin = None
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(screen.geometry()); self.setCursor(Qt.CursorShape.CrossCursor)
        self.band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self.hint = QLabel(_copy('p2.native.shell.screen_capture.drag_to_select_an_analysis_region_esc_cancel_bab809', 'Drag to select an analysis region. Esc: cancel'), self)
        self.hint.setStyleSheet('background:#153b30;color:white;padding:16px;font-size:18px;')
        self.hint.adjustSize(); self.hint.move(20, 20)

    def paintEvent(self, event):
        painter = QPainter(self); painter.fillRect(self.rect(), QColor(20, 50, 40, 45))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint(); self.band.setGeometry(QRect(self.origin, self.origin)); self.band.show()

    def mouseMoveEvent(self, event):
        if self.origin is not None: self.band.setGeometry(QRect(self.origin, event.position().toPoint()).normalized().intersected(self.rect()))

    def mouseReleaseEvent(self, event):
        if self.origin is None or event.button() != Qt.MouseButton.LeftButton: return
        rect = QRect(self.origin, event.position().toPoint()).normalized().intersected(self.rect())
        if rect.width() < 32 or rect.height() < 32: return
        self.region = (rect.x()/self.width(), rect.y()/self.height(), rect.width()/self.width(), rect.height()/self.height())
        self.accept()


class CaptureDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_copy('p2.native.shell.screen_capture.detect_on_this_pc_s_screen_1fa3df', "Detect on this PC's screen")); self.resize(620, 490)
        self.target = None; self.region = None; self.mode = 'screen'; self.items = []
        layout = QVBoxLayout(self)
        note = QLabel(_copy('p2.native.shell.screen_capture.streams_the_selected_screen_to_this_pc_s_analysis_server_i_650cf6', "Streams the selected screen to this PC's analysis server in real time.\nNo capture video file is created. Detected scenes follow the existing result storage settings."))
        note.setWordWrap(True); layout.addWidget(note)
        row = QHBoxLayout(); layout.addLayout(row)
        self.buttons = {}
        for mode, label in [('screen', _copy('p2.native.shell.screen_capture.full_screen_21bf97', 'Full screen')), ('window', _copy('p2.native.shell.screen_capture.a_window_0f79bf', 'A window')), ('region', _copy('p2.native.shell.screen_capture.selected_region_ba86a2', 'Selected region'))]:
            button = QPushButton(label); button.setCheckable(True); button.clicked.connect(lambda _, m=mode: self.populate(m))
            row.addWidget(button); self.buttons[mode] = button
        self.list = _selection.ExplicitSelectionList(); layout.addWidget(self.list)
        self.list.selectionMade.connect(lambda: self.select(self.list.currentRow()))
        self.area = QPushButton(_copy('p2.native.shell.screen_capture.select_a_screen_region_ca9d57', 'Select a screen region')); self.area.clicked.connect(self.pick_region); layout.addWidget(self.area)
        self.detail = QLabel(); self.detail.setWordWrap(True); layout.addWidget(self.detail)
        fps = QHBoxLayout(); fps.addWidget(QLabel(_copy('p2.native.shell.screen_capture.captures_per_second_cacba6', 'Captures per second')))
        self.fps = QSpinBox(); self.fps.setRange(1, 10); self.fps.setValue(5); self.fps.setSuffix(_copy('device_legacy.calls', ' calls')); fps.addWidget(self.fps); layout.addLayout(fps)
        hint = QLabel(_copy('p2.native.shell.screen_capture.sends_frames_up_to_1280_pixels_wide_and_high_allow_screen_7303d8', 'Sends frames up to 1280 pixels wide and high. Allow screen access if prompted. Capture continues when the app is minimized.'))
        hint.setWordWrap(True); layout.addWidget(hint)
        self.start = QPushButton(_copy('p2.native.shell.screen_capture.start_capturing_the_selected_screen_cee145', 'Start capturing the selected screen')); self.start.clicked.connect(self.accept); layout.addWidget(self.start)
        cancel = QPushButton(_copy('settings.cancel', 'Cancel')); cancel.clicked.connect(self.reject); layout.addWidget(cancel)
        self.populate('screen')

    def populate(self, mode):
        self.mode = mode; self.target = None; self.region = None
        self.list.clear(); self.area.setVisible(mode == 'region'); self.area.setEnabled(False)
        for key, button in self.buttons.items(): button.setChecked(key == mode)
        if QGuiApplication.platformName().startswith('wayland') and mode != 'screen':
            self.items = []; self.start.setEnabled(False)
            self.detail.setText(_copy('p2.native.shell.screen_capture.in_this_display_environment_choose_full_screen_then_select_dd9e01', 'In this display environment, choose Full screen, then select the source in the system sharing dialog. Region cropping is not supported yet.'))
            return
        self.items = QWindowCapture.capturableWindows() if mode == 'window' else QGuiApplication.screens()
        for index, item in enumerate(self.items):
            self.list.addItem(item.description() if mode == 'window' else _copy('p2.native.shell.screen_capture.screen_value0_value1_538591', 'Screen {value0} · {value1}', {'value0': index + 1, 'value1': item.name()}))
        self.start.setEnabled(False)
        self.detail.setText(_copy('p2.native.shell.screen_capture.choose_a_capture_source_a3ea2c', 'Choose a capture source.') if self.items else _copy('p2.native.shell.screen_capture.no_windows_are_available_use_full_screen_or_check_screen_p_b2f577', 'No windows are available. Use Full screen or check screen permission.'))

    def select(self, index):
        self.target = self.items[index] if 0 <= index < len(self.items) else None
        self.region = None; self.area.setEnabled(self.target is not None)
        self.start.setEnabled(self.target is not None and self.mode != 'region')

    def pick_region(self):
        if self.target is None: return
        if _inline.host_for(self):
            # One explicitly requested snapshot, selected and cropped inside the app.
            image = self.target.grabWindow(0).toImage()
            if image.isNull():
                self.detail.setText(_copy('p2.native.shell.screen_capture.could_not_capture_the_screen_check_screen_permission_a52803', 'Could not capture the screen. Check screen permission.'))
                return
            from importlib.util import spec_from_file_location, module_from_spec
            from pathlib import Path
            spec = spec_from_file_location('efantas_capture_region', Path(__file__).with_name('screen_region.py'))
            region_module = module_from_spec(spec); spec.loader.exec_module(region_module)
            preview = image.scaled(1280, 1280, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            selected = region_module.choose_region(preview, self, title=_copy('p2.native.shell.screen_capture.select_an_analysis_region_on_this_pc_s_screen_9ff595', "Select an analysis region on this PC's screen"),
                note=_copy('p2.native.shell.screen_capture.this_is_a_single_screenshot_from_this_pc_drag_to_select_th_6af055', 'This is a single screenshot from this PC. Drag to select the analysis region.\nThe screenshot is not sent to the server or saved before you start capture.'))
            if selected:
                x, y, width, height = selected
                self.region = (x / preview.width(), y / preview.height(), width / preview.width(), height / preview.height())
        else:
            self.hide(); picker = RegionDialog(self.target, self.parent())
            if picker.exec(): self.region = picker.region
            picker.deleteLater(); self.show()
        self.start.setEnabled(self.region is not None)
        self.detail.setText(_copy('p2.native.shell.screen_capture.region_selected_start_capture_to_analyze_only_this_area_717ab8', 'Region selected. Start capture to analyze only this area.') if self.region else _copy('p2.native.shell.screen_capture.region_selection_cancelled_5e012d', 'Region selection cancelled.'))


class ScreenCapture(QObject):
    stateChanged = Signal(str)
    ready = Signal(dict)
    ended = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stream = None; self.capture = None; self.session = None; self.sink = None
        self.latest = None; self.region = None; self.dialog = None; self.started = self.last_frame = 0
        self.frames = 0; self.label = ''; self.message = ''; self.fps = 5; self.closed = False
        # Internal signals reach their handlers through lambdas, never as methods of this object: the page can call every method of a
        # published object's meta-object, and a bound method wired to a signal becomes one (a page call to received with a non-frame
        # argument crashed the app, failed stopped a capture with a false message). Wired after the page has subscribed, such a method
        # also stops stateChanged reaching the page. The senders are this object's children, or (the dialog) belong to the same
        # window, so the lambdas end with it.
        self.timer = QTimer(self); self.timer.timeout.connect(lambda: self.tick())
        self._on_error = lambda *_: self.failed()

    @property
    def active(self): return self.stream is not None

    @Slot()
    def refresh(self):
        self.stateChanged.emit(json.dumps({'active':self.active, 'ready':self.frames > 0 and self.active,
            'label':self.label, 'message':self.message, 'frames':self.frames, 'fps_limit':self.fps}, ensure_ascii=False))

    def choose(self):
        if self.closed: return
        if self.dialog: self.dialog.raise_(); return
        if self.active: self.message = _copy('p2.native.shell.screen_capture.stop_the_current_capture_before_choosing_another_screen_07b9fd', 'Stop the current capture before choosing another screen.'); self.refresh(); return
        self.dialog = CaptureDialog(self.parent())
        self.dialog.finished.connect(lambda result: self.chosen(result)); _inline.present_dialog(self.dialog, self.parent())

    def chosen(self, result):
        dialog, self.dialog = self.dialog, None
        if result and dialog.target is not None:
            self.start(dialog.mode, dialog.target, dialog.region, dialog.fps.value())
        dialog.deleteLater()

    def start(self, mode, target, region=None, fps=5):
        if self.closed: return
        self.stop(''); self.region = region; self.fps = max(1, min(10, int(fps)))
        if mode == 'region' and region is None: raise ValueError(_copy('p2.native.shell.screen_capture.select_a_region_first_b94541', 'Select a region first.'))
        self.label = {'screen':_copy('p2.native.shell.screen_capture.this_pc_s_full_screen_2c1c89', "This PC's full screen"), 'window':_copy('p2.native.shell.screen_capture.selected_window_on_this_pc_3d9c1c', 'Selected window on this PC'), 'region':_copy('p2.native.shell.screen_capture.selected_region_on_this_pc_3a0247', 'Selected region on this PC')}[mode]
        try:
            self.stream = FrameStream()
            self.session = QMediaCaptureSession(self); self.sink = QVideoSink(self.session)
            self.session.setVideoSink(self.sink); self.sink.videoFrameChanged.connect(lambda frame: self.received(frame))
            if mode == 'window':
                self.capture = QWindowCapture(self.session); self.capture.setWindow(target); self.session.setWindowCapture(self.capture)
            else:
                self.capture = QScreenCapture(self.session); self.capture.setScreen(target); self.session.setScreenCapture(self.capture)
            self.capture.errorOccurred.connect(self._on_error)
            self.started = self.last_frame = time.monotonic(); self.frames = 0
            self.message = _copy('p2.native.shell.screen_capture.waiting_for_screen_permission_and_the_first_frame_dcbc19', 'Waiting for screen permission and the first frame…')
            self.timer.start(round(1000/self.fps)); self.capture.start(); self.refresh()
        except (OSError, RuntimeError): self.stop(_copy('p2.native.shell.screen_capture.could_not_start_screen_capture_check_screen_permission_and_dd9b00', 'Could not start screen capture. Check screen permission and the connection.'))

    def received(self, frame):
        if self.active and frame.isValid(): self.latest = frame; self.last_frame = time.monotonic()

    def failed(self):
        # Platform messages can contain native window details; expose a fixed message.
        self.stop(_copy('p2.native.shell.screen_capture.could_not_capture_the_screen_check_screen_permission_the_s_8310b7', 'Could not capture the screen. Check screen permission, the selected window and the display connection.'))

    def tick(self):
        if not self.active: return
        if time.monotonic()-self.last_frame > (20 if not self.frames else 5):
            self.stop(_copy('p2.native.shell.screen_capture.capture_stopped_because_no_new_frames_arrived_select_the_s_38c7e2', 'Capture stopped because no new frames arrived. Select the source again.')); return
        frame, self.latest = self.latest, None
        if frame is None: return
        try: image = crop_frame(frame.toImage(), self.region)
        except (ValueError, RuntimeError): self.failed(); return
        if image.isNull(): return
        image = image.scaled(1280, 1280, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        data = QByteArray(); buffer = QBuffer(data); buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, 'JPEG', 75): self.failed(); return
        self.stream.publish(bytes(data)); self.frames += 1
        if self.frames == 1:
            self.message = _copy('p2.native.shell.screen_capture.streaming_the_screen_enter_a_request_and_review_the_execut_4db817', 'Streaming the screen. Enter a request and review the execution plan.')
            self.ready.emit({'kind':'screen', 'label':self.label, 'source':self.stream.url, 'usable':True, 'reason':_copy('p2.native.shell.screen_capture.this_can_detect_objects_on_screen_searches_with_duration_o_a9165c', 'This can detect objects on screen. Searches with duration or behavior conditions need server support.')})
        if self.frames == 1 or self.frames % self.fps == 0: self.refresh()

    @Slot()
    def stopCapture(self): self.stop(_copy('p2.native.shell.screen_capture.screen_capture_stopped_check_search_execution_separately_d59efc', 'Screen capture stopped. Check search execution separately.'))

    def stop(self, message=''):
        was_active = self.active
        self.timer.stop()
        if self.capture:
            self.capture.errorOccurred.disconnect(self._on_error)
            self.capture.stop()
        if self.session: self.session.deleteLater()
        self.capture = self.session = self.sink = self.latest = None
        if self.stream: self.stream.close()
        self.stream = None; self.message = message
        if was_active: self.ended.emit(message or _copy('p2.native.shell.screen_capture.screen_capture_stopped_e4857f', 'Screen capture stopped.'))
        self.refresh()

    def close(self):
        if self.closed: return
        self.closed = True
        if self.dialog: self.dialog.reject()
        self.stop(_copy('p2.native.shell.screen_capture.screen_capture_stopped_because_the_app_was_closed_c41638', 'Screen capture stopped because the app was closed.'))
