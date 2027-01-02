"""A Brain that took every step has the same database as a new one, in every right too. The steps are taken by the program that takes them at work.
Whoever administers the server here is no superuser: most rented servers give none, and to them a Brain is as shut as to anybody.

It goes the whole way from the first line of the ledger. That database is made from the files as they were then, which git still has: the last commit whose files have this hash."""

import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from core.tests import brain
from shared import postgres

LEDGER = "core/sql/create/upgrades/ledger"
TAG = os.environ.get("RUN_TAG", "")
ADMINISTRATOR = "same_base_administrator" + TAG
OF_THE_BRAIN = ("core_owner", "core_facts", "core_app", "core_reader")


def main():
    lines = [line.split() for line in (brain.ROOT / LEDGER).read_text().splitlines() if line.strip() and not line.startswith("#")]
    now = ran([str(brain.ROOT / "core/sql/create/create"), "--hash"]).strip()
    if lines[-1][1] not in (now, "0" * 16): raise AssertionError("a file of core/sql changed without a step: the ledger ends at %s, and the files are %s" % (lines[-1][1], now))
    if not shutil.which("psql"): return "skipped: psql is not here, and shared/deploy/run/start takes the steps with it"
    new, old = "same_base_new" + TAG, "same_base_old" + TAG
    an_administrator()
    make_with(brain.ROOT / "core/sql/create/create", new)
    start(new)
    if len(lines) < 2: return "started again by an administrator who is no superuser. There is no step yet, and nothing to compare"
    if not shutil.which("git") or subprocess.run(["git", "rev-parse"], cwd=brain.ROOT, capture_output=True).returncode: return "skipped: git is not here, and it has the files the step begins at"
    step, files, _ = lines[0]
    with tempfile.TemporaryDirectory(prefix="step-") as folder:
        make_with(took_out_as_of(files, step, folder), old)
    start(old)
    wrong = differences(*(address(one, os.environ["PGUSER"], os.environ["PGPASSWORD"]) for one in (new, old)))
    if wrong: raise AssertionError("\n".join(wrong))
    return "the new database and the upgraded one are the same"


def an_administrator():
    """What core/sql/create/database-users.sql asks of whoever makes a Brain, and no more. The users of the Brain are there already, made by the tests' own superuser, so they are given."""
    with postgres.connect(dbname="postgres") as server:
        if not server.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ADMINISTRATOR,)).fetchone():
            server.execute("CREATE ROLE %s LOGIN CREATEROLE CREATEDB BYPASSRLS REPLICATION PASSWORD 'made-up'" % ADMINISTRATOR)
        there = [name for name, in server.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY (%s)", (list(OF_THE_BRAIN),)).fetchall()]
        if there: server.execute("GRANT %s TO %s WITH ADMIN TRUE, INHERIT FALSE, SET FALSE" % (", ".join(there), ADMINISTRATOR))


def address(database, user=ADMINISTRATOR, password="made-up"):
    """The comparing goes past every wall, so it is the tests' own superuser who does it."""
    return postgres.address_of({"host": os.environ["PGHOST"], "port": os.environ.get("PGPORT", "5432"), "user": user, "password": password, "dbname": database})


def start(database): ran([sys.executable, "-B", str(brain.ROOT / "shared/deploy/run/start"), "database"], MIGRATE_DSN=address(database))


def took_out_as_of(files, step, folder):
    """The `create` of that step, with its files, out of git."""
    for commit in ran(["git", "log", "--format=%H", "--", "core/sql"]).split():
        as_then = Path(folder) / commit
        took_out(commit, as_then)
        create = as_then / "core/sql/create/create"
        if ran([str(create), "--hash"]).strip() == files: return create
    raise AssertionError("git has no commit with the files of step %s" % step)


def took_out(commit, folder):
    kept = subprocess.run(["git", "archive", "--format=tar", commit, "core/sql"], cwd=brain.ROOT, stdout=subprocess.PIPE, check=True, timeout=60).stdout
    with tarfile.open(fileobj=io.BytesIO(kept)) as files: files.extractall(folder, filter="data")


def make_with(create, database):
    brain.empty(database)
    with postgres.connect(dbname="postgres") as server: server.execute("ALTER DATABASE %s OWNER TO %s" % (database, ADMINISTRATOR))
    ran([str(create), database], PSQL="%s -U %s" % (os.environ.get("PSQL", "psql -X -q"), ADMINISTRATOR), PGPASSWORD="made-up", FIRST_KEEPER_EMAIL=brain.address_of(brain.KEEPER))


def ran(command, **more):
    done = subprocess.run(command, cwd=brain.ROOT, env={**os.environ, **more}, capture_output=True, text=True, timeout=300)
    if done.returncode: raise AssertionError("%s: %s" % (Path(command[0]).name, (done.stdout + done.stderr)[-3000:]))
    return done.stdout


# ---- What is compared

MINE = "n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') AND n.nspname !~ '^pg_(toast_)?temp'"
NOT_OF_AN_EXTENSION = "NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = %s AND d.deptype = 'e')"
# `change` has a piece for each day, and no two databases have the same days. Every other piece of a table is compared as a table is
NOT_A_DAY = "NOT EXISTS (SELECT 1 FROM pg_inherits h WHERE h.inhrelid = k.oid AND h.inhparent = to_regclass('public.change') AND k.relname <> 'change_default')"
# what is compared: a name and everything that is said of it. The body of a function counts, so a rule of access written anew shows
LOOKS = {
    "column": "SELECT k.oid::regclass || '.' || a.attname, concat_ws(' ', format_type(a.atttypid, a.atttypmod), a.attnotnull, pg_get_expr(f.adbin, f.adrelid), a.attacl::text) "
              "FROM pg_attribute a JOIN pg_class k ON k.oid = a.attrelid JOIN pg_namespace n ON n.oid = k.relnamespace LEFT JOIN pg_attrdef f ON f.adrelid = a.attrelid AND f.adnum = a.attnum "
              "WHERE k.relkind IN ('r', 'p', 'v') AND a.attnum > 0 AND NOT a.attisdropped AND " + NOT_A_DAY + " AND " + MINE,
    "table": "SELECT k.oid::regclass::text, concat_ws(' ', k.relkind, pg_get_userbyid(k.relowner), k.relacl::text, k.relrowsecurity, k.relforcerowsecurity, k.reloptions::text, "
             "pg_get_partkeydef(k.oid), pg_get_expr(k.relpartbound, k.oid), CASE WHEN k.relkind IN ('v', 'm') THEN pg_get_viewdef(k.oid) END) "
             "FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace WHERE k.relkind IN ('r', 'p', 'v', 'm', 'f', 'S') AND " + NOT_A_DAY + " AND " + MINE,
    "function": "SELECT p.oid::regprocedure::text, concat_ws(' ', pg_get_function_result(p.oid), p.prosecdef, p.provolatile, p.proconfig::text, pg_get_userbyid(p.proowner), p.proacl::text, md5(p.prosrc)) "
                "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE " + MINE + " AND " + NOT_OF_AN_EXTENSION % "p.oid",
    "trigger": "SELECT k.oid::regclass || '.' || t.tgname, pg_get_triggerdef(t.oid) || t.tgenabled::text FROM pg_trigger t JOIN pg_class k ON k.oid = t.tgrelid "
               "JOIN pg_namespace n ON n.oid = k.relnamespace WHERE NOT t.tgisinternal AND " + NOT_A_DAY + " AND " + MINE,
    "constraint": "SELECT k.oid::regclass || '.' || o.conname, pg_get_constraintdef(o.oid) FROM pg_constraint o JOIN pg_class k ON k.oid = o.conrelid "
                  "JOIN pg_namespace n ON n.oid = k.relnamespace WHERE " + NOT_A_DAY + " AND " + MINE,
    "index": "SELECT i.indexrelid::regclass::text, pg_get_indexdef(i.indexrelid) FROM pg_index i JOIN pg_class k ON k.oid = i.indrelid "
             "JOIN pg_namespace n ON n.oid = k.relnamespace WHERE " + NOT_A_DAY + " AND " + MINE,
    "policy": "SELECT schemaname || '.' || tablename || '.' || policyname, concat_ws(' ', cmd, permissive, roles::text, qual, with_check) FROM pg_policies",
    "user": "SELECT rolname::text, concat_ws(' ', rolsuper, rolinherit, rolcreaterole, rolcreatedb, rolcanlogin, rolbypassrls, rolconnlimit) FROM pg_roles WHERE rolname ~ '^core_'",
    "membership": "SELECT pg_get_userbyid(m.member) || ' in ' || pg_get_userbyid(m.roleid), (to_jsonb(m) - '{oid,member,roleid,grantor}'::text[])::text "
                  "FROM pg_auth_members m WHERE pg_get_userbyid(m.member) ~ '^core_' OR pg_get_userbyid(m.roleid) ~ '^core_'",
    "setting of a user": "SELECT CASE s.setrole WHEN 0 THEN 'everybody' ELSE pg_get_userbyid(s.setrole) END || CASE s.setdatabase WHEN 0 THEN '' ELSE ', here' END, (SELECT array_agg(c ORDER BY c) FROM unnest(s.setconfig) c)::text "
                         "FROM pg_db_role_setting s WHERE s.setdatabase IN (0, (SELECT oid FROM pg_database WHERE datname = current_database()))",
    "right on what will be made": "SELECT concat_ws(' ', pg_get_userbyid(d.defaclrole), nullif(d.defaclnamespace, 0)::regnamespace, d.defaclobjtype), d.defaclacl::text FROM pg_default_acl d",
    "database": "SELECT 'itself', concat_ws(' ', pg_get_userbyid(datdba), datacl::text) FROM pg_database WHERE datname = current_database()",
    "schema": "SELECT n.nspname::text, concat_ws(' ', pg_get_userbyid(n.nspowner), n.nspacl::text) FROM pg_namespace n WHERE " + MINE,
}


def differences(new, upgraded):
    """Two databases, by their addresses: tables, functions, rights and all else the core made in them."""
    a, b = looked_at(new), looked_at(upgraded)
    return ["the %s %s %s" % (what, name, "is only in the new one" if (what, name) not in b else "is only in the upgraded one" if (what, name) not in a else "differs")
            for what, name in sorted(set(a) | set(b)) if a.get((what, name)) != b.get((what, name))]


def looked_at(address):
    with postgres.connect(address) as base, base.transaction():
        base.execute("SET TRANSACTION READ ONLY")
        return {(what, name): said for what, ask in LOOKS.items() for name, said in base.execute(ask).fetchall()}


if __name__ == "__main__": print(main() or "")
