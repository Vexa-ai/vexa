"""done_static.py · what a grep can prove of the core, without a database: one line a check, each PASS or FAIL.
  short    no file of core/api or core/sql is past 600 lines: a file a person reads whole
  class    every table core/sql makes has its class in core_table_class() (core/sql/operating/classes.sql), and every class names a table.
           A table in a schema of its own that the program making it drops itself (the carry's lists, carry_from.*) is no table of a base
  history  only the functions in READS_HISTORY read fact: current state is read where it is kept, never out of history
  locks    an advisory lock taken by a bare number is one of LOCKS, each naming what it holds still
  fills    there is no fill: no function of core/sql is named …fill or …fill_more
  kinds    the core names no package kind (core/api and core/sql): a package's words live in the package, but KINDS_NAMED
A list here only says what is true now: a name that is found and not listed fails, and so does one listed and no longer found.
Upgrade steps (core/sql/steps) are not scanned: a new brain is not made of them. Exit 1 on any FAIL."""
import os, re, sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIMIT = 600
TABLE = re.compile(r"^CREATE (?:UNLOGGED )?TABLE (?:IF NOT EXISTS )?(?:public\.)?([a-z_0-9]+)(?![a-z_0-9.])", re.M)
CLASSED = re.compile(r"^\s*\('([a-z_0-9]+)', '(?:truth|now|work|made)'", re.M)
FUNC = re.compile(r"^CREATE (?:OR REPLACE )?FUNCTION (?:public\.)?([a-z_0-9.]+)\(.*?\$([a-z_]*)\$(.*?)\$\2\$", re.M | re.S)
READS_FACT = re.compile(r"\b(?:FROM|JOIN)\s+(?:public\.)?(?:fact|fact_all)\b", re.I)
LOCK = re.compile(r"advisory_(?:xact_)?lock(?:_shared)?\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)")
KINDS = [r"\bMeeting\b", r"\bTranscript\b", r"\bVexaUser\b", r"\bCalendar\b", r"\bBillingAccount\b", r"\bCharge\b", r"\bCredit\b",
         r"\bTicket\b", r"\bCard\b"]

KINDS_NAMED = {   # a file that may name one package kind, with why
    "core/api/agent/live_notes.py \\bMeeting\\b": "the cloud agent beside the core: its work is notes of a live meeting",
}
READS_HISTORY = {   # the functions that may read fact, each with why history is its answer
    "consent_open_set": "a consent is opened by its facts",
    "core_apply_in_events": "a release applied, told by its facts",
    "core_cap_charge": "what a cap already charged",
    "core_change_read": "the change stream itself",
    "core_consent_open_from_facts": "a made table's rebuild",
    "core_end_cascade": "an end follows the record's history",
    "core_end_halves": "the other half of a tie's history",
    "core_erase_hooks": "an erase takes every fact",
    "core_erase_locked": "an erase takes every fact",
    "core_erase_self": "an erase takes every fact",
    "core_erase_stop": "an erase takes every fact",
    "core_erased": "what an erase left",
    "core_events_end": "outside events are facts",
    "core_filing_stale": "a filing's own statements",
    "core_groups_touched": "the worker's window over the stream",
    "core_hand_acts": "whose hand acted, by the facts",
    "core_item_done": "a queue item's result is a fact",
    "core_key_check": "a key's own statements",
    "core_kind_warn": "what a kind's writes said",
    "core_made_here": "the facts a release made",
    "core_node_end_from_facts": "a made table's rebuild",
    "core_node_key_from_facts": "a made table's rebuild",
    "core_node_rev_check": "earlier texts against their edits",
    "core_nodes_far": "a reader asks a record's history",
    "core_nodes_read": "a reader asks a record's history",
    "core_queue_open_check": "a made table's check",
    "core_queue_open_rebuild": "a made table's rebuild",
    "core_rec_facts": "the record's own history, asked for",
    "core_release_marks": "a release's own statements",
    "core_release_stage": "a release's own statements",
    "core_report.size_rows": "the report counts history",
    "core_report.verify_report": "the report counts history",
    "core_right_end_from_facts": "a made table's rebuild",
    "core_right_end_redo": "a made table's rebuild",
    "core_run_newer": "the worker's window over the stream",
    "core_sight_left": "sight a carry or erase left",
    "core_stranded": "records whose writer is gone",
    "core_table_late": "the report's look at ends",
    "core_tools_moved": "the worker's window over the stream",
    "fact_append_only": "the guard of fact itself",
    "fact_rights_gone": "the guard of fact itself",
    "pg_temp.stream_place": "the stream's place, asked once",
}
LOCKS = {   # bare advisory lock numbers, each with what it holds still
    "7001": "member ties: who joins a group",
    "7005": "filings: what is filed where",
    "7110": "kind 110 ties of a release",
    "7120": "the stream mark's upkeep, one at a time",
}

def files():
    for d in (os.path.join(REPO, "core", "api"), os.path.join(REPO, "core", "sql")):
        for root, dirs, fs in os.walk(d):
            dirs[:] = [x for x in dirs if x != "steps" and not x.startswith((".", "__"))]
            yield from (os.path.join(root, f) for f in fs if f.endswith((".py", ".sql")))

def listed(found, known):
    return "found, not listed: %s; listed, not found: %s" % (sorted(found - set(known)), sorted(set(known) - found))

texts = {p: open(p, encoding="utf-8", errors="replace").read() for p in files()}
sql = [t for p, t in texts.items() if p.endswith(".sql")]
funcs = [(m.group(1), m.group(3)) for t in sql for m in FUNC.finditer(t)]
long_ = sorted("%s (%d)" % (os.path.relpath(p, REPO), t.count("\n")) for p, t in texts.items() if t.count("\n") > LIMIT)
tables = {m.group(1) for t in sql for m in TABLE.finditer(t)}
classed = set(CLASSED.findall(texts.get(os.path.join(REPO, "core", "sql", "operating", "classes.sql"), "")))
readers = {n for n, body in funcs if READS_FACT.search(body)}
locks = {",".join(x for x in m.groups() if x) for t in sql for m in LOCK.finditer(t)}
fills = sorted(n for n, _ in funcs if re.search(r"fill(_more)?$", n))
kinds = sorted("%s %s" % (os.path.relpath(p, REPO), w) for p, t in texts.items() for w in KINDS if re.search(w, t))
rows = [("short", not long_, "past %d lines: %s" % (LIMIT, ", ".join(long_))),
        ("class", tables == classed, "no class: %s; a class with no table: %s" % (sorted(tables - classed), sorted(classed - tables))),
        ("history", readers == set(READS_HISTORY), listed(readers, READS_HISTORY)),
        ("locks", locks == set(LOCKS), listed(locks, LOCKS)),
        ("fills", not fills, "a fill: %s" % fills),
        ("kinds", set(kinds) == set(KINDS_NAMED), listed(set(kinds), KINDS_NAMED))]
for name, ok, why in rows: print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " · " + why))
sys.exit(0 if all(ok for _, ok, _ in rows) else 1)
