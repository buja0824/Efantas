'use strict';
// The in-app viewer lets a page's region chooser be used on the enlarged picture: a drag draws a new rectangle like a
// screenshot tool, measured on the picture as it is drawn now (zoomed and scrolled), and the region in use is drawn
// over the picture. Without a chooser the viewer stays as it was. Synthetic DOM (mini_dom.cjs) only.
const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path');
const { createPage } = require('./mini_dom.cjs');
const desktop = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');
const read = name => fs.readFileSync(path.join(desktop, name), 'utf8');
const PICTURE = 'data:image/jpeg;base64,c3ludGhldGlj';
// Values from the page's own realm, compared as plain numbers rounded past floating-point noise.
const near = (actual, expected) => assert.deepEqual(Array.from(actual, n => Math.round(n * 1e6) / 1e6), expected);

function viewerPage({ steps = false } = {}) {
  const page = createPage(['locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js', ...(steps ? ['process-steps.js'] : []), 'image-viewer.js'], read);
  page.context.EfantasLocale.setLanguage('en');
  const { document } = page;
  document.body.innerHTML = '<figure data-viewer-key="pic" data-viewer-caption="Fixture picture"><img src="' + PICTURE + '" alt="Fixture">'
    + '<button type="button" id="look" data-image-viewer-open>View</button><button type="button" id="choose" data-image-viewer-open data-image-viewer-region>Choose</button></figure>';
  const viewer = page.context.EfantasImageViewer;
  // A chooser the test controls: what the page says, and what the viewer asked of it.
  const calls = [], state = { available: true, region: null, step: null };
  const chooser = {
    available: () => state.available, region: () => state.region,
    apply: region => { calls.push(['apply', region]); return true; }, clear: () => { calls.push(['clear']); return true; },
    step: () => state.step,
  };
  const dialog = () => document.getElementById('image-viewer');
  const q = selector => dialog()?.querySelector(selector);
  // The stage at (0,60) 800×600; the picture as drawn now: left/top move with the stage's scroll offsets.
  const picture = { left: 100, top: 110, width: 400, height: 200 };
  const lay = () => {
    const stage = q('.iv-stage'), image = q('.iv-image');
    stage.rect = () => ({ left: 0, top: 60, width: 800, height: 600 }); stage.clientWidth = 800; stage.clientHeight = 600;
    image.rect = () => ({ left: picture.left - stage.scrollLeft, top: picture.top - stage.scrollTop, width: picture.width, height: picture.height });
    return { stage, image };
  };
  const pointer = (type, x, y, extra = {}) => q('.iv-image').dispatchEvent(page.event(type, { pointerId: 1, button: 0, pointerType: 'mouse', clientX: x, clientY: y, ...extra }));
  const key = (name, target = q('.iv-stage')) => { const event = page.event('keydown', { key: name }); target.dispatchEvent(event); return event; };
  const cancel = () => { const event = page.event('cancel', { bubbles: false }); dialog().dispatchEvent(event); return event; };
  const box = () => { const node = q('.iv-region-box'); return node.hidden ? null : [node.style.left, node.style.top, node.style.width, node.style.height]; };
  return { page, document, viewer, chooser, calls, state, dialog, q, picture, lay, pointer, key, cancel, box };
}

test('region math: a pointer maps to fractions of the picture as drawn now, kept on it, and a drag works in any direction', () => {
  const { viewer } = viewerPage();
  assert.deepEqual({ ...viewer.pointOn({ left: 100, top: 50, width: 400, height: 200 }, 300, 150) }, { x: .5, y: .5 });
  // A zoomed and scrolled picture: the same screen point is a different spot of the picture.
  assert.deepEqual({ ...viewer.pointOn({ left: -300, top: -50, width: 1600, height: 800 }, 500, 350) }, { x: .5, y: .5 });
  assert.deepEqual({ ...viewer.pointOn({ left: 100, top: 50, width: 400, height: 200 }, -20, 999) }, { x: 0, y: 1 }, 'kept on the picture');
  for (const args of [[{ left: 0, top: 0, width: 0, height: 10 }, 1, 1], [null, 1, 1], [{ left: 0, top: 0, width: 10, height: 10 }, Number.NaN, 1]])
    assert.equal(viewer.pointOn(...args), null);
  near(viewer.regionBetween({ x: .75, y: .6 }, { x: .25, y: .2 }), [.25, .2, .5, .4]);
  near(viewer.regionBetween({ x: .25, y: .2 }, { x: .75, y: .6 }), [.25, .2, .5, .4]);
  near(viewer.regionBetween({ x: 0, y: 0 }, { x: 1, y: 1 }), [0, 0, 1, 1]);
  assert.equal(viewer.regionBetween({ x: .3, y: .3 }, { x: .3, y: .8 }), null, 'no area, no region');
  assert.equal(viewer.regionBetween(null, { x: .3, y: .3 }), null);
});

test('without a region chooser the viewer is unchanged: no region tools, the usual help, and a drag moves the picture', () => {
  const h = viewerPage();
  h.document.getElementById('look').click();
  assert.ok(h.viewer.isOpen('pic'));
  const { stage } = h.lay();
  assert.equal(h.q('.iv-region-tools').hidden, true);
  assert.equal(h.q('.iv-region-help').hidden, true);
  assert.equal(h.q('.iv-help').hidden, false);
  assert.equal(h.box(), null);
  assert.equal(h.q('.iv-canvas').hidden, false, 'the picture sits in a canvas the size of the picture');
  assert.equal(h.q('.iv-canvas .iv-image').getAttribute('src'), PICTURE);
  h.pointer('pointerdown', 300, 200); h.pointer('pointermove', 250, 160); h.pointer('pointerup', 250, 160);
  assert.deepEqual([stage.scrollLeft, stage.scrollTop], [50, 40], 'the drag moved the picture');
  assert.deepEqual(h.calls, []);
});

test('a registered chooser shows the region tools only while it can be used, with the region in use drawn over the picture', () => {
  const h = viewerPage();
  assert.equal(h.viewer.registerRegion('pic', { available: () => true }), false, 'an incomplete chooser is refused');
  assert.equal(h.viewer.registerRegion('', h.chooser), false);
  assert.equal(h.viewer.registerRegion('pic', h.chooser), true);
  h.document.getElementById('look').click();
  h.lay();
  const tools = h.q('.iv-region-tools'), toggle = h.q('[data-iv-action=region]'), clear = h.q('[data-iv-action=region-clear]');
  assert.equal(tools.hidden, false);
  assert.equal(toggle.getAttribute('aria-pressed'), 'false');
  assert.equal(clear.disabled, true, 'nothing to clear while the whole picture is used');
  assert.equal(h.q('.iv-help').hidden, false);
  assert.equal(h.q('.iv-region-help').hidden, false);
  assert.equal(h.q('.iv-region-help').textContent, 'To use only part of the picture, select “Select region”, then drag on the picture.');
  // The page's region changes: the box follows it, in fractions of the picture, so zoom and scroll move it with the picture.
  h.state.region = [.1, .2, .5, .25];
  h.viewer.regionChanged('pic');
  assert.deepEqual(h.box(), ['10%', '20%', '50%', '25%']);
  assert.equal(h.q('.iv-region-box').hasAttribute('data-iv-draft'), false);
  assert.equal(h.q('.iv-region-box').parentNode, h.q('.iv-canvas'), 'the box is drawn on the picture canvas');
  assert.equal(clear.disabled, false);
  // An invalid region from the page is not drawn.
  h.state.region = [.8, 0, .5, 1];
  h.viewer.regionChanged('pic');
  assert.equal(h.box(), null);
  h.state.region = [.1, .2, .5, .25];
  h.viewer.regionChanged('other');
  assert.equal(h.box(), null, 'another key changes nothing here');
  h.viewer.regionChanged('pic');
  // The chooser can no longer be used (for example, sending started): the tools go and region mode ends.
  toggle.click();
  assert.equal(toggle.getAttribute('aria-pressed'), 'true');
  h.state.available = false;
  h.viewer.regionChanged('pic');
  assert.equal(tools.hidden, true);
  assert.equal(h.box(), null);
  assert.equal(h.q('.iv-stage').classList.contains('iv-region-mode'), false);
  assert.equal(h.q('.iv-help').hidden, false);
  h.state.available = true;
  h.viewer.regionChanged('pic');
  assert.equal(toggle.getAttribute('aria-pressed'), 'false', 'region mode starts off again');
  // Unregistering removes the tools at once.
  assert.equal(h.viewer.registerRegion('pic', null), true);
  assert.equal(tools.hidden, true);
});

test('in region mode a drag draws a new rectangle and applies it in picture fractions, also after zooming and scrolling', () => {
  const h = viewerPage();
  h.viewer.registerRegion('pic', h.chooser);
  h.state.region = [.1, .1, .2, .2];
  h.document.getElementById('look').click();
  const { stage } = h.lay();
  h.q('[data-iv-action=region]').click();
  assert.equal(h.q('[data-iv-action=region]').getAttribute('aria-pressed'), 'true');
  assert.ok(stage.classList.contains('iv-region-mode'));
  assert.equal(stage.getAttribute('aria-label'), 'Enlarged image. Drag on it to select a region.');
  assert.equal(h.q('.iv-help').hidden, true, 'the move-by-drag help is replaced');
  assert.match(h.q('.iv-region-help').textContent, /^Drag on the picture to select a region\. Each drag selects a new region\./);
  assert.deepEqual(h.box(), ['10%', '10%', '20%', '20%']);
  // Picture at (100,110) 400×200: a press at (200,160) is (.25,.25).
  h.pointer('pointerdown', 200, 160);
  assert.equal(h.box(), null, 'a press hides the region in use: every drag starts a new region');
  assert.ok(stage.hasPointerCapture(1));
  h.pointer('pointermove', 300, 210);
  assert.deepEqual(h.box(), ['25%', '25%', '25%', '25%']);
  assert.equal(h.q('.iv-region-box').hasAttribute('data-iv-draft'), true, 'the rectangle being drawn has a dashed edge');
  // The reader scrolls 100 px to the right during the drag: the start stays on the same spot of the picture.
  stage.scrollLeft = 100;
  h.pointer('pointermove', 300, 210);
  assert.deepEqual(h.box(), ['25%', '25%', '50%', '25%']);
  assert.deepEqual(stage.scrollTop, 0);
  // and zooms in (the picture is drawn twice as large from its left edge): the end point is read on the new picture,
  // now at (0,110) 800×400, so (400,310) is its middle.
  h.picture.width = 800; h.picture.height = 400;
  h.pointer('pointerup', 400, 310);
  assert.equal(h.calls.length, 1);
  assert.equal(h.calls[0][0], 'apply');
  near(h.calls[0][1], [.25, .25, .25, .25]);
  assert.equal(stage.hasPointerCapture(1), false);
  // Until the page answers, the new rectangle stays (no flash of the old region); the answer replaces it.
  assert.deepEqual(h.box(), ['25%', '25%', '25%', '25%']);
  h.viewer.sync();
  assert.deepEqual(h.box(), ['25%', '25%', '25%', '25%'], 'a mirror refresh is not the answer');
  h.state.region = [.25, .25, .25, .25];
  h.viewer.regionChanged('pic');
  assert.deepEqual(h.box(), ['25%', '25%', '25%', '25%']);
  assert.equal(h.q('.iv-region-box').hasAttribute('data-iv-draft'), false);
  // The page refused it (too small, for example): its answer brings back the region it still uses.
  h.pointer('pointerdown', 100, 110); h.pointer('pointerup', 200, 160);
  assert.equal(h.calls.length, 2);
  h.viewer.regionChanged('pic');
  assert.deepEqual(h.box(), ['25%', '25%', '25%', '25%']);
  // Still in region mode: the next drag starts at once.
  assert.equal(h.q('[data-iv-action=region]').getAttribute('aria-pressed'), 'true');
});

test('a click or a slip of the hand keeps the region in use; Esc during a drag cancels only the drag, then Esc closes', () => {
  const h = viewerPage();
  h.viewer.registerRegion('pic', h.chooser);
  h.state.region = [.5, .5, .25, .25];
  h.document.getElementById('look').click();
  const { stage } = h.lay();
  h.q('[data-iv-action=region]').click();
  h.pointer('pointerdown', 200, 160); h.pointer('pointermove', 202, 163); h.pointer('pointerup', 202, 163);
  assert.deepEqual(h.calls, [], 'under 4 px on screen is a click');
  assert.deepEqual(h.box(), ['50%', '50%', '25%', '25%'], 'and the region in use comes back');
  h.pointer('pointerdown', 200, 160); h.pointer('pointermove', 400, 260);
  assert.deepEqual(h.box(), ['25%', '25%', '50%', '50%']);
  const escape = h.key('Escape');
  assert.equal(escape.defaultPrevented, true, 'the browser does not treat this Esc as a close request');
  assert.equal(escape.propagationStopped, true);
  assert.deepEqual(h.box(), ['50%', '50%', '25%', '25%'], 'the drag is gone and the region in use is back');
  assert.equal(stage.hasPointerCapture(1), false);
  // A cancel event for the same Esc (if the browser still sends one) does not close the view.
  const first = h.cancel();
  assert.equal(first.defaultPrevented, true);
  assert.ok(h.viewer.isOpen('pic'));
  // The button is still down: moving and releasing it now chooses nothing.
  h.pointer('pointermove', 500, 300); h.pointer('pointerup', 500, 300);
  assert.deepEqual(h.calls, []);
  h.page.flush();
  // The next Esc is an ordinary one: not taken by the viewer, and its close request closes the view.
  const again = h.key('Escape');
  assert.equal(again.defaultPrevented, false);
  h.cancel();
  assert.equal(h.viewer.isOpen(), false);
  assert.equal(h.dialog(), null);
  assert.equal(h.document.activeElement, h.document.getElementById('look'), 'focus returns to the control that opened it');
});

test('Use the whole scene clears through the chooser; outside region mode a drag still moves the picture', () => {
  const h = viewerPage();
  h.viewer.registerRegion('pic', h.chooser);
  h.state.region = [.2, .2, .4, .4];
  h.document.getElementById('look').click();
  const { stage } = h.lay();
  const clear = h.q('[data-iv-action=region-clear]'), toggle = h.q('[data-iv-action=region]');
  assert.equal(clear.disabled, false);
  clear.focus();
  clear.click();
  assert.deepEqual(h.calls, [['clear']]);
  assert.equal(h.box(), null, 'the whole picture is shown as used at once');
  assert.equal(clear.disabled, true);
  assert.equal(h.document.activeElement, toggle, 'focus moves from the disabled button to the region toggle');
  h.state.region = null;
  h.viewer.regionChanged('pic');
  assert.equal(h.box(), null);
  // Region mode is off: a drag pans and chooses nothing.
  h.pointer('pointerdown', 300, 200); h.pointer('pointermove', 260, 180); h.pointer('pointerup', 260, 180);
  assert.deepEqual([stage.scrollLeft, stage.scrollTop], [40, 20]);
  assert.deepEqual(h.calls, [['clear']]);
  // In region mode the wheel with Ctrl still zooms (the picture is laid out again), and the drag does not pan.
  toggle.click();
  const image = h.q('.iv-image');
  image.naturalWidth = 400; image.naturalHeight = 200;
  image.dispatchEvent(h.page.event('load', { bubbles: false }));
  const before = image.style.width;
  stage.dispatchEvent(h.page.event('wheel', { ctrlKey: true, deltaY: -1, clientX: 300, clientY: 210 }));
  assert.notEqual(image.style.width, before, 'Ctrl + wheel zooms in region mode');
  const scrolled = [stage.scrollLeft, stage.scrollTop];
  h.pointer('pointerdown', 300, 200); h.pointer('pointermove', 200, 150);
  assert.deepEqual([stage.scrollLeft, stage.scrollTop], scrolled, 'a drag in region mode does not move the picture');
});

test('a control marked data-image-viewer-region opens ready to choose a region, only when the chooser can be used', () => {
  const h = viewerPage();
  h.viewer.registerRegion('pic', h.chooser);
  h.document.getElementById('choose').click();
  assert.equal(h.q('[data-iv-action=region]').getAttribute('aria-pressed'), 'true');
  assert.ok(h.q('.iv-stage').classList.contains('iv-region-mode'));
  h.viewer.close();
  h.document.getElementById('look').click();
  assert.equal(h.q('[data-iv-action=region]').getAttribute('aria-pressed'), 'false', 'the plain control opens as before');
  h.viewer.close();
  h.state.available = false;
  h.document.getElementById('choose').click();
  assert.ok(h.viewer.isOpen('pic'), 'the picture still opens');
  assert.equal(h.q('.iv-region-tools').hidden, true);
  assert.equal(h.q('.iv-stage').classList.contains('iv-region-mode'), false);
});

test('the page’s process marks sit with the region tools, and their explanations show inside the dialog', () => {
  const h = viewerPage({ steps: true });
  h.viewer.registerRegion('pic', h.chooser);
  h.state.step = { level: 'optional', done: false, order: 3, note: 'The whole scene is used.' };
  h.document.getElementById('look').click();
  const marks = h.q('.iv-region-step');
  assert.equal(marks.querySelector('.ps-order').textContent, '3');
  assert.ok(marks.querySelector('[data-ps-icon=optional]'));
  const todo = marks.querySelector('[data-ps-icon=todo]');
  assert.equal(todo.getAttribute('data-ps-tip'), 'Not done: this block is optional, so you can leave it. The whole scene is used.');
  // The page's region changes: the done mark follows.
  h.state.step = { level: 'optional', done: true, order: 3, note: 'The selected region is used.' };
  h.viewer.regionChanged('pic');
  assert.ok(marks.querySelector('[data-ps-icon=done]'));
  assert.equal(marks.querySelector('[data-ps-icon=todo]'), null);
  // Resting the pointer on an icon shows its explanation in the open dialog (outside nodes are inert there).
  const icon = marks.querySelector('[data-ps-icon=done]');
  icon.dispatchEvent(h.page.event('pointerover'));
  const bubble = h.document.getElementById('process-step-tip');
  assert.ok(bubble, 'the explanation bubble exists');
  assert.equal(bubble.parentNode, h.dialog(), 'it sits in the dialog');
  assert.equal(bubble.hidden, false);
  assert.equal(bubble.textContent, 'Done: this block is finished. The selected region is used.');
  // Without step marks from the page, none are drawn.
  h.state.step = null;
  h.viewer.regionChanged('pic');
  assert.equal(marks.innerHTML, '');
});
