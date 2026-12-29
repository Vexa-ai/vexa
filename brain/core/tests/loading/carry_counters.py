"""carry leaves every counter of the new base above every number it gave, so a write after the carry is the newest by number.

Needs a server at PGURL (a superuser, no brain on it), psql, and the dump at CARRY_OLDER_SQL (as carry.py).
  - an older base whose counters were never called (rows put in by COPY, as the fill's passing base is): the carry stops, «counter_empty»,
    and opens nothing
  - an older base with its counters: the carry passes with check:counters 0, and a delete-off, an erase resume, a verified_email and a
    grant change written after it, each over an older one of the same person written before it, are what the code reads as the latest:
    signin/account_end.py OWN_FACTS, erase/__init__.py LATEST, signin/new_account.py (verified_email), runs/step_kinds/step_values.py
    (grants), each read here by its own ORDER BY
  - the counters' read fails (carrying/counters made to fail, in a copy of the tree): the carry stops, «counters_unread», never passes silent
  - the new base holds a sequence the six do not name: the carry stops at check counters_named
"""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SQL = os.path.abspath(os.path.join(HERE, "..", "..", "sql"))
OLDER = os.environ.get("CARRY_OLDER_SQL", "")
if not OLDER or not os.path.isfile(OLDER):
    print("skipped: carry_counters was not tested: CARRY_OLDER_SQL names no dump of an older base", flush=True); sys.exit(0)
URL = os.environ["PGURL"]
ENV = {k: v for k, v in os.environ.items() if k != "PSQL"}


def at(db): return URL.rsplit("/", 1)[0] + "/" + db
def psql(db, sql): return subprocess.run(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", at(db), "-c", sql], capture_output=True, text=True, timeout=60)
def carry(sql=SQL): return subprocess.run([os.path.join(sql, "carry"), at("cc_older"), at("cc_newer")], capture_output=True, text=True, timeout=170, env=ENV)
def make(db): return subprocess.run([os.path.join(SQL, "create-database.sh"), "--tables", at(db)], capture_output=True, text=True, timeout=120, env=ENV)


def fresh(never_called):
    for db in ("cc_older", "cc_newer"): psql("postgres", "DROP DATABASE IF EXISTS %s" % db); psql("postgres", "CREATE DATABASE %s" % db)
    make("cc_newer")
    subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", at("cc_older"), "-f", OLDER], check=True, timeout=120, capture_output=True)
    psql("cc_older", "SET session_replication_role = replica; SET ROLE core_owner; " + OLD_FACTS)
    if never_called:
        psql("cc_older", "SELECT setval(c.oid, 1, false) FROM pg_class c WHERE c.relkind = 'S' AND c.relnamespace = 'public'::regnamespace")
    psql("postgres", "REVOKE CONNECT ON DATABASE cc_older FROM PUBLIC, core_app")


PERSON = "(SELECT id FROM node WHERE body LIKE '%\"kind\":\"Person\"%' OR body LIKE '%\"kind\": \"Person\"%' ORDER BY id LIMIT 1)"
FACTS = lambda tag: (
    "INSERT INTO fact (node, body, source, by) SELECT p.id, x.b::jsonb || jsonb_build_object('tag', '%s'), x.s, p.id FROM %s p(id), (VALUES"
    " ('{\"kind\":\"%s\"}', 'signin'), ('{\"op\":\"%s\"}', 'erase'), ('{\"kind\":\"verified_email\",\"email\":\"%s@example.test\"}', 'signin'),"
    " ('{\"kind\":\"grant\",\"to\":\"%s\"}', 'core')) x(b, s)") % (tag, "(SELECT " + PERSON + ")", "delete-start" if tag == "old" else "delete-off",
                                                                     "begin" if tag == "old" else "resume", tag, tag)
OLD_FACTS = FACTS("old")
READS = {   # each as the code orders it
    "delete (account_end OWN_FACTS)": "SELECT body->>'tag' FROM fact WHERE node = %s AND source = 'signin' AND by = node AND body->>'kind' IN ('delete-start', 'delete-off', 'delete-run') ORDER BY id DESC LIMIT 1",
    "erase (erase LATEST)": "SELECT body->>'tag' FROM fact s WHERE s.node = %s AND s.source = 'erase' AND s.body->>'op' IN ('begin', 'resume') ORDER BY s.id DESC LIMIT 1",
    "verified_email (new_account)": "SELECT body->>'tag' FROM fact WHERE node = %s AND source = 'signin' AND by = node AND body->>'kind' = 'verified_email' ORDER BY id DESC LIMIT 1",
    "grant (step_values)": "SELECT body->>'tag' FROM fact WHERE node = %s AND body->>'kind' = 'grant' ORDER BY id DESC LIMIT 1",
}


def main():
    wrong = []
    try:
        fresh(never_called=True)
        r = carry()
        if r.returncode == 0 or not re.search(r"^stop \S+ \S+ \d+ counter_empty$", r.stderr, re.M):
            wrong.append("a base whose counters were never called was carried: exit %s %s" % (r.returncode, r.stderr.strip()[-200:]))
            if r.returncode == 0:   # what it then does: writes after it are older by number than what it carried
                psql("cc_newer", "SET session_replication_role = replica; SET ROLE core_owner; " + FACTS("new"))
                for name, q in READS.items():
                    got = psql("cc_newer", "SET ROLE core_owner; " + q % PERSON).stdout.strip()
                    if got != "new": wrong.append("on that base, %s after the carry reads the %r one" % (name, got))
        fresh(never_called=False)
        r = carry(); lines = r.stdout.splitlines()
        if r.returncode != 0 or not any(l.startswith("check:counters 0 ") for l in lines):
            wrong.append("the company was not carried with check:counters 0: %s%s" % (r.stdout[-400:], r.stderr))
        psql("cc_newer", "SET session_replication_role = replica; SET ROLE core_owner; " + FACTS("new"))
        for name, q in READS.items():
            got = psql("cc_newer", "SET ROLE core_owner; " + q % PERSON).stdout.strip()
            if got != "new": wrong.append("%s after the carry reads the %r one" % (name, got))
        fresh(never_called=False)   # the read fails: in a copy of the tree, carrying/counters asks for what is not there
        tmp = tempfile.mkdtemp()
        try:
            shutil.copytree(os.path.dirname(SQL), os.path.join(tmp, "core"), ignore=shutil.ignore_patterns("tests", "api", "__pycache__"))
            with open(os.path.join(tmp, "core", "sql", "carrying", "counters"), "w") as f: f.write("SELECT 1 / 0;\n")
            r = carry(os.path.join(tmp, "core", "sql"))
        finally: shutil.rmtree(tmp, ignore_errors=True)
        if r.returncode == 0 or not re.search(r"counters_unread", r.stderr):
            wrong.append("a failed read of the counters did not stop the carry: exit %s %s" % (r.returncode, r.stderr.strip()[-200:]))
        fresh(never_called=False)   # a sequence the six do not name
        psql("cc_newer", "SET ROLE core_owner; CREATE SEQUENCE public.unnamed_seq")
        r = carry()
        if r.returncode == 0 or not re.search(r"counters_named", r.stderr):
            wrong.append("a sequence the six do not name did not stop the carry: exit %s %s" % (r.returncode, r.stderr.strip()[-200:]))
    finally:
        for db in ("cc_older", "cc_newer"): psql("postgres", "DROP DATABASE IF EXISTS %s" % db)
    print("\n".join("FAIL " + w for w in wrong) or "PASS carry_counters: every counter above its numbers; writes after the carry are the latest")
    return 1 if wrong else 0


if __name__ == "__main__": sys.exit(main())
