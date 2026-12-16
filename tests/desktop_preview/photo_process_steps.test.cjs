'use strict';
// Process blocks inside the New analysis stages: each block's suggested order, level (required, recommended or
// optional) and done mark, tied to the stage's real controls. The page loads process-steps.js; most other unit
// tests load photo-tasks.js alone, which joins the same parts without blocks.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const DESKTOP = path.resolve(__dirname, '../../deploy/ops_web/static/desktop');
const responses = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'), 'utf8')).responses;
const data = name => structuredClone(responses[name].body.data);

function page({language = 'en', steps = true, capture = false} = {}) {
  const context = vm.createContext({console, Intl, URL});
  const files = ['locales/en.js', 'locales/ko.js', 'locales/catalog.js', 'locale.js', ...(steps ? ['process-steps.js'] : []), 'photo-tasks.js', ...(capture ? ['app-capture.js'] : [])];
  for (const file of files) vm.runInContext(fs.readFileSync(path.join(DESKTOP, file), 'utf8'), context, {filename: file});
  assert.equal(context.EfantasLocale.setLanguage(language), true, language);
  return context;
}
const ready = (extra = {}) => ({connection: 'ready', supported: true, can_write: true, busy: false, server_instance_id: 'fixture-server', input: data('inputs.register_path').input, ...extra});
// The compose view for one server state; setup changes the local draft the way the page's controls do.
function compose(extra = {}, setup, options = {}) {
  const context = page(options), controller = context.EfantasPhotoTasks.create({});
  controller.accept(ready(extra));
  setup?.(controller, context);
  return controller.render(options.role || 'general', 'compose');
}
const unescape = text => text.replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
// The index just after the tag that closes the element opened at start (a body may nest the same tag).
function closeOf(html, start, name) {
  const tags = new RegExp('<\\/?' + name + '\\b[^>]*>', 'g');
  tags.lastIndex = start;
  let depth = 0, tag;
  while ((tag = tags.exec(html))) {
    if (tag[0][1] === '/') { if (--depth === 0) return tag.index + tag[0].length; } else depth++;
  }
  return html.length;
}
// Every process block of the analysis stages on the page: its head marks and its whole HTML. Blocks of a panel
// drawn inside a stage (the live capture panel numbers its own steps) are not the stage's blocks.
function blocks(html) {
  const found = [], opening = /<section class="ps-block[^"]*"[^>]*>/g;
  let match;
  while ((match = opening.exec(html))) {
    const attr = name => match[0].match(new RegExp(' ' + name + '="([^"]*)"'))?.[1];
    if (!String(attr('data-key') || '').startsWith('photo-process-')) continue;
    const end = closeOf(html, match.index, 'section');
    const whole = html.slice(match.index, end), bodyAt = whole.indexOf('<div class="ps-body">'), head = whole.slice(0, bodyAt);
    const mark = head.match(/data-ps-icon="(?:done|todo)" data-ps-tip="([^"]*)"/);
    const [, stage, key] = attr('data-key').match(/^photo-process-([a-z]+)-([a-z]+)$/);
    assert.equal(attr('data-photo-process'), key);
    found.push({
      stage, key, start: match.index, end, className: attr('class'),
      level: attr('data-ps-level'), state: attr('data-ps-state'), current: attr('data-ps-current') === 'true',
      order: Number(head.match(/class="ps-order"[^>]*>(\d+)</)?.[1]),
      title: unescape(head.match(/<h3 class="pt-process-title">([^<]*)<\/h3>/)?.[1] ?? ''),
      tip: mark ? unescape(mark[1]) : null,
      body: whole.slice(bodyAt + '<div class="ps-body">'.length, whole.length - '</div></section>'.length),
    });
  }
  return found;
}
const stage = (html, id) => blocks(html).filter(block => block.stage === id);
const find = (html, id, key) => stage(html, id).find(block => block.key === key);
// One line per block: key, level, done state, "next" for the block to do next, and its number.
const rows = (html, id) => stage(html, id).map(block => [block.key, block.level, block.state, block.current ? 'next' : '-', block.order].join(' '));
const planned = (extra = {}) => ({...data('tasks.create'), ...data('plans.ready'), task_confirmed: true, ...extra});

test('input: a fresh analysis numbers the required file block first and the optional method switch after it', () => {
  const sessions = data('capabilities.stage5');
  let html = compose({input: null, capabilities: sessions});
  assert.deepEqual(rows(html, 'input'), ['file required todo next 1', 'method optional none - 2']);
  assert.match(find(html, 'input', 'file').body, /data-photo-action="choose-input"/);
  assert.match(find(html, 'input', 'method').body, /<div class="pt-source-choices"[^>]*><button type="button" data-photo-action="input-mode" data-value="file"/);
  assert.equal(find(html, 'input', 'file').tip, 'Not done yet.');
  // Once chosen, the switch comes first, the file block is done and names the input, and the next block to do is
  // in the request stage.
  html = compose({capabilities: sessions});
  assert.deepEqual(rows(html, 'input'), ['method optional none - 1', 'file required done - 2']);
  assert.equal(find(html, 'input', 'file').tip, 'Done: this block is finished. Chosen: ref_street.jpg');
  assert.equal(find(html, 'input', 'file').title, 'Choose the file to analyze');
  assert.deepEqual(blocks(html).filter(block => block.current).map(block => block.stage + '.' + block.key), ['request.text']);
  // A server without live input offers one input method: no switch block.
  assert.deepEqual(rows(compose({input: null}), 'input'), ['file required todo next 1']);
});

test('input: a video with frame capture adds an optional frame block, done once a frame was captured', () => {
  const capabilities = data('capabilities.stage4_2');
  capabilities.capture = data('capabilities.stage5').capture;
  let html = compose({input: data('inputs.register_video').input, capabilities});
  assert.deepEqual(rows(html, 'input'), ['file required done - 1', 'frame optional todo - 2']);
  assert.match(find(html, 'input', 'frame').body, /data-photo-disclosure="video-capture"/);
  assert.equal(find(html, 'input', 'frame').tip, 'Not done: this block is optional, so you can leave it.');
  html = compose({input: data('inputs.capture_from_video').input, capabilities});
  assert.deepEqual(rows(html, 'input'), ['file required done - 1', 'frame optional done - 2']);
  assert.match(find(html, 'input', 'frame').body, /class="pt-capture-source"/);
  // A plain photo has nothing to capture: no frame block.
  assert.deepEqual(rows(compose({capabilities}), 'input'), ['file required done - 1']);
});

test('input: in live mode only the method switch is a block; the live capture panel is drawn as it is', () => {
  for (const capture of [true, false]) {
    const html = compose({input: null, capabilities: data('capabilities.current')}, controller => controller.action('input-mode', 'live'), {capture});
    assert.deepEqual(rows(html, 'input'), ['method optional none - 1'], 'capture panel loaded: ' + capture);
    const panel = html.indexOf(capture ? '<section class="ac-panel"' : '<section class="pt-session-panel"');
    assert.ok(panel >= find(html, 'input', 'method').end, 'the live panel follows the switch block');
    assert.ok(blocks(html).every(block => panel < block.start || panel >= block.end), 'the live panel is in no block');
    const input = html.indexOf('<details id="photo-input"');
    assert.ok(input >= 0 && panel > input && panel < closeOf(html, input, 'details'), 'the live panel stays in the input stage');
    // The capture panel keeps its own numbered steps, all inside the panel.
    const own = [...html.matchAll(/<section class="ps-block[^"]*"[^>]*data-key="capture-step-([a-z]+)"/g)];
    if (capture) {
      assert.ok(own.length >= 3, 'the capture panel draws its own steps');
      const end = closeOf(html, panel, 'section');
      assert.ok(own.every(step => step.index > panel && step.index < end), 'its steps stay in the panel');
    } else {
      assert.equal(own.length, 0);
    }
  }
});

test('request: write, interpret and answer the follow-up are required, the LLM choice is recommended', () => {
  let html = compose();
  assert.deepEqual(rows(html, 'request'), ['text required todo next 1', 'llm recommended done - 2', 'interpret required todo - 3', 'more optional none - 4']);
  assert.deepEqual(stage(html, 'request').map(block => block.title), ['Write the request', 'Choose how to interpret', 'Interpret the request', 'Other ways to ask']);
  assert.equal(find(html, 'request', 'llm').tip, 'Done: this block is finished. Chosen: Automatic');
  // Each block holds its own control.
  assert.match(find(html, 'request', 'text').body, /<textarea id="photo-request-text" data-photo-field="requestText"/);
  assert.match(find(html, 'request', 'llm').body, /^<fieldset class="pt-llm-picker">/);
  assert.match(find(html, 'request', 'interpret').body, /^<button type="button" data-photo-action="submit-text"/);
  const more = find(html, 'request', 'more').body;
  for (const part of ['data-photo-disclosure="request-form"', 'href="#', 'data-photo-disclosure="quick-answer"']) assert.ok(more.includes(part), part);
  // Written: sending it is next.
  html = compose({}, controller => controller.setDraft('requestText', 'Find the red car'));
  assert.deepEqual(rows(html, 'request'), ['text required done - 1', 'llm recommended done - 2', 'interpret required todo next 3', 'more optional none - 4']);
  // Interpreted: a restored or form request leaves the local text empty, and the answer still counts for both.
  html = compose(data('tasks.create'));
  assert.deepEqual(rows(html, 'request'), ['text required done - 1', 'llm recommended done - 2', 'interpret required done - 3', 'more optional none - 4']);
});

test('request: a follow-up question adds a required details block after the interpret block', () => {
  const html = compose({request_text: 'Find the car', clarification: {question: 'Which car?', origin: 'server'}}, controller => controller.setDraft('requestText', 'Find the car'));
  assert.deepEqual(rows(html, 'request'), ['text required done - 1', 'llm recommended done - 2', 'interpret required done - 3', 'details required todo next 4', 'more optional none - 5']);
  assert.equal(find(html, 'request', 'interpret').tip, 'Done: this block is finished. More details were requested. Answer below.');
  assert.equal(find(html, 'request', 'details').title, 'Add more details');
  assert.match(find(html, 'request', 'details').body, /^<aside id="photo-clarification" class="pt-clarification">/);
  assert.ok(html.indexOf('data-photo-action="submit-text"') < html.indexOf('id="photo-clarification"'), 'the question follows the interpret button');
  assert.equal((html.match(/id="photo-clarification"/g) || []).length, 1);
});

test('request: a changed request and an unavailable interpretation method are the next block to fix', () => {
  let html = compose(planned({plan_confirmed: true}), controller => controller.setDraft('requestText', 'Something else'));
  assert.deepEqual(rows(html, 'request'), ['text required done - 1', 'llm recommended done - 2', 'interpret required todo next 3', 'more optional none - 4']);
  assert.equal(find(html, 'request', 'interpret').tip, 'Not done yet. The request changed. Send it again and review the new interpretation.');
  html = compose({capabilities: {interpretation: {profiles: ['auto', 'local'], available: {auto: true, local: false}}}}, controller => {
    controller.setDraft('requestText', 'Find the red car');
    controller.setDraft('llmProfile', 'local');
  });
  assert.deepEqual(rows(html, 'request'), ['text required done - 1', 'llm recommended todo next 2', 'interpret required todo - 3', 'more optional none - 4']);
  assert.equal(find(html, 'request', 'llm').tip, 'Not done yet. The selected interpretation method is unavailable. Choose another method or check connection settings.');
});

test('confirm: reading is recommended, the checkbox and creating the plan are required', () => {
  let html = compose(data('tasks.create'));
  assert.deepEqual(rows(html, 'confirm'), ['read recommended none - 1', 'check required todo next 2', 'plan required todo - 3']);
  assert.deepEqual(stage(html, 'confirm').map(block => block.title), ['Read the interpretation', 'Confirm the request', 'Create the plan']);
  assert.match(find(html, 'confirm', 'check').body, /^<label class="pt-check"><input type="checkbox" id="photo-confirm-task">/);
  assert.match(find(html, 'confirm', 'check').body, /id="photo-confirm-hint"/);
  assert.match(find(html, 'confirm', 'plan').body, /^<button type="button" data-photo-action="confirm-task"/);
  html = compose(data('tasks.create'), controller => controller.setDraft('confirmed', true));
  assert.deepEqual(rows(html, 'confirm'), ['read recommended none - 1', 'check required done - 2', 'plan required todo next 3']);
  // Creating the plan clears the local checkbox; the server's confirmation keeps both blocks done.
  html = compose(planned({plan_confirmed: false}));
  assert.deepEqual(rows(html, 'confirm'), ['read recommended none - 1', 'check required done - 2', 'plan required done - 3']);
  assert.equal(find(html, 'confirm', 'check').tip, 'Done: this block is finished. You already confirmed this request.');
  assert.match(find(html, 'confirm', 'check').body, /<input type="checkbox" id="photo-confirm-task">/);
});

test('plan: approving the version is required; settings are optional until edits wait to be applied', () => {
  let html = compose(planned({plan_confirmed: false}));
  assert.deepEqual(rows(html, 'plan'), ['review recommended none - 1', 'settings optional none - 2', 'approve required todo next 3']);
  assert.deepEqual(stage(html, 'plan').map(block => block.title), ['Read the plan', 'Change plan settings', 'Approve this plan version']);
  assert.match(find(html, 'plan', 'settings').body, /^<section class="pt-plan-editor"/);
  assert.match(find(html, 'plan', 'approve').body, /data-photo-action="confirm-plan"/);
  // Approved: only the head stays, naming the reviewed version.
  html = compose(planned({plan_confirmed: true}));
  assert.deepEqual(rows(html, 'plan'), ['review recommended none - 1', 'settings optional none - 2', 'approve required done - 3']);
  const approved = find(html, 'plan', 'approve');
  assert.equal(approved.tip, 'Done: this block is finished. Plan version 1: reviewed');
  assert.equal(approved.body, '');
  assert.match(approved.className, /\bpt-process-head-only\b/);
  assert.doesNotMatch(html, /data-photo-action="confirm-plan"/);
  // Unapplied edits block approval and start, so the settings block is required and next.
  html = compose(planned({plan_confirmed: true, capabilities: data('capabilities.stage5')}), (controller, context) => {
    controller.action('plan-edit-choice', JSON.stringify({scope: context.EfantasPhotoTasks.planScope(controller.snapshot().state), name: 'detector', value: 'open'}));
  });
  assert.deepEqual(rows(html, 'plan'), ['review recommended none - 1', 'settings required todo next 2', 'approve required done - 3']);
  assert.equal(find(html, 'plan', 'settings').tip, 'Not done yet. The plan has unapplied edits. Apply or discard them first.');
  // A server without plan approval has no approve block.
  assert.deepEqual(rows(compose(planned()), 'plan'), ['review recommended none - 1', 'settings optional none - 2']);
});

test('a restored finished run marks the steps it passed as done, as the stage badges do; running again still needs approval', () => {
  // After a restart the server's confirmation and the plan approval are gone, but the finished run of this exact
  // task, plan and input on the same server shows that these steps were done.
  const finished = data('runs.succeeded');
  finished.run = {...finished.run, server_instance_id: 'fixture-server'};
  const restored = planned({task_confirmed: false, plan_confirmed: false, ...finished});
  const html = compose(restored);
  assert.deepEqual(rows(html, 'confirm'), ['read recommended none - 1', 'check required done - 2', 'plan required done - 3']);
  // Each says it counts from the finished analysis and that running again needs the step again.
  const passed = 'Done: this block is finished. Based on the finished analysis. To run it again, do this step again.';
  assert.equal(find(html, 'confirm', 'check').tip, passed);
  assert.equal(find(html, 'confirm', 'plan').tip, passed);
  assert.deepEqual(rows(html, 'plan'), ['review recommended none - 1', 'settings optional none - 2', 'approve required done - 3']);
  assert.equal(find(html, 'plan', 'approve').tip, passed);
  assert.deepEqual(rows(html, 'execute'), ['start required done - 1', 'progress optional none - 2']);
  // The approval to run again is still asked for, and the start stays blocked until then.
  assert.match(find(html, 'plan', 'approve').body, /data-photo-action="confirm-plan"/);
  assert.match(find(html, 'execute', 'start').body, /data-photo-action="start-run" aria-disabled="true"/);
  // A request the server still holds as confirmed keeps its own words.
  const held = compose(planned({task_confirmed: true, plan_confirmed: false, ...finished}));
  assert.equal(find(held, 'confirm', 'check').tip, 'Done: this block is finished. You already confirmed this request.');
  assert.equal(find(held, 'confirm', 'plan').tip, 'Done: this block is finished.');
  // The same restored run with an edited request, or with another plan, passed nothing.
  const edited = compose(restored, controller => controller.setDraft('requestText', 'Something else'));
  assert.deepEqual(rows(edited, 'confirm'), ['read recommended none - 1', 'check required todo - 2', 'plan required todo - 3']);
  const other = {run: {...finished.run, plan_revision: 99}};
  assert.deepEqual(rows(compose(planned({task_confirmed: false, plan_confirmed: false, ...other})), 'confirm'),
    ['read recommended none - 1', 'check required todo next 2', 'plan required todo - 3']);
});

test('execute: starting is required and done once a run of this plan exists; progress follows it', () => {
  let html = compose(planned({plan_confirmed: true}));
  assert.deepEqual(rows(html, 'execute'), ['start required todo next 1']);
  assert.match(find(html, 'execute', 'start').body, /data-photo-action="start-run" class="button primary"/);
  html = compose(planned({plan_confirmed: true, ...data('runs.succeeded')}));
  assert.deepEqual(rows(html, 'execute'), ['start required done - 1', 'progress optional none - 2']);
  assert.equal(find(html, 'execute', 'start').tip, 'Done: this block is finished. Run status: Completed');
  assert.match(find(html, 'execute', 'progress').body, /href="#[^"]*">View progress<\/a>/);
  assert.match(find(html, 'execute', 'progress').body, /href="#[^"]*">View results<\/a>/);
  assert.doesNotMatch(find(html, 'execute', 'start').body, /View progress/);
  // A run of another plan does not count as started.
  const other = data('runs.succeeded');
  other.run.plan_id = 'plan_other';
  assert.deepEqual(rows(compose(planned({plan_confirmed: true, ...other})), 'execute'), ['start required todo next 1', 'progress optional none - 2']);
});

test('a plan whose models are missing: a new plan is the block to do after preparing; approval and start claim nothing', () => {
  // The server refuses to approve or start a plan that is not ready, and the plan never changes by itself: after the
  // models are prepared, the request is confirmed again and a new plan is created.
  const needsSetup = (extra = {}) => ({...data('tasks.create'), ...data('plans.needs_setup_detector_not_deployed'), task_confirmed: true, ...extra});
  for (const approved of [true, false]) {
    const html = compose(needsSetup({plan_confirmed: approved}));
    assert.deepEqual(rows(html, 'confirm'), ['read recommended none - 1', 'check required todo - 2', 'plan required todo - 3'], String(approved));
    assert.equal(find(html, 'confirm', 'plan').tip, 'Not done yet. After preparation, review the request and create a new plan. Analysis will not start automatically.');
    assert.match(find(html, 'confirm', 'check').body, /id="photo-confirm-hint"/, 'the box is required again');
    assert.deepEqual(rows(html, 'plan'), ['review recommended none - 1', 'settings optional none - 2', 'approve required none - 3'], String(approved));
    assert.deepEqual(rows(html, 'execute'), ['start required none - 1'], String(approved));
    assert.ok(!blocks(html).some(block => block.current), 'no block points at a control the server refuses');
  }
  // Ticking the box finishes the confirmation; creating the new plan is still to do.
  const ticked = compose(needsSetup({plan_confirmed: true}), controller => controller.setDraft('confirmed', true));
  assert.deepEqual(rows(ticked, 'confirm'), ['read recommended none - 1', 'check required done - 2', 'plan required todo - 3']);
  assert.doesNotMatch(find(ticked, 'confirm', 'check').body, /id="photo-confirm-hint"/);
  // A ready plan keeps its done marks, and a done confirmation no longer shows the "required" hint under its box.
  const ready = compose(planned({plan_confirmed: true}));
  assert.deepEqual(rows(ready, 'confirm'), ['read recommended none - 1', 'check required done - 2', 'plan required done - 3']);
  assert.doesNotMatch(find(ready, 'confirm', 'check').body, /id="photo-confirm-hint"/);
  assert.match(find(ready, 'confirm', 'check').body, /<input type="checkbox" id="photo-confirm-task">/, 'the box is still there to rebuild');
  assert.deepEqual(rows(ready, 'execute'), ['start required todo next 1']);
});

test('only the current stage marks a block as next, and a changed request undoes the later done marks', () => {
  const html = compose(planned({plan_confirmed: true, ...data('runs.succeeded')}), controller => controller.setDraft('requestText', 'Something else'));
  assert.deepEqual(blocks(html).filter(block => block.current).map(block => block.stage + '.' + block.key), ['request.interpret']);
  assert.deepEqual(rows(html, 'confirm'), ['read recommended none - 1', 'check required todo - 2', 'plan required todo - 3']);
  assert.deepEqual(rows(html, 'plan'), ['review recommended none - 1', 'settings optional none - 2', 'approve required todo - 3']);
  assert.deepEqual(rows(html, 'execute'), ['start required todo - 1', 'progress optional none - 2']);
  const changed = 'Not done yet. The request changed. Send it again and review the new interpretation.';
  assert.equal(find(html, 'plan', 'approve').tip, changed);
  assert.equal(find(html, 'execute', 'start').tip, changed);
  // New warnings to review do the same with their own note.
  const warned = compose(planned({plan_confirmed: true, ...data('runs.succeeded')}), controller => controller.setDraft('warningReviewRequired', true));
  assert.equal(find(warned, 'execute', 'start').tip, 'Not done yet. There is new information to review. Check the request again.');
  assert.equal(find(warned, 'confirm', 'check').state, 'todo');
});

test('blocks sit inside the stage disclosures, below their unchanged summaries, with unique keys', () => {
  const html = compose(planned({plan_confirmed: false, capabilities: data('capabilities.stage5')}));
  for (const [id, section] of [['input', 'input'], ['request', 'request'], ['confirm', 'interpretation'], ['plan', 'plan'], ['execute', 'run']]) {
    const open = html.indexOf('<details id="photo-' + id + '" data-photo-section="' + section + '" tabindex="-1" class="pt-stage pt-section');
    assert.ok(open >= 0, id);
    const summaryEnd = html.indexOf('</summary>', open), close = closeOf(html, open, 'details');
    assert.match(html.slice(open, summaryEnd), /<summary><span class="pt-stage-heading"><span class="pt-step-number">\d<\/span>/);
    for (const block of stage(html, id)) assert.ok(block.start > summaryEnd && block.end <= close, id + '.' + block.key);
  }
  const keys = [...html.matchAll(/data-key="(photo-process-[^"]+)"/g)].map(match => match[1]);
  assert.ok(keys.length >= 10);
  assert.equal(new Set(keys).size, keys.length);
});

test('without process-steps.js the stages draw the same parts in the same order, without blocks', () => {
  const html = compose({request_text: 'Find the car', clarification: {question: 'Which car?', origin: 'server'}}, controller => controller.setDraft('requestText', 'Find the car'), {steps: false});
  assert.doesNotMatch(html, /ps-block|data-photo-process=/);
  const order = ['id="photo-request-text"', 'class="pt-llm-picker"', 'data-photo-action="submit-text"', 'id="photo-clarification"', 'data-photo-disclosure="request-form"', 'data-photo-disclosure="quick-answer"'].map(part => html.indexOf(part));
  assert.ok(order.every(at => at >= 0), String(order));
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  const run = compose(planned({plan_confirmed: true, ...data('runs.succeeded')}), null, {steps: false});
  assert.ok(run.indexOf('data-photo-action="start-run"') < run.indexOf('View progress'), 'start comes before the run details');
});

test('block titles and notes come from both catalogs; the code fallbacks equal the English text', () => {
  const source = fs.readFileSync(path.join(DESKTOP, 'photo-tasks.js'), 'utf8');
  const used = [...source.matchAll(/tr\('(analysis\.process\.[a-z_.]+)',"([^"]*)"/g)];
  assert.ok(used.length >= 20, String(used.length));
  const context = page();
  const en = context.EfantasLocale_en.messages, ko = context.EfantasLocale_ko.messages;
  for (const [, key, fallback] of used) {
    assert.equal(en[key], fallback, key);
    assert.equal(typeof ko[key], 'string', key);
    assert.ok(ko[key].trim() && ko[key] !== en[key], key);
    assert.equal(ko[key].includes('{'), fallback.includes('{'), key);
  }
  const keys = Object.keys(en).filter(key => key.startsWith('analysis.process.'));
  assert.deepEqual(Object.keys(ko).filter(key => key.startsWith('analysis.process.')), keys);
  assert.deepEqual([...new Set(used.map(match => match[1]))].sort(), [...keys].sort());
  // The Korean page draws the Korean titles, marks and notes.
  const html = compose({capabilities: data('capabilities.stage5')}, null, {language: 'ko'});
  assert.equal(find(html, 'input', 'file').title, ko['analysis.process.input.file']);
  assert.equal(find(html, 'request', 'text').title, ko['analysis.process.request.text']);
  assert.equal(find(html, 'input', 'file').tip, ko['process_step.tip.done'] + ' ' + ko['analysis.process.note.input'].replace('{name}', 'ref_street.jpg'));
  assert.match(html, new RegExp('data-ps-tip="' + ko['process_step.tip.required'].replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '"'));
});
