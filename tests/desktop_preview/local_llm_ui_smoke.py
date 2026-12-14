"""Actual Qt shell/native bridge against a synthetic HTTP LLM installer.

No model downloads, inference, keys, production server, or external requests.
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu --no-sandbox' \
  python tests/desktop_preview/local_llm_ui_smoke.py --out /tmp/local-llm-ui
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'local_llm_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from photo_tasks_fixture import PhotoFixture, ROOT


class Fixture(PhotoFixture):
    def __init__(self):
        super().__init__(b'')
        model = {'id': 'fixture-small', 'title': _KO['text_001'], 'hf_id': 'fixture/model',
                 'file': 'fixture.gguf', 'quant': 'Q4_K_M', 'size_mb': 1200, 'license': 'Apache-2.0',
                 'installed': False, 'active': False,
                 'fit': {'verdict': 'gpu', 'label': _KO['text_002'], 'disk_ok': True,
                         'disk_need_mb': 1800, 'need_ram_mb': 2048, 'need_vram_mb': 1536},
                 'measured': {'date': 'synthetic', 'device': 'UI fixture GPU', 'tokens_per_s': 30,
                              'interpret': {'passed': 15, 'total': 15, 'avg_s': 1.2}}}
        self.overview = {'server': {'instance_id': self.server_id, 'started_at': 'fixture-start'},
                         'mode': 'pc_local', 'install_supported': True, 'external_llm_configured': False,
                         'hardware': {'os': 'Linux', 'arch': 'x86_64', 'cpu_threads': 8,
                                      'ram_mb': 32000, 'ram_available_mb': 24000, 'disk_free_mb': 120000,
                                      'gpus': [{'name': 'UI fixture GPU', 'vram_mb': 16000, 'used_mb': 2000}]},
                         'runtime': {'installed': None, 'variant': 'fixture', 'tag': 'fixture-build',
                                     'download_mb': 400, 'license': 'MIT'},
                         'recommended': {'id': model['id'], 'why': _KO['text_003']},
                         'models': [model, {**deepcopy(model), 'id': 'fixture-large',
                                           'fit': {**model['fit'], 'verdict': 'too_big'}},
                                    {**deepcopy(model), 'id': 'fixture-old', 'installed': True}]}
        self.job = {'running': False}
        self.receipt = None

    def identity(self, body, kind):
        request = {key: value for key, value in body.items() if key != 'command_id'}
        signature = hashlib.sha256(json.dumps({'kind': kind, 'device': 'fixture-device', **request}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
        return {'server_instance_id': self.server_id, 'request': request, 'fingerprint': signature}

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if path.startswith('/api/llm/local') or path.startswith('/api/device/command/') or path in ('/api/device/job', '/api/device/job/cancel'):
            body = json.loads(raw) if raw else {}
            self.requests.append({'method': method, 'path': path, 'body': body})
            if path == '/api/llm/local':
                return 200, deepcopy(self.overview)
            if path == '/api/device/job':
                return 200, {'job': deepcopy(self.job), 'lines': [_KO['text_004']]}
            if path.startswith('/api/device/command/'):
                return (200, deepcopy(self.receipt)) if self.receipt else (404, {'known': False})
            if path == '/api/llm/local/install':
                cid = body['command_id']
                self.job = {'kind': 'local_llm', 'running': True, 'command_id': cid, 'stage': 'download',
                            'progress': {'stage': 'download', 'label': 'fixture.gguf', 'pct': 42,
                                         'done_mb': 504, 'total_mb': 1200, 'rate_mb_s': 10, 'eta_s': 70}}
                self.receipt = {'command_id': cid, 'known': True, 'kind': 'local_llm_install',
                                'state': 'in_progress', 'saved': False, **self.identity(body, 'local_llm_install')}
                return 202, {'command_id': cid, 'state': 'in_progress', 'kind': 'local_llm', 'ok': True}
            if path == '/api/device/job/cancel':
                assert body['command_id'] == self.job['command_id']
                self.job.update(running=False, cancel_requested=True)
                self.receipt.update(state='cancelled', saved=False, partial={'note': 'fixture cancellation'})
                return 200, {'command_id': body['command_id'], 'state': 'cancel_requested'}
            if path == '/api/llm/local/remove':
                selected = next(m for m in self.overview['models'] if m['id'] == body['model'])
                assert not selected['active']
                selected['installed'] = False
                result = {'ok': True, 'id': selected['id'], 'freed_mb': 0, 'links_removed': ['fixture.gguf']}
                self.receipt = {**result, 'command_id': body['command_id'], 'known': True, 'kind': 'local_llm_remove',
                                'state': 'done', 'saved': True, 'target': self.overview['mode'], **self.identity(body, 'local_llm_remove')}
                return 200, result
        return super().dispatch(method, target, headers, raw)

    def finish(self):
        self.job['running'] = False
        self.overview['models'][0].update(installed=True, active=True)
        self.receipt.update(state='done', saved=True, ok=True,
                            result={'model': 'fixture-small', 'title': _KO['text_001'], 'license': 'Apache-2.0',
                                    'applied': {'target': 'pc_local', 'verified': {'tokens_per_s': 30}},
                                    'quick_check': {'passed': 2, 'total': 3,
                                                    'rows': [{'text': 'fixture pass', 'pass': True, 'seconds': 1},
                                                             {'text': 'fixture fail', 'pass': False, 'seconds': 2,
                                                              'why': _KO['text_005']}]}})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-local-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    fixture = Fixture().start()
    spec = importlib.util.spec_from_file_location('local_ui_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin, allow_model_deploy=True)
    window.compatibility_client.close()
    window.show()
    checks, approvals = [], []
    completed = False
    approve = {'answer': QMessageBox.StandardButton.No}
    timer = QTimer()
    def answer_dialog():
        dialog = app.activeModalWidget()
        if dialog is None and window.inline_host.entries:
            dialog = window.inline_host.entries[-1]['dialog']
        if isinstance(dialog, QMessageBox):
            approvals.append(dialog.text())
            dialog.done(approve['answer'])
    timer.timeout.connect(answer_dialog)
    timer.start(40)
    def wait(predicate, seconds=20):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if predicate(): return
            QTest.qWait(40)
        raise AssertionError('UI condition timed out')
    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{' + source + '})())', values.append)
        wait(lambda: bool(values), 5)
        return json.loads(values[0]) if values[0] else None
    def click(selector):
        assert js('const e=document.querySelector('+json.dumps(selector)+');if(!e||e.disabled)return false;e.click();return true'), selector
    def state(): return json.loads(window.local_llm_client.getState())
    def check(name, ok):
        checks.append({'name': name, 'ok': bool(ok)})
        if not ok: raise AssertionError(name)
    def refresh():
        window.local_llm_client.refresh()
        wait(lambda: not window.local_llm_client._refreshing and not window.local_llm_client._pending)
        QTest.qWait(50)
    try:
        wait(lambda: js('return !!window.EfantasDesktop?.ready'))
        js("location.hash='settings';return true")
        wait(lambda: state()['connection'] == 'ready' and js('return !!document.querySelector("[data-local-model]")'))
        check('opening settings only reads catalog and jobs', not any(r['method']=='POST' for r in fixture.requests))
        for role in ('beginner', 'general', 'developer', 'researcher'):
            click('#workspace-mode input[value="'+role+'"]')
            wait(lambda: js('return !!document.querySelector("#local-llm")'))
            check(role+' local LLM panel', js(('return document.querySelector("#local-llm").textContent.includes(' + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ')')))
        check('oversized model disabled', js('return document.querySelector("[data-local-llm=install][data-model-id=fixture-large]").disabled'))
        click('[data-local-llm=install][data-model-id=fixture-small]')
        wait(lambda: bool(approvals) and not state()['busy'])
        check('native refusal sends no POST', fixture.post_count('/api/llm/local/install') == 0)
        check('native approval explains scope license and size', all(s in approvals[-1] for s in ('1200', '400', 'Apache-2.0', 'MIT', _KO['text_007'])))
        approve['answer'] = QMessageBox.StandardButton.Yes
        click('[data-local-llm=install][data-model-id=fixture-small]')
        wait(lambda: state()['can_cancel'])
        check('one POST and progress visible', fixture.post_count('/api/llm/local/install')==1 and js('return document.querySelector("#local-llm progress").value===42'))
        window.lifecycle.requestExit()
        check('exit explains server-side pending installation', window.lifecycle.local_llm_dialog is not None)
        window.lifecycle.minimize()
        check('minimize does not cancel installation', window.isMinimized() and fixture.post_count('/api/device/job/cancel')==0)
        window.showNormal()
        js("location.hash='home';return true")
        fixture.finish()
        refresh()
        wait(lambda: not state()['unresolved'])
        check('receipt resolves while another route is open', state()['result']['model']=='fixture-small')
        js("location.hash='settings';return true")
        wait(lambda: js('return document.querySelector("#local-llm").textContent.includes("2 / 3")'))
        check('partial quick check not called fully passed', js(('return document.querySelector("#local-llm").textContent.includes(' + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ')')))
        check('active model cannot be removed', js('return document.querySelector("[data-local-llm=remove][data-model-id=fixture-small]").disabled'))
        click('[data-local-llm=remove][data-model-id=fixture-old]')
        wait(lambda: bool(state()['removal']) and not state()['busy'])
        check('hardlink removal does not claim file size freed', state()['removal']['freed_mb']==0 and js('return document.querySelector("#local-llm").textContent.includes("0 MB")'))
        click('[data-local-llm=install][data-model-id=fixture-small]')
        wait(lambda: state()['can_cancel'])
        click('[data-local-llm=cancel]')
        wait(lambda: not state()['unresolved'])
        check('cancel bound to current command', fixture.post_count('/api/device/job/cancel')==1 and state()['receipt']['state']=='cancelled')
        check('no unsupported rollback promise', state()['rollback']=='unconfirmed')
        fixture.overview.update(mode='sample', install_supported=False)
        refresh()
        check('sample listing cannot write', js('return [...document.querySelectorAll("[data-local-llm=install]")].every(e=>e.disabled)'))
        fixture.overview.update(mode='remote_device', install_supported=True)
        window.local_llm_client.allow_deploy = False
        refresh()
        check('read-only connection disables remote install', not state()['can_write'] and js(('return document.querySelector("#local-llm").textContent.includes(' + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ')')))
        window.view.grab().save(str(out / 'local-llm.png'))
        check('renderer no JavaScript errors', not window.page.console_errors)
        check('no external requests', not window.interceptor.blocked)
        completed = True
    finally:
        timer.stop()
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
        summary = {'passed': completed and all(c['ok'] for c in checks), 'synthetic': True, 'checks': checks}
        (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
        print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
