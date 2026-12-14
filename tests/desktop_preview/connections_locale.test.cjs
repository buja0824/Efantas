'use strict';
const koFixtures = require('./fixtures/ko/connections_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const file=name=>fs.readFileSync(path.join(desktop,name),'utf8');
const clone=value=>JSON.parse(JSON.stringify(value));
function harness(){
  const callbacks={},listeners=new Map(),calls=[],input={value:'',focus(){}},panel={hidden:false};
  let configured=true,current={state:{connection:'ready',server_instance_id:'server',input:{input_id:'input'},task:{task_id:'task'},task_confirmed:true,plan:{plan_id:'plan',plan_revision:2,readiness:{state:'ready'}},plan_confirmed:true},draft:{requestText:koFixtures.shared.request_text}};
  const signal=name=>({connect:fn=>{callbacks[name]=fn;}}),method=name=>(...args)=>calls.push([name,...args]);
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],querySelector:selector=>selector==='#assistant-input'?input:selector==='#assistant-panel'?panel:null,addEventListener(name,fn){const rows=listeners.get(name)||[];rows.push(fn);listeners.set(name,rows);},dispatchEvent(event){for(const fn of listeners.get(event.type)||[])fn(event);}};
  const context=vm.createContext({document,Intl,console,location:{hash:''},setTimeout(){},Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},fetch(){calls.push(['fetch']);throw Error('No networking from localized presentation.');},EfantasLLMSetup:{render:()=>'',snapshot:()=>({routing:{chat:{configured}}})},EfantasPlatform:{ready:{then:fn=>fn()},preferences:{get:(_key,fallback)=>fallback,set:method('preference')},assistantApi:{openSettings:method('open-settings')},settingsApi:{openWorkspace:method('workspace')},sourcePicker:{stateChanged:signal('source'),inlineChanged:signal('inputs'),refresh:method('picker-refresh'),loadInline:method('load-inputs'),selectInline:method('select-input'),captureInline:method('capture'),pickInlineFile:method('pick-file'),sendInlineFile:method('send-file'),cancelUpload:method('cancel-upload')},setupFlow:{stateChanged:signal('flow'),refresh:method('setup-refresh'),begin:method('begin'),discover:method('discover'),connectDevice:method('connect'),prepare:method('prepare'),scanLan:method('scan'),useLan:method('use-lan')},connectionApi:{stateChanged:signal('state'),refresh:method('connection-refresh'),check:method('check')}},EfantasDesktop:{photoTasks:{snapshot:()=>current,revealSection:method('reveal')}}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','connections.js','assistant-guide.js'])vm.runInContext(file(name),context,{filename:name});
  calls.length=0;
  const emit=(name,target)=>{for(const fn of listeners.get(name)||[])fn({target});};
  const click=(attribute,dataset={})=>{const button={dataset,hasAttribute:name=>name===attribute};emit('click',{closest:selector=>selector==='button,a'?button:selector==='['+attribute+']'?button:null});};
  return {context,locale:context.EfantasLocale,connections:context.EfantasConnections,guide:context.EfantasAssistantGuide,calls,input,emit,click,accept:(name,value)=>callbacks[name](JSON.stringify(value)),setSnapshot:v=>{current=v;},setConfigured:v=>{configured=v;},snapshot:()=>current};
}
const controls=html=>[...html.matchAll(/<button[^>]+(?:data-[^>]+)>/g)].map(row=>row[0].replace(/aria-label="[^"]*"/g,''));

test('connection choices, preparation, inputs, and disabled controls support KO/EN without native work',()=>{
  const h=harness();
  const cases=[{state:{state:'unavailable'},flow:{target:'local',can_prepare:true}},{state:{state:'unavailable'},flow:{target:'remote',can_prepare:true,lan:{phase:'scanning',rows:[]}}},{state:{state:'ready',origin:'http://fixture:8790',profile:{work_target:'local'}},flow:{target:'local'},inputs:{phase:'loading',rows:[]}},{state:{state:'ready',origin:'http://fixture:8790'},flow:{target:'remote'},inputs:{phase:'ready',rows:[],screen_allowed:false}},{state:{state:'ready',origin:'http://fixture:8790'},flow:{target:'remote',busy:true,phase:'installing',step:2},inputs:{phase:'ready',rows:[]},source:{busy:true,upload:{busy:true}}}];
  for(const value of cases){for(const name of ['state','flow','inputs','source'])h.accept(name,value[name]||{});h.locale.setLanguage('ko');const ko=h.connections.render(),before=JSON.stringify(h.connections.snapshot());h.locale.setLanguage('en');const en=h.connections.render();assert.doesNotMatch(en,new RegExp(koFixtures.connection_choices_preparation_inputs_and_disabled_controls.pattern));assert.deepEqual(controls(en),controls(ko));assert.equal(JSON.stringify(h.connections.snapshot()),before);}
  for(const kind of ['camera','file','screen']){h.click(null,{setupSource:kind});assert.doesNotMatch(h.connections.render(),new RegExp(koFixtures.connection_choices_preparation_inputs_and_disabled_controls.pattern));}
  assert.equal(h.calls.filter(row=>row[0]==='load-inputs').length,1);assert.deepEqual(h.calls.filter(row=>!['load-inputs'].includes(row[0])),[]);
});

test('connection and input original labels, addresses, filenames, and warnings are preserved and escaped',()=>{
  const h=harness();h.locale.setLanguage('en');
  h.accept('state',{state:'ready',origin:'http://fixture:8790',message:koFixtures.connection_and_input_original_labels_addresses_filenames.message,profile:{name:koFixtures.connection_and_input_original_labels_addresses_filenames.name}});
  h.accept('flow',{target:'remote',message:koFixtures.connection_and_input_original_labels_addresses_filenames.message_2,lan:{phase:'ready',message:koFixtures.connection_and_input_original_labels_addresses_filenames.message_3,rows:[{id:'lan<id>',name:koFixtures.connection_and_input_original_labels_addresses_filenames.name_2,model:koFixtures.connection_and_input_original_labels_addresses_filenames.model,host:'host.example',port:22,device_id:koFixtures.connection_and_input_original_labels_addresses_filenames.device_id,supported:false}]}});
  h.click('data-setup-change');
  h.accept('inputs',{phase:'ready',rows:[{id:'source<id>',label:koFixtures.connection_and_input_original_labels_addresses_filenames.label,type:'camera',usable:false},{id:'file<id>',label:koFixtures.connection_and_input_original_labels_addresses_filenames.label_2,type:'file',usable:true}],file:koFixtures.connection_and_input_original_labels_addresses_filenames.file});
  h.accept('source',{message:koFixtures.connection_and_input_original_labels_addresses_filenames.message_4,selection:{label:koFixtures.connection_and_input_original_labels_addresses_filenames.label_3,usable:true}});
  const before=JSON.stringify(h.connections.snapshot()),html=h.connections.render();
  for(const text of [koFixtures.connection_and_input_original_labels_addresses_filenames.text,koFixtures.connection_and_input_original_labels_addresses_filenames.text_2,koFixtures.connection_and_input_original_labels_addresses_filenames.text_3,koFixtures.connection_and_input_original_labels_addresses_filenames.text_4,koFixtures.connection_and_input_original_labels_addresses_filenames.text_5,'host.example',koFixtures.connection_and_input_original_labels_addresses_filenames.text_6,koFixtures.connection_and_input_original_labels_addresses_filenames.text_7,koFixtures.connection_and_input_original_labels_addresses_filenames.text_8,koFixtures.connection_and_input_original_labels_addresses_filenames.text_9])assert.ok(html.includes(text),text);
  assert.match(html,/data-lan-use="lan&lt;id&gt;" disabled/);assert.match(html,/data-source-select="source&lt;id&gt;"[^>]* disabled/);assert.doesNotMatch(html,/<script|<img|<b>/);
  h.click(null,{setupSource:'file'});assert.match(h.connections.render(),new RegExp(koFixtures.connection_and_input_original_labels_addresses_filenames.pattern));assert.equal(JSON.stringify(h.connections.snapshot()),before);
  assert.deepEqual(h.calls.filter(row=>row[0]!=='load-inputs'),[]);
});

test('changing language retains typed connection fields; preparation still needs an explicit click',()=>{
  const h=harness();h.accept('flow',{target:'remote',can_prepare:true});
  h.emit('input',{id:'setup-user',value:koFixtures.changing_language_retains_typed_connection_fields_preparation.value});h.emit('input',{id:'setup-host',value:' machine.example '});h.emit('input',{id:'lan-user',value:koFixtures.changing_language_retains_typed_connection_fields_preparation.value_2});
  for(const language of ['en','ko','en']){h.locale.setLanguage(language);const html=h.connections.render();assert.match(html,new RegExp(koFixtures.changing_language_retains_typed_connection_fields_preparation.pattern));assert.match(html,/value=" machine.example "/);assert.deepEqual(h.calls,[]);}
  h.click('data-setup-prepare');assert.deepEqual(h.calls,[['prepare','remote',koFixtures.changing_language_retains_typed_connection_fields_preparation.text]]);
});

test('assistant guidance keeps stage ordering and only generates a localized question for an empty draft',()=>{
  const h=harness(),original=JSON.stringify(h.snapshot());h.guide.enable(true);h.calls.length=0;
  h.locale.setLanguage('en');assert.doesNotMatch(h.guide.render(h.snapshot()),new RegExp(koFixtures.assistant_guidance_keeps_stage_ordering_and_only.pattern));assert.equal(h.guide.next(h.snapshot(),true),'run');
  h.input.value=koFixtures.assistant_guidance_keeps_stage_ordering_and_only.value;h.click('data-guide-ask');assert.equal(h.input.value,koFixtures.assistant_guidance_keeps_stage_ordering_and_only.expected);
  h.input.value='';h.click('data-guide-ask');assert.match(h.input.value,/Guide me from connection to analysis results/);assert.match(h.input.value,/Start analysis/);
  const generated=h.input.value;h.locale.setLanguage('ko');h.guide.render(h.snapshot());assert.equal(h.input.value,generated);
  h.locale.setLanguage('en');assert.doesNotMatch(h.guide.render(h.snapshot()),new RegExp(koFixtures.assistant_guidance_keeps_stage_ordering_and_only.pattern));
  assert.equal(JSON.stringify(h.snapshot()),original);assert.deepEqual(h.calls,[]);
});

test('original proposal reasons stay escaped; stale guidance changes language without bypassing bindings',()=>{
  const h=harness(),binding=clone(h.guide.binding(h.snapshot()));h.locale.setLanguage('en');
  assert.equal(h.guide.applyProposal({step:'run',binding,reason:koFixtures.original_proposal_reasons_stay_escaped_stale_guidance.reason}),'guided');
  assert.match(h.guide.render(h.snapshot()),new RegExp(koFixtures.original_proposal_reasons_stay_escaped_stale_guidance.pattern));assert.doesNotMatch(h.guide.render(h.snapshot()),/<script>/);
  const currentRoute=h.context.location.hash;h.calls.length=0;
  assert.equal(h.guide.applyProposal({step:'run',binding:{...binding,server_instance_id:'changed'}}),'blocked');assert.match(h.guide.render(h.snapshot()),/The task has changed/);
  h.locale.setLanguage('ko');assert.match(h.guide.render(h.snapshot()),new RegExp(koFixtures.original_proposal_reasons_stay_escaped_stale_guidance.pattern_2));assert.equal(h.context.location.hash,currentRoute);assert.deepEqual(h.calls,[]);
});

test('app-owned discovery sidecars change language immediately while opaque installation and probe messages stay literal',()=>{
  const h=harness();h.accept('state',{state:'unavailable'});
  h.accept('flow',{target:'remote',message:koFixtures.app_owned_discovery_sidecars_change_language_immediately.message,message_key:'connection.native.setup.scanning',message_values:{},rows:[{id:'fixture',title:koFixtures.app_owned_discovery_sidecars_change_language_immediately.title,title_key:'connection.native.setup.this_pc',title_values:{},name:koFixtures.app_owned_discovery_sidecars_change_language_immediately.name,address:'https://server.example'}],lan:{message:koFixtures.app_owned_discovery_sidecars_change_language_immediately.message_2,message_key:'connection.native.setup.lan_scanning',rows:[]}});
  h.locale.setLanguage('en');let html=h.connections.render();
  for(const text of ['Finding available devices','Finding devices on the same network','This PC',koFixtures.app_owned_discovery_sidecars_change_language_immediately.text])assert.ok(html.includes(text),text);
  assert.deepEqual(h.calls,[]);
  h.accept('flow',{target:'remote',message:koFixtures.app_owned_discovery_sidecars_change_language_immediately.message_3,lan:{message:koFixtures.app_owned_discovery_sidecars_change_language_immediately.message_4,rows:[]}});
  html=h.connections.render();assert.ok(html.includes(koFixtures.app_owned_discovery_sidecars_change_language_immediately.includes_text));assert.ok(html.includes(koFixtures.app_owned_discovery_sidecars_change_language_immediately.includes_text_2));assert.doesNotMatch(html,/<script>|<img>/);assert.deepEqual(h.calls,[]);
});
