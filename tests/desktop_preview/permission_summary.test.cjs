'use strict';
const koFixtures = require('./fixtures/ko/permission_summary.test.json');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test=require('node:test'),assert=require('node:assert/strict');
const status=require('../../deploy/ops_web/static/desktop/workbench-status.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');

test('management-only permission is not read-only and never promises new analysis',()=>{
 const photo={connection:'ready',any_write_allowed:true,write_allowed:false,can_write:false};
 const summary=status.connectionSummary({photo});
 assert.equal(summary.readonly,false);assert.equal(summary.analysisAllowed,false);
 const next=workbench.nextAction({photo});assert.equal(next.route,'connections');
 assert.match(next.title,new RegExp(koFixtures.management_only_permission_is_not_read_only.pattern));assert.doesNotMatch(next.title,new RegExp(koFixtures.management_only_permission_is_not_read_only.pattern_2));
});
test('all permissions disabled remains read-only even when the task API is unavailable',()=>{
 for(const supported of [true,false]){
  const photo={connection:'ready',any_write_allowed:false,write_allowed:false,can_write:false,supported};
  assert.equal(status.connectionSummary({photo}).readonly,true);
 }
});
test('temporary task guard never changes the immutable permission display',()=>{
 const photo={connection:'ready',any_write_allowed:true,write_allowed:true,can_write:false};
 const summary=status.connectionSummary({photo});
 assert.equal(summary.readonly,false);assert.equal(summary.analysisAllowed,true);
});
test('legacy timeout while native interpretation is pending does not contradict its live wait',()=>{
 const input={photo:{connection:'ready',phase:'interpreting',last_read_at:'2026-11-05T01:00:00Z'},
  server:{connected:false,connection:'offline',connectionReason:'transport_error',connectionObservedAt:'2026-11-05T01:01:00Z'},connection:{state:'ready'}};
 assert.equal(status.connectionSummary(input).state,'ready');
 input.connection.state='failed';assert.equal(status.connectionSummary(input).state,'off');
 input.connection.state='ready';input.photo.phase='request';assert.equal(status.connectionSummary(input).state,'off');
});
