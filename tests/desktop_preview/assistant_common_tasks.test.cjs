'use strict';
const koFixtures = require('./fixtures/ko/assistant_common_tasks.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ui=require('../../deploy/ops_web/static/desktop/assistant.js');
const photos=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const responses=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
function snapshot(extra={}){return {state:{connection:'ready',supported:true,can_write:true,phase:'result',input:data('inputs.register_path').input,...data('tasks.create'),...data('plans.ready'),...data('runs.succeeded'),...extra},draft:{changed:false}};}
function app(value=snapshot()){return {mode:'api',provider:{snapshot:()=>({connected:true,events:[]})},photoTasks:{snapshot:()=>value}};}

test('legacy analysis preview excludes file paths, keylike values, event text and unsafe labels before send',()=>{
  for(const secret of ['sk-synthetic0123456789','/PRIVATE_PATH/model.gguf','C:\\PRIVATE_PATH\\model.gguf','https://private.example/model.gguf','relative/private/model.gguf']){
    const desktop={mode:'api',provider:{snapshot:()=>({connected:true,lastUpdated:secret,task:{status:secret},events:[{id:'event-one',queryId:'query-one',timestamp:secret,title:secret,note:'PRIVATE_OCR',score:.5}]})},
      domains:{snapshot:()=>({selected:{id:secret}})},models:{snapshot:()=>({value:{layers:[{name:secret,model:secret,enabled:true},{name:'cv',model:'hf:PekingU/rtdetr_r18vd_coco_o365'}]}})}};
    const safe=ui.context(desktop,'#analysis-results','analysis'),serialized=JSON.stringify(safe);
    assert.ok(!serialized.includes(secret));assert.ok(!serialized.includes('PRIVATE_OCR'));
    assert.equal(safe.analysis.chain[1].model,'hf:PekingU/rtdetr_r18vd_coco_o365');
    assert.equal(safe.analysis.events[0].score,.5);assert.equal(safe.analysis.events[0].title,undefined);
  }
});

test('camera and screen captured-frame counts retain the actual frame and time without claiming tracking',()=>{
  for(const kind of ['camera','screen']){
    const value=snapshot(),state=value.state;
    state.input.kind=kind;state.task.inputs[0].kind=kind;state.plan.inputs[0].kind=kind;
    state.plan.nodes[0].block='source.session_frame';
    const count=state.run.result.data.items.find(row=>row.kind==='count');
    count.frame_ref.frame_index=187;count.frame_ref.captured_at='2026-10-12T00:46:30Z';
    const ref={input_id:state.input.input_id,frame_index:187,object_id:'live-person'};
    state.run.result.data.items.push({kind:'detection',role_id:state.task.output.role_id,object_ref:ref},
      {kind:'predicate',object_ref:ref,value:'unknown'}, {kind:'text',text:'PRIVATE_OCR'});
    const result=ui.commonTaskSummary(value).run.result;
    assert.equal(result.count,9);assert.equal(result.frame_count,9);assert.equal(result.count_scope,'frame');
    assert.equal(result.count_meaning,'captured_frame');assert.equal(result.captured_at,'2026-10-12T00:46:30Z');
    assert.equal(result.track_count,undefined);assert.equal(result.unknown,1);
    assert.ok(!JSON.stringify(result).includes('PRIVATE_OCR'));
    delete count.frame_ref.captured_at;
    assert.equal(ui.commonTaskSummary(value).run.result.count,undefined);
  }
});

test('photo tasks and task documents keep their page names for every desktop role and purpose',()=>{
  for(const role of ['beginner','user','developer','researcher'])for(const page of ['photo-tasks','task-documents'])for(const purpose of ['chat','analysis']){
    const desktop={...app(),role};const summary=ui.context(desktop,'#'+page,purpose);
    assert.equal(summary.page,page);assert.equal(summary.common_task.run.result.count,9);
  }
  assert.equal(ui.context(app(),'#not-a-page','chat').page,'home');
});

test('periodic context filtering uses read-only references without cloning or touching loaded image bytes',()=>{
  const value=snapshot(),before=JSON.stringify(value);let clones=0,reads=0;
  Object.defineProperty(value.state,'images',{get(){throw Error('photo bytes must not be read');}});
  const desktop={...app(),photoTasks:{assistantSnapshot:()=>{reads++;return {...value,watching:true};},snapshot:()=>{clones++;throw Error('full snapshot must not be cloned');}}};
  const summary=ui.context(desktop,'#photo-tasks','chat');
  assert.equal(summary.common_task.watching,true);assert.equal(reads,1);assert.equal(clones,0);
  assert.equal(JSON.stringify(value),before);
});

test('common context exposes approved metadata and counts without photos, paths, OCR, keys or raw errors',()=>{
  const value=snapshot({request_text:'PRIVATE_REQUEST',error:{message:'RAW_ERROR /home/private'},images:{a:'data:image/png;base64,PRIVATE_IMAGE'},evidence:[{path:'/home/private/photo.jpg',url:'https://private.example'}]});
  value.state.input.path='/home/private/photo.jpg';value.state.input.name='PRIVATE_FILE';
  value.state.task.request='PRIVATE_REQUEST';value.state.plan.nodes[0].params={path:'/home/private/photo.jpg'};
  value.state.run.result.summary='PRIVATE_RESULT';value.state.run.result.data.items.push({kind:'text',text:'PRIVATE_OCR'});
  value.state.run.error={message:'RAW_ERROR'};value.state.api_key='sk-private-key';
  const summary=ui.commonTaskSummary(value),serialized=JSON.stringify(summary);
  for(const secret of ['PRIVATE','RAW_ERROR','/home/private','https://private','data:image','sk-private-key'])assert.ok(!serialized.includes(secret));
  assert.equal(summary.run.result.count,9);assert.equal(summary.run.result.complete,true);
  assert.equal(summary.plan.readiness,'ready');assert.equal(summary.plan.quality_confirmed,false);
  assert.equal(summary.plan.nodes[1].card_id,'hf:PekingU/rtdetr_r18vd_coco_o365');
  assert.match(summary.limitation,new RegExp(koFixtures.common_context_exposes_approved_metadata_and_counts.pattern));assert.match(summary.limitation,new RegExp(koFixtures.common_context_exposes_approved_metadata_and_counts.pattern_2));
});

test('zero count is a valid result; missing or invalid results never become zero',()=>{
  const zero=snapshot();zero.state.run.result.data.items.find(item=>item.kind==='count').value=0;
  assert.equal(ui.commonTaskSummary(zero).run.result.count,0);
  for(const value of [NaN,Infinity,-1,true,1.5,1e9+1]){
    const state=snapshot();state.state.run.result.data.items.find(item=>item.kind==='count').value=value;
    assert.equal(ui.commonTaskSummary(state).run.result.count,undefined);
  }
  const value=snapshot();value.state.run.result=null;assert.equal(ui.commonTaskSummary(value).run.result,undefined);
});

test('frame counts require one exact input, frame, output role and scope and keep their own completeness',()=>{
  const baseline=ui.commonTaskSummary(snapshot()).run.result;assert.equal(baseline.count_complete,true);assert.equal(baseline.count_scope,'frame');
  for(const patch of [{scope:'video'},{role_id:'child'},{frame_ref:{input_id:'another-photo',frame_index:0}},{frame_ref:{input_id:data('inputs.register_path').input.input_id,frame_index:1}}]){
    const value=snapshot(),count=value.state.run.result.data.items.find(item=>item.kind==='count');Object.assign(count,patch);assert.equal(ui.commonTaskSummary(value).run.result.count,undefined);
  }
  const duplicate=snapshot(),count=duplicate.state.run.result.data.items.find(item=>item.kind==='count');duplicate.state.run.result.data.items.push(structuredClone(count));
  const summary=ui.commonTaskSummary(duplicate);assert.equal(summary.run.result.count,undefined);assert.equal(summary.summary_truncated,true);
  const incomplete=snapshot();incomplete.state.run.result.data.items.find(item=>item.kind==='count').complete=false;
  const result=ui.commonTaskSummary(incomplete).run.result;assert.equal(result.count_complete,false);assert.equal(result.complete,true);
});

test('Windows model paths and keys are excluded from model metadata',()=>{
  for(const raw of ['C:/Users/private/model.engine','C:\\Users\\private\\model.engine',['sk', 'not-a-real-key'].join('-'),'https://private.example/model']){
    const value=snapshot();value.state.plan.nodes[1].model.card_id=raw;
    const summary=ui.commonTaskSummary(value);assert.equal(summary.plan.nodes[1].card_id,undefined);assert.ok(!JSON.stringify(summary).includes(raw));
  }
});

test('counts and node observations bind to selected run, task, plan revision and input',()=>{
  const mismatches=[{selected_run_id:'other-run'},{task:{...data('tasks.create').task,task_id:'other-task'}},{plan:{...data('plans.ready').plan,task_id:'other-task'}},{plan:{...data('plans.ready').plan,plan_revision:2}},{input:{input_id:'another-photo',kind:'image'}}];
  for(const patch of mismatches){const summary=ui.commonTaskSummary(snapshot(patch));assert.equal(summary.run?.result,undefined);assert.equal(summary.run?.node_states,undefined);}
  for(const run_id of [undefined,'different-run']){const value=snapshot();value.state.run.result.data.run_id=run_id;assert.equal(ui.commonTaskSummary(value).run.result,undefined);}
  const missingPlan=ui.commonTaskSummary(snapshot({plan:null}));assert.equal(missingPlan.run.state,'succeeded');assert.equal(missingPlan.run.result,undefined);
});

test('predicate result counts target objects once and exclude child conditions and OCR contents',()=>{
  const ref=(object_id)=>({input_id:'image-1',frame_index:0,object_id});
  const state=snapshot({input:{input_id:'image-1',kind:'image'}});
  state.state.task.inputs=[{input_id:'image-1',kind:'image'}];state.state.task.output.role_id='vehicle';
  state.state.plan.inputs=[{input_id:'image-1',kind:'image'}];state.state.run.input_ids=['image-1'];
  state.state.run.result.data.items=[{kind:'detection',role_id:'vehicle',object_ref:ref('car-1')},{kind:'detection',role_id:'vehicle',object_ref:ref('car-2')},{kind:'detection',role_id:'plate',object_ref:ref('plate-1')},{kind:'predicate',object_ref:ref('car-1'),value:'true'},{kind:'predicate',object_ref:ref('car-1'),value:'true'},{kind:'predicate',object_ref:ref('car-2'),value:'unknown'},{kind:'predicate',object_ref:ref('plate-1'),value:'false'},{kind:'text',object_ref:ref('plate-1'),text:'PRIVATE_OCR'}];
  const result=ui.commonTaskSummary(state).run.result;
  assert.deepEqual({kind:result.kind,matched:result.matched,not_matched:result.not_matched,unknown:result.unknown},{kind:'matches',matched:1,not_matched:0,unknown:1});
});

test('summaries stay bounded and report truncation without losing run identity or counts',()=>{
  const value=snapshot(),long='a'.repeat(115);
  value.state.task.roles=Array.from({length:25},(_,n)=>({role_id:'role-'+n,concept:long}));
  value.state.task.conditions=Array.from({length:50},(_,n)=>({condition_id:'condition-'+n,role_id:'role-0',kind:'attribute',attribute:long,operator:'equals',value:long}));
  value.state.plan.nodes=Array.from({length:40},(_,n)=>({node_id:'node-'+n,block:long,model:{card_id:long,revision:long,runtime:long}}));
  const summary=ui.commonTaskSummary(value);
  assert.ok(summary.task.roles.length<=8);assert.ok(summary.task.conditions.length<=16);assert.ok(summary.plan.nodes.length<=16);
  assert.ok(JSON.stringify(summary).length<=6000);assert.equal(summary.summary_truncated,true);
  assert.equal(summary.run.run_id,value.state.run.run_id);assert.equal(summary.run.result.count,9);
});

test('nested logical intent is preserved whole and omitted when its references or bounds are incomplete',()=>{
  const value=snapshot();value.state.task.conditions=['c1','c2','c3'].map(condition_id=>({condition_id,role_id:'person',kind:'attribute',attribute:'top.color',operator:'equals',value:'red'}));
  const expr={op:'all',args:[{op:'condition',condition_id:'c1'},{op:'not',arg:{op:'any',args:[{op:'condition',condition_id:'c2'},{op:'condition',condition_id:'c3'}]}}]};
  value.state.task.match={expr};assert.deepEqual(ui.commonTaskSummary(value).task.match_expr,expr);assert.equal(ui.commonTaskSummary(value).task.match_op,'all');
  value.state.task.match.expr={op:'any',args:[{op:'condition',condition_id:'c1'},{op:'condition',condition_id:'missing'}]};
  let result=ui.commonTaskSummary(value);assert.equal(result.task.match_expr,undefined);assert.equal(result.summary_truncated,true);
  let deep={op:'condition',condition_id:'c1'};for(let n=0;n<8;n++)deep={op:'not',arg:deep};value.state.task.match.expr=deep;
  result=ui.commonTaskSummary(value);assert.equal(result.task.match_expr,undefined);assert.equal(result.summary_truncated,true);
});

test('condition values preserve full bounded strings, false, zero and finite fractional values without changing logical intent',()=>{
  for(const raw of ['7'.repeat(128),false,0,1.25,-2.5]){
    const value=snapshot();value.state.task.conditions=[{condition_id:'c1',role_id:'person',kind:typeof raw==='string'?'text':'attribute',attribute:'top.color',operator:'equals',value:raw}];
    const expr={op:'condition',condition_id:'c1'};value.state.task.match={expr};
    const summary=ui.commonTaskSummary(value);assert.equal(summary.task.conditions[0].value,raw);assert.deepEqual(summary.task.match_expr,expr);assert.equal(summary.summary_truncated,false);
  }
  for(const raw of ['7'.repeat(129),NaN,Infinity,-Infinity,{unsafe:true}]){
    const value=snapshot();value.state.task.conditions=[{condition_id:'c1',role_id:'person',kind:'text',operator:'contains',value:raw}];value.state.task.match={expr:{op:'condition',condition_id:'c1'}};
    const summary=ui.commonTaskSummary(value);assert.equal(summary.task.conditions[0].value,undefined);assert.equal(summary.task.match_expr,undefined);assert.equal(summary.summary_truncated,true);
  }
  const longRole=snapshot();longRole.state.task.roles[0].concept='a'.repeat(121);longRole.state.task.conditions=[{condition_id:'c1',role_id:'person',kind:'text',operator:'contains',value:'7'}];longRole.state.task.match={expr:{op:'condition',condition_id:'c1'}};
  const summary=ui.commonTaskSummary(longRole);assert.equal(summary.task.roles[0].concept,undefined);assert.equal(summary.task.match_expr,undefined);assert.equal(summary.summary_truncated,true);
});

test('disconnected, read-only, busy and draft-change status is explicit and independent of provider',()=>{
  for(const provider of ['openai','claude','gemini'])for(const connection of ['ready','checking','unavailable']){
    const value=snapshot({connection,can_write:false,busy:true,task_confirmed:true});value.draft.changed=true;
    const summary=ui.context({...app(value),assistant:{provider}},'#photo-tasks','chat').common_task;
    assert.equal(summary.connection,connection);assert.equal(summary.can_write,false);assert.equal(summary.busy,true);assert.equal(summary.task_confirmed,false);
  }
});

test('new interpretation warnings prevent the assistant from calling the task confirmed',()=>{
  const controller=photos.create({});controller.accept(snapshot({task_confirmed:true}).state);controller.setDraft('warningReviewRequired',true);
  const summary=ui.commonTaskSummary(controller.assistantSnapshot());assert.equal(summary.task_confirmed,false);assert.equal(summary.warning_review_required,true);
});

test('proposal is inert until applied and only fills a photo draft; common document requests cannot start legacy search',()=>{
  const calls=[],controller=photos.create({submitText:()=>calls.push('submit'),startRun:()=>calls.push('run')});
  controller.accept(snapshot().state);
  const desktop={...app(),photoTasks:controller,newSearch:{setRequest:()=>calls.push('legacy-search')}};
  const proposal={page:'photo-tasks',request:koFixtures.proposal_is_inert_until_applied_and_only.request};
  ui.context(desktop,'#photo-tasks','chat');assert.equal(controller.snapshot().draft.requestText,'');assert.deepEqual(calls,[]);
  assert.equal(ui.applyProposalDraft(proposal,desktop,{}),'photo-draft');assert.equal(controller.snapshot().draft.requestText,proposal.request);assert.deepEqual(calls,[]);
  assert.equal(ui.applyProposalDraft({page:'task-documents'},desktop,{}),'opened');
  assert.equal(ui.applyProposalDraft({page:'task-documents',request:'run'},desktop,{searchControl:true}),'unavailable');assert.deepEqual(calls,[]);
  assert.equal(ui.applyProposalDraft(proposal,{photoTasks:{prepareRequest:()=>false}},{}),'blocked');
  assert.equal(ui.applyProposalDraft(proposal,{},{}),'unavailable');
});


test('plan approval remains separate from task confirmation after plan editing',()=>{
  const value=snapshot({task_confirmed:true,plan_confirmed:false});
  let summary=ui.commonTaskSummary(value);
  assert.equal(summary.task_confirmed,true);assert.equal(summary.plan_confirmed,false);
  value.state.plan_confirmed=true;summary=ui.commonTaskSummary(value);assert.equal(summary.plan_confirmed,true);
  value.draft.changed=true;assert.equal(ui.commonTaskSummary(value).plan_confirmed,false);
});


function videoSnapshot(){
  const state={connection:'ready',supported:true,can_write:true,phase:'result',
    input:data('inputs.register_video').input,...data('tasks.video_unique_tracks'),
    ...data('plans.video_unique_tracks'),...data('runs.video_unique_tracks')};
  return {state,draft:{changed:false}};
}
test('video tracking counts retain declared scope and never mean real world individuals',()=>{
  const result=ui.commonTaskSummary(videoSnapshot());
  assert.equal(result.input.kind,'video');assert.equal(result.run.result.count,20);
  assert.equal(result.run.result.count_scope,'unique_tracks');assert.equal(result.run.result.count_meaning,'tracking_ids');
  assert.ok(!JSON.stringify(result).includes('dog_walk_sample'));assert.ok(!JSON.stringify(result).includes('data:image'));
});
test('video counts reject wrong input session role or duplicate tracker references',()=>{
  for(const mutate of [c=>c.input_id='other',c=>c.session_id='another-run',c=>c.role_id='person',c=>c.track_refs[0].session_id='other',c=>c.track_refs[0].input_id='other',c=>c.track_refs[1]=structuredClone(c.track_refs[0]),c=>c.track_refs.pop(),c=>c.scope='appearances',c=>c.frame_ref={input_id:c.input_id,frame_index:0},c=>c.track_refs[0].track_id='invented-track']){
    const value=videoSnapshot(),count=value.state.run.result.data.items.find(i=>i.kind==='count');mutate(count);
    assert.equal(ui.commonTaskSummary(value).run.result.count,undefined);
  }
});
test('zero video tracking count remains a completed count for the selected processing range',()=>{
  const value=videoSnapshot(),count=value.state.run.result.data.items.find(i=>i.kind==='count');
  count.value=0;count.track_refs=[];value.state.run.result.data.items=[count];
  const result=ui.commonTaskSummary(value).run.result;
  assert.equal(result.count,0);assert.equal(result.count_scope,'unique_tracks');assert.equal(result.count_complete,true);
});

test('video find requests expose tracker count without inventing an aggregate count',()=>{
 const value=videoSnapshot();value.state.task.action='find';delete value.state.task.aggregate;
 value.state.run.result.data.items=value.state.run.result.data.items.filter(i=>i.kind!=='count');
 const result=ui.commonTaskSummary(value).run.result;assert.equal(result.kind,'tracks');assert.equal(result.track_count,20);assert.equal(result.count,undefined);
});

test('contradictory tracking totals and task or plan media bindings never reach the LLM',()=>{
  for(const mutate of [v=>{const c=v.state.run.result.data.items.find(i=>i.kind==='count');c.value=0;c.track_refs=[];},v=>v.state.task.inputs[0].kind='image',v=>v.state.plan.inputs[0].kind='image',v=>v.state.run.result.data.items[0].frame_ref.pts_s=-1]){
    const value=videoSnapshot();mutate(value);assert.equal(ui.commonTaskSummary(value).run.result?.count,undefined);
  }
});

test('appearances uses bound visible segments and omits a mismatched or truncated timeline',()=>{
  const value={state:{connection:'ready',phase:'result',input:data('inputs.register_video').input,
    ...data('tasks.interpret_video_appearances'),...data('plans.video_appearances_color'),
    ...data('runs.video_appearances_color'),...data('runs.video_timeline')},draft:{}};
  value.state.input.input_id=value.state.task.inputs[0].input_id;
  const result=ui.commonTaskSummary(value).run.result;
  assert.equal(result.count,1);assert.equal(result.count_meaning,'appearance_segments');assert.equal(result.filtered,true);
  value.state.timeline.session_id='capture-session-instead-of-run';
  assert.equal(ui.commonTaskSummary(value).run.result.count,undefined);
  value.state.timeline=data('runs.video_timeline').timeline;value.state.timeline.tracks=[];
  assert.equal(ui.commonTaskSummary(value).run.result.count,undefined);
});

test('live screen progress keeps unknown total and excludes source titles and private reference metadata',()=>{
  const value=videoSnapshot();value.state.input.kind='screen';value.state.task.inputs[0].kind='screen';value.state.plan.inputs[0].kind='screen';
  value.state.input.session_id='capture-other-id';
  value.state.progress={input_id:value.state.input.input_id,session_id:value.state.run.run_id,done:12,total:null,seq:8};
  value.state.session_sources={windows:[{title:'PRIVATE_WINDOW'}]};value.state.identity={label:'PRIVATE_NAME',source_note:'PRIVATE_NOTE'};
  const summary=ui.commonTaskSummary(value);
  assert.equal(summary.input.kind,'screen');assert.deepEqual(summary.run.progress,{done:12,total:null,seq:8,unit:'samples'});
  assert.ok(!JSON.stringify(summary).includes('PRIVATE'));
  value.state.progress.session_id=value.state.input.session_id;
  assert.equal(ui.commonTaskSummary(value).run.progress,undefined);
});

test('condition filtered tracking count may be a subset of observed tracks',()=>{
 const value=videoSnapshot();value.state.task.conditions=[{condition_id:'color',role_id:'dog',kind:'attribute',attribute:'color',operator:'equals',value:'brown'}];
 const count=value.state.run.result.data.items.find(i=>i.kind==='count');count.track_refs=count.track_refs.slice(0,2);count.value=2;
 const selected=value.state.run.result.data.items.filter(i=>i.kind==='detection'&&count.track_refs.some(ref=>ref.track_id===i.track_ref?.track_id));value.state.run.result.data.items.push(...selected.map(det=>({kind:'predicate',value:'true',object_ref:det.object_ref})));
 const result=ui.commonTaskSummary(value).run.result;assert.equal(result.count,2);assert.equal(result.track_count,20);assert.equal(result.filtered,true);
});


test('all new workspace destinations are navigation proposals without draft writes',()=>{
 const desktop=app();let writes=0;desktop.photoTasks.prepareRequest=()=>{writes++;return true;};
 for(const page of ['activity','analysis-results','task-models','preparation','identity','references','connections','settings']){
  assert.equal(ui.context(desktop,'#'+page,'chat').page,page);
  assert.equal(ui.applyProposalDraft({page,request:''},desktop,{}),'opened');
 }
 assert.equal(writes,0);
});
