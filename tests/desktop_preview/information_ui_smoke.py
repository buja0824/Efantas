"""Exercise compact information, experiment navigation and filtered preparation.

Actual Qt controls and local notebooks, synthetic analysis API. The reused
advanced helper exposes controls before clicking; strict scroll accessibility is
covered separately by pane_navigation_ui_smoke.py.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'information_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT
from advanced_audit import Audit


class Fixture(SetupFixture):
    need_llm = False

    def dispatch(self, method, path, headers, body):
        status, response = super().dispatch(method, path, headers, body)
        if self.need_llm and path == '/api/v1/plans' and method == 'POST' and status == 201:
            value = response['data']
            value['plan']['readiness'] = {'state': 'needs_setup', 'reasons': [
                {'code': 'model_missing', 'required_capability': 'llm', 'message': 'Synthetic local LLM preparation required'}]}
            value['readiness'] = deepcopy(value['plan']['readiness'])
            value['plan_sha256'] = hashlib.sha256(json.dumps(value['plan'], ensure_ascii=False).encode()).hexdigest()
            self.plan = deepcopy(value)
        return status, response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor('#234435'))
    source = args.out / 'synthetic.jpg'
    assert image.save(str(source), 'JPEG')
    spec = importlib.util.spec_from_file_location('information_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    fixture = Fixture(source.read_bytes()).start()
    audit, error = None, None
    try:
        audit = Audit(app, host, fixture, args.out / 'researcher', 'researcher', source)
        audit.analysis()
        audit.experiments()
        before = audit.counts()
        audit.check('baseline facts start collapsed', audit.js('return !document.querySelector("[data-experiment-baseline]").open'))
        audit.click('[data-experiment-section=baseline]')
        audit.check('baseline navigation opens the selected baseline, not the hidden new form', audit.js('const e=document.querySelector("[data-experiment-baseline]"),r=e.getBoundingClientRect(),m=document.querySelector("#main").getBoundingClientRect();return e.open&&r.top>=m.top-2&&r.top<m.bottom'))
        audit.click('[data-experiment-section=variant]')
        audit.check('variant navigation shows note-only scope without claiming application', audit.js(('const e=document.querySelector("#experiment-variant"),r=e.getBoundingClientRect(),m=document.querySelector("#main").getBoundingClientRect();return r.top>=m.top-2&&r.top<m.bottom&&document.querySelector(".experiment-local-notice").textContent.includes(' + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ')')))
        audit.screen('variant-note-scope')
        audit.click('[data-experiment-section=compare]')
        audit.check('comparison navigation changes no server run', audit.counts() == before)
        audit.route('task-models')
        audit.check('analysis model title identifies its scope', audit.js(('return document.querySelector("#main h1").textContent===' + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + '')))
        audit.route('models')
        audit.check('device model title identifies a separate scope', audit.js(('return document.querySelector("#main h1").textContent===' + _ko_json.dumps(_KO['text_003'], ensure_ascii=False) + '')))
        audit.route('preparation')
        audit.check('expert model revisions start collapsed while license remains available', audit.js('const e=document.querySelector("details[data-key^=setup-revisions]");return !!e&&!e.open&&document.querySelector(".first-setup-items").textContent.includes("apache-2.0")'))

        audit.route('settings')
        audit.field('#settings-query', 'language')
        audit.check('settings filter initially hides local model preparation', audit.js('return document.querySelector("#local-llm").hidden'))
        fixture.need_llm = True
        audit.route('photo-tasks')
        audit.menu('analysis', 'stage:request')
        audit.field('#photo-request-text', _KO['text_004'])
        audit.click('[data-photo-action=submit-text]')
        audit.wait(lambda: audit.state()['task'] and not audit.state()['busy'])
        audit.click('#photo-confirm-task')
        audit.click('[data-photo-action=confirm-task]')
        audit.wait(lambda: audit.state()['plan'] and not audit.state()['busy'])
        audit.menu('analysis', 'stage:plan')
        (args.out / 'preparation-observation.json').write_text(json.dumps({'state': audit.state(), 'targets':audit.js('return [...document.querySelectorAll("[data-photo-action=open-preparation]")].map(n=>({text:n.textContent,value:n.dataset.value}))')},ensure_ascii=False,indent=2)+'\n')
        audit.click('#photo-plan [data-photo-action=open-preparation][data-value*=llm]')
        audit.wait(lambda: audit.js('const e=document.querySelector("#local-llm");return location.hash==="#settings"&&!!e&&!e.hidden'))
        QTest.qWait(180)
        audit.check('analysis preparation reveals the local-model card through old settings filters', audit.js('const e=document.querySelector("#local-llm"),r=e.getBoundingClientRect(),m=document.querySelector("#main").getBoundingClientRect();return !e.hidden&&EfantasAppSettings.filterSnapshot().query===""&&r.top>=m.top-2&&r.top<m.bottom'))
        audit.check('preparation never downloads or starts a second run', audit.counts()['/api/v1/runs'] == 1 and not any('/setup/prepare' in x['path'] for x in fixture.requests))
        audit.check('outer shell stays fixed', audit.js('return document.querySelector(".ide-work-area").scrollTop===0'))
        audit.check('renderer has no errors', not audit.window.page.console_errors)
        audit.screen('filtered-local-preparation')
    except Exception as exc:
        error = type(exc).__name__ + ': ' + str(exc)
        if audit:
            audit.screen('information-error')
    finally:
        checks = audit.checks if audit else []
        if audit:
            audit.close()
        fixture.close()
    report = {'checks': checks, 'error': error, 'passed': error is None and all(c['ok'] for c in checks),
              'scope': 'Real Qt controls and local experiment notes, synthetic localhost analysis. No model/LLM/cloud or deployment.'}
    (args.out / 'information-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'out': str(args.out), 'checks': len(checks), 'passed': report['passed'], 'error': error}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
