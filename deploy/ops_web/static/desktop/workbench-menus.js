/* App menus dispatch existing commands; they never call execution services. */
(function(root){
  'use strict';
  let sequence=0;
  const commandId=value=>typeof value==='string'&&/^[A-Za-z][\w:.-]{0,127}$/.test(value);
  const text=(value,fallback='')=>typeof value==='string'?value.slice(0,300):fallback;
  function flag(value,fallback){try{return typeof value==='function'?!!value():value===undefined?fallback:!!value;}catch(_){return false;}}
  function items(value){
    if(typeof value==='function'){try{value=value();}catch(_){value=[];}}
    if(!Array.isArray(value))return [];
    return value.slice(0,200).flatMap(item=>{
      if(!item||typeof item!=='object')return [];
      if(item.type==='separator'||item.type==='heading')return [{type:item.type,label:text(item.label),labelKey:text(item.labelKey)}];
      const command=item.command||item.id;
      if(!commandId(command))return [];
      return [{id:text(item.id,command),command,label:text(item.label,command),labelKey:text(item.labelKey),shortcut:text(item.shortcut),enabled:flag(item.enabled,true),checked:item.checked===undefined?undefined:flag(item.checked,false),type:item.type==='checkbox'?'checkbox':'command'}];
    });
  }
  function normalizeMenus(value){
    if(typeof value==='function'){try{value=value();}catch(_){value=[];}}
    if(!Array.isArray(value))return [];
    const seen=new Set();
    return value.slice(0,30).flatMap(menu=>{
      if(!menu||!commandId(menu.id)||menu.id==='more'||seen.has(menu.id))return [];
      seen.add(menu.id);
      return [{id:menu.id,label:text(menu.label,menu.id),labelKey:text(menu.labelKey),items:items(menu.items)}];
    });
  }
  function visibleCount(widths,available,moreWidth=64,gap=4){
    available=Math.max(0,Number.isFinite(available)?available:0);
    const sizes=widths.map(value=>Math.max(0,Number.isFinite(value)?value:0));
    if(sizes.reduce((sum,width)=>sum+width,0)+Math.max(0,sizes.length-1)*gap<=available)return sizes.length;
    let used=Math.max(0,moreWidth),count=0;
    for(const width of sizes){if(used+gap+width>available)break;used+=gap+width;count++;}
    return count;
  }
  function popupPosition({x,y,width,height,viewportWidth,viewportHeight,margin=8}){
    const finite=(value,fallback)=>Number.isFinite(value)?value:fallback;
    const vw=Math.max(0,finite(viewportWidth,0)),vh=Math.max(0,finite(viewportHeight,0));
    const pad=Math.max(0,Math.min(finite(margin,8),vw/2,vh/2));
    const maxWidth=Math.max(0,vw-pad*2),maxHeight=Math.max(0,vh-pad*2);
    const w=Math.min(maxWidth,Math.max(0,finite(width,0))),h=Math.min(maxHeight,Math.max(0,finite(height,0)));
    return {left:Math.max(pad,Math.min(finite(x,pad),vw-pad-w)),top:Math.max(pad,Math.min(finite(y,pad),vh-pad-h)),maxWidth,maxHeight};
  }
  function nativeContext(target,selection){
    if(!target||typeof target.closest!=='function')return true;
    if(target.isContentEditable||target.closest('input,textarea,select,option,[contenteditable]:not([contenteditable="false"]),[role="textbox"]'))return true;
    if(target.closest('a[href],pre,code,[data-native-context]'))return true;
    if(selection&&String(selection).trim()&&target.closest('p,article,section,[role="document"]'))return true;
    return false;
  }
  function contextType(target){
    const block=target?.closest?.('.pt-node[data-key]');
    if(block?.closest?.('#main'))return 'block';
    if(target?.closest?.('.dv-tab'))return 'tab';
    if(target?.closest?.('.app-bar,.ide-menu-row'))return 'header';
    return target?.matches?.('.ide-work-area,#workbench-dock,.dv-groupview,.ide-dock-content,#main,#workspace-sidebar,.ide-activitybar,.status-bar')?'background':null;
  }
  function mount(options){
    const container=options?.container,doc=container?.ownerDocument;
    if(!doc||typeof options.execute!=='function')throw new TypeError('App menus need a container and execute callback');
    const win=doc.defaultView||root,instance=++sequence;
    let disposed=false,popup=null,activeMenu=null,trigger=null,context=null,returnFocus=null,altPending=false,frame=0;
    let buttons=[],overflowIds=[];
    const cleanups=[];
    const tr=(key,fallback)=>text(options.translate?.(key,fallback),fallback);
    const label=value=>value.labelKey?tr(value.labelKey,value.label):value.label;
    const allMenus=()=>normalizeMenus(options.menus);
    function listen(target,type,callback,extra){target.addEventListener(type,callback,extra);cleanups.push(()=>target.removeEventListener(type,callback,extra));}
    function focusable(){return buttons.filter(button=>!button.hidden);}
    function selectHeader(button){for(const item of buttons)item.tabIndex=item===button?0:-1;button?.focus();}
    function close(restore=false){
      const previous=trigger;
      popup?.remove();popup=null;activeMenu=null;context=null;trigger=null;
      for(const button of buttons)button.setAttribute('aria-expanded','false');
      if(restore&&previous?.isConnected)selectHeader(previous);
      else if(restore&&returnFocus?.isConnected)returnFocus.focus?.();
    }
    function focus(){
      returnFocus=doc.activeElement;close();const first=focusable()[0];selectHeader(first);return !!first;
    }
    function fit(){
      frame=0;if(disposed||!container.clientWidth)return;
      const main=buttons.filter(button=>button.dataset.workbenchMenu!=='more'),more=buttons.find(button=>button.dataset.workbenchMenu==='more');
      if(!more)return;
      const focused=doc.activeElement;
      for(const button of buttons)button.hidden=false;
      const gap=parseFloat(win.getComputedStyle?.(container)?.columnGap)||4;
      const count=visibleCount(main.map(button=>button.getBoundingClientRect().width),container.clientWidth,more.getBoundingClientRect().width,gap);
      overflowIds=main.slice(count).map(button=>button.dataset.workbenchMenu);
      main.forEach((button,index)=>{button.hidden=index>=count;});more.hidden=count===main.length;
      if(focused&&buttons.includes(focused)&&focused.hidden){close();selectHeader(more);}
      if(!focusable().some(button=>button.tabIndex===0)){const first=focusable()[0];if(first)first.tabIndex=0;}
    }
    function scheduleFit(){
      if(disposed||frame)return;
      frame=win.requestAnimationFrame?win.requestAnimationFrame(fit):win.setTimeout(fit,0);
    }
    function menuRows(){return popup?[...popup.querySelectorAll('[role="menuitem"],[role="menuitemcheckbox"]')]:[];}
    function position(x,y){
      if(!popup)return;
      const vw=doc.documentElement.clientWidth||win.innerWidth,vh=doc.documentElement.clientHeight||win.innerHeight;
      popup.style.maxWidth=Math.max(0,vw-16)+'px';popup.style.maxHeight=Math.max(0,vh-16)+'px';popup.style.minWidth=Math.min(220,Math.max(0,vw-16))+'px';
      const rect=popup.getBoundingClientRect(),placed=popupPosition({x,y,width:rect.width,height:rect.height,viewportWidth:vw,viewportHeight:vh});
      popup.style.left=placed.left+'px';popup.style.top=placed.top+'px';
      popup.style.maxWidth=placed.maxWidth+'px';popup.style.maxHeight=placed.maxHeight+'px';
    }
    function activate(item){
      if(!item.enabled)return;
      const selected=context;
      close(true);
      options.execute(item.command,selected);
    }
    function show(entries,anchor,selected,{x,y,last=false,ariaLabel}={}){
      close();
      if(!entries.some(item=>item.command))return false;
      trigger=anchor||null;context=selected;activeMenu=selected.type==='menubar'?selected.menuId:null;
      popup=doc.createElement('div');popup.className='ide-app-menu';popup.setAttribute('role','menu');popup.setAttribute('aria-label',ariaLabel||tr('menus.context',"Context actions"));popup.style.position='fixed';
      if(anchor){anchor.setAttribute('aria-expanded','true');popup.setAttribute('aria-labelledby',anchor.id);}
      for(const item of entries){
        if(item.type==='separator'||item.type==='heading'){
          const row=doc.createElement('div');row.className=item.type==='separator'?'ide-menu-separator':'ide-menu-group';row.setAttribute('role',item.type==='separator'?'separator':'presentation');
          if(item.type==='heading')row.textContent=label(item);popup.append(row);continue;
        }
        const row=doc.createElement('button');row.type='button';row.className='ide-menu-item';row.dataset.menuCommand=item.command;row.tabIndex=-1;
        const checkable=item.type==='checkbox'||item.checked!==undefined;
        row.setAttribute('role',checkable?'menuitemcheckbox':'menuitem');row.setAttribute('aria-disabled',String(!item.enabled));
        if(checkable)row.setAttribute('aria-checked',String(!!item.checked));
        const check=doc.createElement('span');check.className='ide-menu-check';check.setAttribute('aria-hidden','true');check.textContent=item.checked?'✓':'';
        const caption=doc.createElement('span');caption.className='ide-menu-label';caption.textContent=label(item);row.append(check,caption);
        if(item.shortcut){const shortcut=doc.createElement('kbd');shortcut.className='ide-menu-shortcut';shortcut.textContent=item.shortcut;row.append(shortcut);}
        row.addEventListener('click',()=>activate(item));popup.append(row);
      }
      doc.body.append(popup);
      const rect=anchor?.getBoundingClientRect();position(x??rect?.left??8,y??(rect?rect.bottom+4:8));
      const rows=menuRows();(last?rows.at(-1):rows[0])?.focus();return true;
    }
    function openMenu(id,button,last=false){
      const menus=allMenus();
      if(id==='more'){
        const hidden=menus.filter(menu=>overflowIds.includes(menu.id));
        const entries=hidden.flatMap((menu,index)=>[...(index?[{type:'separator'}]:[]),{type:'heading',label:menu.label,labelKey:menu.labelKey},...menu.items]);
        return show(entries,button,{type:'menubar',menuId:'more'},{last,ariaLabel:tr('menus.more',"More")});
      }
      const menu=menus.find(menu=>menu.id===id);
      return menu?show(menu.items,button,{type:'menubar',menuId:menu.id},{last,ariaLabel:label(menu)}):false;
    }
    function openContext(event,resolved){
      if(nativeContext(event?.target,win.getSelection?.())||!resolved)return false;
      const entries=items(resolved.items);
      if(!entries.some(item=>item.command))return false;
      event?.preventDefault();returnFocus=doc.activeElement;
      return show(entries,null,{type:resolved.type||'background',target:event.target,data:resolved.data},{x:event.clientX,y:event.clientY,ariaLabel:text(resolved.label,tr('menus.context',"Context actions"))});
    }
    function refresh(){
      if(disposed)return;close();container.replaceChildren();buttons=[];
      container.classList.add('ide-menubar');container.setAttribute('role','menubar');container.setAttribute('aria-label',tr('menus.bar',"Application menu"));
      for(const menu of [...allMenus(),{id:'more',label:tr('menus.more',"More")}]){
        const button=doc.createElement('button');button.type='button';button.className='ide-menu-trigger';button.dataset.workbenchMenu=menu.id;button.id='workbench-menu-'+instance+'-'+menu.id;
        button.textContent=label(menu);button.setAttribute('role','menuitem');button.setAttribute('aria-haspopup','menu');button.setAttribute('aria-expanded','false');button.tabIndex=buttons.length?-1:0;
        if(menu.id==='more')button.hidden=true;
        button.addEventListener('click',()=>{if(popup&&activeMenu===menu.id)close(true);else openMenu(menu.id,button);});
        button.addEventListener('pointerenter',()=>{if(popup&&activeMenu&&activeMenu!==menu.id)openMenu(menu.id,button);});
        buttons.push(button);container.append(button);
      }
      scheduleFit();
    }
    function keydown(event){
      if(event.key==='Alt'&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey){altPending=true;return;}
      if(event.key!=='Alt')altPending=false;
      if(event.key==='F10'&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!doc.querySelector('dialog[open]')){event.preventDefault();focus();return;}
      const inBar=container.contains(event.target),inPopup=!!popup?.contains(event.target);
      if(!inBar&&!inPopup)return;
      const headers=focusable(),index=headers.indexOf(inBar?event.target:trigger);
      if(['ArrowLeft','ArrowRight'].includes(event.key)&&(inBar||activeMenu)){
        event.preventDefault();const next=headers[(Math.max(0,index)+(event.key==='ArrowRight'?1:-1)+headers.length)%headers.length];
        if(next){const reopen=!!popup;selectHeader(next);if(reopen)openMenu(next.dataset.workbenchMenu,next);}return;
      }
      if(event.key==='Escape'){event.preventDefault();if(popup)close(true);else returnFocus?.focus?.();return;}
      if(event.key==='Tab'){close(true);return;}
      if(inBar){
        if(['ArrowDown','ArrowUp','Enter',' '].includes(event.key)){event.preventDefault();openMenu(event.target.dataset.workbenchMenu,event.target,event.key==='ArrowUp');}
        if(event.key==='Home'||event.key==='End'){event.preventDefault();selectHeader(event.key==='Home'?headers[0]:headers.at(-1));}
        return;
      }
      const rows=menuRows(),current=rows.indexOf(event.target);
      if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
        event.preventDefault();const next=event.key==='Home'?rows[0]:event.key==='End'?rows.at(-1):rows[(current+(event.key==='ArrowDown'?1:-1)+rows.length)%rows.length];next?.focus({preventScroll:true});root.EfantasPaneNavigation?.reveal(next,{block:'nearest'});
      }else if(event.key==='Enter'||event.key===' '){event.preventDefault();event.target.click();}
    }
    function outside(event){if(popup&&!container.contains(event.target)&&!popup.contains(event.target))close();}
    listen(doc,'keydown',keydown);
    listen(doc,'keyup',event=>{if(event.key==='Alt'&&altPending){altPending=false;if(!doc.querySelector('dialog[open]')){event.preventDefault();focus();}}});
    listen(doc,'pointerdown',outside,true);listen(doc,'click',outside,true);
    listen(doc,'contextmenu',event=>{
      if(nativeContext(event.target,win.getSelection?.()))return;
      const type=contextType(event.target);if(!type||typeof options.resolveContext!=='function')return;
      const resolved=options.resolveContext({type,target:event.target,event});if(resolved)openContext(event,{...resolved,type:resolved.type||type});
    });
    listen(doc,'app-locale-changed',refresh);
    listen(win,'resize',()=>{close();scheduleFit();});listen(win,'blur',()=>{altPending=false;close();});
    const observer=win.ResizeObserver?new win.ResizeObserver(()=>{close();scheduleFit();}):null;observer?.observe(container);
    function dispose(){if(disposed)return;disposed=true;close();observer?.disconnect();if(frame)(win.cancelAnimationFrame||win.clearTimeout).call(win,frame);for(const cleanup of cleanups)cleanup();container.replaceChildren();}
    listen(win,'pagehide',dispose,{once:true});refresh();
    return {refresh,close,focus,dispose,openContext};
  }
  const api={mount,normalizeMenus,visibleCount,popupPosition,nativeContext,contextType};
  root.EfantasWorkbenchMenus=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
