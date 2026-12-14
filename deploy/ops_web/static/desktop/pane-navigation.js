/* Reveal within user-scrollable panes. Hidden dock ancestors never move. */
(function(root){
  'use strict';
  const scrollable=value=>value==='auto'||value==='scroll';
  const highlighted=new WeakMap();
  let active=null,timer=null;
  function cancelHighlight(){
    if(timer!==null)root.clearTimeout?.(timer);timer=null;
    active?.classList?.remove('pane-navigation-target');
    active?.removeAttribute?.('data-pane-highlight');active=null;
  }
  function highlight(node,options={}){
    if(!node||node.isConnected===false||!node.classList||node.closest?.('.ide-app-menu,[role="menu"],.ide-command-items'))return false;
    const now=Date.now(),previous=highlighted.get(node);
    if(!options.force&&previous!==undefined&&now-previous<8000)return false;
    const restart=active===node;cancelHighlight();
    if(restart)void node.offsetWidth;
    highlighted.set(node,now);active=node;
    const animated=root.document?.body?.dataset.motion==='on'&&!root.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    node.classList.add('pane-navigation-target');
    node.setAttribute?.('data-pane-highlight',animated?'pulse':'static');
    timer=root.setTimeout?.(()=>{if(active===node)cancelHighlight();},2400);
    timer?.unref?.();return true;
  }
  function offset(start,end,minimum,maximum,align){
    if(align==='start')return start-minimum;
    if(align==='end')return end-maximum;
    if(align==='center')return (start+end-minimum-maximum)/2;
    if(start<minimum&&end>maximum)return 0;
    if(start<minimum)return start-minimum;
    if(end>maximum)return end-maximum;
    return 0;
  }
  function reveal(node,options={}){
    if(!node||node.isConnected===false||typeof node.getBoundingClientRect!=='function')return false;
    const doc=node.ownerDocument||root.document,view=doc?.defaultView||root;
    const block=['start','end','center','nearest'].includes(options.block)?options.block:'nearest';
    const inline=['start','end','center','nearest'].includes(options.inline)?options.inline:'nearest';
    for(let pane=node.parentElement;pane;pane=pane.parentElement){
      if(pane===doc?.scrollingElement||pane===doc?.documentElement||pane===doc?.body)continue;
      const style=view.getComputedStyle?.(pane);if(!style)continue;
      const x=scrollable(style.overflowX)&&pane.scrollWidth>pane.clientWidth;
      const y=scrollable(style.overflowY)&&pane.scrollHeight>pane.clientHeight;
      if(!x&&!y)continue;
      const target=node.getBoundingClientRect(),rect=pane.getBoundingClientRect();
      const left=rect.left+(pane.clientLeft||0),top=rect.top+(pane.clientTop||0);
      // Synchronous panel movement keeps nested-pane geometry accurate. Native
      // smooth scrollIntoView can additionally scroll hidden Dockview parents.
      if(x){const next=pane.scrollLeft+offset(target.left,target.right,left,left+pane.clientWidth,inline);pane.scrollLeft=Math.max(0,Math.min(pane.scrollWidth-pane.clientWidth,next));}
      if(y){const next=pane.scrollTop+offset(target.top,target.bottom,top,top+pane.clientHeight,block);pane.scrollTop=Math.max(0,Math.min(pane.scrollHeight-pane.clientHeight,next));}
    }
    if(options.highlight!==false)highlight(node);
    return true;
  }
  function focus(node,options={}){
    if(!node||node.isConnected===false)return false;
    if(options.reveal!==false)reveal(node,options);
    node.focus?.({preventScroll:true});
    return true;
  }
  const api={reveal,focus,highlight,cancelHighlight};root.EfantasPaneNavigation=api;
  if(typeof module!=='undefined'&&module.exports)module.exports={...api,offset};
})(globalThis);
