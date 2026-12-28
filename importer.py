"""Bounded local historical imports; source content is never an instruction."""
import csv,hashlib,io,json,time
from .engine import sensitive,urgent
MAX_BYTES=4*1024*1024
MAX_ROWS=5000
from .source_normalizer import timestamp,text_content,astrbot_records,digest as fingerprint,UNSAFE,reminder_time
def parse_import(raw,kind,fmt,actor="",zone=None):
    if not isinstance(raw,str) or len(raw.encode("utf-8"))>MAX_BYTES:raise ValueError("file too large")
    if kind not in ("chat","memory") or fmt not in ("json","csv","txt","telegram","mcomp","astrbot"):raise ValueError("unsupported format")
    if not isinstance(actor,str) or len(actor)>255:raise ValueError("invalid actor")
    conversation=""
    if fmt in ("json","telegram"):
        data=json.loads(raw)
        if fmt=="telegram":
            if not isinstance(data,dict) or data.get("type","personal_chat") not in ("personal_chat","bot_chat"):raise ValueError("private export only")
            conversation=str(data.get("id") or "")
        if isinstance(data,dict):data=data.get("messages") if kind=="chat" else data.get("memories")
        if not isinstance(data,list):raise ValueError("expected messages or memories array")
    elif fmt=="astrbot":
        if kind!="chat":raise ValueError("AstrBot conversations are chat exports")
        try:records=[json.loads(raw)]
        except json.JSONDecodeError:records=[json.loads(line) for line in raw.splitlines() if line.strip()]
        data=list(astrbot_records(records))
        if len({x.get("_conversation") for x in data if x.get("_actor")==actor})>1:raise ValueError("choose one conversation")
    elif fmt=="mcomp":
        if kind!="memory":raise ValueError("Memory Companion archive is structured memory")
        records=[json.loads(line) for line in raw.splitlines() if line.strip()]
        if not records or not isinstance(records[0],dict) or records[0].get("format")!="astrbot-memory-jsonl" or records[0].get("version")!=1 or records[0].get("plugin")!="astrbot_plugin_memory_companion":raise ValueError("not supported Memory Companion portable data")
        data=[x.get("data",{}) for x in records[1:] if isinstance(x,dict) and x.get("record_type")=="memory"]
    elif fmt=="csv":data=list(csv.DictReader(io.StringIO(raw)))
    else:
        data=[]
        for ln in raw.splitlines():
            cols=ln.split("\t",2)
            if len(cols)==3:data.append({"date":cols[0],"role":cols[1],"text":cols[2],"key":cols[1]})
            elif ln.strip():data.append({})
    if len(data)>MAX_ROWS:raise ValueError("split files to at most 5000 rows")
    actor_key="session_id" if fmt=="mcomp" else "_actor" if fmt=="astrbot" else "from_id"
    actors=sorted({str(x.get(actor_key)) for x in data if isinstance(x,dict) and x.get(actor_key)})[:100]
    if fmt=="telegram" and kind!="chat":raise ValueError("Telegram is a chat export")
    skipped={"invalid":0,"other_role":0,"sensitive":0,"duplicate":0}
    rows=[];seen=set()
    for x in data:
        if not isinstance(x,dict):skipped["invalid"]+=1;continue
        if kind=="chat":
            role=x.get("role")
            if (x.get("_turn_continuation") or x.get("_no_save") or x.get("tool_calls") or x.get("tool_call_id") or x.get("group_id")
                or x.get("forwarded_from") or x.get("via_bot") or x.get("is_bot") or x.get("is_group")
                or x.get("chat_type") not in (None,"private","personal_chat") or x.get("scope") not in (None,"private")
                or (fmt!="telegram" and role not in ("user","human","用户")) or (fmt=="telegram" and role not in (None,"user"))):
                skipped["other_role"]+=1;continue
            if fmt=="telegram" or (fmt!="astrbot" and x.get("from_id") is not None):
                if not actor or x.get("type","message")!="message" or str(x.get("from_id",""))!=actor:
                    skipped["other_role"]+=1;continue
            elif role not in ("user","human","用户"):skipped["other_role"]+=1;continue
            if fmt=="astrbot" and (not actor or x.get("_actor")!=actor):skipped["other_role"]+=1;continue
        if fmt=="mcomp":
            metadata=x.get("metadata") if isinstance(x.get("metadata"),dict) else {}
            if not actor or x.get("session_id")!=actor or x.get("scope")!="private" or x.get("visibility")!="private_pair" or x.get("group_id") or x.get("lifecycle") in ("archived","deleted") or metadata.get("validity_status","active")!="active" or x.get("review_status") in ("rejected","disputed","pending") or x.get("reality_level") not in ("real_user_fact","imported_summary"):
                skipped["other_role"]+=1;continue
            old_type=x.get("memory_type","")
            layer="preference" if "preference" in old_type else "episode" if "event" in old_type else "task" if "task" in old_type else "fact"
            legacy_id=x.get("id")
            if not isinstance(legacy_id,str) or not legacy_id:skipped["invalid"]+=1;continue
            x={"text":x.get("content"),"date":x.get("occurred_at") or x.get("created_at"),"key":"mcomp:"+hashlib.sha256(legacy_id.encode()).hexdigest()[:24],"layer":layer}
        content=x.get("content") if fmt=="astrbot" else x.get("text",x.get("content",x.get("memory","")))
        body=text_content(content,fmt=="telegram")
        if fmt=="astrbot" and x.get("role")!="user":skipped["other_role"]+=1;continue
        stamp=timestamp(x.get("date_unixtime",x.get("timestamp",x.get("created",x.get("date")))))
        inferred=False
        if fmt=="astrbot":
            stamp=timestamp(x.get("timestamp"))
            if not stamp and x.get("_native"):
                stamp=reminder_time(content,zone)
                inferred=bool(stamp)
        if stamp is not None and fmt in ("telegram","astrbot") and stamp>time.time()+300:stamp=None
        if not body or len(body)>(4000 if kind=="chat" else 500):skipped["invalid"]+=1;continue
        if sensitive(body) or urgent(body):skipped["sensitive"]+=1;continue

        key=x.get("key",x.get("topic",""))
        if kind=="memory" and (not isinstance(key,str) or not 2<=len(key.strip())<=80):skipped["invalid"]+=1;continue
        if kind=="memory" and (sensitive(key) or urgent(key)):skipped["sensitive"]+=1;continue
        layer=x.get("layer",x.get("kind","fact"))
        layer={"事实":"fact","偏好":"preference","经历":"episode","待办":"task"}.get(layer,layer) if isinstance(layer,str) else ""
        if kind=="memory" and layer not in ("fact","preference","episode","task"):skipped["invalid"]+=1;continue
        if kind=="memory" and UNSAFE.search(key):skipped["sensitive"]+=1;continue
        ref=str(x.get("id") or "") if fmt=="telegram" else x.get("_sequence","") if fmt=="astrbot" else ""
        if fmt=="telegram" and not (ref.isdecimal() and len(ref)<=20 and int(ref)>0):skipped["invalid"]+=1;continue
        conv=x.get("_conversation","") if fmt=="astrbot" else conversation
        if not isinstance(ref,str) or not isinstance(conv,str) or len(ref)>255 or len(conv)>255:skipped["invalid"]+=1;continue
        native=bool(fmt=="astrbot" and x.get("_native"))
        stable=(fmt=="telegram" or native)
        digest=fingerprint(fmt,actor,conv,ref) if stable else fingerprint(kind,fmt,actor,conv,ref,stamp,body,key if kind=="memory" else "",len(rows) if not ref and kind=="chat" else "")
        if digest in seen:skipped["duplicate"]+=1;continue
        seen.add(digest)
        rows.append(dict(digest=digest,text=body,created=stamp,key=key if kind=="memory" else "",
            layer=layer if kind=="memory" else "",requires_review=kind=="memory" or not stable or stamp is None,
            origin=fmt,conversation_ref=conv,event_ref=ref,platform_message_id=ref if fmt=="telegram" else None,
            persona=x.get("_persona") if fmt=="astrbot" else None,actor=actor,order=len(rows),
            time_quality="unknown" if stamp is None else "exact" if stable and not inferred else "inferred"))
    rows.sort(key=lambda r:(r["created"] is None,r["created"] or 0))
    dates=[r["created"] for r in rows if r["created"] is not None]
    return rows,{"total":len(data),"accepted":len(rows),"skipped":skipped,"actors":actors,"oldest":dates[0] if dates else None,"newest":dates[-1] if dates else None}
