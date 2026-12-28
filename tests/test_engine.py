import unittest,tempfile,time,asyncio
from pathlib import Path
from engine import Store,Engine,scope_id,urgent,lexical,parse_analysis,cosine
class Tests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.s=Store(Path(self.t.name)/"db.sqlite");self.a=scope_id("tg1","bot","alice","p1");self.b=scope_id("tg2","bot","alice","p1");self.s.ensure(self.a,"a");self.s.ensure(self.b,"b")
 def tearDown(self):self.t.cleanup()
 def add(self,scope="a",text="我喜欢蓝色",mid="m1",key="color",replace=False):
  s=self.a if scope=="a" else self.b;self.s.record(s,mid,text,"model")
  turns=self.s.pending(s)
  self.s.apply_analysis(s,turns,{"memories":[{"source_id":mid,"quote":text,"layer":"preference","key":key,"replace":replace}]},{})
 def test_isolation_recall(self):
  self.add();self.assertTrue(self.s.recall(self.a,"蓝色"));self.assertFalse(self.s.recall(self.b,"蓝色"))
 def test_exact_evidence(self):
  self.s.record(self.a,"x","abc","m");self.s.apply_analysis(self.a,self.s.pending(self.a),{"memories":[{"source_id":"x","quote":"made up","layer":"fact","key":"test"}]},{});self.assertFalse(self.s.list_mem(self.a))
 def test_dedupe_and_update(self):
  self.add();self.add(mid="m2");self.assertEqual(len(self.s.list_mem(self.a)),1);self.add(mid="m3",text="现在我更喜欢绿色",replace=True);self.assertEqual(len(self.s.list_mem(self.a,True)),1)
 def test_embedding(self):
  self.add();r=self.s.list_mem(self.a)[0];self.s.set_vector(self.a,r["id"],"vector",[1,0]);self.assertTrue(self.s.recall(self.a,"unknown",[1,0],"vector"));self.assertFalse(self.s.recall(self.a,"unknown",[1,0],"other"))
 def test_edit_delete(self):
  self.add();mid=self.s.list_mem(self.a)[0]["id"];self.assertFalse(self.s.modify(self.b,mid,"wrong"));self.assertTrue(self.s.modify(self.a,mid,"我喜欢绿"));self.assertEqual(self.s.list_mem(self.a)[0]["text"],"我喜欢绿");self.s.modify(self.a,mid);self.assertFalse(self.s.list_mem(self.a))
 def test_scope_identity(self):
  self.assertNotEqual(scope_id("tg","bot","u","p1"),scope_id("tg","bot","u","p2"))
 def test_idempotent(self):
  self.assertTrue(self.s.record(self.a,"a","text","m"));self.assertFalse(self.s.record(self.a,"a","text","m"))
 def test_urgent(self):self.assertTrue(urgent("我不想活了"));self.assertTrue(urgent("emergency"));self.assertFalse(urgent("hi"))
 def test_context(self):
  self.add();e=Engine(self.s,{});c=asyncio.run(e.context(self.a,"蓝色"));self.assertIn("我喜欢蓝色",c);self.assertNotIn("我喜欢蓝色",asyncio.run(e.context(self.b,"蓝色")))
 def test_backup(self):
  self.add();p=Path(self.t.name)/"backup.sqlite";self.s.backup(p);self.assertTrue(Store(p).list_mem(self.a))
 def test_parse(self):
  self.assertEqual(parse_analysis('{}'),{});self.assertRaises(ValueError,parse_analysis,'[]')
 def test_dream(self):
  self.s.record(self.a,"a","昨天吃苹果","m");self.s.apply_analysis(self.a,self.s.pending(self.a),{"memories":[{"source_id":"a","quote":"昨天吃苹果","layer":"episode","key":"apple"}]},{});self.s.dream(self.a,time.time()+91*86400);self.assertFalse(self.s.list_mem(self.a,True));self.assertTrue(self.s.list_mem(self.a,False))
