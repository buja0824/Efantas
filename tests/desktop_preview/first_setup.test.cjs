
const koFixtures = require('./fixtures/ko/first_setup.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const ui=require('../../deploy/ops_web/static/desktop/first-setup.js');
const state={status:'ready',message:koFixtures.shared.message,can_prepare:true,busy:false,next:'detector',features:{count_and_find:false},items:[
  {id:'detector',title:koFixtures.shared.title,required:true,state:'missing',needed_for:koFixtures.shared.needed_for,model:{card_id:'hf:test/model',license:'unknown',commercial_use:'unknown'},how:{kind:'deploy'}},
  {id:'plate_detector',title:koFixtures.shared.title_2,required:false,state:'missing',needed_for:koFixtures.shared.needed_for_2,model:{card_id:'hf:test/plate',checked_revision:'checkrev',revision:'actualrev',revision_matches_checked:false},how:{kind:'download'}}]};
test('required versus optional, unverified license and consent before download',()=>{
  const html=ui.render(state);assert.match(html,new RegExp(koFixtures.required_versus_optional_unverified_license_and_consent.pattern));assert.match(html,new RegExp(koFixtures.required_versus_optional_unverified_license_and_consent.pattern_2));assert.match(html,new RegExp(koFixtures.required_versus_optional_unverified_license_and_consent.pattern_3));
  assert.match(html,/data-first-setup="download" disabled/);assert.match(html,new RegExp(koFixtures.required_versus_optional_unverified_license_and_consent.pattern_4));
  assert.doesNotMatch(html,/<progress|取消|準備/);
});
test('explicit consent enables download and server busy disables it',()=>{
  const html=ui.render(state,'general',false,{plate_detector:true});assert.match(html,/data-first-setup="download" data-item/);
  assert.match(ui.render({...state,busy:true},'general',false,{plate_detector:true}),/data-first-setup="download" disabled/);
});
test('advanced role shows revisions while all roles see license and limits',()=>{
  assert.match(ui.render(state,'researcher'),/checkrev/);assert.match(ui.render(state,'developer'),/actualrev/);
  assert.doesNotMatch(ui.render(state,'beginner'),/checkrev/);assert.match(ui.render(state,'beginner'),new RegExp(koFixtures.advanced_role_shows_revisions_while_all_roles.pattern));
});
test('API preparation notes are expert-only while user notes stay visible for every role',()=>{
  const row={...state.items[1],note:koFixtures.api_preparation_notes_are_expert_only_while.note,how:{kind:'download',note:koFixtures.api_preparation_notes_are_expert_only_while.note_2}};
  for(const role of ['beginner','general','developer','researcher']){
    const html=ui.render({...state,items:[row]},role);
    assert.ok(html.includes(koFixtures.api_preparation_notes_are_expert_only_while.includes_text));
    assert.equal(html.includes(koFixtures.api_preparation_notes_are_expert_only_while.includes_text_2),['developer','researcher'].includes(role));
    assert.ok(!html.includes('<script>technical</script>'));
    assert.match(html,/data-first-setup="download" disabled/);
  }
});
test('unknown command state never invents percent or cancellation',()=>{
  const html=ui.render({...state,command:{same_server:true},command_state:'interrupted'});
  assert.match(html,new RegExp(koFixtures.unknown_command_state_never_invents_percent_or.pattern));assert.match(html,new RegExp(koFixtures.unknown_command_state_never_invents_percent_or.pattern_2));assert.doesNotMatch(html,/<progress|data-first-setup="cancel"/);
});
test('server text is escaped',()=>assert.match(ui.render({...state,message:'<img src=x onerror=alert(1)>'}),/&lt;img/));
test('download progress and cancel appear only when the server reports them',()=>{
  const cmd={command_id:'cmd_fixture',item:'plate_detector',same_server:true};
  const quiet=ui.render({...state,command:cmd,command_state:'started',progress:null,can_cancel:false});
  assert.doesNotMatch(quiet,/<progress/);assert.doesNotMatch(quiet,/data-first-setup="cancel"/);
  const p={phase:'downloading',bytes_done:4e8,bytes_total:1e9,percent:40,files_done:1,files_total:3,rate_bytes_per_s:5e7,eta_s:90,cancellable:true,cancel_requested:false};
  const busy=ui.render({...state,command:cmd,command_state:'started',progress:p,can_cancel:true});
  assert.match(busy,/<progress max="100" value="40.0"/);assert.match(busy,/400\.0 MB \/ 1000\.0 MB/);assert.match(busy,new RegExp(koFixtures.download_progress_and_cancel_appear_only_when.pattern));
  assert.match(busy,/data-first-setup="cancel"/);
  const asked=ui.render({...state,command:cmd,command_state:'started',progress:{...p,cancel_requested:true},can_cancel:false});
  assert.match(asked,new RegExp(koFixtures.download_progress_and_cancel_appear_only_when.pattern_2));assert.doesNotMatch(asked,/data-first-setup="cancel"/);
  assert.match(ui.render({...state,last_result:{item:'plate_detector',state:'cancelled'}}),new RegExp(koFixtures.download_progress_and_cancel_appear_only_when.pattern_3));
  assert.match(ui.render({...state,command:cmd,command_state:'started',progress:{...p,phase:'checking',cancellable:false},can_cancel:false}),new RegExp(koFixtures.download_progress_and_cancel_appear_only_when.pattern_4));
});
test('deployment waits for environment while optional downloads remain available',()=>{
  const waiting=ui.render({...state,can_deploy:false,deploy_blocker:koFixtures.deployment_waits_for_environment_while_optional_downloads.deploy_blocker},'general',false,{plate_detector:true});
  assert.match(waiting,/data-first-setup="deploy" disabled/);
  assert.match(waiting,new RegExp(koFixtures.deployment_waits_for_environment_while_optional_downloads.pattern));
  assert.match(waiting,/data-first-setup="download" data-item/);
  const ready=ui.render({...state,can_deploy:true,deploy_blocker:''});
  assert.doesNotMatch(ready,/data-first-setup="deploy" disabled/);
});

test('preparation stays readable before connection and on an older server',()=>{
  for(const status of ['waiting','unsupported']) {
    const html=ui.render({status,message:koFixtures.preparation_stays_readable_before_connection_and_on.message});
    assert.match(html,/class="page-heading"/);assert.match(html,new RegExp(koFixtures.preparation_stays_readable_before_connection_and_on.pattern));
    assert.match(html,/data-first-setup="refresh"/);
    assert.equal(ui.render({status},'general',true), '');
  }
});
test('optional person relinking displays direct model metadata without a registry lookup',()=>{
  const row={id:'person_reid',title:koFixtures.optional_person_relinking_displays_direct_model_metadata.title,required:false,state:'missing',note:koFixtures.optional_person_relinking_displays_direct_model_metadata.note,model:{license:'apache-2.0',commercial_use:'allowed',size_mb:9.6,source:'https://github.com/openvinotoolkit/open_model_zoo'},how:{kind:'download'}};
  const html=ui.render({...state,features:{person_relink:false},items:[row]},'beginner');
  assert.match(html,new RegExp(koFixtures.optional_person_relinking_displays_direct_model_metadata.pattern));
  assert.match(html,/apache-2.0/);assert.match(html,/9.6 MB/);assert.match(html,new RegExp(koFixtures.optional_person_relinking_displays_direct_model_metadata.pattern_2));
  assert.match(html,new RegExp(koFixtures.optional_person_relinking_displays_direct_model_metadata.pattern_3));assert.match(html,/data-first-setup="download" disabled/);
  assert.match(ui.render({...state,items:[row]},'general',false,{person_reid:true}),/data-first-setup="download" data-item="person_reid"/);
});
