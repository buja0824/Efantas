'use strict';
const koFixtures = require('./fixtures/ko/plan_editor.test.json');
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const examples=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(examples[name].body.data);

function harness(kind='coco',video=false) {
  const calls=[],notices=[],listeners={},container={addEventListener:(name,fn)=>listeners[name]=fn,querySelectorAll:()=>[],contains:()=>true,focus(){}};
  const document={addEventListener(){},removeEventListener(){},getElementById:()=>container,activeElement:null};
  const root=vm.createContext({Intl,URL,console});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','photo-tasks.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  root.document=document;
  root.EfantasActionNotice={show:value=>notices.push(value)};
  const state={connection:'ready',supported:true,can_write:true,busy:false,server_instance_id:'synthetic-server',
    input:data('inputs.register_path').input,...data('tasks.create'),...data('plans.ready'),task_confirmed:true,plan_confirmed:true,
    capabilities:{plan_edits:{allowed:{detector:{values:['coco','open']},score_min:{min:.1,max:.9,defaults:{coco:.5,open:.3}},verifier:{values:[false,true]},duration_s:{min:5,max:600}}}}};
  const detector=state.plan.nodes.find(node=>node.block==='detect');
  detector.block=video?'track.video':{coco:'detect',open:'detect.open',hf:'detect.hf',example:'detect.example',missing:'future.detector'}[kind];
  detector.params={...detector.params,score_min:kind==='open'?.3:.5,...(video?{detector:kind}:{})};
  if(video){state.input.kind='camera';state.plan.inputs[0].kind='camera';const source=state.plan.nodes.find(node=>node.block==='source.image');source.block='source.session';source.params={duration_s:20};}
  const bridge={editPlan:value=>calls.push(['editPlan',JSON.parse(value)]),confirmPlan:()=>calls.push(['confirmPlan']),startRun:()=>calls.push(['startRun'])};
  const controller=root.EfantasPhotoTasks.create(bridge);controller.accept(state);controller.render('developer','compose');controller.afterRender();
  return {root,controller,calls,notices,state,detector,scope:()=>root.EfantasPhotoTasks.planScope(controller.snapshot().state),
    edit(name,value){controller.action('plan-edit-choice',JSON.stringify({scope:this.scope(),name,value}));},
    input(name,value){listeners.input({target:{dataset:{planEditField:name,planScope:this.scope()},value:String(value)}});},
    apply(){controller.action('plan-edit-apply',this.scope());},html(role='developer'){return controller.render(role,'compose');}};
}

const applyButton=html=>html.match(/<button[^>]+data-photo-action="plan-edit-apply"[^>]*>/)?.[0];

test('HF/reference plans keep their selected model and expose no builtin editor in KO/EN or any role',()=>{
  for(const [kind,video] of [['hf',false],['example',false],['hf',true],['example',true]]){
    const h=harness(kind,video),before=JSON.stringify(h.controller.snapshot());
    for(const language of ['ko','en'])for(const role of ['beginner','general','developer','researcher']){
      h.root.EfantasLocale.setLanguage(language);
      const html=h.html(role);
      assert.doesNotMatch(html,/data-photo-action="plan-edit-|data-plan-edit-field=/,kind+' '+language+' '+role);
      assert.match(html,language==='en'?/Execution settings for this plan/:new RegExp(koFixtures.hf_reference_plans_keep_their_selected_model.pattern));
    }
    h.edit('verifier',false);h.input('score_min','.42');h.apply();
    assert.deepEqual(h.calls,[]);assert.equal(JSON.stringify(h.controller.snapshot()),before);
    assert.ok(h.notices.length>=1);h.controller.destroy();
  }
});

test('protecting special editors preserves original plan approval and explicit execution',()=>{
  const h=harness('hf'),original=JSON.stringify(h.state.plan);
  h.controller.action('start-run');assert.deepEqual(h.calls,[['startRun']]);
  h.controller.accept({...h.state,plan_confirmed:false});
  h.controller.action('confirm-plan',h.scope());
  assert.deepEqual(h.calls,[['startRun'],['confirmPlan']]);
  assert.equal(JSON.stringify(h.controller.snapshot().state.plan),original);h.controller.destroy();
});

test('missing or ambiguous detector plans cannot manufacture a COCO override',()=>{
  for(const kind of ['missing','multiple']){
    const h=harness(kind==='multiple'?'coco':kind);
    if(kind==='multiple'){h.state.plan.nodes.push({...structuredClone(h.detector),node_id:'synthetic-second-detector'});h.controller.accept(h.state);}
    const before=JSON.stringify(h.controller.snapshot());
    assert.equal(applyButton(h.html()),undefined);
    h.edit('detector','open');h.input('score_min','.42');h.apply();
    assert.deepEqual(h.calls,[]);assert.equal(JSON.stringify(h.controller.snapshot()),before);h.controller.destroy();
  }
});

test('single builtin image detector edits keep its current model unless explicitly changed',()=>{
  for(const kind of ['coco','open']){
    const h=harness(kind);h.input('score_min','.42');
    assert.doesNotMatch(applyButton(h.html()),/\sdisabled(?:\s|>|=)/);
    h.apply();assert.deepEqual(h.calls,[['editPlan',{detector:kind,score_min:.42,verifier:false}]]);h.controller.destroy();
  }
});

test('builtin video edits preserve detector and observation time and omit unsupported verifier',()=>{
  for(const kind of ['coco','open']){
    const h=harness(kind,true);h.input('score_min','.42');h.apply();
    assert.deepEqual(h.calls,[['editPlan',{detector:kind,score_min:.42,duration_s:20}]]);h.controller.destroy();
  }
});

test('explicit builtin detector changes retain its advertised default score',()=>{
  const h=harness('coco');h.edit('detector','open');h.apply();
  assert.deepEqual(h.calls,[['editPlan',{detector:'open',score_min:.3,verifier:false}]]);h.controller.destroy();
});

test('invalid existing scores cannot leave an enabled apply button or dispatch an undefined setting',()=>{
  for(const score of [undefined,null,NaN,Infinity,-.1,1,'0.5']){
    const h=harness();h.detector.params.score_min=score;h.controller.accept(h.state);h.edit('verifier',true);
    assert.match(applyButton(h.html()),/\sdisabled(?:\s|>|=)/);
    h.apply();assert.deepEqual(h.calls,[]);assert.ok(h.notices.some(item=>item.key==='photo-plan-editor-invalid'));
    h.input('score_min','.42');h.apply();
    assert.deepEqual(h.calls,[['editPlan',{detector:'coco',score_min:.42,verifier:true}]]);h.controller.destroy();
  }
});

test('read-only, busy, pending and active analyses cannot apply builtin edits',()=>{
  for(const extra of [{can_write:false},{busy:true},{pending_command:{command_id:'synthetic-pending'}},{run:{state:'running'}}]){
    const h=harness();h.controller.accept({...h.state,...extra});h.edit('detector','open');h.input('score_min','.42');h.apply();
    assert.deepEqual(h.calls,[]);h.controller.destroy();
  }
});
