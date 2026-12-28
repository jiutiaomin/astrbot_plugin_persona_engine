"""Persistent bounded analysis queue. One lease per immutable set of sources."""
import json
import time
import uuid

if __package__:from .source_normalizer import digest
else:from source_normalizer import digest
if __package__:from . import growth_trace
else:import growth_trace

TOKEN_LIMIT=20000
CALL_LIMIT=8
BATCH_LIMIT=5
GROUP_SIZE=50
AUTO="astrbot_auto"

def limits(count,auto):
    groups=(count+GROUP_SIZE-1)//GROUP_SIZE if auto else 1
    return dict(groups=groups,call_limit=groups*CALL_LIMIT,batch_limit=groups*BATCH_LIMIT,
                token_limit=groups*TOKEN_LIMIT)

def job_limits(job):
    return limits(job["accepted"],job["source_format"]==AUTO)

def resumable(job):
    cap=job_limits(job)
    return (not job["reserved"] and job["attempts"]<cap["call_limit"]
            and job["used"]<cap["token_limit"] and job["successes"]<cap["batch_limit"]
            and job["error_code"] not in ("quota","interrupted","unknown_usage","timeout","unknown"))


def counts(usage):
    pair=(getattr(usage,"input",None),getattr(usage,"output",None))
    if any(type(n) is not int or n<=0 or n>10**9 for n in pair):return None
    return pair

def failure(exc):
    code=getattr(exc,"status_code",None) or getattr(getattr(exc,"response",None),"status_code",None)
    if code in (400,401,403,404) or "401" in str(exc):return "config"
    if code==429 or "429" in str(exc):return "rate"
    if isinstance(exc,TimeoutError):return "timeout"
    if isinstance(exc,(ValueError,TypeError,KeyError,OverflowError)):return "invalid"
    return "unknown"

def recover(c,s,now):
    for r in c.execute("SELECT * FROM jobs WHERE scope=? AND status='running' AND lease_until<=?",(s,now)).fetchall():
        # A stale lease might already have spent money. Do not replay it.
        settle(c,s,r["lease_id"],"",None,"interrupted",now)

def pending(store,s,shadow=False,now=None):
    now=now or time.time()
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        recover(c,s,now)
        if shadow:
            job=c.execute("SELECT * FROM import_jobs WHERE scope=? AND stage='shadow' AND status IN ('queued','running') ORDER BY created LIMIT 1",(s,)).fetchone()
            if not job:return []
            if job["reserved"]:return []
            # A leased or sleeping head must never be overtaken by a new batch.
            # Read the prefix before filtering on readiness, including after a restart.
            rows=c.execute("""SELECT t.*,j.status AS run_state,j.next_run FROM shadow_rows t
                LEFT JOIN jobs j ON j.scope=t.scope AND j.batch_key=t.batch_key
                WHERE t.scope=? AND t.job_id=? AND t.processed=0 ORDER BY t.ordinal LIMIT 12""",
                (s,job["id"])).fetchall()
            if rows and rows[0]["batch_key"] and (rows[0]["run_state"]!="backoff" or rows[0]["next_run"]>now):
                return []
        else:
            rows=c.execute("""SELECT t.* FROM turns t LEFT JOIN jobs j ON j.scope=t.scope AND j.batch_key=t.batch_key
                 WHERE t.scope=? AND t.origin='live' AND t.processed=0 AND
                 (t.batch_key IS NULL OR (j.status='backoff' AND j.next_run<=?))
                 ORDER BY created,t.rowid LIMIT 12""",(s,now)).fetchall()
        out=[]
        for r in rows:
            if r["batch_key"]!=rows[0]["batch_key"]:continue
            if shadow:
                if r["ordinal"]//GROUP_SIZE!=rows[0]["ordinal"]//GROUP_SIZE:break
                item=json.loads(r["payload"])
                out.append(dict(item,id=r["source_id"],event_at=item["created"],origin="import",job_id=job["id"],
                                provider=job["provider"],batch_key=r["batch_key"]))
            else:out.append(dict(r))
        return out

def claim(store,s,turns,reserve,now=None):
    now=now or time.time()
    refs=[t["id"] for t in turns]
    jid=turns[0].get("job_id")
    key=digest(s,jid,refs)
    lease=uuid.uuid4().hex
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        prev=c.execute("SELECT * FROM jobs WHERE scope=? AND batch_key=?",(s,key)).fetchone()
        if prev and (prev["status"]!="backoff" or prev["next_run"]>now or prev["attempts"]>=3):return None
        if jid:
            job=c.execute("SELECT * FROM import_jobs WHERE scope=? AND id=? AND status IN ('queued','running')",(s,jid)).fetchone()
            if not job or job["reserved"]:return None
            cap=job_limits(job)
            if job["attempts"]>=cap["call_limit"] or job["successes"]>=cap["batch_limit"] or job["used"]+reserve>cap["token_limit"]:
                c.execute("UPDATE import_jobs SET status='paused',error_code='quota' WHERE scope=? AND id=?",(s,jid))
                return None
            c.execute("UPDATE import_jobs SET status='running',attempts=attempts+1,reserved=? WHERE scope=? AND id=?",(reserve,s,jid))
        for ref in refs:
            if jid:
                cur=c.execute("UPDATE shadow_rows SET batch_key=? WHERE scope=? AND job_id=? AND source_id=? AND processed=0 AND (batch_key IS NULL OR batch_key=?)",(key,s,jid,ref,key))
            else:
                cur=c.execute("UPDATE turns SET batch_key=? WHERE scope=? AND id=? AND processed=0 AND (batch_key IS NULL OR batch_key=?)",(key,s,ref,key))
            if cur.rowcount!=1:raise ValueError("stale batch")
        c.execute("""INSERT INTO jobs(scope,batch_key,job_id,source_refs,status,attempts,lease_id,lease_until,reserved)
                     VALUES(?,?,?,?,'running',1,?,?,?) ON CONFLICT(scope,batch_key) DO UPDATE SET
                     status='running',attempts=attempts+1,lease_id=excluded.lease_id,lease_until=excluded.lease_until,reserved=excluded.reserved""",
                  (s,key,jid,json.dumps(refs),lease,now+90,reserve))
        return lease

def settle(c,s,lease,provider,usage,error=None,now=None,trace=None):
    now=now or time.time()
    r=c.execute("SELECT * FROM jobs WHERE scope=? AND lease_id=? AND status='running'",(s,lease)).fetchone()
    if not r:return False
    jid=r["job_id"]
    job=c.execute("SELECT * FROM import_jobs WHERE scope=? AND id=?",(s,jid)).fetchone() if jid else None
    if jid and not usage:error="unknown_usage" if not error or error=="invalid" else error
    paused=job and job["status"]=="paused"
    if r["lease_until"]<=now:error="interrupted"
    spent=sum(usage or ())
    if job and job["used"]+spent>job_limits(job)["token_limit"]:error="quota"
    if job and job["status"] not in ("running","paused"):error="stopped"
    retry=error in ("invalid","rate","timeout") and r["attempts"]<3 and (not jid or usage)
    status="completed" if not error else "backoff" if retry else "paused"
    if not jid:
        if trace is None:trace={}
        trace["attempt"]=r["attempts"]
        if error:
            reason=error if error in ("interrupted","timeout","config","rate") else trace.get("stage","invalid_batch" if error=="invalid" else "unknown")
            growth_trace.record(c,s,now,len(json.loads(r["source_refs"])),trace,reason,
                                failed=True,retry=status=="backoff")
    c.execute("INSERT INTO analysis_log(scope,created,provider,input,output,kind,status,run_id) VALUES(?,?,?,?,?,?,?,?)",
              (s,now,provider,*(usage or (None,None)),"shadow" if jid else "analysis",error or ("reported" if usage else "unknown"),lease))
    c.execute("UPDATE jobs SET status=?,next_run=?,reserved=0,actual=actual+?,error_code=? WHERE scope=? AND lease_id=?",
              (status,now+15*2**(r["attempts"]-1),spent,error,s,lease))
    if job:
        n=len(json.loads(r["source_refs"])) if not error else 0
        state="review" if job["checkpoint"]+n==job["accepted"] else "paused" if paused or status=="paused" else "queued"
        if paused and job["source_format"]==AUTO:state="paused"
        if error=="stopped":state=job["status"]
        c.execute("""UPDATE import_jobs SET status=?,reserved=0,used=used+?,checkpoint=checkpoint+?,successes=successes+?,error_code=?
                     WHERE scope=? AND id=?""",(state,spent,n,int(not error),error,s,jid))
    return not error

def fail(store,s,lease,provider,usage,error,trace=None):
    with store.db() as c:
        c.execute("BEGIN IMMEDIATE")
        settle(c,s,lease,provider,usage,error,trace=trace)


def ready(store):
    now=time.time()
    with store.db() as c:
        return [r[0] for r in c.execute("""SELECT DISTINCT scope FROM jobs WHERE job_id IS NULL
            AND ((status='backoff' AND next_run<=?) OR (status='running' AND lease_until<=?))""",(now,now))]

def resume_live(store,s,key):
    with store.db() as c:
        return bool(c.execute("""UPDATE jobs SET status='backoff',next_run=0
            WHERE scope=? AND batch_key=? AND job_id IS NULL AND status='paused' AND attempts<3""",(s,key)).rowcount)

def skip_greetings(store,s,turns):
    with store.db() as c:
        c.executemany("UPDATE turns SET processed=1 WHERE scope=? AND id=? AND batch_key IS NULL AND origin='live' AND text=?",
                      [(s,t["id"],t["text"]) for t in turns])
