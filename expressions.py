"""Scope-local expression storage and ranking. Native file IDs stay on the server."""
import asyncio
import base64
import hashlib
import io
import json
import math
import re
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

if __package__:
    from .engine import anchors, cosine, finite_vector, norm, sensitive, urgent
else:
    from engine import anchors, cosine, finite_vector, norm, sensitive, urgent


LIMIT = 500
LOCAL_LIMIT = 80
SCOPE_COOLDOWN = 90
ITEM_COOLDOWN = 900
MIN_SCORE = .65
MAX_COOLDOWN_SECONDS = 86400

@dataclass(frozen=True)
class Cooldown:
    scope: int = SCOPE_COOLDOWN
    item: int = ITEM_COOLDOWN

    @classmethod
    def from_settings(cls, cfg):
        def value(key, default, limit):
            v=cfg.get(key,default)
            return v if type(v) is int and 1<=v<=limit else default
        scope=value("art_scope_cooldown_seconds",SCOPE_COOLDOWN,MAX_COOLDOWN_SECONDS)
        item=value("art_item_cooldown_minutes",ITEM_COOLDOWN//60,MAX_COOLDOWN_SECONDS//60)*60
        return cls(scope if cfg.get("art_scope_cooldown_enabled",True) is not False else 0,
                   item if cfg.get("art_item_cooldown_enabled",True) is not False else 0)

DEFAULT_COOLDOWN = Cooldown()

# These fallback labels describe the associated Telegram emoji, never the unseen art.
_EMOJI = {
    symbol: words
    for symbols, words in (
        ("😀😃😄😁😆😊☺🙂", "开心 高兴 快乐 微笑"),
        ("😂🤣😹", "开心 大笑 哈哈 笑哭 好笑"),
        ("😅", "尴尬 苦笑 流汗"),
        ("😉😜😝😛🤪", "调皮 眨眼 吐舌 玩笑"),
        ("🥰😍😻", "喜欢 心动 开心 可爱"),
        ("😚😘😙😗😽💋", "亲亲 飞吻 喜欢"),
        ("😳🫣🤭", "害羞 脸红 偷笑"),
        ("🥹🥺", "委屈 感动 撒娇 拜托"),
        ("😢😭😿", "悲伤 难过 伤心 哭泣 委屈"),
        ("😞😔🙁☹😓", "失望 悲伤 沮丧 难过"),
        ("😡😠🤬😤👿😾", "生气 愤怒 气愤 不满"),
        ("😒🙄😑😐😶🫠", "无语 无奈 嫌弃 沉默"),
        ("😏😼", "得意 坏笑 调侃"),
        ("🤔🧐😕❓❔", "疑惑 思考 不解 提问"),
        ("😲😯😮😧🤯❗‼", "惊讶 震惊 意外"),
        ("😨😰😱🙀", "害怕 紧张 担心 惊吓"),
        ("😴🥱💤", "晚安 困倦 睡觉 疲惫"),
        ("😌😇", "安心 放松 满足"),
        ("🤩🥳🎉🎊", "兴奋 期待 庆祝 欢呼 恭喜"),
        ("👀✨⭐🌟", "期待 好奇 闪亮"),
        ("😎🕶", "酷 自信 得意"),
        ("🤗🫂", "拥抱 抱抱 安慰 安心"),
        ("👍👌🆗✅🙆", "赞同 好的 可以 收到 点赞"),
        ("👎🙅❌", "拒绝 不同意 反对"),
        ("🙌👏💯", "鼓掌 赞美 太棒了 厉害"),
        ("🙏🙇", "感谢 谢谢 拜托 道歉"),
        ("👋🙋", "你好 打招呼 再见 挥手"),
        ("💪✊🔥", "加油 鼓励 支持 热情"),
        ("❤💗💖💓💕💞💝💘🩷🧡💛💚💙🩵💜🤍🖤🤎🫶", "爱心 喜欢 比心 亲密"),
        ("💔", "心碎 悲伤 难过"),
        ("😋🤤🍰🍔", "美食 好吃 馋了"),
        ("☕🍵", "喝茶 休息 放松"),
        ("🌙", "月亮 晚安"),
        ("☀🌞", "早安 阳光 元气"),
        ("🤫", "安静 保密 嘘"),
        ("🤝", "握手 同意 达成共识"),
        ("🐱🐈", "猫咪 可爱"), ("🐶🐕", "小狗 可爱"),
        ("🐟🐠", "小鱼"), ("🐳🐋", "鲸鱼"), ("🐉🐲", "龙"),
    )
    for symbol in symbols
}
_MODIFIERS = re.compile("[\ufe0e\ufe0f\U0001f3fb-\U0001f3ff]")


def auto_tag(emoji):
    raw = (emoji or "").strip()[:32]
    if not raw:
        return "贴纸"
    if "😮‍💨" in raw:
        return raw + " 叹气 疲惫 无奈"
    words = (word for char in raw for word in _EMOJI.get(char, "").split())
    return " ".join([raw, *dict.fromkeys(words)])[:100]


def thumbnail(blob):
    if len(blob) > 3 * 1024 * 1024:
        raise ValueError("image too large")
    with Image.open(io.BytesIO(blob), formats=("JPEG", "PNG", "GIF", "WEBP")) as im:
        if im.width * im.height > 8_000_000:
            raise ValueError("image too large")
        im.thumbnail((256, 256))
        buf = io.BytesIO()
        im.convert("RGBA").save(buf, "PNG")
        return base64.b64encode(buf.getvalue()).decode()


def _native_id(unique):
    return hashlib.sha256(unique.encode()).hexdigest()


def _indexable(tag):
    return bool(tag.strip()) and not sensitive(tag) and not urgent(tag)


def _text(value):
    return _MODIFIERS.sub("", norm(unicodedata.normalize("NFKC", value)))


def _symbols(value):
    return {c for c in value if c in _EMOJI or unicodedata.category(c) == "So"}


# Match only whole, short labels. Long sentences dilute character bigrams.
# Keep aliases directional: an action (e.g. eating) need not mean satisfaction.
_HINTS = {
    "惬意": ("满足", "放松", "悠闲"),
    "吃饱了": ("满足", "饱了"),
    "心情不错": ("开心", "高兴"),
    "心情很好": ("开心", "高兴"),
    "温和": ("温柔", "微笑"),
    "困惑": ("疑惑", "不解"),
    "疑惑": ("困惑", "不解"),
    "想不通": ("疑惑", "思考"),
    "发懵": ("懵圈", "疑惑"),
    "笑死了": ("大笑", "笑哭"),
    "好耶": ("开心", "欢呼"),
    "不好意思": ("害羞", "脸红"),
    "累了": ("疲惫", "疲劳"),
    "困了": ("困倦", "打哈欠"),
    "晚安": ("睡觉", "睡眠"),
    "气死了": ("生气", "愤怒"),
    "好棒": ("鼓掌", "点赞"),
    "替你开心": ("恭喜", "庆祝"), "恭喜": ("庆祝", "欢呼"),
    "安慰": ("拥抱", "抱抱"), "打打气": ("鼓励", "加油"),
}
_GENERIC = frozenset("聊天 回复 群聊 表情 贴纸 日常 斗图 表情包 心情 感觉 有点 一点 一个 用户 发送 角色".split())
_NEGATED = re.compile(r"(?:不是|不要|不想|别|没有|没|并不|不太|不再|不)[很太再够怎么是想要]*$")


def _positive(query, term):
    return any(not _NEGATED.search(query[:m.start()]) for m in re.finditer(re.escape(term),query))


def _hints(query):
    return {word for phrase, words in _HINTS.items() if _positive(query, phrase)
            for word in words if word not in query}


def _label_score(query, tag, hints):
    tokens = {t for t in re.findall(r"[一-鿿]{2,}", tag)
              if len(t) <= 8 and t not in _GENERIC}
    if any(_positive(query, t) for t in tokens):
        return .94 if hints & tokens else .90
    if hints & tokens:
        return .78 + min(.06, .03 * (len(hints & tokens) - 1))
    return 0.


def _similarity(v, stored):
    try:
        other = json.loads(stored)
        if finite_vector(other):
            score = cosine(v, other)
            if math.isfinite(score):
                return min(1.0, score)
    except (TypeError, ValueError, OverflowError, RecursionError):
        pass
    return 0.0


# Only these columns may leave the storage boundary for UI or retrieval previews.
_PUBLIC = """id,tag,preview,uses,last,favorite,pack,emoji,kind,source,
             (model=? AND vector IS NOT NULL) AS indexed"""


def _public(row):
    record = dict(row)
    record["indexed"] = bool(record["indexed"])
    return record


class Gallery:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("Unsupported newer expression gallery")
            if version == 1:
                return
            # v1.3.0 has an unversioned art table. Take a consistent, checked
            # snapshot before changing columns. Never replace an older snapshot.
            if c.execute("PRAGMA table_info(art)").fetchone():
                snapshot = self.path.with_name(f"expressions-pre-v140-{time.time_ns()}.sqlite3")
                self.backup(snapshot)
                with closing(sqlite3.connect(snapshot)) as copy:
                    if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                        raise RuntimeError("Invalid expression gallery backup")
            c.execute("BEGIN IMMEDIATE")
            c.execute("""CREATE TABLE IF NOT EXISTS art(
                scope TEXT,id TEXT,tag TEXT,preview TEXT,photo BLOB,sticker TEXT,
                uses INTEGER DEFAULT 0,last REAL DEFAULT 0,favorite INTEGER DEFAULT 0,
                model TEXT,vector TEXT,PRIMARY KEY(scope,id))""")
            c.execute("ALTER TABLE art ADD COLUMN pack TEXT NOT NULL DEFAULT ''")
            c.execute("ALTER TABLE art ADD COLUMN emoji TEXT NOT NULL DEFAULT ''")
            c.execute("ALTER TABLE art ADD COLUMN kind TEXT NOT NULL DEFAULT 'local'")
            c.execute("ALTER TABLE art ADD COLUMN source TEXT NOT NULL DEFAULT 'legacy'")
            c.execute("UPDATE art SET kind='static' WHERE sticker<>''")
            c.execute("PRAGMA user_version=1")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path)) as c:
            c.row_factory = sqlite3.Row
            with c:
                yield c

    def backup(self, dest):
        with self.db() as c, closing(sqlite3.connect(dest)) as target:
            c.backup(target)

    def add(self, s, tag, blob, sticker="", unique="", *, pack="", emoji="", kind="static"):
        if not s or bool(sticker) != bool(unique):
            raise ValueError("scope and matching native identifiers required")
        if sticker:
            if kind not in {"static", "animated", "video"}:
                raise ValueError("unsupported sticker kind")
            ident = _native_id(unique)
            emoji = (emoji or "").strip()[:32]
            pack = (pack or "").strip()[:64]
            if not tag.strip() or tag.strip() == emoji:
                tag = auto_tag(emoji)
            preview = thumbnail(blob) if blob else ""
            photo = None
        else:
            ident = hashlib.sha256(blob).hexdigest()
            kind, pack, emoji = "local", "", ""
            preview = thumbnail(blob)
            photo = blob
        with self.db() as c:
            # Capacity and deduplication must also hold under concurrent pack imports.
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT 1 FROM art WHERE scope=? AND id=?", (s, ident)).fetchone():
                return None
            count, local = c.execute(
                "SELECT COUNT(*),COUNT(CASE WHEN kind='local' THEN 1 END) FROM art WHERE scope=?", (s,)
            ).fetchone()
            if count >= LIMIT or (not sticker and local >= LOCAL_LIMIT):
                raise ValueError("gallery capacity reached")
            c.execute("""INSERT INTO art(scope,id,tag,preview,photo,sticker,pack,emoji,kind,source)
                         VALUES(?,?,?,?,?,?,?,?,?,'auto')""",
                      (s, ident, tag.strip()[:100], preview, photo, sticker, pack, emoji, kind))
        return ident, preview

    def known(self, s, unique_ids):
        # Only compare caller-supplied unique IDs. Never return Telegram file IDs.
        with self.db() as c:
            ids = {r[0] for r in c.execute("SELECT id FROM art WHERE scope=? AND kind<>'local'", (s,))}
        return {uid for uid in unique_ids if uid and _native_id(uid) in ids}

    def count(self, s):
        with self.db() as c:
            return c.execute("SELECT COUNT(*) FROM art WHERE scope=?", (s,)).fetchone()[0]

    def exists(self, s):
        with self.db() as c:
            return bool(c.execute("SELECT 1 FROM art WHERE scope=? LIMIT 1", (s,)).fetchone())

    def info(self, s, mid, key=""):
        with self.db() as c:
            row = c.execute(f"SELECT {_PUBLIC} FROM art WHERE scope=? AND id=?", (key, s, mid)).fetchone()
        return _public(row) if row else None

    def list(self, s):
        return self.page(s, 0, LIMIT)["art"]

    def page(self, s, offset=0, limit=24, query="", pack="", favorites=False, key=""):
        filters, args = ["scope=?"], [s]
        if query.strip():
            filters.append("instr(lower(tag || ' ' || emoji || ' ' || pack),lower(?))>0")
            args.append(query.strip()[:100])
        if pack:
            filters.append("pack=? COLLATE NOCASE")
            args.append(pack)
        if favorites:
            filters.append("favorite=1")
        where = " AND ".join(filters)
        with self.db() as c:
            c.execute("BEGIN")
            count, native, indexed = c.execute(
                """SELECT COUNT(*), COUNT(CASE WHEN kind<>'local' THEN 1 END),
                          COUNT(CASE WHEN model=? AND vector IS NOT NULL THEN 1 END)
                   FROM art WHERE scope=?""", (key, s)
            ).fetchone()
            packs = [r[0] for r in c.execute(
                "SELECT DISTINCT pack FROM art WHERE scope=? AND pack<>'' ORDER BY pack COLLATE NOCASE", (s,)
            )]
            total = c.execute(f"SELECT COUNT(*) FROM art WHERE {where}", args).fetchone()[0]
            art = [_public(r) for r in c.execute(
                f"SELECT {_PUBLIC} FROM art WHERE {where} ORDER BY favorite DESC,rowid DESC LIMIT ? OFFSET ?",
                (key, *args, max(1, min(LIMIT, limit)), max(0, offset))
            )]
        return dict(art=art, total=total, count=count, native=native, indexed=indexed, packs=packs)

    def change(self, s, mid, action, tag=""):
        with self.db() as c:
            if action == "delete":
                return c.execute("DELETE FROM art WHERE scope=? AND id=?", (s, mid)).rowcount
            if action == "favorite":
                return c.execute("UPDATE art SET favorite=1-favorite WHERE scope=? AND id=?", (s, mid)).rowcount
            if action == "label" and tag.strip():
                return c.execute("""UPDATE art SET tag=?,source='manual',vector=NULL,model=NULL
                                    WHERE scope=? AND id=?""", (tag.strip()[:100], s, mid)).rowcount
            if action == "used":
                return c.execute("UPDATE art SET uses=uses+1,last=? WHERE scope=? AND id=?",
                                 (time.time(), s, mid)).rowcount
            raise ValueError("invalid action or label")

    def matches(self, s, mid, tag):
        with self.db() as c:
            return bool(c.execute("SELECT 1 FROM art WHERE scope=? AND id=? AND tag=?", (s, mid, tag)).fetchone())

    def relabel(self, s, mid, tag, label):
        if not _indexable(label):
            return 0
        with self.db() as c:
            return c.execute("""UPDATE art SET tag=?,source='vision',model=NULL,vector=NULL
                                WHERE scope=? AND id=? AND tag=? AND source<>'manual'""",
                             (label.strip()[:100], s, mid, tag)).rowcount

    def pending(self, s, key, limit):
        if not key or limit <= 0:
            return []
        batch = []
        with self.db() as c:
            for mid, tag in c.execute("""SELECT id,tag FROM art WHERE scope=?
                                         AND (model IS NOT ? OR vector IS NULL) ORDER BY rowid""", (s, key)):
                if _indexable(tag):
                    batch.append((mid, tag))
                    if len(batch) >= limit:
                        break
        return batch

    def embed(self, s, mid, tag, key, v):
        if not key or not _indexable(tag) or not finite_vector(v) or not any(v):
            return 0
        with self.db() as c:
            return c.execute("UPDATE art SET model=?,vector=? WHERE scope=? AND id=? AND tag=?",
                             (key, json.dumps(v), s, mid, tag)).rowcount

    def ready(self, s, mid, allow_uncatalogued=False, policy=DEFAULT_COOLDOWN):
        now = time.time()
        with self.db() as c:
            if policy.scope and c.execute("SELECT 1 FROM art WHERE scope=? AND last>0 AND last>? LIMIT 1",
                         (s, now-policy.scope)).fetchone():
                return False
            row = c.execute("SELECT last FROM art WHERE scope=? AND id=?", (s,mid)).fetchone()
            return (not policy.item or not row[0] or row[0] <= now-policy.item) if row else allow_uncatalogued

    def _rank(self, c, s, q, key, v, mood):
        query = _text(q)
        if (not query or not _indexable(query) or query in _GENERIC
                or (len(query)==1 and not _symbols(query) and query not in {"哭","笑","困","累","抱"})):
            return []
        hints = _hints(query)
        terms = anchors(query)
        emoji = _symbols(query)
        model = key if key and finite_vector(v) and any(v) else None
        scores = []
        for r in c.execute("""SELECT id,tag,emoji,last,favorite,source,CASE WHEN model=? THEN vector END AS vector
                              FROM art WHERE scope=?""", (model, s)):
            if not _indexable(r["tag"]):
                continue
            label = _text(r["tag"] + " " + r["emoji"])
            # A shared substring such as 开心 in 不开心 is not a positive match.
            if (query in label and not _positive(label, query)) or any(
                   word in query and not _positive(query, word)
                   for word in re.findall(r"[一-鿿]{2,}", r["tag"])):
                continue
            if _positive(label, query) or (emoji and not terms and emoji & _symbols(label)):
                score = 1.0
            else:
                score = max(_label_score(query, r["tag"], hints),
                            len(terms & anchors(label)) / max(1, len(terms)))
                if r["vector"]:
                    score = max(score, _similarity(v, r["vector"]))
            if score >= MIN_SCORE:
                # Mood and favorite never promote an irrelevant result over the gate.
                affinity = bool(mood and mood in label)
                scores.append((score, affinity, r["favorite"], {"manual":2,"vision":1}.get(r["source"],0), -r["last"], r["id"]))
        return sorted(scores, reverse=True)

    def selection(self, s, q, key, v, mood="", policy=DEFAULT_COOLDOWN, blocked=()):
        now=time.time()
        with self.db() as c:
            c.execute("BEGIN")
            if policy.scope and c.execute("SELECT 1 FROM art WHERE scope=? AND last>0 AND last>? LIMIT 1",
                         (s, now-policy.scope)).fetchone():
                return None, "scope_cooldown"
            ranked = self._rank(c, s, q, key, v, mood)
            for _, _, _, _, negative_last, mid in ranked:
                if mid not in blocked and (not policy.item or not negative_last or -negative_last <= now-policy.item):
                    return mid, "matched"
            return None, "item_cooldown" if ranked else "no_match"

    def pick(self, s, q, key, v, mood="", policy=DEFAULT_COOLDOWN, blocked=()):
        return self.selection(s, q, key, v, mood,policy,blocked)[0]

    def search(self, s, q, key, v, mood="", limit=6):
        with self.db() as c:
            c.execute("BEGIN")
            ranked = self._rank(c, s, q, key, v, mood)
            result = []
            for score, _, _, _, _, mid in ranked[:max(0, min(24, limit))]:
                row = c.execute(f"SELECT {_PUBLIC} FROM art WHERE scope=? AND id=?", (key, s, mid)).fetchone()
                result.append(dict(_public(row), score=round(score, 4)))
        return result

    def _media(self, s, mid):
        with self.db() as c:
            return c.execute("SELECT sticker,photo FROM art WHERE scope=? AND id=?", (s, mid)).fetchone()

    async def send(self, s, mid, msg):
        row = await asyncio.to_thread(self._media, s, mid)
        if not row:
            return False
        if row["sticker"]:
            await msg.reply_sticker(sticker=row["sticker"], do_quote=False)
        elif row["photo"].startswith(b"GIF"):
            await msg.reply_animation(animation=row["photo"], do_quote=False)
        else:
            await msg.reply_photo(photo=row["photo"], do_quote=False)
        await asyncio.to_thread(self.change, s, mid, "used")
        return True
