"""One open feed per connection and node: the first reader opens it at the broker, later readers join it."""

import json
import threading
import time

from core.api.connections import broker
from core.api.connections import reader
from core.api.request import errors
from core.api.request import time_bound

FEED_RECHECK_S, FEED_KEEP = 15.0, 500
FEED_LAG_S = 60.0   # how long the feed holds its lines for readers that have all fallen behind; then those behind are cut off


FEEDS, FEEDS_LK = {}, threading.Lock()  # type: ignore[var-annotated]


class Feed:
    """one upstream stream call for (connection, owner, call, args) in this process; readers join it"""
    def __init__(s, key, resp, after=None, slot=None):
        s.key, s.resp, s.lines, s.readers, s.cv, s.over = key, resp, [], 0, threading.Condition(), False
        s.kept_from = mark_of(after)   # every line above this mark is kept; the upstream reads no mark as 0
        s.need = {}                    # each reader -> the last mark it has; a line a reader still needs is not dropped
        s.cut = set()                  # readers that fell behind for FEED_LAG_S: their answer ends, and a new read with their mark opens its own
        if slot is not None: s.need[slot] = mark_of(after)
        threading.Thread(target=s.pump, daemon=True, name="feed").start()

    def take(s, slot, after):
        """count in a reader whose lines start after `after`: True when every one of them is here, else False and it is not counted"""
        with s.cv:
            if s.over or mark_of(after) < s.kept_from: return False
            s.need[slot] = mark_of(after); return True

    def done(s, slot, mark=None):
        """the reader has every line up to `mark`; with no mark, it has left"""
        with s.cv:
            if mark is None: s.need.pop(slot, None)
            else: s.need[slot] = mark
            s.cv.notify_all()

    def pump(s):
        try:
            for raw in s.resp:
                try: x = json.loads(raw)
                except ValueError: continue
                if not (isinstance(x, dict) and isinstance(x.get("mark"), int) and isinstance(x.get("line"), str)): continue
                with s.cv:
                    s.lines.append((x["mark"], x["line"])); s.cv.notify_all()
                    until = time.monotonic() + FEED_LAG_S
                    # A reader behind keeps the lines it still needs while every reader is behind (catching up from a mark), at most
                    # FEED_LAG_S; once one reader has every line but the newest, it waits for no one, and those behind are cut off at once.
                    while len(s.lines) > FEED_KEEP and any(m < s.lines[0][0] for m in s.need.values()):
                        left = until - time.monotonic()
                        if left <= 0 or any(m >= s.lines[-2][0] for m in s.need.values()):
                            for k in [k for k, m in s.need.items() if m < s.lines[0][0]]: del s.need[k]; s.cut.add(k)
                            break
                        s.cv.wait(min(left, FEED_RECHECK_S))
                    while len(s.lines) > FEED_KEEP: s.kept_from = s.lines.pop(0)[0]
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
    slot = object()
    f, st, r = feed_get(key, owner, d, call, args, after, slot)
    if f is None: return h.send(st, r)
    mark = mark_of(after)
    try:
        h.send_response(200)
        for k, v in (("Content-Type", "application/x-ndjson"), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Connection", "close")): h.send_header(k, v)
        h.end_headers(); h.close_connection = True; h._status = 200
        time_bound.long_lived(); time_bound.unheld(h)   # open for minutes: each recheck keeps its own time bound, and a rollout does not wait for this answer
        checked = time.monotonic()
        while True:
            with f.cv:
                if slot in f.cut: break   # fell behind: its next read, with its mark, opens an upstream of its own
                new = [x for x in f.lines if x[0] > mark]
                if not new and not f.over: f.cv.wait(FEED_RECHECK_S); new = [x for x in f.lines if x[0] > mark]
                over = f.over
            for mk, line in new:
                h.wfile.write(json.dumps({"mark": mk, "line": line}, separators=(",", ":")).encode() + b"\n"); mark = mk
            if new: h.wfile.flush(); f.done(slot, mark)
            if over and not new: break
            if time.monotonic() - checked >= FEED_RECHECK_S:
                checked = time.monotonic()
                try: right = feed_right(me, tid, d, owner, call, args)
                except errors.Fail: right = False   # not read now: the reader is dropped inside the open answer
                if not right: break   # the reader's right ended, or the node now binds other args: dropped
    except (OSError, ValueError): pass
    finally:
        f.done(slot)
        with FEEDS_LK:
            f.readers -= 1
            last = f.readers <= 0
            if last and FEEDS.get(f.key) is f: del FEEDS[f.key]   # under the same lock: a reader coming now opens a new feed
        if last: f.end()


def mark_of(after):
    """the mark a reader's lines start after: no mark is 0, as the upstream reads it"""
    return after if isinstance(after, int) and not isinstance(after, bool) and after >= 0 else 0


def feed_get(key, owner, d, call, args, after, slot=None):
    """the feed for key with this reader counted -> (feed, None, None), or (None, status, answer) when the upstream refused. A reader
    whose mark lies below what the open feed keeps gets an upstream call of its own, which is not entered in FEEDS"""
    with FEEDS_LK:
        f = FEEDS.get(key)
        if f and f.take(slot, after): f.readers += 1
        else: f = None
    if not f:
        st, r = broker.door_stream(owner, d["connection"], call, args, d["automation"], d["broker"], after)
        if st != 200: return None, st, r
        with FEEDS_LK:
            f = FEEDS.get(key)
            if f and f.take(slot, after): f.readers += 1; r.close()
            else:
                mine = Feed(key, r, after, slot); mine.readers = 1
                if not f: FEEDS[key] = mine
                f = mine
    return f, None, None


def feed_right(me, tid, d, owner, call, args):
    """False when the reader's right ended or the node now binds other args"""
    now_ = reader.node_owner(me, tid, d, want_body=True)
    if now_[0] != owner: return False
    return not (owner != me and reader.reader_args(now_[2], d["reader_calls"][call], args) != args)
