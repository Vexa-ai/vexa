"""core/tests/api/docs_examples.py · runs every example in docs/api.md against a stand and writes docs/api-examples.md from the answers.

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/docs_examples.py

No example in the notes is written by hand: each request below is sent, its status and answer are recorded, and the file is
regenerated. Run it from the stand's directory (the person-key registry, results/api-keys/persons, is the stand's stand-in).
Exit 1 if any call answers other than the status the notes promise.
"""
import base64, json, os, sys, time, uuid
from urllib.parse import quote
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
from core.tests.client import call, token, API
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as SER

KEYS = os.environ.get("BRAIN_PERSON_KEYS") or "results/api-keys/persons"; os.makedirs(KEYS, exist_ok=True)
OUT = os.path.join(os.environ.get("RESULTS", "/tmp"), "api-examples.md")   # the examples as they ran, beside the run's results
rows, bad = [], []  # type: ignore[var-annotated]


def ex(title, method, path, body, tok, want):
    st, ans = call(method, path, body, tok=tok)
    rows.append((title, method, path, body, st, ans, want))
    if st != want: bad.append((title, st, want, ans))
    return ans


def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def person(name, pid=None):
    """a new person with its key on file; with pid, only a bearer for that existing one (no key written)"""
    new = pid is None; pid = pid or str(uuid.uuid4()); tok = token(pid); k = Ed25519PrivateKey.generate()
    if new:
        with open(os.path.join(KEYS, pid + ".pub"), "wb") as f:
            f.write(k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo))
    return pid, tok, k


def press(k, signer, act, **kw):
    content = json.dumps(dict({"v": 1, "act": act, "nonce": str(uuid.uuid4()), "exp": int(time.time()) + 600}, **kw))
    return {"content": content, "signer": signer, "sig": b64u(k.sign(content.encode()))}


ana, ta, ka = person("Ana Example"); ben, tb, kb = person("Ben Example")
ex("health (no token)", "GET", "/v1/health", None, None, 200)
ex("whoami without a token", "GET", "/v1/whoami", None, None, 401)
ex("create your own person node first (its id is your token's subject)", "POST", "/v1/node", {"id": ana, "body": {"kind": "Person", "name": "Ana Example"}}, ta, 201)
ex("Ben does the same", "POST", "/v1/node", {"id": ben, "body": {"kind": "Person", "name": "Ben Example"}}, tb, 201)
ex("whoami", "GET", "/v1/whoami", None, ta, 200)
note = ex("put node: a new node (the core gives the id)", "POST", "/v1/node", {"body": {"kind": "Note", "title": "first"}}, ta, 201)["id"]
ex("get node", "GET", "/v1/node/" + note, None, ta, 200)
ex("put node with a key: the id is derived from you and the key", "POST", "/v1/node", {"key": "memo-1", "body": {"kind": "Note", "title": "keyed"}}, ta, 201)
ex("the same key again: nothing written, the same node answered", "POST", "/v1/node", {"key": "memo-1", "body": {"kind": "Note", "title": "again"}}, ta, 201)
al = call("POST", "/v1/node", {"body": {"kind": "Item", "title": "aliased"}}, tok=ta)[1]["id"]    # a neutral node, so the two goldens name no counted word
ex("alias: the key now names a node you may change", "POST", "/v1/batch", {"ops": [{"op": "alias", "key": "memo-2", "node": al}]}, ta, 200)
ex("put node at an aliased key: that node answered, existing", "POST", "/v1/node", {"key": "memo-2", "body": {"kind": "Item", "title": "again"}}, ta, 201)
ex("naming someone else's id is refused, existing or not", "POST", "/v1/node", {"id": ben, "body": {"kind": "Note"}}, ta, 403)
ed = ex("edit node: name the revision you read", "PUT", "/v1/node/" + note, {"rev": 1, "body": {"kind": "Note", "title": "first, edited"}}, ta, 200)
it = call("POST", "/v1/node", {"body": {"kind": "Item", "title": "first"}}, tok=ta)[1]["id"]      # a neutral node, so golden 11b names no counted word
call("PUT", "/v1/node/" + it, {"rev": 1, "body": {"kind": "Item", "title": "second"}}, tok=ta)
ex("get revision: the body as it was at revision 1", "GET", "/v1/node/%s/rev/1" % it, None, ta, 200)
ex("a stale edit is refused", "PUT", "/v1/node/" + note, {"rev": 1, "body": {"kind": "Note", "title": "stale"}}, ta, 409)
ex("Ben cannot see Ana's note: 404, as if it did not exist", "GET", "/v1/node/" + note, None, tb, 404)
ex("put link: share it (a see grant from Ben to the note)", "POST", "/v1/link", {"src": ben, "dst": note, "kind": "see"}, ta, 201)
ex("now Ben sees it", "GET", "/v1/node/" + note, None, tb, 200)
ex("get revision: a see grant is not enough (404, as missing)", "GET", "/v1/node/%s/rev/1" % ed["id"], None, tb, 404)
ex("add fact: append-only, with its source", "POST", "/v1/fact", {"node": note, "body": {"said": "hello"}, "source": "docs-example"}, ta, 201)
coll = ex("put node: a collection", "POST", "/v1/node", {"body": {"kind": "Collection", "name": "Docs"}}, ta, 201)["id"]
ex("batch: several writes in one transaction, a later op names an earlier one by «as»", "POST", "/v1/batch",
   {"ops": [{"op": "node", "as": "n", "body": {"kind": "Note", "title": "in a batch"}}, {"op": "link", "src": "n", "dst": coll, "kind": "in"}]}, ta, 200)
ex("count: how many nodes are in the collection (links of one kind, one direction)", "GET", "/v1/count?node=%s&kind=in&dir=in" % coll, None, ta, 200)
ex("search the caller's own words", "GET", "/v1/search?q=edited&lim=5", None, ta, 200)
for t in ("plain one", "plain two"): call("POST", "/v1/node", {"body": {"kind": "Item", "title": t}}, tok=ta)
ex("find: a kind and words, newest first", "GET", "/v1/find?kind=Item&q=plain&lim=2", None, ta, 200)
# owned_by: the operator's Type at type:Thing, seen by all, owns Ana's Things; Item has no Type (null); Collection is the core's own;
# a record with no kind carries no mark
from core.api.records.keys import OPERATOR
OPERATOR = os.environ.get("BRAIN_OPERATOR") or OPERATOR   # the database's operator, as brain-api reads it at start
op, to, _ = person("operator", OPERATOR)
tt = call("POST", "/v1/node", {"key": "type:Thing", "body": {"kind": "Type", "name": "Thing"}}, tok=to)[1]["id"]
call("POST", "/v1/link", {"src": "00000000-0000-0000-0000-000000000001", "dst": tt, "kind": "see"}, tok=to)
for b in ({"kind": "Item", "title": "marker"}, {"kind": "Thing", "title": "marker"}, {"kind": "Collection", "name": "marker"}, {"title": "marker"}):
    call("POST", "/v1/node", {"body": b}, tok=ta)
ex("search: owned_by on each result (a Type's id, null, core; no mark without a kind)", "GET", "/v1/search?q=marker&lim=4", None, ta, 200)
ex("find: a kind a Type owns", "GET", "/v1/find?kind=Thing&q=marker", None, ta, 200)
ex("find: a where that is not predicate.v1", "GET", "/v1/find?kind=Item&where=" + quote(json.dumps({"all": [{"path": "title", "op": "eq", "value": "x"}]})), None, ta, 400)
ex("find: an order the Type does not list", "GET", "/v1/find?kind=Item&order=record.title", None, ta, 400)
ex("find: lim over list_nodes", "GET", "/v1/find?kind=Item&lim=501", None, ta, 400)
ex("walk: what is in the collection, one level", "GET", "/v1/walk?node=%s&kind=in&dir=in&depth=1&lim=10" % coll, None, ta, 200)
ex("stream: changes since a cursor (first call opens a window)", "GET", "/v1/stream?wait=0&lim=5", None, ta, 200)
ex("end link: take the share back", "DELETE", "/v1/link", {"src": ben, "dst": note, "kind": "see"}, ta, 200)
ex("put bytes: base64 content becomes a node", "POST", "/v1/bytes", {"content": base64.b64encode(b"hello bytes").decode(), "content_type": "text/plain"}, ta, 201)
q = ex("a queue (a node) and an item in it", "POST", "/v1/batch", {"ops": [{"op": "node", "as": "q", "body": {"kind": "Queue"}},
       {"op": "node", "as": "i", "body": {"kind": "Work", "title": "one item"}}, {"op": "link", "src": "i", "dst": "q", "kind": "in"}]}, ta, 200)
qid = q["results"][0]["id"]
c = ex("claim: the first open item you may change, with a lease", "POST", "/v1/claim", {"queue": qid, "seconds": 60}, ta, 200)
ex("done: only with your own live lease", "POST", "/v1/done", {"item": c.get("item"), "lease": c.get("lease"), "result": {"ok": True}}, ta, 200)
ex("erase: a token alone is not enough", "POST", "/v1/erase", {"content": json.dumps({"v": 1, "act": "erase", "who": ben}), "signer": ben}, tb, 403)
ex("erase: Ben erases himself, signed with his person key", "POST", "/v1/erase", press(kb, ben, "erase", who=ben), tb, 200)
ex("put link of kind owned_by", "POST", "/v1/link", {"src": qid, "dst": coll, "kind": "owned_by"}, ta, 201)
ex("get node with link_kind=owned_by lists it", "GET", "/v1/node/%s?link_kind=owned_by&facts_limit=1" % qid, None, ta, 200)
ex("put link of kind keeps", "POST", "/v1/link", {"src": qid, "dst": coll, "kind": "keeps"}, ta, 201)
ex("put node from a page loaded for the person signed in now", "POST", "/v1/node", {"body": {"kind": "Item", "title": "from a page"}, "expect": ana}, ta, 201)
ex("the page was loaded for somebody else: refused, session_changed", "POST", "/v1/node", {"body": {"kind": "Item", "title": "from a page"}, "expect": ben}, ta, 409)
for _n in range(6):                       # more Items than find_sort_nodes (5,000); last, so no other golden moves
    call("POST", "/v1/batch", {"ops": [{"op": "node", "body": {"kind": "Item"}} for _ in range(834)]}, tok=ta)
ex("find: a kind in its order is read from the order index, however many", "GET", "/v1/find?kind=Item&order=at&lim=1", None, ta, 200)
ex("find: words in an order, more candidates than find_sort_nodes (sort_ceiling)", "GET", "/v1/find?q=item&order=at", None, ta, 400)

with open(OUT, "w") as f:
    f.write("# API examples (generated)\n\nWritten by `core/tests/api/docs_examples.py` from real answers of a stand at %s, %s. Do not edit by hand: "
            "rerun the script.\n\n" % (API, time.strftime("%Y-%m-%d %H:%MZ", time.gmtime())))
    for title, m, p, b, st, ans, _want in rows:
        f.write("### %s\n\n```\n%s %s\n%s```\n\n%s\n\n```json\n%s\n```\n\n" % (title, m, p, (json.dumps(b, indent=1) + "\n") if b is not None else "",
                "**%d**" % st, json.dumps(ans, indent=1)[:1200]))
print("examples %d/%d as promised" % (len(rows) - len(bad), len(rows)))
for b in bad: print("MISMATCH", b[0], "got", b[1], "want", b[2], str(b[3])[:160])
sys.exit(1 if bad else 0)
