import asyncio, json, tempfile, time, unittest, types
from pathlib import Path
import evolution as ev
from engine import Store, Engine
import test_adapter

class Growth(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.addCleanup(self.tmp.cleanup)
  self.path=Path(self.tmp.name)/"db"
  self.db=Store(self.path)
  self.db.ensure("s","role","role")
  ev.adapt(self.db,"s","温柔、外向、独立","one")
  self.flags=dict(growth=True,core_hash="one",emotion=True)
 def get(self):
  return ev.profile(self.db,"s",True)
 def signal(self,i,kind="性格",topic="外向",text="偏爱逆光摄影",q="光线",days=2):
  msg=str(i)
  self.db.record("s",msg,"讨论光线和构图"+msg,"model",time.time()-(20-i)*days*86400)
  turns=self.db.pending("s")
  data={"emotions":{"开心":.8,"生气":False},"emotion_source":msg,
        "signals":[dict(kind=kind,topic=topic,text=text,confidence=.92,quote=q,source_id=msg,direction=1)]}
  return self.db.apply_analysis("s",turns,data,self.flags)
 def command(self,action,**kw):
  return ev.manage(self.db,"s",dict(action=action,rev=self.get()["rev"],**kw),"one")
 def test_diagnostics_scope_privacy_and_windows(self):
  self.assertEqual(self.get()["diagnostics"]["batches"],[])
  self.signal(0,q="不可匹配的原文")
  self.signal(1)
  p=self.get()
  info=p["diagnostics"]
  a,b=info["batches"]
  self.assertEqual((a["accepted"],b["extracted"],b["accepted"]),(1,1,0))
  self.assertEqual(b["rejected"],{"quote_mismatch":1})
  self.assertNotIn("原文",str(info))
  self.assertEqual(p["pool_order"],["外向"])
  self.assertEqual(info["progress"][0]["reason"],"count")
  self.assertEqual(info["progress"][0]["required"],5)
  self.db.ensure("other","role","role")
  self.assertFalse(ev.profile(self.db,"other",True)["diagnostics"]["batches"])
  for i in range(2,6):self.signal(i)
  self.assertEqual(self.get()["diagnostics"]["batches"][0]["applied"],1)
  for i in range(31):
   self.db.record("s","extra"+str(i),"新对话","m",time.time())
   self.db.apply_analysis("s",self.db.pending("s"),{"signals":[]} if i%2 else {},self.flags)
  rows=self.get()["diagnostics"]["batches"]
  self.assertEqual(len(rows),30)
  self.assertEqual([r["status"] for r in rows[:2]],["missing","empty"])
  self.assertEqual([r["extracted"] for r in rows[:2]],[None,0])

 def test_repeat_not_evidence(self):
  for i in range(7):
   self.db.record("s",str(i),"一模一样的讨论","m",time.time()-(9-i)*86400)
   self.db.apply_analysis("s",self.db.pending("s"),{"signals":[dict(kind="性格",topic="外向",direction=1,confidence=.9,quote="讨论",source_id=str(i))]},self.flags)
  self.assertEqual(len(self.get()["pool"]["外向"]),1)
  self.assertEqual(self.get()["values"]["外向"],75)
 def test_new_exclusion_and_recovery(self):
  self.flags["local_core"]="不喜欢摄影"
  for i in range(6):self.signal(i,"兴趣","摄影")
  self.assertNotIn("兴趣·摄影",self.get()["pool"])
  self.flags["local_core"]="好奇"
  for i in range(6,12):self.signal(i,"兴趣","摄影")
  ev.adapt(self.db,"s","不喜欢摄影","new")
  self.assertNotIn("摄影",str(ev.voice(self.get(),{"growth":True},"摄影")))
  ev.adapt(self.db,"s","好奇","again")
  self.assertEqual(self.get()["self_map"]["兴趣·摄影"]["status"],"稳定")
 def test_switches_and_invalid_numbers(self):
  for value in (101,-1,True,float("inf")):
   with self.assertRaises(ValueError):self.command("prefs",values={"expression":value})
  self.command("prefs",values={"decay":False,"reflect":False})
  self.signal(1)
  p=self.get()
  self.assertFalse(p["pool"])
  self.assertEqual(ev.feelings(p,time.time()+86400),p["levels"])
 def test_change_and_core(self):
  for i in range(5):self.signal(i)
  p=self.get()
  self.assertGreater(p["values"]["外向"],75)
  self.assertLessEqual(p["values"]["外向"],75.5)
  ev.adapt(self.db,"s","外向温柔、独立。","two")
  self.assertEqual(self.get()["values"],p["values"])
  ev.adapt(self.db,"s","内向、冷淡，独立","three")
  new=self.get()
  self.assertLess(new["values"]["外向"],30)
  self.assertGreaterEqual(len(new["history"]),len(p["history"]))
  self.assertEqual(new["values"]["独立"],75)
  self.assertFalse(new["pending"])
 def test_trait_major_reject(self):
  with self.db.db() as c:
   p=ev.read(c,"s");p["values"]["外向"]=85;ev.write(c,"s",p)
  for i in range(5):self.signal(i)
  x=self.get()["pending"][0]
  self.command("reject",id=x["id"])
  self.assertEqual(self.get()["values"]["外向"],85)
  self.assertFalse(self.get()["pending"])
 def test_preference_approval_and_revert(self):
  for i in range(5):self.signal(i,"偏好","摄影")
  for i in range(5,10):self.signal(i,"偏好","摄影","偏爱顺光摄影")
  p=self.get()
  self.assertEqual(p["self_map"]["偏好·摄影"]["text"],"偏爱逆光摄影")
  self.command("accept",id=p["pending"][0]["id"])
  self.assertEqual(self.get()["self_map"]["偏好·摄影"]["text"],"偏爱顺光摄影")
  self.command("rollback",id=self.get()["history"][0]["id"])
  self.assertEqual(self.get()["self_map"]["偏好·摄影"]["text"],"偏爱逆光摄影")
  ev.adapt(self.db,"s","不喜欢摄影","two")
  self.assertEqual(self.get()["self_map"]["偏好·摄影"]["status"],"受核心限制")
 def test_goal_lifecycle(self):
  for i in range(3):self.signal(i,"目标","构图","了解构图")
  for status in ("已暂停","进行中","已完成"):
   self.command("status",key="目标·构图",status=status)
   self.assertEqual(self.get()["self_map"]["目标·构图"]["status"],status)
 def test_synthetic_evidence_and_import_excluded(self):
  for i in range(6):self.signal(i,q="伪造")
  self.assertFalse(self.get()["pool"])
  self.db.record("s","t","原文","m")
  turns=self.db.pending("s")
  with self.db.db() as c:c.execute("UPDATE turns SET origin='import' WHERE id='t'")
  turns=self.db.pending("s")
  p=self.get()
  self.assertTrue(self.db.apply_analysis("s",turns,{"emotions":{"生气":.4}},self.flags))
  self.assertEqual(p["rev"],self.get()["rev"])
 def test_mood_switch_and_decay(self):
  self.signal(1)
  p=self.get()
  self.assertEqual(p["levels"]["生气"],0)
  self.assertAlmostEqual(ev.feelings(p,p["at"]+3600)["开心"],p["feelings"]["开心"]/2,3)
  engine=Engine(self.db,{"growth":True,"emotion":True})
  self.assertIn("开心",asyncio.run(engine.context("s","你好",None,"one")))
  self.command("prefs",values={"voice":False})
  ctx=asyncio.run(engine.context("s","你好",None,"one"))
  self.assertNotIn("开心",ctx)
  self.assertNotIn("fictional_mood",ctx)
  self.assertIn("立场",ctx)
  self.assertIn("开心",str(ev.voice(self.get(),engine.config,"test",True)))
  self.assertGreater(self.get()["levels"]["开心"],0)
  with self.assertRaises(ValueError):ev.manage(self.db,"s",dict(action="prefs",rev=p["rev"],values={"voice":True}))
 def test_v4_migration(self):
  with self.db.db() as c:
   c.execute("DROP TABLE development")
   c.execute("pragma user_version=4")
  state=Store(self.path)
  self.assertEqual(state.state("s")["persona_id"],"role")
  self.assertEqual(len(list(self.path.parent.glob("backup-pre-v5-*.sqlite3"))),1)
 def test_goal_proof_removed(self):
  for i in range(3):self.signal(i,"目标","构图","了解构图")
  with self.db.db() as c:ev.invalidate(c,"s",{"1"})
  self.assertEqual(self.get()["self_map"]["目标·构图"]["status"],"待复核")

class Entry(unittest.IsolatedAsyncioTestCase):
 async def test_unload_drains_db(self):
  h=test_adapter.AdapterTests()
  await h.asyncSetUp()
  self.addAsyncCleanup(h.asyncTearDown)
  bot=h.plugin
  started=asyncio.Event()
  loop=asyncio.get_running_loop()
  closed=[]
  def slow():
   with bot.store.db() as c:
    c.execute("SELECT 1")
    loop.call_soon_threadsafe(started.set)
    time.sleep(.12)
   closed.append(True)
  bot.spawn(bot.engine.call(slow))
  await asyncio.wait_for(started.wait(),3)
  await bot.terminate()
  self.assertEqual(closed,[True])
  p=bot.store.path
  renamed=p.rename(p.with_suffix(".closed"))
  self.assertEqual(Store(renamed).previous_version,6)

 async def test_actual_hooks_and_settings(self):
  h=test_adapter.AdapterTests()
  await h.asyncSetUp()
  self.addAsyncCleanup(h.asyncTearDown)
  bot=h.plugin
  bot.cfg["growth"]=True
  async def native(pid):return types.SimpleNamespace(system_prompt="温柔、独立")
  h.context.persona_manager.get_persona=native
  event=test_adapter.Event()
  req=types.SimpleNamespace(extra_user_content_parts=[])
  await bot.before(event,req)
  self.assertIn("立场",req.extra_user_content_parts[0].text)
  sid=event.get_extra("pe_scope")
  await bot.done(event,None,types.SimpleNamespace(role="assistant"))
  await asyncio.gather(*list(bot.tasks))
  await bot.analyze(sid,True)
  self.assertEqual(h.context.calls,1)
  p=(await bot.web_detail(sid))["development"]
  self.assertTrue(p["ready"])
  h.request.body={"action":"prefs","rev":p["rev"],"values":{"voice":False}}
  h.request.username="other"
  self.assertEqual((await bot.web_development(sid))["status_code"],403)
  h.request.username="admin"
  self.assertTrue((await bot.web_development(sid))["ok"])
  self.assertFalse((await bot.web_detail(sid))["development"]["prefs"]["voice"])

