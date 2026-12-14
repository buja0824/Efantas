/* Preparation locale changes must not authorize or replay a model operation. */
'use strict';
const koFixtures = require('./fixtures/ko/first_setup_locale.test.json');
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const packet=()=>({status:'ready',server_instance_id:'synthetic-server',message:koFixtures.shared.message,can_prepare:true,can_deploy:true,write_enabled:true,busy:false,next:'detector',features:{count_and_find:false,plate_text:false},items:[
  {id:'detector',title:koFixtures.shared.title,needed_for:koFixtures.shared.needed_for,note:koFixtures.shared.note,required:true,state:'missing',model:{card_id:'hf:fixture/detector',license:'apache-2.0',commercial_use:'allowed',size_mb:12,revision:'v1',checked_revision:'v1',source:'https://example.org/model'},how:{kind:'deploy',method:'POST',path:'/api/device/deploy',body:{layer:'detector',card:'hf:fixture/detector'}}},
  {id:'plate_detector',title:'Server plate detector',note:koFixtures.shared.note_2,required:false,state:'missing',model:{card_id:'hf:fixture/plate',license:'apache-2.0',commercial_use:'allowed',size_mb:9,source:'https://example.org/plate',revision:'v1',checked_revision:'v1',revision_matches_checked:true},how:{kind:'download',method:'POST',path:'/api/v1/setup/prepare',body:{item:'plate_detector',consent:{download:true}},command:koFixtures.shared.command,note:koFixtures.shared.note_3}}]});
function harness(initial=packet()){
 const mainListeners={},listeners=new Map(),calls=[];let paints=0,accept;
 const main={addEventListener:(event,fn)=>mainListeners[event]=fn,removeEventListener:(event,fn)=>{if(mainListeners[event]===fn)delete mainListeners[event];}};
 const document={documentElement:{lang:'ko'},querySelector:()=>main,querySelectorAll:()=>[],getElementById:()=>null,
 addEventListener(event,fn){if(!listeners.has(event))listeners.set(event,new Set());listeners.get(event).add(fn);},removeEventListener(event,fn){listeners.get(event)?.delete(fn);},dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
 const context=vm.createContext({document,console,setTimeout:fn=>fn(),Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}}});
 for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','first-setup.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
 const bridge={stateChanged:{connect:fn=>accept=fn,disconnect:()=>accept=null},getState:fn=>fn(JSON.stringify(initial))};
 for(const action of ['refresh','prepare','recover','cancel','acknowledge'])bridge[action]=(...args)=>calls.push([action,...args]);
 const controller=context.EfantasFirstSetup.create(bridge,()=>paints++,(body)=>calls.push(['deploy',JSON.parse(JSON.stringify(body))]));
 return {ui:context.EfantasFirstSetup,locale:context.EfantasLocale,controller,calls,paints:()=>paints,accept:state=>accept(JSON.stringify(state)),consent:(checked=true)=>mainListeners.change({target:{dataset:{setupConsent:'plate_detector'},checked}}),action:(name,item)=>mainListeners.click({target:{closest:()=>({dataset:{firstSetup:name,item},disabled:false})}})};
}
const checked=h=>/data-setup-consent="plate_detector" checked/.test(h.controller.render('researcher'));

test('English preparation labels cover all roles while server copy and commands remain unchanged',()=>{
 const state=packet();state.items.push({id:'ocr',title:'Original OCR title',required:false,state:'missing',how:{kind:'command',command:koFixtures.english_preparation_labels_cover_all_roles_while.command}});const h=harness(state);h.locale.setLanguage('en');
 for(const role of ['beginner','general','developer','researcher']){
  const html=h.controller.render(role);
  for(const text of ['Analysis preparation','Required','Optional','License','Commercial use','Prepare model',koFixtures.english_preparation_labels_cover_all_roles_while.text,koFixtures.english_preparation_labels_cover_all_roles_while.text_2,koFixtures.english_preparation_labels_cover_all_roles_while.text_3])assert.ok(html.includes(text),role+': '+text);
  assert.equal(html.includes('Reviewed model revision'),['developer','researcher'].includes(role));
  assert.equal(html.includes(koFixtures.english_preparation_labels_cover_all_roles_while.includes_text),['developer','researcher'].includes(role));
  assert.ok(html.includes(koFixtures.english_preparation_labels_cover_all_roles_while.includes_text_2));
 }
 assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('locale repaint preserves checked consent and does not send a request',()=>{
 const state=packet();state.message=koFixtures.locale_repaint_preserves_checked_consent_and_does.message;state.message_key='setup.native.ready';state.message_values={};const h=harness(state);h.consent();assert.ok(checked(h));const before=JSON.stringify(h.controller.snapshot()),paints=h.paints();
 for(const language of ['en','ko','en']){h.locale.setLanguage(language);assert.ok(checked(h));assert.ok(h.controller.render('general').includes(language==='en'?'Review the required setup and optional features.':koFixtures.locale_repaint_preserves_checked_consent_and_does.text));assert.equal(JSON.stringify(h.controller.snapshot()),before);}
 assert.equal(h.paints(),paints+3);assert.deepEqual(h.calls,[]);h.controller.destroy();
});

test('translated descriptions and command placeholders preserve consent; actual model fields do not',()=>{
 const h=harness();h.consent();const next=packet();next.items[1].title='Translated title';next.items[1].note='Translated notice';next.items[1].needed_for='Translated explanation';next.items[1].model.description='Display description';next.items[1].how.command='<server python> install.py';next.items[1].how.note='Translated preparation note';h.accept(next);assert.ok(checked(h));assert.deepEqual(h.calls,[]);h.controller.destroy();
 for(const field of ['card_id','license','commercial_use','source','revision','checked_revision','revision_matches_checked','size_mb']){
  const current=harness();current.consent();const changed=packet();changed.items[1].model[field]=field==='revision_matches_checked'?false:field==='size_mb'?99:'changed-value';current.accept(changed);assert.equal(checked(current),false,field);current.controller.destroy();
 }
});

test('operation body state server and removed items invalidate consent; key order does not',()=>{
 const h=harness();h.consent();const reordered=packet();reordered.items[1].how.body={consent:{download:true},item:'plate_detector'};h.accept(reordered);assert.ok(checked(h));
 const changed=packet();changed.items[1].how.body.consent.download=false;h.accept(changed);assert.equal(checked(h),false);h.controller.destroy();
 for(const edit of ['state','server','removed','kind','path']){
  const current=harness();current.consent();const changed=packet();if(edit==='state')changed.items[1].state='incomplete';if(edit==='server')changed.server_instance_id='other';if(edit==='removed')changed.items.pop();if(edit==='kind')changed.items[1].how.kind='settings';if(edit==='path')changed.items[1].how.path='/api/other';current.accept(changed);if(edit==='removed')current.accept(packet());assert.equal(checked(current),false,edit);current.controller.destroy();
 }
});

test('download remains explicit once and deployment keeps its exact reviewed body',()=>{
 const h=harness();h.action('download','plate_detector');assert.deepEqual(h.calls,[]);h.consent();h.locale.setLanguage('en');h.action('download','plate_detector');h.action('download','plate_detector');assert.deepEqual(h.calls,[['prepare','plate_detector',true]]);
 h.action('deploy','detector');assert.deepEqual(h.calls[1],['deploy',{layer:'detector',card:'hf:fixture/detector',setup_repair:true}]);h.controller.destroy();
});

test('English progress cancellation and original structured diagnostics remain readable',()=>{
 const h=harness();h.locale.setLanguage('en');const state=packet();state.command={command_id:'fixture',item:'plate_detector'};state.can_cancel=true;state.progress={phase:'downloading',percent:40,bytes_done:40,bytes_total:100,eta_s:90,files_done:1,files_total:3,cancel_requested:false};state.server_error={code:'synthetic_error',message:'服务器原文错误',details:{path:'/fixture/original',revision:'v1'}};h.accept(state);const html=h.controller.render('general');
 for(const text of ['Downloading','About 2 min remaining','Files 1/3','Cancel download','synthetic_error','服务器原文错误','/fixture/original'])assert.ok(html.includes(text),text);
 assert.deepEqual(h.calls,[]);h.controller.destroy();const paints=h.paints();h.locale.setLanguage('ko');assert.equal(h.paints(),paints);
});

test('detector preparation remains an explicit repair selection and guards changed setup data',()=>{
  const h=harness();const before=JSON.stringify(h.controller.snapshot());h.locale.setLanguage('en');
  assert.match(h.controller.render('general'),/Prepare detector engine/);assert.match(h.controller.render('general'),/license and revision/);
  assert.deepEqual(h.calls,[]);h.action('deploy','detector');assert.deepEqual(h.calls,[['deploy',{layer:'detector',card:'hf:fixture/detector',setup_repair:true}]]);
  assert.equal(JSON.stringify(h.controller.snapshot()),before);h.controller.destroy();
  for(const mutate of [s=>s.busy=true,s=>s.can_prepare=false,s=>s.can_deploy=false,s=>s.status='waiting',
    s=>s.items[0].state='ready',s=>s.items[0].model.card_id='hf:other',s=>s.items[0].how.body.layer='detector2',
    s=>s.items[0].how.body.extra=true]){
    const value=packet();mutate(value);const current=harness(value);current.action('deploy','detector');assert.deepEqual(current.calls,[]);current.controller.destroy();
  }
});

test('missing and incomplete matchers both request explicit same-card repair and retain the setup guards',()=>{
 for(const status of ['missing','incomplete']){
  const state=packet();state.items[0]={...state.items[0],id:'attribute_matcher',state:status,
   model:{...state.items[0].model,card_id:'hf:fixture/matcher'},
   how:{kind:'deploy',method:'POST',path:'/api/device/deploy',body:{layer:'matcher',card:'hf:fixture/matcher'}}};
  const h=harness(state);h.action('deploy','attribute_matcher');
  assert.deepEqual(h.calls,[['deploy',{layer:'matcher',card:'hf:fixture/matcher',setup_repair:true}]]);h.controller.destroy();
  for(const mutate of [s=>s.busy=true,s=>s.items[0].state='ready',s=>s.items[0].model.card_id='hf:other',s=>s.items[0].how.body.layer='verifier']){
   const changed=structuredClone(state);mutate(changed);const blocked=harness(changed);blocked.action('deploy','attribute_matcher');assert.deepEqual(blocked.calls,[]);blocked.controller.destroy();
  }
 }
});
