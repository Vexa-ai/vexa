"""The merge edit ({op: edit, id, rev, set: {field: value}, unset: [field]}; MCP edit_fields) and link kinds by name in
batch link/unlink (panel:link-kinds, as brain_link takes them). Over HTTP and /mcp, as callers. No schema change.
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. .venv/bin/python core/tests/api/records/test_merge.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.records import operations
from core.api.request import errors
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, threading, uuid

C = client.Checks()
ALL = "00000000-0000-0000-0000-000000000001"
_n = [0]


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def read(nid, t):
    st, d = client.call("GET", "/v1/node/%s?facts_limit=5" % nid, tok=t); assert st == 200, (st, d); return d


def edit(t, nid, rev, **kw): return client.call("POST", "/v1/batch", {"ops": [dict(kw, op="edit", id=nid, rev=rev)]}, tok=t)


def tool(name, args, t):
    _n[0] += 1
    st, b = client.call("POST", "/mcp", {"jsonrpc": "2.0", "id": _n[0], "method": "tools/call", "params": {"name": name, "arguments": args}}, tok=t)
    r = b["result"]; return r["isError"], r["structuredContent"]


A, ta = person("Ada (merge)"); B, tb = person("Bo (merge, stranger)"); V, tv = person("Vi (merge, viewer)")

# ---- 1. a Card with 20 fields, stored in a non-compact, non-ASCII style: one field changes, every other byte stays ----------------
card = {"kind": "Card"}
for i in range(19): card["f%02d" % i] = {"n": i, "t": "Zürich · %d" % i, "l": [i, None, True, 1.5]} if i % 3 == 0 else "välue %d" % i
card["next"] = "old next"
raw = json.dumps(card, ensure_ascii=False, indent=1) + "\n"
st, r = client.call("POST", "/v1/node", {"body": raw}, tok=ta); cid = r["id"]
C.add("a Card with 20 fields (kind + 20) stored as given", st == 201 and read(cid, ta)["body"] == raw and len(card) == 21, (st, r))
st, r = edit(ta, cid, 1, set={"next": "new next"})
after = read(cid, ta)
want = json.dumps(dict(card, next="new next"), ensure_ascii=False, indent=1) + "\n"
C.add("merge set one field: 200, rev 2", st == 200 and r["results"][0] == {"id": cid, "rev": 2}, (st, r))
C.add("only that field changed: the stored text is the old text with that one value replaced, same style", after["body"] == want,
      after["body"][:200])
C.add("textually: the old and new bodies differ on exactly one line", sum(1 for x, y in zip(raw.split("\n"), after["body"].split("\n"), strict=False) if x != y) == 1
      and len(raw.split("\n")) == len(after["body"].split("\n")))
ed = [f for f in after["facts"] if f["body"].get("op") == "node.edit"]
C.add("the node.edit record keeps the whole previous body (same shape as a whole-body edit)",
      ed and ed[0]["body"].get("rev") == 2 and ed[0]["body"].get("prev") == raw and ed[0]["source"] == "core", ed[:1])

# ---- 2. stale revision, kind, malformed ----------------------------------------------------------------------------------------
st, r = edit(ta, cid, 1, set={"next": "stale"})
C.add("a stale rev is refused 409 and nothing changes", st == 409 and "stale" in json.dumps(r) and read(cid, ta)["body"] == want, (st, r))
for kw, why in (({"set": {"kind": "Deal"}}, "set kind"), ({"unset": ["kind"]}, "unset kind"), ({"set": {"kind": "Card"}}, "set kind to itself")):
    st, r = edit(ta, cid, 2, **kw)
    C.add("%s is refused 400; kind stays" % why, st == 400 and "kind" in json.dumps(r) and read(cid, ta)["rev"] == 2, (st, r))
for kw, why in (({"set": {"next": "x"}, "body": {"kind": "Card"}}, "body together with set"), ({"set": ["next"]}, "set as a list"),
                ({"unset": "next"}, "unset as text"), ({"unset": [1]}, "unset of a number"), ({"set": {}}, "an empty set"),
                ({"set": {"next": "a"}, "unset": ["next"]}, "one field in set and unset"), ({"unset": ["nope"]}, "unset of an absent field"),
                ({"set": {"next": "new next"}}, "a merge that changes nothing"), ({"set": {"": 1}}, "an empty field name"),
                ({"set": {"a\u0000b": 1}}, "a NUL in a field name")):
    st, r = edit(ta, cid, 2, **kw)
    C.add("refused 400: %s" % why, st == 400 and read(cid, ta)["rev"] == 2, (st, r))
st, r = edit(ta, cid, 2, unset=["f01"], set={"added": [1, 2]})
b3 = read(cid, ta)["body"]; d3 = json.loads(b3)
C.add("unset removes a field, set adds one (last); the rest keep their bytes and order",
      st == 200 and "f01" not in d3 and list(d3)[-1] == "added"
      and b3 == json.dumps({**{k: v for k, v in card.items() if k != "f01"}, "next": "new next", "added": [1, 2]}, ensure_ascii=False, indent=1) + "\n", (st, r))

# ---- 3. rights: a stranger, a viewer ------------------------------------------------------------------------------------------
client.call("POST", "/v1/link", {"src": V, "dst": cid, "kind": "see"}, tok=ta)
st, r = edit(tb, cid, 3, set={"next": "bo"})
C.add("a stranger's merge: 404 (as missing), nothing of the body travels", st == 404 and "Zürich" not in json.dumps(r) and "next" not in json.dumps(r), (st, r))
st, r = edit(tv, cid, 3, set={"next": "vi"})
C.add("a viewer (see, no change): 403, unchanged", st == 403 and read(cid, ta)["rev"] == 3, (st, r))
st, r = client.call("PUT", "/v1/node/" + cid, {"rev": 3, "set": {"next": "put door"}}, tok=ta)
C.add("PUT /v1/node/{id} takes the merge too", st == 200 and json.loads(read(cid, ta)["body"])["next"] == "put door", (st, r))

# ---- 4. type rules still judge the merged body --------------------------------------------------------------------------------
kn = "MergeKind" + uuid.uuid4().hex[:6]
st, r = client.call("POST", "/v1/batch", {"ops": [
    {"op": "node", "as": "g", "body": {"kind": "Group", "name": "merge group"}},
    {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "merge " + kn, "version": 1, "shape": "Setup/1"}},
    {"op": "node", "as": "k", "body": {"kind": "Kind", "name": kn, "fields": ["title", "stage"], "shape": "Kind/1"}},
    {"op": "link", "src": "k", "dst": "s", "kind": "in"}, {"op": "link", "src": "g", "dst": "s", "kind": 110},
    {"op": "node", "as": "x", "body": {"kind": kn, "title": "t"}}, {"op": "link", "src": "x", "dst": "g", "kind": "in"}]}, tok=ta)
C.add("setup: a kind declared with fields title, stage, landed on a group, a node of it in the group", st == 200, (st, r))
xid = r["results"][5]["id"] if st == 200 else None
st, r = edit(ta, xid, 1, set={"stage": "Doing"})
C.add("a declared field by merge: 200", st == 200, (st, r))
st, r = edit(ta, xid, 2, set={"price": 5})
C.add("an undeclared field by merge: refused 409 by the type's rule, unchanged", st == 409 and "price" in json.dumps(r)
      and json.loads(read(xid, ta)["body"]) == {"kind": kn, "title": "t", "stage": "Doing"}, (st, r))

# ---- 5. bodies a merge cannot keep byte-identical: refused, never re-formatted ---------------------------------------------------
st, r = client.call("POST", "/v1/node", {"body": '{"kind": "Note",   "a": 1}'}, tok=ta); odd = r["id"]
st, r = edit(ta, odd, 1, set={"a": 2})
C.add("a body in no known style: 409, stored bytes unchanged", st == 409 and read(odd, ta)["body"] == '{"kind": "Note",   "a": 1}', (st, r))
st, r = edit(ta, odd, 1, body={"kind": "Note", "a": 2})
C.add("the whole-body edit still works on it", st == 200, (st, r))
st, r = client.call("POST", "/v1/node", {"body": '{"kind": "Note", "a": 1, "a": 2}'}, tok=ta); dup = r["id"]
st, r = edit(ta, dup, 1, set={"b": 1})
C.add("a body with a repeated key (no style gives its bytes back): 409, unchanged", st == 409 and read(dup, ta)["rev"] == 1, (st, r))

# ---- 6. in one batch with a new node; two merges racing at the same revision ---------------------------------------------------
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$n", "body": {"kind": "Note", "a": 1}}, {"op": "edit", "id": "$n", "rev": 1, "set": {"b": 2}}]}, tok=ta)
C.add("a merge of a node made in the same batch", st == 200 and r["results"][1]["rev"] == 2 and json.loads(read(r["results"][0]["id"], ta)["body"]) == {"kind": "Note", "a": 1, "b": 2}, (st, r))
st, r = client.call("POST", "/v1/node", {"body": {"kind": "Note", "n": 0}}, tok=ta); race = r["id"]
res = []
def go(i): res.append(edit(ta, race, 1, set={"n": i})[0])
th = [threading.Thread(target=go, args=(i,)) for i in range(1, 9)]
[t.start() for t in th]; [t.join() for t in th]
C.add("8 merges at the same revision at once: exactly one lands, the rest 409", sorted(res) == [200] + [409] * 7 and read(race, ta)["rev"] == 2, res)

# ---- 7. link kinds by name in batch link/unlink -----------------------------------------------------------------------------------
OP = keys.OPERATOR; top = client.token(OP)
lk = keys.sid("panel:link-kinds")
st, d = client.call("GET", "/v1/node/" + lk, tok=top)
if st == 404:
    st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "key": "panel:link-kinds", "body": {"kind": "Data", "names": {
        "109": "about", "120": "waits_on", "3": "sneaky_change", "2": "sneaky_see"}}}, {"op": "link", "src": ALL, "dst": lk, "kind": "see"}]}, tok=top)
    C.add("stand: panel:link-kinds made by the operator (none was seeded)", st == 200, (st, r))
else:
    b = json.loads(d["body"]); b["names"] = dict(b.get("names") or {}, **{"3": "sneaky_change", "2": "sneaky_see"})
    names = b["names"]
    C.add("stand: panel:link-kinds names about and waits_on", "about" in names.values() and "waits_on" in names.values(), names)
    st, r = edit(top, lk, d["rev"], set={"names": names})
    C.add("stand: two grant-number names added for the guard check (or already there)", st == 200 or "nothing to change" in json.dumps(r), (st, r))
num = {v: int(k) for k, v in json.loads(read(lk, top)["body"])["names"].items()}
st, r = client.call("POST", "/v1/node", {"body": {"kind": "Note", "t": "a"}}, tok=ta); n1 = r["id"]
st, r = client.call("POST", "/v1/node", {"body": {"kind": "Note", "t": "b"}}, tok=ta); n2 = r["id"]
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": n1, "dst": n2, "kind": "waits_on"}, {"op": "link", "src": n1, "dst": n2, "kind": "about"}]}, tok=ta)
ls = {(l["id"], l["kind"]) for l in read(n1, ta)["links"] if l["dir"] == "out"}
C.add("batch link by name (waits_on, about): the numbered links exist", st == 200 and {(n2, num["waits_on"]), (n2, num["about"])} <= ls, (st, r, ls))
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "unlink", "src": n1, "dst": n2, "kind": "waits_on"}]}, tok=ta)
ls = {(l["id"], l["kind"]) for l in read(n1, ta)["links"] if l["dir"] == "out"}
C.add("batch unlink by name ends it", st == 200 and (n2, num["waits_on"]) not in ls and (n2, num["about"]) in ls, (st, r))
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": n1, "dst": n2, "kind": num["waits_on"]}, {"op": "link", "src": n2, "dst": n1, "kind": str(num["about"])}]}, tok=ta)
C.add("numbers (and digit strings) still work", st == 200, (st, r))
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": n1, "dst": n2, "kind": "no_such_kind_x"}]}, tok=ta)
C.add("an unknown name: 400 that lists the names", st == 400 and "waits_on" in json.dumps(r), (st, r))
for nm in ("sneaky_change", "sneaky_see"):
    st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": B, "dst": n1, "kind": nm}]}, tok=ta)
    C.add("a name standing for a grant number (%s) is not a kind: 400, no grant" % nm, st == 400
          and client.call("GET", "/v1/node/" + n1, tok=tb)[0] == 404, (st, r))
st, r = client.call("POST", "/v1/link", {"src": n1, "dst": cid, "kind": "waits_on"}, tok=ta)
C.add("POST /v1/link takes a name too", st == 201 and r["kind"] == num["waits_on"], (st, r))
err, r = tool("brain_link", {"from_": n2, "to": n1, "kind": "waits_on"}, ta)
C.add("brain_link still resolves the same name", not err, r)
err, r = tool("brain_link", {"from_": B, "to": n1, "kind": "sneaky_change"}, ta)
C.add("brain_link refuses a name standing for a grant number", err and client.call("GET", "/v1/node/" + n1, tok=tb)[0] == 404, r)

# ---- 8. through the MCP: edit_fields on a 20-field Card, and batch with set and a named kind ------------------------------------
st, r = client.call("POST", "/v1/node", {"body": card}, tok=ta); mid = r["id"]; before = read(mid, ta)["body"]
err, r = tool("edit_fields", {"id": mid, "rev": 1, "set": {"f05": "changed by mcp"}}, ta)
aft = read(mid, ta)["body"]
C.add("MCP edit_fields: one field of a 20-field Card changes, and only it (bytes)", not err and r.get("rev") == 2
      and aft == json.dumps(dict(card, f05="changed by mcp"), separators=(",", ":")), (r, aft[:120]))
err, r = tool("edit_fields", {"id": mid, "rev": 1, "set": {"f05": "stale"}}, ta)
C.add("MCP edit_fields: a stale rev is an error (409), unchanged", err and read(mid, ta)["body"] == aft, r)
err, r = tool("edit_fields", {"id": mid, "rev": 2}, ta)
C.add("MCP edit_fields with nothing named: an error", err, r)
err, r = tool("batch", {"ops": [{"op": "edit", "id": mid, "rev": 2, "unset": ["f06"]}, {"op": "link", "src": mid, "dst": n1, "kind": "about"}]}, ta)
C.add("MCP batch: a merge edit and a link by name in one call", not err and "f06" not in json.loads(read(mid, ta)["body"]), r)
err, r = tool("edit_fields", {"id": mid, "rev": 3, "set": {"next": "x"}}, tb)
C.add("MCP edit_fields by a stranger: an error, unchanged", err and read(mid, ta)["rev"] == 3, r)

# ---- 9. the exact-equality entry {path, is}: it writes nothing, and is refused (409 value_mismatch) unless the value at path equals
# is exactly, any JSON type. A tool's expect is compiled to it, then a set (brain/installer/pkg/tools.py checked_set): a substring of the
# value no longer passes, so the set does not write over a whole field the caller did not read (4 lines of 9, "v1" in "v12").
def refused(f, *a):
    try: f(*a)
    except errors.Fail as e: return e.status
    return None


def applied(b, e): operations.entry_ok(e); operations.apply_entry(b, e); return b


C.add("is: a patch entry shape", refused(operations.entry_ok, {"path": ["a"], "is": "x"}) is None)
C.add("is: with another field is 400", refused(operations.entry_ok, {"path": ["a"], "is": "x", "new": "y"}) == 400)
C.add("is: NaN is 400", refused(operations.entry_ok, {"path": ["a"], "is": float("nan")}) == 400)
C.add("is: an equal value passes and writes nothing", applied({"a": "x"}, {"path": ["a"], "is": "x"}) == {"a": "x"})
C.add("is: a substring of the text is 409", refused(operations.apply_entry, {"a": "one two"}, {"path": ["a"], "is": "two"}) == 409)
C.add("is: v1 is not v12", refused(operations.apply_entry, {"v": "v12"}, {"path": ["v"], "is": "v1"}) == 409)
C.add("is: 1, 1.0, true, null and \"1\" are apart", all(refused(operations.apply_entry, {"n": x}, {"path": ["n"], "is": y}) == 409
                                                        for x, y in ((1, 1.0), (1, True), (True, 1), (0, None), ("1", 1))))
C.add("is: objects are equal whatever their key order",
      applied({"o": {"a": 1, "b": [1, "x"]}}, {"path": ["o"], "is": {"b": [1, "x"], "a": 1}}) == {"o": {"a": 1, "b": [1, "x"]}})
C.add("is: a missing field is 409", refused(operations.apply_entry, {"a": 1}, {"path": ["b"], "is": None}) == 409)
C.add("is: a missing parent is 409", refused(operations.apply_entry, {"a": 1}, {"path": ["b", "c"], "is": None}) == 409)
C.add("is: under text or past a list is 409", refused(operations.apply_entry, {"a": "x", "l": [1]}, {"path": ["a", "c"], "is": 1}) == 409
      and refused(operations.apply_entry, {"l": [1]}, {"path": ["l", 5], "is": 1}) == 409)

nine = ""
for i, c in enumerate("abcdefghi", 1): nine += ("\n" if nine else "") + "| %s | %d |" % (c, i)
four = nine[nine.index("| c"):nine.index("| g") - 1]                 # once in the text: {old, new} let it through, and the set wrote over all 9
src = {"kind": "Item", "t": nine, "v": "v12", "s": "in review", "n": 1}
st, r = client.call("POST", "/v1/node", {"body": json.dumps(src)}, tok=ta); iid = r["id"]
def got(): return json.loads(read(iid, ta)["body"])
def why(st, r): return st, (r.get("reason") if isinstance(r, dict) else None)
st, r = edit(ta, iid, 1, patch=[{"path": ["t"], "is": four}, {"path": ["t"], "set": "four"}])
C.add("is over HTTP: 4 lines of 9 are 409 value_mismatch, the text stays whole", why(st, r) == (409, "value_mismatch") and got()["t"] == nine, (st, r))
st, r = edit(ta, iid, 1, patch=[{"path": ["v"], "is": "v1"}, {"path": ["v"], "set": "v2"}])
C.add("is over HTTP: v1 against v12 is 409", why(st, r) == (409, "value_mismatch") and got()["v"] == "v12", (st, r))
st, r = edit(ta, iid, 1, patch=[{"path": ["s"], "is": "review"}, {"path": ["s"], "set": "done"}])
C.add("is over HTTP: a name inside another is 409", why(st, r) == (409, "value_mismatch") and got()["s"] == "in review", (st, r))
st, r = edit(ta, iid, 1, patch=[{"path": ["n"], "is": True}, {"path": ["n"], "set": 2}])
C.add("is over HTTP: true is not 1", why(st, r) == (409, "value_mismatch"), (st, r))
st, r = edit(ta, iid, 1, patch=[{"path": ["t"], "is": nine}, {"path": ["t"], "set": "new"}, {"path": ["v"], "is": "v12"},
                                {"path": ["v"], "set": "v13"}, {"path": ["s"], "is": "in review"}, {"path": ["s"], "set": "done"},
                                {"path": ["n"], "is": 1}])
C.add("is over HTTP: the exact values pass and the sets write", st == 200 and got() == dict(src, t="new", v="v13", s="done"), (st, r, got()))
st, r = edit(ta, iid, 2, patch=[{"path": ["n"], "is": 1}])
C.add("is over HTTP: is alone writes nothing: 400", st == 400, (st, r))
st, r = edit(ta, iid, 2, patch=[{"path": ["nope"], "is": 1}, {"path": ["n"], "set": 3}])
C.add("is over HTTP: on a missing path, 409 path_missing", why(st, r) == (409, "path_missing"), (st, r))
for p in (["nope", "x"], ["t", "x"], ["nope", 0, "x"]):   # a missing parent, a parent that is text, a missing parent of an index
    st, r = edit(ta, iid, 2, patch=[{"path": p, "is": 1}, {"path": ["n"], "set": 3}])
    C.add("is over HTTP: under %s, 409 path_missing, not 500" % json.dumps(p), why(st, r) == (409, "path_missing") and got()["n"] == 1, (st, r))
C.done("merge")
