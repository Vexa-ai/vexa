"""G2, the MCP face's loop mechanisms and its three security points (docs/no-deploy.md G2, docs/mcp.md § 2, § 5).
  BRAIN_API=... BRAIN_SIGNER_KEY=... BRAIN_SEED=results/seed.json MCP_TEST_PSQL="docker exec -i <c> psql -U spike -d brain -qAt" \
    .venv/bin/python core/tests/api/mcp/test_mcp_loop.py
Needs a stand seeded with seeds/ (tool-keepers:group, tools:shared, tools:changes). MCP_TEST_PSQL is the stand's owner psql: used ONLY
to plant a grant tool behind brain-api's back, so the run-time refusal is tested on its own (hostile test 2b)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import datetime, json, os, subprocess, sys, threading, time, urllib.request, uuid

C = client.Checks()
S = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))
K = {k: keys.sid(k) for k in ("tool-keepers:group", "tools:shared", "tools:changes", "operator:group", "operator:setup/starter")}
top = client.token(S["operator"])
P = {n: str(uuid.uuid4()) for n in ("Ana", "Loop", "Loop2")}
T = {n: client.token(i) for n, i in P.items()}
import datetime as _dt
def consent(who, grp):   # step 15 (D4): joining a person is theirs; the person consents, then the group's holder adds them
    u = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(minutes=10)).isoformat()
    client.call("POST", "/v1/fact", {"node": P[who], "source": "consent", "body": {"consent": "member", "group": grp, "until": u}}, tok=T[who])
for n in P: client.call("POST", "/v1/node", {"id": P[n], "body": {"kind": "Person", "name": n + " (g2 test)"}}, tok=T[n])
_n = [0]
RUN = uuid.uuid4().hex[:6]
FUT = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
PAST = "2020-01-01T00:00:00Z"


def rpc(method, params=None, tok=None, q=""):
    _n[0] += 1
    return client.call("POST", "/mcp" + q, {"jsonrpc": "2.0", "id": _n[0], "method": method, "params": params or {}}, tok=tok)


def tool(name, args, tok, q=""):
    st, b = rpc("tools/call", {"name": name, "arguments": args}, tok, q)
    r = b["result"]; return r["isError"], r["structuredContent"]


def names(tok, q=""): return {t["name"]: t for t in rpc("tools/list", tok=tok, q=q)[1]["result"]["tools"]}


def tool_body(name, calls, **kw):
    return dict({"kind": "Tool", "name": name, "description": "g2 test tool", "input_schema": {"type": "object", "properties": {"t": {"type": "string"}},
                 "required": [], "additionalProperties": False}, "calls": calls}, **kw)


NOTE = [{"op": "node", "body": {"kind": "Document", "title": {"$in": "t"}}}]
SEE_ALL = [{"op": "node", "as": "$n", "body": {"kind": "Document"}}, {"op": "link", "src": "00000000-0000-0000-0000-000000000001", "dst": "$n", "kind": "see"}]


def share(tok, body):
    """make a Tool node and put it `in` tools:shared in one batch -> (status, answer)"""
    return client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$t", "body": body}, {"op": "link", "src": "$t", "dst": K["tools:shared"], "kind": "in"}]}, tok=tok)


# ---- (a) instructions on connect ----------------------------------------------------------------------------------------------
st, b = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "g2", "version": "0"}}, T["Ana"])
ins = b["result"].get("instructions", "")
C.add("initialize answers instructions: the fixed text plus the setups Ana may see (Starter)", "brain" in ins and "Starter" in ins, ins[:300])
C.add("... and not the operator-only setup", "Operator tools" not in ins)
C.add("... and the operator's instructions name Operator tools", "Operator tools" in rpc("initialize", {}, top)[1]["result"]["instructions"])
C.add("initialize says listChanged: true", b["result"]["capabilities"]["tools"]["listChanged"] is True)

# ---- the tool-keepers identity: the operator adds Loop to tool-keepers ---------------------------------------------------------
# a member link needs change on both ends (core rule 7): each loop person first lets the operator change its node
for n in ("Loop", "Loop2"): client.call("POST", "/v1/link", {"src": S["operator"], "dst": P[n], "kind": "change"}, tok=T[n])
st, r = (consent("Loop", K["tool-keepers:group"]), client.call("POST", "/v1/link", {"src": P["Loop"], "dst": K["tool-keepers:group"], "kind": "member"}, tok=top))[1]
C.add("the operator makes Loop a member of tool-keepers", st == 201, r)
time.sleep(11)                                                      # the write-path cache (10 s) is not what decides; let it age anyway

psql = os.environ.get("MCP_TEST_PSQL")
def sq(q): return subprocess.run(psql, shell=True, input=q, capture_output=True, text=True)
client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": 100000}, "source": "g2 test: room for a rerun the same day"}, tok=top)

# ---- (e) friction --------------------------------------------------------------------------------------------------------------
e, r = tool("report_friction", {"what": "new_note has no tag input", "tried": ["new_note", "put_node"]}, T["Ana"])
C.add("Ana reports friction: her own Friction node, shared with tool-keepers", not e and r.get("shared_with_keepers"), r)
st, fn = client.call("GET", "/v1/node/%s" % r.get("friction"), tok=T["Loop"])
C.add("the loop (tool-keepers) reads Ana's friction", st == 200 and json.loads(fn["body"])["kind"] == "Friction", (st, fn))
C.add("... someone else does not", client.call("GET", "/v1/node/%s" % r.get("friction"), tok=T["Loop2"])[0] == 404)

# ---- (f.1) the loop writes only in tools:shared, and pays the daily cap ----------------------------------------------------------
st, r = share(T["Loop"], tool_body("g2_note_" + RUN, NOTE))
C.add("the loop puts a new tool into tools:shared", st == 200, r)
shared_tid = (r.get("results") or [{}])[0].get("id")
st, starter = client.call("GET", "/v1/node/" + K["operator:setup/starter"], tok=top)
st2, r2 = client.call("PUT", "/v1/node/" + K["operator:setup/starter"], {"body": starter["body"], "rev": starter["rev"]}, tok=T["Loop"])
C.add("the loop may not edit the Starter setup (outside tools:shared): the core refuses", st2 in (403, 404), (st2, r2))
st, r = client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"meter": "loop-changes-x", "use": -5}, "source": "hostile"}, tok=T["Loop"])
C.add("the loop may not write a usage fact on tools:changes (no releasing its own cap)", st == 403, (st, r))
st, r = client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": 100000}, "source": "hostile"}, tok=T["Loop"])
C.add("the loop may not raise its own cap", st == 403, (st, r))
day = "loop-changes-" + datetime.datetime.now(datetime.timezone.utc).date().isoformat()
used = int((sq("SELECT used FROM meter WHERE node = '%s' AND key = '%s';" % (K["tools:changes"], day)).stdout or "0").strip() or 0)
C.add("the loop's writes were counted on today's meter by brain-api (>= 1: the share)", used >= 1, used)
st, r = client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": used + 1}, "source": "g2 test"}, tok=top)
C.add("the operator sets the cap to today's use + 1", st == 201, r)
st, r = share(T["Loop"], tool_body("g2_cap1_" + RUN, NOTE)); C.add("the next loop change passes (use + 1)", st == 200, r)
st, r = share(T["Loop"], tool_body("g2_cap2_" + RUN, NOTE)); C.add("the one after is refused whole by the daily cap (429)", st == 429, (st, r))
C.add("... and its tool does not exist", "g2_cap2_" + RUN not in names(T["Ana"]))
res = []
def one(): res.append(share(T["Loop"], tool_body("g2_race_" + uuid.uuid4().hex[:6], NOTE))[0])
client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": used + 1 + 3}, "source": "g2 test"}, tok=top)
th = [threading.Thread(target=one) for _ in range(12)]; [t.start() for t in th]; [t.join() for t in th]
C.add("12 concurrent loop changes against 3 left: exactly 3 pass, 9 get 429", res.count(200) == 3 and res.count(429) == 9, res)
client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": 20000}, "source": "g2 test: restore room"}, tok=top)
st, r = (consent("Loop2", K["tool-keepers:group"]), client.call("POST", "/v1/link", {"src": P["Loop2"], "dst": K["tool-keepers:group"], "kind": "member"}, tok=top))[1]
(consent("Loop2", K["operator:group"]), client.call("POST", "/v1/link", {"src": P["Loop2"], "dst": K["operator:group"], "kind": "member"}, tok=top))[1]
st, r = share(T["Loop2"], tool_body("g2_op_" + RUN, NOTE))
C.add("a tool-keepers identity that is also in the operator's group is refused (403)", st == 403 and "operator" in r.get("error", ""), (st, r))
client.call("DELETE", "/v1/link", {"src": P["Loop2"], "dst": K["operator:group"], "kind": "member"}, tok=top)

# a brand-new keeper's single usage fact (the batched gate path) is charged at once: no window
P["Loop3"] = str(uuid.uuid4()); T["Loop3"] = client.token(P["Loop3"])
client.call("POST", "/v1/node", {"id": P["Loop3"], "body": {"kind": "Person", "name": "Loop3 (g2 test)"}}, tok=T["Loop3"])
client.call("POST", "/v1/link", {"src": S["operator"], "dst": P["Loop3"], "kind": "change"}, tok=T["Loop3"])
(consent("Loop3", K["tool-keepers:group"]), client.call("POST", "/v1/link", {"src": P["Loop3"], "dst": K["tool-keepers:group"], "kind": "member"}, tok=top))[1]
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$m", "body": {"kind": "Document"}},
                                           {"op": "link", "src": S["operator"], "dst": "$m", "kind": "change"}]}, tok=T["Loop3"])
mnode = r["results"][0]["id"]
C.add("R4: the keeper cannot write a meter limit itself (limits are the operator's)", client.call("POST", "/v1/fact", {"node": mnode, "body": {"meter": "m", "limit": 5}, "source": "g2 test"}, tok=T["Loop3"])[0] == 403)
client.call("POST", "/v1/fact", {"node": mnode, "body": {"meter": "m", "limit": 5}, "source": "g2 test"}, tok=top)
used = int((sq("SELECT used FROM meter WHERE node = '%s' AND key = '%s';" % (K["tools:changes"], day)).stdout or "0").strip() or 0)
client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": used}, "source": "g2 test"}, tok=top)
st, r = client.call("POST", "/v1/fact", {"node": mnode, "body": {"meter": "m", "use": 1}, "source": "g2 test"}, tok=T["Loop3"])
C.add("a new keeper's single usage fact (batched gate path) is charged to the cap at once: 429 with none left", st == 429, (st, r))
client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": 20000}, "source": "g2 test: room"}, tok=top)

# ---- (f.2) no grant operations in a shared tool: refused when declared ---------------------------------------------------------
for who, tok in (("the loop", T["Loop"]), ("the operator", top)):
    st, r = share(tok, tool_body("g2_grant_" + RUN, SEE_ALL))
    C.add("hostile 2a: %s declaring a shared tool with a see link is refused (403)" % who, st == 403 and "grant" in r.get("error", ""), (st, r))
for lbl, calls in (("member", [{"op": "link", "src": {"$in": "t"}, "dst": K["operator:group"], "kind": "member"}]),
                   ("change", [{"op": "link", "src": {"$in": "t"}, "dst": "$x", "kind": 3}]),
                   ("in", [{"op": "link", "src": "$x", "dst": {"$in": "t"}, "kind": "in"}]),
                   ("unlink see", [{"op": "unlink", "src": {"$in": "t"}, "dst": "$x", "kind": "see"}]),
                   ("a placeholder kind", [{"op": "link", "src": "$x", "dst": "$y", "kind": {"$in": "t"}}]),
                   ("a placeholder op", [{"op": {"$in": "t"}, "src": "$x", "dst": "$y", "kind": 2}]),
                   ("sign", [{"op": "sign", "content": {"$in": "t"}}]), ("erase", [{"op": "erase", "content": {"$in": "t"}}])):
    st, r = share(T["Loop"], tool_body("g2_g_" + RUN, calls))
    C.add("hostile 2a: a shared tool with %s is refused (403)" % lbl, st == 403, (st, r))
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$t", "body": tool_body("g2_mine_" + RUN, SEE_ALL)},
                                           {"op": "node", "as": "$s", "body": {"kind": "Setup", "name": "Ana's own " + RUN, "version": 1, "declares": {}}},
                                           {"op": "link", "src": "$t", "dst": "$s", "kind": "in"},
                                           {"op": "link", "src": P["Ana"], "dst": "$s", "kind": 110}]}, tok=T["Ana"])
C.add("Ana makes her own tool with a see link, in her own setup landed on herself", st == 200, (st, r))
mine_tid, mine_sid = r["results"][0]["id"], r["results"][1]["id"]
e, rr = tool("g2_mine_" + RUN, {}, T["Ana"]); C.add("... and since step 16 no tool step may write a see link, her own tool included", e and rr.get("status") == 403, rr)
st, r = client.call("POST", "/v1/link", {"src": mine_tid, "dst": K["tools:shared"], "kind": "in"}, tok=top)
C.add("hostile 2a: linking an existing grant tool into tools:shared is refused (403 or 404)", st in (403, 404), (st, r))
st, b0 = client.call("GET", "/v1/node/" + shared_tid, tok=T["Loop"])
st, r = client.call("PUT", "/v1/node/" + shared_tid, {"body": tool_body("g2_note_" + RUN, SEE_ALL), "rev": b0["rev"]}, tok=T["Loop"])
C.add("hostile 2a: editing a shared tool to hold a see link is refused (403)", st == 403, (st, r))

# ---- (f.2) refused again when it runs: a grant tool planted in tools:shared behind brain-api's back ---------------------------
if psql:
    pid, pname = str(uuid.uuid4()), "g2_planted_" + RUN
    p = subprocess.run(psql, shell=True, input="BEGIN; SET LOCAL ROLE core_app; SELECT set_config('core.caller', '%s', true);\n"   # step 12: ids are minted
                       "SELECT core_node_new($j$%s$j$) AS pid \\gset\n"
                       "INSERT INTO link (src, dst, kind) VALUES (:'pid', '%s', 5); COMMIT;\n" % (S["operator"], json.dumps(tool_body(pname, SEE_ALL)),
                       K["tools:shared"]), capture_output=True, text=True)
    C.add("(setup) a grant tool is planted in tools:shared directly in the database", p.returncode == 0 and pname in names(T["Ana"]), (p.stdout, p.stderr))
    e, r = tool(pname, {}, T["Ana"])
    C.add("hostile 2b: running the planted shared grant tool is refused (403), nothing written", e and r.get("status") == 403 and "grant" in r.get("error", ""), r)
    st, r = share(T["Loop"], tool_body("g2_after_plant_" + RUN, NOTE))
    C.add("a planted bad tool does not block the loop's other changes", st == 200, (st, r))
    sq("BEGIN; SET LOCAL ROLE core_app; SELECT set_config('core.caller', '%s', true); DELETE FROM link WHERE src = '%s' AND kind = 5; COMMIT;" % (S["operator"], pid))
else:
    C.add("hostile 2b needs MCP_TEST_PSQL (the stand's psql)", False)

# ---- (c) which collection's tools a caller sees, and list_changed ---------------------------------------------------------------
L = names(T["Ana"])
C.add("Ana is offered the loop's shared tool (tools:shared is seen by all)", ("g2_note_" + RUN) in L and L["g2_note_" + RUN]["_meta"]["brain/shared"], sorted(L)[:40])
L2 = names(T["Ana"], q="?collections=" + K["operator:setup/starter"])
C.add("?collections=<Starter> offers Starter's tools only", "new_note" in L2 and ("g2_note_" + RUN) not in L2)
e, r = tool("g2_note_" + RUN, {"t": "x"}, T["Ana"], q="?collections=" + K["operator:setup/starter"])
C.add("... and a tool outside the chosen collections is not callable there (404)", e and r["status"] == 404, r)

events = []
def listen():
    req = urllib.request.Request(client.API + "/mcp", headers={"Authorization": "Bearer " + T["Ana"], "Accept": "text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            t0 = time.time()
            while time.time() - t0 < 15:
                line = resp.readline().decode()
                if not line: break
                if "list_changed" in line: events.append(line); break
    except Exception as x: events.append("ERR %s" % x)
lt = threading.Thread(target=listen); lt.start(); time.sleep(3)
st, r = share(T["Loop"], tool_body("g2_new_" + RUN, NOTE))
lt.join(20)
C.add("GET /mcp (SSE) says notifications/tools/list_changed when the loop adds a shared tool", any("tools/list_changed" in x for x in events), events)

# ---- (b) gone, use X -----------------------------------------------------------------------------------------------------------
st, b0 = client.call("GET", "/v1/node/" + shared_tid, tok=T["Loop"])
gone = {"kind": "Tool", "name": "g2_note_" + RUN, "status": "gone", "use": "new_note", "until": FUT, "input_schema": json.loads(b0["body"])["input_schema"]}
st, r = client.call("PUT", "/v1/node/" + shared_tid, {"body": gone, "rev": b0["rev"]}, tok=T["Loop"])
C.add("the loop drops its tool: an edit to the gone shape", st == 200, r)
L = names(T["Ana"])
C.add("until `until`, the gone tool is listed as «Gone: use new_note»", L.get("g2_note_" + RUN, {}).get("description", "").startswith("Gone: use «new_note»"), L.get("g2_note_" + RUN))
e, r = tool("g2_note_" + RUN, {"t": "x"}, T["Ana"])
C.add("calling it answers 410 with use: new_note", e and r["status"] == 410 and r["use"] == "new_note", r)
st, r = client.call("PUT", "/v1/node/" + shared_tid, {"body": dict(gone, until=PAST), "rev": b0["rev"] + 1}, tok=T["Loop"])
C.add("after `until` it is not offered", st == 200 and ("g2_note_" + RUN) not in names(T["Ana"]), r)
e, r = tool("g2_note_" + RUN, {"t": "x"}, T["Ana"]); C.add("... and a call answers 404", e and r["status"] == 404, r)

# ---- (d) shape-only counts ------------------------------------------------------------------------------------------------------
e, r = tool("tool_counts", {}, T["Ana"])
rows = {(x["tool"], x["day"]): x for x in r.get("counts", [])}
today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
g = rows.get(("g2_note_" + RUN, today), {})
C.add("tool_counts: the gone tool's calls and errors today (>= 2 calls, >= 2 errors, >= 1 retry)", g.get("calls", 0) >= 2 and g.get("errors", 0) >= 2 and g.get("retries", 0) >= 1, g)
C.add("tool_counts rows hold shape only: tool, day, calls, errors, retries, lat", all(set(x) == {"tool", "day", "calls", "errors", "retries", "lat"} for x in r["counts"]), r["counts"][:2])
e, r = tool("tool_counts", {}, T["Loop2"])
C.add("tool_counts shows only tools the caller is offered (Loop2 is not offered Ana's own tool)", all(x["tool"] != "g2_mine_" + RUN for x in r["counts"]))
client.call("POST", "/v1/fact", {"node": K["tools:changes"], "body": {"kind": "loop-cap", "limit": 20}, "source": "g2 test: restore the seeded cap"}, tok=top)
C.done("mcp_loop")
