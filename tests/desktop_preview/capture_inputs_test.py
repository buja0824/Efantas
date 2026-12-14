"""This PC's inputs, native side: the camera list beside Qt's /dev watch, the detailed preview while choosing a region,
and the region picker (fresh drags, reset, magnifier). Synthetic cameras, sysfs trees and images only: no device is opened."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout, QWidget
from deploy.desktop_preview import app_capture
from deploy.desktop_preview.app_capture import (PREVIEW_DETAIL, AppCapture, camera_list_check, encode_frame,
                                                video_nodes)

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location('capture_inputs_' + name, ROOT / 'deploy/desktop_preview' / f'{name}.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


region = load('screen_region')


class Camera:
    """What AppCapture reads from a QCameraDevice: its id (the V4L2 path on Linux) and description."""
    def __init__(self, path, name):
        self._id, self._name = path.encode(), name

    def id(self):
        return self._id

    def description(self):
        return self._name


def cameras(capture):
    return [row for row in capture.state['sources'] if row['kind'] == 'camera']


class CameraListTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, seconds=.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents(); time.sleep(.005)

    def wait(self, predicate, seconds=3):
        end = time.monotonic() + seconds
        while not predicate() and time.monotonic() < end:
            self.pump(.01)
        self.assertTrue(predicate())

    def make(self, listed, nodes):
        owner = QObject()
        capture = AppCapture(owner)
        self.addCleanup(capture.close)
        state = {'cameras': list(listed), 'nodes': dict(nodes), 'blocked': set()}
        # Qt's list (without its /dev watch it never changes by itself) and the kernel's nodes are both synthetic.
        capture.devices.videoInputs = lambda: list(state['cameras'])
        capture._video_nodes = lambda: dict(state['nodes'])
        capture._node_readable = lambda path: path not in state['blocked']
        capture._device_settle.setInterval(10)
        capture._camera_baseline = None
        capture._camera_nodes = capture._video_nodes()
        capture.refreshSources()
        return capture, state

    def settle(self, capture):
        capture._poll_devices()
        self.assertTrue(capture._device_settle.isActive(), 'a changed node list schedules a fresh read')
        self.wait(lambda: not capture._device_settle.isActive())
        self.pump(.02)

    def test_kernel_nodes_come_from_sysfs_with_the_first_node_marked(self):
        with tempfile.TemporaryDirectory() as root:
            for name, index in (('video0', '0\n'), ('video1', '1\n'), ('video2', None), ('media0', '0'), ('videox', '0')):
                Path(root, name).mkdir()
                if index is not None:
                    Path(root, name, 'index').write_text(index)
            self.assertEqual(video_nodes(root, platform='linux'), {'/dev/video0': True, '/dev/video1': False, '/dev/video2': True})
            self.assertIsNone(video_nodes(root, platform='win32'))
            self.assertEqual(video_nodes(os.path.join(root, 'missing'), platform='linux'), {})  # no V4L2 driver loaded yet: no nodes
            self.assertIsNone(video_nodes(os.path.join(root, 'no-sys', 'video4linux'), platform='linux'))   # sysfs hidden: unknown
            locked = Path(root, 'locked')
            locked.mkdir(); locked.chmod(0)
            try:
                if not os.access(locked, os.R_OK):                                               # skipped when run as root
                    self.assertIsNone(video_nodes(str(locked), platform='linux'))                # a sandbox that hides sysfs
            finally:
                locked.chmod(0o700)

    def test_list_check_hides_gone_cameras_and_names_the_reason(self):
        yes, no = (lambda path: True), (lambda path: False)
        self.assertEqual(camera_list_check(['/dev/video0'], None), (frozenset(), None))
        self.assertEqual(camera_list_check(['/dev/video0'], {'/dev/video0': True, '/dev/video1': False}, readable=yes), (frozenset(), None))
        self.assertEqual(camera_list_check(['/dev/video0'], {}, readable=yes), (frozenset({'/dev/video0'}), None))
        self.assertEqual(camera_list_check([], {'/dev/video0': True}, readable=yes), (frozenset(), 'restart'))
        self.assertEqual(camera_list_check([], {'/dev/video0': True}, {'/dev/video0'}, readable=yes), (frozenset(), None))
        self.assertEqual(camera_list_check([], {'/dev/video0': True}, {'/dev/video0'}, readable=no), (frozenset(), 'permission'))
        self.assertEqual(camera_list_check([], {'/dev/video1': False}, readable=no), (frozenset(), None), 'a metadata node is not a camera')
        self.assertEqual(camera_list_check(['usb:1'], {}, readable=yes), (frozenset(), None), 'ids that are not V4L2 paths stay')

    def test_unplugged_camera_leaves_the_list_and_returns_when_plugged_back_though_qt_misses_both(self):
        capture, state = self.make([Camera('/dev/video0', 'Fixture camera')], {'/dev/video0': True, '/dev/video1': False})
        self.assertEqual([row['label'] for row in cameras(capture)], ['Fixture camera'])
        self.assertIsNone(capture.state['camera_issue'])
        state['nodes'] = {}
        self.settle(capture)
        self.assertEqual(cameras(capture), []); self.assertIsNone(capture.state['camera_issue'])
        state['nodes'] = {'/dev/video0': True, '/dev/video1': False}
        self.settle(capture)
        self.assertEqual([row['label'] for row in cameras(capture)], ['Fixture camera'])
        capture._poll_devices()
        self.assertFalse(capture._device_settle.isActive(), 'an unchanged node list reads nothing')

    def test_camera_qt_did_not_pick_up_asks_for_a_restart_until_qt_lists_it(self):
        capture, state = self.make([], {})
        packets = []
        capture.stateChanged.connect(packets.append)
        state['nodes'] = {'/dev/video0': True, '/dev/video1': False}
        self.settle(capture)
        self.assertEqual(capture.state['camera_issue'], 'restart')
        self.assertEqual(json.loads(packets[-1])['camera_issue'], 'restart', 'the renderer receives the reason')
        # Qt's device-change signal (its /dev watch working) reads the list again at once.
        state['cameras'] = [Camera('/dev/video0', 'Fixture camera')]
        capture.devices.videoInputsChanged.emit()
        self.assertIsNone(capture.state['camera_issue'])
        self.assertEqual([row['label'] for row in cameras(capture)], ['Fixture camera'])

    def test_devices_qt_leaves_out_at_startup_are_not_reported(self):
        capture, state = self.make([Camera('/dev/video0', 'Fixture camera')], {'/dev/video0': True, '/dev/video9': True})
        self.assertIsNone(capture.state['camera_issue'])
        state['nodes'] = {'/dev/video0': True}
        self.settle(capture)
        state['nodes'] = {'/dev/video0': True, '/dev/video9': True}
        self.settle(capture)
        self.assertIsNone(capture.state['camera_issue'])

    def test_unreadable_camera_and_a_failed_list_are_reported_instead_of_an_empty_list(self):
        capture, state = self.make([], {'/dev/video0': True})
        self.assertIsNone(capture.state['camera_issue'])
        state['blocked'] = {'/dev/video0'}
        capture.refreshSources()
        self.assertEqual(capture.state['camera_issue'], 'permission')
        def broken():
            raise RuntimeError('synthetic backend failure')
        capture.devices.videoInputs = broken
        capture.refreshSources()
        self.assertEqual(capture.state['camera_issue'], 'failed')
        self.assertEqual(cameras(capture), [])
        self.assertEqual(len([row for row in capture.state['sources'] if row.get('mode') == 'full']), len(QGuiApplication.screens()[:16]))

    def test_unplugging_the_selected_camera_stops_its_preview(self):
        capture, state = self.make([Camera('/dev/video0', 'Fixture camera')], {'/dev/video0': True})
        row = cameras(capture)[0]
        capture.state.update(selection=dict(row), status='preview', preview='data:image/jpeg;base64,eA==')
        capture._source = SimpleNamespace(stop=lambda: None, deleteLater=lambda: None)  # never a real device
        revision = capture.state['revision']
        state['nodes'] = {}
        capture.refreshSources()
        self.assertIsNone(capture.state['selection']); self.assertIsNone(capture.state['preview'])
        self.assertIsNone(capture._source); self.assertEqual(capture.state['status'], 'idle')
        self.assertEqual(capture.state['revision'], revision + 1)

    def test_close_stops_the_device_poll(self):
        capture, _ = self.make([], {})
        if capture._video_nodes() is not None:
            capture._device_poll.start()
        capture.close()
        self.assertFalse(capture._device_poll.isActive()); self.assertFalse(capture._device_settle.isActive())

    def test_detailed_preview_only_on_request_never_upscaled_and_bounded(self):
        big = QImage(2560, 1440, QImage.Format.Format_RGB32); big.fill(QColor('teal'))
        size = lambda data: QImage.fromData(data).size().toTuple()
        self.assertEqual(size(encode_frame(big)[1]), (720, 405))
        self.assertEqual(size(encode_frame(big, preview=PREVIEW_DETAIL)[1]), (1920, 1080))
        camera = QImage(1280, 720, QImage.Format.Format_RGB32); camera.fill(QColor('teal'))
        self.assertEqual(size(encode_frame(camera, preview=PREVIEW_DETAIL)[1]), (1280, 720))
        with patch.object(app_capture, 'PREVIEW_BYTES', 10):
            self.assertEqual(size(encode_frame(big, preview=PREVIEW_DETAIL)[1]), (720, 405))
        capture, _ = self.make([], {})
        packets = []
        capture.stateChanged.connect(packets.append)
        capture.setPreviewDetail(True); capture.setPreviewDetail(True)
        self.assertTrue(capture.state['preview_detail']); self.assertEqual(len(packets), 1)
        def preview_size():
            capture.state['preview'] = None; capture._last_preview = 0
            capture._latest = big; capture._sample()
            self.wait(lambda: not capture._worker_busy and capture.state['preview'])
            return size(__import__('base64').b64decode(capture.state['preview'].split(',', 1)[1]))
        self.assertEqual(preview_size(), (1920, 1080))
        capture.setPreviewDetail(False)
        self.assertFalse(capture.state['preview_detail'])
        self.assertEqual(preview_size(), (720, 405))


def mouse(kind, x, y, buttons=Qt.MouseButton.LeftButton):
    point = QPointF(x, y)
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    return QMouseEvent(kind, point, point, button, buttons, Qt.KeyboardModifier.NoModifier)


class RegionPickerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # Left half red, right half blue; shown 1:1 in a 500x200 canvas with a 50 px margin on each side.
        self.image = QImage(400, 200, QImage.Format.Format_RGB32); self.image.fill(QColor('red'))
        painter = QPainter(self.image); painter.fillRect(200, 0, 200, 200, QColor('blue')); painter.end()
        self.host = QWidget(); self.addCleanup(self.host.deleteLater)
        self.ok = QPushButton(self.host); self.ok.setEnabled(False)
        self.canvas = region.RegionCanvas(self.image, self.ok.setEnabled, self.host)
        holder = QWidget(self.host); holder.setLayout(region.region_tools(self.canvas, self.ok))
        self.canvas.resize(500, 200)
        self.reset = self.host.findChild(QPushButton, 'region-reset')

    def drag(self, start, end):
        self.canvas.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, *start))
        self.canvas.mouseMoveEvent(mouse(QEvent.Type.MouseMove, *end))
        self.canvas.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, *end, Qt.MouseButton.NoButton))

    def test_every_drag_starts_a_new_region_a_click_keeps_it_and_reset_clears_it(self):
        self.assertFalse(self.ok.isEnabled()); self.assertFalse(self.reset.isEnabled())
        self.drag((60, 10), (160, 110))
        self.assertEqual(self.canvas.selection(), [10, 10, 100, 100])
        self.assertTrue(self.ok.isEnabled()); self.assertTrue(self.reset.isEnabled())
        self.drag((400, 150), (300, 50))
        self.assertEqual(self.canvas.selection(), [250, 50, 100, 100], 'the second drag is a new region, not an edit')
        self.drag((100, 100), (101, 101))
        self.assertEqual(self.canvas.selection(), [250, 50, 100, 100], 'a click keeps the region')
        self.assertTrue(self.ok.isEnabled())
        self.drag((10, 5), (100, 60))
        self.assertEqual(self.canvas.selection(), [0, 5, 50, 55], 'a drag may start in the margin beside the image')
        self.reset.click()
        self.assertIsNone(self.canvas.selection())
        self.assertFalse(self.ok.isEnabled()); self.assertFalse(self.reset.isEnabled())
        self.drag((100, 100), (100, 100))
        self.assertIsNone(self.canvas.selection(), 'a click with no region keeps none')

    def test_magnifier_steps_with_buttons_and_the_wheel(self):
        label = self.host.findChild(QLabel, 'region-zoom')
        zoom_in, zoom_out = self.host.findChild(QPushButton, 'region-zoom-in'), self.host.findChild(QPushButton, 'region-zoom-out')
        text = lambda zoom: region._locale.text('p2.native.shell.screen_region.magnifier_value0_25ce90', {'value0': zoom})
        self.assertEqual((self.canvas.zoom, label.text()), (3, text(3)))
        zoom_in.click(); self.assertEqual((self.canvas.zoom, label.text()), (4, text(4)))
        for _ in range(5):
            zoom_in.click()
        self.assertEqual(self.canvas.zoom, 8); self.assertFalse(zoom_in.isEnabled())
        wheel = lambda dy: QWheelEvent(QPointF(100, 100), QPointF(100, 100), QPoint(0, 0), QPoint(0, dy), Qt.MouseButton.NoButton,
                                       Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        self.canvas.wheelEvent(wheel(-120)); self.assertEqual(self.canvas.zoom, 6)
        for _ in range(6):
            self.canvas.wheelEvent(wheel(-120))
        self.assertEqual(self.canvas.zoom, 2); self.assertFalse(zoom_out.isEnabled()); self.assertTrue(zoom_in.isEnabled())
        self.canvas.wheelEvent(wheel(120)); self.assertEqual(self.canvas.zoom, 3)
        self.assertEqual([region.next_zoom(value, step) for value, step in ((2, -1), (8, 1), (5, 1))], [2, 8, 4])

    def test_magnifier_sits_beside_the_pointer_and_shows_the_spot_enlarged(self):
        geometry = region.loupe_geometry(QPointF(250, 100), QSize(500, 200), QRectF(50, 0, 400, 200), QSize(400, 200), 3, 150)
        self.assertEqual(geometry, (QRectF(175, 75, 50, 50), QRectF(270, 0, 150, 150)))
        source, target = region.loupe_geometry(QPointF(440, 190), QSize(500, 200), QRectF(50, 0, 400, 200), QSize(400, 200), 2, 150)
        self.assertEqual(target, QRectF(440 - 20 - 150, 190 - 20 - 150, 150, 150), 'near the right and bottom edges it moves to the other side')
        self.assertIsNone(region.loupe_geometry(QPointF(10, 10), QSize(500, 200), QRectF(50, 0, 400, 200), QSize(400, 200), 3))
        self.canvas.hover = QPointF(250, 100)  # on the red and blue border of the image
        shot = self.canvas.grab().toImage()
        self.assertEqual(shot.pixelColor(290, 70), QColor('red')); self.assertEqual(shot.pixelColor(400, 70), QColor('blue'))
        self.canvas.leaveEvent(QEvent(QEvent.Type.Leave))
        self.assertIsNone(self.canvas.hover)
        self.assertEqual(self.canvas.grab().toImage().pixelColor(290, 70), QColor('blue'), 'without the pointer the image itself shows')

    def test_dialog_has_the_tools_and_returns_the_last_drag(self):
        def run(dialog, parent):
            canvas = next(widget for widget in dialog.findChildren(QWidget) if isinstance(widget, region.RegionCanvas))
            ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
            canvas.resize(400, 200)
            self.assertIsNotNone(dialog.findChild(QPushButton, 'region-reset'))
            self.assertFalse(ok.isEnabled())
            canvas.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, 10, 10))
            canvas.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, 110, 110, Qt.MouseButton.NoButton))
            canvas.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, 20, 30))
            canvas.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, 220, 130, Qt.MouseButton.NoButton))
            self.assertTrue(ok.isEnabled())
            return QDialog.DialogCode.Accepted
        with patch.object(region._inline, 'exec_dialog', run):
            self.assertEqual(region.choose_region(self.image), [20, 30, 200, 100])


if __name__ == '__main__':
    unittest.main()
