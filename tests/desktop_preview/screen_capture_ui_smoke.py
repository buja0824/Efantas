"""Capture only our synthetic native window; decode moving frames with the PC's OpenCV.

No screen recording, API calls, deployment or real user-window content in artifacts.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtMultimedia import QWindowCapture
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('capture',ROOT/'deploy/desktop_preview/screen_capture.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def main():
 p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--opencv-python',default=sys.executable,help='Python with OpenCV installed (default: current interpreter)');p.add_argument('--model-manifest',type=Path);args=p.parse_args()
 args.out.mkdir(parents=True,exist_ok=True);app=QApplication([])
 window=QLabel('EFANTAS SYNTHETIC CAPTURE FIXTURE');window.setWindowTitle('Efantas Capture Test Fixture');window.resize(640,360);window.setStyleSheet('background:#ff0000;color:white;font-size:24px;');window.show()
 capture=m.ScreenCapture();checks=[];consumer=None
 def check(name,value):
  checks.append({'name':name,'ok':bool(value)})
  if not value:raise AssertionError(name)
 try:
  QTest.qWait(600)
  target=next((w for w in QWindowCapture.capturableWindows() if w.description()=='Efantas Capture Test Fixture'),None)
  check('native test window is selectable',target is not None)
  capture.start('window',target,fps=5)
  for _ in range(200):
   if capture.frames:break
   QTest.qWait(50)
  check('Qt native capture produces first frame',capture.frames>0)
  url=capture.stream.url
  code="""import cv2,json,sys,time
cap=cv2.VideoCapture(sys.argv[1]);samples=[];start=time.monotonic()
for i in range(15):
 ok,frame=cap.read()
 if not ok:break
 samples.append([round(float(x),1) for x in frame.mean(axis=(0,1))])
cap.release()
print(json.dumps({'frames':len(samples),'changed':bool(samples and max(x[0] for x in samples)-min(x[0] for x in samples)>40),'width':int(frame.shape[1]) if samples else 0,'seconds':round(time.monotonic()-start,2)}))
"""
  consumer=subprocess.Popen([args.opencv_python,'-c',code,url],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
  started=time.monotonic();changed=False
  while consumer.poll() is None and time.monotonic()-started<18:
   if time.monotonic()-started>.9 and not changed:
    window.setStyleSheet('background:#0000ff;color:white;font-size:24px;');changed=True
   QTest.qWait(40)
  if consumer.poll() is None:consumer.terminate();raise AssertionError('OpenCV consumer timed out')
  stdout,stderr=consumer.communicate(timeout=2)
  result=json.loads(stdout.strip().splitlines()[-1]);check('existing OpenCV transport reads changing live frames',consumer.returncode==0 and result['frames']==15 and result['changed'])
  check('capture output is bounded to 1280 pixels',result['width']<=1280)
  if args.model_manifest:
   code='''import cv2,json,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[3])
from rtdetr_detector import RTDETRDetector
manifest=Path(sys.argv[2]);row=json.loads(manifest.read_text())['layers']['detector']
model=RTDETRDetector(str(manifest.parent/row['engine']),input_hw=tuple(row['input_hw']),classes=row['classes'],normalize=row['normalize'])
cap=cv2.VideoCapture(sys.argv[1]);counts=[];elapsed=[]
for i in range(3):
 ok,frame=cap.read()
 if not ok:break
 start=time.monotonic();detections=model.detect(frame);elapsed.append(round((time.monotonic()-start)*1000,2));counts.append(len(detections))
 assert all(len(d['bbox'])==4 and 0<=d['confidence']<=1 for d in detections)
cap.release()
print(json.dumps({'model':row['card_id'],'frames':len(counts),'detections':counts,'inference_ms':elapsed}))
'''
   consumer=subprocess.Popen([args.opencv_python,'-c',code,url,str(args.model_manifest),str(ROOT/'deploy/jetson_active')],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
   started=time.monotonic()
   while consumer.poll() is None and time.monotonic()-started<40:QTest.qWait(40)
   if consumer.poll() is None:consumer.terminate();raise AssertionError('CV model timed out')
   stdout,stderr=consumer.communicate(timeout=3)
   if consumer.returncode:raise AssertionError('CV subprocess failed: '+stderr[-300:])
   inference=json.loads(stdout.strip().splitlines()[-1]);check('installed RT-DETR runs on three captured frames',inference['frames']==3)
   (args.out/'inference.json').write_text(json.dumps(inference,ensure_ascii=False,indent=2)+'\n')
  capture.stopCapture();check('stop clears frame memory and loopback listener',not capture.active and capture.latest is None)
 except Exception as e:checks.append({'name':'harness','ok':False,'error':str(e)})
 finally:
  if consumer and consumer.poll() is None:consumer.terminate();consumer.wait(timeout=3)
  capture.close();window.close();QTest.qWait(100)
 report={'passed':all(c['ok'] for c in checks),'checks':checks,'recording':False,'external_api_calls':False,'model_inference':bool(args.model_manifest)}
 (args.out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(report,ensure_ascii=False))
 return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
