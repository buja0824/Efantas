'use strict';
const koFixtures = require('./fixtures/ko/layer_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const now=Date.parse('2026-10-16T00:00:00Z'),at=new Date(now).toISOString();
const plain=value=>JSON.parse(JSON.stringify(value));
const visible=html=>html.replace(/<[^>]*>/g,'');
function harness(){
  const events=new Map(),requests=[],writes=[];let redraws=0,receiver=null;
  class FixedDate extends Date{constructor(...args){super(...(args.length?args:[now]));}static now(){return now;}}
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],addEventListener:(name,fn)=>events.set(name,fn),removeEventListener:(name,fn)=>{if(events.get(name)===fn)events.delete(name);},dispatchEvent:event=>events.get(event.type)?.(event)};
  const context=vm.createContext({document,console,Intl,Date:FixedDate,MutationObserver:class{observe(){}disconnect(){}},Event:class{constructor(type){this.type=type;}},setInterval:()=>1,clearInterval:()=>{},fetch(...args){requests.push(['fetch',...args]);throw Error('Read-only graph locale must not fetch.');}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','layer-graph.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const bridge={layerEvidenceReady:{connect:fn=>{receiver=fn;},disconnect:fn=>{if(receiver===fn)receiver=null;}},inspectLayer:card=>requests.push(['inspect',card]),watchLayers:active=>requests.push(['watch',active])};
  const preferences={get:()=>({view:'blocks',source:'run',selected:'layer:detect'}),set:(...args)=>writes.push(plain(args))};
  return {api:context.EfantasLayerGraph,locale:context.EfantasLocale,events,requests,writes,bridge,preferences,receive:packet=>receiver?.(JSON.stringify(packet)),redraw:()=>{redraws++;},redraws:()=>redraws};
}
function fixture(api){
  const context={state:{connected:true,lastUpdated:at,deviceObservation:{age:1,runner:'search.py',sllm:true},task:{id:'query',runId:'run',status:'running'},events:[]},models:{status:'ready',updatedAt:at,value:{layers:[{name:'detect',cardId:'card',model:'model',type:'detect',when:'always',enabled:true}],editSource:{layers:{detect:{conf_thresh:0,normalize:false,embed_dim:512}}}}}};
  const rawRun={run_id:'run',status:'running',query_id:'query',config_rev:'revision',chain:[{name:'detect',card_id:'card',hf_id:'model',type:'detect',enabled:true,declared:{when:'always',conf_thresh:0,normalize:false}}],options:{max_fps:2}};
  const evidence={run:{status:'ready',updatedAt:at,value:api.normalizeRun(rawRun)},runtime:{status:'ready',updatedAt:at,value:{run_id:'run',query_id:'query',ttl_s:15,stats_fresh:true,layers:[{name:'detect',load_state:'loaded',execution_state:'idle',stats:{calls_window:0,ms_last:0,ms_avg_window:0},applied:{input_hw:[640,640]}}],graph:{edges:[]}}},io:{status:'ready',cardId:'card',value:{status:'declared',io_contract:{input:'tensor',output:'scores',preprocess:'normalize',image_size:640},adapter:{needs:['engine']}}},llm:{status:'ready',value:{defaults:{edge_alert:'edge',report:'report',query_compile:'compile'},profiles:{edge:{model:'edge-model'},report:{model:'report-model'},compile:{model:'compile-model'}},edge_llm:{generation:{temperature:0,max_tokens:128}}}}};
  return {context,evidence,rawRun};
}

test('cached run and stored graphs translate all visible app guidance without changing snapshots or parameters',()=>{
  const h=harness(),f=fixture(h.api),before=JSON.stringify(f);
  for(const source of ['run','stored']){
    const graph=h.api.build(f.context,f.evidence,source,now),cached=JSON.stringify(graph);
    h.locale.setLanguage('ko');assert.match(h.api.render(graph,'layer:detect','researcher'),new RegExp(koFixtures.cached_run_and_stored_graphs_translate_all.pattern));
    h.locale.setLanguage('en');
    for(const mode of ['beginner','general','developer','researcher'])for(const id of ['layer:detect','sllm','report','compile','event']){
      const html=h.api.render(graph,id,mode);assert.doesNotMatch(visible(html),new RegExp(koFixtures.cached_run_and_stored_graphs_translate_all.pattern_2),source+':'+mode+':'+id);assert.match(html,/Layer blocks/);
    }
    assert.match(h.api.render(graph,'layer:detect','researcher'),/>0</);assert.match(h.api.render(graph,'layer:detect','researcher'),/>false</);
    assert.equal(JSON.stringify(graph),cached);
  }
  assert.equal(JSON.stringify(f),before);assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);
});

test('fresh telemetry translates known presentation states and retains the exact load and execution evidence',()=>{
  const h=harness(),f=fixture(h.api);h.locale.setLanguage('en');
  const cases=[['loaded','running','running','Called within the last 15 seconds'],['loaded','idle','idle','Loaded: waiting for calls'],['loaded','uninstrumented','uninstrumented','No call measurements'],['failed','idle','failed','Failure confirmed'],['skipped','idle','skipped','Skipped'],['unloaded','idle','unloaded','Unloaded']];
  for(const[load,execution,expected,label]of cases){
    Object.assign(f.evidence.runtime.value.layers[0],{load_state:load,execution_state:execution});
    const graph=h.api.build(f.context,f.evidence,'run',now);assert.equal(graph.layers[0].status,expected);assert.equal(graph.layers[0].live,true);
    const html=h.api.render(graph,'layer:detect','developer');assert.match(html,new RegExp(label));assert.match(html,new RegExp('class="lg-block lg-detect '+expected+'"'));
    assert.equal(graph.layers[0].observation.load_state,load);assert.equal(graph.layers[0].observation.execution_state,execution);
  }
});

test('raw server explanations, model identifiers, custom conditions, IO metadata, and profile values stay escaped verbatim',()=>{
  const h=harness(),f=fixture(h.api);h.locale.setLanguage('en');
  const raw=koFixtures.raw_server_explanations_model_identifiers_custom_conditions.raw;
  f.evidence.run.value.chain[0].model=koFixtures.raw_server_explanations_model_identifiers_custom_conditions.model;f.evidence.run.value.chain[0].declared.when=koFixtures.raw_server_explanations_model_identifiers_custom_conditions.when;f.evidence.run.value.chain[0].declared.preprocess=raw;
  f.evidence.runtime.value.layers[0].reason=koFixtures.raw_server_explanations_model_identifiers_custom_conditions.reason;f.evidence.runtime.value.layers[0].applied={raw};
  f.evidence.io.value.io_contract.input=raw;f.evidence.run.value.llm={edge_alert:{label:raw,model:raw,protocol:raw}};
  const graph=h.api.build(f.context,f.evidence,'run',now),before=JSON.stringify(graph);
  const html=h.api.render(graph,'layer:detect','developer');assert.match(html,new RegExp(koFixtures.raw_server_explanations_model_identifiers_custom_conditions.pattern));assert.match(html,new RegExp(koFixtures.raw_server_explanations_model_identifiers_custom_conditions.pattern_2));assert.match(html,new RegExp(koFixtures.raw_server_explanations_model_identifiers_custom_conditions.pattern_3));assert.match(html,new RegExp(koFixtures.raw_server_explanations_model_identifiers_custom_conditions.pattern_4));assert.doesNotMatch(html,/<script>/);
  assert.match(h.api.render(graph,'sllm','developer'),new RegExp(koFixtures.raw_server_explanations_model_identifiers_custom_conditions.pattern));assert.equal(JSON.stringify(graph),before);
});

test('only absent model and condition values use localized fallbacks; app message sidecars do not rewrite raw properties',()=>{
  const h=harness(),f=fixture(h.api);Object.assign(f.evidence.run.value.chain[0],{model:'',cardId:'',declared:{}});delete f.evidence.runtime;
  const graph=h.api.build(f.context,f.evidence,'run',now);assert.equal(graph.layers[0].subtitle,'No model identifier');assert.equal(graph.layers[0].loadedKey,'load.unknown');assert.match(h.api.render(graph,'layer:detect','developer'),new RegExp(koFixtures.only_absent_model_and_condition_values_use.pattern));assert.equal(graph.layers[0].loaded,'Model load not confirmed');
  h.locale.setLanguage('en');const html=h.api.render(graph,'layer:detect','developer');assert.match(html,/No model identifier/);assert.match(html,/No condition in the start record/);assert.match(html,/Model load not confirmed/);assert.match(html,/running confirmed/);
  assert.equal(graph.layers[0].loaded,'Model load not confirmed');assert.equal(graph.source,'run');assert.equal(graph.runActive,true);
});

test('stale, mismatched, stopped, and historical telemetry never becomes current because the language changes',()=>{
  const h=harness();h.locale.setLanguage('en');
  for(const mutate of [f=>f.context.state.connected=false,f=>f.context.state.task.runId='other',f=>f.context.state.task.status='stopped',f=>f.evidence.run.value.status='ended',f=>f.evidence.runtime.updatedAt='2026-10-15T00:00:00Z']){
    const f=fixture(h.api);mutate(f);const graph=h.api.build(f.context,f.evidence,'run',now);assert.equal(graph.runtimeFresh,false);assert.equal(graph.layers[0].live,false);
    const html=h.api.render(graph,'layer:detect','developer');assert.match(html,/Current state unconfirmed/);assert.match(html,/Model load not confirmed/);assert.doesNotMatch(html,/Called within the last 15 seconds/);
    const before=JSON.stringify(graph);h.locale.setLanguage('ko');h.api.render(graph,'layer:detect','developer');h.locale.setLanguage('en');assert.equal(JSON.stringify(graph),before);
  }
});

test('IO unsupported, loading, and unconfirmed states remain distinct and never expose another selected card specification',()=>{
  const h=harness(),f=fixture(h.api);h.locale.setLanguage('en');
  for(const[status,label]of [['unsupported','cannot provide'],['loading','Loading the selected'],['invalid','could not be confirmed']]){
    f.evidence.io.status=status;const graph=h.api.build(f.context,f.evidence,'stored',now);assert.match(h.api.render(graph,'layer:detect','developer'),new RegExp(label));
  }
  Object.assign(f.evidence.io,{status:'ready',cardId:'another-card',value:{io_contract:{input:'other-private-tensor'}}});
  const html=h.api.render(h.api.build(f.context,f.evidence,'stored',now),'layer:detect','developer');assert.match(html,/could not be confirmed/);assert.doesNotMatch(html,/other-private-tensor/);
  assert.doesNotMatch(h.api.render(h.api.build(f.context,f.evidence,'stored',now),'layer:detect','general'),/Input\/output specification/);
});

test('host repaint after a locale change preserves cached controller evidence, source, selection and view without watch, inspect, network, or preference writes',()=>{
  const h=harness(),f=fixture(h.api),controller=h.api.create(h.bridge,h.preferences,'https://device.example',()=>f.context,h.redraw);
  controller.setVisible(true);h.receive({name:'run',status:'ready',receivedAt:at,data:f.rawRun});
  h.receive({name:'runtime',status:'ready',receivedAt:at,data:{runtime:f.evidence.runtime.value}});
  const before=JSON.stringify(controller.snapshot()),requests=JSON.stringify(h.requests),redraws=h.redraws();
  assert.match(controller.panel('researcher'),new RegExp(koFixtures.host_repaint_after_a_locale_change_preserves.pattern));h.locale.setLanguage('en');
  assert.equal(h.redraws(),redraws);assert.match(controller.panel('researcher'),/Parameters for comparison/);assert.equal(JSON.stringify(controller.snapshot()),before);assert.equal(JSON.stringify(h.requests),requests);assert.deepEqual(h.writes,[]);
  controller.setVisible(false);const hiddenRedraws=h.redraws();h.locale.setLanguage('ko');assert.equal(h.redraws(),hiddenRedraws);
  controller.destroy();
});

test('stored adapter blockers and disabled settings retain precedence, raw reasons, and read-only source boundaries',()=>{
  const h=harness(),f=fixture(h.api);h.locale.setLanguage('en');
  const raw=koFixtures.stored_adapter_blockers_and_disabled_settings_retain.raw;f.context.models.value.adapters={layers:[{name:'detect',reported:true,unsupported:raw}]};
  const stored=h.api.build(f.context,f.evidence,'stored',now),html=h.api.render(stored,'layer:detect','developer');assert.equal(stored.layers[0].status,'blocked');assert.match(html,/Requirements need review/);assert.match(html,new RegExp(koFixtures.stored_adapter_blockers_and_disabled_settings_retain.pattern));
  f.context.models.value.layers[0].enabled=false;const disabled=h.api.build(f.context,f.evidence,'stored',now);assert.equal(disabled.layers[0].status,'disabled');assert.match(h.api.render(disabled,'layer:detect','developer'),/Disabled in configuration/);
  const run=h.api.build(f.context,f.evidence,'run',now);assert.equal(run.layers[0].problem,false);assert.equal(run.layers[0].status,'idle');
  delete f.evidence.run.value;const missing=h.api.build(f.context,f.evidence,'run',now);assert.equal(missing.layers.length,0);assert.match(h.api.render(missing,'event','general'),/No run record has been received yet/);assert.match(h.api.render(missing,'event','general'),/No model stages are available/);
  assert.deepEqual(h.requests,[]);assert.deepEqual(h.writes,[]);
});
