"""Capture permissions, crop isolation, bounded live transport and source lifecycle."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "screen_capture_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from urllib.request import urlopen
from urllib.error import HTTPError
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QImage, QColor, QGuiApplication
from unittest.mock import patch
from PySide6.QtCore import QTimer
ROOT=Path(__file__).resolve().parents[2]
def load(name):
 spec=importlib.util.spec_from_file_location(name,ROOT/'deploy/desktop_preview'/f'{name}.py')
 m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=load('screen_capture')
def signatures(o):
 # the methods of a published object's meta-object: wiring a plain method after the page has subscribed adds one, and the page then stops getting its signals (bridge_slot_signature_test)
 meta=o.metaObject();return [meta.method(i).methodSignature().data().decode() for i in range(meta.methodCount())]
class CaptureTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_only_explicit_local_connection_and_runtime_allow_screen_input(self):
  runtime={'runtime':{'host':'pc-local'}}
  self.assertTrue(m.local_capture_allowed(True,'http://127.0.0.1:8790',runtime))
  for same,url,rt in [(False,'http://127.0.0.1:8790',runtime),(True,'http://10.0.0.2:8790',runtime),(True,'http://127.0.0.1:8790',{'runtime':{'host':'jetson'}}),(True,'http://127.0.0.1:8790',{})]:
   self.assertFalse(m.local_capture_allowed(same,url,rt))
 def test_crop_contains_only_selected_area_and_rejects_invalid_rectangles(self):
  image=QImage(200,100,QImage.Format.Format_RGB32);image.fill(QColor('red'))
  for x in range(100,200):
   for y in range(100):image.setPixelColor(x,y,QColor('blue'))
  result=m.crop_frame(image,(.5,0,.5,1));self.assertEqual(result.size().width(),100);self.assertEqual(result.pixelColor(0,0),QColor('blue'))
  for rect in [(-.1,0,.5,1),(0,0,0,1),(.8,0,.5,1)]:
   with self.assertRaises(ValueError):m.crop_frame(image,rect)
 def test_stream_loopback_capability_and_latest_frame_only(self):
  stream=m.FrameStream();self.addCleanup(stream.close)
  self.assertEqual(stream.server.server_address[0],'127.0.0.1')
  for i in range(40):stream.publish(f'frame{i}'.encode())
  self.assertEqual(stream.jpeg,b'frame39');self.assertEqual(stream.sequence,40)
  with self.assertRaises(HTTPError) as error:urlopen(stream.url.replace(stream.path,'/wrong'),timeout=2)
  self.assertEqual(error.exception.code,404)
  with urlopen(stream.url,timeout=2) as response:
   self.assertEqual(response.headers['Cache-Control'],'no-store')
   self.assertIn(b'frame39',response.read(83))
  stream.publish(b'x'*(2*1024*1024+1));self.assertEqual(stream.sequence,40)
  stream.close();self.assertFalse(stream.thread.is_alive());self.assertEqual(stream.jpeg,b'')
 def test_source_persists_no_capture_url_and_never_resumes_without_consent(self):
  picker=load('source_picker');settings=load('settings');help_module=load('connection_help')
  class Api:
   identity=origin='http://127.0.0.1:8790'
   def _get(self,*args,**kwargs):pass
  with tempfile.TemporaryDirectory() as tmp:
   parent=QWidget();parent.connection_profile={'method':'local'};parent.connection_transport=None;parent.chain_client=SimpleNamespace(allow_search=True)
   c=picker.SourceClient(Api(),Path(tmp)/'source.json',help_module,settings.DesktopSettings(Path(tmp)),parent)
   c.remember({'kind':'screen','label':_KO["text_cab316d035d2"],'source':'http://127.0.0.1:12345/screen/private.mjpg','usable':True})
   text=(Path(tmp)/'source.json').read_text();self.assertNotIn('private',text)
   c.close()
   restored=picker.SourceClient(Api(),Path(tmp)/'source.json',help_module,settings.DesktopSettings(Path(tmp)),parent)
   self.assertFalse(restored.selection['usable']);self.assertNotIn('source',restored.selection);self.assertFalse(restored.capture.active)
   restored.close();parent.close()
 def test_source_is_invalidated_on_disconnect_stop_and_runtime_change(self):
  picker=load('source_picker');settings=load('settings');help_module=load('connection_help')
  class Api:
   identity=origin='http://127.0.0.1:8790'
   runtime={'runtime':{'host':'pc-local'}}
   def _get(self,path,callback,**kwargs):callback(True,json.dumps(self.runtime),200)
  with tempfile.TemporaryDirectory() as tmp:
   parent=QWidget();parent.connection_profile={'method':'local'};parent.connection_transport=None;parent.chain_client=SimpleNamespace(allow_search=True)
   api=Api();c=picker.SourceClient(api,Path(tmp)/'source.json',help_module,settings.DesktopSettings(Path(tmp)),parent)
   self.addCleanup(c.close)
   def ready():
    c.capture.stream=m.FrameStream()
    c.screen_ready({'kind':'screen','label':_KO["text_cab316d035d2"],'source':c.capture.stream.url,'usable':True})
    self.assertTrue(c.selection['usable'])
   ready();c.connection(json.dumps({'status':'disconnected'}));self.assertFalse(c.capture.active);self.assertFalse(c.selection['usable'])
   ready();source=c.selection['source']
   c.observe_screen(json.dumps({'state':{'source':source,'search':{'status':'running'}}}))
   c.remember({'kind':'manual','label':_KO["text_18fe47541c0f"],'source':'next.mp4','usable':True})
   self.assertTrue(c.capture.active)  # Draft input selection does not interrupt the old run.
   c.observe_screen(json.dumps({'state':{'source':'next.mp4','search':{'status':'running'}}}))
   self.assertFalse(c.capture.active);self.assertTrue(c.selection['usable'])
   ready();source=c.selection['source']
   c.observe_screen(json.dumps({'state':{'source':source,'search':{'status':'running'}}}))
   c.observe_screen(json.dumps({'state':{'source':source,'search':{'status':'stopped'}}}))
   self.assertFalse(c.capture.active);self.assertFalse(c.selection['usable'])
   c.capture.stream=m.FrameStream();api.runtime={'runtime':{'host':'jetson'}}
   c.screen_ready({'kind':'screen','label':_KO["text_cab316d035d2"],'source':c.capture.stream.url,'usable':True})
   self.assertFalse(c.capture.active);self.assertFalse(c.selection['usable'])
   c.close();parent.close()
 def test_capture_failure_is_visible_and_allows_retry_from_source_dialog(self):
  picker=load('source_picker');settings=load('settings');help_module=load('connection_help')
  class Api:
   identity=origin='http://127.0.0.1:8790'
   def _get(self,*args,**kwargs):pass
  with tempfile.TemporaryDirectory() as tmp:
   parent=QWidget();parent.connection_profile={'method':'local'};parent.connection_transport=None;parent.chain_client=SimpleNamespace(allow_search=True)
   c=picker.SourceClient(Api(),Path(tmp)/'source.json',help_module,settings.DesktopSettings(Path(tmp)),parent)
   d=picker.SourceDialog({}, {'runtime':{'host':'pc-local'}},help_module,settings.DesktopSettings(Path(tmp)),parent,client=c)
   c.dialog=d;d.mode.setCurrentIndex(d.mode.findData('screen'))
   c.screen_ended(_KO["text_2cde43fa6d16"])
   self.assertEqual(d.status.text(),_KO["text_2cde43fa6d16"]);self.assertTrue(d.screen_button.isEnabled());self.assertFalse(d.screen_stop.isEnabled())
   c.close();parent.close()
 def test_starting_a_capture_adds_no_method_to_the_published_object(self):
  # start() wires the sink and the capture after the page has subscribed; the capture itself is not started here
  c=m.ScreenCapture();self.addCleanup(c.close);before=signatures(c)
  with patch.object(m.QScreenCapture,'start',lambda self:None):c.start('screen',QGuiApplication.primaryScreen())
  self.assertTrue(c.capture is not None);self.assertEqual(signatures(c),before);c.stop('')
  names={signature.split('(')[0] for signature in before}
  self.assertFalse(names&{'received','failed','chosen','tick'},'frame, error, dialog and timer events are not page calls')
 def test_capture_and_transfer_events_are_not_page_calls(self):
  # As Slots the page could call them; a dict Slot called from the page with another type crashes the app.
  picker=load('source_picker');settings=load('settings');help_module=load('connection_help')
  class Api:
   identity=origin='http://127.0.0.1:8790'
   def _get(self,*args,**kwargs):pass
  with tempfile.TemporaryDirectory() as tmp:
   parent=QWidget();parent.connection_profile={'method':'local'};parent.connection_transport=None;parent.chain_client=SimpleNamespace(allow_search=True)
   c=picker.SourceClient(Api(),Path(tmp)/'source.json',help_module,settings.DesktopSettings(Path(tmp)),parent)
   names={signature.split('(')[0] for signature in signatures(c)}
   self.assertFalse(names&{'screen_ready','screen_ended','transfer_changed','uploaded','finished'})
   c.selection={'kind':'screen','label':'screen','usable':True}
   c.capture.ended.emit('stopped');self.assertFalse(c.selection['usable'])
   c.transfer.changed.emit({'message':'sending'});self.assertEqual(c.message,'sending')
   c.close();c.transfer.changed.emit({'message':'late'})
   self.assertEqual(c.message,'sending','a closed client ignores late transfer events')
   parent.close()
 def test_stall_clears_capture_and_marks_source_unusable(self):
  c=m.ScreenCapture();self.addCleanup(c.close)
  c.stream=m.FrameStream();c.frames=1;c.last_frame=0
  ended=[];c.ended.connect(ended.append);c.tick()
  self.assertFalse(c.active);self.assertEqual(len(ended),1)
if __name__=='__main__':unittest.main()
