"""Job-local shadow tables share SQLite's transaction boundary, never the live queue."""
import json
import time
import uuid
if __package__:
    from . import jobs, schema6
    from .source_normalizer import digest
else:
    import jobs, schema6
    from source_normalizer import digest

def prepare(store,s,rows,kind,fmt,actor,summary,peer="",full=False):
    state=store.state(s)
    parts=state["label"].split(" / ")
    if len(parts)!=4 or not state["persona_id"] or state["persona_id"]!=parts[3] or digest(*parts)!=s:
        raise ValueError("unresolved role")
    platform,bot,sender,persona=parts
    if fmt=="telegram" and (actor!="user"+sender or not sender.isdecimal()):raise ValueError("wrong Telegram sender")
    if fmt in ("astrbot","mcomp") and actor!=platform+":FriendMessage:"+sender:raise ValueError("wrong UMO")
    valid=[]
    stats=dict(duplicate=0,ambiguous=0,identity=0,unknown=0,exact=0,inferred=0,characters=0,review=0)
    with store.db() as c:
        known={r[0] for r in c.execute("SELECT text FROM memories WHERE scope=?",(s,))} if fmt=="astrbot" else set()
        staged={r[0] for r in c.execute("SELECT digest FROM shadow_rows WHERE scope=?",(s,))}
        for row in rows:
            if ((fmt=="astrbot" and row["persona"]!=persona) or
                (fmt=="telegram" and (not row["conversation_ref"] or row["conversation_ref"] not in (bot,sender,peer)))):
                stats["identity"]+=1
                continue
            reason="duplicate" if row["digest"] in staged or row["text"] in known else store.duplicate(c,s,row)
            stats[row["time_quality"]]+=1
            if reason:
                stats[reason]+=1
                continue
            if row["requires_review"] and kind=="chat":
                stats["review"]+=1
                continue
            stats["characters"]+=len(row["text"])
            valid.append(row)
    summary.update(stats,eligible=len(valid),sample=min(jobs.GROUP_SIZE,len(valid)),scope_revision=state["scope_revision"])
    return valid if full else valid[:jobs.GROUP_SIZE]

def start(store,s,kind,rows,fmt,actor,manifest,provider,basis,auto=False):
    if auto:
        if (kind!="chat" or fmt!="astrbot" or len(rows)>10000 or
                any(r["origin"]!="astrbot" or r["requires_review"] for r in rows)):
            raise ValueError("invalid automatic source")
        fmt=jobs.AUTO
    if not rows or (not auto and len(rows)>jobs.GROUP_SIZE) or (kind=="chat" and not provider):raise ValueError("empty or missing provider")
    job=uuid.uuid4().hex
    dest=store.path.parent/("backup-shadow-"+job+".sqlite3")
    store.backup(dest)
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM import_jobs WHERE scope=? AND stage='shadow' AND status IN ('queued','running','paused','review')",(s,)).fetchone():raise ValueError("unfinished job")
        if any(store.duplicate(c,s,r) for r in rows):raise ValueError("preview stale")
        manual=kind=="memory"
        c.execute("""INSERT INTO import_jobs(id,scope,created,kind,accepted,duplicates,source_format,source_actor,status,manifest_hash,
                  provider,snapshot,basis_revision,stage,checkpoint) VALUES(?,?,?,?,?,0,?,?,?,?,?,?,?,'shadow',?)""",
                  (job,s,time.time(),kind,len(rows),fmt,actor,"review" if manual else "queued",manifest,provider,dest.name,basis,len(rows) if manual else 0))
        for i,row in enumerate(rows):
            ref=digest(s,job,i)
            c.execute("INSERT INTO shadow_rows(scope,job_id,ordinal,digest,source_id,payload,processed) VALUES(?,?,?,?,?,?,?)",
                      (s,job,i,row["digest"],ref,json.dumps(row),int(manual)))
            if manual:
                add(c,s,job,dict(key=row["key"],layer=row["layer"],action="DISPUTED",evidence=[dict(source_id=ref,quote=row["text"])]))
    return dict(job_id=job,accepted=len(rows),duplicates=0)

def add(c,s,job,item):
    c.execute("INSERT INTO memory_candidates(scope,job_id,id,payload) VALUES(?,?,?,?)",(s,job,uuid.uuid4().hex,json.dumps(item)))

def finish(store,s,turns,data,lease,provider,usage):
    job=turns[0]["job_id"]
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not jobs.settle(c,s,lease,provider,usage):return False
        for t in turns:
            if not c.execute("UPDATE shadow_rows SET processed=1 WHERE scope=? AND job_id=? AND source_id=? AND processed=0",(s,job,t["id"])).rowcount:raise ValueError("checkpoint")
        for item in data["memories"]:add(c,s,job,item)
        # A full run has one consent, one checkpoint stream and one atomic merge.
        j=c.execute("SELECT * FROM import_jobs WHERE scope=? AND id=?",(s,job)).fetchone()
        if j["source_format"]==jobs.AUTO and j["status"]=="review":
            state=apply(store,c,s,j,None)
            c.execute("UPDATE import_jobs SET status=? WHERE scope=? AND id=?",(state,s,job))
    return True

def inspect(store,s,job):
    with store.db() as c:
        sources={r["source_id"]:json.loads(r["payload"]) for r in c.execute("SELECT * FROM shadow_rows WHERE scope=? AND job_id=?",(s,job))}
        result=[]
        for r in c.execute("SELECT * FROM memory_candidates WHERE scope=? AND job_id=?",(s,job)):
            item=json.loads(r["payload"])
            for e in item.get("evidence",[]):
                src=sources.get(e["source_id"],{})
                e.update(event_at=src.get("created"),time_quality=src.get("time_quality"),event_ref=src.get("event_ref"))
            result.append(dict(id=r["id"],state=r["state"],reason=r["reason"],**item))
        return result

def apply(store,c,s,j,approved):
    job=j["id"]
    changed=c.execute("SELECT scope_revision FROM scopes WHERE id=?",(s,)).fetchone()[0]!=j["basis_revision"]
    refs={}
    for r in c.execute("SELECT * FROM shadow_rows WHERE scope=? AND job_id=? AND processed=1",(s,job)).fetchall():
        row=json.loads(r["payload"])
        if not store.duplicate(c,s,row):refs[r["source_id"]]=row
    mapped={}
    auto=j["source_format"]==jobs.AUTO
    candidates=[(r,json.loads(r["payload"])) for r in c.execute(
        "SELECT * FROM memory_candidates WHERE scope=? AND job_id=? AND state='review'",(s,job))]
    if auto:approved={r["id"] for r,item in candidates}
    alternatives={}
    if auto:
        # Never crown the first version of a conflicting fact just because it arrived first.
        for r,item in candidates:
            if all(e["source_id"] in refs for e in item["evidence"]):
                key=" ".join(item["key"].casefold().split())
                alternatives.setdefault(key,set()).add(item["evidence"][0]["quote"])
    known_keys=set()
    known_quotes=set()
    for m in c.execute("SELECT key,text FROM memories WHERE scope=?",(s,)):
        known_keys.add(m["key"])
        known_quotes.add(m["text"])
    for r,item in candidates:
        evidence=item["evidence"]
        if r["id"] not in approved or any(e["source_id"] not in refs for e in evidence):
            c.execute("UPDATE memory_candidates SET state='skipped',reason=? WHERE scope=? AND job_id=? AND id=?",
                      ("duplicate" if r["id"] in approved else "rejected",s,job,r["id"]))
            continue
        # A different event or another candidate can cite the same fact.
        # Do not create a second memory for an identical complete quote.
        if evidence[0]["quote"] in known_quotes:
            c.execute("UPDATE memory_candidates SET state='skipped',reason='same_quote' WHERE scope=? AND job_id=? AND id=?",(s,job,r["id"]))
            continue
        quotes=[]
        for e in evidence:
            ref=e["source_id"]
            row=refs[ref]
            if e["quote"] not in row["text"]:raise ValueError("source mismatch")
            if ref not in mapped:mapped[ref]=store.insert_source(c,s,row,job)
            quotes.append((mapped[ref],e["quote"],row["created"]))
        src,text,stamp=quotes[0]
        key=" ".join(item["key"].casefold().split())
        mid=uuid.uuid4().hex
        existing=key in known_keys or len(alternatives.get(key,()))>1
        known_keys.add(key)
        known_quotes.add(text)
        uncertain=auto and any(item.get(k) is not None for k in ("valid_from","valid_until","due_at","status"))
        # An import never mutates a live revision or silently reopens a task.
        status="disputed" if changed or existing or uncertain or item["action"]!="ADD" or item["layer"]=="task" or not stamp else "current"
        now=time.time()
        c.execute("""INSERT INTO memories(id,scope,layer,key,text,evidence,source_id,created,updated,status,active,weight_origin,
            occurred_at,time_quality,job_id,subject_actor,verified,proactive_blocked,importance,task_state)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,'import_default',?,?,?,?,1,1,?,?)""",
            (mid,s,item["layer"],key,text,text,src,now,now,status,int(status=="current"),stamp,
             refs[evidence[0]["source_id"]]["time_quality"],job,"admin" if j["kind"]=="memory" else "user",
             item.get("importance",.5),"unknown" if item["layer"]=="task" else None))
        c.executemany("INSERT OR IGNORE INTO memory_evidence VALUES(?,?,?,?)",[(mid,*q) for q in quotes])
        c.execute("UPDATE memory_candidates SET memory_id=?,revision=1,state='approved',reason=? WHERE scope=? AND job_id=? AND id=?",(mid,status,s,job,r["id"]))
    # Keep content-free replay keys even for examined rows without a candidate.
    for ref,row in refs.items():
        if ref not in mapped:c.execute("INSERT OR IGNORE INTO import_rows VALUES(?,?,?,NULL)",(s,row["digest"],job))
    c.execute("DELETE FROM shadow_rows WHERE scope=? AND job_id=?",(s,job))
    c.execute("UPDATE memory_candidates SET payload='{}' WHERE scope=? AND job_id=?",(s,job))
    return "completed"

def rollback(c,s,job):
    conflict=False
    for r in c.execute("""SELECT m.*,a.revision AS baseline FROM memory_candidates a JOIN memories m
            ON m.id=a.memory_id AND m.scope=a.scope AND m.job_id=a.job_id WHERE a.scope=? AND a.job_id=? AND a.state='approved'""",(s,job)).fetchall():
        if r["revision"]!=r["baseline"] or r["protected"] or c.execute("SELECT 1 FROM memories WHERE scope=? AND supersedes=?",(s,r["id"])).fetchone():
            conflict=True
            c.execute("UPDATE memory_candidates SET state='manual_review',reason='revision' WHERE scope=? AND job_id=? AND memory_id=?",(s,job,r["id"]))
        else:
            c.execute("DELETE FROM memories WHERE scope=? AND job_id=? AND id=?",(s,job,r["id"]))
            c.execute("UPDATE memory_candidates SET state='rolled_back' WHERE scope=? AND job_id=? AND memory_id=?",(s,job,r["id"]))
    c.execute("""DELETE FROM turns WHERE scope=? AND job_id=? AND NOT EXISTS(SELECT 1 FROM memory_evidence WHERE source_id=turns.id)""",(s,job))
    c.execute("""UPDATE source_events SET retention_status='withdrawn',body_hash=NULL WHERE scope=? AND import_job_id=?
              AND NOT EXISTS(SELECT 1 FROM memory_evidence WHERE source_id=source_events.source_id)""",(s,job))
    return "manual_review" if conflict else "rolled_back"

def control(store,s,job,action,approved=()):
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        jobs.recover(c,s,time.time())
        j=c.execute("SELECT * FROM import_jobs WHERE scope=? AND id=? AND stage='shadow'",(s,job)).fetchone()
        if not j:raise ValueError("job")
        old=j["status"]
        if action=="pause" and old in ("running","queued"):state="paused"
        elif action=="resume" and old=="paused" and j["source_format"]==jobs.AUTO and j["checkpoint"]==j["accepted"]:
            state=apply(store,c,s,j,None)
        elif action=="resume" and old=="paused" and jobs.resumable(j):
            c.execute("UPDATE jobs SET status='backoff',next_run=0 WHERE scope=? AND job_id=? AND status='paused' AND attempts<3",(s,job))
            if c.execute("SELECT 1 FROM jobs WHERE scope=? AND job_id=? AND status='paused'",(s,job)).fetchone():raise ValueError("retry exhausted")
            state="queued"
        elif action=="cancel" and old in ("paused","queued","running","review"):
            c.execute("DELETE FROM shadow_rows WHERE scope=? AND job_id=?",(s,job))
            c.execute("DELETE FROM memory_candidates WHERE scope=? AND job_id=?",(s,job))
            state="cancelled"
        elif action=="apply" and old=="review" and j["checkpoint"]==j["accepted"] and isinstance(approved,list):
            state=apply(store,c,s,j,approved)
        elif action=="rollback" and old=="completed":state=rollback(c,s,job)
        else:raise ValueError("invalid transition")
        c.execute("UPDATE import_jobs SET status=? WHERE scope=? AND id=?",(state,s,job))
        return state

