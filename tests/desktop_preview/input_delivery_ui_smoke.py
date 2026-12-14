"""Native picker and streaming multipart upload through real local API handlers."""
import argparse
from contextlib import ExitStack
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import threading
import time
import traceback
from unittest.mock import patch
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from PySide6.QtMultimedia import QMediaDevices
from sample_server import SampleServer, ROOT
from deploy_fixture import seed_deploy

spec=importlib.util.spec_from_file_location('input_host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out',required=True,type=Path);args=ap.parse_args();args.out=args.out.resolve();args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);platform.processor()
    fixture=SampleServer(args.out/'server');seed_deploy(fixture)
    ops=fixture.ops; fixture.inputs_enabled=True; ops.CFG.no_edge=False
    # These unrelated status reads must never probe a real LLM, and this file
    # tests the server-issued input catalog rather than host camera discovery.
    fixture.layer_responses['/api/llm/status']=(200,{'local':{'ready':False},'external':{'configured':False}},0)
    fixture.layer_responses['/api/llm/capabilities']=(200,{},0)
    ops.UPLOAD_DIR=args.out/'uploads'; release=threading.Event();started=threading.Event()
    catalog={'inputs':[{'source_id':'cam:fixture','type':'camera','name':'Fixture Camera','runner_input':'0','available':True}], 'device':'test'}
    ops._device_inputs=lambda refresh=False:catalog
    def upload_run(jid):
        job=ops.UPLOAD_JOBS[jid];started.set();job.update(state='transferring',bytes=10)
        for _ in range(300):
            if job.get('cancel_requested'):
                job.update(state='cancelled');return
            if release.wait(.05):break
        else:job.update(state='failed',error='fixture timeout');return
        source=Path(job['_local']);data=source.read_bytes()
        job.update(state='done',bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),source_id='file:~/uploaded.mp4',runner_input='/fixture/uploaded.mp4')
    ops._upload_run=upload_run
    stream_calls=[]
    def stream_start(body):
        stream_calls.append(body)
        return {'name':body['name'],'host':body['host'],'source_id':'stream:desktop-camera','sdp_path':'/fixture/camera.sdp','alive':True}
    ops._stream_start=stream_start
    ops._stream_stop=lambda name: {'name':name,'alive':False}
    fixture.start()
    isolation=ExitStack()
    isolation.enter_context(patch.object(QMediaDevices,'videoInputs',return_value=[]))
    # A file-picker regression must fail this test rather than wait on a real
    # modal dialog or a filesystem watcher in the developer's environment.
    isolation.enter_context(patch.object(QFileDialog,'getOpenFileName',side_effect=AssertionError('unexpected real file picker')))
    isolation.enter_context(patch.object(QFileDialog,'getSaveFileName',side_effect=AssertionError('unexpected real save picker')))
    window=host.PreviewWindow(args.out/'profile',api_url=f'http://127.0.0.1:{fixture.port}',allow_search=True,allow_model_deploy=True,allow_configuration=True,allow_stop=True)
    window.compatibility_client.close()
    window.show(); checks=[]
    def wait(test,name,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if test():return
            QTest.qWait(50)
        raise TimeoutError(name)
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        if not ok:raise AssertionError(name)
    def js(expression):
        values=[];window.page.runJavaScript(expression,values.append)
        wait(lambda:bool(values),'renderer callback',5)
        return values[0]
    error=None
    try:
        wait(lambda:window.api_client.running and window.api_client.last_success,'API ready')
        wait(lambda:js('!!window.EfantasDesktop?.ready'),'WebChannel ready')
        client=window.source_client
        # Start from the usable app, not merely the first legacy API response.
        # The home page also loads the input catalog asynchronously.
        wait(lambda:client.inline_phase=='ready' and not client.busy,'home input catalog')
        client.choose();wait(lambda:client.dialog is not None,'native picker')
        dialog=client.dialog
        inline=dialog.pick_file.__globals__['_inline']
        check('native catalog shows stable camera ID',bool(dialog.items) and dialog.items[0]['source_id']=='cam:fixture')
        dialog.list.setCurrentRow(0);dialog.picked(dialog.list.item(0));dialog.accept();QTest.qWait(100)
        check('camera selection remembered',client.selection['source_id']=='cam:fixture')
        client.choose();wait(lambda:client.dialog is not None,'file dialog');dialog=client.dialog
        dialog.mode.setCurrentIndex(dialog.mode.findData('file'))
        file=args.out/'sample clip.mp4';file.write_bytes(b'fixture-video-bytes'*50000)
        with patch.object(inline,'get_open_file_name',return_value=(str(file),'')):dialog.pick_file()
        check('file cannot run before delivery',dialog.selection['usable'] is False)
        dialog.upload_button.click();wait(started.is_set,'server accepted multipart')
        check('upload holds workspace switch',bool(window.connection_blocker()))
        wait(lambda:client.transfer.receipt.get('job_id'),'job identity')
        client.transfer.refresh();QTest.qWait(250)
        check('upload not prematurely selected',client.selection['source_id']=='cam:fixture')
        release.set();wait(lambda:not client.transfer.busy,'hash verification result')
        check('completed source ready',client.selection['source_id']=='file:~/uploaded.mp4' and client.selection['usable'])
        check('server received exact streamed bytes',client.transfer.state['sha256']==hashlib.sha256(file.read_bytes()).hexdigest())
        check('unsafe original basename normalized',next(iter(ops.UPLOAD_JOBS.values()))['name']=='sample_clip.mp4')
        dialog.grab().save(str(args.out/'upload-complete.png'));dialog.reject();QTest.qWait(100)
        release.clear();started.clear();client.choose();wait(lambda:client.dialog is not None,'cancel picker');dialog=client.dialog
        dialog.mode.setCurrentIndex(dialog.mode.findData('file'))
        file2=args.out/'cancel.mp4';file2.write_bytes(b'cancel'*100000)
        with patch.object(inline,'get_open_file_name',return_value=(str(file2),'')):dialog.pick_file()
        dialog.upload_button.click();wait(lambda:client.transfer.receipt.get('job_id') and started.is_set(),'cancel job accepted')
        client.cancelUpload();wait(lambda:not client.transfer.busy,'server cancellation')
        check('cancellation is final server receipt',client.transfer.state['state']=='cancelled')
        check('cancelled upload never replaces input',client.selection['source_id']=='file:~/uploaded.mp4')
        dialog.runtime={'runtime':{'host':'local'}}
        dialog.mode.setCurrentIndex(dialog.mode.findData('node'));dialog.node_host.setText('tester@camera')
        with patch.object(inline,'question',return_value=QMessageBox.StandardButton.Yes):dialog.node_start.click()
        wait(lambda:not client.node_busy,'camera node receipt')
        check('camera node uses server-issued input',client.selection['source_id']=='stream:desktop-camera' and client.selection['usable'])
        check('camera node sends fixed name and entered host',stream_calls==[{'action':'start','name':'desktop-camera','host':'tester@camera'}])
        with patch.object(inline,'question',return_value=QMessageBox.StandardButton.Yes):dialog.node_stop.click()
        wait(lambda:not client.node_busy,'camera node stop')
        check('stopped camera node no longer selected for execution',not client.selection['usable'])
        exported=args.out/'connection.json'
        with patch.object(inline,'get_save_file_name',return_value=(str(exported),'')):
            client.exportConnection();wait(exported.exists,'connection export')
        descriptor=json.loads(exported.read_text())
        check('connection descriptor saved in importable format',descriptor['format']=='efantas-connection-v1')
        check('choosing and delivering inputs never starts analysis',not any(method=='POST' and path in ('/api/search','/api/v1/tasks','/api/v1/plans','/api/v1/runs') for method,path in fixture.requests))
        check('no renderer errors',not window.page.console_errors)
    except Exception as e:
        error=str(e);checks.append({'name':'harness','ok':False,'error':error})
        (args.out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
        if window.source_client.dialog:
            dialog=window.source_client.dialog
            (args.out/'picker-state.json').write_text(json.dumps({'mode':dialog.mode.currentData(),'catalog':dialog.catalog,'items':dialog.items,'requests':fixture.requests},ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        release.set();window.exit_approved=True;window.close();fixture.stop();isolation.close()
    result={'passed':all(c['ok'] for c in checks),'checks':checks}
    (args.out/'input-delivery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
    return 0 if result['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
