'use strict';
// This PC's inputs: the camera list refreshes and says why it is empty; choosing a region starts fresh on every drag,
// can be reset, and has a magnifier. Synthetic DOM only: no camera, screen, network or native call is made.
const koFixtures=require('./fixtures/ko/capture_inputs.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const file=name=>fs.readFileSync(path.join(desktop,name),'utf8');
const ready={connection:'ready',can_write:true,busy:false,server_instance_id:'fixture',capabilities:{sessions:{app_capture:{supported:true}}}};
const camera={id:'camera:fixture',kind:'camera',label:'Fixture camera'};
const preview={status:'preview',revision:4,preview:'data:image/jpeg;base64,c3ludGhldGlj',preview_size:{width:1280,height:720},selection:camera,sources:[camera],region:[.1,.1,.5,.5]};

function element(extra={}){return {hidden:true,style:{},...extra};}
function captureHarness(){
  const listeners=new Map(),calls=[],box=element(),loupe=element();
  // The frame carries data-crop-enabled exactly when the current render gives it (as the DOM patch would).
  let capture=null;const cropOn=()=>/data-crop-enabled="true"/.test(capture.renderPanel(ready,capture.snapshot()));
  const frame={hasAttribute:name=>name==='data-crop-enabled'&&cropOn(),querySelector:selector=>selector==='.ac-loupe'?loupe:null,
    getBoundingClientRect:()=>({left:0,top:0,width:200,height:100}),setPointerCapture(){},releasePointerCapture(){}};
  const panel={contains:()=>false,replaceChildren(){},querySelectorAll:()=>[],querySelector:()=>null};
  const document={documentElement:{lang:'ko'},activeElement:null,body:{},querySelectorAll:()=>[],getElementById:()=>null,
    querySelector:selector=>({'.ac-panel':panel,'.ac-crop-box':box,'.ac-image-frame':frame})[selector]||null,
    createElement:()=>({innerHTML:'',content:{}}),
    addEventListener(name,fn){const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},
    dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
  const context=vm.createContext({document,Intl,URL,console,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','app-capture.js'])vm.runInContext(file(name),context,{filename:name});
  context.EfantasLocale.setLanguage('ko');
  capture=context.EfantasAppCapture;
  const bridge={stateChanged:{connect(){}},getState(callback){callback(preview);},refreshSources:()=>calls.push(['refresh']),
    setRegion:body=>calls.push(['region',body]),setPreviewDetail:on=>calls.push(['detail',on]),selectSource:id=>calls.push(['select',id])};
  capture.afterRender({appCapture:bridge,photoTasks:{}},ready);
  const action=name=>document.dispatchEvent({type:'click',target:{closest:()=>({disabled:false,dataset:{appCaptureAction:name},closest:()=>null})}});
  const onFrame={closest:selector=>selector==='.ac-image-frame[data-crop-enabled]'&&cropOn()?frame:null};
  const pointer=(type,x,y,extra={})=>document.dispatchEvent({type,pointerId:1,pointerType:'mouse',clientX:x,clientY:y,target:onFrame,preventDefault(){},...extra});
  return {capture,locale:context.EfantasLocale,calls,action,pointer,box,loupe,html:(packet=preview)=>capture.renderPanel(ready,packet)};
}

test('the camera list has a refresh button beside it and says why it is empty instead of showing nothing',()=>{
  const h=captureHarness(),t=key=>h.locale.t(key);
  for(const key of ['capture.refresh_cameras','capture.crop_reset','capture.camera_restart'])assert.equal(t(key),koFixtures.labels[key]);
  assert.equal(h.locale.t('capture.zoom_level',{zoom:3}),koFixtures.labels['capture.zoom_level']);
  const empty={...preview,sources:[],selection:null,preview:null};
  let html=h.html(empty);
  const row=html.match(/<div class="ac-camera-row"><details class="input-dropdown ac-camera-list"[^>]*>[\s\S]*?<\/details>(<button[^>]*>)/);
  assert.ok(row,'the refresh button follows the camera list');
  assert.match(row[1],/data-app-capture-action="refresh-cameras" aria-label="([^"]+)" title="\1"/);
  assert.ok(row[1].includes('aria-label="'+t('capture.refresh_cameras')+'"'));
  assert.ok(html.includes(t('capture.no_camera')));
  for(const code of ['failed','permission','restart']){
    html=h.html({...empty,camera_issue:code});
    assert.ok(html.includes('<p class="ac-camera-issue" role="status">'+t('capture.camera_'+code)+'</p>'),code);
    assert.ok(!html.includes(t('capture.no_camera')),code+' replaces the empty-list text');
  }
  html=h.html({...empty,camera_issue:'<unknown>'});
  assert.ok(html.includes(t('capture.no_camera')));assert.doesNotMatch(html,/ac-camera-issue/);
  html=h.html({...preview,camera_issue:'restart'});
  assert.match(html,/data-app-capture-action="select" data-value="camera:fixture"/);
  assert.ok(html.includes('</div><p class="ac-camera-issue" role="status">'+t('capture.camera_restart')+'</p></div></details>'));
  assert.match(h.html({...preview,status:'sending'}),/data-app-capture-action="refresh-cameras"[^>]* disabled/);
  h.action('refresh-cameras');
  assert.deepEqual(h.calls.filter(row=>row[0]==='refresh'),[['refresh']]);
  h.locale.setLanguage('en');
  html=h.html({...empty,camera_issue:'restart'});
  assert.match(html,/If a camera you connected is not listed, restart the app\.<\/p><\/div><\/div><\/details><button[^>]* aria-label="Refresh camera list" title="Refresh camera list">/);
  assert.doesNotMatch(h.html({...empty,camera_issue:'failed'}),new RegExp(koFixtures.hangul));
});

test('choosing a region stays on after each drag, offers reset and a magnifier, and asks for detail only meanwhile',()=>{
  const h=captureHarness(),details=()=>h.calls.filter(row=>row[0]==='detail');
  let html=h.html();
  assert.match(html,/data-app-capture-action="crop-clear"/);
  assert.doesNotMatch(html,/data-crop-enabled|crop-reset|zoom-in|ac-crop-hint/);
  assert.deepEqual(details(),[]);
  h.action('crop-toggle');
  html=h.html();
  assert.match(html,/data-crop-enabled="true"/);
  assert.match(html,/data-app-capture-action="crop-reset"/);assert.doesNotMatch(html,/data-app-capture-action="crop-clear"/);
  assert.ok(html.includes('<p class="ac-crop-hint">'+h.locale.t('capture.crop_hint')+'</p>'));
  assert.match(html,/<div class="ac-loupe" hidden aria-hidden="true"><\/div>/);
  assert.ok(html.includes(h.locale.t('capture.zoom_level',{zoom:3})));
  assert.deepEqual(details(),[['detail',true]],'a larger preview is asked once while choosing');
  h.action('zoom-in');assert.ok(h.html().includes(h.locale.t('capture.zoom_level',{zoom:4})));
  for(let i=0;i<6;i++)h.action('zoom-in');
  html=h.html();assert.ok(html.includes(h.locale.t('capture.zoom_level',{zoom:8})));assert.match(html,/data-app-capture-action="zoom-in"[^>]* disabled/);
  for(let i=0;i<9;i++)h.action('zoom-out');
  html=h.html();assert.ok(html.includes(h.locale.t('capture.zoom_level',{zoom:2})));assert.match(html,/data-app-capture-action="zoom-out"[^>]* disabled/);
  assert.equal(details().length,1);
  h.action('crop-reset');
  assert.deepEqual(h.calls.filter(row=>row[0]==='region'),[['region','null']]);
  // Qt's answer (next revision, same source) keeps selection mode, so the next drag can start at once.
  h.capture.accept({...preview,revision:5,region:null,preview_detail:true});
  html=h.html(h.capture.snapshot());
  assert.match(html,/data-crop-enabled="true"/);assert.match(html,/data-app-capture-action="crop-reset" disabled/);
  assert.equal(details().length,1);
  // Another source ends selection mode and the detailed preview with it.
  const screen={id:'screen:0',kind:'screen',mode:'full',label:'Screen'};
  h.capture.accept({...preview,revision:6,selection:screen,sources:[camera,screen],region:null,preview_detail:true});
  html=h.html(h.capture.snapshot());
  assert.doesNotMatch(html,/data-crop-enabled|crop-reset/);
  assert.deepEqual(details().at(-1),['detail',false]);
});

test('stopping the preview ends selection mode, so choosing the same source again starts without it',()=>{
  const h=captureHarness(),details=()=>h.calls.filter(row=>row[0]==='detail');
  h.action('crop-toggle');
  assert.match(h.html(),/data-crop-enabled="true"/);
  h.capture.accept({...preview,status:'idle',preview:null});                 // Stop preview: the same revision, no picture
  h.capture.accept({...preview,revision:5,preview_detail:true});             // the same camera chosen again; Qt still has the detailed preview on
  const html=h.html(h.capture.snapshot());
  assert.doesNotMatch(html,/data-crop-enabled|crop-reset/);
  assert.match(html,/data-app-capture-action="crop-clear"/);
  assert.deepEqual(details().at(-1),['detail',false]);                        // so the detailed preview is given back
  h.action('crop-toggle');
  h.capture.accept({...preview,revision:6,status:'sending'});                 // sending ends it too
  h.capture.accept({...preview,revision:7});
  assert.doesNotMatch(h.html(h.capture.snapshot()),/data-crop-enabled|crop-reset/);
});

test('every drag starts a new region at once; a click keeps the previous one; the magnifier follows the pointer',()=>{
  const h=captureHarness();
  h.action('crop-toggle');
  assert.equal(h.box.hidden,false,'the current region is shown');
  h.pointer('pointerdown',150,80);
  assert.equal(h.box.hidden,true,'a press hides the previous region: the drag starts fresh');
  assert.equal(h.loupe.hidden,false);
  assert.match(h.loupe.style.backgroundImage,/^url\("data:image\/jpeg;base64,c3ludGhldGlj"\)$/);
  assert.equal(h.loupe.style.backgroundSize,'600px 300px');assert.equal(h.loupe.style.backgroundPosition,(66-450)+'px '+(66-240)+'px');
  h.pointer('pointermove',190,95);
  assert.equal(h.box.hidden,false);assert.deepEqual([h.box.style.left,h.box.style.top],['75%','80%']);
  h.pointer('pointerup',190,95);
  const region=JSON.parse(h.calls.find(row=>row[0]==='region')[1]);
  assert.deepEqual(region.map(n=>Math.round(n*1000)/1000),[.75,.8,.2,.15]);
  h.calls.length=0;
  h.pointer('pointerdown',20,20);h.pointer('pointerup',20,20);
  assert.deepEqual(h.calls.filter(row=>row[0]==='region'),[],'a click sends nothing');
  assert.equal(h.box.hidden,false);assert.deepEqual([h.box.style.left,h.box.style.width],['10%','50%']);
  h.pointer('pointermove',30,30,{target:{closest:()=>null}});
  assert.equal(h.loupe.hidden,true,'the magnifier hides outside the preview');
  h.pointer('pointermove',40,40);assert.equal(h.loupe.hidden,false);
  h.pointer('pointerout',40,40,{relatedTarget:null});assert.equal(h.loupe.hidden,true,'and when the pointer leaves the window');
  h.action('crop-toggle');h.pointer('pointermove',40,40);
  assert.equal(h.loupe.hidden,true,'only while choosing a region');
});

test('the magnifier sits beside the pointer inside the preview and centres the spot under it',()=>{
  const {capture}=captureHarness();
  const view=capture.loupeView({x:100,y:50},400,300,3,120);
  assert.deepEqual(JSON.parse(JSON.stringify(view)),{left:118,top:68,size:120,backgroundWidth:1200,backgroundHeight:900,backgroundX:-240,backgroundY:-90});
  assert.equal(view.backgroundX+100*3,60);assert.equal(view.backgroundY+50*3,60);
  const edge=capture.loupeView({x:390,y:290},400,300,2,120);
  assert.deepEqual([edge.left,edge.top],[390-18-120,290-18-120]);
  const outside=capture.loupeView({x:-50,y:999},400,300,2,120);
  assert.deepEqual([outside.left,outside.top,outside.backgroundX,outside.backgroundY],[18,300-18-120,60,60-600]);
  for(const args of [[null,400,300,3],[{x:1,y:1},0,300,3],[{x:Number.NaN,y:1},400,300,3],[{x:1,y:1},400,300,Infinity]])
    assert.equal(capture.loupeView(...args),null);
  assert.deepEqual([capture.nextZoom(3,1),capture.nextZoom(8,1),capture.nextZoom(2,-1),capture.nextZoom(6,-1),capture.nextZoom(7,1)],[4,8,2,4,4]);
  assert.equal(capture.cameraIssue('toString'),'');assert.equal(capture.cameraIssue(null),'');
});

function connectionsHarness(){
  const callbacks={},listeners=new Map(),calls=[];
  const signal=name=>({connect:fn=>{callbacks[name]=fn;}}),method=name=>(...args)=>calls.push([name,...args]);
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],querySelector:()=>null,addEventListener(name,fn){const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
  const context=vm.createContext({document,Intl,console,location:{hash:''},setTimeout(){},Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},
    EfantasLLMSetup:{render:()=>'',snapshot:()=>({routing:{chat:{configured:true}}})},
    EfantasPlatform:{ready:{then:fn=>fn()},preferences:{get:(_key,fallback)=>fallback,set:method('preference')},assistantApi:{openSettings:method('open-settings')},settingsApi:{openWorkspace:method('workspace')},
      sourcePicker:{stateChanged:signal('source'),inlineChanged:signal('inputs'),refresh:method('picker-refresh'),loadInline:method('load-inputs'),selectInline:method('select-input'),captureInline:method('capture'),pickInlineFile:method('pick-file'),sendInlineFile:method('send-file'),cancelUpload:method('cancel-upload')},
      setupFlow:{stateChanged:signal('flow'),refresh:method('setup-refresh'),begin:method('begin'),discover:method('discover'),connectDevice:method('connect'),prepare:method('prepare'),scanLan:method('scan'),useLan:method('use-lan')},
      connectionApi:{stateChanged:signal('state'),refresh:method('connection-refresh'),check:method('check')}},
    EfantasDesktop:{photoTasks:{snapshot:()=>({state:{}})}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','connections.js'])vm.runInContext(file(name),context,{filename:name});
  context.EfantasLocale.setLanguage('ko');calls.length=0;
  const click=attribute=>{const button={dataset:{},hasAttribute:name=>name===attribute};for(const fn of listeners.get('click')||[])fn({target:{closest:selector=>selector==='button,a'?button:null}});};
  return {locale:context.EfantasLocale,connections:context.EfantasConnections,calls,click,accept:(name,value)=>callbacks[name](JSON.stringify(value))};
}

test('the device camera list has its own refresh button and shows loading or failure instead of an empty list',()=>{
  const h=connectionsHarness(),t=key=>h.locale.t(key),camera=html=>html.match(/<div class="source-camera-row">[\s\S]*?<\/details>(<button[^>]*>)/);
  assert.equal(t('source.refresh_cameras'),koFixtures.labels['source.refresh_cameras']);
  h.accept('state',{state:'ready',origin:'http://fixture:8790'});h.accept('flow',{target:'local'});h.accept('source',{});
  h.accept('inputs',{phase:'loading',rows:[]});
  let html=h.connections.render(),row=camera(html);
  assert.ok(row,'the refresh button follows the camera list');
  assert.match(row[1],/data-source-refresh /);assert.ok(row[1].includes('aria-label="'+t('source.refresh_cameras')+'"'));
  assert.ok(html.includes('<div class="input-dropdown-body"><div class="setup-devices"></div><p>'+t('connection_view.loading_videos')+'</p>'));
  h.accept('inputs',{phase:'error',error:'synthetic failure',rows:[]});
  html=h.connections.render();
  assert.ok(html.includes('<div class="setup-devices"></div><p>'+t('connection_view.video_failed')+'</p>'));
  assert.ok(!html.includes(t('connection_view.camera_empty')));
  h.accept('inputs',{phase:'ready',rows:[]});
  assert.ok(h.connections.render().includes('<div class="setup-devices"></div><p>'+t('connection_view.camera_empty')+'</p>'));
  h.accept('source',{busy:true});
  assert.match(camera(h.connections.render())[1],/data-source-refresh disabled/);
  h.accept('source',{});
  const loads=()=>h.calls.filter(row=>row[0]==='load-inputs').length,before=loads();
  h.click('data-source-refresh');
  assert.equal(loads(),before+1);
});
