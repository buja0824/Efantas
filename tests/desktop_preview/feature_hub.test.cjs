
const koFixtures = require('./fixtures/ko/feature_hub.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const hub=require('../../deploy/ops_web/static/desktop/feature-hub.js');
const workbench=require('../../deploy/ops_web/static/desktop/workbench.js');
const photoModule=require('../../deploy/ops_web/static/desktop/photo-tasks.js');

function node(attributes={}) {
  return {attributes:{...attributes},hidden:false,tagName:'SECTION',parentElement:null,focused:0,scrolled:0,
    getAttribute(name){return this.attributes[name]??null;},hasAttribute(name){return Object.hasOwn(this.attributes,name);},
    setAttribute(name,value){this.attributes[name]=value;},closest(){return this;},matches(selector){return selector==='[data-feature-query]'&&Object.hasOwn(this.attributes,'data-feature-query');},
    scrollIntoView(){this.scrolled++;},focus(){this.focused++;},click(){throw Error('Navigation may not synthesize a click');}};
}
function fixture() {
  const listeners=new Map(),targets=new Map(),notices=[],main=node(),location={hash:'#features'};
  main.querySelector=selector=>targets.get(selector)||null;
  const document={querySelector:selector=>selector==='#main'?main:null,addEventListener(name,fn){const set=listeners.get(name)||new Set();set.add(fn);listeners.set(name,set);},removeEventListener(name,fn){listeners.get(name)?.delete(fn);}};
  const env={EfantasLocale:globalThis.EfantasLocale,document,location,EfantasWorkbench:workbench,EfantasPhotoTasks:photoModule,EfantasActionNotice:{show:value=>notices.push(value)},assistantApi:{openSettings(){throw Error('No automatic native settings');}},fetch(){throw Error('No browser requests');}};
  const value=hub.create(env);let changes=0;value.bind(()=>{changes++;});
  const dispatch=(name,target,extras={})=>{const event={target,prevented:false,preventDefault(){this.prevented=true;},...extras};for(const listener of [...(listeners.get(name)||[])])listener(event);return event;};
  const click=id=>dispatch('click',node({'data-feature-open':id}));
  const search=text=>{const input=node({'data-feature-query':''});input.value=text;dispatch('input',input);};
  return {value,env,targets,notices,main,location,listeners,dispatch,click,search,changes:()=>changes};
}

test('the existing workbench catalog is the single page source for all four roles',()=>{
  const value=hub.create({EfantasWorkbench:workbench,EfantasLocale:globalThis.EfantasLocale});
  assert.deepEqual(value.catalog().map(row=>row.route),workbench.catalog().map(row=>row.route));
  for(const mode of ['beginner','general','developer','researcher']) {
    assert.equal(value.search('',mode).length,22);
    assert.equal((value.render(mode).match(/data-feature-card=/g)||[]).length,22);
  }
  const general=value.search('','general'),researcher=value.search('','researcher');
  assert.ok(general.findIndex(row=>row.route==='experiments')>general.findIndex(row=>row.route==='photo-tasks'));
  assert.equal(researcher.findIndex(row=>row.route==='experiments'),workbench.catalog().findIndex(row=>row.route==='experiments'));
});

test('six purpose categories preserve every function and engine distinction',()=>{
  const value=hub.create({EfantasWorkbench:workbench,EfantasLocale:globalThis.EfantasLocale}),categories=hub.categories.map(row=>row.id);
  assert.deepEqual(categories,['connections','analysis','activity','models','tools','device']);
  assert.equal(categories.reduce((sum,category)=>sum+value.search('','beginner',category).length,0),22);
  assert.equal(value.catalog().find(row=>row.route==='analysis-results').engine,'analysis');
  assert.equal(value.catalog().find(row=>row.route==='results').engine,'device');
  assert.equal(value.catalog().find(row=>row.route==='models').category,'device');
  assert.equal(value.catalog().find(row=>row.route==='task-models').category,'models');
  assert.match(value.render(),new RegExp(koFixtures.six_purpose_categories_preserve_every_function_and.pattern));
});

test('search reaches concrete nested camera, model, LLM and server-tool features',()=>{
  const value=hub.create({EfantasWorkbench:workbench,EfantasLocale:globalThis.EfantasLocale});
  for(const [query,id] of [[koFixtures.search_reaches_concrete_nested_camera_model_llm.text,'app-capture'],[koFixtures.search_reaches_concrete_nested_camera_model_llm.text_2,'app-capture'],['OCR','photo-form'],[koFixtures.search_reaches_concrete_nested_camera_model_llm.text_3,'local-llm-install'],['MCP','llm-setup'],[koFixtures.search_reaches_concrete_nested_camera_model_llm.text_4,'server-tool-review'],[koFixtures.search_reaches_concrete_nested_camera_model_llm.text_5,'server-llm-cost'],[koFixtures.search_reaches_concrete_nested_camera_model_llm.text_6,'sllm-policy'],['Roboflow','task-model-library']]) {
    assert.ok(value.search(query).some(row=>row.matchingSections.some(section=>section.id===id)),query+' should reach '+id);
  }
  assert.equal(value.search(koFixtures.search_reaches_concrete_nested_camera_model_llm.search_text).length,0);
  assert.ok(value.search('ＧＧＵＦ').some(row=>row.route==='settings'));
});

test('search and purpose filtering retain keyboard links without execution controls',()=>{
  const f=fixture();f.search(koFixtures.search_and_purpose_filtering_retain_keyboard_links.search_text);
  assert.match(f.value.render(),/data-feature-open="server-tool-review"/);
  assert.doesNotMatch(f.value.render(),/data-server-tool=|data-photo-action=|data-sllm-action=|data-llm-setup=|fetch\(|onclick=/);
  assert.match(f.value.render(),/href="#tools"/);
  f.dispatch('click',node({'data-feature-category':'connections'}));assert.equal((f.value.render().match(/data-feature-card=/g)||[]).length,0);
  f.search('');assert.equal((f.value.render().match(/data-feature-card=/g)||[]).length,2);
  f.dispatch('click',node({'data-feature-category':'all'}));assert.equal((f.value.render().match(/data-feature-card=/g)||[]).length,22);
  assert.match(f.value.render(),/type="search"/);assert.match(f.value.render(),/aria-describedby="feature-hub-count"/);
});

test('IME composition updates query once it ends and unknown categories are ignored',()=>{
  const f=fixture(),input=node({'data-feature-query':''});input.value=koFixtures.ime_composition_updates_query_once_it_ends.value;
  f.dispatch('input',input,{isComposing:true});assert.equal(f.changes(),0);
  f.dispatch('compositionend',input);assert.equal(f.changes(),1);
  f.dispatch('click',node({'data-feature-category':'javascript:evil'}));assert.equal(f.changes(),1);
  assert.ok((f.value.render().match(/data-feature-card=/g)||[]).length>0);
});

test('caller text cannot inject a route, selector, HTML, or an execution request',()=>{
  const f=fixture();f.search('"><img src=x onerror=1>');
  assert.match(f.value.render(),/&quot;&gt;&lt;img/);assert.doesNotMatch(f.value.render(),/<img|onclick=|javascript:/);
  for(const id of ['#photo-input','page-https://example.com','photo-input;start-run','page-photo-tasks" onclick="evil','__proto__']) {
    assert.equal(f.value.resolve(id),null);assert.equal(f.click(id).prevented,true);assert.equal(f.location.hash,'#features');
  }
  const copy=f.value.resolve('photo-input');copy.target='[data-photo-action="start-run"]';
  assert.equal(f.value.resolve('photo-input').target,'[data-photo-section="input"]');
});

test('page and nested-feature clicks only navigate and focus existing content',()=>{
  const f=fixture(),detail=node(),parent=node();parent.tagName='DETAILS';parent.parentElement=f.main;detail.parentElement=parent;
  f.targets.set('#task-references',detail);f.click('reference-example');assert.equal(f.location.hash,'#references');
  assert.equal(f.value.afterRender('photo-tasks'),false);
  assert.equal(f.value.afterRender('references'),true);assert.equal(parent.open,true);assert.equal(detail.focused,1);assert.equal(detail.scrolled,1);
  assert.equal(f.value.afterRender('references'),false);assert.equal(detail.focused,1);assert.equal(f.notices.length,0);
});

test('photo navigation obeys the existing prerequisite guard before revealing stages',()=>{
  const f=fixture(),calls=[];f.targets.set('[data-photo-section="request"]',node());
  const controller={snapshot:()=>({state:{},draft:{}}),revealSection:name=>calls.push(name),action:()=>{throw Error('No execution');}};
  f.click('photo-request');assert.equal(f.value.afterRender('photo-tasks',controller),false);
  assert.deepEqual(calls,[]);assert.match(f.notices[0].message,new RegExp(koFixtures.photo_navigation_obeys_the_existing_prerequisite_guard.pattern));
  f.notices[0].onAction();f.targets.set('[data-photo-section="input"]',node());
  assert.equal(f.value.afterRender('photo-tasks',controller),true);assert.deepEqual(calls,['input']);
});

test('deeper photo disclosure first uses guarded controller state and never approves a plan',()=>{
  const f=fixture(),calls=[],detail=node(),parent=node();parent.tagName='DETAILS';detail.tagName='DETAILS';detail.parentElement=parent;parent.parentElement=f.main;
  f.targets.set('[data-photo-disclosure="request-form"]',detail);
  const controller={snapshot:()=>({state:{input:{input_id:'input'}},draft:{}}),revealSection:name=>calls.push(name),action:()=>{throw Error('No submit action');}};
  f.click('photo-form');assert.equal(f.value.afterRender('photo-tasks',controller),true);
  assert.deepEqual(calls,['request']);assert.equal(parent.open,true);assert.equal(detail.open,true);
  assert.equal(f.value.afterRender('photo-tasks',controller),false);assert.deepEqual(calls,['request']);
});

test('capture shortcut chooses only live presentation and does not choose, start, or stop devices',()=>{
  const f=fixture(),calls=[],content=node();f.targets.set('[data-photo-section="input"]',content);
  const controller={snapshot:()=>({state:{capabilities:{sessions:true},can_write:false},draft:{inputMode:'file'}}),revealSection:name=>calls.push(['reveal',name]),action:(name,value)=>{assert.equal(name,'input-mode');assert.equal(value,'live');calls.push([name,value]);}};
  f.click('app-capture');assert.equal(f.value.afterRender('photo-tasks',controller),true);
  assert.deepEqual(calls,[['input-mode','live'],['reveal','input']]);
  assert.equal(f.value.afterRender('photo-tasks',controller),false);assert.equal(calls.length,2);
});

test('capture unsupported by the connected server explains the missing requirement without changing input mode',()=>{
  const f=fixture(),calls=[];
  const controller={snapshot:()=>({state:{capabilities:{sessions:false}},draft:{inputMode:'file'}}),revealSection:name=>calls.push(name),action:()=>{throw Error('No capture side effects');}};
  f.click('app-capture');assert.equal(f.value.afterRender('photo-tasks',controller),false);
  assert.deepEqual(calls,[]);assert.match(f.notices[0].message,new RegExp(koFixtures.capture_unsupported_by_the_connected_server_explains.pattern));
  f.notices[0].onAction();assert.equal(f.location.hash,'#connections');
});

test('missing conditional sections show a specific temporary notice and manual fallback',()=>{
  const f=fixture();f.click('device-plan');assert.equal(f.location.hash,'#progress');
  assert.equal(f.value.afterRender('progress'),false);assert.match(f.notices[0].message,new RegExp(koFixtures.missing_conditional_sections_show_a_specific_temporary.pattern));
  assert.equal(f.changes(),0);f.notices[0].onAction();assert.equal(f.changes(),1);
  f.targets.set('[data-key="prompt-launcher"]',node());assert.equal(f.value.afterRender('progress'),true);
});

test('API and MCP shortcut reveals the existing connection guide and never clicks native controls',()=>{
  const f=fixture(),guide=node();f.targets.set('[data-key="llm-setup-card"]',guide);
  f.click('llm-setup');assert.equal(f.location.hash,'#settings');assert.equal(f.value.afterRender('settings'),true);assert.equal(guide.focused,1);
  assert.equal(f.value.resolve('local-llm-install').target,'#local-llm');assert.notEqual(f.value.resolve('llm-setup').target,f.value.resolve('local-llm-install').target);
});

test('context navigation is brief, labels mixed engines, and never invents shared execution state',()=>{
  const value=hub.create({EfantasWorkbench:workbench,EfantasLocale:globalThis.EfantasLocale}),html=value.context('analysis-results');
  assert.equal((html.match(/data-feature-open=/g)||[]).length,4);assert.match(html,new RegExp(koFixtures.context_navigation_is_brief_labels_mixed_engines.pattern));assert.match(html,/href="#features"/);
  assert.doesNotMatch(html,/data-photo-action|data-server-tool|data-extension-action|data-llm-setup/);
  assert.equal(value.context('features'),'');assert.equal(value.context('invalid'),'');
  for(const row of value.catalog())assert.ok(value.context(row.route).includes(koFixtures.context_navigation_is_brief_labels_mixed_engines.includes_text));
});

test('controller redraws cannot repeat a pending stage change or move focus again',()=>{
  const f=fixture(),calls=[],content=node();f.targets.set('[data-photo-section="request"]',content);
  const controller={snapshot:()=>({state:{input:{input_id:'selected'}},draft:{}}),revealSection(name){calls.push(name);assert.equal(f.value.afterRender('photo-tasks',controller),false);}};
  f.click('photo-request');assert.equal(f.value.afterRender('photo-tasks',controller),true);
  assert.deepEqual(calls,['request']);assert.equal(content.focused,1);
});

test('final focus follows the shell route restoration once and ignores later polls',()=>{
  const f=fixture(),frames=[],content=node();f.targets.set('#task-references',content);
  f.env.requestAnimationFrame=fn=>{frames.push(fn);return frames.length;};
  f.click('reference-example');assert.equal(f.value.afterRender('references'),true);assert.equal(content.focused,0);
  f.main.focus();frames[0]();assert.equal(content.focused,1);
  assert.equal(f.value.afterRender('references'),false);assert.equal(frames.length,1);
});

test('feature focus waits for a newly mounted Dockview panel to become visible',()=>{
  const f=fixture(),frames=[],content=node();f.targets.set('#app-language',content);
  let visible=false;
  f.env.getComputedStyle=()=>({visibility:visible?'visible':'hidden'});
  f.env.requestAnimationFrame=fn=>{frames.push(fn);return frames.length;};
  f.click('language');assert.equal(f.value.afterRender('settings'),true);
  frames[0]();assert.equal(content.focused,0);assert.equal(frames.length,2);
  visible=true;frames[1]();assert.equal(content.focused,1);
  assert.equal(f.value.afterRender('settings'),false);assert.equal(frames.length,2);
});

test('a deferred feature focus never steals focus from another user-selected form control',()=>{
  const f=fixture(),frames=[],content=node(),other=node();f.targets.set('#app-language',content);
  f.main.contains=value=>value===other;
  f.env.requestAnimationFrame=fn=>{frames.push(fn);return frames.length;};
  f.click('language');f.value.afterRender('settings');f.env.document.activeElement=other;
  frames[0]();assert.equal(content.focused,0);
});

test('queued focus never pulls the user back after another route or feature was chosen',()=>{
  const f=fixture(),frames=[],content=node();f.targets.set('#task-references',content);
  f.env.requestAnimationFrame=fn=>{frames.push(fn);return frames.length;};
  f.click('reference-example');f.value.afterRender('references');f.location.hash='#settings';frames[0]();assert.equal(content.focused,0);
  f.click('reference-example');f.value.afterRender('references');f.click('page-settings');frames[1]();assert.equal(content.focused,0);
});

test('destroy removes delegated handlers and cancels late navigation work',()=>{
  const f=fixture();f.value.bind(()=>{});assert.equal(f.listeners.get('click').size,1);
  f.click('photo-input');f.value.destroy();assert.equal(f.value.afterRender('photo-tasks'),false);
  for(const set of f.listeners.values())assert.equal(set.size,0);
  f.dispatch('click',node({'data-feature-open':'page-settings'}));assert.equal(f.location.hash,'#photo-tasks');
});
