"""the read path's per-request cost, as server.py serves it.
1. PERSON_STATE, the one statement H.caller now reads a person's erase receipt and end with, answers exactly what its parts
   answer when asked apart (ERASED, then core_caller_ended() and STOPPED in other transactions), for a live person, an ended identity, an erased
   person, and a stranger with no node; read as core_app with core.caller set, as brain-api reads.
2. tx() turns JIT off in the statement that sets the caller (no extra round trip), and it holds for that transaction only.
3. The memo is kept only while H.caller decides (AGENT.seen None after it), so a door's own erase or end is read fresh.
Statements are read from server.py (ast), not copied."""
import ast, json, os, re, uuid
import psycopg
from lib import *
from api_text import api_text
import lc

src = api_text("request", "records", "server")
K = {}   # the module's constants, each worked out from the ones before it (a statement may be joined from parts)
for n in ast.parse(src).body:
    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
        try: K[n.targets[0].id] = eval(compile(ast.Expression(n.value), "<constant>", "eval"), {"__builtins__": {}}, K)
        except Exception: pass
ERASED = K["ERASED"]
STOPPED = K["STOPPED"]
PERSON_STATE = "SELECT EXISTS (" + ERASED + "), core_caller_ended() OR " + STOPPED
J = json.dumps
C = Checks()
C.add("server.py builds PERSON_STATE from ERASED, core_caller_ended() and STOPPED in one statement",
      'PERSON_STATE = "SELECT EXISTS (" + ERASED + "), core_caller_ended() OR " + STOPPED' in src)

su, app = fresh_db("core_read_path"); w = World("core_read_path", su, app)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9901, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P, Z = w.person(9902, "live"), w.person(9903, "to erase")
X = w.run(OP, "SELECT id::text FROM core_node_key(%s, %s)", ("automation-identity:r1", J({"kind": "Identity", "automation": "r1"})))[0][0]
w.run(OP, "SELECT core_end(%s, 'person')", (X,))
done, _ = lc.erase(w, Z)
C.add("setup: the erase ran", done == "done", done)
S = str(uuid.uuid4())                                         # a signed stranger with no node

def old(who):
    with As(app, who) as c: e = bool(c.execute(ERASED, (who,)).fetchone())
    with As(app, who) as c: n = bool(c.execute("SELECT core_caller_ended()").fetchone()[0])
    with As(app, who) as c: n = n or bool(c.execute("SELECT " + STOPPED, (who,)).fetchone()[0])
    return e, n
def new(who):
    with As(app, who) as c: r = c.execute(PERSON_STATE, (who, who)).fetchone()
    return bool(r[0]), bool(r[1])
want = {P: (False, False), X: (False, True), Z: (True, None), S: (False, False)}
for who, (e, n) in want.items():
    o, nw = old(who), new(who)
    C.add("PERSON_STATE equals its two parts asked apart for %s" % {P: "a live person", X: "an ended identity", Z: "an erased person", S: "a stranger"}[who],
          o == nw, (o, nw))
    C.add("... and says erased=%s%s" % (e, "" if n is None else ", ended=%s" % n), nw[0] == e and (n is None or nw[1] == n), nw)

# 2 · JIT off in the caller's own statement, local to the transaction
m = re.search(r'core_act\(%s::jsonb\), set_config\(\'lock_timeout\', %s, true\), set_config\(\'jit\', \'off\', true\)(?:, "\s*"[^"]*)?"', src)   # the statement may go on in an adjacent literal (core.session)
C.add("tx() sets jit off in the same statement as the caller and the lock timeout", bool(m))
with As(app, P) as c:
    c.execute("SELECT set_config('jit', 'off', true)"); inside = c.execute("SHOW jit").fetchone()[0]
with As(app, P) as c: after = c.execute("SHOW jit").fetchone()[0]
C.add("core_app may set jit for its transaction, and it ends with it", inside == "off" and after == su.execute("SHOW jit").fetchone()[0], (inside, after))

# 3 · the memo's scope
cal = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "caller")
body = ast.get_source_segment(src, cal)
C.add("H.caller keeps the memo only while it decides: AGENT.seen = {} before, None in its finally",
      "AGENT.seen = {}" in body and "finally: context.AGENT.seen = None" in body)
C.add("person_state keeps nothing outside H.caller (AGENT.seen None)", "if seen is not None: seen[k] = r" in src)

finish("73_read_path", C, "one transaction reads a caller's erase receipt and end; JIT off per API transaction")
