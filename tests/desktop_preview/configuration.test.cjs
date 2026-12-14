
const koFixtures = require('./fixtures/ko/configuration.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test = require('node:test');
const assert = require('node:assert/strict');
const config = require('../../deploy/ops_web/static/desktop/configuration.js');
const raw = () => ({ requested: { chain: ['leaves'], layers: { leaves: { card_id: 'local:leaves', engine: 'new.engine', enabled: false } }, revision: 'new', query_id: 'q1', aux_mode: 'auto' },
  applied: { manifest_on_device: ['leaves'], manifest_synced: true, revision: 'new', revision_at: 'device-read-time', runner_state: 'running', runner_state_observed_at: 'observed-time', restart_needed: false,
    runner: { config_rev: 'new', query_id: 'q1', aux_mode: 'auto', started_at: 'start-time', generation: 0, channels: [] }, runner_stale: false }, in_sync: true,
  revertible: [{ layer: 'leaves', engine: 'old.engine', card_id: 'local:old', current: { card_id: 'local:leaves', engine: 'new.engine' }, was: 'replaced', at: 'history-time' },
    { layer: 'thermal', engine: 'thermal.engine', card_id: 'local:thermal', current: null, was: 'removed' }] });
function setup() {
  let receive; const watches = [];
  const bridge = { configReady: { connect(fn) { receive = fn; }, disconnect() {} }, watchConfig(v) { watches.push(v); } };
  const store = config.createStore(bridge); store.setVisible(true);
  return { store, watches, send: (data=raw(), status='ready') => receive(JSON.stringify({ status, data, deviceStatus: 'ready', receivedAt: '2026-09-09T10:00:00Z' })) };
}
const render = (data, connected=true) => { const { store, send } = setup(); send(data); return config.render(store.snapshot(), connected); };
test('three equal identifiers preserve separate receipt times, zero generation and configured off', () => {
  const data = raw(), html = render(data), normalized = config.normalize(data);
  assert.equal(config.assessment(normalized, true).kind, 'same');
  for (const text of [koFixtures.three_equal_identifiers_preserve_separate_receipt_times.text, 'device-read-time', koFixtures.three_equal_identifiers_preserve_separate_receipt_times.text_2, 'start-time', 'observed-time', koFixtures.three_equal_identifiers_preserve_separate_receipt_times.text_3, koFixtures.three_equal_identifiers_preserve_separate_receipt_times.text_4]) assert.ok(html.includes(text), text);
  assert.doesNotMatch(html, new RegExp(koFixtures.three_equal_identifiers_preserve_separate_receipt_times.pattern));
});
test('in_sync true never hides an older runner configuration or unknown observation', () => {
  const data = raw(); data.applied.runner.config_rev = 'old';
  assert.equal(config.assessment(config.normalize(data), true).kind, 'pending');
  assert.match(render(data), new RegExp(koFixtures.in_sync_true_never_hides_an_older.pattern));
  data.applied.runner_state = 'unknown';
  assert.equal(config.assessment(config.normalize(data), true).kind, 'unknown');
  assert.match(render(data), new RegExp(koFixtures.in_sync_true_never_hides_an_older.pattern_2));
});
test('missing device data is unknown, and transfer mismatch is distinct from stopped execution', () => {
  const data = raw(); data.applied.revision = null; data.applied.manifest_on_device = null; data.applied.manifest_synced = false;
  assert.equal(config.comparisons(config.normalize(data)).stored, 'unknown');
  assert.match(render(data), new RegExp(koFixtures.missing_device_data_is_unknown_and_transfer.pattern));
  data.applied.revision = 'old';
  assert.match(render(data), new RegExp(koFixtures.missing_device_data_is_unknown_and_transfer.pattern_2));
  data.applied.revision = 'new'; data.applied.manifest_synced = true; data.applied.runner_state = 'stopped';
  assert.match(render(data), new RegExp(koFixtures.missing_device_data_is_unknown_and_transfer.pattern_3));
});
test('legacy, unknown states and contradictory fields never produce an applied success', () => {
  const data = raw(); delete data.requested.revision; delete data.applied.runner.config_rev;
  assert.equal(config.assessment(config.normalize(data), true).kind, 'unknown');
  data.applied.runner_state = 'paused_by_device'; assert.match(render(data), new RegExp(koFixtures.legacy_unknown_states_and_contradictory_fields_never.pattern));
  const conflict = raw(); conflict.applied.manifest_synced = false;
  assert.equal(config.comparisons(config.normalize(conflict)).stored, 'conflict');
  assert.match(render(conflict), new RegExp(koFixtures.legacy_unknown_states_and_contradictory_fields_never.pattern_2));
});
test('query and auxiliary settings are compared independently of configuration hashes', () => {
  const data = raw(); data.applied.runner.query_id = 'old-query'; data.applied.runner.aux_mode = 'off';
  const c = config.comparisons(config.normalize(data)); assert.equal(c.stored, 'same'); assert.equal(c.query, 'different'); assert.equal(c.aux, 'different');
  assert.equal(config.assessment(config.normalize(data), true).kind, 'pending');
  data.applied.runner.query_id = null; assert.equal(config.comparisons(config.normalize(data)).query, 'unknown');
});
test('stale snapshots suppress live status even when the last three identifiers matched', () => {
  const { store, send } = setup(); send(); send({}, 'offline');
  let html = config.render(store.snapshot(), true); assert.match(html, new RegExp(koFixtures.stale_snapshots_suppress_live_status_even_when.pattern)); assert.match(html, new RegExp(koFixtures.stale_snapshots_suppress_live_status_even_when.pattern_2)); assert.doesNotMatch(html, new RegExp(koFixtures.stale_snapshots_suppress_live_status_even_when.pattern_3));
  html = render(raw(), false); assert.match(html, new RegExp(koFixtures.stale_snapshots_suppress_live_status_even_when.pattern_4));
});
test('restore preview distinguishes replacement, removed stage and unknown current without a write action', () => {
  const { store, send } = setup(); send();
  let html = config.render(store.snapshot(), true); assert.match(html, /new.engine/); assert.match(html, /old.engine/); assert.match(html, new RegExp(koFixtures.restore_preview_distinguishes_replacement_removed_stage_and.pattern));
  store.select('thermal'); html = config.render(store.snapshot(), true); assert.match(html, new RegExp(koFixtures.restore_preview_distinguishes_replacement_removed_stage_and.pattern_2));
  const data=raw(); delete data.revertible[1].current; send(data); html=config.render(store.snapshot(),true); assert.match(html,new RegExp(koFixtures.restore_preview_distinguishes_replacement_removed_stage_and.pattern_3));
  assert.doesNotMatch(html, /data-action="(?:restore|apply|deploy)"/);
});
test('optional history errors preserve comparisons; real empty responses clear selection', () => {
  const { store, send } = setup(); const data = raw(); data.revertible = 'bad'; send(data);
  assert.equal(store.snapshot().status,'ready'); assert.match(config.render(store.snapshot(),true),new RegExp(koFixtures.optional_history_errors_preserve_comparisons_real_empty.pattern));
  delete data.revertible; send(data); assert.match(config.render(store.snapshot(),true),new RegExp(koFixtures.optional_history_errors_preserve_comparisons_real_empty.pattern_2));
  send(); store.select('thermal'); store.details(true); send(); assert.equal(store.snapshot().selected,'thermal'); assert.equal(store.snapshot().details,true);
  data.revertible=[]; data.requested.chain=[]; data.requested.layers={}; send(data); assert.equal(store.snapshot().selected,null);
});
test('malformed base data stays distinct, hidden and disposed stores ignore late messages', () => {
  const { store, send, watches }=setup(); send(); const data=raw(); data.applied.runner.generation='0'; send(data);
  assert.equal(store.snapshot().status,'invalid'); assert.equal(store.snapshot().value.runner.generation,0);
  store.setVisible(false); send({},'denied'); assert.equal(store.snapshot().status,'invalid');
  store.setVisible(true); send(); store.destroy(); send({},'denied'); assert.equal(store.snapshot().status,'ready'); assert.deepEqual(watches,[true,false,true,false]);
});
test('server identifiers and history cannot inject markup or expose unrelated fields', () => {
  const data=raw(); data.requested.revision='<img>'; data.revertible[0].card_id='<script>'; data.revertible[0].at='<svg>'; data.secret='/private/unrelated';
  const html=render(data); assert.doesNotMatch(html, /<img>|<script>|<svg>|private\/unrelated/); assert.match(html,/&lt;script&gt;/);
});

test('configuration payload alone cannot certify a failed device read', () => {
  const { store, send }=setup(); send(); const state=store.snapshot(); state.deviceStatus='unavailable';
  const html=config.render(state,true); assert.match(html,new RegExp(koFixtures.configuration_payload_alone_cannot_certify_a_failed.pattern)); assert.doesNotMatch(html,new RegExp(koFixtures.configuration_payload_alone_cannot_certify_a_failed.pattern_2));
});

test('device query success and attempt timestamps remain distinct; stale or invalid metadata overrides an earlier successful read', () => {
  const {store,send}=setup();const data=raw();data.applied.device_query={error:null,attempted_at:'attempt',succeeded_at:'success',stale:false};data.revertible[0].candidate_token='token-1';send(data);
  let html=config.render(store.snapshot(),true);for(const t of [koFixtures.device_query_success_and_attempt_timestamps_remain.text,'attempt',koFixtures.device_query_success_and_attempt_timestamps_remain.text_2,'success'])assert.ok(html.includes(t));assert.equal(store.snapshot().value.history.items[0].token,'token-1');
  data.applied.device_query.stale=true;send(data);assert.equal(store.snapshot().deviceStatus,'unavailable');
  data.applied.device_query={error:null,stale:false};send(data);assert.equal(store.snapshot().deviceStatus,'unavailable');
  data.applied.device_query='broken';send(data);assert.equal(store.snapshot().status,'ready');assert.equal(store.snapshot().deviceStatus,'unavailable');
});

function planned() {
  const data=raw();
  Object.assign(data.revertible[0], {candidate_token:'candidate',expected_revision:'new',changes:{layer:{enabled:{before:false,after:true},when:{before:null,after:'<script>'}},chain:{before:['leaves'],after:['leaves','thermal']}}});
  return data;
}
test('prospective changes preserve false/null/settings/order even when the model is unchanged', () => {
  const data=planned();data.revertible[0].card_id='local:leaves';
  const html=render(data);
  for(const s of [koFixtures.prospective_changes_preserve_false_null_settings_order.text,koFixtures.prospective_changes_preserve_false_null_settings_order.text_2,koFixtures.prospective_changes_preserve_false_null_settings_order.text_3,'false','null',koFixtures.prospective_changes_preserve_false_null_settings_order.text_4,'&lt;script&gt;'])assert.ok(html.includes(s),s);
  assert.doesNotMatch(html,/<script>/);
  assert.equal(config.normalize(data).history.items[0].preview.status,'ready');
});
test('legacy, failed and malformed preview remain viewable but cannot be accepted as a plan', () => {
  assert.equal(config.normalize(raw()).history.items[0].preview.status,'absent');
  const data=planned();data.revertible[0].changes=null;data.revertible[0].changes_error='<img> missing';
  assert.match(render(data),new RegExp(koFixtures.legacy_failed_and_malformed_preview_remain_viewable.pattern));assert.doesNotMatch(render(data),/<img>/);
  data.revertible[0].changes={layer:{},chain:{before:'bad',after:[]}};
  assert.equal(config.normalize(data).history.items[0].preview.status,'invalid');
});
test('revision mismatch and mixed requested/candidate snapshots invalidate only the preview', () => {
  const data=planned();data.revertible[0].expected_revision='other';
  assert.equal(config.normalize(data).history.items[0].preview.status,'invalid');
  data.revertible[0].expected_revision='new';data.revertible[0].current.engine='concurrent.engine';
  const {store,send}=setup();send(data);assert.equal(store.snapshot().status,'ready');
  assert.equal(store.snapshot().value.history.items[0].preview.status,'invalid');
});
test('explicit empty changes mean no changed settings, not missing preview support', () => {
  const data=planned();data.revertible[0].changes={layer:{},chain:null};
  assert.equal(config.normalize(data).history.items[0].preview.status,'ready');
  assert.match(render(data),new RegExp(koFixtures.explicit_empty_changes_mean_no_changed_settings.pattern));
});
