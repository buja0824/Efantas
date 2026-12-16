'use strict';
// This PC's camera and screen panel as process blocks (process-steps.js): each block shows its suggested order, its
// level (required, recommended, optional) and whether it is done, and the marks follow the capture state and the
// consent box. The enlarged view (image-viewer.js) can choose the region too, through the panel's region chooser.
// Synthetic DOM (mini_dom.cjs) and a recording bridge only: no camera, screen, network or native call.
const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path');
const { createPage } = require('./mini_dom.cjs');
const desktop = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');
const read = name => fs.readFileSync(path.join(desktop, name), 'utf8');
const PICTURE = 'data:image/jpeg;base64,c3ludGhldGlj';
const ready = { connection: 'ready', can_write: true, busy: false, server_instance_id: 'fixture', capabilities: { sessions: { app_capture: { supported: true } } } };
const camera = { id: 'camera:fixture', kind: 'camera', label: 'Fixture camera' };
const screen = { id: 'screen:0', kind: 'screen', mode: 'full', label: 'Fixture screen' };
const nothing = { status: 'idle', revision: 1, preview: null, selection: null, sources: [camera, screen], region: null };
const chosen = { ...nothing, status: 'preview', revision: 2, selection: camera };
const preview = { ...chosen, revision: 3, preview: PICTURE, preview_size: { width: 1280, height: 720 } };
const near = (actual, expected) => assert.deepEqual(Array.from(actual, n => Math.round(n * 1e6) / 1e6), expected);

function capturePage({ viewer = false } = {}) {
  const page = createPage(['locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js', 'process-steps.js', 'app-capture.js', ...(viewer ? ['image-viewer.js'] : [])], read);
  page.context.EfantasLocale.setLanguage('en');
  const { document } = page, capture = page.context.EfantasAppCapture, calls = [];
  let first = null, emit = null;
  const bridge = {
    stateChanged: { connect: fn => { emit = fn; } }, getState: fn => { if (first) fn(first); },
    selectSource: id => calls.push(['select', id]), refreshSources: () => calls.push(['refresh']), endPreview: () => calls.push(['preview-stop']),
    setRegion: body => calls.push(['region', body]), setPreviewDetail: on => calls.push(['detail', on]),
  };
  const platform = { appCapture: bridge, photoTasks: { startAppCaptureSession: body => calls.push(['start', JSON.parse(body)]) } };
  // The page puts the panel in place and calls afterRender, as photo-tasks.js does.
  const mount = (packet, state = ready) => { first = packet; document.body.innerHTML = capture.render(state); capture.afterRender(platform, state); };
  const send = packet => emit(JSON.stringify(packet));
  // The marks of every block in this markup or node: order, level, state, next, icons and their explanations.
  const marks = source => {
    let node = source;
    if (typeof source === 'string') { node = document.createElement('div'); node.innerHTML = source; }
    return Object.fromEntries(node.querySelectorAll('[data-ac-step]').map(block => {
      const head = block.firstElementChild;
      return [block.getAttribute('data-ac-step'), {
        order: head.querySelector('.ps-order')?.textContent ?? null, level: block.getAttribute('data-ps-level'), state: block.getAttribute('data-ps-state'),
        current: block.getAttribute('data-ps-current') === 'true', icons: head.querySelectorAll('[data-ps-icon]').map(icon => icon.getAttribute('data-ps-icon')),
        tips: head.querySelectorAll('.ps-icon').map(icon => icon.getAttribute('data-ps-tip')), title: head.querySelector('.ac-step-title')?.textContent,
      }];
    }));
  };
  const change = (node, checked) => { node.checked = checked; node.dispatchEvent(page.event('change')); };
  return { page, document, capture, calls, mount, send, marks, change, viewer: page.context.EfantasImageViewer, locale: page.context.EfantasLocale };
}
const short = rows => Object.fromEntries(Object.entries(rows).map(([name, row]) => [name, [row.order, row.level, row.state, row.current]]));

test('each capture state marks the blocks in order: what is required, recommended or optional, what is done, what is next', () => {
  const h = capturePage();
  assert.deepEqual(short(h.marks(h.capture.renderPanel(ready, nothing))), {
    source: ['1', 'required', 'todo', true], preview: ['2', 'recommended', 'todo', false], region: ['3', 'optional', 'todo', false],
    options: ['4', 'optional', 'none', false], consent: ['5', 'required', 'todo', false], start: ['6', 'required', 'todo', false],
  });
  // A source is chosen and its first frame has not come yet: checking the preview is next.
  let rows = h.marks(h.capture.renderPanel(ready, chosen));
  assert.deepEqual(short(rows).source, ['1', 'required', 'done', false]);
  assert.deepEqual(short(rows).preview, ['2', 'recommended', 'todo', true]);
  assert.equal(rows.source.tips[1], 'Done: this block is finished. Selected input: Fixture camera.');
  // The preview shows: the optional region is not done (the whole scene is used), consent is next.
  rows = h.marks(h.capture.renderPanel(ready, preview));
  assert.deepEqual(short(rows), {
    source: ['1', 'required', 'done', false], preview: ['2', 'recommended', 'done', false], region: ['3', 'optional', 'todo', false],
    options: ['4', 'optional', 'none', false], consent: ['5', 'required', 'todo', true], start: ['6', 'required', 'todo', false],
  });
  assert.deepEqual(rows.region.icons, ['optional', 'todo']);
  assert.equal(rows.region.tips[1], 'Not done: this block is optional, so you can leave it. The whole scene is used.');
  assert.deepEqual(rows.options.icons, ['optional'], 'a block with nothing to finish has no done mark');
  assert.equal(rows.consent.tips[1], 'Not done yet. Changing the input, region or rate asks for consent again.');
  // Each icon names itself, and the order badge says which block comes next.
  assert.equal(rows.source.tips[0], 'Required: finish this block to move on.');
  assert.equal(rows.preview.tips[0], 'Recommended: you can skip it, but doing it makes the result more likely to be what you expect.');
  assert.equal(rows.region.tips[0], 'Optional: do this only when you need it.');
  const consentOrder = h.document.createElement('div');
  consentOrder.innerHTML = h.capture.renderPanel(ready, preview);
  assert.equal(consentOrder.querySelector('[data-ac-step=consent] .ps-order').getAttribute('data-ps-tip'), 'Suggested order: step 5. Do this one next.');
  // A region in use finishes the region block.
  rows = h.marks(h.capture.renderPanel(ready, { ...preview, region: [.1, .1, .5, .5] }));
  assert.deepEqual(short(rows).region, ['3', 'optional', 'done', false]);
  assert.equal(rows.region.tips[1], 'Done: this block is finished. The selected region is used.');
  // Sending: blocks 4–6 are not shown, the blocks above keep their numbers, and nothing is left to do.
  for (const status of ['starting', 'sending', 'stalled']) {
    const html = h.capture.renderPanel(ready, { ...preview, status, frames_sent: 2 });
    assert.deepEqual(short(h.marks(html)), { source: ['1', 'required', 'done', false], preview: ['2', 'recommended', 'done', false], region: ['3', 'optional', 'todo', false] }, status);
    assert.match(html, /class="ac-running"/);
  }
  // An uncertain start keeps 4–6 hidden too.
  assert.deepEqual(Object.keys(h.marks(h.capture.renderPanel(ready, { ...preview, recoverable: true }))), ['source', 'preview', 'region']);
  // The steps the panel draws are the ones it reports.
  assert.deepEqual(Array.from(h.capture.steps(preview), step => step && step.order), [1, 2, 3, 4, 5, 6]);
  assert.deepEqual(Array.from(h.capture.steps({ ...preview, status: 'sending' }), step => step && step.order), [1, 2, 3, null, null, null]);
});

test('the blocks keep the real controls: source on the left, preview and region on the right, rate, consent and send below', () => {
  const h = capturePage(), node = h.document.createElement('div');
  node.innerHTML = h.capture.renderPanel(ready, { ...preview, sources: [camera, screen, { id: 'window:1', kind: 'screen', mode: 'window', label: 'Fixture window' }] });
  const layout = node.querySelector('.ac-layout'), block = name => node.querySelector('[data-ac-step=' + name + ']');
  assert.equal(block('source').parentNode, layout);
  assert.ok(block('source').classList.contains('ac-sources'));
  assert.equal(block('preview').parentNode, layout.querySelector('.ac-preview-area'));
  assert.equal(block('region').parentNode, layout.querySelector('.ac-preview-area'));
  for (const name of ['options', 'consent', 'start']) assert.equal(block(name).parentNode, node.querySelector('.ac-workspace'), name);
  const inside = (name, selector) => assert.ok(block(name).querySelector(selector), name + ' holds ' + selector);
  inside('source', '.ac-camera-list'); inside('source', '[data-app-capture-action="refresh-cameras"]'); inside('source', '.ac-window-list');
  inside('preview', '.ac-image-frame[data-viewer-key="capture:local"]'); inside('preview', '.ac-preview-note'); inside('preview', '.ac-view-large'); inside('preview', '[data-app-capture-action="preview-stop"]');
  inside('region', '[data-app-capture-action="crop-toggle"]'); inside('region', '.ac-view-region'); inside('region', '[data-app-capture-action="crop-clear"]'); inside('region', '.ac-region-fields');
  inside('options', '.ac-options'); inside('consent', '#app-capture-consent'); inside('start', '[data-app-capture-action="start"]');
  // Every block is a stable keyed node for the page's patch, and the next-action line stays above the blocks.
  assert.deepEqual(node.querySelectorAll('[data-ac-step]').map(n => n.getAttribute('data-key')), ['source', 'preview', 'region', 'options', 'consent', 'start'].map(name => 'capture-step-' + name));
  assert.ok(node.querySelector('.ac-workspace > .ac-next'));
  // Block titles hold no controls, so a head can be redrawn without moving the focus.
  for (const head of node.querySelectorAll('.ps-head')) assert.equal(head.querySelectorAll('button, input, details, summary, a').length, 0);
  // Before a preview, the region block says when it can be used.
  const empty = h.document.createElement('div');
  empty.innerHTML = h.capture.renderPanel(ready, nothing);
  assert.equal(empty.querySelector('[data-ac-step=region] .ac-region-wait').textContent, 'You can select a region once the preview appears.');
  assert.equal(empty.querySelector('[data-ac-step=region] [data-app-capture-action]'), null);
});

test('Korean titles and marks come from the Korean catalog', () => {
  const h = capturePage();
  h.locale.setLanguage('ko');
  const rows = h.marks(h.capture.renderPanel(ready, preview)), ko = key => h.locale.t('capture.' + key);
  assert.deepEqual(Object.values(rows).map(row => row.title), ['step_source', 'step_preview', 'step_region', 'step_options', 'step_consent', 'step_start'].map(ko));
  const syllables = new RegExp('[' + String.fromCharCode(0xac00) + '-' + String.fromCharCode(0xd7a3) + ']');
  assert.match(rows.source.title, syllables, 'the Korean title is in Korean');
  assert.ok(rows.source.tips[1].endsWith(h.locale.t('capture.step_source_note', { source: 'Fixture camera' })));
  assert.ok(rows.region.tips[1].endsWith(ko('step_region_whole')));
  h.locale.setLanguage('en');
  assert.equal(h.marks(h.capture.renderPanel(ready, preview)).source.title, 'Choose a camera or screen');
});

test('the consent box moves the consent and send marks in place, without redrawing the controls', () => {
  const h = capturePage();
  h.mount(preview);
  const panel = h.document.querySelector('.ac-panel'), box = h.document.getElementById('app-capture-consent');
  const regionHead = panel.querySelector('[data-ac-step=region]').firstElementChild, start = panel.querySelector('[data-app-capture-action="start"]');
  assert.equal(h.marks(panel).consent.current, true);
  box.focus();
  h.change(box, true);
  let rows = h.marks(panel);
  assert.deepEqual([rows.consent.state, rows.consent.current, rows.start.state, rows.start.current], ['done', false, 'todo', true]);
  assert.deepEqual(rows.consent.icons, ['required', 'done']);
  assert.equal(h.document.getElementById('app-capture-consent'), box, 'the consent box is the same control');
  assert.equal(h.document.activeElement, box, 'and keeps the focus');
  assert.equal(panel.querySelector('[data-app-capture-action="start"]'), start);
  assert.equal(start.disabled, false);
  assert.equal(panel.querySelector('[data-ac-step=region]').firstElementChild, regionHead, 'a block whose marks did not change keeps its head');
  assert.equal(panel.querySelector('.ac-next').textContent, 'Ready. Select “Send the selected scene”.');
  h.change(box, false);
  rows = h.marks(panel);
  assert.deepEqual([rows.consent.state, rows.consent.current, rows.start.current], ['todo', true, false]);
  // Any change that asks for consent again (the rate here) brings the marks back with the box.
  h.change(box, true);
  const fps = h.document.getElementById('app-capture-fps');
  fps.value = '7'; fps.dispatchEvent(h.page.event('input'));
  rows = h.marks(panel);
  assert.equal(box.checked, false);
  assert.deepEqual([rows.consent.state, rows.consent.current], ['todo', true]);
  // A redraw from the page draws the same marks.
  h.change(box, true);
  assert.deepEqual(short(h.marks(h.capture.renderPanel(ready, h.capture.snapshot()))), short(h.marks(panel)));
});

test('the region chooser for the enlarged view: usable only while this preview shows and nothing is sent; apply and clear ask for consent again', () => {
  const h = capturePage();
  h.mount(preview);
  const chooser = h.capture.viewerRegion, box = () => h.document.getElementById('app-capture-consent'), regions = () => h.calls.filter(row => row[0] === 'region');
  assert.equal(chooser.available(), true);
  assert.equal(chooser.region(), null);
  let revision = 3;
  for (const changes of [{ preview: null }, { status: 'permission' }, { status: 'starting' }, { status: 'sending' }, { status: 'stalled' }, { recoverable: true }, { status: 'idle', preview: null, selection: null }]) {
    h.send({ ...preview, ...changes, revision: ++revision });
    assert.equal(chooser.available(), false, JSON.stringify(changes));
    assert.equal(chooser.apply([.1, .1, .5, .5]), false);
    assert.equal(chooser.clear(), false);
  }
  assert.deepEqual(regions(), [], 'nothing is asked of Qt while it cannot be used');
  h.send({ ...preview, revision: ++revision, region: [.1, .2, .3, .4] });
  assert.equal(chooser.available(), true);
  near(chooser.region(), [.1, .2, .3, .4]);
  // A region from the viewer asks Qt for exactly that region (kept inside the picture) and clears consent.
  h.change(box(), true);
  assert.equal(chooser.apply([.25, .5, .5, .5]), true);
  assert.equal(box().checked, false);
  assert.equal(h.document.querySelector('[data-app-capture-action="start"]').disabled, true);
  near(JSON.parse(regions().at(-1)[1]), [.25, .5, .5, .5]);
  for (const bad of [[0, 0, 0, 1], [.9, 0, .2, 1], [Number.NaN, 0, .5, .5], [0, 0, .5], 'region', null]) assert.equal(chooser.apply(bad), false, JSON.stringify(bad));
  assert.equal(regions().length, 1);
  h.change(box(), true);
  assert.equal(chooser.clear(), true);
  assert.deepEqual(regions().at(-1), ['region', 'null']);
  assert.equal(box().checked, false);
  // The viewer's marks are the region block's own.
  const step = chooser.step();
  assert.deepEqual([step.order, step.level, step.done, step.note], [3, 'optional', true, 'The selected region is used.']);
});

test('choosing the region in the enlarged view: the panel registers its chooser, Qt’s answer is drawn in both places', () => {
  const h = capturePage({ viewer: true });
  h.mount(preview);
  // The block 3 control opens the enlarged view ready to choose a region; opening it asks Qt for the larger preview.
  const open = h.document.querySelector('[data-ac-step=region] .ac-view-region');
  assert.equal(open.getAttribute('data-image-viewer-open'), 'capture:local');
  assert.ok(open.hasAttribute('data-image-viewer-region'));
  open.click();
  assert.ok(h.viewer.isOpen('capture:local'));
  assert.deepEqual(h.calls.filter(row => row[0] === 'detail'), [['detail', true]]);
  const dialog = h.document.getElementById('image-viewer'), q = selector => dialog.querySelector(selector);
  assert.equal(q('[data-iv-action=region]').getAttribute('aria-pressed'), 'true');
  assert.equal(q('.iv-region-step .ps-order').textContent, '3');
  assert.ok(q('.iv-region-step [data-ps-icon=todo]'));
  // The picture as drawn in the viewer: (100,110) 400×200.
  const stage = q('.iv-stage'), image = q('.iv-image');
  stage.rect = () => ({ left: 0, top: 60, width: 800, height: 600 }); stage.clientWidth = 800; stage.clientHeight = 600;
  image.rect = () => ({ left: 100, top: 110, width: 400, height: 200 });
  const pointer = (type, x, y) => image.dispatchEvent(h.page.event(type, { pointerId: 7, button: 0, pointerType: 'mouse', clientX: x, clientY: y }));
  h.change(h.document.getElementById('app-capture-consent'), true);
  pointer('pointerdown', 200, 160); pointer('pointermove', 400, 260); pointer('pointerup', 400, 260);
  const asked = h.calls.filter(row => row[0] === 'region');
  assert.equal(asked.length, 1);
  near(JSON.parse(asked[0][1]), [.25, .25, .5, .5]);
  assert.equal(h.document.getElementById('app-capture-consent').checked, false, 'a new region asks for consent again');
  // Qt applies it (a new revision): the viewer draws it as the region in use, the panel marks block 3 done.
  h.send({ ...preview, revision: 4, region: [.25, .25, .5, .5], message: 'The selected region changed.', preview_detail: true });
  const box = q('.iv-region-box');
  assert.deepEqual([box.style.left, box.style.top, box.style.width, box.style.height], ['25%', '25%', '50%', '50%']);
  assert.equal(box.hasAttribute('data-iv-draft'), false);
  assert.ok(q('.iv-region-step [data-ps-icon=done]'), 'the viewer marks follow');
  assert.equal(h.marks(h.document.querySelector('.ac-panel')).region.state, 'done');
  assert.deepEqual(h.document.querySelectorAll('[data-app-capture-region]').map(node => node.value), ['25', '25', '50', '50']);
  // Qt refuses a region (too small): the region in use comes back and the reason shows in the viewer too.
  pointer('pointerdown', 200, 160); pointer('pointerup', 210, 170);
  h.send({ ...preview, revision: 4, region: [.25, .25, .5, .5], preview_detail: true, error: { code: 'crop_invalid', message: 'Choose a region at least 64 pixels wide and high.' } });
  assert.deepEqual([box.style.left, box.style.width], ['25%', '50%']);
  h.viewer.sync();
  assert.equal(q('.iv-note').hidden, false);
  assert.match(q('.iv-note').textContent, /Choose a region at least 64 pixels wide and high\./);
  // Sending starts: the viewer can no longer choose a region.
  h.send({ ...preview, revision: 5, status: 'sending', region: [.25, .25, .5, .5] });
  assert.equal(q('.iv-region-tools').hidden, true);
  assert.equal(q('.iv-stage').classList.contains('iv-region-mode'), false);
});

test('while something outside the panel blocks sending, consent and send claim no next step; a bad rate is the block to fix', () => {
  // The connection, the server, a request or capture under way, or the permission: the send button stays disabled
  // whatever is done in blocks 4–6, so neither block is marked "not done" or "do this next". The line above says why.
  const blockers = {
    'no write permission': [{ ...ready, can_write: false }, 'Sending scenes requires write permission on the server.'],
    'not connected': [{ ...ready, connection: 'connecting' }, 'Connect to an analysis server first. Local preview works without a connection.'],
    'no app capture on the server': [{ ...ready, capabilities: { sessions: {} } }, 'Sending scenes requires a server that supports app capture.'],
    'a request under way': [{ ...ready, busy: true }, 'Check the result of the request already sent before continuing.'],
    'a server capture already on': [{ ...ready, session: { state: 'active' } }, 'Stop the existing capture first.'],
  };
  for (const [name, [state, why]] of Object.entries(blockers)) {
    const h = capturePage();
    h.mount(preview, state);
    const panel = h.document.querySelector('.ac-panel');
    let rows = short(h.marks(panel));
    assert.deepEqual([rows.consent, rows.start], [['5', 'required', 'none', false], ['6', 'required', 'none', false]], name);
    assert.ok(Object.values(rows).every(row => !row[3]), name + ': no block is next');
    assert.equal(panel.querySelector('.ac-next').textContent, why, name);
    // Ticking the box still finishes the consent block; the send block stays without a mark and the button disabled.
    h.change(h.document.getElementById('app-capture-consent'), true);
    rows = short(h.marks(panel));
    assert.deepEqual([rows.consent, rows.start], [['5', 'required', 'done', false], ['6', 'required', 'none', false]], name);
    assert.equal(panel.querySelector('[data-app-capture-action="start"]').disabled, true, name);
    assert.deepEqual(short(h.marks(h.capture.renderPanel(state, h.capture.snapshot()))), rows, name + ': a redraw agrees');
  }
  // A rate or buffer out of range: block 4 becomes required, not done and next, and says the range.
  const h = capturePage();
  h.mount(preview);
  const panel = h.document.querySelector('.ac-panel'), fps = h.document.getElementById('app-capture-fps');
  fps.value = '0'; fps.dispatchEvent(h.page.event('input'));
  let rows = h.marks(panel);
  assert.deepEqual([short(rows).options, short(rows).consent], [['4', 'required', 'todo', true], ['5', 'required', 'todo', false]]);
  assert.equal(panel.querySelector('[data-ac-step=options]').getAttribute('data-ps-level'), 'required');
  assert.deepEqual(rows.options.icons, ['required', 'todo']);
  assert.equal(rows.options.tips[1], 'Not done yet. Use 1–10 frames per second and a 2–60 second buffer.');
  assert.equal(panel.querySelector('.ac-next').textContent, 'Use 1–10 frames per second and a 2–60 second buffer.');
  assert.deepEqual(short(h.marks(h.capture.renderPanel(ready, h.capture.snapshot()))), short(rows), 'a redraw agrees');
  fps.value = '6'; fps.dispatchEvent(h.page.event('input'));
  rows = h.marks(panel);
  assert.deepEqual([short(rows).options, short(rows).consent], [['4', 'optional', 'none', false], ['5', 'required', 'todo', true]]);
  assert.deepEqual(rows.options.icons, ['optional']);
});

test('after Stop preview the input is to be chosen again, and the region it had is not counted as done', () => {
  // The native stop keeps the input and the region but drops the preview; choosing the input again starts the preview
  // with the whole scene.
  const h = capturePage();
  const rows = h.marks(h.capture.renderPanel(ready, { ...preview, region: [.1, .1, .5, .5], status: 'idle', preview: null, preview_size: null }));
  assert.deepEqual(short(rows), {
    source: ['1', 'required', 'todo', true], preview: ['2', 'recommended', 'todo', false], region: ['3', 'optional', 'todo', false],
    options: ['4', 'optional', 'none', false], consent: ['5', 'required', 'todo', false], start: ['6', 'required', 'todo', false],
  });
  assert.equal(rows.source.tips[1], 'Not done yet. The preview is off. Choose the camera or screen again.');
  assert.equal(rows.region.tips[1], 'Not done: this block is optional, so you can leave it.');
  // Korean says the same with its own words.
  h.locale.setLanguage('ko');
  const korean = h.marks(h.capture.renderPanel(ready, { ...preview, status: 'idle', preview: null }));
  const stopped = h.locale.t('capture.step_source_stopped');
  assert.notEqual(stopped, 'The preview is off. Choose the camera or screen again.', 'the Korean catalog has its own sentence');
  assert.ok(korean.source.tips[1].endsWith(' ' + stopped), korean.source.tips[1]);
});
