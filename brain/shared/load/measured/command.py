"""From a tree to a table: what how-quick does. Runs on the machine itself; the rest of this folder runs beside the Brain."""
import json
import os
import sys
import time

import brain

# No wait for the disk at a write: on a machine that others use too, that wait says more about them than about the Brain. It would add one wait
# to each write.
SERVER = ("fsync=off", "max_wal_size=16GB", "shared_preload_libraries=pg_stat_statements", "pg_stat_statements.track=all")
ORDINARY = {"records": 60, "group_records": 400}
LARGE = {"records": 30, "group_records": 600}                         # as the live Brain has them, with its 10,000 people


def measure(tree, whats, people, out=None):
    """Makes a Brain of this tree, fills it, measures `many-people`, `one-write` or both, and prints it -> how the command ends"""
    size = {"people": people, **(LARGE if people >= 10000 else ORDINARY)}
    try:
        with brain.Server((*SERVER, "shared_buffers=8GB" if people >= 10000 else "shared_buffers=1GB")) as server:
            one, numbers = brain.Brain(server, tree), [str(size[name]) for name in ("people", "records", "group_records")]
            result = {"tree": one.commit(), "size": {**size, **one.run("measured.made", *numbers)}, "times": {}}
            print("a Brain with %(people)d people: %(node)d Nodes, %(link)d links, %(fact)d Facts" % result["size"], flush=True)
            for what in whats:
                said = one.run("measured.crowd", *numbers) if what == "many-people" else one.run("measured.writes")
                result["times"].update(said.pop("times"))
                result.update(said)
            result["machine"] = {"yardstick": yardstick(), "busy": round(os.getloadavg()[0], 1)}
    except (brain.CouldNotStart, OSError) as why:
        print("it could not start: %s" % why, file=sys.stderr)
        return 2
    show(result)
    if out:
        with open(out, "w") as f:
            json.dump(result, f, indent=1)
    return 0 if all(line["ok"] for line in result["times"].values()) else 1


def show(result):
    print("%-6s %-38s %8s %8s %8s %8s   milliseconds" % ("", "", "half", "95", "99", "slowest"))
    for kind, line in result["times"].items():
        show_line("ok" if line["ok"] else "SLOW" if not line["failed"] else "FAILED", kind, line)
        of = result.get("statements", {}).get(kind)
        if of and of["slowest"]:
            print("       %s statements each; the longest: %s ms in %s calls, %s" % (of["of_each"], *of["slowest"][0].values()))
    if "heavier" in result:
        print("beside it, when every page follows everything its person sees. This judges nothing:")
        for kind, line in result["heavier"].items():
            show_line("", kind, line)
    print("one fixed calculation takes %(yardstick)s ms on this machine, and %(busy)s programs wanted to run" % result["machine"])


def show_line(judged, kind, line):
    print("%-6s %-38s %8s %8s %8s %8s   under %d%s" % (judged, kind, line["half"], line["p95"], line["p99"], line["most"], line["bound"],
          ", %d of %d went wrong" % (line["failed"], line["count"]) if line["failed"] else ""))


def yardstick():
    """What one fixed calculation takes on this machine right now, in ms. Two figures compare only as far as these two do."""
    times = []
    for _ in range(5):
        begun, total = time.perf_counter(), 0
        for n in range(1000000):
            total += n
        times.append((time.perf_counter() - begun) * 1000)
    return round(sorted(times)[2], 1)
