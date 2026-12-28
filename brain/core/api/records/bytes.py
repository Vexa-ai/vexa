"""The bytes of files, and public records kept in memory until they change."""

import base64
import hashlib
import json
import threading
import time

from core.api.records import batch
from core.api.stream import listener
from core.api.records import settings
from core.api.request import errors
from core.api.request import transaction

# A node read as "all" (the shell's files, the pages a declaration names) is kept in this process, so serving one takes no pooled
# connection. It is dropped when the change listener names the node, or names "all" (a grant from everyone moved), or names "any" (a lost
# or overfull tick, a reconnect). With the listener down nothing is read from here. A read that a change named while it was in flight is
# answered but not kept, so nothing older than the listener's tick is ever kept.
_PUB, _PUB_LK, _PUB_FLIGHT, _PUB_SIZE, PUB_MAX_BYTES = {}, threading.Lock(), {}, [0], 64 << 20  # type: ignore[var-annotated]
PUB_TTL_S = 60.0  # a grant's until passes with no write, so an entry lives at most this long


def _pub_drop(nodes):
    if nodes is None or transaction.ALL in nodes: settings.drop_declared()               # a landing on "all" names "all": the declarations are read again
    with _PUB_LK:
        if nodes is None or transaction.ALL in nodes:
            _PUB.clear(); _PUB_SIZE[0] = 0; fl = [f for v in _PUB_FLIGHT.values() for f in v]
        else:
            fl = []
            for n in nodes:
                v = _PUB.pop(n, None)
                if v: _PUB_SIZE[0] -= len(v[0][2] or "")
                fl += _PUB_FLIGHT.get(n, [])
        for f in fl: f[0] = False


def pub_node(nid):
    """(may "all" see it, its writer, its body when seen) for a node read as "all"; from the process when the listener keeps it true"""
    nid = str(nid)
    L = listener.ensure(listener.dsn()); L.subscribe_nodes(_pub_drop)
    live = L.up
    f = [live]
    with _PUB_LK:
        hit = _PUB.get(nid) if live else None
        if hit and time.monotonic() - hit[1] < PUB_TTL_S: return hit[0]
        if live: _PUB_FLIGHT.setdefault(nid, []).append(f)
    try:
        with transaction.tx(transaction.ALL) as c:
            r = c.execute("SELECT core_may_see(id) AND core_ended_at(id) IS NULL, by, body FROM node WHERE id = %s", (nid,)).fetchone()
    finally:
        with _PUB_LK:
            if live:
                fs = _PUB_FLIGHT.get(nid, [])
                if f in fs: fs.remove(f)
                if not fs: _PUB_FLIGHT.pop(nid, None)
    v = (bool(r and r[0]), r[1] if r else None, r[2] if r and r[0] else None)
    with _PUB_LK:
        old = _PUB.pop(nid, None)
        if old: _PUB_SIZE[0] -= len(old[0][2] or "")
        need = len(v[2] or "")
        if f[0] and L.up and need <= PUB_MAX_BYTES:
            # the oldest entries make room: one is kept again only after it was dropped, so the first in the dict is the oldest
            while _PUB_SIZE[0] + need > PUB_MAX_BYTES:
                gone, _ = _PUB.pop(next(iter(_PUB)))
                _PUB_SIZE[0] -= len(gone[2] or "")
            _PUB[nid] = (v, time.monotonic()); _PUB_SIZE[0] += need
    return v


def get_bytes(caller, nid):
    """the node's stored bytes, which live in its body (there is no file store). A body that is a JSON object with content and
    content_type is served as that; any other body is served as text/plain. A body's own `csp` is sent as a SECOND
    Content-Security-Policy header next to the fixed sandbox one: browsers enforce both, so a node can only narrow, never widen."""
    if caller is None:                               # read as "all": the process's copy, kept true by the change listener
        seen, _, body = pub_node(nid); r = (body,) if seen else None
    else:
        with transaction.tx(caller) as c:
            r = c.execute("SELECT body FROM node WHERE id = %s AND core_may_see(id)", (nid,)).fetchone()
    if not r: raise errors.Fail(404, "not found", id=nid)
    try:
        d = json.loads(r[0])
        if isinstance(d, dict) and isinstance(d.get("content"), str):
            csp = d.get("csp") if _header_safe(d.get("csp")) else None
            ct = d.get("content_type") if _header_safe(d.get("content_type")) else None
            raw = base64.b64decode(d["content"]) if d.get("encoding") == "base64" else d["content"].encode()
            return ct or "text/plain; charset=utf-8", raw, csp
    except ValueError: pass
    return "text/plain; charset=utf-8", r[0].encode(), None


def _header_safe(v):
    """a body's value may stand in a response header: text of printable characters, no line break (any body may be written by a plain edit)"""
    return isinstance(v, str) and 0 < len(v) <= 1024 and all(" " <= ch <= "~" for ch in v)


BYTES_INLINE = ("image/png", "image/jpeg", "image/webp", "image/gif")  # a session read shows only these inline (server/doors.py v_get_bytes)
MAX_BYTES = 1 << 20


# ---- put bytes ------------------------------------------------------------------------------------------------------------
def put_bytes(caller, nid, a, rid=None, dry=False):
    if not isinstance(a.get("content"), str): raise errors.Fail(400, "content is base64 text")
    try: raw = base64.b64decode(a["content"], validate=True)
    except Exception as exc: raise errors.Fail(400, "content is not base64") from exc
    if len(raw) > MAX_BYTES: raise errors.Fail(413, "bytes over the cap", cap=MAX_BYTES, size=len(raw))
    ct = a.get("content_type") or "application/octet-stream"
    if not isinstance(ct, str) or "\n" in ct or "\r" in ct: raise errors.Fail(400, "bad content_type")
    body = {"content": a["content"], "encoding": "base64", "content_type": ct, "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()}
    if nid is None: r = batch.write(caller, [{"op": "node", "body": body}], rid=rid, dry=dry)[0]
    else: r = batch.write(caller, [{"op": "edit", "id": nid, "rev": a.get("rev"), "body": body}], rid=rid, dry=dry)[0]
    return dict(r, size=len(raw), sha256=body["sha256"])
