const {test}=require('node:test');
const assert=require('node:assert/strict');
const shell=require('../../deploy/ops_web/static/desktop/workbench-shell.js');

test('short viewports preserve usable height by putting auxiliary work in tabs',()=>{
  for(const width of [567,850,1024,1500])assert.equal(shell.responsiveModeFor(width,499),'unified');
});

test('narrow but sufficiently tall viewports stack side panels without moving the bottom row',()=>{
  assert.equal(shell.responsiveModeFor(999,500),'stacked');
  assert.equal(shell.responsiveModeFor(850,700),'stacked');
  assert.equal(shell.responsiveModeFor(1000,500),'wide');
  assert.equal(shell.responsiveModeFor(1500,937),'wide');
});

test('mode selection uses logical viewport dimensions at increased zoom',()=>{
  assert.equal(shell.responsiveModeFor(850 / 1.5,577 / 1.5),'unified');
  assert.equal(shell.responsiveModeFor(1024 / 1.25,677 / 1.25),'stacked');
  assert.equal(shell.responsiveModeFor(1500 / 1.25,937 / 1.25),'wide');
});

test('boundary-sized updates remain ordinary display modes and do not throw',()=>{
  for(const [width,height]of [[0,0],[NaN,NaN],[Infinity,Infinity],[-1,-1],[1000,499.99],[999.99,500]]){
    const mode=shell.responsiveModeFor(width,height);
    assert.ok(['wide','stacked','unified'].includes(mode));
  }
});

test('default panel sizes are detached display values with no execution or permission fields',()=>{
  const value=shell.initialSizes(1500,900),keys=Object.keys(value).sort();
  assert.deepEqual(keys,['activity','assistant','sidebar']);
  assert.ok(Object.values(value).every(number=>Number.isFinite(number)&&number>0));
  value.sidebar=0;
  assert.ok(shell.initialSizes(1500,900).sidebar>0);
});

test('persisted panel geometry rejects corrupt values and drops unrelated state',()=>{
  for(const value of [null,[],true,'{"sidebar":200}',{sidebar:NaN},{assistant:Infinity},{activity:-1},{sidebar:79},{assistant:901}])
    assert.equal(shell.preferredSizes(value),null);
  const input={sidebar:262,assistant:308,activity:198,apiKey:'unused',url:'https://invalid.example',task_confirmed:true};
  const sizes=shell.preferredSizes(input);
  assert.deepEqual(sizes,{sidebar:262,assistant:308,activity:198});
  sizes.sidebar=300;
  assert.equal(input.sidebar,262);
});
