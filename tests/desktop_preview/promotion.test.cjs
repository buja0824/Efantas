
const koFixtures = require('./fixtures/ko/promotion.test.json');
require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const review=require('../../deploy/ops_web/static/desktop/promotion.js');
const card='local_training:sample/leaf';
const fixture=()=>({card_id:card,revision:'r1',stage:'canary',by:'user',at:null,profile:{name:koFixtures.shared.name,version:'1'},
  candidate:{candidate_id:'candidate-1'},gate_g1:{state:'insufficient',reasons:[koFixtures.shared.reasons_text],disclosures:[koFixtures.shared.disclosures_text]},
  gate_g2:{decision_match:0,report_reproduce:false,fps_drop_pct:0,ram_drift_mb:null,conditions:[
    {name:koFixtures.shared.name_2,illumination:'day',evidence:{id:'report-1',candidate_id:'candidate-1',at:'at'},evidence_ok:true},
    {name:koFixtures.shared.name_3,illumination:'night',evidence:null,evidence_ok:false}]},condition_gap:[koFixtures.shared.condition_gap_text],known_limits:[],accepted_limits:[]});
function setup(){
  let receiver; const calls=[];
  const bridge={promotionReady:{connect(fn){receiver=fn;},disconnect(){}},watchPromotion(id){calls.push(id);}};
  const store=review.createStore(bridge);store.select(card);store.setVisible(true);store.open();
  const send=(data=fixture(),status='ready',cardId=card)=>receiver(JSON.stringify({data,status,cardId,receivedAt:'2026-09-14T01:00:00Z'}));
  const html=()=>review.render(store.snapshot(),true);
  return {store,send,calls,html};
}
test('declarations, missing evidence and an insufficient offline evaluation remain separate; zero and false survive',()=>{
  const {send,html}=setup();send();const h=html();
  for(const s of [koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text,koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text_2,koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text_3,koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text_4,koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text_5,'<dd>0</dd>',koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text_6,koFixtures.declarations_missing_evidence_and_g1_insufficient_remain.text_7]) assert.ok(h.includes(s),s);
  assert.doesNotMatch(h,/data-action="(?:approve|promote)"/);
});
test('empty gaps are not approval and server evidence_ok is not a file or profile verification',()=>{
  const {send,html}=setup();send({...fixture(),condition_gap:[]});
  assert.match(html(),new RegExp(koFixtures.empty_gaps_are_not_approval_and_server.pattern));
  assert.match(html(),new RegExp(koFixtures.empty_gaps_are_not_approval_and_server.pattern_2));
});
test('different candidates and internally inconsistent evidence never receive the accepted label',()=>{
  const {send,html}=setup();const f=fixture();f.gate_g2.conditions=[{name:'bad',illumination:'day',evidence:{id:'wrong',candidate_id:'other'},evidence_ok:true}];send(f);
  assert.match(html(),new RegExp(koFixtures.different_candidates_and_internally_inconsistent_evidence_never.pattern));assert.match(html(),new RegExp(koFixtures.different_candidates_and_internally_inconsistent_evidence_never.pattern_2));assert.doesNotMatch(html(),new RegExp(koFixtures.different_candidates_and_internally_inconsistent_evidence_never.pattern_3));
});
test('nullable optional sections and malformed sections do not corrupt a valid card identity',()=>{
  const {send,store,html}=setup();const f=fixture();delete f.profile;f.gate_g1=null;f.gate_g2={conditions:'bad'};send(f);
  assert.equal(store.snapshot().status,'ready');assert.match(html(),new RegExp(koFixtures.nullable_optional_sections_and_malformed_sections_do.pattern));assert.match(html(),new RegExp(koFixtures.nullable_optional_sections_and_malformed_sections_do.pattern_2));
});
test('failed reads retain only the same card with last-received marking',()=>{
  const {send,store,html}=setup();send();for(const s of ['offline','unavailable','unsupported','denied','invalid']){send(null,s);assert.equal(store.snapshot().status,s);assert.match(html(),new RegExp(koFixtures.failed_reads_retain_only_the_same_card.pattern));}
  send();assert.equal(store.snapshot().status,'ready');
});
test('switching cards clears all review data and rejects late wrong-card replies',()=>{
  const {send,store,html}=setup();send();store.select('hf:org/other');store.open();send();assert.equal(store.snapshot().value,null);assert.doesNotMatch(html(),/report-1/);
  send(fixture(),'ready','hf:org/other');assert.equal(store.snapshot().status,'invalid');
});
test('closing and navigation suspend reads; selection is not an automatic subscription',()=>{
  const {send,store,calls}=setup();send();store.close();assert.equal(calls.at(-1),'');store.select('hf:next');assert.equal(calls.at(-1),'');
  store.open();assert.equal(calls.at(-1),'hf:next');store.setVisible(false);assert.equal(calls.at(-1),'');
  store.setVisible(true);assert.equal(calls.at(-1),'hf:next');store.destroy();assert.equal(calls.at(-1),'');
});
test('revision changes produce a persistent review notice and reopening does not hide it',()=>{
  const {send,store,html}=setup();send();send({...fixture(),revision:'r2'});send({...fixture(),revision:'r2'});
  assert.match(html(),new RegExp(koFixtures.revision_changes_produce_a_persistent_review_notice.pattern));store.close();store.open();assert.equal(store.snapshot().changed,true);
});
test('untrusted metadata is text, including nested declaration fields and evidence IDs',()=>{
  const {send,html}=setup();const f=fixture();f.profile={'<img>':{note:'<script>bad</script>'}};f.gate_g2.conditions[0].evidence.id='<iframe>';send(f);
  assert.doesNotMatch(html(),/<script|<img|<iframe/);assert.match(html(),/&lt;iframe&gt;/);
});
test('unknown stages stay visible without becoming a known successful state',()=>{
  const {send,html}=setup();send({...fixture(),stage:'future-stage'});assert.match(html(),/future-stage/);
});
