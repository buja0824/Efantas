"""Real pointer/keyboard delayed help on native labels, radios and permissions."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'connection_help_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('connection',ROOT/'deploy/desktop_preview/connection_dialog.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


from connection_test_isolation import connection_discovery_patch

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-native-help-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication([])
    with connection_discovery_patch(module):
        dialog = module.ConnectionDialog(out/'profile')
    checks=[]
    dialog.guide.mode.setCurrentIndex(dialog.guide.mode.findData('manual'))
    dialog.show();dialog.raise_();dialog.activateWindow();QTest.qWait(200)
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        if not ok:raise AssertionError(name)
    def move(widget):
        scroll=dialog.tabs.currentWidget()
        scroll.ensureWidgetVisible(widget)
        QTest.qWait(60)
        QTest.mouseMove(dialog.help_panel,QPoint(6,6));QTest.qWait(50)
        QTest.mouseMove(widget,QPoint(min(25,widget.width()-1),widget.height()//2));QTest.qWait(100)
    def complete(widget):
        end=time.monotonic()+3.5
        while widget.progress!=1 and time.monotonic()<end:QTest.qWait(30)
        check('configured delay explanation on '+widget.text(),widget.progress==1 and widget.meaning in dialog.help_panel.text())
    try:
        move(dialog.device_label);QTest.qWait(400)
        check('actual pointer starts label countdown',0<dialog.device_label.progress<1)
        QTest.mouseMove(dialog.help_panel,QPoint(6,6));QTest.qWait(100)
        check('leaving cancels countdown',dialog.device_label.progress==0)
        radio=dialog.device.group.button(dialog.device.findData('embedded'))
        before=radio.isChecked();move(radio);QTest.qWait(650)
        check('actual option text fills before explanation',0<radio.progress<1 and radio.isChecked()==before)
        radio.grab().save(str(out/'choice-fill.png'));complete(radio)
        check('radio help does not open popup or change selection',radio.isChecked()==before and not app.activePopupWidget())
        dialog.grab().save(str(out/'device-help.png'))
        ssh=dialog.method.group.button(dialog.method.findData('ssh'));move(ssh);complete(ssh)
        check('hover does not connect or select SSH',dialog.method.currentData()=='local' and dialog.tunnel is None)
        dialog.tabs.setCurrentIndex(1);QTest.qWait(100)
        feature=dialog.model_deploy;move(feature);QTest.qWait(650)
        feature.grab().save(str(out/'permission-fill.png'));complete(feature)
        check('permission gets delayed help without standard tooltip or enabling feature',not feature.isChecked() and feature.toolTip()=='' and not dialog.prompt_flow.isChecked())
        dialog.grab().save(str(out/'feature-help.png'))
        feature.end();feature.setFocus();QTest.keyClick(feature,Qt.Key.Key_F1)
        check('F1 describes current feature',feature.meaning in dialog.help_panel.text())
        QTest.keyClick(feature,Qt.Key.Key_Escape)
        check('Escape dismisses help and keeps settings open',feature.progress==0 and dialog.isVisible())
        QTest.mouseClick(dialog.help_toggle,Qt.MouseButton.LeftButton,pos=QPoint(8,dialog.help_toggle.height()//2))
        move(feature);QTest.qWait(3200)
        check('OFF suppresses option help',feature.progress==0 and _KO['text_001'] in dialog.help_panel.text())
        QTest.mouseClick(dialog.help_toggle,Qt.MouseButton.LeftButton,pos=QPoint(8,dialog.help_toggle.height()//2))
        move(feature);complete(feature)
        check('help never starts requests',dialog.options is None and dialog.tunnel is None and dialog.probe.reply is None)
        check('no popup or input grab',not app.activePopupWidget() and not QWidget.mouseGrabber() and not QWidget.keyboardGrabber())
    except Exception as error:checks.append({'name':'harness','ok':False,'error':str(error)})
    finally:dialog.reject()
    report={'passed':all(c['ok'] for c in checks),'checks':checks,'platform':app.platformName()}
    (out/'native-help.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'out':str(out)},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
