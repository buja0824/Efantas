"""Measure KO/EN fact tables with the real desktop CSS in isolated Qt.

This renders synthetic HTML only: no application/backend imports, HTTP server,
user profiles, credentials, model loading, or device access. All URL requests
other than about:/data: are blocked. The source stylesheet order is read from
index.html; no scripts or external resources are loaded.

Run with the desktop build Python and Qt's offscreen/software configuration.
--observe-only records a baseline without turning failed checks into exit 1.
"""
from __future__ import annotations

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'readability_2_ui_smoke.json').read_text(encoding='utf-8'))


import argparse
from html import escape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import tempfile
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from qt_test_isolation import isolate_qt_paths

from PySide6.QtWidgets import QApplication


ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'deploy/ops_web/static/desktop'


class Stylesheets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'link' and attrs.get('rel') == 'stylesheet':
            self.names.append(attrs['href'].split('?', 1)[0])


class LocalDocumentOnly(QWebEngineUrlRequestInterceptor):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.blocked = []

    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in ('about', 'data'):
            self.blocked.append(info.requestUrl().scheme())
            info.block(True)


class InspectPage(QWebEnginePage):
    def __init__(self, profile, parent=None):
        super().__init__(profile, parent)
        self.errors = []

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.errors.append(message)


def styles():
    parser = Stylesheets()
    parser.feed((ASSETS / 'index.html').read_text(encoding='utf-8'))
    # Dockview chrome follows typography; content screen rules still precede it.
    if 'typography.css' not in parser.names or any(parser.names.index(name) > parser.names.index('typography.css')
            for name in ('photo-tasks.css', 'task-extensions.css', 'local-llm.css', 'task-documents.css')):
        raise AssertionError('Shared reading rules must follow the content screen styles.')
    content = []
    for name in parser.names:
        path = (ASSETS / name).resolve()
        if not path.is_relative_to(ASSETS.resolve()):
            raise AssertionError('Unexpected stylesheet outside the asset directory.')
        content.append(path.read_text(encoding='utf-8'))
    return '\n'.join(content), parser.names


def fixture(language, pane, size, css):
    long_id = 'fixture:example/' + 'LongModelIdentifierForReadableCompatibility-' * 3 + 'Q4_K_M'
    path = '/synthetic/models/' + long_id.replace(':', '/') + '/weights/model-00001.gguf'
    if language == 'ko':
        heading, stage, badge = _KO['text_001'], _KO['text_002'], _KO['text_003']
        labels = (_KO['text_004'], _KO['text_005'], _KO['text_006'])
        request = _KO['text_007']
        explanation = _KO['text_008']
    else:
        heading, stage, badge = 'Synthetic readability check', 'Write request', 'Required'
        labels = ('Available memory', 'Estimated memory use', 'Model file size')
        request = 'Find the people wearing a red hat and a black jacket, then count how many appear.'
        explanation = 'Review the selected model and required memory before starting analysis.'
    rows = [(labels[0], '12,345 MB of 32,768 MB'),
            (labels[1], explanation), (labels[2], '8,512 MB'),
            ('Model ID', long_id), ('File', path)]
    pairs = ''.join('<dt>' + escape(key) + '</dt><dd>' + escape(value) + '</dd>'
                    for key, value in rows)
    grouped = ''.join('<div><dt>' + escape(key) + '</dt><dd>' + escape(value) + '</dd></div>'
                      for key, value in rows)
    body = (
        '<h1>' + escape(heading) + '</h1>'
        '<section class="local-llm"><article class="llm-local-model">'
        '<h3>Local model</h3><dl class="llm-local-facts">' + pairs + '</dl></article></section>'
        '<section class="task-extensions"><article class="te-card">'
        '<h3>Model source</h3><dl class="te-model-facts">' + grouped + '</dl></article></section>'
        '<section class="photo-tasks"><article class="pt-card">'
        '<h3>Analysis result</h3><dl class="pt-facts">' + pairs + '</dl></article>'
        '<details class="pt-stage pt-section"><summary><span class="pt-stage-heading">'
        '<span class="pt-step-number">2</span><span>' + escape(stage) + '<small>'
        + escape(request) + '</small></span></span><span class="pt-badge">'
        + escape(badge) + '</span></summary></details></section>'
        '<section class="task-documents"><article class="td-card">'
        '<h3>Task document</h3><dl class="td-facts">' + pairs + '</dl></article></section>'
    )
    html = ('<!doctype html><html lang="' + language + '"><head>'
            '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
            'content="default-src \'none\'; style-src \'unsafe-inline\'; '
            'connect-src \'none\'; base-uri \'none\'; form-action \'none\'">'
            '<style>' + css + '</style><style>'
            'body{display:block;height:auto;overflow:auto;margin:0;background:#eef2f5}'
            '#main{display:block;flex:none;height:auto;min-height:0;max-width:none;margin:0}'
            '#main>section{margin-block:18px}'
            '</style></head><body><main id="main" data-pane-size="' + size
            + '" style="width:' + str(pane) + 'px">' + body + '</main></body></html>')
    return html, dict(rows=rows, request=request)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--observe-only', action='store_true')
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix='efantas-readability-'))
    out.mkdir(parents=True, exist_ok=True)
    css, stylesheet_names = styles()
    isolate_qt_paths(out / 'qt-isolation')
    app = QApplication([])
    view = QWebEngineView()
    profile = QWebEngineProfile(view)  # Off-the-record; no persistent user profile.
    interceptor = LocalDocumentOnly(profile)
    profile.setUrlRequestInterceptor(interceptor)
    page = InspectPage(profile, view)
    view.setPage(page)
    view.show()
    checks, measurements = [], []

    def wait(predicate, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(30)
        raise AssertionError('Synthetic Qt document did not become ready.')

    def js(source):
        values = []
        page.runJavaScript('JSON.stringify((()=>{' + source + '})())', values.append)
        wait(lambda: bool(values))
        return json.loads(values[0]) if values[0] else None

    def check(name, ok, **context):
        checks.append(dict(name=name, ok=bool(ok), **context))

    try:
        for language in ('ko', 'en'):
            for name, viewport, pane, size in (
                ('wide-window-compact-pane', 1440, 420, 'compact'),
                ('wide-window-minimum-pane', 1440, 360, 'compact'),
                ('wide-window-wide-pane', 1440, 960, 'wide'),
                ('narrow-window-compact-pane', 620, 420, 'compact'),
            ):
                view.resize(viewport, 1200)
                html, expected = fixture(language, pane, size, css)
                loaded = []
                page.loadFinished.connect(loaded.append)
                page.setHtml(html, QUrl('about:blank'))
                wait(lambda: bool(loaded))
                page.loadFinished.disconnect(loaded.append)
                QTest.qWait(100)
                context = dict(language=language, case=name, viewport=viewport,
                               pane=pane, size=size)
                measure = js('''
                    const box=e=>{const r=e.getBoundingClientRect();return {
                        left:r.left,right:r.right,top:r.top,bottom:r.bottom,
                        width:r.width,height:r.height}};
                    const main=document.querySelector('#main');
                    const tables=[...main.querySelectorAll('.llm-local-facts,.te-model-facts,.pt-facts,.td-facts')].map(e=>{
                        const wrappers=e.classList.contains('te-model-facts')?[...e.children]:[e];
                        const pairs=e.classList.contains('te-model-facts')?[...e.children].map(c=>[c.children[0],c.children[1]]):[...e.children].reduce((a,c,i,all)=>i%2?a:(a.push([c,all[i+1]]),a),[]);
                        const style=getComputedStyle(e);
                        return {kind:e.className,font:parseFloat(style.fontSize),
                            line:parseFloat(style.lineHeight)/parseFloat(style.fontSize),
                            grids:wrappers.map(w=>getComputedStyle(w).gridTemplateColumns),
                            rows:pairs.map(([dt,dd])=>({label:dt.textContent,value:dd.textContent,
                                labelBox:box(dt),valueBox:box(dd),
                                labelWrap:getComputedStyle(dt).overflowWrap,
                                valueWrap:getComputedStyle(dd).overflowWrap,
                                labelScroll:dt.scrollWidth,labelClient:dt.clientWidth,
                                valueScroll:dd.scrollWidth,valueClient:dd.clientWidth}))};
                    });
                    const summary=document.querySelector('.pt-stage-heading small');
                    return {tables,mainWidth:main.clientWidth,mainScroll:main.scrollWidth,
                        rootWidth:document.documentElement.clientWidth,rootScroll:document.documentElement.scrollWidth,
                        summary:{text:summary.textContent,box:box(summary)}};
                ''')
                measurements.append({**context, **measure})
                check('document fits without horizontal scrolling',
                      measure['mainScroll'] <= measure['mainWidth'] + 1
                      and measure['rootScroll'] <= measure['rootWidth'] + 1, **context)
                for table in measure['tables']:
                    detail = dict(**context, table=table['kind'])
                    columns = [len(grid.split()) for grid in table['grids']]
                    check('facts stack only in a compact pane',
                          all(count == (1 if size == 'compact' else 2) for count in columns),
                          grids=table['grids'], **detail)
                    check('facts keep readable type and line spacing',
                          table['font'] >= 14 and table['line'] >= 1.7, **detail)
                    check('labels and values preserve synthetic source text',
                          [[row['label'], row['value']] for row in table['rows']]
                          == [list(row) for row in expected['rows']], **detail)
                    check('long labels and identifiers do not clip', all(
                        row['labelScroll'] <= row['labelClient'] + 1
                        and row['valueScroll'] <= row['valueClient'] + 1
                        and row['valueWrap'] == 'anywhere'
                        for row in table['rows']), **detail)
                    check('labels and values do not overlap', all(
                        row['valueBox']['top'] >= row['labelBox']['bottom'] - 1
                        or row['labelBox']['top'] >= row['valueBox']['bottom'] - 1
                        or row['valueBox']['left'] >= row['labelBox']['right'] - 1
                        or row['labelBox']['left'] >= row['valueBox']['right'] - 1
                        for row in table['rows']), **detail)
                check('stage summary preserves the entire user request',
                      measure['summary']['text'] == expected['request'], **context)
                view.grab().save(str(out / (language + '-' + name + '.png')))
        check('synthetic document requests no external resource', not interceptor.blocked,
              blocked_schemes=interceptor.blocked)
        check('renderer reports no script errors', not page.errors, errors=page.errors)
    except Exception as error:
        checks.append(dict(name='harness', ok=False, error=str(error)))
        view.grab().save(str(out / 'failure.png'))
    finally:
        view.close()
        page.deleteLater()
        QTest.qWait(50)
    report = dict(passed=all(item['ok'] for item in checks), checks=checks,
                  measurements=measurements, stylesheets=stylesheet_names,
                  scope='Synthetic DOM and actual CSS only; not a full-app or backend test.')
    (out / 'readability-ui.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(passed=report['passed'], checks=len(checks),
                          failures=[item for item in checks if not item['ok']],
                          output=str(out)), ensure_ascii=False), flush=True)
    return 0 if report['passed'] or args.observe_only else 1


if __name__ == '__main__':
    raise SystemExit(main())
