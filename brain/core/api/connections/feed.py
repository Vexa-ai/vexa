"""One open feed per connection and node: the first reader opens it at the broker, later readers join it."""

import json
import threading
import time

from core.api.connections import broker
from core.api.connections import reader
from core.api.request import errors
from core.api.request import time_bound

FEED_RECHECK_S, FEED_KEEP = 15.0, 500


FEEDS, FEEDS_LK = {}, threading.Lock()  # type: ignore[var-annotated]


class Feed:
    """one upstream stream call for (connection, owner, call, args) in this process; readers join it"""
    def __init__(s, key, resp):
        s.key, s.resp, s.lines, s.readers, s.cv, s.over = key, resp, [], 0, threading.Condition(), False
        threading.Thread(target=s.pump, daemon=True, name="feed").start()

    def pump(s):
        try:
            for raw in s.resp:
                try: x = json.loads(raw)
                except ValueError: continue
                if not (isinstance(x, dict) and isinstance(x.get("mark"), int) and isinstance(x.get("line"), str)): continue
                with s.cv:
                    s.lines.append((x["mark"], x["line"])); del s.lines[:-FEED_KEEP]; s.cv.notify_all()
        except Exception: pass
        finally:
            with s.cv: s.over = True; s.cv.notify_all()
            s.end()

    def end(s):
        with FEEDS_LK:
            if FEEDS.get(s.key) is s: del FEEDS[s.key]
        try: s.resp.close()
        except Exception: pass


def feed_join(h, me, owner, tid, d, call, args, after):
    """a reader joins the feed (one upstream for each connection, owner, call and args in this process), as a held answer of
    application/x-ndjson lines {mark, line}; its right to the node is asked again every FEED_RECHECK_S; a reader whose right
    ended is dropped; the last reader leaving ends the upstream call."""
    key = (d["connection"], owner, call, json.dumps(args, sort_keys=True, separators=(",", ":")))
    f, st, r = feed_get(key, owner, d, call, args, after)
    if f is None: return h.send(st, r)
    mark = after if isinstance(after, int) else -1
    try:
        h.send_response(200)
        for k, v in (("Content-Type", "application/x-ndjson"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = 200
        time_bound.long_lived(); time_bound.unheld(h)   # open for minutes: each recheck keeps its own time bound, and a rollout does not wait for this answer
        checked = time.monotonic()
        while True:
            with f.cv:
                new = [x for x in f.lines if x[0] > mark]
                if not new and not f.over: f.cv.wait(FEED_RECHECK_S); new = [x for x in f.lines if x[0] > mark]
                over = f.over
            for mk, line in new:
                h.wfile.write(json.dumps({"mark": mk, "line": line}, separators=(",", ":")).encode() + b"\n"); mark = mk
            if new: h.wfile.flush()
            if over and not new: break
            if time.monotonic() - checked >= FEED_RECHECK_S:
                checked = time.monotonic()
                try: right = feed_right(me, tid, d, owner, call, args)
                except errors.Fail: right = False   # not read now: the reader is dropped inside the open answer
                if not right: break   # the reader's right ended, or the node now binds other args: dropped
    except (OSError, ValueError): pass
    finally:
        with FEEDS_LK:
            f.readers -= 1
            last = f.readers <= 0
        if last: f.end()


def feed_get(key, owner, d, call, args, after):
    """the feed for key with this reader counted -> (feed, None, None), or (None, status, answer) when the upstream refused"""
    with FEEDS_LK:
        f = FEEDS.get(key)
        if f: f.readers += 1
    if not f:
        st, r = broker.door_stream(owner, d["connection"], call, args, d["automation"], d["broker"], after)
        if st != 200: return None, st, r
        with FEEDS_LK:
            f = FEEDS.get(key)
            if f: f.readers += 1; r.close()
            else: f = FEEDS[key] = Feed(key, r); f.readers = 1
    return f, None, None


def feed_right(me, tid, d, owner, call, args):
    """False when the reader's right ended or the node now binds other args"""
    now_ = reader.node_owner(me, tid, d, want_body=True)
    if now_[0] != owner: return False
    return not (owner != me and reader.reader_args(now_[2], d["reader_calls"][call], args) != args)
