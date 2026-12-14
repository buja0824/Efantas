"""Compare real offline KO/EN route rendering across source-only copy changes.

Use --root for a preserved source snapshot and --compare for its output. Only
Korean UI text is compared byte-for-byte after whitespace normalization; English
pages may gain translations. No real input, model, server or paid API is used.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--compare', type=Path)
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location('source_host', root/'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    window = host.PreviewWindow(Path(tempfile.mkdtemp(prefix='efantas-source-ui-')))
    window.compatibility_client.close()
    clock = host.QWebEngineScript()
    clock.setName('fixed-sample-clock')
    clock.setInjectionPoint(host.QWebEngineScript.InjectionPoint.DocumentCreation)
    clock.setWorldId(host.QWebEngineScript.ScriptWorldId.MainWorld)
    clock.setSourceCode("{const OriginalDate=Date;globalThis.Date=class extends OriginalDate{constructor(...args){super(...(args.length?args:['2026-11-05T00:00:00Z']));}static now(){return 1793836800000;}};}")
    window.page.scripts().insert(clock)
    window.resize(1440, 960)
    window.show()
    checks, snapshots = [], {}

    def wait(predicate, timeout=20):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            if predicate():return
            QTest.qWait(30)
        raise AssertionError('Renderer did not reach expected state')

    def js(source):
        rows=[]
        window.page.runJavaScript('JSON.stringify((()=>{'+source+'})())', rows.append)
        wait(lambda: bool(rows), 6)
        return json.loads(rows[0]) if rows[0] else None

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready && !!globalThis.EfantasPlatform?.settingsApi'))
        for language in ('ko', 'en'):
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:'+json.dumps(language)+'}));return true')
            wait(lambda: js('return EfantasLocale.language()')==language)
            for role in ('beginner','general','developer','researcher'):
                js('EfantasDesktop.workspace.select('+json.dumps(role)+');return true')
                QTest.qWait(150)
                for route in ('home','features','photo-tasks','activity','analysis-results','task-models','preparation','connections','settings','experiments'):
                    js('location.hash='+json.dumps(route)+';return true')
                    QTest.qWait(180)
                    record = js("const main=document.querySelector('#main');return {route:location.hash,text:main.textContent.replace(/\\s+/g,' ').trim(),fields:[...main.querySelectorAll('[title],[aria-label],input[placeholder],textarea[placeholder]')].map(node=>({tag:node.tagName,title:node.getAttribute('title'),aria:node.getAttribute('aria-label'),placeholder:node.getAttribute('placeholder')}))}")
                    assert record['text'], (language,role,route)
                    snapshots['|'.join((language,role,route))]=record
        checks.append({'name':'Eighty role/language/route combinations render', 'ok':len(snapshots)==80})
        checks.append({'name':'Language switching grants no native execution permissions','ok':js('return !EfantasPlatform.searchControl && !EfantasPlatform.feedbackApi')})
        if args.compare:
            before=json.loads(args.compare.read_text())['snapshots']
            changes=[{'case':key,'before':before[key],'after':value} for key,value in snapshots.items() if key.startswith('ko|') and before.get(key)!=value]
            (out/'korean-differences.json').write_text(json.dumps(changes,ensure_ascii=False,indent=2)+'\n')
            checks.append({'name':'All forty Korean route snapshots retain copy and fields','ok':not changes,'differences':len(changes)})
        checks.append({'name':'No renderer errors','ok':not window.page.console_errors,'errors':window.page.console_errors})
        checks.append({'name':'No remote renderer requests','ok':not window.interceptor.blocked})
    except Exception as error:
        checks.append({'name':'harness','ok':False,'error':str(error)})
    finally:
        window.close()
    report={'passed':all(c['ok'] for c in checks),'checks':checks,'snapshots':snapshots,'limits':'Offline sample/empty routes; no real model, input, server, installer or Windows test.'}
    (out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'cases':len(snapshots),'failures':[c for c in checks if not c['ok']],'output':str(out)},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
