"""Desktop views and explicit commands for the frozen 80/81 backend contract."""
import json
import time

from importlib.util import module_from_spec as _module_from_spec, spec_from_file_location as _spec_from_file_location
from pathlib import Path as _Path

from importlib.util import module_from_spec as _locale_module, spec_from_file_location as _locale_spec_from
from pathlib import Path as _LocalePath
_locale_spec = _locale_spec_from(__name__ + "_locale", _LocalePath(__file__).with_name("app_locale.py"))
_locale = _locale_module(_locale_spec)
_locale_spec.loader.exec_module(_locale)

_inline_spec = _spec_from_file_location('efantas_inline_ui', _Path(__file__).with_name('inline_dialogs.py'))
_inline = _module_from_spec(_inline_spec)
_inline_spec.loader.exec_module(_inline)

from PySide6.QtCore import QObject,QTimer,QUrl,Signal,Slot
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkProxy,QNetworkRequest,QNetworkReply
from PySide6.QtWidgets import QMessageBox

READS={'calibration':'/api/search/calibration','summaries':'/api/search/summaries?limit=20&all=0',
       'routing':'/api/llm/routing','usage':'/api/llm/usage'}

class SearchInsights(QObject):
    stateChanged=Signal(str)
    def __init__(self,api,parent=None,*,allow_search=False,allow_configuration=False):
        super().__init__(parent)
        self.api=api;self.allow_search=allow_search;self.allow_configuration=allow_configuration
        self.network=QNetworkAccessManager(self);self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.closed=False;self.busy=False;self.unresolved=False;self.message='';self.generation=None;self.status=None
        self.connected=False;self.received=0;self.route='';self.pending=set();self.reading=set();self.requests=[]
        self.values={k:{'status':'idle','value':None} for k in READS}
        self.timer=QTimer(self);self.timer.setInterval(5000);self.timer.timeout.connect(self.refresh)
        if api:
            api.snapshotReady.connect(self.observe);api.connectionChanged.connect(self.connection)
    @Slot(str)
    def observe(self,raw):
        if self.closed:return
        try:
            packet=json.loads(raw)['state'];generation=(packet.get('search') or {}).get('generation')
            if self.generation!=generation:
                for key in ('calibration','summaries'):self.values[key]={'status':'idle','value':None}
            self.generation=generation;self.status=(packet.get('search') or {}).get('status');self.received=time.monotonic()
        except (ValueError,TypeError,KeyError,AttributeError):return
        self.publish()
    @Slot(str)
    def connection(self,raw):
        if self.closed:return
        try:self.connected=json.loads(raw).get('status')=='ready'
        except (ValueError,AttributeError):self.connected=False
        if not self.connected:
            for value in self.values.values():value['status']='offline'
        self.publish()
    def fresh(self):return self.connected and time.monotonic()-self.received<25
    def publish(self):
        if not self.closed:self.stateChanged.emit(json.dumps({'generation':self.generation,'search_status':self.status,'connected':self.fresh(),
            'busy':self.busy,'unresolved':self.unresolved,'message':self.message,'can_summary':self.allow_search,
            'can_configure':self.allow_configuration,'can_calibrate':self.allow_search and self.allow_configuration,**self.values},ensure_ascii=False))
    @Slot(str)
    def watch(self,route):
        route=route if route in ('progress','monitor','settings') else ''
        if self.closed or self.route==route:return
        self.route=route
        if route:self.timer.start();self.refresh()
        else:self.timer.stop()
    def request(self,method,path,body,done):
        assert (method=='GET' and path in (*READS.values(),'/api/state','/api/device')) or (method=='POST' and path in ('/api/search/calibration','/api/search/summary'))
        if self.closed:return
        if not self.api or not self.api.transport_available:
            QTimer.singleShot(0,lambda:done(False,None,None) if not self.closed else None);return
        req=QNetworkRequest(QUrl(self.api.origin+path));req.setTransferTimeout(240000 if method=='POST' else 6000)
        req.setRawHeader(b'Accept-Language',_locale.language().encode('ascii'))
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        req.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        req.setRawHeader(b'Content-Type',b'application/json')
        reply=self.network.get(req) if method=='GET' else self.network.post(req,json.dumps(body).encode())
        self.pending.add(reply);self.requests.append((method,path));self.requests=self.requests[-100:];data=bytearray()
        def read():
            if reply.isOpen():data.extend(bytes(reply.readAll()))
            if len(data)>1024*1024:reply.abort()
        def end():
            read();self.pending.discard(reply)
            try:value=json.loads(data) if len(data)<=1024*1024 else None
            except (ValueError,UnicodeError):value=None
            if not self.closed:done(reply.error()==QNetworkReply.NetworkError.NoError,reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute),value)
            reply.deleteLater()
        reply.readyRead.connect(read);reply.finished.connect(end)
    @Slot()
    def refresh(self):
        if self.closed:return
        if not self.api or not self.api.running or not self.api.transport_available:self.publish();return
        keys=('routing','usage') if self.route=='settings' else ('calibration','summaries') if self.route else ()
        for key in keys:
            if key in self.reading:continue
            generation=self.generation;self.reading.add(key)
            def done(ok,status,value,key=key,generation=generation):
                self.reading.discard(key)
                if key in ('calibration','summaries') and self.generation!=generation:return
                valid=ok and status==200 and isinstance(value,dict)
                valid=valid and (key not in ('calibration','summaries') or value.get('generation')==self.generation)
                self.values[key]={'status':'ready' if valid else 'unsupported' if status in (404,405,501) else 'offline','value':value if valid else None}
                self.publish()
            self.request('GET',READS[key],None,done)
        self.publish()
    @Slot()
    def acknowledgeUnknown(self):
        if self.busy:return
        self.unresolved=False;self.message=_locale.text('native.p2.analysis.search_insights.6855e83462', fallback="The previous request's success was not established. Check current server status and select only the actions you need.");self.refresh()
    @Slot(str)
    def command(self,action):
        if self.closed or self.busy or self.unresolved or not self.fresh() or type(self.generation) is not int:return
        if action not in ('run','apply','revert','off','summary'):return
        if not self.allow_search or (action!='summary' and not self.allow_configuration):return
        blocker=getattr(self.parent(),'connection_blocker',lambda:'')()
        if blocker:self.message=blocker;self.publish();return
        baseline=self.values['calibration'].get('value') or {}
        phase=(baseline.get('calibration') or {}).get('status')
        if action!='summary' and (self.values['calibration']['status']!='ready' or self.status!='running'):return
        if action=='apply' and phase!='proposed' or action=='revert' and phase!='applied' or action=='off' and phase!='proposed':return
        if action=='run' and phase in ('starting','collecting','judging'):return
        if action in ('apply','revert'):
            result=_inline.question(self.parent(),_locale.text('native.p2.analysis.search_insights.3abf3a3f56', fallback='Search calibration: ')+(_locale.text('native.p2.analysis.search_insights.6a1c963d5b', fallback='Apply') if action=='apply' else _locale.text('graph_editor.undo', fallback='Undo')),
                _locale.text('native.p2.analysis.search_insights.420bcf8b45', fallback='Pause the current search, change settings, and restart? Video files may restart from the beginning.'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if result!=QMessageBox.StandardButton.Yes:return
        generation=self.generation;self.busy=True;self.message=_locale.text('native.p2.analysis.search_insights.830869db33', fallback='Rechecking the current search and job status.');self.publish()
        def fail(message):self.busy=False;self.message=message;self.publish()
        def checked(ok,status,value):
            if not ok or status!=200 or not isinstance(value,dict) or (value.get('search') or {}).get('generation')!=generation or not value.get('search'):
                fail(_locale.text('native.p2.analysis.search_insights.e9ddbf0019', fallback='The search changed or could not be retrieved, so no request was sent. Check again.'));return
            if action!='summary' and value['search'].get('status')!='running':fail(_locale.text('native.p2.analysis.search_insights.8bfc6956be', fallback='Calibration is not changed while a search is preparing or stopping.'));return
            self.request('GET','/api/device',None,device_checked)
        def device_checked(ok,status,value):
            if not ok or status!=200 or not isinstance(value,dict) or (value.get('job') or {}).get('running') is not False:
                fail(_locale.text('native.p2.analysis.search_insights.415c68746c', fallback='Wait for other device jobs to finish first.'));return
            if action=='summary':send();return
            def calibration_checked(ok,status,value):
                if not ok or status!=200 or value!=baseline:fail(_locale.text('native.p2.analysis.search_insights.e6a01afe95', fallback='Calibration status changed. Review the latest information and select again.'));self.refresh();return
                send()
            self.request('GET',READS['calibration'],None,calibration_checked)
        def send():
            if self.generation!=generation or not self.fresh():fail(_locale.text('native.p2.analysis.search_insights.7aa9910662', fallback='The connection or search changed, so nothing was sent.'));return
            path='/api/search/summary' if action=='summary' else '/api/search/calibration'
            self.message=_locale.text('native.p2.analysis.search_insights.d0e9535ce5', fallback='Preparing the summary report.') if action=='summary' else _locale.text('native.p2.analysis.search_insights.a0af8d5a5c', fallback='The server is processing the calibration request.');self.publish()
            self.request('POST',path,{} if action=='summary' else {'action':action},finished)
        def finished(ok,status,value):
            self.busy=False
            if ok and status==200 and isinstance(value,dict) and type(value.get('ok')) is bool:
                self.message=(_locale.text('native.p2.analysis.search_insights.7ce1ba2451', fallback='The request was processed. Check the latest status.') if value['ok'] else str(value.get('why') or value.get('message') or _locale.text('native.p2.analysis.search_insights.7332fe4ce6', fallback='No summary report was generated this time.')))
            elif status in (400,401,403,404,409,422):self.message=_locale.text('native.p2.analysis.search_insights.d9e3461ae3', fallback='The request could not be made. ')+str((value or {}).get('error') or _locale.text('native.p2.analysis.search_insights.281f079b80', fallback='Check current status and permissions.')) if isinstance(value,dict) else _locale.text('native.p2.analysis.search_insights.f846d721b1', fallback='The server rejected the request.')
            else:self.unresolved=True;self.message=_locale.text('native.p2.analysis.search_insights.c0875a529d', fallback='The outcome could not be verified. It will not be resent automatically. Fetch the latest status.')
            if self.generation!=generation:self.message+=_locale.text('native.p2.analysis.search_insights.6df3e4deef', fallback=' The search changed in the meantime; do not interpret this as a result for the current search.')
            self.api.refresh();self.refresh();self.publish()
        self.request('GET','/api/state',None,checked)
    @Slot()
    def editRouting(self):
        if self.closed or not self.allow_configuration:return
        window=self.parent()
        if window.connection_blocker():self.message=_locale.text('native.p2.analysis.search_insights.71630a32fc', fallback='Finish the current job before changing model assignments.');self.publish();return
        window.open_routing()
    def close(self):
        self.closed=True;self.timer.stop()
        for reply in list(self.pending):
            try:reply.finished.disconnect();reply.readyRead.disconnect()
            except (TypeError,RuntimeError):pass
            reply.abort();reply.deleteLater()
        self.pending.clear()
