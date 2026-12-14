
const koFixtures = require('./fixtures/ko/tasks.test.json');
require('./fixtures/locale_harness.cjs').install();
const test = require('node:test');
const assert = require('node:assert/strict');
const tasks = require('../../deploy/ops_web/static/desktop/tasks.js');
function item(id, state, extra = {}) {
  return { kind: 'train', id, title: id, state, human_wait: state === 'waiting_human', cancellable: false,
    phase: null, started_at: null, finished_at: null, error: null, result: null, detail: {}, ...extra };
}
function fixture() {
  return { tasks: [item('execution', 'running', { kind: 'execution', detail: { runs: 'train' } }),
    item('leaf', 'waiting_human', { phase: 'review_pending' }), item('pipe', 'failed', { error: koFixtures.shared.error }),
    item('execution', 'running', { kind: 'thermal-analysis', phase: 'custom-phase' })], active: [], human_wait: [] };
}
function setup() {
  let receive;
  const watches = [];
  const bridge = { tasksReady: { connect(fn) { receive = fn; }, disconnect() {} }, watchTasks(value) { watches.push(value); } };
  const store = tasks.createStore(bridge); store.setVisible(true);
  const send = (data = fixture(), status = 'ready') => receive(JSON.stringify({ data, status, receivedAt: '2026-09-09T00:00:00Z' }));
  return { store, send, watches };
}

test('execution slot is excluded from counts; kind and ID together identify jobs', () => {
  const { store, send } = setup(); send();
  const state = store.snapshot();
  assert.equal(state.value.execution.kind, 'execution');
  assert.deepEqual(tasks.counts(state.value), { total: 3, running: 1, waiting: 1, failed: 1 });
  assert.equal(state.value.jobs[2].id, 'execution');
  assert.match(tasks.render(state, true), new RegExp(koFixtures.execution_slot_is_excluded_from_counts_kind.pattern));
  assert.match(tasks.render(state, true), /thermal-analysis/);
});

test('state transitions retain selected identity and never invent progress or actions', () => {
  const { store, send } = setup(); send();
  const key = store.snapshot().selected;
  store.setDetails(true);
  const raw = fixture(); raw.tasks[1] = item('leaf', 'done', { result: { ok: false }, cancellable: true });
  send(raw);
  const state = store.snapshot(), html = tasks.render(state, true);
  assert.equal(state.selected, key); assert.equal(state.details, true);
  assert.equal(tasks.counts(state.value).waiting, 0);
  assert.match(html, new RegExp(koFixtures.state_transitions_retain_selected_identity_and_never.pattern));
  assert.match(html, new RegExp(koFixtures.state_transitions_retain_selected_identity_and_never.pattern_2));
  assert.doesNotMatch(html, /progressbar|[0-9]+%|data-action="(?:cancel|approve|advance)"/);
});

test('new task kinds and new states remain visible without guessing their lifecycle', () => {
  const { store, send } = setup();
  send({ tasks: [item('pipeline', 'paused_by_device', { kind: 'inspection', phase: 'custom phase' })] });
  assert.equal(store.snapshot().status, 'ready');
  assert.match(tasks.render(store.snapshot(), true), new RegExp(koFixtures.new_task_kinds_and_new_states_remain.pattern));
  assert.equal(tasks.counts(store.snapshot().value).running, 0);
  assert.equal(store.snapshot().value.execution, null);
  send({ tasks: [item('pipeline', 'awaiting_operator', { kind: 'inspection', human_wait: true })] });
  store.filter('', 'waiting_human');
  assert.equal(tasks.visibleJobs(store.snapshot()).length, 1);
  assert.equal(tasks.counts(store.snapshot().value).waiting, 1);
});

test('search and state filter survive updates and a removed selection is cleared', () => {
  const { store, send } = setup(); send();
  store.filter('pipe', 'failed'); send();
  assert.equal(tasks.visibleJobs(store.snapshot()).length, 1);
  assert.equal(store.snapshot().selected, JSON.stringify(['train', 'pipe']));
  const raw = fixture(); raw.tasks = raw.tasks.filter(row => row.id !== 'pipe'); send(raw);
  assert.equal(store.snapshot().query, 'pipe'); assert.equal(store.snapshot().filter, 'failed');
  assert.equal(store.snapshot().selected, null);
  assert.match(tasks.render(store.snapshot(), true), new RegExp(koFixtures.search_and_state_filter_survive_updates_and.pattern));
});

test('invalid identities, contradictory states and invalid types retain the last valid data', () => {
  const { store, send } = setup(); send(); const good = store.snapshot().value;
  for (const mutate of [raw => raw.tasks.push(raw.tasks[1]), raw => raw.tasks[1].human_wait = false,
    raw => raw.tasks[0].id = 'other-slot', raw => raw.tasks[1].cancellable = 'yes', raw => raw.tasks[1].id = null]) {
    const raw = fixture(); mutate(raw); send(raw);
    assert.equal(store.snapshot().status, 'invalid'); assert.deepEqual(store.snapshot().value, good);
    assert.match(tasks.render(store.snapshot(), true), new RegExp(koFixtures.invalid_identities_contradictory_states_and_invalid_types.pattern));
  }
  send(); assert.equal(store.snapshot().status, 'ready');
});

test('valid empty and execution-only lists clear job details', () => {
  const { store, send } = setup(); send();
  send({ tasks: [item('execution', 'idle', { kind: 'execution', title: '' })] });
  assert.equal(store.snapshot().selected, null);
  assert.match(tasks.render(store.snapshot(), true), new RegExp(koFixtures.valid_empty_and_execution_only_lists_clear.pattern));
  assert.match(tasks.render(store.snapshot(), true), new RegExp(koFixtures.valid_empty_and_execution_only_lists_clear.pattern_2));
  send({ tasks: [] });
  assert.equal(store.snapshot().value.execution, null);
  assert.doesNotMatch(tasks.render(store.snapshot(), true), new RegExp(koFixtures.valid_empty_and_execution_only_lists_clear.pattern_3));
});

test('endpoint failures and base disconnect mark retained counts and badges as old', () => {
  const { store, send } = setup(); send();
  for (const status of ['unsupported', 'denied', 'offline']) {
    send(null, status); assert.equal(store.snapshot().status, status);
    assert.match(tasks.render(store.snapshot(), true), new RegExp(koFixtures.endpoint_failures_and_base_disconnect_mark_retained.pattern));
  }
  send(); assert.match(tasks.render(store.snapshot(), false), new RegExp(koFixtures.endpoint_failures_and_base_disconnect_mark_retained.pattern_2));
});

test('hidden and destroyed screens ignore late callbacks; visible screen resumes reads', () => {
  const { store, send, watches } = setup(); send();
  store.setVisible(false); send({ tasks: [] });
  assert.equal(store.snapshot().value.jobs.length, 3);
  store.setVisible(true); assert.equal(store.snapshot().status, 'loading'); send();
  store.destroy(); send(null, 'denied');
  assert.equal(store.snapshot().status, 'ready');
  assert.deepEqual(watches, [true, false, true, false]);
});

test('server titles, phases, IDs and errors render as text; opaque detail is not copied', () => {
  const { store, send } = setup();
  send({ tasks: [item('\"><img src=x>', 'failed', { title: '<script>bad()</script>', phase: '<iframe>',
    error: '<svg onload=bad()>', detail: { secret: 'unneeded server internals' } })] });
  const html = tasks.render(store.snapshot(), true);
  assert.doesNotMatch(html, /<script>|<img|<svg|<iframe>/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(JSON.stringify(store.snapshot()), /unneeded server internals/);
});

const hold=()=>({reason_codes:['baseline_fp_short','future_reason'],reasons:[koFixtures.shared.reasons_text,'<img>'],needs_other_data:['baseline_fp_short'],label_fixable:[],next_actions:[koFixtures.shared.next_actions_text],resumable_by_labeling:false,at:'hold-time',inputs:{truth_hash:'not-for-main-UI'}});
function withHold(h=hold(),extra={}) {return {tasks:[item('leaf','waiting_human',{phase:'review_pending',result:{state:'insufficient'},detail:{hold:h},...extra})]};}
test('insufficient hold exposes reasons and data needs without turning it into failure or a resume command',()=>{
  const {store,send}=setup();send(withHold());const html=tasks.render(store.snapshot(),true);
  for(const s of [koFixtures.insufficient_hold_exposes_reasons_and_data_needs.text,koFixtures.insufficient_hold_exposes_reasons_and_data_needs.text_2,koFixtures.insufficient_hold_exposes_reasons_and_data_needs.text_3,'future_reason','&lt;img&gt;','hold-time'])assert.ok(html.includes(s),s);
  assert.doesNotMatch(html,/<img>|data-action="advance"|not-for-main-UI/);
  assert.equal(tasks.counts(store.snapshot().value).failed,0);
});
test('label-only guidance differs from other-data requirements and never promises qualification',()=>{
  const {store,send}=setup();send(withHold({...hold(),needs_other_data:[],resumable_by_labeling:true}));
  assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.label_only_guidance_differs_from_other_data.pattern));
  send(withHold({...hold(),resumable_by_labeling:true}));
  assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.label_only_guidance_differs_from_other_data.pattern_2));
});
test('failed gate, absent reasons and historical holds have distinct meanings',()=>{
  const {store,send}=setup();send(withHold({reason_codes:[],reasons:[],gate_state:'fail'}));
  assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.failed_gate_absent_reasons_and_historical_holds.pattern));
  assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.failed_gate_absent_reasons_and_historical_holds.pattern_2));
  send(withHold(hold(),{phase:'candidate_ready'}));assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.failed_gate_absent_reasons_and_historical_holds.pattern_3));
  send(withHold(hold(),{state:'running',human_wait:false,phase:'training'}));assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.failed_gate_absent_reasons_and_historical_holds.pattern_3));
});
test('optional malformed hold does not discard task identity; null and old responses clear hold',()=>{
  const {store,send}=setup();send(withHold('bad'));assert.equal(store.snapshot().status,'ready');
  assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.optional_malformed_hold_does_not_discard_task.pattern));
  send(withHold(null));assert.doesNotMatch(tasks.render(store.snapshot(),true),/task-hold/);
  send(withHold(undefined,{detail:{}}));assert.doesNotMatch(tasks.render(store.snapshot(),true),/task-hold/);
});
test('hold retained through connection failure is labeled as the last received record',()=>{
  const {store,send}=setup();send(withHold());send({},'offline');
  assert.match(tasks.render(store.snapshot(),true),new RegExp(koFixtures.hold_retained_through_connection_failure_is_labeled.pattern));
});

test('released holds coexist with current holds without affecting task counts or implying approval',()=>{
  const {store,send}=setup();send(withHold(hold(),{detail:{hold:hold(),hold_history:[{at:'released-at',released_by:'advance --yes',reason:koFixtures.released_holds_coexist_with_current_holds_without.reason,was:hold()}]}}));
  const html=tasks.render(store.snapshot(),true);
  for(const s of [koFixtures.released_holds_coexist_with_current_holds_without.text,koFixtures.released_holds_coexist_with_current_holds_without.text_2,koFixtures.released_holds_coexist_with_current_holds_without.text_3,'released-at',koFixtures.released_holds_coexist_with_current_holds_without.text_4,koFixtures.released_holds_coexist_with_current_holds_without.text_5])assert.ok(html.includes(s),s);
  assert.equal(tasks.counts(store.snapshot().value).waiting,1);
  assert.doesNotMatch(html,/not-for-main-UI|truth_hash/);
});
test('input-change releases show changed inputs, missing reason and old hold without exposing hashes',()=>{
  const {store,send}=setup();send(withHold(null,{detail:{hold:null,hold_history:[{released_by:'inputs_changed',changed:['truth_hash','split_plan_sha'],was:hold()}]}}));
  const html=tasks.render(store.snapshot(),true);
  assert.match(html,new RegExp(koFixtures.input_change_releases_show_changed_inputs_missing.pattern));assert.match(html,new RegExp(koFixtures.input_change_releases_show_changed_inputs_missing.pattern_2));assert.doesNotMatch(html,/class="task-hold"|not-for-main-UI/);
});
test('bad history entries are isolated and absent, empty, invalid lists stay distinct',()=>{
  const {store,send}=setup();const show=value=>{send(withHold(null,{detail:value}));return tasks.render(store.snapshot(),true);};
  assert.match(show({}),new RegExp(koFixtures.bad_history_entries_are_isolated_and_absent.pattern));assert.match(show({hold_history:[]}),new RegExp(koFixtures.bad_history_entries_are_isolated_and_absent.pattern_2));
  assert.match(show({hold_history:null}),new RegExp(koFixtures.bad_history_entries_are_isolated_and_absent.pattern_3));
  assert.match(show({hold_history:[null,{released_by:'<img>',reason:'<script>',was:hold()}]}),new RegExp(koFixtures.bad_history_entries_are_isolated_and_absent.pattern_4));
  assert.equal(store.snapshot().status,'ready');assert.doesNotMatch(tasks.render(store.snapshot(),true),/<img>|<script>/);
});
test('history disclosure survives refresh and clears on selection changes; stale history is marked',()=>{
  const {store,send}=setup();const data=withHold(null,{detail:{hold_history:[{was:hold()}]}});send(data);store.setHistoryDetails(true);send(data);
  assert.equal(store.snapshot().historyDetails,true);send({},'offline');assert.match(tasks.render(store.snapshot(),false),new RegExp(koFixtures.history_disclosure_survives_refresh_and_clears_on.pattern));
  send(fixture());store.select(store.snapshot().value.jobs.find(j=>j.id==='pipe').key);assert.equal(store.snapshot().historyDetails,false);
});
