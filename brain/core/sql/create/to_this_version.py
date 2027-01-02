"""How does a database come to the form of this version?   It is made, or taken through the steps it lacks.

The step of this version is the last line of upgrades/ledger: «<step> <hash of the files of core/sql> <name of the form>». What a database has, it says itself, by core_form().
By what it says:

    there is nothing in it     the database is made
    it does not say            refused: an older Brain is moved by core/move/move, and anything else is not ours
    another form               refused, for the same reason
    a later step               refused: the database never goes back
    the same step              nothing to do; refused if its files were others, for then core/sql changed without a step
    an earlier step            each missing step, in a transaction of its own

shared/deploy/run/start runs it, and what is said here is said in its name."""
import contextlib
import os
import re
import subprocess
import sys
import time

from shared import postgres

HERE = os.path.dirname(os.path.abspath(__file__))
CREATE, UPGRADES, USERS = HERE + "/create", HERE + "/upgrades", HERE + "/database-users.sql"
ONE_AT_A_TIME = 7205759403792794      # the number of the lock. Any number would do, as long as nobody else on this database takes it
SECONDS_FOR_AN_ANSWER = 120           # how long a database that is only starting is waited for
SECONDS_FOR_ANOTHER_COPY = 900        # how long another copy may be at work in it


def to_this_version():
    with contextlib.closing(connect("MIGRATE_DSN")) as owner:
        wait_for_other_copies(owner)
        (step, form), files = of_this_image(), files_of_this_image()
        found = form_as_its_owner(owner)
        if found is None:
            if ask(owner, "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"):
                refuse("there are tables in this database that this image did not make. An older Brain is moved by core/move/move")
            refuse_another_password(owner)
            make()
            say("made at step %d. %s keeps it, as soon as they sign in" % (step, os.environ["FIRST_KEEPER_EMAIL"]))
        else:
            if found.name != form:
                refuse("this database has the form %s and the image %s. No step leads there: core/move/move does" % (found.name, form))
            if found.step > step:
                refuse("the database is at step %d and this image at %d: take the image that belongs to it" % (found.step, step))
            if found.step == step and found.files != files:
                refuse("step %d was made from the files %s and this image holds %s: core/sql changed without a step" % (step, found.files, files))
            for number in range(found.step + 1, step + 1):
                found = take_step(owner, number, found, files if number == step else None)
            say("at step %d" % step)
        settle(owner)


def refuse_another_password(owner):
    """The users belong to the whole server. A new Brain that gives core_app a password of its own would shut out the one that is there already."""
    others = ask(owner, "SELECT string_agg(DISTINCT d.datname, ', ') FROM pg_shdepend s JOIN pg_database d ON d.oid = s.dbid JOIN pg_roles r ON r.oid = s.refobjid "
                        "WHERE s.refclassid = 'pg_authid'::regclass AND r.rolname = 'core_app' AND d.datname <> current_database()")
    if not others or not os.environ.get("BRAIN_DSN"):
        return
    try:
        postgres.connect(os.environ["BRAIN_DSN"], connect_timeout=10).close()
    except postgres.NoConnection:
        refuse("this server holds a Brain already, in %s, and BRAIN_DSN does not name the password its user core_app has: a new one would shut that Brain out. "
               "Take a server of its own, or the same password" % others)


def make():
    """All of it in one transaction: when it fails, the database is as empty as it was."""
    if not os.environ.get("FIRST_KEEPER_EMAIL"):
        refuse("a new Brain needs FIRST_KEEPER_EMAIL, the address of whoever keeps it first")
    where, secret = apart(os.environ["MIGRATE_DSN"])
    if subprocess.run([CREATE, where], env=dict(os.environ, PGPASSWORD=secret, PSQL="psql -X -q")).returncode:
        refuse("it could not be made; the database is as empty as it was")


def take_step(owner, number, before, files):
    """Takes the database from `before` to step `number`, whole or not at all. The step itself says as its last act what the form is now."""
    path = "%s/%d.sql" % (UPGRADES, number)
    if not os.path.exists(path):
        refuse("there is no %s" % path)
    with open(path) as f:
        step = f.read()
    if said(step, "from_sql") != before.files:
        refuse("%s begins at the files %s, and the database is at %s" % (path, said(step, "from_sql") or "(not said)", before.files))
    oldest_api = said(step, "oldest_api")
    if not oldest_api.isdecimal():
        refuse("%s does not say its oldest_api" % path)
    if int(oldest_api) > before.oldest_api:
        say("after step %d an image older than step %s no longer runs" % (number, oldest_api))
    with open(UPGRADES + "/step-locks.sql") as f:
        locks = f.read()
    where, secret = apart(os.environ["MIGRATE_DSN"])
    psql = ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-v", "alone=" + said(step, "locks_alone"), "-v", "shared=" + said(step, "locks_shared"),
            "--single-transaction", "-d", where, "-f", "-"]
    whole = "SET LOCAL lock_timeout = '5s';\n%s\n%s\n;\n%s" % (locks, step, MUST_SAY.format(step=number, oldest_api=int(oldest_api)))
    done = subprocess.run(psql, input=whole, text=True, env=dict(os.environ, PGPASSWORD=secret), stdout=subprocess.DEVNULL)
    if done.returncode:
        refuse("step %d failed; the database is at step %d, as before" % (number, before.step))
    now = form_as_its_owner(owner)
    if files and now.files != files:
        refuse("step %d leads to the files %s and this image holds %s: core/sql changed after the step was written" % (number, now.files, files))
    say("step %d is in. An API of step %d and later runs on it" % (number, now.oldest_api))
    return now


# The last line of a step's transaction: a step whose last act says other than its name and its head is taken back.
MUST_SAY = """SET ROLE core_owner;
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM public.core_form() WHERE step = {step} AND oldest_api = {oldest_api})
  THEN RAISE EXCEPTION 'core_form() does not say step {step} and oldest_api {oldest_api}'; END IF; END $$;
"""


def said(step, word):
    """What the head of a step says after this word, or nothing."""
    found = re.search(r"^-- %s: *(.*?) *$" % word, step, re.M)
    return found.group(1) if found else ""


def settle(owner):
    """What holds after every start, whatever was done. A copy that was put up knows nothing of the server it stands on: who owns the database, who
    may connect and how long each may work are said again, by the same file that says it when a Brain is made."""
    where, secret = apart(os.environ["MIGRATE_DSN"])
    if subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction", "-d", where, "-f", USERS], env=dict(os.environ, PGPASSWORD=secret)).returncode:
        refuse("the users of the database could not be put right")
    most = os.environ.get("CORE_APP_CONNECTIONS")
    if most:
        if not re.fullmatch(r"[1-9][0-9]{0,3}", most):
            refuse("CORE_APP_CONNECTIONS is a whole number, 1 to 9999")
        owner.execute("ALTER ROLE core_app CONNECTION LIMIT %d" % int(most))
    # a managed server may answer a write before it is on disk. This database never does, whatever the server says
    owner.execute("SET ROLE core_owner")
    owner.execute("ALTER DATABASE %s SET synchronous_commit = on" % postgres.name(owner.database))
    owner.execute("RESET ROLE")
    for setting in ("BRAIN_DSN", "VERIFY_DSN"):
        if os.environ.get(setting):
            give_password(owner, setting)


def give_password(owner, setting):
    """Gives the user of this setting the password it names, unless it can connect already. The server gets the hash alone, so that the
    password stands in none of its logs."""
    with contextlib.suppress(postgres.NoConnection):
        postgres.connect(os.environ[setting], connect_timeout=10).close()
        return
    parts = postgres.parts_of(os.environ[setting])
    if parts.get("user") not in ("core_app", "core_reader") or not parts.get("password"):
        refuse("%s names neither core_app nor core_reader, or no password" % setting)
    owner.execute("ALTER ROLE %s PASSWORD %s" % (postgres.name(parts["user"]), postgres.literal(owner.hashed(parts["user"], parts["password"]))))
    say("%s has the password that %s names" % (parts["user"], setting))


# ---- Which form

def of_this_image():
    """(step, name of the form)"""
    with open(UPGRADES + "/ledger") as f:
        step, _, form = [line for line in f.read().splitlines() if line and not line.startswith("#")][-1].split()
    return int(step), form


def files_of_this_image():
    """The hash of the files of core/sql. What is wrong with them, `create` says itself."""
    done = subprocess.run([CREATE, "--hash"], stdout=subprocess.PIPE, text=True)
    if done.returncode:
        refuse("the files of core/sql in this image are not whole")
    return done.stdout.strip()


def form_of(connection):
    """What the database says of its form: name, step, files, oldest_api. None when it cannot say."""
    if not ask(connection, "SELECT to_regprocedure('public.core_form()') IS NOT NULL"):
        return None
    return connection.execute("SELECT name, step, files, oldest_api FROM public.core_form()").fetchone()


def form_as_its_owner(owner):
    """The same, for whoever administers the server. In a Brain the schema is shut to them too, unless they are a superuser: they ask as core_owner."""
    if not ask(owner, "SELECT pg_get_userbyid(nspowner) = 'core_owner' FROM pg_namespace WHERE nspname = 'public'"):
        return form_of(owner)
    owner.execute("SET ROLE core_owner")
    try:
        return form_of(owner)
    finally:
        owner.execute("RESET ROLE")


# ---- The way to it

def connect(setting):
    """A connection as this setting says. A database that is only starting is waited for."""
    if not os.environ.get(setting):
        refuse("%s is not set" % setting)
    late = time.monotonic() + SECONDS_FOR_AN_ANSWER
    while True:
        try:
            return postgres.connect(os.environ[setting], connect_timeout=10)
        except postgres.NoConnection as why:
            if time.monotonic() > late:
                refuse("the database does not answer: %s" % str(why).strip())
        time.sleep(2)


def wait_for_other_copies(owner):
    """One copy at a time. The lock is this connection's, and ends with it."""
    late = time.monotonic() + SECONDS_FOR_ANOTHER_COPY
    while not ask(owner, "SELECT pg_try_advisory_lock(%d)" % ONE_AT_A_TIME):
        if time.monotonic() > late:
            refuse("another copy has been at work in this database for %d minutes" % (SECONDS_FOR_ANOTHER_COPY // 60))
        time.sleep(2)


def ask(connection, question):
    return connection.execute(question).fetchone()[0]


def apart(dsn):
    """(the same without its password, the password): what stands on a command line, every user of the machine can read."""
    parts = postgres.parts_of(dsn)
    secret = parts.pop("password", "")
    return postgres.address_of(parts), secret


def say(text):
    print("start: " + text, flush=True)


def refuse(why):
    sys.exit("start: REFUSED: " + why)
