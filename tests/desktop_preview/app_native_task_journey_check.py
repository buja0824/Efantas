"""Opt-in app-native checks against a running same-PC Task server.

Uses the public CC0 street fixture and a synthetic text image, never a real
desktop or camera frame. Does not change models, download files or call a paid
provider. Only the capture session created here is stopped at the end.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'app_native_task_journey_check.json').read_text(encoding='utf-8'))


import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import requests
from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QEvent, QIODevice
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

from deploy.desktop_preview.photo_tasks import PhotoTasks, make_task


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--server', required=True)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--interpret', action='store_true', help='Also exercise the existing local LLM without changing its model')
    args = parser.parse_args()
    app = QApplication.instance() or QApplication([])
    records = []
    active = None
    ingest_thread = None
    stop = threading.Event()
    session = requests.Session()
    session.trust_env = False

    def rpc(method, route, **kwargs):
        response = session.request(method, args.server.rstrip('/') + route, timeout=30, **kwargs)
        response.raise_for_status()
        return response.json()['data']

    def check(name, valid, **detail):
        records.append({'name': name, 'passed': bool(valid), **detail})
        if not valid:
            raise AssertionError(name)

    def wait(condition, name, seconds=120):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if condition():
                return
            if client.state.get('error'):
                raise AssertionError(name + ': ' + str(client.state['error'].get('code')))
            time.sleep(.015)
        raise AssertionError(name + ': timeout')

    def render(state):
        code = "const u=require('./deploy/ops_web/static/desktop/photo-tasks.js');let b='';process.stdin.on('data',v=>b+=v);process.stdin.on('end',()=>{const s=JSON.parse(b);process.stdout.write(JSON.stringify({answer:u.renderAnswer(s,'beginner'),result:u.renderResult(s),video:u.videoRun(s)}))});"
        result = subprocess.run(['node', '-e', code], cwd=ROOT, input=json.dumps(state), text=True, capture_output=True, check=True)
        return json.loads(result.stdout)

    def run_current_task():
        client.confirmTask()
        wait(lambda: client.state['plan'] is not None and not client.busy, 'plan')
        check('Actual plan readiness', client.state['plan']['readiness']['state'] == 'ready')
        client.confirmPlan()
        client.startRun()
        wait(lambda: client.state['run'] is not None and client.state['run']['state'] in ('succeeded', 'failed', 'cancelled', 'interrupted'), 'run')
        check('Actual execution completes', client.state['run']['state'] == 'succeeded')
        wait(lambda: not client.busy, 'run receive')
        wait(lambda: bool(client.state['evidence']), 'evidence metadata')
        image = next((item for item in client.state['evidence'] if item['kind'] == 'overlay'), client.state['evidence'][0])
        client.loadEvidence(image['evidence_id'])
        wait(lambda: image['evidence_id'] in client.state['images'], 'native evidence image')
        check('Evidence JPEG is loaded from the same run', len(client.state['images'][image['evidence_id']]) > 100)
        return json.loads(client.getState())

    def run_form(form):
        client.submitForm(json.dumps(form))
        wait(lambda: client.state['task'] is not None and not client.busy, 'task save')
        return run_current_task()

    with tempfile.TemporaryDirectory(prefix='efantas-task-journey-') as data_dir:
        client = PhotoTasks(SimpleNamespace(origin=args.server, identity='app-native-task-check', transport_available=True), data_dir, allow_search=True)
        try:
            client.refresh()
            wait(lambda: client.state['connection'] == 'ready', 'capabilities')
            client.watch(True)
            check('New server OCR capability', isinstance(client.state['capabilities'].get('reading'), dict))
            client.registerServerPath(str(args.image.resolve()))
            wait(lambda: client.state['input'] is not None and not client.busy, 'public image')
            state = run_form({'kind': 'reading'})
            texts = [item for item in state['run']['result']['data']['items'] if item['kind'] == 'text']
            check('Actual OCR output from the public street photo', len(texts) > 0, text_rows=len(texts), readable_rows=sum(item.get('status') == 'read' for item in texts))
            view = render(state)
            check('Photo OCR appears as a list of text lines', _KO['text_001'] in view['result'] and _KO['text_002'] not in view['result'])

            if args.interpret:
                client.submitTextWithProfile(_KO['text_003'], 'local')
                wait(lambda: (client.state['task'] is not None or client.state['clarification'] is not None) and not client.busy, 'local outfit interpretation', 420)
                conditions = (client.state['task'] or {}).get('conditions', [])
                preserved = {'headwear.type', 'headwear.color', 'outerwear.color', 'outerwear.material'} <= {item.get('attribute') for item in conditions}
                refusal = any(reason.get('code') == 'interpretation_incomplete' for reason in (client.state.get('readiness') or {}).get('reasons', []))
                check('Local interpretation preserves four conditions or stops with an omission explanation', preserved or refusal, preserved=preserved, explicit_stop=refusal)
                original_request = _KO['text_004']
                client.submitTextWithProfile(original_request, 'local')
                wait(lambda: (client.state['task'] is not None or client.state['clarification'] is not None) and not client.busy, 'local limited request', 420)
                check('Unsupported relations prompt clarification separately from ambiguity', client.state['task'] is None and client.state['clarification'] is not None and any(reason.get('code') == 'inexpressible_request' for reason in client.state['readiness']['reasons']))
                options = client.state['clarification'].get('options', [])
                check('A request excluding limitations is sent only after the user chooses an answer', bool(options) and isinstance(options[0], str))
                client.submitClarificationWithProfile(original_request, options[0], 'local')
                wait(lambda: client.state['task'] is not None and not client.busy, 'local clarification reply', 420)
                check('Original sentence is retained and excluded relation is recorded', client.state['request_text'] == original_request and bool(client.state['interpretation'].get('unexpressed')))
                limited_state = run_current_task()
                check('Results excluding limitations display the analysis scope beside the answer', _KO['text_005'] in render(limited_state)['answer'] and _KO['text_006'] in render(limited_state)['answer'])

            sid = client.state['server_instance_id']
            created = rpc('POST', '/api/v1/sessions', json={'kind': 'screen', 'source': {'from': 'app', 'label': 'Synthetic app contract check', 'mode': 'window'}, 'fps': 5, 'buffer_s': 15, 'consent': {'capture': True}, 'command_id': 'cmd_' + uuid4().hex, 'expected_server_instance_id': sid})
            active, ingest = created['session'], created['ingest']
            original = args.image.read_bytes()
            canvas = QImage(1280, 720, QImage.Format.Format_RGB888)
            canvas.fill(QColor('white'))
            painter = QPainter(canvas)
            painter.setFont(QFont('DejaVu Sans', 60))
            painter.setPen(QColor('black'))
            painter.drawText(100, 300, 'EXIT 24 HOURS')
            painter.end()
            encoded = QByteArray()
            buffer = QBuffer(encoded)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            canvas.save(buffer, 'JPEG', 95)
            buffer.close()
            synthetic = bytes(encoded)
            current = [original]

            def supply():
                sender = requests.Session()
                sender.trust_env = False
                try:
                    while not stop.is_set():
                        response = sender.post(args.server.rstrip('/') + ingest['path'], data=current[0], headers={'Content-Type': 'image/jpeg', ingest['token_header']: ingest['token']}, timeout=10)
                        response.raise_for_status()
                        stop.wait(.25)
                finally:
                    sender.close()

            ingest_thread = threading.Thread(target=supply, daemon=True)
            ingest_thread.start()
            time.sleep(1.4)
            live = rpc('GET', '/api/v1/sessions/' + active['session_id'])['session']
            check('App-supplied public frame is received', live['state'] == 'active')
            client._remember_session(live)
            client.selectSessionInput()
            wait(lambda: client.state['input'].get('kind') == 'screen' and not client.busy, 'live input')
            state = run_form({'kind': 'video', 'target': 'person', 'action': 'count', 'scope': 'frame'})
            frames = [item['frame_ref'] for item in state['run']['result']['data']['items'] if item.get('frame_ref')]
            check('Current scene has an actual nonzero session frame and capture time', bool(frames) and all(frame['frame_index'] > 0 and frame.get('captured_at') for frame in frames), nonzero_frame=bool(frames) and frames[0]['frame_index'] > 0)
            view = render(state)
            check('Current scene is not classified as video tracking', view['video'] is False)
            check('Current scene shows evidence, object list, and capture time', '<img ' in view['answer'] and _KO['text_007'] in view['answer'] and _KO['text_008'] in view['answer'] and _KO['text_009'] in view['result'])

            current[0] = synthetic
            time.sleep(1.4)
            state = run_form({'kind': 'reading', 'scope': 'frame'})
            texts = [item for item in state['run']['result']['data']['items'] if item['kind'] == 'text']
            check('Actual OCR on live synthetic text', any('EXIT' in item.get('text', '') for item in texts), text_rows=len(texts))
            view = render(state)
            check('Live text lines and frame information are displayed separately', _KO['text_001'] in view['result'] and 'EXIT' in view['result'] and _KO['text_002'] not in view['result'] and view['video'] is False)

            form = {'kind': 'attributes', 'target': 'person', 'action': 'find', 'conditions': [{'attribute': attribute, 'operator': 'equals', 'value': value} for attribute, value in [('headwear.type', 'beanie'), ('headwear.color', 'red'), ('outerwear.material', 'leather'), ('outerwear.color', 'black')]]}
            task = make_task(client.state['input']['input_id'], form, client.state['capabilities'], input_kind='screen')
            stored = rpc('POST', '/api/v1/tasks', json={'task_spec': task})
            check('New server accepts all four form conditions', len(stored['task']['conditions']) == 4)
        except Exception as error:
            records.append({'name': _KO['text_010'], 'passed': False, 'error': type(error).__name__ + ': ' + str(error)[:200]})
        finally:
            stop.set()
            if ingest_thread:
                ingest_thread.join(12)
            if active:
                try:
                    # No user sessions are enumerated or stopped.
                    rpc('POST', '/api/v1/sessions/' + active['session_id'] + '/stop', json={'command_id': 'cmd_' + uuid4().hex, 'expected_server_instance_id': client.state['server_instance_id']})
                    check('Only the created synthetic session is closed', True)
                except Exception:
                    check('Created synthetic session is closed', False)
            client.close()
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            session.close()
    report = {'passed': all(row['passed'] for row in records), 'scope': 'native transport + actual local server + actual response renderer; no physical camera/window or paid API', 'checks': records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(records), 'failures': [row for row in records if not row['passed']]}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
