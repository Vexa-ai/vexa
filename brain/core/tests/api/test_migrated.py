"""The database that the migrate job leaves is the one the API then starts on.

The job is shell and SQL, the API is Python, and the chart starts each with settings of its own. They meet only in a database, so a
name or a number changed on one side alone shows first in an install that never gets ready. Here both sides are read from their
sources and compared: the schema step and who may read it, the login, the first records, the functions the API looks for, the
settings. The readiness answer itself is asked for each row the job can leave.

  python3 core/tests/api/test_migrated.py      needs no database, no helm and no network"""

import json
import os
import re
import sys
import time
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import limits
from core.api.request import transaction
from core.api.server import ready
from core.tests.api import listen_standin
from core.tests.api.stand_in import stand_in
from core.tests.client import Checks

C = Checks()
CHART = "shared/deploy/helm/charts/brain/"


def text(path):
    with open(os.path.join(BRAIN, path), encoding="utf-8") as f: return f.read()


def one(pattern, where):
    """what the pattern's one group holds, at the one place it must stand"""
    found = re.findall(pattern, where, re.M | re.S)
    if len(found) != 1: raise SystemExit("this test reads nothing any more: %d places hold %s" % (len(found), pattern))
    return found[0]


migrate, entry, listener = text("shared/deploy/run/migrate"), text("shared/deploy/run/entry"), text("core/api/records/listener.py")
first, book = text("core/sql/first-operator.sql"), text("shared/deploy/sql/bookkeeping.sql")
api = {os.path.relpath(os.path.join(folder, f), BRAIN): text(os.path.join(folder, f))
       for folder, _, files in os.walk(os.path.join(BRAIN, "core", "api")) for f in files if f.endswith(".py")}

# ---- the step: the job installs the last one of a list, the API asks for the last one of the same list
LAST = r"\$\(tail -1 (\S+) \| cut -d' ' -f1\)"
STEPS = one(r"^STEPS=([^;\s]+)", migrate)
installed, asked = one(r"SEQ=" + LAST, migrate).replace("$STEPS", STEPS), one(r"BRAIN_SCHEMA_SEQ:=" + LAST, entry)
C.add("both sides read the step from one list", installed == asked, (installed, asked))
STEP = int(text(asked).split()[-2])

# ---- the record of the step: written by the job, read by the API's change listener
columns, table = one(r'"SELECT ([\w, ]+) FROM (brain_deploy\.\w+) ORDER BY seq DESC LIMIT 1"', listener)
read = columns.split(", ")
written = [(name, dict(zip(cols.split(", "), values.split(", "))))
           for name, cols, values in re.findall(r"INSERT INTO (\S+?)\(([^)]*)\) VALUES \(([^)]*)\)", migrate)]
C.add("the job records a step twice: at an install and at an upgrade", len(written) == 2, written)
C.add("the API reads the table the job writes", {name for name, _ in written} == {table} == set(re.findall(r"brain_deploy\.\w+", listener)), (table, written))
made = one(r"CREATE TABLE IF NOT EXISTS %s \((.*?)\n\);" % re.escape(table), book)
has = set(re.findall(r"^\s+(\w+) ", made, re.M)) | set(re.findall(r"ADD COLUMN IF NOT EXISTS (\w+)", book))
C.add("the table has each column the job writes and the API reads", set(read) | {c for _, row in written for c in row} <= has, (read, has))
schema, granted = one(r"GRANT USAGE ON SCHEMA (\w+) TO \$APP; GRANT SELECT ON (\S+) TO \$APP;", migrate)
C.add("the API's login may read it", (schema, granted) == (table.split(".")[0], table), (schema, granted))

# ---- whether the API is ready on what the job recorded
listen = listen_standin.standin()
stand_in(types.SimpleNamespace(listen=listen))
os.environ["BRAIN_SCHEMA_SEQ"] = str(STEP)


def answer(row, **numbers):
    """what /readyz answers when the job wrote this row, with these numbers for its variables"""
    listen.L.last_ok = time.monotonic()
    listen.L.schema = tuple(numbers.get(row.get(c, "").lstrip("$")) for c in read)
    return ready.readyz()[0]


fresh, upgrade = (next((row for _, row in written if row.get("seq") == seq), {}) for seq in ("$SEQ", "$n"))
C.add("a new database: ready", answer(fresh, SEQ=STEP) == 200, fresh)
C.add("moved to this step: ready", answer(upgrade, n=STEP, cm=STEP) == 200, upgrade)
C.add("one step behind: not ready", answer(upgrade, n=STEP - 1, cm=STEP - 1) == 503, upgrade)
C.add("one step ahead that this code still runs on: ready", answer(upgrade, n=STEP + 1, cm=STEP) == 200, upgrade)
C.add("one step ahead that breaks this code: not ready", answer(upgrade, n=STEP + 1, cm=STEP + 1) == 503, upgrade)

# ---- the login: the one the SQL makes and gives its rights to
login = one(r"CREATE ROLE (\w+) LOGIN;", text("core/sql/logins.sql"))
C.add("the job grants to that login when nobody names another", one(r"APP=\$\{APP_ROLE:-(\w+)\}", migrate) == login, login)
C.add("and the chart names no other", one(r"^  appRole: (\w+)", text(CHART + "values.yaml")) == login, login)

# ---- the first records: made by the install, found by the API at fixed names
everyone = one(r"INSERT INTO node \(id, body\) VALUES \('([^']+)', 'all'\)", first)
C.add("everyone's group has the id the API reads it by", everyone == transaction.ALL, everyone)
keys = set(re.findall(r"core_node_key\('(operator:\w+)'", first))
C.add("the record of limits is at the key the API reads", limits.KEY in keys, (limits.KEY, keys))
looked_up = {key for source in api.values() for key in re.findall(r"""["'](operator:\w+)["']""", source)}
C.add("each key of the operator that the API names is made", len(looked_up) > 1 and looked_up <= keys, (looked_up, keys))

# ---- the functions the API looks for by their arguments: one it does not find it does without, and says nothing
def types_of(arguments):
    """the bare types of `lim integer, kinds text[]` or of `int,text[]`"""
    return [re.sub(r"^int\b", "integer", a.split(" DEFAULT ")[0].split()[-1]) for a in arguments.split(",") if a.strip()]


may = {}
for name, function in json.loads(text("core/sql/api_may.json"))["functions"].items():
    may.setdefault(name.split("(")[0], []).append(types_of(function["takes"]))
wanted = {found for source in api.values() for found in re.findall(r"to_regprocedure\('(core_\w+)\(([^)]*)\)'\)", source)}
C.add("the functions are found in the source", {"core_operator", "core_search_drain", "core_worker_ensure"} <= {name for name, _ in wanted}, wanted)
lost = sorted("%s(%s)" % (name, given) for name, given in wanted if types_of(given) not in may.get(name, []))
C.add("the database has each with these arguments", not lost, lost)

# ---- the settings: what the chart sets for the job and for the API, and what each reads
job, pod, shared = (text(CHART + "templates/" + f) for f in ("migrate.yaml", "api.yaml", "_helpers.tpl"))
NAMED = r"^\s*- \{?name: ([A-Z][A-Z0-9_]+)\b"
given = set(re.findall(NAMED, job, re.M))
unread = sorted(name for name in given if not re.search(r"\$\{?%s\b" % name, migrate))
C.add("the job reads each setting the chart gives it", given and not unread, unread)
C.add("the chart gives the job its database", "MIGRATE_DSN" in given and '"$MIGRATE_DSN"' in migrate, given)
needs = set(re.findall(r'^    (?!if )\S[^\n]*?os\.environ\["(\w+)"\]', api["core/api/server/app.py"], re.M))
set_for_api = set(re.findall(NAMED, pod, re.M))
C.add("the chart gives the API each setting it does not start without", {"BRAIN_DSN", "BRAIN_PUBKEY"} <= needs <= set_for_api, needs - set_for_api)
C.add("the chart leaves the step to the image", "BRAIN_SCHEMA_SEQ" not in set_for_api)

for name, template in (("job", job), ("API", pod)):
    keys_named, mounted = (set(re.findall(p + r"/keys/([\w-]+)", template + shared)) for p in ("value: ", "mountPath: "))
    C.add("the %s's key folders are mounted" % name, keys_named and keys_named <= mounted, keys_named - mounted)
images = [one(r"^        image: ([^\n]+)$", template) for template in (job, pod)]
C.add("both run one image, so one list of steps", images[0] == images[1], images)
roles = [one(r"^        args: \[(\w+)\]", template) for template in (job, pod)]
C.add("each starts as a role the image knows", roles == ["migrate", "api"] and set(roles) <= set(re.findall(r"^  (\w+)\)", entry, re.M)), roles)
probe = one(r"readinessProbe: \{httpGet: \{path: ([^,\s]+),", pod)
C.add("the cluster asks the readiness that reads the step", re.search(r'\("%s",\), "\w+", \("server\.ready\.readyz",\)' % re.escape(probe), api["core/api/server/routes.py"]), probe)

C.done("migrated")
