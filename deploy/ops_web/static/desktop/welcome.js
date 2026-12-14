/* Disconnected app home: no sample results, server queries, or saved-profile auto-connect. */
(function(root) {
  'use strict';
  function createProvider() {
    const snapshot = () => ({connected:false, scenario:'unconnected', cameras:[], events:[], task:null});
    return {snapshot, subscribe(listener) { listener(snapshot()); return ()=>{}; }, destroy() {}};
  }
  const tr=(key,fallback)=>root.EfantasLocale?.t?.('welcome.'+key,{},fallback)??fallback;
  function render(route) {
    const home = route === 'home';
    return `<div class="page-heading"><div><span class="eyebrow">${tr('eyebrow',"Getting started with Efantas")}</span><h1>${home?tr('title_home',"Choose what to find out"):tr('title_other',"Connect a device first")}</h1><p>${home?tr('lead_home',"Choose a device and a video, then describe what to find."):tr('lead_other',"Connect to a server to see analysis status and results.")}</p></div></div>
      ${root.EfantasLLMSetup?.render()||''}
      <section class="panel setup-panel welcome-start"><h2>${tr('where_title',"Choose analysis device")}</h2><p>${tr('where_body',"Start by choosing a device. The app finds the address and port for you.")}</p>${root.EfantasConnections.startCards()}<p class="settings-note">${tr('auto_find',"The app finds installed connections and previous settings automatically.")}</p></section>
      <section class="panel app-settings-card"><h2>${tr('explore_title',"Look around before connecting")}</h2><p>${tr('explore_body',"Explore the sample screens, or set up term help and the display size.")}</p><div class="welcome-actions"><button class="button secondary-button" data-connection-action="preview">${tr('preview',"Explore sample screens")}</button><a class="button secondary-button" href="#settings">${tr('app_settings',"App settings")}</a></div><p class="settings-note">${tr('sample_note',"Sample screens use example data only.")}</p></section>`;
  }
  function decorate() {
    document.querySelector('.sample-tag').textContent=tr('badge',"Not connected");
    const status=document.querySelector('.workspace-status');status.innerHTML='<span class="status-dot off"></span><div></div>';
    status.querySelector('div').append(tr('status',"No server connected"),Object.assign(document.createElement('small'),{textContent:tr('status_hint',"Choose where to analyze in Device connection")}));
    const label=document.querySelector('#connection-label');label.innerHTML='<i class="status-dot off"></i>';label.append(tr('toolbar',"Not connected"));
    if(!Object.hasOwn(root.EfantasWorkspace.photoViews,root.location.hash.slice(1)))document.querySelector('#footer-status').textContent=tr('footer',"App ready");
    document.querySelector('#footer-detail').textContent=tr('footer_detail',"No server or device connected");
    document.querySelector('#nav-count').hidden=true;
    document.querySelector('#preview-settings>span:last-child').textContent=tr('preview',"Explore sample screens");
    if(!Object.hasOwn(root.EfantasWorkspace.photoViews,root.location.hash.slice(1))){
      const progress=document.querySelector('#workflow-progress');progress.innerHTML='<div class="welcome-progress"><strong></strong><span></span></div>';
      progress.querySelector('strong').textContent=tr('progress_title',"Not connected");progress.querySelector('span').textContent=tr('progress_body',"Progress appears here after you connect a device.");
    }
  }
  root.EfantasWelcome={createProvider,render,decorate};
})(globalThis);
