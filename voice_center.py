"""Private TTS configuration, cost limits, temporary audio and synthesis.

The separate local DB is intentionally excluded from the persona backup API.
It contains credentials and reference voices. No dialogue, prompt, provider
response, platform address, or error traceback is persisted in its metadata.
"""
import asyncio
import base64
import binascii
import json
import math
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager

if __package__:
    from . import voice_provider as provider
    from .engine import sensitive
    from .source_normalizer import digest, UNSAFE
else:
    import voice_provider as provider
    from engine import sensitive
    from source_normalizer import digest, UNSAFE


DEFAULTS = dict(
    enabled=False, service="", backup="", mode="preset", voice="冰糖",
    design="", reference="", format="voice", tendency=50, cooldown=90,
    hour_limit=0, max_segments=2, max_chars=120, day_calls=0, day_chars=0,
    recording=True, delay=3, emotion=True, intensity=60, speed=100,
    proactive=False, proactive_start="09:00", proactive_end="21:00",
    proactive_cooldown=3600, cache_hours=24, cache_mb=100,
)
RANGES = dict(
    tendency=(0, 100), cooldown=(0, 86400), hour_limit=(0, 3600),
    max_segments=(1, 5), max_chars=(1, 500), day_calls=(0, 100000),
    day_chars=(0, 10000000), delay=(0, 30), intensity=(0, 100),
    speed=(50, 200), proactive_cooldown=(0, 86400),
    cache_hours=(0, 8760), cache_mb=(0, 2000),
)
ERRORS = {
    "auth": "鉴权失败，请检查小米开放平台 API Key。",
    "rate": "请求过于频繁，请稍后再试。",
    "unavailable": "语音服务暂时不可用。",
    "timeout": "语音服务超时。",
    "config": "请先保存服务、音色和可用密钥。",
    "audio": "服务返回的音频无效。",
    "reference": "请使用有效的 WAV 或 MP3 参考声音，编码后最多 10 MB。",
    "codec": "未找到可用的音频编码器，请检查 FFmpeg。",
    "invalid": "请核对台词、风格和长度，避免敏感信息及控制指令。",
    "quota": "语音每日次数或字符额度已用尽。重试和试听也计入额度。",
    "hour_limit": "达到每小时语音轮数限制。",
    "cooldown": "语音还在冷却中。",
    "disabled": "语音开关已关闭。",
    "changed": "语音设置已变化，请刷新后重试。",
    "cancelled": "合成已取消。",
    "interrupted": "上次任务中断，不会自动重试。",
    "internal": "语音处理失败，请稍后重试。",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS prefs(
    scope TEXT PRIMARY KEY, revision INTEGER NOT NULL, cfg TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS services(
    scope TEXT, id TEXT, name TEXT, api_key TEXT NOT NULL,
    PRIMARY KEY(scope,id), UNIQUE(scope,name));
CREATE TABLE IF NOT EXISTS samples(
    scope TEXT, id TEXT, name TEXT, format TEXT, created REAL, data BLOB NOT NULL,
    PRIMARY KEY(scope,id), UNIQUE(scope,name));
CREATE TABLE IF NOT EXISTS meter(
    scope TEXT, day TEXT, calls INTEGER NOT NULL, chars INTEGER NOT NULL,
    PRIMARY KEY(scope,day));
CREATE TABLE IF NOT EXISTS records(
    scope TEXT, id TEXT, created REAL, kind TEXT, turn TEXT, chars INTEGER,
    status TEXT, model TEXT, attempts INTEGER DEFAULT 1, error TEXT DEFAULT '',
    ms INTEGER DEFAULT 0, duration REAL DEFAULT 0, usage INTEGER, fmt TEXT,
    PRIMARY KEY(scope,id));
CREATE INDEX IF NOT EXISTS recent ON records(scope,created DESC);
CREATE INDEX IF NOT EXISTS by_turn ON records(scope,turn);
CREATE TABLE IF NOT EXISTS cache(
    scope TEXT, id TEXT, created REAL, data BLOB NOT NULL,
    PRIMARY KEY(scope,id), FOREIGN KEY(scope,id) REFERENCES records(scope,id));
CREATE INDEX IF NOT EXISTS expires ON cache(scope,created DESC);
"""
MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg"}


class Invalid(ValueError):
    """A local, constant message safe to display to an administrator."""


class Stopped(Exception):
    """An internal code. Never use a raw provider exception in a response."""


def _string(value, size, *, empty=False):
    if (not isinstance(value, str) or len(value) > size or
            (not empty and not value.strip()) or "\x00" in value):
        raise Invalid("请填写有效内容，并检查长度限制。")
    return value.strip()


def _id(data):
    value = data.get("id")
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{32}", value):
        raise Invalid("找不到记录，请刷新。")
    return value


def _today(now):
    return time.strftime("%Y-%m-%d", time.localtime(now))


def _audio_reply(ident, fmt, data):
    # AstrBot 4.30.5 PluginViewFrame unwraps response.data?.data ?? response.data.
    # A top-level "data" would strip the audio's MIME type and record ID.
    return dict(ok=True, id=ident, mime=MIME[fmt],
                audio_base64=base64.b64encode(data).decode("ascii"))


def _render_style(cfg, style):
    parts = []
    if cfg["emotion"] and cfg["intensity"] and style:
        parts.append(f'{style}。表达强度约 {cfg["intensity"]}%。')
    if cfg["speed"] != 100:
        parts.append(f'语速约为平常的 {cfg["speed"]}%。')
    return "".join(parts)


def _settings(c, sid):
    row = c.execute("SELECT cfg,revision FROM prefs WHERE scope=?", (sid,)).fetchone()
    cfg = {**DEFAULTS, **json.loads(row["cfg"])} if row else DEFAULTS.copy()
    cfg["revision"] = row["revision"] if row else 0
    cfg["ready"] = _ready(cfg)
    return cfg


def _ready(cfg):
    return bool(cfg["service"] and (
        cfg["mode"] == "preset" or cfg["mode"] == "design" and cfg["design"]
        or cfg["mode"] == "clone" and cfg["reference"]))


def _validate(c, sid, cfg, change):
    if not isinstance(change, dict) or set(change) - set(cfg):
        raise Invalid("未知语音配置项。")
    if "revision" in change and (type(change["revision"]) is not int or
                                 change["revision"] != cfg["revision"]):
        raise Invalid(ERRORS["changed"])
    for field, value in change.items():
        if field in ("ready", "revision"):
            continue
        if type(value) is not type(DEFAULTS[field]):
            raise Invalid("设置类型不正确。")
        if field in RANGES:
            lo, hi = RANGES[field]
            if not lo <= value <= hi:
                raise Invalid(f"请输入 {lo} 到 {hi} 之间的整数。")
        elif field in ("proactive_start", "proactive_end"):
            if not re.fullmatch("(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
                raise Invalid("时间格式应为 HH:MM。")
        elif field == "design":
            value = _string(value, 500, empty=True)
            if UNSAFE.search(value) or sensitive(value):
                raise Invalid(ERRORS["invalid"])
        cfg[field] = value
    if cfg["mode"] not in ("preset", "design", "clone") or cfg["voice"] not in provider.PRESETS:
        raise Invalid("请选择可用的语音模式和预设音色。")
    if cfg["format"] not in ("voice", "audio"):
        raise Invalid("请选择语音气泡或音频文件。")
    if cfg["proactive_start"] == cfg["proactive_end"]:
        raise Invalid("主动语音起止时间不能相同。")
    if cfg["service"] and cfg["service"] == cfg["backup"]:
        raise Invalid("默认和备用服务不能相同。")
    for key in ("service", "backup"):
        if cfg[key] and not c.execute("SELECT 1 FROM services WHERE scope=? AND id=?",
                                      (sid, cfg[key])).fetchone():
            raise Invalid("找不到所选服务。")
    if cfg["reference"] and not c.execute("SELECT 1 FROM samples WHERE scope=? AND id=?",
                                          (sid, cfg["reference"])).fetchone():
        raise Invalid("找不到参考声音。")
    cfg["ready"] = _ready(cfg)
    if cfg["enabled"] and not cfg["ready"]:
        raise Invalid(ERRORS["config"])


def _trim(c, sid, cfg, now):
    size = cfg["cache_mb"] * 1024 ** 2
    if not (size and cfg["cache_hours"]):
        c.execute("DELETE FROM cache WHERE scope=?", (sid,))
        return
    c.execute("DELETE FROM cache WHERE scope=? AND created<=?",
              (sid, now - cfg["cache_hours"] * 3600))
    # Newest first. Retain a contiguous history within the capacity.
    c.execute("""DELETE FROM cache WHERE scope=? AND id IN
        (SELECT id FROM (
            SELECT id, SUM(length(data)) OVER (ORDER BY created DESC,rowid DESC) AS total
            FROM cache WHERE scope=?) WHERE total>?)""", (sid, sid, size))


class VoiceCenter:
    def __init__(self, store, *, backend=provider, clock=time.time):
        self.store = store
        self.path = store.path.parent / "voice.sqlite3"
        self.backend = backend
        self.clock = clock
        self.closed = False
        self._worker = None
        self._jobs = {}
        self._requests = {}
        self._revisions = {}
        self._slots = asyncio.Semaphore(2)
        self._writes = set()
        with self._db() as c:
            c.execute("PRAGMA auto_vacuum=FULL")
            c.executescript(SCHEMA)
            c.execute("BEGIN IMMEDIATE")
            # A lost delivery receipt must not result in a second send.
            c.execute("""UPDATE records SET status=CASE status WHEN 'ready' THEN
                'uncertain' ELSE 'cancelled' END,error='interrupted'
                WHERE status IN ('working','ready')""")

    @contextmanager
    def _db(self, write=False):
        if not self.path.exists():
            try:
                self.path.touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                pass
        with closing(sqlite3.connect(self.path, timeout=5)) as c:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA secure_delete=ON")
            with c:
                if write:
                    c.execute("BEGIN IMMEDIATE")
                yield c

    async def _io(self, func, *args):
        # Never abandon a worker thread holding a SQLite transaction on unload.
        task = asyncio.create_task(asyncio.to_thread(func, *args))
        self._writes.add(task)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            await asyncio.gather(task, return_exceptions=True)
            raise
        finally:
            self._writes.discard(task)

    async def start(self):
        if not self.closed and self._worker is None:
            await self.sweep()
            self._worker = asyncio.create_task(self._janitor())

    async def _janitor(self):
        while not self.closed:
            await asyncio.sleep(900)
            try:
                await self.sweep()
            except sqlite3.Error:
                pass  # Access-time expiry checks still apply.

    def _sweep(self):
        now = self.clock()
        with self._db(True) as c:
            for row in c.execute("SELECT scope FROM prefs").fetchall():
                sid = row["scope"]
                _trim(c, sid, _settings(c, sid), now)
            # Retain result metadata for at least 31 days and any retained audio.
            c.execute("""DELETE FROM records WHERE created<? AND NOT EXISTS(
                SELECT 1 FROM cache WHERE cache.scope=records.scope AND cache.id=records.id)
                AND status NOT IN ('ready','working')""", (now - 31 * 86400,))
            c.execute("DELETE FROM meter WHERE day<?", (_today(now - 31 * 86400),))

    async def sweep(self):
        await self._io(self._sweep)

    async def close(self):
        self.closed = True
        pending = list(self._jobs)
        if self._worker:
            pending.append(self._worker)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await asyncio.gather(*list(self._writes), return_exceptions=True)

    def _read(self, sid):
        with self._db() as c:
            return _settings(c, sid)

    async def settings(self, sid):
        return await self._io(self._read, sid)

    def _exists(self, sid):
        if not isinstance(sid, str) or not sid or not self.store.state(sid):
            raise Invalid("找不到所选私聊。")

    @staticmethod
    def _expires_before(cfg, now):
        return now - cfg["cache_hours"] * 3600 if cfg["cache_mb"] and cfg["cache_hours"] else math.inf

    @staticmethod
    def _history(c, sid, cutoff, preview):
        # Split before the limit, including failed previews from pre-upgrade databases.
        return [dict(r, cached=bool(r["cached"]), error_message=ERRORS.get(r["error"], ""))
                for r in c.execute("""SELECT r.id,r.created,r.kind,r.status,r.model,r.chars,
                    r.duration,r.ms,r.usage,r.attempts,r.error,
                    COALESCE(a.created>? AND length(a.data)>0,0) AS cached
                    FROM records r LEFT JOIN cache a ON a.scope=r.scope AND a.id=r.id
                    WHERE r.scope=? AND (r.kind='preview')=?
                    ORDER BY r.created DESC,r.rowid DESC LIMIT 100""", (cutoff, sid, preview))]

    def _public(self, sid):
        self._exists(sid)
        now = self.clock()
        # Cache writes, settings changes and the janitor enforce size/expiry.
        # Avoid a windowed DELETE (and a writer lock) just to open the panel.
        with self._db() as c:
            c.execute("BEGIN")
            cfg = _settings(c, sid)
            cutoff = self._expires_before(cfg, now)
            services = [dict(r, provider="mimo", has_key=True) for r in c.execute(
                "SELECT id,name FROM services WHERE scope=? ORDER BY rowid", (sid,))]
            samples = [dict(r) for r in c.execute("""SELECT id,name,format,created,length(data) AS size
                FROM samples WHERE scope=? ORDER BY created DESC""", (sid,))]
            records = self._history(c, sid, cutoff, False)
            previews = self._history(c, sid, cutoff, True)
            meter = c.execute("SELECT calls,chars FROM meter WHERE scope=? AND day=?",
                              (sid, _today(now))).fetchone()
            size = c.execute("""SELECT COALESCE(sum(length(data)),0) FROM cache
                WHERE scope=? AND created>?""", (sid, cutoff)).fetchone()[0]
            return dict(settings=cfg, services=services, references=samples, records=records,
                        previews=previews,
                        today=dict(meter) if meter else dict(calls=0, chars=0), cache_bytes=size,
                        presets=list(provider.PRESETS))

    async def public(self, sid):
        return await self._io(self._public, sid)

    def _audio(self, sid, ident, source):
        self._exists(sid)
        with self._db() as c:
            c.execute("BEGIN")
            if source == "reference_play":
                row = c.execute("SELECT format,data FROM samples WHERE scope=? AND id=?",
                                (sid, ident)).fetchone()
            else:
                cutoff = self._expires_before(_settings(c, sid), self.clock())
                row = c.execute("""SELECT r.fmt AS format,a.data,r.kind FROM cache a
                    JOIN records r ON r.scope=a.scope AND r.id=a.id
                    WHERE a.scope=? AND a.id=? AND a.created>?""", (sid, ident, cutoff)).fetchone()
                if source == "pin" and row and row["kind"] != "preview":
                    raise Invalid("请先试听并确认要保存的声音。")
            if not row or not row["data"]:
                if source == "reference_play":
                    raise Invalid("未找到参考音频，请刷新样本列表。")
                raise Invalid("未找到音频缓存，可能已过期、被清理或未保留。")
            fmt, audio = row["format"], row["data"]
            if fmt not in MIME:  # Recover cached audio with missing legacy metadata.
                if audio.startswith(b"OggS"):
                    fmt = "ogg"
                elif audio.startswith(b"RIFF") and audio[8:12] == b"WAVE":
                    fmt = "wav"
                elif audio.startswith(b"ID3") or (len(audio) >= 2 and audio[0] == 255 and audio[1] >= 224):
                    fmt = "mp3"
                else:
                    raise Invalid("无法识别音频格式，文件可能已损坏。")
            return fmt, audio

    def _sample(self, sid, action, data):
        if data.get("confirm") is not True:
            raise Invalid("请确认你有权使用该音色，并同意合成时向小米提交样本。")
        if action == "pin":
            _, audio = self._audio(sid, _id(data), action)
        else:
            raw = data.get("data")
            if not isinstance(raw, str) or not 0 < len(raw) <= 10_000_000:
                raise Invalid(ERRORS["reference"])
            try:
                audio = base64.b64decode(raw, validate=True)
            except (ValueError, binascii.Error):
                raise Invalid(ERRORS["reference"]) from None
        return self.backend.validate_reference(audio), audio

    def _service(self, c, sid, cfg, data, ident):
        if data.get("provider", "mimo") != "mimo":
            raise Invalid("此版本仅支持小米 MiMo。")
        name = _string(data.get("name"), 50)
        key = _string(data.get("api_key", ""), 512, empty=True)
        if key and not re.fullmatch("[!-~]+", key):
            raise Invalid("请检查 API Key 是否包含空格或无效字符。")
        if data.get("id"):
            ident = _id(data)
            if not c.execute("""UPDATE services SET name=?,
                api_key=CASE WHEN ?='' THEN api_key ELSE ? END WHERE scope=? AND id=?""",
                (name, key, key, sid, ident)).rowcount:
                raise Invalid("找不到此服务。")
        else:
            if not key:
                raise Invalid("新建服务需要 API Key。")
            count = c.execute("SELECT count(*) FROM services WHERE scope=?", (sid,)).fetchone()[0]
            if count >= 12:
                raise Invalid("最多保存 12 个服务。")
            c.execute("INSERT INTO services VALUES(?,?,?,?)", (sid, ident, name, key))
            if not count:
                cfg["service"] = ident
        return ident

    def _change(self, sid, action, data):
        self._exists(sid)
        sample = self._sample(sid, action, data) if action in ("upload", "pin") else None
        now = self.clock()
        ident = uuid.uuid4().hex
        with self._db(True) as c:
            if action == "clear":
                if "kind" not in data:  # v1.6.0 cleared both categories.
                    c.execute("DELETE FROM cache WHERE scope=?", (sid,))
                elif data["kind"] in ("preview", "daily"):
                    c.execute("""DELETE FROM cache WHERE scope=? AND id IN
                        (SELECT id FROM records WHERE scope=? AND (kind='preview')=?)""",
                        (sid, sid, data["kind"] == "preview"))
                else:
                    raise Invalid("请选择要清理的音频类型。")
                return dict(ok=True)
            if action == "delete":
                c.execute("DELETE FROM cache WHERE scope=? AND id=?", (sid, _id(data)))
                return dict(ok=True)
            cfg = _settings(c, sid)
            if action == "settings":
                _validate(c, sid, cfg, data.get("settings"))
            elif action == "service":
                ident = self._service(c, sid, cfg, data, ident)
            elif action == "service_delete":
                ident = _id(data)
                if cfg["service"] == ident:
                    if cfg["enabled"]:
                        raise Invalid("请先关闭语音或切换默认服务。")
                    cfg["service"] = ""
                if cfg["backup"] == ident:
                    cfg["backup"] = ""
                if not c.execute("DELETE FROM services WHERE scope=? AND id=?", (sid, ident)).rowcount:
                    raise Invalid("找不到此服务。")
            elif sample:
                name = _string(data.get("name"), 50)
                if c.execute("SELECT count(*) FROM samples WHERE scope=?", (sid,)).fetchone()[0] >= 12:
                    raise Invalid("最多保存 12 个参考声音。")
                c.execute("INSERT INTO samples VALUES(?,?,?,?,?,?)",
                          (sid, ident, name, sample[0], now, sample[1]))
            elif action == "reference_delete":
                ident = _id(data)
                if cfg["reference"] == ident:
                    if cfg["enabled"] and cfg["mode"] == "clone":
                        raise Invalid("请先关闭语音或切换参考声音。")
                    cfg["reference"] = ""
                if not c.execute("DELETE FROM samples WHERE scope=? AND id=?", (sid, ident)).rowcount:
                    raise Invalid("找不到参考声音。")
            else:
                raise Invalid("未知操作。")
            prefs = json.dumps({k: cfg[k] for k in DEFAULTS}, ensure_ascii=False)
            c.execute("""INSERT INTO prefs VALUES(?,?,?) ON CONFLICT(scope) DO UPDATE SET
                revision=excluded.revision,cfg=excluded.cfg""", (sid, cfg["revision"] + 1, prefs))
            _trim(c, sid, cfg, now)
            return dict(ok=True, revision=cfg["revision"] + 1, id=ident if action != "settings" else "")

    def _check_config(self, sid, ident):
        self._exists(sid)
        with self._db() as c:
            row = c.execute("SELECT api_key FROM services WHERE scope=? AND id=?", (sid, ident)).fetchone()
            if not row:
                raise Invalid("请先保存要测试的服务。")
            return dict(provider="mimo", api_key=row["api_key"])

    async def _check(self, sid, ident):
        config = await self._io(self._check_config, sid, ident)
        result = await self.backend.check(config)
        if not result.get("ok"):
            raise Invalid(ERRORS["auth"])
        msg = "服务鉴权成功，未发起合成。"
        if not result.get("codec"):
            msg += ERRORS["codec"]
        elif not result.get("models"):
            msg += "未列出语音模型，请检查权限。"
        else:
            msg += "本地编码器可用。模型可用性以试听为准。"
        return dict(ok=True, message=msg)

    async def _run(self, sid, fn, *args):
        if self.closed:
            return dict(ok=False, error="cancelled")
        task = asyncio.create_task(fn(*args))
        self._jobs[task] = sid
        try:
            return await task
        finally:
            self._jobs.pop(task, None)

    def _invalidate(self, sid, revision):
        # Delivery checks the same revision immediately before sending. Cancel
        # network work too, without cancelling the outer chat or dashboard task.
        self._revisions[sid] = max(revision, self._revisions.get(sid, 0))
        for task, (scope, before) in list(self._requests.items()):
            if sid == scope and revision > before:
                task.cancel()

    async def _request(self, sid, revision, *args):
        if self._revisions.get(sid, 0) > revision:
            raise Stopped("changed")
        job = asyncio.create_task(self.backend.synthesize(*args))
        self._requests[job] = (sid, revision)
        try:
            return await job
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise Stopped("changed") from None
        finally:
            self._requests.pop(job, None)

    async def action(self, sid, data):
        if self.closed or not isinstance(data, dict):
            return {"error": "语音中心已关闭或请求无效。"}
        action = data.get("action")
        try:
            if action == "check":
                return await self._run(sid, self._check, sid, _id(data))
            if action == "preview":
                if data.get("confirm") is not True:
                    raise Invalid("试听将向选定服务发送台词并可能产生费用，请确认。")
                revision = data.get("revision")
                if revision is not None and type(revision) is not int:
                    raise Invalid(ERRORS["changed"])
                if "draft" in data and not isinstance(data["draft"], dict):
                    raise Invalid("音色草稿无效。")
                result = await self.synthesize(sid, data.get("text"), data.get("style", ""), "preview",
                                               revision=revision, draft=data.get("draft"))
                if not result["ok"]:
                    return {"error": result.get("message") or ERRORS.get(result["error"], ERRORS["internal"])}
                return dict(_audio_reply(result["id"], result["format"], result["data"]),
                            cached=result["cached"])
            if action in ("play", "reference_play"):
                ident = _id(data)
                fmt, audio = await self._io(self._audio, sid, ident, action)
                return _audio_reply(ident, fmt, audio)
            result = await self._io(self._change, sid, action, data)
            if "revision" in result:
                self._invalidate(sid, result["revision"])
            return result
        except Invalid as exc:
            return {"error": str(exc)}
        except provider.VoiceError as exc:
            return {"error": ERRORS.get(exc.code, ERRORS["internal"])}
        except sqlite3.IntegrityError:
            return {"error": "名称已被使用，请换一个名称。"}
        except Exception:
            return {"error": ERRORS["internal"]}

    @staticmethod
    def _allow(c, sid, cfg, turn, kind, now):
        if not cfg["ready"]:
            raise Stopped("config")
        if kind == "preview":
            return
        if not cfg["enabled"] or kind == "proactive" and not cfg["proactive"]:
            raise Stopped("disabled")
        # All segments of a single planned reply count as one speaking turn.
        if c.execute("SELECT count(*) FROM records WHERE scope=? AND turn=?",
                     (sid, turn)).fetchone()[0] >= cfg["max_segments"]:
            raise Stopped("hour_limit")
        previous = c.execute("""SELECT MAX(created) AS last,
            MAX(CASE WHEN kind='proactive' THEN created END) AS proactive_last,
            COUNT(DISTINCT CASE WHEN created>? THEN turn END) AS turns
            FROM records WHERE scope=? AND kind<>'preview' AND turn<>?
            AND created>? AND status IN ('working','ready','sent','uncertain')""",
            (now - 3600, sid, turn, now - 86400)).fetchone()
        if cfg["hour_limit"] and previous["turns"] >= cfg["hour_limit"]:
            raise Stopped("hour_limit")
        if (previous["last"] is not None and previous["last"] + cfg["cooldown"] > now or
                kind == "proactive" and previous["proactive_last"] is not None and
                previous["proactive_last"] + cfg["proactive_cooldown"] > now):
            raise Stopped("cooldown")

    def _claim(self, sid, ident, turn, kind, chars, revision, retry, draft):
        self._exists(sid)
        now = self.clock()
        with self._db(True) as c:
            cfg = _settings(c, sid)
            if self.closed or revision is not None and cfg["revision"] != revision:
                raise Stopped("changed")
            if draft is not None:
                # Apply only to this private settings snapshot, never to prefs. This
                # check runs again before a retry, inside the same quota transaction.
                if kind != "preview" or type(revision) is not int:
                    raise Invalid(ERRORS["changed"])
                if not isinstance(draft, dict) or set(draft) - {"mode", "voice", "design", "reference"}:
                    raise Invalid("试听草稿只能修改音色。")
                _validate(c, sid, cfg, draft)
                if not cfg["ready"]:
                    raise Invalid("请先配置默认服务，并填写声音描述或选择参考样本。")
            if chars > cfg["max_chars"]:
                raise Stopped("invalid")
            if not retry:
                self._allow(c, sid, cfg, turn, kind, now)
            day = _today(now)
            c.execute("INSERT OR IGNORE INTO meter VALUES(?,?,0,0)", (sid, day))
            if not c.execute("""UPDATE meter SET calls=calls+1,chars=chars+?
                WHERE scope=? AND day=? AND (?=0 OR calls+1<=?) AND (?=0 OR chars+?<=?)""",
                (chars, sid, day, cfg["day_calls"], cfg["day_calls"],
                 cfg["day_chars"], chars, cfg["day_chars"])).rowcount:
                raise Stopped("quota")
            service = c.execute("SELECT api_key FROM services WHERE scope=? AND id=?",
                                (sid, cfg["service"])).fetchone()
            if not service:
                raise Stopped("config")
            reference = None
            if cfg["mode"] == "clone":
                row = c.execute("SELECT data FROM samples WHERE scope=? AND id=?",
                                (sid, cfg["reference"])).fetchone()
                if not row:
                    raise Stopped("reference")
                reference = row[0]
            if retry:
                if not c.execute("""UPDATE records SET attempts=2 WHERE scope=? AND id=?
                    AND status='working' AND attempts=1""", (sid, ident)).rowcount:
                    raise Stopped("changed")
            else:
                c.execute("""INSERT INTO records(scope,id,created,turn,kind,chars,status,model)
                    VALUES(?,?,?,?,?,?,'working',?)""",
                    (sid, ident, now, turn, kind, chars, provider.MODELS[cfg["mode"]]))
            config = dict(provider="mimo", api_key=service[0], mode=cfg["mode"],
                          voice=cfg["voice"], design=cfg["design"] if cfg["mode"] == "design" else "")
            return cfg, config, reference

    def _settle(self, sid, ident, kind, revision, elapsed, error, usage, audio):
        with self._db(True) as c:
            cfg = _settings(c, sid)
            if not error and (self.closed or revision != cfg["revision"]):
                error = "changed"
            if error:
                audio = {}
                status = "cancelled" if error in ("cancelled", "changed") else "failed"
            else:
                status = "preview" if kind == "preview" else "ready"
            changed = c.execute("""UPDATE records SET status=?,error=?,ms=?,duration=?,usage=?,fmt=?
                WHERE scope=? AND id=? AND status='working'""",
                (status, error, elapsed, audio.get("duration", 0), usage, audio.get("fmt"),
                 sid, ident)).rowcount
            if not changed:
                return dict(ok=False, error=error or "changed")
            if error:
                return dict(ok=False, id=ident, error=error)
            now = self.clock()
            data = audio["data"]
            cached = bool(cfg["cache_hours"] and len(data) <= cfg["cache_mb"] * 1024 ** 2)
            if cached:
                c.execute("INSERT INTO cache VALUES(?,?,?,?)", (sid, ident, now, data))
                _trim(c, sid, cfg, now)
            return dict(ok=True, id=ident, data=data, mime=MIME[audio["fmt"]], cached=cached,
                        duration=audio["duration"], format=audio["fmt"])

    def _mark(self, sid, ident, status):
        if status not in ("sent", "uncertain", "cancelled", "failed", "fallback"):
            return False
        with self._db(True) as c:
            changed = c.execute("""UPDATE records SET status=? WHERE scope=? AND id=?
                AND kind<>'preview' AND (status='ready' OR (status='failed' AND ?='fallback'))""",
                (status, sid, ident, status)).rowcount
            if changed and status in ("failed", "cancelled", "fallback"):
                c.execute("DELETE FROM cache WHERE scope=? AND id=?", (sid, ident))
            return bool(changed)

    async def mark(self, sid, ident, status):
        return await self._io(self._mark, sid, ident, status)

    def _abort(self, sid, ident):
        with self._db(True) as c:
            # Cancellation may race with result caching in a worker thread.
            if c.execute("""UPDATE records SET status='cancelled',error='cancelled'
                WHERE scope=? AND id=? AND status IN ('working','ready','preview')""",
                (sid, ident)).rowcount:
                c.execute("DELETE FROM cache WHERE scope=? AND id=?", (sid, ident))

    async def _synthesize(self, sid, text, style, kind, turn, revision, draft):
        ident = uuid.uuid4().hex
        try:
            return await self._render(ident, sid, text, style, kind, turn, revision, draft)
        except asyncio.CancelledError:
            await self._io(self._abort, sid, ident)
            raise

    async def _render(self, ident, sid, text, style, kind, turn, revision, draft):
        started = time.monotonic()
        error = ""
        usage = None
        audio = {}
        try:
            text = _string(text, 500)
            style = _string(style, 200, empty=True)
            if kind not in ("reply", "proactive", "preview") or any(
                    sensitive(s) or UNSAFE.search(s) for s in (text, style)):
                return dict(ok=False, error="invalid")
            turn_hash = digest(kind, turn if turn else ident)
            async with self._slots:
                for retry in (False, True):
                    cfg, config, reference = await self._io(
                        self._claim, sid, ident, turn_hash, kind, len(text), revision, retry, draft)
                    revision = cfg["revision"]
                    fmt = "mp3" if kind == "preview" or cfg["format"] == "audio" else "ogg"
                    if self.closed:
                        raise Stopped("cancelled")
                    try:
                        audio = await self._request(
                            sid, revision, config, text, _render_style(cfg, style), reference, fmt)
                        if (audio.get("fmt") != fmt or not isinstance(audio.get("data"), bytes)
                                or not audio["data"] or not math.isfinite(audio["duration"])
                                or not 0 < audio["duration"] <= 180):
                            raise Stopped("audio")
                        usage = audio.get("usage")
                        break
                    except provider.VoiceError as exc:
                        usage = exc.usage
                        if retry or not exc.retryable:
                            raise Stopped(exc.code if exc.code in ERRORS else "internal") from None
                        await asyncio.sleep(1 if exc.code == "rate" else .25)
        except Invalid as exc:
            return dict(ok=False, error="invalid", message=str(exc))
        except Stopped as exc:
            error = exc.args[0]
        except Exception:
            error = "internal"
        return await self._io(self._settle, sid, ident, kind, revision,
                              round((time.monotonic() - started) * 1000), error, usage, audio)

    async def synthesize(self, sid, text, style="", kind="reply", *, turn="", revision=None, draft=None):
        """Reserve each provider attempt. The caller owns delivery and must mark its result."""
        try:
            return await self._run(sid, self._synthesize, sid, text, style, kind, turn, revision, draft)
        except Exception:
            return dict(ok=False, error="internal")
