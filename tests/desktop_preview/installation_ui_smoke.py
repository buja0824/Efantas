"""Real desktop settings and display-only punctuation; no server or installer execution."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'installation_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import time
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True);args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    app=QApplication([]);window=host.PreviewWindow(korean_profile(args.out/'profile'))
    fixture={'items':[{'label':_KO['text_001'],'version':'0.54.0','app':True,
                'root':'/fixture/Efantas','servers':[{'kind':'local','label':_KO['text_002'],'status':'installed','port':8875},
                                                 {'kind':'remote','label':_KO['text_003'],'status':'failed','port':8876}]}],
             'note':_KO['text_004'],'empty':_KO['text_005']}
    window.settings_module.installation_snapshot=lambda:fixture
    checks=[];window.show()
    def js(code):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{'+code+'})())',values.append)
        deadline=time.monotonic()+4
        while not values and time.monotonic()<deadline:QTest.qWait(20)
        if not values:raise AssertionError('renderer did not respond')
        return json.loads(values[0]) if values[0] else None
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    try:
        deadline=time.monotonic()+10
        while not js('return !!window.EfantasDesktop?.ready;') and time.monotonic()<deadline:QTest.qWait(50)
        js("location.hash='settings';");QTest.qWait(400)
        check('actual bridge reports current release version independently from old installation receipts',js("return EfantasAppSettings.snapshot().app_version==="+json.dumps(host.APP_VERSION)+";"))
        check('integrated installation and auto-assigned port visible',js(("return document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_006'], ensure_ascii=False) + ") && document.querySelector('#main').textContent.includes('8875');")))
        check('failed server is not shown as ready',js(("return document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_007'], ensure_ascii=False) + ") && document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_008'], ensure_ascii=False) + ');')))
        check('independent management instructions visible',js("return document.querySelector('#main').textContent.includes('uninstall.sh');"))
        js(("const p=document.createElement('p');p.id='prose-fixture';p.textContent=" + _ko_json.dumps(_KO['text_009'], ensure_ascii=False) + ";document.body.append(p);const t=document.createElement('textarea');t.id='input-fixture';t.value=" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ';document.body.append(t);'))
        QTest.qWait(80)
        check('dynamic display punctuation replaced',js(("return document.querySelector('#prose-fixture').textContent===" + _ko_json.dumps(_KO['text_011'], ensure_ascii=False) + ';')))
        check('typed request is preserved',js(("return document.querySelector('#input-fixture').value===" + _ko_json.dumps(_KO['text_010'], ensure_ascii=False) + ';')))
        js(("document.querySelector('#prose-fixture').firstChild.data=" + _ko_json.dumps(_KO['text_012'], ensure_ascii=False) + ';'));QTest.qWait(80)
        check('streamed text also normalized without a loop',js(("return document.querySelector('#prose-fixture').textContent===" + _ko_json.dumps(_KO['text_013'], ensure_ascii=False) + ';')))
        check('settings never creates a server capability',window.api_client is None and window.control_client is None)
        js("document.querySelector('#prose-fixture').remove();document.querySelector('#input-fixture').remove();");QTest.qWait(150)
        window.grab().save(str(args.out/'installation-settings.png'))
        fixture['items']=[];window.settings_client.refresh();QTest.qWait(120)
        check('missing receipt stays unknown',js(("return document.querySelector('#main').textContent.includes(" + _ko_json.dumps(_KO['text_005'], ensure_ascii=False) + ');')))
        check('no renderer errors',not window.page.console_errors)
    except Exception as exc:checks.append({'name':'completed','ok':False,'error':str(exc)})
    finally:
        window.close();QTest.qWait(50)
    result={'passed':all(c['ok'] for c in checks),'checks':checks,'server_mutations':0}
    (args.out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False));return 0 if result['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
