"""A seeded sequence of link changes: adds, removes and end-time changes, over four link kinds (1 in, 2 see, 3 change, 100 plain).
usage: gen.py --seed 20261120 --nodes 300 --ops 2000 [--first 1000]
Prints one line per statement, tab-separated: op (add | del | until), caller, src, kind, dst, until (empty = none), counted (1 | 0).
It stops when `ops` statements that change something have been written. `counted` 0 marks an end-time update that sets the value the link
already has: the statement still runs, and changes nothing. This is spike A7's generator, moved here unchanged in its choices: the same
seed gives the same calls to the random generator in the same order, so the sequence is the one A7 first ran."""
import argparse, random
a = argparse.ArgumentParser(); a.add_argument("--seed", type=int, default=20261120); a.add_argument("--nodes", type=int, default=300)
a.add_argument("--ops", type=int, default=2000); a.add_argument("--first", type=int, default=1000)
a = a.parse_args()
NODES = list(range(a.first, a.first + a.nodes)); KINDS = [1, 2, 3, 100]
r = random.Random(a.seed); live = {}; done = 0
while done < a.ops:
    caller = r.choice((2, 3, 4)); x = r.random()
    if live and x < 0.35:
        k = r.choice(sorted(live)); live.pop(k)
        print("del", caller, k[0], k[1], k[2], "", 1, sep="\t"); done += 1
    elif live and x < 0.45:
        ks = [k for k in sorted(live) if k[1] in (2, 3)]
        if not ks: continue
        k = r.choice(ks); u = None if r.random() < 0.3 else "2027-01-01T00:00:00+00"
        c = 1 if live[k] != u else 0; live[k] = u
        print("until", caller, k[0], k[1], k[2], u or "", c, sep="\t"); done += c
    else:
        k = (r.choice(NODES), r.choice(KINDS), r.choice(NODES))
        if k in live: continue
        u = "2027-06-01T00:00:00+00" if k[1] in (2, 3) and r.random() < 0.2 else None
        live[k] = u
        print("add", caller, k[0], k[1], k[2], u or "", 1, sep="\t"); done += 1
