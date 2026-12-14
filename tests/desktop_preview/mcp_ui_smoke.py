"""Real Qt MCP form: compact geometry, help, read-only scope and consent.

The desktop renderer and native form are real. HTTP replies and path discovery
are isolated fixtures. No MCP process, model, credential import or cloud call is
made; a discovered path is not treated as proof of a live MCP connection.
"""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'mcp_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import traceback

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialogButtonBox,
                               QGroupBox, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QTabWidget)

from first_setup_ui_smoke import SetupFixture
from inline_llm_connection_test import FixtureLocalClient
from native_theme_test import contrast
from photo_tasks_fixture import ROOT


def load(name):
    spec = importlib.util.spec_from_file_location('smoke_mcp_'+name, ROOT/'deploy/desktop_preview'/(name+'.py'))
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
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    host, theme, locale = load('launch'), load('native_theme'), load('app_locale')
    fixture = SetupFixture(b'').start()
    checks, geometry, palettes, windows = [], [], [], []
    failure, setup_module, original_discovery = None, None, None
    fixture_script = args.out/'fixture-mcp-not-executed.py'
    fixture_script.write_text('raise AssertionError("MCP must not be started by form inspection")\n')
    fixture_paths = (sys.executable, str(fixture_script))

    class DiscoveryFixture(QObject):
        changed = Signal(str)
        finished = Signal(object, str)
        instances = []

        def __init__(self, parent):
            super().__init__(parent)
            self.generation, self.calls = 0, []
            self.instances.append(self)

        def start(self, pythons, scripts):
            self.calls.append((len(pythons), len(scripts)))
            self.generation += 1
            generation = self.generation
            message = _KO['text_001'] if locale.language() == 'ko' else 'Connection tools checked.'
            QTimer.singleShot(30, lambda: self.finished.emit(fixture_paths, message)
                              if generation == self.generation else None)

        def cancel(self):
            self.generation += 1

    def wait(predicate, seconds=18):
        until = time.monotonic()+seconds
        while time.monotonic() < until:
            if predicate():
                return
            QTest.qWait(25)
        raise AssertionError('MCP UI condition timed out')

    def js(window, code):
        values = []
        window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())', values.append)
        wait(lambda: bool(values), 6)
        value = json.loads(values[0] or '{}')
        if value.get('error'):
            raise AssertionError(value['error'])
        return value.get('value')

    def check(name, condition, **details):
        checks.append({'name': name, 'ok': bool(condition), **details})
        if not condition:
            raise AssertionError(name)

    def click(widget):
        point = QPoint(10, widget.height()//2) if isinstance(widget, QCheckBox) else widget.rect().center()
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(40)

    try:
        window = host.PreviewWindow(korean_profile(args.out/'profile'), api_url=fixture.origin,
                                    allow_search=False, allow_model_deploy=False)
        windows.append(window)
        window.compatibility_client.close()
        window.resize(1440, 900)
        window.show()
        wait(lambda: js(window, 'return !!globalThis.EfantasDesktop?.ready&&!!globalThis.EfantasWorkbenchShell?.snapshot().ready&&!!EfantasPlatform.windowChrome'))
        wait(lambda: js(window, 'return EfantasDesktop.provider.snapshot().connected===true'))
        real_local = window.local_llm_client
        real_local.close()
        window.local_llm_client = FixtureLocalClient(window)
        assistant = window.assistant_client
        assistant.refreshServer = lambda: None
        assistant.refreshLocalAssistant = lambda: None
        assistant.mcp_paths = fixture_paths
        setup_module = assistant.openSettings.__func__.__globals__['_setup']
        original_discovery = setup_module.Discovery
        setup_module.Discovery = DiscoveryFixture
        for language in ('ko', 'en'):
            js(window, 'EfantasPlatform.settingsApi.update(JSON.stringify({language:'+json.dumps(language)+'}));return true')
            wait(lambda: locale.language() == language and js(window, 'return EfantasLocale.language()==='+json.dumps(language)))
            assistant.openSettings()
            dialog = assistant.dialog
            tabs = dialog.findChild(QTabWidget, 'llm-connection-method')
            tabs.setCurrentIndex(2)
            scroll = dialog.findChild(QScrollArea, 'mcp-connection-scroll')
            body = scroll.widget()
            enabled = dialog.findChild(QCheckBox, 'mcp-enabled')
            help_panel = dialog.findChild(QLabel, 'assistant-term-help')
            current = dialog.findChild(QLabel, 'mcp-current-status')
            retry = dialog.findChild(QPushButton, 'mcp-discover')
            advanced = dialog.findChild(QPushButton, 'mcp-advanced')
            fields = [dialog.findChild(QLineEdit, name) for name in ('mcp-python', 'mcp-script')]
            secret = dialog.findChild(QLineEdit, 'chat-key')
            model = dialog.findChild(QLineEdit, 'chat-model')
            same = dialog.findChild(QCheckBox, 'analysis-same')
            secret.setText('SYNTHETIC_NATIVE_ONLY_KEY')
            model.setText('fixture-smoke-model')
            wait(lambda: fields[1].text() == fixture_paths[1] and not dialog.findChild(QLabel, 'mcp-setup-status').text().endswith('…'))
            state = tuple(field.text() for field in fields)
            check(language+' read-only server still allows optional MCP reads', enabled.isEnabled()
                  and retry.isEnabled() and window.chain_client is None
                  and not window.first_setup.allow_prepare and not window.photo_tasks.allow_search)
            check(language+' automatic discovery preserves unchecked opt-in', not enabled.isChecked()
                  and assistant.mcp.process is None and DiscoveryFixture.instances[-1].calls)
            check(language+' discovery alone never claims an active connection',
                  current.text() == locale.text('native.llm_connection.mcp_status_off', locale=language))
            check(language+' three-step flow and read-only boundary use the chosen language',
                  dialog.findChild(QLabel, 'mcp-information-flow').text() == locale.text('native.llm_connection.mcp_flow', locale=language)
                  and dialog.findChild(QLabel, 'mcp-readonly-note').text() == locale.text('native.llm_connection.mcp_readonly_note', locale=language))
            for mode in ('light', 'dark'):
                js(window, 'EfantasWorkbenchTheme.set('+json.dumps(mode)+');return true')
                wait(lambda: theme.get_theme(window) == mode)
                for size, width, height in (('wide', 2300, 980), ('short', 980, 610)):
                    window.resize(width, height)
                    QTest.qWait(140)
                    scroll.verticalScrollBar().setValue(0)
                    names = ('mcp-intro', 'mcp-current-status', 'mcp-readonly-note',
                             'mcp-information-flow', 'assistant-term-help', 'mcp-setup-status')
                    rows = []
                    for name in names:
                        label = dialog.findChild(QLabel, name)
                        rows.append({'name': name, 'y': label.mapTo(body, QPoint(0, 0)).y(),
                                     'height': label.height(), 'natural': label.heightForWidth(label.width()),
                                     'width': label.width()})
                    labels = [dialog.findChild(QLabel, name) for name in names[2:5]]
                    gaps = [b.mapTo(body, QPoint()).y()-(a.mapTo(body, QPoint()).y()+a.height())
                            for a, b in zip(labels, labels[1:])]
                    cards = [dialog.findChild(QGroupBox, name) for name in ('mcp-status-card', 'mcp-tools-card')]
                    row = {'language': language, 'theme': mode, 'size': size, 'labels': rows,
                           'gaps': gaps, 'viewport_height': scroll.viewport().height(),
                           'card_heights': [card.height() for card in cards],
                           'scroll_maximum': scroll.verticalScrollBar().maximum()}
                    geometry.append(row)
                    prefix = language+' '+mode+' '+size
                    check(prefix+' labels keep natural height instead of stretching into blank space',
                          all(item['natural'] > 0 and item['height'] <= item['natural']+2 for item in rows), geometry=row)
                    check(prefix+' adjacent explanations stay compact and top aligned',
                          all(0 <= gap <= 12 for gap in gaps) and rows[0]['y'] <= 14, gaps=gaps)
                    check(prefix+' content fits horizontally and has a scroll path when needed',
                          body.width() <= scroll.viewport().width()+1 and all(card.width() <= body.width() for card in cards)
                          and scroll.verticalScrollBar().maximum() >= max(0, body.height()-scroll.viewport().height()-1))
                    check(prefix+' theme and layout preserve native-only input and consent',
                          secret.text() == 'SYNTHETIC_NATIVE_ONLY_KEY' and model.text() == 'fixture-smoke-model'
                          and tuple(field.text() for field in fields) == state and same.isChecked()
                          and not enabled.isChecked() and assistant.mcp.process is None)
                    for name in ('mcp-current-status', 'mcp-readonly-note', 'mcp-information-flow', 'assistant-term-help'):
                        label = dialog.findChild(QLabel, name)
                        c = theme.colors(mode)
                        value = contrast(label.palette().color(QPalette.ColorRole.WindowText).name(), c['canvas'])
                        palettes.append({'language': language, 'theme': mode, 'size': size, 'label': name, 'contrast': round(value, 3)})
                        check(prefix+' '+name+' contrast', value >= 4.5, contrast=round(value, 3))
                    window.grab().save(str(args.out/(language+'-'+mode+'-'+size+'.png')))
                scroll.ensureWidgetVisible(enabled)
                enabled.setFocus()
                QTest.keyClick(enabled, Qt.Key.Key_F1)
                QTest.qWait(60)
                check(language+' '+mode+' F1 reveals the full read-only explanation without toggling permission',
                      locale.text('native.llm_connection.mcp_help', locale=language) in help_panel.text()
                      and not enabled.isChecked() and assistant.mcp.process is None)
                retry.setFocus()
                QTest.qWait(40)
                check(language+' '+mode+' help returns to the same language',
                      help_panel.text() == locale.text('native.llm_connection.term_help_hint', locale=language))
            scroll.ensureWidgetVisible(advanced)
            click(advanced)
            check(language+' advanced paths remain available as an explicit option',
                  dialog.findChild(QLabel, 'mcp-setup-status').isVisible()
                  and not dialog.findChild(QLineEdit, 'mcp-python').isHidden()
                  and tuple(field.text() for field in fields) == state)
            prior_discovery = len(DiscoveryFixture.instances[-1].calls)
            scroll.ensureWidgetVisible(retry)
            click(retry)
            wait(lambda: len(DiscoveryFixture.instances[-1].calls) == prior_discovery+1)
            wait(lambda: not dialog.findChild(QLabel, 'mcp-setup-status').text().endswith('…'))
            check(language+' retry finds paths without granting permission or replacing API values',
                  tuple(field.text() for field in fields) == state and not enabled.isChecked()
                  and secret.text() == 'SYNTHETIC_NATIVE_ONLY_KEY' and assistant.mcp.process is None)
            scroll.ensureWidgetVisible(enabled)
            click(enabled)
            check(language+' enabling the option alone does not start MCP', enabled.isChecked() and assistant.mcp.process is None)
            click(enabled)
            # The native reader reports a diagnostic together with the error state; other states show fixed copy.
            assistant.mcp.state_code = 'error'
            assistant.mcp.status = 'Fixture diagnostic <raw>'
            assistant.mcp.changed.emit()
            check(language+' native diagnostic text is shown verbatim as plain text',
                  current.text() == 'Fixture diagnostic <raw>' and current.textFormat() == Qt.TextFormat.PlainText)
            assistant.mcp.status = _KO['text_002']
            assistant.mcp.changed.emit()
            native_text = js(window, 'return document.body.textContent')
            check(language+' native keys and MCP paths are never copied to the renderer',
                  'SYNTHETIC_NATIVE_ONLY_KEY' not in native_text and fixture_paths[1] not in native_text)
            assistant.mcp.state_code = 'disconnected'
            buttons = dialog.findChild(QDialogButtonBox)
            cleared = []
            secret.textChanged.connect(cleared.append)
            click(buttons.button(QDialogButtonBox.StandardButton.Cancel))
            check(language+' cancel returns to the app and clears the typed key',
                  assistant.dialog is None and cleared and cleared[-1] == '' and not assistant.key
                  and assistant.mcp_paths == fixture_paths and assistant.mcp.process is None)
        assistant.origin = ''
        assistant.openSettings()
        dialog = assistant.dialog
        dialog.findChild(QTabWidget, 'llm-connection-method').setCurrentIndex(2)
        check('disconnected form retains the first-connect guard',
              all(not dialog.findChild(kind, name).isEnabled() for kind, name in
                  ((QCheckBox, 'mcp-enabled'), (QPushButton, 'mcp-discover'),
                   (QPushButton, 'mcp-project'), (QPushButton, 'mcp-advanced')))
              and dialog.findChild(QLabel, 'mcp-setup-status').text() == locale.text('native.llm_connection.connect_first'))
        dialog.reject()
        check('MCP inspection never sends a server write', not any(row['method'] == 'POST' for row in fixture.requests))
        check('only the existing three read tools are allowed',
              assistant.mcp.call.__func__.__globals__['ALLOWED'] == {
                  'get_status': {}, 'get_stats': {'minutes': 60}, 'query_logs': {'store': 'events', 'limit': 5}})
        window.local_llm_client = real_local
    except Exception as error:
        failure = {'error': str(error), 'traceback': traceback.format_exc()}
        if windows:
            windows[-1].grab().save(str(args.out/'failure.png'))
    finally:
        if setup_module is not None:
            setup_module.Discovery = original_discovery
        for window in windows:
            window.exit_approved = True
            window.close()
        QTest.qWait(80)
        fixture.close()
    report = {'checks': checks, 'geometry': geometry, 'palettes': palettes, 'failure': failure,
              'post_count': sum(row['method'] == 'POST' for row in fixture.requests),
              'scope': 'Real Qt PreviewWindow and native MCP form; synthetic read-only HTTP and path-discovery responses. No MCP process, model, cloud/API, real device or installed-app test.'}
    artifact = args.out/'mcp-ui-smoke.json'
    artifact.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'checks': len(checks), 'passed': sum(row['ok'] for row in checks),
                      'failure': failure, 'post_count': report['post_count'], 'artifact': str(artifact)}, ensure_ascii=False))
    return 1 if failure else 0


if __name__ == '__main__':
    raise SystemExit(main())
