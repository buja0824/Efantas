"""Offline Dockview provenance, browser exports and exact notice packaging."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / 'deploy/ops_web/static/desktop'
VENDOR = UI / 'vendor/dockview'
spec = importlib.util.spec_from_file_location(
    'workbench_vendor_manifest', ROOT / 'deploy/desktop_preview/packaging/manifest.py')
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)

EXPECTED_SHA256 = {
    'dockview.js': '8a502bb840261969b551a4304a482a3f13f1c120ad579cfa52096beac8641e22',
    'styles.css': '72a757b4d2d0d0f1e38b928b1343c85a7b09766bb2dc2c16c9e3c880f231545d',
    'LICENSE.txt': '1d56757fdc06c9b33c0f80821efe4f4b11960dd7fb6544232cff61752101f513',
}


class WorkbenchVendorTest(unittest.TestCase):
    def vendor_tree(self, root):
        folder = root / 'deploy/ops_web/static/desktop/vendor/dockview'
        folder.mkdir(parents=True)
        for name in ('LICENSE.txt', 'NOTICE.json'):
            shutil.copyfile(VENDOR / name, folder / name)
        for name in (*manifest.LOCALE_SCRIPTS, 'index.html'):
            asset = folder.parents[1] / name
            asset.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(UI / name, asset)
        return folder

    def symlink(self, source, target, **kwargs):
        try:
            source.symlink_to(target, **kwargs)
        except (NotImplementedError, OSError):
            self.skipTest('Host does not permit creating symbolic links')

    def test_upstream_bytes_and_public_package_provenance_are_pinned(self):
        notice = json.loads((VENDOR / 'NOTICE.json').read_text(encoding='utf-8'))
        self.assertEqual(notice['version'], '8.6.1')
        self.assertEqual(notice['license'], 'MIT')
        self.assertEqual(notice['public_entry_package'], 'dockview')
        self.assertEqual({entry['name'] for entry in notice['packages']}, {'dockview', 'dockview-core'})
        self.assertEqual({entry['path'] for entry in notice['files']}, set(EXPECTED_SHA256))
        for package in notice['packages']:
            with self.subTest(package=package['name']):
                self.assertEqual(package['version'], '8.6.1')
                self.assertEqual(package['registry_tarball'],
                                 'https://registry.npmjs.org/' + package['name'] + '/-/' + package['name'] + '-8.6.1.tgz')
                self.assertTrue(package['registry_integrity'].startswith('sha512-'))
        for entry in notice['files']:
            with self.subTest(path=entry['path']):
                data = (VENDOR / entry['path']).read_bytes()
                self.assertFalse(entry['modified'])
                self.assertEqual(entry['size_bytes'], len(data))
                self.assertEqual(hashlib.sha256(data).hexdigest(), EXPECTED_SHA256[entry['path']])
                self.assertEqual(entry['sha256'], EXPECTED_SHA256[entry['path']])
        self.assertIn('Copyright (c) 2021 mathuo', (VENDOR / 'LICENSE.txt').read_text())

    def test_module_and_styles_need_no_remote_or_runtime_dependencies(self):
        javascript = (VENDOR / 'dockview.js').read_text(encoding='utf-8')
        css = (VENDOR / 'styles.css').read_text(encoding='utf-8')
        self.assertIsNone(re.search(r'^\s*import\b|\bimport\s*\(|^\s*export\b[^;\n]*\bfrom\s*[\"\']',
                                    javascript, re.MULTILINE))
        self.assertIsNone(re.search(r'\b(?:fetch|eval)\s*\(|\bnew\s+Function\s*\(', javascript))
        self.assertIsNone(re.search(r'@import\b|url\s*\(', css, re.IGNORECASE))

    def test_browser_entry_exports_load_without_network_or_dom(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is unavailable for the ESM loading check')
        script = (
            "import { readFileSync } from 'node:fs';\n"
            "const bytes = readFileSync(process.argv[1]);\n"
            "const module = await import('data:text/javascript;base64,' + bytes.toString('base64'));\n"
            "console.log(JSON.stringify({createDockview: typeof module.createDockview, theme: module.themeDark.name}));\n"
        )
        result = subprocess.run([node, '--input-type=module', '-e', script, str(VENDOR / 'dockview.js')],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'createDockview': 'function', 'theme': 'dark'})

    def test_build_manifest_includes_vendor_code_styles_and_exact_notices(self):
        files = set(manifest.inputs(ROOT))
        destination = str(Path('desktop-ui/vendor/dockview'))
        for name in ('dockview.js', 'styles.css', 'LICENSE.txt', 'NOTICE.json'):
            self.assertIn((str(VENDOR / name), destination), files)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = self.vendor_tree(root)
            ui = folder.parents[1]
            (ui / 'private.json').write_text('{"not_a_ui_asset":true}')
            (ui / 'notes.txt').write_text('Not a licensed vendor notice')
            registry = root / 'deploy/pc_tools/llm_verified.json'
            registry.parent.mkdir(parents=True)
            registry.write_text('{"entries":[]}')
            (root / 'LICENSE').write_text('Synthetic app license')
            with patch.object(manifest, 'NATIVE_MODULES', ()), patch.object(manifest, 'contract_inputs', return_value=[]):
                packaged = {Path(source).name for source, _ in manifest.inputs(root)}
            self.assertTrue({'LICENSE.txt', 'NOTICE.json'} <= packaged)
            self.assertFalse({'private.json', 'notes.txt'} & packaged)

    def test_missing_or_non_file_vendor_notices_stop_packaging(self):
        for name in ('LICENSE.txt', 'NOTICE.json'):
            for replacement_directory in (False, True):
                with self.subTest(name=name, directory=replacement_directory), tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    folder = self.vendor_tree(root)
                    missing = folder / name
                    missing.unlink()
                    if replacement_directory:
                        missing.mkdir()
                    with self.assertRaisesRegex(ValueError, 'Missing vendor notice'):
                        manifest.vendor_notice_inputs(root)

    def test_vendor_notice_cannot_escape_or_use_an_internal_symlink(self):
        for target_inside_ui in (False, True):
            with self.subTest(inside_ui=target_inside_ui), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                folder = self.vendor_tree(root)
                target = (folder if target_inside_ui else root) / 'other-license.txt'
                target.write_text('Synthetic license')
                (folder / 'LICENSE.txt').unlink()
                self.symlink(folder / 'LICENSE.txt', target)
                with self.assertRaisesRegex(ValueError, 'symbolic links|escapes desktop'):
                    manifest.vendor_notice_inputs(root)

    def test_vendor_notice_parent_directory_cannot_be_a_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = self.vendor_tree(root)
            renamed = folder.with_name('symlink-target')
            folder.rename(renamed)
            self.symlink(folder, renamed, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'symbolic links'):
                manifest.vendor_notice_inputs(root)


if __name__ == '__main__':
    unittest.main()
