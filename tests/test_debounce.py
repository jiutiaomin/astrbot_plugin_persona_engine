import asyncio,time,unittest
from debounce import Debouncer
class DebounceTest(unittest.IsolatedAsyncioTestCase):
 async def test_merge(self):
  d=Debouncer(); seen=[]
  a=asyncio.create_task(d.submit(('u','s'),'first',.04,lambda xs:seen.extend(xs)));await asyncio.sleep(.005)
  b=asyncio.create_task(d.submit(('u','s'),'second',.04,lambda xs:None))
  self.assertEqual(await asyncio.gather(a,b),[False,True]);self.assertEqual(seen,['first','second'])
 async def test_no_cross_scope(self):
  d=Debouncer()
  a=asyncio.create_task(d.submit(('u','s1'),'first',.02,lambda xs:self.fail('cross scope')))
  b=asyncio.create_task(d.submit(('u','s2'),'second',.02,lambda xs:self.fail('cross scope')))
  self.assertEqual(await asyncio.gather(a,b),[False,False])
 async def test_reload_fail_open(self):
  d=Debouncer();a=asyncio.create_task(d.submit(('u','s'),1,.2,lambda xs:self.fail('closed')));await asyncio.sleep(.005)
  b=asyncio.create_task(d.submit(('u','s'),2,.2,lambda xs:None));await asyncio.sleep(.005);d.close()
  self.assertEqual(await asyncio.gather(a,b),[False,False])
 async def test_urgent_flush(self):
  d=Debouncer();a=asyncio.create_task(d.submit(('u','s'),1,.2,lambda xs:None));await asyncio.sleep(.005)
  d.flush_origin('u');self.assertFalse(await asyncio.wait_for(a,.05))

 async def test_expired_batch_cannot_absorb_late_arrival(self):
  d=Debouncer();combined=[];windows=[]
  def sample(e,w):windows.append(e)
  a=asyncio.create_task(d.submit("s","first",.035,combined.extend,mode="sliding",on_sample=sample))
  while "s" not in d.batches:await asyncio.sleep(0)
  deadline=d.batches["s"].deadline
  # Simulate a busy loop; robust to Windows monotonic tick granularity.
  # Process a late input before the already-overdue callback resumes.
  while time.monotonic()<=deadline+.035:time.sleep(.005)
  newer=await d.submit("s","late",.035,combined.extend,mode="sliding",on_sample=sample)
  self.assertFalse(await a);self.assertFalse(newer)
  self.assertEqual(combined,[]);self.assertEqual(windows,["first","late"])
