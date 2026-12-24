"""A person's own service, reached through the broker: a declared call, a stream or bytes, inside its limits."""

import json
import re
import threading
import time

from core.api.connections import broker
from core.api.connections import bytes as connections_bytes
from core.api.connections import calls
from core.api.connections import grants
from core.api.connections import names
from core.api.connections import reader
from core.api.request import errors
from core.api.request import time_bound

# ---- the owner's relay doors: a caller's own words from a Connection, passed through and never stored --
# GET /api/connections/<connection>/stream/<call>/<value>/...   text/event-stream: each line of the far side's socket as one event,
#                                                               unchanged (data:), its mark as the event id (Last-Event-ID resumes)
# GET /api/connections/<connection>/call/<call>/<value>/...     one answer (broker.v1 request with relay: the broker keeps no copy)
# GET /api/connections/<connection>/bytes/<call>/<value>/...    the bytes as they arrive; one Range passed through, the far side's
#                                                               Content-Range and status (206) passed back
# The caller is the owner: the browser's own session (the allow-list's or an open person's, who has their own Grant), never a
# token, this site only (Sec-Fetch-Site same-origin), no node bound. The caller's own Grant on the connection is found and checked
# by broker.door_grant (grants.grant_problem, an ended Grant included) before anything is sent; the broker holds the
# key and allows only the calls its pin lists as relay calls on the pinned host. The values are the call's args in the order the
# settings name (account.first_grant.own_calls: {call: {door: stream|call|bytes, args: [names]}}, at most 8). Nothing is written:
# no node, no fact, no line with a value or a word. Limits (account.first_grant.own_limits over OWN_LIMITS): open streams, calls and
# reads per person and per process, the seconds one stream or read may last.
OWN_PATH = re.compile(r"/api/connections/(%s)/(stream|call|bytes)/(%s)((?:/[A-Za-z0-9_-]{1,128}){1,8})" % (names.CONNECTION, names.DOOR_CALL.pattern))
OWN_MEDIA = re.compile(r"(audio|video)/[a-z0-9][a-z0-9.+-]{0,63}")   # the bytes door's Content-Type: a media type, else octet-stream
OWN_LIMITS = {"streams_per_person": 4, "calls_per_person": 4, "bytes_per_person": 2, "per_process": 64,
              "stream_seconds": 14400, "read_seconds": 600, "ceiling": 536870912}
OWN_OPEN, OWN_LK = {}, threading.Lock()  # type: ignore[var-annotated]
OWN_RECHECK_S = 15.0


def own_calls(v):
    """account.first_grant.own_calls -> {call: {"door": stream|call|bytes, "args": [names]}}, at most 8; anything malformed -> {}"""
    if not isinstance(v, dict) or len(v) > 8: return {}
    out = {}
    for c, s in v.items():
        if not (isinstance(c, str) and names.DOOR_CALL.fullmatch(c) and isinstance(s, dict) and set(s) == {"door", "args"}
                and s["door"] in ("stream", "call", "bytes") and isinstance(s["args"], list) and 1 <= len(s["args"]) <= 8
                and all(isinstance(a, str) and reader.DOOR_ARG.fullmatch(a) for a in s["args"]) and len(set(s["args"])) == len(s["args"])): return {}
        out[c] = {"door": s["door"], "args": list(s["args"])}
    return out


def own_limits(v):
    """account.first_grant.own_limits over OWN_LIMITS: whole numbers, each at least 1; the ceiling at most 512 MiB"""
    out = dict(OWN_LIMITS)
    if isinstance(v, dict):
        for k, x in v.items():
            if k in out and isinstance(x, int) and not isinstance(x, bool) and x >= 1: out[k] = min(x, OWN_LIMITS["ceiling"]) if k == "ceiling" else x
    return out


def own_settings():
    """first_grant plus its own_calls and own_limits, or None (the doors answer "no such path"). Declarations that could not be read now
    raise (503): read first, so first_grant reads the same ones."""
    v = calls.declared_now().get("account.first_grant") or {}
    d = grants.first_grant()
    if not d: return None
    return dict(d, own_calls=own_calls(v.get("own_calls")), own_limits=own_limits(v.get("own_limits")))


def own_slot(me, kind, lim):
    """one open stream, call or read for the person -> None, or the limit it would pass"""
    per = {"stream": "streams_per_person", "call": "calls_per_person", "bytes": "bytes_per_person"}[kind]
    with OWN_LK:
        mine, alln = OWN_OPEN.get((me, kind), 0), sum(OWN_OPEN.values())
        if mine >= lim[per]: return per
        if alln >= lim["per_process"]: return "per_process"
        OWN_OPEN[(me, kind)] = mine + 1
    return None


def own_free(me, kind):
    with OWN_LK:
        n = OWN_OPEN.get((me, kind), 1) - 1
        if n <= 0: OWN_OPEN.pop((me, kind), None)
        else: OWN_OPEN[(me, kind)] = n


def own_door(h, m, conn, kind, call, values):
    """the owner's relay doors (see above): every refusal answers before anything is sent on"""
    d = own_settings()
    spec = d["own_calls"].get(call) if d and conn == d["connection"] else None
    if not spec or spec["door"] != kind: return h.send(404, {"error": "no such path"})
    vals = values.split("/")[1:]
    if len(vals) != len(spec["args"]): return h.send(404, {"error": "no such path"})
    if m != "GET": return h.send(405, {"error": "GET only"}, headers=[("Allow", "GET")])
    if int(h.headers.get("Content-Length") or 0): return h.send(400, {"error": "no body"})
    if h.headers.get("Authorization") is not None: return h.send(403, {"error": "the browser session only, never a token"})
    if h.headers.get("Sec-Fetch-Site") != "same-origin": return h.send(403, {"error": "this site only"})
    if h.headers.get("Sec-Fetch-Dest") not in ("empty", "audio", "video"): return h.send(403, {"error": "a page's fetch only"})
    ds = calls.door_session(h)
    if not ds: return h.send(401, {"error": "sign in first"})
    me, lim, args = ds[0], d["own_limits"], dict(zip(spec["args"], vals, strict=False))
    rng = h.headers.get("Range") if kind == "bytes" else None
    if rng is not None and not re.fullmatch(connections_bytes.A_RANGE, rng): return h.send(416, {"error": "one byte range"})
    full = own_slot(me, kind, lim)
    if full: return h.send(429, {"error": "too many open", "limit": full}, headers=[("Retry-After", "5")])
    try:
        if kind == "call":
            st, a = broker.door_request(me, d["connection"], call, args, d["automation"], d["broker"], relay=True)
            return h.send(st, a, headers=[("Cache-Control", "private, no-store")])
        if kind == "bytes": return own_bytes(h, me, d, call, args, rng, lim)
        return own_stream(h, me, d, call, args, lim)
    finally: own_free(me, kind)


def own_bytes(h, me, d, call, args, rng, lim):
    st, r = broker.door_bytes(me, d["connection"], call, args, rng, d["automation"], d["broker"])
    if st != 200: return h.send(st, r, headers=[("Cache-Control", "private, no-store")])
    try:
        h.send_response(r.status)
        ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()   # media only: the far side never serves a page here
        h.send_header("Content-Type", ct if OWN_MEDIA.fullmatch(ct) else "application/octet-stream")
        for k in ("Content-Length", "Content-Range", "Accept-Ranges"):
            v = r.headers.get(k)
            if v: h.send_header(k, v)
        for k, v in (("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"), ("Content-Disposition", "inline"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = r.status
        sent, until = 0, time.monotonic() + lim["read_seconds"]
        while time.monotonic() < until:
            chunk = r.read(connections_bytes.BYTES_CHUNK)
            if not chunk: break
            sent += len(chunk)
            if sent > lim["ceiling"]: break
            h.wfile.write(chunk)
    except (OSError, ValueError): pass
    finally:
        try: r.close()
        except Exception: pass


def own_stream(h, me, d, call, args, lim):
    """the far side's lines as server-sent events: each line unchanged (one data: field per line of it), its mark as the id; the
    caller's Grant is checked again every OWN_RECHECK_S and the stream ends when it no longer holds, or after stream_seconds"""
    last = h.headers.get("Last-Event-ID")
    after = int(last) if isinstance(last, str) and last.isdigit() and len(last) <= 15 else None
    st, r = broker.door_stream(me, d["connection"], call, args, d["automation"], d["broker"], after)
    if st != 200: return h.send(st, r, headers=[("Cache-Control", "private, no-store")])
    try:
        h.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("X-Accel-Buffering", "no"), ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = 200
        time_bound.long_lived(); time_bound.unheld(h)
        until, checked = time.monotonic() + lim["stream_seconds"], time.monotonic()
        for raw in r:
            if time.monotonic() >= until: break
            try: x = json.loads(raw)
            except ValueError: continue
            if not (isinstance(x, dict) and isinstance(x.get("mark"), int) and isinstance(x.get("line"), str)): continue
            ev = "id: %d\n" % x["mark"] + "".join("data: %s\n" % part for part in x["line"].split("\n")) + "\n"
            h.wfile.write(ev.encode()); h.wfile.flush()
            if time.monotonic() - checked >= OWN_RECHECK_S:
                checked = time.monotonic()
                try: ended = broker.door_grant(me, d["connection"], d["automation"], d["broker"], call)[1]
                except errors.Fail: ended = True   # not read now: taken as gone, inside the open answer
                if ended: break   # the Grant ended: so does the stream
    except (OSError, ValueError): pass
    finally:
        try: r.close()
        except Exception: pass
