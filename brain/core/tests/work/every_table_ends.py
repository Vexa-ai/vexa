"""No table of the core can grow without an end: a walk over every table of the schema, red for one with no term and no ceiling.
  1 every table (but partitions) has its row in core_table_class (operating/classes.sql)
  2 a table of the core's own work ends: never 'never'
  3 a table whose rows go after a term is watched for being late (core_table_late, operating/report.sql): a term nobody checks is none
  4 a table kept for good is either knowledge (records, by the rule: knowledge has no term) or holds a closed set of rows, named here
    with its ceiling and the reason; a new one goes red until it is named
  5 the earlier texts of an edited record (node_rev) are named with their reason: they are the record's own history, kept with it
  6 the walk goes red for an invented table with no row, and for an invented work table whose term nobody watches
python3 core/tests/work/every_table_ends.py"""
from lib import *

w = World("core_every_table_ends"); C = Checks()

# knowledge: what people and packages wrote, kept for good by the rule (records, links, facts; no term); an erase takes it
KNOWLEDGE = {"node", "link", "link_member", "link_grant", "link_other", "fact"}
# kept for good, but a closed set of rows: the ceiling, and why it holds
CEILING = {
    "core_reserved_source": (64, "the sources the core reserves, written by the install alone"),
    "core_setting": (64, "one row per key of the settings list (operating/settings.sql); a key outside it is refused"),
    "core_operator_id": (1, "the one operator"),
    "core_write_row": (2048, "the write rules: one row per class, kind, op, holder and target, each a closed list"),
    "core_write_decision": (2048, "one row per write rule decided"),
    "core_write_rule_yes": (2048, "one row per write rule an operator said yes to"),
    "change_top": (1, "the last position given"),
    "clock_place": (1, "where the lapse clock stands"),
}
# earlier texts of an edited record: kept with the record, by the reason given; an erase takes them with it
EARLIER = {"node_rev": "a record's earlier texts are its own history (knowledge, no term by the rule); an erase takes them with the record"}


def walk(classes, tables, watched):
    """-> the reds: (table, why)"""
    red = []
    for t in sorted(tables):
        k = classes.get(t)
        if k is None: red.append((t, "no row in core_table_class")); continue
        cls, ends = k
        if cls == "work" and ends == "never": red.append((t, "work kept for good"))
        if ends == "after a term" and t not in watched: red.append((t, "a term nobody watches (core_table_late)"))
        if ends == "never" and t not in KNOWLEDGE and t not in CEILING: red.append((t, "kept for good with no ceiling named"))
        if cls == "truth" and t not in KNOWLEDGE and t not in EARLIER: red.append((t, "truth that is neither knowledge nor earlier texts"))
    return red


tables = {r[0] for r in w.rows("SELECT c.relname::text FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace "
                                "AND c.relkind IN ('r', 'p') AND NOT c.relispartition")}
classes = {r[0]: (r[1], r[2]) for r in w.rows("SELECT name, class, ends FROM core_table_class()")}
watched = {r[0].split(" ")[0] for r in w.rows("SELECT name FROM core_table_late()")}

red = walk(classes, tables, watched)
C.add("1-5 every table of the schema (%d) has a term or a ceiling" % len(tables), not red, red)
every = {r[0] for r in w.rows("SELECT c.relname::text FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')")}
C.add("1 no row names a table that is not there (partitions included)", set(classes) <= every, sorted(set(classes) - every))
over = {t: w.one("SELECT count(*) FROM %s" % t) for t in CEILING if t in tables}
C.add("4 each named ceiling holds on a fresh brain", all(over[t] <= CEILING[t][0] for t in over), over)
C.add("5 the earlier texts are named with their reason", all(t in classes for t in EARLIER), EARLIER)

# 6 the walk sees an invented table with no row, and an invented work table whose term nobody watches
C.add("6 an invented table with no row is red", walk(classes, tables | {"junk_probe"}, watched) == red + [("junk_probe", "no row in core_table_class")]
      or ("junk_probe", "no row in core_table_class") in walk(classes, tables | {"junk_probe"}, watched))
C.add("6 an invented work table with an unwatched term is red",
      ("junk_probe", "a term nobody watches (core_table_late)") in walk(dict(classes, junk_probe=("work", "after a term")), tables | {"junk_probe"}, watched))
C.add("6 an invented table kept for good with no ceiling is red",
      ("junk_probe", "kept for good with no ceiling named") in walk(dict(classes, junk_probe=("now", "never")), tables | {"junk_probe"}, watched))

finish("every_table_ends", C, "%d tables walked, %d red: %s" % (len(tables), len(red), red), {"red": red, "tables": len(tables)})
