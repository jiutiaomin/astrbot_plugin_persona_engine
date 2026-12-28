import sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing
from engine import Store
class SchemaTests(unittest.TestCase):
 def test_version_and_reopen(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/"db";s=Store(p);s.ensure("scope","label")
   with closing(sqlite3.connect(p)) as c:self.assertEqual(c.execute("pragma user_version").fetchone()[0],6)
   self.assertEqual(Store(p).state("scope")["label"],"label")
 def test_refuse_future_schema(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/"db"
   with closing(sqlite3.connect(p)) as c:c.execute("pragma user_version=7")
   with self.assertRaises(RuntimeError):Store(p)

class V4MigrationTests(unittest.TestCase):
 def test_v3_backup_preserves_old_rows(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/"db";st=Store(p);st.ensure("s","scope","persona");mid=st.add_manual("s","camera","preference","camera lens")
   with st.db() as c:
    c.execute("DROP TABLE proactive_log");c.execute("DROP TABLE proactive_scopes")
    c.execute("ALTER TABLE memories DROP COLUMN weight_origin");c.execute("ALTER TABLE memories DROP COLUMN proactive_blocked")
    c.execute("PRAGMA user_version=3")
    old=c.execute("SELECT id,scope,text,importance FROM memories").fetchall()
   new=Store(p)
   with new.db() as c:
    self.assertEqual([tuple(r) for r in c.execute("SELECT id,scope,text,importance FROM memories")],[tuple(r) for r in old])
    self.assertEqual(c.execute("SELECT weight_origin FROM memories").fetchone()[0],"legacy")
    self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],6)
   self.assertEqual(len(list(p.parent.glob("backup-pre-v4-*.sqlite3"))),1)
