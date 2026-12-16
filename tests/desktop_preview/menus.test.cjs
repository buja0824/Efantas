
const koFixtures = require('./fixtures/ko/menus.test.json');
/* Menu navigation dispatches injected app commands and preserves native editing. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {mount,normalizeMenus,visibleCount,popupPosition,nativeContext,contextType}=require('../../deploy/ops_web/static/desktop/workbench-menus.js');
const fs=require('node:fs'),path=require('node:path');
require('../../deploy/ops_web/static/desktop/locales/catalog.js');
const locale=require('../../deploy/ops_web/static/desktop/locale.js');

class Events{
  constructor(){this.listeners=new Map();}
  addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(fn);}
  removeEventListener(type,fn){this.listeners.get(type)?.delete(fn);}
  dispatchEvent(event){event.target??=this;event.preventDefault??=function(){this.defaultPrevented=true;};for(const fn of [...(this.listeners.get(event.type)||[])])fn(event);if(event.bubbles!==false)this.parentNode?.dispatchEvent(event);return !event.defaultPrevented;}
}
class Element extends Events{
  constructor(tag,doc){super();this.tagName=tag.toUpperCase();this.ownerDocument=doc;this.children=[];this.attributes={};this.dataset={};this.style={};this.hidden=false;this.tabIndex=-1;this._text='';this.className='';this.clientWidth=400;this.clientHeight=30;this.classList={add:name=>{if(!this.className.split(' ').includes(name))this.className=(this.className+' '+name).trim();}};}
  append(...nodes){for(const node of nodes){node.remove();node.parentNode=this;this.children.push(node);}}
  replaceChildren(...nodes){for(const old of this.children)old.parentNode=null;this.children=[];this.append(...nodes);}
  remove(){if(this.parentNode){const siblings=this.parentNode.children;siblings.splice(siblings.indexOf(this),1);this.parentNode=null;}}
  get textContent(){return this._text+this.children.map(child=>child.textContent).join('');}
  set textContent(value){this.replaceChildren();this._text=String(value);}
  setAttribute(key,value){this.attributes[key]=String(value);}
  getAttribute(key){return this.attributes[key]??null;}
  contains(node){return node===this||this.children.some(child=>child.contains(node));}
  get isConnected(){for(let node=this;node;node=node.parentNode)if(node===this.ownerDocument)return true;return false;}
  focus(){this.ownerDocument.activeElement=this;}
  click(){this.dispatchEvent({type:'click',target:this});}
  scrollIntoView(){this.scrolled=true;}
  matches(selector){return selector.split(',').some(part=>{
    part=part.trim();
    if(part==='[contenteditable]:not([contenteditable="false"])')return this.attributes.contenteditable!==undefined&&this.attributes.contenteditable!=='false';
    const match=part.match(/^([.#]?[\w-]+)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/);
    if(!match)return false;
    const base=!match[1]||match[1].startsWith('.')?(!match[1]||this.className.split(/\s+/).includes(match[1].slice(1))):match[1].startsWith('#')?this.id===match[1].slice(1):this.tagName===match[1].toUpperCase();
    return base&&(!match[2]||this.attributes[match[2]]!==undefined&&(match[3]===undefined||this.attributes[match[2]]===match[3]));
  });}
  closest(selector){for(let node=this;node instanceof Element;node=node.parentNode)if(node.matches(selector))return node;return null;}
  querySelectorAll(selector){return this.children.flatMap(child=>[...(child.matches(selector)?[child]:[]),...child.querySelectorAll(selector)]);}
  querySelector(selector){return this.querySelectorAll(selector)[0]||null;}
  getBoundingClientRect(){
    const width=this.className==='ide-app-menu'?Math.min(280,parseFloat(this.style.maxWidth)||280):this.tagName==='BUTTON'?this.textContent.length*7+28:this.clientWidth;
    const height=this.className==='ide-app-menu'?Math.min(this.children.length*30,parseFloat(this.style.maxHeight)||1000):30;
    const x=parseFloat(this.style.left)||0,y=parseFloat(this.style.top)||0;return {x,y,left:x,top:y,right:x+width,bottom:y+height,width,height};
  }
}
function fixture({width=700,menus,resolveContext,translate}={}){
  const doc=new Events();doc.children=[];doc.ownerDocument=doc;
  doc.createElement=tag=>new Element(tag,doc);doc.body=doc.createElement('body');doc.body.parentNode=doc;doc.children.push(doc.body);
  doc.documentElement={clientWidth:800,clientHeight:600};doc.querySelector=selector=>doc.body.querySelector(selector);
  const win=new Events(),frames=new Map();let frameId=0;
  win.requestAnimationFrame=fn=>{frames.set(++frameId,fn);return frameId;};win.cancelAnimationFrame=id=>frames.delete(id);win.getComputedStyle=()=>({columnGap:'4px'});win.getSelection=()=>'';
  doc.defaultView=win;
  const container=doc.createElement('div');container.clientWidth=width;doc.body.append(container);
  const origin=doc.createElement('textarea');doc.body.append(origin);origin.focus();
  const executed=[],contextCalls=[];
  let definitions=menus||[
    {id:'work',label:koFixtures.shared.label,labelKey:'menus.work',items:[{command:'new-task',label:koFixtures.shared.label_2,shortcut:'Ctrl+N'},{type:'separator'},{command:'blocked-run',label:koFixtures.shared.label_3,enabled:false}]},
    {id:'view',label:koFixtures.shared.label_4,labelKey:'menus.view',items:[{command:'assistant',label:koFixtures.shared.label_5,checked:true},{command:'reset-layout',label:koFixtures.shared.label_6}]},
    {id:'help',label:koFixtures.shared.label_7,labelKey:'menus.help',items:[{command:'help',label:koFixtures.shared.label_7}]}
  ];
  const api=mount({container,menus:()=>typeof definitions==='function'?definitions():definitions,execute:(command,context)=>executed.push({command,context}),translate,
    resolveContext:info=>{contextCalls.push(info);return resolveContext?.(info);}});
  const flush=()=>{for(const [id,fn] of [...frames]){frames.delete(id);fn();}};flush();
  const header=id=>container.children.find(button=>button.dataset.workbenchMenu===id);
  const popup=()=>doc.body.children.find(node=>node.className==='ide-app-menu');
  const rows=()=>popup()?.querySelectorAll('[role="menuitem"],[role="menuitemcheckbox"]')||[];
  const key=(key,target=doc.activeElement,extra={})=>{const event={type:'keydown',key,target,...extra};doc.dispatchEvent(event);return event;};
  return {doc,win,container,origin,api,header,popup,rows,key,executed,contextCalls,flush,setMenus:value=>{definitions=value;}};
}

test('only bounded app menu definitions and command identifiers are normalized',()=>{
  const result=normalizeMenus([{id:'work',items:[{command:'run-task',label:'Run'},{command:'../runner'},{command:'javascript:alert(1)'},{type:'separator'}]},
    {id:'work',items:[]},{id:'more',items:[]},{id:'../tab',items:[]},null]);
  assert.equal(result.length,1);assert.deepEqual(result[0].items.map(item=>item.command||item.type),['run-task','separator']);
  for(const invalid of [undefined,null,false,1,'menus',{}])assert.deepEqual(normalizeMenus(invalid),[]);
});

test('dynamic enabled and checked values are read afresh without mutating caller data',()=>{
  let available=false;const source=[{id:'view',items:[{command:'assistant',enabled:()=>available,checked:()=>available}]}];
  assert.equal(normalizeMenus(source)[0].items[0].enabled,false);available=true;
  const actual=normalizeMenus(()=>source)[0].items[0];assert.equal(actual.enabled,true);assert.equal(actual.checked,true);
  assert.equal(typeof source[0].items[0].enabled,'function');
});

test('overflow always reserves room for More and preserves exact fitting boundaries',()=>{
  assert.equal(visibleCount([50,50,50],158,60,4),3);
  assert.equal(visibleCount([50,50,50],157,60,4),1);
  assert.equal(visibleCount([50,50],0,60,4),0);
  assert.equal(visibleCount([],0),0);
  assert.equal(visibleCount([50],NaN),0);
});

test('popup coordinates and scroll limits remain within every viewport edge',()=>{
  for(const [viewportWidth,viewportHeight] of [[800,600],[320,200],[20,10],[0,0]]){
    for(const [x,y] of [[-100,-200],[0,0],[9999,9999],[Infinity,NaN]]){
      const p=popupPosition({x,y,width:500,height:1000,viewportWidth,viewportHeight});
      assert.ok(Object.values(p).every(Number.isFinite));assert.ok(p.left>=0&&p.top>=0);
      assert.ok(p.left+Math.min(500,p.maxWidth)<=viewportWidth+.001);assert.ok(p.top+Math.min(1000,p.maxHeight)<=viewportHeight+.001);
    }
  }
});

test('F10 and arrow keys open a menu and Escape restores its owning header',()=>{
  const c=fixture();const first=c.key('F10');assert.equal(first.defaultPrevented,true);assert.equal(c.doc.activeElement,c.header('work'));
  c.key('ArrowRight');assert.equal(c.doc.activeElement,c.header('view'));c.key('ArrowDown');
  assert.equal(c.popup().getAttribute('role'),'menu');assert.equal(c.doc.activeElement,c.rows()[0]);
  c.key('End');assert.equal(c.doc.activeElement,c.rows().at(-1));c.key('Home');assert.equal(c.doc.activeElement,c.rows()[0]);
  c.key('Escape');assert.equal(c.popup(),undefined);assert.equal(c.doc.activeElement,c.header('view'));
  c.key('Escape');assert.equal(c.doc.activeElement,c.origin);assert.deepEqual(c.executed,[]);c.api.dispose();
});

test('Enter dispatches only the injected command and leaves follow-up route focus alone',()=>{
  const c=fixture();c.header('view').click();c.key('Enter');
  assert.equal(c.popup(),undefined);assert.deepEqual(c.executed,[{command:'assistant',context:{type:'menubar',menuId:'view'}}]);c.api.dispose();
});

test('disabled actions remain discoverable but neither click nor Enter executes them',()=>{
  const c=fixture();c.header('work').click();const disabled=c.rows().find(row=>row.dataset.menuCommand==='blocked-run');
  assert.equal(disabled.getAttribute('aria-disabled'),'true');disabled.focus();c.key('Enter');disabled.click();
  assert.ok(c.popup());assert.deepEqual(c.executed,[]);c.api.dispose();
});

test('checked menu items expose checkbox semantics and refresh their current state',()=>{
  let checked=false;const c=fixture({menus:()=>[{id:'view',label:'View',items:[{command:'assistant',label:'Assistant',checked}]}]});
  c.header('view').click();assert.equal(c.rows()[0].getAttribute('role'),'menuitemcheckbox');assert.equal(c.rows()[0].getAttribute('aria-checked'),'false');
  c.api.close();checked=true;c.header('view').click();assert.equal(c.rows()[0].getAttribute('aria-checked'),'true');c.api.dispose();
});

test('a solitary Alt focuses the menu but Alt with another key preserves the native shortcut',()=>{
  const c=fixture();c.key('Alt');c.key('d',c.origin,{altKey:true});c.doc.dispatchEvent({type:'keyup',key:'Alt',target:c.origin});
  assert.equal(c.doc.activeElement,c.origin);c.key('Alt');const up={type:'keyup',key:'Alt',target:c.origin};c.doc.dispatchEvent(up);
  assert.equal(up.defaultPrevented,true);assert.equal(c.doc.activeElement,c.header('work'));c.api.dispose();
});

test('native text editing, links, code and selected prose keep their own context menus',()=>{
  const c=fixture({resolveContext:()=>({items:[{command:'fake',label:'Fake'}]})});
  for(const [tag,attributes] of [['input',{}],['textarea',{}],['select',{}],['div',{contenteditable:'true'}],['a',{href:'#settings'}],['pre',{}],['code',{}]]){
    const target=c.doc.createElement(tag);for(const [name,value] of Object.entries(attributes))target.setAttribute(name,value);c.doc.body.append(target);
    const event={type:'contextmenu',target,clientX:799,clientY:599};c.doc.dispatchEvent(event);
    assert.notEqual(event.defaultPrevented,true,tag);assert.equal(c.popup(),undefined,tag);
  }
  const paragraph=c.doc.createElement('p');assert.equal(nativeContext(paragraph,'selected prose'),true);
  assert.deepEqual(c.contextCalls,[]);assert.deepEqual(c.executed,[]);c.api.dispose();
});

test('typed tab context is injected once and preserves its data and focus on Escape',()=>{
  const c=fixture({resolveContext:info=>({type:info.type,data:{panelId:'page:home'},items:[{command:'tab-close',label:'Close tab'}]})});
  const tab=c.doc.createElement('div');tab.className='dv-tab';c.doc.body.append(tab);
  const event={type:'contextmenu',target:tab,clientX:799,clientY:599};c.doc.dispatchEvent(event);
  assert.equal(event.defaultPrevented,true);assert.equal(c.contextCalls[0].type,'tab');assert.equal(c.popup().parentNode,c.doc.body);
  const p=c.popup().getBoundingClientRect();assert.ok(p.right<=800&&p.bottom<=600);
  c.key('Escape');assert.equal(c.doc.activeElement,c.origin);assert.equal(c.popup(),undefined);
  c.doc.dispatchEvent({type:'contextmenu',target:tab,clientX:30,clientY:30});c.key('Enter');
  assert.equal(c.executed[0].command,'tab-close');assert.deepEqual(c.executed[0].context.data,{panelId:'page:home'});assert.equal(c.executed[0].context.target,tab);c.api.dispose();
});

test('unrelated document content is not globally converted into an app context menu',()=>{
  const c=fixture({resolveContext:()=>({items:[{command:'fake'}]})});
  const paragraph=c.doc.createElement('p');c.doc.body.append(paragraph);const event={type:'contextmenu',target:paragraph};c.doc.dispatchEvent(event);
  assert.notEqual(event.defaultPrevented,true);assert.deepEqual(c.contextCalls,[]);assert.equal(contextType(paragraph),null);c.api.dispose();
});

test('More retains hidden categories and all their commands instead of dropping actions',()=>{
  const c=fixture({width:50});const more=c.header('more');assert.equal(more.hidden,false);more.click();
  assert.deepEqual(c.rows().map(row=>row.dataset.menuCommand),['new-task','blocked-run','assistant','reset-layout','help']);
  assert.equal(c.popup().querySelectorAll('.ide-menu-group').length,3);c.api.dispose();
});

test('locale changes close open menus and regenerate translated labels',()=>{
  let language='ko';const c=fixture({translate:(key,fallback)=>language==='en'?({'menus.work':'Work','menus.view':'View','menus.help':'Help','menus.more':'More'}[key]||fallback):fallback});
  c.header('work').click();language='en';c.doc.dispatchEvent({type:'app-locale-changed',target:c.doc});c.flush();
  assert.equal(c.popup(),undefined);assert.equal(c.header('work').textContent,'Work');assert.equal(c.header('view').textContent,'View');c.api.dispose();
});

test('outside clicks, viewport changes and disposal close menus without executing commands',()=>{
  const c=fixture();c.header('work').click();c.origin.click();assert.equal(c.popup(),undefined);
  c.header('view').click();c.win.dispatchEvent({type:'resize',target:c.win});c.flush();assert.equal(c.popup(),undefined);
  c.header('work').click();c.api.dispose();assert.equal(c.popup(),undefined);assert.equal(c.container.children.length,0);
  c.key('F10');assert.equal(c.container.children.length,0);assert.deepEqual(c.executed,[]);
});

test('analysis blocks inside the actual main view have a typed context without intercepting nested inputs',()=>{
  const c=fixture({resolveContext:info=>({type:info.type,items:[{command:'inspect-block',label:'Inspect block'}]})});
  const main=c.doc.createElement('main');main.id='main';c.doc.body.append(main);
  const block=c.doc.createElement('div');block.className='pt-node';block.setAttribute('data-key','photo-node-detect');main.append(block);
  assert.equal(contextType(block),'block');c.doc.dispatchEvent({type:'contextmenu',target:block,clientX:200,clientY:100});
  assert.equal(c.contextCalls.at(-1).type,'block');assert.equal(c.rows()[0].dataset.menuCommand,'inspect-block');c.api.close();
  const input=c.doc.createElement('input');block.append(input);const before=c.contextCalls.length;
  const event={type:'contextmenu',target:input,clientX:200,clientY:100};c.doc.dispatchEvent(event);
  assert.notEqual(event.defaultPrevented,true);assert.equal(c.contextCalls.length,before);assert.equal(c.popup(),undefined);c.api.dispose();
});

test('Help > Step guide shows the step guide name in both languages',()=>{
  // The shell builds this item with menuItem('guide','guide',...), so its label key menu.guide wins over the fallback text.
  const shell=fs.readFileSync(path.join(__dirname,'../../deploy/ops_web/static/desktop/workbench-shell.js'),'utf8');
  assert.ok(/const menuItem=\(command,key,label,extra=\{\}\)=>\(\{command,labelKey:'menu\.'\+key,/.test(shell),'menu items no longer take their label key from menu.<key>');
  assert.ok(/group\('help',[^\n]*menuItem\('guide','guide',sourceCopy\("shell\.llm_guide","Step guide"\)\)/.test(shell),'Help no longer builds the step guide item as menuItem(\'guide\',\'guide\',...)');
  const before=locale.language();
  try{
    for(const [language,expected] of [['ko',koFixtures.help_step_guide.label],['en','Step guide']]){
      locale.setLanguage(language);
      const item={command:'guide',labelKey:'menu.guide',label:locale.t('shell.llm_guide',{},'Step guide')};
      const c=fixture({menus:[{id:'help',label:'Help',labelKey:'menu.help',items:[item]}],translate:(key,fallback)=>locale.t(key,{},fallback)??fallback});
      c.header('help').click();
      const label=c.rows()[0].querySelector('.ide-menu-label').textContent;
      assert.equal(label,expected,language);
      assert.equal(label,locale.t('shell.llm_guide'),language);
      assert.equal(label,locale.t('assistant_path.eyebrow'),language);
      c.api.dispose();
    }
  }finally{locale.setLanguage(before);}
});
