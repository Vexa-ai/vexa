"""Hostile: one open transaction cannot hold the stream back past the bounds (core/sql/20-tx-bounds.sql,
core/api/request/time_bound.py TX_MAX_S). Run against a stand whose brain-api has BRAIN_TX_MAX_S=<bound> (set TX_MAX_S to the same here):
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. BRAIN_APP_DSN=.. TX_MAX_S=5 .venv/bin/python core/tests/api/request/test_open_transaction.py
Each case: an attacker transaction takes an xid and stays open; a newer fact is written; we time how long until the stream
delivers it. Known limit (Postgres 16, no transaction_timeout): a DIRECT core_app client running back-to-back short statements
is not bounded; that case is measured and printed, not passed."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys, threading, time, uuid
from urllib.parse import urlencode
import psycopg

C = client.Checks()
APP = os.environ.get("BRAIN_APP_DSN") or sys.exit("set BRAIN_APP_DSN to your own stand (no default)")
B = float(os.environ.get("TX_MAX_S", "30")); STMT, IDLE = 30.0, 5.0
pid = str(uuid.uuid4()); t = client.token(pid); assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": "txb"}}, tok=t)[0] == 201
N = client.call("POST", "/v1/node", {"body": {"kind": "TXB"}}, tok=t)[1]["id"]


def poll(cur, wait):
    q = {"wait": wait, "lim": 1000, "nodes": N}
    if cur: q["cursor"] = cur
    b = client.call("GET", "/v1/stream?" + urlencode(q), tok=t)[1]; return b["events"], b["cursor"]


def held(attack, tag):
    """start attack() in a thread once it holds an xid, write a newer fact, return seconds until the stream delivers it"""
    _, cur = poll(None, 0); ready = threading.Event(); res = {}
    def run():
        try: res["r"] = attack(ready)
        except Exception as e: res["r"] = "%s: %s" % (type(e).__name__, str(e).split("\n")[0][:120])
    th = threading.Thread(target=run); th.start(); ready.wait(10)
    t0 = time.monotonic(); client.call("POST", "/v1/fact", {"node": N, "body": {"newer": tag}, "source": "txb"}, tok=t)
    while time.monotonic() - t0 < 120:
        ev, cur = poll(cur, 5)
        if any(e["body"].get("newer") == tag for e in ev): break
    d = time.monotonic() - t0; th.join(); return round(d, 2), res.get("r")


def xid_conn():
    c = psycopg.connect(APP); c.execute("SELECT set_config('core.caller', %s, true)", (pid,))
    c.execute("INSERT INTO fact (node, body, source) VALUES (%s, '{\"attack\":1}', 'txb')", (N,)); return c


def idle(ready):                 # core_app: take an xid, then sit idle in the transaction
    c = xid_conn(); ready.set(); time.sleep(IDLE + 10)
    try: c.execute("SELECT 1"); return "survived"
    except Exception as e: return type(e).__name__
d, r = held(idle, "idle"); print("idle in transaction: held %.2f s (%s)" % (d, r))
C.add("core_app idle in a transaction holds the stream back at most the idle bound %gs (+1 s): %.2f s" % (IDLE, d), d <= IDLE + 1 and r != "survived", r)


def long_stmt(ready):            # core_app: take an xid, then one long statement
    c = xid_conn(); ready.set()
    try: c.execute("SELECT pg_sleep(%s)", (STMT + 15,)); return "survived"
    except Exception as e: return type(e).__name__
d, r = held(long_stmt, "stmt"); print("one long statement: held %.2f s (%s)" % (d, r))
C.add("core_app one long statement holds the stream back at most the statement bound %gs (+1 s): %.2f s" % (STMT, d), d <= STMT + 1 and r != "survived", r)


def big_batch(ready):            # API caller: a batch large enough to run past TX_MAX_S
    threading.Timer(1.0, ready.set).start(); n = int(max(B, 1) * 2500); a = time.monotonic()   # newer fact once the batch runs
    st, b = client.call("POST", "/v1/batch", {"ops": [{"op": "fact", "node": N, "body": {"k": k}, "source": "txb"} for k in range(n)]}, tok=t)
    return (st, round(time.monotonic() - a, 2), (b.get("error") or "")[:60] if isinstance(b, dict) else b)
d, r = held(big_batch, "batch"); print("API batch past the bound: held %.2f s (%s)" % (d, r))
C.add("API caller: a batch past the bound %gs is cut (503) and holds the stream back at most the bound (+1.5 s): %.2f s" % (B, d), 0.5 < d <= B + 1.5 and r[0] == 503, r)


def chain(ready):                # KNOWN LIMIT: core_app direct, back-to-back short statements; not bounded on Postgres 16
    c = xid_conn(); ready.set(); a = time.monotonic()
    while time.monotonic() - a < 3 * IDLE: c.execute("SELECT pg_sleep(0.5)")
    c.commit(); return "ran %.0f s" % (time.monotonic() - a)
d, r = held(chain, "chain"); print("KNOWN LIMIT (Postgres 16): a direct core_app transaction of short statements held the stream %.2f s (%s)" % (d, r))

C.done("txbound")
