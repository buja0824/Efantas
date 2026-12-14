/* Inline app-PC camera/screen choice. Tokens and frame POST stay in native Qt. */
(function(root){
  'use strict';
  const uiText=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const t=(key,fallback,values={})=>root.EfantasLocale?.t('capture.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const active=new Set(['starting','sending','stalled']);
  let platform=null,bridge=null,photo=null,started=false,latest={status:'idle',sources:[],revision:0},context=null;
  let consent=false,consentBinding='',fps='5',buffer='15',cropEnabled=false,signature='',pointer=null,regionDraft=null,renderedRegionScope='';
  // Magnifier while choosing a region: zoom steps, last pointer position (client px), and the preview detail last asked of Qt.
  const ZOOMS=[2,3,4,6,8],LOUPE=132;let loupeZoom=3,loupePoint=null,detailAsked;
  const button=(action,text,disabled=false,value='')=>'<button type="button" class="button secondary-button" data-app-capture-action="'+action+'"'+(value?' data-value="'+esc(value)+'"':'')+(disabled?' disabled':'')+'>'+text+'</button>';
  const ICONS={refresh:'<path d="M19 12a7 7 0 1 1-2.05-4.95"/><path d="M17 3.5v3.8h-3.8"/>',plus:'<path d="M5 12h14M12 5v14"/>',minus:'<path d="M5 12h14"/>'};
  const iconButton=(action,label,name,disabled=false)=>'<button type="button" class="button secondary-button ac-icon-button" data-app-capture-action="'+action+'" aria-label="'+esc(label)+'" title="'+esc(label)+'"'+(disabled?' disabled':'')+'><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+ICONS[name]+'</svg></button>';
  // Why the camera list may be short or empty (native camera_issue code); unknown codes show nothing.
  const CAMERA_ISSUES={failed:['camera_failed',"Could not read this PC’s camera list."],permission:['camera_permission',"A camera is connected, but this app cannot open it. Check camera permissions."],restart:['camera_restart',"If a camera you connected is not listed, restart the app."]};
  function cameraIssue(code){const row=typeof code==='string'&&Object.hasOwn(CAMERA_ISSUES,code)?CAMERA_ISSUES[code]:null;return row?t(row[0],row[1]):'';}
  function nextZoom(current,step){const index=ZOOMS.indexOf(current);return ZOOMS[Math.max(0,Math.min(ZOOMS.length-1,(index<0?1:index)+step))];}
  // Where the magnifier sits in the preview (frame px) and which part of the preview it enlarges.
  function loupeView(point,width,height,zoom,size=LOUPE){
    if(!point||![point.x,point.y].every(Number.isFinite)||![width,height,zoom,size].every(n=>Number.isFinite(n)&&n>0))return null;
    const x=Math.max(0,Math.min(width,point.x)),y=Math.max(0,Math.min(height,point.y)),gap=18;
    let left=x+gap,top=y+gap;
    if(left+size>width)left=x-gap-size;
    if(top+size>height)top=y-gap-size;
    return {left:Math.max(0,Math.min(width-size,left)),top:Math.max(0,Math.min(height-size,top)),size,
      backgroundWidth:width*zoom,backgroundHeight:height*zoom,backgroundX:size/2-x*zoom,backgroundY:size/2-y*zoom};
  }
  function supported(state){return state?.capabilities?.sessions?.app_capture?.supported===true;}
  function checkedRegion(region){return Array.isArray(region)&&region.length===4&&region.every(Number.isFinite)&&region[0]>=0&&region[1]>=0&&region[2]>0&&region[3]>0&&region[0]+region[2]<=1.000001&&region[1]+region[3]<=1.000001;}
  function cropFromPoints(a,b,width,height){
    if(!a||!b||![width,height].every(n=>Number.isFinite(n)&&n>0))return null;
    const clamp=n=>Math.max(0,Math.min(1,n));
    const x1=clamp(a.x/width),x2=clamp(b.x/width),y1=clamp(a.y/height),y2=clamp(b.y/height);
    const region=[Math.min(x1,x2),Math.min(y1,y2),Math.abs(x1-x2),Math.abs(y1-y2)];
    return checkedRegion(region)?region:null;
  }
  function startBody(state,capture,{checked=false,rate=5,seconds=15}={}){
    if(!supported(state)||state?.connection!=='ready'||state.can_write!==true||state.busy||state.pending_session_command||state.pending_command||!checked||!capture?.selection||capture.status!=='preview'||!capture.preview||!Number.isInteger(capture.revision)||!Number.isFinite(rate)||rate<1||rate>10||!Number.isFinite(seconds)||seconds<2||seconds>60)return null;
    if(['starting','active','stalled'].includes(state.session?.state))return null;
    return {revision:capture.revision,fps:rate,buffer_s:seconds,consent:{capture:true}};
  }
  function nextAction(state,capture){
    if(capture.status==='starting')return t("next_starting","Wait for the capture connection to finish.");
    if(capture.status==='stalled')return t("next_stalled","Check whether the server is receiving scenes, or stop capture.");
    if(capture.status==='sending')return t("next_sending","Live input is on. Next, write your analysis request.");
    if(capture.recoverable)return t("next_recover","Check the existing connection or stop capture on this PC.");
    if(!capture.selection)return t("next_source","Required: choose a camera or screen.");
    if(capture.status==='permission')return t("next_permission","Check camera or screen permissions and wait for the preview.");
    if(!capture.preview||capture.status!=='preview')return t("next_preview","Check the preview of the selected scene.");
    if(state?.connection!=='ready')return t("next_connection","Connect to an analysis server first. Local preview works without a connection.");
    if(!supported(state))return t("next_unsupported","Sending scenes requires a server that supports app capture.");
    if(state.busy||state.pending_session_command||state.pending_command)return t("next_command","Check the result of the request already sent before continuing.");
    if(['starting','active','stalled'].includes(state.session?.state))return t("next_active","Stop the existing capture first.");
    if(state.can_write!==true)return t("next_write","Sending scenes requires write permission on the server.");
    if(!Number.isFinite(Number(fps))||Number(fps)<1||Number(fps)>10||!Number.isFinite(Number(buffer))||Number(buffer)<2||Number(buffer)>60)return t('next_options',"Use 1–10 frames per second and a 2–60 second buffer.");
    return consent?t("next_ready","Ready. Select “Send the selected scene”."):t("next_consent","Required: check the scene and select the sending consent below.");
  }
  function renderPanel(state,capture=latest){
    const sending=active.has(capture.status),locked=sending||capture.recoverable===true,rows=Array.isArray(capture.sources)?capture.sources:[],selected=capture.selection;
    const choices=(kind,mode)=>rows.filter(r=>r&&r.kind===kind&&(!mode||r.mode===mode)).map(row=>button('select',esc(row.label),locked,row.id).replace(' class="button secondary-button"',' aria-pressed="'+(selected?.id===row.id)+'" class="button secondary-button ac-source-choice"')).join('');
    const camera=choices('camera'),screens=choices('screen','full'),windows=choices('screen','window');
    const available=supported(state),valid=startBody(state,capture,{checked:consent,rate:Number(fps),seconds:Number(buffer)});
    const selecting=cropEnabled&&!locked&&!!capture.preview,issue=cameraIssue(capture.camera_issue);
    return '<div class="ac-workspace" data-revision="'+esc(capture.revision)+'"><header class="ac-heading"><div><h3>'+esc(t("heading","This PC’s camera and screen"))+'</h3><p>'+esc(t("intro","Preview a scene, then consent to send it to the analysis server."))+'</p></div>'+button('refresh',esc(t("refresh","Refresh devices")),locked)+'</header>'
      +'<p class="ac-next field-help" role="status">'+esc(nextAction(state,capture))+'</p>'
      +(!available?'<p class="ac-notice">'+esc(t("unsupported","This server does not support sending scenes from the app. Local preview is still available. Choose a server input in Advanced settings below."))+'</p>':'')
      +'<div class="ac-layout"><div class="ac-sources"><h4>'+esc(t("camera","Camera"))+'</h4><div class="ac-camera-row"><details class="input-dropdown ac-camera-list" data-key="capture-cameras" data-preserve-open><summary><span>'+esc(selected?.kind==='camera'?selected.label:t('choose_camera',"Choose a camera"))+'</span><span class="input-dropdown-chevron" aria-hidden="true">▼</span></summary><div class="input-dropdown-body"><div class="ac-choices">'+(camera||'<p'+(issue?' class="ac-camera-issue" role="status"':'')+'>'+esc(issue||t("no_camera","No camera found on this PC."))+'</p>')+'</div>'+(camera&&issue?'<p class="ac-camera-issue" role="status">'+esc(issue)+'</p>':'')+'</div></details>'+iconButton('refresh-cameras',t('refresh_cameras',"Refresh camera list"),'refresh',locked)+'</div><h4>'+esc(t("screen","Screen"))+'</h4><div class="ac-choices">'+(screens||'<p>'+esc(t("no_screen","No screen is available."))+'</p>')+'</div>'+(windows?'<details class="ac-window-list" data-key="capture-windows" data-preserve-open><summary>'+esc(t("window","Choose one window"))+'</summary><div class="ac-choices">'+windows+'</div></details>':'')+'</div>'
      +'<div class="ac-preview-area"><div class="ac-image-frame" tabindex="0" aria-label="'+esc(t("preview_region","Select a region in the preview"))+'"'+(selecting?' data-crop-enabled="true"':'')+'><img class="ac-preview" alt="'+esc(t("preview_alt","Local preview. It may differ from the scene received by the server."))+'"'+(capture.preview?' src="'+esc(capture.preview)+'"':' hidden')+'><div class="ac-preview-empty"'+(capture.preview?' hidden':'')+'>'+esc(t("preview_empty","Choose a camera or screen to preview it."))+'</div><div class="ac-crop-box" hidden></div><div class="ac-loupe" hidden aria-hidden="true"></div></div>'
      +'<p class="ac-preview-note">'+(sending?esc(t("preview_sending","This is the local preview before sending. Check the server’s received scene below.")):esc(t("preview_local","Nothing is being sent yet. The preview is not saved as a photo or video file.")))+'</p>'
      +(selected?'<div class="ac-crop-tools">'+button('crop-toggle',cropEnabled?esc(t("crop_finish","Finish region selection")):esc(t("crop_choose","Select a region (optional)")),locked||!capture.preview)+(selecting?button('crop-reset',esc(t("crop_reset","Reset region")),!capture.region)+zoomTools():button('crop-clear',esc(t("crop_clear","Use the whole scene")),locked||!capture.region))+button('preview-stop',esc(t("preview_stop","Stop preview")),locked)+'</div>'+(selecting?'<p class="ac-crop-hint">'+esc(t("crop_hint","Each drag selects a new region."))+'</p>':'')+renderRegion(capture,locked):'')+'</div></div>'
      +(capture.message?'<p class="ac-status" role="status" data-preserve-text>'+esc(capture.message)+'</p>':'')
      +(capture.error?'<p class="ac-error" role="alert" data-preserve-text>'+esc(capture.error.message)+'</p>':'')
      +(capture.recoverable?'<aside class="ac-notice"><p>'+esc(t("recover_help","If the start result is uncertain, check the existing capture connection. This does not create a new capture or automatically recover after restarting the app."))+'</p>'+button('recover',esc(t("recover","Check existing capture connection")),state?.connection!=='ready'||state.busy)+button('stop',esc(t("stop_pc","Stop capture on this PC")))+'</aside>':'')
      +(!locked?'<details class="ac-options" data-key="capture-options" data-preserve-open><summary>'+esc(t("options","Rate and recent-scene buffer (optional)"))+'</summary><div class="ac-fields"><label for="app-capture-fps" data-help-label>'+esc(t("fps","Frames per second"))+'<input id="app-capture-fps" type="number" min="1" max="10" step="1" value="'+esc(fps)+'"></label><label for="app-capture-buffer" data-help-label>'+esc(t("buffer","Recent-scene buffer (seconds)"))+'<input id="app-capture-buffer" type="number" min="2" max="60" step="1" value="'+esc(buffer)+'"></label></div></details><label class="ac-consent"><input id="app-capture-consent" type="checkbox"'+(consent?' checked':'')+(!selected||!capture.preview?' disabled':'')+'><span>'+esc(t("consent","Required: I agree to send the selected scene to the connected analysis server. I have checked for sensitive information."))+'</span></label><p class="field-help">'+esc(t("remote_note","If connected to a server on another device, scenes are sent to that device."))+'</p><div class="ac-start-row">'+button('start',esc(t("start","Send the selected scene")),!valid)+'<span>'+esc(t("start_note","Starts live input. Review your request and plan before starting analysis."))+'</span></div>':'')
      +(sending?'<div class="ac-running"><strong>'+esc(t("sending","Sending the selected scene to the server"))+'</strong><span class="ac-frame-count">'+esc(t('frames',"Confirmed frames: {count}",{count:capture.frames_sent??0}))+'</span>'+button('stop',esc(t("stop","Stop capture")))+'</div>':'')+'</div>';
  }
  function zoomTools(){
    return '<span class="ac-zoom" role="group" aria-label="'+esc(t("zoom","Magnifier"))+'">'+iconButton('zoom-out',t("zoom_out","Zoom out"),'minus',loupeZoom<=ZOOMS[0])
      +'<span class="ac-zoom-level">'+esc(t("zoom_level","Magnifier ×{zoom}",{zoom:loupeZoom}))+'</span>'+iconButton('zoom-in',t("zoom_in","Zoom in"),'plus',loupeZoom>=ZOOMS[ZOOMS.length-1])+'</span>';
  }
  function renderRegion(capture,locked){
    if(!capture.preview)return '';
    const region=checkedRegion(capture.region)?capture.region:[0,0,1,1];
    const values=regionDraft?.scope===regionScope(capture)?regionDraft.values:region.map(n=>Math.round(n*1000)/10);
    return '<details class="ac-region-fields" data-key="capture-region" data-preserve-open><summary>'+esc(t("region_fields","Adjust region dimensions (optional)"))+'</summary><p>'+esc(capture.region?t("region_selected","Selected region in use"):t("region_whole","Whole scene"))+'</p><p>'+esc(t("region_help","Enter position and size as percentages of the whole scene. Width and height must each be at least 64 pixels."))+'</p><div class="ac-fields">'+[['x','left',uiText("capture.left","Left")],['y','upper',uiText("capture.upper","Top")],['w','width',uiText("capture.width","Width")],['h','height',uiText("capture.height","Height")]].map(([key,title,fallback],index)=>'<label>'+esc(t(title,fallback))+' (%)<input data-app-capture-region="'+key+'" type="number" min="0" max="100" step="0.1" value="'+esc(values[index])+'"'+(locked?' disabled':'')+'></label>').join('')+'</div>'+button('crop-apply',esc(t("region_apply","Apply this region")),locked)+'</details>';
  }
  function regionScope(capture=latest){return JSON.stringify([context?.server_instance_id,capture.revision,capture.selection?.id]);}
  function render(state){context=state;return '<section class="ac-panel" aria-label="'+esc(t("panel","Live input from this PC"))+'">'+renderPanel(state)+'</section>';}
  function invoke(name,...args){if(typeof bridge?.[name]==='function')bridge[name](...args);}
  function markConsent(){consent=false;const node=root.document?.getElementById('app-capture-consent');if(node)node.checked=false;updateStart();}
  function updateStart(){const node=root.document?.querySelector('[data-app-capture-action="start"]');if(node)node.disabled=!startBody(context,latest,{checked:consent,rate:Number(fps),seconds:Number(buffer)});const next=root.document?.querySelector('.ac-next');if(next)next.textContent=nextAction(context,latest);}
  function updateCrop(region=latest.region){
    const box=root.document?.querySelector('.ac-crop-box');if(!box)return;
    box.hidden=!checkedRegion(region);if(!box.hidden){box.style.left=region[0]*100+'%';box.style.top=region[1]*100+'%';box.style.width=region[2]*100+'%';box.style.height=region[3]*100+'%';}
  }
  function updateLoupe(){
    const frame=root.document?.querySelector('.ac-image-frame'),loupe=frame?.querySelector('.ac-loupe');if(!loupe)return;
    const rect=loupePoint&&latest.preview&&frame.hasAttribute('data-crop-enabled')?frame.getBoundingClientRect():null;
    const view=rect?loupeView({x:loupePoint.x-rect.left,y:loupePoint.y-rect.top},rect.width,rect.height,loupeZoom):null;
    loupe.hidden=!view;if(!view)return;
    // The preview is a checked data:image/jpeg URL (accept); set it again only when it changed or a redraw dropped the style.
    if(loupe.efantasSource!==latest.preview||!loupe.style.backgroundImage){loupe.style.backgroundImage='url("'+latest.preview+'")';loupe.efantasSource=latest.preview;}
    loupe.style.left=view.left+'px';loupe.style.top=view.top+'px';loupe.style.width=loupe.style.height=view.size+'px';
    loupe.style.backgroundSize=view.backgroundWidth+'px '+view.backgroundHeight+'px';loupe.style.backgroundPosition=view.backgroundX+'px '+view.backgroundY+'px';
  }
  // A larger preview only while a region is being chosen; Qt reports what it currently sends (preview_detail).
  function syncDetail(want){
    if(want!==(latest.preview_detail===true)&&detailAsked!==want&&typeof bridge?.setPreviewDetail==='function'){detailAsked=want;bridge.setPreviewDetail(want);}
  }
  function updateGlobal(){
    if(!root.document)return;
    let node=root.document.getElementById('app-capture-global');
    if(!node){const bar=root.document.querySelector('.app-bar');if(!bar)return;node=root.document.createElement('aside');node.id='app-capture-global';node.className='ac-global';node.setAttribute('role','status');bar.after(node);}
    const on=active.has(latest.status)||latest.status==='preview'||latest.status==='permission';node.hidden=!on;
    if(on)node.innerHTML='<span class="ac-global-dot" aria-hidden="true"></span><strong>'+esc(active.has(latest.status)?latest.status==='starting'?t("starting","Connecting capture"):latest.status==='stalled'?t("stalled","Checking capture transmission"):t("global_sending","Capturing on this PC"):t("global_preview","Previewing on this PC"))+'</strong><span>'+esc(latest.selection?.label||t("input_selected","Selected input"))+'</span><a href="#photo-tasks">'+esc(t("view_input","View input"))+'</a>'+button(active.has(latest.status)?'stop':'preview-stop',esc(t("off","Stop")));
  }
  function accept(packet){
    try{
      const next=typeof packet==='string'?JSON.parse(packet):packet;
      if(!next||typeof next!=='object'||Array.isArray(next)||!['idle','preview','permission','starting','sending','stalled'].includes(next.status)||!Number.isInteger(next.revision)||!Array.isArray(next.sources)||next.sources.length>112)return;
      if(next.preview!=null&&(typeof next.preview!=='string'||next.preview.length>1024*1024||!/^data:image\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(next.preview)))return;
      const binding=JSON.stringify([context?.server_instance_id,next.revision]);
      // A new region keeps selection mode on, so the next drag can start a fresh region at once;
      // another source, a stopped preview or sending ends it. Consent is always asked again.
      if(binding!==consentBinding){consentBinding=binding;consent=false;cropEnabled=cropEnabled&&next.status==='preview'&&latest.status==='preview'&&!!next.selection&&next.selection.id===latest.selection?.id;pointer=null;regionDraft=null;}
      if(next.status!=='preview')cropEnabled=false;
      detailAsked=undefined;latest=next;refreshPanel();updateGlobal();
    }catch(_){}
  }
  function refreshPanel(force=false){
    const panel=root.document?.querySelector('.ac-panel');if(!panel){syncDetail(false);return;}
    const next=JSON.stringify([root.EfantasLocale?.language?.()||'ko',latest.revision,latest.selection?.id,latest.status,!!latest.preview,!!latest.message,latest.sources,latest.camera_issue,latest.error,active.has(latest.status),latest.recoverable,context?.connection,context?.can_write,context?.busy,context?.pending_session_command,context?.session?.state]);
    if(force||signature!==next){
      signature=next;
      // Capture packets and server snapshots must not close a user's disclosure
      // or replace the form/summary that currently has keyboard focus.
      const focused=root.document.activeElement,ownsFocus=panel.contains(focused);
      const template=root.document.createElement('template');template.innerHTML=renderPanel(context,latest);
      if(typeof root.EfantasApiView?.patch==='function')root.EfantasApiView.patch(panel,template.content);
      else panel.replaceChildren(template.content);
      // Help decoration can move an existing input while patching its label.
      // Only recover that same live control if the move dropped focus to body.
      if(ownsFocus&&focused.isConnected&&panel.contains(focused)&&root.document.activeElement===root.document.body)
        focused.focus({preventScroll:true});
    }
    const scope=regionScope();
    if(scope!==renderedRegionScope){
      renderedRegionScope=scope;
      // A new source/revision invalidates even the currently focused crop edit.
      // Keep its focus, but never apply the previous source's draft to it.
      const region=checkedRegion(latest.region)?latest.region:[0,0,1,1];
      panel.querySelectorAll('[data-app-capture-region]').forEach((node,index)=>{node.value=String(Math.round(region[index]*1000)/10);});
    }
    const image=panel.querySelector('.ac-preview'),empty=panel.querySelector('.ac-preview-empty');
    const frame=panel.querySelector('.ac-image-frame');if(frame){const size=latest.preview_size,ratio=size?.width/size?.height;frame.style.maxWidth=Number.isFinite(ratio)&&ratio>0&&latest.preview?Math.min(720,300*ratio)+'px':'720px';frame.style.aspectRatio=Number.isFinite(ratio)&&ratio>0&&latest.preview?String(ratio):'';}
    if(image){image.hidden=!latest.preview;if(latest.preview&&image.getAttribute('src')!==latest.preview)image.src=latest.preview;}
    if(empty)empty.hidden=!!latest.preview;
    const consentBox=panel.querySelector('#app-capture-consent');
    if(consentBox)consentBox.disabled=!latest.selection||!latest.preview||latest.status!=='preview';
    const message=panel.querySelector('.ac-status');if(message)message.textContent=latest.message||'';
    const count=panel.querySelector('.ac-frame-count');if(count)count.textContent=t('frames',"Confirmed frames: {count}",{count:latest.frames_sent??0});
    const sending=panel.querySelector('.ac-running strong');if(sending)sending.textContent=latest.status==='stalled'?t("stalled","Checking capture transmission"):t("sending","Sending the selected scene to the server");
    updateCrop();updateStart();updateLoupe();
    syncDetail(cropEnabled&&!!latest.preview&&latest.status==='preview'&&latest.recoverable!==true);
  }
  function action(name,value){
    if(name==='select'){markConsent();invoke('selectSource',value);}
    if(name==='refresh'||name==='refresh-cameras')invoke('refreshSources');
    if(name==='preview-stop'){markConsent();invoke('endPreview');}
    if(name==='stop'){markConsent();invoke('stopCapture');}
    if(name==='recover'){markConsent();invoke('recoverToken');}
    if(name==='crop-toggle'){cropEnabled=!cropEnabled;refreshPanel(true);}
    if(name==='crop-clear'||name==='crop-reset'){markConsent();invoke('setRegion','null');}
    if(name==='zoom-in'||name==='zoom-out'){loupeZoom=nextZoom(loupeZoom,name==='zoom-in'?1:-1);refreshPanel(true);}
    if(name==='crop-apply'){
      const fields=root.document.querySelectorAll('[data-app-capture-region]'),region=[...fields].map(n=>Number(n.value)/100);
      if(checkedRegion(region)){markConsent();invoke('setRegion',JSON.stringify(region));}
    }
    if(name==='start'){
      const body=startBody(context,latest,{checked:consent,rate:Number(fps),seconds:Number(buffer)});
      if(body&&typeof photo?.startAppCaptureSession==='function'){markConsent();photo.startAppCaptureSession(JSON.stringify(body));}
    }
  }
  function install(currentPlatform){
    if(started||!currentPlatform?.appCapture||!root.document)return;
    started=true;platform=currentPlatform;bridge=platform.appCapture;photo=platform.photoTasks;
    bridge.stateChanged?.connect?.(accept);bridge.getState?.(accept);
    root.document.addEventListener('click',event=>{const node=event.target.closest?.('[data-app-capture-action]');if(node&&!node.disabled){if(node.dataset.appCaptureAction==='select'){const list=node.closest('.ac-camera-list');if(list){list.open=false;list.querySelector('summary')?.focus({preventScroll:true});}}action(node.dataset.appCaptureAction,node.dataset.value);}});
    root.document.addEventListener('change',event=>{if(event.target.id==='app-capture-consent'){consent=event.target.checked;updateStart();}});
    root.document.addEventListener('input',event=>{
      if(event.target.id==='app-capture-fps'){fps=event.target.value;markConsent();}
      if(event.target.id==='app-capture-buffer'){buffer=event.target.value;markConsent();}
      if(event.target.dataset?.appCaptureRegion){
        const fields=event.target.closest('.ac-region-fields')?.querySelectorAll('[data-app-capture-region]');
        if(fields?.length===4){regionDraft={scope:regionScope(),values:[...fields].map(node=>node.value)};markConsent();}
      }
    });
    root.document.addEventListener('pointerdown',event=>{
      const frame=event.target.closest?.('.ac-image-frame[data-crop-enabled]');if(!frame||active.has(latest.status))return;
      const rect=frame.getBoundingClientRect();if(!rect.width||!rect.height)return;
      pointer={id:event.pointerId,frame,rect,start:{x:event.clientX-rect.left,y:event.clientY-rect.top}};
      frame.setPointerCapture?.(event.pointerId);event.preventDefault();
      // Like a screenshot tool: every drag starts a new region; the previous one returns only if this press is a click.
      updateCrop(null);loupePoint=event.pointerType==='touch'?null:{x:event.clientX,y:event.clientY};updateLoupe();
    });
    root.document.addEventListener('pointermove',event=>{
      if(pointer&&event.pointerId===pointer.id){const point={x:event.clientX-pointer.rect.left,y:event.clientY-pointer.rect.top};updateCrop(cropFromPoints(pointer.start,point,pointer.rect.width,pointer.rect.height));}
      else if(pointer)return;
      const over=pointer||event.target.closest?.('.ac-image-frame[data-crop-enabled]');
      const point=over&&event.pointerType!=='touch'?{x:event.clientX,y:event.clientY}:null;
      if(point||loupePoint){loupePoint=point;updateLoupe();}
    });
    root.document.addEventListener('pointerout',event=>{if(!pointer&&loupePoint&&!event.relatedTarget){loupePoint=null;updateLoupe();}});
    root.document.addEventListener('pointerup',event=>{
      if(!pointer||event.pointerId!==pointer.id)return;
      const p=pointer;pointer=null;const region=cropFromPoints(p.start,{x:event.clientX-p.rect.left,y:event.clientY-p.rect.top},p.rect.width,p.rect.height);
      p.frame.releasePointerCapture?.(event.pointerId);if(region){markConsent();invoke('setRegion',JSON.stringify(region));}else updateCrop();
    });
    root.document.addEventListener('pointercancel',()=>{pointer=null;loupePoint=null;updateCrop();updateLoupe();});
  }
  function afterRender(currentPlatform,state){
    context=state;const binding=JSON.stringify([state?.server_instance_id,latest.revision]);if(binding!==consentBinding){consentBinding=binding;consent=false;regionDraft=null;}
    install(currentPlatform);refreshPanel();updateGlobal();
  }
  const api={render,renderPanel,nextAction,supported,checkedRegion,cropFromPoints,startBody,cameraIssue,nextZoom,loupeView,afterRender,install,accept,snapshot:()=>JSON.parse(JSON.stringify(latest))};
  root.EfantasAppCapture=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof window!=='undefined'?window:globalThis);
