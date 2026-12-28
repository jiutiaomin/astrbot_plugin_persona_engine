import sqlite3,tempfile,unittest,time,asyncio
from contextlib import closing
from pathlib import Path
from engine import Store,Engine,scope_id

class MemoryV2(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)/"db";self.s=Store(self.p)
  self.a=scope_id("tg","bot","u","role1");self.b=scope_id("tg","bot","u","role2");self.c=scope_id("tg","bot","v","role1")
  for x in (self.a,self.b,self.c):self.s.ensure(x,x)
 def tearDown(self):self.tmp.cleanup()
 def add(self,msg,mid,action="ADD",target="",quote=None,scope=None,summary=""):
  scope=scope or self.a;self.s.record(scope,mid,msg,"m")
  self.s.apply_analysis(scope,self.s.pending(scope),{"memories":[{"key":"偏好天气","layer":"preference","action":action,"target_id":target,"summary":summary,"evidence":[{"source_id":mid,"quote":quote if quote is not None else msg}]}]}, {})
  return self.s.list_mem(scope)
 def test_english_update_boundary(self):
  old=self.add("我喜欢雨天","1")[0]
  self.add("I know sunshine","2","UPDATE",old["id"])
  self.assertEqual(self.s.recall(self.a,"雨天")[0]["id"],old["id"])
 def test_layer_change(self):
  old=self.add("我喜欢雨天","1")[0]
  self.s.record(self.a,"2","现在要买伞","m")
  self.s.apply_analysis(self.a,self.s.pending(self.a),{"memories":[{"key":"偏好天气","layer":"task","action":"UPDATE","target_id":old["id"],"evidence":[{"source_id":"2","quote":"现在要买伞"}]}]}, {})
  self.assertTrue(self.s.recall(self.a,"雨天"))
 def test_expression(self):
  self.s.set_state(self.a,{"mood":-.9,"trust":85},{})
  engine=Engine(self.s,{})
  def reply(q):return asyncio.run(engine.context(self.a,q))
  self.assertIn("生气",reply("你好"))
  self.assertIn("坦率",reply("你好"))
  self.assertNotIn("生气",reply("紧急求助"))
  engine.config.update(emotion=False,relationship=False)
  self.assertNotIn("角色回复语气",reply("你好"))
 def test_budget_hit(self):
  self.add("我喜欢雨天","1"*40)
  result=asyncio.run(Engine(self.s,{"context_chars":110}).context(self.a,"雨天"))
  self.assertNotIn("quoted_user_evidence",result)
  self.assertEqual(self.s.list_mem(self.a)[0]["hits"],0)
 def test_v2_exact_evidence_and_correction(self):
  old=self.add("我喜欢雨天","1",summary="喜欢雨天")[0]
  self.add("现在我更喜欢晴天","2","UPDATE",old["id"],summary="喜欢晴天")
  self.assertEqual(self.s.get_mem(self.a,old["id"])["status"],"superseded")
  self.assertEqual(self.s.list_mem(self.a,True)[0]["supersedes"],old["id"])
  self.assertFalse(any(x["id"]==old["id"] for x in self.s.recall(self.a,"雨天")))
  self.assertTrue(self.s.recall(self.a,"晴天"))
  self.assertIsNone(self.s.get_mem(self.b,old["id"]))
  self.assertFalse(self.s.recall(self.c,"晴天"))
 def test_conflict_and_protected(self):
  old=self.add("我喜欢雨天","1")[0]
  self.s.memory_status(self.a,old["id"],"protect")
  rows=self.add("现在我更喜欢晴天","2","UPDATE",old["id"])
  new=next(x for x in rows if x["id"]!=old["id"])
  self.assertEqual(new["status"],"disputed")
  self.assertFalse(self.s.memory_status(self.a,new["id"],"approve"))
  self.s.memory_status(self.a,old["id"],"unprotect")
  self.assertTrue(self.s.memory_status(self.a,new["id"],"approve"))
  self.assertFalse(self.s.get_mem(self.a,old["id"])["active"])
 def test_multi_evidence_and_reject_other_scope(self):
  self.s.record(self.a,"1","喜欢雨天","m");self.s.record(self.a,"2","喜欢听雨声","m")
  self.s.record(self.b,"3","另一角色私密文本","m")
  base={"key":"雨声","layer":"preference","summary":"喜欢雨天和雨声","evidence":[{"source_id":"1","quote":"喜欢雨天"},{"source_id":"2","quote":"喜欢听雨声"}]}
  self.s.apply_analysis(self.a,self.s.pending(self.a),{"memories":[{**base,"evidence":base["evidence"]+[{"source_id":"3","quote":"另一角色私密文本"}]},base]}, {})
  rows=self.s.list_mem(self.a);self.assertEqual(len(rows),1);self.assertEqual(len(self.s.evidence(self.a,rows[0]["id"])),2)
  self.assertEqual(self.s.evidence(self.b,rows[0]["id"]),[])
 def test_chinese_short_and_fts_fallback(self):
  for i,q in enumerate(["雨天","小鱼","奈良"]):
   self.s.record(self.a,str(i),"我喜欢"+q,"m")
   self.s.apply_analysis(self.a,self.s.pending(self.a),{"memories":[{"key":q,"layer":"fact","source_id":str(i),"quote":"我喜欢"+q}]},{})
  for q in ("雨天","小鱼","奈良"):
   self.assertIn(q,self.s.recall(self.a,q)[0]["text"])
   self.s.fts=False
   self.assertIn(q,self.s.recall(self.a,q)[0]["text"])
 def test_manual_entry_source_and_conflict(self):
  mid=self.s.add_manual(self.a,"天气偏好","preference","喜欢雨天")
  self.assertTrue(mid);self.assertTrue(self.s.get_mem(self.a,mid)["source_id"].startswith("manual:"))
  self.assertEqual(self.s.get_mem(self.a,mid)["sources"][0]["quote"],"喜欢雨天")
  self.assertIsNone(self.s.get_mem(self.b,mid))
  second=self.s.add_manual(self.a,"天气偏好","preference","喜欢晴天")
  self.assertEqual(self.s.get_mem(self.a,second)["status"],"disputed")
 def test_safe_semantic_merge_proposal(self):
  old=self.add("我喜欢雨天","1")[0]
  rows=self.add("下雨的时候我很开心","2","CONFIRM",old["id"])
  pending=next(x for x in rows if x["id"]!=old["id"])
  self.assertEqual(pending["status"],"merge_pending")
  self.assertEqual(len(self.s.evidence(self.a,old["id"])),1)
  self.assertFalse(self.s.memory_status(self.b,pending["id"],"merge"))
  self.assertTrue(self.s.memory_status(self.a,pending["id"],"merge"))
  self.assertEqual(len(self.s.evidence(self.a,old["id"])),2)
  self.assertEqual(self.s.get_mem(self.a,old["id"])["text"],"我喜欢雨天")
  self.assertEqual(self.s.get_mem(self.a,pending["id"])["status"],"merged")
 def test_relation_bounded_and_no_absence_penalty(self):
  self.s.record(self.a,"1","hello","m")
  self.s.apply_analysis(self.a,self.s.pending(self.a),{"relationship_delta":{"rapport":99,"affection":.2,"trust":"invalid"}},{})
  state=self.s.state(self.a)
  self.assertEqual(state["rapport"],.3)
  self.assertEqual(state["affection"],.2)
  self.assertEqual(state["trust"],0)
  self.s.dream(self.a,time.time()+3600*24*365)
  self.assertEqual(self.s.state(self.a)["rapport"],.3)
 def test_budget_logs(self):
  self.s.log_usage(self.a,"m",(10,5),"analysis","reported");self.s.log_usage(self.a,"m",(None,None),"analysis","unknown")
  self.s.log_usage(self.a,"m",(1000,1000),"chat","reported")
  self.assertEqual(self.s.usage_today(),15)
 def test_delete_shared_evidence(self):
  self.s.record(self.a,"1","喜欢雨天和小鱼","m")
  self.s.apply_analysis(self.a,self.s.pending(self.a),{"memories":[{"key":k,"layer":"fact","source_id":"1","quote":q} for k,q in [("天气","喜欢雨天"),("鱼类","小鱼")]]},{})
  rows=self.s.list_mem(self.a);self.assertEqual(len(rows),2)
  self.s.modify(self.a,rows[0]["id"])
  with self.s.db() as c:self.assertIsNotNone(c.execute("SELECT id FROM turns WHERE id='1'").fetchone())
  self.s.modify(self.a,rows[1]["id"])
  with self.s.db() as c:self.assertIsNone(c.execute("SELECT id FROM turns WHERE id='1'").fetchone())

class Migration(unittest.TestCase):
 def test_from_v1(self):
  # Real schema exported from v0.1.0 base archive, inserted synthetic row.
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/"db"
   with closing(sqlite3.connect(p)) as c, c:
    c.executescript((Path(__file__).parent/"fixtures"/"v1.sql").read_text())
    c.execute("INSERT INTO scopes(id,label) VALUES('s','synthetic')")
    c.execute("INSERT INTO turns(id,scope,text,created,processed) VALUES('t','s','我喜欢奈良',123,1)")
    c.execute("INSERT INTO memories(id,scope,layer,key,text,evidence,source_id,created,updated) VALUES('m','s','fact','旅行','我喜欢奈良','我喜欢奈良','t',124,125)")
   s=Store(p);self.assertEqual(len(list(p.parent.glob("backup-pre-v2-*.sqlite3"))),1);self.assertEqual(s.recall("s","奈良")[0]["id"],"m")
   self.assertEqual(s.evidence("s","m")[0]["source_at"],123)
   self.assertEqual(Store(p).evidence("s","m")[0]["quote"],"我喜欢奈良")

