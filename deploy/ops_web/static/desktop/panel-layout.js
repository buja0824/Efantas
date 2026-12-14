/* Local presentation only. Resizing never re-renders forms or sends commands. */
(function(root) {
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t('panel_layout.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const key='panel-layout-v1', defaults={version:1,sidebar:222,assistant:350,workflow:220};
  const ranges={sidebar:[72,420],assistant:[240,680],workflow:[88,420]};
  const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
  function normalize(value) {
    const result={...defaults};
    if(!value||value.version!==1||Array.isArray(value))return result;
    for(const id of Object.keys(ranges))if(typeof value[id]==='number'&&Number.isFinite(value[id]))
      result[id]=Math.round(clamp(value[id],...ranges[id]));
    return result;
  }
  function measure(preferred,width,height,chrome=92,visible=true,workflowVisible=true) {
    const p=normalize(preferred),gap=8;
    const sideMax=Math.max(72,Math.min(420,width-360-gap));
    const sidebar=clamp(p.sidebar,72,sideMax),appWidth=Math.max(0,width-sidebar-gap);
    const drawer=visible&&appWidth<608;
    const assistantMax=Math.max(0,Math.min(680,appWidth-(drawer?gap:368)));
    const assistantMin=Math.min(240,assistantMax);
    const assistant=clamp(p.assistant,assistantMin,assistantMax);
    const available=Math.max(0,height-chrome-gap);
    // Leave room for the assistant's composer and the central working area.
    const bottomMax=Math.max(0,Math.min(420,available*.55,available-320));
    const bottomMin=Math.min(88,bottomMax);
    const workflow=workflowVisible?clamp(p.workflow,bottomMin,bottomMax):0;
    return {sidebar,assistant,workflow,workflowVisible,drawer,visible,appWidth,
      main:Math.max(0,appWidth-(visible&&!drawer?assistant+gap:0)),
      limits:{sidebar:[72,sideMax],assistant:[assistantMin,assistantMax],workflow:[bottomMin,bottomMax]}};
  }
  function mount() {
    const doc=root.document,body=doc.body,sidebar=doc.querySelector('.sidebar'),assistant=doc.querySelector('#assistant-panel');
    const main=doc.querySelector('#main'),progress=doc.querySelector('#workflow-progress');
    const prefs=root.EfantasPlatform.preferences;
    const saved=prefs.get(key,null),visibilityKey='workflow-pane-open-v1',storedOpen=prefs.get(visibilityKey,null);
    let preferred=normalize(saved),layout,drag=null,frame=0,closed=false;
    // Existing resized layouts remain open; new profiles begin with a compact
    // bar. Visibility is saved separately from the user's preferred height.
    let bottomOpen=typeof storedOpen==='boolean'?storedOpen:!!(saved&&saved.version===1);
    const bottomToggle=doc.querySelector('#workflow-toggle');
    const handles=Object.fromEntries(Object.keys(ranges).map(id=>[id,doc.querySelector('#'+id+'-resizer')]));
    const announce=message=>{doc.querySelector('#announcer').textContent=message;};
    function apply() {
      frame=0;if(closed)return;
      progress.hidden=!bottomOpen;handles.workflow.hidden=!bottomOpen;
      bottomToggle.setAttribute('aria-expanded',String(bottomOpen));
      bottomToggle.textContent=bottomOpen?tr('collapse',"Hide guidance and activity"):tr('expand',"Show guidance and activity");
      const chrome=doc.querySelector('.app-bar').getBoundingClientRect().height+doc.querySelector('.status-bar').getBoundingClientRect().height+(doc.querySelector('.lifecycle-bar')?.getBoundingClientRect().height||0)+(doc.querySelector('.workflow-togglebar')?.getBoundingClientRect().height||0);
      layout=measure(preferred,doc.documentElement.clientWidth,root.innerHeight,chrome,!assistant.hidden,bottomOpen);
      body.dataset.panelLayout='ready';body.dataset.assistantDrawer=String(layout.drawer);
      for(const id of Object.keys(ranges)) {
        const value=Math.round(layout[id]);
        body.style.setProperty('--'+id+'-size',value+'px');
        handles[id].setAttribute('aria-valuemin',String(Math.round(layout.limits[id][0])));
        handles[id].setAttribute('aria-valuemax',String(Math.round(layout.limits[id][1])));
        handles[id].setAttribute('aria-valuenow',String(value));
        handles[id].setAttribute('aria-valuetext',tr('pixels',"{value} pixels",{value}));
      }
      handles.assistant.hidden=assistant.hidden;
      sidebar.dataset.paneSize=layout.sidebar<152?'compact':'wide';
      main.dataset.paneSize=layout.main<560?'compact':layout.main<900?'medium':'wide';
      assistant.dataset.paneSize=layout.assistant<310?'compact':'wide';
      progress.dataset.paneSize=layout.appWidth<760?'compact':'wide';
      progress.dataset.paneHeight=layout.workflow>230?'expanded':'compact';
      body.dataset.appNarrow=String(layout.appWidth<680);
    }
    function schedule(){if(!frame&&!closed)frame=root.requestAnimationFrame(apply);}
    const toggleBottom=()=>{finish(true);bottomOpen=!bottomOpen;prefs.set(visibilityKey,bottomOpen);schedule();};
    bottomToggle.addEventListener('click',toggleBottom);
    function save() {
      try{prefs.setStored(key,preferred);}
      catch(_){announce(tr('save_failed',"Layout applied to this window, but it could not be saved for next time."));}
    }
    function change(id,value) {
      preferred[id]=Math.round(clamp(value,...layout.limits[id]));schedule();
    }
    function finish(cancel=false) {
      if(!drag)return;
      const active=drag;drag=null;
      if(cancel)preferred=active.preferred;else save();
      body.removeAttribute('data-resizing');
      const handle=handles[active.id];
      if(handle.hasPointerCapture(active.pointer))handle.releasePointerCapture(active.pointer);
      schedule();
    }
    for(const [id,handle] of Object.entries(handles)) {
      handle.addEventListener('pointerdown',event=>{
        if(event.button!==0||drag)return;
        // CSS prevents selection/scrolling while the separator keeps focus.
        handle.focus({preventScroll:true});
        drag={id,pointer:event.pointerId,start:id==='workflow'?event.clientY:event.clientX,value:layout[id],preferred:{...preferred}};
        handle.setPointerCapture(event.pointerId);body.dataset.resizing=id;
      });
      handle.addEventListener('pointermove',event=>{
        if(!drag||drag.pointer!==event.pointerId)return;
        const delta=(id==='workflow'?event.clientY:event.clientX)-drag.start;
        change(id,drag.value+(id==='sidebar'?delta:-delta));
      });
      handle.addEventListener('pointerup',()=>finish());
      handle.addEventListener('pointercancel',()=>finish(true));
      handle.addEventListener('lostpointercapture',()=>finish(true));
      handle.addEventListener('keydown',event=>{
        if(event.key==='Escape'&&drag){event.preventDefault();finish(true);return;}
        const positive=id==='sidebar'?'ArrowRight':id==='assistant'?'ArrowLeft':'ArrowUp';
        const negative=id==='sidebar'?'ArrowLeft':id==='assistant'?'ArrowRight':'ArrowDown';
        if(![positive,negative,'Home','End','Enter'].includes(event.key))return;
        event.preventDefault();
        if(event.key==='Enter')preferred[id]=defaults[id];
        else change(id,event.key==='Home'?layout.limits[id][0]:event.key==='End'?layout.limits[id][1]:layout[id]+(event.key===positive?1:-1)*(event.shiftKey?48:16));
        save();schedule();
      });
    }
    const observer=new ResizeObserver(schedule);
    observer.observe(doc.documentElement);observer.observe(doc.querySelector('.app-bar'));observer.observe(doc.querySelector('.status-bar'));
    const hidden=new MutationObserver(()=>{if(assistant.hidden&&drag?.id==='assistant')finish(true);schedule();});
    hidden.observe(assistant,{attributes:true,attributeFilter:['hidden']});
    root.addEventListener('resize',schedule);
    doc.addEventListener('app-locale-changed',schedule);
    root.addEventListener('blur',()=>finish(true));
    doc.addEventListener('click',event=>{
      if(event.target.closest('[data-reset-panel-layout]')){finish(true);preferred={...defaults};bottomOpen=false;prefs.set(visibilityKey,false);save();schedule();announce(tr('reset',"Panel sizes reset and the bottom pane collapsed."));}
    });
    root.addEventListener('pagehide',()=>{finish(true);closed=true;bottomToggle.removeEventListener('click',toggleBottom);doc.removeEventListener('app-locale-changed',schedule);observer.disconnect();hidden.disconnect();root.cancelAnimationFrame(frame);},{once:true});
    root.EfantasPanels={snapshot:()=>({preferred:{...preferred},actual:{...layout},dragging:!!drag}),reset(){finish(true);preferred={...defaults};bottomOpen=false;prefs.set(visibilityKey,false);save();schedule();}};
    apply();
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={normalize,measure,defaults};
  if(root.document&&root.EfantasPlatform)root.EfantasPlatform.ready.then(()=>{
    // One layout owner at a time. A failed Dockview bootstrap restores this layout.
    if(['requested','ready'].includes(root.document.body.dataset.workbenchShell))
      root.document.addEventListener('workbench-shell-failed',mount,{once:true});
    else mount();
  });
})(globalThis);
