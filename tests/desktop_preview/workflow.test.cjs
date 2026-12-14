
const koFixtures = require('./fixtures/ko/workflow.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const flow=require('../../deploy/ops_web/static/desktop/workflow.js');
test('photo workflow uses its own run and events even when legacy search is disconnected',()=>{
  const html=flow.progress({state:{connected:false},photo:{connection:'ready',phase:'result',run:{state:'succeeded',run_id:'photo-run'},events:[{node_id:'count',state:'succeeded',info:'<zero>'},{state:'succeeded',info:{count:0}}]}},'photo-tasks');
  assert.ok(html.includes(koFixtures.photo_workflow_uses_its_own_run_and.includes_text));
  assert.ok(html.includes('photo-run'));
  assert.ok(html.includes('&lt;zero&gt;'));
  assert.ok(html.includes('&quot;count&quot;:0'));
  assert.ok(!html.includes('[object Object]'));
  assert.ok(!html.includes(koFixtures.photo_workflow_uses_its_own_run_and.includes_text_2));
  assert.ok(!html.includes(koFixtures.photo_workflow_uses_its_own_run_and.includes_text_3));
  assert.ok(!html.includes(koFixtures.photo_workflow_uses_its_own_run_and.includes_text_4));
});
test('photo guidance distinguishes stale records, unsupported servers and unresolved commands',()=>{
  const progress=photo=>flow.progress({photo},'photo-tasks');
  assert.ok(progress({connection:'error',run:{state:'running'}}).includes(koFixtures.photo_guidance_distinguishes_stale_records_unsupported_servers.includes_text));
  assert.ok(progress({connection:'ready',supported:false}).includes(koFixtures.photo_guidance_distinguishes_stale_records_unsupported_servers.includes_text_2));
  assert.ok(progress({connection:'ready',pending_command:{}}).includes(koFixtures.photo_guidance_distinguishes_stale_records_unsupported_servers.includes_text_3));
  assert.ok(progress({connection:'ready',readiness:{state:'needs_setup'}}).includes(koFixtures.photo_guidance_distinguishes_stale_records_unsupported_servers.includes_text_4));
});
function context() {return {mode:'general',flags:{},state:{connected:true,task:{id:'query',status:'running'},events:[{reviewed:false}]},
  config:{status:'ready',deviceStatus:'ready',value:{requested:{revision:'r',query:'query',aux:'auto'},
    device:{revision:'r',synced:true,chain:null,query:{usable:true}},runner:{revision:'r',query:'query',aux:'auto',state:'running',restart:false,stale:false}}}};}
test('pending request takes precedence over results and disconnection and names its own destination',()=>{
  const c=context();c.state.connected=false;c.commands=[{action:'deploy',unresolved:true,message:'<keep waiting>'}];
  assert.equal(flow.next(c).id,'pending');assert.equal(flow.next(c).route,'models');
  const html=flow.home(c);assert.ok(html.includes('&lt;keep waiting&gt;'));assert.ok(!html.includes('<keep waiting>'));
  c.commands=[{action:'register_model',unresolved:true}];assert.equal(flow.next(c).route,'models');
  c.commands=[{kind:'promotion',busy:true}];assert.equal(flow.next(c).route,'models');
});
test('read failures and cached success cannot turn into restart or result advice',()=>{
  for(const key of ['status','deviceStatus']){const c=context();c.config[key]='unavailable';assert.equal(flow.next(c).id,'configuration');}
  const c=context();c.config.value.device.query.usable=false;assert.equal(flow.next(c).id,'configuration');
  c.state.connected=false;assert.equal(flow.next(c).id,'connection');assert.equal(flow.next(c).route,null);
});
test('storage differences and unknown liveness precede any restart suggestion',()=>{
  const c=context();c.flags.restart=true;c.config.value.device.revision='other';c.config.value.device.synced=false;
  assert.equal(flow.next(c).id,'storage');assert.equal(flow.next(c).route,'configuration');
  c.config.value.device.revision='r';c.config.value.device.synced=true;c.config.value.runner.state='unknown';
  assert.equal(flow.next(c).id,'observation');
});
test('restart destination follows native capability, never the presentation role',()=>{
  const c=context();c.config.value.runner.revision='old';
  for(const mode of ['beginner','general','developer','researcher']){c.mode=mode;assert.equal(flow.next(c).route,'configuration');}
  c.flags.restart=true;assert.equal(flow.next(c).route,'search');
  c.config.value.runner.revision='r';c.config.value.runner.state='stopped';assert.equal(flow.next(c).id,'restart');
});
test('mixed query snapshots, missing comparisons and stopped server status are not treated as ready',()=>{
  const c=context();c.config.value.requested.query='other';assert.equal(flow.next(c).id,'query');
  c.config.value.requested.query='query';c.config.value.runner.aux='';assert.equal(flow.next(c).id,'records');
  c.config.value.runner.aux='auto';c.state.task.status='stopped';assert.equal(flow.next(c).id,'records');
});
test('preparing and error states show execution instead of proposing another change',()=>{
  const c=context();c.state.task.status='deploying';assert.equal(flow.next(c).id,'preparing');
  c.state.task.status='error';assert.equal(flow.next(c).id,'error');
  c.state.task=null;const next=flow.next(c);assert.equal(next.id,'no-search');assert.match(next.detail,new RegExp(koFixtures.preparing_and_error_states_show_execution_instead.pattern));
});
test('matching records choose purpose-specific followup and preserve zero pending results',()=>{
  const c=context();assert.equal(flow.next(c).id,'results');
  c.state.events[0].reviewed=true;assert.equal(flow.next(c).id,'watch');
  c.mode='developer';assert.equal(flow.next(c).id,'models');
  c.mode='researcher';assert.equal(flow.next(c).id,'evidence');
});
test('all nine native capabilities remain visible and missing ones are not enabled by role changes',()=>{
  const flags=flow.capabilities({deployControl:{},restartControl:{},feedbackApi:{}});
  assert.equal(flow.connectionLabel(flags),koFixtures.all_nine_native_capabilities_remain_visible_and.expected);
  assert.equal(flags.edit,false);assert.equal(flags.restore,false);
  const c=context();c.flags=flags;c.mode='developer';const html=flow.home(c);
  assert.equal((html.match(new RegExp(koFixtures.all_nine_native_capabilities_remain_visible_and.pattern, "g"))||[]).length,3);assert.equal((html.match(new RegExp(koFixtures.all_nine_native_capabilities_remain_visible_and.pattern_2, "g"))||[]).length,6);
});
test('trails mark location only, remain navigation links and do not offer write actions',()=>{
  const c=context();c.mode='developer';const html=flow.trail(c,'chain')+flow.progress(c,'chain');
  assert.equal((html.match(/aria-current="step"/g)||[]).length,0);assert.ok(html.includes('href="#configuration"'));
  assert.ok(!html.includes('data-action='));assert.ok(!html.includes(koFixtures.trails_mark_location_only_remain_navigation_links.includes_text));
  c.mode='researcher';assert.deepEqual(flow.path(c),['domains','models','chain','configuration','search','monitor','results']);
});
test('sample sessions are labelled as practice and never use production state advice',()=>{
  const c=context();c.sample='restore';assert.equal(flow.next(c).id,'sample');assert.equal(flow.path(c).length,7);
  assert.equal(flow.connectionLabel({},'search'),koFixtures.sample_sessions_are_labelled_as_practice_and.expected);assert.ok(!flow.home(c).includes('workflow-capabilities'));
});

test('first search and pending search use the dedicated native capability',()=>{
 const c=context();c.state.task=null;c.flags.search=true;assert.equal(flow.next(c).route,'progress');
 c.commands=[{action:'start_search',unresolved:true}];assert.equal(flow.next(c).id,'pending');assert.equal(flow.next(c).route,'search');
});

test('bottom pane reports work without duplicating navigation or cached running state',()=>{
 const c=context();c.state.task.request='<private request>';c.state.task.matches=0;
 let html=flow.progress(c,'models');assert.ok(html.includes(koFixtures.bottom_pane_reports_work_without_duplicating_navigation.includes_text));assert.ok(html.includes(koFixtures.bottom_pane_reports_work_without_duplicating_navigation.includes_text_2));assert.ok(html.includes('&lt;private request&gt;'));assert.ok(!html.includes('<a '));assert.ok(!html.includes('progress-steps'));
 c.state.connected=false;html=flow.progress(c,'models');assert.ok(!html.includes(koFixtures.bottom_pane_reports_work_without_duplicating_navigation.includes_text));assert.ok(html.includes(koFixtures.bottom_pane_reports_work_without_duplicating_navigation.includes_text_3));
});


test('new workspace panes keep common run advice and jump to the matching task stage',()=>{
 const ready={connection:'ready',supported:true,phase:'plan',plan:{plan_id:'p'}};
 for(const route of ['photo-tasks','activity','analysis-results','task-models','identity','references']){
  const html=flow.progress({photo:ready,state:{connected:false}},route);
  assert.match(html,/data-photo-summary/);assert.match(html,/data-work-section="plan"/);
  assert.doesNotMatch(html,new RegExp(koFixtures.new_workspace_panes_keep_common_run_advice.pattern));
 }
 assert.match(flow.progress({photo:{...ready,connection:'error'}},'activity'),/href="#connections"/);
 assert.match(flow.progress({photo:{...ready,run:{run_id:'r',state:'running'}}},'photo-tasks'),/href="#activity"/);
 assert.match(flow.progress({photo:{...ready,run:{run_id:'r',state:'succeeded'}}},'activity'),/href="#analysis-results"/);
});


test('API home guidance follows common analysis while explicit sample practice keeps legacy guidance',()=>{
 assert.match(flow.progress({photo:{connection:'ready',supported:true,phase:'request'},state:{connected:true},sample:false},'home'),/data-photo-summary/);
 assert.doesNotMatch(flow.progress({photo:{connection:'ready',phase:'request'},state:{connected:true},sample:true},'home'),/data-photo-summary/);
});
