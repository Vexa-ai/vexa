"""What is in the Brain that is measured?   Made-up people, Groups and records. The same size gives the same rows every time.

    python -m measured.made <people> <records of each person> <records of each Group>      runs beside the Brain, and says what is there

The rows are written by the owner of the tables, in bulk, but with every guard on and each person as the one who acts: so the rules, what is
made from the links, and the history all run. The shape is uneven on purpose, because even data hides the slow cases: most people see few
records and the first of each Group many; a shelf is linked from everywhere; one record was changed again and again; texts are short with a
long tail."""
import concurrent.futures
import json
import os
import random
import sys

from core.api.language.links import NUMBERS
from shared import postgres

from answers.world import STATES
from writer import NODE, Writer, made_id

WORDS = [a + b + c for a in ("ka", "lo", "mi", "ne", "ru", "sa", "to", "vi", "ze", "pa") for b in ("ra", "mo", "li", "ten", "dor", "vex")
         for c in ("a", "is", "um", "on", "ex", "ia", "er", "o")]
IN, LIES_IN = NUMBERS["in"], NUMBERS["lies_in"]
PLAIN = 100                                     # of a Package, as all from 100 up
GROUP = 20                                      # people in each Group
AT_ONCE = 12                                    # writers side by side: only how soon it is made
OLD_RECORD_FACTS = 5000                         # of one Node, to see that its age makes nothing slow


def person(n): return made_id("person", n)
def group(n): return made_id("group", n)
def shelf(n): return made_id("shelf", n)
def own(n, k): return made_id("own", n, k)
def shared(t, k): return made_id("shared", t, k)


SEES_ONE = made_id("person", "sees one")        # may see one record of the kind among all of them
OLD_RECORD = made_id("own", "old")              # of person 1
KNOWN = 30                                      # so many people of other Groups does person 0 know: with whom they share, writes.py


def parcel(r, name):
    """A record of the common Kind. One text in twenty is long."""
    return json.dumps({"kind": "Parcel", "name": name, "rank": r.randrange(1000), "state": r.choice(STATES),
                       "due": "2026-%02d-%02dT10:00:00Z" % (r.randrange(1, 13), r.randrange(1, 29)),
                       "about": " ".join(r.choices(WORDS, k=r.choice([8] * 14 + [60] * 5 + [1500])))})


NODE_IN = "INSERT INTO node (id, body, stands) VALUES (%s, %s, %s)"
GROUP_AT_ALL = "INSERT INTO node (id, body, stands, closed) VALUES (%s, %s, core_all_group(), true)"
LINK = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING"
FACT = "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'made')"


def people_and_groups(people):
    w = Writer()
    w.first_keeper(os.environ["FIRST_KEEPER_EMAIL"])
    for n in range(people):
        w.account(person(n), "Somebody %d" % n)
    w.account(SEES_ONE, "Sees one")
    for t in range(people // GROUP):
        boss = a_group(w, group(t), "Group %d" % t, [person(n) for n in range(t * GROUP, (t + 1) * GROUP)])
        w.write(boss, (NODE_IN, [(shelf(t), json.dumps({"kind": "Collection", "name": "Shelf %d" % t}), group(t))]), by_itself=True)
    # nobody lets in somebody they do not see: these see each other
    a_group(w, group("known"), "Of several Groups", [person(0), *(person(n) for n in range(GROUP, min(GROUP + KNOWN, people)))])
    w.c.close()


def a_group(w, id, name, people):
    """The first of them makes it and keeps it -> who that is"""
    boss, others = people[0], people[1:]
    w.write(boss, (GROUP_AT_ALL, [(id, json.dumps({"kind": "Group", "name": name}))]), by_itself=True)
    # both sides agree: whoever keeps the Group asks, and each comes in by their own hand
    w.write(boss, ("SELECT core_invite(%s, %s, gives => 'change')", [(id, one) for one in others]))
    for one in others:
        w.write(one, ("SELECT core_accept(%s)", [(id,)]))
    return boss


def records_of(groups, records, group_records):
    """The records of these Groups and their people. Each Group draws from a seed of its own, so they may be written at once."""
    w = Writer()
    for t in groups:
        r = random.Random(t)
        for n in range(t * GROUP, (t + 1) * GROUP):
            who = person(n)
            mine = [own(n, k) for k in range(records)]
            ours = [shared(t, k) for k in range(n % GROUP, group_records, GROUP)]
            w.each(who, NODE, [(i, parcel(r, "%s %d" % (r.choice(WORDS), k))) for k, i in enumerate(mine)])
            w.each(who, NODE_IN, [(i, parcel(r, "%s %d" % (r.choice(WORDS), k)), group(t)) for k, i in enumerate(ours)], by_itself=True)
            w.each(who, LINK, [(i, shelf(t), IN) for i in ours])
            w.each(who, LINK, [(i, shelf(t), PLAIN) for i in mine[:len(mine) // 2]])
            w.each(who, LINK, [(r.choice(mine), r.choice(mine), PLAIN) for _ in mine])
            w.each(who, FACT, [(i, json.dumps({"kind": "said", "text": " ".join(r.choices(WORDS, k=8))})) for i in mine + ours for _ in range(2)])
    w.c.close()


def the_odd_ones():
    """A record with a long history, and somebody who sees one record of all."""
    w, who, r = Writer(), person(1), random.Random("odd")
    w.write(who, (NODE, [(OLD_RECORD, parcel(r, "old"))]))
    w.ROWS = 500                                            # nobody else writes any more
    w.each(who, FACT, [(OLD_RECORD, json.dumps({"kind": "said", "text": r.choice(WORDS), "n": n})) for n in range(OLD_RECORD_FACTS)])
    # nobody lets in somebody they do not see: they ask the address, and whoever proved it says yes
    with w.c.transaction():
        w.c.execute("SELECT core_act_as(account => core_worker_account(), through => 'signin')")
        w.c.execute("SELECT core_came_for('sees.one@example.test', %s)", (SEES_ONE,))
    few = group("sees one")
    w.write(who, (GROUP_AT_ALL, [(few, json.dumps({"kind": "Group", "name": "Few"}))]), by_itself=True)
    w.write(who, (LINK, [(own(1, 0), few, LIES_IN)]), ("SELECT core_invite(%s, 'sees.one@example.test')", [(few,)]))
    w.write(SEES_ONE, ("SELECT core_accept(%s)", [(few,)]))
    w.c.close()


def fill(people, records, group_records):
    """Makes it all, and leaves the Brain as one that has run for a while: its statistics are fresh -> what is there"""
    people_and_groups(people)
    groups = range(people // GROUP)
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(lambda n: records_of(groups[n::AT_ONCE], records, group_records), range(AT_ONCE)))
    the_odd_ones()
    with postgres.connect(os.environ["MIGRATE_DSN"]) as c:
        c.execute("VACUUM ANALYZE")
        there = {table: c.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in ("node", "link", "fact")}
        return dict(there, bytes=c.execute("SELECT pg_database_size(current_database())").fetchone()[0])


if __name__ == "__main__":
    print(json.dumps(fill(*map(int, sys.argv[1:4]))))
