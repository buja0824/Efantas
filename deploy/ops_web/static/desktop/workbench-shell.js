/* Presentation-only workbench. Native clients continue to own tasks and consent. */
(function(root){
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const layoutKey='workbench-dock-layout-v2';
  const bottomPanels=['activity','problems','output','debug','connections'];
  function initialSizes(width,height){width=Number.isFinite(width)&&width>0?width:1224;height=Number.isFinite(height)&&height>0?height:700;return {sidebar:Math.max(168,Math.min(600,Math.round(width*.17))),assistant:Math.max(260,Math.min(900,Math.round(width*.266))),activity:Math.max(height>=640?184:170,Math.min(190,Math.round(height*.24)))};}
  function responsiveModeFor(width,height){width=Number.isFinite(width)?width:1440;height=Number.isFinite(height)?height:960;return height<500?'unified':width<1000?'stacked':'wide';}
  function preferredSizes(value){const result={};if(!value||typeof value!=='object'||Array.isArray(value))return null;for(const key of ['sidebar','assistant','activity'])if(Number.isFinite(value[key])&&value[key]>=80&&value[key]<=900)result[key]=value[key];if(!Object.keys(result).length)return null;for(const key of ['gridWidth','gridHeight'])if(Number.isFinite(value[key])&&value[key]>=200&&value[key]<=20000)result[key]=value[key];return result;}
  // Stored pane sizes for a grid of this size. Dockview keeps each pane's share of the grid while the window resizes,
  // so sizes taken at another grid size are scaled the same way; sizes stored without their grid size stay in pixels.
  function scaledSizes(value,width,height){
    const stored=preferredSizes(value);if(!stored)return null;
    const scale=(size,from,to)=>Math.round(from&&Number.isFinite(to)&&to>0?size*to/from:size),result={};
    for(const key of ['sidebar','assistant'])if(stored[key])result[key]=scale(stored[key],stored.gridWidth,width);
    if(stored.activity)result.activity=scale(stored.activity,stored.gridHeight,height);
    return result;
  }
  function commandIndex(index,key,count){
    if(!Number.isInteger(count)||count<=0)return -1;
    const current=Number.isInteger(index)&&index>=0&&index<count?index:-1;
    if(key==='Home')return 0;
    if(key==='End')return count-1;
    if(key==='ArrowDown')return current<0?0:(current+1)%count;
    if(key==='ArrowUp')return current<0?count-1:(current+count-1)%count;
    return current;
  }
  // Command search results under their category headers. Each group sits where its first (best) match was and keeps
  // the recommended order inside, so the first row, which Enter opens without a selection, stays the best match.
  function groupCommands(rows){
    const groups=new Map();
    for(const row of Array.isArray(rows)?rows:[]){const id=row?.categoryId||'other';if(!groups.has(id))groups.set(id,[]);groups.get(id).push(row);}
    return [...groups.values()].flat();
  }
  const sections={
    workspace:['home','roadmap','features','photo-tasks','activity','analysis-results'],
    inputs:['connections'],
    models:['preparation','task-models','references','identity','models','chain'],
    runs:['activity','analysis-results','progress','search','monitor','results','configuration','tasks','operations','tools'],
    research:['task-documents','experiments','domains'],
    settings:['settings','connections']
  };
  const copy=(key,fallback,values={})=>root.EfantasLocale?.t('dock.'+key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const sectionNames={workspace:['workspace',sourceCopy("device_legacy.work","Work")],inputs:['inputs',sourceCopy("analysis.detail.input","Input")],models:['models',sourceCopy("analysis.plan.model","Model")],runs:['runs',sourceCopy("workflow.event.run","Run")],research:['research',sourceCopy("dock.research","Research")],settings:['settings',sourceCopy("native.inline.settings","Settings")]};
  const systemPanels=new Set(['navigation','assistant','activity','properties',...bottomPanels]);
  // Set when hiding the assistant also closed the inspector tab that only accompanied it.
  let inspectorCompanionClosed=false;
  // Set when the assistant column came back during a window resize; its width is settled once the resize stops.
  let assistantSettle=false,settleTimer=null;
  // Whether a stored wide layout keeps the inspector in the assistant's group. A layout without an inspector counts:
  // an inspector tab that came back with the assistant in a narrow window would otherwise get a column of its own.
  function inspectorWithAssistant(layout){
    const groups=[];const walk=node=>{if(node?.type==='leaf')groups.push(node.data?.views||[]);else if(Array.isArray(node?.data))node.data.forEach(walk);};
    walk(layout?.grid?.root);
    const inspector=groups.findIndex(views=>views.includes('properties'));
    return inspector<0||groups[inspector].includes('assistant');
  }
  function validLayout(value,allowedRoutes){
    if(!value||typeof value!=='object'||Array.isArray(value)||!value.grid||!value.panels||Array.isArray(value.panels))return false;
    const panels=Object.entries(value.panels);
    if(!panels.length||panels.length>48)return false;
    return panels.every(([id,p])=>p&&p.id===id&&!Object.hasOwn(p,'params')&&(
      systemPanels.has(id)&&p.contentComponent===id||
      id.startsWith('page:')&&p.contentComponent==='page'&&allowedRoutes.includes(id.slice(5))
    ));
  }
  function sectionFor(route,current='workspace'){
    if(Object.hasOwn(sections,current)&&sections[current].includes(route))return current;
    return Object.keys(sections).find(k=>sections[k].includes(route))||'workspace';
  }
  const doc=root.document;
  let api=null,ready=false,changing=false,disposed=false,syncing=false,route='home',mode='general',section='workspace',currentPage='home',pendingReveal=null,selectedNode=null;
  let preferences,stash,area,command,menus,settingsFocus=null,routePending=null,resizeObserver,hiddenObserver,saveTimer,statusTimer,layoutGeneration=0,originals=[],panels=new Map(),bootFailure='';
  let responsiveMode='wide',normalLayout=null,normalSizes=null,responsiveFrame=null,measureFrame=null,tabFrame=null,resetting=false,refitPending=false,sashDrag=null;
  let layoutPopup=null,layoutReturnFocus=null,layoutSelected='basic',layoutStorageError='',problemCount=0;
  const enabled=()=>!!doc&&['requested','ready'].includes(doc.body?.dataset.workbenchShell);
  const $=selector=>doc.querySelector(selector);
  const allowed=()=>[...(root.EfantasWorkspace?.routeIds||['home']), 'analysis-blocks'];
  const pageRoute=id=>id==='analysis-blocks'?'photo-tasks':id;
  const title=id=>id==='analysis-blocks'?copy('blocks',"Blocks"):root.EfantasWorkspace?.label(id)||id;
  const recordNode=id=>{const node=doc.getElementById(id);if(!node)throw new Error('Missing workbench anchor: '+id);originals.push({node,parent:node.parentNode,next:node.nextSibling});return node;};
  const nodes={};
  const icons={workspace:'M4 3h12l4 4v14H4ZM15 3v5h5M8 12h8M8 16h6',inputs:'M3 6h18v14H3ZM8 6l2-3h4l2 3M16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0',models:'m12 3 10 5-10 5L2 8Zm-9 9 9 5 9-5M3 17l9 5 9-5',runs:'m8 4 12 8-12 8ZM3 5v14',research:'M9 3h6M10 3v7L4 21h16l-6-11V3M8 15h8',settings:'M12 3v3M12 18v3M3 12h3M18 12h3M5 5l3 3M16 16l3 3M5 19l3-3M16 8l3-3M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0'};
  const icon=id=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+icons[id]+'"/></svg>';
  function announce(text){if($('#announcer'))$('#announcer').textContent=text;}
  function add(id,position,extra={}){
    return api.addPanel({id,component:id.startsWith('page:')?'page':id,title:panelTitle(id),...(position?{position}:{}),...extra});
  }
  function panelTitle(id){return id.startsWith('page:')?title(id.slice(5)):({navigation:copy('explorer',"Explorer"),assistant:copy('assistant',"LLM assistant"),activity:copy('activity',"Activity and logs"),properties:copy('properties',"Inspector"),problems:problemCount?copy('problem_count',"Problems ({count})",{count:problemCount}):copy('problems',"Problems"),output:copy('output',"Output"),debug:copy('debug',"Diagnostics"),connections:copy('connection_status',"Connection status")})[id];}
  function place(id,node){
    const panel=panels.get(id);
    if(panel&&node&&node.parentNode!==panel.element)panel.element.append(node);
    if(panel?.hint)panel.hint.hidden=true;
    if(id.startsWith('page:'))for(const [other,p]of panels)if(other.startsWith('page:')&&other!==id&&p.hint)p.hint.hidden=false;
  }
  function activatePage(id,{navigate=true}={}){
    if(!ready||!allowed().includes(id))return;
    const panelId='page:'+id;
    let panel=api.getPanel(panelId);
    if(!panel){const ref=api.panels.find(p=>p.id.startsWith('page:'));panel=add(panelId,ref?{referencePanel:ref,direction:'within'}:{direction:'right'});}
    currentPage=id;place(panelId,nodes.main);
    if(api.activePanel?.id!==panelId)panel.api.setActive();
    queueTabReveal();
    if(id==='analysis-blocks')pendingReveal='plan';
    const target=pageRoute(id);
    if(navigate&&root.location.hash!=='#'+target)root.location.hash=target;
    else reveal();
  }
  function reveal(){
    if(settingsFocus&&route==='settings'){
      const selector=settingsFocus;settingsFocus=null;
      root.requestAnimationFrame(()=>{if(route!=='settings')return;const target=nodes.main.querySelector(selector);if(target){root.EfantasAppSettings?.reveal?.(target);root.EfantasPaneNavigation?.reveal?.(target,{block:'center'});target.focus?.({preventScroll:true});}});
    }
    if(!pendingReveal||route!=='photo-tasks')return;
    const target=pendingReveal;pendingReveal=null;
    root.EfantasDesktop?.photoTasks?.revealSection(target);
  }
  // activate=false: a background sync must not take the visible tab away from the page in the stacked layouts.
  function system(id,show=true,activate=true){
    if(!ready||!systemPanels.has(id))return;
    let panel=api.getPanel(id);
    if(!show){
      if(panel){
        // In the wide layout an inspector tab the user is not looking at only accompanies the assistant:
        // close it too, so a hidden assistant gives the whole right column back to the work area. The assistant also
        // folds while a narrow window turns wide, before adapt() runs: follow the wide layout it is turning into.
        const turningWide=responsiveMode!=='wide'&&responsiveModeFor(root.innerWidth,root.innerHeight)==='wide'&&inspectorWithAssistant(normalLayout);
        const inspector=id==='assistant'&&(responsiveMode==='wide'||turningWide)?api.getPanel('properties'):null;
        const companion=!!inspector&&inspector.group===panel.group&&inspector.group.activePanel?.id!=='properties';
        // Dockview shares a removed column's width out evenly (and regroups the grid when a whole area goes), which can
        // grow the explorer to half the window or the right column over the work area. Keep the side columns other
        // than the one being closed as wide as they were, so the work area takes the freed width.
        const sides=responsiveMode==='wide'&&id!=='navigation'?['navigation','assistant','properties'].map(other=>api.getPanel(other)?.group).filter((group,index,list)=>group&&group!==panel.group&&list.indexOf(group)===index).map(group=>[group,group.api.width]):[];
        // Closing the activity tab of a lower area (a group without pages) closes the whole area, as the layout
        // menu's bottom switch does; opening the area brings its usual tabs back. In the one-group (unified) layout
        // the area's tabs sit among the pages, and adapt() would bring them back as a lower area when it widens.
        const followers=id==='activity'&&panel.group?(responsiveMode==='unified'?api.panels:panel.group.panels.some(other=>other.id.startsWith('page:'))?[]:panel.group.panels).filter(other=>other!==panel&&bottomPanels.includes(other.id)):[];
        if(id==='assistant')assistantSettle=false;
        api.removePanel(panel);
        if(companion){api.removePanel(inspector);inspectorCompanionClosed=true;}
        for(const other of followers)if(api.getPanel(other.id)===other)api.removePanel(other);
        for(const [group,width]of sides)if(width&&api.groups.includes(group)&&Math.abs(group.api.width-width)>1)group.api.setSize({width});
      }
      syncPanelActions();return;
    }
    if(id==='properties')inspectorCompanionClosed=false;
    if(!panel){
      const center=api.panels.find(p=>p.id.startsWith('page:'))||api.panels[0];
      // Showing the lower panel's node briefly takes room from the dock element before Dockview holds it, so heights
      // come from Dockview's own grid; read from the element they would open the lower panel at half the window's share.
      const dock=$('#workbench-dock'),gridHeight=api.height>0?api.height:dock.clientHeight;
      const sizes={...initialSizes(dock.clientWidth,gridHeight),...(scaledSizes(normalSizes,dock.clientWidth,gridHeight)||{})};
      // A window resize can show the assistant before Dockview has followed the new width; Dockview then stretches
      // every column in proportion. Size the new column for Dockview's current width so it keeps its share.
      const scale=responsiveMode==='wide'&&api.width>0&&dock.clientWidth>0?api.width/dock.clientWidth:1;
      if(responsiveMode!=='wide'&&(['navigation','assistant','properties'].includes(id)||responsiveMode==='unified')){
        // A background reveal adds the tab behind the page the user is reading. Opening the closed lower area here
        // brings back its usual tabs too, as in the wide layout below.
        const lonely=id==='activity'&&!api.panels.some(p=>bottomPanels.includes(p.id));
        panel=add(id,{referencePanel:center,direction:'within'},activate?{}:{inactive:true});
        if(lonely)for(const other of bottomPanels.slice(1))if(!api.getPanel(other))add(other,{referencePanel:'activity',direction:'within'},{inactive:true});
      }else if(bottomPanels.includes(id)){
        const sibling=api.panels.find(p=>bottomPanels.includes(p.id));
        // Below the work area, not the explorer; opening the closed area brings back its usual tabs.
        panel=add(id,sibling?{referencePanel:sibling,direction:'within'}:{referencePanel:center,direction:'below'},{initialHeight:sizes.activity,minimumHeight:148});
        if(!sibling&&id==='activity')for(const other of bottomPanels.slice(1))if(!api.getPanel(other))add(other,{referencePanel:'activity',direction:'within'},{inactive:true});
      }else if(id==='properties'){
        const right=api.getPanel('assistant');
        panel=add(id,right?{referencePanel:right,direction:'within'}:{referencePanel:center,direction:'right'},{initialWidth:330,minimumWidth:240});
      }else if(id==='assistant'&&api.getPanel('properties')){
        // The right column hosts both: an assistant reopened after the inspector joins its group instead of a fourth column.
        panel=add(id,{referencePanel:api.getPanel('properties'),direction:'within'});
      }else{
        panel=add(id,{referencePanel:center,direction:id==='navigation'?'left':'right'},id==='navigation'?{initialWidth:sizes.sidebar,minimumWidth:168}:{initialWidth:Math.round(sizes.assistant*scale),minimumWidth:250});
        // Added while the window is still resizing, the column keeps drifting with the rest of the resize (a dragged
        // window edge, or the 250 px minimum on the old grid): measure() settles its width once the resize stops.
        if(id==='assistant'&&scale!==1)assistantSettle=true;
      }
      if(id==='assistant'&&inspectorCompanionClosed&&responsiveMode==='wide'){
        if(!api.getPanel('properties')){add('properties',{referencePanel:'assistant',direction:'within'},{inactive:true});place('properties',nodes.properties);}
        inspectorCompanionClosed=false;
      }
    }
    place(id,nodes[id]);
    if((activate||responsiveMode==='wide')&&(id!=='navigation'||responsiveMode!=='wide')&&api.activePanel?.id!==id)panel.api.setActive();
    syncPanelActions();
  }
  function syncPanelActions(){
    if(!ready)return;
    const bottomToggle=$('#workflow-toggle');
    if(bottomToggle){bottomToggle.setAttribute('aria-expanded',String(!nodes.activity.hidden));bottomToggle.textContent=nodes.activity.hidden?root.EfantasLocale?.t('panel_layout.expand',{},"Show guidance and activity")??"Show guidance and activity":root.EfantasLocale?.t('panel_layout.collapse',{},"Hide guidance and activity")??"Hide guidance and activity";}
    $('#assistant-toggle')?.setAttribute('aria-expanded',String(!nodes.assistant.hidden));
    for(const button of doc.querySelectorAll('.ide-panel-actions [data-shell-toggle]'))button.setAttribute('aria-pressed',String(!!api.getPanel(button.dataset.shellToggle)));
    const properties=doc.querySelector('.ide-panel-actions [data-shell-command=properties]');
    properties?.setAttribute('aria-pressed',String(!!api.getPanel('properties')));
  }
  function syncVisibility(){
    if(!ready||changing)return;
    changing=true;
    try{system('assistant',!nodes.assistant.hidden,false);system('activity',!nodes.activity.hidden,false);}finally{changing=false;syncPanelActions();}
  }
  function filterNavigation(){
    const available=sections[section]||sections.workspace;
    const nav=nodes.navigation.querySelector('#navigation');
    nav.querySelectorAll('[data-route]').forEach(link=>{
      const visible=available.includes(link.dataset.route);
      link.hidden=!visible;
      const wrapper=link.closest('.role-nav-group');if(wrapper)wrapper.hidden=!visible;
    });
    nav.querySelectorAll('.workspace-nav-section').forEach(group=>{
      const has=[...group.querySelectorAll('[data-route]')].some(link=>!link.hidden);
      // Existing navigation owns the user's disclosure preference across refreshes.
      group.hidden=!has;
    });
    $('#workspace-more').hidden=true;
    area.querySelectorAll('[data-shell-section]').forEach(button=>{
      button.setAttribute('aria-pressed',String(button.dataset.shellSection===section));
      button.classList.toggle('selected',button.dataset.shellSection===section);
    });
  }
  function setSection(next){if(!Object.hasOwn(sections,next)||!ready)return;section=next;system('navigation');filterNavigation();}
  function translateChrome(){
    if(!ready)return;
    area.querySelectorAll('[data-shell-section]').forEach(button=>{const id=button.dataset.shellSection;const [key,fallback]=sectionNames[id];const text=copy(key,fallback);button.title=text;button.querySelector('span').textContent=text;});
    area.querySelector('.ide-activitybar').setAttribute('aria-label',copy('navigation',"Workspace navigation"));
    const collapse=area.querySelector('[data-shell-toggle=navigation]');collapse.title=copy('toggle_sidebar',"Toggle the explorer");collapse.lastElementChild.textContent=copy('toggle',"Toggle");
    $('#workbench-find').innerHTML=esc(copy('find',"Find a feature"))+' <kbd>Ctrl K</kbd>';
    const layoutButton=$('#workbench-layout');if(layoutButton){layoutButton.textContent=copy('layout',"Layout");layoutButton.title=copy('layout_title',"Workspace layout");}
    const panelbar=$('.ide-panel-actions');
    panelbar.querySelector('[data-shell-toggle=navigation]').textContent=copy('explorer',"Explorer");
    panelbar.querySelector('[data-shell-toggle=activity]').textContent=copy('activity',"Activity and logs");
    panelbar.querySelector('[data-shell-command=properties]').textContent=copy('properties',"Inspector");
    panelbar.querySelector('[data-shell-command=bottom]').textContent=copy('bottom_tabs',"Panel tabs");
    syncPanelActions();
    if(command){
      command.element.querySelector('strong').textContent=copy('find',"Find a feature");
      command.element.querySelector('[data-shell-command-close]').setAttribute('aria-label',copy('close',"Close"));
      command.element.querySelector('input').placeholder=copy('find_hint',"Find video, models, connections, LLM settings and other tools.");
      command.element.querySelector('input').setAttribute('aria-label',copy('find',"Find a feature"));
      command.refresh();
    }
  }
  function renderProperties(){
    if(!nodes.properties)return;
    const snap=root.EfantasDesktop?.photoTasks?.assistantSnapshot?.()?.state||{};
    const plan=snap.plan,items=Array.isArray(plan?.nodes)?plan.nodes:[];
    const node=items.find(n=>n.node_id===selectedNode);
    const rows=node?[
      [copy('block',"Block"),node.block],[copy('block_id',"Block ID"),node.node_id],
      [copy('model',"Model"),node.model?.card_id],[copy('model_revision',"Model revision"),node.model?.revision]
    ]:[[copy('current_view',"Current view"),title(route)],[copy('input',"Input"),snap.input?.kind||snap.input?.type],[copy('plan_revision',"Plan revision"),plan?.plan_revision],[copy('run_state',"Run state"),snap.run?.state]];
    nodes.properties.innerHTML='<div class="ide-property-heading"><span>'+esc(copy('observed',"Current task information"))+'</span><h2>'+esc(node?node.node_id:title(route))+'</h2></div><dl class="ide-property-list">'+rows.filter(([,v])=>v!==undefined&&v!==null).map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(typeof v==='object'?copy('structured',"Structured value"):v)+'</dd>').join('')+'</dl>'+
      (node&&['developer','researcher'].includes(mode)?'<details open><summary>'+esc(copy('parameters',"Parameters"))+'</summary><pre>'+esc(JSON.stringify(node.params||{},null,2))+'</pre></details>':'')+
      '<p class="ide-property-note">'+esc(copy('property_note',"Information comes from the current plan and run. Change settings in the plan review screen."))+'</p><button class="button secondary-button" data-shell-open="analysis-blocks">'+esc(copy('open_plan',"Review blocks and settings"))+'</button>';
  }
  function renderStatus(){
    if(!root.EfantasWorkbenchStatus)return;
    const app=root.EfantasDesktop;
    const data=root.EfantasWorkbenchStatus.collect({photo:app?.photoTasks?.assistantSnapshot?.()?.state,preparation:app?.firstSetup?.snapshot?.(),server:app?.provider?.snapshot?.(),connection:root.EfantasConnections?.snapshot?.(),llm:root.EfantasLLMSetup?.snapshot?.(),origin:root.EfantasHost?.origin});
    if(problemCount!==data.problems.length){problemCount=data.problems.length;api?.getPanel('problems')?.api.setTitle(panelTitle('problems'));}
    const empty=text=>'<p class="ide-status-empty">'+esc(text)+'</p>';
    const rows=pairs=>'<dl class="ide-property-list">'+pairs.map(([name,value])=>'<dt>'+esc(name)+'</dt><dd>'+esc(value===null||value===undefined||value===''?copy('not_observed',"Not observed"):value)+'</dd>').join('')+'</dl>';
    const note='<p class="ide-property-note">'+esc(copy('status_scope',"Only observations already received by the app are shown. Opening this tab does not start analysis or another connection."))+'</p>';
    const problemNames={analysis_error:copy('analysis_error',"Analysis request error"),run_error:copy('run_error',"Run error"),uncertain:copy('uncertain',"Command outcome needs review"),connection:copy('check_connection',"Check analysis server connection"),preparation:copy('check_preparation',"Model preparation required"),preparation_error:copy('preparation_error',"Model preparation error")};
    const html={
      problems:data.problems.length?'<ul class="ide-status-list">'+data.problems.map(p=>'<li class="ide-status-row"><span class="ide-status-badge" data-severity="'+p.severity+'">'+esc(p.severity==='error'?copy('error',"Error"):copy('warning',"Needs attention"))+'</span><div><strong>'+esc(problemNames[p.code])+'</strong>'+(p.detail?'<p>'+esc(p.detail)+'</p>':'')+'</div><button class="button secondary-button" data-shell-open="'+p.target+'">'+esc(copy('open_item',"Open item"))+'</button></li>').join('')+'</ul>':empty(data.observed?copy('no_problems',"No additional problems have been reported in the current observations."):copy('not_yet_observed',"No analysis status has been received yet. Connect to a server to check its status.")),
      output:data.events.length?'<ol class="ide-status-list">'+data.events.map(e=>'<li class="ide-status-row"><time>'+esc(e.at)+'</time><code>'+esc(e.node)+'</code><div><strong>'+esc(e.state)+'</strong>'+(e.detail?'<p>'+esc(e.detail)+'</p>':'')+'</div></li>').join('')+'</ol>':empty(copy('no_output',"No analysis output has been received yet. Check Activity and logs for the current step.")),
      debug:rows([[copy('current_view',"Current view"),title(route)],[copy('connection_state',"Analysis connection"),data.diagnostic.connection],[copy('current_phase',"Current phase"),data.diagnostic.phase],[copy('last_read',"Last analysis observation"),data.diagnostic.last_read_at],[copy('plan_revision',"Plan revision"),data.diagnostic.plan_revision],[copy('run_state',"Run state"),data.diagnostic.run_state],[copy('server_state',"Server stream state"),data.diagnostic.server_stream],[copy('preparation_state',"Preparation state"),data.diagnostic.preparation]])+note,
      connections:rows([[copy('server_address',"Analysis server address"),data.connections.endpoint?.origin],[copy('port',"Connection port"),data.connections.endpoint?.port],[copy('connection_state',"Analysis connection"),data.connections.summary.label],[copy('llm_observation',"Server LLM observation"),data.connections.llm_observed?data.connections.llm_status:null]])+'<div class="ide-status-actions"><button class="button secondary-button" data-shell-open="connections">'+esc(copy('open_connections',"Open Device connection"))+'</button><button class="button secondary-button" data-shell-open="settings">'+esc(copy('open_settings',"Open LLM and app settings"))+'</button></div>'+empty(copy('connections_scope',"Shows connections used by the app. This is not a scan of every open OS port."))
    };
    for(const [id,body]of Object.entries(html)){const pane=nodes[id];if(!pane)continue;pane.dataset.observation=data.observed?'observed':'unknown';if(pane._statusHTML!==body){const top=pane.scrollTop;pane.innerHTML=body;pane._statusHTML=body;pane.scrollTop=top;}}
  }
  function sync(nextRoute,nextMode){
    routePending=[nextRoute,nextMode];
    if(!ready||syncing)return;
    syncing=true;
    try{
      const previous=route;route=nextRoute;mode=nextMode||mode;
      if(pageRoute(currentPage)!==route)activatePage(route,{navigate:false});
      else place('page:'+currentPage,nodes.main);
      if(previous!==route)section=sectionFor(route,section);
      filterNavigation();
      translateChrome();
      for(const p of api.panels){const text=panelTitle(p.id);if(p.title!==text)p.api.setTitle(text);}
      renderProperties();
      renderStatus();
      nodes.main.querySelectorAll('.pt-node[data-key]').forEach(n=>{n.tabIndex=0;n.setAttribute('aria-label',copy('inspect_block',"Inspect block settings")+' : '+n.querySelector('h4')?.textContent);});
      reveal();
    }finally{syncing=false;}
  }
  function save(){
    clearTimeout(saveTimer);
    if(!ready||changing||disposed||resetting||responsiveMode!=='wide'||responsiveModeFor(root.innerWidth,root.innerHeight)!=='wide')return;
    normalLayout=api.toJSON();
    if(!normalSizes)normalSizes=captureSizes();
    saveTimer=root.setTimeout(()=>{
      if(disposed||changing||resetting||responsiveMode!=='wide'||responsiveModeFor(root.innerWidth,root.innerHeight)!=='wide')return;
      try{
        const layout=api.toJSON();
        // No request, credentials, server URL, model path or execution state belongs in layout.
        for(const p of Object.values(layout.panels)){delete p.params;}
        preferences.setStored(layoutKey,{version:2,layout,section,sizes:normalSizes,preset:layoutSelected});
      }catch(_){announce(copy('save_failed',"The layout is applied in this window but could not be saved for the next launch."));}
    },250);
  }
  // Fresh proportions for the dock as it is now. Tell the grid its real size first, or the pixel sizes are applied to the old grid and scaled later.
  function fitFresh(){
    const dock=$('#workbench-dock');api.layout(dock.clientWidth,dock.clientHeight);
    const fitted=initialSizes(dock.clientWidth,dock.clientHeight);
    api.getPanel('navigation')?.api.setSize({width:fitted.sidebar});
    api.getPanel('assistant')?.api.setSize({width:fitted.assistant});
    api.getPanel('activity')?.api.setSize({height:fitted.activity});normalLayout=api.toJSON();
  }
  function captureSizes(){
    // Only sizes taken in a wide window are shares of a grid the user sees. A preset laid out on a compact window's
    // grid holds the panes at their minimum sizes, so those sizes keep their pixel meaning.
    const value=responsiveModeFor(root.innerWidth,root.innerHeight)==='wide'?{gridWidth:api.width,gridHeight:api.height}:{};for(const [id,key]of [['navigation','sidebar'],['assistant','assistant'],['activity','activity']]){const group=api.getPanel(id)?.group;value[key]=id==='activity'?group?.api.height:group?.api.width;}
    return preferredSizes(value);
  }
  function reset(){
    if(!ready)return;
    layoutSelected='basic';closeLayoutMenu(false);
    resetting=true;refitPending=false;responsiveMode='wide';normalLayout=null;normalSizes=null;doc.body.dataset.workbenchLayout='wide';
    changing=true;const generation=++layoutGeneration;
    try{
      api.clear();panels.clear();inspectorCompanionClosed=false;assistantSettle=false;
      add('page:home');
      for(const id of ['photo-tasks','analysis-blocks','activity','analysis-results'])add('page:'+id,{referencePanel:'page:home',direction:'within'},{inactive:true});
      // As in system(): the lower panel's node can sit outside the dock for a moment, so its height comes from Dockview's grid.
      const sizes=initialSizes($('#workbench-dock').clientWidth,api.height>0?api.height:$('#workbench-dock').clientHeight);
      add('assistant',{referencePanel:'page:home',direction:'right'},{initialWidth:sizes.assistant,minimumWidth:250});
      add('properties',{referencePanel:'assistant',direction:'within'},{inactive:true});
      // Dock below the whole work area, then add a full-height navigation column.
      if(!nodes.activity.hidden){
        add('activity',{direction:'below'},{initialHeight:sizes.activity,minimumHeight:148});
        for(const id of bottomPanels.slice(1))add(id,{referencePanel:'activity',direction:'within'},{inactive:true});
      }
      add('navigation',{direction:'left'},{initialWidth:sizes.sidebar,minimumWidth:168});
      place('navigation',nodes.navigation);place('assistant',nodes.assistant);place('activity',nodes.activity);place('properties',nodes.properties);
      activatePage(currentPage,{navigate:false});
      system('assistant',!nodes.assistant.hidden,false);system('activity',!nodes.activity.hidden,false);
      // Measure after the first native viewport/grid layout, not the empty dock. At app start the view can
      // still be a few pixels wide; fitting then would keep the minimum-size ratios once the window grows.
      let waiting=null,deadline=null;
      const fit=(force=false)=>{
        if(generation!==layoutGeneration||disposed)return;
        const dock=$('#workbench-dock');
        if(!force&&(dock.clientWidth<600||dock.clientHeight<300)){
          if(!waiting&&typeof root.ResizeObserver==='function'){waiting=new root.ResizeObserver(()=>{if(dock.clientWidth>=600&&dock.clientHeight>=300)fit();});waiting.observe(dock);deadline=root.setTimeout(()=>fit(true),3000);}
          else if(!waiting)fit(true);
          return;
        }
        waiting?.disconnect();waiting=null;root.clearTimeout(deadline);
        fitFresh();normalSizes=null;resetting=false;
        // Fitted in a compact viewport (a window still growing), the minimum widths would only be stretched by the next wide size.
        refitPending=responsiveModeFor(root.innerWidth,root.innerHeight)!=='wide';save();measure();
      };
      root.requestAnimationFrame(()=>root.requestAnimationFrame(()=>fit()));
    }finally{changing=false;}
    filterNavigation();renderProperties();renderStatus();
  }
  const layoutIds=()=>[...allowed().map(id=>'page:'+id),...systemPanels];
  const safeLayout=value=>root.EfantasWorkbenchLayouts?.sanitizeLayout(value,layoutIds());
  function namedLayouts(){return root.EfantasWorkbenchLayouts?.read(preferences?.get(root.EfantasWorkbenchLayouts.key,null),layoutIds())||[];}
  function commitPresentation(){
    const layout=safeLayout(api.toJSON());if(!layout)throw Error('Invalid presentation layout');
    normalLayout=layout;normalSizes=normalSizes||captureSizes();
    preferences.setStored(layoutKey,{version:2,layout,section,sizes:normalSizes,preset:layoutSelected});
  }
  function expandForLayout(){
    if(responsiveMode==='wide')return;
    const live=api.panels.map(panel=>panel.id);
    if(normalLayout){
      api.fromJSON(normalLayout,{reuseExistingPanels:true});
      for(const panel of [...api.panels])if(!live.includes(panel.id))api.removePanel(panel);
    }
    responsiveMode='wide';doc.body.dataset.workbenchLayout='wide';
    for(const id of live)if(!api.getPanel(id)){
      if(id.startsWith('page:'))add(id,{referencePanel:api.panels.find(p=>p.id.startsWith('page:'))?.id,direction:'within'});
      else system(id);
    }
    const dock=$('#workbench-dock');api.layout(dock.clientWidth,dock.clientHeight);
  }
  function finishLayout(focused){
    for(const [id,node]of Object.entries(nodes))place(id==='main'?'page:'+currentPage:id,node);
    activatePage(currentPage,{navigate:false});
    commitPresentation();
    changing=false;resetting=false;
    adapt();measure();
    if(focused?.isConnected)focused.focus?.({preventScroll:true});
    refreshLayoutPopup();
  }
  function applyPreset(preset){
    if(!ready||!['basic','analysis','development','research'].includes(preset)||!root.EfantasWorkbenchLayouts)return false;
    if(preset==='basic'){
      const pages=api.panels.filter(panel=>panel.id.startsWith('page:')).map(panel=>panel.id);
      reset();changing=true;
      try{
        for(const id of pages)if(!api.getPanel(id))add(id,{referencePanel:'page:home',direction:'within'},{inactive:true});
        show('assistant',true);
      }finally{changing=false;}
      announce(copy('layout_applied',"Layout applied."));return true;
    }
    clearTimeout(saveTimer);changing=true;resetting=false;layoutGeneration++;const focused=doc.activeElement;
    try{
      expandForLayout();
      const pages=[...new Set([currentPage,...api.panels.filter(panel=>panel.id.startsWith('page:')).map(panel=>panel.id.slice(5)),...(preset==='development'?['task-models','analysis-blocks','chain']:preset==='research'?['experiments','analysis-results','task-documents']:['home','photo-tasks','activity','analysis-results'])])].filter(id=>allowed().includes(id));
      api.clear();panels.clear();inspectorCompanionClosed=false;assistantSettle=false;responsiveMode='wide';doc.body.dataset.workbenchLayout='wide';
      add('page:'+pages[0]);for(const id of pages.slice(1))add('page:'+id,{referencePanel:'page:'+pages[0],direction:'within'},{inactive:true});
      const center='page:'+pages[0],size=initialSizes($('#workbench-dock').clientWidth,$('#workbench-dock').clientHeight);
      if(preset==='development'||preset==='research'){
        add('properties',{referencePanel:center,direction:'right'},{initialWidth:320,minimumWidth:240});
        add('assistant',{referencePanel:'properties',direction:preset==='research'?'below':'within'},{initialHeight:240,minimumHeight:100,inactive:preset==='development'});
      }else add('assistant',{referencePanel:center,direction:'right'},{initialWidth:size.assistant,minimumWidth:250});
      add('activity',{direction:'below'},{initialHeight:preset==='analysis'?170:preset==='research'?220:180,minimumHeight:148});
      for(const id of bottomPanels.slice(1))add(id,{referencePanel:'activity',direction:'within'},{inactive:true});
      if(preset!=='analysis')add('navigation',{direction:'left'},{initialWidth:size.sidebar,minimumWidth:168});
      show('assistant',true);show('activity',true);
      const dock=$('#workbench-dock');api.layout(dock.clientWidth,dock.clientHeight);
      normalSizes=captureSizes();layoutSelected=preset;finishLayout(focused);announce(copy('layout_applied',"Layout applied."));return true;
    }catch(_){changing=false;resetting=false;adapt();measure();announce(copy('layout_save_failed',"Could not save the layout."));return false;}
  }
  function loadNamedLayout(id){
    const item=namedLayouts().find(row=>row.id===id);if(!ready||!item)return false;
    clearTimeout(saveTimer);changing=true;resetting=false;layoutGeneration++;const focused=doc.activeElement;
    try{
      responsiveMode='wide';doc.body.dataset.workbenchLayout='wide';inspectorCompanionClosed=false;assistantSettle=false;
      api.fromJSON(item.layout,{reuseExistingPanels:true});
      const dock=$('#workbench-dock');api.layout(dock.clientWidth,dock.clientHeight);
      show('assistant',!!item.layout.panels.assistant);show('activity',!!item.layout.panels.activity);
      const target=scaledSizes(item.sizes,dock.clientWidth,dock.clientHeight)||{};
      for(const [panel,key,dimension]of [['navigation','sidebar','width'],['assistant','assistant','width'],['activity','activity','height']])if(target[key])api.getPanel(panel)?.group.api.setSize({[dimension]:target[key]});
      normalSizes=item.sizes;layoutSelected=item.id;finishLayout(focused);announce(copy('layout_applied',"Layout applied."));return true;
    }catch(_){changing=false;resetting=false;adapt();measure();announce(copy('layout_invalid',"Check the layout name and layout."));return false;}
  }
  function storeNamedLayout(label){
    const library=root.EfantasWorkbenchLayouts,name=library?.name(label);layoutStorageError='';if(!ready||!name){layoutStorageError=copy('layout_invalid',"Check the layout name and layout.");return false;}
    const rows=namedLayouts(),prior=rows.find(row=>row.name===name);
    if(!prior&&rows.length>=library.limit){layoutStorageError=copy('layout_limit',"You can save up to 10 layouts. Delete a saved layout before adding another.");return false;}
    const focused=doc.activeElement;clearTimeout(saveTimer);changing=true;resetting=false;layoutGeneration++;
    try{
      expandForLayout();
      const id=prior?.id||'saved-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,8);
      layoutSelected=id;commitPresentation();
      const next={id,name,layout:normalLayout,sizes:normalSizes};
      preferences.setStored(library.key,{version:1,items:[next,...rows.filter(row=>row.id!==id)].slice(0,library.limit)});
      changing=false;adapt();refreshLayoutPopup(id);if(focused?.isConnected)focused.focus?.({preventScroll:true});return true;
    }catch(_){changing=false;adapt();layoutStorageError=copy('layout_save_failed',"Could not save the layout.");return false;}
  }
  function removeNamedLayout(id){
    const library=root.EfantasWorkbenchLayouts,rows=namedLayouts();if(!library||!rows.some(row=>row.id===id))return false;
    try{preferences.setStored(library.key,{version:1,items:rows.filter(row=>row.id!==id)});if(layoutSelected===id)layoutSelected='';refreshLayoutPopup();return true;}catch(_){return false;}
  }
  function closeLayoutMenu(restore=true){
    layoutPopup?.remove();layoutPopup=null;$('#workbench-layout')?.setAttribute('aria-expanded','false');
    if(restore&&layoutReturnFocus?.isConnected)layoutReturnFocus.focus?.({preventScroll:true});layoutReturnFocus=null;
  }
  function refreshLayoutPopup(selected){
    if(!layoutPopup)return;
    const select=layoutPopup.querySelector('#workbench-saved-layout'),previous=selected||select.value||layoutSelected,rows=namedLayouts();
    select.innerHTML='<option value="">'+esc(copy('layout_saved',"Saved layouts"))+'</option>'+rows.map(row=>'<option value="'+esc(row.id)+'">'+esc(row.name)+'</option>').join('');select.value=rows.some(row=>row.id===previous)?previous:'';
    for(const action of ['load','delete'])layoutPopup.querySelector('[data-layout-action='+action+']').disabled=!select.value;
    layoutPopup.querySelector('.ide-layout-empty').hidden=!!rows.length;
    for(const button of layoutPopup.querySelectorAll('[data-layout-preset]'))button.setAttribute('aria-pressed',String(button.dataset.layoutPreset===layoutSelected));
    for(const field of layoutPopup.querySelectorAll('[data-layout-toggle]'))field.checked=field.dataset.layoutToggle==='bottom'?bottomPanels.some(id=>!!api.getPanel(id)):!!api.getPanel(field.dataset.layoutToggle);
  }
  function openLayoutMenu(){
    if(!ready||disposed||doc.querySelector('dialog[open]'))return false;
    if(layoutPopup){closeLayoutMenu();return false;}
    menus?.close();layoutReturnFocus=doc.activeElement;layoutPopup=doc.createElement('section');layoutPopup.className='ide-layout-popup';layoutPopup.setAttribute('role','dialog');layoutPopup.setAttribute('aria-labelledby','workbench-layout-title');
    layoutPopup.innerHTML='<div class="ide-layout-heading"><strong id="workbench-layout-title">'+esc(copy('layout_title',"Workspace layout"))+'</strong><button type="button" class="icon-button" data-layout-action="close" aria-label="'+esc(copy('close',"Close"))+'">×</button></div><div class="ide-layout-presets">'+[['basic',sourceCopy("dock.layout_basic","Default")],['analysis',sourceCopy("dock.layout_analysis","Analysis focus")],['development',sourceCopy("dock.layout_development","Models and development")],['research',sourceCopy("dock.layout_research","Research review")]].map(([id,label])=>'<button type="button" class="button secondary-button" data-layout-preset="'+id+'">'+esc(copy('layout_'+id,label))+'</button>').join('')+'</div><fieldset class="ide-layout-toggles"><legend>'+esc(copy('layout_panels',"Visible panels"))+'</legend>'+[['navigation',panelTitle('navigation')],['assistant',panelTitle('assistant')],['bottom',copy('layout_bottom',"Bottom records")],['properties',panelTitle('properties')]].map(([id,label])=>'<label><input type="checkbox" data-layout-toggle="'+id+'">'+esc(label)+'</label>').join('')+'</fieldset><form class="ide-layout-save"><label for="workbench-layout-name">'+esc(copy('layout_name',"Layout name"))+'</label><input id="workbench-layout-name" maxlength="48" autocomplete="off"><button type="submit" class="button secondary-button">'+esc(copy('layout_save',"Save current layout"))+'</button><p>'+esc(copy('layout_hint',"Only the panel layout is saved. Saving with an existing name replaces it."))+'</p></form><div class="ide-layout-saved"><label for="workbench-saved-layout">'+esc(copy('layout_saved',"Saved layouts"))+'</label><select id="workbench-saved-layout"></select><div><button type="button" class="button secondary-button" data-layout-action="load">'+esc(copy('layout_load',"Load"))+'</button><button type="button" class="button secondary-button" data-layout-action="delete">'+esc(copy('layout_delete',"Delete"))+'</button></div><p class="ide-layout-empty">'+esc(copy('layout_empty',"No saved layouts."))+'</p></div><button type="button" class="button secondary-button" data-layout-action="reset">'+esc(copy('reset',"Reset layout"))+'</button><p class="ide-layout-status" role="status"></p>';
    doc.body.append(layoutPopup);$('#workbench-layout')?.setAttribute('aria-expanded','true');refreshLayoutPopup();
    const rect=$('#workbench-layout')?.getBoundingClientRect(),box=layoutPopup.getBoundingClientRect(),position=root.EfantasWorkbenchMenus?.popupPosition({x:rect?rect.right-box.width:root.innerWidth-box.width-8,y:rect?rect.bottom+5:8,width:box.width,height:box.height,viewportWidth:root.innerWidth,viewportHeight:root.innerHeight});
    if(position){layoutPopup.style.left=position.left+'px';layoutPopup.style.top=position.top+'px';layoutPopup.style.maxHeight=position.maxHeight+'px';}
    const status=message=>{if(layoutPopup)layoutPopup.querySelector('.ide-layout-status').textContent=message;};
    layoutPopup.addEventListener('submit',event=>{event.preventDefault();const ok=storeNamedLayout(layoutPopup.querySelector('#workbench-layout-name').value);status(ok?copy('layout_stored',"Layout saved."):layoutStorageError);});
    layoutPopup.addEventListener('change',event=>{
      if(event.target.id==='workbench-saved-layout'){refreshLayoutPopup();return;}
      const id=event.target.dataset.layoutToggle;if(!id)return;
      changing=true;try{if(id==='bottom'){if(event.target.checked)show('activity');else for(const panel of bottomPanels)show(panel,false);}else show(id,event.target.checked);}finally{changing=false;}
      layoutSelected='';save();refreshLayoutPopup();event.target.focus({preventScroll:true});
    });
    layoutPopup.addEventListener('click',event=>{
      const preset=event.target.closest('[data-layout-preset]');if(preset){if(applyPreset(preset.dataset.layoutPreset))closeLayoutMenu();return;}
      const action=event.target.closest('[data-layout-action]')?.dataset.layoutAction;
      if(action==='close'){closeLayoutMenu();return;}if(action==='reset'){closeLayoutMenu(false);reset();return;}
      const id=layoutPopup.querySelector('#workbench-saved-layout').value;
      if(action==='load'){if(loadNamedLayout(id))closeLayoutMenu();}
      if(action==='delete')status(removeNamedLayout(id)?copy('layout_removed',"Layout deleted."):copy('layout_save_failed',"Could not save the layout."));
    });
    layoutPopup.addEventListener('keydown',event=>{
      if(event.isComposing||event.ctrlKey||event.metaKey||event.altKey)return;
      if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closeLayoutMenu();return;}
      if(event.target.matches('button')&&['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
        const buttons=[...layoutPopup.querySelectorAll('button:not(:disabled)')];event.preventDefault();const next=buttons[commandIndex(buttons.indexOf(event.target),event.key,buttons.length)];next?.focus({preventScroll:true});root.EfantasPaneNavigation?.reveal(next,{block:'nearest'});
      }
    });
    layoutPopup.querySelector('[data-layout-preset]')?.focus({preventScroll:true});return true;
  }
  const menuText=(key,fallback)=>root.EfantasLocale?.t('menu.'+key,{},fallback)??fallback;
  const menuItem=(command,key,label,extra={})=>({command,labelKey:'menu.'+key,label,...extra});
  const separator=()=>({type:'separator'});
  function menuDefinitions(){
    const routeItem=(id,key,label)=>menuItem('route:'+id,key,label);
    const panelItem=(id,key,label)=>menuItem('toggle:'+id,key,label,{type:'checkbox',checked:!!api.getPanel(id)});
    const featureItem=id=>({command:'feature:'+id,labelKey:'features.section.'+id+'.title',label:root.EfantasFeatureHub?.resolve(id)?.title||id});
    const group=(id,label,items)=>({id,labelKey:'menu.'+id,label,items});
    const stop=$('[data-lifecycle=stop]');
    return [
      group('work',sourceCopy("device_legacy.work","Work"),[routeItem('home','home',sourceCopy("route.home.title","Home")),routeItem('roadmap','roadmap',sourceCopy("route.roadmap.title","Start roadmap")),routeItem('photo-tasks','analysis_open',sourceCopy("menu.analysis_open","New analysis")),routeItem('activity','activity',sourceCopy("route.activity.title","Activity")),routeItem('analysis-results','results',sourceCopy("route.analysis-results.title","Analysis results")),separator(),menuItem('language','language',sourceCopy("menu.language","Language settings…")),routeItem('settings','settings',sourceCopy("shell.settings","LLM & app settings")),separator(),menuItem('exit','exit',sourceCopy("lifecycle.exit","Exit app…"),{enabled:!!$('[data-lifecycle=exit]')})]),
      group('view',sourceCopy("menu.view","View"),[{command:'layout-menu',labelKey:'dock.layout_title',label:copy('layout_title',"Workspace layout")},separator(),panelItem('navigation','explorer',sourceCopy("dock.explorer","Explorer")),panelItem('assistant','assistant',sourceCopy("shell.assistant","LLM assistant")),panelItem('properties','properties',sourceCopy("dock.properties","Inspector")),separator(),...bottomPanels.map(id=>panelItem(id,id==='activity'?'records':id,panelTitle(id))),separator(),menuItem('theme','theme',sourceCopy("menu.theme","Toggle light/dark mode")),menuItem('reset-layout','reset_layout',sourceCopy("dock.reset","Reset layout"))]),
      group('analysis',sourceCopy("menu.analysis","Analysis"),[menuItem('stage:input','stage_input',sourceCopy("menu.stage_input","Choose input")),menuItem('stage:request','stage_request',sourceCopy("menu.stage_request","Write request")),menuItem('stage:interpretation','stage_interpretation',sourceCopy("menu.stage_interpretation","Review request")),menuItem('stage:plan','stage_plan',sourceCopy("menu.stage_plan","Review blocks and plan")),menuItem('stage:run','stage_run',sourceCopy("menu.stage_run","Go to start analysis")),separator(),routeItem('activity','activity',sourceCopy("route.activity.title","Activity")),menuItem('stop','stop',sourceCopy("menu.stop","Stop current analysis or search…"),{enabled:!!stop&&!stop.hidden&&!stop.disabled})]),
      group('models',sourceCopy("analysis.plan.model","Model"),[routeItem('preparation','preparation',sourceCopy("route.preparation.title","Preparation")),routeItem('task-models','task_models',sourceCopy("route.task-models.title","Analysis models")),routeItem('models','device_models',sourceCopy("route.models.title","Device models")),routeItem('chain','chain',sourceCopy("route.chain.title","Execution chain")),separator(),routeItem('references','references',sourceCopy("route.references.title","References")),routeItem('identity','identity',sourceCopy("route.identity.title","Person comparison")),featureItem('face-blur-settings')]),
      group('connections',sourceCopy("workflow.log.connection","Connection"),[routeItem('connections','device_connection',sourceCopy("route.connections.title","Device connection")),menuItem('llm-settings','llm_settings',sourceCopy("assistant.ui.step_llm","Configure LLM connection")),featureItem('local-llm-install'),featureItem('sllm-policy'),panelItem('connections','connection_status',sourceCopy("menu.connection_status","Connection status")),menuItem('server-info','server_info',sourceCopy("menu.server_info","Server information…"),{enabled:root.EfantasHost?.mode==='api'&&typeof root.EfantasPlatform.settingsApi?.openServerInfo==='function'})]),
      group('tools',sourceCopy("menu.tools","Tools"),[menuItem('find','find',sourceCopy("menu.find","Find a feature…"),{shortcut:'Ctrl K'}),routeItem('features','features',sourceCopy("route.features.title","Feature library")),separator(),routeItem('task-documents','documents',sourceCopy("route.task-documents.title","Task documents")),routeItem('experiments','experiments',sourceCopy("route.experiments.title","Experiment notes")),routeItem('domains','domains',sourceCopy("route.domains.title","Domains")),routeItem('operations','operations',sourceCopy("route.operations.title","Operations"))]),
      group('help',sourceCopy("menu.help","Help"),[menuItem('guide','guide',sourceCopy("shell.llm_guide","Step guide")),menuItem('help-settings','term_help',sourceCopy("menu.term_help","Term help settings")),menuItem('language','language',sourceCopy("menu.language","Language settings…")),menuItem('about','about',sourceCopy("menu.about","App and installation info"))])
    ];
  }
  function executeCommand(id,context={}){
    if(!ready||disposed||typeof id!=='string')return false;
    if(id==='layout-menu')return openLayoutMenu();
    if(id==='server-info'){
      if(root.EfantasHost?.mode!=='api'||typeof root.EfantasPlatform.settingsApi?.openServerInfo!=='function')return false;
      root.EfantasPlatform.settingsApi.openServerInfo();return true;
    }
    if(id.startsWith('feature:')){const feature=id.slice(8);return !!root.EfantasFeatureHub?.open?.(feature);}
    if(id.startsWith('route:')){const target=id.slice(6);if(!allowed().includes(target))return false;activatePage(target);return true;}
    if(id.startsWith('show:')){const target=id.slice(5);if(!systemPanels.has(target))return false;show(target);return true;}
    if(id.startsWith('toggle:')){const target=id.slice(7);if(!systemPanels.has(target))return false;show(target,!api.getPanel(target));return true;}
    if(id.startsWith('stage:')){const target=id.slice(6);if(!['input','request','interpretation','plan','run'].includes(target))return false;pendingReveal=target;activatePage('photo-tasks');return true;}
    if(['language','llm-settings','help-settings','about'].includes(id)){
      const feature={language:'language','llm-settings':'llm-setup','help-settings':'term-help',about:'installation'}[id];
      if(root.EfantasFeatureHub?.open)return root.EfantasFeatureHub.open(feature);
      settingsFocus={language:'#app-language','llm-settings':'[data-key="llm-setup-card"]','help-settings':'#term-help-enabled',about:'[data-key="app-installation"]'}[id];activatePage('settings');return true;
    }
    if(id==='find'){closeLayoutMenu(false);menus?.close();command.show();return true;}
    if(id==='theme'){root.EfantasWorkbenchTheme?.toggle();return true;}
    if(id==='reset-layout'){reset();announce(copy('reset_done',"The default layout has been restored. Your work, conversation and execution state are kept."));return true;}
    if(id==='guide'){const guide=root.EfantasAssistantGuide;if(!guide?.enable)return false;guide.enable(!guide.enabled());return true;}
    if(id==='exit'||id==='stop'){const button=$('[data-lifecycle="'+id+'"]');if(!button||button.hidden||button.disabled)return false;button.click();return true;}
    if(id==='inspect-block'){
      const key=context?.data?.nodeKey;if(typeof key!=='string'||![...nodes.main.querySelectorAll('.pt-node[data-key]')].some(node=>node.dataset.key===key))return false;
      selectedNode=key.slice('photo-node-'.length);renderProperties();show('properties');return true;
    }
    if(['tab-close','tab-close-others','tab-close-right'].includes(id)){
      const target=api.getPanel(context?.data?.panelId);if(!target)return false;
      const group=[...target.group.panels];
      const selected=id==='tab-close'?[target]:id==='tab-close-others'?group.filter(p=>p!==target):group.slice(group.indexOf(target)+1);
      // Closing a view never stops its task or discards the shared draft.
      for(const panel of selected)if(api.getPanel(panel.id))api.removePanel(panel);
      if(id!=='tab-close'&&api.getPanel(target.id))target.api.setActive();return true;
    }
    return false;
  }
  function menuContext({type,target}){
    const block=target.closest?.('#main .pt-node[data-key]');
    if(type==='block'&&block)return {type,data:{nodeKey:block.dataset.key},items:[menuItem('inspect-block','inspect_block',sourceCopy("menu.inspect_block","Inspect block")),menuItem('show:properties','properties',sourceCopy("dock.properties","Inspector")),menuItem('route:task-models','task_models',sourceCopy("route.task-models.title","Analysis models"))]};
    const tab=target.closest?.('.dv-tab[data-tab-panel-id]'),panel=tab&&api.getPanel(tab.dataset.tabPanelId);
    if(panel){
      const peers=panel.group.panels,index=peers.indexOf(panel);
      return {type:'tab',label:panelTitle(panel.id),data:{panelId:panel.id},items:[menuItem('tab-close','tab_close',sourceCopy("menu.tab_close","Close tab")),menuItem('tab-close-others','tab_close_others',sourceCopy("menu.tab_close_others","Close other tabs in this group"),{enabled:peers.length>1}),menuItem('tab-close-right','tab_close_right',sourceCopy("menu.tab_close_right","Close tabs to the right"),{enabled:index>=0&&index<peers.length-1}),separator(),menuItem('show:navigation','explorer',sourceCopy("dock.explorer","Explorer")),menuItem('show:assistant','assistant',sourceCopy("shell.assistant","LLM assistant")),menuItem('find','find',sourceCopy("menu.find","Find a feature…"))]};
    }
    if(!['header','background'].includes(type))return null;
    return {type,items:[menuItem('find','find',sourceCopy("menu.find","Find a feature…")),menuItem('show:navigation','explorer',sourceCopy("dock.explorer","Explorer")),menuItem('show:assistant','assistant',sourceCopy("shell.assistant","LLM assistant")),menuItem('show:properties','properties',sourceCopy("dock.properties","Inspector")),menuItem('show:activity','records',sourceCopy("dock.activity","Activity and logs")),separator(),menuItem('theme','theme',sourceCopy("menu.theme","Toggle light/dark mode")),menuItem('language','language',sourceCopy("menu.language","Language settings…")),menuItem('reset-layout','reset_layout',sourceCopy("dock.reset","Reset layout"))]};
  }
  function commandDialog(){
    const dialog=doc.createElement('dialog');dialog.id='workbench-command';dialog.className='ide-command-dialog';
    dialog.innerHTML='<div class="ide-command-heading"><strong>'+esc(copy('find',"Find a feature"))+'</strong><button class="icon-button" data-shell-command-close aria-label="'+esc(copy('close',"Close"))+'">×</button></div><input type="search" role="combobox" aria-autocomplete="list" aria-haspopup="listbox" aria-controls="workbench-command-results" aria-expanded="false" autocomplete="off" maxlength="160" aria-label="'+esc(copy('find',"Find a feature"))+'" placeholder="'+esc(copy('find_hint',"Find video, models, connections, LLM settings and other tools."))+'"><div class="ide-command-items" id="workbench-command-results" role="listbox" aria-label="'+esc(copy('command_results',"Matching features"))+'"></div>';
    const input=dialog.querySelector('input'),list=dialog.querySelector('.ide-command-items');
    let bottomOnly=false,lastHTML=null,active=-1,activeId=null;
    const rows=()=>[...list.querySelectorAll('button')];
    const groupTitle=(id,fallback=id)=>id==='start'?copy('command_group_start',"Start and guides"):id==='panels'?copy('bottom_tabs',"Panel tabs"):root.EfantasFeatureHub?.categoryLabel?.(id)||fallback;
    function select(index,scroll=false){
      const choices=rows();active=index>=0&&index<choices.length?index:-1;
      choices.forEach((row,i)=>row.setAttribute('aria-selected',String(i===active)));
      const selected=choices[active];activeId=selected?.dataset.commandId||null;
      if(selected){input.setAttribute('aria-activedescendant',selected.id);if(scroll)root.EfantasPaneNavigation?.reveal?.(selected,{block:'nearest'});}
      else input.removeAttribute('aria-activedescendant');
    }
    function closed(){input.setAttribute('aria-expanded','false');select(-1);}
    function close(){dialog.close();closed();}
    function populate(){
      list.setAttribute('aria-label',copy('command_results',"Matching features"));
      const terms=(key,fallback)=>root.EfantasLocale?.searchTerms?.(key,fallback)||[fallback];
      const shared=bottomOnly?[]:(root.EfantasFeatureHub?.searchCommands?.(input.value,mode)||[]).map(item=>({...item,value:item.id.startsWith('feature:')?item.featureId:item.route,attribute:item.featureId==='language'?'data-command-action':item.id.startsWith('feature:')?'data-shell-feature':'data-shell-open'}));
      const known=new Set(shared.map(item=>item.id));
      const english=id=>root.EfantasLocale?.tFor?.('en','route.'+id+'.title',{},id)||id;
      // Pages outside the feature catalog: the block editor belongs with analysis, the rest are start pages and guides.
      const fallback=bottomOnly?[]:[...(root.EfantasWorkspace.routeIds||[]),'analysis-blocks'].filter(id=>!known.has('route:'+id)).map(id=>{const categoryId=id==='analysis-blocks'?'analysis':'start';return {id:'route:'+id,value:id,label:title(id),attribute:'data-shell-open',categoryId,category:groupTitle(categoryId,english(id)),terms:[...terms(id==='analysis-blocks'?'dock.blocks':'route.'+id+'.title',title(id)),english(id),...terms('route.'+id+'.description',''),...(root.EfantasWorkbench?.catalog?.().find(row=>row.route===id)?.keywords||[])]};});
      const choices=shared.concat(fallback,bottomPanels.map(id=>({id:'panel:'+id,value:id,label:panelTitle(id),attribute:'data-shell-panel',categoryId:'panels',category:groupTitle('panels'),terms:terms('dock.'+id,panelTitle(id))})));
      if(!bottomOnly&&!root.EfantasFeatureHub?.searchCommands)choices.push({id:'language',value:'language',label:menuText('language',sourceCopy("menu.language","Language settings…")),attribute:'data-command-action',categoryId:'connections',category:groupTitle('connections','Language'),terms:[...terms('menu.language',sourceCopy("p2.shell.workbench_shell.dfa8a189df","Language settings")),...(root.EfantasLocale?.searchTerms?.("p2.shell.workbench_shell.b0f5f8d7f6","Korean English language")||["Korean English language"])]});
      const normalize=v=>String(v).normalize('NFKC').toLocaleLowerCase().trim();const query=normalize(input.value.slice(0,160)).split(/\s+/).filter(Boolean);
      const matched=choices.filter(item=>{const content=normalize([item.label,item.id,item.route||'',item.category,...(item.terms||[])].join(' '));return query.every(term=>content.includes(term)||content.replace(/\s+/g,'').includes(term));});
      // Matches are grouped under category headers. Headers are plain text, never options, so the arrow keys,
      // Home/End and Enter still move only between the buttons; the best match stays the first row (groupCommands).
      const ordered=groupCommands(matched);
      let group,index=0;
      const html=ordered.map(item=>{const id=item.categoryId||'other',head=id===group?'':'<div class="ide-command-group" aria-hidden="true">'+esc(item.category)+'</div>';group=id;
        return head+'<button type="button" role="option" tabindex="-1" aria-selected="false" id="workbench-command-option-'+(index++)+'"'+(String(item.id).startsWith('feature:')?' class="ide-command-sub"':'')+' data-command-id="'+esc(item.id)+'" '+item.attribute+'="'+esc(item.value)+'">'+esc(item.label)+'<small class="sr-only">'+esc(item.category)+'</small></button>';}).join('')||'<p>'+esc(copy('no_match',"No matching features."))+'</p>';
      if(lastHTML!==html){list.innerHTML=html;lastHTML=html;select(rows().findIndex(row=>row.dataset.commandId===activeId));}
    }
    input.addEventListener('input',event=>{if(event.isComposing)return;activeId=null;populate();select(-1);});
    input.addEventListener('compositionend',()=>{activeId=null;populate();select(-1);});
    dialog.addEventListener('keydown',event=>{
      if(event.isComposing||event.keyCode===229||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return;
      const inInput=event.target===input,inResult=event.target.closest?.('[data-command-id]')?.parentElement===list;
      if(!inInput&&!inResult)return;
      if(['ArrowDown','ArrowUp','Home','End'].includes(event.key)){
        event.preventDefault();const index=inResult?rows().indexOf(event.target.closest('[data-command-id]')):active;
        select(commandIndex(index,event.key,rows().length),true);input.focus({preventScroll:true});
      }else if(event.key==='Enter'){
        event.preventDefault();const selected=inResult?event.target.closest('[data-command-id]'):rows()[active<0?0:active];selected?.click();
      }else if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}
    });
    list.addEventListener('pointermove',event=>{const selected=event.target.closest?.('[data-command-id]');if(selected?.parentElement===list)select(rows().indexOf(selected));});
    dialog.addEventListener('close',closed);
    doc.body.append(dialog);
    return {show(onlyBottom=false){bottomOnly=onlyBottom;input.value='';activeId=null;populate();select(-1);if(!dialog.open)dialog.showModal();input.setAttribute('aria-expanded','true');input.focus();},refresh:populate,close,element:dialog};
  }
  function measure(){
    if(!ready)return;
    const width=nodes.main.clientWidth;
    nodes.main.dataset.paneSize=width<560?'compact':width<900?'medium':'wide';
    nodes.navigation.dataset.paneSize='wide';
    nodes.assistant.dataset.paneSize=nodes.assistant.clientWidth<310?'compact':'wide';
    nodes.assistant.dataset.paneHeight=nodes.assistant.clientHeight<600?'short':'tall';
    doc.body.dataset.workbenchDensity=root.innerWidth<1100||root.innerHeight<680?'compact':'comfortable';
    nodes.activity.dataset.paneSize=nodes.activity.clientWidth<760?'compact':'wide';
    nodes.activity.dataset.paneHeight=nodes.activity.clientHeight>230?'expanded':'compact';
    // A reset finished while the window was small: the first wide size gets fresh proportions unless the user has resized a panel since.
    if(refitPending&&!changing&&!resetting&&responsiveMode==='wide'&&responsiveModeFor(root.innerWidth,root.innerHeight)==='wide'){refitPending=false;if(normalSizes===null){changing=true;try{fitFresh();}finally{changing=false;}save();}}
    if(!changing&&!resetting&&responsiveModeFor(root.innerWidth,root.innerHeight)!==responsiveMode&&responsiveFrame===null)
      responsiveFrame=root.requestAnimationFrame(()=>{responsiveFrame=null;adapt();});
    if(assistantSettle)settleAssistant();
    queueTabReveal();
  }
  // An assistant column re-added during a window resize: once the sizes stop changing and Dockview has followed the
  // window, give it its preferred share of this window (the user's, or the fresh one) instead of the drifted width.
  function settleAssistant(){
    clearTimeout(settleTimer);
    settleTimer=root.setTimeout(()=>{
      settleTimer=null;
      if(!assistantSettle||!ready||disposed)return;
      const dock=$('#workbench-dock'),group=api.getPanel('assistant')?.group;
      if(changing||resetting||responsiveMode!=='wide'||!group){assistantSettle=false;return;}
      if(api.width!==dock.clientWidth)return;
      assistantSettle=false;
      const width=scaledSizes(normalSizes,dock.clientWidth,dock.clientHeight)?.assistant??initialSizes(dock.clientWidth,dock.clientHeight).assistant;
      if(Math.abs(group.api.width-width)>1)group.api.setSize({width});
    },200);
  }
  function queueMeasure(){if(!ready||disposed||measureFrame!==null)return;measureFrame=root.requestAnimationFrame(()=>{measureFrame=null;measure();});}
  // A switch made by the app, a new tab or a resize can leave a group's active tab scrolled out of its strip.
  // Only the strip moves (Dockview's own scrollbar follows its scroll event); the page scroll and the focus stay where they are.
  function revealActiveTabs(){
    if(!ready||disposed)return;
    for(const strip of $('#workbench-dock')?.querySelectorAll('.dv-tabs-container:not(.dv-tabs-container-vertical)')||[]){
      const tab=strip.querySelector('.dv-active-tab');if(!tab||!strip.clientWidth)continue;
      const box=strip.getBoundingClientRect(),own=tab.getBoundingClientRect();
      if(own.left<box.left)strip.scrollLeft-=box.left-own.left;
      else if(own.right>box.right)strip.scrollLeft+=Math.min(own.right-box.right,own.left-box.left);
    }
  }
  function queueTabReveal(){if(!ready||disposed||tabFrame!==null)return;tabFrame=root.requestAnimationFrame(()=>{tabFrame=null;revealActiveTabs();});}
  function adapt(){
    if(!ready||changing||resetting||disposed)return;
    const next=responsiveModeFor(root.innerWidth,root.innerHeight);if(next===responsiveMode)return;
    const live=api.panels.map(p=>p.id),active=api.activePanel?.id,focused=doc.activeElement;
    clearTimeout(saveTimer);changing=true;layoutGeneration++;refitPending=false;assistantSettle=false;
    try{
      if(responsiveMode==='wide'){
        if(!normalLayout){const saved=preferences.get(layoutKey,null);normalLayout=saved?.version===2&&validLayout(saved.layout,allowed())?saved.layout:api.toJSON();normalSizes=preferredSizes(saved?.sizes);}
      }else if(normalLayout){
        api.fromJSON(normalLayout,{reuseExistingPanels:true});
        // fromJSON first lays out the stored grid dimensions; fit this viewport
        // before applying pixel sizes so the next resize cannot scale them again.
        const dock=$('#workbench-dock');api.layout(dock.clientWidth,dock.clientHeight);
        for(const p of [...api.panels])if(!live.includes(p.id))api.removePanel(p);
      }
      responsiveMode=next;doc.body.dataset.workbenchLayout=next;
      for(const id of live)if(!api.getPanel(id)){
        if(id.startsWith('page:')){const ref=api.panels.find(p=>p.id.startsWith('page:'));add(id,ref?{referencePanel:ref,direction:'within'}:undefined);}
        else system(id);
      }
      const main=api.getPanel('page:'+currentPage)||api.panels.find(p=>p.id.startsWith('page:'));
      if(next!=='wide'&&main){
        for(const p of [...api.panels])if(p!==main&&(p.id.startsWith('page:')||['navigation','assistant','properties'].includes(p.id)||next==='unified'))
          if(p.group!==main.group)p.api.moveTo({group:main.group,position:'center',skipSetActive:true});
        main.group.api.setConstraints({minimumWidth:220,minimumHeight:80});
        if(next==='stacked')api.getPanel('activity')?.group.api.setSize({height:initialSizes($('#workbench-dock').clientWidth,$('#workbench-dock').clientHeight).activity});
      }else{
        const dock=$('#workbench-dock'),fitted=initialSizes(dock.clientWidth,dock.clientHeight),preferred=scaledSizes(normalSizes,dock.clientWidth,dock.clientHeight)||{};
        for(const [id,key,dimension]of [['navigation','sidebar','width'],['assistant','assistant','width'],['activity','activity','height']]){
          const value=preferred[key];api.getPanel(id)?.group.api.setSize({[dimension]:Number.isFinite(value)&&value>=80?value:fitted[key]});
        }
      }
      system('assistant',!nodes.assistant.hidden,false);system('activity',!nodes.activity.hidden,false);
      place('page:'+currentPage,nodes.main);
      // In the stacked layouts keep the page in front unless the user was working in the other panel or it sits in its own group.
      const previous=api.getPanel(active),inside=previous&&nodes[previous.id]&&focused&&nodes[previous.id].contains(focused);
      const selected=next==='wide'?previous||main:previous&&(previous.id.startsWith('page:')||inside||previous.group!==main?.group)?previous:main;selected?.api.setActive();
      if(focused?.isConnected&&focused!==doc.body)focused.focus?.({preventScroll:true});
    }finally{changing=false;}
    measure();if(next==='wide')save();
    announce(next==='wide'?copy('responsive_wide',"The previous panel layout has been restored for this window size."):copy('responsive_tabs',"In a small window, switch between panels using their tabs."));
  }
  function fail(error){
    ready=false;changing=true;bootFailure=String(error?.message||error);
    root.clearInterval(statusTimer);
    if(responsiveFrame!==null)root.cancelAnimationFrame(responsiveFrame);
    if(measureFrame!==null)root.cancelAnimationFrame(measureFrame);
    if(tabFrame!==null)root.cancelAnimationFrame(tabFrame);
    resizeObserver?.disconnect();hiddenObserver?.disconnect();
    menus?.dispose();
    try{api?.dispose();}catch(_){}
    for(const {node,parent,next}of originals){if(next?.parentNode===parent)parent.insertBefore(node,next);else parent.append(node);}
    area?.remove();stash?.remove();command?.element.remove();
    doc.querySelectorAll('[data-ide-created]').forEach(n=>n.remove());
    doc.body.dataset.workbenchShell='failed';
    doc.dispatchEvent(new Event('workbench-shell-failed'));
    announce(copy('load_failed',"The new workspace could not be loaded. The previous layout has been restored."));
  }
  async function mount(){
    if(!enabled())return;
    try{
      const runtime=await import('./vendor/dockview/dockview.js');
      await root.EfantasPlatform.ready;
      await root.EfantasWorkbenchTheme?.ready;
      preferences=root.EfantasPlatform.preferences;
      nodes.main=recordNode('main');nodes.navigation=recordNode('workspace-sidebar');nodes.assistant=recordNode('assistant-panel');nodes.activity=recordNode('workflow-progress');
      nodes.properties=doc.createElement('aside');nodes.properties.id='workbench-properties';nodes.properties.className='ide-properties';
      for(const id of bottomPanels.slice(1)){nodes[id]=doc.createElement('aside');nodes[id].id='workbench-'+id;nodes[id].className='ide-status-view';nodes[id].dataset.statusView=id;}
      stash=doc.createElement('div');stash.id='workbench-stash';stash.hidden=true;doc.body.append(stash);
      area=doc.createElement('div');area.className='ide-work-area';
      const activity=doc.createElement('nav');activity.className='ide-activitybar';activity.setAttribute('aria-label',copy('navigation',"Workspace navigation"));
      activity.innerHTML=Object.entries(sectionNames).map(([id,[key,fallback]])=>'<button data-shell-section="'+id+'" title="'+esc(copy(key,fallback))+'" aria-pressed="false">'+icon(id)+'<span>'+esc(copy(key,fallback))+'</span></button>').join('')+'<button class="ide-collapse-nav" data-shell-toggle="navigation" title="'+esc(copy('toggle_sidebar',"Toggle the explorer"))+'"><span aria-hidden="true">⇤</span><span>'+esc(copy('toggle',"Toggle"))+'</span></button>';
      const dock=doc.createElement('div');dock.id='workbench-dock';
      area.append(activity,dock);$('.app-body').insertBefore(area,$('.workspace-content'));
      const menuRow=doc.createElement('div');menuRow.className='ide-menu-row';menuRow.dataset.ideCreated='true';
      const brand=doc.createElement('a');brand.href='#home';brand.className='ide-brand';brand.setAttribute('data-i18n-aria-label','shell.brand_home');brand.setAttribute('data-i18n-title','shell.brand_home');brand.setAttribute('aria-label',root.EfantasLocale.t('shell.brand_home'));brand.title=brand.getAttribute('aria-label');brand.innerHTML='<svg viewBox="0 0 240 240" width="25" height="25" aria-hidden="true"><path fill="currentColor" d="M47 30 H193 V58 H75 V106 H133 V134 H75 V182 H193 V210 H47 Z"/><circle cx="163" cy="120" r="24" fill="none" stroke="currentColor" stroke-width="12"/><circle cx="163" cy="120" r="8" fill="var(--wb-brand)"/></svg>';
      const menubar=doc.createElement('nav');menubar.className='ide-menubar';menuRow.append(brand,menubar);$('.app-bar').before(menuRow);
      const tools=doc.createElement('div');tools.className='ide-shell-tools';tools.dataset.ideCreated='true';tools.innerHTML='<button type="button" class="button secondary-button" id="workbench-find">'+esc(copy('find',"Find a feature"))+' <kbd>Ctrl K</kbd></button><button type="button" class="button secondary-button" id="workbench-layout" data-shell-layout aria-haspopup="dialog" aria-expanded="false">'+esc(copy('layout',"Layout"))+'</button><button type="button" class="button secondary-button ide-icon-button" data-reset-panel-layout title="'+esc(copy('reset',"Reset layout"))+'" aria-label="'+esc(copy('reset',"Reset layout"))+'"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12a8 8 0 1 0 2.34-5.66L4 9"/><path d="M4 4v5h5"/></svg></button>';
      $('.app-bar').insertBefore(tools,$('.app-bar-meta'));
      // Toolbar groups: find | layout and mode | assistant | connection status.
      const divider=()=>{const node=doc.createElement('span');node.className='ide-toolbar-divider';node.dataset.ideCreated='true';node.setAttribute('aria-hidden','true');return node;};
      $('#workbench-find').after(divider());$('#assistant-toggle')?.before(divider());$('#connection-label')?.before(divider());
      const panelbar=doc.createElement('div');panelbar.className='ide-panel-actions';panelbar.dataset.ideCreated='true';panelbar.innerHTML='<button data-shell-toggle="navigation">'+esc(copy('explorer',"Explorer"))+'</button><button data-shell-toggle="activity">'+esc(copy('activity',"Activity and logs"))+'</button><button data-shell-command="bottom">'+esc(copy('bottom_tabs',"Panel tabs"))+'</button><button data-shell-command="properties">'+esc(copy('properties',"Inspector"))+'</button>';
      $('.status-bar').append(panelbar);
      doc.body.dataset.workbenchShell='ready';
      class Content {
        constructor(kind){this.kind=kind;this.element=doc.createElement('div');this.element.className='ide-dock-content';this.element.dataset.dockKind=kind;}
        init(params){
          this.id=params.api.id;panels.set(this.id,this);
          if(this.kind==='page'){
            this.hint=doc.createElement('button');this.hint.className='ide-page-placeholder';this.hint.dataset.shellOpen=this.id.slice(5);this.hint.textContent=copy('activate_view',"Select this view to continue working on the current task.");this.element.append(this.hint);
            if(this.id==='page:'+currentPage)place(this.id,nodes.main);
          }else place(this.id,nodes[this.kind]);
        }
        dispose(){for(const node of Object.values(nodes))if(node.parentNode===this.element)stash.append(node);if(panels.get(this.id)===this)panels.delete(this.id);}
      }
      // Existing controllers locate these permanent anchors even behind inactive tabs.
      const dockTheme=()=>root.EfantasWorkbenchTheme?.get()==='dark'?runtime.themeDark:runtime.themeLight;
      api=runtime.createDockview(dock,{theme:dockTheme(),createComponent:({name})=>new Content(name),disableFloatingGroups:true,proportionalLayout:true,defaultRenderer:'always'});
      ready=true;
      api.onDidActivePanelChange(event=>{const panel=event.panel;if(panel?.id?.startsWith('page:')&&!changing&&panel.id!=='page:'+currentPage)activatePage(panel.id.slice(5));queueTabReveal();});
      api.onDidRemovePanel(panel=>{
        if(changing||disposed)return;
        if(panel.id==='assistant'&&!nodes.assistant.hidden)$('#assistant-toggle').click();
        if(panel.id==='activity'){nodes.activity.hidden=true;preferences.set('workflow-pane-open-v1',false);}
        root.setTimeout(()=>{if(!api.panels.some(p=>p.id.startsWith('page:')))activatePage(route,{navigate:false});},0);
      });
      api.onDidLayoutChange(()=>{save();queueMeasure();});
      // Without a saved choice the lower panel starts closed; a saved layout keeps what it had.
      const savedBottom=preferences.get('workflow-pane-open-v1',null);
      nodes.activity.hidden=savedBottom!==true;
      reset();
      try{
        const saved=preferences.get(layoutKey,null);
        if(saved?.version===2&&validLayout(saved.layout,allowed())){
          changing=true;
          if(typeof savedBottom!=='boolean')nodes.activity.hidden=!saved.layout.panels.activity;
          api.fromJSON(saved.layout);layoutGeneration++;resetting=false;normalLayout=saved.layout;normalSizes=preferredSizes(saved.sizes);section=Object.hasOwn(sections,saved.section)?saved.section:section;
          layoutSelected=['basic','analysis','development','research'].includes(saved.preset)||namedLayouts().some(item=>item.id===saved.preset)?saved.preset:'';
          place('navigation',nodes.navigation);place('assistant',nodes.assistant);place('activity',nodes.activity);place('properties',nodes.properties);
          activatePage(routePending?.[0]||root.location.hash.slice(1)||'home',{navigate:false});
          changing=false;
        }
      }catch(_){changing=false;reset();}
      syncVisibility();
      command=commandDialog();
      menus=root.EfantasWorkbenchMenus?.mount({container:menubar,menus:menuDefinitions,execute:executeCommand,translate:(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback,resolveContext:menuContext});
      $('#workbench-find').addEventListener('click',()=>command.show());
      $('#workbench-layout').addEventListener('click',openLayoutMenu);
      $('#workflow-toggle').addEventListener('click',()=>{nodes.activity.hidden=!nodes.activity.hidden;preferences.set('workflow-pane-open-v1',!nodes.activity.hidden);syncVisibility();});
      hiddenObserver=new MutationObserver(syncVisibility);hiddenObserver.observe(nodes.assistant,{attributes:true,attributeFilter:['hidden']});
      resizeObserver=new ResizeObserver(queueMeasure);for(const node of [nodes.main,nodes.assistant,nodes.activity])resizeObserver.observe(node);
      const keyboard=event=>{
        if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();executeCommand('find');}
        const block=event.target.closest?.('#main .pt-node[data-key]');
        if(block&&event.target===block&&['Enter',' '].includes(event.key)){event.preventDefault();selectedNode=block.dataset.key.slice('photo-node-'.length);renderProperties();system('properties');}
      };
      const click=event=>{
        const target=event.target.closest?.('[data-shell-section],[data-shell-open],[data-shell-feature],[data-shell-panel],[data-shell-toggle],[data-shell-command-close],[data-shell-command],[data-shell-theme],[data-reset-panel-layout],[data-command-action]');
        if(target){
          if(target.dataset.shellSection)setSection(target.dataset.shellSection);
          if(target.dataset.shellOpen){activatePage(target.dataset.shellOpen);command.close();}
          if(target.dataset.shellFeature){command.close();executeCommand('feature:'+target.dataset.shellFeature);}
          if(target.dataset.commandAction){command.close();executeCommand(target.dataset.commandAction);}
          if(bottomPanels.includes(target.dataset.shellPanel)){show(target.dataset.shellPanel);command.close();}
          if(target.dataset.shellToggle==='navigation')system('navigation',!api.getPanel('navigation'));
          if(target.dataset.shellToggle==='activity')$('#workflow-toggle').click();
          if(target.hasAttribute('data-shell-command-close'))command.close();
          if(target.dataset.shellCommand==='properties'){renderProperties();system('properties');}
          if(target.dataset.shellCommand==='bottom')command.show(true);
          if(target.hasAttribute('data-shell-theme'))root.EfantasWorkbenchTheme?.toggle();
          if(target.hasAttribute('data-reset-panel-layout')){reset();save();announce(copy('reset_done',"The default layout has been restored. Your work, conversation and execution state are kept."));}
        }
        const block=event.target.closest?.('#main .pt-node[data-key]');
        if(block&&!event.target.closest('button,a,input,select,summary,details')){selectedNode=block.dataset.key.slice('photo-node-'.length);renderProperties();system('properties');}
        const navigation=event.target.closest?.('#navigation [data-route]');if(navigation&&responsiveMode!=='wide')activatePage(navigation.dataset.route);
      };
      const focusAssistant=event=>{const panel=api.getPanel('assistant');if(panel&&!nodes.assistant.hidden&&!panel.api.isVisible){event.stopImmediatePropagation();system('assistant');}};
      $('#assistant-toggle').addEventListener('click',focusAssistant,true);
      // A newly opened tab must become active in stacked layouts. Background
      // visibility reconciliation deliberately never steals the current tab.
      const revealAssistant=()=>Promise.resolve().then(()=>{if(ready&&!disposed&&!nodes.assistant.hidden)system('assistant',true,true);});
      $('#assistant-toggle').addEventListener('click',revealAssistant);
      // The pinned Dockview version exposes sash elements, but no public sash-end event.
      const sashStart=event=>{if(event.button===0&&event.isPrimary!==false&&responsiveMode==='wide'&&event.target.closest?.('#workbench-dock .dv-sash')){sashDrag={pointerId:event.pointerId,sizes:captureSizes(),generation:layoutGeneration};assistantSettle=false;}};
      const sashEnd=event=>{
        if(!sashDrag||sashDrag.pointerId!==event.pointerId)return;const drag=sashDrag;sashDrag=null;
        root.requestAnimationFrame(()=>{
          if(disposed||changing||resetting||responsiveMode!=='wide'||responsiveModeFor(root.innerWidth,root.innerHeight)!=='wide'||drag.generation!==layoutGeneration)return;
          // Only a pane the gesture moved counts; the grid size the sizes carry can change while the bar folds.
          const sizes=captureSizes();if(sizes&&['sidebar','assistant','activity'].some(key=>key in sizes&&Math.abs(sizes[key]-(drag.sizes?.[key]??sizes[key]))>1)){normalSizes=sizes;layoutSelected='';save();}
        });
      };
      const sashCancel=()=>{sashDrag=null;};
      doc.addEventListener('pointerdown',sashStart,true);doc.addEventListener('pointerup',sashEnd,true);doc.addEventListener('pointercancel',sashCancel,true);
      root.addEventListener('blur',sashCancel);doc.addEventListener('contextmenu',sashCancel,true);
      doc.addEventListener('keydown',keyboard);doc.addEventListener('click',click);
      const layoutOutside=event=>{if(layoutPopup&&!changing&&!layoutPopup.contains(event.target)&&!event.target.closest?.('#workbench-layout'))closeLayoutMenu(false);};
      const layoutDismiss=()=>closeLayoutMenu(false);
      doc.addEventListener('pointerdown',layoutOutside,true);doc.addEventListener('focusin',layoutOutside);
      root.addEventListener('resize',layoutDismiss);root.addEventListener('blur',layoutDismiss);doc.addEventListener('app-locale-changed',layoutDismiss);
      doc.addEventListener('app-locale-changed',()=>{if(routePending)sync(...routePending);});
      doc.addEventListener('workbench-theme-changed',()=>{api.updateOptions({theme:dockTheme()});translateChrome();});
      statusTimer=root.setInterval(renderStatus,2000);
      root.addEventListener('pagehide',()=>{disposed=true;closeLayoutMenu(false);sashCancel();menus?.dispose();clearTimeout(saveTimer);clearTimeout(settleTimer);root.clearInterval(statusTimer);if(responsiveFrame!==null)root.cancelAnimationFrame(responsiveFrame);if(measureFrame!==null)root.cancelAnimationFrame(measureFrame);if(tabFrame!==null)root.cancelAnimationFrame(tabFrame);resizeObserver.disconnect();hiddenObserver.disconnect();$('#assistant-toggle').removeEventListener('click',focusAssistant,true);$('#assistant-toggle').removeEventListener('click',revealAssistant);doc.removeEventListener('pointerdown',sashStart,true);doc.removeEventListener('pointerup',sashEnd,true);doc.removeEventListener('pointercancel',sashCancel,true);root.removeEventListener('blur',sashCancel);doc.removeEventListener('contextmenu',sashCancel,true);doc.removeEventListener('keydown',keyboard);doc.removeEventListener('click',click);doc.removeEventListener('pointerdown',layoutOutside,true);doc.removeEventListener('focusin',layoutOutside);root.removeEventListener('resize',layoutDismiss);root.removeEventListener('blur',layoutDismiss);doc.removeEventListener('app-locale-changed',layoutDismiss);api.dispose();},{once:true});
      root.EfantasPanels={snapshot:()=>({engine:'dockview',actual:{main:nodes.main.clientWidth,assistant:nodes.assistant.clientWidth,sidebar:nodes.navigation.clientWidth,workflow:nodes.activity.hidden?0:nodes.activity.clientHeight},layout:api.toJSON()}),reset};
      sync(...(routePending||[root.location.hash.slice(1)||'home',doc.body.dataset.workspace||'general']));measure();
      doc.dispatchEvent(new Event('workbench-shell-ready'));
    }catch(error){fail(error);}
  }
  // Opens the lower panel for work that needs attention without storing it as the user's choice.
  function revealPanel(id){
    if(!ready||disposed||id!=='activity'||!nodes.activity.hidden)return false;
    nodes.activity.hidden=false;syncVisibility();return true;
  }
  function show(id,visible=true){
    if(!ready)return;
    if(id==='assistant'&&nodes.assistant.hidden===visible)$('#assistant-toggle').click();
    if(id==='activity'){nodes.activity.hidden=!visible;preferences.set('workflow-pane-open-v1',visible);}
    if(bottomPanels.includes(id))renderStatus();
    system(id,visible);
  }
  root.EfantasWorkbenchShell={enabled,sync,open:activatePage,show,reveal:revealPanel,responsiveModeFor,reset,executeCommand,openLayoutMenu,snapshot:()=>({ready,engine:ready?'dockview':'legacy',route,mode,section,currentPage,layoutKey,responsiveMode,layoutPreset:layoutSelected,theme:root.EfantasWorkbenchTheme?.get()||'light',error:bootFailure,panels:api?.panels.map(p=>p.id)||[]})};
  if(typeof module!=='undefined'&&module.exports)module.exports={validLayout,sectionFor,sections,layoutKey,initialSizes,responsiveModeFor,preferredSizes,scaledSizes,commandIndex,groupCommands};
  if(doc&&root.EfantasPlatform)root.EfantasPlatform.ready.then(mount);
})(globalThis);
