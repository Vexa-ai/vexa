"""shared/deploy/proofs/capacity.py <values.yaml> [<overlay.yaml> ...] · fail if the values' database connections can exceed the limits they are sized for.
Later files override earlier ones key by key (helm's -f order), so the production pooler overlay is checked as it is installed:
  python3 shared/deploy/proofs/capacity.py my-values.yaml my-pooler.yaml

Direct (pooler off): core_app = (replicas + surge) x (pool.max + 1), the 1 being each API process's change listener
(core/api/records/listener.py); database = core_app + jobs + spare.
Pooler on (templates/pooler.yaml): core_app = the largest of the three apiVia steps: direct (as above; the pooler
has no clients yet), the switch (the old pods' replicas x (pool.max + 1) still direct + pooler.replicas x poolSize) and the
pooler's own rolling update ((pooler.replicas + 1) x poolSize). Through the pooler the API's pools cost the database nothing, but
must fit it: (replicas + surge) x (pooler.apiPool.max + 1) <= pooler.maxClientConn.
pooler.listenDirect (pool-leader B): each API process's listener connects direct instead of through the pooler, so it costs core_app
one connection per pod in every stage where pods go through the pooler: the switch + surge (the new pods' listeners), the pooler's
roll + replicas, and a fourth stage, the API's own rolling update through the pooler (pooler.replicas x poolSize + replicas + surge);
the pooler's clients are then (replicas + surge) x apiPool.max.
The limits are a cap: block of the values (database, core_app, surge, jobs, spare), which only this script reads; the chart's own
values.yaml holds none, so it is given in a file of the install's. Without it, or without api.replicas and api.pool, the check
refuses and names what is missing. migrate.appConnLimit / dbConnLimit, when set, must equal cap.core_app / cap.database.
No YAML library needed: the files' few keys are read by pattern (the values files are ours and kept flat)."""
import re, sys

def blocks(path):
    """top-level key -> its text (the lines under it), for one file"""
    out, cur = {}, None
    for line in open(path).read().splitlines():
        line = re.sub(r"\s+#.*$", "", line) if not line.lstrip().startswith("#") else ""
        if not line.strip(): continue
        m = re.match(r"^([A-Za-z][\w]*):", line)
        if m: cur = m.group(1); out.setdefault(cur, ""); out[cur] += line[m.end():] + "\n"; continue
        if cur and (line.startswith(" ") or not line.strip()): out[cur] += line + "\n"
    return out

files = [blocks(p) for p in sys.argv[1:]]

def get(block, pattern, conv=int, default=None):
    """the last file whose block matches the pattern wins"""
    v = default
    for f in files:
        m = re.search(pattern, f.get(block, ""))
        if m and m.group(1) != "": v = conv(m.group(1))
    return v

rep = get("api", r"\breplicas:\s*(\d+)")
pmax = get("api", r"pool:\s*\{\s*min:\s*\d+,\s*max:\s*(\d+)")
dbl, appl = get("cap", r"\bdatabase:\s*(\d+)"), get("cap", r"\bcore_app:\s*(\d+)")
surge, jobs, spare = get("cap", r"\bsurge:\s*(\d+)"), get("cap", r"\bjobs:\s*(\d+)"), get("cap", r"\bspare:\s*(\d+)")
missing = [name for name, v in (("api.replicas", rep), ("api.pool.max", pmax), ("cap.database", dbl), ("cap.core_app", appl),
                                ("cap.surge", surge), ("cap.jobs", jobs), ("cap.spare", spare)) if v is None]
if missing:
    print("capacity: REFUSED: the values do not name %s" % ", ".join(missing)); sys.exit(2)
pooled = get("pooler", r"\benabled:\s*(true|false)", conv=lambda s: s == "true", default=False)
clients = (rep + surge) * (pmax + 1)   # + 1: the change listener's own connection per process
if pooled:
    prep, psize, pmaxc = get("pooler", r"\breplicas:\s*(\d+)"), get("pooler", r"\bpoolSize:\s*(\d+)"), get("pooler", r"\bmaxClientConn:\s*(\d+)")
    amax = get("pooler", r"apiPool:\s*\{\s*min:\s*\d+,\s*max:\s*(\d+)")
    if None in (prep, psize, pmaxc, amax):
        print("capacity: FAIL pooler on: pooler.replicas, poolSize, maxClientConn and apiPool are all required"); sys.exit(1)
    # the three steps of pooler.apiVia (the chart's values.yaml § pooler): direct (the pooler has no clients: min_pool_size 0), the switch (the old
    # pods still direct while the pooler holds its pool), then the pooler's own rolling update
    ld = get("pooler", r"\blistenDirect:\s*(true|false)", conv=lambda s: s == "true", default=False)
    stages = {"direct": clients, "switch": rep * (pmax + 1) + prep * psize, "pooler roll": (prep + 1) * psize}
    if ld:   # B: one direct listener per pod that goes through the pooler
        stages["switch"] += surge; stages["pooler roll"] += rep; stages["api roll"] = prep * psize + rep + surge
    app = max(stages.values())
    pclients = (rep + surge) * (amax + (0 if ld else 1))
    how = "pooler%s: max of %s; clients %d of %d" % (" (listener direct)" if ld else "", ", ".join("%s %d" % kv for kv in stages.items()), pclients, pmaxc)
    client_ok = pclients <= pmaxc
    clients, pmaxc = pclients, pmaxc
else:
    app, how, client_ok = clients, "(%d replicas + %d surge) x (pool %d + listener 1)" % (rep, surge, pmax), True
total = app + jobs + spare
# the limits migrate sets (migrate.appConnLimit / dbConnLimit) must be the ones the values are sized for, when they name them
ml, md = get("migrate", r'appConnLimit:\s*"?(\d*)"?'), get("migrate", r'dbConnLimit:\s*"?(\d*)"?')
lim_ok = (ml is None or ml == appl) and (md is None or md == dbl)
if not lim_ok: print("capacity: FAIL migrate.appConnLimit/dbConnLimit (%s/%s) differ from cap.core_app/cap.database (%d/%d)" % (ml, md, appl, dbl))
if not client_ok: print("capacity: FAIL the API's clients (%d) exceed pooler.maxClientConn (%d)" % (clients, pmaxc))
ok = app <= appl and total <= dbl and lim_ok and client_ok
print("capacity: %s core_app %d of %d (%s), database %d of %d (+ %d jobs + %d spare)" % (
      "PASS" if ok else "FAIL", app, appl, how, total, dbl, jobs, spare))
sys.exit(0 if ok else 1)
