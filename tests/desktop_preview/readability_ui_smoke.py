"""Inspect existing connection/preparation/compatibility pages in real Qt.

Uses generated, deliberately long model/device names and a synthetic HTTP fixture.
No personal profile, inference, model download, camera, or provider is used.
"""
from copy import deepcopy
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


LONG_MODEL = 'fixture:example/LongModelNameForReadablePreparationAndCompatibilityWithoutClipping-4B-Q4_K_M'
LONG_PATH = '/synthetic/models/' + LONG_MODEL.replace(':', '/') + '/weights/model-part-00001-of-00002.gguf'


class ReadabilityFixture(SetupFixture):
    def dispatch(self, method, target, headers, raw):
        status, response = super().dispatch(method, target, headers, raw)
        if target == '/api/v1/setup' and status == 200:
            for row in response['data']['items']:
                if row.get('model'):
                    row['model']['card_id'] = LONG_MODEL + '-' + row['id']
                    row['model']['source'] = 'https://example.org/models/' + LONG_MODEL.replace(':', '/')
                    body = row.get('how', {}).get('body', {})
                    if 'card' in body:
                        body['card'] = row['model']['card_id']
        return status, response


def compatibility_state():
    return {
        'fresh': True, 'error': '',
        'host': {'os': 'Synthetic Linux', 'release': 'fixture', 'arch': 'x86_64', 'cores': 8,
                 'available_mb': 8192, 'ram_mb': 16384, 'disk_free_mb': 131072,
                 'gpus': [], 'gpu_status': 'unavailable', 'libc': 'synthetic-libc'},
        'target': {'state': 'unknown', 'reason': 'Synthetic device status; no actual hardware measured.',
                   'permissions': {}, 'checks': [
                       {'name': 'Runtime environment', 'state': 'unknown', 'detail': LONG_PATH},
                       {'name': 'Inference dependencies', 'state': 'fail',
                        'detail': 'Synthetic dependency status; preparation is required before inference.'}]},
        'models': [{'slot': slot, 'label': title, 'resolved': LONG_MODEL + '-' + slot,
                    'current': '', 'options': [LONG_MODEL + '-' + slot]}
                   for slot, title in [('detector', 'Computer vision model'), ('edge_llm', 'Local language model')]],
        'selections': {}, 'edge_llm': {'observed': {'up': False, 'model_path': LONG_PATH}},
        'capacity': {'low_mb': 4096, 'high_mb': 8192, 'unknown': [], 'risk': 'unknown',
                     'ram_used_mb': 4096, 'ram_total_mb': 16384, 'free_mb': 12288,
                     'cpu_pct': None, 'gpu_pct': None,
                     'layers': [{'name': 'Synthetic model', 'card': LONG_MODEL, 'low_mb': 2048,
                                 'high_mb': 4096, 'sample': LONG_PATH}],
                     'basis': 'Synthetic estimate only.', 'note': 'This is not a benchmark.'},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--observe-only', action='store_true', help='Record baseline measurements without failing the process.')
    parser.add_argument('--baseline-css', type=Path, help='Optional JSON of CSS file names and prior contents for a visual comparison, applied in memory only.')
    parser.add_argument('--languages', nargs='+', choices=('ko', 'en'), default=('ko', 'en'))
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-readability-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    old_environment = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(out / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(out / 'isolated-backend-home' / 'extra_detectors.json')
    profile = out / 'profile'
    profile.mkdir(exist_ok=True)
    (profile / 'installer-language.json').write_text('{"version":1,"language":"en"}\n', encoding='utf-8')
    app = QApplication([])
    fixture = ReadabilityFixture(b'').start()
    spec = importlib.util.spec_from_file_location('readability_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(profile, api_url=fixture.origin, allow_search=True, allow_model_deploy=True)
    window.compatibility_client.close()
    window.first_setup.deploy_guard = lambda: 'Synthetic preparation guard; no deployment is permitted.'
    window.resize(1280, 720)
    window.show()
    checks, measurements = [], []

    def wait(predicate, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Readability UI condition timed out')

    def js(code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + code + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0] or '{}')
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value, **context):
        checks.append({'name': name, 'ok': bool(value), **context})

    def route(name, selector):
        js('location.hash=' + json.dumps('#' + name) + ';return true')
        wait(lambda: js('return !!document.querySelector(' + json.dumps(selector) + ')'))
        QTest.qWait(100)

    def measure(language, width, route_name):
        capture_target = {'preparation': '.first-setup-items', 'compatibility': '[data-key=compatibility]',
                          'connections': '.setup-panel'}[route_name]
        js('document.querySelector(' + json.dumps(capture_target) + ').scrollIntoView({block:"start"});return true')
        QTest.qWait(80)
        geometry = js('''
            const main=document.querySelector('#main');
            const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
            const boxes=[...main.querySelectorAll('.setup-device,.setup-source-tab,.setup-panel .button,.first-setup-item .button')].filter(visible);
            const clipped=boxes.filter(e=>{const r=e.getBoundingClientRect();return e.scrollWidth>e.clientWidth+1||[...e.children].filter(visible).some(c=>{const q=c.getBoundingClientRect();return q.left<r.left-1||q.right>r.right+1})}).map(e=>({text:e.textContent,width:e.clientWidth,content:e.scrollWidth}));
            const checkRows=[...main.querySelectorAll('.compat-checks li')].filter(visible).map(e=>{const b=e.children[0].getBoundingClientRect(),t=e.children[1].getBoundingClientRect();return {overlap:b.right>t.left-4&&b.bottom>t.top+1,badge:b.width,label:t.width,height:e.getBoundingClientRect().height}});
            const links=[...main.querySelectorAll('.setup-advanced code,.first-setup-item dd,.first-setup-model,.compat-models small,.setup-lan-device small')].filter(visible);
            return {mainWidth:main.clientWidth,mainScrollWidth:main.scrollWidth,viewport:innerWidth,
                    rootOverflow:document.documentElement.scrollWidth>innerWidth+1,clipped,checkRows,
                    longTextClipped:links.filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>({text:e.textContent,width:e.clientWidth,content:e.scrollWidth})),
                    cards:[...main.querySelectorAll('.first-setup-item,.setup-choice')].map(e=>({height:e.getBoundingClientRect().height,width:e.getBoundingClientRect().width,text:e.textContent.length,padding:getComputedStyle(e).padding,parent:e.parentElement.className})),
                    emptyStatus:[...main.querySelectorAll('.setup-status,.compatibility-panel [role=status]')].filter(e=>!e.textContent.trim()).map(e=>e.getBoundingClientRect().height)};
        ''')
        measurements.append({'language': language, 'width': width, 'route': route_name, **geometry})
        context = {'language': language, 'width': width, 'route': route_name}
        check('page fits without horizontal scrolling', not geometry['rootOverflow'] and geometry['mainScrollWidth'] <= geometry['mainWidth'] + 1, **context)
        check('actions and labels are not clipped', not geometry['clipped'], **context)
        check('long model paths stay readable', not geometry['longTextClipped'], **context)
        check('status badges do not overlap check labels', not any(r['overlap'] for r in geometry['checkRows']), **context)
        if route_name == 'preparation':
            check('short ready cards do not stretch to the model card height',
                  all(r['height'] < 250 for r in geometry['cards'] if r['text'] < 60), **context)
        if route_name == 'connections' and width == 850:
            check('narrow device choices use readable full-width rows',
                  all(r['width'] >= 400 for r in geometry['cards']), **context)
        if language == 'en':
            check('English bottom toggle keeps the activity pane collapsed', js('''
                const button=document.querySelector('#workflow-toggle');
                return button.textContent===EfantasLocale.t('panel_layout.expand')
                    &&button.getAttribute('aria-expanded')==='false'
                    &&document.querySelector('#workflow-progress').hidden;
            '''), **context)
            check('English sidebar fold counts and accessible labels match the actual steps', js('''
                const folds=[...document.querySelectorAll('#navigation [data-role-fold]')];
                return folds.length>0&&folds.every(button=>{
                    const list=document.getElementById(button.getAttribute('aria-controls'));
                    const open=button.getAttribute('aria-expanded')==='true';
                    const route=EfantasWorkspace.label(button.dataset.stepRoute);
                    return !!list&&button.querySelector('span').textContent===EfantasLocale.t('role_steps.count',{count:list.children.length})
                        &&button.getAttribute('aria-label')===EfantasLocale.t('role_steps.'+(open?'collapse':'expand'),{route})
                        &&list.hidden===!open;
                });
            '''), **context)
            check('English top status and app exit label follow the current page', js('''
                const route=location.hash.slice(1);
                return document.querySelector('.lifecycle-status').textContent===EfantasLocale.t('lifecycle.context.'+route)
                    &&document.querySelector('[data-lifecycle=exit]').textContent===EfantasLocale.t('lifecycle.exit');
            '''), **context)
        window.view.grab().save(str(out / f'{route_name}-{language}-{width}.png'))

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready'))
        wait(lambda: window.first_setup.state['status'] == 'ready')
        if args.baseline_css:
            for filename, content in json.loads(args.baseline_css.read_text(encoding='utf-8')).items():
                js('const link=[...document.querySelectorAll("link[rel=stylesheet]")].find(e=>e.getAttribute("href").split("?")[0]===' + json.dumps(filename) + ');if(!link?.sheet)throw Error("missing baseline stylesheet");const source=new CSSStyleSheet();source.replaceSync(' + json.dumps(content) + ');const target=link.sheet;while(target.cssRules.length)target.deleteRule(0);for(const rule of source.cssRules)target.insertRule(rule.cssText,target.cssRules.length);return true')
        js('EfantasDesktop.workspace.select("researcher");return true')
        QTest.qWait(80)
        window.compatibility_client.stateChanged.emit(json.dumps(compatibility_state()))
        for language in args.languages:
            js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(language) + '}));return true')
            wait(lambda: js('return EfantasLocale.language()===' + json.dumps(language)))
            for width in (1280, 850):
                window.resize(width, 720)
                QTest.qWait(120)
                route('preparation', '.first-setup-items')
                # Real handlers preserve explicit, unchecked-by-default consent.
                checkbox = '[data-setup-consent=plate_detector]'
                js('const e=document.querySelector(' + json.dumps(checkbox) + ');e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));const d=document.querySelector("[data-key=setup-ocr] details");d.open=true;e.focus();return true')
                QTest.qWait(40)
                js('document.querySelector(".first-setup-items").scrollIntoView({block:"start"});return true')
                measure(language, width, 'preparation')
                # The native periodic repaint must keep both the disclosure and consent.
                window.first_setup._emit()
                QTest.qWait(70)
                check('preparation repaint retains consent disclosure and focus', js('const e=document.querySelector(' + json.dumps(checkbox) + ');return e.checked&&document.activeElement===e&&document.querySelector("[data-key=setup-ocr] details").open'), language=language, width=width)
                js('const e=document.querySelector(' + json.dumps(checkbox) + ');e.checked=false;e.dispatchEvent(new Event("change",{bubbles:true}));document.activeElement?.blur();return true')
                route('settings', '.compatibility-panel')
                js('document.querySelector("[data-key=compatibility]").scrollIntoView({block:"start"});return true')
                QTest.qWait(70)
                measure(language, width, 'compatibility')
                route('connections', '.setup-panel')
                js('document.querySelector("[data-setup-change]")?.click();return true')
                flow = {'target': 'remote', 'phase': 'idle', 'busy': False, 'can_prepare': True,
                        'rows': [], 'message': 'Synthetic device setup; no connection will be made.',
                        'lan': {'rows': [{'id': 'fixture-device', 'name': LONG_MODEL, 'model': LONG_MODEL,
                                         'host': 'device.example', 'port': 22, 'device_id': LONG_MODEL,
                                         'supported': True}], 'phase': 'ready', 'message': ''}}
                window.setup_client.stateChanged.emit(json.dumps(flow))
                wait(lambda: js('return !!document.querySelector("#setup-host")'))
                js('const e=document.querySelector("#setup-host");e.value="device.example";e.dispatchEvent(new Event("input",{bubbles:true}));e.focus();document.querySelector(".setup-advanced").open=true;document.querySelector("#main").scrollTop=0;return true')
                js('document.querySelector(".setup-panel").scrollIntoView({block:"start"});return true')
                QTest.qWait(70)
                measure(language, width, 'connections')
                # CSS reflow does not recreate the connection form or erase its draft.
                window.resize(width + 1, 720)
                QTest.qWait(40)
                check('reflow keeps the typed address focus and advanced disclosure', js('const e=document.querySelector("#setup-host");return e.value==="device.example"&&document.activeElement===e&&document.querySelector(".setup-advanced").open'), language=language, width=width)
                window.resize(width, 720)
                js('document.activeElement?.blur();return true')
        check('no model connection plan or analysis mutation', not any(r.get('method') != 'GET' for r in fixture.requests))
        check('renderer has no JavaScript errors', not window.page.console_errors)
        check('renderer sends no external request', not window.interceptor.blocked)
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'error': str(error),
                       'setup_status': window.first_setup.state['status'],
                       'setup_message': window.first_setup.state['message']})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
        for key, old in old_environment.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
    report = {'passed': all(row['ok'] for row in checks), 'checks': checks,
              'measurements': measurements, 'requests': deepcopy(fixture.requests),
              'scope': 'Real Qt; synthetic HTTP and local temporary profile only. No inference or external provider.'}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'out': str(out)}))
    return 0 if report['passed'] or args.observe_only else 1


if __name__ == '__main__':
    raise SystemExit(main())
