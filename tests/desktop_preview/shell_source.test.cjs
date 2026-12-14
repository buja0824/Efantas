
const koFixtures = require('./fixtures/ko/shell_source.test.json');
const fs=require('fs'),vm=require('vm'),path=require('path');
const {test}=require('node:test'),assert=require('node:assert/strict');
const dir=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
function host(language='ko'){
const h=vm.createContext({Intl,MutationObserver:class{observe(){}},Event:class{constructor(type){this.type=type;}},setTimeout,clearTimeout,fetch(){throw Error('Offline UI only');},document:{documentElement:{lang:'ko'},querySelectorAll:()=>[],dispatchEvent(){},addEventListener(){}}});
for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','workbench-status.js','workspace.js','workbench.js','feature-hub.js','workflow-guide.js','role-steps.js','first-setup.js','preview-data.js']){
 const source=fs.readFileSync(dir+'/'+file,'utf8');vm.runInContext(source,h,{filename:file});}
h.EfantasLocale.setLanguage(language);return h;}
function sampleRendering(root,source,initial){
const state=JSON.parse(JSON.stringify(initial)),ui={snapshot:state,guide:true,draft:{cameraId:'sample-cam-1',request:'Find white SUVs',max_persons:5},filter:'all',cameraFilter:'all',query:'',selected:null};
const start=source.indexOf('  const paths ='),end=source.indexOf('  function render(');if(start<0||end<start)throw Error('Missing isolated sample renderer boundary');
let chunk=source.slice(start,end);if(!chunk.includes('const escape ='))chunk=source.match(/^  const escape = .*$/m)[0]+'\n'+chunk;
const target=vm.createContext({EfantasLocale:root.EfantasLocale,ui,document:{querySelectorAll:()=>[]},window:{EfantasWorkspace:root.EfantasWorkspace},console});
vm.runInContext("const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;\n"+chunk+'\nglobalThis.sample={renderHome,renderSearch,renderResults};',target);
const rows={};for(const connected of [true,false]){state.connected=connected;for(const page of ['Home','Search','Results'])rows['sample-render.'+page+'.'+connected]=target.sample['render'+page]();}
state.task=null;rows['sample-render.empty-task']=target.sample.renderSearch();state.events=[];rows['sample-render.empty-results']=target.sample.renderResults();
return rows;
}
function capture(h){
 const rows={};for(const role of ['beginner','general','developer','researcher']){
 rows['catalog.'+role]=h.EfantasWorkbench.renderCatalog('',role);
 rows['home.'+role]=h.EfantasWorkbench.renderHome({mode:role});
 for(const route of ['photo-tasks','models','configuration','tasks','experiments'])rows['steps.'+role+'.'+route]=h.EfantasRoleSteps.steps(role,route);
 }
 rows.activity=h.EfantasWorkbench.renderActivity({photo:{connection:'ready',runs:[{run_id:'safe-run',state:'running'}],session:{session_id:'safe-session',state:'stalled'}},legacy:{connected:true,task:{status:'running'}}});
 rows.evidence=h.EfantasWorkspace.evidence({id:'event',queryId:'query',cameraId:'sample-cam-1',timestamp:'2026-11-05T00:00:00Z',sample:true,scoreKind:'attribute'});
 rows.preparation=h.EfantasFirstSetup.render({status:'ready',items:[{id:'detector',title:'Test detector',required:true,state:'missing',model:{license:'unknown',commercial_use:'unknown'}}]});
 rows.sample=h.EfantasPreview.createProvider({now:()=>0}).snapshot();
 for(const feature of h.EfantasWorkbench.catalog())rows['context.'+feature.route]=h.EfantasFeatureHub.context(feature.route);
 Object.assign(rows,sampleRendering(h,fs.readFileSync(path.join(dir,'desktop.js'),'utf8'),rows.sample));
 rows.routes=Object.fromEntries(h.EfantasWorkspace.routeIds.map(id=>[id,h.EfantasWorkspace.label(id)]));
 return JSON.parse(JSON.stringify(rows));}

const baseline=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/ko/shell_baseline.json'),'utf8'));
const current=capture(host());
for(const [name,expected]of Object.entries(baseline.snapshots))test('Korean visible shell remains identical: '+name,()=>assert.deepEqual(current[name],expected));

test('engine and group IDs stay stable across all roles and languages',()=>{
 for(const language of ['ko','en']){
  const h=host(language),features=h.EfantasWorkbench.catalog();
  assert.equal(features.length,22);
  for(const feature of features){assert.match(feature.engine,/^[a-z]+$/);assert.match(feature.group,/^[a-z]+$/);}
  assert.equal(features.find(row=>row.route==='analysis-results').engine,'analysis');
  assert.equal(features.find(row=>row.route==='results').engine,'device');
  for(const role of ['beginner','general','developer','researcher']){
   const html=h.EfantasWorkbench.renderCatalog('',role);assert.equal((html.match(/class="wb-feature-group"/g)||[]).length,4);
   assert.equal((html.match(/class="wb-feature"/g)||[]).length,22);
  }
 }
});
test('Korean and English search aliases work in either UI language without writes',()=>{
 for(const language of ['ko','en']){
  const h=host(language),before=h.EfantasLocale.language();
  for(const phrase of [koFixtures.korean_and_english_search_aliases_work_in.text,koFixtures.korean_and_english_search_aliases_work_in.text_2,'screen','camera'])assert.ok(h.EfantasWorkbench.searchFeatures(phrase).some(row=>row.route==='photo-tasks'),language+phrase);
  for(const phrase of [koFixtures.korean_and_english_search_aliases_work_in.text_3,'mosaic','blur'])assert.ok(h.EfantasFeatureHub.searchCommands(phrase).some(row=>JSON.stringify(row).includes('face-blur')),language+phrase);
  assert.equal(h.EfantasLocale.language(),before);
 }
});
test('guidance uses stable kinds while the visible badge follows the selected language',()=>{
 for(const language of ['ko','en']){
  const h=host(language),g=h.EfantasWorkflowGuide;
  for(const [options,kind]of [[{connected:false},'required'],[{connected:true,enabled:true,state:{active:true}},'working'],[{connected:true,enabled:true,state:{phase:'error'}},'check'],[{connected:true,enabled:true,state:{phase:'running'}},'optional']]){
   const value=g.assess(options);assert.equal(value.kind,kind);
   const html=g.panel(value);assert.ok(html.includes('data-kind="'+kind+'"'));assert.ok(html.includes(h.EfantasLocale.t('workflow.guide.kind.'+kind)));
  }
 }
});
test('English sample requests select the matching prepared sample without analysis calls',()=>{
 const h=host('en'),scheduled=[];const provider=h.EfantasPreview.createProvider({now:()=>0,scheduler:{setTimeout(fn){scheduled.push(fn);return scheduled.length;},clearTimeout(){}}});
 provider.start({request:'Find white SUVs',cameraId:'sample-cam-1'});for(const fn of scheduled)fn();
 const result=provider.snapshot();assert.equal(result.events[0].kind,'vehicle');assert.equal(result.events[0].sample,true);assert.equal(result.events[0].request,'Find white SUVs');
 assert.match(result.events[0].note,/not an actual analysis/);assert.equal(result.task.status,'running');provider.destroy();
});
test('assigned shell source keeps Korean copy in language data',()=>{
 for(const file of ['workbench','feature-hub','workbench-shell','workbench-menus','workbench-status','workspace','workflow','workflow-guide','role-steps','desktop','panel-layout','first-setup','welcome','app-settings','action-notice','assistant-guide','preview-data'])assert.doesNotMatch(fs.readFileSync(path.join(dir,file+'.js'),'utf8'),new RegExp(koFixtures.assigned_shell_source_keeps_korean_copy_in.pattern),file);
});

test('engine labels remain searchable after stable ID migration',()=>{
 for(const language of ['ko','en']){
  const h=host(language);const expected=h.EfantasWorkbench.catalog().filter(row=>row.engine==='analysis').map(row=>row.route);
  for(const term of [koFixtures.engine_labels_remain_searchable_after_stable_id.text,'Common analysis']){
   const actual=h.EfantasFeatureHub.search(term).map(row=>row.route);for(const route of expected)assert.ok(actual.includes(route),language+':'+term+':'+route);
  }
 }
});

test('new shell language data contains text rather than executable interface markup',()=>{
 const h=host();let checked=0;
 for(const [key,values]of Object.entries(h.EfantasLocaleCatalog.messages))if(key.startsWith('p2.shell.')){
  for(const text of Object.values(values))assert.doesNotMatch(text,/<\/?[a-z][^>]*>|data-action=|data-route=|class=/i,key);checked++;
 }
 assert.ok(checked>=267);
});
test('translated sample labels cannot inject controls or change fixed action IDs',()=>{
 const h=host(),source=fs.readFileSync(path.join(dir,'desktop.js'),'utf8'),sample=baseline.snapshots.sample;
 const before=sampleRendering(h,source,sample),payload='<button data-action="unexpected">Translated label</button>';
 for(const [key,entry]of Object.entries(h.EfantasLocaleCatalog.messages))if(/^p2\.shell\.(desktop|workspace)\..*\.text[0-9]+$/.test(key))entry.ko=payload;
 const after=sampleRendering(h,source,sample);
 const actions=html=>[...html.matchAll(/data-action="([^"]*)"/g)].map(row=>row[1]);
 for(const [name,html]of Object.entries(after)){
  assert.ok(html.includes('&lt;button'),name);assert.ok(!html.includes(payload),name);
  assert.deepEqual(actions(html),actions(before[name]),name);
 }
 const evidence=h.EfantasWorkspace.evidence({id:'event',queryId:'query',sample:true});
 assert.ok(evidence.includes('&lt;button'));assert.ok(!evidence.includes(payload));
});
