"""Actual legacy screen routes remain usable without expanding native access."""
import json as _fixture_json
from pathlib import Path as _FixturePath

# Keep localized contract data separate from the English test source.
_KO = _fixture_json.loads(
    (_FixturePath(__file__).resolve().parent / "fixtures" / "ko" / "server_tools_test.json").read_text(encoding="utf-8")
)

import importlib.util
import json
from pathlib import Path
import re
import subprocess
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('server_tools', ROOT/'deploy/desktop_preview/server_tools.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
ORIGIN = 'http://127.0.0.1:8790'


class PolicyTest(unittest.TestCase):
    def test_legacy_409_is_plain_text_and_exact_same_origin_get_without_original_fallback(self):
        harness = _KO["text_0d671fdfa0a6"]
        result = subprocess.run(['node','-e',harness],input=json.dumps(mod.image_failure_script()),text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_image_failure_helper_has_only_same_origin_read_diagnostics(self):
        script=mod.image_failure_script()
        self.assertIn("url.origin!==location.origin",script)
        self.assertIn("response.status!==409",script)
        self.assertIn("error.code!=='face_safe_unavailable'",script)
        self.assertIn("method:'GET'",script)
        for forbidden in ('face_safe=original','fetch(original','QWebChannel','method:\'POST\'','innerHTML='):
            self.assertNotIn(forbidden,script)
        self.assertIn('notice.textContent=',script)
    def test_existing_screen_assets_and_endpoints(self):
        for path in mod.PAGES | mod.READ | mod.STATIC:
            self.assertTrue(mod.allowed(ORIGIN, ORIGIN+path+'?cam=fixture'))
        for path in mod.WRITE:
            self.assertFalse(mod.allowed(ORIGIN, ORIGIN+path, 'POST'))
            self.assertTrue(mod.allowed(ORIGIN, ORIGIN+path, 'POST', True))
        for path in ['/api/events/12/thumb.jpg', '/api/offline/20260921/x.jpg',
                     '/api/review/session/test/v1/one', '/api/review/segment/test/v1/one',
                     '/api/review/file/test/v1/one/keyframes/1.jpg']:
            self.assertTrue(mod.allowed(ORIGIN, ORIGIN+path))

    def test_every_asset_an_old_screen_loads_is_allowed(self):
        """The server tools tab blocks what is not listed: a script an old screen loads but the list lacks breaks that screen in the app
        while it still works in a browser. The desktop app's own scripts stay blocked (platform.js)."""
        import re
        pages = {'/': 'home.html', '/search': 'index.html', '/monitor': 'monitor.html', '/device': 'device.html', '/logs': 'logs.html',
                 '/offline': 'offline.html', '/review': 'review.html'}
        self.assertEqual(set(pages), mod.PAGES)
        static = ROOT / 'deploy/ops_web/static'
        seen = 0
        for page, name in pages.items():
            html = (static / name).read_text(encoding='utf-8')
            for path in re.findall(r'(?:src|href)="(/static/[^"?#]+)', html):
                seen += 1
                self.assertTrue(mod.allowed(ORIGIN, ORIGIN + path), f'{name} loads {path}, which the server tools tab blocks')
                self.assertTrue((static / path[len('/static/'):]).is_file(), path)
        self.assertGreater(seen, 30)
        self.assertFalse(mod.allowed(ORIGIN, ORIGIN + '/static/desktop/platform.js'))

    def test_no_bypass(self):
        for url in ['file:///etc/passwd', 'https://example.com/api/state',
                    'http://127.0.0.1:8791/api/state', 'http://localhost:8790/api/state',
                    'http://user@127.0.0.1:8790/api/state', 'http://[broken',
                    'http://127.0.0.1:wrong/api/state', ORIGIN+'/static/../server.py',
                    ORIGIN+'/api/review/file/a/b/c/%2e%2e/session.json',
                    ORIGIN+'/api/review/file/a/b/c/%5csecret', ORIGIN+'/static/desktop/platform.js',
                    ORIGIN+'/api/tasks', ORIGIN+'/api/train', ORIGIN+'/api/shutdown']:
            self.assertFalse(mod.allowed(ORIGIN, url, writes=True), url)
        for method in ['PUT', 'DELETE', 'OPTIONS', 'PATCH']:
            self.assertFalse(mod.allowed(ORIGIN, ORIGIN+'/api/search', method, True))
        self.assertFalse(mod.allowed(ORIGIN, ORIGIN+'/api/search', 'POST', True, False))

    def test_screen_inventory_matches_backend(self):
        source = (ROOT/'deploy/ops_web/server.py').read_text()
        pages = set(re.findall(r'@app.get\("(/(?:offline|logs|review|device|search|monitor)?)"\)', source))
        # Review is registered by its separate router.
        pages.add('/review')
        self.assertEqual(pages, mod.PAGES)



class PublishedObjectTest(unittest.TestCase):
    def test_opening_the_first_tool_adds_no_method_to_the_published_object(self):
        # the methods of a published object's meta-object: wiring a plain method after the page has subscribed adds one, and the page then stops getting its signals (bridge_slot_signature_test)
        from PySide6.QtCore import QObject
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        def signatures(o):
            meta = o.metaObject(); return [meta.method(i).methodSignature().data().decode() for i in range(meta.methodCount())]
        tools = mod.ServerTools.__new__(mod.ServerTools); QObject.__init__(tools)   # only what _ensure_profile reads
        tools.profile, tools.origin, tools.writes, tools.window = None, ORIGIN, False, SimpleNamespace()
        tools.entries, tools.refresh = {}, lambda: None                                  # and what the notice touches
        before = signatures(tools)
        tools._ensure_profile()
        self.assertIsNotNone(tools.interceptor)
        self.assertEqual(signatures(tools), before)
        tools.interceptor.denied.emit('view only'); app.processEvents()
        self.assertEqual(tools.message, 'view only', 'the denial still reaches the tool notice')
        from PySide6.QtCore import QCoreApplication, QEvent                             # the web profile goes before the app does
        tools.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete); app.processEvents()

    def test_a_theme_change_reaches_the_tools_without_a_page_callable_method(self):
        # The theme registry outlives the window, so its signal reaches the handler through an unpublished child: the
        # handler is not a method the page can call (a page call with a non-window argument crashed the app), and the
        # connection goes with the window.
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication, QMainWindow, QWidget
        app = QApplication.instance() or QApplication([])
        window = QMainWindow(); window.view = QWidget()
        tools = mod.ServerTools(window, ORIGIN)
        meta = tools.metaObject()
        self.assertNotIn('_theme_changed', [meta.method(i).name().data().decode() for i in range(meta.methodCount())])
        seen = []; tools.entries = {'tool': {'page': None}}; tools._apply_web_theme = seen.append
        registry = mod._theme.registry()
        registry.changed.emit(window, 'dark'); registry.changed.emit(QWidget(), 'dark')
        self.assertEqual(seen, [{'page': None}], 'only the theme of its own window reaches the tools')
        window.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete); app.processEvents()
        registry.changed.emit(window, 'light')
        self.assertEqual(len(seen), 1, 'nothing reaches the tools after the window goes')


if __name__ == '__main__': unittest.main()
