/* Display-only punctuation. Never rewrite inputs, IDs, paths, code or exports. */
(function(root){
  'use strict';
  const prose=value=>String(value).replace(/[ \t]*\u2014[ \t]*/g,' · ');
  function tidy(container){
    if(!container?.isConnected)return;
    const walker=document.createTreeWalker(container,NodeFilter.SHOW_TEXT);
    const nodes=[];let node;
    while((node=walker.nextNode())){
      const parent=node.parentElement;
      if(parent&&!parent.closest('script,style,textarea,input,pre,code,[contenteditable],.gc-model,.gc-model-full,.lg-model,[data-preserve-text]')&&node.data.includes('\u2014'))nodes.push(node);
    }
    nodes.forEach(n=>{n.data=prose(n.data);});
  }
  let pending=new Set(),scheduled=false;
  function schedule(node){
    if(!node?.isConnected)return;
    pending.add(node.nodeType===Node.TEXT_NODE?node.parentElement:node);
    if(scheduled)return;scheduled=true;
    queueMicrotask(()=>{scheduled=false;const values=[...pending];pending.clear();values.forEach(tidy);});
  }
  if(typeof document!=='undefined'){
    new MutationObserver(records=>records.forEach(r=>{
      if(r.type==='characterData')schedule(r.target);
      else r.addedNodes.forEach(schedule);
    })).observe(document.body,{subtree:true,childList:true,characterData:true});
    tidy(document.body);
  }
  root.EfantasDisplayCopy={prose};
  if(typeof module!=='undefined')module.exports={prose};
})(globalThis);
