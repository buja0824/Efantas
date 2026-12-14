'use strict';
const koFixtures = require('./fixtures/ko/app_capture.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');const assert=require('node:assert/strict');
const ui=require('../../deploy/ops_web/static/desktop/app-capture.js');
const ready={connection:'ready',can_write:true,busy:false,server_instance_id:'fixture',capabilities:{sessions:{app_capture:{supported:true}}}};
const capture={status:'preview',revision:4,preview:'data:image/jpeg;base64,c3ludGhldGlj',selection:{kind:'camera',label:'USB camera'},sources:[]};
test('local preview needs explicit current-revision consent and same ready server',()=>{
  assert.equal(ui.startBody(ready,capture),null);
  assert.deepEqual(ui.startBody(ready,capture,{checked:true}),{revision:4,fps:5,buffer_s:15,consent:{capture:true}});
  for(const changed of [{busy:true},{connection:'checking'},{can_write:false},{pending_command:{}},{pending_session_command:{}},{session:{state:'active'}},{capabilities:{sessions:{app_capture:{supported:false}}}}])assert.equal(ui.startBody({...ready,...changed},capture,{checked:true}),null);
  for(const changed of [{status:'starting'},{preview:null},{selection:null},{revision:NaN}])assert.equal(ui.startBody(ready,{...capture,...changed},{checked:true}),null);
  assert.equal(ui.startBody(ready,capture,{checked:true,rate:Infinity}),null);
});
test('crop drag works in either direction and is normalized, clamped and nonempty',()=>{
  assert.deepEqual(ui.cropFromPoints({x:80,y:50},{x:20,y:10},100,100),[.2,.1,.6000000000000001,.4]);
  assert.deepEqual(ui.cropFromPoints({x:-10,y:-10},{x:110,y:110},100,100),[0,0,1,1]);
  assert.equal(ui.cropFromPoints({x:1,y:1},{x:1,y:1},100,100),null);
  assert.equal(ui.checkedRegion([0,0,1,NaN]),false);assert.equal(ui.checkedRegion([0,0,true,1]),false);
});
test('source labels are escaped, local preview clearly differs from server receipt, stop remains visible',()=>{
  const html=ui.renderPanel(ready,{...capture,status:'sending',sources:[{id:'camera:1',kind:'camera',label:'<img src=x onerror=alert(1)>'}],frames_sent:4});
  assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img src=x/);assert.match(html,/data-app-capture-action="stop"/);
  assert.match(html,new RegExp(koFixtures.source_labels_are_escaped_local_preview_clearly.pattern));assert.match(html,new RegExp(koFixtures.source_labels_are_escaped_local_preview_clearly.pattern_2));assert.doesNotMatch(html,/app-capture-consent/);
});
test('unsupported server still allows a local preview and points to advanced server input',()=>{
  const html=ui.renderPanel({...ready,capabilities:{}},capture);
  assert.match(html,new RegExp(koFixtures.unsupported_server_still_allows_a_local_preview.pattern));assert.match(html,new RegExp(koFixtures.unsupported_server_still_allows_a_local_preview.pattern_2));assert.match(html,new RegExp(koFixtures.unsupported_server_still_allows_a_local_preview.pattern_3));
  assert.match(html,/data-app-capture-action="start" disabled/);
});
test('untrusted preview URL is rejected instead of fetched',()=>{
  const before=ui.snapshot();ui.accept({...capture,preview:'https://invalid.example/private'});assert.deepEqual(ui.snapshot(),before);
  ui.accept({...capture,preview:null});assert.equal(ui.snapshot().revision,4);
});
