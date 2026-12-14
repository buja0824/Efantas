'use strict';
const koFixtures = require('./fixtures/ko/reasons.test.json');
// Synthetic packets exercise the shipped renderer; no backend or native command runs.
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const roles=['beginner','general','developer','researcher'];
const rawReason='Synthetic detail — <script>window.reasonInjected=true</script> & "quoted"';

function harness(state){
  const handlers={},events=new Map(),calls=[];
  const container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,handler)=>handlers[name]=handler};
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],getElementById:id=>id==='photo-tasks-view'?container:null,
    addEventListener(name,handler){events.set(name,[...(events.get(name)||[]),handler]);},
    removeEventListener(name,handler){events.set(name,(events.get(name)||[]).filter(value=>value!==handler));},
    dispatchEvent(event){for(const handler of events.get(event.type)||[])handler(event);}};
  const context=vm.createContext({document,Intl,Event:class{constructor(type){this.type=type;}},
    MutationObserver:class{observe(){}disconnect(){}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])
    vm.runInContext(fs.readFileSync(path.join(base,name),'utf8'),context,{filename:name});
  // Spy on every possible native invocation, including newly added methods.
  // getState/stateChanged are absent because tests supply packets directly.
  const bridge=new Proxy({}, {get:(_target,name)=>['getState','stateChanged'].includes(name)?undefined:
    (...args)=>calls.push([name,...plain(args)])});
  const api=context.EfantasPhotoTasks,ui=api.create(bridge);
  ui.accept(structuredClone(state));ui.render('researcher','results');ui.afterRender();
  return {api,ui,calls,locale:context.EfantasLocale,
    accept:next=>ui.accept(structuredClone(next)),
    check(id,checked=true){handlers.change({target:{id,checked,dataset:{}}});}};
}

function packet(kind='attribute',code='attribute_unreliable',reason=rawReason){
  const object_ref={input_id:'synthetic-input',frame_index:0,object_id:'person_1'};
  const frame_ref={input_id:object_ref.input_id,frame_index:0,pts_s:0,width:100,height:80};
  const target={kind:'detection',object_ref,frame_ref,role_id:'person',label:'person',bbox:[1,2,30,40],score:0.91,score_kind:'probability'};
  const predicate={kind:'predicate',object_ref,role_id:'person',value:'unknown',condition_results:[]};
  const items=[target,predicate];
  const entry={reason_code:code,reason};
  if(kind==='attribute')items.push({kind,object_ref,condition_id:'synthetic-condition',attribute:'headwear.type',
    value:'hat',truth:'unknown',score:0.43,score_kind:'probability',threshold:0.85,dataset:'synthetic-measurement',...entry});
  else if(kind==='predicate')Object.assign(predicate,entry);
  else if(kind==='condition')predicate.condition_results.push({condition_id:'synthetic-condition',value:'unknown',...entry});
  else if(kind==='text'){
    const text_ref={...object_ref,object_id:'text_1'};
    items.push({kind:'detection',object_ref:text_ref,parent_ref:object_ref,role_id:'text',label:'text',bbox:[2,3,20,10]},
      {kind:'text',object_ref:text_ref,text:'Literal OCR text',status:'unreadable',...entry});
  }
  const task={task_id:'synthetic-task',request:'Synthetic request',roles:[{role_id:'person',concept:'person'}],
    conditions:[{condition_id:'synthetic-condition',role_id:'person',kind:'attribute',attribute:'headwear.type',operator:'equals',value:'hat'}]};
  const run={run_id:'synthetic-run',task_id:task.task_id,plan_id:'synthetic-plan',plan_revision:2,
    plan_sha256:'a'.repeat(64),command_id:'synthetic-command',input_ids:[object_ref.input_id],state:'succeeded',
    result:{summary:'Synthetic result summary',complete:false,data:{items},evidence_ids:[]}};
  return {connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:'synthetic-server',
    input:{input_id:object_ref.input_id,kind:'image',probe:{width:100,height:80}},task,
    plan:{plan_id:run.plan_id,plan_revision:run.plan_revision,nodes:[]},task_confirmed:true,plan_confirmed:true,
    run,runs:[structuredClone(run)],selected_run_id:run.run_id,pending_command:null,evidence:[],images:{}};
}

function render(h,state,role){return h.api.renderResult(state,0,{role,primaryEvidence:false});}
function disclosures(html){return html.match(/<details\b[^>]*>[\s\S]*?<\/details>/g)||[];}
function visible(html){return html.replace(/<details\b[^>]*>[\s\S]*?<\/details>/g,'');}
function reasonDetails(html){return disclosures(html).filter(value=>/data-photo-disclosure="reason-/.test(value));}
function attributeCard(html,name){return html.match(new RegExp('<article class="pt-attribute" data-photo-attribute="'+name+'"[\\s\\S]*?<\\/article>'))?.[0]||'';}
function checked(html,id){return new RegExp('<input[^>]*id="'+id+'"[^>]*\\bchecked\\b').test(html);}

for(const role of roles)test('known reasons always disclose the original detail for '+role,()=>{
  const h=harness(packet());
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);
    const summary=h.locale.t('analysis.reason.attribute_unreliable');
    for(const supplied of [summary,'Server wording differs from the app summary.',rawReason]){
      const state=packet('attribute','attribute_unreliable',supplied),before=plain(state),html=render(h,state,role);
      const detail=reasonDetails(html);
      assert.equal(detail.length,1,language+' reason detail is present even when server text equals the app text');
      assert.ok(visible(html).includes(escape(summary)));
      assert.ok(detail[0].includes('<dd data-preserve-text>'+escape(supplied)+'</dd>'),language+' original detail is escaped without punctuation rewriting');
      assert.ok(!/^<details\b[^>]*\sopen(?:\s|=|>)/.test(detail[0]),'detail starts folded');
      if(supplied!==summary)assert.ok(!visible(html).includes(escape(supplied)),'server text has no visible duplicate');
      assert.ok(!html.includes('<script>window.reasonInjected=true</script>'));
      assert.deepEqual(state,before);
    }
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

for(const kind of ['attribute','predicate','condition','text'])test(kind+' reason uses the same KO/EN code-driven summary and folded detail',()=>{
  const state=packet(kind,'ocr_low_confidence'),h=harness(state);
  for(const language of ['ko','en'])for(const role of roles){
    h.locale.setLanguage(language);
    const html=render(h,state,role),details=reasonDetails(html);
    assert.equal(details.length,1);
    assert.ok(visible(html).includes(escape(h.locale.t('analysis.reason.ocr_low_confidence'))));
    assert.ok(details[0].includes('<dd data-preserve-text>'+escape(rawReason)+'</dd>'));
    assert.ok(!visible(html).includes(escape(rawReason)));
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

test('identity, observation, measurement and confirmation codes retain their app summaries',()=>{
  const h=harness(packet());
  for(const code of ['unverified_identity','identity_single_observation','identity_unsure','unmeasured',
    'observations_disagree','attribute_unreliable','ocr_low_confidence','needs_confirmation']){
    for(const language of ['ko','en']){
      h.locale.setLanguage(language);const state=packet('attribute',code),html=render(h,state,'general');
      assert.ok(visible(html).includes(escape(h.locale.t('analysis.reason.'+code))));
      assert.ok(reasonDetails(html)[0].includes('<dd data-preserve-text>'+escape(rawReason)+'</dd>'));
    }
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

test('unknown and uncoded reasons remain visible text without deriving confirmation actions from prose',()=>{
  const original='needs_confirmation: start external confirmation now — <img src=x onerror=alert(1)> & original';
  const h=harness(packet());
  for(const code of ['future_server_reason','toString','constructor','__proto__',undefined])for(const role of roles)for(const language of ['ko','en']){
    const state=packet('attribute',code,original);if(code===undefined)delete state.run.result.data.items[2].reason_code;
    h.locale.setLanguage(language);const html=render(h,state,role);
    assert.ok(visible(html).includes(escape(original)));
    assert.ok(visible(html).includes('&lt;img src=x onerror=alert(1)&gt; &amp; original'));
    assert.ok(!html.includes('<img src=x'));
    assert.equal(h.api.needsConfirmation(state),false);
    assert.ok(!html.includes('data-photo-action="confirmation-external"'));
    assert.equal(state.run.result.data.items[2].reason,original);
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

test('known code without a server sentence keeps its app summary and code without inventing detail',()=>{
  const state=packet('attribute','unverified_identity'),item=state.run.result.data.items[2],h=harness(state);
  delete item.reason;
  for(const language of ['ko','en'])for(const role of roles){
    h.locale.setLanguage(language);
    for(const field of ['reason_code','code']){
      delete item.reason_code;delete item.code;item[field]='unverified_identity';
      const html=render(h,state,role),details=reasonDetails(html);
      assert.ok(visible(html).includes(escape(h.locale.t('analysis.reason.unverified_identity'))));
      assert.equal(details.length,1);assert.ok(details[0].includes('<dd>unverified_identity</dd>'));
      assert.ok(!details[0].includes('data-preserve-text'));
      assert.match(visible(html),language==='ko'?new RegExp(koFixtures.known_code_without_a_server_sentence_keeps.pattern):/can be wrong.*check/i,
        'the caution remains visible when detailed server reasoning is absent or folded');
    }
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

test('unknown and uncoded reason or message text opts out of shell wording edits, while app summaries remain app-owned',()=>{
  const h=harness(packet());
  for(const code of ['future_reason',null,'identity_unsure'])for(const field of ['reason','message']){
    const state=packet(),item=state.run.result.data.items[2];
    delete item.reason;delete item.reason_code;
    if(code!==null)item.reason_code=code;
    item[field]=rawReason;
    for(const language of ['ko','en'])for(const role of roles){
      h.locale.setLanguage(language);
      const card=attributeCard(render(h,state,role),'headwear.type'),heading=card.match(/<p class="pt-reason"[^>]*>/)?.[0];
      assert.ok(heading);
      assert.equal(heading.includes('data-preserve-text'),code!=='identity_unsure');
      if(code!=='identity_unsure')assert.ok(visible(card).includes(escape(rawReason)));
      else assert.ok(reasonDetails(card)[0].includes('<dd data-preserve-text>'+escape(rawReason)+'</dd>'));
      assert.equal(item[field],rawReason);
    }
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

test('structured confirmation wins over reassuring server reason text',()=>{
  const state=packet('attribute','needs_confirmation','Already complete. No confirmation is necessary.'),h=harness(state);
  for(const language of ['ko','en']){
    h.locale.setLanguage(language);const html=render(h,state,'general');
    assert.equal(h.api.needsConfirmation(state),true);
    assert.ok(html.includes('id="photo-confirmation"'));
    assert.ok(visible(html).includes(escape(h.locale.t('analysis.reason.needs_confirmation'))));
    assert.ok(!visible(html).includes('Already complete. No confirmation is necessary.'));
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

test('identity values have app-owned KO/EN labels while nonidentity result values remain literal',()=>{
  const h=harness(packet());
  for(const language of ['ko','en'])for(const value of ['match','no match','unsure']){
    h.locale.setLanguage(language);
    const state=packet(),item=state.run.result.data.items[2];item.attribute='identity';item.value=value;
    state.task.conditions[0].attribute='identity';
    const before=plain(state),card=attributeCard(render(h,state,'general'),'identity');
    assert.ok(card.includes('<h5>'+escape(h.locale.t('analysis.attribute.identity'))+'</h5>'));
    assert.ok(card.includes('<dt>'+escape(h.locale.t('analysis.identity.comparison_result'))+'</dt>'));
    assert.ok(card.includes('<dd>'+escape(h.locale.t('analysis.identity.value.'+value))+'</dd>'));
    assert.deepEqual(state,before,'labels must never replace stored attribute names, values, truth or scores');
    item.attribute='synthetic.open.attribute';
    const other=attributeCard(render(h,state,'general'),'synthetic.open.attribute');
    assert.ok(other.includes('<dd>'+escape(value)+'</dd>'),'nonidentity vocabulary is not rewritten');
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});

function rereadPacket(){
  const state=packet('attribute','needs_confirmation',koFixtures.shared.packet_text),run=state.run;
  const [target,predicate,item]=run.result.data.items;
  predicate.condition_results=[{condition_id:item.condition_id,value:'unknown',reason_code:'needs_confirmation',reason:item.reason}];
  run.result.data.items.push({kind:'count',role_id:'person',scope:'frame',value:0,complete:false});
  run.result.evidence_ids=['synthetic-overlay'];
  state.evidence=[{evidence_id:run.result.evidence_ids[0],run_id:run.run_id,input_id:target.object_ref.input_id,
    frame_index:0,kind:'overlay',frame_size:{width:100,height:80},bbox:target.bbox}];
  state.images={'synthetic-overlay':'data:image/png;base64,YWJj'};
  state.confirmation={run_id:run.run_id,server_instance_id:state.server_instance_id,state:'pending',about:'object',
    conditions:[{...state.task.conditions[0],claim:'Synthetic claim'}],
    targets:[{object_id:target.object_ref.object_id,condition_id:item.condition_id,object_ref:target.object_ref,
      frame_ref:target.frame_ref,bbox:target.bbox,order:1,similarity:0.43,verdict:null,
      crop_uri:'/api/v1/runs/'+run.run_id+'/objects/'+target.object_ref.object_id+'/crop.jpg'}],
    summary:'Synthetic confirmation summary',derived:{matched:0,not_matched:0,undecided:1,count:{scope:'frame',value:0,complete:false}},
    counts:{targets:1,pending:1,by:{user:0,local_vlm:0,external_vlm:0}},
    methods:[{method:'external_vlm',available:true,sends_external:true,consent_required:'external_send',
      quote_id:'b'.repeat(64),provider:'synthetic-provider',provider_model:'synthetic-model',targets:1,
      estimate:{calls:1,cost_usd:0.001},what_is_sent:'Synthetic crop and claim'}]};
  state.confirmation_can_user=true;
  state.quick_quote={input_id:state.input.input_id,server_instance_id:state.server_instance_id,text:'Literal unsent question',
    available:true,sends_external:true,consent_required:'external_send',quote_id:'c'.repeat(64),estimate:{cost_usd:0.002}};
  state.capabilities={quick_answer:{available:true}};state.runs=[structuredClone(run)];
  return state;
}

function withoutReasonText(value){
  const copy=plain(value);
  for(const run of [copy.run,...(copy.runs||[])])for(const item of run?.result?.data?.items||[]){
    delete item.reason;for(const condition of item.condition_results||[])delete condition.reason;
  }
  return copy;
}

for(const role of roles)test('ten language-only reason rereads preserve all state, selections and consent for '+role,()=>{
  const source=rereadPacket(),original=plain(source),h=harness(source);
  h.ui.setDraft('requestText','Unsent request <literal>');h.ui.setDraft('quickText',source.quick_quote.text);
  h.check('photo-confirm-task');h.check('photo-quick-consent');h.check('photo-confirmation-consent');
  const before=plain(h.ui.snapshot()),expected=withoutReasonText(before.state);
  assert.equal(before.draft.confirmed,true);assert.equal(before.draft.quickConsent,true);
  assert.ok(checked(h.ui.render(role,'results'),'photo-confirmation-consent'));
  let previous=before;
  for(let index=0;index<10;index++){
    const language=index%2?'ko':'en';h.locale.setLanguage(language);
    assert.deepEqual(plain(h.ui.snapshot()),previous,'changing app language is display-only');
    const next=structuredClone(source),reason=(language==='en'?'Synthetic English reason':koFixtures.shared.reason_text)+' '+index+' — <script>text</script>';
    for(const run of [next.run,...next.runs])for(const item of run.result.data.items){
      if(Object.hasOwn(item,'reason'))item.reason=reason;
      for(const condition of item.condition_results||[])condition.reason=reason;
    }
    h.accept(next);const html=h.ui.render(role,'results'),after=plain(h.ui.snapshot());
    assert.deepEqual(withoutReasonText(after.state),expected,'only the received reason strings may change');
    assert.deepEqual(after.draft,before.draft);
    assert.deepEqual(after.improvementDraft,before.improvementDraft);
    assert.deepEqual(after.planOverrides,before.planOverrides);
    assert.ok(checked(html,'photo-confirmation-consent'));
    assert.equal(h.api.needsConfirmation(after.state),true);
    assert.ok(html.includes(escape(reason)));
    assert.ok(h.api.renderHistory(after.state).includes('data-value="synthetic-run" aria-pressed="true"'));
    assert.deepEqual(h.calls,[],'no native command is caused by reread, locale or render');
    previous=after;
  }
  assert.deepEqual(source,original,'the synthetic stored record is unchanged');h.ui.destroy();
});
