const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const tick=()=>new Promise(r=>setImmediate(r));
function fixture({deferred=false}={}){
 let resolve,reject;const stored=new Promise((a,b)=>{resolve=a;reject=b;}),writes=[],pending=[],elements={};let committed={},onChanged;
 for(const site of ['tumblr','patreon','x','tiktok'])for(const group of ['site','surround']){
  const id=`${group}-${site}`;elements[id]={id,checked:group==='site',addEventListener(_event,fn){this.change=fn;}};
 }
 elements['save-state']={textContent:'',classList:{toggle(){}}};
 const document={getElementById:id=>elements[id],querySelectorAll:()=>Object.values(elements).filter(e=>e.id)};
 const clone=value=>JSON.parse(JSON.stringify(value));
 const browser={storage:{onChanged:{addListener(fn){onChanged=fn;}},local:{
  get:async()=>{await stored;return clone(committed);},
  set:value=>{
   const copy=clone(value);writes.push(copy);
   const apply=()=>Object.assign(committed,copy);
   if(!deferred){apply();return Promise.resolve();}
   return new Promise((resolve,reject)=>pending.push({resolve(){apply();resolve();},reject}));
  }
 }}};
 vm.runInNewContext(fs.readFileSync('public/options.js','utf8'),{document,browser,console});return{elements,writes,pending,resolve(value){committed=clone(value);resolve();},reject,
  external(value){Object.assign(committed,clone(value));},notify(changes,area='local'){onChanged?.(changes,area);},stored:()=>clone(committed),edit(id,checked){elements[id].checked=checked;return elements[id].change();}};
}
test('early edit is merged with untouched saved choices before persisting',async()=>{
 const f=fixture();f.elements['site-tumblr'].checked=false;f.elements['site-tumblr'].change();
 assert.equal(f.writes.length,0);
 f.resolve({ultradeckSites:{tumblr:true,patreon:false,x:false,tiktok:true},ultradeckSurroundSites:{x:true}});
 await tick();await tick();assert.equal(f.elements['site-tumblr'].checked,false);assert.equal(f.writes.length,1);
 assert.deepEqual(f.stored().ultradeckSites,{tumblr:false,patreon:false,x:false,tiktok:true});assert.equal(f.stored().ultradeckSurroundSites.x,true);
 assert.equal(f.elements['surround-x'].checked,true);
});
test('failed initial read does not overwrite unknown saved settings',async()=>{
 const f=fixture();f.elements['surround-x'].checked=true;f.elements['surround-x'].change();f.reject(new Error('unavailable'));
 await tick();await tick();assert.equal(f.writes.length,0);assert.match(f.elements['save-state'].textContent,/Could not/);
});
test('normal loaded edit still persists',async()=>{
 const f=fixture();f.resolve({});await tick();f.elements['surround-patreon'].checked=true;f.elements['surround-patreon'].change();
 await tick();assert.equal(f.writes.length,1);assert.equal(f.writes[0].ultradeckSurroundSites.patreon,true);
});
test('rapid edits wait for earlier writes and newest intent wins',async()=>{
 const f=fixture({deferred:true});f.resolve({});await tick();
 const first=f.edit('site-tumblr',false);await tick();const second=f.edit('site-tumblr',true);await tick();
 assert.equal(f.writes.length,1,'writes must not race');assert.equal(f.elements['site-tumblr'].checked,true);
 f.pending[0].resolve();await first;await tick();
 assert.equal(f.writes.length,2);assert.equal(f.elements['site-tumblr'].checked,true);
 f.pending[1].resolve();await second;assert.equal(f.stored().ultradeckSites.tumblr,true);assert.equal(f.elements['save-state'].textContent,'Saved');
});
test('failed write is reverted and cannot leak into the next site save',async()=>{
 const f=fixture({deferred:true});f.resolve({});await tick();
 const first=f.edit('site-tumblr',false);await tick();const second=f.edit('site-x',false);await tick();
 f.pending[0].reject(Error('fixture unavailable'));await first;await tick();
 assert.equal(f.elements['site-tumblr'].checked,true);assert.equal(f.elements['site-x'].checked,false);
 assert.deepEqual(f.writes[1].ultradeckSites,{tumblr:true,patreon:true,x:false,tiktok:true});
 f.pending[1].resolve();await second;assert.equal(f.stored().ultradeckSites.tumblr,true);assert.match(f.elements['save-state'].textContent,/Could not/);
});
test('unrelated popup changes are preserved in both preference groups',async()=>{
 const f=fixture();f.resolve({ultradeckSites:{tumblr:true},ultradeckSurroundSites:{x:false}});await tick();
 f.external({ultradeckSites:{tumblr:true,patreon:false},ultradeckSurroundSites:{x:true}});
 await f.edit('site-tumblr',false);await tick();
 assert.deepEqual(f.writes[0],{ultradeckSites:{tumblr:false,patreon:false,x:true,tiktok:true}});
 assert.equal(f.stored().ultradeckSurroundSites.x,true);assert.equal(f.elements['site-patreon'].checked,false);
 await f.edit('surround-tiktok',true);await tick();
 assert.deepEqual(f.writes[1],{ultradeckSurroundSites:{tumblr:false,patreon:false,x:true,tiktok:true}});
 assert.equal(f.stored().ultradeckSites.tumblr,false);assert.equal(f.elements['surround-x'].checked,true);
});

test('open options reflect popup settings and key removal without another save',async()=>{
 const f=fixture();f.resolve({ultradeckSites:{tumblr:true},ultradeckSurroundSites:{x:false}});await tick();
 f.external({ultradeckSites:{tumblr:false},ultradeckSurroundSites:{x:true}});
 f.notify({ultradeckSites:{newValue:{tumblr:false}},ultradeckSurroundSites:{newValue:{x:true}}});
 assert.equal(f.elements['site-tumblr'].checked,false);
 assert.equal(f.elements['surround-x'].checked,true);
 f.notify({ultradeckSites:{oldValue:{tumblr:false}}},'sync');
 assert.equal(f.elements['site-tumblr'].checked,false);
 f.notify({ultradeckSites:{oldValue:{tumblr:false}}});
 assert.equal(f.elements['site-tumblr'].checked,true);
 assert.equal(f.writes.length,0);
});
test('a newer storage event cannot be undone by an older hydration response',async()=>{
 const f=fixture();f.notify({ultradeckSites:{newValue:{tumblr:false}}});
 f.resolve({ultradeckSites:{tumblr:true}});await tick();
 assert.equal(f.elements['site-tumblr'].checked,false);
 assert.equal(f.writes.length,0);
});
test('external updates retain pending intent and newer committed controls after write acknowledgment',async()=>{
 const f=fixture({deferred:true});f.resolve({});await tick();
 const first=f.edit('site-tumblr',false);await tick();
 assert.equal(f.writes.length,1);
 f.notify({ultradeckSites:{newValue:{tumblr:true,patreon:false}}});
 assert.equal(f.elements['site-tumblr'].checked,false,'pending user choice remains visible');
 assert.equal(f.elements['site-patreon'].checked,false,'unrelated external choice appears immediately');
 f.pending[0].resolve();
 f.external({ultradeckSites:{tumblr:false,patreon:false}});
 f.notify({ultradeckSites:{newValue:{tumblr:false,patreon:false}}});
 await first;await tick();
 assert.equal(f.elements['site-patreon'].checked,false);
 assert.equal(f.elements['site-tumblr'].checked,false);
 assert.equal(f.elements['save-state'].textContent,'Saved');
});
