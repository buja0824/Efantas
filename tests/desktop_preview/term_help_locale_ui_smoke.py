"""Real offline Qt DOM: English term aliases share the existing Korean definitions."""

import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'term_help_locale_ui_smoke.json').read_text(encoding='utf-8'))

import argparse
import html
import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineWidgets import QWebEngineView


ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / 'deploy/ops_web/static/desktop'
sys.path.insert(0, str(ROOT / 'deploy/desktop_preview'))
from app_locale import catalog as app_catalog
TERMS = [
    ('analysis.llm.heading', _KO['text_001']),
    ('analysis.plan.score', _KO['text_002']),
    ('analysis.plan.verifier', _KO['text_003']),
    ('analysis.input.fps', _KO['text_004']),
    ('analysis.quality.precision', _KO['text_005']),
    ('analysis.run.id', _KO['text_006']),
    ('analysis.plan.license', _KO['text_007']),
    ('analysis.step.confirm', _KO['text_008']),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    output = args.out or Path(tempfile.mkdtemp(prefix='efantas-term-help-locale-'))
    output.mkdir(parents=True, exist_ok=True)
    catalog = app_catalog()
    labels = ''.join(
        f'<label id="term-{index}-{locale}" data-help-label>{html.escape(catalog["messages"][key]["en"] if locale == "en" else name)}</label>'
        for index, (key, name) in enumerate(TERMS) for locale in ('ko', 'en'))
    original = _KO['text_009']
    body = (labels + '<p id="server-content">' + html.escape(original) + '</p>'
            + '<textarea id="user-draft">' + html.escape(original) + '</textarea>'
            + '<label id="literal-negative">Source frame rate fps</label>')
    scripts = ''.join('<script>' + (DESKTOP / file).read_text(encoding='utf-8') + '</script>'
                      for file in ('locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js', 'term-help.js'))
    style = ('<style>body{font:15px sans-serif;padding:20px;line-height:1.5}label{display:block;margin:6px 0}'
             '.term-help-word{color:#156e54;text-decoration:underline;cursor:help}.term-help-fill{display:none}'
             '#term-help-tooltip{border:1px solid #9dbca7;border-radius:10px;padding:18px;max-width:430px;background:#f6fbf6}</style>')
    document = '<!doctype html><html><head><meta charset="utf-8">' + style + '</head><body>' + body + scripts + '</body></html>'
    app = QApplication(sys.argv[:1])
    view = QWebEngineView()
    view.resize(1000, 800)
    checks = []
    steps = []
    finished = False

    def step(name, source):
        steps.append((name, source))

    step('the packaged catalog loads before locale and term help',
         "check(EfantasLocaleCatalog.messages['analysis.input.fps'].en==='Source frame rate (fps)','catalog');"
         "check(EfantasLocale&&EfantasTermHelp,'helpers');EfantasTermHelp.setEnabled(true);")
    for index, (key, _) in enumerate(TERMS):
        source = (
            f"const en=document.querySelector('#term-{index}-en .term-help-word'),"
            f"ko=document.querySelector('#term-{index}-ko .term-help-word');"
            f"check(en&&ko,'both labels decorated');check(en.textContent===EfantasLocaleCatalog.messages[{json.dumps(key)}].en,'literal English label');"
            "const read=word=>{word.dispatchEvent(new KeyboardEvent('keydown',{key:'F1',bubbles:true}));"
            "const bubble=document.querySelector('#term-help-tooltip');check(!bubble.hidden&&bubble.matches(':popover-open'),'F1 help opens');"
            "const paragraphs=[...bubble.querySelectorAll('p')].map(p=>p.textContent);"
            "check(word.getAttribute('aria-describedby')===bubble.id,'accessible description');"
            "word.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));check(bubble.hidden,'Escape closes');return paragraphs;};"
            "const a=read(en),b=read(ko);check(a.length===2&&JSON.stringify(a)===JSON.stringify(b),'same original meaning and effect');"
            f"check(a.some(value=>new RegExp({_ko_json.dumps(_KO['pattern_010'], ensure_ascii=False)}, '').test(value)),'definitions remain Korean');"
        )
        step('English and Korean share the definition: ' + key, source)
    step('parentheses are literal and user/server text is untouched',
         "check(![...document.querySelectorAll('#literal-negative .term-help-word')].some(word=>word.textContent==='Source frame rate fps'),'parenthesized alias is not matched without its parentheses');"
         "check(!document.querySelector('#server-content .term-help-word'),'server paragraph not annotated');"
         "check(!document.querySelector('#user-draft .term-help-word'),'draft not annotated');"
         f"check(document.querySelector('#server-content').textContent==={json.dumps(original)},'server source preserved');"
         f"check(document.querySelector('#user-draft').value==={json.dumps(original)},'draft preserved');")
    step('insert a new English label after a language change',
         "EfantasLocale.setLanguage('en');const label=document.createElement('label');label.id='dynamic-label';"
         "label.textContent=EfantasLocale.t('analysis.plan.score');document.body.append(label);")
    step('dynamic English label uses the existing DOM observer',
         "const label=document.querySelector('#dynamic-label'),word=label.querySelector('.term-help-word');"
         "check(word&&word.textContent==='Detection threshold','new label automatically decorated');word.scrollIntoView({block:'center'});"
         "word.dispatchEvent(new KeyboardEvent('keydown',{key:'F1',bubbles:true}));check(!document.querySelector('#term-help-tooltip').hidden,'dynamic F1 help');")
    step('English tooltip definitions are translated and switching languages closes stale help',
         ("const bubble=document.querySelector('#term-help-tooltip');check([...bubble.querySelectorAll('p')].length===2&&[...bubble.querySelectorAll('p')].every(p=>p.textContent.length>15&&!" + 'new RegExp(' + _ko_json.dumps(_KO['pattern_010'], ensure_ascii=False) + ', "")' + ".test(p.textContent)),'English meaning and effect');const delay=EfantasTermHelp.delay;check(document.body.dataset.termHelp==='on'&&delay>0,'help is enabled with a real delay');EfantasLocale.setLanguage('ko');check(bubble.hidden,'stale English tooltip is dismissed');check(document.body.dataset.termHelp==='on'&&EfantasTermHelp.delay===delay,'help preferences are retained');EfantasLocale.setLanguage('en');"))
    step('disabling help keeps existing controls and closes the explanation',
         "EfantasTermHelp.setEnabled(false);const word=document.querySelector('#dynamic-label .term-help-word');"
         "check(document.querySelector('#term-help-tooltip').hidden,'closed');check(word.tabIndex===-1,'no help focus');"
         "check(document.querySelector('#user-draft').value.includes('hf:fixture/model'),'model identifier preserved');")

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if error:
            checks.append({'name': 'harness', 'ok': False, 'error': str(error)})
        ok = all(check.get('ok') for check in checks)
        (output / 'summary.json').write_text(json.dumps({'ok': ok, 'checks': checks,
            'scope': 'Offline synthetic DOM only; Korean/English help definitions, no server or model calls.'}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'ok': ok, 'checks': len(checks), 'failures': [row for row in checks if not row.get('ok')], 'output': str(output)}, ensure_ascii=False), flush=True)
        view.close()
        app.exit(0 if ok else 1)

    def next_step():
        if not steps:
            finish()
            return
        name, source = steps.pop(0)
        code = "JSON.stringify((()=>{const check=(value,message)=>{if(!value)throw Error(message)};try{" + source + ";return {ok:true}}catch(error){return {ok:false,error:error.message}}})())"

        def done(raw):
            result = json.loads(raw) if raw else {'ok': False, 'error': 'no renderer result'}
            checks.append({'name': name, **result})
            if result.get('ok'):
                if name == 'dynamic English label uses the existing DOM observer':
                    def capture_help():
                        view.grab().save(str(output / 'english-help.png'))
                        QTimer.singleShot(30, next_step)
                    QTimer.singleShot(100, capture_help)
                    return
                QTimer.singleShot(30, next_step)
            else:
                finish()
        view.page().runJavaScript(code, done)

    def loaded(ok):
        QTimer.singleShot(60, next_step) if ok else finish('page load failed')

    index = (DESKTOP / 'index.html').read_text(encoding='utf-8')
    assert index.index('src="locales/en.js"') < index.index('src="locales/ko.js"') < index.index('src="locales/catalog.js"') < index.index('src="locale.js"') < index.index('src="term-help.js')
    view.loadFinished.connect(loaded)
    # setHtml embeds a percent-encoded data URL, capped at 2 MiB by Chromium.
    # The growing real catalog belongs in a UTF-8 file, preserving every key.
    page_path = output / 'term-help-fixture.html'
    page_path.write_text(document, encoding='utf-8')
    view.load(QUrl.fromLocalFile(str(page_path.resolve())))
    view.show()
    QTimer.singleShot(15000, lambda: finish('test timeout'))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
