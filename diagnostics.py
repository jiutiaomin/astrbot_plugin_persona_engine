"""Bounded, scope-local operational events. Never record prompts, IDs or provider errors."""
from collections import deque
import time

from . import evolution


class Diagnostics:
    def __init__(self):
        self.events = deque(maxlen=300)
        self.workers = {}
        self.typing = set()

    def note(self, sid, name, message, warning=False):
        self.events.appendleft((sid, dict(created=time.time(), name=name, message=message, warning=warning)))

    def recent(self, sid):
        return [row for scope, row in self.events if scope == sid][:60]

    async def run(self, plugin, sid):
        cfg, call = plugin.cfg, plugin.engine.call
        checks = []

        def add(name, status, message):
            checks.append(dict(name=name, status=status, message=message))

        def worker(key, name, enabled):
            task = self.workers.get(key)
            if not enabled:
                add(name, "关闭", "不执行后台任务")
            elif task is None or task.done() or task.cancelling():
                add(name, "异常", "任务未运行，请检查插件启动日志")
            else:
                add(name, "正常", "后台任务运行中")

        enabled = cfg.get("enabled", True)
        memory = enabled and cfg.get("memory", True)
        add("插件", "正常" if enabled else "关闭", "管理接口可用")
        try:
            state = await call(plugin.store.state, sid)
            await call(plugin.store.recall, sid, "插件自检测试词")
            add("记忆库与检索", "正常" if memory else "关闭",
                "会话读取与关键词试查通过" + (" · 自动召回开启" if cfg.get("automatic", True) else " · 自动召回关闭"))
        except Exception:
            state = {}
            add("记忆库与检索", "异常", "无法读取会话或执行关键词检索")
        try:
            role = await call(evolution.profile, plugin.store, sid, True)
            add("人格与情绪", "正常" if role.get("core") else "待确认",
                ("已读取人格基线" if role.get("core") else "等待载入人格基线") +
                (" · 成长开启" if cfg.get("growth") else " · 成长关闭") +
                (" · 情绪开启" if cfg.get("emotion", True) else " · 情绪关闭"))
        except Exception:
            add("人格与情绪", "异常", "无法读取人格档案")
        for label, pid in [("最近聊天模型", state.get("model")),
                           ("后台分析模型", cfg.get("analysis_provider") or state.get("model"))]:
            try:
                registered = pid and plugin.context.get_provider_by_id(pid)
            except Exception:
                registered = False
            add(label, "正常" if registered else "待确认",
                "已在 AstrBot 注册，未请求生成" if registered else "尚无模型记录或服务未加载")

        key = plugin.vector_key()
        if not enabled or not cfg.get("semantic", True):
            add("语义检索", "关闭", "本次未请求 Embedding")
        elif not cfg.get("embedding_provider"):
            add("语义检索", "待确认", "未选择服务，使用关键词")
        else:
            vector = await plugin.vector("Persona Engine 连接自检") if key else None
            if vector:
                add("语义检索", "正常", f"连接成功 · {len(vector)} 维")
            else:
                add("语义检索", "异常", "未获取有效向量，请检查模型配置、网络与额度")
        if key and memory:
            try:
                total, indexed, _ = await call(plugin.store.index_batch, sid, key)
                paused = time.monotonic() < getattr(plugin, "retry_vector_at", 0)
                add("索引覆盖", "正常" if indexed == total else "待确认",
                    f"已索引 {indexed} / {total} 条" + (" · 等待重试" if paused else ""))
            except Exception:
                add("索引覆盖", "异常", "索引读取失败")
        worker("index", "向量索引任务", enabled and key)
        worker("dream", "自动整理", enabled and cfg.get("dreaming", True))
        worker("import", "历史导入队列", memory)
        try:
            settings = await plugin.voice.settings(sid)
            if not enabled or not settings["enabled"]:
                add("语音回复", "关闭", "未请求语音服务")
            elif not settings["ready"]:
                add("语音回复", "待确认", "请保存默认服务和音色")
            else:
                from .voice_provider import codec_available
                fmt = "ogg" if settings["format"] == "voice" else "mp3"
                if await call(codec_available, fmt):
                    add("语音回复", "正常", "本地编码器可用，服务鉴权请在语音中心测试")
                else:
                    add("语音回复", "异常", "请安装插件依赖或支持所选格式的 FFmpeg")
        except Exception:
            add("语音回复", "异常", "无法读取语音设置")
        try:
            pro = await plugin.proactive_status(sid)
            if pro["reason"] == "invalid_config":
                add("主动消息", "异常", "设置无效，请重新保存")
            elif enabled and pro["settings"]["enabled"] and not pro["bound"]:
                add("主动消息", "待确认", "等待 Telegram 私聊绑定")
            else:
                worker("proactive", "主动消息", enabled and pro["settings"]["enabled"])
        except Exception:
            add("主动消息", "异常", "无法读取调度状态")
        try:
            gallery = await call(plugin.gallery.page, sid, 0, 1, "", "", False, key)
            active = enabled and cfg.get("art_send")
            add("表情图库", ("正常" if gallery["count"] else "待确认") if active else "关闭",
                f"共 {gallery['count']} 张 · 原生贴纸 {gallery['native']} 张 · 已索引 {gallery['indexed']} 张")
            if active:
                visible = plugin.art.tool_state.get(sid)
                hint = {True:"最近一次符合条件的请求已允许表情工具",False:"人格未开放工具或当前模型不支持，请检查配置",
                        None:"等待启用图库后的一次普通私聊"}
                add("表情工具", "正常" if visible else "待确认", hint[visible])
            try:
                client = await plugin.packs.client(sid)
                if not callable(getattr(client, "get_sticker_set", None)) or not callable(getattr(client, "send_sticker", None)):
                    raise ValueError
                add("Telegram 贴纸", "正常", "已绑定当前机器人，原生接口可用，未向 Telegram 发请求")
            except Exception:
                add("Telegram 贴纸", "待确认", "请检查 Telegram 适配器，并向当前角色发送普通私聊以建立绑定")
            if cfg.get("art_vision"):
                pid = cfg.get("art_vision_provider") or state.get("model")
                try:
                    available = pid and plugin.context.get_provider_by_id(pid)
                except Exception:
                    available = False
                add("自动识图", "正常" if available else "待确认",
                    "模型已注册，图片理解能力需实测" if available else "请选择可用的视觉模型")
        except Exception:
            add("表情图库", "异常", "无法读取图库")
        if not enabled or not cfg.get("merge") or not cfg.get("typing", True):
            add("合并与输入提示", "关闭", "消息合并或模拟输入未启用")
        elif sid in self.typing:
            add("合并与输入提示", "正常", "本次启动后已观察到延后调用，客户端显示需实测")
        else:
            add("合并与输入提示", "待确认", "等待一条符合合并条件的 Telegram 私聊")
        errors = sum(c["status"] == "异常" for c in checks)
        self.note(sid, "功能检测", f"检查 {len(checks)} 项 · {errors} 项异常", bool(errors))
        return {"checks": checks, "events": self.recent(sid), "created": time.time()}
