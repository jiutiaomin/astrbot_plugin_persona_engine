"""Offline end-to-end voice contract. Run with path to the AstrBot 4.30.5 sources."""
import asyncio
import importlib
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root.parent),str(root),str(root/"tests"),str(Path(sys.argv[1]).resolve())]


async def run(tmp):
    import httpx
    from astrbot.api.platform import AstrBotMessage,MessageType,PlatformMetadata
    from astrbot.core.platform.sources.telegram.tg_event import TelegramPlatformEvent
    from astrbot.core.message.components import Plain
    from astrbot.core.message.message_event_result import MessageChain,MessageEventResult,ResultContentType
    from astrbot.api.provider import ProviderRequest,LLMResponse
    from astrbot.api.web import PluginRequest,bind_request_context
    from starlette.requests import Request
    from telegram import Update
    from telegram.ext import ExtBot
    from test_sticker_sets import LocalAPI
    from test_adapter import Context
    from test_voice_provider import reply,samples

    class Transport(LocalAPI):
        async def do_request(self,url,method,request_data=None,**kw):
            name=url.rsplit("/",1)[-1]
            if name=="getMe":return await super().do_request(url,method,request_data,**kw)
            assert name in ("sendVoice","sendAudio","sendMessage","sendChatAction")
            data=request_data.parameters
            assert str(data["chat_id"])=="1"
            if name in ("sendVoice","sendAudio"):
                files=request_data.multipart_data
                raw=next(iter(files.values()))[1]
                assert raw.startswith(b"OggS") if name=="sendVoice" else raw.startswith((b"ID3",b"\xff"))
            self.calls.append((name,data))
            return 200,json.dumps({"ok":True,"result":True if name=="sendChatAction" else self.msg}).encode()

    api=Transport()
    mod=importlib.import_module(root.name+".main")
    vp=importlib.import_module(root.name+".voice_provider")
    calls=[]
    def mock(request):
        assert request.url.host=="api.xiaomimimo.com"
        assert request.headers["Authorization"]=="Bearer isolated-key"
        payload=json.loads(request.content)
        assert payload["messages"][-1]["content"]=="喝点热水吧。"
        calls.append(payload)
        return httpx.Response(200,json=reply(samples(),{"total_tokens":12}))

    async with ExtBot("123:unit",request=api,get_updates_request=Transport()) as bot:
        ctx=Context()
        meta=PlatformMetadata(name="telegram",description="test",id="tg")
        ctx.get_platform_inst=lambda pid:NS(meta=lambda:meta,get_client=lambda:bot)
        with patch.object(mod.StarTools,"get_data_dir",return_value=tmp):
            p=mod.PersonaEngine(ctx,dict(typing=False,merge=False,semantic=False))
        p.schedule=lambda *a:None
        p.voice.backend=vp.MiMoProvider(httpx.MockTransport(mock))
        await p.initialize()
        def event(mid):
            msg=AstrBotMessage()
            msg.type=MessageType.FRIEND_MESSAGE
            msg.self_id=bot.username
            msg.sender=NS(user_id="1",nickname="synthetic")
            msg.message_id=str(mid)
            msg.message_str="我到家啦"
            msg.message=[Plain(msg.message_str)]
            msg.raw_message=Update.de_json({"update_id":mid,"message":dict(api.msg,message_id=mid)},bot)
            e=TelegramPlatformEvent(msg.message_str,msg,meta,"1",bot)
            e.is_at_or_wake_command=True
            e.set_extra("enable_streaming",True)
            return e
        sid=await p.key(event(1))
        path="/"+mod.NAME+"/voice/<sid>"
        async def route(user,body=None):
            async def receive():return {"type":"http.request","body":json.dumps(body).encode()}
            req=Request(dict(type="http",method="GET" if body is None else "POST",path=path,
                        headers=[(b"content-type",b"application/json")],query_string=b""),receive)
            with bind_request_context(PluginRequest(req,username=user)):
                r=await ctx.routes[path](sid)
                assert r.status_code==(403 if user=="guest" else 200)
                assert b"isolated-key" not in r.body
                return json.loads(r.body)
        try:
            await route("guest")
            await route("guest",{"action":"service","name":"test","api_key":"isolated-key"})
            assert not (await route("admin"))["services"]
            assert (await route("admin",{"action":"service","name":"test","api_key":"isolated-key"}))["ok"]
            for i,fmt in enumerate(("voice","audio")):
                assert (await route("admin",dict(action="settings",settings=dict(
                    enabled=True,recording=True,delay=0,cooldown=0,format=fmt))))["ok"]
                e=event(i+11)
                await p.observe_arrival(e)
                await p.waiting(e)
                assert e.get_extra("enable_streaming") is False
                req=ProviderRequest(prompt=e.message_str)
                await p.before(e,req)
                assert e.get_extra("pe_voice_offered")
                r=LLMResponse(role="assistant",result_chain=MessageChain().message("回来啦。\n【语音|轻声】喝点热水吧。"))
                await p.trace_llm_response(e,r)
                assert r.completion_text=="回来啦。\n喝点热水吧。"
                await p.done(e,None,r)
                e.set_result(MessageEventResult(chain=[Plain(r.completion_text)],result_content_type=ResultContentType.LLM_RESULT))
                await p.before_send(e)
                assert not e.get_result().chain
            public=await route("admin")
            assert public["today"]["calls"]==len(calls)==2
            assert [r["status"] for r in public["records"]]==["sent","sent"]
            assert [name for name,d in api.calls if name!="sendChatAction"]==["getMe","sendMessage","sendVoice","sendMessage","sendAudio"]
            assert any(d.get("action")=="record_voice" for name,d in api.calls)
            import subprocess
            draft=dict(mode="design",design="温柔",voice="冰糖",reference="")
            preview=await route("admin",dict(action="preview",draft=draft,confirm=True,
                revision=public["settings"]["revision"],text="喝点热水吧。"))
            play=await route("admin",dict(action="play",id=preview["id"]))
            view=await route("admin")
            assert preview["audio_base64"]==play["audio_base64"]
            assert view["settings"]==public["settings"] and view["records"]==public["records"]
            assert view["today"]["calls"]==3 and view["previews"][0]["cached"]
            assert calls[-1]["model"].endswith("voicedesign")
            subprocess.run(["node",str(root/"tests/dashboard_voice.cjs"),sys.argv[1]],
                input=json.dumps(dict(view=view,preview=preview,play=play)).encode(),check=True,timeout=20)
            await route("admin",dict(action="clear",kind="preview",confirm=True))
            missing=await route("admin",dict(action="play",id=preview["id"]))
            assert not missing["ok"] and "缓存" in missing["error"]
            assert (await route("admin"))["records"]==public["records"]
            print("PASS dashboard GET/POST branches + SDK, draft preview and cached replay")
            print("PASS native hooks, web authorization, isolated provider, WAV to Opus/MP3, PTB order and receipts")
        finally:await p.terminate()
        assert not p.tasks and not p.director.running and not p.voice._jobs


if __name__=="__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        os.environ["ASTRBOT_ROOT"]=d
        old=Path.cwd()
        try:
            os.chdir(d)
            asyncio.run(run(Path(d).resolve()))
        finally:os.chdir(old)

