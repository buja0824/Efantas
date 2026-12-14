/* Display feedback only: route changes never trigger runtime commands. */
(function(root){
  'use strict';
  let enabled=true, route='', timer;
  const reduced=root.matchMedia?.('(prefers-reduced-motion: reduce)');
  function publish(){
    if(!root.document?.body)return;
    root.document.body.dataset.motion=enabled&&!reduced?.matches?'on':'off';
    if(root.document.body.dataset.motion==='off'){
      root.clearTimeout(timer);
      root.document.querySelector('#main')?.classList.remove('motion-enter');
    }
  }
  function pageEntered(target,next){
    if(next===route)return;
    route=next;
    root.clearTimeout(timer);
    target?.classList.remove('motion-enter');
    if(!target||!enabled||reduced?.matches)return;
    target.classList.add('motion-enter');
    timer=root.setTimeout(()=>target.classList.remove('motion-enter'),190);
  }
  reduced?.addEventListener?.('change',publish);
  root.document?.addEventListener('DOMContentLoaded',publish,{once:true});
  root.EfantasMotion={setEnabled(value){enabled=value===true;publish();},pageEntered,
    snapshot:()=>({enabled,effective:enabled&&!reduced?.matches})};
})(globalThis);
