"""F11 (a) · an upgrade leaves the old version behind (lifecycle-as-built § 3 F11), the limit half; F11 (b) is 47_lc_f11b_upgrade.py.
  (a) "a Gate dropped by a newer version keeps its old limit fact" (21:10, limit (f)): land v1 with a Gate, then v2 without it.
The loader half (stand-seed/load.py:131-134 never removes a seed dropped from git, never edits one that exists) is
packages/load_lifecycle_test.py. Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f11a")
Q = person(w, 2, "Q (the scope's admin)")
S = new(w, Q, {"kind": "Collection", "name": "Q's scope"})
V1 = new(w, Q, {"kind": "Setup", "name": "gated", "version": 1})
GT = new(w, Q, {"kind": "Gate", "meter": "calls", "limit": 5}); w.link(Q, GT, V1, IN)
w.link(Q, S, V1, 110)
C.add("setup: v1's Gate set the limit on the scope", w.one("SELECT lim FROM meter WHERE node = %s AND key = 'calls'", (S,)) == 5)
V2 = new(w, Q, {"kind": "Setup", "name": "gated", "version": 2})          # v2 drops the Gate
w.link(Q, S, V2, 110)
lim = w.one("SELECT lim FROM meter WHERE node = %s AND key = 'calls'", (S,))
facts = w.one("SELECT count(*) FROM fact WHERE node = %s AND body ? 'limit' AND body->>'meter' = 'calls'", (S,))
landed = w.one("SELECT version FROM landed WHERE scope = %s AND name = 'gated'", (S,))
C.add("setup: v2 is the landed version", landed == 2, landed)
C.add("F11 (a): after v2 drops the Gate, no limit from v1 is left on the scope (I1)", lim is None,
      num("no limit for 'calls'", "meter limit %s, %d v1 limit fact(s)" % (lim, facts)))
numbers.update(limit_after_upgrade=lim, old_limit_facts=facts)

finish("47_lc_f11a_upgrade", C, "F11 (a): an upgrade leaves the old version's limit", numbers, "one fresh database on the stand")
