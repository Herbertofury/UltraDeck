const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {stripTypeScriptTypes}=require('node:module');
const tick=()=>new Promise(r=>setImmediate(r));
function fixture(flavor){
 const elements={},writes=[];
 const element=id=>elements[id]??={id,checked:true,value:'',textContent:'',append(){},classList:{add(){},remove(){},toggle(){}},addEventListener(event,fn){this[event]=fn;}};
 const browser={runtime:{openOptionsPage(){}},storage:{local:{get:async()=>({}),set:value=>new Promise((resolve,reject)=>writes.push({value:JSON.parse(JSON.stringify(value)),resolve,reject}))}},tabs:{query:async()=>[{id:1,url:'https://www.tumblr.com/'}],sendMessage:async()=>({ok:true,payload:{settings:{}}})}};
 let source=fs.readFileSync(flavor==='typescript'?'entrypoints/popup/main.ts':'dist-manual/chromium-mv3/popup.js','utf8');
 if(flavor==='typescript')source=stripTypeScriptTypes(source.replace(/^import .*;\n/gm,''));
 vm.runInNewContext(source,{document:{getElementById:element,querySelectorAll:()=>[]},browser,console,URL,Option:class{},window:{setTimeout:()=>1},setTimeout:()=>1,clearTimeout(){}});
 return {elements,writes,edit(id,checked){const e=element('site-'+id);e.checked=checked;return e.change({currentTarget:e});}};
}
for(const flavor of ['typescript','portable']){
 test(`${flavor}: failed site write cannot leak into another queued site's save`,async()=>{
 const f=fixture(flavor);await tick();await tick();
 const first=f.edit('tumblr',false);await tick();const second=f.edit('x',false);await tick();
 assert.equal(f.writes.length,1,'site writes must not race');
 f.writes[0].reject(Error('fixture disk full'));await first;await tick();
 assert.equal(f.writes.length,2);assert.deepEqual(f.writes[1].value.ultradeckSites,{tumblr:true,patreon:true,x:false,tiktok:true});
 f.writes[1].resolve();await second;assert.equal(f.elements['site-tumblr'].checked,true);assert.equal(f.elements['site-x'].checked,false);
 });
 test(`${flavor}: rapid repeated edits retain the newest checkbox while earlier save fails`,async()=>{
 const f=fixture(flavor);await tick();await tick();
 const first=f.edit('tumblr',false);await tick();const second=f.edit('tumblr',true);await tick();
 assert.equal(f.writes.length,1);f.writes[0].reject(Error('fixture disk full'));await first;await tick();assert.equal(f.elements['site-tumblr'].checked,true);
 f.writes[1].resolve();await second;assert.equal(f.writes[1].value.ultradeckSites.tumblr,true);assert.equal(f.elements['site-tumblr'].checked,true);
 });
}

function sharedFixture(flavor,delayHydration=false){
 const elements={},writes=[],commands=[],defaults={tumblr:true,patreon:true,x:true,tiktok:true};
 let stored={...defaults},listener,delayRead=delayHydration,releaseRead,delayCommand=false,finishCommand;
 const clone=value=>JSON.parse(JSON.stringify(value));
 const element=id=>elements[id]??={id,checked:true,value:'',textContent:'',append(){},classList:{add(){},remove(){},toggle(){}},addEventListener(event,fn){this[event]=fn;}};
 const notify=()=>listener?.({ultradeckSites:{newValue:clone(stored)}},'local');
 const browser={runtime:{openOptionsPage(){}},storage:{onChanged:{addListener:fn=>listener=fn},local:{
  get:async key=>{const snapshot=key==='ultradeckSites'?{ultradeckSites:clone(stored)}:{};if(delayRead&&key==='ultradeckSites'){delayRead=false;return new Promise(resolve=>{releaseRead=()=>resolve(snapshot)})}return snapshot},
  set:value=>new Promise((resolve,reject)=>writes.push({value:clone(value),commit(){stored=clone(value.ultradeckSites);notify();resolve()},reject}))
 }},tabs:{query:async()=>[{id:1,url:'https://www.tumblr.com/'}],sendMessage:async(id,msg)=>{commands.push(msg);const reply={ok:true,payload:{settings:{}}};if(delayCommand){delayCommand=false;return new Promise(resolve=>{finishCommand=()=>resolve(reply)})}return reply}}};
 let source=fs.readFileSync(flavor==='typescript'?'entrypoints/popup/main.ts':'dist-manual/chromium-mv3/popup.js','utf8');
 if(flavor==='typescript')source=stripTypeScriptTypes(source.replace(/^import .*;\n/gm,''));
 vm.runInNewContext(source,{document:{getElementById:element,querySelectorAll:()=>[]},browser,console,URL,Option:class{},window:{setTimeout:()=>1},setTimeout:()=>1,clearTimeout(){}});
 return {elements,writes,commands,external(patch,report=true){stored={...stored,...patch};if(report)notify()},delay(){delayRead=true},holdCommand(){delayCommand=true},releaseCommand(){assert.ok(finishCommand);finishCommand()},release(){assert.ok(releaseRead,'save must read latest committed storage');releaseRead()},edit(id,checked){const e=element('site-'+id);e.checked=checked;return e.change({currentTarget:e})},stored:()=>clone(stored)};
}
for(const flavor of ['typescript','portable']){
 test(`${flavor}: external options updates reach popup and unrelated fields survive popup save`,async()=>{
  const f=sharedFixture(flavor);await tick();await tick();
  f.external({patreon:false});assert.equal(f.elements['site-patreon'].checked,false,'open popup must reflect external committed site edit');
  f.external({tiktok:false},false); // Committed before save, notification deliberately delayed.
  const edit=f.edit('x',false);await tick();
  assert.equal(f.writes.length,1);assert.deepEqual(f.writes[0].value.ultradeckSites,{tumblr:true,patreon:false,x:false,tiktok:false});
  f.writes[0].commit();await edit;assert.deepEqual(f.stored(),{tumblr:true,patreon:false,x:false,tiktok:false});
  assert.equal(f.elements['site-tiktok'].checked,false);
  f.external({tumblr:false});assert.equal(f.elements['site-tumblr'].checked,false);
  f.commands.length=0;await f.elements.rescan.click();await tick();assert.equal(f.commands.length,0,'externally disabled active site must not receive bridge commands');
 });
 test(`${flavor}: in-flight bridge reply cannot reconnect an externally disabled site`,async()=>{
  const f=sharedFixture(flavor);await tick();await tick();f.holdCommand();
  f.elements.rescan.click();await tick();
  f.external({tumblr:false});assert.match(f.elements.status.textContent,/Disabled/);
  f.releaseCommand();await tick();await tick();
  assert.match(f.elements.status.textContent,/Disabled/);
 });
 test(`${flavor}: popup save does not overwrite a committed unrelated field when notification is delayed`,async()=>{
  const f=sharedFixture(flavor);await tick();await tick();
  f.external({patreon:false},false);
  const edit=f.edit('x',false);await tick();assert.equal(f.writes.length,1);
  assert.equal(f.writes[0].value.ultradeckSites.patreon,false,'stale popup must not overwrite committed Patreon disable');
  f.writes[0].commit();await edit;assert.equal(f.stored().patreon,false);
 });
 test(`${flavor}: observed external site update survives older hydration result`,async()=>{
  const f=sharedFixture(flavor,true);
  f.external({patreon:false});f.release();await tick();await tick();
  assert.equal(f.elements['site-patreon'].checked,false);
  const edit=f.edit('x',false);await tick();assert.equal(f.writes.length,1);
  assert.equal(f.writes[0].value.ultradeckSites.patreon,false);
  f.writes[0].commit();await edit;
 });
 test(`${flavor}: latest observed external group wins stale read, pending same-ID local edit wins before its commit`,async()=>{
  const f=sharedFixture(flavor);await tick();await tick();f.delay();
  const first=f.edit('x',false);await tick();
  assert.equal(f.writes.length,0,'save waits for current group');
  f.external({patreon:false,x:true});assert.equal(f.elements['site-patreon'].checked,false);assert.equal(f.elements['site-x'].checked,false,'external same-ID event must not erase pending local choice');
  f.release();await tick();assert.equal(f.writes.length,1);assert.deepEqual(f.writes[0].value.ultradeckSites,{tumblr:true,patreon:false,x:false,tiktok:true});
  f.writes[0].commit();await first;assert.equal(f.stored().x,false);
  f.external({x:true});assert.equal(f.elements['site-x'].checked,true,'later committed external same-ID edit wins after local settle');
 });
}
