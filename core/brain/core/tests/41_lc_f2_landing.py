"""F2 · erase is refused while any landing touches the person or the erase set (lifecycle-as-built § 3 F2).
13:47 deletes landings (kind 110) with everything else; rules_land refuses that delete (21:131-132, 21:185) and erase does not
switch it off (13:43-45). A person's erase must succeed: Kubernetes allows no un-deletable object once delete is asked.
Expected to FAIL today. The test-delete half (signin:478-483) is in core/api/lifecycle_test.py."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f2")

# (a) the documented way to make a tool (core/api/mcp_examples.py:58-65): land a setup on yourself
P1 = person(w, 2, "P1")
S1 = new(w, P1, {"kind": "Setup", "name": "my-tools", "version": 1})
w.link(P1, P1, S1, 110)
st, rc = erase(w, P1)
C.add("F2 (a): a person who landed a setup on themselves can erase themselves", st == "done", num("done", "%s: %s" % (st, rc)))
numbers["own_landing"] = st

# (b) someone else blocks it: a setup only P2 may change, which Q may see, landed by Q on Q's own group. Landing needs only the
# scope's creator (33:117-120) and sight of the setup (21:140-141). (A grant from "all" is the operator group's since step 21,
# 32-public.sql; any sight does, so Q gets a plain see grant here.)
P2 = person(w, 3, "P2"); Q = person(w, 4, "Q (someone who can see the setup)")
S2 = new(w, P2, {"kind": "Setup", "name": "shared-tools", "version": 1})
w.link(P2, Q, S2, SEE)
GQ = group(w, Q, "Q's group")
r = w.act(Q, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (GQ, S2))
C.add("setup (b): Q, who only sees P2's setup, lands it on Q's own group", r == "done", r)
st, rc = erase(w, P2)
C.add("F2 (b): a stranger's landing of the person's setup does not block the person's erase", st == "done", num("done", "%s: %s" % (st, rc)))
r2 = w.act(Q, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 110", (GQ, S2))
st2, rc2 = erase(w, P2, "lc-erase-again")
C.add("F2 (b): ...nor for good: after Q's landing cannot be taken back, the erase still goes through", st2 == "done",
      num("done", "Q ends its landing: %s; erase again: %s: %s" % (r2, st2, rc2)))
numbers["foreign_landing"] = st; numbers["foreign_landing_retry"] = st2

finish("41_lc_f2_landing", C, "F2: a landing that touches the person or the erase set refuses the erase", numbers,
       "one fresh database on the stand; acts as core_app with core.caller set")
