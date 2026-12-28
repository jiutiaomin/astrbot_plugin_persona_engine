"""Bounded, scope-local counters. No model output, prompts or source identifiers."""
import json

LIMIT = 30


def install(c):
    c.execute("""CREATE TABLE IF NOT EXISTS growth_trace(
        scope TEXT NOT NULL REFERENCES scopes(id) ON DELETE CASCADE,
        metrics TEXT NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_growth_scope ON growth_trace(scope)")


def recent(c, scope):
    return [json.loads(r[0]) for r in c.execute(
        "SELECT metrics FROM growth_trace WHERE scope=? ORDER BY rowid DESC LIMIT ?",
        (scope, LIMIT))]


def record(c, scope, now, turns, stats, status, *, failed=False, retry=False):
    # Construct a fresh, limited shape. All status and rejection codes come from
    # local branches, never exception strings, source fields or proposed labels.
    row = dict(at=now, turns=turns, attempt=stats.get("attempt", 1),
               status=status, failed=failed, retry=retry, extracted=stats.get("extracted"),
               accepted=stats.get("accepted", 0), rejected=stats.get("rejected", {}),
               applied=stats.get("applied", 0), proposed=stats.get("proposed", 0))
    c.execute("INSERT INTO growth_trace(scope,metrics) VALUES(?,?)",
              (scope, json.dumps(row, allow_nan=False)))
    c.execute("""DELETE FROM growth_trace WHERE scope=? AND rowid < (
        SELECT rowid FROM growth_trace WHERE scope=? ORDER BY rowid DESC LIMIT 1 OFFSET ?)""",
              (scope, scope, LIMIT-1))
