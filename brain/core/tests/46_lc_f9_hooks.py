"""F9 · erase can leave a group hook live at the broker, with no record of it (lifecycle-as-built § 3 F9).
The hooks to revoke are read as the person (connections.py:996-997); a fact is shown only to those who may see its node
(08:45, as replaced at 26:59), with no exception for the fact's writer. So a group-hook record the person wrote on a group they can
no longer see is never read, that hook is not revoked, and 13:56 then deletes the record.
This runs the real connections.erase_hooks against the database, the broker's revoke call recorded instead of sent.
I1 requires: every hook the person made is revoked by the erase, or a record of it is kept. Expected to FAIL today."""
import contextlib, os, sys
from lc import *
sys.path.insert(0, os.path.join(REPO, "core", "api"))
import connections

C = Checks(); numbers = {}
w, op = world("core_lc_f9")
P = person(w, 2, "P (an admin of an operator group, later removed)")
OG = group(w, op, "an operator group")
w.link(op, P, OG, CHANGE)                                               # P may make the group's hooks (connections.py, "make")
HID = "hk_" + "a" * 32
w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (OG, J({"kind": "group-hook", "hook_id": HID}), connections.HOOK_RECORD))   # record_hook, as P
w.unlink(op, P, OG, CHANGE)                                             # the operator takes P's admin role back
C.add("setup: P no longer sees the group; the record P wrote is there", w.run(P, "SELECT core_may_see(%s)", (OG,))[0][0] is False
      and w.one("SELECT count(*) FROM fact WHERE node = %s AND by = %s AND body->>'hook_id' = %s", (OG, P, HID)) == 1)


class FakeS:
    class Fail(Exception):
        def __init__(s, status, msg): s.status, s.msg = status, msg
    @staticmethod
    @contextlib.contextmanager
    def tx(me):
        with As(w.app, me) as c: yield c


revoked = []
connections.S = FakeS
connections.CFG = {"stand-in": True}
connections.call = lambda cfg, role, actor, session, m, path, body: (revoked.append((actor, path)), (200, {}))[1]
try: n = connections.erase_hooks(P); err = None
except Exception as e: n, err = None, repr(e)
C.add("F9: the erase's revoke pass revokes the hook the person made on that group",
      any(HID in p for _, p in revoked), num("1 revoke of %s" % HID, "%s revokes %s (answer %s, error %s)" % (len(revoked), revoked, n, err)))
st, rc = erase(w, P)
C.add("setup: the erase ran", st == "done", (st, rc))
rec = w.one("SELECT count(*) FROM fact WHERE body->>'hook_id' = %s", (HID,))
C.add("F9: after the erase the hook is revoked or still named in the brain (I1)", rec > 0 or any(HID in p for _, p in revoked),
      num("revoked, or >= 1 record", "%d revokes, %d records naming it" % (len(revoked), rec)))
numbers.update(revokes=len(revoked), records_after=rec)

finish("46_lc_f9_hooks", C, "F9: erase leaves a group hook live with no record of it", numbers,
       "one fresh database on the stand; connections.erase_hooks run against it with the broker call recorded")
