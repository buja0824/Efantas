/* In-app image viewer: enlarges an image the page already shows, with zoom and pan inside the app window.
   Qt turns off full screen and new windows here, so this is a modal <dialog>. It never fetches, stores or
   saves anything. It mirrors the page image's current picture, so a refreshed or face-blurred frame
   replaces the old one at once, and it shows nothing once that image leaves the page.
   A page can also let the reader choose a region of its picture here (registerRegion): the page says whether that is
   possible now, which region is in use, and applies or clears one; the viewer only draws the region and measures the
   drag, in fractions of the whole picture ([x, y, width, height]), so zoom and scrolling never change the result. */
(function(root) {
  'use strict';
  const t=(key,fallback,values={})=>root.EfantasLocale?.t?.('viewer.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  // Only a picture the page itself shows as inline JPEG, PNG or WebP data: never an address that could load something.
  const SAFE=/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/;
  // MARK: a drag smaller than this on screen (px), in either direction, is a click and chooses nothing.
  const STEP=1.25,MAX=8,MARK=4;
  const svg=path=>'<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+path+'</svg>';
  const icons={in:svg('<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.3-4.3M11 8v6M8 11h6"/>'),out:svg('<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.3-4.3M8 11h6"/>'),
    fit:svg('<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>'),close:svg('<path d="M6 6l12 12M18 6L6 18"/>'),
    region:svg('<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/><path d="M9 9h6v6H9z"/>')};
  let view=null,installed=false;
  // Region choosers by viewer key: {available() -> bool, region() -> [x,y,w,h] or null, apply(region), clear(), step()?}.
  const regions=new Map();

  // Every element with this key, in page order; the first one that still shows an allowed picture wins.
  function find(key) {
    if(!root.document||typeof key!=='string'||!key)return null;
    for(const holder of root.document.querySelectorAll('[data-viewer-key]')){
      if(holder.getAttribute('data-viewer-key')!==key||view?.dialog?.contains(holder))continue;
      const img=holder.matches?.('img')?holder:holder.querySelector?.('img'),src=img?.getAttribute?.('src')||'';
      if(img&&img.isConnected!==false&&!img.hidden&&!img.closest?.('[hidden]')&&SAFE.test(src))return {holder,img,src};
    }
    return null;
  }
  // A region is [x, y, width, height] in fractions of the whole picture, inside it and not empty.
  function normalRegion(value) {
    return Array.isArray(value)&&value.length===4&&value.every(Number.isFinite)&&value[0]>=0&&value[1]>=0&&value[2]>0&&value[3]>0
      &&value[0]+value[2]<=1.000001&&value[1]+value[3]<=1.000001?value.slice():null;
  }
  // Where a pointer is on the picture's box as it is drawn now (zoomed and scrolled), in fractions, kept on the picture.
  function pointOn(box,x,y) {
    if(!box||!(box.width>0&&box.height>0)||![x,y].every(Number.isFinite))return null;
    const clamp=n=>Math.max(0,Math.min(1,n));
    return {x:clamp((x-box.left)/box.width),y:clamp((y-box.top)/box.height)};
  }
  // The rectangle between two such points, dragged in any direction.
  function regionBetween(a,b) {
    if(!a||!b)return null;
    return normalRegion([Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(a.x-b.x),Math.abs(a.y-b.y)]);
  }
  function markup() {
    const tool=(action,label,icon,text='',extra='')=>'<button type="button" class="button secondary-button iv-tool'+(text?'':' iv-icon')+'" data-iv-action="'+action+'" aria-label="'+esc(label)+'" title="'+esc(label)+'"'+extra+'>'+icon+(text?'<span>'+esc(text)+'</span>':'')+'</button>';
    // Region tools show only while the page's region chooser for this image can be used.
    return '<header class="iv-head"><h2 id="image-viewer-title" class="iv-title"></h2>'
      +'<div class="iv-region-tools" role="group" aria-label="'+esc(t('region_tools',"Region selection"))+'" hidden><span class="iv-region-step"></span>'
      +tool('region',t('region',"Select region"),icons.region,t('region',"Select region"),' aria-pressed="false"')+tool('region-clear',t('region_clear',"Use the whole scene"),'',t('region_clear',"Use the whole scene"),' disabled')+'</div>'
      +'<div class="iv-tools" role="toolbar" aria-label="'+esc(t('tools',"Image zoom"))+'">'
      +tool('out',t('zoom_out',"Zoom out"),icons.out)+'<output class="iv-zoom" aria-live="polite"></output>'+tool('in',t('zoom_in',"Zoom in"),icons.in)
      +tool('fit',t('fit',"Fit to window"),icons.fit,t('fit_short',"Fit"))+tool('actual',t('actual',"Actual size (100%)"),'','100%')
      +tool('close',t('close',"Close"),icons.close,t('close',"Close"))+'</div></header>'
      +'<div class="iv-stage" tabindex="0" role="group" aria-label="'+esc(t('stage',"Enlarged image. Drag or use the arrow keys to move it."))+'"><div class="iv-canvas" hidden><img class="iv-image" alt="" draggable="false" hidden><div class="iv-region-box" hidden></div></div>'
      +'<p class="iv-empty" role="status" hidden>'+esc(t('gone',"This image is no longer shown in the app. Close this view and open it again from the page."))+'</p></div>'
      +'<footer class="iv-foot"><p class="iv-help">'+esc(t('help',"Drag to move. Ctrl + wheel, or the + and − keys, zoom. 0 fits the window, 1 shows actual size, Esc closes."))+'</p><p class="iv-region-help" hidden></p><p class="iv-note" hidden></p></footer>';
  }
  function fitScale(size) {
    const box=view.stage.getBoundingClientRect();
    const scale=Math.min((box.width-16)/size.w,(box.height-16)/size.h);
    return Number.isFinite(scale)&&scale>0?scale:1;
  }
  function apply(anchor) {
    const size=view?.size;if(!size)return;
    const {image,stage}=view,low=Math.min(.1,fitScale(size));
    view.scale=Math.min(MAX,Math.max(low,view.scale));
    let point=null;
    if(anchor){const box=image.getBoundingClientRect();if(box.width>0&&box.height>0)point={fx:(anchor.x-box.left)/box.width,fy:(anchor.y-box.top)/box.height,...anchor};}
    image.style.width=Math.max(1,Math.round(size.w*view.scale))+'px';image.style.height=Math.max(1,Math.round(size.h*view.scale))+'px';
    // Keep the point under the pointer (or the middle of the view) in place while zooming.
    if(point){const box=image.getBoundingClientRect();stage.scrollLeft+=box.left+point.fx*box.width-point.x;stage.scrollTop+=box.top+point.fy*box.height-point.y;}
    view.zoom.textContent=t('zoom_level',"{zoom}%",{zoom:Math.round(view.scale*100)});
    view.dialog.querySelector('[data-iv-action=out]').disabled=view.scale<=low+1e-6;
    view.dialog.querySelector('[data-iv-action=in]').disabled=view.scale>=MAX-1e-6;
    view.dialog.querySelector('[data-iv-action=fit]').setAttribute('aria-pressed',String(view.fit));
    stage.classList.toggle('iv-pannable',stage.scrollWidth>stage.clientWidth+1||stage.scrollHeight>stage.clientHeight+1);
  }
  function layout() {
    if(!view)return;
    const w=view.image.naturalWidth,h=view.image.naturalHeight;if(!(w>0&&h>0))return;
    // A sharper frame of the same scene keeps its shown size; the percentage follows the new pixels.
    if(view.size&&!view.fit&&view.size.w!==w)view.scale*=view.size.w/w;
    view.size={w,h};
    if(view.fit)view.scale=fitScale(view.size);
    apply();
  }
  function centre() { const box=view.stage.getBoundingClientRect();return {x:box.left+box.width/2,y:box.top+box.height/2}; }
  function zoomBy(factor,x,y) { if(!view?.size)return;view.fit=false;view.scale*=factor;apply(x===undefined?centre():{x,y}); }
  function actual() { if(!view?.size)return;view.fit=false;view.scale=1;apply(centre()); }
  function fit() { if(!view?.size)return;view.fit=true;view.scale=fitScale(view.size);apply(); }
  function sync() {
    if(!view)return;
    view.queued=false;
    const source=find(view.key),holder=source?.holder||null;
    const caption=holder?.getAttribute('data-viewer-caption')||source?.img.getAttribute('alt')||t('title',"Enlarged image");
    if(view.title.textContent!==caption)view.title.textContent=caption;
    const note=source?holder.getAttribute('data-viewer-note')||'':'';
    if(view.note.textContent!==note)view.note.textContent=note;
    view.note.hidden=!note;
    if(!source){
      // Never keep a picture the page no longer shows (another result, a stopped input, a blurred copy pending).
      view.image.removeAttribute('src');view.image.hidden=true;view.canvas.hidden=true;view.empty.hidden=false;view.size=null;view.zoom.textContent='';
      for(const action of ['out','in','fit','actual'])view.dialog.querySelector('[data-iv-action='+action+']').disabled=true;
      paintRegion();
      return;
    }
    view.empty.hidden=true;view.image.hidden=false;view.canvas.hidden=false;
    if(view.image.getAttribute('alt')!==caption)view.image.setAttribute('alt',caption);
    if(view.image.getAttribute('src')!==source.src){
      view.image.setAttribute('src',source.src);
      view.dialog.querySelector('[data-iv-action=fit]').disabled=false;view.dialog.querySelector('[data-iv-action=actual]').disabled=false;
    }
    paintRegion();
  }
  function call(provider,name,...args) {
    try{return typeof provider?.[name]==='function'?provider[name](...args):undefined;}catch(_){return undefined;}
  }
  // The page's region chooser for the open image, while the picture is shown and the page says it can be used now.
  function chooser() {
    const provider=view&&!view.image.hidden?regions.get(view.key):null;
    return provider&&call(provider,'available')===true?provider:null;
  }
  // Region tools, the footer help and the region box follow the chooser. During a drag only the new rectangle shows
  // (every drag starts a new region); a region just asked for shows until the page answers (regionChanged).
  function paintRegion() {
    if(!view)return;
    const provider=chooser(),{regionTools:tools,stage,box}=view;
    if(!provider){if(view.mark)endMark();view.regionMode=false;view.pending=null;}
    const used=provider?normalRegion(call(provider,'region')):null,mode=!!provider&&view.regionMode;
    const shown=view.mark?view.mark.region:view.pending?view.pending.region:used;
    tools.hidden=!provider;
    view.toggle.setAttribute('aria-pressed',String(mode));
    view.clear.disabled=!(view.pending?view.pending.region:used);
    if(view.clear.disabled&&root.document.activeElement===view.clear)view.toggle.focus?.({preventScroll:true});
    stage.classList.toggle('iv-region-mode',mode);
    const stageLabel=mode?t('stage_region',"Enlarged image. Drag on it to select a region."):t('stage',"Enlarged image. Drag or use the arrow keys to move it.");
    if(stage.getAttribute('aria-label')!==stageLabel)stage.setAttribute('aria-label',stageLabel);
    // In region mode a drag selects instead of moving, so the region help replaces the usual one.
    view.help.hidden=mode;view.regionHelp.hidden=!provider;
    const help=provider?mode?t('region_help_on',"Drag on the picture to select a region. Each drag selects a new region. Scroll bars, Ctrl + wheel and the + and − keys still move and zoom. Esc during a drag cancels only that drag."):t('region_help_off',"To use only part of the picture, select “Select region”, then drag on the picture."):'';
    if(view.regionHelp.textContent!==help)view.regionHelp.textContent=help;
    box.hidden=!shown;
    if(shown){box.style.left=shown[0]*100+'%';box.style.top=shown[1]*100+'%';box.style.width=shown[2]*100+'%';box.style.height=shown[3]*100+'%';}
    box.toggleAttribute('data-iv-draft',!!shown&&!!(view.mark||view.pending));
    // The page's own process marks for this part (order, level, done), when it gives them.
    const step=provider?call(provider,'step'):null,steps=root.EfantasProcessSteps;
    const marks=step&&typeof step==='object'&&typeof steps?.head==='function'?steps.head(step,''):'';
    if(view.marks!==marks){view.marks=marks;view.regionStep.innerHTML=marks;}
  }
  function toggleRegion() {
    if(!view||!chooser())return;
    view.regionMode=!view.regionMode;
    if(!view.regionMode&&view.mark)endMark();
    paintRegion();
  }
  function clearRegion() {
    const provider=chooser();if(!provider)return;
    view.pending={region:null};
    if(call(provider,'clear')===false)view.pending=null;
    paintRegion();
  }
  // Ends a drag without choosing anything (Esc, a lost pointer, the chooser going away).
  function endMark() {
    const mark=view?.mark;if(!mark)return;
    view.mark=null;view.stage.classList.remove('iv-marking');
    if(view.stage.hasPointerCapture?.(mark.id))view.stage.releasePointerCapture?.(mark.id);
  }
  function regionChanged(key) {
    if(!view||key!==undefined&&view.key!==key)return;
    view.pending=null;paintRegion();
  }
  function registerRegion(key,provider) {
    if(typeof key!=='string'||!key)return false;
    if(provider==null)regions.delete(key);
    else if(['available','region','apply','clear'].every(name=>typeof provider[name]==='function'))regions.set(key,provider);
    else return false;
    if(view?.key===key)paintRegion();
    return true;
  }
  function schedule(records) {
    if(!view||view.queued)return;
    if(Array.isArray(records)&&!records.some(row=>!view.dialog.contains(row.target)))return;
    view.queued=true;root.setTimeout(sync,0);
  }
  function announce(key,open) {
    if(root.document?.dispatchEvent&&typeof root.CustomEvent==='function')root.document.dispatchEvent(new root.CustomEvent('efantas-image-viewer',{detail:{key,open}}));
  }
  function bind(dialog) {
    const {stage,image}=view;
    dialog.addEventListener('click',event=>{
      const node=event.target.closest?.('[data-iv-action]');if(!node||!dialog.contains(node)||node.disabled)return;
      ({close,in:()=>zoomBy(STEP),out:()=>zoomBy(1/STEP),fit,actual,region:toggleRegion,'region-clear':clearRegion})[node.dataset.ivAction]?.();
    });
    dialog.addEventListener('cancel',event=>{event.preventDefault();if(view?.dropCancel){view.dropCancel=false;return;}close();});
    dialog.addEventListener('close',()=>{if(view?.dialog===dialog)close();});
    dialog.addEventListener('keydown',event=>{
      if(event.key==='Escape'&&view?.mark){
        // Esc during a region drag cancels only that drag; the next Esc closes the view as usual.
        event.preventDefault();event.stopPropagation();
        endMark();paintRegion();
        view.dropCancel=true;root.setTimeout(()=>{if(view)view.dropCancel=false;},0);
        return;
      }
      if(event.altKey||event.ctrlKey||event.metaKey||event.isComposing)return;
      const run={'+':()=>zoomBy(STEP),'=':()=>zoomBy(STEP),'-':()=>zoomBy(1/STEP),'_':()=>zoomBy(1/STEP),'0':fit,'1':actual}[event.key];
      if(run){event.preventDefault();run();}
    });
    stage.addEventListener('wheel',event=>{if(!event.ctrlKey)return;event.preventDefault();zoomBy(event.deltaY<0?STEP:1/STEP,event.clientX,event.clientY);},{passive:false});
    stage.addEventListener('pointerdown',event=>{
      if(event.button!==0||!view)return;
      // A press on the stage's own scroll bars keeps the native scroll bar behaviour.
      const box=stage.getBoundingClientRect();
      if(event.clientX-box.left>=stage.clientLeft+stage.clientWidth||event.clientY-box.top>=stage.clientTop+stage.clientHeight)return;
      if(view.regionMode&&chooser()){
        // Like a screenshot tool: the drag draws a new rectangle on the picture, measured on the picture as drawn now.
        const start=pointOn(image.getBoundingClientRect(),event.clientX,event.clientY);if(!start)return;
        view.mark={id:event.pointerId,start,region:null};view.pending=null;
        stage.setPointerCapture?.(event.pointerId);stage.classList.add('iv-marking');
        paintRegion();
        return;
      }
      view.drag={id:event.pointerId,x:event.clientX,y:event.clientY,left:stage.scrollLeft,top:stage.scrollTop};
      stage.setPointerCapture?.(event.pointerId);stage.classList.add('iv-dragging');
    });
    stage.addEventListener('pointermove',event=>{
      const mark=view?.mark;
      if(mark&&mark.id===event.pointerId){mark.region=regionBetween(mark.start,pointOn(image.getBoundingClientRect(),event.clientX,event.clientY));paintRegion();return;}
      const drag=view?.drag;if(!drag||drag.id!==event.pointerId)return;stage.scrollLeft=drag.left-(event.clientX-drag.x);stage.scrollTop=drag.top-(event.clientY-drag.y);
    });
    const end=event=>{
      const mark=view?.mark;
      if(mark&&mark.id===event.pointerId){
        endMark();
        const provider=event.type==='pointerup'?chooser():null,picture=image.getBoundingClientRect();
        const region=provider?regionBetween(mark.start,pointOn(picture,event.clientX,event.clientY)):null;
        // A real rectangle on screen becomes the page's region; a click or a slip of the hand keeps the one in use.
        if(region&&region[2]*picture.width>=MARK&&region[3]*picture.height>=MARK){view.pending={region};if(call(provider,'apply',region.slice())===false)view.pending=null;}
        paintRegion();
        return;
      }
      if(view?.drag&&view.drag.id===event.pointerId){view.drag=null;stage.classList.remove('iv-dragging');}
    };
    for(const name of ['pointerup','pointercancel','lostpointercapture'])stage.addEventListener(name,end);
    image.addEventListener('load',layout);
  }
  // options.region: open ready to choose a region (when the page's chooser for this image can be used now).
  function open(key,opener=null,options={}) {
    const source=find(key);
    if(!source||!root.document?.body)return false;
    close();
    const dialog=root.document.createElement('dialog');
    dialog.id='image-viewer';dialog.className='image-viewer';dialog.setAttribute('aria-labelledby','image-viewer-title');
    dialog.innerHTML=markup();
    root.document.body.appendChild(dialog);
    view={dialog,key,opener,stage:dialog.querySelector('.iv-stage'),image:dialog.querySelector('.iv-image'),empty:dialog.querySelector('.iv-empty'),
      title:dialog.querySelector('.iv-title'),zoom:dialog.querySelector('.iv-zoom'),note:dialog.querySelector('.iv-note'),scale:1,fit:true,size:null,drag:null,queued:false,
      canvas:dialog.querySelector('.iv-canvas'),box:dialog.querySelector('.iv-region-box'),regionTools:dialog.querySelector('.iv-region-tools'),regionStep:dialog.querySelector('.iv-region-step'),
      toggle:dialog.querySelector('[data-iv-action=region]'),clear:dialog.querySelector('[data-iv-action=region-clear]'),help:dialog.querySelector('.iv-help'),regionHelp:dialog.querySelector('.iv-region-help'),
      regionMode:false,mark:null,pending:null,marks:'',dropCancel:false};
    bind(dialog);
    if(typeof dialog.showModal==='function')dialog.showModal();else dialog.setAttribute('open','');
    sync();
    if(options?.region===true&&chooser()){view.regionMode=true;paintRegion();}
    if(typeof root.MutationObserver==='function'){
      view.observer=new root.MutationObserver(schedule);
      view.observer.observe(root.document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['src','hidden','data-viewer-key','data-viewer-caption','data-viewer-note']});
    }
    if(typeof root.ResizeObserver==='function'){view.resize=new root.ResizeObserver(()=>{if(view?.fit)fit();else if(view)apply();});view.resize.observe(view.stage);}
    view.timer=root.setInterval(sync,1000);
    view.stage.focus?.({preventScroll:true});
    announce(key,true);
    return true;
  }
  function close() {
    const current=view;if(!current)return;
    view=null;
    current.observer?.disconnect();current.resize?.disconnect();root.clearInterval(current.timer);
    if(current.dialog.open)try{current.dialog.close();}catch(_){}
    current.dialog.remove();
    // Focus goes back to the control that opened the view, or to the same image's button after a redraw.
    let target=current.opener?.isConnected?current.opener:null;
    if(!target)for(const node of root.document.querySelectorAll('[data-image-viewer-open]')){
      const key=node.getAttribute('data-image-viewer-open')||node.closest('[data-viewer-key]')?.getAttribute('data-viewer-key');
      if(key===current.key&&!node.disabled){target=node;break;}
    }
    target?.focus?.({preventScroll:true});
    announce(current.key,false);
  }
  function install() {
    if(installed||!root.document?.addEventListener)return;
    installed=true;
    root.document.addEventListener('click',event=>{
      const trigger=event.target?.closest?.('[data-image-viewer-open]');
      if(trigger){
        if(trigger.disabled||trigger.getAttribute('aria-disabled')==='true')return;
        const key=trigger.getAttribute('data-image-viewer-open')||trigger.closest('[data-viewer-key]')?.getAttribute('data-viewer-key')||'';
        if(open(key,trigger,{region:trigger.hasAttribute('data-image-viewer-region')}))event.preventDefault();
        return;
      }
      const picture=event.target?.closest?.('img[data-image-viewer]');
      if(!picture||view?.dialog?.contains(picture))return;
      const holder=picture.closest('[data-viewer-key]'),key=holder?.getAttribute('data-viewer-key')||'';
      if(key&&open(key,holder.querySelector('[data-image-viewer-open]')||null))event.preventDefault();
    });
  }
  install();
  const api={open,close,sync,isOpen:key=>!!view&&(key===undefined||view.key===key),registerRegion,regionChanged,regionBetween,pointOn};
  root.EfantasImageViewer=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
