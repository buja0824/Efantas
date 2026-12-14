'use strict';
const koFixtures = require('./fixtures/ko/role_steps_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
const modes=['beginner','general','developer','researcher'];
const routes=['domains','models','chain','configuration','search','monitor','results','photo-tasks','activity','analysis-results','task-models'];
function readyContext(){
  return {state:{connected:true,task:{id:'query-test'},searchGeneration:0},photo:{phase:'input'},
    models:{status:'ready',updatedAt:new Date().toISOString(),selected:'card-test',value:{cards:[{id:'card-test',family:'adapter-test',task:'detection'}],layers:[{name:'detector',cardId:'card-test',model:'model-test',role:'detector',enabled:true,when:'always',base:true,targets:['car']}],adapters:{status:'ready',supported:[{id:'adapter-test',roles:['detector'],needs:['engine']} ]}}},
    configuration:{value:{requested:{revision:'requested-test'},device:{revision:'device-test'},runner:{revision:'runner-test',observedAt:'observed-test',state:'running'}}},
    domains:{inspected:'domain-test',value:{domains:[{id:'domain-test',version:'1',targets:[{id:'car'}],relations:[{id:'near',subject:'car',object:'person'}]}]}},
    commands:[{command_id:'command-test',action:'search',outcome:'running'}],
    monitor:{camera:'camera-test',status:'ready',cams:{'camera-test':{frame_age:0,pipeline:{ms_a:0,ms_clip:1.2,ms_verify:null,fps:10}}}}};
}
function harness(initial={}){
  const events=new Map(),writes=[],network=[],flow=[],focus=[],data=plain(initial),value=readyContext();let redraws=0,available=null;
  const panel={tagName:'SECTION',parentElement:null,setAttribute(name,val){focus.push([name,val]);},scrollIntoView(){focus.push(['scroll']);},focus(){focus.push(['focus']);}};
  const main={querySelector:selector=>selector==='.role-substeps'?{scrollIntoView(){}}:available?.has(selector)?panel:null,querySelectorAll:()=>[]};panel.parentElement=main;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],querySelector:selector=>selector==='#main'?main:null,
    addEventListener:(name,fn)=>events.set(name,fn),removeEventListener:(name,fn)=>{if(events.get(name)===fn)events.delete(name);},dispatchEvent:event=>events.get(event.type)?.(event)};
  const context=vm.createContext({document,Intl,console,Date,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},
    location:{hash:'#models'},requestAnimationFrame:fn=>fn(),fetch(...args){network.push(args);throw Error('Role navigation cannot make network requests.');},
    EfantasExperiments:require('../../deploy/ops_web/static/desktop/experiments.js'),
    EfantasDesktop:{flow:{openSection:value=>flow.push(value)}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','role-steps.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  context.EfantasWorkspace={photoViews:{'photo-tasks':true,activity:true,'analysis-results':true,'task-models':true},label:route=>context.EfantasLocale.language()==='en'?'Route '+route:koFixtures.shared.label_text+route};
  const preferences={get:(key,fallback)=>Object.hasOwn(data,key)?plain(data[key]):fallback,set:(key,next)=>{data[key]=plain(next);writes.push({kind:'set',key,next:plain(next)});},setStored:(key,next)=>{data[key]=plain(next);writes.push({kind:'stored',key,next:plain(next)});}};
  const controller=context.EfantasRoleSteps.create(preferences,'https://device.example',()=>value,()=>{redraws++;});
  document.addEventListener('app-locale-changed',()=>{for(const route of routes)controller.render('developer',route);redraws++;});
  function click(attrs,dataset={}){const element={disabled:false,dataset,hasAttribute:name=>Object.hasOwn(attrs,name),getAttribute:name=>attrs[name]??null};events.get('click')?.({target:{closest:()=>element}});}
  return {context,locale:context.EfantasLocale,api:context.EfantasRoleSteps,controller,preferences,data,writes,network,events,value,flow,focus,click,redraws:()=>redraws,available:selectors=>{available=new Set(selectors);}};
}

test('every role has formal Korean and English guidance with identical step IDs and destinations',()=>{
  const h=harness();
  for(const mode of modes)for(const route of routes){
    h.locale.setLanguage('ko');const ko=plain(h.api.steps(mode,route));
    for(const step of ko){assert.match(step.hint,new RegExp(koFixtures.every_role_has_formal_korean_and_english.pattern),step.id);assert.doesNotMatch(step.hint,new RegExp(koFixtures.every_role_has_formal_korean_and_english.pattern_2));}
    h.locale.setLanguage('en');const en=plain(h.api.steps(mode,route));
    assert.deepEqual(en.map(({id,target})=>({id,target})),ko.map(({id,target})=>({id,target})));
    for(const step of en){assert.doesNotMatch(step.label+step.hint,new RegExp(koFixtures.every_role_has_formal_korean_and_english.pattern_3));assert.notEqual(step.hint,ko.find(row=>row.id===step.id).hint);}
    assert.doesNotMatch(h.controller.outline('sidebar',mode,route,route,{}),new RegExp(koFixtures.every_role_has_formal_korean_and_english.pattern_3));
  }
  assert.deepEqual(h.writes,[]);assert.deepEqual(h.network,[]);
});

test('English detail panels cover each role and selection while leaving all input records unchanged',()=>{
  const h=harness(),before=JSON.stringify(h.value);h.locale.setLanguage('en');
  for(const mode of modes)for(const route of routes){
    for(const step of h.api.steps(mode,route)){h.controller.store.select(mode,route,step.id);const html=h.controller.render(mode,route);assert.doesNotMatch(html,new RegExp(koFixtures.english_detail_panels_cover_each_role_and.pattern),mode+':'+route+':'+step.id);}
  }
  assert.equal(JSON.stringify(h.value),before);assert.deepEqual(h.network,[]);assert.equal(h.writes.some(row=>row.kind==='stored'),false);
});

test('diagnostic labels translate but model, adapter, domain, command, runner, and camera values stay raw and escaped',()=>{
  const h=harness();h.locale.setLanguage('en');
  const raw=koFixtures.diagnostic_labels_translate_but_model_adapter_domain.raw;
  h.value.models.selected=raw;h.value.models.value.cards=[{id:raw,family:raw,task:raw,extensions:{adapter:raw}}];
  h.value.models.value.adapters={status:raw,supported:[{id:raw,roles:[raw],needs:{engine:raw}}]};
  h.value.domains.inspected=raw;h.value.domains.value.domains=[{id:raw,version:raw,targets:[{id:raw}],relations:[{id:raw,subject:raw,object:raw}]}];
  h.value.configuration.value={requested:{revision:raw},device:{revision:raw},runner:{revision:raw,observedAt:raw,state:raw}};
  h.value.commands=[{action:raw,command_id:raw,outcome:raw}];h.value.state.task.id=raw;
  h.value.monitor.camera=raw;h.value.monitor.status=raw;h.value.monitor.cams={[raw]:{frame_age:0,pipeline:{ms_a:0,ms_clip:12,ms_verify:null}}};
  const before=JSON.stringify(h.value);
  for(const id of ['adapter','requirements','limits','contract','requested','stored','runner','command','timing']){
    const html=h.api.diagnostics(id,h.value);assert.match(html,new RegExp(koFixtures.diagnostic_labels_translate_but_model_adapter_domain.pattern));assert.doesNotMatch(html,/<script>/);
  }
  const timing=h.api.diagnostics('timing',h.value);assert.match(timing,/0\.0 ms/);assert.match(timing,/0\.0 s/);assert.match(timing,/Unavailable/);assert.match(timing,/not represent current execution performance/);
  assert.equal(JSON.stringify(h.value),before);assert.deepEqual(h.writes,[]);assert.deepEqual(h.network,[]);
});

test('language changes preserve chosen steps, fold state, and a saved chain without writing preferences',()=>{
  const baselineKey='role-chain-baseline:'+encodeURIComponent('https://device.example');
  const baseline={at:'2026-10-16T00:00:00.000Z',layers:[{name:koFixtures.language_changes_preserve_chosen_steps_fold_state.name,card:koFixtures.language_changes_preserve_chosen_steps_fold_state.card,model:koFixtures.language_changes_preserve_chosen_steps_fold_state.model,role:'detector',enabled:false,when:'always'}]};
  const h=harness({[baselineKey]:baseline});
  h.controller.store.select('researcher','chain','diff');
  h.click({'data-role-fold':'sidebar','aria-expanded':'true'},{roleFold:'sidebar',mode:'researcher',stepRoute:'chain'});
  const before=JSON.stringify(h.data),writes=h.writes.length;
  assert.match(h.controller.outline('sidebar','researcher','chain','chain'),/aria-expanded="false"/);
  const ko=h.controller.render('researcher','chain');assert.match(ko,new RegExp(koFixtures.language_changes_preserve_chosen_steps_fold_state.pattern));assert.match(ko,new RegExp(koFixtures.language_changes_preserve_chosen_steps_fold_state.pattern_2));
  h.locale.setLanguage('en');const en=h.controller.render('researcher','chain');
  assert.match(en,/Comparison baseline/);assert.match(en,new RegExp(koFixtures.language_changes_preserve_chosen_steps_fold_state.pattern_2));assert.match(en,/role-step-diff[^>]*aria-pressed="true"/);
  assert.match(h.controller.outline('sidebar','researcher','chain','chain'),/aria-expanded="false"/);
  h.locale.setLanguage('ko');assert.equal(h.controller.store.selected('researcher','chain'),'diff');
  assert.equal(JSON.stringify(h.data),before);assert.equal(h.writes.length,writes);assert.deepEqual(h.network,[]);
});

test('an explicit local baseline save happens once and its status changes language without another save',()=>{
  const h=harness();h.controller.store.select('developer','chain','diff');h.click({'data-role-pin':''});
  assert.equal(h.writes.filter(row=>row.kind==='stored').length,1);assert.match(h.controller.render('developer','chain'),new RegExp(koFixtures.an_explicit_local_baseline_save_happens_once.pattern));
  const before=JSON.stringify(h.data),writes=h.writes.length;
  h.locale.setLanguage('en');assert.match(h.controller.render('developer','chain'),/Saved the chain as the baseline before changes/);
  h.locale.setLanguage('ko');assert.equal(JSON.stringify(h.data),before);assert.equal(h.writes.length,writes);
  h.value.models.updatedAt=new Date(Date.now()-61000).toISOString();h.click({'data-role-pin':''});
  assert.match(h.controller.render('developer','chain'),new RegExp(koFixtures.an_explicit_local_baseline_save_happens_once.pattern_2));
  h.locale.setLanguage('en');assert.match(h.controller.render('developer','chain'),/Retrieve the latest chain/);assert.equal(h.writes.filter(row=>row.kind==='stored').length,1);
  assert.deepEqual(h.network,[]);
});

test('step clicks only navigate or focus; missing-target guidance follows the current language',()=>{
  const h=harness(),before=JSON.stringify(h.value);
  h.click({'data-role-step':'adapter'},{roleStep:'adapter',mode:'developer',stepRoute:'models'});
  assert.match(h.controller.render('developer','models'),new RegExp(koFixtures.step_clicks_only_navigate_or_focus_missing.pattern));
  const writes=h.writes.length;h.locale.setLanguage('en');assert.match(h.controller.render('developer','models'),/Select a model in the model list or a block first/);assert.equal(h.writes.length,writes);
  h.available(['.model-extensions']);h.click({'data-role-step':'adapter'},{roleStep:'adapter',mode:'developer',stepRoute:'models'});assert.ok(h.focus.some(row=>row[0]==='focus'));
  h.click({'data-role-step':'request'},{roleStep:'request',mode:'developer',stepRoute:'search'});assert.deepEqual(h.flow,['request']);
  assert.equal(JSON.stringify(h.value),before);assert.deepEqual(h.network,[]);assert.equal(h.writes.some(row=>row.kind==='stored'),false);
  h.controller.destroy();assert.equal(h.events.has('click'),false);
});

test('observed analysis stages keep the same active step across languages and do not save a selection',()=>{
  const h=harness();
  for(const [stage,id] of Object.entries({input:'input',request:'ask',confirm:'confirmTask',plan:'confirmPlan',execute:'runAnalysis'})){
    const before=JSON.stringify(h.data);
    for(const locale of ['ko','en']){h.locale.setLanguage(locale);assert.equal(h.api.observedStep({current_stage:stage}),id) ;}
    assert.equal(JSON.stringify(h.data),before);
  }
  assert.deepEqual(h.writes,[]);assert.deepEqual(h.network,[]);
});
