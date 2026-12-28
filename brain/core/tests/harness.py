"""Shared by the tests of core/tests: connect, time, load from several client processes, write the result file.
Not spike code: no schema, no query, no rule lives here."""
import asyncio, json, multiprocessing as mp, os, random, subprocess, time, datetime
import psycopg

def dsn(db=None, user=None, password=None):
    return "host=%s port=%s dbname=%s user=%s password=%s" % (
        os.environ["PGHOST"], os.environ["PGPORT"], db or os.environ.get("PGDATABASE", "spike"),
        user or os.environ["PGUSER"], password or os.environ["PGPASSWORD"])

def connect(db=None, user=None, password=None, autocommit=True, **kw):
    return psycopg.connect(dsn(db, user, password), autocommit=autocommit, **kw)

def psql(sql=None, db="spike", file=None, vars=None):
    """Run SQL through psql through $PSQL (core/tests/run sets it) (for \\copy-free bulk scripts and psql variables)."""
    cmd = os.environ["PSQL"].split() + ["-d", db]
    for k, v in (vars or {}).items():
        cmd += ["-v", "%s=%s" % (k, v)]
    data = open(file).read() if file else sql
    r = subprocess.run(cmd, input=data, text=True, capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-2000:])
    return r.stdout

def pct(lat, f):
    lat = sorted(lat)
    return lat[min(len(lat) - 1, int(f * len(lat)))] * 1000 if lat else None

def time_calls(fn, n=200, warm=20):
    """Single caller: run fn(i) n times, return p50/p95 in ms."""
    for i in range(warm): fn(i)
    lat = []
    for i in range(n):
        t = time.perf_counter(); fn(warm + i); lat.append(time.perf_counter() - t)
    return dict(p50=round(pct(lat, .5), 3), p95=round(pct(lat, .95), 3), n=n)

def _worker(make, arg, db, user, conc, seconds, seed, q, options):
    async def run():
        conns = [await psycopg.AsyncConnection.connect(dsn(db, user), autocommit=True, options=options) for _ in range(conc)]
        lat, errs = [], 0
        rnd = random.Random(seed)
        stop = time.perf_counter() + seconds
        async def loop(c):
            nonlocal errs
            while time.perf_counter() < stop:
                sql, params = make(arg, rnd)
                t = time.perf_counter()
                try:
                    cur = await c.execute(sql, params)
                    if cur.description: await cur.fetchall()
                except Exception as e:
                    errs += 1
                    if errs < 3: print("ERR", repr(e)[:300], flush=True)
                lat.append(time.perf_counter() - t)
        await asyncio.gather(*(loop(c) for c in conns))
        for c in conns: await c.close()
        q.put((lat, errs))
    asyncio.run(run())

def load(make, arg, conc, seconds=4, db=None, user=None, procs=16, seed=1, options=""):
    """conc callers spread over min(procs, conc) client processes (not pinned: the build host has 128 cores).
    make(arg, rnd) -> (sql, params) must be a top-level function. Returns rps, p50, p95, max, errs."""
    w = min(procs, conc)
    per = [conc // w + (1 if i < conc % w else 0) for i in range(w)]
    q = mp.Queue()
    ps = [mp.Process(target=_worker, args=(make, arg, db, user, per[i], seconds, seed * 1000 + i, q, options)) for i in range(w)]
    for p in ps: p.start()
    res = [q.get() for _ in ps]
    for p in ps: p.join()
    lat = [x for r in res for x in r[0]]
    return dict(conc=conc, client_procs=w, seconds=seconds, calls=len(lat), rps=round(len(lat) / seconds, 1),
                p50=round(pct(lat, .5), 3), p95=round(pct(lat, .95), 3), max=round(max(lat) * 1000, 2), errs=sum(r[1] for r in res))

def result(passed, headline, numbers, conditions, checks=None):
    """passed: True / False / None (a number, no pass line). Writes $RESULTS/$SPIKE.json."""
    spike = os.environ["SPIKE"]
    fx = os.path.join(os.environ["RESULTS"], "fixtures-%s.txt" % spike)
    fixtures = [l.strip() for l in open(fx)] if os.path.exists(fx) else []
    out = dict(spike=spike, **{"pass": passed}, headline=headline, fixtures=fixtures,
               at=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               stand=os.environ.get("STAND_LIMITS", ""), conditions=conditions, checks=checks or [], numbers=numbers,
               source="spikes/%s-*/result.json (re-run: stand/stand.sh run %s); measured on the build host" % (spike.lower(), spike.lower()))
    with open(os.path.join(os.environ["RESULTS"], spike + ".json"), "w") as f:
        json.dump(out, f, indent=1, default=str)
    print(json.dumps(dict(spike=spike, **{"pass": passed}, headline=headline)))
    return out

class Checks:
    """Collect named yes/no checks; passed only if every one holds."""
    def __init__(self): self.rows = []
    def add(self, name, ok, detail=""):
        self.rows.append(dict(check=name, ok=bool(ok), detail=str(detail)[:300])); print(("ok  " if ok else "FAIL"), name, detail, flush=True)
    @property
    def ok(self): return all(r["ok"] for r in self.rows)
    def refused(self, name, fn, expect=None):
        """fn must raise a database error (optionally containing `expect`)."""
        try:
            fn()
        except psycopg.Error as e:
            msg = str(e).split("\n")[0]
            self.add(name, expect is None or expect in msg, "refused: " + msg)
        else:
            self.add(name, False, "was accepted")
