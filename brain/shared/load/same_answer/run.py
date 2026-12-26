"""Ask an old and a new brain the same questions and say every difference.

    run.py <old tree> <new tree>                 a tree is the folder `brain` of a checkout
    run.py <old> <new> --only database           take only that part from the new tree: database, api or installer
    run.py <old> <new> --meant meant.json        differences that were meant: {"start of a question": "why"}
    run.py <old> <new> --tasks 2000              more made records (400 without it); --out <folder> keeps both recordings

It needs PostgreSQL 17 (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt. It starts both brains, on
ports of this machine that are free, and removes them. It ends with 0 when there is no difference that was not meant.
"""
import argparse
import collections
import concurrent.futures
import json
import os
import sys

import same
from ask import Asker
from brains import OPERATOR, PACKAGES, Brain, Folder, repository
from world import World

HERE = os.path.dirname(os.path.abspath(__file__))


def doors(tree):
    with open(tree + "/shared/contracts/api.v1/routes.schema.json") as f:
        paths = json.load(f)["paths"]
    return [(path, list(methods)) for path, methods in paths.items() if path != "/v1/stream"]


def recording(brain, tasks, paths):
    """Fill a brain, ask it everything -> {question: (status, answer)}"""
    said = {}
    installed(brain, brain.timed("install the packages", brain.install_packages), said, "first install", PACKAGES)
    brain.add_packages(os.path.join(HERE, "probe"))
    installed(brain, brain.timed("install one more", brain.install_packages, ("probe",)), said, "one more", ("probe",))
    world = brain.timed("make the data", World(brain, OPERATOR, tasks).fill)
    asker = Asker(world)
    asker.said = said
    asker.know()
    for step in (asker.reads, asker.who_sees_what, asker.tools, asker.writes, asker.tool_writes):
        brain.timed(step.__name__.replace("_", " "), step)
    installed(brain, brain.timed("install, nothing changed", brain.install_packages), said, "nothing changed", PACKAGES)
    change(brain.packages)
    repository(brain.tree)
    installed(brain, brain.timed("install, one changed", brain.install_packages, ("probe",)), said, "one changed", ("probe",))
    brain.timed("doors", asker.doors, paths)
    asker.know()
    asker.tables()
    return said


def change(packages):
    path = os.path.join(packages, "3_probe", "package.py")
    with open(path) as f:
        text = f.read()
    with open(path, "w") as f:
        f.write(text.replace('"1.0.0"', '"1.1.0"').replace('    rank = Field(note="a number")\n', '    rank = Field(note="a number")\n    owner = Field(max=80)\n'))


def installed(brain, done, said, when, names):
    """What an install says of each package that is not how it worked: that it is in, its version and that it landed."""
    lines = {line["package"]: line for line in done["lines"] if line.get("package")}
    for name in names:
        line = lines.get(name) or lines.get(name.title()) or {}
        if not line.get("ok"):
            raise RuntimeError("%s: %s did not install (%s):\n%s" % (brain.name, name, when, done["said"]))
        said["install %s, %s" % (name, when)] = (200, {k: line.get(k) for k in ("version", "ok")})


def main():
    parser = argparse.ArgumentParser(description="Compare the answers of two brains.")
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--only", choices=["database", "api", "installer"])
    parser.add_argument("--meant")
    parser.add_argument("--tasks", type=int, default=400)
    parser.add_argument("--out")
    parser.add_argument("--keep", action="store_true", help="leave the temporary folder")
    asked = parser.parse_args()
    old, new = os.path.abspath(asked.old), os.path.abspath(asked.new)
    parts = {"core": new, "api": new, "installer": new}
    if asked.only:
        parts = {part: new if part == {"database": "core"}.get(asked.only, asked.only) else old for part in parts}
    paths = doors(old)

    def one(name, trees):
        brain = Brain(name, folder, **trees)
        try:
            return recording(brain, asked.tasks, paths), brain.seconds
        finally:
            brain.close()

    with Folder(asked.keep) as folder, concurrent.futures.ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(one, "old", {"core": old}), pool.submit(one, "new", parts)]
        (before, took), (after, takes) = [job.result() for job in jobs]
    if asked.out:
        os.makedirs(asked.out, exist_ok=True)
        for name, said in (("old", before), ("new", after)):
            with open(os.path.join(asked.out, name + ".json"), "w") as f:
                json.dump(said, f, indent=1, ensure_ascii=False, sort_keys=True)
    return report(before, after, took, takes, asked.meant)


def report(before, after, took, takes, meant):
    known = {}
    if meant:
        with open(meant) as f:
            known = json.load(f)
    found, expected = [], 0
    for difference in same.differences(before, after):
        if any(difference[1].startswith(start) for start in known):
            expected += 1
        else:
            found.append(difference)
    print("%-26s %8s %8s   seconds; only a hint, both ran at once" % ("", "old", "new"))
    for what in took:
        print("%-26s %8.2f %8.2f" % (what, took[what], takes.get(what, 0)))
    for sort, question, what in sorted(found):
        print("%-7s %s\n        %s" % (sort.upper(), question, what))
    refused = sum(1 for status, _ in before.values() if status >= 400)
    print("%d answers compared, %d of them refusals" % (len(before), refused))
    count = collections.Counter(sort for sort, _, _ in found)
    print("differences: %s; meant: %d" % (", ".join("%d %s" % (n, sort) for sort, n in sorted(count.items())) or "none", expected))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
