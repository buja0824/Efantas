
const koFixtures = require('./fixtures/ko/experiments_common.test.json');
require('./fixtures/locale_harness.cjs').install();
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const browserCrypto=require('node:crypto').webcrypto;
const E=require('../../deploy/ops_web/static/desktop/experiments.js');
const time=Date.parse('2026-10-10T02:00:00Z'),at=new Date(time).toISOString(),fixture=name=>JSON.parse(fs.readFileSync(path.join(__dirname,'../../contracts/v0/examples',name),'utf8'));
function context(){const task=fixture('people.task.json'),plan=fixture('people.plan.json'),run=fixture('people.run.json');return {sample:false,photoReadAt:at,photo:{connection:'ready',supported:true,busy:false,error:null,server_instance_id:run.server_instance_id,input:{input_id:'input_people',kind:'image',sha256:plan.inputs[0].sha256,source:'private original path',name:'private original name'},task,plan,run}};}
function preferences(){const data={};return {data,getStored:key=>data[key],setStored:(key,value)=>{data[key]=structuredClone(value)}};}

test('common observation binds native server, exact run/plan revision and input hash',()=>{
  const observation=E.taskCapture(context(),time);assert.equal(observation.kind,'task-analysis-observation');assert.equal(observation.binding.runId,'run_people');assert.equal(observation.binding.serverInstanceId,'server_fixture');assert.equal(observation.binding.planRevision,1);assert.equal(observation.binding.inputRefs[0].sha256,'1'.repeat(64));assert.equal(observation.models[0].cardId,'fixture:person-detector');assert.equal(observation.models[0].revision,'fixture-r1');assert.equal(observation.specVersions.run,'efantas.run/v0');assert.equal(observation.result.counts[0].value,2);assert.equal(observation.quality.confirmed,false);assert(E.validObservation(observation));
});
test('request, reference identity, image, URL, token and arbitrary parameter text are omitted',()=>{
  const c=context(),p=c.photo;c.photo.task.request='PRIVATE_VALUE';p.task.conditions=[{reference_name:'PRIVATE_VALUE'}];p.plan.nodes[1].params.private_url='PRIVATE_VALUE';p.plan.nodes[1].params.query='PRIVATE_VALUE';p.plan.nodes[1].params.references=[{name:'PRIVATE_VALUE'}];p.plan.nodes[1].model.deploy_source={token:'PRIVATE_VALUE'};p.run.result.summary='PRIVATE_VALUE';p.run.quality.scope='PRIVATE_VALUE';p.run.quality.metrics={precision:.75,secret:'PRIVATE_VALUE',recall:'PRIVATE_VALUE',support:'0/8'};p.run.result.data.items[0].track_ref={person_name:'PRIVATE_VALUE'};p.plan.licenses[0].evidence=[{url:'PRIVATE_VALUE'}];p.input.source='PRIVATE_VALUE';p.input.image='PRIVATE_VALUE';
  const observation=E.taskCapture(c,time),serialized=JSON.stringify(observation);assert(!serialized.includes('PRIVATE_VALUE'));assert(!serialized.includes('request'));assert.equal(observation.quality.metrics.precision,.75);assert.equal(observation.quality.metrics.support,'0/8');assert(!Object.hasOwn(observation.quality.metrics,'recall'));assert(E.validObservation(observation));
});
test('freshness is the native successful read timestamp, never the old completion date',()=>{
  const c=context();assert.equal(c.photo.run.updated_at,'2026-10-08T00:00:02Z');assert.equal(E.taskAvailability(c,time),'');
  delete c.photoReadAt;assert.throws(()=>E.taskCapture(c,time),new RegExp(koFixtures.freshness_is_the_native_successful_read_timestamp.pattern));c.photoReadAt=new Date(time-61000).toISOString();assert.throws(()=>E.taskCapture(c,time),new RegExp(koFixtures.freshness_is_the_native_successful_read_timestamp.pattern));c.photoReadAt=time+1;assert.throws(()=>E.taskCapture(c,time),new RegExp(koFixtures.freshness_is_the_native_successful_read_timestamp.pattern));
});
test('disconnect, unsupported, sample, pending, invalid SID and error block common capture',()=>{
  const changes=[c=>c.photo.connection='unavailable',c=>c.photo.supported=false,c=>c.sample=true,c=>c.photo.busy=true,c=>c.photo.error={code:'read_failed'},c=>c.photo.pending_command={command_id:'pending'},c=>c.photo.pending_session_command={command_id:'capture_pending'},c=>c.photo.run.server_instance_id='another_server',c=>c.photo.plan.server_instance_id='another_server',c=>c.photo.input.server_instance_id='another_server',c=>c.photo.task.server_instance_id='another_server',c=>c.photo.run.updated_at='invalid'];
  for(const change of changes){const c=context();change(c);assert.throws(()=>E.taskCapture(c,time));}
});
test('mismatched revision, task, input hash, result scope and incomplete model bindings block capture',()=>{
  const changes=[c=>c.photo.run.plan_revision=2,c=>c.photo.plan.task_id='another_task',c=>c.photo.run.input_ids=['another_input'],c=>c.photo.input.sha256='0'.repeat(64),c=>c.photo.task.inputs[0].kind='video',c=>c.photo.plan.plan_id='other_plan',c=>c.photo.run.result.data.run_id='other_run',c=>delete c.photo.plan.nodes[1].model.revision,c=>delete c.photo.run.plan_sha256,c=>c.photo.run.state='unrecognized',c=>delete c.photo.input.input_id];
  for(const change of changes){const c=context();change(c);assert.throws(()=>E.taskCapture(c,time));}
});
test('camera and screen bindings require matching session and omit display names',()=>{
  const c=context(),p=c.photo;p.input={input_id:'input_people',kind:'screen',session_id:'capture_1',name:'PRIVATE_VALUE',source:'PRIVATE_VALUE'};p.plan.inputs[0]={input_id:'input_people',kind:'screen',session_id:'capture_1'};p.task.inputs[0].kind='screen';
  const observation=E.taskCapture(c,time);assert.equal(observation.binding.inputRefs[0].sessionId,'capture_1');assert(!JSON.stringify(observation).includes('PRIVATE_VALUE'));p.input.session_id='capture_2';assert.throws(()=>E.taskCapture(c,time),new RegExp(koFixtures.camera_and_screen_bindings_require_matching_session.pattern));
});
test('unknown results stay unknown without saving individual tracking and object references',()=>{
  const c=context();c.photo.run.result.data.items.push({kind:'attribute',truth:'unknown',object_ref:{object_id:'private_person'}},{kind:'predicate',value:'unknown',track_ref:{track_id:'private_person'}},{kind:'predicate',value:true});
  const observation=E.taskCapture(c,time);assert.deepEqual(observation.result.truthCounts,{true:1,false:0,unknown:2});assert(!JSON.stringify(observation).includes('private_person'));assert.match(E.renderTaskObservation(observation),/1 \/ 0 \/ 2/);assert.match(E.renderTaskObservation(observation),new RegExp(koFixtures.unknown_results_stay_unknown_without_saving_individual.pattern));
});
test('common baseline and comparison preserve copies, exact revision and export scope',()=>{
  const p=preferences();let counter=0;const s=E.createStore(p,'origin',()=>at,()=>String(++counter)),baseline=E.taskCapture(context(),time);s.create(koFixtures.common_baseline_and_comparison_preserve_copies_exact.create_text,koFixtures.common_baseline_and_comparison_preserve_copies_exact.create_text_2,baseline);baseline.nodes[1].params.score_min=.9;
  s.addVariant(koFixtures.common_baseline_and_comparison_preserve_copies_exact.add_variant_text,'PRIVATE_REQUEST_NOT_STORED',koFixtures.common_baseline_and_comparison_preserve_copies_exact.add_variant_text_2);let item=s.snapshot().items[0];assert.equal(item.baseline.nodes[1].params.score_min,.5);assert(!JSON.stringify(item.variants[0].planned).includes('PRIVATE_REQUEST_NOT_STORED'));
  const c=context();c.photo.run.run_id='run_people_second';c.photo.run.result.data.run_id='run_people_second';c.photo.run.plan_revision=2;c.photo.plan.plan_revision=2;c.photo.plan.nodes[1].params.score_min=.6;const observation=E.taskCapture(c,time);s.observe(item.variants[0].id,koFixtures.common_baseline_and_comparison_preserve_copies_exact.observe_text,observation);observation.nodes.length=0;
  item=s.snapshot().items[0];assert.equal(item.observations[0].value.binding.planRevision,2);assert.equal(item.observations[0].value.nodes.length,5);assert(E.differences(E.conditions(item.baseline),E.conditions(item.observations[0].value)).some(row=>row.field==='plan.revision'));assert(s.export().localNotebook);assert.equal(E.createStore(p,'origin').snapshot().items.length,1);
});
test('legacy observations and common records cannot be mixed or crash comparisons',()=>{
  const common=E.taskCapture(context(),time),legacy={kind:'desktop-observation',recordedAt:at,query:{id:'legacy_q',request:'test'},domain:{},configuration:{},chain:[],models:[],cameras:[],reports:[],limitations:[]};let counter=0;const s=E.createStore(preferences(),'origin',()=>at,()=>String(++counter));
  s.create(koFixtures.legacy_observations_and_common_records_cannot_be.create_text,koFixtures.legacy_observations_and_common_records_cannot_be.create_text_2,common);assert.throws(()=>s.observe('baseline','',legacy),new RegExp(koFixtures.legacy_observations_and_common_records_cannot_be.pattern));s.create(koFixtures.legacy_observations_and_common_records_cannot_be.create_text_3,koFixtures.legacy_observations_and_common_records_cannot_be.create_text_2,legacy);assert.throws(()=>s.observe('baseline','',common),new RegExp(koFixtures.legacy_observations_and_common_records_cannot_be.pattern));
  assert.doesNotThrow(()=>E.differences(E.conditions(common),E.conditions(legacy)));assert.doesNotThrow(()=>E.conditions({}));assert(E.validObservation(legacy));
});
test('tampered common persisted metadata is blocked and storage failure preserves old records',()=>{
  const changes=[v=>v.raw_url='PRIVATE_VALUE',v=>v.nodes[1].params.token='PRIVATE_VALUE',v=>v.models[0].revision='https://private.example/token',v=>v.binding.inputRefs[0].source='PRIVATE_VALUE',v=>v.result.private_tracks=[],v=>v.quality.metrics.secret='PRIVATE_VALUE'];
  for(const change of changes){const p=preferences(),s=E.createStore(p,'origin',()=>at,()=> 'id');s.create(koFixtures.tampered_common_persisted_metadata_is_blocked_and.create_text,koFixtures.tampered_common_persisted_metadata_is_blocked_and.create_text_2,E.taskCapture(context(),time));change(p.data['experiments-v1:origin'].items[0].baseline);const before=structuredClone(p.data);assert(E.createStore(p,'origin').snapshot().blocked);assert.deepEqual(p.data,before);}
  const p=preferences(),s=E.createStore(p,'origin',()=>at,()=> 'id');s.create(koFixtures.tampered_common_persisted_metadata_is_blocked_and.create_text,koFixtures.tampered_common_persisted_metadata_is_blocked_and.create_text_2,E.taskCapture(context(),time));const before=s.snapshot();p.setStored=()=>{throw Error('quota')};assert.throws(()=>s.addVariant('B','',koFixtures.tampered_common_persisted_metadata_is_blocked_and.add_variant_text),new RegExp(koFixtures.tampered_common_persisted_metadata_is_blocked_and.pattern));assert.deepEqual(s.snapshot(),before);
});
test('quality and licensing statements do not imply verified accuracy or native publication approval',()=>{
  const observation=E.taskCapture(context(),time),html=E.renderTaskObservation(observation);assert.match(html,new RegExp(koFixtures.quality_and_licensing_statements_do_not_imply.pattern));assert.match(html,new RegExp(koFixtures.quality_and_licensing_statements_do_not_imply.pattern_2));assert.doesNotMatch(html,new RegExp(koFixtures.quality_and_licensing_statements_do_not_imply.pattern_3));assert(observation.limitations.some(v=>v.includes(koFixtures.quality_and_licensing_statements_do_not_imply.includes_text)));assert(observation.limitations.some(v=>v.includes(koFixtures.quality_and_licensing_statements_do_not_imply.includes_text_2)));assert(!JSON.stringify(observation).includes('—'));
});
test('common notebook screen renders alongside legacy notes and refuses forged draft actions',()=>{
  const p=preferences();let seq=0;const s=E.createStore(p,'origin',()=>at,()=>String(++seq)),c=context();c.photoReadAt=Date.now();const common=E.taskCapture(c,Date.now());s.create(koFixtures.common_notebook_screen_renders_alongside_legacy_notes.create_text,koFixtures.common_notebook_screen_renders_alongside_legacy_notes.create_text_2,common);
  const oldDocument=global.document,oldLocation=global.location,listeners={},main={addEventListener:(name,callback)=>listeners[name]=callback,removeEventListener:name=>delete listeners[name]};global.document={querySelector:()=>main};global.location={hash:''};let draftCalls=0,redraws=0;
  try{
    const notebook=E.create(p,'origin',()=>c,{setRequest(){draftCalls++;return true}},()=>redraws++);
    assert.match(notebook.render(),new RegExp(koFixtures.common_notebook_screen_renders_alongside_legacy_notes.pattern));assert.match(notebook.render(),new RegExp(koFixtures.common_notebook_screen_renders_alongside_legacy_notes.pattern_2));assert.match(notebook.render(),new RegExp(koFixtures.common_notebook_screen_renders_alongside_legacy_notes.pattern_3));assert.match(notebook.render(),new RegExp(koFixtures.common_notebook_screen_renders_alongside_legacy_notes.pattern_4));assert.doesNotMatch(notebook.render(),/data-experiment="draft"/);
    listeners.click({target:{closest:()=>({dataset:{experiment:'draft'},disabled:false})}});assert.equal(draftCalls,0);assert.equal(global.location.hash,'');assert.equal(redraws,1);assert.match(notebook.render(),new RegExp(koFixtures.common_notebook_screen_renders_alongside_legacy_notes.pattern_5));
    notebook.destroy();assert.deepEqual(Object.keys(listeners),[]);
  }finally{global.document=oldDocument;global.location=oldLocation;}
});

function notebookHarness(c,refreshCallback){
  const oldDocument=global.document,listeners={},main={addEventListener:(name,callback)=>listeners[name]=callback,removeEventListener:name=>delete listeners[name]};
  // The app runs in a browser with crypto.randomUUID. Node 18 does not expose
  // Web Crypto globally by default; provide the same API only for this fixture.
  const oldCrypto=Object.getOwnPropertyDescriptor(global,'crypto'),needsCrypto=typeof global.crypto?.randomUUID!=='function';
  if(needsCrypto)Object.defineProperty(global,'crypto',{value:browserCrypto,configurable:true});
  global.document={querySelector:()=>main};
  let redraws=0;
  const notebook=E.create(preferences(),'refresh-origin',()=>c,null,()=>redraws++,refreshCallback);
  return {notebook,redraws:()=>redraws,
    click(name){listeners.click({target:{closest:()=>({dataset:{experiment:name},disabled:false})}});},
    fill(name,value){listeners.input({target:{id:'experiment-'+name,value}});},
    close(){notebook.destroy();global.document=oldDocument;if(needsCrypto){if(oldCrypto)Object.defineProperty(global,'crypto',oldCrypto);else delete global.crypto;}}};
}
test('common refresh is explicit, coalesces clicks and preserves the note until a real fresh GET',()=>{
  const c=context();c.photoReadAt=Date.now()-61000;let calls=0;const h=notebookHarness(c,()=>{calls++;return true});
  try{
    assert.equal(calls,0);assert.match(h.notebook.render(),/data-experiment="refresh-common"/);
    h.fill('title',koFixtures.common_refresh_is_explicit_coalesces_clicks_and.fill_text);h.fill('question',koFixtures.common_refresh_is_explicit_coalesces_clicks_and.fill_text_2);
    h.click('refresh-common');h.click('refresh-common');assert.equal(calls,1);
    assert.match(h.notebook.render(),new RegExp(koFixtures.common_refresh_is_explicit_coalesces_clicks_and.pattern));assert.match(h.notebook.render(),/data-experiment="create" disabled/);
    h.click('create');assert.equal(h.notebook.store.snapshot().items.length,0);
    c.photoReadAt=Date.now();const html=h.notebook.render();assert.match(html,new RegExp(koFixtures.common_refresh_is_explicit_coalesces_clicks_and.pattern_2));assert.doesNotMatch(html,/data-experiment="create" disabled/);
    assert.match(html,new RegExp(koFixtures.common_refresh_is_explicit_coalesces_clicks_and.pattern_3));h.click('create');
    const item=h.notebook.store.snapshot().items[0];assert.equal(item.title,koFixtures.common_refresh_is_explicit_coalesces_clicks_and.expected);assert.equal(item.question,koFixtures.common_refresh_is_explicit_coalesces_clicks_and.expected_2);assert.equal(item.baseline.binding.runId,'run_people');assert.equal(calls,1);
  }finally{h.close();}
});
test('refresh callback acknowledgement cannot enable stale capture or bypass server/run bindings',()=>{
  for(const patch of [c=>c.photo.run.plan_revision=77,c=>c.photo.run.server_instance_id='other-server',c=>{c.photo.server_instance_id='other-server';c.photo.run.server_instance_id='other-server';}]){
    const c=context();c.photoReadAt=Date.now()-61000;const h=notebookHarness(c,()=>true);
    try{
      h.click('refresh-common');assert.match(h.notebook.render(),/data-experiment="create" disabled/);
      patch(c);c.photoReadAt=Date.now();assert.match(h.notebook.render(),/data-experiment="create" disabled/);
      h.fill('title',koFixtures.refresh_callback_acknowledgement_cannot_enable_stale_capture.fill_text);h.fill('question',koFixtures.refresh_callback_acknowledgement_cannot_enable_stale_capture.fill_text_2);h.click('create');assert.equal(h.notebook.store.snapshot().items.length,0);
    }finally{h.close();}
  }
});
test('refresh failure keeps recording blocked and a manual retry can recover without storing private errors',()=>{
  const c=context();c.photoReadAt=Date.now()-61000;let calls=0;const h=notebookHarness(c,()=>{calls++;if(calls===1)throw Error('PRIVATE_KEY_AND_URL');return true});
  try{
    h.fill('title',koFixtures.refresh_failure_keeps_recording_blocked_and_a.fill_text);h.fill('question',koFixtures.refresh_failure_keeps_recording_blocked_and_a.fill_text_2);h.click('refresh-common');let html=h.notebook.render();
    assert.match(html,new RegExp(koFixtures.refresh_failure_keeps_recording_blocked_and_a.pattern));assert.doesNotMatch(html,/PRIVATE_KEY_AND_URL/);assert.match(html,/data-experiment="create" disabled/);
    c.photoReadAt=Date.now();h.click('create');assert.equal(h.notebook.store.snapshot().items.length,0);
    c.photoReadAt=Date.now()-61000;h.click('refresh-common');c.photo.error={code:'connection_failed',message:'PRIVATE_KEY_AND_URL'};html=h.notebook.render();assert.match(html,/data-experiment="create" disabled/);assert.doesNotMatch(html,/PRIVATE_KEY_AND_URL/);
    c.photo.error=null;h.click('refresh-common');c.photoReadAt=Date.now();assert.doesNotMatch(h.notebook.render(),/data-experiment="create" disabled/);h.click('create');assert.equal(h.notebook.store.snapshot().items.length,1);assert.equal(calls,3);
  }finally{h.close();}
});
test('missing native refresh and sample contexts never initiate reads or make records',()=>{
  const c=context();c.photoReadAt=Date.now()-61000;let h=notebookHarness(c);
  try{assert.match(h.notebook.render(),/data-experiment="refresh-common" disabled/);h.click('refresh-common');assert.equal(h.notebook.store.snapshot().items.length,0);}finally{h.close();}
  c.sample=true;let calls=0;h=notebookHarness(c,()=>calls++);
  try{assert.match(h.notebook.render(),/data-experiment="refresh-common" disabled/);h.click('refresh-common');assert.equal(calls,0);assert.match(h.notebook.render(),/data-experiment="create" disabled/);}finally{h.close();}
});
