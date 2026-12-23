"""F13 · the `by` key can stop an erase outright (lifecycle-as-built § 3 F13).
node.by, link.by and fact.by reference node with no ON DELETE (03:13, 03:24, 03:40). Erase deletes its set's nodes (13:60), so it
fails when one of them is the `by` of a row that survives. A row's `by` is its caller, and core_caller() takes any node core.caller
names. The worker acts as an automation's identity: the node the operator made at key automation-identity:<id> (worker.py:25,
:168, :823). Its seed names no other holder and no collection (stand-seed/connectors/automations/ident-connectors.json.seed.json:
change [], see [], no `in`), so the operator alone holds change on it and it is in the operator's erase set (13:32-36).
  (a) as deployed: the operator's automation identity, a member of a package group (as connectors:group), writes a record in that
      group's key space and a fact on it (37:32-45, as meeting-from-hook does); then the operator erases itself;
  (b) the same for an ordinary person, at the database only: P's own node acts as a caller and writes a fact on Q's node. The API
      paths read for this test act only as identities, the operator's automation identities, or sealed identities (self-held,
      never in anyone's erase set), so through the API (a) is the case that occurs.
I1/I3 require each erase to complete. Expected today: a foreign-key error, and nothing erased."""
from lc import *

C = Checks(); numbers = {}

# (a) the operator and its automation identity
w, op = world("core_lc_f13a")
Q = person(w, 2, "Q (co-admin of the package group)")
PG = group(w, op, "connectors"); w.link(op, Q, PG, CHANGE)               # the group survives the operator (Q co-owns it)
AI = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("automation-identity:lc-f13", J({"kind": "Identity", "automation": "lc-f13"})))[0][0]
w.link(op, AI, PG, MEMBER)                                                # the operator links it at enable (seed manifest member_of)
rec = w.run(AI, "SELECT id::text FROM core_node_space_key(%s, 'account:cal-1', %s)", (PG, J({"kind": "CalendarAccount", "connection": "google-calendar"})))[0][0]
w.run(AI, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connectors')", (rec, J({"kind": "synced", "items": 3})))   # source worker is reserved to the core (34)
in_set = w.one("""SELECT count(*) FROM link l WHERE l.kind = 3 AND l.src = %s AND l.dst = %s AND l.until IS NULL
                   AND NOT EXISTS (SELECT 1 FROM link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> %s)
                   AND NOT EXISTS (SELECT 1 FROM closure c WHERE c.node = l.dst AND c.kind = 5)""", (op, AI, op))
by_ai = {t: w.one("SELECT count(*) FROM %s WHERE by = %%s" % t, (AI,)) for t in ("node", "link", "fact")}
C.add("setup: the automation identity is in the operator's erase set (13:32-36) and is the `by` of rows outside it", in_set == 1 and by_ai["node"] >= 1,
      (in_set, by_ai))
st, rc = erase(w, op)
gone = w.one("SELECT count(*) FROM node WHERE id = %s", (AI,)) == 0
C.add("F13 (a): the operator's erase completes when its automation identity has written records (I1)", st == "done",
      num("done", "%s; nothing erased: operator erased %s, identity kept %s; rows naming it as by: %s" % (rc, erased(w, op), not gone, by_ai)))
numbers["a"] = dict(erase=st, error=rc if st != "done" else None, operator_erased=erased(w, op), identity_kept=not gone, rows_by_identity=by_ai)

# (b) an ordinary person, at the database
w, op = world("core_lc_f13b")
P = person(w, 2, "P"); Q = person(w, 3, "Q")
AN = new(w, P, {"kind": "Agent", "name": "P's helper"})                 # P alone holds change on it: in P's erase set
QN = new(w, Q, {"kind": "Note", "text": "Q's note"}); w.link(Q, AN, QN, CHANGE)
w.run(AN, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (QN, J({"kind": "note", "text": "written as P's helper"})))
st, rc = erase(w, P)
C.add("F13 (b): a person's erase completes when a node of theirs has written a fact on someone else's node (I1)", st == "done",
      num("done", "%s; nothing erased: P erased %s, helper kept %s" % (rc, erased(w, P), w.one("SELECT count(*) FROM node WHERE id = %s", (AN,)) == 1)))
numbers["b"] = dict(erase=st, error=rc if st != "done" else None, person_erased=erased(w, P))

finish("49_lc_f13_by_key", C, "F13: the `by` key stops an erase outright", numbers,
       "two fresh databases on the stand; (a) replays the worker's writes as its automation identity; (b) at the database only; acts as core_app")
