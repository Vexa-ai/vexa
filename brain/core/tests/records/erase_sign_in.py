"""A person's own delete takes the two records the operator keeps about them: their sign-in's, with the verified email, and their budget.
Nobody else's go. A sign-in record of a deleted person that is there all the same is counted in the health report, as a number and no fault;
so are the people with a budget, who signed in by the open sign-up."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_sign_in")
P = person(w, 2, "P"); Q = person(w, 3, "Q")

def records(who, mail):                       # as the sign-in writes them (core/api/signin): the operator's, and the person sees them
    i, b = (w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", (key + who, J({"kind": kind, "of": who})))[0][0]
            for key, kind in (("identity:", "PersonIdentity"), ("node-budget:", "Budget")))
    w.link(op, who, i, SEE); w.link(op, who, b, SEE)
    w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (i, J({"kind": "verified_email", "email": mail})))
    w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (b, J({"meter": "nodes", "limit": 50})))
    w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'meter')", (b, J({"meter": "nodes", "use": 7})))
    return i, b
there = lambda ids: w.one("SELECT count(*) FROM node WHERE id = ANY (%s::uuid[])", (list(ids),))
mails = lambda m: w.one("SELECT count(*) FROM fact WHERE body::text LIKE %s", ("%" + m + "%",))
report = lambda name="core_deleted_sign_ins": dict(w.rows("SELECT name, faults FROM core_report.verify_report()"))[name]

p, q = records(P, "p@example.test"), records(Q, "q@example.test")
C.add("both people's records are there", there(p) == 2 and there(q) == 2 and report() == 0)
C.add("the report counts the people with a budget, two", report("core_open_people_count") == 2, report("core_open_people_count"))
st, rc = erase(w, P)
C.add("P is deleted, and with P the two records, the email and what was counted", st == "done" and there(p) == 0 and mails("p@example.test") == 0
      and w.one("SELECT count(*) FROM fact WHERE node = ANY (%s::uuid[])", (list(p),)) == 0 and w.one("SELECT count(*) FROM meter WHERE node = %s", (p[1],)) == 0, (st, rc))
C.add("Q's stay, with the email, the limit and the count", there(q) == 2 and mails("q@example.test") == 1
      and w.rows("SELECT lim, used FROM meter WHERE node = %s", (q[1],)) == [(50, 7)], w.rows("SELECT lim, used FROM meter WHERE node = %s", (q[1],)))
C.add("nobody but Q and the operator sees Q's", w.one("SELECT count(*) FROM link WHERE dst = ANY (%s::uuid[]) AND src NOT IN (%s, %s)", (list(q), Q, op)) == 0)
records(P, "late@example.test")
C.add("a sign-in record of a deleted person is counted, one", report() == 1, report())
C.add("and the people with a budget, Q and the late one", report("core_open_people_count") == 2, report("core_open_people_count"))

finish("erase_sign_in", C, "a person's own delete takes their sign-in record and their budget", numbers, "one fresh database; acts as core_app")
