'use strict';
const koFixtures = require('./fixtures/ko/legacy_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function harness(){
 const listeners={},calls=[],fields={};
 const main={addEventListener(name,fn){listeners["main."+name]=fn;},removeEventListener(){}};
 const dialog={open:false,innerHTML:'',setAttribute(){},addEventListener(name,fn){listeners['dialog.'+name]=fn;},querySelector(id){return fields[id]??={value:'',hidden:true,disabled:false,focus(){}};},showModal(){this.open=true;},close(){this.open=false;},remove(){}};
 const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],addEventListener(){},dispatchEvent(){},querySelector:()=>main,createElement:()=>dialog,body:{append(){}}};
 const context=vm.createContext({document,Intl,Date,JSON,console,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},EfantasCapability:{fromSearch:()=>null}});
 for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','feedback.js','capability.js','api-data.js','monitor.js','search-insights.js','search-options.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
 const bridge={submit:raw=>calls.push(['submit',JSON.parse(raw)]),refresh:()=>calls.push(['refresh']),stateChanged:{connect:fn=>listeners.state=fn,disconnect(){}}};
 const preferences={get:(_key,fallback)=>fallback,set:(...args)=>calls.push(['set',...args])};
 return {context,locale:context.EfantasLocale,api:context.EfantasApi,monitor:context.EfantasMonitor,insights:context.EfantasSearchInsights,options:context.EfantasSearchOptions,feedback:context.EfantasFeedback,bridge,preferences,calls,listeners,dialog};
}
const normalized=(h,events)=>h.api.normalize({cams:{}},{search:{status:'running',query_id:'q',request:koFixtures.shared.request},events});
test('monitor states use current locale without changing freshness or permissions',()=>{
 const h=harness(),state={supported:true,status:'ready',camera:koFixtures.monitor_states_use_current_locale_without_changing.camera,cams:{[koFixtures.monitor_states_use_current_locale_without_changing.key]:{frame_age:1,pipeline:{fps:2,rx_fps:5}}},receivedAt:Date.now(),image:'',search:{status:'running'}},before=JSON.stringify(state);
 for(const language of ['ko','en','ko']){
  h.locale.setLanguage(language);const o=h.monitor.observation(state,state.receivedAt),html=h.monitor.render(state);
  assert.equal(o.tone,'running');assert.equal(o.seconds,1);assert.ok(html.includes(koFixtures.monitor_states_use_current_locale_without_changing.includes_text));assert.ok(html.includes('data-key="monitor-panel"'));
  assert.match(html,language==='en'?/Receiving video/:new RegExp(koFixtures.monitor_states_use_current_locale_without_changing.pattern));
 }
 h.locale.setLanguage('en');assert.match(h.monitor.render({...state,imageError:true}),/Video reception failed/);assert.equal(h.monitor.observation({...state,cams:{}},state.receivedAt).tone,'unknown');
 assert.equal(JSON.stringify(state),before);assert.deepEqual(h.calls,[]);
});
test('score zero, missing score, target and replay explanations keep their meanings',()=>{
 const h=harness();h.locale.setLanguage('en');
 assert.equal(h.api.scoreInfo({scoreKind:'detection',score:0}).value,'0.00');assert.equal(h.api.scoreInfo({scoreKind:'attribute'}).value,'No score');
 assert.match(h.api.scoreInfo({scoreKind:'attribute'}).explanation,/not the probability/);assert.match(h.api.scoreInfo({scoreKind:'future'}).explanation,/not assumed/);
 const rows=h.api.targetInfo({targetType:koFixtures.score_zero_missing_score_target_and_replay.target_type,relation:{type:koFixtures.score_zero_missing_score_target_and_replay.type,subject:koFixtures.score_zero_missing_score_target_and_replay.subject,object:koFixtures.score_zero_missing_score_target_and_replay.object}});assert.equal(rows[0][0],'Target type');assert.equal(rows[0][1],koFixtures.score_zero_missing_score_target_and_replay.expected);
 assert.equal(h.api.deliveryInfo({delivery:{replayed:true}}).label,'Delayed alert');assert.equal(h.api.deliveryInfo({delivery:{replayed:false}}),null);assert.deepEqual(h.calls,[]);
});
test('cached event fallbacks translate while identical server text and original snapshot fields stay raw',()=>{
 const h=harness(),rows=normalized(h,[{id:1},{id:2,description:koFixtures.cached_event_fallbacks_translate_while_identical_server.description,report:koFixtures.cached_event_fallbacks_translate_while_identical_server.report},{id:3,attributes:{missing:{},provided:{label:koFixtures.cached_event_fallbacks_translate_while_identical_server.label}}}]),before=JSON.stringify(rows);
 assert.equal(h.api.eventText(rows.events.find(e=>e.id==='1'),'title'),koFixtures.cached_event_fallbacks_translate_while_identical_server.expected);h.locale.setLanguage('en');
 const a=rows.events.find(e=>e.id==='1'),b=rows.events.find(e=>e.id==='2'),c=rows.events.find(e=>e.id==='3');
 assert.equal(h.api.eventText(a,'title'),'Detection candidate');assert.equal(h.api.eventText(a,'note'),'The server did not provide scene notes.');
 assert.equal(h.api.eventText(b,'title'),koFixtures.cached_event_fallbacks_translate_while_identical_server.expected);assert.equal(h.api.eventText(b,'note'),koFixtures.cached_event_fallbacks_translate_while_identical_server.expected_2);
 assert.equal(h.api.eventText(c,'attributes')[0][1],'Not provided');assert.equal(h.api.eventText(c,'attributes')[1][1],koFixtures.cached_event_fallbacks_translate_while_identical_server.expected_3);assert.match(h.api.eventText(c,'title'),new RegExp(koFixtures.cached_event_fallbacks_translate_while_identical_server.pattern));
 assert.equal(JSON.stringify(rows),before);h.locale.setLanguage('ko');assert.equal(h.api.eventText(a,'title'),a.title);assert.deepEqual(h.calls,[]);
});
test('report limits, replay omission, pending state and raw report content are distinguished',()=>{
 const h=harness();const rows=normalized(h,['capped','off','replayed_no_report','pending','stale'].map((status,i)=>({id:i+1,report_status:status,report:status==='capped'||status==='off'?koFixtures.report_limits_replay_omission_pending_state_and.report_text:''}))).events,before=JSON.stringify(rows);h.locale.setLanguage('en');
 assert.match(h.api.eventText(rows.find(e=>e.reportStatus==='capped'),'note'),new RegExp(koFixtures.report_limits_replay_omission_pending_state_and.pattern));
 assert.match(h.api.eventText(rows.find(e=>e.reportStatus==='off'),'note'),new RegExp(koFixtures.report_limits_replay_omission_pending_state_and.pattern_2));
 assert.match(h.api.eventText(rows.find(e=>e.reportStatus==='replayed_no_report'),'note'),/skipped.*reconnection/);
 assert.equal(h.api.eventText(rows.find(e=>e.reportStatus==='pending'),'note'),'The server is preparing a report.');
 assert.match(h.api.eventText(rows.find(e=>e.reportStatus==='stale'),'note'),/earlier query/);assert.equal(JSON.stringify(rows),before);
});
test('negated conditions localize as presentation and never rewrite target or gating data',()=>{
 const h=harness(),e=normalized(h,[{id:1,attributes:{hat:{label:koFixtures.negated_conditions_localize_as_presentation_and_never.label,target:koFixtures.negated_conditions_localize_as_presentation_and_never.target,negate:true},_head_visible:{label:'yes',gate:true}},gates:{head_visible:true}}]).events[0],before=JSON.stringify(e);
 h.locale.setLanguage('en');assert.equal(h.api.eventText(e,'conditions')[0][1],koFixtures.negated_conditions_localize_as_presentation_and_never.expected);assert.equal(e.conditions[0][1],koFixtures.negated_conditions_localize_as_presentation_and_never.expected_2);
 const html=h.insights.conditionGroups([{name:'hat',target:koFixtures.negated_conditions_localize_as_presentation_and_never.target,negate:true},{name:'_head_visible',gate:true}]);assert.match(html,new RegExp(koFixtures.negated_conditions_localize_as_presentation_and_never.pattern));assert.match(html,/Checks before assessment/);assert.doesNotMatch(html,/<li>_head_visible/);assert.equal(JSON.stringify(e),before);
});
test('cached calibration and cost labels switch without changing raw messages or command eligibility',()=>{
 const h=harness(),raw=koFixtures.cached_calibration_and_cost_labels_switch_without.raw,state={connected:true,can_calibrate:true,search_status:'running',calibration:{status:'ready',value:{mode:'auto',calibration:{status:'proposed',message:raw,changes:[koFixtures.cached_calibration_and_cost_labels_switch_without.changes_text],verification:{current:{fp:8,tp:5},proposed:{fp:2,tp:5}}}}},summaries:{status:'ready',value:{every_min:15,summaries:[]}},routing:{value:{routing:{report:{model:koFixtures.cached_calibration_and_cost_labels_switch_without.model,source:'default'}}}},usage:{value:{today_cost_usd:0,days:{today:{cost_usd:0,by_purpose:{report:{[koFixtures.cached_calibration_and_cost_labels_switch_without.key]:{calls:2,cost_usd:0,unpriced_calls:2}}}}}}}},before=JSON.stringify(state);
 h.locale.setLanguage('en');const en=h.insights.calibration(state);assert.match(en,/Changes are ready to review/);assert.match(en,new RegExp(koFixtures.cached_calibration_and_cost_labels_switch_without.pattern));assert.match(en,/8 → 2/);assert.match(en,/not measure overall accuracy or recall/);assert.match(en,/data-insight="apply">/);assert.match(h.insights.calibration({...state,busy:true}),/data-insight="apply" disabled/);
 assert.match(h.insights.summaries(state),/every 15 minutes/);const costs=h.insights.settings(state);assert.match(costs,/app chat costs/);assert.match(costs,/Unpriced calls/);assert.match(costs,new RegExp(koFixtures.cached_calibration_and_cost_labels_switch_without.pattern_2));h.locale.setLanguage('ko');assert.match(h.insights.calibration(state),new RegExp(koFixtures.cached_calibration_and_cost_labels_switch_without.pattern_3));assert.equal(JSON.stringify(state),before);assert.deepEqual(h.calls,[]);
});
test('search option fields retain values and locks across locale changes',()=>{
 const h=harness(),options={report_max_per_hour:0,summary_every_min:15,calibrate:'propose',exclude_self_body:.1},before=JSON.stringify(options);
 for(const language of ['ko','en','ko']){
  h.locale.setLanguage(language);const html=h.options.render(options,true);assert.match(html,/data-search-option="report_max_per_hour" value="0"/);assert.match(html,/value="propose" selected/);assert.match(html,/data-preserve-open/);assert.match(html,/min="0"/);assert.match(html,language==='en'?/Advanced search options/:new RegExp(koFixtures.search_option_fields_retain_values_and_locks.pattern));
 }
 assert.equal(JSON.stringify(options),before);assert.deepEqual(h.calls,[]);
});
test('feedback status retranslation does not resubmit or change the default author or raw record',()=>{
 const h=harness(),event=normalized(h,[{id:7,description:koFixtures.feedback_status_retranslation_does_not_resubmit_or.description,origin:{session:null},feedback:{verdict:'unsure',by:koFixtures.feedback_status_retranslation_does_not_resubmit_or.by,reason:koFixtures.feedback_status_retranslation_does_not_resubmit_or.reason,at:koFixtures.feedback_status_retranslation_does_not_resubmit_or.at}}]).events[0],snapshot={connected:true,events:[event]},ui=h.feedback.create(h.bridge,h.preferences,()=>snapshot,()=>{});
 h.locale.setLanguage('en');const html=ui.quick(event);assert.match(html,/Correct/);assert.match(html,/Incorrect/);assert.match(h.feedback.record(event,true),new RegExp(koFixtures.feedback_status_retranslation_does_not_resubmit_or.pattern));
 assert.deepEqual(h.calls,[]);
 h.listeners['main.click']({target:{closest:()=>({dataset:{action:'feedback-quick',id:'7',verdict:'true_positive'}})},stopPropagation(){}});
 assert.equal(h.calls.length,1);assert.equal(h.calls[0][1].by,koFixtures.feedback_status_retranslation_does_not_resubmit_or.expected);assert.equal(h.calls[0][1].verdict,'true_positive');assert.match(ui.quick(event),/Saving alert assessment/);
 h.locale.setLanguage('ko');assert.match(ui.quick(event),new RegExp(koFixtures.feedback_status_retranslation_does_not_resubmit_or.pattern_2));h.locale.setLanguage('en');assert.match(ui.quick(event),/Saving alert assessment/);assert.equal(h.calls.length,1);assert.equal(event.feedback.by,koFixtures.feedback_status_retranslation_does_not_resubmit_or.expected_2);ui.destroy();
});
test('report notes include the raw report once when locale or a catalog entry is missing',()=>{
 const h=harness(),rows=normalized(h,['capped','off'].map((status,i)=>({id:i+1,report_status:status,report:'RAW <report>'}))).events;
 h.context.EfantasLocale=undefined;
 for(const event of rows)assert.equal(h.api.eventText(event,'note'),event.note);
 h.context.EfantasLocale=h.locale;h.locale.setLanguage('en');
 for(const status of ['capped','off']){
  const key='device_event.note.'+status,entry=h.context.EfantasLocaleCatalog.messages[key];delete h.context.EfantasLocaleCatalog.messages[key];
  const event=rows.find(e=>e.reportStatus===status);assert.equal(h.api.eventText(event,'note'),event.note);h.context.EfantasLocaleCatalog.messages[key]=entry;
 }
});
test('fixed legacy renderer keys exist in the shared shipped catalog',()=>{
 const h=harness(),messages=h.context.EfantasLocaleCatalog.messages;
 for(const file of ['api-view.js','api-data.js','monitor.js','search-insights.js','search-options.js','feedback.js']){
  const source=fs.readFileSync(path.join(desktop,file),'utf8');
  for(const match of source.matchAll(/\btr\((['"])([^'"\n]+)\1/g))assert.ok(Object.hasOwn(messages,match[2]),`${file}: ${match[2]}`);
 }
});
