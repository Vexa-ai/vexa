"""create_in_test.py · security finding create-link-see (17 Dec 2026): a create that carries a field the node op does not read (here
"in": a collection to file the record in) is refused whole, nothing written; filing goes by a link op (kind in), whose refusal of a
collection the caller may not see, or may see but not file into, is 404 or 403 exactly as a plain link op answers, nothing written.
Needs a database over HTTP (as ends_test.py):
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. .venv/bin/python core/api/create_in_test.py"""
import os, sys, uuid
sys.path.insert(0, os.path.dirname(__file__))
from client import call, token, Checks

C = Checks()


def person(name):
    pid = str(uuid.uuid4()); t = token(pid)
    assert call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def node(t, body):
    st, r = call("POST", "/v1/node", {"body": body}, tok=t); assert st == 201, r; return r["id"]


def mine(t, title):
    """how many nodes the caller may find with this title (none should be written by a refused create)"""
    st, r = call("GET", "/v1/search?q=%s" % title, tok=t)
    return len(r.get("results") or r.get("nodes") or []) if st == 200 else -1


A, ta = person("Ada (create-in)"); B, tb = person("Bo (create-in)")
HID = node(tb, {"kind": "Collection", "name": "Bo's own collection"})          # Ada may not see it
SEEN = node(tb, {"kind": "Collection", "name": "Bo's shared collection"})      # Ada may see it, not change it
assert call("POST", "/v1/batch", {"ops": [{"op": "link", "src": A, "dst": SEEN, "kind": "see"}]}, tok=tb)[0] == 200
MINE = node(ta, {"kind": "Collection", "name": "Ada's own collection"})        # Ada may file into it

# the plain link op, for the answers create must match
n0 = node(ta, {"kind": "Note", "title": "probe"})
st_hid, _ = call("POST", "/v1/link", {"src": n0, "dst": HID, "kind": "in"}, tok=ta)
st_seen, _ = call("POST", "/v1/link", {"src": n0, "dst": SEEN, "kind": "in"}, tok=ta)
C.add("plain link into an unseen collection: 404", st_hid == 404, st_hid)
C.add("plain link into a seen collection the caller may not change: refused (403/404)", st_seen in (403, 404), st_seen)

for tgt, what in ((HID, "an unseen collection"), (SEEN, "a seen collection it may not file into"), (MINE, "its own collection")):
    tag = "createin%s" % uuid.uuid4().hex[:10]
    st, r = call("POST", "/v1/node", {"body": {"kind": "Note", "title": tag}, "in": tgt}, tok=ta)
    C.add("a create carrying in (%s): 400 unknown_field, the same whatever the target" % what,
          st == 400 and r.get("reason") == "unknown_field", (st, r))
    C.add("... and nothing written (%s)" % what, mine(ta, tag) == 0, mine(ta, tag))
    st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "n", "body": {"kind": "Note", "title": tag}, "in": tgt}]}, tok=ta)
    C.add("the same in a batch (%s): 400" % what, st == 400, (st, r))

for tgt, want, what in ((HID, (404,), "unseen"), (SEEN, (st_seen,), "seen, may not file")):
    tag = "createin%s" % uuid.uuid4().hex[:10]
    st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "n", "body": {"kind": "Note", "title": tag}},
                                                {"op": "link", "src": "n", "dst": tgt, "kind": "in"}]}, tok=ta)
    C.add("create + in link into a %s collection: the plain link op's answer %s" % (what, want), st in want, (st, r))
    C.add("... the whole batch rolled back: the record is not written (%s)" % what, mine(ta, tag) == 0, mine(ta, tag))

tag = "createin%s" % uuid.uuid4().hex[:10]
st, r = call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "n", "body": {"kind": "Note", "title": tag}},
                                            {"op": "link", "src": "n", "dst": MINE, "kind": "in"}]}, tok=ta)
C.add("create + in link into a collection the caller may file into: 200", st == 200, (st, r))
if st == 200:
    nid = r["results"][0]["id"]
    st, d = call("GET", "/v1/node/%s" % nid, tok=ta)
    C.add("... and it is filed there", st == 200 and any(x.get("dst") == MINE for x in d.get("filed_in") or []), d.get("filed_in"))
C.done("create_in_test")
