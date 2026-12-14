'use strict';
const koFixtures = require('./fixtures/ko/unexpressed_hints.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const ui=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const sha='a'.repeat(64);
function fixture(){
  const task={task_id:'task',request:koFixtures.shared.request,roles:[{role_id:'plate',concept:koFixtures.shared.concept}],conditions:[{condition_id:'p',role_id:'plate',kind:'text',operator:'contains',value:'7'}],match:{semantics:'strict',expr:{op:'condition',condition_id:'p'}}};
  const interpretation={unexpressed:[koFixtures.shared.unexpressed_text],unexpressed_hints:[{kind:'maybe_in_text_condition',condition_id:'p',role_id:'plate',concept:koFixtures.shared.concept,operator:'contains',value:'7',task_sha256:sha}],warnings:[{code:'request_part_not_expressed',message:koFixtures.shared.message,path:'request'}]};
  return {task,interpretation};
}
const snapshot=extra=>({connection:'ready',supported:true,can_write:true,busy:false,input:{input_id:'image',kind:'image'},...extra});

test('validated hint compares the original request with the exact target, operator and literal value without hiding warnings',()=>{
  const {task,interpretation}=fixture(),before=structuredClone({task,interpretation});
  const html=ui.renderTask(task,interpretation,'beginner',sha);
  assert.match(html,/data-unexpressed-hint="p"/);
  assert.match(html,new RegExp(koFixtures.validated_hint_compares_the_original_request_with.pattern));
  assert.match(html,new RegExp(koFixtures.validated_hint_compares_the_original_request_with.pattern_2));assert.match(html,new RegExp(koFixtures.validated_hint_compares_the_original_request_with.pattern_3));assert.match(html,/contains/);assert.match(html,/&quot;7&quot;/);
  assert.match(html,/request_part_not_expressed/);assert.match(html,new RegExp(koFixtures.validated_hint_compares_the_original_request_with.pattern_4));
  assert.match(html,new RegExp(koFixtures.validated_hint_compares_the_original_request_with.pattern_5));assert.match(html,new RegExp(koFixtures.validated_hint_compares_the_original_request_with.pattern_6));
  assert.deepEqual({task,interpretation},before);
  assert.doesNotMatch(ui.renderTask(task,interpretation),/data-unexpressed-hint/,'No authoritative fingerprint means no hint.');
});

test('every unknown, stale or mismatched binding falls back to the original warnings',()=>{
  const mutations=[
    f=>f.interpretation.unexpressed_hints[0].kind='future_kind',
    f=>f.interpretation.unexpressed_hints[0].task_sha256='b'.repeat(64),
    f=>f.interpretation.unexpressed_hints[0].condition_id='other',
    f=>f.interpretation.unexpressed_hints[0].role_id='other',
    f=>f.interpretation.unexpressed_hints[0].concept='plate',
    f=>f.interpretation.unexpressed_hints[0].operator='equals',
    f=>f.interpretation.unexpressed_hints[0].value='17',
    f=>f.interpretation.unexpressed_hints.push(null),
    f=>f.interpretation.unexpressed_hints=[],
    f=>f.interpretation.unexpressed_hints[0]=null,
    f=>f.task.conditions[0].kind='attribute',
    f=>f.task.conditions[0].role_id='other',
    f=>f.task.conditions.push(structuredClone(f.task.conditions[0])),
    f=>f.task.roles.push(structuredClone(f.task.roles[0])),
    f=>f.task.match={semantics:'legacy_min_groups',condition_ids:['p'],min_true:1},
    f=>f.task.match.expr={op:'not',arg:{op:'condition',condition_id:'p'}},
    f=>f.task.match.expr={op:'any',args:[{op:'condition',condition_id:'p'}]},
    f=>f.task.match.expr={op:'at_least',k:1,args:[{op:'condition',condition_id:'p'}]},
    f=>f.task.match.expr={op:'all',args:[{op:'any',args:[{op:'condition',condition_id:'p'}]}]},
    f=>f.task.conditions[0].value=' 7 ',
  ];
  for(const [index,mutate]of mutations.entries()){
    const f=fixture();mutate(f);const html=ui.renderTask(f.task,f.interpretation,'researcher',sha);
    assert.doesNotMatch(html,/data-unexpressed-hint/,'invalid case '+index);
    assert.match(html,/request_part_not_expressed/);assert.match(html,new RegExp(koFixtures.every_unknown_stale_or_mismatched_binding_falls.pattern));
  }
  for(const invalidSha of [null,undefined,'','a'.repeat(63),'A'.repeat(64),'b'.repeat(64)]){
    const f=fixture();assert.deepEqual(ui.validatedUnexpressedHints(f.task,f.interpretation,invalidSha),[]);
  }
});

test('all-only positive branches stay eligible beside a negated sibling, and untrusted labels stay literal text',()=>{
  const f=fixture();f.task.match.expr={op:'all',args:[{op:'all',args:[{op:'condition',condition_id:'p'}]},{op:'not',arg:{op:'condition',condition_id:'q'}}]};
  assert.equal(ui.validatedUnexpressedHints(f.task,f.interpretation,sha).length,1);
  f.task.roles[0].concept='<img src=x onerror=alert(1)>';f.interpretation.unexpressed_hints[0].concept=f.task.roles[0].concept;
  f.interpretation.unexpressed[0]=koFixtures.all_only_positive_branches_stay_eligible_beside.text_0;
  const html=ui.renderUnexpressedHints(f.task,f.interpretation,sha);
  assert.match(html,/&lt;img/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<img|<script/);
});

test('null hint positions do not shift a later exact equals condition',()=>{
  const f=fixture();f.task.conditions[0].operator='equals';f.task.conditions[0].value=' 7 ';
  f.interpretation.unexpressed=[koFixtures.null_hint_positions_do_not_shift_a.text,koFixtures.null_hint_positions_do_not_shift_a.text_2];
  f.interpretation.unexpressed_hints=[null,{...f.interpretation.unexpressed_hints[0],operator:'equals',value:' 7 '}];
  const hints=ui.validatedUnexpressedHints(f.task,f.interpretation,sha);
  assert.equal(hints.length,1);assert.equal(hints[0].part,koFixtures.null_hint_positions_do_not_shift_a.expected);
  assert.match(ui.renderUnexpressedHints(f.task,f.interpretation,sha),/&quot; 7 &quot;/);
  assert.equal(hints[0].operator,'equals');
});

test('same-task polling preserves raw warnings but never re-zips old hints onto changed positional text',()=>{
  const f=fixture(),controller=ui.create({});
  controller.accept(snapshot({...f,task_sha256:sha}));
  assert.match(controller.render('api','all'),/data-unexpressed-hint/);
  controller.accept(snapshot({task:f.task,task_sha256:sha}));
  assert.match(controller.render('api','all'),/data-unexpressed-hint/);
  const incoming={...f.interpretation,unexpressed:[koFixtures.same_task_polling_preserves_raw_warnings_but.unexpressed_text,koFixtures.same_task_polling_preserves_raw_warnings_but.unexpressed_text_2],unexpressed_hints:[null,f.interpretation.unexpressed_hints[0]]};
  controller.accept(snapshot({task:f.task,task_sha256:sha,interpretation:incoming}));
  const html=controller.render('api','all');
  assert.doesNotMatch(html,/data-unexpressed-hint/);assert.match(html,new RegExp(koFixtures.same_task_polling_preserves_raw_warnings_but.pattern));assert.match(html,new RegExp(koFixtures.same_task_polling_preserves_raw_warnings_but.pattern_2));assert.match(html,/request_part_not_expressed/);
  controller.destroy();
});

test('missing or changed native task fingerprint cannot reuse a previous hint',()=>{
  for(const nextSha of [undefined,'b'.repeat(64)]){
    const f=fixture(),controller=ui.create({});
    controller.accept(snapshot({...f,task_sha256:sha}));controller.setDraft('confirmed',true);
    controller.accept(snapshot({task:f.task,task_sha256:nextSha}));
    assert.doesNotMatch(controller.render('api','all'),/data-unexpressed-hint/);
    assert.match(controller.render('api','all'),/request_part_not_expressed/);
    controller.destroy();
  }
});

test('hint target, literal value and original request preserve dashes, whitespace and HTML-looking data without copy rewrites',()=>{
  const f=fixture(),original=koFixtures.hint_target_literal_value_and_original_request.original,concept=koFixtures.hint_target_literal_value_and_original_request.concept,value=' A—B–C <script> & ';
  f.task.roles[0].concept=concept;f.task.conditions[0].value=value;
  Object.assign(f.interpretation.unexpressed_hints[0],{concept,value});f.interpretation.unexpressed[0]=original;
  const before=structuredClone(f),html=ui.renderUnexpressedHints(f.task,f.interpretation,sha);
  assert.match(html,new RegExp(koFixtures.hint_target_literal_value_and_original_request.pattern));
  assert.match(html,new RegExp(koFixtures.hint_target_literal_value_and_original_request.pattern_2));
  assert.match(html,/<dd data-preserve-text>&quot; A—B–C &lt;script&gt; &amp; &quot;<\/dd>/);
  assert.doesNotMatch(html,/<img|<script|<b>|A: B|A · B/);assert.deepEqual(f,before);
});
