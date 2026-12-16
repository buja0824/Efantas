'use strict';
const koFixtures = require('./fixtures/ko/assistant_guide_motion.test.json');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=name=>fs.readFileSync(path.join(__dirname,'../../deploy/ops_web/static/desktop',name),'utf8');

function node(){
  const classes=new Set(),events=[];
  return {hidden:false,value:'',dataset:{},events,
    classList:{add:value=>{classes.add(value);events.push(['add',value]);},remove:value=>{classes.delete(value);events.push(['remove',value]);},contains:value=>classes.has(value)},
    focus:options=>events.push(['focus',options]),scrollIntoView:options=>events.push(['scroll',options]),
    click:()=>events.push(['click'])};
}

function baseline(){return {state:{connection:'ready',server_instance_id:'fixture-server',input:{input_id:'input-one'},
  task:{task_id:'task-one'},task_confirmed:true,plan:{plan_id:'plan-one',plan_revision:2,readiness:{state:'ready'}},
  plan_confirmed:true},draft:{changed:false,requestText:koFixtures.shared.request_text}};}

function harness({chatConfigured=true,reduced=false,snapshot=baseline()}={}){
  const listeners=new Map(),mediaListeners=new Map(),timers=new Map(),calls=[],nodes=new Map();
  let timerID=0,configured=chatConfigured,current=snapshot,dialog=null;
  const main=node(),panel=node(),input=node(),toggle=node(),target=node();panel.hidden=true;
  toggle.click=()=>{calls.push(['assistant-open']);panel.hidden=false;};
  nodes.set('#main',main);nodes.set('#assistant-panel',panel);nodes.set('#assistant-input',input);nodes.set('#assistant-toggle',toggle);
  const media={matches:reduced,addEventListener:(name,callback)=>mediaListeners.set(name,callback)};
  const document={body:{dataset:{}},
    addEventListener:(name,callback)=>{if(!listeners.has(name))listeners.set(name,[]);listeners.get(name).push(callback);},
    dispatchEvent:event=>{calls.push(['event',event.type]);for(const callback of listeners.get(event.type)||[])callback(event);},
    querySelector:selector=>selector==='dialog[open]'?dialog:nodes.get(selector)||target};
  const root={EfantasLocale:globalThis.EfantasLocale,document,location:{hash:''},Event:class{constructor(type){this.type=type;}},
    setTimeout:(callback,ms)=>{const id=++timerID;timers.set(id,{callback,ms});return id;},clearTimeout:id=>timers.delete(id),
    matchMedia:()=>media,EfantasLLMSetup:{snapshot:()=>({routing:{chat:{configured}}})},
    EfantasPlatform:{preferences:{set:(...args)=>calls.push(['preference',...args]),get:(_key,fallback)=>fallback},
      ready:{then:callback=>callback()},assistantApi:{openSettings:()=>calls.push(['open-settings'])}},
    EfantasDesktop:{photoTasks:{snapshot:()=>current,revealSection:section=>calls.push(['reveal',section]),
      startRun:()=>{throw Error('Guide must not start analysis');},confirmTask:()=>{throw Error('Guide must not approve a task');},
      confirmPlan:()=>{throw Error('Guide must not approve a plan');},prepareModels:()=>{throw Error('Guide must not download models');}}},
    fetch:()=>{throw Error('Guide must not use networking');},XMLHttpRequest:()=>{throw Error('Guide must not use networking');}};
  vm.createContext(root);vm.runInContext(source('motion.js'),root);vm.runInContext(source('assistant-guide.js'),root);
  function click(selector){const entry={dataset:{}};if(selector==='[data-guide-step]')entry.dataset.guideStep='run';
    const event={target:{closest:query=>query===selector?entry:null}};for(const callback of listeners.get('click')||[])callback(event);}
  return {root,guide:root.EfantasAssistantGuide,motion:root.EfantasMotion,calls,nodes,main,panel,input,target,media,timers,
    snapshot:()=>current,setSnapshot:value=>{current=value;},setConfigured:value=>{configured=value;},setDialog:value=>{dialog=value;},
    click,flush(){for(const [id,row] of [...timers]){timers.delete(id);row.callback();}},
    reduce(value){media.matches=value;mediaListeners.get('change')?.();}};
}

const plain=value=>JSON.parse(JSON.stringify(value));

test('guide covers LLM and device connection before input without pretending local chat is connected',()=>{
  const h=harness({chatConfigured:false,snapshot:{state:{connection:'unavailable'},draft:{}}});
  assert.equal(h.guide.next(h.snapshot(),false),'llm');
  h.guide.enable(true);let html=h.guide.render(h.snapshot());
  assert.match(html,new RegExp(koFixtures.guide_covers_llm_and_device_connection_before.pattern));assert.match(html,new RegExp(koFixtures.guide_covers_llm_and_device_connection_before.pattern_2));
  h.click('[data-guide-skip]');assert.equal(h.guide.next(h.snapshot(),false),'connect');
  assert.equal(h.guide.next({state:{connection:'ready'},draft:{}},true),'input');
  assert.deepEqual(h.calls.filter(call=>call[0]==='open-settings'),[]);
});

test('a ready connection without analysis permission makes getting it the next step, on the Device connection page',()=>{
  const denied={connection:'ready',write_allowed:false,can_write:false};
  const h=harness({snapshot:{state:denied,draft:{}}});
  assert.equal(h.guide.next(h.snapshot(),true),'permission');
  // It comes before every analysis step, even with an input and a task already there.
  assert.equal(h.guide.next({state:{...baseline().state,...denied},draft:{}},true),'permission');
  // A check that blocks requests for a while is not a missing permission, and states without the field keep their steps.
  assert.equal(h.guide.next({state:{connection:'ready',write_allowed:true,can_write:false,mutation_blocker:'busy'},draft:{}},true),'input');
  assert.equal(h.guide.next({state:{connection:'ready',can_write:false},draft:{}},true),'input');
  // Connecting still comes first.
  assert.equal(h.guide.next({state:{connection:'unavailable',write_allowed:false},draft:{}},true),'connect');
  // The step has its own words, and its button opens the permission step of Device connection, nothing in New analysis.
  assert.equal(h.guide.title('permission'),globalThis.EfantasLocale.t('assistant_path.step.permission.title'));
  assert.notEqual(h.guide.title('permission'),'Get analysis permission');
  h.guide.enable(true);
  assert.match(h.guide.render(h.snapshot()),/data-guide-step="permission"/);
  const focus=[];h.root.EfantasConnections={focusPermission:()=>focus.push('permission')};
  assert.equal(h.guide.reveal('permission'),'guided');
  assert.deepEqual(focus,['permission']);
  assert.deepEqual(h.calls.filter(call=>call[0]==='reveal'),[]);
  // A page without the connection helper still lands on Device connection.
  delete h.root.EfantasConnections;
  assert.equal(h.guide.reveal('permission'),'guided');
  assert.equal(h.root.location.hash,'connections');
});

test('next step preserves order from request through task, plan, preparation and explicit execution',()=>{
  const h=harness();
  const cases=[
    [{state:{connection:'ready',input:{input_id:'input-one'}},draft:{}},'request'],
    [{state:{connection:'ready',input:{input_id:'input-one'}},draft:{requestText:koFixtures.next_step_preserves_order_from_request_through.request_text}},'interpret'],
    [{...baseline(),draft:{changed:true,requestText:koFixtures.next_step_preserves_order_from_request_through.request_text_2}},'interpret'],
    [{...baseline(),draft:{changed:true,requestText:''}},'request'],
    [{...baseline(),state:{...baseline().state,task_confirmed:false}},'review-task'],
    [{...baseline(),draft:{warningReviewRequired:true}},'review-task'],
    [{...baseline(),state:{...baseline().state,clarification:{questions:[koFixtures.next_step_preserves_order_from_request_through.questions_text]}}},'review-task'],
    [{...baseline(),state:{...baseline().state,plan:null}},'plan'],
    [{...baseline(),state:{...baseline().state,plan:{...baseline().state.plan,readiness:{state:'needs_setup'}}}},'prepare'],
    [{...baseline(),state:{...baseline().state,plan:{...baseline().state.plan,readiness:{state:'unsupported'}}}},'review-plan'],
    [{...baseline(),state:{...baseline().state,plan_confirmed:false}},'review-plan'],
    [baseline(),'run']
  ];
  for(const [snapshot,expected] of cases)assert.equal(h.guide.next(snapshot,true),expected);
  assert.deepEqual(h.calls.filter(call=>['reveal','open-settings'].includes(call[0])),[]);
});

test('busy and active runs pause guidance; terminal runs show result without turning failure into success',()=>{
  const h=harness();
  for(const patch of [{busy:true},{pending_command:{id:'pending'}},{pending_session_command:{id:'capture'}},
    ...['queued','preparing','running','cancelling'].map(state=>({run:{run_id:'run-one',state}}))]){
    const snapshot={...baseline(),state:{...baseline().state,...patch}};
    assert.equal(h.guide.next(snapshot,true),'waiting');h.guide.enable(true);
    assert.match(h.guide.render(snapshot),new RegExp(koFixtures.busy_and_active_runs_pause_guidance_terminal.pattern));assert.doesNotMatch(h.guide.render(snapshot),/data-guide-step=/);
  }
  for(const state of ['succeeded','failed','cancelled','interrupted']){
    const snapshot={...baseline(),state:{...baseline().state,run:{run_id:'run-one',state}}};
    assert.equal(h.guide.next(snapshot,true),'results');
  }
});

test('bindings contain exactly the observed server and document generation',()=>{
  const snapshot=baseline();snapshot.state.run={run_id:'run-one'};
  assert.deepEqual(plain(harness().guide.binding(snapshot)),{server_instance_id:'fixture-server',input_id:'input-one',
    task_id:'task-one',plan_id:'plan-one',plan_revision:2,run_id:'run-one'});
  assert.deepEqual(plain(harness().guide.binding({state:{}})),{server_instance_id:'',input_id:'',task_id:'',plan_id:'',plan_revision:null,run_id:''});
});

test('server, input, task, plan, revision and run changes reject stale proposals before navigation',()=>{
  const h=harness();const snapshot=baseline();snapshot.state.run={run_id:'run-one'};h.setSnapshot(snapshot);
  const binding=plain(h.guide.binding(snapshot));
  for(const key of Object.keys(binding)){
    const changed={...binding,[key]:key==='plan_revision'?3:'different'};
    assert.equal(h.guide.applyProposal({step:'run',reason:koFixtures.server_input_task_plan_revision_and_run.reason,binding:changed}),'blocked');
    assert.equal(h.root.location.hash,'');assert.equal(h.target.events.length,0);
  }
  assert.equal(h.guide.applyProposal({step:'run'}),'blocked');
  assert.equal(h.guide.applyProposal({step:'execute-shell',binding}),'unavailable');
});

test('approved guide proposals reveal controls and focus without clicking, downloading or approving',()=>{
  const h=harness();const binding=plain(h.guide.binding(h.snapshot()));
  for(const [step,route,section] of [['input','photo-tasks','input'],['interpret','photo-tasks','request'],
    ['review-task','photo-tasks','interpretation'],['plan','photo-tasks','plan'],['prepare','preparation',null],
    ['review-plan','photo-tasks','plan'],['run','photo-tasks','run'],['results','analysis-results',null],['connect','connections',null]]){
    assert.equal(h.guide.applyProposal({step,binding,reason:koFixtures.approved_guide_proposals_reveal_controls_and_focus.reason}),'guided');
    assert.equal(h.root.location.hash,route);
    if(section)assert.ok(h.calls.some(call=>call[0]==='reveal'&&call[1]===section));
    h.flush();
  }
  assert.equal(h.target.events.filter(event=>event[0]==='click').length,0);
  assert.equal(h.guide.applyProposal({step:'llm',binding}),'guided');
  assert.deepEqual(h.calls.filter(call=>call[0]==='open-settings'),[['open-settings']]);
  h.setDialog({open:true});assert.equal(h.guide.applyProposal({step:'run',binding}),'blocked');
});

test('asking the LLM opens its pane but keeps an existing draft and never sends automatically',()=>{
  const h=harness();h.input.value=koFixtures.asking_the_llm_opens_its_pane_but.value;
  h.click('[data-guide-ask]');assert.equal(h.input.value,koFixtures.asking_the_llm_opens_its_pane_but.expected);
  assert.equal(h.panel.hidden,false);assert.deepEqual(h.calls.filter(call=>call[0]==='assistant-open'),[['assistant-open']]);
  h.input.value='';h.click('[data-guide-ask]');
  assert.match(h.input.value,new RegExp(koFixtures.asking_the_llm_opens_its_pane_but.pattern));assert.match(h.input.value,new RegExp(koFixtures.asking_the_llm_opens_its_pane_but.pattern_2));
  assert.equal(h.input.events.filter(event=>event[0]==='click').length,0);
  h.setConfigured(false);h.click('[data-guide-ask]');assert.deepEqual(h.calls.filter(call=>call[0]==='open-settings'),[['open-settings']]);
});

test('proposal reasons are bounded escaped text in guidance, not markup',()=>{
  const h=harness();const binding=plain(h.guide.binding(h.snapshot()));
  assert.equal(h.guide.applyProposal({step:'run',binding,reason:'<img src=x onerror="bad()"> & '+ 'x'.repeat(1100)}),'guided');
  const html=h.guide.render(h.snapshot());assert.doesNotMatch(html,/<img|onerror="/);assert.match(html,/&lt;img/);
  assert.match(html,/&amp;/);assert.ok(!html.includes('x'.repeat(1001)));
});

test('guide preference only turns its display on and off',()=>{
  const h=harness();assert.equal(h.guide.enabled(),false);assert.equal(h.guide.render(h.snapshot()),'');
  h.guide.enable(true);assert.match(h.guide.render(h.snapshot()),/id="assistant-guide"/);
  h.click('[data-guide-toggle]');assert.equal(h.guide.enabled(),false);assert.equal(h.guide.render(h.snapshot()),'');
  assert.deepEqual(h.calls.filter(call=>call[0]==='preference'),[['preference','assistant-guide-enabled',true],['preference','assistant-guide-enabled',false]]);
});

test('motion animates a route transition once and ignores updates on the same route',()=>{
  const h=harness();h.motion.setEnabled(true);assert.equal(h.root.document.body.dataset.motion,'on');
  h.motion.pageEntered(h.main,'photo-tasks');assert.equal(h.main.classList.contains('motion-enter'),true);assert.equal(h.timers.size,1);
  const adds=h.main.events.filter(event=>event[0]==='add').length;
  h.motion.pageEntered(h.main,'photo-tasks');assert.equal(h.main.events.filter(event=>event[0]==='add').length,adds);assert.equal(h.timers.size,1);
  h.motion.pageEntered(h.main,'analysis-results');assert.equal(h.timers.size,1);h.flush();assert.equal(h.main.classList.contains('motion-enter'),false);
  assert.deepEqual(h.calls.filter(call=>call[0]==='reveal'),[]);
});

test('turning motion off or enabling reduced motion stops the pending animation and timer',()=>{
  for(const stop of [h=>h.motion.setEnabled(false),h=>h.reduce(true)]){
    const h=harness();h.motion.pageEntered(h.main,'photo-tasks');assert.equal(h.timers.size,1);stop(h);
    assert.equal(h.timers.size,0);assert.equal(h.main.classList.contains('motion-enter'),false);assert.equal(h.root.document.body.dataset.motion,'off');
    assert.equal(h.motion.snapshot().effective,false);h.motion.pageEntered(h.main,'analysis-results');assert.equal(h.timers.size,0);
  }
  const h=harness({reduced:true});h.motion.setEnabled(true);h.motion.pageEntered(h.main,'photo-tasks');assert.equal(h.timers.size,0);
  h.reduce(false);assert.equal(h.motion.snapshot().effective,true);h.motion.pageEntered(h.main,'analysis-results');assert.equal(h.timers.size,1);
});
