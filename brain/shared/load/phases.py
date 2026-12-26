"""Where the time of one install goes: for each phase its seconds, its requests, their time in the database, in the API and on the way.

    phases.py <tree> <package> [--packages <folder>] [--delay ms] [--data folder] [--set name=value] [--times n]

The first install of the package and what it uses is not timed. Requests that run beside each other are added up, so a phase can hold
more of their time than it lasts.
"""
import argparse
import json
import os
import statistics
import sys
import tempfile
import time

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "same_answer"))
import run
from brains import Brain, repository

WAITING = ("slot_wait",)            # waiting for a place in the API's pool is not work of the database


def split(lines):
    """The lines of one trace -> {phase: {"seconds", "calls", "database", "api", "way", "tools"}}; what follows the last phase is "after"."""
    ends = [(one["phase"], one["at"]) for one in lines if "phase" in one]
    calls = [one for one in lines if "call" in one]
    begun, found = min([one["at"] for one in calls] + [at for _, at in ends]), {}
    for name, end in ends + [("after", float("inf"))]:
        here = [one for one in calls if begun <= one["at"] < end]
        last = end if end != float("inf") else max([one["at"] + one["ms"] / 1000 for one in here], default=begun)
        part = found.setdefault(name, {"seconds": 0.0, "calls": 0, "database": 0.0, "api": 0.0, "way": 0.0, "tools": {}})
        part["seconds"] += last - begun
        for one in here:
            database = min(one["app"], sum(ms for what, (_, ms) in one["sql"].items() if what not in WAITING)) / 1000
            part["calls"] += 1
            part["database"] += database
            part["api"] += one["app"] / 1000 - database
            part["way"] += (one["ms"] - one["app"]) / 1000
            part["tools"][one["call"]] = part["tools"].get(one["call"], 0) + 1
        begun = end
    return {name: part for name, part in found.items() if part["calls"] or part["seconds"] > 0.01}


def show(found, whole):
    print("%-10s %8s %6s %9s %6s %7s" % ("phase", "seconds", "calls", "database", "API", "way"))
    for name, part in found.items():
        print("%-10s %8.2f %6d %9.2f %6.2f %7.2f  %s" % (name, part["seconds"], part["calls"], part["database"], part["api"], part["way"],
              ", ".join("%s %d" % one for one in sorted(part["tools"].items(), key=lambda t: -t[1])[:4])))
    print("%-10s %8.2f %6d %9.2f %6.2f %7.2f  from the start of the program %.2f s" % (
        "together", *(sum(part[key] for part in found.values()) for key in ("seconds", "calls", "database", "api", "way")), whole), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tree")
    p.add_argument("package")
    p.add_argument("--packages", action="append", default=[])
    p.add_argument("--delay", type=float, action="append", help="milliseconds; several are measured one after the other")
    p.add_argument("--data", help="a folder run.py --filled has kept")
    p.add_argument("--set", **run.SET)
    p.add_argument("--times", type=int, default=3)
    said = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="phases-") as folder:
        brain = Brain("measured", folder, os.path.abspath(said.tree), settings=run.settings(said.set), data=said.data, worker=True)
        try:
            for n, root in enumerate(said.packages):
                brain.add_packages(root, instead=n == 0)
            run.stand_ins(brain)
            for step in run.needed(brain, said.package):
                begun = time.perf_counter()
                answer = brain.install_packages(step)
                print("first install of %s: %.1f s" % (", ".join(step), time.perf_counter() - begun), flush=True)
                if answer["status"]:
                    raise SystemExit("not installed: %s\n%s" % (step, answer["said"]))
            version = 0
            for delay in said.delay or [0]:
                wholes = []
                for _ in range(said.times):
                    version += 1
                    run.next_version(run.found_in(brain)[said.package])
                    repository(brain.tree)
                    trace = "%s/trace-%d" % (folder, version)
                    begun = time.perf_counter()
                    answer = brain.install_packages([said.package], trace={"TRACE_TO": trace, "TRACE_DELAY_MS": str(delay)})
                    whole = time.perf_counter() - begun
                    with open(trace) as f:
                        found = split([json.loads(line) for line in f])
                    print("\n%s, a new version, %g ms on the way, yardstick %s, load %.0f, status %d"
                          % (said.package, delay, run.yardstick(), os.getloadavg()[0], answer["status"]))
                    show(found, whole)
                    wholes.append(whole)
                    if answer["status"]:
                        print(answer["said"])
                print("\n%g ms on the way: %s s, median %.1f s" % (delay, " ".join("%.1f" % w for w in wholes), statistics.median(wholes)))
        finally:
            brain.close()


if __name__ == "__main__":
    main()
