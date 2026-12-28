"""Real AstrBot/PTB classes, temporary empty store and no network transport."""
import asyncio
import importlib
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root.parent), str(root), str(root / "tests"), str(source)]
sys.dont_write_bytecode = True


async def check(tmp):
    os.environ["ASTRBOT_ROOT"] = str(tmp)
    from astrbot.api.platform import AstrBotMessage, MessageType, PlatformMetadata
    from astrbot.core.platform.sources.telegram.tg_event import TelegramPlatformEvent
    from astrbot.core.provider.register import llm_tools
    from astrbot.core.agent.tool import ToolSet
    from astrbot.core.message.message_event_result import MessageEventResult, ResultContentType
    from astrbot.core.star.star_manager import PluginManager
    import yaml
    spec=yaml.safe_load((root/"metadata.yaml").read_text("utf8"))["astrbot_version"]
    assert PluginManager._validate_astrbot_version_specifier(spec)[0]
    from telegram import Update
    from telegram.ext import ExtBot
    from test_sticker_sets import LocalAPI
    from test_adapter import Context
    module = importlib.import_module(root.name + ".main")
    registered = [t for t in llm_tools.get_registered_tools() if t.name == "persona_expression"]
    assert len(registered)==1 and registered[0].active
    toolset = ToolSet(tools=registered)
    assert set(registered[0].parameters["properties"]) == {"feeling","position"}
    settings = NS(func_tool=toolset)
    from importlib import import_module
    assert import_module(root.name+".art_service").configure_tool(settings,False)
    assert settings.func_tool.get_tool("persona_expression") is registered[0]
    assert toolset.get_tool("persona_expression") is registered[0]
    api = LocalAPI()
    async with ExtBot("123:unit", request=api, get_updates_request=LocalAPI()) as bot:
        meta = PlatformMetadata(name="telegram", description="synthetic", id="tg")
        msg = AstrBotMessage()
        msg.type = MessageType.FRIEND_MESSAGE
        msg.self_id = bot.username
        msg.sender = NS(user_id="1", nickname="synthetic")
        msg.message_id = "15"
        msg.message_str = "笑死我了"
        msg.message = [module.Plain(msg.message_str)]
        msg.raw_message = Update.de_json({"update_id":1, "message":api.msg},bot)
        event = TelegramPlatformEvent(msg.message_str,msg,meta,"1",bot)
        event.is_at_or_wake_command = True
        ctx = Context()
        ctx.get_platform_inst=lambda pid:NS(meta=lambda:meta,get_client=lambda:bot)
        with patch.object(module.StarTools, "get_data_dir", return_value=tmp):
            p=module.PersonaEngine(ctx,{"art_send":True,"typing":False,"semantic":False})
        try:
            await p.observe_arrival(event)
            sid=event.get_extra("pe_inbound_scope")
            assert sid
            preview=await p.packs.handle(sid,"admin",dict(action="preview",link="Tiny"),None)
            await p.packs.handle(sid,"admin",dict(action="import",token=preview['token']),None)
            await asyncio.gather(*p.tasks)
            assert p.packs.jobs[sid]["added"]==3
            await p.waiting(event)
            assert event.get_extra("enable_streaming") is False
            req=module.ProviderRequest(prompt=msg.message_str,func_tool=toolset)
            await p.before(event,req)
            assert event.get_extra("pe_art_allowed")
            assert "已选择" in await p.choose_expression(event,"气鼓鼓地生气了","before")
            await p.trace_llm_response(event, module.LLMResponse(role="assistant",completion_text="哼"))
            result=MessageEventResult().message("哼").set_result_content_type(ResultContentType.LLM_RESULT)
            event.set_result(result)
            await p.before_send(event)
            assert [d["sticker"] for k,d in api.calls if k=="sendSticker"]==["native2"]
            assert event.get_result().chain
            from astrbot.core.astr_agent_runtime.tools import message_tools as native
            from test_sticker_sets import picture
            from unittest.mock import AsyncMock
            from astrbot.core.star.context import Context as StarContext
            core = StarContext.__new__(StarContext)
            core.send_message = AsyncMock(return_value=True)
            core.get_config = lambda **kw: {}
            folder = Path(native.get_astrbot_temp_path())
            folder.mkdir(exist_ok=True,parents=True)
            preview = folder / "tg_preview.webp"
            photo = folder / "tg_photo.webp"
            preview.write_bytes(picture())
            photo.write_bytes(picture())
            msg.raw_message = Update.de_json({"update_id":2, "message":dict(api.msg,sticker=api.stickers[1])},bot)
            msg.message = [native.Comp.Image(file=str(preview),url=str(preview),path=str(preview))]
            msg.message_id = "16"
            e = TelegramPlatformEvent(msg.message_str,msg,meta,"1",bot)
            e.is_at_or_wake_command = True
            await p.observe_arrival(e)
            await p.waiting(e)
            original = native.SendMessageToUserTool()
            tools = ToolSet(tools=[original,*registered])
            request = module.ProviderRequest(prompt=msg.message_str,func_tool=tools)
            await p.bridge.remember(e,sid,native.Comp.Image,folder)
            assert await p.bridge.lookup(sid,preview)
            p.bridge.entries.clear()
            from astrbot.core.utils import media_utils
            source_url="https://example.invalid/file/sticker.webp"
            component=native.Comp.Image(file=source_url,url=source_url)
            msg.message=[component]
            async def download(url,path):
                assert url==source_url
                Path(path).write_bytes(picture())
            with patch.object(media_utils,"download_file",download):
                preview=Path(await component.convert_to_file_path())
            await p.bridge.remember(e,sid,native.Comp.Image,folder,[str(preview),str(photo)])
            assert not p.bridge.entries
            request.image_urls=[str(preview)]
            await p.before(e,request)
            assert await p.bridge.lookup(sid,preview),preview.name
            send = request.func_tool.get_tool(original.name)
            assert send is not original and tools.get_tool(original.name) is original
            rc = native.ContextWrapper(context=native.AstrAgentContext(event=e,context=core))
            image = dict(type="image",path=str(preview))
            async def exercise_tool():
                denied = await send.call(rc,messages=[image],session="tg:FriendMessage:2")
                assert "Permission denied" in denied
                rc.context.send_to_user=False
                caller = await send.call(rc,messages=[image])
                assert "error" in caller and not core.send_message.called
                rc.context.send_to_user=True
                bad = await send.call(rc,messages=[image,dict(type="invalid")])
                assert "error" in bad and not core.send_message.called
                cooldown = await send.call(rc,messages=[image])
                assert "error" in cooldown and not core.send_message.called
                # Still cooling with all defaults. Turning off only the scope
                # limit allows the different sticker; the same-item limit remains.
                p.cfg["art_scope_cooldown_enabled"]=False
                p.cfg["art_frequency"]=0
                no_art=await send.call(rc,messages=[image])
                assert "error" in no_art and not core.send_message.called
                p.cfg["art_frequency"]=100
                result = await send.call(rc,messages=[dict(type="plain",text="a"),image,dict(type="image",path=str(photo))])
                assert "error" not in result, result
                assert [d["sticker"] for k,d in api.calls if k=="sendSticker"]==["native2","native1"]
                first,second = core.send_message.call_args_list
                assert first.args[1].get_plain_text()=="a" and second.args[1].chain[0].path==str(photo)
                assert rc.context.context is core and not await p.bridge.lookup("another",preview)
                assert "不用表情" == await p.choose_expression(e,"开心","before")
                p.cfg["art_item_cooldown_enabled"]=False
                retry=await send.call(rc,messages=[image])
                assert "error" in retry and core.send_message.call_count==2
                assert len([k for k,d in api.calls if k=="sendSticker"])==2
                # Both cooldowns are now off: a new genuinely admitted event
                # may use the same native sticker, but a repeat in one event may not.
                from copy import copy
                async def next_native(mid):
                    fresh=copy(msg)
                    fresh.message_id=str(mid)
                    fresh.raw_message=Update.de_json({"update_id":mid,"message":dict(api.msg,message_id=mid,sticker=api.stickers[1])},bot)
                    fresh.message=[native.Comp.Image(file=str(preview),url=str(preview),path=str(preview))]
                    n=TelegramPlatformEvent(fresh.message_str,fresh,meta,"1",bot)
                    n.is_at_or_wake_command=True
                    await p.observe_arrival(n);await p.waiting(n)
                    nr=module.ProviderRequest(prompt=fresh.message_str,func_tool=ToolSet(tools=[native.SendMessageToUserTool(),*registered]))
                    await p.before(n,nr)
                    tool=nr.func_tool.get_tool(original.name)
                    ctx2=native.ContextWrapper(context=native.AstrAgentContext(event=n,context=core))
                    return await tool.call(ctx2,messages=[image])
                assert "error" not in await next_native(17)
                assert len([k for k,d in api.calls if k=="sendSticker"])==3
                p.cfg["art_item_cooldown_enabled"]=True
                assert "error" in await next_native(18)
                assert len([k for k,d in api.calls if k=="sendSticker"])==3
                preview.write_bytes(b"replaced")
                await send.call(rc,messages=[image])
                assert core.send_message.call_count==3
            await exercise_tool()
            print("Native tool, private video and animated sendSticker, mixed images and permissions passed (offline)")
        finally:
            await p.terminate()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        tmp=Path(folder)
        previous=Path.cwd()
        try:
            os.chdir(tmp)
            asyncio.run(check(tmp))
        finally:
            os.chdir(previous)
