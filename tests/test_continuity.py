import json,time,types,unittest
import test_adapter as h
import continuity as ct

class Work(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=h.AdapterTests()
        await self.h.asyncSetUp()
        self.p=self.h.plugin
        self.s=await self.p.key(h.Event())
    async def asyncTearDown(self):await self.h.asyncTearDown()
    async def test_steer_and_stale(self):
        first=h.Event("快门怎么调？","one")
        await self.p.observe_arrival(first)
        await self.p.observe_arrival(first)
        self.assertEqual(len(self.p.store.pending(self.s)),1)
        req=types.SimpleNamespace(extra_user_content_parts=[])
        await self.p.before(first,req)
        await self.p.before(first,req)
        self.assertEqual(len(req.extra_user_content_parts),1)
        self.assertIn('"now"',req.extra_user_content_parts[0].text)
        await self.p.observe_arrival(h.Event("换个话题","two"))
        await self.p.done(first,None,types.SimpleNamespace(role="assistant",completion_text="答应给示例"))
        await self.p.trace_sent(first)
        await self.p.trace_sent(first)
        card=ct.snapshot(self.p.store,self.s)
        self.assertIsNone(card["topic"])
        self.assertFalse(card["pending"])
        self.assertFalse(ct.snapshot(self.p.store,self.s,time.time()+90000))
        with self.p.store.db() as c:
            self.assertEqual(c.execute("SELECT status FROM delivery_log").fetchall()[0][0],"sent_any")
            self.assertEqual(c.execute("select count(*) from source_events").fetchone()[0],2)
    async def test_projection_clock(self):
        rows=[]
        for i in range(45):
            rows.extend([dict(role="user",content=[dict(type="text",text="相机"+str(i)),dict(type="text",text="<system_reminder>旧时钟</system_reminder>")]),dict(role="tool",content="工具"),dict(role="user",_turn_continuation=True,content="生成文字")])
        before=json.dumps(rows)
        recent=ct.clean(ct.recent(rows),lambda _:False)
        self.assertEqual(recent,["相机"+str(i) for i in range(30,45)])
        req=types.SimpleNamespace(contexts=rows,extra_user_content_parts=[h.TextPart("<system_reminder>Current datetime: 00:01</system_reminder>")])
        calls=[]
        async def emb(q):calls.append(q)
        self.p.vector_key=lambda:"mock"
        self.p.vector=emb
        ev=h.Event("那个呢")
        await self.p.before(ev,req)
        await self.p.search_memory(ev,"那个呢 相机44")
        self.assertEqual(calls,["那个呢 相机44"])
        self.assertEqual(before,json.dumps(rows))
        self.assertNotIn('"now"',req.extra_user_content_parts[-1].text)
        self.assertNotIn("旧时钟",req.extra_user_content_parts[-1].text)
    async def test_bounded(self):
        for i in range(6):await self.p.observe_arrival(h.Event("明天计划"+str(i)+"？",str(i)))
        self.assertEqual(len(ct.snapshot(self.p.store,self.s)["pending"]),3)
        for i in range(9):self.p.store.add_manual(self.s,"计划"+str(i),"fact","计划"+str(i)+"a"*460)
        self.assertLessEqual(len(await self.p.engine.context(self.s,"记得以前计划吗")),3200)
    async def test_correction(self):
        self.p.store.add_manual(self.s,"饮料","preference","我喜欢喝咖啡")
        req=types.SimpleNamespace(extra_user_content_parts=[])
        await self.p.before(h.Event("更正，我不再喝咖啡"),req)
        self.assertNotIn("我喜欢喝咖啡",req.extra_user_content_parts[0].text)

