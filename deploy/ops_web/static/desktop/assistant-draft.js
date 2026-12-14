/* Unsent text only. Session storage never restores chat, credentials or consent. */
(function(root){
  'use strict';
  const PREFIX='efantas-assistant-draft-v1:';
  const MAX_TEXT=6000;
  const integer=value=>Number.isSafeInteger(value)&&value>=0;
  const phases=['idle','pending','succeeded','failed','cancelled'];
  function descriptor(value){
    if(!value||typeof value!=='object'||!/^[a-f0-9]{32}$/.test(value.scope||'')
      ||!integer(value.generation)||!integer(value.send_id)||!phases.includes(value.send_state))return null;
    return {scope:value.scope,generation:value.generation,send_id:value.send_id,send_state:value.send_state};
  }
  function record(value){
    if(!value||value.version!==1||typeof value.text!=='string'||!value.text.trim()
      ||value.text.length>MAX_TEXT||!integer(value.edit))return null;
    if(value.pending!==null&&(!value.pending||!integer(value.pending.id)||!integer(value.pending.edit)))return null;
    return {version:1,text:value.text,edit:value.edit,pending:value.pending?{id:value.pending.id,edit:value.pending.edit}:null};
  }
  function create({storage,onChange=()=>{}}={}){
    let key=null,bound=null,text='',edit=0,pending=null,notice='',failed=false;
    const snapshot=()=>({text,notice:failed&&text.trim()?'unavailable':notice,pending:!!pending,available:!failed});
    const emit=()=>onChange(snapshot());
    function remove(name){try{storage?.removeItem(name);}catch(_){failed=true;}}
    function persist(){
      if(!key){failed=!!text.trim();return;}
      if(!text.trim()){remove(key);pending=null;notice='';return;}
      try{
        if(!storage)throw Error('Session storage unavailable');
        storage.setItem(key,JSON.stringify({version:1,text,edit,pending}));failed=false;
      }catch(_){failed=true;}
    }
    function clear(){text='';edit++;pending=null;notice='';if(key)remove(key);emit();}
    function bind(value){
      const next=descriptor(value);
      if(!next)return false;
      const nextKey=PREFIX+next.scope+':'+next.generation;
      if(nextKey!==key){
        const previous=key;
        if(previous){remove(previous);text='';edit=0;pending=null;notice='';}
        key=nextKey;bound=next;
        try{
          // A single window owns this namespace. Discard retired scopes rather
          // than retaining a hidden archive when a connection/purpose changes.
          if(!storage)throw Error('Session storage unavailable');
          for(let i=storage.length-1;i>=0;i--){const name=storage.key(i);if(name?.startsWith(PREFIX)&&name!==key)storage.removeItem(name);}
          const raw=storage.getItem(key),saved=raw===null?null:record(JSON.parse(raw));
          if(raw!==null&&!saved)storage.removeItem(key);
          if(saved&&!previous&&!text){({text,edit,pending}=saved);notice='restored';}
          failed=false;
        }catch(_){failed=true;}
        if(text)persist();
      }
      bound=next;
      if(pending&&pending.id===next.send_id){
        if(next.send_state==='succeeded'){
          if(edit===pending.edit){clear();return true;}
          pending=null;notice=text.trim()?'session':'';persist();
        }else if(['failed','cancelled'].includes(next.send_state)){
          pending=null;notice=text.trim()?next.send_state:'';persist();
        }
      }
      emit();return true;
    }
    function update(value){
      if(typeof value!=='string'||value.length>MAX_TEXT)return false;
      text=value;edit++;notice=text.trim()?(pending?'pending':'session'):'';
      persist();emit();return true;
    }
    function begin(value){
      if(!bound||bound.send_state==='pending'||typeof value!=='string'||!value.trim()||value.length>MAX_TEXT)return false;
      if(value!==text){text=value;edit++;}
      pending={id:bound.send_id+1,edit};notice='pending';persist();emit();return true;
    }
    function rejected(){pending=null;notice=text.trim()?'failed':'';persist();emit();}
    return {bind,update,begin,rejected,clear,snapshot};
  }
  const api={PREFIX,MAX_TEXT,descriptor,record,create};
  root.EfantasAssistantDraft=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
