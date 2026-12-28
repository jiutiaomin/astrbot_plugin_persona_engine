"""Scoped proactive schedule and conservative dispatch. No platform sends in storage."""
import datetime as dt
import json,math,random,re,time,uuid
from zoneinfo import ZoneInfo
from . import lifecycle,continuity
from .source_normalizer import UNSAFE
from .engine import scope_id,urgent,sensitive

DEFAULT={"enabled":False,"natural_close":False,"idle_minutes":60,"cooldown_minutes":180,
         "check_minutes":15,"max_unanswered":2,"timezone_mode":"manual","timezone":"Asia/Shanghai",
         "dnd_enabled":True,"dnd_start":"23:00","dnd_end":"08:00",
         "base_probability":.10,"segments":[{"start":"12:00","end":"14:00","probability":.50}]}

def minute(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",value):
        raise ValueError("invalid HH:MM")
    h,m=map(int,value.split(":"));return h*60+m

def inside(now,start,end):
    a,b=minute(start),minute(end)
    return a!=b and (a<=now<b if a<b else (now>=a or now<b))

def options(raw):
    if not isinstance(raw,dict) or set(raw)-set(DEFAULT):raise ValueError("invalid options")
    cfg={**DEFAULT,**raw}
    for k in ("enabled","natural_close","dnd_enabled"):
        if type(cfg[k]) is not bool:raise ValueError(k)
    for k,lo,hi in (("idle_minutes",1,10080),("cooldown_minutes",1,10080),("check_minutes",1,1440),("max_unanswered",1,10)):
        if type(cfg[k]) is not int or not lo<=cfg[k]<=hi:raise ValueError(k)
    for k in ("dnd_start","dnd_end"):minute(cfg[k])
    if cfg["dnd_enabled"] and cfg["dnd_start"]==cfg["dnd_end"]:raise ValueError("DND start/end must differ")
    if cfg["timezone_mode"] not in ("manual","automatic"):raise ValueError("timezone mode")
    if cfg["timezone_mode"]=="automatic" and "timezone" not in raw:raise ValueError("detected timezone required")
    if not isinstance(cfg["timezone"],str) or len(cfg["timezone"])>100:raise ValueError("timezone")
    ZoneInfo(cfg["timezone"])
    def prob(v):
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1:raise ValueError("probability")
    prob(cfg["base_probability"])
    if not isinstance(cfg["segments"],list) or len(cfg["segments"])>8:raise ValueError("segments")
    seen=[]
    for s in cfg["segments"]:
        if not isinstance(s,dict) or set(s)!={"start","end","probability"}:raise ValueError("segment")
        a,b=minute(s["start"]),minute(s["end"])
        if a==b:raise ValueError("empty segment")
        prob(s["probability"])
        for lo,hi in ([(a,b)] if a<b else [(a,1440),(0,b)]):
            if any(lo<y and x<hi for x,y in seen):raise ValueError("overlapping segments")
            if lo<hi:seen.append((lo,hi))
    return cfg

def local_minute(ts,cfg):
    local=dt.datetime.fromtimestamp(ts,ZoneInfo(cfg["timezone"]))
    return local.hour*60+local.minute

def dnd(ts,cfg):
    return cfg["dnd_enabled"] and inside(local_minute(ts,cfg),cfg["dnd_start"],cfg["dnd_end"])

def probability(ts,cfg):
    now=local_minute(ts,cfg)
    return next((s["probability"] for s in cfg["segments"] if inside(now,s["start"],s["end"])),cfg["base_probability"])

# Deliberately conservative: no sensitive, urgent, health/financial/address or
# distress memory used to initiate contact. A user can block any additional item.
PRIVATE_RE=re.compile(r"\b(?:diagnos|therapy|medicat|financial|bank|address|trauma|suicid|abuse|password|lonely|guilt|debt|hospital)\w*\b|\u6291\u90c1|\u75c5\u75c7|\u533b\u9662|\u836f\u7269|\u8f6c\u8d26|\u94f6\u884c|\u5bc6\u7801|\u8eab\u4efd\u8bc1|\u5730\u5740|\u81ea\u6740|\u81ea\u6b8b|\u5bb6\u66b4|\u6027\u4fb5|\u503a\u52a1|\u9690\u79c1|\u521b\u4f24|\u5b64\u72ec",re.I)
PRESSURE_RE=re.compile(r"\b(?:why (?:are|haven.t) you|owe me|must reply|don.t leave|need you|reply now)\b|\u4e3a\u4ec0\u4e48\u4e0d\u56de|\u5fc5\u987b\u56de|\u4f60\u6b20\u6211|\u522b\u79bb\u5f00\u6211|\u79bb\u4e0d\u5f00\u4f60|\u4e0d\u56de\u6211\u5c31|\u5feb\u56de\u6211",re.I)

def safe_topic(text):
    return isinstance(text,str) and bool(text.strip()) and not urgent(text) and not sensitive(text) and not PRIVATE_RE.search(text) and not PRESSURE_RE.search(text)

def valid_question(raw):
    try:
        value=json.loads(raw)
        q=value["question"]
    except (ValueError,TypeError,KeyError):return None
    if not isinstance(q,str):return None
    q=q.strip()
    if not (1<=len(q)<=220 and safe_topic(q) and not q.startswith("/") and q.endswith(("?","\uff1f"))):return None
    if "\n" in q or "http://" in q or "https://" in q:return None
    return q

# Exact lightweight reciprocal-closing rules. Never classify arbitrary content.
NIGHT={"晚安","晚安啦","晚安呀","晚安哦","晚安咯","好梦","做个好梦","早点睡","good night","goodnight","🌙","😴"}
BYE={"拜拜","拜拜啦","再见","回见","明天见","下次聊","bye","bye bye","see you","👋"}
THANKS={"谢谢","谢谢你","谢谢啦","多谢","不客气","不用谢","thanks","thank you","🙏"}
ACK={"好","好呀","好哒","好的","好嘞","嗯","嗯嗯","收到","知道啦","知道了","ok","okay","👌","👍","❤️","❤"}
NO_REPLY={"不用回复","不用回复了","不用回了","不用回我","不用回我了","不用再回了","别回了","no need to reply"}


def close_token(text):
    x=text.strip().casefold().rstrip("!！.。~～ ")
    if x in NO_REPLY:return "quiet"
    if x in NIGHT:return "night"
    if x in BYE:return "bye"
    if x in THANKS:return "thanks"
    if x in ACK:return "ack"
    return None


def bot_closure(text):
    if not isinstance(text,str) or not 1<=len(text)<=240 or not safe_topic(text) or re.search(r"[?？]",text):return None
    parts=[p for p in re.split(r"[\n。!！.;；,，~～]+",text) if p.strip()]
    return close_token(parts[-1]) if parts else None


def closing_kind(parts,previous):
    if not parts or len(parts)>4:return None
    tokens=[]
    for part in parts:
        if not isinstance(part,str) or len(part)>36 or not safe_topic(part):return None
        words=[x for x in re.split(r"[，,。！!~～\s]+",part) if x]
        if not words:return None
        token=close_token(part)
        tokens.extend([token] if token else map(close_token,words))
    if not tokens or len(tokens)>6 or None in tokens:return None
    if "quiet" in tokens:return "quiet"
    if previous not in ("night","bye","thanks"):return None
    if all(t in (previous,"ack") for t in tokens):return previous
    return None


def reciprocal(parts,previous):
    return closing_kind(parts,previous) is not None


class ProactiveStore:
    def __init__(self,store,rng=None):
        self.store=store;self.rng=rng or random.Random()
    def _row(self,c,s):
        r=c.execute("SELECT * FROM proactive_scopes WHERE scope=?",(s,)).fetchone()
        return dict(r) if r else None
    def _cfg(self,r):
        try:return options(json.loads(r["settings"]))
        except Exception:return None
    def inbound(self,s,umo,platform,bot,sender,persona,now):
        if (not isinstance(umo,str) or not sender.isdigit() or int(sender)<=0 or
                umo!=f"{platform}:FriendMessage:{sender}" or
                scope_id(platform,bot,sender,str(persona))!=s):return False
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("SELECT 1 FROM scopes WHERE id=?",(s,)).fetchone():return False
            r=self._row(c,s)
            if r and now<r["last_inbound"]:return False
            if r and (r["umo"],r["platform"],r["bot"],r["sender"],r["persona"])!=(umo,platform,bot,sender,str(persona)):return False
            c.execute("""INSERT INTO proactive_scopes(scope,umo,platform,bot,sender,persona,last_inbound)
                         VALUES(?,?,?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET
                         last_inbound=excluded.last_inbound,inbound_seq=inbound_seq+1,
                         unanswered=0,sleep_pause=0,reservation=NULL,reservation_until=0""",(s,umo,platform,bot,sender,str(persona),now))
            return self._row(c,s)["inbound_seq"]
    def row(self,s):
        with self.store.db() as c:return self._row(c,s)
    def configured(self,s):
        r=self.row(s)
        return self._cfg(r) if r else None
    def save(self,s,raw,confirmed,now):
        cfg=options(raw)
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            r=self._row(c,s)
            if not r:return False
            if cfg["enabled"] and not r["enabled"] and confirmed is not True:raise ValueError("confirm proactive opt-in")
            if cfg==self._cfg(r) and bool(r["enabled"])==cfg["enabled"] and (cfg["natural_close"] or not r["sleep_pause"]):return True
            c.execute("""UPDATE proactive_scopes SET settings=?,enabled=?,next_check=?,
                         sleep_pause=CASE WHEN ? THEN sleep_pause ELSE 0 END,
                         reservation=NULL,reservation_until=0 WHERE scope=?""",
                (json.dumps(cfg),int(cfg["enabled"]),now+60*cfg["check_minutes"],cfg["natural_close"],s))
        return True

    def close_turn(self,s,seq,kind):
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=self._row(c,s)
            if not row or seq!=row["inbound_seq"] or not (self._cfg(row) or {}).get("natural_close"):
                return False
            pause=kind in ("night","quiet")
            c.execute("UPDATE proactive_scopes SET sleep_pause=?,last_question='',question_at=0 WHERE scope=?",(pause,s))
            self._log(c,s,time.time(),"close_"+kind)
            return True

    def startup(self,now):
        # No catch-up sends. Preserve unanswered; an interrupted dispatch is conservatively counted.
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE")
            for r in c.execute("SELECT * FROM proactive_scopes WHERE enabled=1").fetchall():
                cfg=self._cfg(dict(r))
                if not cfg:continue
                c.execute("UPDATE proactive_scopes SET next_check=max(next_check,?),reservation=NULL,reservation_until=0 WHERE scope=?",(now+60*cfg["check_minutes"],r["scope"]))
    def enabled(self):
        with self.store.db() as c:return [dict(r) for r in c.execute("SELECT * FROM proactive_scopes WHERE enabled=1 ORDER BY next_check LIMIT 100")]
    def reason(self,r,cfg,now,ignore_schedule=False):
        if not cfg or not r or not r["enabled"] or not cfg["enabled"]:return "disabled"
        if r["sleep_pause"] or r["unanswered"]>=cfg["max_unanswered"]:return "paused_until_reply"
        if dnd(now,cfg):return "dnd"
        if now-r["last_inbound"]<cfg["idle_minutes"]*60:return "not_idle"
        if r["last_sent"] and now-r["last_sent"]<cfg["cooldown_minutes"]*60:return "cooldown"
        if r["reservation"] and now<r["reservation_until"]:return "reserved"
        if not ignore_schedule and now<r["next_check"]:return "not_due"
        return "eligible"
    def candidates(self,c,s,now):
        # Only current active non-expired items with nonempty verified evidence and positive weight.
        rows=c.execute("""SELECT m.* FROM memories m
           WHERE m.scope=? AND m.status='current' AND m.active=1 AND m.valid_until IS NULL
           AND m.proactive_blocked=0 AND m.importance>0 AND m.importance<=1
           AND m.layer IN ('fact','preference','episode','task')
           AND (m.layer!='task' OR m.updated>=?) AND (m.layer!='episode' OR m.updated>=?)
           AND NOT EXISTS(SELECT 1 FROM proactive_log l WHERE l.scope=m.scope AND l.memory_id=m.id
             AND l.status IN ('dispatching','sent','adapter_matched','uncertain') AND l.created>?)
           ORDER BY m.updated DESC LIMIT 500""",(s,now-30*86400,now-90*86400,now-86400)).fetchall()
        found=[]
        card=continuity.read(c,s,now)
        if card.get("pending"):return []
        for r in rows:
            if not lifecycle.valid(r,now) or UNSAFE.search(r["text"]) or (r["layer"]=="task" and r["task_state"]!="open"):continue
            evidence=c.execute("SELECT quote FROM memory_evidence WHERE memory_id=? ORDER BY source_at DESC LIMIT 4",(r["id"],)).fetchall()
            if not evidence or not safe_topic(r["text"]) or not all(safe_topic(x[0]) for x in evidence):continue
            # Use a single actual evidence quote instead of uncertain AI summary; edited text must match evidence.
            if not any(r["text"]==x[0] for x in evidence):continue
            found.append({"id":r["id"],"revision":r["revision"],"quote":r["text"],"weight":r["importance"]})
        return found
    def _log(self,c,s,now,status,mid=None):
        c.execute("INSERT INTO proactive_log(scope,created,status,memory_id) VALUES(?,?,?,?)",(s,now,status,mid))
        c.execute("DELETE FROM proactive_log WHERE scope=? AND id NOT IN (SELECT id FROM proactive_log WHERE scope=? ORDER BY id DESC LIMIT 300)",(s,s))
    def public(self,s,now):
        with self.store.db() as c:
            r=self._row(c,s)
            if not r:return {"bound":False,"settings":DEFAULT,"reason":"unbound","logs":[]}
            cfg=self._cfg(r)
            if not cfg:return {"bound":True,"settings":DEFAULT,"reason":"invalid_config","logs":[]}
            return {"bound":True,"settings":cfg,"reason":self.reason(r,cfg,now),"last_inbound":r["last_inbound"],
             "sleep_pause":bool(r["sleep_pause"]),"unanswered":r["unanswered"],"last_sent":r["last_sent"],"next_check":r["next_check"],
             "probability":probability(now,cfg),"candidates":len(self.candidates(c,s,now)),
             "logs":[dict(x) for x in c.execute("SELECT created,status,memory_id FROM proactive_log WHERE scope=? ORDER BY id DESC LIMIT 100",(s,))]}
    def claim(self,s,now,expected_seq):
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE");r=self._row(c,s)
            if not r or r["inbound_seq"]!=expected_seq:return None
            cfg=self._cfg(r)
            if not cfg or self.reason(r,cfg,now)!="eligible":return None
            c.execute("UPDATE proactive_scopes SET next_check=? WHERE scope=?",(now+60*cfg["check_minutes"],s))
            p=probability(now,cfg)
            if self.rng.random()>=p:self._log(c,s,now,"probability_skip");return None
            candidates=self.candidates(c,s,now)
            if not candidates:self._log(c,s,now,"no_safe_memory");return None
            selected=self.rng.choices(candidates,weights=[x["weight"] for x in candidates],k=1)[0]
            token=uuid.uuid4().hex
            c.execute("UPDATE proactive_scopes SET reservation=?,reservation_until=? WHERE scope=?",(token,now+120,s))
            self._log(c,s,now,"prepared",selected["id"])
            return {"row":r,"memory":selected,"token":token}
    def still_valid(self,s,token,seq,now,mid,quote,revision=None):
        with self.store.db() as c:
            r=self._row(c,s)
            if not r or r["reservation"]!=token or r["reservation_until"]<=now or r["inbound_seq"]!=seq:return False
            cfg=self._cfg(r)
            if not cfg:return False
            clone=dict(r);clone["reservation"]=None
            return self.reason(clone,cfg,now,True)=="eligible" and any(x["id"]==mid and x["quote"]==quote and x["revision"]==revision for x in self.candidates(c,s,now))
    def dispatching(self,s,token,seq,now,mid,quote,revision=None):
        # Reserve an unanswered slot and cooldown before calling the external adapter.
        # A crash after this point cannot cause retry/catch-up spam.
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE");r=self._row(c,s)
            if not r or r["reservation"]!=token or r["reservation_until"]<=now or r["inbound_seq"]!=seq:return False
            cfg=self._cfg(r)
            if not cfg:return False
            clone=dict(r);clone["reservation"]=None
            if self.reason(clone,cfg,now,True)!="eligible" or not any(x["id"]==mid and x["quote"]==quote and x["revision"]==revision for x in self.candidates(c,s,now)):return False
            c.execute("UPDATE proactive_scopes SET unanswered=unanswered+1,last_sent=?,next_check=max(next_check,?) WHERE scope=?",(now,now+60*cfg["cooldown_minutes"],s))
            self._log(c,s,now,"dispatching",mid);return True
    def dispatch_allowed(self,s,token,seq,now,mid,quote,revision=None):
        # Dispatch slot already reserved; do not recheck cap/cooldown against
        # the slot itself, but a changed setting, deleted/edited evidence or
        # inbound cancels the token before the external operation.
        with self.store.db() as c:
            r=self._row(c,s);cfg=self._cfg(r) if r else None
            if not (r and cfg and r["enabled"] and cfg["enabled"] and not dnd(now,cfg)
                    and r["reservation"]==token and r["inbound_seq"]==seq and r["reservation_until"]>now):return False
            m=c.execute("SELECT * FROM memories WHERE id=? AND scope=? AND active=1 AND status='current' AND valid_until IS NULL AND proactive_blocked=0 AND importance>0",(mid,s)).fetchone()
            ev=c.execute("SELECT quote FROM memory_evidence WHERE memory_id=? ORDER BY source_at DESC LIMIT 4",(mid,)).fetchall()
            return bool(m and m["revision"]==revision and lifecycle.valid(m,now) and not continuity.read(c,s,now).get("pending") and m["text"]==quote and safe_topic(quote) and ev and all(safe_topic(x[0]) for x in ev) and any(x[0]==quote for x in ev))
    def recent_question(self,s,now):
        r=self.row(s)
        if r and r["last_question"] and r["inbound_seq"]>r["question_seq"] and now-r["question_at"]<86400:
            return {"question":r["last_question"],"at":r["question_at"]}
        return None
    def clear_question(self,s,at):
        with self.store.db() as c:c.execute("UPDATE proactive_scopes SET last_question='',question_at=0,question_seq=0 WHERE scope=? AND question_at=?",(s,at))
    def finish(self,s,token,now,mid,status,not_sent=False,question=None):
        with self.store.db() as c:
            c.execute("BEGIN IMMEDIATE");r=self._row(c,s)
            if not r or r["reservation"]!=token:return False
            if not_sent:c.execute("UPDATE proactive_scopes SET unanswered=max(0,unanswered-1) WHERE scope=?",(s,))
            if status=="sent_confirmed" and safe_topic(question):c.execute("UPDATE proactive_scopes SET last_question=?,question_at=?,question_seq=inbound_seq WHERE scope=?",(question,now,s))
            c.execute("UPDATE proactive_scopes SET reservation=NULL,reservation_until=0 WHERE scope=?",(s,))
            self._log(c,s,now,status,mid);return True
