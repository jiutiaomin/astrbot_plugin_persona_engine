"""Recover Telegram stickers only from authenticated, unmodified inbound previews."""
import asyncio
import hashlib
import time
from collections import OrderedDict
from copy import copy
from pathlib import Path

from .expressions import MAX_COOLDOWN_SECONDS, _native_id
from .message_batch import parts_for


def fingerprint(path):
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            data = stream.read(3 * 1024 * 1024 + 1)
        if 0 < len(data) <= 3 * 1024 * 1024:
            return hashlib.sha256(data).digest()
    except OSError:
        return None


def private_message(event):
    msg = getattr(getattr(event.message_obj, "raw_message", None), "message", None)
    chat = getattr(msg, "chat", None)
    if chat and chat.type == "private" and str(chat.id) == event.get_sender_id():
        return msg


class StickerBridge:
    def __init__(self, plugin):
        self.plugin = plugin
        self.entries = OrderedDict()
        self.recent = OrderedDict()

    def prune_recent(self,now):
        while self.recent and next(iter(self.recent.values())) <= now-MAX_COOLDOWN_SECONDS:
            self.recent.popitem(last=False)

    def note_attempt(self,sid,mid):
        # Retain attempts even when cooldown is off so re-enabling still works.
        # An unknown API result is never retried by this turn.
        now=time.monotonic()
        self.prune_recent(now)
        self.recent[sid,mid]=now
        self.recent.move_to_end((sid,mid))
        while len(self.recent)>8192:self.recent.popitem(last=False)

    def blocked(self,sid,policy=None):
        policy=policy or self.plugin.cooldown_policy()
        now=time.monotonic()
        self.prune_recent(now)
        scope_blocked=False
        items=set()
        for (scope,item),at in self.recent.items():
            if scope!=sid:continue
            if policy.scope and at>now-policy.scope:scope_blocked=True
            if policy.item and at>now-policy.item:items.add(item)
        return scope_blocked,frozenset(items)

    def cooling(self,sid,mid,policy=None):
        scope,items=self.blocked(sid,policy)
        return scope or mid in items

    async def remember(self, event, sid, image_type, temp_root, resolved=(), source=None):
        if source is None:
            msg=private_message(event)
            components=event.message_obj.message
        else:
            msg=getattr(source.raw,"message",None)
            chat=getattr(msg,"chat",None)
            if not chat or chat.type!="private" or str(chat.id)!=event.get_sender_id():
                return
            components=source.components
        st = getattr(msg, "sticker", None)
        if not st or st.type != "regular" or not st.file_id or not st.file_unique_id:
            return
        images = [part for part in components if isinstance(part, image_type)]
        if len(images) != 1:
            return
        if images[0].path:
            path = Path(images[0].path)
            if path.suffix.lower() not in {".webp",".jpg",".jpeg",".png"}:
                return
        else:
            # 4.30.5 resolves the Telegram URL before on_llm_request.
            # Never download a URL or guess among multiple attachments.
            if (not isinstance(resolved, (list, tuple)) or len(resolved) != 1
                    or not isinstance(resolved[0], str)
                    or not (images[0].url or "").startswith(("https://", "http://"))
                    or getattr(msg, "reply_to_message", None)):
                return
            path = Path(resolved[0])
            if not path.name.startswith("media_image_") or path.suffix.lower() not in {".webp", ".jpg", ".jpeg", ".png"}:
                return
        if not path.is_absolute() or path.parent != temp_root:
            return
        digest = await asyncio.to_thread(fingerprint, path)
        if digest and not self.plugin.closed:
            mid = _native_id(st.file_unique_id)
            self.entries[sid, path] = (time.monotonic() + 86400, digest, st.file_id, mid)
            self.entries.move_to_end((sid, path))
            while len(self.entries) > 256:
                self.entries.popitem(last=False)

    async def lookup(self, sid, path):
        key = sid, Path(path)
        item = self.entries.get(key)
        if item:
            if item[0] > time.monotonic() and await asyncio.to_thread(fingerprint, key[1]) == item[1]:
                return item[2:]
            self.entries.pop(key, None)

    async def install(self, event, req, sid):
        # The built-in tool retains all file, session and caller-owned output checks.
        from astrbot.core.astr_agent_runtime.tools import message_tools as native
        parts=parts_for(event)
        for part in parts:
            # Only the single-event case has an unambiguous fallback mapping to
            # the final request's resolved URL. Never map an album or adjacent photo
            # to the first sticker merely because it shares a batch.
            resolved=getattr(req,"image_urls",()) if len(parts)==1 else ()
            await self.remember(event,sid,native.Comp.Image,Path(native.get_astrbot_temp_path()).resolve(),
                                resolved,source=part)
        tools = getattr(req, "func_tool", None)
        tool = tools.get_tool("send_message_to_user") if tools else None
        if (type(tool) is not native.SendMessageToUserTool or not getattr(tool, "active", True)
                or getattr(tool, "_pe_bridge", False)):
            return
        local = copy(tool)
        local._pe_bridge = True
        local.description += " 普通照片和绘图仍用 image。不要把 Telegram 贴纸预览图当作照片发送。"

        async def call(context, **kwargs):
            messages = kwargs.get("messages")
            if (context.context.event is event and isinstance(messages, list)
                    and any(isinstance(x, dict) and str(x.get("type")).lower() == "image"
                            and x.get("path") for x in messages)):
                ctx = copy(context)
                ctx.context = copy(context.context)
                ctx.context.context = Delivery(context.context.context, self, event, sid, native.Comp.Image)
                return await tool.call(ctx, **kwargs)
            return await tool.call(context, **kwargs)

        local.call = call
        req.func_tool = copy(tools)
        req.func_tool.tools = [local if t is tool else t for t in tools.tools]


class Delivery:
    """Request-local delegate. No mutation of the shared bot, adapter or registry."""
    def __init__(self, core, bridge, event, sid, image_type):
        self.core, self.bridge, self.event = core, bridge, event
        self.sid, self.image_type = sid, image_type

    def __getattr__(self, name):
        return getattr(self.core, name)

    async def send_message(self, target, chain):
        event, sid, p = self.event, self.sid, self.bridge.plugin
        msg = private_message(event)
        if not msg or str(target) != event.unified_msg_origin:
            return await self.core.send_message(target, chain)
        known = {}
        for i, part in enumerate(chain.chain):
            if isinstance(part, self.image_type) and part.path:
                hit = await self.bridge.lookup(sid, part.path)
                if hit:
                    known[i] = hit
        if not known:
            return await self.core.send_message(target, chain)

        async def forward(parts):
            if not parts:
                return True
            segment = copy(chain)
            segment.chain = parts
            return await self.core.send_message(target, segment)

        # Process in order. Never re-send a partial batch or fall back to a photo.
        start = 0
        skipped = False
        for index, (file_id, mid) in known.items():
            if not await forward(chain.chain[start:index]):
                return False
            start = index + 1
            async with p.send_lock:
                if (not p.art_current(event) or event.get_extra("pe_native_attempt")
                        or not await p.art_ready(sid,mid,True,event)
                        or not p.art_current(event)):
                    skipped = True
                    continue
                event.set_extra("pe_native_attempt", True)
                event.set_extra("pe_art", None)
                self.bridge.note_attempt(sid,mid)
                try:
                    sent = await asyncio.wait_for(msg.reply_sticker(sticker=file_id, do_quote=False), 12)
                    if not sent:
                        raise RuntimeError()
                except Exception:
                    p.diag.note(sid, "贴纸分流", "原生发送未确认，不重试", True)
                    raise RuntimeError("贴纸发送结果未知，请勿重发，继续文字回复") from None
                self.bridge.note_attempt(sid,mid)
                p.diag.note(sid, "贴纸分流", "已从预览恢复 Telegram 原生贴纸")
                try:
                    await p.engine.call(p.gallery.change, sid, mid, "used")
                except Exception:
                    p.diag.note(sid, "贴纸分流", "已发送，使用统计更新失败", True)
        ok = await forward(chain.chain[start:])
        if skipped:
            p.diag.note(sid, "贴纸分流", "本轮未开放贴纸、冷却中、已处理或本轮失效")
            raise RuntimeError("部分贴纸已跳过，其他内容可能已发出，请勿重发")
        return ok
