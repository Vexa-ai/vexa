"""Made data for a load run: the same size gives the same rows in every brain.

The rows are written by the owner of the tables, in bulk, but with every trigger on and each person as the caller, so the rules, the
derived tables and the history all run. The shape is uneven on purpose, because even data hides the slow cases: most people see few
records and the first of each team many; a few records are linked from everywhere; texts are short with a long tail.

`records` is what each person keeps for themself, `team_records` what each team of twenty shares.
"""
import concurrent.futures
import hashlib
import json
import os
import random
import uuid

import psycopg

HERE = os.path.dirname(os.path.abspath(__file__))
with open(HERE + "/sizes.json") as f:
    SIZES = json.load(f)
WORDS = [a + b + c for a in ("ka", "lo", "mi", "ne", "ru", "sa", "to", "vi", "ze", "pa") for b in ("ra", "mo", "li", "ten", "dor", "vex")
         for c in ("a", "is", "um", "on", "ex", "ia", "er", "o")]
MEMBER, SEE, CHANGE, IN, PLAIN = 1, 2, 3, 5, 100
TEAM = 20
STATES = ("open", "done", "late")


def made_id(what, *n):
    """A record's id, known without asking: the layout of an id made from a key, so that it never meets a time-ordered one."""
    h = bytearray(hashlib.sha256(("made:%s:%s" % (what, ":".join(map(str, n)))).encode()).digest()[:16])
    h[6], h[8] = (h[6] & 15) | 128, (h[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(h)))


def person(n):
    return made_id("person", n)


def team(n):
    return made_id("team", n)


def shelf(n):
    return made_id("shelf", n)


def own(n, k):
    return made_id("own", n, k)


def shared(t, k):
    return made_id("shared", t, k)


def task(r, name):
    """A record of the common kind. One text in twenty is long."""
    return json.dumps({"kind": "Parcel", "name": name, "rank": r.randrange(1000), "state": r.choice(STATES),
                       "due": "2026-%02d-%02dT10:00:00Z" % (r.randrange(1, 13), r.randrange(1, 29)),
                       "about": " ".join(r.choices(WORDS, k=r.choice([8] * 14 + [60] * 5 + [1500])))})


class Writer:
    """One connection that writes as whichever person is named. A few rows to a transaction: the brain locks for each grant until
    the end of the transaction, so two writers with many records each would wait for one another."""
    ROWS = 5

    def __init__(self, dsn):
        self.c = psycopg.connect(dsn)
        self.c.execute("SET ROLE core_owner")

    def as_(self, who):
        self.who = who
        self.c.execute("SELECT set_config('core.caller', %s, true)", (who,))

    def each(self, statement, rows):
        for at in range(0, len(rows), self.ROWS):
            while True:
                try:
                    self.as_(self.who)
                    with self.c.cursor() as cur:
                        cur.executemany(statement, rows[at:at + self.ROWS])
                    self.c.commit()
                    break
                except psycopg.errors.DeadlockDetected:
                    self.c.rollback()

    def nodes(self, rows):
        self.each("INSERT INTO node (id, body) VALUES (%s, %s)", rows)

    def links(self, rows):
        self.each("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", rows)

    def facts(self, rows):
        self.each("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'made')", rows)

    def join(self, owner, who, group):
        """A member link needs the right to change both ends: the owner lends it, the person joins, the owner takes it back."""
        if owner != who:
            self.as_(owner)
            self.c.execute("INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, NULL)", (who, group))
        self.as_(who)
        self.links([(who, group, MEMBER)])
        if owner != who:
            self.as_(owner)
            if self.c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (who, group)).rowcount != 1:
                raise RuntimeError("the loan of change on %s to %s was not taken back" % (group, who))


def people_and_teams(dsn, size):
    w = Writer(dsn)
    for n in range(size["people"]):
        w.as_(person(n))
        w.nodes([(person(n), json.dumps({"kind": "Person", "name": "Person %d" % n, "email": "person%d@example.com" % n}))])
    for t in range(size["people"] // TEAM):
        boss = person(t * TEAM)
        w.as_(boss)
        w.nodes([(team(t), json.dumps({"kind": "Group", "name": "Team %d" % t})),
                 (shelf(t), json.dumps({"kind": "Collection", "name": "Shelf %d" % t}))])
        w.links([(team(t), team(t), SEE), (team(t), shelf(t), CHANGE)])
        for n in range(t * TEAM, (t + 1) * TEAM):
            w.join(boss, person(n), team(t))
        w.c.commit()
    w.c.commit()
    w.c.close()


def records_of(dsn, size, teams):
    """The records of these teams and their people. Each part draws from a seed of its own, so the parts may run at once."""
    w = Writer(dsn)
    for t in teams:
        r = random.Random(t)
        for n in range(t * TEAM, (t + 1) * TEAM):
            w.as_(person(n))
            mine = [own(n, k) for k in range(size["records"])]
            ours = [shared(t, k) for k in range(n % TEAM, size["team_records"], TEAM)]
            w.nodes([(i, task(r, "%s %d" % (r.choice(WORDS), k))) for k, i in enumerate(mine + ours)])
            w.links([(i, shelf(t), IN) for i in ours])
            w.links([(i, shelf(t), PLAIN) for i in mine[:len(mine) // 2]])
            w.links([(r.choice(mine), r.choice(mine), PLAIN) for _ in range(len(mine))])
            w.facts([(i, json.dumps({"kind": "said", "text": " ".join(r.choices(WORDS, k=8))})) for i in mine + ours for _ in range(2)])
        w.c.commit()
    w.c.close()


def fill(dsn, name, at_once=12):
    """Make the data of a size and leave the brain as a running one is: search words worked out, statistics fresh. -> what is there"""
    size = SIZES[name]
    people_and_teams(dsn, size)
    teams = range(size["people"] // TEAM)
    with concurrent.futures.ThreadPoolExecutor(at_once) as pool:
        list(pool.map(lambda n: records_of(dsn, size, teams[n::at_once]), range(at_once)))
    with psycopg.connect(dsn, autocommit=True) as c:
        while c.execute("SELECT to_regclass('search_pending') IS NOT NULL").fetchone()[0] and c.execute("SELECT EXISTS (SELECT 1 FROM search_pending)").fetchone()[0]:
            c.execute("SELECT count(*) FROM core_search_drain(5000, 20000)")
        c.execute("VACUUM ANALYZE")
        return count(c)


def count(c):
    tables = {t: c.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in ("node", "link", "fact")}
    return dict(tables, bytes=c.execute("SELECT pg_database_size(current_database())").fetchone()[0])
