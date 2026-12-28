"""The list of tools one caller is shown, kept until a change moves it."""

import datetime
import json
import threading
import time

from core.api.stream import listener
from core.api.request import context
from core.api.tools import declared_tools
from core.api.tools import generic_tools
from core.api.tools import offer as tools_offer
from core.api.tools import reads
from core.api.tools import tool_names

def tools_list(me, coll=None):
    return _list_of(declared_tools.declared(me, coll))


def _list_of(found):
    tools = [{"name": n, "description": d, "inputSchema": generic_tools.schema(dict(p, **generic_tools.write_args(n)), r)} for n, (d, p, r, _) in generic_tools.GENERIC.items()]
    for n, (t, sid, shared) in found.items():
        g = declared_tools.gone_state(t)
        if g == "past": continue
        offer = tools_offer.offer_of(t)
        if offer is None:
            continue                                     # an offer that cannot be read: not offered at all
        desc = "Gone: use %s instead (until %s)." % (tool_names.quote(t.get("use"), 80), tool_names.quote(t.get("until"), 40)) if g else tool_names.quote(t.get("description", ""), 300)   # quoted data
        if t.get("whose"): desc = t["whose"] + " " + desc   # the core's words on a place's tool, before what the package says
        sch = t.get("input_schema") or generic_tools.schema({}, [])
        meta = {"brain/tool_node": t["id"], "brain/setup": sid, "brain/rev": t["rev"], "brain/shared": shared}
        if offer.declares_anything():
            meta["brain/offer"] = offer._asdict()        # only_fitting reads it there (kept with the cached list)
        if reads.is_read_tool(t.get("calls")):
            listed_schema = sch                          # a read tool has no request_id and no dry_run
        else:
            listed_schema = generic_tools.with_write_args(sch)
        tools.append({"name": n, "description": desc, "inputSchema": listed_schema, "_meta": meta})
    return {"tools": tools}


def digest(lst):
    return json.dumps([(t["name"], t["description"], (t.get("_meta") or {}).get("brain/rev")) for t in lst["tools"]])


def _key(me, coll):
    return (str(me), frozenset(coll) if coll else None, getattr(context.AGENT, "bound", None))


def _listener():
    return listener.ensure(listener.dsn())


def build(me, coll):
    """build one key's list; the listener version is read FIRST, so a change landing during the build moves it again. It lives until a
    change moves the tool counter, or until the first `until` of a gone tool in it, the moment that tool leaves the list."""
    L = _listener()
    seen, now = L.tools_ver, time.monotonic()
    found = declared_tools.declared(me, coll)
    lst = _list_of(found)
    exp = float("inf")
    wall = datetime.datetime.now(datetime.timezone.utc)
    for _n, (t, _sid, _shared) in found.items():
        if declared_tools.gone_state(t, wall) == "gone":
            until = datetime.datetime.fromisoformat(str(t.get("until")).replace("Z", "+00:00"))
            if until.tzinfo is None: until = until.replace(tzinfo=datetime.timezone.utc)
            exp = min(exp, now + max(0.0, (until - wall).total_seconds()) + 0.05)
    return lst, seen, now, exp


_TL, _TLK = {}, threading.Lock()  # type: ignore[var-annotated]   # caller key -> (listener tools_ver, monotonic expiry, list): tools/list answers, kept per version


TOOL_KINDS = ("Tool", "Setup", "Collection")
TOOL_LINKS = (1, 2, 3, 5, 110, "member", "see", "change", "in")   # membership, sight, change, filing, landing


def moves_tools(ops):
    """whether a batch's ops could move a tool list (records/batch.py asks it): a Tool, Setup or Collection written, an edit, end or
    return of a record whose kind the ops do not say, or a membership, grant, filing or landing. A fact, or any other record written,
    moves none."""
    for a in ops:
        op = a.get("op")
        body = a.get("body")
        if op == "node" and (body.get("kind") if isinstance(body, dict) else None) not in TOOL_KINDS: continue
        if op in ("link", "unlink") and a.get("kind") not in TOOL_LINKS: continue
        if op in ("fact", "alias"): continue
        return True
    return False


def tools_written():
    """a write in this process committed what may move a tool list (moves_tools): no kept tools/list answer of this
    process is served again"""
    with _TLK: _TL.clear(); _TLGEN[0] += 1


_TLGEN = [0]


def tools_list_kept(me, coll=None):
    """tools/list: a caller key's list is kept while the change listener's tool counter stays put, as initialize's
    instructions are, or until a gone tool in it reaches its `until`; a write this process commits drops every kept answer (tools_written). So a client that connects or re-reads its list does not run
    the tool-list query again. With the listener down: built every time."""
    L = listener.L; k = _key(me, coll); now = time.monotonic()
    if L is not None and L.up:
        with _TLK: hit = _TL.get(k)
        if hit and hit[0] == L.tools_ver and now < hit[1]: return hit[2]
    gen = _TLGEN[0]
    lst, seen, _, exp = build(me, coll)       # reads the listener's counter before the list
    if L is not None and L.up and seen == L.tools_ver:
        with _TLK:
            if gen == _TLGEN[0]:                     # no write of this process committed while it was built
                if len(_TL) > 10000: _TL.clear()
                _TL[k] = (seen, exp, lst)
    return lst
