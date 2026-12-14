'use strict';
// Analysis page clarity: the short task-status bar with its refresh icon, the prepared live-capture input
// marked as selected, and the local model cards' primary action and current interpretation LLM badge.
const koFixtures=require('./fixtures/ko/analysis_clarity.test.json');
const locale=require('./fixtures/locale_harness.cjs').install();
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const photo=require('../../deploy/ops_web/static/desktop/photo-tasks.js');
const llm=require('../../deploy/ops_web/static/desktop/local-llm.js');
const desktop=path.join(__dirname,'../../deploy/ops_web/static/desktop');
const responses=JSON.parse(fs.readFileSync(path.join(__dirname,'../../deploy/pc_tools/tasks/fixtures/ko/v1_responses.json'),'utf8')).responses;
const data=name=>structuredClone(responses[name].body.data);
const t=key=>locale.t(key);
const esc=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
test.afterEach(()=>{locale.setLanguage('ko');delete globalThis.EfantasAppCapture;});

function photoHarness(state){
  const calls=[],bridge={};
  for(const method of ['refresh','captureSession','selectSessionInput','loadSessionPreview','stopSession','watch'])bridge[method]=(...args)=>calls.push([method,...args]);
  const controller=photo.create(bridge);controller.accept(state);
  return {controller,calls};
}
const ready=(extra={})=>({connection:'ready',supported:true,can_write:true,busy:false,input:data('inputs.register_path').input,...extra});
const statusBar=html=>html.match(/<aside class="pt-status pt-connection-summary" role="status">[\s\S]*?<\/aside>/)?.[0]||'';
const refreshButton=bar=>bar.match(/<button[^>]*data-photo-action="refresh"[^>]*>[\s\S]*?<\/button>/)?.[0]||'';

test('the task status bar is a short title with the refresh icon at its right end, in Korean and English',()=>{
  const h=photoHarness(ready());
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    for(const [role,view] of [['general','compose'],['beginner','compose'],['developer','activity'],['researcher','results']]){
      const bar=statusBar(h.controller.render(role,view)),refresh=refreshButton(bar),title=language==='ko'?koFixtures.status.title:'Task status',name=language==='ko'?koFixtures.status.refresh:'Refresh task status';
      assert.ok(bar.startsWith('<aside class="pt-status pt-connection-summary" role="status"><strong class="pt-status-title">'+esc(title)+'</strong>'),language+' '+view);
      assert.ok(bar.endsWith(refresh+'</aside>'),'refresh is the last control of the bar: '+language+' '+view);
      assert.match(refresh,/^<button type="button" class="pt-icon-button pt-status-refresh" data-photo-action="refresh"/);
      assert.ok(refresh.includes(' aria-label="'+esc(name)+'"')&&refresh.includes(' title="'+esc(name)+'"'),'accessible name and tooltip: '+language);
      assert.match(refresh,/<svg [^>]*aria-hidden="true"[^>]*>[\s\S]*<\/svg><\/button>$/);
      assert.equal(refresh.replace(/<svg[\s\S]*<\/svg>/,'').replace(/<[^>]+>/g,''),'','the icon button has no visible text');
      assert.doesNotMatch(refresh,/ disabled/);
      assert.ok(!bar.includes(koFixtures.status.old_sentence)&&!bar.includes('Task status from the connected server.'),'the long sentence is gone');
    }
  }
  locale.setLanguage('ko');
  const compose=statusBar(h.controller.render('general','compose'));
  assert.doesNotMatch(compose,/pt-button-row/,'no empty link row when there is nothing to link');
  assert.match(statusBar(h.controller.render('general','activity')),/<div class="pt-button-row"><a class="pt-view-link" href="#photo-tasks">/);
  h.controller.action('refresh');assert.deepEqual(h.calls,[['refresh']]);
});

test('the status bar keeps connect, unsupported, checking, blocker, read-only and server messages and disables refresh when it cannot run',()=>{
  const bar=(state,role='general',view='compose')=>statusBar(photoHarness(state).controller.render(role,view));
  const unavailable=bar({connection:'unavailable'});
  assert.ok(unavailable.includes(esc(t('analysis.status.connect_note')))&&unavailable.includes('<a href="#connections">'+esc(t('analysis.status.connect'))+'</a>'));
  assert.match(refreshButton(unavailable),/ disabled>/);
  assert.ok(bar(ready({supported:false})).includes(esc(t('analysis.status.unsupported'))));
  assert.ok(bar(ready({connection:'checking'})).includes(esc(t('analysis.status.checking'))));
  assert.ok(bar(ready({mutation_blocker:'Fixture blocker from the server.'})).includes('<p class="pt-unknown">Fixture blocker from the server.</p>'));
  assert.ok(bar(ready({can_write:false})).includes(esc(t('analysis.status.readonly'))));
  assert.ok(bar(ready({message:'Fixture status from the native host.'})).includes('<p>Fixture status from the native host.</p>'));
  assert.match(refreshButton(bar(ready({busy:true}))),/ disabled>/);
  const pending=bar(ready({pending_command:{kind:'start',command_id:'fixture-command',uncertain:true}}),'general','compose');
  assert.ok(pending.includes('href="#activity"')||pending.includes(esc(t('analysis.status.pending'))),'the pending-command link stays');
  const developer=bar(ready({server_instance_id:'fixture-server'}),'developer','compose');
  assert.match(developer,/<details data-photo-disclosure="server-identity"[\s\S]*fixture-server[\s\S]*<\/details><button type="button" class="pt-icon-button pt-status-refresh"/);
});

test('the status bar CSS puts the refresh icon at the right end, above an opened details row',()=>{
  const css=fs.readFileSync(path.join(desktop,'photo-tasks.css'),'utf8');
  assert.match(css,/\.photo-tasks\.pt-focused-view \.pt-connection-summary > button\.pt-status-refresh \{ order: 1; margin: 0 0 0 auto; \}/);
  assert.match(css,/\.pt-connection-summary > details\[open\] \{ order: 2; \}/);
  const icon=css.match(/\.photo-tasks\.pt-focused-view \.pt-connection-summary > button\.pt-icon-button \{([^}]*)\}/)?.[1]||'';
  assert.match(icon,/width: 34px; height: 34px;/);
  assert.doesNotMatch(icon,/margin/,'the icon size rule must not reset the auto margin that keeps refresh at the right end');
});

const session=data('sessions.start_camera').session;
const clip=data('inputs.session_clip').input;
const live={input_id:session.input_id,kind:'camera',name:session.label,origin:'session',session_id:session.session_id};
const sessionState=(input,extra={})=>ready({capabilities:{sessions:{kinds:['screen','camera'],screen_modes:['full','window','region']}},session_sources:data('sessions.sources'),session,input,server_instance_id:session.server_instance_id,...extra});
const choiceButtons=(html,action)=>[...html.matchAll(new RegExp('<button type="button" data-photo-action="'+action+'"[^>]*>[\\s\\S]*?</button>','g'))].map(m=>m[0]);
const draft=()=>photoHarness(ready()).controller.snapshot().draft;
function choices(html){
  const clipButtons=choiceButtons(html,'session-clip'),liveButtons=choiceButtons(html,'session-live');
  assert.ok(clipButtons.length&&clipButtons.length===liveButtons.length,'both choices are rendered');
  for(const node of [...clipButtons,...liveButtons])assert.match(node,/ class="pt-prepared-choice" aria-pressed="(true|false)"/);
  const pressed=list=>list.map(node=>/aria-pressed="true"/.test(node));
  const marked=list=>list.map(node=>/<span class="pt-choice-mark" aria-hidden="true">[^<]+<\/span><\/button>$/.test(node));
  const clipPressed=pressed(clipButtons),livePressed=pressed(liveButtons);
  assert.deepEqual(marked(clipButtons),clipPressed,'the visible mark follows aria-pressed');assert.deepEqual(marked(liveButtons),livePressed);
  const all=(list,value)=>list.every(item=>item===value);
  return all(clipPressed,true)?'clip':all(livePressed,true)?'live':all(clipPressed,false)&&all(livePressed,false)?'':'mixed';
}

test('prepared session input is read from the analysis input and the current session',()=>{
  assert.equal(photo.preparedSessionInput({session,input:clip}),'clip');
  assert.equal(photo.preparedSessionInput({session,input:live}),'live');
  assert.equal(photo.preparedSessionInput({session,input:{...live,kind:'screen'}}),'live');
  for(const input of [null,data('inputs.register_path').input,{...clip,origin:'upload'},{...clip,source:{...clip.source,session_id:'sess_other'}},{...live,input_id:'in_other'},{...live,session_id:'sess_other'},{...live,kind:'video'}])
    assert.equal(photo.preparedSessionInput({session,input}),'',JSON.stringify(input&&{kind:input.kind,origin:input.origin}));
  assert.equal(photo.preparedSessionInput({session:null,input:clip}),'');
});

test('neither choice is selected before preparing; the prepared one is pressed and marked in both capture panels',()=>{
  for(const appCapture of [false,true]){
    if(appCapture)globalThis.EfantasAppCapture={render:()=>''};else delete globalThis.EfantasAppCapture;
    const render=input=>photo.renderSessions(sessionState(input),draft(),false,'general');
    assert.equal(choices(render(data('inputs.register_path').input)),'',appCapture+' before preparing');
    assert.equal(choices(render(null)),'');
    assert.equal(choices(render(clip)),'clip');
    assert.equal(choices(render(live)),'live');
    assert.equal(choices(render({...clip,source:{...clip.source,session_id:'sess_other'}})),'','a clip of another session is not this choice');
    const html=render(clip);
    assert.ok(html.includes('<span class="pt-choice-mark" aria-hidden="true">'+esc(koFixtures.session.selected)+'</span></button>'));
    assert.ok(choiceButtons(html,'session-clip').every(node=>/data-photo-action="session-clip"[^>]* class="pt-prepared-choice" aria-pressed="true">/.test(node)));
  }
  globalThis.EfantasAppCapture={render:()=>''};
  const html=photo.renderSessions(sessionState(clip),draft(),false,'general');
  assert.ok(choiceButtons(html,'session-clip')[0].startsWith('<button type="button" data-photo-action="session-clip" class="pt-prepared-choice" aria-pressed="true">'+esc(koFixtures.session.clip)+'<span'));
  assert.ok(choiceButtons(html,'session-live')[0].startsWith('<button type="button" data-photo-action="session-live" class="pt-prepared-choice" aria-pressed="false">'+esc(koFixtures.session.live)+'</button>'));
  locale.setLanguage('en');
  assert.ok(photo.renderSessions(sessionState(live),draft(),false,'general').includes('<span class="pt-choice-mark" aria-hidden="true">Selected</span></button>'));
});

test('changing the prepared input moves the mark, and the choices still send the same commands',()=>{
  const h=photoHarness(sessionState(data('inputs.register_path').input));
  h.controller.action('input-mode','live');
  assert.equal(choices(h.controller.render('general','compose')),'');
  h.controller.setDraft('sessionClip','3');h.controller.action('session-clip');
  h.controller.setDraft('sessionDuration','30');h.controller.action('session-live');
  assert.deepEqual(h.calls.map(call=>call[0]),['captureSession','selectSessionInput']);assert.deepEqual(JSON.parse(h.calls[0][1]),{clip_s:3});
  h.controller.accept(sessionState(clip));assert.equal(choices(h.controller.render('general','compose')),'clip');
  h.controller.accept(sessionState(live));assert.equal(choices(h.controller.render('general','compose')),'live');
  h.controller.accept(sessionState(clip));assert.equal(choices(h.controller.render('general','compose')),'clip');
  h.controller.accept(sessionState(null));assert.equal(choices(h.controller.render('general','compose')),'');
  assert.equal(choices(h.controller.render('api','all')),'','the full view uses the same choice buttons');
});

const fit={verdict:'gpu',disk_ok:true,label:'Fixture fit',disk_need_mb:3000,need_vram_mb:2500,need_ram_mb:3500,cv_reserve_mb:1000};
const card=(id,patch={})=>({id,title:'Fixture '+id,hf_id:'fixture/'+id,file:id+'.gguf',size_mb:2000,license:'Apache-2.0',quant:'Q4',installed:false,active:false,fit:{...fit},measured:null,vision:{supported:true,installed:false,size_mb:100,file:'mmproj.gguf'},...patch});
const overview=(models,patch={})=>({mode:'pc_local',install_supported:true,external_llm_configured:false,server:{instance_id:'fixture-server'},hardware:{os:'linux',arch:'x64',cpu_threads:8,ram_mb:32000,ram_available_mb:24000,disk_free_mb:100000,gpus:[]},runtime:{installed:{build:'b1'},tag:'b1',variant:'cpu',download_mb:0},recommended:{id:models[0]?.id,why:'Fixture reason'},models,...patch});
function llmHarness(models,patch={}){
  const calls=[],bridge={};
  for(const method of ['refresh','install','installVision','remove','cancelInstall','acknowledgeUnknown','watch'])bridge[method]=(...args)=>calls.push([method,...args]);
  const controller=llm.create(bridge);
  controller.accept({connection:'ready',can_write:true,busy:false,unresolved:false,overview:overview(models),job:null,command:null,receipt:null,result:null,can_cancel:false,cancel_requested:false,...patch});
  return {controller,calls,state:()=>controller.snapshot()};
}
const article=(html,id)=>html.match(new RegExp('<article class="llm-local-model[^"]*" data-local-model="'+id+'">[\\s\\S]*?</article>'))?.[0]||'';
const actions=html=>html.match(/<div class="llm-local-actions">([\s\S]*?)<\/div>/)?.[1]||'';

test('the card of the current interpretation model has a clear badge; other cards do not',()=>{
  const models=[card('current',{installed:true,active:true}),card('installed',{installed:true}),card('new')],h=llmHarness(models);
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    const badge=language==='ko'?koFixtures.local_models.current:'Current interpretation LLM';
    const current=llm.renderModel(models[0],h.state());
    assert.ok(current.startsWith('<article class="llm-local-model llm-local-current" data-local-model="current"><header><h4>Fixture current</h4><div><span class="llm-local-badge current-llm">'+esc(badge)+'</span>'),language);
    assert.ok(!current.includes('>'+esc(koFixtures.local_models.old_in_use)+'<')&&!current.includes('>In use<'),'the badge replaces the old in-use badge');
    for(const other of models.slice(1)){const html=llm.renderModel(other,h.state());assert.doesNotMatch(html,/llm-local-current|current-llm/);}
    assert.ok(llm.renderModel(models[1],h.state()).includes('<span class="llm-local-badge ">'+esc(t('local_models.installed'))+'</span>'),'installed cards keep their badge');
    const catalog=h.controller.render().match(/<div class="llm-local-models">[\s\S]*<\/div><\/details>/)?.[0]||'';
    assert.equal((catalog.match(/current-llm/g)||[]).length,1,'exactly one card in the list is current');
  }
});

test('other models get an emphasized primary action that starts the existing switch flow',()=>{
  const models=[card('current',{installed:true,active:true}),card('installed',{installed:true}),card('new')],h=llmHarness(models);
  for(const language of ['ko','en']){
    locale.setLanguage(language);
    const use=language==='ko'?koFixtures.local_models.use:'Use this model for interpretation',installUse=language==='ko'?koFixtures.local_models.install_and_use:'Install and use for interpretation',reapply=language==='ko'?koFixtures.local_models.reapply:'Review reapplying this model';
    const installed=actions(llm.renderModel(models[1],h.state())),fresh=actions(llm.renderModel(models[2],h.state())),current=actions(llm.renderModel(models[0],h.state()));
    assert.ok(installed.startsWith('<button type="button" class="llm-local-primary primary-button" data-local-llm="install" data-model-id="installed">'+esc(use)+'</button>'),language+' installed');
    assert.ok(fresh.startsWith('<button type="button" class="llm-local-primary primary-button" data-local-llm="install" data-model-id="new">'+esc(installUse)+'</button>'),language+' not installed');
    assert.ok(current.startsWith('<button type="button" data-local-llm="install" data-model-id="current">'+esc(reapply)+'</button>'),language+' current keeps its review action');
    assert.doesNotMatch(current,/llm-local-primary/);
    for(const html of [installed,fresh,current])assert.equal((html.match(/data-local-llm="install"/g)||[]).length,1,'one switch action per card');
    assert.match(installed,/data-local-llm="vision"[\s\S]*data-local-llm="remove"/,'image preparation and removal stay');
  }
  h.controller.action('install','installed');h.controller.action('install','new');
  assert.deepEqual(h.calls,[['install','installed'],['install','new']],'the same native install call, which asks for confirmation first');
});

test('the primary action is disabled exactly when switching is not allowed',()=>{
  const models=[card('installed',{installed:true})];
  for(const patch of [{can_write:false},{busy:true},{unresolved:true},{connection:'error'},{job:{kind:'deploy',running:true,title:'Fixture deployment'}}]){
    const h=llmHarness(models,patch),html=actions(llm.renderModel(models[0],h.state()));
    assert.match(html,/^<button type="button" class="llm-local-primary primary-button" data-local-llm="install" data-model-id="installed" disabled>/,JSON.stringify(patch));
    h.controller.action('install','installed');assert.deepEqual(h.calls,[],JSON.stringify(patch));
  }
  for(const fitPatch of [{verdict:'too_big'},{disk_ok:false},{verdict:'unknown'}]){
    const blocked=card('installed',{installed:true,fit:{...fit,...fitPatch}}),h=llmHarness([blocked]);
    assert.match(actions(llm.renderModel(blocked,h.state())),/^<button type="button" class="llm-local-primary primary-button"[^>]* disabled>/);
  }
});

test('the local model CSS styles the badge, the current card and the primary action in both shells',()=>{
  const css=fs.readFileSync(path.join(desktop,'local-llm.css'),'utf8');
  for(const pattern of [/\.llm-local-model\.llm-local-current \{/,/\.llm-local-badge\.current-llm \{ color: #fff;/,/\.local-llm button\.llm-local-primary:not\(:disabled\) \{ color: #fff;/,/body\[data-workbench-shell=ready\] #main \.llm-local-badge\.current-llm \{[^}]*var\(--wb-brand\)/])assert.match(css,pattern);
});
