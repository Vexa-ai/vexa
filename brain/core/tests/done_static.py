"""done_static.py · two properties of the core that a grep can prove. No database, no network. Each line it prints carries the check's
number:
  13 the core knows no package: core/api and core/sql name no package kind, tool, fixed package key, account content (account.new,
     first_grant), automation number or depth, outside the allow-list in done_static.json (file, word, how many times)
  25 no core module past 600 lines: every core/api and core/sql file over 600 lines is on the shrink-only list in done_static.json, at or
     below its recorded size; the list may only shrink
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
    for state, done, what in rows: print("%-4s check %d · %s" % (state, done, what))
    o, f_ = sum(1 for r in rows if r[0] == "OPEN"), sum(1 for r in rows if r[0] == "FAIL")
    print("done_static: %d open (known debt), %d new (fail)%s" % (o, f_, ", strict" if STRICT else ""))
    if "--record" in sys.argv[1:]:   # write the present numbers as the lists (in a reviewed change only: the lists may only shrink after this)
        out = {"oversize": {rel(p): sum(1 for _ in open(p, encoding="utf-8", errors="replace")) for p in files()
                            if sum(1 for _ in open(p, encoding="utf-8", errors="replace")) > LIMIT},
               "names": {"%s %s" % (rel(p), wd): len(re.findall(wd, open(p, encoding="utf-8", errors="replace").read()))
                         for p in files() for wd in WORDS if re.search(wd, open(p, encoding="utf-8", errors="replace").read())}}
        json.dump(out, open(LISTS, "w"), indent=1, sort_keys=True); print("recorded", LISTS); return 0
    return 1 if fail else 0

if __name__ == "__main__": sys.exit(main())
