
const koFixtures = require('./fixtures/ko/workflow_guide.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const guide=require('../../deploy/ops_web/static/desktop/workflow-guide.js');
const ready=()=>({connected:true,enabled:true,state:{phase:'review',plan:{preview:{}}},accepted:true});
test('first unmet prerequisite wins and optional model editing is not required',()=>{
 const v=ready();v.connected=false;assert.equal(guide.assess(v).id,'connection');
 v.connected=true;v.sourceInvalid=true;assert.equal(guide.assess(v).id,'source');
 v.sourceInvalid=false;v.requestDirty=true;v.accepted=false;v.graphDirty=true;assert.equal(guide.assess(v).id,'request');
 v.requestDirty=false;assert.equal(guide.assess(v).id,'interpretation');
 v.accepted=true;assert.equal(guide.assess(v).id,'blocks');
 v.graphDirty=false;assert.equal(guide.assess(v).id,'start');
 assert.match(guide.assess(v).detail,new RegExp(koFixtures.first_unmet_prerequisite_wins_and_optional_model.pattern));
});
test('busy, unknown and interrupted operations never suggest sending another execution',()=>{
 const v=ready();v.state.active=true;v.state.command_pending=true;assert.equal(guide.assess(v).id,'working');
 v.state.active=false;assert.equal(guide.assess(v).id,'tasks');
 v.state.command_pending=false;v.state.phase='interrupted';assert.equal(guide.assess(v).id,'error');
 v.connected=false;assert.equal(guide.assess(v).id,'connection');
});
test('source questions lead to source selection, existing plans without preview need no checkbox',()=>{
 const v=ready();v.state={phase:'question',question:{source_required:true}};assert.equal(guide.assess(v).id,'source');
 v.state={phase:'review',plan:{}};v.accepted=false;assert.equal(guide.assess(v).id,'start');
});
test('blocked actions name the missing prerequisite and a manual destination',()=>{
 const v={...ready(),requestEmpty:false};
 v.enabled=false;assert.equal(guide.blocked(v,'prepare').id,'connection');assert.match(guide.blocked(v,'prepare').message,new RegExp(koFixtures.blocked_actions_name_the_missing_prerequisite_and.pattern));
 v.enabled=true;v.sourceBusy=true;assert.equal(guide.blocked(v,'prepare').id,'working');
 v.sourceBusy=false;v.sourceInvalid=true;assert.equal(guide.blocked(v,'prepare').route,'#connections');assert.match(guide.blocked(v,'prepare').message,new RegExp(koFixtures.blocked_actions_name_the_missing_prerequisite_and.pattern_2));
 v.sourceInvalid=false;v.requestEmpty=true;assert.equal(guide.blocked(v,'prepare').selector,'#prompt-request');assert.match(guide.blocked(v,'prepare').message,new RegExp(koFixtures.blocked_actions_name_the_missing_prerequisite_and.pattern_3));
 v.requestEmpty=false;assert.equal(guide.blocked(v,'prepare'),null);
 v.requestDirty=true;assert.equal(guide.blocked(v,'start').id,'request');
 v.requestDirty=false;v.accepted=false;assert.equal(guide.blocked(v,'start').selector,'#prompt-accept-interpretation');assert.match(guide.blocked(v,'start').message,new RegExp(koFixtures.blocked_actions_name_the_missing_prerequisite_and.pattern_4));
 v.accepted=true;v.graphDirty=true;assert.equal(guide.blocked(v,'start').selector,'[data-composer="validate"]');assert.match(guide.blocked(v,'start').message,new RegExp(koFixtures.blocked_actions_name_the_missing_prerequisite_and.pattern_5));
 v.graphDirty=false;assert.equal(guide.blocked(v,'start'),null);
 delete v.state.plan.preview;v.accepted=false;assert.equal(guide.blocked(v,'start'),null);
});
test('pending commands cannot be retried and viewing an existing state does not create an execution',()=>{
 const v=ready();v.state.command_pending=true;
 assert.equal(guide.blocked(v,'start').route,'#tasks');
 assert.match(guide.blocked(v,'prepare').message,new RegExp(koFixtures.pending_commands_cannot_be_retried_and_viewing.pattern));
 v.state.command_pending=false;v.state.phase='running';
 assert.equal(guide.blocked(v,'start').id,'working');
 v.state.active=true;assert.match(guide.blocked(v,'prepare').message,new RegExp(koFixtures.pending_commands_cannot_be_retried_and_viewing.pattern_2));
});
test('running flow offers optional observation and stale running snapshots cannot override disconnection',()=>{
 const v=ready();v.state={phase:'running'};assert.equal(guide.assess(v).kind,'optional');
 v.connected=false;assert.equal(guide.assess(v).kind,'required');assert.equal(guide.assess(v).id,'connection');
});
test('guide and received history escape text and expose no command input',()=>{
 const g={...guide.assess(ready()),title:'<script>alert(1)</script>'};assert.ok(!guide.panel(g).includes('<script>'));
 global.EfantasWorkflowGuide=guide;
 global.EfantasDesktop={mode:'api',flow:{snapshot:()=>({phase:'review',history:[{at:1,title:'<img src=x>'}],logs:[{msg:'a & b'}]}),guidance:()=>g}};
 const workflow=require('../../deploy/ops_web/static/desktop/workflow.js');
 const html=workflow.progress({state:{connected:true}},'progress');
 assert.match(html,/work-guidance/);assert.match(html,/work-terminal/);assert.match(html,/&lt;img src=x&gt;/);assert.match(html,/a &amp; b/);assert.ok(!html.includes('<input'));
 delete global.EfantasDesktop;
});
