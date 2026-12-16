/* Native transport supplies annotated server JPEGs; this screen never draws detections. */
(function(root) {
  'use strict';
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t?.(key,values,fallback)??fallback.replace(/\{([A-Za-z0-9_]+)\}/g,(token,name)=>Object.hasOwn(values,name)?String(values[name]):token);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  // Opens the shared in-app viewer (image-viewer.js) on the live frame below.
  const viewLargeIcon='<span class="iv-open-icon" aria-hidden="true"></span>';
  const number=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0?v:null;
  function observation(state,now=Date.now()) {
    const cam=state.cams?.[state.camera],age=number(cam?.frame_age);
    const seconds=age===null?null:age+Math.max(0,now-state.receivedAt)/1000;
    if(!state.supported)return {label:tr("workbench.disconnected","Connect to a server"),tone:'unknown',seconds};
    if(state.status==='loading')return {label:tr("device_legacy.loading_video_information","Loading video information"),tone:'pending',seconds};
    if(state.status!=='ready')return {label:tr("device_legacy.check_the_monitor_connection","Check the monitor connection"),tone:'error',seconds};
    if(!cam||seconds===null)return {label:tr("device_legacy.no_video_received","No video received"),tone:'unknown',seconds};
    if(state.imageError)return {label:tr("device_legacy.video_reception_failed_reconnecting","Video reception failed: reconnecting"),tone:'error',seconds};
    if(seconds>5)return {label:tr("device_legacy.video_delayed_showing_last_frame","Video delayed: showing last frame"),tone:'pending',seconds};
    if(state.search?.status!=='running')return {label:tr("device_legacy.last_received_frame","Last received frame"),tone:'pending',seconds};
    return {label:tr("device_legacy.receiving_video","Receiving video"),tone:'running',seconds};
  }
  function render(state) {
    const status=observation(state),cam=state.cams?.[state.camera],p=cam?.pipeline||{};
    const metric=v=>number(v)===null?tr("device_domains.not_available","Not available"):String(Math.round(v*10)/10);
    const searchLabel={running:tr("device_operations.searching","Searching"),deploying:tr("device_operations.preparing","Preparing"),stopped:tr("device_legacy.stopped","Stopped"),ended:tr("device_view.ended","Ended"),error:tr("device_legacy.execution_failed","Execution failed")}[state.search?.status]||tr("device_legacy.execution_state_unconfirmed","Execution state unconfirmed");
    // The enlarged view covers the status badge and follows these attributes on every snapshot, so a kept frame that is
    // not live (delayed, or no running search) says so there too. Without a frame age there is no picture to show.
    const stale=status.tone!=='running'&&status.seconds!==null;
    const viewerCaption=stale?tr("device_legacy.view_large_caption_stale","Last received frame from camera {camera} ({seconds} s ago), not live",{camera:state.camera||'-',seconds:Math.floor(status.seconds)}):tr("device_legacy.view_large_caption","Live video from camera {camera}",{camera:state.camera||'-'});
    const viewerNote=stale?tr("device_legacy.view_large_note_stale","This is not live video. It is the last frame the server received from the device and changes only when the device sends a new one."):tr("device_legacy.view_large_note","This view keeps showing the newest frame the device sends. A previous frame may stay briefly when the device is delayed.");
    return ("<section class=\"monitor-panel panel\" data-key=\"monitor-panel\"><div class=\"monitor-toolbar\"><label for=\"monitor-camera\">"+esc(tr("role_steps.fact.camera","Camera"))+"</label>")
      +'<select id="monitor-camera"'+(!Object.keys(state.cams||{}).length?' disabled':'')+'>'
      +(Object.keys(state.cams||{}).length?Object.keys(state.cams).map(id=>'<option value="'+esc(id)+'"'+(id===state.camera?' selected':'')+'>'+esc(id)+'</option>').join(''):("<option>"+esc(tr("device_legacy.no_camera_received","No camera received"))+"</option>"))+'</select>'
      +'<span id="monitor-status" class="badge '+status.tone+'" role="status">'+status.label+'</span>'
      +'<button type="button" id="monitor-view-large" class="button secondary-button iv-open" data-image-viewer-open="monitor:live"'+(state.image?'':' disabled')+'>'+viewLargeIcon+'<span>'+esc(tr("device_legacy.view_large","View larger"))+'</span></button></div>'
      +("<div class=\"monitor-viewport\" data-viewer-key=\"monitor:live\" data-viewer-caption=\""+esc(viewerCaption)+"\" data-viewer-note=\""+esc(viewerNote)+"\"><img id=\"monitor-image\" data-image-viewer alt=\""+esc(tr("device_legacy.video_with_detection_boxes_from_the_selected_camera","Video with detection boxes from the selected camera"))+"\"")+(state.image?' src="'+state.image+'"':' hidden')+'>'
      +'<div id="monitor-empty"'+(state.image?' hidden':'')+'><h2>'+(!state.supported?tr("device_legacy.connect_to_a_server_to_view_live_video","Connect to a server to view live video."):tr("device_legacy.waiting_for_video","Waiting for video."))+'</h2><p>'
      +(!state.supported?tr("device_legacy.connect_to_a_server_from_app_change_workspace","Connect to a server from App → Change workspace."):tr("device_legacy.start_a_search_and_check_reception_from_the_selected_camera","Start a search and check reception from the selected camera."))+("</p><a class=\"button secondary-button\" href=\"#search\">"+esc(tr("device_legacy.open_search","Open search"))+"</a></div></div>")
      +'<div class="monitor-facts"><span>'+searchLabel+("</span><span>"+esc(tr("device_legacy.server_reception","Server reception: ")))+(status.seconds===null?tr("device_graph.unknown","Unconfirmed"):Math.floor(status.seconds)+tr("device_legacy.seconds_ago"," seconds ago"))+("</span><span>"+esc(tr("device_legacy.inference","Inference: ")))+metric(p.fps)+(" FPS</span><span>"+esc(tr("device_legacy.server_video_reception","Server video reception: ")))+metric(p.rx_fps)+' FPS</span></div>'
      +("<p class=\"monitor-note\">"+esc(tr("device_legacy.the_device_adds_detection_boxes_to_the_video_the_app_requests_the_latest_frame_up_to_10_ti","The device adds detection boxes to the video. The app requests the latest frame up to 10 times per second; updates depend on device processing and the connection. A previous search frame may remain briefly after changing the query."))+"</p></section>");
  }
  function create(bridge,onChange) {
    let visible=false,watching=false,destroyed=false;
    let state={supported:!!bridge,status:bridge?'loading':'unavailable',cams:{},camera:'',receivedAt:Date.now(),image:'',imageError:false,search:null};
    function syncImage() {
      const img=root.document?.querySelector('#monitor-image'),empty=root.document?.querySelector('#monitor-empty');
      if(img){if(state.image)img.src=state.image;else img.removeAttribute('src');img.hidden=!state.image;}
      if(empty)empty.hidden=!!state.image;
      const large=root.document?.querySelector('#monitor-view-large');if(large)large.disabled=!state.image;
    }
    const snapshot=raw=>{
      if(!watching||destroyed)return;
      let value;try{value=JSON.parse(raw);}catch(_){value={status:'unavailable',cams:{}};}
      const camera=value.camera||'';
      const keep=value.status==='ready'&&camera===state.camera&&number(value.cams?.[camera]?.frame_age)!==null;
      state={...state,...value,camera,receivedAt:Date.now(),image:keep?state.image:'',imageError:keep?state.imageError:false};
      onChange();
    };
    const frame=(camera,url)=>{
      if(!watching||destroyed||camera!==state.camera)return;
      state.image=/^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(url)?url:'';
      const changed=state.imageError!==!state.image;
      state.imageError=!state.image;syncImage();if(changed)onChange();
    };
    function visibility() {
      const next=visible&&!root.document?.hidden;
      if(next===watching||destroyed)return;
      watching=next;
      state={...state,status:'loading',cams:{},image:'',imageError:false};
      bridge?.watch(next);if(visible)onChange();
    }
    bridge?.snapshotReady.connect(snapshot);bridge?.frameReady.connect(frame);
    root.document?.addEventListener('visibilitychange',visibility);
    return {snapshot:()=>state,panel:()=>render(state),
      setVisible(value){visible=!!value;visibility();},
      select(camera){if(!watching||!Object.hasOwn(state.cams,camera)||camera===state.camera)return;state={...state,camera,image:'',imageError:false};bridge?.selectCamera(camera);onChange();},
      destroy(){visible=false;visibility();destroyed=true;bridge?.snapshotReady.disconnect(snapshot);bridge?.frameReady.disconnect(frame);root.document?.removeEventListener('visibilitychange',visibility);},
    };
  }
  const api={create,render,observation};root.EfantasMonitor=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
