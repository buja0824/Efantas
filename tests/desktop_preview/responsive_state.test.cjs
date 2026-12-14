/* Responsive decisions use logical viewport dimensions and bounded display sizes. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {responsiveModeFor,initialSizes,preferredSizes}=require('../../deploy/ops_web/static/desktop/workbench-shell.js');

test('non-finite viewport dimensions fall back independently to a usable wide viewport',()=>{
  for(const invalid of [NaN,Infinity,-Infinity,undefined,null,'900',{},[]]){
    assert.equal(responsiveModeFor(invalid,600),'wide','Invalid width uses the wide fallback.');
    assert.equal(responsiveModeFor(900,invalid),'stacked','Invalid height preserves a valid narrow width.');
    assert.equal(responsiveModeFor(invalid,invalid),'wide','Both invalid dimensions use the fallback.');
  }
});

test('short-height handling takes precedence over wide physical screens',()=>{
  for(const width of [507,760,999,1000,1440,3840]){
    assert.equal(responsiveModeFor(width,499.99),'unified');
    assert.notEqual(responsiveModeFor(width,500),'unified');
  }
});

test('fractional CSS viewport boundaries do not require rounding before selecting a mode',()=>{
  assert.equal(responsiveModeFor(999.99,500),'stacked');
  assert.equal(responsiveModeFor(1000,500),'wide');
  assert.equal(responsiveModeFor(1000.01,500),'wide');
  assert.equal(responsiveModeFor(1000,499.999),'unified');
});

test('minimum native windows use their available logical space at larger zoom',()=>{
  assert.equal(responsiveModeFor(760,600),'stacked');
  assert.equal(responsiveModeFor(760/1.25,600/1.25),'unified');
  assert.equal(responsiveModeFor(760/1.5,600/1.5),'unified');
  assert.equal(responsiveModeFor(1440/1.5,960/1.5),'stacked');
});

test('invalid initial dimensions use defaults without replacing the other valid dimension',()=>{
  const defaults=initialSizes(1224,700);
  for(const invalid of [NaN,Infinity,-Infinity,undefined,null,'1440',{},[],0,-1]){
    assert.deepEqual(initialSizes(invalid,invalid),defaults);
    const narrow=initialSizes(invalid,400);
    assert.equal(narrow.sidebar,defaults.sidebar);
    assert.equal(narrow.assistant,defaults.assistant);
    assert.equal(narrow.activity,initialSizes(1224,400).activity);
    const tall=initialSizes(1600,invalid);
    assert.equal(tall.sidebar,initialSizes(1600,700).sidebar);
    assert.equal(tall.assistant,initialSizes(1600,700).assistant);
    assert.equal(tall.activity,defaults.activity);
  }
});

test('extreme positive viewports produce finite integer dimensions within the UI budget',()=>{
  for(const width of [Number.MIN_VALUE,1,220,507,1000,1440,10000,Number.MAX_VALUE]){
    for(const height of [Number.MIN_VALUE,1,80,400,700,10000,Number.MAX_VALUE]){
      const result=initialSizes(width,height);
      assert.deepEqual(Object.keys(result).sort(),['activity','assistant','sidebar']);
      assert.ok(Object.values(result).every(Number.isSafeInteger));
      assert.ok(result.sidebar>=168&&result.sidebar<=600);
      assert.ok(result.assistant>=260&&result.assistant<=900);
      assert.ok(result.activity>=105&&result.activity<=240);
    }
  }
});

test('preferred dimensions do not shrink as the corresponding valid viewport grows',()=>{
  let previous=initialSizes(1,1);
  for(const size of [250,500,760,1000,1440,2000,4000]){
    const current=initialSizes(size,size);
    for(const key of ['sidebar','assistant','activity'])assert.ok(current[key]>=previous[key],key);
    previous=current;
  }
});

test('display-size calculations return independent values and do not alter viewport inputs',()=>{
  const viewport=Object.freeze({width:1440,height:960});
  const first=initialSizes(viewport.width,viewport.height);
  const expected={...first};
  first.sidebar=9999;
  first.request='SMOKE_SYNTHETIC_REQUEST';
  assert.deepEqual(initialSizes(viewport.width,viewport.height),expected);
  assert.deepEqual(viewport,{width:1440,height:960});
});

test('missing and foreign preferred-size records cannot replace a usable preference',()=>{
  for(const value of [undefined,null,false,true,0,200,'sizes',[],[220,320,180],{},
    {width:220,height:180},{request:'SMOKE_SYNTHETIC_ONLY'}]){
    assert.equal(preferredSizes(value),null);
  }
});

test('preferred dimensions accept the documented boundaries and fractional CSS pixels',()=>{
  assert.deepEqual(preferredSizes({sidebar:80,assistant:900,activity:135.5}),{
    sidebar:80,assistant:900,activity:135.5
  });
  for(const key of ['sidebar','assistant','activity']){
    assert.deepEqual(preferredSizes({[key]:80}),{[key]:80});
    assert.deepEqual(preferredSizes({[key]:900}),{[key]:900});
  }
});

test('non-finite, out-of-range or non-numeric preferred dimensions are rejected without coercion',()=>{
  for(const invalid of [NaN,Infinity,-Infinity,-1,0,79.99,900.01,Number.MAX_VALUE,
    undefined,null,false,true,'220',[],{},new Number(220),220n,Symbol('synthetic')]){
    for(const key of ['sidebar','assistant','activity']){
      assert.equal(preferredSizes({[key]:invalid}),null,key);
    }
  }
});

test('a partly corrupt preference preserves only its known valid dimensions',()=>{
  assert.deepEqual(preferredSizes({sidebar:220,assistant:Infinity,activity:180}),{sidebar:220,activity:180});
  assert.deepEqual(preferredSizes({sidebar:'220',assistant:320,activity:-1}),{assistant:320});
});

test('preferred-size metadata never carries execution state, credentials or model paths',()=>{
  const marker='SMOKE_SYNTHETIC_PRIVATE_SIZE_SENTINEL';
  const value={sidebar:200,assistant:300,activity:180,request:marker,consent:true,
    api_key:marker,origin:'https://example.invalid/'+marker,model_path:'/synthetic/'+marker,
    plan:{nodes:[{params:{path:marker}}]},images:{frame:marker}};
  Object.defineProperty(value,'__proto__',{enumerable:true,value:{synthetic:marker}});
  const result=preferredSizes(value);
  assert.deepEqual(result,{sidebar:200,assistant:300,activity:180});
  assert.equal(Object.getPrototypeOf(result),Object.prototype);
  assert.ok(!JSON.stringify(result).includes(marker));
});

test('sanitizing preferred sizes is detached from its input and earlier return values',()=>{
  const value=Object.freeze({sidebar:200,assistant:300,activity:180});
  const result=preferredSizes(value);
  assert.notEqual(result,value);
  result.sidebar=800;
  result.request='SMOKE_SYNTHETIC_ONLY';
  assert.deepEqual(preferredSizes(value),{sidebar:200,assistant:300,activity:180});
  assert.deepEqual(value,{sidebar:200,assistant:300,activity:180});
});
