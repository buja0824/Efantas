
const koFixtures = require('./fixtures/ko/notice_dismiss.test.json');
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {create} = require('../../deploy/ops_web/static/desktop/action-notice.js');

// A blocked-action notice closes once its cause is gone; plain notices keep their timer.
function env(controls = []) {
  const document = {querySelectorAll:() => controls, addEventListener(){}, removeEventListener(){}};
  return create({document, setTimeout:() => 1, clearTimeout(){}});
}
const blockedControl = (state, extra = {}) => ({isConnected:true, id:'', getAttribute:name => name === 'aria-disabled' ? state.value : name === 'data-blocked-key' ? 'plan' : null, ...extra});

test('a blocked-control notice closes when the control is no longer blocked', () => {
  const state = {value:'true'}, api = env();
  api.show({message:koFixtures.a_blocked_control_notice_closes_when_the.message, key:'plan', origin:blockedControl(state), source:'blocked'});
  api.refresh(); assert.equal(api.snapshot().visible, true);
  state.value = 'false'; api.refresh(); assert.equal(api.snapshot().visible, false);
});
test('after a re-render the notice follows the control with the same key, and closes when it disappears', () => {
  const state = {value:'true'}, controls = [blockedControl(state)], api = env(controls);
  api.show({message:koFixtures.after_a_re_render_the_notice_follows.message, key:'plan', origin:{isConnected:false}, source:'blocked'});
  api.refresh(); assert.equal(api.snapshot().visible, true);
  controls.length = 0; api.refresh(); assert.equal(api.snapshot().visible, false);
});
test('an invalid-field notice closes once the field is valid', () => {
  const field = {isConnected:true, validity:{valid:false}}, api = env();
  api.show({message:koFixtures.an_invalid_field_notice_closes_once_the.message, origin:field, source:'invalid'});
  api.refresh(); assert.equal(api.snapshot().visible, true);
  field.validity.valid = true; api.refresh(); assert.equal(api.snapshot().visible, false);
});
test('plain status notices are not closed by refresh', () => {
  const api = env();
  api.show({message:koFixtures.plain_status_notices_are_not_closed_by.message});
  api.refresh(); assert.equal(api.snapshot().visible, true);
});
test('moving to another screen closes the notice', () => {
  const listeners = {}, previous = globalThis.addEventListener;
  globalThis.addEventListener = (name, fn) => { listeners[name] = fn; };
  try {
    const api = env();
    api.show({message:koFixtures.moving_to_another_screen_closes_the_notice.message});
    assert.equal(typeof listeners.hashchange, 'function');
    listeners.hashchange(); assert.equal(api.snapshot().visible, false);
  } finally { globalThis.addEventListener = previous; }
});
