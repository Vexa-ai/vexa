"""A write sent twice with one request id, one after the other or at the same moment, makes its records once; the repeat names the
same records and says it was replayed."""
import uuid
from concurrent.futures import ThreadPoolExecutor
import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import lib

C = lib.Promises()
with lib.Api("door_once") as api:
    ana = api.person("Ana")
    def batch(rid, title): return api.call("POST", "/v1/batch", {"ops": [{"op": "node", "body": {"kind": "Note", "title": title}}], "request_id": rid}, tok=ana.tok)
    rid = str(uuid.uuid4())
    a, b = batch(rid, "once-a"), batch(rid, "once-a")
    ids = lambda r: [x.get("id") for x in (r[1] or {}).get("results", [])]
    C.add("sent twice: the same record answered, the second marked replayed", a[0] == b[0] < 300 and ids(a) == ids(b) and ids(a)
          and all(x.get("replayed") for x in b[1]["results"]), (a, b))
    rid2 = str(uuid.uuid4())
    with ThreadPoolExecutor(2) as ex: got = list(ex.map(lambda _: batch(rid2, "once-b"), range(2)))
    C.add("sent at the same moment: neither fails with a database error", all(g[0] < 300 or g[0] == 409 for g in got), got)
    st, found = api.call("GET", "/v1/find?kind=Note", tok=ana.tok)
    text = str(found)
    C.add("one record of each was made", st == 200 and text.count("once-a") == 1 and text.count("once-b") == 1, (st, found))
C.done("one request writes once")
