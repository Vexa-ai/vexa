"""The /mcp endpoint: one JSON-RPC message in, one answer out.

The MCP face of brain-api: the same process, the same caller, the same functions as the
REST face. POST /mcp, JSON-RPC 2.0, Streamable HTTP with a plain JSON answer per POST, protocol 2025-06-18; GET /mcp holds the stream of
notifications (live_sessions.py).

  * generic tools: each calls the SAME function the REST route calls (tools/generic_tools.py). No rule lives here.
  * declared tools: a node {"kind": "Tool", name, description, input_schema, calls: [batch ops with {"$in": "<input>"}, and
    {"$account": "<key>"} for the caller's own node there]} that is `in` a node {"kind": "Setup"} or {"kind": "Collection"}. A caller is
    offered it when it may see both and the parent is landed on the caller's side or on "all" (tools/declared_tools.py).
    Calling it fills the placeholders and runs the ops as ONE batch (records/batch.py) with the caller's own identity,
    so it can do nothing the caller could not do with the calls directly.
  * a refusal from the core comes back unchanged: the same status and body the REST face would answer, as an isError result.
"""

import json
import threading
import time

from core.api.stream import listener
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import call
from core.api.tools import inbox
from core.api.tools import offer
from core.api.tools import tool_list
from core.api.tools import tool_names

VERSION = "v1"

PROTOCOL = "2025-06-18"


# ---- server instructions: fixed text plus a description generated from the setups the caller may see --------------------------
BASE = ("This is the brain: nodes (a JSON body with a \"kind\"), links between them and facts on them, each fact with its source. "
        "Read with find, get_node, get_nodes and walk; write with batch. Prefer a declared tool when one "
        "fits: it writes the right shape. A refusal is the core's own answer; it is never worked around.")
# Only setups the caller has taken on (landed on its scope) or the operator's; one per (name, writer), the newest that has not ended
# (another writer's Setup of the same name shows beside it and does not hide it); then by core seq, 40 at most.
SETUPS = """SELECT t.body FROM (
  SELECT DISTINCT ON (s.body::jsonb ->> 'name', s.by) s.body, s.seq FROM node s
  WHERE s.body LIKE '%"Setup"%' AND s.body::jsonb ->> 'kind' = 'Setup' AND core_ended_at(s.id) IS NULL AND core_may_see(s.id)
    AND EXISTS (SELECT 1 FROM link g WHERE g.dst = s.id AND g.kind = 110 AND g.src = ANY (core_groups()))
  ORDER BY s.body::jsonb ->> 'name', s.by, s.seq DESC) t
  ORDER BY t.seq LIMIT 40"""   # run with NO parameters, so a single % is sent as written and node_setup's predicate matches it


def describe(d):
    """one Setup body -> lines; every value from the setup is quoted data (_q), one line each"""
    out = ["Setup %s:" % tool_names.quote(d.get("name", "?"), 80)]
    dec = d.get("declares") or {}
    if not isinstance(dec, dict): return out
    kinds = dec.get("kinds")
    if isinstance(kinds, list): out.append("- kinds: " + tool_names.quote(", ".join(map(str, kinds)), 200))
    elif isinstance(kinds, dict):
        for k, v in list(kinds.items())[:30]:
            f = (v or {}).get("fields") or {} if isinstance(v, dict) else {}
            out.append("- kind %s: fields %s" % (tool_names.quote(k, 60), tool_names.quote("; ".join(str(n) for n in f) or "none", 200)))
    if dec.get("rules"): out.append("- constraints: " + tool_names.quote("; ".join(map(str, dec["rules"])), 200))
    if dec.get("tools"): out.append("- tools: " + tool_names.quote(", ".join(map(str, dec["tools"])), 200))
    return out


_INSTR, _ILK = {}, threading.Lock()  # type: ignore[var-annotated]   # caller key -> (listener tools_ver, text): initialize's text, kept per version
INSTR_MOST = 10000                   # callers kept; the oldest goes first


def instructions(me):
    """initialize's instructions: kept per caller key while the change listener's tool counter (which moves on Setup writes, landings,
    memberships and grants that reach a Setup) stays put; read again otherwise"""
    L = listener.L; k = tool_list._key(me, None)
    if L is not None and L.up:
        with _ILK: hit = _INSTR.get(k)
        if hit and hit[0] == L.tools_ver: return hit[1]
    seen = L.tools_ver if L is not None else None
    text = _instructions(me)
    if L is not None and L.up and seen == L.tools_ver:
        with _ILK:
            _INSTR.pop(k, None)
            if len(_INSTR) >= INSTR_MOST: _INSTR.pop(next(iter(_INSTR)))
            _INSTR[k] = (seen, text)
    return text


def _instructions(me):
    lines = [BASE]
    with transaction.tx(me) as c: rows = c.execute(SETUPS).fetchall()
    seen = set()
    for (b,) in rows:
        try: d = json.loads(b)
        except ValueError: continue
        if not isinstance(d, dict) or d.get("kind") != "Setup" or json.dumps(d, sort_keys=True) in seen: continue
        seen.add(json.dumps(d, sort_keys=True)); lines += describe(d)
    return "\n".join(lines)


def handle(me, msg, coll=None, session=None):
    """one JSON-RPC message -> its answer (None for a notification)"""
    mid, m, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None: return None                                        # notifications/initialized and any other notification
    ok = lambda r: {"jsonrpc": "2.0", "id": mid, "result": r}
    if m == "initialize":
        return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {"listChanged": True}},
                   "serverInfo": {"name": "brain-api", "version": VERSION}, "instructions": instructions(me)})
    if m == "ping": return ok({})
    if m == "tools/list":                                              # the tools that fit what is open in the session
        return ok(offer.only_fitting(me, tool_list.tools_list_kept(me, coll), session))
    if m == "tools/call":
        if not isinstance(p, dict): return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "params is an object"}}
        context.AGENT.tool = call.obs_tool_name(p.get("name"))   # the log line for this request names the tool (per-tool counts)
        t0, name = time.monotonic(), p.get("name")
        counted = name                                                 # counted under the tool it ran, as a direct call is;
        if name == "call_tool" and isinstance(p.get("arguments"), dict) and isinstance(p["arguments"].get("name"), str):
            counted = p["arguments"]["name"]                           # the call goes in whole: unwrap swaps name and args and refuses a core call
        try: r = ok(call.result(call.call_tool(me, name, p.get("arguments"), coll, session))); err = False
        except errors.Fail as f: r = ok(call.result(dict({"status": f.status, "error": f.msg}, **f.extra), True)); err = True   # the core's answer, unchanged
        if isinstance(counted, str) and len(counted) <= 100: call.count_call(me, counted, (time.monotonic() - t0) * 1000, err)
        return inbox.attach(me, getattr(context.AGENT, "roles", ()), r)   # what Setups declare as due for the caller
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found: %s" % m}}
