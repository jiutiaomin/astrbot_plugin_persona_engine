"""Entry-point contract harness: fake dependencies, real main.py. Not live AstrBot."""
import asyncio, importlib, json, pathlib, sys, tempfile, types, unittest, logging
from contextlib import contextmanager
class Event:
 event_kind="message"
 is_at_or_wake_command=True
 def __init__(self,text="我喜欢蓝色",mid="1",private=True):
  self.message_str=text;self.message_obj=types.SimpleNamespace(message_id=mid,message_str=text,message=[Plain(text)])
  self.unified_msg_origin="tg:FriendMessage:1";self.private=private;self.extra={};self.stopped=False
 def get_platform_id(self):return "tg"
 def get_platform_name(self):return "telegram"
 def get_sender_id(self):return "1"
 def get_self_id(self):return "bot"
 def is_private_chat(self):return self.private
 def get_message_str(self):return self.message_str
 def get_extra(self,k,default=None):return self.extra.get(k,default)
 def set_extra(self,k,v):self.extra[k]=v
 async def send_typing(self):pass
 def stop_event(self):self.stopped=True
class Plain:
 def __init__(self,text):self.text=text
class Image:
 def __init__(self,file="",url="",path=""):self.file=file;self.url=url or file;self.path=path
class TextPart:
 def __init__(self,text):self.text=text
 def mark_as_temp(self):self.temp=True;return self
class Filter:
 CustomFilter=type("CustomFilter",(),{})
 def __getattr__(self,n):return lambda *a,**kw:lambda f:f
class FakeRequest:
 username="admin";body={}
 async def json(self,default=None):return self.body
class Context:
 def __init__(self):
  self.routes={};self.persona_manager=types.SimpleNamespace(resolve_selected_persona=self.persona);self.calls=0
 async def persona(self,**kw):return "p1",None,False
 def register_web_api(self,path,handler,methods,desc):self.routes[path]=handler
 async def get_current_chat_provider_id(self,umo):return "fake"
 def get_config(self,umo):return {"agent":{"runtime":"astrbot"},"provider_settings":{"wake_prefix":""}}
 async def llm_generate(self,**kw):
  self.calls+=1;x=json.loads(kw["prompt"])["sources"][0]
  return types.SimpleNamespace(completion_text=json.dumps({"schema":1,"memory_proposals":[{"action":"ADD","subject_actor":"user","evidence":[{"source_id":x["id"],"quote":x["text"]}],"key":"color","kind":"preference"}]}),usage=types.SimpleNamespace(input=10,output=5))
class AdapterTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.orig={}
  request=FakeRequest();self.request=request
  mods={"astrbot":{},"astrbot.api":{"logger":logging.getLogger("test"),"AstrBotConfig":dict},"astrbot.api.event":{"filter":Filter(),"AstrMessageEvent":Event},"astrbot.api.star":{"Context":Context,"Star":type("Star",(),{"__init__":lambda obj,context:setattr(obj,"context",context)}),"StarTools":types.SimpleNamespace(get_data_dir=lambda n:pathlib.Path(self.tmp.name))},"astrbot.api.provider":{"ProviderRequest":object,"LLMResponse":object},"astrbot.api.agents":{"TextPart":TextPart},"astrbot.api.web":{"request":request,"json_response":lambda d,**kw:d,"error_response":lambda msg,**kw:{"error":msg,**kw}},"astrbot.api.message_components":{"Plain":Plain,"Image":Image}}
  for k,attrs in mods.items():
   self.orig[k]=sys.modules.get(k);m=types.ModuleType(k);m.__dict__.update(attrs);sys.modules[k]=m
  root=pathlib.Path(__file__).resolve().parents[1];name="persona_engine_testpkg";pkg=types.ModuleType(name);pkg.__path__=[str(root)];sys.modules[name]=pkg
  self.mod=importlib.import_module(name+".main");self.context=Context();self.plugin=self.mod.PersonaEngine(self.context,{"batch_turns":4,"merge":True,"merge_min_seconds":1.0,"merge_max_seconds":1.0})
 async def asyncTearDown(self):
  await self.plugin.terminate()
  for key,old in self.orig.items():
   if old is None:sys.modules.pop(key,None)
   else:sys.modules[key]=old
  for k in list(sys.modules):
   if k.startswith("persona_engine_testpkg"):sys.modules.pop(k,None)
  self.tmp.cleanup()
 async def test_appearance_routes(self):
  self.request.username="guest"
  self.assertEqual((await self.plugin.web_appearance())["status_code"],403)
  self.assertEqual((await self.plugin.web_save_appearance())["status_code"],403)
  self.request.username="admin"
  self.assertIsNone((await self.plugin.web_appearance())["prefs"])
  self.request.body={"prefs":dict(mode="light",character="dragon",wall="mist",colors={},glass=29,wallBlur=7,tint=20,glow=8,mask=76)}
  self.assertTrue((await self.plugin.web_save_appearance())["ok"])
  self.assertEqual((await self.plugin.web_appearance())["prefs"],self.request.body["prefs"])
  self.request.body={"growth":True}
  self.assertIn("error",await self.plugin.web_save_appearance())
 async def test_entry_background_and_web(self):
  event=Event();req=types.SimpleNamespace(extra_user_content_parts=[])
  await self.plugin.before(event,req);self.assertTrue(req.extra_user_content_parts[0].temp)
  await self.plugin.done(event,None,types.SimpleNamespace(role="assistant"))
  await asyncio.gather(*list(self.plugin.tasks))
  sid=event.get_extra("pe_scope")
  await self.plugin.analyze(sid,True)
  self.assertEqual(self.context.calls,1)
  d=await self.plugin.web_detail(sid);self.assertEqual(d["memories"][0]["text"],event.message_str);self.assertEqual(d["state"]["tokens_in"],10)
  self.request.username="not-admin";self.assertEqual((await self.plugin.web_detail(sid))["status_code"],403)
  self.request.username="admin";self.request.body={"action":"edit","text":"蓝色"}
  self.assertTrue((await self.plugin.web_memory(sid,d["memories"][0]["id"]))["ok"])
  self.request.body={"action":"delete"};self.assertTrue((await self.plugin.web_memory(sid,d["memories"][0]["id"]))["ok"])
  self.assertEqual((await self.plugin.web_detail(sid))["memories"],[])
  self.assertTrue((await self.plugin.web_backup())["ok"])
 async def test_group_and_urgent(self):
  req=types.SimpleNamespace(extra_user_content_parts=[])
  await self.plugin.before(Event(private=False),req);self.assertEqual(req.extra_user_content_parts,[])
  e=Event("我不想活");await self.plugin.before(e,req);self.assertEqual(req.extra_user_content_parts,[])
  await self.plugin.done(e,None,types.SimpleNamespace(role="assistant"));self.assertFalse(self.plugin.store.pending(e.get_extra("pe_scope")))
 async def test_merge_entry(self):
  e1,e2=Event("第一句","1"),Event("第二句","2")
  calls=[]
  for e in (e1,e2):
   async def send(ev=e):calls.append(ev)
   e.send_typing=send
   await self.plugin.observe_arrival(e)
   await e.send_typing()  # stock AstrBot invokes this before the waiting hook
  self.assertFalse(calls)
  a=asyncio.create_task(self.plugin.waiting(e1));await asyncio.sleep(.02)
  b=asyncio.create_task(self.plugin.waiting(e2));await asyncio.gather(a,b)
  leaders=[e for e in (e1,e2) if not e.stopped]
  self.assertEqual(len(leaders),1)
  self.assertEqual(calls,leaders)
  self.assertFalse(any(hasattr(ev,"_pe_hold") for ev in [e1,e2]))
  self.assertEqual(leaders[0].message_str,e1.get_extra("pe_merged")[0][1]+"\n"+e1.get_extra("pe_merged")[1][1] if e1.get_extra("pe_merged") else e2.get_extra("pe_merged")[0][1]+"\n"+e2.get_extra("pe_merged")[1][1])
  self.assertEqual([x[0] for x in leaders[0].get_extra("pe_merged")],["1","2"])

 async def test_active_tools_and_budget(self):
  ev=Event("我喜欢雨天");req=types.SimpleNamespace(extra_user_content_parts=[])
  await self.plugin.before(ev,req);await self.plugin.done(ev,None,types.SimpleNamespace(role="assistant"))
  await asyncio.gather(*list(self.plugin.tasks));sid=ev.get_extra("pe_scope")
  await self.plugin.analyze(sid,True)
  rows=json.loads(await self.plugin.search_memory(ev,"雨天"))
  self.assertEqual(rows[0]["quote"],"我喜欢雨天")
  self.assertIn("雨天",await self.plugin.get_memory(ev,rows[0]["id"]))
  self.assertEqual(await self.plugin.search_memory(ev,"雨天"),"当前回忆不可用。")
  other=Event();other.set_extra("pe_scope","wrong")
  self.assertEqual(await self.plugin.search_memory(other,"雨天"),"当前回忆不可用。")
  self.plugin.cfg.update(daily_budget=15,budget_enabled=True)
  self.plugin.store.record(sid,"next","我喜欢晴天","fake")
  await self.plugin.analyze(sid,True)
  self.assertEqual(self.context.calls,1)
  self.assertEqual(len(self.plugin.store.pending(sid)),1)
 async def test_import_web_confirm_and_scope(self):
  sid=await self.plugin.key(Event());self.plugin.cfg["analysis_provider"]="fake"
  self.plugin.store.ensure("wrong","tg / bot / user2 / role","role")
  self.request.body={"kind":"chat","format":"telegram","actor":"user1","raw":json.dumps({"id":1,"messages":[{"id":22,"from_id":"user1","date_unixtime":1700000000,"text":"旧记忆"}]})}
  self.request.username="unauthorized"
  self.assertEqual((await self.plugin.web_import_preview(sid))["status_code"],403)
  self.request.username="admin"
  preview=await self.plugin.web_import_preview(sid)
  self.assertEqual(preview["summary"]["accepted"],1)
  self.assertEqual(self.plugin.store.pending(sid),[])
  self.request.body={"preview_id":preview["preview_id"],"confirm":False}
  self.assertIn("error",await self.plugin.web_import_commit(sid))
  self.request.body["confirm"]=True
  self.assertEqual((await self.plugin.web_import_commit("wrong"))["status_code"],403)
  self.plugin.schedule=lambda *a,**kw:None
  result=await self.plugin.web_import_commit(sid)
  self.assertEqual(result["accepted"],1)
  self.assertEqual(self.plugin.store.pending(sid),[])
  self.assertEqual(len(self.mod.jobs.pending(self.plugin.store,sid,True)),1)
  self.assertEqual((await self.plugin.web_import_commit(sid))["status_code"],403)
 async def test_state_and_settings_web(self):
  self.plugin.store.ensure("s","label")
  self.request.body={"values":{"mood":.4,"trust":52},"options":{"mood_decay_minutes":120}}
  self.request.username="no"
  self.assertEqual((await self.plugin.web_state("s"))["status_code"],403)
  self.request.username="admin"
  self.assertTrue((await self.plugin.web_state("s"))["ok"])
  self.assertEqual(self.plugin.store.state("s")["trust"],52)
  class Cfg(dict):
   async def save_config_async(self):return True
  self.plugin.cfg=Cfg(self.plugin.cfg)
  self.request.body={"typing_min":100,"typing_max":20}
  self.assertIn("error",await self.plugin.web_settings())
  self.request.body={"merge_mode":"sliding","merge_seconds":2.0,"merge_max_wait":4.0,"delay_mode":"fixed","delay_max":3.0}
  self.assertTrue((await self.plugin.web_settings())["ok"])
  self.assertEqual(self.plugin.cfg["merge_mode"],"sliding")
 async def test_budget_switch_default_persistence_and_analysis(self):
  # Old config missing switch defaults OFF; explicitly enabled config enforces it.
  sid="budget-test";self.plugin.store.ensure(sid,"synthetic","p1")
  self.plugin.store.record(sid,"one","camera project","fake")
  with self.plugin.store.db() as c:c.execute("UPDATE scopes SET model='fake' WHERE id=?",(sid,))
  self.plugin.cfg["daily_budget"]=10
  self.plugin.store.log_usage(sid,"fake",(11,3),"analysis","reported")
  self.assertFalse((await self.plugin.web_scopes())["settings"]["budget_enabled"])
  self.assertFalse(await self.plugin.background_budget_blocked())
  self.plugin.cfg["budget_enabled"]=True
  self.assertTrue(await self.plugin.background_budget_blocked())
  await self.plugin.analyze(sid,True);self.assertEqual(self.context.calls,0)
  self.assertEqual(len(self.plugin.store.pending(sid)),1)
  outer=self;path=pathlib.Path(self.tmp.name)/"test-config.json"
  class Cfg(dict):
   async def save_config_async(cfg):path.write_text(json.dumps(cfg));return True
  self.plugin.cfg=Cfg(self.plugin.cfg)
  self.request.body={"budget_enabled":"false"}
  self.assertIn("error",await self.plugin.web_settings())
  self.request.body={"budget_enabled":False}
  self.assertTrue((await self.plugin.web_settings())["ok"])
  self.assertEqual(self.plugin.cfg["daily_budget"],10)
  self.assertFalse(await self.plugin.background_budget_blocked())
  await self.plugin.analyze(sid,True);self.assertEqual(self.context.calls,1)
  self.assertEqual(self.plugin.store.usage_today(),29)
  self.assertEqual(self.plugin.store.pending(sid),[])
  await self.plugin.terminate()
  self.plugin=self.mod.PersonaEngine(self.context,Cfg(json.loads(path.read_text())))
  self.assertFalse(await self.plugin.background_budget_blocked())
  self.assertEqual((await self.plugin.web_scopes())["settings"]["daily_budget"],10)
  self.request.body={"budget_enabled":True}
  self.assertTrue((await self.plugin.web_settings())["ok"])
  self.assertTrue(await self.plugin.background_budget_blocked())
  self.plugin.cfg["daily_budget"]=0
  self.assertFalse(await self.plugin.background_budget_blocked())
 async def test_budget_blocks_background_index_not_foreground_recall(self):
  sid="index-test";self.plugin.store.ensure(sid,"synthetic","p1")
  with self.plugin.store.db() as c:c.execute("UPDATE scopes SET model='fake' WHERE id=?",(sid,))
  self.plugin.cfg.update(daily_budget=10,budget_enabled=True,embedding_provider="fake-embedding")
  calls=[]
  async def vec(text):calls.append(text);return [1.0,0.0]
  self.context.get_provider_by_id=lambda ep:types.SimpleNamespace(model="synthetic")
  self.plugin.vector=vec
  self.plugin.store.record(sid,"one","camera project","fake")
  await self.plugin.analyze(sid,True)
  self.assertEqual(self.context.calls,1);self.assertEqual(calls,[])
  self.assertTrue(await self.plugin.background_budget_blocked())
  self.request.body={"query":"camera","method":"vector"}
  self.assertNotIn("error",await self.plugin.web_search(sid));self.assertEqual(len(calls),1)
  self.plugin.cfg["budget_enabled"]=False
  self.plugin.store.record(sid,"two","camera project revised","fake")
  await self.plugin.analyze(sid,True)
  self.assertEqual(self.context.calls,2);self.assertGreater(len(calls),1)
 async def test_unload_cancels(self):
  await self.plugin.initialize();self.assertTrue(self.plugin.tasks);await self.plugin.terminate();self.assertFalse(self.plugin.tasks)

 async def test_retrieval_entry(self):
  p=self.plugin
  p.cfg.update(merge=True,automatic=True,memory=True,embedding_provider="fake")
  calls=[]
  async def embed(q):calls.append(q);return [1.,0.]
  provider=types.SimpleNamespace(model="v1",get_embedding=embed)
  self.context.get_provider_by_id=lambda ep:provider
  event=Event("你好")
  await p.observe_arrival(event)
  await event.send_typing()
  self.assertTrue(event.get_extra("pe_typing_held"))
  req=types.SimpleNamespace(extra_user_content_parts=[],contexts=[])
  sid=await p.key(event,req)
  p.store.add_manual(sid,"饮料","preference","最爱乌龙茶")
  await p.before(event,req)
  self.assertEqual(calls,[])
  self.assertNotIn("quoted_user_evidence",req.extra_user_content_parts[-1].text)
  await p.index_scope(sid,p.vector_key())
  self.assertEqual(p.store.index_batch(sid,p.vector_key())[1],1)
  await p.before(Event("喝点什么"),req)
  self.assertIn("最爱乌龙茶",req.extra_user_content_parts[-1].text)
  req.contexts=[{"role":"user","content":"最爱乌龙茶"}]
  await p.before(Event("喝点什么"),req)
  self.assertNotIn("最爱乌龙茶",req.extra_user_content_parts[-1].text)
  provider.provider_config={"embedding_dimensions":1024}
  self.assertEqual(p.store.index_batch(sid,p.vector_key())[1],0)
  provider.provider_config={}
  provider.model="v2"
  self.assertEqual(p.store.index_batch(sid,p.vector_key())[1],0)
  async def fail(q):raise TimeoutError()
  provider.get_embedding=fail
  req.contexts=[]
  await p.before(Event("乌龙茶"),req)
  self.assertIn("最爱乌龙茶",req.extra_user_content_parts[-1].text)
  self.assertEqual(p.reports[sid]["mode"],"关键词回退")

 async def test_noise_and_stale_index(self):
  p=self.plugin
  s=p.store
  s.ensure("s","test")
  mid=s.add_manual("s","饮料","preference","我喜欢咖啡")
  for q in ("你好","早上好！","我今天去火星种土豆了","我喜欢猫","量子色动力学"):
   self.assertEqual(s.recall("s",q),[],q)
  s.set_vector("s",mid,"old",[1.,0.],"different text")
  self.assertEqual(s.index_batch("s","old")[1],0)
  self.assertTrue(s.recall("s","我喜欢什么"))
  self.assertTrue(s.recall("s","咖啡"))

 async def test_art(self):
  from PIL import Image
  import io,base64
  p=self.plugin
  event=Event()
  sid=await p.key(event)
  event.set_extra("pe_scope",sid)
  b=io.BytesIO();Image.new("RGB",(16,16),"red").save(b,"PNG")
  self.request.body=dict(action="upload",tag="开心",data=base64.b64encode(b.getvalue()).decode())
  for _ in range(2):self.assertTrue((await p.web_art(sid))["ok"])
  self.assertEqual(len(p.gallery.list(sid)),1)
  self.assertFalse(p.gallery.list("another"))
  self.assertEqual(await p.choose_expression(event,"开心","only"),"不用表情")
  p.cfg["art_send"]=True
  sent=[]
  async def photo(**kw):sent.append(kw)
  event.message_obj.raw_message=types.SimpleNamespace(message=types.SimpleNamespace(chat=types.SimpleNamespace(type="private",id=1),reply_photo=photo))
  r=types.SimpleNamespace(chain=[Plain("text")],is_llm_result=lambda:True)
  event.get_result=lambda:r
  await p.offer_art(event,types.SimpleNamespace(extra_user_content_parts=[],func_tool=types.SimpleNamespace(get_tool=lambda name:object())),sid)
  await p.choose_expression(event,"开心","only")
  await p.trace_llm_response(event,types.SimpleNamespace(role="assistant"))
  await p.before_send(event)
  self.assertEqual(len(sent),1);self.assertEqual(r.chain,[])
  self.assertFalse(p.gallery.pick(sid,"开心","",None))
  self.assertEqual(p.gallery.list(sid)[0]["uses"],1)

 async def test_native_typing_exclusions(self):
  p=self.plugin
  for event in [Event("/help"),Event(private=False),Event("救命")]:
   await p.observe_arrival(event)
   self.assertNotIn("send_typing",vars(event))
  p.cfg.update(merge=True,typing=False,merge_strategy="legacy",merge_seconds=.2)
  event=Event()
  await p.observe_arrival(event)
  await event.send_typing()
  self.assertTrue(event.get_extra("pe_typing_held"))
  await p.waiting(event)
  self.assertNotIn("send_typing",vars(event))
  self.assertFalse(p.diag.typing)

 async def test_semantic_pause_resume_and_diagnostics(self):
  p=self.plugin
  class Cfg(dict):
   async def save_config_async(self):return True
  p.cfg=Cfg(p.cfg,embedding_provider="embed")
  calls=[]
  async def embedding(text):calls.append(text);return [1.,0.]
  self.context.get_provider_by_id=lambda _:types.SimpleNamespace(get_embedding=embedding,model="v1")
  sid=await p.key(Event())
  p.store.add_manual(sid,"topic","preference","喜欢乌龙茶")
  await p.initialize()
  await p.index_scope(sid,p.vector_key())
  self.assertEqual(len(calls),1)
  self.request.body={"semantic":False}
  self.assertTrue((await p.web_settings())["ok"])
  self.assertEqual(p.vector_key(),"")
  self.assertIsNone(await p.vector("private"))
  await p.before(Event("乌龙茶"),types.SimpleNamespace(extra_user_content_parts=[]))
  self.assertEqual(p.reports[sid]["mode"],"关键词")
  self.request.body={"query":"乌龙茶","method":"hybrid"}
  result=await p.web_search(sid)
  self.assertTrue(result["memories"])
  self.assertEqual(result["method"],"keyword")
  self.request.body["method"]="vector"
  self.assertIn("error",await p.web_search(sid))
  self.assertIn("error",await p.check_vector())
  p.diag.note("other","other","other-scope")
  report=await p.web_health(sid)
  self.assertNotIn("other-scope",str(report))
  self.assertNotIn("乌龙茶",str(report))
  self.assertEqual(len(calls),1)
  self.assertEqual(p.cfg["embedding_provider"],"embed")
  self.request.body={"semantic":True}
  await p.web_settings()
  self.assertEqual(p.store.index_batch(sid,p.vector_key())[1],1)
  report=await p.web_health(sid)
  self.assertEqual(len(calls),2)
  self.assertFalse([x for x in report["checks"] if x["status"]=="异常"],report)
  p.diag.workers["index"].cancel()
  async def broken(text):raise TimeoutError()
  self.context.get_provider_by_id=lambda _:types.SimpleNamespace(get_embedding=broken,model="v1")
  failed=await p.web_health(sid)
  self.assertGreaterEqual(sum(x["status"]=="异常" for x in failed["checks"]),2)
  self.request.username="guest"
  for route in (p.web_health,p.web_gallery):
   self.assertEqual((await route(sid))["status_code"],403)

 async def test_art_sticker_and_failure(self):
  import io
  from PIL import Image
  p=self.plugin
  p.cfg.update(merge=False,art_send=True,art_learn=True,semantic=False)
  ev=Event()
  sid=await p.key(ev)
  ev.set_extra("pe_scope",sid)
  image=io.BytesIO()
  Image.new("RGB",(4,4),"blue").save(image,"WEBP")
  async def download():return image.getvalue()
  async def file():return types.SimpleNamespace(download_as_bytearray=download)
  st=types.SimpleNamespace(is_animated=False,is_video=False,get_file=file,emoji="开心",file_id="sticker",file_unique_id="unique")
  async def fail(**kwargs):raise TimeoutError()
  msg=types.SimpleNamespace(chat=types.SimpleNamespace(type="private",id=1),sticker=st,reply_sticker=fail)
  ev.message_obj.raw_message=types.SimpleNamespace(message=msg)
  await p.learn_sticker(ev,sid)
  data=await p.web_gallery(sid)
  self.assertEqual(len(data["art"]),1)
  self.assertNotIn("sticker",data["art"][0])
  self.assertNotIn("art",await p.web_detail(sid))
  await p.waiting(ev)
  self.assertIs(ev.get_extra("enable_streaming"),False)
  result=types.SimpleNamespace(chain=[Plain("backup")],is_llm_result=lambda:True)
  ev.get_result=lambda:result
  await p.offer_art(ev,types.SimpleNamespace(extra_user_content_parts=[],func_tool=types.SimpleNamespace(get_tool=lambda name:object())),sid)
  await p.choose_expression(ev,"开心","only")
  await p.trace_llm_response(ev,types.SimpleNamespace(role="assistant"))
  await p.before_send(ev)
  self.assertTrue(result.chain)
  self.assertTrue(p.diag.recent(sid)[0]["warning"])
  called=[]
  async def send(**kwargs):called.append(kwargs["sticker"])
  msg.reply_sticker=send
  # Timeout is indeterminate. The same event must never try another delivery.
  self.assertEqual(await p.choose_expression(ev,"开心","after"),"不用表情")
  self.assertFalse(called)
  # Unknown first send now observes the configured cooldown across turns.
  self.assertTrue(p.bridge.cooling(sid,data["art"][0]["id"]))
  p.cfg.update(art_scope_cooldown_enabled=False,art_item_cooldown_enabled=False)
  ev=Event(mid="new-turn")
  ev.message_obj.raw_message=types.SimpleNamespace(message=msg)
  ev.get_result=lambda:result
  ev.set_extra("pe_scope",sid)
  await p.waiting(ev)
  await p.offer_art(ev,types.SimpleNamespace(extra_user_content_parts=[],func_tool=types.SimpleNamespace(get_tool=lambda name:object())),sid)
  await p.choose_expression(ev,"开心","after")
  await p.trace_llm_response(ev,types.SimpleNamespace(role="assistant"))
  await p.before_send(ev)
  self.assertFalse(called)
  await p.trace_sent(ev)
  self.assertEqual(called,["sticker"])
  result=await p.web_backup()
  backup=p.gallery.path.parent/("art-"+result["file"])
  self.assertTrue(backup.exists())
  self.assertTrue(self.mod.Gallery(backup).exists(sid))
