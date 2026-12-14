'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');

function harness(language='ko') {
  const listeners=new Map(),callbacks={},calls=[];
  let onPublish=()=>{},onNative=()=>{};
  const method=name=>(...args)=>{calls.push([name,...args]);onNative(name);};
  const signal=name=>({connect:callback=>{callbacks[name]=callback;}});
  const document={documentElement:{lang:'ko'},querySelectorAll:()=>[],querySelector:()=>null,
    addEventListener(name,callback){const list=listeners.get(name)||[];list.push(callback);listeners.set(name,list);},
    dispatchEvent(event){if(event.type==='connections-changed')onPublish();for(const callback of listeners.get(event.type)||[])callback(event);}};
  const platform={ready:{then:callback=>callback()},
    setupFlow:{stateChanged:signal('flow'),refresh:method('setup-refresh'),begin:method('begin'),
      discover:method('discover'),connectDevice:method('connect'),prepare:method('prepare'),scanLan:method('scan'),useLan:method('use-lan')},
    sourcePicker:{stateChanged:signal('source'),inlineChanged:signal('inputs'),refresh:method('picker-refresh'),
      loadInline:method('load-inputs'),selectInline:method('select-input'),captureInline:method('capture'),
      pickInlineFile:method('pick-file'),sendInlineFile:method('send-file'),cancelUpload:method('cancel-upload'),choose:method('source-dialog')},
    settingsApi:{openWorkspace:method('workspace'),openPreview:method('preview')},
    connectionApi:{stateChanged:signal('state'),refresh:method('connection-refresh'),check:method('check')}};
  const root=vm.createContext({document,Intl,console,location:{hash:''},EfantasPlatform:platform,
    Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},
    EfantasLLMSetup:{render:()=>''},fetch(){throw Error('Connection presentation must not use browser networking');}});
  for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','connections.js'])
    vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),root,{filename:name});
  root.EfantasLocale.setLanguage(language);
  calls.length=0;
  const emit=(name,target)=>{for(const callback of listeners.get(name)||[])callback({target});};
  function button(initial) {
    let attributes={...initial};
    return {get dataset(){return Object.fromEntries(Object.entries(attributes).filter(([name])=>name.startsWith('data-'))
      .map(([name,value])=>[name.slice(5).replace(/-([a-z])/g,(_all,letter)=>letter.toUpperCase()),value]));},
      hasAttribute:name=>Object.hasOwn(attributes,name),replace(next){attributes={...next};}};
  }
  return {root,calls,button,render:()=>root.EfantasConnections.render(),
    accept(name,value){callbacks[name](JSON.stringify(value));},
    publishWith(callback){onPublish=callback;},nativeWith(callback){onNative=callback;},
    click(element){emit('click',{closest:selector=>selector==='button,a'?element:null});},
    input(id,value){emit('input',{id,value});}};
}

test('device expansion cannot reinterpret its reused button as a refresh action',()=>{
  for(const language of ['ko','en']){
    const h=harness(language);
    h.accept('state',{state:'ready',origin:'http://127.0.0.1:9876',profile:{work_target:'local'}});
    h.accept('flow',{target:'local',phase:'ready',rows:[{id:'synthetic-server',title:'Synthetic local connection'}]});
    h.calls.length=0;
    const target=h.button({'data-setup-change':''});
    // api-view.patch can reuse the old change button as the final refresh button
    // while connections-changed is still dispatching synchronously.
    h.publishWith(()=>target.replace({'data-setup-refresh':''}));
    h.click(target);
    assert.deepEqual(h.calls,[],language+' must not discover, connect, install or capture');
    assert.match(h.render(),/data-setup-connect="synthetic-server"/);
    assert.doesNotMatch(h.render(),/data-setup-change/);
  }
});

test('source tab changes cannot invoke actions that appear during synchronous rendering',()=>{
  for(const language of ['ko','en'])for(const kind of ['camera','file','screen'])
    for(const replacement of [{'data-source-select':'0'},{'data-source-upload':''},{'data-source-screen':''},{'data-connection-action':'advanced'}]){
      const h=harness(language),target=h.button({'data-setup-source':kind});
      h.publishWith(()=>target.replace(replacement));
      h.click(target);
      assert.deepEqual(h.calls,[],language+' '+kind+' '+JSON.stringify(replacement));
      h.accept('state',{state:'ready'});
      assert.match(h.render(),new RegExp('aria-pressed="true"[^>]*data-setup-source="'+kind+'"'));
    }
});

test('a native source request that publishes synchronously still dispatches only once',()=>{
  const h=harness(),target=h.button({'data-source-refresh':''});
  h.nativeWith(()=>target.replace({'data-connection-action':'advanced'}));
  h.click(target);
  assert.deepEqual(h.calls,[['load-inputs']]);
});

test('ordinary explicit connection and source controls retain their original native calls',()=>{
  const h=harness();
  h.accept('flow',{target:'remote'});
  h.input('setup-user',' synthetic-user ');h.input('setup-host',' device.example ');h.input('lan-user',' lan-user ');
  const cases=[
    [{'data-lan-scan':''},['scan']],
    [{'data-lan-use':'synthetic-lan'},['use-lan','synthetic-lan','lan-user']],
    [{'data-setup-target':'local'},['begin','local']],
    [{'data-setup-refresh':''},['discover','remote']],
    [{'data-setup-connect':'synthetic-server'},['connect','synthetic-server']],
    [{'data-setup-prepare':''},['prepare','remote','synthetic-user@device.example']],
    [{'data-source-select':'0'},['select-input','0']],
    [{'data-source-refresh':''},['load-inputs']],
    [{'data-source-file':''},['pick-file']],
    [{'data-source-upload':''},['send-file']],
    [{'data-source-screen':''},['capture']],
    [{'data-source-cancel':''},['cancel-upload']],
    [{'data-connection-action':'advanced'},['workspace']],
    [{'data-connection-action':'preview'},['preview']],
    [{'data-connection-action':'source'},['source-dialog']],
    [{'data-connection-action':'check'},['check']],
  ];
  for(const [attributes,expected] of cases){h.calls.length=0;h.click(h.button(attributes));assert.deepEqual(h.calls,[expected]);}
  h.calls.length=0;h.click(h.button({'data-connection-action':'open'}));
  assert.equal(h.root.location.hash,'connections');assert.deepEqual(h.calls,[]);
});
