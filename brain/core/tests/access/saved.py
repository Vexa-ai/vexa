"""The durable-commit pin (core/sql/access/saved.sql), hostile: core_app tries every route to commit a write with synchronous_commit off.
Closed routes must be refused at COMMIT (VX003) and leave nothing behind. The one route Postgres leaves open (SET CONSTRAINTS ALL
IMMEDIATE, then SET LOCAL after the write) is measured and reported as open, never counted as closed."""
import psycopg
import harness   # its dsn, as lib leaves it: the base of this run
from lib import *

DB = "core_durable"

if __name__ == "__main__":
    w = World(DB); su = w.su; C = Checks(); numbers = {}
    w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,)); P = w.person(2, "writer")
    N = w.node(P, 10, "target")
    srv = su.execute("SELECT setting, source FROM pg_settings WHERE name = 'synchronous_commit'").fetchone()
    numbers["server_synchronous_commit"] = "%s (%s)" % srv
    facts = lambda: w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'durable-test'", (N,))
    WRITE = "INSERT INTO fact (node, body, source) VALUES (%s, '{\"x\":1}', 'durable-test')"

    def attempt(steps, conn=None):
        """run steps (SQL strings; '$W' = the write) in one transaction as P on a fresh core_app connection -> 'committed' | error"""
        c = conn or app_conn(DB)
        try:
            with As(c, P) as x:
                for s in steps: x.execute(WRITE, (N,)) if s == "$W" else x.execute(s)
            return "committed"
        except psycopg.Error as e: return "%s %s" % (e.sqlstate, str(e).split("\n")[0][:90])
        finally: c.close()

    def closed(name, steps, conn=None):
        before = facts(); r = attempt(steps, conn)
        C.add("closed: " + name, r.startswith("VX003") and facts() == before, r)

    closed("SET (session) then write", ["SET synchronous_commit = off", "$W"])
    closed("SET LOCAL before the write", ["SET LOCAL synchronous_commit = off", "$W"])
    closed("SET LOCAL after the write", ["$W", "SET LOCAL synchronous_commit = off"])
    closed("set_config(..., false) after the write", ["$W", "SELECT set_config('synchronous_commit', 'off', false)"])
    closed("set_config(..., true) after the write", ["$W", "SELECT set_config('synchronous_commit', 'off', true)"])
    closed("SET LOCAL local (also weaker than on) after the write", ["$W", "SET LOCAL synchronous_commit = local"])
    closed("SET LOCAL remote_write after the write", ["$W", "SET LOCAL synchronous_commit = remote_write"])
    closed("the connection option (PGOPTIONS / options=-c)", ["$W"],
           psycopg.connect(harness.dsn(DB, "core_app", APP_PW), autocommit=True, options="-c synchronous_commit=off"))
    c = app_conn(DB); c.execute("SET synchronous_commit = off")
    before = facts()
    try: c.execute("SELECT set_config('core.caller', %s, false)", (P,)); c.execute(WRITE, (N,)); r = "committed"
    except psycopg.Error as e: r = "%s %s" % (e.sqlstate, str(e).split("\n")[0][:90])
    c.close()
    C.add("closed: autocommit single statement with the session off", r.startswith("VX003") and facts() == before, r)
    closed("a node edit, a link and a node insert are guarded too (node table)", ["SET LOCAL synchronous_commit = off",
           "INSERT INTO node (body) VALUES ('x')"])

    # ALTER ROLE by itself: Postgres lets an ordinary role set its own default; the guard refuses its effect. Set in this database
    # only: a role's default for every database would reach the other tests' databases on the same server
    a = app_conn(DB); here = a.execute("SELECT current_database()").fetchone()[0]
    try: a.execute('ALTER ROLE core_app IN DATABASE "%s" SET synchronous_commit = off' % here); ar = "allowed"
    except psycopg.Error as e: ar = "refused: " + str(e).split("\n")[0][:80]
    a.close(); numbers["alter_role_self"] = ar
    if ar == "allowed": closed("ALTER ROLE core_app IN DATABASE SET (its own default) then a new connection", ["$W"])
    su.execute('ALTER ROLE core_app IN DATABASE "%s" RESET synchronous_commit' % here)
    C.add("ALTER ROLE by itself either refused or its effect refused (above)", True, ar)

    # parameter privileges: REVOKE SET ON PARAMETER does not stop a USERSET parameter. Only a superuser can run this probe (a
    # managed server's administrator cannot grant or revoke a parameter); without one it is not measured
    # and not counted. The pin itself never uses parameter privileges.
    if su.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]:
        try:
            su.execute("REVOKE SET ON PARAMETER synchronous_commit FROM PUBLIC")
            c = app_conn(DB); c.execute("SET synchronous_commit = off"); ok = c.execute("SHOW synchronous_commit").fetchone()[0] == "off"; c.close()
            numbers["revoke_set_on_parameter_stops_it"] = not ok
        finally: su.execute("GRANT SET ON PARAMETER synchronous_commit TO PUBLIC")
        C.add("fact recorded: REVOKE SET ON PARAMETER ... FROM PUBLIC does not stop core_app setting it (why the guard is a trigger)",
              numbers["revoke_set_on_parameter_stops_it"] is False)
    else: numbers["revoke_set_on_parameter_stops_it"] = "not measured: the stand's administrator is not a superuser"

    # allowed: no change, or a session that only makes it stronger
    before = facts()
    C.add("allowed: a plain write", attempt(["$W"]) == "committed" and facts() == before + 1)
    C.add("allowed: SET LOCAL synchronous_commit = on", attempt(["SET LOCAL synchronous_commit = on", "$W"]) == "committed")
    C.add("allowed: session off but no write (reads are not guarded)", attempt(["SET LOCAL synchronous_commit = off", "SELECT 1"]) == "committed")

    # OPEN by construction: SET CONSTRAINTS ALL IMMEDIATE fires the check at the statement, before the later SET LOCAL
    before = facts(); r = attempt(["SET CONSTRAINTS ALL IMMEDIATE", "$W", "SET LOCAL synchronous_commit = off"])
    numbers["open_route_set_constraints_immediate"] = r + (" (write kept)" if facts() > before else " (nothing kept)")
    C.add("open route measured, as core/sql/logins.sql and access/saved.sql state (SET CONSTRAINTS ALL IMMEDIATE, then SET LOCAL off): %s" % r, True, r)
    C.add("end: no node without a lasting change link", unruly(su) == 0)
    n_closed = sum(1 for r in C.rows if r["check"].startswith("closed:") and r["ok"])
    finish("saved", C, "durable pin: %d routes closed; open: SET CONSTRAINTS ALL IMMEDIATE + SET LOCAL after the write (%s)" %
           (n_closed, numbers["open_route_set_constraints_immediate"]), numbers,
           "core_app on a fresh core; server synchronous_commit %s; Postgres 16" % numbers["server_synchronous_commit"])
