'use strict';
const koFixtures = require('./fixtures/ko/photo_literal_access.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test'),assert=require('node:assert/strict');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const esc=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

test('busy native settings show a pending reason instead of a false connection failure',()=>{
  const old={platform:globalThis.EfantasPlatform,extensions:globalThis.EfantasTaskExtensions};
  try{
    globalThis.EfantasPlatform={taskExtensions:{openFaceBlurSettings(){throw Error('must stay blocked');}}};
    globalThis.EfantasTaskExtensions={snapshot:()=>({state:{busy:true,can_open_face_blur:false,identity:{face_blur:{}}}})};
    for(const html of [ui.renderFaceBlur({blur:'all',rule:'app_general'}),ui.renderFaceBlurNote({note:'Synthetic note',applied:true}),ui.renderError({code:'face_safe_unavailable',message:'Synthetic refusal'})]){
      assert.match(html,new RegExp(koFixtures.busy_native_settings_show_a_pending_reason.pattern));
      assert.doesNotMatch(html,new RegExp(koFixtures.busy_native_settings_show_a_pending_reason.pattern_2));
      assert.match(html,/data-photo-action="face-blur-settings"[^>]* disabled/);
    }
    const controller=ui.create({});controller.action('face-blur-settings');controller.destroy();
  }finally{globalThis.EfantasPlatform=old.platform;globalThis.EfantasTaskExtensions=old.extensions;}
});

test('request, role names and condition literals remain protected exact data throughout task review',()=>{
  const concept='  A–B — C\n<model>  ',value=' A—B–C\n  <script> &  ',request='Find — A–B\n  <img src=x>  ';
  const task={task_id:'task',request,roles:[{role_id:'target',concept}],conditions:[{condition_id:'text',role_id:'target',kind:'text',operator:'contains',value}],output:{kind:'matches',role_id:'target'}};
  const before=structuredClone(task),html=ui.renderTask(task,null,'researcher');
  assert.match(html,new RegExp('<p class="pt-request" data-preserve-text>'+esc(request).replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'</p>'));
  assert.ok(html.includes('<strong data-preserve-text>'+esc(concept)+'</strong>'));
  assert.ok(html.includes('<dd data-preserve-text>'+esc(concept)+'</dd>'));
  assert.ok(html.includes('<span data-preserve-text data-task-condition-value>'+esc(value)+'</span>'));
  assert.doesNotMatch(html,/<model>|<script>|<img|A: B|A · B/);
  assert.deepEqual(task,before);
});

test('raw task and plan JSON declare exact-text preservation rather than prose formatting',()=>{
  const task={task_id:'task',request:'Find A—B\n  <img src=x>',roles:[],conditions:[],output:{kind:'matches'}};
  const plan={plan_id:'plan',plan_revision:1,nodes:[{node_id:'n1',block:'detect',params:{label:'A—B',path:'/fixture/a—b.onnx'}}],edges:[],licenses:[]};
  for(const [id,value,html] of [['task-json',task,ui.renderTask(task,null,'researcher')],['plan-json',plan,ui.renderPlan(plan)]]){
    assert.ok(html.includes('<details data-photo-disclosure="'+id+'" data-preserve-open><summary>'));
    assert.ok(html.includes('<pre data-preserve-text>'+esc(JSON.stringify(value,null,2))+'</pre>'));
  }
});

test('current excluded-reference facts take precedence over localized prose in every case',()=>{
  const plan={plan_id:'plan',plan_revision:2},quality={scope:koFixtures.current_excluded_reference_facts_take_precedence_over.scope};
  const facts={plan_id:'plan',plan_revision:2,excluded_references:3,excluded_by:'collect_enabled'};
  const html=ui.renderCollectedExclusion(quality,plan,{plan_facts:facts});
  assert.match(html,new RegExp(koFixtures.current_excluded_reference_facts_take_precedence_over.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.current_excluded_reference_facts_take_precedence_over.pattern_2));
  assert.match(html,new RegExp(koFixtures.current_excluded_reference_facts_take_precedence_over.pattern_3));
  for(const plan_facts of [null,{...facts,excluded_references:0},{...facts,plan_revision:1},{...facts,excluded_references:'3'}]){
    assert.equal(ui.renderCollectedExclusion(quality,plan,{plan_facts}), '');
  }
  const old=ui.renderCollectedExclusion(quality,plan,{});
  assert.match(old,new RegExp(koFixtures.current_excluded_reference_facts_take_precedence_over.pattern_4));assert.match(old,new RegExp(koFixtures.current_excluded_reference_facts_take_precedence_over.pattern_5));
});

test('hints return only after the native same-task fingerprint is freshly restored',()=>{
  const sha='a'.repeat(64),task={task_id:'task',request:'Find 7',roles:[{role_id:'plate',concept:'plate'}],conditions:[{condition_id:'c',role_id:'plate',kind:'text',operator:'contains',value:'7'}],match:{semantics:'strict',expr:{op:'condition',condition_id:'c'}}};
  const interpretation={unexpressed:['7'],unexpressed_hints:[{kind:'maybe_in_text_condition',condition_id:'c',role_id:'plate',concept:'plate',operator:'contains',value:'7',task_sha256:sha}]};
  const snapshot=task_sha256=>({connection:'ready',supported:true,can_write:true,busy:false,input:{input_id:'image',kind:'image'},task,task_sha256,interpretation});
  const controller=ui.create({});controller.accept(snapshot(sha));assert.match(controller.render('researcher','all'),/data-unexpressed-hint/);
  controller.accept(snapshot(null));assert.doesNotMatch(controller.render('researcher','all'),/data-unexpressed-hint/);
  controller.accept(snapshot(sha));assert.match(controller.render('researcher','all'),/data-unexpressed-hint/);controller.destroy();
});
