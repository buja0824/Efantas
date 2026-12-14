
const koFixtures = require('./fixtures/ko/models.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test = require('node:test');
const assert = require('node:assert/strict');
const models = require('../../deploy/ops_web/static/desktop/models.js');
const clone = value => JSON.parse(JSON.stringify(value));
function fixture() {
  return { cards: [
    { card_id: 'hf:leaf-detector', source: 'hf', task: 'object-detection', family: 'rtdetr', tier: 'production', license: 'mit', compat_ok: true },
    { card_id: 'local:thermal-map', source: 'local', task: 'thermal-segmentation', family: 'experimental', compat_ok: null },
  ], chain: { device: 'test-edge', updated_at: '2026-09-09 00:00:00', chain_names: ['leaves', 'thermal'], chain: [
    { name: 'leaves', card_id: 'hf:leaf-detector', model: 'leaf-detector', type: 'detect', when: 'always', enabled: true, base: true, target_types: ['leaf'] },
    { name: 'thermal', card_id: 'local:thermal-map', model: 'thermal-map', type: 'custom-analysis', when: 'custom-condition', enabled: false, base: false, target_types: ['pipe'] },
  ] }, remote: { manifest: { layers: {} } }, manifest_synced: true, job: { running: false, title: '', kind: null },
  remote_error: null, lines: [{ msg: 'server internal path /private/secret' }] };
}
function setup() {
  let receive;
  const watches = [];
  const bridge = { modelsReady: { connect(fn) { receive = fn; }, disconnect() {} }, watchModels(value) { watches.push(value); } };
  const store = models.createStore(bridge);
  store.setVisible(true);
  const send = (data = fixture(), status = 'ready') => receive(JSON.stringify({ status, data, receivedAt: '2026-09-09T00:00:00Z' }));
  return { store, send, watches };
}

test('arbitrary domain and model family use the same library and ordered chain', () => {
  const { store, send } = setup(); send();
  const state = store.snapshot();
  assert.deepEqual(state.value.layers.map(layer => layer.name), ['leaves', 'thermal']);
  assert.match(models.render(state, 'models', true), /thermal-segmentation/);
  const html = models.render(state, 'chain', true);
  assert.match(html, /custom-condition/);
  assert.match(html, /pipe/);
  assert.match(html, new RegExp(koFixtures.arbitrary_domain_and_model_family_use_the.pattern));
  assert.match(html, new RegExp(koFixtures.arbitrary_domain_and_model_family_use_the.pattern_2));
  assert.doesNotMatch(JSON.stringify(state), /private\/secret/);
});

test('unknown compatibility and absent remote state never become success or mismatch', () => {
  const raw = fixture(); raw.remote = {}; raw.manifest_synced = false;
  const mapped = models.normalize(raw);
  assert.equal(mapped.sync, 'unknown');
  assert.equal(mapped.cards[1].compatible, null);
  raw.remote_error = 'FileNotFoundError /private/device';
  assert.equal(models.normalize(raw).sync, 'unavailable');
  assert.doesNotMatch(JSON.stringify(models.normalize(raw)), /private/);
});

test('selection and filters persist across refresh; a removed selection is replaced', () => {
  const { store, send } = setup(); send();
  store.filter('thermal', 'thermal-segmentation');
  send();
  assert.equal(store.snapshot().selected, 'local:thermal-map');
  assert.equal(store.snapshot().query, 'thermal');
  const raw = fixture(); raw.cards.pop(); send(raw);
  assert.equal(store.snapshot().selected, null);
  assert.deepEqual(models.visibleCards(store.snapshot()), []);
  store.select('hf:leaf-detector');
  assert.equal(store.snapshot().query, '');
  assert.equal(store.snapshot().task, '');
  assert.equal(store.snapshot().selected, 'hf:leaf-detector');
});

test('card refresh does not reset a valid selection or change the configured chain', () => {
  const { store, send } = setup(); send();
  store.select('local:thermal-map');
  send();
  assert.equal(store.snapshot().selected, 'local:thermal-map');
  assert.equal(store.snapshot().value.layers[1].enabled, false);
});

test('malformed responses preserve the last valid snapshot with a visible stale warning', () => {
  const { store, send } = setup(); send();
  const first = store.snapshot().value;
  for (const mutate of [raw => raw.cards.push(clone(raw.cards[0])), raw => raw.chain.chain_names.reverse(),
    raw => raw.chain.chain[0].enabled = 'yes', raw => raw.cards[0].compat_ok = 1]) {
    const raw = fixture(); mutate(raw); send(raw);
    assert.equal(store.snapshot().status, 'invalid');
    assert.deepEqual(store.snapshot().value, first);
    assert.match(models.render(store.snapshot(), 'models', true), new RegExp(koFixtures.malformed_responses_preserve_the_last_valid_snapshot.pattern));
  }
  send(); assert.equal(store.snapshot().status, 'ready');
});

test('valid empty arrays clear old cards, chain and detail selection', () => {
  const { store, send } = setup(); send();
  const raw = fixture(); raw.cards = []; raw.chain.chain = []; raw.chain.chain_names = [];
  send(raw);
  assert.equal(store.snapshot().selected, null);
  assert.match(models.render(store.snapshot(), 'models', true), new RegExp(koFixtures.valid_empty_arrays_clear_old_cards_chain.pattern));
  assert.match(models.render(store.snapshot(), 'chain', true), new RegExp(koFixtures.valid_empty_arrays_clear_old_cards_chain.pattern_2));
  assert.doesNotMatch(models.render(store.snapshot(), 'models', true), /leaf-detector/);
});

test('missing cards remain visible in the chain; fallback only matches a model identifier', () => {
  const raw = fixture(); raw.chain.chain[0].card_id = null;
  assert.equal(models.normalize(raw).layers[0].cardId, 'hf:leaf-detector');
  raw.chain.chain[0].model = 'unregistered';
  const state = { value: models.normalize(raw), status: 'ready', query: '', task: '', selected: null };
  assert.match(models.render(state, 'chain', true), new RegExp(koFixtures.missing_cards_remain_visible_in_the_chain.pattern));
  assert.equal(state.value.layers[0].cardId, '');
});

test('optional endpoint errors are distinct and hidden or disposed views ignore late data', () => {
  const { store, send, watches } = setup(); send();
  for (const status of ['unsupported', 'denied', 'offline']) { send(null, status); assert.equal(store.snapshot().status, status); }
  store.setVisible(false); send();
  assert.equal(store.snapshot().status, 'offline');
  store.setVisible(true); send();
  assert.equal(store.snapshot().status, 'ready');
  store.destroy(); send(null, 'denied');
  assert.equal(store.snapshot().status, 'ready');
  assert.deepEqual(watches, [true, false, true, false]);
});

test('model identifiers, metadata and filters are escaped in HTML and attributes', () => {
  const { store, send } = setup(); const raw = fixture();
  raw.cards[0].card_id = '\"><img src=x onerror=alert(1)>';
  raw.cards[0].family = '<script>bad()</script>'; send(raw);
  const html = models.render(store.snapshot(), 'models', true);
  assert.doesNotMatch(html, /<img|<script>/);
  assert.match(html, /&lt;script&gt;/);
  store.filter('\" onfocus=alert(1)', '');
  assert.match(models.render(store.snapshot(), 'models', true), /value="&quot; onfocus=alert\(1\)"/);
});

test('null activation and unknown conditions remain explicit, never silently enabled', () => {
  const { store, send } = setup(); const raw = fixture();
  delete raw.chain.chain[0].enabled; delete raw.chain.chain[0].when; send(raw);
  const html = models.render(store.snapshot(), 'chain', true);
  assert.match(html, new RegExp(koFixtures.null_activation_and_unknown_conditions_remain_explicit.pattern)); assert.match(html, new RegExp(koFixtures.null_activation_and_unknown_conditions_remain_explicit.pattern_2));
});

test('card extensions distinguish missing, null and empty without inferring support from family', () => {
  const { store, send } = setup(); const raw = fixture(); send(raw);
  assert.match(models.render(store.snapshot(), 'models', true), new RegExp(koFixtures.card_extensions_distinguish_missing_null_and_empty.pattern));
  Object.assign(raw.cards[0], { adapter: null, targets: null, known_limits: [] }); send(raw);
  let html = models.render(store.snapshot(), 'models', true);
  assert.match(html, new RegExp(koFixtures.card_extensions_distinguish_missing_null_and_empty.pattern_2)); assert.match(html, new RegExp(koFixtures.card_extensions_distinguish_missing_null_and_empty.pattern_3)); assert.match(html, new RegExp(koFixtures.card_extensions_distinguish_missing_null_and_empty.pattern_4));
  Object.assign(raw.cards[0], { adapter: 'custom_leaf', targets: { leaf: ['healthy', 'yellow'] }, known_limits: [koFixtures.card_extensions_distinguish_missing_null_and_empty.known_limits_text] }); send(raw);
  html = models.render(store.snapshot(), 'models', true);
  for (const text of ['custom_leaf', 'healthy, yellow', koFixtures.card_extensions_distinguish_missing_null_and_empty.text]) assert.ok(html.includes(text));
});
test('malformed extensions do not erase basic cards or create a support verdict', () => {
  const { store, send } = setup(); const raw = fixture(); raw.cards[0].known_limits = 'wrong'; send(raw);
  assert.equal(store.snapshot().status, 'ready'); assert.equal(store.snapshot().value.cards[0].extensions.status, 'invalid');
  assert.match(models.render(store.snapshot(), 'models', true), new RegExp(koFixtures.malformed_extensions_do_not_erase_basic_cards.pattern));
});
test('adapter catalog and per-layer requirements preserve server reasons and unknown families', () => {
  const { store, send } = setup(); const raw = fixture(); raw.adapters = { supported: { future: { role: 'custom', needs: ['graph'], note: koFixtures.adapter_catalog_and_per_layer_requirements_preserve.note }, cosine_head: { role: 'aux', needs: [], note: koFixtures.adapter_catalog_and_per_layer_requirements_preserve.note_2 } },
    layers: { leaves: { family: 'rtdetr', unsupported: null }, thermal: { family: 'future', unsupported: koFixtures.adapter_catalog_and_per_layer_requirements_preserve.unsupported } } }; send(raw);
  const html = models.render(store.snapshot(), 'chain', true);
  for (const text of [koFixtures.adapter_catalog_and_per_layer_requirements_preserve.text, koFixtures.adapter_catalog_and_per_layer_requirements_preserve.text_2, koFixtures.adapter_catalog_and_per_layer_requirements_preserve.text_3, koFixtures.adapter_catalog_and_per_layer_requirements_preserve.text_4, koFixtures.adapter_catalog_and_per_layer_requirements_preserve.text_5]) assert.ok(html.includes(text));
  delete raw.adapters.layers.leaves.unsupported; send(raw);
  assert.match(models.render(store.snapshot(), 'chain', true), new RegExp(koFixtures.adapter_catalog_and_per_layer_requirements_preserve.pattern));
});
test('absent, malformed and empty adapter catalogs remain distinct from successful checks', () => {
  const { store, send } = setup(); const raw = fixture(); send(raw);
  assert.match(models.render(store.snapshot(), 'chain', true), new RegExp(koFixtures.absent_malformed_and_empty_adapter_catalogs_remain.pattern));
  raw.adapters = { supported: [], layers: {} }; send(raw);
  assert.equal(store.snapshot().status, 'ready'); assert.match(models.render(store.snapshot(), 'chain', true), new RegExp(koFixtures.absent_malformed_and_empty_adapter_catalogs_remain.pattern_2));
  raw.adapters = { supported: {}, layers: {} }; send(raw);
  assert.match(models.render(store.snapshot(), 'chain', true), new RegExp(koFixtures.absent_malformed_and_empty_adapter_catalogs_remain.pattern_3));
});
test('extensions, target mapping and adapter descriptions cannot inject markup', () => {
  const { store, send } = setup(); const raw = fixture(); Object.assign(raw.cards[0], { adapter: '<img>', targets: { '<svg>': ['<script>'] }, known_limits: ['<img>'] });
  raw.adapters = { supported: { '<img>': { role: '<script>', needs: ['<svg>'], note: '<img>' } }, layers: {} }; send(raw);
  for (const route of ['models', 'chain']) { const html = models.render(store.snapshot(), route, true); assert.doesNotMatch(html, /<img>|<svg>|<script>/); assert.match(html, /&lt;img&gt;/); }
});

test('adapter roles support dual-role OWL and retain old single-role data without guessing',()=>{
 const raw=fixture();raw.adapters={supported:{owlvit:{role:'attribute',roles:['attribute','detect'],needs:['engine']}},layers:{}};
 assert.deepEqual(models.normalize(raw).adapters.supported[0].roles,['attribute','detect']);
 delete raw.adapters.supported.owlvit.roles;assert.deepEqual(models.normalize(raw).adapters.supported[0].roles,['attribute']);
 for(const roles of ['detect',[],[null]]){raw.adapters.supported.owlvit.roles=roles;assert.equal(models.normalize(raw).adapters.status,'invalid');}
});
