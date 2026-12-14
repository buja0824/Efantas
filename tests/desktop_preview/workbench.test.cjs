
const koFixtures = require('./fixtures/ko/workbench.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
const readyPhoto={connection:'ready',supported:true,can_write:true,runs:[]};
const readySetup={status:'ready',items:[{id:'runtime',required:true,state:'ready'},{id:'detector',required:true,state:'ready'}]};

test('every desktop function has a fixed catalog route and clear execution source',()=>{
  const expected=['photo-tasks','activity','analysis-results','preparation','task-models','models','search','progress','monitor','results','chain','configuration','domains','tasks','operations','task-documents','settings','references','identity','experiments','tools','connections'];
  const features=workbench.catalog();assert.deepEqual([...new Set(features.map(f=>f.route))].sort(),expected.sort());
  const html=workbench.renderCatalog();for(const route of expected)assert.ok(html.includes('href="#'+route+'"'),route);
  assert.equal(features.find(f=>f.route==='analysis-results').engine,'analysis');assert.equal(features.find(f=>f.route==='results').engine,'device');
  assert.equal(features.find(f=>f.route==='task-models').engine,'analysis');assert.equal(features.find(f=>f.route==='models').engine,'device');
  features[0].roles.pop();assert.equal(workbench.catalog()[0].roles.length,4);
});
test('all roles can find every function while recommendations change order',()=>{
  for(const mode of ['beginner','general','developer','researcher'])assert.equal(workbench.searchFeatures('',mode).length,22);
  assert.match(workbench.renderCatalog('','developer'),new RegExp(koFixtures.all_roles_can_find_every_function_while.pattern));assert.match(workbench.renderHome({mode:'beginner'}),new RegExp(koFixtures.all_roles_can_find_every_function_while.pattern_2));
  assert.match(workbench.renderHome({mode:'invalid'}),new RegExp(koFixtures.all_roles_can_find_every_function_while.pattern_3));
});
test('keyword search handles aliases and multiple terms without unsupported promises',()=>{
  assert.ok(workbench.searchFeatures('HF').some(f=>f.route==='task-models'));
  assert.ok(workbench.searchFeatures(koFixtures.keyword_search_handles_aliases_and_multiple_terms.search_features_text).some(f=>f.route==='photo-tasks'));
  assert.ok(workbench.searchFeatures('mcp').some(f=>f.route==='task-documents'));
  assert.ok(workbench.searchFeatures(koFixtures.keyword_search_handles_aliases_and_multiple_terms.search_features_text_2).some(f=>f.route==='photo-tasks'));
  assert.match(workbench.renderCatalog(koFixtures.keyword_search_handles_aliases_and_multiple_terms.render_catalog_text),new RegExp(koFixtures.keyword_search_handles_aliases_and_multiple_terms.pattern));
  assert.match(workbench.renderCatalog(''),new RegExp(koFixtures.keyword_search_handles_aliases_and_multiple_terms.pattern_2));
});
test('search values and identifiers escape markup and cannot become route paths',()=>{
  const query='\"><img src=x onerror=1>';
  const html=workbench.renderCatalog(query);assert.match(html,/&quot;&gt;&lt;img/);assert.doesNotMatch(html,/<img|onerror="|href="#"><img/);
  const activity=workbench.renderActivity({photo:{...readyPhoto,run:{run_id:'<script>alert(1)</script>',state:'running'}}});
  assert.match(activity,/&lt;script&gt;/);assert.doesNotMatch(activity,/<script|href="#[^\"]*alert/);
});
test('input cards only navigate and never start capture, downloads, or analysis',()=>{
  const html=workbench.renderHome({photo:readyPhoto,preparation:readySetup});
  const cards=html.match(/class="wb-input-card"[\s\S]*?<\/a>/g);assert.equal(cards.length,4);
  assert.match(html,new RegExp(koFixtures.input_cards_only_navigate_and_never_start.pattern));
  assert.doesNotMatch(html,/data-photo-action|data-first-setup|data-extension-action|<form|<progress|fetch\(/);
  assert.equal((html.match(/href="#photo-tasks" data-route="photo-tasks" class="wb-input-card"/g)||[]).length,4);
  assert.match(html,new RegExp(koFixtures.input_cards_only_navigate_and_never_start.pattern_2));
  assert.match(html,new RegExp(koFixtures.input_cards_only_navigate_and_never_start.pattern_3));
});
test('home requests connection and preparation without inventing readiness',()=>{
  assert.equal(workbench.nextAction({}).route,'connections');
  assert.doesNotMatch(workbench.renderHome({}),new RegExp(koFixtures.home_requests_connection_and_preparation_without_inventing.pattern));
  assert.match(workbench.renderHome({connected:true}),new RegExp(koFixtures.home_requests_connection_and_preparation_without_inventing.pattern_2));assert.doesNotMatch(workbench.renderHome({connected:true}),new RegExp(koFixtures.home_requests_connection_and_preparation_without_inventing.pattern_3));
  assert.match(workbench.preparationSummary({status:'ready',items:[]}).title,new RegExp(koFixtures.home_requests_connection_and_preparation_without_inventing.pattern_4));
  assert.equal(workbench.preparationSummary(readySetup).title,koFixtures.home_requests_connection_and_preparation_without_inventing.expected);
  const incomplete={...readySetup,items:[...readySetup.items,{id:'matcher',required:true,state:'incomplete'}]};
  assert.equal(workbench.preparationSummary(incomplete).title,koFixtures.home_requests_connection_and_preparation_without_inventing.expected_2);
  assert.equal(workbench.nextAction({photo:readyPhoto,preparation:incomplete}).route,'preparation');
  assert.match(workbench.preparationSummary({status:'loading'}).title,new RegExp(koFixtures.home_requests_connection_and_preparation_without_inventing.pattern_5));
});
test('next action respects unresolved commands, readonly, review and server support',()=>{
  assert.equal(workbench.nextAction({photo:{...readyPhoto,pending_session_command:{command_id:'session_cmd'}}}).route,'activity');
  assert.equal(workbench.nextAction({photo:{...readyPhoto,pending_command:{command_id:'cmd'}}}).route,'activity');
  assert.match(workbench.nextAction({photo:{...readyPhoto,can_write:false}}).title,new RegExp(koFixtures.next_action_respects_unresolved_commands_readonly_review.pattern));
  assert.equal(workbench.nextAction({photo:{...readyPhoto,supported:false}}).route,'connections');
  assert.equal(workbench.nextAction({photo:{...readyPhoto,plan:{},plan_confirmed:false}}).action,koFixtures.next_action_respects_unresolved_commands_readonly_review.expected);
  assert.equal(workbench.nextAction({photo:{...readyPhoto,task:{},task_confirmed:false}}).action,koFixtures.next_action_respects_unresolved_commands_readonly_review.expected_2);
  assert.equal(workbench.nextAction({photo:{...readyPhoto,input:{kind:'image'}}}).action,koFixtures.next_action_respects_unresolved_commands_readonly_review.expected_3);
});
test('history counts are deduplicated current records without claiming total detections',()=>{
  const photo={...readyPhoto,run:{run_id:'a',state:'running'},runs:[{run_id:'a',state:'running'},{run_id:'b',state:'succeeded'},{run_id:'c',state:'failed'},{state:'succeeded'}]};
  const html=workbench.renderHome({photo:{state:photo},preparation:readySetup});assert.match(html,new RegExp(koFixtures.history_counts_are_deduplicated_current_records_without.pattern));assert.match(html,new RegExp(koFixtures.history_counts_are_deduplicated_current_records_without.pattern_2));assert.match(html,new RegExp(koFixtures.history_counts_are_deduplicated_current_records_without.pattern_3));
  assert.match(html,new RegExp(koFixtures.history_counts_are_deduplicated_current_records_without.pattern_4));assert.match(html,new RegExp(koFixtures.history_counts_are_deduplicated_current_records_without.pattern_5));
  assert.doesNotMatch(html,new RegExp(koFixtures.history_counts_are_deduplicated_current_records_without.pattern_6));
});
test('activity distinguishes a running analysis, live capture and legacy search',()=>{
  const html=workbench.renderActivity({photo:{...readyPhoto,run:{run_id:'run_1',state:'running'},session:{session_id:'session_1',state:'stalled'}},legacy:{connected:true,task:{status:'running',runId:'legacy_1',request:'private text not needed'}}});
  assert.match(html,new RegExp(koFixtures.activity_distinguishes_a_running_analysis_live_capture.pattern));assert.match(html,/run_1/);assert.match(html,new RegExp(koFixtures.activity_distinguishes_a_running_analysis_live_capture.pattern_2));assert.match(html,/session_1/);assert.match(html,new RegExp(koFixtures.activity_distinguishes_a_running_analysis_live_capture.pattern_3));assert.match(html,/legacy_1/);
  assert.doesNotMatch(html,/private text not needed|<progress|data-photo-action/);
  assert.match(html,new RegExp(koFixtures.activity_distinguishes_a_running_analysis_live_capture.pattern_4));assert.match(html,new RegExp(koFixtures.activity_distinguishes_a_running_analysis_live_capture.pattern_5));
});
test('capture without selected session does not claim no session is running',()=>{
  const html=workbench.renderActivity({photo:readyPhoto});assert.match(html,new RegExp(koFixtures.capture_without_selected_session_does_not_claim.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.capture_without_selected_session_does_not_claim.pattern_2));
});
test('cached active records while disconnected are labeled and never invite live resume',()=>{
  const photo={connection:'unavailable',run:{run_id:'cached',state:'running'}},legacy={connected:false,task:{status:'running'}};
  const home=workbench.renderHome({photo,legacy});assert.doesNotMatch(home,new RegExp(koFixtures.cached_active_records_while_disconnected_are_labeled.pattern));assert.match(home,new RegExp(koFixtures.cached_active_records_while_disconnected_are_labeled.pattern_2));
  assert.match(workbench.renderActivity({photo}),new RegExp(koFixtures.cached_active_records_while_disconnected_are_labeled.pattern_3));
});
test('all user interface routes and copy stay stable and keyboard reachable',()=>{
  const html=workbench.renderHome({photo:readyPhoto,preparation:readySetup})+workbench.renderActivity({})+workbench.renderCatalog();
  assert.doesNotMatch(html,/—|–|onclick=|javascript:/);assert.match(html,/href="#features"/);assert.match(html,/type="search"/);assert.match(html,/aria-describedby="workbench-feature-count"/);assert.match(html,/role="status"/);
  for(const [,route] of html.matchAll(/href="#([^"]+)"/g))assert.ok(route==='features'||workbench.catalog().some(f=>f.route===route));
});
