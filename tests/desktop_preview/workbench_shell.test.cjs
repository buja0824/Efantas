/* Persistence and route boundaries for the presentation-only workbench. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const shell=require('../../deploy/ops_web/static/desktop/workbench-shell.js');
const routes=['home','photo-tasks','analysis-results','connections','settings','analysis-blocks'];

function layout() {
  return {
    grid:{root:{type:'branch',data:[{type:'leaf',data:{id:'main',views:['page:home'],activeView:'page:home'}}]},width:1280,height:800,orientation:'HORIZONTAL'},
    panels:{
      'page:home':{id:'page:home',contentComponent:'page',title:'Home'},
      navigation:{id:'navigation',contentComponent:'navigation',title:'Explorer'},
      assistant:{id:'assistant',contentComponent:'assistant',title:'Assistant'},
      activity:{id:'activity',contentComponent:'activity',title:'Execution'},
      properties:{id:'properties',contentComponent:'properties',title:'Properties'}
    }
  };
}

test('a known presentation layout is accepted without mutating the supplied object',()=>{
  const value=layout(),before=structuredClone(value);
  assert.equal(shell.validLayout(value,routes),true);
  assert.deepEqual(value,before);
});

test('invalid persisted values are rejected before reaching Dockview',()=>{
  for(const value of [null,[],false,'layout',{}, {grid:{},panels:[]},{grid:{},panels:{}}])
    assert.equal(shell.validLayout(value,routes),false,JSON.stringify(value));
});

test('foreign routes cannot create app pages from saved layouts',()=>{
  for(const id of ['page:foreign','page:javascript:alert(1)','page:../../.env','page:home?execute=true']){
    const value=layout();value.panels[id]={id,contentComponent:'page'};
    assert.equal(shell.validLayout(value,routes),false,id);
  }
});

test('a trusted panel ID cannot request an arbitrary component',()=>{
  for(const id of ['navigation','assistant','activity','properties','page:home']){
    const value=layout();value.panels[id].contentComponent='execute-server-command';
    assert.equal(shell.validLayout(value,routes),false,id);
  }
});

test('saved identifiers cannot impersonate another panel or an unlisted system panel',()=>{
  const mismatched=layout();mismatched.panels.assistant.id='navigation';
  assert.equal(shell.validLayout(mismatched,routes),false);
  const unlisted=layout();unlisted.panels.runner={id:'runner',contentComponent:'runner'};
  assert.equal(shell.validLayout(unlisted,routes),false);
});

test('saved execution or credential parameters are never accepted as layout state',()=>{
  for(const params of [{request:'Do not execute this restored request'}, {api_key:'SMOKE_SYNTHETIC_ONLY'},
    {server_url:'https://example.invalid',consent:true}, {plan:{run_id:'synthetic-run'}},{}]){
    const value=layout();value.panels['page:home'].params=params;
    assert.equal(shell.validLayout(value,routes),false,JSON.stringify(params));
  }
});

test('serialized prototype keys cannot pass for system panels',()=>{
  const value=layout();
  Object.defineProperty(value.panels,'__proto__',{enumerable:true,value:{id:'__proto__',contentComponent:'navigation'}});
  assert.equal(shell.validLayout(value,routes),false);
});

test('analysis-blocks is a deliberate app page and not an arbitrary route alias',()=>{
  const value=layout();value.panels['page:analysis-blocks']={id:'page:analysis-blocks',contentComponent:'page'};
  assert.equal(shell.validLayout(value,routes),true);
  assert.equal(shell.validLayout(value,routes.filter(route=>route!=='analysis-blocks')),false);
});

test('section routing preserves a fitting user context and falls back for unknown routes',()=>{
  assert.equal(shell.sectionFor('activity','runs'),'runs');
  assert.equal(shell.sectionFor('activity','workspace'),'workspace');
  assert.equal(shell.sectionFor('settings','models'),'settings');
  assert.equal(shell.sectionFor('unexpected-route','research'),'workspace');
});

test('prototype-named and other foreign sections cannot crash route selection',()=>{
  for(const current of ['__proto__','constructor','toString','not-a-section']){
    assert.equal(shell.sectionFor('photo-tasks',current),'workspace',current);
    assert.equal(shell.sectionFor('unexpected-route',current),'workspace',current);
  }
});

test('new lower observation panels are accepted only as their exact components',()=>{
  for(const id of ['problems','output','debug','connections']){
    const value=layout();value.panels[id]={id,contentComponent:id};
    assert.equal(shell.validLayout(value,routes),true,id);
    value.panels[id].contentComponent='page';
    assert.equal(shell.validLayout(value,routes),false,id);
  }
});

test('default widths favor the central work area and keep the lower panel compact',()=>{
  for(const [width,height]of [[1224,665],[1444,825],[1864,965]]){
    const size=shell.initialSizes(width,height);
    assert.ok(size.sidebar>=168&&size.sidebar<=600);
    assert.ok(size.assistant>=260&&size.assistant<=900);
    assert.ok(width-size.sidebar-size.assistant>width*.55);
    assert.ok(size.activity>=105&&size.activity<=240);
  }
});
