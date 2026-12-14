/* Start roadmap: app state -> step mapping, the final 'Start analysis' milestone and how the page is reached. */
'use strict';
const koFixtures=require('./fixtures/ko/start_roadmap.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
const locale=globalThis.EfantasLocale;
locale.setLanguage('en');
const roadmap=require('../../deploy/ops_web/static/desktop/start-roadmap.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
const hub=require('../../deploy/ops_web/static/desktop/feature-hub.js');
const workspace=require('../../deploy/ops_web/static/desktop/workspace.js');
const firstSetup=require('../../deploy/ops_web/static/desktop/first-setup.js');
const shell=require('../../deploy/ops_web/static/desktop/workbench-shell.js');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const read=name=>fs.readFileSync(path.join(desktop,name),'utf8');

const order=['connect','model','llm','input','request','interpretation','plan'];
const states=m=>Object.fromEntries(m.steps.map(row=>[row.id,row.state]));
const byId=(m,id)=>m.steps.find(row=>row.id===id);
const connected={connection:'ready',supported:true,write_allowed:true,can_write:true};
function prep(over={},items=null){
  return {status:'ready',next:null,items:items||[
    {id:'runtime',title:'Analysis environment',required:true,state:'ready'},
    {id:'detector',title:'Base detector',required:true,state:'ready'},
    {id:'attribute_matcher',title:'Attribute model',required:false,state:'missing'},
    {id:'open_detector',title:'Open-vocabulary detector',required:false,state:'ready'},
    {id:'llm',title:'LLM for interpreting requests',required:false,state:'ready'}],...over};
}
const plan={plan_id:'plan-1',plan_revision:2,task_id:'task-1',readiness:{state:'ready'}};
function photo(stage,state={},draft={}){return {state:{...connected,...state},current_stage:stage,draft};}
const finished=(state={})=>photo('execute',{input:{input_id:'in-1'},task:{task_id:'task-1'},task_confirmed:true,plan,plan_confirmed:true,...state});
const withLanguage=(code,fn)=>{const before=locale.language();locale.setLanguage(code);try{return fn();}finally{locale.setLanguage(before);}};

test('with nothing connected every step is still needed, in the order users follow, and the start milestone stays locked',()=>{
  const m=roadmap.model({});
  assert.deepEqual(m.steps.map(row=>row.id),order);
  assert.deepEqual(roadmap.steps,order);
  assert.deepEqual(states(m),{connect:'todo',model:'unknown',llm:'unknown',input:'todo',request:'todo',interpretation:'todo',plan:'todo'});
  assert.ok(m.steps.every(row=>row.required===true));
  assert.equal(m.left,7);assert.equal(m.ready,false);assert.equal(m.next,'connect');assert.equal(m.final.state,'locked');
  assert.deepEqual(m.steps.filter(row=>row.current).map(row=>row.id),['connect']);
  assert.equal(byId(m,'model').detail,'after_connect');assert.equal(byId(m,'llm').detail,'after_connect');
});

test('the server step follows the analysis connection: checking, unsupported, analysis requests off, connected',()=>{
  const connect=state=>byId(roadmap.model({photo:{state}}),'connect');
  assert.equal(connect({connection:'checking'}).state,'checking');
  assert.equal(connect({connection:'ready'}).state,'checking',"capabilities not read yet");
  assert.deepEqual([connect({connection:'ready',supported:false}).state,connect({connection:'ready',supported:false}).detail],['todo','unsupported']);
  assert.deepEqual([connect({...connected,write_allowed:false}).state,connect({...connected,write_allowed:false}).detail],['todo','permission']);
  assert.equal(connect(connected).state,'done');
  assert.deepEqual([connect({connection:'error'}).state,connect({connection:'unavailable'}).detail],['todo','connect']);
  // The bare analysis state works as well as the assistantSnapshot() wrapper.
  assert.equal(byId(roadmap.model({photo:connected}),'connect').state,'done');
});

test('the analysis model step reads the required preparation items and names the missing ones; optional models stay optional',()=>{
  const items=prep().items.map(row=>row.id==='detector'?{...row,state:'missing'}:row);
  const m=roadmap.model({photo:photo('input'),preparation:prep({next:'detector'},items)}),model=byId(m,'model');
  assert.equal(model.state,'todo');assert.equal(model.detail,'missing');assert.deepEqual(model.values,{items:'Base detector'});
  assert.deepEqual(model.optionalModels,{ready:1,total:2},'the llm item is its own step, not an optional model');
  assert.equal(m.next,'model');
  assert.equal(byId(roadmap.model({photo:photo('input'),preparation:prep()}),'model').state,'done');
  assert.equal(byId(roadmap.model({photo:photo('input'),preparation:{status:'loading'}}),'model').state,'checking');
  assert.deepEqual([byId(roadmap.model({photo:photo('input'),preparation:{status:'unsupported'}}),'model').state,byId(roadmap.model({photo:photo('input'),preparation:{status:'unsupported'}}),'model').detail],['unknown','unreadable']);
  // A plan the server marked ready already had its required models.
  assert.equal(byId(roadmap.model({photo:finished(),preparation:{status:'unsupported'}}),'model').state,'done');
  assert.equal(byId(roadmap.model({photo:photo('input'),preparation:prep({},[{id:'ocr',required:false,state:'ready'}])}),'model').state,'unknown');
  const html=roadmap.render({photo:photo('input'),preparation:prep()});
  assert.match(html,/<span class="roadmap-chip" data-state="optional">Optional<\/span>Optional models: 1 of 2 ready/);
});

test('the LLM step uses the preparation list first, then the interpretation paths the server declares',()=>{
  const llm=(state,preparation={})=>byId(roadmap.model({photo:photo('input',state),preparation}),'llm');
  assert.equal(llm({},prep()).state,'done');
  const missing=prep({},prep().items.map(row=>row.id==='llm'?{...row,state:'missing'}:row));
  assert.deepEqual([llm({},missing).state,llm({},missing).detail],['todo','llm']);
  const noItem=prep({},prep().items.filter(row=>row.id!=='llm'));
  assert.equal(llm({capabilities:{interpretation:{profiles:['auto','local','external'],available:{external:false,local:true}}}},noItem).state,'done');
  assert.equal(llm({capabilities:{interpretation:{profiles:['auto','local','external'],available:{external:false,local:false}}}},noItem).state,'todo');
  assert.equal(llm({capabilities:{interpretation:{profiles:['auto'],available:{auto:true},sample:true}}},noItem).state,'done');
  assert.equal(llm({capabilities:{}},noItem).state,'done','an older server without declared profiles uses its default interpretation');
  assert.equal(llm({capabilities:{interpretation:'broken'}},noItem).state,'todo');
  assert.equal(llm({},{status:'loading'}).state,'checking');
  assert.deepEqual([llm({},{}).state,llm({},{}).detail],['unknown','unreadable']);
  assert.equal(byId(roadmap.model({photo:{state:{connection:'checking'}}}),'llm').state,'checking');
});

test('a request that is already interpreted does not wait for an LLM, so the form path still reaches the milestone',()=>{
  const missing=prep({},prep().items.map(row=>row.id==='llm'?{...row,state:'missing'}:row));
  const m=roadmap.model({photo:finished(),preparation:missing});
  assert.deepEqual([byId(m,'llm').state,byId(m,'llm').detail],['skipped','llm_skipped']);
  assert.equal(m.left,0);assert.equal(m.ready,true);assert.equal(m.final.state,'ready');
  assert.match(roadmap.render({photo:finished(),preparation:missing}),/data-roadmap-step="llm" data-state="skipped"/);
});

test('the analysis steps follow the analysis panel’s own current stage',()=>{
  const rows=stage=>{const s=states(roadmap.model({photo:photo(stage,stage==='execute'?{input:{input_id:'in-1'},task:{task_id:'task-1'},task_confirmed:true,plan,plan_confirmed:true}:{}),preparation:prep()}));return [s.input,s.request,s.interpretation,s.plan];};
  assert.deepEqual(rows('input'),['todo','todo','todo','todo']);
  assert.deepEqual(rows('request'),['done','todo','todo','todo']);
  assert.deepEqual(rows('confirm'),['done','done','todo','todo']);
  assert.deepEqual(rows('plan'),['done','done','done','todo']);
  assert.deepEqual(rows('execute'),['done','done','done','done']);
  // Without a stage (another caller), the same order is read from the state.
  const bare=state=>{const s=states(roadmap.model({photo:{...connected,...state},preparation:prep()}));return [s.input,s.request,s.interpretation,s.plan];};
  assert.deepEqual(bare({}),['todo','todo','todo','todo']);
  assert.deepEqual(bare({input:{input_id:'in-1'}}),['done','todo','todo','todo']);
  assert.deepEqual(bare({input:{input_id:'in-1'},task:{task_id:'task-1'}}),['done','done','todo','todo']);
  assert.deepEqual(bare({input:{input_id:'in-1'},task:{task_id:'task-1'},task_confirmed:true}),['done','done','done','todo']);
  assert.deepEqual(bare({input:{input_id:'in-1'},task:{task_id:'task-1'},task_confirmed:true,plan,plan_confirmed:false}),['done','done','done','todo']);
  assert.deepEqual(bare({input:{input_id:'in-1'},task:{task_id:'task-1'},task_confirmed:true,plan,plan_confirmed:true}),['done','done','done','done']);
});

test('request and plan details say what is missing: a question, a changed request, models to prepare, an unsupported plan',()=>{
  const detail=(stage,state={},draft={})=>roadmap.model({photo:photo(stage,state,draft),preparation:prep()}).steps;
  assert.equal(detail('request',{input:{input_id:'in-1'},clarification:{id:'q'}}).find(row=>row.id==='request').detail,'clarification');
  assert.equal(detail('request',{input:{input_id:'in-1'}},{changed:true}).find(row=>row.id==='request').detail,'changed');
  assert.equal(detail('request',{input:{input_id:'in-1'}}).find(row=>row.id==='request').detail,'request');
  const setup={...plan,readiness:{state:'needs_setup',reasons:[{code:'model_missing'}]}};
  const m=roadmap.model({photo:finished({plan:setup}),preparation:prep()});
  assert.deepEqual([byId(m,'plan').state,byId(m,'plan').detail],['todo','plan_setup']);
  assert.equal(m.final.state,'locked');assert.equal(m.next,'plan');
  assert.equal(byId(roadmap.model({photo:finished({plan:{...plan,readiness:{state:'unsupported'}}}),preparation:prep()}),'plan').detail,'plan_unsupported');
  assert.equal(detail('plan',{plan:setup}).find(row=>row.id==='plan').detail,'plan_setup');
  assert.equal(detail('plan',{plan}).find(row=>row.id==='plan').detail,'plan');
});

test('the final milestone opens only when every required step is done and then links to the analysis start',()=>{
  const m=roadmap.model({photo:finished(),preparation:prep()});
  assert.deepEqual(states(m),Object.fromEntries(order.map(id=>[id,'done'])));
  assert.equal(m.ready,true);assert.equal(m.left,0);assert.equal(m.next,null);assert.equal(m.final.state,'ready');
  assert.ok(m.steps.every(row=>!row.current));
  const html=roadmap.render({photo:finished(),preparation:prep()});
  assert.match(html,/<li class="roadmap-step roadmap-final" data-key="roadmap-final" data-roadmap-step="start" data-state="ready" aria-current="step">/);
  assert.match(html,/<h2>Ready to use<\/h2><p>All required steps are done\.<\/p>/);
  assert.match(html,/<h3><span>Start analysis<\/span><\/h3><p class="roadmap-final-text">You can start the analysis now\.<\/p>/);
  assert.match(html,/<a href="#photo-tasks" data-feature-open="photo-execute" class="button primary">Go to analysis start<\/a>/);
  // Steps left: the milestone stays closed and offers the next step instead of the start.
  const locked=roadmap.render({photo:photo('confirm',{input:{input_id:'in-1'},task:{task_id:'task-1'},task_confirmed:false,plan,plan_confirmed:true}),preparation:prep()});
  assert.match(locked,/data-roadmap-step="start" data-state="locked">/);
  assert.match(locked,/<h2>Setup needed \(2 steps left\)<\/h2><p>Next: Check the interpretation<\/p>/);
  assert.doesNotMatch(locked,/data-feature-open="photo-execute"/);
  assert.match(locked,/<a href="#photo-tasks" data-feature-open="photo-confirm" class="button secondary-button">Open the next step<\/a>/);
  const one=roadmap.model({photo:finished({plan:{...plan,readiness:{state:'needs_setup'}}}),preparation:prep()});
  assert.equal(one.left,1);assert.match(roadmap.render({photo:finished({plan:{...plan,readiness:{state:'needs_setup'}}}),preparation:prep()}),/Setup needed \(1 step left\)/);
});

test('a running or finished analysis changes the milestone instead of offering another start',()=>{
  const run=(state,extra={})=>({run_id:'run-1',task_id:'task-1',plan_id:'plan-1',plan_revision:2,state,...extra});
  const final=state=>roadmap.model({photo:finished({run:state}),preparation:prep()}).final.state;
  for(const state of ['queued','preparing','running','cancelling'])assert.equal(final(run(state)),'running',state);
  assert.equal(final(run('succeeded')),'finished');
  assert.equal(final(run('succeeded',{plan_revision:3})),'ready','a run of an older plan revision does not finish this plan');
  for(const state of ['failed','cancelled','interrupted'])assert.equal(final(run(state)),'ready',state);
  const running=roadmap.render({photo:finished({run:run('running')}),preparation:prep()});
  assert.match(running,/data-state="running">/);assert.match(running,/data-feature-open="photo-run" class="button secondary-button">View progress</);
  assert.doesNotMatch(running,/data-feature-open="photo-execute"/);
  const done=roadmap.render({photo:finished({run:run('succeeded')}),preparation:prep()});
  assert.match(done,/<a href="#analysis-results" data-feature-open="photo-results" class="button primary">View results<\/a><a href="#photo-tasks" data-feature-open="photo-execute" class="button secondary-button">Go to analysis start<\/a>/);
  // A live run outranks an unread step: the analysis has started.
  assert.equal(roadmap.model({photo:finished({run:run('running')}),preparation:{status:'error'}}).final.state,'running');
});

test('every step links to the screen where it is done through Feature library destinations that exist',()=>{
  const html=roadmap.render({photo:photo('input'),preparation:prep()});
  const expected={connect:'connections',model:'preparation',llm:'settings',input:'photo-tasks',request:'photo-tasks',interpretation:'photo-tasks',plan:'photo-tasks'};
  for(const [id,route] of Object.entries(expected)){
    const [feature,href]=roadmap.targets[id];
    assert.equal(href,route,id);
    const item=hub.resolve(feature);assert.ok(item,feature);assert.equal(item.route,route,feature);
    assert.match(html,new RegExp('<li class="roadmap-step" data-key="roadmap-step-'+id+'"[^>]*>.*?<a href="#'+route+'" data-feature-open="'+feature+'" class="[^"]*roadmap-open" aria-label="Open the screen for [^"]+">Open</a></li>'),id);
  }
  for(const id of ['start','progress','results']){const [feature,href]=roadmap.targets[id];assert.equal(hub.resolve(feature)?.route,href,id);}
  assert.equal(hub.resolve('photo-execute').section,'run');
  // The current step's link stands out; done steps keep a quiet link.
  assert.match(html,/data-roadmap-step="input" data-state="todo" aria-current="step">.*?class="button primary roadmap-open"/);
  assert.match(html,/data-roadmap-step="connect" data-state="done">.*?class="button secondary-button roadmap-quiet roadmap-open"/);
});

test('the page only shows state: no command controls, server text escaped, the refresh reuses the preparation list',()=>{
  const items=prep().items.map(row=>row.id==='detector'?{...row,state:'missing',title:'<img src=x onerror=alert(1)>'}:row);
  const html=roadmap.render({photo:photo('input'),preparation:prep({},items)});
  assert.match(html,/Still needed: &lt;img src=x onerror=alert\(1\)&gt;/);assert.doesNotMatch(html,/<img/);
  assert.doesNotMatch(html,/data-photo-action|data-guide-step|data-llm-setup|data-local-llm/);
  assert.equal((html.match(/data-first-setup="([a-z]+)"/g)||[]).join(),'data-first-setup="refresh"');
  assert.match(roadmap.render({photo:photo('input'),preparation:{status:'loading'}}),/data-first-setup="refresh" disabled>/);
  assert.doesNotMatch(roadmap.render({}),/data-first-setup/,'nothing to refresh before a server is connected');
});

test('Korean labels are short and the overall state counts the steps left',()=>{
  withLanguage('ko',()=>{
    const k=koFixtures.korean_labels;
    const html=roadmap.render({});
    for(const label of Object.values(k.steps))assert.ok(html.includes('<h3><span>'+label+'</span>'),label);
    assert.ok(html.includes('<h2>'+k.left_seven+'</h2><p>'+k.next+'</p>'));
    assert.ok(html.includes('<h3><span>'+k.final_title+'</span></h3>'));
    const ready=roadmap.render({photo:finished(),preparation:prep()});
    assert.ok(ready.includes('<h2>'+k.ready+'</h2>'));assert.ok(ready.includes(k.final_ready));assert.ok(ready.includes('>'+k.final_button+'</a>'));
    assert.ok(roadmap.render({photo:finished({plan:{...plan,readiness:{state:'needs_setup'}}}),preparation:prep()}).includes(k.left_one));
    const items=prep().items.map(row=>row.id==='detector'?{...row,state:'missing',title:k.detector_title}:row);
    const missing=roadmap.render({photo:photo('input'),preparation:prep({},items)});
    assert.ok(missing.includes(k.missing));assert.ok(missing.includes('data-state="optional">'+k.optional+'</span>'));
    assert.equal(workspace.label('roadmap'),k.route);
  });
});

test('the home screen shows a one-line roadmap state that opens the roadmap',()=>{
  const line=roadmap.summary({photo:photo('input'),preparation:prep()});
  assert.match(line,/^<section class="panel roadmap-summary" data-key="roadmap-summary" data-ready="false">/);
  assert.match(line,/<strong>Setup needed \(4 steps left\)<\/strong><span>Next: Choose an input<\/span>/);
  assert.equal((line.match(/<li /g)||[]).length,8);assert.match(line,/<li class="roadmap-dot-final" data-state="locked"><\/li>/);
  assert.match(line,/<a class="button secondary-button" href="#roadmap">View roadmap<\/a>/);
  assert.match(roadmap.summary({photo:finished(),preparation:prep()}),/data-ready="true">.*<strong>Ready to use<\/strong><\/div>/);
  const home=workbench.renderHome({mode:'general',photo:photo('input'),preparation:prep()});
  assert.ok(home.indexOf('data-key="roadmap-summary"')>home.indexOf('data-key="workbench-next"'));
});

test('the roadmap is reachable from the navigation, the Work menu and the preparation screen',()=>{
  assert.ok(workspace.routeIds.includes('roadmap'));
  const prefs={get:(key,fallback)=>fallback,set(){}},store=workspace.createStore(prefs);
  for(const mode of ['beginner','general','developer','researcher']){
    store.select(mode);const rows=workspace.menu(store.snapshot(),workspace.routeIds,'home');
    assert.equal(rows.find(row=>row.id==='roadmap').visible,true,mode);
    assert.equal(rows.findIndex(row=>row.id==='roadmap'),rows.findIndex(row=>row.id==='home')+1,mode);
  }
  assert.deepEqual(shell.sections.workspace.slice(0,2),['home','roadmap']);assert.equal(shell.sectionFor('roadmap'),'workspace');
  const html=read('index.html');
  assert.match(html,/<a href="#home" data-route="home">.*<\/a>\n\s*<a href="#roadmap" data-route="roadmap"><span data-icon="check"><\/span><span><span data-i18n="route.roadmap.title">Start roadmap<\/span><\/span><\/a>/);
  assert.ok(html.indexOf('src="start-roadmap.js"')>0&&html.indexOf('src="start-roadmap.js"')<html.indexOf('src="workbench.js"'));
  assert.match(html,/<link rel="stylesheet" href="start-roadmap.css">/);
  assert.match(read('workbench-shell.js'),/routeItem\('home','home',[^)]*\)\),routeItem\('roadmap','roadmap',sourceCopy\("route\.roadmap\.title","Start roadmap"\)\)/);
  assert.equal(locale.t('menu.roadmap'),'Start roadmap');
  // Both app views draw the page from the same state sources and redraw it when they change.
  for(const [file,ref] of [['api-view.js','root'],['desktop.js','window']]){
    const source=read(file);
    assert.ok(source.includes("'roadmap' ? "+ref+".EfantasStartRoadmap.render({photo:photoTasks.assistantSnapshot(),preparation:firstSetup.snapshot()})"),file);
    assert.ok(source.includes("['home','roadmap',"),file);
  }
  const setup=firstSetup.render({status:'ready',items:[{id:'detector',title:'Detector',required:true,state:'ready'}]});
  assert.match(setup,/<div class="first-setup-finish"><a class="button primary" href="#photo-tasks">[^<]+<\/a> <a class="button secondary-button" href="#roadmap">View the start roadmap<\/a>/);
});
