'use strict';
const koFixtures = require('./fixtures/ko/copy_ranges.test.json');
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
// The display copy turns sentence dashes into ': ' but must keep number ranges such as 0.0–1.8 s.
test('number ranges keep their en dash while sentence dashes become colons',()=>{
  const source=fs.readFileSync(require.resolve('../../deploy/ops_web/static/desktop/photo-tasks.js'),'utf8');
  const pattern=source.match(/const copy = value => \(.*?\)\.replace\((\/.*?\/g), ': '\);/);
  assert.ok(pattern,'copy() not found');
  const re=eval(pattern[1]);
  const apply=text=>text.replace(re,': ');
  assert.equal(apply(koFixtures.number_ranges_keep_their_en_dash_while.apply_text),koFixtures.number_ranges_keep_their_en_dash_while.expected);
  assert.equal(apply(koFixtures.number_ranges_keep_their_en_dash_while.apply_text_2),koFixtures.number_ranges_keep_their_en_dash_while.expected_2);
  assert.equal(apply('first – second'),'first: second');
});
