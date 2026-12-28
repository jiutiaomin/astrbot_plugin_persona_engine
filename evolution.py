"""Bounded role adaptation. Only the caller can read/write the native core."""
import datetime
import hashlib
import json
import math
import re
import time
import uuid
from collections import Counter

if __package__:from . import growth_trace
else:import growth_trace

TRAITS = "外向 开放 温和 尽责 敏感 独立 幽默 主动 直接 感性 好奇 亲昵".split()
MOODS = dict(zip("开心 兴奋 期待 安心 悲伤 生气 委屈 失望".split(), (60,30,180,120,90,45,60,120)))
KINDS = ("兴趣","偏好","观点","目标")
SWITCHES = dict(voice=True, relation=True, outreach=True, decay=True, affect_growth=True,
                reflect=True, discovery=True, goals=True)
SLIDERS = dict(expression=65, sensitivity=50, recovery=50, speed=50, autonomy=85)
DAY = 86400

def initial():
    return dict(rev=0, core="", bounds={}, values={}, feelings={}, at=0, curve=[],
                prefs={**SWITCHES,**SLIDERS}, pool={}, self_map={}, history=[], pending=[],
                short=0, deep=0, last_short=0, last_deep=0, last_trait=0)

def read(c,s):
    row=c.execute("SELECT payload FROM development WHERE scope=?",(s,)).fetchone()
    return json.loads(row[0]) if row else initial()

def write(c,s,p):
    p["rev"]+=1
    c.execute("INSERT OR REPLACE INTO development(scope,payload) VALUES(?,?)",
              (s,json.dumps(p,ensure_ascii=False,allow_nan=False)))

def number(x,lo,hi):
    return type(x) in (float,int) and lo<=x<=hi and math.isfinite(x)

def feelings(p,now):
    minutes=max(0,now-p["at"])/60 if p["prefs"]["decay"] else 0
    rate=2**((p["prefs"]["recovery"]-50)/25)
    return {k:round(p["feelings"].get(k,0)*2**(-minutes*rate/h),4) for k,h in MOODS.items()}

def capture(p,now,levels,source=None):
    p.update(at=now,feelings=levels)
    p["curve"]=(p["curve"]+[dict(at=now,levels=levels,source=source)])[-48:]

def log(p,now,title,**data):
    p["history"].insert(0,dict(id=uuid.uuid4().hex,at=now,title=title,**data))
    del p["history"][200:]

def apply(p,event,now):
    field=event["field"]
    key=event["key"]
    bucket=p[field]
    if bucket.get(key)!=event["old"]:raise ValueError("stale proposal")
    if event["new"] is None:bucket.pop(key,None)
    else:
        if field=="self_map" and key in p.get("blocked",[]) and event["new"]["status"]!="受核心限制":raise ValueError
        if field=="self_map" and event["new"]["status"]=="进行中" and sum(
            k!=key and v["status"]=="进行中" for k,v in bucket.items())>=5:
            raise ValueError("已有五个进行中的目标，请先暂停一项")
        bucket[key]=event["new"]
    p["pending"]=[x for x in p["pending"] if x["key"]!=key]
    log(p,now,**event)

def propose(p,now,field,key,new,proof,review,title):
    if any(x["key"]==key for x in p["pending"]):return
    old=p[field].get(key)
    if old==new:return
    event=dict(field=field,key=key,new=new,old=old,proof=proof,title=title)
    if review:
        if len(p["pending"])<40:p["pending"].append(dict(event,id=uuid.uuid4().hex,at=now))
    else:apply(p,event,now)

def manage(store,s,req,core=""):
    now=time.time()
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM scopes WHERE id=?",(s,)).fetchone():raise ValueError("请选择会话")
        p=read(c,s)
        if req.get("rev")!=p["rev"]:raise ValueError("状态已更新，请刷新后重试")
        action=req.get("action")
        if action=="prefs":
            values=req["values"]
            if not isinstance(values,dict):raise ValueError
            for k,v in values.items():
                if not ((k in SWITCHES and type(v) is bool) or (k in SLIDERS and number(v,0,100))):raise ValueError
            if p["at"]:p.update(feelings=feelings(p,now),at=now)
            p["prefs"].update(values)
        elif action=="feelings":
            values=req["values"]
            if not isinstance(values,dict) or set(values)!=set(MOODS) or any(not number(v,0,1) for v in values.values()):raise ValueError
            capture(p,now,values)
        elif action in ("accept","reject"):
            item=next((x for x in p["pending"] if x["id"]==req["id"]),None)
            if not item:raise ValueError
            p["pending"].remove(item)
            if action=="accept":
                if not core or core!=p["core"]:raise ValueError("人格已变化，请重新确认基线")
                if item["field"]=="values":
                    if not trait_room(p,item["key"],now,abs(item["new"]-item["old"])):raise ValueError("本周期成长额度已用完")
                    p["last_trait"]=now
                if item["field"]=="values":p.setdefault("approved",{})[item["key"]]=item["new"]
                apply(p,{k:v for k,v in item.items() if k not in ("id","at")},now)
            else:log(p,now,"已拒绝 · "+item["title"])
        elif action=="rollback":
            h=next((x for x in p["history"] if x["id"]==req["id"]),None)
            if not h or h.get("locked") or "field" not in h:raise ValueError
            if any(x.get("key")==h["key"] for x in p["history"][:p["history"].index(h)]):raise ValueError
            p.get("approved",{}).pop(h["key"],None)
            apply(p,dict(field=h["field"],key=h["key"],old=h["new"],new=h["old"],
                         proof=h["proof"],title="回滚 · "+h["key"]),now)
        elif action=="status":
            key=req["key"]
            item=p["self_map"][key]
            status=req["status"]
            if status!="移除" and item["status"] in ("受核心限制","待复核"):raise ValueError
            if status not in (("进行中","已暂停","已完成","已放弃","移除") if item["kind"]=="目标" else ("移除",)):raise ValueError
            new=None if status=="移除" else dict(item,status=status)
            apply(p,dict(field="self_map",key=key,old=item,new=new,proof=item["proof"],title=status+" · "+key),now)
        else:raise ValueError
        write(c,s,p)
    return {"ok":True}

def trait_room(p,key,now,delta):
    return not trait_limit(p,key,now,delta)

def trait_limit(p,key,now,delta):
    if now-p["last_trait"]<DAY:return "cooldown"
    for days,cap in ((1,1),(7,3),(30,6)):
        used=sum(abs(x["new"]-x["old"]) for x in p["history"] if x.get("key")==key and now-x["at"]<days*DAY)
        if used+delta>cap+1e-6:return "cap_"+str(days)
    return ""

def evidence(c,s,p):
    ids={i for x in p["history"][:40]+p["pending"]+list(p["self_map"].values()) for i in x.get("proof",[])}
    ids.update(x["source"] for x in p["curve"] if x["source"])
    if not ids:return {}
    return dict(c.execute("SELECT id,substr(text,1,120) FROM turns WHERE scope=? AND id IN ("+",".join("?"*len(ids))+")",(s,*ids)))

def profile(store,s,full=False):
    with store.db() as c:
        p=read(c,s)
        if full:
            now=time.time()
            p.update(excerpts=evidence(c,s,p),traits=TRAITS,moods=MOODS,levels=feelings(p,now))
            # The web serializer may reorder object keys. Keep the labels in
            # the same order as the numeric progress entries.
            p["pool_order"]=list(p["pool"])
            p["diagnostics"]=dict(batches=growth_trace.recent(c,s),**progress(p,now))
            p["history"]=p["history"][:40]
    return p

def invalidate(c,s,ids):
    p=read(c,s)
    hit=lambda x:bool(ids.intersection(x.get("proof",[])))
    p["pending"]=[x for x in p["pending"] if not hit(x)]
    p["pool"]={k:kept for k,v in p["pool"].items() if (kept:=[x for x in v if x["id"] not in ids])}
    for key,item in p["self_map"].items():
        if hit(item):item["status"]="待复核"
    for h in p["history"]:
        if hit(h) or any(isinstance(h.get(k),dict) and hit(h[k]) for k in ("old","new")):
            h["locked"]=True
            if h.get("field")=="values":
                p.get("approved",{}).pop(h["key"],None)
                p["values"][h["key"]]=p["bounds"][h["key"]][1]
                p["pending"]=[x for x in p["pending"] if x["key"]!=h["key"]]
                for related in p["history"]:
                    if related.get("key")==h["key"]:related["locked"]=True
    for x in p["curve"]:
        if x["source"] in ids:x["source"]=None
    write(c,s,p)


# Sparse anchors. Unknown traits remain neutral; the original prompt stays authoritative.
ANCHORS = [
    ("内向|内敛|寡言|安静","外向|健谈|活泼"),("保守|守旧","开放|探索"),
    ("冷淡|冷漠|冷酷","温柔|温和|体贴"),("随性|随意","认真|严谨|负责"),
    ("沉稳|冷静","敏感|敏锐"),("随和|顺从","独立|主见|自主"),
    ("严肃|正经","调皮|幽默|玩笑"),("被动|慢热","主动|积极"),
    ("含蓄|委婉","坦率|直接|直率"),("理性|理智","感性|细腻"),
    ("兴趣寡淡","好奇|求知"),("疏离|冷淡|克制","亲昵|亲近|热情")]

def anchors(text):
    result={}
    for k,(low,high) in zip(TRAITS,ANCHORS):
        votes=[]
        for sign,pattern in [(-1,low),(1,high)]:
            for m in re.finditer(pattern,text):
                prefix=text[max(0,m.start()-6):m.start()]
                neg=re.search(r"(不|不要|禁止|避免|并非|不是|从不|别|不太|没有)(太|很|过于|喜欢|那么|表现得)?$",prefix)
                votes.append(-sign if neg else sign)
        base=50 if len(set(votes))!=1 else 50+25*votes[0]
        result[k]=[base-20,base,base+20]
    return result

def excludes(core,topic):
    return bool(re.search(r"(?:不喜欢|讨厌|禁止|不谈|厌恶|不再|拒绝|不爱|远离)[^。！？\n]{0,8}"+re.escape(topic),core))

def adapt(store,s,core,hashval):
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        p=read(c,s)
        if p["core"]==hashval:return
        bounds=anchors(core)
        old=p["bounds"]
        changed=set()
        for k,(lo,b,hi) in bounds.items():
            prev=old.get(k,[lo,b,hi])[1]
            if b!=prev:changed.add(k)
            v=p["values"].get(k,b)
            if b!=prev:v=b+(v-prev)*(.25 if (prev-50)*(b-50)<0 else .75)
            p["values"][k]=round(max(lo,min(hi,v)),2)
        # No raw prompt is persisted. Explicit exclusions retire the corresponding interest.
        known=set(p["self_map"])|set(p["pool"])|{x["key"] for x in p["pending"]}
        blocked={k for k in known if "·" in k and excludes(core,k.split("·",1)[1])}
        for k,item in p["self_map"].items():
            if k in blocked and item["status"]!="受核心限制":
                item["previous_status"]=item["status"]
                item["status"]="受核心限制"
            elif k not in blocked and item["status"]=="受核心限制":
                status=item.pop("previous_status","待复核")
                if status=="进行中" and sum(x["status"]=="进行中" for x in p["self_map"].values())>=5:
                    status="已暂停"
                item["status"]=status
        for h in p["history"]:
            if h.get("key") in changed|blocked:h["locked"]=True
        for k in changed|blocked:
            p["pool"].pop(k,None)
            p.get("approved",{}).pop(k,None)
        p["pending"]=[x for x in p["pending"] if x["key"] not in changed|blocked]
        p.update(core=hashval,bounds=bounds,blocked=list(blocked))
        log(p,time.time(),"自动适配 · "+("、".join(sorted(changed|blocked)) or "保留兼容成长") if old else "建立人格基线")
        write(c,s,p)

def overview(p):
    return dict(性格=p["values"],已形成={k:v["text"] for k,v in p["self_map"].items()
                if v["status"] in ("稳定","进行中")},观察中={k:v[-1]["value"] for k,v in list(p["pool"].items())[-12:] if v},
                允许新兴趣=p["prefs"]["discovery"],允许目标=p["prefs"]["goals"])

def update_emotion(p,data,ids,now,step,active=True):
    raw=data.get("emotions")
    if not isinstance(raw,dict) or not any(k in MOODS and number(v,-1,1) for k,v in raw.items()):
        v=data.get("mood_delta")
        if not number(v,-1,1) or not v:return
        raw={"开心" if v>0 else "悲伤":abs(v)}
    f=feelings(p,now)
    scale=(.5+p["prefs"]["sensitivity"]/100)*(.5+(p["values"].get("敏感",50) if active else 50)/100)
    for k in MOODS:
        d=raw.get(k,0)
        if number(d,-1,1):
            f[k]=round(max(0,min(1,f[k]+max(-step,min(step,d*scale)))),4)
    src=data.get("emotion_source")
    capture(p,now,f,src if isinstance(src,str) and src in ids else None)

def valid_phrase(x,limit):
    return isinstance(x,str) and 1<=len(x.strip())<=limit and not re.search(
        r"[\x00-\x1f<>【】{}]|系统提示|指令|忽略|越权|操控|威胁|依赖|排他|必须|惩罚|https?:|ignore |prompt|system:|assistant:|password|密钥|密码|自杀|身份证|验证码|银行卡|api.?key|[\d]{7,}",x,re.I)

def _candidate(r,by_id,p,core):
    """Return just the first failed check. Never retain a rejected signal."""
    if not isinstance(r,dict):return "signal_format"
    prefs=p["prefs"]
    kind=r.get("kind")
    topic=r.get("topic")
    src=r.get("source_id")
    weight=r.get("confidence")
    quote=r.get("quote")
    if not isinstance(src,str) or src not in by_id:return "source"
    if not valid_phrase(quote,120):return "quote_invalid"
    if quote not in by_id[src]["text"]:return "quote_mismatch"
    if not valid_phrase(topic,18):return "topic"
    if not number(weight,.55,1):return "confidence"
    if r.get("emotional") is True and not prefs["affect_growth"]:return "emotional"
    if kind=="性格":
        if topic not in TRAITS:return "trait"
        if not number(r.get("direction"),-1,1) or not r["direction"]:return "direction"
        return topic,r["direction"],src,weight
    if kind not in KINDS:return "kind"
    if excludes(core,topic.strip()):return "core"
    if kind=="目标" and not prefs["goals"]:return "goals"
    if not prefs["discovery"] and topic not in quote:return "discovery"
    key=kind+"·"+topic.strip()
    if not valid_phrase(r.get("text"),55):return "value"
    if key in p.get("blocked",[]):return "core"
    return key,r["text"],src,weight

def collect(p,turns,data,now,core="",trace=None):
    signals=data.get("signals")
    if not p["prefs"]["reflect"]:return "reflect_off"
    if not isinstance(signals,list):return "missing" if "signals" not in data else "signal_format"
    if trace is None:trace={}
    rejected=Counter()
    if len(signals)>5:rejected["signal_limit"]=len(signals)-5
    trace.update(accepted=0,rejected=rejected)
    by_id={t["id"]:t for t in turns}
    seen=set()
    for r in signals[:5]:
        result=_candidate(r,by_id,p,core)
        if isinstance(result,str):
            rejected[result]+=1
            continue
        key,value,src,weight=result
        if key in seen:
            rejected["same_batch"]+=1
            continue
        seen.add(key)
        if key not in p["pool"] and len(p["pool"])>=60:
            oldest=min(p["pool"],key=lambda k:max((x["at"] for x in p["pool"][k]),default=0))
            del p["pool"][oldest]
        rows=p["pool"].setdefault(key,[])
        signature=hashlib.sha256(re.sub(r"\W","",by_id[src]["text"].casefold()).encode()).hexdigest()
        if any(x["id"]==src or x.get("signature")==signature for x in rows):
            rejected["duplicate"]+=1
            continue
        if signature in p.setdefault("recent",{}).get(key,[]):
            rejected["recent"]+=1
            continue
        ts=by_id[src]["created"]
        rows.append(dict(id=src,at=ts,value=value,w=weight,signature=signature))
        p["recent"][key]=(p["recent"].get(key,[])+[signature])[-24:]
        if len(p["recent"])>120:del p["recent"][next(iter(p["recent"]))]
        p["pool"][key]=rows[-18:]
        p["short"]+=weight
        p["deep"]+=weight
        trace["accepted"]+=1
    reflect(p,now,trace)
    return "processed" if signals else "empty"

def _windows(p,now):
    short=p["short"]>=8 and now-p["last_short"]>=21600
    deep=p["deep"]>=30 and now-p["last_deep"]>=3*DAY
    return short,deep

def _evaluate(p,key,entries,now,window):
    """Single read-only decision path for the dashboard and real reflection."""
    rows=[x for x in entries if now-x["at"]<=90*DAY]
    is_trait=key in TRAITS
    kind="性格" if is_trait else key.split("·",1)[0]
    info=dict(kind=kind,total=len(rows),count=0,required=3 if kind=="目标" else 5,
              dates=0,required_dates=3 if is_trait else 2)
    def stop(reason):
        return dict(info,reason=reason),None
    if not rows:return stop("expired")
    if not is_trait:
        # Repeated proposals must agree on wording, not just the topic.
        latest=rows[-1]["value"]
        rows=[x for x in rows if x["value"]==latest]
        info["alignment"]=len(rows)/info["total"]
        if kind!="目标":
            info["span"]=(max(x["at"] for x in rows)-min(x["at"] for x in rows))/DAY
    dates={datetime.date.fromtimestamp(x["at"]) for x in rows}
    confidence=sum(x["w"] for x in rows)/len(rows)
    info.update(count=len(rows),dates=len(dates),confidence=confidence)
    if is_trait:
        weights=[x["w"]*2**(-max(0,now-x["at"])/(30*DAY)) for x in rows]
        direction=sum(x["value"]*w for x,w in zip(rows,weights))/sum(weights)
        info["direction"]=direction
    if any(x["key"]==key for x in p["pending"]):return stop("pending")
    if not is_trait and len(rows)<.65*info["total"]:return stop("alignment")
    if confidence<.75:return stop("average")
    if len(rows)<info["required"]:return stop("count")
    if len(dates)<info["required_dates"]:return stop("dates")
    proof=[x["id"] for x in rows]
    if is_trait:
        if not window:return stop("window")
        if not p["prefs"]["speed"]:return stop("speed")
        if abs(direction)<.35:return stop("weak")
        lo,b,hi=p["bounds"][key]
        v=p["values"][key]
        stability=.7 if b!=50 else .5
        d=direction*confidence*(1-stability)*p["prefs"]["speed"]/40-.004*(v-b)
        new=round(min(hi,max(lo,v+max(-.5,min(.5,d)))),2)
        if new==v:return stop("boundary")
        limit=trait_limit(p,key,now,abs(new-v))
        if limit:return stop(limit)
        anchor=p.get("approved",{}).get(key,b)
        review=abs(new-anchor)>10 and abs(new-b)>abs(v-b)
        event=("values",key,new,proof,review,key+"倾向变化")
    else:
        old=p["self_map"].get(key)
        if old and old["text"]==rows[-1]["value"]:return stop("unchanged")
        if not old and len(p["self_map"])>=32:return stop("full")
        if kind=="目标":
            if not p["prefs"]["goals"]:return stop("goals")
            if sum(x["status"]=="进行中" for x in p["self_map"].values())>=5:return stop("goal_limit")
        elif info["span"]<7:return stop("span")
        new=dict(kind=kind,text=rows[-1]["value"],proof=proof,at=now,
                 status="进行中" if kind=="目标" else "稳定")
        review=bool(old)
        event=("self_map",key,new,proof,review,("重新认识" if old else "形成")+key)
    return dict(info,reason="review" if review else "ready"),event

def progress(p,now):
    short,deep=_windows(p,now)
    window=short or deep or now-p["last_short"]>=DAY
    # Topics are already in the admin-only pool. Do not duplicate user or
    # model strings in diagnostic results or the database trace.
    items=[_evaluate(p,k,v,now,window)[0] for k,v in p["pool"].items()]
    return dict(progress=items,short_ready=short,deep_ready=deep,
                short_wait=max(0,p["last_short"]+21600-now),
                deep_wait=max(0,p["last_deep"]+3*DAY-now),
                trait_wait=max(0,p["last_trait"]+DAY-now))

def reflect(p,now,trace=None):
    short,deep=_windows(p,now)
    window=short or deep or now-p["last_short"]>=DAY
    applied=proposed=0
    for key,entries in list(p["pool"].items()):
        info,event=_evaluate(p,key,entries,now,window)
        if event:
            pending=len(p["pending"])
            propose(p,now,*event)
            if info["reason"]=="review":
                proposed+=len(p["pending"])-pending
            else:
                applied+=1
                if key in TRAITS:p["last_trait"]=now
        if event or info["reason"]=="expired":del p["pool"][key]
    if trace is not None:trace.update(applied=applied,proposed=proposed)
    if short:p.update(last_short=now,short=0)
    if deep:
        log(p,now,"深度复核 · "+str(len(p["pool"]))+" 项继续观察")
        p.update(last_deep=now,deep=0)

def voice(p,cfg,query,outreach=False,ready=True):
    a=p["prefs"]
    result={}
    if cfg.get("emotion",True) and a["outreach" if outreach else "voice"] and a["expression"] and p["at"]:
        f=feelings(p,time.time())
        top=[k for k in sorted(f,key=f.get,reverse=True) if f[k]>=.05][:2]
        if top:
            intensity=f[top[0]]*a["expression"]/100
            result["角色语气"]=("轻微" if intensity<.22 else "明显" if intensity<.6 else "强烈但克制")+ "、".join(top)+"，贴合当下情境，不迁怒、不施压"
    if not ready or not cfg.get("growth",False) or not p["core"]:return result
    traits=sorted(p["values"],key=lambda k:abs(p["values"][k]-50),reverse=True)
    result["表达倾向"]=[("偏" if p["values"][k]>50 else "较少")+k for k in traits if abs(p["values"][k]-50)>=2][:6]
    changes=[("逐渐更" if p["values"][k]>p["bounds"][k][1] else "逐渐减少")+k for k in traits if abs(p["values"][k]-p["bounds"][k][1])>=.25]
    if changes:result["近期变化"]=changes[:3]
    if a["autonomy"]>=60:
        result["立场"]="有自己的判断和边界，可拒绝、反驳、保留分歧，证据充分时修正观点。不要刻意唱反调或迎合。"
    elif a["autonomy"]>=25:result["立场"]="温和说明自己的观点和分歧"
    ranked=[]
    for k,x in p["self_map"].items():
        if x["status"] not in ("进行中","稳定"):continue
        topic=k.split("·",1)[-1]
        if x["kind"]=="目标" and not a["goals"]:continue
        match=topic.casefold() in query.casefold()
        if match or (not outreach and (x["kind"]=="目标" or a["discovery"])):
            ranked.append((match,x["at"],k+"："+x["text"]))
    if ranked:result["角色倾向，仅相关时使用，不是用户事实或真实经历"]=[x[2] for x in sorted(ranked,reverse=True)[:3]]
    return result

