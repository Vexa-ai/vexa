"""core/tests/runner/collect.py <repo> <seconds>: merge every test's result into the one result the stand expects ($RESULTS/CHECK.json)."""
import glob, json, os, sys
from harness import result
repo, secs = sys.argv[1], int(sys.argv[2]); R = os.environ["RESULTS"]
times = {l.split()[0]: (int(l.split()[1]), int(l.split()[2])) for l in open(os.path.join(R, "check-times.txt"))} if os.path.exists(os.path.join(R, "check-times.txt")) else {}
tests = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(repo, "core", "tests", "[0-9][0-9]_*.py")))
only = os.environ.get("CHECK_ONLY", "").split()
rows = []; ok = True
for t in tests:
    if only and t.split("_")[0] not in only:
        rows.append(dict(test=t, result="NOT RUN")); continue
    f = os.path.join(R, "check-%s.json" % t)
    if not os.path.exists(f):
        rows.append(dict(test=t, result="ERROR", detail="no result file (exit %s); see results/check-%s.out" % (times.get(t, ("?",))[0], t))); ok = False; continue
    r = json.load(open(f)); ok = ok and r["pass"] is True and times.get(t, (1,))[0] == 0
    rows.append(dict(test=t, result="PASS" if r["pass"] else "FAIL", checks="%d/%d" % (r["checks_passed"], r["checks_total"]), seconds=times.get(t, (0, 0))[1],
                     headline=r["headline"], failing=[c["check"] for c in r["checks"] if not c["ok"]], numbers=r.get("numbers", {}), conditions=r.get("conditions", "")))
print()
for r in rows:
    print("%-7s %-14s %-9s %4ss  %s" % (r["result"], r["test"], r.get("checks", ""), r.get("seconds", ""), r.get("headline", r.get("detail", ""))))
    for f in r.get("failing", []): print("          failing: " + f)
partial = bool(only)
passed = None if partial else ok
head = "%s: %d tests, %d checks, %d s" % ("PARTIAL RUN (CHECK_ONLY), not a pass" if partial else ("PASS" if ok else "FAIL"),
       sum(1 for r in rows if r["result"] != "NOT RUN"), sum(int(r["checks"].split("/")[1]) for r in rows if "checks" in r), secs)
print("\n" + head)
result(passed if not (partial and not ok) else False, head, dict(tests=rows, seconds=secs),
       "every act under test is plain SQL by role core_app with the caller in the transaction setting core.caller; the owner is used only for setup and "
       "independent comparison; a fresh Postgres 16 container per run; synchronous_commit off: no durable-write claim")
