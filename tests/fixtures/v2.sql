CREATE TABLE scopes(id TEXT PRIMARY KEY,label TEXT NOT NULL,last_at REAL DEFAULT 0,
              turns INTEGER DEFAULT 0,affection REAL DEFAULT 0,familiarity REAL DEFAULT 0,trust REAL DEFAULT 0,
              rapport REAL DEFAULT 0,mood REAL DEFAULT 0,mood_at REAL DEFAULT 0,growth TEXT DEFAULT '',open_topic TEXT DEFAULT '',
              model TEXT DEFAULT '',tokens_in INTEGER DEFAULT 0,tokens_out INTEGER DEFAULT 0);
CREATE TABLE turns(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              text TEXT NOT NULL,created REAL NOT NULL,processed INTEGER DEFAULT 0);
CREATE TABLE memories(id TEXT PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              layer TEXT NOT NULL,key TEXT NOT NULL,text TEXT NOT NULL,evidence TEXT NOT NULL,source_id TEXT NOT NULL,
              created REAL NOT NULL,updated REAL NOT NULL,importance REAL DEFAULT .5,hits INTEGER DEFAULT 0,
              active INTEGER DEFAULT 1,embedding TEXT,embedding_model TEXT, summary TEXT DEFAULT '', status TEXT DEFAULT 'current', supersedes TEXT, valid_until REAL, protected INTEGER DEFAULT 0);
CREATE TABLE history(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              created REAL,old TEXT,new TEXT,reason TEXT);
CREATE TABLE monologue(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
              created REAL,text TEXT);
CREATE TABLE memory_evidence(memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
                  source_id TEXT, quote TEXT, source_at REAL, PRIMARY KEY(memory_id,source_id,quote));
CREATE TABLE memory_edits(id INTEGER PRIMARY KEY, memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
                  created REAL, old TEXT, new TEXT, reason TEXT);
CREATE TABLE analysis_log(id INTEGER PRIMARY KEY, scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                  created REAL, provider TEXT, input INTEGER, output INTEGER, kind TEXT, status TEXT);
CREATE TABLE dream_log(id INTEGER PRIMARY KEY,scope TEXT REFERENCES scopes(id) ON DELETE CASCADE,
                  created REAL, archived INTEGER, purged INTEGER);
CREATE INDEX mem_scope ON memories(scope,active,updated);
CREATE INDEX turn_scope ON turns(scope,processed,created);
PRAGMA user_version=2;
