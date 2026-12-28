"""AstrBot calls only. Leased requests settle usage inside the SQLite commit."""
import asyncio
from . import jobs

async def generate(plugin,sid,provider,kind,timeout,**kwargs):
    measured=None
    try:
        response=await asyncio.wait_for(plugin.context.llm_generate(chat_provider_id=provider,**kwargs),timeout)
        measured=jobs.counts(getattr(response,"usage",None))
        return response
    finally:
        if kind!="leased":
            await plugin.engine.call(plugin.store.log_usage,sid,provider,measured or (None,None),kind,
                                     "reported" if measured else "unknown")

async def vector(plugin,sid,text,kind):
    key=plugin.vector_key()
    if not key:return None
    result=None
    try:
        result=await plugin.vector(text)
        return result if key==plugin.vector_key() else None
    finally:
        await plugin.engine.call(plugin.store.log_usage,sid,plugin.cfg.get("embedding_provider",""),(None,None),kind,
                                 "unknown" if result else "unavailable")

