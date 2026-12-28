"""A consent lets its own person into its own group once, while it holds; nothing else does. The consents that hold now are a made table
(access/consent.sql): it agrees with the facts after joins that race, is made again from them alone, and an erase takes a person's with it."""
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
check = lambda: w.one("SELECT core_consent_open_check()")

def cases(tag=""):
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

cases("")
C.add("the application reads no row of the table", w.act(B, "SELECT * FROM consent_open").startswith("refused"))

# many people consent, join and leave at once: each is let in once a consent, and the table agrees with the facts
people = [w.person(9970 + i, "p%d" % i) for i in range(12)]
def joiner(p):
    v = World(w.db, su, app_conn(w.db))                        # a connection of its own
    for _ in range(10): consent(p, p, team, w=v); add(p, w=v); out(p, w=v)
    consent(p, p, team, w=v); consent(p, p, team, w=v); add(p, w=v)   # one used, one left open
    v.app.close()
ts = [threading.Thread(target=joiner, args=(p,)) for p in people]; [t.start() for t in ts]; [t.join() for t in ts]
C.add("after joins that race the table agrees with the facts", check() == 0, w.rows("SELECT * FROM core_consent_open_diff()")[:5])
C.add("...one open consent of each of the 12 is left", w.one("SELECT count(*) FROM consent_open WHERE who = ANY (%s::uuid[])", (people,)) == 12)
for p in people: out(p)
C.add("...and lets each in once more, and no more", all(add(p) == "seen" for p in people) and all(out(p) == "done" and add(p).startswith("refused") for p in people))

# the table is made from the facts alone: emptied, the check counts every consent that holds; made again, it holds them as the joins left them
LIVE = "SELECT consent, who FROM consent_open WHERE until > now() ORDER BY 1"
open_before = w.rows(LIVE)
su.execute("DELETE FROM consent_open")
C.add("emptied, the check counts every consent that holds", check() == len(open_before) > 0, (check(), len(open_before)))
w.run_owner(A, "SELECT core_consent_open_rebuild()")
C.add("made again from the facts, it is what it was", w.rows(LIVE) == open_before and check() == 0)

E = w.person(9990, "leaves"); consent(E, E, team); consent(E, E, team); add(E)
had = w.one("SELECT count(*) FROM consent_open WHERE who = %s", (E,))
w.run(E, "SELECT core_erase_self(%s)", ("e" * 64,))
C.add("an erase takes the person's open consents and the uses of theirs with it", had == 1 and check() == 0
      and w.one("SELECT count(*) FROM consent_open WHERE who = %s", (E,)) + w.one("SELECT count(*) FROM consent_used WHERE who = %s", (E,)) == 0, had)
finish("consent_once", C, "a consent lets its own person into its own group once, while it holds")
