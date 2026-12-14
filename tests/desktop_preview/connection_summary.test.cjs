'use strict';
const koFixtures = require('./fixtures/ko/connection_summary.test.json');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const status=require(path.join(base,'workbench-status.js'));

test('new profiles have no invented disconnect and all pages share the current observation',()=>{
  assert.equal(status.connectionSummary({}).state,'idle');
  const input={photo:{connection:'ready',last_read_at:'fixture-now'},server:{connected:false},connection:{state:'ready'}};
  const expected=status.connectionSummary(input);
  assert.equal(expected.ready,true);
  for(const route of ['home','settings','connections','photo-tasks','monitor']){
    assert.deepEqual(status.connectionSummary({...input,route}),expected);
    assert.deepEqual(status.collect({...input,route}).connections.summary,expected);
  }
});

test('a current analysis transport failure cannot be masked by an old legacy snapshot',()=>{
  const summary=status.connectionSummary({photo:{connection:'error',connection_reason:'transport_error',connection_observed_at:'2026-11-04T01:02:00Z'},
    server:{connected:true,lastUpdated:'2026-11-04T01:01:00Z'},connection:{state:'ready',origin:'https://fixture.invalid'}});
  assert.equal(summary.state,'off');assert.equal(summary.ready,false);
});

test('closed native transports invalidate stale ready analysis and provider observations',()=>{
  for(const transport of [{closed:true,state:'ready'},{closed:true,state:'offline'},{closed:true,state:'disconnected'}]){
    const summary=status.connectionSummary({photo:{connection:'ready',last_read_at:'fixture-old'},server:{connected:true},connection:transport});
    assert.equal(summary.state,'off');assert.equal(summary.ready,false);
  }
});

test('connection checks and successful native or legacy checks have consistent fallbacks',()=>{
  for(const input of [{photo:{connection:'checking'}},{connection:{state:'loading'}},{server:{connection:'loading'}}])
    assert.equal(status.connectionSummary(input).state,'checking');
  for(const input of [{connection:{state:'ready'}},{server:{connected:true}}])
    assert.equal(status.connectionSummary(input).ready,true);
});

test('connection summary does not expose credentials or mutate source observations',()=>{
  const input={connection:{state:'ready',origin:'https://synthetic-user:synthetic-secret@example.invalid:8443/private?token=secret#part',message:'PRIVATE_SENTINEL'},photo:{request_text:'PRIVATE_SENTINEL'}};
  const before=JSON.stringify(input),summary=status.connectionSummary(input);
  assert.equal(summary.endpoint.origin,'https://example.invalid:8443');
  assert.doesNotMatch(JSON.stringify(summary),/synthetic-user|synthetic-secret|PRIVATE_SENTINEL|private|token|secret/);
  assert.equal(JSON.stringify(input),before);
});

class Element{
  constructor(tag){this.tagName=tag;this.children=[];this.dataset={};this.attributes={};this._text='';}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=[...children];}
  setAttribute(key,value){this.attributes[key]=String(value);}
  set textContent(value){this._text=String(value);this.children=[];}
  get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
  querySelector(selector){return this.children.find(c=>selector==='[data-connection-summary]'?c.dataset.connectionSummary:selector==='.'+c.className)||null;}
}

test('toolbar status preserves its dot across ready, checking and disconnected updates',()=>{
  const document={createElement:tag=>new Element(tag)};
  const context=vm.createContext({document,module:{exports:{}}});
  vm.runInContext(fs.readFileSync(path.join(base,'api-view.js'),'utf8'),context);
  const paint=context.module.exports.paintConnectionLabel,node=new Element('span');
  paint(node,{state:'ready',tone:'ok',label:'Connected'});
  const link=node.children[0],dot=link.children[0];
  assert.equal(dot.className,'status-dot');assert.equal(link.href,'#connections');
  for(const [state,tone,label]of [['checking','warn','Checking connection'],['off','off','<untrusted label>'],['ready','ok','Connected']]){
    paint(node,{state,tone,label});
    assert.equal(node.children[0],link);assert.equal(link.children[0],dot);
    assert.equal(dot.className,state==='off'?'status-dot off':state==='checking'?'status-dot pending':'status-dot');
    assert.equal(link.dataset.state,tone);assert.equal(link.children[1].textContent,label);
    assert.equal(link.children[1].children.length,0);
    assert.equal(node.dataset.connectionState,state);
  }
});

test('the LLM setup does not contradict a connected server or claim that its LLM is ready',()=>{
  const original={status:'offline',title:'Old disconnected status',message:'Old disconnected instruction'};
  const globals={EfantasWorkbenchStatus:globalThis.EfantasWorkbenchStatus,EfantasDesktop:globalThis.EfantasDesktop,EfantasConnections:globalThis.EfantasConnections,EfantasLocale:globalThis.EfantasLocale};
  try{
    globalThis.EfantasWorkbenchStatus=status;
    globalThis.EfantasDesktop={photoTasks:{assistantSnapshot:()=>({state:{connection:'ready'}})}};
    const assistant=require(path.join(base,'assistant.js'));
    const result=assistant.serverSetupPresentation(original);
    assert.equal(result.title,status.connectionSummary().label);
    assert.match(result.message,new RegExp(koFixtures.the_llm_setup_does_not_contradict_a.pattern));assert.doesNotMatch(result.title,/Old/);
    assert.deepEqual(original,{status:'offline',title:'Old disconnected status',message:'Old disconnected instruction'});
  }finally{for(const [name,value]of Object.entries(globals))if(value===undefined)delete globalThis[name];else globalThis[name]=value;}
});

test('home input shortcuts retain the chosen kind without requesting capture or analysis',()=>{
  const workbench=require(path.join(base,'workbench.js'));
  const html=workbench.renderHome({photo:{connection:'ready'},mode:'beginner'});
  for(const kind of ['photo','video','camera','screen'])assert.match(html,new RegExp('data-workbench-input="'+kind+'"[^>]+href="#photo-tasks"'));
  assert.doesNotMatch(html,/data-workbench-input="(?:photo|video|camera|screen)"[^>]*(?:data-photo-action="start|onclick)/);
});

test('connection page offers new analysis before its explicitly collapsed legacy source tools',()=>{
  let receive;
  const context=vm.createContext({MutationObserver:class{observe(){}disconnect(){}},document:{addEventListener(){},dispatchEvent(){}},Event:class{constructor(type){this.type=type;}},
    EfantasPlatform:{ready:{then:fn=>fn()},connectionApi:{stateChanged:{connect:fn=>{receive=fn;}},refresh(){}}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'])vm.runInContext(fs.readFileSync(path.join(base,file),'utf8'),context,{filename:file});
  vm.runInContext(fs.readFileSync(path.join(base,'connections.js'),'utf8'),context);
  receive(JSON.stringify({state:'ready',origin:'https://fixture.invalid',profile:{work_target:'local'}}));
  const html=context.EfantasConnections.render();
  assert.ok(html.indexOf('href="#photo-tasks"')<html.indexOf('legacy-device-source'));
  assert.match(html,/href="#preparation"/);
  assert.match(html,/<details[^>]*data-key="legacy-device-source"[^>]*data-preserve-open>/);
  assert.doesNotMatch(html,/<details[^>]*data-key="legacy-device-source"[^>]*\sopen(?:\s|=|>)/);
});


test('navigation gives device, settings, preparation, results, models, documents and operations distinct glyphs',()=>{
  const view=require(path.join(base,'api-view.js'));
  const routes=['connections','settings','preparation','analysis-results','task-models','task-documents','operations'];
  const icons=routes.map(route=>view.navigationIcon(route));
  assert.equal(new Set(icons).size,routes.length);
  assert.ok(icons.every(value=>value.includes('currentColor')&&value.includes('aria-hidden="true"')));
  assert.equal(view.navigationIcon('unlisted'),null);
});


test('an unsupported legacy status endpoint does not disconnect the ready common analysis API',()=>{
  const summary=status.connectionSummary({photo:{connection:'ready',phase:'interpreting',last_read_at:'fixture-now'},server:{connected:false,connection:'offline',connectionReason:'unsupported_endpoint',connectionObservedAt:'2026-11-04T01:01:00Z'},connection:{state:'offline',closed:false,origin:'https://fixture.invalid'}});
  assert.equal(summary.state,'ready');assert.equal(summary.ready,true);
  assert.equal(status.collect({photo:{connection:'ready',last_read_at:'fixture-now'},connection:{state:'offline',closed:false}}).connections.summary.state,'ready');
});
