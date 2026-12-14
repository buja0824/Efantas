'use strict';
const koFixtures = require('./fixtures/ko/connection_summary_2.test.json');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const status=require(path.join(base,'workbench-status.js'));
const old='2026-11-04T01:00:00Z',now='2026-11-04T01:01:00Z',later='2026-11-04T01:02:00Z';

test('a newer failed transport invalidates stale v1 ready everywhere, but old failures do not',()=>{
 const input={photo:{connection:'ready',last_read_at:old},server:{connected:false,connection:'offline',connectionReason:'transport_error',connectionObservedAt:now},connection:{state:'ready'}};
 assert.equal(status.connectionSummary(input).state,'off');
 input.photo.last_read_at=later;assert.equal(status.connectionSummary(input).state,'ready');
});
test('an unavailable v1 API leaves a live legacy server connected',()=>{
 for(const error of ['unsupported_server','server_error','response_invalid']){
  const input={photo:{connection:'error',supported:false,error:{code:error},connection_observed_at:later,connection_reason:'invalid_response'},server:{connected:true,connection:'ready',lastUpdated:now},connection:{state:'ready'}};
  assert.equal(status.connectionSummary(input).state,'ready');
 }
});
test('missing legacy endpoints cannot disconnect a working v1 API',()=>{
 const input={photo:{connection:'ready',last_read_at:old},server:{connected:false,connection:'offline',connectionReason:'unsupported_endpoint',connectionObservedAt:later},connection:{state:'offline'}};
 assert.equal(status.connectionSummary(input).state,'ready');
});
test('sample previews and sample servers keep their purpose visible',()=>{
 const live=status.connectionSummary({server:{sample:true,connected:true},origin:'http://127.0.0.1:1'});
 assert.equal(live.sample,true);assert.equal(live.key,'connection.summary.sample_ready');
 const preview=status.connectionSummary({server:{connected:true},mode:'sample'});
 assert.equal(preview.key,'connection.summary.sample_preview');assert.match(preview.label,new RegExp(koFixtures.sample_previews_and_sample_servers_keep_their.pattern));
});
test('home card and next action use the same closed transport observation',()=>{
 const workbench=require(path.join(base,'workbench.js'));
 const options={photo:{connection:'ready',can_write:true},connection:{state:'ready',closed:true}};
 const html=workbench.renderHome(options);assert.match(html,new RegExp(koFixtures.home_card_and_next_action_use_the.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.home_card_and_next_action_use_the.pattern_2));
 assert.equal(workbench.nextAction(options).route,'connections');
});
function connectionPage(photo,server,connection){
 let receive;
 const context=vm.createContext({MutationObserver:class{observe(){}disconnect(){}},document:{addEventListener(){},dispatchEvent(){}},Event:class{},EfantasWorkbenchStatus:status,
 EfantasDesktop:{photoTasks:{assistantSnapshot:()=>({state:photo})},provider:{snapshot:()=>server},mode:'api'},
 EfantasPlatform:{ready:{then:fn=>fn()},connectionApi:{stateChanged:{connect:fn=>{receive=fn;}},refresh(){}}}});
 for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'])vm.runInContext(fs.readFileSync(path.join(base,file),'utf8'),context,{filename:file});
 vm.runInContext(fs.readFileSync(path.join(base,'connections.js'),'utf8'),context);
 receive(JSON.stringify(connection));return context.EfantasConnections.render();
}
test('device page follows live v1 rather than a missing legacy endpoint',()=>{
 const html=connectionPage({connection:'ready',can_write:true},{connected:false,connectionReason:'unsupported_endpoint'},{state:'offline',origin:'http://127.0.0.1:1'});
 assert.match(html,new RegExp(koFixtures.device_page_follows_live_v1_rather_than.pattern));assert.match(html,new RegExp(koFixtures.device_page_follows_live_v1_rather_than.pattern_2));assert.match(html,new RegExp(koFixtures.device_page_follows_live_v1_rather_than.pattern_3));
});
test('read-only device page does not promise analysis permission',()=>{
 const html=connectionPage({connection:'ready',can_write:false},{connected:true},{state:'ready',origin:'http://127.0.0.1:1'});
 assert.match(html,new RegExp(koFixtures.read_only_device_page_does_not_promise.pattern));assert.match(html,new RegExp(koFixtures.read_only_device_page_does_not_promise.pattern_2));assert.doesNotMatch(html,new RegExp(koFixtures.read_only_device_page_does_not_promise.pattern_3));
});
test('device page does not announce a closed old connection as connected',()=>{
 const html=connectionPage({connection:'ready',can_write:true},{connected:true},{state:'ready',closed:true,origin:'http://127.0.0.1:1'});
 assert.doesNotMatch(html,new RegExp(koFixtures.device_page_does_not_announce_a_closed.pattern));
});

test('temporary blockers and unavailable APIs do not rewrite the saved permission',()=>{
 for(const supported of [true,false]){
  const input={photo:{connection:'ready',write_allowed:true,can_write:false,supported}};
  assert.equal(status.connectionSummary(input).readonly,false);
 }
 assert.equal(status.connectionSummary({photo:{connection:'ready',write_allowed:false,can_write:false,supported:true}}).readonly,true);
});
