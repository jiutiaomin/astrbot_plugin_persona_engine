"""Regression tests for actual plugin hooks with synthetic events/provider timing.
No Telegram API/network, user chat content, or production database is accessed.
"""
import asyncio
import time
import types
import unittest
import test_adapter
from test_adapter import Event, Plain

class TimingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Reuse the real main.py entry harness, without inheriting its test methods.
        self.harness=test_adapter.AdapterTests()
        await self.harness.asyncSetUp()
        self.p=self.harness.plugin
        self.p.cfg.update(typing=False,merge=True,merge_strategy="quiet",
            merge_min_seconds=3,merge_max_seconds=3,merge_limit_seconds=0,merge_limit_count=0,
            delay=True,delay_mode="fixed",delay_fixed=1,delay_max=2.5)

    async def asyncTearDown(self):
        await self.harness.asyncTearDown()

    def reply(self,e,text="字"*50,llm=True,stream=None):
        e.get_result=lambda:types.SimpleNamespace(
            is_llm_result=lambda:llm,chain=[Plain(text)],async_stream=stream)

    async def batch(self,mode,merge,arrivals=(0,1,2,4)):
        self.p.cfg.update(merge_strategy="fixed" if mode=="fixed" else "quiet",merge=merge)
        start=time.monotonic()
        starts=[]; visible=[]; events=[]
        async def run(i,at):
            await asyncio.sleep(at)
            e=Event("片段"+str(i),str(i));events.append(e)
            await self.p.observe_arrival(e)
            await self.p.waiting(e)
            if e.stopped:return
            starts.append((time.monotonic()-start,e.message_str))
            await asyncio.sleep(.15)
            self.reply(e)
            completed=time.monotonic()
            await self.p.before_send(e)
            visible.append((time.monotonic()-completed,time.monotonic()-start))
        await asyncio.gather(*(run(i,j) for i,j in enumerate(arrivals,1)))
        return starts, visible,events

    async def test_sliding_actual_seconds_with_fixed_delay(self):
        starts,visible,ev=await self.batch("sliding",True)
        self.assertEqual(len(starts),1)
        self.assertAlmostEqual(starts[0][0],7,delta=.5)
        self.assertEqual(starts[0][1],"片段1\n片段2\n片段3\n片段4")
        self.assertEqual(sum(e.stopped for e in ev),3)
        self.assertEqual([p[0] for p in ev[0].get_extra("pe_merged")],["1","2","3","4"])
        self.assertAlmostEqual(visible[0][0],1,delta=.25)
        self.assertAlmostEqual(visible[0][1],8.15,delta=.6)
        print("sliding:",[(round(t,3),s.count("\n")+1) for t,s in starts],
              "visible:",[(round(d,3),round(t,3)) for d,t in visible])

    async def test_fixed_window_and_merge_off_controls(self):
        self.p.cfg.update(merge_min_seconds=1,merge_max_seconds=1,merge_limit_seconds=0,delay=False)
        starts,_,_=await self.batch("fixed",True,(0,.1,.2,1.2))
        self.assertEqual([s for _,s in starts],["片段1\n片段2\n片段3","片段4"])
        self.assertAlmostEqual(starts[0][0],1,delta=.3)
        self.assertAlmostEqual(starts[1][0],2.2,delta=.35)
        starts,_,_=await self.batch("sliding",False,(0,.1,.2,1.2))
        self.assertEqual(len(starts),4)
        self.assertTrue(all("\n" not in s for _,s in starts))
        self.assertAlmostEqual(starts[-1][0],1.2,delta=.3)

    async def test_adaptive_separate_post_merge_clock(self):
        self.p.cfg.update(delay_mode="adaptive",typing_min=25,typing_max=25,
                          merge_min_seconds=1,merge_max_seconds=1,merge_limit_seconds=0)
        start=time.monotonic()
        a,b=Event("甲","a"),Event("乙","b")
        await self.p.observe_arrival(a)
        x=asyncio.create_task(self.p.waiting(a))
        await asyncio.sleep(.08)
        await self.p.observe_arrival(b)
        y=asyncio.create_task(self.p.waiting(b));await asyncio.gather(x,y)
        self.assertGreaterEqual(a.get_extra("pe_started")-start,1.05)
        self.assertTrue(b.stopped)
        await asyncio.sleep(.1)
        self.reply(a)
        t=time.monotonic();await self.p.before_send(a);elapsed=time.monotonic()-t
        self.assertAlmostEqual(elapsed,1.9,delta=.3)
        print("merged adaptive 50 chars/25 cps, processing=.1s, delay=",round(elapsed,3))

    async def test_adaptive_slow_provider_and_no_repeat_delay(self):
        self.p.cfg.update(merge=False,delay_mode="adaptive",typing_min=25,typing_max=25)
        e=Event("普通")
        await self.p.waiting(e);self.reply(e,"字"*5)
        await asyncio.sleep(.25)
        t=time.monotonic();await self.p.before_send(e);self.assertLess(time.monotonic()-t,.1)
        e=Event("普通");await self.p.waiting(e);self.reply(e,"字"*5)
        t=time.monotonic();await self.p.before_send(e);self.assertAlmostEqual(time.monotonic()-t,.2,delta=.15)
        t=time.monotonic();await self.p.before_send(e);self.assertLess(time.monotonic()-t,.1)

    async def test_arrival_marker_same_windows_tick(self):
        from unittest.mock import patch
        first=Event("first")
        second=Event("second","second-id")
        with patch("time.monotonic",return_value=123.0):
            self.p.note_arrival(first)
            self.p.note_arrival(second)
            self.assertGreater(second.get_extra("pe_arrived"),first.get_extra("pe_arrived"))
            self.p.note_arrival(first)
            self.assertEqual(self.p.latest[second.unified_msg_origin],second.get_extra("pe_arrived"))

    async def test_native_followup_marker_interrupts_even_without_waiting_hook(self):
        self.p.cfg.update(merge=False)
        # Native steer can consume new input before waiting(); observer still runs.
        e=Event("普通");await self.p.observe_arrival(e);await self.p.waiting(e);self.reply(e)
        await self.p.observe_arrival(Event("后续","next"))
        t=time.monotonic();await self.p.before_send(e);self.assertLess(time.monotonic()-t,.1)
        e=Event("普通");await self.p.waiting(e);self.reply(e)
        t=time.monotonic();pending=asyncio.create_task(self.p.before_send(e))
        await asyncio.sleep(.15);await self.p.observe_arrival(Event("后续","next2"))
        await pending
        self.assertLess(time.monotonic()-t,.4)
        self.assertGreater(time.monotonic()-t,.12)

    async def test_streaming_override_only_for_eligible_turn_and_urgent_bypass(self):
        self.p.cfg.update(merge=False)
        e=Event("普通");await self.p.waiting(e);self.assertIs(e.get_extra("enable_streaming"),False)
        self.reply(e,stream=object());t=time.monotonic();await self.p.before_send(e);self.assertLess(time.monotonic()-t,.1)
        self.p.cfg["delay_nonstream"]=False
        e=Event("普通");await self.p.waiting(e);self.assertIsNone(e.get_extra("enable_streaming"))
        self.p.cfg["delay_nonstream"]=True
        self.p.cfg["delay_max"]=0
        e=Event("普通");await self.p.waiting(e);self.assertIsNone(e.get_extra("enable_streaming"))
        self.p.cfg["delay_max"]=2.5
        for e in [Event("我不想活"),Event("普通",private=False),Event("/command")]:
            await self.p.waiting(e);self.assertIsNone(e.get_extra("enable_streaming"))
            self.reply(e)
            t=time.monotonic()
            if e.message_str!="/command":
                await self.p.before_send(e);self.assertLess(time.monotonic()-t,.1)
        self.assertTrue(self.harness.mod.AlreadyWokenTelegram().filter(Event("普通"),{}))
        x=Event("普通");x.is_at_or_wake_command=False
        self.assertFalse(self.harness.mod.AlreadyWokenTelegram().filter(x,{}))

    async def test_random_batch_12s_resets_and_no_legacy_cap(self):
        class RNG:
            calls=0
            def uniform(self,a,b):
                self.calls+=1
                self.assert_args=(a,b)
                return 12
        rng=RNG();self.p.debouncer.rng=rng
        self.p.cfg.update(merge_min_seconds=10,merge_max_seconds=17,
                          merge_limit_seconds=0,merge_limit_count=0,delay=False)
        starts,visible,events=await self.batch("sliding",True,(0,5,11,20))
        self.assertEqual(len(starts),1);self.assertEqual(rng.calls,1)
        self.assertEqual(rng.assert_args,(10,17))
        self.assertAlmostEqual(starts[0][0],32,delta=.8)
        self.assertEqual(starts[0][1].count("\n"),3)
        print("long quiet test model start",round(starts[0][0],3))

    async def test_config_12_seconds_accepts_and_20_cap_enforced(self):
        class Cfg(dict):
            calls=0
            async def save_config_async(self):
                self.calls+=1;return True
        self.p.cfg=Cfg(self.p.cfg)
        self.harness.request.body={"merge":True,"merge_mode":"sliding",
            "merge_seconds":3,"merge_max_wait":12,"delay":True,"delay_nonstream":True}
        self.assertTrue((await self.p.web_settings())["ok"])
        self.assertEqual(self.p.cfg["merge_max_wait"],12)
        self.assertEqual(self.p.cfg.calls,1)
        self.harness.request.body={"merge_max_wait":20.1}
        result=await self.p.web_settings()
        self.assertIn("merge_max_wait",result["error"])
        self.assertEqual(self.p.cfg["merge_max_wait"],12)

if __name__=="__main__":unittest.main()
