/* Live input display: what this PC is sending now (input) and what the analysis is doing, kept apart.
   A live-input analysis runs only when it is started (one scene for a "now" question, the set time for a timed
   one); otherwise the server only keeps the scenes it receives, so the analysis row never says "analysing" unless a
   run is in progress. */
(function(root){
  'use strict';
  const t=(key,fallback,values={})=>root.EfantasLocale?.t?.('live_hud.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const FIELDS=['state','fps','frame','time','analysis'],ACTIVE=['starting','sending','stalled'],RUNNING=['queued','preparing','running','cancelling'];
  const PREF='live-hud',WINDOW_MS=5000;
  const defaults=()=>({version:1,show:true,fields:{state:true,fps:true,frame:true,time:true,analysis:true}});
  // Only a known shape is used; anything else falls back to the defaults.
  function normalize(value){
    const base=defaults();
    if(!value||typeof value!=='object'||value.version!==1)return base;
    const fields={};for(const key of FIELDS)fields[key]=typeof value.fields?.[key]==='boolean'?value.fields[key]:base.fields[key];
    return {version:1,show:typeof value.show==='boolean'?value.show:true,fields};
  }
  const clock=(ms,language)=>{
    const date=new Date(ms);if(!Number.isFinite(date.getTime()))return '';
    try{return new Intl.DateTimeFormat(language==='ko'?'ko-KR':'en-US',{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(date);}catch(_){return date.toISOString().slice(11,19);}
  };
  // Frames confirmed by the server in the last five seconds (or since sending started), per second.
  function rate(ticks,now,since){
    const start=Math.max(now-WINDOW_MS,Number.isFinite(since)?since:now-WINDOW_MS),span=Math.max(1000,now-start);
    return ticks.filter(at=>at>start&&at<=now).length/(span/1000);
  }
  // The analysis row: a run on this live input in progress, the last one that finished, or waiting for a request.
  // A run counts only when its plan reads the session this PC is sending now: a stopped and restarted capture keeps
  // the selected plan and run, which read the earlier session.
  function analysis(photo,language,capture){
    const run=photo?.run,nodes=Array.isArray(photo?.plan?.nodes)?photo.plan.nodes:[],session=typeof capture?.session_id==='string'?capture.session_id:'';
    const live=!!session&&nodes.some(node=>node&&['source.session_frame','source.session'].includes(node.block)&&node.params?.session_id===session);
    const same=!!run&&(typeof run.plan_id!=='string'||typeof photo.plan?.plan_id!=='string'||run.plan_id===photo.plan.plan_id);
    if(live&&same&&RUNNING.includes(run.state))return {kind:'running',text:t('analysis_running',"Running now")};
    const finished=live&&same&&run?Date.parse(run.finished_at||''):NaN;
    if(Number.isFinite(finished))return {kind:'last',text:t('analysis_last',"Last at {time}",{time:clock(finished,language)})};
    return {kind:'waiting',text:t('analysis_waiting',"Waiting for a request")};
  }
  // What the display shows for one capture packet, photo state and the frames seen; null hides it.
  function model(capture,photo,ticks,now,since,prefs,language){
    const p=normalize(prefs);
    if(!p.show||!capture||!ACTIVE.includes(capture.status))return null;
    const states={sending:['●',"Receiving"],starting:['…',"Connecting"],stalled:['!',"Checking"]},state=states[capture.status];
    const rows=[];
    if(p.fields.state)rows.push({key:'state',label:t('state',"Input"),value:t('state_'+capture.status,state[1]),icon:state[0]});
    if(p.fields.fps){const value=rate(ticks,now,since);rows.push({key:'fps',label:t('fps',"Rate"),value:t('fps_value',"{fps} FPS",{fps:(Math.round(value*10)/10).toFixed(1)})});}
    // A frame number only for a session that is being sent: a capture still connecting has none yet (its packet keeps
    // the previous capture's counts).
    if(p.fields.frame){const sent=['sending','stalled'].includes(capture.status)&&typeof capture.session_id==='string'&&!!capture.session_id;
      const seq=!sent?0:Number.isInteger(capture.last_seq)&&capture.last_seq>0?capture.last_seq:Number.isInteger(capture.frames_sent)?capture.frames_sent:0;rows.push({key:'frame',label:t('frame',"Frame"),value:seq>0?'#'+seq:t('none',"—")});}
    if(p.fields.time){const last=ticks.length?ticks[ticks.length-1]:NaN;rows.push({key:'time',label:t('time',"Last scene"),value:Number.isFinite(last)?clock(last,language):t('none',"—")});}
    if(p.fields.analysis){const value=analysis(photo,language,capture);rows.push({key:'analysis',label:t('analysis',"Analysis"),value:value.text,kind:value.kind});}
    return {status:capture.status,rows};
  }
  function html(value){
    if(!value||!value.rows.length)return '';
    return '<dl class="lh-rows">'+value.rows.map(row=>'<div class="lh-row" data-lh="'+esc(row.key)+'"'+(row.kind?' data-kind="'+esc(row.kind)+'"':'')+'><dt>'+esc(row.label)+'</dt><dd>'+(row.icon?'<span class="lh-icon" aria-hidden="true">'+esc(row.icon)+'</span>':'')+esc(row.value)+'</dd></div>').join('')+'</dl>';
  }
  // One line for the capture banner shown on every page: rate, frame and time only.
  function line(value){
    if(!value)return '';
    return value.rows.filter(row=>['fps','frame','time'].includes(row.key)).map(row=>row.value).join(' · ');
  }
  let platform=null,capture=null,photo=null,ticks=[],since=NaN,lastFrames=0,timer=null,prefs=null;
  const language=()=>root.EfantasLocale?.language?.()||'ko';
  function loadPrefs(){try{prefs=normalize(root.EfantasPlatform?.preferences?.get?.(PREF,null));}catch(_){prefs=defaults();}return prefs;}
  function current(now=Date.now()){return model(capture,photo,ticks,now,since,prefs||loadPrefs(),language());}
  function paint(node){
    const target=node||root.document?.querySelector?.('[data-live-hud]');if(!target)return;
    const value=current();
    // With every item switched off there is nothing to show: no empty box over the preview.
    target.hidden=!value||!value.rows.length;
    const next=html(value);if(target.innerHTML!==next)target.innerHTML=next;
    target.setAttribute('aria-label',t('title',"Live input status"));
  }
  function receiveCapture(raw){
    let next;try{next=typeof raw==='string'?JSON.parse(raw):raw;}catch(_){return;}
    if(!next||typeof next!=='object'||Array.isArray(next))return;
    const frames=Number.isInteger(next.frames_sent)&&next.frames_sent>=0?next.frames_sent:0,now=Date.now();
    if(!ACTIVE.includes(next.status)){ticks=[];since=NaN;lastFrames=0;}
    else{
      if(!ACTIVE.includes(capture?.status)||frames<lastFrames||next.session_id!==capture?.session_id){ticks=[];since=now;lastFrames=frames;}
      for(let n=lastFrames;n<frames&&ticks.length<600;n++)ticks.push(now);
      lastFrames=frames;ticks=ticks.filter(at=>at>now-2*WINDOW_MS);
    }
    capture=next;sync();
  }
  function receivePhoto(raw){
    try{const next=typeof raw==='string'?JSON.parse(raw):raw;if(next&&typeof next==='object'&&!Array.isArray(next))photo=next;}catch(_){return;}
    paint();
  }
  // The ages and the rate move on their own only while something is being sent.
  function sync(){
    const active=ACTIVE.includes(capture?.status);
    if(active&&!timer)timer=root.setInterval?.(()=>{paint();root.document?.dispatchEvent?.(new root.Event('live-hud-tick'));},1000)??null;
    if(!active&&timer){root.clearInterval?.(timer);timer=null;}
    paint();
  }
  function setPrefs(value){
    prefs=normalize(value);
    try{root.EfantasPlatform?.preferences?.set?.(PREF,prefs);}catch(_){/* kept for this run only */}
    paint();root.document?.dispatchEvent?.(new root.Event('live-hud-changed'));
  }
  function install(current){
    platform=current;loadPrefs();
    const bridge=platform?.appCapture,photos=platform?.photoTasks;
    bridge?.stateChanged?.connect?.(receiveCapture);
    photos?.stateChanged?.connect?.(receivePhoto);
    root.document?.addEventListener?.('app-locale-changed',()=>paint());
  }
  const api={FIELDS,normalize,rate,analysis,model,html,line,paint,setPrefs,prefs:()=>prefs||loadPrefs(),current:()=>current(),install};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  root.EfantasLiveHud=api;
  root.EfantasPlatform?.ready?.then?.(()=>install(root.EfantasPlatform));
})(globalThis);
