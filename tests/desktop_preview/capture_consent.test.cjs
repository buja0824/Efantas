'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const messages=Object.fromEntries(['ko','en'].map(language=>[language,JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/i18n/'+language+'.json'),'utf8')).messages]));
const data=name=>structuredClone(responses[name].body.data);
const ready=extra=>({connection:'ready',supported:true,can_write:true,busy:false,...extra});

function fixture(code=null,language='ko'){
  const packet=responses['sessions.sources'].body;
  const state={server_instance_id:packet.server_instance_id,capabilities:data('capabilities.stage5'),session_sources:structuredClone(packet.data)};
  state.session_sources.camera={available:true,devices:[{device:0,path:'/dev/video0',name:'Fixture USB camera'}]};
  if(code)state.session_sources.screen={available:false,type:code==='wayland'?'wayland':code==='no_display'?'unknown':'x11',
    reason:messages[language]['session.capture.'+code].replace('{error}','ImportError'),reason_code:code,modes:['full','window','region']};
  return ready(state);
}
function harness(state){
  const events=new Map(),handlers={},calls=[];
  const container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,handler)=>handlers[name]=handler};
  const document={documentElement:{lang:'ko'},activeElement:null,querySelectorAll:()=>[],
    getElementById:id=>id==='photo-tasks-view'?container:null,
    addEventListener(name,handler){events.set(name,[...(events.get(name)||[]),handler]);},
    removeEventListener(name,handler){events.set(name,(events.get(name)||[]).filter(row=>row!==handler));},
    dispatchEvent(event){for(const handler of events.get(event.type)||[])handler(event);}};
  const root=vm.createContext({document,Intl,console,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  const bridge={};
  // A received snapshot and a locale redraw have no authority to start/retry a command.
  for(const method of ['startSession','chooseScreenRegion','captureSession','stopSession','startRun','watch','refreshSessionSources'])bridge[method]=(...args)=>calls.push([method,...args]);
  const ui=root.EfantasPhotoTasks,controller=ui.create(bridge);
  controller.accept(structuredClone(state));controller.render('researcher','compose');controller.afterRender();
  return {ui,controller,calls,locale:root.EfantasLocale,
    accept:next=>controller.accept(structuredClone(next)),
    consent(){handlers.change({target:{id:'photo-capture-consent',checked:true,dataset:{}}});},
    choose(name,value){controller.action('session-choice',JSON.stringify({name,value}));},
    selected:()=>controller.snapshot().draft.captureConsent};
}
function camera(h){h.choose('sessionKind','camera');h.choose('sessionDevice','0');}

for(const code of ['wayland','no_display','no_xcb','pillow_unusable'])test('server '+code+' KO/EN reason replay preserves camera consent without starting capture',()=>{
  const state=fixture(code),next=fixture(code,'en'),before=structuredClone(state),h=harness(state);camera(h);
  assert.notEqual(state.session_sources.screen.reason,next.session_sources.screen.reason);
  h.consent();h.locale.setLanguage('en');h.accept(next);
  assert.equal(h.selected(),true);assert.deepEqual(h.calls,[]);
  assert.deepEqual(state,before);assert.equal(h.controller.snapshot().state.session_sources.screen.reason,next.session_sources.screen.reason);
  h.locale.setLanguage('ko');h.accept(state);assert.equal(h.selected(),true);assert.deepEqual(h.calls,[]);
  // Only this deliberate action sends the selected device with the user's consent.
  h.controller.action('session-start');
  assert.deepEqual(h.calls,[['startSession',JSON.stringify({kind:'camera',source:{device:0},fps:5,buffer_s:15,consent:{capture:true}})]]);
  assert.equal(h.selected(),false);h.controller.destroy();
});

test('a locale redraw does not create consent that the user has not provided',()=>{
  const h=harness(fixture('wayland'));camera(h);h.locale.setLanguage('en');h.accept(fixture('wayland','en'));
  assert.equal(h.selected(),false);h.controller.action('session-start');assert.deepEqual(h.calls,[]);h.controller.destroy();
});

const changes=[
  ['server instance',s=>s.server_instance_id='other-server'],
  ['camera device ID',s=>s.session_sources.camera.devices[0].device=1],
  ['camera path',s=>s.session_sources.camera.devices[0].path='/dev/video2'],
  ['camera name',s=>s.session_sources.camera.devices[0].name='Different hardware'],
  ['camera availability',s=>s.session_sources.camera.available=false],
  ['camera membership',s=>s.session_sources.camera.devices.push({device:2,path:'/dev/video2',name:'New camera'})],
  ['screen availability',s=>s.session_sources.screen.available=false],
  ['screen type',s=>s.session_sources.screen.type='wayland'],
  ['screen display',s=>s.session_sources.screen.display=':2'],
  ['screen modes',s=>s.session_sources.screen.modes.pop()],
  ['window ID',s=>s.session_sources.screen.windows[0].window_id='0xdead'],
  ['window title',s=>s.session_sources.screen.windows[0].title='Different window'],
  ['window geometry',s=>s.session_sources.screen.windows[0].rect[0]++],
  ['monitor index',s=>s.session_sources.screen.monitors[0].index=99],
  ['monitor identity',s=>s.session_sources.screen.monitors[0].name='Different monitor'],
  ['monitor primary flag',s=>s.session_sources.screen.monitors[0].primary=false],
  ['monitor geometry',s=>s.session_sources.screen.monitors[0].rect[2]++],
  ['limits',s=>s.session_sources.limits.fps[1]=8],
  ['session capability',s=>s.capabilities.sessions.preview=!s.capabilities.sessions.preview],
  ['unknown source field',s=>s.session_sources.future_revision=2],
  ['unknown screen field',s=>s.session_sources.screen.future_permission={granted:false}],
  ['unknown camera field',s=>s.session_sources.camera.devices[0].serial='different-serial'],
  ['unknown capability field',s=>s.capabilities.sessions.future_permission='different'],
  // storage is localized presentation copy. Unknown future
  // policy fields must still revoke consent instead of receiving that exception.
  ['non-contract notice',s=>s.session_sources.future_notice='A changed storage policy'],
];
for(const [name,mutate] of changes)test('changed '+name+' revokes capture consent without sending a command',()=>{
  const state=fixture(),next=structuredClone(state),h=harness(state);camera(h);h.consent();mutate(next);h.accept(next);
  assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.action('session-start');assert.deepEqual(h.calls,[]);h.controller.destroy();
});

for(const [name,mutate] of [
  ['known code',s=>s.session_sources.screen.reason_code='no_xcb'],
  ['missing code',s=>delete s.session_sources.screen.reason_code],
  ['unknown code',s=>s.session_sources.screen.reason_code='future_capture_error'],
  ['malformed code',s=>s.session_sources.screen.reason_code=['wayland']],
  ['missing reason',s=>delete s.session_sources.screen.reason],
  ['malformed reason',s=>s.session_sources.screen.reason={message:'Different detail'}],
])test('changed '+name+' never receives the translated-reason exception',()=>{
  const state=fixture('wayland'),next=structuredClone(state),h=harness(state);camera(h);h.consent();mutate(next);h.accept(next);
  assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

for(const code of [undefined,'future_capture_error',['wayland']])test('legacy or unrecognized code '+JSON.stringify(code)+' retains reason text in the consent binding',()=>{
  const state=fixture('wayland');if(code===undefined)delete state.session_sources.screen.reason_code;else state.session_sources.screen.reason_code=code;
  const next=structuredClone(state),h=harness(state);camera(h);h.consent();h.accept(state);assert.equal(h.selected(),true);
  next.session_sources.screen.reason='New detail, not inferred from its wording';h.accept(next);
  assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('available screen reasons are conservatively retained even if a known error code is present',()=>{
  const state=fixture('wayland');state.session_sources.screen.available=true;
  const next=structuredClone(state),h=harness(state);camera(h);h.consent();next.session_sources.screen.reason='Different reason';h.accept(next);
  assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('JSON object key order does not revoke consent and source snapshots are never modified',()=>{
  const state=fixture('wayland'),h=harness(state),reverse=value=>Array.isArray(value)?value.map(reverse):value&&typeof value==='object'?Object.fromEntries(Object.entries(value).reverse().map(([k,v])=>[k,reverse(v)])):value;
  camera(h);h.consent();h.accept(reverse(state));assert.equal(h.selected(),true);assert.deepEqual(h.calls,[]);
  const before=JSON.stringify(state);h.ui.captureConsentBinding(state);assert.equal(JSON.stringify(state),before);h.controller.destroy();
});

for(const [name,mutate] of [
  ['missing sources',s=>delete s.session_sources],['null sources',s=>s.session_sources=null],['array sources',s=>s.session_sources=[]],
  ['missing capabilities',s=>delete s.capabilities],['null session capabilities',s=>s.capabilities.sessions=null],['array session capabilities',s=>s.capabilities.sessions=[]],
  ['missing server ID',s=>delete s.server_instance_id],['empty server ID',s=>s.server_instance_id=''],['malformed server ID',s=>s.server_instance_id=42],
])test(name+' clears consent even on an otherwise identical replay',()=>{
  const state=fixture(),h=harness(state);mutate(state);h.accept(state);h.consent();assert.equal(h.selected(),true);h.accept(state);
  assert.equal(h.selected(),false);assert.equal(h.ui.captureConsentBinding(state),null);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

for(const [key,value] of [
  ['sessionKind','camera'],['screenMode','window'],['sessionMonitor','DP-2'],['sessionWindow','0x1a00007'],['sessionDevice','0'],
  ['sessionFps','7'],['sessionBuffer','30'],['regionX','10'],['regionY','10'],['regionW','100'],['regionH','100'],
])test('explicit '+key+' selection changes still revoke consent',()=>{
  const h=harness(fixture());h.consent();h.controller.setDraft(key,value);
  assert.equal(h.selected(),false);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('a newly selected screen region still revokes consent despite an unchanged source fingerprint',()=>{
  const state=fixture(),next=structuredClone(state),h=harness(state);h.consent();
  next.screen_region={selection_id:'region-selection',server_instance_id:state.server_instance_id,rect:[10,20,100,200]};h.accept(next);
  assert.equal(h.selected(),false);assert.equal(h.controller.snapshot().draft.screenMode,'region');assert.equal(h.controller.snapshot().draft.regionW,'100');assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('malformed non-JSON context cannot produce a reusable binding',()=>{
  const h=harness(fixture()),state=fixture();state.session_sources.future=Infinity;assert.equal(h.ui.captureConsentBinding(state),null);
  state.session_sources.future=undefined;assert.equal(h.ui.captureConsentBinding(state),null);
  state.session_sources.future=state.session_sources;assert.equal(h.ui.captureConsentBinding(state),null);h.controller.destroy();
});
