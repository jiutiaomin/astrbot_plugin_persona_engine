"""Schema 1. Never execute a model-supplied operation or trust its source fields."""
import json
import math
import re
import time
if __package__:from .source_normalizer import iso,UNSAFE
else:from source_normalizer import iso,UNSAFE

def request(turns,candidates,state,role,flags,limit):
    return json.dumps(dict(schema=1,job_kind="shadow" if turns[0]["origin"]=="import" else "live_analysis",
        basis_revision=state["scope_revision"],observed_now=iso(time.time()),
        sources=[dict(id=t["id"],actor="user",event_at=iso(t["event_at"]) if t["event_at"] else None,
                      time_quality=t["time_quality"],text=t["text"]) for t in turns],
        candidate_memory_versions=candidates,enabled=flags,role=role,max_output_tokens=limit),
        ensure_ascii=False,separators=(",",":"))

def validate(raw,turns,candidates,blocked,trace=None):
    def unique(pairs):
        if len(dict(pairs))!=len(pairs):raise ValueError("duplicate key")
        return dict(pairs)
    def check(ok):
        if not ok:raise ValueError("invalid proposal")
    def safe(v,n):
        return isinstance(v,str) and 0<len(v.strip())<=n and len(v)<=n and not blocked(v) and not UNSAFE.search(v)
    def finite(tree):
        if isinstance(tree,dict):
            for v in tree.values():finite(v)
        elif isinstance(tree,list):
            for v in tree:finite(v)
        elif type(tree) in (int,float):check(math.isfinite(tree))
    if trace is not None:trace["stage"]="invalid_response"
    check(isinstance(raw,str) and len(raw.encode())<=30000)
    obj=json.loads(raw,object_pairs_hook=unique)
    if trace is not None and isinstance(obj,dict):
        trace["stage"]="invalid_batch"
        if isinstance(obj.get("signals"),list):trace["extracted"]=len(obj["signals"])
    finite(obj)
    check(isinstance(obj,dict) and type(obj.get("schema")) is int and obj["schema"]==1)
    check(not set(obj)-set("schema memory_proposals task_proposals work_patch style_proposal relationship_delta mood_delta signals emotions emotion_source".split()))
    sources={t["id"]:t["text"] for t in turns}
    offered={m["id"]:m for m in candidates}
    items=obj.pop("memory_proposals",None)
    tasks=obj.pop("task_proposals",[])
    check(isinstance(items,list) and isinstance(tasks,list) and len(items)+len(tasks)<=8)
    check(obj.pop("style_proposal",None) is None)
    patch=obj.pop("work_patch",[])
    check(isinstance(patch,list) and len(patch)<=3)
    for p in patch:
        check(isinstance(p,dict) and set(p)=={"source_id","quote","action"} and p["action"] in ("topic","close"))
        check(p["source_id"] in sources and safe(p["quote"],100) and p["quote"] in sources[p["source_id"]])
    if "signals" in obj:
        if trace is not None:trace["stage"]="signal_format"
        check(isinstance(obj["signals"],list) and all(isinstance(v,dict) for v in obj["signals"][:2]))
        if trace is not None:trace["stage"]="signal_limit"
        check(len(obj["signals"])<=2)
        if trace is not None:trace["stage"]="invalid_batch"
    if "relationship_delta" in obj:check(isinstance(obj["relationship_delta"],dict))
    if "emotions" in obj:check(isinstance(obj["emotions"],dict))
    obj["work_patch"]=patch
    obj["memories"]=[]
    for item in items+tasks:
        check(isinstance(item,dict))
        check(not set(item)-set("action target_id target_revision subject_actor key kind summary importance evidence status due_at valid_from valid_until".split()))
        action=item.get("action")
        check(action in ("ADD","CONFIRM","UPDATE","NOOP","DISPUTED","RETRACT","DONE","CANCEL","WAIT"))
        if action=="NOOP":continue
        check(item.get("subject_actor")=="user")
        kind=item.pop("kind",None)
        check(kind in ("fact","preference","episode","task") and (kind=="task" or action not in ("DONE","CANCEL","WAIT")))
        check(safe(item.get("key"),80) and len(item["key"].strip())>=2)
        if "summary" in item:check(item["summary"]=="" or safe(item["summary"],300))
        if "importance" in item:check(type(item["importance"]) in (int,float) and 0<=item["importance"]<=1)
        if action in ("CONFIRM","UPDATE","RETRACT","DONE","CANCEL","WAIT") or item.get("target_id"):
            target=offered.get(item.get("target_id"))
            check(target and type(item.get("target_revision")) is int and target["revision"]==item["target_revision"]
                  and target["kind"]==kind and target["key"]==item["key"].strip().casefold())
        ev=item.get("evidence")
        check(isinstance(ev,list) and 1<=len(ev)<=4)
        for e in ev:
            check(isinstance(e,dict) and set(e)=={"source_id","quote"} and e["source_id"] in sources)
            check(safe(e["quote"],500) and e["quote"] in sources[e["source_id"]])
            before=sources[e["source_id"]].split(e["quote"],1)[0]
            check(not re.search(r"(?:不|没|并非|并不|不再|没有|未|不想|不是|不要|not|never)\s*$",before,re.I))
        item["layer"]=kind
        obj["memories"].append(item)
    if trace is not None:trace["stage"]="not_committed"
    return obj

