"""Measure one brain: the known slow places, a working day of many people at once, and installs. Made data only.

    run.py <tree> --size full                     everything, on the brain of this source tree (the folder `brain` of a checkout)
    run.py <tree> --size full --only cases        one part: cases, people, installs or together
    run.py <tree> --people 1000                   how many keep a page open while 100 reads and 10 writes begin each second
    run.py <tree> --packages <folder> ...         install these packages instead of the examples; may be given more than once
    run.py <tree> --filled <folder>               keep each filled database here and start from it the next time: a large one takes long to fill
    run.py <tree> --out <file.json>               keep the figures; compare.py says what became slower between two such files.
                                                  Run again with the same file, it goes on with the parts that are not whole yet

It starts a database and an API of its own on free ports of this machine and removes them. It needs PostgreSQL 17 (on the PATH, or its
folder in PG_BIN) and core/api/requirements.txt. It ends with 1 when something is slower than its bound or was not answered.
"""
import argparse
import asyncio
import hashlib
import json
import os
import platform
import random
import re
import resource
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE + "/same_answer")

import psycopg  # noqa: E402

import arrivals  # noqa: E402
import cases  # noqa: E402
import made  # noqa: E402
import together  # noqa: E402
from brains import BROKER, OPERATOR, Brain, Folder, api_module, repository  # noqa: E402

# No wait for the disk at a commit: on a machine that others use too, that wait says more about them than about the brain. What it
# would add is one wait for each transaction, and the transactions are counted.
SETTINGS = ("shared_buffers=8GB", "max_wal_size=16GB", "fsync=off", "shared_preload_libraries=pg_stat_statements")
SET = dict(action="append", default=[], metavar="NAME=VALUE", help="a setting of the database; with a limit on the container, a small "
           "shared_buffers makes it read from disk as a server with more data than memory does")


def settings(more=()):
    """`more` replaces those of the same name."""
    return tuple("%s=%s" % one for one in dict(one.split("=", 1) for one in (*SETTINGS, *more)).items())


READS, WRITES = 100, 10
LARGE_GROUP_MS = 10000
INSTALL_MS = 20000
CHANGED = ("shell", "starter", "tally")   # the largest and a small one of either folder, each installed alone in a new version


class Statements:
    """Which statements took the time of a part."""
    def __init__(self, brain):
        self.dsn = brain.dsn("owner")
        with psycopg.connect(self.dsn, autocommit=True) as c:
            c.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")

    def of(self, act, *args):
        """-> (what it answered, the slowest statements, how many transactions were committed)"""
        commits = "SELECT xact_commit FROM pg_stat_database WHERE datname = current_database()"
        with psycopg.connect(self.dsn, autocommit=True) as c:
            c.execute("SELECT pg_stat_statements_reset(), pg_stat_force_next_flush()")
            before = c.execute(commits).fetchone()[0]
            answer = act(*args)
            time.sleep(1.5)                     # a session hands its counts over about once a second
            after = c.execute(commits).fetchone()[0]
            slowest = c.execute("""SELECT round(total_exec_time)::int, calls, left(regexp_replace(query, '\\s+', ' ', 'g'), 100)
                                   FROM pg_stat_statements WHERE query NOT LIKE '%%pg_stat_%%' ORDER BY total_exec_time DESC LIMIT 6""").fetchall()
        return answer, [{"ms": ms, "calls": calls, "statement": text} for ms, calls, text in slowest], after - before


def line(part, what, told, bound, slowest=(), **more):
    late = told["p95"] is not None and told["p95"] > bound
    return dict(told, part=part, what=what, bound=bound, slowest=list(slowest), ok=not late and not told["not_ok"], **more)


def one_by_one(brain, size, statements):
    for name, prepare, bound, times in cases.CASES:
        once = prepare(brain, size)
        once(0)                                 # what a first call loads is not what is measured

        def all_of_them():
            answers = []
            for n in range(1, times + 1):
                begun = time.perf_counter()
                status = once(n)
                answers.append(((time.perf_counter() - begun) * 1000, status))
            return answers
        answers, slowest, _ = statements.of(all_of_them)
        yield line("cases", name, arrivals.told(answers), bound, slowest)
    try:
        ms, status = cases.large_group(brain), 200
    except psycopg.Error as e:
        ms, status = 30000.0, e.sqlstate
    yield line("cases", "add 20,000 members at once", arrivals.told([(ms, status)]), LARGE_GROUP_MS)


async def day(port, tokens, size, people, seconds):
    """Everybody keeps a page open; reads and writes begin at their rate. -> the reads, the writes, the open pages"""
    pages, asks = arrivals.Connections(port), arrivals.Connections(port)
    r, stop, opened = random.Random(1), asyncio.Event(), []

    async def page(n):
        cursor = ""
        while not stop.is_set():
            status, answer = await pages.ask("GET", "/v1/stream?wait=25" + cursor, tokens[n])
            opened.append((0.0, status))
            if status == 200:
                cursor = "&cursor=" + answer["cursor"]
            else:
                await asyncio.sleep(1)

    async def read(_):
        n = r.randrange(people)
        where = r.choice(("/v1/node/" + made.own(n, r.randrange(size["records"])), "/v1/node/" + made.shared(n // made.TEAM, r.randrange(size["team_records"])),
                          "/v1/find?kind=Parcel&lim=50", "/v1/walk?kind=in&lim=50&node=" + made.shelf(n // made.TEAM)))
        return (await asks.ask("GET", where, tokens[n]))[0]

    async def write(k):
        n = r.randrange(people)
        return (await asks.ask("POST", "/v1/node", tokens[n], {"key": "day %d %d" % (k, time.time_ns()), "body": {"kind": "Parcel", "name": "made", "rank": k}}))[0]

    open_pages = [asyncio.create_task(page(n)) for n in range(people)]
    await asyncio.sleep(min(20, 2 + people / 100))
    reads, writes = await asyncio.gather(arrivals.at_rate(READS, seconds, read), arrivals.at_rate(WRITES, seconds, write))
    stop.set()
    for task in open_pages:
        task.cancel()
    await asyncio.gather(*open_pages, return_exceptions=True)
    return reads, writes, opened


def many_people(brain, size, people, seconds, statements):
    may = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if may != resource.RLIM_INFINITY and may < people * 4:
        raise SystemExit("%d open files are too few for %d open pages: raise the limit (ulimit -n), or the run measures it and not the brain" % (may, people))
    signer = api_module(brain.api, "request.caller_tokens", "testsigner.py")
    key = signer.load_key(brain.key)
    tokens = [signer.issue(key, made.person(n), 7200) for n in range(people)]
    (reads, writes, opened), slowest, _ = statements.of(lambda: asyncio.run(day(brain.port, tokens, size, people, seconds)))
    yield line("people", "%d reads a second, %d pages open" % (READS, people), arrivals.told(reads), cases.READ, slowest)
    yield line("people", "%d writes a second, %d pages open" % (WRITES, people), arrivals.told(writes), cases.WRITE)
    yield line("people", "%d pages kept open" % people, arrivals.told(opened), cases.READ)


def more_than_one_hand(brain, size):
    for case in together.ALL:
        for what, answers, bound in case(brain, size):
            yield line("together", what, arrivals.told(answers), bound)


def next_version(path):
    with open(path) as f:
        text = f.read()
    changed, times = VERSION.subn(lambda m: m[1] + str(int(m[2]) + 1) + m[3], text, count=1)
    if not times:
        raise RuntimeError("no version found in " + path)
    with open(path, "w") as f:
        f.write(changed)


VERSION = re.compile(r'(Package\(\s*"[^"]+",\s*"\d+\.)(\d+)(\.\d+")')


def described(path):
    """-> (its version, {package it uses: the version it asks for})"""
    with open(path) as f:
        text = f.read()
    said, version = re.search(r"\buses=\{([^}]*)\}", text), re.search(r'Package\(\s*"[^"]+",\s*"([\d.]+)"', text)
    return version[1], {name.lower(): asked for name, asked in re.findall(r'"([^"]+)"\s*:\s*"\^([\d.]+)"', said[1] if said else "")}


def numbers(version):
    return [int(n) for n in (version + ".0.0").split(".")[:3]]


def meets(asked, version):
    """^1.2.3 means 1.2.3 or later in 1; ^0.2.3 means 0.2.3 or later in 0.2"""
    asked, version = numbers(asked), numbers(version)
    fixed = 1 if asked[0] else 2
    return version >= asked and version[:fixed] == asked[:fixed]


def that_fit(packages):
    """A folder may hold a package that asks for an older version of another; it cannot go in, nor can what uses it."""
    kept = dict(packages)
    while True:
        out = [name for name, (_, used) in kept.items() if any(n not in kept or not meets(asked, kept[n][0]) for n, asked in used.items())]
        if not out:
            return kept
        for name in out:
            del kept[name]


def waves(needs):
    """{package: what it uses} -> the packages in steps, each step using only what the steps before it hold"""
    left, steps = dict(needs), []
    while left:
        step = sorted(name for name, used in left.items() if not used & set(left) - {name})
        if not step:
            raise RuntimeError("these packages use each other in a ring: " + ", ".join(sorted(left)))
        steps.append(step)
        for name in step:
            del left[name]
    return steps


def found_in(brain):
    """-> {package: the path of its package.py}"""
    return {re.sub(r"^\d+_", "", d): os.path.join(brain.packages, d, "package.py") for d in sorted(os.listdir(brain.packages))
            if os.path.exists(os.path.join(brain.packages, d, "package.py"))}


def needed(brain, name):
    """-> the steps that install one package and all it uses"""
    known, wanted, left = {n: described(path) for n, path in found_in(brain).items()}, {}, [name]
    while left:
        one = left.pop()
        if one not in wanted:
            wanted[one] = set(known[one][1])
            left += wanted[one]
    return waves(wanted)


ID = re.compile(r"(?<!identity:)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def stand_ins(brain):
    """Packages of one real brain name people and groups of it by their ids. Here an empty group stands at each such id.
    And the broker is named, as a deployment does. -> how many ids"""
    ids = set()
    for at, folders, files in os.walk(brain.packages):
        folders[:] = [d for d in folders if d != "tests"]
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(at, name)) as f:
                    ids.update(one for one in ID.findall(f.read()) if not one.startswith("00000000"))
    with psycopg.connect(brain.dsn("owner")) as c:
        c.execute("SET ROLE core_owner")
        c.execute("SELECT set_config('core.caller', %s, true)", (OPERATOR,))
        for one in sorted(ids):
            c.execute("INSERT INTO node (id, body) VALUES (%s, %s) ON CONFLICT DO NOTHING", (one, json.dumps({"kind": "Group", "name": "stand-in"})))
        c.execute("INSERT INTO node (id, body) VALUES (core_key_id_of(%s::uuid, 'operator:connections'), %s) ON CONFLICT DO NOTHING",
                  (OPERATOR, json.dumps({"kind": "Group", "name": "Connections"})))              # who may see them; an operator makes it once
        c.execute("SELECT core_setting_set('broker_identity', %s::jsonb)", (json.dumps(BROKER),))      # some give the broker sight of a record
    return len(ids)


def installs(brain, when, statements, without=()):
    """All packages, then the same again, then a large and a small one in a new version."""
    found = found_in(brain)
    packages = {name: described(path) for name, path in found.items()}
    fit = that_fit({name: known for name, known in packages.items() if name not in without})
    if set(packages) - set(fit):
        print("left out, for what they ask is not here: " + ", ".join(sorted(set(packages) - set(fit))), flush=True)
    names, steps = sorted(fit), waves({name: set(used) for name, (_, used) in fit.items()})

    def first():
        """A package may only use what is in, so what uses nothing goes first, then what uses only that, and so on. Each step is one batch."""
        for step in steps:
            answer = brain.install_packages(step)
            if answer["status"]:
                break
        return answer

    def install(what, which):
        begun = time.perf_counter()
        answer, slowest, commits = statements.of(*which)
        ms = (time.perf_counter() - begun) * 1000 - 1500
        told = arrivals.told([(ms, 200 if answer["status"] == 0 else 500)])
        return line("installs", "%s, %s" % (what, when), told, INSTALL_MS, slowest, transactions=commits, installer=answer["lines"][-3:], said="" if answer["status"] == 0 else answer["said"][-800:])

    yield install("all %d packages, in %d steps" % (len(names), len(steps)), [first])
    yield install("all of them, nothing changed", [brain.install_packages, names])
    for name in [n for n in CHANGED if n in fit] or names[-1:]:
        next_version(found[name])
        repository(brain.tree)
        yield install("%s, a new version" % name, [brain.install_packages, [name]])


def begun_before(path, size, tree):
    """What a run that was stopped has left, without the lines of a part that did not end."""
    kept = {"machine": platform.node(), "size": size, "tree": tree, "there": None, "whole": [], "lines": []}
    if path and os.path.exists(path):
        with open(path) as f:
            old = json.load(f)
        if any(old[k] != kept[k] for k in ("machine", "size", "tree")):
            raise SystemExit("%s holds a run of another machine, size or tree" % path)
        kept.update(old, lines=[one for one in old["lines"] if one["during"] in old["whole"]])
    return kept


def filled(folder, tree, name, inside, at_once=12):
    """The folder of a stopped database filled with this size, made now unless `inside` has one of the same core and the same data.
    -> (the folder, what is in it)"""
    seen = hashlib.sha256(json.dumps(made.SIZES[name]).encode())
    for path in sorted(os.path.join(at, f) for at, _, files in os.walk(tree + "/core") for f in files if f.endswith((".sql", ".sh"))) + [made.__file__]:
        with open(path, "rb") as f:
            seen.update(f.read())
    at = os.path.join(inside or folder, "%s-%s" % (name, seen.hexdigest()[:12]))
    if not os.path.exists(at):
        begun = time.perf_counter()
        brain = Brain("filling", folder, tree, settings=settings())
        try:
            there, slowest, _ = Statements(brain).of(made.fill, brain.dsn("owner"), name, at_once)
        finally:
            brain.close()
        there.update(seconds=round(time.perf_counter() - begun), slowest=slowest)
        os.makedirs(at + ".new")
        subprocess.run(["cp", "-a", brain.folder + "/pg", at + ".new/pg"], check=True)
        shutil.rmtree(brain.folder)
        with open(at + ".new/there.json", "w") as f:
            json.dump(there, f)
        os.rename(at + ".new", at)
        print("filled in %(seconds)d s: %(node)d records, %(link)d links, %(fact)d facts, %(bytes)d bytes" % there, flush=True)
    with open(at + "/there.json") as f:
        return at + "/pg", json.load(f)


def save(path, kept):
    """In one step, so that a run stopped here leaves the file before or the file after."""
    if path:
        with open(path + ".new", "w") as f:
            json.dump(dict(kept, at=time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())), f, indent=1)
        os.replace(path + ".new", path)


def yardstick():
    """What one fixed calculation takes on this machine right now, in ms. Two figures compare only as far as these two do."""
    times = []
    for _ in range(5):
        begun, total = time.perf_counter(), 0
        for n in range(1000000):
            total += n
        times.append((time.perf_counter() - begun) * 1000)
    return round(sorted(times)[2], 1)


def show(one):
    print("%-6s %-52s %8s %8s %8s   under %-6s %s" % ("ok" if one["ok"] else "SLOW", one["what"], one["median"], one["p95"], one["p99"], one["bound"],
                                                    one["not_ok"] or ""), flush=True)


def main():
    parser = argparse.ArgumentParser(description="Measure one brain on made data.")
    parser.add_argument("tree")
    parser.add_argument("--size", default="small", choices=sorted(made.SIZES))
    parser.add_argument("--only", choices=["cases", "people", "installs", "together"])
    parser.add_argument("--people", type=int)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--packages", action="append", default=[])
    parser.add_argument("--without", action="append", default=[], help="a package not to install, for it needs what a made brain has not")
    parser.add_argument("--filled")
    parser.add_argument("--set", **SET)
    parser.add_argument("--out")
    said = parser.parse_args()
    tree, size = os.path.realpath(said.tree), made.SIZES[said.size]
    kept = begun_before(said.out, said.size, tree)
    parts = {None: ("empty", "installs", "cases", "people", "together"), "installs": ("empty", "installs")}.get(said.only, (said.only,))
    left = [part for part in parts if part not in kept["whole"]]

    def keep(during, some):
        for one in some:
            one["yardstick"] = yardstick()
            kept["lines"].append(dict(one, during=during, size=said.size, busy=round(os.getloadavg()[0], 1)))
            show(one)
            save(said.out, kept)

    def end(part):
        kept["whole"].append(part)
        save(said.out, kept)

    def measured(folder, data, run_parts):
        brain = Brain("measured", folder, tree, settings=settings(said.set), data=data, worker=True)
        try:
            statements = Statements(brain)
            for n, root in enumerate(said.packages):
                brain.add_packages(root, instead=n == 0)
            stand_ins(brain)
            for part, lines in run_parts:
                if part in left:
                    keep(part, lines(brain, statements))
                    end(part)
        finally:
            brain.close()
            if said.out:                     # what the API and the database said last, for a figure that surprises
                for log in ("api.log", "postgres.log"):
                    with open(os.path.join(brain.folder, log), errors="replace") as f, open("%s.%s" % (said.out, log), "w") as out:
                        out.write(f.read()[-200000:])

    if "empty" in left:
        with Folder() as folder:
            measured(folder, None, [("empty", lambda brain, statements: installs(brain, "on an empty brain", statements, said.without))])
    if set(left) - {"empty"}:
        with Folder() as folder:
            data, kept["there"] = filled(folder, tree, said.size, said.filled)
            many = min(said.people or size["people"], size["people"])
            measured(folder, data, [("installs", lambda brain, statements: installs(brain, "on the size " + said.size, statements, said.without)),
                                    ("cases", lambda brain, statements: one_by_one(brain, size, statements)),
                                    ("people", lambda brain, statements: many_people(brain, size, many, said.seconds, statements)),
                                    ("together", lambda brain, statements: more_than_one_hand(brain, size))])
    return 0 if all(one["ok"] for one in kept["lines"]) else 1


if __name__ == "__main__":
    sys.exit(main())
