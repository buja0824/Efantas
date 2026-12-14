const {test}=require('node:test');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const assert=require('node:assert/strict');
const {normalize,measure,defaults}=require('../../deploy/ops_web/static/desktop/panel-layout.js');
test('only finite versioned pane sizes are restored',()=>{
  for(const value of [null,[],{version:2,sidebar:300}])assert.deepEqual(normalize(value),defaults);
  assert.deepEqual(normalize({version:1,sidebar:0,assistant:1e8,workflow:NaN,extra:'ignored'}),{version:1,sidebar:72,assistant:680,workflow:220});
  assert.equal(normalize({version:1,sidebar:'300'}).sidebar,222);
});
test('central work area stays usable while large preferred panes are constrained',()=>{
  const preferred={version:1,sidebar:420,assistant:680,workflow:420};
  for(const width of [760,850,1000,1440,1920])for(const height of [500,680,950]){
    const actual=measure(preferred,width,height);
    assert.ok(actual.main>=360);
    assert.ok(actual.workflow+320+92+8<=height);
    if(!actual.drawer)assert.equal(actual.sidebar+8+actual.main+actual.assistant+8,width);
    else assert.ok(actual.assistant+8<=actual.appWidth);
  }
  assert.equal(preferred.assistant,680);assert.equal(measure(preferred,1920,1080).assistant,680);
});
test('hidden assistant gives its space back; tiny windows never produce negative dimensions',()=>{
  const a=measure(defaults,900,680,92,false);assert.equal(a.main,900-a.sidebar-8);assert.equal(a.drawer,false);
  for(const size of [100,300,400])for(const name of ['sidebar','assistant','workflow','main'])assert.ok(measure(defaults,size,size)[name]>=0);
});

test('folded lower panes return all their height without changing a saved expanded size',()=>{
  const preferred={...defaults,workflow:340};
  const closed=measure(preferred,1280,720,126,false,false);
  const open=measure(preferred,1280,720,126,false,true);
  assert.equal(closed.workflow,0);assert.equal(closed.workflowVisible,false);
  assert.ok(open.workflow>0);assert.equal(preferred.workflow,340);
});
