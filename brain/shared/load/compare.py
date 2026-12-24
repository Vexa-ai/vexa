"""What became slower between two runs on the same machine.

    compare.py <before.json> <after.json>

A line must be a fifth slower, and by more than 2 ms, to be named. It prints; it stops nothing. Two machines are never compared.
"""
import json
import sys


def slower(before, after):
    """-> (what grew, as (what, number, before, after); what only one of them has)"""
    old, new = ({(one["part"], one["what"], one["size"]): one for one in run["lines"]} for run in (before, after))
    found = [(" ".join(which), number, old[which][number], new[which][number]) for which in sorted(old.keys() & new.keys())
             for number in ("median", "p95", "p99") if new[which][number] > old[which][number] * 1.2 and new[which][number] - old[which][number] > 2]
    found += [(" ".join(which), "not_ok", old[which]["not_ok"], new[which]["not_ok"]) for which in sorted(old.keys() & new.keys())
              if sum(new[which]["not_ok"].values()) > sum(old[which]["not_ok"].values())]
    return found, sorted(" ".join(which) for which in old.keys() ^ new.keys())


def main():
    runs = []
    for name in sys.argv[1:3]:
        with open(name) as f:
            runs.append(json.load(f))
    if runs[0]["machine"] != runs[1]["machine"]:
        print("not compared: these are two machines")
        return
    found, alone = slower(*runs)
    for what, number, was, now in found:
        print("slower  %s: %s %s -> %s" % (what, number, was, now))
    for what in alone:
        print("only in one of them: " + what)
    if not found:
        print("nothing is slower")


if __name__ == "__main__":
    main()
