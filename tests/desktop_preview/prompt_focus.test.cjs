'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const guide=require('../../deploy/ops_web/static/desktop/workflow-guide.js');

function fixture(){
  const frames=[],events=new Map(),calls=[];
  let targetPresent=true,targetVisible=true,hash='#search';
  const document={activeElement:{id:'role-step-request'},addEventListener(name,fn){events.set(name,fn);},removeEventListener(name){events.delete(name);},querySelector:()=>main};
  const target={id:'prompt-request',disabled:false,matches:()=>true,getClientRects:()=>targetVisible?[{}]:[],focus(){calls.push('focus');document.activeElement=this;}};
  const main={addEventListener(){},removeEventListener(){},querySelector:selector=>selector==='#prompt-request'&&targetPresent?target:null,querySelectorAll:()=>[]};
  const location={get hash(){return hash;},set hash(value){hash=value.startsWith('#')?value:'#'+value;}};
  const context=vm.createContext({document,location,requestAnimationFrame:fn=>frames.push(fn),
    EfantasWorkflowGuide:guide,EfantasSearchOptions:{defaults:{}},EfantasPaneNavigation:{reveal(){calls.push('reveal');}},
    EfantasGraphComposer:{create:()=>({dirty:()=>false,destroy(){}})}});
  vm.runInContext(fs.readFileSync('deploy/ops_web/static/desktop/prompt-flow.js','utf8'),context);
  const bridge={stateChanged:{connect(){},disconnect(){}},refresh(){},prepare(){calls.push('prepare');},start(){calls.push('start');}};
  const flow=context.EfantasPromptFlow.create(bridge,{preferences:{get:()=>({}),set(){}}},'fixture',()=>{});
  return {flow,context,target,document,frames,calls,frame(){const next=frames.shift();assert.ok(next,'a pending animation frame exists');next();},event(name){events.get(name)?.({target:{}});},present(value){targetPresent=value;},visible(value){targetVisible=value;}};
}

test('request navigation waits for route/layout frames and restores focus lost to Dockview',()=>{
  const f=fixture();f.flow.openSection('request');
  assert.equal(f.context.location.hash,'#progress');assert.equal(f.calls.length,0);
  f.frame();assert.equal(f.calls.length,0);f.frame();assert.equal(f.document.activeElement,f.target);
  f.document.activeElement={id:'dock-tab'};f.frame();assert.equal(f.document.activeElement,f.target);
  assert.equal(f.frames.length,1,'focus is checked after another layout frame');
  f.frame();assert.equal(f.frames.length,0);
  assert.ok(!f.calls.includes('prepare')&&!f.calls.includes('start'));
});

test('a newly chosen user target cancels the pending focus intent',()=>{
  for(const event of ['pointerdown','keydown']){
    const f=fixture();f.flow.openSection('request');f.event(event);
    while(f.frames.length)f.frame();
    assert.equal(f.calls.length,0,event);assert.equal(f.document.activeElement.id,'role-step-request');
  }
});

test('leaving the requested route or disposing cancels delayed focus',()=>{
  for(const action of ['route','dispose']){
    const f=fixture();f.flow.openSection('request');
    if(action==='route')f.context.location.hash='settings';else f.flow.destroy();
    while(f.frames.length)f.frame();assert.equal(f.calls.length,0,action);
  }
});

test('missing or inactive targets only receive a bounded layout retry',()=>{
  for(const kind of ['missing','invisible']){
    const f=fixture();if(kind==='missing')f.present(false);else f.visible(false);
    f.flow.openSection('request');let count=0;
    while(f.frames.length){f.frame();assert.ok(++count<=8,'retry is bounded');}
    assert.equal(f.calls.length,0,kind);
  }
});
