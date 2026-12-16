/* Task-oriented navigation. These links never execute, approve, or install anything. */
(function(root) {
  'use strict';
  const sourceCopy=(key,fallback)=>globalThis.EfantasLocale?.t(key,{},fallback)??fallback;
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  const searchAliases=(key,fallback)=>[...new Set((root.EfantasLocale?.searchTerms?.(key,fallback)||[fallback]).flatMap(value=>value.split('|')).filter(Boolean))];
  const categories=[
    {id:'connections',label:sourceCopy("p2.shell.feature_hub.9c52627ece","Connections and settings")}, {id:'analysis',label:sourceCopy("p2.shell.feature_hub.8ea5a5da10","Analysis and references")},
    {id:'activity',label:sourceCopy("p2.shell.feature_hub.4d29404b0a","Execution and results")}, {id:'models',label:sourceCopy("group.models","Model preparation")},
    {id:'tools',label:sourceCopy("p2.shell.feature_hub.6a1de327a8","Development and research")}, {id:'device',label:sourceCopy("group.device","Device search")}
  ];
  const routeCategory={connections:'connections',settings:'connections','photo-tasks':'analysis',references:'analysis',identity:'analysis',activity:'activity','analysis-results':'activity',preparation:'models','task-models':'models','task-documents':'tools',experiments:'tools',tasks:'device',operations:'device',tools:'device',progress:'device',search:'device',monitor:'device',results:'device',models:'device',chain:'device',configuration:'device',domains:'device'};
  // id, route, title, target, search aliases, optional navigation hints.
  // Targets are code-owned constants, never selectors supplied by the caller.
  const definitions=[
    ["photo-input","photo-tasks","Choose a photo or video","[data-photo-section=\"input\"]",searchAliases("p2.shell.features.aliases.photo-input","Choose a photo or video|"),{"section":"input"}],
    ["app-capture","photo-tasks","This PC: camera, screen or window","[data-photo-section=\"input\"]",searchAliases("p2.shell.features.aliases.app-capture","This PC: camera, screen or window|USB"),{"section":"input","live":true}],
    ["photo-request","photo-tasks","Describe your request","[data-photo-section=\"request\"]",searchAliases("p2.shell.features.aliases.photo-request","Describe your request|LLM"),{"section":"request","fallback":"photo-input"}],
    ["photo-form","photo-tasks","Enter a request without an LLM","[data-photo-disclosure=\"request-form\"]",searchAliases("p2.shell.features.aliases.photo-form","Enter a request without an LLM|OCR"),{"section":"request","fallback":"photo-input"}],
    ["photo-confirm","photo-tasks","Review analysis conditions","[data-photo-section=\"interpretation\"]",searchAliases("p2.shell.features.aliases.photo-confirm","Review analysis conditions|"),{"section":"interpretation","fallback":"photo-request"}],
    ["photo-plan","photo-tasks","Review models and the plan","[data-photo-section=\"plan\"]",searchAliases("p2.shell.features.aliases.photo-plan","Review models and the plan|"),{"section":"plan","fallback":"photo-request"}],
    ["photo-execute","photo-tasks","Review before starting","[data-photo-section=\"run\"]",searchAliases("p2.shell.features.aliases.photo-execute","Review before starting|"),{"section":"run","fallback":"photo-confirm"}],
    ["quick-answer","photo-tasks","Ask an external LLM","[data-photo-disclosure=\"quick-answer\"]",searchAliases("p2.shell.features.aliases.quick-answer","Ask an external LLM|"),{"section":"request","fallback":"photo-input","missing":"External LLM questions are unavailable for this input. Check the input and server support."}],
    ["photo-run","activity","Analysis status and stop","[data-photo-section=\"run\"]",searchAliases("p2.shell.features.aliases.photo-run","Analysis status and stop|")],
    ["photo-blocks","activity","Block processing status","[data-photo-section=\"active-blocks\"]",searchAliases("p2.shell.features.aliases.photo-blocks","Block processing status|"),{"fallback":"photo-request","missing":"No analysis has started yet. Review the request and plan before starting."}],
    ["photo-log","activity","Analysis activity log","[data-photo-section=\"execution-log\"]",searchAliases("p2.shell.features.aliases.photo-log","Analysis activity log|"),{"fallback":"photo-request","missing":"No activity log is available yet. Start an analysis to see its progress."}],
    ["capture-sessions","activity","Capture, snapshots and recent clips","[data-photo-section=\"sessions\"]",searchAliases("p2.shell.features.aliases.capture-sessions","Capture, snapshots and recent clips|")],
    ["photo-results","analysis-results","Analysis results and evidence","[data-photo-section=\"results\"]",searchAliases("p2.shell.features.aliases.photo-results","Analysis results and evidence|OCR")],
    ["photo-history","analysis-results","Previous analysis runs","[data-photo-section=\"history\"]",searchAliases("p2.shell.features.aliases.photo-history","Previous analysis runs|MCP")],
    ["result-improvements","analysis-results","Recheck unresolved objects","[data-photo-disclosure=\"result-improvements\"]",searchAliases("p2.shell.features.aliases.result-improvements","Recheck unresolved objects|VLM"),{"fallback":"photo-results","missing":"Additional checks are unavailable for this result. Check the photo analysis result and server support."}],
    ["result-quick-answer","analysis-results","External LLM question history","[data-photo-disclosure=\"result-quick-answer\"]",searchAliases("p2.shell.features.aliases.result-quick-answer","External LLM question history|"),{"fallback":"photo-results","missing":"This server does not provide external LLM question history. Analysis results are still available."}],
    ["task-model-library","task-models","Find, register and test analysis models","[id=\"task-model-library\"]",searchAliases("p2.shell.features.aliases.task-model-library","Find, register and test analysis models|HF|Hugging Face|Kaggle|Roboflow")],
    ["preparation-status","preparation","Required and optional setup","[data-key=\"setup-status\"]",searchAliases("p2.shell.features.aliases.preparation-status","Required and optional setup|")],
    ["reference-example","references","Choose a reference image or region","#task-references",searchAliases("p2.shell.features.aliases.reference-example","Choose a reference image or region|")],
    ["reference-collection","references","Review online person photos","#task-collection",searchAliases("p2.shell.features.aliases.reference-collection","Review online person photos|")],
    ["identity-settings","identity","Person comparison and consent","#task-identity",searchAliases("p2.shell.features.aliases.identity-settings","Person comparison and consent|")],
    ["face-blur-settings","settings","Face blurring settings","[data-key=\"face-blur-settings\"]",searchAliases("p2.shell.features.aliases.face-blur-settings","Face blurring settings|")],
    ["llm-setup","settings","Connect an LLM API, local model or MCP","[data-key=\"llm-setup-card\"]",searchAliases("p2.shell.features.aliases.llm-setup","Connect an LLM API, local model or MCP|OpenAI|Claude|Gemini|API Key|LLM|MCP"),{"missing":"Could not open LLM setup. Use the connection button in the right-hand assistant."}],
    ["local-llm-install","settings","Install or remove a server local LLM","#local-llm",searchAliases("p2.shell.features.aliases.local-llm-install","Install or remove a server local LLM|sLLM|GGUF|llama|CPU|GPU")],
    ["sllm-policy","settings","Automatic sLLM preparation","#sllm-preparation-heading",searchAliases("p2.shell.features.aliases.sllm-policy","Automatic sLLM preparation|sLLM")],
    ["server-llm-routing","settings","Server LLMs by purpose","[data-key=\"llm-routing\"]",searchAliases("p2.shell.features.aliases.server-llm-routing","Server LLMs by purpose|API"),{"fallback":"llm-setup","missing":"Server LLM settings are not available yet. Check the device and LLM connections."}],
    ["server-llm-cost","settings","Server LLM usage and costs","[data-key=\"llm-usage\"]",searchAliases("p2.shell.features.aliases.server-llm-cost","Server LLM usage and costs|API"),{"fallback":"llm-setup","missing":"Server LLM usage is not available yet. Check the server connection and LLM settings."}],
    ["compatibility","settings","Environment and compatibility","[data-key=\"compatibility\"]",searchAliases("p2.shell.features.aliases.compatibility","Environment and compatibility|CPU|GPU|OS")],
    ["installation","settings","App and server installation","[data-key=\"app-installation\"]",searchAliases("p2.shell.features.aliases.installation","App and server installation|")],
    ["language","settings","App language","#app-language",searchAliases("p2.shell.features.aliases.language","App language|")],
    ["term-help","settings","Term help and delay","#term-help-heading",searchAliases("p2.shell.features.aliases.term-help","Term help and delay|")],
    ["display-motion","settings","Zoom and animations","#app-motion-enabled",searchAliases("p2.shell.features.aliases.display-motion","Zoom and animations|")],
    ["model-discovery","models","LLM recommendations and PC models","[data-key=\"model-discovery\"]",searchAliases("p2.shell.features.aliases.model-discovery","LLM recommendations and PC models|CV|GGUF|LLM|HF")],
    ["model-registration","models","Register device models",".model-registration",searchAliases("p2.shell.features.aliases.model-registration","Register device models|CV|sLLM")],
    ["model-details","models","Device model details",".model-detail",searchAliases("p2.shell.features.aliases.model-details","Device model details|")],
    ["model-capacity","models","Default models and estimated memory","[data-key=\"capacity\"]",searchAliases("p2.shell.features.aliases.model-capacity","Default models and estimated memory|default|OOM"),{"fallback":"page-models","missing":"Estimated memory is not available yet. Check the device connection and selected model."}],
    ["device-request","progress","Write a device-search request","[data-key=\"prompt-launcher\"]",searchAliases("p2.shell.features.aliases.device-request","Write a device-search request|")],
    ["device-plan","progress","Review the device-search plan","[data-key=\"prompt-plan\"]",searchAliases("p2.shell.features.aliases.device-plan","Review the device-search plan|"),{"fallback":"device-request","missing":"No device-search plan is available yet. Write a request and create a plan first."}],
    ["device-history","progress","Device-search history","[data-key=\"prompt-history\"]",searchAliases("p2.shell.features.aliases.device-history","Device-search history|"),{"fallback":"device-request","missing":"No device-search history is available yet. Prepare a request to see its progress."}],
    ["device-calibration","progress","Search calibration and decisions","[data-key=\"search-calibration\"]",searchAliases("p2.shell.features.aliases.device-calibration","Search calibration and decisions|calibration"),{"fallback":"device-request","missing":"Search calibration is not available yet. Check the connection and search status."}],
    ["device-chain","chain","Device model blocks and connections","[data-key=\"layer-graph\"]",searchAliases("p2.shell.features.aliases.device-chain","Device model blocks and connections|")],
    ["configuration-stages","configuration","Compare requested, saved and applied settings",".config-stages",searchAliases("p2.shell.features.aliases.configuration-stages","Compare requested, saved and applied settings|revision")],
    ["configuration-restore","configuration","Restore a previous configuration",".config-history",searchAliases("p2.shell.features.aliases.configuration-restore","Restore a previous configuration|")],
    ["task-documents","task-documents","Task, plan and result documents","#task-documents-view",searchAliases("p2.shell.features.aliases.task-documents","Task, plan and result documents|Task|Plan|Result|JSON|MCP")],
    ["experiment-baseline","experiments","Record experiment conditions and questions","[data-key=\"experiment-new\"]",searchAliases("p2.shell.features.aliases.experiment-baseline","Record experiment conditions and questions|"),{"fallback":"page-experiments","missing":"Choose the item to record in the experiment notebook."}],
    ["server-tool-offline","tools","Analyze server recordings","[data-key=\"tool-offline\"]",searchAliases("p2.shell.features.aliases.server-tool-offline","Analyze server recordings|")],
    ["server-tool-logs","tools","Logs and server LLMs","[data-key=\"tool-logs\"]",searchAliases("p2.shell.features.aliases.server-tool-logs","Logs and server LLMs|LLM")],
    ["server-tool-review","tools","Review data","[data-key=\"tool-review\"]",searchAliases("p2.shell.features.aliases.server-tool-review","Review data|")],
    ["server-tool-device","tools","Advanced device and model controls","[data-key=\"tool-device\"]",searchAliases("p2.shell.features.aliases.server-tool-device","Advanced device and model controls|sLLM")],
    ["server-tool-search","tools","Advanced search and sLLM settings","[data-key=\"tool-search\"]",searchAliases("p2.shell.features.aliases.server-tool-search","Advanced search and sLLM settings|sLLM")],
    ["server-tool-monitor","tools","Performance history and live view","[data-key=\"tool-monitor\"]",searchAliases("p2.shell.features.aliases.server-tool-monitor","Performance history and live view|FPS")],
    ["server-tool-dashboard","tools","Server dashboard","[data-key=\"tool-dashboard\"]",searchAliases("p2.shell.features.aliases.server-tool-dashboard","Server dashboard|")]
  ];
  const englishAliases={
    'photo-input':['image','video','file','upload','server path'],
    'app-capture':['USB camera','webcam','screen capture','window capture','region','live'],
    'photo-form':['OCR','plate','text','attribute','count','track'],
    'task-model-library':['license','download','remove','Hugging Face','Roboflow','Kaggle'],
    'local-llm-install':['GGUF','llama','download','remove','CPU','GPU'],
    'face-blur-settings':['face','faces','blur','blurring','unblur','mosaic','pixelate','pixelated','pixelation','anonymize','anonymise','anonymization','anonymisation','mask faces','de-identify','de identify','redact','privacy','original','blurred','anonymized','masking','de-identification'],
    'term-help':['help','delay','definition'],
    'display-motion':['animation','text','size'],
    'model-capacity':['OOM','performance','memory'],
    'server-tool-review':['labels','ground truth','review'],
    'server-tool-monitor':['FPS','resources','latency'],
    'server-tool-logs':['log','sync'],
    'configuration-stages':['revision','settings'],
    'experiment-baseline':['research','baseline','reproduce']
  };
  const sections=definitions.map(([id,route,title,target,keywords,options={}])=>Object.freeze({id,route,title,target,keywords:Object.freeze([...keywords,...(englishAliases[id]||[])]),...options}));
  const sectionsById=new Map(sections.map(item=>[item.id,item]));
  const stageNames={input:'input',request:'request',interpretation:'confirm',plan:'plan',run:'execute'};
  const roleOf=mode=>['beginner','general','developer','researcher'].includes(mode)?mode:'general';
  const normalize=value=>typeof value==='string'?value.normalize('NFKC').toLocaleLowerCase('ko-KR').trim().replace(/\s+/g,' '):'';
  const matches=(content,token)=>content.includes(token)||content.replace(/\s+/g,'').includes(token.replace(/\s+/g,''));
  const words=(entry)=>normalize([entry.title,entry.description,entry.engine,...(entry.keywords||[])].join('\0'));
  function create(env=root) {
    let query='',category='all',pending=null,binding=null,disposed=false,navigationVersion=0,focusFrame=null;
    const copyLabel=(key,fallback,values={})=>env.EfantasLocale?.t(key,values,fallback)??fallback.replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
    const groupLabel=group=>copyLabel('group.'+group.id,group.label);
    const sectionTitle=item=>copyLabel('features.section.'+item.id+'.title',item.title);
    const pageTitle=item=>copyLabel('route.'+item.route+'.title',item.title);
    const pageDescription=item=>copyLabel('route.'+item.route+'.description',item.description);
    const engineIds={"analysis":"Common analysis","device":"Device search","activity":"Run status","tasks":"Server tasks","connections":"Connection setup","settings":"App settings","operations":"Server operations","records":"Analysis and search records","tools":"Server tools"};
    const engineLabel=item=>copyLabel('features.engine.'+(Object.hasOwn(engineIds,item.engine)?item.engine:'unknown'),engineIds[item.engine]||item.engine);
    const labels=(key,fallback)=>env.EfantasLocale?.searchTerms?.(key,fallback)||[copyLabel(key,fallback)];
    const sectionWords=section=>[...labels('features.section.'+section.id+'.title',section.title),...section.keywords];
    function catalog() {
      const base=env.EfantasWorkbench?.catalog?.()||[];
      return base.filter(item=>Object.hasOwn(routeCategory,item.route)).map(item=>({...item,category:routeCategory[item.route],sections:sections.filter(section=>section.route===item.route)}));
    }
    function resolve(id) {
      if(sectionsById.has(id)){const item=sectionsById.get(id);return {...item,title:sectionTitle(item),...(item.missing?{missing:copyLabel('features.section.'+id+'.missing',item.missing)}:{})};}
      if(typeof id!=='string'||!id.startsWith('page-'))return null;
      const page=catalog().find(item=>id==='page-'+item.route);
      return page?{id,route:page.route,title:pageTitle(page),target:'.page-heading'}:null;
    }
    function commands(mode='general') {
      const role=roleOf(mode);
      return catalog().flatMap(page=>{
        const category=groupLabel(categories.find(row=>row.id===page.category)||{id:page.category,label:page.category});
        const common={route:page.route,category,categoryId:page.category,recommended:page.roles.includes(role)};
        return [{...common,id:'route:'+page.route,featureId:'page-'+page.route,label:pageTitle(page),terms:[...labels('route.'+page.route+'.title',page.title),...labels('route.'+page.route+'.description',page.description),...(page.keywords||[])]},
          ...page.sections.map(item=>({...common,id:'feature:'+item.id,featureId:item.id,label:sectionTitle(item),terms:sectionWords(item)}))];
      });
    }
    // Translated name of a feature category, for callers that group commands by categoryId.
    function categoryLabel(id) {
      const row=categories.find(item=>item.id===id);
      return row?groupLabel(row):null;
    }
    function searchCommands(value='',mode='general') {
      const tokens=normalize(typeof value==='string'?value.slice(0,160):'').split(' ').filter(Boolean);
      return commands(mode).filter(item=>tokens.every(token=>matches(normalize([item.label,item.id,item.route,item.category,...item.terms].join('\0')),token)))
        .sort((a,b)=>Number(b.recommended)-Number(a.recommended));
    }
    function search(value=query,mode='general',selected=category) {
      const tokens=normalize(typeof value==='string'?value.slice(0,160):'').split(' ').filter(Boolean),role=roleOf(mode);
      return catalog().filter(item=>selected==='all'||item.category===selected).filter(item=>{
        const content=words({...item,keywords:[...labels('route.'+item.route+'.title',item.title),...labels('route.'+item.route+'.description',item.description),...labels('features.engine.'+(Object.hasOwn(engineIds,item.engine)?item.engine:'unknown'),engineIds[item.engine]||item.engine),...(item.keywords||[]),...item.sections.flatMap(sectionWords)]});
        return tokens.every(token=>matches(content,token));
      }).map(item=>({...item,matchingSections:tokens.length?item.sections.filter(section=>tokens.every(token=>matches(words({...section,keywords:sectionWords(section)}),token))):item.sections})).sort((a,b)=>Number(b.roles.includes(role))-Number(a.roles.includes(role)));
    }
    function featureLink(id,title,className='') {
      const item=resolve(id);if(!item)return '';
      return '<a href="#'+item.route+'" data-feature-open="'+esc(id)+'"'+(className?' class="'+className+'"':'')+'>'+esc(title||item.title)+'</a>';
    }
    function render(mode='general') {
      const role=roleOf(mode),rows=search(query,role,category);
      let html='<div class="page-heading feature-heading" data-key="heading"><div><span class="eyebrow">'+esc(copyLabel('features.eyebrow',"Browse"))+'</span><h1>'+esc(copyLabel('route.features.title',"Feature library"))+'</h1><p>'+esc(copyLabel('features.intro',"Search for a screen or setting and go straight to it."))+'</p></div></div>';
      html+='<section class="feature-hub" aria-labelledby="feature-hub-title"><div class="feature-hub-search"><h2 id="feature-hub-title">'+esc(copyLabel('features.question',"Find a feature"))+'</h2><label for="feature-hub-query">'+esc(copyLabel('features.search',"Search features"))+'</label><input id="feature-hub-query" type="search" data-feature-query value="'+esc(query)+'" maxlength="160" placeholder="'+esc(copyLabel('features.search_example',"Try: USB camera, screen capture, OCR, local LLM"))+'" autocomplete="off" aria-describedby="feature-hub-count"><p class="field-help">'+esc(copyLabel('features.navigation_only',"Links open a screen. Review before running or installing anything."))+'</p></div>';
      html+='<nav class="feature-categories" aria-label="'+esc(copyLabel('features.categories',"Feature categories"))+'">'+[{id:'all',label:copyLabel('features.all',"All")},...categories].map(row=>'<button type="button" data-feature-category="'+row.id+'" aria-pressed="'+(category===row.id)+'">'+esc(row.id==='all'?row.label:groupLabel(row))+'</button>').join('')+'</nav><p id="feature-hub-count" class="feature-count" role="status">'+esc(copyLabel(query?'features.matches':'features.available',query?sourceCopy("features.matches","Matching features: {count}."):sourceCopy("features.available","Features available: {count}."),{count:rows.length}))+'</p>';
      if(!rows.length)html+='<div class="feature-empty"><h2>'+esc(copyLabel('features.empty_title',"No matching features"))+'</h2><p>'+esc(copyLabel('features.empty_help',"Try a shorter search or select “All”. For example: screen, model, results."))+'</p></div>';
      html+='<div class="feature-groups">'+categories.map(group=>{
        const entries=rows.filter(item=>item.category===group.id);if(!entries.length)return '';
        return '<section class="feature-group" aria-labelledby="feature-group-'+group.id+'"><h2 id="feature-group-'+group.id+'">'+esc(groupLabel(group))+'</h2><div class="feature-grid">'+entries.map(item=>{
          const shortcuts=item.matchingSections.length?item.matchingSections:item.sections,title=pageTitle(item);
          return '<article class="feature-card" data-feature-card="'+esc(item.route)+'"><div class="feature-card-meta"><span class="feature-engine">'+esc(engineLabel(item))+'</span>'+(item.roles.includes(role)&&item.roles.length<4?'<span class="feature-recommended">'+esc(copyLabel('features.recommended',"Recommended for this layout"))+'</span>':'')+'</div><h3>'+featureLink('page-'+item.route,title,'feature-main-link')+'</h3><p>'+esc(pageDescription(item))+'</p>'+(shortcuts.length?'<nav class="feature-shortcuts" aria-label="'+esc(copyLabel('features.shortcuts',"{title} shortcuts",{title}))+'">'+shortcuts.map(section=>featureLink(section.id,sectionTitle(section))).join('')+'</nav>':'')+'</article>';
        }).join('')+'</div></section>';
      }).join('')+'</div><p class="feature-scope-note">'+esc(copyLabel('features.scope',"Common analysis and device search use separate run records and model settings. Availability depends on the server, models and input."))+'</p></section>';
      return html;
    }
    const related={
      home:['photo-input','llm-setup','preparation-status','page-connections'],
      'photo-tasks':['task-model-library','reference-example','llm-setup','photo-run'],
      activity:['photo-results','app-capture','page-search','page-monitor'],
      'analysis-results':['photo-input','reference-example','page-experiments','page-results'],
      references:['photo-request','identity-settings','task-model-library'],
      identity:['reference-example','photo-request','llm-setup'],
      connections:['preparation-status','llm-setup','photo-input','device-request'],
      preparation:['task-model-library','local-llm-install','photo-input'],
      'task-models':['preparation-status','photo-request','model-discovery'],
      settings:['llm-setup','local-llm-install','sllm-policy','page-connections'],
      models:['task-model-library','device-chain','configuration-stages','device-request'],
      chain:['page-models','configuration-stages','device-request','page-monitor'],
      configuration:['page-models','device-chain','page-search','page-monitor'],
      progress:['page-models','device-chain','page-search','page-monitor'],
      search:['device-request','configuration-stages','page-monitor','page-results'],
      monitor:['page-search','page-results','photo-run','server-tool-monitor'],
      results:['page-search','page-experiments','photo-results','server-tool-review'],
      domains:['device-request','page-models','device-chain'],
      'task-documents':['photo-results','photo-request','llm-setup','page-experiments'],
      experiments:['photo-results','page-results','task-documents','page-models'],
      tasks:['photo-run','device-request','server-tool-logs'],
      operations:['compatibility','server-tool-monitor','server-tool-device'],
      tools:['page-connections','page-operations','task-documents','photo-input']
    };
    function context(route) {
      if(!Object.hasOwn(related,route))return '';
      const items=related[route].map(resolve).filter(Boolean);
      if(!items.length)return '';
      const engines=new Set(items.map(item=>catalog().find(page=>page.route===item.route)?.engine));
      const mixed=engines.has('analysis')&&engines.has('device');
      return '<details class="feature-context" data-key="feature-related-'+esc(route)+'" data-preserve-open><summary><strong>'+esc(copyLabel('features.related',"Related features"))+'</strong><span>'+esc(copyLabel('features.related_optional',"Optional: related settings and results"))+'</span></summary><nav aria-label="'+esc(copyLabel('features.related',"Related features"))+'"><p>'+esc(copyLabel(mixed?'features.related_mixed':'features.related_help',mixed?sourceCopy("features.related_mixed","Common analysis and device search run separately."):sourceCopy("features.related_help","Jump to related settings or results.")))+'</p><div class="feature-context-links">'+items.map(item=>featureLink(item.id,item.title)).join('')+'</div><a href="#features" class="feature-context-all">'+esc(copyLabel('features.view_all',"View all features"))+'</a></nav></details>';
    }
    function open(id) {
      const item=resolve(id);if(!item||disposed)return false;
      navigationVersion++;
      if(focusFrame!==null)env.cancelAnimationFrame?.(focusFrame);
      focusFrame=null;pending=item;
      const hash='#'+item.route;
      if(env.location?.hash!==hash&&env.location)env.location.hash=hash;
      else binding?.onChange();
      return true;
    }
    function notice(item,message) {
      const fallback=resolve(item.fallback);
      env.EfantasActionNotice?.show?.({message:message||item.missing||copyLabel('features.missing',"This item is not available yet. Check the server connection and the earlier input or request."),key:'feature:'+item.id,...(fallback?{actionLabel:fallback.title,onAction:()=>open(fallback.id)}:{})});
    }
    function afterRender(route,photoTasks) {
      if(!pending||pending.route!==route||disposed)return false;
      const item=pending;pending=null; // A controller redraw must not repeat navigation.
      if(item.section&&photoTasks) {
        const state=photoTasks.snapshot?.()||{},guard=env.EfantasPhotoTasks?.photoActionBlock?.(state.state||{},state.draft||{},'compose-step',stageNames[item.section],state.planOverrides||{});
        if(guard){
          const fallback={'#photo-input':'photo-input','#photo-request':'photo-request','#photo-confirm':'photo-confirm','#connections':'page-connections','#settings':'llm-setup'}[guard.selector||guard.target];
          notice(fallback?{...item,fallback}:item,guard.message);return false;
        }
        if(item.live&&state.state?.capabilities?.sessions!==true&&!state.state?.capabilities?.sessions){
          notice({...item,fallback:'page-connections'},copyLabel('features.live_missing',"Live input is not available on this server yet. Check the connection and setup, or choose a photo or video file."));return false;
        }
        if(item.live&&state.draft?.inputMode!=='live')photoTasks.action?.('input-mode','live');
        photoTasks.revealSection?.(item.section);
      }
      const main=env.document?.querySelector?.('#main');
      let node=main?.querySelector?.(item.target);
      if(item.route==='settings'&&node){env.EfantasAppSettings?.reveal?.(node);node=main?.querySelector?.(item.target);}
      if(!node||node.hidden){notice(item);return false;}
      for(let current=node;current&&current!==main;current=current.parentElement)if(current.tagName==='DETAILS')current.open=true;
      const version=navigationVersion;
      let visibilityFrames=0;
      const focus=()=>{
        if(disposed||version!==navigationVersion||env.location?.hash!=='#'+route)return;
        focusFrame=null;
        const target=env.document?.querySelector?.('#main')?.querySelector?.(item.target);
        if(!target||target.hidden)return;
        // A newly created Dockview panel stays visibility:hidden until its
        // content is mounted. A focus call at that point is silently ignored.
        // Wait only for this navigation, and never take focus from a control
        // the user has reached while the panel was becoming visible.
        const active=env.document?.activeElement;
        if(active&&active!==main&&active!==target&&main?.contains?.(active))return;
        if(env.getComputedStyle?.(target)?.visibility==='hidden'){
          if(++visibilityFrames<=12&&env.requestAnimationFrame)focusFrame=env.requestAnimationFrame(focus);
          return;
        }
        if(env.EfantasPaneNavigation?.reveal){
          if(!target.hasAttribute?.('tabindex')&&!target.matches?.('input,select,textarea,button,a[href]'))target.setAttribute?.('tabindex','-1');
          env.EfantasPaneNavigation.reveal(target,{block:'start'});target.focus?.({preventScroll:true});return;
        }
        if(env.EfantasActionNotice?.reveal?.(item.target))return;
        if(!target.hasAttribute?.('tabindex')&&!target.matches?.('input,select,textarea,button,a[href]'))target.setAttribute?.('tabindex','-1');
        target.scrollIntoView?.({block:'start',behavior:'auto'});target.focus?.({preventScroll:true});
      };
      // The shell restores route scroll/focus after render. Move to the requested
      // item once that restoration finishes, without following background polls.
      if(env.requestAnimationFrame)focusFrame=env.requestAnimationFrame(focus);
      else focus();
      return true;
    }
    function bind(onChange) {
      disposed=false;
      if(binding){binding.onChange=typeof onChange==='function'?onChange:()=>{};return;}
      const document=env.document;if(!document?.addEventListener)return;
      binding={onChange:typeof onChange==='function'?onChange:()=>{}};
      binding.input=event=>{if(!event.target.matches?.('[data-feature-query]'))return;query=String(event.target.value||'').slice(0,160);if(!event.isComposing)binding?.onChange();};
      binding.click=event=>{
        const control=event.target.closest?.('[data-feature-category],[data-feature-open]');if(!control)return;
        if(control.hasAttribute('data-feature-category')){const selected=control.getAttribute('data-feature-category');if(selected!=='all'&&!categories.some(row=>row.id===selected))return;category=selected;binding?.onChange();return;}
        event.preventDefault();open(control.getAttribute('data-feature-open'));
      };
      document.addEventListener('input',binding.input);document.addEventListener('compositionend',binding.input);document.addEventListener('click',binding.click);
    }
    function destroy() {
      disposed=true;pending=null;navigationVersion++;
      if(focusFrame!==null)env.cancelAnimationFrame?.(focusFrame);focusFrame=null;
      if(binding){env.document?.removeEventListener?.('input',binding.input);env.document?.removeEventListener?.('compositionend',binding.input);env.document?.removeEventListener?.('click',binding.click);binding=null;}
    }
    return {render,context,bind,afterRender,destroy,catalog,search,resolve,commands,searchCommands,categoryLabel,open};
  }
  const api=create(root);api.create=create;api.categories=categories.map(row=>({...row}));
  root.EfantasFeatureHub=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
