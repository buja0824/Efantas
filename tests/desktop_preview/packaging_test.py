"""Bundle planning excludes backend/user data and preserves existing outputs."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "packaging_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import marshal
import zipfile
import hashlib
import importlib.metadata
import os
import re
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / 'deploy/desktop_preview/packaging'
spec = importlib.util.spec_from_file_location('manifest', PACKAGING / 'manifest.py')
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)
snapshot_spec = importlib.util.spec_from_file_location('public_snapshot', PACKAGING / 'public_snapshot.py')
snapshot = importlib.util.module_from_spec(snapshot_spec)
snapshot_spec.loader.exec_module(snapshot)
audit_spec = importlib.util.spec_from_file_location('audit_frozen', PACKAGING / 'audit_frozen.py')
audit = importlib.util.module_from_spec(audit_spec)
audit_spec.loader.exec_module(audit)
libraries_spec = importlib.util.spec_from_file_location('system_libraries', PACKAGING / 'system_libraries.py')
libraries = importlib.util.module_from_spec(libraries_spec)
libraries_spec.loader.exec_module(libraries)
sys.path.insert(0, str(PACKAGING))
build_spec = importlib.util.spec_from_file_location('desktop_build', PACKAGING / 'build.py')
build = importlib.util.module_from_spec(build_spec)
build_spec.loader.exec_module(build)
sys.path.remove(str(PACKAGING))


class PackagingTest(unittest.TestCase):
    def test_version_literals_agree(self):
        """The release version is written in five places; they must agree. A mismatch otherwise shows only after a full installer build."""
        root = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
        version = re.findall(r"^APP_VERSION = '(\d+\.\d+\.\d+)'$", (root / 'launch.py').read_text(encoding='utf-8'), re.M)
        self.assertEqual(len(version), 1)
        for path, pattern in (('packaging/build.py', r"'app': 'EfantasDesktop', 'version': '([^']+)'"),
                              ('packaging/EfantasDesktop.spec', r"'CFBundleShortVersionString': '([^']+)'"),
                              ('assistant_mcp.py', r"'clientInfo': \{'name': 'efantas-desktop', 'version': '([^']+)'\}")):
            with self.subTest(path=path):
                self.assertEqual(re.findall(pattern, (root / path).read_text(encoding='utf-8')), version)
        # The server names the same release in the User-Agent of the person reference search.
        collect = root.parent / 'pc_tools/tasks/identity_collect.py'
        with self.subTest(path='pc_tools/tasks/identity_collect.py'):
            self.assertEqual(re.findall(r'"User-Agent": "Efantas/([^ "]+) ', collect.read_text(encoding='utf-8')), version)

    def locale_tree(self, root):
        ui = root / 'deploy/ops_web/static/desktop'
        for relative in (*manifest.LOCALE_SCRIPTS, 'index.html'):
            destination = ui / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / 'deploy/ops_web/static/desktop' / relative, destination)
        return ui

    def test_language_assets_have_offline_frozen_destinations_and_native_reader(self):
        files = manifest.inputs(ROOT)
        ui = ROOT / 'deploy/ops_web/static/desktop'
        for relative in manifest.LOCALE_SCRIPTS:
            expected = (str(ui / relative), str(Path('desktop-ui') / Path(relative).parent))
            self.assertEqual(files.count(expected), 1)
        with tempfile.TemporaryDirectory() as temp:
            frozen = Path(temp)
            for source, destination in manifest.locale_inputs(ROOT):
                target = frozen / destination / Path(source).name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            parser_spec = importlib.util.spec_from_file_location(
                'packaging_frozen_locale', ROOT / 'deploy/desktop_preview/app_locale.py')
            parser = importlib.util.module_from_spec(parser_spec)
            parser_spec.loader.exec_module(parser)
            with patch.object(sys, 'frozen', True, create=True), patch.object(sys, '_MEIPASS', str(frozen), create=True):
                self.assertEqual(parser.catalog()['sourceLanguage'], 'en')
                self.assertEqual(parser.text('shell.workspace', locale='en'), 'Workspace')
                self.assertEqual(parser.text('shell.workspace', locale='ko'), _KO["text_ffb5c2d141e0"])
                (frozen / 'desktop-ui/locales/ko.js').unlink()
                parser.catalog.cache_clear()
                with self.assertRaises((OSError, ValueError)):
                    parser.catalog()

    def test_language_package_rejects_missing_data_or_loader(self):
        for relative in manifest.LOCALE_SCRIPTS:
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                ui = self.locale_tree(root)
                # Exercise the actual freezer input entry point, not only its
                # helper. Removing the locale check from inputs() must fail.
                required = ['deploy/desktop_preview/' + name + '.py' for name in manifest.NATIVE_MODULES]
                required += ['deploy/ops_web/static/desktop/' + name for name in manifest.VENDOR_NOTICE_FILES]
                required += ['deploy/pc_tools/llm_verified.json', 'LICENSE']
                for name in required:
                    target = root / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / name, target)
                shutil.copytree(ROOT / 'contracts/v0', root / 'contracts/v0')
                self.assertTrue(manifest.inputs(root))
                (ui / relative).unlink()
                with self.assertRaisesRegex(ValueError, 'Missing locale asset'):
                    manifest.inputs(root)

    def test_language_package_rejects_broken_data_instead_of_executing_it(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ui = self.locale_tree(root)
            path = ui / 'locales/ko.js'
            path.write_text(path.read_text() + '\nglobalThis.mustNotExecute = true;', encoding='utf-8')
            with self.assertRaises(ValueError):
                manifest.locale_inputs(root)

    def test_language_package_rejects_racing_or_missing_bootstrap_scripts(self):
        for edit in ('missing', 'reversed', 'async', 'duplicate', 'json', 'text', 'module', 'nomodule'):
            with self.subTest(edit=edit), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                ui = self.locale_tree(root)
                index = ui / 'index.html'
                sources = list(manifest.LOCALE_SCRIPTS)
                if edit == 'missing': sources.remove('locales/ko.js')
                elif edit == 'reversed': sources[0], sources[1] = sources[1], sources[0]
                elif edit == 'duplicate': sources.append('locales/catalog.js')
                attribute = {'json': ' type="application/json"', 'text': ' type="text/plain"',
                             'module': ' type="module"', 'nomodule': ' nomodule'}.get(edit, '')
                index.write_text(''.join('<script ' + ('async' if edit == 'async' else 'defer') + attribute
                                         + ' src="' + name + '"></script>' for name in sources), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Locale scripts must load once'):
                    manifest.locale_inputs(root)

    def test_language_package_rejects_a_link_to_different_language_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ui = self.locale_tree(root)
            korean = ui / 'locales/ko.js'
            korean.unlink()
            try:
                korean.symlink_to(ui / 'locales/en.js')
            except OSError:
                self.skipTest('Host does not permit creating symlinks')
            with self.assertRaisesRegex(ValueError, 'symbolic links'):
                manifest.locale_inputs(root)

    def test_approved_terms_bundle_supports_checkout_export_and_rejects_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            public = root / 'docs/public'; public.mkdir(parents=True)
            for name in ('TERMS.md', 'TERMS.ko.md', 'TERMS.ja.md'):
                (public / name).write_text('approved public source', encoding='utf-8')
            self.assertEqual(manifest.public_terms_inputs(root), [(public / name, 'licenses/Efantas') for name in ('TERMS.md', 'TERMS.ko.md', 'TERMS.ja.md')])
            (root / 'TERMS.md').write_text('exported source', encoding='utf-8')
            self.assertEqual(manifest.public_terms_inputs(root)[0][0], root / 'TERMS.md')
            (root / 'TERMS.ko.md').symlink_to(public / 'TERMS.ko.md')
            with self.assertRaisesRegex(ValueError, 'symbolic links'):
                manifest.public_terms_inputs(root)

    def test_contract_assets_match_schema_and_synthetic_example_manifest(self):
        files = manifest.contract_inputs(ROOT)
        packaged = {str(Path(source).relative_to(ROOT / 'contracts/v0')) for source, _ in files}
        index = json.loads((ROOT / 'contracts/v0/examples/index.json').read_text())
        expected = {path.name for path in (ROOT / 'contracts/v0').glob('*.schema.json')}
        expected.add('examples/index.json')
        expected.update('examples/' + entry['path'] for entry in index['fixtures'])
        self.assertEqual(packaged, expected)
        self.assertTrue(all(destination in ('contract-v0', 'contract-v0/examples') for _, destination in files))
        self.assertIn('task_documents', manifest.NATIVE_MODULES)
        self.assertIn('photo_tasks', manifest.NATIVE_MODULES)
        for module in ('app_locale', 'confirmation', 'assistant_local', 'preview_errors', 'selection_list', 'connection_resume', 'native_file_icons'):
            self.assertIn(module, manifest.NATIVE_MODULES)
            self.assertIn((str(ROOT / 'deploy/desktop_preview' / (module + '.py')), '.'), manifest.inputs(ROOT))

    def test_contract_assets_reject_escaping_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(ROOT / 'contracts/v0', root / 'contracts/v0')
            target = root / 'private.json'
            target.write_text('{}')
            schema = root / 'contracts/v0/task.schema.json'
            schema.unlink()
            try:
                schema.symlink_to(target)
            except OSError:
                self.skipTest('Host does not permit creating symlinks')
            with self.assertRaisesRegex(ValueError, 'escapes contract'):
                manifest.contract_inputs(root)

    def test_inputs_contain_ui_and_native_modules_without_backend_or_user_data(self):
        files = manifest.inputs(ROOT)
        names = {Path(source).name for source, _ in files}
        self.assertTrue({'sllm_client.py', 'sllm-preparation.js', 'sllm-preparation.css', 'server_llm.py', 'installation.py', 'connection_discovery.py', 'display-copy.js', 'assistant_setup.py', 'welcome.js', 'connection_profiles.py', 'connection_transport.py', 'connection_api.py', 'connection_help.py', 'connections.js', 'connections.css', 'ui_diagnostics.py', 'prompt_flow.py', 'prompt_plan.py', 'prompt-flow.js', 'prompt-flow.css', 'startup.py', 'mark.svg', 'workspace.js', 'model-registration.js', 'index.html', 'read_api.py', 'registration_api.py', 'settings.py', 'term-help.js', 'term-help.css', 'app-settings.js', 'LICENSE'} <= names)
        self.assertTrue({'photo_tasks.py', 'photo-tasks.js', 'photo-tasks.css'} <= names)
        self.assertFalse({'server.py', '.env', 'connection.json', 'pending-restore.json', 'sample_server.py'} & names)
        backend_inputs = [(source, dest) for source, dest in files if 'pc_tools' in Path(source).parts]
        self.assertEqual(backend_inputs, [(str(ROOT / 'deploy/pc_tools/llm_verified.json'), 'llm-data')])
        self.assertIn('llm_compatibility', manifest.NATIVE_MODULES)

    def test_plan_from_another_working_directory_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'new build'
            result = subprocess.run([sys.executable, str(PACKAGING / 'build.py'), '--plan', '--output', str(output)], cwd=temp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertTrue(data['inputs'])
            self.assertTrue(data['code_inputs'])
            self.assertEqual(data['distribution'], 'public')
            self.assertFalse(any(Path(item['source']).is_absolute() for item in data['inputs'] + data['code_inputs']))
            self.assertFalse(output.exists())

    def public_tree(self, root):
        for name in ('README.md', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json', 'TERMS.md',
                     'RESPONSIBLE_USE.md', 'SECURITY.md', 'CONTRIBUTING.md',
                     'deploy/install_pc.sh', 'deploy/desktop_preview/launch.py'):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('synthetic public fixture')
        (root / 'THIRD_PARTY_PACKAGES.json').write_text(json.dumps(
            {'schema': 1, 'environments': [], 'not_examined': []}))

    def test_public_snapshot_rejects_private_boundaries_even_without_secret_values(self):
        forbidden = [Path('docs', 'collaboration', 'handoff.md'), Path('legacy', 'notes.md'),
                     Path('TODO.md'), Path('docs', 'PROJECT_HISTORY.md'),
                     Path('deploy', 'pc_tools', 'registry', 'card.json'),
                     Path('deploy', 'pc_tools', 'checks', 'measurement.py'), Path('.env')]
        for name in forbidden:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self.public_tree(root)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('no keys here')
                with self.assertRaisesRegex(ValueError, 'Private source boundary'):
                    snapshot.snapshot_manifest(root)

    def test_public_snapshot_rejects_symlink_and_requires_public_notices(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.public_tree(root)
            self.assertEqual(len(snapshot.snapshot_manifest(root)['files']), 11)
            (root / 'NOTICE').unlink()
            with self.assertRaisesRegex(ValueError, 'missing required'):
                snapshot.snapshot_manifest(root)
            (root / 'NOTICE').symlink_to(root / 'LICENSE')
            with self.assertRaisesRegex(ValueError, 'symbolic links'):
                snapshot.snapshot_manifest(root)

    def test_public_export_strict_failure_does_not_fall_back_to_full_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            exporter = root / 'deploy/pc_tools/public_export.py'
            exporter.parent.mkdir(parents=True)
            exporter.write_text('synthetic exporter')
            target = root / 'new-public-source'
            calls = []
            def reject(argv, **kwargs):
                calls.append(argv)
                raise subprocess.CalledProcessError(1, argv)
            with self.assertRaises(subprocess.CalledProcessError):
                snapshot.export_snapshot(root, target, 'a' * 40, run=reject)
            self.assertEqual(len(calls), 1)
            self.assertIn('--strict', calls[0])
            self.assertFalse(target.exists())

    def verified_public_tree(self, root):
        self.public_tree(root)
        verifier = root / 'deploy/pc_tools/public_source.py'
        verifier.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / 'deploy/pc_tools/public_source.py', verifier)
        module = snapshot._public_source(root)
        paths = [p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()]
        record = module.manifest(module.describe(root, paths), 'a' * 40,
            '2026-01-01T00:00:00Z', {'strict': True, 'blocked': 0, 'review_pending': 0,
                                     'package_errors': 0, 'package_environments': []})
        (root / 'PUBLIC_SOURCE.json').write_text(json.dumps(record))
        return module

    def test_public_source_rebuild_uses_original_commit_without_development_exporter_or_git(self):
        with tempfile.TemporaryDirectory() as temp:
            root, output = Path(temp) / 'source', Path(temp) / 'output'
            root.mkdir()
            self.verified_public_tree(root)
            (root / '.env').write_text('synthetic private configuration')
            identity = snapshot.source_identity(root)
            self.assertEqual(identity['source_commit'], 'a' * 40)
            self.assertFalse(identity['source_dirty'])
            public = snapshot.export_snapshot(root, output, 'a' * 40)
            self.assertTrue(public['official'])
            self.assertEqual(public['source_tree_sha256'], identity['source_tree_sha256'])
            self.assertIn('PUBLIC_SOURCE.json', {entry['path'] for entry in public['files']})
            self.assertFalse((output / '.env').exists())
            repeat = snapshot.export_snapshot(output, Path(temp) / 'repeat', 'a' * 40)
            self.assertEqual(public, repeat)

    def test_recipient_git_head_is_not_substituted_for_original_public_commit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'source'
            root.mkdir()
            self.verified_public_tree(root)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            subprocess.run(['git', '-C', str(root), 'add', '.'], check=True)
            subprocess.run(['git', '-C', str(root), '-c', 'user.name=Synthetic', '-c',
                'user.email=synthetic@example.invalid', 'commit', '-qm', 'Received public source'], check=True)
            actual = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
            self.assertNotEqual(actual, 'a' * 40)
            self.assertEqual(snapshot.source_identity(root)['source_commit'], 'a' * 40)

    def test_public_source_rebuild_rejects_modified_extra_unchecked_or_wrong_commit(self):
        for change in ('changed', 'extra', 'manifest', 'unchecked', 'wrong_commit', 'mode'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                root, output = Path(temp) / 'source', Path(temp) / 'output'
                root.mkdir()
                self.verified_public_tree(root)
                commit = 'a' * 40
                if change == 'changed': (root / 'README.md').write_text('modified')
                elif change == 'extra': (root / 'unlisted.py').write_text('not exported')
                elif change == 'wrong_commit': commit = 'b' * 40
                elif change == 'mode': (root / 'README.md').chmod(0o755)
                else:
                    document = json.loads((root / 'PUBLIC_SOURCE.json').read_text())
                    if change == 'manifest': document['tree_sha256'] = 'b' * 64
                    else: document['checked']['strict'] = False
                    (root / 'PUBLIC_SOURCE.json').write_text(json.dumps(document))
                with self.assertRaises(ValueError): snapshot.export_snapshot(root, output, commit)
                self.assertFalse(output.exists())

    def test_exporter_and_public_only_paths_have_identical_build_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root, source = Path(temp) / 'development', Path(temp) / 'public'
            root.mkdir(); source.mkdir()
            self.verified_public_tree(source)
            exporter = root / 'deploy/pc_tools/public_export.py'
            exporter.parent.mkdir(parents=True)
            exporter.write_text('fixture exporter')
            def export(argv, **kwargs):
                shutil.copytree(source, Path(argv[-1]))
            original = snapshot.export_snapshot(root, Path(temp) / 'development-export', 'a' * 40, run=export)
            rebuilt = snapshot.export_snapshot(source, Path(temp) / 'received-export', 'a' * 40)
            self.assertEqual(original, rebuilt)

    def test_notice_inventory_is_bundled_alongside_human_notices(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # Use the real app inputs with synthetic, public notice contents only.
            shutil.copytree(ROOT / 'deploy/desktop_preview', root / 'deploy/desktop_preview',
                            ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT / 'deploy/ops_web/static/desktop', root / 'deploy/ops_web/static/desktop')
            shutil.copytree(ROOT / 'contracts', root / 'contracts')
            path = root / 'deploy/pc_tools/llm_verified.json'
            path.parent.mkdir(parents=True)
            shutil.copyfile(ROOT / 'deploy/pc_tools/llm_verified.json', path)
            self.public_tree(root)
            files = manifest.inputs(root)
            for name in ('THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_PACKAGES.json'):
                self.assertIn((str(root / name), 'licenses/Efantas'), files)
            (root / 'THIRD_PARTY_PACKAGES.json').unlink()
            with self.assertRaisesRegex(ValueError, 'missing required'):
                snapshot.snapshot_manifest(root)

    def test_public_package_audit_rejects_errors_even_if_review_pending_is_zero(self):
        good = {'source_commit': 'a' * 40,
                'checked': {'strict': True, 'blocked': 0, 'review_pending': 0, 'package_errors': 0}}
        for field in ('blocked', 'review_pending', 'package_errors'):
            for value in (1, -1, False, '0', None):
                with self.subTest(field=field, value=value):
                    record = {'source_commit': good['source_commit'], 'checked': dict(good['checked'], **{field: value})}
                    with self.assertRaisesRegex(ValueError, 'strict, passed'):
                        snapshot._checked_origin(record)
        self.assertEqual(snapshot._checked_origin(good), 'a' * 40)

    def test_package_audit_allows_app_only_and_reports_unexamined_server(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            document = {'schema': 1, 'environments': [{'label': 'app',
                'requirement_files': ['deploy/desktop_preview/packaging/requirements.txt'], 'packages': []}],
                'not_examined': [{'name': 'synthetic-server', 'named_in': 'deploy/requirements-pc.txt'}]}
            (root / 'THIRD_PARTY_PACKAGES.json').write_text(json.dumps(document))
            self.assertEqual(snapshot.package_audit(root, {'package_environments': ['app']}),
                {'examined_environments': ['app'], 'app_environment_examined': True, 'unexamined_requirements': 1})
            document['environments'] = []
            (root / 'THIRD_PARTY_PACKAGES.json').write_text(json.dumps(document))
            self.assertFalse(snapshot.package_audit(root, {'package_environments': []})['app_environment_examined'])

    def test_integrated_notice_gate_keeps_portable_app_builds_separate(self):
        app = {'examined_environments': ['app'], 'unexamined_requirements': 53}
        snapshot.require_notice_environments(app)
        with self.assertRaisesRegex(ValueError, 'examined server environment'):
            snapshot.require_notice_environments(app, server=True)
        snapshot.require_notice_environments({'examined_environments': ['server', 'app']}, server=True)
        for invalid in (None, {}, {'examined_environments': 'app'},
                        {'examined_environments': ['server']}, {'examined_environments': ['app', 'app']},
                        {'examined_environments': ['app', []]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                snapshot.require_notice_environments(invalid)

    def test_package_audit_rejects_missing_invalid_duplicate_or_mismatched_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'THIRD_PARTY_PACKAGES.json'
            with self.assertRaisesRegex(ValueError, 'missing or invalid'):
                snapshot.package_audit(root, {'package_environments': []})
            document = {'schema': 1, 'environments': [], 'not_examined': []}
            path.write_text(json.dumps(document))
            for labels in (None, 'server', ['server'], ['app', 'app'], [0], [False], ['app=private']):
                with self.subTest(labels=labels), self.assertRaises(ValueError):
                    snapshot.package_audit(root, {'package_environments': labels})
            for document in ({'schema': True, 'environments': [], 'not_examined': []},
                             {'schema': 1, 'environments': [], 'not_examined': None},
                             {'schema': 1, 'environments': [{}], 'not_examined': []}):
                path.write_text(json.dumps(document))
                with self.assertRaises(ValueError):
                    snapshot.package_audit(root, {'package_environments': []})

    def test_public_source_rejects_inconsistent_package_check_before_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root, output = Path(temp) / 'source', Path(temp) / 'output'
            root.mkdir()
            self.verified_public_tree(root)
            document = json.loads((root / 'PUBLIC_SOURCE.json').read_text())
            document['checked']['package_environments'] = ['server']
            (root / 'PUBLIC_SOURCE.json').write_text(json.dumps(document))
            with self.assertRaisesRegex(ValueError, 'checked environments'):
                snapshot.export_snapshot(root, output, 'a' * 40)
            self.assertFalse(output.exists())

    def test_freezer_notice_environment_preserves_other_groups_without_path_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root, source = Path(temp) / 'development', Path(temp) / 'public'
            root.mkdir(); source.mkdir()
            self.verified_public_tree(source)
            exporter = root / 'deploy/pc_tools/public_export.py'
            exporter.parent.mkdir(parents=True)
            exporter.write_text('fixture exporter')
            environment = Path(temp) / 'actual build environment'
            received = []
            def export(argv, **kwargs):
                received.append(kwargs['env'])
                shutil.copytree(source, Path(argv[-1]))
            with patch.dict(os.environ, {'EFANTAS_NOTICE_VENVS': 'tests=' + str(Path(temp) / 'test env')}):
                result = snapshot.export_snapshot(root, Path(temp) / 'export', 'a' * 40,
                    run=export, notice_app_env=environment)
            self.assertEqual(received[0]['EFANTAS_NOTICE_VENVS'],
                'tests=' + str(Path(temp) / 'test env') + os.pathsep + 'app=' + str(environment))
            self.assertNotIn(str(environment), json.dumps(result))
            with patch.dict(os.environ, {'EFANTAS_NOTICE_VENVS': 'app=' + str(environment)}):
                self.assertEqual(snapshot.notice_environment(environment)['EFANTAS_NOTICE_VENVS'], 'app=' + str(environment))
            with patch.dict(os.environ, {'EFANTAS_NOTICE_VENVS': 'app=' + str(Path(temp) / 'other environment')}):
                with self.assertRaisesRegex(ValueError, 'must match'):
                    snapshot.notice_environment(environment)
            with patch.dict(os.environ, {'EFANTAS_NOTICE_VENVS': 'app=' + str(environment) + os.pathsep + 'app=' + str(environment)}):
                with self.assertRaisesRegex(ValueError, 'more than once'):
                    snapshot.notice_environment(environment)

    def test_build_environment_requires_validator_pins_before_export(self):
        expected = {'PySide6': '6.9.2', 'PyInstaller': '6.22.2', 'pyinstaller-hooks-contrib': '2026.7',
                    'jsonschema': '4.25.0', 'referencing': '0.37.0', 'rfc3339-validator': '0.1.4',
                    'rfc3986-validator': '0.1.1', 'shiboken6': '6.9.2'}
        self.assertEqual(build.build_dependencies(version=expected.__getitem__), expected)
        for name in ('jsonschema', 'referencing', 'rfc3339-validator', 'rfc3986-validator'):
            with self.subTest(name=name):
                def absent(package):
                    if package == name:
                        raise importlib.metadata.PackageNotFoundError(package)
                    return expected[package]
                with self.assertRaisesRegex(ValueError, 'missing ' + name):
                    build.build_dependencies(version=absent)
                with self.assertRaisesRegex(ValueError, 'requires'):
                    build.build_dependencies(version=lambda package: '0.0' if package == name else expected[package])

    def distribution_libraries(self, folder):
        entries = []
        for name in libraries.GLIB_NAMES:
            data = b'\x7fELF synthetic distribution fixture ' + name.encode()
            (folder / name).write_bytes(data)
            entries.append({'name': name, 'sha256': hashlib.sha256(data).hexdigest()})
        notice = b'Synthetic distribution notice: /usr/share/common-licenses/LGPL-2.1.'
        (folder / 'copyright').write_bytes(notice)
        license_entries = []
        (folder / 'common-licenses').mkdir(exist_ok=True)
        for name in libraries.GLIB_LICENSES:
            data = b'Synthetic full license fixture ' + name.encode()
            (folder / 'common-licenses' / name).write_bytes(data)
            license_entries.append({'name': name, 'sha256': hashlib.sha256(data).hexdigest()})
        document = {'schema': 1, 'package': {'origin': 'Ubuntu', 'name': 'libglib2.0-0t64',
                    'version': 'fixture', 'sha256': 'a' * 64}, 'files': entries,
                    'notice_sha256': hashlib.sha256(notice).hexdigest(), 'licenses': license_entries}
        (folder / 'manifest.json').write_text(json.dumps(document))

    def test_public_system_libraries_preserve_distribution_hashes_and_copyright(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.distribution_libraries(folder)
            libraries.verified_system_libraries(folder)
            binary = folder / libraries.GLIB_NAMES[0]
            binary.write_bytes(binary.read_bytes() + b'changed')
            with self.assertRaisesRegex(ValueError, 'do not match'):
                libraries.verified_system_libraries(folder)
            self.distribution_libraries(folder)
            (folder / 'copyright').unlink()
            with self.assertRaisesRegex(ValueError, 'notice is missing'):
                libraries.verified_system_libraries(folder)

    def test_public_system_libraries_accept_ubuntu22_and_24_package_names_only(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.distribution_libraries(folder)
            document = json.loads((folder / 'manifest.json').read_text())
            for name in ('libglib2.0-0', 'libglib2.0-0t64'):
                with self.subTest(name=name):
                    document['package']['name'] = name
                    (folder / 'manifest.json').write_text(json.dumps(document))
                    self.assertEqual(libraries.verified_system_libraries(folder)['package']['name'], name)
            for name in ('libglib2.0-dev', 'libglib2.0-0t64:amd64', 'unverified-glib'):
                with self.subTest(name=name):
                    document['package']['name'] = name
                    (folder / 'manifest.json').write_text(json.dumps(document))
                    with self.assertRaisesRegex(ValueError, 'provenance'):
                        libraries.verified_system_libraries(folder)

    def test_public_system_libraries_require_every_referenced_license_text(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.distribution_libraries(folder)
            (folder / 'common-licenses' / 'LGPL-2.1').unlink()
            with self.assertRaisesRegex(ValueError, 'license text is missing'):
                libraries.verified_system_libraries(folder)
            self.distribution_libraries(folder)
            notice = b'Distribution notice: /usr/share/common-licenses/Unbundled-License.'
            (folder / 'copyright').write_bytes(notice)
            document = json.loads((folder / 'manifest.json').read_text())
            document['notice_sha256'] = hashlib.sha256(notice).hexdigest()
            (folder / 'manifest.json').write_text(json.dumps(document))
            with self.assertRaisesRegex(ValueError, 'unbundled license'):
                libraries.verified_system_libraries(folder)

    def test_public_system_libraries_select_sources_without_patching_binary_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.distribution_libraries(folder)
            original = [('libglib-2.0.so.0', '/usr/lib/local-build.so', 'BINARY'),
                        ('unrelated.so', '/usr/lib/unrelated.so', 'BINARY')]
            hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in libraries.GLIB_NAMES}
            selected = libraries.select_system_libraries(original, folder)
            self.assertIn(('unrelated.so', '/usr/lib/unrelated.so', 'BINARY'), selected)
            self.assertEqual({Path(source).name for _, source, _ in selected if Path(source).parent == folder}, set(libraries.GLIB_NAMES))
            self.assertEqual(hashes, {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in libraries.GLIB_NAMES})
            self.assertEqual(original[0][1], '/usr/lib/local-build.so')

    def test_public_system_libraries_reject_external_symlinks_and_private_build_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.distribution_libraries(folder)
            target = folder / libraries.GLIB_NAMES[0]
            target.unlink()
            target.symlink_to(folder.parent / 'outside.so')
            with self.assertRaisesRegex(ValueError, 'symlink escapes'):
                libraries.verified_system_libraries(folder)
            target.unlink()
            self.distribution_libraries(folder)
            data = b'\x7fELF' + str(Path.home()).encode()
            target.write_bytes(data)
            document = json.loads((folder / 'manifest.json').read_text())
            document['files'][0]['sha256'] = hashlib.sha256(data).hexdigest()
            (folder / 'manifest.json').write_text(json.dumps(document))
            with self.assertRaisesRegex(ValueError, 'private build path'):
                libraries.verified_system_libraries(folder)

    def test_frozen_audit_opens_compressed_code_and_nested_code_filenames(self):
        try:
            from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter
        except ImportError:
            self.skipTest('PyInstaller required for archive inspection test')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'fixture.py'
            source.write_text('def value():\n    return "private-build-marker"\n')
            pyz = root / 'code.pyz'
            ZlibArchiveWriter(str(pyz), [('fixture', str(source), 'PYMODULE')],
                              {'fixture': compile(source.read_text(), str(source), 'exec')})
            CArchiveWriter(str(root/'EfantasDesktop'), [('code.pyz', str(pyz), False, 'z')], 'libpython.so')
            self.assertNotIn(b'private-build-marker', (root/'EfantasDesktop').read_bytes())
            report = audit.inspect_bundle(root, forbidden_bytes=(b'private-build-marker',))
            self.assertFalse(report['passed'])
            self.assertGreaterEqual(report['code_objects'], 2)
            self.assertIn('private_value_in_code', {hit['rule'] for hit in report['findings']})
            self.assertNotIn('absolute_code_filename', {hit['rule'] for hit in report['findings']})
            clean = audit.inspect_bundle(root)
            self.assertTrue(clean['passed'])
            nested = compile('def nested():\n    return 1\n', '/tmp/synthetic-absolute-path.py', 'exec')
            with zipfile.ZipFile(root/'base_library.zip', 'w') as z:
                z.writestr('fixture.pyc', bytes(16) + marshal.dumps(nested))
            report = audit.inspect_bundle(root)
            self.assertIn('absolute_code_filename', {hit['rule'] for hit in report['findings']})
            self.assertNotIn('/tmp/synthetic-absolute-path.py', json.dumps(report))

    def test_builder_does_not_overwrite_existing_output_or_write_inside_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            for output in (Path(temp), ROOT / 'package-output'):
                result = subprocess.run([sys.executable, str(PACKAGING / 'build.py'), '--output', str(output)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertFalse((Path(temp) / 'build-info.json').exists())
            self.assertFalse((ROOT / 'package-output').exists())

    def test_ui_symlink_cannot_package_an_unrelated_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ui = root / 'deploy/ops_web/static/desktop'
            ui.mkdir(parents=True)
            secret = root / 'unrelated.js'
            secret.write_text('not a desktop asset')
            try:
                (ui / 'escape.js').symlink_to(secret)
            except OSError:
                self.skipTest('Host does not permit creating symlinks')
            with self.assertRaisesRegex(ValueError, 'escapes desktop'):
                manifest.inputs(root)


if __name__ == '__main__':
    unittest.main()
