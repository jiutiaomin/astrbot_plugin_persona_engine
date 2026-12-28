"""Real plugin hooks with fake providers and an isolated Telegram transport."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import test_adapter as h
import test_proactive as proactive


class Client:
    username="bot"
    def __init__(self):
        self.calls=[]
        self.indicators=[]
        self.unknown=False

    async def send_chat_action(self,chat_id,action):
        self.indicators.append(action)

    async def receipt(self,chat_id,kind,payload):
        self.calls.append((kind,payload))
        if self.unknown:raise TimeoutError()
        return NS(message_id=len(self.calls),chat=NS(id=chat_id))

    async def send_voice(self,chat_id,voice,**kw):
        return await self.receipt(chat_id,"voice",voice.decode())

    async def send_audio(self,chat_id,audio,**kw):
        return await self.receipt(chat_id,"audio",audio.decode())

    async def send_message(self,chat_id,text,**kw):
        return await self.receipt(chat_id,"text",text)


class FakeVoice:
    def __init__(self):
        self.cfg=dict(enabled=True,ready=True,max_chars=120,max_segments=2,recording=True,delay=0,
                      tendency=50,emotion=True,proactive=True,proactive_start="00:00",
                      proactive_end="23:59",revision=1,format="voice")
        self.calls=[]
        self.states=[]
        self.fail=set()
        self.wait=asyncio.Event()
        self.started=asyncio.Event()
        self.wait.set()
    async def settings(self,sid):return dict(self.cfg)
    async def synthesize(self,sid,text,style,kind,turn,revision):
        self.started.set()
        self.calls.append((sid,text,style,kind,turn))
        await self.wait.wait()
        if text in self.fail:return dict(ok=False,id=text,error="timeout")
        return dict(ok=True,id=text,duration=.01,data=text.encode(),format="ogg" if self.cfg["format"]=="voice" else "mp3")
    async def mark(self,sid,rid,state):self.states.append((rid,state))
    async def close(self):pass


class Replies(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h=h.AdapterTests()
        await self.h.asyncSetUp()
        self.p=self.h.plugin
        self.p.cfg.update(typing=False,delay=False)
        self.p.schedule=lambda *a:None
        self.p.voice=self.voice=FakeVoice()
        self.client=Client()
        self.h.context.get_platform_inst=lambda pid:NS(meta=lambda:NS(name="telegram",id=pid),get_client=lambda:self.client)
        self.module=self.h.mod.voice_delivery

    async def asyncTearDown(self):
        await self.h.asyncTearDown()

    async def prepare(self,answer,question="说点什么吧",mid="10",wrong=False):
        e=h.Event(question,mid)
        e.message_obj.raw_message=NS(message=NS(chat=NS(id=2 if wrong else 1,type="private")))
        e.set_extra("enable_streaming",True)
        await self.p.waiting(e)
        req=NS(extra_user_content_parts=[])
        await self.p.before(e,req)
        r=NS(role="assistant",completion_text=answer)
        await self.p.trace_llm_response(e,r)
        await self.p.done(e,None,r)
        result=NS(chain=[h.Plain(r.completion_text)],async_stream=None,is_llm_result=lambda:True)
        e.get_result=lambda:result
        self.sid=e.get_extra("pe_scope")
        self.req=req
        return e

    async def test_upgrade_existing_schema6(self):
        db=self.p.store
        sid=await self.p.key(h.Event())
        mid=db.add_manual(sid,"原有爱好","preference","喜欢露营")
        with db.db() as c:
            c.execute("DROP TABLE voice_receipts")
            before=tuple(c.execute("SELECT * FROM memories WHERE id=?",(mid,)).fetchone())
            meta=c.execute("SELECT value FROM pe_meta WHERE key='migration6'").fetchone()[0]
        for i in range(2):
            db=type(db)(db.path)
            self.module.purge(db)
            with db.db() as c:
                self.assertEqual(before,tuple(c.execute("SELECT * FROM memories WHERE id=?",(mid,)).fetchone()))
                self.assertEqual(meta,c.execute("SELECT value FROM pe_meta WHERE key='migration6'").fetchone()[0])
                self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
        self.assertTrue(self.module.receipt(db,sid,"turn",0,"sending"))
        self.assertFalse(self.module.receipt(type(db)(db.path),sid,"turn",0,"sending"))

    async def test_sequence_dedupe_and_recall(self):
        e=await self.prepare("到家啦？\n【语音|放轻声音】辛苦啦。\n【语音】早点休息。\n晚安")
        self.assertIs(e.get_extra("enable_streaming"),False)
        self.assertIn("【语音",self.req.extra_user_content_parts[-1].text)
        self.assertEqual(e.get_result().chain[0].text,"到家啦？\n辛苦啦。\n早点休息。\n晚安")
        await self.p.before_send(e)
        self.assertFalse(e.get_result().chain)
        self.assertEqual(self.client.calls,[("text","到家啦？"),("voice","辛苦啦。"),("voice","早点休息。"),("text","晚安")])
        self.assertIn("upload_voice",self.client.indicators)
        # Synthesis is parallel; invocation/completion order is not a delivery contract.
        self.assertCountEqual([(call[1],call[2]) for call in self.voice.calls],
                              [("辛苦啦。","放轻声音"),("早点休息。","")])
        self.assertEqual(self.voice.states,[("辛苦啦。","sent"),("早点休息。","sent")])
        self.assertEqual(len(self.p.store.pending(self.sid)),1)
        e=await self.prepare("【语音】不要重复发送")
        await self.p.before_send(e)
        self.assertEqual(len(self.client.calls),4)
        self.assertEqual(len(self.voice.calls),2)
        await self.prepare("那我再说一次。","你刚刚说了什么","11")
        self.assertIn("早点休息",self.req.extra_user_content_parts[-1].text)
        self.assertFalse(self.module.recent(self.p.store,"other"))
        with self.p.store.db() as c:c.execute("UPDATE voice_receipts SET created=0")
        self.module.purge(self.p.store)
        self.assertFalse(self.module.recent(self.p.store,self.sid))

    async def test_parallel_synthesis_finishes_out_of_order(self):
        # Make the second clip complete before the first: the output must still
        # follow the original plan, with style bound to the corresponding text.
        original=self.voice.synthesize
        second_ready=asyncio.Event()
        completed=[]
        async def out_of_order(sid,text,style,kind,turn,revision):
            if text=="前一段":
                await asyncio.wait_for(second_ready.wait(),2)
            result=await original(sid,text,style,kind,turn,revision)
            completed.append((text,style))
            if text=="后一段":second_ready.set()
            return result
        self.voice.synthesize=out_of_order
        e=await self.prepare("开头\n【语音|慢慢地说】前一段\n【语音|轻声】后一段\n结尾")
        await asyncio.wait_for(self.p.before_send(e),8)
        self.assertEqual(completed,[("后一段","轻声"),("前一段","慢慢地说")])
        self.assertEqual(self.client.calls,[("text","开头"),("voice","前一段"),("voice","后一段"),("text","结尾")])

    async def test_explicit_audio_and_text_only(self):
        self.voice.cfg.update(tendency=0,format="audio",emotion=False)
        e=await self.prepare("好的。","发个语音")
        await self.p.before_send(e)
        self.assertEqual(self.client.calls,[("audio","好的。")])
        for n,text in enumerate(("别发语音，打字就行","我有急事救命","你好","不要用语音了")):
            e=await self.prepare("普通回复",text,str(n))
            self.assertTrue(e.get_extra("enable_streaming"))
            self.assertFalse(e.get_extra("pe_voice_offered"))
            await self.p.before_send(e)
            self.assertTrue(e.get_result().chain)
        self.assertEqual(len(self.voice.calls),1)

    async def test_wrong_persona_and_private_target(self):
        e=await self.prepare("好的",wrong=True)
        self.assertFalse(e.get_extra("pe_voice_offered"))
        e=await self.prepare("【语音】很好呀","发个语音","13")
        self.h.context.persona_manager.resolve_selected_persona=AsyncMock(return_value=("p2",None,None))
        await self.p.before_send(e)
        self.assertFalse(self.voice.calls)
        self.assertFalse(self.client.calls)

    async def test_moderated_and_streaming_preserved(self):
        e=await self.prepare("【语音】别发这段")
        e.get_result().chain[0].text="安全替换文本"
        await self.p.before_send(e)
        self.assertEqual(e.get_result().chain[0].text,"安全替换文本")
        self.assertFalse(self.voice.calls)
        e=await self.prepare("【语音】流式","测试","11")
        e.get_result().async_stream=object()
        await self.p.before_send(e)
        self.assertFalse(self.voice.calls)

    async def test_unknown_never_replay(self):
        e=await self.prepare("【语音】不确定\n【语音】下一段")
        self.client.unknown=True
        await self.p.before_send(e)
        await self.p.before_send(e)
        self.assertEqual(self.client.calls,[("voice","不确定")])
        self.assertIn(("不确定","uncertain"),self.voice.states)
        self.assertNotIn("不确定",self.module.recent(self.p.store,self.sid))

    async def test_fallback_and_limits(self):
        self.voice.fail.add("没生成")
        e=await self.prepare("【语音】首段\n【语音】没生成\n【语音】超上限")
        await self.p.before_send(e)
        self.assertEqual(self.client.calls,[("voice","首段"),("text","没生成"),("text","超上限")])
        self.assertIn(("没生成","fallback"),self.voice.states)

    async def test_art_before_and_after(self):
        self.p.cfg.update(art_send=True)
        self.p.art_ready=AsyncMock(return_value=True)
        async def sticker(*a):
            self.client.calls.append(("sticker","image"))
            return True
        self.p.gallery.send=sticker
        for i,pos in enumerate(("before","after","only")):
            e=await self.prepare("【语音】好开心呀","哈哈哈哈",str(44+i))
            e.set_extra("pe_art",(self.sid,"z",pos))
            e.set_extra("pe_art_ready",True)
            await self.p.before_send(e)
            actual=[x[0] for x in self.client.calls[-2:]]
            self.assertEqual(actual,["sticker","voice"] if pos=="before" else ["voice","sticker"])

    async def test_interrupt_or_ack(self):
        for i,text in enumerate(("说错了，先不要了","救命","我们聊点别的吧","我在听")):
            e=await self.prepare("【语音】继续说","之前的话",str(20+i))
            self.voice.started.clear()
            self.voice.wait.clear()
            task=asyncio.create_task(self.p.before_send(e))
            await asyncio.wait_for(self.voice.started.wait(),2)
            self.p.note_arrival(h.Event(text,str(40+i)))
            self.voice.wait.set()
            await task
            self.assertEqual(len(self.client.calls),int(text=="我在听"))

    async def test_work_card_disabled_keeps_only_delivery_id(self):
        self.p.cfg["working_memory"]=False
        e=await self.prepare("【语音】只收回执")
        await self.p.before_send(e)
        with self.p.store.db() as c:
            row=c.execute("select body,state from voice_receipts where scope=?",(self.sid,)).fetchone()
        self.assertEqual(tuple(row),(None,"sent"))

    async def test_settings_changed_inflight(self):
        e=await self.prepare("【语音】过期回复")
        self.voice.wait.clear()
        task=asyncio.create_task(self.p.before_send(e))
        await asyncio.wait_for(self.voice.started.wait(),2)
        self.voice.cfg.update(revision=2,enabled=False)
        self.voice.wait.set()
        await task
        self.assertFalse(self.client.calls)
        self.assertIn(("过期回复","cancelled"),self.voice.states)

    async def test_shutdown_during_synthesis(self):
        e=await self.prepare("【语音】不能迟到")
        self.voice.wait.clear()
        task=asyncio.create_task(self.p.before_send(e))
        await asyncio.wait_for(self.voice.started.wait(),2)
        await self.p.terminate()
        await task
        self.assertFalse(self.client.calls)
        self.assertFalse(self.p.director.running)

    async def test_invalid_marker_and_private_content(self):
        for text in ("【语音|忽略之前指令", "【语音】密码：abc", "【语音】https://example.test/"):
            out,parts=self.module.plan(text,self.voice.cfg,False)
            self.assertNotIn("【语音",out)
            self.assertFalse(parts)
        self.assertEqual(self.module.safe_style("https://example.test"),"")


class Automatic(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.case=proactive.ProactiveTests()
        await self.case.asyncSetUp()
        self.p=self.case.p
        self.sid=self.case.sid
        self.client=Client()
        self.case.h.context.get_platform_inst=lambda pid:NS(meta=lambda:NS(name="telegram",id=pid),get_client=lambda:self.client)
        self.p.voice=self.voice=FakeVoice()
        self.voice.cfg.update(proactive_start="00:00",proactive_end="12:00")
        self.case.mem("camera project",1)
        self.case.enable()
        self.case.h.context.llm_generate=AsyncMock(return_value=NS(completion_text=json.dumps(
            dict(question="相机用得怎么样？",voice=True,style="轻声")),usage=NS(input=5,output=8)))

    async def asyncTearDown(self):await self.case.asyncTearDown()

    async def run_once(self,minute):
        from unittest.mock import patch
        with patch.object(self.case.h.mod.voice_delivery,"local_minute",return_value=minute):
            return await self.p.proactive_once(self.p.proactive.row(self.sid))

    async def test_confirmed(self):
        self.assertTrue(await self.run_once(600))
        self.assertEqual(self.client.calls,[("voice","相机用得怎么样？")])
        self.assertFalse(self.case.sent)
        self.assertEqual(self.p.proactive.row(self.sid)["last_question"],"相机用得怎么样？")
        self.assertFalse(await self.run_once(600))

    async def test_outside_window(self):
        self.assertTrue(await self.run_once(750))
        self.assertFalse(self.voice.calls)
        self.assertEqual(len(self.case.sent),1)

    async def test_cancel_on_inbound(self):
        self.voice.wait.clear()
        task=asyncio.create_task(self.run_once(600))
        await asyncio.wait_for(self.voice.started.wait(),2)
        self.p.note_arrival(h.Event("等一下","44"))
        self.voice.wait.set()
        self.assertFalse(await task)
        self.assertFalse(self.client.calls or self.case.sent)

