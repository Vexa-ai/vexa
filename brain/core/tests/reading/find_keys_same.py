"""The caller's own keys are the same set as the body before step 137 gave, for every caller and every value of gone.
The body before is kept here as the comparison: it took the caller's setup links that did not land and gave way, and then subtracted every
Collection of the brain. A mixed brain: own setups that landed, that gave way, collections that landed, collections of others, a group's, ended
ones. Five callers, gone true, false and null. A fresh database; callers act as core_app."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

import json
from lib import *
J = json.dumps

BEFORE = """CREATE FUNCTION public.core_find_keys_before(me uuid, gone boolean) RETURNS uuid[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE side uuid[] := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                             UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
BEGIN
  RETURN side || ARRAY(
    SELECT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (side)
       AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                     AND (a.until IS NULL OR a.until > now()))
    EXCEPT (SELECT x.dst FROM public.link_other x WHERE x.src = ANY (side) AND x.kind = 110 AND gone IS NOT TRUE
            EXCEPT SELECT d.setup FROM public.landed d WHERE d.scope = ANY (side)
            EXCEPT SELECT h.node FROM public.record_head h WHERE h.kind = 'Collection'));
END$$"""

DB = "core_find_keys_same"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
su.execute("SET ROLE core_owner"); su.execute(BEFORE); su.execute("RESET ROLE")
OP = w.person(9901, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A, B, M, N = (w.person(9902 + i, "person %d" % i) for i in range(4))

def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def land(who, side, n): return w.act(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (side, n))
def folder(who, kind, name, v, *holders):
    n = mk(who, {"kind": kind, "name": name, "version": v, "shape": kind + "/1"})
    for h in holders: w.link(who, h, n, SEE)
    w.link(who, mk(who, {"kind": "Page", "name": "in " + name}), n, IN)   # a key is a collection that holds something
    return n

team = mk(A, {"kind": "Group", "name": "team"}); w.join(A, M, team)
done = []
# on "all": two versions of a setup and of a collection, a setup that never landed, one landed then ended
s1, s2, c1, c2 = folder(OP, "Setup", "Notes", 1, ALL), folder(OP, "Setup", "Notes", 2, ALL), folder(OP, "Collection", "Shelf", 1, ALL), folder(OP, "Collection", "Shelf", 2, ALL)
never, ended = folder(OP, "Setup", "Draft", 1, ALL), folder(OP, "Setup", "Old", 1, ALL)
done += [land(OP, ALL, x) for x in (s1, c1, ended)] + [land(OP, ALL, x) for x in (s2, c2)]
# a person's own side: setups that landed and gave way, a collection of its own
a1, a2, ac = folder(A, "Setup", "Mine", 1), folder(A, "Setup", "Mine", 2), folder(A, "Collection", "My shelf", 1)
done += [land(A, A, a1), land(A, A, ac), land(A, A, a2)]
# a collection of somebody else, which B sees and landed on its own side too
bc = folder(B, "Collection", "Theirs", 1, A)
done += [land(B, B, bc), land(A, A, bc)]
# a group's: two versions landed on the group's side, one collection there
g1, g2, gc = folder(A, "Setup", "Team", 1, team), folder(A, "Setup", "Team", 2, team), folder(A, "Collection", "Team shelf", 1, team)
done += [land(A, team, g1), land(A, team, gc), land(A, team, g2)]
w.run(OP, "SELECT core_end(%s, 'person')", (ended,)); w.run(A, "SELECT core_end(%s, 'person')", (a1,))
C.add("the mixed brain is made: every landing went through", all(x == "done" for x in done), done)
seen = {}

for who, name in ((OP, "the operator"), (A, "a person with setups of its own"), (B, "a person who landed another's collection"), (M, "a member of a group"), (N, "a person with nothing")):
    for gone in (True, False, None):
        old, new = (w.run_owner(who, "SELECT public.%s(%%s, %%s)::text[]" % f, (who, gone))[0][0] for f in ("core_find_keys_before", "core_find_keys"))
        seen[(name, gone)] = len(new)
        C.add("%s, gone %s: the same keys as before" % (name, gone), set(old) == set(new), {"only before": sorted(set(old) - set(new)), "only now": sorted(set(new) - set(old)), "keys": len(new)})
C.add("the brain is mixed enough: some caller has setups left out, which come back with gone",
      any(seen[(n, True)] > seen[(n, False)] for n, _ in [(k[0], 0) for k in seen]), seen)
su.close(); app.close()
finish("find_keys_same", C, "the caller's own keys are the same set as before, for five callers and every value of gone")
