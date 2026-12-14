"""Fresh-window discovery rendering, local browse, escaping and native settings bridge."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'model_discovery_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('host',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True);args=parser.parse_args()
    out=args.out;out.mkdir(parents=True,exist_ok=True);app=QApplication([])
    window=host.PreviewWindow(korean_profile(out/'profile'))
    # This discovery fixture does not measure the host GPU.
    window.compatibility_client.close()
    window.resize(1440,960);window.show();window.raise_();window.activateWindow()
    checks=[]
    def js(source):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{'+source+'})())',values.append)
        for _ in range(200):
            if values:return json.loads(values[0]) if values[0] else None
            QTest.qWait(10)
        raise AssertionError('renderer timed out')
    def check(name,ok):
        checks.append({'name':name,'ok':bool(ok)})
        if not ok:raise AssertionError(name)
    try:
        for _ in range(150):
            if js('return !!window.EfantasDesktop?.ready;'):break
            QTest.qWait(30)
        m=window.model_discovery
        m.assistant.profiles['chat']={'provider':'openai','model':'fixture','key':'fake-only'}
        m._fetch=lambda url,cb:QTimer.singleShot(40,lambda:cb([{'id':'demo/long-readable-car-detector','pipeline_tag':'object-detection'}]))
        m._llm=lambda instruction,data,props,cb:QTimer.singleShot(40,lambda:cb({'domain_index':-1,'queries':[{'task':'object-detection','query':'car'}],'summary':_KO['text_001']} if 'domains' in data else {'order':['hf:demo/long-readable-car-detector'],'summary':_KO['text_002']}))
        filename=out/'my-small-model.gguf';filename.write_bytes(b'GGUFsynthetic')
        # The native picker remains authoritative; no path is supplied by JS.
        picker=m.browse.__func__.__globals__['_inline']
        with patch.object(picker,'get_open_file_names',return_value=([str(filename)],'')), patch.object(picker,'get_item_id',return_value=('edge_llm',True)):
            m.browse()
        js("location.hash='progress';return true;");QTest.qWait(500)
        js(('EfantasPlatform.modelDiscovery.explore(' + _ko_json.dumps(_KO['text_004'], ensure_ascii=False) + ');return true;'))
        QTest.qWait(800)
        check('HF and local candidates share the progression screen',js("return document.querySelector('.model-discovery').textContent.includes('my-small-model.gguf') && document.querySelector('.model-discovery').textContent.includes('demo/long-readable-car-detector');"))
        check('provider text is escaped',js("return !window.injected && document.querySelector('.discovery-summary').textContent.includes('<script>');"))
        check('local path and API key stay native',js("return !JSON.stringify(EfantasModelDiscovery.snapshot()).includes('fake-only') && !JSON.stringify(EfantasModelDiscovery.snapshot()).includes('"+str(out)+"');"))
        js("document.querySelector('.model-discovery').scrollIntoView({block:'start'});return true;");QTest.qWait(700)
        picture=window.view.grab();picture.save(str(out/'discovery.png'))
        image=picture.toImage();colors={image.pixelColor(x,y).rgba() for x in range(0,image.width(),20) for y in range(0,image.height(),20)}
        check('new discovery screen is painted, not a blank surface',len(colors)>30)
        js("document.querySelector('[data-discovery=remove]').click();return true;");QTest.qWait(350)
        check('removal keeps original file and updates UI',filename.exists() and not m.local and js("return !document.querySelector('.model-discovery').textContent.includes('my-small-model.gguf');"))
        check('no renderer errors',not window.page.console_errors)
    except Exception as error:checks.append({'name':'harness','ok':False,'error':str(error)})
    window.exit_approved=True;window.close();QTest.qWait(100)
    report={'passed':all(c['ok'] for c in checks),'checks':checks,'external_api_calls':False,'backend_writes':False}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False))
    return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
