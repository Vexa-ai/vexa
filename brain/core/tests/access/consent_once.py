"""A consent lets its own person into its own group once, while it holds; nothing else does. The consents that hold now are kept in a table
of their own (access/consent.sql): it agrees with the facts after a fill that raced with joins, and a join reads the same before and after."""
import json, threading
from lib import *
J = json.dumps
w = World("core_consent_once"); C = Checks(); su = w.su
A, B, X = (w.person(9960 + i, "person %d" % i) for i in range(3))
new = lambda who, kind: w.run(who, "SELECT core_node_new(%s)::text", (J({"kind": kind}),))[0][0]
team, other = new(A, "Group"), new(A, "Group"); w.link(A, A, team, MEMBER)
def consent(who, on, grp, until="now() + interval '1 hour'", w=w):
    return w.act(who, "INSERT INTO fact (node, body, source) VALUES (%%s, jsonb_build_object('consent', 'member', 'group', %%s::text, 'until', (%s)::text), 'consent')" % until, (on, grp))
add = lambda p, g=None, w=w: w.act(A, "SELECT core_member_add(%s, %s)", (p, g or team))
out = lambda p, g=None, w=w: w.act(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (p, g or team))
RESTART = "INSERT INTO core_setting (key, value) VALUES ('consent_fill', jsonb_build_object('since', now(), 'done', false)) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"   # the fill begins again
check = lambda: w.one("SELECT core_consent_open_check()")

def cases(tag):
    C.add(tag + "with no consent nobody is let in", add(B).startswith("refused"))
    consent(B, B, team); C.add(tag + "a consent lets its person in", add(B) == "seen"); out(B)
    C.add(tag + "a consent already used lets nobody in again", add(B).startswith("refused"))
    C.add(tag + "nobody writes a consent on another person's node", consent(X, B, team).startswith("refused"))
    consent(X, X, team); C.add(tag + "a consent of another person lets B not in", add(B).startswith("refused")); out(X)
    consent(B, B, other); C.add(tag + "a consent to another group lets B not into this one", add(B).startswith("refused"))
    consent(B, B, team, "now() - interval '1 minute'"); C.add(tag + "a consent that ran out lets nobody in", add(B).startswith("refused"))
    consent(B, B, team, "now() + interval '8 days'"); C.add(tag + "a consent longer than 7 days lets nobody in", add(B).startswith("refused"))
    consent(B, B, team); consent(B, B, team); C.add(tag + "two consents let in twice", add(B) == "seen" and out(B) == "done" and add(B) == "seen"); out(B)
    C.add(tag + "...and not a third time", add(B).startswith("refused"))
    C.add(tag + "the table agrees with the facts", check() == 0, check())

cases("table: ")
C.add("the application reads no row of the table", w.act(B, "SELECT * FROM consent_open").startswith("refused"))
su.execute(RESTART); su.execute("DELETE FROM consent_open")
cases("before the fill: ")

# the fill races with consents written and used by many people at once
people = [w.person(9970 + i, "p%d" % i) for i in range(12)]
def joiner(p):
    v = World(w.db, su, app_conn(w.db))                        # a connection of its own
    for _ in range(15): consent(p, p, team, w=v); add(p, w=v); out(p, w=v)
    consent(p, p, team, w=v); consent(p, p, team, w=v); add(p, w=v)   # one used, one left open
    v.app.close()
stop = []
def filler():
    c = connect(w.db); c.autocommit = True
    while not stop:
        if c.execute("SELECT core_consent_fill_more(5)").fetchone()[0] is None: c.execute(RESTART)
    c.close()
ts = [threading.Thread(target=joiner, args=(p,)) for p in people]
f = threading.Thread(target=filler); f.start(); [t.start() for t in ts]; [t.join() for t in ts]; stop.append(1); f.join()
while su.execute("SELECT core_consent_fill_more(1000)").fetchone()[0] is not None: pass
C.add("after a fill that raced with joins the table agrees with the facts", check() == 0, w.rows("SELECT * FROM core_consent_open_diff()")[:5])
C.add("...one open consent of each of the 12 is in the table", w.one("SELECT count(*) FROM consent_open WHERE who = ANY (%s::uuid[])", (people,)) == 12)

# a use whose transaction began before its consent's sorts before it by tx: lay 5,000 facts between them, so the fill meets the consent in
# one batch and its use in the next. Written with the table's trigger off, as on a database from before the table.
P = w.person(9995, "edge"); su.execute("ALTER TABLE fact DISABLE TRIGGER consent_open_add")
early = connect(w.db); early.autocommit = False; early.execute("SET ROLE core_owner"); early.execute("SELECT pg_current_xact_id()")
su.execute("SET ROLE core_owner")
su.execute("INSERT INTO fact (node, body, source, by) SELECT %s, '{}', 'test', %s FROM generate_series(1, 5000)", (P, P)); su.execute("RESET ROLE")
consent(P, P, team); cid = w.one("SELECT max(id) FROM fact WHERE node = %s AND source = 'consent'", (P,))
early.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, jsonb_build_object('consent_used', %s::text, 'group', %s::text), 'consent-used', %s)",
              (P, cid, team, P)); early.commit(); early.close()
su.execute("ALTER TABLE fact ENABLE TRIGGER consent_open_add"); su.execute(RESTART); su.execute("DELETE FROM consent_open")
between = w.one("""SELECT count(*) FROM fact f, (SELECT tx, id FROM fact WHERE node = %s AND id = %s) c,
                   (SELECT tx, id FROM fact WHERE node = %s AND source = 'consent-used') u WHERE (f.tx, f.id) > (u.tx, u.id) AND (f.tx, f.id) < (c.tx, c.id)""", (P, cid, P))
seen = []
while su.execute("SELECT core_consent_fill_more(0.001)").fetchone()[0] is not None:
    seen.append(w.one("SELECT count(*) FROM consent_open WHERE consent = %s", (cid,)))
C.add("a consent used across the edge of a batch is never open during the fill", between >= 5000 and seen and not any(seen), (between, seen[:5]))
C.add("...nor after it, and lets nobody in", check() == 0 and w.one("SELECT count(*) FROM consent_open WHERE who = %s", (P,)) == 0 and add(P).startswith("refused"))
for p in people: out(p)
C.add("...and lets each in once more, and no more", all(add(p) == "seen" for p in people) and all(out(p) == "done" and add(p).startswith("refused") for p in people))
cases("after the fill: ")
E = w.person(9990, "leaves"); consent(E, E, team); consent(E, E, team); add(E)
had = w.one("SELECT count(*) FROM consent_open WHERE who = %s", (E,))
w.run(E, "SELECT core_erase_self(%s)", ("e" * 64,))
C.add("an erase takes the person's open consents and the uses of theirs with it", had == 1 and check() == 0
      and w.one("SELECT count(*) FROM consent_open WHERE who = %s", (E,)) + w.one("SELECT count(*) FROM consent_used WHERE who = %s", (E,)) == 0, had)

# a database restored from a copy: the copy's transaction numbers lie ahead of this server's, so what is written here after the restore has
# lower ones than the copy's older facts. The copy's facts are aged 30 days and given numbers far ahead; a consent written now must open.
R = w.person(9996, "restored"); su.execute("ALTER TABLE fact DISABLE TRIGGER consent_open_add")
su.execute("ALTER TABLE fact DISABLE TRIGGER USER")
su.execute("UPDATE fact SET tx = (tx::text::bigint + 1000000)::text::xid8, at = at - interval '30 days' WHERE node <> %s", (R,))
su.execute("ALTER TABLE fact ENABLE TRIGGER USER"); su.execute("ALTER TABLE fact DISABLE TRIGGER consent_open_add")
consent(R, R, team); su.execute("ALTER TABLE fact ENABLE TRIGGER consent_open_add"); su.execute(RESTART); su.execute("DELETE FROM consent_open")
while su.execute("SELECT core_consent_fill_more(1000)").fetchone()[0] is not None: pass
C.add("on a database restored from a copy whose transaction numbers lie ahead, the fill still opens a consent written after the restore",
      w.one("SELECT count(*) FROM consent_open WHERE who = %s", (R,)) == 1 and add(R) == "seen")
finish("consent_once", C,"a consent lets its own person into its own group once, before the fill, during it and after")
