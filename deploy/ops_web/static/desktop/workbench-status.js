/* Read-only, bounded observations for the workbench's lower status tabs. */
(function(root){
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const object=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{};
  const text=v=>typeof v==='string'?v.slice(0,1600):typeof v==='number'||typeof v==='boolean'?String(v):'';
  const message=v=>text(v)||text(v?.message)||text(v?.detail)||text(v?.code);
  const list=v=>Array.isArray(v)?v:[];
  function endpoint(value){
    try{const url=new URL(value);return ['http:','https:'].includes(url.protocol)?{origin:url.origin,protocol:url.protocol.slice(0,-1),port:url.port||(url.protocol==='https:'?'443':'80')}:null;}catch(_){return null;}
  }
  const at=value=>{const n=Date.parse(value);return Number.isFinite(n)?n:0;};
  function connectionSummary(input=null){
    if(input===null){const app=root.EfantasDesktop;input={photo:app?.photoTasks?.assistantSnapshot?.()?.state,
      server:app?.provider?.snapshot?.(),connection:root.EfantasConnections?.snapshot?.(),origin:root.EfantasHost?.origin,mode:app?.mode};}
    const photo=object(input.photo),server=object(input.server),connection=object(input.connection);
    const address=endpoint(connection.origin||input.origin),observed=!!photo.last_read_at||!!server.lastUpdated||connection.checked===true||connection.state==='ready';
    const transport=connection.state,phase=photo.connection,legacyAt=at(server.connectionObservedAt),photoAt=at(photo.connection_observed_at||photo.last_read_at);
    const latestSuccess=Math.max(phase==='ready'?photoAt:0,server.connected===true?at(server.lastUpdated):0);
    const legacyLost=server.connectionReason==='transport_error'||(['offline','disconnected'].includes(server.connection)&&!server.connectionReason);
    const photoLost=photo.connection_reason==='transport_error';
    const interpretationPending=phase==='ready'&&photo.phase==='interpreting';
    const currentLoss=(legacyLost&&!interpretationPending&&((legacyAt>0&&legacyAt>=latestSuccess)||(!latestSuccess&&phase!=='ready')))||(photoLost&&photoAt>=latestSuccess);
    let state='idle';
    // Only actual transport evidence can invalidate another API's live success.
    // Unsupported routes and task/API errors are reported in their own screens.
    if(connection.closed===true||currentLoss||['disconnected','failed'].includes(transport)||(server.connected===false&&legacyAt>0&&phase!=='ready'&&server.connection!=='loading'))state='off';
    else if(phase==='ready'||server.connected===true||transport==='ready')state='ready';
    else if(['checking','connecting'].includes(phase)||['loading','checking','connecting'].includes(transport)||server.connection==='loading')state='checking';
    else if((observed||address||photoAt||legacyAt)&&(['offline','disconnected','error','unavailable'].includes(phase)||['offline','error'].includes(transport)||address&&observed))state='off';
    const sample=input.mode==='sample'||server.sample===true||connection.health?.mode==='sample';
    const readonly=typeof photo.any_write_allowed==='boolean'?!photo.any_write_allowed:typeof photo.write_allowed==='boolean'?!photo.write_allowed:input.readonly===true||(phase==='ready'&&photo.supported!==false&&photo.can_write===false);
    const analysisAllowed=typeof photo.write_allowed==='boolean'?photo.write_allowed:!readonly;
    const copies={ready:sample?['connection.summary.sample_ready',sourceCopy("connection.summary.sample_ready","Sample server connected")]:['connection.summary.analysis_ready',sourceCopy("shell.connection.analysis_ready","Analysis server connected")],checking:['connection.summary.checking',sourceCopy("connection.summary.checking","Checking connection")],off:['connection.summary.off',sourceCopy("native.local_llm.connection_required","Check the connection")],idle:['connection.summary.idle',sourceCopy("lifecycle.native.not_connected","Not connected")]};
    if(input.mode==='sample'&&!address)copies.ready=['connection.summary.sample_preview',sourceCopy("connection.summary.sample_preview","Sample preview")];
    const [key,fallback]=copies[state],label=root.EfantasLocale?.t(key,{},fallback)??fallback;
    return {state,ready:state==='ready'?true:state==='off'?false:null,observed,endpoint:address,key,label,sample,readonly,analysisAllowed,tone:state==='ready'?'ok':state==='checking'?'warn':state==='off'?'off':'idle'};
  }
  function collect(input={}){
    const photo=object(input.photo),setup=object(input.preparation),server=object(input.server),connection=object(input.connection),llm=object(input.llm);
    const observed=!!photo.last_read_at,run=object(photo.run),readiness=object(photo.readiness||photo.plan?.readiness);
    const problems=[],seen=new Set();
    const add=(severity,code,detail,target,ref)=>{detail=message(detail);const key=code+':'+detail;if(seen.has(key))return;seen.add(key);const row={severity,code,detail,target};ref=text(ref);if(ref)row.ref=ref;problems.push(row);};
    if(photo.error)add('error','analysis_error',photo.error,'photo-tasks');
    if(['failed','interrupted'].includes(run.state)&&run.error)add('error','run_error',run.error,'analysis-results');
    // A command or capture request whose reply never came, or whose receipt was restored at start, needs review. While
    // the request is still in flight (busy) the analysis page says it is checking, which is not a problem yet.
    // ref, the command id, keeps each command an alert of its own.
    const command=photo.pending_command?.uncertain?photo.pending_command:photo.pending_session_command;
    if(!photo.busy&&(photo.pending_command?.uncertain||photo.pending_session_command?.uncertain||photo.session_uncertain===true))add('warning','uncertain','','activity',command?.command_id);
    if(observed&&photo.connection!=='ready')add('warning','connection','', 'connections');
    if(readiness.state==='needs_setup'){
      const reasons=list(readiness.reasons);
      if(reasons.length)for(const reason of reasons.slice(0,12))add('warning','preparation',reason,'preparation');
      else add('warning','preparation','','preparation');
    }
    if(setup.server_error)add('error','preparation_error',setup.server_error,'preparation');
    if(setup.last_result?.state==='failed'&&setup.last_result.error)add('error','preparation_error',setup.last_result.error,'preparation');
    const events=list(photo.events).filter(e=>e&&(!e.run_id||e.run_id===run.run_id)).slice(-100).map(e=>({at:text(e.at),node:text(e.node_id),state:text(e.state),detail:message(e.info)}));
    const revision=photo.plan?.plan_revision;
    const diagnostic={connection:text(photo.connection),supported:typeof photo.supported==='boolean'?photo.supported:null,phase:text(photo.phase),busy:!!photo.busy,last_read_at:text(photo.last_read_at),plan_revision:Number.isSafeInteger(revision)&&revision>=0?revision:null,run_state:text(run.state),server_connected:typeof server.connected==='boolean'?server.connected:null,server_stream:text(server.stream),server_read_at:text(server.lastUpdated),preparation:text(setup.status)};
    const address=endpoint(connection.origin||input.origin);
    const summary=connectionSummary(input);
    const connections={observed:summary.observed,state:summary.state,endpoint:address,analysis_ready:summary.ready,summary,llm_status:text(llm.server?.status),llm_observed:llm.server?.observed===true};
    return {observed,problems:problems.slice(0,30),events,diagnostic,connections};
  }
  root.EfantasWorkbenchStatus={collect,endpoint,connectionSummary};
  if(typeof module!=='undefined'&&module.exports)module.exports={collect,endpoint,connectionSummary};
})(typeof window==='undefined'?globalThis:window);
