"""Validate the native adapter's explicit endpoint boundary without any network."""
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('read_api', ROOT / 'deploy/desktop_preview/read_api.py')
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


class EndpointTest(unittest.TestCase):
    def test_face_blur_errors_are_bounded_and_never_contain_a_replacement_image(self):
        for envelope in (False, True):
            for reason in ('models_missing', 'anonymized_copy_missing', 'processing_failed'):
                error={'code':'face_safe_unavailable','details':{'reason':reason,'original_returned':False}}
                if not envelope:error={'code':'face_safe_unavailable','reason':reason}
                info,image=api.thumbnail_image(json.dumps({'error':error} if envelope else error).encode(),409,{})
                self.assertEqual(info,{'state':'blocked','code':'face_safe_unavailable','reason':reason})
                self.assertEqual(image,'')

    def test_valid_legacy_jpeg_has_only_recognized_processing_metadata(self):
        from PySide6.QtCore import QBuffer,QIODevice
        from PySide6.QtGui import QImage
        image=QImage(20,20,QImage.Format.Format_RGB32);image.fill(0x771122)
        out=QBuffer();out.open(QIODevice.OpenModeFlag.WriteOnly);image.save(out,'JPEG');raw=bytes(out.data())
        info,encoded=api.thumbnail_image(raw,200,{'x-efantas-face-blur':'partial','x-efantas-face-blur-rule':'app_general'})
        self.assertEqual(info['face_blur'],{'blur':'partial','rule':'app_general'});self.assertTrue(encoded.startswith('data:image/jpeg;base64,'))
        self.assertEqual(api.thumbnail_image(raw,200,{'x-efantas-face-blur':'all'}),({'state':'missing'},''))
        self.assertEqual(api.thumbnail_image(b'\xff\xd8\xffnot-a-jpeg',200,{}),({'state':'missing'},''))

    def test_legacy_flat_diagnostic_sentence_does_not_hide_a_known_blur_refusal(self):
        for reason in ('models_missing', 'anonymized_copy_missing', 'processing_failed', '<untrusted>'):
            packet = {'error': '<script>server diagnostic</script>', 'code': 'face_safe_unavailable',
                      'reason': reason, 'original_returned': False}
            info, image = api.thumbnail_image(json.dumps(packet).encode(), 409, {})
            self.assertEqual(info, {'state': 'blocked', 'code': 'face_safe_unavailable',
                                    'reason': 'unknown' if reason == '<untrusted>' else reason})
            self.assertEqual(image, '')
        for packet in ([], None, {'error': 'not found'}, {'error': [], 'code': 'other'},
                       {'error': {'code': 'other'}, 'code': 'face_safe_unavailable'}):
            self.assertEqual(api.thumbnail_image(json.dumps(packet).encode(), 409, {}), ({'state': 'missing'}, ''))

    def test_explicit_loopback_origin(self):
        for value, expected in [('http://127.0.0.1:8792/', 'http://127.0.0.1:8792'),
                                ('http://localhost', 'http://localhost:80'), ('http://[::1]:8792', 'http://[::1]:8792')]:
            with self.subTest(value=value):
                self.assertEqual(api.api_origin(value), expected)

    def test_other_destinations_and_embedded_options_are_rejected(self):
        for value in ['https://127.0.0.1', 'file:///tmp/test', 'http://192.168.1.1:8790',
                      'http://user:password@localhost', 'http://localhost/api/home', 'http://localhost?q=1',
                      'http://localhost#test', 'http://127.0.0.1:0', 'http://localhost:65536']:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    api.api_origin(value)


if __name__ == '__main__':
    unittest.main()
