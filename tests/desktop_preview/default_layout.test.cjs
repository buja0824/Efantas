const {test}=require('node:test');
const assert=require('node:assert/strict');
const {initialSizes,preferredSizes,scaledSizes,layoutKey}=require('../../deploy/ops_web/static/desktop/workbench-shell.js');

test('large desktop defaults follow the supplied explorer, editor and assistant proportions',()=>{
  for(const [width,height]of [[2244,1020],[1384,800],[1224,700]]){
    const value=initialSizes(width,height);
    assert.ok(Math.abs(value.sidebar/width-.17)<.001);
    assert.ok(Math.abs(value.assistant/width-.266)<.001);
    assert.ok((width-value.sidebar-value.assistant)/width>.56);
    // The lower panel opens tall enough for three lines of guidance or log (170-190 px).
    assert.ok(value.activity>=170&&value.activity<=190);
    // A normal window (a dock 640 px or taller) opens it at 184-190 px, so the guidance column's action shows without a scrollbar.
    if(height>=640)assert.ok(value.activity>=184,`${width}x${height}: ${value.activity}`);
  }
  // A short window keeps the 170 px lower panel and the room for the work area.
  assert.equal(initialSizes(1024,569).activity,170);
});

test('the supplied large capture keeps a three-line lower row and roomier side columns',()=>{
  const value=initialSizes(2244,1020);
  assert.ok(value.sidebar>350&&value.sidebar<400);
  assert.ok(value.assistant>550&&value.assistant<650);
  assert.equal(value.activity,190);
});

test('default geometry remains bounded at implausible sizes and does not alter user geometry',()=>{
  for(const width of [1,760,1000,Number.MAX_VALUE]){
    for(const height of [1,500,900,Number.MAX_VALUE]){
      const value=initialSizes(width,height);
      assert.ok(value.sidebar>=168&&value.sidebar<=600);
      assert.ok(value.assistant>=260&&value.assistant<=900);
      assert.ok(value.activity>=105&&value.activity<=240);
      assert.ok(Object.values(value).every(Number.isSafeInteger));
    }
  }
  const oldSizes={sidebar:220,assistant:320,activity:200};
  assert.deepEqual(preferredSizes(oldSizes),oldSizes);
  assert.equal(layoutKey,'workbench-dock-layout-v2');
});

test('stored pane sizes keep their share when the window size changes',()=>{
  // Taken at a 1376 x 805 grid; Dockview keeps each pane's share while the window resizes, so a pane closed and
  // reopened at another size comes back at the size it would have had without closing.
  const stored={sidebar:234,assistant:366,activity:170,gridWidth:1376,gridHeight:805};
  assert.deepEqual(preferredSizes(stored),stored);
  assert.deepEqual(scaledSizes(stored,1376,805),{sidebar:234,assistant:366,activity:170});
  assert.deepEqual(scaledSizes(stored,1136,700),{sidebar:193,assistant:302,activity:148});
  assert.deepEqual(scaledSizes({assistant:300,gridWidth:1376},1856,900),{assistant:405});
  // Sizes stored before the grid size was kept stay in pixels; implausible grid sizes are ignored.
  assert.deepEqual(scaledSizes({sidebar:220,assistant:320,activity:200},1000,500),{sidebar:220,assistant:320,activity:200});
  assert.deepEqual(scaledSizes({assistant:320,gridWidth:Infinity,gridHeight:-5},1000,500),{assistant:320});
  for(const value of [null,[],{},{gridWidth:1376}])assert.equal(scaledSizes(value,1000,500),null);
});
