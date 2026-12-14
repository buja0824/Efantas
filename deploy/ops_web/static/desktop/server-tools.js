/* Tool catalog: native app tabs reuse the connected server's maintained screens. */
(function(root){
  'use strict';
  const uiText=(key,fallback)=>root.EfantasLocale?.t(key,{},fallback)??fallback;
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const catalog=[
  {
    "id": "offline",
    "title": "Recorded video analysis",
    "group": "Analysis",
    "roles": [
      "beginner",
      "general",
      "researcher"
    ],
    "next": "Enter a video path readable by the server or device and the conditions to find.",
    "features": [
      "Search video files",
      "Analysis progress and logs",
      "Detections by timestamp",
      "LLM analysis summary"
    ]
  },
  {
    "id": "logs",
    "title": "Logs and server LLMs",
    "group": "Analysis",
    "roles": [
      "developer",
      "researcher"
    ],
    "next": "Select a log type, camera, and search terms, then ask about the evidence.",
    "features": [
      "CV, sLLM, and LLM decisions and original chats",
      "Filter by camera, type, and content",
      "Sync device logs",
      "Chat with the server LLM using logs"
    ]
  },
  {
    "id": "review",
    "title": "Review data",
    "group": "Data",
    "roles": [
      "researcher"
    ],
    "next": "Select a collection session and segment, then label targets and relationships.",
    "features": [
      "Sessions, splits, and review progress",
      "Browse segments and keyframes",
      "Person, rider, and visibility labels",
      "Vehicle relationship labels",
      "Save review and open next segment"
    ]
  },
  {
    "id": "device",
    "title": "Advanced device and model controls",
    "group": "Development and operations",
    "roles": [
      "developer"
    ],
    "next": "Check device resources and the execution chain, then choose the controls you need.",
    "features": [
      "Start and stop sLLM",
      "Stop runner and restart agent",
      "Clear cache",
      "Device engine file list",
      "HF discovery, LLM model selection, and deployment",
      "Chain activation, default models, target types, and removal",
      "Deployment stage logs"
    ]
  },
  {
    "id": "search",
    "title": "Advanced search and local LLM settings",
    "group": "Development and operations",
    "roles": [
      "general",
      "developer"
    ],
    "next": "Review the current query interpretation and adjust requests, feedback, and report instructions.",
    "features": [
      "Natural-language search, inputs, and execution options",
      "Inspect compiled query",
      "Edit sLLM scene and report instructions",
      "Reinterpret and redeploy with feedback",
      "Event feed and reports"
    ]
  },
  {
    "id": "monitor",
    "title": "Performance history and live view",
    "group": "Observability",
    "roles": [
      "developer",
      "researcher"
    ],
    "next": "Compare live views by camera with recent device resource usage and inference performance.",
    "features": [
      "Multi-camera live views",
      "Resource trends over the last 10 minutes",
      "FPS, inference time, and frame status",
      "Device, runner, and sLLM status"
    ]
  },
  {
    "id": "dashboard",
    "title": "Server dashboard",
    "group": "Observability",
    "roles": [
      "general",
      "developer"
    ],
    "next": "View server-aggregated search and device status, today's statistics, and recent analyses together.",
    "features": [
      "Combined search and device status",
      "Today's statistics and live view",
      "Execution jobs and recent recorded-video analyses",
      "Recent events and reports"
    ]
  }
];
  const catalogCopy={"offline":{"title":"server_tools.offline","group":"menu.analysis","next":"p2.controls.server_tools.c135","features":["p2.controls.server_tools.c136","p2.controls.server_tools.c137","p2.controls.server_tools.c138","p2.controls.server_tools.c139"]},"logs":{"title":"features.section.server-tool-logs.title","group":"menu.analysis","next":"p2.controls.server_tools.c141","features":["p2.controls.server_tools.c142","p2.controls.server_tools.c143","p2.controls.server_tools.c144","p2.controls.server_tools.c145"]},"review":{"title":"features.section.server-tool-review.title","group":"p2.controls.server_tools.c147","next":"p2.controls.server_tools.c148","features":["p2.controls.server_tools.c149","p2.controls.server_tools.c150","p2.controls.server_tools.c151","p2.controls.server_tools.c152","p2.controls.server_tools.c153"]},"device":{"title":"server_tools.device","group":"p2.controls.server_tools.c155","next":"p2.controls.server_tools.c156","features":["p2.controls.server_tools.c157","p2.controls.server_tools.c158","p2.controls.server_tools.c159","p2.controls.server_tools.c160","p2.controls.server_tools.c161","p2.controls.server_tools.c162","p2.controls.server_tools.c163"]},"search":{"title":"server_tools.search","group":"p2.controls.server_tools.c155","next":"p2.controls.server_tools.c165","features":["p2.controls.server_tools.c166","p2.controls.server_tools.c167","p2.controls.server_tools.c168","p2.controls.server_tools.c169","p2.controls.server_tools.c170"]},"monitor":{"title":"features.section.server-tool-monitor.title","group":"p2.controls.server_tools.c172","next":"p2.controls.server_tools.c173","features":["p2.controls.server_tools.c174","p2.controls.server_tools.c175","p2.controls.server_tools.c176","p2.controls.server_tools.c177"]},"dashboard":{"title":"features.section.server-tool-dashboard.title","group":"p2.controls.server_tools.c172","next":"p2.controls.server_tools.c179","features":["p2.controls.server_tools.c180","p2.controls.server_tools.c181","p2.controls.server_tools.c182","p2.controls.server_tools.c183"]}};
  const shown=row=>({...row,...Object.fromEntries(['title','group','next'].map(field=>[field,uiText(catalogCopy[row.id][field],row[field])])),features:row.features.map((value,index)=>uiText(catalogCopy[row.id].features[index],value))});
  const searchCopy=row=>{const keys=catalogCopy[row.id];return ['title','group','next'].flatMap(field=>root.EfantasLocale?.searchTerms(keys[field],row[field])||[row[field]]).concat(row.features.flatMap((value,index)=>root.EfantasLocale?.searchTerms(keys.features[index],value)||[value])).join(' ').toLowerCase();};
  function groups(mode,query='') {
    const q=query.trim().toLowerCase();
    return catalog.filter(t=>!q||searchCopy(t).includes(q))
      .map(t=>({...shown(t),recommended:t.roles.includes(mode)})).sort((a,b)=>Number(b.recommended)-Number(a.recommended));
  }
  function create(bridge,redraw) {
    let state={supported:!!bridge,available:!!bridge,writable:false,open:[],message:''},query='';
    const main=document.querySelector('#main');
    const receive=raw=>{try{state=JSON.parse(raw);redraw();}catch(_){}};
    bridge?.stateChanged.connect(receive);
    const click=event=>{const button=event.target.closest('[data-server-tool]');if(button&&!button.disabled)bridge?.openTool(button.dataset.serverTool);};
    const input=event=>{if(event.target.id==='server-tools-filter'&&!event.isComposing){query=event.target.value;redraw();}};
    main.addEventListener('click',click);main.addEventListener('input',input);main.addEventListener('compositionend',input);
    function render(mode) {
      const items=groups(mode,query);
      return ("<div class=\"page-heading\"><div><span class=\"eyebrow\">"+esc(uiText("p2.controls.server_tools.c184","Server features"))+"</span><h1>"+esc(uiText("route.tools.title","Server tools"))+"</h1><p>"+esc(uiText("p2.controls.server_tools.c186","Open server-provided tools inside the app."))+"</p></div><span class=\"badge\">")+(state.available?(state.writable?uiText("p2.controls.server_tools.c187","Execution and editing enabled"):uiText("server_tools.readonly","View only")):uiText("workbench.disconnected","Connect to a server"))+'</span></div>'
        +("<section class=\"panel server-tools-intro\"><h2>"+esc(uiText("p2.controls.server_tools.c190","Start with tools for your role"))+"</h2><p>"+esc(uiText("p2.controls.server_tools.c191","Recommendations affect display order. Every role can find all tools. Common domain, model, chain, and result operations remain available in the existing app views."))+"</p>")
        +'<p>'+(state.writable?uiText("p2.controls.server_tools.c192","Execution and saving in these tools apply directly to the server. Tasks started there may continue after you close the tab."):uiText("p2.controls.server_tools.c193","To enable execution and saving, select “Server expert tools” under Connect device → Features to use."))+'</p>'
        +("<p>"+esc(uiText("p2.controls.server_tools.c194","Log chat and automatic analysis use the server's LLM settings, separately from the API settings in the right assistant panel."))+"</p>")
        +("<label for=\"server-tools-filter\">"+esc(uiText("dock.find","Find a feature"))+"</label><input id=\"server-tools-filter\" type=\"search\" value=\"")+esc(query)+("\" placeholder=\""+esc(uiText("p2.controls.server_tools.c196","Example: review, sLLM, recording, logs"))+"\"><p role=\"status\">")+esc(state.message)+'</p></section>'
        +'<div class="server-tools-grid">'+items.map(t=>'<section class="panel server-tool-card" data-key="tool-'+t.id+'"><div class="section-heading"><h2>'+esc(t.title)+'</h2><span class="badge">'+(t.recommended?uiText("p2.controls.server_tools.c197","Recommended · "):'')+esc(t.group)+'</span></div><p>'+esc(t.next)+'</p><ul>'+t.features.map(f=>'<li>'+esc(f)+'</li>').join('')+'</ul><button class="button secondary-button" data-server-tool="'+t.id+'"'+(!state.available?' disabled':'')+'>'+(state.open?.includes(t.id)?uiText("p2.controls.server_tools.c198","Go to open tab"):uiText("p2.controls.server_tools.c199","Open in app tab"))+'</button></section>').join('')+'</div>'+(items.length?'':("<p>"+esc(uiText("p2.controls.server_tools.c200","No matching features. Try another word."))+"</p>"));
    }
    return {render,refresh:()=>bridge?.refresh(),destroy(){bridge?.stateChanged.disconnect(receive);main.removeEventListener('click',click);main.removeEventListener('input',input);main.removeEventListener('compositionend',input);}};
  }
  const api={catalog,groups,create};root.EfantasServerTools=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
