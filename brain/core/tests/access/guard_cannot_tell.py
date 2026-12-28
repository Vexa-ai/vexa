"""A guard that cannot tell refuses. Every core_* function answering boolean that the core's own bodies ask under NOT (the list is read
from the catalog, never written by hand) answers true or false, never NULL: with NULL arguments, with an unknown id, with no caller set,
and in a brain with no operator yet. An error is a refusal too; only NULL, which NOT turns into a pass, is red."""
import re, uuid
import psycopg
from lib import *

w = World("core_guard_cannot_tell"); su = w.su; C = Checks()
src = " ".join(r[0] for r in su.execute("SELECT p.prosrc FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace WHERE s.nspname = 'public'").fetchall())
asked = sorted(set(re.findall(r"NOT\s+(?:public\.)?(core_[a-z_0-9]+)\(", src)))
fns = su.execute("""SELECT p.proname, p.oid::regprocedure::text, array(SELECT format_type(t, NULL) FROM unnest(p.proargtypes::oid[]) t)
                      FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
                     WHERE s.nspname = 'public' AND p.prorettype = 'bool'::regtype AND p.proname = ANY(%s) AND p.prokind = 'f'""", (asked,)).fetchall()
C.add("the catalog names the guards (%d of %d names asked under NOT answer boolean)" % (len(fns), len(asked)), len(fns) >= 10, [f[0] for f in fns])

UNKNOWN = str(uuid.uuid4())
def value(t, how):
    if how == "null": return None
    return {"uuid": UNKNOWN, "text": "unknown", "integer": 0, "smallint": 0, "bigint": 0, "boolean": False, "jsonb": "{}",
            "uuid[]": [UNKNOWN], "text[]": ["unknown"]}.get(t)
def ask(name, types, how, caller):
    args = [value(t, how) for t in types]
    sql = "SELECT public.%s(%s)" % (name, ", ".join("%%s::%s" % t for t in types))
    try:
        with su.transaction():
            if caller: su.execute("SELECT set_config('core.caller', %s, true)", (caller,))
            return su.execute(sql, args).fetchone()[0]
    except psycopg.Error: return "refused"
undecided = []
for name, sig, types in fns:
    for how in ("null", "unknown"):
        for caller in (None, UNKNOWN):
            r = ask(name, types, how, caller)
            if r is None: undecided.append("%s %s caller=%s" % (sig, how, "unknown" if caller else "none"))
C.add("no operator yet: no guard answers NULL (%d asked four ways)" % len(fns), not undecided, undecided[:12])
finish("guard_cannot_tell", C, "a guard that cannot tell refuses: %d guards, %d NULL answers" % (len(fns), len(undecided)))
