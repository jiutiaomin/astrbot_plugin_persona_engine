import json,sqlite3,tempfile,time,unittest
from pathlib import Path
from contextlib import closing
import test_adapter
import jobs, shadow
from engine import Store
from test_v3 import parse_import

class Queue(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"db"
        self.db=Store(self.path)
        self.db.ensure("s","scope","p")
    def test_v5_fixture(self):
        p=self.path.parent/"five"
        with closing(sqlite3.connect(p)) as c:
            c.executescript((Path(__file__).parent/"fixtures/v5.sql").read_text("utf8"))
        db=Store(p)
        self.assertEqual(db.previous_version,5)
        self.assertEqual(Store(p).previous_version,6)
        with closing(sqlite3.connect(next(p.parent.glob("backup-pre-v6*.sqlite3")))) as old,db.db() as c:
            self.assertEqual(old.execute("pragma user_version").fetchone()[0],5)
            for table in ("memories","turns","scopes","memory_evidence","development"):
                cols=[r[1] for r in old.execute("pragma table_info("+table+")")]
                sql="select "+",".join(cols)+" from "+table
                self.assertEqual(old.execute(sql).fetchall(),list(map(tuple,c.execute(sql))))
            self.assertFalse(c.execute("pragma foreign_key_check").fetchall())
            self.assertEqual(c.execute("select count(*) from source_events").fetchone()[0],1)
    def test_bounded_retry(self):
        self.db.record("s","a","雨天","m")
        for now in (100,116,150):
            batch=jobs.pending(self.db,"s",False,now)
            lease=jobs.claim(self.db,"s",batch,200,now)
            with self.db.db() as c:
                for _ in range(2):jobs.settle(c,"s",lease,"m",(10,20),"invalid",now)
            self.assertFalse(jobs.pending(self.db,"s",False,now+1))
        self.db.record("s","b","晴天","m")
        self.assertEqual([r["id"] for r in jobs.pending(Store(self.path),"s")],["b"])
        self.assertEqual(len(self.db.detail("s")["usage"]),3)
        import growth_trace
        with self.db.db() as c:
            rows=growth_trace.recent(c,"s")
        self.assertEqual([(x["attempt"],x["retry"]) for x in rows],[(3,False),(2,True),(1,True)])
        self.assertTrue(all(x["failed"] and x["status"]=="invalid_batch" for x in rows))
    def test_interrupted(self):
        self.db.record("s","a","雨天","m")
        jobs.claim(self.db,"s",jobs.pending(self.db,"s"),200,100)
        self.assertFalse(jobs.pending(Store(self.path),"s",False,300))
        self.assertEqual(self.db.detail("s")["usage"][0]["status"],"interrupted")
    def test_native(self):
        m=dict(id=9,platform_id="tg",umo="tg:FriendMessage:1",conversation_id="abc",persona_id="p")
        event=dict(conversation_ref=9,type="message.appended",created_at=1700000000,event_id="a",payload=dict(message=dict(role="user",content="你好呀")))
        data=dict(conversations_v3=[m],conversation_events=[event,dict(event,type="context.rebased"),dict(event,payload=dict(message=dict(role="assistant",content="bad")))])
        rows,_=parse_import(json.dumps(data),"chat","astrbot",m["umo"])
        self.assertEqual(len(rows),1)
        self.assertIsNone(rows[0]["created"])
        self.assertTrue(rows[0]["requires_review"])
        self.assertFalse(parse_import(json.dumps(data),"chat","astrbot","tg:FriendMessage:2")[0])
    def test_windows_time(self):
        from source_normalizer import timestamp,iso
        for t in (None,1,0,-1,float("nan"),1e99,"2026-01-01T00:00"):self.assertEqual(iso(t),"未知")
        self.assertEqual(timestamp("2026-03-08T03:00:00-04:00")-timestamp("2026-03-08T01:59:00-05:00"),60)

class Trial(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=test_adapter.AdapterTests()
        await self.h.asyncSetUp()
        self.p=self.h.plugin
        self.s=await self.p.key(test_adapter.Event())
        self.db=self.p.store
        self.p.cfg["analysis_provider"]="fake"
    async def asyncTearDown(self):await self.h.asyncTearDown()
    async def start(self):
        raw=json.dumps(dict(type="personal_chat",id=1,messages=[dict(id=i+1,from_id="user1",date_unixtime=1700000000+i,text="旧话题"+str(i)) for i in range(55)]))
        self.h.request.body=dict(kind="chat",format="telegram",actor="user1",raw=raw)
        prev=await self.p.web_import_preview(self.s)
        self.assertEqual(prev["summary"]["sample"],50)
        self.assertEqual(self.h.context.calls,0)
        self.h.request.body=dict(confirm=True,preview_id=prev["preview_id"])
        self.p.schedule=lambda *a:None
        return (await self.p.web_import_commit(self.s))["job_id"]
    async def test_50(self):
        jid=await self.start()
        def control(action,approved=()):return shadow.control(self.db,self.s,jid,action,approved)
        control("pause")
        await self.p.analyze(self.s,True,True)
        self.assertEqual(self.h.context.calls,0)
        control("resume")
        for _ in range(7):await self.p.analyze(self.s,True,True)
        self.assertEqual(self.h.context.calls,5)
        j=self.db.import_summary(self.s)[0]
        self.assertEqual((j["checkpoint"],j["used"],j["status"]),(50,75,"review"))
        self.assertFalse(self.db.list_mem(self.s))
        self.assertEqual(self.db.state(self.s)["turns"],0)
        self.assertFalse(shadow.inspect(self.db,"other",jid))
        self.db.record(self.s,"live","新聊天","m")
        control("apply",[r["id"] for r in shadow.inspect(self.db,self.s,jid)])
        self.assertEqual(len(self.db.list_mem(self.s)),5)
        control("rollback")
        self.assertFalse(self.db.list_mem(self.s))
        self.assertEqual(self.db.pending(self.s)[0]["text"],"新聊天")
    async def test_unknown_usage(self):
        await self.start()
        gen=self.h.context.llm_generate
        async def unknown(**kw):
            r=await gen(**kw)
            r.usage=None
            return r
        self.h.context.llm_generate=unknown
        for _ in range(2):await self.p.analyze(self.s,True,True)
        self.assertEqual(self.h.context.calls,1)
        self.assertEqual(self.db.import_summary(self.s)[0]["status"],"paused")


    async def test_limits(self):
        jid=await self.start()
        for attempts,used in ((8,0),(0,19999)):
            with self.db.db() as c:c.execute("UPDATE import_jobs SET status='queued',attempts=?,used=? WHERE id=?",(attempts,used,jid))
            await self.p.analyze(self.s,True,True)
            self.assertEqual(self.h.context.calls,0)
            self.assertEqual(self.db.import_summary(self.s)[0]["error_code"],"quota")
    async def test_malformed(self):
        await self.start()
        gen=self.h.context.llm_generate
        async def bad(**kw):
            r=await gen(**kw)
            r.completion_text="{"
            return r
        self.h.context.llm_generate=bad
        for _ in range(5):
            await self.p.analyze(self.s,True,True)
            with self.db.db() as c:c.execute("UPDATE jobs SET next_run=0")
        j=self.db.import_summary(self.s)[0]
        self.assertEqual((j["attempts"],j["used"],j["status"]),(3,45,"paused"))
        self.assertFalse(self.db.list_mem(self.s))
    async def test_restart_and_conflicting_rollback(self):
        jid=await self.start()
        await self.p.analyze(self.s,True,True)
        self.p.store=self.db=Store(self.db.path)
        for _ in range(6):await self.p.analyze(self.s,True,True)
        self.assertEqual(self.h.context.calls,5)
        selected=[r["id"] for r in shadow.inspect(self.db,self.s,jid)]
        self.db.record(self.s,self.h.mod.scope_id(self.s,"1"),"旧话题0","fake",platform_id="1")
        self.db.add_manual(self.s,"新笔记","fact","独立贡献")
        self.assertEqual(shadow.control(self.db,self.s,jid,"apply",selected),"completed")
        mems=[m for m in self.db.list_mem(self.s) if m["job_id"]]
        self.assertEqual(len(mems),4)
        self.assertTrue(all(m["status"]=="disputed" for m in mems))
        self.db.modify(self.s,mems[0]["id"],"人工修订")
        self.assertEqual(shadow.control(self.db,self.s,jid,"rollback"),"manual_review")
        self.assertEqual({r["text"] for r in self.db.list_mem(self.s)},{"人工修订","独立贡献"})
    async def test_no_replay(self):
        jid=await self.start()
        for _ in range(5):await self.p.analyze(self.s,True,True)
        shadow.control(self.db,self.s,jid,"apply",[])
        self.assertFalse(self.db.list_mem(self.s))
        self.assertFalse(jobs.pending(self.db,self.s,True))
        with self.db.db() as c:self.assertEqual(c.execute("select count(*) from import_rows where scope=?",(self.s,)).fetchone()[0],50)
    async def test_live_errors(self):
        for i,exc in enumerate((TimeoutError(),ValueError("401"),RuntimeError("429"))):
            self.db.record(self.s,str(i),"最近在学习摄影","fake")
            async def raise_error(**kw):raise exc
            self.h.context.llm_generate=raise_error
            await self.p.analyze(self.s,True)
        with self.db.db() as c:
            states={r["error_code"]:r["status"] for r in c.execute("select * from jobs")}
        self.assertEqual(states,{"timeout":"backoff","config":"paused","rate":"backoff"})
    async def test_permissions(self):
        jid=await self.start()
        self.h.request.body=dict(job=jid,action="cancel",confirm=True)
        self.h.request.username="guest"
        self.assertEqual((await self.p.web_job(self.s))["status_code"],403)
        self.h.request.username="admin"
        self.assertIn("error",await self.p.web_job("other"))
        self.assertEqual((await self.p.web_job(self.s))["status"],"cancelled")
        self.assertFalse(jobs.pending(self.db,self.s,True))
