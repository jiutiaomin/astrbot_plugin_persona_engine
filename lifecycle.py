"""Canonical facts and task transitions for schema 6."""
import re
import time
import uuid

if __package__:from .source_normalizer import timestamp
else:from source_normalizer import timestamp

CLOSE={"DONE":("done",r"已完成|做完|办完|完成了|搞定|办好|结束了|\b(?:done|finished|completed)\b"),
       "CANCEL":("cancelled",r"取消|不做了|不去了|放弃|\bcancell?ed\b"),
       "WAIT":("waiting",r"暂缓|推迟|等通知|先等等|\bpostponed\b"),
       "RETRACT":("retracted",r"撤回|作废|不再|不算数|收回|说错了|\bretract\b")}
CORRECTION=r"改成|改为|不是|现在|不再|更正|搬到|(?<![a-z])(?:actually|instead|now)(?![a-z])"
NEGATED=r"尚未|没有|还没|并未|未完成|不要取消|没取消|如果|假如|[?？]|\b(?:not|if)\b"

def install(c):
    # Retain legacy conflicts, never choose a winner during migration.
    if not c.execute("""SELECT 1 FROM memories WHERE active=1 AND status='current'
            AND layer IN ('fact','preference') AND verified=1 GROUP BY scope,key HAVING count(*)>1""").fetchone():
        c.execute("""CREATE UNIQUE INDEX IF NOT EXISTS canonical_key ON memories(scope,key)
            WHERE active=1 AND status='current' AND layer IN ('fact','preference') AND verified=1""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS pe_revision_insert AFTER INSERT ON memories BEGIN
        UPDATE scopes SET scope_revision=scope_revision+1 WHERE id=new.scope;
        INSERT INTO memory_revisions VALUES(new.scope,new.id,new.revision,new.status,new.layer,unixepoch(),'created',new.text);
        END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS pe_revision_update AFTER UPDATE OF
        text,status,key,protected,importance,last_confirmed_at,due_at,task_state,valid_until,valid_from ON memories
        BEGIN
        UPDATE scopes SET scope_revision=scope_revision+1 WHERE id=new.scope;
        UPDATE memories SET revision=old.revision+1,
            embedding=CASE WHEN new.active=0 OR new.text!=old.text THEN NULL ELSE new.embedding END,
            embedding_model=CASE WHEN new.active=0 OR new.text!=old.text THEN NULL ELSE new.embedding_model END
            WHERE scope=new.scope AND id=new.id;
        INSERT INTO memory_revisions VALUES(new.scope,new.id,old.revision+1,new.status,new.layer,unixepoch(),
          CASE WHEN new.text!=old.text THEN 'admin_edit' WHEN new.status!=old.status THEN new.status
          WHEN new.task_state IS NOT old.task_state THEN 'task' WHEN new.last_confirmed_at IS NOT old.last_confirmed_at THEN 'evidence'
          ELSE 'admin' END,new.text);
        END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS pe_revision_delete AFTER DELETE ON memories BEGIN
        UPDATE scopes SET scope_revision=scope_revision+1 WHERE id=old.scope;
        UPDATE memory_revisions SET value=NULL WHERE scope=old.scope AND memory_id=old.id;
        INSERT INTO memory_revisions VALUES(old.scope,old.id,old.revision+1,'deleted',old.layer,unixepoch(),'deleted',NULL);
        END""")
    c.execute("""INSERT OR IGNORE INTO memory_revisions SELECT scope,id,revision,status,layer,updated,'baseline',text FROM memories""")

def valid(r,now=None):
    now=now or time.time()
    if not r["verified"] or not r["active"] or r["status"]!="current" or not r["occurred_at"]:return False
    if r["valid_from"] and r["valid_from"]>now:return False
    if r["valid_until"] and r["valid_until"]<=now:return False
    if r["layer"]=="task":
        return (r["task_state"] in ("open","waiting") and bool(r["review_at"] and r["review_at"]>now)
                and (not r["due_at"] or r["due_at"]>now))
    return True

def expire(c,s,now):
    c.execute("""UPDATE memories SET active=0,status='expired',
        task_state=CASE WHEN layer='task' THEN 'stale' ELSE task_state END,
        valid_until=coalesce(valid_until,due_at,review_at)
        WHERE scope=? AND active=1 AND status='current' AND (valid_until<=? OR
        (layer='task' AND task_state IN ('open','waiting') AND (review_at<=? OR due_at<=?)))""",(s,now,now,now))

def transition(c,s,item,layer,key,evidence,quality,historical,now,importance,weight_origin,summary):
    src,quote,stamp=evidence[0]
    action=item.get("action","UPDATE" if item.get("replace") is True else "ADD")
    if action not in {"ADD","UPDATE","CONFIRM","DISPUTED",*CLOSE}:return None
    old=c.execute("SELECT * FROM memories WHERE scope=? AND active=1 AND status='current' AND key=?",(s,key)).fetchall()
    target=next((r for r in old if r["id"]==item.get("target_id") or item.get("replace") is True),None)
    match=next((r for r in old if r["layer"]==layer and r["text"]==quote),None)
    safe=bool(target and len(old)==1 and target["layer"]==layer and not historical
              and target["verified"] and target["subject_actor"]=="user" and not target["protected"]
              and target["revision"]==item.get("target_revision",target["revision"]) and stamp
              and target["occurred_at"] and stamp>max(target["occurred_at"],target["last_confirmed_at"] or 0)
              and (layer!="task" or valid(target,now)))
    if match and action in ("ADD","CONFIRM") and not historical and (not target or safe):
        if stamp and stamp>max(match["occurred_at"] or 0,match["last_confirmed_at"] or 0):
            c.execute("UPDATE memories SET last_confirmed_at=?,updated=? WHERE scope=? AND id=?",(stamp,now,s,match["id"]))
        return match["id"]
    def date(field):
        value=item.get(field)
        if value is None:return None
        if not isinstance(value,str) or value not in quote or not re.search(r"T\d\d:\d\d.*(?:Z|[+-]\d\d:\d\d)$",value):return None
        return timestamp(value)
    start,end,due=map(date,("valid_from","valid_until","due_at"))
    bad=any(item.get(k) is not None and not v for k,v in zip(("valid_from","valid_until","due_at"),(start,end,due)))
    if end and end<=(start or stamp or now) or due and (layer!="task" or due<=(start or stamp or now)):bad=True
    if start and (start>now or (target and start<(target["valid_from"] or 0))):bad=True
    status="current"
    parent=None
    if historical or bad or not stamp or action=="DISPUTED":
        status="disputed"
    elif action in CLOSE:
        result,pattern=CLOSE[action]
        if safe and (layer=="task" or action=="RETRACT") and re.search(pattern,quote,re.I) and not re.search(NEGATED,quote,re.I):
            waiting=action=="WAIT"
            c.execute("""UPDATE memories SET status=?,active=?,valid_until=?,task_state=?,updated=?,last_confirmed_at=?
                         WHERE scope=? AND id=? AND revision=?""",
                      ("current" if waiting else result,int(waiting),target["valid_until"] if waiting else stamp,
                       result if layer=="task" else None,now,stamp,s,target["id"],target["revision"]))
            return target["id"]
        status="disputed"
    elif action=="UPDATE":
        if safe and re.search(CORRECTION,quote,re.I) and not re.search(r"如果|假如|[?？]",quote):
            parent=target["id"]
            c.execute("""UPDATE memories SET active=0,status='superseded',valid_until=?
                         WHERE scope=? AND id=? AND revision=?""",(start or stamp,s,parent,target["revision"]))
        else:status="disputed"
    elif action=="CONFIRM":
        if not target:return None
        status="merge_pending" if safe else "disputed"
        parent=target["id"]
    elif old and layer!="episode":status="disputed"
    elif layer=="task" and re.search(r"完成了|已完成|取消了|不再|做完了",quote):status="disputed"
    mid=uuid.uuid4().hex
    task,review=None,None
    if layer=="task":
        task="open" if status=="current" else "unknown"
        review=due or ((stamp or now)+(36*3600 if re.search("今天|明天|今晚|后天",quote) else 7*86400))
    c.execute("""INSERT INTO memories(id,scope,layer,key,text,evidence,source_id,created,updated,importance,summary,status,
        active,supersedes,weight_origin,verified,occurred_at,time_quality,last_confirmed_at,valid_from,valid_until,
        task_state,due_at,review_at,target_revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?)""",
        (mid,s,layer,key,quote,quote,src,now,now,importance,summary,status,int(status=="current"),parent,weight_origin,
         stamp,quality,stamp,start or stamp,end,task,due,review,target["revision"] if target else None))
    return mid

