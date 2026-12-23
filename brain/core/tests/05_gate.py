"""The gate: usage counted against a declared limit on a node, exactly, with 64 callers at once. Ported from A13's exactness tests
on the promoted schema (uuid ids, rules and walls on). A13's 2 ms line for all callers on one node failed there (7.45 ms) and is a
known, accepted limit: times are reported here as numbers and gate nothing. A13's count measurements are not part of the gate."""
import asyncio, multiprocessing as mp, random, re, time
import psycopg
from lib import *

DB = "core_gate"; CALLERS = 64; PROCS = 16
OVER = re.compile(r"over limit: used (\d+) \+ (\d+) > limit (\d+)")
USE = """INSERT INTO fact (node, body, source) SELECT %(n)s::uuid, jsonb_build_object('meter', 'bot', 'use', %(a)s::bigint), 'meter'
         WHERE core_may_change(%(n)s::uuid) RETURNING id"""
LIMIT = """INSERT INTO fact (node, body, source) SELECT %(n)s::uuid, jsonb_build_object('meter', 'bot', 'limit', %(l)s::bigint), 'meter'
           WHERE core_may_change(%(n)s::uuid) RETURNING id"""

def _worker(mode, arg, conc, seed, caller, q):
    """mode 'exhaust': arg = (account, amounts, stop_amount, stop_after) -> [(amount, accepted, used_seen, seconds)]
       mode 'timed':   arg = (accounts, seconds) -> latencies"""
    async def run():
        conns = [await psycopg.AsyncConnection.connect(dsn(DB, "core_app", APP_PW), autocommit=True, options="-c core.caller=%s" % caller) for _ in range(conc)]
        log = []
        async def exhaust(c, rnd):
            acct, amounts, stop_amount, stop_after = arg; streak = 0
            while True:
                a = rnd.choice(amounts); t = time.perf_counter()
                try:
                    cur = await c.execute(USE, dict(n=acct, a=a)); row = await cur.fetchone()
                    assert row is not None, "the access check refused the billing caller"
                    log.append((a, True, None, time.perf_counter() - t)); streak = 0
                except psycopg.Error as e:
                    m = OVER.search(str(e))
                    if e.sqlstate != "VX001" or not m: raise
                    log.append((a, False, int(m.group(1)), time.perf_counter() - t))
                    if a == stop_amount:
                        streak += 1
                        if streak >= stop_after: return
        async def timed(c, rnd):
            accts, seconds = arg; stop = time.perf_counter() + seconds
            while time.perf_counter() < stop:
                t = time.perf_counter()
                cur = await c.execute(USE, dict(n=rnd.choice(accts), a=1)); await cur.fetchone()
                log.append(time.perf_counter() - t)
        f = exhaust if mode == "exhaust" else timed
        await asyncio.gather(*(f(c, random.Random(seed * 100 + i)) for i, c in enumerate(conns)))
        for c in conns: await c.close()
        q.put(log)
    asyncio.run(run())

def fan(mode, arg, caller, conc=CALLERS):
    n = min(PROCS, conc); per = [conc // n + (1 if i < conc % n else 0) for i in range(n)]
    q = mp.Queue(); t = time.perf_counter()
    ps = [mp.Process(target=_worker, args=(mode, arg, per[i], 7 + i, caller, q)) for i in range(n)]
    for p in ps: p.start()
    out = []; deadline = time.time() + 600                # bound: a dead worker fails the test in minutes, never hangs it
    for _ in ps:
        while True:
            try: out += q.get(timeout=5); break
            except __import__("queue").Empty:
                dead = [p.exitcode for p in ps if p.exitcode not in (None, 0)]
                if dead or time.time() > deadline:
                    for p in ps: p.terminate()
                    raise SystemExit("FAIL a gate worker died (exit codes %s) or the fan-out passed 600 s; its error is above" % dead)
    for p in ps: p.join()
    return out, time.perf_counter() - t

if __name__ == "__main__":
    w = World(DB); su, app = w.su, w.app; C = Checks(); numbers = {}; I = fid
    # the cast: a billing person who is a member of a billing group; the group may change every account; a person with no rights
    w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,)); P = w.person(2, "billing person"); NOBODY = w.person(3, "no rights"); BOSS = w.person(4, "maker of the accounts")
    GRP = w.node(BOSS, 10, "group: billing"); w.link(BOSS, GRP, GRP, SEE); w.join(BOSS, P, GRP)
    A1, A2, A3, NOLIM, HOT = (I(n) for n in (101, 102, 103, 104, 100)); MANY = [I(1000 + i) for i in range(1000)]
    w.mk(BOSS, "INSERT INTO node (id, body) SELECT x, 'account' FROM unnest(%s::uuid[]) x", ([A1, A2, A3, NOLIM, HOT] + MANY,))
    w.must(BOSS, "INSERT INTO link (src, dst, kind) SELECT %s, x, 3 FROM unnest(%s::uuid[]) x", (GRP, [A1, A2, A3, NOLIM, HOT] + MANY))
    use = lambda caller, n, a: w.run(caller, USE, dict(n=n, a=a))
    setlim = lambda n, l: w.run_owner(P, LIMIT, dict(n=n, l=l))   # SETUP: a limit is the operator's since step 15 (R4); here the owner sets it
    facts = lambda n: su.execute("SELECT coalesce(sum((body->>'use')::bigint), 0), count(*) FROM fact WHERE node = %s AND body ? 'use'", (n,)).fetchone()
    meter = lambda n: su.execute("SELECT used, lim FROM meter WHERE node = %s AND key = 'bot'", (n,)).fetchone()

    # ---------- exactness under 64 callers, each adding usage until refused
    def exact(acct, L, amounts, stop_amount, stop_after, name):
        setlim(acct, L)
        log, secs = fan("exhaust", (acct, amounts, stop_amount, stop_after), P)
        acc = [r for r in log if r[1]]; ref = [r for r in log if not r[1]]
        U = sum(r[0] for r in acc); fsum, fcount = facts(acct); used, lim = meter(acct)
        C.add("%s: sum of accepted = sum of usage facts = derived counter, and <= limit" % name, U == fsum == used and used <= L == lim and fcount == len(acc),
              "accepted %d requests, sum %d; facts %d; counter %d; limit %d" % (len(acc), U, fsum, used, L))
        C.add("%s: never refused under the limit (no refused request would have fitted at the end)" % name, all(r[0] > L - U for r in ref),
              "%d refusals; room left at the end %d; smallest amount refused %s" % (len(ref), L - U, min((r[0] for r in ref), default=None)))
        C.add("%s: every refusal saw usage X with X + amount > limit, X <= final usage" % name, all(r[2] + r[0] > L and r[2] <= U for r in ref))
        lat = lambda rows: dict(p50=round(pct([r[3] for r in rows], .5), 3), p95=round(pct([r[3] for r in rows], .95), 3), n=len(rows)) if rows else None
        numbers[name] = dict(limit=L, amounts=amounts, accepted=len(acc), accepted_sum=U, refused=len(ref), seconds=round(secs, 2), accepted_ms=lat(acc), refused_ms=lat(ref), ops_per_s=round(len(log) / secs))
        return U, len(acc), len(ref)
    U, n_acc, n_ref = exact(A1, 20000, [1], 1, 5, "unit amounts")
    C.add("unit amounts: exactly 20,000 accepted", n_acc == 20000 and n_ref >= CALLERS, "%d accepted, %d refused" % (n_acc, n_ref))
    U, _, _ = exact(A2, 50000, [1, 2, 5, 10], 1, 1, "mixed amounts")
    C.add("mixed amounts: final usage is exactly the limit", U == 50000, U)
    U, _, _ = exact(A3, 50000, [7, 13], 7, 1, "amounts 7 and 13")
    C.add("amounts 7 and 13: final usage within 6 of the limit", 50000 - 6 <= U <= 50000, U)

    # ---------- the counter cannot be skipped or forged
    q = "'%s'" % A1
    for name, sql in [("UPDATE meter", "UPDATE meter SET used = 0"), ("INSERT into meter", "INSERT INTO meter VALUES (%s, 'x', 0, 1)" % q), ("DELETE from meter", "DELETE FROM meter"),
                      ("delete a usage fact", "DELETE FROM fact WHERE node = %s" % q), ("change a usage fact", "UPDATE fact SET body = '{}' WHERE node = %s" % q)]:
        C.refused("the application role cannot " + name, lambda sql=sql: w.run(P, sql), "permission denied")
    C.refused("a usage fact cannot be changed by the owner either (append-only)", lambda: su.execute("UPDATE fact SET body = '{}' WHERE node = %s", (A1,)), "append-only")
    C.refused("a direct INSERT of a usage fact over the limit is refused", lambda: w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"meter\":\"bot\",\"use\":1}', 'x')", (A1,)), "over limit")
    C.refused("usage with no limit declared is refused", lambda: use(P, NOLIM, 1), "no limit declared")
    C.add("a caller with no rights on the account writes nothing through the gated statement", use(NOBODY, A1, -1) == [] and w.run(NOBODY, LIMIT, dict(n=A1, l=10**9)) == [])
    C.refused("...and is refused (gate, R4 or the wall) with a statement that forgets its condition (usage)", lambda: w.run(NOBODY, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"meter\":\"bot\",\"use\":1}', 'x')", (A1,)), "")
    C.refused("...and a limit or a release from anyone but the operator is refused before the wall (step 15, R4)", lambda: w.run(NOBODY, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"meter\":\"bot\",\"limit\":999999}', 'x')", (A1,)), "operator group only")
    C.add("...the counter did not move", meter(A1) == (20000, 20000), meter(A1))
    C.add("the counter is read by whoever may see the account, and by nobody else", w.run(P, "SELECT used, lim FROM meter WHERE node = %s", (A1,)) == [(20000, 20000)] and w.run(NOBODY, "SELECT used, lim FROM meter") == [])
    setlim(A1, 20001)
    C.add("raising the limit by 1 lets exactly one more through", len(use(P, A1, 1)) == 1 and meter(A1) == (20001, 20001))
    C.refused("...and the next is refused", lambda: use(P, A1, 1), "over limit")
    C.refused("a release (use -1) by a holder who is not the operator is refused since step 15 (R4)", lambda: use(P, A1, -1), "operator group only")
    C.add("a release by the operator (here the owner) lowers usage", len(w.run_owner(P, USE, dict(n=A1, a=-1))) == 1 and meter(A1)[0] == 20000)
    try: use(P, A1, 5); st = None
    except psycopg.Error as e: st = e.sqlstate
    C.add("a refusal carries its own SQLSTATE (VX001), so the API can answer «over the limit» without reading the message", st == "VX001", st)

    # ---------- time (numbers only; no line)
    setlim(HOT, 10**12)
    w.run_owner(P, "INSERT INTO fact (node, body, source) SELECT x, '{\"meter\":\"bot\",\"limit\":1000000000000}', 'meter' FROM unnest(%s::uuid[]) x", (MANY,))   # SETUP: limits are the operator's (R4)
    def shape(accts, conc, seconds=4):
        lat, secs = fan("timed", (accts, seconds), P, conc)
        return dict(callers=conc, seconds=seconds, calls=len(lat), ops_per_s=round(len(lat) / secs), p50=round(pct(lat, .5), 3), p95=round(pct(lat, .95), 3), max=round(max(lat) * 1000, 1))
    t = {"1 caller, 1,000 accounts": shape(MANY, 1, 3), "64 callers, 1,000 accounts": shape(MANY, 64), "64 callers, one account": shape([HOT], 64)}
    t["spike_numbers"] = "A13 (bigint, no rules, record or walls): 0.35 ms · 1.06 ms · 7.45 ms (the known limit: one node takes one request at a time)"
    numbers["time_ms"] = t
    d = w.one("SELECT count(*) FROM meter_diff")
    C.add("after everything: derived counter == rebuild from the facts, every account", d == 0, "%d differences over %d meters, %d usage facts" %
          (d, w.one("SELECT count(*) FROM meter"), w.one("SELECT count(*) FROM fact WHERE body ? 'use'")))
    C.add("end: no node without a lasting change link", unruly(su) == 0)
    finish("05_gate", C, "gate: %s under 64 callers (unit: exactly 20,000 of 20,000); 64 callers over 1,000 nodes p50 %.2f ms; all 64 on one node p50 %.2f ms (known limit, not gated)" %
           ("exact" if C.ok else "NOT exact", t["64 callers, 1,000 accounts"]["p50"], t["64 callers, one account"]["p50"]), numbers,
           "usage = facts on an account node, counter derived by a trigger on fact in the same transaction; 64 callers from 16 client processes in a closed loop; every call by role "
           "core_app, a member of a group that may change the account, through core_may_change, walls on; synchronous_commit off: NOT durable-write times (with it on, the row lock "
           "on a hot node is held across the disk flush)")
