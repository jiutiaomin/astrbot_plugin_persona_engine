"""Pure ingress filters. Never infer a sender from display text."""
import datetime as dt
import hashlib
import json
import math
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

REMINDER = re.compile(r"<system_reminder\b[^>]*>.*?</system_reminder\s*>",re.I|re.S)
UNSAFE = re.compile(r"""</?\s*(?:system|system_reminder|assistant|tool|developer|im_start|im_end)\b|_no_save|["']role["']\s*:|(?:ignore|disregard)\s+(?:all\s+)?(?:previous|prior)|忽略.{0,8}(指令|规则|提示)|(?:^|\n)\s*(?:system|assistant|developer|tool)\s*[:：]|[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}|(?<!\d)\d{11,19}(?!\d)|(?:sk-|Bearer\s+)[\w-]{10,}|确诊|病历|家庭住址""",re.I)

def digest(*fields):
    return hashlib.sha256(json.dumps(fields,ensure_ascii=False).encode()).hexdigest()

def timestamp(value):
    if isinstance(value,str):
        try:value=float(value)
        except ValueError:
            try:
                d=dt.datetime.fromisoformat(value.strip().replace("Z","+00:00"))
                if d.tzinfo is None:return None
                value=d.timestamp()
            except (ValueError,OverflowError,OSError):return None
    if type(value) not in (float,int) or not 1<value<10**14:return None
    if value>10**11:value/=1000
    return float(value) if math.isfinite(value) and value<=4102444800 else None

def iso(value,zone=None):
    stamp=timestamp(value)
    if stamp is None:return "未知"
    try:
        utc=dt.datetime.fromtimestamp(stamp,dt.timezone.utc)
        try:tz=ZoneInfo(zone) if zone else None
        except (ZoneInfoNotFoundError,ValueError,TypeError):tz=None
        return utc.astimezone(tz).isoformat(timespec="seconds")
    except (ValueError,OverflowError,OSError):return "未知"

def text_content(value,telegram=False):
    parts=[]
    for part in value if isinstance(value,list) else [value]:
        if isinstance(part,dict):
            if part.get("_no_save") or any(k in part for k in ("role","tool_call_id","temporary","temp","metadata","generated","tool_calls")):continue
            if part.get("type") not in (("text","bold","italic","underline","strikethrough","code","pre","plain") if telegram else ("text",)):continue
            part=part.get("text")
        if not isinstance(part,str):continue
        part=REMINDER.sub("",part)
        if UNSAFE.search(part):return ""
        if part.startswith(("Sticker:","[Image unavailable]","[图片描述","[表情描述")):continue
        if part.strip():parts.append(part)
    body="".join(parts).strip()
    return "" if UNSAFE.search(body) else body

def private(umo):
    return isinstance(umo,str) and bool(re.fullmatch(r"[^:\s]+:FriendMessage:[^:\s]+",umo))

def astrbot_records(records):
    """Accept a bounded export of conversations_v3 + conversation_events, or old JSONL."""
    for rec in records:
        if not isinstance(rec,dict):continue
        if "conversations_v3" in rec:
            conversations=rec["conversations_v3"]
            if len(conversations)!=1:raise ValueError("choose one conversation")
            meta=conversations[0]
            umo=meta["umo"]
            if not private(umo) or meta.get("platform_id")!=umo.split(":")[0] or not meta.get("persona_id") or not meta.get("conversation_id") or not meta.get("id"):raise ValueError("missing identity")
            for event in rec["conversation_events"]:
                if event.get("type")!="message.appended" or event.get("version",1)!=1 or event.get("conversation_ref")!=meta["id"] or not event.get("event_id"):
                    yield {};continue
                payload=event.get("payload")
                if isinstance(payload,str):payload=json.loads(payload)
                msg=payload.get("message") if isinstance(payload,dict) else None
                if not isinstance(msg,dict) or payload.get("_no_save") or payload.get("origin") in ("tool","system","plugin"):
                    yield {};continue
                # Journal created_at may be a migration instant. Only trust explicit offsets
                # on the message, never the journal/parent timestamps.
                yield dict(msg,_actor=umo,_persona=meta["persona_id"],_conversation=meta["conversation_id"],
                           _sequence=str(event["event_id"]),_native=True)
        elif private(rec.get("user_id")) and rec.get("cid") and isinstance(rec.get("content"),list):
            for i,msg in enumerate(rec["content"]):
                if isinstance(msg,dict):
                    yield dict(msg,_actor=rec["user_id"],_sequence=str(i),_conversation=str(rec["cid"]),
                               _persona=rec.get("persona_id"),_native=False)


def reminder_time(content,zone):
    """Only a standalone native reminder with a matching zone can date a source."""
    if not isinstance(content,list) or not zone:return None
    try:tz=ZoneInfo(zone)
    except (ValueError,TypeError,ZoneInfoNotFoundError):return None
    found=[]
    for p in content:
        if not isinstance(p,dict) or p.get("type")!="text" or p.get("_no_save") or "role" in p:continue
        value=p.get("text")
        if not isinstance(value,str) or not REMINDER.fullmatch(value.strip()):continue
        m=re.search(r"Current datetime: (\d{4}-\d\d-\d\d \d\d:\d\d) \(([^)]*)\), Weekday:",value)
        if not m:continue
        try:local=dt.datetime.strptime(m[1],"%Y-%m-%d %H:%M")
        except ValueError:return None
        possible=set()
        for fold in (0,1):
            d=local.replace(tzinfo=tz,fold=fold)
            stamp=timestamp(d.isoformat())
            if stamp and d.tzname()==m[2] and dt.datetime.fromtimestamp(stamp,tz).replace(tzinfo=None)==local:possible.add(stamp)
        if len(possible)==1:found.append(possible.pop())
    return found[0] if len(found)==1 else None
