"""limits_lockout_test.py · C2b: an invalid operator:limits record does not lock the API out of its own repair. While the record is not
valid, a read of the record itself still answers (without the record's bounds: no byte cap from it, no grants piece), the operator writes
a valid record back through the API, and reads come back; every other read that needs a limit refuses with 503 naming the record.
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. [BRAIN_OPERATOR=..] .venv/bin/python shared/deploy/proofs/test/limits_lockout_test.py"""
import json, os, sys, time, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from core.tests.client import call, token, Checks
from core.api.records import keys as seedkeys

C = Checks(); T = token(seedkeys.OPERATOR)
LIM = seedkeys.sid("operator:limits")
body = lambda n: json.loads(n["body"]) if isinstance(n["body"], str) else n["body"]
st, n = call("GET", "/v1/node/%s" % LIM, tok=T)
C.add("the seeded Limits record reads as the operator", st == 200 and body(n).get("kind") == "Limits", (st, n))
was = body(n); other = seedkeys.OPERATOR
st, r = call("PUT", "/v1/node/%s" % LIM, {"rev": n["rev"], "body": dict(was, values=dict(was["values"], probe="x"))}, tok=T)
C.add("the operator writes a Limits record that is not valid (values.probe is not a whole number)", st == 200, (st, r))
try:
    time.sleep(4)                                                  # the change listener drops the process's copy of the record
    st, n2 = call("GET", "/v1/node/%s" % LIM, tok=T)
    C.add("invalid record: a read of the record itself still answers 200, with the bad entry", st == 200 and body(n2)["values"].get("probe") == "x", (st, n2))
    C.add("invalid record: that read carries no grants piece (its bound is in the record)", st == 200 and "grants" not in n2, n2 if st == 200 else st)
    st, n3 = call("GET", "/v1/node/%s?max_bytes=200" % LIM, tok=T)
    C.add("invalid record: a max_bytes the caller names still cuts the answer", st == 200 and "left_out" in n3, (st, n3))
    st, o = call("GET", "/v1/node/%s" % LIM, tok=token(str(uuid.uuid4())))
    C.add("invalid record: anyone but the operator reading the record is refused as before (503)", st == 503, (st, o))
    st, o = call("GET", "/v1/node/%s" % other, tok=T)
    C.add("invalid record: any other node read refuses 503 and says the limits are unreadable", st == 503 and "limits" in json.dumps(o), (st, o))
    st, r = call("PUT", "/v1/node/%s" % LIM, {"rev": n2["rev"], "body": was}, tok=T)
    C.add("invalid record: the operator writes the valid record back through the API", st == 200, (st, r))
finally:
    st, cur = call("GET", "/v1/node/%s" % LIM, tok=T)
    if st == 200 and body(cur) != was: call("PUT", "/v1/node/%s" % LIM, {"rev": cur["rev"], "body": was}, tok=T)
    time.sleep(4)
st, o = call("GET", "/v1/node/%s" % other, tok=T)
C.add("valid again: the other read answers 200", st == 200, (st, o))
st, n4 = call("GET", "/v1/node/%s" % LIM, tok=T)
C.add("valid again: the record reads with its grants piece", st == 200 and "grants" in n4 and body(n4) == was, (st, n4))
C.done("limits_lockout_test")
