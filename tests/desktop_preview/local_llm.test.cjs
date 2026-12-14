
const koFixtures = require('./fixtures/ko/local_llm.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ui=require('../../deploy/ops_web/static/desktop/local-llm.js');
const catalog=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/local_llm_catalog.json'),'utf8'));
// Catalog measurements are server-owned. Runtime state below is a synthetic UI fixture.
const model=(id='qwen3-14b',patch={})=>({...structuredClone(catalog.models.find(m=>m.id===id)),installed:false,active:false,fit:{verdict:'gpu',label:koFixtures.shared.label,need_vram_mb:10000,need_ram_mb:12000,cv_reserve_mb:4096,disk_need_mb:12000,disk_ok:true},...patch});
const overview=(patch={})=>({mode:'pc_local',install_supported:true,external_llm_configured:false,server:{instance_id:'fixture-server'},hardware:{os:'linux',arch:'x64',cpu_threads:16,ram_mb:64000,ram_available_mb:48000,disk_free_mb:100000,gpus:[{name:'Fixture Server GPU',vram_mb:24000,used_mb:3000,driver:'fixture-driver'}]},runtime:{installed:null,variant:'cuda-x64',download_mb:731,tag:'b11499',license:'MIT'},recommended:{id:'qwen3-14b',verdict:'gpu',why:koFixtures.shared.why},models:[model()],...patch});
const ready=(patch={})=>({connection:'ready',can_write:true,busy:false,unresolved:false,overview:overview(),job:null,command:null,receipt:null,result:null,can_cancel:false,cancel_requested:false,...patch});
function harness(patch={}){const calls=[],bridge={};for(const method of ['refresh','install','installVision','remove','cancelInstall','acknowledgeUnknown','watch'])bridge[method]=(...args)=>calls.push([method,...args]);const controller=ui.create(bridge);controller.accept(ready(patch));return {controller,calls,bridge,html:()=>controller.render()};}

test('rendering catalog and recommendation never starts installation or deletion',()=>{
  const h=harness();h.controller.render();h.controller.render();assert.deepEqual(h.calls,[]);assert.match(h.html(),new RegExp(koFixtures.rendering_catalog_and_recommendation_never_starts_installation.pattern));assert.match(h.html(),new RegExp(koFixtures.rendering_catalog_and_recommendation_never_starts_installation.pattern_2));assert.match(h.html(),/Fixture Server GPU/);assert.match(h.html(),new RegExp(koFixtures.rendering_catalog_and_recommendation_never_starts_installation.pattern_3));assert.match(h.html(),new RegExp(koFixtures.rendering_catalog_and_recommendation_never_starts_installation.pattern_4));
  h.controller.action('install','qwen3-14b');assert.deepEqual(h.calls,[['install','qwen3-14b']]);h.controller.action('install','unlisted');h.controller.action('install','auto');assert.equal(h.calls.length,1);
});

test('model cards use catalog size, license, quantization and exact measurement context',()=>{
  const m=model('qwen3-14b',{measured:{date:'fixture-date',device:'Fixture measurement GPU',interpret:{passed:15,total:15,avg_s:1.7},tokens_per_s:94.9}}),h=harness(),html=ui.renderModel(m,h.controller.snapshot());assert.match(html,/apache-2.0/);assert.match(html,/Q4_K_M/);assert.ok(html.includes(ui.mb(m.size_mb)));assert.match(html,/fixture-date/);assert.match(html,/Fixture measurement GPU/);assert.match(html,/15 \/ 15/);assert.match(html,new RegExp(koFixtures.model_cards_use_catalog_size_license_quantization.pattern));assert.match(html,new RegExp(koFixtures.model_cards_use_catalog_size_license_quantization.pattern_2));assert.match(h.html(),new RegExp(koFixtures.model_cards_use_catalog_size_license_quantization.pattern_3));
});

test('CPU cards use CPU measurements rather than presenting GPU scores as CPU results',()=>{
  const m=model('gemma-4-e4b',{fit:{verdict:'cpu',disk_ok:true,label:koFixtures.cpu_cards_use_cpu_measurements_rather_than.label},measured:{interpret:{passed:10,total:15},cpu:{date:'fixture-date',device:'Fixture measurement CPU',interpret:{passed:15,total:15,avg_s:26.4},tokens_per_s:14.5}}}),state=ready({overview:overview({models:[m]})});
  const html=ui.renderModel(m,state);assert.match(html,/15 \/ 15/);assert.match(html,new RegExp(koFixtures.cpu_cards_use_cpu_measurements_rather_than.pattern));assert.match(html,new RegExp(koFixtures.cpu_cards_use_cpu_measurements_rather_than.pattern_2));assert.match(html,new RegExp(koFixtures.cpu_cards_use_cpu_measurements_rather_than.pattern_3));assert.match(html,/Fixture measurement CPU/);
  delete m.measured.cpu;const absent=ui.renderModel(m,state);assert.match(absent,new RegExp(koFixtures.cpu_cards_use_cpu_measurements_rather_than.pattern_4));assert.match(absent,new RegExp(koFixtures.cpu_cards_use_cpu_measurements_rather_than.pattern_5));
});

test('too-big, insufficient disk, unknown fit, readonly and sample modes block mutations',()=>{
  for(const fit of [{verdict:'too_big',disk_ok:true},{verdict:'gpu',disk_ok:false},{verdict:'unknown',disk_ok:true}]){const m=model('qwen3-14b',{fit}),h=harness({overview:overview({models:[m]})});h.controller.action('install',m.id);assert.deepEqual(h.calls,[]);assert.equal(ui.canInstall(h.controller.snapshot(),m),false);}
  for(const patch of [{can_write:false},{busy:true},{unresolved:true},{connection:'error'},{overview:overview({mode:'sample'})},{overview:overview({install_supported:false})},{job:{kind:'deploy',running:true,title:koFixtures.too_big_insufficient_disk_unknown_fit_readonly.title}}]){const h=harness(patch);h.controller.action('install','qwen3-14b');assert.deepEqual(h.calls,[]);}
  assert.match(harness({overview:overview({mode:'sample'})}).html(),new RegExp(koFixtures.too_big_insufficient_disk_unknown_fit_readonly.pattern));
  assert.match(harness({job:{kind:'deploy',running:true,title:koFixtures.too_big_insufficient_disk_unknown_fit_readonly.title}}).html(),new RegExp(koFixtures.too_big_insufficient_disk_unknown_fit_readonly.pattern_2));
});

test('remote-device mode says installation changes request server, not embedded model',()=>{
  const html=harness({overview:overview({mode:'remote_device',external_llm_configured:true})}).html();assert.match(html,new RegExp(koFixtures.remote_device_mode_says_installation_changes_request.pattern));assert.match(html,new RegExp(koFixtures.remote_device_mode_says_installation_changes_request.pattern_2));assert.match(html,new RegExp(koFixtures.remote_device_mode_says_installation_changes_request.pattern_3));
});

test('installed unused models can be removed while active models cannot',()=>{
  const active=model('qwen3-14b',{installed:true,active:true}),unused=model('gemma-4-e4b',{installed:true,active:false}),h=harness({overview:overview({models:[active,unused]})});
  h.controller.action('remove',active.id);assert.deepEqual(h.calls,[]);h.controller.action('remove',unused.id);assert.deepEqual(h.calls,[['remove',unused.id]]);assert.match(h.html(),new RegExp(koFixtures.installed_unused_models_can_be_removed_while.pattern));
});

test('download and verify progress keep percent, throughput and ETA distinct',()=>{
  const html=ui.renderProgress(ready({job:{kind:'local_llm',running:true,stage:'download',progress:{stage:'download',label:'model.gguf',done_mb:1024,total_mb:2048,pct:50,rate_mb_s:12.5,eta_s:80}},can_cancel:true}));assert.match(html,/value="50"/);assert.match(html,new RegExp(koFixtures.download_and_verify_progress_keep_percent_throughput.pattern));assert.match(html,new RegExp(koFixtures.download_and_verify_progress_keep_percent_throughput.pattern_2));assert.match(html,new RegExp(koFixtures.download_and_verify_progress_keep_percent_throughput.pattern_3));assert.match(html,new RegExp(koFixtures.download_and_verify_progress_keep_percent_throughput.pattern_4));
  assert.match(ui.renderProgress(ready({job:{kind:'local_llm',running:true,stage:'download',progress:{stage:'verify',pct:120}}})),/value="100"/);
  const unknown=ui.renderProgress(ready({job:{kind:'local_llm',running:true,stage:'download',progress:{pct:null}}}));assert.match(unknown,/<progress max="100" aria-label=/);assert.doesNotMatch(unknown,/value="0"/);
});

test('old file progress does not mask restart or commit stages',()=>{
  const html=ui.renderProgress(ready({job:{kind:'local_llm',running:true,stage:'commit',progress:{stage:'verify',pct:100,label:'old file'}}}));assert.match(html,new RegExp(koFixtures.old_file_progress_does_not_mask_restart.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.old_file_progress_does_not_mask_restart.pattern_2));
});

test('cancel respects native permission, pending cancellation and current local job',()=>{
  const base={busy:true,job:{kind:'local_llm',running:true,stage:'download'},can_cancel:true},h=harness(base);h.controller.action('cancel');assert.deepEqual(h.calls,[['cancelInstall']]);
  for(const patch of [{can_cancel:false},{cancel_requested:true},{job:{kind:'other',running:true}},{job:{kind:'local_llm',running:false}},{job:{kind:'local_llm',running:true,cancel_requested:true}}]){h.controller.accept(ready({...base,...patch}));h.controller.action('cancel');assert.equal(h.calls.length,1);}
  h.controller.accept(ready({...base,cancel_requested:true}));assert.match(h.html(),new RegExp(koFixtures.cancel_respects_native_permission_pending_cancellation_and.pattern));assert.doesNotMatch(h.html(),new RegExp(koFixtures.cancel_respects_native_permission_pending_cancellation_and.pattern_2));
});

test('terminal receipt and quick checks are separate; done does not turn failed quick checks into success',()=>{
  const state=ready({receipt:{state:'done'},result:{model:'qwen3-14b',license:'apache-2.0',applied:{target:'pc_local',verified:{tokens_per_s:90}},quick_check:{passed:2,total:3,rows:[{text:koFixtures.terminal_receipt_and_quick_checks_are_separate.text,pass:true,seconds:1},{text:koFixtures.terminal_receipt_and_quick_checks_are_separate.text_2,pass:false,seconds:2,why:koFixtures.terminal_receipt_and_quick_checks_are_separate.why}]}}});
  const html=ui.renderResult(state);assert.match(html,new RegExp(koFixtures.terminal_receipt_and_quick_checks_are_separate.pattern));assert.match(html,/2 \/ 3/);assert.match(html,new RegExp(koFixtures.terminal_receipt_and_quick_checks_are_separate.pattern_2));assert.match(html,new RegExp(koFixtures.terminal_receipt_and_quick_checks_are_separate.pattern_3));assert.match(html,new RegExp(koFixtures.terminal_receipt_and_quick_checks_are_separate.pattern_4));assert.doesNotMatch(html,new RegExp(koFixtures.terminal_receipt_and_quick_checks_are_separate.pattern_5));
});

test('failed or cancelled commands distinguish structured rollback states',()=>{
  const failed=ready({receipt:{state:'failed',saved:'unknown',error:koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.error}});assert.equal(ui.rollbackState(failed),'unconfirmed');assert.match(ui.renderResult(failed),new RegExp(koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.pattern));assert.doesNotMatch(ui.renderResult(failed),new RegExp(koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.pattern_2));
  const restored=ready({receipt:{state:'cancelled',partial:{restored_previous:true}}});assert.equal(ui.rollbackState(restored),'confirmed');assert.match(ui.renderResult(restored),new RegExp(koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.pattern_3));
  const failedRestore=ready({receipt:{state:'failed',restored_previous:false,active_model:{configured:'next.gguf',running:'old.gguf',runtime_state:'ready'},failed_stage:'apply:restart',error_code:'runtime_failed'}});assert.equal(ui.rollbackState(failedRestore),'failed');assert.match(ui.renderResult(failedRestore),new RegExp(koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.pattern_4));
  for(const value of ['apply:restart','next.gguf','old.gguf','ready','runtime_failed'])assert.ok(ui.renderResult(failedRestore).includes(value));
  for(const [value,want,phrase] of [['not_needed','not_needed',koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.text],['no_previous','no_previous',koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.text_2],['unknown','unconfirmed',koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.text_3],[koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.text_4,'unconfirmed',koFixtures.failed_or_cancelled_commands_distinguish_structured_rollback.text_3]]){
    const state=ready({receipt:{state:'failed',partial:{restored_previous:value}}});assert.equal(ui.rollbackState(state),want);assert.ok(ui.renderResult(state).includes(phrase));
  }
});

test('compatibility appears beside interpretation with per-purpose failures and separate CPU scores',()=>{
  const measured={date:'fixture',device:'GPU fixture',interpret:{passed:15,total:15},compat:{date:'fixture-compat',passed:12,total:14,purposes:{query_compile:{passed:4,total:5,failures:[koFixtures.compatibility_appears_beside_interpretation_with_per_purpose.failures_text]},summary:{passed:0,total:1,failures:['<img onerror=x>']}}},cpu:{date:'fixture',device:'CPU fixture',interpret:{passed:11,total:15}}};
  const gpu=ui.renderModel(model('qwen3-14b',{measured}),ready());assert.match(gpu,/12 \/ 14/);assert.match(gpu,new RegExp(koFixtures.compatibility_appears_beside_interpretation_with_per_purpose.pattern));assert.match(gpu,new RegExp(koFixtures.compatibility_appears_beside_interpretation_with_per_purpose.pattern_2));assert.match(gpu,new RegExp(koFixtures.compatibility_appears_beside_interpretation_with_per_purpose.pattern_3));assert.doesNotMatch(gpu,/<img/);
  const cpu=ui.renderModel(model('qwen3-14b',{measured,fit:{verdict:'cpu',disk_ok:true}}),ready());
  const cpuSummary=cpu.split('<details')[0];assert.match(cpuSummary,/11 \/ 15/);assert.match(cpuSummary,new RegExp(koFixtures.compatibility_appears_beside_interpretation_with_per_purpose.pattern_4));assert.doesNotMatch(cpuSummary,/12 \/ 14|15 \/ 15/);
  assert.doesNotMatch(ui.compatibility({compat:{passed:20,total:14}},'CPU'),/20 \/ 14/);
});

test('CPU recommendation does not present the servers default benchmark score as a CPU result',()=>{
  const m=model('qwen3-14b',{fit:{verdict:'cpu',disk_ok:true}}),h=harness({overview:overview({models:[m],recommended:{id:m.id,why:koFixtures.cpu_recommendation_does_not_present_the_servers.why}})});
  const html=h.html(),intro=html.split(koFixtures.cpu_recommendation_does_not_present_the_servers.split_text)[1].split('<details')[0];
  assert.match(intro,new RegExp(koFixtures.cpu_recommendation_does_not_present_the_servers.pattern));assert.doesNotMatch(intro,/15\/15|14\/14/);assert.match(html,new RegExp(koFixtures.cpu_recommendation_does_not_present_the_servers.pattern_2));assert.match(html,new RegExp(koFixtures.cpu_recommendation_does_not_present_the_servers.pattern_3));
});

test('terminal cancellation hides stale progress and shows rejection reason',()=>{
  const state=ready({cancel_requested:true,job:{kind:'local_llm',running:true,cancel_requested:true,command_id:'test',stage:'download',progress:{pct:55}},receipt:{command_id:'test',state:'cancelled'},command:{command_id:'test'}});
  const html=ui.renderProgress(state);assert.match(html,new RegExp(koFixtures.terminal_cancellation_hides_stale_progress_and_shows.pattern));assert.doesNotMatch(html,new RegExp(koFixtures.terminal_cancellation_hides_stale_progress_and_shows.pattern_2));
  const rejected=ui.renderResult(ready({command:{kind:'remove'},receipt:{state:'rejected',reason:'target_mismatch'}}));assert.match(rejected,new RegExp(koFixtures.terminal_cancellation_hides_stale_progress_and_shows.pattern_3));assert.match(rejected,/target_mismatch/);assert.match(rejected,new RegExp(koFixtures.terminal_cancellation_hides_stale_progress_and_shows.pattern_4));
});

test('zero reclaimed disk is retained and hardlink semantics are explained',()=>{
  const html=ui.renderResult(ready({removal:{id:'old-model',freed_mb:0,links_removed:['model.gguf']}}));assert.match(html,/0 MB/);assert.match(html,new RegExp(koFixtures.zero_reclaimed_disk_is_retained_and_hardlink.pattern));assert.match(html,/model.gguf/);assert.doesNotMatch(html,new RegExp(koFixtures.zero_reclaimed_disk_is_retained_and_hardlink.pattern_2));
  assert.match(ui.renderResult(ready({removal:{id:'m',freed_mb:2048,links_removed:[]}})),/2 GB/);
});

test('unresolved operations block repeats and acknowledgement never calls an install API',()=>{
  const h=harness({unresolved:true});h.controller.action('install','qwen3-14b');h.controller.action('acknowledge');assert.deepEqual(h.calls,[['acknowledgeUnknown']]);assert.match(h.html(),new RegExp(koFixtures.unresolved_operations_block_repeats_and_acknowledgement_never.pattern));
  h.controller.accept(ready({unresolved:true,job:{kind:'local_llm',running:true}}));h.controller.action('acknowledge');assert.equal(h.calls.length,1);
});

test('malicious catalog, errors and log text stay escaped and no browser networking is used',()=>{
  const m=model('qwen3-14b',{title:'<img src=x onerror=x>',license:'<script>x</script>'}),h=harness({overview:overview({models:[m]}),error:{code:'<svg>',message:'<iframe>'},job:{kind:'local_llm',running:true},lines:[{t:'now',msg:'<img onerror=x>'}]});assert.doesNotMatch(h.html(),/<img|<script|<svg|<iframe/);assert.match(h.html(),/&lt;img/);
  const source=fs.readFileSync(path.join(__dirname,'../../deploy/ops_web/static/desktop/local-llm.js'),'utf8');assert.doesNotMatch(source,/\bfetch\s*\(|XMLHttpRequest|WebSocket|<select/);
});

test('watch subscribes once and disposes without issuing mutations',()=>{
  const h=harness(),subscriptions=[];h.bridge.stateChanged={connect:fn=>subscriptions.push(fn),disconnect:fn=>subscriptions.push(fn)};h.bridge.getState=callback=>callback(JSON.stringify(ready()));
  h.controller.watch(true);h.controller.watch(true);h.controller.watch(false);h.controller.watch(false);assert.deepEqual(h.calls,[['watch',true],['watch',false]]);assert.equal(subscriptions.length,1);h.controller.destroy();assert.equal(subscriptions.length,2);h.controller.action('install','qwen3-14b');assert.equal(h.calls.length,2);
});

const vision={supported:true,installed:false,file:'mmproj.gguf',size_mb:600,measured:{yes_precision:.918,n:680}};
test('vision files are separately prepared and never automatically installed',()=>{
 const m=model('qwen3-14b',{vision}),h=harness({overview:overview({models:[m]})});
 const html=h.html();assert.match(html,new RegExp(koFixtures.vision_files_are_separately_prepared_and_never.pattern));assert.match(html,new RegExp(koFixtures.vision_files_are_separately_prepared_and_never.pattern_2));assert.deepEqual(h.calls,[]);
 h.controller.action('vision',m.id);assert.deepEqual(h.calls,[['installVision',m.id]]);
});
test('vision install requires supported metadata and write permission',()=>{
 for(const vi of [undefined,{...vision,supported:false},{...vision,size_mb:NaN},{...vision,size_mb:0},{...vision,installed:'unknown'}]){
  const m=model('qwen3-14b',{vision:vi}),h=harness({overview:overview({models:[m]})});h.controller.action('vision',m.id);assert.deepEqual(h.calls,[]);
 }
 const h=harness({can_write:false,overview:overview({models:[model('qwen3-14b',{vision})]})});h.controller.action('vision','qwen3-14b');assert.deepEqual(h.calls,[]);
});
