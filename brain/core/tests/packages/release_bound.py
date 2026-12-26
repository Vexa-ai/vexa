"""How long a release of packages may take, and what waits meanwhile (api/request/time_bound.py, api/records/releases.py). A release is made
slow by a pause after its records are written, inside a look too, with every lock of it held. About five minutes.
  1 a look and a write of 40 s are answered; the write is whole
  2 one past its bound (time_bound.RELEASE_MAX_S) is ended there and leaves nothing
  3 an ordinary request is still ended at 30, also right after a release on the same thread, and one statement of core_app too
  4 a second release beside the first is refused at once; so is one by a caller who is no operator
  5 four clients beside the write: how long each waited, and that a write refused with "retry" is there after its retry;
    a step of an automation beside them tries again by itself, so its run hears of no refusal"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import batch
from core.api.records import keys as records_keys
from core.api.records import releases
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.request import time_bound
from core.api.request import transaction
from core.api.runs import steps
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, threading, time

from psycopg_pool import ConnectionPool
from lib import *

C = Checks(); J = json.dumps; DB = "core_release_bound"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
ANA, BEN = (w.person(9962 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("Ana", "Ben")))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=2, max_size=10, open=True, kwargs={"prepare_threshold": 0}); records_keys.OPERATOR = OP

args = w.one("SELECT pg_get_function_identity_arguments('core_release_do'::regproc)"); back = w.one("SELECT pg_get_function_result('core_release_do'::regproc)")
n = w.one("SELECT pronargs FROM pg_proc WHERE oid = 'core_release_do'::regproc")
w.su.execute("SET ROLE core_owner; CREATE TABLE pause (s float); INSERT INTO pause VALUES (0); ALTER FUNCTION core_release_do(%s) RENAME TO core_release_do_it" % args)
w.su.execute("CREATE FUNCTION core_release_do(%s) RETURNS %s LANGUAGE plpgsql AS $$ BEGIN PERFORM public.core_release_do_it(%s); PERFORM pg_sleep(s) FROM public.pause; %s END $$; RESET ROLE"
             % (args, back, ", ".join("$%d" % (i + 1) for i in range(n)), "" if back == "void" else "RETURN NULL;"))
pause = lambda s: w.su.execute("UPDATE pause SET s = %s", (s,))


def release(v):
    s = "setup:Notes:%d" % v
    return [{"package": "Notes", "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": s, "body": {"kind": "Setup", "name": "Notes", "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]}] + [
        {"key": "notes:%d" % i, "body": {"kind": "Page", "name": "note %d" % i, "v": v}, "links": [{"kind": "in", "dst_key": s}]} for i in range(5)]}]


def timed(run, *a, **k):
    """(seconds, the answer or its (status, reason)), as a request that arrives now"""
    context.AGENT.t0 = t = time.monotonic()
    try: out = run(*a, **k)
    except errors.Fail as f: out = (f.status, f.extra.get("reason"))
    except psycopg.Error as e: f = errors.db_fail(e, OP); out = (f.status, f.extra.get("reason"))
    context.AGENT.t0 = None
    return time.monotonic() - t, out


def apply(v, dry=False, me=OP): return timed(releases.apply, me, {"releases": release(v), **({} if dry else {"only": ["new", "changed", "gone", "gains", "loses"]})}, None, dry)
def standing(): return w.one("SELECT string_agg(body->>'v', '' ORDER BY body->>'name') FROM (SELECT body::jsonb AS body FROM node WHERE body LIKE '%%\"Page\"%%') p WHERE body->>'name' LIKE 'note %%'")
def rows(): return w.su.execute("SELECT (SELECT count(*) FROM node), (SELECT count(*) FROM link), (SELECT count(*) FROM fact), (SELECT count(*) FROM search_idx)").fetchone()
def sleep(s):
    with transaction.tx(ANA) as c: return c.execute("SELECT pg_sleep(%s)", (s,)).fetchall()


class Beside:
    """clients that ask again and again until stopped: each call's seconds and refusals; a refused write is sent again until it is taken"""
    def __init__(s, **jobs):
        s.on, s.took, s.refused, s.wrote = True, {n: [] for n in jobs}, {n: {} for n in jobs}, {n: 0 for n in jobs}
        s.threads = [threading.Thread(target=s.run, args=j) for j in jobs.items()]; [t.start() for t in s.threads]
    def run(s, name, job):
        context.AGENT.v = None; i = 0
        while s.on:
            i += 1
            while True:
                took, out = timed(job, i); s.took[name].append(took)
                if not isinstance(out, tuple): break
                s.refused[name][out] = s.refused[name].get(out, 0) + 1
                if out[0] != 503: raise RuntimeError("%s: %s" % (name, out))
                time.sleep(0.2)
            s.wrote[name] = i; time.sleep(0.1)
    def stop(s): s.on = False; [t.join() for t in s.threads]
    def said(s): return {n: "%d calls, longest %.2f s, refused %s" % (len(t), max(t), {r[1]: k for r, k in s.refused[n].items()}) for n, t in s.took.items()}


def clients():
    page = batch.write(ANA, [{"op": "node", "body": {"kind": "Page", "name": "hers"}}])[0]["id"]
    box = batch.write(BEN, [{"op": "node", "body": {"kind": "Collection", "name": "box"}}])[0]["id"]
    def save(i): return batch.write(ANA, [{"op": "edit", "id": page, "rev": i, "set": {"i": i}}])
    def file(i): return batch.write(BEN, [{"op": "node", "as": "x", "body": {"kind": "Filed", "i": i}}, {"op": "link", "src": "x", "dst": box, "kind": "in"}])
    def note(i): return batch.write(BEN, [{"op": "fact", "node": box, "body": {"kind": "note", "i": i}, "source": "test"}])
    def read(i): return [transaction._row(ANA, page)]
    def step(i):
        context.LOCAL.run_as, context.AGENT.t0 = BEN, None     # as on a runner's thread: an automation's run, and no request
        return steps.act(BEN, [{"op": "node", "as": "x", "body": {"kind": "Stepped", "i": i}}, {"op": "link", "src": "x", "dst": box, "kind": "in"}])
    return Beside(save=save, file=file, note=note, read=read, step=step), page, box


C.add("the database ends core_app's statement at 30 s by itself", w.app.execute("SHOW statement_timeout").fetchone()[0] == "30s")
took, out = apply(1); C.add("a release goes in", isinstance(out, dict) and standing() == "11111", standing())

pause(40); b, page, box = clients()
first = {}; t = threading.Thread(target=lambda: first.update(r=apply(2, dry=True))); t.start(); time.sleep(3)
second = apply(2, dry=True); stranger = apply(2, dry=True, me=ANA); slow = timed(sleep, 60); t.join(); b.stop()
print("beside a look of 40 s:", J(b.said()))
C.add("a look of 40 s is answered", 40 <= first["r"][0] < 50 and first["r"][1].get("dry_run") and first["r"][1]["changes"], first["r"][0])
C.add("...and nothing of it stays", standing() == "11111", standing())
C.add("a second release beside it is refused at once", second[1] == (503, "another_runs") and second[0] < 2, second)
C.add("so is one of a caller who is no operator", stranger[1][0] == 403 and stranger[0] < 2, stranger)
C.add("an ordinary request beside it ends at 30 s", slow[1] == (503, "bound") and 29 <= slow[0] < 32, slow)

b, page, box = clients(); time.sleep(1); took, out = apply(2); b.stop()
print("beside a write of 40 s:", J(b.said()))
C.add("a write of 40 s is answered, and whole", 40 <= took < 50 and isinstance(out, dict) and standing() == "22222", (took, standing()))
filed = w.one("SELECT count(*) FROM link WHERE dst = '%s' AND kind = 5" % box); saved = w.one("SELECT body::jsonb->>'i' FROM node WHERE id = '%s'" % page)
C.add("nothing a client saved, filed or noted beside it is lost", filed == b.wrote["file"] + b.wrote["step"] and int(saved) == b.wrote["save"]
      and w.one("SELECT count(*) FROM fact WHERE node = '%s' AND source = 'test'" % box) == b.wrote["note"], (filed, saved, b.wrote))
C.add("a step's filing was never refused, and waited for the release instead", not b.refused["step"] and max(b.took["step"]) > 30, b.said())
C.add("no client of its own waited past an ordinary request's 30 s", max(max(t) for n, t in b.took.items() if n != "step") < 31, b.said())
slow = timed(sleep, 60); C.add("the thread that ran a release has 30 s again", slow[1] == (503, "bound") and 29 <= slow[0] < 32, slow)

pause(time_bound.RELEASE_MAX_S + 30); before = rows(); took, out = apply(3)
C.add("a write past %g s is ended there" % time_bound.RELEASE_MAX_S, out == (503, "bound") and -1 <= took - time_bound.RELEASE_MAX_S < 3, (took, out))
C.add("...and leaves nothing: no record, link, fact or search entry", rows() == before and standing() == "22222", (before, rows(), standing()))
pause(0); took, out = apply(3); C.add("...and the next one goes in", isinstance(out, dict) and standing() == "33333", out)
C.add("nobody is left in the list of open transactions", not time_bound._open, len(time_bound._open))
finish("release_bound", C, "a release has a longer bound of its own, and what waits beside it is not lost")
