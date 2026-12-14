/* Shared assistant pane. Credentials never enter this renderer. No generated HTML. */
(function(root) {
  'use strict';
  const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  // Only app-authored copy is translated. Messages, requests, server values,
  // model IDs, and the context sent to the LLM retain their original text.
  const uiFallbacks={"assistant.ui.options":"Connection and purpose","assistant.ui.connection":"LLM connection","assistant.ui.recommended":"Recommended","assistant.ui.setup_intro":"Choose an external API or a local model. Manage the connection here in the app.","assistant.ui.assistant_purpose":"App assistant: external API or local LLM","assistant.ui.server_local":"Local LLM on server","assistant.ui.configured_suffix":" configured","assistant.ui.providers":"Connect using an OpenAI, Claude, or Gemini API key.","assistant.ui.assistant_use":"Use it for chat, model suggestions, and result explanations. You can connect before choosing a device.","assistant.ui.configure":"API key and model","assistant.ui.local_purpose":"Local LLM: request interpretation and assistant","assistant.ui.local_offer":"Use a local LLM without an API key","assistant.ui.local_use":"Choose a model that fits the analysis server, then prepare it. Select separately whether to use it for chat or result explanations.","assistant.ui.local_choose":"Choose a local LLM","assistant.ui.server_purpose":"LLM used by the server","assistant.ui.unchecked":"Not checked yet","assistant.ui.check_server":"Check server settings","assistant.ui.separate_keys":"App-assistant and server API keys are managed separately. Review and consent before registering a server key. Connect to the analysis server to prepare a local model.","assistant.ui.connect_first":"Check after connecting","assistant.ui.server_connect_note":"Connect to check the server’s request interpretation settings.","assistant.ui.eyebrow":"Task assistant","assistant.ui.heading":"LLM assistant","assistant.ui.collapse":"Collapse LLM assistant","assistant.ui.provider_list":"Local LLM · OpenAI · Claude · Gemini","assistant.ui.configure_first":"Set up an LLM connection","assistant.ui.disconnect":"Disconnect all","assistant.ui.new_chat":"New conversation","assistant.ui.mcp_off":"MCP not connected","assistant.ui.purpose":"Purpose","assistant.ui.chat":"Chat","assistant.ui.analysis":"Result explanations","assistant.ui.purpose_note":"Changing the purpose starts a new conversation.","assistant.ui.conversation":"LLM conversation","assistant.ui.context_heading":"Screen summary shared with the LLM","assistant.ui.context_note":"The conversation and summary go to the selected API provider or the connected server’s local LLM. Analysis shares task, plan, progress, counting scope, and result counts. It excludes images, file paths, raw OCR text, and API keys. MCP query tools do not start or stop analysis.","assistant.ui.input_label":"Ask the LLM","assistant.ui.placeholder":"Ask a question or describe what you want to do","assistant.ui.send":"Send","assistant.ui.cancel":"Stop response","assistant.ui.keyboard_note":"Ctrl/⌘ + Enter to send · Actions are confirmed in the app before they run","assistant.ui.local_busy":"Preparing the local model and writing a response…","assistant.ui.busy":"Writing a response…","assistant.ui.local_verified":"Local assistant response verified","assistant.ui.local_status_note":"Check the server’s local LLM status","assistant.ui.api_verified":"API connection verified","assistant.ui.api_pending":"API key entered · The connection is checked when you send the first message","assistant.ui.not_configured":"Connect an external API or local model.","assistant.ui.same_route":"Chat and result explanations use the same LLM. ","assistant.ui.separate_route":"Chat and result explanations use different LLMs. ","assistant.ui.server_route":"The LLM for search interpretation and automatic reports is configured separately on the server.","assistant.ui.no_fallback":" A failed local connection does not send the request to an external API.","assistant.ui.connect_button":"LLM connection","assistant.ui.empty":"Connect an external API or the server’s local LLM to ask how to use the app or draft an analysis request together.","assistant.ui.role_user":"You","assistant.ui.role_assistant":"Assistant","assistant.ui.role_notice":"App notice","assistant.ui.role_tool":"Tool lookup","assistant.ui.role_proposal":"App action proposal","assistant.ui.role_other":"Notice","assistant.ui.step_connect":"Connect an analysis device","assistant.ui.step_llm":"Configure LLM connection","assistant.ui.step_input":"Choose a photo or video","assistant.ui.step_request":"Enter a request","assistant.ui.step_interpret":"Interpret request","assistant.ui.step_review_task":"Review analysis conditions","assistant.ui.step_plan":"Create an analysis plan","assistant.ui.step_prepare":"Prepare models","assistant.ui.step_review_plan":"Review execution plan","assistant.ui.step_run":"Review before starting analysis","assistant.ui.step_results":"Review analysis results","assistant.ui.apply_photo_request":"Use in the analysis request","assistant.ui.prepare_search":"Prepare search with this request","assistant.ui.apply_search_request":"Use in the search request","assistant.ui.open_suffix":" : open","assistant.ui.desktop_only":"LLM connections are available in the desktop app."};
  const ui=key=>{const fallback=uiFallbacks[key]??key;return root.EfantasLocale?.t(key,{},fallback)??fallback;};
  const h=fallback=>escape(ui(fallback));
  const draftCopy={
    session:"Drafts stay in this window session and are removed when the window closes.",
    restored:"Your unsent draft was restored in this window session.",
    unavailable:"The draft could not be kept. Copy it before refreshing.",
    pending:"Your draft is kept while waiting for a reply.",
    failed:"Your draft was kept after the failed send. Check the connection and try again.",
    cancelled:"The reply was cancelled. Your draft was kept.",
    clear:"Clear draft"
  };
  const draftText=name=>{const fallback=draftCopy[name];return fallback===undefined?'':root.EfantasLocale?.t('assistant.draft.'+name,{},fallback)??fallback;};
  const fixedSpan=key=>'<span data-assistant-copy="'+escape(key)+'">'+h(key)+'</span>';
  const unconnectedServer={title:"assistant.ui.connect_first",message:"assistant.ui.server_connect_note"};
  let setupState={routing:{},server:unconnectedServer};
  function serverSetupPresentation(server){
    const summary=root.EfantasWorkbenchStatus?.connectionSummary();
    const tr=(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback;
    if(summary?.ready===true&&(server===unconnectedServer||['waiting','offline','unavailable'].includes(server.status)))
      return {title:summary.label,message:tr('assistant.ui.server_connected_check',"The server is connected. Refresh its request interpretation LLM settings.")};
    if(summary?.ready===false)return {title:summary.label,message:tr('assistant.ui.server_reconnect',"Reconnect the analysis device, then check its LLM settings.")};
    if(summary?.state==='checking')return {title:summary.label,message:tr('assistant.ui.server_checking',"The request interpretation LLM settings will be available after the connection check.")};
    return {title:server===unconnectedServer?ui(server.title):server.title,message:server===unconnectedServer?ui(server.message):server.message};
  }
  function setupPanel(value=setupState){
    const chat=value.routing?.chat,server=value.server||{};
    const {title:serverTitle,message:serverMessage}=serverSetupPresentation(server);
    return ("<section class=\"panel llm-setup-card\" data-key=\"llm-setup-card\"><div class=\"section-heading\"><h2>"+h("assistant.ui.connection")+"</h2><span class=\"badge\">"+h("assistant.ui.recommended")+"</span></div><p>"+h("assistant.ui.setup_intro")+"</p><div class=\"llm-setup-purposes\"><div><strong>"+h("assistant.ui.assistant_purpose")+"</strong><p>")+escape(chat?.configured?(chat.provider==='local'?(ui("assistant.ui.server_local")):chat.provider)+' : '+chat.model+(ui("assistant.ui.configured_suffix")):(ui("assistant.ui.providers")))+("</p><small>"+h("assistant.ui.assistant_use")+"</small><button type=\"button\" class=\"button primary\" data-llm-setup=\"open\">"+h("assistant.ui.configure")+"</button></div><div class=\"llm-setup-local\"><strong>"+h("assistant.ui.local_purpose")+"</strong><p>")+escape(server.profile==='local'?serverTitle:(ui("assistant.ui.local_offer")))+("</p><small>"+h("assistant.ui.local_use")+"</small><button type=\"button\" class=\"button secondary-button\" data-llm-setup=\"local\">"+h("assistant.ui.local_choose")+"</button></div><div class=\"llm-setup-server\"><strong>"+h("assistant.ui.server_purpose")+"</strong><p>")+escape(serverTitle||(ui("assistant.ui.unchecked")))+'</p><small>'+escape(serverMessage||'')+'</small>'+(server.provider_text?'<p class="settings-note server-provider-summary">'+escape(server.provider_text)+'</p>':'')+ (server.hints||[]).map(h=>'<p class="settings-note">'+escape(h)+'</p>').join('')+("<button type=\"button\" class=\"button secondary-button\" data-llm-setup=\"check\">"+h("assistant.ui.check_server")+"</button></div></div><p class=\"settings-note\">"+h("assistant.ui.separate_keys")+"</p></section>");
  }
  root.EfantasLLMSetup={render:setupPanel,snapshot:()=>setupState};
  root.document?.addEventListener('click',e=>{const action=e.target.closest('[data-llm-setup]')?.dataset.llmSetup;if(action==='open')root.EfantasPlatform.assistantApi?.openSettings();if(action==='local')root.EfantasPlatform.assistantApi?.openLocalSettings();if(action==='check'){root.EfantasPlatform.assistantApi?.refreshServer();root.EfantasPlatform.assistantApi?.openSettings();}});
  const pages={activity:"Activity",'analysis-results':"Analysis results",'task-models':"Analysis models",preparation:"Preparation",identity:"Person comparison",references:"References",connections:"Device connection",settings:"LLM & app settings",tools:"Server tools",experiments:"Experiment notes",progress:"Device search request",home:"Home",domains:"Domains",models:"Device models",chain:"Execution chain",configuration:"Configuration status",search:"Device search status",monitor:"Device live video",results:"Device discoveries",tasks:"Tasks",operations:"Operations",'photo-tasks':"New analysis",'task-documents':"Task documents"};
  function mcpPresentation(state) {
    const code=Object.hasOwn(state,'mcp_state')?state.mcp_state:['disconnected','connecting','ready','no_tools'].find(name=>{
      const label=root.EfantasLegacyKorean?.['mcp.'+name];
      return typeof label==='string'&&label.length>0&&state.mcp===label;
    });
    const labels={disconnected:"Not connected",connecting:"Connecting",ready:"Read-only connection",no_tools:"No supported read tools",error:"Connection error",unknown:"Status unavailable"};
    const known=typeof code==='string'&&Object.hasOwn(labels,code)?code:'unknown';
    return root.EfantasLocale?.t('assistant.mcp.'+known,{},labels[known])??labels[known];
  }
  function initialVisibility(saved,configured,compact) {
    return typeof saved==='boolean'?saved:configured===true&&!compact;
  }
  const list=value=>Array.isArray(value)?value:[];
  const record=value=>value&&typeof value==='object'&&!Array.isArray(value)?value:{};
  const privateText=/[\\\x00-\x1f\x7f]|:\/\/|(?:^|\s)(?:\/|[A-Za-z]:\/)|(?:^|\/)\.\.(?:\/|$)|(?:sk-|AIza)[A-Za-z0-9_-]{8,}/;
  const text=value=>typeof value==='string'&&value.length<=120&&!privateText.test(value)?value:'';
  const conditionValue=value=>typeof value==='string'?value.length<=128&&!privateText.test(value)?value:undefined:typeof value==='boolean'||typeof value==='number'&&Number.isFinite(value)?value:undefined;
  const id=value=>typeof value==='string'&&!privateText.test(value)&&/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/.test(value)?value:'';
  const modelId=value=>typeof value==='string'&&!privateText.test(value)&&value.length<=160&&/^[A-Za-z0-9][A-Za-z0-9_./:@+\-]*$/.test(value)?value:'';
  const number=value=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0&&value<=1e9?value:undefined;
  const positive=value=>number(value)>0?value:undefined;
  const enumValue=(value,allowed,fallback='')=>allowed.includes(value)?value:fallback;
  const runStates=['queued','preparing','running','cancelling','succeeded','failed','cancelled','interrupted'];
  const nodeStates=['pending','queued','preparing','running','cancelling','succeeded','failed','cancelled','interrupted','skipped'];
  // The consent preview shows the exact note the app sends with the summary, so it reads the same wire text.
  const limitation=(root.EfantasLegacyKorean?.["c187.native.assistant_protocol.2612a7c64619"]??"The photo/video analysis summary observed when the user sent this message. It is not a new server query or a live video. updated_at is the run record update time. Images, paths and raw OCR text are excluded.");
  function matchSummary(expression,conditions) {
    const known=new Set(conditions.map(value=>value.condition_id));let remaining=64;
    function read(value,depth=0){
      if(!value||typeof value!=='object'||Array.isArray(value)||depth>6||--remaining<0)return null;
      if(value.op==='condition')return known.has(value.condition_id)?{op:'condition',condition_id:value.condition_id}:null;
      if(value.op==='not'){const arg=read(value.arg,depth+1);return arg?{op:'not',arg}:null;}
      if(!['all','any','at_least'].includes(value.op)||!Array.isArray(value.args)||!value.args.length)return null;
      const args=value.args.map(arg=>read(arg,depth+1));if(args.some(arg=>!arg))return null;
      if(value.op==='at_least')return positive(value.k)&&value.k<=args.length?{op:value.op,k:value.k,args}:null;
      return {op:value.op,args};
    }
    return read(expression);
  }
  function compactFields(value){
    if(Array.isArray(value))return value.map(compactFields);
    if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).filter(([key,item])=>item!==''&&item!==undefined&&(item!==null||['supported','total'].includes(key))).map(([key,item])=>[key,compactFields(item)]));
    return value;
  }
  const conditionsIdentity=task=>list(task.conditions).some(condition=>condition?.kind==='attribute'&&condition.attribute==='identity'&&condition.role_id===task.output?.role_id);
  function publicAnalysisId(value,model=false){
    if(typeof value!=='string'||value.length>160||/^(?:sk[-_]|AIza|gh[pousr]_|hf_|AKIA|xox[baprs]-)/i.test(value))return undefined;
    return (model?/^(?:hf:[A-Za-z0-9][A-Za-z0-9_.@+\-]*\/[A-Za-z0-9][A-Za-z0-9_.@+\-]*|[A-Za-z0-9][A-Za-z0-9_.@+\-]*)$/:/^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}$/).test(value)?value:undefined;
  }
  function analysisTime(value){return typeof value==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value)&&Number.isFinite(Date.parse(value))?value:undefined;}
  function commonTaskSummary(snapshot) {
    if(!snapshot||typeof snapshot!=='object')return null;
    const state=record(snapshot.state),draft=record(snapshot.draft);
    const input=record(state.input),task=record(state.task),plan=record(state.plan),run=record(state.run);
    let result={server_instance_id:id(state.server_instance_id),connection:enumValue(state.connection,['ready','checking','unavailable','error','disconnected','connecting'],'unavailable'),supported:typeof state.supported==='boolean'?state.supported:null,can_write:state.can_write===true,busy:state.busy===true,watching:snapshot.watching===true,phase:enumValue(state.phase,['input','request','interpreting','clarification','confirm','planning','plan','running','result','connecting'],'connecting'),task_confirmed:state.task_confirmed===true&&!draft.changed&&!draft.warningReviewRequired,plan_confirmed:state.plan_confirmed===true&&!draft.changed&&!draft.warningReviewRequired,pending_command:!!state.pending_command,draft_changed:draft.changed===true,warning_review_required:draft.warningReviewRequired===true,summary_truncated:false,limitation};
    if(id(input.input_id)&&['image','video','camera','screen'].includes(input.kind))result.input={input_id:id(input.input_id),kind:input.kind};
    const matchesInput=refs=>!refs.length||!!result.input&&refs.includes(input.input_id);
    const matchesDocumentInput=refs=>matchesInput(refs.map(item=>item?.input_id))&&refs.every(item=>item?.input_id!==input.input_id||item.kind===input.kind);
    if(id(task.task_id)&&matchesDocumentInput(list(task.inputs))){
      let incomplete=false;
      const roles=list(task.roles).slice(0,8).map(role=>{
        const row={role_id:id(role?.role_id),concept:text(role?.concept),parent_role_id:id(role?.parent_role_id)};
        if(!row.role_id||!row.concept||role?.parent_role_id&&!row.parent_role_id)incomplete=true;
        return row;
      }).filter(role=>role.role_id);
      const conditions=list(task.conditions).slice(0,16).map(condition=>{
        const row={condition_id:id(condition?.condition_id),role_id:id(condition?.role_id),kind:enumValue(condition?.kind,['attribute','text'],'unknown'),attribute:text(condition?.attribute),operator:text(condition?.operator),value:conditionValue(condition?.value)};
        if(!row.condition_id||!row.role_id||row.kind==='unknown'||!row.operator||row.value===undefined||row.value===''||row.kind==='attribute'&&!row.attribute)incomplete=true;
        return row;
      }).filter(condition=>condition.condition_id&&condition.role_id);
      result.task={task_id:id(task.task_id),action:enumValue(task.action,['find','count','track','describe'],'unknown'),roles,conditions,match_op:enumValue(task.match?.expr?.op,['all','any','not','at_least','condition'],'none')};
      if(incomplete)result.summary_truncated=true;
      if(task.match?.expr){const expression=!incomplete&&matchSummary(task.match.expr,conditions);if(expression)result.task.match_expr=expression;else result.summary_truncated=true;}
    }
    const coherentPlan=!!result.task&&id(plan.plan_id)&&positive(plan.plan_revision)&&plan.task_id===task.task_id&&matchesDocumentInput(list(plan.inputs));
    const selectedMatches=!state.selected_run_id||state.selected_run_id===run.run_id;
    const coherentRun=!!coherentPlan&&selectedMatches&&id(run.run_id)&&run.task_id===task.task_id&&run.plan_id===plan.plan_id&&run.plan_revision===plan.plan_revision&&matchesInput(list(run.input_ids));
    if(coherentPlan){
      const observed=new Map(coherentRun?list(run.node_states).map(node=>[id(node?.node_id),enumValue(node?.state,nodeStates)]):[]);
      result.plan={plan_id:id(plan.plan_id),task_id:id(plan.task_id),plan_revision:plan.plan_revision,readiness:enumValue(plan.readiness?.state??state.readiness?.state,['ready','needs_setup','needs_clarification','unsupported'],'unknown'),nodes:list(plan.nodes).slice(0,16).map(node=>({node_id:id(node?.node_id),block:text(node?.block),card_id:modelId(node?.model?.card_id),revision:modelId(node?.model?.revision),runtime:text(node?.model?.runtime),state:observed.get(id(node?.node_id))||'pending'})).filter(node=>node.node_id)};
      if(typeof plan.quality?.confirmed==='boolean')result.plan.quality_confirmed=plan.quality.confirmed;
    }
    if(selectedMatches&&id(run.run_id)){
      result.run={run_id:id(run.run_id),task_id:id(run.task_id),plan_id:id(run.plan_id),state:enumValue(run.state,runStates,'unknown'),updated_at:text(run.updated_at)};
      if(positive(run.plan_revision))result.run.plan_revision=run.plan_revision;
      if(coherentRun){
        if(typeof run.quality?.confirmed==='boolean')result.run.quality_confirmed=run.quality.confirmed;
        result.run.node_states=list(run.node_states).slice(0,16).map(node=>({node_id:id(node?.node_id),state:enumValue(node?.state,nodeStates,'unknown')})).filter(node=>node.node_id&&list(plan.nodes).some(p=>p?.node_id===node.node_id));
        const progress=record(state.progress);
        if(progress.input_id===input.input_id&&progress.session_id===run.run_id&&number(progress.done)!==undefined&&number(progress.seq)!==undefined&&(progress.total===null||number(progress.total)!==undefined&&progress.total>=progress.done))result.run.progress={done:progress.done,total:progress.total,seq:progress.seq,unit:'samples'};
        const output=record(run.result),items=list(output.data?.items);
        const liveFrame=['camera','screen'].includes(input.kind)&&list(plan.nodes).some(node=>node?.block==='source.session_frame');
        const temporal=['video','camera','screen'].includes(input.kind)&&!liveFrame;
        const tracks=new Set(temporal?items.filter(item=>item?.kind==='detection'&&item.role_id===task.output?.role_id&&item.object_ref?.input_id===input.input_id&&id(item.object_ref?.object_id)&&item.frame_ref?.input_id===input.input_id&&typeof item.frame_ref.pts_s==='number'&&Number.isFinite(item.frame_ref.pts_s)&&item.frame_ref.pts_s>=0&&number(item.object_ref?.frame_index)!==undefined&&item.object_ref.frame_index===item.frame_ref.frame_index&&item.track_ref?.input_id===input.input_id&&item.track_ref.session_id===run.run_id&&id(item.track_ref.track_id)).map(item=>item.track_ref.track_id):[]);
        const objectKey=ref=>JSON.stringify([ref?.input_id,ref?.frame_index,ref?.object_id]);
        const matchTruth=new Map();
        for(const row of items)if(row?.kind==='predicate'&&row.object_ref){const key=objectKey(row.object_ref);matchTruth.set(key,matchTruth.has(key)&&matchTruth.get(key)!==row.value?'unknown':row.value);}
        const matchedTracks=new Set(items.filter(row=>row?.kind==='detection'&&matchTruth.get(objectKey(row.object_ref))==='true').map(row=>row.track_ref?.track_id));
        const timeline=record(state.timeline),sameTimeline=timeline.run_id===run.run_id&&timeline.input_id===input.input_id&&timeline.session_id===run.run_id&&timeline.role_id===task.output?.role_id;
        const identity=conditionsIdentity(task)&&list(plan.nodes).some(node=>node.block==='aggregate.count'&&node.params?.same_identity===true&&node.params?.role_id===task.output?.role_id&&node.params?.scope===task.aggregate?.scope);
        function validCount(item){
          if(item?.kind!=='count'||number(item.value)===undefined||!task.output?.role_id||item.role_id!==task.output.role_id)return false;
          if(input.kind==='image')return item.scope==='frame'&&item.frame_ref?.input_id===input.input_id&&list(run.input_ids).includes(input.input_id)&&item.frame_ref.frame_index===0;
          if(liveFrame)return item.scope==='frame'&&task.aggregate?.scope==='frame'&&task.aggregate?.of===item.role_id&&item.frame_ref?.input_id===input.input_id&&list(run.input_ids).includes(input.input_id)&&number(item.frame_ref?.frame_index)!==undefined&&typeof item.frame_ref?.captured_at==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(item.frame_ref.captured_at)&&Number.isFinite(Date.parse(item.frame_ref.captured_at));
          if(!temporal||!['unique_tracks','appearances'].includes(item.scope)||task.aggregate?.scope!==item.scope||task.aggregate?.of!==item.role_id||item.input_id!==input.input_id||item.session_id!==run.run_id||!Array.isArray(item.track_refs)||item.frame_ref)return false;
          const refs=item.track_refs.map(ref=>id(ref?.track_id));
          if(refs.some((ref,n)=>!ref||item.track_refs[n].input_id!==input.input_id||item.track_refs[n].session_id!==run.run_id||!tracks.has(ref))||new Set(refs).size!==refs.length)return false;
          if(list(task.conditions).length&&refs.some(ref=>!matchedTracks.has(ref)))return false;
          if(item.scope==='unique_tracks'&&!identity)return refs.length===item.value&&(list(task.conditions).length>0||tracks.size===item.value);
          if(!sameTimeline||timeline.count_scope!==item.scope)return false;
          const selected=list(timeline.tracks).filter(row=>row.counted===true);
          const selectedIds=selected.map(row=>row.track_ref?.track_id);
          if(selected.length!==refs.length||new Set(selectedIds).size!==refs.length||selectedIds.some(ref=>!refs.includes(ref))||selected.some(row=>row.track_ref?.input_id!==input.input_id||row.track_ref?.session_id!==run.run_id))return false;
          const spans=identity?list(timeline.identity?.segments):selected.flatMap(row=>list(row.segments));
          if(spans.some(seg=>typeof seg.start_s!=='number'||!Number.isFinite(seg.start_s)||seg.start_s<0||typeof seg.end_s!=='number'||!Number.isFinite(seg.end_s)||seg.end_s<seg.start_s))return false;
          if(identity&&(spans.some(seg=>!Array.isArray(seg.tracks)||seg.tracks.some(ref=>!refs.includes(ref)))||refs.some(ref=>!spans.some(seg=>seg.tracks.includes(ref)))))return false;
          return item.value===(item.scope==='unique_tracks'?(refs.length?1:0):spans.length);
        }
        const counts=items.filter(validCount);
        const count=counts.length===1?counts[0]:null;
        if(counts.length>1)result.summary_truncated=true;
        if(output.data?.run_id===run.run_id){
          const refKey=ref=>id(ref?.input_id)&&id(ref?.object_id)&&number(ref?.frame_index)!==undefined?JSON.stringify([ref.input_id,ref.frame_index,ref.object_id]):null;
          const refs=new Set(items.filter(item=>item?.kind==='detection'&&item.role_id===task.output?.role_id&&list(run.input_ids).includes(item.object_ref?.input_id)).map(item=>refKey(item.object_ref)).filter(Boolean));
          const byObject=new Map();
          for(const item of items){const key=refKey(item?.object_ref);if(item?.kind!=='predicate'||!key||!refs.has(key))continue;const truth=enumValue(item.value,['true','false','unknown'],'unknown');byObject.set(key,byObject.has(key)&&byObject.get(key)!==truth?'unknown':truth);}
          const predicates=[...byObject.values()];
          result.run.result={kind:count?'count':predicates.length?'matches':'none',evidence_count:Math.min(1e9,new Set(list(output.evidence_ids).filter(value=>id(value))).size)};
          if(typeof output.complete==='boolean')result.run.result.complete=output.complete;
          if(temporal){result.run.result.track_count=tracks.size;if(!count)result.run.result.kind='tracks';}if(count){result.run.result.count=count.value;result.run.result.count_scope=count.scope;if(count.scope==='frame'){result.run.result.frame_count=count.value;result.run.result.count_meaning='captured_frame';if(liveFrame)result.run.result.captured_at=count.frame_ref.captured_at;}if(temporal)result.run.result.count_meaning=identity?'reference_similarity':count.scope==='appearances'?'appearance_segments':'tracking_ids';if(list(task.conditions).length)result.run.result.filtered=true;if(typeof count.complete==='boolean')result.run.result.count_complete=count.complete;}
          if(predicates.length){for(const [name,truth] of [['matched','true'],['not_matched','false'],['unknown','unknown']])result.run.result[name]=predicates.filter(value=>value===truth).length;}
        }
      }
    }
    result.summary_truncated=result.summary_truncated||list(task.roles).length>8||list(task.conditions).length>16||list(plan.nodes).length>16||list(run.node_states).length>16;
    result=compactFields(result);
    // Keep identity, status and counts even when a server supplies very long lists.
    const compact=[result.plan?.nodes,result.run?.node_states,result.task?.conditions,result.task?.roles].filter(Array.isArray);
    while(JSON.stringify(result).length>5400){const row=compact.find(value=>value.length);if(!row)break;row.pop();if(row===result.task?.conditions)delete result.task.match_expr;result.summary_truncated=true;}
    return result;
  }
  function applyProposalDraft(proposal,app,platform) {
    if(!proposal||!Object.hasOwn(pages,proposal.page))return 'unavailable';
    if(!proposal.request)return 'opened';
    if(proposal.page==='photo-tasks'){
      if(typeof app?.photoTasks?.prepareRequest!=='function')return 'unavailable';
      return app.photoTasks.prepareRequest(proposal.request)?'photo-draft':'blocked';
    }
    if(proposal.page==='progress')return platform?.promptFlow&&app?.flow?.prepareRequest(proposal.request)?'draft':'unavailable';
    if(proposal.page!=='search')return 'unavailable';
    if(!app?.newSearch||!platform?.searchControl)return 'unavailable';
    return app.newSearch.setRequest(proposal.request)?'draft':'blocked';
  }
  function taskStatus(value) {
    if(typeof value!=='string'||!value)return 'unknown';
    if(['idle','waiting','ready','running','starting','stopped','paused','failed','cancelled','cancelling','succeeded','unknown','deploying','ended','error'].includes(value))return value;
    return ['none','running','stopped'].some(name=>{
      const label=root.EfantasLegacyKorean?.['assistant.task_status.'+name];
      return typeof label==='string'&&label.trim().length>0&&value===label;
    })?value:'unknown';
  }
  function context(app,hash,purpose) {
    const page=String(hash||'').slice(1).split('/')[0];
    const state=app?.provider?.snapshot?.()||{};
    const domain=app?.domains?.snapshot?.();
    const result={page:Object.hasOwn(pages,page)?page:'home',mode:app?.mode==='api'?'api':app?.mode==='welcome'?'unconnected':'sample',connected:state.connected===true,
      task_status:taskStatus(state.task?.status),domain:typeof domain?.selected?.id==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.\-]{0,119}$/.test(domain.selected.id)?publicAnalysisId(domain.selected.id):undefined,
      result_count:Array.isArray(state.events)?state.events.length:0};
    // Filtering is synchronous and read-only. Avoid cloning loaded photo bytes
    // whenever the chat's context preview refreshes.
    const common=commonTaskSummary(typeof app?.photoTasks?.assistantSnapshot==='function'?app.photoTasks.assistantSnapshot():app?.photoTasks?.snapshot?.());
    if(common)result.common_task=common;
    if(purpose==='analysis') {
      // As with the common task note, the preview reads the wire text the app sends with the events.
      const modelState=app?.models?.snapshot?.();
      result.analysis={observed_at:analysisTime(state.lastUpdated),connected:state.connected===true,
        chain:list(modelState?.value?.layers).slice(0,10).map((l,index)=>({name:(root.EfantasLegacyKorean?.["c187.renderer.layer"]??"Model layer ")+(index+1),model:publicAnalysisId(l?.model,true),enabled:typeof l?.enabled==='boolean'?l.enabled:undefined})),
        events:list(state.events).slice(0,3).map(e=>({id:publicAnalysisId(e?.id),query_id:publicAnalysisId(e?.queryId),at:analysisTime(e?.timestamp),score:typeof e?.score==='number'&&Number.isFinite(e.score)&&e.score>=-1&&e.score<=1?e.score:undefined,score_kind:enumValue(e?.scoreKind,['confidence','similarity','cosine','model_score','unknown'],undefined)})),
        limitation:(root.EfantasLegacyKorean?.["c187.native.assistant_protocol.01deb0046c0b"]??"Only IDs, timestamps and scores of up to three recent events are shared. Event titles, descriptions, raw OCR text and model paths are excluded. These events may not belong to the current run generation.")};
    }
    return result;
  }
  async function mount() {
    await root.EfantasPlatform.ready;
    const pane=document.querySelector('#assistant-panel'),toggle=document.querySelector('#assistant-toggle');
    if(!pane||!toggle)return;
    const bridge=root.EfantasPlatform.assistantApi;
    pane.innerHTML=("<div class=\"assistant-options\"><div class=\"assistant-heading\"><div><span class=\"eyebrow\">"+fixedSpan("assistant.ui.eyebrow")+"</span><h2>"+fixedSpan("assistant.ui.heading")+"</h2></div><button id=\"assistant-hide\" type=\"button\" class=\"icon-button\" aria-label=\""+h("assistant.ui.collapse")+"\" data-assistant-aria=\"assistant.ui.collapse\">×</button></div>")
      +("<div class=\"assistant-connection\"><strong id=\"assistant-provider\">"+fixedSpan("assistant.ui.provider_list")+"</strong><p id=\"assistant-status\" role=\"status\">"+fixedSpan("assistant.ui.configure_first")+"</p><div class=\"assistant-buttons\"><button id=\"assistant-connect\" type=\"button\" class=\"button secondary-button\">"+fixedSpan("assistant.ui.connection")+"</button><button id=\"assistant-new\" type=\"button\" class=\"button secondary-button\">"+fixedSpan("assistant.ui.new_chat")+"</button></div></div>")
      +("<details class=\"assistant-secondary-options\"><summary>"+fixedSpan("assistant.ui.options")+"</summary><button id=\"assistant-disconnect\" type=\"button\" class=\"button secondary-button\" hidden>"+fixedSpan("assistant.ui.disconnect")+"</button><small id=\"assistant-mcp\">"+fixedSpan("assistant.ui.mcp_off")+"</small><fieldset class=\"assistant-purpose\"><legend>"+fixedSpan("assistant.ui.purpose")+"</legend><label><input type=\"radio\" name=\"assistant-purpose\" value=\"chat\" checked>"+fixedSpan("assistant.ui.chat")+"</label><label><input type=\"radio\" name=\"assistant-purpose\" value=\"analysis\">"+fixedSpan("assistant.ui.analysis")+"</label><small>"+fixedSpan("assistant.ui.purpose_note")+"</small></fieldset><p id=\"assistant-routing\" class=\"field-help\"></p></details></div>")
      +("<div id=\"assistant-messages\" class=\"assistant-messages\" role=\"log\" aria-label=\""+h("assistant.ui.conversation")+"\" data-assistant-aria=\"assistant.ui.conversation\" aria-live=\"polite\"></div>")
      +("<div class=\"assistant-compose\"><details><summary>"+fixedSpan("assistant.ui.context_heading")+"</summary><pre id=\"assistant-context\"></pre><p>"+fixedSpan("assistant.ui.context_note")+"</p></details>")
      +("<label class=\"sr-only\" for=\"assistant-input\">"+fixedSpan("assistant.ui.input_label")+"</label><textarea id=\"assistant-input\" rows=\"3\" maxlength=\"6000\" placeholder=\""+h("assistant.ui.placeholder")+"\" data-assistant-placeholder=\"assistant.ui.placeholder\" aria-describedby=\"assistant-help assistant-draft-status\"></textarea><p id=\"assistant-draft-status\" class=\"field-help\" role=\"status\" aria-live=\"polite\" hidden></p><div class=\"assistant-buttons\"><button id=\"assistant-send\" type=\"button\" class=\"button primary\">"+fixedSpan("assistant.ui.send")+"</button><button id=\"assistant-cancel\" type=\"button\" class=\"button secondary-button\" hidden>"+fixedSpan("assistant.ui.cancel")+"</button><button id=\"assistant-draft-clear\" type=\"button\" class=\"button secondary-button\" hidden>"+escape(draftText('clear'))+"</button></div><small id=\"assistant-help\">"+fixedSpan("assistant.ui.keyboard_note")+"</small></div>");
    const el=id=>document.getElementById('assistant-'+id);
    const preferences=root.EfantasPlatform.preferences,visibilityKey='assistant-pane-open-v1';
    let savedVisibility=preferences.get(visibilityKey,null),state={messages:[]},lastMessages='',disposed=false;
    let draft=null;
    function renderDraft(value=draft?.snapshot()){
      if(!value)return;
      // A completion only clears the version that was sent. A new edit is a
      // separate draft and remains available even while a reply is in flight.
      if(el('input').value!==value.text)el('input').value=value.text;
      el('draft-status').textContent=draftText(value.notice);el('draft-status').hidden=!value.notice;
      el('draft-clear').textContent=draftText('clear');el('draft-clear').hidden=!value.text.trim();
    }
    let sessionStorage=null;try{sessionStorage=root.sessionStorage;}catch(_){}
    draft=root.EfantasAssistantDraft?.create({storage:sessionStorage,onChange:renderDraft})||null;
    el('input').addEventListener('input',()=>draft?.update(el('input').value));
    el('draft-clear').addEventListener('click',()=>{draft?.clear();if(!draft)el('input').value='';});
    const locallyApplied=new Set();
    if(typeof savedVisibility!=='boolean')savedVisibility=null;
    function applyVisibility(visible){pane.hidden=!visible;toggle.setAttribute('aria-expanded',String(visible));}
    function show(visible){savedVisibility=!!visible;preferences.set(visibilityKey,savedVisibility);applyVisibility(visible);if(visible)el('input').focus();else toggle.focus();}
    toggle.addEventListener('click',()=>show(pane.hidden));el('hide').addEventListener('click',()=>show(false));
    let compact=root.innerWidth<1150;
    const docked=()=>['requested','ready'].includes(document.body.dataset.workbenchShell);
    // In the wide docked layout the assistant is a third column; below 1120 px it would squeeze the work area, so
    // without a saved choice it starts closed there. Narrower stacked layouts show it as a tab and keep it.
    const dockedRoom=()=>(root.EfantasWorkbenchShell?.responsiveModeFor?.(root.innerWidth,root.innerHeight)||'wide')!=='wide'||root.innerWidth>=1120;
    applyVisibility(savedVisibility===null&&docked()?dockedRoom():initialVisibility(savedVisibility,false,compact));
    const resized=()=>{
      const next=root.innerWidth<1150;
      // A wide sidebar becoming a drawer must not cover the user's current work.
      // Explicitly opening the drawer at a small width remains the user's choice.
      if(!docked()&&next&&!compact){pane.hidden=true;toggle.setAttribute('aria-expanded','false');}
      // The docked default follows the width; a saved open/closed choice is never overwritten.
      if(docked()&&savedVisibility===null&&pane.hidden===dockedRoom())applyVisibility(dockedRoom());
      compact=next;
    };
    root.addEventListener('resize',resized);
    root.addEventListener('pagehide',()=>root.removeEventListener('resize',resized),{once:true});
    // A short pane folds the status note to one line; its full text stays available as a tooltip.
    const statusTitle=()=>{el('status').title=el('status').textContent;};
    new MutationObserver(statusTitle).observe(el('status'),{childList:true,characterData:true,subtree:true});statusTitle();
    function summary(){const value=context(root.EfantasDesktop,root.location.hash,state.purpose);el('context').textContent=JSON.stringify(value,null,2);return value;}
    function render(raw,localeOnly=false){
      try {state=JSON.parse(raw);}catch(_){return;}
      if(!localeOnly)draft?.bind(state.draft);
      // A disconnected assistant uses no work area by default. Automatic fitting
      // never overwrites an explicit open/closed choice saved by the user.
      if(!localeOnly&&savedVisibility===null)applyVisibility(docked()?dockedRoom():initialVisibility(null,state.configured,compact));
      const nextSetup={routing:state.routing||{},server:state.server||{}};
      if(!localeOnly&&JSON.stringify(nextSetup)!==JSON.stringify(setupState)){setupState=nextSetup;document.dispatchEvent(new Event('llm-setup-changed'));}
      el('provider').textContent=state.configured?({local:(ui("assistant.ui.server_local")),openai:'OpenAI',claude:'Claude',gemini:'Gemini'}[state.provider]||'LLM')+(state.model?' · '+state.model:''):(root.EfantasLocale?.t('assistant.ui.chat_unconnected',{},'Chat: not connected')??'Chat: not connected');
      el('status').textContent=state.busy?(state.provider==='local'?(ui("assistant.ui.local_busy")):(ui("assistant.ui.busy"))):state.provider==='local'?(state.verified?(ui("assistant.ui.local_verified")):state.local_assistant?.message||(ui("assistant.ui.local_status_note"))):state.verified?(ui("assistant.ui.api_verified")):state.configured?(ui("assistant.ui.api_pending")):(ui("assistant.ui.not_configured"));
      el('mcp').textContent='MCP: '+mcpPresentation(state);
      pane.querySelectorAll('[name=assistant-purpose]').forEach(input=>{input.checked=input.value===(state.purpose||'chat');input.disabled=!!state.busy;});
      const sameRoute=state.routing?.chat?.provider===state.routing?.analysis?.provider&&state.routing?.chat?.model===state.routing?.analysis?.model;
      el('routing').textContent=state.configured?(sameRoute?(ui("assistant.ui.same_route")):(ui("assistant.ui.separate_route")))+(ui("assistant.ui.server_route"))+(state.provider==='local'?(ui("assistant.ui.no_fallback")):''):(root.EfantasLocale?.t('assistant.ui.chat_separate',{},'App chat is separate from the server LLM that interprets requests.')??'App chat is separate from the server LLM that interprets requests.');
      summary();
      el('connect').disabled=!bridge||!!state.busy;el('connect').textContent=(ui("assistant.ui.connect_button"));
      el('disconnect').hidden=!state.configured;el('send').disabled=!state.configured||!!state.busy;
      el('cancel').hidden=!state.busy;
      if(!bridge){el('status').textContent=ui("assistant.ui.desktop_only");for(const id of ['connect','send','new'])el(id).disabled=true;}
      const serialized=JSON.stringify([state.messages,state.busy,state.active_proposals,root.EfantasLocale?.language?.()]);
      if(serialized===lastMessages)return;
      lastMessages=serialized;
      if(!localeOnly)locallyApplied.clear();
      const log=el('messages'),nearBottom=log.scrollHeight-log.clientHeight-log.scrollTop<60;
      log.replaceChildren();
      if(!state.messages.length){const p=document.createElement('p');p.className='assistant-empty';p.textContent=(ui("assistant.ui.empty"));log.append(p);}
      for(const message of state.messages){
        const item=document.createElement('article');item.className='assistant-message '+message.role;
        const label=document.createElement('strong');label.textContent=({user:(ui("assistant.ui.role_user")),assistant:(ui("assistant.ui.role_assistant")),notice:(ui("assistant.ui.role_notice")),tool:(ui("assistant.ui.role_tool")),proposal:(ui("assistant.ui.role_proposal"))})[message.role]||(ui("assistant.ui.role_other"));
        const text=document.createElement('p');text.setAttribute('data-preserve-text','');text.textContent=message.text;item.append(label,text);
        const proposal=message.proposal;
        if(proposal?.source==='guide'&&typeof proposal.step==='string'){
          const labels={connect:(ui("assistant.ui.step_connect")),llm:(ui("assistant.ui.step_llm")),input:(ui("assistant.ui.step_input")),request:(ui("assistant.ui.step_request")),interpret:(ui("assistant.ui.step_interpret")), 'review-task':(ui("assistant.ui.step_review_task")),plan:(ui("assistant.ui.step_plan")),prepare:(ui("assistant.ui.step_prepare")), 'review-plan':(ui("assistant.ui.step_review_plan")),run:(ui("assistant.ui.step_run")),results:(ui("assistant.ui.step_results"))};
          if(Object.hasOwn(labels,proposal.step)){
            const button=document.createElement('button');button.type='button';button.className='button secondary-button';
            button.textContent=labels[proposal.step];button.disabled=!!state.busy||!(state.active_proposals||[]).includes(proposal.id)||locallyApplied.has(proposal.id);
            button.addEventListener('click',()=>{button.disabled=true;locallyApplied.add(proposal.id);bridge.applyProposal(proposal.id);});item.append(button);
          }
        }else if(proposal&&Object.hasOwn(pages,proposal.page)){
          if(proposal.request){const draft=document.createElement('blockquote');draft.setAttribute('data-preserve-text','');draft.textContent=proposal.request;item.append(draft);}
          const button=document.createElement('button');button.type='button';button.className='button secondary-button';
          const pageName=root.EfantasLocale?.t('route.'+proposal.page+'.title',{},pages[proposal.page])??pages[proposal.page];
          button.textContent=proposal.request?(proposal.page==='photo-tasks'?(ui("assistant.ui.apply_photo_request")):proposal.page==='progress'?(ui("assistant.ui.prepare_search")):(ui("assistant.ui.apply_search_request"))):(root.EfantasLocale?.t('assistant.ui.open_page',{page:pageName},'Open '+pageName)??'Open '+pageName);
          button.disabled=!!state.busy||!(state.active_proposals||[]).includes(proposal.id)||locallyApplied.has(proposal.id);
          button.addEventListener('click',()=>{button.disabled=true;locallyApplied.add(proposal.id);bridge.applyProposal(proposal.id);});item.append(button);
        }
        log.append(item);
      }
      // Start the empty-state explanation at the top, even in a short pane.
      if(nearBottom)log.scrollTop=state.messages.length?log.scrollHeight:0;
    }
    function relocalize(){
      if(disposed)return;
      pane.querySelectorAll('[data-assistant-copy]').forEach(node=>{const fallback=uiFallbacks[node.dataset.assistantCopy];if(fallback!==undefined)node.textContent=ui(node.dataset.assistantCopy);});
      for(const [marker,attribute] of [['assistantAria','aria-label'],['assistantPlaceholder','placeholder']]){
        pane.querySelectorAll('[data-'+marker.replace(/[A-Z]/g,value=>'-'+value.toLowerCase())+']').forEach(node=>{
          const fallback=uiFallbacks[node.dataset[marker]];if(fallback!==undefined)node.setAttribute(attribute,ui(node.dataset[marker]));
        });
      }
      render(JSON.stringify(state),true);
      renderDraft();
    }
    document.addEventListener('app-locale-changed',relocalize);
    const action=raw=>{
      let proposal;try{proposal=JSON.parse(raw);}catch(_){return;}
      if(document.querySelector('dialog[open]')){bridge.actionResult('blocked');return;}
      if(proposal?.source==='guide'){
        const outcome=root.EfantasAssistantGuide?.applyProposal?.(proposal)||'unavailable';
        bridge.actionResult(outcome);return;
      }
      const app=root.EfantasDesktop;
      if(!Object.hasOwn(pages,proposal.page)||!document.querySelector('#workspace-sidebar [data-route="'+proposal.page+'"]')){bridge.actionResult('unavailable');return;}
      const outcome=applyProposalDraft(proposal,app,root.EfantasPlatform);
      if(outcome==='blocked'||outcome==='unavailable'){bridge.actionResult(outcome);return;}
      root.location.hash=proposal.page;
      bridge.actionResult(outcome);
    };
    const send=()=>{const value=el('input').value,text=value.trim();if(!text||state.busy||!state.configured||!bridge)return;draft?.begin(value);try{bridge.send(text,JSON.stringify(summary()));}catch(_){draft?.rejected();}};
    el('send').addEventListener('click',send);
    pane.querySelectorAll('[name=assistant-purpose]').forEach(input=>input.addEventListener('change',()=>{if(input.checked)bridge?.selectPurpose(input.value);}));
    el('input').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing){e.preventDefault();send();}});   // an Enter that ends an IME composition is not a send
    el('connect').addEventListener('click',()=>bridge?.openSettings());el('disconnect').addEventListener('click',()=>bridge?.disconnectProvider());
    el('new').addEventListener('click',()=>{draft?.clear();el('input').value='';bridge?.newConversation();});el('cancel').addEventListener('click',()=>bridge?.cancel());
    if(bridge){bridge.stateChanged.connect(render);bridge.actionRequested.connect(action);bridge.refresh();}
    else {el('status').textContent=(ui("assistant.ui.desktop_only"));for(const id of ['connect','send','new'])el(id).disabled=true;}
    const timer=root.setInterval(()=>{if(!disposed)summary();},2000);summary();
    root.addEventListener('pagehide',()=>{if(draft&&draft.snapshot().text!==el('input').value)draft.update(el('input').value);disposed=true;document.removeEventListener('app-locale-changed',relocalize);root.clearInterval(timer);bridge?.cancel();bridge?.stateChanged.disconnect(render);bridge?.actionRequested.disconnect(action);},{once:true});
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={context,setupPanel,serverSetupPresentation,commonTaskSummary,applyProposalDraft,pages,initialVisibility,mcpPresentation};
  if(root.document)mount();
})(globalThis);
