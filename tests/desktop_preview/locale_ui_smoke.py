"""Real offline renderer locale changes keep drafts, pending confirmation and permissions."""

from qt_test_isolation import korean_profile
import json as _ko_json
from pathlib import Path as _KoPath

# Keep Korean fixture data separate from the English test source.
_KO = _ko_json.loads((_KoPath(__file__).resolve().parent / 'fixtures' / 'ko' / 'locale_ui_smoke.json').read_text(encoding='utf-8'))

import importlib.util
import json
from pathlib import Path
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('launch',ROOT/'deploy/desktop_preview/launch.py')
host=importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
out=Path(tempfile.mkdtemp(prefix='efantas-locale-ui-'))
app=QApplication([])
app.setQuitOnLastWindowClosed(False)
window=host.PreviewWindow(korean_profile(out/'profile'))
window.compatibility_client.close()  # UI-only test: do not probe physical GPUs.
diagnostic=host.QWebEngineScript()
diagnostic.setName('locale-smoke-promise-errors')
diagnostic.setInjectionPoint(host.QWebEngineScript.InjectionPoint.DocumentCreation)
diagnostic.setWorldId(host.QWebEngineScript.ScriptWorldId.MainWorld)
diagnostic.setSourceCode("window.addEventListener('error',event=>{if(event.target?.tagName==='SCRIPT')console.error('Script failed: '+event.target.getAttribute('src'));},true); window.addEventListener('unhandledrejection',event=>console.error('Unhandled promise: '+String(event.reason))); window.addEventListener('load',()=>EfantasPlatform.ready.then(()=>window.localePlatformReady=true));")
window.page.scripts().insert(diagnostic)
checks=[]
finished=False
steps=[]


def add(name,source,delay=300):
    steps.append((name,source,delay))


add('a Korean first-run choice starts in Korean; prepare draft and folded researcher layout',"check(EfantasLocale.language()==='ko','Korean');EfantasDesktop.workspace.select('researcher');EfantasDesktop.workspace.group('models',false);location.hash='search';",1500)
add('create a draft and pending sample confirmation without starting work',("const input=document.querySelector('#search-request');input.value=" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ";input.dispatchEvent(new Event('input',{bubbles:true}));window.localeDraftNode=input;window.localeTaskBefore=EfantasDesktop.provider.snapshot().task;document.querySelector('#search-form').requestSubmit();check(document.querySelector('#confirm-dialog').open,'pending confirmation');EfantasPlatform.settingsApi.update(JSON.stringify({language:'en'}));"))
add('English shell loads in place and preserves draft, role and pending confirmation',("check(EfantasLocale.language()==='en'&&document.documentElement.lang==='en','English');check(document.querySelector('#navigation [data-route=home]').textContent.includes('Home'),'English navigation');check(document.querySelector('#workspace-current').textContent==='Researcher','role label');check(document.querySelector('#search-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft');check(document.querySelector('#search-request')===window.localeDraftNode,'same input node');check(document.querySelector('#confirm-dialog').open,'confirmation kept');check(EfantasDesktop.provider.snapshot().task===window.localeTaskBefore,'no execution');check(EfantasDesktop.workspace.snapshot().groups.models===false,'fold kept');check(!EfantasPlatform.searchControl&&!EfantasPlatform.feedbackApi,'no permissions');document.querySelector('#confirm-dialog').close();location.hash='settings';"),600)
add('English inline settings disclose scope and only two selectable languages',"check(document.querySelector('#app-language').value==='en','saved selection');check(document.querySelector('.page-heading h1').textContent==='App settings','heading');check([...document.querySelector('#app-language').options].map(o=>o.value).join(',')==='ko,en','two languages');check(document.querySelector('[data-key=app-language]').textContent.includes('may still contain Korean'),'partial disclosure');check(document.querySelector('[data-key=app-language]').textContent.includes('AI-assisted draft'),'attribution');const input=document.querySelector('#app-language');input.value='ko';input.dispatchEvent(new Event('change',{bubbles:true}));",500)
add('inline Korean switch persists and keeps request intact',("check(EfantasLocale.language()==='ko','Korean restored');check(document.querySelector('.page-heading h1').textContent===" + _ko_json.dumps(_KO['text_002'], ensure_ascii=False) + ",'Korean heading');location.hash='search';"),500)
add('return to draft with identical permissions and no execution',("check(document.querySelector('#search-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'original draft');check(EfantasDesktop.provider.snapshot().task===window.localeTaskBefore,'no task');check(EfantasDesktop.workspace.snapshot().mode==='researcher','role');check(!EfantasPlatform.searchControl&&!EfantasPlatform.feedbackApi,'scope unchanged');EfantasPlatform.settingsApi.update(JSON.stringify({language:'en'}));"),400)
add('saved English survives renderer reload',"check(EfantasLocale.language()==='en','English saved');location.reload();",450)
add('reloaded app restores English, same saved request and researcher role',"check(EfantasLocale.language()==='en'&&document.documentElement.lang==='en','English restored');check(EfantasDesktop.workspace.snapshot().mode==='researcher','role restored');location.hash='search';",1500)
add('reload keeps request and settings file language',("check(document.querySelector('#search-request').value===" + _ko_json.dumps(_KO['text_001'], ensure_ascii=False) + ",'draft restored');check(!EfantasPlatform.searchControl&&!EfantasPlatform.feedbackApi,'permissions restored unchanged');"),400)


def finish(error=None):
    global finished
    if finished:return
    finished=True
    if error:checks.append({'name':'harness','ok':False,'error':str(error)})
    checks.append({'name':'settings persist English','ok':window.desktop_settings.language=='en'})
    checks.append({'name':'renderer errors absent','ok':not window.page.console_errors,'errors':window.page.console_errors})
    checks.append({'name':'external requests blocked and absent','ok':not window.interceptor.blocked})
    window.close()
    report={'passed':all(row['ok'] for row in checks),'checks':checks}
    (out/'locale-ui.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'failures':[c for c in checks if not c['ok']],'output':str(out)},ensure_ascii=False),flush=True)
    app.exit(0 if report['passed'] else 1)


def next_step():
    if finished:return
    if not steps:finish();return
    name,source,delay=steps.pop(0)
    script="JSON.stringify((()=>{const check=(value,message)=>{if(!value)throw Error(message)};try{"+source+";return {ok:true}}catch(error){return {ok:false,error:error.message}}})())"
    def done(raw):
        row=json.loads(raw) if raw else {'ok':False,'error':'no renderer result'}
        checks.append({'name':name,**row})
        next_step() if row['ok'] else finish()
    QTimer.singleShot(delay,lambda:window.page.runJavaScript(script,done))


window.show()
def wait_ready(attempt=0):
    if finished:return
    def checked(ready):
        if ready:next_step()
        elif attempt>=24:
            def debug(raw):
                print('renderer state: '+str(raw),flush=True)
                finish('renderer did not become ready')
            window.page.runJavaScript("JSON.stringify({channel:typeof QWebChannel,transport:!!globalThis.qt?.webChannelTransport,platform:!!globalThis.EfantasPlatform,platform_ready:!!globalThis.localePlatformReady,locale:!!globalThis.EfantasLocale,settings:!!globalThis.EfantasAppSettings,desktop:!!globalThis.EfantasDesktop,workflow:!!globalThis.EfantasWorkflow,configChanges:!!globalThis.EfantasConfigChanges,body:!!document.body,readyState:document.readyState,scripts:[...document.querySelectorAll('script')].length,executed:['EfantasModels','EfantasRestoreChanges','EfantasConfiguration','EfantasTasks','EfantasWorkspace'].map(k=>[k,!!globalThis[k]])})",debug)
        else:QTimer.singleShot(250,lambda:wait_ready(attempt+1))
    window.page.runJavaScript('!!globalThis.EfantasDesktop?.ready',checked)
QTimer.singleShot(500,wait_ready)
QTimer.singleShot(30000,lambda:finish('timeout'))
raise SystemExit(app.exec())
