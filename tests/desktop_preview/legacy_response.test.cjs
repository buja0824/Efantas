'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const fixture=require('./fixtures/ko/legacy_response.test.json');
const searchRows=[['crashed',true],['pending',true],['restarted',false],['ended',false]]
  .map(([name,recovering])=>[fixture.search_rows[name].message,fixture.search_rows[name].stage,recovering]);
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const plain=value=>JSON.parse(JSON.stringify(value));
const invalidCodes=[undefined,null,'','future','constructor',false,0,[],{},['ready'],{code:'ready'}];
function harness(){
  const root=vm.createContext({Intl,Date,console});
  const modules={};
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','capability.js','feedback.js','operations.js','api-data.js','lifecycle.js','photo-tasks.js','assistant.js']){
    root.module={exports:{}};
    vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),root,{filename:file});
    modules[file]=root.module.exports;
  }
  return {root,locale:root.EfantasLocale,operations:modules['operations.js'],api:modules['api-data.js'],lifecycle:modules['lifecycle.js'],photo:modules['photo-tasks.js'],assistant:modules['assistant.js']};
}
const candidatePacket=extra=>({configured:true,enabled:false,compound:false,runner_mode:'off',attached:null,
  candidate:{configured:true,ok:false,error:fixture.candidate_unapproved,...extra}});
const reasons={unapproved:'device_operations.the_candidate_has_no_approval_record',generic:'device_operations.the_server_could_not_verify_the_candidate_file_and'};
const escape=value=>value.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

test('candidate code presence stays authoritative and private exceptions stay out of stored and rendered state',()=>{
  const h=harness();
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);
    for(const [extra,key] of [[{},reasons.unapproved],[{error_code:'candidate_unapproved'},reasons.unapproved],...invalidCodes.map(error_code=>[{error_code},reasons.generic])]){
      const packet=candidatePacket(extra),before=JSON.stringify(packet),value=h.operations.normalizeAux(packet);
      assert.equal(value.candidate.appReasonKey,key);
      assert.equal(value.candidate.reason,h.locale.t(key));
      assert.equal(value.candidate.ok,false);
      assert.doesNotMatch(JSON.stringify(value),/private-do-not-store|ValueError/);
      const html=h.operations.render({aux:{status:'ready',value,updatedAt:null},policy:{status:'loading',value:null,updatedAt:null}},null,true,{aux:true});
      assert.doesNotMatch(html,/private-do-not-store|ValueError/);
      assert.equal(JSON.stringify(packet),before);
    }
  }
});

test('search compatibility rewrites remain fixed across UI languages and only absent codes consult historical prose',()=>{
  const h=harness();
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);
    for(const [message,stage,recovering] of searchRows){
      const packet={status:'running',message},before=JSON.stringify(packet);
      assert.equal(h.api.searchPresentation(packet).stage,stage);
      assert.equal(h.api.searchPresentation(packet).recovering,recovering);
      for(const message_code of invalidCodes){
        const coded={...packet,message_code},result=h.api.searchPresentation(coded);
        assert.equal(result.stage,message);assert.equal(result.recovering,false);
        assert.equal(Object.hasOwn(coded,'message_code'),true);
      }
      for(const message_code of ['runner_crashed_recovering','runner_restart_pending']){
        const result=h.api.searchPresentation({...packet,message_code});
        assert.equal(result.stage,message);assert.equal(result.recovering,true);
        assert.equal(h.api.searchPresentation({...packet,status:'ended',message_code}).recovering,false);
      }
      assert.equal(JSON.stringify(packet),before);
    }
  }
});

test('lifecycle compatibility cannot grant actions, mutate packets, or override a present code',()=>{
  const h=harness(),calls=[],bridge={requestStop:()=>calls.push('stop'),cancelPreparation:()=>calls.push('cancel'),requestCancelDeployment:()=>calls.push('deploy')};
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);
    for(const extra of [{},...invalidCodes.map(status_message_code=>({status_message_code})),{status_message_code:'runner_restart_pending'}]){
      const packet={status:'running',status_message:fixture.search_rows.crashed.message,can_stop:false,can_cancel:false,can_cancel_deploy:false,...extra};
      const before=JSON.stringify(packet),view=h.lifecycle.viewState(packet,{},'#search');
      const recovering=!Object.hasOwn(extra,'status_message_code')||extra.status_message_code==='runner_restart_pending';
      assert.equal(view.status,h.locale.t(recovering?'lifecycle.recovering':'lifecycle.legacy.running'));
      for(const action of ['stop','cancel','deploy'])h.lifecycle.dispatch(action,view,bridge,{});
      assert.equal(view.canStop,false);assert.equal(view.canCancel,false);assert.equal(view.canCancelDeploy,false);
      assert.equal(JSON.stringify(packet),before);
    }
  }
  assert.deepEqual(calls,[]);
});

test('plan facts bind ID and revision and never derive an exclusion reason from counts or historical prose',()=>{
  const h=harness(),quality={scope:fixture.scope},plan={plan_id:'plan-fixture',plan_revision:4};
  const malformed=[undefined,null,false,0,'future',[],{}, {...plan}, {...plan,excluded_references:0},
    {...plan,excluded_references:true},{...plan,excluded_references:1.5},{...plan,excluded_references:'12'},
    {...plan,excluded_references:-1},{...plan,plan_id:'other',excluded_references:12},
    {...plan,plan_revision:3,excluded_references:12},{...plan,plan_revision:'4',excluded_references:12}];
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);
    const before=JSON.stringify({quality,plan});
    const legacy=h.photo.renderCollectedExclusion(quality,plan,{});
    assert.ok(legacy.includes(escape(fixture.statement)));
    assert.ok(legacy.includes(h.locale.t('analysis.identity.exclusion_unknown_note')));
    for(const plan_facts of malformed)assert.equal(h.photo.renderCollectedExclusion(quality,plan,{plan_facts}),'');
    for(const excluded_by of [undefined,...invalidCodes,'collect_enabled','collected_realtime_enabled']){
      const context={plan_facts:{...plan,excluded_references:12,excluded_by}},snapshot=JSON.stringify(context);
      const html=h.photo.renderCollectedExclusion(quality,plan,context);
      const key=excluded_by==='collect_enabled'?'exclusion_collect_note':excluded_by==='collected_realtime_enabled'?'exclusion_note':'exclusion_unknown_note';
      assert.ok(html.includes(h.locale.t('analysis.identity.'+key)),key);
      assert.doesNotMatch(html,/data-photo-action="(?:start-run|confirmation-local|confirmation-external)"/);
      assert.equal(JSON.stringify(context),snapshot);
    }
    assert.equal(JSON.stringify({quality,plan}),before);
  }
});

test('MCP labels require an absent state field for legacy matching and never mutate raw state on language changes',()=>{
  const h=harness();
  for(const language of ['ko','en','ko']){
    h.locale.setLanguage(language);
    for(const [code,mcp] of Object.entries(fixture.mcp)){
      const packet={mcp,mcp_tools:['read_only_tool']},before=JSON.stringify(packet);
      assert.equal(h.assistant.mcpPresentation(packet),h.locale.t('assistant.mcp.'+code));
      for(const mcp_state of invalidCodes)assert.equal(h.assistant.mcpPresentation({...packet,mcp_state}),h.locale.t('assistant.mcp.unknown'));
      for(const mcp_state of ['disconnected','connecting','ready','no_tools','error'])assert.equal(h.assistant.mcpPresentation({...packet,mcp_state}),h.locale.t('assistant.mcp.'+mcp_state));
      assert.equal(JSON.stringify(packet),before);
    }
    for(const mcp of ['',null,[],{},'Read-only connection','constructor'])assert.equal(h.assistant.mcpPresentation({mcp}),h.locale.t('assistant.mcp.unknown'));
  }
});

test('missing, empty, malformed or invalid-pattern compatibility data cannot supply a state or rewrite server text',()=>{
  const h=harness(),original=h.root.EfantasLegacyKorean;
  h.locale.setLanguage('en');
  const message=fixture.search_rows.crashed.message,plan={plan_id:'plan-fixture',plan_revision:4},quality={scope:fixture.scope};
  for(const data of [undefined,null,{},Object.fromEntries(Object.keys(original).map(key=>[key,'']))]){
    h.root.EfantasLegacyKorean=data;
    assert.equal(h.api.searchPresentation({status:'running',message}).recovering,false);
    assert.equal(h.api.searchPresentation({status:'running',message}).stage,message);
    assert.equal(h.lifecycle.viewState({status:'running',status_message:message},{},'#search').status,'Search running');
    assert.equal(h.photo.renderCollectedExclusion(quality,plan,{}),'');
    assert.equal(h.assistant.mcpPresentation({mcp:fixture.mcp.ready}),'Status unavailable');
    assert.notEqual(h.operations.normalizeAux(candidatePacket({})).candidate.appReasonKey,reasons.unapproved);
    assert.equal(h.api.searchPresentation({status:'running',message,message_code:'runner_restart_pending'}).recovering,true);
    assert.equal(h.assistant.mcpPresentation({mcp:fixture.mcp.ready,mcp_state:'ready'}),'Read-only connection');
    assert.match(h.photo.renderCollectedExclusion(quality,plan,{plan_facts:{...plan,excluded_references:12}}),/12/);
  }
  for(const value of [undefined,null,'',0,false,[],{}]){
    h.root.EfantasLegacyKorean={...original,'search.crashed_replacement':value};
    assert.equal(h.api.searchPresentation({status:'running',message}).stage,message);
    h.root.EfantasLegacyKorean={...original,'candidate.unapproved_prefix':value};
    assert.notEqual(h.operations.normalizeAux(candidatePacket({})).candidate.appReasonKey,reasons.unapproved);
    h.root.EfantasLegacyKorean={...original,'mcp.ready':value};
    assert.equal(h.assistant.mcpPresentation({mcp:fixture.mcp.ready}),'Status unavailable');
  }
  for(const key of ['search.recovery_pattern','search.crashed_pattern','plan.collected_exclusion_pattern']){
    h.root.EfantasLegacyKorean={...original,[key]:'['};
    if(key==='search.recovery_pattern'){
      assert.equal(h.api.searchPresentation({status:'running',message}).recovering,false);
      assert.equal(h.lifecycle.viewState({status:'running',status_message:message},{},'#search').status,'Search running');
    }else if(key==='search.crashed_pattern')assert.equal(h.api.searchPresentation({status:'running',message}).stage,message);
    else assert.equal(h.photo.renderCollectedExclusion(quality,plan,{}),'');
  }
});

test('historical metric-key suffix remains a display-only boundary until a structured side is provided',()=>{
  const h=harness(),metrics={[fixture.metric_key]:'unmeasured(judged without the verifier)'},before=plain(metrics);
  h.locale.setLanguage('en');assert.match(h.photo.renderQualityMetrics(metrics),/person:hat=cap \(not\)/);
  h.locale.setLanguage('ko');assert.ok(h.photo.renderQualityMetrics(metrics).includes(fixture.metric_key));
  assert.deepEqual(metrics,before);
});
