"""How long does each kind of request take while many people are there?   Everybody keeps a page open; reads and writes begin at their own pace.

    python -m measured.crowd <people> <records of each person> <records of each Group>      runs beside the Brain, after made.py

Two crowds, one after the other. In the first each page follows what it shows, as the pages of the Shell do: this one is the measure. In the second each
page follows everything its person sees, as only a page with more than 200 things on it does: its figures are told beside, and judge nothing."""
import asyncio
import collections
import json
import random
import resource
import sys
import time

from keys import keys_of
from measured import arrivals, made, reads

READS_A_SECOND, WRITES_A_SECOND, SECONDS = 100, 10, 60        # the pace of all together, and for how long
PAGES = 1000                        # as many pages as people, and no more than this
WAIT, MOST = 25, 200                # how a page of the Shell follows: seconds in one request, and changes in one answer (`follow` in shell/ui/brain.js)
AGAIN, LONGEST = 1, 15              # seconds until a page that was refused asks again: twice as long each time
OWN, SHARED = 30, 20                # what a page shows: records of its person, and records of their Group
WRITE_BOUND, NEWS_BOUND, BEGIN_BOUND = 500, 1000, 2000       # milliseconds for 95 of 100: a write, the news of it at a page, and a page that begins to follow


def shown(n): return [made.own(n, k) for k in range(OWN)] + [made.shared(n // made.GROUP, k) for k in range(SHARED)]


async def day(size, keys, everything):
    """-> {kind of request: [(milliseconds, went as it should)]}"""
    pages, asks = arrivals.Connections(), arrivals.Connections()
    r, came, over = random.Random(1), collections.defaultdict(list), asyncio.Event()
    here = [made.person(n) for n in range(size["people"])][:PAGES]
    kinds, often = [(name, request) for name, _, request in reads.READS], [share for _, share, _ in reads.READS]
    shut_out = set()                # the pages that were refused and are not let in yet
    said = {}                       # what was said on a record -> (when, the pages that have not heard yet)

    async def page(n):
        """It asks for what is new, waits, and asks again. One that is refused hears nothing until it is let in, and how long that takes is counted."""
        place, wait, nodes, refused = {}, 0, {} if everything else {"nodes": ",".join(shown(n))}, time.perf_counter()
        while not over.is_set():
            begun = time.perf_counter()
            status, answer = await pages.ask("GET", reads.path("/v1/changes", seconds=WAIT, most=MOST, **nodes, **place), keys[here[n]])
            if status != 200:
                shut_out.add(n)
                refused, wait = refused or begun, min(wait * 2 or AGAIN, LONGEST)
                await asyncio.sleep(wait)
                continue
            if refused:
                came["a page begins to follow"].append(((begun - refused) * 1000, True))
                shut_out.discard(n)
            place, wait, refused = {"place": answer["place"]}, 0, None
            for change in answer["changes"]:
                when, not_yet = said.get(change["body"].get("text") if change["source"] == "made" else None, (0, ()))
                if n in not_yet:
                    not_yet.remove(n)
                    came["news on an open page"].append(((time.perf_counter() - when) * 1000, True))

    async def read(_):
        name, request = r.choices(kinds, often)[0]
        who, method, path, body, right = request(r, r.randrange(len(here)), size)
        status, _ = await asks.ask(method, path, keys[who], body)
        return name, status == right

    async def write(n):
        """By turns a new record, and a word on one that everybody in the Group has open."""
        who = r.randrange(len(here))
        if n % 2:
            status, _ = await asks.ask("POST", "/v1/node", keys[here[who]], {"body": {"kind": "Parcel", "name": "made", "rank": n}})
            return "make a record in the crowd", status == 201
        group, text = who // made.GROUP, "crowd %d, word %d" % (everything, n)
        said[text] = time.perf_counter(), {k for k in range(len(here)) if k // made.GROUP == group}
        fact = {"op": "add_fact", "node": made.shared(group, r.randrange(SHARED)), "body": {"kind": "said", "text": text}, "source": "made"}
        status, _ = await asks.ask("POST", "/v1/batch", keys[here[who]], {"ops": [fact]})
        if status != 200:
            del said[text]          # it was refused, so there is no news
        return "say something in the crowd", status == 200

    open_pages = [asyncio.create_task(page(n)) for n in range(len(here))]
    await asyncio.sleep(min(20, 2 + len(here) / 100))                 # all of them are open now
    for asked in await asyncio.gather(arrivals.at_rate(READS_A_SECOND, SECONDS, read), arrivals.at_rate(WRITES_A_SECOND, SECONDS, write)):
        for ms, (name, right) in asked:
            came[name].append((ms, right))
    await asyncio.sleep(5)                                            # the last news is on its way
    came["news on an open page"] += [((time.perf_counter() - when) * 1000, False) for when, not_yet in said.values() for _ in not_yet]
    came["a page begins to follow"] += [(LONGEST * 1000, False) for _ in shut_out]
    over.set()
    for task in open_pages:
        task.cancel()
    await asyncio.gather(*open_pages, return_exceptions=True)
    return came


def told(came):
    """Each kind against its bound."""
    bounds = {"make a record in the crowd": WRITE_BOUND, "say something in the crowd": WRITE_BOUND, "news on an open page": NEWS_BOUND, "a page begins to follow": BEGIN_BOUND}
    return {name: arrivals.told(answers, bounds.get(name, reads.BOUND)) for name, answers in came.items()}


def main(people, records, group_records):
    size = {"people": people, "records": records, "group_records": group_records}
    askers = [made.person(n) for n in range(min(people, PAGES))] + [made.SEES_ONE]
    may = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    if may != resource.RLIM_INFINITY and may < len(askers) * 4:
        raise SystemExit("%d open files are too few for %d open pages: this would measure the limit, and not the Brain" % (may, len(askers)))
    keys = dict(zip(askers, keys_of(askers)))
    print(json.dumps({"times": told(asyncio.run(day(size, keys, everything=False))), "heavier": told(asyncio.run(day(size, keys, everything=True)))}))


if __name__ == "__main__":
    main(*map(int, sys.argv[1:4]))
