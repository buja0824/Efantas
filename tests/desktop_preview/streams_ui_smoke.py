"""Real app camera-node selection, backed only by a synthetic loopback server."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit

from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from analysis_locale_ui_smoke import LocaleFixture
from photo_tasks_fixture import ROOT


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path);args=parser.parse_args()
    out=args.out or Path(tempfile.mkdtemp(prefix='efantas-streams-'));out.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([])
    image=QImage(32,24,QImage.Format.Format_RGB32);image.fill(QColor('#244c42'))
    source=out/'synthetic.jpg';assert image.save(str(source),'JPEG')
    token=out/'fixture.token';token.write_text('synthetic_only');token.chmod(0o600)
    fixture=LocaleFixture(source.read_bytes(),source.read_bytes(),token).start()
    original=fixture.dispatch;calls=[];current=[None];supported=[True]
    streams=[{'source_id':'stream:cam','name':'cam','in_use':False},{'source_id':'stream:alternate','name':'alternate','in_use':False},{'source_id':'stream:busy','name':'busy','in_use':True}]
    def envelope(data):return {'api_version':'efantas.api/v0','server_instance_id':fixture.server_id,'data':data}
    def dispatch(method,target,headers,raw):
        route=urlsplit(target).path
        # Observe every request, not only the session routes. A sender-stop
        # request on /api/inputs/stream must make the stop boundary test fail.
        calls.append((method,route,json.loads(raw) if raw else None))
        if route.startswith('/api/v1/sessions'):
            if route=='/api/v1/sessions/sources':
                return 200,envelope({'camera':{'available':False,'devices':[]},'screen':{'available':False},'limits':{'fps':[1,10],'buffer_s':[2,60]},'streams':{'available':True,'items':copy.deepcopy(streams)}})
            if route=='/api/v1/sessions' and method=='GET':return 200,envelope({'sessions':[current[0]] if current[0] else []})
            if route=='/api/v1/sessions' and method=='POST':
                body=json.loads(raw)
                streams[0]['in_use']=True
                current[0]={'session_id':'fixture_stream_session','input_id':'fixture_stream_input','kind':'camera',
                            'state':'active','server_instance_id':fixture.server_id,'source':body['source'],
                            'label':'Camera-node stream (cam)','fps':5.,'buffer_s':15.,'frames':1,'buffered':1,
                            'width':32,'height':24,'fps_actual':5.,'last_frame_age_s':0.1,'error':None}
                return 201,envelope({'session':copy.deepcopy(current[0])})
            if route.endswith('/stop'):
                streams[0]['in_use']=False
                current[0].update(state='stopped');return 200,envelope({'session':copy.deepcopy(current[0])})
            if current[0] and route.endswith('/fixture_stream_session'):return 200,envelope({'session':copy.deepcopy(current[0])})
        status,value=original(method,target,headers,raw)
        if route=='/api/v1/capabilities' and status==200:
            value['data']['sessions']={'kinds':['camera'],'camera_streams':{'supported':True}} if supported[0] else {'kinds':['camera']}
            value['data'].pop('commands',None)
        return status,value
    fixture.dispatch=dispatch
    spec=importlib.util.spec_from_file_location('streams_host',ROOT/'deploy/desktop_preview/launch.py')
    host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    window=host.PreviewWindow(out/'profile',api_url=fixture.origin,allow_search=True)
    window.compatibility_client.close();window.resize(1440,960);window.show();checks=[]
    def wait(predicate,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            QTest.qWait(30)
        raise AssertionError('Stream UI condition did not become ready')
    def js(code):
        values=[];window.page.runJavaScript('JSON.stringify((()=>{try{return {value:(()=>{'+code+'})()}}catch(e){return {error:e.message}}})())',values.append)
        wait(lambda:bool(values),5);result=json.loads(values[0])
        if result.get('error'):raise AssertionError(result['error'])
        return result.get('value')
    def check(name,value):
        checks.append({'name':name,'ok':bool(value)})
        if not value:raise AssertionError(name)
    def posts():return [row for row in calls if row[0]=='POST']
    def click(selector):
        js('const e=document.querySelector('+json.dumps(selector)+');if(!e||!e.getClientRects().length||e.disabled||e.getAttribute("aria-disabled")==="true")throw Error("unavailable control");e.scrollIntoView({block:"center"});e.click();return true;')
    try:
        wait(lambda:js('return !!window.EfantasDesktop?.ready;'))
        js('location.hash="#photo-tasks";EfantasDesktop.photoTasks.setDraft("inputMode","live");EfantasDesktop.photoTasks.setDraft("sessionKind","camera");return true;')
        wait(lambda:window.photo_tasks.state['connection']=='ready')
        window.photo_tasks.refreshSessionSources()
        wait(lambda:window.photo_tasks.state['session_sources'] is not None and not window.photo_tasks.busy)
        js('const d=document.querySelector("details[data-photo-disclosure=server-capture-advanced]");if(d&&!d.open)d.querySelector("summary").click();return true;')
        for language in ('ko','en'):
            js('EfantasLocale.setLanguage('+json.dumps(language)+');return true;')
            wait(lambda:js('return !!document.querySelector(".pt-camera-streams")?.getClientRects().length;'))
            check(language+' grouped camera-node inputs are rendered with a busy reason',js('const e=document.querySelector(".pt-camera-streams");return e.textContent.includes(EfantasLocale.t("analysis.session.streams"))&&e.textContent.includes(EfantasLocale.t("analysis.session.stream_in_use"));'))
            check(language+' busy stream is visible and disabled',js('return [...document.querySelectorAll(".pt-camera-streams button")].some(e=>e.textContent==="busy"&&e.disabled);'))
        for width in (1440,1024):
            window.resize(width,900);QTest.qWait(100)
            for theme in ('light','dark'):
                js('EfantasWorkbenchTheme.set('+json.dumps(theme)+');document.querySelector(".pt-camera-streams").scrollIntoView({block:"center"});return true;')
                check(str(width)+' '+theme+' camera-node cards fit their group and keep readable text',js('''
                  const group=document.querySelector('.pt-camera-streams'),r=group.getBoundingClientRect();
                  const rgb=text=>text.match(/[0-9.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});
                  const luminance=color=>{const c=rgb(color);return .2126*c[0]+.7152*c[1]+.0722*c[2];};
                  return [...group.querySelectorAll('.pt-stream-option')].every(e=>{
                    const b=e.getBoundingClientRect(),style=getComputedStyle(e),p=e.querySelector('p');
                    if(b.left<r.left||b.right>r.right||b.width<1)return false;
                    if(!p)return true;
                    const a=luminance(getComputedStyle(p).color),z=luminance(style.backgroundColor);
                    return (Math.max(a,z)+.05)/(Math.min(a,z)+.05)>=4.5;
                  });
                '''))
        window.resize(1440,960);js('EfantasWorkbenchTheme.set("light");return true;')
        check('displaying the list never starts capture',posts()==[])
        click('.pt-camera-streams button[data-value*="stream:alternate"]')
        js('const e=document.querySelector("#photo-capture-consent");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
        check('consent is explicitly enabled for the prior valid input',js('return EfantasDesktop.photoTasks.snapshot().draft.sessionDevice==="stream:alternate"&&EfantasDesktop.photoTasks.snapshot().draft.captureConsent;'))
        click('.pt-camera-streams button[data-value*="stream:cam"]')
        check('selecting a stream requires fresh explicit capture consent',js('return EfantasDesktop.photoTasks.snapshot().draft.sessionDevice==="stream:cam"&&!EfantasDesktop.photoTasks.snapshot().draft.captureConsent;') and posts()==[])
        js('const e=document.querySelector("#photo-capture-consent");e.checked=true;e.dispatchEvent(new Event("change",{bubbles:true}));return true;')
        click('[data-photo-action=session-start]');wait(lambda:window.photo_tasks.state.get('session') is not None and not window.photo_tasks.busy)
        check('one explicit start sends the exact stream ID and consent',len(posts())==1 and posts()[0][2]['source']=={'device':'stream:cam'} and posts()[0][2]['consent']=={'capture':True})
        window.photo_tasks.refreshSessionSources();wait(lambda:window.photo_tasks.state['session_sources']['streams']['items'][0]['in_use'])
        check('the current capture has its own input label, separate from another busy input',js('const e=document.querySelector(".pt-stream-option[data-stream-current]");return !!e&&e.textContent.includes(EfantasLocale.t("analysis.session.stream_own"))&&!e.textContent.includes(EfantasLocale.t("analysis.session.stream_in_use"));'))
        current[0].update(state='stalled',error='stream_no_data',last_frame_age_s=3.)
        window.photo_tasks.refreshSession();wait(lambda:window.photo_tasks.state['session']['state']=='stalled')
        check('input loss is displayed without starting another capture',js('return document.querySelector(".pt-session-live").textContent.includes(EfantasLocale.t("analysis.session.waiting"))||document.querySelector(".pt-session-live").textContent.includes(EfantasLocale.t("analysis.session.stalled"));') and len(posts())==1)
        current[0].update(state='active',error=None,frames=2,last_frame_age_s=.1)
        window.photo_tasks.refreshSession();wait(lambda:window.photo_tasks.state['session']['state']=='active')
        check('recovery uses the same session without another start',window.photo_tasks.state['session']['session_id']=='fixture_stream_session' and len(posts())==1)
        js('document.querySelector(".pt-camera-streams").scrollIntoView({block:"center"});return true;')
        window.view.grab().save(str(out/'stream-selection-en.png'))
        click('[data-photo-action=session-stop]');wait(lambda:window.photo_tasks.state['session']['state']=='stopped')
        check('stopping the session does not stop the registered camera-node sender',len(posts())==2 and posts()[1][1]=='/api/v1/sessions/fixture_stream_session/stop' and not any('/api/inputs/stream' in row[1] for row in calls))
        wait(lambda:not window.photo_tasks.state['session_sources']['streams']['items'][0]['in_use'])
        wait(lambda:js('return [...document.querySelectorAll(".pt-camera-streams button")].some(e=>e.textContent==="cam"&&!e.disabled);'))
        check('successful stop refreshes occupancy without another start',len(posts())==2)
        supported[0]=False;window.photo_tasks.refreshCapabilities()
        wait(lambda:not window.photo_tasks.state['capabilities']['sessions'].get('camera_streams'))
        wait(lambda:js('return !document.querySelector(".pt-camera-streams");'))
        check('older server capabilities hide camera-node selection and send no start',len(posts())==2)
        check('camera-node journey has no renderer errors',not window.page.console_errors)
        result={'passed':True,'checks':checks,'session_posts':len(posts()),'mutation_requests':[row for row in calls if row[0] not in ('GET','HEAD')],'scope':'Actual shipped app; generated JPEG and synthetic ephemeral HTTP responses only. No camera, stream sender, inference or external API.'}
        (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'passed':True,'checks':len(checks)}))
    finally:
        window.exit_approved=True;window.close();QTest.qWait(80);fixture.close();token.unlink(missing_ok=True)


if __name__=='__main__':main()
