'use strict';
// Preload this file for Node tests: a missing localized assertion must fail
// before undefined can become an always-matching RegExp or weak comparison.
const Module=require('node:module');
const path=require('node:path');
const dataRoot=path.resolve(__dirname,'fixtures','ko')+path.sep;
const guarded=new WeakMap();
const introspectionKeys=new Set(require('./fixture_guard_keys.json'));
function guardFixture(value,location){
 if(value===null||typeof value!=='object')return value;
 if(guarded.has(value))return guarded.get(value);
 for(const key of Object.keys(value)){
  if(introspectionKeys.has(key))throw new Error('Reserved localized fixture key: '+location+'.'+key);
 }
 const proxy=new Proxy(value,{get(target,key,receiver){
  if(typeof key==='symbol'||(!Object.hasOwn(target,key)&&introspectionKeys.has(key)))return Reflect.get(target,key,receiver);
  if(!Object.hasOwn(target,key))throw new Error('Missing localized fixture key: '+location+'.'+key);
  return guardFixture(Reflect.get(target,key,receiver),location+'.'+key);
 }});
 guarded.set(value,proxy);return proxy;
}
// Runtime introspection must remain legal. Check explicit fixture-source reads
// before compilation instead of guessing who is inspecting a Proxy at runtime.
// This checks direct require bindings and member chains with literal brackets,
// not arbitrary aliases or dynamically evaluated JavaScript expressions.
function sourceTokens(source){
 const tokens=[];let i=0;
 const identifier=/[A-Za-z_$]/,part=/[A-Za-z0-9_$]/;
 const prefixKeywords=new Set(['return','throw','case','delete','void','typeof','new','in','of','instanceof','yield','await','else','do']);
 const controlKeywords=new Set(['if','while','for','with','switch','catch']);
 function scan(interpolation=false){
  let expression=true,previous='',braces=[];const parentheses=[];
  const add=(token,allowsExpression)=>{tokens.push(token);previous=token;expression=allowsExpression;};
  while(i<source.length){
   const c=source[i];
   if(/\s/.test(c)){i++;continue;}
   if(c==='/'&&source[i+1]==='/'){i+=2;while(i<source.length&&!/[\r\n]/.test(source[i]))i++;continue;}
   if(c==='/'&&source[i+1]==='*'){const end=source.indexOf('*/',i+2);i=end<0?source.length:end+2;continue;}
   if(c==='"'||c==="'"){
    const start=i++,quote=c;
    while(i<source.length){if(source[i]==='\\'){i+=2;continue;}if(source[i++]===quote)break;}
    add(source.slice(start,i),false);continue;
   }
   if(c==='`'){
    const start=i++;let dynamic=false;
    while(i<source.length){
     if(source[i]==='\\'){i+=2;continue;}
     if(source[i]==='`'){i++;break;}
     if(source[i]==='$'&&source[i+1]==='{'){
      dynamic=true;tokens.push('<template>');i+=2;scan(true);tokens.push('</template>');continue;
     }
     i++;
    }
    add(dynamic?'<template-value>':source.slice(start,i),false);continue;
   }
   if(c==='/'&&expression){
    const start=i++;let characterClass=false,closed=false;
    while(i<source.length){
     const next=source[i++];
     if(next==='\\'){i++;continue;}
     if(next==='[')characterClass=true;else if(next===']')characterClass=false;
     else if(next==='/'&&!characterClass){closed=true;break;}
     else if(/[\r\n]/.test(next))break;
    }
    if(!closed)throw new Error('Unterminated regular expression in guarded fixture source');
    while(i<source.length&&part.test(source[i]))i++;
    add('<regexp>',false);continue;
   }
   if(identifier.test(c)){
    const start=i++;while(i<source.length&&part.test(source[i]))i++;
    const word=source.slice(start,i);add(word,prefixKeywords.has(word));continue;
   }
   if(/[0-9]/.test(c)){
    const start=i++;while(i<source.length&&/[A-Za-z0-9_.]/.test(source[i]))i++;
    add(source.slice(start,i),false);continue;
   }
   if(source.slice(i,i+3)==='...'){i+=3;add('...',true);continue;}
   const pair=source.slice(i,i+2);
   if(pair==='?.'){i+=2;add(pair,false);continue;}
   if(pair==='++'||pair==='--'){i+=2;add(pair,expression);continue;}
   if(pair==='=>'){i+=2;add(pair,true);continue;}
   i++;
   if(c==='('){parentheses.push(controlKeywords.has(previous));add(c,true);}
   else if(c===')')add(c,!!parentheses.pop());
   else if(c==='{'){
    const block=previous==='=>'||previous===')'||previous==='else'||previous==='try'||previous==='finally'||previous==='do'||previous===';'||previous==='{'||previous==='}'||previous==='';
    braces.push(block);add(c,true);
   }else if(c==='}'){
    if(interpolation&&!braces.length)return;
    add(c,braces.length?braces.pop():true);
   }else if(c===']')add(c,false);
   else if(c==='.')add(c,false);
   else add(c,true);
  }
 }
 scan();return tokens;
}
function validateFixtureSource(source,filename){
 const tokens=sourceTokens(source);
 // Decode only a quoted JavaScript literal, never execute source expressions.
 const literal=token=>{
  if(!token||!/^(['"`])[\s\S]*\1$/.test(token)||token[0]==='`'&&token.includes('${'))return null;
  if(token[0]==='"'){try{return JSON.parse(token);}catch{}}
  const escapes={n:'\n',r:'\r',t:'\t',b:'\b',f:'\f',v:'\v','0':'\0'};
  return token.slice(1,-1).replace(/\\(?:u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|([\s\S]))/g,(_,point,unicode,hex,other)=>{
   if(point||unicode||hex)return String.fromCodePoint(parseInt(point||unicode||hex,16));
   return other==='\n'||other==='\r'?'':Object.hasOwn(escapes,other)?escapes[other]:other;
  });
 };
 const fixtures=new Set();
 for(let i=0;i<tokens.length-5;i++){
  if(!['const','let','var'].includes(tokens[i])||tokens[i+2]!=='='||tokens[i+3]!=='require'||tokens[i+4]!=='(')continue;
  const request=literal(tokens[i+5]);
  if(request&&/(?:^|[\\/])fixtures[\\/]ko[\\/][^\\/]+\.json$/.test(request))fixtures.add(tokens[i+1]);
 }
 for(let i=0;i<tokens.length;i++){
  if(!fixtures.has(tokens[i])||tokens[i-1]==='.'||tokens[i-1]==='?.')continue;
  let j=i+1;
  while(j<tokens.length){
   let key;
   if(tokens[j]==='.'||tokens[j]==='?.'){
    key=tokens[j+1];
    if(!/^[A-Za-z_$][\w$]*$/.test(key||''))break;
    j+=2;
   }else if(tokens[j]==='['&&tokens[j+2]===']'&&literal(tokens[j+1])!==null){
    key=literal(tokens[j+1]);j+=3;
   }else break;
   if(introspectionKeys.has(key))throw new Error('Reserved localized fixture access: '+path.basename(filename)+': '+tokens[i]+'.'+key);
  }
 }
}
const originalCompile=Module.prototype._compile;
Module.prototype._compile=function(source,filename){
 if(filename.endsWith('.cjs'))validateFixtureSource(source,filename);
 return originalCompile.call(this,source,filename);
};
const originalLoad=Module._load;
Module._load=function(request,parent,isMain){
 const result=originalLoad.apply(this,arguments);
 const filename=Module._resolveFilename(request,parent,isMain);
 if(typeof filename==='string'&&filename.startsWith(dataRoot)&&filename.endsWith('.json'))return guardFixture(result,path.basename(filename));
 return result;
};
module.exports={guardFixture,validateFixtureSource,sourceTokens};
