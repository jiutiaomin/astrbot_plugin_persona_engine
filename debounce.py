"""Bounded optional pre-admission text coalescing with fail-open followers."""
import asyncio,time,random
from dataclasses import dataclass,field
@dataclass
class Batch:
    events:list
    wake:asyncio.Event=field(default_factory=asyncio.Event)
    result:asyncio.Future|None=None
    changed:float=0
    forced:bool=False
    window:float=0.0
    chars:int=0
    deadline:float=0
    hard_end:float=0
    sliding:bool=False
class Debouncer:
    def __init__(self,rng=None):self.batches={};self.closed=False;self.rng=rng or random.Random()
    def flush(self,key):
        if b:=self.batches.get(key):b.forced=True;b.wake.set()
    def flush_origin(self,origin):
        for k in list(self.batches):
            if isinstance(k,tuple) and k[0]==origin:self.flush(k)
    def close(self):
        self.closed=True
        for b in list(self.batches.values()):
            if not b.result.done():b.result.set_result(False)
            b.forced=True;b.wake.set()
    async def submit(self,key,event,window,combine,max_count=8,mode="fixed",max_wait=4,on_sample=None,max_chars=64000):
        if self.closed:return False
        # Explicit limits 0 mean no user cap; bounded resource safety remains.
        max_count=min(128,max_count) if max_count>0 else 128
        max_wait=min(900,max_wait) if max_wait>0 else 900
        try:size=len(event.get_message_str())+1
        except Exception:size=0
        b=self.batches.get(key)
        if b:
            now=time.monotonic()
            # An overdue timer may not have resumed yet on a busy event loop.
            # A late arrival cannot revive or extend the already-expired batch.
            if now>=b.deadline or b.forced or len(b.events)>=max_count or b.chars+size>max_chars:
                self.flush(key)
                try:await asyncio.wait_for(asyncio.shield(b.result),max_wait+1)
                except TimeoutError:return False
                return await self.submit(key,event,window,combine,max_count,mode,max_wait,on_sample,max_chars)
            b.events.append(event);b.chars+=size;b.changed=now
            if b.sliding:b.deadline=min(b.hard_end,now+b.window)
            if len(b.events)>=max_count:self.flush(key)
            elif b.sliding:b.wake.set()
            try:return await asyncio.wait_for(asyncio.shield(b.result),max_wait+1)
            except TimeoutError:
                if not b.result.done():
                    if event in b.events:b.events.remove(event);b.chars=max(0,b.chars-size)
                    return False
                return bool(b.result.result())
            except asyncio.CancelledError:
                if not b.result.done() and event in b.events:
                    b.events.remove(event);b.chars=max(0,b.chars-size)
                raise
        loop=asyncio.get_running_loop();start=time.monotonic()
        sampled=self.rng.uniform(*window) if isinstance(window,tuple) else float(window)
        b=Batch([event],result=loop.create_future(),changed=start,window=sampled,chars=size,
                deadline=start+min(max_wait,sampled),hard_end=start+max_wait,sliding=mode=="sliding");self.batches[key]=b
        if on_sample is not None:
            try:on_sample(event,sampled)
            except Exception:pass
        committed=False
        try:
            while not b.forced and not self.closed:
                remaining=b.deadline-time.monotonic()
                if remaining<=0:break
                b.wake.clear()
                try:await asyncio.wait_for(b.wake.wait(),remaining)
                except TimeoutError:continue
            if not self.closed and not b.result.done() and len(b.events)>1:
                combine(b.events);committed=True
        finally:
            if not b.result.done():b.result.set_result(committed)
            if self.batches.get(key) is b:self.batches.pop(key,None)
        return False
