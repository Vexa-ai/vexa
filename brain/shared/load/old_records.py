"""Installs into a brain that holds many records from before the table of heads (node_head): one database, tried with several steps of
the schema, each on a copy of its own.

    old_records.py prepare <tree> <folder> [--core <tree>] [--filled <folder>] [--size full] [--old n] [--share 50]... [--packages <folder>] <package>...
    old_records.py try <tree> <folder> [--core <tree>] [--step <file.sql>]... [--set name=value] [--packages <folder>] <package>...

`prepare` fills a brain, installs what the packages use but not the packages, and adds `n` more records. Then, for each share, it takes
the heads of the oldest records away, as if they were written before the table was made and never since, and keeps a copy in
<folder>/<share>. The packages' own records keep theirs: installs write them again and again.
`try` applies the steps to a copy of one of these while somebody writes, and installs each package with nothing of the database in
the cache of files. Start it in a container with little memory. A package named with --again is installed by `prepare` too, with
some thousands of records of its kinds, and `try` installs it in a new version that changes its kinds and reads every record again.
"""
import argparse
import collections
import difflib
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "same_answer"))
import phases
import psycopg
import run
from brains import OPERATOR, Brain, Server, repository
from together import KIND, MANY, write_package

APPROVAL = re.compile(r"declares (write\.rule:[^\s\"]+): a write rule")
ONE, MANY_OLD = "onekind", "manyold"     # two small packages made here: a kind nobody has yet, and a kind of which old records exist
OLD_OF_A_KIND = 20000
# What a landing asked of such records before it had an index for them: read each one's body.
READ = """SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM node_head h WHERE h.node = n.id) AND b2_json(n.body)->>'kind' = 'Nobody'"""
MORE = """INSERT INTO node (id, body, by) SELECT core_new_id(), body, by FROM
          (SELECT body, by FROM node WHERE b2_json(body)->>'kind' = 'Parcel' ORDER BY id LIMIT %s) n"""


# How many records of its kinds a package installed `--again` finds, and what is in them beside a name.
RECORDS = {"people": {"Company": 1800, "Person": 3700, "DomainCompany": 1800, "CompanyDomain": 1800, "VexaAccount": 3000, "AccountRow": 3000,
                      "BotRequest": 8900}}


def records_of(brain, name):
    """About 2.5 KB each, with fields the kind does not declare: what an older version has left."""
    w, r = run.made.Writer(brain.dsn("owner")), random.Random(name)
    w.as_(OPERATOR)
    for kind, many in RECORDS[name].items():
        w.nodes([(run.made.made_id(kind, n), json.dumps({
            "kind": kind, "name": "%s %d" % (kind, n), "older": " ".join(r.choices(run.made.WORDS, k=450)),
            **({"email": "someone%d@example.com" % n} if kind == "Person" else {"domain": "d%d.example.com" % n}),
            **({"company": run.made.made_id("Company", n % 1800)} if kind.endswith(("Domain", "Company")) and kind != "Company" else {}),
            **({"user_id": str(n), "account": str(n), "bot_id": str(n)} if kind in ("VexaAccount", "AccountRow", "BotRequest") else {})}))
            for n in range(many)])
        w.c.commit()
    w.c.close()


def changed(brain, name):
    """A new version whose kinds differ, and the note that makes the installer read every record again."""
    path = run.found_in(brain)[name]
    for file in glob.glob(os.path.dirname(path) + "/models/*.py"):
        with open(file) as f:
            text = f.read()
        with open(file, "w") as f:
            f.write(text.replace("max=120", "max=121"))
    run.next_version(path)
    repository(brain.tree)
    at = brain.folder + "/home/.cache/vexa-pkg/run"
    os.makedirs(at, exist_ok=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with open(at + "/hot-drift.json", "w") as f:
        json.dump({"recheck:" + name: {"at": now, "since": now, "packages": {}, "flag": "made for a load run"}}, f)


def rechecked(most=300):
    """An install leaves a second look at its work running beside. Wait for it, so that it does not count in the next one."""
    for _ in range(most):
        said = b""
        for at in glob.glob("/proc/[0-9]*/cmdline"):
            try:
                with open(at, "rb") as f:
                    said += f.read()
            except OSError:
                pass
        if b"--recheck" not in said:
            return
        time.sleep(1)


def install(brain, names, trace=None):
    """As install_packages, and gives the approvals a refusal asks for, as an operator who agrees would."""
    while True:
        answer = brain.install_packages(names, trace=trace)
        asked = set(APPROVAL.findall(answer["said"]))
        with psycopg.connect(brain.dsn("owner")) as c:
            new = [key for key in asked if not c.execute("SELECT 1 FROM core_write_rule_yes WHERE key = %s", (key,)).fetchone()]
            for key in new:
                c.execute("INSERT INTO core_write_rule_yes (key, words) VALUES (%s, 'made for a load run')", (key,))
        if not new:
            return answer


def timed(what, act, *args):
    begun = time.perf_counter()
    answer = act(*args)
    print("%s: %.1f s" % (what, time.perf_counter() - begun), flush=True)
    return answer


def opened(said, folder, data, settings=(), core=None, name="measured"):
    core = os.path.abspath(core or said.core or said.tree)
    brain = Brain(name, folder, core, installer=os.path.abspath(said.tree), settings=run.settings(settings), data=data, worker=True)
    for n, root in enumerate(said.packages):
        brain.add_packages(root, instead=n == 0)
    for n, name in enumerate((ONE, MANY_OLD)):
        write_package(brain, "9_" + name, MANY.replace("Many", name.capitalize(), 1).replace('"Many"', '"%s"' % name.capitalize()) + KIND % (n, n))
    return brain


def more_records(brain, more):
    """`more` copies of the made records. With no trigger they have no head, and no owner, words or history either."""
    with psycopg.connect(brain.dsn("owner"), autocommit=True) as c:
        while c.execute("SELECT EXISTS (SELECT 1 FROM search_pending)").fetchone()[0]:       # else it is worked off beside what is timed
            c.execute("SELECT count(*) FROM core_search_drain(5000, 20000)")
        c.execute("SET session_replication_role = replica")
        c.execute("""INSERT INTO node (id, body, by) SELECT core_new_id(), json_build_object('kind', 'Many1', 'name', 'old ' || n, 'rank', n)::text, %s
                     FROM generate_series(1, %s) n""", (OPERATOR, OLD_OF_A_KIND))
        made = c.execute("SELECT count(*) FROM node_head WHERE kind = 'Parcel'").fetchone()[0]
        for at in range(0, more, made):
            c.execute(MORE, (min(made, more - at),))


def only_newest_have_heads(server, share):
    """Of the records that are not the packages' own, the oldest `share` per cent have no head and the others have one."""
    aged = ["Parcel", "Person", "Group", "Collection", "Many1"] + [kind for kinds in RECORDS.values() for kind in kinds]
    with psycopg.connect("host=127.0.0.1 port=%d dbname=brain user=owner" % server.port, autocommit=True) as c:
        c.execute("CREATE TEMP TABLE aged AS SELECT id, kind, seq, ntile(100) OVER (ORDER BY seq) <= %s AS old "
                  "FROM (SELECT id, seq, b2_json(body)->>'kind' AS kind FROM node) n WHERE kind = ANY (%s)", (share, aged))
        c.execute("DELETE FROM node_head h USING aged a WHERE a.id = h.node AND a.old")
        c.execute("INSERT INTO node_head (node, kind, bytes, at, seq) SELECT n.id, a.kind, octet_length(n.body), n.at, n.seq "
                  "FROM aged a JOIN node n USING (id) WHERE NOT a.old ON CONFLICT (node) DO NOTHING")
        c.execute("DROP TABLE aged")
        c.execute("VACUUM ANALYZE")
        c.execute("CHECKPOINT")
        without = c.execute("SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM node_head h WHERE h.node = n.id)").fetchone()[0]
        print("%d per cent: %d records without a head, in all %s" % (share, without, run.made.count(c)), flush=True)


def other_packages(brain, names):
    """A package may let the automations of another read its records. Of those that stay out here, only that identity is made."""
    taken = set(names) | {one for name in names for step in run.needed(brain, name) for one in step}
    named = set()
    for name in taken:
        for at, folders, files in os.walk(os.path.dirname(run.found_in(brain)[name])):
            folders[:] = [d for d in folders if d != "tests"]
            for file in files:
                if file.endswith(".py"):
                    with open(os.path.join(at, file)) as f:
                        named.update(re.findall(r"@identity:automations:([a-z0-9_]+)", f.read()))
    with psycopg.connect(brain.dsn("owner")) as c:
        c.execute("SET ROLE core_owner")
        c.execute("SELECT set_config('core.caller', %s, true)", (OPERATOR,))
        for name in sorted(named - taken):
            c.execute("INSERT INTO node (id, body) VALUES (core_key_id_of(%s::uuid, 'automation-identity:' || core_key_id_of(%s::uuid, %s)), %s)",
                      (OPERATOR, OPERATOR, "automations:" + name, json.dumps({"kind": "Group", "name": "stand-in for the automations of " + name})))


def prepare(said):
    with run.Folder() as folder:
        data, there = run.filled(folder, os.path.abspath(said.core or said.tree), said.size, said.filled, said.at_once)
        brain = opened(said, folder, data)
        try:
            run.stand_ins(brain)
            other_packages(brain, said.names + said.again)
            done = set(said.names) | {ONE, MANY_OLD}
            for name in said.names + said.again:
                for step in run.needed(brain, name):
                    left = [one for one in step if one not in done]
                    if left:
                        trace = folder + "/first"
                        answer = timed("install " + ", ".join(left), install, brain, left, {"TRACE_TO": trace, "TRACE_DELAY_MS": "0"})
                        if answer["status"]:
                            with open(trace) as f:
                                print("".join([line for line in f if '"refused"' in line][-3:]))
                            raise SystemExit(answer["said"])
                        done.update(left)
                        rechecked()
            for name in said.again:
                timed("records of " + name, records_of, brain, name)
            timed("more records", more_records, brain, said.old)
        finally:
            brain.close()
        last = brain.folder + "/pg"
        for share in sorted(said.share or [90]):         # each from the one before, with fewer heads
            at = "%s/%d" % (folder, share)
            os.mkdir(at)
            server = Server(at, run.settings(), last)
            try:
                timed("heads", only_newest_have_heads, server, share)
            finally:
                server.close()
            last = at + "/pg"
            shutil.copytree(last, "%s/%d" % (said.folder, share))


def by_name(lines):
    """The statements of all requests of a trace, as the API names them -> {name: [calls, ms]}"""
    found = {}
    for one in lines:
        for what, (calls, ms) in one.get("sql", {}).items():
            so_far = found.setdefault(what, [0, 0.0])
            so_far[0] += calls
            so_far[1] += ms
    return found


def cancelled(server):
    """The statements that ran into the limit, from the database's own log: its count of statements leaves them out."""
    with open(server.folder + "/postgres.log", errors="replace") as f:
        lines = f.read().splitlines()
    found = {}
    for n, line in enumerate(lines):
        if "canceling statement due to" in line or "terminating connection due to" in line:
            what = line.partition("due to ")[2] + ": " + next((one for one in lines[n + 1:n + 8] if "STATEMENT:" in one), "").partition("STATEMENT:")[2].strip()[:110]
            inside = next((one for one in lines[n + 1:n + 4] if "PL/pgSQL function" in one), "").partition("PL/pgSQL function")[2].strip()[:110]
            found[what, inside] = found.get((what, inside), 0) + 1
    for (what, inside), times in found.items():
        print("cancelled at the limit, %d x: %s (in %s)" % (times, what, inside), flush=True)


def forgotten(folder):
    """Nothing of these files stays in the system's cache. What the database itself keeps, it keeps."""
    for at, _, files in os.walk(folder):
        for name in files:
            one = os.open(os.path.join(at, name), os.O_RDONLY)
            try:
                os.posix_fadvise(one, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(one)


def schema(brain):
    """What the database is, without its rows, and how many rows the tables of a release have."""
    tables = "SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE relname LIKE 'landed%' OR relname LIKE 'sort_%' ORDER BY 1"
    dump = subprocess.run(["pg_dump", "-s", "-h", "127.0.0.1", "-p", str(brain.server.port), "-U", "owner", "brain"], capture_output=True, text=True, check=True)
    with psycopg.connect(brain.dsn("owner")) as c:
        return re.sub(r"(?m)^.(un)?restrict .*$", "", dump.stdout), c.execute(tables).fetchall()


def step_while_used(brain, path, saving, held=False):
    """One step of the schema in one transaction. As a roll does, it waits at most 5 s for a lock."""
    while_used(brain, "step " + os.path.basename(path), [*brain.server.psql.split(), "-1", "-d", "brain", "-c", "SET LOCAL lock_timeout = '5s'", "-f", path], saving, held)


def silence(answered, begun, ended):
    """The longest time in which nobody got an answer, from an act's begin to a little after its end."""
    times = [begun, *sorted(t for t in answered if begun < t < ended), ended]
    return max(b - a for a, b in zip(times, times[1:]))


def while_used(brain, name, command, saving, held=False, env=()):
    """An act on the database while people use the brain: one record is edited, a page is read again and again, `saving` people make
    records, and /readyz is asked, for an API that is not ready is taken out of service and then nobody is answered."""
    over, token = threading.Event(), brain.token(OPERATOR)
    said = {what: ([0.0], collections.Counter()) for what in ("edit", "page", "save", "ready")}
    good = {what: [] for what in said}

    def again(what, act):
        waits, answers = said[what]
        while not over.is_set():
            begun = time.perf_counter()
            answer = act()
            answers[answer] += 1
            waits.append(time.perf_counter() - begun)
            if answer in (None, 200, 201):
                good[what].append(time.perf_counter())
            time.sleep(0.02 if what != "save" else 0.2)

    def editing():
        with psycopg.connect(brain.dsn("owner"), autocommit=True) as c:
            again("edit", lambda: edit(c, run.made.person(1)) and None)

    def asking(what, *question):
        again(what, lambda: brain.ask(*question)[0])

    beside = [threading.Thread(target=editing), threading.Thread(target=asking, args=("page", "GET", "/v1/find?kind=Parcel&lim=50", None, token)),
              threading.Thread(target=asking, args=("ready", "GET", "/readyz"))]
    beside += [threading.Thread(target=asking, args=("save", "POST", "/v1/node", {"body": {"kind": "Parcel", "name": "beside a step"}}, token)) for _ in range(saving)]
    beside = beside if saving else []
    holds = psycopg.connect(brain.dsn("owner")) if held else None
    if held:                             # somebody's long question: it reads links and does not end
        holds.execute("SELECT 1 FROM link LIMIT 1")
        before = schema(brain)
    for one in beside:
        one.start()
    time.sleep(1)
    begun = time.perf_counter()
    try:
        done = subprocess.run(command, capture_output=True, text=True, env=dict(os.environ, **dict({"PGOPTIONS": "-c client_min_messages=notice"}, **dict(env))))
    finally:
        seconds = time.perf_counter() - begun
        time.sleep(12)
        ended = time.perf_counter()
        over.set()
        for one in beside:
            one.join()
    print("%s: %.1f s" % (name, seconds))
    for what, (waits, answers) in said.items():
        print("  %-6s longest %5.1f s, nobody answered for %5.1f s   %s" % (what, max(waits), silence(good[what], begun, ended) if saving else 0, ", ".join("%s: %d" % (k or "done", n) for k, n in sorted(answers.items(), key=str))))
    if saving:
        print("  ready again %.1f s after the end" % next((t - begun - seconds for t in sorted(good["ready"]) if t > begun + seconds), -1))
    told = [line for line in done.stdout.splitlines() + done.stderr.splitlines() if re.search(r"step \d+ (no)?data|REFUSED|ERROR|DETAIL|NOTICE|locked|lock try|migrate:|rehearsal|^Time: \d{4,}", line)]
    print("\n".join("    " + line[:300] for line in told[-30:]), flush=True)
    if held:
        holds.close()
        after = schema(brain)
        parts = [line for line in difflib.unified_diff(before[0].splitlines(), after[0].splitlines(), "before", "after", n=0, lineterm="")]
        print("held all the time: psql ended with %d; %d lines of schema, %d of them changed; tables of a release as they were: %s"
              % (done.returncode, len(after[0].splitlines()), len(parts), after[1] == before[1]))
        print("\n".join(parts[:20]), flush=True)
    if done.returncode and not held:
        print("%s FAILED with %d" % (name, done.returncode), flush=True)


def edit(c, who):
    with c.transaction():
        c.execute("SELECT set_config('core.caller', %s, true)", (who,))
        c.execute("UPDATE node SET body = jsonb_set(body::jsonb, '{edited}', to_jsonb(now()::text))::text, rev = rev + 1 WHERE id = %s", (who,))


def attempt(said):
    with tempfile.TemporaryDirectory(prefix="old-", dir=said.work) as folder:
        brain = opened(said, folder, said.folder, said.set)
        try:
            for step in said.quiet:
                step_while_used(brain, os.path.abspath(step), 0)
            for step in said.held:       # first against a lock that never comes free, then as usual
                for one in said.step[:-1]:
                    step_while_used(brain, os.path.abspath(one), 0)
                step_while_used(brain, os.path.abspath(step), said.saving, held=True)
                said.step = said.step[-1:]
            for step in said.step:
                step_while_used(brain, os.path.abspath(step), said.saving)
            for gate in said.gate:                          # the roll's rehearsal: all the steps in one transaction, taken back
                while_used(brain, "rehearsal " + os.path.basename(gate.split()[0]), [*brain.server.psql.split(), "-q", "-d", "brain", "-v", "phase=rehearse", *gate.split()[1:], "-f", gate.split()[0]],
                           said.saving, env={"PGOPTIONS": "-c lock_timeout=5s -c statement_timeout=4min -c idle_in_transaction_session_timeout=60s -c transaction_timeout=4min"})
            if said.migrate:             # the roll itself: the same steps, one transaction each
                while_used(brain, "migrate", ["bash", said.migrate], said.saving, env={"MIGRATE_DSN": brain.dsn("owner")})
            if said.then:                # as a roll: the old API serves until the steps are in, then the new one starts on what they left
                brain.close()
                brain = timed("the new API starts", opened, said, folder, brain.folder + "/pg", said.set, said.then, "moved")
            statements = run.Statements(brain)
            with psycopg.connect(brain.dsn("owner"), autocommit=True) as c:
                timed("reading each record without a head once", c.execute, READ)
            for n, name in enumerate(said.only or [ONE, MANY_OLD] + said.names + said.again + [ONE]):
                if name in said.again:
                    changed(brain, name)
                if n > 1 and name == ONE:                # once more, after an old record was edited and a new one written
                    with psycopg.connect(brain.dsn("owner"), autocommit=True) as c:
                        edit(c, run.made.person(2))
                        with c.transaction():
                            c.execute("SELECT set_config('core.caller', %s, true)", (OPERATOR,))
                            c.execute("INSERT INTO node (id, body) VALUES (core_new_id(), %s)", (json.dumps({"kind": "Parcel", "name": "new"}),))
                    write_package(brain, "9_" + ONE, MANY.replace("Many", "Onekind", 1).replace('"Many"', '"Onekind"').replace("1.0.0", "1.0.1") + KIND % (0, 0) + KIND % (2, 2))
                with psycopg.connect(brain.dsn("owner"), autocommit=True) as c:
                    c.execute("CHECKPOINT")
                forgotten(brain.folder + "/pg")
                trace = "%s/trace-%d" % (folder, n)
                begun = time.perf_counter()
                answer, slowest, commits = statements.of(lambda: install(brain, [name], {"TRACE_TO": trace, "TRACE_DELAY_MS": str(said.delay)}))
                whole = time.perf_counter() - begun - 1.5
                print("\n%s: %s in %.1f s, %d transactions, yardstick %s, load %.0f"
                      % (name, "NOT INSTALLED" if answer["status"] else "installed", whole, commits, run.yardstick(), os.getloadavg()[0]))
                if os.path.exists(trace):
                    with open(trace) as f:
                        lines = [json.loads(line) for line in f]
                    if said.traces:
                        shutil.copy(trace, "%s/%d-%s.jsonl" % (said.traces, n, name))
                    phases.show(phases.split(lines), whole)
                    for what, (calls, ms) in sorted(by_name(lines).items(), key=lambda t: -t[1][1])[:5]:
                        print("  %7d ms %5d x  %s" % (ms, calls, what))      # with those the time limit ended, which the database leaves out below
                print("  as the database counted them:")
                for one in slowest[:5]:
                    print("  %7d ms %5d x  %s" % (one["ms"], one["calls"], one["statement"]))
                if answer["status"]:
                    print(answer["said"][-1200:])
                sys.stdout.flush()
                rechecked()
        finally:
            cancelled(brain.server)
            brain.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["prepare", "try"])
    p.add_argument("tree", help="whose installer is used, and whose core and API without --core")
    p.add_argument("folder", help="where the prepared database lies")
    p.add_argument("names", nargs="*")
    p.add_argument("--again", action="append", default=[], choices=sorted(RECORDS))
    p.add_argument("--at-once", type=int, default=12, help="how many connections write the made records")
    p.add_argument("--core", help="the tree the database and the API come from")
    p.add_argument("--then", help="the tree whose API serves once the steps are in; --core is the one that served before")
    p.add_argument("--gate", action="append", default=[], help="'FILE -v NAME=VALUE ...': a rehearsal psql runs while the brain is used")
    p.add_argument("--migrate", help="the script that brings the steps in, run once while the brain is used")
    p.add_argument("--held", action="append", default=[], help="a step to try first while somebody holds a table it needs, all the time")
    p.add_argument("--quiet", action="append", default=[], help="a step to bring in first, while nobody uses the brain")
    p.add_argument("--saving", type=int, default=20, help="how many people save while a step runs; with 0 nobody uses the brain")
    p.add_argument("--filled")
    p.add_argument("--size", default="full", choices=sorted(run.made.SIZES))
    p.add_argument("--old", type=int, default=500000)
    p.add_argument("--share", type=int, action="append", help="per cent of the records that have no head")
    p.add_argument("--step", action="append", default=[])
    p.add_argument("--packages", action="append", default=[])
    p.add_argument("--only", action="append", default=[], help="install these alone")
    p.add_argument("--traces", help="keep what each install asked, in this folder")
    p.add_argument("--delay", type=float, default=0)
    p.add_argument("--work", help="a folder on the disk for the copy")
    p.add_argument("--set", **run.SET)
    said = p.parse_args()
    {"prepare": prepare, "try": attempt}[said.what](said)


if __name__ == "__main__":
    main()
