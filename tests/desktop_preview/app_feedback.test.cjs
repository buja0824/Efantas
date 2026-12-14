'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const fixture=require('./fixtures/ko/app_feedback.test.json');
const base=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(language,photo={}) {
 let receive;
 const root=vm.createContext({console,Date,Intl,Event:class{},MutationObserver:class{observe(){}disconnect(){}},
  document:{addEventListener(){},removeEventListener(){},dispatchEvent(){},querySelector(){return null},querySelectorAll(){return []},getElementById(){return null}},
  EfantasDesktop:{photoTasks:{assistantSnapshot:()=>({state:photo})},provider:{snapshot:()=>({connected:true})},mode:'api'},
  EfantasPlatform:{ready:{then:fn=>fn()},connectionApi:{stateChanged:{connect:fn=>{receive=fn}},refresh(){}}}});
 const modules={};
 for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workbench-status.js','workbench.js','photo-tasks.js','assistant.js','connections.js']) {
  root.module={exports:{}};vm.runInContext(fs.readFileSync(path.join(base,file),'utf8'),root,{filename:file});modules[file]=root.module.exports;
 }
 root.EfantasLocale.setLanguage(language);receive(JSON.stringify({state:'ready',origin:'http://127.0.0.1:19876'}));
 return {root,photo:modules['photo-tasks.js'],workbench:modules['workbench.js'],assistant:modules['assistant.js']};
}
const ready=extra=>({connection:'ready',supported:true,can_write:false,busy:false,...extra});
const esc=s=>s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
test('stop-only permissions agree across Home, device heading and analysis without enabling requests',()=>{
 for(const language of ['ko','en']){
  const state=ready({write_allowed:false,any_write_allowed:true}),h=harness(language,state),tr=h.root.EfantasLocale.t;
  const title=tr('workbench.next_permission_title');
  assert.equal(h.workbench.nextAction({photo:state}).title,title);
  assert.ok(h.root.EfantasConnections.render().includes('<h2>'+esc(title)+'</h2>'));
  const calls=[],controller=h.photo.create({submitText:()=>calls.push('submit')});controller.accept(state);
  const html=controller.render('general','compose');assert.ok(html.includes(esc(title)));assert.ok(!html.includes(esc(tr('analysis.status.readonly'))));
  controller.setDraft('requestText','Find cars');controller.action('submit-text');assert.deepEqual(calls,[]);
  controller.destroy();
 }
});
test('fully read-only and temporary blockers remain different from analysis request permission',()=>{
 for(const language of ['ko','en']){
  for(const extra of [{write_allowed:false,any_write_allowed:false},{write_allowed:true,any_write_allowed:true,mutation_blocker:'Fixture blocked review'}]){
   const state=ready(extra),h=harness(language,state),controller=h.photo.create({});controller.accept(state);
   const html=controller.render('general','compose'),tr=h.root.EfantasLocale.t;
   if(extra.write_allowed){assert.ok(html.includes('Fixture blocked review'));assert.ok(!html.includes(esc(tr('analysis.status.readonly'))));}
   else {assert.ok(html.includes(esc(tr('analysis.status.readonly'))));assert.ok(h.root.EfantasConnections.render().includes(esc(tr('connection_view.readonly_heading'))));}
   controller.destroy();
  }
 }
});
test('reading results depend on structural evidence rather than the selected display language or concept spelling',()=>{
 for(const language of ['ko','en']){
  const h=harness(language),target={role_id:'plate',label:'plate',object_ref:{input_id:'fixture-image',object_id:'plate1'}};
  const grouped={readings:[{target,texts:[{status:'read',text:'AB7',score:.9}],evidence:[]}]};
  for(const [role_id,concept,block] of [['plate',fixture.reading.plate,'detect.within'],['text',fixture.reading.text,'detect.text'],['custom',fixture.reading.text,'detect.text'],['custom',fixture.reading.plate,'detect.within']]){
   const state={task:{roles:[{role_id,concept}],output:{role_id,evidence:['text']}},plan:{nodes:[{block,params:{role_id}},{block:'ocr.text'}]}};const before=JSON.stringify(state);
   assert.ok(h.photo.renderReadObjects(state,grouped,'general').includes('pt-reading-results'));assert.ok(h.photo.renderReadObjects(state,grouped,'general').includes('AB7'));assert.equal(JSON.stringify(state),before);
  }
  assert.equal(h.photo.renderReadObjects({task:{roles:[{role_id:'vehicle',concept:'car'}],output:{role_id:'vehicle'}}},grouped,'general'),'');
 }
});
test('historical Korean title and description terms still find the same routes in both UI languages',()=>{
 for(const language of ['ko','en']){
  const h=harness(language);for(const [route,value] of Object.entries(fixture)){
   if(!Object.hasOwn(value,'title'))continue;
   for(const query of [value.title,value.description])assert.ok(h.workbench.searchFeatures(query,'researcher').some(row=>row.route===route),route+': '+query);
  }
  const expected={detection:'monitor',screen:'monitor',video:'progress',input:'connections',saved:'results',result:'results',search:'configuration'};
  for(const [key,route] of Object.entries(expected))assert.ok(h.workbench.searchFeatures(fixture.queries[key],'researcher').some(row=>row.route===route),key+': '+route);
 }
});
test('device deploying ended error states remain explicit and context stays read-only and private',()=>{
 for(const language of ['ko','en']){
  const h=harness(language);
  for(const status of ['deploying','ended','error']){
   const state={connected:true,task:{status,request:'PRIVATE REQUEST'},events:[{title:'PRIVATE TITLE'}]},before=JSON.stringify(state);
   const context=h.assistant.context({mode:'api',provider:{snapshot:()=>state}},'#search');
   assert.equal(context.task_status,status);assert.ok(!JSON.stringify(context).includes('PRIVATE'));assert.equal(JSON.stringify(state),before);
  }
  for(const status of ['future',{},null])assert.equal(h.assistant.context({mode:'api',provider:{snapshot:()=>({task:{status}})}},'#search').task_status,'unknown');
 }
});
