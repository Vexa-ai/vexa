"""Asks an empty database of the tables alone: is every column that leads to a row held there, and does the right thing happen when that row goes? A wrong word there
takes away what people wrote. The rules are in ../tables.sql, what must come out in foreign-links.txt."""
import pathlib
import re

from shared.stand.database import play

HERE = pathlib.Path(__file__).parent
# An id that leads to no row, and why. Any other column of the type uuid must be held.
LEADS_NOWHERE = {"node.id": "its own", "run.id": "its own", "session.id": "its own", "run.lease": "a Worker's own number"}
NOT_ONCE = {"change": "read by its number, and two days old at most"}   # no row of it is ever named

NOT_HELD = """SELECT c.relname || '.' || a.attname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
  WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND NOT c.relispartition AND a.attnum > 0 AND NOT a.attisdropped AND a.atttypid = 'uuid'::regtype
    AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'f' AND a.attnum = ANY (k.conkey))"""
# What becomes of the row when the one it leads to goes: a refused, c it goes too, n the column is emptied.
WHEN_IT_GOES = """SELECT k.conrelid::regclass || '.' || (SELECT string_agg(a.attname, '+' ORDER BY x.nth) FROM unnest(k.conkey) WITH ORDINALITY x(col, nth)
                                                          JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = x.col)
  FROM pg_constraint k WHERE k.contype = 'f' AND k.connamespace = 'public'::regnamespace AND k.conparentid = 0 AND k.confdeltype = '%s'"""
# An index follows such a column when its first columns are the same, in any order; one that leaves out only the empty ones will do.
NO_INDEX = r"""SELECT k.conrelid::regclass || ' ' || k.conname FROM pg_constraint k
  WHERE k.contype = 'f' AND k.connamespace = 'public'::regnamespace AND k.conparentid = 0 AND NOT EXISTS (
    SELECT 1 FROM pg_index i WHERE i.indrelid = k.conrelid AND i.indisvalid
       AND (SELECT array_agg(x ORDER BY x) FROM unnest((i.indkey::int2[])[0:cardinality(k.conkey) - 1]) x) = (SELECT array_agg(x ORDER BY x) FROM unnest(k.conkey) x)
       AND (i.indpred IS NULL OR pg_get_expr(i.indpred, i.indrelid) ~ '^\(\w+ IS NOT NULL\)$'))"""
TABLES = "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p') AND NOT relispartition"
TWICE = TABLES + " AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = pg_class.oid AND i.indisunique)"


def ask(sql, known=()):
    return lambda database, who: ", ".join(sorted({r[0] for r in database.owner.execute(sql).fetchall()} - set(known))) or "none"


def written():
    return re.findall(r"^CREATE (?:UNLOGGED )?TABLE (\w+)", (HERE.parent / "tables.sql").read_text(encoding="utf-8"), re.M)


VERBS = {
    r"asks which columns hold an id and are not held": ask(NOT_HELD, LEADS_NOWHERE),
    r"asks what must be handed over first": ask(WHEN_IT_GOES % "a"),
    r"asks what is only emptied": ask(WHEN_IT_GOES % "n"),
    r"asks what goes with it": ask(WHEN_IT_GOES % "c"),
    r"asks which of them have no index": ask(NO_INDEX),
    r"asks which tables stand elsewhere": ask(TABLES, written()),
    r"asks which tables may have a row twice": ask(TWICE, NOT_ONCE),
}


if __name__ == "__main__":
    raise SystemExit(play(HERE / "foreign-links.txt", VERBS, lambda database: database, up_to="tables"))
