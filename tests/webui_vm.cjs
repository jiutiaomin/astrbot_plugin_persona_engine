const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('views/manage/index.html','utf8').match(/<script>([\s\S]*?)<\/script>/)[1];
class El{
 constructor(){this.dataset={};this.style={map:{},setProperty(k,v){this.map[k]=v},removeProperty(k){delete this.map[k]}};this.classList={add(){},remove(){},toggle(){},contains(){return false}};this.attrs={};this.hidden=false;this.open=false;this.innerHTML='';this.textContent='';this.value=''}
 setAttribute(k,v){this.attrs[k]=v}
 getAttribute(k){return this.attrs[k]}
 appendChild(){}
 replaceWith(){}
 contains(){return false}
 querySelector(){return new El}
 querySelectorAll(){return []}
 addEventListener(){}
 focus(){}
 showModal(){this.open=true}
 close(){this.open=false}
}
const nodes={},storage={};const doc={getElementById:id=>nodes[id]??=(new El),createElement:()=>new El,body:new El,addEventListener(){},querySelectorAll(){return []}};
const g={scopes:[{id:'s',label:'synthetic scope'}],settings:{delay_nonstream:true,merge_min_seconds:10,merge_max_seconds:17,merge_limit_seconds:0,merge_limit_count:0,merge_strategy:'quiet',automatic:true,active:true,memory:true,analysis_max_tokens:600,daily_budget:18000,recall_count:6,context_chars:1800,tool_calls:2,batch_turns:4},usage_today:15,fts:true,chat_providers:[],embedding_providers:[],backups:[]};
const d={state:{label:'synthetic scope',model:'mock',affection:2,familiarity:3,rapport:1,trust:4,mood:0},memories:[{id:'m',key:'天气',layer:'preference',text:'我喜欢雨天',summary:'喜欢雨天',created:1700000000,active:1,status:'current',hits:1,protected:0,sources:[{source_id:'t',quote:'我喜欢雨天',source_at:1700000000}],edits:[],versions:[{id:'m',status:'current',text:'我喜欢雨天',created:1700000000}]}],history:[],usage:[{kind:'analysis',input:10,output:5,created:1700000000}],dreams:[],pending:1,proactive:{bound:true,settings:{enabled:false,natural_close:false,idle_minutes:60,cooldown_minutes:180,check_minutes:15,max_unanswered:2,timezone:'Asia/Shanghai',dnd_enabled:true,dnd_start:'23:00',dnd_end:'08:00',base_probability:.1,segments:[{start:'12:00',end:'14:00',probability:.5}]},reason:'disabled',logs:[],candidates:1}};
const posts=[];const bridge={ready:async()=>{},apiGet:async p=>p==='scopes'?g:d,apiPost:async(p,v)=>{posts.push([p,v]);return {ok:true}}};
const ctx=vm.createContext({document:doc,window:{AstrBotPluginView:bridge,scrollTo(){}},localStorage:{getItem:k=>storage[k]||null,setItem:(k,v)=>storage[k]=v,removeItem:k=>delete storage[k]},setTimeout:()=>0,clearTimeout(){},console});
vm.runInContext(source,ctx);
(async()=>{
 await vm.runInContext('load()',ctx);
 assert.equal(nodes.liveStatus.textContent,'已连接');
 for(let name of ['home','memory','person','proactive','model','settings','backup','stats','appearance']){
  vm.runInContext('page='+JSON.stringify(name)+';render()',ctx);assert.ok(nodes.content.innerHTML.length>100,name)
 }
 vm.runInContext("page='settings';render()",ctx);assert.ok(nodes.content.innerHTML.includes('延迟时整条发送'));assert.ok(nodes.content.innerHTML.includes('max=\"900\"'));
 vm.runInContext("page='memory';memoryTab='records';render()",ctx);assert.ok(nodes.content.innerHTML.includes('我喜欢雨天'));
 vm.runInContext("showDetail(0,'evidence')",ctx);assert.ok(nodes.dialog.innerHTML.includes('我喜欢雨天'));
 vm.runInContext("showDetail(0,'versions')",ctx);assert.ok(nodes.dialog.innerHTML.includes('有效'));
 vm.runInContext("memoryTab='retrieval';render()",ctx);assert.ok(nodes.content.innerHTML.includes('检索实验室'));
 vm.runInContext("memoryTab='dreaming';render()",ctx);assert.ok(nodes.content.innerHTML.includes('待处理消息'));
 await vm.runInContext("post('settings',{daily_budget:14000},false)",ctx);assert.deepEqual(JSON.parse(JSON.stringify(posts)),[['settings',{daily_budget:14000}]]);
 vm.runInContext("page='model';render()",ctx);assert.ok(nodes.content.innerHTML.includes('data-setting="budget_enabled"'));assert.ok(nodes.content.innerHTML.includes('data-setting="budget_enabled" aria-label="\u542f\u7528\u540e\u53f0 Token \u9650\u5236" aria-checked="false"'));
 g.settings.budget_enabled=true;vm.runInContext("render()",ctx);assert.ok(nodes.content.innerHTML.includes('data-setting="budget_enabled" aria-label="\u542f\u7528\u540e\u53f0 Token \u9650\u5236" aria-checked="true"'));
 await vm.runInContext("post('settings',{budget_enabled:false},false)",ctx);assert.deepEqual(JSON.parse(JSON.stringify(posts[1])),['settings',{budget_enabled:false}]);
 vm.runInContext("chooseMode('oled')",ctx);assert.equal(doc.body.style.map['--bg'],'#000000');
 vm.runInContext("chooseMode('dark');apColor('accent','#4674c6')",ctx);assert.ok(storage['persona-engine-ui-appearance-v3']);
 vm.runInContext("chooseMode('contrast')",ctx);assert.equal(doc.body.dataset.theme,'contrast');
 vm.runInContext("page='model';render()",ctx);assert.ok(nodes.content.innerHTML.includes('checkVector'));
 vm.runInContext("detail.recall_diag={total:17,indexed:4,last:{mode:'hybrid',candidates:2,duplicates:1,injected:1,ms:45,completed:true}};page='memory';memoryTab='recall';render()",ctx);
 assert.ok(vm.runInContext("retrieval()",ctx).includes('hybrid'));
 vm.runInContext("page='art';detail.art=[{id:'sample',tag:'<test>',preview:'',uses:0}];render()",ctx);assert.ok(nodes.content.innerHTML.includes('&lt;test&gt;'));assert.ok(nodes.content.innerHTML.includes('artUpload'));
 vm.runInContext("detail.gallery={packs:['<bad>'],total:25,count:25,native:25,job:{name:'<pack>',state:'running',total:10,processed:3,added:3,failed:0,skipped:0,message:'loading'}};render()",ctx)
 for(const id of ['art:preview','art:cancel','art:next','art:test','art:prefs','&lt;bad&gt;','&lt;pack&gt;'])assert.ok(nodes.content.innerHTML.includes(id),id)
 vm.runInContext("artPrefs()",ctx)
 assert.ok(nodes.dialog.innerHTML.includes('artVision')&&nodes.dialog.innerHTML.includes('data-art-setting="art_send"'))
 assert.ok(!nodes.dialog.innerHTML.includes('data-setting='))
 vm.runInContext("page='logs';detail.events=[{name:'测试',message:'<private>'}];render()",ctx)
 assert.ok(nodes.content.innerHTML.includes('一键检测')&&nodes.content.innerHTML.includes('&lt;private&gt;'))
 vm.runInContext("detail.dreams=Array(8).fill({archived:0,purged:0});page='memory';memoryTab='dreaming';render()",ctx)
 assert.ok(nodes.content.innerHTML.includes('展开其余 5 条'))
 vm.runInContext("globalData.settings.semantic=false;memoryTab='retrieval';render()",ctx)
 assert.ok(!nodes.content.innerHTML.includes('value="vector"')&&nodes.content.innerHTML.includes('data-setting="semantic"'))
 vm.runInContext("page='proactive';detail.proactive.logs=Array(13).fill({status:'close_quiet',created:1});render()",ctx)
 for(const part of ['proState','proHistory','proOptions','pro-save','自然结束','用户要求不回复','剩余 8 条'])assert.ok(nodes.content.innerHTML.includes(part),part)
 vm.runInContext("page='memory';memoryTab='records';detail.memories=Array(18).fill(detail.memories[0]);render()",ctx)
 assert.ok(nodes.content.innerHTML.includes('剩余 6 条')&&nodes.content.innerHTML.includes('detail:17'))

 const mockVoice={settings:{enabled:false,service:'svc1',backup:'svc2',mode:'preset',voice:'冰糖',design:'',reference:'',format:'voice',tendency:50,cooldown:90,hour_limit:0,max_segments:2,max_chars:120,day_calls:0,day_chars:0,recording:true,delay:3,emotion:true,intensity:60,speed:100,proactive:false,proactive_start:'09:00',proactive_end:'21:00',proactive_cooldown:3600,cache_hours:24,cache_mb:100,ready:true,revision:12},services:[{id:'svc1',name:'<img src=x>MiMo',provider:'mimo',has_key:true},{id:'svc2',name:'b'.repeat(48),provider:'mimo',has_key:true}],references:[{id:'sample',name:'<b>样本</b>',format:'wav',size:8192,created:1700000000}],records:[{id:'clip',created:1700000000,kind:'preview',status:'preview',model:'mimo-v2.5-tts-voicedesign',chars:10,duration:1.23,ms:812,usage:null,attempts:1,cached:true},{id:'paused',created:1700000020,kind:'reply',status:'fallback',error_message:'<b>失败</b>',attempts:1,cached:false}],today:{calls:2,chars:22},cache_bytes:1000}
 const original=bridge.apiGet
 bridge.apiGet=async p=>p==='voice/s'?structuredClone(mockVoice):original(p)
 await vm.runInContext("page='voice';load()",ctx)
 for(const key of ['vc:edit:svc1','vc:swap','&lt;img src=x&gt;MiMo','vc:check:svc2'])assert.ok(nodes.content.innerHTML.includes(key),key)
 for(const [tab,key] of Object.entries({tone:'vc:listen:sample',policy:'day_calls',style:'vcOut-speed',active:'proactive_cooldown',history:'最近合成'})){
  vm.runInContext("vcTab='"+tab+"';render()",ctx)
  assert.ok(nodes.content.innerHTML.includes(key),key)
  if(['tone','history'].includes(tab))assert.equal(nodes.content.innerHTML.includes('vc:pin:clip'),tab==='tone')
 }
 assert.ok(nodes.content.innerHTML.includes('&lt;b&gt;失败&lt;/b&gt;')&&!nodes.content.innerHTML.includes('<b>失败</b>'))
 assert.ok(vm.runInContext("vcValidate({...vcData().settings,day_calls:-1},vcData()).length>0",ctx))
 assert.ok(vm.runInContext("vcValidate({...vcData().settings,service:'svc2'},vcData()).length>0",ctx))
 vm.runInContext("vcSet('max_segments',3);vcTab='policy';render()",ctx)
 assert.ok(nodes.content.innerHTML.includes('data-vc="max_segments" value="3"'))
 vm.runInContext("sid='other';render()",ctx)
 assert.ok(!nodes.content.innerHTML.includes('data-vc="max_segments"')&&!nodes.content.innerHTML.includes('MiMo'))
 // Responses deliberately arrive out of order while changing role and route.
 const run=src=>vm.runInContext(src,ctx)
 const reads=[]
 bridge.apiGet=p=>new Promise((ok,bad)=>reads.push({p,ok,bad}))
 const art=run("resetScope('s');navigate('art')")
 assert(nodes.content.innerHTML.includes('正在读取图库')&&!nodes.content.innerHTML.includes('图库还是空的'))
 const voice=run("navigate('voice')")
 assert(nodes.content.innerHTML.includes('正在读取语音')&&!nodes.content.innerHTML.includes('无法读取'))
 run("navigate('voice');loadMedia('voice',true)")
 const newer=run("resetScope('other');loadMedia('voice')")
 assert.deepEqual(reads.map(x=>x.p),['gallery/s','voice/s','voice/other'])
 const other=structuredClone(mockVoice);other.services[0].name='second-user'
 reads[2].ok(other);await newer
 reads[1].ok(mockVoice);reads[0].ok({art:[{tag:'first-user'}]});await Promise.all([voice,art])
 run("vcTab='service';render()")
 assert(nodes.content.innerHTML.includes('second-user')&&!nodes.content.innerHTML.includes('MiMo</strong>'))
 assert(!run('detail.gallery'))
 const failed=run("navigate('art')")
 reads[3].bad(Error('test'));await failed
 assert(nodes.content.innerHTML.includes('图库读取失败')&&nodes.content.innerHTML.includes('重试'))
 const retry=run("loadMedia('art',true)")
 reads[4].ok({art:[],total:0});await retry
 assert(nodes.content.innerHTML.includes('图库还是空的'))
 const bad=run("navigate('voice')")
 reads[5].ok({});await bad
 assert(nodes.content.innerHTML.includes('无法读取语音设置'))
 const spring=run('springMotion')
 // Effect tracks approach their targets without overshoot even with expressive settings.
 for(const hz of [60,90,120,144]){
  const track={x:0,v:0,to:1,rate:1.55,effect:true}
  for(let n=0;n<hz;n++){
   const old=track.x
   spring.advance(track,1/hz)
   assert(track.x>=old&&track.x<=1)
   if(n===Math.floor(hz/6)){
    const velocity=track.v;track.to=0;spring.advance(track,1/hz)
    assert(track.x>=0&&velocity>0)
    track.to=1;track.v=0
   }
  }
 }
 const endpoints=[]
 for(const hz of [60,90,120,144]){
  const s={x:0,v:0,to:1}
  for(let i=0;i<hz/2;i++)spring.advance(s,1/hz)
  endpoints.push(s.x)
 }
 assert(Math.max(...endpoints)-Math.min(...endpoints)<1e-9)
 console.log('PASS media pending/error/empty/retry, stale scope, dedup, spring 60/90/120/144 Hz')
 console.log('VM contract: all 12 live pages, 6 voice tabs + scope isolation, scoped evidence/versions, retrieval + Dreaming, settings POST, and 4-mode appearance initialization passed');
})().catch(e=>{console.error(e);process.exitCode=1})
