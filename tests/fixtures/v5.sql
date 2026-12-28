BEGIN TRANSACTION;
CREATE TABLE analysis_log(id INTEGER PRIMARY KEY, scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                  created REAL, provider TEXT, input INTEGER, output INTEGER, kind TEXT, status TEXT);
CREATE TABLE development(scope TEXT PRIMARY KEY REFERENCES scopes(id) ON DELETE CASCADE,payload TEXT NOT NULL);
INSERT INTO "development" VALUES('s','{"rev": 1, "core": "", "bounds": {}, "values": {}, "feelings": {}, "at": 0, "curve": [], "prefs": {"voice": true, "relation": true, "outreach": true, "decay": true, "affect_growth": true, "reflect": true, "discovery": true, "goals": true, "expression": 65, "sensitivity": 50, "recovery": 50, "speed": 50, "autonomy": 85}, "pool": {}, "self_map": {}, "history": [], "pending": [], "short": 0, "deep": 0, "last_short": 0, "last_deep": 0, "last_trait": 0}');
CREATE TABLE dream_log(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                  created REAL, archived INTEGER, purged INTEGER);
CREATE TABLE history(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              created REAL,old TEXT,new TEXT,reason TEXT);
CREATE TABLE import_jobs(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id),created REAL,kind TEXT,accepted INTEGER,duplicates INTEGER,source_format TEXT DEFAULT '',source_actor TEXT DEFAULT '');
CREATE TABLE import_rows(scope TEXT REFERENCES scopes(id),digest TEXT,job_id TEXT REFERENCES import_jobs(id),turn_id TEXT,PRIMARY KEY(scope,digest));
CREATE TABLE memories(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              layer TEXT NOT NULL,key TEXT NOT NULL,text TEXT NOT NULL,evidence TEXT NOT NULL,source_id TEXT NOT NULL,
              created REAL NOT NULL,updated REAL NOT NULL,importance REAL DEFAULT .5,hits INTEGER DEFAULT 0,
              active INTEGER DEFAULT 1,embedding TEXT,embedding_model TEXT, summary TEXT DEFAULT '', status TEXT DEFAULT 'current', supersedes TEXT, valid_until REAL, protected INTEGER DEFAULT 0, weight_origin TEXT DEFAULT 'legacy', proactive_blocked INTEGER DEFAULT 0);
INSERT INTO "memories" VALUES('fc289021813e4ff590160cf85ac26cec','s','fact','测试','合成测试原话','合成测试原话','src',1.798305335543892146e+09,1798305335.55573,0.9,0,1,NULL,NULL,'','current',NULL,NULL,0,'rule_default',0);
CREATE TABLE memory_edits(id INTEGER PRIMARY KEY, memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
                  created REAL, old TEXT, new TEXT, reason TEXT);
CREATE TABLE memory_evidence(memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
                  source_id TEXT, quote TEXT, source_at REAL, PRIMARY KEY(memory_id,source_id,quote));
INSERT INTO "memory_evidence" VALUES('fc289021813e4ff590160cf85ac26cec','src','合成测试原话',1.798305335543892146e+09);
CREATE TABLE pe_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE persona_bindings(scope TEXT PRIMARY KEY REFERENCES scopes(id),persona_id TEXT UNIQUE,autosync INTEGER DEFAULT 0,last_hash TEXT DEFAULT '');
CREATE TABLE persona_versions(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id),persona_id TEXT,created REAL,old TEXT,new TEXT,reason TEXT);
CREATE TABLE proactive_log(
                    id INTEGER PRIMARY KEY, scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                    created REAL NOT NULL, status TEXT NOT NULL, memory_id TEXT);
CREATE TABLE proactive_scopes(
                    scope TEXT PRIMARY KEY REFERENCES scopes(id) ON DELETE CASCADE, umo TEXT NOT NULL,
                    platform TEXT NOT NULL, bot TEXT NOT NULL, sender TEXT NOT NULL, persona TEXT NOT NULL,
                    settings TEXT NOT NULL DEFAULT '{}', enabled INTEGER NOT NULL DEFAULT 0,
                    last_inbound REAL NOT NULL, inbound_seq INTEGER NOT NULL DEFAULT 1,
                    next_check REAL NOT NULL DEFAULT 0, last_sent REAL NOT NULL DEFAULT 0,
                    unanswered INTEGER NOT NULL DEFAULT 0, sleep_pause INTEGER NOT NULL DEFAULT 0,
                    reservation TEXT, reservation_until REAL NOT NULL DEFAULT 0,
                    last_question TEXT DEFAULT '', question_at REAL DEFAULT 0, question_seq INTEGER DEFAULT 0);
CREATE TABLE scopes(id TEXT PRIMARY KEY,label TEXT NOT NULL,last_at REAL DEFAULT 0,
              turns INTEGER DEFAULT 0,affection REAL DEFAULT 0,familiarity REAL DEFAULT 0,trust REAL DEFAULT 0,
              rapport REAL DEFAULT 0,mood REAL DEFAULT 0,mood_at REAL DEFAULT 0,growth TEXT DEFAULT '',open_topic TEXT DEFAULT '',
              model TEXT DEFAULT '',tokens_in INTEGER DEFAULT 0,tokens_out INTEGER DEFAULT 0, persona_id TEXT DEFAULT '', state_options TEXT DEFAULT '{}');
INSERT INTO "scopes" VALUES('s','tg / b / 1 / p',1.798305335543892146e+09,1,0.0,0.5,0.0,0.0,0.0,1798305335.55573,'','','m',0,0,'p','{}');
CREATE TABLE turns(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              text TEXT NOT NULL,created REAL NOT NULL,processed INTEGER DEFAULT 0, origin TEXT DEFAULT 'live', import_order INTEGER DEFAULT 0);
INSERT INTO "turns" VALUES('src','s','合成测试原话',1.798305335543892146e+09,1,'live',0);
CREATE INDEX mem_scope ON memories(scope,active,updated);
CREATE INDEX turn_scope ON turns(scope,processed,created);
CREATE INDEX proactive_log_scope ON proactive_log(scope,created);
COMMIT;
PRAGMA user_version=5;