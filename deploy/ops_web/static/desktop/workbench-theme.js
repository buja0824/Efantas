/* Presentation only: theme preferences never touch tasks, consent or model state. */
(function(root) {
  'use strict';
  const key='workbench-theme-v1';
  const normalize=value=>value==='dark'?'dark':'light';
  let theme='light',edited=false;
  const document=root.document;
  function apply(next,persist=false,notifyNative=true){
    const changed=theme!==next;theme=next;
    if(document?.body)document.body.dataset.workbenchTheme=theme;
    if(notifyNative)root.EfantasPlatform?.windowChrome?.setTheme(theme);
    if(persist){try{root.EfantasPlatform?.preferences?.set(key,theme);}catch(_){/* Keep the current window usable if optional storage fails. */}}
    if(changed&&document&&root.CustomEvent)
      document.dispatchEvent(new root.CustomEvent('workbench-theme-changed',{detail:{theme}}));
    return theme;
  }
  function set(next){
    if(!['light','dark'].includes(next))throw new TypeError('Theme must be light or dark');
    edited=true;return apply(next,true);
  }
  apply('light');
  const ready=Promise.resolve(root.EfantasPlatform?.ready).then(()=>{
    if(!edited){let saved;try{saved=root.EfantasPlatform?.preferences?.get(key,'light');}catch(_){}
      apply(normalize(saved));}
    root.EfantasPlatform?.windowChrome?.setTheme(theme);
    return theme;
  },()=>theme);
  root.EfantasWorkbenchTheme={get:()=>theme,set,toggle:()=>set(theme==='light'?'dark':'light'),ready};
  ready.then(()=>root.EfantasPlatform?.windowChrome?.themeChanged?.connect(value=>{if(['light','dark'].includes(value)){edited=true;apply(value,true,false);}}));
  if(typeof module!=='undefined'&&module.exports)module.exports={normalize,key};
})(globalThis);
