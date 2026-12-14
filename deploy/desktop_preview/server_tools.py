"""Existing operations screens in isolated native tabs, with no desktop WebChannel.

The renderer may contact only the connected loopback origin and explicit legacy
routes. Changes require this connection's separate allow_server_tools option.
"""
from __future__ import annotations

import json
import re
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.parse import urlsplit, unquote
from PySide6.QtCore import QObject, QCoreApplication, QEvent, QUrl, Signal, Slot, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QBoxLayout, QLabel, QPushButton, QSizePolicy, QTabWidget, QVBoxLayout, QHBoxLayout, QWidget
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView

_theme_spec = spec_from_file_location('efantas_server_tools_theme', Path(__file__).with_name('native_theme.py'))
_theme = module_from_spec(_theme_spec)
_theme_spec.loader.exec_module(_theme)
_locale_spec = spec_from_file_location('efantas_server_tools_locale', Path(__file__).with_name('app_locale.py'))
_locale = module_from_spec(_locale_spec)
_locale_spec.loader.exec_module(_locale)


def _ui(key, fallback, values=None):
    return _locale.text('server_tools.' + key, values, fallback=fallback)


def image_failure_script():
    """Explain legacy image 409s inside a tool without adding a desktop bridge.

    Only re-reads the exact failed same-origin, allowlisted image URL. No raw
    image fallback, original query, credentials, execution or write endpoint.
    """
    messages = {reason: _locale.text('analysis.face_blur.' + key, fallback=fallback) for reason, key, fallback in (
        ('models_missing', 'models_missing', _ui('face_missing', 'No face detection model is available. Download it in Face blurring settings.')),
        ('anonymized_copy_missing', 'copy_missing', _ui('face_copy_missing', 'No face-blurred copy is available. Create new evidence by running the analysis again.')),
        ('processing_failed', 'processing_failed', _ui('face_failed', 'The image was not shown because face blurring failed. The original is not shown as a fallback.')),
        ('unknown', 'unavailable', _ui('face_unknown', 'The image was not shown because the face-blurring policy could not be applied.')))}
    return '''(function(){
      if(window.efantasImageFailureInstalled)return;
      window.efantasImageFailureInstalled=true;
      const messages=MESSAGES,attempted=new WeakMap();
      async function explain(image){
        if(!image||image.tagName!=='IMG'||!image.isConnected)return;
        let url;try{url=new URL(image.currentSrc||image.src,location.href);}catch(_){return;}
        if(url.origin!==location.origin||url.username||url.password||!/^\\/api\\/(?:events\\/\\d+\\/thumb\\.jpg|offline\\/[\\w.-]+\\/[\\w.-]+\\.jpg|review\\/file\\/[\\w./-]+\\.(?:jpg|jpeg|png|webp))$/.test(url.pathname))return;
        if(attempted.get(image)===url.href)return;attempted.set(image,url.href);
        const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),5000);
        try{
          const response=await fetch(url.href,{method:'GET',cache:'no-store',credentials:'same-origin',redirect:'error',signal:controller.signal});
          if(response.status!==409||!response.headers.get('content-type')?.includes('application/json')||Number(response.headers.get('content-length')||0)>65536)return;
          const text=await response.text();if(text.length>65536)return;
          const packet=JSON.parse(text);if(!packet||typeof packet!=='object'||Array.isArray(packet))return;
          const error=packet.error&&typeof packet.error==='object'&&!Array.isArray(packet.error)?packet.error:packet;
          if(error.code!=='face_safe_unavailable'||(image.currentSrc||image.src)!==url.href||!image.isConnected)return;
          const details=error.details&&typeof error.details==='object'&&!Array.isArray(error.details)?error.details:error;
          const reason=details.reason,notice=document.createElement('p');
          notice.setAttribute('role','alert');notice.dataset.efantasBlurFailure='true';
          notice.style.cssText='padding:12px;margin:8px 0;border:1px solid currentColor;line-height:1.65;color:var(--fg);background:var(--panel);white-space:normal';
          notice.textContent=messages[reason]||messages.unknown;
          const previous=image.previousElementSibling;if(previous?.dataset.efantasBlurFailure)previous.remove();
          image.before(notice);image.hidden=true;image.dataset.efantasBlurHidden='true';
        }catch(_){/* A failed diagnostic never changes the image URL. */}finally{clearTimeout(timer);}
      }
      document.addEventListener('error',event=>explain(event.target),true);
      document.addEventListener('load',event=>{const image=event.target;if(image?.tagName==='IMG'&&image.dataset.efantasBlurHidden==='true'){delete image.dataset.efantasBlurHidden;image.hidden=false;const previous=image.previousElementSibling;if(previous?.dataset.efantasBlurFailure)previous.remove();}},true);
      document.querySelectorAll('img').forEach(image=>{if(image.complete&&!image.naturalWidth)explain(image);});
    })();'''.replace('MESSAGES', json.dumps(messages, ensure_ascii=False))


# The old screens (legacy-locale.js) offer English and Korean and keep their choice in this page storage key.
LEGACY_LANGUAGES = ('en', 'ko')
LEGACY_KEY, SEEDED_KEY = 'efantas_ops_language', 'efantas_tool_tab_language'


def page_language(code=None):
    """The old screens' language for an app language (the current one by default): itself when they offer it, English otherwise."""
    code = _locale.language() if code is None else code
    return code if code in LEGACY_LANGUAGES else 'en'


def language_script(code=None, live=False, generation=0):
    """Start the old screens in the app language; with live, switch an open page to it now.

    The old screens keep their language in page storage, which lasts only while the tab profile (off the record) does.
    Next to it the app keeps a mark: the language it wrote and the count of app language changes (generation) at that
    time. A page load writes the app language only when the mark differs, so a language picked in a screen's own menu
    stays (for every tool tab, as in a browser) until the app language changes, even a change made and undone while no
    tool tab was open. The live form is sent to open pages when the app language changes: it writes the language and
    the mark and switches the page. Older screens without the language menu keep their English source text. Page
    storage only: no bridge, no network.
    """
    language = page_language(code)
    values = {'SEEDED': json.dumps(SEEDED_KEY), 'LEGACY': json.dumps(LEGACY_KEY), 'LANGUAGE': json.dumps(language),
              'MARK': json.dumps(f'{language}#{int(generation)}')}
    if live:
        body = ('try{const s=window.localStorage;s.setItem(LEGACY,LANGUAGE);s.setItem(SEEDED,MARK);}catch(_){}'
                'const ops=window.EfantasOpsLocale;if(ops&&typeof ops.choose==="function")ops.choose(LANGUAGE);')
    else:
        body = ('try{const s=window.localStorage;if(s.getItem(SEEDED)!==MARK){s.setItem(LEGACY,LANGUAGE);s.setItem(SEEDED,MARK);}}'
                'catch(_){/* no page storage (about:blank): the page keeps its own default */}')
    return re.sub(r'\b(SEEDED|LEGACY|LANGUAGE|MARK)\b', lambda match: values[match.group(1)], '(function(){' + body + '})();')


def theme_script(theme):
    """Local presentation only. No server code, response text or access changes."""
    c = _theme.colors(theme)
    aliases = dict(bg=c['canvas'], panel=c['surface'], card=c['surface_alt'], line=c['border'],
                   fg=c['text'], dim=c['muted'], acc=c['accent'], warn=c['warning'], bad=c['danger'], ok=c['success'])
    css = ':root{'+''.join('--'+key+':'+value+';' for key, value in aliases.items())+'color-scheme:'+_theme.normalize(theme)+';}'
    css += '''
      body{line-height:1.65}h2{text-transform:none;letter-spacing:0;font-size:15px;line-height:1.5}
      .panel{padding:18px}.muted,.status-msg,.note{font-size:13px;line-height:1.65}
      .row{gap:10px;margin-top:12px}.row label{font-size:13px;white-space:normal}
      .kv{gap:7px 12px}.tbl th,.tbl td{padding:9px 10px}
      .attrs span,.report,.lg .report,.msg.a{background:var(--card)}
      input,select,textarea{line-height:1.5}input::placeholder,textarea::placeholder{color:var(--dim);opacity:1}
      button{color:ACCENT_INK;line-height:1.4}button.ghost{color:var(--fg)}
      button:disabled{opacity:1;background:DISABLED;color:DISABLED_INK;border:1px solid var(--line)}
      a{color:var(--acc)}.nosig{color:#e6f0e9}
      pre,.joblog{line-height:1.65;overflow-wrap:anywhere}.joblog,.lg pre.json{font-size:13px}
      .panel,.card,.grid>*{min-width:0}.tiles.many{grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr))}
      @media(max-width:1000px){.grid,.grid.logs,.grid.dev,.grid.mon{grid-template-columns:1fr}.top{gap:14px;flex-wrap:wrap}}
    '''.replace('ACCENT_INK', c['accent_ink']).replace('DISABLED_INK', c['disabled_ink']).replace('DISABLED', c['disabled'])
    return '(function(){if(!document.head)return;let s=document.getElementById("efantas-tool-theme");if(!s){s=document.createElement("style");s.id="efantas-tool-theme";document.head.append(s);}s.textContent='+json.dumps(css)+';document.documentElement.dataset.efantasToolTheme='+json.dumps(_theme.normalize(theme))+';})();'


class ToolSurface(QWidget):
    """Wrap native toolbar controls when the embedded tool pane is narrow."""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        bar = getattr(self, 'toolbar', None)
        if bar:
            bar.setDirection(QBoxLayout.Direction.TopToBottom if self.width() < 720 else QBoxLayout.Direction.LeftToRight)

TOOLS = {
    'offline': ('Recorded video analysis', '/offline'),
    'logs': ('Logs and server LLM', '/logs'),
    'review': ('Data review', '/review'),
    'device': ('Advanced device and model controls', '/device'),
    'search': ('Advanced search and local LLM settings', '/search'),
    'monitor': ('Performance and live view', '/monitor'),
    'dashboard': ('Server dashboard', '/'),
}
def tool_title(ident):
    return _ui(ident, TOOLS[ident][0])


PAGES = {value[1] for value in TOOLS.values()}
READ = {'/api/home', '/api/state', '/api/stream', '/api/device', '/api/monitor',
        '/api/monitor/frame.jpg', '/api/monitor/stream.mjpg', '/api/offline', '/api/logs', '/api/review/sessions', '/api/chain/capabilities', '/api/connection/descriptor', '/api/device/inputs', '/api/inputs/jobs', '/api/inputs/stream', '/api/runtime', '/api/device/job'}
WRITE = {'/api/search', '/api/search/stop', '/api/search/refine', '/api/search/edge',
         '/api/device/control', '/api/device/deploy', '/api/device/layer', '/api/device/remove_layer',
         '/api/offline', '/api/logs/sync', '/api/chat', '/api/chat/stream', '/api/review/label', '/api/review/pair', '/api/chain/validate', '/api/device/job/cancel', '/api/inputs/upload', '/api/inputs/stream'}
STATIC = {'/static/'+name for name in ('styles.css','home.js','app.js','device.js','monitor.js','offline.js','logs.js','review.js',
                                       # the old screens' shared language data: data and a text helper only — no bridge, no network
                                       'desktop/locales/en.js','desktop/locales/ko.js','desktop/locales/catalog.js','desktop/locale.js','legacy-locale.js')}


def allowed(origin, url, method='GET', writes=False, available=True):
    if not available:
        return False
    try:
        target, source = urlsplit(url), urlsplit(origin)
        same = (target.scheme, target.hostname, target.port) == (source.scheme, source.hostname, source.port)
    except (ValueError, TypeError):
        return False
    if not same or target.username is not None or target.password is not None:
        return False
    path = unquote(target.path)
    if '\\' in path or any(part in ('.','..') for part in path.split('/')):
        return False
    if method == 'POST':
        return writes and (path in WRITE or bool(re.fullmatch(r'/api/inputs/jobs/up_[0-9]+_[0-9a-f]+/cancel', path)))
    if method != 'GET':
        return False
    return path in PAGES | READ | STATIC or bool(re.fullmatch(
        r'/api/inputs/jobs/up_[0-9]+_[0-9a-f]+|/api/events/\d+/thumb\.jpg|/api/offline/[\w.-]+/[\w.-]+|/api/review/(?:session|segment|file)/[\w.-]+/[\w.-]+/[\w.-]+(?:/[\w./-]+)?', path))


class Interceptor(QWebEngineUrlRequestInterceptor):
    denied = Signal(str)

    def __init__(self, origin, writes, parent):
        super().__init__(parent)
        self.origin, self.writes, self.available = origin, writes, True
        self.requests = []
        self.capability_guard = lambda action: ''

    def interceptRequest(self, info):
        url = info.requestUrl().toString()
        method = bytes(info.requestMethod()).decode('ascii', errors='replace')
        if url == 'about:blank':
            return
        ok = allowed(self.origin, url, method, self.writes, self.available)
        path = urlsplit(url).path
        action = {'/api/search':'start_search', '/api/search/refine':'start_search', '/api/search/edge':'start_search',
                  '/api/device/deploy':'deploy', '/api/offline':'offline', '/api/device/control':'start_search'}.get(path)
        reason = self.capability_guard(action) if method == 'POST' and action else ''
        if reason:
            ok = False
            self.denied.emit(reason)
        self.requests.append((method, path, ok))
        self.requests = self.requests[-500:]
        if not ok:
            info.block(True)
            if method != 'GET' and not reason:
                self.denied.emit(_ui('readonly_error', 'This connection is view only. Enable server-tool changes in Device connection > Features.') if not self.writes else _ui('unsupported_request', 'This server tool does not support that request.'))


class ToolPage(QWebEnginePage):
    def __init__(self, profile, origin, parent):
        super().__init__(profile, parent)
        self.origin = origin
        self.errors = []
        self.featurePermissionRequested.connect(lambda url, feature:self.setFeaturePermission(url, feature, self.PermissionPolicy.PermissionDeniedByUser))
        self.certificateError.connect(lambda error:error.rejectCertificate())

    def acceptNavigationRequest(self, url, navigation, main):
        return url.toString() == 'about:blank' or (allowed(self.origin, url.toString()) and url.path() in PAGES)

    def createWindow(self, _kind):
        return None

    def chooseFiles(self, _mode, _old, _mime):
        return []

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.errors.append(str(message)[:300])
            self.errors = self.errors[-100:]


class _Relay(QObject):
    """Passes a signal from an object that outlives the window (the theme registry) to a handler of its parent. The handler
    stays out of the parent's meta-object, which the page can call (a page call with a non-window argument crashed the app),
    and Qt cuts the connection when this child goes with its parent."""

    def __init__(self, parent, target):
        super().__init__(parent)
        self._target = target

    def relay(self, *args):
        self._target(*args)


class ServerTools(QObject):
    stateChanged = Signal(str)

    def __init__(self, window, origin=None, writes=False):
        super().__init__(window)
        self.window, self.origin, self.writes = window, origin, bool(writes)
        self.closed = False
        self.entries = {}
        self.message = ''
        self.tabs = QTabWidget(window)
        self.tabs.setTabBarAutoHide(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(False)
        self.tabs.addTab(window.view, _ui('workspace', 'Workspace'))
        self.tabs.setObjectName('server-tools-tabs')
        _theme.apply(self.tabs, window)
        self._theme_relay = _Relay(self, self._theme_changed); _theme.registry().changed.connect(self._theme_relay.relay)
        # The workspace itself can be closed only through the application window.
        self.tabs.tabBar().setTabButton(0, self.tabs.tabBar().ButtonPosition.RightSide, None)
        self.tabs.tabCloseRequested.connect(self.closeTab)
        self.tabs.currentChanged.connect(self._active)
        window.setCentralWidget(self.tabs)
        self.profile = None
        self.interceptor = None
        self.app_language = _locale.language()   # the app language the tool pages were last given
        self.page_generation = 0                 # counts its changes; part of the page-storage mark (language_script)

    def _theme_changed(self, window, theme):
        if window is not self.window or self.closed:
            return
        for item in self.entries.values():
            self._apply_web_theme(item)

    def _apply_web_theme(self, item):
        page = item['page']
        theme = _theme.get_theme(self.window)
        page.setBackgroundColor(QColor(_theme.colors(theme)['canvas']))
        old = item.get('theme_script')
        if old is not None:
            page.scripts().remove(old)
        script = QWebEngineScript()
        script.setName('efantas-server-tool-theme')
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(False)
        source = theme_script(theme)
        script.setSourceCode(source)
        page.scripts().insert(script)
        item['theme_script'] = script
        page.runJavaScript(source)

    def _apply_page_language(self, item, live=False):
        """The page scripts that carry the app language: the old screens' language and the image-failure notices.

        Both are replaced for the next page load; with live, the open page switches its language now. Notices already
        shown and the open page's next image notice keep the language the page loaded in, until it reloads.
        """
        page = item['page']
        for key, name, point, source in (
                ('language_script', 'efantas-server-tool-language', QWebEngineScript.InjectionPoint.DocumentCreation,
                 language_script(generation=self.page_generation)),
                ('image_script', 'efantas-server-tool-image-failures', QWebEngineScript.InjectionPoint.DocumentReady, image_failure_script())):
            old = item.get(key)
            if old is not None:
                page.scripts().remove(old)
            script = QWebEngineScript()
            script.setName(name)
            script.setInjectionPoint(point)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            script.setSourceCode(source)
            page.scripts().insert(script)
            item[key] = script
        if live:
            page.runJavaScript(language_script(live=True, generation=self.page_generation))

    def invalidateFaceBlurImages(self):
        """Reload existing display tabs after a policy change; never send writes."""
        for item in self.entries.values():
            item['view'].reload()

    def _ensure_profile(self):
        if self.profile is not None:
            return
        self.profile = QWebEngineProfile(self)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
        self.profile.setHttpAcceptLanguage(_locale.language())      # what the tool pages' requests tell the server
        self.profile.downloadRequested.connect(lambda download:download.cancel())
        self.interceptor = Interceptor(self.origin, self.writes, self)
        self.interceptor.capability_guard = getattr(getattr(self.window, 'compatibility_client', None), 'blocker', lambda action: '')
        self.interceptor.denied.connect(lambda message: self._notice(message))   # a lambda: a plain method wired now would stop stateChanged
        self.profile.setUrlRequestInterceptor(self.interceptor)

    @Slot()
    def refresh(self):
        if not self.closed:
            self.stateChanged.emit(json.dumps({'supported':bool(self.origin), 'writable':self.writes,
                'available':bool(self.origin) and not self.window.transport_failed,
                'open':list(self.entries), 'message':self.message}, ensure_ascii=False))

    def _notice(self, message):
        self.message = message
        for item in self.entries.values():
            item['status'].setText(message)
            item['notice'] = True                 # a language change keeps it (it was written in the language of its moment)
        self.refresh()

    @Slot(str)
    def openTool(self, ident):
        if self.closed or ident not in TOOLS or not self.origin or self.window.transport_failed:
            self._notice(_ui('connect_first', 'Connect a server to use this tool.'))
            return
        if ident in self.entries:
            item = self.entries[ident]
            self.tabs.setCurrentWidget(item['widget'])
            if item['page'].url().path() != TOOLS[ident][1]:
                item['view'].setUrl(QUrl(self.origin+TOOLS[ident][1]))
            return
        if len(self.entries) >= 3:
            self._notice(_ui('limit', 'You can open up to three server tools. Close an existing tool tab first.'))
            return
        # Do not mix a legacy operation with a native command awaiting reconciliation.
        reason = self.window.connection_blocker()
        if reason:
            self._notice(reason)
            return
        self._ensure_profile()
        title, path = tool_title(ident), TOOLS[ident][1]
        widget = ToolSurface(self.tabs)
        widget.setObjectName('server-tool-surface')
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        widget.toolbar = bar
        back = QPushButton(_ui('back', '← Workspace'))
        back.clicked.connect(lambda:self.tabs.setCurrentIndex(0))
        reload = QPushButton(_ui('refresh', 'Refresh'))
        face_blur = QPushButton(_locale.text('analysis.face_blur.settings', fallback=_ui('face_settings', 'Face blurring settings')))
        def open_face_blur():
            self.tabs.setCurrentIndex(0)
            opener = getattr(getattr(self.window, 'task_extensions', None), 'openFaceBlurSettings', None)
            if callable(opener): opener()
        face_blur.clicked.connect(open_face_blur)
        close = QPushButton(_ui('close', 'Close tab'))
        mode = QLabel()
        mode.setObjectName('server-tool-mode')
        mode.setWordWrap(True)
        mode.setTextFormat(Qt.TextFormat.PlainText)
        bar.addWidget(back);bar.addWidget(mode);bar.addStretch();bar.addWidget(face_blur);bar.addWidget(reload);bar.addWidget(close)
        layout.addLayout(bar)
        status = QLabel()
        status.setTextFormat(Qt.TextFormat.PlainText)
        status.setObjectName('server-tool-status')
        status.setWordWrap(True)
        layout.addWidget(status)
        view = QWebEngineView(widget)
        page = ToolPage(self.profile, self.origin, view)
        self.entries[ident] = item = dict(widget=widget, view=view, page=page, status=status, failed=False)
        self._apply_page_language(item)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        view.setPage(page)
        view.setZoomFactor(self.window.desktop_settings.zoom/100)
        layout.addWidget(view,1)
        def labels():
            # Applied now and again when the app language changes (relabel).
            back.setText(_ui('back', '← Workspace'))
            reload.setText(_ui('refresh', 'Refresh'))
            face_blur.setText(_locale.text('analysis.face_blur.settings', fallback=_ui('face_settings', 'Face blurring settings')))
            close.setText(_ui('close', 'Close tab'))
            mode.setText(_ui('writable', 'Changes enabled') if self.writes else _ui('readonly', 'View only'))
            item = self.entries.get(ident)
            if item is not None and item.get('notice'):
                pass                              # a notice stays until something replaces it, as before
            elif item is not None and item.get('failed'):
                status.setText(_ui('load_failed', 'Could not load this screen. Check the server connection and tool support, then refresh.'))
            else:
                status.setText(_ui('llm_note', 'The LLM in this tab uses the server settings. Closing the tab may leave server operations running.')
                               if self.writes else _ui('readonly_note', 'This connection is view only. Enable server-tool changes in Device connection > Features to run or save changes.'))
        item['labels'] = labels
        labels()
        self._apply_web_theme(self.entries[ident])
        reload.clicked.connect(view.reload)
        close.clicked.connect(lambda:self.closeTab(self.tabs.indexOf(widget)))
        view.loadFinished.connect(lambda ok:self._loaded(ident,ok))
        page.urlChanged.connect(lambda url:self._title(widget,url,tool_title(ident)))   # the current language, not the one at opening
        index = self.tabs.addTab(widget,title)
        self.tabs.setCurrentIndex(index)
        self.message = ''
        view.setUrl(QUrl(self.origin+path))
        self.refresh()

    def relabel(self):
        """Tab names, tool-tab controls and the open tool pages in the current app language."""
        if self.closed:
            return
        self.tabs.setTabText(0, _ui('workspace', 'Workspace'))
        language = _locale.language()
        if self.profile is not None:
            self.profile.setHttpAcceptLanguage(language)
        # A change of the app language, even one the old screens show in the same language (a later third app language
        # falls back to English), replaces a language picked in a screen's own menu.
        switch = language != self.app_language
        if switch:
            self.app_language, self.page_generation = language, self.page_generation + 1
        for ident, item in self.entries.items():
            item['labels']()
            self._title(item['widget'], item['page'].url(), tool_title(ident))
            self._apply_page_language(item, live=switch)

    def _title(self, widget, url, fallback):
        label = next((tool_title(key) for key, value in TOOLS.items() if value[1]==url.path()),fallback)
        self.tabs.setTabText(self.tabs.indexOf(widget),label)

    def _loaded(self, ident, ok):
        item = self.entries.get(ident)
        if item is not None:
            item['failed'] = not ok
            if not ok:
                item['notice'] = False
                item['status'].setText(_ui('load_failed', 'Could not load this screen. Check the server connection and tool support, then refresh.'))
            self._active(self.tabs.currentIndex())

    def _active(self, _index):
        current = self.tabs.currentWidget()
        for item in self.entries.values():
            page = item['page']
            active = item['widget'] is current
            page.setVisible(active)
            page.setLifecycleState(QWebEnginePage.LifecycleState.Active if active else QWebEnginePage.LifecycleState.Frozen)

    @Slot(int)
    def closeTab(self, index):
        if index <= 0:
            return
        widget = self.tabs.widget(index)
        ident = next((key for key,value in self.entries.items() if value['widget'] is widget), None)
        if ident is None:
            return
        item = self.entries.pop(ident)
        item['view'].stop()
        self.tabs.removeTab(index)
        item['page'].deleteLater()
        QCoreApplication.sendPostedEvents(item['page'],QEvent.Type.DeferredDelete)
        widget.deleteLater()
        self.refresh()

    def disconnect(self):
        if self.interceptor:
            self.interceptor.available = False
        for item in list(self.entries.values()):
            self.closeTab(self.tabs.indexOf(item['widget']))
        self._notice(_ui('disconnected', 'Server disconnected. Reconnect to the same server in Device connection.'))

    def close(self):
        self.closed = True
        self.disconnect()
        if self.profile:
            self.profile.deleteLater()
            QCoreApplication.sendPostedEvents(self.profile,QEvent.Type.DeferredDelete)
            self.profile = None
