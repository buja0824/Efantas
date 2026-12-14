/* Named presentation layouts. Never serialize a task, field value or connection. */
(function(root){
  'use strict';
  const key='workbench-named-layouts-v1',limit=10;
  const object=v=>v&&typeof v==='object'&&!Array.isArray(v);
  const dimension=v=>Number.isFinite(v)&&v>=0&&v<=20000;
  const name=v=>typeof v==='string'?v.normalize('NFKC').replace(/[\u0000-\u001f\u007f]/g,' ').replace(/\s+/g,' ').trim().slice(0,48):'';
  function sizes(value){
    if(!object(value))return null;
    const result={};
    for(const id of ['sidebar','assistant','activity'])if(Number.isFinite(value[id])&&value[id]>=80&&value[id]<=900)result[id]=value[id];
    if(!Object.keys(result).length)return null;
    // The grid size the sizes were taken at: the shell applies them as shares of another window size.
    for(const id of ['gridWidth','gridHeight'])if(Number.isFinite(value[id])&&value[id]>=200&&value[id]<=20000)result[id]=value[id];
    return result;
  }
  function sanitizeLayout(value,allowedIds){
    if(!object(value)||!object(value.panels)||!object(value.grid)||!['HORIZONTAL','VERTICAL'].includes(value.grid.orientation))return null;
    const ids=Object.keys(value.panels),allowed=new Set(allowedIds);
    if(!ids.length||ids.length>48||!ids.some(id=>id.startsWith('page:'))||ids.some(id=>!allowed.has(id)))return null;
    const panels={};
    for(const id of ids){
      const item=value.panels[id],component=id.startsWith('page:')?'page':id;
      if(!object(item)||item.id!==id||item.contentComponent!==component)return null;
      panels[id]={id,contentComponent:component};
      for(const field of ['minimumWidth','minimumHeight','maximumWidth','maximumHeight'])if(dimension(item[field]))panels[id][field]=item[field];
    }
    const used=new Set(),groups=new Map();let count=0;
    function visit(node,depth=0){
      if(!object(node)||depth>12||++count>96)return null;
      const result={type:node.type};if(dimension(node.size))result.size=node.size;
      if(node.type==='branch'){
        if(!Array.isArray(node.data)||!node.data.length||node.data.length>48)return null;
        result.data=node.data.map(child=>visit(child,depth+1));
        return result.data.every(Boolean)?result:null;
      }
      if(node.type!=='leaf'||!object(node.data)||typeof node.data.id!=='string'||groups.has(node.data.id)||!Array.isArray(node.data.views)||!node.data.views.length||node.data.views.length>48)return null;
      const views=node.data.views;
      for(const id of views){if(typeof id!=='string'||!Object.hasOwn(panels,id)||used.has(id))return null;used.add(id);}
      const groupId='layout-group-'+groups.size;groups.set(node.data.id,groupId);
      result.data={id:groupId,views:[...views],activeView:views.includes(node.data.activeView)?node.data.activeView:views[0]};
      return result;
    }
    const gridRoot=visit(value.grid.root);
    if(!gridRoot||gridRoot.type!=='branch'||used.size!==ids.length)return null;
    const grid={root:gridRoot,orientation:value.grid.orientation,width:dimension(value.grid.width)&&value.grid.width>0?value.grid.width:1224,height:dimension(value.grid.height)&&value.grid.height>0?value.grid.height:700};
    const result={grid,panels};if(groups.has(value.activeGroup))result.activeGroup=groups.get(value.activeGroup);
    return result;
  }
  function read(value,allowedIds){
    if(!object(value)||value.version!==1||!Array.isArray(value.items))return [];
    const result=[],seen=new Set();
    for(const row of value.items.slice(0,limit)){
      if(!object(row)||typeof row.id!=='string'||!/^saved-[a-z0-9-]{1,64}$/.test(row.id)||seen.has(row.id))continue;
      const label=name(row.name),layout=sanitizeLayout(row.layout,allowedIds);
      if(!label||!layout)continue;
      seen.add(row.id);result.push({id:row.id,name:label,layout,sizes:sizes(row.sizes)});
    }
    return result;
  }
  const api={key,limit,name,sizes,sanitizeLayout,read};root.EfantasWorkbenchLayouts=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
