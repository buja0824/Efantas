"""Load the real desktop with source or staged bundle assets and switch languages.

The staged mode exercises _MEIPASS data lookup and the packaging manifest; it
does not claim to test a PyInstaller executable or an operating-system installer.
No analysis server, model, camera or paid API is used.
"""
from qt_test_isolation import korean_profile
import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import time

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--staged', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    checks = []
    window = None
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    before_frozen = getattr(sys, 'frozen', None)
    before_meipass = getattr(sys, '_MEIPASS', None)
    if args.staged:
        manifest = load('manifest_x', ROOT / 'deploy/desktop_preview/packaging/manifest.py')
        bundle = out / 'bundle'
        for source, destination in manifest.inputs(ROOT):
            target = bundle / destination / Path(source).name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        sys.frozen = True
        sys._MEIPASS = str(bundle)
    host = load('locale_host', ROOT / 'deploy/desktop_preview/launch.py')

    def wait(predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(25)
        raise AssertionError('Desktop did not reach the expected state')

    def js(source):
        result = []
        window.page.runJavaScript('JSON.stringify((()=>{' + source + '})())', result.append)
        wait(lambda: bool(result), 6)
        return json.loads(result[0]) if result[0] else None

    def check(name, passed):
        checks.append({'name': name, 'ok': bool(passed)})
        if not passed:
            raise AssertionError(name)

    try:
        window = host.PreviewWindow(korean_profile(out / 'profile'))
        window.compatibility_client.close()
        window.show()
        ready = 'return !!globalThis.EfantasDesktop?.ready && !!globalThis.EfantasPlatform?.settingsApi'
        wait(lambda: js(ready))
        native = host._locale.catalog()
        rendered = js('return EfantasLocaleCatalog')
        check('Renderer and native read identical metadata and every message', rendered == native)
        check('English is the source; a Korean first-run choice starts in Korean',
              rendered['sourceLanguage'] == 'en' and js('return EfantasLocale.language()') == 'ko')
        check('Only Korean and English are selectable',
              js('return EfantasLocale.supported().map(row=>row.code)') == ['ko', 'en'])
        scripts = js('return [...document.scripts].map(s=>s.getAttribute("src")).filter(Boolean)')
        check('Both local language files load before catalog and locale consumers',
              scripts.index('locales/en.js') < scripts.index('locales/ko.js')
              < scripts.index('locales/catalog.js') < scripts.index('locale.js'))
        check('All catalog values survive the packaged renderer boundary',
              js('return Object.keys(EfantasLocaleCatalog.messages).length') == len(native['messages']))
        js('EfantasDesktop.workspace.select("researcher"); return true')
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:"en"})); return true')
        wait(lambda: js('return EfantasLocale.language() === "en"'))
        wait(lambda: window.desktop_settings.language == 'en')
        check('English navigation and native copy agree',
              js('return EfantasLocale.t("route.home.title")') == host._locale.text('route.home.title', locale='en') == 'Home')
        check('Changing language retains the selected role',
              js('return EfantasDesktop.workspace.snapshot().mode') == 'researcher')
        check('Changing language does not grant execution permissions',
              js('return !EfantasPlatform.searchControl && !EfantasPlatform.feedbackApi'))
        js('globalThis.smokeOldDocument = true; return true')
        window.view.reload()
        wait(lambda: js(ready + ' && !globalThis.smokeOldDocument'))
        wait(lambda: js('return EfantasLocale.language() === "en"'))
        check('Reload restores saved English and researcher role',
              js('return EfantasDesktop.workspace.snapshot().mode') == 'researcher'
              and window.desktop_settings.language == 'en')
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:"ko"})); return true')
        wait(lambda: js('return EfantasLocale.language() === "ko"'))
        check('Korean copy returns without replacing catalog data',
              js('return EfantasLocale.t("route.home.title")') == native['messages']['route.home.title']['ko']
              and js('return EfantasLocaleCatalog') == native)
        check('No renderer script errors', not window.page.console_errors)
        check('No remote renderer requests', not window.interceptor.blocked)
    except Exception as error:
        checks.append({'name': 'harness', 'ok': False, 'error': f'{type(error).__name__}: {error}'})
    finally:
        if window is not None:
            window.close()
        for name, previous in (('frozen', before_frozen), ('_MEIPASS', before_meipass)):
            if previous is None:
                if hasattr(sys, name):
                    delattr(sys, name)
            else:
                setattr(sys, name, previous)
    report = {'passed': all(row['ok'] for row in checks), 'mode': 'staged-assets' if args.staged else 'source',
              'checks': checks, 'limits': 'No executable freezer, Windows installer, server, device or inference test.'}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'mode': report['mode'], 'checks': len(checks),
                      'failures': [row for row in checks if not row['ok']], 'output': str(out)}, ensure_ascii=False), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
