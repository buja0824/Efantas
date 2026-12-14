
const koFixtures = require('./fixtures/ko/model_deploy.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test = require('node:test');
const assert = require('node:assert/strict');
const { choices, reason: sourceReason } = require('../../deploy/ops_web/static/desktop/model-deploy.js');
const reason = (card, value, slot) => sourceReason(card, value, slot, true);
const slots = { matcher: { name: 'attribute_matcher', families: ['clip'] }, detector: { name: 'detector', families: ['rtdetr'] } };
const card = { id: 'hf:sample/model', source: 'hf', family: 'clip', tier: 'production', compatible: null, extensions: { adapter: 'clip' } };
const value = { deploySlots: { matcher: 'attributes', future_slot: 'new' }, editSource: { layers: {} } };

test('choices intersect card family, native adapter and available server slots', () => {
  assert.deepEqual(choices(card, value, slots).map(s => s.key), ['matcher']);
  assert.deepEqual(choices({ ...card, family: 'new' }, value, slots), []);
  assert.deepEqual(choices(card, { ...value, deploySlots: {} }, slots), []);
});

test('unknown compatibility permits preparation; failed compatibility and blocked policy do not', () => {
  assert.equal(reason(card, value, slots.matcher), '');
  assert.match(reason({ ...card, compatible: false }, value, slots.matcher), new RegExp(koFixtures.unknown_compatibility_permits_preparation_failed_compatibility_and.pattern));
  assert.match(reason({ ...card, tier: 'blocked' }, value, slots.matcher), new RegExp(koFixtures.unknown_compatibility_permits_preparation_failed_compatibility_and.pattern_2));
  assert.match(reason({ ...card, extensions: {} }, value, slots.matcher), new RegExp(koFixtures.unknown_compatibility_permits_preparation_failed_compatibility_and.pattern_3));
  assert.match(reason(card, value, null), new RegExp(koFixtures.unknown_compatibility_permits_preparation_failed_compatibility_and.pattern_4));
});

test('same card is not offered as a replacement, including legacy hf_id manifests', () => {
  for (const current of [{ card_id: card.id }, { hf_id: 'sample/model' }]) {
    assert.match(reason(card, { ...value, editSource: { layers: { attribute_matcher: current } } }, slots.matcher), new RegExp(koFixtures.same_card_is_not_offered_as_a.pattern));
  }
  assert.equal(reason(card, { ...value, editSource: { layers: { attribute_matcher: { card_id: 'hf:other/model' } } } }, slots.matcher), '');
});

test('OWL detection requires advertised detect role while verification remains available on old servers',()=>{
 const slots={detector:{name:'detector',families:['owlvit'],requires_role:{owlvit:'detect'}},owl_verifier:{name:'owl_verifier',families:['owlvit']}};
 const v={deploySlots:{detector:'detect',owl_verifier:'attribute'},adapters:{status:'ready',supported:[{id:'owlvit',roles:['attribute']}]}};
 assert.deepEqual(choices({...card,family:'owlvit'},v,slots).map(s=>s.key),['owl_verifier']);
 v.adapters.supported[0].roles.push('detect');assert.deepEqual(choices({...card,family:'owlvit'},v,slots).map(s=>s.key),['detector','owl_verifier']);
 v.adapters.status='invalid';assert.deepEqual(choices({...card,family:'owlvit'},v,slots).map(s=>s.key),['owl_verifier']);
 const {usage}=require('../../deploy/ops_web/static/desktop/model-deploy.js');
 assert.match(usage('owlvit','detector'),new RegExp(koFixtures.owl_detection_requires_advertised_detect_role_while.pattern));assert.match(usage('owlvit','owl_verifier'),new RegExp(koFixtures.owl_detection_requires_advertised_detect_role_while.pattern_2));
});

test('extra detector needs an advertised slot and explains preserved primary',()=>{
 const {usage}=require('../../deploy/ops_web/static/desktop/model-deploy.js');
 const c={...card,family:'rtdetr'}, extra={detector2:{name:'detector2',families:['rtdetr','owlvit']}};
 assert.deepEqual(choices(c,value,extra),[]);
 assert.equal(choices(c,{...value,deploySlots:{detector2:'additional'}},extra)[0].key,'detector2');
 assert.match(usage('rtdetr','detector2'),new RegExp(koFixtures.extra_detector_needs_an_advertised_slot_and.pattern));
 const owl={...card,family:'owlvit'};
 assert.match(reason(owl,{...value,editSource:{layers:{detector:{type:'detect',open_vocab:true}}}},{key:'detector2',name:'detector2'}),new RegExp(koFixtures.extra_detector_needs_an_advertised_slot_and.pattern_2));
});


test('only an idle unresolved legacy deployment offers explicit archival; bound requests remain locked',()=>{
 const {canArchiveLegacy}=require('../../deploy/ops_web/static/desktop/model-deploy.js');
 assert.equal(canArchiveLegacy({legacy_deployment:true,unresolved:true,busy:false}),true);
 for(const state of [{legacy_deployment:false,unresolved:true},{legacy_deployment:true,unresolved:true,busy:true},{legacy_deployment:true,unresolved:false},{unresolved:true},null])assert.equal(canArchiveLegacy(state),false);
});
