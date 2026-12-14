/* Locale changes alter app-owned copy, never task data or execution approval. */
'use strict';
const koFixtures = require('./fixtures/ko/photo_locale.test.json');
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);

function harness(extra={}) {
  const listeners=new Map(),calls=[];
  let paints=0;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],getElementById:()=>null,
    addEventListener(name,fn){if(!listeners.has(name))listeners.set(name,new Set());listeners.get(name).add(fn);},
    removeEventListener(name,fn){listeners.get(name)?.delete(fn);},
    dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
  const context=vm.createContext({Intl,URL,document,console,
    Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const bridge={};
  for(const name of ['startRun','confirmPlan','confirmTask','submitText','refresh','watch','cancelRun','resetDraft'])bridge[name]=(...args)=>calls.push([name,...args]);
  const ui=context.EfantasPhotoTasks,locale=context.EfantasLocale;
  const controller=ui.create(bridge,()=>paints++);
  controller.accept({connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:'fixture-server',input:data('inputs.register_path').input,...extra});
  return {ui,locale,controller,calls,paints:()=>paints,listeners};
}

test('English input and request controls replace static copy without translating the user draft',()=>{
  const h=harness();h.controller.setDraft('requestText',koFixtures.english_input_and_request_controls_replace_static.set_draft_text);
  h.locale.setLanguage('en');
  const html=h.controller.render('beginner');
  for(const text of ['Start analysis','Choose input','Write request','Review request','Review plan','What to find','Interpret request','Use a form without an LLM'])assert.ok(html.includes(text),text);
  assert.ok(html.includes(koFixtures.english_input_and_request_controls_replace_static.includes_text));
  assert.ok(!html.includes('tr(&quot;'));
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('in-place language switches preserve request input IDs options and explicit consent',()=>{
  const h=harness({...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true});
  h.controller.setDraft('confirmed',true);h.controller.setDraft('plateText',koFixtures.in_place_language_switches_preserve_request_input.set_draft_text);
  const before=JSON.stringify(h.controller.snapshot()),paints=h.paints();
  for(const language of ['en','ko','en']){
    h.locale.setLanguage(language);
    const html=h.controller.render('researcher');
    assert.ok(html.includes(language==='en'?'Review plan':koFixtures.in_place_language_switches_preserve_request_input.text));
    assert.ok(html.includes(language==='en'?'I checked the target':koFixtures.in_place_language_switches_preserve_request_input.text_2));
    assert.equal(JSON.stringify(h.controller.snapshot()),before);
    assert.deepEqual(h.calls,[]);
  }
  assert.equal(h.paints(),paints+3);h.controller.destroy();
});

test('localized missing-input guidance names the prerequisite and never sends an interpretation',()=>{
  const h=harness({input:null});h.locale.setLanguage('en');h.controller.setDraft('requestText','Find a car');
  const info=h.ui.photoActionBlock(h.controller.snapshot().state,h.controller.snapshot().draft,'submit-text');
  assert.match(info.message,/Choose a photo, video, or live input/);
  const html=h.controller.render('general');
  assert.match(html,/Complete Choose input to open this step/);
  assert.match(html,/pt-stage-placeholder/);
  h.controller.action('submit-text');assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('English plan labels keep IDs thresholds server reasons and license evidence unchanged',()=>{
  const h=harness();h.locale.setLanguage('en');
  const plan=data('plans.ready').plan;
  plan.licenses=[{card_id:'hf:fixture/model',license:'apache-2.0',commercial_use:'allowed',obligations:[koFixtures.english_plan_labels_keep_ids_thresholds_server.obligations_text],evidence:[{url:'https://example.org/license',description:koFixtures.english_plan_labels_keep_ids_thresholds_server.description}]}];
  const original=JSON.stringify(plan);
  const html=h.ui.renderPlan(plan,{state:'ready',reasons:[{code:'fixture-code',message:koFixtures.english_plan_labels_keep_ids_thresholds_server.message}]},null);
  for(const text of ['Plan ID','Plan version to review','Read image','Detection threshold',koFixtures.english_plan_labels_keep_ids_thresholds_server.text,koFixtures.english_plan_labels_keep_ids_thresholds_server.text_2,koFixtures.english_plan_labels_keep_ids_thresholds_server.text_3,'hf:fixture/model','apache-2.0'])assert.ok(html.includes(text),text);
  assert.equal(JSON.stringify(plan),original);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('result summary stays in server language while result and stop controls follow app language',()=>{
  const run=data('runs.succeeded').run;run.result.summary=koFixtures.result_summary_stays_in_server_language_while.summary;
  const h=harness({run});h.locale.setLanguage('en');
  for(const [view,expected] of [['activity',['Activity','Current run','Stop analysis']],['results',['Analysis results','Complete results',koFixtures.result_summary_stays_in_server_language_while.text]]]){
    const html=h.controller.render('developer',view);
    for(const text of expected)assert.ok(html.includes(text),text);
  }
  assert.equal(h.controller.snapshot().state.run.result.summary,koFixtures.result_summary_stays_in_server_language_while.expected);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('unsupported future languages leave state unchanged and destroyed controllers stop repainting',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const future of ['ja','zh-Hans','zh-CN'])assert.equal(h.locale.setLanguage(future),false);
  assert.equal(h.locale.language(),'en');
  h.controller.destroy();const paints=h.paints();h.locale.setLanguage('ko');
  assert.equal(h.paints(),paints);assert.deepEqual(h.calls,[]);
});

test('localized error guidance preserves full server messages codes details and never retries',()=>{
  const message='English server message: '+ 'x'.repeat(470) +' <unsafe>{placeholder}',details={note:koFixtures.localized_error_guidance_preserves_full_server_messages.note,quote_id:'fixture-quote'};
  const error={code:'llm_failed',message,details},h=harness({error});
  const original=JSON.stringify(h.controller.snapshot());
  h.locale.setLanguage('en');
  const html=h.ui.renderError(error,'beginner');
  for(const text of ['Check this before continuing','Could not connect to the LLM','Show error code','Error details','Retry interpretation','llm_failed',koFixtures.localized_error_guidance_preserves_full_server_messages.text,'&lt;unsafe&gt;{placeholder}'])assert.ok(html.includes(text),text);
  assert.ok(html.includes('x'.repeat(470)));
  assert.equal(JSON.stringify(h.controller.snapshot()),original);
  assert.deepEqual(h.calls,[]);
  h.locale.setLanguage('ko');assert.match(h.ui.renderError(error,'general'),new RegExp(koFixtures.localized_error_guidance_preserves_full_server_messages.pattern));
  assert.equal(JSON.stringify(error),JSON.stringify({code:'llm_failed',message,details}));
  assert.deepEqual(h.calls,[]);h.controller.destroy();
});
