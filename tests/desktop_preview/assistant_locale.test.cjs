'use strict';
const koFixtures = require('./fixtures/ko/assistant_locale.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');
const decode=value=>String(value).replace(/&(?:amp|lt|gt|quot|#39);/g,entity=>({'&amp;':'&','&lt;':'<','&gt;':'>','&quot;':'"','&#39;':"'"}[entity]));
const plain=value=>JSON.parse(JSON.stringify(value));

// Enough DOM to mount the actual pane and exercise locale and explicit actions.
// No API, network, credentials, model installation or server is available.
async function harness({native=true}={}){
  const calls=[],documentEvents=new Map(),windowEvents=new Map();let stateChanged,actionRequested;
  class Text{constructor(text){this.nodeType=3;this.textContent=String(text);}}
  class Element{
    constructor(tag){this.nodeType=1;this.tagName=tag.toUpperCase();this.children=[];this.attributes={};this.dataset={};this.events=new Map();this.value='';this.hidden=false;this.disabled=false;this.checked=false;this.scrollHeight=0;this.scrollTop=0;this.clientHeight=500;}
    append(...nodes){for(let node of nodes){if(typeof node==='string')node=new Text(node);node.parentElement=this;this.children.push(node);}}
    replaceChildren(...nodes){this.children=[];this.append(...nodes);}
    get textContent(){return this.children.map(node=>node.textContent).join('');}
    set textContent(text){this.replaceChildren(String(text));}
    get innerHTML(){return this._html||'';}
    set innerHTML(html){
      this._html=String(html);this.children=[];const stack=[this],voids=new Set(['INPUT','BR','HR','IMG']);
      for(const m of this._html.matchAll(/<(\/?)([a-z][a-z0-9-]*)([^>]*)>|([^<]+)/gi)){
        if(m[4]!==undefined){stack.at(-1).append(new Text(decode(m[4])));continue;}
        if(m[1]){if(stack.length>1)stack.pop();continue;}
        const node=new Element(m[2]);for(const attr of m[3].matchAll(/([a-z][a-z0-9-]*)(?:="([^"]*)")?/gi))node.setAttribute(attr[1],decode(attr[2]??''));
        stack.at(-1).append(node);if(!voids.has(node.tagName))stack.push(node);
      }
    }
    setAttribute(key,value){this.attributes[key]=String(value);if(key==='id')this.id=String(value);if(key==='value')this.value=String(value);if(['hidden','disabled','checked'].includes(key))this[key]=true;if(key.startsWith('data-'))this.dataset[key.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=String(value);}
    getAttribute(key){return this.attributes[key]??null;}
    matches(selector){return selector.split(',').some(raw=>{const value=raw.trim();if(value[0]==='#')return this.id===value.slice(1);const attr=value.match(/^\[([^=\]]+)(?:=([^\]]+))?\]$/);if(attr)return Object.hasOwn(this.attributes,attr[1])&&(attr[2]===undefined||this.attributes[attr[1]]===attr[2].replace(/^['"]|['"]$/g,''));return this.tagName===value.toUpperCase();});}
    querySelectorAll(selector){return this.children.flatMap(node=>node.nodeType===1?[...(node.matches(selector)?[node]:[]),...node.querySelectorAll(selector)]:[]);}
    closest(selector){for(let node=this;node;node=node.parentElement)if(node.matches?.(selector))return node;return null;}
    addEventListener(name,fn){const rows=this.events.get(name)||[];rows.push(fn);this.events.set(name,rows);}
    click(){if(!this.disabled)for(const fn of this.events.get('click')||[])fn({target:this});}
    focus(){}
  }
  const body=new Element('body'),pane=new Element('aside'),toggle=new Element('button');pane.setAttribute('id','assistant-panel');toggle.setAttribute('id','assistant-toggle');body.append(pane,toggle);
  const document={body,documentElement:{lang:'ko'},createElement:tag=>new Element(tag),
    querySelectorAll:selector=>body.querySelectorAll(selector),querySelector:selector=>selector==='dialog[open]'?null:selector.startsWith('#workspace-sidebar')?{}:body.querySelectorAll(selector)[0]||null,
    getElementById:id=>body.querySelectorAll('#'+id)[0]||null,
    addEventListener(name,fn){const rows=documentEvents.get(name)||[];rows.push(fn);documentEvents.set(name,rows);},removeEventListener(name,fn){documentEvents.set(name,(documentEvents.get(name)||[]).filter(row=>row!==fn));},dispatchEvent(event){for(const fn of documentEvents.get(event.type)||[])fn(event);}};
  const bridge={stateChanged:{connect:fn=>{stateChanged=fn;},disconnect(){}},actionRequested:{connect:fn=>{actionRequested=fn;},disconnect(){}},refresh:()=>calls.push(['refresh'])};
  for(const name of ['send','cancel','applyProposal','selectPurpose','openSettings','openLocalSettings','refreshServer','disconnectProvider','newConversation','actionResult'])bridge[name]=(...args)=>calls.push([name,...args]);
  const app={mode:'api',provider:{snapshot:()=>({connected:true,task:{status:'idle'},events:[]})}};
  const context=vm.createContext({document,Intl,Event:class{constructor(type){this.type=type;}},MutationObserver:class{observe(){}disconnect(){}},
    innerWidth:1440,location:{hash:'#photo-tasks'},EfantasDesktop:app,EfantasPlatform:{ready:Promise.resolve(),preferences:{get:(_key,fallback)=>fallback,set:(...args)=>calls.push(['preference',...args])},assistantApi:native?bridge:null},
    addEventListener(name,fn){const rows=windowEvents.get(name)||[];rows.push(fn);windowEvents.set(name,rows);},removeEventListener(){},setInterval:()=>1,clearInterval(){},
    fetch(){throw Error('Locale must not use network');},module:{exports:{}},console});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  for(const file of ['locale.js','assistant.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  await new Promise(resolve=>setImmediate(resolve));calls.length=0;
  const el=id=>document.getElementById('assistant-'+id);
  return {context,document,pane,toggle,calls,el,locale:context.EfantasLocale,emit:value=>stateChanged(JSON.stringify(value)),action:value=>actionRequested(JSON.stringify(value)),setup:context.EfantasLLMSetup};
}
const state=()=>({configured:true,verified:true,provider:'local',model:koFixtures.shared.model,busy:false,mcp:koFixtures.shared.mcp,purpose:'analysis',
  routing:{chat:{configured:true,provider:'local',model:koFixtures.shared.model},analysis:{configured:true,provider:'local',model:koFixtures.shared.model}},
  server:{title:koFixtures.shared.title,message:koFixtures.shared.message,provider_text:koFixtures.shared.provider_text,hints:[koFixtures.shared.hints_text]},
  messages:[{role:'user',text:koFixtures.shared.text},{role:'assistant',text:koFixtures.shared.text_2},
    {role:'proposal',text:koFixtures.shared.text_3,proposal:{id:'p1',page:'photo-tasks',request:koFixtures.shared.request}},
    {role:'proposal',text:koFixtures.shared.text_4,proposal:{id:'p2',page:'analysis-results'}}],active_proposals:['p1','p2']});

test('LLM setup card presents uses, separate keys, and local preparation in KO/EN',async()=>{
  const f=await harness();let html=f.setup.render();assert.match(html,new RegExp(koFixtures.llm_setup_card_presents_uses_separate_keys.pattern));assert.match(html,new RegExp(koFixtures.llm_setup_card_presents_uses_separate_keys.pattern_2));
  f.locale.setLanguage('en');html=f.setup.render();assert.match(html,/LLM connection/);assert.match(html,/API key and model/);assert.match(html,/Choose a local LLM/);assert.match(html,/keys are managed separately/);assert.match(html,/Connect to check/);
  assert.doesNotMatch(html,new RegExp(koFixtures.llm_setup_card_presents_uses_separate_keys.pattern_3));assert.deepEqual(f.calls,[]);
});

test('mounted pane changes static controls and placeholders without resetting draft or native purpose',async()=>{
  const f=await harness();f.emit(state());f.el('input').value=koFixtures.mounted_pane_changes_static_controls_and_placeholders.value;const context=f.el('context').textContent;
  f.locale.setLanguage('en');
  assert.equal(f.el('send').textContent,'Send');assert.equal(f.el('cancel').textContent,'Stop response');assert.equal(f.el('new').textContent,'New conversation');
  assert.match(f.el('input').getAttribute('placeholder'),/Ask a question/);assert.equal(f.el('hide').getAttribute('aria-label'),'Collapse LLM assistant');
  assert.equal(f.el('input').value,koFixtures.mounted_pane_changes_static_controls_and_placeholders.expected);assert.equal(f.el('context').textContent,context);
  const selected=f.pane.querySelectorAll('[name=assistant-purpose]').filter(node=>node.checked);assert.equal(selected.length,1);assert.equal(selected[0].value,'analysis');
  assert.deepEqual(f.calls,[]);
  f.locale.setLanguage('ko');assert.equal(f.el('send').textContent,koFixtures.mounted_pane_changes_static_controls_and_placeholders.expected_2);assert.equal(f.el('input').value,koFixtures.mounted_pane_changes_static_controls_and_placeholders.expected);assert.deepEqual(f.calls,[]);
});

test('chat, proposals, server information and model names retain original escaped text',async()=>{
  const f=await harness();const value=state();f.emit(value);const original=f.el('messages').textContent;
  assert.match(original,new RegExp(koFixtures.chat_proposals_server_information_and_model_names.pattern));f.locale.setLanguage('en');const log=f.el('messages');
  for(const message of value.messages)assert.ok(log.textContent.includes(message.text),message.text);
  assert.ok(log.textContent.includes(koFixtures.chat_proposals_server_information_and_model_names.includes_text));assert.match(log.textContent,/Use in the analysis request/);assert.match(log.textContent,/Open Analysis results/);
  assert.ok(f.el('provider').textContent.includes(value.model));assert.equal(f.el('mcp').textContent,'MCP: Status unavailable');assert.ok(!f.el('mcp').textContent.includes(value.mcp));
  const html=f.setup.render();for(const text of [value.server.title,value.server.message,value.server.provider_text,...value.server.hints])assert.ok(html.includes(text),text);
  assert.equal(log.querySelectorAll('[data-preserve-text]').length,5);assert.deepEqual(f.calls,[]);
});

test('busy state remains guarded across languages and a local failure never sends externally',async()=>{
  const f=await harness();const packet=state();packet.busy=true;packet.verified=false;packet.local_assistant={message:koFixtures.busy_state_remains_guarded_across_languages_and.message};f.emit(packet);
  f.el('input').value=koFixtures.busy_state_remains_guarded_across_languages_and.value;f.locale.setLanguage('en');assert.equal(f.el('send').disabled,true);assert.equal(f.el('connect').disabled,true);assert.equal(f.el('cancel').hidden,false);
  assert.match(f.el('status').textContent,/Preparing the local model/);assert.match(f.el('routing').textContent,/does not send the request to an external API/);
  assert.ok(f.el('messages').querySelectorAll('button').every(button=>button.disabled));assert.deepEqual(f.calls,[]);
  f.el('send').click();assert.deepEqual(f.calls,[]);assert.equal(f.el('input').value,koFixtures.busy_state_remains_guarded_across_languages_and.expected);
  packet.busy=false;f.emit(packet);assert.equal(f.el('status').textContent,koFixtures.busy_state_remains_guarded_across_languages_and.expected_2);assert.deepEqual(f.calls,[]);
});

test('translations do not send proposals; explicit send, cancel and proposal actions stay explicit',async()=>{
  const f=await harness();f.emit(state());f.locale.setLanguage('en');assert.deepEqual(f.calls,[]);
  f.el('input').value=koFixtures.translations_do_not_send_proposals_explicit_send.value;f.el('send').click();assert.equal(f.calls[0][0],'send');assert.equal(f.calls[0][1],koFixtures.translations_do_not_send_proposals_explicit_send.expected);assert.equal(f.el('input').value,koFixtures.translations_do_not_send_proposals_explicit_send.expected_2);
  f.el('messages').querySelectorAll('button')[0].click();assert.deepEqual(f.calls.at(-1),['applyProposal','p1']);
  f.el('cancel').click();assert.deepEqual(f.calls.at(-1),['cancel']);
});

test('browser-only connection controls remain unavailable when language changes',async()=>{
  const f=await harness({native:false});for(const language of ['en','ko']){
    f.locale.setLanguage(language);for(const name of ['connect','send','new'])assert.equal(f.el(name).disabled,true,name);
    assert.match(f.el('status').textContent,language==='en'?/desktop app/:new RegExp(koFixtures.browser_only_connection_controls_remain_unavailable_when.pattern));assert.deepEqual(f.calls,[]);
  }
});

test('language changes preserve pending proposal button guards until an actual state change',async()=>{
  const f=await harness();const packet=state();f.emit(packet);f.el('messages').querySelectorAll('button')[0].click();
  assert.deepEqual(f.calls,[['applyProposal','p1']]);
  for(const language of ['en','ko','en']){
    f.locale.setLanguage(language);const buttons=f.el('messages').querySelectorAll('button');
    assert.equal(buttons[0].disabled,true);assert.equal(buttons[1].disabled,false);buttons[0].click();
    assert.deepEqual(f.calls,[['applyProposal','p1']]);
  }
  f.emit(packet);f.locale.setLanguage('ko');assert.equal(f.el('messages').querySelectorAll('button')[0].disabled,true);
  packet.active_proposals=['p2'];f.emit(packet);assert.equal(f.el('messages').querySelectorAll('button')[0].disabled,true);
});
