"""Offline native 4.30.5 PreProcess, admission and request collection contract."""
import asyncio,importlib,os,sys,tempfile,time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
root=Path(os.environ.get("PERSONA_TEST_ROOT",Path(__file__).resolve().parents[1])).resolve()
source=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root.parent),str(root),str(root/"tests"),str(source)]
sys.dont_write_bytecode=True

async def run(tmp):
    album="--three" not in sys.argv
    missing=album and "--unavailable" in sys.argv
    os.environ["ASTRBOT_ROOT"]=str(tmp)
    from astrbot.api.platform import AstrBotMessage,MessageType,PlatformMetadata
    from astrbot.core.platform.sources.telegram.tg_event import TelegramPlatformEvent
    from astrbot.core.message.components import Plain,Image,Reply
    from astrbot.core.pipeline.preprocess_stage.stage import PreProcessStage
    from astrbot.core.astr_agent_runtime.main_agent.request import collect_initial_request
    from astrbot.core.agent_input import prepare_agent_input
    from astrbot.core.utils.image_input import prepare_request_images
    from astrbot.core.utils.astrbot_path import get_astrbot_temp_path
    from astrbot.core.agent.tool import ToolSet
    from astrbot.core.astr_agent_runtime.tools.message_tools import SendMessageToUserTool
    from astrbot.core.provider.register import llm_tools
    from telegram import Update
    from telegram.ext import ExtBot
    from test_sticker_sets import LocalAPI,picture
    from test_adapter import Context
    m=importlib.import_module(root.name+".main")
    api=LocalAPI()
    async with ExtBot("123:unit",request=api,get_updates_request=LocalAPI()) as bot:
        ctx=Context();meta=PlatformMetadata(name="telegram",description="test",id="tg")
        ctx.get_platform_inst=lambda pid:NS(meta=lambda:meta,get_client=lambda:bot)
        with patch.object(m.StarTools,"get_data_dir",return_value=tmp):
            p=m.PersonaEngine(ctx,dict(merge=True,merge_strategy="quiet",merge_min_seconds=10,merge_max_seconds=17,
                                       merge_limit_count=0,merge_limit_seconds=0,typing=False,delay=False,
                                       art_send=True,art_frequency=0,art_learn=True,semantic=False))
        class RNG:
            calls=0
            def uniform(self,lo,hi):
                assert (lo,hi)==(10,17)
                self.calls+=1
                # 1 synthetic unit = 1/20 second; preserve ratios of user timeline.
                return 16.9/20
        p.debouncer.rng=RNG()
        folder=Path(get_astrbot_temp_path());folder.mkdir(parents=True,exist_ok=True)
        from astrbot.core.utils import media_utils
        async def download(url,path):
            assert url.startswith("https://example.invalid/")
            if missing and "photo2" in url:raise FileNotFoundError("synthetic missing image")
            Path(path).write_bytes(picture())
        preprocess=PreProcessStage()
        def event(mid,text,chain,st=None):
            payload={**api.msg,"message_id":mid}
            if st:payload["sticker"]=st
            msg=AstrBotMessage();msg.type=MessageType.FRIEND_MESSAGE;msg.self_id=bot.username
            msg.sender=NS(user_id="1",nickname="synthetic");msg.message_id=str(mid)
            msg.message_str=text;msg.message=chain;msg.raw_message=Update.de_json({"update_id":mid,"message":payload},bot)
            e=TelegramPlatformEvent(text,msg,meta,"1",bot);e.is_at_or_wake_command=True
            return e
        a=event(11,"第一句",[Plain("第一句")])
        b=event(12,"第二句",[Plain("第二句")])
        st=event(13,"Sticker: 😅",[Image(file="https://example.invalid/sticker.webp"),Plain("Sticker: 😅")],api.stickers[0 if "--static" in sys.argv else 1])
        pic=event(14,"第一张图",[Image(file="https://example.invalid/photo1.webp"),Plain("第一张图"),Image(file="https://example.invalid/photo2.webp"),Plain("第二张图")])
        tasks=[];requests=[];start=time.monotonic()
        async def hook(e,_):await p.waiting(e);return e.is_stopped()
        async def admitted(*args):return True
        async def drive(e,at):
            await asyncio.sleep(at/20)
            await p.observe_arrival(e)
            inp=await prepare_agent_input(ctx,e)
            if inp is None:
                e.cleanup_temporary_local_files()
                return
            req,_=await collect_initial_request(e,ctx,NS(provider_wake_prefix="",provider_settings={},max_quoted_fallback_images=0))
            await prepare_request_images(req,e,max_size=1024,prepared={},finalize=True)
            requests.append((e,req,time.monotonic()-start))
        try:
            # Real downloads through MediaResolver with a zero-network transport.
            with patch.object(media_utils,"download_file",download):
                for e in ((st,pic) if album else (st,)):
                    for comp in e.message_obj.message:
                        if isinstance(comp,Image):
                            try:await preprocess._normalize_image_component(e,comp)
                            except FileNotFoundError:
                                assert missing
            image_refs=[str(c.path) for e in ((st,pic) if album else (st,)) for c in e.message_obj.message if isinstance(c,Image) and c.path]
            assert len(set(image_refs))==(2 if missing else 3 if album else 1) and all(Path(x).exists() for x in image_refs)
            assert not st._temporary_local_files
            # Test an explicitly owned follower path, then stop follower and cleanup.
            st.track_temporary_local_file(image_refs[0])
            start=time.monotonic()
            with patch.object(media_utils,"download_file",download),patch("astrbot.core.pipeline.context_utils.call_event_hook",side_effect=hook),patch("astrbot.core.agent_input.admit_agent_input",side_effect=admitted):
                await asyncio.gather(drive(a,0),drive(b,8.097),drive(st,13.039),*([drive(pic,15)] if album else []))
            assert len(requests)==1, len(requests)
            leader,req,elapsed=requests[0]
            assert elapsed>=1.43 and elapsed<2.6,elapsed
            assert p.debouncer.rng.calls==1
            assert b.is_stopped() and st.is_stopped() and (not album or pic.is_stopped())
            assert [x[0] for x in leader.get_extra("pe_merged")]==(["11","12","13","14"] if album else ["11","12","13"])
            assert all(Path(x).exists() for x in image_refs)
            assert len(req.image_urls)==(2 if missing else 3 if album else 1)
            if missing:assert any("[Image unavailable]" in getattr(c,"text","") for c in req.extra_user_content_parts)
            assert all(Path(x).exists() for x in req.image_urls)
            assert req.prompt.index("第一句")<req.prompt.index("第二句")<req.prompt.index("Sticker:")
            if album:assert req.prompt.index("Sticker:")<req.prompt.index("第一张图")<req.prompt.index("第二张图")
            assert sum(isinstance(c,Image) for c in leader.message_obj.message)==(3 if album else 1)
            assert len(leader.get_extra("pe_batch_parts"))==(4 if album else 3)
            if album:assert len(leader.get_extra("pe_batch_parts")[-1].components)==4
            assert leader.message_obj.raw_message.message.sticker is None
            req.func_tool=ToolSet(tools=[SendMessageToUserTool(),*[t for t in llm_tools.get_registered_tools() if t.name=="persona_expression"]])
            await p.before(leader,req);sid=leader.get_extra("pe_scope")
            assert all("Sticker:" not in t["text"] for t in p.store.pending(sid))
            assert len(p.store.pending(sid))==(3 if album else 2)
            assert req.func_tool.get_tool("persona_expression")
            assert not leader.get_extra("pe_art_allowed")
            assert await p.choose_expression(leader,"开心","after")=="不用表情"
            assert await p.bridge.lookup(sid,image_refs[0])
            if album:
                assert not await p.bridge.lookup(sid,image_refs[1])
                if not missing:assert not await p.bridge.lookup(sid,image_refs[2])
            assert not any(k=="sendSticker" for k,_ in api.calls)
            if p.tasks:await asyncio.gather(*list(p.tasks))
            # Exclusion still applies to quotes and nonvisual components.
            assert not p.mergeable(event(15,"引用",[Reply(id="11",chain=[Plain("引用")]),Plain("引用")]))
            assert not p.mergeable(event(16,"/help",[Plain("/help")]))
            print("Native mixed contract PASS; events",len(leader.get_extra("pe_batch_parts")),"requests",len(requests),"visuals",len(req.image_urls),"elapsed",round(elapsed,3))
        finally:await p.terminate()

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        previous=Path.cwd()
        try:os.chdir(tmp);asyncio.run(run(Path(tmp)))
        finally:os.chdir(previous)
