"""Current private conversation only, never a client-supplied conversation ID."""
import asyncio,json,time,unittest
from types import SimpleNamespace as NS
import test_adapter as h


class Journal:
    def __init__(self):
        self.meta=NS(id=10,conversation_id="c",persona_id="p1",umo="tg:FriendMessage:1",platform_id="tg")
        self.rows=[]
        self.calls=0

    def append(self,text,stamp=1700000000,role="user",ref=None):
        seq=len(self.rows)+1
        self.rows.append(NS(conversation_ref=10,seq=seq,type="message.appended",version=1,
                            event_id=ref or str(seq),payload={"message":dict(role=role,content=text,timestamp=stamp)}))

    async def get_metadata(self,cid):
        return self.meta

    async def events(self,cid,*,event_type,limit,after_seq=0,before_seq=None,descending=False,max_bytes=None):
        assert cid=="c" and event_type=="message.appended"
        self.calls+=1
        await asyncio.sleep(0)
        if descending:return self.rows[-1:]
        return [r for r in self.rows if after_seq<r.seq<before_seq][:min(9,limit)]


class CurrentHistory(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=h.AdapterTests()
        await self.h.asyncSetUp()
        self.p=self.h.plugin
        self.p.cfg["analysis_provider"]="fake"
        self.p.schedule=lambda *args:None
        self.s=await self.p.key(h.Event())
        self.p.proactive.inbound(self.s,"tg:FriendMessage:1","tg","bot","1","p1",time.time())
        self.j=Journal()
        ctx=self.h.context
        ctx.get_db=lambda:NS(conversation_store=self.j)
        ctx.get_platform_inst=lambda pid:NS(meta=lambda:NS(name="telegram",id="tg"),get_client=lambda:NS(username="bot"))
        async def current(umo):
            assert umo=="tg:FriendMessage:1"
            return "c"
        ctx.conversation_manager=NS(get_curr_conversation_id=current)
    async def asyncTearDown(self):
        await self.h.asyncTearDown()
    async def preview(self):
        self.h.request.body=dict(source="current_astrbot",actor="other",cid="other",raw="invalid")
        return await self.p.web_import_preview(self.s)
    async def commit(self,prev):
        self.h.request.body=dict(preview_id=prev["preview_id"],confirm=True)
        return await self.p.web_import_commit(self.s)
    async def finish(self,job):
        for _ in range(5):await self.p.analyze(self.s,True,True)
        sh=self.h.mod.shadow
        rows=sh.inspect(self.p.store,self.s,job)
        self.assertEqual(sh.control(self.p.store,self.s,job,"apply",[m["id"] for m in rows]),"completed")
    async def test_pages_and_replay(self):
        for i in range(51):self.j.append("相机参数"+str(i))
        self.j.append("相机参数0",ref="1")
        self.j.append("他人回复",role="assistant")
        self.j.append("无时间",None)
        self.j.append("密码不存")
        prev=await self.preview()
        self.assertEqual(prev["summary"]["sample"],50)
        self.assertEqual(prev["summary"]["eligible"],51)
        self.assertEqual(self.h.context.calls,0)
        job=(await self.commit(prev))["job_id"]
        self.assertIn("error",await self.commit(prev))
        self.assertIn("error",await self.preview())
        await self.finish(job)
        prev=await self.preview()
        self.assertEqual(prev["summary"]["sample"],1)
        self.assertEqual(prev["summary"]["duplicate"],50)
        await self.finish((await self.commit(prev))["job_id"])
        prev=await self.preview()
        self.assertEqual(prev["summary"]["sample"],0)
        self.assertIn("error",await self.commit(prev))
        self.assertEqual(self.h.context.calls,6)
    async def test_live_overlap(self):
        self.j.append("相机参数")
        self.j.append("前一句\n相机参数")
        self.j.append("相机参数",1700000500)
        prev=await self.preview()
        self.p.store.record(self.s,"l","相机参数","fake",1700000000)
        self.assertIn("error",await self.commit(prev))
        again=await self.preview()
        self.assertEqual(again["summary"]["ambiguous"],2)
        self.assertEqual(again["summary"]["sample"],1)
        self.assertEqual(self.h.context.calls,0)
    async def test_role_and_auth(self):
        self.h.request.username="guest"
        self.assertEqual((await self.preview())["status_code"],403)
        self.h.request.username="admin"
        self.j.meta.umo="tg:GroupMessage:1"
        self.assertIn("error",await self.preview())
        self.j.meta.umo="tg:FriendMessage:1"
        self.j.meta.persona_id="other"
        self.assertIn("error",await self.preview())
        self.assertEqual(self.j.calls,0)
        self.j.meta.persona_id=None
        self.j.append("我的计划")
        prev=await self.preview()
        self.assertTrue(prev["summary"]["implicit"])
        self.j.meta.persona_id="p2"
        self.assertIn("error",await self.commit(prev))
    async def test_double_click(self):
        self.j.append("新话题")
        results=await asyncio.gather(self.preview(),self.preview())
        self.assertEqual(sum("summary" in r for r in results),1)
    async def test_same_quote(self):
        self.j.append("喜欢海边")
        self.p.store.add_manual(self.s,"我的偏好","preference","喜欢海边")
        prev=await self.preview()
        self.assertEqual(prev["summary"]["sample"],0)
        self.assertEqual(self.h.context.calls,0)
        self.j.append("另一个话题")
        job=(await self.commit(await self.preview()))["job_id"]
        self.p.store.add_manual(self.s,"话题名称","fact","另一个话题")
        await self.finish(job)
        self.assertEqual(len(self.p.store.list_mem(self.s)),2)
        self.assertEqual((await self.preview())["summary"]["sample"],0)


    async def test_imported_file_and_direct_share_event_id(self):
        self.j.append("来自文件")
        payload=dict(conversations_v3=[vars(self.j.meta)],conversation_events=[vars(r) for r in self.j.rows])
        self.h.request.body=dict(kind="chat",format="astrbot",raw=json.dumps(payload),actor=self.j.meta.umo)
        file_preview=await self.p.web_import_preview(self.s)
        job=(await self.commit(file_preview))["job_id"]
        await self.finish(job)
        self.j.rows[0].payload["message"]["content"]="同一事件换了显示文本"
        current=await self.preview()
        self.assertEqual(current["summary"]["sample"],0)
        self.assertEqual(current["summary"]["duplicate"],1)
        self.assertEqual(self.h.context.calls,1)

    async def auto_start(self,n):
        for i in range(n):self.j.append("摄影参数"+str(i),1700000000+i)
        prev=await self.preview()
        self.h.request.body=dict(preview_id=prev["preview_id"],confirm=True,auto_all=True,expected=n)
        result=await self.p.web_import_commit(self.s)
        self.assertEqual(result.get("accepted"),n,result)
        return result["job_id"]

    def summary(self):
        return self.p.store.import_summary(self.s)[0]

    def control(self,job,action):
        return self.h.mod.shadow.control(self.p.store,self.s,job,action)

    async def run_batches(self,n):
        for i in range(n):await self.p.analyze(self.s,True,True)

    async def test_automatic_1068(self):
        # Tick the real background loop on a synthetic clock. No user interaction.
        from unittest.mock import patch
        ctx=self.h.context
        generate=ctx.llm_generate
        sizes=[]
        seen=[]
        async def unique(**kw):
            sources=json.loads(kw["prompt"])["sources"]
            sizes.append(len(sources))
            seen.extend(row["text"] for row in sources)
            r=await generate(**kw)
            data=json.loads(r.completion_text)
            data["memory_proposals"][0]["key"]="参数"+str(ctx.calls)
            r.completion_text=json.dumps(data)
            return r
        ctx.llm_generate=unique
        del self.p.schedule
        job=await self.auto_start(1068)
        class Done(Exception):pass
        ticks=0
        async def tick(seconds):
            nonlocal ticks
            ticks+=1
            self.assertLess(ticks,110)
            self.assertEqual(seconds,15)
            await asyncio.gather(*list(self.p.engine.jobs.values()))
            await asyncio.sleep(0)
            if not self.p.store.import_pending_scopes():raise Done
            self.assertLessEqual(ctx.calls,107)
        with patch.object(self.h.mod,"asyncio",NS(sleep=tick,CancelledError=asyncio.CancelledError,create_task=asyncio.create_task)):
            with self.assertRaises(Done):await asyncio.wait_for(self.p.import_loop(),45)
        j=self.summary()
        self.assertEqual((j["groups"],j["call_limit"],j["token_limit"]),(22,176,440000))
        self.assertEqual((j["checkpoint"],j["status"],j["imported"],j["disputed"]),(1068,"completed",107,0))
        self.assertEqual(sizes,[12,12,12,12,2]*21+[12,6])
        self.assertEqual(seen,["摄影参数"+str(i) for i in range(1068)])
        self.assertEqual(self.p.store.state(self.s)["turns"],0)
        self.assertEqual((await self.preview())["summary"]["eligible"],0)
        self.assertEqual(ctx.calls,107)
        self.assertEqual(self.control(job,"rollback"),"rolled_back")
        self.assertFalse(self.p.store.list_mem(self.s))
        self.assertEqual((await self.preview())["summary"]["eligible"],0)
        self.j.append("新增记录",1700010000)
        self.assertEqual((await self.preview())["summary"]["eligible"],1)

    async def test_resume_second_group_restart_and_conflict(self):
        job=await self.auto_start(103)
        await self.run_batches(9)
        self.assertEqual(self.summary()["checkpoint"],98)
        self.assertFalse(self.p.store.list_mem(self.s))
        self.assertEqual(self.control(job,"pause"),"paused")
        self.p.store=type(self.p.store)(self.p.store.path)
        await self.run_batches(1)
        self.assertEqual(self.h.context.calls,9)
        self.assertEqual(self.control(job,"resume"),"queued")
        await self.run_batches(1)
        self.assertEqual(self.summary()["checkpoint"],100)
        self.p.store=type(self.p.store)(self.p.store.path)
        self.assertIn(self.s,self.p.store.import_pending_scopes())
        await self.run_batches(3)
        j=self.summary()
        self.assertEqual((j["status"],j["attempts"],j["checkpoint"],j["imported"],j["disputed"]),("completed",11,103,0,11))
        mid=self.p.store.list_mem(self.s)[0]["id"]
        self.p.store.modify(self.s,mid,"人工修订")
        self.assertEqual(self.control(job,"rollback"),"manual_review")
        self.assertEqual([r["text"] for r in self.p.store.list_mem(self.s)],["人工修订"])

    async def test_full_manifest_and_consent(self):
        for i in range(68):self.j.append("历史"+str(i))
        for expected in (None,50,True,68):
            prev=await self.preview()
            self.assertEqual(prev["summary"]["auto"]["groups"],2)
            if expected==68:self.j.rows[-1].payload["message"]["content"]="第68条有变"
            self.h.request.body=dict(preview_id=prev["preview_id"],confirm=True,auto_all=True,expected=expected)
            self.assertIn("error",await self.p.web_import_commit(self.s))
        payload=dict(conversations_v3=[vars(self.j.meta)],conversation_events=[vars(r) for r in self.j.rows])
        self.h.request.body=dict(kind="chat",format="astrbot",raw=json.dumps(payload),actor=self.j.meta.umo)
        prev=await self.p.web_import_preview(self.s)
        self.h.request.body=dict(preview_id=prev["preview_id"],confirm=True,auto_all=True,expected=68)
        self.assertIn("error",await self.p.web_import_commit(self.s))
        self.assertFalse(self.p.store.import_summary(self.s))
        self.assertEqual(self.h.context.calls,0)

    async def test_automatic_quota(self):
        job=await self.auto_start(51)
        with self.p.store.db() as c:c.execute("UPDATE import_jobs SET used=39999 WHERE id=?",(job,))
        await self.run_batches(2)
        self.assertEqual(self.summary()["error_code"],"quota")
        self.assertFalse(self.summary()["can_resume"])
        self.assertEqual(self.h.context.calls,0)
        with self.assertRaises(ValueError):self.control(job,"resume")
        self.assertEqual(self.control(job,"cancel"),"cancelled")

    async def test_cancel_inflight(self):
        job=await self.auto_start(51)
        gen=self.h.context.llm_generate
        async def during(**kw):
            self.control(job,"cancel")
            return await gen(**kw)
        self.h.context.llm_generate=during
        await self.run_batches(2)
        self.assertEqual(self.summary()["status"],"cancelled")
        self.assertEqual(self.summary()["used"],15)
        self.assertFalse(self.p.store.list_mem(self.s))
        self.assertEqual((await self.preview())["summary"]["eligible"],51)

    async def test_pause_on_last_result(self):
        job=await self.auto_start(51)
        await self.run_batches(5)
        gen=self.h.context.llm_generate
        async def during(**kw):
            self.control(job,"pause")
            return await gen(**kw)
        self.h.context.llm_generate=during
        await self.run_batches(2)
        self.assertEqual(self.summary()["status"],"paused")
        self.assertEqual(self.summary()["checkpoint"],51)
        self.assertFalse(self.p.store.list_mem(self.s))
        self.assertEqual(self.control(job,"resume"),"completed")
        self.assertEqual(self.h.context.calls,6)

    async def test_retry_stays_at_head(self):
        job=await self.auto_start(51)
        api=self.h.mod.jobs
        turns=api.pending(self.p.store,self.s,True,100)
        lease=api.claim(self.p.store,self.s,turns,1000,100)
        with self.p.store.db() as c:api.settle(c,self.s,lease,"fake",(5,2),"invalid",100)
        self.assertFalse(api.pending(self.p.store,self.s,True,102))
        again=api.pending(self.p.store,self.s,True,116)
        self.assertEqual([r["id"] for r in turns],[r["id"] for r in again])
        self.assertEqual(self.control(job,"cancel"),"cancelled")

    async def test_live_arrival_before_merge(self):
        await self.auto_start(51)
        await self.run_batches(5)
        self.p.store.record(self.s,"live","摄影参数0","fake",1700000000)
        await self.run_batches(1)
        self.assertEqual(self.summary()["skipped"],1)
        self.assertEqual(self.summary()["status"],"completed")
        self.assertFalse(any(m["text"]=="摄影参数0" for m in self.p.store.list_mem(self.s)))
        self.assertEqual((await self.preview())["summary"]["eligible"],0)
