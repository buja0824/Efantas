"""Exercise role guidance in real Qt with a synthetic, read-only HTTP fixture.

No runtime server, registry, provider, camera, model or personal profile is used.
Selecting a role step is navigation; locale changes must preserve local UI state.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'role_steps_2_ui_smoke.json').read_text(encoding='utf-8'))

from copy import deepcopy
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from first_setup_ui_smoke import SetupFixture
from photo_tasks_fixture import ROOT


RAW_MODEL = _KO['text_001']
RAW_LAYER = _KO['text_002']
RAW_ENGINE = _KO['text_003']


class RoleStepsFixture(SetupFixture):
    """Only add model/configuration/domain GET snapshots to the existing fixture."""
    def __init__(self):
        super().__init__(b'')
        self.layer = {'type': 'detect', 'when': 'always', 'card_id': RAW_MODEL,
                      'hf_id': 'fixture/model', 'model': 'fixture/model', 'family': 'fixture-adapter',
                      'engine': RAW_ENGINE, 'enabled': True, 'base': True, 'role': 'detector',
                      'targets': {'person': ['person']}, 'target_types': ['person']}

    def dispatch(self, method, target, headers, raw):
        path = urlsplit(target).path
        if method == 'GET' and path in ('/api/device', '/api/device/config', '/api/domains'):
            self.requests.append({'method': method, 'path': path})
            if path == '/api/device':
                layers = {RAW_LAYER: deepcopy(self.layer)}
                return 200, {
                    'cards': [{'card_id': RAW_MODEL, 'source': 'fixture', 'family': 'fixture-adapter',
                               'task': 'object-detection', 'license': 'apache-2.0', 'tier': 'test_only',
                               'compat_ok': True, 'adapter': 'fixture-adapter', 'targets': {'person': ['person']},
                               'known_limits': ['Synthetic display fixture; no inference.']}],
                    'chain': {'chain': [{'name': RAW_LAYER, **deepcopy(self.layer)}],
                              'chain_names': [RAW_LAYER], 'layers': layers,
                              'device': 'synthetic-device', 'updated_at': '2026-10-16T00:00:00Z'},
                    'manifest_synced': True, 'remote_error': None, 'remote': {'manifest': {'layers': layers}},
                    'layers_available': {}, 'job': None,
                    'adapters': {'supported': {'fixture-adapter': {'role': 'detector', 'roles': ['detector'],
                                                                 'needs': ['engine'], 'note': 'Synthetic adapter.'}},
                                 'layers': {RAW_LAYER: {'family': 'fixture-adapter', 'unsupported': None}}},
                }
            if path == '/api/device/config':
                return 200, {'requested': {'chain': [RAW_LAYER], 'layers': {RAW_LAYER: deepcopy(self.layer)},
                                          'revision': 'fixture-requested-revision', 'query_id': 'fixture-query',
                                          'aux_mode': 'off'},
                             'applied': {'manifest_on_device': [RAW_LAYER], 'revision': 'fixture-requested-revision',
                                         'manifest_synced': True, 'runner_state': 'running',
                                         'runner_state_observed_at': 'fixture-observed-at',
                                         'runner': {'config_rev': 'fixture-requested-revision', 'query_id': 'fixture-query',
                                                    'aux_mode': 'off', 'generation': 0}}, 'revertible': []}
            return 200, {'domains': [{'domain': 'fixture-domain', 'version': '1',
                                     'display_name': {'ko': _KO['text_004'], 'en': 'Fixture domain'},
                                     'description': 'Synthetic domain only.',
                                     'targets': {'person': {'display_name': {'ko': _KO['text_005']},
                                                            'detector_classes': ['person'], 'groups': []}},
                                     'relations': {}, 'aux_groups': {}}],
                         'invalid': [], 'default_domain': 'fixture-domain',
                         'current': {'query_id': 'fixture-query', 'domain': 'fixture-domain', 'domain_version': '1'}}
        return super().dispatch(method, target, headers, raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-role-guidance-ui-'))
    out.mkdir(parents=True, exist_ok=True)
    original_environment = {key: os.environ.get(key) for key in ('EFANTAS_HOME', 'EFANTAS_EXTRA_MODELS')}
    os.environ['EFANTAS_HOME'] = str(out / 'isolated-backend-home')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(out / 'isolated-backend-home' / 'extra_detectors.json')
    app = QApplication([])
    fixture = RoleStepsFixture().start()
    spec = importlib.util.spec_from_file_location('role_steps_host', ROOT / 'deploy/desktop_preview/launch.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    window = host.PreviewWindow(korean_profile(out / 'profile'), api_url=fixture.origin)
    window.compatibility_client.close()
    window.first_setup.deploy_guard = lambda: 'Synthetic fixture does not permit deployment.'
    window.resize(1280, 800)
    window.show()
    checks = []
    stage = 'startup'

    def wait(predicate, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Role guidance Qt condition timed out at ' + stage)

    def js(source):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{' + source + '})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 5)
        result = json.loads(values[0] or '{}')
        if result.get('error'):
            raise AssertionError(result['error'])
        return result.get('value')

    def check(name, value, **context):
        checks.append({'name': name, 'ok': bool(value), **context})
        if not value:
            raise AssertionError(name)

    def language(code):
        js('EfantasPlatform.settingsApi.update(JSON.stringify({language:' + json.dumps(code) + '}));return true')
        wait(lambda: js('return EfantasLocale.language()===' + json.dumps(code)))
        QTest.qWait(60)

    def route(role, name):
        js('EfantasDesktop.workspace.select(' + json.dumps(role) + ');location.hash=' + json.dumps('#' + name) + ';return true')
        wait(lambda: js('return location.hash===' + json.dumps('#' + name) + '&&!!document.querySelector("#main .role-substeps")'))
        QTest.qWait(80)

    def preference_state():
        return js('return JSON.stringify({steps:EfantasPlatform.preferences.get("role-substeps-v1",{}),folds:EfantasPlatform.preferences.get("role-navigation-folds-v1",{}),baseline:EfantasPlatform.preferences.get("role-chain-baseline:"+encodeURIComponent(EfantasHost.storageOrigin||EfantasHost.origin),null)})')

    try:
        wait(lambda: js('return !!globalThis.EfantasDesktop?.ready&&EfantasDesktop.provider.snapshot().connected'))
        check('test permissions remain read-only', js('return !EfantasPlatform.searchControl&&!EfantasPlatform.deployControl'))
        for code in ('ko', 'en'):
            language(code)
            for role in ('beginner', 'general', 'developer', 'researcher'):
                for name in ('domains', 'models', 'chain', 'configuration', 'search', 'monitor', 'results'):
                    stage = code + ':' + role + ':' + name
                    route(role, name)
                    check('visible role labels and hints use current catalog', js(('''
                        const mode=EfantasDesktop.workspace.snapshot().mode,route=location.hash.slice(1);
                        const steps=EfantasRoleSteps.steps(mode,route),buttons=[...document.querySelectorAll('#main [data-role-step]')];
                        return buttons.length===steps.length&&buttons.every((button,i)=>button.textContent===`${i+1}. ${steps[i].label}`)
                          &&steps.every(s=>!''' + 'new RegExp(' + _ko_json.dumps(_KO['pattern_006'], ensure_ascii=False) + ', "")' + '''.test(EfantasLocale.language()==='en'?s.label+s.hint:'')
                            &&!''' + 'new RegExp(' + _ko_json.dumps(_KO['pattern_007'], ensure_ascii=False) + ', "")' + '''.test(EfantasLocale.language()==='ko'?s.hint:''))
                          &&document.querySelector('.role-substeps h2').textContent===EfantasLocale.t('role_steps.section_title');
                    ''')), language=code, role=role, route=name)
                    check('sidebar fold toggles and retains its state on redraw', js('''
                        const route=location.hash.slice(1),button=document.querySelector('#navigation [data-role-fold][data-step-route="'+route+'"]');
                        if(!button)return false;
                        const before=button.getAttribute('aria-expanded')==='true';button.click();
                        const after=document.querySelector('#navigation [data-role-fold][data-step-route="'+route+'"]');
                        return after.getAttribute('aria-expanded')===String(!before)
                          &&document.getElementById(after.getAttribute('aria-controls')).hidden===before;
                    '''), language=code, role=role, route=name)
                    check('step selection opens a destination without submitting a command', js('''
                        const mode=EfantasDesktop.workspace.snapshot().mode,route=location.hash.slice(1);
                        const rows=EfantasRoleSteps.steps(mode,route),item=rows.find(s=>!s.target.startsWith('#'))||rows[0];
                        document.querySelector('#main [data-role-step="'+item.id+'"]').click();
                        return EfantasDesktop.roleSteps.store.selected(mode,route)===item.id
                          &&!document.querySelector('dialog[open]')&&!EfantasPlatform.searchControl&&!EfantasPlatform.deployControl;
                    '''), language=code, role=role, route=name)
                    QTest.qWait(35)
        stage = 'localized diagnostic data'
        route('developer', 'models')
        wait(lambda: js('return EfantasDesktop.models.snapshot().status==="ready"'))
        js('document.querySelector("#main [data-role-step=adapter]").click();return true')
        QTest.qWait(80)
        check('diagnostics localize labels and retain safely rendered model text', js('''
            const block=document.querySelector('.role-step-detail'),facts=block.querySelector('.operation-facts');
            return facts.querySelector('dt').textContent===EfantasLocale.t('role_steps.fact.model')
              &&facts.querySelector('dd').textContent===''' + json.dumps(RAW_MODEL) + '''
              &&!facts.querySelector('script')&&block.textContent.includes('fixture-adapter');
        '''))
        window.view.grab().save(str(out / 'developer-model-en.png'))
        stage = 'baseline preservation'
        route('researcher', 'chain')
        wait(lambda: js('return EfantasDesktop.models.snapshot().status==="ready"'))
        js('document.querySelector("#main [data-role-step=diff]").click();return true')
        wait(lambda: js('return !!document.querySelector("[data-role-pin]")&&!document.querySelector("[data-role-pin]").disabled'))
        js('document.querySelector("[data-role-pin]").click();return true')
        check('explicit baseline save matches the retrieved chain', js('return document.querySelector(".role-substeps").textContent.includes(EfantasLocale.t("role_steps.chain_same"))'))
        before = preference_state()
        mutations = sum(row['method'] != 'GET' for row in fixture.requests)
        for code in ('ko', 'en', 'ko'):
            language(code)
            observation = js('''
                const button=document.querySelector('#main [data-role-step=diff]'),detail=document.querySelector('.role-step-detail'),status=document.querySelector('.role-substeps [role=status]');
                return {selected:button?.getAttribute('aria-pressed'),detail:detail?.textContent,status:status?.textContent,
                        same:EfantasLocale.t('role_steps.chain_same'),saved:EfantasLocale.t('role_steps.status.baseline_saved')};
            ''')
            check('language switch keeps baseline and chosen step',
                  observation['selected'] == 'true' and observation['same'] in observation['detail']
                  and observation['saved'] in observation['status'], language=code, observation=observation)
            check('language redraw preserves exact role preferences', preference_state() == before, language=code)
            check('locale switch never submits a backend write', sum(row['method'] != 'GET' for row in fixture.requests) == mutations, language=code)
        window.resize(850, 720)
        QTest.qWait(100)
        check('narrow role guidance fits without page overflow', js('const main=document.querySelector("#main");return main.scrollWidth<=main.clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1'))
        window.view.grab().save(str(out / 'researcher-baseline-ko-small.png'))
        check('no backend write from any role selection or locale change', all(row['method'] == 'GET' for row in fixture.requests))
        check('no renderer JavaScript error', not window.page.console_errors)
        check('no external renderer request', not window.interceptor.blocked)
    except BaseException as error:
        checks.append({'name': 'harness', 'ok': False, 'stage': stage, 'error': str(error)})
        window.view.grab().save(str(out / 'failure.png'))
    finally:
        window.exit_approved = True
        window.close()
        app.processEvents()
        fixture.close()
        for key, old in original_environment.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
    report = {'passed': all(row['ok'] for row in checks), 'checks': checks,
              'requests': deepcopy(fixture.requests), 'console_errors': window.page.console_errors,
              'blocked_requests': window.interceptor.blocked,
              'scope': 'Real offscreen Qt with synthetic HTTP only; no inference, provider, camera, model or personal profile.'}
    (out / 'summary.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'checks': len(checks), 'out': str(out),
                      'failures': [row for row in checks if not row['ok']]}, ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
