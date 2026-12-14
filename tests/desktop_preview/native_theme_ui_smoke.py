"""Real Qt theme propagation through LLM forms and seven read-only server tools.

Server documents use the isolated real ops fixture. The local-model catalog is
synthetic; no model, external LLM, account import, deployment or command is run.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'native_theme_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
import os
from pathlib import Path
import time
import traceback

from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from qt_test_isolation import isolate_qt_paths

from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLabel, QLineEdit, QScrollArea, QTabWidget

from sample_server import ROOT, SampleServer
from inline_llm_connection_test import FixtureLocalClient, ready
from native_theme_test import contrast

WEB_CONTRAST = r'''
function rgba(value){const p=value.match(/[\d.]+/g)?.map(Number)||[];return p.length>=3?[p[0],p[1],p[2],p[3]??1]:[0,0,0,0];}
function over(a,b){const x=a[3]+b[3]*(1-a[3]);return x?[0,1,2].map(i=>(a[i]*a[3]+b[i]*b[3]*(1-a[3]))/x).concat(x):[0,0,0,0];}
function bg(n){const p=[];for(let e=n;e;e=e.parentElement)p.unshift(e);return p.reduce((v,e)=>over(rgba(getComputedStyle(e).backgroundColor),v),[255,255,255,1]);}
function lum(a){const c=a.slice(0,3).map(x=>x/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return .2126*c[0]+.7152*c[1]+.0722*c[2];}
return [...document.querySelectorAll('button,a,label,.muted,.status-msg,.badge,h1,h2,p,.kv')].filter(e=>{
 const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&!e.disabled&&s.visibility!=='hidden'&&s.display!=='none'
 &&Number(s.opacity)>.95&&[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim());
}).slice(0,48).map(e=>{const b=bg(e),f=over(rgba(getComputedStyle(e).color),b),a=lum(f),z=lum(b);return {tag:e.tagName,classes:e.className,text:e.textContent.trim().slice(0,80),contrast:(Math.max(a,z)+.05)/(Math.min(a,z)+.05)};});
'''


def load(name):
    spec = importlib.util.spec_from_file_location('theme_ui_'+name, ROOT/'deploy/desktop_preview'/(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    os.environ['EFANTAS_NO_ENV_FILES'] = '1'
    os.environ['EFANTAS_HOME'] = str(args.out/'server')
    os.environ['EFANTAS_EXTRA_MODELS'] = str(args.out/'server/extra_detectors.json')
    isolate_qt_paths(args.out / 'qt-isolation')
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    host, theme = load('launch'), load('native_theme')
    fixture = SampleServer(args.out/'server')
    fixture.seed_configuration()
    fixture.seed_domains()
    # Theme testing needs an LLM status document, never the real endpoint's
    # refresh=1 probe of the host's llama-server or external provider routing.
    fixture.layer_responses['/api/llm/status'] = (200, {
        'effective': {'query_compile': {'profile': 'sample'}},
        'local': {'ready': False}, 'external': {}, 'credentials': {}, 'hints': []}, 0)
    fixture.legacy_tools_enabled = True
    fixture.start()
    window, checks, palettes, failure, tool_errors, web_contrasts = None, [], [], None, [], []
    real_local_client = None

    def wait(predicate, seconds=18):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            if predicate():
                return
            QTest.qWait(25)
        raise AssertionError('Native theme UI condition timed out')

    def js(page, code):
        values = []
        page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        value = json.loads(values[0] or '{}')
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, condition, **details):
        checks.append({'name': name, 'ok': bool(condition), **details})
        if not condition:
            raise AssertionError(name)

    def switch(mode):
        js(window.page, 'EfantasWorkbenchTheme.set('+json.dumps(mode)+');return true')
        wait(lambda: theme.get_theme(window) == mode)
        QTest.qWait(80)

    def pair(widget, role, background, *, mode, name):
        fg = widget.palette().color(role).name()
        ratio = contrast(fg, background)
        palettes.append({'theme': mode, 'name': name, 'foreground': fg, 'background': background, 'contrast': round(ratio, 3)})
        check(mode+' '+name+' readable', ratio >= 4.5, contrast=round(ratio, 3))

    try:
        window = host.PreviewWindow(korean_profile(args.out/'profile'), api_url=f'http://127.0.0.1:{fixture.port}')
        window.compatibility_client.close()
        window.resize(1280, 900)
        window.show()
        wait(lambda: js(window.page, 'return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!EfantasPlatform.windowChrome'))
        wait(lambda: js(window.page, 'return EfantasDesktop.provider.snapshot().connected===true'))
        real_local_client = window.local_llm_client
        real_local_client.close()
        window.local_llm_client = FixtureLocalClient(window)
        window.local_llm_client.state = ready()
        assistant = window.assistant_client
        # Startup reads can still be in flight after the dashboard is ready.
        # Finish them before replacing the read methods and seeding raw labels;
        # otherwise a late response overwrites the synthetic state mid-check.
        wait(lambda: not assistant.server_pending and assistant.local_reply is None)
        assistant.refreshServer = lambda: None
        assistant.refreshLocalAssistant = lambda: None
        assistant.server_state = {'status': 'ready', 'title': 'RAW <server> : --keep', 'message': _KO['text_001']}
        assistant.openSettings()
        dialog = assistant.dialog
        tabs = dialog.findChild(QTabWidget, 'llm-connection-method')
        field = dialog.findChild(QLineEdit, 'chat-model')
        secret = dialog.findChild(QLineEdit, 'chat-key')
        field.setText('fixture-model')
        input_changes = []
        field.textChanged.connect(input_changes.append)
        for mode in ('light', 'dark'):
            switch(mode)
            c = theme.colors(mode)
            for index, name in enumerate(('external', 'local', 'mcp')):
                tabs.setCurrentIndex(index)
                QTest.qWait(80)
                check(mode+' '+name+' stays embedded', not dialog.isWindow() and dialog.isVisible())
                window.grab().save(str(args.out/(mode+'-llm-'+name+'.png')))
            tabs.setCurrentIndex(0)
            pair(field, QPalette.ColorRole.Text, c['input'], mode=mode, name='input')
            pair(field, QPalette.ColorRole.PlaceholderText, c['input'], mode=mode, name='placeholder')
            raw = dialog.findChild(QLabel, 'server-llm-status')
            check(mode+' raw server label is preserved', raw.text() == assistant.server_text() and '<b>' in raw.text()
                  and raw.textFormat().name == 'PlainText')
            pair(raw, QPalette.ColorRole.WindowText, c['canvas'], mode=mode, name='raw server text')
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            error = dialog.findChild(QLabel, 'llm-connection-error')
            check(mode+' invalid key keeps the existing validation guard and shows error on the current tab',
                  bool(error.text()) and error.isVisible() and dialog.isVisible() and not assistant.key)
            pair(error, QPalette.ColorRole.WindowText, c['canvas'], mode=mode, name='validation error')
            tabs.setCurrentIndex(1)
            title = dialog.findChild(QLabel, 'local-connection-next-title')
            pair(title, QPalette.ColorRole.WindowText, c['canvas'], mode=mode, name='local next action')
            check(mode+' local model raw title is preserved', '<Fixture small>' in dialog.findChild(QLabel, 'local-connection-details').text())
        check('theme changes never edit model/password fields', not input_changes and field.text() == 'fixture-model'
              and secret.echoMode() == QLineEdit.EchoMode.Password and not secret.text())
        window.resize(850, 650)
        QTest.qWait(80)
        scroll = dialog.findChild(QScrollArea, 'local-connection-scroll')
        check('short local panel provides real scrolling', scroll.verticalScrollBar().maximum() > 0)
        window.grab().save(str(args.out/'dark-local-short.png'))
        dialog.reject()
        window.local_llm_client = real_local_client
        window.resize(1280, 900)
        for mode in ('light', 'dark'):
            switch(mode)
            for ident, selector in (('offline', '#btn-run'), ('logs', '#btn-ask'), ('review', '#sessions'),
                                    ('device', '#btn-refresh'), ('search', '#btn-start'), ('monitor', 'canvas'), ('dashboard', 'nav')):
                window.server_tools.openTool(ident)
                item = window.server_tools.entries[ident]
                page = item['page']
                wait(lambda: js(page, 'return !!document.querySelector('+json.dumps(selector)+')&&document.documentElement.dataset.efantasToolTheme==='+json.dumps(mode)))
                data = js(page, 'const s=getComputedStyle(document.body);return {theme:document.documentElement.dataset.efantasToolTheme,bg:s.backgroundColor,fg:s.color,heading:document.querySelector("h1,h2")?.textContent,channel:!!window.qt}')
                c = theme.colors(mode)
                expected_rgb = 'rgb('+', '.join(str(int(c['canvas'][i:i+2], 16)) for i in (1, 3, 5))+')'
                check(mode+' '+ident+' theme reaches actual server document', data['theme'] == mode and data['bg'] == expected_rgb, document=data)
                check(mode+' '+ident+' isolated read-only permissions stay unchanged', page.webChannel() is None
                      and page.profile().isOffTheRecord() and not window.server_tools.writes and not item['view'].isHidden())
                rows = js(page, WEB_CONTRAST)
                web_contrasts.extend({'theme': mode, 'tool': ident, **row} for row in rows)
                check(mode+' '+ident+' visible text meets contrast', bool(rows) and all(row['contrast'] >= 4.5 for row in rows),
                      samples=len(rows), low=[row for row in rows if row['contrast'] < 4.5])
                if mode == 'light' and ident == 'logs':
                    before = js(page, 'return [...document.querySelectorAll("input,textarea,select")].map(e=>({id:e.id,value:e.value}))')
                    for changed in ('dark', 'light'):
                        switch(changed)
                        wait(lambda: js(page, 'return document.documentElement.dataset.efantasToolTheme==='+json.dumps(changed)))
                        check('open logs follows '+changed+' without changing raw form values', before == js(page,
                              'return [...document.querySelectorAll("input,textarea,select")].map(e=>({id:e.id,value:e.value}))'))
                QTest.qWait(100)
                window.grab().save(str(args.out/(mode+'-tool-'+ident+'.png')))
                tool_errors.extend(page.errors)
                window.server_tools.closeTab(window.server_tools.tabs.indexOf(item['widget']))
        check('navigation and theme changes perform no server writes', all(method == 'GET' for method, path in fixture.requests))
        check('tools have no JavaScript errors', not tool_errors, errors=tool_errors)
        check('no real model/process activity occurred', not fixture.blocked, blocked=fixture.blocked)
    except Exception as error:
        failure = {'error': str(error), 'traceback': traceback.format_exc()}
        if window:
            window.grab().save(str(args.out/'failure.png'))
    finally:
        if window:
            # Restore the production client's cleanup even when a form assertion fails.
            if real_local_client is not None:
                window.local_llm_client = real_local_client
            window.exit_approved = True
            window.close()
        QTest.qWait(80)
        fixture.stop()
    report = {'checks': checks, 'failure': failure, 'palettes': palettes, 'web_contrasts': web_contrasts,
              'scope': 'Real Qt + isolated real server HTML/JS, synthetic local catalog. No key import, configuration save, installation, LLM/model or device command.'}
    (args.out/'native-theme-ui-smoke.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'checks': len(checks), 'passed': sum(c['ok'] for c in checks), 'failure': failure,
                      'artifact': str(args.out/'native-theme-ui-smoke.json')}, ensure_ascii=False))
    return 1 if failure else 0


if __name__ == '__main__':
    raise SystemExit(main())
