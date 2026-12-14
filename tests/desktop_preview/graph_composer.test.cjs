
const koFixtures = require('./fixtures/ko/graph_composer.test.json');
// These assertions exercise the Korean UI with the same catalog used by the app.
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
require('../../deploy/ops_web/static/desktop/locale.js');
globalThis.EfantasLocale.setLanguage('ko');
const test=require('node:test'),assert=require('node:assert/strict');
const composer=require('../../deploy/ops_web/static/desktop/graph-composer.js');
const graph=require('../../deploy/ops_web/static/desktop/layer-graph.js');
test('role wires fork event outputs and omit disabled CV',()=>{
 const nodes=[{name:'a',kind:'detect',enabled:true},{name:'b',kind:'detect',enabled:false},{name:'m',kind:'attribute',enabled:true},{name:'edge',kind:'llm',enabled:true}];
 assert.deepEqual(composer.edges(nodes),[['$input','a'],['a','m'],['m','$event'],['$event','edge'],['$event','$report']]);
 assert.equal(composer.layout(nodes).a.x,320);assert.equal(composer.layout(nodes).edge.x,1520);
});
test('coordinates never enter executable composition and are bounded',()=>{
 assert.equal(composer.signature([{name:'x',card:'y',enabled:true,x:99}]),composer.signature([{name:'x',card:'y',enabled:true,x:-10}]));
 assert.deepEqual(composer.position({x:1/0,y:2},{x:20,y:40}),{x:20,y:40});assert.deepEqual(composer.position({x:-2,y:99999},{}),{x:0,y:1600});
});
function fixture(){const now=Date.now(),at=new Date(now).toISOString();return {now,context:{state:{connected:true,lastUpdated:at,deviceObservation:{age:1,runner:true},task:{id:'q',runId:'r',status:'running'}}},evidence:{run:{status:'ready',updatedAt:at,value:graph.normalizeRun({run_id:'r',query_id:'q',status:'running',chain:[{name:'d',type:'detect',declared:{conf_thresh:.4}}]})},runtime:{status:'ready',updatedAt:at,value:{run_id:'r',query_id:'q',ttl_s:15,stats_fresh:true,layers:[{name:'d',load_state:'loaded',execution_state:'running',applied:{conf_thresh:.5},stats:{calls_window:2}}]}}}};}
test('same-run telemetry distinguishes declared, applied, loaded and recently called',()=>{const f=fixture(),g=graph.build(f.context,f.evidence,'run',f.now),l=g.layers[0];assert.equal(l.loadedKey,'load.loaded');assert.equal(l.loaded,'Model load confirmed');assert.match(graph.render(g,l.id,'researcher'),new RegExp(koFixtures.same_run_telemetry_distinguishes_declared_applied_loaded.pattern));assert.equal(l.status,'running');assert.equal(l.params.conf_thresh,.4);assert.equal(l.observation.applied.conf_thresh,.5);assert.match(graph.render(g,l.id,'researcher'),new RegExp(koFixtures.same_run_telemetry_distinguishes_declared_applied_loaded.pattern_2));});
test('other run, expired receipt, disconnected and stopped telemetry never paints live activity',()=>{
 for(const change of [f=>f.evidence.runtime.value.run_id='other',f=>f.evidence.runtime.updatedAt=new Date(f.now-16000).toISOString(),f=>f.context.state.connected=false,f=>f.context.state.task.status='stopped',f=>f.evidence.runtime.status='offline']){
 const f=fixture();change(f);const l=graph.build(f.context,f.evidence,'run',f.now).layers[0];assert.notEqual(l.status,'running');assert.equal(l.loadedKey,'load.unknown');assert.equal(l.loaded,'Model load not confirmed');}
});
test('idle, skipped and failed are not confused with active inference',()=>{for(const status of ['idle','skipped','failed']){const f=fixture(),r=f.evidence.runtime.value.layers[0];r.execution_state=status;if(status!=='idle')r.load_state=status;assert.equal(graph.build(f.context,f.evidence,'run',f.now).layers[0].status,status);}});
test('uninstrumented execution stays distinct even without call statistics',()=>{
 const f=fixture();f.evidence.runtime.value.stats_fresh=false;f.evidence.runtime.value.layers[0].execution_state='uninstrumented';
 assert.equal(graph.build(f.context,f.evidence,'run',f.now).layers[0].status,'uninstrumented');
 f.evidence.runtime.updatedAt=new Date(f.now-16000).toISOString();
 assert.notEqual(graph.build(f.context,f.evidence,'run',f.now).layers[0].status,'uninstrumented');
});
