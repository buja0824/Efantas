'use strict';
const koFixtures = require('./fixtures/ko/diagnostics_locale.test.json');
const test=require('node:test'), assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const stamp='2026-10-16T01:02:03Z';
const plain=value=>JSON.parse(JSON.stringify(value));
function harness() {
  const context=vm.createContext({console,Intl,Date,module:{exports:{}}});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','config-changes.js','configuration.js','operations.js','tasks.js','domains.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const calls=[],receivers={},prefs=new Map();
  const bridge={};
  for(const [signal,watch] of [['configReady','watchConfig'],['operationsReady','watchOperations'],['tasksReady','watchTasks'],['domainsReady','watchDomains']]){
    bridge[signal]={connect(fn){receivers[signal]=fn;},disconnect(){delete receivers[signal];}};
    bridge[watch]=value=>calls.push([watch,value]);
  }
  const configuration=context.EfantasConfiguration,operations=context.EfantasOperations,tasks=context.EfantasTasks,domains=context.EfantasDomains;
  const stores={configuration:configuration.createStore(bridge),operations:operations.createStore(bridge),tasks:tasks.createStore(bridge),domains:domains.createStore(bridge,{get:(k,v)=>prefs.get(k)??v,set:(k,v)=>{prefs.set(k,plain(v));calls.push(['preference',k,plain(v)]);}},'fixture-origin')};
  for(const store of Object.values(stores))store.setVisible(true);
  function send(name,data,status='ready'){
    const packet={status,data,receivedAt:stamp,deviceStatus:'ready'};
    if(name==='aux'||name==='policy'){packet.name=name;receivers.operationsReady(JSON.stringify(packet));}
    else receivers[{configuration:'configReady',tasks:'tasksReady',domains:'domainsReady'}[name]](JSON.stringify(packet));
  }
  function seed(){send('configuration',configData());send('aux',auxData());send('policy',policyData());send('tasks',taskData());send('domains',domainData());}
  function render(connected=true){return{
    configuration:configuration.render(stores.configuration.snapshot(),connected),
    operations:operations.render(stores.operations.snapshot(),{id:'query-1'},connected,{aux:true,policy:true}),
    tasks:tasks.render(stores.tasks.snapshot(),connected),
    domains:domains.render(stores.domains.snapshot(),connected,{id:'query-1'},true),
  };}
  return {context,locale:context.EfantasLocale,catalog:context.EfantasLocaleCatalog,configuration,operations,tasks,domains,changes:context.EfantasConfigChanges,stores,calls,prefs,send,seed,render,snapshots:()=>plain(Object.fromEntries(Object.entries(stores).map(([k,s])=>[k,s.snapshot()]))) };
}
function configData(){return{requested:{chain:['detect'],layers:{detect:{card_id:'local:detector',engine:'current.engine',enabled:false}},revision:'rev-1',query_id:'query-1',aux_mode:'auto'},
  applied:{manifest_on_device:['detect'],manifest_synced:true,revision:'rev-1',revision_at:'device-time',runner_state:'running',runner_state_observed_at:'observation-time',runner_stale:false,restart_needed:false,
    runner:{config_rev:'rev-1',query_id:'query-1',aux_mode:'auto',started_at:'start-time',generation:0,channels:[]}},
  revertible:[{layer:'detect',engine:'previous.engine',card_id:'local:previous',current:{card_id:'local:detector',engine:'current.engine'},was:'replaced',at:'history-time',candidate_token:'revert-token',expected_revision:'rev-1',
    changes:{layer:{enabled:{before:false,after:true},when:{before:null,after:'raw-condition'}},chain:{before:['detect'],after:['detect','review']}}}]};}
function auxData(){return{configured:true,enabled:true,compound:true,runner_mode:'auto',query_id:'query-1',generation:0,search_status:'running',at:'server-time',control_scope:'all_groups',
  requested:{runner_mode:'auto',enabled:true},applied:{runner_mode:'auto',query_id:'query-1',started_at:'start-time',channels:['camera-1']},in_sync:true,
  attached:{candidate_id:'candidate-1',approved_by:'approver',tau:0,delta:0,valid_s:5,variant:'context',combine_policy:'keep_raw',prompt_set:'prompt-set',attached_at:'attach-time'},
  candidate:{configured:true,ok:false,error:'FileNotFoundError: /private-do-not-display/missing.json'},
  groups:{identity:{group:'identity',subject:'person',enabled:true,labels:['yes','no'],candidate_id:'candidate-1',used_for:'future-purpose',source:'raw-source',tau:0,delta:0,valid_s:5}}};}
function policyData(){return{active:true,query_id:'query-1',generation:0,search_status:'running',at:'server-time',policy:{priority:['size','future-key'],object_class_order:['vehicle']},cooldown_s:0,keys:{size:'Server-defined description'},default:{priority:[],object_class_order:[]}};}
function task(id,state='waiting_human',extra={}){return{kind:'train',id,title:'Fixture task',state,human_wait:state==='waiting_human',cancellable:false,phase:'review_pending',started_at:'start-time',finished_at:null,error:null,result:null,detail:{},...extra};}
function hold(extra={}){return{reason_codes:['needs_more_data'],reasons:['Server-defined hold reason'],next_actions:['Server-defined next action'],needs_other_data:['more-data'],label_fixable:[],resumable_by_labeling:false,gate_state:'insufficient',at:'hold-time',...extra};}
function taskData(){return{tasks:[task('execution','running',{kind:'execution',detail:{runs:'train'},phase:'requested'}),task('train-1','waiting_human',{detail:{hold:hold(),hold_history:[{released_by:'inputs_changed',reason:'New evaluation data',at:'release-time',changed:['truth_hash','split_plan_sha'],was:hold()}]}})]};}
function domainData(){return{default_domain:'traffic',domains:[{domain:'traffic',version:'1',display_name:{ko:'Raw domain name'},description:'Server-defined domain description',targets:{person:{display_name:{ko:'Raw target name'},detector_classes:['person'],groups:['clothes'],prompts:['a person']}},relations:{near:{subject:'person',object:'person'}},aux_groups:{identity:{subject:'person'}}}],invalid:[{file:'/private-path/invalid-domain.json'}],current:{query_id:'query-1',domain:'traffic',domain_version:'1'}};}
function englishOnly(html){assert.doesNotMatch(html,new RegExp(koFixtures.shared.pattern));assert.doesNotMatch(html,/undefined|\{(?:count|stage|shown|total|files)\}/);}

test('cached diagnostic panels switch KO and EN without changing selections, disclosures, filters or bridge traffic',()=>{
  const h=harness();h.seed();h.stores.configuration.details(true);h.stores.configuration.select('detect');h.stores.tasks.setDetails(true);h.stores.tasks.setHistoryDetails(true);h.stores.tasks.setExecutionDetails(true);h.stores.tasks.filter('Fixture','waiting_human');
  const before=h.snapshots(),calls=plain(h.calls),ko=h.render();
  assert.match(ko.configuration,new RegExp(koFixtures.cached_diagnostic_panels_switch_ko_and_en.pattern));assert.match(ko.tasks,new RegExp(koFixtures.cached_diagnostic_panels_switch_ko_and_en.pattern_2));assert.match(ko.operations,new RegExp(koFixtures.cached_diagnostic_panels_switch_ko_and_en.pattern_3));assert.match(ko.domains,new RegExp(koFixtures.cached_diagnostic_panels_switch_ko_and_en.pattern_4));
  h.locale.setLanguage('en');const en=h.render();for(const html of Object.values(en))englishOnly(html);
  assert.match(en.configuration,/Revert candidate for detect/);assert.match(en.configuration,/Expected changes before saving/);assert.match(en.configuration,/Startup generation<\/dt><dd>0/);
  assert.match(en.operations,/Candidate file not found/);assert.match(en.operations,/Attached auxiliary groups: 1/);assert.match(en.tasks,/Hold release history: 1 records/);assert.match(en.domains,/Files excluded due to invalid definitions \(1\): invalid-domain.json/);
  assert.deepEqual(h.snapshots(),before);assert.deepEqual(h.calls,calls);
  h.locale.setLanguage('ko');assert.deepEqual(h.render(),ko);assert.deepEqual(h.snapshots(),before);assert.deepEqual(h.calls,calls);
});

test('loading, unavailable, denied, offline and invalid receipts remain distinct in both languages and stale data never becomes live',()=>{
  const h=harness();h.locale.setLanguage('en');for(const html of Object.values(h.render()))englishOnly(html);
  h.seed();for(const status of ['loading','unsupported','denied','offline','invalid']){
    for(const name of ['configuration','aux','policy','tasks','domains'])h.send(name,{},status);
    const snapshots=h.snapshots();for(const html of Object.values(h.render())){englishOnly(html);assert.match(html,/Last successful receipt/);assert.match(html,/out of date/);}
    assert.deepEqual(h.snapshots(),snapshots);
  }
  h.seed();for(const html of Object.values(h.render(false))){englishOnly(html);assert.match(html,/Last successful receipt/);}
  assert.match(h.render(false).configuration,/Execution unconfirmed/);assert.doesNotMatch(h.render(false).configuration,/Confirmed running/);
});

test('configuration comparisons keep all assessment meanings, missing records and unfamiliar runner codes across locales',()=>{
  const h=harness();h.locale.setLanguage('en');
  const cases=[
    [d=>{},'Execution started with the requested configuration','same'],
    [d=>{d.applied.manifest_synced=false;},'conflicting fields','unknown'],
    [d=>{d.applied.revision='older';d.applied.manifest_synced=false;},'restart alone does not send','pending'],
    [d=>{d.applied.runner_state='stopped';},'Execution is stopped','pending'],
    [d=>{d.applied.runner_state='unknown';},'current running state is unknown','unknown'],
    [d=>{d.applied.runner_state='future-mode';},'Device-reported state: future-mode','unknown'],
    [d=>{d.applied.runner.config_rev='older';},'startup records','pending'],
    [d=>{delete d.applied.revision;delete d.applied.runner.config_rev;d.applied.manifest_on_device=null;},'Not enough records','unknown'],
  ];
  for(const[change,expected,kind]of cases){const data=configData();change(data);h.send('configuration',data);const normalized=h.stores.configuration.snapshot().value, before=plain(normalized);const html=h.render().configuration;englishOnly(html);assert.ok(html.includes(expected),expected);assert.equal(h.configuration.assessment(normalized,true).kind,kind);h.locale.setLanguage('ko');assert.equal(h.configuration.assessment(normalized,true).kind,kind);h.locale.setLanguage('en');assert.deepEqual(plain(normalized),before);}
  for(const history of [undefined,null,[],[{}]]){const data=configData();if(history===undefined)delete data.revertible;else data.revertible=history;h.send('configuration',data);englishOnly(h.render().configuration);}
});

test('auxiliary candidate errors retain path-free reason keys and translate cached app reasons without rewriting server metadata',()=>{
  const h=harness();h.seed();h.locale.setLanguage('en');
  const errors=[['FileNotFoundError: /private-do-not-display/model.json','Candidate file not found.'],['PermissionError: /private-do-not-display/model.json','No permission to read'],[koFixtures.auxiliary_candidate_errors_retain_path_free_reason.errors_text,'has no approval record'],['JSONDecodeError: /private-do-not-display/model.json','file format or contents'],['Exception: /private-do-not-display/model.json','could not verify']];
  for(const[error,expected]of errors){const data=auxData();data.candidate.error=error;h.send('aux',data);const before=h.snapshots();assert.match(h.stores.operations.snapshot().aux.value.candidate.appReasonKey,/^device_operations\./);const html=h.render().operations;englishOnly(html);assert.ok(html.includes(expected),expected);assert.doesNotMatch(JSON.stringify(before),/private-do-not-display/);h.locale.setLanguage('ko');h.render();h.locale.setLanguage('en');assert.deepEqual(h.snapshots(),before);}
  for(const change of [d=>{delete d.groups;d.compound=false;},d=>{delete d.groups;d.attached=null;},d=>{d.groups={};},d=>{d.enabled=false;d.runner_mode='off';d.requested={runner_mode:'off',enabled:false};},d=>{d.runner_mode='future-mode';d.requested={runner_mode:'future-mode',enabled:true};},d=>{d.applied=null;},d=>{d.applied.runner_mode='off';},d=>{d.applied.query_id='older-query';},d=>{d.in_sync=null;}]){const data=auxData();change(data);h.send('aux',data);englishOnly(h.render().operations);}
});

test('task enum labels and hold guidance are localized at rendering while phases, counts and result state remain unchanged',()=>{
  const h=harness();h.seed();h.locale.setLanguage('en');
  for(const state of ['idle','running','waiting_human','done','failed','cancelled','future-state'])for(const phase of ['requested','collecting','pulled','review_pending','training','evaluating','candidate_ready','approved','attached','monitoring','future-phase']){
    const data={tasks:[task('train-1',state,{phase,detail:{hold:hold()}})]};h.send('tasks',data);const snapshot=h.stores.tasks.snapshot(),before=plain(snapshot),counts=plain(h.tasks.counts(snapshot.value));englishOnly(h.render().tasks);h.locale.setLanguage('ko');h.render();h.locale.setLanguage('en');assert.deepEqual(h.stores.tasks.snapshot(),snapshot);assert.deepEqual(plain(snapshot),before);assert.deepEqual(plain(h.tasks.counts(snapshot.value)),counts);
  }
  for(const detail of [{},{hold:null},{hold:'invalid'},{hold:hold({needs_other_data:[],resumable_by_labeling:true})},{hold:hold({needs_other_data:[],resumable_by_labeling:false})},{hold:hold({needs_other_data:[],resumable_by_labeling:null})},{hold:hold({gate_state:'fail',reasons:[]})},{hold_history:null},{hold_history:[]},{hold_history:[null]},{hold_history:[{released_by:'advance --yes',reason:null,was:hold(),changed:[]}]}]){h.send('tasks',{tasks:[task('train-1','waiting_human',{detail})]});englishOnly(h.render().tasks);}
});

test('domain draft validation, legacy defaults and raw domain definitions remain independent of presentation language',()=>{
  const h=harness();h.seed();h.locale.setLanguage('en');const selected=plain(h.stores.domains.snapshot().selected),params=plain(h.stores.domains.choice(true).params);
  assert.deepEqual(params,{domain:'traffic',domain_version:'1'});h.send('domains',domainData(),'unsupported');assert.equal(h.stores.domains.choice(true).ready,false);h.stores.domains.clear();assert.equal(h.stores.domains.choice(true).ready,true);assert.match(h.stores.domains.choice(true).label,/domain catalog unsupported/);
  h.send('domains',domainData());h.stores.domains.choose('traffic','1');const replacement=domainData();replacement.domains[0].version='2';h.send('domains',replacement);assert.equal(h.stores.domains.choice(true).ready,false);assert.deepEqual(plain(h.stores.domains.snapshot().selected),selected);assert.match(h.render().domains,/will not switch versions automatically/);
  for(const data of [{domains:[],invalid:[],current:null}, {...domainData(),current:{query_id:'query-1'}},{...domainData(),current:null}]){h.send('domains',data);englishOnly(h.render().domains);}
});

test('server Korean matching app wording, HTML-looking data, identifiers and error text are never translated or executed',()=>{
  const h=harness();h.seed();h.locale.setLanguage('en');
  const raw=koFixtures.server_korean_matching_app_wording_html_looking.raw,safe=koFixtures.server_korean_matching_app_wording_html_looking.safe;
  const configuration=configData();configuration.requested.layers.detect.card_id=raw;configuration.revertible[0].current.card_id=raw;configuration.revertible[0].changes=null;configuration.revertible[0].changes_error=raw;h.send('configuration',configuration);assert.ok(h.render().configuration.includes(safe));
  const aux=auxData();aux.attached.approved_by=raw;aux.groups.identity.used_for=raw;h.send('aux',aux);const policy=policyData();policy.keys.size=raw;h.send('policy',policy);assert.ok(h.render().operations.includes(safe));
  h.send('tasks',{tasks:[task('train-1','waiting_human',{title:raw,error:raw,detail:{hold:hold({reasons:[raw],next_actions:[raw]}),hold_history:[{released_by:raw,reason:raw,was:hold({reasons:[raw]})}]}})]});assert.ok(h.render().tasks.includes(safe));
  const domains=domainData();domains.domains[0].display_name.ko=raw;domains.domains[0].description=raw;domains.domains[0].targets.person.prompts=[raw];h.send('domains',domains);assert.ok(h.render().domains.includes(safe));
  for(const html of Object.values(h.render()))assert.doesNotMatch(html,/<img src=x/);
  const snapshots=h.snapshots(),calls=plain(h.calls);h.locale.setLanguage('ko');h.render();h.locale.setLanguage('en');h.render();assert.deepEqual(h.snapshots(),snapshots);assert.deepEqual(h.calls,calls);
});

test('configuration change receipts translate headings without translating JSON values, unknown fields, booleans or commands',()=>{
  const h=harness(),raw={layer:{enabled:{before:false,after:true},when:{before:null,after:koFixtures.configuration_change_receipts_translate_headings_without_translating.after},'future-field':{before:'<script>',after:'advance --yes'}},chain:{before:['detect'],after:['review','detect']}};
  const before=plain(raw);h.locale.setLanguage('en');
  for(const saved of [false,true]){const html=h.changes.render(raw,saved);assert.match(html,/future-field/);assert.match(html,new RegExp(koFixtures.configuration_change_receipts_translate_headings_without_translating.pattern));assert.match(html,/&lt;script&gt;/);assert.match(html,/advance --yes/);assert.match(html,/false/);assert.match(html,/true/);assert.match(html,/Chain order/);assert.doesNotMatch(html,new RegExp(koFixtures.configuration_change_receipts_translate_headings_without_translating.pattern_2));}
  assert.match(h.changes.render({},false),/format could not be verified/);assert.match(h.changes.render({layer:{},chain:null},false),/No layer settings or chain order changes/);assert.deepEqual(raw,before);
});
