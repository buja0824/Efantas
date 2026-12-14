
const koFixtures = require('./fixtures/ko/capability.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test = require('node:test');
const assert = require('node:assert/strict');
const capability = require('../../deploy/ops_web/static/desktop/capability.js');
const api = require('../../deploy/ops_web/static/desktop/api-data.js');
const cap = () => ({ query_id: 'q1', verdict: 'degraded', summary: koFixtures.shared.summary, chain: { detector: 'sample/det', attribute_matcher: 'sample/clip' },
  tags: [{ tag: 'weak_group', severity: 'high', target_type: 'leaf', group: 'leaf_color', detail: koFixtures.shared.detail, effect: koFixtures.shared.effect,
    evidence: { accuracy: 0, n: 0, dataset: koFixtures.shared.dataset, source: '/private/fixture.json' } }] });
const context = { connected: true, lastUpdated: '2026-09-09T00:00:00Z', task: { id: 'q1', status: 'running' } };
const render = (value, state = context) => capability.render(capability.fromSearch({ query_id: 'q1', capability: value }), state);
test('measurements preserve zero and show their dataset, count and request effect', () => {
  const html = render(cap());
  for (const text of ['0%', koFixtures.measurements_preserve_zero_and_show_their_dataset.text, koFixtures.measurements_preserve_zero_and_show_their_dataset.text_2, koFixtures.measurements_preserve_zero_and_show_their_dataset.text_3, 'leaf_color', koFixtures.measurements_preserve_zero_and_show_their_dataset.text_4]) assert.ok(html.includes(text), text);
  assert.ok(!html.includes('/private')); assert.ok(html.includes('fixture.json'));
});
test('cannot reports capability without changing task status or adding a command', () => {
  const raw = { search: { query_id: 'q1', status: 'running', capability: { ...cap(), verdict: 'cannot' } }, events: [] };
  const mapped = api.normalize({ cams: {} }, raw);
  assert.equal(mapped.task.status, 'running'); assert.equal(mapped.task.capability.value.verdict, 'cannot');
  const html = render(raw.search.capability);
  assert.ok(html.includes(koFixtures.cannot_reports_capability_without_changing_task_status.includes_text)); assert.ok(!html.includes('<button'));
});
test('missing, null, malformed and mismatched judgments never become cannot or ok', () => {
  for (const [search, status] of [[null, 'no_query'], [{ query_id: 'q1' }, 'absent'], [{ query_id: 'q1', capability: null }, 'unavailable'],
    [{ query_id: 'q1', capability: {} }, 'invalid'], [{ query_id: 'q1', capability: { ...cap(), query_id: 'old' } }, 'mismatch'],
    [{ query_id: 'q1', capability: { ...cap(), query_id: null } }, 'unbound']]) {
    const mapped = capability.fromSearch(search); assert.equal(mapped.status, status); assert.equal(mapped.value, null);
  }
});
test('invalid optional judgment leaves base connection and current task readable', () => {
  const raw = { search: { query_id: 'q1', status: 'running', capability: { ...cap(), tags: 'bad' } }, events: [] };
  const mapped = api.normalize({ cams: {} }, raw);
  assert.equal(mapped.task.status, 'running'); assert.equal(mapped.task.capability.status, 'invalid');
  raw.search.query_id = 'q2'; raw.search.capability = cap();
  assert.equal(api.normalize({ cams: {} }, raw).task.capability.status, 'mismatch');
});
test('offline and stopped judgments retain explicit historical meaning', () => {
  const html = render(cap(), { ...context, connected: false, task: { id: 'q1', status: 'stopped' } });
  assert.ok(html.includes(koFixtures.offline_and_stopped_judgments_retain_explicit_historical.includes_text)); assert.ok(html.includes(koFixtures.offline_and_stopped_judgments_retain_explicit_historical.includes_text_2)); assert.ok(html.includes(koFixtures.offline_and_stopped_judgments_retain_explicit_historical.includes_text_3));
});
test('ok without limitations shows no banner; unknown tag and severity stay visible', () => {
  assert.equal(render({ ...cap(), verdict: 'ok', tags: [] }), '');
  const value = cap(); value.tags[0].tag = 'new_domain_rule'; value.tags[0].severity = 'future';
  const html = render(value); assert.ok(html.includes('new_domain_rule')); assert.ok(html.includes('future'));
});
test('all textual explanation and evidence fields render as escaped text', () => {
  const value = cap(); value.summary = '<script>bad()</script>'; value.tags[0].effect = '<img src=x>'; value.tags[0].evidence.dataset = '<svg>';
  const html = render(value); assert.ok(!/<script>|<img|<svg>/.test(html)); assert.ok(html.includes('&lt;svg&gt;'));
});
test('invalid measured values cannot masquerade as scientific evidence', () => {
  for (const evidence of [{ accuracy: 1.2 }, { accuracy: '0.8' }, { n: -1 }, { n: 1.2 }, []]) {
    const value = cap(); value.tags[0].evidence = evidence;
    assert.equal(capability.fromSearch({ query_id: 'q1', capability: value }).status, 'invalid');
  }
  const value = cap(); value.tags[0].evidence = null; assert.ok(render(value).includes(koFixtures.invalid_measured_values_cannot_masquerade_as_scientific.includes_text));
});

test('multiple detectors survive normalization and appear even for an ok query',()=>{
 const raw={...cap(),verdict:'ok',tags:[],chain:{detector:'primary',detectors:['primary','<plate>']}};
 assert.deepEqual(capability.normalize(raw).detectors,['primary','<plate>']);
 const html=render(raw);assert.match(html,new RegExp(koFixtures.multiple_detectors_survive_normalization_and_appear_even.pattern));assert.ok(html.includes('&lt;plate&gt;'));assert.ok(!html.includes('<plate>'));
 assert.deepEqual(capability.normalize(cap()).detectors,['sample/det']);
 assert.throws(()=>capability.normalize({...raw,chain:{detectors:'wrong'}}));
 const unknown=capability.normalize({...raw,chain:{detectors:[null]}});
 assert.deepEqual(unknown.detectors,['Model information not provided']);
 assert.deepEqual(unknown.detectorMessageKeys,['device_capability.model_information_not_provided']);
 assert.match(render({...raw,chain:{detectors:[null,'known']}}),new RegExp(koFixtures.multiple_detectors_survive_normalization_and_appear_even.pattern_2));
});
