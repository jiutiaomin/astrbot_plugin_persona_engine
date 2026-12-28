"""Regression coverage of fail-open mixed media batches (synthetic hooks)."""
import asyncio
import unittest
from types import SimpleNamespace as NS
import test_adapter as harness
Event,Image,Plain=harness.Event,harness.Image,harness.Plain

class MixedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=harness.AdapterTests();await self.h.asyncSetUp();self.p=self.h.plugin
        self.p.cfg.update(merge=True,merge_strategy="quiet",merge_min_seconds=10,merge_max_seconds=17,typing=False)
        class Clock:
            def uniform(self,*_):return .8
        self.p.debouncer.rng=Clock()

    async def asyncTearDown(self):await self.h.asyncTearDown()

    def media(self,text,mid):
        e=Event(text,mid)
        e.message_obj.message=[Image(file=f"{mid}.webp"),Plain(text)]
        return e

    async def wait(self,e):
        await self.p.observe_arrival(e);await self.p.waiting(e)

    async def queued(self,n):
        for _ in range(200):
            if any(len(b.events)>=n for b in self.p.debouncer.batches.values()):return
            await asyncio.sleep(.003)
        self.fail("expected waiting batch")

    async def test_media_hot_unload_releases_both_original_events(self):
        a=Event("前句","1");b=self.media("照片","2")
        lead=asyncio.create_task(self.wait(a));await self.queued(1)
        follower=asyncio.create_task(self.wait(b));await self.queued(2)
        self.p.debouncer.close();await asyncio.gather(lead,follower)
        self.assertFalse(a.stopped);self.assertFalse(b.stopped)
        self.assertEqual(a.get_message_str(),"前句");self.assertIsInstance(b.message_obj.message[0],Image)

    async def test_urgent_separate_and_shutdown_flush(self):
        a=self.media("图片","1")
        lead=asyncio.create_task(self.wait(a));await self.queued(1)
        urgent=self.media("我不想活","2")
        await self.wait(urgent)
        await asyncio.wait_for(lead,.4)
        self.assertFalse(a.stopped);self.assertFalse(urgent.stopped)
        self.assertIsNone(a.get_extra("pe_merged"))

    async def test_explicit_provider_reference_and_quoted_raw_exclusion(self):
        cases=[self.media("图片","1"),self.media("引用","2"),self.media("/help","3")]
        cases[0].set_extra("provider_request",object())
        cases[1].message_obj.raw_message=NS(message=NS(reply_to_message=object()))
        for e in cases:self.assertFalse(self.p.mergeable(e))
        unknown=Event("普通","4");unknown.message_obj.message.append(object())
        self.assertFalse(self.p.mergeable(unknown))

    async def test_reordered_real_platform_ids(self):
        def trusted(e,i):
            e.message_obj.message_id=str(i);e.message_obj.raw_message=NS(message=NS(message_id=i))
            return e
        a=trusted(Event("后送达插件的图片之前先有这条","12"),12)
        b=trusted(self.media("较早原始图片","11"),11)
        t=asyncio.create_task(self.wait(a));await self.queued(1)
        await asyncio.gather(t,self.wait(b))
        self.assertTrue(b.stopped)
        self.assertEqual([mid for mid,_ in a.get_extra("pe_merged")],["11","12"])
        self.assertIsInstance(a.message_obj.message[0],Image)
        self.assertEqual(a.get_extra("pe_batch_latest"),b.get_extra("pe_arrived"))

