"""Native monitor response boundaries (no sockets or real image sources)."""
import importlib.util
from pathlib import Path
import unittest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

spec=importlib.util.spec_from_file_location('monitor',Path(__file__).resolve().parents[2]/'deploy/desktop_preview/monitor_api.py')
monitor=importlib.util.module_from_spec(spec);spec.loader.exec_module(monitor)

class MonitorTests(unittest.TestCase):
    def test_camera_metadata_requires_advertised_map(self):
        for value in (None,[],{'cams':None}):
            with self.assertRaises(ValueError):monitor.camera_map(value)
        self.assertEqual(monitor.camera_map({'cams':{'':{},'broken':None,'empty':{}}}),{'empty':{'frame_age':None,'pipeline':{}}})

    def test_frame_age_never_converts_invalid_values_to_fresh(self):
        for age in (True,'0',float('inf'),float('nan'),-1,None):
            self.assertIsNone(monitor.camera_map({'cams':{'cam':{'frame_age':age}}})['cam']['frame_age'])
        self.assertEqual(monitor.camera_map({'cams':{'cam':{'frame_age':0}}})['cam']['frame_age'],0)

    def test_only_decodable_jpeg_is_exposed_to_renderer(self):
        for body in (b'',b'{}',b'\xff\xd8bad',b'not jpeg'):
            self.assertIsNone(monitor.jpeg_url(body))
        img=QImage(40,20,QImage.Format.Format_RGB32);img.fill(0xff884422)
        buffer=QBuffer();buffer.open(QIODevice.OpenModeFlag.WriteOnly);img.save(buffer,'JPEG')
        self.assertTrue(monitor.jpeg_url(bytes(buffer.data())).startswith('data:image/jpeg;base64,'))

if __name__=='__main__':unittest.main()
