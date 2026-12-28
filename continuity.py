"""Short-lived references to user text. No bot content without a full receipt."""
import json
import re
import time
if __package__:from .source_normalizer import text_content, digest
else:from source_normalizer import text_content, digest

TTL=24*3600
END=re.compile("到此为止|不聊了|这个话题到此|换个话题|别再提|已经解决|已完成|取消计划|不用了|算了|聊点别的")
FOLLOW=re.compile("那个|这个呢|这件事|它|上次的|之前的|接着|然后呢|继续|刚才的|那怎么办|第二个")
CORRECTION=re.compile(r"改成|不再|更正|不是|现在.{0,6}(?:喜欢|改|住|叫|用)|取消|完成了|已完成|说错了|actually\b",re.I)

def recent(contexts,limit=16):
    # Local projection ONLY. Never publish a shortened host history as a rebase.
    rows=contexts if isinstance(contexts,list) else []
    start=len(rows)
    n=0
    for i in range(start-1,-1,-1):
        r=rows[i]
        if isinstance(r,dict) and r.get("role")=="user" and not r.get("_turn_continuation"):
            n+=1
            start=i
            if n>=limit-1:break
    return rows[start:]

def clean(rows,blocked):
    texts=[]
    for r in rows:
        if not isinstance(r,dict) or r.get("role")!="user" or r.get("_turn_continuation") or r.get("_no_save"):continue
        body=text_content(r.get("content"))
        if body and not blocked(body):texts.append(body)
    return texts

def read(c,s,now):
    row=c.execute("SELECT * FROM work_card WHERE scope=? AND expires>?",(s,now)).fetchone()
    if not row:return {}
    topic=json.loads(row["topic"])
    pending=[p for p in json.loads(row["pending"]) if p["until"]>now]
    if topic and topic["until"]<=now:topic=None
    return dict(seq=row["seq"],revision=row["revision"],topic=topic,pending=pending,expires=row["expires"])

def snapshot(store,s,now=None):
    with store.db() as c:return read(c,s,now or time.time())

def inbound(c,s,src,text,now,seq,quiet):
    old=c.execute("SELECT * FROM work_card WHERE scope=?",(s,)).fetchone()
    if old and (old["updated"]>now or (seq and old["seq"]>=seq)):return
    card=read(c,s,now)
    topic=card.get("topic")
    pending=card.get("pending",[])
    entry=dict(source=src,text=text,until=now+TTL)
    if END.search(text) or CORRECTION.search(text):
        topic=None
        pending=[]
    if not END.search(text) and not quiet and len(text)<=100:
        if not FOLLOW.search(text):topic=entry
        if re.search(r"[?？]|怎么|能否|帮我|记得提醒|待会|稍后|下次|计划|明天",text):
            pending=(pending+[entry])[-3:]
    seq=seq or (old["seq"]+1 if old else 1)
    c.execute("INSERT OR REPLACE INTO work_card VALUES(?,?,?,?,?,?,?)",
              (s,(old["revision"]+1 if old else 1),seq,json.dumps(topic),json.dumps(pending),now,now+TTL))

def batch(store,s,ids,seq,state):
    now=time.time()
    bid=digest(s,ids)
    with store.db() as c:
        c.execute("INSERT OR IGNORE INTO turn_batches VALUES(?,?,?,?,?,?)",(s,bid,seq,json.dumps(ids),state,now))
        c.executemany("UPDATE turns SET batch_ref=? WHERE scope=? AND id=?",[(bid,s,i) for i in ids])
        c.execute("INSERT OR IGNORE INTO delivery_log VALUES(?,?,?,?)",(s,bid,"silent" if state=="silent" else "uncertain",now))
    return bid

def delivery(store,s,bid,status):
    if not bid or status not in ("generated","sent_any","uncertain","failed"):return
    with store.db() as c:
        now=time.time()
        if not c.execute("UPDATE delivery_log SET status=?,updated=? WHERE scope=? AND delivery_id=? AND status NOT IN ('sent_any','failed')",
                         (status,now,s,bid)).rowcount:return
        c.execute("UPDATE turn_batches SET state=?,updated=? WHERE scope=? AND batch_id=?",(status,now,s,bid))
        # sent_any is weak evidence only. Do not mark a promise or question fulfilled.

def compact(card,history,latest):
    if not card:return {}
    out={}
    def render(item):
        if not item or item["text"] in history or item["text"]==latest:return None
        return {"source":item["source"],"user":item["text"]}
    topic=render(card["topic"])
    if topic:out["topic"]=topic
    for p in reversed(card["pending"]):
        q=render(p)
        if q and q!=topic:
            out.setdefault("possible_followups",[]).append(q)
            if len(json.dumps(out,ensure_ascii=False))>760:out["possible_followups"].pop()
    return out

def invalidate(c,s,ids):
    card=read(c,s,time.time())
    if not card:return
    topic=card["topic"]
    if topic and topic["source"] in ids:topic=None
    pending=[p for p in card["pending"] if p["source"] not in ids]
    c.execute("UPDATE work_card SET topic=?,pending=?,revision=revision+1 WHERE scope=?",
              (json.dumps(topic),json.dumps(pending),s))


def patch(c,s,patches,revision,live,now):
    """Only refine the current subject with verbatim text at the same revision."""
    if not patches or not revision:return
    card=read(c,s,now)
    if not card or card["revision"]!=revision:return
    topic=card["topic"]
    if not topic:return
    for p in patches:
        ref=p["source_id"]
        if ref!=topic["source"] or ref not in live or p["quote"] not in live[ref]["text"]:continue
        if p["action"]=="topic":
            topic["text"]=p["quote"]
            c.execute("UPDATE work_card SET topic=?,revision=revision+1 WHERE scope=? AND revision=?",
                      (json.dumps(topic),s,revision))
        elif p["action"]=="close" and END.search(p["quote"]):invalidate(c,s,{ref})
