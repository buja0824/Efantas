'use strict';
// This PC's inputs: the camera list refreshes and says why it is empty; choosing a region starts fresh on every drag,
// can be reset, and has a magnifier; the capture banner keeps its Stop button and reads out only state changes.
// Synthetic DOM only: no camera, screen, network or native call is made.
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
  const viewer=(key,open)=>document.dispatchEvent({type:'efantas-image-viewer',detail:{key,open}});
  const setViewer=isOpen=>{context.EfantasImageViewer={isOpen};};
  return {capture,locale:context.EfantasLocale,calls,action,pointer,box,loupe,viewer,setViewer,html:(packet=preview)=>capture.renderPanel(ready,packet)};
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

test('the enlarged view of this PC preview is offered with its notes and asks for detail only while open and not sending',()=>{
  const h=captureHarness(),details=()=>h.calls.filter(row=>row[0]==='detail'),t=key=>h.locale.t(key);
  let html=h.html();
  assert.match(html,/<div class="ac-image-frame"[^>]* data-viewer-key="capture:local" data-viewer-caption="[^"]*Fixture camera[^"]*">/);
  assert.match(html,/<div class="ac-preview-tools"><button type="button" class="button secondary-button iv-open ac-view-large" data-image-viewer-open="capture:local">/);
  assert.match(h.html({...preview,preview:null}),/ac-view-large" data-image-viewer-open="capture:local" disabled/);
  // The region block opens the same view ready to choose a region, but only while the preview shows and nothing is sent.
  assert.match(html,/<div class="ac-crop-tools"><button [^>]*data-app-capture-action="crop-toggle"[^>]*>.*?<\/button><button type="button" class="button secondary-button iv-open ac-view-region" data-image-viewer-open="capture:local" data-image-viewer-region>/);
  for(const changes of [{preview:null},{status:'starting'},{status:'sending'},{recoverable:true}])assert.match(h.html({...preview,...changes}),/ac-view-region" data-image-viewer-open="capture:local" data-image-viewer-region disabled/,JSON.stringify(changes));
  assert.doesNotMatch(html,/data-viewer-note/);
  const screen={id:'screen:0',kind:'screen',mode:'full',label:'Screen'},window={id:'screen:w',kind:'screen',mode:'window',label:'Window'};
  assert.ok(h.html({...preview,selection:screen,sources:[camera,screen]}).includes(' data-viewer-note="'+t('capture.view_mirror')+'"'),'a whole-screen capture warns that the view is captured too');
  assert.doesNotMatch(h.html({...preview,selection:window,sources:[camera,window]}),/data-viewer-note/);
  assert.ok(h.html({...preview,status:'sending'}).includes(' data-viewer-note="'+t('capture.view_sending')+'"'),'while sending the view says it is a small local copy');
  assert.match(h.html({...preview,status:'sending'}),/data-image-viewer-open="capture:local">/,'viewing stays available while sending');
  let open=false;h.setViewer(key=>open&&key==='capture:local');
  open=true;h.viewer('other:key',true);assert.deepEqual(details(),[],'another image opening asks for nothing');
  h.viewer('capture:local',true);assert.deepEqual(details(),[['detail',true]],'opening the view asks once for the detailed preview');
  h.capture.accept({...preview,preview_detail:true});assert.equal(details().length,1,'Qt confirming it asks nothing more');
  open=false;h.viewer('capture:local',false);assert.deepEqual(details().at(-1),['detail',false],'closing gives it back');
  open=true;h.viewer('capture:local',true);
  // Sending starts with the view open: the detailed preview Qt still sends is given back once and never asked for again.
  let before=details().length;
  h.capture.accept({...preview,revision:5,status:'sending',preview_detail:true});
  assert.deepEqual(details().slice(before),[['detail',false]],'never while sending: given back once');
  before=details().length;
  h.capture.accept({...preview,revision:6,status:'sending',preview_detail:false});h.viewer('capture:local',true);
  assert.deepEqual(details().slice(before),[],'never while sending: not asked for again');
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

// The capture banner shown on every page, with the live display (live-hud.js) feeding its line. The small DOM parses
// markup into nodes, so a node that a redraw replaces is no longer connected (isConnected follows the parent chain).
function bannerHarness(){
  const listeners=new Map(),callbacks=[],calls=[],timers=[];
  const decode=value=>String(value).replace(/&(?:amp|lt|gt|quot|#39);/g,entity=>({'&amp;':'&','&lt;':'<','&gt;':'>','&quot;':'"','&#39;':"'"}[entity]));
  const detach=node=>{const rows=node.parentNode?.childNodes;if(rows)rows.splice(rows.indexOf(node),1);node.parentNode=null;};
  // One compound selector: a tag, #id, .class, [attribute] or [attribute="value"].
  const one=(node,selector)=>[...selector.matchAll(/([.#]?[\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g)].every(([,name,key,value])=>name
    ?(name[0]==='#'?node.id===name.slice(1):name[0]==='.'?node.className.split(/\s+/).includes(name.slice(1)):node.tagName===name.toUpperCase())
    :node.hasAttribute(key)&&(value===undefined||node.getAttribute(key)===value));
  class Node{
    get nextSibling(){const rows=this.parentNode?.childNodes;return rows?rows[rows.indexOf(this)+1]??null:null;}
    get isConnected(){for(let node=this;node;node=node.parentNode)if(node===document)return true;return false;}
    remove(){detach(this);}
  }
  class Text extends Node{constructor(value){super();this.nodeType=3;this.parentNode=null;this.data=String(value);}get textContent(){return this.data;}}
  class Element extends Node{
    constructor(tag){super();this.nodeType=1;this.tagName=tag.toUpperCase();this.parentNode=null;this.childNodes=[];this.attributes={};this.dataset={};this.hidden=false;this.disabled=false;}
    get id(){return this.attributes.id??'';}
    set id(value){this.attributes.id=String(value);}
    get className(){return this.attributes.class??'';}
    set className(value){this.attributes.class=String(value);}
    setAttribute(key,value){this.attributes[key]=String(value);if(key.startsWith('data-'))this.dataset[key.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=String(value);if(key==='hidden'||key==='disabled')this[key]=true;}
    getAttribute(key){return Object.hasOwn(this.attributes,key)?this.attributes[key]:null;}
    hasAttribute(key){return Object.hasOwn(this.attributes,key);}
    append(...nodes){for(const node of nodes){detach(node);node.parentNode=this;this.childNodes.push(node);}}
    after(...nodes){for(const node of nodes.reverse()){detach(node);node.parentNode=this.parentNode;this.parentNode.childNodes.splice(this.parentNode.childNodes.indexOf(this)+1,0,node);}}
    set innerHTML(html){for(const node of [...this.childNodes])detach(node);this.append(...parse(html));}
    insertAdjacentHTML(where,html){if(where!=='afterend')throw new Error('unexpected position: '+where);this.after(...parse(html));}
    get textContent(){return this.childNodes.map(node=>node.textContent).join('');}
    set textContent(value){for(const node of [...this.childNodes])detach(node);if(String(value))this.append(new Text(value));}
    contains(node){for(;node;node=node.parentNode)if(node===this)return true;return false;}
    matches(selector){return selector.split(',').some(part=>{
      const steps=part.trim().split(/\s+/);if(!one(this,steps.pop()))return false;
      let node=this.parentNode;
      for(const step of steps.reverse()){while(node instanceof Element&&!one(node,step))node=node.parentNode;if(!(node instanceof Element))return false;node=node.parentNode;}
      return true;
    });}
    closest(selector){for(let node=this;node instanceof Element;node=node.parentNode)if(node.matches(selector))return node;return null;}
    querySelectorAll(selector){return this.childNodes.filter(node=>node instanceof Element).flatMap(node=>[...(node.matches(selector)?[node]:[]),...node.querySelectorAll(selector)]);}
    querySelector(selector){return this.querySelectorAll(selector)[0]??null;}
  }
  function parse(html){
    const top=[],stack=[];
    for(const m of String(html).matchAll(/<(\/?)([a-z][a-z0-9-]*)([^>]*)>|([^<]+)/gi)){
      const parent=stack.at(-1);
      if(m[4]!==undefined){const text=new Text(decode(m[4]));if(parent)parent.append(text);else top.push(text);continue;}
      if(m[1]){stack.pop();continue;}
      const node=new Element(m[2]);
      for(const attribute of m[3].matchAll(/([a-z][a-z0-9-]*)(?:="([^"]*)")?/gi))node.setAttribute(attribute[1],decode(attribute[2]??''));
      if(parent)parent.append(node);else top.push(node);
      if(!/^(input|img|br)$/i.test(m[2]))stack.push(node);
    }
    return top;
  }
  const document=new Element('#document'),body=new Element('body'),bar=new Element('header');
  bar.className='app-bar';document.append(body);body.append(bar);
  Object.assign(document,{body,documentElement:{lang:'en'},activeElement:null,createElement:tag=>new Element(tag),getElementById:id=>document.querySelector('#'+id),
    addEventListener(name,fn){const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},
    dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);return true;}});
  const context=vm.createContext({document,Intl,URL,console,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},
    setInterval:fn=>timers.push(fn),clearInterval:id=>{timers[id-1]=null;}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','live-hud.js','app-capture.js'])vm.runInContext(file(name),context,{filename:name});
  context.EfantasLocale.setLanguage('en');
  const platform={appCapture:{stateChanged:{connect:cb=>callbacks.push(cb)},stopCapture:()=>calls.push('stop'),endPreview:()=>calls.push('preview-stop')},photoTasks:{stateChanged:{connect(){}}}};
  // The live display connects first, as in the app, so the banner line reads the packet it was just given.
  context.EfantasLiveHud.install(platform);context.EfantasAppCapture.install(platform);
  const send=packet=>{const raw=JSON.stringify({revision:1,sources:[camera],selection:camera,preview:null,session_id:null,frames_sent:0,last_seq:null,recoverable:false,...packet});for(const cb of callbacks)cb(raw);};
  return {calls,send,tick:()=>{for(const fn of timers)fn?.();},banner:()=>document.getElementById('app-capture-global'),t:key=>context.EfantasLocale.t(key),
    click:target=>document.dispatchEvent({type:'click',target})};
}

test('capture packets keep the banner Stop button, so a press or keyboard focus on it survives, and its state text',()=>{
  const h=bannerHarness();
  h.send({status:'sending',session_id:'s1'});
  const banner=h.banner(),stop=banner.querySelector('[data-app-capture-action="stop"]'),state=()=>banner.querySelector('strong').textContent;
  assert.ok(stop);assert.equal(state(),h.t('capture.global_sending'));
  for(const seq of [101,102]){
    h.send({status:'sending',session_id:'s1',frames_sent:seq-100,last_seq:seq});
    assert.equal(banner.querySelector('[data-app-capture-action="stop"]'),stop,'frame '+seq+' keeps the same Stop button');
    assert.equal(stop.isConnected,true);
    assert.equal(state(),h.t('capture.global_sending'),'and the same state text');
    assert.match(banner.querySelector('[data-live-hud-line]').textContent,new RegExp('#'+seq),'while the live line follows the frames');
  }
  h.tick();
  assert.equal(banner.querySelector('[data-app-capture-action="stop"]'),stop,'the display clock keeps it too');
  h.send({status:'stalled',session_id:'s1',frames_sent:2,last_seq:102});
  assert.equal(stop.isConnected,true,'so does a change of the capture state');assert.equal(state(),h.t('capture.stalled'));
  h.click(stop);assert.deepEqual(h.calls,['stop']);
});

test('only the banner state text is a status region: the live line numbers stay outside it and it changes only with the capture state',()=>{
  const h=bannerHarness();
  h.send({status:'starting'});
  const banner=h.banner();
  assert.equal(banner.getAttribute('role'),null,'the banner itself is not read out');
  const regions=()=>banner.querySelectorAll('[role="status"]'),status=regions()[0];
  assert.equal(regions().length,1);assert.equal(status.textContent,h.t('capture.starting'));
  // Every write to the status region replaces its text node; record the text at each write.
  const written=[status.textContent];let node=status.childNodes[0];
  const look=()=>{if(status.childNodes[0]!==node){node=status.childNodes[0];written.push(status.textContent);}};
  h.send({status:'sending',session_id:'s1'});look();
  for(let n=1;n<=5;n++){h.send({status:'sending',session_id:'s1',frames_sent:n,last_seq:100+n});look();h.tick();look();}
  const line=banner.querySelector('[data-live-hud-line]');
  assert.match(line.textContent,/#105/);assert.equal(line.closest('[role="status"]'),null,'the numbers are outside the status region');
  h.send({status:'stalled',session_id:'s1',frames_sent:5,last_seq:105});look();
  h.send({status:'sending',session_id:'s1',frames_sent:6,last_seq:106});look();
  h.send({status:'preview'});look();
  assert.equal(regions().length,1);assert.equal(regions()[0],status,'the same status element throughout, also when the controls change');
  assert.deepEqual(written,['capture.starting','capture.global_sending','capture.stalled','capture.global_sending','capture.global_preview'].map(key=>h.t(key)));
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
