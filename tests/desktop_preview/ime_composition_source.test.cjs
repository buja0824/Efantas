'use strict';
// Korean, Japanese and Chinese input methods compose a syllable over several input events (isComposing). A field that is replaced by a redraw
// during the composition loses the syllable. These handlers redraw on typing; each must wait for compositionend.
const test=require('node:test');const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');
const dir=path.join(__dirname,'..','..','deploy','ops_web','static','desktop');
const src=name=>fs.readFileSync(path.join(dir,name),'utf8');

test('the analysis request fields redraw at compositionend, not while composing',()=>{
  const s=src('photo-tasks.js');
  assert.match(s,/if\(event\.isComposing\)composingEmit=true;else emit\(\);/);
  assert.match(s,/addEventListener\('compositionend',event=>\{const key=event\.target\.dataset\?\.photoField;if\(key&&composingEmit\)\{composingEmit=false;setDraft\(key,event\.target\.value\);emit\(\);\}\}\)/);
});
test('the new-search request waits for the composition to end',()=>{
  const s=src('search-restart.js');
  assert.match(s,/if\(e\.isComposing\)return;redraw\(\);sync\(\);/);
  assert.match(s,/addEventListener\('compositionend',changedDraft\)/);
});
test('the prompt request in review waits for the composition to end',()=>{
  const s=src('prompt-flow.js');
  assert.match(s,/if\(state\.phase==='review'&&!e\.isComposing\)redraw\(\);/);
  assert.match(s,/addEventListener\('compositionend',input\)/);
});
test('the task document text waits for the composition to end',()=>{
  const s=src('task-documents.js');
  assert.match(s,/taskDoc==='text'&&!event\.isComposing\)setText\(event\.target\.value\)/);
  assert.match(s,/addEventListener\('compositionend',event=>\{if\(event\.target\?\.dataset\?\.taskDoc==='text'\)setText\(event\.target\.value\);\}\)/);
});
test('an Enter that ends a composition does not send the assistant message',()=>{
  assert.match(src('assistant.js'),/e\.key==='Enter'&&\(e\.ctrlKey\|\|e\.metaKey\)&&!e\.isComposing\)\{e\.preventDefault\(\);send\(\);\}/);
});
