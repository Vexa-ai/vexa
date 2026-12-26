"""The live feed (connections/feed.py), offline: the broker's stream is a stand-in that sends the lines of one transcript above the
mark it is asked for, then stays open until the test lets it end. One line for each check; exit 1 on any failure."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import feed
from core.tests import client
import io, json, threading, time

C = client.Checks()
MARKS = list(range(1, 1101))           # the transcript: one line for each mark, more than the feed keeps at once (FEED_KEEP)
OPENED = []                             # the marks each upstream call was opened with


class Upstream:
    """a broker stream: the lines above `after`, then open until `gate` is set or the reader side closes it"""
    def __init__(s, after, gate):
        s.after, s.gate, s.closed = after, gate, threading.Event()

    def __iter__(s):
        for m in MARKS:
            if m > (s.after or 0): yield json.dumps({"mark": m, "line": "line %d" % m}).encode()
        while not (s.gate.is_set() or s.closed.is_set()): time.sleep(0.01)

    def close(s): s.closed.set()


GATE = threading.Event()


def door_stream(owner, connection, call, args, automation, broker_id, after=None):
    OPENED.append(after); return 200, Upstream(after, GATE)


broker.door_stream = door_stream
feed.feed_right = lambda *a: True
feed.FEED_RECHECK_S = 0.05


class Out(io.BytesIO):
    def __init__(s, fail=False): super().__init__(); s.fail = fail
    def write(s, b):
        if s.fail: raise OSError("the reader went away")
        return super().write(b)


class H:
    """the handler of one reader's request"""
    def __init__(s, fail=False): s.wfile, s.sent = Out(fail), []
    def send_response(s, st): s.status = st
    def send_header(s, k, v): pass
    def end_headers(s): pass
    def send(s, st, r): s.sent.append((st, r))
    def marks(s): return [json.loads(x)["mark"] for x in s.wfile.getvalue().splitlines()]


D = {"connection": "conn-a", "automation": "a", "broker": "b"}


def join(h, after, call="live"):
    t = threading.Thread(target=feed.feed_join, args=(h, "me", "me", "tid", D, call, {"m": 1}, after), daemon=True); t.start(); return t


def until(f, s=5.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if f(): return True
        time.sleep(0.01)
    return False


# 1. a second reader who joins with an earlier mark than the first gets every line between the two marks
a, b = H(), H()
ta = join(a, 1000)
until(lambda: a.marks()[-1:] == [1100])
tb = join(b, 10)
until(lambda: b.marks()[-1:] == [1100])
GATE.set(); ta.join(5); tb.join(5)
C.add("the first reader gets the lines after its own mark", a.marks() == list(range(1001, 1101)), a.marks()[:3])
C.add("a reader joining with an earlier mark gets the lines from its own mark on, more than the feed keeps at once, none missing",
      b.marks() == list(range(11, 1101)), (b.marks()[:3], len(b.marks())))
C.add("the earlier reader was given an upstream call of its own, from its own mark", OPENED == [1000, 10], OPENED)

# 1b. a reader with no mark reads from the start, as the upstream does: it does not join a feed opened at a mark
GATE.clear(); OPENED.clear(); feed.FEEDS.clear()
a, b = H(), H()
ta = join(a, 300, "fresh")
until(lambda: a.marks()[-1:] == [1100])
tb = join(b, None, "fresh")
until(lambda: b.marks()[-1:] == [1100])
GATE.set(); ta.join(5); tb.join(5)
C.add("a reader with no mark gets every line from the start, by an upstream call of its own", b.marks() == MARKS and OPENED == [300, None],
      (OPENED, b.marks()[:3], len(b.marks())))

# 2. a reader joining with a later mark than the feed's start still shares the one upstream call
GATE.clear(); OPENED.clear(); feed.FEEDS.clear()
a, b = H(), H()
ta = join(a, 10, "share")
until(lambda: a.marks()[-1:] == [1100])
tb = join(b, 900, "share")
until(lambda: b.marks()[-1:] == [1100])
GATE.set(); ta.join(5); tb.join(5)
C.add("a reader with a later mark joins the open feed: one upstream call", OPENED == [10] and b.marks() == list(range(901, 1101)),
      (OPENED, b.marks()[:3]))
C.add("every feed is gone when its readers have left", until(lambda: not feed.FEEDS), feed.FEEDS)

# 3. a reader who joins in the moment the last reader leaves gets a live feed, not one whose upstream is being closed
GATE.clear(); OPENED.clear(); feed.FEEDS.clear()
JOINED, end = [], feed.Feed.end
def end_with_a_join(s):
    if not JOINED: JOINED.append(feed.feed_get(s.key, "me", D, "race", {"m": 1}, None, object())[0])   # the join lands between the leave and the close
    end(s)
feed.Feed.end = end_with_a_join
gone = H(fail=True)
tg = join(gone, None, "race"); tg.join(5)
feed.Feed.end = end
C.add("a reader joining as the last one leaves gets a feed of its own, not the ending one",
      JOINED and JOINED[0] is not None and not JOINED[0].resp.closed.is_set() and OPENED == [None, None], (OPENED, JOINED))
GATE.set()

# 4. a reader who joins in the moment the upstream itself ends gets a live feed, not the one that is over
GATE.clear(); OPENED.clear(); feed.FEEDS.clear()
JOINED.clear()
JOINING = [False]
def end_after_over(s):   # once: the feed the join opens may itself end before the join returns
    if s.over and not JOINED and not JOINING[0]: JOINING[0] = True; JOINED.append(feed.feed_get(s.key, "me", D, "over", {"m": 1}, 1100, object())[0])   # between over and the close
    end(s)
feed.Feed.end = end_after_over
tok = object()
first = feed.feed_get(("conn-a", "me", "over", json.dumps({"m": 1}, sort_keys=True, separators=(",", ":"))), "me", D, "over", {"m": 1}, None, tok)[0]
first.done(tok)                                                        # its one reader needs no line: the feed keeps what it keeps
until(lambda: len(first.lines) == 500)
GATE.set(); until(lambda: JOINED)
feed.Feed.end = end
C.add("a reader joining as the upstream ends gets a feed of its own, not the one that is over",
      JOINED and JOINED[0] is not None and JOINED[0] is not first and OPENED == [None, 1100], (OPENED, JOINED, first))

# 5. a reader that stops reading holds the feed's lines at most FEED_LAG_S: then it is cut off, and the feed reads on for the others
GATE.clear(); OPENED.clear(); feed.FEEDS.clear(); feed.FEED_LAG_S = 0.2
stuck = object()                                                       # counted in at mark 0, and never reads a line
f5 = feed.feed_get(("conn-a", "me", "stall", json.dumps({"m": 1}, sort_keys=True, separators=(",", ":"))), "me", D, "stall", {"m": 1}, None, stuck)[0]
C.add("a stalled reader is cut off after FEED_LAG_S, and the feed reads every line on",
      until(lambda: f5.lines and f5.lines[-1][0] == 1100) and stuck in f5.cut and stuck not in f5.need, (f5.lines[-1:], len(f5.cut)))
GATE.set()

# 6. a reader that stops reading does not hold back a reader that keeps up: it is cut off at once, not after FEED_LAG_S
GATE.clear(); OPENED.clear(); feed.FEEDS.clear(); feed.FEED_LAG_S = 60.0
stuck = object()
f6 = feed.feed_get(("conn-a", "me", "two", json.dumps({"m": 1}, sort_keys=True, separators=(",", ":"))), "me", D, "two", {"m": 1}, None, stuck)[0]
until(lambda: len(f6.lines) > feed.FEED_KEEP)
live = H(); tl = join(live, None, "two")
C.add("a reader that keeps up gets every line while another has stopped reading, and the stopped one is cut off",
      until(lambda: live.marks()[-1:] == [1100], 3.0) and stuck in f6.cut and OPENED == [None], (live.marks()[-1:], len(f6.cut), OPENED))
GATE.set(); tl.join(5)

# 7. a reader that is slow but still reading is not cut off at once: only one whose mark has stopped is
GATE.clear(); OPENED.clear(); feed.FEEDS.clear(); feed.FEED_LAG_S = 60.0
slow = object()
f7 = feed.feed_get(("conn-a", "me", "slow", json.dumps({"m": 1}, sort_keys=True, separators=(",", ":"))), "me", D, "slow", {"m": 1}, None, slow)[0]
until(lambda: len(f7.lines) > feed.FEED_KEEP)
fast = H(); tf = join(fast, None, "slow")
def reads_on():
    for m in range(1, 60):
        if slow in f7.cut: return
        f7.done(slow, m); time.sleep(0.01)
tr = threading.Thread(target=reads_on, daemon=True); tr.start(); tr.join(5)
C.add("a slow reader whose mark moves is kept while another keeps up", slow not in f7.cut, len(f7.cut))
f7.done(slow); GATE.set(); tf.join(5)

C.done("test_feed")
