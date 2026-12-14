'use strict';
// Explicit language setup for units that test Korean UI copy. Product fallbacks
// are English; tests load the real language data instead of relying on fallbacks.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const desktop=path.resolve(__dirname,'../../../deploy/ops_web/static/desktop');
function install(context=globalThis){
  const hadDocument=Object.hasOwn(context,'document'),document=context.document;
  try{
    delete context.document;
    if(context===globalThis){
      require(path.join(desktop,'locales/catalog.js'));
      require(path.join(desktop,'locale.js'));
    }else for(const name of ['locales/en.js','locales/ko.js','locales/catalog.js','locale.js'])vm.runInContext(fs.readFileSync(path.join(desktop,name),'utf8'),context,{filename:name});
    context.EfantasLocale.setLanguage('ko');
  }finally{if(hadDocument)context.document=document;else delete context.document;}
  return context.EfantasLocale;
}
module.exports={install};
