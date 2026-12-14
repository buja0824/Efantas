'use strict';
const koFixtures = require('./fixtures/ko/analysis_source.test.json');
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const fixture=name=>structuredClone(responses[name].body.data);
function harness(){const root=vm.createContext({console,Intl});for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','capability.js','feedback.js','api-data.js','photo-tasks.js','task-documents.js','promotion.js','promotion-controls.js','experiments.js','operations.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});return root;}
const ko=(h,key)=>h.EfantasLocale.tFor('ko',key);
const unescape=text=>text.replace(/&#39;/g,"'").replace(/&quot;/g,'"').replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>');

test('readiness uses structural input kinds across language switches and preserves server evidence',()=>{
 const h=harness(),quality={confirmed:false,basis:'none',scope:'Raw <evidence> /video/opaque-id'};
 const before=JSON.stringify(quality);
 for(const lang of ['ko','en','ko']){h.EfantasLocale.setLanguage(lang);for(const kind of ['image','video']){
 const html=h.EfantasPhotoTasks.renderReadiness(null,quality,kind);
 const term=h.EfantasLocale.t('analysis.detail.'+(kind==='image'?'photo':'video'));
 assert.ok(unescape(html).includes(h.EfantasLocale.t('analysis.quality.input_unverified',{input:term})));
 assert.ok(html.includes('Raw &lt;evidence&gt; /video/opaque-id'));
 }}assert.equal(JSON.stringify(quality),before);
});

test('plan facts attach term help through stable row metadata in both languages',()=>{
 const h=harness(),plan=fixture('plans.video_appearances_color').plan,before=JSON.stringify(plan);
 for(const lang of ['ko','en']){h.EfantasLocale.setLanguage(lang);const html=h.EfantasPhotoTasks.renderPlan(plan,{});
 assert.ok(html.includes('data-help-id="analysis.plan.sample_fps"'));assert.ok(html.includes('data-help-id="analysis.plan.max_samples"'));
 assert.ok(unescape(html).includes(h.EfantasLocale.t('analysis.plan.sample_fps')));
 }assert.equal(JSON.stringify(plan),before);
});

test('module-level document labels update after language change without rewriting input documents',()=>{
 const h=harness(),doc=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../contracts/v0/examples/people.task.json'),'utf8'));
 doc.request='Opaque request <script>not executable</script>';const before=JSON.stringify(doc);
 const render=()=>h.EfantasTaskDocuments.renderDoc(doc,{kind:'example',synthetic:true,label:'fixture-id'},{structural_only:true,schema:doc.spec_version});
 const first=render();h.EfantasLocale.setLanguage('en');const second=render();h.EfantasLocale.setLanguage('ko');assert.equal(render(),first);
 assert.ok(second.includes('Synthetic example'));assert.ok(second.includes('Request details'));assert.notEqual(first,second);
 for(const html of [first,second]){assert.ok(html.includes('Opaque request &lt;script&gt;not executable&lt;/script&gt;'));assert.ok(html.includes('fixture-id'));}
 assert.equal(JSON.stringify(doc),before);
});

test('promotion field labels switch while approval payload and safeguards remain structural',()=>{
 const h=harness(),review=h.EfantasPromotion.normalize({card_id:'hf:fixture',revision:'r1',stage:'candidate',profile:{id:'profile',name:'Raw name',version:'1',domain:'fixture'},gate_g1:{state:'pass'}},'hf:fixture');
 const control=h.EfantasPromotionControls;assert.ok(control);
 const draft=control.initial(review);draft.by='Reviewer';const before=JSON.stringify(draft);
 const first=control.request(review,draft);h.EfantasLocale.setLanguage('en');const second=control.request(review,draft);
 assert.equal(JSON.stringify(first),JSON.stringify(second));assert.equal(JSON.stringify(draft),before);
 assert.equal(control.reason(review,{...draft,revision:'r0'}),'The card record changed. Select evidence again from the latest record.');
 h.EfantasLocale.setLanguage('ko');assert.notEqual(control.reason(review,{...draft,revision:'r0'}),'The card record changed. Select evidence again from the latest record.');
});

test('English fallback works without a locale service for previously unlocalized documents',()=>{
 const root=vm.createContext({console,Intl});vm.runInContext(fs.readFileSync(path.join(desktop,'task-documents.js'),'utf8'),root);
 const html=root.EfantasTaskDocuments.sourceNotice({kind:'example',synthetic:true,label:'opaque-source'});
 assert.ok(html.includes('Synthetic example'));assert.ok(html.includes('not an actual run result'));assert.ok(html.includes('opaque-source'));
});

test('new translations store text only and retain valid placeholders',()=>{
 const h=harness();for(const [id,rows]of Object.entries(h.EfantasLocaleCatalog.messages).filter(([id])=>id.startsWith('p2.analysis.'))){
 assert.equal(/[\uac00-\ud7a3]/.test(rows.en),false,id);assert.equal(/<\/?\w/.test(rows.en+rows.ko),false,id);
 const parameters=s=>[...s.matchAll(/\{([A-Za-z0-9_]+)\}/g)].map(m=>m[1]).sort();assert.deepEqual(parameters(rows.en),parameters(rows.ko),id);
 }
});

// Stored API snapshots are a compatibility format; localized UI uses metadata IDs.
test('API source snapshots stay language-independent while display copy follows the selected language',()=>{
 const h=harness(),home={cams:{}},state={search:{status:'running',query_id:'opaque-query'},events:[{id:1,query_id:'opaque-query',attributes:{hat:{target:'helmet',negate:true}},report_status:'pending'}]};
 const input=JSON.stringify([home,state]);h.EfantasLocale.setLanguage('ko');const korean=h.EfantasApi.normalize(home,state);
 h.EfantasLocale.setLanguage('en');const english=h.EfantasApi.normalize(home,state);
 assert.equal(JSON.stringify(korean),JSON.stringify(english));assert.equal(JSON.stringify([home,state]),input);
 assert.equal(english.task.status,'running');assert.equal(english.task.statusLabel,koFixtures.api_source_snapshots_stay_language_independent_while.expected);
 assert.equal(h.EfantasApi.eventText(english.events[0],'note'),'The server is preparing a report.');
 assert.notEqual(english.events[0].note,h.EfantasApi.eventText(english.events[0],'note'));
 assert.equal(english.events[0].conditions[0][1],koFixtures.api_source_snapshots_stay_language_independent_while.expected_2);
});
