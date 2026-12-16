/* Process blocks inside one task area: the order to follow, how much each block matters (required, recommended or
   optional) and whether it is done. Callers decide order, level and done from their own state; this file only draws
   them the same way everywhere and names each icon when the pointer rests on it.

   step = {level:'required'|'recommended'|'optional', done:true|false|null, order?:number, current?:boolean, note?:string}
   - done:null draws no done mark (a block with nothing to finish, such as a note).
   - plan(steps) numbers the shown steps 1, 2, 3… in the given order and marks the first required or recommended
     block that is not done as the current one. Pass null for a block that is not shown: it keeps no number.
   - note is plain text added to the done mark's explanation (what was chosen, or what is still missing). */
(function(root){
  'use strict';
  const LEVELS=['required','recommended','optional'];
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.('process_step.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const SHAPES={
    required:'<circle class="ps-shape" cx="10" cy="10" r="8.6"/><path class="ps-glyph" d="M10 5.3v5.7"/><circle class="ps-glyph-dot" cx="10" cy="14.4" r="1.2"/>',
    recommended:'<path class="ps-shape" d="M10 1.8 19 17.7H1Z"/><path class="ps-glyph" d="M10 7.3v4.9"/><circle class="ps-glyph-dot" cx="10" cy="14.8" r="1.1"/>',
    optional:'<circle class="ps-shape" cx="10" cy="10" r="8"/><path class="ps-glyph" d="M6.3 10h7.4"/>',
    done:'<circle class="ps-shape" cx="10" cy="10" r="8.6"/><path class="ps-glyph" d="m5.8 10.4 2.8 2.8 5.6-5.7"/>',
    todo:'<circle class="ps-shape" cx="10" cy="10" r="8"/>',
  };
  const levelOf=value=>LEVELS.includes(value)?value:'optional';
  const stateOf=step=>step?.done===true?'done':step?.done===false?'todo':'none';
  const orderOf=step=>Number.isInteger(step?.order)&&step.order>0?step.order:null;
  function levelName(level){return tr('level.'+level,{required:"Required",recommended:"Recommended",optional:"Optional"}[level]);}
  function levelTip(level){
    return tr('tip.'+level,{required:"Required: finish this block to move on.",recommended:"Recommended: you can skip it, but doing it makes the result more likely to be what you expect.",optional:"Optional: do this only when you need it."}[level]);
  }
  function stateTip(step){
    const state=stateOf(step),level=levelOf(step?.level);
    const base=state==='done'?tr('tip.done',"Done: this block is finished."):level==='optional'?tr('tip.todo_optional',"Not done: this block is optional, so you can leave it."):tr('tip.todo',"Not done yet.");
    const note=typeof step?.note==='string'?step.note.trim():'';
    return note?base+' '+note:base;
  }
  function orderTip(step){
    const order=orderOf(step);if(!order)return '';
    const text=tr('tip.order',"Suggested order: step {order}.",{order});
    return step.current===true?text+' '+tr('tip.current',"Do this one next."):text;
  }
  // Plain words for one block, for screen readers (the icons themselves are hidden from them).
  function spoken(step){
    const parts=[],order=orderOf(step),state=stateOf(step);
    if(order)parts.push(tr('spoken.order',"Step {order}",{order}));
    parts.push(levelName(levelOf(step?.level)));
    if(state!=='none')parts.push(state==='done'?tr('state.done',"Done"):tr('state.todo',"Not done"));
    if(step?.current===true)parts.push(tr('spoken.current',"do this next"));
    return parts.join(' · ');
  }
  const icon=(name,tip)=>'<span class="ps-icon" data-ps-icon="'+name+'" data-ps-tip="'+esc(tip)+'" aria-hidden="true"><svg viewBox="0 0 20 20" focusable="false">'+SHAPES[name]+'</svg></span>';
  // The attributes a block container carries, so its frame can follow the level and state.
  function attrs(step){
    const current=step?.current===true;
    return ' data-ps-level="'+levelOf(step?.level)+'" data-ps-state="'+stateOf(step)+'"'+(current?' data-ps-current="true"':'');
  }
  // One block's head: order and level at the left, the block's own title (caller-escaped HTML) in the middle,
  // the done mark at the right end.
  function head(step,titleHtml=''){
    const level=levelOf(step?.level),state=stateOf(step),order=orderOf(step);
    return '<div class="ps-head">'
      +(order?'<span class="ps-order" data-ps-tip="'+esc(orderTip(step))+'" aria-hidden="true">'+order+'</span>':'')
      +icon(level,levelTip(level))
      +'<span class="ps-sr">'+esc(spoken(step))+'</span>'
      +'<div class="ps-title">'+titleHtml+'</div>'
      +(state==='none'?'':icon(state,stateTip(step)))
      +'</div>';
  }
  function block(step,titleHtml,bodyHtml,{tag='section',className='',extra=''}={}){
    const name=/^[a-z]+$/.test(tag)?tag:'section';
    return '<'+name+' class="ps-block'+(className?' '+esc(className):'')+'"'+attrs(step)+extra+'>'+head(step,titleHtml)+'<div class="ps-body">'+bodyHtml+'</div></'+name+'>';
  }
  // Numbers the shown steps in order and marks the next one to do. Returns new objects; null entries stay null.
  function plan(steps){
    let order=0,current=false;
    return (Array.isArray(steps)?steps:[]).map(step=>{
      if(!step||typeof step!=='object')return null;
      const next={...step,level:levelOf(step.level),order:++order,current:false};
      if(!current&&next.level!=='optional'&&next.done===false){next.current=true;current=true;}
      return next;
    });
  }

  // One shared explanation bubble. It follows the pointer onto any [data-ps-tip] and sits in an open modal dialog
  // when the icon is inside one (outside nodes are inert there).
  let bubble=null,anchor=null,installed=false;
  function bubbleNode(){
    if(!bubble){bubble=root.document.createElement('div');bubble.className='ps-tip';bubble.id='process-step-tip';bubble.setAttribute('role','tooltip');bubble.hidden=true;}
    return bubble;
  }
  function place(){
    if(!anchor||!bubble||bubble.hidden)return;
    const box=anchor.getBoundingClientRect(),width=bubble.offsetWidth,height=bubble.offsetHeight;
    const viewWidth=root.innerWidth||root.document.documentElement.clientWidth,viewHeight=root.innerHeight||root.document.documentElement.clientHeight;
    const left=Math.max(8,Math.min(viewWidth-width-8,box.left+box.width/2-width/2));
    let top=box.bottom+6;if(top+height>viewHeight-8)top=box.top-height-6;
    bubble.style.left=Math.round(left)+'px';bubble.style.top=Math.round(Math.max(8,top))+'px';
  }
  function show(target){
    const text=target.getAttribute('data-ps-tip')||'';if(!text){hide();return;}
    const node=bubbleNode(),host=target.closest('dialog[open]')||root.document.body;
    if(node.parentNode!==host)host.append(node);
    node.textContent=text;node.hidden=false;anchor=target;place();
  }
  function hide(){anchor=null;if(bubble)bubble.hidden=true;}
  function install(){
    if(installed||!root.document?.addEventListener)return;
    installed=true;
    root.document.addEventListener('pointerover',event=>{
      const target=event.target?.closest?.('[data-ps-tip]');
      if(target){if(target!==anchor)show(target);}else if(anchor)hide();
    });
    root.document.addEventListener('pointerleave',hide);
    root.document.addEventListener('keydown',event=>{if(event.key==='Escape'&&anchor)hide();});
    root.addEventListener?.('scroll',hide,true);
    root.addEventListener?.('resize',hide);
  }
  install();
  const api={plan,head,block,attrs,spoken,levelTip,stateTip,orderTip,levels:LEVELS.slice(),hide};
  root.EfantasProcessSteps=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
