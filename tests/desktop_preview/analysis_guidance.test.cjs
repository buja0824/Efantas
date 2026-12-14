'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const data=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const response=name=>structuredClone(data[name].body.data);
function harness(){
  const timers=new Map(),calls=[],elapsedNode={textContent:''};let count=0,cleared=0;
  const listeners=new Map(),document={documentElement:{lang:'ko'},querySelectorAll:s=>s==='[data-photo-interpretation-elapsed]'?[elapsedNode]:[],getElementById:()=>null,
    addEventListener(n,fn){listeners.set(n,[...(listeners.get(n)||[]),fn]);},removeEventListener(){},dispatchEvent(e){for(const fn of listeners.get(e.type)||[])fn(e);}};
  const context=vm.createContext({document,Intl,URL,console,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},setInterval(fn){timers.set(++count,fn);return count;},clearInterval(id){timers.delete(id);cleared++;}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js','task-extensions.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
  const bridge={stopWaitingForInterpretation:()=>calls.push('stop-wait'),cancelRun:()=>calls.push('cancel-run')};
  const controller=context.EfantasPhotoTasks.create(bridge);
  const base={connection:'ready',supported:true,can_write:true,busy:false,input:response('inputs.register_path').input,server_instance_id:'fixture-server'};
  controller.accept(base);
  return {context,controller,calls,timers,elapsedNode,cleared:()=>cleared,base,locale:context.EfantasLocale};
}
test('interpretation shows elapsed time and stops only this wait, preserving the user draft',()=>{
  const h=harness();h.locale.setLanguage('en');h.controller.setDraft('requestText','Find the red car');
  h.controller.accept({...h.base,busy:true,phase:'interpreting',interpretation_started_at:new Date(Date.now()-5000).toISOString()});
  const before=JSON.stringify(h.controller.snapshot().draft),html=h.controller.render('beginner');
  assert.match(html,/Interpreting the request/);assert.match(html,/Stop waiting/);assert.match(html,/\d+ s elapsed/);
  assert.equal(h.timers.size,1);for(const tick of h.timers.values())tick();assert.match(h.elapsedNode.textContent,/\d+ s elapsed/);
  assert.deepEqual(h.calls,[]);h.controller.action('stop-interpretation-wait');assert.deepEqual(h.calls,['stop-wait']);
  assert.equal(JSON.stringify(h.controller.snapshot().draft),before);
  h.controller.accept({...h.base,phase:'request'});assert.equal(h.timers.size,0);
  h.controller.action('stop-interpretation-wait');assert.deepEqual(h.calls,['stop-wait']);h.controller.destroy();
});
test('disposing an interpreting view clears its clock and sends no cancellation',()=>{
  const h=harness();h.controller.accept({...h.base,busy:true,phase:'interpreting'});assert.equal(h.timers.size,1);
  h.controller.destroy();assert.equal(h.timers.size,0);assert.deepEqual(h.calls,[]);
});
test('Home input shortcuts stage the matching input mode without starting capture or analysis',()=>{
  const h=harness();
  for(const kind of ['camera','screen','image','video']){
    assert.equal(h.controller.prepareInput(kind),true);
    const snapshot=h.controller.snapshot();assert.equal(snapshot.draft.inputMode,['camera','screen'].includes(kind)?'live':'file');
    if(['camera','screen'].includes(kind))assert.equal(snapshot.draft.sessionKind,kind);
    assert.equal(snapshot.state.input.input_id,h.base.input.input_id);assert.equal(snapshot.draft.captureConsent,false);assert.deepEqual(h.calls,[]);
  }
  assert.equal(h.controller.prepareInput('unexpected'),false);
  h.controller.accept({...h.base,busy:true});assert.equal(h.controller.prepareInput('camera'),false);h.controller.destroy();
});
test('the mandatory review checkbox explains the blocked plan button and disappears only after explicit selection',()=>{
  const h=harness();h.locale.setLanguage('en');h.controller.accept({...h.base,...response('tasks.create'),phase:'confirm'});
  assert.match(h.controller.render('beginner'),/Required: select the checkbox above to create a plan/);
  h.controller.setDraft('confirmed',true);assert.doesNotMatch(h.controller.render('beginner'),/id="photo-confirm-hint"/);assert.deepEqual(h.calls,[]);h.controller.destroy();
});
test('an unavailable server display has a readable reason without fabricating a preview',()=>{
  const h=harness();h.locale.setLanguage('en');
  const state={...h.base,capabilities:{sessions:{}},session_sources:{screen:{available:false,reason:'Synthetic headless server.'}}};
  const html=h.context.EfantasPhotoTasks.renderSessions(state,{sessionKind:'screen'},true);
  assert.match(html,/server has no screen available/);assert.match(html,/Synthetic headless server/);assert.doesNotMatch(html,/<img[^>]*src="data:/);assert.deepEqual(h.calls,[]);h.controller.destroy();
});
test('zero model candidates has a specific empty state only after the matching completed search',()=>{
  const h=harness();h.locale.setLanguage('en');const ext=h.context.EfantasTaskExtensions;
  const state={sources:[],candidates:[],detectors:[],concept:'tumbler',source:'hf',can_write:true,busy:false};
  assert.doesNotMatch(ext.renderModels(state),/No model candidates found/);
  assert.match(ext.renderModels({...state,model_search:{concept:'tumbler',source:'hf'}}),/No model candidates found/);
  assert.doesNotMatch(ext.renderModels({...state,model_search:{concept:'dog',source:'hf'}}),/No model candidates found/);
  assert.doesNotMatch(ext.renderModels({...state,busy:true,model_search:{concept:'tumbler',source:'hf'}}),/No model candidates found/);h.controller.destroy();
});
test('contradictory legacy server guidance is folded while the original remains exact',()=>{
  const h=harness();h.locale.setLanguage('en');const ext=h.context.EfantasTaskExtensions;
  const original={code:'consent_required',message:'Accept <literal> legacy terms first.  \n',details:{revision:'old'}};
  ext.accept({sources:[],candidates:[],detectors:[],error:{code:'format_changed',message:'Search again.',message_key:'te.native.model.format_changed',server_error:original}});
  const html=ext.render({},'models'),details=html.match(/<details class="te-server-error-details"[^>]*>([\s\S]*?)<\/details>/)?.[1];
  assert.ok(details);assert.match(details,/Accept &lt;literal&gt; legacy terms first\.  \n/);assert.match(details,/consent_required/);
  assert.doesNotMatch(html.slice(0,html.indexOf('<details class="te-server-error-details"')),/Accept &lt;literal&gt;/);
  assert.equal(JSON.stringify(ext.snapshot().state.error.server_error),JSON.stringify(original));h.controller.destroy();
});

test('transport loss removes both the interpretation timer and inert stop control',()=>{
  for(const connection of ['error','unavailable','checking']){
    const h=harness();h.controller.accept({...h.base,busy:true,phase:'interpreting'});
    assert.equal(h.timers.size,1);
    h.controller.accept({...h.base,connection,busy:true,phase:'interpreting'});
    assert.equal(h.timers.size,0);assert.doesNotMatch(h.controller.render('beginner'),/data-photo-action="stop-interpretation-wait"/);
    h.controller.action('stop-interpretation-wait');assert.deepEqual(h.calls,[]);h.controller.destroy();
  }
});
test('checking the review box is not advertised as sufficient when another prerequisite blocks planning',()=>{
  for(const patch of [{can_write:false},{busy:true},{pending_command:{kind:'start'}},{pending_session_command:{kind:'capture'}},{run:{state:'running'}}]){
    const h=harness();h.controller.accept({...h.base,...response('tasks.create'),phase:'confirm',...patch});
    assert.doesNotMatch(h.controller.render('beginner'),/id="photo-confirm-hint"/);assert.deepEqual(h.calls,[]);h.controller.destroy();
  }
  const h=harness();h.controller.accept({...h.base,...response('tasks.create'),phase:'confirm'});h.controller.setDraft('changed',true);
  assert.doesNotMatch(h.controller.render('beginner'),/id="photo-confirm-hint"/);h.controller.destroy();
});
test('a headless screen explanation preserves the server reason exactly once',()=>{
  const h=harness(),state={...h.base,capabilities:{sessions:{}},session_sources:{screen:{available:false,reason:'Synthetic headless server.'}}};
  const html=h.context.EfantasPhotoTasks.renderSessions(state,{sessionKind:'screen'},true);
  assert.equal(html.split('Synthetic headless server.').length-1,1);assert.equal((html.match(/class="pt-capture-unavailable"/g)||[]).length,1);h.controller.destroy();
});
test('the idle line of a connected server names the connection, not readiness: the analysis model may still need preparing',()=>{
  const h=harness();
  for(const lang of ['en','ko']){
    h.locale.setLanguage(lang);h.controller.accept({...h.base,input:null});
    const note=(h.controller.render('beginner').match(/<p class="pt-status-note">([^<]*)<\/p>/)||[])[1]||'';
    assert.equal(note,h.locale.t('analysis.status.ready_input'));
    if(lang==='en')assert.equal(note,'Analysis server connected · Choose an input to begin');
    assert.ok(note.startsWith(h.locale.t('analysis.status.ready')),lang+': '+note);
    assert.ok(!note.includes(h.locale.t('route.preparation.title')),lang+': '+note);
  }
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});
