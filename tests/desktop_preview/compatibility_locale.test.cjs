'use strict';
const koFixtures = require('./fixtures/ko/compatibility_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const read=name=>fs.readFileSync(path.join(desktop,name),'utf8');
function harness(){
  const listeners=new Map(),calls=[];let callback;
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],addEventListener(name,fn){const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
  const bridge={stateChanged:{connect(fn){callback=fn;}},refresh(){calls.push(['refresh']);},recheck(){calls.push(['recheck']);},chooseModel(...args){calls.push(['choose',...args]);}};
  const context=vm.createContext({console,document,Intl,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},EfantasPlatform:{ready:{then:fn=>fn()},compatibilityApi:bridge,preferences:{get:(_key,fallback)=>fallback,set(){}}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','compatibility.js'])vm.runInContext(read(file),context,{filename:file});
  calls.length=0;
  return {context,ui:context.EfantasCompatibility,locale:context.EfantasLocale,calls,accept:value=>callback(JSON.stringify(value)),emit(name,target){for(const fn of listeners.get(name)||[])fn({target});}};
}
function fixture(){return {fresh:true,selections:{detector:'custom-cv'},host:{os:'Linux',release:'fixture',arch:'x86_64',cores:8,libc:'glibc fixture',available_mb:1024,ram_mb:4096,disk_free_mb:2048,gpus:[],gpu_status:'checking'},target:{state:'unknown',reason:koFixtures.shared.reason,reason_message_key:'compatibility.reason.waiting',reason_message_args:{},permissions:{start_search:false,deploy:false},checks:[{name:koFixtures.shared.name,name_message_key:'compatibility.check.connection',state:'unknown',detail:koFixtures.shared.detail,detail_message_key:'compatibility.detail.selectDevice',detail_message_args:{}},{name:koFixtures.shared.name_2,name_message_key:'compatibility.check.os',state:'unknown',detail:koFixtures.shared.detail_2,detail_message_key:'compatibility.detail.os',detail_message_args:{os:null,arch:null,kernel:null}}]},error:koFixtures.shared.error,error_message_key:'compatibility.error.busy',error_message_args:{},models:[{slot:'detector',label:koFixtures.shared.label,label_message_key:'compatibility.slot.detector',label_message_args:{},resolved:'custom-cv',current:'',options:['custom-cv','other-cv']}],edge_llm:{observed:{up:false}},capacity:{low_mb:512,high_mb:1024,unknown:['extra'],risk:'unknown',ram_used_mb:null,ram_total_mb:4096,free_mb:null,cpu_pct:null,gpu_pct:null,layers:[{name:'custom-layer',card:'custom-cv',low_mb:100,high_mb:200,latency_ms:3,runner_fps:22,tokens_per_s:1.5,latency_s:2,build_resources:{baseline:{ram_used_mb:1024},steady:{ram_used_mb:2048},peak:{ram_used_mb:3072},samples:7}}],basis:koFixtures.shared.basis,basis_message_key:'compatibility.capacity.basis',basis_message_args:{},note:koFixtures.shared.note,note_message_key:'compatibility.capacity.note',note_message_args:{}}};}

test('hardware, native copy sidecars, defaults and capacity render KO/EN without rechecking or mutations',()=>{
  const h=harness();h.accept(fixture());const before=JSON.stringify(h.ui.snapshot()),ko=h.ui.render();assert.match(ko,new RegExp(koFixtures.hardware_native_copy_sidecars_defaults_and_capacity.pattern));
  h.locale.setLanguage('en');const en=h.ui.render();assert.match(en,/Execution environment/);assert.match(en,/Object detector CV/);assert.match(en,/Check again/);assert.match(en,/Unknown \/ Unknown \/ Unknown/);assert.match(en,/7 samples/);assert.doesNotMatch(en,new RegExp(koFixtures.hardware_native_copy_sidecars_defaults_and_capacity.pattern_2));assert.doesNotMatch(h.ui.banner(),new RegExp(koFixtures.hardware_native_copy_sidecars_defaults_and_capacity.pattern_3));
  for(const lang of ['ko','en','ko']){h.locale.setLanguage(lang);h.ui.render();h.ui.banner();h.ui.resources();}
  assert.equal(JSON.stringify(h.ui.snapshot()),before);assert.deepEqual(h.calls,[]);
  const selectors=html=>[...html.matchAll(/<select[\s\S]*?<\/select>/g)].map(row=>row[0].replace(/>[^<]+</g,'><'));
  assert.deepEqual(selectors(en),selectors(ko));assert.match(en,/data-key="capacity-method"/);
});

test('app error wording and matching server data remain separate and escaped',()=>{
  const h=harness(),v=fixture();delete v.error_message_key;v.error=koFixtures.app_error_wording_and_matching_server_data.error;v.target.checks.push({name:koFixtures.app_error_wording_and_matching_server_data.name,state:'fail',detail:koFixtures.app_error_wording_and_matching_server_data.detail});v.capacity.layers[0].sample=koFixtures.app_error_wording_and_matching_server_data.sample;v.models[0].resolved=koFixtures.app_error_wording_and_matching_server_data.resolved;v.capacity.layers[0].name=koFixtures.app_error_wording_and_matching_server_data.name_2;v.capacity.layers[0].card=koFixtures.app_error_wording_and_matching_server_data.card;v.edge_llm={declared:{path:koFixtures.app_error_wording_and_matching_server_data.path},observed:{up:true,model_path:koFixtures.app_error_wording_and_matching_server_data.model_path}};
  h.accept(v);h.locale.setLanguage('en');const before=JSON.stringify(h.ui.snapshot()),html=h.ui.render();
  for(const expected of [koFixtures.app_error_wording_and_matching_server_data.text,koFixtures.app_error_wording_and_matching_server_data.text_2,koFixtures.app_error_wording_and_matching_server_data.text_3,koFixtures.app_error_wording_and_matching_server_data.text_4,koFixtures.app_error_wording_and_matching_server_data.text_5,koFixtures.app_error_wording_and_matching_server_data.text_6,koFixtures.app_error_wording_and_matching_server_data.text_7,koFixtures.app_error_wording_and_matching_server_data.text_8])assert.ok(html.includes(expected),expected);
  assert.doesNotMatch(html,/<script>|<img>|<b>|<i>/);assert.match(html,/differs from the observed model/);assert.equal(JSON.stringify(h.ui.snapshot()),before);assert.deepEqual(h.calls,[]);
});

test('unknown, high and in-range memory and host GPU branches are localized without changing numbers',()=>{
  const h=harness(),v=fixture();h.locale.setLanguage('en');
  for(const risk of ['unknown','high','allowance'])for(const gpu_status of ['checking','unavailable','available']){
    v.capacity.risk=risk;v.host.gpu_status=gpu_status;v.host.gpus=gpu_status==='available'?[{name:'Test GPU',driver:'fixture-driver',free_mb:2048,total_mb:4096}]:[];
    v.capacity.layers.push({name:'unmeasured',card:'card',sample:null});h.accept(v);const html=h.ui.render();assert.doesNotMatch(html,new RegExp(koFixtures.unknown_high_and_in_range_memory_and.pattern));assert.match(html,/0\.5 GiB to 1\.0 GiB/);assert.match(html,/No measurements recorded/);
    assert.ok(html.includes(risk==='high'?'exceeds available RAM':risk==='unknown'?'not enough information':'fits within currently available RAM'));
  }
  assert.deepEqual(h.calls,[]);
});

test('compatibility gate uses stable permissions and localized reasons, leaving allowed controls alone',()=>{
  const h=harness(),v=fixture();h.accept(v);h.locale.setLanguage('en');
  const button={disabled:false,attrs:{},setAttribute(k,v){this.attrs[k]=v;}},layer={attrs:{},classList:{toggle(){}},setAttribute(k,v){this.attrs[k]=v;},removeAttribute(k){delete this.attrs[k];}};
  const container={querySelectorAll:selector=>selector==='.layer-graph'?[layer]:[button]};h.ui.gate(container);assert.equal(button.disabled,true);assert.match(button.title,/Waiting to check/);assert.match(layer.attrs['aria-description'],/Waiting to check/);
  v.target.permissions={start_search:true,deploy:true};h.accept(v);button.disabled=false;h.ui.gate(container);assert.equal(button.disabled,false);assert.equal(layer.attrs['aria-description'],undefined);assert.deepEqual(h.calls,[]);
});

test('missing models and unexpected state names remain guarded; only explicit controls call native methods',()=>{
  const h=harness(),v=fixture();v.selections.detector='removed';v.target.state='toString';h.accept(v);h.locale.setLanguage('en');
  assert.match(h.ui.models(),/<option selected disabled value="removed">The selected model is unavailable/);assert.match(h.ui.banner(),/Execution environment/);assert.doesNotMatch(h.ui.banner(),/function/);assert.deepEqual(h.calls,[]);
  h.emit('click',{closest:selector=>selector==='[data-compat-refresh]'?{}:null});h.emit('change',{matches:selector=>selector==='[data-default-model]',dataset:{defaultModel:'detector'},value:'other-cv'});assert.deepEqual(h.calls,[['recheck'],['choose','detector','other-cv']]);
  v.fresh=false;h.accept(v);assert.equal(h.ui.models(),'');
});

test('current CPU and GPU usage carry the percent sign only with a reading',()=>{
  const h=harness(),v=fixture();
  const line=()=>(h.ui.render().match(/CPU: [^<|]*\| GPU: [^<]*/)||[''])[0].trim();
  for(const lang of ['en','ko']){
    h.locale.setLanguage(lang);const unknown=h.locale.t('compatibility.unknown');
    v.capacity.cpu_pct=null;v.capacity.gpu_pct=null;h.accept(v);
    assert.equal(line(),'CPU: '+unknown+' | GPU: '+unknown,lang);assert.doesNotMatch(line(),/%/,lang);
    v.capacity.cpu_pct=12.5;v.capacity.gpu_pct=0;h.accept(v);
    assert.equal(line(),'CPU: 12.5% | GPU: 0%',lang);
  }
  assert.deepEqual(h.calls,[]);
});
