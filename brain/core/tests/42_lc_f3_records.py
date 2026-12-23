"""F3 · erase leaves behind what the system and packages keep about the person (lifecycle-as-built § 3 F3).
The writes are replayed here exactly as today's code makes them, then the person erases themselves:
  * the operator's system records: identity:<person> with its verified_email fact (signin.py:916-926), node-budget:<person>
    with its limit (signin.py:937); the person only sees them;
  * the person's Grant, on which the broker also holds change (signin.py:874-876);
  * package records written into a package group's key space, where the group holds change and the maker's own change goes
    (37:42-43): a Meeting and its Transcript (meetings: meeting-from-hook.json), a CalendarAccount naming the person
    (connectors: account-start.json), a VexaUser record naming the person (base: vexa-user-from-connect, off today).
The person holds no lasting change of their own on any of them, so none is in the erase set (13:32-36).
I1 requires: after the erase, nothing in the brain still names the person or holds their email, meetings or transcripts.
Expected to FAIL today. The same over HTTP, through the real sign-in, is in core/api/lifecycle_test.py."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f3")
P = person(w, 2, "P"); BRK = person(w, 3, "broker identity"); A = person(w, 4, "meetings automation identity")
EMAIL = "p.lc-f3@example.test"

# the operator's records (signin.verified_email, signin.budget_nodes), written as the operator
idn = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("identity:" + P, J({"kind": "PersonIdentity", "of": P})))[0][0]
w.link(op, P, idn, SEE)
w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (idn, J({"kind": "verified_email", "email": EMAIL, "iss": "https://accounts.google.com"})))
bud = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("node-budget:" + P, J({"kind": "Budget", "of": P})))[0][0]
w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (bud, J({"meter": "nodes", "limit": 50})))
w.link(op, P, bud, SEE)
# the person's Grant (signin.account_nodes step 1): written as the person, change for the broker, see for the operator
gr = w.run(P, "SELECT id::text FROM core_node_key(%s, %s)", ("grant:vexa-meetings:auto", J({"kind": "Grant", "connection": "vexa-meetings", "person": P})))[0][0]
w.link(P, BRK, gr, CHANGE); w.link(P, op, gr, SEE)
# package groups (made by the operator, as stand-seed/load.py lands seeds), the automation's identity a member
PG = group(w, op, "meetings"); w.join(op, A, PG)
CG = group(w, op, "connectors"); w.join(op, A, CG)
SG = group(w, op, "service accounts"); w.join(op, A, SG)
mt = w.run(A, "SELECT id::text FROM core_node_space_key(%s, 'vexa_meeting:42', %s)", (PG, J({"kind": "Meeting", "vexa_id": 42, "native_meeting_id": "abc-defg-hij"})))[0][0]
tr = w.run(A, "SELECT id::text FROM core_node_space_key(%s, 'vexa_transcript:42', %s)", (PG, J({"kind": "Transcript", "text": "P said something private"})))[0][0]
w.link(A, P, mt, SEE); w.link(A, P, tr, SEE)
ca = w.run(A, "SELECT id::text FROM core_node_space_key(%s, 'account:cal-1', %s)", (CG, J({"kind": "CalendarAccount", "person": P, "connection": "google-calendar"})))[0][0]
vu = w.run(A, "SELECT id::text FROM core_node_space_key(%s, 'account_by_vexa_user:77', %s)", (SG, J({"kind": "VexaUser", "person": P, "vexa_user": 77})))[0][0]
about = {"identity": idn, "budget": bud, "grant": gr, "meeting": mt, "transcript": tr, "calendar_account": ca, "vexa_user": vu}
C.add("setup: the person holds no lasting change of their own on any record about them except the Grant (co-held by the broker)",
      all(w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3 AND until IS NULL", (P, n)) == (1 if k == "grant" else 0) for k, n in about.items()))

st, rc = erase(w, P)
C.add("setup: the erase ran", st == "done", (st, rc))
left = {k: n for k, n in about.items() if w.one("SELECT count(*) FROM node WHERE id = %s", (n,))}
C.add("F3: no record about the erased person is left in the brain (system, Grant, package records)", left == {},
      num("0 of %d left" % len(about), "%d of %d left: %s" % (len(left), len(about), sorted(left))))
naming = w.rows("SELECT id::text FROM node WHERE id <> %s AND body LIKE %s", (P, "%" + P + "%"))
C.add("F3: no node still names the erased person's id", naming == [], num("0", "%d nodes: %s" % (len(naming), [r[0] for r in naming])))
mail = w.one("SELECT count(*) FROM fact WHERE body::text LIKE %s", ("%" + EMAIL + "%",))
C.add("F3: the erased person's email address is not kept anywhere", mail == 0, num("0 facts", "%d facts hold it" % mail))
numbers.update(records_left=len(left), of=len(about), nodes_naming_person=len(naming), facts_with_email=mail, left=sorted(left))

finish("42_lc_f3_records", C, "F3: erase leaves the system's and the packages' records about the person", numbers,
       "one fresh database on the stand; the system's and packages' writes replayed as their code makes them; acts as core_app")
