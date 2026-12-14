'use strict';
const koFixtures = require('./fixtures/ko/language_summary.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data),plain=value=>JSON.parse(JSON.stringify(value));
function harness(state){
  const calls=[],handlers={},container={contains:()=>true,querySelectorAll:()=>[],addEventListener:(name,fn)=>handlers[name]=fn};
  const root=vm.createContext({Intl,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},
    document:{querySelectorAll:()=>[],getElementById:id=>id==='photo-tasks-view'?container:null,addEventListener(){},removeEventListener(){},dispatchEvent(){}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(base,name),'utf8'),root,{filename:name});
  const bridge={};for(const name of ['startRun','cancelRun','submitTextWithProfile','startQuickAnswer'])bridge[name]=(...args)=>calls.push([name,...args]);
  const api=root.EfantasPhotoTasks,ui=api.create(bridge),accept=value=>ui.accept(structuredClone(value));accept(state);ui.render('researcher','results');ui.afterRender();
  return {ui,api,locale:root.EfantasLocale,calls,accept,consent(){handlers.change({target:{id:'photo-quick-consent',checked:true,dataset:{}}});}};
}
function ready(){
  const quote=data('quick_answers.quote'),run=data('runs.succeeded').run;quote.input_id=run.input_ids[0];
  return {connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:quote.server_instance_id,
    input:{input_id:quote.input_id,kind:'image'},capabilities:{quick_answer:{available:true},interpretation:{generated_text_language:'request'}},
    run,runs:[structuredClone(run)],selected_run_id:run.run_id,quick_quote:quote};
}
for(const role of ['beginner','general','developer','researcher'])test('generated-language notice is advisory and appears once per request view for '+role,()=>{
  const state=ready(),h=harness(state);h.ui.setDraft('requestText',koFixtures.shared.set_draft_text);h.ui.setDraft('llmProfile','local');
  h.ui.setDraft('quickText',state.quick_quote.text);h.consent();h.ui.action('compose-step','request');
  const before=plain(h.ui.snapshot());
  for(const policy of ['request','source'])for(const language of ['ko','en']){
    const next=structuredClone(state);next.capabilities.interpretation.generated_text_language=policy;
    h.locale.setLanguage(language);h.accept(next);h.ui.action('compose-step','request');
    for(const view of ['compose','all']){
      const html=h.ui.render(role,view);
      assert.equal((html.match(/data-generated-text-language=/g)||[]).length,1);
      assert.ok(html.includes('data-generated-text-language="'+policy+'"'));
      const key='analysis.llm.generated_language.'+policy;
      assert.ok(html.includes(h.locale.t(key)));
      assert.match(html,/<details data-photo-disclosure="generated-text-language" data-preserve-open>/);
      assert.ok(html.includes(h.locale.t('analysis.llm.generated_language.limits')));
    }
    const after=plain(h.ui.snapshot());assert.deepEqual(after.draft,before.draft);
    assert.deepEqual(after.state.run,before.state.run);assert.deepEqual(after.state.quick_quote,before.state.quick_quote);
    assert.equal(after.state.selected_run_id,before.state.selected_run_id);assert.deepEqual(h.calls,[]);
  }
  assert.equal(state.capabilities.interpretation.generated_text_language,'request');h.ui.destroy();
});
test('missing, unknown or malformed language capability does not guess a policy or change profile support',()=>{
  const h=harness(ready());
  for(const interpretation of [undefined,null,{},[],{generated_text_language:null},{generated_text_language:'auto'},
    {generated_text_language:['request']},{generated_text_language:{value:'request'}},{generated_text_language:'<script>request</script>'}]){
    const caps={sample_mode:true,interpretation};
    assert.equal(h.api.renderGeneratedLanguageNotice(caps),'');
    const without=structuredClone(caps);if(without.interpretation&&typeof without.interpretation==='object')delete without.interpretation.generated_text_language;
    assert.deepEqual(plain(h.api.interpretationProfiles(caps)),plain(h.api.interpretationProfiles(without)));
  }
  assert.deepEqual(h.calls,[]);h.ui.destroy();
});
for(const role of ['beginner','general','developer','researcher'])test('server7 summary reread changes display only for '+role,()=>{
  const state=ready(),h=harness(state);h.ui.setDraft('requestText',koFixtures.shared.set_draft_text_2);h.ui.setDraft('quickText',state.quick_quote.text);h.consent();
  const before=plain(h.ui.snapshot()),groups=plain(h.api.resultGroups(before.state.run));
  assert.ok(h.ui.render(role,'results').includes(koFixtures.shared.includes_text));
  const next=structuredClone(state);next.run.result.summary='Counted 9 people in one photo. Accuracy has not been measured.';next.runs=[structuredClone(next.run)];
  h.locale.setLanguage('en');h.accept(next);
  assert.ok(h.ui.render(role,'results').includes(next.run.result.summary));
  assert.ok(h.api.renderHistory(h.ui.snapshot().state).includes('data-value="'+state.run.run_id+'" aria-pressed="true"'));
  const after=plain(h.ui.snapshot());assert.deepEqual(plain(h.api.resultGroups(after.state.run)),groups);
  assert.deepEqual(after.state.run.result.data,before.state.run.result.data);assert.equal(after.state.run.result.complete,before.state.run.result.complete);
  for(const key of ['run_id','task_id','plan_id','plan_revision','plan_sha256','command_id','state'])assert.deepEqual(after.state.run[key],before.state.run[key]);
  assert.deepEqual(after.draft,before.draft);assert.equal(after.draft.quickConsent,true);
  assert.equal(after.state.selected_run_id,before.state.selected_run_id);assert.equal(after.state.pending_command,before.state.pending_command);
  assert.deepEqual(after.state.quick_quote,before.state.quick_quote);assert.deepEqual(h.calls,[]);
  assert.equal(state.run.result.summary,before.state.run.result.summary);h.ui.destroy();
});
test('historical untranslated summary is kept and escaped in English',()=>{
  const state=ready();state.run.result.summary=koFixtures.historical_untranslated_summary_is_kept_and_escaped.summary;state.runs=[structuredClone(state.run)];
  const h=harness(state);h.locale.setLanguage('en');
  for(const html of [h.ui.render('researcher','results'),h.api.renderHistory(h.ui.snapshot().state)]){
    assert.ok(html.includes(koFixtures.historical_untranslated_summary_is_kept_and_escaped.includes_text));assert.ok(!html.includes(koFixtures.historical_untranslated_summary_is_kept_and_escaped.includes_text_2));
  }
  assert.equal(h.ui.snapshot().state.run.result.summary,state.run.result.summary);assert.deepEqual(h.calls,[]);h.ui.destroy();
});
test('confirmation and partial counts use structured codes even if summary sounds complete',()=>{
  const state=ready(),ref=state.run.result.data.items.find(i=>i.kind==='detection').object_ref;
  state.run.result.complete=false;state.run.result.data.items.find(i=>i.kind==='count').complete=false;
  state.run.result.data.items.push({kind:'attribute',object_ref:ref,attribute:'state',condition_id:'parked',truth:'unknown',reason_code:'needs_confirmation'});
  state.run.result.summary='All results are complete. No further confirmation is needed.';
  const h=harness(state);h.locale.setLanguage('en');
  assert.equal(h.api.needsConfirmation(state),true);const result=h.api.renderResult(state);
  assert.ok(result.includes(h.locale.t('analysis.count.not_final')));assert.ok(result.includes(h.locale.t('analysis.results.partial')));
  assert.equal(h.ui.snapshot().state.run.result.complete,false);assert.deepEqual(h.calls,[]);h.ui.destroy();
});
