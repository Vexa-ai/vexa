"""carry moves the records of an older brain into a new database made from these files, and leaves the older one as it was.

The older brain is a dump at the path in CARRY_OLDER_SQL (a base at step 146 holding an invented company); it is not kept in the
repository. Without it, this file says in one line that it did not run and why, and ends green; core/tests/run shows that line.

Needs a server at PGURL (a superuser, no brain on it), psql, and nothing else: two databases are made on it and dropped after.
  - the copy goes in many small pieces of one sequential read, and the author of the most records edited their own record last
  - the older one is a brain at step 146 holding the invented company, loaded from the dump at CARRY_OLDER_SQL
  - carry refuses a new database that already holds records, and an older one somebody else is connected to; under a name of its
    own (not «carry») it still carries
  - carry --beside, the trial, carries while somebody is connected to the older one, says «beside» first and in words last that it is
    never to be switched to, and leaves the new one shut
  - the new database is shut to the application from the carry's start until every check is 0, and open to it after
  - carry of the company passes, every check 0, the newest slot each automation queued is the same, and the older database holds
    the same rows as before it
  - the 146 worker's place (run_kept, a transaction lo) becomes a position: every carried fact the worker had not read is in the
    stream above it, once, and none it had read; the worker never begins from now
  - the new database takes the older one's own settings: its connection limit and what is set for it (live: 21, synchronous_commit on)
  - every schema of the older base but public is named with its decision (brain_deploy, install_record, core_backup, core_report)
  - repeats: of the mapped facts A A B A A on one record, read by the worker, the second A stays behind and the last A, named as a cause,
    is kept (A B A A); an edit after the worker's place is given again
  - a finished queue item, the machine's own work, stays behind with its creator row: the carry copies core_creator only for the
    records it keeps, so the creator's foreign key goes back on
"""
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SQL = os.path.abspath(os.path.join(HERE, "..", "..", "sql"))
OLDER = os.environ.get("CARRY_OLDER_SQL", "")
if not OLDER or not os.path.isfile(OLDER):
    print("skipped: carry was not tested: CARRY_OLDER_SQL names no dump of an older base (it is not kept in the repository)", flush=True)
    sys.exit(0)
URL = os.environ["PGURL"]
ENV = {k: v for k, v in os.environ.items() if k != "PSQL"}
ENV.update(PIECE_PAGES="8", AT_ONCE="8", CARRY_REST="0.001")   # 64 KB a piece: a record's author lies in another piece   # carry and the install reach the bases at URL by the psql on the path


ITEM = "00000000-0000-4000-8000-0000000000d1"
LEFT_ITEM = (f"INSERT INTO node (id, body, by) VALUES ('{ITEM}', '{{\"kind\":\"QueueItem\",\"automation\":\"carry-test\",\"slot\":\"s1\"}}', core_worker());"
             f"INSERT INTO link (src, dst, kind, by) VALUES ('{ITEM}', core_key_id_of(core_operator(), 'worker:queue'), 5, core_worker());"
             f"INSERT INTO fact (node, body, source, by) VALUES ('{ITEM}', '{{\"op\":\"done\"}}', 'queue', core_worker());"
             f"INSERT INTO core_creator (node, holder) VALUES ('{ITEM}', core_worker())")


MAPPED = "INSERT INTO fact (node, body, source, by) VALUES (core_operator(), '{\"kind\":\"mapped\",\"mapping\":\"m1\",\"fields\":{\"v\":\"%s\"}}', 'broker:test', core_operator());"
REPEATS = "".join(MAPPED % v for v in "AABAA") + (
    "INSERT INTO fact (node, body, source, by) SELECT core_operator(), jsonb_build_object('op', 'note', 'cause', jsonb_build_object('event', max(id)::text)), 'core', core_operator()"
    " FROM fact WHERE source = 'broker:test'")
PLACE = "UPDATE run_kept SET body = jsonb_build_object('kind', 'stream_place', 'lo', pg_current_xact_id()::text) WHERE slot = 'stream_place'"
WAITING = "INSERT INTO fact (node, body, source, by) VALUES (core_operator(), '{\"op\":\"note\",\"text\":\"waits at the carry\"}', 'core', core_operator())"


def psql(db, sql): return subprocess.run(["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", at(db), "-c", sql], capture_output=True, text=True, timeout=60)
def at(db): return URL.rsplit("/", 1)[0] + "/" + db
def carry(*how, name=""): return subprocess.run([os.path.join(SQL, "carry"), *how, at("carry_older") + name, at("carry_newer") + name], capture_output=True, text=True, timeout=180, env=ENV)
def make(db): return subprocess.run([os.path.join(SQL, "create-database.sh"), "--tables", at(db)], capture_output=True, text=True, timeout=120, env=ENV)


def may_connect(db): return psql("postgres", "SELECT has_database_privilege('core_app', '%s', 'CONNECT')" % db).stdout.strip()


def slots(db): return psql(db, "SET ROLE core_owner; SELECT string_agg(automation || ' ' || slot, ',' ORDER BY automation) FROM run_due WHERE slot IS NOT NULL").stdout


def truth(db):
    return psql(db, "SET ROLE core_owner; SELECT (SELECT count(*) FROM node) || ' ' || (SELECT count(*) FROM link) || ' ' || (SELECT count(*) FROM fact)").stdout


def main():
    wrong = []
    for db in ("carry_older", "carry_newer"): psql("postgres", "DROP DATABASE IF EXISTS %s" % db); psql("postgres", "CREATE DATABASE %s" % db)
    try:
        make("carry_newer")   # first: it makes the core_ roles the older base's objects belong to
        subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", at("carry_older"), "-f", OLDER], check=True, timeout=120, capture_output=True)
        # the author of the most records edits their own record last: it now lies on a later page than what they wrote
        psql("carry_older", "SET session_replication_role = replica; UPDATE node SET body = body WHERE id = (SELECT by FROM node WHERE by <> id GROUP BY by ORDER BY count(*) DESC LIMIT 1)")
        for q in (REPEATS, PLACE, WAITING): psql("carry_older", "SET session_replication_role = replica; SET ROLE core_owner; " + q)
        before, due = truth("carry_older"), slots("carry_older")
        before = " ".join(before.split()[:2] + [str(int(before.split()[2]) - 1)]) + "\n"   # the one repeat stays behind
        # a finished queue item, with its tie to the queue, its «done» and its creator row: the machine's own work, left behind
        psql("carry_older", "SET session_replication_role = replica; SET ROLE core_owner; " + LEFT_ITEM)
        older = truth("carry_older")
        lo = psql("carry_older", "SET ROLE core_owner; SELECT body->>'lo' FROM run_kept WHERE slot = 'stream_place'").stdout.strip()
        psql("carry_older", "CREATE SCHEMA core_backup; CREATE TABLE core_backup.node_1 (id uuid); CREATE SCHEMA install_record; CREATE TABLE install_record.install (id int)")
        psql("postgres", "ALTER DATABASE carry_older CONNECTION LIMIT 21"); psql("postgres", "ALTER DATABASE carry_older SET synchronous_commit = on")
        psql("postgres", "REVOKE CONNECT ON DATABASE carry_older FROM PUBLIC, core_app")   # who runs the carry shuts the older door (carry's head)

        held = subprocess.Popen(["psql", "-X", "-d", at("carry_older"), "-c", "SELECT pg_sleep(30)"], stdout=subprocess.DEVNULL)
        try:
            r = carry("--beside")
            said = r.stdout.splitlines()
            if r.returncode != 0 or not said or said[0].split()[0] != "beside" or not said[-2].startswith("done 0 ") or not said[-1].startswith("beside: ") or "never to be switched to" not in said[-1]: wrong.append("the trial beside did not carry: %s%s" % (r.stdout[-600:], r.stderr))
        finally: psql("postgres", "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'carry_older' AND application_name = 'psql'"); held.wait()
        if may_connect("carry_newer") != "f": wrong.append("a trial's new database was opened to the application")
        psql("postgres", "DROP DATABASE carry_newer"); psql("postgres", "CREATE DATABASE carry_newer"); make("carry_newer")

        held = subprocess.Popen(["psql", "-X", "-d", at("carry_older"), "-c", "SELECT pg_sleep(20)"], stdout=subprocess.DEVNULL)
        for _ in range(50):
            if psql("postgres", "SELECT count(*) FROM pg_stat_activity WHERE datname = 'carry_older'").stdout.strip() != "0": break
            subprocess.run(["sleep", "0.1"])
        try:
            r = carry()
            if r.returncode == 0 or not re.search(r"^stop \S+ \S+ \d+ door_open$", r.stderr, re.M): wrong.append("an older database with somebody connected was carried: %s" % r.stderr)
        finally: psql("postgres", "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'carry_older'"); held.wait()
        if may_connect("carry_newer") != "f": wrong.append("a carry that stopped left the new database open to the application")

        r = carry(name="?application_name=a-door-of-its-own")   # its sessions go by the name whoever runs it gives them
        lines = r.stdout.splitlines()
        if r.returncode != 0 or not lines or not lines[-1].startswith("done 0 "): wrong.append("the company was not carried: %s%s" % (r.stdout, r.stderr))
        if any(not re.fullmatch(r"\S+ \d+ \d+", l) for l in lines) or len(lines) > 400: wrong.append("the carry printed another form: %s" % lines[:5])
        named = sorted(l.split()[0] for l in lines if l.startswith("schema:"))
        if named != ["schema:brain_deploy:by_lane_carry", "schema:core_backup:left_with_the_older_base", "schema:core_report:made_again", "schema:install_record:by_lane_carry"]:
            wrong.append("the older base's schemas were not each named and decided: %s" % named)
        if any(l.split()[0] in ("sees_more", "changes_more") and l.split()[1] != "0" for l in lines): wrong.append("somebody sees or changes more")
        if truth("carry_newer") != before: wrong.append("the new database holds %s, the older one %s" % (truth("carry_newer"), before))
        if slots("carry_newer") != due or not due.strip(): wrong.append("the slots queued are not the same after the carry: %s, were %s" % (slots("carry_newer"), due))
        if psql("carry_newer", "SET ROLE core_owner; SELECT count(*) FROM core_creator WHERE node = '%s'" % ITEM).stdout.strip() != "0": wrong.append("the creator row of a record left behind was carried")
        unread = psql("carry_newer", "SET ROLE core_owner; SELECT count(*) FROM fact WHERE tx >= '%s'::xid8" % lo).stdout.strip()
        place = psql("carry_newer", "SET ROLE core_owner; SELECT (SELECT count(*) FROM change c WHERE c.pos > (k.body->>'pos')::bigint) || ' ' ||"
                     " (SELECT count(*) FROM change) || ' ' || (SELECT count(DISTINCT (node, id)) FROM change) FROM run_kept k"
                     " WHERE k.slot = 'stream_place' AND k.by = core_worker() AND jsonb_typeof(k.body->'pos') = 'number'").stdout.strip()
        if not lo or unread in ("", "0") or place != "%s %s %s" % (unread, unread, unread): wrong.append("the worker's place (lo %s) is not the facts it had not read: %r above it, of %s" % (lo, place, unread))
        own = psql("postgres", "SELECT d.datconnlimit || ' ' || coalesce(array_to_string(r.setconfig, ','), '') FROM pg_database d LEFT JOIN pg_db_role_setting r"
                   " ON r.setdatabase = d.oid AND r.setrole = 0 WHERE d.datname = 'carry_newer'").stdout.strip()
        if own != "21 synchronous_commit=on": wrong.append("the new database's own settings are %r, the older one's 21 synchronous_commit=on" % own)
        seq = psql("carry_newer", "SET ROLE core_owner; SELECT string_agg(body->'fields'->>'v', '' ORDER BY id) FROM fact WHERE source = 'broker:test'").stdout.strip()
        if seq != "ABAA" or not any(l.startswith("left:repeats:facts 1 ") for l in lines): wrong.append("the mapped facts carried are %r, not ABAA; repeats: %s" % (seq, [l for l in lines if "repeats" in l]))
        if truth("carry_older") != older: wrong.append("the older database changed: %s, was %s" % (truth("carry_older"), older))
        if may_connect("carry_newer") != "t": wrong.append("the carried database was not opened to the application")

        r = carry()
        if r.returncode == 0 or not re.search(r"^stop \S+ \S+ \d+ new_base_holds_records$", r.stderr, re.M): wrong.append("a new database with records was carried into again")
    finally:
        for db in ("carry_older", "carry_newer"): psql("postgres", "DROP DATABASE IF EXISTS %s" % db)
    print("\n".join("FAIL " + w for w in wrong) or "PASS carry: the company moved, every check 0, the older database as it was")
    return 1 if wrong else 0


if __name__ == "__main__": sys.exit(main())
