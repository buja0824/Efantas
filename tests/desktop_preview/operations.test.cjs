
const koFixtures = require('./fixtures/ko/operations.test.json');
require('./fixtures/locale_harness.cjs').install();
const { test } = require('node:test');
const assert = require('node:assert/strict');
const ops = require('../../deploy/ops_web/static/desktop/operations.js');
const aux = () => ({ configured: true, enabled: true, compound: true, runner_mode: 'auto', candidate_file: '/private/model.json',
  attached: { candidate_id: 'sample', tau: 0, delta: 0, valid_s: 5, approved_by: 'fixture' } });
const policy = () => ({ active: true, query_id: 'q1', policy: { priority: ['unknown', 'size'], object_class_order: ['bus'] }, cooldown_s: 0,
  keys: { size: koFixtures.shared.size_description }, default: { priority: ['state_margin'], object_class_order: [] } });
const currentAux = () => ({ ...aux(), at: '2026-09-09 12:00:00', query_id: 'q1', generation: 0, search_status: 'running',
  requested: { runner_mode: 'auto', enabled: true },
  applied: { runner_mode: 'auto', query_id: 'q1', started_at: '2026-09-09 11:00:00', channels: ['cam1'] }, in_sync: true,
  candidate: { configured: true, ok: true, error: null, candidate_id: 'sample', approved_by: 'fixture', kind: 'clip' } });
test('group absence and explicit empty list remain distinct with legacy attached metadata', () => {
  assert.equal(ops.normalizeAux(aux()).groups, null);
  assert.deepEqual(ops.normalizeAux({ ...aux(), groups: {} }).groups, []);
  assert.ok(screen({ ...aux(), groups: {} }).includes(koFixtures.group_absence_and_explicit_empty_list_remain.includes_text));
});
test('arbitrary auxiliary groups retain subject, unknown purpose and zero thresholds', () => {
  const a = { ...currentAux(), control_scope: 'all_groups', groups: {
    loaded: { group: 'loaded', subject: 'forklift', labels: ['yes', 'no'], enabled: true, delta: 0 },
    custom: { group: 'custom', subject: null, labels: null, enabled: false, used_for: null } } };
  const groups = ops.normalizeAux(a).groups;
  assert.equal(groups[0].subject, 'forklift'); assert.equal(groups[0].delta, 0); assert.equal(groups[1].usedFor, '');
  const html = screen(a); assert.ok(html.includes('forklift')); assert.ok(html.includes(koFixtures.arbitrary_auxiliary_groups_retain_subject_unknown_purpose.includes_text));
  assert.ok(html.includes(koFixtures.arbitrary_auxiliary_groups_retain_subject_unknown_purpose.includes_text_2)); assert.ok(!html.includes(koFixtures.arbitrary_auxiliary_groups_retain_subject_unknown_purpose.includes_text_3));
});
test('off means all groups disabled when server reports all_groups scope', () => {
  const a = { ...aux(), groups: {}, control_scope: 'all_groups', runner_mode: 'off', enabled: false };
  const html = screen(a); assert.ok(html.includes(koFixtures.off_means_all_groups_disabled_when_server.includes_text)); assert.ok(!html.includes(koFixtures.off_means_all_groups_disabled_when_server.includes_text_2));
});
test('malformed groups are rejected and group identifiers are escaped', () => {
  for (const groups of [null, [], { a: { group: 'b', enabled: true } }, { a: { group: 'a', enabled: 'true' } }]) assert.throws(() => ops.normalizeAux({ ...aux(), groups }));
  const html = screen({ ...aux(), groups: { '<img>': { group: '<img>', subject: '<script>', enabled: true } } });
  assert.ok(html.includes('&lt;img&gt;')); assert.ok(!html.includes('<script>'));
});
function fixture() {
  const handlers = new Set(), calls = [];
  const bridge = { operationsReady: { connect: fn => handlers.add(fn), disconnect: fn => handlers.delete(fn) }, watchOperations: value => calls.push(value) };
  const store = ops.createStore(bridge);
  const send = (name, data, status = 'ready') => handlers.forEach(fn => fn(JSON.stringify({ name, data, status, receivedAt: '2026-09-09T00:00:00Z' })));
  return { store, send, calls, handlers };
}
test('auxiliary metadata keeps zero thresholds without leaking a server file path', () => {
  const data = ops.normalizeAux(aux());
  assert.equal(data.attached.delta, 0);
  assert.equal(data.attached.tau, 0);
  assert.equal(data.attached.promptSet, '');
  assert.ok(!JSON.stringify(data).includes('/private'));
});
test('incorrect booleans and contradictory settings are rejected', () => {
  for (const changes of [{ enabled: 'false' }, { configured: null }, { attached: [] }, { runner_mode: 'off' }]) {
    assert.throws(() => ops.normalizeAux({ ...aux(), ...changes }));
  }
  assert.equal(ops.normalizeAux({ ...aux(), runner_mode: 'future' }).mode, 'future');
});
test('report order and unknown keys are preserved; defaults never replace current policy', () => {
  const data = ops.normalizePolicy(policy());
  assert.deepEqual(data.policy.priority, ['unknown', 'size']);
  assert.equal(data.cooldown, 0);
  assert.equal(ops.normalizePolicy({ ...policy(), active: false, policy: null }).policy, null);
  assert.throws(() => ops.normalizePolicy({ ...policy(), policy: { priority: 'size', object_class_order: [] } }));
});
test('one failed endpoint retains its own last value while the other updates', () => {
  const f = fixture(); f.store.setVisible(true);
  f.send('aux', aux()); f.send('policy', policy());
  f.send('aux', null, 'unsupported');
  f.send('policy', { ...policy(), cooldown_s: 20 });
  const state = f.store.snapshot();
  assert.equal(state.aux.status, 'unsupported'); assert.equal(state.aux.value.attached.id, 'sample');
  assert.equal(state.policy.status, 'ready'); assert.equal(state.policy.value.cooldown, 20);
  assert.equal(state.aux.updatedAt, '2026-09-09T00:00:00.000Z');
});
test('valid empty state clears previous candidates and policy; malformed state does not', () => {
  const f = fixture(); f.store.setVisible(true); f.send('aux', aux()); f.send('policy', policy());
  f.send('aux', {}); assert.equal(f.store.snapshot().aux.status, 'invalid');
  assert.equal(f.store.snapshot().aux.value.attached.id, 'sample');
  f.send('aux', { ...aux(), configured: false, attached: null });
  f.send('policy', { ...policy(), active: false, query_id: null, policy: null });
  assert.equal(f.store.snapshot().aux.value.attached, null); assert.equal(f.store.snapshot().policy.value.policy, null);
});
test('hidden or disposed screen ignores late callbacks and marks cached data stale on return', () => {
  const f = fixture(); f.send('aux', aux()); assert.equal(f.store.snapshot().aux.value, null);
  f.store.setVisible(true); f.send('aux', aux()); f.store.setVisible(false);
  f.send('aux', { ...aux(), attached: null }); assert.equal(f.store.snapshot().aux.value.attached.id, 'sample');
  f.store.setVisible(true); assert.equal(f.store.snapshot().aux.status, 'loading');
  f.store.destroy(); assert.equal(f.handlers.size, 0); assert.deepEqual(f.calls, [true, false, true, false]);
});
test('rendered policy explains inactive class ordering and mismatched query', () => {
  const f = fixture(); f.store.setVisible(true); f.send('aux', { ...aux(), runner_mode: 'off', enabled: false }); f.send('policy', policy());
  const html = ops.render(f.store.snapshot(), { id: 'other' }, true);
  assert.ok(html.includes(koFixtures.rendered_policy_explains_inactive_class_ordering_and.includes_text));
  assert.ok(html.includes(koFixtures.rendered_policy_explains_inactive_class_ordering_and.includes_text_2));
  assert.ok(html.includes(koFixtures.rendered_policy_explains_inactive_class_ordering_and.includes_text_3));
  assert.ok(!/type="checkbox"|data-action="(?:set|toggle)/.test(html));
});
test('API descriptions and candidate metadata render as text, including prototype-like keys', () => {
  const f = fixture(); f.store.setVisible(true);
  f.send('aux', { ...aux(), attached: { candidate_id: '<img src=x>', approved_by: '<script>bad()</script>' } });
  f.send('policy', { ...policy(), policy: { priority: ['toString', '<script>'], object_class_order: ['<img>'] }, keys: { '<script>': '<img onerror=x>' } });
  const html = ops.render(f.store.snapshot(), null, false);
  assert.ok(html.includes('&lt;img src=x&gt;')); assert.ok(html.includes('&lt;img onerror=x&gt;'));
  assert.ok(!html.includes('<img')); assert.ok(!html.includes('<script>')); assert.ok(!html.includes('[native code]'));
});
function screen(data, policyData = policy(), connected = true, task = { id: 'q1' }) {
  const f = fixture(); f.store.setVisible(true); f.send('aux', data); f.send('policy', policyData);
  assert.equal(f.store.snapshot().aux.status, 'ready');
  return ops.render(f.store.snapshot(), task, connected);
}
test('current API separates request, last start and file validation without asserting runner liveness', () => {
  const normalized = ops.normalizeAux(currentAux());
  assert.equal(normalized.generation, 0);
  assert.deepEqual(normalized.applied.channels, ['cam1']);
  const html = screen(currentAux());
  for (const phrase of [koFixtures.current_api_separates_request_last_start_and.text, koFixtures.current_api_separates_request_last_start_and.text_2, '11:00:00', koFixtures.current_api_separates_request_last_start_and.text_3, koFixtures.current_api_separates_request_last_start_and.text_4, koFixtures.current_api_separates_request_last_start_and.text_5]) assert.ok(html.includes(phrase), phrase);
  assert.ok(!html.includes('/private'));
});
test('requesting off does not rewrite the last applied auto record, even if in_sync is contradictory', () => {
  const a = currentAux(); a.enabled = false; a.runner_mode = 'off'; a.requested = { enabled: false, runner_mode: 'off' };
  for (const sync of [false, true]) {
    a.in_sync = sync;
    const html = screen(a);
    assert.ok(html.includes(koFixtures.requesting_off_does_not_rewrite_the_last.includes_text));
    assert.ok(html.includes(koFixtures.requesting_off_does_not_rewrite_the_last.includes_text_2));
    assert.ok(!html.includes(koFixtures.requesting_off_does_not_rewrite_the_last.includes_text_3));
  }
});
test('cleared and legacy application records are different from a confirmed match', () => {
  const a = currentAux(); a.search_status = 'stopped'; a.in_sync = false;
  a.applied = { runner_mode: null, query_id: null, started_at: null, channels: null };
  let html = screen(a);
  assert.ok(html.includes(koFixtures.cleared_and_legacy_application_records_are_different.includes_text)); assert.ok(html.includes(koFixtures.cleared_and_legacy_application_records_are_different.includes_text_2)); assert.ok(!html.includes('11:00:00'));
  a.applied = null; assert.ok(screen(a).includes(koFixtures.cleared_and_legacy_application_records_are_different.includes_text));
  html = screen(aux());
  assert.ok(html.includes(koFixtures.cleared_and_legacy_application_records_are_different.includes_text_3));
  assert.ok(html.includes(koFixtures.cleared_and_legacy_application_records_are_different.includes_text_4));
  assert.ok(!html.includes(koFixtures.cleared_and_legacy_application_records_are_different.includes_text_5));
});
test('application query mismatch and unconfirmed sync are not presented as successful application', () => {
  const a = currentAux(); a.applied.query_id = 'old-query';
  assert.ok(screen(a).includes(koFixtures.application_query_mismatch_and_unconfirmed_sync_are.includes_text));
  a.applied.query_id = 'q1'; a.in_sync = false;
  assert.ok(screen(a).includes(koFixtures.application_query_mismatch_and_unconfirmed_sync_are.includes_text_2));
  delete a.in_sync; assert.ok(!screen(a).includes(koFixtures.application_query_mismatch_and_unconfirmed_sync_are.includes_text_3));
  a.in_sync = true; a.query_id = null; a.applied.query_id = null;
  assert.ok(!screen(a, { ...policy(), query_id: null }, true, null).includes(koFixtures.application_query_mismatch_and_unconfirmed_sync_are.includes_text_3));
});
test('file errors retain actionable reasons while removing exception text and paths from the view model', () => {
  const cases = [['FileNotFoundError: /private/missing.json', koFixtures.file_errors_retain_actionable_reasons_while_removing.cases_text], ['PermissionError: C:\\private\\candidate.json', koFixtures.file_errors_retain_actionable_reasons_while_removing.cases_text_2],
    [koFixtures.file_errors_retain_actionable_reasons_while_removing.cases_text_3, koFixtures.file_errors_retain_actionable_reasons_while_removing.cases_text_4], ['JSONDecodeError: /private/secret', koFixtures.file_errors_retain_actionable_reasons_while_removing.cases_text_5],
    ['RuntimeError: <img src=x> /private/secret', koFixtures.file_errors_retain_actionable_reasons_while_removing.cases_text_6]];
  for (const [error, reason] of cases) {
    const a = currentAux(); a.candidate = { configured: true, ok: false, error };
    const data = JSON.stringify(ops.normalizeAux(a)); const html = screen(a);
    assert.ok(html.includes(reason)); assert.ok(!data.includes('private')); assert.ok(!data.includes('src=x'));
    assert.ok(html.includes(koFixtures.file_errors_retain_actionable_reasons_while_removing.includes_text)); assert.ok(!html.includes(koFixtures.file_errors_retain_actionable_reasons_while_removing.includes_text_2));
  }
});
test('valid candidate and attached candidate remain separate and unconfigured clears validation', () => {
  const a = currentAux(); a.candidate.candidate_id = 'next-candidate';
  assert.ok(screen(a).includes(koFixtures.valid_candidate_and_attached_candidate_remain_separate.includes_text));
  a.configured = false; a.candidate = { configured: false, ok: false, error: null };
  const html = screen(a);
  assert.ok(html.includes(koFixtures.valid_candidate_and_attached_candidate_remain_separate.includes_text_2));
  assert.ok(html.includes(koFixtures.valid_candidate_and_attached_candidate_remain_separate.includes_text_3));
  assert.ok(!html.includes(koFixtures.valid_candidate_and_attached_candidate_remain_separate.includes_text_4));
});
test('malformed extended responses retain previous data, then a valid cleared record replaces it', () => {
  const f = fixture(); f.store.setVisible(true); f.send('aux', currentAux());
  for (const change of [{ generation: -1 }, { generation: 1.5 }, { generation: '2' }, { at: {} }, { query_id: [] },
    { search_status: false }, { applied: {} }, { applied: { runner_mode: 'auto', channels: 'cam1' } }, { in_sync: 'true' },
    { candidate: null }, { candidate: { configured: true, ok: 'true' } }, { requested: { enabled: false, runner_mode: 'off' } },
    { candidate: { configured: false, ok: true, candidate_id: 'bad' } }]) {
    f.send('aux', { ...currentAux(), ...change });
    assert.equal(f.store.snapshot().aux.status, 'invalid', JSON.stringify(change));
    assert.equal(f.store.snapshot().aux.value.applied.startedAt, '2026-09-09 11:00:00');
  }
  f.send('aux', { ...currentAux(), applied: null, in_sync: false, attached: null });
  assert.equal(f.store.snapshot().aux.value.applied, null); assert.equal(f.store.snapshot().aux.value.attached, null);
  assert.throws(() => ops.normalizePolicy({ ...policy(), generation: '0' }));
});
test('current query and separate endpoint generations are checked without treating absence as generation zero', () => {
  const a = currentAux(), p = { ...policy(), generation: 0, search_status: 'running' };
  assert.ok(!screen(a, p).includes('operation-snapshot-warning'));
  assert.ok(screen(a, { ...p, generation: 1 }).includes('operation-snapshot-warning'));
  assert.ok(screen(a, { ...p, search_status: 'stopped' }).includes('operation-snapshot-warning'));
  assert.ok(screen(a, { ...p, query_id: 'other' }).includes('operation-snapshot-warning'));
  assert.ok(screen(a, p, true, { id: 'new-search' }).includes(koFixtures.current_query_and_separate_endpoint_generations_are.includes_text));
  assert.ok(!screen(a, policy()).includes('operation-snapshot-warning'));
});
test('stale or disconnected panels are labelled historical and not compared with fresh state', () => {
  const a = currentAux();
  assert.ok(screen(a, policy(), false).includes(koFixtures.stale_or_disconnected_panels_are_labelled_historical.includes_text));
  assert.ok(!screen(a, { ...policy(), generation: 2 }, false).includes('operation-snapshot-warning'));
  const f = fixture(); f.store.setVisible(true); f.send('aux', a); f.send('policy', { ...policy(), generation: 2 });
  f.send('aux', null, 'offline');
  assert.ok(!ops.render(f.store.snapshot(), { id: 'other' }, true).includes('operation-snapshot-warning'));
});
test('extended text is escaped, including applied channels and unfamiliar states', () => {
  const a = currentAux();
  a.applied.channels = ['<img src=x>']; a.at = '<script>server</script>'; a.applied.started_at = '<svg onload=x>';
  a.search_status = '<unknown>'; a.candidate.approved_by = '<script>approval</script>';
  const html = screen(a);
  assert.ok(html.includes('&lt;img src=x&gt;')); assert.ok(html.includes('&lt;unknown&gt;'));
  assert.ok(!html.includes('<img')); assert.ok(!html.includes('<script>')); assert.ok(!html.includes('<svg'));
});
