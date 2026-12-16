'use strict';
// Device connection as process steps (device, analysis request permission, new analysis), and every guide for a
// missing analysis permission leading to the permission step and its fix. Synthetic native objects only.
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const locale=require('./fixtures/locale_harness.cjs').install();
const photoTasks=require(path.join(desktop,'photo-tasks.js'));
const workbench=require(path.join(desktop,'workbench.js'));
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const READONLY={connection:'ready',supported:true,write_allowed:false,any_write_allowed:false,can_write:false,mutation_blocker:''};
const STOP_ONLY={...READONLY,any_write_allowed:true};
const ALLOWED={connection:'ready',supported:true,write_allowed:true,any_write_allowed:true,can_write:true,mutation_blocker:''};
const LOCAL={state:'ready',origin:'http://127.0.0.1:8790',profile:{name:'Synthetic server',method:'local'}};

function page({photo=READONLY,connection=LOCAL,server=null,flow=null,setupFlow=true,steps=true,language='en'}={}){
  const listeners=new Map(),windowListeners=new Map(),callbacks={},calls=[],frames=[],focused=[],revealed=[],nodes=new Map();
  let hash='#home',clock=1000;
  const signal=name=>({connect:callback=>{callbacks[name]=callback;}});
  const method=name=>(...args)=>calls.push([name,...args]);
  const main={querySelector:selector=>nodes.get(selector)||null};
  const document={activeElement:null,getElementById:id=>id==='main'?main:null,dispatchEvent(){},
    addEventListener(name,callback){listeners.set(name,[...(listeners.get(name)||[]),callback]);}};
  class FakeDate extends Date{static now(){return clock;}}
  const root=vm.createContext({URL,Date:FakeDate,console,document,
    location:{get hash(){return hash;},set hash(value){value=String(value||'');hash=value&&!value.startsWith('#')?'#'+value:value;}},
    Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},
    requestAnimationFrame:callback=>{frames.push(callback);return frames.length;},
    addEventListener(name,callback){windowListeners.set(name,[...(windowListeners.get(name)||[]),callback]);},
    getComputedStyle:()=>({visibility:'visible'}),
    EfantasPaneNavigation:{reveal:(node,options)=>{revealed.push([node.id,options?.block]);return true;}},
    EfantasDesktop:{photoTasks:{assistantSnapshot:()=>({state:photo})},provider:{snapshot:()=>server||{connected:connection.state==='ready'}},mode:'api'},
    EfantasLLMSetup:{render:()=>''},
    EfantasPlatform:{ready:{then:callback=>callback()},settingsApi:{openWorkspace:method('workspace'),openPreview:method('preview')},
      ...(setupFlow?{setupFlow:{stateChanged:signal('flow'),refresh(){},begin:method('begin'),discover:method('discover'),connectDevice:method('connect'),prepare:method('prepare'),reconnectCurrent:method('reconnect')}}:{}),
      connectionApi:{stateChanged:signal('state'),refresh(){},check:method('check')}},
    fetch(){throw Error('The connection page must not use browser networking');}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workbench-status.js',...(steps?['process-steps.js']:[]),'connections.js'])
    vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  root.EfantasLocale.setLanguage(language);
  callbacks.state(JSON.stringify(connection));
  if(flow)callbacks.flow(JSON.stringify(flow));
  const render=()=>root.EfantasConnections.render();
  return {root,calls,focused,revealed,render,t:key=>root.EfantasLocale.t(key),
    flow(value){callbacks.flow(JSON.stringify(value));},
    // The shell draws Device connection into #main: index its steps the way the page marks them.
    draw(){
      nodes.clear();
      for(const match of render().matchAll(/<section\b([^>]*)>/g)){
        const id=match[1].match(/\bid="([^"]+)"/)?.[1];if(!id)continue;
        const node={id,focus:options=>focused.push([id,options?.preventScroll===true])};
        nodes.set('#'+id,node);
        if(/\bdata-ps-current="true"/.test(match[1]))nodes.set('.connection-step[data-ps-current="true"]',node);
      }
    },
    erase(){nodes.clear();},
    navigate(value){root.location.hash=value;for(const callback of windowListeners.get('hashchange')||[])callback({});},
    flush(){for(const callback of frames.splice(0))callback();},
    pending:()=>frames.length,
    advance(ms){clock+=ms;},
    click(attributes){
      const element={id:attributes.id,dataset:Object.fromEntries(Object.entries(attributes).filter(([name])=>name.startsWith('data-'))
        .map(([name,value])=>[name.slice(5).replace(/-([a-z])/g,(_all,letter)=>letter.toUpperCase()),value])),
        hasAttribute:name=>Object.hasOwn(attributes,name)};
      for(const callback of listeners.get('click')||[])callback({target:{closest:selector=>selector==='button,a'?element:null}});
    }};
}
const sections=html=>[...html.matchAll(/<section\b([^>]*)>/g)].map(match=>({
  id:match[1].match(/\bid="([^"]+)"/)?.[1]||'',className:match[1].match(/\bclass="([^"]+)"/)?.[1]||'',
  level:match[1].match(/data-ps-level="([^"]+)"/)?.[1],state:match[1].match(/data-ps-state="([^"]+)"/)?.[1],
  current:/data-ps-current="true"/.test(match[1])})).filter(row=>/\bconnection-step\b/.test(row.className));
const stepOf=(html,id)=>html.match(new RegExp('<section\\b[^>]*\\bid="'+id+'"[\\s\\S]*?</section>'))?.[0]||'';

test('Device connection shows its steps in order with level, done state and the next step',()=>{
  for(const language of ['en','ko']){
    const offline=page({photo:{connection:'offline'},connection:{state:'offline',origin:'http://127.0.0.1:8790'},language});
    assert.deepEqual(sections(offline.render()).map(row=>[row.id,row.level,row.state,row.current]),[['connection-step-device','required','todo',true]],language);
    assert.doesNotMatch(offline.render(),/id="connection-permission"|setup-analysis-next/);

    const readonly=page({language,flow:{reconnect_available:true}}),html=readonly.render();
    assert.deepEqual(sections(html).map(row=>[row.id,row.level,row.state,row.current]),
      [['connection-step-device','required','done',false],['connection-permission','required','todo',true],['','recommended','none',false]],language);
    assert.match(html,/class="[^"]*\bsetup-analysis-next\b[^"]*"[^>]*aria-label=/);
    const permission=stepOf(html,'connection-permission');
    assert.ok(permission.includes(esc(readonly.t('connection_view.permission_title'))));
    assert.ok(permission.includes(esc(readonly.t('connection_view.permission_denied'))));
    assert.ok(permission.includes('data-connection-permission="reconnect">'+esc(readonly.t('connection_view.permission_reconnect'))+'</button>'));
    assert.ok(permission.includes('class="button secondary-button" data-connection-action="advanced">'+esc(readonly.t('connection_view.permission_options'))+'</button>'));
    // Where the app does not offer the reconnect (an SSH tunnel, a forwarded port, a practice session), connection
    // options are the fix and the primary action.
    const tunnel=page({language,flow:{reconnect_available:false}}),options=stepOf(tunnel.render(),'connection-permission');
    assert.ok(options.includes(esc(tunnel.t('connection_view.permission_denied_options'))));
    assert.doesNotMatch(options,/data-connection-permission/);
    assert.ok(options.includes('class="button primary" data-connection-action="advanced">'+esc(tunnel.t('connection_view.permission_options'))+'</button>'));
    // The device name is the done mark's note; the device step does not promise New analysis while it cannot start.
    assert.ok(stepOf(html,'connection-step-device').includes(esc(readonly.t('connection_view.step_device_note').replace('{name}','Synthetic server'))));
    assert.ok(!stepOf(html,'connection-step-device').includes(esc(readonly.t('connection_view.analysis_next'))));

    const stopOnly=page({photo:STOP_ONLY,language});
    assert.deepEqual(sections(stopOnly.render()).map(row=>[row.id,row.state,row.current]).slice(0,2),[['connection-step-device','done',false],['connection-permission','todo',true]]);

    const allowed=page({photo:ALLOWED,language}),ok=allowed.render();
    assert.deepEqual(sections(ok).map(row=>[row.id,row.state,row.current]),[['connection-step-device','done',false],['connection-permission','done',false],['','none',false]]);
    assert.ok(stepOf(ok,'connection-permission').includes(esc(allowed.t('connection_view.permission_allowed'))));
    assert.doesNotMatch(ok,/data-connection-permission|data-ps-current/);
    assert.ok(stepOf(ok,'connection-step-device').includes(esc(allowed.t('connection_view.analysis_next'))));

    // A temporary work guard is not a missing permission: the permission step stays done.
    const guarded=page({photo:{...ALLOWED,can_write:false,mutation_blocker:'Synthetic guard'},language}),blocked=guarded.render();
    assert.equal(sections(blocked)[1].state,'done');
    assert.doesNotMatch(blocked,/data-connection-permission/);
    assert.ok(blocked.includes('<h2>'+esc(guarded.t('connection_view.blocked_heading'))+'</h2>'));
  }
});

test('without the step drawing the page keeps its steps, texts and fixes',()=>{
  const plain=page({steps:false,flow:{reconnect_available:true}}),html=plain.render();
  assert.doesNotMatch(html,/data-ps-/);
  assert.match(html,/id="connection-step-device"[\s\S]*id="connection-permission"[\s\S]*setup-analysis-next/);
  assert.match(stepOf(html,'connection-permission'),/data-connection-permission="reconnect"[\s\S]*data-connection-action="advanced"/);
});

test('the permission fix reconnects this window’s own server on its click, only where the app offers it',()=>{
  const h=page({flow:{target:null,phase:'idle',rows:[],reconnect_available:true}});
  h.render();h.render();
  assert.deepEqual(h.calls,[],'drawing the page must not search, connect or open settings');
  h.click({'data-connection-permission':'reconnect'});
  // The native flow checks only the current address: no search, so no saved choice or other server can be picked.
  assert.deepEqual(h.calls,[['reconnect']]);
  // The device step opens to show the progress, with the device choice there if the server does not answer.
  const html=h.render();
  assert.match(html,/id="connection-step-device"/);assert.doesNotMatch(html,/data-setup-change/);
  assert.match(html,/data-setup-target="local"[\s\S]*data-setup-target="remote"/);
  h.calls.length=0;h.click({'data-connection-action':'advanced'});
  assert.deepEqual(h.calls,[['workspace']]);

  // An SSH tunnel, a forwarded port or a practice session: the app does not offer it, so there is no reconnect button
  // and a click that still arrives does nothing; connection options are the primary fix.
  for(const [connection,flow] of [
    [{...LOCAL,profile:{name:'Tunnel',method:'ssh'}},{target:null,phase:'idle',rows:[],reconnect_available:false}],
    [{...LOCAL,profile:{name:'Forwarded',method:'forwarded'}},{target:null,phase:'idle',rows:[]}],
    [LOCAL,null],
  ]){
    const other=page({connection,flow}),step=stepOf(other.render(),'connection-permission');
    assert.doesNotMatch(step,/data-connection-permission/,JSON.stringify(flow));
    assert.match(step,/class="button primary" data-connection-action="advanced"/);
    other.click({'data-connection-permission':'reconnect'});
    assert.deepEqual(other.calls,[],JSON.stringify(flow));
    assert.doesNotMatch(other.render(),/data-setup-target="local"/,'the device step stays as it was');
  }

  const busy=page({flow:{target:'local',phase:'connecting',busy:true,rows:[],reconnect_available:true}});
  assert.match(stepOf(busy.render(),'connection-permission'),/data-connection-permission="reconnect" disabled>/);
  const noSetup=page({setupFlow:false}),fallback=stepOf(noSetup.render(),'connection-permission');
  assert.doesNotMatch(fallback,/data-connection-permission/);assert.match(fallback,/data-connection-action="advanced"/);
});

test('the device choice names the row of the current connection',()=>{
  const flow={target:'local',phase:'ready',busy:false,rows:[
    {id:'current',title:'Synthetic PC',name:'one',address:'http://127.0.0.1:8790/'},
    {id:'other',title:'Synthetic PC',name:'two',address:'http://127.0.0.1:8791'}]};
  // A server without the old device endpoints is still the current connection when the shared summary says so.
  for(const options of [{flow},{flow,connection:{...LOCAL,state:'offline'},server:{connected:false,connection:'offline',connectionReason:'unsupported_endpoint'}}]){
    const h=page(options);
    h.click({'data-setup-change':''});
    const rows=h.render().match(/<button class="setup-device[^>]*>[\s\S]*?<\/button>/g);
    assert.equal(rows.length,2);
    assert.match(rows[0],/class="setup-device setup-device-current" data-setup-connect="current" aria-current="true"/);
    assert.ok(rows[0].includes('<small class="setup-device-badge">'+esc(h.t('connection_view.current_device'))+'</small>'));
    assert.ok(rows[0].includes(esc(h.t('connection_view.reconnect'))));
    assert.doesNotMatch(rows[1],/setup-device-current|aria-current|setup-device-badge/);
    assert.ok(rows[1].includes(esc(h.t('connection_view.connect'))));
  }
  // Not connected: no row claims to be the current connection.
  const off=page({flow,photo:{connection:'offline'},connection:{...LOCAL,state:'offline'}});
  assert.doesNotMatch(off.render(),/setup-device-current|aria-current/);
});

test('links and notices that lead to Device connection bring the step to fix into view once it is drawn',()=>{
  // Home's next action: the link navigates by itself; the step is focused after Device connection is drawn.
  const home=page();home.navigate('#home');
  home.click({'data-connection-reveal':'permission'});
  home.flush();assert.deepEqual(home.focused,[],'Home is still drawn');
  home.navigate('#connections');home.flush();assert.deepEqual(home.focused,[],'the hash changed before the page was drawn');
  home.draw();home.flush();
  assert.deepEqual(home.focused,[['connection-permission',true]]);
  assert.deepEqual(home.revealed,[['connection-permission','start']]);
  home.flush();assert.equal(home.focused.length,1,'the request is used once');assert.equal(home.pending(),0);

  // A guard notice's action: its own handler sets the route before this click listener runs.
  const notice=page();notice.navigate('#photo-tasks');
  notice.root.location.hash='#connections';notice.click({id:'action-notice-action'});
  notice.navigate('#connections');notice.draw();notice.flush();
  assert.deepEqual(notice.focused,[['connection-permission',true]]);

  // Not connected: the current step is the device step.
  const offline=page({photo:{connection:'offline'},connection:{state:'offline',origin:'http://127.0.0.1:8790'}});
  offline.navigate('#photo-tasks');offline.root.location.hash='#connections';offline.click({id:'action-notice-action'});
  offline.navigate('#connections');offline.draw();offline.flush();
  assert.deepEqual(offline.focused,[['connection-step-device',true]]);

  // A notice whose action stays on this page (a field) or leads elsewhere moves nothing here.
  const stay=page();stay.navigate('#connections');stay.draw();stay.click({id:'action-notice-action'});stay.flush();
  const away=page();away.navigate('#photo-tasks');away.root.location.hash='#photo-tasks';away.click({id:'action-notice-action'});away.navigate('#connections');away.draw();away.flush();
  assert.deepEqual([stay.focused,away.focused,stay.pending(),away.pending()],[[],[],0,0]);
});

test('focusPermission opens Device connection at the permission step, never over a field the user moved to',()=>{
  const h=page();h.navigate('#home');
  h.root.EfantasConnections.focusPermission();
  assert.equal(h.root.location.hash,'#connections');
  h.erase();h.flush();assert.deepEqual(h.focused,[]);
  h.draw();h.flush();assert.deepEqual(h.focused,[['connection-permission',true]]);

  const typing=page();typing.navigate('#home');typing.root.EfantasConnections.focusPermission();
  typing.root.document.activeElement={matches:selector=>selector.includes('input')};
  typing.draw();typing.flush();assert.deepEqual(typing.focused,[]);

  // A page that never shows ends the request instead of moving the focus later.
  const late=page();late.navigate('#home');late.root.EfantasConnections.focusPermission();
  late.flush();late.advance(5000);late.flush();assert.equal(late.pending(),0);
  late.draw();late.flush();assert.deepEqual(late.focused,[]);
});

test('the analysis guard for a missing permission names its fix and leads to Device connection',()=>{
  const previousNotice=global.EfantasActionNotice,previousLocation=global.location,notices=[];
  try{
    for(const language of ['ko','en']){
      locale.setLanguage(language);
      const state={connection:'ready',supported:true,write_allowed:false,can_write:false,busy:false,mutation_blocker:''};
      const block=photoTasks.photoActionBlock(state,{},'choose-input');
      assert.deepEqual([block.message,block.selector,block.target,block.actionLabel],
        [locale.t('analysis.guard.permission'),'','#connections',locale.t('analysis.guard.permission_action')],language);
      assert.ok(photoTasks.blockedAttributes(block).includes('data-blocked-action-label="'+esc(locale.t('analysis.guard.permission_action'))+'"'));
      // A temporary guard keeps its own words and the settings action.
      const guarded=photoTasks.photoActionBlock({...state,write_allowed:true,mutation_blocker:'Synthetic guard'},{},'choose-input');
      assert.deepEqual([guarded.message,guarded.actionLabel],['Synthetic guard',locale.t('analysis.guard.settings')]);
    }
    global.EfantasActionNotice={show:value=>notices.push(value)};global.location={hash:'#photo-tasks'};
    const calls=[],controller=photoTasks.create({chooseInput:()=>calls.push('chooseInput'),chooseImage:()=>calls.push('chooseImage')});
    try{
      controller.accept({connection:'ready',supported:true,write_allowed:false,can_write:false,busy:false});
      controller.action('choose-image');
      assert.equal(notices.length,1);assert.equal(notices[0].actionLabel,locale.t('analysis.guard.permission_action'));
      notices[0].onAction();assert.equal(global.location.hash,'#connections');assert.deepEqual(calls,[]);
    }finally{controller.destroy();}
  }finally{
    locale.setLanguage('ko');global.EfantasActionNotice=previousNotice;
    if(previousLocation===undefined)delete global.location;else global.location=previousLocation;
  }
});

test('Home names the permission fix and opens the permission step',()=>{
  try{
    for(const language of ['ko','en']){
      locale.setLanguage(language);
      for(const photo of [READONLY,STOP_ONLY]){
        const next=workbench.nextAction({photo});
        assert.deepEqual([next.route,next.reveal,next.action,next.text],['connections','permission',locale.t('workbench.next_readonly_action'),locale.t('workbench.next_readonly_help')],language);
        assert.ok(workbench.renderHome({photo}).includes('<a data-connection-reveal="permission" href="#connections" data-route="connections" class="button primary">'+esc(next.action)));
      }
      assert.equal(workbench.nextAction({photo:ALLOWED}).reveal,undefined);
      assert.doesNotMatch(workbench.renderHome({photo:ALLOWED}),/data-connection-reveal/);
      assert.doesNotMatch(workbench.renderHome({photo:{connection:'offline'}}),/data-connection-reveal/);
    }
  }finally{locale.setLanguage('ko');}
});

test('permission guidance in both languages names the Device connection page where the fix is',()=>{
  try{
    for(const language of ['en','ko']){
      locale.setLanguage(language);
      const route=locale.t('route.connections.title');
      for(const key of ['analysis.status.readonly','analysis.guard.permission','workbench.next_readonly_help','analysis.legacy.readonly'])
        assert.ok(locale.t(key).includes(route),language+' '+key+' names the page');
    }
  }finally{locale.setLanguage('ko');}
});
