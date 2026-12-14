"""Native server information menu over the actual health API and isolated overrides."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'health_ui_smoke.json').read_text(encoding='utf-8'))

import importlib.util
import json
from pathlib import Path
import tempfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog
from sample_server import SampleServer, ROOT

spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
out=Path(tempfile.mkdtemp(prefix='efantas-health-ui-'))
fixture=SampleServer(out/'server');fixture.seed_configuration();fixture.start()
app=QApplication([]);window=host.PreviewWindow(korean_profile(out/'profile'),api_url=f'http://127.0.0.1:{fixture.port}')
# Health observations do not require probing this test host's GPU.
window.compatibility_client.close();window.show()
checks=[];steps=[];finished=False;dialog=None
count=lambda:sum(path=='/api/health' for method,path in fixture.requests)


def check(name,ok):
    checks.append({'name':name,'ok':bool(ok)})
    if not ok:raise AssertionError(name)


def finish(error=None):
    global finished
    if finished:return
    finished=True
    if error:checks.append({'name':'harness','ok':False,'error':str(error)})
    if dialog:dialog.reject()
    checks.append({'name':'renderer errors absent','ok':not window.page.console_errors})
    checks.append({'name':'server information and home remain read only','ok':all(m=='GET' for m,p in fixture.requests)})
    window.close();fixture.stop()
    checks.append({'name':'no external device or model calls','ok':not fixture.blocked})
    report={'passed':all(c['ok'] for c in checks),'checks':checks,'requests':fixture.requests,'output':str(out)}
    (out/'health-ui.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'output':str(out),'failures':[c for c in checks if not c['ok']]},ensure_ascii=False),flush=True)
    app.exit(0 if report['passed'] else 1)


def open_info():
    check('health not requested before opening server information',count()==0)
    QTimer.singleShot(1000,next_step)
    window.server_info_action.trigger()


def initial():
    global dialog
    dialog=next((item for item in window.findChildren(QDialog)
                 if item.isVisible() and type(item).__name__=='ServerInfoDialog'),None)
    check('native menu opens real health data',dialog is not None and dialog.value is not None and dialog.value['service']=='efantas-ops-web')
    check('sample device observation is explicit',dialog.fields['last_contact'].text()==_KO['text_002'])
    dialog.grab().save(str(out/'server-info.png'))
    value={**dialog.value,'mode':'edge','uptime_s':0,'device':{'last_ok_at':'2026-09-01 01:00:00','last_error':'<unavailable>'}}
    fixture.health_responses['/api/health']=(200,value,0);dialog.refresh_button.click()


def old_observation():
    check('old contact and zero are shown without calling device healthy','2026-09-01' in dialog.fields['last_contact'].text() and dialog.fields['uptime'].text()==_KO['text_004'])
    check('server text is displayed literally',dialog.fields['last_error'].text()=='<unavailable>')
    fixture.health_responses['/api/health']=(404,{},0);dialog.refresh_button.click()


def unsupported():
    check('older server keeps last received data with unsupported notice',_KO['text_006'] in dialog.status.text() and _KO['text_007'] in dialog.status.text())
    fixture.health_responses['/api/health']=(200,{'ok':True,'service':'other'},0);dialog.refresh_button.click()


def malformed():
    check('wrong service is not accepted as health',_KO['text_008'] in dialog.status.text())
    fixture.health_responses['/api/health']=(403,{},0);dialog.refresh_button.click()


def denied():
    check('permission error remains separate from base connection',_KO['text_009'] in dialog.status.text() and window.api_client.connection=='ready')
    fixture.health_responses.clear();dialog.refresh_button.click()


def recovered():
    global dialog
    check('recovery replaces stale observations',dialog.value['mode']=='sample' and _KO['text_010'] in dialog.status.text())
    dialog.reject();dialog=None;window.health_count=count();window.api_client.refreshHealth()


def closed():
    check('closing stops health requests',count()==window.health_count and not window.api_client.health_watched)
    check('native permission scope unchanged',window.control_client is None and window.feedback_client is None)


steps=[initial,old_observation,unsupported,malformed,denied,recovered,closed]
def next_step():
    if finished:return
    if not steps:finish();return
    try:steps.pop(0)()
    except Exception as error:finish(error);return
    QTimer.singleShot(750,next_step)

QTimer.singleShot(1800,open_info)
QTimer.singleShot(20000,lambda:finish('timeout'))
raise SystemExit(app.exec())
