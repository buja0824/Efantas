'use strict';
const koFixtures = require('./fixtures/ko/guidance_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const calls=[],document={documentElement:{lang:'ko'},querySelectorAll:()=>[],dispatchEvent(){}},context=vm.createContext({document,Intl,console,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},fetch(...args){calls.push(args);throw Error('Presentation cannot make network requests.');}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workbench.js','workflow-guide.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  return {context,calls,locale:context.EfantasLocale,workbench:context.EfantasWorkbench,guide:context.EfantasWorkflowGuide};
}
const visible=html=>html.replace(/<[^>]*>/g,'');
const readyPhoto={connection:'ready',supported:true,can_write:true,runs:[]};
const setup={status:'ready',items:[{id:'runtime',required:true,state:'ready'},{id:'detector',required:true,state:'ready'}]};
const review=()=>({connected:true,enabled:true,state:{phase:'review',plan:{preview:{}}},accepted:true});
const homeCases=[{}, {photo:readyPhoto,preparation:setup}, {photo:{...readyPhoto,pending_command:{command_id:'cmd-test'}}}, {photo:{...readyPhoto,pending_session_command:{command_id:'capture-cmd'}}}, {photo:{...readyPhoto,run:{run_id:'run-test',state:'running'}}}, {photo:readyPhoto,preparation:{...setup,items:[...setup.items,{id:'ocr',required:true,state:'missing'}]}}, {photo:{...readyPhoto,can_write:false}}, {photo:{...readyPhoto,supported:false}}, {photo:{...readyPhoto,plan:{plan_id:'plan-test'},plan_confirmed:false}}, {photo:{...readyPhoto,task:{task_id:'task-test'},task_confirmed:false}}, {photo:{...readyPhoto,input:{input_id:'input-test',kind:'image'}}}];
test('home, activity, and catalog show KO/EN guidance for all four roles without changing records or navigation',()=>{
  const h=harness(),before=JSON.stringify(homeCases);
  for(const mode of ['beginner','general','developer','researcher'])for(const options of homeCases){
    h.locale.setLanguage('ko');const ko=h.workbench.renderHome({...options,mode}),next=h.workbench.nextAction(options);
    assert.match(visible(ko),new RegExp(koFixtures.home_activity_and_catalog_show_ko_en.pattern));
    h.locale.setLanguage('en');const en=h.workbench.renderHome({...options,mode});
    assert.match(visible(en),/What to do next/);assert.doesNotMatch(en,new RegExp(koFixtures.home_activity_and_catalog_show_ko_en.pattern_2));
    assert.deepEqual([...en.matchAll(/href="([^"]+)"/g)].map(row=>row[1]),[...ko.matchAll(/href="([^"]+)"/g)].map(row=>row[1]));
    assert.equal(h.workbench.nextAction(options).route,next.route);
    assert.doesNotMatch(en,/data-photo-action|data-first-setup|<form|fetch\(/);
    assert.doesNotMatch(h.workbench.renderCatalog('',mode),new RegExp(koFixtures.home_activity_and_catalog_show_ko_en.pattern_2));
  }
  for(const state of ['starting','active','stalled','stopped','failed']){
    const options={photo:{...readyPhoto,session:{session_id:'capture-test',state}},legacy:{connected:true,task:{status:'deploying',runId:'device-test'}}};
    assert.doesNotMatch(h.workbench.renderActivity(options),new RegExp(koFixtures.home_activity_and_catalog_show_ko_en.pattern_2));
  }
  assert.equal(JSON.stringify(homeCases),before);assert.deepEqual(h.calls,[]);
});

test('home and activity preserve escaped input identifiers and do not echo private request text',()=>{
  const h=harness();h.locale.setLanguage('en');
  const options={photo:{...readyPhoto,run:{run_id:koFixtures.home_and_activity_preserve_escaped_input_identifiers.run_id,state:'running'},session:{session_id:koFixtures.home_and_activity_preserve_escaped_input_identifiers.session_id,state:'stalled'}},legacy:{connected:true,task:{status:'running',runId:koFixtures.home_and_activity_preserve_escaped_input_identifiers.run_id_2,request:koFixtures.home_and_activity_preserve_escaped_input_identifiers.request}}};
  const before=JSON.stringify(options),html=h.workbench.renderActivity(options);
  assert.match(html,new RegExp(koFixtures.home_and_activity_preserve_escaped_input_identifiers.pattern));assert.match(html,new RegExp(koFixtures.home_and_activity_preserve_escaped_input_identifiers.pattern_2));assert.match(html,new RegExp(koFixtures.home_and_activity_preserve_escaped_input_identifiers.pattern_3));
  assert.doesNotMatch(html,new RegExp(koFixtures.home_and_activity_preserve_escaped_input_identifiers.pattern_4));assert.equal(JSON.stringify(options),before);
  const offline=h.workbench.renderActivity({photo:{...options.photo,connection:'unavailable'}});
  assert.match(offline,/last retrieved state, not the current state/);assert.deepEqual(h.calls,[]);
});

test('unknown reported state labels cannot use prototype properties as translated text',()=>{
  const h=harness();h.locale.setLanguage('en');
  const html=h.workbench.renderActivity({photo:{...readyPhoto,session:{session_id:'capture-test',state:'constructor'}},legacy:{connected:true,task:{status:'__proto__'}}});
  assert.match(html,/Capture status unavailable/);assert.match(html,/Status unavailable/);assert.doesNotMatch(html,/function Object|\[object Object\]/);assert.deepEqual(h.calls,[]);
});

test('workbench preparation counts and English search retain the original catalog',()=>{
  const h=harness(),before=JSON.stringify(h.workbench.catalog());h.locale.setLanguage('en');
  assert.equal(h.workbench.preparationSummary({...setup,items:[...setup.items,{id:'ocr',required:true,state:'missing'}]}).title,'Required items 2/3');
  for(const [query,route] of [['model','task-models'],['camera','photo-tasks'],['MCP','task-documents'],[koFixtures.workbench_preparation_counts_and_english_search_retain.text,'task-models']])assert.ok(h.workbench.searchFeatures(query).some(row=>row.route===route),query);
  for(const value of [{status:'loading'},{status:'unsupported'},{status:'ready',items:[]},{}])assert.doesNotMatch(JSON.stringify(h.workbench.preparationSummary(value)),new RegExp(koFixtures.workbench_preparation_counts_and_english_search_retain.pattern));
  assert.equal(JSON.stringify(h.workbench.catalog()),before);assert.deepEqual(h.calls,[]);
});

const guideCases=[{connected:false,enabled:true,state:{}},{...review(),state:{active:true,phase:'working'}},{...review(),state:{command_pending:{command_id:'cmd'}}},{...review(),sourceBusy:true},{...review(),sourceInvalid:true},{...review(),state:{phase:'question',question:{source_required:true}}},{...review(),state:{phase:'question',question:{}}},{...review(),state:{llm_connection_error:true}},{...review(),state:{phase:'interrupted'}},{...review(),requestDirty:true},{...review(),accepted:false},{...review(),graphDirty:true},review(),{...review(),state:{phase:'running'}},{...review(),task:{status:'deploying'}},{...review(),state:{}},{...review(),requestEmpty:true}];
test('translated prerequisite guidance preserves first missing step, guards, selectors, and state',()=>{
  const h=harness(),before=JSON.stringify(guideCases);
  for(const value of guideCases){
    h.locale.setLanguage('ko');const ko=h.guide.assess(value),blockedKo=h.guide.blocked(value);
    h.locale.setLanguage('en');const en=h.guide.assess(value),blockedEn=h.guide.blocked(value);
    for(const key of ['id','kind','step','route'])assert.equal(en[key],ko[key],key);
    if(blockedKo){assert.ok(blockedEn);for(const key of ['id','selector','route'])assert.equal(blockedEn[key],blockedKo[key],key);assert.doesNotMatch(blockedEn.message,new RegExp(koFixtures.translated_prerequisite_guidance_preserves_first_missing_step.pattern));}else assert.equal(blockedEn,null);
    assert.doesNotMatch(visible(h.guide.panel(en)),new RegExp(koFixtures.translated_prerequisite_guidance_preserves_first_missing_step.pattern));assert.match(h.guide.panel(en),/data-guide-go=/);
  }
  assert.equal(JSON.stringify(guideCases),before);assert.deepEqual(h.calls,[]);
});

test('server titles, error details, source reasons, and notices remain original and safely escaped',()=>{
  const h=harness();h.locale.setLanguage('en');
  const value={...review(),state:{phase:'working',title:koFixtures.server_titles_error_details_source_reasons_and.title,message:koFixtures.server_titles_error_details_source_reasons_and.message},sourceReason:koFixtures.server_titles_error_details_source_reasons_and.source_reason};
  const before=JSON.stringify(value),g=h.guide.assess(value),html=h.guide.panel(g,koFixtures.server_titles_error_details_source_reasons_and.panel_text);
  assert.equal(g.title,value.state.title);assert.equal(g.detail,value.state.message);assert.match(html,new RegExp(koFixtures.server_titles_error_details_source_reasons_and.pattern));assert.match(html,new RegExp(koFixtures.server_titles_error_details_source_reasons_and.pattern_2));assert.match(html,new RegExp(koFixtures.server_titles_error_details_source_reasons_and.pattern_3));assert.doesNotMatch(html,/<script|<b>/);
  value.state={phase:'review',plan:{preview:{}}};value.sourceInvalid=true;
  const blocked=h.guide.blocked(value);assert.match(blocked.message,new RegExp(koFixtures.server_titles_error_details_source_reasons_and.pattern_4));assert.match(h.guide.panel({...g,detail:blocked.message}),new RegExp(koFixtures.server_titles_error_details_source_reasons_and.pattern_5));
  value.state={phase:'working',title:koFixtures.server_titles_error_details_source_reasons_and.title,message:koFixtures.server_titles_error_details_source_reasons_and.message};delete value.sourceInvalid;
  assert.equal(JSON.stringify(value),before);assert.deepEqual(h.calls,[]);
});
