"""The files of core/sql, without a database: every file is listed once, the ledger ends at today's files and has no hole."""
import os, re, subprocess, sys

SQL = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "sql"))


def installer(what): return subprocess.run([os.path.join(SQL, "create-database.sh"), what], capture_output=True, text=True)


def ledger():
    """[(step, hash)] in the order it was written"""
    with open(os.path.join(SQL, "steps", "ledger")) as f:
        return [(int(n), sha) for n, sha in (line.split() for line in f if line.strip() and not line.startswith("#"))]


def starts_from(step):
    with open(os.path.join(SQL, "steps", "%d.sql" % step)) as f:
        return re.search(r"^-- from_sql: *([0-9a-f]+)", f.read(), re.M).group(1)


def main():
    wrong, listed, now, steps = [], installer("--check"), installer("--hash").stdout.strip(), ledger()
    if listed.returncode: wrong.append(listed.stderr)
    if steps[-1][1] != now: wrong.append("the ledger ends at %s, the files are %s: a changed file needs a step (steps/new-step)" % (steps[-1], now))
    if [n for n, _ in steps] != list(range(1, len(steps) + 1)): wrong.append("the ledger's steps do not follow one another")
    wrong += ["steps/%d.sql starts from %s, step %d is %s" % (n, starts_from(n), n - 1, before)
              for (_, before), (n, _) in zip(steps, steps[1:]) if starts_from(n) != before]
    print("\n".join("FAIL " + w for w in wrong) or "PASS core/sql %s is step %d" % (now, steps[-1][0]))
    return 1 if wrong else 0


if __name__ == "__main__": sys.exit(main())
