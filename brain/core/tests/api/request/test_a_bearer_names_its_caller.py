"""Who calls is what a valid signed bearer says, and nothing else: a good bearer acts as its person; none, a forged one, an expired
one, one for another key, or a header of 8 KB is 401 and nothing is written."""
import uuid
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib
from core.api.request import caller_tokens
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

C = lib.Promises()
with lib.Api("door_bearer") as api:
    ana = api.person("Ana")
    st, me = api.call("GET", "/v1/whoami", tok=ana.tok)
    C.add("a good bearer: whoami names its own person", st == 200 and ana.id in str(me), (st, me))
    stranger = Ed25519PrivateKey.generate()
    for what, tok in (("no bearer", None), ("a bearer that is not one", "x.y.z"),
                      ("a bearer signed by another key", caller_tokens.mint(stranger, None, ana.id, 600)),
                      ("an expired bearer", caller_tokens.mint(api.key, None, ana.id, -5)),
                      ("a bearer of 8 KB", "a" * 8192)):
        st, ans = api.call("POST", "/v1/node", {"body": {"kind": "Note", "title": what}}, tok=tok)
        C.add("%s: 401, nothing written" % what, st == 401, (st, ans))
    st, found = api.call("GET", "/v1/find?kind=Note", tok=ana.tok)
    C.add("and indeed nothing of theirs was written", st == 200 and "bearer" not in str(found), (st, found))
C.done("a bearer names its caller")
