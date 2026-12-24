(()=>{'use strict';
const api=globalThis.browser?.storage?.local?globalThis.browser:globalThis.chrome;
const SITE_KEY='ultradeckSites';
const SURROUND_KEY='ultradeckSurroundSites';
const SITE_DEFAULTS=Object.freeze({tumblr:true,patreon:true,x:true,tiktok:true});
const SURROUND_DEFAULTS=Object.freeze({tumblr:false,patreon:false,x:false,tiktok:false});
const ids=Object.keys(SITE_DEFAULTS);
const edited=new Set();
const versions=new Map();
const failed=new Set();
const saved={};
const revisions=new Map();
const revision=key=>revisions.get(key)||0;
let saveQueue=Promise.resolve();
const status=document.getElementById('save-state');
const normalize=(value,defaults)=>{const out={...defaults};if(value&&typeof value==='object')for(const id of ids)if(typeof value[id]==='boolean')out[id]=value[id];return out;};
const setStatus=(text,error=false)=>{status.textContent=text;status.classList.toggle('error',error);};
function renderGroup(group,key){
 for(const id of ids){const control=`${group}-${id}`;if(!edited.has(control))document.getElementById(control).checked=saved[key][id];}
}
async function load(){
 try{
  const siteRevision=revision(SITE_KEY),surroundRevision=revision(SURROUND_KEY);
  const stored=await Promise.resolve(api.storage.local.get([SITE_KEY,SURROUND_KEY]));
  if(revision(SITE_KEY)===siteRevision)saved[SITE_KEY]=normalize(stored?.[SITE_KEY],SITE_DEFAULTS);
  if(revision(SURROUND_KEY)===surroundRevision)saved[SURROUND_KEY]=normalize(stored?.[SURROUND_KEY],SURROUND_DEFAULTS);
  renderGroup('site',SITE_KEY);renderGroup('surround',SURROUND_KEY);
  setStatus(edited.size?'Saving…':'Saved');return true;
 }catch(e){setStatus(`Could not load settings: ${e?.message||e}`,true);return false;}
}
async function save(el,checked,version){
 if(!(await initialized)){setStatus('Could not save: reload settings before saving.',true);return;}
 const group=el.id.startsWith('site-')?'site':'surround';
 const key=group==='site'?SITE_KEY:SURROUND_KEY;
 const defaults=group==='site'?SITE_DEFAULTS:SURROUND_DEFAULTS;
 const id=el.id.slice(group.length+1);
 try{
  // Merge just this edit into the latest committed group, not an optimistic
  // snapshot of the form. The other group may have changed in the popup.
  const readRevision=revision(key);
  const current=await Promise.resolve(api.storage.local.get(key));
  if(revision(key)===readRevision)saved[key]=normalize(current?.[key],defaults);
  const next={...saved[key],[id]:checked};
  const writeRevision=revision(key);
  await Promise.resolve(api.storage.local.set({[key]:next}));
  if(revision(key)===writeRevision)saved[key]=next;
  if(versions.get(el.id)===version){edited.delete(el.id);failed.delete(el.id);}
  renderGroup(group,key);
  setStatus(edited.size?'Saving…':failed.size?'Could not save some settings. Retry the reverted controls.':'Saved',!edited.size&&failed.size>0);
 }catch(e){
  if(versions.get(el.id)===version){edited.delete(el.id);failed.add(el.id);}
  renderGroup(group,key);
  setStatus(`Could not save settings: ${e?.message||e}`,true);
 }
}
for(const el of document.querySelectorAll('[data-site],[data-surround]'))el.addEventListener('change',()=>{
 const checked=el.checked,version=(versions.get(el.id)||0)+1;
 versions.set(el.id,version);edited.add(el.id);setStatus('Saving…');
 saveQueue=saveQueue.then(()=>save(el,checked,version));
 return saveQueue;
});
api.storage.onChanged?.addListener((changes,area)=>{
 if(area!=='local')return;
 for(const [key,group,defaults] of [[SITE_KEY,'site',SITE_DEFAULTS],[SURROUND_KEY,'surround',SURROUND_DEFAULTS]]){
  if(!Object.hasOwn(changes,key))continue;
  revisions.set(key,revision(key)+1);
  saved[key]=normalize(changes[key].newValue,defaults);
  renderGroup(group,key);
 }
});
const initialized=load();
})();
