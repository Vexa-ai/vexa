"""core/sql/api_may.json says exactly what the API may do, and every example in it is true.

  1 the functions and tables of the file are those the database grants, with the same arguments and answers, both ways;
  2 each example, in the world the file describes, gives or refuses what it says. Each runs in a transaction that is undone;
  3 a function that says who may call it is refused to everybody else;
  4 the file leaves out nothing of what shared/contracts/sql.v1 reads in the functions' own bodies: who gets in, what is refused, what is
    written. It may say more, as it also names what the functions and triggers behind them answer.
--show prints what each call answered, for whoever writes a new example; `world` is there for other tests too."""
import json, os, re, subprocess, sys, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from lib import *

DB, OLGA = "core_api_may", "olga@example.test"
SQL = os.path.join(REPO, "core", "sql")
MAY = json.load(open(os.path.join(SQL, "api_may.json")))
SHOW = "--show" in sys.argv
C = Checks()
SEE, CHANGE, IN = 2, 3, 5


# ---- the world of the file, made through the same functions the API calls
def world():
    adm = connect("spike"); adm.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % real(DB)); adm.execute("CREATE DATABASE %s" % real(DB)); adm.close()
    made = subprocess.run([os.path.join(SQL, "create-database.sh"), real(DB)], env={**os.environ, "FIRST_OPERATOR_EMAIL": OLGA}, capture_output=True, text=True)
    if made.returncode: raise RuntimeError(made.stderr[-1500:])
    su = connect(DB); su.execute("ALTER ROLE core_app PASSWORD 'spike'")
    w = World(DB, su, app_conn(DB)); n = {"all": ALL, "olga": made.stdout.split()[-1]}
    call = lambda who, sql, *a: w.run(n[who], sql, a)[0][0]
    n["operators"] = call("olga", "SELECT core_key_id('operator:group')::text")
    for who, i in (("anna", 1), ("ben", 2), ("eve", 3), ("new", 4)):
        n[who] = str(fid(i))
        if who != "new": call(who, "SELECT core_node_self(%s)", json.dumps({"kind": "Person", "name": who}))
    call("olga", "SELECT core_worker_ensure()"); n["worker"] = call("olga", "SELECT core_worker()::text")
    new = lambda who, **body: call(who, "SELECT core_node_new(%s)::text", json.dumps(body))
    n["team"] = new("ben", kind="Group", name="Team")
    call("ben", "SELECT core_join(%s, %s, %s, %s)", n["ben"], n["team"], n["ben"], n["ben"])
    call("ben", "SELECT core_join(%s, %s, %s, %s)", n["anna"], n["team"], n["anna"], n["ben"])
    n["folder"] = new("ben", kind="Collection", name="Folder"); w.link(n["ben"], n["team"], n["folder"], SEE)
    n["note"] = new("ben", kind="Note", name="First"); w.link(n["ben"], n["note"], n["folder"], IN)
    n["plan"] = call("anna", "SELECT id::text FROM core_node_key('plan', %s)", json.dumps({"kind": "Note", "name": "Plan", "pages": 3})); w.link(n["anna"], n["plan"], n["note"], 100)
    n["queue"] = new("ben", kind="Queue", name="Queue"); n["job"] = new("ben", kind="Work", name="Job"); w.link(n["ben"], n["job"], n["queue"], IN)
    return w, n


# ---- the catalogue
GRANTED = """SELECT p.proname, pg_get_function_arguments(p.oid), pg_get_function_identity_arguments(p.oid), pg_get_function_result(p.oid), p.oid::regprocedure::text,
    p.proretset, t.typtype = 'c' OR cardinality(coalesce(p.proallargtypes, '{}')) > p.pronargs
  FROM pg_proc p JOIN pg_type t ON t.oid = p.prorettype
 WHERE p.pronamespace = 'public'::regnamespace AND has_function_privilege('core_app', p.oid, 'EXECUTE')
   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e') AND p.prorettype <> 'trigger'::regtype ORDER BY 1, 5"""

def granted(w):
    """name (with its argument types when two share a name) -> what it takes, what it gives, and how its answer is read"""
    found = w.rows(GRANTED); names = [r[0] for r in found]
    return {r[0] if names.count(r[0]) == 1 else r[4].replace("public.", ""): {"name": r[0], "takes": r[1], "gives": r[3], "many": r[5], "row": r[6]} for r in found}

def tables(w):
    out = {}
    for t, read, delete in w.rows("""SELECT c.relname, has_table_privilege('core_app', c.oid, 'SELECT'), has_table_privilege('core_app', c.oid, 'DELETE') FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'v', 'p') ORDER BY 1"""):
        cols = lambda right: [r[0] for r in w.rows("""SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped
            AND has_column_privilege('core_app', attrelid, attnum, %s) ORDER BY attname""", (t, right))]
        one = {"read": read, "insert": cols("INSERT"), "update": cols("UPDATE"), "delete": delete}
        if any(one.values()): out[t] = one
    return out


# ---- one example
def put(v, n, held):
    """$name is the id of a record of the world, <64 hex> a digest, ?name what a call before it gave, ? an id nobody made"""
    if isinstance(v, str):
        if v == "?": return str(uuid.uuid4())
        if v.startswith("?"): return held[v]
        return re.sub(r"\$(\w+)", lambda m: n[m[1]], v).replace("<64 hex>", "0" * 64)
    if isinstance(v, list): return [put(x, n, held) for x in v]
    if isinstance(v, dict): return {k: put(x, n, held) for k, x in v.items()}
    return v

def said(v, n, held, want):
    """the answer as the file writes it; `want` says where anything will do"""
    if isinstance(want, str) and want.startswith("?") and v is not None:
        if len(want) > 1: held[want] = v
        return want
    if isinstance(v, uuid.UUID): v = str(v)
    if isinstance(v, str): return next(("$" + k for k, x in n.items() if x == v), v)
    if isinstance(v, (list, tuple)):
        w = want if isinstance(want, list) else []
        return [said(x, n, held, w[i] if i < len(w) else None) for i, x in enumerate(v)]
    if isinstance(v, dict):
        w = want if isinstance(want, dict) else {}
        return {k: said(x, n, held, w.get(k)) for k, x in v.items()}
    return v if v is None or isinstance(v, (bool, int, float)) else (int(v) if v == int(v) else float(v)) if hasattr(v, "as_tuple") else str(v)

def same(got, want):
    """a row or an object in the file may name only the parts that matter"""
    if isinstance(got, dict) and isinstance(want, dict): return all(k in got and same(got[k], x) for k, x in want.items())
    if isinstance(got, list) and isinstance(want, list): return len(got) == len(want) and all(map(same, got, want))
    return want == "?" or got == want

def call(c, fn, args):
    marks, vals = [], []
    kinds = [a.strip().split(" ", 1)[1].split(" DEFAULT")[0] for a in fn["takes"].split(",")] if fn["takes"] else []
    kinds = [k for k in kinds][:len(args)]
    for k, a in zip(kinds, args):
        marks.append("%s::" + k); vals.append(json.dumps(a) if k in ("json", "jsonb") and a is not None else a)
    cur = c.execute("SELECT %s FROM %s(%s) AS a" % ("*" if fn["row"] else "a", fn["name"], ", ".join(marks)), vals)
    names = [d.name for d in cur.description]; found = cur.fetchall()
    if fn["row"]: found = [dict(zip(names, r)) for r in found]
    else: found = [r[0] for r in found]
    if fn["gives"] == "void": return None
    return found if fn["many"] else found[0] if found else None

def example(w, n, fns, name, e):
    held, who = {}, e["as"]
    try:
        with w.app.transaction(force_rollback=True):
            for what, v in (who if isinstance(who, dict) else {"caller": who} if who else {}).items():
                w.app.execute("SELECT set_config('core.' || %s, %s, true)", (what, n.get(v, v)))
            for f, args, gives in e.get("first", []): said(call(w.app, fns[f], put(args, n, held)), n, held, gives)
            return {"gives": said(call(w.app, fns[name], put(e["call"], n, held)), n, held, e.get("gives"))}
    except psycopg.Error as x:
        return {"refuses": x.sqlstate, "why": str(x).split("\n")[0]}

def written(path):
    """the file, with the pair of functions made from one text (see, change) written out"""
    text = open(os.path.join(SQL, path)).read()
    return "\n".join(text.replace("%1$s", what) for what in ("see", "change"))

def main():
    w, n = world(); has, listed = granted(w), MAY["functions"]
    C.add("1 the file lists the functions the API may call, and no other", set(has) == set(listed), sorted(set(has) ^ set(listed))[:12])
    apart = [k for k in listed if k in has and (listed[k]["takes"], listed[k]["gives"]) != (has[k]["takes"], has[k]["gives"])]
    C.add("1 each takes and gives what the file says", not apart, apart[:8])
    lost = [k for k in listed if k in has and not re.search(r"FUNCTION (public\.)?%s\(" % has[k]["name"], written(listed[k]["file"]))]
    C.add("1 each stands in the file named", not lost, lost[:8])
    may = tables(w)
    C.add("1 the tables too", may == MAY["tables"], [t for t in set(may) | set(MAY["tables"]) if may.get(t) != MAY["tables"].get(t)][:8])
    count = 0
    if SHOW: print("SHOW", json.dumps(["", {k: {"takes": v["takes"], "gives": v["gives"]} for k, v in has.items()}, may]))
    for k, f in listed.items():
        if k not in has: continue
        for i, e in enumerate(f["examples"]):
            got = example(w, n, has, k, e); count += 1
            ok = got.get("refuses") == e["refuses"] if "refuses" in e else "gives" in got and "gives" in e and same(got["gives"], e["gives"])
            if SHOW: print("SHOW", json.dumps([k, i, got], default=str))
            if not ok: C.add("2 %s, example %d, as %s" % (k, i + 1, e["as"]), False, "%s, not %s" % (got, e.get("gives", e.get("refuses"))))
    C.add("2 every example ran", count == sum(len(f["examples"]) for f in listed.values()) and count > 0, "%d examples of %d functions" % (count, len(listed)))
    bare = [k for k, f in listed.items() if not f["examples"]]
    C.add("2 every function has one", not bare, bare[:12])
    open_ = [k for k, f in listed.items() if f["by"] != "any" and not any(e.get("refuses") == "42501" for e in f["examples"])]
    C.add("3 a function for some callers only shows one it refuses", not open_, open_)
    less = []
    for sig, own in json.load(open(os.path.join(REPO, "shared", "contracts", "sql.v1", "sql.schema.json")))["x-functions"].items():
        name = sig.split("(")[0]; f = listed.get(name) or listed.get(sig)
        if f is None: less += [name] if not any(k.split("(")[0] == name for k in listed) else []; continue
        if own["caller"] not in ("any", f["by"]) or set(own["refuses"]) - set(f["refuses"]) or {x.split()[0] for x in own["writes"]} - set(f["writes"]): less.append(name)
    C.add("4 it says no less than the contract sql.v1", not less, less[:12])

if __name__ == "__main__":
    main(); finish("api_may", C, "api_may.json is what the database grants, and its examples are true")
