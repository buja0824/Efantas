'use strict';
const koFixtures = require('./fixtures/ko/preparation_term_help.test.json');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../deploy/ops_web/static/desktop');

// A small label DOM exercises the real text walker, F1/Escape handlers and popup.
// It has no server, model, network or native-command implementation.
function harness(){
  let body;
  class Text{
    constructor(value){this.nodeType=3;this.nodeValue=String(value);this.parentElement=null;}
    get textContent(){return this.nodeValue;}
    replaceWith(fragment){const parent=this.parentElement,index=parent.children.indexOf(this);parent.children.splice(index,1,...fragment.children);fragment.children.forEach(node=>node.parentElement=parent);this.parentElement=null;}
  }
  class Element{
    constructor(tag){this.nodeType=1;this.tagName=tag.toUpperCase();this.children=[];this.parentElement=null;this.attributes={};this.dataset={};this.style={values:{},setProperty(key,value){this.values[key]=value;}};this.events=new Map();this._popover=false;}
    set textContent(value){this.replaceChildren(String(value));}
    get textContent(){return this.children.map(node=>node.textContent).join('');}
    append(...nodes){for(let node of nodes){if(typeof node==='string')node=new Text(node);node.parentElement=this;this.children.push(node);}}
    replaceChildren(...nodes){for(const node of this.children)node.parentElement=null;this.children=[];this.append(...nodes);}
    setAttribute(key,value){this.attributes[key]=String(value);if(key==='id')this.id=String(value);}
    getAttribute(key){return this.attributes[key]??null;}
    removeAttribute(key){delete this.attributes[key];}
    matches(selector){return selector.split(',').some(raw=>{
      const term=raw.trim();if(term===':popover-open')return this._popover;
      if(term==='dialog:not([open])')return this.tagName==='DIALOG'&&!Object.hasOwn(this.attributes,'open');
      if(term.startsWith('.'))return (this.className||'').split(' ').includes(term.slice(1));
      if(term.startsWith('#'))return this.id===term.slice(1);
      if(term.startsWith('['))return Object.hasOwn(this.attributes,term.slice(1,-1));
      return this.tagName===term.toUpperCase();});}
    closest(selector){for(let node=this;node;node=node.parentElement)if(node.matches(selector))return node;return null;}
    querySelectorAll(selector){return this.children.flatMap(node=>node.nodeType===1?[...(node.matches(selector)?[node]:[]),...node.querySelectorAll(selector)]:[]);}
    contains(node){return node===this||this.children.some(child=>child.nodeType===1&&child.contains(node)||child===node);}
    get isConnected(){return body?.contains(this)===true;}
    getClientRects(){return this.isConnected?[this.getBoundingClientRect()]:[];}
    getBoundingClientRect(){return {left:20,top:20,right:220,bottom:60,width:200,height:40};}
    showPopover(){this._popover=true;}
    hidePopover(){this._popover=false;}
    addEventListener(name,fn){const rows=this.events.get(name)||[];rows.push(fn);this.events.set(name,rows);}
  }
  const events=new Map(),timers=new Map(),effects=[],nodes={};body=new Element('body');
  const document={body,documentElement:{lang:'ko'},createElement:tag=>new Element(tag),createDocumentFragment:()=>new Element('fragment'),
    querySelectorAll:selector=>body.querySelectorAll(selector),getElementById:id=>body.querySelectorAll('#'+id)[0]||null,
    createTreeWalker(node){const texts=[];const scan=value=>value.children.forEach(child=>child.nodeType===3?texts.push(child):scan(child));scan(node);let index=0;return {currentNode:null,nextNode(){this.currentNode=texts[index++];return !!this.currentNode;}};},
    addEventListener(name,fn){const rows=events.get(name)||[];rows.push(fn);events.set(name,rows);},
    dispatchEvent(event){for(const fn of events.get(event.type)||[])fn(event);}};
  const label=(id,text,attributes={})=>{const node=new Element('label');node.id=id;for(const [key,value] of Object.entries(attributes))node.setAttribute(key,value);node.textContent=text;body.append(node);nodes[id]=node;return node;};
  for(const [id,text] of [['required-ko',koFixtures.shared.text],['required-en','Required for this request'],['optional',koFixtures.shared.text_2],['preparation',koFixtures.shared.text_3],['models',koFixtures.shared.text_4],['interpretation',koFixtures.shared.text_5],['review','Review plan'],['revision','Plan version'],['preview','Local preview'],['sending','Sending frames'],['ocr','OCR'],['rate','Frames per second'],['buffer','Recent-scene buffer'],['legacy','Detection threshold']])label(id,text);
  const original=koFixtures.shared.original;
  label('server-original',original,{'data-preserve-text':''});
  label('disabled-parent',original,{'data-no-term-help':''});
  const nested=label('nested-private','');const protectedSpan=new Element('span');protectedSpan.setAttribute('data-preserve-text','');protectedSpan.textContent=original;nested.append(protectedSpan);
  const codeLabel=label('code-label','');const code=new Element('code');code.textContent=original;codeLabel.append(code);
  const input=new Element('textarea');input.id='request';input.value=original;input.textContent=original;body.append(input);
  const context=vm.createContext({document,Intl,NodeFilter:{SHOW_TEXT:4},Event:class{constructor(type){this.type=type;}},
    MutationObserver:class{observe(){}disconnect(){}},performance:{now:()=>0},innerWidth:1000,innerHeight:800,
    setTimeout:fn=>{const key=timers.size+1;timers.set(key,fn);return key;},clearTimeout:key=>timers.delete(key),
    addEventListener(){},fetch(){effects.push('network');throw Error('No network permitted');},console});
  for(const file of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js','term-help.js'])vm.runInContext(fs.readFileSync(path.join(desktop,file),'utf8'),context,{filename:file});
  const help=context.EfantasTermHelp,locale=context.EfantasLocale,bubble=document.getElementById('term-help-tooltip');help.setEnabled(true);
  const key=(word,key)=>document.dispatchEvent({type:'keydown',target:word,key,preventDefault(){},stopPropagation(){}});
  const read=id=>{const word=nodes[id].querySelectorAll('.term-help-word')[0];assert.ok(word,id+' is decorated');key(word,'F1');assert.equal(bubble.hidden,false);return {word,paragraphs:bubble.children.filter(node=>node.tagName==='P').map(node=>node.textContent),notes:bubble.children.filter(node=>node.tagName==='SMALL').map(node=>node.textContent)};};
  return {help,locale,bubble,nodes,document,read,key,timers,effects,original,input,context};
}

test('selected preparation terms have concise offline KO/EN meanings and effects',()=>{
  const f=harness();
  const ids=['required-ko','required-en','optional','preparation','models','interpretation','review','revision','preview','sending','ocr','rate','buffer'];
  for(const id of ids){const value=f.read(id);assert.equal(value.paragraphs.length,2);assert.ok(value.paragraphs.every(text=>new RegExp(koFixtures.selected_preparation_terms_have_concise_offline_ko.pattern).test(text)),id);f.key(value.word,'Escape');}
  f.locale.setLanguage('en');
  for(const id of ids){const value=f.read(id);assert.equal(value.paragraphs.length,2);assert.ok(value.paragraphs.every(text=>text.length>15&&!new RegExp(koFixtures.selected_preparation_terms_have_concise_offline_ko.pattern).test(text)),id);assert.match(value.notes.at(-1),/Esc to close/);f.key(value.word,'Escape');}
  assert.match(f.read('required-en').paragraphs.join(' '),/optional for the app but required by this plan/);
  assert.match(f.read('preview').paragraphs.join(' '),/does not send frames/);
  assert.match(f.read('revision').paragraphs.join(' '),/earlier version does not approve/);
  assert.deepEqual(f.effects,[]);
});

test('detection threshold now provides an English explanation for its English alias',()=>{
  const f=harness();f.locale.setLanguage('en');const value=f.read('legacy');
  assert.ok(value.paragraphs.every(text=>text.length>15&&!new RegExp(koFixtures.detection_threshold_now_provides_an_english_explanation.pattern).test(text)));
  assert.ok(!value.notes.some(text=>text==='This explanation is currently available in Korean.'));
  assert.deepEqual(f.effects,[]);
});

test('user input, server-original labels, protected children and model paths are never decorated',()=>{
  const f=harness();
  for(const id of ['server-original','disabled-parent','nested-private','code-label']){
    assert.equal(f.nodes[id].querySelectorAll('.term-help-word').length,0,id);
    assert.equal(f.nodes[id].textContent,f.original,id);
  }
  assert.equal(f.input.value,f.original);assert.equal(f.input.children.filter(node=>node.nodeType===1).length,0);
  assert.deepEqual(f.effects,[]);
});

test('language-only changes close stale help and preserve delay, enablement and input without commands',()=>{
  const f=harness();f.help.setDelay(2300);f.read('required-ko');assert.equal(f.bubble.hidden,false);
  for(const language of ['en','ko','en']){
    f.locale.setLanguage(language);assert.equal(f.bubble.hidden,true);assert.equal(f.help.delay,2300);
    assert.equal(f.document.body.dataset.termHelp,'on');assert.equal(f.document.body.style.values['--term-help-delay'],'2300ms');assert.equal(f.input.value,f.original);
    f.read('required-ko');
  }
  f.help.setEnabled(false);assert.equal(f.bubble.hidden,true);assert.equal(f.document.body.dataset.termHelp,'off');assert.equal(f.timers.size,0);assert.deepEqual(f.effects,[]);
});
