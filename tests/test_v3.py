import asyncio,importlib,json,sys,types,tempfile,time,unittest,pathlib,sqlite3
from engine import Store,Engine,scope_id
from debounce import Debouncer
from native_persona import NativePersona,digest
root=pathlib.Path(__file__).resolve().parents[1]
pkg=types.ModuleType("pe_import_test");pkg.__path__=[str(root)];sys.modules[pkg.__name__]=pkg
parse_import=importlib.import_module(pkg.__name__+".importer").parse_import

class V3(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.store=Store(pathlib.Path(self.temp.name)/"db");self.a="s";self.b="other"
  self.store.ensure(self.a,"telegram / b / user / role","role")
  self.store.ensure(self.b,"telegram / b / other / role2","role2")
 def tearDown(self):self.temp.cleanup()
 def test_telegram_explicit_sender(self):
  raw=json.dumps({"messages":[{"id":1,"from_id":"user1","date_unixtime":"1000","text":"雨天"},{"id":2,"from_id":"bot","date_unixtime":"1001","text":"助手"},{"id":3,"from_id":"user1","date_unixtime":"1002","text":"密码"},{"id":4,"from_id":"user1","date_unixtime":"1000","text":"雨天"}]})
  rows,summary=parse_import(raw,"chat","telegram","user1")
  self.assertEqual(len(rows),2);self.assertEqual(summary["skipped"]["duplicate"],0);self.assertEqual(summary["skipped"]["sensitive"],1)
  self.assertEqual(rows[0]["created"],1000)
  self.assertEqual(parse_import(raw,"chat","telegram","")[1]["accepted"],0)
  self.assertEqual(self.store.import_rows(self.a,"chat",rows)["accepted"],2)
  self.assertEqual(self.store.import_rows(self.a,"chat",rows)["duplicates"],2)
  self.assertEqual(self.store.state(self.a)["turns"],0)
  self.assertEqual(self.store.pending(self.a)[0]["origin"],"import")
  self.assertEqual(self.store.pending(self.b),[])
 def test_historical_correction_cannot_replace_live(self):
  self.store.record(self.a,"live1","现在我喜欢晴天","m",now=2000)
  self.store.apply_analysis(self.a,self.store.pending(self.a),{"memories":[{"key":"天气","layer":"preference","source_id":"live1","quote":"现在我喜欢晴天"}]}, {})
  orig=self.store.list_mem(self.a,True)[0]
  rows,_=parse_import(json.dumps([{"role":"user","timestamp":1000,"text":"现在我喜欢雨天"}]),"chat","json")
  self.store.import_rows(self.a,"chat",rows)
  t=self.store.pending(self.a)[0];old=self.store.state(self.a)
  self.store.apply_analysis(self.a,[t],{"memories":[{"key":"天气","layer":"preference","source_id":t["id"],"quote":t["text"],"action":"UPDATE","target_id":orig["id"]}],"mood_delta":.2,"relationship_delta":{"trust":.3},"growth":"温和","open_topic":"past"}, {})
  self.assertEqual(self.store.list_mem(self.a,True)[0]["id"],orig["id"])
  self.assertEqual(self.store.state(self.a)["trust"],old["trust"])
  self.assertEqual(self.store.state(self.a)["last_at"],old["last_at"])
  self.assertEqual(self.store.state(self.a)["open_topic"],old["open_topic"])
  self.assertTrue(any(x["status"]=="disputed" for x in self.store.list_mem(self.a)))
  self.assertEqual(self.store.import_summary(self.a)[0]["pending"],0)
 def test_old_structured_provenance_and_time(self):
  rows,_=parse_import(json.dumps([{"key":"颜色","layer":"preference","text":"喜欢绿色"}]),"memory","json")
  self.store.import_rows(self.a,"memory",rows)
  m=self.store.list_mem(self.a)[0];self.assertIsNone(m["occurred_at"])
  self.assertTrue(m["source_id"].startswith("archive:"));self.assertEqual(self.store.pending(self.a),[])
 def test_legacy_mcomp_private_and_needs_review(self):
  base={"id":"old1","scope":"private","visibility":"private_pair","session_id":"qq:FriendMessage:1","memory_type":"stable_fact","reality_level":"real_user_fact","content":"旧偏好","created_at":"2025-01-01T00:00:00Z"}
  header={"record_type":"header","format":"astrbot-memory-jsonl","version":1,"plugin":"astrbot_plugin_memory_companion"}
  records=[header,{"record_type":"memory","data":base},{"record_type":"memory","data":{**base,"id":"old2","scope":"group","group_id":"g"}},{"record_type":"memory","data":{**base,"id":"old3","session_id":"other"}}]
  rows,summary=parse_import("\n".join(map(json.dumps,records)),"memory","mcomp","qq:FriendMessage:1")
  self.assertEqual(len(rows),1);self.assertTrue(rows[0]["requires_review"])
  self.store.import_rows(self.a,"memory",rows)
  self.assertEqual(self.store.list_mem(self.a)[0]["status"],"disputed")
  self.assertFalse(self.store.recall(self.a,"旧偏好"))
 def test_astrbot_export_unknown_individual_time_and_role(self):
  rows,_=parse_import(json.dumps({"cid":"c","user_id":"tg:FriendMessage:1","created_at":"2025-01-01","content":[{"role":"user","content":[{"type":"text","text":"旧聊天"}]},{"role":"assistant","content":"不导入"},{"role":"user","content":"另一段"}]}),"chat","astrbot","tg:FriendMessage:1")
  self.assertEqual([r["created"] for r in rows],[None,None])
  self.store.import_rows(self.a,"chat",rows)
  self.assertEqual([x["text"] for x in self.store.pending(self.a)],["旧聊天","另一段"])
  rows,_=parse_import(json.dumps({"cid":"c","user_id":"tg:GroupMessage:1","content":[{"role":"user","content":"群聊"}]}),"chat","astrbot","tg:GroupMessage:1")
  self.assertEqual(rows,[])
 def test_state_limits(self):
  self.assertTrue(self.store.set_state(self.a,{"affection":88,"familiarity":50,"trust":75,"rapport":66,"mood":.5},{"mood_decay_minutes":120,"relationship_step":.1}))
  self.assertEqual(self.store.state(self.a)["trust"],75)
  self.assertEqual(self.store.state(self.b)["trust"],0)
  with self.assertRaises(ValueError):self.store.set_state(self.a,{"mood":float("nan")},{})
  with self.assertRaises(ValueError):self.store.set_state(self.a,{"trust":101},{})
  self.assertFalse(self.store.set_state("wrong",{"trust":1},{}))
 def test_import_only_does_not_flush_live(self):
  self.store.record(self.a,"live","新消息","m")
  rows,_=parse_import(json.dumps([{"role":"user","timestamp":1000,"text":"旧消息"}]),"chat","json")
  self.store.import_rows(self.a,"chat",rows)
  self.assertEqual(self.store.pending(self.a)[0]["origin"],"live")
  self.assertEqual(self.store.pending(self.a,12,True)[0]["origin"],"import")

class V2Migration(unittest.TestCase):
 def test_v2_to_v3_keeps_evidence(self):
  from contextlib import closing
  with tempfile.TemporaryDirectory() as t:
   p=pathlib.Path(t)/"db"
   with closing(sqlite3.connect(p)) as c,c:
    c.executescript((pathlib.Path(__file__).parent/"fixtures"/"v2.sql").read_text())
    c.execute("INSERT INTO scopes(id,label) VALUES('s','tg / b / u / persona')")
    c.execute("INSERT INTO memories(id,scope,layer,key,text,evidence,source_id,created,updated) VALUES('m','s','fact','travel','奈良','奈良','t',123,124)")
    c.execute("INSERT INTO memory_evidence VALUES('m','t','奈良',123)")
   store=Store(p)
   self.assertEqual(store.get_mem("s","m")["sources"][0]["quote"],"奈良")
   self.assertEqual(len(list(p.parent.glob("backup-pre-v3-*.sqlite3"))),1)
   self.assertEqual(store.state("s")["persona_id"],"")
   self.assertEqual(store.import_summary("s"),[])
class Native(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(pathlib.Path(self.tmp.name)/"db");self.store.ensure("s","tg / bot / user / dedicated","dedicated")
  self.p=types.SimpleNamespace(persona_id="dedicated",system_prompt="original",tools=["tool"],skills=["skill"])
  class Manager:
   def __init__(self,p):self.p=p;self.calls=[]
   async def get_all_personas(self):return [self.p]
   async def get_persona(self,pid):
    if pid!=self.p.persona_id:raise ValueError("unknown")
    return self.p
   async def update_persona(self,**kw):self.calls.append(kw);self.p.system_prompt=kw["system_prompt"]
  self.manager=Manager(self.p);self.native=NativePersona(self.manager,self.store)
 async def asyncTearDown(self):self.tmp.cleanup()
 async def test_sync_rollback_conflict(self):
  original=await self.native.read("s","dedicated")
  with self.assertRaises(ValueError):await self.native.read("s","other")
  with self.assertRaises(ValueError):await self.native.save("s","dedicated","wrong","core",["温和"],True,True)
  result=await self.native.save("s","dedicated",original["hash"],"core",["温和"],True,True)
  self.assertTrue(result["ok"]);self.assertEqual(self.p.tools,["tool"])
  self.assertEqual(set(self.manager.calls[-1]),{"persona_id","system_prompt"})
  self.assertTrue(await self.native.auto("s","简洁,private user data"))
  self.assertNotIn("private user data",self.p.system_prompt);self.assertEqual(self.p.system_prompt.count("<!-- PersonaEngine:"),1)
  self.p.system_prompt+=" external change"
  with self.assertRaises(ValueError):await self.native.auto("s","温和")
  with self.assertRaises(ValueError):await self.native.read("s","dedicated")
 async def test_shared_persona_no_auto(self):
  self.store.ensure("other","tg / bot / other / dedicated","dedicated")
  orig=await self.native.read("s","dedicated");self.assertTrue(orig["shared"])
  with self.assertRaises(ValueError):await self.native.save("s","dedicated",orig["hash"],"core",["温和"],True,True)
  self.assertEqual(self.manager.calls,[])
 async def test_versions_rollback(self):
  o=await self.native.read("s","dedicated")
  await self.native.save("s","dedicated",o["hash"],"new",["温和"],False,True)
  version=self.store.persona_versions("s")[0]["id"]
  await self.native.rollback("s","dedicated",version,digest(self.p.system_prompt),True)
  self.assertEqual(self.p.system_prompt,"original")

class Merge(unittest.IsolatedAsyncioTestCase):
 async def test_sliding_merge_max_count(self):
  d=Debouncer();out=[]
  a=asyncio.create_task(d.submit("s",1,.08,out.extend,2,"sliding",.2))
  await asyncio.sleep(.02)
  b=asyncio.create_task(d.submit("s",2,.08,out.extend,2,"sliding",.2))
  self.assertEqual(await a,False);self.assertEqual(await b,True);self.assertEqual(out,[1,2])
