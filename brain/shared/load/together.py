"""The cases that need more than one hand: a package of many kinds, a package with a long history, two installs at once while people
write, large batches at once, a person who leaves a group that holds much, and automations. Each is a function of (brain, size) that yields
(what, [(ms, status), ...], bound)."""
import concurrent.futures
import os
import threading
import time

import psycopg

import cases
import made
from brains import OPERATOR, repository

INSTALL_MS = 20000
KINDS, RELEASES = 60, 12
MANY = '''"""Many · a package of many kinds."""
from base import Named, ThePerson
from pkg import Access, Field, Package

package = Package("Many", "1.0.0", uses={"Base": "^1.0"})
'''
KIND = '''

class Many%d(Named):
    """Kind %d."""
    rank = Field(note="a number")
    access = Access(see=ThePerson, change=ThePerson)
'''
PARCEL = '''

class Parcel(Node):
    """What all made records are."""
    name = Field(max=200, required=True)
    rank = Field(note="a number")
    state = Field(max=20)
    due = Field(max=40)
    about = Field(max=100000)
    access = Access(see=ThePerson, change=ThePerson)
'''


ECHO = '''"""Echo · every Ping is answered by one Echo."""
from base import Named, ThePerson
from pkg import Access, Automation, Collection, Field, Package, create_on, do

package = Package("Echo", "1.0.0", uses={"Base": "^1.0"})


class Pings(Collection):
    """What is asked and what is answered."""
    key = "echo:pings"


class Ping(Named):
    """Asked."""
    rank = Field(note="a number")
    access = Access(see=ThePerson, change=ThePerson)


class Echo(Named):
    """Answered."""
    of = Field(max=40)
    access = Access(see=ThePerson, change=ThePerson)


class Answer(Automation):
    """A Ping is answered by an Echo."""
    scope = Pings
    trigger = create_on(kind="Ping")
    steps = [do.create(in_=Pings, key={"copy": "node"}, body={"kind": "Echo", "name": "answered", "of": {"copy": "node"}})]
    interval = 3600
'''


def clock(act, *args):
    begun = time.perf_counter()
    answer = act(*args)
    return (time.perf_counter() - begun) * 1000, answer


def installed(brain, *args, **kw):
    """-> (ms, 200, or why it was refused); what a refused one said goes to the output. `changed_since` is no slow install: the brain moved
    between the look and the write, and the operator looks again."""
    ms, answer = clock(lambda: brain.install_packages(*args, **kw))
    if answer["status"]:
        print(answer["said"][-1500:], flush=True)
    ended = [line["ended"] for line in answer["lines"] if line.get("ended")]
    return ms, 200 if answer["status"] == 0 else ended[-1] if ended else 500


def write_package(brain, folder, text):
    os.makedirs(os.path.join(brain.packages, folder), exist_ok=True)
    path = os.path.join(brain.packages, folder, "package.py")
    with open(path, "w") as f:
        f.write(text)
    repository(brain.tree)


def many_kinds(brain, size):
    write_package(brain, "9_many", MANY + "".join(KIND % (n, n) for n in range(KINDS)))
    yield "a package of %d kinds" % KINDS, [installed(brain, ["many"])], INSTALL_MS


def kind_of_all(brain, size):
    """A package lands the kind that nearly every record already has: each of them must fit it."""
    write_package(brain, "9_parcels", MANY.replace("Many", "Parcels").replace("Field, Package\n", "Field, Node, Package\n") + PARCEL)
    yield "a package with the kind of all records", [installed(brain, ["parcels"])], INSTALL_MS


def long_history(brain, size):
    """The same small package in one new version after another; the last few against the first few show what each release adds."""
    times = []
    for n in range(RELEASES):
        write_package(brain, "9_history", MANY.replace("Many", "History").replace("1.0.0", "1.%d.0" % n) + (KIND % (1, n)).replace("Many", "History"))
        times.append(installed(brain, ["history"]))
    yield "a small package, releases 2 to 4", times[1:4], INSTALL_MS
    yield "a small package, releases %d to %d" % (RELEASES - 2, RELEASES), times[-3:], INSTALL_MS


def two_installs(brain, size):
    """From two machines, which share no lock, while somebody writes ten times a second."""
    for name in ("left", "right"):
        write_package(brain, "9_" + name, MANY.replace("Many", name.title()) + "".join((KIND % (n, n)).replace("Many", name.title()) for n in range(5)))
    write, done, answers = cases.one_record_made(brain, size), threading.Event(), []

    def writer():
        n = 0
        while not done.is_set():
            n += 1
            answers.append(clock(write, n))
            done.wait(0.1)
    thread = threading.Thread(target=writer)
    thread.start()
    try:
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            both = list(pool.map(lambda name: installed(brain, [name], home="home-" + name), ("left", "right")))
    finally:
        done.set()
        thread.join()
    yield "two installs at once", both, INSTALL_MS
    yield "writes while two packages are installed", answers, cases.WRITE


def large_batches(brain, size, people=8, records=50, rounds=10):
    """Several people who each file many records in one request, all at the same moment."""
    tokens, start = [brain.token(made.person(n)) for n in range(people)], threading.Barrier(people)

    def one(n):
        answers = []
        for k in range(rounds):
            ops = [{"op": "node", "key": "batch %d %d %d %d" % (n, k, i, time.time_ns()), "body": {"kind": "Parcel", "name": "made", "rank": i}} for i in range(records)]
            start.wait()
            ms, (status, answer) = clock(brain.ask, "POST", "/v1/batch", {"ops": ops}, tokens[n])
            answers.append((ms, status if status < 300 else "%d %s" % (status, answer.get("reason"))))
        return answers
    with concurrent.futures.ThreadPoolExecutor(people) as pool:
        yield "%d people file %d records each at once" % (people, records), sum(pool.map(one, range(people)), []), 2000


def leaving(brain, size):
    """A person of a team is taken out of it and loses every shared record; then what they see first."""
    who = made.person(3)
    with psycopg.connect(brain.dsn("owner")) as c:
        c.execute("SET ROLE core_owner")
        c.execute("SELECT set_config('core.caller', %s, true)", (who,))
        ms, _ = clock(c.execute, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (who, made.team(0)))
        c.commit()
    yield "leave a team that holds %d records" % size["team_records"], [(ms, 200)], cases.WRITE
    ask = cases.get(brain, who, "/v1/find?kind=Parcel&lim=50")
    yield "the first list after it", [clock(ask, 0)], cases.READ


def automations(brain, size, burst=200):
    """The time from a record to what an automation makes of it: one at a time, then many in one moment."""
    write_package(brain, "9_echo", ECHO)
    ms, status = installed(brain, ["echo"])
    yield "a package with an automation", [(ms, status)], INSTALL_MS
    if status != 200:
        return
    token = brain.token(OPERATOR)
    with psycopg.connect(brain.dsn("owner"), autocommit=True) as c:
        def one(query, *args):
            return c.execute(query, args).fetchone()[0]
        place = str(one("SELECT core_key_id_of(%s, 'echo:pings')", OPERATOR))

        def echoes():
            """Asked of the database, so the question costs the API nothing; only what lies in the package's own place is read."""
            return one("SELECT count(*) FROM link l JOIN node n ON n.id = l.src WHERE l.dst = %s AND l.kind = 5 AND n.body::jsonb->>'kind' = 'Echo'", place)

        def answered(name, count):
            """Until there are as many Echoes more as Pings were made."""
            before = echoes()
            ops = [op for n in range(count) for op in ({"op": "node", "key": "%s %d" % (name, n), "as": "p%d" % n, "body": {"kind": "Ping", "name": name, "rank": n}},
                                                       {"op": "link", "src": "p%d" % n, "dst": place, "kind": "in"})]
            begun = time.perf_counter()
            for at in range(0, len(ops), 100):
                status, answer = brain.ask("POST", "/v1/batch", {"ops": ops[at:at + 100]}, token)
                if status >= 300:
                    return (time.perf_counter() - begun) * 1000, "%d %s" % (status, answer.get("reason"))
            while time.perf_counter() - begun < 120:
                if echoes() >= before + count:
                    return (time.perf_counter() - begun) * 1000, 200
                time.sleep(0.05)
            return (time.perf_counter() - begun) * 1000, "not answered in 120 s"
        yield "an automation answers one record", [answered("single %d" % n, 1) for n in range(10)], 5000
        yield "an automation answers %d records of one moment" % burst, [answered("burst", burst)], 30000


ALL = (many_kinds, kind_of_all, long_history, two_installs, large_batches, leaving, automations)
