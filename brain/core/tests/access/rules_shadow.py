"""core/sql/access/rules.sql: the declared write rules of a class that is not switched on are a shadow. Nothing changes.
  1 what counts the rules' opinion gives no answer, and a new brain has no rule that waits for a switch;
  2 the matrix: every class x link kind x add / end x source (own, another's, a group's) as a person, a stranger and the root, each
    run four ways: no class, the class with no rule, rules that contradict the answer, a broken rule. Each way ends the same: done,
    or the same SQLSTATE. What is closed to open and connector (access/decision.sql) may end refused instead, with every rule alike. Notices come only where a rule contradicts or fails, exactly the one expected, with no id in it;
  3 the class names its caller: after core.caller moves to another identity it is not known; nor is a class the core has not;
  4 core_app neither reads nor writes the table, and cannot run core_class();
  5 "self" is the caller and its own account group, nobody else;
  6 a broken rule: the write stands and is in the table after; asked directly the answer is NULL;
  7 the cost of one link with the class set and no rule, beside no class (a number, no pass line)."""
import re, time
from lib import *

C = Checks()
DB = "core_write_rules"
w = World(DB)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
heard = []
w.app.add_notice_handler(lambda d: heard.append(d.message_primary))
SQL = os.path.join(REPO, "core", "sql")
CLASSES = ("automation", "task", "elevated", "connector", "open", "plain")

# 1 · counting gives no answer that a write could follow, and a new brain has no rule that waits for a switch
C.add("1 what counts a rule's opinion answers nothing", w.one("SELECT pg_get_function_result(oid) FROM pg_proc WHERE proname = 'core_write_count'") == "void")
born = w.rows("SELECT class, kind, op, holder, dst FROM core_write_row")
C.add("1 a new brain is born with no rule that waits", not born, born)

# people and things
A, B = w.person(2, "A"), w.person(3, "B")
OWN, TARGET = w.node(A, 10, "A's"), w.node(A, 11, "A's collection")
THEIRS, SHARED = w.node(B, 12, "B's"), w.node(B, 13, "B's collection")
G = w.node(A, 14, "A's group")
w.link(B, THEIRS, SHARED, IN); w.link(A, OWN, TARGET, IN)
GROUP = str(w.one("SELECT core_key_id_of(%s, %s)", (A, "account-group:" + A)))
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, 'account group')", (GROUP,))


def again(caller, sql, params, cls):
    """run as core_app and roll back -> ('done', 'no row' or the SQLSTATE, the notices)"""
    del heard[:]; n = None
    try:
        with w.app.transaction():
            w.app.execute("SELECT set_config('core.caller', %s, true), set_config('core.class', %s, true)", (str(caller), "%s:%s" % (cls, caller) if cls else ""))
            n = w.app.execute(sql, params).rowcount
            raise psycopg.Rollback()
    except psycopg.Error as e: return e.sqlstate, list(heard)
    return ("done" if n else "no row"), list(heard)


ADD = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
END = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
def rules(*rows):
    w.su.execute("DELETE FROM core_write_row")
    for r in rows: w.su.execute("INSERT INTO core_write_row (class, kind, op, holder) VALUES (%s, %s, %s, %s)", r)
def broken(on):
    w.su.execute("ALTER TABLE core_write_row DROP CONSTRAINT IF EXISTS core_write_row_holder_check")
    if not on: w.su.execute("DELETE FROM core_write_row"); w.su.execute("ALTER TABLE core_write_row ADD CONSTRAINT core_write_row_holder_check CHECK (holder IN ('any', 'self', 'connections'))")


# 2 · the matrix
cases = [(who, k, op, s, d) for who in (A, B) for k in (1, 2, 3, 5, 7, 110, 100) for op, pairs in
         (("add", ((OWN, SHARED), (OWN, TARGET), (THEIRS, TARGET), (G, OWN), (A, OWN), (B, OWN))), ("end", ((OWN, TARGET), (THEIRS, SHARED), (A, OWN), (B, THEIRS)))) for s, d in pairs]
diff, loud, missed, ids, ran, seen_ok, seen_no, rowless, shut = [], [], [], [], 0, 0, 0, 0, 0
for who, k, op, s, d in cases:
    sql = ADD if op == "add" else END
    base, n0 = again(who, sql, (s, d, k), None)
    if n0: loud.append((k, op, "no class", n0))
    if base == "no row": rowless += 1
    for cls in CLASSES:
        rules(); r1, n1 = again(who, sql, (s, d, k), cls); ran += 1
        closed = cls in ('open', 'connector') and op == 'add' and k in (1, 2, 3, 5)
        if r1 != base and not (closed and r1 == '42501'): diff.append((cls, k, op, base, r1))
        shut += r1 != base
        if n1: loud.append((cls, k, op, n1))
        # any: allows everything. self for a source that is not the caller's: refuses. One of the two contradicts a judged link
        for holder in ("any", "self"):
            rules((cls, k, op, holder)); r2, n2 = again(who, sql, (s, d, k), cls); ran += 1
            if r2 != r1: diff.append((cls, k, op, holder, r1, r2))
            says = holder == "any" or s == who or (who == A and s == GROUP)
            if len(n2) > 1 or any(not re.fullmatch(r"write-rule class=%s kind=%d op=%s rules=%s core=%s" % (cls, k, op, *(("allow", "refuse") if says else ("refuse", "allow"))), x) for x in n2): loud.append((cls, k, op, holder, n2))
            if r1 == "done" and not says and len(n2) != 1: missed.append((cls, k, op, holder, base))
            if r1 == "done" and says and n2: loud.append((cls, k, op, holder, n2))
            seen_ok += bool(n2) and not says; seen_no += bool(n2) and says
            ids += [x for x in n2 if re.search(r"[0-9a-f]{8}-", x)]
broken(True)
for who, k, op, s, d in cases:
    sql = ADD if op == "add" else END
    base, _ = again(who, sql, (s, d, k), None)
    rules(("open", k, op, "broken")); r3, n3 = again(who, sql, (s, d, k), "open"); ran += 1
    _, shadow = again(who, "SELECT 1 WHERE core_write_rule_says(%s, %s, %s, %s) IS NULL", (k, s, d, op == "add"), "open")   # asked itself: no opinion, and it says why
    shutting = op == "add" and k in (1, 2, 3, 5)
    if r3 != base and not (shutting and r3 == "42501"): diff.append(("broken", k, op, base, r3))
    if n3 and not (shutting and n3 == ["write-rule class=open kind=%d op=add role=lift error=20000" % k]): loud.append(("broken", k, op, n3))                         # a holder that is no gate's is not read by link_rights (access/rules.sql)
    if _ != "done" or shadow != ["write-rule class=open kind=%d op=%s role=all error=20000" % (k, op)]: missed.append(("broken", k, op, _, shadow))
broken(False); rules()
bases = [again(who, ADD if op == "add" else END, (s, d, k), None)[0] for who, k, op, s, d in cases]
C.add("2 every way ends the same as without a class, or refused where the class is closed (%d runs over %d cases)" % (ran, len(cases)), not diff and shut > 0, (diff[:5], shut))
C.add("2 no notice without a rule, and none but the expected one with one", not loud, loud[:5])
C.add("2 every contradicted rule on a link let through is said, and a broken rule, asked itself, says its error and gives no answer", not missed, missed[:5])
C.add("2 the cases hold both answers, and both directions of disagreement were said", {"done", "42501"} <= set(bases) and seen_ok > 0 and seen_no > 0,
      ({b: bases.count(b) for b in set(bases)}, seen_ok, seen_no))
C.add("2 no notice carries an id", not ids, ids[:3])

# 3 · the class names its caller
def cls_of(setting, caller):
    with As(w.su, caller) as c:
        c.execute("SELECT set_config('core.class', %s, true)", (setting,)); return c.execute("SELECT core_class()").fetchone()[0]
C.add("3 known for the caller it names", cls_of("open:" + A, A) == "open")
C.add("3 not known for another identity, empty, garbage, or a class the core has not",
      [cls_of(v, A) for v in ("open:" + B, "", "open", "open:", ":" + A, "root:" + A, "OPEN:" + A)] == [None] * 7)
rules(("open", 5, "add", "self"))
with w.app.transaction():
    w.app.execute("SELECT set_config('core.caller', %s, true), set_config('core.class', %s, true)", (A, "open:" + A))
    q = "SELECT core_write_rule_says(5, %s, true)"
    first = w.app.execute(q, (B,)).fetchone()[0]
    w.app.execute("SELECT set_config('core.caller', %s, true)", (B,)); moved = w.app.execute(q, (B,)).fetchone()[0]
    w.app.execute("SELECT set_config('core.caller', %s, true)", (A,)); back = w.app.execute(q, (B,)).fetchone()[0]
C.add("3 moved to another identity inside the transaction: no answer; back: the answer again", (first, moved, back) == (False, None, False), (first, moved, back))

# 4 · core_app
for what, sql in (("read", "SELECT * FROM core_write_row"), ("add", "INSERT INTO core_write_row VALUES ('open', 5, 'add', 'any')"),
                  ("change", "UPDATE core_write_row SET holder = 'any'"), ("delete", "DELETE FROM core_write_row"), ("run core_class() in", "SELECT core_class()")):
    C.add("4 core_app may not %s the rules" % what, "permission denied" in w.act(A, sql), w.act(A, sql))

# 5 · self
def says(src, adding=True, k=5):
    with As(w.app, A) as c:
        c.execute("SELECT set_config('core.class', %s, true)", ("open:" + A,)); return c.execute("SELECT core_write_rule_says(%s, %s, %s)", (k, src, adding)).fetchone()[0]
C.add("5 self: the caller and its account group; not another person, a group it made, or no source",
      (says(A), says(GROUP), says(B), says(G), says(None)) == (True, True, False, False, False), (says(A), says(GROUP), says(B), says(G), says(None)))
C.add("5 no rule for ending, or for another kind: no answer", (says(A, False), says(A, k=2)) == (None, None))
rules(("open", 5, "add", "self"), ("open", 5, "add", "any"))
C.add("5 two rows: either holds", says(B) is True)

# 6 · a broken rule
broken(True); rules(("open", 100, "add", "broken"))
with As(w.app, A) as c:
    c.execute("SELECT set_config('core.class', %s, true)", ("open:" + A,)); c.execute(ADD, (OWN, A, 100))
C.add("6 a broken rule: the link is written and stays", w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 100", (OWN, A)) == 1)
C.add("6 asked directly: no answer", says(A, k=100) is None)
broken(False); w.unlink(A, OWN, A, 100)

# 7 · the cost
N = 10000
w.su.execute("CREATE TABLE cost_ids AS SELECT gen_random_uuid() AS id FROM generate_series(1, %d)" % N)
w.mk(A, "INSERT INTO node (id, body) SELECT id, 'x' FROM cost_ids")
w.su.execute("GRANT SELECT ON cost_ids TO core_app")
def cost(cls, kind=100):
    t = time.perf_counter()
    try:
        with w.app.transaction():
            w.app.execute("SELECT set_config('core.caller', %s, true), set_config('core.class', %s, true)", (A, "%s:%s" % (cls, A) if cls else ""))
            w.app.execute("SET LOCAL statement_timeout = 0")            # a busy machine makes the number bigger, not the test red
            t = time.perf_counter(); w.app.execute("INSERT INTO link (src, dst, kind) SELECT id, %s, %s FROM cost_ids", (TARGET, kind)); t = time.perf_counter() - t
            raise psycopg.Rollback()
    except psycopg.Rollback: pass
    return t * 1e6 / N
rules(); cost(None); runs = {c: sorted(cost(c) for _ in range(5)) for c in (None, "open", None, "open")}
num = {"links": N, "us_per_link_no_class": round(runs[None][2], 1), "us_per_link_open_no_rule": round(runs["open"][2], 1)}
rules(("open", 100, "add", "any")); num["us_per_link_open_one_rule"] = round(sorted(cost("open") for _ in range(5))[2], 1); rules()
C.add("7 the cost was measured", all(v > 0 for v in num.values()), num)
print(num)
finish("rules_shadow", C, "the declared rules are a shadow, nothing changes; %(us_per_link_no_class)s -> %(us_per_link_open_no_rule)s us a link with no rule" % num, num)
