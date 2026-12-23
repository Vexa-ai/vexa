"""C16 (core/tests/65_ended.py): an ended identity holds nothing; an ended node is not served publicly.
The slice's tests 1-17 (slice-C16 § Tests; test 2 and the undo checks of tests 16 and 17 are carried by C10, which lands
after C16: slice-C10), on a fresh database with every slice up to C16 installed. A caller acts as core_app with
core.caller set, as brain-api does; the stand's superuser only sets up and reads the owner-only checks. Statements that server.py
and mcp.py serve are read from those files (ast), not copied. The operator and the worker are made as lc.world() makes them (W3).
core_end(n, reason) is C6's; test 4 (core_end_cascade) is C7's. fresh_db brings no "all" (BOOTSTRAP_FIXTURE=1), so the setup makes it,
as 15_public.py does; a grant from "all" is the operator's to give (32-public.sql), so the operator publishes."""
import ast, json, os
import psycopg
from lib import *

SRV, MCP = (os.path.join(REPO, "core", "api", f) for f in ("server.py", "mcp.py"))
def consts(path):
    return {n.targets[0].id: n.value.value for n in ast.parse(open(path).read()).body if isinstance(n, ast.Assign) and len(n.targets) == 1
            and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
def fn(path, name):
    return next(n for n in ast.walk(ast.parse(open(path).read())) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
def sql_in(path, name):
    """the SQL string literals inside function `name` (the statements it runs)"""
    return [s.value for s in ast.walk(fn(path, name)) if isinstance(s, ast.Constant) and isinstance(s.value, str) and "SELECT" in s.value]
K, KM = consts(SRV), consts(MCP)
J = json.dumps

su, app = fresh_db("core_ended"); w = World("core_ended", su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))                  # "all", as 15_public.py makes it
OP = w.person(9801, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
WK = w.run(OP, "SELECT core_key_id('core:worker')::text")[0][0]                      # W3: the worker's identity at the operator's seed key
w.run(WK, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),)); w.run_owner(OP, "SELECT core_worker_repair()")
P, Q, R, R2 = (w.person(9802 + i, "person %d" % i) for i in range(4))

def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def ident(n):
    """an operator-made automation identity (automation-identity:<aid>, by the operator; not a core_identity)"""
    return w.run(OP, "SELECT id::text FROM core_node_key(%s, %s)", ("automation-identity:a%d" % n, J({"kind": "Identity", "automation": "a%d" % n})))[0][0]
def one(who, sql, p=None): return w.run(who, sql, p)[0][0]
def code(who, sql, p=None):
    try: w.run(who, sql, p); return "ok"
    except psycopg.Error as e: return e.sqlstate
def end(n, who=OP): return one(who, "SELECT core_end(%s, 'person')", (n,))
def unend(n, who=OP): return one(who, "SELECT core_unend(%s, 'person')", (n,))       # C10
def see(who, x): return one(who, "SELECT core_may_see(%s)", (x,))
def chg(who, x): return one(who, "SELECT core_may_change(%s)", (x,))
links = lambda: w.one("SELECT count(*) FROM link")
FIND = "SELECT count(*) FROM core_find('Card', NULL, NULL, NULL, NULL, NULL, false, NULL, false, 50, 1000)"
SORTED = "SELECT count(*) FROM core_find_sorted('Card', NULL, NULL, NULL, NULL, NULL, false, 'title', NULL, NULL, NULL, NULL, false, 10, 1)"

# 1. an operator-made automation identity, ended: no right anywhere, "all" included; lists empty; no new node
X = ident(1); T1, T2, T3 = (mk(OP, {"kind": "Card", "title": "t%d" % i}) for i in range(3))
w.link(OP, X, T1, SEE); w.link(OP, X, T2, CHANGE); w.link(OP, ALL, T3, SEE)
S1, TL1 = mk(OP, {"kind": "Setup", "name": "s1", "version": 1, "shape": "Setup/1"}), mk(OP, {"kind": "Tool", "name": "tl1", "shape": "Tool/1"})
w.link(OP, TL1, S1, IN); w.link(OP, X, S1, SEE); w.link(OP, X, TL1, SEE)          # a Tool in an operator's Setup, both seen by X
DECL = lambda: one(X, "SELECT count(*) FROM core_declared(%s)", (S1,))
ACC = lambda: w.run_owner(X, "SELECT count(*) FROM core_access(ARRAY[%s, %s]::uuid[])", (T1, T2))[0][0]   # core_access is owner-only
C.add("1 before the end: X sees T1, changes T2, sees T3 through «all», finding by kind past `most` is 54000, core_declared and core_access answer rows",
      see(X, T1) and chg(X, T2) and see(X, T3) and code(X, SORTED) == "54000" and DECL() > 0 and ACC() == 2, (DECL(), ACC()))
n_links = links(); E1 = end(X)
C.add("1 ended: core_may_see and core_may_change false on every target it held, «all»'s included", E1 and not (see(X, T1) or see(X, T2) or chg(X, T2) or see(X, T3)))
C.add("1 ended: core_groups is empty («all» too); core_list, core_find, core_find_sorted (past `most`: no 54000) answer nothing",
      one(X, "SELECT cardinality(core_groups())") == 0 and one(X, "SELECT count(*) FROM core_list(NULL, 100)") == 0
      and one(X, FIND) == 0 and code(X, SORTED) == "ok" and one(X, SORTED) == 0)
C.add("1 ended: core_may_see_any, core_access and core_declared answer nothing",
      one(X, "SELECT cardinality(core_may_see_any(ARRAY[%s, %s, %s]::uuid[]))", (T1, T2, T3)) == 0 and ACC() == 0 and DECL() == 0, (ACC(), DECL()))
C.add("1 ended: a node insert as it is refused 42501 (node_owner)", code(X, "SELECT core_node_new('{\"kind\":\"Card\"}')") == "42501")

# 2. undo (C10): every right back, no link written
U2 = unend(X)
C.add("2 undone: every right is back and no link was written by the end or the undo",
      U2 and see(X, T1) and chg(X, T2) and see(X, T3) and links() == n_links, (links(), n_links))

# 3. an ended group keeps granting to its members (decision 11)
G3 = mk(OP, {"kind": "Group", "name": "g3"}); w.join(OP, P, G3); T4 = mk(OP, {"kind": "Card", "title": "t4"}); w.link(OP, G3, T4, SEE)
end(G3)
C.add("3 a member of an ended group still sees what the group was granted", see(P, T4) is True)

# 4. a sealed automation ended: C7's cascade ends its self-held identity, which then reads nothing
A4 = mk(OP, {"kind": "Automation", "name": "a4"}); w.link(OP, ALL, A4, SEE); S4 = fid(9841)
w.run(S4, "SELECT core_node_self(%s)", (J({"kind": "Identity", "automation": A4, "sealed": True}),)); w.link(S4, S4, A4, 6)
T5 = mk(OP, {"kind": "Card", "title": "t5"}); w.link(OP, S4, T5, SEE)
end(A4); one(WK, "SELECT core_end_cascade(500)")
C.add("4 the cascade ended the sealed identity, and it reads nothing", w.one("SELECT count(*) FROM node_end WHERE node = %s", (S4,)) == 1
      and not see(S4, T5) and one(S4, "SELECT cardinality(core_groups())") == 0)

# 5. the operator and the worker are never ended (fact_end_kept)
REC = "SELECT core_end_rec(%s, 'node.end', '{\"reason\": \"person\", \"because\": null}'::jsonb)"   # erase's path writes the same record (C11)
for who, nm in ((OP, "operator"), (WK, "worker")):
    C.add("5 core_end on the %s is refused 42501" % nm, code(OP, "SELECT core_end(%s, 'person')", (who,)) == "42501")
    try: w.run_owner(OP, REC, (who,)); r5 = "ok"
    except psycopg.Error as e: r5 = (e.sqlstate, "never ended" in str(e))
    C.add("5 the end record itself (core_end_rec, erase's path) on the %s is refused 42501 by fact_end_kept" % nm, r5 == ("42501", True), r5)

# 6. core_sweep stays end-blind: the grants an ended X gave are kept
X6 = ident(6); T6, U6 = mk(OP, {"kind": "Card", "title": "t6"}), mk(OP, {"kind": "Card", "title": "u6"})
w.link(OP, X6, T6, CHANGE); w.link(OP, X6, U6, SEE); w.link(X6, P, T6, SEE)                     # X6 gives P see on T6
end(X6); w.unlink(OP, X6, U6, SEE)                                                            # an unrelated delete
gave = lambda: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (P, T6))
k6a = gave(); w.run_owner(OP, "SELECT core_sweep(%s)", (X6,)); k6b = gave()      # the sweep of what X6 gave
C.add("6 after an unrelated delete and a sweep read as X6, the grant X6 gave stays", k6a == 1 and k6b == 1 and see(P, T6), (k6a, k6b))

# 7. published host: an ended page answers nothing on the public path, a live one serves (no route records; the map is a declaration)
def served(name, nid):
    """each statement of server.py's `name` on the public path (read as "all"): a row means served"""
    out = []
    for s in sql_in(SRV, name):
        if "core_ended_at(id) IS NULL" not in s: continue
        r = w.run(ALL, s, (nid,)); out.append(bool(r) and r[0][0] is not False)
    return out
OW = w.person(9871, "host owner")
PG_E, PG_L = mk(OW, {"kind": "Page", "content": "e"}), mk(OW, {"kind": "Page", "content": "l"})
for n in (PG_E, PG_L): w.link(OW, OP, n, CHANGE); w.link(OP, ALL, n, SEE)          # the operator publishes
end(PG_E, OW)
for name in ("pub_node", "by_owner", "host_bytes"):          # owner_bytes is host_bytes; _web_host and host_target's route records are gone
    # (a host's map is a declaration: host_target reads it with no SQL, and an ended setup's declarations go, 75_declarations §7)
    e, l = served(name, PG_E), served(name, PG_L)
    C.add("7 %s: the ended node answers nothing, the live one is read (the statement carries «not ended»)" % name, e and not any(e) and all(l), (e, l))

# 8. the verify check is 0 with ended identities that hold grants (X6 holds grants now; S4 too once C7 adds test 4)
C.add("8 core_ended_holder_check() is 0 with ended identities holding live grants", w.one("SELECT core_ended_holder_check()") == 0)

# 9. not written here: SR1's check runs on a live brain, not on a fresh database

# 10. rule 3 (O3): a change link held only by an ended identity is not a "last" one to keep; an ended group still counts
X10 = ident(10); N10 = mk(P, {"kind": "Card", "title": "n10"}); w.link(P, X10, N10, CHANGE); end(X10)
C.add("10 the last live holder's revoke is refused 23514 when the only other holder has ended",
      code(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (P, N10)) == "23514")
G10 = mk(OP, {"kind": "Group", "name": "g10"}); w.join(OP, Q, G10); N11 = mk(P, {"kind": "Card", "title": "n11"})
w.link(P, G10, N11, CHANGE); end(G10)
C.add("10 with an ended group (with a member) holding change, the revoke goes through as today",
      code(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (P, N11)) == "ok")

# 11. O2: the public read's writer check keeps a page written by an ended writer; an ended page still answers nothing
OG = mk(OP, {"kind": "Group", "name": "owner group"}); X11, X12 = ident(11), ident(12)
w.link(OP, X11, OG, CHANGE); w.link(OP, X12, OG, MEMBER)                                       # X11 changes OG; X12 is a member only
for x in (X11, X12):
    pg = mk(x, {"kind": "Page", "content": "by an identity"}); w.link(x, OP, pg, CHANGE); w.link(OP, ALL, pg, SEE); end(x)
    by = [r for s in sql_in(SRV, "by_owner") if "core_ended_at(id) IS NULL" in s for r in w.run(ALL, s, (pg,))]
    kept = one(x, "SELECT core_writer_kept(%s::uuid)", (OG,))
    C.add("11 %s ended: by_owner still reads its page and writer_kept still answers true" % ("the change holder" if x == X11 else "the member"),
          by and str(by[0][0]) == x and kept is True, (by, kept))
    end(pg)
    C.add("11 the same page ended answers nothing (404)", not [r for s in sql_in(SRV, "by_owner") if "core_ended_at" in s for r in w.run(ALL, s, (pg,))])

# 12. O1: a grant an ended identity gave stays in force; listed, counted by verify, not a fault
lst = [tuple(map(str, r)) for r in w.rows("SELECT gave, holder, target FROM core_ended_grants()")]
vr = dict(w.rows("SELECT name, faults FROM core_report.verify_report()"))
C.add("12 P still sees T6, which X6 gave before its end; core_ended_grants lists it", see(P, T6) and (X6, P, T6) in lst, lst)
C.add("12 verify_report lists core_ended_grants with that count, and shared/deploy/bin/verify prints it without counting a fault",
      vr.get("core_ended_grants") == len(lst) and "core_ended_grants" in open(os.path.join(REPO, "shared", "deploy", "bin", "verify")).read(), vr)

# 13. O6: an ended caller's DECLARED and SETUPS reads return no landed tool
X13 = ident(13); S13, T13 = mk(OP, {"kind": "Setup", "name": "s13", "version": 1, "shape": "Setup/1"}), mk(OP, {"kind": "Tool", "name": "t13", "shape": "Tool/1"})
w.link(OP, X13, X13, SEE); w.link(OP, T13, S13, IN); w.link(OP, X13, S13, SEE); w.link(OP, X13, T13, SEE); w.link(OP, X13, S13, 110)
landed = lambda: (one(X13, "SELECT count(*) FROM core_landed_tools()"),
                  [r[6] for r in w.run(X13, KM["DECLARED"], {"sh": S13}) if str(r[3]) == S13], len(w.run(X13, KM["SETUPS"])))
before = landed(); end(X13); after = landed()
C.add("13 landed before the end, nothing landed after: core_landed_tools, DECLARED's landed_seq and SETUPS",
      before[0] > 0 and any(before[1]) and after[0] == 0 and not any(after[1]) and after[2] == 0, (before, after))

# 14. row 2: an ended member of operator:group, and an ended holder of change on it, count as no writer
OPG = one(OP, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "operator"}),))
X14m, X14c = ident(141), ident(142); w.link(OP, X14m, OPG, MEMBER); w.link(OP, X14c, OPG, CHANGE)
HOLDS = sql_in(SRV, "holds")[0]                                     # op_writer, wrote_as and connections.py's two writer checks read it
writer = lambda x: bool(w.run(x, HOLDS, (OPG, x, OPG)))
pre = (writer(X14m), writer(X14c)); end(X14m); end(X14c)
C.add("14 holds() (op_writer, wrote_as, connections.py) counts both before their end and neither after", pre == (True, True) and not writer(X14m) and not writer(X14c), pre)

# 15. row 5: an ended caller reads no closure row, no link, no creator row, no `in` link from a node it made; shortens nothing
X15 = ident(15); G15, COL = mk(OP, {"kind": "Group", "name": "g15"}), mk(OP, {"kind": "Collection", "name": "c15"})
w.link(OP, X15, G15, MEMBER); w.link(OP, X15, COL, CHANGE); N15 = mk(X15, {"kind": "Card", "title": "n15"}); w.link(X15, N15, COL, IN)
w.link(OP, X15, T1, SEE, "2100-01-01T00:00:00Z")
own = lambda: (one(X15, "SELECT count(*) FROM closure WHERE node = %s", (X15,)), one(X15, "SELECT count(*) FROM link WHERE src = %s OR dst = %s", (X15, X15)),
               one(X15, "SELECT count(*) FROM core_creator WHERE holder = %s", (X15,)), one(X15, "SELECT count(*) FROM link WHERE src = %s AND kind = 5", (N15,)))
b15 = own(); end(X15); a15 = own()
cut = w.run(X15, "UPDATE link SET until = now() + interval '1 hour' WHERE src = %s AND dst = %s AND kind = 2", (X15, T1))
C.add("15 own rows seen before the end, none after (closure, links, creator, the `in` link of its node)", all(b15) and a15 == (0, 0, 0, 0), (b15, a15))
C.add("15 whoami's groups read lists none, and shortening its own grant changes no row", one(X15, "SELECT count(*) FROM closure WHERE kind = 1") == 0 and cut == 0)

# 16. G7: the named refusal's SQL half and its wiring. The door calls run on the API stand, in C3a's request_test.py check 12
# (C16's hunk there); not written here (no stand in core/tests). The wiring check below covers all three returns of H.caller.
X16 = ident(16); end(X16); e16 = one(X16, "SELECT core_caller_ended()"); p16 = one(P, "SELECT core_caller_ended()")
hc = next((ast.unparse(n) for n in fn(SRV, "H").body if isinstance(n, ast.FunctionDef) and n.name == "caller"), "")
C.add("16 core_caller_ended() is true for the ended caller and false for a live one (after C10's undo: carried by C10)", e16 is True and p16 is False)
unend(X16)
C.add("16 after C10's undo core_caller_ended() is false for X16", one(X16, "SELECT core_caller_ended()") is False)
C.add("16 H.caller calls not_ended on its three returns (connector, session, signed token)", hc.count("not_ended(") == 3, hc.count("not_ended("))

# 17. grants held by an ended identity are marked, not hidden
X17 = ident(17); x17 = mk(OP, {"kind": "Card", "title": "x17"}); w.link(OP, X17, x17, SEE); w.link(OP, X17, x17, CHANGE); w.link(OP, P, x17, SEE)
w.link(OP, R, x17, SEE); w.link(OP, R, X17, SEE); w.link(OP, R2, x17, SEE)                 # R may read X17; R2 may not
GL = "SELECT holder::text, kind, holder_ended FROM core_grant_list(%s, false, false, NULL, NULL, NULL, 100)"
mark = lambda who: {(h, k): e for h, k, e in w.run(who, GL, (x17,))}
end(X17); m_op, m_r, m_r2 = mark(OP), mark(R), mark(R2)
C.add("17 as x17's changer: both of X17's grants say holder_ended true, P's says false",
      m_op.get((X17, 2)) is True and m_op.get((X17, 3)) is True and m_op.get((P, 2)) is False, m_op)
C.add("17 a see-only reader who may read X17 sees the mark; one who may not is told nothing of X17's end",
      m_r.get((X17, 2)) is True and not any(e for (h, k), e in m_r2.items() if h == X17), (m_r, m_r2))
C.add("17 get_node's grants piece carries holder_ended (NODE_REST as served)", "'holder_ended', g.holder_ended" in open(SRV).read())
unend(X17)
C.add("17 after C10's undo the mark says false again", mark(OP).get((X17, 2)) is False)

finish("65_ended", C, "an ended identity holds nothing; an ended node is not served publicly (C16)")
