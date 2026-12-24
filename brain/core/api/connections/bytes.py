"""A call whose answer is a file, passed on as it arrives."""

import re
import threading
import time

from core.api.connections import broker
from core.api.connections import calls
from core.api.connections import names
from core.api.connections import reader
from core.api.records import batch

# ---- the bytes door: a declared call whose answer is bytes, read by the browser itself (playback) -----------------------------
# GET /api/connections/<connection>/<call>/<node>/<value>. A media element's request: the owner's own browser session (no token),
# the same site only (Sec-Fetch-Site: same-origin, refused when absent), ids only in the path. The node is the owner's own
# (node_owner; a reader is refused: there is no shared reader). The call's args are the node's own fields by the settings'
# binding plus the one value in the path, checked on the far side against the call's declared bind, which carries the
# bytes (broker.v1 /bytes). Limits are settings: open reads per person and per process, the seconds one read may last, the most
# bytes one read may carry. One fact on the node for a person's first read of a value within PLAY_SECONDS: who, the call; no bytes.
BYTES_PATH = re.compile(r"/api/connections/(%s)/(%s)/(%s)/([A-Za-z0-9_-]{1,64})" % (names.CONNECTION, names.DOOR_CALL.pattern, names.UUID))
BYTES_LIMITS = {"per_person": 2, "per_process": 8, "read_seconds": 600, "ceiling": 536870912}
BYTES_CHUNK, PLAY_SECONDS = 65536, 600
BYTES_OPEN, BYTES_LK, PLAYED = {}, threading.Lock(), {}  # type: ignore[var-annotated]


def bytes_settings(v):
    """account.first_grant.bytes_calls -> {call: {"bind": {arg: field}, "value": arg}}, at most 8 calls; anything else -> {}"""
    if not isinstance(v, dict) or len(v) > 8: return {}
    out = {}
    for c, s in v.items():
        if not (isinstance(c, str) and names.DOOR_CALL.fullmatch(c) and isinstance(s, dict) and set(s) == {"bind", "value"}): return {}
        b, a = s["bind"], s["value"]
        if not (isinstance(b, dict) and 1 <= len(b) <= 8 and all(isinstance(x, str) and reader.DOOR_ARG.fullmatch(x) and isinstance(f, str)
                and reader.DOOR_ARG.fullmatch(f) for x, f in b.items()) and isinstance(a, str) and reader.DOOR_ARG.fullmatch(a) and a not in b): return {}
        out[c] = {"bind": dict(b), "value": a}
    return out


def bytes_limits(v):
    """account.first_grant.bytes_limits over BYTES_LIMITS: whole numbers, each at least 1; the ceiling at most 512 MiB"""
    out = dict(BYTES_LIMITS)
    if isinstance(v, dict):
        for k, x in v.items():
            if k in out and isinstance(x, int) and not isinstance(x, bool) and x >= 1: out[k] = min(x, BYTES_LIMITS["ceiling"]) if k == "ceiling" else x
    return out


def bytes_door(h, m, conn, call, tid, value):
    """the bytes door (see above): every refusal answers before anything is sent on"""
    d = reader.door_settings()
    if bytes_refused(h, m, d, conn, call): return
    ds = calls.door_session(h)
    if not ds: return h.send(401, {"error": "sign in first"})
    me, spec, lim = ds[0], d["bytes_calls"][call], d["bytes_limits"]
    got = reader.node_owner(me, tid, d, want_body=True)
    if not got[0]:
        calls.record_refusal(me, got[1])
        return h.send(404, {"error": "not found"})
    if got[0] != me: return h.send(404, {"error": "not found"})          # owner-only: there is no shared reader
    args = bytes_args(got, spec, value)
    if args is None: return h.send(404, {"error": "not found"})
    rng = h.headers.get("Range")
    if rng is not None and not re.fullmatch(A_RANGE, rng): return h.send(416, {"error": "one byte range"})
    with BYTES_LK:
        mine, alln = BYTES_OPEN.get(me, 0), sum(BYTES_OPEN.values())
        if mine >= lim["per_person"] or alln >= lim["per_process"]:
            return h.send(429, {"error": "too many open reads", "limit": "per_person" if mine >= lim["per_person"] else "per_process"},
                          headers=[("Retry-After", "5")])
        BYTES_OPEN[me] = mine + 1
    try:
        st, r = broker.door_bytes(me, d["connection"], call, args, rng, d["automation"], d["broker"])
        if st != 200: return h.send(st, r)
        played(me, tid, call, value)
        bytes_pipe(h, r, lim)
    finally:
        with BYTES_LK:
            BYTES_OPEN[me] = BYTES_OPEN.get(me, 1) - 1
            if BYTES_OPEN[me] <= 0: BYTES_OPEN.pop(me, None)


A_RANGE = r"bytes=[0-9]{1,12}-([0-9]{1,12})?"


def played(me, tid, call, value):
    """one fact on the node for a person's first read of a value within PLAY_SECONDS (a seek back to the start inside that window
    is the same play); a failed write is not retried. -> True when a fact was written now"""
    k, now = (str(me), str(tid), call, value), time.monotonic()
    with BYTES_LK:
        if now - PLAYED.get(k, -PLAY_SECONDS) < PLAY_SECONDS: return False
        PLAYED[k] = now
        if len(PLAYED) > 10000: PLAYED.clear()
    try: batch.write(str(me), [{"op": "fact", "node": str(tid), "body": {"kind": "read", "door": "connections", "call": call}, "source": "connections"}])
    except Exception: return False
    return True


def bytes_refused(h, m, d, conn, call):
    """the refusals before the session is read; True when one was answered"""
    if not d or conn != d["connection"] or call not in d["bytes_calls"]: h.send(404, {"error": "no such path"})
    elif m != "GET": h.send(405, {"error": "GET only"}, headers=[("Allow", "GET")])
    elif int(h.headers.get("Content-Length") or 0): h.send(400, {"error": "no body"})
    elif h.headers.get("Authorization") is not None: h.send(403, {"error": "the browser session only, never a token"})
    elif h.headers.get("Sec-Fetch-Site") != "same-origin": h.send(403, {"error": "this site only"})
    elif h.headers.get("Sec-Fetch-Dest") not in ("audio", "video", "empty"): h.send(403, {"error": "a media element's fetch only"})
    else: return False
    return True


def bytes_args(got, spec, value):
    """the call's args from the node's own fields, plus the path's value; None when a field is not usable"""
    args = {}
    for a, f in spec["bind"].items():
        v = got[2].get(f) if isinstance(got[2], dict) else None
        if isinstance(v, bool) or not ((isinstance(v, int)) or (isinstance(v, str) and v)): return None
        args[a] = v
    args[spec["value"]] = int(value) if value.isdigit() and len(value) <= 15 else value
    return args


def bytes_pipe(h, r, lim):
    try:
        h.send_response(r.status)
        for k in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
            v = r.headers.get(k)
            if v: h.send_header(k, v)
        for k, v in (("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"), ("Content-Disposition", "inline"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = r.status
        sent, until = 0, time.monotonic() + lim["read_seconds"]
        while time.monotonic() < until:
            chunk = r.read(BYTES_CHUNK)
            if not chunk: break
            sent += len(chunk)
            if sent > lim["ceiling"]: break
            h.wfile.write(chunk)
    except (OSError, ValueError): pass
    finally:
        try: r.close()
        except Exception: pass
