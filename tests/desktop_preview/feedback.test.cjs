
const koFixtures = require('./fixtures/ko/feedback.test.json');
require('./fixtures/locale_harness.cjs').install();
const {test}=require('node:test');
const assert=require('node:assert/strict');
const feedback=require('../../deploy/ops_web/static/desktop/feedback.js');
const api=require('../../deploy/ops_web/static/desktop/api-data.js');

test('feedback and source coordinates survive API normalization without marking local review',()=>{
  const result=api.normalize({cams:{}},{events:[{id:7,ts:123,origin:{session:'sample'},feedback:{verdict:'false_positive',by:koFixtures.feedback_and_source_coordinates_survive_api_normalization.by,reason:koFixtures.feedback_and_source_coordinates_survive_api_normalization.reason,at:'raw server time'}}]}).events[0];
  assert.equal(result.feedback.verdict,'false_positive');assert.equal(result.reviewed,false);
  assert.equal(result.feedback.session,'sample');assert.deepEqual(result.feedback.reference,['7','','',123,'sample']);
});
test('absent, malformed and new verdicts are isolated from the report',()=>{
  for(const value of [[],{verdict:'new'},{verdict:'unsure',reason:{}},'wrong'])assert.equal(feedback.normalize({feedback:value}).status,'invalid');
  assert.equal(feedback.normalize({}).status,'absent');assert.equal(feedback.normalize({}).originKnown,false);
  assert.equal(feedback.normalize({origin:{session:null}}).originKnown,true);
});
test('server feedback text is escaped and unlinked reports are explained',()=>{
  const f=feedback.normalize({feedback:{verdict:'unsure',by:'<script>x</script>',reason:'<img src=x>',at:'now'},origin:{session:null}});
  const html=feedback.record({feedback:f},false);
  assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<script>'));assert.ok(html.includes(koFixtures.server_feedback_text_is_escaped_and_unlinked.includes_text));assert.ok(html.includes(koFixtures.server_feedback_text_is_escaped_and_unlinked.includes_text_2));
});
