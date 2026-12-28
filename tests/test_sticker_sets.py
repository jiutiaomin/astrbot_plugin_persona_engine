"""End-to-end plugin entry points with the installed PTB SDK and a zero-network transport."""
import asyncio
import io
import json
import sqlite3
import time
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from PIL import Image
import test_adapter as harness
from expressions import Gallery, auto_tag, Cooldown
try:
    from telegram import Update
    from telegram.ext import ExtBot
    from telegram.request import BaseRequest
except ImportError:
    BaseRequest = object


def picture():
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "blue").save(buf, "WEBP")
    return buf.getvalue()


class LocalAPI(BaseRequest):
    read_timeout = 1

    def __init__(self):
        super().__init__()
        self.calls = []
        self.pack_type = "regular"
        self.msg = {"message_id": 15, "date": 100, "chat": {"id": 1, "type": "private"},
                    "from": {"id": 1, "is_bot": False, "first_name": "test"}, "text": "笑死我了"}
        self.stickers = [dict(file_id="native"+str(i), file_unique_id="unique"+str(i), type="regular",
                              width=128, height=128, is_animated=i==1, is_video=i==2,
                              emoji=emoji, set_name="Tiny") for i, emoji in enumerate(["😂","🥺","😡"])]
        self.stickers[2]["thumbnail"] = dict(file_id="thumb", file_unique_id="thumbID", width=32, height=32)

    async def initialize(self):pass
    async def shutdown(self):pass

    async def do_request(self, url, method, request_data=None, **kw):
        name = url.rsplit("/", 1)[-1]
        data = request_data.parameters if request_data else {}
        self.calls.append((name, data))
        if name == "getMe":
            obj = dict(id=100, first_name="synthetic", username="bot", is_bot=True)
        elif name == "getStickerSet":
            obj = dict(name="Tiny", title="合成测试", sticker_type=self.pack_type, stickers=self.stickers)
        elif name == "getFile":
            obj = dict(file_id="file", file_unique_id="item", file_path="sticker.webp", file_size=80)
        elif name == "sticker.webp":
            return 200, picture()
        elif name == "sendSticker":
            obj = self.msg
        else:
            raise AssertionError(name)
        return 200, json.dumps(dict(ok=True, result=obj)).encode()


class GalleryTests(unittest.TestCase):
    def test_short_labels_in_natural_phrases(self):
        with TemporaryDirectory() as tmp:
            g = Gallery(Path(tmp)/"expressions.sqlite3")
            for name in ("放松","惬意","得意","困惑","开心","不开心","满足"):
                g.add("s",name+" 聊天",b"","file"+name,name)
            for phrase,word in [("有点放松，想休息","放松"),("惬意地晒太阳","惬意"),
                                ("看上去很得意","得意"),("稍微困惑但语气温和","困惑"),
                                ("吃饱了很舒适","满足"),("开心","开心")]:
                with self.subTest(phrase=phrase):
                    hits=g.search("s",phrase,"",None)
                    self.assertEqual(hits[0]["tag"],word+" 聊天")
                    self.assertEqual(hits[0]["id"],g.pick("s",phrase,"",None))
            self.assertFalse(g.search("s","正在聊天说天气","",None))
            self.assertFalse(g.search("other","稍微困惑但语气温和","",None))
            self.assertFalse(g.search("s","不太开心","",None))
            self.assertEqual(len(g.search("s","不开心","",None)),1)
            self.assertEqual(len(g.search("s","开心","",None)),1)

    def test_different_rejection_reasons(self):
        with TemporaryDirectory() as tmp:
            g = Gallery(Path(tmp)/"expressions.sqlite3")
            mid,_=g.add("s","举手 开心",b"","file","test")
            self.assertEqual(g.selection("s","月亮","",None)[1],"no_match")
            g.change("s",mid,"used")
            self.assertEqual(g.selection("s","举手","",None)[1],"scope_cooldown")
            with g.db() as c:
                c.execute("UPDATE art SET last=last-180")
            self.assertEqual(g.selection("s","举手","",None)[1],"item_cooldown")
            self.assertTrue(g.search("s","举手","",None))

    def test_configurable_cooldown_selection_ready_and_scope(self):
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            g=Gallery(Path(tmp)/"expressions.sqlite3")
            a,_=g.add("s","开心",b"","a","a")
            b,_=g.add("s","抱抱",b"","b","b")
            other,_=g.add("other","开心",b"","o","o")
            with patch("expressions.time.time",return_value=100000):
                g.change("s",a,"used")
                for policy,first,second in [(Cooldown(),False,False),(Cooldown(0,900),False,True),
                                             (Cooldown(90,0),False,False),(Cooldown(0,0),True,True)]:
                    self.assertEqual(g.ready("s",a,False,policy),first)
                    self.assertEqual(g.ready("s",b,False,policy),second)
                    self.assertEqual(g.pick("s","开心","",None,policy=policy),a if first else None)
                    self.assertEqual(g.pick("s","抱抱","",None,policy=policy),b if second else None)
                    self.assertEqual(g.pick("other","开心","",None,policy=policy),other)
                    self.assertIsNone(g.pick("s","月亮","",None,policy=policy))
                self.assertFalse(g.ready("s","unknown",False,Cooldown(0,0)))
                self.assertTrue(g.ready("s","unknown",True,Cooldown(0,0)))
            with patch("expressions.time.time",return_value=100005):
                self.assertTrue(g.ready("s",b,False,Cooldown(5,60)))
                self.assertFalse(g.ready("s",a,False,Cooldown(5,60)))
            with patch("expressions.time.time",return_value=100060):
                self.assertTrue(g.ready("s",a,False,Cooldown(5,60)))
            self.assertEqual(Cooldown.from_settings({}),Cooldown())
            self.assertEqual(Cooldown.from_settings({"art_scope_cooldown_enabled":False,"art_scope_cooldown_seconds":5,
                 "art_item_cooldown_enabled":False,"art_item_cooldown_minutes":1}),Cooldown(0,0))
            self.assertEqual(Cooldown.from_settings({"art_scope_cooldown_seconds":0,"art_item_cooldown_minutes":1441}),Cooldown())

    def test_upgrade(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"expressions.sqlite3"
            with closing(sqlite3.connect(path)) as c:
                c.execute("""CREATE TABLE art(scope TEXT,id TEXT,tag TEXT,preview TEXT,photo BLOB,
                    sticker TEXT,uses INTEGER DEFAULT 0,last REAL DEFAULT 0,favorite INTEGER DEFAULT 0,
                    model TEXT,vector TEXT,PRIMARY KEY(scope,id))""")
                c.execute("INSERT INTO art(scope,id,tag,sticker,favorite) VALUES('s','a','开心','hidden',1)")
                c.commit()
            g = Gallery(path)
            self.assertEqual(g.info("s","a")["source"], "legacy")
            self.assertEqual(g.page("s",favorites=True)["native"], 1)
            self.assertNotIn("hidden",str(g.page("s")))
            self.assertEqual(Gallery(path).pick("s","开心","",None),"a")
            backups = list(Path(tmp).glob("expressions-pre-v140-*"))
            self.assertEqual(len(backups),1)
            with closing(sqlite3.connect(backups[0])) as c:
                self.assertEqual(c.execute("pragma user_version").fetchone()[0],0)
                self.assertEqual(c.execute("select sticker from art").fetchone()[0],"hidden")

    def test_mood_keyword_vector_and_manual_override(self):
        with TemporaryDirectory() as tmp:
            g = Gallery(Path(tmp)/"expressions.sqlite3")
            a,_ = g.add("s","抱抱 委屈",b"","fileA","A",pack="Tiny")
            b,_ = g.add("s","抱抱 开心",b"","fileB","B",pack="Tiny")
            self.assertEqual(g.pick("s","抱抱","",None,"开心"),b)
            self.assertEqual(g.pick("s","抱抱","",None,"委屈"),a)
            self.assertIsNone(g.pick("s","放假","",None,"开心"))
            g.embed("s",a,"抱抱 委屈","current",[1.,0.])
            self.assertEqual(g.pick("s","拥抱","current",[1.,0.]),a)
            self.assertIsNone(g.pick("s","拥抱","other",[1.,0.]))
            self.assertIsNone(g.pick("other","抱抱","current",[1.,0.]))
            self.assertEqual(g.page("s",1,1,pack="tiny")["total"],2)
            g.change("s",a,"label","抱抱 委屈")
            self.assertFalse(g.relabel("s",a,"抱抱 委屈","过时结果"))
            self.assertFalse(g.info("s",a,"current")["indexed"])
            self.assertIn("开心",auto_tag("😂"))
            self.assertTrue(g.add("other","x",b"","fileA","A"))
            self.assertIsNone(g.add("s","x",b"","new-file","A"))


@unittest.skipIf(BaseRequest is object, "python-telegram-bot unavailable")
class PackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = harness.AdapterTests()
        await self.h.asyncSetUp()
        self.addAsyncCleanup(self.h.asyncTearDown)
        self.api = LocalAPI()
        self.bot = ExtBot("123:unit", request=self.api, get_updates_request=LocalAPI())
        await self.bot.initialize()
        self.addAsyncCleanup(self.bot.shutdown)
        self.ctx = self.h.context
        self.p = self.h.plugin
        self.p.cfg.update(merge=False, art_send=True, semantic=False)
        self.ctx.get_platform_inst=lambda pid:NS(meta=lambda:NS(id="tg",name="telegram"),get_client=lambda:self.bot)
        self.ev = harness.Event("笑死我了")
        self.ev.message_obj.raw_message = Update.de_json({"update_id":1,"message":self.api.msg},self.bot)
        await self.p.observe_arrival(self.ev)
        self.sid = self.ev.get_extra("pe_inbound_scope")
        self.assertTrue(self.sid)
        self.route = self.ctx.routes["/astrbot_plugin_persona_engine/packs/<sid>"]

    async def post(self, action, **fields):
        self.h.request.body=dict(action=action,**fields)
        return await self.route(self.sid)

    async def pack(self):
        r = await self.post("preview",link="https://t.me/addstickers/Tiny")
        self.assertEqual(r["importable"],3)
        self.assertFalse(self.p.gallery.exists(self.sid))
        self.assertNotIn("file_id",str(r))
        self.assertEqual((await self.post("import",token=r["token"]))["job"]["state"],"running")
        await self.finish()

    async def finish(self):
        while self.p.tasks:
            await asyncio.gather(*list(self.p.tasks))

    async def tool(self,feeling="开心",position="only"):
        tools = NS(get_tool=lambda n:NS(active=True),remove_tool=lambda n:None)
        req=NS(extra_user_content_parts=[],func_tool=tools)
        await self.p.waiting(self.ev)
        await self.p.before(self.ev,req)
        self.assertTrue(any("persona_expression" in t.text for t in req.extra_user_content_parts))
        self.assertTrue(self.ev.get_extra("pe_art_allowed"))
        self.result=NS(chain=[harness.Plain("备用文字")],is_llm_result=lambda:True)
        self.ev.get_result=lambda:self.result
        self.assertIn("已选择",await self.p.choose_expression(self.ev,feeling,position))
        await self.p.before_send(self.ev)
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))
        await self.p.trace_llm_response(self.ev,NS(role="assistant"))

    async def test_import_to_native_send(self):
        await self.pack()
        self.assertEqual((await self.post("status"))["job"]["added"],3)
        res=await self.p.web_gallery(self.sid)
        self.assertEqual(res["native"],3)
        self.assertEqual(res["packs"],["Tiny"])
        self.assertEqual({x["kind"] for x in res["art"]},{"video","animated","static"})
        self.assertEqual(sum(bool(x["preview"]) for x in res["art"]),2)
        self.assertNotIn("native0",str(res))
        r=await self.post("preview",link="tg://addstickers?set=Tiny")
        self.assertEqual(r["duplicates"],3)
        self.assertIn("error",await self.post("import",token=r["token"]))
        self.h.request.body=dict(action="search",query="开心")
        matches=await self.p.web_art(self.sid)
        self.assertEqual(matches["art"][0]["emoji"],"😂")
        self.assertFalse(matches["semantic"])
        await self.tool()
        await self.p.before_send(self.ev)
        self.assertFalse(self.result.chain)
        sent=[data for k,data in self.api.calls if k=="sendSticker"]
        self.assertEqual(len(sent),1)
        self.assertEqual(sent[0]["sticker"],"native0")
        self.assertEqual(str(sent[0]["chat_id"]),"1")
        self.assertEqual(sent[0].get("reply_parameters"),None)
        self.assertFalse(self.p.gallery.pick(self.sid,"委屈","",None))

    async def test_natural_description_to_native_sticker(self):
        await self.pack()
        await self.tool("有一点委屈但还是想撒娇","after")
        await self.p.before_send(self.ev)
        await self.p.trace_sent(self.ev)
        self.assertEqual([d["sticker"] for k,d in self.api.calls if k=="sendSticker"],["native1"])

    async def test_delayed_text_overtaken_by_media(self):
        await self.pack()
        await self.p.waiting(self.ev)
        newer=harness.Event("Sticker: 😂","2")
        await self.p.observe_arrival(newer)
        removed=[]
        tools=NS(get_tool=lambda n:NS(active=True),remove_tool=removed.append)
        req=NS(extra_user_content_parts=[],func_tool=tools)
        await self.p.before(self.ev,req)
        self.assertFalse(removed)
        self.assertFalse(self.ev.get_extra("pe_art_allowed"))
        self.assertIn("新消息",await self.p.choose_expression(self.ev,"开心","after"))
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))

    async def test_after_and_new_arrival(self):
        await self.pack()
        await self.tool("委屈","after")
        await self.p.before_send(self.ev)
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))
        await self.p.observe_arrival(harness.Event("新的消息","2"))
        await self.p.trace_sent(self.ev)
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))

    async def test_animated_after(self):
        await self.pack()
        await self.tool("委屈","after")
        await self.p.before_send(self.ev)
        await self.p.trace_sent(self.ev)
        self.assertEqual([d["sticker"] for k,d in self.api.calls if k=="sendSticker"],["native1"])
        self.assertTrue(self.result.chain)

    async def test_disabled_and_error(self):
        await self.pack()
        req=NS(extra_user_content_parts=[],func_tool=NS(get_tool=lambda n:None))
        await self.p.before(self.ev,req)
        self.assertFalse(any("persona_expression" in t.text for t in req.extra_user_content_parts))
        self.assertEqual(await self.p.choose_expression(self.ev,"开心","before"),"不用表情")
        await self.tool("生气","before")
        await self.p.trace_llm_response(self.ev,NS(role="err"))
        await self.p.before_send(self.ev)
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))

    async def test_frequency_block_retains_authorized_tool_and_no_lookup(self):
        from unittest.mock import AsyncMock,patch
        await self.pack()
        class Tools:
            def __init__(self,available=True):self.tools=[NS(name="persona_expression",active=True)] if available else []
            def get_tool(self,n):return next((x for x in self.tools if x.name==n),None)
            def remove_tool(self,n):self.tools=[x for x in self.tools if x.name!=n]
        for i,percent in enumerate((0,45,100)):
            ev=harness.Event("普通聊天",str(300+i))
            ev.message_obj.raw_message=self.ev.message_obj.raw_message
            self.p.cfg["art_frequency"]=percent
            with patch("random.randrange",return_value=60):
                await self.p.observe_arrival(ev);await self.p.waiting(ev)
                req=NS(extra_user_content_parts=[],func_tool=Tools())
                await self.p.before(ev,req)
                self.assertTrue(req.func_tool.get_tool("persona_expression"))
                self.assertEqual(ev.get_extra("pe_art_allowed"),percent==100)
                if percent!=100:
                    self.assertTrue(any("本轮不使用贴纸" in t.text for t in req.extra_user_content_parts))
                    with patch.object(self.p.art,"match",new=AsyncMock()) as match:
                        self.assertEqual(await self.p.choose_expression(ev,"开心","after"),"不用表情")
                        match.assert_not_called()
                    self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))
        req=NS(extra_user_content_parts=[],func_tool=Tools(False))
        await self.p.before(ev,req)
        self.assertIsNone(req.func_tool.get_tool("persona_expression"))
        self.assertFalse(ev.get_extra("pe_art_allowed"))

    async def test_real_settings_route_with_old_config_and_roundtrip(self):
        import json
        path=Path(self.h.tmp.name)/"settings.json"
        class Cfg(dict):
            async def save_config_async(store):
                path.write_text(json.dumps(store),"utf8")
                return True
        self.p.cfg=Cfg(self.p.cfg)
        self.p.cfg.pop("art_frequency",None)
        route=self.ctx.routes["/astrbot_plugin_persona_engine/settings"]
        self.assertTrue(self.p.art_opportunity(harness.Event("旧配置")))
        for value in (0,35,100):
            self.h.request.body={"art_frequency":value}
            self.assertTrue((await route())["ok"])
            self.p.cfg=Cfg(json.loads(path.read_text("utf8")))
            self.assertEqual(self.p.cfg["art_frequency"],value)
        for invalid in (True,-1,101,42.5,"35"):
            self.h.request.body={"art_frequency":invalid}
            self.assertIn("error",await route())
        self.assertEqual(self.p.cfg["art_frequency"],100)

    async def test_merged_refusal_also_preserves_streaming(self):
        await self.pack()
        # Drive the public plugin hooks; reduce only the synthetic clock duration.
        impl=self.p.debouncer.submit
        async def short(key,event,window,combine,*args,**kwargs):
            return await impl(key,event,.8,combine,*args,**kwargs)
        self.p.debouncer.submit=short
        self.p.cfg.update(delay=False,merge=True,merge_strategy="quiet",art_frequency=100)
        second=harness.Event("但是只发文字","two")
        t=asyncio.create_task(self.p.waiting(self.ev))
        for _ in range(200):
            if self.p.debouncer.batches:break
            await asyncio.sleep(.003)
        self.assertTrue(self.p.debouncer.batches)
        await self.p.observe_arrival(second)
        await asyncio.gather(t,self.p.waiting(second))
        self.assertTrue(second.stopped)
        self.assertIn("只发文字",self.ev.get_message_str())
        self.assertIsNone(self.ev.get_extra("enable_streaming"))
        self.assertFalse(self.p.art_current(self.ev))

    async def test_cooldown_settings_route_roundtrip_and_reenable(self):
        from unittest.mock import patch
        path=Path(self.h.tmp.name)/"cooldowns.json"
        class Cfg(dict):
            async def save_config_async(store):
                path.write_text(json.dumps(store),"utf8")
                return True
        self.p.cfg=Cfg(self.p.cfg)
        route=self.ctx.routes["/astrbot_plugin_persona_engine/settings"]
        scope="art_scope_cooldown_enabled";item="art_item_cooldown_enabled"
        seconds="art_scope_cooldown_seconds";minutes="art_item_cooldown_minutes"
        self.assertEqual(self.p.cooldown_policy().scope,90)
        self.assertEqual(self.p.cooldown_policy().item,900)
        self.h.request.body={scope:False,item:False,seconds:5,minutes:2}
        self.assertTrue((await route())["ok"])
        self.p.cfg=Cfg(json.loads(path.read_text("utf8")))
        self.assertEqual(self.p.cooldown_policy().scope,0)
        self.assertEqual(self.p.cooldown_policy().item,0)
        self.p.bridge.note_attempt(self.sid,"attempt")
        self.assertFalse(self.p.bridge.cooling(self.sid,"attempt"))
        self.h.request.body={item:True}
        self.assertTrue((await route())["ok"])
        self.assertEqual(self.p.cooldown_policy().item,120)
        self.assertTrue(self.p.bridge.cooling(self.sid,"attempt"))
        self.assertFalse(self.p.bridge.cooling(self.sid,"other"))
        self.h.request.body={scope:True}
        self.assertTrue((await route())["ok"])
        self.assertTrue(self.p.bridge.cooling(self.sid,"other"))
        self.assertFalse(self.p.bridge.cooling("another", "attempt"))
        self.assertEqual(self.p.cooldown_policy().scope,5)
        for key,value in [(scope,0),(item,"false"),(seconds,0),(seconds,86401),(seconds,1.5),(minutes,0),(minutes,1441),(minutes,True)]:
            self.h.request.body={key:value}
            self.assertIn("error",await route())
        self.assertEqual(self.p.cfg[seconds],5);self.assertEqual(self.p.cfg[minutes],2)
        self.h.request.body={seconds:86400,minutes:1440}
        self.assertTrue((await route())["ok"])
        self.assertEqual(self.p.cooldown_policy().scope,86400)
        self.assertEqual(self.p.cooldown_policy().item,86400)

    async def test_disabled_cooldowns_allow_next_turn_but_not_repeat(self):
        await self.pack()
        async def reply(mid,feeling="开心"):
            e=harness.Event("普通聊天",str(mid))
            e.message_obj.raw_message=self.ev.message_obj.raw_message
            await self.p.observe_arrival(e);await self.p.waiting(e)
            req=NS(extra_user_content_parts=[],func_tool=NS(get_tool=lambda n:NS(active=True)))
            await self.p.before(e,req)
            result=NS(chain=[harness.Plain("备份文字")],is_llm_result=lambda:True)
            e.get_result=lambda:result
            chosen=await self.p.choose_expression(e,feeling,"before")
            await self.p.trace_llm_response(e,NS(role="assistant"))
            await self.p.before_send(e);await self.p.before_send(e)
            await self.p.choose_expression(e,feeling,"before");await self.p.before_send(e)
            return chosen
        self.assertIn("已选择",await reply(1))
        self.assertEqual(sum(k=="sendSticker" for k,d in self.api.calls),1)
        self.assertIn("发送间隔",await reply(2,"委屈"))
        self.p.cfg["art_scope_cooldown_enabled"]=False
        self.assertIn("同图间隔",await reply(3))
        self.assertIn("已选择",await reply(4,"委屈"))
        self.p.cfg["art_item_cooldown_enabled"]=False
        self.assertIn("已选择",await reply(5));self.assertIn("已选择",await reply(6))
        self.assertEqual(sum(k=="sendSticker" for k,d in self.api.calls),4)
        self.p.cfg["art_scope_cooldown_enabled"]=True
        self.assertIn("发送间隔",await reply(7))
        self.assertEqual(sum(k=="sendSticker" for k,d in self.api.calls),4)
        self.p.cfg["art_scope_cooldown_enabled"]=False
        self.assertIn("没有匹配",await reply(8,"月亮"))
        self.assertEqual(sum(k=="sendSticker" for k,d in self.api.calls),4)

    async def test_final_ready_rechecks_config_and_role_after_io(self):
        from unittest.mock import AsyncMock,patch
        await self.pack()
        mid=self.p.gallery.pick(self.sid,"开心","",None)
        self.p.cfg.update(art_scope_cooldown_enabled=False,art_item_cooldown_enabled=False)
        self.p.bridge.note_attempt(self.sid,mid)
        async def enable_during_lookup(*args):
            self.p.cfg["art_scope_cooldown_enabled"]=True
            return True
        with patch.object(self.p.engine,"call",new=AsyncMock(side_effect=enable_during_lookup)) as lookup:
            self.assertFalse(await self.p.art_ready(self.sid,mid))
            self.assertEqual(lookup.await_count,1)
        self.p.cfg["art_scope_cooldown_enabled"]=False
        with patch.object(self.p,"key",new=AsyncMock(return_value="different-role")):
            self.assertFalse(await self.p.art_ready(self.sid,mid,event=self.ev))

    async def test_failed_send_not_retried_and_cooldown_still_covers_uncertain_attempt(self):
        from unittest.mock import AsyncMock,patch
        await self.pack()
        await self.tool("开心","only")
        with patch.object(self.p.gallery,"send",new=AsyncMock(side_effect=RuntimeError("unknown result"))) as send:
            await self.p.before_send(self.ev)
            self.assertTrue(self.result.chain)
            await self.p.before_send(self.ev)
            self.assertEqual(send.await_count,1)
        self.assertTrue(self.ev.get_extra("pe_native_attempt"))
        other=harness.Event("聊天","later")
        other.message_obj.raw_message=self.ev.message_obj.raw_message
        await self.p.observe_arrival(other);await self.p.waiting(other)
        req=NS(extra_user_content_parts=[],func_tool=NS(get_tool=lambda n:NS(active=True)))
        await self.p.before(other,req)
        self.assertIn("发送间隔",await self.p.choose_expression(other,"委屈","after"))
        self.p.cfg.update(art_scope_cooldown_enabled=False,art_item_cooldown_enabled=False)
        await self.p.before_send(self.ev)
        self.assertTrue(self.result.chain)
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))

    async def test_probability_boundaries_and_one_draw(self):
        from unittest.mock import patch
        with patch("random.randrange",side_effect=[39,40]) as draw:
            self.p.cfg["art_frequency"]=40
            a,b=harness.Event("第一轮"),harness.Event("第二轮")
            for _ in range(5):self.assertTrue(self.p.art_current(a))
            for _ in range(5):self.assertFalse(self.p.art_current(b))
            self.p.cfg["art_frequency"]=0
            self.assertFalse(self.p.art_current(a))
            del self.p.cfg["art_frequency"]
            self.assertTrue(self.p.art_current(harness.Event("旧配置")))
            self.assertFalse(self.p.art_current(harness.Event("不要发贴纸")))
            self.assertFalse(self.p.art_current(harness.Event("/help")))
            self.assertEqual(draw.call_count,2)

    async def test_only_cannot_replace_requested_answer(self):
        self.ev.message_str="怎么学会游泳？"
        await self.pack();await self.tool("开心","only")
        self.assertEqual(self.ev.get_extra("pe_art")[2],"after")
        await self.p.before_send(self.ev);self.assertTrue(self.result.chain)
        self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))
        await self.p.trace_sent(self.ev)
        self.assertEqual(sum(k=="sendSticker" for k,_ in self.api.calls),1)

    async def test_no_second_match_and_skips_generic_even_with_vector(self):
        from unittest.mock import AsyncMock,patch
        await self.pack();await self.p.waiting(self.ev)
        req=NS(extra_user_content_parts=[],func_tool=NS(get_tool=lambda n:NS(active=True)))
        await self.p.before(self.ev,req)
        with patch.object(self.p.art,"match",new=AsyncMock(return_value=((None,"no_match"),False))) as match:
            await self.p.choose_expression(self.ev,"快乐","before")
            await self.p.choose_expression(self.ev,"笑哭","before")
            self.assertEqual(match.await_count,1)
        row=self.p.gallery.page(self.sid)["art"][0]
        self.p.gallery.embed(self.sid,row["id"],row["tag"],"fake",[1.,0.])
        self.assertTrue(self.p.gallery.info(self.sid,row["id"],"fake")["indexed"])
        for f in ("表情","安"):
            self.assertIsNone(self.p.gallery.pick(self.sid,f,"fake",[1.,0.]))

    async def test_delay_applies_before_sticker_and_overtaken_keeps_text(self):
        await self.pack()
        for i,interrupt in enumerate((True,False)):
            ev=harness.Event("笑死我了",str(201+i))
            ev.message_obj.raw_message=self.ev.message_obj.raw_message
            await self.p.observe_arrival(ev);await self.p.waiting(ev)
            req=NS(extra_user_content_parts=[],func_tool=NS(get_tool=lambda n:NS(active=True)))
            await self.p.before(ev,req)
            self.assertIn("已选择",await self.p.choose_expression(ev,"开心","only"))
            result=NS(chain=[harness.Plain("文字备份")],is_llm_result=lambda:True)
            ev.get_result=lambda:result
            await self.p.trace_llm_response(ev,NS(role="assistant"))
            self.p.cfg.update(delay=True,delay_mode="fixed",delay_fixed=.2,delay_max=1)
            t=time.monotonic();pending=asyncio.create_task(self.p.before_send(ev))
            await asyncio.sleep(.04)
            self.assertFalse(any(k=="sendSticker" for k,_ in self.api.calls))
            if interrupt:await self.p.observe_arrival(harness.Event("等等","next"))
            await pending
            self.assertEqual(bool(result.chain),interrupt)
            self.assertEqual(sum(k=="sendSticker" for k,_ in self.api.calls),int(not interrupt))
            if not interrupt:self.assertGreaterEqual(time.monotonic()-t,.18)

    async def test_invalid_scope_and_replay(self):
        self.h.request.username="guest"
        self.assertEqual((await self.post("preview",link="Tiny"))["status_code"],403)
        self.h.request.username="admin"
        for url in ("t.me/addemoji/Tiny","https://t.me.other/addstickers/Tiny","https://host/Tiny","bad/name","tg://addstickers?set="):
            self.assertIn("error",await self.post("preview",link=url))
        self.assertFalse(any(k=="getStickerSet" for k,_ in self.api.calls))
        self.api.pack_type="custom_emoji"
        self.assertIn("error",await self.post("preview",link="Tiny"))
        self.api.pack_type="regular"
        token=(await self.post("preview",link="Tiny"))["token"]
        async def new_persona(**kw):return "new",None,False
        self.ctx.persona_manager.resolve_selected_persona=new_persona
        self.assertIn("error",await self.post("import",token=token))
        self.ctx.persona_manager.resolve_selected_persona=self.ctx.persona
        self.assertIn("error",await self.post("import",token="wrong"))
        await self.post("import",token=token)
        await self.post("cancel")
        await self.finish()
        self.assertEqual((await self.post("status"))["job"]["state"],"cancelled")
        self.assertIn("error",await self.post("import",token=token))

    async def test_vision_reindex_and_mood_switch(self):
        self.p.cfg.update(art_vision=True,art_vision_provider="vision",semantic=True,embedding_provider="vector",memory=False)
        generated=[]
        async def vision(**kwargs):
            generated.append(kwargs)
            return NS(completion_text="笑哭 开心",usage=None)
        self.ctx.llm_generate=vision
        async def embed(text):return [1.,0.]
        self.ctx.get_provider_by_id=lambda _:NS(model="v1",get_embedding=embed)
        await self.pack()
        self.assertEqual(len(generated),2)
        self.assertTrue(all(r["chat_provider_id"]=="vision" for r in generated))
        self.assertEqual((await self.p.web_gallery(self.sid))["indexed"],3)
        self.ctx.get_provider_by_id=lambda _:NS(model="v2",get_embedding=embed)
        self.assertEqual((await self.p.web_gallery(self.sid))["indexed"],0)
        await self.p.art.backfill(self.sid,self.p.vector_key())
        self.assertEqual((await self.p.web_gallery(self.sid))["indexed"],3)
        evo=self.h.mod.evo
        with self.p.store.db() as c:
            role=evo.read(c,self.sid)
            evo.capture(role,time.time(),{"开心":.9})
            evo.write(c,self.sid,role)
        self.assertEqual(await self.p.art.mood(self.sid),"开心")
        self.p.cfg["emotion"]=False
        self.assertEqual(await self.p.art.mood(self.sid),"")
        self.p.cfg["emotion"]=True
        with self.p.store.db() as c:
            role=evo.read(c,self.sid)
            role["prefs"]["voice"]=False
            evo.write(c,self.sid,role)
        self.assertEqual(await self.p.art.mood(self.sid),"")
