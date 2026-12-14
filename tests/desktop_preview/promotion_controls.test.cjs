
const koFixtures = require('./fixtures/ko/promotion_controls.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test'),assert=require('node:assert/strict');
const control=require('../../deploy/ops_web/static/desktop/promotion-controls.js');
const review=require('../../deploy/ops_web/static/desktop/promotion.js');
function fixture(){
  return review.normalize({card_id:'hf:leaf',revision:'r1',stage:'canary',profile:{id:'leaf',name:koFixtures.shared.name,domain:'leaf',version:'1'},
    gate_g1:{state:'pass'},gate_g2:{decision_match:1,report_reproduce:0,fps_drop_pct:0,ram_drift_mb:0,
      conditions:['day','night'].map(light=>({name:light,illumination:light,evidence_ok:true,evidence:{id:light}}))}},'hf:leaf');
}
test('declaration draft needs a reviewer and different recorded lighting conditions',()=>{
  const v=fixture(),d=control.initial(v);assert.match(control.reason(v,d),new RegExp(koFixtures.declaration_draft_needs_a_reviewer_and_different.pattern));
  d.by=koFixtures.declaration_draft_needs_a_reviewer_and_different.by;assert.match(control.reason(v,d),new RegExp(koFixtures.declaration_draft_needs_a_reviewer_and_different.pattern_2));d.condition_indices=[0,1];assert.equal(control.reason(v,d),'');
});
test('revision change blocks reuse while declaration inputs remain intact',()=>{
  const v=fixture(),d=control.initial(v);d.profile_fields.name=koFixtures.revision_change_blocks_reuse_while_declaration_inputs.name;d.by=koFixtures.revision_change_blocks_reuse_while_declaration_inputs.by;d.condition_indices=[0,1];
  assert.match(control.reason({...v,revision:'r2'},d),new RegExp(koFixtures.revision_change_blocks_reuse_while_declaration_inputs.pattern));assert.equal(d.profile_fields.name,koFixtures.revision_change_blocks_reuse_while_declaration_inputs.expected);
});
test('request contains selected positions and exact source rather than invented measurement edits',()=>{
  const v=fixture(),d=control.initial(v);d.by=koFixtures.request_contains_selected_positions_and_exact_source.by;d.condition_indices=[0,1];
  const body=control.request(v,d);assert.deepEqual(body.condition_indices,[0,1]);assert.equal(body.evidence_source.gate_g2.report_reproduce,0);
  assert.equal(body.to,'promoted');assert.equal(body.expected_revision,'r1');assert.equal(body.gate_g2,undefined);
});
test('an insufficient offline evaluation and invalid evidence cannot become approval through declaration fields',()=>{
  const v=fixture(),d=control.initial(v);d.by=koFixtures.g1_insufficient_and_invalid_evidence_cannot_become.by;d.condition_indices=[0,1];v.g1.value.state='insufficient';assert.match(control.reason(v,d),new RegExp(koFixtures.g1_insufficient_and_invalid_evidence_cannot_become.pattern));
  v.g1.value.state='pass';v.g2.value.conditions[0].inconsistent=true;assert.match(control.reason(v,d),new RegExp(koFixtures.g1_insufficient_and_invalid_evidence_cannot_become.pattern_2));
});
test('candidate-to-canary requires the offline evaluation but not a fabricated live condition',()=>{
  const v=fixture(),d=control.initial(v);v.stage='candidate';d.by=koFixtures.candidate_to_canary_requires_g1_but_not.by;assert.equal(control.reason(v,d),'');assert.equal(control.request(v,d).to,'canary');
});
