"""The files of core/sql, without a database: every file is listed once, the ledger ends at today's files and has no hole. Step 1 is
the schema the steps begin from and has no file."""
import os, re, subprocess, sys

SQL = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "sql"))


def installer(what): return subprocess.run([os.path.join(SQL, "create-database.sh"), what], capture_output=True, text=True)


def ledger():
    """[(step, hash)] in the order it was written"""
    with open(os.path.join(SQL, "steps", "ledger")) as f:
        return [(int(w[0]), w[1]) for w in (line.split() for line in f if line.strip() and not line.startswith("#"))]


def first_name():
    """the name the ledger's first line gives the schema the steps begin from"""
    with open(os.path.join(SQL, "steps", "ledger")) as f: return next(l for l in f if l.strip() and not l.startswith("#")).split()[2]


def schema_name():
    with open(os.path.join(SQL, "operating", "classes.sql")) as f: return re.search(r"core_schema\(\).*?SELECT '([^']+)'", f.read()).group(1)


def starts_from(step):
    with open(os.path.join(SQL, "steps", "%d.sql" % step)) as f:
        return re.search(r"^-- from_sql: *([0-9a-f]+)", f.read(), re.M).group(1)


def with_backslash(steps):
    """the steps that hold a backslash: a tool that sends a step to a server may read it as a sign of its own (write chr(92))"""
    held = []
    for n, _ in steps:
        with open(os.path.join(SQL, "steps", "%d.sql" % n)) as f:
            if "\\" in f.read(): held.append(n)
    return held


def main():
    wrong, listed, now, steps = [], installer("--check"), installer("--hash").stdout.strip(), ledger()
    if listed.returncode: wrong.append(listed.stderr)
    if len(steps) > 1 and steps[-1][1] != now: wrong.append(   # step 1 alone is the beginning: the schema of whatever the files are until a second step
        "the ledger ends at %s, the files are %s: a changed file needs a step (steps/new-step)" % (steps[-1], now))
    if [n for n, _ in steps] != list(range(1, len(steps) + 1)): wrong.append("the ledger's steps do not follow one another")
    if first_name() != schema_name(): wrong.append("the ledger's first line names %s, core_schema() says %s" % (first_name(), schema_name()))
    wrong += ["steps/%d.sql starts from %s, step %d is %s" % (n, starts_from(n), n - 1, before)
              for (_, before), (n, _) in zip(steps, steps[1:]) if starts_from(n) != before]
    wrong += ["steps/%d.sql holds a backslash: write chr(92)" % n for n in with_backslash(steps[1:])]
    print("\n".join("FAIL " + w for w in wrong) or "PASS core/sql %s is step %d" % (now, steps[-1][0]))
    return 1 if wrong else 0


if __name__ == "__main__": sys.exit(main())
