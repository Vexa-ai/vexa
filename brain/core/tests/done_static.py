"""done_static.py · five properties of the core that a grep can prove. No database, no network. Each line it prints carries the check's
number:
  13 the core knows no package: core/api and core/sql name no package kind, tool, fixed package key, account content (account.new,
     first_grant), automation number or depth, outside the allow-list in done_static.json (file, word, how many times)
  25 no core module past 600 lines: every core/api and core/sql file over 600 lines is on the shrink-only list in done_static.json, at or
     below its recorded size; the list may only shrink
  40 every table has a class: a CREATE TABLE in core/sql (steps apart) has a row in core_table_class() (core/sql/operating/classes.sql), unless
     it is on the list "unclassed"; a row of core_table_class() names a table that exists
  41 only listed functions read history: a function in core/sql that reads fact (or fact_all) is on the list "reads_fact"
  42 no lock is brain-wide by a bare number: an advisory lock taken with numbers only is on the list "bare_locks"
  43 every fill asks core_fill_may first: a function whose name ends in fill or fill_more calls it, unless it is on the list
     "fills_unasked" with the reason it needs none
     The lists of 40, 41, 42 and 43 may only shrink: a name on one that no longer holds is a failure, so it is taken off.
Scoreboard mode (default): prints each line PASS / OPEN (a known, listed debt) / FAIL (new: a file grew, a new name appeared), exits 1
only on FAIL, so a regression fails the run and the remaining debt shows without failing on it. --strict: OPEN fails too.
--record writes the present numbers as the lists."""
import os, re, sys, json

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CORE = [os.path.join(REPO, "core", "api"), os.path.join(REPO, "core", "sql")]
LIMIT = 600
STRICT = "--strict" in sys.argv[1:]
LISTS = os.path.join(os.path.dirname(__file__), "done_static.json")   # the shrink-only list and the allow-list
# words the core must not know (check 13): package kinds, package tools, fixed package keys, account contents, numbers and depth
WORDS = [r"\bMeeting\b", r"\bTranscript\b", r"\bVexaUser\b", r"\bCalendar\b", r"\bBillingAccount\b", r"\bCharge\b", r"\bCredit\b",
         r"\bTicket\b", r"\bCard\b", r"account\.new", r"first_grant", r"\bin_depth\b", r"worker:automations"]

def files():
    for d in CORE:
        for root, dirs, fs in os.walk(d):
            if d.endswith("sql") and "steps" in dirs: dirs.remove("steps")          # upgrade steps are not scanned: they are not what a new brain is made of
            for f in sorted(fs):
                if f.endswith((".py", ".sql")) and not f.endswith("_test.py"): yield os.path.join(root, f)

def rel(p): return os.path.relpath(p, REPO)

CLASSES = os.path.join(REPO, "core", "sql", "operating", "classes.sql")
TABLE = re.compile(r"^CREATE (?:UNLOGGED )?TABLE (?:IF NOT EXISTS )?(?:public\.)?([a-z_0-9]+)", re.M)
CLASSED = re.compile(r"^\s*\('([a-z_0-9]+)', '(?:truth|now|work|made)'", re.M)
FUNC = re.compile(r"^CREATE (?:OR REPLACE )?FUNCTION (?:public\.)?([a-z_0-9.]+)\(.*?\$([a-z_]*)\$(.*?)\$\2\$", re.M | re.S)
READS_FACT = re.compile(r"\b(?:FROM|JOIN)\s+(?:public\.)?(?:fact|fact_all)\b", re.I)
LOCK = re.compile(r"advisory_(?:xact_)?lock(?:_shared)?\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)")

def sql_texts(): return [(p, open(p, encoding="utf-8", errors="replace").read()) for p in files() if p.endswith(".sql")]

def tables(): return {m.group(1) for _, t in sql_texts() for m in TABLE.finditer(t)}
def classed(): return set(CLASSED.findall(open(CLASSES).read())) if os.path.exists(CLASSES) else set()
def fact_readers(): return {m.group(1) for _, t in sql_texts() for m in FUNC.finditer(t) if READS_FACT.search(m.group(3))}
def unasked_fills(): return {m.group(1) for _, t in sql_texts() for m in FUNC.finditer(t)
                             if re.search(r"fill(_more)?$", m.group(1)) and "core_fill_may(" not in m.group(3)}
def bare_locks(): return {",".join(x for x in m.groups() if x) for _, t in sql_texts() for m in LOCK.finditer(t)}

def shrink_only(row, check, present, listed, what):
    """present: names the check finds; listed: the list. Found and listed: OPEN. Found, not listed: FAIL. Listed, not found: FAIL."""
    for n in sorted(present): row("OPEN" if n in listed else "FAIL", check, "%s %s%s" % (what, n, "" if n in listed else ", not on the list"))
    for n in sorted(set(listed) - present): row("FAIL", check, "%s is on the list and holds no more: take it off" % n)

def main():
    lists = json.load(open(LISTS)) if os.path.exists(LISTS) else {"oversize": {}, "names": {}}
    rows, fail = [], False
    def row(state, done, what):
        nonlocal fail
        rows.append((state, done, what)); fail |= state == "FAIL" or (STRICT and state == "OPEN")
    for p in files():
        n = sum(1 for _ in open(p, encoding="utf-8", errors="replace"))
        cap = lists["oversize"].get(rel(p))
        if n <= LIMIT: state = "PASS" if cap is None else "FAIL"   # a file back under the limit must leave the list (it only shrinks)
        elif cap is None: state = "FAIL"
        else: state = "OPEN" if n <= cap else "FAIL"
        if state != "PASS": row(state, 25, "%s: %d lines (limit %d%s)" % (rel(p), n, LIMIT, "" if cap is None else ", listed at %d" % cap))
    for p in files():
        text = open(p, encoding="utf-8", errors="replace").read()
        for wd in WORDS:
            k = len(re.findall(wd, text))
            if not k: continue
            cap = lists["names"].get("%s %s" % (rel(p), wd))
            row("OPEN" if cap is not None and k <= cap else "FAIL", 13, "%s names %s %d time(s)%s" % (rel(p), wd, k, "" if cap is None else ", listed at %d" % cap))
    have, known = tables(), classed()
    shrink_only(row, 40, have - known, lists.get("unclassed", []), "a table with no class:")
    for n in sorted(known - have): row("FAIL", 40, "core_table_class() names %s, which no file makes" % n)
    shrink_only(row, 41, fact_readers(), lists.get("reads_fact", []), "a function that reads history:")
    shrink_only(row, 42, bare_locks(), lists.get("bare_locks", []), "an advisory lock by a bare number:")
    shrink_only(row, 43, unasked_fills(), lists.get("fills_unasked", {}), "a fill that does not ask core_fill_may:")
    for state, done, what in rows: print("%-4s check %d · %s" % (state, done, what))
    o, f_ = sum(1 for r in rows if r[0] == "OPEN"), sum(1 for r in rows if r[0] == "FAIL")
    print("done_static: %d open (known debt), %d new (fail)%s" % (o, f_, ", strict" if STRICT else ""))
    if "--record" in sys.argv[1:]:   # write the present numbers as the lists (in a reviewed change only: the lists may only shrink after this)
        out = {"oversize": {rel(p): sum(1 for _ in open(p, encoding="utf-8", errors="replace")) for p in files()
                            if sum(1 for _ in open(p, encoding="utf-8", errors="replace")) > LIMIT},
               "names": {"%s %s" % (rel(p), wd): len(re.findall(wd, open(p, encoding="utf-8", errors="replace").read()))
                         for p in files() for wd in WORDS if re.search(wd, open(p, encoding="utf-8", errors="replace").read())},
               "unclassed": sorted(tables() - classed()), "reads_fact": sorted(fact_readers()), "bare_locks": sorted(bare_locks()),
               "fills_unasked": lists.get("fills_unasked", {})}
        json.dump(out, open(LISTS, "w"), indent=1, sort_keys=True); print("recorded", LISTS); return 0
    return 1 if fail else 0

if __name__ == "__main__": sys.exit(main())
