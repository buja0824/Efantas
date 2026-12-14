'use strict';
const koFixtures = require('./fixtures/ko/task_documents.test.json');
require('./fixtures/locale_harness.cjs').install();
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ui = require('../../deploy/ops_web/static/desktop/task-documents.js');
const fixtures = path.join(__dirname, '../../contracts/v0/examples');
const read = name => JSON.parse(fs.readFileSync(path.join(fixtures,name),'utf8'));
const catalog = read('index.json').fixtures.map(f=>({id:f.path,kind:f.schema,title:f.purpose}));
const source = name => ({kind:'example',label:name,synthetic:true});
const html = name => ui.renderDoc(read(name),source(name),{schema:read(name).spec_version,structural_only:true});
const packet = name => JSON.stringify({ok:true,kind:name.split('.')[1],document:read(name),source:source(name),validation:{schema:read(name).spec_version,structural_only:true}});

function harness() {
  const callbacks={examples:[],openExample:[],inspect:[]};
  const bridge={};
  for(const method of Object.keys(callbacks))bridge[method]=(...args)=>callbacks[method].push(args);
  let changed=0;
  const controller=ui.create(bridge,()=>changed++);
  const oldDocument=global.document;
  const container={addEventListener(){},querySelector(){return null;}};
  global.document={getElementById:()=>container,activeElement:null};
  return {controller,callbacks,get changed(){return changed;},start(){controller.afterRender();},catalog(){callbacks.examples.shift()[0](JSON.stringify({ok:true,examples:catalog}));},restore(){global.document=oldDocument;controller.destroy();}};
}

test('all published fixtures render as synthetic contract documents',()=>{
  assert.equal(catalog.length,21);
  for(const entry of catalog){
    const result=html(entry.id);
    assert.match(result,new RegExp(koFixtures.all_published_fixtures_render_as_synthetic_contract.pattern));
    assert.match(result,new RegExp(koFixtures.all_published_fixtures_render_as_synthetic_contract.pattern_2));
    assert.match(result,new RegExp(koFixtures.all_published_fixtures_render_as_synthetic_contract.pattern_3));
    assert.match(result,new RegExp(read(entry.id).spec_version.replace('.','\\.')));
    assert.doesNotMatch(result,/<img\b|<iframe\b|href=|\bfetch\(/);
  }
});

test('request roles retain parent/output differences and strict versus legacy semantics',()=>{
  const plate=html('plate.task.json');
  assert.match(plate,new RegExp(koFixtures.request_roles_retain_parent_output_differences_and.pattern));
  assert.match(plate,new RegExp(koFixtures.request_roles_retain_parent_output_differences_and.pattern_2));
  assert.match(plate,new RegExp(koFixtures.request_roles_retain_parent_output_differences_and.pattern_3));
  assert.match(html('outfit.task.json'),new RegExp(koFixtures.request_roles_retain_parent_output_differences_and.pattern_4));
  assert.match(html('outfit.task.json'),new RegExp(koFixtures.request_roles_retain_parent_output_differences_and.pattern_5));
  assert.match(html('legacy.task.json'),new RegExp(koFixtures.request_roles_retain_parent_output_differences_and.pattern_6));
});

test('plan preserves exact frame paths and separates readiness, quality, and license',()=>{
  const doc=read('people.plan.json'),result=html('people.plan.json');
  assert.equal((result.match(/class="td-card td-node"/g)||[]).length,doc.nodes.length);
  for(const edge of doc.edges)assert.ok(result.includes('<code>'+edge.from.node_id+'.'+edge.from.port+koFixtures.plan_preserves_exact_frame_paths_and_separates.text+edge.to.node_id+'.'+edge.to.port+'</code>'));
  assert.match(result,new RegExp(koFixtures.plan_preserves_exact_frame_paths_and_separates.pattern));
  assert.match(result,new RegExp(koFixtures.plan_preserves_exact_frame_paths_and_separates.pattern_2));
  assert.match(result,new RegExp(koFixtures.plan_preserves_exact_frame_paths_and_separates.pattern_3));
  assert.match(result,new RegExp(koFixtures.plan_preserves_exact_frame_paths_and_separates.pattern_4));
  assert.match(html('needs_setup.plan.json'),/model_artifact_missing/);
});

test('all run states are distinct and successful zero remains complete zero',()=>{
  const labels=new Set();
  for(const state of Object.keys(ui.states)){
    const doc={...read('people.run.json'),state};
    const result=ui.renderDoc(doc,source('state'),{structural_only:true});
    labels.add(ui.states[state]);assert.ok(result.includes(ui.states[state]));
  }
  assert.equal(labels.size,8);
  const zero=html('people_zero.run.json');
  assert.match(zero,new RegExp(koFixtures.all_run_states_are_distinct_and_successful.pattern));assert.match(zero,/<strong>0<\/strong>/);assert.match(zero,new RegExp(koFixtures.all_run_states_are_distinct_and_successful.pattern_2));
  assert.match(html('cancelling.run.json'),new RegExp(koFixtures.all_run_states_are_distinct_and_successful.pattern_3));
  assert.match(html('cancelled.run.json'),new RegExp(koFixtures.all_run_states_are_distinct_and_successful.pattern_4));
  assert.match(html('interrupted.run.json'),new RegExp(koFixtures.all_run_states_are_distinct_and_successful.pattern_5));
  assert.match(html('failed.run.json'),/input_decode_failed/);
});

test('unknown OCR/attribute states retain reasons and partial results remain partial',()=>{
  for(const name of ['unreadable.data.json','outfit_unknown.data.json']){
    const result=html(name);assert.match(result,new RegExp(koFixtures.unknown_ocr_attribute_states_retain_reasons_and.pattern));
    assert.ok(result.includes(read(name).items[0].reason_code));
    assert.doesNotMatch(result,new RegExp(koFixtures.unknown_ocr_attribute_states_retain_reasons_and.pattern_2));
  }
  assert.match(html('unreadable.data.json'),new RegExp(koFixtures.unknown_ocr_attribute_states_retain_reasons_and.pattern_3));
  const doc=read('people.run.json');doc.state='interrupted';doc.result.complete=false;doc.result.data.items.at(-1).complete=false;
  const result=ui.renderDoc(doc,source('partial'));
  assert.match(result,new RegExp(koFixtures.unknown_ocr_attribute_states_retain_reasons_and.pattern_4));assert.match(result,new RegExp(koFixtures.unknown_ocr_attribute_states_retain_reasons_and.pattern_5));
});

test('pasted source never becomes verified execution and evidence URI is inert text',()=>{
  const doc=read('people.evidence.json');doc.uri='/api/v1/evidence/test';
  const result=ui.renderDoc(doc,{kind:'paste',label:koFixtures.pasted_source_never_becomes_verified_execution_and.label},{structural_only:true});
  assert.match(result,new RegExp(koFixtures.pasted_source_never_becomes_verified_execution_and.pattern));
  assert.match(result,new RegExp(koFixtures.pasted_source_never_becomes_verified_execution_and.pattern_2));
  assert.match(result,/\/api\/v1\/evidence\/test/);
  assert.doesNotMatch(result,/href=|src=/);
});

test('document/source/error values are escaped, including nested conditions and model references',()=>{
  const attack='<img src=x onerror="alert(1)">';
  for(const name of ['people.task.json','people.plan.json','people.run.json','people.data.json','people.evidence.json','source.block.json']){
    let raw=fs.readFileSync(path.join(fixtures,name),'utf8');
    const doc=JSON.parse(raw);doc.injected=attack;
    if(doc.request)doc.request=attack;
    if(doc.nodes)doc.nodes[0].block=attack;
    if(doc.result)doc.result.summary=attack;
    if(doc.items)doc.items[0].label=attack;
    if(doc.uri)doc.uri=attack;
    if(doc.description)doc.description=attack;
    const result=ui.renderDoc(doc,{kind:'paste',label:attack});
    assert.doesNotMatch(result,/<img|<script/);assert.match(result,/&lt;img/);
  }
  assert.match(ui.matchExpr({op:'condition',condition_id:attack}),/&lt;img/);
});

test('condition depth/list display limits keep large documents bounded',()=>{
  let expr={op:'condition',condition_id:'leaf'};
  for(let i=0;i<50;i++)expr={op:'not',arg:expr};
  assert.match(ui.matchExpr(expr),new RegExp(koFixtures.condition_depth_list_display_limits_keep_large.pattern));
  const wide={op:'all',args:Array.from({length:500},(_,i)=>({op:'condition',condition_id:String(i)}))};
  assert.ok((ui.matchExpr(wide).match(/<code>/g)||[]).length<=200);
  const data={...read('people.data.json'),items:Array(600).fill(read('people.data.json').items[0])};
  assert.equal((ui.renderDoc(data,source('bounded')).match(new RegExp(koFixtures.condition_depth_list_display_limits_keep_large.pattern_2, "g"))||[]).length,200);
});

test('controller is lazy, reads catalog once, and initializes the people request example',()=>{
  const h=harness();try{
    h.controller.render('developer');assert.equal(h.callbacks.examples.length,0);
    h.start();h.start();assert.equal(h.callbacks.examples.length,1);h.catalog();
    assert.equal(h.callbacks.openExample.length,1);
    const [id,done]=h.callbacks.openExample.shift();assert.equal(id,'people.task.json');done(packet(id));
    assert.equal(h.controller.snapshot().status,'ready');assert.equal(h.controller.snapshot().selected,id);
    h.controller.render('researcher');assert.equal(h.callbacks.examples.length,0);
  }finally{h.restore();}
});

test('out-of-order native callbacks cannot replace a newer inspected document',()=>{
  const h=harness();try{
    h.start();h.catalog();const old=h.callbacks.openExample.shift()[1];
    h.controller.inspect(JSON.stringify(read('people_zero.run.json')));
    const done=h.callbacks.inspect.shift()[1];done(packet('people_zero.run.json'));
    old(packet('people.task.json'));
    assert.equal(h.controller.snapshot().document.run_id,'run_zero');
    assert.equal(h.controller.snapshot().selected,null);
  }finally{h.restore();}
});

test('late catalog load does not override user inspection',()=>{
  const h=harness();try{
    h.start();h.controller.inspect('request');const done=h.callbacks.inspect.shift()[1];
    done(packet('people.run.json'));h.catalog();assert.equal(h.callbacks.openExample.length,0);
    assert.equal(h.controller.snapshot().document.run_id,'run_people');
  }finally{h.restore();}
});

test('invalid input clears old document, text survives render, and errors are escaped',()=>{
  const h=harness();try{
    h.start();h.catalog();h.callbacks.openExample.shift()[1](packet('people.task.json'));
    h.controller.inspect('{ invalid');assert.equal(h.controller.snapshot().document,null);
    h.callbacks.inspect.shift()[1](JSON.stringify({ok:false,error:{code:'invalid_json',message:'<bad>',details:[{path:'<path>',message:'<why>'}]}}));
    const state=h.controller.snapshot();assert.equal(state.status,'error');assert.equal(state.source,null);assert.equal(state.validation,null);
    const result=h.controller.render();assert.match(result,/&lt;bad&gt;/);assert.match(result,/&lt;path&gt;/);assert.match(result,/\{ invalid/);
    assert.doesNotMatch(result,new RegExp(koFixtures.invalid_input_clears_old_document_text_survives.pattern));
  }finally{h.restore();}
});

test('destroy ignores pending replies and missing bridge shows an honest unavailable state',()=>{
  const h=harness();try{
    h.start();h.catalog();const done=h.callbacks.openExample.shift()[1];h.controller.destroy();const changed=h.changed;
    done(packet('people.task.json'));assert.equal(h.changed,changed);assert.equal(h.controller.snapshot().document,null);
    const missing=ui.create(null);missing.afterRender();missing.inspect('{}');assert.equal(missing.snapshot().status,'error');assert.match(missing.render(),new RegExp(koFixtures.destroy_ignores_pending_replies_and_missing_bridge.pattern));missing.destroy();
  }finally{h.restore();}
});

test('editing JSON invalidates in-flight validation and clears previous success',()=>{
  const h=harness();try{
    h.start();h.catalog();h.callbacks.openExample.shift()[1](packet('people.task.json'));
    h.controller.inspect('first submitted text');const late=h.callbacks.inspect.shift()[1];
    h.controller.setText('changed before response');late(packet('people.run.json'));
    const state=h.controller.snapshot();assert.equal(state.document,null);assert.equal(state.status,'idle');assert.equal(state.dirty,true);
    const rendered=h.controller.render();assert.match(rendered,new RegExp(koFixtures.editing_json_invalidates_in_flight_validation_and.pattern));assert.doesNotMatch(rendered,new RegExp(koFixtures.editing_json_invalidates_in_flight_validation_and.pattern_2));
    h.controller.inspect();h.callbacks.inspect.shift()[1](packet('people.run.json'));
    assert.equal(h.controller.snapshot().dirty,false);assert.equal(h.controller.snapshot().status,'ready');
  }finally{h.restore();}
});
