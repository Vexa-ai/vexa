"""Who is in what stays exactly what the links say, whoever writes at once: every Right is found through it. Many write links that meet, on few Nodes;
then `inside` is compared with what acting.wrong_rows works out from the links alone. With nothing above nodes loaded."""
import random
import threading

from acting import as_account, make_account, wrong_rows
from shared import postgres
from shared.stand.database import fresh

WRITERS, WRITES, NODES = 8, 500, 60
LOCK = {5: 7005}                                                                # nodes/inside.sql
ADD, TAKE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
REFUSED, AGAIN = ("23514", "23505"), "40001"                                    # it would be a ring; it is there already


def write(connection, account, sql, link):
    """-> was it done. 40001 is «start again»: then with the lock of its kind taken first, so that no other can come between"""
    for again in (False, True):
        try:
            with as_account(connection, account) as c:
                if again: c.execute("SELECT pg_advisory_xact_lock(%s::bigint)", (LOCK[link[2]],))
                return c.execute(sql, link).rowcount == 1
        except postgres.Error as no:
            if no.sqlstate in REFUSED: return False
            if again or no.sqlstate != AGAIN: raise


def writer(database, account, nodes, seed, faults):
    choose, mine = random.Random(seed), []
    try:
        with postgres.connect(dbname=database.name) as connection:
            for _ in range(WRITES):
                if mine and choose.random() < 0.45:
                    write(connection, account, TAKE, mine.pop(choose.randrange(len(mine))))
                    continue
                link = (*choose.sample(nodes, 2), 5)
                if write(connection, account, ADD, link): mine.append(link)
    except Exception as fault: faults.append(repr(fault)[:300])


def main():
    """-> how much is wrong; each is printed"""
    database, faults, wrong = fresh("nesting", up_to="nodes"), [], []
    owner = database.owner
    ann = make_account(owner, "Ann")
    with as_account(owner, ann) as c:
        nodes = [c.execute("SELECT id FROM core_make_at(NULL, 'one')").fetchone()[0] for _ in range(NODES)]

    def must(what, holds):
        if not holds: wrong.append(what)

    def count(sql): return owner.execute("SELECT count(*) FROM " + sql).fetchone()[0]

    threads = [threading.Thread(target=writer, args=(database, ann, nodes, seed, faults)) for seed in range(WRITERS)]
    for t in threads: t.start()
    for t in threads: t.join()
    links = count("link WHERE kind = 5")
    must("no write ends in a fault: %s" % faults, not faults)
    must("there is something to compare", links > 0 and count("inside WHERE paths > 1") > 0)
    must("the nesting is what the links say", wrong_rows(owner) == 0)

    with as_account(owner, ann) as c:                                           # as the erase does it: the links first
        c.execute("SELECT core_mark('erase')")
        c.execute("DELETE FROM link WHERE src = ANY(%s) OR dst = ANY(%s)", (nodes[:NODES // 2],) * 2)
        c.execute("DELETE FROM node WHERE id = ANY(%s)", (nodes[:NODES // 2],))
    must("and still, when half of the Nodes are gone", wrong_rows(owner) == 0)
    with as_account(owner, ann) as c: c.execute("DELETE FROM link WHERE kind = 5")
    must("with the last link the last row goes", count("inside") == 0)
    print("\n".join("it does not hold: " + what for what in wrong) or "%d writers at once, %d writes each, %d links at the end: all of it held" % (WRITERS, WRITES, links))
    return len(wrong)


if __name__ == "__main__": raise SystemExit(main())
