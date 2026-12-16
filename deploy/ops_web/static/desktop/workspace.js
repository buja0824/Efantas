/* Presentation presets share data and capabilities; they never issue commands. */
(function(root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const t=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??fallback;
  const copy = value => JSON.parse(JSON.stringify(value));
  const routes = {
    features:[sourceCopy("route.features.title","Feature library"),sourceCopy("route.features.description","Find a feature and jump to its settings.")],
    preparation:[sourceCopy("route.preparation.title","Preparation"),sourceCopy("route.preparation.description","Check required models and optional features.")],
    'photo-tasks':[sourceCopy("analysis.legacy.title_video","Photo and video analysis"),sourceCopy("p2.shell.workspace.cce6935cc9","Choose a photo or video, enter a request, and review the execution plan and evidence.")],
    'task-documents':[sourceCopy("route.task-documents.title","Task documents"),sourceCopy("route.task-documents.description","Inspect requests, plans, runs, and evidence in the common format.")],
    tools:[sourceCopy("route.tools.title","Server tools"),sourceCopy("route.tools.description","Open recorded-video analysis, logs, review, and device controls.")],
    experiments:[sourceCopy("route.experiments.title","Experiment notes"),sourceCopy("route.experiments.description","Save and compare baseline conditions, variants, and observations.")],
    progress:[sourceCopy("p2.html.progress","Progress"),sourceCopy("p2.shell.workspace.e29d5e7a3d","Review the current task and server responses.")],
    home:[sourceCopy("route.home.title","Home"),sourceCopy("route.home.description","Review current status and recent results.")],
    roadmap:[sourceCopy("route.roadmap.title","Start roadmap"),sourceCopy("route.roadmap.description","See the steps left before an analysis can start.")],
    search:[sourceCopy("workflow.stage.search.title","Search"),sourceCopy("p2.shell.workspace.8dddd96fe2","Review your search conditions and current request.")],
    monitor:[sourceCopy("workflow.stage.monitor.title","Live monitoring"),sourceCopy("p2.shell.workspace.38567702d7","View the incoming video with detection boxes.")],
    results:[sourceCopy("workflow.stage.results.title","Findings"),sourceCopy("p2.shell.workspace.ba9866a99b","Review detected scenes and analysis details.")],
    domains:[sourceCopy("route.domains.title","Domains"),sourceCopy("route.domains.description","Choose targets and rules for the next request.")],
    models:[sourceCopy("analysis.view.models","Model library"),sourceCopy("p2.shell.workspace.fdf6156787","Review what each model supports and how it is used.")],
    chain:[sourceCopy("route.chain.title","Execution chain"),sourceCopy("route.chain.description","Inspect model order, execution conditions, and adapters.")],
    configuration:[sourceCopy("route.configuration.title","Configuration status"),sourceCopy("route.configuration.description","Check whether requested settings are saved and applied on the device.")],
    tasks:[sourceCopy("route.tasks.title","Tasks"),sourceCopy("route.tasks.description","Review active tasks and items needing attention.")],
    operations:[sourceCopy("route.operations.title","Operations"),sourceCopy("route.operations.description","Inspect attachment settings and reporting priority.")],
  };
  const photoViews={'photo-tasks':'compose',activity:'activity','analysis-results':'results','task-models':'models',identity:'identity',references:'references'};
  Object.assign(routes,{activity:[sourceCopy("route.activity.title","Activity"),sourceCopy("route.activity.description","Follow active analyses, captures, and processing records.")],'analysis-results':[sourceCopy("route.analysis-results.title","Analysis results"),sourceCopy("route.analysis-results.description","Review run records, results, and evidence for common analysis.")],'task-models':[sourceCopy("route.task-models.title","Analysis models"),sourceCopy("route.task-models.description","Prepare optional models for common analysis.")],identity:[sourceCopy("route.identity.title","Person comparison"),sourceCopy("route.identity.description","Manage consented references and person-comparison settings.")],references:[sourceCopy("route.references.title","References"),sourceCopy("route.references.description","Manage internet candidates and references you choose.")],connections:[sourceCopy("route.connections.title","Device connection"),sourceCopy("route.connections.description","Choose an analysis server on this PC or another device.")],settings:[sourceCopy("shell.settings","LLM & app settings"),sourceCopy("route.settings.description","Manage LLM connections, display settings, and help.")]});
  routes['photo-tasks']=[sourceCopy("route.photo-tasks.title","New analysis"),sourceCopy("route.photo-tasks.description","Choose a photo, video, camera, or screen, then review the analysis plan.")];
  routes.progress=[sourceCopy("route.progress.title","Device search request"),sourceCopy("route.progress.description","Review requests, model configuration, and deployment for device search.")];
  routes.search=[sourceCopy("route.search.title","Device search status"),sourceCopy("route.search.description","Review, start, or stop a search on the device.")];
  routes.results=[sourceCopy("route.results.title","Device discoveries"),sourceCopy("route.results.description","Review scenes found by the device-search engine.")];
  routes.models=[sourceCopy("route.models.title","Device models"),sourceCopy("route.models.description","Inspect model cards and replacement conditions for device deployment.")];
  routes.monitor=[sourceCopy("route.monitor.title","Device live video"),sourceCopy("route.monitor.description","View device-search detection boxes and video reception.")];
  const groups=[
    {id:'connections',label:sourceCopy("group.connections","Connections & settings"),routes:['connections','settings']},
    {id:'analysis',label:sourceCopy("group.analysis","Analysis & references"),routes:['photo-tasks','references','identity']},
    {id:'activity',label:sourceCopy("group.activity","Activity & results"),routes:['activity','analysis-results']},
    {id:'models',label:sourceCopy("group.models","Model preparation"),routes:['preparation','task-models']},
    {id:'tools',label:sourceCopy("group.tools","Developer & research tools"),routes:['task-documents','experiments']},
    {id:'device',label:sourceCopy("group.device","Device search"),routes:['progress','search','monitor','results','models','chain','configuration','domains','tasks','operations','tools']}
  ];
  const steps=['domains','models','chain','configuration','search','monitor','results'];
  const order=['home','roadmap','features',...groups.flatMap(g=>g.routes)];
  const presets = {
    beginner:{label:sourceCopy("role.beginner.label","Beginner"),title:sourceCopy("role.beginner.title","Get started step by step"),guide:true,primary:['home','photo-tasks','activity','analysis-results','connections','preparation','task-models'],
      quick:['photo-tasks','activity','analysis-results'],description:sourceCopy("role.beginner.description","Choose an input and describe what you want to find. The app guides you through preparation."),details:{}},
    general:{label:sourceCopy("role.general.label","General user"),title:sourceCopy("role.general.title","Your workspace"),guide:false,primary:['home','photo-tasks','activity','analysis-results','monitor','connections','preparation','task-models'],
      quick:['photo-tasks','activity','analysis-results'],description:sourceCopy("role.general.description","Start with a photo or video, then follow progress and review results."),details:{}},
    developer:{label:sourceCopy("role.developer.label","Developer"),title:sourceCopy("role.developer.title","Inspect configuration & execution"),guide:false,
      primary:['home','models','chain','configuration','tasks','domains','operations','search','results','task-documents'],
      quick:['photo-tasks','task-documents','chain'],description:sourceCopy("role.developer.description","Inspect model connections and execution conditions, and check whether saved settings are applied."),
      details:{configuration:true,task:true,execution:true,aux:true,policy:true,evidence:true}},
    researcher:{label:sourceCopy("role.researcher.label","Researcher"),title:sourceCopy("role.researcher.title","Review results & evidence"),guide:false,
      primary:['home','experiments','results','models','tasks','domains','configuration','search','task-documents'],
      quick:['photo-tasks','analysis-results','experiments'],description:sourceCopy("role.researcher.description","Record comparison conditions and review results before and after model or domain changes."),
      details:{task:true,evidence:true}},
  };
  const routeInfo=id=>{const row=routes[id];return row?[t('route.'+id+'.title',row[0]),t('route.'+id+'.description',row[1])]:null;};
  const localizedPreset=mode=>({...copy(presets[mode]),label:t('role.'+mode+'.label',presets[mode].label),title:t('role.'+mode+'.title',presets[mode].title),description:t('role.'+mode+'.description',presets[mode].description)});
  function createStore(preferences) {
    const saved=preferences.get('workspace-layout-v1',null);
    const valid=saved && saved.version===1 && Object.hasOwn(presets,saved.mode);
    const data={version:1,mode:valid?saved.mode:'general',guides:{},menus:{},groups:{}};
    for(const key of Object.keys(presets)) {
      if(valid && typeof saved.guides?.[key]==='boolean')data.guides[key]=saved.guides[key];
      if(valid && typeof saved.menus?.[key]==='boolean')data.menus[key]=saved.menus[key];
    }
    if(valid && saved.groups && typeof saved.groups==='object' && !Array.isArray(saved.groups))for(const mode of Object.keys(presets))for(const group of groups)if(typeof saved.groups[mode+':'+group.id]==='boolean')data.groups[mode+':'+group.id]=saved.groups[mode+':'+group.id];
    if(!valid && typeof preferences.get('guide',null)==='boolean')data.guides.general=preferences.get('guide',false);
    const listeners=new Set();
    const snapshot=()=>({...localizedPreset(data.mode),order:[...order],mode:data.mode,guide:data.guides[data.mode]??presets[data.mode].guide,allMenus:data.menus[data.mode]??false,groups:Object.fromEntries(groups.filter(g=>typeof data.groups[data.mode+':'+g.id]==='boolean').map(g=>[g.id,data.groups[data.mode+':'+g.id]]))});
    function changed(kind) {preferences.set('workspace-layout-v1',copy(data));listeners.forEach(fn=>fn(snapshot(),kind));}
    return {snapshot,
      select(mode){
        if(!Object.hasOwn(presets,mode)||mode===data.mode)return;
        const started=performance.now();
        console.info('[workspace-layout] '+JSON.stringify({phase:'begin',mode}));
        data.mode=mode;changed('mode');
        console.info('[workspace-layout] '+JSON.stringify({phase:'end',mode,elapsed_ms:performance.now()-started}));
      },
      guide(value){if(typeof value!=='boolean')return;data.guides[data.mode]=value;changed('guide');},
      menus(value){if(typeof value!=='boolean')return;data.menus[data.mode]=value;changed('menus');},
      group(id,value){if(!groups.some(g=>g.id===id)||typeof value!=='boolean'||data.groups[data.mode+':'+id]===value)return;data.groups[data.mode+':'+id]=value;changed('groups');},
      subscribe(fn){listeners.add(fn);return()=>listeners.delete(fn);},
      destroy(){listeners.clear();},
    };
  }
  function menu(state, available, current) {
    const order=[...state.order,...available.filter(id=>!state.order.includes(id))].filter(id=>available.includes(id));
    const expert=['developer','researcher'].includes(state.mode);
    return order.map(id=>({id,visible:['home','roadmap','features','settings','preparation','photo-tasks','activity','analysis-results','connections','task-models'].includes(id)||expert&&steps.includes(id)||state.allMenus||state.primary.includes(id)||id===current}));
  }
  function home(state, available, api, extra = '') {
    let links=state.quick.filter(id=>available.includes(id));
    if(!api)links=['search','results'];
    return '<section class="workspace-start" data-key="workspace-start"><div class="section-heading"><h2>'+esc(state.title)+'</h2><span class="badge">'+esc(state.label)+'</span></div>'
      +'<p>'+esc(api?state.description:t('workspace.sample_intro',"Try a sample request and review its results. Connect to a server to see models and training jobs."))+'</p>'
      +extra+'<div class="workspace-shortcuts">'+links.map((id,index)=>'<a href="#'+id+'" data-key="workspace-shortcut-'+id+'">'
        +(state.mode==='beginner'?'<span class="workspace-step">'+(steps.indexOf(id)+1)+'</span>':'')+'<strong>'+routeInfo(id)[0]+' →</strong><small>'+routeInfo(id)[1]+'</small></a>').join('')+'</div></section>';
  }
  function evidence(event) {
    const values=[...(root.EfantasApi?.targetInfo(event)||[[sourceCopy("device_event.target","Target type"),event.targetType],[sourceCopy("device_event.subject","Relation subject"),event.relation?.subject],[sourceCopy("device_event.object","Relation object"),event.relation?.object]]),[sourceCopy("p2.shell.workspace.7f1d908ef7","Report ID"),event.id],[sourceCopy("p2.shell.workspace.cc5ab146d1","Query ID"),event.queryId],[sourceCopy("capture.camera","Camera"),event.cameraId],[sourceCopy("p2.shell.workspace.6751698b58","Report time"),event.timestamp],
      [sourceCopy("p2.shell.workspace.474f34722b","Score type"),event.scoreKind === 'detection' ? sourceCopy("settings.confidence","Detection confidence") : event.scoreKind === 'attribute' ? sourceCopy("device_event.score.attribute","Attribute match score") : event.scoreKind ? sourceCopy("p2.shell.workspace.9f42146ad1","Unsupported: ")+event.scoreKind : sourceCopy("role_steps.server_information_unavailable","Server information unavailable")],[sourceCopy("p2.shell.workspace.b06f04d1d2","Collection session"),event.feedback?.session],[sourceCopy("p2.shell.workspace.fa1eed36ae","Data source"),event.sample?sourceCopy("p2.shell.workspace.b914590c8e","Sample data"):sourceCopy("p2.shell.workspace.c4c99de20c","Server-provided data")]];
    return ("<section class=\"workspace-evidence\" data-key=\"workspace-evidence\"><h3>"+esc(sourceCopy("p2.shell.workspace.16be3d205d.text01","Result source"))+"</h3>"+"<dl class=\"operation-facts\">")
      +values.map(([label,value])=>'<dt>'+label+'</dt><dd>'+esc(value==null||value===''?sourceCopy("setup.model.no_info","No information"):value)+'</dd>').join('')
      +("</dl><p class=\"field-help\">"+esc(sourceCopy("p2.shell.workspace.0f950c3dd4.text01","Source information for finding the report. User feedback and model scores do not replace reviewed labels or measured accuracy."))+"</p>"+"</section>");
  }
  // Layouts that are still being refined carry a Beta mark in the chooser and on the top-bar button.
  const betaModes=['developer','researcher'];
  function bind(store, onChange) {
    const modes=document.querySelector('#workspace-mode'), more=document.querySelector('#workspace-more');
    const nav=document.querySelector('#navigation');
    let current='home',roleNavigation=null,lastObservation,lastPhoto,lastPreparation,switching=false,disposed=false,navRoute=null,navMode=null;
    const chooser=document.querySelector('#workspace-dialog'),open=document.querySelector('#workspace-open'),close=document.querySelector('#workspace-close'),overlay=document.querySelector('#workspace-switch-overlay');
    const available=()=>[...nav.querySelectorAll('[data-route]')].map(el=>el.dataset.route);
    function sync(route, observation, navigation, photo, preparation) {
      current=route;
      if(navigation)roleNavigation=navigation;
      if(observation!==undefined)lastObservation=observation;
      if(photo!==undefined)lastPhoto=photo;
      if(preparation!==undefined)lastPreparation=preparation;
      photo=lastPhoto;preparation=lastPreparation;
      const state=store.snapshot();
      modes.querySelectorAll('input[name=workspace-mode]').forEach(input=>{input.checked=input.value===state.mode;});
      document.body.dataset.workspace=state.mode;
      document.querySelector('#workspace-current').textContent=state.label;
      const beta=document.querySelector('#workspace-beta');if(beta)beta.hidden=!betaModes.includes(state.mode);
      document.querySelector('.workspace-tag small').textContent=state.label;
      document.querySelector('#guide-toggle').setAttribute('aria-pressed',String(state.guide));
      const links=new Map([...nav.querySelectorAll('[data-route]')].map(el=>[el.dataset.route,el]));
      const items=menu(state,available(),route);
      items.forEach(item=>{const link=links.get(item.id);link.hidden=!item.visible;const wrapper=link.closest('.role-nav-group');if(wrapper)wrapper.hidden=!item.visible;});
      roleNavigation?.syncSidebar(nav,state.mode,route,photo);
      const start=links.get('home')?.closest('.role-nav-group')||links.get('home');
      if(start&&nav.firstElementChild!==start)nav.prepend(start);
      // The start roadmap sits right under Home, then the Feature library.
      const roadmapLink=links.get('roadmap')?.closest('.role-nav-group')||links.get('roadmap');
      if(roadmapLink&&start?.nextElementSibling!==roadmapLink)start?.after(roadmapLink);
      const featureLink=links.get('features')?.closest('.role-nav-group')||links.get('features'),featureAnchor=roadmapLink||start;
      if(featureLink&&featureAnchor?.nextElementSibling!==featureLink)featureAnchor?.after(featureLink);
      groups.forEach(def=>{
        let section=nav.querySelector('[data-workspace-group="'+def.id+'"]');
        if(!section){section=document.createElement('details');section.className='workspace-nav-section';section.dataset.workspaceGroup=def.id;const summary=document.createElement('summary');summary.textContent=t('group.'+def.id,def.label);const children=document.createElement('div');children.className='workspace-nav-links';section.append(summary,children);nav.append(section);}
        section.querySelector('summary').textContent=t('group.'+def.id,def.label);
        const children=section.querySelector('.workspace-nav-links');
        const members=items.filter(item=>(def.routes.includes(item.id)||def.id==='tools'&&!groups.some(g=>g.routes.includes(item.id))&&!['home','roadmap','features'].includes(item.id)));
        members.forEach((item,index)=>{const link=links.get(item.id),node=link.closest('.role-nav-group')||link;if(children.children[index]!==node)children.insertBefore(node,children.children[index]||null);});
        section.hidden=!members.some(item=>item.visible);section.dataset.mode=state.mode;
        if(navRoute!==route||navMode!==state.mode)section.open=members.some(item=>item.id===route)||(state.groups[def.id]??(!['tools','device'].includes(def.id)));
        else if(Object.hasOwn(state.groups,def.id))section.open=state.groups[def.id];
      });
      navRoute=route;navMode=state.mode;
      for(const [id,link] of links) {
        const text=link.querySelector('[data-nav-label]')||link.children[1];
        if(routes[id]&&text)text.textContent=routeInfo(id)[0];
        link.setAttribute('aria-label',routeInfo(id)?.[0]||link.textContent.trim());
        link.title=routeInfo(id)?.[1]||link.textContent.trim();
      }
      const preparationLink=links.get('preparation');
      if(preparationLink) {
        const ready=root.EfantasWorkbench?.preparationSummary(preparation).tone==='ready';
        preparationLink.dataset.preparationReady=String(ready);
        // The check means observed readiness, never merely a navigation icon.
        const symbol=preparationLink.firstElementChild;
        if(symbol){symbol.innerHTML=root.EfantasApiView?.navigationIcon?.(ready?'preparation-ready':'preparation')||'';symbol.removeAttribute('data-icon');symbol.setAttribute('aria-hidden','true');}
        preparationLink.title=ready?t('workspace.preparation_ready',"Required preparation is complete. Review analysis readiness."):routeInfo('preparation')[1];
      }
      const progress=document.querySelector('#workflow-progress');
      if(progress&&root.EfantasWorkflow) {
        const html=root.EfantasWorkflow.progress({state:lastObservation,photo,preparation,roleNavigation,mode:state.mode,available:available(),sample:!document.body.classList.contains('api-mode')},route);
        if(progress._html!==html){
          const panes=[...progress.querySelectorAll('.work-guidance,.work-terminal')].map(el=>({name:el.className,top:el.scrollTop}));
          progress._html=html;const fresh=document.createElement('template');fresh.innerHTML=html;
          root.EfantasApiView.patch(progress,fresh.content);
          for(const pane of panes){const el=progress.querySelector('.'+pane.name);if(el)el.scrollTop=pane.top;}
        }
      }
      more.hidden=!items.some(item=>!steps.includes(item.id)&&item.id!=='home'&&!state.primary.includes(item.id));
      more.textContent=state.allMenus?t('shell.basic_menu',"Show basic menus only"):t('shell.all_features',"Show more menus");
      more.setAttribute('aria-expanded',String(state.allMenus));
      root.EfantasWorkbenchShell?.sync(route,state.mode);
    }
    // An HTML card dialog avoids native combobox popup grabs. Paint before changing the layout.
    const show=()=>{if(!switching&&!chooser.open)chooser.showModal();},hide=()=>chooser.close();
    const selection=event=>{
      if(!event.target.matches('input[name=workspace-mode]:checked')||switching)return;
      const mode=event.target.value;
      if(mode===store.snapshot().mode){hide();return;}
      switching=true;hide();open.disabled=true;overlay.hidden=false;
      document.querySelector('#workspace-switch-message').textContent=t('shell.loading_role',presets[mode].label+sourceCopy("p2.shell.workspace.9f9ffc862d"," view is loading…"),{role:localizedPreset(mode).label});
      document.querySelector('#main').setAttribute('aria-busy','true');
      requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(()=>{
        if(disposed)return;
        try {store.select(mode);}
        catch(error){console.error('workspace switch failed',error);document.querySelector('#announcer').textContent=t('shell.switch_error',"Could not change the layout. Please try again.");}
        finally {requestAnimationFrame(()=>{if(disposed)return;switching=false;overlay.hidden=true;open.disabled=false;document.querySelector('#main').removeAttribute('aria-busy');open.focus({preventScroll:true});});}
      },80)));
    }, toggle=()=>store.menus(!store.snapshot().allMenus), guide=()=>store.guide(!store.snapshot().guide);
    const fold=event=>{const section=event.target;if(section.matches?.('details[data-workspace-group]')&&section.dataset.mode===store.snapshot().mode)store.group(section.dataset.workspaceGroup,section.open);};
    nav.addEventListener('toggle',fold,true);
    open.addEventListener('click',show);close.addEventListener('click',hide);
    // A checked radio emits no change; clicking its card still accepts the role.
    const reselect=event=>{const input=event.target.closest('label')?.querySelector('input[name=workspace-mode]')||(event.target.matches('input[name=workspace-mode]')?event.target:null);if(input?.checked&&input.value===store.snapshot().mode&&!switching)hide();};
    modes.addEventListener('click',reselect);modes.addEventListener('change',selection);more.addEventListener('click',toggle);document.querySelector('#guide-toggle').addEventListener('click',guide);
    const relocale=()=>sync(current);
    document.addEventListener('app-locale-changed',relocale);
    const unsubscribe=store.subscribe((state,kind)=>{sync(current);onChange(state,kind);});
    return {sync,home:extra=>home(store.snapshot(),available(),document.body.classList.contains('api-mode'),extra),
      evidence:event=>store.snapshot().details.evidence?evidence(event):'',
      destroy(){disposed=true;document.removeEventListener('app-locale-changed',relocale);nav.removeEventListener('toggle',fold,true);open.removeEventListener('click',show);close.removeEventListener('click',hide);unsubscribe();modes.removeEventListener('click',reselect);modes.removeEventListener('change',selection);more.removeEventListener('click',toggle);document.querySelector('#guide-toggle').removeEventListener('click',guide);store.destroy();}};
  }
  const api={createStore,menu,home,evidence,bind,steps,groups,photoViews,routeIds:Object.keys(routes),label:id=>routeInfo(id)?.[0]||id};
  root.EfantasWorkspace=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
