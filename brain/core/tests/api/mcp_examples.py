"""core/tests/api/mcp_examples.py · runs every example in docs/mcp.md against a stand and writes docs/mcp-examples.md from the answers.

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/mcp_examples.py

Each JSON-RPC request below is sent to POST /mcp; its answer is recorded and the file regenerated. Exit 1 if an example answers
other than the notes say (a refusal is expected where marked).
"""
import json, os, sys, time, urllib.request, uuid
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
from core.tests.client import call, token, API

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "docs", "mcp-examples.md")
rows, bad, seq = [], [], [0]  # type: ignore[var-annotated]


def rpc(tok, method, params=None, session=None, got=None):
    seq[0] += 1
    msg = {"jsonrpc": "2.0", "id": seq[0], "method": method, "params": params or {}}
    req = urllib.request.Request(API + "/mcp", data=json.dumps(msg).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                          **({"Authorization": "Bearer " + tok} if tok else {}),
                                          **({"Mcp-Session-Id": session} if session else {})})
    try:
        with urllib.request.urlopen(req) as r:  # nosec B310: API is the http(s) base the operator sets
            if got is not None: got["session"] = r.headers.get("Mcp-Session-Id")
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"null")


def ex(title, tok, method, params, want_error=False, show=None, session=None, got=None):
    st, ans = rpc(tok, method, params, session, got)
    res = (ans or {}).get("result") if isinstance(ans, dict) else None
    is_err = st != 200 or (isinstance(res, dict) and res.get("isError")) or (isinstance(ans, dict) and "error" in ans)
    rows.append((title, method, params, st, show(ans) if show else ans))
    if bool(is_err) != want_error: bad.append((title, st, ans))
    return res


def content(res):   # a tool result's structured content, or its text parsed
    if not isinstance(res, dict): return res
    if "structuredContent" in res: return res["structuredContent"]
    try: return json.loads(res["content"][0]["text"])
    except Exception: return res


me = str(uuid.uuid4()); tok = token(me)
assert call("POST", "/v1/node", {"id": me, "body": {"kind": "Person", "name": "Mo Example"}}, tok=tok)[0] == 201
ex("no token: refused like REST (401)", None, "tools/list", {}, want_error=True)
ex("initialize: the answer carries instructions generated from what the caller may see", tok, "initialize",
   {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "docs-example", "version": "1"}},
   show=lambda a: {"result": {k: (v if k != "instructions" else v[:600] + "…") for k, v in a["result"].items()}})
ex("tools/list: the generic tools plus the declared tools of setups the caller may see", tok, "tools/list", {},
   show=lambda a: {"tools": [t["name"] for t in a["result"]["tools"]]})
ex("whoami", tok, "tools/call", {"name": "whoami", "arguments": {}})
# a person who writes a record gets its id and revision back: the write goes by batch, since put_node went with the calls nobody reached
made = (content(ex("batch: create a record; the answer gives its id and revision", tok, "tools/call",
                   {"name": "batch", "arguments": {"ops": [{"op": "node", "body": {"kind": "Note", "title": "via MCP"}}]}})) or {}).get("results") or [{}]
n = made[0].get("id")
if not n or made[0].get("rev") != 1: bad.append(("batch: create gives back the id and revision 1", 200, made))
ex("get_node", tok, "tools/call", {"name": "get_node", "arguments": {"id": n}})
ex("batch: edit at the revision read", tok, "tools/call", {"name": "batch", "arguments": {"ops": [{"op": "edit", "id": n, "rev": 1, "body": {"kind": "Note", "title": "edited"}}]}})
i = call("POST", "/v1/node", {"body": {"kind": "Item", "title": "first"}}, tok=tok)[1]["id"]       # a neutral node, so its golden names no counted word but its face
call("PUT", "/v1/node/" + i, {"rev": 1, "body": {"kind": "Item", "title": "second"}}, tok=tok)
ex("get_node with rev: the body as it was at revision 1", tok, "tools/call", {"name": "get_node", "arguments": {"id": i, "rev": 1}})
ex("batch: a fact on the record", tok, "tools/call", {"name": "batch", "arguments": {"ops": [{"op": "fact", "node": n, "body": {"said": "hi"}, "source": "docs-example"}]}})
# count went with the calls nobody reached; a caller reads their own record, its links among it, by get_node
ex("get_node: the caller's own record", tok, "tools/call", {"name": "get_node", "arguments": {"id": me}})
ex("find by a word (search is find with q)", tok, "tools/call", {"name": "find", "arguments": {"q": "edited"}})
s = content(ex("batch: a Setup, a declared Tool in it, and the setup landed on the caller (how a tool is made)", tok, "tools/call", {"name": "batch", "arguments": {"ops": [
    {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "Docs setup", "version": 1}},
    {"op": "node", "as": "t", "body": {"kind": "Tool", "name": "new_memo", "description": "Make a memo with a title.",
                                        "input_schema": {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"],
                                                         "additionalProperties": False},
                                        "calls": [{"op": "node", "body": {"kind": "Memo", "title": {"$in": "title"}}}]}},
    {"op": "link", "src": "t", "dst": "s", "kind": "in"},
    {"op": "link", "src": me, "dst": "s", "kind": 110}]}}))   # a tool is offered once its setup is landed on the caller's scope
ex("the declared tool now appears in tools/list", tok, "tools/list", {}, show=lambda a: {"declared": [t["name"] for t in a["result"]["tools"] if t["name"] == "new_memo"]})
ex("call the declared tool: it runs as one batch with the caller's own rights", tok, "tools/call", {"name": "new_memo", "arguments": {"title": "a memo"}})
ex("a declared tool refuses an undeclared input", tok, "tools/call", {"name": "new_memo", "arguments": {"title": "x", "extra": 1}}, want_error=True)
ex("batch: a link", tok, "tools/call", {"name": "batch", "arguments": {"ops": [{"op": "link", "src": me, "dst": n, "kind": "see"}]}})
ex("…and its end by unlink", tok, "tools/call", {"name": "batch", "arguments": {"ops": [{"op": "unlink", "src": me, "dst": n, "kind": "see"}]}})
ex("a refusal comes back as an error result with the core's status", tok, "tools/call", {"name": "get_node", "arguments": {"id": str(uuid.uuid4())}}, want_error=True)
# report_friction went with the friction calls (9638b0ab): no example

# taking a declared tool off the list (schema step 51): ending the Tool, or landing a newer version of its
# Setup without it. A live GET /mcp stream hears notifications/tools/list_changed for each (recorded as its own example).
import threading


def heard(act, secs=15, session=None):
    """open GET /mcp (SSE) as the caller, run act() once the stream is open, -> whether list_changed arrived within secs"""
    got, ready = [], threading.Event()
    def listen():
        req = urllib.request.Request(API + "/mcp", headers={"Authorization": "Bearer " + tok, "Accept": "text/event-stream",
                                                            **({"Mcp-Session-Id": session} if session else {})})
        try:
            with urllib.request.urlopen(req, timeout=secs + 5) as r:  # nosec B310: API is the http(s) base the operator sets
                ready.set(); t0 = time.time()
                while time.time() - t0 < secs:
                    line = r.readline().decode()
                    if not line: break
                    if "tools/list_changed" in line: got.append(line.strip()); break
        except Exception as x: got.append("ERR %s" % x); ready.set()
    th = threading.Thread(target=listen); th.start(); ready.wait(10); time.sleep(1.0); act(); th.join(secs + 10)
    return bool(got) and not got[0].startswith("ERR"), got


def sse_example(title, ok, got):
    rows.append((title, "GET /mcp (text/event-stream)", {}, 200, {"list_changed": ok}))
    if not ok: bad.append((title, 200, got))


listed = lambda a: {"listed": [t["name"] for t in a["result"]["tools"] if t["name"] in ("dyn_probe", "dyn_keep", "dyn_keep2")]}
r1 = content(ex("removal 1: a Setup v1 with two declared tools, landed on the caller", tok, "tools/call", {"name": "batch", "arguments": {"ops": [
    {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "Removal probe", "version": 1}},
    {"op": "node", "as": "t", "body": {"kind": "Tool", "name": "dyn_probe", "description": "A probe tool.", "input_schema": {"type": "object", "properties": {}},
                                        "calls": [{"op": "node", "body": {"kind": "Memo", "title": "probe"}}]}},
    {"op": "node", "as": "k", "body": {"kind": "Tool", "name": "dyn_keep", "description": "A tool that stays.", "input_schema": {"type": "object", "properties": {}},
                                        "calls": [{"op": "node", "body": {"kind": "Memo", "title": "keep"}}]}},
    {"op": "link", "src": "t", "dst": "s", "kind": "in"}, {"op": "link", "src": "k", "dst": "s", "kind": "in"},
    {"op": "link", "src": me, "dst": "s", "kind": 110}]}}))
res1 = (r1 or {}).get("results") or [{}, {}]; ids = {"t": res1[1].get("id")}   # the batch answers per op, in order: s, t, k, ...
ex("removal 2: both tools are listed", tok, "tools/list", {}, show=listed)
ok, got = heard(lambda: ex("removal 3: end the Tool dyn_probe", tok, "tools/call", {"name": "batch", "arguments": {"ops": [{"op": "end", "id": ids.get("t"), "reason": "person"}]}}))
sse_example("removal 4: a live GET /mcp stream hears notifications/tools/list_changed for the end", ok, got)
ex("removal 5: an ended Tool is not listed; the other tool of its Setup is", tok, "tools/list", {}, show=listed)
ex("removal 6: bring dyn_probe back (undo the end)", tok, "tools/call", {"name": "batch", "arguments": {"ops": [{"op": "unend", "id": ids.get("t"), "reason": "person"}]}})
ok, got = heard(lambda: ex("removal 7: Setup v2 under the same name, with only dyn_keep2, landed on the caller", tok, "tools/call", {"name": "batch", "arguments": {"ops": [
    {"op": "node", "as": "s2", "body": {"kind": "Setup", "name": "Removal probe", "version": 2}},
    {"op": "node", "as": "t2", "body": {"kind": "Tool", "name": "dyn_keep2", "description": "The tool of v2.", "input_schema": {"type": "object", "properties": {}},
                                         "calls": [{"op": "node", "body": {"kind": "Memo", "title": "keep2"}}]}},
    {"op": "link", "src": "t2", "dst": "s2", "kind": "in"}, {"op": "link", "src": me, "dst": "s2", "kind": 110}]}}))
sse_example("removal 8: a live GET /mcp stream hears notifications/tools/list_changed for the newer landing", ok, got)
ex("removal 9: only v2's tool is listed: v1's tools are gone though v1's landing link stays", tok, "tools/list", {}, show=listed)
ex("removal 10: a tool off the list is not callable either", tok, "tools/call", {"name": "dyn_probe", "arguments": {}}, want_error=True)

# offered by what is open (G20): a session's open record decides which `on` tools are listed; like_open names another record of
# the open record's kind, checked when the tool runs (schema step 51 code)
OPEN_TOOLS = ("open_record", "item_mark", "entry_mark", "like_item")
fits = lambda a: {"listed": [t["name"] for t in a["result"]["tools"] if t["name"] in OPEN_TOOLS]}
tool = lambda name, desc, props, calls, **more: dict({"kind": "Tool", "name": name, "description": desc,
                                                      "input_schema": {"type": "object", "properties": props, "required": sorted(props)},
                                                      "calls": calls}, **more)
r2 = content(ex("open 1: a Setup with tools for an open record, landed on the caller, and three records", tok, "tools/call", {"name": "batch", "arguments": {"ops": [
    {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "Open records", "version": 1}},
    {"op": "node", "as": "t1", "body": tool("open_record", "Open a record.", {"id": {"type": "string"}}, [{"op": "get", "id": {"$in": "id"}}], opens=True)},
    {"op": "node", "as": "t2", "body": tool("item_mark", "Mark the open item.", {"text": {"type": "string"}},
                                            [{"op": "fact", "node": {"$open": "id"}, "body": {"kind": "mark", "text": {"$in": "text"}}, "source": "open-example"}], on="Item")},
    {"op": "node", "as": "t3", "body": tool("entry_mark", "Mark the open entry.", {"text": {"type": "string"}},
                                            [{"op": "fact", "node": {"$open": "id"}, "body": {"kind": "mark", "text": {"$in": "text"}}, "source": "open-example"}], on="Entry")},
    {"op": "node", "as": "t4", "body": tool("like_item", "Mark another item as like the open one.", {"other": {"type": "string"}},
                                            [{"op": "fact", "node": {"$in": "other"}, "body": {"kind": "like", "of": {"$open": "id"}}, "source": "open-example"}],
                                            on="Item", like_open=["other"])},
    {"op": "link", "src": "t1", "dst": "s", "kind": "in"}, {"op": "link", "src": "t2", "dst": "s", "kind": "in"},
    {"op": "link", "src": "t3", "dst": "s", "kind": "in"}, {"op": "link", "src": "t4", "dst": "s", "kind": "in"},
    {"op": "link", "src": me, "dst": "s", "kind": 110},
    {"op": "node", "body": {"kind": "Item", "title": "first"}}, {"op": "node", "body": {"kind": "Item", "title": "second"}},
    {"op": "node", "body": {"kind": "Entry", "title": "third"}}]}}))
res2 = (r2 or {}).get("results") or []
item1, item2, entry = (res2[i].get("id") if len(res2) > i else None for i in (10, 11, 12))
got = {}
ex("open 2: initialize: the answer carries the session id (Mcp-Session-Id)", tok, "initialize",
   {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "open-example", "version": "1"}},
   show=lambda a: {"session": bool(got.get("session"))}, got=got)
sid = got.get("session")
ex("open 3: nothing open: only the tool with no on is listed", tok, "tools/list", {}, show=fits, session=sid)
ok, heard_ = heard(lambda: ex("open 4: open_record opens the first item", tok, "tools/call", {"name": "open_record", "arguments": {"id": item1}},
                              show=lambda a: {"now_open": content(a.get("result")).get("now_open") == item1}, session=sid), session=sid)
sse_example("open 5: the session's GET /mcp stream hears notifications/tools/list_changed when another record is open", ok, heard_)
ex("open 6: an item open: the Item tools are listed, the Entry tool is not", tok, "tools/list", {}, show=fits, session=sid)
ex("open 7: like_item naming another item: accepted", tok, "tools/call", {"name": "like_item", "arguments": {"other": item2}},
   session=sid, show=lambda a: {"isError": a["result"].get("isError"), "steps": len(content(a["result"]).get("results", []))})
ex("open 8: like_item naming the open item itself: refused 400", tok, "tools/call", {"name": "like_item", "arguments": {"other": item1}},
   want_error=True, session=sid)
ex("open 9: like_item naming an entry, not an item: refused 400", tok, "tools/call", {"name": "like_item", "arguments": {"other": entry}},
   want_error=True, session=sid)
ok, heard_ = heard(lambda: ex("open 10: open_record opens the entry", tok, "tools/call", {"name": "open_record", "arguments": {"id": entry}},
                              show=lambda a: {"now_open": content(a.get("result")).get("now_open") == entry}, session=sid), session=sid)
sse_example("open 11: the stream hears notifications/tools/list_changed again", ok, heard_)
ex("open 12: an entry open: the Entry tool is listed, the Item tools are not", tok, "tools/list", {}, show=fits, session=sid)
ex("open 13: an Item tool called with an entry open: refused 409, failed on", tok, "tools/call", {"name": "item_mark", "arguments": {"text": "x"}},
   want_error=True, session=sid)

# the page is written where its folder is; a tree without docs/ (the core alone) checks the examples and writes nothing
with open(OUT if os.path.isdir(os.path.dirname(OUT)) else os.devnull, "w") as f:
    f.write("# MCP examples (generated)\n\nWritten by `core/tests/api/mcp_examples.py` from real answers of a stand at %s/mcp, %s. Do not edit "
            "by hand: rerun the script.\n\n" % (API, time.strftime("%Y-%m-%d %H:%MZ", time.gmtime())))
    for title, m, p, st, ans in rows:
        f.write("### %s\n\n```json\n%s\n```\n\n**HTTP %d**\n\n```json\n%s\n```\n\n" % (title, json.dumps({"method": m, "params": p}, indent=1)[:1500],
                st, json.dumps(ans, indent=1)[:1500]))
print("mcp examples %d/%d as stated" % (len(rows) - len(bad), len(rows)))
for b in bad: print("MISMATCH", b[0], b[1], str(b[2])[:200])
sys.exit(1 if bad else 0)
