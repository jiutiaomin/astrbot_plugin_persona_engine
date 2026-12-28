"""Storage, retrieval and state machine; independent of AstrBot."""
import asyncio, datetime as dt, hashlib, json, math, re, sqlite3, time, uuid
from pathlib import Path
if __package__:from . import evolution as evo
else:import evolution as evo
if __package__:from . import growth_trace
else:import growth_trace
if __package__:
    from . import lifecycle,continuity,prompt_assembler,schema6,jobs,source_normalizer as srcnorm
else:
    import lifecycle,continuity,prompt_assembler,schema6,jobs,source_normalizer as srcnorm
from collections import Counter
from contextlib import contextmanager

def norm(s): return re.sub(r"\s+"," ",s.casefold()).strip()
def scope_id(*parts): return hashlib.sha256(json.dumps(parts,ensure_ascii=False).encode()).hexdigest()
def urgent(text):
    return bool(re.search(r"自杀|自残|轻生|伤害自己|不想活|救命|急救|紧急求助|suicid|self.harm|kill myself|emergency|overdose",text,re.I))
def sensitive(text):
    return bool(re.search(r"密码|口令|验证码|密钥|api.?key|password|token[:=]|身份证|银行卡|私钥",text,re.I))
def quiet(q):
    return bool(re.fullmatch(r"(?:小鱼[，, ]*)?(?:你好|早安|早上好|晚安|再见|嗨|在吗|嗯+|好[呀啊的吧]?|哈+|谢谢|ok|hello|hi)[啊呀哦啦呢~～！!？?。， ]*",norm(q)))
def anchors(q):
    chunks=re.findall(r"[a-z0-9]+|[一-鿿]+",norm(q))
    stop=set("我喜 你喜 你是 你好 记得 得我 欢什 还记 你还 我今 想起 最近 怎么 天怎 什么 怎么 今天 这个 那个 记得 是吗 你还 我的 你的 我们 之前 最近 现在 一下 有没有 喜欢 以前 时候 怎么样".split())
    return {t for w in chunks for t in ([w] if w.isascii() or len(w)==1 else [w[i:i+2] for i in range(len(w)-1)]) if t not in stop and t not in "我你他了的好吗是呢啊"}
def terms(s):
    words=re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+",norm(s))
    return Counter(t for w in words for t in ([w] if not re.search(r"[\u3400-\u9fff]",w) else list(w)+[w[i:i+2] for i in range(len(w)-1)]))
def lexical(a,b):
    x,y=terms(a),terms(b); return sum((x&y).values())/max(1,sum(x.values()))
def cosine(a,b):
    if not a or not b or len(a)!=len(b): return 0
    return sum(x*y for x,y in zip(a,b))/max(1e-12,math.sqrt(sum(x*x for x in a)*sum(y*y for y in b)))
def finite_vector(v): return isinstance(v,list) and 0<len(v)<=8192 and all(isinstance(x,(int,float)) and math.isfinite(x) for x in v)
def parse_analysis(raw):
    if not isinstance(raw,str) or len(raw)>30000: raise ValueError("invalid analysis")
    raw=raw.strip()
    if raw.startswith("```"):
        raw=re.sub(r"^```(?:json)?\s*|\s*```$","",raw)
    data=json.loads(raw)
    if not isinstance(data,dict): raise ValueError("analysis must be object")
    return data

class Store:
    def __init__(self,path):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.execute("pragma journal_mode=WAL")
            version=c.execute("pragma user_version").fetchone()[0]
            self.previous_version=version
            if version>6: raise RuntimeError("newer DB version; refusing downgrade")
            if 0<version<6:
                schema6.snapshot(c,self.path.parent/f"backup-pre-v{version+1}-{time.time_ns()}.sqlite3")
            c.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS scopes(id TEXT PRIMARY KEY,label TEXT NOT NULL,last_at REAL DEFAULT 0,
              turns INTEGER DEFAULT 0,affection REAL DEFAULT 0,familiarity REAL DEFAULT 0,trust REAL DEFAULT 0,
              rapport REAL DEFAULT 0,mood REAL DEFAULT 0,mood_at REAL DEFAULT 0,growth TEXT DEFAULT '',open_topic TEXT DEFAULT '',
              model TEXT DEFAULT '',tokens_in INTEGER DEFAULT 0,tokens_out INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS turns(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              text TEXT NOT NULL,created REAL NOT NULL,processed INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              layer TEXT NOT NULL,key TEXT NOT NULL,text TEXT NOT NULL,evidence TEXT NOT NULL,source_id TEXT NOT NULL,
              created REAL NOT NULL,updated REAL NOT NULL,importance REAL DEFAULT .5,hits INTEGER DEFAULT 0,
              active INTEGER DEFAULT 1,embedding TEXT,embedding_model TEXT);
            CREATE INDEX IF NOT EXISTS mem_scope ON memories(scope,active,updated);
            CREATE INDEX IF NOT EXISTS turn_scope ON turns(scope,processed,created);
            CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              created REAL,old TEXT,new TEXT,reason TEXT);
            """)
            if version<2:
                columns={r[1] for r in c.execute("PRAGMA table_info(memories)")}
                for col,typ in (("summary","TEXT DEFAULT ''"),("status","TEXT DEFAULT 'current'"),("supersedes","TEXT"),("valid_until","REAL"),("protected","INTEGER DEFAULT 0")):
                    if col not in columns:c.execute(f"ALTER TABLE memories ADD COLUMN {col} {typ}")
                c.execute("UPDATE memories SET status=CASE WHEN active=1 THEN 'current' ELSE 'archived' END")
                c.execute("""CREATE TABLE IF NOT EXISTS memory_evidence(memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
                  source_id TEXT, quote TEXT, source_at REAL, PRIMARY KEY(memory_id,source_id,quote))""")
                c.execute("""INSERT OR IGNORE INTO memory_evidence SELECT m.id,m.source_id,m.evidence,
                  COALESCE(t.created,m.created) FROM memories m LEFT JOIN turns t ON t.id=m.source_id AND t.scope=m.scope""")
                c.execute("""CREATE TABLE IF NOT EXISTS memory_edits(id INTEGER PRIMARY KEY, memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
                  created REAL, old TEXT, new TEXT, reason TEXT)""")
                c.execute("""CREATE TABLE IF NOT EXISTS analysis_log(id INTEGER PRIMARY KEY, scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                  created REAL, provider TEXT, input INTEGER, output INTEGER, kind TEXT, status TEXT)""")
                c.execute("""CREATE TABLE IF NOT EXISTS dream_log(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                  created REAL, archived INTEGER, purged INTEGER)""")
                c.execute("PRAGMA user_version=2")
            if version<3:
                cols={r[1] for r in c.execute("PRAGMA table_info(turns)")}
                if "origin" not in cols:c.execute("ALTER TABLE turns ADD COLUMN origin TEXT DEFAULT 'live'")
                if "import_order" not in cols:c.execute("ALTER TABLE turns ADD COLUMN import_order INTEGER DEFAULT 0")
                cols={r[1] for r in c.execute("PRAGMA table_info(scopes)")}
                for col,typ in (("persona_id","TEXT DEFAULT ''"),("state_options","TEXT DEFAULT '{}'")):
                    if col not in cols:c.execute(f"ALTER TABLE scopes ADD COLUMN {col} {typ}")
                c.execute("CREATE TABLE IF NOT EXISTS import_jobs(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id),created REAL,kind TEXT,accepted INTEGER,duplicates INTEGER,source_format TEXT DEFAULT '',source_actor TEXT DEFAULT '')")
                c.execute("CREATE TABLE IF NOT EXISTS import_rows(scope TEXT REFERENCES scopes(id),digest TEXT,job_id TEXT REFERENCES import_jobs(id),turn_id TEXT,PRIMARY KEY(scope,digest))")
                c.execute("CREATE TABLE IF NOT EXISTS persona_bindings(scope TEXT PRIMARY KEY REFERENCES scopes(id),persona_id TEXT UNIQUE,autosync INTEGER DEFAULT 0,last_hash TEXT DEFAULT '')")
                c.execute("CREATE TABLE IF NOT EXISTS persona_versions(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id),persona_id TEXT,created REAL,old TEXT,new TEXT,reason TEXT)")
                c.execute("PRAGMA user_version=3")
            if version<4:
                cols={r[1] for r in c.execute("PRAGMA table_info(memories)")}
                if "weight_origin" not in cols:c.execute("ALTER TABLE memories ADD COLUMN weight_origin TEXT DEFAULT 'legacy'")
                if "proactive_blocked" not in cols:c.execute("ALTER TABLE memories ADD COLUMN proactive_blocked INTEGER DEFAULT 0")
                c.execute("""CREATE TABLE IF NOT EXISTS proactive_scopes(
                    scope TEXT PRIMARY KEY REFERENCES scopes(id) ON DELETE CASCADE, umo TEXT NOT NULL,
                    platform TEXT NOT NULL, bot TEXT NOT NULL, sender TEXT NOT NULL, persona TEXT NOT NULL,
                    settings TEXT NOT NULL DEFAULT '{}', enabled INTEGER NOT NULL DEFAULT 0,
                    last_inbound REAL NOT NULL, inbound_seq INTEGER NOT NULL DEFAULT 1,
                    next_check REAL NOT NULL DEFAULT 0, last_sent REAL NOT NULL DEFAULT 0,
                    unanswered INTEGER NOT NULL DEFAULT 0, sleep_pause INTEGER NOT NULL DEFAULT 0,
                    reservation TEXT, reservation_until REAL NOT NULL DEFAULT 0,
                    last_question TEXT DEFAULT '', question_at REAL DEFAULT 0, question_seq INTEGER DEFAULT 0)""")
                c.execute("""CREATE TABLE IF NOT EXISTS proactive_log(
                    id INTEGER PRIMARY KEY, scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                    created REAL NOT NULL, status TEXT NOT NULL, memory_id TEXT)""")
                c.execute("CREATE INDEX IF NOT EXISTS proactive_log_scope ON proactive_log(scope,created)")
                c.execute("CREATE TABLE IF NOT EXISTS pe_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
                if version in (1,2,3):c.execute("INSERT OR REPLACE INTO pe_meta VALUES('merge_migration','pending')")
                c.execute("PRAGMA user_version=4")
            c.execute("CREATE TABLE IF NOT EXISTS pe_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            if version<5:
                c.execute("CREATE TABLE IF NOT EXISTS development(scope TEXT PRIMARY KEY REFERENCES scopes(id) ON DELETE CASCADE,payload TEXT NOT NULL)")
                c.execute("PRAGMA user_version=5")
            if version<6:
                schema6.migrate(c,scope_id)
                # Never enqueue legacy machine additions or sensitive text after upgrade.
                for r in c.execute("SELECT id,scope,text FROM turns WHERE processed=0 AND origin='live'").fetchall():
                    if sensitive(r["text"]) or urgent(r["text"]) or srcnorm.UNSAFE.search(r["text"]) or r["text"].startswith("Sticker:"):
                        c.execute("UPDATE turns SET processed=2 WHERE scope=? AND id=?",(r["scope"],r["id"]))
            schema6.install_voice(c)
            lifecycle.install(c)
            growth_trace.install(c)
            self.merge_migration_pending=bool(c.execute("SELECT 1 FROM pe_meta WHERE key='merge_migration' AND value='pending'").fetchone())
            # Optional FTS5. Older Windows SQLite builds still use Unicode keyword scoring.
            try:
                c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(mid UNINDEXED,scope UNINDEXED,body,tokenize='trigram')")
                c.execute("DELETE FROM memory_fts")
                c.execute("INSERT INTO memory_fts SELECT id,scope,text||' '||key||' '||summary FROM memories WHERE verified=1 AND active=1 AND status='current'")
                for name,event,body in (
                 ("pe_fts_insert","INSERT","INSERT INTO memory_fts SELECT new.id,new.scope,new.text||' '||new.key||' '||new.summary WHERE new.verified=1 AND new.active=1 AND new.status='current';"),
                 ("pe_fts_delete","DELETE","DELETE FROM memory_fts WHERE mid=old.id;"),
                 ("pe_fts_update","UPDATE OF text,key,summary,active,status,verified","DELETE FROM memory_fts WHERE mid=old.id; INSERT INTO memory_fts SELECT new.id,new.scope,new.text||' '||new.key||' '||new.summary WHERE new.verified=1 AND new.active=1 AND new.status='current';")):
                    c.execute("DROP TRIGGER IF EXISTS "+name)
                    c.execute(f"CREATE TRIGGER IF NOT EXISTS {name} AFTER {event} ON memories BEGIN {body} END")
                self.fts=True
            except sqlite3.OperationalError:
                self.fts=False
                for name in ("pe_fts_insert","pe_fts_delete","pe_fts_update"):c.execute("DROP TRIGGER IF EXISTS "+name)
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=5);c.row_factory=sqlite3.Row
        c.execute("pragma foreign_keys=ON");c.execute("pragma secure_delete=ON")
        try:
            with c: yield c
        finally:c.close()
    def clear_merge_migration(self):
        with self.db() as c:c.execute("DELETE FROM pe_meta WHERE key='merge_migration'")
        self.merge_migration_pending=False
    def ensure(self,s,label,persona_id=""):
        with self.db() as c:
            c.execute("INSERT OR IGNORE INTO scopes(id,label,persona_id) VALUES(?,?,?)",(s,label,persona_id))
            if persona_id:c.execute("UPDATE scopes SET persona_id=? WHERE id=? AND persona_id=''",(persona_id,s))
    def record(self,s,mid,text,model,now=None,platform_id=None,event_at=None,seq=None,card=False):
        now=now or time.time()
        if not isinstance(text,str) or len(text)>4000 or not text.strip() or sensitive(text) or urgent(text) or srcnorm.UNSAFE.search(text) or srcnorm.REMINDER.search(text):return False
        stamp=srcnorm.timestamp(event_at)
        quality="exact" if stamp else "inferred"
        stamp=stamp or now
        with self.db() as c:
            cur=c.execute("""INSERT OR IGNORE INTO source_events(scope,source_id,origin,actor,observed_at,event_at,time_quality,body_hash,platform_message_id)
                             VALUES(?,?,'live','user',?,?,?,?,?)""",(s,mid,now,stamp,quality,scope_id(s,text),platform_id))
            if not cur.rowcount:return False
            c.execute("INSERT INTO turns(id,scope,text,created,event_at,observed_at,time_quality) VALUES(?,?,?,?,?,?,?)",(mid,s,text,now,stamp,now,quality))
            c.execute("UPDATE scopes SET turns=turns+1,last_at=max(last_at,?),model=coalesce(nullif(?,''),model) WHERE id=?",(now,model,s))
            if card:continuity.inbound(c,s,mid,text,now,seq,quiet(text))
            return True
    def state(self,s):
        with self.db() as c:
            r=c.execute("SELECT * FROM scopes WHERE id=?",(s,)).fetchone();return dict(r) if r else None
    def scopes(self):
        with self.db() as c:return [dict(r) for r in c.execute("SELECT * FROM scopes ORDER BY last_at DESC")]
    def pending(self,s,limit=12,import_only=False):
        with self.db() as c:
            origin=("import",) if import_only else c.execute("SELECT origin FROM turns WHERE scope=? AND processed=0 ORDER BY CASE WHEN origin='live' THEN 0 ELSE 1 END,created LIMIT 1",(s,)).fetchone()
            return [dict(r) for r in c.execute("SELECT * FROM turns WHERE scope=? AND processed=0 AND origin=? ORDER BY created,import_order LIMIT ?",(s,origin[0],limit))] if origin else []
    def import_pending_scopes(self):
        with self.db() as c:return [r[0] for r in c.execute("SELECT DISTINCT scope FROM import_jobs WHERE stage='shadow' AND status IN ('queued','running')")]
    @staticmethod
    def duplicate(c,s,row):
        platform=row.get("platform_message_id")
        if c.execute("SELECT 1 FROM import_rows WHERE scope=? AND digest=?",(s,row["digest"])).fetchone():return "duplicate"
        if platform and c.execute("SELECT 1 FROM source_events WHERE scope=? AND (source_id=? OR platform_message_id=?)",(s,scope_id(s,platform),platform)).fetchone():return "duplicate"
        if row.get("origin")=="astrbot" and row.get("event_ref"):
            if c.execute("""SELECT 1 FROM source_events WHERE scope=? AND origin='astrbot'
                    AND conversation_ref=? AND event_ref=?""",(s,row["conversation_ref"],row["event_ref"])).fetchone():return "duplicate"
            # The host may have merged several Telegram messages into one turn.
            parts=[t.strip() for t in row["text"].splitlines() if t.strip()]
            if 1<len(parts)<=128 and row["created"]:
                for part in parts:
                    if c.execute("""SELECT 1 FROM source_events WHERE scope=? AND body_hash=?
                            AND event_at BETWEEN ? AND ?""",(s,scope_id(s,part),row["created"]-120,row["created"]+120)).fetchone():
                        return "ambiguous"
        if row["created"] and c.execute("""SELECT 1 FROM source_events WHERE scope=? AND body_hash=? AND event_at BETWEEN ? AND ?
                AND (? IS NULL OR platform_message_id IS NULL)""",(s,scope_id(s,row["text"]),row["created"]-120,row["created"]+120,platform)).fetchone():return "ambiguous"
        return ""
    def insert_source(self,c,s,row,job,processed=1):
        mid="import:"+scope_id(s,"import",row["digest"])
        stamp=row["created"];now=time.time()
        actor="admin" if row["layer"] else "user"
        sid="archive:"+mid if row["layer"] else mid
        c.execute("""INSERT INTO source_events(scope,source_id,origin,conversation_ref,event_ref,platform_message_id,actor,
          observed_at,event_at,time_quality,body_hash,import_job_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
          (s,sid,row["origin"],row["conversation_ref"],row["event_ref"],row["platform_message_id"],actor,now,stamp,row["time_quality"],scope_id(s,row["text"]),job))
        if actor=="user":
            c.execute("""INSERT INTO turns(id,scope,text,created,origin,import_order,event_at,observed_at,time_quality,job_id,processed)
                         VALUES(?,?,?,?,'import',?,?,?,?,?,?)""",(mid,s,row["text"],now,row["order"],stamp,now,row["time_quality"],job,processed))
        c.execute("INSERT INTO import_rows VALUES(?,?,?,?)",(s,row["digest"],job,mid if actor=="user" else None))
        return sid
    def import_rows(self,s,kind,rows,source_format="",source_actor=""):
        # Local compatibility API. No automatic model queue for unverified legacy rows.
        now=time.time();job=uuid.uuid4().hex;accepted=duplicates=0
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT INTO import_jobs(id,scope,created,kind,accepted,duplicates,source_format,source_actor) VALUES(?,?,?,?,0,0,?,?)",(job,s,now,kind,source_format[:32],source_actor[:255]))
            for row in rows:
                if self.duplicate(c,s,row)=="duplicate":duplicates+=1;continue
                src=self.insert_source(c,s,row,job,0)
                if kind=="memory":
                    mid=uuid.uuid4().hex
                    c.execute("""INSERT INTO memories(id,scope,layer,key,text,evidence,source_id,created,updated,status,active,weight_origin,occurred_at,time_quality,job_id,subject_actor)
                                 VALUES(?,?,?,?,?,?,?,?,?,'disputed',0,'import_default',?,?,?,'admin')""",
                                 (mid,s,row["layer"],norm(row["key"]),row["text"],row["text"],src,now,now,row["created"],row["time_quality"],job))
                    c.execute("INSERT INTO memory_evidence VALUES(?,?,?,?)",(mid,src,row["text"],row["created"]))
                accepted+=1
            c.execute("UPDATE import_jobs SET accepted=?,duplicates=? WHERE id=?",(accepted,duplicates,job))
        return {"job_id":job,"accepted":accepted,"duplicates":duplicates}
    def import_summary(self,s):
        with self.db() as c:
            rows=c.execute("""SELECT j.*, (SELECT count(*) FROM import_rows r JOIN turns t ON t.id=r.turn_id
                WHERE r.job_id=j.id AND t.processed=0) pending
                FROM import_jobs j WHERE j.scope=? ORDER BY j.created DESC LIMIT 50""",(s,)).fetchall()
            result=[]
            for r in rows:
                auto=r["source_format"]==jobs.AUTO
                j=dict(r,auto=auto,**jobs.job_limits(r))
                if auto:
                    j.update(c.execute("""SELECT count(*) FILTER (WHERE state='approved' AND reason='current') AS imported,
                        count(*) FILTER (WHERE state='approved' AND reason='disputed') AS disputed,
                        count(*) FILTER (WHERE state='skipped') AS skipped
                        FROM memory_candidates WHERE scope=? AND job_id=?""",(s,r["id"])).fetchone())
                    j["group"]=min(j["groups"],j["checkpoint"]//jobs.GROUP_SIZE+1)
                    j["can_resume"]=jobs.resumable(r) or r["checkpoint"]==r["accepted"]
                result.append(j)
            return result
    def state_options(self,s):
        state=self.state(s)
        try:return json.loads(state["state_options"]) if state else {}
        except (ValueError,TypeError):return {}
    def set_state(self,s,values,options):
        limits={"affection":(0,100),"familiarity":(0,100),"trust":(0,100),"rapport":(0,100),"mood":(-1,1)}
        opts={"familiarity_step":(0,2),"relationship_step":(0,2),"mood_step":(0,1),"mood_decay_minutes":(1,1440),"relationship_max":(1,100)}
        if not isinstance(values,dict) or not isinstance(options,dict):raise ValueError("invalid state")
        for payload,valid in ((values,limits),(options,opts)):
            for k,v in payload.items():
                if k not in valid or not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) or not valid[k][0]<=v<=valid[k][1]:raise ValueError("invalid state range")
        with self.db() as c:
            if not c.execute("SELECT 1 FROM scopes WHERE id=?",(s,)).fetchone():return False
            for k,v in values.items():c.execute(f"UPDATE scopes SET {k}=? WHERE id=?",(v,s))
            if "mood" in values:c.execute("UPDATE scopes SET mood_at=? WHERE id=?",(time.time(),s))
            if "mood" in values:
                p=evo.read(c,s)
                if p["at"]:
                    levels={k:0 for k in evo.MOODS}
                    levels["开心" if values["mood"]>=0 else "生气"]=abs(values["mood"])
                    evo.capture(p,time.time(),levels)
                    evo.write(c,s,p)
            current=self.state_options(s);current.update(options)
            c.execute("UPDATE scopes SET state_options=? WHERE id=?",(json.dumps(current),s))
        return True
    def binding(self,s):
        with self.db() as c:
            r=c.execute("SELECT * FROM persona_bindings WHERE scope=?",(s,)).fetchone()
            return dict(r) if r else None
    def bind(self,s,pid,auto,hashval):
        with self.db() as c:
            current=c.execute("SELECT persona_id,label FROM scopes WHERE id=?",(s,)).fetchone()
            if not current or (current["persona_id"] or current["label"].rsplit(" / ",1)[-1])!=pid:return False
            # Auto sync is blocked if another observed scope uses this role.
            shared=c.execute("SELECT count(*) FROM scopes WHERE id!=? AND (persona_id=? OR (persona_id='' AND substr(label,-length(?)-3)=' / '||?))",(s,pid,pid,pid)).fetchone()[0]
            if auto and shared:return False
            try:c.execute("INSERT INTO persona_bindings VALUES(?,?,?,?) ON CONFLICT(scope) DO UPDATE SET persona_id=excluded.persona_id,autosync=excluded.autosync,last_hash=excluded.last_hash",(s,pid,int(auto),hashval))
            except sqlite3.IntegrityError:return False
        return True
    def persona_shared(self,s,pid):
        with self.db() as c:return bool(c.execute("SELECT 1 FROM scopes WHERE id!=? AND (persona_id=? OR (persona_id='' AND substr(label,-length(?)-3)=' / '||?))",(s,pid,pid,pid)).fetchone())
    def persona_version(self,s,pid,old,new,reason,hashval):
        with self.db() as c:
            c.execute("INSERT INTO persona_versions(scope,persona_id,created,old,new,reason) VALUES(?,?,?,?,?,?)",(s,pid,time.time(),old,new,reason))
            c.execute("UPDATE persona_bindings SET last_hash=? WHERE scope=? AND persona_id=?",(hashval,s,pid))
    def set_growth_manual(self,s,style):
        with self.db() as c:
            old=c.execute("SELECT growth FROM scopes WHERE id=?",(s,)).fetchone()
            if old and old[0]!=style:
                c.execute("INSERT INTO history(scope,created,old,new,reason) VALUES(?,?,?,?,?)",(s,time.time(),old[0],style,"manual native persona styles"))
                c.execute("UPDATE scopes SET growth=? WHERE id=?",(style,s))
    def persona_versions(self,s):
        with self.db() as c:return [dict(r) for r in c.execute("SELECT id,persona_id,created,reason FROM persona_versions WHERE scope=? ORDER BY id DESC LIMIT 100",(s,))]
    def persona_version_old(self,s,pid,version):
        with self.db() as c:
            r=c.execute("SELECT old,new FROM persona_versions WHERE scope=? AND persona_id=? AND id=?",(s,pid,version)).fetchone()
            return dict(r) if r else None

    def list_mem(self,s,active=None,limit=1500):
        with self.db() as c:
            q="SELECT * FROM memories WHERE scope=?"; args=[s]
            if active is not None:q+=" AND active=?";args.append(int(active))
            return [dict(r) for r in c.execute(q+" ORDER BY updated DESC LIMIT ?",(*args,limit))]
    def recall(self,s,query,vec=None,model="",limit=6,budget=1800,method="hybrid",history=(),stats=None):
        if not isinstance(query,str) or not norm(query[:500]) or quiet(query) or sensitive(query) or urgent(query) or srcnorm.UNSAFE.search(query):return []
        q=norm(query[:500])
        historical=bool(re.search("以前|当时|过去|曾经|最早|原来",q))
        if not historical and continuity.CORRECTION.search(query) and stats is not None:
            stats["suppressed"]="latest_correction"
            return []
        layer="preference" if re.search("喜欢|爱吃|偏好|讨厌",q) else "task" if re.search("待办|计划|明天",q) else ""
        words=anchors(q)
        rows=[]
        with self.db() as c:
            records=c.execute("""SELECT * FROM memories WHERE scope=? AND
                ((active=1 AND status='current') OR (? AND status IN ('superseded','expired','done','cancelled') AND active=0))""",(s,historical)).fetchall()
        for raw in records:
            r=dict(raw)
            current=lifecycle.valid(r)
            if not current and (not historical or (r["valid_from"] and r["valid_from"]>time.time())):continue
            if not current and r["status"]=="current":r["status"]="historical"
            if not historical and history and any(continuity.CORRECTION.search(t) and (r["key"] in t or len(anchors(t)&anchors(r["text"]))>=2) and r["text"]!=t for t in history[-3:]):continue
            if not r["verified"] or sensitive(r["text"]) or urgent(r["text"]) or srcnorm.UNSAFE.search(r["text"]) or (not historical and not r["occurred_at"]):continue
            body=norm(" ".join((r["text"],r["key"],r["summary"])))
            overlap=words & anchors(body)
            exact=q in body and bool(words)
            key=norm(r["key"])
            topic=len(key)>=2 and key in q and bool(anchors(key))
            lex=1 if exact else .92 if topic else len(overlap)/max(1,len(words))
            semantic=0
            if method!="keyword" and vec and r["embedding"] and model==r["embedding_model"]:
                try:semantic=cosine(vec,json.loads(r["embedding"]))
                except (TypeError,ValueError):pass
            category=bool(layer and layer==r["layer"])
            if method=="vector":
                if semantic<.64:continue
                score=semantic
            else:
                broad=category and bool(re.fullmatch(r"(?:你还记得)?我(?:以前)?(?:喜欢什么|有什么偏好|有什么计划|有什么待办)[吗？?]*",q))
                if not (lex>=.32 or semantic>=.68 or broad or (category and len(overlap)>=2)):continue
                score=max(lex,semantic,.55 if broad else 0)+.18*min(lex,max(0,semantic))+.1*category
            # Only rank records which passed the relevance gate.
            age=max(0,time.time()-r["occurred_at"])/86400 if r["occurred_at"] else math.inf
            score+=.04*r["importance"]+.03*r["protected"]+.04*(r["status"]=="superseded")
            if r["layer"] in ("task","episode") and not historical:score+=.06/(1+age/14)
            rows.append((score,r))
        if stats is not None:stats.update(candidates=len(rows),duplicates=0)
        selected=[];used=0;seen=set()
        ranked=sorted(rows,key=lambda pair:(pair[0],pair[1]["occurred_at"] or 0),reverse=True)
        # Give each relevant layer one slot before repeating a layer on a broad query.
        if not layer and not historical and len(ranked)>1:
            slots={}
            for pair in ranked:
                if pair[0]>=ranked[0][0]-.18:slots.setdefault(pair[1]["layer"],pair)
            ranked=list(slots.values())+[p for p in ranked if p not in slots.values()]
        if stats is not None:stats.update(eligible=len(records),budget_skipped=0,slots={})
        for score,r in ranked:
            r["score"]=round(score,3)
            text=norm(r["text"])
            if text in seen or any(text==norm(x) for x in history):
                if stats is not None:stats["duplicates"]+=1
                continue
            if len(selected)>=max(1,min(12,limit)):break
            n=len(r["text"])+100
            if used+n>budget:
                if stats is not None:stats["budget_skipped"]+=1
                continue
            if stats is not None:stats["slots"][r["layer"]]=stats["slots"].get(r["layer"],0)+1
            seen.add(text);selected.append(r);used+=n
        return selected
    def evidence(self,s,mid):
        with self.db() as c:
            return [dict(r) for r in c.execute("SELECT e.*,x.origin,x.conversation_ref,x.event_ref,x.platform_message_id,x.time_quality,x.retention_status FROM memory_evidence e JOIN memories m ON e.memory_id=m.id LEFT JOIN source_events x ON x.scope=m.scope AND e.source_id=x.source_id WHERE m.scope=? AND m.id=? ORDER BY source_at",(s,mid))]
    def candidates(self,s,turns):
        out={}
        for t in turns:
            for r in self.recall(s,t["text"],limit=4,budget=1600):
                if r["status"]!="current":continue
                out[r["id"]]={"id":r["id"],"revision":r["revision"],"kind":r["layer"],"status":r["status"],"key":r["key"],"text":r["text"],"summary":r["summary"],"protected":bool(r["protected"])}
        # A new value can share no keywords with the previous one. Offer a
        # small verified comparison set only when the utterance suggests change.
        if any(continuity.CORRECTION.search(t["text"]) or any(re.search(pattern,t["text"],re.I) for _,pattern in lifecycle.CLOSE.values()) for t in turns):
            for r in self.list_mem(s,True,12):
                if not lifecycle.valid(r) or sensitive(r["text"]) or urgent(r["text"]) or srcnorm.UNSAFE.search(r["text"]):continue
                out.setdefault(r["id"],dict(id=r["id"],revision=r["revision"],kind=r["layer"],key=r["key"],
                                             status=r["status"],text=r["text"],protected=bool(r["protected"])))
        return list(out.values())[:12]
    def get_mem(self,s,mid):
        with self.db() as c:
            r=c.execute("SELECT * FROM memories WHERE scope=? AND id=?",(s,mid)).fetchone()
            if not r:return None
            d=dict(r);d["sources"]=self.evidence(s,mid);d.pop("embedding",None);return d
    def reinforce(self,s,ids):
        with self.db() as c:c.executemany("UPDATE memories SET hits=hits+1 WHERE scope=? AND id=? AND active=1",[(s,i) for i in ids])
    def apply_analysis(self,s,turns,data,flags,usage=(0,0),lease=None,provider=""):
        ids={t["id"]:t["text"] for t in turns};now=time.time();historical=any(t.get("origin")=="import" for t in turns)
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            lifecycle.expire(c,s,now)
            signals=data.get("signals")
            trace={"extracted":len(signals) if isinstance(signals,list) else None}
            if lease and not jobs.settle(c,s,lease,provider,usage,trace=trace):return False
            # Deleted turns must never be resurrected by a concurrent worker.
            live={r["id"]:r for r in c.execute("SELECT * FROM turns WHERE scope=? AND processed=0",(s,))}
            if any(i not in live or live[i]["text"]!=body or (live[i]["origin"]=="import")!=historical for i,body in ids.items()):raise ValueError("changed source")
            if not ids or not set(ids)<=live.keys():return False
            if not isinstance(data.get("memories", []),list):raise ValueError("invalid memories")
            items=data.get("memories",[])
            if flags.get("memory",True) and isinstance(items,list):
                for item in items[:8]:
                    if not isinstance(item,dict):continue
                    # One proposal can cite several exact, scoped user statements.
                    citations=item.get("evidence") or [{"source_id":item.get("source_id"),"quote":item.get("quote")}]
                    if not isinstance(citations,list) or not 1<=len(citations)<=4:continue
                    evidence=[]
                    for cit in citations:
                        if not isinstance(cit,dict):break
                        src,quote=cit.get("source_id"),cit.get("quote")
                        if not isinstance(src,str) or not isinstance(quote,str) or src not in ids or not quote.strip() or len(quote)>500 or quote not in ids[src] or sensitive(quote) or urgent(quote):break
                        evidence.append((src,quote,live[src]["event_at"]))
                    if len(evidence)!=len(citations):continue
                    key,layer=item.get("key"),item.get("layer")
                    if not isinstance(key,str) or layer not in ("fact","preference","episode","task") or not 2<=len(key)<=80:continue
                    key=norm(key)
                    if not key:continue
                    src,quote,source_at=evidence[0]
                    summary=item.get("summary","")
                    if not isinstance(summary,str) or len(summary)>300 or sensitive(summary) or urgent(summary):summary=""
                    if sensitive(key) or urgent(key) or srcnorm.UNSAFE.search(key):continue
                    proposed=item.get("importance")
                    valid=type(proposed) in (int,float) and math.isfinite(proposed) and 0<=proposed<=1
                    importance=float(proposed) if valid else {"fact":.9,"preference":.8,"episode":.4,"task":.8}[layer]
                    mid=lifecycle.transition(c,s,item,layer,key,evidence,live[src]["time_quality"],historical,now,importance,
                                             "ai" if valid else "rule_default",summary)
                    if not mid:continue
                    if item.get("action") in lifecycle.CLOSE or item.get("action")=="UPDATE":
                        changed=c.execute("SELECT source_id,supersedes,status FROM memories WHERE scope=? AND id=?",(s,mid)).fetchone()
                        if changed["status"]!="disputed":
                            removed={src,changed["source_id"]}
                            if changed["supersedes"]:
                                old=c.execute("SELECT source_id FROM memories WHERE scope=? AND id=?",(s,changed["supersedes"])).fetchone()
                                if old:removed.add(old["source_id"])
                            continuity.invalidate(c,s,removed)
                    c.executemany("INSERT OR IGNORE INTO memory_evidence(memory_id,source_id,quote,source_at) VALUES(?,?,?,?)",[(mid,*ev) for ev in evidence])
            state=c.execute("SELECT * FROM scopes WHERE id=?",(s,)).fetchone()
            if state is None:return False
            options=self.state_options(s)
            if flags.get("relationship",True) and not historical:
                # Familiarity progresses through interactions; other role-simulation
                # values use bounded content-sensitive proposals. Absence never changes them.
                parsed=data.get("relationship_delta",{})
                def delta(name):
                    value=parsed.get(name,0) if isinstance(parsed,dict) else 0
                    cap=options.get("relationship_step",.3)
                    if not evo.number(value,-1e6,1e6):return 0
                    return max(-cap,min(cap,value))*(max(0,1-state[name]/options.get("relationship_max",100)) if value>0 else 1)
                c.execute("UPDATE scopes SET familiarity=min(?,familiarity+?),rapport=max(0,min(?,rapport+?)),affection=max(0,min(?,affection+?)),trust=max(0,min(?,trust+?)) WHERE id=?",(options.get("relationship_max",100),len(ids)*options.get("familiarity_step",.5)*max(0,1-state["familiarity"]/options.get("relationship_max",100)),options.get("relationship_max",100),delta("rapport"),options.get("relationship_max",100),delta("affection"),options.get("relationship_max",100),delta("trust"),s))
            if flags.get("emotion",True) and not historical:
                mood=data.get("mood_delta",0)
                if evo.number(mood,-1e6,1e6):
                    cur=state["mood"]*math.exp(-max(0,now-state["mood_at"])/(60*options.get("mood_decay_minutes",60)))
                    c.execute("UPDATE scopes SET mood=?,mood_at=? WHERE id=?",(max(-1,min(1,cur+max(-options.get("mood_step",.2),min(options.get("mood_step",.2),mood)))),now,s))
            gate=flags.get("growth_gate","off")
            if not historical and (flags.get("emotion",True) or flags.get("growth")):
                profile=evo.read(c,s)
                if flags.get("emotion",True):
                    evo.update_emotion(profile,data,ids,now,options.get("mood_step",.2),flags.get("core_hash")==profile["core"])
                if flags.get("growth"):
                    if not profile["core"]:gate="unavailable"
                    elif flags.get("core_hash")!=profile["core"]:gate="core_changed"
                    else:gate=evo.collect(profile,turns,data,now,flags.get("local_core",""),trace)
                evo.write(c,s,profile)
            if not historical:growth_trace.record(c,s,now,len(ids),trace,gate)
            if not historical and flags.get("working_memory"):
                continuity.patch(c,s,data.get("work_patch",()),flags.get("card_revision"),live,now)
            c.executemany("UPDATE turns SET processed=1 WHERE scope=? AND id=?",[(s,i) for i in ids])
            c.execute("UPDATE scopes SET tokens_in=tokens_in+?,tokens_out=tokens_out+? WHERE id=?",(*(usage or (0,0)),s))
            return True
    def index_batch(self,s,model):
        with self.db() as c:
            rows=c.execute("SELECT * FROM memories WHERE scope=? AND active=1 AND status='current'",(s,)).fetchall()
        valid=[r for r in rows if lifecycle.valid(r) and not srcnorm.UNSAFE.search(r["text"]) and not sensitive(r["text"]) and not urgent(r["text"])]
        missing=[(r["id"],r["text"]) for r in valid if not r["embedding"] or model!=r["embedding_model"]]
        return len(valid),len(valid)-len(missing),missing[:8]
    def set_vector(self,s,mid,model,v,original=None):
        if finite_vector(v):
            with self.db() as c:c.execute("UPDATE memories SET embedding=?,embedding_model=? WHERE scope=? AND id=? AND active=1 AND verified=1 AND (? IS NULL OR text=?)",(json.dumps(v),model,s,mid,original,original))
    def dream(self,s,now=None):
        now=now or time.time()
        with self.db() as c:
            lifecycle.expire(c,s,now)
            c.execute("DELETE FROM work_card WHERE scope=? AND expires<=?",(s,now))
            c.execute("DELETE FROM delivery_log WHERE scope=? AND delivery_id IN (SELECT batch_id FROM turn_batches WHERE scope=? AND updated<?)",(s,s,now-7*86400))
            c.execute("DELETE FROM turn_batches WHERE scope=? AND updated<?",(s,now-7*86400))
            archived=c.execute("UPDATE memories SET active=0,status='archived',valid_until=? WHERE scope=? AND active=1 AND protected=0 AND layer='episode' AND hits=0 AND updated<?",(now,s,now-90*86400)).rowcount
            p=evo.read(c,s)
            # Retain only turns still serving as evidence for active growth or a reversible version.
            keep={i for x in p["pending"]+p["history"]+list(p["self_map"].values()) for i in x.get("proof",[])}
            keep.update(x["id"] for rows in p["pool"].values() for x in rows if now-x["at"]<=90*86400)
            c.execute("CREATE TEMP TABLE protected_sources(id TEXT PRIMARY KEY)")
            c.executemany("INSERT INTO protected_sources VALUES(?)",[(x,) for x in keep])
            # Keep provenance for all existing memories; purge unused processed raw turns after 30 days.
            purged=c.execute("DELETE FROM turns WHERE scope=? AND processed=1 AND created<? AND id NOT IN (SELECT id FROM protected_sources) AND id NOT IN(SELECT e.source_id FROM memory_evidence e JOIN memories m ON e.memory_id=m.id WHERE m.scope=?)",(s,now-30*86400,s)).rowcount
            c.execute("INSERT INTO dream_log(scope,created,archived,purged) VALUES(?,?,?,?)",(s,now,archived,purged))
    def modify(self,s,mid,text=None):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if text is None:
                row=c.execute("SELECT source_id FROM memories WHERE scope=? AND id=?",(s,mid)).fetchone()
                if not row:return False
                sources=[r[0] for r in c.execute("SELECT source_id FROM memory_evidence WHERE memory_id=?",(mid,))]
                c.execute("DELETE FROM memories WHERE scope=? AND id=?",(s,mid))
                continuity.invalidate(c,s,set(sources))
                evo.invalidate(c,s,set(sources+[row["source_id"]]))
                # Purge raw source and other raw duplicates to prevent re-extraction.
                for src in set(sources+[row["source_id"]]):
                    c.execute("UPDATE source_events SET body_hash=NULL,retention_status='withdrawn' WHERE scope=? AND source_id=? AND NOT EXISTS(SELECT 1 FROM memory_evidence WHERE source_id=?)",(s,src,src))
                    c.execute("DELETE FROM turns WHERE scope=? AND id=? AND NOT EXISTS(SELECT 1 FROM memory_evidence WHERE source_id=?)",(s,src,src))
                return True
            if not isinstance(text,str) or not text.strip() or len(text)>1000 or sensitive(text) or urgent(text) or srcnorm.UNSAFE.search(text):return False
            row=c.execute("SELECT text FROM memories WHERE scope=? AND id=?",(s,mid)).fetchone()
            if not row:return False
            continuity.invalidate(c,s,{r[0] for r in c.execute("SELECT source_id FROM memory_evidence WHERE memory_id=?",(mid,))})
            evo.invalidate(c,s,{r[0] for r in c.execute("SELECT source_id FROM memory_evidence WHERE memory_id=?",(mid,))})
            c.execute("INSERT INTO memory_edits(memory_id,created,old,new,reason) VALUES(?,?,?,?,?)",(mid,time.time(),row["text"],text,"manual edit"))
            return bool(c.execute("UPDATE memories SET text=?,summary='',subject_actor='admin',protected=1,updated=?,embedding=NULL,embedding_model=NULL WHERE scope=? AND id=?",(text,time.time(),s,mid)).rowcount)
    def add_manual(self,s,key,layer,text):
        if not all(isinstance(x,str) for x in (key,layer,text)) or not 2<=len(key.strip())<=80 or not 1<=len(text.strip())<=500 or layer not in ("fact","preference","episode","task") or sensitive(text+key) or urgent(text+key) or srcnorm.UNSAFE.search(text+key):return None
        mid=uuid.uuid4().hex;source="manual:"+uuid.uuid4().hex;now=time.time()
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("SELECT 1 FROM scopes WHERE id=?",(s,)).fetchone():return None
            status="disputed" if c.execute("SELECT 1 FROM memories WHERE scope=? AND key=? AND active=1",(s,norm(key))).fetchone() else "current"
            c.execute("INSERT INTO memories(id,scope,layer,key,text,evidence,source_id,created,updated,status,active,weight_origin) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(mid,s,layer,norm(key),text,text,source,now,now,status,int(status=="current"),"manual_default"))
            c.execute("INSERT INTO memory_evidence VALUES(?,?,?,?)",(mid,source,text,now))
            c.execute("UPDATE memories SET subject_actor='admin',verified=1,occurred_at=?,time_quality='exact',last_confirmed_at=?,task_state=?,review_at=? WHERE scope=? AND id=?",(now,now,"open" if layer=="task" else None,now+604800 if layer=="task" else None,s,mid))
        return mid
    def set_memory_weight(self,s,mid,weight,blocked=None):
        if type(weight) not in (int,float) or not math.isfinite(weight) or not 0<=weight<=1 or (blocked is not None and type(blocked) is not bool):
            return False
        with self.db() as c:
            if blocked is None:return bool(c.execute("UPDATE memories SET importance=?,weight_origin='manual' WHERE scope=? AND id=?",(weight,s,mid)).rowcount)
            return bool(c.execute("UPDATE memories SET importance=?,weight_origin='manual',proactive_blocked=? WHERE scope=? AND id=?",(weight,int(blocked),s,mid)).rowcount)
    def memory_status(self,s,mid,action,revision=None):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT * FROM memories WHERE scope=? AND id=?",(s,mid)).fetchone()
            if not row:return False
            if revision is not None and revision!=row["revision"]:return False
            if action=="archive":continuity.invalidate(c,s,{row["source_id"]})
            if action in ("done","cancelled","retracted","waiting","open"):
                if not row["active"] or (action!="retracted" and row["layer"]!="task"):return False
                active=action in ("open","waiting")
                now=time.time()
                if active and row["due_at"] and row["due_at"]<=now:return False
                c.execute("UPDATE memories SET status=?,active=?,task_state=?,valid_until=?,review_at=?,updated=? WHERE scope=? AND id=?",
                          ("current" if active else action,int(active),action if row["layer"]=="task" else None,
                           None if active else now,now+7*86400 if active else None,now,s,mid))
                continuity.invalidate(c,s,{row["source_id"]})
            elif action=="protect":c.execute("UPDATE memories SET protected=1 WHERE scope=? AND id=? AND active=1",(s,mid))
            elif action=="unprotect":c.execute("UPDATE memories SET protected=0 WHERE scope=? AND id=?",(s,mid))
            elif action=="archive":c.execute("UPDATE memories SET active=0,status='archived',valid_until=? WHERE scope=? AND id=?",(time.time(),s,mid))
            elif action=="merge":
                if row["status"]!="merge_pending" or not row["supersedes"]:return False
                target=c.execute("SELECT * FROM memories WHERE scope=? AND id=? AND active=1 AND status='current' AND layer=? AND key=?",(s,row["supersedes"],row["layer"],row["key"])).fetchone()
                if not target or target["protected"] or (row["target_revision"] and target["revision"]!=row["target_revision"]):return False
                c.execute("INSERT OR IGNORE INTO memory_evidence(memory_id,source_id,quote,source_at) SELECT ?,source_id,quote,source_at FROM memory_evidence WHERE memory_id=?",(target["id"],mid))
                c.execute("UPDATE memories SET hits=hits+1,last_confirmed_at=?,updated=? WHERE scope=? AND id=?",(max(target["last_confirmed_at"] or 0,row["occurred_at"] or 0),time.time(),s,target["id"]))
                c.execute("UPDATE memories SET status='merged',active=0,valid_until=? WHERE scope=? AND id=?",(time.time(),s,mid))
            elif action=="approve":
                if row["status"]!="disputed":return False
                old=c.execute("SELECT id,protected FROM memories WHERE scope=? AND key=? AND active=1",(s,row["key"])).fetchall()
                if any(r["protected"] for r in old) or (old and (row["job_id"] or not row["occurred_at"])):return False
                now=time.time()
                c.execute("UPDATE memories SET active=0,status='superseded',valid_until=? WHERE scope=? AND key=? AND active=1",(now,s,row["key"]))
                c.execute("UPDATE memories SET active=1,verified=1,status='current',valid_until=NULL,supersedes=? WHERE scope=? AND id=?",(old[0]["id"] if len(old)==1 else None,s,mid))
            else:return False
            return True
    def log_usage(self,s,provider,usage,kind,status):
        with self.db() as c:c.execute("INSERT INTO analysis_log(scope,created,provider,input,output,kind,status) VALUES(?,?,?,?,?,?,?)",(s,time.time(),provider,*usage,kind,status))
    def usage_today(self):
        since=dt.datetime.now().replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
        with self.db() as c:return c.execute("SELECT COALESCE(sum(input+output),0) FROM analysis_log WHERE kind IN ('analysis','proactive','shadow','expression','index') AND created>=?",(since,)).fetchone()[0]

    def rollback(self,s,version):
        with self.db() as c:
            r=c.execute("SELECT old FROM history WHERE scope=? AND id=?",(s,version)).fetchone()
            if not r:return False
            state=c.execute("SELECT growth FROM scopes WHERE id=?",(s,)).fetchone()
            c.execute("INSERT INTO history(scope,created,old,new,reason) VALUES(?,?,?,?,?)",(s,time.time(),state[0],r[0],"manual rollback"))
            c.execute("UPDATE scopes SET growth=? WHERE id=?",(r[0],s));return True
    def detail(self,s):
        with self.db() as c:
            mems=self.list_mem(s)
            for m in mems:
                m.pop("embedding",None)
                m["sources"]=self.evidence(s,m["id"])
                m["edits"]=[dict(r) for r in c.execute("SELECT * FROM memory_edits WHERE memory_id=? ORDER BY id DESC",(m["id"],))]
                m["versions"]=[dict(r) for r in c.execute("SELECT id,text,status,created,occurred_at,valid_until FROM memories WHERE scope=? AND key=? ORDER BY created DESC",(s,m["key"]))]
                m["revisions"]=[dict(r) for r in c.execute("SELECT revision,status,changed,reason FROM memory_revisions WHERE scope=? AND memory_id=? ORDER BY revision DESC LIMIT 20",(s,m["id"]))]
                m["effective"]=lifecycle.valid(m)
            stalled=[dict(r) for r in c.execute("SELECT batch_key,status,attempts,next_run,error_code FROM jobs WHERE scope=? AND job_id IS NULL AND status IN ('paused','backoff') ORDER BY rowid DESC LIMIT 20",(s,))]
            return {"state":self.state(s),"memories":mems,"stalled":stalled,"work_card":continuity.read(c,s,time.time()),
                "pending":c.execute("SELECT count(*) FROM turns WHERE scope=? AND processed=0",(s,)).fetchone()[0],
                "usage":[dict(r) for r in c.execute("SELECT * FROM analysis_log WHERE scope=? ORDER BY id DESC LIMIT 200",(s,))],
                "imports":self.import_summary(s),"state_options":self.state_options(s),"binding":self.binding(s),"persona_versions":self.persona_versions(s),
                "dreams":[dict(r) for r in c.execute("SELECT * FROM dream_log WHERE scope=? ORDER BY id DESC LIMIT 100",(s,))],
                "history":[dict(r) for r in c.execute("SELECT * FROM history WHERE scope=? ORDER BY id DESC LIMIT 100",(s,))]}
    def backup(self,dest):
        with self.db() as src:
            schema6.snapshot(src,Path(dest))

class Engine:
    def __init__(self,store,config):self.store=store;self.config=config;self.jobs={};self.lock=asyncio.Semaphore(1)
    async def call(self,fn,*a):
        # Cancelling a coroutine cannot interrupt sqlite3 in its worker thread.
        # Let the transaction and connection close before the owner unloads.
        work=asyncio.create_task(asyncio.to_thread(fn,*a))
        try:
            return await asyncio.shield(work)
        except asyncio.CancelledError:
            await asyncio.gather(work,return_exceptions=True)
            raise
    async def context(self,s,query,vec=None,core_hash=None,history=(),stats=None,model="",session=None):
        state=await self.call(self.store.state,s)
        limit=int(self.config.get("recall_count",6))
        limit=min(limit,6 if re.search("记得|以前|曾经|回忆|之前",query) else 3)
        session=dict(session or {},clock=self.config.get("time",True),history=history)
        mem=await self.call(self.store.recall,s,query,vec,model or self.config.get("embedding_provider",""),limit,int(self.config.get("context_chars",1800)),"hybrid",history,stats) if not quiet(query) and self.config.get("memory",True) and self.config.get("automatic",True) else []
        data={}
        if mem:
            # Exact stored evidence is authoritative; summaries help retrieval/UI but
            # aren't injected as facts. Budget the serialized memory payload.
            chosen=[]
            limit=min(1800,int(self.config.get("context_chars",1800)))
            for r in mem:
                ev=await self.call(self.store.evidence,s,r["id"])
                entry={"id":r["id"],"text":r["text"],"source":r["source_id"],"time":srcnorm.iso(r["occurred_at"],session.get("zone")),"actor":r["subject_actor"],"slot":r["layer"],"quality":r["time_quality"],"status":r["status"]}
                if r["task_state"]:entry.update(task=r["task_state"],due=srcnorm.iso(r["due_at"],session.get("zone")))
                if r["status"]!="current" or not r["occurred_at"]:entry["historical_only_no_longer_current"]=True
                if r["text"]!=r["evidence"]:entry["manual_edit"]=True
                if r["subject_actor"]=="admin":entry["admin_note"]=True
                if r["source_id"].startswith("archive:"):entry["imported_unverified_memory"]=True
                if r["source_id"].startswith("import:"):entry["historical_chat"]=True
                if len(prompt_assembler.dump(chosen+[entry]))>limit:continue
                for source in ev[:4]:
                    if r["subject_actor"]=="admin" or source["quote"]==r["text"] or sensitive(source["quote"]) or urgent(source["quote"]) or srcnorm.UNSAFE.search(source["quote"]):continue
                    entry.setdefault("additional_evidence",[]).append({"source":source["source_id"],"text":source["quote"]})
                    if len(prompt_assembler.dump(chosen+[entry]))>limit:entry["additional_evidence"].pop();break
                chosen.append(entry)
            if chosen:
                if stats is not None:stats["selected"]=len(chosen)
                data["quoted_user_evidence"]=chosen
                await self.call(self.store.reinforce,s,[entry["id"] for entry in chosen])
        p=await self.call(evo.profile,self.store,s)
        if not urgent(query):
            data.update(evo.voice(p,self.config,query,ready=core_hash==p["core"]))
        if self.config.get("emotion",True) and p["prefs"]["voice"] and p["prefs"]["expression"] and not p["at"] and not urgent(query):
            data["fictional_mood"]=round(state["mood"]*math.exp(-max(0,time.time()-state["mood_at"])/(60*(await self.call(self.store.state_options,s)).get("mood_decay_minutes",60))),2)
        cues=[]
        if "fictional_mood" in data:
            mood=data["fictional_mood"]
            if stats is not None:stats["pace"]=max(.9,min(1.1,1-.1*mood))
            cues.append("开心，语气明快，有分享欲" if mood>=.5 else "愉悦，轻快回应" if mood>.1 else
                        "生气，简短克制，平和表达不快，不迁怒" if mood<=-.5 else "低落，语气稍缓" if mood<-.1 else "平静自然")
        if self.config.get("relationship",True) and p["prefs"]["relation"]:
            data["interaction_familiarity"]=round(state["familiarity"],1)
            for key,low,high in (
                ("familiarity","少用熟人式称呼","使用熟悉的口吻"),
                ("affection","礼貌有分寸","温暖亲切"),
                ("trust","表达审慎","坦率表达角色偏好"),
                ("rapport","必要时先澄清","顺着上下文自然接话")):
                value=state[key]
                if value<30 or value>=70:cues.append(low if value<30 else high)
        if cues and not urgent(query):
            data["角色回复语气"]="，".join(cues)+"。理解用户当下需求优先，求助时保持耐心，不降低帮助质量，不提数值。"
        return prompt_assembler.assemble(data,session)
