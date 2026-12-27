"""The list of tools one caller is shown, kept until a change moves it."""

import datetime
import json
import threading
import time

from core.api.records import listener
from core.api.request import context
from core.api.tools import declared_tools
from core.api.tools import generic_tools
from core.api.tools import offer as tools_offer
from core.api.tools import reads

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
        desc = "Gone: use %s instead (until %s)." % (_q(t.get("use"), 80), _q(t.get("until"), 40)) if g else _q(t.get("description", ""), 300)   # quoted data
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


def _q(x, n=200):
    """setup text goes into instructions as data: one line, no control characters, at most n characters, quoted"""
    t = "".join(ch for ch in str(x) if ch.isprintable()).replace("«", "").replace("»", "")
    return "«" + (t[:n] + "…" if len(t) > n else t) + "»"
SSE_REFRESH_S = 300.0   # the longest a key's list lives with no change named
SSE_COUNTS = {"builds": 0, "changed": 0, "streams": 0, "pings": 0}


def list_hash(me, coll=None):
    return _hash(tools_list(me, coll))


def _hash(lst):
    return json.dumps([(t["name"], t["description"], (t.get("_meta") or {}).get("brain/rev")) for t in lst["tools"]])


def _key(me, coll):
    return (str(me), frozenset(coll) if coll else None, getattr(context.AGENT, "bound", None))


def _listener():
    return listener.ensure(listener.dsn())


def _build(e, me, coll):
    """build one key's list; the listener version is read FIRST, so a change landing during the build moves it again"""
    L = _listener()
    seen, now = L.tools_ver, time.monotonic()
    found = declared_tools.declared(me, coll)
    lst = _list_of(found)
    exp = now + SSE_REFRESH_S
    wall = datetime.datetime.now(datetime.timezone.utc)
    for _n, (t, _sid, _shared) in found.items():
        if declared_tools.gone_state(t, wall) == "gone":
            until = datetime.datetime.fromisoformat(str(t.get("until")).replace("Z", "+00:00"))
            if until.tzinfo is None: until = until.replace(tzinfo=datetime.timezone.utc)
            exp = min(exp, now + max(0.0, (until - wall).total_seconds()) + 0.05)
    SSE_COUNTS["builds"] += 1
    return lst, seen, now, exp


_TL, _TLK = {}, threading.Lock()  # type: ignore[var-annotated]   # caller key -> (listener tools_ver, monotonic expiry, list): tools/list answers, kept per version


def tools_written():
    """a write in this process committed a node or link: no kept tools/list answer of this process is served again"""
    with _TLK: _TL.clear(); _TLGEN[0] += 1


_TLGEN = [0]


def tools_list_kept(me, coll=None):
    """tools/list: a caller key's list is kept while the change listener's tool counter stays put, as initialize's
    instructions are, and expires like a stream's shared list (SSE_REFRESH_S, or a gone tool's `until`);
    a write this process commits drops every kept answer (tools_written). So a client that connects or re-reads its list does not run
    the tool-list query again. With the listener down: built every time."""
    L = listener.L; k = _key(me, coll); now = time.monotonic()
    if L is not None and L.up:
        with _TLK: hit = _TL.get(k)
        if hit and hit[0] == L.tools_ver and now < hit[1]: return hit[2]
    gen = _TLGEN[0]
    lst, seen, _, exp = _build(None, me, coll)       # reads the listener's counter before the list
    if L is not None and L.up and seen == L.tools_ver:
        with _TLK:
            if gen == _TLGEN[0]:                     # no write of this process committed while it was built
                if len(_TL) > 10000: _TL.clear()
                _TL[k] = (seen, exp, lst)
    return lst
