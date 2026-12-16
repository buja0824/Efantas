/* The top bar's step button: where a new analysis stands, and one click to the screen of its next step.
   A problem that needs attention takes its place with a colour, an icon and words; a new one pulses three times
   (only while motion is on) and then stays marked until it is resolved or its alert is turned off.
   Navigation only: it never runs, confirms or skips a step, and turning an alert off never unblocks a control. */
(function(root){
  'use strict';
  const ORDER=['connect','llm','input','request','interpret','review-task','plan','prepare','review-plan','run','results'];
  // A connection without analysis permission adds a step right after the connection, listed only while it is the next step.
  const WITH_PERMISSION=['connect','permission',...ORDER.slice(1)];
  const OPTIONAL=new Set(['llm']);
  const ICONS={error:'⛔',warning:'⚠',step:'→',waiting:'⏳',done:'✓',now:'▶',todo:'○',optional:'☆',unknown:'·'};
  const PROBLEM_KEYS={analysis_error:'analysis_error',run_error:'run_error',uncertain:'uncertain',connection:'check_connection',preparation:'check_preparation',preparation_error:'preparation_error'};
  const PROBLEM_NAMES={analysis_error:"Analysis request error",run_error:"Run error",uncertain:"Command outcome needs review",connection:"Check analysis server connection",preparation:"Model preparation required",preparation_error:"Model preparation error"};
  const STATE_NAMES={done:"done",now:"Next step",todo:"not yet",optional:"not set up yet",unknown:"unknown"};
  // The menu's controls, by the attribute that names each one; a rewrite gives focus back to the same control.
  const CONTROLS=['data-step-go','data-step-open','data-step-mute','data-step-unmute','data-guide-toggle','data-guide-ask'];
  const tr=(key,fallback,values={})=>root.EfantasLocale?.t(key,values,fallback)??String(fallback).replace(/\{([a-zA-Z0-9_]+)\}/g,(all,name)=>Object.hasOwn(values,name)?String(values[name]):all);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const muted=new Set();      // alerts turned off for this run of the app only; never saved
  const announced=new Set();  // problems already shown once as a one-line notice
  let lastStep=null,lastAttention='',menuOpen=false,menuShown='',scheduled=false,installed=false,view=null;

  // A command whose outcome is unknown also carries its command id (ref), so each such command is an alert of its own.
  const problemKey=p=>[p?.severity,p?.code,p?.detail||''].concat(p?.ref?[p.ref]:[]).join(':');
  const problemName=p=>tr('dock.'+(PROBLEM_KEYS[p.code]||p.code),PROBLEM_NAMES[p.code]||String(p.code||''));
  function stepTitle(step){
    if(step==='waiting')return tr('step_button.waiting',"Waiting for the outcome");
    return root.EfantasAssistantGuide?.title?.(step)||step;
  }
  // Pure: the button and menu model from the guide's next step, the chat setting and the observed problems.
  function model(input,mutedKeys=muted){
    const step=typeof input?.step==='string'?input.step:null,order=step==='permission'?WITH_PERMISSION:ORDER,index=order.indexOf(step);
    const steps=order.map((id,i)=>({id,optional:OPTIONAL.has(id),
      state:OPTIONAL.has(id)?(input?.chat?'done':'optional'):index<0?'unknown':i<index?'done':i===index?'now':'todo'}));
    const open=(Array.isArray(input?.problems)?input.problems:[]).filter(p=>p&&['error','warning'].includes(p.severity));
    const live=open.filter(p=>!mutedKeys.has(problemKey(p)));
    const attention=live.find(p=>p.severity==='error')||live[0]||null;
    const done=steps.filter(s=>s.state==='done'&&!s.optional);
    return {step,current:done.length?done[done.length-1].id:null,steps,attention,attentionKey:attention?problemKey(attention):'',
            open:open.length,mutedCount:open.length-live.length};
  }
  function observe(){
    const app=root.EfantasDesktop,guide=root.EfantasAssistantGuide,photo=app?.photoTasks;
    const chat=root.EfantasLLMSetup?.snapshot?.()?.routing?.chat?.configured===true;
    const light=photo?.assistantSnapshot?.();
    const status=root.EfantasWorkbenchStatus?.collect?.({photo:light?.state,preparation:app?.firstSetup?.snapshot?.(),
      server:app?.provider?.snapshot?.(),connection:root.EfantasConnections?.snapshot?.(),llm:root.EfantasLLMSetup?.snapshot?.(),origin:root.EfantasHost?.origin});
    // The chat LLM is a recommended step, so the button follows the analysis steps and the menu marks it separately.
    // next() reads the live state. Only the request text needs the full snapshot, a copy of the whole state with its
    // images, so that copy is made only when next() reads the text (before a task exists or while the request is edited).
    let full=null;
    const draft={changed:light?.draft?.changed,warningReviewRequired:light?.draft?.warningReviewRequired,
      get requestText(){full=full||photo.snapshot?.()||{};return full.draft?.requestText;}};
    const step=photo&&guide?.next?guide.next(light?{state:light.state,draft}:photo.snapshot?.(),true):null;
    return {step,chat,problems:status?.problems||[]};
  }
  function open(target){
    if(!target)return;
    const shell=root.EfantasWorkbenchShell;
    if(shell?.snapshot?.().ready&&typeof shell.open==='function')shell.open(target);
    else root.location.hash=target;
  }
  function go(){
    if(!view)return;
    if(view.attention){open(view.attention.target);return;}
    if(view.step==='waiting'){open('activity');return;}
    if(view.step)root.EfantasAssistantGuide?.reveal?.(view.step);
  }
  // A disclosure of plain buttons (Tab moves through them), not an application menu with arrow-key roles.
  function menuHTML(){
    const rows=view.steps.map(s=>'<li><button type="button" data-step-go="'+esc(s.id)+'" data-step-state="'+s.state+'"><span aria-hidden="true">'+ICONS[s.state]+'</span> '+esc(stepTitle(s.id))+
      (s.optional?' <small>'+esc(tr('step_button.recommended',"Recommended"))+'</small>':'')+'<span class="sr-only"> '+esc(tr('step_button.state_'+s.state,STATE_NAMES[s.state]))+'</span></button></li>').join('');
    const attention=view.attention?'<div class="step-menu-attention" data-severity="'+view.attention.severity+'"><strong><span aria-hidden="true">'+ICONS[view.attention.severity]+'</span> '+
      esc(view.attention.severity==='error'?tr('step_button.error',"Error"):tr('step_button.warning',"Needs attention"))+': '+esc(problemName(view.attention))+'</strong>'+
      (view.attention.detail?'<p>'+esc(String(view.attention.detail).slice(0,300))+'</p>':'')+
      '<div><button type="button" class="button secondary-button" data-step-open>'+esc(tr('dock.open_item',"Open item"))+'</button><button type="button" class="button secondary-button" data-step-mute>'+esc(tr('step_button.mute',"Turn off this alert"))+'</button></div>'+
      '<p class="step-menu-note">'+esc(tr('step_button.mute_note',"Turning the alert off only stops the highlight until the app closes. The problem itself and any check it needs stay as they are."))+'</p></div>':'';
    const restore=view.mutedCount?'<button type="button" class="button secondary-button" data-step-unmute>'+esc(tr('step_button.unmute',"Show turned-off alerts again ({count})",{count:view.mutedCount}))+'</button>':'';
    const guideOn=root.EfantasAssistantGuide?.enabled?.()===true;
    return attention+'<p class="step-menu-heading">'+esc(tr('step_button.steps',"Steps of a new analysis"))+'</p><ol class="step-menu-steps">'+rows+'</ol>'+
      '<div class="step-menu-actions"><button type="button" class="button secondary-button" data-guide-toggle>'+esc(guideOn?tr('step_button.guide_close',"Close the step guide"):tr('step_button.guide_open',"Show the step guide"))+'</button>'+
      '<button type="button" class="button secondary-button" data-guide-ask>'+esc(tr('assistant_path.ask',"Ask the LLM about this step"))+'</button>'+restore+'</div>';
  }
  function setMenu(value){
    const doc=root.document,menu=doc.getElementById('step-menu'),toggle=doc.getElementById('step-menu-toggle');
    if(!menu||!toggle)return;
    // Closing the menu from one of its own controls gives focus back to the toggle instead of leaving it on a hidden button.
    const refocus=menuOpen&&value!==true&&menu.contains(doc.activeElement);
    menuOpen=value===true;
    if(menuOpen){
      menu.innerHTML=menuShown=menuHTML();
      // The top bar scrolls sideways when narrow, so the menu is placed against the window, under its toggle.
      const rect=toggle.getBoundingClientRect(),width=root.innerWidth||rect.right;
      menu.style.top=Math.round(rect.bottom+6)+'px';
      menu.style.right=Math.max(8,Math.round(width-rect.right))+'px';
    }
    menu.hidden=!menuOpen;
    toggle.setAttribute('aria-expanded',menuOpen?'true':'false');
    if(refocus)toggle.focus();
  }
  // A repaint rewrites the open menu only when its content changed (polls repaint about every 1.5 s), and then puts
  // focus back on the same control, or on the toggle when that control is gone.
  function refreshMenu(doc){
    const menu=doc.getElementById('step-menu'),html=menuHTML();
    if(!menu||html===menuShown)return;
    const active=doc.activeElement,inside=!!active&&active!==menu&&menu.contains(active);
    const mark=inside?CONTROLS.find(name=>active.hasAttribute?.(name)):undefined,value=mark?active.getAttribute(mark):null;
    menu.innerHTML=menuShown=html;
    if(!inside)return;
    const same=mark?[...menu.querySelectorAll('['+mark+']')].find(el=>el.getAttribute(mark)===value):null;
    (same||doc.getElementById('step-menu-toggle'))?.focus();
  }
  // A value is written only when it differs, so a repaint that changes nothing leaves the DOM alone.
  const put=(node,name,value)=>{if(node&&node[name]!==value)node[name]=value;};
  const putAttribute=(node,name,value)=>{if(node&&node.getAttribute(name)!==value)node.setAttribute(name,value);};
  // One effect at a time: both rules have the same specificity, so a leftover step-moved would hide a new alert's pulse.
  function flash(button,name){button.classList.remove('step-pulse','step-moved');void button.offsetWidth;button.classList.add(name);}
  function paint(){
    scheduled=false;
    const doc=root.document,button=doc?.getElementById('step-button');
    if(!button)return;
    const observed=observe();
    view=model(observed);
    const a=view.attention,waiting=view.step==='waiting',known=!!view.step;
    const tone=a?a.severity:waiting?'waiting':'step';
    const label=a?(a.severity==='error'?tr('step_button.error',"Error"):tr('step_button.warning',"Needs attention")):waiting?tr('step_button.in_progress',"In progress"):tr('step_button.next',"Next step");
    const titleText=a?problemName(a):known?stepTitle(view.step):tr('step_button.unknown',"Connect to start");
    // view.current is the last finished step, so it is named as done; "now" would read as the step still to do.
    const current=!a&&view.current?tr('step_button.current',"Done: {step}",{step:stepTitle(view.current)}):'';
    put(button.dataset,'tone',tone);
    put(button.querySelector('.step-button-icon'),'textContent',a?ICONS[a.severity]:waiting?ICONS.waiting:ICONS.now);
    const currentNode=button.querySelector('.step-button-current');
    put(currentNode,'textContent',current);
    put(currentNode,'hidden',!current);
    put(button.querySelector('.step-button-label'),'textContent',label);
    put(button.querySelector('.step-button-title'),'textContent',titleText);
    const tip=a?tr('step_button.attention_tip',"{label}: {name}. Select to open the item. The ▾ menu can turn this alert off until the app closes.",{label,name:titleText})
      :waiting?tr('step_button.waiting_tip',"Waiting for the outcome. Select to view current activity.")
      :known?tr('step_button.step_tip',"Next step: {step}. Select to open its screen. Nothing runs until you select the button on that screen.",{step:titleText})
      :tr('step_button.unknown_tip',"Connect to an analysis server to see the steps.");
    put(button,'title',(current?current+' · ':'')+tip);
    putAttribute(button,'aria-label',(current?current+'. ':'')+label+': '+titleText);
    put(button,'disabled',!a&&!known);
    // A new attention pulses three times (motion on only); the marker itself stays until resolved or turned off.
    if(view.attentionKey!==lastAttention){
      lastAttention=view.attentionKey;
      if(a){button.dataset.pulse=String((Number(button.dataset.pulse)||0)+1);flash(button,'step-pulse');}
      else button.classList.remove('step-pulse');
    }
    if(!a&&known&&!waiting&&lastStep&&view.step!==lastStep){
      const status=doc.getElementById('step-status');
      // Only a step further along has "moved on"; a step back (a cleared or edited request, a new plan) is named plainly.
      const forward=WITH_PERMISSION.indexOf(view.step)>WITH_PERMISSION.indexOf(lastStep);
      if(status)status.textContent=forward?tr('step_button.moved',"Moved on to the next step: {step}",{step:titleText})
        :tr('step_button.next_changed',"Next step: {step}",{step:titleText});
      flash(button,'step-moved');
    }
    if(known&&!waiting)lastStep=view.step;
    if(menuOpen)refreshMenu(doc);
    notifyNew(observed.problems);
  }
  // The reason, in one line, the first time a problem appears; the step button and the Problems tab keep it afterwards.
  function notifyNew(problems){
    const fresh=(Array.isArray(problems)?problems:[]).filter(p=>p&&['error','warning'].includes(p.severity)&&!announced.has(problemKey(p))&&!muted.has(problemKey(p)));
    if(!fresh.length)return;
    fresh.forEach(p=>announced.add(problemKey(p)));
    const notice=root.EfantasActionNotice;
    if(!notice||notice.snapshot?.().visible)return;          // a notice the user caused is never replaced
    const p=fresh.find(x=>x.severity==='error')||fresh[0];
    const more=fresh.length>1?tr('step_button.more',"(and {count} more)",{count:fresh.length-1}):'';
    const detail=p.detail?String(p.detail).replace(/\s+/g,' ').slice(0,160):'';
    notice.show({message:[problemName(p)+(detail?': '+detail:''),more].filter(Boolean).join(' '),severity:p.severity,key:'step-problem:'+problemKey(p),
      actionLabel:tr('dock.open_item',"Open item"),onAction:()=>open(p.target)});
  }
  function schedule(){if(scheduled)return;scheduled=true;(root.requestAnimationFrame||root.setTimeout)(()=>paint());}
  function mute(key){if(key){muted.add(key);announced.add(key);}schedule();}
  function install(platform){
    if(installed)return;installed=true;
    const doc=root.document;
    platform?.photoTasks?.stateChanged?.connect?.(schedule);
    platform?.firstSetup?.stateChanged?.connect?.(schedule);
    for(const name of ['assistant-guide-changed','connections-changed','app-locale-changed','workbench-theme-changed'])doc.addEventListener(name,schedule);
    root.addEventListener?.('hashchange',schedule);
    root.addEventListener?.('resize',()=>{if(menuOpen)setMenu(false);});
    doc.addEventListener('click',event=>{
      const t=event.target;
      if(t.closest?.('#step-button')){setMenu(false);go();return;}
      if(t.closest?.('#step-menu-toggle')){view=view||model(observe());setMenu(!menuOpen);return;}
      const goStep=t.closest?.('[data-step-go]');
      if(goStep){setMenu(false);root.EfantasAssistantGuide?.reveal?.(goStep.dataset.stepGo);return;}
      if(t.closest?.('[data-step-open]')){const target=view?.attention?.target;setMenu(false);open(target);return;}
      if(t.closest?.('[data-step-mute]')){mute(view?.attentionKey);setMenu(false);return;}
      if(t.closest?.('[data-step-unmute]')){muted.clear();lastAttention='';setMenu(false);schedule();return;}
      if(t.closest?.('#step-menu [data-guide-toggle],#step-menu [data-guide-ask]')){setMenu(false);return;}
      if(menuOpen&&!t.closest?.('#step-strip'))setMenu(false);
    });
    // The menu closes once focus moves to anything outside the strip (Tab past its last button, a click elsewhere).
    doc.addEventListener('focusin',event=>{if(menuOpen&&!event.target?.closest?.('#step-strip'))setMenu(false);});
    // Escape belongs to the focused control: the menu takes it only from inside the strip (or while nothing has focus),
    // and never while an input method is composing.
    doc.addEventListener('keydown',event=>{
      if(!menuOpen||event.key!=='Escape'||event.isComposing)return;
      const at=event.target;
      if(at?.closest?.('#step-strip')||!at||at===doc.body||at===doc.documentElement){setMenu(false);doc.getElementById('step-menu-toggle')?.focus();}
    });
    // Each effect class goes when its animation ends; a late end event never removes a newer run of the same effect.
    doc.addEventListener('animationend',event=>{
      const t=event.target,name={'step-attention':'step-pulse','step-moved':'step-moved'}[event.animationName];
      if(name&&t?.id==='step-button'&&!(t.getAnimations?.()||[]).some(a=>a.animationName===event.animationName&&a.playState==='running'))t.classList.remove(name);
    });
    paint();
  }
  const api={model,problemKey,mute,muted:()=>[...muted],paint,install,snapshot:()=>view};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  root.EfantasStepButton=api;
  root.EfantasPlatform?.ready?.then?.(()=>install(root.EfantasPlatform));
})(globalThis);
