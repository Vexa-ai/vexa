"""The batched gate (core/api/records/grouped_writes.py) over HTTP, against a running stand.
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/records/test_grouped_writes.py
  BRAIN_SU_DSN (required: your own stand's superuser) reads the counter, the rebuild and the facts' transaction ids.
  BENCH=1 [SECONDS=10]: only the A13 timing shapes (64 callers over 1,000 accounts; all 64 on one account) -> JSON on stdout.
  CRASH=<docker container>: after a burst, kill -9 the database's postmaster in that container and, once it is back, check that
    every acknowledged usage fact is there (run against a stand with synchronous_commit on)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, subprocess, sys, threading, time, uuid
import multiprocessing as mp
import psycopg

SU = os.environ.get("BRAIN_SU_DSN") or sys.exit("set BRAIN_SU_DSN to your own stand (no default)")
OPR = client.call("GET", "/v1/health")[1]["operator"]
USE = lambda n, a: {"node": n, "body": {"meter": "bot", "use": a}, "source": "meter"}
pct = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(p * len(xs)))] * 1000 if xs else None


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid, 7200)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def account(tok, lim):
    st, r = client.call("POST", "/v1/node", {"body": {"kind": "Account"}}, tok=tok); assert st == 201, r
    if lim is not None:   # a meter limit is the operator's (R4, step 15): the owner lets the operator change it, the operator sets it
        assert client.call("POST", "/v1/link", {"src": OPR, "dst": r["id"], "kind": "change"}, tok=tok)[0] == 201
        assert client.call("POST", "/v1/fact", {"node": r["id"], "body": {"meter": "bot", "limit": lim}, "source": "meter"}, tok=client.token(OPR))[0] == 201
    return r["id"]


def hammer(n_threads, fn):
    out = []; lk = threading.Lock()
    def run(i):
        r = fn(i)
        with lk: out.extend(r)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n_threads)]; [t.start() for t in ts]; [t.join() for t in ts]
    return out


def exhaust(tok, acct, amounts, stop_amount, stop_after, callers=64):
    """each caller adds usage until refused stop_after times in a row at stop_amount -> [(amount, status, seconds, fact id)]"""
    def f(i):
        import random; rnd = random.Random(i); log = []; streak = 0
        while True:
            a = rnd.choice(amounts); t = time.perf_counter(); st, r = client.call("POST", "/v1/fact", USE(acct, a), tok=tok)
            log.append((a, st, time.perf_counter() - t, r.get("id") if st == 201 else r))
            if st == 201: streak = 0
            elif st == 429:
                if a == stop_amount:
                    streak += 1
                    if streak >= stop_after: return log
            else: raise AssertionError((st, r))
    return hammer(callers, f)


def db():
    return psycopg.connect(SU, autocommit=True)


def _timed(args):
    tok, accts, seconds, threads, seed = args
    import random; rnd = random.Random(seed); stop = time.perf_counter() + seconds; lat = []; lk = threading.Lock(); errs = [0]
    def f():
        while time.perf_counter() < stop:
            t = time.perf_counter(); st, _ = client.call("POST", "/v1/fact", USE(rnd.choice(accts), 1), tok=tok)
            with lk:
                if st == 201: lat.append(time.perf_counter() - t)
                else: errs[0] += 1
    ts = [threading.Thread(target=f) for _ in range(threads)]; [t.start() for t in ts]; [t.join() for t in ts]
    return lat, errs[0]


def shape(tok, accts, callers=64, seconds=10, procs=16):
    with mp.Pool(procs) as p:
        t = time.perf_counter(); rs = p.map(_timed, [(tok, accts, seconds, callers // procs, s) for s in range(procs)]); el = time.perf_counter() - t
    lat = [x for r, _ in rs for x in r]; errs = sum(e for _, e in rs)
    return dict(callers=callers, seconds=seconds, calls=len(lat), errors=errs, per_s=round(len(lat) / el, 1), p50=round(pct(lat, .5), 2), p95=round(pct(lat, .95), 2))


if __name__ == "__main__":
    P, tp = person("Pat (gate batch test)")
    if os.environ.get("BENCH"):
        secs = int(os.environ.get("SECONDS", "10"))
        hot = account(tp, 10**12)
        st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$a%d" % i, "body": {"kind": "Account"}} for i in range(1000)]}, tok=tp)
        many = [x["id"] for x in r["results"]]
        client.call("POST", "/v1/batch", {"ops": [{"op": "link", "src": OPR, "dst": m, "kind": "change"} for m in many]}, tok=tp)
        client.call("POST", "/v1/batch", {"ops": [{"op": "fact", "node": m, "body": {"meter": "bot", "limit": 10**12}, "source": "meter"} for m in many]}, tok=client.token(OPR))
        out = {"64 callers, 1,000 accounts": shape(tp, many, seconds=secs), "64 callers, one account": shape(tp, [hot], seconds=secs)}
        with db() as c:
            out["one_account_mean_batch"] = c.execute("SELECT round(count(*)::numeric / count(DISTINCT at), 1) FROM fact WHERE node = %s AND body ? 'use'", (hot,)).fetchone()[0]
            out["meter_diff"] = c.execute("SELECT count(*) FROM meter_limit_diff").fetchone()[0]
        print(json.dumps(out, default=str)); sys.exit(0)

    C = client.Checks()
    X, tx = person("Xan (no rights)")
    with db() as c:
        facts = lambda n: c.execute("SELECT coalesce(sum((body->>'use')::bigint), 0), count(*), count(DISTINCT at) FROM fact WHERE node = %s AND body ? 'use'", (n,)).fetchone()
        meter = lambda n: c.execute("SELECT used, lim FROM meter WHERE node = %s AND key = 'bot'", (n,)).fetchone()

        # ---- exactness, the cases of core/tests/05_gate.py, through HTTP and the batcher
        for name, L, amounts, stop_amount, stop_after in (("unit amounts", 20000, [1], 1, 5), ("mixed amounts", 20000, [1, 2, 5, 10], 1, 1)):
            A = account(tp, L); log = exhaust(tp, A, amounts, stop_amount, stop_after)
            acc = [r for r in log if r[1] == 201]; ref = [r for r in log if r[1] == 429]; U = sum(r[0] for r in acc)
            fs, fc, tx_n = facts(A); used, lim = meter(A)
            C.add("%s: sum accepted = sum of facts = counter <= limit, one fact per acknowledged reply" % name, U == fs == used <= L and fc == len(acc), (U, fs, used, L, fc, len(acc)))
            C.add("%s: final usage is exactly the limit" % name, U == L, U)
            C.add("%s: never refused while there was room" % name, all(r[0] > L - U for r in ref), (len(ref), L - U))
            C.add("%s: writes were batched (facts per transaction > 1, by the transaction time «at»)" % name, fc / tx_n > 1, "%d facts in %d transactions" % (fc, tx_n))
            print("     %s: %d accepted in %d transactions (mean batch %.1f), %d refused, p50 %.1f ms" % (name, fc, tx_n, fc / tx_n, len(ref), pct([r[2] for r in acc], .5)), flush=True)
        C.add("every counter's limit is the newest declared", c.execute("SELECT count(*) FROM meter_limit_diff").fetchone()[0] == 0)

        # ---- one caller's failure does not fail the batch: refusals, a stranger, a malformed amount, all at once on one node
        B = account(tp, 30)
        def mixed(i):
            if i % 8 == 7: st, r = client.call("POST", "/v1/fact", USE(B, 1), tok=tx); return [("stranger", st)]
            if i % 8 == 6: st, r = client.call("POST", "/v1/fact", USE(B, "abc"), tok=tp); return [("bad", st)]
            return [("ok", client.call("POST", "/v1/fact", USE(B, 1), tok=tp)[0]) for _ in range(3)]
        res = hammer(64, mixed)
        got = lambda k: [s for kk, s in res if kk == k]
        fs, fc, tx_n = facts(B)
        C.add("failure isolation: exactly 30 of the 144 good requests accepted, the rest 429", got("ok").count(201) == 30 and got("ok").count(429) == 114 and fs == fc == 30, (got("ok").count(201), got("ok").count(429), fs))
        C.add("failure isolation: the stranger gets 404 (not 429), the malformed amount 403 (a use that is not a positive number is a release, the operator's: R4, step 15), and neither failed another", set(got("stranger")) == {404} and set(got("bad")) == {403}, (set(got("stranger")), set(got("bad"))))

        # ---- other nodes are not delayed by a hot node's batches
        cold = account(tp, 10**9); hot = account(tp, 10**12)
        def one(n): t = time.perf_counter(); assert client.call("POST", "/v1/fact", USE(n, 1), tok=tp)[0] == 201; return time.perf_counter() - t
        idle = [one(cold) for _ in range(100)]
        stop = [False]
        def burn(i):
            while not stop[0]: client.call("POST", "/v1/fact", USE(hot, 1), tok=tp)
            return []
        ts = [threading.Thread(target=burn, args=(i,)) for i in range(48)]; [t.start() for t in ts]; time.sleep(1)
        busy = [one(cold) for _ in range(100)]
        hot_lat = [one(hot) for _ in range(100)]
        stop[0] = True; [t.join() for t in ts]
        _, hc, htx = facts(hot)
        d = dict(idle_p50=round(pct(idle, .5), 2), cold_under_load_p50=round(pct(busy, .5), 2), cold_under_load_p95=round(pct(busy, .95), 2),
                 hot_p50=round(pct(hot_lat, .5), 2), hot_mean_batch=round(hc / htx, 1))
        C.add("a cold node's writes while 48 callers batch on a hot node: not queued behind the hot batches (cold p50 < hot p50)", d["cold_under_load_p50"] < d["hot_p50"] or d["hot_mean_batch"] < 2, d)
        print("     latency ms:", json.dumps(d), flush=True)

        # ---- replies only after COMMIT: crash the database right after acknowledged replies
        ctr = os.environ.get("CRASH")
        if ctr:
            K = account(tp, 10**9); acked = []; lk = threading.Lock(); stop = [False]
            def w(i):
                while not stop[0]:
                    try: st, r = client.call("POST", "/v1/fact", USE(K, 1), tok=tp)
                    except Exception: continue
                    if st == 201:
                        with lk: acked.append(r["id"])
                return []
            ts = [threading.Thread(target=w, args=(i,)) for i in range(64)]; [t.start() for t in ts]; time.sleep(3)
            subprocess.run(["docker", "exec", ctr, "sh", "-c", "kill -9 $(head -1 /var/lib/postgresql/data/postmaster.pid)"], check=False)
            time.sleep(0.5); stop[0] = True; [t.join() for t in ts]
            for _ in range(120):
                try: c2 = psycopg.connect(SU, autocommit=True); break
                except Exception: time.sleep(1)
            have = {r[0] for r in c2.execute("SELECT id FROM fact WHERE node = %s", (K,)).fetchall()}
            lost = [a for a in acked if a not in have]
            C.add("crash right after replies: every acknowledged usage fact survived kill -9 of the postmaster", acked and not lost, "%d acknowledged, %d lost" % (len(acked), len(lost)))
            c2.close()
    C.done("gatebatch")
