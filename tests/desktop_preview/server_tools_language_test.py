"""Server-tool tabs open the older server screens in the app language and follow a change of it.

The older screens (legacy-locale.js) keep their language in page storage and start in Korean without it; their tab
profile is off the record, so nothing carried the app language before. The app now writes it into page storage before
the screen's own scripts run, sends it as the profile's Accept-Language, and switches open screens when it changes.
A language picked in a screen's own menu stays until the app language changes. The end-to-end case serves the real
screen files from a local test server on a free port.
"""
import atexit
import http.server
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from qt_test_isolation import app_language_state, isolate_qt_paths, restore_app_language

QT_ROOT = tempfile.mkdtemp(prefix='efantas-tools-language-qt-')
atexit.register(shutil.rmtree, QT_ROOT, True)
isolate_qt_paths(QT_ROOT)

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineScript
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / 'deploy/ops_web/static'


def load(name):
    spec = importlib.util.spec_from_file_location('tools_language_' + name, ROOT / 'deploy/desktop_preview' / (name + '.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


APP = QApplication.instance() or QApplication([])
launch = load('launch')
tools_module = load('server_tools')
text = launch._locale.text
NOWHERE = 'http://127.0.0.1:9'
TITLES = {'device': 'p5.ops.c47afccc7537b1', 'logs': 'p5.ops.b2c51116978e50'}     # each screen's <title> key
SCREENS = {'/': 'home.html', '/search': 'index.html', '/monitor': 'monitor.html', '/device': 'device.html', '/logs': 'logs.html',
           '/offline': 'offline.html', '/review': 'review.html'}

STORAGE_HARNESS = r'''
const vm=require('node:vm'),assert=require('node:assert/strict');
const scripts=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
function run(source,stored,options={}){
  const store=new Map(Object.entries(stored||{})),chosen=[];
  const storage={getItem:key=>store.has(key)?store.get(key):null,setItem:(key,value)=>store.set(key,String(value))};
  const window={};
  if(options.noStorage)Object.defineProperty(window,'localStorage',{get(){throw new Error('SecurityError');}});
  else window.localStorage=storage;
  if(options.ops)window.EfantasOpsLocale={choose:value=>chosen.push(value)};
  if(options.badOps)window.EfantasOpsLocale={choose:'not a function'};
  vm.runInNewContext(source,{window});
  return {store:Object.fromEntries(store),chosen};
}
const L='efantas_ops_language',S='efantas_tool_tab_language';
// a page load writes the app language and its mark once
assert.deepEqual(run(scripts.load_en0,{}).store,{[L]:'en',[S]:'en#0'});
assert.deepEqual(run(scripts.load_ko1,{}).store,{[L]:'ko',[S]:'ko#1'});
// a language picked in the screen's own menu stays while the mark is the one written last
assert.deepEqual(run(scripts.load_en0,{[L]:'ko',[S]:'en#0'}).store,{[L]:'ko',[S]:'en#0'});
// after the app language changed, the next load writes it: another language, or the same one after a change and back
assert.deepEqual(run(scripts.load_en0,{[L]:'ko',[S]:'ko#1'}).store,{[L]:'en',[S]:'en#0'});
assert.deepEqual(run(scripts.load_ko1,{[L]:'en',[S]:'en#0'}).store,{[L]:'ko',[S]:'ko#1'});
assert.deepEqual(run(scripts.load_en2,{[L]:'ko',[S]:'en#0'}).store,{[L]:'en',[S]:'en#2'});
// a load never switches the page itself, and a page without storage keeps its own default
assert.deepEqual(run(scripts.load_ko1,{},{ops:true}).chosen,[]);
assert.deepEqual(run(scripts.load_ko1,{},{noStorage:true}),{store:{},chosen:[]});
// the live form writes the language and its mark and switches the open page, even over a menu choice
assert.deepEqual(run(scripts.live_ko1,{[L]:'en',[S]:'ko#1'},{ops:true}),{store:{[L]:'ko',[S]:'ko#1'},chosen:['ko']});
assert.deepEqual(run(scripts.live_en2,{},{ops:true}),{store:{[L]:'en',[S]:'en#2'},chosen:['en']});
// an older screen without the language menu, an odd page object or no storage: no error
assert.deepEqual(run(scripts.live_en2,{}).store,{[L]:'en',[S]:'en#2'});
assert.deepEqual(run(scripts.live_en2,{},{badOps:true}).chosen,[]);
assert.deepEqual(run(scripts.live_en2,{},{ops:true,noStorage:true}).chosen,['en']);
console.log('storage ok');
'''


def pump(seconds=.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(.005)


def evaluate(page, source, timeout=10):
    result = []
    page.runJavaScript('JSON.stringify((()=>{' + source + '})())', result.append)
    end = time.monotonic() + timeout
    while not result and time.monotonic() < end:
        pump(.02)
    if not result:
        raise AssertionError('JavaScript timeout: ' + source[:80])
    return json.loads(result[0]) if result[0] else None


def wait(test, label, timeout=20):
    end, last = time.monotonic() + timeout, None
    while time.monotonic() < end:
        last = test()
        if last:
            return last
        pump(.05)
    raise AssertionError('timeout: ' + label + ' (last: ' + repr(last) + ')')


class ScreenServer(http.server.ThreadingHTTPServer):
    """Serves the real screens and their static files; everything else is a 404. Records each request's language."""
    daemon_threads = True

    def __init__(self):
        super().__init__(('127.0.0.1', 0), ScreenHandler)
        self.seen = []


class ScreenHandler(http.server.BaseHTTPRequestHandler):
    TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8'}

    def do_GET(self):
        path = urlsplit(self.path).path
        self.server.seen.append((path, self.headers.get('Accept-Language')))
        file = STATIC / SCREENS[path] if path in SCREENS else STATIC / path[len('/static/'):] if path.startswith('/static/') else None
        if file is not None:
            file = file.resolve()
        if file is None or STATIC.resolve() not in file.parents or not file.is_file():
            self.send_response(404); self.send_header('Content-Type', 'application/json'); self.end_headers()
            self.wfile.write(b'{"error":"not in this test server"}')
            return
        body = file.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', self.TYPES.get(file.suffix, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class ServerToolsLanguageTest(unittest.TestCase):
    def window(self, api_url=NOWHERE):
        # Under QT_ROOT (removed at exit): the window's browser profile may still write its folder after the window closes.
        folder = tempfile.mkdtemp(prefix='efantas-tools-language-', dir=QT_ROOT)
        previous = app_language_state(launch._locale)
        with patch.dict('os.environ', {'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'en_US.UTF-8'}):
            window = launch.PreviewWindow(Path(folder), api_url=api_url)
        def cleanup():
            window.exit_approved = True
            window.close(); window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            # The window takes the app language from LANG (a process-wide app property): give it back.
            restore_app_language(launch._locale, previous)
        self.addCleanup(cleanup)
        return window

    def open_tool(self, window, ident):
        # The window's own first setup check (a request soon after it opens) refuses tools while it is pending.
        wait(lambda: not window.connection_blocker(), 'no pending window check before opening ' + ident)
        window.server_tools.openTool(ident)
        self.assertIn(ident, window.server_tools.entries, window.server_tools.message)

    def test_the_storage_script_writes_once_keeps_a_menu_choice_and_switches_live(self):
        script = tools_module.language_script
        scripts = {'load_en0': script('en'), 'load_ko1': script('ko', generation=1), 'load_en2': script('en', generation=2),
                   'live_ko1': script('ko', live=True, generation=1), 'live_en2': script('en', live=True, generation=2)}
        result = subprocess.run(['node', '-e', STORAGE_HARNESS], input=json.dumps(scripts), text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('storage ok', result.stdout)
        for source in scripts.values():                  # page storage and the screen's own menu only
            for forbidden in ('fetch', 'XMLHttpRequest', 'qt.webChannelTransport', 'QWebChannel', 'innerHTML', 'eval('):
                self.assertNotIn(forbidden, source)

    def test_a_language_the_old_screens_lack_falls_back_to_english(self):
        self.assertEqual(tools_module.page_language('en'), 'en')
        self.assertEqual(tools_module.page_language('ko'), 'ko')
        self.assertEqual(tools_module.page_language('ja'), 'en')          # an explicit code is not normalized to Korean first
        self.assertIn('"en#0"', tools_module.language_script('ja'))
        with patch.object(tools_module._locale, 'language', lambda value=None: 'ja'):
            self.assertEqual(tools_module.page_language(), 'en')
            self.assertIn('"en#0"', tools_module.language_script())

    def test_the_profile_and_the_page_scripts_follow_the_app_language(self):
        window = self.window()
        tools = window.server_tools
        self.open_tool(window, 'device')
        def check(code, generation, *idents):
            self.assertEqual(tools.profile.httpAcceptLanguage(), code)
            self.assertEqual((tools.app_language, tools.page_generation), (code, generation))
            for ident in idents:
                page = tools.entries[ident]['page']
                scripts = {script.name(): script for script in page.scripts().toList()}
                self.assertEqual(len(page.scripts().find('efantas-server-tool-language')), 1)
                self.assertEqual(len(page.scripts().find('efantas-server-tool-image-failures')), 1)
                language = scripts['efantas-server-tool-language']
                self.assertEqual(language.sourceCode(), tools_module.language_script(code, generation=generation))
                self.assertEqual(language.injectionPoint(), QWebEngineScript.InjectionPoint.DocumentCreation)
                self.assertEqual(language.worldId(), QWebEngineScript.ScriptWorldId.MainWorld)
                self.assertFalse(language.runsOnSubFrames())
                image = scripts['efantas-server-tool-image-failures']
                self.assertEqual(image.sourceCode(), tools_module.image_failure_script())
                self.assertIn(json.dumps(text('analysis.face_blur.models_missing', locale=code), ensure_ascii=False)[1:-1], image.sourceCode())
        check('en', 0, 'device')
        window.settings_client.update('{"language":"ko"}')
        check('ko', 1, 'device')
        self.open_tool(window, 'logs')                                  # a tab opened after a change starts in the current language
        check('ko', 1, 'device', 'logs')
        window.settings_client.update('{"language":"en"}')
        check('en', 2, 'device', 'logs')
        tools.relabel()                                                 # no change: no new mark
        check('en', 2, 'device', 'logs')

    def test_a_third_app_language_is_a_change_even_where_the_screens_stay_english(self):
        # Not reachable today (the app has Korean and English): a later app language the old screens lack shows them in
        # English, and the change still replaces a language picked in a screen's own menu.
        window = self.window()
        tools = window.server_tools
        self.open_tool(window, 'device')
        app_locale = type(tools).relabel.__globals__['_locale']        # the language module the window's tools read
        with patch.object(app_locale, 'language', lambda value=None: 'ja'):
            tools.relabel()
            self.assertEqual((tools.app_language, tools.page_generation), ('ja', 1))
            self.assertEqual(tools.profile.httpAcceptLanguage(), 'ja')
            scripts = {script.name(): script for script in tools.entries['device']['page'].scripts().toList()}
            self.assertEqual(scripts['efantas-server-tool-language'].sourceCode(), tools_module.language_script('en', generation=1))

    def test_real_old_screens_start_in_the_app_language_and_follow_it(self):
        server = ScreenServer()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        window = self.window(f'http://127.0.0.1:{server.server_address[1]}')
        tools = window.server_tools
        state = lambda ident: evaluate(tools.entries[ident]['page'], 'return document.readyState==="loading"||!window.EfantasOpsLocale?null:'
                                                                  '[EfantasOpsLocale.language(),document.title];')
        expected = lambda ident, code: [code, text(TITLES[ident], locale=code)]
        def shown(ident, code, label):
            tools.tabs.setCurrentWidget(tools.entries[ident]['widget'])
            wait(lambda: state(ident) == expected(ident, code), label)
        def reload(ident):
            page = tools.entries[ident]['page']
            evaluate(page, 'window.efantasTestBeforeReload=true;return true;')
            tools.entries[ident]['view'].reload()
            wait(lambda: evaluate(page, 'return !window.efantasTestBeforeReload&&document.readyState!=="loading"&&!!window.EfantasOpsLocale;'),
                 'reloaded')
        def change(code):
            window.settings_client.update(json.dumps({'language': code}))

        self.open_tool(window, 'device')
        shown('device', 'en', 'starts in the app language (English)')
        self.assertEqual(next(language for path, language in server.seen if path == '/device'), 'en')
        change('ko')
        shown('device', 'ko', 'an open screen switches to Korean with the app')
        reload('device')
        self.assertEqual(state('device'), expected('device', 'ko'))
        self.assertEqual([language for path, language in server.seen if path == '/device'][-1], 'ko')
        change('en')
        shown('device', 'en', 'an open screen switches back to English with the app')

        # tool tabs are hidden and frozen while the language is changed in the workspace's settings
        self.open_tool(window, 'logs')
        shown('logs', 'en', 'a second screen starts in English')
        tools.tabs.setCurrentIndex(0)
        pump(.2)
        for ident in ('device', 'logs'):
            self.assertEqual(tools.entries[ident]['page'].lifecycleState(), QWebEnginePage.LifecycleState.Frozen)
        change('ko')
        shown('device', 'ko', 'a frozen screen follows once shown')
        shown('logs', 'ko', 'another frozen screen follows once shown')

        # a language picked in the screen's own menu stays across a reload until the app language changes
        evaluate(tools.entries['device']['page'], 'EfantasOpsLocale.choose("en");return true;')
        reload('device')
        self.assertEqual(state('device'), expected('device', 'en'))
        change('en')
        change('ko')
        shown('device', 'ko', 'a later app change replaces the menu choice')
        reload('device')
        self.assertEqual(state('device'), expected('device', 'ko'))

        # ... also when the change is made and undone while no tool tab is open
        evaluate(tools.entries['device']['page'], 'EfantasOpsLocale.choose("en");return true;')
        for ident in ('device', 'logs'):
            tools.closeTab(tools.tabs.indexOf(tools.entries[ident]['widget']))
        self.assertEqual(tools.entries, {})
        change('en')
        change('ko')
        self.open_tool(window, 'device')
        shown('device', 'ko', 'a screen opened after a change and back starts in the app language')


if __name__ == '__main__':
    unittest.main()
