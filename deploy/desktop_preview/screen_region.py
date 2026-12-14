"""One-shot native screen-region picker. Screen pixels never enter WebChannel."""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImageReader, QPainter, QPen
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _InlinePath
_inline_spec = _spec_from_file_location('efantas_inline_dialogs', _InlinePath(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec); _inline_spec.loader.exec_module(_inline)


from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_for
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_for("efantas_screen_region_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _copy(key, fallback, values=None, *, locale=None):
    return _locale.text(key, values, locale=locale, fallback=fallback)

def checked_preview(raw, headers, server_id, source, *, selected=False):
    try:
        info = json.loads(headers.get('x-efantas-preview', ''))
    except (ValueError, TypeError):
        raise ValueError(_copy('p2.native.shell.screen_region.could_not_verify_the_server_preview_coordinates_2219af', 'Could not verify the server preview coordinates.')) from None
    if not isinstance(info, dict):
        raise ValueError(_copy('p2.native.shell.screen_region.the_server_preview_coordinate_format_is_invalid_d4b409', 'The server preview coordinate format is invalid.'))
    rect, size, scale = info.get('screen_rect'), info.get('preview_size'), info.get('scale')
    if (headers.get('content-type', '').split(';', 1)[0].strip() != 'image/jpeg'
            or info.get('server_instance_id') != server_id or info.get('mode') != source['mode'] or info.get('stored') is not False
            or not isinstance(rect, list) or len(rect) != 4 or not all(type(v) is int for v in rect) or min(rect[2:]) <= 0
            or not isinstance(size, list) or len(size) != 2 or not all(type(v) is int and v > 0 for v in size) or max(size) > 1280
            or type(scale) not in (int, float) or not math.isfinite(scale) or scale <= 0
            or abs(scale * rect[2] - size[0]) > 1 or abs(scale * rect[3] - size[1]) > 1):
        raise ValueError(_copy('p2.native.shell.screen_region.the_server_preview_size_scale_or_server_identity_does_not_f66f85', 'The server preview size, scale or server identity does not match.'))
    buffer = QBuffer()
    buffer.setData(QByteArray(raw))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    actual = reader.size()
    if (not reader.canRead() or reader.format().toLower() not in (QByteArray(b'jpeg'), QByteArray(b'jpg'))
            or [actual.width(), actual.height()] != size):
        raise ValueError(_copy('p2.native.shell.screen_region.the_preview_image_s_actual_size_differs_from_its_coordinat_1d957e', "The preview image's actual size differs from its coordinate information."))
    image = reader.read()
    if image.isNull():
        raise ValueError(_copy('p2.native.shell.screen_region.could_not_read_the_server_screen_preview_c960f0', 'Could not read the server screen preview.'))
    if selected:
        region = info.get('region_rect')
        if (not isinstance(region, list) or len(region) != 4 or not all(type(v) is int for v in region)
                or min(region[2:]) <= 0 or region[0] < rect[0] or region[1] < rect[1]
                or region[0] + region[2] > rect[0] + rect[2] or region[1] + region[3] > rect[1] + rect[3]):
            raise ValueError(_copy('p2.native.shell.screen_region.the_selected_region_is_outside_the_server_screen_d74cf7', 'The selected region is outside the server screen.'))
    return image, info


# Magnifier steps (times the shown size), its side in widget pixels, and how far a press may move and still be a click.
ZOOMS = (2, 3, 4, 6, 8)
LOUPE = 150
CLICK = 4


def next_zoom(current, step):
    index = ZOOMS.index(current) if current in ZOOMS else 1
    return ZOOMS[max(0, min(len(ZOOMS) - 1, index + step))]


def loupe_geometry(point, widget_size, image_rect, image_size, zoom, size=LOUPE):
    """(part of the image in image pixels, place in widget pixels) for the magnifier at point, or None.

    It enlarges the shown image zoom times around point and sits beside the pointer, inside the
    widget, so it does not cover the spot being placed."""
    if image_rect.width() <= 0 or image_size.width() <= 0 or not image_rect.contains(point):
        return None
    ratio = image_rect.width() / image_size.width()
    span = size / (ratio * zoom)
    x, y = (point.x() - image_rect.x()) / ratio, (point.y() - image_rect.y()) / ratio
    gap = 20
    left = point.x() + gap if point.x() + gap + size <= widget_size.width() else point.x() - gap - size
    top = point.y() + gap if point.y() + gap + size <= widget_size.height() else point.y() - gap - size
    left = max(0., min(widget_size.width() - size, left))
    top = max(0., min(widget_size.height() - size, top))
    return QRectF(x - span / 2, y - span / 2, span, span), QRectF(left, top, size, size)


class RegionCanvas(QWidget):
    def __init__(self, image, changed, parent=None):
        super().__init__(parent)
        self.image = image
        self.changed = changed
        self.anchor = self.end = None
        # The region before the current press: a press that does not move (a click) puts it back.
        self.previous = self.pressed = None
        self.hover = None
        self.zoom = 3
        self.zoomed = None
        self.setMinimumSize(320, 200)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def image_rect(self):
        ratio = min(self.width() / self.image.width(), self.height() / self.image.height())
        width, height = self.image.width() * ratio, self.image.height() * ratio
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def image_point(self, point):
        rect = self.image_rect()
        return QPointF(max(0., min(self.image.width(), (point.x() - rect.x()) * self.image.width() / rect.width())),
                       max(0., min(self.image.height(), (point.y() - rect.y()) * self.image.height() / rect.height())))

    def selection(self):
        if self.anchor is None or self.end is None:
            return None
        left, top = math.floor(min(self.anchor.x(), self.end.x())), math.floor(min(self.anchor.y(), self.end.y()))
        right, bottom = math.ceil(max(self.anchor.x(), self.end.x())), math.ceil(max(self.anchor.y(), self.end.y()))
        return [left, top, right - left, bottom - top] if right > left and bottom > top else None

    def reset(self):
        self.anchor = self.end = self.previous = self.pressed = None
        self.changed(False)
        self.update()

    def set_zoom(self, zoom):
        self.zoom = zoom
        if self.zoomed:
            self.zoomed(zoom)
        self.update()

    def mousePressEvent(self, event):
        # As in screenshot tools, every drag starts a new region, also from the margin beside the image.
        if event.button() == Qt.MouseButton.LeftButton:
            self.previous, self.pressed = (self.anchor, self.end), event.position()
            self.anchor = self.end = self.image_point(event.position())
            self.changed(False)
            self.update()

    def mouseMoveEvent(self, event):
        self.hover = event.position()
        if self.anchor is not None and self.pressed is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.end = self.image_point(event.position())
            self.changed(self.selection() is not None)
        self.update()

    def mouseReleaseEvent(self, event):
        if self.anchor is not None and self.pressed is not None and event.button() == Qt.MouseButton.LeftButton:
            self.end = self.image_point(event.position())
            if (event.position() - self.pressed).manhattanLength() < CLICK:
                self.anchor, self.end = self.previous
            self.previous = self.pressed = None
            self.changed(self.selection() is not None)
            self.update()

    def leaveEvent(self, event):
        self.hover = None
        self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        step = (event.angleDelta().y() > 0) - (event.angleDelta().y() < 0)
        if step:
            self.set_zoom(next_zoom(self.zoom, step))
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#101827'))
        rect = self.image_rect()
        painter.drawImage(rect, self.image)
        selection = self.selection()
        if selection:
            x, y, width, height = selection
            ratio = rect.width() / self.image.width()
            target = QRectF(rect.x() + x * ratio, rect.y() + y * ratio, width * ratio, height * ratio)
            painter.fillRect(target, QColor(20, 184, 166, 65))
            painter.setPen(QPen(QColor('#14b8a6'), 3))
            painter.drawRect(target)
        geometry = loupe_geometry(self.hover, self.size(), rect, self.image.size(), self.zoom) if self.hover is not None else None
        if geometry:
            self.paint_loupe(painter, *geometry, selection)

    def paint_loupe(self, painter, source, target, selection):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.setClipRect(target)
        painter.fillRect(target, QColor('#101827'))
        painter.drawImage(target, self.image, source)
        scale = target.width() / source.width()
        if selection:
            x, y, width, height = selection
            painter.setPen(QPen(QColor('#14b8a6'), 2))
            painter.drawRect(QRectF(target.x() + (x - source.x()) * scale, target.y() + (y - source.y()) * scale,
                                    width * scale, height * scale))
        center = target.center()
        painter.setPen(QPen(QColor('#2ee1c0'), 1))
        painter.drawLine(QPointF(center.x(), target.top()), QPointF(center.x(), target.bottom()))
        painter.drawLine(QPointF(target.left(), center.y()), QPointF(target.right(), center.y()))
        painter.setClipping(False)
        painter.setPen(QPen(QColor('#ffffff'), 2))
        painter.drawRect(target)
        painter.restore()


def region_tools(canvas, ok):
    """The row under the image: reset the region, a short hint, and the magnifier steps."""
    reset = QPushButton(_copy('p2.native.shell.screen_region.reset_region_9199c6', 'Reset region'))
    reset.setObjectName('region-reset')
    reset.setEnabled(canvas.selection() is not None)
    def changed(valid):
        ok.setEnabled(valid)
        reset.setEnabled(valid)
    canvas.changed = changed
    reset.clicked.connect(canvas.reset)
    hint = QLabel(_copy('p2.native.shell.screen_region.each_drag_selects_a_new_region_7681c3', 'Each drag selects a new region.'))
    hint.setWordWrap(True)
    zoom_out, zoom_label, zoom_in = QPushButton('\u2212'), QLabel(), QPushButton('+')
    zoom_label.setObjectName('region-zoom')
    for button, name, key, fallback, step in ((zoom_out, 'region-zoom-out', 'p2.native.shell.screen_region.zoom_out_bc7b63', 'Zoom out', -1),
                                              (zoom_in, 'region-zoom-in', 'p2.native.shell.screen_region.zoom_in_0e47f0', 'Zoom in', 1)):
        button.setObjectName(name)
        button.setToolTip(_copy(key, fallback))
        button.setAccessibleName(_copy(key, fallback))
        button.clicked.connect(lambda _checked=False, step=step: canvas.set_zoom(next_zoom(canvas.zoom, step)))
    def zoomed(zoom):
        zoom_label.setText(_copy('p2.native.shell.screen_region.magnifier_value0_25ce90', 'Magnifier \u00d7{value0}', {'value0': zoom}))
        zoom_out.setEnabled(zoom > ZOOMS[0])
        zoom_in.setEnabled(zoom < ZOOMS[-1])
    canvas.zoomed = zoomed
    zoomed(canvas.zoom)
    row = QHBoxLayout()
    for widget, stretch in ((reset, 0), (hint, 1), (zoom_out, 0), (zoom_label, 0), (zoom_in, 0)):
        row.addWidget(widget, stretch)
    return row


def choose_region(image, parent=None, *, title=None,
                  note=None):
    if title is None: title = _copy('p2.native.shell.screen_region.select_an_analysis_region_on_the_server_screen_871f51', 'Select an analysis region on the server screen')
    if note is None: note = _copy('p2.native.shell.screen_region.this_is_a_single_screenshot_from_the_connected_server_drag_926e40', 'This is a single screenshot from the connected server. Drag to select a region.\nCheck that it contains no sensitive information. It will not refresh automatically or be saved.')
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(950, 700)
    layout = QVBoxLayout(dialog)
    notice = QLabel(note)
    notice.setWordWrap(True)
    layout.addWidget(notice)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
    ok.setText(_copy('p2.native.shell.screen_region.use_this_region_2c7e71', 'Use this region'))
    ok.setEnabled(False)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_copy('settings.cancel', 'Cancel'))
    canvas = RegionCanvas(image, ok.setEnabled, dialog)
    layout.addWidget(canvas, 1)
    layout.addLayout(region_tools(canvas, ok))
    layout.addWidget(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    result = canvas.selection() if _inline.exec_dialog(dialog, parent) == QDialog.DialogCode.Accepted else None
    # Dispose the native image widget promptly; nothing persists its JPEG.
    dialog.deleteLater()
    return result
