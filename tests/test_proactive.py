import asyncio,datetime as dt,json,random,sys,time,types,unittest
import test_adapter
from test_adapter import Event,Plain
from zoneinfo import ZoneInfo

class ProactiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=test_adapter.AdapterTests();await self.h.asyncSetUp();self.p=self.h.plugin
        self.p.cfg.update(merge=False,delay=False,typing=False,batch_turns=12)
        self.ev=Event("hello","initial");self.ev.created_at=time.time()-7200
        await self.p.observe_arrival(self.ev);self.sid=self.ev.get_extra("pe_inbound_scope")
        self.assertTrue(self.sid)
        self.policy=sys.modules[self.h.mod.__package__+".proactive"]
        self.cfg={"enabled":True,"idle_minutes":1,"cooldown_minutes":1,"check_minutes":1,"max_unanswered":1,"dnd_enabled":False,"segments":[],"base_probability":1}
        self.p.proactive.rng=random.Random(10)
        self.sent=[];self.generated=[]
        class Chain:
            def message(s,text):s.text=text;return s
        sys.modules["astrbot.api.event"].MessageChain=Chain
        self.h.context.get_platform_inst=lambda platform:types.SimpleNamespace(meta=lambda:types.SimpleNamespace(id=platform,name="telegram"),get_client=lambda:types.SimpleNamespace(username="bot"))
        async def generate(**kw):
            self.generated.append(kw)
            return types.SimpleNamespace(completion_text=json.dumps({"question":"How is the photography project going?"}),usage=types.SimpleNamespace(input=10,output=6))
        async def send(umo,chain):
            self.sent.append((umo,chain.text));return True
        self.h.context.llm_generate=generate;self.h.context.send_message=send
    async def asyncTearDown(self):
        await self.h.asyncTearDown()
    def mem(self,text,weight=.5):
        mid=self.p.store.add_manual(self.sid,text[:12],"preference",text)
        self.assertTrue(mid);self.assertTrue(self.p.store.set_memory_weight(self.sid,mid,weight));return mid
    def enable(self,**changes):
        self.assertTrue(self.p.proactive.save(self.sid,{**self.cfg,**changes},True,time.time()-600))
    async def test_weight_proposals_legacy_and_edit(self):
        st=self.p.store
        st.record(self.sid,"new1","I like photography","fake")
        turns=st.pending(self.sid)
        st.apply_analysis(self.sid,turns,{"memories":[{"source_id":"new1","quote":"I like photography","key":"photo","layer":"preference","importance":.92}]},{"memory":True})
        m=st.list_mem(self.sid)[0];self.assertEqual(m["importance"],.92);self.assertEqual(m["weight_origin"],"ai")
        self.assertFalse(st.set_memory_weight(self.sid,m["id"],float("nan")))
        self.assertFalse(st.set_memory_weight("other",m["id"],.2))
        self.assertTrue(st.set_memory_weight(self.sid,m["id"],.3,True))
        self.assertEqual(st.get_mem(self.sid,m["id"])["weight_origin"],"manual")
    async def test_legacy_config_preserved_until_opt_in(self):
        old=self.p
        # Recreate exact v3 columns in this synthetic database, never production.
        with old.store.db() as c:
            c.execute("DROP TABLE proactive_log");c.execute("DROP TABLE proactive_scopes")
            c.execute("ALTER TABLE memories DROP COLUMN weight_origin");c.execute("ALTER TABLE memories DROP COLUMN proactive_blocked")
            c.execute("PRAGMA user_version=3")
        await old.terminate()
        config={"merge":True,"merge_mode":"sliding","merge_seconds":4,"merge_max_wait":10,"merge_max_count":8}
        self.h.plugin=self.p=self.h.mod.PersonaEngine(self.h.context,config)
        self.assertEqual(config["merge_strategy"],"legacy")
        self.assertTrue(config["merge"]);self.assertEqual(config["merge_mode"],"sliding")
        self.assertEqual(config["merge_seconds"],4);self.assertEqual(config["merge_max_wait"],10)
        self.assertEqual(self.h.mod.DEFAULTS["merge_strategy"],"quiet")
        self.assertEqual((self.h.mod.DEFAULTS["merge_min_seconds"],self.h.mod.DEFAULTS["merge_max_seconds"]),(10,17))
        # If process exits before config save, the database migration flag
        # remains so next startup still uses legacy instead of silently changing timing.
        await self.p.terminate()
        old_config={"merge":True,"merge_mode":"fixed","merge_seconds":3}
        self.h.plugin=self.p=self.h.mod.PersonaEngine(self.h.context,old_config)
        self.assertEqual(old_config["merge_strategy"],"legacy")
        self.assertTrue(self.p.store.merge_migration_pending)
    async def test_closure_classifier_conservative(self):
        self.assertTrue(self.policy.reciprocal(["good night","ok"],"night"))
        self.assertFalse(self.policy.reciprocal(["good night","Can you help?"],"night"))
        self.assertFalse(self.policy.reciprocal(["good night"],None))
        self.assertFalse(self.policy.reciprocal(["good night","I need emergency help"],"night"))
    async def test_scope_and_policy(self):
        self.assertFalse(self.p.proactive.row(self.sid)["enabled"])
        with self.assertRaises(ValueError):self.p.proactive.save(self.sid,self.cfg,False,time.time())
        self.assertFalse(self.p.proactive.save("unknown",self.cfg,True,time.time()))
        with self.assertRaises(ValueError):self.policy.options({**self.cfg,"segments":[{"start":"12:00","end":"14:00","probability":.5},{"start":"13:00","end":"15:00","probability":.5}]})
        c=self.policy.options({**self.cfg,"dnd_enabled":True,"dnd_start":"23:00","dnd_end":"08:00","base_probability":.1,"segments":[{"start":"12:00","end":"14:00","probability":.8}]})
        at=lambda h,m:dt.datetime(2026,12,24,h,m,tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()
        self.assertTrue(self.policy.dnd(at(23,30),c));self.assertTrue(self.policy.dnd(at(0,30),c))
        self.assertFalse(self.policy.dnd(at(12,30),c));self.assertEqual(self.policy.probability(at(12,30),c),.8)
        self.assertEqual(self.policy.probability(at(15,0),c),.1)
    async def test_timezone_legacy_auto_manual_and_invalid(self):
        cfg=self.policy.options({"enabled":True,"natural_close":True,"timezone":"Asia/Shanghai"})
        self.assertEqual(cfg["timezone_mode"],"manual")
        self.assertTrue(cfg["enabled"] and cfg["natural_close"])
        self.assertEqual(cfg["timezone"],"Asia/Shanghai")
        # Simulate exact old v0.4.0 JSON, with no timezone_mode key.
        cfg.pop("timezone_mode")
        with self.p.store.db() as c:
            c.execute("UPDATE proactive_scopes SET settings=?,enabled=1 WHERE scope=?",(json.dumps(cfg),self.sid))
        restored=self.p.proactive.configured(self.sid)
        self.assertEqual(restored,{**cfg,"timezone_mode":"manual"})
        with self.assertRaises(ValueError):self.policy.options({"timezone_mode":"automatic"})
        auto={**restored,"timezone_mode":"automatic","timezone":"America/New_York"}
        self.assertTrue(self.p.proactive.save(self.sid,auto,True,time.time()))
        self.assertEqual(self.p.proactive.configured(self.sid),auto)
        at=lambda h,m:dt.datetime(2026,12,24,h,m,tzinfo=ZoneInfo("America/New_York")).timestamp()
        self.assertTrue(self.policy.dnd(at(23,30),auto))
        self.assertTrue(self.policy.dnd(at(0,30),auto))
        self.assertFalse(self.policy.dnd(at(12,30),auto))
        self.assertEqual(self.policy.probability(at(12,30),auto),.5)
        for bad in ({"timezone":"not-a-zone"},{"timezone":""},{"timezone_mode":"invalid"}):
            with self.assertRaises(Exception):
                self.p.proactive.save(self.sid,{**auto,**bad},True,time.time())
            self.assertEqual(self.p.proactive.configured(self.sid),auto)
        manual={**auto,"timezone_mode":"manual","timezone":"Asia/Shanghai"}
        self.assertTrue(self.p.proactive.save(self.sid,manual,True,time.time()))
        self.assertEqual(self.p.proactive.configured(self.sid),manual)

    async def test_weighted_candidates_safe_and_no_repeat(self):
        low=self.mem("landscape photography",.2);high=self.mem("camera lenses",.8)
        self.mem("hospital treatment",1);self.mem("unimportant hobby",0)
        self.enable()
        with self.p.store.db() as c:
            arr=self.p.proactive.candidates(c,self.sid,time.time())
        self.assertEqual({x["id"] for x in arr},{low,high})
        rng=random.Random(42);draw=rng.choices(arr,weights=[x["weight"] for x in arr],k=1000)
        self.assertGreater(sum(x["id"]==high for x in draw),730)
        self.assertTrue(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(len(self.sent),1);self.assertEqual(len(self.generated),1)
        self.assertEqual(self.p.proactive.row(self.sid)["unanswered"],1)
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(len(self.generated),1)
        with self.p.store.db() as c:
            next_candidates=self.p.proactive.candidates(c,self.sid,time.time())
        self.assertEqual(len(next_candidates),1)
        e=Event("new user message","new");await self.p.observe_arrival(e)
        self.assertEqual(self.p.proactive.row(self.sid)["unanswered"],0)
    async def test_shared_budget_switch_proactive_real_entry(self):
        self.mem("camera project",1);self.enable()
        self.p.cfg.update(daily_budget=10,budget_enabled=True)
        self.p.store.log_usage(self.sid,"fake",(20,1),"analysis","reported")
        self.assertEqual((await self.p.web_proactive(self.sid))["reason"],"budget_exhausted")
        self.assertEqual((await self.p.web_detail(self.sid))["proactive"]["reason"],"budget_exhausted")
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(self.generated,[]);self.assertEqual(self.sent,[])
        self.p.cfg["budget_enabled"]=False
        self.assertEqual((await self.p.web_proactive(self.sid))["reason"],"eligible")
        self.assertTrue(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(len(self.generated),1);self.assertEqual(len(self.sent),1)
        self.assertEqual(self.p.store.usage_today(),37)
        self.assertEqual(self.p.cfg["daily_budget"],10)
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(len(self.sent),1)
    async def test_inbound_during_generation_and_restart_no_spam(self):
        self.mem("camera project",1);self.enable()
        async def generate(**kw):
            await self.p.observe_arrival(Event("replied","fresh"))
            return types.SimpleNamespace(completion_text='{"question":"How is your camera?"}',usage=None)
        self.h.context.llm_generate=generate
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(self.sent,[]);self.assertEqual(self.p.proactive.row(self.sid)["unanswered"],0)
        self.p.proactive.startup(time.time())
        self.assertGreater(self.p.proactive.row(self.sid)["next_check"],time.time())
    async def test_send_failure_uncertain_never_retry_and_context(self):
        self.mem("camera lens",1);self.enable()
        async def fail(*a):raise TimeoutError("uncertain")
        self.h.context.send_message=fail
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(self.p.proactive.row(self.sid)["unanswered"],1)
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(len(self.generated),1)
        self.assertEqual(self.p.proactive.public(self.sid,time.time())["logs"][0]["status"],"uncertain")
    async def test_adapter_match_is_not_a_receipt(self):
        self.mem("camera lens",1);self.enable()
        self.assertTrue(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertIsNone(self.p.proactive.recent_question(self.sid,time.time()))
        e=Event("yes","after");await self.p.observe_arrival(e)
        req=types.SimpleNamespace(extra_user_content_parts=[])
        await self.p.before(e,req)
        self.assertFalse(any("Prior assistant proactive question" in x.text for x in req.extra_user_content_parts))
        self.assertFalse(await self.p.engine.call(self.p.proactive.recent_question,self.sid,time.time()))
        await self.p.done(e,None,types.SimpleNamespace(role="assistant"))
        self.assertIsNone(self.p.proactive.recent_question(self.sid,time.time()))
    async def test_group_wrong_bot_never_sends(self):
        self.mem("camera project",1);self.enable()
        self.h.context.get_platform_inst=lambda platform:types.SimpleNamespace(meta=lambda:types.SimpleNamespace(id=platform,name="telegram"),get_client=lambda:types.SimpleNamespace(username="other-bot"))
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertEqual(self.sent,[]);self.assertEqual(self.generated,[])
        e=Event("group","group",private=False);await self.p.observe_arrival(e)
        self.assertIsNone(e.get_extra("pe_inbound_scope"))
    async def test_prob_skip_is_throttled_and_dry_run(self):
        self.mem("camera project",1);self.enable(base_probability=0)
        self.assertFalse(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        self.assertGreater(self.p.proactive.row(self.sid)["next_check"],time.time())
        self.assertEqual(self.sent,[]);self.assertEqual(self.generated,[])
        r=self.p.proactive.public(self.sid,time.time())
        self.assertEqual(r["logs"][0]["status"],"probability_skip")
        self.assertNotIn("umo",r)
    async def test_natural_reciprocal_close_and_question_not_suppressed(self):
        self.enable(enabled=False,natural_close=True)
        bot_event=Event("ordinary","reply")
        bot_event.get_result=lambda:types.SimpleNamespace(is_llm_result=lambda:True,chain=[Plain("Good night!")],async_stream=None)
        await self.p.before_send(bot_event);await self.p.trace_sent(bot_event)
        self.assertIn(bot_event.unified_msg_origin,self.p.closures)
        closing=Event("good night","close")
        await self.p.observe_arrival(closing);await self.p.waiting(closing)
        self.assertTrue(closing.stopped);self.assertEqual(self.p.proactive.row(self.sid)["sleep_pause"],1)
        self.assertTrue(any(r["text"]=="good night" for r in self.p.store.pending(self.sid)))
        self.assertEqual(self.sent,[]);self.assertEqual(self.generated,[])
        question=Event("Good night? Can you help?","q")
        await self.p.observe_arrival(question);await self.p.waiting(question)
        self.assertFalse(question.stopped);self.assertEqual(self.p.proactive.row(self.sid)["sleep_pause"],0)

    async def test_close_only_immediate_same_scope_and_no_questions(self):
        self.enable(natural_close=True)
        for i,(body,scope,timeout,expected) in enumerate([
            ("嗯嗯！",self.sid,60,True),("好的，明天几点",self.sid,60,False),
            ("好哒",self.sid,-1,False),("晚安","other",60,False),
            ("晚安？",self.sid,60,False),("晚安，明天见面吧",self.sid,60,False),
            ("好的，晚安～",self.sid,60,True),("晚安，帮我一下",self.sid,60,False)]):
            e=Event(body,str(i))
            self.p.closures[e.unified_msg_origin]=("night",time.monotonic()+timeout,scope)
            await self.p.observe_arrival(e)
            await self.p.waiting(e)
            self.assertEqual(bool(e.stopped),expected,body)
            self.assertNotIn(e.unified_msg_origin,self.p.closures)
        self.assertFalse(self.policy.reciprocal(["晚安","等等"],"night"))

    async def test_explicit_quiet_opt_in_and_release(self):
        for enabled in (False,True):
            self.enable(natural_close=enabled)
            e=Event("不用回了",str(enabled))
            await self.p.observe_arrival(e)
            await self.p.waiting(e)
            self.assertEqual(bool(e.stopped),enabled)
        state=self.p.proactive.public(self.sid,time.time())
        self.assertTrue(state["sleep_pause"])
        self.assertEqual(state["logs"][0]["status"],"close_quiet")
        self.enable(natural_close=False)
        self.assertFalse(self.p.proactive.row(self.sid)["sleep_pause"])

    async def test_later_message_prevents_stale_pause(self):
        self.enable(natural_close=True)
        seq=self.p.proactive.row(self.sid)["inbound_seq"]
        await self.p.observe_arrival(Event("another topic","n"))
        self.assertFalse(self.p.proactive.close_turn(self.sid,seq,"night"))
        self.assertFalse(self.p.proactive.row(self.sid)["sleep_pause"])

    async def test_new_proactive_question_invalidates_prior_goodbye(self):
        self.mem("camera lens",1)
        self.enable(natural_close=True)
        self.p.closures[self.ev.unified_msg_origin]=("bye",time.monotonic()+600,self.sid)
        self.assertTrue(await self.p.proactive_once(self.p.proactive.row(self.sid)))
        reply=Event("好","new-question")
        await self.p.observe_arrival(reply)
        await self.p.waiting(reply)
        self.assertFalse(reply.stopped)

    async def test_noop_save_preserves_timer(self):
        self.enable(natural_close=True)
        r=self.p.proactive.row(self.sid)
        self.assertTrue(self.p.proactive.save(self.sid,json.loads(r["settings"]),False,time.time()))
        self.assertEqual(r["next_check"],self.p.proactive.row(self.sid)["next_check"])
