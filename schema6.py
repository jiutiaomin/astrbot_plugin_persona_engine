"""Additive SQLite migration. All DDL runs in the caller's transaction."""
import hashlib
import json
import sqlite3
import time
from contextlib import closing

def verify(c):
    if c.execute("pragma integrity_check").fetchone()[0]!="ok" or c.execute("pragma foreign_key_check").fetchone():
        raise RuntimeError("database integrity check failed")

def snapshot(src,dest):
    with closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
        verify(dst)
        names=[r[0] for r in dst.execute("select name from sqlite_master where type='table' and name not like 'memory_fts%'")]
        counts={n:dst.execute('SELECT count(*) FROM "' + n.replace('"','""') + '"').fetchone()[0] for n in names}
        version=dst.execute("pragma user_version").fetchone()[0]
    with dest.open("rb") as f:sha=hashlib.file_digest(f,"sha256").hexdigest()
    dest.with_suffix(".manifest.json").write_text(json.dumps(dict(version=version,counts=counts,sha256=sha)),encoding="utf8")

COLUMNS={
 "scopes":["scope_revision INTEGER DEFAULT 0"],
 "turns":["event_at REAL","observed_at REAL","time_quality TEXT DEFAULT 'unknown'","batch_ref TEXT","job_id TEXT","batch_key TEXT"],
 "memories":["revision INTEGER NOT NULL DEFAULT 1","subject_actor TEXT DEFAULT 'user'","occurred_at REAL",
             "time_quality TEXT DEFAULT 'unknown'","valid_from REAL","last_confirmed_at REAL","job_id TEXT",
             "verified INTEGER DEFAULT 0","task_state TEXT","due_at REAL","review_at REAL","target_revision INTEGER"],
 "import_jobs":["status TEXT DEFAULT 'legacy_review'","manifest_hash TEXT","checkpoint INTEGER DEFAULT 0",
                "attempts INTEGER DEFAULT 0","used INTEGER DEFAULT 0","reserved INTEGER DEFAULT 0","error_code TEXT",
                "provider TEXT","successes INTEGER DEFAULT 0","snapshot TEXT","basis_revision INTEGER","stage TEXT DEFAULT 'legacy'"],
 "analysis_log":["run_id TEXT"]
}
DDL="""
CREATE TABLE IF NOT EXISTS source_events(
 scope TEXT REFERENCES scopes(id),source_id TEXT,origin TEXT,conversation_ref TEXT,event_ref TEXT,platform_message_id TEXT,
 actor TEXT NOT NULL,observed_at REAL,event_at REAL,time_quality TEXT,body_hash TEXT,privacy TEXT DEFAULT 'private',
 retention_status TEXT DEFAULT 'retained',import_job_id TEXT,PRIMARY KEY(scope,source_id),UNIQUE(scope,platform_message_id));
CREATE UNIQUE INDEX IF NOT EXISTS source_key ON source_events(scope,origin,conversation_ref,event_ref) WHERE event_ref!='';
CREATE INDEX IF NOT EXISTS source_match ON source_events(scope,body_hash,event_at);
CREATE INDEX IF NOT EXISTS queue_by_scope ON turns(scope,origin,processed,created,id);
CREATE UNIQUE INDEX IF NOT EXISTS log_once ON analysis_log(run_id);
CREATE TABLE IF NOT EXISTS jobs(
 scope TEXT REFERENCES scopes(id),batch_key TEXT,job_id TEXT,source_refs TEXT,status TEXT,attempts INTEGER DEFAULT 0,
 next_run REAL DEFAULT 0,lease_id TEXT,lease_until REAL,reserved INTEGER DEFAULT 0,actual INTEGER DEFAULT 0,error_code TEXT,
 PRIMARY KEY(scope,batch_key));
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(status,next_run);
CREATE UNIQUE INDEX IF NOT EXISTS import_scope ON import_jobs(scope,id);
CREATE TABLE IF NOT EXISTS shadow_rows(
 scope TEXT,job_id TEXT,ordinal INTEGER,digest TEXT,source_id TEXT,payload TEXT,processed INTEGER DEFAULT 0,batch_key TEXT,
 PRIMARY KEY(scope,job_id,ordinal),UNIQUE(scope,job_id,digest),FOREIGN KEY(scope,job_id) REFERENCES import_jobs(scope,id));
CREATE INDEX IF NOT EXISTS shadow_pending ON shadow_rows(scope,job_id,processed,ordinal);
CREATE INDEX IF NOT EXISTS shadow_ref ON shadow_rows(scope,job_id,source_id);
CREATE TABLE IF NOT EXISTS memory_candidates(
 scope TEXT,job_id TEXT,id TEXT,payload TEXT,state TEXT DEFAULT 'review',memory_id TEXT,revision INTEGER,reason TEXT,
 PRIMARY KEY(scope,job_id,id),FOREIGN KEY(scope,job_id) REFERENCES import_jobs(scope,id));
CREATE TABLE IF NOT EXISTS work_card(
 scope TEXT PRIMARY KEY REFERENCES scopes(id),revision INTEGER,seq INTEGER,topic TEXT,pending TEXT,updated REAL,expires REAL);
CREATE TABLE IF NOT EXISTS turn_batches(
 scope TEXT REFERENCES scopes(id),batch_id TEXT,seq INTEGER,sources TEXT,state TEXT,updated REAL,PRIMARY KEY(scope,batch_id));
CREATE TABLE IF NOT EXISTS delivery_log(
 scope TEXT,delivery_id TEXT,status TEXT,updated REAL,PRIMARY KEY(scope,delivery_id),
 FOREIGN KEY(scope,delivery_id) REFERENCES turn_batches(scope,batch_id));
CREATE TABLE IF NOT EXISTS memory_revisions(
 scope TEXT,memory_id TEXT,revision INTEGER,status TEXT,layer TEXT,changed REAL,reason TEXT,value TEXT,
 PRIMARY KEY(scope,memory_id,revision));
"""

def install_voice(c):
    # v1.5.x installations are already at schema 6. Never rerun migration
    # or reinterpret preexisting source timestamps when adding this table.
    c.execute("""CREATE TABLE IF NOT EXISTS voice_receipts(
        scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,batch_id TEXT,ordinal INTEGER,
        state TEXT,created REAL,body TEXT,PRIMARY KEY(scope,batch_id,ordinal))""")
    c.execute("CREATE INDEX IF NOT EXISTS voice_recent ON voice_receipts(scope,created)")


def migrate(c,hash_body):
    for table,columns in COLUMNS.items():
        old={r[1] for r in c.execute("pragma table_info("+table+")")}
        for col in columns:
            if col.split()[0] not in old:c.execute("ALTER TABLE "+table+" ADD COLUMN "+col)
    for sql in DDL.split(";"):
        if sql.strip():c.execute(sql)
    for row in c.execute("SELECT * FROM turns"):
        s,mid=row["scope"],row["id"]
        stamp=row["created"] if row["origin"]=="live" and 1<row["created"]<=4102444800 else None
        quality="inferred" if stamp else "unknown"
        c.execute("UPDATE turns SET observed_at=created,event_at=?,time_quality=? WHERE scope=? AND id=? AND observed_at IS NULL",(stamp,quality,s,mid))
        c.execute("""INSERT OR IGNORE INTO source_events(scope,source_id,origin,actor,observed_at,event_at,time_quality,body_hash)
                     VALUES(?,?,'legacy','user',?,?,?,?)""",(s,mid,row["created"],stamp,quality,hash_body(s,row["text"])))
    c.execute("""UPDATE memories SET verified=1,subject_actor=CASE WHEN source_id LIKE 'manual:%' THEN 'admin' ELSE 'user' END,
                 occurred_at=CASE WHEN created>1 AND created<=4102444800 THEN created END,
                 time_quality=CASE WHEN created>1 AND created<=4102444800 THEN 'inferred' ELSE 'unknown' END
                 WHERE source_id LIKE 'manual:%' OR EXISTS(SELECT 1 FROM turns t JOIN memory_evidence e
                 ON t.id=e.source_id AND e.memory_id=memories.id WHERE t.scope=memories.scope AND t.origin='live'
                 AND e.source_id=memories.source_id AND length(e.quote)>0 AND instr(t.text,e.quote)>0 AND e.quote=memories.text)""")
    c.execute("""UPDATE memories SET subject_actor='admin',verified=1,occurred_at=updated,
              time_quality='inferred' WHERE EXISTS(SELECT 1 FROM memory_edits e WHERE e.memory_id=memories.id AND e.new=memories.text)""")
    c.execute("UPDATE memories SET task_state='unknown' WHERE layer='task' AND task_state IS NULL")
    c.execute("UPDATE memory_evidence SET source_at=NULL WHERE source_at<=1")
    c.execute("INSERT OR REPLACE INTO pe_meta VALUES('migration6',?)",(str(time.time()),))
    verify(c)
    c.execute("PRAGMA user_version=6")

