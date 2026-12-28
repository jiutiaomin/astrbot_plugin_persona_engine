// Run by native_voice_contract.py with real local route payloads, without a network.
const [fs,vm,path,assert]=['fs','vm','path','assert'].map(k=>require(k))
const read=f=>fs.readFileSync(path.join(process.argv[2],f),'utf8')
const sdk=read('astrbot/dashboard/plugin_page_bridge.js')
const frame=read('dashboard/src/components/plugins/PluginViewFrame.vue')
const cases=frame.slice(frame.indexOf('if (action === "api:get")'),frame.indexOf('if (action === "files:upload")'))
assert(cases.includes('api:post'))
const {view,preview,play}=JSON.parse(fs.readFileSync(0,'utf8'))
let listen,send,body
const origin='https://offline.invalid'
const window={location:{origin},addEventListener:(kind,cb)=>{if(kind==='message')listen=cb},
 parent:{postMessage:m=>{if(m.kind==='request')send(m).catch(e=>{throw e})}}}
vm.runInNewContext(sdk,{window})
send=vm.runInNewContext('(async message=>{const {action,requestId}=message;'+cases+'})',{
 buildPluginApiPath:p=>p,axios:{get:async()=>({data:view}),post:async()=>({data:body})},
 sendBridgeResponse:(requestId,ok,data)=>listen({source:window.parent,origin,
   data:{kind:'response',channel:'astrbot-plugin-page',requestId,ok,data}})})
;(async()=>{
 const bridge=window.AstrBotPluginView
 assert((await bridge.apiGet('voice/test')).previews.length===1)
 body={id:'old',mime:'audio/mpeg',data:play.audio_base64}
 assert.equal(typeof await bridge.apiPost('voice/test',{}),'string')
 for(const sample of [preview,play]){
  body=sample
  const result=await bridge.apiPost('voice/test',{})
  assert.equal(result.id,preview.id)
  assert.equal(result.mime,'audio/mpeg')
  assert(Buffer.from(result.audio_base64,'base64').length>300)
 }
})().catch(e=>{console.error(e);process.exitCode=1})
