"""POST /v1/test-account: while the caller's agent claim and mark are lifted for the make, nothing the caller sent reaches a write;
its request id and body are written only after the claim is put back. No database: the module's writers are stand-ins.
python3 core/tests/api/test_doors/test_new_lifted.py"""
import contextlib, os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))
from core.api.request import context
from core.api.test_doors import accounts_for_tests as a

bad = 0
def check(what, ok, got=None):
    global bad
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else "  got %r" % (got,)))
    bad += 0 if ok else 1

class Tokens: CFG = {"on": True}; test_token = staticmethod(lambda cfg, tp, me, n, seal: ("tok", "later"))
@contextlib.contextmanager
def tx(me): yield None
seen = []
a.owned_people.owner_cred = lambda: ("me", ("k", "d"))
a.owned_people.owner_seal = lambda kind, d: "seal"
a.config.CFG = {"count_only": True}
a.needs_above.auth_tokens = Tokens
a.requests.request = lambda rid, dry, args: ("rid-of-the-caller", None, {"sent": args})
a.requests.replayed = lambda c, rid, sent: None
a.transaction.tx = tx
def make(cfg, me, made, rid=None, sent=None):
    seen.append(("make", context.AGENT.v, rid, sent, made)); return 201, "tp", "n"
a.test_make = make
a.batch.write = lambda who, ops, rid=None, sent=None: seen.append(("write", context.AGENT.v, rid, sent, ops))
context.AGENT.v, context.AGENT.limited, context.AGENT.rid = "agent-claim", True, "rid-of-the-caller"
r = a.test_new({"note": "anything the caller sends"}, rid="rid-of-the-caller")
lifted = [x for x in seen if x[1] is None]
check("the make ran with the claim lifted", any(x[0] == "make" for x in lifted), seen)
check("under the lift no write takes the caller's id or body", all(x[2] is None and x[3] is None for x in lifted), lifted)
check("under the lift the make's record is fixed values", all(x[4] == {"kind": "test-account-token", "by": "me", "made": True} for x in lifted if x[0] == "make"), lifted)
check("the caller's id is written once the claim is back", any(x[0] == "write" and x[1] == "agent-claim" and x[2] == "rid-of-the-caller" for x in seen), seen)
check("the answer names the person", r.get("person") == "tp", r)
print("lifted: %d wrong" % bad); sys.exit(1 if bad else 0)
