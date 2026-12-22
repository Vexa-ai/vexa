"""The account link (core/api/binding.py; shared layer/keys rev 5, rules 3 and 8): a signed-in person reaches
the one account record that is `about` them, found by the link and read as the person. One record -> reached; none -> none;
two -> refused; a record the person may not see, or one whose record or link an untrusted writer wrote, is never counted."""
import json, os, sys
from lib import *
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
import binding as AL
SV = "vexa"     # the service the deployment names (BRAIN_BROKER_SERVICE); the record's field is <service>_user

su, app = fresh_db("core_account_link"); w = World("core_account_link", su, app); C = Checks()
ABOUT = 131                                     # any declared kind >= 100; production resolves the name `about` to its number
T = w.person(9501, "the trusted writer"); P1 = w.person(9502, "one account"); P2 = w.person(9503, "no account")
P3 = w.person(9504, "two accounts"); P4 = w.person(9505, "an account they may not see"); X = w.person(9506, "a stranger")
trusted = lambda by: str(by) == T


def record(n, person, uid, see=True, by=T):
    a = w.node(by, n, json.dumps({"kind": "Record", AL.field(SV): uid}))
    if see and by != person: w.link(by, person, a, SEE)
    if by == T: w.act(person, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (T, person))   # the person lets the trusted writer see them
    w.link(by, a, person, ABOUT)                  # the core's rule: change on the record and see on the person
    return a


def ask(caller, person): return w.run(caller, AL.SQL, AL.params(person, ABOUT, SV))


A1 = record(9601, P1, "1523")
r = ask(P1, P1)
C.add("one account about the person: the person's read finds exactly it", [x[0] for x in r] == [A1], r)
C.add("one account: reached, with the user id of its plain field", AL.pick(r, trusted, SV) == ("one", "1523", A1, T), AL.pick(r, trusted, SV))
C.add("the row carries who wrote the record and who wrote the link", r and r[0][2] == T and r[0][3] == T, r)
r = ask(P2, P2)
C.add("no account: nothing found, the answer is none", r == [] and AL.pick(r, trusted, SV)[0] == "none", r)
record(9602, P3, "7"); record(9603, P3, "8")
r = ask(P3, P3)
C.add("two accounts: both found, the answer is many (refused)", len(r) == 2 and AL.pick(r, trusted, SV)[0] == "many", r)
record(9604, P4, "9", see=False)
r = ask(P4, P4)
C.add("an account about the person that the person may not see is not found", r == [] and AL.pick(r, trusted, SV)[0] == "none", r)
C.add("a stranger's read of another person's account finds nothing", ask(X, P1) == [])
# the person writes a record about themself: whatever the core lets them write, it is never counted
try: mine = record(9605, P1, "999", by=P1); wrote = True
except Exception as e: wrote = False
r = ask(P1, P1)
C.add("a record the person wrote about themself (%s) is not counted: still the one trusted account" % ("written" if wrote else "refused by the core"),
      AL.pick(r, trusted, SV) == ("one", "1523", A1, T), r)
# a stranger writes a record about the person and shows it to them: found by the read, not counted, and no lock-out
try: record(9606, P1, "666", by=X); swrote = True
except Exception as e: swrote = False
r = ask(P1, P1)
C.add("a stranger's record about the person (%s) neither binds nor locks out" % ("written" if swrote else "refused by the core"),
      AL.pick(r, trusted, SV) == ("one", "1523", A1, T), r)
# one record, two persons: the record is nobody's
A5 = record(9608, w.person(9507, "shares a user"), "55"); Q = w.person(9508, "the other person on that user")
w.link(T, Q, A5, SEE); w.must(Q, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (T, Q)); w.link(T, A5, Q, ABOUT)
for who in (fid(9507), Q):
    r = ask(who, who); st, uid, rec, by = AL.pick(r, trusted, SV)
    mine = w.run(who, AL.SQL_TARGETS, (rec, ABOUT)) if rec else []
    ends = w.run(by, AL.SQL_TARGETS, (rec, ABOUT)) if rec else []
    C.add("two persons on one user: person %s finds the record; read as its trusted writer it has two ends, so it is shared (refused)" % who[-4:],
          (st, uid, by) == ("one", "55", T) and len(ends) == 2 and AL.shared(ends, trusted, who), (st, ends))
    C.add("the walls: read as person %s, only their own end of that record is seen (why the second read is the writer's)" % who[-4:],
          [e[0] for e in mine] == [who], mine)
ends = w.run(T, AL.SQL_TARGETS, (A1, ABOUT))
C.add("the one-person record is not shared", ends == [(P1, T)] and not AL.shared(ends, trusted, P1), ends)
C.add("with nobody trusted, nothing is an account", AL.pick(r, lambda by: False, SV)[0] == "none")
# a Card about the person that only mentions the field in its text is not an account
c = w.node(T, 9607, json.dumps({"kind": "Card", "text": 'see "%s"' % AL.field(SV)})); w.link(T, P2, c, SEE)
w.must(P2, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (T, P2)); w.link(T, c, P2, ABOUT)
r = ask(P2, P2)
C.add("a node about the person that only mentions the field is not an account", AL.pick(r, trusted, SV)[0] == "none", r)
finish("17_account_link", C, "account link: one reached, none and two refused, unseen or untrusted never counted; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "plain SQL (binding.SQL) by core_app as the person; kind 131 stands for `about`; trusted = one writer; the fact the door records on a refusal is tested offline (connections_test), not here")
