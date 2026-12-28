"""The caller as it reads itself: its own node, its groups and its own space (GET /v1/whoami), and the seal that binds a browser
submission to its caller."""

import hashlib
import hmac
import json

from core.api.records import needs_above
from core.api.request import context

from core.api.request import transaction

# whoami's own space: the nodes the caller or its groups were granted see or change on that the caller may see, those granted to the caller
# directly first, then by id descending, 100 of them, each body cut to 200 characters. The ids come first, the bodies of the 100 after.
# A live grant from the caller or one of its groups already means "may see" (core_may_see's own condition, and node_see's), so only a node
# whose every such grant has ended is checked, and only as far as the ordered list is read: a caller may hold thousands of grants, and
# running core_may_see on each, or grouping whole bodies before LIMIT, takes seconds.
SPACE = """WITH c AS MATERIALIZED (
    SELECT l.dst AS id, min(CASE WHEN l.src = %(me)s::uuid THEN 0 ELSE 1 END) AS mine, bool_or(l.until IS NULL OR l.until > now()) AS live,
           max(l.seq) AS seq FROM link l WHERE l.kind IN (2, 3) AND l.src = ANY (%(h)s::uuid[]) GROUP BY l.dst),
  k AS MATERIALIZED (
    SELECT s.id, s.mine, s.seq FROM (SELECT c.id, c.mine, c.live, c.seq FROM c ORDER BY c.mine, c.seq DESC OFFSET 0) s
     WHERE (s.live OR (core_may_see(s.id) AND EXISTS (SELECT 1 FROM node e WHERE e.id = s.id)))
       AND (%(gone)s OR core_ended_at(s.id) IS NULL) LIMIT 100)
  SELECT n.id, left(n.body, 200), k.mine, core_ended_at(n.id) IS NOT NULL FROM k JOIN node n ON n.id = k.id ORDER BY k.mine, k.seq DESC"""


def session_submission(me, name, args, at):
    """Authenticate browser-only submissions across replicas. Bind every input and the caller."""
    raw = json.dumps([me, name, args, at], sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(needs_above.calls.CFG["k_token"], b"session-submission-v1\0" + raw, hashlib.sha256).hexdigest()


def whoami(caller, q=None):
    gone = context.flag(q or {}, "ended")                                     # ended=1: ended nodes in the space too, each marked
    want = (q or {}).get("space", [None])[0] in (None, "") or context.flag(q, "space")  # space=0: no own space (the SPACE statement is most of the call's cost)
    with transaction.tx(caller) as c:
        groups = [str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()]
        groups = [g for g in groups if g not in (caller, transaction.ALL)]
        # the groups' bodies in one statement, answered in the groups' own order (None where the caller may not see one)
        vis = {str(i): b for i, b in c.execute("SELECT id, body FROM node WHERE id = ANY (%s::uuid[]) AND core_may_see(id)",
                                                (groups,)).fetchall()} if groups else {}
        named = [{"id": g, "body": vis.get(g)} for g in groups]
        me = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id)", (caller,)).fetchone()
        # own space: what the caller holds directly (a see or change grant) first, then what its own groups hold, 100 in all;
        # a node visible only through "all" (public files, the panel shell's) is not "own" and is left out
        space = []
        if want:
            space = [dict({"id": str(i), "body": b}, **({"ended": True} if e else {}))
                     for i, b, _, e in c.execute(SPACE, {"me": caller, "h": [caller] + groups, "gone": gone}).fetchall()]
    # elevated: this request's own step-up (request/context.py elevated_for), a read-only sign that a step-up took, with no write to try it
    return {"caller": caller, "node": {"body": me[0], "rev": me[1]} if me else None, "groups": named, "space": space,
            "elevated": context.elevated_for(caller)}
