
const koFixtures = require('./fixtures/ko/model_registration.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const registration = require('../../deploy/ops_web/static/desktop/model-registration.js');
const origin = 'http://localhost:8080';
const key = 'model-registration.v1:' + origin;
function prefs() {
  const records = new Map();
  return {records, getStored: key => structuredClone(records.get(key) ?? null), setStored: (key, value) => records.set(key, structuredClone(value))};
}
function setup() { const preferences = prefs(); return {preferences, store:registration.createStore(preferences, origin)}; }
const catalog = () => ({status:'ready', value:{cards:[{id:'hf:sample/leaves'}], adapters:{status:'ready', supported:[
  {id:'rtdetr', role:'detect', needs:['engine', 'classes'], note:'synthetic adapter'},
  {id:'cosine_head', role:'aux', needs:['head_file'], note:''},
]}}});

test('partial drafts survive reload, normalized origins share a draft and other servers stay separate', () => {
  const {preferences, store} = setup();
  store.update('note', koFixtures.partial_drafts_survive_reload_normalized_origins_share.update_text);
  assert.equal(store.save(), true);
  const again = registration.createStore(preferences, origin + '/');
  assert.equal(again.snapshot().draft.note, koFixtures.partial_drafts_survive_reload_normalized_origins_share.expected);
  assert.equal(again.snapshot().dirty, false);
  assert.equal(registration.createStore(preferences, 'http://localhost:8081').snapshot().hasSaved, false);
  assert.equal(registration.createStore(preferences, 'https://localhost:8080').snapshot().hasSaved, false);
  assert.deepEqual(registration.assess(store.snapshot().draft, catalog(), true, true).missing, [koFixtures.partial_drafts_survive_reload_normalized_origins_share.text,koFixtures.partial_drafts_survive_reload_normalized_origins_share.text_2,koFixtures.partial_drafts_survive_reload_normalized_origins_share.text_3]);
});

test('edits, collapse and explicit restore preserve the last durable record', () => {
  const {preferences, store} = setup();
  store.update('name', 'sample/leaves'); store.save();
  store.open(); store.update('name', 'new/draft'); store.close(); store.open();
  assert.equal(store.snapshot().draft.name, 'new/draft');
  assert.equal(store.snapshot().dirty, true);
  assert.equal(preferences.records.get(key).draft.name, 'sample/leaves');
  store.restore();
  assert.equal(store.snapshot().draft.name, 'sample/leaves');
  assert.equal(store.snapshot().dirty, false);
  const snapshot = store.snapshot(); snapshot.draft.name = 'external';
  assert.equal(store.snapshot().draft.name, 'sample/leaves');
});

test('storage failure never advances saved time or claims persistence', () => {
  const {preferences, store} = setup(); store.save();
  const at = store.snapshot().savedAt;
  preferences.setStored = () => { throw Error('quota'); };
  store.update('name', 'sample/next');
  assert.equal(store.save(), false);
  assert.equal(store.snapshot().savedAt, at);
  assert.equal(store.snapshot().dirty, true);
  assert.equal(store.snapshot().draft.name, 'sample/next');
  assert.equal(store.snapshot().app_message_key, 'model_controls.registration.c008');
  assert.match(registration.render(store.snapshot(), catalog(), true), new RegExp(koFixtures.storage_failure_never_advances_saved_time_or.pattern));
  assert.equal(preferences.records.get(key).draft.name, '');
});

test('corrupt, foreign, oversized and unknown-version records warn without overwriting storage', () => {
  const {preferences, store} = setup(); store.save();
  const original = preferences.records.get(key);
  for (const corrupt of [null, {schema:9}, {...original, origin:'http://elsewhere:1'}, {...original, saved_at:'invalid'},
    {...original, draft:{...original.draft, name:'x'.repeat(257)}}, {...original, draft:{...original.draft, extra:'unexpected'}}]) {
    if (corrupt === null) preferences.getStored = () => { throw Error('bad json'); };
    else preferences.getStored = () => corrupt;
    const loaded = registration.createStore(preferences, origin);
    assert.equal(loaded.snapshot().hasSaved, false);
    assert.equal(loaded.snapshot().error, true);
    assert.deepEqual(preferences.records.get(key), original);
  }
  const invalid = registration.createStore(preferences, 'file:///workspace');
  assert.equal(invalid.save(), false);
});

test('new families and tasks remain editable and unknown support does not block drafts', () => {
  const {store} = setup();
  store.update('family', 'spectral-v9'); store.update('task', 'plant-temperature'); store.update('name', 'sample/spectra');
  const draft = store.snapshot().draft;
  const checked = registration.assess(draft, catalog(), true);
  assert.equal(checked.adapter, null); assert.deepEqual(checked.missing, []);
  assert.equal(store.save(), true);
  store.open();
  assert.match(registration.render(store.snapshot(), catalog(), true), new RegExp(koFixtures.new_families_and_tasks_remain_editable_and.pattern));
});

test('fresh adapter metadata is descriptive, aux is not an independent stage, stale data is not current support', () => {
  const {store} = setup(); store.open(); store.update('family', 'rtdetr');
  assert.equal(registration.assess(store.snapshot().draft, catalog(), true).adapter.id, 'rtdetr');
  assert.match(registration.render(store.snapshot(), catalog(), true), new RegExp(koFixtures.fresh_adapter_metadata_is_descriptive_aux_is.pattern));
  store.update('adapter', 'cosine_head');
  assert.match(registration.render(store.snapshot(), catalog(), true), new RegExp(koFixtures.fresh_adapter_metadata_is_descriptive_aux_is.pattern_2));
  for (const state of ['offline', 'denied', 'unsupported', 'invalid']) {
    const stale = {...catalog(), status:state};
    assert.equal(registration.assess(store.snapshot().draft, stale, true).adapter, null);
    assert.match(registration.render(store.snapshot(), stale, true), new RegExp(koFixtures.fresh_adapter_metadata_is_descriptive_aux_is.pattern_3));
  }
  assert.equal(registration.assess(store.snapshot().draft, catalog(), false).adapter, null);
  const absent = catalog(); absent.value.adapters.status = 'absent';
  assert.equal(registration.assess(store.snapshot().draft, absent, true).adaptersKnown, false);
});

test('existing cards are reported without changing the catalog or inheriting approval', () => {
  const {store} = setup(), models = catalog(), original = structuredClone(models);
  store.open(); store.update('name', 'sample/leaves'); store.update('license', 'mit'); store.save();
  assert.match(registration.render(store.snapshot(), models, true), new RegExp(koFixtures.existing_cards_are_reported_without_changing_the.pattern));
  assert.match(registration.render(store.snapshot(), models, false), new RegExp(koFixtures.existing_cards_are_reported_without_changing_the.pattern_2));
  assert.deepEqual(models, original);
  assert.equal(Object.hasOwn(store.snapshot().draft, 'license_tier'), false);
});

test('source-specific inputs keep memos, HF format is advisory and fields are bounded', () => {
  const {store} = setup(); store.open(); store.update('name', 'missing-owner');
  assert.equal(registration.assess(store.snapshot().draft, catalog(), true).hfInvalid, true);
  assert.equal(store.save(), true);
  store.update('source', 'local_training'); store.update('source_ref', '/server/model.pt');
  assert.equal(registration.assess(store.snapshot().draft, catalog(), true).hfInvalid, false);
  assert.match(registration.render(store.snapshot(), catalog(), true), new RegExp(koFixtures.source_specific_inputs_keep_memos_hf_format.pattern));
  store.update('source', 'ngc');
  assert.match(registration.render(store.snapshot(), catalog(), true), new RegExp(koFixtures.source_specific_inputs_keep_memos_hf_format.pattern_2));
  assert.equal(store.snapshot().draft.source_ref, '/server/model.pt');
  assert.equal(store.update('source', 'unknown'), false);
  assert.equal(store.update('family', 'a'.repeat(129)), false);
  assert.equal(store.update('__proto__', 'bad'), false);
});

test('all typed text is escaped in attributes, notes and duplicate links', () => {
  const {store} = setup(); store.open();
  const attack = '\"><img src=x onerror=alert(1)>';
  store.update('name', attack); store.update('note', '</textarea><script>bad()</script>');
  store.update('family', attack);
  const html = registration.render(store.snapshot(), catalog(), true);
  assert.doesNotMatch(html, /<img|<script>|<\/textarea><script>/);
  assert.match(html, /&lt;img/);
  assert.match(html, /&lt;\/textarea&gt;/);
});

test('durable preference methods expose malformed JSON and write failure rather than the memory fallback', () => {
  const raw = new Map(); let fail = false;
  const context = vm.createContext({localStorage:{getItem:key => raw.get(key) ?? null, setItem(key,value) { if (fail) throw Error('quota'); raw.set(key,value); }}});
  vm.runInContext(fs.readFileSync(require.resolve('../../deploy/ops_web/static/desktop/platform.js'), 'utf8'), context);
  const preferences = context.EfantasPlatform.preferences;
  preferences.setStored('draft', {note:'saved'});
  fail = true;
  assert.throws(() => preferences.setStored('draft', {note:'lost'}), /quota/);
  assert.equal(preferences.getStored('draft').note, 'saved');
  raw.set('efantas.desktop.preview.v1.draft', '{broken');
  assert.throws(() => preferences.getStored('draft'));
});

function native() {
  const listeners = new Set(), requests = [];
  return {requests, cancellations:0, stateChanged:{connect:fn => listeners.add(fn), disconnect:fn => listeners.delete(fn)},
    prepare:raw => requests.push(JSON.parse(raw)), cancel() { this.cancellations++; },
    emit(value) { listeners.forEach(fn => fn(JSON.stringify(value))); }};
}
function responseFor(request) {
  return {request_id:request.request_id, status:'ready', received_at:'2026-09-16T01:00:00Z', message:koFixtures.shared.message, result:{
    card_id:'hf:' + request.draft.name, exists:false, declared:{family:'declared'}, resolved:{family:'rtdetr'},
    candidate:{family:'rtdetr', task:'object-detection', license:'mit', adapter:'rtdetr', known_limits:[], license_tier:'production', export_supported:true},
    compat:{ok:true}, conflicts:[{field:'family', declared:'declared', resolved:'rtdetr'}], missing:[], prepare_token:'secret-token'}};
}

test('preparation is explicit, deduplicated while loading and does not save the draft or card', () => {
  const bridge = native(), preferences = prefs(), store = registration.createStore(preferences, origin, bridge);
  store.update('name', 'sample/model'); store.update('family', 'new-family');
  assert.equal(bridge.requests.length, 0);
  assert.equal(store.prepare(true), true);
  assert.equal(store.prepare(true), false);
  assert.equal(bridge.requests.length, 1);
  bridge.emit(responseFor(bridge.requests[0]));
  assert.equal(store.snapshot().preparation.status, 'ready');
  assert.equal(preferences.records.size, 0);
  store.save();
  assert.equal(JSON.stringify([...preferences.records.values()]).includes('secret-token'), false);
  store.open();
  const html = registration.render(store.snapshot(), catalog(), true);
  assert.match(html, new RegExp(koFixtures.preparation_is_explicit_deduplicated_while_loading_and.pattern));
  assert.match(html, new RegExp(koFixtures.preparation_is_explicit_deduplicated_while_loading_and.pattern_2));
  assert.doesNotMatch(html, /data-action="registration-submit"/);
});

test('edit invalidates a request even during composition and late replies cannot replace the next result', () => {
  const bridge = native(), store = registration.createStore(prefs(), origin, bridge);
  store.update('name', 'sample/old'); store.prepare(true);
  const old = bridge.requests[0];
  store.update('name', 'sample/new', false);
  bridge.emit(responseFor(old));
  assert.equal(store.snapshot().preparation.result, null);
  store.prepare(true);
  const next = bridge.requests[1];
  bridge.emit(responseFor(old));
  assert.equal(store.snapshot().preparation.status, 'loading');
  bridge.emit(responseFor(next));
  assert.equal(store.snapshot().preparation.result.card_id, 'hf:sample/new');
  store.connection(false);
  assert.equal(store.snapshot().preparation.result, null);
  bridge.emit(responseFor(next));
  assert.equal(store.snapshot().preparation.result, null);
  assert.ok(bridge.cancellations >= 2);
});

test('unsupported source and offline connection retain drafts without sending; error allows explicit retry', () => {
  const bridge = native(), store = registration.createStore(prefs(), origin, bridge);
  store.update('name', 'sample/model');
  assert.equal(store.prepare(false), false);
  store.update('source', 'ngc'); assert.equal(store.prepare(true), false);
  assert.equal(bridge.requests.length, 0);
  store.update('source', 'hf'); store.prepare(true);
  bridge.emit({request_id:bridge.requests[0].request_id, status:'error', message:'source unavailable'});
  assert.equal(store.snapshot().draft.name, 'sample/model');
  assert.equal(store.snapshot().preparation.status, 'error');
  store.prepare(true); assert.equal(bridge.requests.length, 2);
  store.destroy(); bridge.emit(responseFor(bridge.requests[1]));
  assert.notEqual(store.snapshot().preparation.status, 'ready');
});

test('server warnings are escaped and restoring a saved draft invalidates preparation', () => {
  const bridge = native(), store = registration.createStore(prefs(), origin, bridge);
  store.update('name', 'sample/model'); store.save(); store.open(); store.prepare(true);
  const reply = responseFor(bridge.requests[0]);
  reply.result.missing = [{field:'<script>', why:'<img src=x onerror=alert(1)>'}];
  bridge.emit(reply);
  const html = registration.render(store.snapshot(), catalog(), true);
  assert.doesNotMatch(html, /<img|<script>/);
  assert.match(html, /&lt;img/);
  store.restore();
  assert.equal(store.snapshot().preparation.result, null);
});

function writer() {
  const listeners = new Set(), requests = [];
  return {requests, commandChanged:{connect:fn=>listeners.add(fn), disconnect:fn=>listeners.delete(fn)},
    submit:raw=>requests.push(JSON.parse(raw)), refresh(){}, emit(value){listeners.forEach(fn=>fn(JSON.stringify(value)));}};
}
test('registration requires enabled capability and explicit confirmation of unchanged preparation', () => {
  const bridge=native(), control=writer(), store=registration.createStore(prefs(),origin,bridge,control);
  store.update('name','sample/model'); store.prepare(true); bridge.emit(responseFor(bridge.requests[0]));
  assert.equal(store.submit(true),false); assert.equal(store.review(false),false);
  assert.equal(store.review(true),true); store.update('note','changed'); assert.equal(store.snapshot().confirmation,null);
  assert.equal(store.submit(true),false); store.prepare(true); bridge.emit(responseFor(bridge.requests[1]));
  store.review(true); assert.equal(store.submit(true),true); assert.equal(store.submit(true),false);
  assert.equal(control.requests.length,1); assert.equal(control.requests[0].prepare_token,'secret-token');
  assert.equal(store.update('name','other/model'),false);
  control.emit({outcome:'unknown',unresolved:true,busy:false,message:'reply lost'});
  assert.equal(store.prepare(true),false); assert.equal(store.submit(true),false);
  control.emit({outcome:'saved',unresolved:false,busy:false,card_id:'hf:sample/model',message:'saved'});
  assert.equal(store.snapshot().preparation.result,null); assert.equal(store.update('name','other/model'),true);
  assert.match(registration.render(store.snapshot(),catalog(),true),new RegExp(koFixtures.registration_requires_enabled_capability_and_explicit_confirmation.pattern));
});
test('existing cards, disconnect, and reload never reuse a registration confirmation', () => {
  const bridge=native(), control=writer(), preferences=prefs(), store=registration.createStore(preferences,origin,bridge,control);
  store.update('name','sample/model'); store.prepare(true); const response=responseFor(bridge.requests[0]);
  response.result.exists=true; response.result.existing={card_id:'hf:sample/model'}; bridge.emit(response);
  assert.equal(store.review(true),false); response.result.exists=false; bridge.emit(response); store.review(true);
  store.connection(false); assert.equal(store.submit(true),false); store.save();
  assert.equal(registration.createStore(preferences,origin,bridge,control).snapshot().confirmation,null);
  const readonly=registration.createStore(prefs(),origin,bridge); readonly.update('name','sample/model'); readonly.prepare(true);
  bridge.emit(responseFor(bridge.requests.at(-1))); assert.equal(readonly.review(true),false);
});


test('discovered HF model preserves unsaved edits and clears stale declarations only after saving', () => {
  const {store} = setup();
  store.update('family', 'old-family');
  assert.equal(store.importCandidate('org/new-model'), false);
  assert.equal(store.snapshot().draft.family, 'old-family');
  store.save();
  assert.equal(store.importCandidate('org/new-model'), true);
  assert.equal(store.snapshot().draft.name, 'org/new-model');
  assert.equal(store.snapshot().draft.family, '');
  assert.equal(store.snapshot().preparation.result, null);
  assert.equal(store.snapshot().command.outcome, 'idle');
});
