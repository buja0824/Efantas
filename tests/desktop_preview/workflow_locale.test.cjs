'use strict';
const koFixtures = require('./fixtures/ko/workflow_locale.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
  const effects=[];
  const context=vm.createContext({Intl,URL,console,fetch(){effects.push('fetch');throw Error('Unexpected network');}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workspace.js','config-changes.js','configuration.js','workbench.js','workflow-guide.js','workflow.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
  return {root:context,flow:context.EfantasWorkflow,locale:context.EfantasLocale,effects};
}
const visible=html=>html.replace(/<[^>]*>/g,'');
const links=html=>[...html.matchAll(/(?:href|data-work-section|data-guide-go)="([^"]*)"/g)].map(x=>x[0]);
test('all observed analysis states switch copy without changing the shortcut or input',()=>{
  const h=harness();
  const variants=[
    {phase:'input'}, {phase:'request',input:{kind:'image'}}, {phase:'clarification'}, {phase:'confirm'}, {phase:'planning'}, {phase:'plan'},
    {phase:'running',input:{kind:'video'}}, {phase:'result',input:{kind:'video'}},
    {run:{state:'succeeded',run_id:'run:0'}}, {run:{state:'failed',run_id:'run:1'}}, {run:{state:'constructor',run_id:'run:2'}},
    {readiness:{state:'needs_setup'}}, {readiness:{state:'unsupported'}}, {pending_command:{command_id:'cmd:1'}},
    {supported:false}, {session:{state:'active'}}, {session:{state:'stalled'}}, {quick_answer:{state:'running'}}
  ];
  for(const variant of variants){
    const input={photo:{connection:'ready',...variant}},before=JSON.stringify(input);
    h.locale.setLanguage('ko');const ko=h.flow.progress(input,'photo-tasks');
    h.locale.setLanguage('en');const en=h.flow.progress(input,'photo-tasks');
    assert.ok(new RegExp(koFixtures.all_observed_analysis_states_switch_copy_without.pattern).test(visible(ko)),JSON.stringify(variant));
    assert.ok(!new RegExp(koFixtures.all_observed_analysis_states_switch_copy_without.pattern).test(visible(en)),JSON.stringify(variant));
    assert.ok(!en.includes('function Object')&&!en.includes('[object Object]'));
    assert.deepEqual(links(en),links(ko));assert.equal(JSON.stringify(input),before);
  }
  assert.deepEqual(h.effects,[]);
});
test('context panels translate app instructions and keep each original destination',()=>{
  const h=harness(),input={state:{connected:true},photo:{connection:'ready'}};
  for(const route of ['preparation','connections','settings','monitor','task-documents','experiments','tools']){
    h.locale.setLanguage('ko');const ko=h.flow.progress(input,route);
    h.locale.setLanguage('en');const en=h.flow.progress(input,route);
    assert.ok(!new RegExp(koFixtures.context_panels_translate_app_instructions_and_keep.pattern).test(visible(en)),route);assert.deepEqual(links(en),links(ko));
    assert.ok(en.includes('Observed status'));assert.ok(!en.includes('<input'));
  }
  assert.deepEqual(h.effects,[]);
});
test('server text is never content-matched for translation and is safely escaped',()=>{
  const h=harness();h.locale.setLanguage('en');
  const original=koFixtures.server_text_is_never_content_matched_for.original;
  const input={state:{connected:true,task:{status:'deploying',stage:original}}};
  const before=JSON.stringify(input),html=h.flow.home(input);
  assert.ok(html.includes(original));assert.ok(html.includes('Preparing the search'));assert.equal(JSON.stringify(input),before);
  const details=koFixtures.server_text_is_never_content_matched_for.details;
  const photo={connection:'ready',error:{message:details},events:[{state:'unknown-state',info:{detail:details}}]};
  const rendered=h.flow.progress({photo},'photo-tasks');
  assert.ok(rendered.includes(koFixtures.server_text_is_never_content_matched_for.includes_text));assert.ok(!rendered.includes(koFixtures.server_text_is_never_content_matched_for.includes_text_2));
  assert.equal(photo.error.message,details);assert.equal(photo.events[0].info.detail,details);assert.deepEqual(h.effects,[]);
});
test('the required badge changes its visible language while its internal kind stays unchanged',()=>{
  const h=harness(),guide=h.root.EfantasWorkflowGuide;
  for(const language of ['ko','en','ko','en']){
    h.locale.setLanguage(language);h.root.EfantasDesktop={flow:{snapshot:()=>({phase:'review'}),guidance:()=>guide.assess({connected:false})}};
    const html=h.flow.progress({state:{connected:false}},'progress');
    assert.ok(html.includes('data-kind="required"'));
    assert.ok(html.includes(language==='en'?'>Required</span>':koFixtures.the_required_badge_changes_its_visible_language.text));
    assert.ok(html.includes('data-guide-go="connection"'));
  }
  assert.deepEqual(h.effects,[]);
});
test('legacy capabilities and counts are localized without granting a capability',()=>{
  const h=harness();h.locale.setLanguage('en');
  assert.equal(h.flow.connectionLabel({search:true,stop:true}), 'Can run analysis');
  assert.equal(h.flow.connectionLabel({stop:true,registration:true}), '2 request features enabled');
  assert.equal(h.flow.connectionLabel({stop:true}), 'Stop search enabled');
  assert.equal(h.flow.connectionLabel({}), 'Read only');
  const html=h.flow.home({state:{connected:true},flags:{stop:true}});
  assert.ok(!new RegExp(koFixtures.legacy_capabilities_and_counts_are_localized_without.pattern).test(visible(html)));assert.ok(html.includes('View only'));assert.ok(!html.includes('<input'));
  assert.deepEqual(h.effects,[]);
});
