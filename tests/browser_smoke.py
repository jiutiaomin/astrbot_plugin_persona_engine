from pathlib import Path
import json, subprocess, sys, tempfile
from test_webui_browser import synthetic_bridge
from test_voice_provider import samples
import base64
bridge=synthetic_bridge()
bridge=bridge.replace("p==='scopes'?g:d","p==='appearance'?{prefs:null}:p==='scopes'?g:d").replace('posts.push([p,v]);',"""posts.push([p,v]);if(p.startsWith('health/'))return {checks:[{name:'记忆',message:'识别成功',status:'正常'}],events:[],created:100};""")
bridge+="""
let tile={id:'abc',tag:'笑哭 开心',emoji:'😂',pack:'Tiny',source:'auto',kind:'animated',indexed:true,uses:0},
ga={art:Array.from({length:24},(_,i)=>({...tile,id:i?'t'+i:'abc'})),packs:['Tiny'],native:33,total:33,count:33,indexed:33};
const oldGet=window.AstrBotPluginView.apiGet,oldPost=window.AstrBotPluginView.apiPost;
window.AstrBotPluginView.apiGet=async p=>p.startsWith('gallery/')?ga:p==='proactive/s'?d.proactive:oldGet(p)
window.AstrBotPluginView.apiPost=async(p,v)=>{
 if(p==='proactive/s/settings'){posts.push([p,v]);d.proactive.settings=v.settings;return {ok:true}}
 if(p.startsWith('packs/')){
 posts.push([p,v]);
 if(v.action==='preview')return {token:'preview',name:'Tiny',title:'<img src=x>',importable:3,duplicates:1,total:4,emojis:['😂','🥺']}
 return {job:{state:'done',added:3,skipped:1,processed:4,total:4,name:'Tiny',message:'已完成',failed:0}}
 }
 if(p.startsWith('art/')){
 posts.push([p,v]);
 if(v.action==='search')return {semantic:false,art:[{...tile,score:.99}]}
 return {...ga,art:v.offset?[tile]:ga.art}
 }
 return await oldPost(p,v)
}
"""
js="""(async()=>{try{
g.settings.semantic=true
d.proactive={bound:true,reason:'disabled',settings:{enabled:false,natural_close:false,idle_minutes:60,cooldown_minutes:180,check_minutes:15,max_unanswered:2,timezone:'Asia/Shanghai',timezone_mode:'manual',dnd_enabled:true,dnd_start:'23:00',dnd_end:'08:00',base_probability:.1,segments:[{start:'12:00',end:'14:00',probability:.5}]},logs:Array.from({length:25},()=>({status:'close_night',created:1700000000}))}
d.memories=Array.from({length:25},()=>d.memories[0])
d.dreams=Array.from({length:50},(_,i)=>({created:1700000000-i,archived:i,purged:0}))
d.recall_diag={indexed:10,total:12,last:{mode:'混合',candidates:1,duplicates:0,injected:1,ms:190,completed:true}}
parent.postMessage('load','*');await load();parent.postMessage('loaded','*')
const el=q=>document.querySelector(q),click=a=>{const b=el('[data-act="'+a+'"]');if(!b)throw Error('Missing '+a+' '+el('#vcHint')?.textContent);b.click()},wait=()=>Promise.resolve().then(async()=>{for(let i=0;i<60;i++)await Promise.resolve()})
function check(x,msg){if(!x)throw Error(msg)}
let width=innerWidth
function fit(){check(document.documentElement.scrollWidth<=innerWidth,'overflow '+page+memoryTab+' '+document.documentElement.scrollWidth)}
parent.postMessage('memory','*');click('nav:memory');fit();el('.memory-grid summary').click();fit();check(document.querySelectorAll('.memory-grid article').length===25,'memory expansion');click('tab:retrieval')
let a=el('.memory-work>.card'),b=el('.memory-split')
check(b.offsetTop-a.offsetTop-a.offsetHeight>=11,'gap')
fit()
el('[data-setting=semantic]').click();click('save');await wait()
parent.postMessage('toggle','*');check(!g.settings.semantic&&el('#recallMethod').options.length===1,'disable')
click('tab:dreaming');fit()
check(el('.archive+.memory-split'),'nesting')
check(el('#olderDreams').hidden,'fold')
click('dream-more');check(!el('#olderDreams').hidden,'expand')
click('dream-more');check(el('[data-act=dream-more]').getAttribute('aria-expanded')==='false','collapse')
click('nav:logs');await wait();click('health');await wait();fit()
check(el('.journal').innerText.includes('识别成功'),'health')
const defaultMoves=moves;moves=()=>false;springMotion.configure(appearance.motion);
d.work_card={topic:{text:'相机参数'},pending:[{text:'快门怎么调？',until:1790000000}]}
d.imports=[{status:'review',id:'j1',source_format:'telegram',accepted:50,used:7000,checkpoint:50,manifest_hash:'a'.repeat(64)},{status:'queued',id:'j2'},{status:'completed',id:'j3'}]
const api=bridge.apiPost
bridge.apiPost=async (p,v)=>{
 if(p==='import/job/s'){posts.push([p,v]);return v.action==='inspect'?{items:[{id:'k1',key:'茶叶',action:'ADD',layer:'fact',evidence:[{quote:'喜欢龙井',source_id:'b'.repeat(64)}]}]}:{ok:true}}
 if(p==='import/preview/s'&&v.source==='current_astrbot'){posts.push([p,v]);return {preview_id:'native',summary:{skipped:{duplicate:1},implicit:true,provider:'fake',sample:50,eligible:103,auto:{groups:3,call_limit:24,token_limit:60000},sha256:'d'.repeat(64)}}}
 if(p==='import/commit/s'){posts.push([p,v]);d.imports.unshift({id:'auto',auto:true,status:'queued',group:1,groups:3,checkpoint:0,accepted:103,call_limit:24,batch_limit:15,token_limit:60000});return {ok:true,accepted:103}}
 if(p==='import/preview/s')return {preview_id:'k',summary:{skipped:{},actors:[],provider:'fake',sample:1,sha256:'c'.repeat(64)}}
 return api(p,v)
}
click('nav:memory');click('tab:records');fit()
click('trial:inspect:j1');await wait();check(el('[data-pick]'),'trial candidate')
el('[data-pick]').click();click('trial-apply');click('confirm');await wait()
check(posts.some(([p,v])=>v.action==='apply'&&v.approved[0]==='k1'),'trial apply')
for(let a of ['pause:j2','rollback:j3']){click('trial:'+a);click('confirm');await wait();fit()}
click('import-native');click('import-native');await wait();fit()
check(el('#dialog').open&&el('#dialog').innerText.includes('确认角色并分析 50 条'),'native preview')
check(posts.filter(([p,v])=>p==='import/preview/s'&&v.source==='current_astrbot').length===1,'single scan')
check(el('#dialog').innerText.includes('确认并自动导入全部 103 条'),'all records')
click('import-all');click('import-all');await wait();fit()
check(posts.filter(([p,v])=>p==='import/commit/s'&&v.confirm&&v.auto_all&&v.expected===103).length===1,'automatic consent')
check(el('#importHistory').open&&el('#importHistory').innerText.includes('第 1 / 3 组'),'group progress')
click('import-refresh');await wait();fit()
click('import');importDraft={raw:'[]'};click('import-preview');await wait();check(el('[data-act="import-commit"]'),'preview');fit();click('close');await wait()
click('tab:retrieval');fit();check(el('[data-setting=working_memory]'),'card controls')

click('nav:proactive');fit()
check(el('#proOptions').hidden,'disabled controls')
el('[data-pro-switch=natural_close]').click()
el('[data-pro-switch=enabled]').click();fit()
el('#proHistory summary').click();fit()
click('pro-seg-add')
const setPro=(x,v)=>{x.value=v;x.dispatchEvent(new Event('input',{bubbles:true}))}
let seg=el('#proSegments').lastChild
setPro(seg.querySelector('[data-seg=start]'),'13:00');setPro(seg.querySelector('[data-seg=end]'),'02:00')
setPro(el('[data-pro=idle_minutes]'),'65')
click('pro-test');await wait()
check(el('[data-pro=idle_minutes]').value==='65','refresh reset')
click('pro-save');await wait()
check(el('#proHint').textContent.includes('重叠'),'overlap');fit()
setPro(seg.querySelector('[data-seg=start]'),'22:00')
click('nav:home');click('nav:proactive');fit()
check(el('[data-pro=idle_minutes]').value==='65','lost draft')
click('pro-save');await wait();click('confirm');await wait()
check(posts.some(([p,v])=>p==='proactive/s/settings'&&v.confirm&&v.settings.natural_close&&v.settings.segments.length===2&&v.settings.idle_minutes===65),'opt in')

const mockVoice={settings:{enabled:false,service:'svc1',backup:'svc2',mode:'preset',voice:'冰糖',design:'',reference:'',format:'voice',tendency:50,cooldown:90,hour_limit:0,max_segments:2,max_chars:120,day_calls:0,day_chars:0,recording:true,delay:3,emotion:true,intensity:60,speed:100,proactive:false,proactive_start:'09:00',proactive_end:'21:00',proactive_cooldown:3600,cache_hours:24,cache_mb:100,ready:true,revision:12},services:[{id:'svc1',name:'<img src=x>MiMo',provider:'mimo',has_key:true},{id:'svc2',name:'b'.repeat(48),provider:'mimo',has_key:true}],references:[{id:'sample',name:'<b>样本</b>',format:'wav',size:8192,created:1700000000}],records:[{id:'clip',created:1700000000,kind:'preview',status:'preview',model:'mimo-v2.5-tts-voicedesign',chars:10,duration:1.23,ms:812,usage:null,attempts:1,cached:true},{id:'paused',created:1700000020,kind:'reply',status:'fallback',error_message:'<b>失败</b>',attempts:1,cached:false}],today:{calls:2,chars:22},cache_bytes:1000}
const getVoice=bridge.apiGet,postVoice=bridge.apiPost
bridge.apiGet=async p=>p==='voice/s'?structuredClone(mockVoice):getVoice(p)
bridge.apiPost=async (p,v)=>{
 if(p!=='voice/s')return postVoice(p,v)
 posts.push([p,v])
 if(v.action==='settings'){Object.assign(mockVoice.settings,v.settings);mockVoice.settings.revision++}
 if(v.action==='preview'||v.action==='play')return {ok:true,id:'clip',mime:'audio/mpeg',audio_base64:'AA==',cached:true}
 if(v.action==='check')return {ok:true,message:'已鉴权'}
 return {ok:true}
}
click('nav:voice');await wait();fit()
check(el('#vcPanel')&&!el('#vcPanel img'),'voice load and escaping')
click('vc:new');fit()
check(el('#vcKey').type==='password'&&!el('#vcKey').value,'hidden credentials')
el('#vcKey').value='offline-test-key';el('#vcName').value='临时服务';click('vc:service:');await wait()
check(posts.some(([p,v])=>p==='voice/s'&&v.action==='service'&&v.api_key==='offline-test-key')&&!el('#vcKey').value&&!el('#content').innerHTML.includes('offline-test-key')&&!el('#dialog').innerHTML.includes('offline-test-key'),'credential hygiene')
click('vc:check:svc1');await wait()
check(el('#vcHint').textContent==='已鉴权','voice auth')
click('vc:swap');click('vc:toggle:enabled')
click('vc:tab:policy');fit()
setPro(el('[data-vc=max_segments]'),'4');setPro(el('[data-vc=day_calls]'),'12')
click('vc:tab:style');fit();setPro(el('[data-vc=speed]'),'92')
check(el('#vcOut-speed').textContent==='92%','rate')
click('vc:tab:active');fit();click('vc:toggle:proactive')
click('vc:tab:service');fit();check(el('[data-vc=service]').value==='svc2','switch saved draft')
click('vc:save');await wait();check(el('#dialog').open,'consent modal')
click('confirm');await wait()
check(posts.some(([p,v])=>p==='voice/s'&&v.action==='settings'&&v.settings.revision===12&&v.settings.enabled&&v.settings.proactive&&v.settings.max_segments===4&&v.settings.day_calls===12&&v.settings.speed===92&&!('api_key' in v.settings)),'voice consent body')
click('vc:tab:tone');fit()
setPro(el('[data-vc=mode]'),'clone');check(!el('#vc-clone').hidden,'clone')
click('vc:upload');click('vc:reference:');await wait();check(el('#vcDialogHint').textContent.includes('授权'),'consent before upload')
click('close');await wait()
setPro(el('[data-vc=mode]'),'design');check(!el('#vc-design').hidden,'design')
setPro(el('[data-vc=design]'),'清晰柔和');setPro(el('#vcStyle'),'轻声')
setPro(el('#vcLine'),'你好');click('vc:preview');await wait()
check(!posts.some(([p,v])=>p==='voice/s'&&v.action==='preview'),'no preview before consent')
click('confirm');await wait();fit()
check(el('#vcPlayer')&&el('#vcPlayer').src.startsWith('data:audio/mpeg;base64,'),'preview audio')
click('close');await wait()
check(mockVoice.settings.mode==='preset'&&posts.some(([p,v])=>v.action==='preview'&&v.draft.design==='清晰柔和'&&v.revision===13),'draft only')
check(el('#vcStyle').value==='轻声'&&el('#vcLine').value==='你好','audition text retained')
click('vc:play:clip');await wait();const player=el('#vcPlayer')
check(player.src.includes('audio/mpeg'),'playback')
await new Promise((ok,bad)=>{if(player.readyState>=1)return ok();player.onloadedmetadata=ok;player.onerror=()=>bad(Error('decode'))})
check(Math.abs(player.duration-1)<.1,'decoded audio duration')
click('close');await wait()
setPro(el('[data-vc=design]'),'轻柔明快')
click('vc:preview');await wait();click('confirm');await wait();click('close');await wait()
check(mockVoice.settings.mode==='preset'&&posts.some(([p,v])=>v.action==='preview'&&v.draft.design==='轻柔明快'),'second audition')
click('vc:save');await wait();click('confirm');await wait()
check(mockVoice.settings.mode==='design'&&mockVoice.settings.design==='轻柔明快','tone saved')
click('vc:pin:clip');el('#vcName').value='新音色';el('#vcRights').checked=true;click('vc:reference:clip');await wait()
check(posts.some(([p,v])=>p==='voice/s'&&v.action==='pin'&&v.id==='clip'&&v.confirm),'pin')
click('vc:clear');click('confirm');await wait()
check(posts.some(([p,v])=>p==='voice/s'&&v.action==='clear'&&v.kind==='preview'&&v.confirm),'clear')
click('vc:tab:history');fit();check(!el('[data-act="vc:pin:clip"]')&&!el('[data-act="vc:play:clip"]')&&el('#vcPanel').innerText.includes('用量未知'),'history')
for(const mode of ['light','dark','oled','contrast']){chooseMode(mode);for(const tab of Object.keys(vcTabs)){click('vc:tab:'+tab);fit()}}
click('nav:art');await wait();fit();check(el('#artLink'),'gallery')
click('art:prefs');check(el('#artFrequency').value==='100','old default');el('#artFrequency').value='35';el('#artFrequency').dispatchEvent(new Event('input',{bubbles:true}));check(el('#artFrequencyValue').textContent==='35%','live percentage');el('[data-art-setting=art_send]').click();el('#artVision').value='mock';check(el('[data-art-setting=art_scope_cooldown_enabled]').getAttribute('aria-checked')==='true','default scope');check(el('[data-art-setting=art_item_cooldown_enabled]').getAttribute('aria-checked')==='true','default item');check(el('#artScopeSeconds').value==='90'&&el('#artItemMinutes').value==='15','default times');el('[data-art-setting=art_scope_cooldown_enabled]').click();el('#artScopeSeconds').value='5';el('#artItemMinutes').value='2';fit();click('confirm');await wait()
check(g.settings.art_send&&g.settings.art_vision_provider==='mock'&&g.settings.art_frequency===35,'prefs');click('art:prefs');check(el('#artFrequency').value==='35','reopened frequency');check(g.settings.art_scope_cooldown_enabled===false&&g.settings.art_item_cooldown_enabled===true&&el('#artScopeSeconds').value==='5'&&el('#artItemMinutes').value==='2','persist independent cooldown');el('[data-art-setting=art_scope_cooldown_enabled]').click();el('[data-art-setting=art_item_cooldown_enabled]').click();click('confirm');await wait();check(g.settings.art_scope_cooldown_enabled===true&&g.settings.art_item_cooldown_enabled===false&&g.settings.art_scope_cooldown_seconds===5&&g.settings.art_item_cooldown_minutes===2,'reenable preserves numbers')
el('#artLink').value='https://t.me/addstickers/Tiny'
click('art:preview');await wait()
check(el('.artNoteTitle')&&!el('.artNoteTitle img'),'preview')
click('confirm');await wait()
check(posts.some(([p,b])=>p==='packs/s'&&b.token==='preview')&&el('.artProgress'),'pack confirm')
click('art:next');await wait();check(document.querySelectorAll('.artTile').length===1,'next page')
click('art:edit:abc');el('#artTag').value='新的表情';click('confirm');await wait()
check(posts.some(([p,b])=>p==='art/s'&&b.action==='label'&&b.tag==='新的表情'),'tag')
click('art:test');el('#artTest').value='开心';click('confirm');await wait()
check(el('.artTile').innerText.includes('99%'),'test search')
click('art:reset');await wait();click('artUpload');check(el('#artFiles'),'file picker');click('close');await wait()
for(const mode of ['light','dark','oled','contrast']){chooseMode(mode);render();fit();click('art:prefs');fit();check(el('#artScopeSeconds').value==='5'&&el('#artItemMinutes').value==='2','theme cooldown');click('close');await wait()}

click('nav:appearance');await wait()
el('[data-look=motion]').click()
for(const m of ['light','dark','oled','contrast']){chooseMode(m);fit();check(el('#ms-stiffness'),'motion page')}
setPro(el('#ms-mass'),'1.25')
el('#ms-mass').dispatchEvent(new Event('change',{bubbles:true}));await wait()
check(posts.some(([p,v])=>p==='appearance/save'&&v.prefs.motion?.mass===1.25),'motion save')
el('[data-look=reduce]').click();check(appearance.motion.reduced,'reduced')
el('[data-look=reset]').click();check(appearance.motion.mass===1&&!appearance.motion.reduced,'motion reset')
detail.development={prefs:{reflect:true,autonomy:50,speed:40},pending:[],self_map:{},short:2,deep:3,pool:{外向:[]},pool_order:['外向'],diagnostics:{batches:[{at:1700000000,turns:3,attempt:1,status:'processed',extracted:2,accepted:1,rejected:{quote_mismatch:1}}],progress:[{count:2,required:5,dates:2,required_dates:3,reason:'count'}]}}
roleTab=2;click('nav:person');await wait()
check(el('#content').innerText.includes('引文与原文不符')&&el('#content').innerText.includes('有效证据 2 / 5'),'growth diagnostic');fit()
// A single real source can support more than one memory. Never match by title or timestamp.
Object.assign(detail.development,{history:[{title:'摄影线索',id:'h',at:1700000000,proof:['t','missing']}],excerpts:{t:'原文',missing:'另一段'}})
click('nav:memory');await wait();click('tab:records');click('filter:偏好')
setPro(el('#search'),'雨天')
click('detail:0');check(el('dialog [data-act="trace:history:0"]'),'source match')
click('trace:history:0');await wait()
check(page==='person'&&roleTab===5&&el('[data-history="0"].located .proof[open]'),'history jump')
check(el('.proof').textContent.includes('没有同一来源'),'unlinked proof')
click('trace:memoryItem:0');await wait();check(el('#dialog').open&&idx===0,'reverse proof')
click('close');await wait();click('trace:back');await wait()
check(el('#dialog').open&&el('#search').value==='雨天'&&selected==='偏好','back filter and detail')
click('close');await wait();fit()
click('nav:model');await wait()
detail.usage[0].id=41
const budget=el('[data-config=daily_budget]');budget.value='25200'
window.scrollTo(0,240);const topSaved=window.scrollY
click('trace:stats');await wait();fit()
check(el('.tokenLine'),'token detail list')
click('trace:event:row-41');await wait()
check(page==='logs'&&el('[data-event="row-41"].located'),'usage to activity')
click('trace:usage:row-41');await wait()
check(page==='stats'&&el('[data-token="row-41"].located'),'activity to usage')
for(let i=0;i<3;i++){click('trace:back');await wait()}
check(page==='model'&&el('[data-config=daily_budget]').value==='25200'&&Math.abs(window.scrollY-topSaved)<=2,'back scroll and draft')
click('trace:logs');await wait()
health={sid,created:1700000000,checks:[{status:'正常',name:'语义检索',message:'测试'}]};render()
click('trace:retrieval');await wait();check(page==='memory'&&memoryTab==='retrieval','diagnostic settings')
click('trace:back');await wait();check(page==='logs'&&el('.check-grid'),'diagnostic return')
click('nav:voice');await wait();click('vc:tab:history')
click('trace:outcome:0');await wait()
check(el('dialog').innerText.includes('没有对应的决策编号')&&!el('dialog b'),'no guessed decision');fit()
click('trace:policy');await wait();check(vcTab==='policy','policy jump')
click('trace:back');await wait();check(vcTab==='history','history return')
click('nav:person');await wait();click('rp:2')
moves=defaultMoves
const frames=[]
let now=performance.now()
Object.defineProperty(performance,'now',{value:()=>now})
window.requestAnimationFrame=fn=>frames.push(fn)
function step(n=1){for(let i=0;i<n;i++){now+=1000/120;frames.splice(0).forEach(fn=>fn(now))}}
springMotion.configure(appearance.motion)
const sw=el('[data-setting=growth]')
sw.click();await wait();step(7)
check(sw.style.getPropertyValue('--knob')!==''&&springMotion.active.has(sw),'animated switch')
sw.click();await wait();step(100)
check(!sw.style.getPropertyValue('--knob'),'settled switch '+JSON.stringify(springMotion.active.get(sw),(k,v)=>k==='el'?null:v)+' '+sw.style.getPropertyValue('--knob')+' '+now+' '+frames.length)
el('#theme').click();step(6);check(!themePop.hidden&&themePop.style.transform,'menu in')
el('#theme').click();step(3);el('#theme').click();step(110);check(!themePop.hidden,'menu reverse')
el('[data-v3=open-motion]').click();step(100);fit()
const dot=el('#msDot'),preview=el('[data-look=preview]')
preview.click();step(7)
let before={...springMotion.active.get(dot)}
preview.click()
let after=springMotion.active.get(dot)
check(before.x>0&&before.v>0&&before.x===after.x&&before.v===after.v&&after.to===0,'velocity continuous')
step(150);check(!springMotion.active.has(dot),'preview settled')
preview.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,button:0}));step(6)
check(+preview.style.scale<1,'button press')
preview.dispatchEvent(new PointerEvent('pointerup',{bubbles:true}));step(130)
check(preview.style.scale==='','button release')
setPro(el('#ms-speed'),'1.35');step(3)
check(el('#ms-speed').style.getPropertyValue('--lag')!=='0px','range motion')
if(width<800){el('#menu').click();step(6);check(el('#sidebar').style.transform,'side menu');el('#menu').click();step(100)}
modal('测试','测试');step(6);check(el('#dialog').style.transform,'modal in')
click('close');step(8);check(el('#dialog').open,'modal exit');step(140);await wait();check(!el('#dialog').open,'modal done')
el('[data-look=reduce]').click();check(!springMotion.enabled()&&moves(),'manual reduce retains legacy')
el('[data-look=reduce]').click()
for(const mode of ['light','dark','oled','contrast']){
 chooseMode(mode);step(100)
 for(let n=0;n<6;n++){el('[data-look='+(n%2?'motion':'display')+']').click();step(4)}
 step(140);fit()
}
check(!springMotion.active.size,'scheduler idle')
el('#theme').click();step(80)
if(window===parent)check(document.activeElement.getAttribute('aria-checked')==='true','keyboard menu focus')
check(!themePop.hidden&&themePop.querySelector('button[aria-checked=true]')?.offsetWidth,'checked menu item')
document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));step(120)
check(themePop.hidden,'menu Escape');if(window===parent)check(document.activeElement===el('#theme'),'menu focus restored')
check(el('#ms-mass').labels.length&&el('[data-look=reduce]').getAttribute('role')==='switch','motion accessibility')
const box=document.createElement('details')
box.innerHTML='<summary>展开</summary><p>测试列表</p>'
el('#content').append(box)
box.firstChild.click();step(5);box.firstChild.click();step(4);box.firstChild.click();step(140)
check(box.open&&!box.style.height,'list reversal')
box.firstChild.click();step(140);check(!box.open,'list collapsed')
const mediaQuery=window.matchMedia
window.matchMedia=q=>q.includes('prefers-reduced-motion')?{matches:true}:mediaQuery(q)
springMotion.configure(appearance.motion)
check(!springMotion.enabled()&&!moves(),'system reduction')
window.matchMedia=mediaQuery
moves=()=>false;springMotion.configure(appearance.motion)
const queued=[],liveRead=bridge.apiGet
g.scopes.push({id:'s2',label:'Second'})
bridge.apiGet=p=>/^(voice|gallery)[/]/.test(p)?new Promise(resolve=>queued.push({p,resolve})):liveRead(p)
vcTab='service'
click('nav:voice');click('nav:voice')
check(queued.length===1&&!el('#content').innerText.includes('无法读取'),'voice joined')
const selectScope=id=>{el('#scopeSelect').value=id;el('#scopeSelect').dispatchEvent(new Event('change',{bubbles:true}))}
selectScope('s2');check(queued[1].p==='voice/s2','voice scope load')
const newer=structuredClone(mockVoice);newer.services[0].name='Second private service'
queued[1].resolve(newer);await wait();queued[0].resolve(mockVoice);await wait()
check(el('#content').innerText.includes('Second private service')&&!el('#content').innerText.includes('<img src=x>MiMo'),'late voice')
click('nav:art');check(!el('#content').innerText.includes('图库还是空的'),'gallery busy')
selectScope('s');check(queued[3].p==='gallery/s','gallery scope load')
queued[3].resolve({art:[],total:0});await wait();queued[2].resolve(ga);await wait()
check(!el('.artTile')&&el('#content').innerText.includes('图库还是空的'),'late gallery')
bridge.apiGet=liveRead;click('nav:memory');await wait();check(detailScope==='s'&&el('#content').innerText.includes('长期记忆'),'lazy detail')
document.title='PASS '+width
}catch(e){document.title='FAIL '+e+' '+String(e.stack).slice(0,190)}})()"""
js=js.replace("audio_base64:'AA=='","audio_base64:'"+base64.b64encode(samples()).decode()+"'").replace("audio/mpeg","audio/wav")
folder=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
f=Path(folder.name)/'panel.html'
browser=sys.argv[1]
src=Path('views/manage/index.html').read_text('utf8').replace('<script src="/api/plugin/page/bridge-sdk.js"></script>','<script>'+bridge+'</script>')
for width in [1280,1540,390,1024,320]:
 html=src.replace('<head>', '''<head><script>onerror=(msg,src,line)=>parent.postMessage(msg+' '+line,'*');parent.postMessage('boot','*')</script>''')+'<script>'+js+'</script>'
 f.write_text('<title>TEST</title><body style="margin:0"><script>let src='+json.dumps(html.replace("document.title=","parent.postMessage(").replace("'PASS '+width","'PASS '+width,'*')").replace("String(e.stack).slice(0,190)","String(e.stack).slice(0,190),'*')")).replace('</','<\\/')+""";let frame=document.createElement('iframe');frame.sandbox='allow-scripts allow-forms allow-downloads';frame.width="""+str(width)+""";frame.height=920;frame.srcdoc=src;onmessage=({data})=>document.title=data;document.body.append(frame)</script>""",'utf8')
 if width==1280:
  # Chromium may suppress programmatic focus in an unactivated sandboxed iframe.
  # Test real focus transfer and restoration separately on a local top-level page.
  f.write_text(html,'utf8')
 cmd=[browser,'--headless','--no-first-run','--disable-extensions','--disable-background-networking','--disable-gpu','--user-data-dir='+str(f.parent/'edgeV141'),'--window-size='+str(max(600,width))+',1050','--virtual-time-budget=3600',f.as_uri(),'--dump-dom']
 for _ in range(3):
  r=subprocess.run(cmd,capture_output=True,timeout=40)
  if b'<title>PASS' in r.stdout or b'<title>FAIL' in r.stdout:break
 print(width,r.stdout.decode('utf8','ignore').split('<title>')[1].split('</title>')[0][:300] if r.stdout else r.stderr[-240:])


 assert b'<title>PASS' in r.stdout, width
folder.cleanup()
