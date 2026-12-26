"""Fixture · churn: a seeded sequence of membership adds and removes, with the expected outcome of each.
usage: gen.py [--seed 20261120] [--nodes 2000] [--ops 10000] [--cap 2400]  -> TSV on stdout: op, src, dst, expect
op = add | del ; expect = ok | cycle. Nodes are ids 2..nodes+1 (1 is "all").
The sequence is the one spike A2 ran first (same generator, same seed, same choices); the only change is that the
generator now decides "cycle" itself, with its own walk, where A2 asked the database. So the database's answer is
checked against an independent one."""
import argparse, random, sys

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=20261120); ap.add_argument("--nodes", type=int, default=2000)
ap.add_argument("--ops", type=int, default=10000); ap.add_argument("--cap", type=int, default=2400)
a = ap.parse_args()
rnd = random.Random(a.seed)
N = a.nodes
edges, out = set(), {}

def reaches(frm, to):          # is there an in-path frm -> ... -> to
    seen, stack = set(), [frm]
    while stack:
        x = stack.pop()
        if x == to: return True
        if x in seen: continue
        seen.add(x); stack.extend(out.get(x, ()))
    return False

ops = 0
w = sys.stdout.write
while ops < a.ops:
    if edges and (len(edges) > a.cap or rnd.random() < 0.4):
        e = rnd.choice(sorted(edges)) if len(edges) < 50 else rnd.sample(sorted(edges), 1)[0]
        edges.discard(e); out[e[0]].discard(e[1]); ops += 1
        w("del\t%d\t%d\tok\n" % e)
    else:
        s, d = rnd.randint(2, N + 1), rnd.randint(2, N + 1)
        if (s, d) in edges: continue
        if s == d or reaches(d, s):
            w("add\t%d\t%d\tcycle\n" % (s, d))
        else:
            edges.add((s, d)); out.setdefault(s, set()).add(d)
            w("add\t%d\t%d\tok\n" % (s, d))
        ops += 1
