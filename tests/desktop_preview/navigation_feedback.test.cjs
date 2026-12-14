const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

function fixture(){
  let time=0,sequence=0,reduced=false;
  const timers=new Map(),document={body:{dataset:{motion:'on'}}};
  const context={document,Date:{now:()=>time},module:{exports:{}},
    matchMedia:()=>({matches:reduced}),
    setTimeout(fn,delay){timers.set(++sequence,{fn,at:time+delay});return sequence;},
    clearTimeout(id){timers.delete(id);}};
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,'../../deploy/ops_web/static/desktop/pane-navigation.js'),'utf8'),context);
  function target(menu=false){
    const classes=new Set(),attrs=new Map();
    return {isConnected:true,parentElement:null,ownerDocument:document,
      classList:{add:v=>classes.add(v),remove:v=>classes.delete(v),contains:v=>classes.has(v)},
      setAttribute:(k,v)=>attrs.set(k,v),removeAttribute:k=>attrs.delete(k),getAttribute:k=>attrs.get(k),
      getBoundingClientRect:()=>({top:0,bottom:20,left:0,right:100}),closest:()=>menu?{}:null,
      focus(options){this.focusOptions=options;}};
  }
  return {api:context.module.exports,document,timers,target,setReduced:value=>reduced=value,
    tick(ms){time+=ms;for(const[id,entry]of [...timers])if(entry.at<=time){timers.delete(id);entry.fn();}}};
}

test('user navigation highlights one destination without focus or command side effects',()=>{
  const f=fixture(),a=f.target(),b=f.target();
  assert.equal(f.api.reveal(a),true);assert.equal(a.classList.contains('pane-navigation-target'),true);
  assert.equal(a.getAttribute('data-pane-highlight'),'pulse');assert.equal(a.focusOptions,undefined);
  f.api.focus(b);assert.equal(a.classList.contains('pane-navigation-target'),false);
  assert.equal(b.classList.contains('pane-navigation-target'),true);
  assert.equal(b.focusOptions.preventScroll,true);assert.equal(f.timers.size,1);
});

test('poll-like repeated reveals never restart the finite attention period',()=>{
  const f=fixture(),target=f.target();f.api.reveal(target);f.tick(2000);
  f.api.reveal(target);f.tick(400);
  assert.equal(target.classList.contains('pane-navigation-target'),false);
  f.tick(2000);f.api.reveal(target);assert.equal(f.timers.size,0);
  f.tick(4000);f.api.reveal(target);assert.equal(f.timers.size,1);
});

test('motion disabled and reduced-motion preferences select a static border',()=>{
  const f=fixture();f.document.body.dataset.motion='off';const a=f.target();f.api.reveal(a);
  assert.equal(a.getAttribute('data-pane-highlight'),'static');
  f.document.body.dataset.motion='on';f.setReduced(true);const b=f.target();f.api.reveal(b);
  assert.equal(b.getAttribute('data-pane-highlight'),'static');
});

test('explicit no-highlight scrolling and rapid keyboard menus do not draw attention',()=>{
  const f=fixture(),target=f.target();f.api.reveal(target,{highlight:false});
  assert.equal(f.timers.size,0);assert.equal(target.classList.contains('pane-navigation-target'),false);
  assert.equal(f.api.highlight(f.target(true)),false);assert.equal(f.timers.size,0);
});

test('cancellation and detached destinations leave no stale outline or callback',()=>{
  const f=fixture(),target=f.target();f.api.highlight(target);f.api.cancelHighlight();
  assert.equal(f.timers.size,0);assert.equal(target.getAttribute('data-pane-highlight'),undefined);
  target.isConnected=false;assert.equal(f.api.highlight(target),false);
});

test('explicit repeat is bounded and replaces the old timer rather than stacking animation',()=>{
  const f=fixture(),target=f.target();f.api.highlight(target);f.tick(2000);
  assert.equal(f.api.highlight(target,{force:true}),true);assert.equal(f.timers.size,1);
  f.tick(2400);assert.equal(target.classList.contains('pane-navigation-target'),false);
});
