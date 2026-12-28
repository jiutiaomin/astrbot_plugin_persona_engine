"""Telegram sticker sets bound to the private account observed by AstrBot."""
import asyncio
from functools import partial
import re
import secrets
import time
from urllib.parse import parse_qs, urlsplit

from .engine import scope_id
from .expressions import LIMIT, auto_tag


class PackError(ValueError):
    """Safe, user-facing error. Never include a provider exception or a URL."""


def short_name(value):
    if not isinstance(value, str) or len(value) > 256:
        raise PackError("请填写 Telegram 贴纸链接或短名")
    name = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
        if name.lower().startswith(("t.me/", "telegram.me/")):
            name = "https://" + name
        try:
            url = urlsplit(name)
            if url.scheme in ("http", "https") and url.netloc.lower() in ("t.me", "telegram.me"):
                match = re.fullmatch(r"/addstickers/([A-Za-z0-9_]{1,64})/?", url.path, re.I)
                if match:
                    return match[1]
            elif url.scheme == "tg" and url.netloc == "addstickers" and not url.path:
                sets = parse_qs(url.query).get("set", [])
                if len(sets) == 1 and re.fullmatch(r"[A-Za-z0-9_]{1,64}", sets[0]):
                    return sets[0]
        except ValueError:
            pass
        raise PackError("仅支持普通贴纸合集短名或 t.me/addstickers/… 链接")
    return name


async def preview_bytes(sticker):
    # No arbitrary URL downloads. Telegram binds each thumbnail to its original bot.
    image = getattr(sticker, "thumbnail", None)
    if not image and not (sticker.is_video or sticker.is_animated):
        image = sticker
    if not image or (getattr(image, "file_size", 0) or 0) > 3145728:
        return b""
    file = await image.get_file()
    if (getattr(file, "file_size", 0) or 0) > 3145728:
        return b""
    blob = await file.download_as_bytearray()
    return bytes(blob) if len(blob) <= 3145728 else b""


class StickerSets:
    def __init__(self, plugin):
        self.plugin = plugin
        self.previews = {}
        self.jobs = {}
        self.cancelled = set()
        self.downloads = asyncio.Semaphore(2)

    async def client(self, sid):
        p = self.plugin
        row = await p.engine.call(p.proactive.row, sid)
        if not row or not row["sender"].isdigit() or row["umo"] != f'{row["platform"]}:FriendMessage:{row["sender"]}':
            raise PackError("请先通过 Telegram 给当前角色发一条普通私聊消息，再刷新面板")
        if scope_id(row["platform"], row["bot"], row["sender"], row["persona"]) != sid:
            raise PackError("当前私聊绑定已失效")
        platform = p.context.get_platform_inst(row["platform"])
        if not platform or platform.meta().id != row["platform"] or platform.meta().name != "telegram":
            raise PackError("当前 Telegram 适配器未就绪")
        bot = platform.get_client()
        if not bot or str(bot.username) != row["bot"]:
            raise PackError("机器人与会话不匹配，请重新选择")
        persona, _, _ = await p.context.persona_manager.resolve_selected_persona(
            umo=row["umo"], platform_name="telegram")
        if str(persona) != row["persona"]:
            raise PackError("当前人格已切换，请重新选择会话")
        return bot

    def options(self):
        p = self.plugin
        return (bool(p.cfg.get("art_vision")), p.cfg.get("art_vision_provider", ""), p.vector_key())

    async def handle(self, sid, user, data, model):
        p = self.plugin
        action = data.get("action")
        job = self.jobs.get(sid)
        running = job and job["state"] == "running"
        if action in ("status", "cancel"):
            if action == "cancel" and running:
                self.cancelled.add(sid)
                job["message"] = "正在结束当前条目"
            return {"job": dict(job) if job else None}
        if p.closed or not p.cfg.get("enabled", True):
            raise PackError("请先开启插件总开关")
        if running:
            raise PackError("当前会话正在导入，请等待结束")
        if action == "preview":
            name = short_name(data.get("link"))
            bot = await self.client(sid)
            pack = await asyncio.wait_for(bot.get_sticker_set(name=name), 12)
            if pack.sticker_type != "regular":
                raise PackError("此合集属于自定义 Emoji 或面具，无法作为普通贴纸发送")
            if pack.name.lower() != name.lower() or not pack.stickers or len(pack.stickers) > 500:
                raise PackError("合集名称或数量无效")
            total = len(pack.stickers)
            unique = {s.file_unique_id: s for s in pack.stickers if s.file_id and s.file_unique_id}
            known = await p.engine.call(p.gallery.known, sid, unique)
            fresh = [s for uid, s in unique.items() if uid not in known]
            available = max(0, LIMIT - await p.engine.call(p.gallery.count, sid))
            token = secrets.token_urlsafe(24)
            now = time.monotonic()
            self.previews = {k: v for k, v in self.previews.items() if v["expires"] > now}
            if len(self.previews) >= 8:
                self.previews.pop(next(iter(self.previews)))
            self.previews[(user, sid)] = dict(token=token, expires=now + 600, bot=bot,
                stickers=fresh[:available], name=pack.name, total=total, options=self.options(), model=model)
            return dict(token=token, name=pack.name, title=pack.title[:128], total=total,
                        duplicates=total-len(fresh), available=available, importable=min(len(fresh), available),
                        emojis=[s.emoji[:32] for s in pack.stickers if s.emoji][:12])
        if action != "import":
            raise PackError("未知合集操作")
        bot = await self.client(sid)
        # Recheck after the await. Two simultaneous confirmations cannot consume one preview.
        preview = self.previews.get((user, sid))
        if (not preview or data.get("token") != preview["token"] or preview["expires"] <= time.monotonic()
                or preview["bot"] is not bot or preview["options"] != self.options()
                or (self.options()[0] and not self.options()[1] and model != preview["model"])):
            raise PackError("预览已过期或配置已改变，请重新预览")
        if self.jobs.get(sid, {}).get("state") == "running":
            raise PackError("当前会话正在导入")
        self.previews.pop((user, sid))
        if not preview["stickers"]:
            raise PackError("没有可新增的贴纸，请检查重复项和图库容量")
        skipped = preview["total"] - len(preview["stickers"])
        job = dict(state="running", name=preview["name"], total=preview["total"], added=0,
                   skipped=skipped, failed=0, processed=skipped, message="正在导入")
        self.jobs[sid] = job
        self.cancelled.discard(sid)
        p.spawn(self.run(sid, preview, job))
        return {"job": dict(job)}

    async def save(self, sid, st, pack, model, vision):
        p = self.plugin
        if getattr(st, "type", "regular") != "regular":
            return False
        if await p.engine.call(p.gallery.known, sid, [st.file_unique_id]):
            return False
        async with self.downloads:
            try:
                blob = await asyncio.wait_for(preview_bytes(st), 10)
            except Exception as exc:
                if getattr(exc, "retry_after", None) is not None:
                    raise PackError("Telegram 限流，请稍后重新导入，已保存的贴纸将自动跳过") from None
                blob = b""
        kind = "video" if st.is_video else "animated" if st.is_animated else "static"
        add = partial(p.gallery.add, sticker=st.file_id, unique=st.file_unique_id, pack=pack,
                      emoji=st.emoji or "", kind=kind)
        tag = auto_tag(st.emoji)
        try:
            item = await p.engine.call(add, sid, tag, blob)
        except (OSError, SyntaxError, ValueError):
            if not blob:
                raise
            # Even when Pillow cannot decode a thumbnail the original file_id works.
            item = await p.engine.call(add, sid, tag, b"")
        if item:
            p.art.queue(sid, item[0], model, vision and bool(item[1]))
        return bool(item)

    async def run(self, sid, preview, job):
        p = self.plugin
        try:
            for st in preview["stickers"]:
                if sid in self.cancelled or p.closed or not p.cfg.get("enabled", True):
                    job.update(state="cancelled", message="已停止，保留已导入的贴纸")
                    return
                if await self.client(sid) is not preview["bot"] or self.options() != preview["options"]:
                    raise PackError("适配器或设置改变，请重新预览")
                try:
                    added = await self.save(sid, st, job["name"], preview["model"], preview["options"][0])
                    job["added" if added else "skipped"] += 1
                except PackError:
                    raise
                except Exception:
                    job["failed"] += 1
                job["processed"] += 1
                if job["processed"] < job["total"]:
                    await asyncio.sleep(.12)
            job.update(state="done", message="导入结束，标签和索引可在后台继续处理")
        except PackError as exc:
            job.update(state="failed", message=str(exc))
        except Exception:
            job.update(state="failed", message="导入中断，请检查 Telegram 连接后重新预览")
        finally:
            self.cancelled.discard(sid)
            p.diag.note(sid, "贴纸合集", f"{job['message']} · 新增 {job['added']} · 跳过 {job['skipped']} · 失败 {job['failed']}",
                        job["state"] == "failed" or bool(job["failed"]))
